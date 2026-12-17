import asyncio

from fastapi import APIRouter, Depends, HTTPException
import httpx
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..models import AppSetting, AuditLog, ModelConfig, ModelProvider, UsageLog, User
from ..security import decrypt_secret, encrypt_secret, mask_secret
from ..services import gateway
from ..utils import serialize

router = APIRouter(tags=["模型配置"])

PLATFORM_PRESETS = {
    "deepseek": {
        "platform": "deepseek",
        "name": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "capabilities": ["text"],
        "models": {"text": "deepseek-chat"},
        "docs": "https://api-docs.deepseek.com/",
        "cost_hint": {"text": {"input_per_1k": 0.002, "output_per_1k": 0.008}},
    },
    "agnes": {
        "platform": "agnes",
        "name": "Agnes AI",
        "base_url": "https://apihub.agnes-ai.com/v1",
        "capabilities": ["text", "image", "video"],
        "models": {"text": "agnes-3.0-flash", "image": "agnes-image-2.5-flash", "video": "agnes-video-2.5-flash"},
        "docs": "https://www.agnes-ai.com/zh-Hans/docs/overview",
        "cost_hint": {
            "text": {"input_per_1k": 0.002, "output_per_1k": 0.006},
            "image": {"per_image": 0.08},
            "video": {"per_sec": 0.6},
        },
    },
    "minimax": {
        "platform": "minimax",
        "name": "MiniMax",
        "base_url": "https://api.minimax.cn/v1",
        "capabilities": ["text", "image", "video", "tts"],
        "models": {"text": "MiniMax-M3.1-Flash", "image": "MiniMax-H3-Image", "video": "MiniMax-H3", "tts": "speech-2.8-hd"},
        "docs": "https://platform.minimax.cn/docs/api-reference/api-overview",
        "cost_hint": {
            "text": {"input_per_1k": 0.001, "output_per_1k": 0.002},
            "image": {"per_image": 0.05},
            "video": {"per_sec": 0.5},
        },
    },
    "bailian": {
        "platform": "bailian",
        "name": "阿里百炼",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "capabilities": ["text", "image", "video", "tts"],
        "models": {"text": "qwen-plus", "image": "wanx2.1-t2i-turbo", "video": "wan2.6-t2v", "tts": "cosyvoice-v2"},
        "docs": "https://docs.bailian.console.aliyun.com/zh/model-studio/get-api-key",
        "cost_hint": {
            "text": {"input_per_1k": 0.004, "output_per_1k": 0.012},
            "image": {"per_image": 0.1},
            "video": {"per_sec": 0.7},
        },
    },
    "seedance": {
        "platform": "seedance",
        "name": "Seedance API",
        "base_url": "https://api.seedance.nz/v1",
        "capabilities": ["text", "image", "video", "tts"],
        "models": {},
        "docs": "https://api.seedance.nz",
        "cost_hint": {},
    },
}


class ProviderIn(BaseModel):
    name: str
    platform: str = "custom"
    base_url: str
    api_key: str = ""
    capabilities: list = ["text"]
    headers: dict = {}
    timeout_sec: int = 60
    retry_policy: dict = {"max_retry": 3, "backoff": "exponential"}
    rate_limit: dict = {"project_concurrency": 5, "user_concurrency": 20}
    cost_hint: dict = {}
    enabled: bool = True
    scope: str = "global"
    project_id: int | None = None


class ProviderPatch(BaseModel):
    name: str | None = None
    platform: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    capabilities: list | None = None
    headers: dict | None = None
    timeout_sec: int | None = None
    retry_policy: dict | None = None
    rate_limit: dict | None = None
    cost_hint: dict | None = None
    enabled: bool | None = None


class TestIn(BaseModel):
    test_prompt: str = "你好，请回复 pong"
    capability: str = "text"


class ConfigIn(BaseModel):
    provider_id: int
    model_name: str
    capability: str = "text"
    default_params: dict = {}
    priority: int = 0
    scope: str = "global"
    project_id: int | None = None


class ConfigPatch(BaseModel):
    model_name: str | None = None
    capability: str | None = None
    priority: int | None = None
    default_params: dict | None = None


