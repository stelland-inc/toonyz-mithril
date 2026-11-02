# Intent: Direction shots inconsistent, empty, or against the rules

- **Author:** Rafi Ramadhan
- **Issue:** #969
- **Type:** bug (epic: one child per cause, each gets its own intent when picked up)
- **Status:** draft
- **Date:** 2026-10-21

## Problem
A user reported four defects in Direction Analysis output:

1. `cinematicApproach` and `shotType` disagree, e.g. "extreme close-up" in the description but `shotType = medium`.
2. `directionPatternId`, `scenePurpose` and `directionGoal` are all null on some scenes.
3. Shaky / handheld camera on the emotional peak, which the emotional direction-type rule forbids.
4. Every clip has the same shot (e.g. all medium).

The reporting project has been deleted, so the screen cannot be confirmed. On prod and sandbox, Pass B has never failed outright (see Measurement). The symptoms have not been reproduced on another project. Code reading shows three causes:

- **A. Clip `shotType` is a placeholder nothing fills in (symptoms 1, 4).** Story Adaptation writes `shotType: "medium"` and `cameraMovement: "static"` on every clip (`story_adaptation_generation.py:701`), with a comment saying Pass B fills them. Pass B's merge (`story_reasoning.py:362-440`) never writes either field; only clip splitting does (`clip_splitting.py:84`). `cinematicApproach` is free text from Pass B, so it can name any shot. The shot the storyboard actually uses comes from `select_shot_and_camera` (`storyboard_clip_spec.py:146`), is not persisted, and the storyboard model overrides it on ~80% of clips (`shot_intent.py:22`). One clip can therefore carry three different shot values.
- **B. Direction fields are optional (symptom 2).** `scene_purpose`, `direction_goal` and `direction_pattern_id` are not in the schema's `required` list (`story_adaptation.py:185`). When the model omits all three, `select_direction_pattern` (`story_reasoning.py:171`) has nothing to fall back on. `directionType` and `sceneTier` are also derived from `scenePurpose` (`direction_type.py:45`), so a null here can move a scene out of the emotional type or the `core` tier.
- **C. The handheld ban loses to other instructions (symptom 3).** The ban exists (`direction_type_rules_v1.1.json:55,60`). Elsewhere handheld is offered or requested: the DA camera-mode list and fast-constraint clause (`direction_analysis.py:356-365`), `style_mood` inheriting phrases like "handheld urgency" (`:178`), the `climax_explosive` rhythm (`storyboard_clip_spec.py:237`), and the `duel` archetype default (`shot_camera.py:34`). The QA check catches it but only warns (`direction_analysis_qa.py:447`). Cause B can also skip the peak-only rule entirely.

## Proposed outcome
- For every clip, the shot size shown to the user and the shot size named in `cinematicApproach` agree. No displayed `shotType` is a default nobody chose.
- Within a scene of more than one clip, shot sizes vary unless the direction says otherwise.
- Every newly adapted scene has a non-null `scenePurpose`, `directionGoal` and `directionPatternId`.
- No pipeline instruction (prompt text, archetype default, rhythm guide) asks for handheld or shake on any direction type, and none asks for a fast camera move on an emotional-type `core`-tier clip, matching v1.1. The QA check stays warn-only, and its violation count on these rules drops against the baseline.

## Affected users and systems
- Users: PD, creator.
- Pipelines and project types: text-to-video types that run Story Adaptation and Direction Analysis (`text-to-video`, `text-to-video-nsfw`). Anime-bg variants drop both stages. Whether `webnovel-trailer` runs them is unchecked.
- Stages: `StoryAdaptation`, `WebnovelStoryboardGenerator`, `DirectionAnalysis`.
- Backend: `story_adaptation` job (main call and Pass B direction pass), `storyboard`, `direction_analysis` handlers and their QA.
- Data: adapted scene/clip docs (`shotType`, `cameraMovement`, `cinematicApproach`, `scenePurpose`, `directionGoal`, `directionPatternId`, `directionType`, `sceneTier`); DA docs. Old docs with null or placeholder values must still load.
- Prompts: likely the story adaptation main and direction prompts, the DA prompt, and the storyboard clip spec. Each changed prompt needs a version bump and relock.

