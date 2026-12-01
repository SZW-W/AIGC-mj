import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user, require_project_role
from ..models import Clip, GenerationJob, Project, Shot, User
from ..services import generation_service
from ..utils import serialize

router = APIRouter(tags=["生成编排"])


class JobsIn(BaseModel):
    project_id: int
    shot_ids: list[int]
    provider_id: int | None = None
    params: dict = {}


class ReviewIn(BaseModel):
    review_status: str
    reject_reason: str = ""


def _job_detail(db: Session, job: GenerationJob) -> dict:
    data = serialize(job)
    shot = db.get(Shot, job.shot_id)
    data["shot"] = serialize(shot) if shot else None
    clips = db.query(Clip).filter(Clip.job_id == job.id).order_by(Clip.version.desc()).all()
    data["clips"] = [serialize(c) for c in clips]
    return data


@router.post("/generation/jobs")
async def create_jobs(
    payload: JobsIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    require_project_role(db, payload.project_id, user, ("owner", "editor"))
    project = db.get(Project, payload.project_id)
    if not payload.shot_ids:
        raise HTTPException(status_code=422, detail={"code": "ERR_VALIDATION_FAILED", "message": "请选择镜头"})
    try:
        jobs, _ = generation_service.create_jobs(
            db, project, user, payload.shot_ids, payload.provider_id, payload.params
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail={"code": "ERR_VALIDATION_FAILED", "message": str(exc)}
        ) from exc
    queued = [j for j in jobs if j.status in ("QUEUED", "RETRYING")]
    asyncio.create_task(generation_service.enqueue_jobs([j.id for j in queued]))
    return {"items": [serialize(j) for j in jobs], "queued": len(queued)}


@router.get("/generation/jobs")
def list_jobs(
    project_id: int,
    status: str | None = None,
    page: int = 1,
    page_size: int = 100,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_project_role(db, project_id, user)
    query = db.query(GenerationJob).filter(GenerationJob.project_id == project_id)
    if status:
        query = query.filter(GenerationJob.status == status)
    total = query.count()
    rows = (
        query.order_by(GenerationJob.id.desc())
        .offset(max(0, (page - 1) * page_size))
        .limit(page_size)
        .all()
    )
    return {"items": [_job_detail(db, j) for j in rows], "total": total}


@router.get("/generation/stats")
def job_stats(project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_project_role(db, project_id, user)
    rows = db.query(GenerationJob).filter(GenerationJob.project_id == project_id).all()
    stats = {"total": len(rows)}
    for key in ("QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "RETRYING", "CANCELLED"):
        stats[key] = len([r for r in rows if r.status == key])
    return stats


@router.get("/generation/jobs/{job_id}")
def get_job(job_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    job = db.get(GenerationJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "任务不存在"})
    require_project_role(db, job.project_id, user)
    return _job_detail(db, job)


@router.post("/generation/jobs/{job_id}/retry")
async def retry_job(job_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    job = db.get(GenerationJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "任务不存在"})
    require_project_role(db, job.project_id, user, ("owner", "editor"))
    if job.status == "RUNNING":
        raise HTTPException(status_code=409, detail={"code": "ERR_CONFLICT", "message": "任务运行中，无法重试"})
    job.status = "QUEUED"
    job.retry_count = 0
    job.progress = 0
    job.error_message = None
    shot = db.get(Shot, job.shot_id)
    if shot:
        shot.status = "generating"
    db.commit()
    asyncio.create_task(generation_service.enqueue_jobs([job.id]))
    return serialize(job)


@router.post("/generation/jobs/{job_id}/cancel")
def cancel_job(job_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    job = db.get(GenerationJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "任务不存在"})
    require_project_role(db, job.project_id, user, ("owner", "editor"))
    if job.status in ("RUNNING",):
        raise HTTPException(status_code=409, detail={"code": "ERR_CONFLICT", "message": "运行中的任务暂不支持取消"})
    job.status = "CANCELLED"
    shot = db.get(Shot, job.shot_id)
    if shot and shot.status == "generating":
        shot.status = "ready"
    db.commit()
    return serialize(job)


@router.get("/clips")
def list_clips(
    project_id: int,
    shot_id: int | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_project_role(db, project_id, user)
    query = db.query(Clip).filter(Clip.project_id == project_id)
    if shot_id:
        query = query.filter(Clip.shot_id == shot_id)
    rows = query.order_by(Clip.id.desc()).all()
    return [serialize(c) for c in rows]


@router.post("/clips/{clip_id}/review")
def review_clip(
    clip_id: int, payload: ReviewIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    clip = db.get(Clip, clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "片段不存在"})
    require_project_role(db, clip.project_id, user, ("owner", "editor"))
    if payload.review_status not in ("pending", "accepted", "rejected"):
        raise HTTPException(status_code=422, detail={"code": "ERR_VALIDATION_FAILED", "message": "状态不合法"})
    clip.review_status = payload.review_status
    clip.reject_reason = payload.reject_reason
    db.commit()
    return serialize(clip)
