#!/usr/bin/env python3
"""Gate a two-host [S1]/[S2] script and render it to wav and mp3 in the show's out/ folder.

Six checks run first: structure, slop, rubric and grounding on the script, then free memory
and fixture-first for the engine (an engine renders only the bundled sample, --fixture, until
it has finished one render on this machine). mp3 needs ffmpeg on PATH; without it the wav is
the deliverable. Models load from the local cache: fetch them once with `podgen download`.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import tomllib
import wave
from dataclasses import dataclass, field
from pathlib import Path

from podcaster import engines, exits, grounding_check, guard, modes, paths, script_rubric, script_tells
from podcaster.script_format import (
    ScriptError,
    gap_plan,
    metrics,
    outline,
    outline_errors,
    questions_errors,
    outline_weights,
    parse_script,
    section_starts,
    sections,
    sources_from_meta,
    strip_frontmatter,
    structure_check,
    word_count,
)

DATED = re.compile(r"^\d{4}-\d{2}-\d{2}-")  # script stems that already carry their date

# Config values naming a file the show owns. Each resolves against the config's own folder,
# so a show names its own prompts and voices without absolute paths. The fixture and the
# slop linter are not config keys at all: they ship in the package (see paths.py).
PATH_KEYS = (
    ("writer", "rules"),
    ("writer", "s1"),
    ("writer", "s2"),
)


class ConfigError(ValueError):
    """A show's config.toml or voices.toml that cannot be used. The message names the file and the fix."""


# The config keys each command reads without a fallback, checked right after loading so a
# missing one is "bad config" naming the key, never a KeyError deep inside a run.
REQUIRED = {
    "check": (("mode", "default"),),
    "render": (
        ("mode", "default"),
        ("render", "engine_default"),
        ("render", "sample_rate"),
        ("render", "mp3_bitrate"),
        ("episode", "words_per_minute"),
        ("hosts", "s1"),
        ("hosts", "s2"),
    ),
    "write": (("mode", "default"), ("episode", "default")),
}


def open_config(config: Path | None, show: Path | None, command: str) -> dict | int:
    """Load the show's config and check the keys `command` needs. Returns the config, or the
    exit code after printing why: 14 for a path the run may not read, else 1 with the fix."""
    try:
        path = config.expanduser() if config else paths.show_config(show)
        cfg = load_config(path)
        missing = [f"[{t}] {k}" for t, k in REQUIRED.get(command, ()) if k not in cfg.get(t, {})]
        if missing:
            raise ConfigError(
                f"{path} has no {', '.join(missing)}; the template's config.toml shows each "
                "(see it with podgen init <a scratch folder>)"
            )
        return cfg
    except PermissionError as e:
        print(f"podgen: permission denied reading {e.filename} (a sandbox or file permissions refused it)", file=sys.stderr)
        return exits.DENIED
    except FileNotFoundError as e:
        print(
            f"bad config: no config at {e.filename}; make the show with podgen init {Path(e.filename).parent}",
            file=sys.stderr,
        )
        return exits.BAD_INPUT
    except (KeyError, OSError, ConfigError) as e:
        print(f"bad config: {e.args[0] if e.args else e}", file=sys.stderr)
        return exits.BAD_INPUT


def confined(value: str, key: str, *roots: Path) -> str:
    """Resolve `value` and refuse it unless it lands under one of `roots`. First root joins.

    `Path("/a") / "/etc/passwd"` is `/etc/passwd`: pathlib drops the left operand when the
    right is absolute, so a plain join silently honors whatever a config names. That matters
    because --show and --config exist so a config can arrive with a show folder the user did
    not write.

    Absolute and `..` are allowed as spellings; where they land is what decides. A show's own
    assets are confined to the show root. Sources are confined to the show root or home,
    since notes live anywhere under home; see readable_sources().
    """
    candidate = Path(value).expanduser()
    resolved = (candidate if candidate.is_absolute() else roots[0] / candidate).resolve()
    if not any(resolved.is_relative_to(r.resolve()) for r in roots):
        where = " or ".join(str(r) for r in roots)
        raise KeyError(f"{key} = {value!r} resolves to {resolved}, outside {where}")
    return str(resolved)


def load_config(path: Path) -> dict:
    """Load a show's config. Relative paths in it resolve against the config's own folder.

    That folder is the show root: where in/, scripts/, out/, prompts/ and voices/ live. It is
    stored under `_root`, and every later path lookup goes through it. Without --show or
    --config the show is $PODGEN_SHOW or ~/podcasts/default; see paths.py.

    Every path key is confined to the root it belongs to, so a config cannot name a file
    outside its own folder. See confined().
    """
    path = Path(path).expanduser().resolve()
    with open(path, "rb") as fh:
        try:
            cfg = tomllib.load(fh)
        except tomllib.TOMLDecodeError as e:
            raise ConfigError(f"{path} is not valid TOML: {e}") from e
    root = path.parent
    # Both tables are read and given defaults below, so a key written as a plain value instead of a
    # table is refused here with what to write, not left to fail as a traceback.
    for table in ("render", "rubric"):
        if table in cfg and not isinstance(cfg[table], dict):
            raise ConfigError(f"{path}: [{table}] must be a table of settings, got {cfg[table]!r}; write it as a [{table}] section")
    # A show's own files stay inside the show. Allowing all of home would let a show someone
    # else assembled name ~/.ssh/... as a prompt file and put it into the writer's brief.
    for table, key in PATH_KEYS:
        if table in cfg and key in cfg[table]:
            cfg[table][key] = confined(cfg[table][key], f"{table}.{key}", root)
    for name, mode_cfg in cfg.get("modes", {}).items():
        if "brief" in mode_cfg:
            mode_cfg["brief"] = confined(mode_cfg["brief"], f"modes.{name}.brief", root)
    for key, model_id in cfg.get("render", {}).items():
        if key.endswith("_model") and not str(model_id).startswith(guard.MODEL_NAMESPACE):
            raise KeyError(
                f"render.{key} = {model_id!r}: only {guard.MODEL_NAMESPACE}* models are pulled; "
                "changing that is an ask-first decision in AGENTS.md"
            )
    render_cfg = cfg.setdefault("render", {})
    lufs = render_cfg.setdefault("loudness_lufs", DEFAULT_LOUDNESS_LUFS)
    # Integrated loudness in LUFS: podcasts sit near -16, broadcast near -23. Outside -70 to -5
    # the value is a typo, not a choice, and ffmpeg's loudnorm refuses most of that range anyway.
    if isinstance(lufs, bool) or not isinstance(lufs, (int, float)) or not -70 <= lufs <= -5:
        raise ConfigError(f"{path}: [render] loudness_lufs must be a number from -70 to -5 (podcasts use -16), got {lufs!r}")
    # ffmpeg's -b:a, and part of a command podgen prints for a person or an agent to run, so
    # only the plain form "<digits>k" is accepted.
    bitrate = render_cfg.get("mp3_bitrate", "96k")
    if not isinstance(bitrate, str) or not re.fullmatch(r"\d{2,3}k", bitrate):
        raise ConfigError(f'{path}: [render] mp3_bitrate must be a rate like "96k" or "128k", got {bitrate!r}')
    # Which pronouns mean the listener in the rubric's address axis: a show's fact, so it lives
    # in the show's config, as whole lowercase words. Empty means the axis checks nothing.
    rubric_cfg = cfg.setdefault("rubric", {})
    pronouns = rubric_cfg.setdefault("listener_pronouns", [])
    if not isinstance(pronouns, list) or not all(isinstance(p, str) and re.fullmatch(r"[A-Za-z']+", p) for p in pronouns):
        raise ConfigError(
            f'{path}: [rubric] listener_pronouns must be a list of single words like ["they", "them", "their"], got {pronouns!r}'
        )
    rubric_cfg["listener_pronouns"] = [p.lower() for p in pronouns]
    try:
        # Merged over the defaults here, once, so a bad weight is a config error for every
        # command and no later step has to find it.
        cfg["outline"] = outline_weights(cfg)
    except ValueError as e:
        raise ConfigError(f"{path}: {e}") from e
    cfg["voices"] = load_voice_pool(root / "voices" / "voices.toml")
    for name, host in cfg.get("hosts", {}).items():
        if "voice" in host:
            if host["voice"] not in cfg["voices"]:
                raise KeyError(
                    f"hosts.{name}.voice = {host['voice']!r} is not in voices/voices.toml; "
                    f"known: {', '.join(cfg['voices']) or 'none'}"
                )
            # The pool entry supplies every per-engine key; anything the host sets itself wins.
            merged = dict(cfg["voices"][host["voice"]])
            merged.pop("description", None)
            merged.update(host)
            host.clear()
            host.update(merged)
        if "higgs_ref_audio" in host:
            host["higgs_ref_audio"] = confined(
                host["higgs_ref_audio"], f"hosts.{name}.higgs_ref_audio", root
            )
    cfg["_root"] = str(root)
    return cfg


