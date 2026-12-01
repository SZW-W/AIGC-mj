import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..models import AuditLog, ModelConfig, ModelProvider, User
from ..security import decrypt_secret, encrypt_secret, mask_secret
from ..services import gateway
from ..utils import serialize

router = APIRouter(tags=["模型配置"])

PLATFORM_PRESETS = {
    "agnes": {
        "platform": "agnes",
        "name": "Agnes AI",
        "base_url": "https://apihub.agnes-ai.com/v1",
        "capabilities": ["text", "image", "video"],
        "models": {"text": "agnes-3.0-flash", "image": "agnes-image-1", "video": "agnes-video-1"},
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
        "capabilities": ["text", "image", "video"],
        "models": {"text": "MiniMax-M3.1-Flash", "image": "MiniMax-H3-Image", "video": "MiniMax-H3"},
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
        "models": {"text": "qwen-plus", "image": "wanx2.1-t2i-turbo", "video": "wan2.1-t2v-turbo", "tts": "cosyvoice-v2"},
        "docs": "https://docs.bailian.console.aliyun.com/zh/model-studio/get-api-key",
        "cost_hint": {
            "text": {"input_per_1k": 0.004, "output_per_1k": 0.012},
            "image": {"per_image": 0.1},
            "video": {"per_sec": 0.7},
        },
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


class DefaultIn(BaseModel):
    provider_id: int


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
    return [_provider_view(db, p) for p in rows]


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
    if provider.platform in PLATFORM_PRESETS and provider.scope == "global":
        raise HTTPException(
            status_code=400,
            detail={"code": "ERR_VALIDATION_FAILED", "message": "系统默认平台不可删除，可停用"},
        )
    db.query(ModelConfig).filter(ModelConfig.provider_id == provider_id).delete()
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
    return await gateway.test_connection(resolved, payload.test_prompt)


@router.get("/model-configs")
def list_configs(provider_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(ModelConfig).filter(ModelConfig.provider_id == provider_id).all()
    return [serialize(r) for r in rows]


@router.post("/model-configs")
def create_config(payload: ConfigIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    config = ModelConfig(
        provider_id=payload.provider_id,
        scope=payload.scope,
        project_id=payload.project_id,
        model_name=payload.model_name,
        capability=payload.capability,
        default_params=payload.default_params,
        priority=payload.priority,
    )
    db.add(config)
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
