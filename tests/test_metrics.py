import tempfile
import unittest
from pathlib import Path

import support
from podcaster import render
from podcaster.script_format import Turn, distinct_n, mattr, metrics

KEYS = {
    "distinct_2", "mattr_50", "turn_words_mean", "turn_words_max", "question_share", "turn_share",
    "longest_statement_run", "top_opener", "turn_length_cv", "contrast_count",
}


class Metrics(unittest.TestCase):
    def test_distinct_n_is_one_without_repetition_and_falls_with_it(self):
        self.assertEqual(distinct_n(list("abcdefgh"), 2, 100), 1.0)
        self.assertLess(distinct_n(["the", "same"] * 30, 2, 100), 0.1)

    def test_mattr_short_text_is_plain_ttr_and_repetition_lowers_it(self):
        self.assertEqual(mattr(["a", "b", "c", "d"], 50), 1.0)
        self.assertLess(mattr(["a"] * 200, 50), 0.05)

    def test_metrics_shape_and_known_values(self):
        turns = [Turn("S1", "Why does it hold?"), Turn("S2", "Because the record says so."), Turn("S1", "Then it holds.")]
        m = metrics(turns)
        self.assertEqual(set(m), KEYS)
        self.assertEqual(m["longest_statement_run"], 2)
        self.assertEqual(m["turn_words_max"], 5)
        self.assertAlmostEqual(m["turn_words_mean"], 4.0)
        self.assertAlmostEqual(m["question_share"], 1 / 3, places=3)
        self.assertAlmostEqual(m["turn_share"]["S1"], 2 / 3, places=3)
        self.assertEqual(m["distinct_2"], 1.0)


    def test_repetition_and_evenness_known_values(self):
        # Openers "so the" twice and "rather than" once; turns of 5, 5 and 10 words, whose
        # population standard deviation over the mean is 2.357 / 6.667 = 0.354; one "Rather
        # than" and one "instead of".
        turns = [
            Turn("S1", "So the gauge read one."),
            Turn("S2", "So, the sensor read none."),
            Turn("S1", "Rather than guess, check the sensor instead of the log."),
        ]
        m = metrics(turns)
        self.assertEqual(m["top_opener"], {"text": "so the", "count": 2})
        self.assertEqual(m["turn_length_cv"], 0.354)
        self.assertEqual(m["contrast_count"], 2)

    def test_even_turns_and_no_repeats(self):
        turns = [Turn("S1", "One two three."), Turn("S2", "Four five six.")]
        m = metrics(turns)
        self.assertEqual(m["turn_length_cv"], 0.0)
        self.assertEqual(m["top_opener"], {"text": "one two", "count": 1})
        self.assertEqual(m["contrast_count"], 0)

    def test_no_turns(self):
        m = metrics([])
        self.assertEqual(m["top_opener"], {"text": "", "count": 0})
        self.assertEqual(m["turn_length_cv"], 0.0)
        self.assertEqual(m["contrast_count"], 0)


SCRIPT = """---
date: 2026-09-19
episode: measures
---
# spine: when the volunteer gauge and the county sensor disagree, which number does the town act on?
[S1] So the volunteer has logged rain by hand since nineteen sixty-one, and the county sensor four hundred feet away recorded nothing at all that month.
[S2] So the town trusted the sensor rather than the log book, for two budget cycles, and nobody went out to open the tipping bucket and look inside it.
"""


class MeasuresInCheck(unittest.TestCase):
    """The measures reach a caller: in check --json's metrics and on plain check's stderr."""

    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "2026-09-19-measures.md"
            path.write_text(SCRIPT, encoding="utf-8")
            cls.json_run = support.run_main(render.check_main, ["--script", str(path), "--json"])
            cls.plain_run = support.run_main(render.check_main, ["--script", str(path)])

    def test_check_json_carries_them(self):
        import json

        code, out, err = self.json_run
        self.assertEqual(code, 0, err)
        m = json.loads(out)["metrics"]
        self.assertEqual(m["top_opener"], {"text": "so the", "count": 2})
        self.assertEqual(m["contrast_count"], 1)
        self.assertIn("turn_length_cv", m)

    def test_plain_check_prints_them(self):
        code, _, err = self.plain_run
        self.assertEqual(code, 0, err)
        self.assertIn("metrics:", err)
        self.assertIn("top opener 'so the' x2", err)
        self.assertIn("contrasts 1", err)
        self.assertIn("turn length cv", err)


if __name__ == "__main__":
    unittest.main()
