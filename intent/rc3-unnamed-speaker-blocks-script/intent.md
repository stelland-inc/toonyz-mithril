# Intent: An unnamed speaker's line blocks the RC3 script

- **Author:** Rafi Ramadhan
- **Issue:** none yet
- **Type:** bug
- **Status:** draft
- **Date:** 2026-11-11

## Problem
When a line of dialogue is spoken by someone who is not in the run's entity list (a doctor, a nurse, an
announcer), the model writes the beat as `kind: "dialogue"` with `actor_refs: []`. The adaptation schema
allows that (`actor_refs` has `minItems: 0`); `check_script` does not (`DIALOGUE_SPEAKER_COUNT`, exactly one
speaker per dialogue beat, `app/prompts/rc3/contracts.py:30`).

Observed: the script is still saved as `ready` with `DIALOGUE_SPEAKER_COUNT` in `checkErrors` and the PD can
approve it. Beat `S04_B06`, `11월 30일 22시 35분, 한여름 환자, 사망했습니다`, is the evidence (sandbox run
`projects/OFfO2U7z0zypHCxTz8sG/rc3Runs/7c9d5589-ff17-4dbf-a274-1e443fa11779`, source paragraph `P0315`). The
model wrote it as `dialogue` with `delivery: "voiceover"` and `actor_refs: []`, so `checkErrors` is
`["DIALOGUE_SPEAKER_COUNT", "VOICEOVER_DISABLED"]`. Since `e528a387`, direction is refused with
`script_checks_failed`; before it, the run crashed in the video request (`IndexError` in `render_story`).

Cause: prompt 01 (story understanding) does not make an entity for someone who only speaks once. Checked
2026-11-11: none of the four runs on this chapter has a doctor, nurse, narrator or any medical staff in
`storyPack.entities`. Unnamed people do get an entity when they matter to the plot (`E_UNNAMED_DRIVER`), so the
model did not ignore a registered speaker; there was none to pick.

