# Plan: Flag hard-to-generate clips before video submit

Source: intent/971-hard-scenes-unflagged-before-render/intent.md, spec.md
Issue: #971
Status: accepted
Date: 2026-10-27
Updated: 2026-10-27 (Child 2 probe run; see "Probe results")

## Context

The PD learns that a clip was hard for the video model only after paying for the render. The PM
document *Criteria for Judging Hard-to-Generate Scenes* (policy v0.1) defines risk codes A1/A2/B/C/D/E/F
and a level rule. The spec (decided 2026-10-27) adds a warn-only detector:
- An LLM tags each clip's post-DA video prompt with codes and exact quotes. The quotes may only come
  from the setting and beat lines.
- Code validates the quotes and grades the clip under policy `0.1-m1`. D is "not checked".
- `video-gen` shows a badge per clip: Priority review / Caution / No risk found / Not assessed.

The detector never blocks submit or changes a prompt. Delivery is one child issue at a time. The offline
probe gates the pipeline wiring.

## Files that change

**Backend**
| File | Change | Req |
|---|---|---|
| `mithril-backend/app/config.py` | `hard_scene_tagging_enabled=False`, `hard_scene_llm_provider="gemini"`, `hard_scene_llm_model="gemini-2.5-flash"`, `hard_scene_max_clips_per_call=10`, `hard_scene_policy_version="0.1-m1"`, `hard_scene_disabled_codes_csv=""` | N1, N2, R7 |
| `mithril-backend/app/core/hard_scene.py` (new) | `normalize`, `text_hash`, `effective_da_text` (port of TS `assembleSeedanceVariantPrompt`), `evidence_segments`, `validate`, `grade`, `HardSceneAssessment.to_doc()`. Pure: no genai, no Firestore | R1–R5, R7 |
| `mithril-backend/app/prompts/hard_scene.py` (new) | `hard_scene_tagging` template `v1` (doc §6 prompt, adapted per spec §5.2), `build_prompt(items)`, `RESPONSE_SCHEMA` | R1, N5 |
| `mithril-backend/app/prompts/registry.py` | Add the template to `ALL_PROMPT_TEMPLATES` | N5 |
| `mithril-backend/prompts.lock.json` | `hard_scene_tagging` v1 (via `python -m scripts.prompts lock`) | N5 |
| `mithril-backend/tests/fixtures/hard_scene_effective_prompt.json` (new) | Shared TS↔Python cases: beat clip, legacy with/without `narrativeAction`, dialogue `Audio:`, CRLF, NFD; expected text, hash, segments | R5 |
| `mithril-backend/scripts/probe_hard_scene_tags.py` (new) | Phase 0 offline probe → CSV + M1–M6 summary. Read-only | R12a |
| `scripts/hard-scene-hash.ts` (new, repo root, run with `npx tsx`) | Reads exported DA docs JSON, prints TS effective text hashes for probe M2 | R5 |
| `mithril-backend/app/services/firestore.py` | `StoryboardService.update_clip_hard_scene(...)`: transactional "write if hashes still current" on the same paths as `update_clip_direction_analysis` (:4196) | R5, R10 |
| `mithril-backend/app/workers/handlers/hard_scene_tagging.py` (new) | Orchestration only: load clips, dedupe texts, batch call via `get_llm_provider(...).generate_structured`, validate, grade, write, summary through `write_judge_verdict` | R1, R4, R10 |
| `mithril-backend/app/workers/tasks.py` | `run_hard_scene_tagging_job(job_id)`, same shape as `run_gate7_judge_job` (:1843): `@broker.task @isolate_job_scope`, swallows all exceptions | R10 |
| `mithril-backend/app/workers/handlers/direction_analysis_generation.py` | After the `COMPLETED` write, dispatch `.kiq()` behind the gate inside try/except, copying `prop_design_sheet_generation.py:174-183` | R10, N1 |
| `mithril-backend/scripts/snapshot_hard_scene_set.py`, `score_hard_scene_set.py` (new) | Validation set snapshot before generation; join video jobs by `text_hash(job.prompt)` to the verdict sheet; precision and recall at level 2 and ≥1 | R12b, R12c |

