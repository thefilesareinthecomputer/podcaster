#!/usr/bin/env python3
"""Find the dialogue tells the writing rules ban by name and the vendored slop linter misses.

Three families, all read off the script's turn lines only (frontmatter and `#` comment lines
are not dialogue):

- `reaction`: a sentence that is only a canned agreement ("Exactly.", "Absolutely!",
  "Totally,", "Great point.") - the tells of a machine host agreeing with itself.
- `stock`: stock lines and teasers that announce instead of saying ("here's the thing", "let
  that sink in", "nobody saw it coming").
- `furniture`: show furniture no listener of a personal episode needs ("welcome back",
  "that's all for today").

The list is fixed in code and not configurable, like the linter: a show that could switch a
tell off would ship it. Every finding comes back in the linter's shape (line, col, category,
matched, message), with category `tell`, so `render.slop_gate` prints and counts it with the
linter's own hard findings.
"""

from __future__ import annotations

import re

from podcaster.script_format import TAG, strip_frontmatter

# A sentence that is nothing but a canned agreement: at the start of the turn or right after
# another sentence's end, followed by punctuation rather than more of the same clause, so
# "exactly the number the state filed" and "Totally different instruments" pass.
REACTION = re.compile(
    r"(?:^|(?<=[.!?])\s+)((?:exactly|absolutely|totally|(?:that's a |what a )?great point))\s*[.!,]",
    re.IGNORECASE,
)

STOCK = re.compile(
    r"\b(here(?:'s| is) the (?:thing|kicker|twist)|let that sink in|imagine a world|buckle up"
    r"|nobody (?:saw (?:it|this|that) coming|expected)|you won't believe|here's where it gets)\b",
    re.IGNORECASE,
)

FURNITURE = re.compile(
    r"\b(welcome back|welcome to the (?:show|podcast|episode)|that's all for today"
    r"|that's all we have time for|thanks for listening|until next time|see you next time)\b",
    re.IGNORECASE,
)

FAMILIES = (
    (REACTION, "reaction", "canned agreement; cut it and say what the host adds"),
    (STOCK, "stock", "stock line that announces instead of saying; state the point"),
    (FURNITURE, "furniture", "show furniture; start or end on the material"),
)


def find(text: str) -> list[dict]:
    """Every tell in the script's turn lines, in line order, in the slop linter's finding shape."""
    _, body, offset = strip_frontmatter(text)
    findings = []
    for n, raw in enumerate(body.splitlines(), start=offset + 1):
        turn = TAG.match(raw)
        if not turn:
            continue
        line_text = turn.group(2)
        start = turn.start(2)
        for pattern, family, advice in FAMILIES:
            for m in pattern.finditer(line_text):
                findings.append(
                    {
                        "line": n,
                        "col": start + m.start(1) + 1,
                        "category": "tell",
                        "matched": m.group(1),
                        "message": f"{family}: {advice}",
                    }
                )
    findings.sort(key=lambda f: (f["line"], f["col"]))
    return findings