def resolve_source_paths(meta: dict, root: Path, key: str = "sources") -> list[Path]:
    """The script's `sources` (or, with `key`, `context`) frontmatter as paths this machine can open.

    Three spellings, all valid, because a script does not always stay where it was written:

    - `~/notes/a.md` expands to this user's home. This is the portable one, and it is what
      pipeline.py writes for anything under home: the same person on two Macs has two
      usernames, so a raw `/Users/<name>/...` is a path only one of the two can open.
    - an absolute path is used as given, for a source that lives outside home.
    - anything else resolves against the show root, which is what a committed script wants:
      a fixture naming `/Users/<name>/...` fails the grounding gate on any other machine,
      even with the source file sitting next to it.
    """
    resolved = []
    for p in sources_from_meta(meta, key):
        p = p.expanduser()
        resolved.append((p if p.is_absolute() else root / p).resolve())
    return resolved


def readable_sources(meta: dict, root: Path) -> tuple[list[Path], list[Path]]:
    """Split a script's sources and context into the ones this run will open and the ones it refuses.

    Sources are confined to the show root or to home, which is where every real source lives
    on these machines. Anything else is named and skipped rather than opened. The confinement
    exists because the `manual` writer's frontmatter is written by whoever answered a write
    instruction that quotes the source material verbatim, so a `sources:` line does not by
    itself mean the user chose that path.
    """
    allowed_roots = [root.resolve(), Path.home().resolve()]
    ok: list[Path] = []
    refused: list[Path] = []
    for p in [*resolve_source_paths(meta, root), *resolve_source_paths(meta, root, "context")]:
        (ok if any(p.is_relative_to(a) for a in allowed_roots) else refused).append(p)
    return ok, refused


def load_voice_pool(path: Path) -> dict[str, dict]:
    """voices/voices.toml: one table per voice id with a description and per-engine keys.

    Clip paths inside it are relative to voices/, so a pool entry moves with the folder.
    A show with no pool file is fine: hosts then name their per-engine voice ids directly.
    """
    if not path.exists():
        return {}
    with open(path, "rb") as fh:
        try:
            pool = tomllib.load(fh)
        except tomllib.TOMLDecodeError as e:
            raise ConfigError(f"{path} is not valid TOML: {e}") from e
    for entry in pool.values():
        if "higgs_ref_audio" in entry:
            entry["higgs_ref_audio"] = str(Path("voices") / entry["higgs_ref_audio"])
    return pool