**Frontend**
| File | Change | Req |
|---|---|---|
| `src/components/Mithril/services/firestore/types.ts` | `HardSceneAssessment`, `HardSceneEntry`, optional `DirectionAnalysis.hardScene` | N3 |
| `src/components/Mithril/WebnovelTrailer/utils/hardSceneLookup.ts` (new) | `normalize`, `textHash` (`crypto.subtle`), `resolveHardScene(frame, provider, variant)` → assessed / withheld / stale / none, built on `getEffectivePromptValue` | R5, R6 |
| `src/components/Mithril/shared/hardSceneFlags.ts` (new) | `isHardSceneFlagsEnabled()` reading `process.env.NEXT_PUBLIC_USE_HARD_SCENE_FLAGS` by literal name (pattern: `frameReferenceFlags.ts`) | N1 |
| `src/components/Mithril/WebnovelTrailer/components/HardSceneBadge.tsx` (new) | Badge (`<button aria-expanded>`) + shadcn `Popover`: label + shape per state, codes with quotes, withheld reason + next step, level-2 "consider rewriting by hand" line, advisory footer | R6, R9 |
| `src/components/Mithril/WebnovelTrailer/components/HardSceneSummary.tsx` (new) | Chips per state with counts (`aria-pressed`), filter, "Show all", empty state | R8 |
| `src/components/Mithril/WebnovelTrailer/index.tsx` | Render the badge next to `HookTypeBadge` (:433), the summary above the grid, and the filter on the grid. Generate is untouched | R6, R8, R9 |
| `public/translations.csv` + `src/lib/i18n/translations.generated.ts` | About 25 `hard_scene_*` keys (ko + en) | N4 |
| `.env.development` example / deploy notes | `NEXT_PUBLIC_USE_HARD_SCENE_FLAGS` (default unset = OFF) | N1 |

No `job.py` contract change unless probe M3 fails (step 9b).

## Order of work

One child issue per block, in order. Each step is committable and leaves the tree green.

**Child 1: Core + prompt (backend, pure, inert)**
1. Config fields, all OFF or defaults (N1, N2, R7). Done when: `pytest tests/test_config*.py` green and `settings.hard_scene_tagging_enabled is False`.
2. `core/hard_scene.py`: `normalize`, `text_hash`, `effective_da_text`, `evidence_segments` + the shared fixture (R5). Done when: `pytest tests/test_hard_scene_text.py` green against the fixture.
3. `core/hard_scene.py`: `validate` and `grade` for `0.1-m1` and `0.1` (R2, R3, R4, R7). Done when: `pytest tests/test_hard_scene_grade.py tests/test_hard_scene_validate.py` green, with one case per doc "development test item".
4. `prompts/hard_scene.py` + registry + lock (R1, N5). Done when: `python -m scripts.prompts lock` adds only `hard_scene_tagging` v1, and `pytest tests/test_prompt_lockfile.py tests/test_prompt_version_guard.py` is green.
5. Frontend `hardSceneLookup.ts` `normalize`/`textHash` + vitest parity on the same fixture (R5). Pattern: `sourceOrder.parity.test.ts` reads `mithril-backend/tests/fixtures/*.json`. Done when: `npx vitest run hardSceneLookup` green and `npx tsc --noEmit` clean.

**Child 2: Phase 0 probe (sandbox, read-only)**. Paid LLM calls on about 50 clips × 2 models; run only with your go-ahead.
6. `probe_hard_scene_tags.py` (`--env-file sandbox/.env --clips clips.txt --model flash|pro --csv out.csv`, same CLI shape as `audit_direction_shots.py`) + `scripts/hard-scene-hash.ts` (R12a, R5). It writes nothing to Firestore, and the CSV goes outside the repo. Done when: the run produces the CSV and a summary with M1 (withheld by reason, NSFW split), M2 (TS = Python hash rate), M3 (`hash(job.prompt)` match rate), M4 (`backgroundId` share), M5 (tokens and latency per call) and M6 (flash vs pro).
7. PD review of the CSVs (`flash.csv`, `pro.csv`, outside the repo), then **GO/NO-GO**. **Scope of the GO: non-NSFW only.** The sandbox has no NSFW clips with Direction Analysis, so M1's NSFW refusal rate is unmeasured; NSFW project types stay OFF until it is. Needs PM answers to spec Q1 (commit the doc, KO labels), Q3 (multi-shot) and Q4 (threshold). Done when: per-code precision is recorded on #971, the decision is written down, and any failing code is listed for `hard_scene_disabled_codes_csv`.

**Child 3: Pipeline task (backend, gate OFF)**. Only on GO.
8. `update_clip_hard_scene` with a Firestore transaction. It re-reads the per-part clip (or the flat clip when there is no part), recomputes the effective hashes and writes `directionAnalysis.hardScene` only if they match. The flat path is mirrored like `update_clip_direction_analysis` (R5, R10). Done when: `pytest tests/test_hard_scene_store.py` green (match writes; mismatch drops; missing DA skips).
9. `handlers/hard_scene_tagging.py` + `run_hard_scene_tagging_job` + dispatch in the DA handler (R1, R4, R10, N8).
   - Uses `settings.gemini_api_key`, the same as the judge gates.
   - Logs carry codes and counts only.
   - Done when: `pytest tests/test_hard_scene_tagging.py` is green. It covers: gate OFF dispatches nothing; a tagger exception leaves DA `completed`; a beat clip makes 1 entry and a legacy clip ≤ 4; a safety block becomes `blocked`; a disabled code is dropped; and `tests/test_direction_analysis_*` stays unchanged and green.
   - 9b, **now required** (M3 = 3.6%, see "Probe results"): an optional `hard_scene_text_hash` on the video submit request (backend first, then the frontend sends it), listed in both `job.py` and the TS request type. Done: backend in 5fc183d9; the `WebnovelTrailer` submit sends `textHash(basePrompt)` (the DA text before style lines), whether or not the badge flag is on.

