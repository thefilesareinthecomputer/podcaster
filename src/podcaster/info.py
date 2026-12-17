"""Show the settings podgen would use and where each came from: the show, its state folder,
the Hugging Face cache, and for each engine whether this Mac can run it and whether its
model is downloaded.

Reads only. It never creates the default show, never takes the lock and never reaches the
network: the model check reads the local cache.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from importlib.metadata import version
from pathlib import Path

from podcaster import download, engines, exits, paths, render

EXAMPLES = """examples:
  podgen info
  podgen info --show ~/podcasts/history --json

stdout: `key: value` lines, or with --json one object with version, show, home, hf_cache,
engines and writer. A show with no config.toml yet is reported, with exit 0; a config that
cannot be read or parsed is reported and exits 1.
"""


def build_parser(prog: str = "podgen info") -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog=prog,
        description=__doc__,
        epilog=f"{EXAMPLES}\n{exits.help_table('info')}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    render.add_show_choice(ap)
    ap.add_argument("--json", action="store_true", help="write one JSON object to stdout")
    return ap


def gather(show: Path | None, config: Path | None) -> dict:
    root, show_from = paths.show_source(show)
    config_path = (config or root / "config.toml").expanduser()
    cfg: dict = {}
    config_error = None
    if config_path.exists():
        try:
            cfg = render.load_config(config_path)
        except (KeyError, OSError, render.ConfigError) as e:
            config_error = str(e.args[0] if e.args else e)
    machine_gb = engines.machine_memory_gb()
    runnable = set(engines.available_on_this_machine(machine_gb))
    from huggingface_hub import constants  # imported after main() holds the hub offline

    engine_rows = {}
    for name, spec in engines.ENGINES.items():
        repo = engines.model_id(name, cfg) if spec.default_model else None
        revisions = {repo: engines.model_revision(name, cfg)} if repo else {}
        revisions.update({r: engines.pinned(r) for r in spec.extra_repos})
        engine_rows[name] = {
            "runs_on_this_mac": name in runnable,
            "needs_gb_mac": spec.min_memory_gb,
            "models": {r: bool(download.cached(r, rev)) for r, rev in revisions.items()},
            "revisions": revisions,
            "first_render_recorded": (paths.FIRST_RENDER_DIR / name).exists(),
        }
    writer_repo = cfg.get("writer", {}).get("mlx_lm_model")
    writer_rev = engines.pinned(writer_repo, cfg.get("writer", {}).get("mlx_lm_revision")) if writer_repo else None
    return {
        "version": version("podcaster"),
        "show": {
            "path": str(root),
            "from": show_from,
            "config": str(config_path),
            "config_exists": config_path.exists(),
            "config_error": config_error,
        },
        "home": {
            "path": str(paths.STATE),
            "from": f"${paths.HOME_ENV}" if os.environ.get(paths.HOME_ENV) else "default",
            "lock": str(paths.LOCK_FILE),
        },
        "hf_cache": constants.HF_HUB_CACHE,
        "machine_memory_gb": machine_gb,
        "engine_default": cfg.get("render", {}).get("engine_default"),
        "engines": engine_rows,
        "writer": {
            "default": cfg.get("writer", {}).get("default", "manual"),
            "mlx_lm_model": writer_repo,
            "mlx_lm_model_cached": bool(download.cached(writer_repo, writer_rev)) if writer_repo else None,
            "mlx_lm_revision": writer_rev,
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    if args.config and not args.config.expanduser().is_file():
        # A missing show is a state worth reporting; a --config naming no file is a typo.
        ap.error(f"--config {args.config} is not a file")
    os.environ.update(engines.OFFLINE_ENV)
    data = gather(args.show, args.config)
    if args.json:
        print(json.dumps(data, indent=2))
    else:
        show, home = data["show"], data["home"]
        lines = [
            f"version: {data['version']}",
            f"show: {show['path']} (from {show['from']})",
            f"config: {show['config']}" + ("" if show["config_exists"] else " (missing; run podgen init on the show folder)"),
            f"home: {home['path']} (from {home['from']}; holds the lock and the first-render markers)",
            f"hf_cache: {data['hf_cache']}",
            f"machine_memory_gb: {data['machine_memory_gb']}",
            f"engine_default: {data['engine_default']}",
        ]
        for name, row in data["engines"].items():
            models = ", ".join(
                f"{r}@{(row['revisions'][r] or 'unpinned')[:12]} {'downloaded' if ok else 'not downloaded'}"
                for r, ok in row["models"].items()
            )
            lines.append(
                f"engine {name}: {'runs here' if row['runs_on_this_mac'] else f'needs a {row['needs_gb_mac']}GB Mac'}"
                f"; first render {'recorded' if row['first_render_recorded'] else 'not recorded'}"
                + (f"; {models}" if models else "; no model")
            )
        writer = data["writer"]
        lines.append(f"writer: {writer['default']}")
        if writer["mlx_lm_model"]:
            lines.append(
                f"writer mlx_lm: {writer['mlx_lm_model']} "
                f"{'downloaded' if writer['mlx_lm_model_cached'] else 'not downloaded'}"
            )
        print("\n".join(lines))
    if data["show"]["config_error"]:
        print(f"bad config: {data['show']['config_error']}", file=sys.stderr)
        return exits.BAD_INPUT
    return exits.OK


if __name__ == "__main__":
    sys.exit(main())