def stitch(turn_wavs: list[Path], out_wav: Path, gap_ms: int | list[int]) -> float:
    """Concatenate mono 16-bit wavs with silence between turns. Returns audio seconds.

    `gap_ms` is either one figure for every boundary or one per boundary, which is what
    `script_format.gap_plan()` produces: shorter after a question, longer at a section or a
    closing turn.

    Every turn is validated from its header first, so a mismatch raises before the output file
    is opened and leaves nothing partial on disk. Frames are then streamed a second at a time,
    so peak memory holds one chunk rather than the whole episode. Buffering the whole episode
    has locked a 16GB machine; the streaming body is not an optimization to trade away.
    """
    rate = None
    frame_counts = []
    for p in turn_wavs:
        with wave.open(str(p), "rb") as wf:
            if rate is None:
                rate = wf.getframerate()
            elif wf.getframerate() != rate:
                raise RuntimeError(f"sample rate mismatch in {p.name}: {wf.getframerate()} vs {rate}")
            if wf.getnchannels() != 1 or wf.getsampwidth() != 2:
                raise RuntimeError(f"{p.name} is not 16-bit mono")
            frame_counts.append(wf.getnframes())
    assert rate is not None
    boundaries = len(turn_wavs) - 1
    plan = [gap_ms] * boundaries if isinstance(gap_ms, int) else list(gap_ms)
    if len(plan) != boundaries:
        raise RuntimeError(f"gap plan has {len(plan)} entries for {len(turn_wavs)} turns")
    gap_frames = [int(rate * ms / 1000) for ms in plan]
    with wave.open(str(out_wav), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        for i, p in enumerate(turn_wavs):
            if i:
                out.writeframes(b"\x00\x00" * gap_frames[i - 1])
            with wave.open(str(p), "rb") as wf:
                while True:
                    chunk = wf.readframes(rate)
                    if not chunk:
                        break
                    out.writeframes(chunk)
                    del chunk
    return (sum(frame_counts) + sum(gap_frames)) / rate


GIB = 1024**3
VM_STAT_FREE_KEYS = ("Pages free", "Pages inactive", "Pages speculative")


def parse_vm_stat(text: str) -> int:
    """Return reclaimable free bytes from `vm_stat` output: free, inactive and speculative pages."""
    page_size = None
    first = text.splitlines()[0] if text else ""
    if "page size of" in first:
        page_size = int(first.split("page size of")[1].split("bytes")[0].strip())
    if page_size is None:
        raise RuntimeError("vm_stat output has no page size in its header line")
    pages = guard.vm_stat_pages(text)
    return sum(pages.get(key, 0) for key in VM_STAT_FREE_KEYS) * page_size


def free_memory_bytes() -> int:
    """Free memory right now, measured with `vm_stat`."""
    return parse_vm_stat(guard.run_vm_stat())


def estimate_render_bytes(
    spec: engines.EngineSpec | list[engines.EngineSpec],
    words: int,
    sample_rate: int,
    words_per_minute: int,
    headroom_gb: float,
) -> dict[str, int]:
    """Estimated peak bytes for one render: engine residency, audio buffers, headroom.

    `spec` is one engine or every engine this render loads. A per-host engine override holds
    both models at once, so their resident terms add; asking only for the named engine is how
    a two-engine render ends up swapping.

    stitch() streams each turn to disk a second at a time, so the audio term is a small
    constant, two one-second chunks (the read chunk and the gap, which is at most that), and
    does not grow with episode length. `words` and `words_per_minute` stay in the signature
    for future per-engine terms.
    """
    specs = [spec] if isinstance(spec, engines.EngineSpec) else list(spec)
    resident = int(sum(s.resident_gb for s in specs) * GIB)
    audio = sample_rate * 2 * 2
    headroom = int(headroom_gb * GIB)
    return {"resident": resident, "audio": audio, "headroom": headroom, "total": resident + audio + headroom}


def _gb(n: int) -> str:
    return f"{n / GIB:.1f}GB"


def preflight(
    spec: engines.EngineSpec | list[engines.EngineSpec], words: int, cfg: dict
) -> tuple[bool, str]:
    """Compare free memory against the estimated need for this render. Return (ok, report)."""
    specs = [spec] if isinstance(spec, engines.EngineSpec) else list(spec)
    rcfg = cfg["render"]
    need = estimate_render_bytes(
        specs,
        words,
        rcfg["sample_rate"],
        cfg["episode"]["words_per_minute"],
        rcfg.get("preflight_headroom_gb", 1.0),
    )
    free = free_memory_bytes()
    ok = free >= need["total"]
    named = " + ".join(s.name for s in specs)
    parts = f"{_gb(need['resident'])} {named} resident + {_gb(need['audio'])} audio + {_gb(need['headroom'])} headroom"
    report = (
        f"memory preflight: needs about {_gb(need['total'])} ({parts}); "
        f"{_gb(free)} free measured"
    )
    if not ok:
        report += "\nnot enough free memory for this render; close other apps or pick a lighter engine"
    return ok, report


FIRST_RENDER_DIR = paths.FIRST_RENDER_DIR
FIXTURE = paths.FIXTURE


def first_render_marker(engine_name: str, marker_dir: Path = FIRST_RENDER_DIR) -> Path:
    """Where this engine's proof of a completed render lives. One file per engine, per machine."""
    return marker_dir / engine_name


def is_fixture(script: Path) -> bool:
    """True when `script` is the packaged fixture, whatever path spelling was used."""
    return script.resolve() == FIXTURE.resolve()


def fixture_gate(
    script: Path,
    engine_name: str,
    override: bool,
    marker_dir: Path = FIRST_RENDER_DIR,
) -> tuple[bool, str]:
    """Hold a full-length script back until this engine has finished one render. Return (ok, report).

    The fixture always passes, and so does any script once the engine has a marker. A first
    full-length render on an unproven engine is the case that has locked a machine before,
    which is why the marker is per engine rather than per machine.
    """
    if is_fixture(script):
        return True, "fixture-first gate: this is the fixture script, always allowed"
    marker = first_render_marker(engine_name, marker_dir)
    if marker.exists():
        return True, f"fixture-first gate: {engine_name} has a recorded render at {marker}"
    if override:
        return True, f"fixture-first gate: bypassed with --first-render-ok, no marker at {marker}"
    report = (
        f"fixture-first gate: no successful render recorded for {engine_name}; "
        f"no marker at {marker}\n"
        f"a first full-length render on an unproven engine can exhaust memory and lock the machine\n"
        f"render the fixture first: podgen render --fixture --engine {engine_name}\n"
        f"or pass --first-render-ok to take the risk deliberately"
    )
    return False, report


SLOP_CHECK = paths.SLOP_CHECK
SLOP_TIMEOUT_S = 60  # a long script lints in under a second; past this the linter is stuck
HARD_CATEGORIES = {"symbol", "filler", "sycophancy", "meta", "hedge", "emoji", "tell"}
CADENCE_WORDS_PER_HIT = 400  # more than one antithesis per 400 words fails


def slop_gate(script: Path, words: int, checker: Path = SLOP_CHECK) -> tuple[bool, str]:
    """Run the slop linter and the dialogue tells check. Return (ok, report). Hard categories and cadence density fail; handwave only warns.

    A missing linter is a supported state, not an error: the gate skips with a message and the
    render continues. The linter ships vendored in the package at vendor/slop_check.py. It is
    not configurable: a show's config could otherwise name a Python file for the gate to run.
    """
    if not checker.exists():
        return True, (
            f"slop gate skipped: no linter at {checker}; "
            "the render proceeds without the mechanical slop check"
        )
    try:
        # The script text may come from any writer, and a pathological line could make the
        # linter's regexes run for a very long time while this run holds the machine lock.
        proc = subprocess.run(
            [sys.executable, str(checker), "--json", str(script)],
            capture_output=True,
            text=True,
            timeout=SLOP_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return False, f"slop gate: the linter ran past {SLOP_TIMEOUT_S}s on this script; treating it as a failure"
    try:
        findings = json.loads(proc.stdout or "[]")
    except json.JSONDecodeError:
        return False, f"slop gate: could not parse linter output\n{proc.stdout}{proc.stderr}"
    # The dialogue tells the rules ban by name and the vendored linter, which is never edited
    # here, does not know: script_tells.py, counted as hard findings.
    findings += script_tells.find(script.read_text(encoding="utf-8"))
    hard = [f for f in findings if f.get("category") in HARD_CATEGORIES]
    cadence = [f for f in findings if f.get("category") == "cadence"]
    other = [f for f in findings if f not in hard and f not in cadence]
    cadence_limit = max(2, words // CADENCE_WORDS_PER_HIT)
    lines = [f"slop gate: {len(findings)} finding(s); cadence {len(cadence)} (limit {cadence_limit}), hard {len(hard)}, warn {len(other)}"]
    for f in hard + cadence + other:
        lines.append(f"  {f.get('line')}:{f.get('col')} [{f.get('category')}] {f.get('matched')!r} {f.get('message')}")
    ok = not hard and len(cadence) <= cadence_limit
    return ok, "\n".join(lines)


DEFAULT_LOUDNESS_LUFS = -16


def normalize_loudness(wav: Path, target_lufs: float) -> str | None:
    """Normalize `wav` in place to `target_lufs` with ffmpeg's loudnorm, at its own sample rate.

    Returns None once normalized, or why it was skipped; a skip leaves the wav at its rendered
    level, which is still a complete episode.
    """
    if shutil.which("ffmpeg") is None:
        return "skipped: ffmpeg is not on PATH; brew install ffmpeg"
    with wave.open(str(wav), "rb") as wf:
        rate = wf.getframerate()
    out = wav.with_name(f"{wav.stem}.loudnorm.wav")
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav),
             "-af", f"loudnorm=I={target_lufs:g}:TP=-1.5:LRA=11", "-ar", str(rate), str(out)],
            check=True,
            timeout=600,
        )
    except subprocess.CalledProcessError as e:
        out.unlink(missing_ok=True)
        return f"skipped: ffmpeg loudnorm exited {e.returncode}; the wav is left at its rendered level"
    except subprocess.TimeoutExpired:
        out.unlink(missing_ok=True)
        return "skipped: ffmpeg loudnorm ran past its time limit; the wav is left at its rendered level"
    os.replace(out, wav)
    return None


