# Spec: One honest shot per clip, no shake, direction fields filled

- **Issue:** #969
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-10-21

Ship in child issues, one at a time, in the order in [§10](#10-delivery-plan). Phase 0 (baseline)
gates the rest. Agreed order: baseline, A, C, B.

---

## 1. Summary

A user reported four Direction Analysis defects: `cinematicApproach` and `shotType` disagree, the
direction fields are null, the camera shakes on the emotional peak, and every clip has the same shot.

The intent traced these to three causes: A, the placeholder `shotType`; B, optional direction
fields; C, handheld instructions that override the v1.1 ban. Reading further for this spec found five
things that change the design:

1. **The four complaints are the PD's own v1.1 review rules.** `direction_type_rules_v1.1.json:281-283`
   (the `default` type's `avoid_rules`, "only errors that actually failed review", `:301`) says: don't leave
   `shotType`, `cameraMovement` or `cinematicApproach` empty; don't let `cinematicApproach` disagree with
   `shotType`/`cameraMovement`; no scene tag that doesn't match the content. `:257` asks for shot-size
   variety within a scene, and `:55`/`:60` ban shake. The report is a v1.1 compliance failure, so v1.1
   is the acceptance test.
2. **The video prompt is written by Direction Analysis, not the storyboard.** `build_direction_analysis_result`
   (`core/direction_analysis.py:64-156`) produces `videoPromptA-D`. Since #923 most clips use the
   beat format: `one continuous shot`, then the beats, then `Camera:`, `Light:`, `Style:` and `Avoid:`
   lines (`core/direction_beats.py:153-177`). **The beat prompt names no shot size.** The framing of a beat
   clip comes from its start frame, which is drawn from `imagePrompt`. The DA `dynamicDescriptionA-D`
   text that names shot sizes is kept "for archive" only (`prompts/direction_analysis.py:653`). The
   Direction Analysis panel shows that archive text, which is where "extreme close-up in the description"
   comes from.
3. **The rule table probably sets the start-frame framing.** V2 storyboards run in translation mode
   (`storyboard_generation.py:2148-2156`), which tells the model to "use `shotType` as the framing
   prefix" of `imagePrompt` (`storyboard_clip_spec.py:218`). That `shotType` is the `Shot:` line from
   `select_shot_and_camera` (`:146`). The function gives every clip in a scene its archetype's single
   baseline shot, and only the first clip (Visual Hook) and last clip (Double Contrast) differ
   (`shot_camera.py:98-121`). That would reproduce symptom 4 in the actual images, not just in the label.
   Unmeasured: how often `imagePrompt` follows the hint (M4).
4. **The `cameraMovement: "static"` placeholder hides the real camera choice.** `select_shot_and_camera` takes
   `clip.cameraMovement or scene.movement` (`shot_camera.py:103`). Every clip carries the placeholder
   `"static"`, so Pass B's `scene.movement` and the archetype camera never apply. The same goes for
   `production_context.effective_camera_movement` (`production_context.py:77`).
5. **The shake check misses the `Style:` line.** `evaluate_type_avoid_rules_qa` scans `cameraMove`,
   `lightingNotes` and beats (`direction_analysis_qa.py:435-444`), not `styleMood`. Pass B's prompt gives
   "Handheld urgency" as an example mood twice (`prompts/story_adaptation.py:1164`), DA inherits the mood
   verbatim (`prompts/direction_analysis.py:178`), and it lands in the beat prompt's `Style:` line next to the
   system-added `Avoid: camera shake`. The prompt contradicts itself and the QA check never sees it.

Also confirmed: `webnovel-trailer(-nsfw)` runs Story Adaptation and Direction Analysis too
(`projectTypes.ts:228-231`). This answers the intent's unchecked item.

This spec:

1. takes a baseline with a read-only audit; no model calls (§5.1)
2. derives one **final shot** per clip from the text that reaches the image and video models, saves it on
   the Direction Analysis result, and clears it when that text is edited (§5.2)
3. shows the final shot wherever a shot is shown, and stops showing the placeholder (§5.3)
4. adds a structured **shot plan** to Pass B, behind a gate. It feeds the storyboard hint so the frames
   vary and agree with `cinematicApproach`. It also stops the placeholder from hiding the camera choice
   (§5.4; needs confirmation, C2)
5. removes every handheld/shake instruction from the text-to-video prompts and rule tables, and widens
   the warn-only shake check (§5.5)
6. fills `directionGoal`/`directionPatternId` from `hookType` when `scenePurpose` is missing, behind a
   gate (§5.6)
7. turns the gates on in sandbox, measures with the same audit, then prod (§5.7)

### Decisions carried from the intent (2026-10-21)

| Decision | Effect on this spec |
|---|---|
| The source of truth for a clip's shot is the prose that becomes the model prompt, not Pass B or `select_shot_and_camera`. | §5.2 defines "final shot" from that text. For beat clips the framing in that text is `imagePrompt` (finding 2), so it is included. Pass B's plan (§5.4) is an input, labelled "planned", never shown as the truth. See C2. |
| The handheld/fast-move QA stays warn-only. | §5.5 changes instructions, enums and QA coverage, but never blocks or regenerates. The deterministic scrub is an option, default OFF (C4). |
| Follow `direction_type_rules_v1.1.json` as written. | Shake is banned for every type, `duel` and action included (§5.5). v1.1 also supplies the acceptance criteria (finding 1). |
| The reporting project was deleted. | C11: the failure classes are measured, the report can't be reproduced. |
| Order: baseline, A, C, B. | §10. |

---

## 2. Sources and policies applied

| Asked for | What exists | Applied as |
|---|---|---|
| Security policies | **No written security policy** in the repo or in any available skill. Controls exist in code: `X-Internal-Secret` proxy auth, Mithril session cookie, Firestore access from the client SDK. `security-review` reviews a branch's pending changes; it can't review a spec. | §8 applies the controls this change touches. `/security-review` is scheduled on the §5.3 PR (new client Firestore writes). See C1, C12. |
| UX standards | **No written UX standard.** Enforced: `guides/i18n.md` (typed `t()`, `ko` + `en`, `mithril/no-raw-hangul`). Skill: `frontend-design`. | i18n rules are mandatory. From `frontend-design`: name things the way users do ("Final shot", not `resolvedShot`), sentence case, an empty state that says what to do next, meaning never carried by color alone. Its "distinctive visual identity" direction is set aside for two lines of text in existing panels (C3). |
| Engineering policy | `CLAUDE.md`, `guides/prompt-management.md`, `guides/ci-policy.md`, `.claude/skills/plan`. Team practice: measure first, new gates default OFF, deterministic gates, judges and QA warn-only, one child issue at a time. | Followed throughout. Conflicts in C4-C6. |
| Domain rules | `direction_type_rules_v1.1.json` (File B), `scene_tags_v1.0.json` (File A). | Acceptance criteria (§3, §5.7). One conflict with the intent's outcome, C5. |

---

## 3. Requirements

### Functional

| ID | Requirement | Cause | Check |
|---|---|---|---|
| FR1 | After Direction Analysis writes a clip, the clip's DA result carries a **final shot**: `openingShot`, `closingShot` (null if the clip holds one framing), `primaryMove`, and where each came from. All three are derived from the text that reaches the models (§5.2), with no LLM call. | A | Unit tests on the resolver; audit coverage M2 |
| FR2 | A final shot is cleared whenever the text it was derived from changes (`imagePrompt*`, `videoPrompt*`, beats, camera move) through any app write path. A cleared shot shows as not decided, never as a stale value. | A | Contract test on every clip write helper |
| FR3 | No screen and no export shows the Pass A placeholder (`medium` / `static`) as a clip's shot. Before Direction Analysis has run, the shot reads "Not decided yet", with where it will be set. | A | Component tests (popup, DA panel); export unit test |
| FR4 | Where a final shot exists it is what is shown: Direction Analysis panel, Story Adaptation popup details, full-storyboard export. | A | Component and export tests |
| FR5 | *(Gated, §5.4, pending C2.)* Pass B returns a per-clip planned `shot_size` and `camera_movement` (enums) consistent with its own `cinematic_approach`. They vary within a multi-clip scene and follow the scene's v1.1 type `shot_preference` and camera row. | A | Schema unit test; audit M5 and M3 |
| FR6 | *(Gated with FR5.)* The storyboard `Shot:` hint uses the planned values when present. The Pass A placeholder no longer counts as a declared camera move, so `scene.movement` and the archetype camera apply again. | A | `shot_camera` unit tests |
| FR7 | No prompt, prompt example, rule table, archetype default or output enum in the text-to-video pipeline offers or asks for handheld, shake or "violent handheld" camera. | C | Prompt text tests (grep), enum tests |
| FR8 | No prompt asks for a fast camera move (whip pan, snap/crash/fast zoom) on a clip of an emotional-type `core`-tier scene. | C | Prompt text tests; audit M7 |
| FR9 | The warn-only type-avoid QA also scans the `Style:` text (`styleMood`). It still never scans the `Avoid:` list, and stays warn-only. | C | `direction_analysis_qa` unit test |
| FR10 | *(Gated, §5.6.)* A new scene with no `scenePurpose` still gets a `directionGoal` and `directionPatternId`, from `hookType`, recorded in `directionSelectionTrace`. `scenePurpose` is never invented (C5). | B | `select_direction_pattern` unit test; audit M8 |

### Non-functional

| ID | Requirement |
|---|---|
| NFR1 | New behavior is behind gates, default OFF: `DIRECTION_FINAL_SHOT_ENABLED` (FR1-FR4), `STORY_ADAPTATION_SHOT_PLAN_ENABLED` (FR5-FR6), `DIRECTION_GOAL_HOOK_FALLBACK_ENABLED` (FR10). With them OFF, requests and saved docs are byte-identical to today, except for the in-place prompt bumps of §5.5 (C4). |
| NFR2 | No new LLM call. FR5 adds two short enum fields per clip to the existing Pass B output. Story Adaptation latency must not regress beyond noise against the 110s mean baseline. |
| NFR3 | Old docs load and render: a missing final shot reads as not decided, and a missing plan means today's behavior. No migration, no backfill. |
| NFR4 | All new UI copy goes through `t()`, with `ko` and `en` in `public/translations.csv`. |
| NFR5 | Every changed prompt has a bumped version and a lockfile entry; every new prompt has a registered template (§5.4, §5.5). |
| NFR6 | QA stays warn-only (decision). No job fails or regenerates because of a shot or camera rule. |
| NFR7 | Text-to-video types only: `text-to-video`, `text-to-video-nsfw`, `webnovel-trailer`, `webnovel-trailer-nsfw`. Anime-bg (deprecated) and image-to-video are not touched (C10, C13). |

---

## 4. Current state (verified in code)

| Area | Fact | Where |
|---|---|---|
| Placeholder | Pass A writes `shotType: "medium"`, `cameraMovement: "static"`, `transitionOut: "cut"` on every clip; the comment says Pass B fills them, and Pass B never writes the first two. Only clip splitting sets `shotType`. | `story_adaptation_generation.py:699-703`; `story_reasoning.py:362-440`; `clip_splitting.py:84` |
| Shot hint | `select_shot_and_camera` = archetype baseline + Visual Hook (first clip) + Double Contrast (last clip). It honors a declared `shotType` only on split clips; `clip.cameraMovement or scene.movement` always picks the placeholder. Not persisted. | `shot_camera.py:87-131`; `storyboard_clip_spec.py:146` |
| Start frame | Translation mode: `imagePrompt` uses `shotType` (the hint) as its framing prefix; `videoPrompt` uses `cameraMovement`; `climax_explosive` asks for "violent handheld". | `storyboard_clip_spec.py:218-237`; storyboard template `storyboard_free_form` **v6** hashes this text |
| Video prompt | DA writes `videoPromptA-D`. Beat clips share one prompt of beats + `Camera:` + `Style:` (= `style_mood`) + `Avoid:` (always `cuts, camera shake, flickering light`); legacy and multi-shot clips use `dynamicDescriptionX`/`shots_X`. | `core/direction_analysis.py:118-156`; `direction_beats.py:28,153-177` |
| DA prompt | `direction_analysis_video` **v4**, `direction_analysis_story` **v2**. Handheld offered: `:312`, `:330` ("공격적 핸드헬드"), `:357`, `:365`, `:384` (example), `:414`; mood inheritance example "handheld urgency" `:178`. Output enum `camera_technique` includes `handheld`. | `prompts/direction_analysis.py`; `camera_choreography.py:18-28` |
| Pass B prompt | `story_adaptation_direction` **v1**. Mood examples "Handheld urgency" ×2, approach example "wide handheld shot", `movement` allows `handheld`. No direction type is passed. | `prompts/story_adaptation.py:1122-1186`; validator `story_reasoning.py:320-322` |
| Archetype table | `duel` → (`medium_close_up`, `handheld`); `romance_tension` purpose maps to `duel`. | `shot_camera.py:34,56` |
| Type rules in DA | Beat clips get per-type pacing, `shot_preference` and camera rows (`build_direction_type_section`) and their own `avoid_rules`. | `prompts/direction_analysis.py:677-708`; `direction_beats.py` |
| Shake QA | Warn-only; scans camera move, lighting, beats (or legacy descriptions) and `cameraTechnique`; fast-move rule only on `core`-tier emotional clips. Not `styleMood`. | `direction_analysis_qa.py:415-480` |
| Direction fields | `scene_purpose`, `direction_goal`, `direction_pattern_id` optional in schema (`story_adaptation.py:185`); fallback goal ← purpose ← nothing (`story_reasoning.py:171-230`). `scenePurpose` has 12 values and **no neutral one** (`scene_tags_v1.0.json`). | |
| Shot parser | `shot_prose.parse_shot_prose`: opening/closing framing (angle of view first, token second), ordered moves, pure. Built for #875. | `core/shot_prose.py` |
| UI | Popup hides the chips when all three placeholders are present (`StoryboardPopup.tsx:562-571`). The full-storyboard export prints `shotType` and `cameraMovement` unconditionally, so the placeholder appears next to `cinematicApproach` (`fullStoryboardText.ts:87-88,119`). The DA panel shows the archive `dynamicDescriptionA-D` (`DirectionAnalysisPanel.tsx:103-117`). | |
| Clip writes | DA writes `directionAnalysis` + prompts with `set(merge=True)` on the per-part clip, `update` on the flat path (`firestore.py:4196-4224`). Frontend edits go through `updateClipField(s)` / `updatePartClipField(s)` (`services/firestore/storyboard.ts:265-323,613-660`). | |

### Measured (2026-10-21, before this spec)

| | Sandbox | Prod |
|---|---|---|
| Recent clips stored as `medium` | 77% | 87% |
| Pass B outright failure | 0 | 0 |
| Scenes with all three direction fields null (saved docs) | 6 / 962 (0.6%), all null in the job too | 227 / 623, all legacy-shape docs |
| A save path that loses the fields | none | none |

---

## 5. Design

### 5.1 Phase 0: Baseline (read-only, free)

`mithril-backend/scripts/audit_direction_shots.py`, in the style of `audit_adaptation_order.py`
(`--env-file`, `--days`, `--project-id`, `--csv`, UTF-8 console guard). Reads completed
`story_adaptation` jobs, the saved part docs and the per-part storyboard clips. Joins clips by `clipUid`,
falling back to position. Writes nothing.

| # | Measure | How |
|---|---|---|
| M1 | Placeholder share | Adapted clips with `shotType == "medium"` and `cameraMovement == "static"`, by job prompt version |
| M2 | Final-shot coverage | Run the §5.2 resolver over each DA-completed clip; share with an `openingShot`, by `framingSource` |
| M3 | Uniform scenes | Multi-clip scenes whose clips all share one `openingShot` (v1.1 `:257`) |
| M4 | Hint followed | `imagePrompt` framing vs the hint re-derived with `select_shot_and_camera` (as `shot_spec.py` does). Tests finding 3. |
| M5 | Approach agreement | Shot tokens parsed from the scene's `cinematicApproach` (same parser) vs each clip's `openingShot`: share of clips whose opening shot appears in the approach |
| M6 | Shake by source | `handheld`/`shaky`/`camera shake`/`jitter` in `directionStyleMood`, `cinematicApproach`, `scene.movement`, DA `styleMood`, `cameraMove`, `cameraTechnique`, the video prompt minus its `Avoid:` line |
| M7 | Fast moves on emotional peaks | `evaluate_type_avoid_rules_qa` over the built docs, `fast_camera_move` count |
| M8 | Direction fields | All-three-null scenes, job vs saved doc (logic from the 2026-10-21 scratch script) |
| M9 | Pass B failure | Scenes with null `cinematicApproach` |

Run on sandbox (`--env-file` pointing at the sandbox credentials), then prod with read-only
credentials. Post the counts on #969. **Exit criterion:** counts posted. They set the §5.7 thresholds
where this spec leaves them relative. Output is counts and project IDs only (§8).

### 5.2 Phase A1: Final shot record (backend, gated)

**Pure resolver**, `app/core/final_shot.py` (new), reusing `shot_prose`:

```python
def resolve_final_shot(
    doc: dict,                 # built DA doc (beats, cameraMove, cameraTechnique, dynamicDescriptionA, ...)
    video_prompt: str,         # videoPromptA, i.e. clip.videoPrompt (the default variant)
    image_prompt: str | None,
    image_prompt_end: str | None,
) -> dict:
    """{"openingShot", "closingShot", "primaryMove", "framingSource", "moveSource"}; None when silent."""
```

Precedence. Framing goes first to the text that decides what the model frames:

| Clip format | Framing (opening, closing) | Move |
|---|---|---|
| Beat (`beats` non-empty) | `imagePrompt`, then `imagePromptEnd` for the closing shot; `framingSource = "start_frame"` | `cameraTechnique` if valid, else parse `cameraMove`; `moveSource = "camera_line"` |
| Multi-shot (`shots_a`) | parse the `camera` field of shot 1 and shot 2; `"video_prompt"` | same fields |
| Legacy | parse `video_prompt` (built from `dynamicDescriptionA`); `"video_prompt"` | same text |

The archive `dynamicDescriptionA` of a beat clip is **never** a framing source: it doesn't reach the
video model, which is how symptom 1 arises. When nothing parses, the field is `None` and the UI shows
"Not decided yet" (§5.3).

**Wiring.** `direction_analysis_generation.py`, after `build_direction_analysis_result` (`:422`). The handler
already holds the storyboard clip (`clip_by_key`). With `settings.direction_final_shot_enabled`, set
`built["doc"]["finalShot"] = resolve_final_shot(...)`. Because the per-part write is a deep
`set(merge=True)`, always write the full object with explicit `None`s, as `beats` already does (`:147-149`).
With the gate OFF nothing is written.

**Invalidation (FR2).** A pure helper, `withFinalShotInvalidation(fields)` in `services/firestore/storyboard.ts`,
adds `'directionAnalysis.finalShot': null` to any update whose keys include `imagePrompt`,
`imagePromptEnd`, `videoPrompt*`, `directionAnalysis.beats` or `directionAnalysis.cameraMove`. Every one of
`updateClipField(s)`, `updatePartClipField(s)` and `updateClip` routes through it. The #931/#933 Storyboard-tab
edits use these helpers. The plan must list any write path that bypasses them (C9).

**QA, warn-only.** Two new rubric items in `build_direction_analysis_qa_report`:
- `scene_shot_variety`: multi-clip scenes with one `openingShot` (v1.1 `:257`)
- `approach_shot_agreement`: clips whose `openingShot` is absent from their scene's `cinematicApproach` (v1.1 `:282`)

Both log only, like the rest of the #924 report.

### 5.3 Phase A2: Show the final shot, never the placeholder (frontend)

Read from `ClipDocument.directionAnalysis.finalShot` (type added, optional). Labels go through the existing
`shotTypeLabel` / `cameraMovementLabel` maps (`StoryAdaptation/utils/cinematicLabels.ts`), so values render
as words, never as enum strings.

**Direction Analysis panel** (`DirectionAnalysisPanel.tsx`), a new row in the existing two-column grid, same
idiom as category and archetype:

```
Category: action          Archetype: duel
Final shot: Close-up, then wide     Camera: Push-in
(from the start frame)
```

- The source note is small `text-gray-500` text, so the framing source is readable without color and without hover.
- The `dynamicDescriptionA-D` block keeps its content and gains one heading note: "Earlier draft, not sent
  to the video model", only on beat clips. This is the screen the user read, and the note is what stops
  "extreme close-up" in the archive being read as the clip's shot.

**Story Adaptation popup** (`StoryboardPopup.tsx:562-571`). The placeholder chips stay hidden, as today. When the
clip's storyboard counterpart (joined by `clipUid`) has a final shot, show "Final shot" and "Camera" chips. Otherwise
show one line: "Shot sizes are set after Direction Analysis." The transition chip keeps its current rule.

**Full-storyboard export** (`fullStoryboardText.ts:87-88`). `clipSection` takes an optional
`finalShot`. It prints `Final shot` / `Camera` from it when present, prints the placeholder pair never,
and prints a real `shotType` only on split clips (`clipSplit`), whose value is a declared decision.
`cinematicApproach` stays on the scene, labelled as today.

**Copy** (new keys, Korean first, then `npm run i18n:generate`):

| key | ko | en |
|---|---|---|
| `direction_final_shot` | 최종 샷 | Final shot |
| `direction_final_shot_then` | {a} → {b} | {a}, then {b} |
| `direction_final_camera` | 카메라 | Camera |
| `direction_final_shot_from_start_frame` | 시작 프레임 기준 | from the start frame |
| `direction_final_shot_from_video_prompt` | 영상 프롬프트 기준 | from the video prompt |
| `direction_final_shot_not_decided` | 아직 정해지지 않음. 연출 분석 후 결정됩니다. | Not decided yet. Direction Analysis sets it. |
| `direction_final_shot_after_da` | 샷 크기는 연출 분석 후 정해집니다. | Shot sizes are set after Direction Analysis. |
| `direction_archive_description_note` | 이전 초안이며 영상 모델에는 전달되지 않습니다. | Earlier draft, not sent to the video model. |
| `story_adaptation_export_final_shot` | 최종 샷 | Final shot |

**Look:** existing tokens, sentence case, no new fonts, colors or motion. The DA table's existing uppercase
headers stay as they are (C3).

### 5.4 Phase A3: Pass B shot plan (gated; needs confirmation, C2)

Why it is needed: without a planner before the storyboard, the start frame's framing comes from the rule
table (finding 3). The table can't vary middle clips and never reads `cinematicApproach`, so v1.1 `:257` and
`:282` can't hold by construction. FR1-FR4 make the result honest; this phase makes it right.

**Template.** A new sibling of `story_adaptation_direction`, following the #884 and #968 precedent for
gated prompt changes:

```python
ACTIVE_STORY_ADAPTATION_DIRECTION_SHOT_PLAN_PROMPT = PromptTemplate(
    id="story_adaptation_direction_shot_plan", version="v1", model=REASONING_MODEL_NAME,
    _render=_build_direction_shot_plan_prompt,
    _hash_extra=(inspect.getsource(build_direction_type_section), <v1.1 shot_preference JSON>),
)
```

It is selected in `_generate_direction` by `settings.story_adaptation_shot_plan_enabled`. It is the §5.5
version of the Pass B text, plus:

1. Per scene, the stamped `directionType` and that type's `shot_preference` rows (the same section builder DA
   uses). `_stamp_direction_types` already runs on Pass A's `scenePurpose`/`hookType`, so it can run before
   the prompt is built.
2. Per clip, `shot_size` (enum `VALID_SHOT_TYPES`) and `camera_movement` (enum `VALID_CAMERA_MOVEMENTS`
   minus `handheld`).
3. Three rules: `cinematic_approach` must describe the same shot sizes and moves, in clip order; consecutive
   clips in a scene differ in shot size unless the scene has one clip; on an emotional peak use the type's
   peak framing and only `static` or `dolly`.

**Merge.** `_apply_direction` writes `clip.shotType`, `clip.cameraMovement` and
`clip.shotPlanSource = "pass_b"` from valid enum values only. Invalid values are dropped, leaving the clip on
today's path.

**Hint (FR6).** `select_shot_and_camera`:
- treats `shotType` as declared when `clipSplit` **or** `shotPlanSource == "pass_b"`
- treats `cameraMovement` as declared only when `shotPlanSource` is set or it differs from the placeholder
  `"static"`; otherwise `scene.movement`, then the archetype
- skips the Visual Hook and Double Contrast overrides for a planned clip, since the plan already accounts
  for position

`production_context.effective_camera_movement` gets the same placeholder rule. Both changes are behind the
same gate, read in the storyboard handler.

**Display.** At stage 35 a planned value may be shown as "Planned shot", in a separate label from
"Final shot". The final shot always wins once it exists. If C2 is not confirmed, this phase is dropped and
FR5-FR6 leave the delivery.

### 5.5 Phase C: No shake anywhere in the text-to-video pipeline

Instruction sources, all changed to v1.1's camera vocabulary (fixed/locked-off, slow push-in, slow pull-out,
tracking, slow pan, slow orbit, crane up):

