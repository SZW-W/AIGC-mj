from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user, require_project_role
from ..models import Asset, AssetVersion, AuditLog, User
from ..services import asset_service, storage, sync_service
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
