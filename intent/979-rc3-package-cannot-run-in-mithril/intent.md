# Intent: The PD can't run the RC3 package in Mithril to compare it with today's pipeline

- **Author:** Rafi Ramadhan
- **Issue:** #979 (epic)
- **Type:** feature
- **Status:** draft
- **Date:** 2026-10-29

## Problem
The RC3 package (MITHRIL RC3 Test Execution Guide, 2026-10-29, plus
`MITHRIL_Test_Package_RC3.zip`, 2026-10-28) proposes a replacement for the text-to-video chain:
nine prompts, seven output schemas and a reference check module (`contracts.py`). Its test asks
whether, from the same source, RC3 (B) produces a video that is easier to understand and more
naturally directed than today's Mithril (A). The PD judges by the final video.

The PD can't run that test today:
- **Nothing in Mithril runs RC3.** The prompts are standalone Korean text files. The package's
  own `VALIDATION.md` says it was checked only on synthetic data (93/93 local checks), never
  against real Mithril, a real LLM or Seedance.
- **RC3's data doesn't fit today's stages.** RC3 builds a story pack, then a script of scenes
  made of ordered beats (action, dialogue, reaction), then shots that each claim specific beats.
  Today's Story Adaptation (`story-adaptation`) produces clips, and `storyboard` and
  `direction-analysis` work on clip prompts. There is no slot to drop RC3 output into.
- **A must stay runnable.** The guide requires the current version to be preserved and run
  separately on the same source.

## Proposed outcome
- On a project, an admin can run RC3 from the source through to video:
  1. source → story pack → script (RC3 prompts 01, 02);
  2. a script page showing the synopsis and screenplay views built from the same beats, with
     an approve action that records version and approver;
  3. direction from the approved script (prompt 03);
  4. characters and backgrounds taken from the project's existing character and background
     sheets;
  5. one storyboard first frame per shot (prompt 05), for PD approval;
  6. one silent video clip per shot (prompt 06) from the approved storyboard.
- A copy of the same project runs today's pipeline unchanged, so the PD can watch A and B side
  by side.
- Raw AI requests and responses for every RC3 call are saved, for the developer deliverable.

## Affected users and systems
- Users: PD and admin run and review it. Regular creators see nothing.
- Pipelines and project types: text-to-video (the source is a web novel); the exact type is
  settled with child 1.
- Stages: reads `story-splitter` / source text, `prop-designer`, `bg-sheet`; sits alongside
  `story-adaptation`, `storyboard`, `direction-analysis`, `image-gen`, `video-gen` without
  changing them.
- Backend: new job type(s) for the RC3 stages; existing image generation and Seedance submit.
- Data: new RC3 data per project, kept apart from today's documents. `copyProject` already
  copies Story Adaptation (a4a82860, #978).
- Prompts: nine RC3 prompts enter the codebase; lockfile applies. The package sits unchanged
  in `mithril-backend/app/prompts/rc3/` (checked by its `SHA256SUMS.txt`).

## Constraints
- Originator decision: built on branch `rc3-test`, additive only, so it can be merged or
  dropped later. Today's pipeline is untouched and keeps running on the same deploy.
- RC3 prompt text is used as delivered (package rule: prompts unchanged). Running it next to
  the current prompts is a temporary exception in `guides/prompt-management.md` (#979).
- Silent video, deliberate deviation from RC3: the brief sets `audio_mode=external`, the
  measured-audio check (`AUDIO_MEASUREMENT_MISSING` in `check_plan`) is waived, shot lengths come
  from the script's estimates, and Seedance runs with `generate_audio=False`. RC3's `silent`
  mode can't be used: `check_plan` rejects it when the script has dialogue.
- Admin only. New UI copy goes through `public/translations.csv` and typed `t()`.
- Cost cap and number of runs are set before the test starts (guide §6).

## Out of scope
- Audio: TTS, lip sync, audio-driven shot timing (RC3 step "audio"). Later.
- Assembly into one video; the production lead joins clips, or the PD watches them in order.
- Direction presets (test C, `preset_mode`).
- RC3 prompt 04 (asset design), 07 (semantic review), 08 (media review).
- Production hardening from `IMPLEMENTATION.md`: hash-based approval states, idempotency keys,
  budget reservation, dependency invalidation, migrating old projects to beats.
- A compare screen, scoring sheet or decision rule; the PD judges by eye.
- Rolling RC3 out as the default.

## Measurement
Done when, on one copied project pair, the admin produces a full set of silent per-shot clips
from RC3 and the PD can watch them next to A's video. First run is one short scene, then the
target length. What the PD concludes is the test's result, not this change's.

The PD's review can't cover cut-off lines, speaker switches, lip sync or sound. A's video is
muted or its audio ignored so the comparison stays fair.

## Open questions
- Brief: confirm 60 s, Korean, art style, must-keep events, hidden information. (PD)
- Seedance facts for `provider_profile`: model, supported lengths, resolution, reference
  limit. (Rafi, from the account contract and docs)
- Does the PD approve the script and storyboard in the app, or in a test log? (PD)
- Cost cap and number of runs. (PO / test lead)
- ~~Web novel or webtoon~~ Answered 2026-10-29: *Guardian of the Four Gods* (사방신의 수호자)
  is a web novel.
- ~~Where the RC3 package lives~~ Answered 2026-10-29: `mithril-backend/app/prompts/rc3/`,
  byte-for-byte as delivered.
- ~~Exception to the prompt guide's "no A/B" rule~~ Answered 2026-10-29: Rafi approved a
  temporary exception, recorded in `guides/prompt-management.md`.
