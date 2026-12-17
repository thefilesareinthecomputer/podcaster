<h1 align="center">podcaster</h1>

<p align="center">
  Turn your notes, PDFs and web pages into a two-host podcast episode, rendered on your Mac.
</p>

<p align="center">
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white">
  <img alt="Apple Silicon" src="https://img.shields.io/badge/Apple%20Silicon-MLX-000000?logo=apple&logoColor=white">
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-2EA44F">
</p>

<p align="center">
  <a href="#install"><b>Install</b></a> &nbsp;|&nbsp;
  <a href="#how-to-drive-this-repos-cli"><b>CLI</b></a> &nbsp;|&nbsp;
  <a href="#your-first-episode"><b>First episode</b></a> &nbsp;|&nbsp;
  <a href="#shows"><b>Shows</b></a> &nbsp;|&nbsp;
  <a href="#calling-it-from-an-agent-or-a-sandbox"><b>From an agent</b></a> &nbsp;|&nbsp;
  <a href="#troubleshooting"><b>Troubleshooting</b></a> &nbsp;|&nbsp;
  <a href="#reference"><b>Reference</b></a>
</p>

<br>

`podgen` is a command-line tool for Apple Silicon Macs, for anyone who wants a two-host audio episode made from their own material without sending it anywhere. It prints a brief for a dialogue script, checks the script you or an AI agent write against a set of gates, and renders it to wav and mp3 with two distinct voices.

