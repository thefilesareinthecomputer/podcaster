#!/usr/bin/env python3
"""From source documents to a gated, rendered episode.

Resolves --mode and --source, finds the newest script for the date and episode, and renders it
through every gate. When the script is missing, it prints exactly what to write and where (the
brief, the word budget, the frontmatter and the source text) and exits 5. Write the script
there, by hand or with an agent, and run the same command again.

`podgen write` is this command with --write-only: the write step alone. It exits 5 with the
instruction while no script exists, and 0 naming the script once one does. Writes: the run
writes the render's files; write writes nothing unless a model writer is configured.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from podcaster import engines, exits, guard, modes, paths, render, sources, writers
from podcaster.script_format import QUESTION_SEPARATOR, ScriptError, outline_weights, parse_script, strip_frontmatter

SOURCE_SUFFIXES = sources.EXTENSIONS  # .md .txt .pdf .html .htm .url

# --length scales whatever the mode's length strategy produced. The mode owns the strategy,
# the format owns the shape, and this is the one multiplier between them.
LENGTH_SCALE = {"short": 0.5, "default": 1.0, "long": 1.6}

# The boundary marker that separates sources inside one writer input. The grounding checker
# and Synthesis mode parse this, so the format is a contract; see build_writer_input.
SOURCE_MARKER = "<<< source: {name} >>>"


class SourceError(ValueError):
    """A --source path that cannot be turned into source text. The message names the path."""


GIT_TIMEOUT_S = 30  # listing even a large repo takes well under a second
# A folder handed to podgen may carry its own .git/config, and git runs some of its settings as
# commands; these turn off the ones a read-only listing would otherwise run.
GIT_SAFE = ["-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null"]
LOCKFILES = {
    "uv.lock", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "pipfile.lock",
    "cargo.lock", "gemfile.lock", "composer.lock", "go.sum",
}
GENERATED_DIRS = ("vendor", "node_modules", "dist", "build", ".venv")
KEY_FILE_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".tfvars", ".tfstate", ".kdbx")
KEY_FILE_NAMES = {"id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", ".netrc", ".npmrc", ".pypirc", ".pgpass"}
SECRET_DIRS = {"secrets", "secret", ".ssh", ".gnupg", "credentials"}
# Shapes of a live credential in a file's first 8 KiB: a private key block and common token prefixes.
CREDENTIAL = re.compile(
    rb"PRIVATE KEY-----|\bAKIA[0-9A-Z]{16}\b|\bghp_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}"
    rb"|\bsk-[A-Za-z0-9_-]{20,}|\bxox[abprs]-[A-Za-z0-9-]{10,}"
)
MAX_SOURCE_BYTES = 1_000_000
NOT_READ_SHOWN = 5


def printable(text: str) -> str:
    """A name from a repository, safe to print: control characters replaced with '?'."""
    return "".join(ch if ch.isprintable() else "?" for ch in text)


def git_tracked(folder: Path) -> list[Path] | None:
    """The files git tracks under `folder`, or None when it is not inside a git work tree.

    Raises SourceError when git answers that it is a work tree and then fails to list it, so a
    broken repository is said out loud instead of read as a plain folder.
    """
    try:
        inside = subprocess.run(
            ["git", *GIT_SAFE, "-C", str(folder), "rev-parse", "--is-inside-work-tree"],
            capture_output=True, text=True, timeout=GIT_TIMEOUT_S,
        )
        if inside.returncode != 0 or inside.stdout.strip() != "true":
            return None
        listed = subprocess.run(
            ["git", *GIT_SAFE, "-C", str(folder), "ls-files", "-z"], capture_output=True, timeout=GIT_TIMEOUT_S
        )
    except subprocess.TimeoutExpired as e:
        raise SourceError(f"git did not answer within {GIT_TIMEOUT_S}s for {folder}; check the repository there") from e
    if listed.returncode != 0:
        raise SourceError(f"git could not list the files in {folder}: {listed.stderr.decode(errors='replace').strip()}")
    return [folder / rel for rel in listed.stdout.decode(errors="replace").split("\0") if rel]


def code_skip_reason(path: Path, rel: str, folder: Path) -> str | None:
    """Why a tracked file is not read into the brief, or None to read it.

    The brief goes to whoever writes the script, so a committed secret must not reach it. The
    name, folder and content checks here are best effort: a secret in a file that matches none
    of them is still read.
    """
    name = path.name.lower()
    if path.is_symlink():
        return "a symlink; never followed"
    # git lists from its index, so a parent folder swapped for a link, or an index entry with
    # '..' in it, would otherwise reach outside the folder named.
    if not path.resolve().is_relative_to(folder.resolve()):
        return "resolves outside the folder; never followed"
    if not path.is_file():
        return "tracked but not on disk (a submodule or a deleted file)"
    if name in LOCKFILES or name.endswith(".lock"):
        return "a lockfile"
    folders = [part.lower() for part in rel.split("/")[:-1]]
    for d in GENERATED_DIRS:
        if d in folders:
            return f"under {d}/, vendored or generated code"
    if (
        name.startswith(".env")
        or name.endswith(KEY_FILE_SUFFIXES)
        or name in KEY_FILE_NAMES
        or "credential" in name
        or "secret" in name
        or SECRET_DIRS.intersection(folders)
    ):
        return "named like a secret; never read"
    if path.suffix.lower() in sources.URLS:
        return "a list of links; never fetched from a repository"
    try:
        if path.stat().st_size > MAX_SOURCE_BYTES:
            return "larger than 1 MB"
        with open(path, "rb") as fh:
            head = fh.read(8192)
    except OSError as e:
        return f"could not be read: {e.strerror or e}"
    if CREDENTIAL.search(head):
        return "holds what looks like a credential; never read"
    if path.suffix.lower() not in sources.PDF and b"\0" in head:
        return "binary"
    return None


def read_git_folder(folder: Path, tracked: list[Path]) -> list[Path]:
    """The tracked files to read, in path order, each skip named on stderr."""
    found = []
    for f in sorted(tracked, key=lambda p: p.relative_to(folder).as_posix()):
        rel = f.relative_to(folder).as_posix()
        reason = code_skip_reason(f, rel, folder)
        if reason:
            print(f"sources: skipped {printable(rel)}: {reason}", file=sys.stderr)
        else:
            found.append(f)
    if not found:
        raise SourceError(f"{folder} is in a git repository, and every file it tracks was skipped (reasons above)")
    return found


def note_not_read(folder: Path, candidates: list[Path], why: str) -> None:
    """Name the files a plain folder read leaves out, so code next to notes is not dropped silently."""
    left = sorted(
        (p.name for p in candidates if sources.readable_file(p) and p.suffix.lower() not in SOURCE_SUFFIXES and not p.name.startswith(".")),
    )
    if left:
        shown = ", ".join(printable(n) for n in left[:NOT_READ_SHOWN]) + (f" and {len(left) - NOT_READ_SHOWN} more" if len(left) > NOT_READ_SHOWN else "")
        print(
            f"sources: {why}; {len(left)} file(s) not read: {shown} (a plain folder gives only {' '.join(SOURCE_SUFFIXES)} files)",
            file=sys.stderr,
        )


def resolve_sources(paths: list[Path], recursive: bool = False) -> list[Path]:
    """Expand --source paths to a list of files, order preserved and duplicates dropped.

    A file yields itself whatever its suffix. A folder inside a git work tree yields the files git
    tracks under it, of any suffix, minus lockfiles, vendored or generated code, files named like
    secrets, binaries and symlinks, each skip named on stderr (code_skip_reason). Any other folder
    yields its readable files sorted by name: .md, .txt, .pdf, .html, .htm and .url, the set
    sources.py knows how to read, and names the files it leaves out. It is not searched
    recursively unless `recursive` is set, so naming a folder cannot quietly pull in a subtree.
    """
    files: list[Path] = []
    seen: set[Path] = set()
    git = shutil.which("git") is not None
    for path in paths:
        if path.is_file():
            found = [path]
        elif path.is_dir():
            tracked = git_tracked(path) if git else None
            if tracked:
                found = read_git_folder(path, tracked)
            else:
                if not git:
                    why = f"git is not on PATH, so {path} is read as a plain folder"
                elif tracked is None:
                    why = f"{path} is not a git repository"
                else:
                    why = f"git tracks no files under {path}, so it is read as a plain folder"
                    # Unusual enough to say even when nothing is left out: the folder sits in a repository.
                    print(f"sources: {why}", file=sys.stderr)
                candidates = list(path.rglob("*") if recursive else path.iterdir())
                note_not_read(path, candidates, why)
                # sources.readable_file skips symlinks: a folder is pointed at material, not
                # curated file by file, so a link out of it is the case to refuse.
                found = sorted(
                    (p for p in candidates if sources.readable_file(p) and p.suffix.lower() in SOURCE_SUFFIXES),
                    key=lambda p: p.name,
                )
                if not found:
                    raise SourceError(f"{path} holds no readable source files ({', '.join(SOURCE_SUFFIXES)})")
        else:
            raise SourceError(f"{path} does not exist")
        for f in found:
            key = f.resolve()
            if key in seen:
                continue
            seen.add(key)
            files.append(f)
    return files


RANK_WORD = re.compile(r"[a-z0-9]+")
# Words too common to say which file a question is about.
RANK_STOPWORDS = frozenset(
    "a an and are as at be by can could did do does for from has have how in into is it its of on or "
    "should that the this to up was were what when where whether which who why will with would".split()
)
LEFT_UNMATCHED = "matched none of the questions"
LEFT_OVER_CAP = "over the word cap after better matches"


def select_by_questions(files: list[Path], questions: list[str], max_words: int) -> tuple[list[Path], list[tuple[Path, str]]]:
    """Over the cap, let the questions choose the files: (kept in path order, [(left out, why)] in path order).

    Under the cap, or with no questions, every file is kept and the cap cuts as before. Otherwise
    each file scores, per question, the number of the question's words its text and path hold
    (then how often, then path order); the questions take turns picking their best file not yet
    taken, skipping any that would pass the cap, and a file no question matched is left out.
    When nothing fits at all, the best match for the first question that matched anything is kept
    and cut at the cap with the usual marker.
    """
    if not questions:
        return files, []
    texts: dict[Path, str] = {}
    unreadable: dict[Path, str] = {}
    for f in files:
        try:
            texts[f] = sources.read_one(f, None)[0]
        except Exception as e:  # any reader failure (a corrupt PDF, a permission error) is named below
            texts[f] = ""
            unreadable[f] = f"could not be read: {type(e).__name__}: {e}"
    counts = {f: len(texts[f].split()) for f in files}
    if sum(counts.values()) <= max_words:
        return files, []
    tokens = {f: Counter(RANK_WORD.findall(f"{f.as_posix()} {texts[f]}".lower())) for f in files}
    rankings = []
    for q in questions:
        terms = set(RANK_WORD.findall(q.lower())) - RANK_STOPWORDS
        scored = []
        for i, f in enumerate(files):
            if f in unreadable:
                continue
            held = terms.intersection(tokens[f])
            if held:
                scored.append((-len(held), -sum(tokens[f][t] for t in held), i, f))
        rankings.append([f for *_, f in sorted(scored)])
    # Chosen before the loop empties the rankings: the fallback when nothing fits under the cap.
    first_best = next((r[0] for r in rankings if r), files[0])
    kept: list[Path] = []
    over: set[Path] = set()
    used = 0
    while any(rankings):
        for ranking in rankings:
            while ranking and (ranking[0] in kept or ranking[0] in over):
                ranking.pop(0)
            if not ranking:
                continue
            f = ranking.pop(0)
            if used + counts[f] <= max_words:
                kept.append(f)
                used += counts[f]
            else:
                over.add(f)
    if not kept:
        kept = [first_best]
        over.discard(first_best)
    left = [(f, unreadable.get(f) or (LEFT_OVER_CAP if f in over else LEFT_UNMATCHED)) for f in files if f not in kept]
    return [f for f in files if f in kept], left


def marker_labels(source_files: list[Path]) -> list[str]:
    """The name each source's marker carries: its basename, or where two sources share one, the
    shortest trailing path that tells them apart (`engines/__init__.py`, `writers/__init__.py`).

    Read from the resolved path, so the write step and the render's grounding gate, which
    reopens the same files from the script's frontmatter, label them alike.
    """
    parts = [f.resolve().parts for f in source_files]
    depth = [1] * len(parts)
    while True:
        labels = ["/".join(p[-d:]) for p, d in zip(parts, depth)]
        seen = Counter(labels)
        clashing = [i for i, label in enumerate(labels) if seen[label] > 1 and depth[i] < len(parts[i])]
        if not clashing:
            return labels
        for i in clashing:
            depth[i] += 1


def build_writer_input(
    source_files: list[Path], fetch: sources.Fetch | None = None, max_words: int | None = None
) -> str:
    """Join source files into one writer input, each behind a marker naming its file.

    The contract, which FEATURE-000017's grounding checker and Synthesis mode parse:
    each source opens with a line that is exactly `<<< source: <label> >>>`, where the label
    is the file's name without its folders, or for sources sharing a name the shortest trailing
    path that tells them apart (marker_labels), and no other line in the input starts with
    `<<< source:`. A marker is followed by a blank line, then that source's text with
    trailing whitespace stripped; a blank line separates one source from the next. Sources
    keep the order they are given in, which is the caller's order, so the input is stable
    across runs. A source whose own text forges a marker line raises SourceError, and so does
    the same file given twice, since no label could tell its two copies apart.

    A source's own leading YAML frontmatter (a `---` fenced block at the top) is metadata
    about that file, not material, and is stripped before marking, so the only `---` block
    the writer sees in the instruction is the one it is told to copy. A block that opens
    and never closes is left as is.

    How a file becomes text is sources.py's business: .md and .txt as they are, a PDF through
    pypdf with a page marker each, HTML through trafilatura, and a .url file only when `fetch`
    is supplied, since nothing leaves the machine by default. `max_words` caps the finished
    input with a visible marker rather than cutting silently.
    """
    labels = marker_labels(source_files)
    twice = [label for label, n in Counter(labels).items() if n > 1]
    if twice:
        raise SourceError(f"{twice[0]} is given twice as a source; name it once")
    blocks: list[str] = []
    for source, label in zip(source_files, labels):
        try:
            raw, notes = sources.read_one(source, fetch)
        except OSError:
            raise
        except Exception as e:
            # A corrupt PDF or an unreadable page skips with a note; the rest still reads.
            raw, notes = "", [f"skipped {source.name}: {type(e).__name__}: {e}"]
        for note in notes:
            print(f"sources: {note}", file=sys.stderr)
        try:
            _, text, _ = strip_frontmatter(raw)
        except ScriptError:
            text = raw
        # lstrip, because grounding_check.py strips before it decides a line is a marker: a
        # guard narrower than the parser that trusts it is a forgeable marker, and the marker
        # is what tells the checker which source a claim came from.
        if any(line.lstrip().startswith("<<< source:") for line in text.splitlines()):
            raise SourceError(f"{source} contains a line starting with '<<< source:'")
        blocks.append(f"{SOURCE_MARKER.format(name=label)}\n\n{text.rstrip()}")
    if max_words is not None:
        blocks = cap_blocks(blocks, max_words)
    return "\n\n".join(blocks)


def source_words(writer_input: str, context: list[Path] = ()) -> int:
    """Words of material in the writer input: each source's text, without its marker line, and
    without the context blocks.

    A scaled budget measures the material the episode is about; background would lengthen it,
    and a marker line is a label, not material, which is also how cap_blocks counts the cap.
    """
    from podcaster.grounding_check import split_sources

    names = {c.name for c in context}
    return sum(len(text.split()) for name, text in split_sources(writer_input) if name not in names)


def cap_blocks(blocks: list[str], max_words: int) -> list[str]:
    """Trim marked blocks to `max_words` total, keeping every marker on its own line.

    Joining the whole input and slicing words collapses it onto one line, markers included,
    so past the cap the grounding checker finds no markers at all and scores every claim
    against undifferentiated text. Cutting per block keeps the contract: each block keeps its
    marker line, a block that loses its body says so, and whole blocks past the cap are named
    rather than silently dropped.
    """
    kept: list[str] = []
    used = 0
    for i, block in enumerate(blocks):
        marker, _, body = block.partition("\n\n")
        room = max_words - used
        if room <= 0:
            dropped = len(blocks) - i
            print(f"sources: {dropped} source(s) cut entirely at [sources] max_words", file=sys.stderr)
            kept.append(f"# truncated: {dropped} source(s) cut entirely; raise [sources] max_words to keep more")
            break
        words = body.split()
        used += len(words)
        if len(words) <= room:
            kept.append(block)
            continue
        print(
            f"sources: {marker.strip()} cut to {room} words; raise [sources] max_words to keep more",
            file=sys.stderr,
        )
        kept.append(f"{marker}\n\n{' '.join(words[:room])}\n\n# truncated: {len(words) - room} words cut")
        used = max_words
    return kept


def episode_format(cfg: dict, name: str | None = None) -> dict:
    """The chosen [formats.<name>] table with its name, or a KeyError naming the choices.

    A format is the episode's shape: how many hosts, how long, and the order the writer
    follows. It is not the mode: the mode picks the brief, the length strategy and the gates.
    A config with no [formats] table still works on the flat [episode] keys.
    """
    formats = cfg.get("formats", {})
    chosen = name or cfg["episode"].get("format")
    if not formats:
        ep = cfg["episode"]
        return {"name": "default", "hosts": 2, "minutes": ep["target_minutes"], "structure": ep.get("structure", [])}
    if chosen not in formats:
        raise KeyError(f"format {chosen!r} is not in config.toml; known: {', '.join(formats)}")
    return dict(formats[chosen], name=chosen)


def latest_script(date: str, episode: str, scripts_dir: Path) -> tuple[Path | None, int]:
    """Return (newest script path, its version number); version 1 is the unsuffixed file."""
    pat = re.compile(rf"^{re.escape(date)}-{re.escape(episode)}(?:-v(\d+))?\.md$")
    best: tuple[int, Path] | None = None
    for p in scripts_dir.glob(f"{date}-{episode}*.md"):
        m = pat.match(p.name)
        if not m:
            continue
        v = int(m.group(1) or 1)
        if best is None or v > best[0]:
            best = (v, p)
    return (best[1], best[0]) if best else (None, 0)


def writer_prompt_paths(cfg: dict) -> list[tuple[str, str]]:
    """The show's rules file and persona files a writer reads beside the mode's brief, as (label, path)."""
    wcfg = cfg.get("writer", {})
    return [(label, wcfg[key]) for label, key in (("rules:", "rules"), ("[S1]:", "s1"), ("[S2]:", "s2")) if wcfg.get(key)]


def episode_brief(cfg: dict, fmt: dict, focus: str, words: int, context: list[Path] = (), questions: list[str] = ()) -> str:
    """The shared episode brief: budget, format, structure, focus and the voices.

    Built here rather than in a writer, because every writer gets the same text. `manual`
    prints it; a model writer appends it to its instructions.
    """
    voices = {
        f"[{s.upper()}]": cfg["voices"][h["voice"]]["description"]
        for s, h in cfg.get("hosts", {}).items()
        if h.get("voice") in cfg.get("voices", {}) and cfg["voices"][h["voice"]].get("description")
    }
    wcfg = dict(
        cfg.get("writer", {}),
        structure=list(fmt["structure"]),
        hosts=int(fmt["hosts"]),
        format=fmt["name"],
        focus=focus.strip(),
        hosts_voices=voices,
        outline_weights=outline_weights(cfg),
        context=[c.name for c in context],
        questions=list(questions),
    )
    return writers.brief(wcfg, words)


def build_brief(
    cfg: dict, mode: modes.Mode, fmt: dict, focus: str, words: int, context: list[Path] = (), questions: list[str] = ()
) -> writers.Brief:
    """Read every prompt part off disk and hand them to the writer as text.

    This is the one place a prompt file is opened. A writer never learns a path, a mode name
    or a config key: it gets the mode's brief, the shared rules, one persona per host and
    this run's episode instructions, and returns script text.
    """
    wcfg = cfg.get("writer", {})
    personas = {}
    for tag, key in (("[S1]", "s1"), ("[S2]", "s2")):
        path = wcfg.get(key)
        if path and Path(path).is_file():
            personas[tag] = Path(path).read_text(encoding="utf-8")
    rules_path = wcfg.get("rules")
    return writers.Brief(
        mode_brief=mode.brief.read_text(encoding="utf-8"),
        rules=Path(rules_path).read_text(encoding="utf-8") if rules_path and Path(rules_path).is_file() else "",
        personas=personas,
        episode=episode_brief(cfg, fmt, focus, words, context, questions),
    )


def script_frontmatter(
    date: str,
    episode: str,
    mode_name: str,
    source_files: list[Path],
    words: int,
    fmt: str = "",
    context: list[Path] = (),
    questions: list[str] = (),
) -> str:
    """The block a saved script opens with, so render.py can gate it with no live handoff.

    `mode` picks the rubric weights and the grounding strategy, `format` the host count the
    structure gate expects, and `sources` the files the grounding checker reopens, with `context`
    the background it reopens beside them. Never a
    path relative to the working directory, which would only reopen from the directory the
    run happened to start in; see portable_source_path for the two spellings used instead.
    """
    lines = [
        "---",
        f"date: {date}",
        f"episode: {episode}",
        f"mode: {mode_name}",
    ]
    if fmt:
        lines.append(f"format: {fmt}")
    lines += [
        f"sources: {', '.join(portable_source_path(s) for s in source_files)}",
    ]
    if context:
        lines.append(f"context: {', '.join(portable_source_path(c) for c in context)}")
    if questions:
        # The structure gate holds the script's outline to these.
        lines.append(f"questions: {QUESTION_SEPARATOR.join(questions)}")
    lines += [
        f"words: {words}",
        "---",
    ]
    return "\n".join(lines)


def portable_source_path(path: Path) -> str:
    """A source path spelled so another of this user's machines can open it.

    Anything under home is written `~/...`, everything else absolute. The two machines this
    runs on have different usernames, so `/Users/<name>/...` is a path only one of them can
    open, and both the repo and the material live under home: a raw absolute path is the one
    spelling that is guaranteed not to travel.
    """
    resolved = path.resolve()
    try:
        return f"~/{resolved.relative_to(Path.home().resolve())}"
    except ValueError:
        return str(resolved)


def episode_budget(cfg: dict, mode: modes.Mode, fmt: dict | None, scale: float, source_words: int) -> int:
    """The word budget for one script: the mode's strategy, scaled by --length.

    The format supplies the minutes the `fixed` strategy reads, so --format drives length
    without the strategy knowing what a format is. A config with no [formats] table resolves
    to the flat [episode] keys, which is the same number it already used.
    """
    budget_cfg = cfg if fmt is None else dict(cfg, episode=dict(cfg.get("episode", {}), target_minutes=fmt["minutes"]))
    return round(modes.length.budget(mode, budget_cfg, source_words) * scale)


def write_instruction(
    target: Path,
    source_files: list[Path],
    context: list[Path],
    cfg: dict,
    mode: modes.Mode,
    fmt: dict,
    scale: float,
    focus: str,
    writer_input: str,
    counted: int,
    words: int,
    frontmatter: str,
    questions: list[str] = (),
) -> str:
    """The mode, brief, target, budget, frontmatter and source paths, then the writer input.

    The caller computes the budget once, from the mode's length strategy told how many words of
    source the writer input holds (`counted`), with `scale`, --length, on top; the same number
    goes in the frontmatter, the brief and the JSON result. The brief is the resolved mode's
    own file, the source text is build_writer_input's (whose marker format is the contract),
    and the frontmatter block is printed so the writer copies it verbatim and render.py can
    resolve the mode and the sources from the saved script alone.
    """
    scaled = "" if scale == 1.0 else f", scaled by {scale}"
    lines = [
        "script missing: write it now, then rerun this command.",
        f"  mode:    {mode.spec.name} ({mode.spec.length} length strategy)",
        f"  brief:   {mode.brief}",
        # The brief holds only what is particular to its mode; the show's shared rules and the
        # two personas are the rest of what a writer reads, so they are named beside it.
        *(f"  {label:<8} {path}" for label, path in writer_prompt_paths(cfg)),
        f"  target:  {target}",
        f"  budget:  about {words} words ({mode.spec.length} strategy{scaled}, {counted} words of source)",
        f"  gate:    the render refuses a script that fails the slop linter; run it before saving",
        "frontmatter: the script opens with exactly this block, then the spine line and the turns.",
        # The same block a registry writer's script gets, so a hand-written script and a
        # generated one are indistinguishable to the render.
        frontmatter,
        f"words: is the budget; replace it with the finished script's own count before saving.",
    ]
    lines += ["", episode_brief(cfg, fmt, focus, words, context, questions)]
    lines += ["", "sources:"]
    lines += [f"  {s}" for s in source_files]
    if context:
        lines += ["context (background, not counted in the budget):"]
        lines += [f"  {c}" for c in context]
    lines += ["", writer_input]
    return "\n".join(lines)


WRITE_DESCRIPTION = """Print the brief for one episode's script, or the script's path once it exists.

