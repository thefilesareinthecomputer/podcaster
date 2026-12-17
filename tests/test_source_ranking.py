"""Over the word cap, the user's questions choose which sources the writer sees.

Each file is scored per question by how many of the question's words it holds; the questions take
turns picking their best remaining file until the cap; every file left out is named.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import support
from podcaster import pipeline

# Word counts: guard 40, audio 40, render 40, readme 40. A cap of 90 fits two of them.
FILES = {
    "guard.md": "the lock stops a render from loading a second model so the machine never runs out of memory " * 2 + "and that is all",
    "audio.md": "each script turns into audio one turn at a time and the turns join into one track " * 2 + "joined in order now and saved",
    "render.md": "a render loads the model and checks memory before it starts so a small machine stays safe " * 2 + "every time and every run too",
    "readme.md": "this folder holds notes about the weather station and its volunteer readers over forty years " * 2 + "and more notes kept by hand in pencil each day",
}
Q_LOCK = "What stops a render from locking up the machine?"
Q_AUDIO = "How does a script turn into audio?"


class Ranking(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        for name, text in FILES.items():
            (cls.root / name).write_text(text + "\n", encoding="utf-8")
        cls.files = sorted(cls.root / name for name in FILES)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_word_counts_are_what_the_comment_says(self):
        self.assertEqual({n: len(t.split()) for n, t in FILES.items()}, {n: 40 for n in FILES})

    def test_the_questions_take_turns_picking_their_best_file_until_the_cap(self):
        kept, cut = pipeline.select_by_questions(self.files, [Q_LOCK, Q_AUDIO], 90)
        self.assertEqual([f.name for f in kept], ["audio.md", "guard.md"])
        self.assertEqual({f.name: why for f, why in cut}, {
            "render.md": "over the word cap after better matches",
            "readme.md": "matched none of the questions",
        })

    def test_when_no_match_fits_the_first_questions_best_is_kept_every_time(self):
        # Both matching files are over a cap of 10; the first question's best match is guard.md
        # (it holds stops, render and machine). The pick must not depend on set iteration order.
        for _ in range(5):
            kept, cut = pipeline.select_by_questions(self.files, [Q_LOCK], 10)
            self.assertEqual([f.name for f in kept], ["guard.md"])
            self.assertEqual(
                {f.name: why for f, why in cut},
                {"render.md": "over the word cap after better matches", "audio.md": "matched none of the questions",
                 "readme.md": "matched none of the questions"},
            )

    def test_a_file_that_cannot_be_read_is_left_out_with_why(self):
        broken = self.root / "broken.pdf"
        broken.write_bytes(b"%PDF-1.4 not really a pdf")
        self.addCleanup(broken.unlink)
        kept, cut = pipeline.select_by_questions([*self.files, broken], [Q_LOCK, Q_AUDIO], 90)
        reasons = {f.name: why for f, why in cut}
        self.assertTrue(reasons["broken.pdf"].startswith("could not be read: "), reasons)
        self.assertEqual([f.name for f in kept], ["audio.md", "guard.md"])

    def test_under_the_cap_nothing_is_ranked_or_cut(self):
        kept, cut = pipeline.select_by_questions(self.files, [Q_LOCK], 1000)
        self.assertEqual((kept, cut), (self.files, []))

    def test_without_questions_nothing_is_ranked_and_the_cap_cuts_as_before(self):
        kept, cut = pipeline.select_by_questions(self.files, [], 90)
        self.assertEqual((kept, cut), (self.files, []))

    def write(self, extra):
        with support.show_at() as scripts:
            cfg = scripts.parent / "config.toml"
            cfg.write_text(cfg.read_text(encoding="utf-8").replace("max_words = 20000", "max_words = 90"), encoding="utf-8")
            return support.run_main(
                lambda argv: pipeline.main(argv, prog="podgen write"),
                ["--source", str(self.root), "--date", "2026-09-19", "--episode", "R", "--json", *extra],
            )

    def test_write_names_every_cut_on_stderr_and_in_json(self):
        code, out, err = self.write(["--question", Q_LOCK, "--question", Q_AUDIO])
        self.assertEqual(code, 5, err)
        result = json.loads(out)
        self.assertEqual([Path(s).name for s in result["sources"]], ["audio.md", "guard.md"])
        self.assertEqual(
            [(Path(c["source"]).name, c["reason"]) for c in result["cut"]],
            [("readme.md", "matched none of the questions"), ("render.md", "over the word cap after better matches")],
        )
        self.assertEqual(result["max_words"], 90)
        self.assertLessEqual(result["source_words"], 90)
        self.assertIn("sources: left out readme.md: matched none of the questions", err)
        self.assertIn("sources: left out render.md: over the word cap after better matches", err)
        self.assertIn("audio.md", result["frontmatter"])
        self.assertNotIn("readme.md", result["frontmatter"])

    def test_write_without_questions_cuts_nothing_by_rank(self):
        code, out, err = self.write([])
        self.assertEqual(code, 5, err)
        self.assertEqual(json.loads(out)["cut"], [])
        self.assertIn("# truncated:", json.loads(out)["instruction"])


if __name__ == "__main__":
    unittest.main()
