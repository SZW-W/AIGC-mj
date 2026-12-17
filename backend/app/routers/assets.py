from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user, require_project_role
from ..models import Asset, AssetVersion, AuditLog, Project, User
from ..services import asset_service, gateway, storage, sync_service
from ..utils import serialize

router = APIRouter(prefix="/assets", tags=["资产库"])

ALLOWED_TYPES = ("character", "scene", "prop", "costume", "voice", "style", "reference", "bgm")


class AssetIn(BaseModel):
    project_id: int
    type: str
    name: str
    canonical_prompt: str = ""
    negative_prompt: str = ""
    reference_urls: list = []
    metadata: dict = {}
    source: str = "original"


class AssetPatch(BaseModel):
    name: str | None = None
    canonical_prompt: str | None = None
    negative_prompt: str | None = None
    reference_urls: list | None = None
    metadata: dict | None = None
    source: str | None = None
    status: str | None = None
    change_note: str = ""


class RollbackIn(BaseModel):
    version_id: int
    change_note: str = "回滚版本"


def _asset_detail(db: Session, asset: Asset) -> dict:
    from ..models import ShotAssetBinding

    data = serialize(asset)
    data["bound_shot_count"] = (
        db.query(ShotAssetBinding).filter(ShotAssetBinding.asset_id == asset.id).count()
    )
    return data


@router.get("")
def list_assets(
    project_id: int,
    type: str | None = None,
    status: str = Query(default="active"),
    keyword: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_project_role(db, project_id, user)
    query = db.query(Asset).filter(Asset.project_id == project_id)
    if status != "all":
        query = query.filter(Asset.status == status)
    if type and type != "all":
        query = query.filter(Asset.type == type)
    if keyword:
        query = query.filter(Asset.name.like(f"%{keyword}%"))
    rows = query.order_by(Asset.type.asc(), Asset.updated_at.desc()).all()
    from ..models import ShotAssetBinding

    result = []
    for asset in rows:
        item = serialize(asset)
        item["bound_shot_count"] = (
            db.query(ShotAssetBinding).filter(ShotAssetBinding.asset_id == asset.id).count()
        )
        result.append(item)
    return result


@router.post("")
def create_asset(payload: AssetIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_project_role(db, payload.project_id, user, ("owner", "editor"))
    if payload.type not in ALLOWED_TYPES:
        raise HTTPException(status_code=422, detail={"code": "ERR_VALIDATION_FAILED", "message": "资产类型不合法"})
    exists = (
        db.query(Asset)
        .filter(
            Asset.project_id == payload.project_id,
            Asset.type == payload.type,
            Asset.name == payload.name,
        )
        .first()
    )
    if exists:
        raise HTTPException(status_code=409, detail={"code": "ERR_ASSET_EXISTS", "message": "同名资产已存在"})
    project = db.get(Project, payload.project_id)
    asset = asset_service.create_asset(
        db,
        payload.project_id,
        payload.type,
        payload.name,
        user.id,
        canonical_prompt=payload.canonical_prompt,
        negative_prompt=payload.negative_prompt,
        reference_urls=payload.reference_urls,
        metadata=payload.metadata,
        source=payload.source,
        style_profile=project.style_profile if project else None,
    )
    db.add(
        AuditLog(
            project_id=payload.project_id, actor_id=user.id, action="asset.create",
            target_type="asset", target_id=asset.id, after_json=asset_service.asset_snapshot(asset),
        )
    )
    db.commit()
    return serialize(asset)


@router.get("/{asset_id}")
def get_asset(asset_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    asset = db.get(Asset, asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "资产不存在"})
    require_project_role(db, asset.project_id, user)
    return _asset_detail(db, asset)


@router.patch("/{asset_id}")
def update_asset(
    asset_id: int, payload: AssetPatch, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    asset = db.get(Asset, asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "资产不存在"})
    require_project_role(db, asset.project_id, user, ("owner", "editor"))
    if not payload.change_note:
        raise HTTPException(
            status_code=422, detail={"code": "ERR_VALIDATION_FAILED", "message": "修改说明 change_note 必填"}
        )
    before = asset_service.asset_snapshot(asset)
    changes = payload.model_dump(exclude_none=True)
    changes.pop("change_note", None)
    version = asset_service.update_asset(db, asset, changes, payload.change_note, user.id)
    impact = sync_service.compute_affected_shot_ids(db, asset.project_id, "asset", asset.id)
    db.add(
        AuditLog(
            project_id=asset.project_id, actor_id=user.id, action="asset.update",
            target_type="asset", target_id=asset.id,
            before_json=before, after_json=asset_service.asset_snapshot(asset),
        )
    )
    db.commit()
    return {
        "asset": serialize(asset),
        "version": serialize(version),
        "impact": {"affected_shot_count": len(impact), "affected_shot_ids": impact},
    }


@router.get("/{asset_id}/versions")
def list_versions(asset_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    asset = db.get(Asset, asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "资产不存在"})
    require_project_role(db, asset.project_id, user)
    rows = (
        db.query(AssetVersion)
        .filter(AssetVersion.asset_id == asset_id)
        .order_by(AssetVersion.version_no.desc())
        .all()
    )
    return [serialize(v) for v in rows]


@router.post("/{asset_id}/rollback")
def rollback_asset(
    asset_id: int, payload: RollbackIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    asset = db.get(Asset, asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "资产不存在"})
    require_project_role(db, asset.project_id, user, ("owner", "editor"))
    version = db.get(AssetVersion, payload.version_id)
    if not version or version.asset_id != asset_id:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "版本不存在"})
    snapshot = version.payload or {}
    changes = {
        "name": snapshot.get("name"),
        "canonical_prompt": snapshot.get("canonical_prompt"),
        "negative_prompt": snapshot.get("negative_prompt"),
        "reference_urls": snapshot.get("reference_urls"),
        "metadata": snapshot.get("metadata"),
    }
    new_version = asset_service.update_asset(db, asset, changes, payload.change_note, user.id)
    return {"asset": serialize(asset), "version": serialize(new_version)}


