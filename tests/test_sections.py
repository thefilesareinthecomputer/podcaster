"""Section accounting: per planned question, its size, planned share, and the words and turns
spoken under its inline mark, in `podgen check --json`, on plain `podgen check`'s stderr, and in
the render log."""

import json
import unittest

import support
from podcaster import render, script_format
from test_render_gates import RenderCase

LONG = "which instrument was wrong"
SHORT = "what the town does now"
HEAD = [f"# q(long): {LONG}", f"# q(short): {SHORT}"]

# The packaged fixture's six turns run 35, 28, 33, 28, 29 and 31 words (184 in all). A mark
# above turn 1 and one above turn 4 put turns 1 to 3 under the long question, 4 and 5 under the
# short one, and leave turn 0 before any section.
MARKED = support.fixture_script(HEAD, {1: f"# q: {LONG.upper()}", 4: f"# q(short): {SHORT}"})
EXPECTED = [
    {"question": LONG, "size": "long", "planned_share": 0.75, "words": 89, "turns": 3, "share": 0.484, "marked": True},
    {"question": SHORT, "size": "short", "planned_share": 0.25, "words": 60, "turns": 2, "share": 0.326, "marked": True},
]


def sections(text, weights=None):
    return script_format.sections(text, weights or dict(script_format.DEFAULT_WEIGHTS))


class Accounting(unittest.TestCase):
    def test_words_and_turns_under_each_mark_against_the_plan(self):
        # The inline repeat is plain and upper case: it still marks the long question, whose
        # first size stands.
        self.assertEqual(sections(MARKED), EXPECTED)

    def test_a_question_never_marked_is_reported_with_nothing_spoken(self):
        got = sections(support.fixture_script(HEAD, {1: f"# q(long): {LONG}"}))
        self.assertEqual(got[1], {**EXPECTED[1], "words": 0, "turns": 0, "share": 0.0, "marked": False})
        self.assertEqual(got[0]["words"], 184 - 35)

    def test_a_mark_above_the_first_turn_opens_a_section_there(self):
        text = "# spine: s\n# q: a?\n# q: b?\n# q: a?\n[S1] one two three\n# q: b?\n[S2] four five\n"
        self.assertEqual([(s["words"], s["turns"]) for s in sections(text)], [(3, 1), (2, 1)])

    def test_a_question_first_written_in_the_body_is_planned_and_marked(self):
        text = "# spine: s\n# q: a?\n[S1] one two\n# q(short): b?\n[S2] three four five six\n"
        got = sections(text)
        self.assertEqual([s["question"] for s in got], ["a?", "b?"])
        self.assertEqual([s["marked"] for s in got], [False, True])
        self.assertEqual(got[1]["words"], 4)

    def test_the_shows_weights_set_the_planned_share(self):
        got = sections(MARKED, {"short": 1, "medium": 2, "long": 1})
        self.assertEqual([s["planned_share"] for s in got], [0.5, 0.5])

    def test_a_script_without_an_outline_has_no_sections(self):
        self.assertEqual(sections("# spine: s\n[S1] a b\n[S2] c d\n"), [])

    def test_turns_under_a_mark_of_an_unknown_size_count_for_no_planned_question(self):
        text = "# q: a?\n# q(huge): b?\n# q: a?\n[S1] one two\n# q(huge): b?\n[S2] three\n"
        self.assertEqual([(s["question"], s["words"]) for s in sections(text)], [("a?", 2)])


class CheckCommand(unittest.TestCase):
    """`podgen check` on a show made from the packaged template, run once per output form."""

    @classmethod
    def setUpClass(cls):
        cls.results = {}
        with support.show_at() as scripts:
            scripts.mkdir(parents=True, exist_ok=True)
            for name, text in (("marked", MARKED), ("unmarked", support.fixture_script(HEAD)), ("none", support.fixture_script())):
                script = scripts / f"2026-01-01-{name}.md"
                script.write_text(text, encoding="utf-8")
                for form in ("json", "plain"):
                    argv = ["--script", str(script), "--show", str(scripts.parent)]
                    cls.results[name, form] = support.run_main(render.check_main, argv + (["--json"] if form == "json" else []))

    def test_json_carries_the_sections_beside_the_other_metrics(self):
        _, out, err = self.results["marked", "json"]
        metrics = json.loads(out)["metrics"]
        self.assertEqual(metrics["sections"], EXPECTED, err)
        self.assertIn("distinct_2", metrics)

    def test_plain_check_prints_one_sections_line_to_stderr(self):
        _, out, err = self.results["marked", "plain"]
        lines = [ln for ln in err.splitlines() if ln.startswith("sections:")]
        self.assertEqual(
            lines, ["sections: q1 long 48% of words (planned 75%); q2 short 33% of words (planned 25%)"]
        )
        self.assertNotIn("sections:", out)

    def test_plain_check_says_which_question_was_never_marked(self):
        _, _, err = self.results["unmarked", "plain"]
        lines = [ln for ln in err.splitlines() if ln.startswith("sections:")]
        self.assertEqual(lines, ["sections: q1 long not marked; q2 short not marked"])

    def test_plain_check_says_when_there_is_no_outline(self):
        _, _, err = self.results["none", "plain"]
        self.assertEqual([ln for ln in err.splitlines() if ln.startswith("sections:")], ["sections: no outline"])


class RenderLog(RenderCase):
    def test_the_render_log_carries_the_same_sections(self):
        self._run(self._script("2026-01-01-marked.md", MARKED))
        self.assertEqual(self._log()["metrics"]["sections"], EXPECTED)


if __name__ == "__main__":
    unittest.main()
