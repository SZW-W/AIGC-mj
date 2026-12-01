from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user, require_project_role
from ..models import Clip, Project, Shot, Timeline, TimelineClip, TimelineTrack, User
from ..utils import serialize

router = APIRouter(tags=["非线性编辑"])

TRACK_TYPES = ("video", "voice", "bgm", "subtitle")


class TimelinePatch(BaseModel):
    name: str | None = None
    resolution: str | None = None
    fps: int | None = None
    status: str | None = None
    version_note: str = ""
    tracks: list | None = None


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
    subtitle_track = next((t for t in tracks if t.type == "subtitle"), None)
    if not video_track:
        return
    db.query(TimelineClip).filter(TimelineClip.track_id == video_track.id).delete()
    if subtitle_track:
        db.query(TimelineClip).filter(TimelineClip.track_id == subtitle_track.id).delete()
    clips = db.query(Clip).filter(Clip.project_id == project.id).all()
    latest: dict[int, Clip] = {}
    for clip in clips:
        if clip.shot_id not in latest or clip.version > latest[clip.shot_id].version:
            latest[clip.shot_id] = clip
    shots = db.query(Shot).filter(Shot.project_id == project.id).order_by(Shot.shot_no.asc()).all()
    cursor = 0
    for shot in shots:
        clip = latest.get(shot.id)
        if not clip:
            continue
        duration = int(float(clip.duration_sec or shot.duration_sec or 5) * 1000)
        db.add(
            TimelineClip(
                timeline_id=timeline.id, track_id=video_track.id, clip_id=clip.id,
                asset_url=clip.media_url, start_ms=cursor, duration_ms=duration,
            )
        )
        if subtitle_track and shot.dialogue:
            db.add(
                TimelineClip(
                    timeline_id=timeline.id, track_id=subtitle_track.id, start_ms=cursor,
                    duration_ms=duration, text_content=shot.dialogue,
                )
            )
        cursor += duration
    db.commit()


@router.get("/timelines/{project_id}")
def get_project_timeline(
    project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    require_project_role(db, project_id, user)
    project = db.get(Project, project_id)
    timeline = (
        db.query(Timeline).filter(Timeline.project_id == project_id).order_by(Timeline.version.desc()).first()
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
        db.query(Timeline).filter(Timeline.project_id == project_id).order_by(Timeline.version.desc()).all()
    )
    return [serialize(r) for r in rows]
