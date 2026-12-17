"""Project-scoped video and speech generation using the selected capability models."""
import asyncio
import subprocess
import tempfile
from urllib.parse import urlparse
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user, require_project_role
from ..models import Project, Shot, Timeline, TimelineClip, TimelineTrack, User
from ..services import gateway, storage
from .timeline import _create_default_timeline, auto_fill_timeline

router = APIRouter(tags=["视频与语音生成"])


class MediaRequest(BaseModel):
    project_id: int
    shot_id: int
    prompt: str | None = Field(default=None, max_length=4000)
    text: str | None = Field(default=None, max_length=4000)
    voice: str | None = Field(default=None, max_length=100)
    duration_sec: int | None = Field(default=None, ge=1, le=12)


def _fail(message: str, status: int = 502):
    raise HTTPException(status_code=status, detail={"code": "ERR_MEDIA_GENERATION", "message": message})


def _project_shot(db: Session, payload: MediaRequest, user: User):
    require_project_role(db, payload.project_id, user, ("owner", "editor"))
    project = db.get(Project, payload.project_id)
    shot = db.get(Shot, payload.shot_id)
    if not shot or shot.project_id != project.id:
        _fail("镜头不存在或不属于当前项目", 404)
    return project, shot


def _validate_video_provider(resolved):
    if (resolved.provider.platform or "").lower() not in {"bailian", "aliyun", "dashscope", "agnes", "seedance"}:
        _fail(
            f"当前选择的供应商“{resolved.provider.name}”尚未接入视频生成协议。请在模型设置中选择已接通的视频供应商。",
            400,
        )


def _provider_root(provider) -> str:
    parsed = urlparse(provider.base_url or "")
    if not parsed.scheme or not parsed.netloc:
        _fail("供应商 base_url 配置无效", 400)
    return f"{parsed.scheme}://{parsed.netloc}"


def _auth_headers(resolved, extra: dict | None = None):
    if not resolved.api_key:
        _fail("所选模型供应商没有配置 API Key", 400)
    headers = {"Authorization": f"Bearer {resolved.api_key}"}
    headers.update({str(k): str(v) for k, v in (resolved.provider.headers or {}).items()})
    headers.update(extra or {})
    return headers


async def _trim_video(content: bytes, duration_sec: int) -> bytes:
    """Trim provider output to the requested duration, re-encoding for an exact MP4 cut."""
    from ..services.export_service import _ffmpeg_exe

    def run_ffmpeg() -> bytes:
        with tempfile.TemporaryDirectory(prefix="aigc-video-trim-") as temp_dir:
            source = Path(temp_dir) / "source.mp4"
            output = Path(temp_dir) / "trimmed.mp4"
            source.write_bytes(content)
            command = [
                _ffmpeg_exe(), "-y", "-i", str(source), "-t", str(duration_sec),
                "-map", "0:v:0", "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast",
                "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart",
                str(output),
            ]
            result = subprocess.run(command, capture_output=True, text=True, timeout=180)
            if result.returncode != 0 or not output.exists():
                raise RuntimeError(result.stderr[-800:] or "ffmpeg 未能裁剪视频")
            return output.read_bytes()

    try:
        return await asyncio.to_thread(run_ffmpeg)
    except Exception as exc:
        _fail(f"已生成视频，但裁剪为 {duration_sec} 秒失败：{exc}")


def _upstream_error(resp: httpx.Response, label: str):
    try:
        body = resp.json()
        message = body.get("message") or body.get("error", {}).get("message") or str(body)
    except Exception:
        message = resp.text[:500]
    _fail(f"{label}上游请求失败（HTTP {resp.status_code}）：{str(message)[:500]}")


