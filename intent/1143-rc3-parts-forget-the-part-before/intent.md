# Intent: An RC3 part is adapted without knowing what happened in the part before

- **Author:** rafiisakh-io
- **Issue:** #1143
- **Type:** feature
- **Status:** draft
- **Date:** 2026-12-16
- **Related:**
  - `rc3-episodes-forget-the-episode-before` (carry-over between episodes; this intent adds parts and plot)
  - `rc3-lasting-facts-cannot-change-or-end` (the ledger this extends)
  - #970 (the same problem for places only, in Pipeline A)
  - `1141-story-parts-are-cut-inside-sentences` (cuts inside sentences; fixed and closed)

## Problem

A chapter is split into parts, and each part is adapted by its own RC3 run. A run sees its own part's text, the glossary
and the series canon. It does not see what happened in the part before.

**Example.** Sandbox project `Ti6STiVFalJJxwo7mErx` (마도사의 탑, vol. 1 ch. 1), split job
`8f440b64-3227-4868-9c71-d2354e40f795` (2026-12-16, after the #1141 fix), 4 parts.

- Part 3 ends with: "게다가 더욱 기가 막힌 점은 차프란 왕국에 내통자가 있다는 사실이었다."
- Part 4 opens with: "어떻게 **그것을** 알 수 있는가?"

"그것" is the traitor, revealed in the last line of Part 3. Part 4 does not say what it refers to until later. Its text also
never gives:

| Missing from Part 4 | Stated in |
|---|---|
| Where the scene is: `L_FOREST_CAMP` | **Part 2 only** |
| The exact losses: 424 soldiers lost, 76 soldiers and 12 knights left | Part 3 |
| Blood on Nail's helmet, still worn | Part 3 |
| The Count's voice: "남자 같지도, 여자 같지도 않은 기이한 목소리" | Part 3 |
| That the enemy attacked during peace talks | Parts 2 and 3 |

The place is two parts back: Part 3 happens at the camp but does not name it. Looking only at the part before is not enough.

Parts 3 and 4 have not been adapted yet, so the effect on a script is expected, not observed.

**Why the existing memory does not help:**

1. **Carry-over is between projects only.** `_previous_state` (`rc3_script_generation.py`) reads the predecessor
   *project's* `rc3EndState`. Parts of one project are not considered.
2. **It needs a finished video.** `rc3EndState` is stored when a final cut completes. Part 4's script is normally written
   before Part 3 has a cut.
3. **It is off.** `rc3_carry_forward_enabled` is in no quality profile. Run `0ab05528` (2026-12-16, `rc3.v4`) records it as
   `false`.
4. **02 never gets it.** `previous_state` goes to 01 only (`rc3_script_step.understand`). `adapt` gets the canon and 01's
   output, so whatever 01 leaves out is lost.
5. **It holds no plot.** Ledger attributes cover visible state, abilities, identity and relationships. None covers who
   knows what, promises or open threads. Automatic proposals come from staging verbs, after the script is written. 01
   already writes `cause`, `result` and `knowledge_state` for each event, but nothing carries them forward.

## Proposed outcome

Behind a new switch, off by default. With it off, requests are unchanged.

### Deliverable 1: a part knows the parts before it

1. **A run for part N (N > 1) gets an `earlier_parts` block**, separate from the episode's `previous_state`:
   - **How the previous part ended:** its last lines, word for word;
   - **Where the story is:** the last place named in any earlier part;
   - **State:** who is present, and their visible condition, as last stated;
   - **What happened:** the events and knowledge states of the earlier parts, most recent first.
2. **It builds up over all earlier parts**, not only the one before.
3. **Both 01 and 02 get it.**
4. **It does not need a video, or even a run.** The ending and the place come from the split text (#970's
   `carried_place` reads the previous part's last place; here it looks further back when that part names none). The rest
   comes from the earlier parts' runs, where there is a usable one.
5. **It is context, not material to adapt.** The part's own text wins where the two differ. Events and dialogue from earlier
   parts are not added to this part's script.
6. **It is never stale.** A run made from an older split is not used; the source digests already stored on runs decide.
7. **The run records what it was given**, and from which runs and split.
8. **It fails open.** If the block cannot be built, the run goes on as today and records why.

### Deliverable 2: plot memory

Only if deliverable 1 shows a benefit, and plot errors remain.

1. **Three new record types**, on the existing ledger:

   | Type | Holds | Example from Part 4 |
   |---|---|---|
   | Knowledge | Who knows what, since when; what is not revealed yet | A high official is a traitor; who it is is unknown |
   | Promise or key event | What happened, between whom | The Count vows to make the enemy pay for the soldiers' deaths |
   | Open thread | What was set up; resolved or not | Help was requested, arrival time unknown; three knights are scouting |

2. **Proposed from 01's output**, each with source references and its part.
3. **The PD approves them.** Only approved records are carried, to later parts and later episodes.
4. **Selected by ID, not by search:** the records of the characters and places in the part, plus open threads.
5. **Records can end:** a secret is revealed, a thread is resolved.

## Acceptance test

Project `Ti6STiVFalJJxwo7mErx`, Part 4, on the split above, which stays frozen. Same model, brief and profile; several runs
per arm, because one run is not evidence.

| Arm | Part 4 gets |
|---|---|
| A | Its own text only (today) |
| B | Its own text + the whole text of Parts 1 to 3, marked as context |
| C | Its own text + the `earlier_parts` block |

**Arm B matters.** Parts 1 to 3 are about 4,400 characters together, so sending them whole may be enough, and is simpler to
build. If C is not better than B, ship B between parts and keep records for longer distances.

A Part 4 script passes when:

- the scene is set in `L_FOREST_CAMP`;
- "그것" is understood as the traitor, and the reasoning that follows makes sense without Part 3;
- nothing contradicts the losses (76 soldiers, 12 knights, no horses);
- the Count's face stays hidden and gender is not stated (depends on open question 1);
- no event or dialogue from an earlier part is adapted again.

## Measurement

- **Baseline first:** arm A, before any code for C.
- **Main measure:** contradictions and missing context per script, marked by a PD who does not know the arm.
- **Side checks:** events added that the source does not have; previous-part content repeated; 01 and 02 cost and time.
- **Wider sample:** one project is only a smoke test. Before the switch goes into a profile, repeat on at least one
  multi-part project of another genre. The thresholds are set after the baseline.

## Out of scope

- **RAG or any embedding search.** Reconsider if relevant earlier passages are still missed after deliverable 2.
- **Where parts are cut.** The sentence cuts are fixed (#1141). Thin parts and scene breaks are not covered here.
- **Turning on the existing episode switches** (`rc3_carry_forward_enabled`, `rc3_world_state_enabled`). They need their own
  measurement.
- **Creating canon for series that have none.**
- **Pipeline A**, which is frozen.

## Open questions

1. **Should the Count's gender stay hidden?** The glossary says female, and 01 gets the glossary's gender. The source calls
   the voice ambiguous. Is this a secret to protect, and until when? Proposed: keep it hidden until the source reveals it. (PD)
2. **Which run counts for an earlier part?** Proposed: the approved one, or the latest ready one when none is approved. (PD)
3. **Why was knowledge state held back?** The Story Memory review says the design waits on data. The reason is not in the
   repo, and should be known before deliverable 2. (Author of the review)
4. **Who approves plot records, and when?** It adds a PD step for every part. (PD)
