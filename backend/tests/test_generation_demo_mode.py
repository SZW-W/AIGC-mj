"""本地免费演示模式必须绕过所有外部图像模型调用。"""
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.services import generation_service


class LocalDemoGenerationTests(unittest.TestCase):
    def test_local_demo_saves_placeholder_without_calling_provider(self):
        project = SimpleNamespace(id=2)
        db = SimpleNamespace(get=lambda _model, _episode_id: SimpleNamespace(episode_no=1))
        shot = SimpleNamespace(
            episode_id=4, shot_no=1, prompt="剑冢石门开启", action="古剑震鸣", dialogue="谁在唤我？"
        )
        job = SimpleNamespace(params={"demo_mode": "local"}, logs=[])
        resolved = SimpleNamespace(api_key="must-not-be-used")
        placeholder = b"local-demo-png"

        with (
            patch.object(generation_service, "_placeholder_image", return_value=placeholder) as render,
            patch.object(generation_service.storage, "save_bytes", return_value=(None, "/files/demo.png")) as save,
            patch.object(generation_service.gateway, "generate_image") as generate,
        ):
            result = asyncio.run(generation_service._generate_media(db, project, shot, job, resolved))

        self.assertEqual(result, ("/files/demo.png", False))
        render.assert_called_once_with(project, shot, "剑冢石门开启", 1)
        save.assert_called_once_with(2, "generation", placeholder, "png")
        generate.assert_not_called()
        self.assertTrue(any("跳过所有外部图像模型调用" in entry["message"] for entry in job.logs))

    def test_real_model_failure_does_not_return_a_successful_placeholder(self):
        project = SimpleNamespace(id=2)
        db = SimpleNamespace(get=lambda _model, _episode_id: SimpleNamespace(episode_no=1))
        shot = SimpleNamespace(episode_id=4, shot_no=1, prompt="剑冢入口", action="古剑震鸣")
        job = SimpleNamespace(params={}, logs=[])
        resolved = SimpleNamespace(
            api_key="configured",
            provider=SimpleNamespace(capabilities=["image"]),
        )

        with (
            patch.object(generation_service.gateway, "generate_image", side_effect=RuntimeError("429")),
            patch.object(generation_service, "_placeholder_image") as render,
            patch.object(generation_service.storage, "save_bytes") as save,
        ):
            with self.assertRaisesRegex(RuntimeError, "不能将占位图当作生成结果"):
                asyncio.run(generation_service._generate_media(db, project, shot, job, resolved))

        render.assert_not_called()
        save.assert_not_called()
        self.assertTrue(any("任务不会降级为占位图" in entry["message"] for entry in job.logs))


if __name__ == "__main__":
    unittest.main()
