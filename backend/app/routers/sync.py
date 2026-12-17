from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user, require_project_role
from ..models import AuditLog, Project, SyncBatch, User
from ..services import gateway, sync_service
from ..utils import serialize

router = APIRouter(prefix="/sync", tags=["同步引擎"])


class BatchIn(BaseModel):
    project_id: int
    trigger_type: str = "asset"
    trigger_id: int
    strategy: str = "confirm"


class PreviewIn(BaseModel):
    project_id: int
    trigger_type: str = "asset"
    trigger_id: int


@router.post("/preview")
def preview(payload: PreviewIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_project_role(db, payload.project_id, user)
    affected = sync_service.compute_affected_shot_ids(
        db, payload.project_id, payload.trigger_type, payload.trigger_id
    )
    resolved = None
    cost = 0.0
    try:
        resolved = gateway.resolve_provider(db, "image", project_id=payload.project_id, user_id=user.id)
        hint = (resolved.provider.cost_hint or {}).get("image") or gateway.DEFAULT_COST_HINT["image"]
        cost = round(len(affected) * float(hint.get("per_image", 0)), 2)
    except Exception:  # noqa: BLE001
        pass
    return {
        "affected_shot_count": len(affected),
        "affected_shot_ids": affected,
        "estimated_cost": cost,
        "estimated_minutes": round(len(affected) * 0.5, 1),
        "model": resolved.model_name if resolved else "",
    }


@router.post("/batches")
def create_batch(payload: BatchIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_project_role(db, payload.project_id, user, ("owner", "editor"))
    if payload.strategy not in ("auto", "confirm", "pin"):
        raise HTTPException(status_code=422, detail={"code": "ERR_VALIDATION_FAILED", "message": "同步策略不合法"})
    project = db.get(Project, payload.project_id)
    try:
        batch, affected = sync_service.create_sync_batch(
            db, project, user, payload.trigger_type, payload.trigger_id, payload.strategy
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=409, detail={"code": "ERR_SYNC_CONFLICT", "message": str(exc)}) from exc
    data = serialize(batch)
    data["affected_shot_ids"] = affected
    return data


@router.get("/batches")
def list_batches(
    project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    require_project_role(db, project_id, user)
    rows = db.query(SyncBatch).filter(SyncBatch.project_id == project_id).order_by(SyncBatch.id.desc()).all()
    return [serialize(r) for r in rows]


@router.get("/batches/{batch_id}")
def get_batch(batch_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    batch = db.get(SyncBatch, batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "同步批次不存在"})
    require_project_role(db, batch.project_id, user)
    return serialize(batch)


@router.post("/batches/{batch_id}/rollback")
def rollback(batch_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    batch = db.get(SyncBatch, batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "同步批次不存在"})
    require_project_role(db, batch.project_id, user, ("owner", "editor"))
    if batch.status == "ROLLED_BACK":
        return serialize(batch)
    rolled_back = sync_service.rollback_batch(db, batch)
    db.add(
        AuditLog(
            project_id=batch.project_id, actor_id=user.id, action="sync.rollback",
            target_type="sync_batch", target_id=batch.id,
            before_json={"status": "ROLLING_BACK"}, after_json={"status": rolled_back.status},
            sync_batch_id=batch.id,
        )
    )
    db.commit()
    return serialize(rolled_back)
