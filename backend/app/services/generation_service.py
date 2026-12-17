"""生成编排：任务队列、状态机、幂等、重试、图片生成与降级占位图、用量计量。"""
from __future__ import annotations

import asyncio
import io
import traceback
import uuid
from datetime import datetime

import httpx
from PIL import Image, ImageDraw, ImageFont
from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..config import settings
from ..models import (
    Asset,
    Clip,
    Episode,
    GenerationJob,
    Project,
    Shot,
    ShotAssetBinding,
    User,
)
from ..utils import serialize
from . import gateway, storage
from .events import manager

JOB_QUEUE: asyncio.Queue[int] = asyncio.Queue()
WORKERS: list[asyncio.Task] = []
MAX_RETRY = 3
WORKER_CONCURRENCY = 3

FONT_CANDIDATES = [
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
]


def _font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(path, size)
        except Exception:  # noqa: BLE001
            continue
    return ImageFont.load_default()


def _wrap(text: str, limit: int = 16) -> list[str]:
    text = (text or "").replace("\n", " ")
    return [text[i : i + limit] for i in range(0, len(text), limit)][:6] or [""]


def _placeholder_image(project: Project, shot: Shot, prompt: str, episode_no: int | None = None) -> bytes:
    width, height = (1080, 1920) if (project.aspect_ratio or "9:16") == "9:16" else (1920, 1080)
    base = Image.new("RGB", (width, height), (18, 22, 38))
    draw = ImageDraw.Draw(base)
    for y in range(height):
        ratio = y / height
        draw.line(
            [(0, y), (width, y)],
            fill=(
                int(22 + 30 * ratio),
                int(28 + 18 * ratio),
                int(54 + 40 * (1 - ratio)),
            ),
        )
    accent = (94, 178, 255)
    draw.rectangle([40, 40, width - 40, height - 40], outline=accent, width=3)
    title_font = _font(64)
    body_font = _font(40)
    small_font = _font(32)
    episode_label = f"EP{episode_no}" if episode_no is not None else "EP?"
    draw.text((80, 110), f"{episode_label} · SHOT {shot.shot_no:02d}", font=title_font, fill=(255, 255, 255))
    draw.text((80, 210), f"{shot.shot_size} / {shot.camera_move}", font=body_font, fill=accent)
    y = 320
    for line in _wrap(shot.action, 18):
        draw.text((80, y), line, font=body_font, fill=(225, 232, 245))
        y += 58
    y += 20
    if shot.dialogue:
        for line in _wrap(shot.dialogue, 18):
            draw.text((80, y), line, font=small_font, fill=(255, 214, 120))
            y += 50
    y = height - 380
    for line in _wrap(prompt, 22)[:5]:
        draw.text((80, y), line, font=small_font, fill=(150, 165, 190))
        y += 48
    draw.text((80, height - 110), "AIGC ComicDrama Studio · 预览占位图", font=small_font, fill=(120, 140, 170))
    buf = io.BytesIO()
    base.save(buf, format="PNG")
    return buf.getvalue()


def _aspect_size(project: Project) -> str:
    """wanx2.1-t2i 等模型宽高限制 512-1440，取官方推荐枚举尺寸。"""
    if (project.aspect_ratio or "9:16") == "16:9":
        return "1280x720"
    if (project.aspect_ratio or "9:16") == "1:1":
        return "1024x1024"
    return "720x1280"