@router.post("/{asset_id}/references")
async def upload_reference(
    asset_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    asset = db.get(Asset, asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "资产不存在"})
    require_project_role(db, asset.project_id, user, ("owner", "editor"))
    content = await file.read()
    if len(content) > 20 * 1024 * 1024:
        raise HTTPException(status_code=413, detail={"code": "ERR_FILE_TOO_LARGE", "message": "文件不能超过 20MB"})
    ext = (file.filename or "png").rsplit(".", 1)[-1].lower()
    _, rel = storage.save_bytes(asset.project_id, f"assets/{asset.type}", content, ext)
    urls = list(asset.reference_urls or [])
    urls.append(rel)
    asset.reference_urls = urls
    db.commit()
    return {"asset": serialize(asset), "url": rel}


@router.post("/{asset_id}/generate-reference")
async def generate_reference(
    asset_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """AI 生成资产参考图：用 canonical_prompt 调当前默认图像模型，产物存本地并追加到 reference_urls。"""
    import httpx

    asset = db.get(Asset, asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "资产不存在"})
    require_project_role(db, asset.project_id, user, ("owner", "editor"))
    prompt = (asset.canonical_prompt or "").strip()
    if not prompt:
        raise HTTPException(status_code=400, detail={"code": "ERR_NO_PROMPT", "message": "该资产没有提示词，请先在编辑中填写"})

    project = db.get(Project, asset.project_id)
    resolved = gateway.resolve_provider(db, capability="image", project_id=asset.project_id, user_id=user.id)
    if not resolved or not resolved.api_key:
        raise HTTPException(status_code=400, detail={"code": "ERR_NO_PROVIDER", "message": "未配置可用的图像模型供应商"})

    # 类型化提示词，增强出图一致性
    type_zh = {"character": "角色立绘，三视图", "scene": "场景概念图", "prop": "道具设计图", "costume": "服装设计图", "voice": "", "style": "风格参考图"}.get(asset.type, "设计图")
    category_style = asset_service.style_for_asset(project.style_profile, asset.type)
    negative = (project.style_profile or {}).get("negative_prompt", "")
    full_prompt = f"{prompt}，画面统一风格：{category_style}，{type_zh}，高清细节" if type_zh else f"{prompt}，画面统一风格：{category_style}"
    if negative:
        full_prompt += f"。避免：{negative}"

    size = {"16:9": "1280x720", "1:1": "1024x1024"}.get(project.aspect_ratio or "9:16", "720x1280")
    try:
        url = await gateway.generate_asset_reference(resolved, full_prompt, size)
    except gateway.GatewayError as exc:
        raise HTTPException(status_code=502, detail={"code": "ERR_IMAGE_GEN", "message": str(exc.message)})

    # Count successful provider calls even when the provider returns a temporary
    # URL and local persistence later falls back to that URL.
    gateway.record_usage(
        db, resolved.provider, "image", resolved.model_name,
        project_id=asset.project_id, user_id=project.owner_id,
    )

    # 下载持久化到本地存储（OSS 临时链接 24h 失效）
    final_url = url
    if url.startswith("http"):
        try:
            async with httpx.AsyncClient(timeout=60) as client:
                resp = await client.get(url)
                if resp.status_code < 400:
                    _, rel = storage.save_bytes(asset.project_id, f"assets/{asset.type}", resp.content, "png")
                    final_url = rel
        except Exception:  # noqa: BLE001
            pass  # 保存失败则直接用临时 URL

    urls = list(asset.reference_urls or [])
    urls.insert(0, final_url)
    asset.reference_urls = urls
    db.add(AuditLog(project_id=asset.project_id, actor_id=user.id, action="asset.generate_reference", target_type="asset", target_id=asset.id, after_json={"url": final_url}))
    db.commit()
    return {"asset": serialize(asset), "url": final_url}