Reads the sources and the show's prompts, then prints to stderr what a writer needs: the
mode's brief, the word budget, the frontmatter to copy, the source text, and the exact path
to save the script at (<show>/scripts/<date>-<episode>.md). Exit 5 means the script is not
there yet: write it, by hand or with an agent, then run this again or `podgen run`. Writes
nothing, unless [writer] default in config.toml names a model writer (mlx_lm).
"""

RUN_DESCRIPTION = """Find the episode's script, gate it and render it, in one command.

Looks for <show>/scripts/<date>-<episode>.md (the newest -vN version). When it is missing,
this is `podgen write`: it prints the brief and exits 5. When it exists, it is rendered as by
`podgen render --script <it>`. Writes the render to <show>/out/ (or --out).
"""

WRITE_EXAMPLES = """examples:
  podgen write --source ~/notes/project --episode A        # the brief; exit 5 until the script exists
  podgen write --source ~/notes/project --episode A --json # the same as one JSON object on stdout
  podgen write --source ~/notes/project --context ~/notes/background --episode A   # background, not the subject
  podgen write --source ~/notes/book.pdf --question "What does it argue?" --question "Where is it weakest?"   # your outline

stdout: the script's path once it exists, or with --json one object (script, exists,
budget_words, frontmatter, instruction, ...). The brief goes to stderr. Only `--fetch`
reaches the network.
"""

RUN_EXAMPLES = """examples:
  podgen run --source ~/notes/project --episode A          # gate and render the day's script
  podgen run --source ~/notes/project --episode A --dry-run
  podgen run --source ~/notes/project --episode A --new-version   # brief for a -v2 script

