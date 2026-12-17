# Agent and contributor guide

`podcaster` is a local two-host podcast generator for Apple Silicon. It takes source text,
writes or receives a `[S1]`/`[S2]` dialogue script, gates the script, and renders it to wav
and mp3 with built-in or open-weight voices. Usage is in the README.

If a local, untracked `tasks/` folder exists, read `tasks/todo.md` and `tasks/machines.md`
first. They hold the current state and machine-specific notes.

This repo's project vault is `kb/`; graduated docs are in `docs/`. The vault is local and
untracked like `tasks/`; `docs/research/` holds the studies the design draws on.

## Core rule: generic engine, customized at the edges

The package under `src/podcaster/` knows nothing about any subject, person, voice or episode.
Everything that makes one podcast differ from another lives in a show folder outside the repo:

- `config.toml`: voices per host, speeds, gaps, model ids, budgets, formats, modes, gates.
- `voices/voices.toml`: the voice pool.
- `prompts/`: shared rules, one persona per host, one brief per mode.
- `in/`, `scripts/`, `out/`: sources, scripts and renders.

Test for every change: could someone run `podgen init ~/podcasts/theirs`, edit those files,
and get their own podcast without touching a `.py` file? If not, the change is in the wrong
layer. No subject names, personal references, voice ids or prompt text in code.

## Working rules

- Python 3.12 via uv, project-local `.venv`.
  `uv sync`, then `uv run python -m unittest discover -s tests -v`.
- Users install a tagged release with a regular `uv tool install git+...@v<version>`, never an
  editable install, so nothing at run time may depend on the source tree.
- Branches, versions and releases follow these rules; the README's Development section has
  the commands.
  - Work lands on `develop`, the default branch, by pull request.
  - `develop` carries a dev version (`X.Y.Z.devN`); CI's `dev-version` job refuses one without it.
  - `main` changes only by a release PR from `develop`: `uv version --bump stable`, CHANGELOG's
    Unreleased becomes the version, then a merge commit titled `Release: v<version> <summary>`.
    CI's `version` job requires a final version above `main`'s, and its `release` job tags and publishes.
  - CI pins uv 0.13.13, and `[tool.uv] required-version` holds the same range.
- `constraints.txt` is `uv.lock`'s run-time pins (`uv export ... --no-dev`, command in the README).
  Installs pass it with `-c`, because `uv tool install` ignores the lock. Regenerate it with every
  lock change, including after Dependabot merges; the release PR's CI refuses a stale one.
- In this clone, run `uv run podgen ...` for the working tree. The installed `podgen` is the last
  release, which other projects use.
- podgen refuses at startup (exit 17) on anything but macOS on Apple Silicon. That check lives
  in `cli.dispatch`, because a remote install skips any install script.
- Tests never download a model, render audio, reach the network, or touch `~/podcasts` or
  `~/.podcaster`. `tests/support.py` points the run at a temporary show, `PODGEN_HOME` and
  marker folder; any test that drives a `main()` imports it.
- `src/podcaster/paths.py` owns every location: the packaged template, fixture and linter,
  podgen's own state under `$PODGEN_HOME` (default `~/.podcaster`: the lock and the
  first-render markers), and show resolution (`--show`, then `$PODGEN_SHOW`, then
  `~/podcasts/default`).
- The command line follows the cli-design standard: `src/podcaster/exits.py` is the one table
  of exit codes (2 is a usage error only), stdout holds the result and stderr everything else,
  arguments are parsed before the lock, and new commands get `--help` examples, `--json` where
  a program reads the result, and `--dry-run` where they write. The README's exit-code table
  is tested against `exits.py`.
- Renders and writers never reach the network. `engines.hold_offline()` sets Hugging Face's
  offline switch before any model library imports, and a model missing from the cache is
  refused (exit 13) naming `podgen download`, the only command that fetches models.
- Engines and writers live in memory-gated registries (`engines/`, `writers/`), modes in
  `modes/`. New ones register there, never inside `pipeline.py` or `render.py`.
- Relative paths in a show's config resolve against the show folder and are confined to it;
  only a script's `sources:` and `context:` may also point anywhere under home. Model ids
  must be in `mlx-community/`. The slop linter and the fixture are not configurable.
- A script's `sources:` and `context:` frontmatter is written `~/...` for anything under home
  and absolute otherwise. Never write a path relative to the working directory.
- Six checks run before audio, each with its own exit code: structure (12), slop (3),
  rubric (6), grounding (7), memory preflight (8), fixture-first (9).
  `--allow-slop` is for a verbatim quote, with the reason stated.
- One model-loading run at a time per machine, enforced by `guard.py` with a lock at
  `$PODGEN_HOME/podgen.lock` (exit 11), taken only around a model load. Agents: run
  `pgrep -fl "podgen|mlx_lm"` before starting a
  render, never start a second one, and never background a model load you will not watch.
- Output names carry the date, script, engine, both voices and a time; nothing overwrites.
- Examples, fixtures and tests use synthetic material only. The shipped examples describe
  a fictional volunteer weather station.
- Prose in docs, prompts, scripts and commits: no em dashes, no emoji, American spelling.

## Ask first

- Any dependency beyond mlx-audio, misaki (with espeakng-loader, num2words, phonemizer-fork and
  spacy, the parts of its `en` extra Kokoro uses; the extra itself pulls in torch), spaCy's
  en_core_web_sm, pypdf, trafilatura and the optional mlx-lm.
- Changing the `[S1]`/`[S2]` tag format.
- Adding an RSS, upload or hosting step.
- Pulling a model outside the Hugging Face `mlx-community` namespace.
