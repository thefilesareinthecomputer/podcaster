# How reference projects build a podcast script, and what podcaster adopts

This note compares six reference projects on one question: how does source text become a
structured, listenable script? Audio engines are out of scope.
Each project has its own note, linked from [README.md](README.md), with the file and line
behind every statement. This note draws the comparison and records the decision.

Date of study: 2026-12-16.

## The short version

- Every project that produces a long, coherent script puts a **typed plan** between the
  sources and the dialogue: an outline whose parts have a size and, in the strongest case,
  a link to the sources they draw on.
- The projects differ most in **what each writing call can see**: the whole source every
  time, only the sources a section references, or only what a search returned.
- None of the podcast projects **checks the finished script** against the sources or
  against a quality bar. Podcaster's gates are ahead of all of them there.
- Podcaster's gap is the plan. Its outline is three to five untyped comment lines, the
  word budget is not divided between them, and every source is treated alike.

## Stage by stage

| Stage | document-to-podcast | podcast-creator and Open Notebook | pdf-to-podcast | PageLM | STORM and Co-STORM | podcaster today |
|---|---|---|---|---|---|---|
| Source roles | one document | selected sources, each as insights or full text | target and context documents | a topic string | search results | all sources alike |
| Per-source digest | none | stored insights, written ahead of time | a summary per PDF | none | snippets per query | none |
| Who plans | nobody | one outline call | a prose outline, then a typed one | nobody | several personas ask questions; a draft outline is refined | the first host writes a spine and 3 to 5 questions |
| Plan shape | none | segments with `name`, `description`, `size` | segments with topics, points, `duration`, `references` | none | headings | `# spine:` and `# q:` comment lines |
| Section size | none | `short`, `medium`, `long` mapped to 3, 6, 10 turns | minutes, converted at 180 words each | 8 to 16 segments overall | not sized | not sized |
| Writing unit | the whole script | one call per segment, with the transcript so far | prose per segment, then dialogue per segment | the whole script | one section per call | single turns traded, or one compile pass |
| Revision | none | none | a merge pass that re-emits the whole dialogue | none | an optional delete-only dedupe pass | the compile pass |
| Shape check | none | speaker names | schema | none (a fixed fallback script) | format parsing | structure gate |
| Source check | none | none | none | none | citations requested, not verified | grounding gate (digest mode) |
| Prose quality check | none | none | none | none | none | slop and rubric gates |
| Long input | head cut | none | summaries for planning | not applicable | retrieval | cut at a word cap, with a marker |

## Patterns that appear in more than one project

### 1. A plan with sizes

podcast-creator lets the model label each segment `short`, `medium` or `long` and turns
the label into a minimum number of turns. pdf-to-podcast gives each segment minutes and
turns them into words inside the prompt. Both make the length of each part a planned
quantity, and both let the caller set the number of parts.

### 2. One writing call per section, with memory

podcast-creator writes each segment with the full transcript so far in view, and flags the
last segment so the model closes the episode. pdf-to-podcast writes segments in parallel
and blind to each other, then repairs the seams in a merge pass. The first approach needs
no repair; the second is faster on a hosted model.

### 3. Sources with roles

pdf-to-podcast separates the documents the episode is about from the documents that
support it. Open Notebook lets each source arrive as a digest or in full. Both reduce what
the writer has to weigh, and both are set by the user per episode.

### 4. Sections tied to sources

pdf-to-podcast constrains each segment's references to the real file names through the
output schema, then gives each segment only the full text of its own references.
Co-STORM goes further at run time: its moderator builds the next question from material
that was retrieved and not yet used.

### 5. Variety by rule

Co-STORM hands the turn to a moderator after three answers in a row, and has each expert
name its move (a question, a detail, a request, an answer) before speaking. The podcast
projects ask for variety in prose ("avoid long monologues") and do not measure it.

### 6. Planning from more than one voice

STORM generates several perspectives before asking any question, and refines a first
outline with what the questioning found. The podcast projects plan with a single call.

## What podcaster already has

These came from an earlier round of study and are in the code now:

- formats with a host count, a length and a structure list, and a length preset
  (`src/podcaster/template/config.toml`, `[formats.*]`);
- a spine and an outline of `# q:` lines, placed inline to mark sections
  (`src/podcaster/script_format.py`, `outline` and `section_starts`);
- turn-aware pauses, with a longer one at each section (`gap_plan`);
- a local writer with two persona contexts and an outline, answer, compile mode
  (`src/podcaster/writers/mlx_lm.py`);
