# Changelog

What each release changes, newest first. Work merged into `develop` goes under Unreleased;
the release PR into `main` turns that heading into the version.

## Unreleased

- CI: a push to `develop` starts no workflow run. The checks run on every pull request, and the tag job runs after the merge into `main`.

## v0.6.1 - 2026-12-17

- `podgen write` and `podgen run` take `--question TEXT` (repeatable) and `--questions FILE`: your own
  questions become the episode's outline, in your order. Each question is one line of plain text. The script records them as `questions:`
  and the structure gate (exit 12) refuses a script whose `# q:` lines are not those questions.
- When the sources pass `[sources] max_words` and questions are given, the questions choose the
  sources: each file is scored per question by how many of its words the file and its path hold,
  the questions take turns picking their best file until the cap, and every file left out is named
  on stderr and in `--json`'s new `cut` list (with `max_words` and `source_words`). Without
  questions the cap cuts as before. Sources that share a file name, such as a codebase's
  `__init__.py` files, are now marked by the shortest path that tells them apart instead of refused.
- A `--source` folder inside a git repository is now read as code: every file git tracks under it,
  subfolders included and of any suffix, each skip named on stderr: lockfiles, vendored or generated
  folders, files named like secrets or keys or under a secrets folder, files whose first 8 KiB hold
  a private key block or a common token prefix, link lists, files over 1 MB, binaries, symlinks, and
  anything that resolves outside the folder. The secret checks are best effort. git runs with the
  repository's fsmonitor and hooks turned off, so a folder's own config runs nothing. A notes
  folder that sits inside a git repository is read this way too; one git tracks nothing under is
  read as a plain folder, and says so. A folder outside git is read as before, and the files it
  leaves out (such as code) are now named. A file of an unknown suffix named directly is read as
  text instead of as a list of URLs.
- The slop gate also runs a dialogue tells check (`script_tells.py`) and fails, exit 3, on what the
  writing rules ban by name and the vendored linter missed: a bare "Exactly." or "Absolutely.",
  stock lines and teasers ("here's the thing", "nobody saw it coming"), and show furniture
  ("welcome back", "thanks for listening"). `--allow-slop` bypasses it as before.
- `metrics` (render log and `check --json`) gains `top_opener`, `turn_length_cv` and
  `contrast_count`; plain `podgen check` now prints the metrics line. Logged, not gated.
- The rubric's address axis reads which pronouns mean the listener from a show's
  `[rubric] listener_pronouns`. The template leaves it empty, so a new show's address axis checks
  nothing and its report says so. A show that relied on the built-in he/him/his sets
  `listener_pronouns = ["he", "him", "his"]` to keep the check.
- The template's prompts no longer give every episode one shape: no required opening scene or
  last-two-turn payoff, devices on a budget, the second host no longer the skeptic by default,
  and examples that open differently and model none of the banned tells. The briefs carry only
  what is particular to their mode; the shared craft is in `rules.md`. Each format opens and ends
  its own way, and a new `walkthrough` format takes a book or a paper in the author's order.
  Existing shows keep their own prompts and formats; copy from a fresh `podgen init` to adopt.
- `podgen write`'s instruction for a person or agent writing the script now names the show's
  rules file and both persona files beside the mode's brief, since the template's briefs no longer
  repeat the shared rules.
- A `[render]` or `[rubric]` written as a plain value instead of a table is a config error
  (exit 1) naming the table, instead of a traceback.
- `tools/narrative_compare.py` (development only, not installed) compares two sets of scripts on
  tells, slop findings, opening kinds, the second turn and outline questions, and checks a folder
  of blind A/B pairs.

## v0.6.0 - 2026-12-16

- The render log and `podgen check --json` list the `context` files the script's frontmatter
  names; `check --json` also lists the `sources`.
- `[render] mp3_bitrate` must be a rate like `"96k"`; anything else is a config error (exit 1)
  before a render starts.
- A mode that skips the grounding gate no longer checks whether a listed path outside the show and
  home exists; it names such a path as outside instead of found or not found.
- `podgen render` runs the script gates before loading an engine, so on a Mac too small for the
  engine a broken script reports its gate failures instead of only the memory refusal.