async def _generate_bailian_video(resolved, prompt: str, duration_sec: int) -> bytes:
    root = _provider_root(resolved.provider)
    timeout = httpx.Timeout(900, connect=20)
    headers = _auth_headers(resolved, {"Content-Type": "application/json", "X-DashScope-Async": "enable"})
    body = {"model": resolved.model_name, "input": {"prompt": prompt},
            "parameters": {"duration": duration_sec}}
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            response = await client.post(f"{root}/api/v1/services/aigc/video-generation/video-synthesis", headers=headers, json=body)
        except httpx.HTTPError as exc:
            _fail(f"百炼视频任务提交失败：{exc}")
        if response.status_code >= 400:
            _upstream_error(response, "百炼视频生成")
        data = response.json()
        task_id = (data.get("output") or {}).get("task_id")
        if not task_id:
            _fail("百炼没有返回视频任务编号")
        for _ in range(180):
            await asyncio.sleep(3)
            try:
                status_response = await client.get(f"{root}/api/v1/tasks/{task_id}", headers=_auth_headers(resolved))
            except httpx.HTTPError as exc:
                _fail(f"百炼视频任务查询失败：{exc}")
            if status_response.status_code >= 400:
                _upstream_error(status_response, "百炼视频任务查询")
            result = status_response.json()
            output = result.get("output") or {}
            status = str(output.get("task_status", "")).upper()
            if status == "SUCCEEDED":
                video_url = output.get("video_url") or output.get("url")
                if not video_url:
                    _fail("百炼任务成功，但响应中没有视频地址")
                try:
                    media = await client.get(video_url)
                except httpx.HTTPError as exc:
                    _fail(f"下载生成视频失败：{exc}")
                if media.status_code >= 400:
                    _upstream_error(media, "视频下载")
                return media.content
            if status in {"FAILED", "CANCELED", "CANCELLED"}:
                _fail(f"百炼视频生成失败：{output.get('message') or output.get('task_status')}")
        _fail("百炼视频生成超时，请稍后检查任务状态")


async def _generate_agnes_video(resolved, prompt: str, duration_sec: float, aspect_ratio: str = "9:16") -> bytes:
    """Agnes Video API: POST /v1/videos then poll /agnesapi?video_id=..."""
    provider = resolved.provider
    base_url = (provider.base_url or "").rstrip("/")
    if not base_url:
        _fail("Agnes AI 视频供应商没有配置 base_url", 400)
    headers = _auth_headers(resolved, {"Content-Type": "application/json"})
    requested_seconds = max(1, min(12, round(float(duration_sec or 5))))
    # This Agnes model only accepts 4–12 seconds. For 1–3 seconds, request
    # the minimum supported clip and trim it locally to the user's duration.
    provider_seconds = max(4, requested_seconds)
    seconds = str(provider_seconds)
    ratios = {"16:9", "9:16", "1:1", "4:3", "3:4", "21:9"}
    body = {
        "model": resolved.model_name,
        "prompt": prompt,
        "seconds": seconds,
        "mode": "text",
        "size": "720P",
        "aspect_ratio": aspect_ratio if aspect_ratio in ratios else "9:16",
    }
    timeout = httpx.Timeout(provider.timeout_sec or 900, connect=20)
    root = _provider_root(provider)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            response = await client.post(f"{base_url}/videos", headers=headers, json=body)
        except httpx.HTTPError as exc:
            _fail(f"Agnes AI 视频任务提交失败：{exc}")
        if response.status_code >= 400:
            _upstream_error(response, "Agnes AI 视频生成")
        result = response.json()
        video_id = result.get("video_id") or result.get("id") or result.get("task_id")
        if not video_id:
            _fail(f"Agnes AI 没有返回 video_id：{str(result)[:300]}")

        query = {"video_id": str(video_id), "model_name": resolved.model_name}
        for _ in range(300):
            await asyncio.sleep(2)
            try:
                status_response = await client.get(
                    f"{root}/agnesapi", params=query, headers=_auth_headers(resolved)
                )
            except httpx.HTTPError as exc:
                _fail(f"Agnes AI 视频任务查询失败：{exc}")
            if status_response.status_code >= 400:
                _upstream_error(status_response, "Agnes AI 视频任务查询")
            task = status_response.json()
            status = str(task.get("status", "")).lower()
            if status == "completed":
                video_url = task.get("url") or task.get("video_url")
                if not video_url:
                    _fail("Agnes AI 任务已完成，但响应中没有视频地址")
                try:
                    media = await client.get(video_url)
                except httpx.HTTPError as exc:
                    _fail(f"下载 Agnes AI 视频失败：{exc}")
                if media.status_code >= 400:
                    _upstream_error(media, "Agnes AI 视频下载")
                if requested_seconds < provider_seconds:
                    return await _trim_video(media.content, requested_seconds)
                return media.content
            if status in {"failed", "error", "cancelled", "canceled"}:
                _fail(f"Agnes AI 视频生成失败：{task.get('error') or task.get('message') or '任务失败'}")
        _fail("Agnes AI 视频生成超时，请稍后检查任务状态")


