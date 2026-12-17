"""Failures a caller handles differently get their own exit codes: an mp3 encode that failed
after the wav rendered, and a model writer that failed."""

import contextlib
import io
import subprocess
import unittest
from unittest import mock

import support  # noqa: F401  (points the run at a temporary show)
from podcaster import engines, exits, render
from test_render_gates import FIXTURE, RenderCase, WritingEngine


class Mp3Failure(RenderCase):
    """ffmpeg fails after every turn has rendered and the wav is stitched."""

    def setUp(self):
        super().setUp()
        failure = subprocess.CalledProcessError(1, ["ffmpeg"], stderr=b"Invalid data found")
        err = io.StringIO()
        with (
            mock.patch.object(render, "free_memory_bytes", return_value=512 * render.GIB),
            mock.patch.object(engines, "load", return_value=WritingEngine()),
            mock.patch.object(render, "slop_gate", return_value=(True, "skipped")),
            mock.patch.object(render, "to_mp3", side_effect=failure),
            mock.patch.object(render, "FIRST_RENDER_DIR", self.markers),
            contextlib.redirect_stderr(err),
        ):
            self.code = render.main(["--script", str(FIXTURE), "--engine", self.ENGINE, "--out", str(self.out)])
        self.err = err.getvalue()

    def test_it_exits_with_its_own_code_naming_the_kept_wav(self):
        self.assertEqual(self.code, exits.MP3_FAILED, self.err)
        wav = sorted(self.out.glob("*.wav"))
        self.assertEqual(len(wav), 1, self.err)
        self.assertIn(f"mp3 failed: ffmpeg exited 1; the wav is kept at {wav[0]}", self.err)

    def test_the_log_is_written_with_the_wav_as_the_deliverable(self):
        log = self._log()
        self.assertIsNone(log["mp3"])
        self.assertTrue(log["wav"].endswith(".wav"))

    def test_the_code_is_in_the_render_and_run_tables(self):
        for command in ("render", "run"):
            self.assertIn(exits.MP3_FAILED, exits.BY_COMMAND[command])


if __name__ == "__main__":
    unittest.main()
