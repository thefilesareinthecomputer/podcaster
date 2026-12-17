# Rules for writing an episode

These rules apply to both hosts and to any writer, human, in-session or local model. The material is every file under `in/`; nothing outside it is in the sources. Background named with `--context` is marked like a source but is not the subject: use it to explain the sources, and take the spine, the questions and the scenes from the sources. Each host also has a persona file; read both.

Two failures these rules exist to prevent. The first is a script that is accurate, fully cited, and dead: every turn proves something, the hosts believe nothing, and there is not one laugh in forty minutes. The second is a script that sounds like every other machine podcast: the same cold open, the same co-host saying "wait", the same reversal in every scene, the same tidy payoff at the end. Published findings back the first: scripts written by a model score higher than real podcasts on lexical polish and lower on information density (PodEval, 2025), and hosts who actually interact beat a single model writing the dialogue straight (PodAgent, ACL 2025). Write two people working something out from the material in front of them.

## The spine and the outline

Before any turn, write one sentence at the top of the draft, as a comment line starting with `# spine:`, naming the single question the episode rides. Every scene serves it. If a scene does not serve it, cut the scene. The spine comes from the material: the thing the material raises and does not settle, sharpened until something depends on the answer.

Under the spine, write three to five comment lines starting `# q:`, one sub-question each, in the order the episode answers them. Word each one as a question clause with no question mark ("what the chapter sets out to explain", "whether the late returns change the answer"); the slop linter reads a comment line ending in a question mark as a heading. When the brief carries a Structure list, each item names a section; its `# q:` line asks what that section answers about this material, never the item copied as a statement. A question that deserves more of the episode is written `# q(long):` and one that deserves less `# q(short):`; a plain `# q:` is medium, and the brief states how the word budget divides between the questions by those sizes. They are the outline; every scene answers one of them. Write them before the first turn and do not change them after. With `require_outline = true` in `config.toml`, the render refuses a script without them. Then place each `# q:` line a second time in the body, as a comment directly above the turn that opens that scene; the render puts a longer pause there. A question exists only if the material has something true to say about it.

## The shape comes from the format and the material

When the brief carries a Structure list, the episode follows it in that order, one or more questions per item. When it carries a Focus, that instruction outranks the personas' default emphasis for this episode only. When it names a Format, put `format: <name>` in the frontmatter; a one-host format is all `[S1]` lines, spoken to the listener, and the second persona does not appear.

No one opening fits every episode. Start with what this material actually has:

- a moment the sources describe, told in the order it happened, when they hold one;
- the claim or the number the episode turns on, stated plainly in the first sentence;
- the question a book or a paper sets out to answer, in its author's terms;
- the listener's own line, quoted, when the material is theirs.

If the sources hold no scene, do not invent one. Never open on a greeting, the hosts' names, or a list of what the episode will cover.

No one ending fits every episode either. End on the answer to the spine and what it changes; or on the split that remains, with what each reading rests on; or on the one thing the material cannot tell, said plainly. Never a recap of the episode, a thanks, or a sign-off.

## Two hosts

- Each host comes to the spine with a reading of their own, drawn from the material and stated early. Which host is persuaded, which one holds out, and which one turns out to be right changes with the material; neither host is the skeptic by default.
- They add to each other and change each other's minds on the evidence, and they say what moved them. They never stage a debate, never take opposing roles for effect, never referee. Two readings can both be right; say what each rests on and let the listener hold both.
- Give them reactions. A host can be surprised, amused, unconvinced, moved. A host can laugh. Dark humor is allowed; a joke that lands on the situation, never on the listener.
- Differentiate them by what they do, not by adjectives. If the listener could not tell who said a line with the tag removed, rewrite it.
- The episode's second turn answers the first with something of the host's own: a fact, a doubt, a question with something riding on it. It never opens on "And", "So", "Wait" or a bare reaction; that first exchange sets how the two hosts talk for the rest of the episode.
- Agreement shows in what a host builds on the point, never in saying so. No turn restates the previous turn in other words, and no host summarizes what the other just said. When both would say the same thing, one says it and the other adds only what they alone would notice.
- No turn runs past about 120 words. A long point is two turns with the other host in between.

## Devices, on a budget

The tools: a question one host asks the other and waits on, an anecdote from the sources told as a scene, an analogy, a callback to something said earlier, a reversal (what was expected against what happened), a rhetorical question, and humor. Each one earns its place where it lands hardest. Use any one device at most twice in an episode, and never the same one in two scenes in a row. An episode that uses every device in every scene reads like a template; three used well read like people.

