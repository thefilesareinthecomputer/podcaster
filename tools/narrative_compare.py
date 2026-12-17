#!/usr/bin/env python3
"""Compare two sets of episode scripts, or check a folder of blind A/B pairs.

Purpose: the gate for the narrative template work (tasks/SPEC-NARRATIVE.md, R7 and R8). Scripts
written under the old template and under the new one, from the same material, are measured
the same way; the new set has to beat the old one on every measure before anything goes to a
person to read.
Radius: reads the scripts named; writes nothing; runs the vendored slop linter as a child
process, with a time limit, once per script.

Compare mode, OLD and NEW are folders of `*.md` scripts. Per set:
  tells                 dialogue tells (script_tells.py), all scripts together; new must be 0
  slop_per_1000_words   vendored slop linter findings per thousand spoken words; new must be lower
  turn_length_cv        mean spread of turn lengths per script; new must be higher
  top_opener_share      mean share of turns that open with each script's most repeated two words; new must be lower

Pairs mode, DIR holds exactly three folders, one per material, each with A.md and B.md written
from the same sources, and DIR/KEY.md naming each folder with which of A and B is old and new.

Examples:
  uv run python tools/narrative_compare.py tasks/narrative-eval/old tasks/narrative-eval/new
  uv run python tools/narrative_compare.py tasks/narrative-eval/old tasks/narrative-eval/new --json
  uv run python tools/narrative_compare.py --pairs tasks/narrative-eval/pairs

Exit codes: 0 the new set beats the old on every measure, or the pairs are complete; 1 it does
not, or a pair is missing or wrong (each reason on stderr), or the linter failed on a script;
2 usage error (a folder that is missing or holds no scripts, a script that does not parse).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

from podcaster import paths, script_tells
from podcaster.script_format import ScriptError, metrics, strip_frontmatter, turns_with_lines

LINT_TIMEOUT_S = 60
MEASURES = ("tells", "slop_per_1000_words", "turn_length_cv", "top_opener_share")
PAIRS = 3


class UsageError(Exception):
    """A folder or script the tool cannot measure; exit 2."""


class LintError(Exception):
    """The vendored linter did not give a result for a script; exit 1."""


def scripts_in(folder: Path) -> list[Path]:
    if not folder.is_dir():
        raise UsageError(f"{folder} is not a folder; pass the folder that holds the scripts")
    found = sorted(folder.glob("*.md"))
    if not found:
        raise UsageError(f"{folder} holds no scripts (*.md); write them there first")
    return found


def lint_count(path: Path) -> int:
    try:
        proc = subprocess.run(
            [sys.executable, str(paths.SLOP_CHECK), "--json", str(path)],
            capture_output=True,
            text=True,
            timeout=LINT_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired as e:
        raise LintError(f"the slop linter ran past {LINT_TIMEOUT_S}s on {path}") from e
    # The linter exits 0 clean and 1 with findings, and prints a JSON list either way; anything
    # else is a crash, which must not be read as a clean script.
    if proc.returncode not in (0, 1) or not proc.stdout.strip():
        raise LintError(f"the slop linter gave no result for {path} (exit {proc.returncode}): {proc.stderr.strip()}")
    try:
        return len(json.loads(proc.stdout))
    except json.JSONDecodeError as e:
        raise LintError(f"the slop linter gave no result for {path}: output was not JSON") from e


def measure(folder: Path) -> dict:
    """The set's measures, as defined in the module docstring."""
    files = scripts_in(folder)
    words = tells = lint = 0
    cvs, shares = [], []
    for path in files:
        text = path.read_text(encoding="utf-8")
        try:
            turns = [t for _, t in turns_with_lines(text)]
        except ScriptError as e:
            raise UsageError(f"{path} does not parse as a script: {e}; fix or remove it") from e
        if not turns:
            raise UsageError(f"{path} has no [S1] or [S2] turns; fix or remove it")
        m = metrics(turns)
        words += sum(len(t.text.split()) for t in turns)
        tells += len(script_tells.find(text))
        lint += lint_count(path)
        cvs.append(m["turn_length_cv"])
        shares.append(m["top_opener"]["count"] / len(turns))
    return {
        "scripts": len(files),
        "words": words,
        "tells": tells,
        "slop_per_1000_words": round(lint * 1000 / words, 2),
        "turn_length_cv": round(sum(cvs) / len(cvs), 3),
        "top_opener_share": round(sum(shares) / len(shares), 3),
    }


