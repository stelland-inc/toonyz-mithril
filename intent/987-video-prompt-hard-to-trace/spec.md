# Spec: One video prompt assembler, and every video job says where its prompt came from

- **Issue:** #987
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-10-30

Ship in child issues, one at a time, in the order in [§10](#10-delivery-plan-child-issues-one-at-a-time).

---

## 1. Summary

What the code showed:

1. **Two assemblers, and the one that is sent is TS.** The backend builds `video_prompt_a-d`
   (`core/direction_analysis.py:64`) and writes them to the storyboard clip
   (`services/firestore.py:4227`). The trailer stage never uses them. It re-assembles from the clip's
   `directionAnalysis` with `assembleSeedanceVariantPrompt` (`WebnovelTrailer/utils/effectivePrompt.ts:31`).
   `attachDirectionAnalysis` re-reads that doc from the storyboard on every load (`storyboardImport.ts:11`).
2. **The beat format agrees on both sides. The legacy format doesn't.** Python legacy:
   `Action:` + `Camera:`, conditional `Lighting:`, `Avoid:`, or `Shot N:` lines for multi-shot.
   TS legacy: `Action:` / `Camera:` / `Setting:` / `Style & Mood:` (or `Style & Mood:` /
   `Dynamic Description:` / `Static Description:`), `Audio:` for dialogue.
3. **The Python text has readers, just not Seedance.** The storyboard clip's `videoPrompt*` is read by:
   - the Direction Analysis stage panel and CSV export (`DirectionAnalysisTable.tsx:76`, `DirectionAnalysis/index.tsx:144`)
   - the editable Storyboard tab (#931, `StoryboardViewerPopup.tsx:166-172`)
   - the image generator's context lines (`WebnovelTrailerImageGenerator/index.tsx:385`)
   - prop detection (`PropDesigner/index.tsx:895`)
   - the dataset transform (`datasets/transform.ts:95`)
   - `final_shot.py`, in-process, for legacy clips (`core/final_shot.py:64`)

   So for a legacy clip, the Direction Analysis panel shows a prompt that is not the one sent.
4. **Multi-shot text never reaches Seedance.** `shots_a-d` are not stored on the Direction Analysis
   doc, and the TS assembler has no multi-shot branch. A multi-shot clip is sent as TS legacy.
   `MULTI_SHOT_CLIPS_ENABLED` is off by default, so this is latent.
5. **The job already stores the text and the clip, but not the source.** `prompt` keeps the
   client text (`firestore.py:244`). `resolved_prompt` holds the text after `{ID}` binding
   (`job.py:221`). `origin_*` and `origin_variant` locate the clip (`WebnovelTrailer/index.tsx:3030-3035`).
   Nothing says whether the text came from Direction Analysis (and which format and prompt
   version), a manual edit, a CSV import, or a provider fallback, or which style line was added.
6. **`direction_beats.py` is inside the `direction_analysis_video` content hash**
   (`prompts/direction_analysis.py:1072`). Editing that file needs a version bump.

The design in one line: **one Python assembler that takes the stored Direction Analysis doc and
produces today's TS output. Store its result on the doc, have the trailer read it, and stamp a
`prompt_source` on every video job.**

---

## 2. Sources and policies applied

| Asked for | What exists | Applied as |
|---|---|---|
| Same text before and after | Intent outcome | Parity fixtures: Python output must equal the TS output byte for byte before TS is deleted (§9) |
| Prompt management | `guides/prompt-management.md`; `direction_beats.py` in the hash | `direction_beats.py` is not edited. No prompt text changes, so no version bump |
| Feature gates | New gates default OFF | No gate: the sent text is proven identical and the new fields are additive (C3) |
| Backend handler pattern | Pure logic in `app/core/` | New `app/core/video_prompt.py`, pure, no I/O |
| Old data | Intent: old clips keep rendering | Backfill plus a read fallback until the backfill has run in prod |

---

## 3. Requirements

### Functional

| ID | Requirement | Check |
|---|---|---|
| FR1 | `assemble_video_prompts(da_doc) -> {format, A, B, C, D}` takes the camelCase Direction Analysis doc as stored and returns the text TS produces today for that doc, per variant. `format` is `beat` or `legacy`. | Parity fixtures |
| FR2 | The Direction Analysis handler writes FR1's result to `directionAnalysis.videoPrompts` and stamps `directionAnalysis.videoPromptVersion` (the `direction_analysis_video` version) and `directionAnalysis.jobId`. | Unit test on the built doc |
| FR3 | The storyboard clip's `videoPrompt` / `videoPromptA-D` get FR1's text, so every existing reader sees what is sent. | Unit test |
| FR4 | `finalShot` is unchanged for every clip. Its legacy branch keeps today's input text, built inside `final_shot.py`, not from the video prompt. | Fixture test: same `finalShot` before and after |
| FR5 | The trailer's Direction Analysis branch reads `frame.directionAnalysis.videoPrompts[variant]`. Overrides keep winning (#959). | Unit test on `getEffectivePromptValue` |
| FR6 | Every trailer video submit sends `promptSource` and the backend stores it as `prompt_source` on the job doc (§5.3). | Proxy test; job model test |
| FR7 | A frame override records where it came from: `manual` when the director edits, `csv` on CSV import. An override with no record reads as `override_unknown`. | Unit tests |
| FR8 | A backfill script fills `videoPrompts` / `videoPromptVersion` on existing Direction Analysis docs from FR1. Dry run by default; writes only missing fields. | Script test; sandbox run |
| FR9 | After FR8 has run in prod, the TS assembler is deleted and the anime-bg caller (`VideoGeneratorOrchestrator.tsx:563`) reads `videoPrompts` too. | `tsc`; grep |

### Non-functional

| ID | Requirement |
|---|---|
| NFR1 | No LLM call is added or changed. `direction_analysis_video` keeps its text and its version (`v7`). |
| NFR2 | The text Seedance gets is byte-identical for every clip, before and after. |
| NFR3 | No saved trailer frame, storyboard or video is rewritten, apart from the additive backfill fields. |
| NFR4 | Image-to-video, video-to-video and the I2V video prompt (`i2v_video_prompt`) are untouched. |

---

## 4. Current state (verified in code)

| Area | Fact | Where |
|---|---|---|
| Model output → doc | camelCase doc, beats or legacy fields | `core/direction_analysis.py:96-149` |
| Python beat prompt | `build_beat_prompt` | `core/direction_beats.py:153` |
| Python legacy prompt | `_build_video_prompt`, never sent | `core/direction_analysis.py:41` |
| Storyboard write | `directionAnalysis` + `videoPrompt*` | `services/firestore.py:4227-4255` |
| finalShot | Parses `video_prompt_a` on legacy clips | `core/final_shot.py:56-118` (gate `DIRECTION_FINAL_SHOT_ENABLED`) |
| Trailer pick | override → TS assembler → provider field → `veoPrompt` | `WebnovelTrailer/utils/effectivePrompt.ts:19` |
| TS assembler | beat + TS legacy, no multi-shot | `VideoGenerator/utils/assembleSeedancePrompt.ts` |
| Prefix | style line + movement tokens, client-side | `WebnovelTrailer/index.tsx:2933-2942` |
| Submit | single path, `submitJob` | `WebnovelTrailer/index.tsx:3001` |
| Overrides | edit seeds the field (`beginPromptEdit`), CSV fills it (`applyMapping`) | `index.tsx:392`, `csvHelpers.ts:220` |
| Job doc | `prompt`, `resolved_prompt`, `origin_*`, `character_ref_format` | `models/job.py:102-221` |

---

## 5. Design

### 5.1 The one assembler

`app/core/video_prompt.py`, pure:

```python
def assemble_video_prompts(da: dict) -> dict:
    """{"format": "beat" | "legacy", "A": str, "B": str, "C": str, "D": str} from a stored
    camelCase Direction Analysis doc. The output is what the trailer sends today."""
```

- **Beat** (`da["beats"]` non-empty): calls `direction_beats.build_beat_prompt` with the doc's
  `staticDescription`, `beats`, `cameraMove`, `lightingNotes`, `styleMood`, `avoid` (or
  `ALWAYS_AVOID` when empty, as TS does), `beatTimestamps`, and `audioNotes` for dialogue only.
  The same text for all four variants.
- **Legacy**: a port of `assembleSeedanceVariantPrompt`, quirks included. The variant's
  `dynamicDescriptionX` is trimmed, falling back to the non-empty ones joined untrimmed. Parts are
  joined with one space. An empty `staticDescription` gives `Setting: `. Multi-shot clips land here
  (§1 item 4, Q1).
- Python's legacy `_build_video_prompt` is deleted, and so is the prompt-building half of
  `build_direction_analysis_result`. That function keeps building the doc. The handler then calls
  `assemble_video_prompts(doc)`.

Reading the stored doc rather than the raw model output is the point: the live path and the
backfill run the same function on the same input.

### 5.2 Where the result goes

```
directionAnalysis.videoPrompts        = {"format": "beat", "A": …, "B": …, "C": …, "D": …}
directionAnalysis.videoPromptVersion  = "v7"        # ACTIVE_DIRECTION_ANALYSIS_VIDEO_PROMPT.version
directionAnalysis.jobId               = "<DA job id>"
videoPrompt, videoPromptA-D           = the same text (existing readers)
```

- `videoPrompts` lives on the Direction Analysis doc, not only on the clip's `videoPromptA-D`.
  The #931 Storyboard tab edits the clip fields. If the trailer read those, Storyboard-tab edits
  would start reaching Seedance, which is a behavior change this issue does not make (C4).
- The per-part write is `set(merge=True)`, so the full `videoPrompts` map is always written.
- `final_shot.py` gets a private `_legacy_shot_text(doc, shots_a)` that rebuilds today's input
  (`Shot N: …, camera …` / `Action: … Camera: …` / `Dynamic Description: …`, with `Lighting`/
  `Avoid` as today). It's parser input, not a prompt, and it keeps FR4 exact.

**Trailer** (`effectivePrompt.ts`):

```ts
const variantPrompt = frame[getVariantPromptField(variant)]?.trim();
if (variantPrompt) return variantPrompt;
const daPrompt = frame.directionAnalysis?.videoPrompts?.[variant];
if (daPrompt) return daPrompt;
if (frame.directionAnalysis) return assembleSeedanceVariantPrompt(frame.directionAnalysis, variant); // removed in child 3
…provider field / veoPrompt as today
```

### 5.3 `prompt_source` on the job

The client sets it next to `prompt` at submit. It's stored as-is on the job doc and the worker
never reads it.

```python
class PromptSource(BaseModel):
    kind: Literal["direction_analysis", "manual", "csv", "override_unknown", "provider_field", "storyboard_fallback"]
    format: Literal["beat", "legacy"] | None = None     # kind == direction_analysis
    da_prompt_version: str | None = None                # from directionAnalysis.videoPromptVersion
    da_job_id: str | None = None                        # from directionAnalysis.jobId
    translated_from_ko: bool = False                    # manual edit committed in Korean (#803)
    visual_style_id: str | None = None                  # selectedVisualStyleId, when set
    project_style: bool = False                         # project style line added instead
    movement_style_id: str | None = None                # selectedStyleId, when it added tokens
```

- `kind` follows the branch `getEffectivePromptValue` took. `getEffectivePromptSource` returns
  `{text, source}` and `getEffectivePromptValue` becomes a wrapper around it, so the two can't
  disagree.
- Frame overrides get `videoPromptOriginA-D: "manual" | "csv"`. It's set where the field is
  written: `onUpdatePrompt` for `videoPromptX` writes `manual`, `applyMapping` writes `csv`, and
  it's persisted with the frame like the prompt fields.
- A doc without `videoPromptVersion` (before backfill) reports `da_prompt_version: null`.

Tracing a render becomes one read of the job: `resolved_prompt ?? prompt` for the text,
`prompt_source` for where it came from, and `origin_*` for the clip.

### 5.4 Backfill

`mithril-backend/scripts/backfill_da_video_prompts.py`:
- Walks the per-part and flat storyboard clip paths.
- For each `directionAnalysis` without `videoPrompts`, writes `videoPrompts` from
  `assemble_video_prompts`. `videoPromptVersion` is left null, since the version that made an old
  doc is unknown.
- Does not touch `videoPrompt*` on the clip (#931 edits may live there) or anything else.
- Dry run by default, prints counts by format, `--apply` to write. Sandbox first, then prod.

---

## 6. Data changes

| Where | Change | Old data |
|---|---|---|
| Storyboard clip `directionAnalysis` | + `videoPrompts`, `videoPromptVersion`, `jobId` | Missing = TS fallback until child 3, then filled by backfill |
| Storyboard clip `videoPrompt*` | Legacy clips now hold the TS shape on the next Direction Analysis run | Saved values untouched |
| Trailer frame | + `videoPromptOriginA-D` | Missing = `override_unknown` when an override exists |
| Video job doc | + `prompt_source` (optional) | Missing = job made before this change |

## 7. Deploy order

1. Backend (child 1): the assembler, doc fields, `prompt_source` on the model. It's additive: the
   frontend ignores the new fields.
2. Frontend (child 2): read `videoPrompts` with the TS fallback, send `promptSource`, record
   override origins.
3. Backfill on sandbox, check, then prod. After that, delete the TS assembler (child 3).

## 8. Security

- `prompt_source` is client-written provenance, the same trust level as `prompt` and `origin_*`.
  It's for tracing, never for credits or gating, and the worker doesn't read it.
- The backfill runs with the backend service account, writes only the missing additive fields, and
  is dry run by default.

## 9. Testing

| Layer | Tests |
|---|---|
| Parity (gate for child 3) | A fixture set of Direction Analysis docs exported from sandbox (beat with and without timestamps, dialogue, legacy with and without `narrativeAction`, empty variant fields, multi-shot): a Vitest run writes the TS output to a golden JSON, and a pytest asserts `assemble_video_prompts` matches it byte for byte |
| Pure helpers | `assemble_video_prompts` per format; `_legacy_shot_text` reproduces today's `video_prompt_a`; `finalShot` unchanged on the fixtures |
| Handler | Built doc carries `videoPrompts`, version, job id; storyboard `videoPrompt*` equal `videoPrompts` |
| Frontend | `getEffectivePromptSource` per branch; override origin set on edit and CSV; `promptSource` reaches the proxy body |
| Backend model | `prompt_source` round-trips through `JobSubmitRequest` → `JobDocument` |
| Backfill | Dry run writes nothing; apply writes only missing fields; idempotent |
| Guards | `pytest`, prompt lockfile guard (must stay green with no relock), `npx tsc --noEmit`, `npm run test`, `npm run lint` exit code |

## 10. Delivery plan (child issues, one at a time)

1. **One assembler (backend).** §5.1, §5.2 backend half, `_legacy_shot_text`, parity fixtures,
   `PromptSource` on the job model. Sandbox check: rerun Direction Analysis on a few clips and
   compare the storyboard `videoPromptA` with what the trailer shows for them.
2. **Trailer reads it and stamps the source (frontend + proxy).** §5.2 trailer half, §5.3. Sandbox
   check: render one beat clip, one legacy clip and one edited clip, and read `prompt_source` on each job.
3. **Backfill and delete the TS assembler.** §5.4 on sandbox, then prod. Then FR9.

---

## 11. Concerns and policy conflicts

**C1. Legacy clips' storyboard text changes.** The next Direction Analysis run writes the TS shape into
`videoPrompt*` for legacy clips. Visible effects:
- The Direction Analysis panel and the Storyboard tab show `Setting:` / `Style & Mood:` and no
  `Avoid:`, `Lighting:` or `Shot N:` lines.
- The image generator's "Video Prompt:" context and prop detection read that text too.

This is the intended direction (shown = sent). It affects legacy clips only; beat clips are
identical.

**C2. Multi-shot text was never sent and still won't be (Q1).** Keeping the TS shape means the
`Shot 1 / Shot 2` lines disappear from the storyboard clip too. In practice "three formats" are
two: beat and legacy. Accepted (Q1); the fix is #988.

**C3. No feature gate.** The new-gates-default-OFF policy is for behavior changes. The sent text is
proven identical (§9), and the rest is additive provenance. A gate would keep both assemblers alive,
which is the drift this issue removes. Accepted without a gate (Q3).

**C4. Storyboard-tab (#931) video prompt edits still don't reach Seedance.** True today, and
unchanged here. PD can edit a field that has no effect on the render. Filed as #989.

**C5. `prompt_source` is client-written.** A client bug can mislabel it. It's tracing only, and the
parity and branch tests cover the labeler.

---

## 12. Open questions

| # | Question | Who |
|---|---|---|
| Q1 | ~~Multi-shot clips: accept the TS shape and file the bug separately?~~ Yes, 2026-10-30. Filed as #988. | Rafi |
| Q2 | ~~Backfill in prod, or keep the TS fallback forever?~~ Backfill, 2026-10-30: a permanent fallback keeps two assemblers, which is the drift this removes. Additive, idempotent, dry run first, sandbox then prod. | Rafi |
| Q3 | ~~Ship without a gate (C3)?~~ Yes, 2026-10-30. | Rafi |
| Q4 | ~~File #931's "edits don't reach the render" (C4) as its own issue?~~ Filed as #989, 2026-10-30. | Rafi |

All answered 2026-10-30. Next step: `plan.md`, then child 1.
