# Plan: Episode carry-forward and series voices for RC3, behind gates

Source: intent/rc3-episodes-forget-the-episode-before/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Gates

| Gate | Needs | Effect |
|---|---|---|
| `RC3_CARRY_FORWARD_ENABLED` | scene graph | A completed final cut stores `projects/{p}.rc3EndState`. A script run of a project with `predecessorId` sends the predecessor's end state to 01 as `previous_state` and records `previousStateFrom`. |
| `RC3_SERIES_VOICES_ENABLED` | — | Lip-sync voices come from the cast: `series/{s}/rc3VoiceCast/{sha1(identity)}` when the project has a series, else `projects/{p}/rc3VoiceCast/...`. |

Neither gate adds a paid call.

## End state

`rc3_episode_state.end_state_from_graphs(direction, sceneGraphs)` walks the direction's scenes in order and skips scenes with no graph or a failed one. Per scene it takes `rc3_scene_graph.end_state`:
- every character present at the scene's end is overwritten with: last scene, place (zone description), outfit, condition and held props (descriptions). A character who left keeps their earlier entry;
- every prop is overwritten with: holder, place and last scene;
- `lastScene` is the last usable scene's id, first place and time of day.

The output is `{version: 1, note, lastScene, characters[], props[]}`. The note tells 01 that the values are last seen and may revert.

The cut handler stores the end state after `set_project_final_video`, adding `runId`, `directionId` and `cutJobId`. It fails open: an error is logged and the cut stays completed.

## Series voices

`rc3_lipsync.cast_voice(project, speaker, gender, hashed)`:
1. **Identity:** `glossary_identities` maps the glossary entity's name for the variant, so all variants share it; the speaker id is used when the variant is unknown.
2. **Lookup:** an identity in the cast gets its stored voice.
3. **New identity:** `pick_voice(identity, gender, used)` takes the first voice of the gender pool from the identity's hash position that the cast does not use; when all are used, the hash position.
4. **Claim:** `claim_cast_voice` creates the cast doc. `create()` is atomic, so a parallel clip that loses the race reads the winner's voice.
5. **Errors:** any error gives the hashed voice, as today.

## Files that change

**Backend (`mithril-backend/`)**

| File | Change |
|------|--------|
| app/core/rc3_episode_state.py (new) | `end_state_from_graphs`, `episode_end_state` |
| app/core/voice_assignment.py | `glossary_identities`, `pick_voice` |
| app/services/firestore.py | `set_project_rc3_end_state`, `_voice_cast_ref`, `list_cast_voices`, `claim_cast_voice` |
| app/workers/handlers/rc3_cut_generation.py | `_keep_end_state` on completion |
| app/workers/handlers/rc3_script_generation.py | `_previous_state`; the 01 payload's `previous_state`; `previousStateFrom` |
| app/workers/handlers/rc3_lipsync.py | `cast_voice`; `prepare` uses it with the gate |
| app/config.py | the two gates |
| tests/test_rc3_series.py (new) | the end state (last seen, a character who left, a failed scene, a stale graph); `_previous_state` cases; the 01 payload; the cut stores the end state, never fails on it, and does nothing without the gate; identities and voice picking; casting across variants, a new identity, errors; `prepare` with the gate on and off |

**Frontend**

| File | Change |
|------|--------|
| services/firestore/types.ts | `Rc3Run.previousStateFrom?` |
| RunDetail.tsx + test | "Continues from where the previous episode ended" |
| public/translations.csv (+ generated) | `rc3_script_previous_state` |

## Measurement (in the end-of-work QA run)

- **Carry-forward.** Approve ep.1's final cut, then run ep.2's script, with `predecessorId` set. Check that 01's story pack reuses ep.1's IDs and places, and that it does not force ep.1's last outfit into a new day.

  This needs a paid run of 01 and 02 only, about $1.
- **Voices.** Generate two dialogue clips of the same character in two projects of one series, and of an age variant. The voice ids match. This needs a valid ElevenLabs key.

## Verification

- **Backend:** series tests 7 passed; full suite 3,838 passed; 8 failures, the same known environment failures as before.
- **Frontend:** RunDetail tests 30 passed; `tsc` and ESLint clean; translations valid.