async def _generate_seedance_video(resolved, prompt: str, duration_sec: int, aspect_ratio: str = "9:16") -> bytes:
    """Seedance gateway using the OpenAI-compatible asynchronous video API."""
    base_url = (resolved.provider.base_url or "").rstrip("/")
    if not base_url:
        _fail("Seedance API 没有配置 base_url", 400)
    headers = _auth_headers(resolved, {"Content-Type": "application/json"})
    body = {"model": resolved.model_name, "prompt": prompt, "seconds": str(duration_sec),
            "size": "720x1280" if aspect_ratio == "9:16" else "1280x720"}
    timeout = httpx.Timeout(resolved.provider.timeout_sec or 900, connect=20)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            response = await client.post(f"{base_url}/videos", headers=headers, json=body)
        except httpx.HTTPError as exc:
            _fail(f"Seedance 视频任务提交失败：{exc}")
        if response.status_code >= 400:
            _upstream_error(response, "Seedance 视频生成")
        task = response.json()
        video_id = task.get("id") or task.get("video_id") or task.get("task_id")
        if not video_id:
            _fail(f"Seedance 没有返回任务编号：{str(task)[:300]}")
        for _ in range(300):
            status = str(task.get("status") or task.get("state") or "").lower()
            if status in {"completed", "succeeded", "success"}:
                video_url = task.get("url") or task.get("video_url") or (task.get("output") or {}).get("url")
                if video_url:
                    media = await client.get(video_url)
                    if media.status_code >= 400:
                        _upstream_error(media, "Seedance 视频下载")
                    return media.content
                # OpenAI video API exposes the result through /videos/{id}/content.
                media = await client.get(f"{base_url}/videos/{video_id}/content", headers=_auth_headers(resolved))
                if media.status_code >= 400:
                    _upstream_error(media, "Seedance 视频下载")
                return media.content
            if status in {"failed", "error", "cancelled", "canceled"}:
                _fail(f"Seedance 视频生成失败：{task.get('error') or task.get('message') or status}")
            await asyncio.sleep(2)
            try:
                response = await client.get(f"{base_url}/videos/{video_id}", headers=_auth_headers(resolved))
            except httpx.HTTPError as exc:
                _fail(f"Seedance 视频任务查询失败：{exc}")
            if response.status_code >= 400:
                _upstream_error(response, "Seedance 视频任务查询")
            task = response.json()
        _fail("Seedance 视频生成超时，请稍后查看供应商任务状态")


async def _generate_bailian_speech(resolved, text: str, voice: str | None) -> bytes:
    root = _provider_root(resolved.provider)
    body = {"model": resolved.model_name, "input": {"text": text},
            "parameters": {"voice": voice or "longxiaochun", "format": "mp3", "sample_rate": 24000}}
    async with httpx.AsyncClient(timeout=httpx.Timeout(resolved.provider.timeout_sec or 120, connect=20)) as client:
        try:
            response = await client.post(f"{root}/api/v1/services/audio/tts/generation",
                                         headers=_auth_headers(resolved, {"Content-Type": "application/json"}), json=body)
        except httpx.HTTPError as exc:
            _fail(f"百炼语音请求失败：{exc}")
        if response.status_code >= 400:
            _upstream_error(response, "百炼语音生成")
        data = response.json()
        output = data.get("output") or {}
        audio_url = output.get("audio_url") or output.get("url")
        if audio_url:
            try:
                media = await client.get(audio_url)
            except httpx.HTTPError as exc:
                _fail(f"下载生成语音失败：{exc}")
            if media.status_code >= 400:
                _upstream_error(media, "语音下载")
            return media.content
        audio = output.get("audio")
        if isinstance(audio, str):
            import base64
            try:
                return base64.b64decode(audio)
            except Exception:
                pass
        _fail("百炼语音响应中没有可用音频内容或下载地址")


