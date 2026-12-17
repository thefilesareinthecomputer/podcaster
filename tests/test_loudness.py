"""The stitched episode is loudness-normalized before the mp3 step. ffmpeg is never run here:
its call is checked, and its output is stood in for by a copy."""

import io
import contextlib
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

import support
from podcaster import exits, paths, render
from test_render_gates import FIXTURE, RenderCase


def silent_wav(path: Path, rate: int = 24000) -> Path:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"\x00\x00" * 100)
    return path


class Normalize(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.wav = silent_wav(Path(tmp.name) / "episode.wav")
        self.before = self.wav.read_bytes()

    def test_with_ffmpeg_the_wav_is_normalized_in_place_at_its_own_rate(self):
        calls = []

        def ffmpeg(args, **kwargs):
            calls.append(args)
            Path(args[-1]).write_bytes(b"normalized")

        with mock.patch.object(render.shutil, "which", return_value="/opt/ffmpeg"), mock.patch.object(
            render.subprocess, "run", side_effect=ffmpeg
        ):
            self.assertIsNone(render.normalize_loudness(self.wav, -16.0))
        self.assertEqual(self.wav.read_bytes(), b"normalized")
        args = calls[0]
        self.assertEqual(args[args.index("-af") + 1], "loudnorm=I=-16:TP=-1.5:LRA=11")
        self.assertEqual(args[args.index("-ar") + 1], "24000")
        self.assertEqual(list(self.wav.parent.iterdir()), [self.wav])

    def test_without_ffmpeg_it_says_why_and_leaves_the_wav(self):
        with mock.patch.object(render.shutil, "which", return_value=None):
            note = render.normalize_loudness(self.wav, -16.0)
        self.assertEqual(note, "skipped: ffmpeg is not on PATH; brew install ffmpeg")
        self.assertEqual(self.wav.read_bytes(), self.before)

    def test_a_failing_ffmpeg_leaves_the_wav_at_its_rendered_level_and_no_temp_file(self):
        def ffmpeg(args, **kwargs):
            Path(args[-1]).write_bytes(b"partial")
            raise subprocess.CalledProcessError(1, args)

        with mock.patch.object(render.shutil, "which", return_value="/opt/ffmpeg"), mock.patch.object(
            render.subprocess, "run", side_effect=ffmpeg
        ):
            note = render.normalize_loudness(self.wav, -16.0)
        self.assertEqual(note, "skipped: ffmpeg loudnorm exited 1; the wav is left at its rendered level")
        self.assertEqual(self.wav.read_bytes(), self.before)
        self.assertEqual(list(self.wav.parent.iterdir()), [self.wav])


class RenderLog(RenderCase):
    def test_the_log_records_the_target_it_normalized_to(self):
        self._run(FIXTURE)
        self.normalized.assert_called_once()
        self.assertEqual(self.normalized.call_args.args[1], -16.0)
        self.assertEqual(self._log()["loudness"], {"target_lufs": -16.0, "result": "normalized"})

    def test_the_log_and_stderr_say_why_it_was_skipped(self):
        self.NORMALIZE_RESULT = "skipped: ffmpeg is not on PATH; brew install ffmpeg"
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self._run(FIXTURE)
        self.assertEqual(self._log()["loudness"]["result"], self.NORMALIZE_RESULT)
        self.assertIn(f"loudness: {self.NORMALIZE_RESULT}", err.getvalue())


class Config(unittest.TestCase):
    def test_the_packaged_config_states_the_target(self):
        import tomllib

        cfg = tomllib.loads((paths.TEMPLATE / "config.toml").read_text(encoding="utf-8"))
        self.assertEqual(cfg["render"]["loudness_lufs"], -16)

    def test_a_target_that_is_not_a_plausible_loudness_is_a_config_error(self):
        for bad in ('"loud"', "0", "-80", "true"):
            with self.subTest(bad=bad), support.show_at() as scripts:
                cfg = scripts.parent / "config.toml"
                text = cfg.read_text(encoding="utf-8")
                self.assertIn("loudness_lufs = -16", text)
                cfg.write_text(text.replace("loudness_lufs = -16", f"loudness_lufs = {bad}"), encoding="utf-8")
                code, _, err = support.run_main(render.check_main, ["--fixture", "--show", str(scripts.parent)])
                self.assertEqual(code, exits.BAD_INPUT, err)
                self.assertIn("[render] loudness_lufs", err)


    def test_an_mp3_bitrate_that_is_not_a_rate_like_96k_is_a_config_error(self):
        for bad in ("96", '"fast"', '"96k; rm -rf x"', '"96K"'):
            with self.subTest(bad=bad), support.show_at() as scripts:
                cfg = scripts.parent / "config.toml"
                text = cfg.read_text(encoding="utf-8")
                self.assertIn('mp3_bitrate = "96k"', text)
                cfg.write_text(text.replace('mp3_bitrate = "96k"', f"mp3_bitrate = {bad}"), encoding="utf-8")
                code, _, err = support.run_main(render.check_main, ["--fixture", "--show", str(scripts.parent)])
                self.assertEqual(code, exits.BAD_INPUT, err)
                self.assertIn("[render] mp3_bitrate", err)


if __name__ == "__main__":
    unittest.main()
