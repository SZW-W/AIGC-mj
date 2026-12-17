"""统一模型网关：Agnes AI / MiniMax / 阿里百炼（均走 OpenAI 兼容协议）。

支持：
- 配置优先级解析：项目 > 用户 > 全局，且支持系统默认平台切换
- 流式与非流式文本生成
- 图像生成（OpenAI 兼容 /images/generations，失败由调用方降级）
- 连通性测试
- 用量与成本记录（token / 生成秒数 / cost_hint）
"""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from typing import AsyncIterator

import httpx
from sqlalchemy.orm import Session

from ..models import AppSetting, ModelConfig, ModelProvider, UsageLog
from ..security import decrypt_secret
from ..utils import money

DEFAULT_MODELS: dict[str, dict[str, str]] = {
    "deepseek": {"text": "deepseek-chat", "image": "", "video": "", "tts": ""},
    "agnes": {"text": "agnes-3.0-flash", "image": "agnes-image-2.5-flash", "video": "agnes-video-2.5-flash", "tts": ""},
    "minimax": {"text": "MiniMax-M3.1-Flash", "image": "MiniMax-H3-Image", "video": "MiniMax-H3", "tts": ""},
    "bailian": {"text": "qwen-plus", "image": "wanx2.1-t2i-turbo", "video": "wan2.6-t2v", "tts": "cosyvoice-v2"},
}

DEFAULT_COST_HINT = {
    "text": {"input_per_1k": 0.002, "output_per_1k": 0.006},
    "image": {"per_image": 0.08},
    "video": {"per_sec": 0.6},
    "tts": {"per_1k_chars": 0.02},
}


class GatewayError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass
class ResolvedProvider:
    provider: ModelProvider
    model_name: str
    api_key: str


def provider_priority(provider: ModelProvider, default_id: int | None = None) -> tuple[int, int]:
    """Return precedence key: project > user > global, default provider breaks ties."""
    scope_rank = {"project": 0, "user": 1, "global": 2}
    return (
        scope_rank.get(provider.scope, 3),
        0 if default_id is not None and provider.id == int(default_id) else 1,
    )


def get_app_setting(db: Session, key: str, default=None):
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    return row.value if row else default


def set_app_setting(db: Session, key: str, value: dict) -> None:
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    if row:
        row.value = value
    else:
        values = {"key": key, "value": value}
        # SQLite does not treat a BIGINT primary key as an implicit rowid;
        # provide an id for local/test databases while leaving production DBs
        # to their normal auto-increment behavior.
        if db.get_bind().dialect.name == "sqlite":
            values["id"] = (db.query(AppSetting.id).order_by(AppSetting.id.desc()).first() or (0,))[0] + 1
        db.add(AppSetting(**values))
    db.commit()


def _resolve_model_name(db: Session, provider: ModelProvider, capability: str) -> str:
    config = (
        db.query(ModelConfig)
        .filter(ModelConfig.provider_id == provider.id, ModelConfig.capability == capability)
        .order_by(ModelConfig.priority.desc())
        .first()
    )
    if config and config.model_name:
        return config.model_name
    platform = (provider.platform or "").lower()
    return DEFAULT_MODELS.get(platform, {}).get(capability, "") or DEFAULT_MODELS["bailian"]["text"]


def list_candidate_providers(
    db: Session, project_id: int | None = None, user_id: int | None = None
) -> list[ModelProvider]:
    """配置优先级：项目 > 用户 > 全局。"""
    candidates: list[ModelProvider] = []
    if project_id:
        candidates += (
            db.query(ModelProvider)
            .filter(ModelProvider.scope == "project", ModelProvider.project_id == project_id,
                    ModelProvider.enabled.is_(True))
            .all()
        )
    if user_id:
        candidates += (
            db.query(ModelProvider)
            .filter(ModelProvider.scope == "user", ModelProvider.owner_id == user_id,
                    ModelProvider.enabled.is_(True))
            .all()
        )
    candidates += (
        db.query(ModelProvider)
        .filter(ModelProvider.scope == "global", ModelProvider.enabled.is_(True))
        .all()
    )
    # 优先级严格按项目 > 用户 > 全局；系统默认只在同一作用域中用于择优。
    default_id = (get_app_setting(db, "default_provider", {}) or {}).get("provider_id")
    if default_id:
        candidates.sort(key=lambda p: provider_priority(p, int(default_id)))
    return candidates


