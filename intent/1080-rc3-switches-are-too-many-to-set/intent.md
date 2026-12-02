# Intent: RC3 has too many switches to set, and what runs in sandbox doesn't reach production on its own

- **Author:** Rafi Ramadhan
- **Issue:** #1080
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-12-02
- **Decision:** the owner, 2026-12-02: a feature that runs well in the sandbox goes to production with the next
  sandbox → `main` merge. This replaces, for Step 4's reading and editor pass, the owner decision of 2026-11-25 that kept
  them in the sandbox only.

## Problem

- **125 `rc3_*` settings, 97 of them on/off switches,** read in about 300 places. A deployment has to know which ones to
  set, and nothing tells it.
- **Sandbox and production drift apart without anyone deciding it.** On 2026-12-02 the sandbox `.env` sets 8 RC3
  switches and production's sets 4. `RC3_NATIVE_AUDIO_ENABLED` is on in the sandbox and off in production, and nobody
  chose that.
- **A merge brings switches production doesn't know to set.** `main` (production, last merged 2026-11-24) has 6 RC3
  settings; the sandbox branch has 125. Everything validated in the sandbox since then arrives in production
  switched off unless someone copies the right lines into production's `.env`.
- **Some sandbox values aren't in any `.env`.** Direction reading and editing are turned on by code when the process is
  the sandbox, and so are the three switches they need (one framing, shot budget, workflow contract). Reading the
  sandbox `.env` doesn't show them.
- **The comment on `rc3_enabled` says production keeps it off.** Production has it on.

## Proposed outcome

1. **The 12 switches that are on in the sandbox are removed.** Their code always takes the "on" path:

   | Switch | Production today | After the next merge |
   |---|---|---|
   | `rc3_dialogue_lipsync_enabled` | on | on (no change) |
   | `rc3_scene_text_enabled` | on | on (no change) |
   | `rc3_music_enabled` | on | on (no change) |
   | `rc3_native_audio_enabled` | off | on |
   | `rc3_semantic_review_enabled` (#1059, a paid call per script run) | not in `main` | on |
   | `rc3_sheet_edit_redraw_enabled` (#1071) | not in `main` | on |
   | `rc3_correction_signals_enabled` (#1072) | not in `main` | on |
   | `rc3_direction_reading_enabled` (Step 4) | not in `main` | on |
   | `rc3_direction_editor_enabled` (Step 4, about $0.11 per direction) | not in `main` | on |
   | `rc3_one_framing_enabled` | not in `main` | on |
   | `rc3_shot_budget_enabled` | not in `main` | on |
   | `rc3_workflow_contract_enabled` (stricter approvals) | not in `main` | on |

2. **The sandbox's own defaults go.** No feature is turned on because a process is the sandbox, so the sandbox
   defaults, the Step 4 prerequisite check and the Step 4 deployment report are removed. The sandbox guard stays: it
   still keeps the sandbox off production's data.
3. **Only `RC3_ENABLED=true` is needed** in the sandbox's and production's `.env` for these features. Old lines for
   removed switches are ignored (`extra="ignore"`) and can be deleted at leisure.
4. **The page keeps working with either backend.** `/rc3/config` still sends `workflowContract`, `semanticReview`,
   `correctionSignals` and `sheetEditRedraw`, always `true`, so a web app older or newer than the backend reads the
   same values. The web app's own copy, `NEXT_PUBLIC_RC3_MUSIC_ENABLED`, is removed: the music panel and route are
   always there.
5. **The rule from here on:** a new switch defaults to off. Once it runs well in the sandbox, it's removed before the
   merge that takes it to production, instead of being added to production's `.env`.

## What "always on" means for production

Production runs the ElevenLabs lip-sync path today (lip-sync on, native audio off). With native audio always on
(owner, 2026-12-02: clips are Seedance only), every voiced clip is Seedance's own audio:

- ElevenLabs only records a short voice reference per speaker; no ElevenLabs line ships.
- No transcript gate: the words Seedance says are not checked against the script (the transcript is only for caption
  timing), and the voice is Seedance's, guided by the reference, not the Voice Bible voice itself.
- The clip-time stops of the ElevenLabs path no longer apply to clips: a line too long to lip-sync, an ElevenLabs key
  refused or out of quota, a voice not approved in the Voice Bible. The plan step still sizes shots to their lines.
- The ElevenLabs preparation in `rc3_clip_generation.py` can no longer run. It is left in place, with the checks on
  its result, and removed in a follow-up; its handler tests are removed now.
- The durable runtime's resume of a Seedance task and its poll-error retry are in the non-native branch only, so they
  now apply to silent drafts only. The durable runtime is off in both environments today.

## Measurement

- The sandbox behaves as before for the switch set it runs (its `.env` of 2026-12-02 turns all 12 on), so the #1073
  baseline and the #1075 noise study are not affected.
- Three recorded baselines changed, each for a reason named here: the switch-matrix golden (its recorded switch set had
  scene text and native audio off; voiced clips now take the native path and frames carry scene text), the derived
  fields golden (only the whole direction doc, which now has `shotBudget`), and the script worker golden of M1 U3
  (`sceneText` on every ready run).
- After the change, the sandbox's and production's `.env` need no RC3 line other than `RC3_ENABLED` for these features.
- Before the next merge, every row of the table above that changes production has been seen working in the sandbox.

## Out of scope

- **The 84 switches that are off in the sandbox.** They stay as they are (off, nothing to set). Whether each is kept or
  deleted with its code is a later step, by area, with the roadmap owner.
- **The quality profiles.** They lose the three removed keys and are otherwise unchanged.
- **Removing the four `/rc3/config` keys** and the page code that reads them: after both sides have shipped.

## Open questions

- **Q1. Cost.** Production pays for the semantic review on every script run and the editor pass on every direction
  after the next merge. Whoever owns the budget should agree before that merge.
- **Q2. Which sandbox switch set is the real one.** The switch-matrix test records a sandbox `.env` read on 2026-11-29
  (`tests/contracts/switch_matrix/local_switch_set.json`) with `RC3_QUALITY_PROFILE=rc3.v4` and about 20 RC3 lines. The
  `.env` read on 2026-12-02 has 8 RC3 lines and no profile, and a local `mithril-backend/sandbox/.env` copy has 5
  (`RC3_FIDELITY_CONTRACT_ENABLED` among them). They can't all be the sandbox the eval runs on.