class DefaultIn(BaseModel):
    provider_id: int


class ProviderOrderIn(BaseModel):
    provider_ids: list[int]


class CapabilityModelIn(BaseModel):
    provider_id: int | None = None
    model_name: str | None = None


CAPABILITIES = ("text", "image", "video", "tts")


def _selection_key(user_id: int) -> str:
    return f"model_selections:{user_id}"


def _provider_view(db: Session, provider: ModelProvider) -> dict:
    data = serialize(provider)
    data["api_key_masked"] = mask_secret(decrypt_secret(provider.api_key_encrypted))
    data["has_api_key"] = bool(provider.api_key_encrypted)
    data.pop("api_key_encrypted", None)
    configs = db.query(ModelConfig).filter(ModelConfig.provider_id == provider.id).all()
    data["models"] = [serialize(c) for c in configs]
    return data


@router.get("/model-providers/platforms")
def platform_presets(user: User = Depends(get_current_user)):
    return PLATFORM_PRESETS


@router.get("/model-providers")
def list_providers(
    project_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    query = db.query(ModelProvider).filter(
        (ModelProvider.scope == "global")
        | (ModelProvider.scope == "user") & (ModelProvider.owner_id == user.id)
    )
    if project_id:
        query = db.query(ModelProvider).filter(
            (ModelProvider.scope == "global")
            | (ModelProvider.scope == "user") & (ModelProvider.owner_id == user.id)
            | (ModelProvider.scope == "project") & (ModelProvider.project_id == project_id)
        )
    rows = query.order_by(ModelProvider.id.asc()).all()
    saved_order = gateway.get_app_setting(db, f"provider_order:{user.id}", []) or []
    order_rank = {int(provider_id): index for index, provider_id in enumerate(saved_order)}
    rows.sort(key=lambda provider: (order_rank.get(provider.id, len(order_rank)), provider.id))
    return [_provider_view(db, p) for p in rows]


@router.put("/model-providers/order")
def save_provider_order(
    payload: ProviderOrderIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    query = db.query(ModelProvider).filter(
        (ModelProvider.scope == "global")
        | ((ModelProvider.scope == "user") & (ModelProvider.owner_id == user.id))
    )
    available_ids = {row[0] for row in query.with_entities(ModelProvider.id).all()}
    requested = list(dict.fromkeys(payload.provider_ids))
    if any(provider_id not in available_ids for provider_id in requested):
        raise HTTPException(status_code=400, detail={"code": "ERR_VALIDATION_FAILED", "message": "排序列表包含不可访问的供应商"})
    ordered_ids = requested + sorted(available_ids.difference(requested))
    gateway.set_app_setting(db, f"provider_order:{user.id}", ordered_ids)
    return {"provider_ids": ordered_ids}


@router.post("/model-providers")
def create_provider(payload: ProviderIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    provider = ModelProvider(
        scope=payload.scope,
        owner_id=user.id if payload.scope == "user" else None,
        project_id=payload.project_id,
        name=payload.name,
        platform=payload.platform,
        base_url=payload.base_url,
        api_key_encrypted=encrypt_secret(payload.api_key),
        capabilities=payload.capabilities,
        headers=payload.headers,
        timeout_sec=payload.timeout_sec,
        retry_policy=payload.retry_policy,
        rate_limit=payload.rate_limit,
        cost_hint=payload.cost_hint,
        enabled=payload.enabled,
    )
    db.add(provider)
    db.commit()
    db.refresh(provider)
    for capability, model_name in (PLATFORM_PRESETS.get(payload.platform, {}).get("models") or {}).items():
        if capability in (payload.capabilities or []) and not db.query(ModelConfig).filter(
            ModelConfig.provider_id == provider.id, ModelConfig.capability == capability
        ).first():
            db.add(
                ModelConfig(
                    provider_id=provider.id, scope=payload.scope, model_name=model_name,
                    capability=capability, priority=0,
                )
            )
    db.commit()
    db.add(
        AuditLog(project_id=None, actor_id=user.id, action="model_provider.create",
                 target_type="model_provider", target_id=provider.id, after_json={"name": provider.name})
    )
    db.commit()
    return _provider_view(db, provider)


@router.patch("/model-providers/{provider_id}")
def update_provider(
    provider_id: int, payload: ProviderPatch, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    provider = db.get(ModelProvider, provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "供应商不存在"})
    data = payload.model_dump(exclude_none=True)
    api_key = data.pop("api_key", None)
    for field, value in data.items():
        setattr(provider, field, value)
    if api_key is not None:
        provider.api_key_encrypted = encrypt_secret(api_key)
    db.commit()
    db.refresh(provider)
    return _provider_view(db, provider)


@router.delete("/model-providers/{provider_id}")
def delete_provider(provider_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    provider = db.get(ModelProvider, provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "供应商不存在"})
    if provider.scope == "global" and user.role != "admin":
        raise HTTPException(status_code=403, detail={"code": "ERR_FORBIDDEN", "message": "只有管理员可以删除全局供应商"})
    if provider.scope == "user" and provider.owner_id != user.id and user.role != "admin":
        raise HTTPException(status_code=403, detail={"code": "ERR_FORBIDDEN", "message": "只能删除自己创建的供应商"})
    if provider.scope == "project" and user.role != "admin":
        raise HTTPException(status_code=403, detail={"code": "ERR_FORBIDDEN", "message": "只有管理员可以删除项目级供应商"})
    db.query(ModelConfig).filter(ModelConfig.provider_id == provider_id).delete()
    # Keep historical usage/cost reports while detaching the provider record.
    db.query(UsageLog).filter(UsageLog.provider_id == provider_id).update(
        {UsageLog.provider_id: None}, synchronize_session=False
    )
    default = gateway.get_app_setting(db, "default_provider", {}) or {}
    if default.get("provider_id") == provider_id:
        gateway.set_app_setting(db, "default_provider", {})
    for setting in db.query(AppSetting).filter(AppSetting.key.like("model_selections:%")).all():
        selections = setting.value or {}
        cleaned = {capability: selection for capability, selection in selections.items()
                   if selection.get("provider_id") != provider_id}
        if cleaned != selections:
            setting.value = cleaned
    db.delete(provider)
    db.commit()
    return {"ok": True}


@router.post("/model-providers/{provider_id}/test")
async def test_provider(
    provider_id: int, payload: TestIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    provider = db.get(ModelProvider, provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "供应商不存在"})
    resolved = gateway.ResolvedProvider(
        provider=provider,
        model_name=gateway._resolve_model_name(db, provider, payload.capability),
        api_key=decrypt_secret(provider.api_key_encrypted),
    )
    if not resolved.api_key:
        return {"success": False, "error": "未配置 API Key", "model": resolved.model_name, "latency_ms": 0}
    if provider.platform == "seedance":
        started = asyncio.get_running_loop().time()
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(min(provider.timeout_sec or 30, 45), connect=10)) as client:
                response = await client.get(
                    (provider.base_url or "").rstrip("/") + "/models",
                    headers={"Authorization": f"Bearer {resolved.api_key}", **(provider.headers or {})},
                )
            if response.status_code >= 400:
                return {"success": False, "error": f"API 返回 HTTP {response.status_code}: {response.text[:300]}",
                        "model": resolved.model_name, "latency_ms": int((asyncio.get_running_loop().time() - started) * 1000)}
            body = response.json()
            models = body.get("data", []) if isinstance(body, dict) else []
            return {"success": True, "model": resolved.model_name, "models_found": len(models),
                    "latency_ms": int((asyncio.get_running_loop().time() - started) * 1000),
                    "reply": f"API Key 验证通过，模型列表返回 {len(models)} 项"}
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": str(exc)[:300], "model": resolved.model_name,
                    "latency_ms": int((asyncio.get_running_loop().time() - started) * 1000)}
    return await gateway.test_connection(resolved, payload.test_prompt)


def _infer_capabilities(model_name: str, model: dict | None = None) -> list[str]:
    """Infer app capabilities from a model ID and any modality metadata.

    OpenAI-compatible gateways often return only an ID in /models, but some
    include `type`, `capability`, `modalities`, or input/output modality fields.
    Honor those where possible, then use conservative ID patterns as fallback.
    """
    model = model or {}
    name = model_name.lower().replace("_", "-")
    description = " ".join(str(model.get(key, "")) for key in (
        "type", "task", "capability", "description", "name", "owned_by",
    )).lower().replace("_", "-")
    declared = []
    for key in ("capabilities", "modalities", "input_modalities", "output_modalities"):
        value = model.get(key)
        if isinstance(value, str):
            declared.extend(value.lower().replace("/", ",").split(","))
        elif isinstance(value, (list, tuple, set)):
            declared.extend(str(item).lower() for item in value)
    declared_text = " ".join(declared + [description])
    inferred: list[str] = []

    has_video = any(token in f"{name} {declared_text}" for token in (
        "video", "t2v", "i2v", "v2v", "wan2", "kling-", "sora-", "veo-",
        "minimax-h3-ow-", "minimax-h3-comfyui", "seedance-1.", "seedance-2.",
        "text-to-video", "image-to-video",
    ))
    if name == "minimax-h3":
        has_video = True
    has_image = any(token in f"{name} {declared_text}" for token in (
        "wanx", "stable-diffusion", "image", "kolors", "z-image", "seedream",
        "t2i", "i2i", "text-to-image", "image-generation", "minimax-h3-image",
    )) and not has_video
    speech_output = any(token in f"{name} {declared_text}" for token in (
        "cosyvoice", "qwen-tts", "sambert", "speech", "voice", "-tts", "/tts",
        "text-to-audio", "text-to-speech", "tts", "audio-generation",
    ))
    speech_input_only = any(token in f"{name} {declared_text}" for token in (
        "whisper", "asr", "transcription", "speech-to-text", "audio-input",
    )) and not speech_output

    # Declared modality metadata can say only "audio". Treat that as TTS only
    # when the model is not an ASR/transcription model and is not music-only.
    if ("audio" in declared_text or "audio" in name) and not speech_input_only and not any(
        token in f"{name} {declared_text}" for token in ("music", "separation", "embedding")
    ):
        speech_output = True
    if has_image:
        inferred.append("image")
    if has_video:
        inferred.append("video")
    if speech_output and not any(token in name for token in ("video-dubbing", "video-voice-over")):
        inferred.append("tts")

    non_generation = any(token in f"{name} {declared_text}" for token in (
        "embedding", "rerank", "moderation", "whisper", "asr", "transcription",
        "music", "separation",
    ))
    explicit_text = not (has_image or has_video or speech_output) and any(
        token in declared_text for token in ("text", "chat", "llm", "language")
    )
    if explicit_text or (not inferred and not non_generation):
        inferred.append("text")
    return inferred


@router.post("/model-providers/{provider_id}/discover-models")
async def discover_models(
    provider_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    """Query an OpenAI-compatible /models endpoint and register recognizable models.

    Some providers (notably DashScope image/video/speech) omit non-chat models
    from /models; their preset model ids remain available for manual entry.
    """
    provider = db.get(ModelProvider, provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "供应商不存在"})
    if not provider.enabled:
        raise HTTPException(status_code=400, detail={"code": "ERR_VALIDATION_FAILED", "message": "请先启用供应商"})
    api_key = decrypt_secret(provider.api_key_encrypted)
    if not api_key:
        raise HTTPException(status_code=400, detail={"code": "ERR_VALIDATION_FAILED", "message": "请先配置 API Key"})
    url = (provider.base_url or "").rstrip("/") + "/models"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(min(provider.timeout_sec or 30, 45), connect=10)) as client:
            response = await client.get(url, headers={"Authorization": f"Bearer {api_key}", **(provider.headers or {})})
        if response.status_code >= 400:
            raise HTTPException(status_code=502, detail={"code": "ERR_UPSTREAM", "message": f"模型列表查询失败 ({response.status_code})：{response.text[:180]}"})
        body = response.json()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail={"code": "ERR_UPSTREAM", "message": f"无法查询模型列表：{str(exc)[:180]}"}) from exc
    rows = body.get("data", []) if isinstance(body, dict) else []
    models_by_name = {
        str(row.get("id", "")).strip(): row
        for row in rows if isinstance(row, dict) and row.get("id")
    }
    model_names = sorted(models_by_name)
    provider_configs = db.query(ModelConfig).filter(ModelConfig.provider_id == provider.id).all()
    existing = {(item.capability, item.model_name) for item in provider_configs}
    configs_by_name: dict[str, list[ModelConfig]] = {}
    for item in provider_configs:
        configs_by_name.setdefault(item.model_name, []).append(item)
    added = []
    for name in model_names:
        inferred = [capability for capability in _infer_capabilities(name, models_by_name[name])
                    if capability in (provider.capabilities or [])]
        if provider.platform == "seedance":
            # Seedance is a multi-model gateway; reconcile stale auto-discovered
            # classifications when refreshing its catalog (e.g. text IDs that
            # were previously incorrectly shown as video models).
            for stale in configs_by_name.get(name, []):
                if stale.capability not in inferred:
                    db.delete(stale)
                    existing.discard((stale.capability, name))
        for capability in inferred:
            if (capability, name) in existing:
                continue
            config = ModelConfig(provider_id=provider.id, scope=provider.scope, model_name=name, capability=capability, priority=0)
            db.add(config)
            added.append({"model_name": name, "capability": capability})
            existing.add((capability, name))
    db.commit()
    return {"found": len(model_names), "added": added, "models": model_names,
            "note": "已按模型 ID 识别能力，并仅添加该供应商启用的能力；未识别的模型可在模型目录中手动维护。"}