| Source | Change | Version |
|---|---|---|
| `prompts/direction_analysis.py` video master | Drop `handheld` from the mode lists (`:312`, `:365`, `:414`); rewrite `:330` to "충격 직후 빠른 푸시인·스로우모션 전환, 흔들림 없이"; replace the example's `MS handheld` (`:384`) with `MS tracking`; in the fast-constraint clause (`:356-357`) keep amplitude, drop handheld. Add one line: "흔들리는 카메라·핸드헬드는 모든 타입에서 금지 (v1.1)". Fast moves on emotional `core` clips are already covered by `avoid_rules`; add the same sentence to the legacy `dynamic_description` rules, which get no `avoid` list. | `direction_analysis_video` v4 → **v5** |
| same, story master | `:178` example "handheld urgency" → "locked-off stillness" | `direction_analysis_story` v2 → **v3** |
| DA output schema | `camera_technique` enum without `handheld` (new `OUTPUT_CAMERA_TECHNIQUES`); `CAMERA_TECHNIQUES` keeps it so old docs still validate on read | covered by v5 hash (add the enum to `_hash_extra`) |
| `prompts/story_adaptation.py` Pass B | Mood examples without "Handheld urgency"; approach example "cut to a wide tracking shot"; `movement` list without `handheld`; one line on the v1.1 ban | `story_adaptation_direction` v1 → **v2** |
| Pass B validator | `_CAMERA_MOVEMENTS` used for **writing** `scene.movement` excludes `handheld` (dropped, so the fallback applies) | code |
| Storyboard translation mode | `climax_explosive`: "snap zooms, violent handheld" → "hard push-ins and fast tracking, no camera shake" | `storyboard_free_form` v6 → **v7** |
| `shot_camera._ARCHETYPE_BASE` | `duel` → (`medium_close_up`, `static`). Emotional, psychological and default types all default to fixed, and `romance_tension` maps here. | code |
| QA (FR9) | `_beat_prompt_text` also includes `styleMood`; still never the `Avoid:` list | code |