**Child 4: Video-gen display (frontend, gate OFF)**
10. Types + `resolveHardScene` (N3, R5, R6). Done when: `hardSceneLookup.test.ts` covers assessed / withheld / stale / none and variant switching; `tsc` clean.
11. Translations: about 25 keys, ko + en. KO uses the PM doc's Korean terms if Q1 has been answered; otherwise provisional KO, marked on #971 (N4). Done when: `npm run i18n:check` and `npm run i18n:generate -- --check` pass.
12. `HardSceneBadge` + `hardSceneFlags` (R6, R9). Done when: `HardSceneBadge.test.tsx` covers label and shape per state, quotes, the level-2 rewrite hint, keyboard open/close and focus return.
13. `HardSceneSummary` + wiring in `index.tsx` (R6, R8, R9). Done when: `TrailerClipCard.test.tsx` shows Generate enabled at level 2 and no badge with the flag OFF; the summary filter test passes; `npm run lint` exits 0; `/security-review` has run on the branch.

**Child 5: Sandbox ON + validation set**
14. Sandbox: `HARD_SCENE_TAGGING_ENABLED=true`, frontend flag ON. Run DA on 3 projects (R1–R9). Done when: every clip shows a state, and the withheld rate is within the probe's M1 range.
15. Validation set (R12b, R12c). The PM fixes the set (Q5) and the cost cap (Q6). Run `snapshot_hard_scene_set.py` before rendering. The rater judges with the frontend flag OFF and fills the verdict sheet. Run `score_hard_scene_set.py`. Done when: precision and recall at level 2 and ≥1, with base rate and counts, are posted on #971, along with the GO/NO-GO for a rewrite intent. Prod gates stay OFF until then.

## Probe results (step 6, sandbox, 2026-10-27)

Set: 50 clips, 29 projects, all `text-to-video` (no `webnovel-trailer` or NSFW project has DA in the sandbox). 32 beat clips, 18 legacy, 28 with a video job. 104 distinct effective texts. Files in the scratchpad, outside the repo.

