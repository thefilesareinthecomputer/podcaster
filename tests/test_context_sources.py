"""`--context PATH...` on write and run: background material read and marked like a source, named
as background in the brief, recorded as `context:` in the frontmatter, left out of a scaled
budget, read by the grounding gate, and refused when a path is also a source."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

import support
from podcaster import exits, modes, pipeline, render

# The episode is about the station; the dam history is background. Every fact is invented.
STATION = "The Harrow Ridge station logged 12 storms in 1974. Its NOAA gauge sat 250 feet from the barn.\n"
HISTORY = "The Ardmoor dam was finished in 1932 and raised the valley lake by 40 feet. " * 300 + "\n"
# 4,800 words: counted, it would lift the digest budget (half the source words) well off its
# 600-word floor, so an equal budget with and without it shows the context was left out.

DIGEST = """---
date: 2026-01-01
episode: A
mode: digest
sources: {source}
{context}---
# spine: what did the Harrow Ridge gauge record?
[S1] Harrow Ridge logged 12 storms that year, with the gauge sat 250 feet from the barn.
[S2] And the Ardmoor dam, finished in 1932, is why the valley floods the way it does.
"""


class ContextCase(unittest.TestCase):
    """A fresh show from the packaged template, with the two sources in its `in/` folder."""

    @classmethod
    def setUpClass(cls):
        cls._show = support.show_at()
        cls.scripts = cls._show.__enter__()
        cls.addClassCleanup(cls._show.__exit__, None, None, None)
        cls.root = cls.scripts.parent
        cls.station = cls.root / "in" / "station.md"
        cls.history = cls.root / "in" / "history.md"
        cls.station.write_text(STATION, encoding="utf-8")
        cls.history.write_text(HISTORY, encoding="utf-8")

    @classmethod
    def write(cls, *extra, command="write"):
        prog = f"podgen {command}"
        argv = ["--source", str(cls.station), "--date", "2026-01-01", "--episode", "A", "--mode", "digest", "--json"]
        argv += ["--show", str(cls.root), *extra]
        if command == "run":
            argv.append("--dry-run")
        return support.run_main(lambda a: pipeline.main(a, prog=prog), argv)


class Write(ContextCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.with_context = cls.write("--context", str(cls.history))
        cls.without = cls.write()

    def result(self):
        code, out, err = self.with_context
        self.assertEqual(code, exits.SCRIPT_MISSING, err)
        return json.loads(out)

    def test_the_context_is_read_and_marked_like_a_source(self):
        instruction = self.result()["instruction"]
        self.assertIn("<<< source: history.md >>>", instruction)
        self.assertIn("Ardmoor dam", instruction)

    def test_the_brief_names_the_context_as_background(self):
        self.assertIn(
            "Background only: history.md. The episode is not about it; use it to explain the sources, "
            "and take the spine and every question from the sources.",
            self.result()["instruction"],
        )

    def test_the_frontmatter_records_the_context(self):
        self.assertIn(f"\ncontext: {pipeline.portable_source_path(self.history)}\n", self.result()["frontmatter"])
        self.assertEqual(self.result()["context"], [str(self.history)])

    def test_a_scaled_budget_counts_only_the_sources(self):
        code, out, err = self.without
        self.assertEqual(code, exits.SCRIPT_MISSING, err)
        self.assertEqual(self.result()["budget_words"], json.loads(out)["budget_words"])
        self.assertNotIn("context:", json.loads(out)["frontmatter"])

    def test_run_takes_it_too(self):
        code, out, err = self.write("--context", str(self.history), command="run")
        self.assertEqual(code, exits.SCRIPT_MISSING, err)
        self.assertIn("\ncontext: ", json.loads(out)["frontmatter"])

    def test_a_model_writers_brief_names_it_as_well(self):
        cfg = render.load_config(self.root / "config.toml")
        fmt = pipeline.episode_format(cfg)
        brief = pipeline.build_brief(cfg, modes.load("digest", cfg), fmt, "", 900, [self.history])
        self.assertIn("Background only: history.md.", brief.episode)


class Refusals(ContextCase):
    def test_a_path_given_as_both_is_refused(self):
        code, _, err = self.write("--context", str(self.root / "in"))
        self.assertEqual(code, exits.NO_SOURCE)
        self.assertIn(f"{self.station} is given as both --source and --context", err)

    def test_a_context_path_that_is_not_there_is_refused(self):
        code, _, err = self.write("--context", str(self.root / "in" / "gone.md"))
        self.assertEqual(code, exits.NO_SOURCE)
        self.assertIn("no context:", err)
        self.assertIn("gone.md does not exist", err)


class Grounding(ContextCase):
    """`podgen check --json`: a fact only in the context passes once the frontmatter names it."""

    def check(self, context_line):
        script = self.scripts / "2026-01-01-A.md"
        self.scripts.mkdir(parents=True, exist_ok=True)
        script.write_text(DIGEST.format(source=self.station, context=context_line), encoding="utf-8")
        code, out, err = support.run_main(render.check_main, ["--script", str(script), "--show", str(self.root), "--json"])
        return json.loads(out), err

    def test_the_gate_reads_the_context_and_coverage_counts_only_the_sources(self):
        result, err = self.check(f"context: {self.history}\n")
        self.assertEqual(result["gates"]["grounding"]["result"], "passed", err)
        self.assertEqual([c["source"] for c in result["metrics"]["coverage"]], ["station.md"])

    def test_without_the_context_line_the_same_fact_is_ungrounded(self):
        result, _ = self.check("")
        self.assertEqual(result["gates"]["grounding"]["result"], "failed")
        self.assertIn("'1932'", "\n".join(result["gates"]["grounding"]["report"]))

    def test_a_context_outside_the_show_and_home_is_refused_like_a_source(self):
        with tempfile.TemporaryDirectory() as d:
            outside = Path(shutil.copy(self.history, d))
            result, _ = self.check(f"context: {outside.resolve()}\n")
        self.assertEqual(result["gates"]["grounding"]["result"], "failed")
        self.assertIn("will not open", "\n".join(result["gates"]["grounding"]["report"]))


if __name__ == "__main__":
    unittest.main()
