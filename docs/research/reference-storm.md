# STORM and Co-STORM: planning by asking questions from several perspectives

A study of the structure and planning techniques in this project. It does not make
podcasts. It is here because it builds a long, sourced piece out of simulated
conversations, and its second system runs a moderated discussion between several speakers.
The method and the citation convention are in [README.md](README.md).

| | |
|---|---|
| Upstream | https://github.com/stanford-oval/storm |
| Commit read | `fb951af7744dab086e34962e9bc6fe878e145f83` (2025-09-30) |
| License | MIT (`LICENSE:1-3`) |
| Models | a model per role; Ollama, vLLM and TGI clients exist for STORM (`knowledge_storm/lm.py:845-948`) |
| Retrieval | web search by default; a local vector store retriever exists (`knowledge_storm/rm.py:179`) |

Paths below are under `knowledge_storm/`.

## STORM in four stages

`STORMWikiRunner.run()` chains them and writes a file after each, so a later stage can
start from disk (`storm_wiki/engine.py:341-441`):

| Stage | Module | Writes |
|---|---|---|
| Knowledge curation | `storm_wiki/modules/knowledge_curation.py:247` | `conversation_log.json` |
| Outline generation | `storm_wiki/modules/outline_generation.py:11` | `direct_gen_outline.txt`, `storm_gen_outline.txt` |
| Article generation | `storm_wiki/modules/article_generation.py:15` | `storm_gen_article.txt` |
| Polishing | `storm_wiki/modules/article_polish.py:11` | `storm_gen_article_polished.txt` |

## Perspectives first

Before any question is asked, the system decides who is asking
(`storm_wiki/modules/persona_generator.py`):

- It asks the model for related topics, reads how those are usually organized, and then
  asks for a group of editors: "Each of them represents a different perspective, role, or
  affiliation" (`:56`).
- A default persona is always added: "Basic fact writer focusing on broadly covering the
  basic facts about the topic" (`:152`).
- The default is 3 generated perspectives plus the default one (`storm_wiki/engine.py:140`).

## The simulated conversation

Each persona interviews an expert that answers only from retrieved sources
(`storm_wiki/modules/knowledge_curation.py`):

- The asker's prompt: "Please only ask a question at a time and don't ask what you have
  asked before." (`:139-146`)
- The asker ends the conversation with a fixed phrase when it has nothing left to ask
  (`:64-68`, `:130`).
- The default is 3 turns per persona (`storm_wiki/engine.py:134`).
- **History is compressed by keeping the questions.** For turns older than the last four,
  the question is kept and the answer is replaced with "Omit the answer here due to space
  limit." The last four keep their answers. The whole history is capped at 2500 words
  (`:102-113`).
- The expert turns each question into search queries, answers from the results with
  numbered citations, and says so when it cannot answer: "I cannot answer this question
  based on the available information" (`:154-181`).

## The outline is drafted, then refined

`storm_wiki/modules/outline_generation.py:108-160`:

1. A draft outline is written from the model's own knowledge of the topic.
2. The draft is improved "based on the information learned from an information-seeking
   conversation to make it more informative" (`:153`).

Both outlines are saved, so the effect of the conversation on the plan can be read
side by side.

## Writing and polish

- Each top-level section is written separately, in parallel, from the snippets most
  similar to its headings (`storm_wiki/modules/article_generation.py:33-123`).
- A lead section is written last, from the finished body
  (`storm_wiki/modules/article_polish.py:56`).
- An optional pass removes repetition: "You are a faithful text editor that is good at
  finding repeated information in the article and deleting them ... You won't delete any
  non-repeated part" (`storm_wiki/modules/article_polish.py:68`). It is off by default
  (`storm_wiki/engine.py:349`).

## Co-STORM: who speaks next

Co-STORM runs a live discussion between experts, a moderator and, optionally, a user.
The turn policy is in `collaborative_storm/engine.py:461-502`:

1. After the opening, the moderator speaks.
2. When the last 3 turns were all answers, with no new question among them, the moderator
   speaks and the knowledge base is reorganized (`:408-423`, `:479-484`).
3. Otherwise an expert speaks. When the last turn was a question, a general-knowledge
   expert answers it and the expert list is regenerated around that question. Otherwise
   the experts rotate in order (`:486-498`).

### What an expert does on its turn

An expert first writes a one-line note choosing one of four kinds of contribution
(`collaborative_storm/modules/costorm_expert_utterance_generator.py:17-39`):

- Original Question: "Initiates a new question to other speakers."
- Further Details: "Provides additional information."
- Information Request: "Requests information from other speakers."
- Potential Answer: "Offers a possible solution or answer."

After a question, the next expert is made to answer (`:111-116`). Each utterance is then
rewritten to be "more conversational and engaging" with "no need to have welcoming and
concluding words" (`collaborative_storm/modules/grounded_question_generation.py:33`).

### How the moderator picks the next question

The moderator looks for material that was retrieved but not yet used
(`collaborative_storm/modules/co_storm_agents.py:190-283`). It ranks unused snippets that
are close to what was claimed and far from what was already asked, then writes a question
from them:

"the new discussion focus should bring new angle and perspective to the discussion and
avoid repetition ... The new discussion focus should have natural flow from last utterance
in the conversation." (`collaborative_storm/modules/grounded_question_generation.py:55-59`)

### When the list of experts changes

On regeneration the prompt allows "speakers having opposite stands on the topic; speakers
representing different interest parties" (`collaborative_storm/modules/expert_generation.py`).
The default table holds 2 experts (`collaborative_storm/engine.py:241`).

## Not found in this reading

- A check that a sentence is supported by the snippet it cites. Citations are requested
  in the prompts, and out-of-range numbers are removed (`utils.py:428-447`).
- A tool that builds the local vector store from a folder of files. The retriever reads a
  prepared collection.
- A local-model example for Co-STORM. Its presets cover hosted providers
  (`collaborative_storm/engine.py:40-142`).

## What is worth noting for podcaster

- **Plan by asking, from more than one angle.** Podcaster's outline comes from one prompt
  to one host (`src/podcaster/writers/mlx_lm.py`, `dialogue` and `compile_episode`). Each
  host proposing questions from its own persona, before the outline is fixed, is the same
  idea at podcaster's scale, and the two persona files already exist.
- **Draft, then refine against the material.** A first outline from the brief alone and a
  second after reading the sources separates "what an episode on this usually covers" from
  "what these sources actually hold".
- **Keep the questions, drop old answers.** This is a compact way to carry a long dialogue
  in a small context. Podcaster's `max_context_tokens` ceiling stops a run that grows too
  far; this technique would let a run continue.
- **A moderator turn after several answers in a row.** It is a simple, checkable rule for
  pacing: a run of statements with no question is where a dialogue goes flat. Podcaster's
  metrics already count the share of question turns (`src/podcaster/script_format.py`,
  `metrics`).
- **Next question from unused material.** A coverage check falls out of this: the parts of
  the sources that no turn has drawn on are both a quality signal and the source of the
  next question.
- **Four kinds of contribution.** Naming the move before writing the turn is a cheap way
  to vary turns. Podcaster's rules ask for the same variety in prose.
- **A dedupe pass that may only delete.** The instruction not to remove anything
  non-repeated is a safe shape for an editor pass.
