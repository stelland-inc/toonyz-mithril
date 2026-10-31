# Plan: Multi-shot clip prompts reach Seedance

Source: intent/988-multi-shot-prompts-never-sent/intent.md, spec.md
Issue: #988
Status: accepted
Date: 2026-10-31

## Context
With `MULTI_SHOT_CLIPS_ENABLED` on (sandbox + prod), a same-subject two-shot clip gets `shots_a-d`
from Direction Analysis, but they are never stored and the one assembler (#987) has no multi-shot
branch, so the clip is sent as `legacy` with an empty `Camera:` (reproduced offline). Decided
2026-10-31: keep one clip; prompt = `Shot 1:`/`Shot 2:` + shared Setting, Style & Mood, Lighting,
Avoid without `cuts`. This plan covers spec child 1 (code) and child 2 (paid sandbox check).

## Files that change

Backend
| File | Change | Req |
|------|--------|-----|
| `mithril-backend/app/core/direction_analysis.py` | Clamp all four variants once; store `shotsA-D` (`{action, camera}`, `[]` when none) in both branches; `shots_a` return value unchanged | FR1, FR7 |
| `mithril-backend/app/core/video_prompt.py` | `MULTI_SHOT_AVOID`, `_has_shots`, `_variant_shots`, `_multi_shot_prompt`; `assemble_video_prompts` checks multi-shot first; docstrings name 3 formats | FR2, FR3, FR4, FR6 |
| `mithril-backend/app/models/job.py` | `PromptSource.format: Literal["beat", "legacy", "multi_shot"]` | FR5 |
| `mithril-backend/app/core/shot_spec.py` | Docstring only: shots are now stored as `shotsA-D`; ShotSpec still has no `shots[]` (deferred) | — |
| `mithril-backend/tests/test_video_prompt.py` | Multi-shot cases (see Proof); `test_fixture_covers_both_formats` left as is (fixture unchanged) | FR2-4, FR6 |
| `mithril-backend/tests/test_direction_beats.py` | `test_result_multi_shot_clip_is_excluded_from_beat_format`: flip `legacy` → `multi_shot`, assert `shotsA` stored | FR1, FR2 |
| `mithril-backend/tests/test_direction_analysis_shots.py` (new) | Builder: shots stored per variant, `[]` on beat/legacy clips, single leftover shot → `[]`, `shot_index` dropped | FR1 |
| `mithril-backend/tests/test_prompt_source.py` | Round-trip with `format="multi_shot"` | FR5 |

Frontend
| File | Change | Req |
|------|--------|-----|
| `src/components/Mithril/services/firestore/types.ts` | `format` in `VideoPromptSource` (:1484) and `DirectionAnalysis.videoPrompts` (:1496) gains `'multi_shot'`; add `shotsA-D?: { action: string; camera: string }[]` to `DirectionAnalysis` | FR5 |
| `src/app/api/video/orchestrator/submit/route.ts` | `format?: "beat" \| "legacy" \| "multi_shot"` (:59) | FR5 |
| `src/components/Mithril/WebnovelTrailer/utils/effectivePrompt.test.ts` | One case: stored `multi_shot` doc → sent text and `source.format === 'multi_shot'` | FR5 |

Not touched: `direction_beats.py` (in the `direction_analysis_video` hash), prompt text, lockfiles,
the handler, `final_shot.py`, the parity fixture.

## Order of work
Backend first (additive); each step leaves `pytest` green.

1. **Store shots** in `build_direction_analysis_result` (FR1, FR7). Done when: new
   `test_direction_analysis_shots.py` passes; `test_final_shot.py` and
   `test_direction_analysis_video_prompt.py` pass unchanged.
2. **Multi-shot branch** in `video_prompt.py` (FR2-FR4, FR6). Done when: new cases in
   `test_video_prompt.py` pass, `test_matches_ts_assembler_byte_for_byte` passes with the fixture
   untouched (`git diff --stat tests/fixtures` empty), flipped `test_direction_beats.py` case passes.
3. **Format value** in `models/job.py` (FR5). Done when: `test_prompt_source.py` multi_shot case
   passes. Update `shot_spec.py` docstring in the same commit.
4. **Guards** (NFR1). Done when: full `pytest` green; `python -m scripts.prompts check` green with no relock; `git diff` shows no
   change under `app/prompts/` or `direction_beats.py`.
5. **TS types** (FR5). Done when: `npx tsc --noEmit` clean, `npm run test -- effectivePrompt`
   passes, `npm run lint` exit code 0.
6. **Deploy to sandbox** (backend + frontend together; backend alone is also safe, spec §7).
7. **Paid sandbox check** (spec child 2; needs your go-ahead for spend). Run Storyboard on
   `o53AMbRqrxomCSIxN1Sr` part 3 (or `HPWUgYOkx1ljPBhAyTuU` part 5); Direction Analysis
   auto-chains. Then `scripts/audit_multi_shot_prompts.py --env-file sandbox/.env --project-id <PID>`.
   Done when: shots stored (S3 > 0), `videoPrompts.format` = `multi_shot`, stored A has shot
   lines. Render that clip once on Seedance; done when job `resolved_prompt` has both shot lines
   and `prompt_source.format == "multi_shot"`. Record: Gemini's `dynamicDescriptionA-D` empty or
   not; whether Seedance actually cut (C1).

Note: step 7 needs the audit's sent-prompt check to accept the new format; its `SHOT_LINE_RE`
already matches `Shot 1:`, no change needed.

## Risks
| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: Seedance renders one shot anyway** (C1) | Fix is correct but the render doesn't change | Step 7 records it; fallback is splitting these scenes too, PD's call |
| Merge write leaves stale shots | Clip once multi-shot, regenerated as single, would still assemble as multi-shot | Write `shotsA-D: []` on every clip in both branches (step 1 test covers it) |
| Accidental hash change | Touching `direction_beats.py` requires a version bump | Constant lives in `video_prompt.py`; step 4 diff check |
| Non-multi-shot text drifts | Breaks #987 parity promise | Branch keys only on non-empty `shotsX`, absent on all stored docs; parity fixture untouched |
| Gemini fills both shots and dynamic descriptions | Harmless: the multi-shot branch ignores dynamics | Recorded in step 7 |
| Doc size | 4×2 short strings per clip | Negligible vs 1 MiB |

## Rejected alternatives
- **Render shots from the raw model output in the handler** — breaks #987's "assemble from the
  stored doc" rule; a backfill or reassembly could not reproduce it.
- **Reuse `_legacy_shot_text`** — it's `finalShot` parser input with conditional Lighting/Avoid and
  `negativeConstraints`, not the agreed shape; coupling them would let a parser tweak change sent text.
- **New feature gate** — `MULTI_SHOT_CLIPS_ENABLED` already decides who gets shots (spec C2).
- **Strip `cuts` via `build_avoid`** — lives in `direction_beats.py`, inside the prompt hash.

## Proof
- FR1: `tests/test_direction_analysis_shots.py`; `tests/test_direction_beats.py` flipped case.
- FR2: `tests/test_video_prompt.py::test_multi_shot_format_wins` (doc with `shotsA` → `multi_shot`).
- FR3: `test_video_prompt.py` exact text for the intent repro doc; per-variant shots; variant
  fallback A→D; no `Lighting:` when empty; dialogue `Audio:`.
- FR4: `test_video_prompt.py::test_multi_shot_avoid_has_no_cuts`.
- FR5: `tests/test_prompt_source.py` multi_shot round-trip; `effectivePrompt.test.ts` case; `tsc`.
- FR6: `test_matches_ts_assembler_byte_for_byte` with fixture unchanged; `shotsA-D: []` doc stays
  beat/legacy.
- FR7: `tests/test_final_shot.py` unchanged and green.
- NFR1: prompt lockfile guard green, no relock, no diff under `app/prompts/`.
- NFR2: no backfill run; audit baseline showed 0 multi-shot DA docs.
- NFR3: no diff outside the files above.
- Guards: `pytest`, `npx tsc --noEmit`, `npm run test`, `npm run lint` (report exit code).
- Measured (step 7): baseline = offline repro (legacy, empty `Camera:`); pass = `multi_shot` with
  both shot lines in `resolved_prompt`.

## Out of scope
- Choosing multi-shot vs clip splitting; shots beyond 2; rule text or beat format changes.
- Sending `negativeConstraints` (spec C3).
- ShotSpec `shots[]` field (deferred; docstring updated only).
- Prod deploy: follows sandbox check, and #987's deploy-after-prod-wipe ordering.
