# Intent: Background descriptions carry story text, so the background picture is drawn with people in it

- **Author:** rafiisakh-io
- **Issue:** #1121
- **Type:** bug
- **Status:** draft
- **Date:** 2026-12-14
- **Related:** #1120 (what a flagged frame does; this intent makes fewer frames flagged)

## Problem

A background sheet is drawn from its row's description. The image prompt is
`buildBgImagePrompt(style, promptDescription(row))`
(`src/components/Mithril/Rc3Script/hooks/useRc3Sheets.ts:829`).

The description is story text:
- it comes from the background doc, or else from the glossary entry or the place facts (`src/components/Mithril/Rc3Script/utils/sheets.ts:398`);
- the #1097 step translates it to English word for word (`promptTranslateV1`), and that English copy is what the draw sends.

So the image model is told what happens in a place, not what is in it. Sandbox project `H4hKO0TN2a3sPHknxfpW` (2026-12-14) shows the effect.

**L_NEW_DANANG_CAFE** was sent:
> "A downtown cafe in Da Nang decorated with ivy, where a lot of Korean is heard. The place where Suah drank condensed milk coffee, talked on the phone with 민희, and observed 최윤재 for the first time."

People check: **fail, 7 people** "at outdoor tables and inside a storefront cafe".

**L_DANANG_PUB** was sent:
> "An outdoor pub on a resort beach with ivy vines, where as night falls, the sunset and black darkness descend."

People check: **fail, 4 people** "sitting at a beach bar".

Both prompts kept the template's "no characters or people" sentence (the guard fix in `rc3-background-guard-drops-its-own-negation` has landed). It did not help, for two reasons:
- **The text asks for people.** Actions ("drank", "talked on the phone", "observed"), named characters, and crowd cues ("a lot of Korean is heard") describe people. A description that is all mood and names no objects ("as night falls, the sunset and black darkness descend") leaves the model to fill a busy place type with the people it usually has.
- **The model cannot hold a "no X" against that.** The model is `z-image-turbo` (`src/app/api/generate_bg_sheet/generate-image/route.ts`). It does not hold a negation in the prompt, or the negative prompt, against an affirmative cue. The route says so itself.

Consequences:
- **Every redraw fails the same way.** The PD redrew both backgrounds several times by hand and got people every time, because every redraw re-sends the same text.
- **Every keyframe drawn on them fails.** All 6 keyframes failed `BACKGROUND_PEOPLE_CHECK_FAILED`. S02_SH01–03 also failed the visual QA "crowd" check (10–12 people seen), and the video plan was blocked.

The cause was confirmed by a manual test on 2026-12-14, with the same template and the same model. A description rewritten as a set inventory drew a clean background:
- the place's fixed objects, materials, light and time of day;
- no events, names or sounds.

That is "prompt B": e.g. "An outdoor resort beach pub with ivy vines on a wooden frame, bar counter with stools, string lights, palm trees, sunset sky fading into night over the sea."

## Proposed outcome

1. **A background is drawn from a set-only description.** When the English copy of a background row's description is made (the #1097 path), a background row gets a set rewrite instead of a literal translation. The rewrite:
   - **keeps:** the place type, architecture, fixed elements and their materials, the props that belong to the set, light, weather and time of day;
   - **drops:** characters and their names, actions, dialogue, sounds, events, story history ("the place where …"), and any crowd cue;
   - **closes with a positive cue:** a short statement that the place is empty ("empty tables and chairs", "deserted"), instead of only a negation.

   It writes `descriptionEn` and `descriptionEnBasis` as today, so a changed Korean description is rewritten again.
2. **The PD's words are never rewritten.**
   - The Korean description stays as it is; it is the place's story record and the glossary's text.
   - An edited prompt (`promptBasis` set) is sent as the PD wrote it, as today (D11).
3. **The PD sees what was drawn from.** The background row shows the set text next to the description, so a PD can see why a picture has no people, and correct the set text if the rewrite dropped something that belongs to the set.
4. **The rewrite fails safe.** If the rewrite call fails, or its output still trips the person guard (`findPersonAssoc`), the row falls back to today's literal translation and the draw goes ahead (#1097 D4). The person check after the draw still reports the result.
5. **Behind a switch**, off by default: on in sandbox first, then on in production once the measurement below holds.

## Measurement

- **Baseline:** the people-check pass rate on the first draw of each background, taken from `rc3PeopleChecks`.
  - In `H4hKO0TN2a3sPHknxfpW` it was 0 of 2 backgrounds, after several redraws each.
  - Take the baseline over the sandbox projects that already have people checks.
- **Target:** at least 4 of 5 backgrounds pass on the first draw with the switch on, on the same descriptions.
- **Side check:** the rewrite must not lose the place.
  - **People removed:** in `rc3Places` records read from the new pictures, no fixed element the old description named is missing.
  - **Place kept:** the drawn pictures keep the place type and time of day; the PD checks this on a sample.

## Out of scope

- Changing the image model, or adding a second model for backgrounds.
- Making the planner or storyboard write set-only place facts upstream. The story text is right for the story steps; only the image prompt needs the set view.
- Catching character names in the background person guard. Names are not person words today, so the guard cannot see them; that is a separate change to `personExclusion.ts`.
- Plate and wall views drawn by the backend (`rc3_background_views.py`). They are drawn from the master picture plus their own description, and are not shown to be affected.
- The cafe's place-record duplicates (sign, door, window, lamp counted more often than the record lists them). #1120 reports them apart from people and stops them blocking frames.
