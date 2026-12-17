# Research

Studies of other projects that podcaster's design draws on. Each note states what was
read, at which commit, and what was not found.

## Script construction in reference projects (2026-12-16)

Start with the comparison. The per-project notes hold the evidence.

| Note | Subject |
|---|---|
| [script-construction.md](script-construction.md) | The comparison across all six, and what podcaster adopts, defers and declines |
| [reference-podcast-creator.md](reference-podcast-creator.md) | An outline of sized segments, then one writing call per segment |
| [reference-open-notebook.md](reference-open-notebook.md) | Profiles, per-source selection and a briefing around podcast-creator |
| [reference-pdf-to-podcast.md](reference-pdf-to-podcast.md) | Seven stages: summaries, two outlines, prose, dialogue, merge, final form |
| [reference-document-to-podcast.md](reference-document-to-podcast.md) | One streamed call on a local model |
| [reference-pagelm.md](reference-pagelm.md) | A one-call topic podcast beside source-grounded study tools |
| [reference-storm.md](reference-storm.md) | Planning by asking questions from several perspectives; a moderated discussion |

Audio engines were left out of this round on purpose.

## Method

1. Each project was read at one commit, named at the top of its note. Nothing from any
   project was installed, built or run.
2. One read-only reader per project answered a fixed list of questions about the path from
   source to script, citing a file and line for every statement, and marking what it could
   not find.
3. The statements the comparison rests on were then read again at the cited lines:
   the pipeline order, the plan's fields, how a section's size is set, what each writing
   call receives, the quoted prompt lines, and the parsing and fallback paths.
4. Statements that were not re-read are still cited, so they can be checked. Where a
   question could not be settled from the repository alone, the note says so.

## Citation convention

A citation such as `src/podcast_creator/nodes.py:234` is a path from the root of the
upstream repository and a line number at the commit named in that note. To open one, use
the upstream URL, the commit and the path.

Quotations are copied as written upstream, including their spelling.

## Reading the "Not found" sections

Each note lists what the reading looked for and did not find. That is a statement about
one commit and one reading. It is not a judgment of the project, and several of these
projects are built for goals podcaster does not share.

## Licenses

Five of the six projects are under MIT or Apache-2.0. PageLM is under its own community
license, which is not open source and limits use to personal, educational and
non-commercial research purposes. Its note describes behavior for comparison only.
Podcaster borrows designs, never code, from any of them.
