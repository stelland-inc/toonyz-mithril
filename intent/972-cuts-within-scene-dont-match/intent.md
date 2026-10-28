# Intent: Shots inside one scene don't match across cuts when each is its own generation

- **Author:** Rafi Ramadhan
- **Issue:** #972
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-10-26

## Problem
When a scene's cuts are generated as separate video clips, the character's pose, the
background and the light change from one cut to the next, so the scene does not read as
one continuous moment. Mithril generates one clip per cut by default, and the
`CLIP_SPLITTING_ENABLED` gate (#686) splits further: a clip whose two shots have different
subjects becomes two clips.

Evidence: manual production pilot of 〈The Guardian of the Four Gods〉 ep. 1 (Higgsfield,
10/16–10/23), feedback log *Feedback Log and Before/After Comparison*, 2026-10-23 (not in
the repo), rule R1.
- 4 test cuts generated one by one: pose, background and light jumped from cut 3 to cut 4.
  Worker: "The cuts don't connect at all."
- Switched to one generation per scene, shots written with timings inside one prompt
  (5 runs instead of 19). G4 (28s) was accepted on the 1st try. On 10/23 the worker
  restated it: "Isn't consistency better kept by generating it all at once?"

Why this is not settled by #686: its split rule (PD addendum, *ShotPlanner vs
MultiShotRule v1*) says a subject change needs its own clip because Shot 2's subject has
no starting image. Since #962/#967, a clip also carries the sheet of every character it
names, so Shot 2's subject may now have an image after all. Neither side has been measured
on Mithril output: the pilot is one title in a different tool and model.

## Proposed outcome
1. A measured answer, on Mithril's own pipeline (Seedance via WebnovelTrailer), to: for the
   same scenes, do cuts match better as one multi-shot clip or as split clips?
2. A recorded go / no-go on `CLIP_SPLITTING_ENABLED` for prod, based on that answer.
3. If multi-shot wins: a stated rule that a multi-shot clip never spans a change of
   background (pilot rule R5), handed to design.

## Affected users and systems
- Users: PD (reviews), creators (see the output)
- Pipelines and project types: text-to-video; `webnovel-trailer` / `-nsfw` first, other
  text-to-video types follow the same clip path
- Stages: `story-adaptation` (where shots and splits are decided), `direction-analysis`
  (writes Shot 1 / Shot 2), the video stage of WebnovelTrailer
- Backend: `core/clip_splitting.py`, `core/clip_duration.py`, story adaptation and
  direction analysis handlers; gates `MULTI_SHOT_CLIPS_ENABLED`, `CLIP_SPLITTING_ENABLED`
- Data: none expected for the measurement
- Prompts: none for the measurement

## Constraints
- Measure on sandbox only; prod flags stay as they are until the decision.
- Seedance length limits: multi-shot is capped at 2 shots / 12s (#668); Seedance's ceiling
  is 15s. The pilot's 25–30s scene clips are not reproducible on this provider.
- Paid renders: keep the A/B to a small fixed set of scenes, sized before any spend.
- Both gates stay default OFF in code.

## Out of scope
- Raising the 2-shot / 12s cap or a whole-scene generation mode like the pilot's.
- Other pilot rules (R3 outfit, R4 dialogue tags, R7 holds, R9–R13); each gets its own intent.
- Changing #686's subject-change rule itself, unless the measurement says so.

## Measurement
No baseline exists for cut-to-cut continuity on Mithril output. First step: pick the
scenes (ones where #686 would split on a subject change, plus same-subject controls),
render each both ways with the same inputs, and have the PD score continuity between
neighbouring cuts side by side (pose, background, light, character look), blind to
which arm is which. The scoring sheet and the pass threshold are fixed before rendering.

Scene lengths on sandbox (2026-10-26, read-only): how much of a scene can come from one
generation at all. Length is the sum of the scene's clip `estimatedDurationSeconds` on the
current stage-35 part docs: 985 scenes, 66 projects, 252 parts.

| Scene length | Share of scenes |
|---|---|
| ≤ 12s (multi-shot cap, #668) | 72% |
| ≤ 15s (Seedance ceiling) | 81% |
| ≤ 20s | 93% |
| ≤ 30s | 97% |

- Median 10s, p75 15s, p90 20s, max 68s.
- Clips per scene: 1 clip 56%, 2 clips 26%, 3+ clips 17% (up to 8). A 1-clip scene has no
  cut between generations, so R1 already holds there.
- Half the projects have no scene over 15s (35 of 66); long scenes cluster in a few.
- So the A/B can cover roughly 72–81% of scenes. The 3+ clip scenes keep at least one cut
  between generations under the 2-shot cap, whichever arm wins.
- Limits: planned lengths, not rendered ones (estimates only take 5, 8 or 10s per clip);
  latest part state only, not job history; 22 projects have no project doc, so their type
  is unknown, and the other 44 are all `text-to-video`, so `webnovel-trailer` is not
  reported separately.

## Open questions
- Which gates are ON in sandbox right now, `MULTI_SHOT_CLIPS_ENABLED`,
  `CLIP_SPLITTING_ENABLED`, or both? Changes what the "current" arm is. (Rafi, check the
  sandbox `.env`)
- Which project and how many scenes, within what render budget? (PD + Rafi)
- Does the PD weigh continuity above #686's original concern (the beat getting erased when
  Shot 2's subject has no image)? If a multi-shot clip matches better but loses the beat,
  which wins? (PD)
- Is a PD-only judgment enough for go / no-go, or is a second reviewer needed? (PD)
