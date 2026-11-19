# Intent: RC3 on-screen text comes out wrong

- **Author:** Rafi Ramadhan
- **Issue:** #1037 (task 5 of tracker #1031; sub-issue of #979)
- **Type:** bug
- **Status:** accepted
- **Date:** 2026-11-19

## Problem
PD feedback, 2026-11-17, on an RC3 video: the story has a note that reads 「고마워요, 서윤 누나.」,
the text was lost, and the video showed invented text instead (#1031, problem 5; #1031 quotes it
as 「고마워, 서윤 누나」).

Read-only check of the PD's prod project `nlfRNvVcy4gqz2V8fUke` (2026-11-19; run `b9b15c6b`,
direction `8158e15a`, newest storyboard `5eeeed1f` and plan `440617f8`):
- The script has two written lines, both on one item `I_PAPER_NOTE` (종이쪽지):
  '아빠, 오늘은 다리로 가지 마세요' (beat `S02_B03`, shot `S02_SH03`) and
  '고마워요, 서윤 누나.' (beat `S05_B02`, shot `S05_SH01`).
- Scene Direction **kept** both: `S02_SH03` and `S05_SH01` carry the exact words.
- The newest storyboard (05) **dropped** both: neither frame's `visual_instruction` has the text,
  so neither frame prompt nor clip `sentPrompt` does. Two older storyboards on the same direction
  kept '아빠, 오늘은 …' in `S02_SH03` and asked the image model to draw it. So 05 drops or keeps
  the text from run to run; the loss is at 05, not at direction.
- The note's sheet is one plain paper note; it carries no text.
- Side finding (separate bug, not this issue): in `S05_SH01` the note is tagged `CHAR:I_PAPER_NOTE` (direction, storyboard, plan
  and clip), so the clip sent its sheet as a "character sheet", from a different prop doc than
  `S02_SH03`'s `ITEM:I_PAPER_NOTE`.

Observed: written text the story shows on screen (a note, letter, phone message, sign) is lost
on the way to the video, and the video model draws made-up Hangul-like marks.
Expected: the reader sees the story's exact words.

What the code shows today:
- The brief's text policy is always empty: `src/components/Mithril/Rc3Script/utils/brief.ts:36`
  sets `text_policy: { overlays: [], scene_text: [] }`, and no code fills `scene_text`. The
  policy is carried into every direction context (`rc3_video.py:207`, `contracts.py:78`) but
  carries nothing.
- The RC3 prompts already expect it: `04_assets.txt` links props with text to approved
  `scene_text`; `05_storyboard.txt` says text needing `scene_text` goes through an approved
  path, not drawn by the image model.
- Seedance cannot draw Hangul reliably (#1031). Each clip gets a start frame plus reference
  images (`rc3_clip_generation.py:389-392`); the same references feed frame generation
  (`rc3_frame_generation.py:144`). Item references exist (`rc3_binding.py`, `ITEM:`; #999).

Smallest repro: an RC3 project whose story shows a written line on screen; run script through
video; the text is missing from the storyboard frame and wrong or invented in the clip.

## Proposed outcome
- When the story shows written text on screen, its exact words are kept from the script
  through to the shot that shows it, and the PD can see and correct them.
- In the rendered clip that text is readable and matches the story word for word, at the start,
  middle and end of the shot. A clip where it does not is flagged, not shipped silently.
- Shots with no on-screen text are unchanged.

## Affected users and systems
- Users: PD.
- Pipelines and project types: RC3 (text-to-video types on the RC3 stages).
- Stages: `rc3-script` (where the text is found), `rc3-sheets`, `rc3-direction`, `rc3-storyboard`, `rc3-video`.
- Backend: RC3 direction, frame and clip handlers; asset binding.
- Data: brief `text_policy.scene_text` (empty today); old runs with an empty policy must still
  load and render as now.
- Prompts: likely RC3 script / direction / asset prompts (lockfile + version bump apply).

## Constraints
- Originator suggests (agreed 2026-11-19): carry the exact text through `scene_text`; make an
  item sheet that carries the exact text, with the text drawn by us (not by a model), and send it
  as an item reference to frame and clip. Not an overlay (it would have to follow moving paper).
  The text need not be in the start frame: it can appear mid-shot.
- No insert shot (decided 2026-11-19, too complex: it adds a shot to direction, timing and the
  cut). If the text is wrong in a clip, the shot is flagged and the PD decides.
- Measure before building (below); the probe is paid and needs go-ahead.
- New behavior behind a gate, default OFF; verify on sandbox, then prod.
- No AI rewrite of the story's words.

## Out of scope
- Subtitles and dialogue captions; time cards.
- Fixing text the video model invents where the story has none (accidental text).
- Non-RC3 pipelines (A pipeline retired).
- Translating on-screen text.

## Measurement
No baseline: no RC3 run has ever carried `scene_text`. PD project `nlfRNvVcy4gqz2V8fUke`
(counted 2026-11-19): 2 written lines, 2 shots, 1 item; both lost at the newest storyboard.
1. Count, free: how many RC3 scripts on sandbox contain
   on-screen text, and how many shots show it.
2. Probe, paid (~10 Seedance renders, about $6-10, go-ahead needed): about 5 shots with a note
   (including `S02_SH03` and `S05_SH01` from the PD's project),
   each rendered with and without the text item-sheet reference. Score: text readable and exact
   at start / middle / end, by a person plus OCR against the expected text.
Done when: the probe shows how often the item-sheet reference holds the text, and on sandbox every
shot with on-screen text either shows it exactly or is flagged.

## Open questions
Answered 2026-11-19 (Rafi):
- On-screen text = written objects only (note, letter, phone, sign); no titles or chapter cards.
- The text is found in the RC3 script step (`rc3-script`).
- The PD's prod project `nlfRNvVcy4gqz2V8fUke` is used for the read-only count and as a probe
  shot.

- Long text (a full letter): only the line the story quotes is shown.
- Drawn text uses one default font and paper look for every story.
- The `CHAR:I_PAPER_NOTE` tag in `S05_SH01` is a separate bug, not this issue.
- One item can carry different text in different shots (the same 종이쪽지 holds two lines): one
  item, with its text per shot.

- If the reference does not hold the text, the shot is flagged for the PD; no insert shot.

No open questions left.