async def _generate_media(db: Session, project: Project, shot: Shot, job: GenerationJob, resolved) -> tuple[str, bool]:
    """返回 (媒体地址, 是否真实调用模型)。"""
    prompt = shot.prompt or shot.action or "漫剧镜头"
    episode = db.get(Episode, shot.episode_id) if db and shot.episode_id else None
    episode_no = episode.episode_no if episode else None
    if (job.params or {}).get("demo_mode") == "local":
        _append_log(job, "已选择免费本地演示模式：跳过所有外部图像模型调用")
        _, rel = storage.save_bytes(
            project.id, "generation", _placeholder_image(project, shot, prompt, episode_no), "png"
        )
        return rel, False
    if resolved and resolved.api_key and "image" in (resolved.provider.capabilities or []):
        try:
            url = await gateway.generate_image(resolved, prompt, _aspect_size(project))
            if url.startswith("http"):
                try:
                    async with httpx.AsyncClient(timeout=60) as client:
                        resp = await client.get(url)
                        if resp.status_code < 400:
                            _, rel = storage.save_bytes(project.id, "generation", resp.content, "png")
                            return rel, True
                except Exception:  # noqa: BLE001
                    pass
                return url, True
            if url.startswith("data:"):
                import base64

                raw = base64.b64decode(url.split(",", 1)[1])
                _, rel = storage.save_bytes(project.id, "generation", raw, "png")
                return rel, True
        except Exception as exc:  # noqa: BLE001
            _append_log(job, f"真实图像模型调用失败，任务不会降级为占位图：{exc}")
            raise RuntimeError(f"真实图像模型调用失败，不能将占位图当作生成结果：{exc}") from exc
    raise RuntimeError("未配置可用的真实图像模型或 API Key，拒绝使用本地占位图")


