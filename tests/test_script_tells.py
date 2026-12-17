"""The dialogue tells check: phrases the writing rules ban by name that the vendored linter misses.

Each family must fail the slop gate with its line named, a natural use of the same words must
pass, and `podgen check` must exit 3 on a script that carries one.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import support  # noqa: F401  (points the run at a temporary show)
from podcaster import render

HEAD = """---
date: 2026-09-19
episode: tells
---
# spine: when the volunteer gauge and the county sensor disagree, which number does the town act on?
"""

CLEAN_TURNS = [
    "[S1] The volunteer has logged rain by hand since nineteen sixty-one, and the county sensor four hundred feet away recorded nothing over the same wet month in the spring.",
    "[S2] Four hundred feet is nothing in a rainstorm, so one of those two instruments is broken, and the town has spent two budget cycles assuming it was the hand log.",
]


def script(*turns: str) -> str:
    return HEAD + "\n".join(turns) + "\n"


class TellsInTheSlopGate(unittest.TestCase):
    def _gate(self, text: str):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "s.md"
            path.write_text(text, encoding="utf-8")
            return render.slop_gate(path, 400)

    def assertRefused(self, turn: str, phrase: str):
        text = script(CLEAN_TURNS[0], turn)
        ok, report = self._gate(text)
        self.assertFalse(ok, f"{phrase!r} passed the gate:\n{report}")
        self.assertIn("[tell]", report)
        self.assertIn(phrase.lower(), report.lower())
        self.assertIn("7:", report, "the finding names the script line (line 7 here)")

    def test_a_clean_script_passes(self):
        ok, report = self._gate(script(*CLEAN_TURNS))
        self.assertTrue(ok, report)

    def test_bare_reaction_openers_fail(self):
        for opener in ("Exactly.", "Absolutely!", "Totally,", "Great point."):
            with self.subTest(opener=opener):
                self.assertRefused(f"[S2] {opener} And the county has never once sent anyone out to check the sensor in person.", opener.rstrip(".!,"))

    def test_a_reaction_opener_after_another_sentence_fails(self):
        self.assertRefused("[S2] Right. Exactly. The county never sent anyone out to check it.", "Exactly")

    def test_stock_lines_fail(self):
        for line in ("Here's the thing", "here is the kicker", "Let that sink in", "Imagine a world"):
            with self.subTest(line=line):
                self.assertRefused(f"[S2] {line}, the sensor was never calibrated after the flood in the spring.", line)

    def test_show_furniture_fails(self):
        for line in ("Welcome back", "Welcome to the show", "That's all for today"):
            with self.subTest(line=line):
                self.assertRefused(f"[S1] {line}. The town still has two numbers for the same storm.", line)

    def test_the_same_words_used_plainly_pass(self):
        plain = [
            "[S2] That is exactly the number the state filed, and absolutely nobody checked it against the log book.",
            "[S1] Totally different instruments, too, one a funnel and a ruler and the other a tipping bucket nobody has opened.",
            "[S2] The thing is, the volunteer never missed a morning, and the sensor missed the whole month of April.",
        ]
        ok, report = self._gate(script(*CLEAN_TURNS, *plain))
        self.assertTrue(ok, report)

    def test_comment_and_frontmatter_lines_are_not_read_as_dialogue(self):
        text = HEAD.replace("# spine:", "# q: welcome back to the record\n# spine:") + "\n".join(CLEAN_TURNS) + "\n"
        ok, report = self._gate(text)
        self.assertTrue(ok, report)


class TellsThroughCheck(unittest.TestCase):
    def test_check_exits_3_on_a_tell_and_names_it(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "2026-09-19-tells.md"
            path.write_text(script(CLEAN_TURNS[0], "[S2] Exactly. " + CLEAN_TURNS[1][5:]), encoding="utf-8")
            code, _, err = support.run_main(render.check_main, ["--script", str(path)])
        self.assertEqual(code, 3, err)
        self.assertIn("[tell]", err)
        self.assertIn("Exactly", err)


if __name__ == "__main__":
    unittest.main()