@router.get("/model-configs")
def list_configs(provider_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(ModelConfig).filter(ModelConfig.provider_id == provider_id).all()
    return [serialize(r) for r in rows]


@router.post("/model-configs")
def create_config(payload: ConfigIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if payload.capability not in CAPABILITIES:
        raise HTTPException(status_code=400, detail={"code": "ERR_VALIDATION_FAILED", "message": "未知模型能力"})
    provider = db.get(ModelProvider, payload.provider_id)
    if not provider or payload.capability not in (provider.capabilities or []):
        raise HTTPException(status_code=400, detail={"code": "ERR_VALIDATION_FAILED", "message": "供应商未启用该能力"})
    name = payload.model_name.strip()
    if not name:
        raise HTTPException(status_code=400, detail={"code": "ERR_VALIDATION_FAILED", "message": "模型名称不能为空"})
    existing = db.query(ModelConfig).filter(
        ModelConfig.provider_id == payload.provider_id,
        ModelConfig.capability == payload.capability,
        ModelConfig.model_name == name,
    ).first()
    if existing:
        return serialize(existing)
    config = ModelConfig(
        provider_id=payload.provider_id,
        scope=payload.scope,
        project_id=payload.project_id,
        model_name=name,
        capability=payload.capability,
        default_params=payload.default_params,
        priority=payload.priority,
    )
    db.add(config)
    db.commit()
    db.refresh(config)
    return serialize(config)


@router.patch("/model-configs/{config_id}")
def update_config(config_id: int, payload: ConfigPatch, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    config = db.get(ModelConfig, config_id)
    if not config:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "模型配置不存在"})
    data = payload.model_dump(exclude_none=True)
    if "capability" in data and data["capability"] not in CAPABILITIES:
        raise HTTPException(status_code=400, detail={"code": "ERR_VALIDATION_FAILED", "message": "未知模型能力"})
    if data.get("capability", config.capability) not in (db.get(ModelProvider, config.provider_id).capabilities or []):
        raise HTTPException(status_code=400, detail={"code": "ERR_VALIDATION_FAILED", "message": "供应商未启用该能力"})
    if "model_name" in data:
        data["model_name"] = data["model_name"].strip()
        if not data["model_name"]:
            raise HTTPException(status_code=400, detail={"code": "ERR_VALIDATION_FAILED", "message": "模型名称不能为空"})
    for key, value in data.items():
        setattr(config, key, value)
    db.commit()
    db.refresh(config)
    return serialize(config)


@router.delete("/model-configs/{config_id}")
def delete_config(config_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    config = db.get(ModelConfig, config_id)
    if not config:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "模型配置不存在"})
    db.delete(config)
    db.commit()
    return {"ok": True}


