import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.services import gateway


class FakeResponse:
    status_code = 200
    text = ""

    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


class FakeClient:
    calls = []

    def __init__(self, **_kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    async def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FakeResponse({"output": {"choices": [{"message": {"content": [
            {"image": "https://dashscope.invalid/generated.png"},
        ]}}]}})


class DashScopeImageRoutingTests(unittest.TestCase):
    def test_qwen_image_uses_multimodal_endpoint_and_selected_model(self):
        provider = SimpleNamespace(platform="bailian", timeout_sec=120)
        resolved = gateway.ResolvedProvider(provider=provider, model_name="qwen-image-3.0", api_key="test-key")
        FakeClient.calls.clear()

        with patch.object(gateway.httpx, "AsyncClient", FakeClient):
            image_url = asyncio.run(gateway.generate_image(resolved, "一名古装剑客", "720x1280"))

        self.assertEqual(image_url, "https://dashscope.invalid/generated.png")
        url, request = FakeClient.calls[0]
        self.assertEqual(url, f"{gateway.DASHSCOPE_BASE}/services/aigc/multimodal-generation/generation")
        self.assertEqual(request["json"]["model"], "qwen-image-3.0")
        self.assertEqual(request["json"]["parameters"]["size"], "720*1280")
        self.assertEqual(request["json"]["input"]["messages"][0]["content"][0]["text"], "一名古装剑客")

    def test_wanx_still_uses_legacy_async_text2image_path(self):
        provider = SimpleNamespace(platform="bailian", timeout_sec=120)
        resolved = gateway.ResolvedProvider(provider=provider, model_name="wanx2.1-t2i-turbo", api_key="test-key")

        with patch.object(gateway, "_generate_image_dashscope", return_value="https://example.invalid/wan.png") as wanx:
            result = asyncio.run(gateway.generate_image(resolved, "场景", "1024x1024"))

        self.assertEqual(result, "https://example.invalid/wan.png")
        wanx.assert_called_once_with(resolved, "场景", "1024x1024")


if __name__ == "__main__":
    unittest.main()
