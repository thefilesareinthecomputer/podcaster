"""Download the models a show's engines and writer load, into the local Hugging Face cache.

This is the only command that reaches the network for models. Renders and the mlx_lm writer
load from the cache with Hugging Face held offline, so they never ask huggingface.co
anything; run this once per model, and again after changing a model id in config.toml.

With no --engine and no --writer it fetches what the show's hosts render with. Only
`mlx-community/` repos are fetched, each at a fixed 40-character commit: podgen's pin for its
default models, or `<engine>_revision` beside a model the show names itself. Weights,
configs and tokenizer files are fetched; Python files and pickles (`*.py`, `*.pth`) are not,
so nothing executable comes down.

Writes: the Hugging Face cache ($HF_HOME/hub, default ~/.cache/huggingface/hub), including
each fetched repo's refs/main, which is pointed at the pinned commit. Another tool on this Mac
that loads the same repo by name offline gets that commit too.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

from podcaster import engines, exits, guard, render

EXAMPLES = """examples:
  podgen download                          # what this show's hosts render with
  podgen download --engine kokoro --dry-run
  podgen download --engine higgs --writer mlx_lm --json

stdout: one line per repo, `<repo> <status> <path>`, status cached, downloaded, would
download or failed; with --json one object with a `repos` list. Progress goes to stderr.
Each request times out after $HF_HUB_DOWNLOAD_TIMEOUT seconds (huggingface_hub's default 10).
"""

# mlx-audio's own default patterns, minus code and pickles: mlx-audio and mlx-lm bring their
# own model code, and a `.py` or `.pth` from a model repo is something to run, not to load.
ALLOW_PATTERNS = ["*.json", "*.safetensors", "*.model", "*.tiktoken", "*.txt", "*.jinja", "*.jsonl", "*.yaml", "*.npz"]
TRUTHY = {"1", "true", "yes", "on"}
COMMIT = re.compile(r"[0-9a-f]{40}")


def build_parser(prog: str = "podgen download") -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog=prog,
        description=__doc__,
        epilog=f"{EXAMPLES}\n{exits.help_table('download')}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    ap.add_argument(
        "--engine",
        action="append",
        choices=list(engines.ENGINES),
        help="an engine whose models to fetch; repeat for more (default: the engines the show's hosts use)",
    )
    ap.add_argument("--writer", choices=["mlx_lm"], help="also fetch this writer's [writer] model")
    render.add_show_choice(ap)
    ap.add_argument("-n", "--dry-run", action="store_true", help="say what is cached and what would download; fetch nothing")
    ap.add_argument("--json", action="store_true", help="write one JSON object to stdout")
    return ap


def wanted(cfg: dict, engine_names: list[str] | None, writer: str | None) -> list[tuple[str, str, str]]:
    """(repo, what it is for, commit) triples, in a stable order, each repo once.

    Every repo is fetched at a fixed commit: podgen's pin for its default models, else the
    revision the show's config names beside the model. A model with neither is refused, since
    fetching a repo's latest commit is what the pins exist to prevent."""
    names = engine_names or list(dict.fromkeys(render.host_engines(cfg, None).values()))
    triples: list[tuple[str, str, str | None, str]] = []
    for name in names:
        spec = engines.ENGINES[name]
        if not spec.default_model:
            continue
        triples.append((engines.model_id(name, cfg), f"engine {name}", engines.model_revision(name, cfg), f"[render] {name}_revision"))
        triples += [(repo, f"engine {name}", engines.pinned(repo), "podgen's pin table") for repo in spec.extra_repos]
    if writer:
        wcfg = cfg.get("writer", {})
        repo = wcfg.get(f"{writer}_model")
        if not repo:
            raise KeyError(f"[writer] {writer}_model is not set in config.toml")
        triples.append((repo, f"writer {writer}", engines.pinned(repo, wcfg.get(f"{writer}_revision")), f"[writer] {writer}_revision"))
    seen: dict[str, tuple[str, str]] = {}
    for repo, why, revision, key in triples:
        if revision is None or not COMMIT.fullmatch(revision):
            # A branch or tag name would undo the pin, and refs/main must hold a commit.
            found = "none" if revision is None else repr(revision)
            raise KeyError(
                f"{repo} needs a pinned commit, and {key} is {found}; set it to the full 40-character "
                "commit hash to fetch, from the repo's history on Hugging Face"
            )
        seen.setdefault(repo, (why, revision))
    return [(repo, why, revision) for repo, (why, revision) in seen.items()]


def point_main_at(cache_dir: str, repo: str, revision: str) -> None:
    """Make the cache's refs/main for `repo` name the pinned commit.

    A library that loads a repo by name alone (mlx-audio fetches the Higgs codec that way)
    resolves it through refs/main, so pointing refs/main at the pin keeps that load on the
    pinned files too. The layout is huggingface_hub's documented cache structure."""
    from pathlib import Path

    refs = Path(cache_dir) / f"models--{repo.replace('/', '--')}" / "refs"
    refs.mkdir(parents=True, exist_ok=True)
    (refs / "main").write_text(revision)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if os.environ.get("HF_HUB_OFFLINE", "").strip().lower() in TRUTHY and not args.dry_run:
        print(
            "download: HF_HUB_OFFLINE is set in this environment, so nothing can be fetched; "
            "unset it for this command (renders hold themselves offline either way)",
            file=sys.stderr,
        )
        return exits.DOWNLOAD_FAILED
    cfg = render.open_config(args.config, args.show, "download")
    if isinstance(cfg, int):
        return cfg
    try:
        repos = wanted(cfg, args.engine, args.writer)
    except KeyError as e:
        print(f"bad config: {e.args[0]}", file=sys.stderr)
        return exits.BAD_INPUT
    outside = [r for r, _, _ in repos if not r.startswith(guard.MODEL_NAMESPACE)]
    if outside:
        print(
            f"bad config: {outside[0]} is outside {guard.MODEL_NAMESPACE}; only {guard.MODEL_NAMESPACE}* "
            "models are fetched, and changing that is an ask-first decision in AGENTS.md",
            file=sys.stderr,
        )
        return exits.BAD_INPUT
    if not repos:
        print("download: nothing to fetch; the engines selected use no model (apple uses macOS voices)", file=sys.stderr)
        return print_result(args, [], cache_dir=None)

    # Read once, at import: progress bars only on a terminal.
    if not sys.stderr.isatty():
        os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    from huggingface_hub import constants, snapshot_download
    from huggingface_hub.errors import LocalEntryNotFoundError

    results = []
    failed = 0
    for repo, why, revision in repos:
        entry = {"repo": repo, "for": why, "revision": revision, "status": "", "path": None}
        try:
            entry["path"] = snapshot_download(repo, revision=revision, allow_patterns=ALLOW_PATTERNS, local_files_only=True)
            entry["status"] = "cached"
        except LocalEntryNotFoundError:
            entry["status"] = "would download"
        if not args.dry_run and entry["status"] != "cached":
            print(f"download: fetching {repo} at {revision[:12]} ({why})", file=sys.stderr)
        if not args.dry_run:
            # Also for a cached repo: a partial earlier download is completed, and a current
            # one costs one metadata request per file.
            try:
                entry["path"] = snapshot_download(repo, revision=revision, allow_patterns=ALLOW_PATTERNS)
                point_main_at(constants.HF_HUB_CACHE, repo, revision)
                entry["status"] = "downloaded" if entry["status"] != "cached" else "cached"
            except Exception as e:  # noqa: BLE001 - every failure is reported by name and counted
                entry["status"] = "failed"
                entry["error"] = f"{type(e).__name__}: {e}"
                print(f"download: {repo} failed: {entry['error']}", file=sys.stderr)
                failed += 1
        results.append(entry)
    code = print_result(args, results, cache_dir=constants.HF_HUB_CACHE)
    if failed:
        done = len(results) - failed
        print(
            f"download: {failed} of {len(results)} repo(s) failed and {done} succeeded; "
            "check the network and rerun, which resumes",
            file=sys.stderr,
        )
        return exits.DOWNLOAD_FAILED
    return code


def print_result(args: argparse.Namespace, results: list[dict], cache_dir: str | None) -> int:
    if args.json:
        print(json.dumps({"dry_run": args.dry_run, "hf_cache": cache_dir, "repos": results}, indent=2))
    else:
        for entry in results:
            print(f"{entry['repo']}@{entry['revision'][:12]} {entry['status']} {entry['path'] or '-'}")
    return exits.OK


def cached(repo: str, revision: str | None = None) -> str | None:
    """The local snapshot path for `repo` at `revision` (else podgen's pin), or None. Reads the cache only."""
    os.environ.update(engines.OFFLINE_ENV)
    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import LocalEntryNotFoundError

    try:
        return snapshot_download(
            repo, revision=engines.pinned(repo, revision), allow_patterns=ALLOW_PATTERNS, local_files_only=True
        )
    except LocalEntryNotFoundError:
        return None


if __name__ == "__main__":
    sys.exit(main())
