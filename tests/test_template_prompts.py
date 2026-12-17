"""The shipped template gives a writer room for more than one episode shape.

What a writer receives is the mode brief, the shared rules and one persona per host, built by
`pipeline.build_brief` from a show made by `podgen init`. These tests read that text the way a
writer gets it, and run every example script the template ships through the real slop gate.
"""

from __future__ import annotations

import itertools
import re
import tempfile
import unittest
from pathlib import Path

import support
from podcaster import modes, paths, pipeline, render
from podcaster.script_format import OUTLINE, TAG, strip_frontmatter

FENCE = re.compile(r"```\n(.*?)```", re.DOTALL)
GENDERED = re.compile(r"\b(he|him|his|she|her|hers)\b", re.IGNORECASE)


def without_fences(text: str) -> str:
    return FENCE.sub("", text)


def example_scripts() -> dict[str, str]:
    """Every fenced example holding speaker lines in the shipped prompts, plus the bundled fixture."""
    found = {"fixture": paths.FIXTURE.read_text(encoding="utf-8")}
    for path in sorted((paths.TEMPLATE / "prompts").rglob("*.md")):
        for i, block in enumerate(FENCE.findall(path.read_text(encoding="utf-8"))):
            if any(TAG.match(line) for line in block.splitlines()):
                found[f"{path.relative_to(paths.TEMPLATE)}#{i}"] = block
    return found


def first_turn(script: str) -> str:
    _, body, _ = strip_frontmatter(script)
    return next(TAG.match(line).group(2) for line in body.splitlines() if TAG.match(line))


class WhatAWriterReceives(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name) / "show"
        paths.init_show(root)
        cls.cfg = render.load_config(root / "config.toml")
        cls.formats = cls.cfg["formats"]
        cls.briefs = {}
        for mode_name in ("briefing", "digest"):
            mode = modes.load(mode_name, cls.cfg)
            for name in cls.formats:
                fmt = pipeline.episode_format(cls.cfg, name)
                b = pipeline.build_brief(cls.cfg, mode, fmt, "", 1000)
                cls.briefs[(mode_name, name)] = b

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def standing_text(self, brief) -> str:
        """The parts every episode of the mode gets, whatever its format: brief, rules, personas."""
        return "\n".join([brief.mode_brief, brief.rules, *brief.personas.values()])

    def test_no_opening_or_ending_is_required_of_every_episode(self):
        for (mode_name, fmt), brief in self.briefs.items():
            text = without_fences(self.standing_text(brief)).lower()
            with self.subTest(mode=mode_name, format=fmt):
                self.assertNotIn("open on a scene", text)
                self.assertNotIn("last two turns", text)
                self.assertNotIn("this happened, then this", text)

    def test_each_format_opens_and_ends_its_own_way(self):
        firsts = [f["structure"][0] for f in self.formats.values()]
        lasts = [f["structure"][-1] for f in self.formats.values()]
        self.assertEqual(len(set(firsts)), len(firsts), firsts)
        self.assertEqual(len(set(lasts)), len(lasts), lasts)

    def test_the_format_order_reaches_the_brief(self):
        for (mode_name, fmt), brief in self.briefs.items():
            with self.subTest(mode=mode_name, format=fmt):
                self.assertIn(f"1. {self.formats[fmt]['structure'][0]}", brief.episode)

    def test_no_prompt_calls_anyone_he_or_she_outside_an_example(self):
        for (mode_name, fmt), brief in self.briefs.items():
            text = without_fences(self.standing_text(brief))
            with self.subTest(mode=mode_name, format=fmt):
                self.assertEqual(GENDERED.findall(text), [])

    def test_the_second_host_is_not_the_skeptic_by_default(self):
        for (mode_name, fmt), brief in self.briefs.items():
            text = without_fences(self.standing_text(brief)).lower()
            with self.subTest(mode=mode_name, format=fmt):
                self.assertNotIn("unconvinced more often", text)
                self.assertNotIn('the one who says "wait"', text)
                self.assertNotIn("two jobs", text)

    def test_devices_are_budgeted_and_no_beat_is_required_on_every_scene(self):
        rules = self.briefs[("briefing", "deep-dive")].rules.lower()
        self.assertNotIn("on every scene", rules)
        self.assertRegex(rules, r"at most (once|twice|two)")


class ShippedExamples(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.examples = example_scripts()

    def test_there_are_examples_to_check(self):
        self.assertGreaterEqual(len(self.examples), 4, sorted(self.examples))

    def test_every_example_passes_the_slop_gate(self):
        for name, text in self.examples.items():
            with self.subTest(example=name), tempfile.TemporaryDirectory() as d:
                path = Path(d) / "example.md"
                path.write_text(text, encoding="utf-8")
                ok, report = render.slop_gate(path, 400)
                self.assertTrue(ok, report)

    def test_no_two_examples_open_alike(self):
        openers = {name: " ".join(first_turn(text).lower().split()[:2]) for name, text in self.examples.items()}
        for (a, oa), (b, ob) in itertools.combinations(openers.items(), 2):
            with self.subTest(a=a, b=b):
                self.assertNotEqual(oa, ob)

    def test_no_example_answers_its_first_turn_with_a_stock_reaction(self):
        for name, text in self.examples.items():
            _, body, _ = strip_frontmatter(text)
            turns = [TAG.match(line).group(2) for line in body.splitlines() if TAG.match(line)]
            with self.subTest(example=name):
                if len(turns) > 1:
                    self.assertNotRegex(turns[1], r"^(Wait|So|Right|Yeah|Okay)\b")

    def test_a_teaser_fails_the_gate(self):
        teasers = ["and then the thing nobody expected", "you won't believe what came next", "nobody saw it coming"]
        for teaser in teasers:
            with self.subTest(teaser=teaser), tempfile.TemporaryDirectory() as d:
                path = Path(d) / "teaser.md"
                path.write_text(
                    "---\ndate: 2026-09-19\nepisode: t\n---\n"
                    f"[S1] The volunteer logged rain every morning for forty years, {teaser}, and the county filed nothing.\n"
                    "[S2] The county sensor sat four hundred feet away with a wasp nest in its funnel for two seasons.\n",
                    encoding="utf-8",
                )
                ok, report = render.slop_gate(path, 400)
                self.assertFalse(ok, report)
                self.assertIn("[tell]", report)


if __name__ == "__main__":
    unittest.main()
