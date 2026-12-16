# Intent: A story in one language is written up in the other, and nobody is warned

- **Author:** rafiisakh-io
- **Issue:** #1148
- **Type:** feature
- **Status:** draft
- **Date:** 2026-12-16
- **Related:** #1122 (the content language, and the question this extends)

## Problem

#1122 asks which language to write in only when an RC3 project has none stored and the story is English. Once a language is
stored, nothing compares it with the story. A PD whose project has the wrong one finds out after a full run:

- stored Korean, English story: the demo audience cannot read the output;
- stored English, Korean story: English output nobody asked for.

It happens when the PD picked the wrong language, when a project was copied and given a new story, or when the story was
replaced with one in the other language.

## Proposed outcome

1. The PD is asked before the analysis starts when the story and the stored language disagree.
2. Keeping the language is one click, and the same choice is not questioned again.
3. The story never sets the language on its own (#1122).

## Constraints

- Stories are in English or Korean. Other languages are out of scope.
- The question comes before the glossary job: that job reads the language as it starts, so a later switch would leave a
  glossary in one language and the later stages in the other.

## Decision

The product owner agreed that an upload may be interrupted once for this (2026-12-16, relayed by the author).
