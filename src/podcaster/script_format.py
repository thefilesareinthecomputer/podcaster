"""Parse a two-host script: one `[S1]`/`[S2]` turn per line, optional YAML frontmatter."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

TAG = re.compile(r"^\[(S[12])\]\s+(.+)$")
SPEAKERS = ("S1", "S2")


class ScriptError(ValueError):
    """A script line that does not follow the format. The message carries the 1-based line number."""


@dataclass(frozen=True)
class Turn:
    speaker: str
    text: str


def strip_frontmatter(text: str) -> tuple[dict[str, str], str, int]:
    """Return (frontmatter dict, body, number of lines consumed).

    Frontmatter is a leading block fenced by `---` lines, `key: value` per line.
    Absent frontmatter returns an empty dict, the whole text, and 0.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text, 0
    meta: dict[str, str] = {}
    for i in range(1, len(lines)):
        line = lines[i].strip()
        if line == "---":
            body = "\n".join(lines[i + 1 :])
            return meta, body, i + 1
        if ":" in line:
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip()
    raise ScriptError("line 1: frontmatter opened with --- but never closed")


def turns_with_lines(text: str, refuse_dash: bool = False) -> list[tuple[int, Turn]]:
    """Return (file line number, Turn) pairs. Raise ScriptError naming the first bad line.

    Line numbers are 1-based and count the frontmatter. `refuse_dash` also refuses a turn that
    starts with '-', which parse_script needs and the rubric and grounding readers do not.
    """
    _, body, offset = strip_frontmatter(text)
    pairs: list[tuple[int, Turn]] = []
    for i, raw in enumerate(body.splitlines(), start=offset + 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = TAG.match(line)
        if not m:
            raise ScriptError(f"line {i}: expected a line starting with [S1] or [S2]")
        said = m.group(2).strip()
        # A turn is passed to an engine as an argv element, and `say` reads a leading dash as
        # an option however it was quoted, so `[S1] -o /tmp/x` would redirect its output.
        # Turn text is model-generated from source material now, so this is refused here
        # rather than per engine.
        if refuse_dash and said.startswith("-"):
            raise ScriptError(f"line {i}: a turn cannot start with '-'; it reads as an option to the engine")
        pairs.append((i, Turn(speaker=m.group(1), text=said)))
    if not pairs:
        raise ScriptError("no turns found")
    return pairs


def parse_script(text: str) -> list[Turn]:
    """Return one Turn per tagged line. Raise ScriptError naming the first bad line."""
    return [turn for _, turn in turns_with_lines(text, refuse_dash=True)]


def sources_from_meta(meta: dict[str, str], key: str = "sources") -> list[Path]:
    """The script's `sources` (or `context`) frontmatter value as paths, in the order the writer input used.

    The value is a comma-separated list, written absolute by pipeline.py. An absent or
    empty key gives an empty list. Whether each path still exists is the caller's gate.
    """
    raw = meta.get(key, "")
    return [Path(part.strip()) for part in raw.split(",") if part.strip()]


def word_count(turns: list[Turn]) -> int:
    return sum(len(t.text.split()) for t in turns)


# An outline line: `# q: the question`, or sized, `# q(long): the question`. The size group
# takes whatever sits in the parentheses, so a size nobody defined is still read as an outline
# line and reported by outline_errors, rather than passing as an ordinary comment.
OUTLINE = re.compile(r"^#\s*q(?:\((?P<size>[^)]*)\))?:\s*(?P<question>.+)$")
SIZES = ("short", "medium", "long")
DEFAULT_SIZE = "medium"
DEFAULT_WEIGHTS: Mapping[str, float] = {"short": 1, "medium": 2, "long": 3}


WORD = re.compile(r"[a-z0-9']+")


def _tokens(turns: list[Turn]) -> list[str]:
    return [w for t in turns for w in WORD.findall(t.text.lower())]


def distinct_n(tokens: list[str], n: int = 2, window: int = 100) -> float:
    """Mean over sliding windows of (unique n-grams / n-grams). 1.0 is no repetition inside any window."""
    if len(tokens) < n + 1:
        return 1.0
    scores = []
    for start in range(0, max(1, len(tokens) - window + 1), max(1, window // 2)):
        chunk = tokens[start : start + window]
        grams = [tuple(chunk[i : i + n]) for i in range(len(chunk) - n + 1)]
        if grams:
            scores.append(len(set(grams)) / len(grams))
    return sum(scores) / len(scores) if scores else 1.0


def mattr(tokens: list[str], window: int = 50) -> float:
    """Moving-average type-token ratio: lexical variety independent of length."""
    if not tokens:
        return 0.0
    if len(tokens) <= window:
        return len(set(tokens)) / len(tokens)
    ratios = [len(set(tokens[i : i + window])) / window for i in range(len(tokens) - window + 1)]
    return sum(ratios) / len(ratios)


CONTRAST = re.compile(r"\b(?:rather than|instead of)\b", re.IGNORECASE)
OPENER_WORD = re.compile(r"[a-z0-9']+")


def top_opener(turns: list[Turn]) -> dict:
    """The most repeated first two words of a turn, punctuation and case aside, with its count.

    A tie goes to the opener heard first. No turns gives an empty opener and a count of 0.
    """
    counts: dict[str, int] = {}
    for t in turns:
        opener = " ".join(OPENER_WORD.findall(t.text.lower())[:2])
        counts[opener] = counts.get(opener, 0) + 1
    if not counts:
        return {"text": "", "count": 0}
    text = max(counts, key=lambda k: counts[k])  # max keeps the first of equal counts
    return {"text": text, "count": counts[text]}


def turn_length_cv(words: list[int]) -> float:
    """Population standard deviation of turn lengths over their mean: 0 when every turn is as long."""
    if not words or not sum(words):
        return 0.0
    mean = sum(words) / len(words)
    variance = sum((w - mean) ** 2 for w in words) / len(words)
    return round(variance**0.5 / mean, 3)


def metrics(turns: list[Turn]) -> dict:
    """Reference-free script measures for the render log. Logged, not gated, until there is a corpus to calibrate on."""
    tokens = _tokens(turns)
    words = [len(t.text.split()) for t in turns]
    run = longest = 0
    for t in turns:
        run = 0 if t.text.rstrip().endswith("?") else run + 1
        longest = max(longest, run)
    return {
        "distinct_2": round(distinct_n(tokens, 2, 100), 3),
        "mattr_50": round(mattr(tokens, 50), 3),
        "turn_words_mean": round(sum(words) / len(words), 1) if words else 0.0,
        "turn_words_max": max(words) if words else 0,
        "question_share": round(sum(t.text.rstrip().endswith("?") for t in turns) / len(turns), 3) if turns else 0.0,
        "turn_share": {s: round(sum(t.speaker == s for t in turns) / len(turns), 3) for s in SPEAKERS if turns},
        "longest_statement_run": longest,
        "top_opener": top_opener(turns),
        "turn_length_cv": turn_length_cv(words),
        "contrast_count": sum(len(CONTRAST.findall(t.text)) for t in turns),
    }


def section_starts(text: str) -> set[int]:
    """Indexes of turns that open a new section: a `# q:` comment sat between them and the previous turn.

    Outline lines grouped at the top mark no section (index 0 is never a boundary)."""
    _, body, _ = strip_frontmatter(text)
    starts: set[int] = set()
    pending = False
    index = 0
    for raw in body.splitlines():
        line = raw.strip()
        if OUTLINE.match(line):
            pending = True
        elif TAG.match(line):
            if pending and index > 0:
                starts.add(index)
            pending = False
            index += 1
    return starts


def gap_plan(turns: list[Turn], starts: set[int], gaps: dict) -> list[int]:
    """Milliseconds of silence before each turn after the first: question, section, closing or default."""
    default = int(gaps.get("default_ms", 350))
    plan: list[int] = []
    for i in range(1, len(turns)):
        if i in starts:
            ms = int(gaps.get("section_ms", default))
        elif i >= len(turns) - 2:
            ms = int(gaps.get("closing_ms", default))
        elif turns[i - 1].text.rstrip().endswith("?"):
            ms = int(gaps.get("after_question_ms", default))
        else:
            ms = default
        plan.append(ms)
    return plan


def outline(text: str) -> list[str]:
    """The `# q:` comment lines, in order: the sub-questions the episode answers."""
    _, body, _ = strip_frontmatter(text)
    return [m.group("question").strip() for m in (OUTLINE.match(ln.strip()) for ln in body.splitlines()) if m]


@dataclass(frozen=True)
class Question:
    """One planned outline question and the size its line carried."""

    text: str
    size: str = DEFAULT_SIZE


def _size(m: re.Match) -> str:
    """The size an outline line carries, lowercased; a plain `# q:` is the default size."""
    raw = m.group("size")
    return DEFAULT_SIZE if raw is None else raw.strip().lower()


def question_key(question: str) -> str:
    """How two outline lines are recognized as the same question: case and spacing ignored."""
    return " ".join(question.lower().split())


QUESTION_SEPARATOR = " | "


def recorded_questions(meta: dict) -> list[str]:
    """The user's questions a script's frontmatter records under `questions:`, in order."""
    raw = meta.get("questions", "")
    return [q.strip() for q in raw.split(QUESTION_SEPARATOR.strip()) if q.strip()]


def _same_question(a: str, b: str) -> bool:
    """Case, spacing and a final question mark aside, which the brief tells the writer to drop."""
    return question_key(a).rstrip("?").rstrip() == question_key(b).rstrip("?").rstrip()


def questions_errors(text: str) -> list[str]:
    """Where a script's outline departs from the questions its frontmatter records. Empty: it matches.

    With no `questions:` in the frontmatter the writer planned its own outline, and nothing is
    held. Otherwise every distinct `# q` question, in the order it first appears and with any
    size mark, has to be the recorded question at that place; the first difference is named.
    """
    meta, body, _ = strip_frontmatter(text)
    expected = recorded_questions(meta)
    if not expected:
        return []
    found: list[str] = []
    for raw in body.splitlines():
        m = OUTLINE.match(raw.strip())
        if m and not any(_same_question(m.group("question").strip(), q) for q in found):
            found.append(m.group("question").strip())
    for i, (got, want) in enumerate(zip(found, expected), start=1):
        if not _same_question(got, want):
            return [f"outline question {i} is {got!r}; the frontmatter's questions: give {want!r} there, word for word"]
    if len(found) < len(expected):
        return [
            f"the outline has {len(found)} question(s) and the frontmatter's questions: lists {len(expected)}; "
            f"missing: {expected[len(found)]!r}"
        ]
    if len(found) > len(expected):
        return [f"outline question {len(expected) + 1} is {found[len(expected)]!r}; the frontmatter's questions: list only {len(expected)}"]
    return []


def planned_outline(text: str) -> list[Question]:
    """The episode's plan: each distinct `# q` question in the order it first appears.

    A script states its outline after the spine and repeats each line above the turn that opens
    its section, so the same question appears twice. The first appearance is the plan, and its
    size stands. A line whose size is not one of SIZES is left out here and reported by
    outline_errors, so no caller divides a budget by a size that has no weight.
    """
    _, body, _ = strip_frontmatter(text)
    seen: set[str] = set()
    plan: list[Question] = []
    for raw in body.splitlines():
        m = OUTLINE.match(raw.strip())
        if not m:
            continue
        question = m.group("question").strip()
        key = question_key(question)
        if key in seen:
            continue
        seen.add(key)
        if _size(m) in SIZES:
            plan.append(Question(question, _size(m)))
    return plan


def sections(text: str, weights: Mapping[str, float]) -> list[dict]:
    """Per planned question: its size, planned share, and the words and turns spoken under its mark.

    A question's first `# q` line is the plan; a later line for the same question, or any `# q`
    line after the first turn, marks the turn below it as where that section opens, and every
    turn up to the next mark is counted to it. Turns before the first mark, or under a question
    with no planned size, count for no question. `share` is words over the whole script's words
    and `planned_share` the question's weight over the plan's, so the two compare as proportions.
    """
    plan = planned_outline(text)
    total_weight = sum(weights[q.size] for q in plan)
    spoken = {question_key(q.text): [0, 0] for q in plan}
    _, body, _ = strip_frontmatter(text)
    seen: set[str] = set()
    marked: set[str] = set()
    current = None
    started = False
    total_words = 0
    for raw in body.splitlines():
        line = raw.strip()
        mark, turn = OUTLINE.match(line), TAG.match(line)
        if mark:
            key = question_key(mark.group("question").strip())
            if key in seen or started:
                current = key
                marked.add(key)
            seen.add(key)
        elif turn:
            started = True
            words = len(turn.group(2).split())
            total_words += words
            if current in spoken:
                spoken[current][0] += words
                spoken[current][1] += 1
    out = []
    for q in plan:
        key = question_key(q.text)
        words, turns = spoken[key]
        out.append(
            {
                "question": q.text,
                "size": q.size,
                "planned_share": round(weights[q.size] / total_weight, 3),
                "words": words,
                "turns": turns,
                "share": round(words / total_words, 3) if total_words else 0.0,
                "marked": key in marked,
            }
        )
    return out


def outline_errors(text: str) -> list[str]:
    """One line per `# q(...)` whose size is not short, medium or long. Empty means none."""
    _, body, offset = strip_frontmatter(text)
    errors: list[str] = []
    for i, raw in enumerate(body.splitlines(), start=offset + 1):
        m = OUTLINE.match(raw.strip())
        if m and _size(m) not in SIZES:
            errors.append(
                f"line {i}: unknown outline size {m.group('size').strip()!r}; "
                "write `# q(short):`, `# q(medium):` or `# q(long):`, or a plain `# q:` for medium"
            )
    return errors


def outline_weights(cfg: dict) -> dict[str, float]:
    """The `[outline]` table merged over the defaults: how much budget each size is worth.

    Raises ValueError naming the key for a weight that is not a positive, finite number, a key
    that is not a size, or an `outline` that is not a table, since each would divide the budget
    wrongly without saying so.
    """
    table = cfg.get("outline", {})
    if not isinstance(table, dict):
        raise ValueError(f"[outline] must be a table of sizes ({', '.join(SIZES)}), got {table!r}")
    for key in table:
        if key not in SIZES:
            raise ValueError(f"[outline] {key} is not a size; the keys are {', '.join(SIZES)}")
    weights = dict(DEFAULT_WEIGHTS)
    for key, value in table.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"[outline] {key} must be a positive number, got {value!r}")
        weights[key] = value
    return weights


def section_budgets(sizes: list[str], total_words: int, weights: Mapping[str, float] | None = None) -> list[int]:
    """Divide `total_words` between questions of the given sizes, in proportion to their weights.

    Whole words that add up to exactly `total_words`: each share is rounded down and the words
    left over go to the questions with the largest remainders, earliest first on a tie.
    """
    weights = DEFAULT_WEIGHTS if weights is None else weights
    for size in sizes:
        if size not in weights:
            raise ValueError(f"unknown outline size {size!r}; the sizes are {', '.join(SIZES)}")
    if not sizes:
        return []
    total_weight = sum(weights[s] for s in sizes)
    exact = [total_words * weights[s] / total_weight for s in sizes]
    budgets = [int(x) for x in exact]
    by_remainder = sorted(range(len(sizes)), key=lambda i: (budgets[i] - exact[i], i))
    for i in by_remainder[: total_words - sum(budgets)]:
        budgets[i] += 1
    return budgets


def structure_check(turns: list[Turn], questions: list[str], gate: dict) -> list[str]:
    """Structural failures, plain and numbered where a line is at fault. Empty list means pass."""
    fails: list[str] = []
    if gate.get("require_outline", True) and not questions:
        fails.append("no outline: expected `# q:` lines after the spine")
    expected = SPEAKERS[: int(gate.get("hosts", 2))]
    speakers = {t.speaker for t in turns}
    for s in SPEAKERS:
        if s in expected and s not in speakers:
            fails.append(f"speaker {s} never speaks")
        if s not in expected and s in speakers:
            fails.append(f"speaker {s} speaks in a {len(expected)}-host format")
    min_share = float(gate.get("min_turn_share", 0.3)) if len(expected) > 1 else 0.0
    for s in expected:
        share = sum(t.speaker == s for t in turns) / len(turns)
        if s in speakers and share < min_share:
            fails.append(f"speaker {s} has {share:.0%} of turns, below {min_share:.0%}")
    max_words = int(gate.get("max_turn_words", 120))
    for i, t in enumerate(turns, start=1):
        n = len(t.text.split())
        if n > max_words:
            fails.append(f"turn {i} ({t.speaker}) is {n} words, over {max_words}")
    banned = [b.lower() for b in gate.get("banned_artifacts", ["as an AI", "language model"])]
    for i, t in enumerate(turns, start=1):
        low = t.text.lower()
        for b in banned:
            if b in low:
                fails.append(f"turn {i} ({t.speaker}) contains {b!r}")
    return fails