def resolve_provider(
    db: Session,
    capability: str = "text",
    project_id: int | None = None,
    user_id: int | None = None,
    provider_id: int | None = None,
) -> ResolvedProvider:
    candidates = list_candidate_providers(db, project_id, user_id)
    selected_model = None
    if provider_id:
        chosen = next((p for p in candidates if p.id == provider_id), None)
        if chosen is None:
            chosen = db.get(ModelProvider, provider_id)
        if chosen is None:
            raise GatewayError("指定的模型供应商不存在", 400)
        if not _provider_supports(db, chosen, capability):
            raise GatewayError(f"指定的模型供应商不支持 {capability} 能力", 400)
        candidates = [chosen] + [p for p in candidates if p.id != chosen.id]
    candidates = [p for p in candidates if _provider_supports(db, p, capability)]
    if not candidates:
        raise GatewayError(f"未配置支持 {capability} 能力的模型供应商", 400)
    if not provider_id and user_id:
        selection = get_app_setting(db, f"model_selections:{user_id}", {}) or {}
        selection = selection.get(capability) or {}
        selected_provider_id = selection.get("provider_id")
        selected_provider = next((p for p in candidates if p.id == selected_provider_id), None)
        if selected_provider:
            # An applicable project provider remains an explicit project-level
            # override. Otherwise the user's per-capability choice takes priority
            # over automatic user/global provider ordering.
            has_project_override = any(p.scope == "project" for p in candidates)
            if not has_project_override or selected_provider.scope == "project":
                candidates.remove(selected_provider)
                candidates.insert(0, selected_provider)
                selected_model = selection.get("model_name")
    provider = candidates[0]
    api_key = decrypt_secret(provider.api_key_encrypted)
    return ResolvedProvider(
        provider=provider,
        model_name=selected_model or _resolve_model_name(db, provider, capability),
        api_key=api_key,
    )


def _provider_supports(db: Session, provider: ModelProvider, capability: str) -> bool:
    declared = provider.capabilities or []
    if declared:
        return capability in declared
    # Legacy/custom rows may only declare capability through model_configs.
    return db.query(ModelConfig.id).filter(
        ModelConfig.provider_id == provider.id,
        ModelConfig.capability == capability,
    ).first() is not None


def _headers(provider: ModelProvider, api_key: str) -> dict:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    for k, v in (provider.headers or {}).items():
        headers[str(k)] = str(v)
    return headers


def _endpoint(provider: ModelProvider, path: str) -> str:
    base = (provider.base_url or "").rstrip("/")
    if not base:
        raise GatewayError("模型供应商 base_url 未配置", 400)
    return f"{base}{path}"


async def chat_completion(
    resolved: ResolvedProvider,
    messages: list[dict],
    temperature: float = 0.7,
    max_tokens: int = 4096,
    stream: bool = False,
) -> str | AsyncIterator[str]:
    provider = resolved.provider
    if not resolved.api_key:
        raise GatewayError("该模型供应商未配置 API Key", 400)
    payload = {
        "model": resolved.model_name,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": stream,
    }
    url = _endpoint(provider, "/chat/completions")
    timeout = httpx.Timeout(provider.timeout_sec or 60, connect=15)

    if not stream:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, headers=_headers(provider, resolved.api_key), json=payload)
            if resp.status_code >= 400:
                raise GatewayError(f"模型调用失败({resp.status_code}): {resp.text[:300]}")
            data = resp.json()
        try:
            return data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError):
            raise GatewayError("模型返回格式异常")

    async def _gen() -> AsyncIterator[str]:
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream(
                "POST", url, headers=_headers(provider, resolved.api_key), json=payload
            ) as resp:
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode("utf-8", "ignore")
                    raise GatewayError(f"模型调用失败({resp.status_code}): {body[:300]}")
                async for line in resp.aiter_lines():
                    line = (line or "").strip()
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    content = delta.get("content")
                    if content:
                        yield content

    return _gen()


