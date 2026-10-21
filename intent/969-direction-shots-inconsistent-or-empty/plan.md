# Plan: One honest shot per clip, no shake, direction fields filled

Source: intent/969-direction-shots-inconsistent-or-empty/intent.md, spec.md
Issue: #969
Status: accepted (2026-10-21)
Date: 2026-10-21

## Context

A user reported four Direction Analysis defects:
- `cinematicApproach` and `shotType` disagree
- the direction fields are null
- the camera shakes on the emotional peak
- every clip has the same shot

They match the PD's v1.1 "failed review" rules (`direction_type_rules_v1.1.json:257,281-283`) almost word for word.

The spec traced four causes:
- **Placeholder shot.** Pass A writes `medium`/`static` on every clip, and nothing replaces it.
- **Start frame follows the rule table.** The start-frame framing is written from the `select_shot_and_camera` hint, which gives middle clips one baseline shot.
- **Handheld everywhere.** Handheld is offered in four prompts and the archetype table, and the warn-only check skips the `Style:` line.
- **Optional fields.** The direction fields are optional in the schema.

The fix:
1. Derive one honest "final shot" per clip from the text that reaches the models, and show it instead of the placeholder.
2. Let Pass B plan shots behind a gate, so frames vary and agree with `cinematicApproach`.
3. Remove handheld from every text-to-video instruction source.
4. Fill goal and pattern from `hookType` when `scenePurpose` is missing.

Measure first, warn-only QA, sandbox before prod.

