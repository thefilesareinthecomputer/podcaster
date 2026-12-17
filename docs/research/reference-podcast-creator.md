# podcast-creator: an outline of sized segments, then one call per segment

A study of how this project builds a script. Audio is out of scope here.
The method and the citation convention are in [README.md](README.md).

| | |
|---|---|
| Upstream | https://github.com/lfnovo/podcast-creator |
| Commit read | `592e63587b5ead66ff223f8408166b3d196d7271` (2026-10-03), version 0.13.1 |
| License | MIT (`LICENSE:1-3`) |
| Script model | any provider the `esperanto` library reaches; Ollama is listed |
| Planning steps | one outline call, then one transcript call per segment |

Paths below are under `src/podcast_creator/` unless they start with another folder.

## What it is

A Python library that turns text and a briefing into a podcast with one to four speakers.
It is the script engine behind Open Notebook
([reference-open-notebook.md](reference-open-notebook.md)).

## The pipeline

A LangGraph state graph with four nodes in a fixed line (`graph.py:24-39`):

1. `generate_outline` (`nodes.py:130`)
2. `generate_transcript` (`nodes.py:184`)
3. `generate_all_audio` (`nodes.py:275`)
4. `combine_audio` (`nodes.py:390`)

`create_podcast()` resolves its arguments, runs the graph, and writes `outline.json` and
`transcript.json` beside the audio (`graph.py:44-202`).

The state carries `content`, `briefing`, `num_segments`, `language`, `outline`,
`transcript`, the audio paths and the run settings (`state.py:9-30`).
There is no extraction, chunking, review or repair node.

## The outline

The outline is data, and it is small (`core.py:155-167`):

| Model | Fields |
|---|---|
| `Segment` | `name`, `description`, `size` (`short`, `medium` or `long`; default `medium`) |
| `Outline` | `segments`, a list of `Segment` |

- The caller sets the number of segments with `num_segments`. The default is 3, and an
  episode profile accepts 1 to 10 (`episodes.py:27`, `:50-55`).
- The model picks each segment's size. The prompt says to think about "how important it is
  to the episode" (`resources/prompts/podcast/outline.jinja:78`).
- The outline prompt receives the briefing, the full source content, and each speaker's
  name, backstory and personality (`outline.jinja:4-27`).

The instructions that shape the arc (`outline.jinja:36-42`, `:75`):

- "Create {{ num_segments }} distinct segments that cover the entire scope of the briefing."
- "Consider the speaker personalities and backstories when planning segments - match
  content to speaker expertise."
- "Ensure that the segments flow logically from one to the next."
- "Segments are just markers for us to know to change the topics, nothing else."
- "Include an introduction segment at the beginning and a conclusion or wrap-up segment at
  the end."
- "In the descriptions, include key points or questions that will be addressed in each
  segment."

## The transcript

One model call per segment, in order (`nodes.py:228-252`). Each call receives:

- the briefing, the whole outline and the full source content;
- the current segment;
- every turn written so far, unshortened;
- `is_final`, true for the last segment;
- `turns`, a number set from the segment's size.

Size maps to turns in one line: 3 for `short`, 6 for `medium`, 10 for `long`
(`nodes.py:234`). The prompt states it as a floor: "The transcript must have at least
{{ turns }} turns of messages between the speakers" (`transcript.jinja:61`).

Other instructions that shape the dialogue (`transcript.jinja:47-49`, `:58-62`, `:83-91`):

- "Choose which speaker should speak based on their personality, backstory, and the
  content being discussed."
- "Stick to the segment, do not go further than what's requested. Other agents will do the
  rest of the podcast."
- "Avoid long monologues; keep exchanges between speakers balanced."
- On the last segment only: "This is the final segment of the podcast. Make sure to wrap
  up the conversation and provide a conclusion."

Continuity between segments comes from two things: the prior transcript sits in every
prompt, and the outline's first and last segments are the introduction and the wrap-up.

## Speaker and episode profiles

| Model | Fields | Where |
|---|---|---|
| `Speaker` | `name`, `voice_id`, `backstory`, `personality`, optional per-speaker speech settings | `speakers.py:8-25` |
| `SpeakerProfile` | a list of 1 to 4 speakers with unique names and voices, plus speech defaults | `speakers.py:35-63` |
| `EpisodeProfile` | `speaker_config`, outline provider and model, transcript provider and model, `default_briefing`, `num_segments`, `language`, per-stage model settings, `audio_gap_ms` | `episodes.py:10-41` |

The outline and the transcript can use different models. The shipped defaults put a
smaller model on the outline and a larger one on the transcript (`graph.py:119-122`).

## Customization

- **Prompts** resolve in four steps: a template string set in code, a configured prompts
  folder, `./prompts/podcast/` in the working directory, then the packaged templates
  (`config.py:197-282`). There are two templates, `outline` and `transcript`.
- **Profiles** resolve the same way: set in code, a configured file, a file in the working
  directory, then packaged defaults (`speakers.py:124-202`, `episodes.py:115-191`).
- **Arguments** given to `create_podcast()` win over the episode profile (`graph.py:90-124`).
  A `briefing_suffix` is appended to the profile's default briefing as "Additional focus".
- **Language** is a code resolved to a language name and stated as a hard rule in both
  prompts (`language.py:4-38`, `outline.jinja:30`, `transcript.jinja:32`).

## Validation and repair

- Both stages ask for structured output by JSON schema and fall back once to plain JSON
  mode when the provider rejects the schema. The fallback is remembered for the rest of
  the run (`nodes.py:85-127`).
- Reasoning blocks in `<think>` tags are removed before parsing, including an unclosed one
  (`core.py:20-123`).
- A transcript parser built per run rejects any speaker name that is not in the profile
  (`core.py:194-233`, used at `nodes.py:200`).
- Calls are retried up to 3 times with exponential backoff. `ValueError`, `TypeError` and
  `KeyError` are on the non-retryable list (`retry.py:13-23`). Whether a parse failure is
  retried depends on the exception type the parser raises, which is defined outside this
  repository and was not checked.

## Not found in this reading

- A check of the script against the source content.
- A check on length, repetition or turn balance. The `turns` floor is prompt text only, and
  the outline's segment count is not compared with `num_segments`.
- Chunking, summarizing or a token budget for long input. The full content goes into every
  call, and the prior transcript grows with each segment.
- A link from a segment to the part of the source it covers.
- Guidance on an opening hook, tension, callbacks or backchannels.

## What is worth noting for podcaster

- **The outline as a typed object with a size per segment.** Podcaster's outline is three
  to five `# q:` comment lines with no size (`src/podcaster/template/prompts/rules.md`).
  A size per question would let the word budget be divided on purpose.
- **Per-segment generation with the transcript so far.** Podcaster's local writer either
  trades single turns or compiles everything in one editor pass
  (`src/podcaster/writers/mlx_lm.py`). A per-question pass sits between the two.
- **An `is_final` flag** is the same idea as podcaster's closing turn instruction in
  `dialogue()`.
- **A different model per stage** is a small config change with a real cost benefit when a
  remote writer exists.
- **Speaker names checked by the parser** matches podcaster's structure gate, which is
  stricter because it also checks turn share and turn length (`docs/gates.md`).
