# pdf-to-podcast: summarize, outline twice, write prose, convert to dialogue, merge

A study of how this project builds a script. Audio is out of scope here.
The method and the citation convention are in [README.md](README.md).

| | |
|---|---|
| Upstream | https://github.com/NVIDIA-AI-Blueprints/pdf-to-podcast |
| Commit read | `12fed50e907190aaafba182b26f750abb990b95a` (2026-06-26) |
| License | Apache-2.0 (`LICENSE:1`) |
| Script model | hosted models through `langchain_nvidia_ai_endpoints`, with a configurable `api_base` |
| Planning steps | seven model stages for a dialogue |

## What it is

A set of services that turn one or more PDFs into a two-speaker podcast or a short
monologue. It has the longest script pipeline in this study, and the most explicit
handling of several documents.

## Services

- `services/APIService` takes the upload and chains the other services.
- `services/PDFService` converts PDFs to markdown with Docling
  (`services/PDFService/PDFModelService/tasks.py:31-45`).
- `services/AgentService` builds the script. It is the subject of this note.
- `services/TTSService` renders audio.

## Target and context documents

The upload separates `target_files` from `context_files`
(`services/APIService/main.py:348-427`), and every document carries a `type` of `target` or
`context` (`shared/shared/pdf_types.py:59`).
The outline prompt uses the difference: "Focus on the content in Target Documents, and use
Context Documents as support and context" (`services/AgentService/podcast_prompts.py:63`).

## The dialogue pipeline

All in `services/AgentService/podcast_flow.py`. Each stage names one of three model roles:
`reasoning`, `iteration` or `json`.

| # | Function | Line | Model role | Runs | Input | Output |
|---|---|---|---|---|---|---|
| 1 | `podcast_summarize_pdfs` | 55 | reasoning | per PDF, in parallel | the PDF's markdown | a markdown summary |
| 2 | `podcast_generate_raw_outline` | 96 | reasoning | once | all summaries, the duration, the guide | outline prose |
| 3 | `podcast_generate_structured_outline` | 161 | json | once | the outline prose, the valid file names | a `PodcastOutline` |
| 4 | `podcast_process_segments` | 301 | iteration | per segment, in parallel | the segment, the full markdown of its referenced PDFs | segment prose |
| 5 | `podcast_generate_dialogue` | 415 | reasoning | per segment, in parallel | the segment prose, its topics and points, the speaker names | segment dialogue |
| 6 | `podcast_combine_dialogues` | 482 | iteration | once per segment after the first, in order | the outline, the dialogue so far, the next segment | the whole dialogue, revised |
| 7 | `podcast_create_final_conversation` | 557 | json | once | the combined dialogue | a `Conversation` |

Three points about this shape:

- **Summaries plan, full text writes.** The outline is drawn from summaries (stage 2), and
  each segment is then written from the full text of only the documents that segment
  references (stage 4, `podcast_flow.py:254-262`).
- **Prose first, dialogue second.** Stage 4 writes what the segment says. Stage 5 turns it
  into a conversation and is told not to add or lose anything.
- **The merge is a revision pass.** Stage 6 re-emits the whole dialogue each time it adds a
  segment, with instructions to remove redundancy and hide the seams.

## The outline schema

`shared/shared/podcast_types.py:53-96`:

| Model | Fields |
|---|---|
| `PodcastOutline` | `title`, `segments` |
| `PodcastSegment` | `section`, `topics`, `duration` (whole number), `references` (file names) |
| `SegmentTopic` | `title`, `points` |
| `SegmentPoint` | `description` |

- **References are constrained by the schema.** Before the structured-outline call, the
  schema's `references` items are replaced with an enum of the real file names, so the
  model can only cite a document that exists (`podcast_flow.py:194-200`).
- **Duration becomes words in the prompt.** The segment prompts state
  `{{ duration }} minutes (~{{ (duration * 180) | int }} words)`
  (`podcast_prompts.py:122`, `:224`).