It renders with macOS voices, [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M), or [Higgs Audio v2](https://huggingface.co/bosonai/higgs-tts-2-3b-base) with cloned voices, through [mlx-audio](https://github.com/Blaizzy/mlx-audio). Models download once, with `podgen download`. Renders run offline: they never contact Hugging Face or any other service.

It runs on an M1 MacBook Air with 16 GB of memory, where Kokoro renders a 30-minute episode in under four minutes.

## Install

You need:

- A Mac with Apple Silicon and macOS 26 or later.
- [uv](https://docs.astral.sh/uv/). Install it with `brew install uv`. It installs Python 3.12 if you don't have it.
- `ffmpeg`, for mp3 output, for leveling each episode's loudness and for the macOS voices. Install it with `brew install ffmpeg`.

Install a release. Every release is tagged `v<version>` on the [releases page](https://github.com/thefilesareinthecomputer/podcaster/releases). Without a clone, install straight from GitHub:

```bash
uv tool install git+https://github.com/thefilesareinthecomputer/podcaster@v0.5.0 \
  -c https://raw.githubusercontent.com/thefilesareinthecomputer/podcaster/v0.5.0/constraints.txt
podgen --version
```

From a clone, install the release tag straight out of it. Run this inside the clone; the checkout and any work in it stay as they are:

```bash
c="$(mktemp)" && git fetch --tags && git show v0.5.0:constraints.txt > "$c" && uv tool install --reinstall "git+file://$PWD@v0.5.0" -c "$c"; rm -f "$c"
```

The release's pins go to a private temp file, each step runs only if the one before it worked, and the temp file is removed either way.

- **Either way podgen runs from its own copy** in uv's tool folder, so the clone can change or move without affecting it.
- **podgen runs only on a Mac with Apple Silicon.** On anything else every command refuses at startup with exit 17 and says why; `--help` and `--version` still answer.
- **`-c constraints.txt` installs the tested versions.** `uv tool install` ignores `uv.lock` and would otherwise pick the newest version of every library. Each release's `constraints.txt` pins them to the versions its tests ran against.
- **Don't add `-e`.** An editable install runs from the clone, so a branch switch, an edit or a moved folder changes or breaks the tool, and agent harnesses that sandbox their tools refuse it.

Then fetch the default engine's model, about 390 MB, and render the sample script that ships with podgen:

```bash
podgen download
podgen render --fixture
```

1. The first run creates your default show at `~/podcasts/default`. See [Shows](#shows).
2. The wav, mp3, a copy of the script and a JSON log are written to `~/podcasts/default/out/`. The episode is normalized to -16 LUFS before the mp3 is made; `[render] loudness_lufs` in `config.toml` sets the target, and the log's `loudness` says whether it ran.
3. Each engine renders only this sample until it has finished one render on your Mac, so a new engine is never first tried on a full episode.

## How to drive this repo's CLI

`podgen <command> --help` prints each command's flags, examples and exit codes. `podgen --help` lists the commands.

| Command | What it does | Touches |
|---|---|---|
| `podgen write` | Prints the brief for one episode: instructions, word budget, frontmatter, source text and the path to write the script to. Exits 5 until the script exists, then 0 with its path. | reads |
| `podgen check` | Runs the four script gates (structure, slop, rubric, grounding) and prints one result per gate. Loads no model. | reads |
| `podgen render` | Gates a script and renders it. `--fixture` renders the bundled sample. `--dry-run` runs every check and prints the planned files without rendering. | writes `<show>/out/` |
| `podgen run` | `write`, then `render`, in one command: finds the day's script, gates it and renders it. | writes `<show>/out/` |
| `podgen download` | Fetches the models the show's engines use (`--engine`, `--writer` to choose). `--dry-run` says what is cached. The only command that downloads models. | writes the Hugging Face cache |
| `podgen info` | Shows the settings in effect and where each came from: the show, `PODGEN_HOME`, the cache, and per engine whether it runs here and whether its model is downloaded. | reads |
| `podgen init <folder>` | Makes a new show folder from the template, never overwriting. `--dry-run` lists what it would create. | writes the folder |
| `podgen shows [<parent>]` | Lists the show folders under a parent. | reads |

How to read what it prints:

- **stdout** holds the result: the render's JSON log, the gate results, a script path. Add `--json` to `write`, `run`, `check`, `download` or `info` for one JSON object.
- **stderr** holds everything said about the run: the brief, each gate's report, progress and errors.
- **The exit code** says what happened. 0 is success, 2 a usage mistake, and every other code names one reason, listed in [Exit codes](#exit-codes). An error message ends with the next thing to do.

## Your first episode

```bash
podgen write --source ~/notes/project --episode A
```

1. `podgen write` reads your sources and prints the brief to the terminal, ending with the exact path to write the script to. It exits with code 5, which means the script doesn't exist yet.
2. Write the script to that path, by hand or with an AI agent, following the brief. `podgen check --script <that path>` runs the gates without rendering.
3. Render it:

```bash
podgen run --source ~/notes/project --episode A
```

If a gate refuses the script, the message names the turn or line and the problem. Fix the script and run the same command again.

- **Sources** can be files or folders, anywhere on disk: `.md`, `.txt`, `.pdf`, `.html` and `.url` (a list of links, fetched only with `--fetch`). A folder inside a git repository is read as code: every file git tracks under it, skipping lockfiles, vendored code, files named like secrets and binaries, each named as it is skipped.
- **Episode names** are free labels used in file names. Scripts are saved as `<show>/scripts/<date>-<episode>.md`, dated today unless you pass `--date YYYY-MM-DD`. Pass the same `--date` if you finish a script after midnight.
- **Modes** pick the kind of episode. `briefing`, the default, is a two-host conversation about your material. `digest` summarizes documents, and its gate checks every number and name against them.
- **Shape and length.** `--format` picks `deep-dive` (default), `brief` (one host), `critique`, `debate` or `walkthrough` (a book or paper, in the author's order); each opens and ends its own way. `--length short` or `long` scales the word budget by 0.5 or 1.6. `--focus "..."` adds one instruction for this episode.
- **Your own questions.** `--question "..."` (repeat it) or `--questions FILE` (one per line) makes your questions the episode's outline, in your order, and the gate holds the script to them. When the sources pass `[sources] max_words`, the questions also choose which files the writer sees, and every file left out is named. For example, an episode about a codebase: `podgen write --source ~/code/project --question "How does a request reach the database?" --question "Where can it fail?"`.

<details>
<summary><b>What a script looks like</b></summary>

<br>

```
---
date: 2026-09-18
episode: A
mode: digest
format: deep-dive
sources: ~/notes/project/report.md
words: 185
---
# spine: the one question the whole episode answers
# q(long): the sub-question that gets the most room
# q: a sub-question of ordinary size
[S1] First host's line.
[S2] Second host's line.
```

- `podgen write` prints the frontmatter block. Copy it as given.
- `# spine:` names the question the episode answers. The rubric gate requires it.
- `# q:` lines are the outline, one sub-question each. They are optional unless your show sets `require_outline = true`.
  A line may carry a size, `# q(short):` or `# q(long):`, and a plain `# q:` is medium.
  The writer's brief states how the word budget divides between the questions, by the weights in `[outline]` in your `config.toml` (1, 2 and 3 unless you change them).
  Repeat a `# q` line directly above the turn that opens its scene, and `podgen check` measures the split: a `sections:` line on stderr, and `metrics.sections` in `--json` and the render log, give each question's words and turns against its planned share. It is measured, not gated.
- Every other line is one turn: the speaker tag, a space, then the line.
- [`src/podcaster/fixtures/short.md`](src/podcaster/fixtures/short.md) is a complete example, and your show's `prompts/rules.md` has the full writing rules.

</details>

## Shows

A show is a folder that holds one podcast: its settings, voices, prompts, scripts and renders. podcaster's own code holds none of that, so you can update it without touching your podcasts.

```
~/podcasts/default/
  config.toml          voices per host, speed, pauses, formats, modes, gates, model ids
  voices/voices.toml   the voices, each with its id for every engine
  prompts/             the writing rules, one persona per host, one brief per mode
  scripts/             your scripts
  out/                 renders: wav, mp3, script copy and JSON log
```

```bash
podgen init ~/podcasts/history      # make a new show from the template
podgen shows ~/podcasts             # list your shows
podgen run --show ~/podcasts/history --source ~/notes/history --episode A
```

`podgen` uses `--show` first, then `$PODGEN_SHOW`, then `~/podcasts/default`. Only the default show is created for you; run `podgen init` before using any other.

To make a different podcast, edit a show's prompts, voices and config. The code knows nothing about any subject or voice.

## Calling it from an agent or a sandbox

An AI agent working in another repository can make an episode from its own notes:

1. `podgen write --show <show> --source <notes> --episode <name> --json` exits 5 and prints one JSON object: the target `script` path, `budget_words`, the `frontmatter` and the full `instruction`.
2. The agent writes the script to that path. `podgen check --show <show> --script <path> --json` reports every gate at once, with the exit code of the first that failed, the `sources` and `context` files the script's frontmatter names, and the script's `metrics`: words per planned section, the longest run without a question, and per-source coverage.
3. `podgen run --show <show> --source <notes> --episode <name>` exits 0 when it renders, and prints the JSON log, with the audio and script paths, to stdout. `--copy-to <folder>` also copies the mp3 and its script into the agent's own folder.

For a sandboxed run:

- **No network needed.** Run `podgen download` once outside the sandbox. After that every command reads models from the local cache (`$HF_HOME`, default `~/.cache/huggingface`); grant the sandbox read access to its `hub` folder.
- **Writes stay where you point them.** Pass `--show` (or set `PODGEN_SHOW`) to a folder the sandbox may write. Set `PODGEN_HOME` to a writable folder too: it holds podgen's machine lock and first-render markers. Runs that see different `PODGEN_HOME` folders don't share the lock, so keep one per machine where you can.
- **A refusal says so.** A path the sandbox denies exits 14 naming the path; a GPU it denies exits 13. `podgen info` shows what the run would use.

## Troubleshooting

- **`command not found: podgen`.** Run `uv tool update-shell`, which adds uv's tool folder to the PATH in your shell's startup file, then open a new terminal window.
- **Exit code 13, engine unavailable.** The message says which of these it is:
  - A model file is not downloaded. Run the `podgen download` command the message prints.
  - Your Mac has less memory than the engine needs. Higgs needs a 24 GB Mac.
  - Kokoro and Higgs found no Metal device. This happens in a sandbox that blocks the GPU, or in a headless or virtual session. Use `--engine apple`, or run outside the sandbox.
  - The apple engine cannot find `say` or `ffmpeg` on PATH.
- **Exit code 9, "no successful render recorded".** That engine hasn't rendered on this Mac yet. Run `podgen render --fixture --engine <engine>`, then try again.
- **Exit code 8: free memory is too low.** Close some apps, or use a lighter engine with `--engine apple`.
- **Exit code 14, permission denied.** A sandbox or file permissions refused a path; the message names it. Point `--show`, `--out` or `PODGEN_HOME` at a folder the run may write.
- **Exit code 15, a download failed.** Check the network and run `podgen download` again; it resumes.
- **The macOS voices fail.** The default voices, "Evan (Enhanced)" and "Zoe (Premium)", need downloading first: **System Settings > Accessibility > Spoken Content > System Voice > Manage Voices**. Or set `apple_voice` in your show's `voices/voices.toml`.
- **No mp3, and the log shows `"mp3": null`.** `ffmpeg` is missing, so the loudness step was skipped too (the log's `loudness` says so). Install it with `brew install ffmpeg`.
- **Exit code 1, "bad config", with `--show`.** That show doesn't exist yet. Run `podgen init` on the folder first.

## Updating

An update is the install command from [Install](#install) with the new tag, then `podgen download` for any model the release changed:

```bash
uv tool install --reinstall git+https://github.com/thefilesareinthecomputer/podcaster@v<version> \
  -c https://raw.githubusercontent.com/thefilesareinthecomputer/podcaster/v<version>/constraints.txt
podgen download
```

- **From a clone**, run the clone lane's command with the new tag.
- **To roll back**, run the same command with an older tag.
- **`uv tool upgrade` does not update podgen.** A tag never moves, so it reports nothing to upgrade.
- **Always pass `-c`.** A reinstall without it silently drops every pin and picks the newest libraries.

Your shows are outside the install, so an update never touches them.

## Reference

### Engines

| Engine | What it is | Mac size | Free memory | Download |
|---|---|---|---|---|
| `apple` | macOS `say` with your installed voices | any | about 1.5 GB | none |
| `kokoro` | [`mlx-community/Kokoro-82M-bf16`](https://huggingface.co/mlx-community/Kokoro-82M-bf16), the default | 8 GB | about 3 GB | about 390 MB |
| `higgs` | [`mlx-community/higgs-audio-v2-3B-mlx-q8`](https://huggingface.co/mlx-community/higgs-audio-v2-3B-mlx-q8) and its audio tokenizer, one cloned voice per host | 24 GB | about 17 GB | about 6.2 GB |

- Pick an engine with `--engine`, or set `engine_default` in your show's `config.toml`. Fetch its model with `podgen download --engine <engine>`.
- Kokoro voices are ids such as `af_heart`, `af_nicole`, `bf_emma` or `am_adam`. The first letter is the accent (`a` American, `b` British), the second is `f` female or `m` male. `podgen download` fetches every Kokoro voice.
- Higgs clones each host from a clean mono clip of 5 to 15 seconds that you record. Put the clip in the show's `voices/` folder, then set `higgs_ref_audio` to its file name and `higgs_ref_text` to its exact transcript in `voices/voices.toml`.
- Kokoro reads punctuation as pacing. An ellipsis is the longest pause, a comma or spaced hyphen a short one, and markdown symbols are read aloud.

[docs/benchmarks.md](docs/benchmarks.md) has measured render times. [docs/engines/moss-ttsd.md](docs/engines/moss-ttsd.md) specifies a dialogue engine that is not built yet.

### Exit codes

| Code | Meaning |
|---|---|
| 0 | success |
| 1 | bad script or config |
| 2 | usage error: an unknown flag, a missing argument, or a value outside its choices |
| 3 | slop gate failed: formulaic AI prose |
| 4 | no usable source |
| 5 | no script yet: write it and rerun |
| 6 | rubric gate failed |
| 7 | grounding gate failed: a fact is not in the sources |
| 8 | not enough free memory |
| 9 | this engine has not finished a first render on this Mac |
| 10 | the mode cannot run (`synthesis` and `study-review` have no brief yet) |
| 11 | another podgen run is using the machine |
| 12 | structure gate failed |
| 13 | engine unavailable: a Mac with too little installed memory (8 is free memory), no Metal device, a missing tool, or a model not downloaded |
| 14 | a path podgen must read or write is denied (permissions or a sandbox) |
| 15 | a model download failed or could not start (network, a refused repo, or `HF_HUB_OFFLINE` set) |
| 16 | unexpected fault; set `PODGEN_DEBUG=1` for the traceback, and report it |
| 17 | this computer is not a Mac with Apple Silicon, which podgen needs |
| 18 | the mp3 encode failed after the render; the wav is kept and its path printed |
| 19 | the model writer could not load, failed, or wrote a script that does not parse |
| 130 | interrupted with Ctrl-C |
| 141 | the reader of stdout went away, as when the output is piped into `head` |

The gates run in this order: structure, slop, rubric, grounding, memory, first render. [docs/gates.md](docs/gates.md) explains each one and its bypass flag, such as `--allow-slop` for a verbatim quote.

### Options

| Option | Commands | What it does |
|---|---|---|
| `--source <paths>` | `write`, `run` | files or folders to read; `--recursive` includes subfolders |
| `--context <paths>` | `write`, `run` | background read like a source: the brief says the episode is not about it, a scaled budget leaves it out, the grounding gate reads it, and the script records it as `context:` |
| `--episode <name>` | `write`, `run` | the episode label, default `A` |
| `--date YYYY-MM-DD` | `write`, `run` | the script's date, default today |
| `--new-version` | `write`, `run` | write a fresh version instead of reusing the newest script |
| `--mode`, `--format`, `--length`, `--focus` | `write`, `run` | the kind, shape and length of the episode |
| `--fetch` | `write`, `run` | allow `.url` sources to be fetched |
| `--writer <name>` | `write`, `run` | `manual` (default) or `mlx_lm` |
| `--script <path>`, `--fixture` | `check`, `render` | the script to use, or the bundled sample |
| `--engine <name>` | `run`, `render`, `download` | `apple`, `kokoro` or `higgs` |
| `--show <folder>` | every command but `init`, `shows` | the show to use |
| `--copy-to <folder>` | `run`, `render` | also copy the audio and script here |
| `--out <folder>` | `render` | write the render here instead of the show's `out/` |
| `--name <stem>` | `render` | the output file name, without extension |
| `--keep-turns` | `render` | keep the per-turn wavs |
| `--first-render-ok` | `run`, `render` | skip the first-render check for this engine |
| `--dry-run`, `-n` | `run`, `render`, `download`, `init` | check and plan, change nothing |
| `--json` | `write`, `run`, `check`, `download`, `info` | one JSON object on stdout |

| Variable | What it sets |
|---|---|
| `PODGEN_SHOW` | the show when `--show` is not given |
| `PODGEN_HOME` | podgen's own state: the machine lock and first-render markers, default `~/.podcaster` |
| `PODGEN_DEBUG` | `1` prints the traceback of an unexpected fault |
| `HF_HOME` | the Hugging Face cache `download` fills and renders read, default `~/.cache/huggingface` |

### Memory

Only one `podgen` run loads a model at a time; a second one exits with code 11 instead of loading another. Before any audio, `podgen` checks that the engine's estimated memory plus 1 GB is free, and stops with code 8 if it isn't. Each turn streams to disk, so a long episode uses no more memory than a short one.

### Privacy and network

- **Renders and writers are offline.** They load models from the local cache with Hugging Face's offline switch held on for the whole process, so they never ask huggingface.co whether a newer model exists, and a model that is missing is refused rather than fetched.
- **Two commands use the network, only when you run them:** `podgen download` fetches models from `mlx-community/` on Hugging Face (weights, configs and tokenizer files; never Python files or pickles), and `--fetch` downloads the links in `.url` sources.
- **Models are pinned.** Each model is fetched and loaded at a fixed commit, so an update to a model repo never changes your renders. A new commit arrives only with a podgen release, and `podgen info` shows the commit of each model. A show that names its own model sets `<engine>_revision` beside it (see the comment in `config.toml`).
- **No telemetry.** podgen sends none, and sets `HF_HUB_DISABLE_TELEMETRY=1` for the libraries it loads.
- **Your material:** sources, scripts and renders stay in your show folder. Each render's JSON log records the source paths.
- **The writer:** the default `manual` writer sends nothing anywhere. If an AI agent writes your script, the brief goes wherever that agent sends its messages.

### Local writer (experimental)

`uv tool install --reinstall 'podcaster[mlx_lm] @ git+https://github.com/thefilesareinthecomputer/podcaster@v<version>'` adds `mlx_lm`, which writes the script on your Mac with a 4-bit model. Fetch the model with `podgen download --writer mlx_lm` and select it with `--writer mlx_lm`. It needs a 24 GB Mac with about 19 GB free, and its scripts are not yet good enough to replace writing them yourself.

### Development

```bash
uv sync
uv run python -m unittest discover -s tests -v
uv run podgen --help          # the working tree; the installed podgen stays on its release
```

The repo follows the uv tools SOP: one uv version (0.13.13, pinned in CI and in `pyproject.toml`'s `[tool.uv] required-version`), and the steps below.

**Branches.** Work lands on `develop`, the default branch. `main` changes only by a pull request from `develop`, and every merge into `main` is a release. A feature branch is deleted, locally and on GitHub, as soon as its pull request merges; `develop` and `main` are never deleted.

**Versions.** The version lives only in `pyproject.toml`.
- `develop` carries a dev release, for example `0.5.1.dev1`, so a build from it never reports a release's version. CI refuses a PR into `develop` without `.dev`.
- After each release, move `develop` to the next patch's dev release: `uv version --bump patch --bump dev`. That presumes nothing about the next release; its size (major, minor or patch) is chosen when the release PR is made.

**A release:**
1. On `develop`, set the release's number for the size chosen: `uv version --bump stable` for a patch (`0.5.1.dev1` -> `0.5.1`), `uv version --bump minor` or `--bump major` otherwise, or `uv version X.Y.Z`. Turn CHANGELOG's Unreleased heading into the version.
2. Do the manual release checks (a fixture render on this Mac) and record them in the release PR.
3. Open the PR from `develop` into `main`. CI requires a final version higher than `main`'s and a current `constraints.txt`.
4. Merge it with a merge commit and the subject `Release: v<version> <summary>`, never squash or rebase.
5. After the tests pass, CI tags `v<version>` and publishes the release. Release tags are protected: none can be deleted, moved or force-updated.
6. Back on `develop`, run `uv version --bump patch --bump dev`.

An urgent fix takes the same route. Revert or finish unready work on `develop`, fix it there, and release at once.

**`constraints.txt`** holds `uv.lock`'s run-time pins, for the `-c` in the install commands. Regenerate it whenever the lock changes, including after merging Dependabot's PRs, which update `uv.lock` but not `constraints.txt`:

```bash
uv export --format requirements-txt --no-hashes --no-dev --no-emit-project --all-extras --no-header --quiet -o constraints.txt
```

**Comparing two versions of the template.** `tools/narrative_compare.py` measures two folders of scripts written from the same material, one under each version of the prompts. It exits 0 only when the new set has no dialogue tells, no more than one slop finding beyond the old set, more kinds of opening, fewer stock second-turn replies, and every `# q:` line worded as a question. `--pairs DIR` checks a folder of blind A/B pairs and its `KEY.md` before a person reads them. It is a development tool and is not installed with podgen.

```bash
uv run python tools/narrative_compare.py old-scripts/ new-scripts/ --json
uv run python tools/narrative_compare.py --pairs pairs/
```

**A test build of `develop`** installs the working tree as the real `podgen`, from a clean tree (untracked files count). Its `podgen --version` shows the `.dev` version. Reinstall a tag from [Install](#install) to go back to the release.

```bash
test -z "$(git status --porcelain)" && uv tool install --reinstall . -c constraints.txt
```

The tests never download a model, render audio, or touch `~/podcasts` or `~/.podcaster`. The code is in `src/podcaster/`: `cli.py` is the command, `pipeline.py` writes, `render.py` gates and renders, `download.py` fetches models, `exits.py` holds the exit codes, and `paths.py` decides where everything lives. Engines, writers and modes each have a registry folder, and `template/` is what `podgen init` copies.

## Contributing

See [AGENTS.md](AGENTS.md) for how the code is organized and what a change needs.

## License

The code is [MIT](LICENSE). The models download separately and keep their own licenses: Kokoro is Apache-2.0. The Higgs MLX port is tagged Apache-2.0, but the original Higgs Audio v2 model lists its own license, so read [Boson AI's terms](https://huggingface.co/bosonai/higgs-tts-2-3b-base) before any commercial use.