def to_mp3(wav: Path, mp3: Path, bitrate: str) -> Path | None:
    """Encode `wav` to mp3. Without ffmpeg the wav is the deliverable, which the README documents."""
    if shutil.which("ffmpeg") is None:
        print("mp3 skipped: ffmpeg is not on PATH, so the wav is the deliverable; brew install ffmpeg", file=sys.stderr)
        return None
    # An hour of audio encodes in well under a minute; past ten the encoder is stuck.
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-b:a", bitrate, str(mp3)], check=True, timeout=600)
    return mp3


EXAMPLES = """examples:
  podgen render --fixture --engine kokoro          # an engine's first render
  podgen render --script ~/podcasts/default/scripts/2026-09-17-A.md
  podgen render --script ~/podcasts/default/scripts/2026-09-17-A.md --dry-run

stdout is the JSON render log (with --dry-run, the JSON plan); progress and gate reports go
to stderr. A render never reaches the network: models come from `podgen download`.
"""

SCRIPT_HELP = "path to the script, absolute or relative to the current folder (podgen write prints it)"
MODE_HELP = (
    "the mode whose rubric and grounding gate apply, overriding the script's frontmatter "
    f"(default: the frontmatter, then config.toml [mode] default). {modes.help_text()}"
)

ALLOW_FLAGS = {
    "structure": "--allow-structure-fail",
    "slop": "--allow-slop",
    "rubric": "--allow-rubric-fail",
    "grounding": "--allow-ungrounded",
}
GATE_EXITS = {
    "structure": exits.STRUCTURE,
    "slop": exits.SLOP,
    "rubric": exits.RUBRIC,
    "grounding": exits.GROUNDING,
}


def add_script_choice(ap: argparse.ArgumentParser, fixture_help: str) -> None:
    """--script or --fixture, exactly one, shared by render and check."""
    which = ap.add_mutually_exclusive_group(required=True)
    which.add_argument("--script", type=Path, help=SCRIPT_HELP)
    which.add_argument("--fixture", action="store_true", help=fixture_help)


def add_show_choice(ap: argparse.ArgumentParser) -> None:
    ap.add_argument(
        "--show",
        default=None,
        type=Path,
        help="show folder holding config.toml, prompts/, voices/, scripts/ and out/ (default: $PODGEN_SHOW, else ~/podcasts/default)",
    )
    ap.add_argument("--config", default=None, type=Path, help="config file (default <show>/config.toml)")


def build_parser(prog: str = "podgen render") -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog=prog,
        description=__doc__,
        epilog=f"{EXAMPLES}\n{exits.help_table('render')}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    add_script_choice(
        ap,
        "render the six-turn sample script bundled with podgen; the only script an engine renders until its first render succeeds",
    )
    ap.add_argument(
        "--engine",
        default=None,
        choices=list(engines.ENGINES),
        help="default: config.toml [render] engine_default, or a host's own engine",
    )
    add_show_choice(ap)
    ap.add_argument("--out", default=None, type=Path, help="output directory (default <show>/out)")
    ap.add_argument("--copy-to", default=None, type=Path, help="also copy the mp3 (or wav) and its script here")
    ap.add_argument("--keep-turns", action="store_true", help="keep per-turn wavs")
    ap.add_argument("--name", default=None, help="override the output stem (default: date-script-engine-voices-HHMM)")
    ap.add_argument("--allow-slop", action="store_true", help="render even if the slop gate fails, for a verbatim quote (the bypass is recorded in the log)")
    ap.add_argument("--mode", default=None, choices=modes.names(), help=MODE_HELP)
    ap.add_argument(
        "--allow-rubric-fail",
        action="store_true",
        help="render even if the rubric gate fails (the bypass is recorded in the log)",
    )
    ap.add_argument(
        "--allow-ungrounded",
        action="store_true",
        help="render even if the grounding gate fails (the bypass is recorded in the log)",
    )
    ap.add_argument(
        "--first-render-ok",
        action="store_true",
        help="allow a non-fixture script on an engine that has no successful render recorded yet",
    )
    ap.add_argument(
        "--allow-structure-fail",
        action="store_true",
        help="render even if the structure gate fails (the bypass is recorded in the log)",
    )
    ap.add_argument(
        "-n",
        "--dry-run",
        action="store_true",
        help="run every gate and the memory preflight, print the planned files as JSON, render nothing; loads no model and takes no lock",
    )
    ap.add_argument("--json", action="store_true", help="accepted for symmetry: stdout is always JSON")
    return ap


