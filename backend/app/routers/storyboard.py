from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user, require_project_role
from ..models import (
    Asset,
    Episode,
    Project,
    Script,
    Shot,
    ShotAssetBinding,
    Storyboard,
    User,
)
from ..services import storyboard_service
from ..utils import serialize

router = APIRouter(tags=["分镜与故事板"])


class GenerateIn(BaseModel):
    script_id: int
    episode_id: int | None = None
    params: dict = {}


class ShotPatch(BaseModel):
    duration_sec: float | None = None
    shot_size: str | None = None
    camera_move: str | None = None
    action: str | None = None
    dialogue: str | None = None
    status: str | None = None
    dirty: bool | None = None


class BindingIn(BaseModel):
    asset_id: int
    role: str = "support"
    locked: bool = False


class PinIn(BaseModel):
    locked: bool = True


def _shot_detail(db: Session, shot: Shot) -> dict:
    data = serialize(shot)
    bindings = db.query(ShotAssetBinding).filter(ShotAssetBinding.shot_id == shot.id).all()
    items = []
    for b in bindings:
        asset = db.get(Asset, b.asset_id)
        item = serialize(b)
        item["asset"] = serialize(asset) if asset else None
        items.append(item)
    data["bindings"] = items
    return data


@router.post("/storyboards/generate")
def generate_storyboard(
    payload: GenerateIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    script = db.get(Script, payload.script_id)
    if not script:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "剧本不存在"})
    require_project_role(db, script.project_id, user, ("owner", "editor"))
    project = db.get(Project, script.project_id)
    episodes_query = db.query(Episode).filter(Episode.script_id == script.id)
    if payload.episode_id:
        episodes_query = episodes_query.filter(Episode.id == payload.episode_id)
    episodes = episodes_query.order_by(Episode.episode_no.asc()).all()
    if not episodes:
        raise HTTPException(status_code=422, detail={"code": "ERR_VALIDATION_FAILED", "message": "请先生成分集剧本"})
    results = []
    for episode in episodes:
        try:
            storyboard, shots = storyboard_service.generate_storyboard_for_episode(
                db, project, episode, user.id, payload.params
            )
        except storyboard_service.ShotValidationError as exc:
            raise HTTPException(
                status_code=422, detail={"code": "ERR_VALIDATION_FAILED", "message": str(exc)}
            ) from exc
        results.append(
            {
                "storyboard": serialize(storyboard),
                "episode": serialize(episode),
                "shot_count": len(shots),
            }
        )
    return {"items": results, "total_shots": sum(r["shot_count"] for r in results)}


@router.get("/projects/{project_id}/storyboards")
def list_storyboards(project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_project_role(db, project_id, user)
    boards = (
        db.query(Storyboard).filter(Storyboard.project_id == project_id).order_by(Storyboard.id.desc()).all()
    )
    out = []
    seen = set()
    for b in boards:
        if b.episode_id in seen:
            continue
        seen.add(b.episode_id)
        episode = db.get(Episode, b.episode_id)
        item = serialize(b)
        item["episode"] = serialize(episode) if episode else None
        item["shot_count"] = db.query(Shot).filter(Shot.storyboard_id == b.id).count()
        out.append(item)
    return out


@router.get("/storyboards/{storyboard_id}")
def get_storyboard(storyboard_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    storyboard = db.get(Storyboard, storyboard_id)
    if not storyboard:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "故事板不存在"})
    require_project_role(db, storyboard.project_id, user)
    shots = (
        db.query(Shot).filter(Shot.storyboard_id == storyboard_id).order_by(Shot.shot_no.asc()).all()
    )
    data = serialize(storyboard)
    data["shots"] = [_shot_detail(db, s) for s in shots]
    return data


@router.get("/shots")
def list_shots(
    project_id: int,
    episode_id: int | None = None,
    storyboard_id: int | None = None,
    status: str | None = None,
    dirty: bool | None = None,
    page: int = 1,
    page_size: int = 200,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_project_role(db, project_id, user)
    query = db.query(Shot).filter(Shot.project_id == project_id)
    if episode_id:
        query = query.filter(Shot.episode_id == episode_id)
    if storyboard_id:
        query = query.filter(Shot.storyboard_id == storyboard_id)
    if status:
        query = query.filter(Shot.status == status)
    if dirty is not None:
        query = query.filter(Shot.dirty.is_(dirty))
    total = query.count()
    shots = (
        query.order_by(Shot.shot_no.asc())
        .offset(max(0, (page - 1) * page_size))
        .limit(page_size)
        .all()
    )
    return {"items": [_shot_detail(db, s) for s in shots], "total": total}


@router.patch("/shots/{shot_id}")
def patch_shot(
    shot_id: int, payload: ShotPatch, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    shot = db.get(Shot, shot_id)
    if not shot:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "镜头不存在"})
    require_project_role(db, shot.project_id, user, ("owner", "editor"))
    for field, value in payload.model_dump(exclude_none=True).items():
        setattr(shot, field, value)
    project = db.get(Project, shot.project_id)
    storyboard_service.rebuild_shot_prompt(db, project, shot)
    db.commit()
    db.refresh(shot)
    return _shot_detail(db, shot)


@router.post("/shots/{shot_id}/bindings")
def add_binding(
    shot_id: int, payload: BindingIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    shot = db.get(Shot, shot_id)
    if not shot:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "镜头不存在"})
    require_project_role(db, shot.project_id, user, ("owner", "editor"))
    asset = db.get(Asset, payload.asset_id)
    if not asset or asset.project_id != shot.project_id:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "资产不存在"})
    existing = (
        db.query(ShotAssetBinding)
        .filter(
            ShotAssetBinding.shot_id == shot_id,
            ShotAssetBinding.asset_id == payload.asset_id,
            ShotAssetBinding.role == payload.role,
        )
        .first()
    )
    if existing:
        existing.asset_version_id = asset.current_version_id
        existing.locked = payload.locked
        binding = existing
    else:
        binding = ShotAssetBinding(
            shot_id=shot_id,
            asset_id=asset.id,
            asset_version_id=asset.current_version_id,
            role=payload.role,
            locked=payload.locked,
        )
        db.add(binding)
    if shot.status == "draft":
        shot.status = "ready"
    db.commit()
    db.refresh(shot)
    return _shot_detail(db, shot)


@router.delete("/shots/{shot_id}/bindings/{binding_id}")
def remove_binding(
    shot_id: int, binding_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    shot = db.get(Shot, shot_id)
    if not shot:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "镜头不存在"})
    require_project_role(db, shot.project_id, user, ("owner", "editor"))
    binding = db.get(ShotAssetBinding, binding_id)
    if not binding or binding.shot_id != shot_id:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "绑定不存在"})
    db.delete(binding)
    db.commit()
    return {"ok": True}


@router.post("/shots/{shot_id}/pin")
def pin_shot(
    shot_id: int, payload: PinIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    shot = db.get(Shot, shot_id)
    if not shot:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "镜头不存在"})
    require_project_role(db, shot.project_id, user, ("owner", "editor"))
    bindings = db.query(ShotAssetBinding).filter(ShotAssetBinding.shot_id == shot_id).all()
    for b in bindings:
        b.locked = payload.locked
    db.commit()
    return {"shot_id": shot_id, "locked": payload.locked, "bindings": len(bindings)}
