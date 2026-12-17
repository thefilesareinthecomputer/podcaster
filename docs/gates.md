# Gates

Every render runs these checks in order before any audio is produced.
Each has its own exit code and its own bypass flag.
A bypass is recorded in the render's JSON log.

The first four read only the script, its config and its sources.
`podgen check` runs those four alone, with no model and no lock, and reports every one even after one fails.
`podgen render --dry-run` runs all six and prints the planned files without rendering.

| # | gate | checks | exit | bypass |
|---|---|---|---|---|
| 1 | structure | hosts, turn share, turn length, banned artifacts | 12 | `--allow-structure-fail` |
| 2 | slop | formulaic AI prose | 3 | `--allow-slop` |
| 3 | rubric | spine, turn length band, listener address | 6 | `--allow-rubric-fail` |
| 4 | grounding | facts in the script appear in the sources | 7 | `--allow-ungrounded` |
| 5 | memory preflight | enough free memory for the engine | 8 | none |
| 6 | fixture-first | the engine has completed one render here | 9 | `--first-render-ok` |

## Structure

Settings live in `[gate]` in `config.toml`.

- Every host of the chosen format must speak.
  Two-host formats need at least 30 percent of turns per host (`min_turn_share`).
  A one-host format fails on any `[S2]` turn.
- No turn may run over 120 words (`max_turn_words`).
- A script whose frontmatter records `questions:` (written with `podgen write --question` or `--questions`) must carry exactly those questions as its outline, in that order. Case, spacing, a size mark and a final question mark aside, any difference fails and the first one is named.
- `# q:` outline lines are required only when `require_outline = true`.
  The shipped config sets it to `false`.
- An outline line may carry a size: `# q(short):`, `# q(medium):` or `# q(long):`.
  Any other size fails, because a size with no weight cannot take a share of the budget.

Failures print with turn numbers.

## Slop

`src/podcaster/vendor/slop_check.py` lints every script.

- Non-keyboard characters, filler and the other mechanical classes fail.
- "X, not Y" antitheses fail above `max(2, words / 400)` per script.
- Handwave words warn but do not fail.

The gate also runs podcaster's own dialogue tells check, `src/podcaster/script_tells.py`, and every finding it makes fails.
It catches what the writing rules ban by name and the linter misses: a bare "Exactly." or "Absolutely.", stock lines and teasers such as "here's the thing" or "nobody saw it coming", and show furniture such as "welcome back" or "thanks for listening".
Like the linter, its list is not configurable.

`--allow-slop` is meant for a verbatim quote. State the reason when you use it.

The linter is a single stdlib-only file vendored from the author's
ai-slop-magic-eraser skill, MIT licensed. It ships in the package and is not configurable,
so a show's config cannot name a different file for the gate to run.
To check a script before rendering, run `python src/podcaster/vendor/slop_check.py <script>`.
To refresh it, copy the upstream file over it and restore the attribution comment lines.
Do not edit it in place.

## Rubric

`src/podcaster/script_rubric.py` scores three axes.

- `spine`: a `# spine:` comment line between the frontmatter and the first turn.
- `turn_length`: every turn falls inside the 20 to 45 word band.
- `address`: no sentence calls the listener "you" and refers to them in the third person at once. Which third-person words mean the listener is the show's `[rubric] listener_pronouns` in `config.toml`; the template leaves it empty, and then the axis checks nothing and its report says so.

Each mode weights the axes, and a weight of 0.0 skips that axis.

| mode | spine | turn_length | address |
|---|---|---|---|
| `briefing` | yes | yes | yes |
| `digest` | yes | yes | no |
| `synthesis` | yes | yes | no |
| `study-review` | yes | no | no |

The mode comes from the script's `mode:` frontmatter.
`--mode` on the render command overrides it,
and a script with neither uses `[mode].default` from `config.toml`.

## Grounding

`src/podcaster/grounding_check.py` runs only for modes with a grounding strategy:

- `digest` uses `any_source`.
- `synthesis` uses `named_source`, which is designed but not built,
  so a synthesis script exits 10 instead of rendering unchecked.
- `briefing` and `study-review` skip this gate.

The gate reopens the files in the script's `sources:` and `context:` frontmatter
and flags any number, acronym or proper name that appears in none of them.
`context:` is background named with `--context`: the gate reads it, and coverage does not score it.
It cannot catch a real fact that has been mischaracterized:
a source saying "80 percent" and a script saying "nearly all" passes.

A grounded mode with no `sources:` line, or one naming a missing file, also exits 7.

## Measures

These are logged in `podgen check --json` and the render log under `metrics`, and fail nothing.
They are recorded until there are episodes to set thresholds from.

- **`sections`**: each planned question's words and turns, counted from the `# q` line that
repeats it above a turn to the next such line, against its planned share (its weight over the
plan's). `share` is a fraction of the whole script's words, so turns before the first mark count
for no question. `podgen check` prints one `sections:` line to stderr; `--json` and the render
log carry the full list as `metrics.sections`, with `marked: false` for a question never repeated.
`metrics.longest_statement_run` is the longest run of turns with no question (a turn ending `?`).
- **`coverage`**: where the grounding gate reads the sources, `metrics.coverage` in `check --json` and
the render log lists per source its checkable facts (the same numbers, acronyms and names the gate
extracts), how many the spoken turns use, and the share (null for a source with no facts). Comment
lines are not spoken, so a fact only in the spine or outline does not count. A mode that skips the
gate, or a gate that could not read a source, reports `coverage` as null and `coverage_reason`
says why; no mode opens a source to measure it.

## Memory preflight

`render.py` reads free memory with `vm_stat` and compares it to the engine's
estimated resident size plus a small audio buffer and `preflight_headroom_gb`.
It prints the estimate and the measurement to stderr either way.

The audio term stays small because each turn streams to the output wav
instead of the whole episode being held in memory.

## Fixture-first

Until an engine has completed one render on this machine,
it renders only the packaged fixture, `src/podcaster/fixtures/short.md` (`podgen render --fixture`).
The refusal message prints the exact command to render it.

A completed render writes `$PODGEN_HOME/first-render-ok/<engine>` (default `~/.podcaster/first-render-ok/<engine>`) with the date and the script.
The marker is per engine and shared by every show that sees the same `PODGEN_HOME`,
so a Kokoro success does not clear Higgs.
Delete the marker to put an engine back behind the gate.