def main(argv: list[str] | None = None) -> int:
    """The render, wrapped in the machine lock: one model-loading process at a time.

    Arguments are parsed before the lock, so --help and a usage error never touch it. A dry
    run loads no model, so it takes no lock either."""
    args = build_parser().parse_args(argv)
    if args.dry_run:
        return render_args(args)
    try:
        with guard.single_instance():
            return render_args(args)
    except guard.Busy as e:
        print(f"render: {e}", file=sys.stderr)
        return exits.BUSY
    except guard.Denied as e:
        print(f"render: {e}", file=sys.stderr)
        return exits.DENIED


def run(argv: list[str] | None = None) -> int:
    """The render with the machine lock already held by the caller, the pipeline."""
    return render_args(build_parser().parse_args(argv))


@dataclass
class Gated:
    """One script read and gated. `code` is 0 when every gate passed or was bypassed."""

    code: int
    script_bytes: bytes
    text: str
    meta: dict
    turns: list
    mode_name: str
    sources: list[Path]
    context: list[Path] = field(default_factory=list)
    results: dict[str, str] = field(default_factory=dict)
    reports: dict[str, list[str]] = field(default_factory=dict)
    metrics: dict = field(default_factory=dict)


def metrics_line(m: dict) -> str:
    """One stderr line of the script measures, for render and plain check alike."""
    opener = m["top_opener"]
    return (
        f"metrics: distinct2 {m['distinct_2']:.2f}, mattr {m['mattr_50']:.2f}, "
        f"turn words mean {m['turn_words_mean']:.0f} max {m['turn_words_max']}, "
        f"turn length cv {m['turn_length_cv']:.2f}, top opener {opener['text']!r} x{opener['count']}, "
        f"contrasts {m['contrast_count']}, "
        f"questions {m['question_share']:.0%}, S1 share {m['turn_share'].get('S1', 0):.0%}"
    )


def sections_line(planned: list[dict]) -> str:
    """One stderr line: each planned question's size and its share of the words against its plan."""
    if not planned:
        return "sections: no outline"
    parts = [
        f"q{i} {s['size']} {s['share']:.0%} of words (planned {s['planned_share']:.0%})"
        if s["marked"]
        else f"q{i} {s['size']} not marked"
        for i, s in enumerate(planned, start=1)
    ]
    return "sections: " + "; ".join(parts)


@dataclass
class Grounding:
    """One grounding gate's outcome: its report, whether it failed or was skipped, and coverage."""

    report: list[str] = field(default_factory=list)
    failed: bool = False
    skipped: str | None = None
    coverage: list[dict] | None = None
    coverage_reason: str | None = None


def grounding_gate(
    text: str,
    meta: dict,
    root: Path,
    cfg: dict,
    strategy: str,
    mode_name: str,
    sources: list[Path],
    context: list[Path],
) -> Grounding | int:
    """The grounding gate, printing its report to stderr. Returns exit 10 for a strategy not built.

    The mode's strategy decides whether the script's claims are checked at all; the gate never
    tests a mode name. The sources come from the script's own frontmatter, so a saved script is
    checked against the same files it was written from. Coverage is measured only where the
    gate reads the sources, so no mode opens a file it would not open anyway.
    """
    result = Grounding()
    checker = modes.grounding.checker(strategy)
    # Only paths under the show or home are probed at all, so no mode says whether a path
    # outside them exists.
    allowed, refused = readable_sources(meta, root)
    missing = [s for s in allowed if not s.exists()]
    if checker is None:
        result.skipped = f"skipped (mode {mode_name})"
        result.coverage_reason = f"mode {mode_name} does not read its sources"
        # A source this mode does not read is worth saying out loud, and nothing more.
        for source in refused:
            print(
                f"sources: {source} is outside the show and home; not opened or checked (mode {mode_name})",
                file=sys.stderr,
            )
        for source in missing:
            print(f"sources: {source} not found (not needed for mode {mode_name})", file=sys.stderr)
        return result
    refusal = None
    # Only a grounded mode opens these files, so the confinement lives here rather than at
    # resolution: a mode that never reads a source has no business refusing one.
    if refused:
        refusal = (
            f"grounding gate: mode {mode_name} will not open {refused[0]}; "
            "a source must sit under the show root or under home"
        )
    elif not sources:
        refusal = f"grounding gate: mode {mode_name} needs sources: in the script's frontmatter and none are listed"
    elif missing:
        refusal = (
            f"grounding gate: mode {mode_name} needs every listed source and context file; "
            f"{missing[0]} is not there"
        )
    else:
        # Imported here, not at module scope: pipeline.py imports this module, so the
        # dependency only runs one way at import time.
        from podcaster import sources as source_readers
        from podcaster.pipeline import SourceError, build_writer_input, marker_labels

        try:
            # The same cap the write step used. Without it the gate scores the script against
            # material the writer never saw, so a claim that happens to appear in the cut-away
            # part passes: the fail-open direction for a gate.
            writer_input = build_writer_input(
                [*sources, *context],
                max_words=int(cfg.get("sources", {}).get("max_words", source_readers.DEFAULT_MAX_WORDS)),
            )
            findings = checker(text, writer_input)
        except NotImplementedError as e:
            # A strategy named by a mode but not built: the mode cannot run at all.
            print(f"grounding gate: {e}", file=sys.stderr)
            return exits.MODE
        except (SourceError, OSError) as e:
            refusal = f"grounding gate: {e}"
        else:
            # Coverage is about the sources, not the background, keyed by the labels their markers carry.
            labels = marker_labels([*sources, *context])[: len(sources)]
            result.coverage = grounding_check.coverage(text, writer_input, set(labels))
            result.report = grounding_check.format_report(findings).splitlines()
            print("\n".join(result.report), file=sys.stderr)
            if findings:
                refusal = "grounding gate failed"
    if refusal is not None:
        print(refusal, file=sys.stderr)
        result.report.append(refusal)
        result.failed = True
        if result.coverage is None:
            result.coverage_reason = refusal
    return result


