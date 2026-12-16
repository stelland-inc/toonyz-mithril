# Intent: The PD cannot write a must-have plot point, so key facts drop out of the script

- **Author:** rafiisakh-io
- **Issue:** #1147
- **Type:** feature
- **Status:** draft
- **Date:** 2026-12-16
- **Related:**
  - `rc3-every-run-drops-different-moments` (the fidelity contract this extends)
  - `rc3-script-meaning-is-not-reviewed` (#1059, the meaning review)
  - #1143 (earlier parts; its trial led here, results on branch `1143-rc3-earlier-parts`)

## Problem

02 can drop a plot point that the story depends on, and the PD has no reliable way to prevent it.

**Example.** Sandbox project `Ti6STiVFalJJxwo7mErx`, Part 4 of 4. The characters work out that there is a traitor among the
kingdom's high officials. Part 4's own text says so, but 4 of 5 scripts left it out. With one short, hand-written must-have
point, all 5 made it clear, and a PD agreed. But all 5 did it by turning narration into new spoken dialogue, which 02's prompt
forbids. None of the 15 scripts without the point did that.

The Script step's "Stay true to the original" (원작 지키기) cannot give that point today:

1. The PD can only tick suggestions, not write or edit one.
2. The suggestions are 01's events: 2 or 3 per run, often broad. They named the traitor in 11 of 20 saved runs.
3. 02's prompt never says what the field means, so 02 breaks another of its rules to keep the point.
4. The check passes when any beat cites any of the paragraphs.

## Proposed outcome

1. **The PD can write a must-have point**, and 02 is told what it is. *(This spec.)*
2. **Better suggestions:** 01 suggests short, specific points. Nothing is must-have until the PD picks it. *(Own spec.)*
3. **The meaning is checked:** the page says when a point is cited but not understandable. Advice only. *(Own spec.)*

## Decided

- 02's rule stays: narration and thoughts do not become spoken dialogue, also not for a must-have point (rafiisakh-io,
  2026-12-16). The product owner, joonghoshin-ux, set the current wording in 02's prompt (`05edaa056`, `11476d223`,
  November 2026), so it goes before the PD's earlier answer that it may. The text names thoughts and invented dialogue, not
  narration; we read it as covering narration too.
- So a point is kept through the source's own dialogue, visible action, or voice-over where the run allows it.

## Out of scope

- Earlier parts as context (#1143), RAG, and making points must-have without the PD.
- Pipeline A.
