# Intent: The background person guard drops its own "no people" sentence, so people are drawn

- **Author:** mizan
- **Issue:** none yet (batch 2 of the production-workflow redesign; issue 2 in the client's list; baseline §4.4)
- **Type:** bug
- **Status:** draft
- **Date:** 2026-11-14

## Problem

Every background prompt starts with the template sentence "Background art, environment only, no characters or people." Before an image call, the person guard (`src/lib/ai/personExclusion.ts`) rejects any affirmative mention of a person. Two flaws combine:

- **It only recognises a negation for one word ("no X").** In "no characters or people", the word "people" counts as affirmative.
- **After a rejection the client drops the offending sentence** (`stripPersonAssoc`) and draws again. The sentence it drops is the one that says "no people".

The image model then gets a prompt with no exclusion and draws a person:
- 7 of 9 background draws on 2026-11-13;
- in the batch 1 run, the dream field on 3 of 4 draws, even with an English "unpopulated" description.

In the batch 1 run, the PD workaround was to write each word as its own "no X" ("no characters, no people, no humans"). The next draw was empty, which confirms the cause.

The guard also misses plural person words ("two characters stand", "children run"), because its keywords are singular.

## Proposed outcome

1. **A negation covers a list of person words joined by ",", "or" or "nor"**, after "no", "without", "free of" or "devoid of".
   - "and" does not continue the list, because it can start an affirmative clause.
   - An affirmative word after a negation is still caught ("No people, but a man waits").
2. **Plural person words are flagged** (characters, children, men, women, faces, footprints, …). Word boundaries still keep "surface", "handle" and "manga" clean.

No gate: this is the guard enforcing the rule it was written for. Prompts without a negated list behave as before, except that plural person words are now caught.

## Out of scope

- The guard running on Korean text.
- Making the planner write empty-scene descriptions in the first place.