The §5.4 sibling template is built on the v2 Pass B text, so it inherits these edits.

**Optional, default OFF:** `DIRECTION_SHAKE_SCRUB_ENABLED`. A deterministic pass in `build_beat_prompt`
removes shake terms from the `Camera:` and `Style:` lines before the prompt is saved. It is not built in this
epic unless §5.7 shows residual shake after the prompt changes and the PD agrees (C4).

### 5.6 Phase B: Goal and pattern without a purpose (gated)

`select_direction_pattern` gains an optional `hook_type`. When the goal is still `None` after the
`scenePurpose` step and `settings.direction_goal_hook_fallback_enabled` is on, it maps `hookType` to a goal
(proposal for PD review, Q2):

| hookType | goal |
|---|---|
| `opening_hook`, `reveal` | shock |
| `escalation`, `cliffhanger`, `climax` | tension |
| `resolution` | emotion |

Then the existing family default fills the pattern. The trace step is
`{"stage": "parse", "action": "goal_from_hook", "hookType": ..., "to": goal}`. `scenePurpose` stays null:
inventing a tag would break v1.1 `:283` (C5). No prompt changes. At 0.6% of scenes, the schema stays
optional.

### 5.7 Phase 5: Sandbox ON, measure, then prod

1. Turn on in sandbox, in order: `DIRECTION_FINAL_SHOT_ENABLED`, then (if C2 confirmed)
   `STORY_ADAPTATION_SHOT_PLAN_ENABLED`, then `DIRECTION_GOAL_HOOK_FALLBACK_ENABLED`. The §5.5 prompt versions
   ship ungated (C4) and are live from deploy.
