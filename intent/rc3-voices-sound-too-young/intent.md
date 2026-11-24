# Intent: RC3 voices sound too young, and the PD cannot choose them

- **Author:** Rafi Ramadhan
- **Issue:** #1033 (task 3 of #1031)
- **Type:** bug
- **Status:** accepted
- **Date:** 2026-11-18

## Problem

PD feedback 2026-11-17 (#1031): in an RC3 video the voices sound much younger than the
characters. Now that #1030 voices every dialogue line, every clip with a line has this problem,
and the PD has no way to change a voice.

How a voice is picked today (`mithril-backend/app/core/voice_assignment.py`):

- One fixed pool of 10 ElevenLabs voices (`DEFAULT_VOICE_POOL`), hashed on the speaker's
  glossary ID within that gender's half of the pool. Age is never read.
- `voice_overrides` exists as a hook but nothing fills it. There is no per-character voice a PD
  can set.
- **The pool is not the voices the code names.** ElevenLabs label check 2026-11-18
  (`GET /v1/voices/{id}` on each pool ID): 9 of the 10 IDs are retired Legacy voices that now
  route to a replacement. Only Bella's ID is unchanged (now "Sarah").

  | Pool entry (code) | Now resolves to | ElevenLabs labels / description |
  |---|---|---|
  | Rachel, female | Janet | woman, no age label (also the narrator) |
  | Drew, male | Wyatt | male, middle-aged |
  | Clyde, male | Kaelen | gravelly male bass-baritone, no age label |
  | Domi, female | Elara | female, no age label |
  | Dave, male | Geoffrey | young male |
  | Fin, male | Peter | young male, tenor |
  | Bella, female | Sarah | female, young |
  | Antoni, male | Adam | male, middle-aged |
  | **Elli, female** | **Peter** | **young male, tenor** |
  | Josh, male | Craig | young man |

  So the "female" half holds a male voice (Elli → Peter), Fin and Elli are the same voice (9
  distinct, not 10), none is elderly, and all are English-accented. Not yet confirmed by ear that
  TTS on the old ID plays the replacement (the resolved record says so).
- **Two pool voices stop working soon.** ElevenLabs help center (checked 2026-11-18): all
  Default voices "will expire on December 31, 2026". Sarah and Adam are Default voices.

The voice heard is the ElevenLabs voice, not Seedance's. Both RC3 paths ship ElevenLabs audio:
the lip-sync path re-times our line onto Seedance's mouth with `atempo` (pitch kept,
`core/lipsync_warp.py`), the mux path lays our lines down directly, and Seedance's own voice is
stripped (`workers/handlers/rc3_lipsync.py`, "strip audio").

Related gaps from the #1030 sandbox run:

- **Unknown gender gets either gender.** With glossary gender `unknown` the hash uses the whole
  pool: 한여름 (female) got Josh (male) on `mJAIrIoS`.
- **Narrator collides with characters.** The narrator (`NARRATOR_VOICE_ID`, Rachel) is also in
  the female half of the pool.

## Proposed outcome

- The PD can see each RC3 character's voice, hear it, and change it to any voice on a vetted list.
  The choice sticks for that character in every shot and every re-run of the project (series
  carry-over is a later issue, decided 2026-11-18).
- With no choice made, every character still gets a voice automatically from the same list,
  matched to its gender when the glossary knows it. Age matching is not attempted: the PD picks by
  taste.
- The vetted list is the new pool (below): Korean-native Voice Library voices. No retired or
  expiring voice remains in use, and no voice reaches a line under an ID that only redirects.
- No character uses the narrator's voice.
- A voice that ElevenLabs is about to remove, or that no longer resolves to the voice we listed,
  shows up in a log before it reaches a PD's video.
- Checked by: on a sandbox project, the PD changes one character's voice and the next render of
  that character's lines uses it; an untouched character keeps its automatic voice; the narrator
  voice is never assigned to a character.

The vetted list, picked by Rafi by ear 2026-11-18 (all ko-KR, standard rate, 730-day notice
period, no live moderation):

| Group | Voices (Voice Library ID) |
|---|---|
| Young woman | Anna Kim `uyVNoMrnUku1dZyVEXwD`, Han `8jHHF8rMqMlg8if2mOUe` |
| Middle-aged woman | Selly Han `ETPP7D0aZVdEj12Aa7ho`, Bomisori `7oLyBHyhxAjrctX6ZQlw` |
| Older woman | Joy `l8LvKdZAWSv8LAgdmF9j`, Haemi `ZjAPD4f11zlnEnZpKDgo` |
| Young man | Krys `1W00IGEmNmwmsDeYy7ag`, David `v1jVu1Ky28piIPEJqRrm` |
| Middle-aged man | Hyuk `ZJCNdZEjYwkOElxugmW2`, Bin `jB1Cifc2UQbq1gR3wnb0` |
| Older man | Jang Ho `UmYoqGlufKxhJ6NCx5Mv`, Bongpal `PLfpgtLkFW07fDYbUiRJ` |
| Narrator (no character uses it) | Rosa Oh `sf8Bpb1IU97NI9BHSMRf` |

The Korean library has no child voices; a child takes a young voice until one exists.

## Affected users and systems

- Users: PD.
- Pipelines and project types: text-to-video, RC3 only.
- Stages: an RC3 stage where the PD sees characters (where the picker lives is a design
  question); the RC3 clip stage (lip-sync and mux, #1009 / #1030) and the final cut.
- Backend: `core/voice_assignment.py`, `workers/handlers/rc3_lipsync.py` (`voiced_lines`).
- Frontend: `src/utils/voiceAssignment.ts` (parity pair with the backend hash) and the picker.
- Data: a stored per-character voice choice (per project); projects with no choice must still
  get a voice.
- Prompts: none.

## Constraints

- The automatic voice is the default; the PD never has to pick (ease of use). The picker only
  offers the vetted list, never a free voice ID.
- Deterministic: same character, same choice or same inputs, same voice.
- The frontend↔backend hash parity holds, or is deliberately retired with both sides changed.
- Use voice IDs directly; never rely on the Legacy redirect. No Default voices.
- TTS cost per line unchanged (all listed voices are standard rate). Changing a voice re-voices
  that character's lines: a mux clip re-mixes for cents, a lip-synced clip needs a new render
  ($0.61–0.97), so the PD sees which before confirming. Existing clips are not re-voiced
  automatically.
- Must land before 2026-12-31, when the Default voices expire. Sandbox first, then prod.

## Out of scope

- Matching voices to age automatically.
- Child voices (none in the Korean library); Voice Design or cloning per character.
- Lip-sync timing (task 4), SFX/BGM (tasks 2a, 2b), emotion or delivery per line.
- A Seedance-made voice (dropped probe, `probe.md`; a later issue behind a default-OFF flag).

## Measurement

1. Done 2026-11-18: ElevenLabs labels for the old pool (table above).
2. Baseline before the change: list the voices assigned today on a sandbox RC3 project
   (`OFfO2U7z` or `mJAIrIoS`) per character, with the gender the glossary gives.
3. After: the check in Proposed outcome, plus the health log showing every listed voice resolves
   to itself with no pending removal.

## Open questions

All answered by Rafi, 2026-11-18:

1. Unknown gender: when the glossary gender is `unknown`, read gender from the RC3 asset
   description before drawing the automatic voice. Only when both are unknown does it draw from
   the whole list; the PD can still fix it in the picker.
2. A choice made for `C_X_PRESENT` does not apply to `C_X_YOUNG`. Each variant has its own voice.
3. A sandbox project is enough to verify; the PD's own project is not re-checked.