async def test_connection(resolved: ResolvedProvider, prompt: str = "你好，请回复 pong") -> dict:
    started = time.time()
    try:
        text = await chat_completion(
            resolved,
            [
                {"role": "system", "content": "你是连通性测试助手，只回复简短内容。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0,
            max_tokens=32,
        )
        return {
            "success": True,
            "latency_ms": int((time.time() - started) * 1000),
            "model": resolved.model_name,
            "reply": (text or "")[:200],
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "success": False,
            "latency_ms": int((time.time() - started) * 1000),
            "model": resolved.model_name,
            "error": str(exc),
        }


DASHSCOPE_BASE = "https://dashscope.aliyuncs.com/api/v1"


async def generate_image(resolved: ResolvedProvider, prompt: str, size: str = "1024x1024") -> str:
    """返回图片 URL（b64 也转 data url）；失败抛出 GatewayError 由调用方降级。

    阿里百炼的 OpenAI 兼容端点不支持 /images/generations，
    DashScope 平台走原生异步任务 API（提交 + 轮询）。
    """
    provider = resolved.provider
    if not resolved.api_key:
        raise GatewayError("该模型供应商未配置 API Key", 400)

    # Qwen Image is a multimodal-generation model; sending it to the legacy
    # Wanx text2image endpoint causes DashScope's InvalidParameter/url error.
    if (provider.platform or "").lower() == "bailian":
        model = (resolved.model_name or "").lower()
        if model.startswith("qwen-image"):
            return await _generate_image_qwen(resolved, prompt, size)
        return await _generate_image_dashscope(resolved, prompt, size)

    url = _endpoint(provider, "/images/generations")
    payload = {"model": resolved.model_name, "prompt": prompt, "n": 1, "size": size}
    timeout = httpx.Timeout(min(provider.timeout_sec or 120, 180), connect=15)
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(url, headers=_headers(provider, resolved.api_key), json=payload)
        if resp.status_code >= 400:
            raise GatewayError(f"图像生成失败({resp.status_code}): {resp.text[:200]}")
        data = resp.json()
    items = data.get("data") or []
    if not items:
        raise GatewayError("图像生成返回为空")
    item = items[0]
    if item.get("url"):
        return item["url"]
    if item.get("b64_json"):
        return f"data:image/png;base64,{item['b64_json']}"
    raise GatewayError("图像生成返回格式异常")


async def _generate_image_dashscope(resolved: ResolvedProvider, prompt: str, size: str) -> str:
    """DashScope 原生异步图像生成：提交任务 → 轮询 → 返回图片 URL。"""
    model = resolved.model_name or DEFAULT_MODELS["bailian"]["image"]
    dash_size = size.replace("x", "*")
    headers = {
        "Authorization": f"Bearer {resolved.api_key}",
        "X-DashScope-Async": "enable",
        "Content-Type": "application/json",
    }
    timeout = httpx.Timeout(min(resolved.provider.timeout_sec or 120, 180), connect=15)
    async with httpx.AsyncClient(timeout=timeout) as client:
        submit = await client.post(
            f"{DASHSCOPE_BASE}/services/aigc/text2image/image-synthesis",
            headers=headers,
            json={"model": model, "input": {"prompt": prompt}, "parameters": {"size": dash_size, "n": 1}},
        )
        if submit.status_code >= 400:
            raise GatewayError(f"图像任务提交失败({submit.status_code}): {submit.text[:200]}")
        output = (submit.json().get("output") or {})
        task_id = output.get("task_id")
        if not task_id:
            raise GatewayError(f"图像任务提交异常: {submit.text[:200]}")

        # 轮询任务状态（最多 ~150s）
        poll_interval = 2.5
        for _ in range(60):
            await asyncio.sleep(poll_interval)
            tr = await client.get(f"{DASHSCOPE_BASE}/tasks/{task_id}", headers={"Authorization": f"Bearer {resolved.api_key}"})
            if tr.status_code >= 400:
                raise GatewayError(f"图像任务查询失败({tr.status_code}): {tr.text[:300]}")
            td = tr.json().get("output") or {}
            status = td.get("task_status")
            if status == "SUCCEEDED":
                results = td.get("results") or []
                if results and results[0].get("url"):
                    return results[0]["url"]
                raise GatewayError(f"图像任务成功但无结果: {str(td)[:200]}")
            if status in ("FAILED", "CANCELED", "UNKNOWN"):
                raise GatewayError(f"图像任务失败: {td.get('code', '')} {td.get('message', '')[:200]}")
            poll_interval = min(poll_interval + 0.5, 5)
        raise GatewayError("图像任务轮询超时")


async def _generate_image_qwen(resolved: ResolvedProvider, prompt: str, size: str) -> str:
    """Qwen-Image synchronous multimodal-generation API (not Wanx text2image)."""
    if not resolved.api_key:
        raise GatewayError("该模型供应商未配置 API Key", 400)
    url = f"{DASHSCOPE_BASE}/services/aigc/multimodal-generation/generation"
    headers = {
        "Authorization": f"Bearer {resolved.api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": resolved.model_name,
        "input": {"messages": [{"role": "user", "content": [{"text": prompt}]}]},
        "parameters": {"size": size.replace("x", "*"), "n": 1},
    }
    timeout = httpx.Timeout(min(resolved.provider.timeout_sec or 180, 240), connect=15)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            response = await client.post(url, headers=headers, json=payload)
        except httpx.HTTPError as exc:
            raise GatewayError(f"Qwen 图像生成请求失败：{exc}") from exc
    if response.status_code >= 400:
        raise GatewayError(f"Qwen 图像生成失败({response.status_code}): {response.text[:500]}")
    try:
        data = response.json()
    except ValueError as exc:
        raise GatewayError("Qwen 图像生成返回了无法解析的响应") from exc

    output = data.get("output") or {}
    for choice in output.get("choices") or []:
        message = choice.get("message") or {}
        for item in message.get("content") or []:
            image_url = item.get("image") or item.get("url")
            if image_url:
                return image_url
    for item in output.get("results") or data.get("data") or []:
        image_url = item.get("url") or item.get("image")
        if image_url:
            return image_url
    raise GatewayError(f"Qwen 图像生成返回中没有图片地址: {str(output)[:300]}")


async def generate_asset_reference(resolved: ResolvedProvider, prompt: str, size: str = "720x1280") -> str:
    """资产参考图：默认 720x1280（wanx 宽高限制 512-1440 内）。"""
    return await generate_image(resolved, prompt, size)


def _cost_hint(provider: ModelProvider, capability: str, db: Session | None = None, model_name: str | None = None) -> dict:
    if db and model_name:
        config = db.query(ModelConfig).filter(
            ModelConfig.provider_id == provider.id,
            ModelConfig.capability == capability,
            ModelConfig.model_name == model_name,
        ).order_by(ModelConfig.priority.desc(), ModelConfig.id.asc()).first()
        model_hint = ((config.default_params or {}).get("cost_hint") or {}) if config else {}
        if model_hint:
            return model_hint
    hint = (provider.cost_hint or {}).get(capability)
    if hint:
        return hint
    return DEFAULT_COST_HINT.get(capability, {})


def estimate_text_cost(provider: ModelProvider, token_in: int, token_out: int) -> float:
    hint = _cost_hint(provider, "text")
    return money(
        token_in / 1000 * float(hint.get("input_per_1k", 0))
        + token_out / 1000 * float(hint.get("output_per_1k", 0))
    )


def record_usage(
    db: Session,
    provider: ModelProvider,
    capability: str,
    model_name: str,
    project_id: int | None = None,
    user_id: int | None = None,
    job_id: int | None = None,
    token_in: int = 0,
    token_out: int = 0,
    generated_sec: float = 0,
    estimated_cost: float | None = None,
) -> UsageLog:
    if estimated_cost is None:
        if capability == "text":
            hint = _cost_hint(provider, "text", db, model_name)
            estimated_cost = money(
                token_in / 1000 * float(hint.get("input_per_1k", 0))
                + token_out / 1000 * float(hint.get("output_per_1k", 0))
            )
        elif capability == "image":
            hint = _cost_hint(provider, "image", db, model_name)
            estimated_cost = money(float(hint.get("per_image", 0)))
        elif capability == "video":
            hint = _cost_hint(provider, "video", db, model_name)
            estimated_cost = money(generated_sec * float(hint.get("per_sec", 0)))
        elif capability == "tts":
            hint = _cost_hint(provider, "tts", db, model_name)
            estimated_cost = money(token_in / 1000 * float(hint.get("per_1k_chars", 0)))
        else:
            estimated_cost = 0.0
    log = UsageLog(
        project_id=project_id,
        user_id=user_id,
        job_id=job_id,
        provider_id=provider.id,
        model_name=model_name,
        capability=capability,
        token_in=token_in,
        token_out=token_out,
        generated_sec=generated_sec,
        estimated_cost=estimated_cost,
        currency="CNY",
    )
    db.add(log)
    db.commit()
    return log


def rough_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, int(len(text) / 1.7))
