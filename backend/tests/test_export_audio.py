"""End-to-end smoke test for timeline audio muxing through the bundled FFmpeg."""
import subprocess
import tempfile
import unittest
import wave
import zipfile
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from app.services import export_service, gateway


class Mp4AudioExportTests(unittest.TestCase):
    def test_bailian_video_default_uses_verified_model(self):
        self.assertEqual(gateway.DEFAULT_MODELS["bailian"]["video"], "wan2.6-t2v")

    def test_video_timeline_asset_keeps_motion_in_mp4_export(self):
        try:
            ffmpeg = export_service._ffmpeg_exe()
            subprocess.run([ffmpeg, "-version"], check=True, capture_output=True)
        except Exception as exc:  # noqa: BLE001
            self.skipTest(f"FFmpeg unavailable: {exc}")

        with tempfile.TemporaryDirectory(prefix="test_mp4_motion_") as folder:
            root = Path(folder)
            source = root / "motion.mp4"
            result_path = root / "result.mp4"
            subprocess.run(
                [ffmpeg, "-y", "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=12",
                 "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=1.25",
                 "-t", "1.25", "-shortest", "-pix_fmt", "yuv420p", "-c:v", "libx264",
                 "-c:a", "aac", str(source)],
                check=True, capture_output=True,
            )

            def fake_save_bytes(_project_id, _module, content, _ext):
                result_path.write_bytes(content)
                return result_path, "/files/test/result.mp4"

            with (
                patch.object(export_service, "_collect_segments", return_value=[
                    {"media_url": "motion", "duration_ms": 1250, "text": ""}
                ]),
                patch.object(export_service, "_collect_audio_segments", return_value=[]),
                patch.object(export_service, "_collect_subtitle_segments", return_value=[]),
                patch.object(export_service, "_download", return_value=source),
                patch.object(export_service.storage, "save_bytes", side_effect=fake_save_bytes),
            ):
                package = SimpleNamespace(status="QUEUED", file_url=None, file_size=0, message="")
                export_service.build_mp4(
                    db=SimpleNamespace(commit=lambda: None),
                    project=SimpleNamespace(id=1, aspect_ratio="16:9"),
                    timeline=SimpleNamespace(id=1, fps=12),
                    package=package,
                    resolution="720p",
                    options={"fps": 12, "bitrate_kbps": 2000, "write_ai_mark": False},
                )

            self.assertEqual(package.status, "SUCCEEDED")
            info = subprocess.run([ffmpeg, "-i", str(result_path)], capture_output=True, text=True).stderr
            self.assertIn("Video: h264", info)
            self.assertIn("Audio: aac", info)
            volume = subprocess.run(
                [ffmpeg, "-i", str(result_path), "-af", "volumedetect", "-vn", "-f", "null", "-"],
                capture_output=True, text=True,
            ).stderr
            self.assertRegex(volume, r"mean_volume: -([0-3]?\d(?:\.\d+)?) dB")
            frames = []
            for index, second in enumerate((0.1, 1.0)):
                frame = root / f"frame_{index}.png"
                subprocess.run(
                    [ffmpeg, "-y", "-ss", str(second), "-i", str(result_path), "-frames:v", "1", str(frame)],
                    check=True, capture_output=True,
                )
                frames.append(Image.open(frame).convert("RGB"))
            self.assertNotEqual(list(frames[0].getdata()), list(frames[1].getdata()))

    def test_multiple_motion_clips_use_frame_interpolation_and_soft_transitions(self):
        try:
            ffmpeg = export_service._ffmpeg_exe()
            subprocess.run([ffmpeg, "-version"], check=True, capture_output=True)
        except Exception as exc:  # noqa: BLE001
            self.skipTest(f"FFmpeg unavailable: {exc}")

        with tempfile.TemporaryDirectory(prefix="test_mp4_xfade_") as folder:
            root = Path(folder)
            sources = []
            for index, color in enumerate(("red", "blue")):
                source = root / f"motion_{index}.mp4"
                subprocess.run(
                    [ffmpeg, "-y", "-f", "lavfi", "-i", f"color=c={color}:s=160x90:r=12:d=1.25",
                     "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source)],
                    check=True, capture_output=True,
                )
                sources.append(source)
            result_path = root / "result.mp4"

            def fake_save_bytes(_project_id, _module, content, _ext):
                result_path.write_bytes(content)
                return result_path, "/files/test/result.mp4"

            commands = []
            run_ffmpeg = export_service.subprocess.run

            def capture_ffmpeg(command, **kwargs):
                commands.append(command)
                return run_ffmpeg(command, **kwargs)

            with (
                patch.object(export_service, "_collect_segments", return_value=[
                    {"media_url": "first", "duration_ms": 1250, "text": ""},
                    {"media_url": "second", "duration_ms": 1250, "text": ""},
                ]),
                patch.object(export_service, "_collect_audio_segments", return_value=[]),
                patch.object(export_service, "_collect_subtitle_segments", return_value=[]),
                patch.object(export_service, "_download", side_effect=lambda url, _folder: sources[0 if url == "first" else 1]),
                patch.object(export_service.storage, "save_bytes", side_effect=fake_save_bytes),
                patch.object(export_service.subprocess, "run", side_effect=capture_ffmpeg),
            ):
                package = SimpleNamespace(status="QUEUED", file_url=None, file_size=0, message="")
                export_service.build_mp4(
                    db=SimpleNamespace(commit=lambda: None),
                    project=SimpleNamespace(id=1, aspect_ratio="16:9"),
                    timeline=SimpleNamespace(id=1, fps=24), package=package, resolution="720p",
                    options={"fps": 24, "smooth_transitions": True, "frame_interpolation": True},
                )

            self.assertEqual(package.status, "SUCCEEDED")
            self.assertIn("柔和转场", package.message)
            self.assertIn("运动插帧", package.message)
            self.assertTrue(any("xfade=transition=fade" in " ".join(command) for command in commands))
            self.assertTrue(any("minterpolate=fps=24" in " ".join(command) for command in commands))

    def test_timeline_audio_is_muxed_into_mp4(self):
        try:
            ffmpeg = export_service._ffmpeg_exe()
            subprocess.run([ffmpeg, "-version"], check=True, capture_output=True)
        except Exception as exc:  # noqa: BLE001
            self.skipTest(f"FFmpeg unavailable: {exc}")

        with tempfile.TemporaryDirectory(prefix="test_mp4_audio_") as folder:
            root = Path(folder)
            image_path = root / "frame.png"
            Image.new("RGB", (64, 64), (40, 80, 120)).save(image_path)
            audio_path = root / "voice.wav"
            with wave.open(str(audio_path), "wb") as stream:
                stream.setnchannels(1)
                stream.setsampwidth(2)
                stream.setframerate(16000)
                stream.writeframes(b"\x00\x00" * 16000)

            result_path = root / "result.mp4"

            def fake_save_bytes(_project_id, _module, content, _ext):
                result_path.write_bytes(content)
                return result_path, "/files/test/result.mp4"

            encoding_command = []
            run_ffmpeg = export_service.subprocess.run

            def capture_ffmpeg(command, **kwargs):
                encoding_command.extend(command)
                return run_ffmpeg(command, **kwargs)

            with (
                patch.object(export_service, "_collect_segments", return_value=[
                    {"media_url": "frame", "duration_ms": 1000, "text": ""}
                ]),
                patch.object(export_service, "_collect_audio_segments", return_value=[
                    {"asset_url": "voice", "start_ms": 0, "duration_ms": 900, "volume": 1.0, "muted": False}
                ]),
                patch.object(export_service, "_collect_subtitle_segments", return_value=[]),
                patch.object(export_service, "_download", side_effect=lambda url, _folder: image_path if url == "frame" else audio_path),
                patch.object(export_service.storage, "save_bytes", side_effect=fake_save_bytes),
                patch.object(export_service.subprocess, "run", side_effect=capture_ffmpeg),
                patch.object(export_service, "_stamp_ai_mark", wraps=export_service._stamp_ai_mark) as stamp,
            ):
                package = SimpleNamespace(status="QUEUED", file_url=None, file_size=0, message="")
                export_service.build_mp4(
                    db=SimpleNamespace(commit=lambda: None),
                    project=SimpleNamespace(id=1, aspect_ratio="16:9"),
                    timeline=SimpleNamespace(id=1, fps=30),
                    package=package,
                    resolution="720p",
                    options={
                        "fps": 24,
                        "bitrate_kbps": 2000,
                        "write_ai_mark": True,
                        "hide_ai_mark": True,
                    },
                )
            self.assertIn("-r", encoding_command)
            self.assertEqual(encoding_command[encoding_command.index("-r") + 1], "24")
            self.assertEqual(encoding_command[encoding_command.index("-b:v") + 1], "2000k")
            stamp.assert_not_called()

            self.assertEqual(package.status, "SUCCEEDED")
            self.assertGreater(package.file_size, 0)
            output_info = subprocess.run(
                [ffmpeg, "-hide_banner", "-i", str(result_path)], capture_output=True, text=True
            ).stderr
            self.assertIn("24 fps", output_info)
            self.assertIn("comment         : AI-generated content", output_info)
            self.assertIn("2000kbps", package.message)
            decoded_audio = subprocess.run(
                [ffmpeg, "-v", "error", "-i", str(result_path), "-map", "0:a:0", "-f", "null", "-"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(decoded_audio.returncode, 0, decoded_audio.stderr)

    def test_visible_ai_mark_changes_the_rendered_frame(self):
        frame = Image.new("RGB", (640, 360), (30, 40, 50))
        before = frame.copy()
        export_service._stamp_ai_mark(frame)
        self.assertNotEqual(list(frame.getdata()), list(before.getdata()))

    def test_jianying_draft_includes_timeline_audio_track(self):
        with tempfile.TemporaryDirectory(prefix="test_jianying_audio_") as folder:
            root = Path(folder)
            image_path = root / "frame.png"
            Image.new("RGB", (64, 64), (40, 80, 120)).save(image_path)
            audio_path = root / "voice.wav"
            with wave.open(str(audio_path), "wb") as stream:
                stream.setnchannels(1)
                stream.setsampwidth(2)
                stream.setframerate(16000)
                stream.writeframes(b"\x00\x00" * 8000)
            result_path = root / "draft.zip"

            def fake_save_bytes(_project_id, _module, content, _ext):
                result_path.write_bytes(content)
                return result_path, "/files/test/draft.zip"

            with (
                patch.object(export_service, "_collect_segments", return_value=[
                    {"media_url": "frame", "duration_ms": 1000, "text": "对白"}
                ]),
                patch.object(export_service, "_collect_audio_segments", return_value=[
                    {"asset_url": "voice", "start_ms": 100, "duration_ms": 800, "volume": 0.8, "muted": False}
                ]),
                patch.object(export_service, "_download", side_effect=lambda url, _folder: image_path if url == "frame" else audio_path),
                patch.object(export_service.storage, "save_bytes", side_effect=fake_save_bytes),
            ):
                package = SimpleNamespace(status="QUEUED", file_url=None, file_size=0, message="")
                export_service.build_jianying(
                    db=SimpleNamespace(commit=lambda: None),
                    project=SimpleNamespace(id=1, name="测试项目", aspect_ratio="16:9"),
                    timeline=SimpleNamespace(id=1, fps=30),
                    package=package,
                    target_version="5.x",
                )

            self.assertEqual(package.status, "SUCCEEDED")
            with zipfile.ZipFile(result_path) as archive:
                content = json.loads(archive.read("draft_content.json"))
            self.assertEqual(len(content["materials"]["audios"]), 1)
            audio_track = next(track for track in content["tracks"] if track["type"] == "audio")
            self.assertEqual(len(audio_track["segments"]), 1)


if __name__ == "__main__":
    unittest.main()