2. Wait for **5 new sandbox projects** through Direction Analysis, at least one emotional-type work and one
   NSFW type. Run the §5.1 audit. Pre-registered thresholds:
   - M1 as displayed: 0 placeholders shown (component tests, plus a manual read of 2 projects)
   - M2: final shot on ≥ 95% of DA-completed clips. If the start-frame parse is the gap, report by source.
   - M3 uniform multi-clip scenes: ≤ 20% with the shot plan on; reported, no threshold, with it off
   - M5 approach agreement: ≥ 80% of clips with the shot plan on; reported with it off
   - M6 shake in any prompt-reaching text: 0 from instructions; QA warns down ≥ 50% against baseline
   - M7 fast moves on emotional `core` clips: ≤ half the baseline rate
   - M8: 0 new scenes with null `directionGoal`/`directionPatternId`
   - Story Adaptation latency: mean within the noise of the 110s baseline
3. If the thresholds hold, flip prod in the same order, and re-run the audit two weeks later. If they don't,
   change the prompt (bump the version) and repeat from step 2.
4. In a later release, delete `story_adaptation_direction` v2 once the shot-plan gate has been ON in prod
   for a release.

---

## 6. Data changes

| Where | Change | Old data |
|---|---|---|
| Storyboard clip doc, `directionAnalysis.finalShot` (flat and per-part path) | `{openingShot, closingShot, primaryMove, framingSource, moveSource}` | Missing = not decided |
| Adapted clip (stage 35 part doc, job result) | `shotPlanSource?: "pass_b"`; `shotType`/`cameraMovement` hold planned values when set | Missing = placeholder = today |
| `directionSelectionTrace.steps` | New action `goal_from_hook` | — |
| `job.py` `AdaptedClip` model / TS `AdaptedClip`, `DirectionAnalysis` | Optional fields above | — |
| `mithril-backend/prompts.lock.json` | `direction_analysis_video` v5, `direction_analysis_story` v3, `story_adaptation_direction` v2, `story_adaptation_direction_shot_plan` v1 (new), `storyboard_free_form` v7 | — |
| `public/translations.csv` | 9 keys (§5.3) | — |

