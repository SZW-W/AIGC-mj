from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user, require_project_role
from ..models import (
    Asset,
    AssetVersion,
    AuditLog,
    CanvasGraph,
    Clip,
    EntityDraft,
    Episode,
    ExportPackage,
    GenerationJob,
    ModelConfig,
    ModelProvider,
    Project,
    ProjectMember,
    PromptTemplate,
    Scene,
    Script,
    Shot,
    ShotAssetBinding,
    Storyboard,
    SyncBatch,
    Timeline,
    TimelineClip,
    TimelineTrack,
    UsageLog,
    User,
)
from ..utils import serialize

router = APIRouter(prefix="/projects", tags=["项目"])


class ProjectIn(BaseModel):
    name: str
    mode: str = "pipeline"
    aspect_ratio: str = "9:16"
    episode_count: int = 30
    episode_duration_sec: int = 90
    style_profile: dict = {}


class ProjectPatch(BaseModel):
    name: str | None = None
    mode: str | None = None
    aspect_ratio: str | None = None
    episode_count: int | None = None
    episode_duration_sec: int | None = None
    style_profile: dict | None = None
    status: str | None = None


class MemberIn(BaseModel):
    email: str
    role: str = "editor"


class MemberPatch(BaseModel):
    role: str


def _role_of(db: Session, project: Project, user: User) -> str:
    if project.owner_id == user.id:
        return "owner"
    m = (
        db.query(ProjectMember)
        .filter(ProjectMember.project_id == project.id, ProjectMember.user_id == user.id)
        .first()
    )
    if m:
        return m.role
    return "admin" if user.role == "admin" else "viewer"


def _project_row(db: Session, project: Project, role: str) -> dict:
    data = serialize(project)
    data["role"] = role
    data["episode_total"] = db.query(Episode).filter(Episode.project_id == project.id).count()
    data["asset_count"] = db.query(Asset).filter(Asset.project_id == project.id).count()
    data["shot_count"] = db.query(Shot).filter(Shot.project_id == project.id).count()
    data["job_count"] = db.query(GenerationJob).filter(GenerationJob.project_id == project.id).count()
    return data


