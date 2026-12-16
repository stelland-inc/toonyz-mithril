# Intent: Story parts are cut inside sentences, and some parts have too little to film

- **Author:** rafiisakh-io
- **Issue:** #1141
- **Type:** bug
- **Status:** draft
- **Date:** 2026-12-16
- **Related:**
  - `1143-rc3-parts-forget-the-part-before` (memory between parts; found on the same project)
  - #970 (its constraint: cliffhanger split points are chosen on purpose and are not moved)

## Problem

Sandbox project `Ti6STiVFalJJxwo7mErx` (마도사의 탑, vol. 1 ch. 1), split job `78bcf427-deb0-43b3-9df7-0e7427307929`
(2026-12-16), 4 parts.

### 1. The cut lands before the end of the sentence (bug, cause confirmed)

| Cut | Part ends | Next part starts |
|---|---|---|
| Part 1 → 2 | `…것을 반증한다` | `.` then `"시대가 변해도…` |
| Part 3 → 4 | `…정말 우습구나.` | `”` then `투구 속의 백작이…` |

The split before this one had the same fault: one part ended `…생길 정도였` and the next began `다.`

**Cause: a line break inside a word.** This file is wrapped at about 17 characters, often inside a word (`우습구\n나`,
`실\n렸다는`). The model returns the word whole, so the exact match in `find_split_point`
(`story_splitter_generation.py`) fails and the fuzzy step takes over. That step assumes both texts have the same length, so
each extra line break moves the cut one character early: one drops the `.` or `”`, more drop part of a word. Sometimes the
sentence is not found at all, and that cliffhanger is lost as a choice.

**How often.** On the 27 cliffhanger sentences stored for this project and `SszdM3iiHxC1Ap230k4Z` (the same chapter), the
function places 16 wrongly: 14 early, 2 not found.

Nothing checks the result. `ends_at_sentence_boundary` (`episode_slicing.py`) exists but is not used for these cuts, and
would miss the quote case: it accepts `나.` with the `”` left behind.

### 2. A part can have almost nothing to film (quality)

Part 1 is 700 characters, nearly all world-building. RC3 run `0ab05528` found one event (a man crushes a piece of armor) and
warned `INSUFFICIENT_SOURCE_EVENTS`: not enough for the 60-second target. The script has three beats and no dialogue.

The splitter balances event counts and keeps each part between 0.5 and 1.5 times the average length. Part 1 passes at about
0.55. It does not ask whether the events can be filmed.

### 3. A scene break is ignored (quality)

The source has a scene break (`* * *`) after the man leaves the battlefield. The cut falls a few lines before it, so Part 3
opens with the end of his exit, then moves to the war and the Count's camp.

## Proposed outcome

1. **Every cut lands after a whole sentence**, with its final punctuation and closing quotes. Line breaks in the source do not
   move it. The chosen cliffhanger does not change, only where it ends.
2. **A cut is checked.** One that is still inside a sentence is corrected or reported, never saved silently.
3. **No text is lost or repeated:** the parts joined together equal the source, apart from whitespace at the cuts.
4. **The PD is warned about a thin part** before adapting it.
5. **The PD is told when a scene break is close to a cut**, and can choose it instead.

Item 1 is a bug fix and can ship alone. Items 4 and 5 only inform: they do not move a cliffhanger (#970).

## Measurement

- **Baseline:** over the stored sandbox splits, the share of cuts that land inside a sentence, counted separately for files
  with and without line breaks inside words.
- **Target:** none after the fix, on the same sentences.
- **Regression cases:** the three cuts above, plus a normally wrapped file whose cuts must not change.

## Out of scope

- Changing how cliffhangers are scored or chosen.
- Re-splitting existing projects. Runs made from an old split stay tied to it.
- Removing line breaks when a file is uploaded. It would help here and make RC3's line-by-line source references follow
  sentences, but it changes the stored source for every stage, so it needs its own intent.

## Open questions

1. Can a PD move a cut by hand today? If so, items 4 and 5 may only need a notice next to it. (PD)
2. What makes a part too thin: filmable events, dialogue, or length against the target duration? (PD)
