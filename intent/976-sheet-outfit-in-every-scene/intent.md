# Intent: The sheet's outfit shows up in scenes where the character wears something else

- **Author:** Rafi Ramadhan
- **Issue:** #976
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-10-26

## Problem
A character's design sheet shows one outfit. Every frame and video of that character is
generated with the sheet attached, so the character wears the sheet outfit in every scene,
even when the story says otherwise (in bed, in the bath, at a wedding, in disguise).

Source: manual production pilot of 〈The Guardian of the Four Gods〉 ep. 1 (Higgsfield,
10/16–10/23), feedback log 2026-10-23 (not in the repo), section 6, rule R3.
- G3 wake-up: Narin woke up in bed in her street clothes from the sheet. Worker: "falls
  asleep in street clothes".
- Fix: one line in the prompt, "in this scene she wears loose pastel pajamas, not the
  outfit from the reference sheet". G3a accepted. The log notes "sheet outfit sticks to
  every scene".

What Mithril does, from the code:
- IdConverter makes a separate character variant (own ID, own sheet) only for a
  *recurring* outfit mode, e.g. school uniform ↔ battle armor (Condition 2,
  `app/prompts/id_converter.py`). Scene-specific states are explicitly not variants.
- #968's rule keeps a variant's description to its lasting look and usual outfit; scene
  states stay out of the sheet. That is correct for the sheet, but nothing else carries
  the scene's outfit forward.
- So a one-time outfit has no home: it is not a variant, not on the sheet, and there is no
  per-scene field for it. Whether the storyboard's image prompt happens to mention it, and
  whether that wins against the attached sheet, is not known.
- Unclear edge: pajamas could be read as "plausibly worn again" and become a whole
  variant with its own sheet. Which way IdConverter goes on such cases is not measured.

## Proposed outcome
1. When the source text puts a character in a different outfit for a scene, that scene's
   frames and video show the outfit the text describes, not the sheet outfit.
2. Scenes where the text says nothing about clothes keep the sheet outfit (no change).
3. Face, hair and body still match the sheet in the changed-outfit scenes.

## Affected users and systems
- Users: PD, creators
- Pipelines and project types: text-to-video, all types; NSFW variants
- Stages: `story-adaptation` (knows the scene), `webnovel-storyboard` (writes image
  prompts), the frame-image stage, `direction-analysis` and WebnovelTrailer video
- Backend: story adaptation and/or storyboard prompts; IdConverter only if the variant rule
  is touched
- Data: possibly a per-scene field; old scenes without it must load and behave as today
- Prompts: likely story adaptation and/or storyboard; version bump and relock

## Constraints
- Depends on `intent/character-variant-sheets-collapsed/`: while a clip can get the wrong
  variant's sheet, an outfit check on its output measures that bug, not this one. Design
  and work start after that fix.
- New behavior behind a gate, default OFF.
- Must not change #968's rule that sheets carry only the lasting look.
- Image prompts stay short (Gemini image 400s on long prompts).

## Out of scope
- Recurring outfit modes that already become variants (Condition 2).
- Temporary marks (blood, bruises, sweat): #968 territory.
- Other pilot rules.

## Measurement
No baseline. First step: in sandbox projects, find scenes where the source text names a
different outfit (or where it is clearly implied, like bed or bath), and count how many of
their frames show the sheet outfit instead. Also record which of those cases IdConverter
turned into a variant. Scene set fixed before counting.

## Open questions
- Does the outfit have to come from the text, or should "clearly implied" (in bed → night
  clothes) count too? Implied outfits mean the model invents clothing. (PD)
- Should a one-time outfit ever become its own variant and sheet, or always stay text-only?
  (PD)
- Is this common in the client's titles, or mostly a fantasy/slice-of-life thing? (answered
  by the count)
