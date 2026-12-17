import unittest

from pydantic import ValidationError

from app.routers.export import Mp4In


class Mp4OptionValidationTests(unittest.TestCase):
    def test_accepts_supported_export_options(self):
        options = Mp4In(
            project_id=2,
            resolution="720p",
            fps=24,
            bitrate_kbps=4000,
            write_ai_mark=True,
            hide_ai_mark=True,
        )
        self.assertEqual(options.fps, 24)
        self.assertEqual(options.bitrate_kbps, 4000)

    def test_rejects_unsupported_fps_bitrate_and_resolution(self):
        for values in (
            {"fps": 29},
            {"bitrate_kbps": 3000},
            {"resolution": "4k"},
            {"write_ai_mark": False, "hide_ai_mark": True},
        ):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                Mp4In(project_id=2, **values)


if __name__ == "__main__":
    unittest.main()
