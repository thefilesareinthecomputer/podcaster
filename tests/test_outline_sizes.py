"""A sized outline: `# q(long): ...` parses, a word budget divides by weight, and an unknown
size is refused by the structure gate with the valid sizes named."""

import tempfile
import unittest
from pathlib import Path

import support
from podcaster import exits, paths, pipeline, render, script_format, writers
from podcaster.script_format import Question


class Parsing(unittest.TestCase):
    def test_a_sized_line_gives_the_question_and_its_size(self):
        text = "# spine: s\n# q(long): what broke?\n# q: who noticed?\n# q(short): what now?\n[S1] a b c\n"
        self.assertEqual(
            script_format.planned_outline(text),
            [Question("what broke?", "long"), Question("who noticed?", "medium"), Question("what now?", "short")],
        )

    def test_outline_still_returns_only_the_question_text(self):
        text = "# q(long): what broke?\n# q: who noticed?\n[S1] a b c\n"
        self.assertEqual(script_format.outline(text), ["what broke?", "who noticed?"])

    def test_an_inline_repeat_is_one_planned_question_and_the_first_size_stands(self):
        text = (
            "# spine: s\n# q(long): what broke?\n# q: who noticed?\n"
            "# q: What broke?\n[S1] a b c\n# q(short): who noticed?\n[S2] d e f\n"
        )
        self.assertEqual(
            script_format.planned_outline(text),
            [Question("what broke?", "long"), Question("who noticed?", "medium")],
        )

    def test_size_is_read_whatever_its_case(self):
        self.assertEqual(script_format.planned_outline("# q(LONG): x y\n[S1] a\n"), [Question("x y", "long")])

    def test_a_spine_line_is_not_an_outline_line(self):
        self.assertEqual(script_format.planned_outline("# spine: q(long): no\n[S1] a\n"), [])


class UnknownSize(unittest.TestCase):
    def test_an_unknown_size_is_reported_with_its_line_and_the_valid_sizes(self):
        text = "---\ndate: 2026-01-01\n---\n# spine: s\n# q(huge): what broke?\n[S1] a b c\n"
        errors = script_format.outline_errors(text)
        self.assertEqual(len(errors), 1)
        self.assertIn("line 5", errors[0])
        self.assertIn("'huge'", errors[0])
        for size in ("short", "medium", "long"):
            self.assertIn(size, errors[0])

    def test_empty_parentheses_are_an_unknown_size_too(self):
        self.assertEqual(len(script_format.outline_errors("# q(): what broke?\n[S1] a\n")), 1)

    def test_known_sizes_and_plain_lines_report_nothing(self):
        self.assertEqual(script_format.outline_errors("# q(long): a\n# q: b\n# q(short): c\n[S1] a\n"), [])


class Budgets(unittest.TestCase):
    def test_budgets_follow_the_default_weights_and_add_up(self):
        self.assertEqual(script_format.section_budgets(["short", "medium", "long"], 600), [100, 200, 300])

    def test_rounding_never_loses_or_invents_a_word(self):
        for total in (1000, 1001, 4050, 7):
            got = script_format.section_budgets(["long", "medium", "medium", "short", "long"], total)
            self.assertEqual(sum(got), total, total)
            self.assertTrue(all(isinstance(n, int) and n >= 0 for n in got))

    def test_equal_sizes_split_evenly(self):
        self.assertEqual(script_format.section_budgets(["medium"] * 4, 4000), [1000] * 4)

    def test_custom_weights_change_the_split(self):
        weights = {"short": 1, "medium": 1, "long": 4}
        self.assertEqual(script_format.section_budgets(["short", "long"], 500, weights), [100, 400])

    def test_no_questions_is_no_budgets(self):
        self.assertEqual(script_format.section_budgets([], 500), [])

    def test_an_unknown_size_is_refused_by_name(self):
        with self.assertRaisesRegex(ValueError, "huge"):
            script_format.section_budgets(["huge"], 500)


