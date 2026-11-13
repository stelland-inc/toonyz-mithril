# Intent: RC3 has no record of facts that outlast a scene

- **Author:** mizan
- **Issue:** none yet (batch 14; WR R4 phase 3 "ledger and state"; series model §3.4, §4)
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

**The scene graph knows what happens in each scene, but not what must last.** Batch 8 carries the end of one episode into the next as last-seen values, which revert by default. Some facts must not revert:
- an object handed to someone is theirs now;
- an injury lasts an arc;
- an outfit change may be meant for longer than its scene.

Nobody records which of these lasts. **The series model's rule is that a model never promotes a state: an event in the source or a PD does.** RC3 has neither a place to propose such facts nor a place to decide them.

## Proposed outcome

With the carry-forward gate (`RC3_CARRY_FORWARD_ENABLED`):

1. **Propose.** When a final cut completes, code proposes ledger entries from the episode's scene graph events:

   | Event | Entry | Default scope |
   |---|---|---|
   | outfit change | outfit | scene |
   | hand-over | possession of the receiver | series |
   | injury | condition | arc |

   Each entry records where it starts, the event and its source paragraphs, and the episode. Entries go to `projects/{p}/rc3Ledger` with a stable id, so a re-cut adds nothing and never overwrites a decision.
2. **Decide.** The final cut step lists the entries. The PD approves or retires each one; nothing else changes their status.
3. **Carry.** The next episode's `previous_state` gets the approved entries as `approvedFacts`, next to the end state.

## Out of scope

- **Model-drafted facts and open threads** from 01's story pack.
- **Contradiction checks against a new episode's source** (rule 4).
- **Validity ends (`validUntil`), state references to sheets (`assetVersionId`), a series-wide ledger.**
