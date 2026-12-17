"""同步引擎：依赖图影响计算、同步策略、整批撤销。"""
from __future__ import annotations

from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..models import (
    AuditLog,
    Clip,
    GenerationJob,
    Project,
    Shot,
    ShotAssetBinding,
    SyncBatch,
    TimelineClip,
    User,
)


def compute_affected_shot_ids(db: Session, project_id: int, trigger_type: str, trigger_id: int) -> list[int]:
    if trigger_type == "asset":
        rows = (
            db.query(ShotAssetBinding.shot_id)
            .join(Shot, Shot.id == ShotAssetBinding.shot_id)
            .filter(
                Shot.project_id == project_id,
                ShotAssetBinding.asset_id == trigger_id,
                ShotAssetBinding.locked.is_(False),
            )
            .all()
        )
        return sorted({r[0] for r in rows})
    if trigger_type == "shot":
        shot = db.get(Shot, trigger_id)
        return [shot.id] if shot and shot.project_id == project_id else []
    # style：全部未钉住镜头
    locked = {
        r[0]
        for r in db.query(ShotAssetBinding.shot_id)
        .filter(ShotAssetBinding.locked.is_(True))
        .all()
    }
    shots = db.query(Shot.id).filter(Shot.project_id == project_id).all()
    return [s.id for s in shots if s.id not in locked]


def create_sync_batch(
    db: Session,
    project: Project,
    user: User,
    trigger_type: str,
    trigger_id: int,
    strategy: str,
    auto_enqueue: bool = True,
) -> tuple[SyncBatch, list[int]]:
    affected = compute_affected_shot_ids(db, project.id, trigger_type, trigger_id)
    shots = db.query(Shot).filter(Shot.id.in_(affected)).all() if affected else []
    before_state = {
        "shots": {
            str(shot.id): {"dirty": shot.dirty, "status": shot.status}
            for shot in shots
        },
        "bindings": {
            str(binding.id): binding.locked
            for binding in db.query(ShotAssetBinding).filter(ShotAssetBinding.shot_id.in_(affected)).all()
        } if affected else {},
        "clip_ids": [
            clip.id for clip in db.query(Clip).filter(Clip.shot_id.in_(affected)).all()
        ] if affected else [],
    }
    batch = SyncBatch(
        project_id=project.id,
        triggered_by=user.id,
        trigger_type=trigger_type,
        trigger_id=trigger_id,
        strategy=strategy,
        affected_shot_count=len(affected),
        affected_shot_ids=affected,
        status="PENDING",
    )
    db.add(batch)
    db.commit()
    db.refresh(batch)

    if strategy == "pin":
        for shot_id in affected:
            bindings = db.query(ShotAssetBinding).filter(ShotAssetBinding.shot_id == shot_id).all()
            for b in bindings:
                if trigger_type == "asset" and b.asset_id == trigger_id:
                    b.locked = True
        batch.status = "DONE"
        db.commit()
        db.add(
            AuditLog(
                project_id=project.id, actor_id=user.id, action="sync.create",
                target_type=trigger_type, target_id=trigger_id, sync_batch_id=batch.id,
                after_json={"strategy": strategy, "affected": affected, "before_state": before_state},
            )
        )
        db.commit()
        return batch, affected

    jobs: list[GenerationJob] = []
    if strategy in ("auto", "confirm") and affected:
        from . import generation_service

        shots = db.query(Shot).filter(Shot.id.in_(affected)).all()
        for shot in shots:
            shot.dirty = True
        db.commit()
        if strategy == "auto" and auto_enqueue:
            try:
                jobs, created_job_ids = generation_service.create_jobs(db, project, user, affected)
                for job in jobs:
                    job.sync_batch_id = batch.id
                batch.status = "RUNNING"
                db.commit()
                import asyncio

                if created_job_ids:
                    asyncio.create_task(generation_service.enqueue_jobs(created_job_ids))
            except Exception as exc:  # noqa: BLE001
                batch.status = "FAILED"
                db.commit()
                raise exc
        else:
            batch.status = "PENDING"
            db.commit()
    else:
        batch.status = "DONE"
        db.commit()

    db.add(
        AuditLog(
            project_id=project.id,
            actor_id=user.id,
            action="sync.create",
            target_type=trigger_type,
            target_id=trigger_id,
            after_json={"strategy": strategy, "affected": affected, "before_state": before_state},
            sync_batch_id=batch.id,
        )
    )
    db.commit()
    return batch, affected


def rollback_batch(db: Session, batch: SyncBatch) -> SyncBatch:
    jobs = db.query(GenerationJob).filter(GenerationJob.sync_batch_id == batch.id).all()
    generated_job_ids = [job.id for job in jobs if job.status == "SUCCEEDED"]
    generated_clips = (
        db.query(Clip).filter(Clip.job_id.in_(generated_job_ids)).all()
        if generated_job_ids else []
    )
    for generated_clip in generated_clips:
        previous_clip = (
            db.query(Clip)
            .filter(
                Clip.shot_id == generated_clip.shot_id,
                or_(Clip.job_id.is_(None), Clip.job_id.notin_(generated_job_ids)),
                Clip.created_at <= batch.created_at,
            )
            .order_by(Clip.version.desc())
            .first()
        )
        timeline_refs = db.query(TimelineClip).filter(TimelineClip.clip_id == generated_clip.id).all()
        for timeline_clip in timeline_refs:
            if previous_clip:
                timeline_clip.clip_id = previous_clip.id
                timeline_clip.asset_url = previous_clip.media_url
                timeline_clip.duration_ms = int(float(previous_clip.duration_sec or 5) * 1000)
            else:
                db.delete(timeline_clip)
        generated_clip.review_status = "rejected"
        generated_clip.reject_reason = "同步批次已回滚"
    for job in jobs:
        if job.status in ("QUEUED", "RETRYING", "RUNNING"):
            job.status = "CANCELLED"
        elif job.status == "SUCCEEDED":
            job.status = "ARCHIVED"

    audit = db.query(AuditLog).filter(AuditLog.sync_batch_id == batch.id, AuditLog.action == "sync.create").first()
    snapshot = (audit.after_json or {}).get("before_state", {}) if audit else {}
    for shot_id in batch.affected_shot_ids or []:
        shot = db.get(Shot, shot_id)
        if shot:
            state = (snapshot.get("shots") or {}).get(str(shot_id), {})
            shot.dirty = state.get("dirty", False)
            shot.status = state.get("status", shot.status)
    for binding_id, locked in (snapshot.get("bindings") or {}).items():
        binding = db.get(ShotAssetBinding, int(binding_id))
        if binding:
            binding.locked = locked
    batch.status = "ROLLED_BACK"
    db.commit()
    db.refresh(batch)
    return batch