- **The user's guide** enters the raw outline as focus instructions, with a fallback of
  "Use your judgment to identify and prioritize the most important themes" when it is
  empty (`podcast_prompts.py:51-56`). Later stages see it only through the outline.

The raw-outline prompt asks for structure in these words (`podcast_prompts.py:63-72`):

- "Identify key debates and differing viewpoints"
- "Analyze potential audience questions/concerns"
- "Assign time allocations per section (based on priorities)"
- "Reference source documents using file paths"
- "Build natural narrative flow between topics"

## Prompts that shape the dialogue

Stage 5, the conversion to dialogue (`podcast_prompts.py:179-236`):

- Roles are fixed: a host, and a guest who is "an expert on the topic" (`:184-185`).
- "Bring conflict and disagreement into the discussion, but converge to a conclusion." (`:196`)
- "Allow for natural interruptions and back-and-forth between host and guest." (`:206`)
- "Avoid long monologues; break information into interactive exchanges." (`:212`)
- "Do not add new information not present in the transcript." and "Do not lose any
  information or details from the transcript." (`:219-220`)

Stage 6, the merge (`podcast_prompts.py:258-272`):

- "Reduce any redundancy while keeping information density high"
- "Limit each speaker's turn to maximum 3 sentences"
- "Avoid explicit transition phrases like "Welcome back" or "Now let's discuss""
- "Don't add introductions or conclusions mid-conversation"
- "Don't signal section changes in the dialogue"

Stage 7, the final JSON (`podcast_prompts.py:299-304`): numbers, currency, symbols and
percentages are converted to spoken form.

## Structured output

- `DialogueEntry` is `text` and a `speaker` of `speaker-1` or `speaker-2`. `Conversation`
  is a `scratchpad` string and a list of entries (`shared/shared/podcast_types.py:31-50`).
- Schema output is requested with `with_structured_output`, and each call is retried up to
  5 times (`shared/shared/llmmanager.py:210`, `:236-240`).
- Every stage's prompt and response is saved per job by a `PromptTracker`
  (`shared/shared/prompt_tracker.py:38-93`).

## The monologue flow

`services/AgentService/monologue_flow.py` runs four stages: summarize, raw outline, one
monologue call, final JSON. Its prompts are written for financial summaries and set a
fixed length of 30 to 45 seconds (`services/AgentService/monologue_prompts.py:54`).

## Caller controls

`shared/shared/api_types.py:40-116`: `duration` in minutes, `monologue`, the two speaker
names, a `voice_mapping`, and an optional free-text `guide`.

## Not found in this reading

- A check of the script against the PDFs. Fidelity rests on prompt instructions.
- A check that segment durations add up to the requested duration.
- Chunking or a token budget. Full PDF markdown goes into the summary and segment prompts.
- An explicit instruction for the opening and the ending of the dialogue. The outline
  prompt asks for the last section to be marked as the conclusion.
- One unit for `duration`: the schema's docstring says seconds
  (`shared/shared/podcast_types.py:79`) and the prompts say minutes.

## What is worth noting for podcaster

- **Target and context sources.** Podcaster treats every source alike
  (`src/podcaster/pipeline.py`, `build_writer_input`). A marker that says which sources the
  episode is about and which are background is a small change to the brief.
- **References as an enum of real source names.** Podcaster's planned `named_source`
  grounding strategy needs each claim tied to a source, and the `<<< source: name >>>`
  markers already supply the names (`docs/gates.md`).
- **Plan from summaries, write from full text.** This is the one approach in the study
  that handles sources larger than the writer's context without dropping the tail.
  Podcaster cuts at `[sources] max_words` with a visible marker.
- **A merge pass that removes redundancy and seams.** Podcaster's compile mode has one
  editor pass with the same goals (`src/podcaster/writers/mlx_lm.py`, `compile_episode`).
- **Saving every stage's prompt and response** makes a multi-stage writer debuggable. A
  local writer that grows stages would benefit from the same record.
