# PageLM: a one-call topic podcast beside source-grounded study tools

A study of how this project builds a script. Audio is out of scope here.
The method and the citation convention are in [README.md](README.md).

| | |
|---|---|
| Upstream | https://github.com/CaviraOSS/PageLM |
| Commit read | `8a445ce1deb90f10f4247ee7a8996405b743a10b` (2026-12-06) |
| License | PageLM Community License: personal, educational and non-commercial research use (`LICENSE.md:1-5`) |
| Script model | one shared model client; Ollama is the default provider |
| Planning steps | none for the podcast |

**License note.** This is not an open-source license, and its terms extend to design
patterns as well as code. This note describes behavior for comparison only. Nothing here
should be carried into podcaster from this project.

## What it is

A study application in the NotebookLM style: upload sources, chat with them, and generate
quizzes, flashcards, summaries, mind maps, notes and a podcast.

## The podcast path

- The input is one text field for a topic or pasted notes. `POST /podcast` reads it and
  starts a job (`backend/src/core/routes/podcast.ts:62-74`).
- The script call passes the topic as both the topic and the material
  (`backend/src/core/routes/podcast.ts:78`). Uploaded sources and the retrieval store are
  not read on this path.
- One model call produces the script (`backend/src/agents/tools/podcast.ts:42-47`).

The prompt (`backend/src/services/podcast/index.ts:10-46`) sets:

- 8 to 16 segments in total;
- speakers A and B alternating;
- 1 to 3 sentences per segment;
- a casual, interactive tone;
- behaviors: ask and answer questions, use analogies, tie ideas to concrete scenarios,
  flag common mistakes.

The output is one JSON object: `title`, `summary`, and `segments` of `spk`, optional
`voice` and `md`.

## Parsing and fallback

- The first balanced `{...}` in the reply is extracted and parsed
  (`backend/src/agents/tools/podcast.ts:6-14`, `:49-52`).
- When parsing fails, the tool returns a fixed two-line script in place of an error
  (`backend/src/agents/tools/podcast.ts:55-63`). A listener then gets a short placeholder
  episode with no sign that generation failed.

## Source handling elsewhere in the application

The generators that do read sources take the text through `sourceContext()`
(`backend/src/services/source/context.ts:33-55`):

- Text under the limit is passed whole.
- Longer text is sampled from six evenly spaced windows across the document, joined by an
  omission marker, so the model sees the start, the middle and the end.

Chat uses retrieval: 512-character chunks with a 30-character overlap
(`backend/src/lib/ai/embed.ts:8`) and a top-k of 6 (`backend/src/lib/ai/ask.ts:386-403`).

## Other generators

Each has its own output shape and its own repair path:

- **Flashcards** ask for exactly 8 items and rerun with a stricter prompt when fewer than
  4 usable cards come back (`backend/src/services/studio/index.ts:131-158`, `:462-478`).
- **Mind map** states "Every node must be supported by the source" and prunes duplicate
  concepts after generation (`backend/src/services/studio/index.ts:185-251`).
- **Quiz** makes up to 3 attempts, switching to a strict prompt after the first, then
  coerces and validates each item (`backend/src/services/quiz/index.ts:365-463`).
- **Debate** is a user against the model, with the model taking the opposite position. It
  is a chat session, not a multi-voice script (`backend/src/services/debate/index.ts:4-18`).

## Not found in this reading

- A podcast built from uploaded sources.
- An outline, a length control, or a choice of speakers or style for the podcast.
- A check of the script's shape or of its content against any source.

## What is worth noting for podcaster

- **A fallback that hides a failure is the pattern to avoid.** Podcaster's rule is that
  nothing fails silently, and its local writer raises `Stalled` with the reason
  (`src/podcaster/writers/mlx_lm.py`).
- **Sampling windows across a long source** keeps the ending in view where a head cut
  loses it. Podcaster cuts from the end at `[sources] max_words`
  (`src/podcaster/pipeline.py`, `cap_blocks`). The idea is general and predates this
  project; if podcaster wants it, it should be designed from the problem, not from this code.
- **A strict second attempt after a weak first one** is a common repair shape. Podcaster's
  gates already say exactly what failed, which is the material a second attempt needs.