Decisions (2026-10-21):
- Pass B shot plan included, gated (spec Q1).
- Phase C prompt bumps go in place, ungated, as a bug fix (Q4).
- This plan covers the whole epic; it is implemented one child at a time.
- Still open for the PD: Q2 (`hookType` → goal table), Q3 (null `scenePurpose` allowed; the spec's default).

Requirement IDs are the spec's: FR1-FR10, NFR1-NFR7.

## Files that change

**Backend**

| File | Change | Req |
|---|---|---|
| `mithril-backend/app/core/final_shot.py` (new) | Pure `resolve_final_shot(doc, video_prompt, image_prompt, image_prompt_end)`, reusing `shot_prose.parse_shot_prose`; beat clips take framing from `imagePrompt`/`imagePromptEnd`, never archive `dynamicDescriptionA` | FR1 |
| `mithril-backend/scripts/audit_direction_shots.py` (new) | Read-only M1-M9 audit; reuses `scripts/audit_adaptation_coverage._fetch`, `shot_camera.select_shot_and_camera`, `direction_analysis_qa.evaluate_type_avoid_rules_qa` | all (measure) |
| `mithril-backend/app/config.py` | `direction_final_shot_enabled`, `story_adaptation_shot_plan_enabled`, `direction_goal_hook_fallback_enabled`, all `False`, next to `direction_beat_timestamps_enabled` (`:231`) | NFR1 |
| `mithril-backend/app/workers/handlers/direction_analysis_generation.py` | After `build_direction_analysis_result` (`:422`), when gated, set `built["doc"]["finalShot"]` (full object, explicit `None`s); add `cinematicApproach` + `sceneIndex` to `qa_built_docs` (`:429`) | FR1 |
| `mithril-backend/app/core/direction_analysis_qa.py` | New warn-only items `scene_shot_variety`, `approach_shot_agreement`; `_beat_prompt_text` (`:435`) adds `styleMood`, still never the `Avoid:` list | FR1, FR9 |
| `mithril-backend/app/prompts/story_adaptation.py` | `DIRECTION_SHOT_PLAN_SCHEMA`, `_build_direction_shot_plan_prompt`, `ACTIVE_STORY_ADAPTATION_DIRECTION_SHOT_PLAN_PROMPT` (`story_adaptation_direction_shot_plan` v1, hashes the schema JSON, type section and v1.1 `shot_preference`); Pass B text without handheld; `story_adaptation_direction` v1 → v2 | FR5, FR7, NFR5 |
| `mithril-backend/app/prompts/registry.py` | Register the new template | NFR5 |
| `mithril-backend/app/workers/handlers/story_adaptation_generation.py` | `_generate_direction` (`:323`) picks template + schema by gate; `record_prompt_call` uses the template actually used. `_stamp_direction_types` already runs first (`:1528` before `:1752`) | FR5 |
| `mithril-backend/app/core/story_reasoning.py` | `_apply_direction` writes `shotType`, `cameraMovement`, `shotPlanSource="pass_b"` from valid enums only; scene `movement` write-set excludes `handheld`; `select_direction_pattern` gains `hook_type` + `goal_from_hook` step (gated) | FR5, FR7, FR10 |
| `mithril-backend/app/core/shot_camera.py` | `select_shot_and_camera(..., honor_plan=False)`: planned `shotType` declared, placeholder `static` not declared, no position overrides on planned clips; `duel` → (`medium_close_up`, `static`) | FR6, FR7 |
| `mithril-backend/app/core/production_context.py` | `effective_camera_movement(clip, scene, honor_plan=False)`: same placeholder rule (`:77`) | FR6 |
| `mithril-backend/app/prompts/storyboard_clip_spec.py` | Pass `settings.story_adaptation_shot_plan_enabled` into both calls (`:146`, context); `climax_explosive` without "violent handheld" (`:237`) | FR6, FR7 |
| `mithril-backend/app/core/shot_spec.py` | Pass the same `honor_plan` flag so the eval re-derivation matches what reached the model (`:144`) | FR6 |
| `mithril-backend/app/core/camera_choreography.py` | `OUTPUT_CAMERA_TECHNIQUES` (no `handheld`); `build_camera_rebalance_feedback` (`:274`) lists it. `CAMERA_TECHNIQUES` keeps `handheld` for reading old docs and for the trailer judge | FR7 |
| `mithril-backend/app/prompts/direction_analysis.py` | Video master without handheld (`:312,:330,:357,:365,:384,:414`), plus one v1.1 ban line and the fast-move sentence for legacy descriptions; `:178` example; schema enum and `BEATS_RULE_TEXT` use `OUTPUT_CAMERA_TECHNIQUES`; `direction_analysis_video` v4 → v5, `direction_analysis_story` v2 → v3 | FR7, FR8 |
| `mithril-backend/app/prompts/storyboard.py` | `storyboard_free_form` v7 → v8 (v6 → v7 happened in child 4); add `getsource(build_camera_rebalance_feedback)` to `_hash_extra` | FR7, NFR5 |
| `mithril-backend/app/models/job.py` | `AdaptedClip.shot_plan_source: str \| None = None` (`:1519`) | FR5, NFR3 |
| `mithril-backend/prompts.lock.json` | Relock after each bump or new template | NFR5 |
| Tests (new) | `test_final_shot.py`, `test_audit_direction_shots.py`, `test_story_adaptation_shot_plan.py`, `test_prompt_no_handheld.py` | see Proof |
| Tests (extend) | `test_shot_camera.py`, `test_production_context.py`, `test_direction_analysis_qa.py`, `test_story_reasoning_direction_evs.py`, `test_direction_selection_trace.py`, `test_direction_analysis_video_prompt.py` | see Proof |

**Frontend**

| File | Change | Req |
|---|---|---|
| `src/components/Mithril/services/firestore/types.ts` | `FinalShot` type; `DirectionAnalysis.finalShot?: FinalShot \| null` (`:1364`); `AdaptedClip.shotPlanSource?: 'pass_b'` (`:286`) | FR1, FR5, NFR3 |
| `src/components/Mithril/utils/clipPromptPatch.ts` | `applyClipFieldEdit` clears `directionAnalysis.finalShot` locally for `imagePrompt*`/`videoPrompt*`; `planClipWrites` adds `'directionAnalysis.finalShot': null` (widen to `Record<string, string \| null>`) | FR2 |
| `src/components/Mithril/MithrilContext.tsx` | `updatePartClipPrompt` (`:1973`): revert restores `directionAnalysis` too; type follows `planClipWrites` | FR2 |
| `src/components/Mithril/services/firestore/storyboard.ts` | `updateClipFields` / `updatePartClipFields` accept `null` values (nested-path delete-by-null) | FR2 |
| `src/components/Mithril/DirectionAnalysis/components/DirectionAnalysisPanel.tsx` | "Final shot" / "Camera" row in the grid (`:94`), source note, not-decided state; archive note over `dynamicDescriptionA-D` on beat clips (`:103`) | FR3, FR4 |
| `src/components/Mithril/StoryAdaptation/StoryboardPopup.tsx` | New prop `storyboardScenes` (joined by `clipUid`); final-shot chips or the after-DA line in details (`:562`); "Planned shot" chip when `shotPlanSource` is set and there's no final shot | FR3, FR4, FR5 |
| `src/components/Mithril/StoryAdaptation/index.tsx` | Pass `getScenesForPart(selectedPartIndex)` (`:1191`) to the popup (`:1758`) | FR4 |
| `src/components/Mithril/StoryAdaptation/utils/fullStoryboardText.ts` | `clipSection` takes an optional final shot; never prints the placeholder pair; prints `shotType` only for `clipSplit` or a planned value (labelled); new label `finalShot` | FR3, FR4 |
| `public/translations.csv` → `src/lib/i18n/translations.generated.ts` | 9 keys from spec §5.3 + `direction_planned_shot` (계획 샷 / Planned shot) | NFR4 |
| Tests | `clipPromptPatch.test.ts`, `fullStoryboardText.test.ts`, `storyboardPopup.test.ts` (extend); `DirectionAnalysisPanel` component test (new) | see Proof |

## Order of work

Children ship one at a time (#969 sub-issues), in the agreed order: baseline, A, C, B. Each step is
committable and leaves the tree green. Backend: `pytest` on touched tests plus the prompt guards. Frontend:
`npx tsc --noEmit` after each step.

**Child 1: Baseline (free, read-only)**
1. `app/core/final_shot.py` + `test_final_shot.py` (FR1). Pure; nothing calls it yet. Done when: tests pass for
   beat (start frame), multi-shot, legacy, silent text, angle-over-token, and archive text ignored on beat clips.
2. `scripts/audit_direction_shots.py` + `test_audit_direction_shots.py` for its pure helpers (M3, M5, M6
   matchers) (all FRs, measure). Done when: runs read-only on sandbox (`--env-file`) and prod (read-only creds),
   and M1-M9 counts are posted on #969. **Gate for every later child.** Set §5.7's relative thresholds from it.

**Child 2: A1, final shot record (backend, gate OFF)**
3. Config gate `direction_final_shot_enabled` (NFR1). Done when: default `False`, documented in CLAUDE.md's gate list.
4. Handler wiring (FR1). Done when: gate OFF writes no `finalShot` (byte-identical doc); gate ON writes the full
   object with explicit `None`s on both the flat and per-part paths (unit test with a fake storyboard service).
5. QA items `scene_shot_variety`, `approach_shot_agreement` (FR1). Done when: unit tests show each warns on a
   uniform scene / a disagreeing approach, and the report's `overall_pass` semantics are unchanged.

**Child 3: A2, display + invalidation (frontend)**
6. Types (FR1, NFR3). Done when: `tsc` is clean and old docs without `finalShot` type-check as optional.
7. `clipPromptPatch` + `storyboard.ts` + `MithrilContext` invalidation (FR2). Done when: `clipPromptPatch.test.ts`
   shows every prompt field clears `finalShot` and a non-prompt edit doesn't; the revert path restores it.
8. Copy: CSV keys, `npm run i18n:generate` (NFR4). Done when: `i18n:check` and `i18n:generate -- --check` pass.
9. `fullStoryboardText` (FR3, FR4). Done when: the test asserts no `medium`/`static` placeholder line, a final shot
   when given, and a split-clip `shotType` kept.
10. `DirectionAnalysisPanel` row + archive note (FR3, FR4). Done when: the component test covers final shot,
    not-decided and beat-vs-legacy note.
11. `StoryboardPopup` + `index.tsx` prop (FR3, FR4). Done when: `storyboardPopup.test.ts` covers final-shot chips,
    the after-DA line and the hidden placeholder. Run `/security-review` on this child's PR (new client writes, spec §8).

**Child 4: A3, Pass B shot plan (backend + one frontend chip, gate OFF)**
12. Schema + prompt builder + template + registry + relock (FR5, NFR5). The new text is handheld-free from the
    start, so it doesn't depend on child 5. Done when: prompt guards pass, and the rendered prompt has the type's
    `shot_preference` and no `handheld`.
13. `_generate_direction` selection + `_apply_direction` merge + `AdaptedClip.shot_plan_source` (FR5). Done when:
    `test_story_adaptation_shot_plan.py` shows gate OFF is byte-identical to v1 (prompt and schema) and gate ON
    merges valid enums and drops `handheld` and junk.
14. `shot_camera` + `production_context` + `storyboard_clip_spec` + `shot_spec` flag (FR6). Threading the flag through `build_clip_spec_block` changes `storyboard_free_form`'s hashed source, so it is bumped v6 → v7 here and child 5's text change becomes v7 → v8. Done when:
    `test_shot_camera.py` / `test_production_context.py` show the planned shot is honored, the placeholder `static`
    no longer masks `scene.movement` (flag on), and today's behavior holds (flag off).
15. Frontend "Planned shot" chip + key (FR5). Done when: the popup test shows "Planned shot" only without a final
    shot. Story Adaptation latency is checked on 3 sandbox jobs against the 110s mean (NFR2).

**Child 5: C, no shake (in-place prompt bumps, live on deploy)**
16. `camera_choreography.OUTPUT_CAMERA_TECHNIQUES`, `shot_camera` `duel`, `story_reasoning` movement write-set
    (FR7). Done when: unit tests pass; the trailer judge still imports `CAMERA_TECHNIQUES` unchanged.
17. DA prompts v5/v3, Pass B v2, `storyboard_free_form` v8 (+ hash of the rebalance feedback), relock (FR7, FR8,
    NFR5). Done when: `test_prompt_no_handheld.py` greps every rendered prompt (outside the one ban sentence) and
    the DA output enum, and the prompt guards pass.
18. QA scans `styleMood` (FR9). Done when: "handheld urgency" in `styleMood` warns, and `Avoid: camera shake` never does.
19. Record the eval waiver on #969 (spec C6). Done when: the comment is posted.

**Child 6: B, goal from hookType (backend, gate OFF)**
20. `select_direction_pattern(hook_type=…)` + call site (`story_adaptation_generation.py:743`) + gate (FR10).
    Uses the PD-approved table (Q2). Done when: `test_direction_selection_trace.py` covers the `goal_from_hook` step,
    gate off is unchanged, and `scenePurpose` stays `None`.

**Child 7: Sandbox ON, measure, prod**
21. Sandbox flags ON in order: final shot, shot plan, hook fallback (spec §5.7). Wait for 5 new projects, including
    one emotional-type work and one NSFW type. Re-run the audit. Done when: the thresholds below hold, and 2 projects
    are read manually in the DA panel and export.
22. Prod flags ON in the same order; audit again two weeks later. A later release deletes
    `story_adaptation_direction` v2 once the shot plan has been ON in prod for a release.

## Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: child 5 in-place prompt bumps on four live stages** | Ungated (decision Q4); every new job gets them on deploy, with no flag to turn off | Text-only removals; rendered-prompt tests; deploy to sandbox first and run 3 jobs through DA before prod; the before/after audit (M6, M7); revert commit to roll back |
| Child 4 changes the storyboard hint and so the start frames | Image framing on sandbox projects changes once the flag is on | Gate OFF by default; flag-off byte-identity tests; sandbox only until §5.7 holds |
| `honor_plan` not threaded everywhere | `shot_spec` (eval) or `production_context` would disagree with what the model saw | One flag value read once in the storyboard handler and passed down; `test_shot_camera` and `test_production_context` cover both values |
| `finalShot` goes stale on an unlisted write path | UI shows a shot for text that changed (spec C9) | Invalidation sits in `planClipWrites`, the one prompt-edit planner; step 7 also greps for direct clip `updateDoc` writes and lists any it finds |
| Deep `set(merge=True)` keeps old `finalShot` keys | A re-run with less parsed data leaves stale subfields | Always write the full object with explicit `None`s (same as `beats`, `core/direction_analysis.py:147-149`) |
| Start-frame parse coverage is low | M2 under threshold if `imagePrompt` rarely names a framing | Baseline M2 by source first; the threshold is set from it; not decided is shown honestly rather than guessed |
| Pass B latency | Two enum fields per clip on the reasoning model | NFR2 check in step 15 |
| `job.py` `AdaptedClip.shot_type` is required `str` | Clearing the placeholder would break validation | The plan never clears it; the placeholder stays stored and is only hidden in the UI |

## Rejected alternatives

- **Parse shots in the browser instead of saving `finalShot`**: needs a TS port of `shot_prose` and a parity
  test, and gives two parsers to keep in step. Saving once in the backend keeps one parser, shared with the QA
  items and the eval.
- **Make `scene_purpose` required in the schema**: File A has no neutral tag, so it would force wrong tags (v1.1
  `:283`). It was 0.6% of scenes.
- **Gated sibling templates for child 5**: rejected by decision Q4 (it doubles four large prompts).
- **Fix variety only in the rule table**: can't satisfy `cinematicApproach` agreement, which the PD lists as a
  review failure (`:282`). Kept as the fallback if child 4 fails its thresholds.
- **Deterministic shake scrub**: not built (spec C4/Q5). It is reconsidered only if residual shake shows up after child 5.

## Proof

- FR1: `test_final_shot.py`; handler unit test (gate on/off); audit M2 ≥ 95% of DA-completed clips on sandbox
  after child 7, reported by source.
- FR2: `clipPromptPatch.test.ts` (each prompt field clears, others don't, revert restores).
- FR3: `fullStoryboardText.test.ts`, `storyboardPopup.test.ts`, DA panel test (no placeholder rendered); manual
  read of 2 projects.
- FR4: same component and export tests (final shot shown when present).
- FR5: `test_story_adaptation_shot_plan.py`; audit M5 approach agreement ≥ 80% and M3 uniform scenes ≤ 20% with
  the flag on.
- FR6: `test_shot_camera.py`, `test_production_context.py`; audit M4 (hint followed) reported before and after.
- FR7: `test_prompt_no_handheld.py`; `test_shot_camera.py` (`duel`); enum tests; audit M6 shake from instructions = 0.
- FR8: `test_prompt_no_handheld.py` (fast-move sentence present for legacy descriptions); audit M7 ≤ half the baseline.
- FR9: `test_direction_analysis_qa.py`.
- FR10: `test_direction_selection_trace.py`; audit M8 = 0 new scenes with null goal or pattern.
- NFR1: flag-off byte-identity tests in steps 4, 13 and 14.
- NFR2: Story Adaptation mean within noise of the 110s baseline on 3 sandbox jobs.
- NFR3: type and optional-field tests; old docs render "Not decided yet".
- NFR4: `npm run i18n:check`, `npm run i18n:generate -- --check`, `mithril/no-raw-hangul`.
- NFR5: `python -m pytest tests/test_prompt_lockfile.py tests/test_prompt_version_guard.py -q` (CI-blocking).
- NFR6: no `status: fail` path added; QA items are warn-only (test asserts the job completes).
- NFR7: manual read covers one SFW and one NSFW text-to-video type, and one webnovel-trailer project if one exists on sandbox.
- Every child: `npm run lint` exit code reported, `npx tsc --noEmit`, `npm test`, backend `pytest`.
- Baseline: child 1's M1-M9 counts on #969; thresholds above are pre-registered, and the relative ones (M6, M7) are
  set from them.

## Out of scope

- Rewriting existing docs, including legacy-shape Story Adaptation docs and the stored placeholder values.
- Making the storyboard model obey the hint in its prose (known ~80% override).
- Image-to-video and trailer-judge handheld (spec C10): file a follow-up issue.
- Anime-bg `StoryboardGenerator.tsx:1786` (deprecated).
- The shake scrub (spec C4/Q5).
- Variant B-D final shots: `finalShot` follows variant A, the default `videoPrompt` (spec C8).
- Moving or rotating the sandbox credential file (spec C12): an ops action, recorded on #969.
