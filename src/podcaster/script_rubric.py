#!/usr/bin/env python3
"""Score a parsed script against the structural axes of prompts/briefs/briefing.md's rubric.

Three axes, all read off the script text alone with no writer, model or engine involved:

- `spine`: a `# spine:` comment line sits between the frontmatter and the first turn.
- `turn_length`: every turn falls inside the brief's 20 to 45 word band.
- `address`: the script does not switch address mode inside a single sentence, read with the
  pronouns a show names for its listener in `[rubric] listener_pronouns` (none: not checked).

Findings come back in the slop linter's shape (line, category, message) so a caller can
print them the way `render.slop_gate` prints its own.

    uv run python -m podcaster.script_rubric scripts/2026-09-19-A.md
    uv run python -m podcaster.script_rubric scripts/2026-09-19-A.md --skip address,turn_length

Exit codes: 0 no findings, 1 findings or an unparseable script.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from podcaster.script_format import TAG, ScriptError, Turn, strip_frontmatter, turns_with_lines  # noqa: F401 (re-exported)

AXES = ("spine", "turn_length", "address")
DEFAULT_WEIGHTS: dict[str, float] = {axis: 1.0 for axis in AXES}

SPINE_PREFIX = "# spine:"
DEFAULT_LOW = 20
DEFAULT_HIGH = 45

SECOND_PERSON = frozenset({"you", "your", "you're", "you've", "yours"})
# Which third-person pronouns mean the listener is a show's own fact, not the engine's: a show
# sets them in [rubric] listener_pronouns, and with none set the address axis checks nothing
# and says so in the report.

WORD = re.compile(r"[a-z']+")
SENTENCE_SPLIT = re.compile(r"(?<=[.?!])\s+")


@dataclass(frozen=True)
class Finding:
    """One rubric violation, located at a 1-based line in the script file."""

    line: int
    axis: str
    message: str

    def as_dict(self) -> dict:
        """The slop linter's finding shape, so both gates can be printed the same way."""
        return {"line": self.line, "category": self.axis, "message": self.message}


def check_spine(text: str) -> list[Finding]:
    """Flag a script with no `# spine:` comment line ahead of its first turn.

    The line has to come before the first turn: a spine stated halfway down the script is
    not the header the brief asks for.
    """
    _, body, offset = strip_frontmatter(text)
    for i, raw in enumerate(body.splitlines(), start=offset + 1):
        line = raw.strip()
        if line.startswith(SPINE_PREFIX):
            return []
        if TAG.match(line):
            break
    return [Finding(line=offset + 1, axis="spine", message="no # spine: line before the first turn")]


def check_turn_length(
    pairs: list[tuple[int, Turn]], low: int = DEFAULT_LOW, high: int = DEFAULT_HIGH
) -> list[Finding]:
    """Flag every turn outside the `low` to `high` word band, naming its line and word count."""
    findings = []
    for line, turn in pairs:
        n = len(turn.text.split())
        if n < low or n > high:
            findings.append(
                Finding(
                    line=line,
                    axis="turn_length",
                    message=f"turn is {n} words, outside the {low} to {high} word band",
                )
            )
    return findings


def _sentences(text: str) -> list[str]:
    return [s for s in (part.strip() for part in SENTENCE_SPLIT.split(text)) if s]


