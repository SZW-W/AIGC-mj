import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from fastapi import HTTPException

from app.routers import media_generation


class FakeResponse:
    status_code = 200
    content = b"audio-bytes"
    text = ""

    def __init__(self, payload=None):
        self.payload = payload or {}

    def json(self):
        return self.payload


class FakeClient:
    instances = []

    def __init__(self, **_kwargs):
        self.posts = []
        FakeClient.instances.append(self)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    async def post(self, url, **kwargs):
        self.posts.append((url, kwargs))
        return FakeResponse({"base_resp": {"status_code": 0}, "data": {"audio": "6869"}})

    async def get(self, _url, **_kwargs):
        return FakeResponse()


class MediaGenerationTests(unittest.TestCase):
    def test_video_request_accepts_optional_duration_with_bounds(self):
        minimum = media_generation.MediaRequest(project_id=1, shot_id=2, duration_sec=1)
        self.assertEqual(minimum.duration_sec, 1)
        request = media_generation.MediaRequest(project_id=1, shot_id=2, duration_sec=8)
        self.assertEqual(request.duration_sec, 8)
        with self.assertRaises(Exception):
            media_generation.MediaRequest(project_id=1, shot_id=2, duration_sec=16)

    def test_unsupported_video_provider_returns_actionable_client_error(self):
        resolved = SimpleNamespace(provider=SimpleNamespace(platform="custom", name="Custom API"))
        with self.assertRaises(HTTPException) as caught:
            media_generation._validate_video_provider(resolved)
        self.assertEqual(caught.exception.status_code, 400)
        self.assertIn("视频生成协议", caught.exception.detail["message"])

    def test_agnes_video_uses_videos_api_and_polls_video_id(self):
        provider = SimpleNamespace(
            base_url="https://apihub.agnes-ai.com/v1", headers={}, timeout_sec=30, platform="agnes"
        )
        resolved = SimpleNamespace(provider=provider, api_key="secret", model_name="agnes-video-2.5-flash")

        class AgnesClient(FakeClient):
            async def post(self, url, **kwargs):
                self.posts.append((url, kwargs))
                return FakeResponse({"video_id": "vid-123", "status": "queued"})

            async def get(self, url, **kwargs):
                self.posts.append((url, kwargs))
                if url.endswith("/agnesapi"):
                    return FakeResponse({"status": "completed", "url": "https://media.invalid/video.mp4"})
                response = FakeResponse()
                response.content = b"video-bytes"
                return response

        AgnesClient.instances.clear()
        async def no_sleep(*_args):
            return None

        with patch.object(media_generation.httpx, "AsyncClient", AgnesClient), patch.object(
            media_generation.asyncio, "sleep", new=no_sleep
        ):
            video = asyncio.run(media_generation._generate_agnes_video(resolved, "镜头动作描述", 8, "9:16"))

        self.assertEqual(video, b"video-bytes")
        requests = AgnesClient.instances[-1].posts
        self.assertEqual(requests[0][0], "https://apihub.agnes-ai.com/v1/videos")
        self.assertEqual(requests[0][1]["json"]["seconds"], "8")
        self.assertEqual(requests[0][1]["json"]["model"], "agnes-video-2.5-flash")
        self.assertEqual(requests[1][0], "https://apihub.agnes-ai.com/agnesapi")
        self.assertEqual(requests[1][1]["params"]["video_id"], "vid-123")

    def test_agnes_one_second_request_uses_minimum_provider_duration_then_trims(self):
        provider = SimpleNamespace(
            base_url="https://apihub.agnes-ai.com/v1", headers={}, timeout_sec=30, platform="agnes"
        )
        resolved = SimpleNamespace(provider=provider, api_key="secret", model_name="agnes-video-2.5-flash")

        class AgnesClient(FakeClient):
            async def post(self, url, **kwargs):
                self.posts.append((url, kwargs))
                return FakeResponse({"video_id": "vid-short", "status": "queued"})

            async def get(self, url, **kwargs):
                self.posts.append((url, kwargs))
                if url.endswith("/agnesapi"):
                    return FakeResponse({"status": "completed", "url": "https://media.invalid/video.mp4"})
                response = FakeResponse()
                response.content = b"provider-four-second-video"
                return response

        async def no_sleep(*_args):
            return None

        async def fake_trim(content, duration):
            self.assertEqual(content, b"provider-four-second-video")
            self.assertEqual(duration, 1)
            return b"trimmed-one-second-video"

        AgnesClient.instances.clear()
        with patch.object(media_generation.httpx, "AsyncClient", AgnesClient), \
             patch.object(media_generation.asyncio, "sleep", new=no_sleep), \
             patch.object(media_generation, "_trim_video", new=fake_trim):
            video = asyncio.run(media_generation._generate_agnes_video(resolved, "动作", 1, "9:16"))

        self.assertEqual(video, b"trimmed-one-second-video")
        request = AgnesClient.instances[-1].posts[0][1]
        self.assertEqual(request["json"]["seconds"], "4")

    def test_seedance_uses_async_video_api_and_downloads_content(self):
        provider = SimpleNamespace(
            base_url="https://api.seedance.nz/v1", headers={}, timeout_sec=30, platform="seedance"
        )
        resolved = SimpleNamespace(provider=provider, api_key="secret", model_name="seedance-video-model")

        class SeedanceClient(FakeClient):
            async def post(self, url, **kwargs):
                self.posts.append((url, kwargs))
                return FakeResponse({"id": "video-task", "status": "queued"})

            async def get(self, url, **kwargs):
                self.posts.append((url, kwargs))
                if url.endswith("/videos/video-task"):
                    return FakeResponse({"id": "video-task", "status": "completed"})
                response = FakeResponse()
                response.content = b"seedance-mp4"
                return response

        async def no_sleep(*_args):
            return None

        SeedanceClient.instances.clear()
        with patch.object(media_generation.httpx, "AsyncClient", SeedanceClient), patch.object(
            media_generation.asyncio, "sleep", new=no_sleep
        ):
            video = asyncio.run(media_generation._generate_seedance_video(resolved, "角色拔剑", 8, "9:16"))

        self.assertEqual(video, b"seedance-mp4")
        requests = SeedanceClient.instances[-1].posts
        self.assertEqual(requests[0][0], "https://api.seedance.nz/v1/videos")
        self.assertEqual(requests[0][1]["json"]["seconds"], "8")
        self.assertEqual(requests[1][0], "https://api.seedance.nz/v1/videos/video-task")
        self.assertEqual(requests[2][0], "https://api.seedance.nz/v1/videos/video-task/content")

    def test_bailian_video_keeps_dashscope_async_protocol(self):
        provider = SimpleNamespace(
            base_url="https://dashscope.aliyuncs.com/compatible-mode/v1", headers={}, timeout_sec=30,
            platform="bailian",
        )
        resolved = SimpleNamespace(provider=provider, api_key="secret", model_name="wan2.6-t2v")

        class BailianClient(FakeClient):
            async def post(self, url, **kwargs):
                self.posts.append((url, kwargs))
                return FakeResponse({"output": {"task_id": "task-456"}})

            async def get(self, url, **kwargs):
                self.posts.append((url, kwargs))
                if url.endswith("/api/v1/tasks/task-456"):
                    return FakeResponse({"output": {"task_status": "SUCCEEDED", "video_url": "https://media.invalid/video.mp4"}})
                response = FakeResponse()
                response.content = b"bailian-video"
                return response

        async def no_sleep(*_args):
            return None

        BailianClient.instances.clear()
        with patch.object(media_generation.httpx, "AsyncClient", BailianClient), patch.object(
            media_generation.asyncio, "sleep", new=no_sleep
        ):
            video = asyncio.run(media_generation._generate_bailian_video(resolved, "镜头动作描述", 8))

        self.assertEqual(video, b"bailian-video")
        requests = BailianClient.instances[-1].posts
        self.assertEqual(requests[0][0], "https://dashscope.aliyuncs.com/api/v1/services/aigc/video-generation/video-synthesis")
        self.assertEqual(requests[0][1]["json"]["model"], "wan2.6-t2v")
        self.assertEqual(requests[0][1]["json"]["parameters"]["duration"], 8)
        self.assertTrue(requests[0][1]["headers"]["X-DashScope-Async"] == "enable")

    def test_minimax_speech_uses_selected_model_and_decodes_audio(self):
        provider = SimpleNamespace(base_url="https://api.minimax.cn/v1", headers={}, timeout_sec=30)
        resolved = SimpleNamespace(provider=provider, api_key="secret", model_name="speech-2.8-hd")
        FakeClient.instances.clear()

        with patch.object(media_generation.httpx, "AsyncClient", FakeClient):
            audio = asyncio.run(media_generation._generate_minimax_speech(resolved, "你好", None))

        self.assertEqual(audio, b"hi")
        url, request = FakeClient.instances[0].posts[0]
        self.assertEqual(url, "https://api.minimax.cn/v1/t2a_v2")
        self.assertEqual(request["json"]["model"], "speech-2.8-hd")
        self.assertEqual(request["json"]["text"], "你好")

    def test_bailian_speech_downloads_generated_audio_url(self):
        provider = SimpleNamespace(base_url="https://dashscope.aliyuncs.com/compatible-mode/v1", headers={}, timeout_sec=30)
        resolved = SimpleNamespace(provider=provider, api_key="secret", model_name="cosyvoice-v2")

        class UrlClient(FakeClient):
            async def post(self, url, **kwargs):
                self.posts.append((url, kwargs))
                return FakeResponse({"output": {"audio_url": "https://media.invalid/audio.mp3"}})

        with patch.object(media_generation.httpx, "AsyncClient", UrlClient):
            audio = asyncio.run(media_generation._generate_bailian_speech(resolved, "台词", None))

        self.assertEqual(audio, b"audio-bytes")
        self.assertEqual(UrlClient.instances[-1].posts[0][1]["json"]["model"], "cosyvoice-v2")

    def test_bailian_marketplace_minimax_model_uses_compatible_speech_endpoint(self):
        provider = SimpleNamespace(base_url="https://dashscope.aliyuncs.com/compatible-mode/v1", headers={}, timeout_sec=30)
        resolved = SimpleNamespace(provider=provider, api_key="secret", model_name="MiniMax/speech-2.8-hd")
        FakeClient.instances.clear()

        with patch.object(media_generation.httpx, "AsyncClient", FakeClient):
            audio = asyncio.run(media_generation._generate_openai_compatible_speech(resolved, "你好", None))

        self.assertEqual(audio, b"audio-bytes")
        url, request = FakeClient.instances[0].posts[0]
        self.assertEqual(url, "https://dashscope.aliyuncs.com/compatible-mode/v1/audio/speech")
        self.assertEqual(request["json"]["model"], "MiniMax/speech-2.8-hd")


if __name__ == "__main__":
    unittest.main()
