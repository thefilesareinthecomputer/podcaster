"""Pacing and coverage: `metrics.longest_statement_run` everywhere, and `metrics.coverage` per
source where the mode's grounding gate reads the sources, null with the reason where it does not."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

import support
from podcaster import grounding_check, pipeline, render
from podcaster.script_format import Turn, metrics
from test_render_gates import GROUNDED, RenderCase

SOURCE = str(support.SOURCE.resolve())
# The fixture's turns state 1961, 400, 64, 91, Little Pell and QC; the test source also holds
# 1.3 (the script says "one and three tenths", which the extractor does not read), 1998 and 2009.
FIXTURE_COVERAGE = [{"source": "short-source.md", "facts": 9, "used": 6, "share": 0.667}]


class LongestStatementRun(unittest.TestCase):
    def run_of(self, *texts):
        return metrics([Turn("S1" if i % 2 == 0 else "S2", t) for i, t in enumerate(texts)])["longest_statement_run"]

    def test_the_longest_stretch_of_turns_with_no_question(self):
        self.assertEqual(self.run_of("Why?", "A.", "B.", "C.", "So?", "D."), 3)

    def test_every_turn_a_question_is_a_run_of_nothing(self):
        self.assertEqual(self.run_of("Why?", "How? ", "When?"), 0)

    def test_no_question_at_all_is_the_whole_script(self):
        self.assertEqual(self.run_of("A.", "B.", "C.", "D."), 4)


class Coverage(unittest.TestCase):
    """Two sources behind the writer input's markers, the way the grounding gate sees them."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "station.md").write_text(
            "The Harrow Ridge station opened in 1974. Its NOAA gauge sat 250 feet from the barn.\n", encoding="utf-8"
        )
        (root / "volunteers.md").write_text("Volunteers logged 12 storms. Mara Quill kept the ledger.\n", encoding="utf-8")
        (root / "blank.md").write_text("the gauge was read each morning.\n", encoding="utf-8")
        cls.writer_input = pipeline.build_writer_input([root / "station.md", root / "volunteers.md", root / "blank.md"])

    def test_each_source_counts_its_facts_and_the_ones_the_script_speaks(self):
        script = (
            "# spine: the 12 storms Mara Quill logged\n"
            "[S1] Harrow Ridge opened in nineteen seventy-four.\n"
            "[S2] And the gauge sat two hundred fifty feet out.\n"
        )
        self.assertEqual(
            grounding_check.coverage(script, self.writer_input),
            [
                {"source": "station.md", "facts": 4, "used": 3, "share": 0.75},
                # The spine names 12 and Mara Quill, but a comment is not spoken.
                {"source": "volunteers.md", "facts": 2, "used": 0, "share": 0.0},
                # Nothing checkable in it, so there is no share to give.
                {"source": "blank.md", "facts": 0, "used": 0, "share": None},
            ],
        )


class CheckCommand(unittest.TestCase):
    """`podgen check --json` on a show made from the packaged template, once per script."""

    @classmethod
    def setUpClass(cls):
        cls.out = {}
        with support.show_at() as scripts:
            # A grounded mode opens only sources under the show or under home.
            source = str(Path(shutil.copy(support.SOURCE, scripts.parent / "in" / support.SOURCE.name)).resolve())
            cases = {
                "digest": GROUNDED.format(mode="digest", sources=source),
                "briefing": GROUNDED.format(mode="briefing", sources=source),
                "missing": GROUNDED.format(mode="digest", sources=source + ".gone"),
            }
            scripts.mkdir(parents=True, exist_ok=True)
            for name, text in cases.items():
                script = scripts / f"2026-01-01-{name}.md"
                script.write_text(text, encoding="utf-8")
                code, out, err = support.run_main(
                    render.check_main, ["--script", str(script), "--show", str(scripts.parent), "--json"]
                )
                cls.out[name] = (json.loads(out)["metrics"], err)

    def test_a_digest_script_reports_coverage_of_its_source(self):
        m, err = self.out["digest"]
        self.assertEqual(m["coverage"], FIXTURE_COVERAGE, err)
        self.assertIsNone(m["coverage_reason"])
        self.assertEqual(m["longest_statement_run"], 6)

    def test_a_mode_that_does_not_read_its_sources_reports_null_with_the_reason(self):
        m, _ = self.out["briefing"]
        self.assertIsNone(m["coverage"])
        self.assertEqual(m["coverage_reason"], "mode briefing does not read its sources")

    def test_a_source_the_gate_could_not_read_reports_null_with_the_gates_reason(self):
        m, _ = self.out["missing"]
        self.assertIsNone(m["coverage"])
        self.assertIn("short-source.md.gone is not there", m["coverage_reason"])


class RenderLog(RenderCase):
    def test_the_render_log_carries_coverage_and_the_longest_run(self):
        self._run(self._script("digest.md", GROUNDED.format(mode="digest", sources=SOURCE)))
        m = self._log()["metrics"]
        self.assertEqual((m["coverage"], m["longest_statement_run"]), (FIXTURE_COVERAGE, 6))


if __name__ == "__main__":
    unittest.main()