@router.get("/settings/default-provider")
def get_default_provider(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    setting = gateway.get_app_setting(db, "default_provider", {}) or {}
    provider_id = setting.get("provider_id")
    provider = db.get(ModelProvider, provider_id) if provider_id else None
    return {"provider_id": provider_id, "name": provider.name if provider else "", "platform": provider.platform if provider else ""}


@router.put("/settings/default-provider")
def set_default_provider(payload: DefaultIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    provider = db.get(ModelProvider, payload.provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "供应商不存在"})
    gateway.set_app_setting(db, "default_provider", {"provider_id": provider.id, "platform": provider.platform})
    db.add(
        AuditLog(actor_id=user.id, action="model_provider.set_default",
                 target_type="model_provider", target_id=provider.id, after_json={"platform": provider.platform})
    )
    db.commit()
    return {"provider_id": provider.id, "name": provider.name, "platform": provider.platform}


@router.get("/settings/model-selections")
def get_model_selections(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Return per-capability model choices and the models the current user can select."""
    saved = gateway.get_app_setting(db, _selection_key(user.id), {}) or {}
    providers = db.query(ModelProvider).filter(
        ModelProvider.enabled.is_(True),
        ((ModelProvider.scope == "global")
         | ((ModelProvider.scope == "user") & (ModelProvider.owner_id == user.id))),
    ).order_by(ModelProvider.id.asc()).all()
    options = []
    for provider in providers:
        for config in db.query(ModelConfig).filter(ModelConfig.provider_id == provider.id).all():
            if config.capability in CAPABILITIES and config.model_name:
                options.append({
                    "provider_id": provider.id,
                    "provider_name": provider.name,
                    "platform": provider.platform,
                    "capability": config.capability,
                    "model_name": config.model_name,
                    "has_api_key": bool(provider.api_key_encrypted),
                    "scope": provider.scope,
                })
    selections = {}
    for capability in CAPABILITIES:
        value = saved.get(capability) or {}
        match = next((item for item in options if item["capability"] == capability
                      and item["provider_id"] == value.get("provider_id")
                      and item["model_name"] == value.get("model_name")), None)
        selections[capability] = match
    return {"selections": selections, "options": options}


@router.put("/settings/model-selections/{capability}")
def set_model_selection(
    capability: str, payload: CapabilityModelIn,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    if capability not in CAPABILITIES:
        raise HTTPException(status_code=400, detail={"code": "ERR_VALIDATION_FAILED", "message": "未知模型能力"})
    saved = gateway.get_app_setting(db, _selection_key(user.id), {}) or {}
    if payload.provider_id is None:
        saved.pop(capability, None)
        gateway.set_app_setting(db, _selection_key(user.id), saved)
        return {"capability": capability, "selection": None}
    provider = db.get(ModelProvider, payload.provider_id)
    if (not provider or not provider.enabled
            or not (provider.scope == "global" or (provider.scope == "user" and provider.owner_id == user.id))):
        raise HTTPException(status_code=400, detail={"code": "ERR_VALIDATION_FAILED", "message": "供应商不可用或无权使用"})
    if capability not in (provider.capabilities or []):
        raise HTTPException(status_code=400, detail={"code": "ERR_VALIDATION_FAILED", "message": "该供应商未声明此能力"})
    configs = db.query(ModelConfig).filter(
        ModelConfig.provider_id == provider.id, ModelConfig.capability == capability
    ).all()
    config = next((item for item in configs if item.model_name == payload.model_name), None)
    if config is None:
        raise HTTPException(status_code=400, detail={"code": "ERR_VALIDATION_FAILED", "message": "所选模型未配置或能力不匹配"})
    if not provider.api_key_encrypted:
        raise HTTPException(status_code=400, detail={"code": "ERR_VALIDATION_FAILED", "message": "请先配置该供应商的 API Key"})
    saved[capability] = {"provider_id": provider.id, "model_name": config.model_name}
    gateway.set_app_setting(db, _selection_key(user.id), saved)
    db.add(AuditLog(actor_id=user.id, action="model_provider.set_capability_model",
                    target_type="model_provider", target_id=provider.id,
                    after_json={"capability": capability, "model_name": config.model_name}))
    db.commit()
    return {"capability": capability, "selection": {"provider_id": provider.id, "model_name": config.model_name}}