def run_gates(script: Path, cfg: dict, mode_override: str | None, allow: dict[str, bool]) -> Gated | int:
    """Read `script` and run the four script gates, printing each report to stderr.

    Returns Gated, or an exit code when the script cannot be gated at all: 1 for a script
    that does not read or parse, 10 for a mode that cannot run. Every gate runs even after one
    fails, so one call reports everything wrong; `code` is the exit code of the first failing
    gate, in the order structure, slop, rubric, grounding. A gate in `allow` that fails is
    recorded as bypassed and does not set `code`.
    """
    try:
        # Read once: the parsed turns drive the render, the raw text drives the rubric gate, and
        # the raw bytes are saved beside the audio, so the copy is exactly what was rendered.
        script_bytes = script.read_bytes()
        text = script_bytes.decode("utf-8")
        meta, _, _ = strip_frontmatter(text)
        turns = parse_script(text)
        questions = outline(text)
    except PermissionError as e:
        print(f"podgen: permission denied reading {script} (a sandbox or file permissions refused it)", file=sys.stderr)
        return exits.DENIED
    except FileNotFoundError:
        print(f"bad script: no file at {script}; podgen write prints the path a script belongs at", file=sys.stderr)
        return exits.BAD_INPUT
    except (ScriptError, OSError, UnicodeDecodeError) as e:
        print(f"bad script: {script}: {e}", file=sys.stderr)
        return exits.BAD_INPUT

    # The mode comes from the script itself, never from the pipeline's memory, so a saved
    # script gates the same way whoever renders it. --mode overrides the frontmatter.
    mode_name = mode_override or meta.get("mode") or cfg["mode"]["default"]
    try:
        # spec(), not load(): the gates need the rubric weights, not the brief.
        mode_spec = modes.spec(mode_name)
    except modes.ModeUnavailable as e:
        print(f"mode unavailable: {e}", file=sys.stderr)
        return exits.MODE

    root = Path(cfg["_root"])
    sources = resolve_source_paths(meta, root)
    # Background the script was written with: read by the grounding gate beside the sources,
    # under the same confinement, and left out of coverage, which is about the sources.
    context = resolve_source_paths(meta, root, "context")
    failed: dict[str, list[str]] = {}

    # The structure gate: host balance, turn length, the outline, banned artifacts. Config
    # drives every threshold, and the host count comes from the script's own format, so a
    # solo format is not read as a missing second host.
    formats = cfg.get("formats", {})
    fmt_name = meta.get("format") or cfg.get("episode", {}).get("format")
    hosts_n = int(formats.get(fmt_name, {}).get("hosts", 2)) if formats else 2
    structural = structure_check(turns, questions, dict(cfg.get("gate", {}), hosts=hosts_n))
    # A size nobody defined has no weight, so the plan it belongs to cannot be divided.
    structural += outline_errors(text)
    # A script written from the user's own questions keeps them as its outline.
    structural += questions_errors(text)
    for line in structural:
        print(f"structure gate: {line}", file=sys.stderr)
    failed["structure"] = [f"structure gate: {line}" for line in structural]

    ok, report = slop_gate(script, word_count(turns))
    print(report, file=sys.stderr)
    failed["slop"] = [] if ok else report.splitlines()
    slop_report = report.splitlines()

    pronouns = cfg["rubric"]["listener_pronouns"]
    rubric_findings = script_rubric.check(text, mode_spec.rubric_weights, listener_pronouns=pronouns)
    address_on = bool(dict(script_rubric.DEFAULT_WEIGHTS, **mode_spec.rubric_weights).get("address", 0.0))
    rubric_report = script_rubric.format_report(rubric_findings, address_skipped=address_on and not pronouns)
    print(rubric_report, file=sys.stderr)
    failed["rubric"] = rubric_report.splitlines() if rubric_findings else []

    grounding = grounding_gate(text, meta, root, cfg, mode_spec.grounding, mode_name, sources, context)
    if isinstance(grounding, int):
        return grounding
    if grounding.skipped is None:
        failed["grounding"] = grounding.report if grounding.failed else []

    gated = Gated(0, script_bytes, text, meta, turns, mode_name, sources, context)
    # Measured, not gated: how the words fell against the plan the outline states.
    gated.metrics = dict(
        metrics(turns),
        sections=sections(text, cfg["outline"]),
        coverage=grounding.coverage,
        coverage_reason=grounding.coverage_reason,
    )
    print(sections_line(gated.metrics["sections"]), file=sys.stderr)
    gated.reports = {
        "structure": failed["structure"],
        "slop": slop_report,
        "rubric": rubric_report.splitlines(),
        "grounding": grounding.report,
    }
    for gate in GATE_EXITS:
        if gate == "grounding" and grounding.skipped:
            gated.results[gate] = grounding.skipped
        elif not failed.get(gate):
            gated.results[gate] = "passed"
        elif allow.get(gate):
            gated.results[gate] = f"bypassed with {ALLOW_FLAGS[gate]}"
        else:
            gated.results[gate] = "failed"
            print(f"{gate} gate failed; fix the script or pass {ALLOW_FLAGS[gate]} with a reason", file=sys.stderr)
            gated.code = gated.code or GATE_EXITS[gate]
    return gated


def host_engines(cfg: dict, engine: str | None) -> dict[str, str]:
    """One engine per host: --engine wins, else the host's own `engine`, else the default."""
    default = engine or cfg["render"]["engine_default"]
    return {s: (engine or h.get("engine") or default) for s, h in cfg["hosts"].items() if s in ("s1", "s2")}


def load_engines(names: list[str]) -> dict[str, object] | int:
    """Load each engine once, after its machine-size check. Returns exit 13 when one cannot load."""
    loaded: dict[str, object] = {}
    try:
        for name in names:
            loaded[name] = engines.load(name)
    except engines.EngineUnavailable as e:
        print(f"engine unavailable: {e}", file=sys.stderr)
        return exits.ENGINE_UNAVAILABLE
    return loaded


def ready_to_render(args: argparse.Namespace, cfg: dict, names: list[str], words: int) -> tuple[str, str] | int:
    """The memory preflight and the fixture-first gate. Returns (memory report, gate result) or an exit code."""
    # Every engine this render loads is resident at once, so the preflight asks for all of them.
    fits, memory_report = preflight([engines.ENGINES[n] for n in names], words, cfg)
    print(memory_report, file=sys.stderr)
    if not fits:
        return exits.MEMORY
    # Fixture-first is per engine, so a two-engine render needs a marker for each: a proven
    # kokoro must not unlock a first full-length higgs render.
    proven = {n: first_render_marker(n, FIRST_RENDER_DIR).exists() for n in names}
    for name in names:
        gate_ok, gate_report = fixture_gate(args.script, name, args.first_render_ok, FIRST_RENDER_DIR)
        print(gate_report, file=sys.stderr)
        if not gate_ok:
            return exits.FIRST_RENDER
    if is_fixture(args.script):
        return memory_report, "fixture"
    if all(proven.values()):
        return memory_report, "marker"
    return memory_report, "bypassed with --first-render-ok"