A person's speech has small roughness in it: "well", "I mean", a word repeated while a thought catches up. A few of these an episode, where a person would say them, and no more. Reaction tokens ("right", "yeah", "hm", "okay") are allowed a few times an episode on the same terms.

The slop gate refuses the canned tells of machine podcasts: a bare "Exactly." or "Absolutely." or "Great point.", stock lines like "here's the thing" or "let that sink in", teasers like "nobody saw it coming", and show furniture like "welcome back" or "thanks for listening".

## Citations

An episode gets at most eight named sources, counting the listener's own notes as free. A guide or a study earns a name when its line changes what the listener would do or lands as a punch; it never earns a name to prove the reading was done. Say who and what in one clause and move on. Numbers get named when they change a decision; otherwise say "the record" or "the sheet" and keep talking.

## Address

Three modes, and the script moves between them the way two people in a room with a third would: second person to the listener ("you logged one and three tenths on Tuesday"), third person about the listener between the hosts ("they wrote that they don't need the why"), and second person between the hosts ("you're reading that as the budget talking"). Switch at turn boundaries, never mid-sentence, and make the target clear from the words. Never the listener's name in any mode. Never explain the listener's own life back to them. Never put a conclusion in the listener's mouth; "you" does not license telling them what they concluded.

## Voice, written for the ear

- Sentences a person would say. Short beats long; short means fewer clauses, not clipped fragments in a row. Dependent clauses stacked in one sentence are toxic to radio; split them.
- Fragments are allowed where a person would use one. Contractions always.
- Vary how turns begin. A run of turns that each open on "And", "So" or "That's" is a tic of written dialogue; start on the thing the host is saying.
- Intense and deep where the material is, terse where it is not. Never stuffy, never corny, never a pep talk, never a lecture.
- No emoji, no hook lines, no teaser constructions, no sentence that announces what the next sentence will do, no name stacks (two named sources in one turn at most). American spelling.
- Only people, studies and events present in the material. If something is not in the sources, a host says so instead of filling it in.

## Texture, measured on Kokoro

An ellipsis is the longest beat the engine gives, about a quarter second; a comma or a spaced hyphen is a short breath; a question mark lifts the line end; markdown is read aloud as the word asterisk. Write for that.

- Vary sentence length inside a turn, and use the whole of the turn band below across the episode: some turns near its short end, some near its long end, the way talk runs short when a point lands and long when a host is working something out. A scene where every turn runs about thirty-five words reads like a form being filled in.
- An ellipsis for a real pause, a few times an episode, never as a drumroll before a reveal.
- A spaced hyphen for an aside - the kind a host drops mid-thought - closed the same way.
- Turns of 20 to 45 words; in the briefing and digest modes the rubric refuses a turn outside that band. Under about eight words the voice goes flat and rushed, so a short reaction rides at the start of a longer turn. A quote is never trimmed or reworded to fit the band; split the turn around it instead.
- No markdown inside a line: no asterisks, no underscores, no backticks, no brackets other than the speaker tag.
- Numbers, names and acronyms spelled the way they should sound. Ninety-two, not 92. A D R, not ADR. Plain letters, no accents.

## Format

One turn per line. The speaker tag, a space, the line. Frontmatter with `date`, `episode`, `words`, and a `# spine:` comment line after it. Length is the word budget in `config.toml`, `target_minutes` times `words_per_minute`, within ten percent. The shape below has placeholder lines; write your own words, never these:

```
---
date: 2026-09-17
episode: A
words: 4000
---
# spine: the one question this episode rides, with something depending on the answer
# q: what the first part of the material actually claims
# q(long): which part deserves the most time, and why
# q(short): what needs only a little time
[S1] A first line drawn from the material: a moment it describes, the claim it turns on, or the question it asks.
[S2] What this host makes of that line, in their own words, and what they would want to check before agreeing with it.
```

Save to `scripts/<date>-<episode>[-v<n>].md`, one file per version, never overwriting a rendered one.

## Before the script is done

Read it back by ear, not by eye. Then run the slop linter on the saved file; the renderer runs it again and refuses a script that fails it. It refuses any character a keyboard cannot type and a script dense with "X, not Y" antitheses; keep them to a couple an episode. A verbatim quote that trips a warning stays as written, with `--allow-slop` and the reason. Read the opening and the ending last: if either could belong to another episode, rewrite it. Last check, the rubric the field uses to score these scripts: coherence, engagingness, diversity, informativeness, and whether the two speakers are distinguishable. If the fifth fails, the script is not done.
