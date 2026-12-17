# document-to-podcast: one streamed call, fully local

A study of how this project builds a script. Audio is out of scope here.
The method and the citation convention are in [README.md](README.md).

| | |
|---|---|
| Upstream | https://github.com/mozilla-ai/document-to-podcast |
| Commit read | `27557c6710b9e8b781ca4290f4a7f9ea0fccbc8b` (2025-08-26) |
| License | Apache-2.0 (`pyproject.toml:8`) |
| Script model | a local GGUF model through llama-cpp-python |
| Planning steps | none |

## What it is

A small command-line tool and Streamlit demo that turn one document into a two-speaker
podcast on the user's own machine. It is the simplest design in this study: load, clean,
truncate, one streamed model call, and each turn goes to speech as it arrives.

## The flow

`document_to_podcast` in `src/document_to_podcast/cli.py:26` runs these steps in order:

1. Build a `Config` from a YAML file or from flags (`cli.py:75-86`).
2. Load the document with a loader picked by file suffix, then clean it (`cli.py:91-100`).
3. Load the text model (`cli.py:103`).
4. Cut the cleaned text to `n_ctx * 4` characters, on the estimate of four characters per
   token, and log a warning when anything was cut (`cli.py:117-124`).
5. Put the speakers into the system prompt in place of `{SPEAKERS}` (`cli.py:130-133`).
6. Stream one chat completion and split it into turns as it arrives (`cli.py:135-154`).
7. Save the audio and the raw script text (`cli.py:159-168`).

The demo in `demo/app.py` follows the same steps and lets the user edit the speakers table
(`demo/app.py:149-152`). It always uses the default prompt (`demo/app.py:174`).

## Loading and cleaning

- Formats: `.docx`, `.html`, `.md`, `.pdf`, `.txt` and a URL
  (`src/document_to_podcast/preprocessing/__init__.py:5-12`).
- One regex cleaner serves every format. It removes URLs and email addresses, then every
  character outside `[a-zA-Z0-9\s.,!?;:"']`, then collapses whitespace
  (`src/document_to_podcast/preprocessing/data_cleaners.py:25-32`).
  Hyphens, parentheses, percent signs and all non-ASCII letters are removed by that rule.
- HTML first drops `script`, `style`, `link` and `meta` tags. Markdown first drops image
  links (`data_cleaners.py:57-61`, `:82-84`).

## The script prompt

The whole default prompt is short (`src/document_to_podcast/config.py:12-28`):

```
You are a podcast scriptwriter generating engaging and natural-sounding conversations in JSON format.
The script features the following speakers:
{SPEAKERS}
Instructions:
- Write dynamic, easy-to-follow dialogue.
- Include natural interruptions and interjections.
- Avoid repetitive phrasing between speakers.
- Format output as a JSON conversation.
Example:
{
  "Speaker 1": "Welcome to our podcast! Today, we're exploring...",
  "Speaker 2": "Hi! I'm excited to hear about this. Can you explain...",
  "Speaker 1": "Sure! Imagine it like this...",
  "Speaker 2": "Oh, that's cool! But how does..."
}
```

- A speaker is `id`, `name`, `description` and `voice_profile` (`config.py:81-85`), and it
  is written into the prompt as `Speaker {id}. Named {name}. {description}` (`config.py:87-88`).
- The two default speakers carry their role in the description. The host "explains topics
  clearly using anecdotes and analogies". The co-host "asks curious follow-up questions, and
  reacts with excitement or confusion" (`config.py:30-43`).
- The cleaned document is the user message and the prompt is the system message
  (`src/document_to_podcast/inference/text_to_text.py:16-20`).
- The prompt carries no length target, no topic and no episode structure.

## How the stream becomes turns

The model is asked for JSON, and the example repeats the keys `Speaker 1` and `Speaker 2`.
The code never parses the result as JSON. It collects chunks until the buffer ends in a
newline and contains the word `Speaker`, reads the speaker number with a regex, takes the
text after `"Speaker N":`, and sends it to speech (`cli.py:138-154`). One turn per line is
therefore what the design depends on.

## Customization

- `text_to_text_prompt` must contain `{SPEAKERS}` (`config.py:63-66`).
- `text_to_text_model` must be `owner/repo/file.gguf` (`config.py:54-60`).
- A YAML file passed as `from_config` replaces every other flag (`cli.py:71-76`).
- Default text model: `bartowski/Qwen2.5-7B-Instruct-GGUF/Qwen2.5-7B-Instruct-Q8_0.gguf`
  (`cli.py:29`).

## Not found in this reading

- An outline, a plan, a second pass or a revision step.
- A check of the script's shape, or a retry when the model's output does not match it.
- A check of the script against the source.
- A length or duration control.
- Chunking or summarizing of a long document. The head of the text is kept and the rest is
  dropped.

## What is worth noting for podcaster

- Speaking each turn as the model produces it gives the listener audio before the script
  is finished. Podcaster gates the whole script before any audio, so the two designs make
  opposite choices here, and podcaster's is deliberate (`docs/gates.md`).
- The role lives entirely in a one-line speaker description. Podcaster's persona files
  (`src/podcaster/template/prompts/s1.md`, `s2.md`) do the same job with more room.
- The character-whitelist cleaner is a useful caution: it removes the percent signs and
  hyphens that a grounding check on numbers would need.
