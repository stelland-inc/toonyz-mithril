# Plan: One video prompt assembler, and every video job says where its prompt came from

Source: intent/987-video-prompt-hard-to-trace/intent.md, spec.md
Issue: #987
Status: accepted
Date: 2026-10-30

## Context
Video prompt text is assembled twice: in Python (written to the storyboard clip, never sent) and
in TS (what Seedance gets). Nothing on a video job says which path made its text. The spec picks
one Python assembler that produces today's TS output, stores the result on the Direction Analysis
doc, has the trailer read it, and stamps `prompt_source` on every video job. No gate, no prompt
text change. Three child issues, one at a time; child 1 is detailed, children 2-3 are outlined and
get re-checked against the code when picked up.

Requirement ids below are the spec's FR/NFR numbers.

---

## Child 1: one assembler (backend only)

### Files that change
**Backend**
| File | Change | Req |
|---|---|---|
| `app/core/video_prompt.py` (new) | `assemble_video_prompts(da_doc) -> {format, A, B, C, D}`; beat branch calls `direction_beats.build_beat_prompt`, legacy branch ports `assembleSeedanceVariantPrompt` | FR1 |
| `app/core/direction_analysis.py` | delete `_build_video_prompt`, `_lighting_departs_start_frame`, `_LIGHTING_TRANSITION_MARKERS`, `_clamp_shots` move (below); `build_direction_analysis_result` returns `{doc, shots_a}` and stops building prompts | FR1, FR3 |
| `app/core/final_shot.py` | private `_legacy_shot_text(doc, shots_a)` rebuilds today's `video_prompt_a` (moved code: `_build_video_prompt`, lighting markers, `_clamp_shots`); `attach_final_shot` uses it instead of `built["video_prompt_a"]` | FR4 |
| `app/workers/handlers/direction_analysis_generation.py` | after building the doc: `prompts = assemble_video_prompts(doc)`; set `doc["videoPrompts"]`, `doc["videoPromptVersion"] = ACTIVE_DIRECTION_ANALYSIS_VIDEO_PROMPT.version`, `doc["jobId"] = job_id`; pass `prompts["A"-"D"]` to `update_clip_direction_analysis`; log line uses `prompts["A"]` | FR2, FR3 |
| `app/models/job.py` | `PromptSource` model (spec §5.3); `prompt_source: PromptSource \| None = None` on `JobSubmitRequest` and `JobDocument` | FR6 (backend half) |
| `app/services/firestore.py` | `create_job` copies `prompt_source=request.prompt_source` (`:244` block); batch create path too (`:311`) | FR6 (backend half) |

`app/core/direction_beats.py` and `app/prompts/direction_analysis.py` are **not edited** (NFR1:
`direction_beats` source is in the `direction_analysis_video` hash, `prompts/direction_analysis.py:1072`).

**Tests (backend)**
| File | Change | Req |
|---|---|---|
| `tests/test_video_prompt.py` (new) | per-format unit tests + parity against the golden file | FR1, NFR2 |
| `tests/fixtures/video_prompt_parity.json` (new) | DA docs + the TS output for each variant | FR1, NFR2 |
| `tests/test_direction_analysis_video_prompt.py` | the existing 7 tests pin Python's legacy shape; retarget them to `final_shot._legacy_shot_text` (same assertions) | FR4 |
| `tests/test_final_shot.py` | add: `finalShot` identical before/after on the parity fixtures | FR4 |
| `tests/test_direction_analysis_*.py` (handler-level) | built doc carries `videoPrompts`, version, `jobId`; `video_prompt_a..d` passed to the write equal `videoPrompts` | FR2, FR3 |
| `tests/test_job_model*.py` or nearest | `prompt_source` round-trips request → doc; missing = `None` | FR6 |

**Frontend (fixture producer only, no app code)**
| File | Change | Req |
|---|---|---|
| `src/components/Mithril/VideoGenerator/utils/assembleSeedancePrompt.parity.test.ts` (new) | reads the fixture docs, asserts each variant equals `assembleSeedanceVariantPrompt`; `UPDATE_GOLDEN=1` rewrites the expected strings | FR1, NFR2 |

### Order of work
1. **Fixture set** (FR1, NFR2). Export ~20 `directionAnalysis` docs from sandbox (read-only), at least one each:
   beat ± `beatTimestamps`, dialogue beat with `audioNotes`, legacy with and without `narrativeAction`,
   legacy with an empty variant `dynamicDescriptionX`, empty `staticDescription`, multi-shot clip,
   non-dialogue with `audioNotes`. Strip project text if needed. Generate expected output with the TS
   parity test (`UPDATE_GOLDEN=1 npx vitest run assembleSeedancePrompt.parity`).
   Done when: the TS parity test passes without the env var and the JSON is committed.