async def _generate_openai_compatible_speech(resolved, text: str, voice: str | None) -> bytes:
    """Generate speech through a provider's OpenAI-compatible audio endpoint."""
    url = f"{(resolved.provider.base_url or '').rstrip('/')}/audio/speech"
    body = {"model": resolved.model_name, "input": text, "voice": voice or "female-shaonv",
            "response_format": "mp3"}
    async with httpx.AsyncClient(timeout=httpx.Timeout(resolved.provider.timeout_sec or 120, connect=20)) as client:
        try:
            response = await client.post(url, headers=_auth_headers(resolved, {"Content-Type": "application/json"}), json=body)
        except httpx.HTTPError as exc:
            _fail(f"兼容语音请求失败：{exc}")
        if response.status_code >= 400:
            _upstream_error(response, "兼容语音生成")
        if not response.content:
            _fail("百炼兼容语音接口返回了空音频")
        return response.content


async def _generate_minimax_speech(resolved, text: str, voice: str | None) -> bytes:
    root = _provider_root(resolved.provider)
    body = {"model": resolved.model_name, "text": text,
            "voice_setting": {"voice_id": voice or "female-shaonv", "speed": 1, "vol": 1, "pitch": 0},
            "audio_setting": {"sample_rate": 32000, "bitrate": 128000, "format": "mp3", "channel": 1}}
    async with httpx.AsyncClient(timeout=httpx.Timeout(resolved.provider.timeout_sec or 120, connect=20)) as client:
        try:
            response = await client.post(f"{root}/v1/t2a_v2", headers=_auth_headers(resolved, {"Content-Type": "application/json"}), json=body)
        except httpx.HTTPError as exc:
            _fail(f"MiniMax 语音请求失败：{exc}")
        if response.status_code >= 400:
            _upstream_error(response, "MiniMax 语音生成")
        result = response.json()
        status_code = (result.get("base_resp") or {}).get("status_code", 0)
        if status_code not in (0, None):
            _fail(f"MiniMax 语音生成失败：{(result.get('base_resp') or {}).get('status_msg', status_code)}")
        audio_hex = (result.get("data") or {}).get("audio")
        if not audio_hex:
            _fail("MiniMax 响应中没有音频数据")
        try:
            return bytes.fromhex(audio_hex)
        except ValueError:
            _fail("MiniMax 返回了无效的音频数据")


def _add_to_timeline(db: Session, project: Project, user: User, track_type: str, media_url: str, duration_ms: int, text: str, shot_id: int):
    timeline = (db.query(Timeline).filter(Timeline.project_id == project.id)
                .order_by(Timeline.version.desc(), Timeline.id.desc()).first())
    if not timeline:
        timeline = _create_default_timeline(db, project, user)
    track = (db.query(TimelineTrack).filter(TimelineTrack.timeline_id == timeline.id,
                                             TimelineTrack.type == track_type)
             .order_by(TimelineTrack.track_no.asc()).first())
    if not track:
        max_no = db.query(TimelineTrack.track_no).filter(TimelineTrack.timeline_id == timeline.id).order_by(TimelineTrack.track_no.desc()).first()
        track = TimelineTrack(timeline_id=timeline.id, type=track_type, track_no=(max_no[0] if max_no else 0) + 1,
                              name="AI生成视频" if track_type == "video" else "AI配音")
        db.add(track)
        db.flush()
    last = (db.query(TimelineClip).filter(TimelineClip.track_id == track.id)
            .order_by(TimelineClip.start_ms.desc()).first())
    start_ms = last.start_ms + last.duration_ms if last else 0
    db.add(TimelineClip(timeline_id=timeline.id, track_id=track.id, asset_url=media_url,
                        start_ms=start_ms, duration_ms=duration_ms, text_content=text,
                        params={"generated_by": "media-generation", "shot_id": shot_id,
                                "media_type": "video" if track_type == "video" else "audio"}))
    db.commit()
    # Rebuild the edit sequence after each generated asset so it always reflects
    # generated video in storyboard order, with no storyboard-image placeholders.
    project_timeline = (db.query(Timeline).filter(Timeline.project_id == project.id)
                        .order_by(Timeline.version.desc(), Timeline.id.desc()).first())
    if project_timeline:
        auto_fill_timeline(db, project, project_timeline)
    return timeline.id


