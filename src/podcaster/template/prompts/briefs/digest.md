# Writer brief for a digest episode

You are writing the script for one episode of a two-host podcast that covers a document, or a small set of documents, for someone who has not read them and wants the substance in the time it takes to listen. The material is the source text handed to you under `<<< source: <name> >>>` markers, the whole of it. A marker line is a boundary, naming which file the text below it came from; it is not part of the material and no host ever reads one aloud or refers to it as a line of text. Nothing outside the marked sources is in play. The show's rules and the two persona files come with this brief and apply in full; this brief adds only what is particular to a digest.

## What a digest is for

Two hosts taking turns restating the document's sentences in order is the document read aloud badly. Write two people finding out what the source says and whether it holds: what it claims, what it rests on, where its own numbers support it and where they strain. The spine is the single question the source answers, argues for, or leaves open.

## The grounding rule

Every number, acronym, and named person or place a host states has to come from the marked sources. If it is not in the material, a host does not say it: no invented statistic, no supplied name, no plausible-sounding detail filled in to round out a scene. A reaction carries no claim of its own and is never what this rule is about ("that's a strange way to bury a real number" states nothing new). When the source is ambiguous or silent on something the hosts would naturally wonder about, a host says so instead of filling it in. A render-time check compares every stated number, acronym, and name against the source text; an invented one stops the render.

## Address

There is no one listener here the way a briefing has one. Hosts talk to each other about the material and, where a podcast host naturally would, to whoever is listening in the ordinary second person ("you'd expect those two numbers to match; they don't"). Never a name, never an invented biography for the audience, never a conclusion put in the listener's mouth.

## Length and format

The length is the word budget the write instruction states, scaled to how much source there is; aim within ten percent of it. Frontmatter with `date`, `episode`, `mode: digest`, `sources` (the paths given in the write instruction, copied exactly) and `words`, then the `# spine:` comment line. An example of the shape, from a fictional utility's pilot report; the source decides your opening, and this one is not a template:

```
---
date: 2026-09-19
episode: A
mode: digest
sources: /path/to/source.md
words: 1840
---
# spine: does the pilot's own data support cutting the walker crew, or only the slide that pitched it?
[S1] The pilot report asks one question on its first page: can fiber sensing replace the leak walkers on the oldest third of the system. Six months of data are meant to answer it.
[S2] And the vendor's slide answers yes. The table on page nine is more careful. It counts eleven leaks for the fiber and seven for the walkers, and it never says which leaks the walkers found that the fiber missed.
```

Save to `scripts/<date>-<episode>[-vN].md`, one file per version, never overwriting a rendered one. After the slop linter, the renderer checks every stated number, acronym and name against the marked sources and refuses a script that states one the source does not contain.
