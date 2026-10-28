# Intent: Video prompts say nothing about who speaks or about manga symbols

- **Author:** Rafi Ramadhan
- **Issue:** #973
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-10-26

## Problem
Two things the video model adds on its own, which nothing in Mithril's video prompt
controls:

1. **Mouths that don't match the dialogue.** In the pilot, a character moved her mouth as
   if talking in a shot with no line. The cause was one shared line, "All dialogue spoken
   in Korean", which made the model add speech everywhere. A tag per shot fixed it (rule R4):
   `[NO DIALOGUE: nobody speaks, mouths stay closed]` / `[DIALOGUE: only the quoted line(s)
   above are spoken]`. It did not happen again after that.
2. **Manga symbols.** A floating "?" came out in the G3b doorway clip, in a video meant to
   look like anime (rule R9). Fixed with "no manga symbols such as '!' or '?'".

Source: manual production pilot of 〈The Guardian of the Four Gods〉 ep. 1 (Higgsfield,
10/16–10/23), feedback log 2026-10-23 (not in the repo), sections 5 and 6.

The CEO's 10/27 "Common Required Rules" block had R9 as rule 8 ("no on-screen text or
manga symbols"). It was dropped from that block on 2026-10-27 and left to this issue: the
LLM stages the block covers (5, 6b) cannot draw text, and no count says the problem exists
in Mithril yet.

How Mithril differs from the pilot, from the code:
- Mithril's video is silent. The WebnovelTrailer submit never sets `generate_audio`;
  dialogue is added afterwards by ElevenLabs TTS (#793–#795). So the risk is not extra
  speech but a mouth that moves with no line under it, or stays still while the added
  voice speaks.
- The Direction Analysis video prompt (`direction_analysis_video` v5) does not receive the
  clip's dialogue and says nothing about speaking or mouths. The fixed `Avoid:` list
  (`ALWAYS_AVOID` in `core/direction_beats.py`) is cuts, camera shake and flickering light.
- No video or frame-image prompt bans comic symbols. The text bans that exist are on manga
  input stages (panel cleanup, colorizer, storyboard editor), not on generated video.

Not known: whether either problem actually shows up in Mithril output. Nobody has counted.

## Proposed outcome
1. A count, on existing Mithril renders, of (a) clips where a character's mouth moves
   while the clip has no line, (b) clips where a character has a line but the mouth does
   not move, and (c) clips or frames with comic symbols ("!", "?", sweat drops, anger
   marks and similar).
2. For each of the three that is common enough to matter (threshold set with the PD before
   counting): after the change, the same count on new renders of the same clips is lower,
   and nothing else in those clips gets worse by PD review.
3. For any of the three that is rare: a recorded "no action" with the count behind it.

## Affected users and systems
- Users: PD (reviews), creators (see the output)
- Pipelines and project types: text-to-video, all types that end in the WebnovelTrailer
  video stage; NSFW variants too
- Stages: `direction-analysis` (writes the video prompt), the trailer frame-image stage
  (for symbols in frames), the WebnovelTrailer video stage
- Backend: direction analysis handler and prompts
- Data: none expected
- Prompts: likely `direction_analysis_video`, maybe the frame-image prompt; version bump
  and relock if changed

## Constraints
- Paid renders for the after-check: small fixed clip set, sized before spend.
- Prompt changes follow the lockfile rules (bump version, relock).
- Any new behavior behind a gate, default OFF.
- Keep video prompts short; long prompts already cause provider errors on image models.

## Out of scope
- Turning on native audio (`generate_audio`) or lip sync. Measured in #799: voice can't be
  chosen and timing is unpredictable; the TTS mux stays.
- Other pilot rules (R1, R3, R7, R10–R13).

## Measurement
No baseline. First step: pick a set of existing sandbox renders with and without dialogue,
have the PD (or a reviewer the PD names) mark the three counts above. Clip set, the
definition of "mouth moves", and the "common enough" threshold are fixed before counting.

## Open questions
- Has the PD already seen either problem in Mithril output, and on which project? (PD)
- When a clip has a line, should the mouth move at all, given the TTS voice is not
  lip-synced? A moving mouth that doesn't match may look worse than a closed one. (PD)
- Which renders to count: sandbox only, or prod projects too? (Rafi + PD)
- Do symbols come from the frame image (stage 09) or appear only in the video? Decides
  which prompt owns the fix. (answered by the count)