@router.post("/media-generation/video")
async def generate_video(payload: MediaRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    project, shot = _project_shot(db, payload, user)
    prompt = (payload.prompt or "\n".join(part for part in [shot.action, shot.dialogue] if part)).strip()
    if not prompt:
        _fail("该镜头没有画面描述，请先补充动作/画面", 422)
    try:
        resolved = gateway.resolve_provider(db, "video", project_id=project.id, user_id=user.id)
    except gateway.GatewayError as exc:
        _fail(exc.message, exc.status)
    _validate_video_provider(resolved)
    platform = (resolved.provider.platform or "").lower()
    default_duration = max(1, min(12, round(float(shot.duration_sec or 5))))
    requested_duration = int(payload.duration_sec if payload.duration_sec is not None else default_duration)
    if not 1 <= requested_duration <= 12:
        _fail("视频时长需在 1–12 秒之间，请调整生成时长", 422)
    provider_duration = max(4, requested_duration) if platform == "agnes" else requested_duration
    if platform == "agnes":
        content = await _generate_agnes_video(
            resolved, prompt, requested_duration, project.aspect_ratio or "9:16"
        )
    elif platform == "seedance":
        content = await _generate_seedance_video(
            resolved, prompt, requested_duration, project.aspect_ratio or "9:16"
        )
    else:
        content = await _generate_bailian_video(resolved, prompt, requested_duration)
    _, media_url = storage.save_bytes(project.id, "generated/video", content, "mp4")
    timeline_id = _add_to_timeline(db, project, user, "video", media_url,
                                   requested_duration * 1000, prompt, shot.id)
    gateway.record_usage(
        db, resolved.provider, "video", resolved.model_name, project_id=project.id,
        user_id=user.id, generated_sec=provider_duration,
    )
    return {"media_url": media_url, "model": resolved.model_name, "timeline_id": timeline_id,
            "duration_sec": requested_duration, "provider_duration_sec": provider_duration}


@router.post("/media-generation/speech")
async def generate_speech(payload: MediaRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    project, shot = _project_shot(db, payload, user)
    text = (payload.text or shot.dialogue or "").strip()
    if not text:
        _fail("该镜头没有台词，请先补充台词", 422)
    try:
        resolved = gateway.resolve_provider(db, "tts", project_id=project.id, user_id=user.id)
    except gateway.GatewayError as exc:
        _fail(exc.message, exc.status)
    platform = (resolved.provider.platform or "").lower()
    if platform in {"bailian", "aliyun", "dashscope"}:
        if resolved.model_name.lower().startswith("minimax/"):
            content = await _generate_openai_compatible_speech(resolved, text, payload.voice)
        else:
            content = await _generate_bailian_speech(resolved, text, payload.voice)
    elif platform == "seedance":
        content = await _generate_openai_compatible_speech(resolved, text, payload.voice)
    elif platform == "minimax":
        content = await _generate_minimax_speech(resolved, text, payload.voice)
    else:
        _fail(f"供应商 {resolved.provider.name} 暂不支持语音生成协议", 400)
    _, media_url = storage.save_bytes(project.id, "generated/audio", content, "mp3")
    timeline_id = _add_to_timeline(db, project, user, "voice", media_url,
                                   int(float(shot.duration_sec or 5) * 1000), text, shot.id)
    cost_hint = gateway._cost_hint(resolved.provider, "tts", db, resolved.model_name)
    gateway.record_usage(
        db, resolved.provider, "tts", resolved.model_name, project_id=project.id,
        user_id=user.id,
        estimated_cost=gateway.money(len(text) / 1000 * float(cost_hint.get("per_1k_chars", 0))),
    )
    return {"media_url": media_url, "model": resolved.model_name, "timeline_id": timeline_id}