| Measure | Result |
|---|---|
| M1 withheld (non-NSFW) | flash 23/104 (22.1%): 14 `unbacked_evidence`, 9 `needs_review`. pro 14/104 (13.5%): 13 `needs_review`, 1 `unbacked_evidence`, after rerunning 4 network failures. NSFW: **not measured** |
| M2 TS = Python hash | 200/200 (100%). Gate met |
| M3 `hash(job.prompt)` = effective text | **1/28 clips (3.6%). Gate failed.** 15 of 39 jobs are the DA text plus the suffix ` 2D Anime, High Quality, Cinematic Lighting`; 23 are different or similar (PD edit or a later DA re-run, not confirmed) |
| M4 `backgroundId` share | 50/50 (D still can't be checked, spec C2) |
| M5 cost | about 2.5k in / 0.9k out tokens per call plus about 5k thinking tokens (flash); 11 calls per 104 texts. Latency p50: flash 29s, pro 44s |
| M6 flash vs pro | Level agrees on 65 of 73 texts both assessed. Level 2 is 64/81 (flash) and 67/90 (pro) of assessed texts. Flash flags F on 30 texts vs pro 11, C on 42 vs 31 |

Consequences:
- **Step 9b is required**, and step 15 can't join on `hash(job.prompt)`. Jobs rendered before 9b can't be joined, so the validation set is rendered after 9b ships.
- **Level 2 is about 75% of assessed texts on both models.** A badge that fires on most clips won't help the PD. Per-code precision from the PD's marks decides whether codes C and F are disabled (`hard_scene_disabled_codes_csv`) or the grading rule goes back to the PM (Q4).
- Flash over-tags F and C relative to pro and fails the evidence-segment rule more often (14 vs 1). The model choice waits for the PD's precision marks; pro costs about 1.5x the latency.
- Flash's `unbacked_evidence` is the model quoting from the `Camera:` / `Style & Mood:` part of legacy clips, which the validator rejects as designed (checked on 10 failing texts: 5 outside the segments, 1 case/space near-miss, 1 invented, the rest valid). No validator change. Pro breaks the rule once in 104.
- Scope decision (2026-10-27): the detector's job is to tag, validate and show. Whether level 2 predicts a bad render is the step 15 measurement and does not gate Child 3.
- NSFW stays out of the GO (spec C8) until NSFW clips with DA exist.

## Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: step 9, dispatch from the live DA handler** | DA is on the hot path for every text-to-video project | Dispatch only after `COMPLETED`, inside try/except, gate OFF by default. A handler test proves a tagger exception can't change DA status |
| TS/Python prompt drift (spec C6) | Every hash misses, so every clip shows "Not assessed" | Shared fixture tests on both sides (steps 2, 5); probe M2 must be 100% before GO |
| Write-after-rerun race | Tags for old text written onto a new DA result | Transactional hash re-check (step 8); the UI also checks hashes on read |
| Flat path write for part > 0 (#935 class) | Could clobber part 0's clip | Mirror exactly what `update_clip_direction_analysis` does today. Nested `directionAnalysis.hardScene` only, never the whole clip |
| LLM false positives (grid-retry precedent) | PD stops trusting badges | Probe precision gate, M6 flash vs pro, per-code disable switch |
| NSFW refusals | NSFW projects mostly "Not assessed" | Accepted (decision). **M1 for NSFW is unmeasured: the sandbox has no NSFW clips with DA.** NSFW types stay OFF until measured |
| Level 2 on most clips (probe) | The badge stops meaning "look here first" | Per-code PD precision; disable C/F or change the rule with the PM before the gate goes ON |
| Video job prompt differs from the DA text (M3) | Step 15 can't join renders to assessments | Step 9b stamp; render the validation set after it ships |
| Cost on the company key | The tagger uses the backend `GEMINI_API_KEY`, not the per-project user key (the task only gets `job_id`, like the judge gates) | M5 measures it. The cap is set with the PM (Q6) before step 14 |
| KO copy before Q1 | i18n requires ko | Provisional KO, replaced before the gate goes ON |

## Rejected alternatives

- **Tag inside the DA handler loop:** adds latency and a failure mode to the live stage. A separate task follows the judge-gate precedent.
- **New JobType + route + orchestrator hook:** no client trigger is needed in v1 (re-check is deferred), and it would mean a new attack surface.
- **Invalidation writes on edit (the #969 `finalShot` pattern):** the hash lookup makes staleness a pure read, with no new client writes.
- **Reusing `detect_hard_categories`:** a different purpose (content policy keywords). The spec requires #277 to stay byte-identical.
- **`backgroundId` as a one-step location path:** looks compliant but D can never fire (spec C2).

## Proof

- R1: `test_hard_scene_tagging.py`; probe CSV.
- R2, R7: `test_hard_scene_grade.py` (both policies).
- R3: `test_hard_scene_validate.py` (negation, maintained contact, duplicates, quote not in text, quote in Camera/Avoid, short quote, unknown code, A1+A2, needs_review, bad JSON).
- R4: validate + handler tests (every failure → withheld); probe M1.
- R5: fixture parity (pytest + vitest); `test_hard_scene_store.py`; probe M2 = 100%.
- R6: `HardSceneBadge.test.tsx`, `hardSceneLookup.test.ts`.
- R8: summary filter component test.
- R9: `TrailerClipCard.test.tsx` (Generate enabled at level 2); handler writes only `directionAnalysis.hardScene`.
- R10: handler test (DA stays `completed` on tagger failure).
- R11: `git diff` shows no change to `scene_redirection.py` or the #298 prompt text; existing tests green.
- R12: probe CSV + PD review; snapshot + score scripts; the result posted on #971.
- N1: gate-OFF tests on both sides. N2: M5. N3: lookup `none` case. N4: i18n checks + lint. N5: lockfile guard. N6: only `WebnovelTrailer` touched. N7: entry size cap asserted in `to_doc()` test. N8: log assertion in the handler test.
- Lint: `npm run lint`, reported by exit code. Baselines and thresholds: probe GO threshold from the PM (Q4, proposed ≥ 0.8 per code with ≥ 5 positives, M2 = 100%). Rewrite-intent GO threshold from the PM.

## Out of scope

Rewriting clips, original-vs-rewrite comparison, the essential-event check, retry budgets and cost
records, shot-card fields on stage 35, image-to-video, video-to-video, anime-bg variants, re-checking
PD-edited clips (phase 6), in-app verdict UI, and the existing INFO log of full prompts in the DA handler
(spec C13, follow-up issue).

## Blockers needing answers (PM/PD, not guessed)

- Before step 7 GO: PD marks in both CSVs, then Q1 (commit the PM doc + KO terms), Q3 (per-clip vs per-shot), Q4 (precision threshold).
- Before step 14: Q6 (cost cap per part).
- Before step 15: Q5 (validation set composition, rater).