def output_stem(args: argparse.Namespace, engine_slug: str, voices: list[str]) -> str:
    """<dated script stem>-<engine>-<s1 voice>-<s2 voice>-<HHMM>, so re-renders never overwrite.

    A voice is an id or a clip path; either way the stem is the name.
    """
    voice_slug = "-".join(Path(v).stem.lower().replace(" ", "").replace("(", "").replace(")", "") for v in voices)
    script_stem = args.script.stem if DATED.match(args.script.stem) else f"{time.strftime('%Y-%m-%d')}-{args.script.stem}"
    return args.name or f"{script_stem}-{engine_slug}-{voice_slug}-{time.strftime('%H%M')}"


def render_turns(
    turns: list, cfg: dict, host_engine_names: dict[str, str], loaded: dict[str, object], turn_dir: Path
) -> list[Path] | int:
    """Render each turn to its own wav in `turn_dir`. Returns the wavs, or exit 13 leaving nothing behind."""
    rcfg, hosts = cfg["render"], cfg["hosts"]
    turn_wavs: list[Path] = []
    for i, turn in enumerate(turns, start=1):
        speaker_cfg = hosts[turn.speaker.lower()]
        this_engine_name = host_engine_names[turn.speaker.lower()]
        engine = loaded[this_engine_name]
        voice = engine.voice_for(speaker_cfg)
        wav = turn_dir / f"{i:04d}-{turn.speaker}.wav"
        try:
            # stdout carries only the JSON log. Model libraries print notes of their own
            # (mlx-audio announces each Kokoro pipeline there), so they talk to stderr.
            with contextlib.redirect_stdout(sys.stderr):
                engine.render_turn(
                    turn.text,
                    voice,
                    wav,
                    rcfg["sample_rate"],
                    speed=speaker_cfg.get("speed", 1.0),
                    rate_wpm=rcfg.get("apple_rate_wpm", 175),
                    model_id=engines.model_id(this_engine_name, cfg),
                    revision=engines.model_revision(this_engine_name, cfg),
                    speaker=speaker_cfg,
                )
        except engines.EngineUnavailable as e:
            # Raised when the engine first touches what it needs (a Metal device, `say`,
            # ffmpeg), so turn 1 at the latest. Nothing partial is left behind and no
            # first-render marker is written.
            print(f"engine unavailable: {e}", file=sys.stderr)
            shutil.rmtree(turn_dir, ignore_errors=True)
            return exits.ENGINE_UNAVAILABLE
        turn_wavs.append(wav)
        print(f"  turn {i}/{len(turns)} {turn.speaker} {voice}", file=sys.stderr)
    return turn_wavs


@dataclass
class Finished:
    """The episode's audio once stitched: the gap plan, its length, the loudness step and the mp3."""

    gaps_ms: list[int]
    audio_s: float
    target_lufs: float
    loudness_note: str | None
    mp3: Path | None
    mp3_failed: str | None


def finish_audio(turn_wavs: list[Path], final_wav: Path, turns: list, text: str, rcfg: dict) -> Finished:
    """Stitch the turns with their gaps, level the loudness, then encode the mp3."""
    gaps_cfg = rcfg.get("gaps") or {"default_ms": rcfg.get("gap_ms", 350)}
    plan = gap_plan(turns, section_starts(text), gaps_cfg)
    audio_s = stitch(turn_wavs, final_wav, plan)
    target_lufs = float(rcfg["loudness_lufs"])
    loudness_note = normalize_loudness(final_wav, target_lufs)
    if loudness_note:
        print(f"loudness: {loudness_note}", file=sys.stderr)
    mp3_failed = None
    try:
        mp3 = to_mp3(final_wav, final_wav.with_suffix(".mp3"), rcfg["mp3_bitrate"])
    except subprocess.CalledProcessError as e:
        mp3, mp3_failed = None, f"ffmpeg exited {e.returncode}"
    except subprocess.TimeoutExpired:
        mp3, mp3_failed = None, "ffmpeg ran past its time limit"
    return Finished(plan, audio_s, target_lufs, loudness_note, mp3, mp3_failed)


def dry_run_plan(
    args: argparse.Namespace,
    gated: Gated,
    engine_slug: str,
    host_engine_names: dict[str, str],
    voices: list[str],
    memory_report: str,
    gate_result: str,
    out_dir: Path,
    stem: str,
) -> dict:
    """What `--dry-run` prints: every check's result and the files a render would write."""
    turns = gated.turns
    return {
        "dry_run": True,
        "script": str(args.script),
        "engine": engine_slug,
        "engines": host_engine_names,
        "mode": gated.mode_name,
        "voices": {"s1": voices[0], "s2": voices[1]},
        "gates": gated.results,
        "memory_preflight": memory_report,
        "first_render_gate": gate_result,
        "turns": len(turns),
        "words": word_count(turns),
        "would_write": [str(out_dir / f"{stem}{ext}") for ext in (".wav", ".mp3", ".md", ".json")]
        + ([str(args.copy_to)] if args.copy_to else []),
    }


def render_log(
    args: argparse.Namespace,
    gated: Gated,
    engine_slug: str,
    host_engine_names: dict[str, str],
    voices: list[str],
    gate_result: str,
    done: Finished,
    render_s: float,
    final_wav: Path,
    script_copy: Path,
) -> dict:
    """The render's JSON log, keys in their published order."""
    turns = gated.turns
    deliverable = done.mp3 or final_wav
    m = gated.metrics
    return {
        "script": str(args.script),
        "episode": gated.meta.get("episode"),
        "format": gated.meta.get("format"),
        "engine": engine_slug,
        "engines": host_engine_names,
        "mode": gated.mode_name,
        "voices": {"s1": voices[0], "s2": voices[1]},
        "structure_gate": gated.results["structure"],
        "slop_gate": gated.results["slop"],
        "rubric_gate": gated.results["rubric"],
        "grounding_gate": gated.results["grounding"],
        "sources": [str(s) for s in gated.sources],
        "context": [str(c) for c in gated.context],
        "first_render_gate": gate_result,
        "turns": len(turns),
        "words": word_count(turns),
        "metrics": m,
        "gaps_ms": done.gaps_ms,
        "loudness": {"target_lufs": done.target_lufs, "result": done.loudness_note or "normalized"},
        "audio_seconds": round(done.audio_s, 1),
        "render_seconds": round(render_s, 1),
        "rtf": round(render_s / done.audio_s, 3) if done.audio_s else None,
        "wav": str(final_wav),
        "mp3": str(done.mp3) if done.mp3 else None,
        "script_copy": str(script_copy),
        "copied_to": str(args.copy_to / deliverable.name) if args.copy_to else None,
    }


