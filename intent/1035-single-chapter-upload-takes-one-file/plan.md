# Plan: Single Chapter upload takes only one file

Source: intent/1035-single-chapter-upload-takes-one-file/intent.md, spec.md (accepted 2026-11-19)
Issue: #1035
Status: accepted
Date: 2026-11-19

## Context
PD wants 단일 챕터 to take several pre-split chapter files (rows, drag order, 작품분석 button),
one glossary over all of them, one story part per file, no Story Splitter. Today both upload
types take one file. Spec D1–D15 / R1–R10 fix the design; this plan orders the work.

No new job type, no gate, no prompt change. Contract change is additive (`chapter_sources`
optional) — **deploy backend first**. Covers every text-to-video type incl. `*-rc3` and NSFW
variants (stage `id-converter` is shared).

## Files that change

Backend (`mithril-backend/`)
| File | Change | Req |
|---|---|---|
| app/models/job.py | `ChapterSource {id, key}`; optional `chapter_sources` on glossary + batch submit requests and job doc; validators accept exactly one source kind | R10, D2 |
| app/workers/handlers/id_converter_generation.py | `create_chapter_chunks(texts)` beside `create_chunks` (untouched); `_load_source_text` joins chapters `"\n\n"`; `_chain_batch_conversion` forwards list; batch chunks per chapter, keeps chapter index, writes `<job>/chapter-<id>.txt`, passes `converted_chapters` | R5, R6, D3–D5 |
| app/services/s3.py | `get_id_converter_chapter_converted_key(p, job, chapter_id)` | D5 |
| app/services/firestore.py | job create stores `chapter_sources`; `set_converted_text(converted_chapters=None)` writes list or `DELETE_FIELD` | D5, R10 |
| app/api/routes/id_converter_jobs.py | pass through, log chapter count | D2 |
| tests/test_id_converter_chapters_1035.py (new) | chunker, validators, glossary join, batch per-chapter output, no-chapter path unchanged | R5, R6, R10 |

Frontend (`src/`)
| File | Change | Req |
|---|---|---|
| components/Mithril/services/firestore/types.ts | `ChapterFile`; `chapters`, `analyzedChapterIds`, `analyzedUploadType`, `convertedChapters` on doc + update input | D6, D12 |
| components/Mithril/services/firestore/idConverter.ts | write/clear the new fields | D6 |
| components/Mithril/services/s3/types.ts | `getIdConverterChapterKey(p, fileId)` | D1 |
| app/api/mithril/s3/text/route.ts | `textType: "id-converter-chapter"` + `fileId` | D1 |
| app/api/id-converter/orchestrator/submit/route.ts | forward `chapterSources` → `chapter_sources` | D2 |
| components/Mithril/IdConverter/hooks/useIdConverterOrchestrator.ts | submit calls take optional `chapterSources` instead of fixed `sourceKey` | D2 |
| components/Mithril/IdConverter/chapterRows.ts (new) | pure: row reducer (add, remove, fill, multi-drop natural sort, reorder), `chapterAnalysisState` (fresh / reorder-only / stale, D7 + D12), legacy row (D11), size total (D13) | R2, R3, R4, R7, R9 |
| components/Mithril/IdConverter/ChapterList.tsx (new) | rows UI with framer-motion `Reorder` (pattern: `VideoTimeline/TimelineTrack.tsx`), per-row upload, multi-drop, total, 작품분석 button | R1–R4 |
| components/Mithril/IdConverter.tsx | render ChapterList in chapter mode; 작품분석 submit; chapter branch of `syncConversionOutputs` (D9); stale → `setNextStageBlockedReason`; confirms D8/D15; mode switch D12; staged quickstart D14; batch recovery + `handleBatchJobStarted` resubmit/clear with chapters | R4, R5, R7, D12, D14, D15 |
| components/Mithril/IdConverter/ProcessingView.tsx | manual fallback submits `chapterSources` in chapter mode; chunk total from job | D3 |
| components/Mithril/loaders/storyParts.ts (new) | `loadStoryParts(projectId, skipped, storySplitterResult)`: `storySplits.parts` else `[chapter.content]` | R8, D10 |
| StoryAdaptation/index.tsx, Rc3Script/index.tsx, StoryboardGenerator.tsx, WebnovelStoryboardGenerator.tsx | replace the `isStageSkipped(2)` → `getChapter` branch with `loadStoryParts` | R8 |
| components/Mithril/services/firestore/downstream.ts (new) | `hasDownstreamOutput(p)`: any `storyAdaptation` part doc or any `rc3Runs` doc (limit 1) — no such check exists today | D8 |
| public/translations.csv + src/lib/i18n/translations.generated.ts | button, row actions, stale notice, downstream confirm, size message, novel replace confirm | R1 |
| tests: chapterRows.test.ts, storyParts.test.ts, IdConverter sync test (new / extended) | see Proof | |

## Order of work
Each step committable, tree green. `npx tsc --noEmit` after every frontend step; `pytest` after every backend step.