def check_address(pairs: list[tuple[int, Turn]], listener_pronouns) -> list[Finding]:
    """Flag a sentence that addresses the listener as "you" and in the third person at once.

    prompts/briefs/briefing.md allows all three address modes in one script and asks that the script
    switch between them at turn boundaries, never mid-sentence. A turn whose sentences use
    different modes is therefore fine; one sentence carrying both is the violation.

    The heuristic is deliberately narrow. It cannot tell "you" said to the co-host from "you"
    said to the listener, so it fires only on the combination that is wrong under either
    reading: a second-person pronoun and one of the show's `listener_pronouns` inside the
    same sentence. Pronouns that name a source or a third party in the show's scripts belong
    out of that list, or every mention of them is a false finding. A mid-sentence
    switch worded some other way is missed, which is the trade taken to keep false findings
    near zero.
    """
    listener = frozenset(listener_pronouns)
    findings = []
    for line, turn in pairs:
        for sentence in _sentences(turn.text):
            words = set(WORD.findall(sentence.lower()))
            second = sorted(words & SECOND_PERSON)
            third = sorted(words & listener)
            if second and third:
                findings.append(
                    Finding(
                        line=line,
                        axis="address",
                        message=(
                            f"address switches mid-sentence: {', '.join(second)} "
                            f"with {', '.join(third)} in one sentence: {sentence!r}"
                        ),
                    )
                )
    return findings


def check(
    text: str,
    rubric_weights: dict[str, float] | None = None,
    low: int = DEFAULT_LOW,
    high: int = DEFAULT_HIGH,
    listener_pronouns=(),
) -> list[Finding]:
    """Run every axis the weights do not zero out, returning findings sorted by line.

    The address axis also needs the show's `listener_pronouns`; with none it finds nothing,
    and `format_report(..., address_skipped=True)` says so.

    `rubric_weights` is a mode's `ModeSpec.rubric_weights`, merged over the defaults, so a
    partial dict only changes the axes it names. A weight of 0.0 means the axis never runs,
    not that its findings are discarded. Any other magnitude behaves the same as 1.0 today;
    the number is carried for a later scored report and is not read beyond zero-or-not.

    Raises `ScriptError` when the text is not a valid script.
    """
    weights = dict(DEFAULT_WEIGHTS)
    weights.update(rubric_weights or {})
    findings: list[Finding] = []
    if weights.get("spine", 0.0):
        findings += check_spine(text)
    address = bool(weights.get("address", 0.0)) and bool(listener_pronouns)
    if weights.get("turn_length", 0.0) or address:
        pairs = turns_with_lines(text)
        if weights.get("turn_length", 0.0):
            findings += check_turn_length(pairs, low=low, high=high)
        if address:
            findings += check_address(pairs, listener_pronouns)
    return sorted(findings, key=lambda f: (f.line, AXES.index(f.axis)))


ADDRESS_SKIPPED = "  address: skipped; [rubric] listener_pronouns in config.toml is empty, so no sentence is checked"


def format_report(findings: list[Finding], address_skipped: bool = False) -> str:
    """The slop gate's report style: a counted header line, a line for a skipped address axis, then one line per finding."""
    counts = {axis: sum(1 for f in findings if f.axis == axis) for axis in AXES}
    header = f"rubric: {len(findings)} finding(s); " + ", ".join(f"{axis} {counts[axis]}" for axis in AXES)
    skipped = [ADDRESS_SKIPPED] if address_skipped else []
    return "\n".join([header] + skipped + [f"  {f.line} [{f.axis}] {f.message}" for f in findings])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("script", type=Path)
    ap.add_argument("--low", type=int, default=DEFAULT_LOW, help="lowest allowed turn word count")
    ap.add_argument("--high", type=int, default=DEFAULT_HIGH, help="highest allowed turn word count")
    ap.add_argument("--skip", default="", help=f"comma separated axes to skip: {', '.join(AXES)}")
    args = ap.parse_args(argv)

    weights = {}
    for axis in [a.strip() for a in args.skip.split(",") if a.strip()]:
        if axis not in AXES:
            print(f"unknown axis {axis!r}; known axes: {', '.join(AXES)}", file=sys.stderr)
            return 1
        weights[axis] = 0.0

    try:
        text = args.script.read_text(encoding="utf-8")
        findings = check(text, weights, low=args.low, high=args.high)
    except (ScriptError, OSError) as e:
        print(f"bad script: {e}", file=sys.stderr)
        return 1

    print(format_report(findings, address_skipped="address" not in weights))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