def render_args(args: argparse.Namespace) -> int:
    if args.fixture:
        args.script = FIXTURE

    for name in ("script", "out", "copy_to"):
        if getattr(args, name):
            setattr(args, name, getattr(args, name).expanduser())
    cfg = open_config(args.config, args.show, "render")
    if isinstance(cfg, int):
        return cfg

    host_engine_names = host_engines(cfg, args.engine)
    # The distinct engines, in host order: each is loaded, preflighted and marked once.
    render_engines = list(dict.fromkeys(host_engine_names.values()))
    unknown = sorted(set(host_engine_names.values()) - set(engines.ENGINES))
    if unknown:
        print(
            f"bad config: engine {unknown[0]!r} is not one of {', '.join(engines.ENGINES)}",
            file=sys.stderr,
        )
        return exits.BAD_INPUT

    allow = {
        "structure": args.allow_structure_fail,
        "slop": args.allow_slop,
        "rubric": args.allow_rubric_fail,
        "grounding": args.allow_ungrounded,
    }
    gated = run_gates(args.script, cfg, args.mode, allow)
    if isinstance(gated, int):
        return gated
    if gated.code:
        return gated.code

    # The gates ran first, so a broken script on the wrong machine reports everything wrong
    # with the script.
    loaded = load_engines(render_engines)
    if isinstance(loaded, int):
        return loaded
    engine_slug = "+".join(render_engines)
    turns = gated.turns
    ready = ready_to_render(args, cfg, render_engines, word_count(turns))
    if isinstance(ready, int):
        return ready
    memory_report, gate_result = ready

    rcfg = cfg["render"]
    voices = [loaded[host_engine_names[s]].voice_for(cfg["hosts"][s]) for s in ("s1", "s2")]
    stem = output_stem(args, engine_slug, voices)
    out_dir = args.out or (Path(cfg["_root"]) / "out")
    turn_dir = out_dir / f"{stem}-turns"
    if args.dry_run:
        plan = dry_run_plan(args, gated, engine_slug, host_engine_names, voices, memory_report, gate_result, out_dir, stem)
        print(json.dumps(plan, indent=2))
        return exits.OK
    turn_dir.mkdir(parents=True, exist_ok=True)

    t0 = time.perf_counter()
    turn_wavs = render_turns(turns, cfg, host_engine_names, loaded, turn_dir)
    if isinstance(turn_wavs, int):
        return turn_wavs
    render_s = time.perf_counter() - t0

    final_wav = out_dir / f"{stem}.wav"
    done = finish_audio(turn_wavs, final_wav, turns, gated.text, rcfg)
    if not args.keep_turns:
        shutil.rmtree(turn_dir, ignore_errors=True)

    script_copy = out_dir / f"{stem}.md"
    script_copy.write_bytes(gated.script_bytes)

    deliverable = done.mp3 or final_wav
    if args.copy_to:
        args.copy_to.mkdir(parents=True, exist_ok=True)
        shutil.copy2(deliverable, args.copy_to / deliverable.name)
        shutil.copy2(script_copy, args.copy_to / script_copy.name)

    # These engines have now finished a render on this machine, so full-length scripts are allowed on them.
    for name in render_engines:
        marker = first_render_marker(name, FIRST_RENDER_DIR)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(f"{time.strftime('%Y-%m-%d')} {args.script}\n")

    print(metrics_line(gated.metrics), file=sys.stderr)
    log = render_log(args, gated, engine_slug, host_engine_names, voices, gate_result, done, render_s, final_wav, script_copy)
    (out_dir / f"{stem}.json").write_text(json.dumps(log, indent=2) + "\n")
    print(json.dumps(log, indent=2))
    if done.mp3_failed:
        print(
            f"mp3 failed: {done.mp3_failed}; the wav is kept at {final_wav}. Encode it with: "
            f"ffmpeg -i {shlex.quote(str(final_wav))} -b:a {shlex.quote(rcfg['mp3_bitrate'])} "
            f"{shlex.quote(str(final_wav.with_suffix('.mp3')))}",
            file=sys.stderr,
        )
        return exits.MP3_FAILED
    return 0


CHECK_DESCRIPTION = """Run the four script gates (structure, slop, rubric, grounding) on a script and report.

Reads only: it loads no engine and no model and takes no lock, so it runs anywhere the show
and the sources can be read. It writes nothing, except that the first use of the default show
(~/podcasts/default) creates it from the template, as every command but info does. Every gate
runs, so one call lists everything wrong; the exit code is the first failing gate's, in that
order.
"""

CHECK_EXAMPLES = """examples:
  podgen check --script ~/podcasts/default/scripts/2026-09-17-A.md
  podgen check --script ~/podcasts/default/scripts/2026-09-17-A.md --json
  podgen check --fixture

stdout: one line per gate, `<gate> <result>` (passed, failed, or skipped with the reason),
or with --json one object with `ok`, `exit_code`, the `sources` and `context` the script names,
a `gates` map of {result, report} and the script's `metrics`: `sections` (each planned
question's words against its plan), `longest_statement_run`, and `coverage` of each source
where the mode's grounding reads them.
Gate reports and one `sections:` line also go to stderr.
"""


def build_check_parser(prog: str = "podgen check") -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog=prog,
        description=CHECK_DESCRIPTION,
        epilog=f"{CHECK_EXAMPLES}\n{exits.help_table('check')}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    add_script_choice(ap, "check the six-turn sample script bundled with podgen")
    add_show_choice(ap)
    ap.add_argument("--mode", default=None, choices=modes.names(), help=MODE_HELP)
    ap.add_argument("--json", action="store_true", help="write one JSON object to stdout")
    return ap


def check_main(argv: list[str] | None = None) -> int:
    """`podgen check`: the gates alone, no engine, no lock."""
    args = build_check_parser().parse_args(argv)
    script = FIXTURE if args.fixture else args.script.expanduser()
    cfg = open_config(args.config, args.show, "check")
    if isinstance(cfg, int):
        return cfg
    gated = run_gates(script, cfg, args.mode, allow={})
    if isinstance(gated, int):
        return gated
    if args.json:
        print(
            json.dumps(
                {
                    "script": str(script),
                    "mode": gated.mode_name,
                    "format": gated.meta.get("format"),
                    "words": word_count(gated.turns),
                    "sources": [str(s) for s in gated.sources],
                    "context": [str(c) for c in gated.context],
                    "metrics": gated.metrics,
                    "ok": gated.code == 0,
                    "exit_code": gated.code,
                    "gates": {g: {"result": gated.results[g], "report": gated.reports[g]} for g in GATE_EXITS},
                },
                indent=2,
            )
        )
    else:
        print(metrics_line(gated.metrics), file=sys.stderr)
        for gate in GATE_EXITS:
            print(f"{gate} {gated.results[gate]}")
    return gated.code


if __name__ == "__main__":
    sys.exit(main())