- script metrics in the log (`script_format.metrics`);
- four script gates before audio (`docs/gates.md`).

No reference project gates a script before rendering it. That part of podcaster's design
has nothing to borrow here.

## Decision: adopt now

Four changes are built now and a fifth is specified for the next session on a machine that can
run the local writer. Each is generic, and none touches the `[S1]`/`[S2]` tag format.

| # | Change | Drawn from | Why now |
|---|---|---|---|
| 1 | **A sized outline.** An outline line may carry a size, `# q(long): ...`, and the word budget is divided between the questions by size. | podcast-creator's segment `size`; pdf-to-podcast's per-segment duration | The budget is currently one number for the whole episode, so nothing says how long each part should be. |
| 2 | **Section accounting.** The words actually spoken under each question are measured against the plan and reported by `podgen check` and the render log. | pdf-to-podcast's durations; the absence of any such check in every project | A plan nobody measures drifts. This also gives a reviewer the episode's shape at a glance. |
| 3 | **Context sources.** `--context` names background material. The brief tells the writer the episode is about the sources and only supported by the context. | pdf-to-podcast's target and context documents | Every source currently carries equal weight in the brief. |
| 4 | **Coverage and pacing measures.** Per source, the share of its checkable facts the script uses; and the longest run of turns with no question. | Co-STORM's unused-material ranking and its moderator rule | Both are deterministic, build on the grounding checker's fact extraction, and say where an episode is thin or flat. |
| 5 | **A sectioned local writer, specified and not yet built.** A third `mlx_lm` mode writes one question at a time: the hosts trade turns until that section's share is spent, the inline `# q:` mark is placed for them, and the last section closes the episode. | podcast-creator's per-segment calls and `is_final` flag | The alternate mode has no steering between the first turn and the last, and places no section marks, so section pauses never occur in its scripts. It waits for a machine with the memory to run the writer, because a mode that cannot be run on a real model cannot be shown to help. |

The four built now are measures and inputs, not new refusals. Thresholds follow the existing rule
for metrics: logged first, gated only once there is a body of episodes to calibrate on.

## Decision: later

Kept as backlog. Each depends on a writing model good enough to judge the result, which is
its own open item.

- **Questions proposed by each host, then merged** (STORM's perspectives).
- **A draft outline refined after reading** (STORM's two-step outline).
- **Plan from digests, write from full text**, for sources larger than the writer's
  context (pdf-to-podcast).
- **A repair pass fed by gate findings**, so a second attempt knows what failed.
- **A record of each stage's prompt and reply** for a multi-stage local writer
  (pdf-to-podcast's prompt tracker).
- **A model per stage**, once a second writer exists (podcast-creator's profiles).
- **Next question from unused material** inside the sectioned writer (Co-STORM's moderator).

## Decision: not adopting

- **Speaking each turn as it is generated.** It gives early audio and removes the chance
  to gate the script. Podcaster gates first on purpose.
- **A fixed script in place of an error.** Podcaster's rule is that nothing fails silently.
- **A JSON transcript.** The `[S1]`/`[S2]` line format is the seam between a writer and
  the renderer, and it is readable and editable by hand.
- **Host and guest roles fixed in code.** Roles belong to a show's persona files.
- **Emotion tags inside the dialogue** ("he said excitedly"). A speech engine reads them
  aloud.
- **Stripping every character outside a short whitelist.** It removes the percent signs
  and hyphens the grounding check reads.

## Smaller finds

- **MOSS-TTSD's earlier release** shipped a script prompt for its own dialogue model
  (`legacy/v0.7/podcast_generate.py:283-320` at commit
  `2a5267a80a9cf68de5fa40170fd1a7c4cc37255b` of https://github.com/OpenMOSS/MOSS-TTSD,
  Apache-2.0). It uses the same `[S1]`/`[S2]` tags as podcaster. Two instructions differ
  from podcaster's rules and matter if that engine is adopted: it asks for frequent short
  listener responses ("Mhm.", "Right.") inside the other speaker's turn, and it forbids
  ellipses, dashes and exclamation marks. Podcaster's texture rules were measured on
  Kokoro and ask for ellipses and spaced hyphens. Punctuation rules are therefore
  per-engine, which is worth settling when the next engine is chosen.
- **A length cap in the same prompt**: "no more than 1500 words" for ten minutes, 150
  words a minute, the same rate podcaster's config uses.