## Constraints
- A clip's shot is defined by the storyboard prose (the text that becomes the video prompt), not by Pass B or `select_shot_and_camera`. Stage 35 has no shot decision yet. (Rafi, 2026-10-21)
- Camera rules follow `direction_type_rules_v1.1.json` as written: shake banned for every type (including action and `duel`), fast moves banned on emotional peaks. (Rafi, 2026-10-21)
- The type-avoid QA stays warn-only; no blocking or regeneration. (Rafi, 2026-10-21)
- New gates default OFF.
- Prompt text and version are lockfile-bound on both sides.
- Pass B is fail-open by design; a Pass B failure must not fail the job.
- Story Adaptation latency was just cut (mean 145s to 110s); no extra LLM call without measuring it.
- Measure on sandbox first.

## Out of scope
- Rewriting existing projects' docs, including legacy-shape Story Adaptation docs that predate the direction fields.
- Making the storyboard model obey `select_shot_and_camera` in its prose (the ~80% override is a known, measured gap; see `shot_intent.py`).
- Judge-gate thresholds beyond the handheld/fast-move rule.

## Measurement
Firestore read (2026-10-21, completed text `story_adaptation` jobs, last 120 days):

| | Sandbox | Prod |
|---|---|---|
| Jobs / scenes / clips | 274 / 1,077 / 1,837 | 139 / 643 / 2,167 |
| Jobs where Pass B failed outright (every scene null `cinematicApproach`) | 0 | 0 |
| Scenes with null `cinematicApproach` | 2 (1 job) | 0 |
| Scenes with all three direction fields null | 8 (0.7%), 7 jobs | 4 (0.6%), 4 jobs |
| Scenes with null `scenePurpose` | 18 (1.7%) | 9 (1.4%) |
| Clips with `shotType == "medium"`, jobs with prompt stamps (recent) | 1,410 / 1,837 (77%) | 550 / 633 (87%) |
| Clips with `shotType == "medium"`, all jobs | 77% | 881 / 2,167 (41%) |

Pass B does not fail outright. The three direction fields are shown only on the Story Adaptation screen (`AdaptedStoryTable`, `ScriptTable`), read from the saved part docs (`projects/*/storyAdaptation/data/parts/*`). Saved docs compared with their job results (all time):
- Sandbox: 6 of 962 saved scenes all-null; the job result was null too for all 6. Model omission, not an edit or save path.
- Prod: 227 of 623 saved scenes all-null, all null in the job too. Their docs use the legacy scene shape (`estimatedClipCount`, `keyDialogue`, no `clips`), which predates the direction fields.
- No scene, in either environment, had the fields in the job and lost them in the saved doc.

So symptom 2 comes from rare model omission on current docs, or from a legacy-shape doc. Symptom 4 is near-universal on recent jobs; the non-medium remainder is probably split clips (`clip_splitting.py:84`), unverified.

No baseline yet for symptoms 1 and 3. First step: on a set of recent sandbox projects, count per clip (1) `cinematicApproach` shot size vs. stored `shotType` disagreement, (2) scenes with all three direction fields null, (3) `type_avoid_rules` QA violations on emotional `core` scenes, (4) scenes whose clips all share one `shotType`, (5) scenes with null `cinematicApproach` (Pass B failed outright). Re-run the same count after each child ships.

## Open questions
- Originator suggests order: baseline, then A, then C, then B. A affects most clips on recent jobs (77-87%). B affects under 1% of current scenes and has no save-path bug, so it moves last. Legacy-shape docs are not migrated (Out of scope).