def _append_log(job: GenerationJob, message: str) -> None:
    logs = list(job.logs or [])
    logs.append({"time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "message": message})
    job.logs = logs[-50:]


def create_jobs(
    db: Session,
    project: Project,
    user: User,
    shot_ids: list[int],
    provider_id: int | None = None,
    params: dict | None = None,
) -> tuple[list[GenerationJob], list[int]]:
    params = params or {}
    shots = db.query(Shot).filter(Shot.project_id == project.id, Shot.id.in_(shot_ids)).all()
    found = {s.id for s in shots}
    missing = [sid for sid in shot_ids if sid not in found]
    if missing:
        raise ValueError(f"镜头不存在: {missing}")

    from .storyboard_service import unbound_shots

    unbound = unbound_shots(db, [s.id for s in shots])
    if unbound:
        raise ValueError(f"存在未绑定资产的镜头，无法入队: {unbound}")

    resolved = gateway.resolve_provider(
        db, "image", project_id=project.id, user_id=user.id, provider_id=provider_id
    )

    jobs: list[GenerationJob] = []
    created_job_ids: list[int] = []
    for shot in shots:
        bindings = db.query(ShotAssetBinding).filter(ShotAssetBinding.shot_id == shot.id).all()
        snapshot = {
            "bindings": [
                {
                    "asset_id": b.asset_id,
                    "asset_version_id": b.asset_version_id,
                    "role": b.role,
                }
                for b in bindings
            ]
        }
        idem = params.get("idempotency_key") or f"shot-{shot.id}-v{shot.id}-{uuid.uuid4().hex}"
        key = f"{idem}:{shot.id}" if params.get("idempotency_key") else idem
        existing = db.query(GenerationJob).filter(GenerationJob.idempotency_key == key).first()
        if existing:
            jobs.append(existing)
            continue
        job = GenerationJob(
            project_id=project.id,
            shot_id=shot.id,
            asset_version_snapshot=snapshot,
            model_provider_id=resolved.provider.id,
            model_name=resolved.model_name,
            params=params,
            idempotency_key=key,
            status="QUEUED",
            logs=[{"time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "message": "任务已入队"}],
        )
        db.add(job)
        db.flush()
        shot.status = "generating"
        jobs.append(job)
        created_job_ids.append(job.id)
    db.commit()
    for job in jobs:
        db.refresh(job)
    return jobs, created_job_ids


async def enqueue_jobs(job_ids: list[int]) -> None:
    for job_id in job_ids:
        await JOB_QUEUE.put(job_id)


async def process_job(job_id: int) -> None:
    db = SessionLocal()
    job = None
    try:
        job = db.get(GenerationJob, job_id)
        if not job or job.status in ("CANCELLED", "SUCCEEDED"):
            return
        project = db.get(Project, job.project_id)
        shot = db.get(Shot, job.shot_id)
        if not project or not shot:
            job.status = "FAILED"
            job.error_message = "项目或镜头不存在"
            db.commit()
            return
        job.status = "RUNNING"
        job.progress = 10
        job.worker_id = f"worker-{id(asyncio.current_task()) % 10000}"
        _append_log(job, "开始生成：装配资产与提示词")
        db.commit()
        await manager.broadcast(
            project.id, "job.progress", {"job_id": job.id, "progress": 10, "status": "RUNNING"}
        )

        provider = db.get(gateway.ModelProvider, job.model_provider_id) if job.model_provider_id else None
        resolved = None
        if provider:
            resolved = gateway.ResolvedProvider(
                provider=provider,
                model_name=job.model_name,
                api_key=gateway.decrypt_secret(provider.api_key_encrypted),
            )

        media_url, used_model = await _generate_media(db, project, shot, job, resolved)
        if not used_model:
            _append_log(job, "演示模式：使用本地标注占位图，未调用图像模型")
        job.progress = 80
        db.commit()
        await manager.broadcast(
            project.id, "job.progress", {"job_id": job.id, "progress": 80, "status": "RUNNING"}
        )

        last_version = (
            db.query(Clip).filter(Clip.shot_id == shot.id).order_by(Clip.version.desc()).first()
        )
        clip = Clip(
            project_id=project.id,
            job_id=job.id,
            shot_id=shot.id,
            media_url=media_url,
            media_type="image",
            duration_sec=float(shot.duration_sec or 5),
            resolution="1080p" if (project.aspect_ratio or "9:16") == "9:16" else "1920x1080",
            version=(last_version.version + 1) if last_version else 1,
            review_status="pending",
        )
        db.add(clip)
        shot.status = "done"
        shot.dirty = False
        job.status = "SUCCEEDED"
        job.progress = 100
        job.output_refs = [media_url]
        _append_log(job, "生成完成")
        db.flush()

        if provider and used_model:
            gateway.record_usage(
                db, provider, "image", job.model_name, project_id=project.id,
                user_id=project.owner_id, job_id=job.id,
            )
        db.commit()
        db.refresh(clip)
        await manager.broadcast(
            project.id, "job.finished", {"job_id": job.id, "clip_id": clip.id, "media_url": media_url}
        )
        await manager.broadcast(
            project.id, "job.progress", {"job_id": job.id, "progress": 100, "status": "SUCCEEDED"}
        )
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        if job is not None:
            job.retry_count = (job.retry_count or 0) + 1
            job.error_message = str(exc)[:1000]
            _append_log(job, f"失败：{exc}")
            if job.retry_count < MAX_RETRY:
                job.status = "RETRYING"
                db.commit()
                await manager.broadcast(
                    job.project_id, "job.progress",
                    {"job_id": job.id, "progress": 0, "status": "RETRYING"},
                )
                await asyncio.sleep(min(2 ** job.retry_count, 8))
                await JOB_QUEUE.put(job.id)
            else:
                job.status = "FAILED"
                shot = db.get(Shot, job.shot_id)
                if shot:
                    shot.status = "failed"
                db.commit()
                await manager.broadcast(
                    job.project_id, "job.progress",
                    {"job_id": job.id, "progress": 0, "status": "FAILED", "error": str(exc)},
                )
    finally:
        db.close()


async def _worker_loop(worker_index: int) -> None:
    while True:
        job_id = await JOB_QUEUE.get()
        try:
            await process_job(job_id)
        finally:
            JOB_QUEUE.task_done()


def start_workers() -> None:
    global WORKERS
    if WORKERS:
        return
    manager.bind_loop()
    for i in range(WORKER_CONCURRENCY):
        WORKERS.append(asyncio.create_task(_worker_loop(i)))


async def stop_workers() -> None:
    for task in WORKERS:
        task.cancel()
    WORKERS.clear()