Misattribution trap: the same run has `C_HANYEOREUM_DECEASED_BODY` (한여름's body), which cites `P0315`, the
paragraph the line comes from. Any fix that picks the nearest entity would hand the death notice to the corpse.

The PD cannot get past this on their own: the speaker dropdown lists only registered entities, there is no UI to
add a glossary character, and the beat editor cannot change a beat's `kind`.

Voice today: such a line would ship silent anyway. `rc3_dialogue.job_line` (`app/core/rc3_dialogue.py:75-80`)
skips lip-sync for the whole clip with `unknown_speaker`, with no text or voice, so plain mux does not run either
(`rc3_clip_generation.py:516`). A registered speaker's line in the same clip is lost with it.

## Proposed outcome
**Chosen shape (A, 2026-11-11): an automatic narration beat.** After the model writes the script and before
`check_script` runs, a deterministic repair in `app/core/rc3_script.py` turns every dialogue beat with no speaker
into an `action` beat:

- `kind: "dialogue"` → `"action"`, `delivery` → `"visual"`, `actor_refs` stays `[]`. The line's text is kept
  (e.g. wrapped in quotes so it still reads as speech in the story view; exact wording is a spec decision).
  `source_refs` and `event_refs` are unchanged.
- An action beat with no actors is already valid (`contracts.py:33`; sandbox run `7cgUYuQ2…` saved
  `S04_B04 action []` clean), so nothing downstream changes: direction, sheets, storyboard and video treat it
  like any other action beat. The delivered package is untouched.
- The line is shown, not voiced. That is no loss: today it would ship silent (see Problem).
- The PD does nothing. The script saves clean and the run goes on to direction.
- The PD can see what was converted: the repair records each beat it changed (beat id, original kind, delivery,
  text) on the run doc, and the run detail shows a quiet note, e.g. "Line with no known speaker shown as
  narration: S04_B06". Not a red error.
- Only beats with **no** speaker are repaired. A beat naming an unknown or several actors keeps its check error.

Outcomes:
- A script run on source text with an unnamed speaker finishes with no `DIALOGUE_SPEAKER_COUNT`, and the line's
  text is still in the script (no story fact is dropped).
- The line is not attributed to any registered character.
- Measurable: on a probe set of source texts with unnamed speakers, the share of runs that save with
  `DIALOGUE_SPEAKER_COUNT` falls to 0 (baseline: 3 of 4 runs on this chapter), with the line present in every run.
- Measurable: no repaired beat had a matching speaker in `storyPack.entities` (the repair must not hide a model
  that ignored a registered speaker).

Alternatives considered (not chosen now):
- **B. "Make it narration" button** in the beat editor: same result, done by hand. Add later only if old runs
  need fixing without a re-run.
- **C. Prompt 02 rule** to write such lines as action beats: a delivered-package change, new runs only, and the
  model may still miss it, so A would still be needed.
- **D. Off-screen voice side list:** A, plus the converted text voiced over the clip via plain mux. Add later only
  if PDs ask to hear these lines.
- **E. Built-in "Unnamed speaker" entity:** keeps the line voiced, but touches about eight places across stages
  40–44 (contract, sheets list and its Create entries write, direction and frame missing lists, lip-sync,
  editor labels). Too much for this bug.

## Affected users and systems
- Users: PD (no longer blocked) and admin.
- Pipelines and project types: RC3 only (stages 40–44); all project types that run it.
- Stages: script (40) only. Stages 41–44 see an ordinary action beat.
- Backend: `app/core/rc3_script.py` (new repair, outside the package), `rc3_script_generation.py` (calls it
  before `run_check_script`, stores the repair record).
- Frontend: the run detail shows the repair note; the type gains the new run field.
- Data: the run doc's `script` (stored repaired), a new field listing repaired beats. The model's raw reply stays
  in the S3 call record. Old runs keep loading; the new field is absent on them.
- Prompts: none.

## Constraints
- The delivered package under `app/prompts/rc3` stays byte-identical to `SHA256SUMS.txt`.
- No new user setting (ease of use, no knobs).
- No gate proposed: the repair fires only on a beat that today blocks the run, and changes nothing else. If a
  gate is added after all, it defaults OFF and the 0% target holds with it on.
- `check_script` is unchanged, so the beat editor and the backend still agree on what a valid beat is.
- PD edits work as today: `modelScript` freezes the repaired script on the first edit, so "reset" goes back to
  the narration beat, not to the broken dialogue beat.
- Old runs that already carry the error keep being refused at direction. The way out is re-running the script
  stage; no backfill.

## Out of scope
- Voicing the line (alternative D).
- A UI to add or edit glossary characters (see #1013 for glossary gaps), and changing how IdConverter builds it.
- Prompt changes (alternative C).
- Already shipped: the beat editor's "select a speaker" placeholder (`cfff7823`), the direction refusal
  (`e528a387`), and the beat id in check errors (`2a7a9136`: `checkErrorRefs`, the run detail shows
  `DIALOGUE_SPEAKER_COUNT · S04_B06`, both direction refusals name the beat).

## Measurement
First data point (sandbox, read-only scan of every `rc3Runs` doc, 2026-11-11): four RC3 runs, in different
projects, cover this chapter. Three of the four saved with `DIALOGUE_SPEAKER_COUNT`:

| Run | Death notice (`P0314`/`P0315`) | `checkErrors` |
|---|---|---|
| `OFfO2U7z…/7c9d5589` | `S04_B06` dialogue, voiceover, no speaker | `DIALOGUE_SPEAKER_COUNT`, `VOICEOVER_DISABLED` |
| `X4NtOFTy…/c5f3482c` | `S03_B03` dialogue, voiceover, no speaker | `DIALOGUE_SPEAKER_COUNT`, `VOICEOVER_DISABLED` |
| `UP4g0O8q…/7a61a148` | `S03_B06` dialogue, spoken, no speaker | `DIALOGUE_SPEAKER_COUNT` |
| `7cgUYuQ2…/7645726e` | no beat in scene S04 carries the line (rest of the script not checked) | none |

The clean run is not a success: it appears to avoid the error by dropping the line. So each run is counted on
two things: whether it saves with `DIALOGUE_SPEAKER_COUNT`, and whether the unnamed speaker's line survives.

Cheap first proof: run the repair offline on the three stored error scripts and confirm `check_script` comes
back clean with the line kept. Then re-run the script stage on this chapter plus a few other texts with unnamed
speakers and count again.

## Open questions
- ~~Where does the repair record live?~~ Spec D5: run-doc field `unnamedSpeakerRepairs`.
- ~~Exact text of the converted beat?~~ Spec D3: the line in `“…”`, no lead-in.
- Separate issue or inside #1013? Leaning separate: #1013 is a character the script uses but the glossary missed;
  this is a speaker with no entity at all. Cross-link both ways. (Rafi)
- Old runs: is re-running the script stage acceptable, or is button B needed now? (PD)