Size: about 120 bytes per clip, far under the 1 MiB doc limit. No migration, no backfill.

## 7. Deploy order

1. Backend A1 (resolver, gate OFF, QA items). Safe alone: nothing reads `finalShot` yet.
2. Frontend A2 (types, display, invalidation, copy). Old clips show "Not decided yet", and the export stops
   printing the placeholder. This display fix is not gated: it only stops showing a value nobody chose.
3. Backend A3 (template, merge, hint, gate OFF).
4. Backend C (prompt bumps, enum, archetype, QA). Live on deploy (C4).
5. Backend B (fallback, gate OFF).
6. §5.7 gates in sandbox, then prod. Backend only; the frontend reads whatever exists.

## 8. Security

- **No new route, endpoint, job type, provider or secret.** All backend work runs inside existing Taskiq
  handlers.
- **Model output parsed by regex.** `shot_prose` patterns are anchored alternations with no nested
  quantifiers, run over one clip's prompt (a few KB). No ReDoS exposure. Parsed values are enums;
  anything else becomes `None`.
- **Rendering.** Final-shot values render through label maps as React text nodes. No
  `dangerouslySetInnerHTML`. The export is plain text and Markdown, built from enums and existing fields.
- **New client writes (FR2).** The invalidation adds a nested-field `null` to updates the client already makes
  to its own clip docs. It widens nothing. Firestore security rules aren't in this repo, so I can't verify
  that clip docs are writable only by project members (same gap as #967 C5 and #968). Run
  `/security-review` on the §5.3 PR.
- **Prompt injection.** Source text can steer Pass B and DA. The new fields are enums validated on merge, and
  the hint ignores invalid values. The impact stays inside the user's own project, as today.
- **Client data in the audit.** Sandbox holds client novels. The audit prints counts, project IDs and enum
  values, writes nothing, and its output stays out of the repo. Prod reads use read-only credentials.
- **Credential handling (C12).** The sandbox service-account file used for the 2026-10-21 counts sits in the
  user's Downloads folder. It was read in place and never copied into the repo or scratch output.

## 9. Testing

| Layer | Tests |
|---|---|
| Backend unit | `test_final_shot.py`: beat clip framing from `imagePrompt`/`imagePromptEnd`, move from `cameraTechnique`; archive `dynamicDescriptionA` ignored on beat clips; legacy and multi-shot from the prompt; silent text gives `None`; angle beats token |
| Backend unit | `test_direction_analysis_generation`: gate OFF writes no `finalShot`; gate ON writes the full object with explicit `None`s |
| Backend unit | `test_shot_camera.py`: planned `shotType` honored; placeholder `static` no longer masks `scene.movement` (gate ON) and still does (gate OFF); `duel` default is `static` |
| Backend unit | `test_story_reasoning.py`: plan merge accepts enums, drops `handheld` and junk; `goal_from_hook` fallback on and off |
| Backend unit | `test_direction_analysis_qa.py`: `styleMood` "handheld urgency" warns; the `Avoid:` list never does; new variety and agreement items |
| Prompt text | Rendered DA video v5, story v3, Pass B v2, shot plan v1 and storyboard v7 contain no `handheld`/`shaky`/`violent handheld` outside an explicit ban sentence; DA output enum has no `handheld` |
| Prompt guards | Backend lockfile and version guard (CI-blocking) |
| Frontend unit | `fullStoryboardText.test.ts`: no placeholder printed; final shot printed; split-clip `shotType` kept. `withFinalShotInvalidation` covers every listed key |
| Component | `DirectionAnalysisPanel`: final shot, source note, archive note on beat clips only, not-decided state. `StoryboardPopup`: final-shot chips vs the after-DA line |
| Contract | Each clip write helper clears `finalShot` when a source field changes, and leaves it alone otherwise |
| i18n | `npm run i18n:check`, `npm run i18n:generate -- --check`, `mithril/no-raw-hangul`; `npm run lint` reported by exit code |
| Measurement | §5.1 baseline; §5.7 after 5 sandbox projects; prod two weeks after the flip |
| Manual | Read 2 sandbox projects (one emotional, one NSFW) in the DA panel and the export |

## 10. Delivery plan (child issues, one at a time)

1. **Baseline** (§5.1). Free; gates the rest.
2. **A1: final shot record + QA items** (§5.2), gate OFF.
3. **A2: display + invalidation + copy** (§5.3).
4. **A3: Pass B shot plan + hint/placeholder fix** (§5.4), gate OFF. **Only if C2 is confirmed.**
5. **C: shake removal** (§5.5).
6. **B: goal from hookType** (§5.6), gate OFF.
7. **Sandbox ON, measure, prod** (§5.7).

---

## 11. Concerns and policy conflicts

**C1. There are no written security policies or UX standards to conform to.** None is in the repo
(`guides/` covers i18n, CI, prompts, character consistency and seeding, the GPU eval gate, competitor notes), and no
available skill holds one. `security-review` reviews diffs, not specs. The spec follows what is enforced: CLAUDE.md,
the guides, existing component styling and the controls in code. If written policies exist elsewhere, review this spec
against them before §5.3 ships (new client writes and UI).

**C2. "The prose is the source of truth" against v1.1 `:281-282` at stage 35.** Stage 35 runs before any
prose exists. v1.1 says the shot fields must not be empty and must agree with `cinematicApproach`. Only a planner
that runs before the storyboard can satisfy that at stage 35, and the only candidate is Pass B, which the decision
ruled out as the truth. The spec's reading: the truth is still the prose (§5.2, shown as "Final shot"), and Pass B
only *plans* (§5.4, shown as "Planned shot", feeding the hint). Without A3:
- v1.1 `:281-282` hold only after Direction Analysis
- shot variety depends on the rule table, which finding 3 says can't vary middle clips

This needs explicit confirmation (Q1). If rejected, drop §5.4. Shot variety can then be improved only in the rule
table, by rotating sizes by type `shot_preference`, which still leaves `cinematicApproach` agreement unmanaged.

**C3. `frontend-design` against the codebase convention.** The skill asks for a distinctive identity and warns against
all-caps labels. The repo rule is that new code reads like the code around it, and the DA table uses
`uppercase tracking-wide` headers. **Resolution:** the existing idiom wins for the few lines this adds. From the skill
I kept the copy rules ("Final shot", an empty state that says who sets it, the archive note that explains what the
user is looking at), sentence case for new text and the accessibility floor. Existing all-caps headers are left alone.

**C4. Prompt policy against the default-OFF gate norm and the warn-only decision.**
- *§5.5 bumps four live prompts in place, ungated.* The team norm is that new behavior defaults OFF. The prompt guide
  says there is "no runtime prompt selection", and #884/#968 resolved the tension with sibling templates. A sibling for
  each of four large templates (the DA video prompt hashes the whole rules JSON) would double the prompt surface. The
  spec treats §5.5 as a **bug fix**: it removes instructions that contradict a rule already shipped and confirmed
  ("follow v1.1 as written"). It ships with a version bump, a before/after audit and a revert path. If the team
  disagrees, gate it as siblings (Q4).
- *Enum narrowing (`camera_technique`, Pass B `movement`) drops `handheld` deterministically.* That is input validation
  of a narrowed vocabulary, not a QA verdict, and nothing fails or regenerates. It still changes output silently, so it
  is listed here.
- *The scrub* (§5.5, optional) rewrites prompt text and would sit closer to enforcement than the warn-only decision
  intends. Default OFF, not built without the PD's agreement (Q5).

**C5. The intent's outcome "every new scene has a non-null `scenePurpose`" against v1.1 `:283`.** File A has no
neutral purpose. Making the field required would force a tag onto scenes nothing fits: the "doorbell scene tagged
`danger`" error v1.1 names. The spec fills `directionGoal`/`directionPatternId` (§5.6) and leaves `scenePurpose`
null when nothing fits. **This amends the intent's outcome** and needs PD agreement (Q3). The alternative is a neutral
tag added to File A by the PD.

**C6. The eval rule.** `guides/prompt-management.md` and `ci-policy.md` want an eval for wording changes. No eval exists
for Pass B, Direction Analysis shot grammar or storyboard framing. The §5.1 audit run before and after on sandbox is the
stand-in. This would be the **third knowing waiver** (after `id_converter_chunk` v2 and #968). Record it on #969 so it
isn't read as precedent (Q6).

**C7. For beat clips, the "prose" is the start-frame prompt, which the rule table writes.** Beat prompts carry no shot
size (finding 2), so a beat clip's final shot is `imagePrompt`'s framing. Translation mode writes that framing from the
`select_shot_and_camera` hint (finding 3). Without A3, the decision's distinction between the prose and the rule table
mostly collapses for the default clip format. M4 measures how far.

**C8. Four variants, one record.** Legacy clips have four different prompts. `finalShot` follows variant A, which is what
`videoPrompt` holds by default (`firestore.py:4216`). A user who renders another variant sees A's shot. Beat clips share
one prompt, so they are unaffected.

**C9. Staleness.** `finalShot` is saved, so a write path that edits a prompt without going through the §5.2 helpers
leaves a stale value. The contract test covers the known helpers. The plan must grep for direct `updateDoc` writes to
clip docs, such as Storyboard-tab edits (#931-#934) and the #956 regenerate path. The alternative, parsing on read in
the browser, needs a TypeScript port of `shot_prose` and a parity test (like `storyboardEditorParity`). It was rejected
to keep one parser.

**C10. v1.1's no-shake rule is global; this epic is text-to-video.** Image-to-video still offers handheld
(`i2v_storyboard_generation.py:852`), and the trailer judge has a handheld rubric (`webnovel_trailer_judge.py:81`,
which detects rather than asks). Out of scope; file a follow-up.

**C11. The reporter's case can't be reproduced.** The project is deleted. The audit measures the failure classes. That
the four complaints appear verbatim in v1.1's "failed review" list (finding 1) suggests they recur, but it doesn't
prove which screen the user read.

**C12. A credential outside a secret store.** The sandbox service-account file used for this spec's measurements is
in a Downloads folder. That is a key with Firestore access on client data. Move it to the team's secret storage and
consider rotation. This spec doesn't depend on where it lives.

**C13. Anime-bg still shows the placeholder** (`StoryboardGenerator.tsx:1786`). Those variants are being deprecated;
left alone.

---

## 12. Open questions

Answered 2026-10-21: **Q1 yes** (§5.4 included, gated); **Q4 in-place bumps**. See `plan.md`.

| # | Question | Who |
|---|---|---|
| Q1 | ~~Confirm §5.4: Pass B *plans* shots (shown as "Planned shot"), the prose stays the truth ("Final shot")?~~ Yes, gated. | Rafi |
| Q2 | Is the `hookType` → goal table in §5.6 right? | PD |
| Q3 | Accept a null `scenePurpose` when no tag fits, or add a neutral tag to File A (C5)? | PD |
| Q4 | ~~Accept §5.5's in-place prompt bumps as a bug fix, or gate them as sibling templates (C4)?~~ In-place bumps. | Rafi |
| Q5 | Should the deterministic shake scrub ever be built if residual shake remains after §5.5 (C4)? | PD |
| Q6 | Record the eval waiver on #969 (C6)? | Rafi |
| Q7 | Is 5 new sandbox projects realistic for §5.7, with one emotional-type work and one NSFW type among them? | Rafi |

Next step: child 1 (baseline) from `plan.md`.