@router.get("/trash")
def list_trash(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = (
        db.query(Project)
        .filter(Project.owner_id == user.id, Project.status == "deleted")
        .order_by(Project.deleted_at.desc())
        .all()
    )
    out = []
    for p in rows:
        days_left = 30
        if p.deleted_at:
            days_left = max(0, 30 - (datetime.now() - p.deleted_at).days)
        item = serialize(p)
        item["days_left"] = days_left
        out.append(item)
    return out


@router.post("/trash/{project_id}/restore")
def restore_project(project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    project = db.get(Project, project_id)
    if not project or project.owner_id != user.id:
        raise HTTPException(status_code=404, detail={"code": "ERR_PROJECT_NOT_FOUND", "message": "项目不存在"})
    project.status = "active"
    project.deleted_at = None
    db.commit()
    return serialize(project)


@router.delete("/trash/{project_id}")
def purge_project(project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    project = db.get(Project, project_id)
    if not project or project.owner_id != user.id:
        raise HTTPException(status_code=404, detail={"code": "ERR_PROJECT_NOT_FOUND", "message": "项目不存在"})

    # 按外键依赖从叶子到根逐层清理，避免 1451 外键约束错误
    timeline_ids = select(Timeline.id).where(Timeline.project_id == project_id)
    shot_ids = select(Shot.id).where(Shot.project_id == project_id)
    asset_ids = select(Asset.id).where(Asset.project_id == project_id)

    for model, cond in [
        # 无 project_id 的二级子表（引用 timelines / shots / assets）
        (TimelineClip, TimelineClip.timeline_id.in_(timeline_ids)),
        (TimelineTrack, TimelineTrack.timeline_id.in_(timeline_ids)),
        (ShotAssetBinding, ShotAssetBinding.shot_id.in_(shot_ids)),
        (AssetVersion, AssetVersion.asset_id.in_(asset_ids)),
        # 有 project_id 的直接子表（先删被引用者，再删引用者）
        (ExportPackage, ExportPackage.project_id == project_id),   # FK timelines
        (Clip, Clip.project_id == project_id),                     # FK jobs / shots
        (GenerationJob, GenerationJob.project_id == project_id),   # FK shots / sync_batches
        (UsageLog, UsageLog.project_id == project_id),
        (AuditLog, AuditLog.project_id == project_id),             # FK sync_batches
        (Asset, Asset.project_id == project_id),
        (Shot, Shot.project_id == project_id),                     # FK prompt_templates
        (Storyboard, Storyboard.project_id == project_id),
        (Scene, Scene.project_id == project_id),                   # FK episodes
        (Episode, Episode.project_id == project_id),               # FK scripts
        (EntityDraft, EntityDraft.project_id == project_id),       # FK scripts
        (Script, Script.project_id == project_id),
        (PromptTemplate, PromptTemplate.project_id == project_id),
        (Timeline, Timeline.project_id == project_id),
        (ModelConfig, ModelConfig.project_id == project_id),
        (ModelProvider, ModelProvider.project_id == project_id),
        (SyncBatch, SyncBatch.project_id == project_id),
        (CanvasGraph, CanvasGraph.project_id == project_id),
        (ProjectMember, ProjectMember.project_id == project_id),
    ]:
        db.query(model).filter(cond).delete(synchronize_session=False)

    db.delete(project)
    db.commit()
    return {"ok": True}


@router.post("")
def create_project(payload: ProjectIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    project = Project(
        owner_id=user.id,
        name=payload.name,
        mode=payload.mode if payload.mode in ("pipeline", "canvas") else "pipeline",
        aspect_ratio=payload.aspect_ratio,
        episode_count=payload.episode_count,
        episode_duration_sec=payload.episode_duration_sec,
        style_profile=payload.style_profile,
        status="active",
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    db.add(ProjectMember(project_id=project.id, user_id=user.id, role="owner", invited_by=user.id))
    db.commit()
    return _project_row(db, project, "owner")


@router.get("")
def list_projects(
    status: str = Query(default="active"),
    keyword: str | None = None,
    page: int = 1,
    page_size: int = 24,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    member_project_ids = [
        r[0]
        for r in db.query(ProjectMember.project_id).filter(ProjectMember.user_id == user.id).all()
    ]
    query = db.query(Project).filter(
        or_(Project.owner_id == user.id, Project.id.in_(member_project_ids)),
        Project.status == status,
    )
    if keyword:
        query = query.filter(Project.name.like(f"%{keyword}%"))
    total = query.count()
    rows = (
        query.order_by(Project.updated_at.desc())
        .offset(max(0, (page - 1) * page_size))
        .limit(page_size)
        .all()
    )
    return {"items": [_project_row(db, p, _role_of(db, p, user)) for p in rows], "total": total}


@router.get("/{project_id}")
def get_project(project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    role = require_project_role(db, project_id, user)
    project = db.get(Project, project_id)
    return _project_row(db, project, role)


@router.patch("/{project_id}")
def update_project(
    project_id: int, payload: ProjectPatch, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    require_project_role(db, project_id, user, ("owner", "editor"))
    project = db.get(Project, project_id)
    for field, value in payload.model_dump(exclude_none=True).items():
        setattr(project, field, value)
    db.commit()
    db.refresh(project)
    return _project_row(db, project, _role_of(db, project, user))


@router.delete("/{project_id}")
def delete_project(project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_project_role(db, project_id, user, ("owner",))
    project = db.get(Project, project_id)
    project.status = "deleted"
    project.deleted_at = datetime.now()
    db.commit()
    return {"ok": True}


@router.post("/{project_id}/archive")
def archive_project(project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_project_role(db, project_id, user, ("owner",))
    project = db.get(Project, project_id)
    project.status = "archived"
    db.commit()
    return {"ok": True}


@router.get("/{project_id}/overview")
def project_overview(project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_project_role(db, project_id, user)
    project = db.get(Project, project_id)
    script = (
        db.query(Script).filter(Script.project_id == project_id).order_by(Script.updated_at.desc()).first()
    )
    jobs = db.query(GenerationJob).filter(GenerationJob.project_id == project_id).all()
    job_stats = {"total": len(jobs)}
    for status in ("QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "RETRYING"):
        job_stats[status] = len([j for j in jobs if j.status == status])
    timeline = (
        db.query(Timeline).filter(Timeline.project_id == project_id).order_by(Timeline.version.desc()).first()
    )
    return {
        "project": serialize(project),
        "script": serialize(script) if script else None,
        "counts": {
            "episodes": db.query(Episode).filter(Episode.project_id == project_id).count(),
            "scenes": db.query(Scene).filter(Scene.project_id == project_id).count(),
            "assets": db.query(Asset).filter(Asset.project_id == project_id).count(),
            "shots": db.query(Shot).filter(Shot.project_id == project_id).count(),
            "clips": db.query(Clip).filter(Clip.project_id == project_id).count(),
            "dirty_shots": db.query(Shot)
            .filter(Shot.project_id == project_id, Shot.dirty.is_(True))
            .count(),
        },
        "jobs": job_stats,
        "timeline_id": timeline.id if timeline else None,
        "members": db.query(ProjectMember).filter(ProjectMember.project_id == project_id).count(),
    }


@router.get("/{project_id}/members")
def list_members(project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_project_role(db, project_id, user)
    rows = db.query(ProjectMember).filter(ProjectMember.project_id == project_id).all()
    out = []
    for m in rows:
        u = db.get(User, m.user_id)
        item = serialize(m)
        item["email"] = u.email if u else ""
        item["display_name"] = u.display_name if u else ""
        out.append(item)
    return out


@router.post("/{project_id}/members")
def add_member(
    project_id: int, payload: MemberIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    require_project_role(db, project_id, user, ("owner",))
    if payload.role not in ("owner", "editor", "viewer"):
        raise HTTPException(status_code=422, detail={"code": "ERR_VALIDATION_FAILED", "message": "角色不合法"})
    count = db.query(ProjectMember).filter(ProjectMember.project_id == project_id).count()
    if count >= 20:
        raise HTTPException(status_code=400, detail={"code": "ERR_MEMBER_LIMIT", "message": "项目成员已达上限 20 人"})
    member_user = db.query(User).filter(User.email == payload.email).first()
    if not member_user:
        raise HTTPException(status_code=404, detail={"code": "ERR_USER_NOT_FOUND", "message": "该邮箱尚未注册"})
    exists = (
        db.query(ProjectMember)
        .filter(ProjectMember.project_id == project_id, ProjectMember.user_id == member_user.id)
        .first()
    )
    if exists:
        raise HTTPException(status_code=409, detail={"code": "ERR_MEMBER_EXISTS", "message": "该成员已在项目中"})
    member = ProjectMember(
        project_id=project_id, user_id=member_user.id, role=payload.role, invited_by=user.id
    )
    db.add(member)
    db.commit()
    db.refresh(member)
    item = serialize(member)
    item["email"] = member_user.email
    item["display_name"] = member_user.display_name
    return item


@router.patch("/{project_id}/members/{member_id}")
def update_member(
    project_id: int,
    member_id: int,
    payload: MemberPatch,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_project_role(db, project_id, user, ("owner",))
    member = db.get(ProjectMember, member_id)
    if not member or member.project_id != project_id:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "成员不存在"})
    member.role = payload.role
    db.commit()
    return serialize(member)


@router.delete("/{project_id}/members/{member_id}")
def remove_member(
    project_id: int, member_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    require_project_role(db, project_id, user, ("owner",))
    member = db.get(ProjectMember, member_id)
    if not member or member.project_id != project_id:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "成员不存在"})
    if member.user_id == db.get(Project, project_id).owner_id:
        raise HTTPException(status_code=400, detail={"code": "ERR_VALIDATION_FAILED", "message": "不能移除项目所有者"})
    db.delete(member)
    db.commit()
    return {"ok": True}
