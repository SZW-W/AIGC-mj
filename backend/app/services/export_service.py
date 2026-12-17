"""导出服务：MP4 合成（H.264/AAC，含字幕轨）与剪映草稿包（三轨）。"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import uuid
import zipfile
from pathlib import Path
from urllib.parse import urlparse

import httpx
from PIL import Image, ImageDraw, ImageFont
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
                    suffix = Path(urlparse(str(resp.url)).path).suffix.lower()
                    if not suffix:
                        content_type = resp.headers.get("content-type", "").split(";", 1)[0].lower()
                        suffix = {"video/mp4": ".mp4", "video/webm": ".webm", "image/png": ".png", "image/jpeg": ".jpg"}.get(content_type, ".img")
                    path = folder / f"{uuid.uuid4().hex}{suffix}"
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


def _collect_audio_segments(db: Session, timeline: Timeline) -> list[dict]:
    tracks = db.query(TimelineTrack).filter(
        TimelineTrack.timeline_id == timeline.id, TimelineTrack.type.in_(("voice", "bgm"))
    ).all()
    segments: list[dict] = []
    for track in tracks:
        clips = (
            db.query(TimelineClip)
            .filter(TimelineClip.track_id == track.id)
            .order_by(TimelineClip.start_ms.asc())
            .all()
        )
        for clip in clips:
            if not clip.asset_url:
                continue
            segments.append(
                {
                    "asset_url": clip.asset_url,
                    "start_ms": max(0, int(clip.start_ms or 0)),
                    "duration_ms": max(1, int(clip.duration_ms or 1)),
                    "volume": float((clip.params or {}).get("volume", 1.0)),
                    "muted": bool(track.muted),
                    "track_type": track.type,
                }
            )
    return [segment for segment in segments if not segment["muted"]]


def _collect_subtitle_segments(db: Session, timeline: Timeline) -> list[dict]:
    track = db.query(TimelineTrack).filter(
        TimelineTrack.timeline_id == timeline.id, TimelineTrack.type == "subtitle"
    ).first()
    if not track:
        return []
    clips = (
        db.query(TimelineClip)
        .filter(TimelineClip.track_id == track.id)
        .order_by(TimelineClip.start_ms.asc())
        .all()
    )
    return [
        {"start_ms": max(0, int(clip.start_ms or 0)),
         "duration_ms": max(1, int(clip.duration_ms or 1)),
         "text": (clip.text_content or "").strip()}
        for clip in clips if (clip.text_content or "").strip()
    ]


def _srt_time(ms: int) -> str:
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, msec = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{msec:03d}"


def _stamp_ai_mark(image: Image.Image) -> None:
    """Add a legible AI-generated mark to the rendered frame."""
    draw = ImageDraw.Draw(image, "RGBA")
    font = ImageFont.load_default()
    for candidate in (
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        try:
            font = ImageFont.truetype(candidate, max(14, image.width // 48))
            break
        except Exception:  # noqa: BLE001
            continue
    text = "AI GENERATED"
    padding_x, padding_y = max(8, image.width // 100), max(5, image.width // 180)
    left = image.width - max(16, image.width // 50)
    top = image.height - max(16, image.height // 50)
    box = draw.textbbox((0, 0), text, font=font)
    text_width, text_height = box[2] - box[0], box[3] - box[1]
    x0, y0 = left - text_width - 2 * padding_x, top - text_height - 2 * padding_y
    draw.rounded_rectangle((x0, y0, left, top), radius=max(4, image.width // 200), fill=(3, 12, 26, 180))
    draw.text((x0 + padding_x, y0 + padding_y - box[1]), text, font=font, fill=(255, 255, 255, 235))


def build_mp4(
    db: Session,
    project: Project,
    timeline: Timeline,
    package: ExportPackage,
    resolution: str,
    options: dict | None = None,
) -> None:
    options = options or {}
    fps = int(options.get("fps") or timeline.fps or 30)
    bitrate_kbps = int(options.get("bitrate_kbps") or 6000)
    write_ai_mark = bool(options.get("write_ai_mark", False))
    hide_ai_mark = bool(options.get("hide_ai_mark", False))
    smooth_transitions = bool(options.get("smooth_transitions", True))
    frame_interpolation = bool(options.get("frame_interpolation", True))
    segments = _collect_segments(db, project, timeline)
    if not segments:
        raise RuntimeError("时间轴没有可导出的片段，请先生成视频片段")
    width, height = _dimensions(project, resolution)
    with tempfile.TemporaryDirectory(prefix="aigc_mp4_") as tmp:
        tmp_path = Path(tmp)
        ffmpeg = _ffmpeg_exe()
        audio_segments = _collect_audio_segments(db, timeline)
        subtitle_segments = _collect_subtitle_segments(db, timeline)
        rendered: list[Path] = []
        rendered_durations: list[int] = []
        embedded_audio_segments: list[dict] = []
        srt_lines: list[str] = []
        subs: list[tuple[int, int, str]] = []
        segment_cursor_ms = 0
        for i, seg in enumerate(segments):
            src = _download(seg["media_url"], tmp_path)
            if not src:
                continue
            duration = max(1000, int(seg["duration_ms"]))
            seconds = duration / 1000
            dst = tmp_path / f"segment_{i:05d}.mp4"
            is_video = src.suffix.lower() in {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
            if is_video:
                video_filter = (
                    f"scale={width}:{height}:force_original_aspect_ratio=increase,"
                    f"crop={width}:{height},setsar=1"
                )
                if frame_interpolation:
                    video_filter += f",minterpolate=fps={fps}:mi_mode=mci:mc_mode=obmc:me_mode=bidir:vsbmc=1"
                else:
                    video_filter += f",fps={fps}"
                if write_ai_mark and not hide_ai_mark:
                    video_filter += ",drawtext=text='AI GENERATED':fontcolor=white@0.92:fontsize=24:x=w-tw-24:y=h-th-24:box=1:boxcolor=black@0.62:boxborderw=8"
                # The regular video rendering path intentionally strips embedded
                # audio. Extract it first so picture-video clips remain audible
                # when the timeline has no separately generated voice track.
                if not any(item.get("track_type") == "voice" for item in audio_segments):
                    embedded_audio = tmp_path / f"embedded_audio_{i:05d}.wav"
                    extracted = subprocess.run(
                        [ffmpeg, "-y", "-i", str(src), "-map", "0:a:0", "-vn", "-ac", "2",
                         "-ar", "44100", "-c:a", "pcm_s16le", str(embedded_audio)],
                        capture_output=True, text=True,
                    )
                    if extracted.returncode == 0 and embedded_audio.exists():
                        embedded_audio_segments.append({
                            "path": embedded_audio, "start_ms": segment_cursor_ms,
                            "duration_ms": duration, "volume": 1.0,
                        })
                cmd = [ffmpeg, "-y", "-i", str(src), "-vf", video_filter, "-an", "-t", f"{seconds:.3f}",
                       "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", str(fps), str(dst)]
            else:
                if write_ai_mark and not hide_ai_mark:
                    with Image.open(src) as img:
                        img = img.convert("RGB")
                        img = img.resize((width, height))
                        _stamp_ai_mark(img)
                        marked = tmp_path / f"marked_{i:05d}.png"
                        img.save(marked, format="PNG")
                    src = marked
                frame_count = max(1, round(seconds * fps))
                motion_filter = (
                    f"scale={width}:{height}:force_original_aspect_ratio=increase,"
                    f"crop={width}:{height},"
                    f"zoompan=z='min(zoom+0.0006,1.08)':x='iw/2-(iw/zoom/2)':"
                    f"y='ih/2-(ih/zoom/2)':d=1:s={width}x{height}:fps={fps},"
                    f"trim=end_frame={frame_count},setpts=PTS-STARTPTS,setsar=1"
                )
                cmd = [ffmpeg, "-y", "-loop", "1", "-i", str(src), "-vf", motion_filter, "-an",
                       "-frames:v", str(frame_count), "-c:v", "libx264", "-preset", "veryfast",
                       "-pix_fmt", "yuv420p", "-r", str(fps), str(dst)]
            proc = subprocess.run(cmd, capture_output=True, text=True)
            if proc.returncode != 0:
                raise RuntimeError(f"镜头 {i + 1} 渲染失败：{proc.stderr[-500:]}")
            rendered.append(dst)
            rendered_durations.append(duration)
            segment_cursor_ms += duration
        transition_ms = 0
        video_input = None
        transition_boundaries = []
        if smooth_transitions and len(rendered) > 1:
            transition_ms = min(250, max(80, min(rendered_durations) // 4))
            transition_sec = transition_ms / 1000
            transition_boundaries = [sum(rendered_durations[:index]) for index in range(1, len(rendered))]
            filters = []
            current = "0:v"
            for index in range(1, len(rendered)):
                output_label = f"xfade{index}"
                offset_ms = sum(rendered_durations[:index]) - transition_ms * index
                filters.append(
                    f"[{current}][{index}:v]xfade=transition=fade:duration={transition_sec:.3f}:"
                    f"offset={offset_ms / 1000:.3f}[{output_label}]"
                )
                current = output_label
            video_input = tmp_path / "smooth_video.mp4"
            xfade_cmd = [ffmpeg, "-y"]
            for clip in rendered:
                xfade_cmd += ["-i", str(clip)]
            xfade_cmd += ["-filter_complex", ";".join(filters), "-map", f"[{current}]", "-an",
                          "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                          "-r", str(fps), "-t", f"{(sum(rendered_durations) - transition_ms * (len(rendered) - 1)) / 1000:.3f}",
                          str(video_input)]
            transition_proc = subprocess.run(xfade_cmd, capture_output=True, text=True)
            if transition_proc.returncode != 0:
                raise RuntimeError(f"镜头柔和转场失败：{transition_proc.stderr[-600:]}")

        def output_time_ms(original_ms: int) -> int:
            shifts = sum(1 for boundary in transition_boundaries if boundary <= original_ms)
            return max(0, original_ms - shifts * transition_ms)

        if subtitle_segments:
            subs = [
                (output_time_ms(seg["start_ms"]), output_time_ms(seg["start_ms"] + seg["duration_ms"]), seg["text"])
                for seg in subtitle_segments
            ]
        else:
            cursor = 0
            for seg, duration in zip(segments, rendered_durations):
                if seg.get("text"):
                    subs.append((output_time_ms(cursor), output_time_ms(cursor + duration), seg["text"]))
                cursor += duration
        if not rendered:
            raise RuntimeError("片段素材下载失败，无法合成")
        total_duration = (sum(rendered_durations) - transition_ms * (len(rendered) - 1)) / 1000
        concat_file = tmp_path / "concat.txt"
        concat_file.write_text("\n".join(f"file '{clip.as_posix()}'" for clip in rendered), encoding="utf-8")

        srt_path = tmp_path / "subtitle.srt"
        for idx, (start, end, text) in enumerate(subs, start=1):
            srt_lines.append(f"{idx}\n{_srt_time(start)} --> {_srt_time(end)}\n{text}\n")
        srt_path.write_text("\n".join(srt_lines), encoding="utf-8")

        output = tmp_path / "output.mp4"
        cmd = [ffmpeg, "-y"]
        if video_input:
            cmd += ["-i", str(video_input)]
        else:
            cmd += ["-f", "concat", "-safe", "0", "-i", str(concat_file)]
        audio_inputs: list[dict] = []
        for segment in audio_segments:
            src = _download(segment["asset_url"], tmp_path)
            if src:
                audio_inputs.append({**segment, "path": src})
        audio_inputs.extend(embedded_audio_segments)
        for audio in audio_inputs:
            cmd += ["-i", str(audio["path"])]
        if not audio_inputs:
            cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"]
        if subs:
            cmd += ["-i", str(srt_path)]
        cmd += ["-map", "0:v:0"]
        if audio_inputs:
            filters = []
            labels = []
            for i, audio in enumerate(audio_inputs, start=1):
                delay = output_time_ms(audio["start_ms"])
                duration = audio["duration_ms"] / 1000
                label = f"a{i}"
                filters.append(
                    f"[{i}:a]atrim=duration={duration:.3f},asetpts=PTS-STARTPTS,"
                    f"adelay={delay}|{delay},volume={audio['volume']:.3f}[{label}]"
                )
                labels.append(f"[{label}]")
            filters.append(
                f"{''.join(labels)}amix=inputs={len(labels)}:duration=longest:dropout_transition=0:normalize=0,"
                f"alimiter=limit=0.95,apad=pad_dur={total_duration:.3f},"
                f"atrim=duration={total_duration:.3f}[aout]"
            )
            cmd += ["-filter_complex", ";".join(filters), "-map", "[aout]"]
        else:
            cmd += ["-map", "1:a:0"]
        if subs:
            subtitle_input = 1 + len(audio_inputs) if audio_inputs else 2
            cmd += ["-map", f"{subtitle_input}:s:0"]
        cmd += [
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", str(fps),
            "-b:v", f"{bitrate_kbps}k", "-maxrate", f"{int(bitrate_kbps * 1.1)}k",
            "-bufsize", f"{bitrate_kbps * 2}k",
            "-c:a", "aac", "-b:a", "128k",
        ]
        if write_ai_mark:
            cmd += ["-metadata", "comment=AI-generated content"]
        if subs:
            cmd += ["-c:s", "mov_text", "-metadata:s:s:0", "language=chi"]
        cmd += ["-t", f"{total_duration:.3f}", str(output)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg 合成失败：{proc.stderr[-600:]}")
        content = output.read_bytes()
    _, rel = storage.save_bytes(project.id, "export", content, "mp4")
    package.status = "SUCCEEDED"
    package.file_url = rel
    package.file_size = len(content)
    ai_label = "AI 标识已隐藏" if write_ai_mark and hide_ai_mark else (
        "已写入 AI 标识" if write_ai_mark else "未写入 AI 标识"
    )
    edit_notes = []
    if smooth_transitions and len(rendered) > 1:
        edit_notes.append(f"{transition_ms}ms 柔和转场")
    if frame_interpolation:
        edit_notes.append("运动插帧")
    details = " · ".join(edit_notes) if edit_notes else "硬切转场"
    package.message = f"已合成 {len(rendered)} 个镜头（视频保留动态，静帧添加缓慢运镜）· {details} · {fps}fps · {bitrate_kbps}kbps · {ai_label}"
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
        audio_segments = _collect_audio_segments(db, timeline)
        root = Path(tmp) / "draft"
        materials_dir = root / "materials"
        materials_dir.mkdir(parents=True, exist_ok=True)

        video_items = []
        audio_items = []
        text_items = []
        video_segments = []
        draft_audio_segments = []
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

        for i, seg in enumerate(audio_segments):
            src = _download(seg["asset_url"], materials_dir)
            if not src:
                continue
            filename = f"audio_{i:04d}{src.suffix or '.mp3'}"
            target = materials_dir / filename
            shutil.copyfile(src, target)
            material_id = f"audio_{i}"
            audio_items.append({"id": material_id, "path": f"materials/{filename}"})
            draft_audio_segments.append(
                {
                    "id": str(uuid.uuid4()),
                    "material_id": material_id,
                    "target_timerange": {
                        "start": seg["start_ms"],
                        "duration": seg["duration_ms"],
                    },
                    "source_timerange": {"start": 0, "duration": seg["duration_ms"]},
                    "volume": seg["volume"],
                }
            )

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
                {"type": "audio", "segments": draft_audio_segments},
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