class Weights(unittest.TestCase):
    def test_a_config_without_the_table_gets_the_defaults(self):
        self.assertEqual(script_format.outline_weights({}), {"short": 1, "medium": 2, "long": 3})

    def test_a_show_overrides_one_weight(self):
        self.assertEqual(script_format.outline_weights({"outline": {"long": 5}})["long"], 5)

    def test_a_weight_that_is_not_a_positive_number_is_refused_naming_the_key(self):
        for bad in (0, -1, "big", True):
            with self.assertRaisesRegex(ValueError, r"\[outline\] long"):
                script_format.outline_weights({"outline": {"long": bad}})

    def test_a_weight_that_is_not_finite_is_refused(self):
        for bad in (float("nan"), float("inf")):
            with self.assertRaisesRegex(ValueError, r"\[outline\] short"):
                script_format.outline_weights({"outline": {"short": bad}})

    def test_an_outline_key_that_is_not_a_table_is_refused_rather_than_ignored(self):
        for bad in (5, 0, False, "long", [1, 2, 3]):
            with self.assertRaisesRegex(ValueError, r"\[outline\] must be a table"):
                script_format.outline_weights({"outline": bad})

    def test_an_unknown_key_is_refused_with_the_valid_ones(self):
        with self.assertRaisesRegex(ValueError, "huge.*short, medium, long"):
            script_format.outline_weights({"outline": {"huge": 9}})

    def test_the_packaged_config_states_the_weights(self):
        import tomllib

        cfg = tomllib.loads((paths.TEMPLATE / "config.toml").read_text(encoding="utf-8"))
        self.assertEqual(cfg["outline"], {"short": 1, "medium": 2, "long": 3})


class Brief(unittest.TestCase):
    def test_the_brief_tells_the_writer_the_sizes_and_the_weights(self):
        text = writers.brief({"outline_weights": {"short": 1, "medium": 2, "long": 5}}, 900)
        self.assertIn("# q(short):", text)
        self.assertIn("# q(long):", text)
        self.assertIn("1 to 2 to 5", text)

    def test_the_pipeline_passes_the_shows_weights_into_the_brief(self):
        cfg = {"episode": {}, "outline": {"long": 7}}
        fmt = {"name": "deep-dive", "hosts": 2, "structure": []}
        self.assertIn("1 to 2 to 7", pipeline.episode_brief(cfg, fmt, "", 900))

    def test_the_packaged_rules_show_a_sized_line(self):
        rules = (paths.TEMPLATE / "prompts" / "rules.md").read_text(encoding="utf-8")
        self.assertIn("# q(long):", rules)


class CheckCommand(unittest.TestCase):
    """`podgen check` on a show made from the packaged template."""

    def check(self, script_text: str, config_swap: tuple[str, str] | None = None):
        with support.show_at() as scripts:
            if config_swap:
                cfg = scripts.parent / "config.toml"
                before = cfg.read_text(encoding="utf-8")
                self.assertIn(config_swap[0], before)
                cfg.write_text(before.replace(*config_swap), encoding="utf-8")
            scripts.mkdir(parents=True, exist_ok=True)
            script = scripts / "2026-01-01-A.md"
            script.write_text(script_text, encoding="utf-8")
            return support.run_main(render.check_main, ["--script", str(script), "--show", str(scripts.parent)])

    def test_a_sized_outline_passes_every_gate(self):
        head = ["# q(long): which instrument was wrong", "# q(short): what the town does now"]
        code, out, err = self.check(support.fixture_script(head))
        self.assertEqual(code, exits.OK, err)
        self.assertIn("structure passed", out)

    def test_an_unknown_size_fails_the_structure_gate(self):
        code, out, err = self.check(support.fixture_script(["# q(huge): which instrument was wrong"]))
        self.assertEqual(code, exits.STRUCTURE, err)
        self.assertIn("structure failed", out)
        self.assertIn("unknown outline size 'huge'", err)
        for size in ("short", "medium", "long"):
            self.assertIn(f"# q({size}):", err)

    def test_a_bad_weight_in_the_shows_config_is_a_config_error(self):
        code, _, err = self.check(support.fixture_script(["# q: which instrument was wrong"]), ("long = 3", "long = 0"))
        self.assertEqual(code, exits.BAD_INPUT, err)
        self.assertIn("[outline] long", err)


if __name__ == "__main__":
    unittest.main()
