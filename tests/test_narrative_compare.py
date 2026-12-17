"""tools/narrative_compare.py: the old-versus-new gate for the narrative work, and the blind pairs check.

The tool is run in-process through its main(), on small synthetic script sets written to a
temporary folder: one set with the tells and the even turns the template work removes, one
without them.
"""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import support

TOOL = Path(__file__).resolve().parent.parent / "tools" / "narrative_compare.py"


def load_tool():
    spec = importlib.util.spec_from_file_location("narrative_compare", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def script(turns: list[str], sources: str = "~/podcasts/default/in/station.md", questions=("which number does the town act on?",)) -> str:
    head = f"---\ndate: 2026-09-19\nepisode: A\nsources: {sources}\n---\n# spine: which number does the town act on?\n"
    head += "".join(f"# q: {q}\n" for q in questions)
    return head + "\n".join(f"[S{1 + i % 2}] {t}" for i, t in enumerate(turns)) + "\n"


# The old template's habits: a dated scene to open, a stock reply to it, a tell, two antitheses.
OLD = script(
    [
        "February, nineteen sixty-one. The volunteer has logged rain by hand every morning since, and the county sensor sat four hundred feet away.",
        "Exactly. So the county sensor recorded nothing at all over that same wet month, and nobody went out to check it.",
        "So the tipping bucket was the broken one, not the log book, a wasp nest, not a firmware fault, for two seasons.",
        "Exactly. So every reading it sent to the state carried a quality flag that nobody in the county office ever opened.",
    ]
)
OLD_B = script(
    [
        "Last April, the town passed a drainage budget. It was written from the county sheet, which had three wet mornings on it that month.",
        "And the volunteer's log for the same April had eleven, kept in pencil, in the same column it has used for sixty years.",
    ]
)
# The new template's: one opening on a claim, one on a question, a reply with substance, no tells.
NEW = script(
    [
        "The volunteer has logged rain by hand since nineteen sixty-one.",
        "Four hundred feet away, the county sensor recorded nothing over the same wet month, and for two budget cycles the town assumed the hand log was the broken one, because a person reads it.",
        "Then somebody climbed the pole and found a wasp nest in the funnel.",
        "Two seasons of that, and every reading it sent the state carried a quality flag nobody in the office had opened once.",
    ]
)
NEW_B = script(
    [
        "Which instrument should a town trust when the two of them disagree by eight wet mornings in a single month?",
        "The one somebody has actually looked inside lately. For the county sensor, the answer to when that last happened is two seasons ago.",
    ]
)


class Compare(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = load_tool()

    def run_tool(self, argv):
        return support.run_main(self.tool.main, argv)

    def sets(self, old_texts, new_texts):
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name, texts in (("old", old_texts), ("new", new_texts)):
            (d / name).mkdir()
            for i, text in enumerate(texts):
                (d / name / f"s{i}.md").write_text(text, encoding="utf-8")
        return str(d / "old"), str(d / "new")

    def test_a_new_set_that_passes_the_bar_exits_0(self):
        old, new = self.sets([OLD, OLD_B], [NEW, NEW_B])
        code, out, err = self.run_tool([old, new, "--json"])
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual((report["old"]["tells"], report["new"]["tells"]), (2, 0))
        self.assertEqual((report["old"]["opening_kinds"], report["new"]["opening_kinds"]), (1, 2))
        self.assertEqual((report["old"]["stock_reply_share"], report["new"]["stock_reply_share"]), (1.0, 0.0))
        self.assertEqual(report["new"]["outline_question_share"], 1.0)
        self.assertIn("turn_length_cv", report["new"])  # still reported, not gated
        self.assertEqual(report["failed"], [])

    def test_a_tell_in_the_new_set_fails_and_is_named(self):
        old, new = self.sets([OLD, OLD_B], [NEW.replace("Then somebody", "Exactly. Then somebody"), NEW_B])
        code, out, err = self.run_tool([old, new])
        self.assertEqual(code, 1, out + err)
        self.assertIn("not better: tells", err)

    def test_a_new_set_no_better_than_the_old_fails_on_each_structural_measure(self):
        old, new = self.sets([OLD, OLD_B], [OLD, OLD_B])
        code, out, err = self.run_tool([old, new, "--json"])
        self.assertEqual(code, 1, err)
        failed = json.loads(out)["failed"]
        self.assertEqual(failed, ["tells", "opening_kinds", "stock_reply_share"])

    def test_outline_lines_that_are_statements_fail(self):
        new_a = NEW.replace("# q: which number does the town act on?", "# q: the strongest evidence is the hand log")
        old, new = self.sets([OLD, OLD_B], [new_a, NEW_B])
        code, out, err = self.run_tool([old, new, "--json"])
        self.assertEqual(code, 1, err)
        self.assertEqual(json.loads(out)["new"]["outline_question_share"], 0.5)
        self.assertIn("outline_question_share", json.loads(out)["failed"])

    def test_more_than_one_slop_finding_beyond_the_old_set_fails(self):
        extra = NEW.replace("found a wasp nest in the funnel.", "found a wasp nest, not a fault, a nest, not a wire, in the funnel.")
        old, new = self.sets([OLD_B, NEW_B], [extra, NEW_B])
        code, out, err = self.run_tool([old, new, "--json"])
        self.assertEqual(code, 1, err)
        self.assertIn("slop_findings", json.loads(out)["failed"])

    def test_a_linter_that_gives_no_result_fails_instead_of_counting_zero(self):
        from unittest import mock

        old, new = self.sets([OLD], [NEW])
        broken = Path(self.enterContext(tempfile.TemporaryDirectory())) / "slop_check.py"
        broken.write_text("import sys\nsys.exit(2)\n", encoding="utf-8")
        with mock.patch.object(self.tool.paths, "SLOP_CHECK", broken):
            code, out, err = self.run_tool([old, new])
        self.assertEqual(code, 1, out + err)
        self.assertIn("the slop linter gave no result", err)

    def test_plain_output_shows_both_sets(self):
        old, new = self.sets([OLD, OLD_B], [NEW, NEW_B])
        code, out, _ = self.run_tool([old, new])
        self.assertEqual(code, 0)
        self.assertIn("old", out)
        self.assertIn("new", out)
        self.assertIn("opening_kinds", out)

    def test_an_empty_or_missing_folder_is_a_usage_error(self):
        old, _ = self.sets([OLD], [])
        code, _, err = self.run_tool([old, str(Path(old).parent / "new")])
        self.assertEqual(code, 2)
        self.assertIn("no scripts", err)
        code, _, err = self.run_tool([old, str(Path(old).parent / "absent")])
        self.assertEqual(code, 2)
        self.assertIn("not a folder", err)


class OpeningKinds(unittest.TestCase):
    """The first sentence's kind, read off the words: many edge inputs, so a table of them."""

    def test_kinds(self):
        tool = load_tool()
        cases = {
            "February, eighteen ninety-three. Pell sees smoke.": "scene",
            "Saturday of week nine. Ten miles.": "scene",
            "In September, three libraries stopped charging fines.": "scene",
            "In the autumn of eighteen ninety-four the city had lamplighters.": "scene",
            "Which number does the town act on?": "question",
            'Your note says "First time that has happened." It was.': "quote",
            "The chapter opens with a count.": "claim",
            "In four hundred reports, one in three has a remark.": "claim",
        }
        for text, kind in cases.items():
            with self.subTest(text=text):
                self.assertEqual(tool.opening_kind(text), kind)


class Pairs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = load_tool()

    def pairs(self, n=3, key=True, mismatch=False, drop_b=False):
        d = Path(self.enterContext(tempfile.TemporaryDirectory())) / "pairs"
        lines = ["# Key: open after reading", ""]
        for i in range(n):
            pair = d / f"material-{i}"
            pair.mkdir(parents=True)
            src = f"~/podcasts/default/in/m{i}.md"
            (pair / "A.md").write_text(script(["one two three"], src), encoding="utf-8")
            if not drop_b:
                (pair / "B.md").write_text(script(["four five six"], "~/other.md" if mismatch else src), encoding="utf-8")
            lines.append(f"- material-{i}: A is {'old' if i % 2 else 'new'}, B is {'new' if i % 2 else 'old'}")
        if key:
            (d / "KEY.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return str(d)

    def test_three_full_pairs_with_a_key_pass(self):
        code, out, err = support.run_main(self.tool.main, ["--pairs", self.pairs()])
        self.assertEqual(code, 0, err)
        self.assertIn("3 pairs", out)

    def test_a_key_line_must_name_the_pair_exactly(self):
        folder = Path(self.pairs())
        key = folder / "KEY.md"
        # material-1's line removed: material-10 does not exist, but its name contains material-1.
        lines = [ln for ln in key.read_text(encoding="utf-8").splitlines() if not ln.startswith("- material-1:")]
        key.write_text("\n".join(lines + ["- material-10: A is old, B is new"]) + "\n", encoding="utf-8")
        code, out, err = support.run_main(self.tool.main, ["--pairs", str(folder)])
        self.assertEqual(code, 1, out + err)
        self.assertIn("material-1 with which of A and B", err)

    def test_each_defect_fails_and_is_named(self):
        cases = {
            "two pairs": (self.pairs(n=2), "3 pairs"),
            "no key": (self.pairs(key=False), "KEY.md"),
            "different material": (self.pairs(mismatch=True), "same sources"),
            "missing B": (self.pairs(drop_b=True), "B.md"),
        }
        for name, (folder, words) in cases.items():
            with self.subTest(case=name):
                code, out, err = support.run_main(self.tool.main, ["--pairs", folder])
                self.assertEqual(code, 1, out + err)
                self.assertIn(words, err)


if __name__ == "__main__":
    unittest.main()
