"""同步引擎：依赖图影响计算、同步策略、整批撤销。"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import (
    AuditLog,
    GenerationJob,
    Project,
    Shot,
    ShotAssetBinding,
    SyncBatch,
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
                jobs, _ = generation_service.create_jobs(db, project, user, affected)
                for job in jobs:
                    job.sync_batch_id = batch.id
                batch.status = "RUNNING"
                db.commit()
                import asyncio

                asyncio.create_task(generation_service.enqueue_jobs([j.id for j in jobs]))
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
            after_json={"strategy": strategy, "affected": affected},
            sync_batch_id=batch.id,
        )
    )
    db.commit()
    return batch, affected


def rollback_batch(db: Session, batch: SyncBatch) -> SyncBatch:
    jobs = db.query(GenerationJob).filter(GenerationJob.sync_batch_id == batch.id).all()
    for job in jobs:
        if job.status in ("QUEUED", "RETRYING", "RUNNING"):
            job.status = "CANCELLED"
    for shot_id in batch.affected_shot_ids or []:
        shot = db.get(Shot, shot_id)
        if shot:
            shot.dirty = False
    batch.status = "ROLLED_BACK"
    db.commit()
    db.refresh(batch)
    return batch
