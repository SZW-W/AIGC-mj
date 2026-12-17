import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.routers import media_generation, model_providers


class SeedanceModelCatalogTests(unittest.TestCase):
    def test_seedance_model_ids_are_classified_by_generation_type(self):
        cases = {
            "deepseek-v3": ["text"],
            "seedream-4.0": ["image"],
            "minimax-h3-image": ["image"],
            "seedance-1.5-pro": ["video"],
            "cosyvoice-v2": ["tts"],
            "seedance-audio-tts": ["tts"],
            "whisper-large-v3": [],
            "music-gen-v1": [],
        }
        for model_id, expected in cases.items():
            with self.subTest(model_id=model_id):
                self.assertEqual(model_providers._infer_capabilities(model_id), expected)

    def test_model_catalog_metadata_can_identify_modalities(self):
        self.assertEqual(
            model_providers._infer_capabilities(
                "custom-model", {"output_modalities": ["audio"], "task": "speech synthesis"}
            ),
            ["tts"],
        )
        self.assertEqual(
            model_providers._infer_capabilities(
                "custom-model", {"modalities": ["text", "image"], "task": "image generation"}
            ),
            ["image"],
        )

    def test_seedance_speech_uses_compatible_audio_speech_endpoint(self):
        provider = SimpleNamespace(
            platform="seedance", base_url="https://api.seedance.nz/v1", headers={}, timeout_sec=30
        )
        resolved = SimpleNamespace(provider=provider, api_key="test-key", model_name="seedance-audio-tts")

        class SpeechClient:
            request = None

            def __init__(self, **_kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return False

            async def post(self, url, **kwargs):
                SpeechClient.request = (url, kwargs)
                return SimpleNamespace(status_code=200, content=b"mp3-data", text="")

        with patch.object(media_generation.httpx, "AsyncClient", SpeechClient):
            import asyncio
            audio = asyncio.run(media_generation._generate_openai_compatible_speech(resolved, "你好", "voice-1"))

        self.assertEqual(audio, b"mp3-data")
        url, request = SpeechClient.request
        self.assertEqual(url, "https://api.seedance.nz/v1/audio/speech")
        self.assertEqual(request["json"]["model"], "seedance-audio-tts")
        self.assertEqual(request["json"]["voice"], "voice-1")


if __name__ == "__main__":
    unittest.main()
