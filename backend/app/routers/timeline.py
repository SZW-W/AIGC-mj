from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from pathlib import Path

from ..db import get_db
from ..deps import get_current_user, require_project_role
from ..models import Clip, ExportPackage, Project, Shot, Timeline, TimelineClip, TimelineTrack, User
from ..utils import serialize
from ..config import settings

router = APIRouter(tags=["非线性编辑"])

TRACK_TYPES = ("video", "voice", "bgm", "subtitle")
VIDEO_URL_SUFFIXES = (".mp4", ".mov", ".m4v", ".webm", ".mkv")


def _is_video_media(media: TimelineClip) -> bool:
    params = media.params or {}
    if str(params.get("media_type") or "").lower() == "video":
        return True
    asset_url = str(media.asset_url or "").lower().split("?", 1)[0].split("#", 1)[0]
    return asset_url.endswith(VIDEO_URL_SUFFIXES)


class TimelinePatch(BaseModel):
    name: str | None = None
    resolution: str | None = None
    fps: int | None = None
    status: str | None = None
    version_note: str = ""
    tracks: list | None = None


class BulkMediaDelete(BaseModel):
    clip_ids: list[int] = []
    timeline_media_ids: list[int] = []
    stored_paths: list[str] = []


MEDIA_EXTENSIONS = {
    "video": {".mp4", ".mov", ".m4v", ".webm", ".mkv"},
    "audio": {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"},
}


def _project_stored_media(project_id: int, known_urls: set[str] | None = None) -> list[dict]:
    root = (settings.STORAGE_DIR / "projects" / str(project_id)).resolve()
    if not root.exists():
        return []
    known_urls = known_urls or set()
    result = []
    for path in root.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        suffix = path.suffix.lower()
        media_type = next((kind for kind, exts in MEDIA_EXTENSIONS.items() if suffix in exts), None)
        if not media_type:
            continue
        try:
            relative = path.resolve().relative_to(root).as_posix()
        except ValueError:
            continue
        media_url = f"/files/projects/{project_id}/{relative}"
        if media_url in known_urls:
            continue
        result.append({
            "id": f"stored-{relative}", "source_id": relative,
            "media_url": media_url, "media_type": media_type,
            "track_type": "video" if media_type == "video" else "voice",
            "duration_sec": None, "text_content": path.name,
            "shot_id": None, "timeline_id": None, "stored_path": relative,
            "created_at": None,
        })
    return sorted(result, key=lambda item: item["stored_path"].lower())


def _timeline_detail(db: Session, timeline: Timeline) -> dict:
    data = serialize(timeline)
    tracks = (
        db.query(TimelineTrack)
        .filter(TimelineTrack.timeline_id == timeline.id)
        .order_by(TimelineTrack.track_no.asc())
        .all()
    )
    track_list = []
    for track in tracks:
        clips = (
            db.query(TimelineClip)
            .filter(TimelineClip.track_id == track.id)
            .order_by(TimelineClip.start_ms.asc())
            .all()
        )
        item = serialize(track)
        item["clips"] = [serialize(c) for c in clips]
        track_list.append(item)
    data["tracks"] = track_list
    return data


def _create_default_timeline(db: Session, project: Project, user: User) -> Timeline:
    timeline = Timeline(
        project_id=project.id,
        name="主时间轴",
        version=1,
        resolution="1080p",
        fps=30,
        status="draft",
        created_by=user.id,
    )
    db.add(timeline)
    db.flush()
    for i, track_type in enumerate(TRACK_TYPES, start=1):
        db.add(
            TimelineTrack(
                timeline_id=timeline.id,
                type=track_type,
                track_no=i,
                name={"video": "视频轨", "voice": "配音轨", "bgm": "BGM轨", "subtitle": "字幕轨"}[track_type],
            )
        )
    db.commit()
    db.refresh(timeline)
    auto_fill_timeline(db, project, timeline)
    return timeline


def auto_fill_timeline(db: Session, project: Project, timeline: Timeline) -> None:
    tracks = db.query(TimelineTrack).filter(TimelineTrack.timeline_id == timeline.id).all()
    video_track = next((t for t in tracks if t.type == "video"), None)
    voice_track = next((t for t in tracks if t.type == "voice"), None)
    subtitle_track = next((t for t in tracks if t.type == "subtitle"), None)
    if not video_track:
        return
    # Generated media is attached to a timeline version, so retain and re-use it
    # when rebuilding the storyboard-derived tracks. BGM and other audio remain
    # user-authored and are never cleared here.
    generated_by_shot: dict[str, dict[int, TimelineClip]] = {"video": {}, "voice": {}}
    legacy_videos: list[dict] = []
    for item in db.query(TimelineClip).filter(TimelineClip.track_id == video_track.id).order_by(TimelineClip.start_ms.asc()).all():
        params = item.params or {}
        if params.get("generated_by") in {"media-generation", "auto-fill-video"} and params.get("shot_id") is None:
            legacy_videos.append({
                "clip_id": item.clip_id, "asset_url": item.asset_url,
                "duration_ms": item.duration_ms, "text_content": item.text_content,
                "params": item.params or {},
            })
    timeline_ids = [row[0] for row in db.query(Timeline.id).filter(Timeline.project_id == project.id).all()]
    for track in (db.query(TimelineTrack).filter(TimelineTrack.timeline_id.in_(timeline_ids))
                  .order_by(TimelineTrack.id.desc()).all()):
        if track.type not in generated_by_shot:
            continue
        for media in (db.query(TimelineClip).filter(TimelineClip.track_id == track.id)
                      .order_by(TimelineClip.id.desc()).all()):
            params = media.params or {}
            shot_id = params.get("shot_id")
            try:
                shot_id = int(shot_id) if shot_id is not None else None
            except (TypeError, ValueError):
                shot_id = None
            is_generated_media = params.get("generated_by") in {"media-generation", "auto-fill-video"}
            is_video = track.type == "video" and _is_video_media(media)
            if shot_id is not None and (is_generated_media or is_video):
                # A prior auto-fill can have normalized the marker while preserving
                # the actual video URL/type. Keep recognizing that clip on later runs.
                if shot_id not in generated_by_shot[track.type]:
                    generated_by_shot[track.type][shot_id] = media

    db.query(TimelineClip).filter(TimelineClip.track_id == video_track.id).delete()
    if subtitle_track:
        db.query(TimelineClip).filter(TimelineClip.track_id == subtitle_track.id).delete()
    if voice_track:
        for voice_clip in db.query(TimelineClip).filter(TimelineClip.track_id == voice_track.id).all():
            params = voice_clip.params or {}
            if params.get("generated_by") == "media-generation" and params.get("shot_id") is not None:
                db.delete(voice_clip)
    shots = db.query(Shot).filter(Shot.project_id == project.id).order_by(Shot.shot_no.asc()).all()
    cursor = 0
    for shot in shots:
        generated_video = generated_by_shot["video"].get(shot.id)
        # Storyboard clips are still/reference images. The edit timeline is a
        # post-generation stage, so only explicitly generated videos belong here.
        if not generated_video:
            continue
        duration = generated_video.duration_ms or int(float(shot.duration_sec or 5) * 1000)
        video_url = generated_video.asset_url
        db.add(
            TimelineClip(
                timeline_id=timeline.id, track_id=video_track.id,
                clip_id=generated_video.clip_id,
                asset_url=video_url, start_ms=cursor,
                duration_ms=duration,
                params={**(generated_video.params or {}), "generated_by": "auto-fill-video",
                        "media_type": "video", "shot_id": shot.id},
            )
        )
        generated_voice = generated_by_shot["voice"].get(shot.id)
        if generated_voice and voice_track:
            db.add(TimelineClip(
                timeline_id=timeline.id, track_id=voice_track.id,
                asset_url=generated_voice.asset_url, start_ms=cursor,
                duration_ms=generated_voice.duration_ms, text_content=generated_voice.text_content,
                params={**(generated_voice.params or {}), "shot_id": shot.id},
            ))
        if subtitle_track and shot.dialogue:
            db.add(
                TimelineClip(
                    timeline_id=timeline.id, track_id=subtitle_track.id, start_ms=cursor,
                    duration_ms=duration, text_content=shot.dialogue,
                )
            )
        cursor += duration
    # Older generated videos without a shot association remain available in the
    # media library, but cannot be safely ordered into the automatic sequence.
    for legacy in legacy_videos:
        db.add(TimelineClip(
            timeline_id=timeline.id, track_id=video_track.id, clip_id=legacy["clip_id"],
            asset_url=legacy["asset_url"], start_ms=cursor, duration_ms=legacy["duration_ms"],
            text_content=legacy["text_content"], params=legacy["params"],
        ))
        cursor += legacy["duration_ms"]
    db.commit()


@router.get("/timelines/{project_id}")
def get_project_timeline(
    project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    require_project_role(db, project_id, user)
    project = db.get(Project, project_id)
    timeline = (
        db.query(Timeline).filter(Timeline.project_id == project_id)
        .order_by(Timeline.version.desc(), Timeline.id.desc()).first()
    )
    if not timeline:
        timeline = _create_default_timeline(db, project, user)
    return _timeline_detail(db, timeline)


@router.get("/timeline/{timeline_id}")
def get_timeline(timeline_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    timeline = db.get(Timeline, timeline_id)
    if not timeline:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "时间轴不存在"})
    require_project_role(db, timeline.project_id, user)
    return _timeline_detail(db, timeline)


@router.get("/timelines/{project_id}/media")
def list_timeline_media(project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Return generated storyboard and timeline media for editor preview/drag-in."""
    require_project_role(db, project_id, user)
    clips = db.query(Clip).filter(Clip.project_id == project_id).order_by(Clip.id.desc()).all()
    timelines = db.query(Timeline).filter(Timeline.project_id == project_id).all()
    timeline_ids = [item.id for item in timelines]
    timeline_media = []
    if timeline_ids:
        tracks = db.query(TimelineTrack).filter(TimelineTrack.timeline_id.in_(timeline_ids)).all()
        track_map = {track.id: track for track in tracks}
        for item in (db.query(TimelineClip).filter(TimelineClip.timeline_id.in_(timeline_ids))
                     .order_by(TimelineClip.id.desc()).all()):
            track = track_map.get(item.track_id)
            params = item.params or {}
            if (track and track.type in ("video", "voice", "bgm") and item.asset_url
                    and params.get("generated_by") in {"media-generation", "auto-fill-video", "editor-media"}):
                timeline_media.append({
                    "id": f"timeline-{item.id}", "source_id": item.id,
                    "created_at": item.created_at.isoformat() if item.created_at else None,
                    "media_url": item.asset_url, "media_type": params.get("media_type") or ("audio" if track.type == "voice" else "video"),
                    "track_type": track.type, "duration_sec": item.duration_ms / 1000,
                    "text_content": item.text_content, "shot_id": params.get("shot_id"),
                    "timeline_id": item.timeline_id,
                })
    # Completed MP4 exports are reusable media too. Keep them in the same
    # project media response so the editor can preview and drag a merged cut.
    exported_media = []
    for package in (db.query(ExportPackage).filter(
        ExportPackage.project_id == project_id,
        ExportPackage.type == "mp4",
        ExportPackage.status == "SUCCEEDED",
        ExportPackage.file_url.isnot(None),
    ).order_by(ExportPackage.id.desc()).all()):
        exported_media.append({
            "id": f"export-{package.id}", "source_id": package.id,
            "created_at": package.created_at.isoformat() if package.created_at else None,
            "media_url": package.file_url, "media_type": "video", "track_type": "video",
            "duration_sec": None, "text_content": package.message or "",
            "shot_id": None, "timeline_id": package.timeline_id, "is_merged_video": True,
        })
    known_urls = {item["media_url"] for item in timeline_media + exported_media}
    known_urls.update(clip.media_url for clip in clips if clip.media_url)
    stored_media = _project_stored_media(project_id, known_urls)
    return {
        "clips": [{
            "id": f"clip-{clip.id}", "source_id": clip.id, "clip_id": clip.id,
            "media_url": clip.media_url, "media_type": clip.media_type,
            "duration_sec": float(clip.duration_sec or 5), "shot_id": clip.shot_id,
            "track_type": "video",
        } for clip in clips],
        "timeline_media": timeline_media,
        "exported_media": exported_media,
        "stored_media": stored_media,
    }


@router.post("/timelines/{timeline_id}/auto-fill")
def refill_timeline(timeline_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    timeline = db.get(Timeline, timeline_id)
    if not timeline:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "时间轴不存在"})
    require_project_role(db, timeline.project_id, user, ("owner", "editor"))
    project = db.get(Project, timeline.project_id)
    auto_fill_timeline(db, project, timeline)
    return _timeline_detail(db, timeline)


@router.patch("/timelines/{timeline_id}")
def save_timeline(
    timeline_id: int, payload: TimelinePatch, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    base = db.get(Timeline, timeline_id)
    if not base:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "时间轴不存在"})
    require_project_role(db, base.project_id, user, ("owner", "editor"))
    new_timeline = Timeline(
        project_id=base.project_id,
        name=payload.name or base.name,
        version=(base.version or 1) + 1,
        resolution=payload.resolution or base.resolution,
        fps=payload.fps or base.fps,
        status=payload.status or "draft",
        created_by=user.id,
    )
    db.add(new_timeline)
    db.flush()
    old_tracks = db.query(TimelineTrack).filter(TimelineTrack.timeline_id == base.id).all()
    if payload.tracks is None:
        for track in old_tracks:
            new_track = TimelineTrack(
                timeline_id=new_timeline.id, type=track.type, track_no=track.track_no,
                name=track.name, muted=track.muted, locked=track.locked,
            )
            db.add(new_track)
            db.flush()
            for clip in db.query(TimelineClip).filter(TimelineClip.track_id == track.id).all():
                db.add(
                    TimelineClip(
                        timeline_id=new_timeline.id, track_id=new_track.id, clip_id=clip.clip_id,
                        asset_url=clip.asset_url, start_ms=clip.start_ms, duration_ms=clip.duration_ms,
                        text_content=clip.text_content, params=clip.params,
                    )
                )
    else:
        for index, track in enumerate(payload.tracks, start=1):
            track_type = track.get("type") if isinstance(track, dict) else "video"
            if track_type not in TRACK_TYPES:
                raise HTTPException(status_code=422, detail={"code": "ERR_VALIDATION_FAILED", "message": "轨道类型不合法"})
            new_track = TimelineTrack(
                timeline_id=new_timeline.id,
                type=track_type,
                track_no=int(track.get("track_no") or index),
                name=track.get("name") or "",
                muted=bool(track.get("muted", False)),
                locked=bool(track.get("locked", False)),
            )
            db.add(new_track)
            db.flush()
            for clip in track.get("clips") or []:
                db.add(
                    TimelineClip(
                        timeline_id=new_timeline.id,
                        track_id=new_track.id,
                        clip_id=clip.get("clip_id"),
                        asset_url=clip.get("asset_url"),
                        start_ms=int(clip.get("start_ms") or 0),
                        duration_ms=int(clip.get("duration_ms") or 5000),
                        text_content=clip.get("text_content") or "",
                        params=clip.get("params") or {},
                    )
                )
    db.commit()
    db.refresh(new_timeline)
    return _timeline_detail(db, new_timeline)


@router.get("/timelines/{project_id}/versions")
def list_timeline_versions(
    project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    require_project_role(db, project_id, user)
    rows = (
        db.query(Timeline).filter(Timeline.project_id == project_id)
        .order_by(Timeline.version.desc(), Timeline.id.desc()).all()
    )
    return [serialize(r) for r in rows]


@router.delete("/timelines/{timeline_id}")
def delete_timeline_version(
    timeline_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    timeline = db.get(Timeline, timeline_id)
    if not timeline:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "时间轴版本不存在"})
    require_project_role(db, timeline.project_id, user, ("owner", "editor"))
    versions = db.query(Timeline).filter(Timeline.project_id == timeline.project_id).count()
    if versions <= 1:
        raise HTTPException(status_code=409, detail={"code": "ERR_CONFLICT", "message": "项目至少需要保留一个时间轴版本"})
    tracks = db.query(TimelineTrack).filter(TimelineTrack.timeline_id == timeline.id).all()
    track_ids = [track.id for track in tracks]
    if track_ids:
        db.query(TimelineClip).filter(TimelineClip.track_id.in_(track_ids)).delete(synchronize_session=False)
        db.query(TimelineTrack).filter(TimelineTrack.id.in_(track_ids)).delete(synchronize_session=False)
    db.delete(timeline)
    db.commit()
    return {"ok": True, "deleted_id": timeline_id}


@router.delete("/timeline-media/{media_id}")
def delete_timeline_media(
    media_id: int, project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    media = db.get(TimelineClip, media_id)
    if not media:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "素材不存在"})
    timeline = db.get(Timeline, media.timeline_id)
    if not timeline or timeline.project_id != project_id:
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "素材不存在"})
    require_project_role(db, project_id, user, ("owner", "editor"))
    track = db.get(TimelineTrack, media.track_id)
    if not track or track.type not in ("video", "voice", "bgm"):
        raise HTTPException(status_code=422, detail={"code": "ERR_VALIDATION_FAILED", "message": "该记录不是可删除的媒体素材"})
    timeline_ids = [row[0] for row in db.query(Timeline.id).filter(Timeline.project_id == project_id).all()]
    track_ids = [row[0] for row in db.query(TimelineTrack.id).filter(
        TimelineTrack.timeline_id.in_(timeline_ids), TimelineTrack.type.in_(("video", "voice", "bgm"))
    ).all()]
    db.query(TimelineClip).filter(
        TimelineClip.track_id.in_(track_ids), TimelineClip.asset_url == media.asset_url
    ).delete(synchronize_session=False)
    db.commit()
    return {"ok": True, "deleted_id": media_id}


@router.post("/projects/{project_id}/media/bulk-delete")
def bulk_delete_media(
    project_id: int, payload: BulkMediaDelete, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    require_project_role(db, project_id, user, ("owner", "editor"))
    clip_ids = list(dict.fromkeys(payload.clip_ids))
    media_ids = list(dict.fromkeys(payload.timeline_media_ids))
    stored_paths = list(dict.fromkeys(payload.stored_paths))
    if not clip_ids and not media_ids and not stored_paths:
        raise HTTPException(status_code=422, detail={"code": "ERR_VALIDATION_FAILED", "message": "请先选择素材"})
    clips = db.query(Clip).filter(Clip.project_id == project_id, Clip.id.in_(clip_ids)).all() if clip_ids else []
    if len(clips) != len(clip_ids):
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "部分图片素材不存在或不属于当前项目"})
    timeline_ids = [row[0] for row in db.query(Timeline.id).filter(Timeline.project_id == project_id).all()]
    media = db.query(TimelineClip).filter(
        TimelineClip.id.in_(media_ids), TimelineClip.timeline_id.in_(timeline_ids)
    ).all() if media_ids else []
    if len(media) != len(media_ids):
        raise HTTPException(status_code=404, detail={"code": "ERR_NOT_FOUND", "message": "部分视频/音频素材不存在或不属于当前项目"})
    for item in media:
        track = db.get(TimelineTrack, item.track_id)
        if not track or track.type not in ("video", "voice", "bgm"):
            raise HTTPException(status_code=422, detail={"code": "ERR_VALIDATION_FAILED", "message": "所选记录包含不可删除的素材"})
    urls = {item.asset_url for item in media if item.asset_url}
    if urls:
        track_ids = [row[0] for row in db.query(TimelineTrack.id).filter(
            TimelineTrack.timeline_id.in_(timeline_ids), TimelineTrack.type.in_(("video", "voice", "bgm"))
        ).all()]
        db.query(TimelineClip).filter(
            TimelineClip.track_id.in_(track_ids), TimelineClip.asset_url.in_(urls)
        ).delete(synchronize_session=False)
    stored_files: list[Path] = []
    project_root = (settings.STORAGE_DIR / "projects" / str(project_id)).resolve()
    for relative in stored_paths:
        requested = project_root / relative
        candidate = requested.resolve()
        cursor = requested
        has_symlink_parent = False
        while cursor != project_root and cursor != cursor.parent:
            if cursor.is_symlink():
                has_symlink_parent = True
                break
            cursor = cursor.parent
        if not candidate.is_relative_to(project_root) or candidate.suffix.lower() not in set().union(*MEDIA_EXTENSIONS.values()):
            raise HTTPException(status_code=422, detail={"code": "ERR_VALIDATION_FAILED", "message": "素材路径无效"})
        if not has_symlink_parent and candidate.is_file():
            stored_files.append(candidate)
        media_url = f"/files/projects/{project_id}/{Path(relative).as_posix()}"
        db.query(TimelineClip).filter(
            TimelineClip.timeline_id.in_(timeline_ids), TimelineClip.asset_url == media_url
        ).delete(synchronize_session=False)
    for clip in clips:
        db.query(TimelineClip).filter(TimelineClip.clip_id == clip.id).update(
            {TimelineClip.clip_id: None}, synchronize_session=False
        )
        db.delete(clip)
    db.commit()
    for stored_file in stored_files:
        stored_file.unlink(missing_ok=True)
    return {"ok": True, "deleted_clips": len(clips), "deleted_timeline_media": len(media),
            "deleted_stored_files": len(stored_files)}
