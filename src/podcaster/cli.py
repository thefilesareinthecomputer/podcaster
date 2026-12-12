#!/usr/bin/env python3
"""podgen: a local two-host podcast generator for Apple Silicon Macs (ffmpeg for mp3).

It turns your source files into a brief: the instructions, word budget and source text for a
dialogue script whose lines start [S1] or [S2]. You or an agent write the script; podgen
checks it with gates (structure, formulaic prose, a rubric, facts against the sources) and
renders it to wav and mp3 with local voices. `podgen write` exits 5 until the script exists:
that is the normal first result, not an error.

A show is a folder holding config.toml, in/, prompts/, voices/, scripts/ and out/. Without
--show the show is $PODGEN_SHOW, else ~/podcasts/default, created on first use; make any
other with `podgen init`. Each command takes its own flags: `podgen <command> --help`.
"""

from __future__ import annotations

import argparse
import os
import platform
import sys
from importlib.metadata import version
from pathlib import Path

from podcaster import download, exits, info, pipeline, render
from podcaster.paths import PROMPT_FILES, init_plan, init_show  # noqa: F401  (part of the CLI's surface)

# Commands whose flags belong to the module that runs them. Each is handed everything after
# its name, --help included, so `podgen render --help` is render's own help, never a copy.
PASS_THROUGH = {
    "write": "print the brief, sources, word budget and target path for a script; exit 5 until it exists (reads)",
    "check": "run the four script gates on a script; no model, no lock (reads)",
    "render": "gate a script and render it to wav and mp3 (writes <show>/out)",
    "run": "find the day's script, gate it and render it in one command (writes <show>/out)",
    "download": "fetch the models the show's engines use; the only model network step (writes the HF cache)",
    "info": "show the settings in effect, where each came from, and which models are downloaded (reads)",
}

EXAMPLES = """examples:
  podgen download                                   # once, online: the show's engine models (kokoro, ~390 MB, for a new show)
  podgen render --fixture                           # once per engine: the bundled sample unlocks full scripts
  podgen write --source ~/notes/project --episode A # the brief; write the script it names
  podgen check --script <the script it named>       # the gates alone
  podgen run --source ~/notes/project --episode A   # gate and render
  podgen init ~/podcasts/history                    # a new show from the template

environment:
  PODGEN_SHOW   the show folder when --show is not given (default ~/podcasts/default)
  PODGEN_HOME   podgen's own state: the machine lock and first-render markers (default ~/.podcaster)
  PODGEN_DEBUG  set to 1 to print the traceback of an unexpected fault
  HF_HOME       the Hugging Face cache that `download` fills and renders read
"""


