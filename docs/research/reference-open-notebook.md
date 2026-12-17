# Open Notebook: profiles, source selection and a briefing around podcast-creator

A study of how this project builds a script. Audio is out of scope here.
The method and the citation convention are in [README.md](README.md).

| | |
|---|---|
| Upstream | https://github.com/lfnovo/open-notebook |
| Commit read | `6590c0514ab57cfccad6b3a72ba63d6da474b164` (2026-12-08) |
| License | MIT (`LICENSE:1-2`) |
| Script model | a model record per stage; many providers, Ollama among them |
| Planning steps | those of podcast-creator: one outline call, one transcript call per segment |

## What it is

A self-hosted notebook application in the NotebookLM style: sources, notes, insights, chat
with citations, and podcasts. The script engine is the separate podcast-creator library
([reference-podcast-creator.md](reference-podcast-creator.md)). This note covers what Open
Notebook adds around it: stored profiles, a per-source selection of what the episode is
made from, and its own copies of the two prompts.

## How an episode is requested

1. The dialog builds the content and posts it with an episode profile, a speaker profile,
   an episode name and an instructions text
   (`frontend/src/components/podcasts/GeneratePodcastDialog.tsx:357-437`).
2. `POST /podcasts/generate` returns a job id at once (`api/routers/podcasts.py:124-146`).
3. The service checks that both profiles exist and that the outline model, the transcript
   model and a voice model are set, then submits a background command
   (`api/podcast_service.py:40-136`).
4. The command saves an episode row first, so a failure still shows in the list, then
   calls `create_podcast()` (`commands/podcast_commands.py:147-502`).
5. The client polls `GET /podcasts/jobs/{job_id}` (`api/routers/podcasts.py:157`).

## The briefing

The episode profile holds a `default_briefing`. The user's per-episode instructions are
appended to it (`commands/podcast_commands.py:196-198`):

```
briefing = episode_profile.default_briefing
if input_data.briefing_suffix:
    briefing += f"\n\nAdditional instructions: {input_data.briefing_suffix}"
```

So a show's standing direction and one episode's direction are two separate inputs that
are joined at run time.

## Episode and speaker profiles

`open_notebook/podcasts/models.py:39-195`:

| Profile | Fields |
|---|---|
| Episode | `name`, `description`, `speaker_config`, `outline_llm`, `transcript_llm`, `language`, `default_briefing`, `num_segments` (default 5, allowed 3 to 20), `max_tokens` |
| Speaker | `name`, `description`, `voice_model`, `speakers` (1 to 4) |
| Each speaker | `name`, `voice_id`, `backstory`, `personality`, optional `voice_model` |

- Three episode profiles are seeded: a two-person technical discussion with 5 segments, a
  solo expert with 4, and a two-person business analysis with 6 (`migrations/7.surrealql:53-145`).
- Profiles are edited through the application and can be duplicated
  (`api/routers/episode_profiles.py:98-268`).
- The outline model and the transcript model are chosen separately per episode profile.

## How notebook content becomes the input

- Each source is set to `off`, `insights` or `full`
  (`frontend/src/components/podcasts/generate-podcast-selection.ts:3`).
- A source that has insights defaults to `insights`; one without defaults to `full`
  (`generate-podcast-selection.ts:45-47`).
- `insights` sends the source's title and its stored insights without the full text.
  `full` adds the full text (`open_notebook/domain/notebook.py:524-544`).
- An insight is the saved output of a transformation, which is a user-written prompt run
  over one source (`open_notebook/graphs/transformation.py:27-104`).
- The dialog shows a token and character count for the selection
  (`GeneratePodcastDialog.tsx:209-255`). No cap is applied on this path.

The effect is a two-level view of each source that the user controls: a digest written in
advance, or the whole text.

## The prompts

Open Notebook ships its own `prompts/podcast/outline.jinja` and `transcript.jinja`. The
structural instructions match podcast-creator's. Three additions stand out in
`prompts/podcast/transcript.jinja`:

- "Every "speaker" value must be copied character-for-character from this list" (`:92`).
- "Every "dialogue" value must be the finished words the speaker says out loud; it is sent
  straight to a text-to-speech engine." (`:93`)
- A separate branch for a one-speaker episode that forbids inventing other speakers
  (`:61-70`, `:104-114`).

## Failure handling

- The command runs once, with no automatic retry (`commands/podcast_commands.py:147`).
  A retry is a user action that resubmits the stored content and profiles
  (`api/routers/podcasts.py:349-400`).
- `explain_generation_failure` turns known error messages into advice the user can act on:
  an invalid speaker name, an unsupported voice, and unparseable JSON
  (`commands/podcast_commands.py:47-97`).
- The outline, the transcript and the briefing are stored on the episode
  (`commands/podcast_commands.py:445-453`).

## Other features built from the same sources

- Chat and search answers cite by id, in the forms `[source:id]`, `[note:id]` and
  `[insight:id]` (`prompts/ask/final_answer.jinja:35-41`).
- Source chat builds its context under a token budget
  (`open_notebook/utils/context_builder.py:362-512`). The podcast path does not use it.

## Not found in this reading

- A check of the script against the selected sources.
- A size cap or summarizing step for a large selection on the podcast path.
- An endpoint for editing a generated transcript before audio.

## What is worth noting for podcaster

- **A standing briefing plus a per-episode suffix.** Podcaster already has both: the
  mode's brief file and `--focus` (`src/podcaster/pipeline.py`, `episode_brief`).
- **Named episode profiles.** Podcaster's `[formats.<name>]` tables in a show's
  `config.toml` cover the shape. A profile here also picks the models per stage, which
  podcaster keeps in `[writer]`.
- **Per-source depth.** The `insights` or `full` choice is the same idea as the
  target and context split in [reference-pdf-to-podcast.md](reference-pdf-to-podcast.md):
  not every source needs to arrive whole.
- **Stored outline and transcript per episode.** Podcaster's script file is the transcript
  and carries the outline as `# q:` lines, so the record already exists in one file.
- **Error messages that say what to do** match podcaster's rule that every refusal says
  why and what to do instead.
