"""Failures a caller handles differently get their own exit codes: an mp3 encode that failed
after the wav rendered, and a model writer that failed."""

import contextlib
import io
import subprocess
import unittest
from unittest import mock

import support
from podcaster import engines, exits, pipeline, render, writers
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
            mock.patch.object(render, "normalize_loudness", return_value=None),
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


class FakeWriter:
    """Stands in for a loaded model writer: it raises, or returns the text it was given."""

    def __init__(self, result):
        self.result = result

    def write(self, *args, **kwargs):
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class WriterFailure(unittest.TestCase):
    """`podgen write` with a model writer that cannot write, against a fresh show."""

    def write(self, writer, load=None):
        with support.show_at() as scripts:
            source = scripts.parent / "in" / "notes.md"
            source.write_text("The Harrow Ridge station logged 12 storms in 1974.\n", encoding="utf-8")
            if load:
                patch = mock.patch.object(writers, "load", side_effect=load)
            elif writer:
                patch = mock.patch.object(writers, "load", return_value=writer)
            else:
                patch = contextlib.nullcontext()  # the real manual writer
            argv = ["--source", str(source), "--date", "2026-01-01", "--episode", "A", "--show", str(scripts.parent)]
            with patch:
                return support.run_main(
                    lambda a: pipeline.main(a, prog="podgen write"), argv + (["--writer", "mlx_lm"] if writer or load else [])
                )

    def test_the_manual_writer_with_no_script_still_exits_5(self):
        code, _, err = self.write(None)
        self.assertEqual(code, exits.SCRIPT_MISSING, err)
        self.assertIn("no script yet", err)

    def test_a_writer_that_cannot_load_exits_with_its_own_code(self):
        code, _, err = self.write(None, load=writers.WriterUnavailable("mlx_lm needs a 24GB Mac"))
        self.assertEqual(code, exits.WRITER_FAILED, err)
        self.assertIn("writer unavailable: mlx_lm needs a 24GB Mac", err)

    def test_a_writer_that_raises_exits_with_its_own_code(self):
        code, _, err = self.write(FakeWriter(writers.WriterUnavailable("the model stopped mid-turn")))
        self.assertEqual(code, exits.WRITER_FAILED, err)
        self.assertIn("the model stopped mid-turn", err)

    def test_a_writer_whose_script_does_not_parse_exits_with_its_own_code(self):
        code, _, err = self.write(FakeWriter("this is not a script\n"))
        self.assertEqual(code, exits.WRITER_FAILED, err)
        self.assertIn("the mlx_lm writer produced a script that does not parse", err)

    def test_the_code_is_in_the_write_and_run_tables(self):
        for command in ("write", "run"):
            self.assertIn(exits.WRITER_FAILED, exits.BY_COMMAND[command])


if __name__ == "__main__":
    unittest.main()
