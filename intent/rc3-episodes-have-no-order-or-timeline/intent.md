# Intent: RC3 episodes have no order, and scenes have no timeline

- **Author:** mizan
- **Issue:** none yet. This is phase W1 of `docs/audit/MITHRIL_STORY_WORLD_AUDIT.md` §9, and it follows W0 (intent `rc3-continuity-leaks-between-episodes`).
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

**There is no episode order.**
- An episode knows only its `predecessorId`, which is one hop.
- #986 removed episode numbers on purpose, and `episodeNumber` is never written.
- W0 walks the predecessor chain to find earlier episodes, but a series whose chain forks, has two starts, or has a gap has no order at all.
- The PD cannot say "this is episode 3".

**There is no timeline.** A scene's `time_context` is free text, and code treats every scene as the present. Real scripts already contain dreams and flashbacks: sandbox runs wrote "과거, 나린의 꿈 속" and "이른 아침, 꿈속". As a result:
- an injury in a dream is proposed as a lasting fact;
- a dream scene that ends the episode becomes the episode's end state;
- a character who is healthy in a flashback is flagged as contradicting an approved injury.

## Proposed outcome

With `RC3_STORY_TIMELINE_ENABLED` (default off, fail-open):

1. **Episode order.**
   - **From the chain:** a series whose predecessor links form one clean chain is ordered from them, with nothing to do.
   - **Unclear chains:** a fork, two starts, a cycle or a project outside the chain is listed for the PD with the reason. Nothing is guessed.
   - **PD order:** the PD can set the order in Project Settings, stored at `series/{s}/episodes/{projectId}`. A new episode that continues the last one in order gets the next number.
   - **Use:** the series ledger and the previous episode are read by this order.
2. **Scene timelines.** Each scene is tagged `main`, `flashback`, `dream`, `imagined` or `alternate`.
   - **From the script's `time_context`:** dream words win over past words, and an explicit "present" wins over past words.
   - **From the staging transitions:** a scene followed by a `dream_exit` is a dream.
   - **PD override:** the PD can override any scene's tag in the staging panel.
3. **What the timelines change.** Non-main scenes:
   - propose no ledger facts;
   - do not form the episode's end state;
   - are not checked against approved facts.

## Out of scope

These belong to later audit phases:
- **Resolving state "as of" a flashback's anchor, and staging a flashback from it** (W6).
- **Positions inside the fact ledger** (W3).

Also out of scope:
- **Episode numbers in titles or in Pipeline A:** the order is RC3 continuity data only.