2. **`assemble_video_prompts`** (FR1). New module + `test_video_prompt.py`.
   Done when: `pytest tests/test_video_prompt.py` passes, including byte-for-byte parity on every fixture.
3. **Isolate finalShot input** (FR4). Move the old Python builder into `final_shot._legacy_shot_text`;
   retarget `test_direction_analysis_video_prompt.py`; add the fixture-equality test. No caller change yet.
   Done when: `pytest tests/test_final_shot.py tests/test_direction_analysis_video_prompt.py` green.
4. **Wire the handler** (FR2, FR3). `build_direction_analysis_result` stops returning prompts;
   handler calls the assembler, stamps the doc, writes `videoPrompt*` from it; `attach_final_shot`
   switches to `_legacy_shot_text`. Delete the now-unused code from `core/direction_analysis.py`.
   Done when: full `pytest` green and `python -m scripts.prompts check` (lockfile guard) green with **no relock**.
5. **`prompt_source` on the contract** (FR6 backend half). Model + `create_job` copy.
   Done when: model round-trip test green; an old job doc without the field still parses.
6. **Sandbox check** (FR3). Deploy backend to sandbox; rerun Direction Analysis on one part with a
   beat clip and a legacy clip; compare storyboard `videoPromptA` with the text the trailer shows
   for the same clip (trailer still on the TS assembler).
   Done when: equal for every clip in the part (whitespace included); `directionAnalysis.videoPrompts`,
   `videoPromptVersion: "v7"`, `jobId` present.

---

## Child 2: trailer reads it, every job says where its prompt came from (frontend + proxy)

### Files that change
| File | Change | Req |
|---|---|---|
| `src/components/Mithril/services/firestore/types.ts` | `DirectionAnalysis` + `videoPrompts?`, `videoPromptVersion?`, `jobId?` | FR5 |
| `WebnovelTrailer/utils/effectivePrompt.ts` | `getEffectivePromptSource(frame, provider, variant) -> {text, source}`; `getEffectivePromptValue` wraps it; DA branch reads `videoPrompts[variant]`, then the TS assembler (fallback until child 3) | FR5, FR6 |
| `WebnovelTrailer/types.ts`, `services/firestore/webnovelTrailer.ts` | + `videoPromptOriginA-D?: 'manual' \| 'csv'` on the frame and its doc types (3 shapes, `:64/:166/:202`) | FR7 |
| `WebnovelTrailer/index.tsx` | `updatePrompt` (`:2536`) writes origin `manual` for `videoPromptX`; frame restore (`:1841`) and saves (`:2190`, `:2280`, `:3457`, `:3516`) carry the origin; submit (`:2926-3001`) builds `promptSource` (kind + DA fields + `selectedVisualStyleId` / project-style flag / `selectedStyleId` when tokens were added; `translated_from_ko` from `promptSourceKo`) | FR6, FR7 |
| `WebnovelTrailer/utils/csvHelpers.ts` | `applyMapping` sets origin `csv` where it sets `videoPromptX` (`:220`) | FR7 |
| `services/firestore/jobQueue.ts` (submit input type) | + `promptSource?` | FR6 |
| `src/app/api/video/orchestrator/submit/route.ts` | body `promptSource?` → `prompt_source` (as `characterRefFormat` at `:146`) | FR6 |
| tests: `effectivePrompt.test.ts` (new), `storyboardImport.test.ts`, `csvHelpers` test, submit route test | per-branch source, origin on edit/CSV, proxy passes it | FR5-FR7 |

### Order of work
1. Types (FR5, FR7). Done when: `npx tsc --noEmit` clean.
2. `getEffectivePromptSource` + tests (FR5, FR6). Done when: vitest green; every branch of the old function has a source test.
3. Origin on edit and CSV (FR7). Done when: tests show `manual` after `updatePrompt`, `csv` after `applyMapping`, `override_unknown` for an override with no origin.
4. Submit + proxy (FR6). Done when: route test shows `prompt_source` in the backend body; `tsc`, `npm run test`, `npm run lint` exit 0.
5. Sandbox check: render a beat clip, a legacy clip, an edited clip; read each job doc.
   Done when: `prompt_source.kind` is `direction_analysis` / `direction_analysis` / `manual`, `format` and `da_prompt_version` set on the first two, `resolved_prompt ?? prompt` equals the trailer's prompt box plus the prefix.

