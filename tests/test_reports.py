"""What the reports say about the gates: the context files they read, the paths they refuse to
probe, and the order of refusals when a script and a machine are both wrong."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import support
from podcaster import engines, exits, render
from test_render_gates import FIXTURE, NO_SPINE, RenderCase

STATION = "The Harrow Ridge station logged 12 storms in 1974.\n"
HISTORY = "The Ardmoor dam was finished in 1932.\n"

SCRIPT = """---
date: 2026-01-01
episode: A
mode: {mode}
sources: {source}
{context}---
# spine: what did the Harrow Ridge gauge record?
[S1] Harrow Ridge logged 12 storms that year, and the station kept every one of them on paper.
[S2] And the Ardmoor dam, finished in 1932, is why the valley floods the way it does now.
"""


class ShowCase(unittest.TestCase):
    """A fresh show from the packaged template with a source and a context file in `in/`."""

    @classmethod
    def setUpClass(cls):
        cls._show = support.show_at()
        cls.scripts = cls._show.__enter__()
        cls.addClassCleanup(cls._show.__exit__, None, None, None)
        cls.root = cls.scripts.parent
        cls.station = (cls.root / "in" / "station.md").resolve()
        cls.history = (cls.root / "in" / "history.md").resolve()
        cls.station.write_text(STATION, encoding="utf-8")
        cls.history.write_text(HISTORY, encoding="utf-8")
        cls.scripts.mkdir(parents=True, exist_ok=True)

    @classmethod
    def script(cls, name, mode="digest", context=None):
        path = cls.scripts / f"2026-01-01-{name}.md"
        line = "" if context is None else f"context: {context}\n"
        path.write_text(SCRIPT.format(mode=mode, source=cls.station, context=line), encoding="utf-8")
        return path

    @classmethod
    def check(cls, script, *extra):
        return support.run_main(render.check_main, ["--script", str(script), "--show", str(cls.root), *extra])


class ContextInTheReports(ShowCase):
    def test_check_json_names_the_sources_and_the_context_it_read(self):
        _, out, err = self.check(self.script("ctx", context=self.history), "--json")
        result = json.loads(out)
        self.assertEqual(result["sources"], [str(self.station)], err)
        self.assertEqual(result["context"], [str(self.history)])

    def test_check_json_context_is_empty_when_the_script_names_none(self):
        _, out, _ = self.check(self.script("none"), "--json")
        self.assertEqual(json.loads(out)["context"], [])


class ConfinedExistenceCheck(ShowCase):
    """A mode that skips grounding says the same thing about an outside path whether or not it exists."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._outside = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._outside.cleanup)
        outside = Path(cls._outside.name).resolve()
        cls.real = outside / "real.md"
        cls.real.write_text("present\n", encoding="utf-8")
        cls.gone = outside / "gone.md"
        cls.inside_gone = (cls.root / "in" / "gone.md").resolve()

    def stderr_for(self, context, mode="briefing"):
        _, _, err = self.check(self.script(f"probe-{mode}", mode=mode, context=context))
        return err

    def test_an_outside_path_is_named_as_outside_whether_or_not_it_exists(self):
        for path in (self.real, self.gone):
            err = self.stderr_for(path)
            self.assertIn(f"sources: {path} is outside the show and home; not opened or checked (mode briefing)", err)
            self.assertNotIn(f"{path} not found", err)

    def test_a_missing_path_inside_the_show_is_still_reported_missing(self):
        self.assertIn(f"sources: {self.inside_gone} not found (not needed for mode briefing)", self.stderr_for(self.inside_gone))

    def test_a_grounded_mode_refuses_an_outside_path_as_before(self):
        self.assertIn(f"grounding gate: mode digest will not open {self.gone}", self.stderr_for(self.gone, mode="digest"))


class ContextInTheRenderLog(RenderCase):
    def test_the_log_carries_the_context_beside_the_sources(self):
        source = support.SOURCE.resolve()
        script = self._script(
            "ctx.md", SCRIPT.format(mode="briefing", source=source, context=f"context: {source.parent / 'gone.md'}\n")
        )
        # The script is short and off-band; the gates are not what this test measures.
        self._run(script, extra=["--allow-rubric-fail", "--allow-structure-fail"])
        log = self._log()
        self.assertEqual(log["context"], [str(source.parent / "gone.md")])

    def test_the_log_context_is_empty_without_a_context_line(self):
        self._run(FIXTURE)
        self.assertEqual(self._log()["context"], [])


class RefusalOrder(RenderCase):
    """On a machine too small for the engine, the script's gate failures are reported first."""

    def render_on_a_small_mac(self, script):
        refusal = engines.EngineUnavailable("kokoro needs a machine with more memory than this one has")
        err = io.StringIO()
        with (
            mock.patch.object(engines, "load", side_effect=refusal) as load,
            mock.patch.object(render, "slop_gate", return_value=(True, "skipped")),
            contextlib.redirect_stderr(err),
        ):
            code = render.main(["--script", str(script), "--engine", self.ENGINE, "--out", str(self.out)])
        return code, err.getvalue(), load

    def test_a_script_failing_a_gate_reports_the_gate_and_loads_no_engine(self):
        code, err, load = self.render_on_a_small_mac(self._script("no-spine.md", NO_SPINE))
        self.assertEqual(code, exits.RUBRIC, err)
        self.assertIn("rubric gate failed", err)
        self.assertNotIn("engine unavailable", err)
        load.assert_not_called()

    def test_a_clean_script_still_exits_13_naming_the_engine(self):
        code, err, load = self.render_on_a_small_mac(FIXTURE)
        self.assertEqual(code, exits.ENGINE_UNAVAILABLE, err)
        self.assertIn("engine unavailable: kokoro needs a machine", err)
        load.assert_called_once_with("kokoro")


if __name__ == "__main__":
    unittest.main()