stdout: the render's JSON log; with --json, when the script is missing, the write step's
JSON object instead. The brief and every report go to stderr. Only `--fetch` reaches the
network.
"""


def script_date(value: str) -> str:
    """--date: a real calendar date as YYYY-MM-DD, since it goes into file names."""
    try:
        time.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} is not a date as YYYY-MM-DD") from None
    return value


def build_parser(prog: str = "podgen run") -> argparse.ArgumentParser:
    is_write = prog.endswith("write")
    ap = argparse.ArgumentParser(
        prog=prog,
        description=WRITE_DESCRIPTION if is_write else RUN_DESCRIPTION,
        epilog=(
            f"{WRITE_EXAMPLES}\n{exits.help_table('write')}"
            if is_write
            else f"{RUN_EXAMPLES}\n{exits.help_table('run')}"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )

    def render_only(text: str) -> str:
        # `podgen write` never renders: it accepts run's flags but does not list the render's.
        return argparse.SUPPRESS if is_write else text

    ap.add_argument(
        "--source",
        nargs="+",
        type=Path,
        required=True,
        help=(
            "one or more files or folders to read: a file is read whatever its suffix. A folder inside a git "
            "repository gives every file git tracks under it, subfolders included, skipping lockfiles, vendored "
            "code, files named like secrets and binaries, each named on stderr. Any other folder gives its "
            ".md .txt .pdf .html .htm .url files, not its subfolders (see --recursive). Required: it builds "
            "the brief and a new script's sources: line. To render a finished script on its own, use "
            "podgen render --script"
        ),
    )
    ap.add_argument(
        "--context",
        nargs="+",
        type=Path,
        default=[],
        help=(
            "background files or folders, read like --source: the writer sees them, the brief says the episode "
            "is not about them, a scaled budget leaves them out, and the grounding gate reads them. A file may "
            "not be both a --source and a --context"
        ),
    )
    ap.add_argument(
        "--date",
        type=script_date,
        default=time.strftime("%Y-%m-%d"),
        help="the script's date, YYYY-MM-DD (default today); pass the same date if you finish a script after midnight",
    )
    ap.add_argument("--episode", default=None, help="a free label; the script is <show>/scripts/<date>-<episode>.md (default: [episode] default in config.toml, A in the template)")
    ap.add_argument(
        "--mode",
        default=None,
        choices=modes.names(),
        help=(
            "the kind of episode the brief asks for (default: [mode] default in config.toml, briefing in the "
            f"template); an existing script keeps the mode in its frontmatter. {modes.help_text()}"
        ),
    )
    ap.add_argument(
        "--new-version",
        action="store_true",
        help="print the brief for a new version, <date>-<episode>-v<n+1>.md, instead of using the newest script; once it is written, run again without this flag",
    )
    ap.add_argument("--write-only", action="store_true", help=argparse.SUPPRESS if is_write else "stop after the write step; never render (this is `podgen write`)")
    ap.add_argument(
        "--format",
        default=None,
        help=(
            "the episode's shape, a [formats.<name>] table in config.toml: hosts, minutes and structure "
            "(default: [episode] format). The template has deep-dive, brief (one host), critique, debate and walkthrough; "
            "an unknown name lists the show's"
        ),
    )
    ap.add_argument("--length", default="default", choices=sorted(LENGTH_SCALE), help="scale the word budget: short 0.5, default 1.0, long 1.6")
    ap.add_argument("--focus", default="", help="one instruction for this episode only, e.g. what to dwell on or the listener's level")
    ap.add_argument(
        "--question",
        action="append",
        default=[],
        metavar="TEXT",
        help="one of your own questions for the episode; repeat it for each. Together they are the outline, in "
        "the order given, and the structure gate holds the script to them",
    )
    ap.add_argument(
        "--questions",
        type=Path,
        metavar="FILE",
        help="a file of your questions, one per non-blank line, read before any --question",
    )
    ap.add_argument(
        "--writer",
        default=None,
        choices=list(writers.WRITERS),
        help=(
            "who writes the script: manual (you or an agent, from the printed brief) or mlx_lm (a local model: "
            "needs podgen installed with the mlx_lm extra, a 24GB Mac, [writer] mlx_lm_model in config.toml and "
            "podgen download --writer mlx_lm; see the README). Default: [writer] default in config.toml, else manual"
        ),
    )
    ap.add_argument("--recursive", action="store_true", help="also read a --source folder's subfolders")
    ap.add_argument("--fetch", action="store_true", help="download the links in .url sources; without it they are skipped with a note (the only network step)")
    ap.add_argument("--show", default=None, type=Path, help="show folder holding config.toml, prompts/, voices/, scripts/ and out/ (default: $PODGEN_SHOW, else ~/podcasts/default)")
    ap.add_argument("--config", default=None, type=Path, help="config file (default <show>/config.toml)")
    ap.add_argument(
        "--engine",
        default=None,
        choices=list(engines.ENGINES),
        help=render_only("the render's engine for both hosts (default: each host's own engine, else [render] engine_default in config.toml)"),
    )
    ap.add_argument("--out", default=None, type=Path, help=render_only("the render's output folder (default <show>/out)"))
    ap.add_argument("--name", default=None, help=render_only("the render's output file stem (default: date-script-engine-voices-HHMM)"))
    ap.add_argument("--keep-turns", action="store_true", help=render_only("keep the per-turn wavs"))
    ap.add_argument("--copy-to", default=None, type=Path, help=render_only("also copy the mp3 (or wav) and its script here"))
    for flag, gate in (
        ("--allow-structure-fail", "structure"),
        ("--allow-slop", "slop"),
        ("--allow-rubric-fail", "rubric"),
        ("--allow-ungrounded", "grounding"),
    ):
        ap.add_argument(flag, action="store_true", help=render_only(f"render even if the {gate} gate fails (the bypass is recorded in the log)"))
    ap.add_argument(
        "--first-render-ok",
        action="store_true",
        help=render_only("render a full script on an engine that has not yet rendered the --fixture sample here"),
    )
    ap.add_argument(
        "-n",
        "--dry-run",
        action="store_true",
        help="never run a model writer or write a script" + ("" if is_write else "; plan the render with `podgen render --dry-run`"),
    )
    ap.add_argument(
        "--json",
        action="store_true",
        help="write one JSON object to stdout" + ("" if is_write else "; when the script is missing, the write step's (a render prints its JSON log either way)"),
    )
    return ap


# Flags `podgen write` refuses: they only mean something to a render, which write never runs.
RENDER_ONLY = (
    "engine", "out", "name", "keep_turns", "copy_to", "allow_structure_fail", "allow_slop",
    "allow_rubric_fail", "allow_ungrounded", "first_render_ok",
)


def main(argv: list[str] | None = None, prog: str = "podgen run") -> int:
    """Parse, then run. The machine lock is taken only around a model load (a model writer or
    the render), so --help, a usage error and the manual write step never touch it."""
    ap = build_parser(prog)
    args = ap.parse_args(argv)
    try:
        args.outline = outline_questions(args.questions, args.question)
    except ValueError as e:
        ap.error(str(e))
    if prog.endswith("write"):
        given = ["--" + f.replace("_", "-") for f in RENDER_ONLY if getattr(args, f)]
        if given:
            ap.error(f"{', '.join(given)} only apply to a render; podgen write never renders. Use podgen run or podgen render")
    return run_args(args)


def outline_questions(questions_file: Path | None, questions: list[str]) -> list[str]:
    """The user's questions, the file's lines first, then each --question. Raises ValueError naming the problem.

    They are recorded in the frontmatter joined by " | ", so a question may not hold a bar.
    """
    found = []
    if questions_file is not None:
        try:
            lines = questions_file.expanduser().read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError) as e:
            raise ValueError(f"--questions: cannot read {questions_file}: {e}; pass a text file with one question per line") from e
        found = [line.strip() for line in lines if line.strip()]
        if not found:
            raise ValueError(f"--questions: {questions_file} holds no questions; write one per line")
    found += [q.strip() for q in questions if q.strip()]
    for q in found:
        # A line break would let a question write its own frontmatter key, which the gates trust.
        if len(q.splitlines()) != 1 or not q.isprintable():
            raise ValueError(f"a question must be one line of plain text, with no line break or control character: {q!r}")
        if "|" in q:
            raise ValueError(f"a question may not contain '|', which separates them in the script's frontmatter: {q!r}")
    return found


def locked(step: str, fn, *fn_args):
    """Call fn under the machine lock. Returns (exit code, None) when the lock is refused."""
    try:
        with guard.single_instance():
            return 0, fn(*fn_args)
    except guard.Busy as e:
        print(f"{step}: {e}", file=sys.stderr)
        return exits.BUSY, None
    except guard.Denied as e:
        print(f"{step}: {e}", file=sys.stderr)
        return exits.DENIED, None


def run_args(args: argparse.Namespace) -> int:
    config_path = (args.config.expanduser() if args.config else paths.show_config(args.show)).resolve()
    cfg = render.open_config(config_path, None, "write")
    if isinstance(cfg, int):
        return cfg
    root = Path(cfg["_root"])
    scripts_dir = root / "scripts"
    episode = args.episode or cfg["episode"]["default"]

    # The mode decides the brief, the word budget and, later, the rubric weights, so it is
    # resolved before any source file is opened: an unavailable mode refuses without reading
    # or writing anything.
    try:
        mode = modes.load(args.mode or cfg["mode"]["default"], cfg)
    except modes.ModeUnavailable as e:
        print(f"mode unavailable: {e}", file=sys.stderr)
        return exits.MODE

    resolved: dict[str, list[Path]] = {}
    for label, given in (("source", args.source), ("context", args.context)):
        try:
            resolved[label] = resolve_sources(given, recursive=args.recursive) if given else []
        except SourceError as e:
            print(f"no {label}: {e}", file=sys.stderr)
            return exits.NO_SOURCE
    source_files, context_files = resolved["source"], resolved["context"]
    both = {f.resolve() for f in source_files} & {f.resolve() for f in context_files}
    if both:
        first = next(f for f in source_files if f.resolve() in both)
        print(
            f"no source: {first} is given as both --source and --context; name it once, as a source if the "
            "episode is about it, else as context",
            file=sys.stderr,
        )
        return exits.NO_SOURCE
    fetch = sources.default_fetch if args.fetch else None
    max_words = int(cfg.get("sources", {}).get("max_words", sources.DEFAULT_MAX_WORDS))
    # Over the cap, the user's questions choose which sources the writer sees; each one left out is named.
    source_files, left_out = select_by_questions(source_files, args.outline, max_words)
    for f, why in left_out:
        print(f"sources: left out {printable(f.name)}: {why}", file=sys.stderr)

    try:
        fmt = episode_format(cfg, args.format)
    except KeyError as e:
        print(f"bad config: {e}", file=sys.stderr)
        return exits.BAD_INPUT

    result: dict = {
        "mode": mode.spec.name,
        "format": fmt["name"],
        "sources": [str(s) for s in source_files],
        "context": [str(c) for c in context_files],
        "questions": args.outline,
        "cut": [{"source": str(f), "reason": why} for f, why in left_out],
        "max_words": max_words,
    }
    script, version = latest_script(args.date, episode, scripts_dir)
    if script is None or args.new_version:
        target = scripts_dir / (f"{args.date}-{episode}.md" if version == 0 else f"{args.date}-{episode}-v{version + 1}.md")
        # Built once: a .url source is fetched at most once per run, and the instruction and
        # the writer see the same text.
        try:
            # Context goes after the sources, so a cap cuts background before the subject.
            writer_input = build_writer_input([*source_files, *context_files], fetch, max_words)
            counted = source_words(writer_input, context_files)
            budget = episode_budget(cfg, mode, fmt, LENGTH_SCALE[args.length], counted)
            frontmatter = script_frontmatter(
                args.date, episode, mode.spec.name, source_files, budget, fmt["name"], context_files, args.outline
            )
            instruction = write_instruction(
                target,
                source_files,
                context_files,
                cfg,
                mode,
                fmt,
                LENGTH_SCALE[args.length],
                args.focus,
                writer_input,
                counted,
                budget,
                frontmatter,
                args.outline,
            )
        except SourceError as e:
            print(f"no source: {e}", file=sys.stderr)
            return exits.NO_SOURCE
        except modes.ModeUnavailable as e:
            # A length strategy missing a config key only shows up here, once it is asked
            # for a budget; it is still a mode failure and refuses the same way.
            print(f"mode unavailable: {e}", file=sys.stderr)
            return exits.MODE
        print(instruction, file=sys.stderr)
        writer_name = args.writer or cfg.get("writer", {}).get("default", "manual")
        result.update(
            script=str(target),
            exists=False,
            writer=writer_name,
            budget_words=budget,
            source_words=counted,
            brief=str(mode.brief),
            frontmatter=frontmatter,
            instruction=instruction,
        )

        def missing(code: int) -> int:
            if args.json:
                print(json.dumps(result, indent=2))
            return code

        # The registry decides whether anything can be written here; the instruction above is
        # what a person or an in-session agent needs either way. `manual` raises ScriptNotWritten
        # at once, which is exit 5. Any other writer produces the script, it is saved, and the run
        # continues to the gates as though the file had been dropped in by hand; a writer that
        # cannot do that is exit 19, so a caller can tell waiting from failure.
        try:
            writer = writers.load(writer_name)
        except writers.WriterUnavailable as e:
            print(f"writer unavailable: {e}", file=sys.stderr)
            return missing(exits.WRITER_FAILED)
        if args.dry_run:
            print(f"pipeline: dry run, the {writer_name} writer was not run and no script was written", file=sys.stderr)
            return missing(exits.SCRIPT_MISSING)
        spec = writers.WRITERS.get(writer_name)

        def write_script() -> str:
            return writer.write(
                build_brief(cfg, mode, fmt, args.focus, budget, context_files, args.outline),
                writer_input,
                budget,
                model_id=cfg.get("writer", {}).get(f"{writer_name}_model"),
                options=cfg.get("writer", {}),
            )

        try:
            # Only a writer that holds a model takes the machine lock; `manual` loads nothing.
            code, text = locked("pipeline", write_script) if spec and spec.resident_gb else (0, write_script())
        except writers.ScriptNotWritten as e:
            print(str(e), file=sys.stderr)
            return missing(exits.SCRIPT_MISSING)
        except writers.WriterUnavailable as e:
            print(f"the {writer_name} writer failed: {e}", file=sys.stderr)
            return missing(exits.WRITER_FAILED)
        if code:
            return code
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"{frontmatter}\n{text.lstrip()}", encoding="utf-8")
        try:
            parse_script(target.read_text(encoding="utf-8"))
        except ScriptError as e:
            print(f"the {writer_name} writer produced a script that does not parse: {e}", file=sys.stderr)
            print(f"it is saved at {target} so it can be read and fixed", file=sys.stderr)
            return missing(exits.WRITER_FAILED)
        print(
            f"pipeline: {writer_name} wrote {target.name}"
            + (" (the brief and the sources left this machine)" if spec and spec.leaves_machine else ""),
            file=sys.stderr,
        )
        script, version = target, (version + 1 if version else 1)
        result.update(exists=True, written_by=writer_name)

    if args.write_only:
        result.update(script=str(script), exists=True, version=version)
        if not args.json:
            print(f"script exists: {script}", file=sys.stderr)
        print(json.dumps(result, indent=2) if args.json else script)
        return exits.OK

    print(
        f"pipeline: {len(source_files)} source(s), mode {mode.spec.name}, script {script.name} (v{version})",
        file=sys.stderr,
    )
    # The same config file the write step read, whatever it is named.
    render_args = ["--script", str(script), "--config", str(config_path)]
    for flag in ("engine", "out", "name", "copy_to"):
        if getattr(args, flag):
            render_args += ["--" + flag.replace("_", "-"), str(getattr(args, flag))]
    for flag in ("allow_slop", "allow_rubric_fail", "allow_ungrounded", "allow_structure_fail", "first_render_ok", "keep_turns"):
        if getattr(args, flag):
            render_args.append("--" + flag.replace("_", "-"))
    # --mode is not forwarded: the render resolves the mode from the script's own frontmatter.
    if args.dry_run:
        return render.run(render_args + ["--dry-run"])
    code, rendered = locked("pipeline", render.run, render_args)
    return code or rendered


if __name__ == "__main__":
    sys.exit(main())
