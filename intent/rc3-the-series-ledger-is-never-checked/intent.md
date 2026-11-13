# Intent: The RC3 series ledger is never checked against a new episode

- **Author:** mizan
- **Issue:** none yet (batch 16; series model §3.4, §4 rule 4; follows batch 14)
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

Batch 14's ledger is per project, and only the predecessor's approved facts reach the next episode. A series with more than two episodes loses facts approved in earlier ones.

Nothing compares a new episode's staging with what the series already decided. Episode 3 can start with the bag in Mira's hands, although episode 1 approved that Eunho has it, and nobody is told. Rule 4 asks for exactly this to be surfaced to a PD.

## Proposed outcome

With the carry-forward gate:

1. **Series facts.** The approved ledger entries of every other project in the series form the series ledger.
   - It replaces the predecessor-only facts in `previous_state`.
   - A project without a series still uses its predecessor's ledger.
2. **Contradiction check.** After the staging pass, code compares the approved series facts with the new scene graphs:
   - **`LEDGER_POSSESSION`:** the object starts the first scene it appears in held by someone else. Objects are matched by description, ignoring articles.
   - **`LEDGER_CONDITION`:** a character injured with arc or series scope first appears with no injury, wound, bandage or sling.
   - Outfits are scene-scoped and never checked.
3. **Show, don't resolve.** The warnings are stored on the direction (`ledgerConflicts`) and shown in the staging panel. Nothing is changed: the PD decides whether the source moved the fact on, or the staging is wrong.

## Out of scope

- **Contradictions with the source text or the story pack** (they need a model).
- **Appearance and relationship facts**, which the ledger does not hold yet.