- New exit code 18: the mp3 encode failed after the render. The wav is kept, the render log is
  written with it as the deliverable, and the ffmpeg command to encode it is printed. It used to
  exit 16, an unexpected fault.
- New exit code 19: a model writer could not load, failed, or wrote a script that does not parse.
  Exit 5 now means only that no script exists yet (the manual writer's wait), so a caller can tell
  waiting from failure.
- Every episode is loudness-normalized to `[render] loudness_lufs` (-16 LUFS by default) with
  ffmpeg's `loudnorm` before the mp3 is made. The render log's `loudness` records the target and
  whether it ran; without ffmpeg it is skipped with the reason.
- An outline question can carry a size: `# q(short): ...` or `# q(long): ...`, with a plain
  `# q: ...` as medium. The brief tells the writer how the word budget divides between them, by
  the weights in a show's new `[outline]` table (1, 2 and 3 unless set). A size other than those
  three fails the structure gate.
- `podgen check` and the render log measure the script against that plan: per question, the
  words and turns spoken under its inline `# q` mark, its share of the script, its planned share
  and whether it was marked. `check --json` gains a `metrics` object (the render log's measures,
  now with `sections`), and plain `check` prints a `sections:` line to stderr. Logged, not gated.
- `metrics` gains `longest_statement_run`, the longest run of turns with no question, and, where
  the mode's grounding gate reads the sources (digest today), `coverage`: per source its
  checkable facts, how many the script speaks, and the share. Elsewhere `coverage` is null and
  `coverage_reason` says why. Logged, not gated.
- `podgen write` and `podgen run` take `--context PATH...` for background material. It is read
  and marked like a source after the sources, the brief names it as background the episode is
  not about, a scaled budget counts only the sources, the script records it as `context:`, and
  the grounding gate reads it beside the sources (under the same confinement). A file given as
  both a source and context is refused with exit 4.
- Release steps (README, Development): after a release `develop` moves to the next patch's dev
  version (`uv version --bump patch --bump dev`); the release's size is chosen in its release PR.
- `docs/research/` added: a study of how six reference projects build a podcast script, with
  what podcaster adopts, defers and declines.

## v0.5.0 - 2026-12-12

- `develop` is now the default branch; `main` takes changes only by a release PR from it.
- Adopted the uv tools SOP: `develop` carries a dev version between releases, CI pins uv
  0.13.13, `constraints.txt` is exported with `--no-dev`, and the clone install lane installs a
  tag straight out of the clone without a checkout.
- podgen refuses at startup with exit 17 on anything but macOS on Apple Silicon.
- Models are pinned to fixed commits: `podgen download` fetches them and every load asks for
  them. A show's own model needs `<engine>_revision` beside it. `podgen info` and `download`
  show each commit.
- CHANGELOG.md added; `.kg/`, `.claude/inbox/` and local settings files are gitignored.
- `--fetch` refuses every address that is not publicly routable. The old list of ranges let
  `0.0.0.0`, IPv4-mapped IPv6 loopback (`::ffff:127.0.0.1`) and carrier NAT addresses through;
  the downloader's own connect-time check, now covered by a test, blocked them all along.

## v0.4.2 - 2026-12-12

- Dropped torch (about 540 MB): misaki's `en` extra is replaced by the four parts Kokoro uses.
- Each release ships `constraints.txt`, and both install lanes pass it with `-c`, so installs get
  the versions the tests ran against. CI refuses a stale copy.

## v0.4.1 - 2026-12-11

- README documents both install lanes: from GitHub at a tag, and from a clone at the tag.

## v0.4.0 - 2026-12-11

- Renders and the mlx_lm writer never reach the network; `podgen download` is the only model fetch.
- New commands: `check`, `download`, `info`. `--json` and `--dry-run` where a program reads or
  writes; one exit-code table, with engine unavailable moved from 2 to 13.
- `PODGEN_HOME` holds the lock and the first-render markers.

## v0.3.0 - 2026-12-11

- Tagged releases on every PR into `main`, installed with a regular (non-editable)
  `uv tool install`. `render --fixture` and `--version` added.
- An engine that cannot run on this machine exits with its reason instead of a traceback.