class BatchGenerateIn(BaseModel):
    project_id: int
    asset_ids: list[int] = []


@router.post("/generate-references/batch")
async def generate_references_batch(
    payload: BatchGenerateIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """批量 AI 生成参考图：不传 asset_ids 时默认处理项目内所有缺图且有提示词的资产。

    有限并发（同时 2 个 DashScope 任务），返回逐资产成功/失败明细。
    """
    import asyncio
    import httpx

    require_project_role(db, payload.project_id, user, ("owner", "editor"))
    project = db.get(Project, payload.project_id)
    if not project:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "项目不存在"})

    query = db.query(Asset).filter(
        Asset.project_id == payload.project_id,
        Asset.status == "active",
        Asset.type.notin_(("voice", "bgm")),
    )
    if payload.asset_ids:
        query = query.filter(Asset.id.in_(payload.asset_ids))
    assets = query.all()
    # 默认只处理缺图且有提示词的；指定 asset_ids 时只要有提示词即处理
    if payload.asset_ids:
        targets = [a for a in assets if (a.canonical_prompt or "").strip()]
    else:
        targets = [a for a in assets if not (a.reference_urls or []) and (a.canonical_prompt or "").strip()]

    if not targets:
        return {"ok": True, "total": 0, "results": [], "message": "没有需要生成的资产（缺图且有提示词）"}

    resolved = gateway.resolve_provider(db, capability="image", project_id=payload.project_id, user_id=user.id)
    if not resolved or not resolved.api_key:
        raise HTTPException(status_code=400, detail={"code": "ERR_NO_PROVIDER", "message": "未配置可用的图像模型供应商"})

    type_zh = {
        "character": "角色立绘，三视图", "scene": "场景概念图",
        "prop": "道具设计图", "costume": "服装设计图", "style": "风格参考图",
    }
    style_profile = project.style_profile or {}
    size = {"16:9": "1280x720", "1:1": "1024x1024"}.get(project.aspect_ratio or "9:16", "720x1280")
    sem = asyncio.Semaphore(2)
    results: list[dict] = []

    async def run_one(asset: Asset):
        category_style = asset_service.style_for_asset(style_profile, asset.type)
        full_prompt = f"{asset.canonical_prompt.strip()}，画面统一风格：{category_style}，{type_zh.get(asset.type, '设计图')}，高清细节"
        if style_profile.get("negative_prompt"):
            full_prompt += f"。避免：{style_profile['negative_prompt']}"
        async with sem:
            try:
                url = await gateway.generate_asset_reference(resolved, full_prompt, size)
                gateway.record_usage(
                    db, resolved.provider, "image", resolved.model_name,
                    project_id=payload.project_id, user_id=project.owner_id,
                )
                final_url = url
                if url.startswith("http"):
                    async with httpx.AsyncClient(timeout=60) as client:
                        resp = await client.get(url)
                        if resp.status_code < 400:
                            _, rel = storage.save_bytes(asset.project_id, f"assets/{asset.type}", resp.content, "png")
                            final_url = rel
                urls = list(asset.reference_urls or [])
                urls.insert(0, final_url)
                asset.reference_urls = urls
                db.commit()
                results.append({"asset_id": asset.id, "name": asset.name, "ok": True, "url": final_url})
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                results.append({"asset_id": asset.id, "name": asset.name, "ok": False, "error": str(exc)[:200]})

    await asyncio.gather(*(run_one(a) for a in targets))

    ok_count = sum(1 for r in results if r["ok"])
    db.add(AuditLog(project_id=payload.project_id, actor_id=user.id, action="asset.generate_reference_batch",
                    target_type="project", target_id=payload.project_id,
                    after_json={"total": len(results), "ok": ok_count}))
    db.commit()
    return {"ok": True, "total": len(results), "succeeded": ok_count, "failed": len(results) - ok_count, "results": results}


@router.delete("/{asset_id}")
def archive_asset(asset_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    asset = db.get(Asset, asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "资产不存在"})
    require_project_role(db, asset.project_id, user, ("owner", "editor"))
    asset.status = "archived"
    db.commit()
    return {"ok": True}


@router.get("/{asset_id}/impact")
def asset_impact(asset_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    asset = db.get(Asset, asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "资产不存在"})
    require_project_role(db, asset.project_id, user)
    affected = sync_service.compute_affected_shot_ids(db, asset.project_id, "asset", asset.id)
    return {"asset_id": asset_id, "affected_shot_count": len(affected), "affected_shot_ids": affected}