## Child 3: backfill, then delete the TS assembler

| File | Change | Req |
|---|---|---|
| `mithril-backend/scripts/backfill_da_video_prompts.py` (new) | walk per-part + flat clip paths; fill missing `directionAnalysis.videoPrompts` via `assemble_video_prompts`; dry run default, `--apply`, `--project-id`; counts by format | FR8 |
| `tests/test_backfill_da_video_prompts.py` (new) | dry run writes nothing; apply only fills missing; second run no-op | FR8 |
| `WebnovelTrailer/utils/effectivePrompt.ts`, `VideoGenerator/VideoGeneratorOrchestrator.tsx:563` | read `videoPrompts`; drop the TS fallback | FR9 |
| `VideoGenerator/utils/assembleSeedancePrompt.ts` (+ tests, parity test) | delete; keep `hasBeats` if still used elsewhere (grep first) | FR9 |

Order: script + tests → sandbox dry run, apply, recount (0 missing) → **prod dry run, then apply only on Rafi's go-ahead** → delete TS. Done when: prod dry run reports 0 missing, `grep assembleSeedance src/` empty, `tsc`/`test`/`lint` exit 0.

---

## Risks
| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: legacy port not byte-identical** (child 1 step 2) | TS quirks: untrimmed merged fallback, `undefined` vs `""`, single-space joins, `Number(t.toFixed(2))` vs `f"{t:g}"` | Golden fixtures generated by the TS code itself; parity test blocks child 3; fixtures include the edge shapes in step 1 |
| `direction_beats.py` touched by accident | Lockfile guard goes red; a relock without bump is the forbidden move | Plan forbids editing it; step 4 "done when" runs the guard without relock |
| finalShot drifts | Legacy branch parses the prompt text | `_legacy_shot_text` is moved code; fixture-equality test |
| Legacy storyboard text changes on next DA run (spec C1) | DA panel, Storyboard tab, image-gen context, PropDesigner read it | Accepted in spec; beat clips unchanged; mention in PR |
| `manual` origin on an edit that changed nothing | `beginPromptEdit` copies DA text into the field before any keystroke | Acceptable for tracing; note in PR. Not worth comparing to DA text |
| Prod backfill writes many docs | 1 MiB doc limit; per-part clip docs only gain ~4 short strings | Additive, idempotent, dry run first, explicit go-ahead |
| Old job docs | `prompt_source` absent | Optional field, `None` default |

## Rejected alternatives
- **TS as the single assembler:** `finalShot` and the storyboard readers are backend or need the stored text; Python can't call TS.
- **Trailer reads storyboard `videoPromptA-D`:** would make #931 Storyboard-tab edits start reaching Seedance (spec C4, #989).
- **Keep TS fallback forever instead of backfill:** two assemblers stay alive (spec Q2).
- **Gate:** keeps both assemblers alive; sent text is proven identical (spec Q3).
- **Edit `build_beat_prompt` to accept the doc:** touches the hashed file; a thin adapter in `video_prompt.py` is free.

## Proof
- FR1, NFR2: `pytest tests/test_video_prompt.py` (parity on all fixtures); `npx vitest run assembleSeedancePrompt.parity`.
- FR2, FR3: handler tests; child 1 step 6 sandbox comparison.
- FR4: `pytest tests/test_final_shot.py tests/test_direction_analysis_video_prompt.py`.
- FR5-FR7: `effectivePrompt.test.ts`, `storyboardImport.test.ts`, csv + route tests; child 2 step 5 sandbox jobs.
- FR8: `test_backfill_da_video_prompts.py`; sandbox then prod dry-run counts (target 0 missing).
- FR9: grep + `npx tsc --noEmit`.
- NFR1: `python -m scripts.prompts check` green, `direction_analysis_video` still `v7`, no lockfile diff.
- NFR3: backfill writes only `videoPrompts`; no frame/video doc writes anywhere in the diff.
- NFR4: no file under `ImageToVideo/`, `VideoToVideo/`, `i2v_*` in the diff.
- Every child: `pytest`, `npx tsc --noEmit`, `npm run test`, `npm run lint` exit code 0.

## Out of scope
From the intent and spec: prompt wording, removing legacy or multi-shot, showing the final prompt to
PD, image prompts. Deferred: multi-shot never reaching Seedance (#988), Storyboard-tab edits doing
nothing (#989).

## Gaps
None: FR1-FR9 and NFR1-NFR4 each have a step and a Proof line.
