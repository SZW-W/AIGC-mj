import unittest

from app.services.asset_service import default_prompt, style_for_asset
from app.services.script_service import build_messages


class ProjectStyleProfileTests(unittest.TestCase):
    def test_script_prompt_includes_global_and_category_visual_styles(self):
        messages = build_messages("a young sword cultivator", "", {
            "style": "东方奇幻",
            "style_profile": {
                "style": "东方奇幻",
                "character_style": "国风半写实人物",
                "costume_style": "明制汉服",
                "negative_prompt": "现代服饰、文字水印",
            },
        })
        prompt = messages[1]["content"]
        self.assertIn("整体视觉风格：东方奇幻", prompt)
        self.assertIn("人物造型风格：国风半写实人物", prompt)
        self.assertIn("服装风格：明制汉服", prompt)
        self.assertIn("避免：现代服饰、文字水印", prompt)

    def test_asset_prompts_use_the_matching_style_or_fall_back_to_global(self):
        profile = {"style": "统一国风", "character_style": "水墨人物", "costume_style": "宋制衣冠"}
        self.assertEqual(style_for_asset(profile, "character"), "水墨人物")
        self.assertIn("水墨人物", default_prompt("character", "沈青禾", profile))
        self.assertIn("宋制衣冠", default_prompt("costume", "青衫", profile))
        self.assertIn("统一国风", default_prompt("scene", "竹林", profile))


if __name__ == "__main__":
    unittest.main()
