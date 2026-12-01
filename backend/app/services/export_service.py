"""导出服务：MP4 合成（H.264/AAC，含字幕轨）与剪映草稿包（三轨）。"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import uuid
import zipfile
from pathlib import Path

import httpx
from PIL import Image
from sqlalchemy.orm import Session

from ..models import Clip, ExportPackage, Project, Shot, Timeline, TimelineClip, TimelineTrack
from . import storage


def _ffmpeg_exe() -> str:
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001
        exe = shutil.which("ffmpeg")
        if exe:
            return exe
        raise RuntimeError("未安装 ffmpeg，无法合成 MP4")


def _download(url: str, folder: Path) -> Path | None:
    local = storage.local_path_from_url(url)
    if local and local.exists():
        return local
    if url.startswith("http"):
        try:
            with httpx.Client(timeout=60, follow_redirects=True) as client:
                resp = client.get(url)
                if resp.status_code < 400:
                    path = folder / f"{uuid.uuid4().hex}.img"
                    path.write_bytes(resp.content)
                    return path
        except Exception:  # noqa: BLE001
            return None
    return None


def _dimensions(project: Project, resolution: str | None) -> tuple[int, int]:
    if (resolution or "").lower() in ("720p",):
        return (720, 1280) if (project.aspect_ratio or "9:16") == "9:16" else (1280, 720)
    return (1080, 1920) if (project.aspect_ratio or "9:16") == "9:16" else (1920, 1080)


def _collect_segments(db: Session, project: Project, timeline: Timeline) -> list[dict]:
    tracks = db.query(TimelineTrack).filter(TimelineTrack.timeline_id == timeline.id).all()
    video_track = next((t for t in tracks if t.type == "video"), None)
    segments: list[dict] = []
    if video_track:
        clips = (
            db.query(TimelineClip)
            .filter(TimelineClip.track_id == video_track.id)
            .order_by(TimelineClip.start_ms.asc())
            .all()
        )
        for tc in clips:
            media_url = tc.asset_url
            duration_ms = tc.duration_ms or 5000
            text = tc.text_content or ""
            if tc.clip_id:
                clip = db.get(Clip, tc.clip_id)
                if clip:
                    media_url = media_url or clip.media_url
                    duration_ms = duration_ms or int(float(clip.duration_sec or 5) * 1000)
                    shot = db.get(Shot, clip.shot_id)
                    text = text or (shot.dialogue if shot else "")
            if media_url:
                segments.append({"media_url": media_url, "duration_ms": int(duration_ms), "text": text})
    if not segments:
        clips = db.query(Clip).filter(Clip.project_id == project.id).all()
        latest: dict[int, Clip] = {}
        for c in clips:
            if c.shot_id not in latest or c.version > latest[c.shot_id].version:
                latest[c.shot_id] = c
        ordered = sorted(
            latest.values(),
            key=lambda c: (c.shot_id),
        )
        for c in ordered:
            shot = db.get(Shot, c.shot_id)
            segments.append(
                {
                    "media_url": c.media_url,
                    "duration_ms": int(float(c.duration_sec or 5) * 1000),
                    "text": shot.dialogue if shot else "",
                }
            )
    return segments


def _srt_time(ms: int) -> str:
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, msec = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{msec:03d}"


def build_mp4(db: Session, project: Project, timeline: Timeline, package: ExportPackage, resolution: str) -> None:
    segments = _collect_segments(db, project, timeline)
    if not segments:
        raise RuntimeError("时间轴没有可导出的片段，请先生成视频片段")
    width, height = _dimensions(project, resolution)
    with tempfile.TemporaryDirectory(prefix="aigc_mp4_") as tmp:
        tmp_path = Path(tmp)
        images: list[Path] = []
        srt_lines: list[str] = []
        cursor = 0
        subs: list[tuple[int, int, str]] = []
        for i, seg in enumerate(segments):
            src = _download(seg["media_url"], tmp_path)
            if not src:
                continue
            dst = tmp_path / f"frame_{i:05d}.png"
            with Image.open(src) as img:
                img = img.convert("RGB")
                img = img.resize((width, height))
                img.save(dst, format="PNG")
            images.append(dst)
            duration = max(1000, int(seg["duration_ms"]))
            if seg.get("text"):
                subs.append((cursor, cursor + duration, seg["text"]))
            cursor += duration
        if not images:
            raise RuntimeError("片段素材下载失败，无法合成")
        concat_file = tmp_path / "concat.txt"
        lines = []
        for i, img in enumerate(images):
            lines.append(f"file '{img.as_posix()}'")
            lines.append(f"duration {max(1, segments[i]['duration_ms']) / 1000:.3f}")
        lines.append(f"file '{images[-1].as_posix()}'")
        concat_file.write_text("\n".join(lines), encoding="utf-8")

        srt_path = tmp_path / "subtitle.srt"
        for idx, (start, end, text) in enumerate(subs, start=1):
            srt_lines.append(f"{idx}\n{_srt_time(start)} --> {_srt_time(end)}\n{text}\n")
        srt_path.write_text("\n".join(srt_lines), encoding="utf-8")

        output = tmp_path / "output.mp4"
        cmd = [
            _ffmpeg_exe(), "-y", "-f", "concat", "-safe", "0", "-i", str(concat_file),
            "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
        ]
        if subs:
            cmd += ["-i", str(srt_path)]
        cmd += ["-map", "0:v:0", "-map", "1:a:0"]
        if subs:
            cmd += ["-map", "2:s:0"]
        cmd += [
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", "30",
            "-c:a", "aac", "-b:a", "128k", "-shortest",
        ]
        if subs:
            cmd += ["-c:s", "mov_text", "-metadata:s:s:0", "language=chi"]
        cmd += [str(output)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg 合成失败：{proc.stderr[-600:]}")
        content = output.read_bytes()
    _, rel = storage.save_bytes(project.id, "export", content, "mp4")
    package.status = "SUCCEEDED"
    package.file_url = rel
    package.file_size = len(content)
    package.message = f"已合成 {len(images)} 个镜头"
    db.commit()


def build_jianying(
    db: Session, project: Project, timeline: Timeline, package: ExportPackage, target_version: str
) -> None:
    segments = _collect_segments(db, project, timeline)
    if not segments:
        raise RuntimeError("时间轴没有可导出的片段")
    width, height = _dimensions(project, None)
    fps = timeline.fps or 30
    with tempfile.TemporaryDirectory(prefix="aigc_jy_") as tmp:
        root = Path(tmp) / "draft"
        materials_dir = root / "materials"
        materials_dir.mkdir(parents=True, exist_ok=True)

        video_items = []
        audio_items = []
        text_items = []
        video_segments = []
        subtitle_segments = []
        cursor = 0
        for i, seg in enumerate(segments):
            src = _download(seg["media_url"], materials_dir)
            if not src:
                continue
            filename = f"clip_{i:04d}{src.suffix or '.png'}"
            target = materials_dir / filename
            shutil.copyfile(src, target)
            duration_ms = max(1000, int(seg["duration_ms"]))
            video_items.append(
                {"id": f"video_{i}", "path": f"materials/{filename}", "duration": duration_ms}
            )
            video_segments.append(
                {
                    "id": str(uuid.uuid4()),
                    "material_id": f"video_{i}",
                    "target_timerange": {"start": cursor, "duration": duration_ms},
                    "source_timerange": {"start": 0, "duration": duration_ms},
                    "speed": 1.0,
                    "volume": 0.0,
                }
            )
            if seg.get("text"):
                text_items.append(
                    {"id": f"text_{i}", "content": seg["text"], "font_size": 12}
                )
                subtitle_segments.append(
                    {
                        "id": str(uuid.uuid4()),
                        "material_id": f"text_{i}",
                        "target_timerange": {"start": cursor, "duration": duration_ms},
                    }
                )
            cursor += duration_ms

        draft_content = {
            "draft_id": uuid.uuid4().hex,
            "duration": cursor,
            "canvas_config": {"width": width, "height": height, "ratio": project.aspect_ratio},
            "fps": fps,
            "version": 360000,
            "materials": {
                "videos": video_items,
                "audios": audio_items,
                "texts": text_items,
            },
            "tracks": [
                {"type": "video", "segments": video_segments},
                {"type": "audio", "segments": []},
                {"type": "text", "segments": subtitle_segments},
            ],
            "extra_info": {"export_tracks": ["video", "audio", "subtitle"], "target_version": target_version},
        }
        draft_meta = {
            "draft_id": draft_content["draft_id"],
            "draft_name": f"{project.name}_草稿",
            "draft_root_path": "",
            "draft_fold_path": "",
            "draft_timeline_materials_size": sum(int(s["duration_ms"]) for s in segments),
            "tm_draft_create": 0,
            "tm_draft_modified": 0,
            "tm_duration": cursor,
            "target_version": target_version,
        }
        (root / "draft_content.json").write_text(
            json.dumps(draft_content, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (root / "draft_meta_info.json").write_text(
            json.dumps(draft_meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        zip_path = Path(tmp) / "draft.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for file in root.rglob("*"):
                if file.is_file():
                    zf.write(file, file.relative_to(root))
        content = zip_path.read_bytes()
    _, rel = storage.save_bytes(project.id, "export", content, "zip")
    package.status = "SUCCEEDED"
    package.file_url = rel
    package.file_size = len(content)
    package.message = f"已打包 {len(segments)} 个镜头，目标版本 {target_version}"
    db.commit()