def failures(old: dict, new: dict) -> list[str]:
    failed = []
    if new["tells"] != 0:
        failed.append("tells")
    if not new["slop_per_1000_words"] < old["slop_per_1000_words"]:
        failed.append("slop_per_1000_words")
    if not new["turn_length_cv"] > old["turn_length_cv"]:
        failed.append("turn_length_cv")
    if not new["top_opener_share"] < old["top_opener_share"]:
        failed.append("top_opener_share")
    return failed


NEEDS = {
    "tells": "needs 0",
    "slop_per_1000_words": "needs lower than old",
    "turn_length_cv": "needs higher than old",
    "top_opener_share": "needs lower than old",
}


def compare(old_dir: Path, new_dir: Path, as_json: bool) -> int:
    old, new = measure(old_dir), measure(new_dir)
    failed = failures(old, new)
    if as_json:
        print(json.dumps({"old": old, "new": new, "failed": failed}, indent=2))
    else:
        print(f"{'measure':<22}{'old':>10}{'new':>10}")
        for key in ("scripts", "words", *MEASURES):
            print(f"{key:<22}{old[key]:>10}{new[key]:>10}")
    if failed:
        for key in failed:
            print(f"not better: {key} (old {old[key]}, new {new[key]}; {NEEDS[key]})", file=sys.stderr)
        return 1
    print("the new set beats the old on every measure", file=sys.stderr)
    return 0


def check_pairs(folder: Path) -> int:
    if not folder.is_dir():
        raise UsageError(f"{folder} is not a folder; pass the folder that holds the pair folders")
    pairs = sorted(p for p in folder.iterdir() if p.is_dir())
    problems = []
    if len(pairs) != PAIRS:
        problems.append(f"{folder} holds {len(pairs)} pair folders; it needs {PAIRS} pairs, one per material")
    key = folder / "KEY.md"
    key_text = key.read_text(encoding="utf-8") if key.is_file() else None
    if key_text is None:
        problems.append(f"no {key}; write it with one line per pair naming which of A and B is old and which is new")
    for pair in pairs:
        a, b = pair / "A.md", pair / "B.md"
        missing = [p.name for p in (a, b) if not p.is_file()]
        if missing:
            problems.append(f"{pair} lacks {', '.join(missing)}")
            continue
        sources = [strip_frontmatter(p.read_text(encoding="utf-8"))[0].get("sources") for p in (a, b)]
        if not sources[0] or sources[0] != sources[1]:
            problems.append(f"{pair}: A.md and B.md must name the same sources in their frontmatter, got {sources}")
        if key_text is not None:
            named = re.compile(rf"(?<![\w-]){re.escape(pair.name)}(?![\w-])")
            line = next((ln for ln in key_text.splitlines() if named.search(ln)), "")
            if "old" not in line or "new" not in line:
                problems.append(f"{key} has no line naming {pair.name} with which of A and B is old and new")
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        return 1
    print(f"{PAIRS} pairs in {folder}, each from the same sources; the key is {key}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="narrative_compare.py",
        description=__doc__.split("\n\n")[0],
        epilog=__doc__[__doc__.index("Examples:") :],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("old", nargs="?", type=Path, help="folder of scripts written under the old template")
    ap.add_argument("new", nargs="?", type=Path, help="folder of scripts written under the new template")
    ap.add_argument("--pairs", type=Path, metavar="DIR", help="check a folder of blind A/B pairs instead of comparing")
    ap.add_argument("--json", action="store_true", help="compare mode: one JSON object on stdout")
    ap.add_argument("--version", action="version", version=f"%(prog)s (podcaster {version('podcaster')})")
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    if args.pairs is not None and (args.old or args.new):
        ap.error("pass either OLD NEW or --pairs DIR, not both")
    if args.pairs is None and not (args.old and args.new):
        ap.error("pass the OLD and NEW script folders, or --pairs DIR")
    try:
        if args.pairs is not None:
            return check_pairs(args.pairs)
        return compare(args.old, args.new, args.json)
    except UsageError as e:
        print(f"narrative_compare: {e}", file=sys.stderr)
        return 2
    except LintError as e:
        print(f"narrative_compare: {e}; run the linter on that file by hand to see why", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
