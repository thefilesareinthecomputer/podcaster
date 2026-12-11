#!/usr/bin/env python3
"""Release versioning: every pull request into main ships as a release with a higher version.

    python3 .github/scripts/version_bump.py check BASE_PYPROJECT HEAD_PYPROJECT
    python3 .github/scripts/version_bump.py show PYPROJECT

`check` passes when the head's [project] version is higher than the base's. `show` prints
the version, which the release job turns into the tag v<version>.

Versions are plain MAJOR.MINOR.PATCH. Raise one with `uv version --bump patch` (or minor,
major), which updates pyproject.toml and uv.lock together.

Exit codes: 0 ok, 1 the version was not raised, 2 a file is unreadable or a version is not
MAJOR.MINOR.PATCH.
"""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from pathlib import Path

VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


class BadInput(ValueError):
    """A pyproject.toml that cannot be read, or a version outside MAJOR.MINOR.PATCH."""


def read_version(pyproject: Path) -> tuple[int, int, int]:
    try:
        with open(pyproject, "rb") as fh:
            raw = tomllib.load(fh)["project"]["version"]
    except (OSError, tomllib.TOMLDecodeError, KeyError) as e:
        raise BadInput(f"{pyproject}: no readable [project] version ({type(e).__name__}: {e})") from e
    m = VERSION.match(str(raw))
    if not m:
        raise BadInput(f"{pyproject}: version {raw!r} is not MAJOR.MINOR.PATCH")
    return int(m[1]), int(m[2]), int(m[3])


def dotted(v: tuple[int, int, int]) -> str:
    return ".".join(map(str, v))


def check(base: Path, head: Path) -> tuple[bool, str]:
    old, new = read_version(base), read_version(head)
    if new > old:
        return True, f"version {dotted(old)} -> {dotted(new)}"
    return False, (
        f"version is {dotted(new)} and main is at {dotted(old)}; every pull request into main is a "
        "release, so raise it: uv version --bump patch (or minor, major), then commit "
        "pyproject.toml and uv.lock"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    c = sub.add_parser("check", help="pass when the head version is higher than the base version")
    c.add_argument("base", type=Path)
    c.add_argument("head", type=Path)
    s = sub.add_parser("show", help="print the version")
    s.add_argument("pyproject", type=Path)
    args = ap.parse_args(argv)
    try:
        if args.command == "show":
            print(dotted(read_version(args.pyproject)))
            return 0
        ok, message = check(args.base, args.head)
    except BadInput as e:
        print(f"version_bump: {e}", file=sys.stderr)
        return 2
    print(message, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
