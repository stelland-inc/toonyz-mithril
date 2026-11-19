# Spec: Single Chapter upload takes only one file

- **Issue:** #1035
- **Intent:** [intent.md](intent.md) (2026-11-19)
- **Author:** Rafi Ramadhan
- **Status:** accepted
- **Date:** 2026-11-19

Stage `id-converter` only, plus the four readers of "Stage 2 skipped". No new job type, no new
gate, no prompt change. The glossary and batch jobs gain an optional ordered chapter list; without
it they behave exactly as today. Applies to every text-to-video type, RC3 included.

---

## 1. Summary

- **Full Novel** is unchanged except for a confirm before a new upload replaces an existing file.
- **Single Chapter** shows rows (file, filename, ↕ drag cue, + / −). Uploading only stores the
  file. **작품분석** runs one glossary over all filled rows joined in row order, then converts each
  chapter separately, so no chunk spans two chapters.
- The result is one story part per chapter, in row order, written to `storySplits`. The Story
  Splitter never runs.
- Readers that today read `chapter/data` as one part when Stage 2 is skipped (Story Adaptation,
  RC3 stage 40, both storyboard generators) read the `storySplits` parts instead.

What the code showed:

1. **One source object per project.** The upload goes to a fixed key,
   `mithril/<p>/id-converter/source.txt` (`getIdConverterTextKey`), and both jobs read it through
   `source_key` (#895). The hook always sends that key (`useIdConverterOrchestrator.ts:98,130`).
2. **The glossary job chains the batch.** `process_glossary_analysis` makes one Gemini call over
   the whole source (`id_converter_generation.py:240`), then `_chain_batch_conversion` (line 428)
   creates the batch job with the same `source_key`. The batch re-downloads and re-chunks with
   `create_chunks` (line 887).
3. **Output is one joined object.** The batch uploads `<job>/converted.txt`, the chunks joined
   with `"\n\n"` (line 1231), and points the doc at it (`set_converted_text`). Per-chunk outputs
   already exist as `<job>/chunk-NNNN.txt`.
4. **Chapter mode is decided by one flag.** `isStageSkipped(2)` is `uploadType === 'chapter'`
   (`MithrilContext.tsx:715`). Story Adaptation (`StoryAdaptation/index.tsx:232`), RC3 stage 40
   (`Rc3Script/index.tsx:59`), `StoryboardGenerator.tsx:296` and
   `WebnovelStoryboardGenerator.tsx:232` then read `getChapter().content` as a single part.
5. **Chapter mode already writes storySplits.** `syncConversionOutputs` writes one part with the
   converted text (`IdConverter.tsx:1034`). `storySplits/data` and `chapter/data` hold text inline
   in Firestore (1 MiB doc limit).
6. **The TS chunker only runs on the manual fallback.** `createChunks` is used by
   `ProcessingView` (to show chunks before a manual submit) and by guided ingest (always novel).
   The backend chunks every `source_key` job itself.
7. **Drag reorder already exists.** `framer-motion` `Reorder` is used in `TimelineTrack.tsx`.

## 2. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | Each chapter file is its own S3 object, `mithril/<p>/id-converter/chapters/<fileId>.txt`. `fileId` is a fresh nanoid per upload, so replacing a row's file never overwrites an object a running job reads. | Separate objects mean no character offsets, so JS UTF-16 lengths never have to match Python code points. A new key per upload gives the same guarantee `source.txt` gets from cancel-before-overwrite (#895). |
| D2 | Glossary and batch requests take an optional ordered `chapter_sources: [{id, key}]`. When present it replaces `source_key`. The glossary job joins the chapter texts with `"\n\n"` for its one Gemini call and passes the same list to the chained batch. | One glossary over everything, as the intent asks. The list is snapshotted at submit, so editing rows mid-run cannot change what the job reads. |
| D3 | New Python `create_chapter_chunks(texts)`: `create_chunks` on each chapter, `originalIndex` renumbered globally, each chunk tagged with its chapter index. `create_chunks` and the TS `createChunks` stay byte-identical and untouched, so the parity test holds. No TS mirror is needed (fact 6); `ProcessingView` shows the chapter-mode chunk total from the job, not from `createChunks`. | Chunk parity is about one text; per-chapter chunking is plain composition on the backend. |
| D4 | Context carries across a chapter boundary as today: chunk i still gets chunk i−1's last 1000 chars, and the #898 boundary check still runs. | Chapters are consecutive episodes of one story; carrying context keeps tags consistent and leaves the chunk loop unchanged. |
| D5 | The batch also writes `<job>/chapter-<id>.txt` per chapter (that chapter's chunks joined with `"\n\n"`) and stores `convertedChapters: [{id, key, url}]` on the idConverter doc next to the existing joined `converted.txt`. | Readers of the joined text (`loadConvertedText`, StorySplitter) keep working; parts come from per-chapter objects, never from cutting the joined text. |
| D6 | The idConverter doc gains `chapters: ChapterFile[]` (`{id, fileName, key, url, charCount}`, in row order) and `analyzedChapterIds: string[]`, the order `작품분석` last ran with. Empty rows are UI-only and never stored. Novel fields (`fileName`, `textFileUrl`) are separate, so switching mode loses nothing. | The stored list is the PD's ordered work; the snapshot is what staleness is measured against. |
| D7 | Staleness: if the set of ids in `chapters` differs from `analyzedChapterIds`, the result is **stale**: Next is blocked and 작품분석 is enabled again. If only the order differs, parts and `chapter/data` are rewritten in the new order with no job. | Add/remove changes the glossary input; reorder does not. |
| D8 | Once any stage after `id-converter` has output, a reorder, add or remove asks first: "later stages were built for the old episodes and may need to be redone." Reuses the existing downstream-output check if one exists, else checks `storySplits.parts` consumers (Story Adaptation part docs, `rc3Runs`). | Story Adaptation and RC3 runs are keyed by part index; reordering moves episodes under them. |
| D9 | Chapter-mode `syncConversionOutputs` writes `storySplits.parts` = one `{text, cliffhangers: []}` per chapter in `chapters` order (texts from `convertedChapters`), and `chapter/data.content` = those texts joined with `"\n\n"`. Same `destructive` rules as today. | `chapter/data` stays a valid whole-text record for anything reading it. |
| D10 | The four Stage-2-skipped readers (fact 4) load parts through one shared helper: `storySplits.parts` when present, else `[chapter.content]` (old projects). | One rule in one place instead of four copies. |
| D11 | Old chapter projects (no `chapters` field) show one row built from `fileName` / `textFileUrl`, counted as analyzed. Nothing is written until the PD changes the list; the first change copies that text to a `chapters/` object. | No migration; old projects load and run unchanged. |
| D12 | Mode switch: Novel → Chapter with a novel file and no rows makes that file row 1 (copied to a `chapters/` object). Chapter → Novel keeps the rows stored but hidden. The doc stores `analyzedUploadType`; a mismatch with the current mode marks the result stale and shows 작품분석 for the current mode's files. Missing `analyzedUploadType` = analyzed in the current mode (old projects). | The intent says a mode click never deletes; the result of the other mode must not pass as current. |
| D13 | Total size guard: 작품분석 is disabled above **300,000 characters** across filled rows, with a message naming the total. Default pending the PD's answer. | `storySplits/data` and `chapter/data` hold the text inline; Korean is ~3 bytes per character, so 300k ≈ 900 KB, under the 1 MiB doc limit. |
| D14 | Home / create-project quickstart with type Single Chapter: the staged text becomes row 1 and 작품분석 runs at once, as one upload does today. | The PD already pressed submit on the home page. |
| D15 | Full Novel: uploading over an existing file asks to confirm first. Everything else in novel mode is unchanged, including starting on upload. | Intent outcome. |

## 3. Requirements

| # | Requirement |
|---|---|
| R1 | Both type cards stay visible; Single Chapter shows rows with upload, filename, ↕ cue, + and −. |
| R2 | Dropping several files on the chapter area fills one row per file, in filename order (natural sort, so `2.txt` before `10.txt`). |
| R3 | Rows reorder by drag; the ↕ icon is a cue only. |
| R4 | Uploading a chapter file never starts a job; 작품분석 is enabled with at least one filled row, total ≤ 300k characters, and no job running. |
| R5 | After 작품분석, `storySplits` has one part per chapter in row order, and no `story_splitter` job exists. |
| R6 | A glossary ID used in chapter 1 and chapter 3 is the same ID. |
| R7 | Reorder rewrites parts with no job; add/remove marks stale; both ask first when downstream output exists. |
| R8 | Story Adaptation, RC3 stage 40 and both storyboard generators list one part per chapter. |
| R9 | Old projects, novel or chapter, load and run unchanged. |
| R10 | Requests without `chapter_sources` behave byte-identically to today. |

## 4. Data

- `projects/{p}/idConverter/data`: new `chapters`, `analyzedChapterIds`, `analyzedUploadType`,
  `convertedChapters`. All optional.
- S3: `mithril/<p>/id-converter/chapters/<fileId>.txt` (source), `<job>/chapter-<id>.txt`
  (converted). Both under the existing `id-converter/` prefix, so project clear covers them.
- Job docs: `chapter_sources` on glossary and batch jobs.
- `storySplits/data`, `chapter/data`: shapes unchanged.

## 5. Design

### 5.1 Backend

- `models/job.py`: `ChapterSource {id, key}`; `chapter_sources: list[ChapterSource] | None` on
  `IdConverterGlossaryJobSubmitRequest`, `IdConverterBatchJobSubmitRequest` and the job document.
  Validators accept exactly one of `original_text` / `source_key` / `chapter_sources` (glossary)
  and `chunks` / `source_key` / `chapter_sources` (batch).
- `services/s3.py`: `get_id_converter_chapter_converted_key(p, job, chapter_id)`.
- `id_converter_generation.py`: `_load_source_text` joins chapter texts when `chapter_sources`
  is set; `_chain_batch_conversion` passes the list on; `create_chapter_chunks`; the batch keeps
  each chunk's chapter index, writes per-chapter objects after the joined one, and calls
  `set_converted_text` with `convertedChapters`.
- `services/firestore.py`: `set_converted_text` takes optional `converted_chapters`, cleared
  (`DELETE_FIELD`) when absent so a novel run never shows an old chapter list.
- Route `id_converter_jobs.py`: passes the field through; logs the chapter count.

### 5.2 Frontend

- Types: `ChapterFile`, the new doc fields, and `UpdateIdConverterInput` support.
- S3: `getIdConverterChapterKey(p, fileId)`; `/api/mithril/s3/text` takes
  `textType: "id-converter-chapter"` + `fileId`.
- Proxy `/api/id-converter/orchestrator/submit` forwards `chapterSources`; the hook's two submit
  calls take optional `chapterSources` in place of the fixed `sourceKey`.
- `IdConverter/ChapterList.tsx` (new): rows, `Reorder.Group`, multi-file drop, size total, the
  작품분석 button, and the stale / downstream confirms. `IdConverter.tsx` renders it in chapter mode
  and keeps the current drop zone for novel mode.
- `syncConversionOutputs` per D9; staleness per D7 and D12 feeds the existing
  `setNextStageBlockedReason`.
- `loadStoryParts` helper (D10) in `loaders/`, used by the four readers.
- i18n keys: button, row actions, stale notice, downstream confirm, size message, novel replace
  confirm. Typed `t()`; `npm run i18n:generate`.

## 6. Tests

- Backend: `create_chapter_chunks` (chunk count per chapter, global indexes, no chunk spans two
  chapters, each chapter's chunks equal `create_chunks(chapter)`); validators; glossary joins in
  order; batch writes per-chapter objects and `convertedChapters`; no `chapter_sources` = old path
  (existing tests unchanged, `test_id_converter_chunks.py` parity untouched).
- Frontend: row reducer (add, remove, fill, multi-drop natural order, reorder); staleness rules
  D7/D12; `loadStoryParts` (parts, chapter fallback); `syncConversionOutputs` writes parts in row
  order.
- Sandbox: the intent's check on an A project and an RC3 project, plus an old single-chapter
  project and an old novel project.

## 7. Risks and proof

- **Glossary over a long join.** Several chapters can be longer than a typical novel upload.
  The 300k cap bounds it; the glossary call already takes full novels of this size.
- **Downstream keyed by part index.** D8 asks first; it does not remap Story Adaptation or RC3
  runs. A PD who reorders after building scenes must redo them.
- **Stale result passed on.** Next stays blocked while stale (D7, D12); proof is the reducer test
  plus the sandbox step that removes a row after analysis.
- **Orphan S3 objects** from replaced or removed rows: small text, under the cleared prefix.
  Accepted.

## 8. Out of scope

From the intent: incremental glossary extend, cliffhangers per chapter, Full Novel split
changes, RC3 prompts, other formats, image/video pipelines. Also: the guided ingest path (always
novel) and the legacy `UploadManager` stage keep single-file behavior.

## 9. Open questions

Carried from the intent, each with the default this spec uses until answered:
- Maximum number of chapters: no cap beyond the size guard.
- Size limit: 300k characters total (D13).
- Add/remove after analysis: manual 작품분석 (D7).
- Empty rows: skipped, never stored (D6).
- Filename editing: no; the row shows the uploaded file's name.