def list_shows(parent: Path) -> list[Path]:
    return sorted(p.parent for p in parent.glob("*/config.toml"))


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="podgen",
        description=__doc__,
        epilog=f"{EXAMPLES}\n{exits.help_table()}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--version", action="version", version=f"podgen {version('podcaster')}")
    names = [*PASS_THROUGH, "init", "shows"]
    sub = ap.add_subparsers(dest="command", metavar="{" + ",".join(names) + "}", title="commands")
    for name, help_text in PASS_THROUGH.items():
        sub.add_parser(name, help=help_text, add_help=False)
    init = sub.add_parser(
        "init",
        help="scaffold a show folder from the template; never overwrites (writes)",
        description=(
            "Create a show folder from the packaged template: config.toml, voices/voices.toml, "
            "prompts/ (rules, one persona per host, one brief per mode) and empty in/, scripts/ and out/. "
            "Existing files are never overwritten. Next, edit config.toml, the voices and the prompts "
            "to make the show your own."
        ),
        epilog=(
            "examples:\n  podgen init ~/podcasts/history\n  podgen init ~/podcasts/history --dry-run\n\n"
            "stdout: each path created, one per line, or with --dry-run `would create <path>` lines.\n\n"
            + exits.help_table("init")
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    init.add_argument("folder", type=Path, help="the show folder to create")
    init.add_argument("-n", "--dry-run", action="store_true", help="list what would be created; create nothing")
    shows = sub.add_parser(
        "shows",
        help="list show folders (folders holding config.toml) under a parent (reads)",
        description="List the show folders directly under a parent folder, one path per line.",
        epilog=(
            "examples:\n  podgen shows ~/podcasts\n  podgen shows\n\n"
            "stdout: one show folder per line; none found is exit 0 with a note on stderr.\n\n"
            + exits.help_table("shows")
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    shows.add_argument("parent", type=Path, nargs="?", default=None, help="default: the current folder")
    return ap


def unsupported_platform() -> str | None:
    """Why this computer cannot run podgen, or None when it can.

    The engines need MLX on Metal and the apple engine needs macOS voices, and the memory checks
    call macOS's own vm_stat and sysctl. A package installer cannot refuse an install by
    platform, so the refusal is here, before any command does work."""
    machine = platform.machine()
    if sys.platform == "darwin" and machine == "arm64":
        return None
    return (
        f"podgen runs only on macOS with Apple Silicon (MLX on Metal, macOS voices, vm_stat and "
        f"sysctl); this computer is {sys.platform} on {machine or 'an unknown processor'}"
    )


def dispatch(argv: list[str] | None) -> int:
    ap = build_parser()
    args, rest = ap.parse_known_args(argv)
    if not args.command:
        if rest:
            ap.error(f"unrecognized arguments: {' '.join(rest)}")
        ap.print_help(sys.stderr)
        print("\npodgen: name a command", file=sys.stderr)
        return exits.USAGE
    # After parsing, so --help and --version answer anywhere; before any command does work.
    if "-h" not in rest and "--help" not in rest:
        reason = unsupported_platform()
        if reason:
            print(f"podgen: {reason}", file=sys.stderr)
            return exits.UNSUPPORTED
    if args.command == "write":
        return pipeline.main(rest + ["--write-only"], prog="podgen write")
    if args.command == "run":
        return pipeline.main(rest, prog="podgen run")
    if args.command == "render":
        return render.main(rest)
    if args.command == "check":
        return render.check_main(rest)
    if args.command == "download":
        return download.main(rest)
    if args.command == "info":
        return info.main(rest)
    if rest:
        ap.error(f"unrecognized arguments: {' '.join(rest)}")
    if args.command == "init":
        return init(args.folder.expanduser(), args.dry_run)
    return shows(args.parent.expanduser() if args.parent else Path.cwd())


def init(folder: Path, dry_run: bool) -> int:
    if dry_run:
        plan = init_plan(folder)
        for rel in plan:
            print(f"would create {folder / rel}")
        if not plan:
            print(f"init: {folder} already has every template file; nothing to create", file=sys.stderr)
        return exits.OK
    made = init_show(folder)
    missing = [m.removeprefix("MISSING ") for m in made if m.startswith("MISSING ")]
    for rel in made:
        if not rel.startswith("MISSING "):
            print(folder / rel)
    if missing:
        for rel in missing:
            print(f"init: {folder / rel} is missing and the template has none to copy", file=sys.stderr)
        return exits.BAD_INPUT
    if not made:
        print(f"init: {folder} already has every template file; nothing created", file=sys.stderr)
    return exits.OK


def shows(parent: Path) -> int:
    if not parent.is_dir():
        print(f"podgen shows: error: {parent} is not a folder; name the folder that holds your shows", file=sys.stderr)
        return exits.USAGE
    found = list_shows(parent)
    for show in found:
        print(show)
    if not found:
        print(f"shows: no show folders under {parent}; make one with podgen init {parent}/<name>", file=sys.stderr)
    return exits.OK


def main(argv: list[str] | None = None) -> int:
    """Run one command, turning the failures nobody planned for into a named exit code."""
    try:
        return dispatch(argv)
    except KeyboardInterrupt:
        print("podgen: interrupted", file=sys.stderr)
        return exits.INTERRUPTED
    except BrokenPipeError:
        # The reader of stdout went away (podgen ... | head). Say nothing more on stdout.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return exits.PIPE
    except PermissionError as e:
        where = e.filename or "a path"
        print(
            f"podgen: permission denied on {where} ({e.strerror or e}); a sandbox or file permissions "
            "refused it. Grant access, or point --show, --out or PODGEN_HOME at a folder this run may use",
            file=sys.stderr,
        )
        return exits.DENIED
    except Exception as e:  # noqa: BLE001 - the last line of defense: named, coded, traceback on request
        if os.environ.get("PODGEN_DEBUG"):
            raise
        print(
            f"podgen: unexpected error: {type(e).__name__}: {e}. Nothing after this point ran. "
            "Set PODGEN_DEBUG=1 for the traceback, and report it",
            file=sys.stderr,
        )
        return exits.FAULT


if __name__ == "__main__":
    sys.exit(main())
