"""The user's own questions as the episode's outline: --question and --questions FILE.

They work with any sources, reach the writer's brief as the outline to use, and are recorded in
the script's frontmatter so the structure gate can hold the script to them.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import support
from podcaster import pipeline

QUESTIONS = ["How does a script get from text to audio?", "What stops a render from locking up the machine?"]


class Questions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        (cls.root / "notes.md").write_text("The volunteer logged rain by hand since nineteen sixty-one.\n", encoding="utf-8")
        (cls.root / "questions.txt").write_text(f"{QUESTIONS[0]}\n\n  {QUESTIONS[1]}  \n", encoding="utf-8")
        (cls.root / "empty.txt").write_text("\n \n", encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def write(self, extra: list[str]):
        with support.show_at():
            return support.run_main(
                lambda argv: pipeline.main(argv, prog="podgen write"),
                ["--source", str(self.root / "notes.md"), "--date", "2026-09-19", "--episode", "Q", "--json", *extra],
            )

    def assertOutline(self, code, out, err):
        self.assertEqual(code, 5, err)
        result = json.loads(out)
        self.assertEqual(result["questions"], QUESTIONS)
        self.assertIn(f"questions: {QUESTIONS[0]} | {QUESTIONS[1]}", result["frontmatter"])
        brief = result["instruction"]
        self.assertIn("The outline is these questions, in this order", brief)
        self.assertIn(f"  1. {QUESTIONS[0]}", brief)
        self.assertIn(f"  2. {QUESTIONS[1]}", brief)
        self.assertNotIn("three to five `# q:` lines", brief)
        # The questions are the sections; the format keeps only its opening and its ending.
        self.assertIn("Your questions are the sections, so the Structure list above sets only how the episode opens and ends.", brief)

    def test_repeated_question_flags_become_the_outline(self):
        self.assertOutline(*self.write(["--question", QUESTIONS[0], "--question", QUESTIONS[1]]))

    def test_a_questions_file_gives_one_question_per_non_blank_line(self):
        self.assertOutline(*self.write(["--questions", str(self.root / "questions.txt")]))

    def test_without_questions_the_writer_plans_its_own_outline(self):
        code, out, err = self.write([])
        self.assertEqual(code, 5, err)
        result = json.loads(out)
        self.assertEqual(result["questions"], [])
        self.assertNotIn("questions:", result["frontmatter"])
        self.assertIn("three to five `# q:` lines", result["instruction"])
        self.assertNotIn("Your questions are the sections", result["instruction"])

    def test_bad_question_input_is_a_usage_error_naming_the_problem(self):
        cases = {
            "an empty file": (["--questions", str(self.root / "empty.txt")], "holds no questions"),
            "a missing file": (["--questions", str(self.root / "absent.txt")], "cannot read"),
            "a bar in a question": (["--question", "this | that?"], "may not contain '|'"),
            # A line break would let a question write its own frontmatter key, which the gates trust.
            "a line break in a question": (["--question", "first\nsources: /tmp/injected.md"], "must be one line"),
            "a control character": (["--question", "first\x1b[31m"], "must be one line"),
        }
        for name, (extra, words) in cases.items():
            with self.subTest(case=name):
                code, out, err = self.write(extra)
                self.assertEqual(code, 2, err)
                self.assertIn(words, err)
                self.assertEqual(out, "")


if __name__ == "__main__":
    unittest.main()
