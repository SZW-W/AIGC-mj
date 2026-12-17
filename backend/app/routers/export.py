from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, model_validator
from sqlalchemy.orm import Session

from ..db import SessionLocal, get_db
from ..deps import get_current_user, require_project_role
from ..models import ExportPackage, Project, Timeline, User
from ..services import export_service
from ..utils import serialize
from .timeline import _create_default_timeline

router = APIRouter(prefix="/export", tags=["导出"])


class Mp4In(BaseModel):
    project_id: int
    timeline_id: int | None = None
    resolution: str = "1080p"
    fps: int = 30
    bitrate_kbps: int = 6000
    write_ai_mark: bool = True
    hide_ai_mark: bool = False
    smooth_transitions: bool = True
    frame_interpolation: bool = True

    @model_validator(mode="after")
    def validate_mp4_options(self):
        if self.resolution not in {"720p", "1080p"}:
            raise ValueError("分辨率仅支持 720p 或 1080p")
        if self.fps not in {24, 25, 30, 50, 60}:
            raise ValueError("帧率仅支持 24、25、30、50 或 60 fps")
        if self.bitrate_kbps not in {2000, 4000, 6000, 8000, 12000}:
            raise ValueError("码率仅支持 2、4、6、8 或 12 Mbps")
        if self.hide_ai_mark and not self.write_ai_mark:
            raise ValueError("关闭 AI 标识写入时不能单独设置隐藏")
        return self


class JianyingIn(BaseModel):
    project_id: int
    timeline_id: int | None = None
    target_version: str = "5.x"


def _resolve_timeline(db: Session, project: Project, user: User, timeline_id: int | None) -> Timeline:
    if timeline_id:
        timeline = db.get(Timeline, timeline_id)
        if not timeline or timeline.project_id != project.id:
            raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "时间轴不存在"})
        return timeline
    timeline = (
        db.query(Timeline).filter(Timeline.project_id == project.id)
        .order_by(Timeline.version.desc(), Timeline.id.desc()).first()
    )
    if not timeline:
        timeline = _create_default_timeline(db, project, user)
    return timeline


def _run_export(package_id: int, kind: str, param: str) -> None:
    db = SessionLocal()
    try:
        package = db.get(ExportPackage, package_id)
        if not package:
            return
        project = db.get(Project, package.project_id)
        timeline = db.get(Timeline, package.timeline_id)
        package.status = "RUNNING"
        db.commit()
        try:
            if kind == "mp4":
                export_service.build_mp4(db, project, timeline, package, param, package.params or {})
            else:
                export_service.build_jianying(db, project, timeline, package, param)
        except Exception as exc:  # noqa: BLE001
            package.status = "FAILED"
            package.message = str(exc)[:500]
            db.commit()
    finally:
        db.close()


@router.post("/mp4")
def export_mp4(
    payload: Mp4In,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_project_role(db, payload.project_id, user, ("owner", "editor"))
    project = db.get(Project, payload.project_id)
    timeline = _resolve_timeline(db, project, user, payload.timeline_id)
    package = ExportPackage(
        project_id=payload.project_id,
        timeline_id=timeline.id,
        type="mp4",
        status="QUEUED",
        params={
            "resolution": payload.resolution,
            "fps": payload.fps,
            "bitrate_kbps": payload.bitrate_kbps,
            "write_ai_mark": payload.write_ai_mark,
            "hide_ai_mark": payload.hide_ai_mark,
            "smooth_transitions": payload.smooth_transitions,
            "frame_interpolation": payload.frame_interpolation,
        },
    )
    db.add(package)
    db.commit()
    db.refresh(package)
    background.add_task(_run_export, package.id, "mp4", payload.resolution)
    return serialize(package)


@router.post("/jianying")
def export_jianying(
    payload: JianyingIn,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_project_role(db, payload.project_id, user, ("owner", "editor"))
    project = db.get(Project, payload.project_id)
    timeline = _resolve_timeline(db, project, user, payload.timeline_id)
    if not payload.target_version.startswith("5"):
        raise HTTPException(
            status_code=400,
            detail={"code": "ERR_EXPORT_UNSUPPORTED", "message": "一期仅支持剪映专业版 5.x 草稿"},
        )
    package = ExportPackage(
        project_id=payload.project_id,
        timeline_id=timeline.id,
        type="jianying",
        status="QUEUED",
        target_version=payload.target_version,
        params={"tracks": ["video", "audio", "subtitle"]},
    )
    db.add(package)
    db.commit()
    db.refresh(package)
    background.add_task(_run_export, package.id, "jianying", payload.target_version)
    return serialize(package)


@router.get("/{package_id}")
def get_package(package_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    package = db.get(ExportPackage, package_id)
    if not package:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "导出任务不存在"})
    require_project_role(db, package.project_id, user)
    data = serialize(package)
    data["download_url"] = package.file_url
    return data


@router.get("")
def list_packages(
    project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    require_project_role(db, project_id, user)
    rows = (
        db.query(ExportPackage)
        .filter(ExportPackage.project_id == project_id)
        .order_by(ExportPackage.id.desc())
        .all()
    )
    out = []
    for row in rows:
        item = serialize(row)
        item["download_url"] = row.file_url
        out.append(item)
    return out