Backend (deploy before any frontend step that sends `chapterSources`)
1. Contract: `ChapterSource`, `chapter_sources` on both requests + job doc, validators (R10). Done when: validator tests pass, existing id_converter tests unchanged and green.
2. `create_chapter_chunks` (R5, D3). Done when: test shows each chapter's chunks == `create_chunks(chapter)`, global indexes 0..n-1, no chunk spans chapters; `test_id_converter_chunks.py` untouched and green.
3. S3 key helper + `set_converted_text(converted_chapters)` + job create stores list (D5). Done when: unit tests show list written, and `DELETE_FIELD` when absent.
4. Handler: glossary joins chapters in order; chain forwards list; batch chunks per chapter, writes per-chapter objects + `convertedChapters` (R5, R6). Mock pattern from `test_id_converter_s3_895.py`. Done when: test with 3 chapters gives 3 per-chapter objects in order, joined `converted.txt` unchanged in shape; no-chapter job byte-identical (R10).
5. Route pass-through + log. Done when: route test submits `chapter_sources` and job doc holds it.

Frontend
6. Types, `idConverter.ts` fields, chapter S3 key, `/api/mithril/s3/text` chapter type (D1, D6). Done when: tsc clean.
7. Proxy + hook `chapterSources`; ProcessingView fallback (D2, D3). Done when: tsc clean; novel submit payload unchanged (hook test or manual payload check).
8. `chapterRows.ts` pure logic (R2, R3, R4, R7, R9). Done when: `chapterRows.test.ts` covers add/remove/fill, multi-drop natural order (`2` before `10`), reorder, fresh/reorder-only/stale, mode mismatch, legacy row, 300k cap.
9. `loadStoryParts` + swap the four readers (R8, D10). Done when: `storyParts.test.ts` (parts present / chapter fallback / not skipped) passes; four files compile; old single-chapter project still shows 1 part.
10. `hasDownstreamOutput` (D8). Done when: unit test with mocked Firestore.
11. Chapter branch of `syncConversionOutputs` + stale gate (R5, R7, D9). Done when: test shows parts written in `chapters` order from `convertedChapters`, `chapter/data` = join; reorder-only rewrites without a job; stale blocks Next.
12. `ChapterList.tsx` + IdConverter wiring: per-row upload, 작품분석, size guard, confirms, mode switch, staged quickstart, novel replace confirm, recovery resubmit (R1–R4, R7, D12, D14, D15). Done when: tsc + lint exit 0; manual run on `npm run dev` shows rows, drag, +/−, multi-drop.
13. i18n keys (ko + en), `npm run i18n:generate`, `npm run i18n:generate -- --check` (R1). Done when: check exits 0, no `mithril/no-raw-hangul` hits.
14. Sandbox verification (all R), RC3 only (decided 2026-11-19: RC3 is the main workflow; A readers covered by `storyParts.test.ts`). Done when: Proof sandbox list passes. **Done 2026-11-19.**

## Risks
| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: step 4, batch handler** | Every conversion in every project runs through it | Chapter path only when `chapter_sources` set; existing tests must pass unchanged; R10 test asserts no-chapter output identical |
| Step 11/12 in `IdConverter.tsx` (~1700 lines, many effects) | Destructive `syncConversionOutputs` can wipe real splits; recovery can resubmit wrong source | Logic lives in pure `chapterRows.ts` (tested); component only wires; keep `destructive` rules; recovery path explicitly reads `chapters` |
| Reorder after downstream exists | Story Adaptation parts + RC3 runs keyed by part index | D8 confirm; not remapped (accepted in spec) |
| Firestore 1 MiB on `storySplits/data` + `chapter/data` | Inline text | 300k-char cap (D13) |
| Mode switch hides stale result | Other mode's glossary passes as current | `analyzedUploadType` mismatch = stale, Next blocked (D12) |
| Frontend deployed before backend | `chapter_sources` rejected by old validator | Deploy backend first; frontend steps 7+ ship after |

## Rejected alternatives
- **One joined `source.txt` + char offsets:** JS UTF-16 vs Python code-point lengths must match; one emoji breaks it.
- **TS mirror of `create_chapter_chunks`:** frontend never chunks a `chapter_sources` job; a mirror is code with no caller.
- **Cut parts from the joined converted text by marker:** tag-only LLM output may drop or move a marker.
- **Incremental glossary per chapter:** out of scope (all chapters uploaded up front).
- **Re-analyze automatically on every row change:** ~50 s/chunk; PD presses 작품분석.

## Proof
- R1: manual on dev + sandbox (both cards visible, rows render); i18n check.
- R2, R3: `chapterRows.test.ts` (multi-drop natural order, reorder).
- R4: `chapterRows.test.ts` (enable rules, 300k cap); manual — upload does not create a job.
- R5: backend `test_id_converter_chapters_1035.py`; frontend sync test; sandbox — `storySplits.parts.length == 3`, no `story_splitter` job in `job_queue` for the project.
- R6: backend test (one glossary call over join); sandbox — same `C_` ID in parts 1 and 3.
- R7: `chapterRows.test.ts` + `downstream` test; sandbox — remove a row after analysis blocks Next.
- R8: `storyParts.test.ts`; sandbox — RC3 stage 40 part picker shows 3 parts in row order.
- R9: `chapterRows.test.ts` legacy row; sandbox — open an old single-chapter and an old novel project, run one stage.
- R10: backend no-chapter test; existing `test_id_converter_*` unchanged.
- All: `npm run test`, `npm run lint` (report exit code), `npx tsc --noEmit`, `pytest mithril-backend/tests -k id_converter`.
- Sandbox only; no prod data, no paid probes beyond the sandbox conversion runs (RC3 project, 3 short chapters).

## Out of scope
Incremental glossary extend; cliffhangers per chapter; Full Novel split changes; RC3 prompts;
formats other than .txt/.json; image/video pipelines; guided ingest and legacy `UploadManager`
(stay single-file); remapping downstream results after a reorder.
