# Spec: Keep an RC3 sheet's earlier images and let the PD go back to one

- **Issue:** #1020 (RC3 test lane, epic #979; sibling #1019)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-11-13

Sandbox only, behind the RC3 kill-switch (`isRc3Enabled`). Additive: a sheet drawn once, and
every prop and background doc written before this ships, loads and behaves as today. No new
image calls, no prompt change, no new job type, **no backend change**.

---

## 1. Summary

Each row on the sheets step (stage 41) gets a collapsed "earlier sheets" list, like the
storyboard step's `StoryboardFrameHistory` (#1019). Each entry shows the image and when it was
drawn; **Use this sheet** makes it the current sheet again. Every write happens on the page,
in a Firestore transaction, because the page already owns these writes for RC3: the backend
writes only the Prop Designer job doc, and the page lands it on the prop.

Two new top-level fields on both prop and background docs carry the history: `sheetDraw` (the
record of the current image) and `sheetHistory` (earlier ones). Pipeline A pages never read or
write them.

What the code showed:

1. **The page writes every sheet.** Character/item: the job completes, and the page writes
   `designSheetImageRef` + `designSheetPrompt` (`updatePropDesignSheetImage`), then
   `sheetDrawnAt` in a second write (`useRc3Sheets.ts:553-555`). Background: the page uploads,
   then calls `updateBackgroundAngleImage` (medium angle) and `updateBackgroundReferenceData`
   (`:493-508`). Neither keeps the image it replaces.
2. **The doc's prompt fields are not the image's once the PD edits after a draw.**
   `savePrompt` writes `designSheetPrompt` / the medium angle `prompt` with no draw
   (`:300-324`). So at redraw time the doc prompt can be text no image was drawn from. A record
   of the image has to be taken when it lands, not when it is replaced. (Same lesson as #1019
   §1.2.)
3. **The description can change while a character/item draw runs.** The description box is
   disabled only when there is no doc (`SheetEditArea.tsx:40`, `:73`); prompt and references
   are disabled while busy (`:128`, `:154`, `:178`). So at job completion the description may
   no longer be the one the draw started from.
4. **The direction's staleness is inequality, not order.** `direction_sheets_current`
   (`rc3_direction.py:216`) and `isRc3DirectionSheetsCurrent` (`rc3Runs.ts:253`) mark a sheet
   changed when `description` or the draw stamp differs. Any new stamp makes the direction stale.
5. **A completed job lands only if it is newer than the stamp.** `shouldApplyCompletion`
   (`sheetJobs.ts:40`) needs `completed_at > sheetDrawnAt`, and only for the newest job per prop
   (`latestJobByProp`). If a restore moved the stamp *back* to the entry's old `drawnAt`, the
   job that replaced it would land again on the next load and undo the restore.
6. **Pipeline A rebuilds the medium angle entry from known fields.**
   `updateBackgroundAngleImage` (`bgSheet.ts:280-292`) writes a fresh angle object, keeping
   only `promptBasis`, `promptSourceKo` (if the prompt is unchanged) and `sheetDrawnAt`. Any
   history stored on the angle would be lost on an A redraw; top-level fields survive (the
   transaction merges).
7. **Background images go to one fixed key.** `/api/mithril/s3/image` builds
   `getBackgroundImageKey(projectId, bgId, angle)` (`route.ts:121`, `types.ts:186`). Pipeline A's
   delete (`route.ts:464`) deletes that key only.
8. **Submit returns the job id.** `/api/prop-design/orchestrator/submit` returns `jobId`
   (`route.ts:212`), so the page can tie what it knew at submit to the job that completes.
9. **Rows load once, with no subscription** (`useRc3Sheets.ts:145-184`); writes patch the local
   row (`patchRow`). Another tab's change is seen only on reload.

---

## 2. Decisions

Intent decisions D1–D6 carry over. These are new.

| # | Decision | Why |
|---|---|---|
| S1 | **Two new top-level fields on prop and background docs: `sheetDraw` (record of the current image) and `sheetHistory` (earlier records).** Same entry shape for all three kinds (§4). Not on the medium angle entry. | §1.2: the record must be taken when an image lands. §1.6: an A redraw would drop anything on the angle entry. One shape lets one list component and one set of helpers serve all kinds. |
| S2 | **The outgoing image on a redraw or restore is `sheetDraw` when it still describes the current image, else a D6 snapshot.** "Still describes" = `sheetDraw.imageRef` equals the doc's current image (prop `designSheetImageRef`, background medium angle `imageRef`). The D6 snapshot takes the current image and the doc's prompt fields and `description`, with `drawnAt: null` and `references: []`. No current image → nothing is appended. | A `sheetDraw` that does not match means an A page or a pre-ship draw replaced it. The doc's image is then what is on screen, so that is what D6 keeps. The stale `sheetDraw` is dropped, which matches the intent (an A redraw loses the image it replaces). |
| S3 | **Character/item draws record what the draw started from on the prop: `sheetDrawPending = {jobId, description, references}`**, written right after submit returns `jobId`. On completion, `sheetDraw` takes `description` and `references` from it when `jobId` matches the job, else the row's values at that moment. It is cleared when the job lands. | §1.3: the description can change mid-draw; D5's warning compares the description the image was drawn from. §1.8 makes the match exact. The fallback covers a job that finishes before the pending write lands (it takes 30 s or more, so this is rare). Prompt fields come from the job (`submittedPrompt`) and the doc; they cannot change mid-draw (§1.3). |
| S4 | **Every RC3 draw lands in one transaction per kind.** New writers `applyPropSheetDraw` and `applyBackgroundSheetDraw` (§5.1) read the doc, append the outgoing record (S2), set the new image, its fields, `sheetDrawnAt` and `sheetDraw`, and for props clear `sheetDrawPending`. They replace the two-write sequences in §1.1. The prop writer re-checks `shouldApplyCompletion` against the fresh doc and does nothing when it fails. | One transaction means a crash or a second tab cannot leave an image with no record, or append the same image twice. The re-check makes a replay from another tab a no-op. |
| S5 | **A restore is a swap in one transaction.** New writers `restorePropSheet` and `restoreBackgroundSheet` set the current image and prompt fields (`prompt`, `promptSourceKo`, `promptBasis`) from the entry, set `sheetDraw` to the entry, remove the entry from `sheetHistory` and append the outgoing record (S2). `description` and the row's `referenceImageRefs` are not touched (D4, D5). A background restore also sets the medium angle `sheetDrawnAt` and top-level `referenceImageRef` to the restored image (D5). A prop restore writes `pushedToAssets: true` and `identitySheetSource: "local"` as a draw does (`updatePropDesignSheetImage`). | Intent D2/D5. The swap keeps the outgoing image restorable. Matching the draw's field set means downstream readers can't tell a restore from a redraw. |
| S6 | **The restore stamp is newer than anything already on the sheet.** `sheetDrawnAt = max(Date.now(), current sheetDrawnAt + 1, newest job's completed_at + 1)`; the last term is props only. `sheetDraw.drawnAt` keeps the entry's own time. | §1.4: any change makes the direction stale (intent outcome). §1.5: an older stamp would let the replaced job land again and undo the restore. |
| S7 | **A restore is refused while the row is busy or changed underneath.** Disabled while the row is `generating`, while a restore is saving, and with no `docId`. The writer refuses with `sheet_changed` when the doc's current image is not the `baseImageRef` the PD saw, and with `entry_not_found` when no entry has the `imageRef`. On either refusal the hook reloads the rows. Like a draw, the restore first waits for pending edits (`pendingRef`). | §1.9: rows do not subscribe, so a second tab can move the sheet. Refusing to restore while a job runs means no job can complete between the restore and its stamp (S6). |
| S8 | **Backgrounds get a new S3 key per RC3 draw: `.../backgrounds/{bgId}/{angle}_{drawId}.webp`**, with `drawId = nanoid(10)`. `UploadImageRequest` gains an optional `drawId`; with it, the route uses the new key helper, and without it, the fixed key as today. Only `useRc3Sheets` passes it. | §1.7 and the intent constraint. Pipeline A callers stay byte-identical. A side effect: the sandbox CloudFront, which ignores `?t=`, stops serving the old background image after an RC3 redraw. |
| S9 | **The list shows earlier entries newest first by `drawnAt`; entries with `drawnAt: null` (D6) go last, labelled "drawn before history was kept".** Entries without `imageRef` are left out. | Swaps reorder the array; `drawnAt` does not move. D6 entries are always older than any recorded draw. |
| S10 | **The D5 warning appears in two places**: on an entry whose `description` differs from the row's current description ("drawn from older text"), and on the current image while `sheetDraw.description` differs from the row's description. A D6 entry compares too (it has a description). Both use a trimmed comparison, as the direction does. | Intent D5: before and after restoring. The current-image warning disappears on the next draw. |

---

## 3. Requirements

- R1. A row with at least one `sheetHistory` entry that has an `imageRef` shows a collapsed
  "earlier sheets (n)" control under the sheet image. A row with none shows nothing new.
- R2. Opened, it lists each entry, newest first (S9), with image and drawn time (or the D6
  label), plus the S10 warning where it applies.
- R3. Each entry has **Use this sheet**, disabled per S7. On success the row shows the
  restored image and prompt without a reload. On failure it shows a localized error by code
  and reloads the rows.
- R4. After a restore, a direction built from the earlier sheet shows as stale (sheet changed),
  as after a redraw. The next direction pins the restored image (`assetSources.imageRef`) and
  its stamp.
- R5. A redraw after a restore puts the restored image back into history with its own
  `drawnAt`, so it can be restored again.
- R6. A sheet drawn before this ships and redrawn once after it shows one earlier entry (D6).
- R7. Prop and background docs from before this ships load unchanged. PropDesigner and
  BgSheetGenerator behave byte-identically (no new reads, writes or keys).
- R8. A replayed job (reload, second tab) never appends a second history entry for the same
  image.

---

## 4. Data

Entry shape, `Rc3SheetDraw`, the same for all three kinds:

| Field | Type | Notes |
|---|---|---|
| `imageRef` | `string` | the sheet image URL |
| `prompt` | `string \| null` | prompt sent (prop: `submittedPrompt(job)`; background: the text actually used, after the person strip) |
| `promptSourceKo` | `string \| null` | #1000 / #803 Korean source of `prompt` |
| `promptBasis` | `string \| null` | #1000 D3, the description an edited prompt was written against; null = default prompt |
| `drawnAt` | `number \| null` | epoch ms the image landed; null for D6 entries |
| `references` | `string[]` | PD reference uploads sent with the draw (character/item); always `[]` for backgrounds and D6 entries |
| `description` | `string \| null` | description the draw started from (S3); null only if unknown |

Prop doc `projects/{p}/props/{id}`:

| Field | Change |
|---|---|
| `sheetDraw` | **new**, `Rc3SheetDraw \| null` |
| `sheetHistory` | **new**, `Rc3SheetDraw[]` |
| `sheetDrawPending` | **new**, `{jobId: string, description: string, references: string[]} \| null` (S3) |
| `designSheetImageRef`, `designSheetPrompt`, `designSheetPromptSourceKo`, `designSheetPromptBasis`, `sheetDrawnAt`, `pushedToAssets`, `identitySheetSource` | written by a restore (S5); unchanged meaning |

Background doc `projects/{p}/backgrounds/{id}`:

| Field | Change |
|---|---|
| `sheetDraw`, `sheetHistory` | **new**, top level (S1) |
| `angles[medium]` `imageRef`, `prompt`, `promptSourceKo`, `promptBasis`, `sheetDrawnAt` | written by an RC3 draw (as today) and a restore |
| `referenceImageRef` | written by an RC3 draw (as today) and a restore (S5) |

TS: `PropDocument` and `BackgroundDocument` gain the optional fields. `Rc3SheetRow` gains
`currentDraw: Rc3SheetDraw | null` (`sheetDraw` when it matches the row image, else null) and
`history: Rc3SheetDraw[]` (the S9 list), filled in `buildRc3SheetRows`. No migration.

---

## 5. Design

### 5.1 Frontend data

- `src/components/Mithril/services/firestore/rc3Sheets.ts` (**new**): the four transactions,
  `applyPropSheetDraw`, `applyBackgroundSheetDraw`, `restorePropSheet` and
  `restoreBackgroundSheet`, plus `markPropSheetDrawPending`. Kept out of `propDesigner.ts` and
  `bgSheet.ts` so pipeline A modules are unchanged. The background writers rebuild the medium
  angle the same way `updateBackgroundAngleImage` does, so the other angles stay as they are.
  The restore writers throw a typed `Rc3SheetRestoreError` with `code`
  (`sheet_changed` | `entry_not_found`).
- `src/components/Mithril/Rc3Script/utils/sheetHistory.ts` (**new**, pure): `outgoingDraw(kind,
  doc)` (S2), `historyList(doc)` (S9), `restoreStamp(...)` (S6), `restorePatch(kind, doc, entry,
  stamp)` (S5 field set, or an error code). The transactions call these, so every rule can be
  tested without Firestore.
- `services/firestore/types.ts`: `Rc3SheetDraw`, the new optional fields.
- `Rc3Script/utils/sheets.ts`: `currentDraw` and `history` on rows.
- `services/s3/types.ts`: `getBackgroundDrawImageKey(projectId, bgId, angle, drawId)`.
  `services/s3/images.ts`: `uploadBackgroundImage(..., mimeType, drawId?)`.
  `src/app/api/mithril/s3/image/route.ts`: the `background` case uses the new key when
  `drawId` is present (S8).

### 5.2 Hook and UI

- `Rc3Script/hooks/useRc3Sheets.ts`:
  - `submitSheetJob` reads `jobId` from the response and calls `markPropSheetDrawPending`
    (S3). A failure here is logged, not shown: the draw itself went through.
  - The completion effect calls `applyPropSheetDraw` instead of the two writes. The stale
    comment at `:554` is replaced (D1).
  - `drawBackground` passes a `drawId` to the upload and calls `applyBackgroundSheetDraw`
    instead of the two writes.
  - New `restore(row, entry)`: waits for `pendingRef`, computes the stamp (S6, using the newest
    job for the prop from `jobs`), calls the restore writer, patches the row (image, prompt
    fields, `sheetDrawnAt`, `currentDraw`, `history`). It exposes `restoring` (row key | null)
    and `restoreError` (`{rowKey, code}`). On `sheet_changed` / `entry_not_found` it calls
    `refresh()`.
- `Rc3Script/components/SheetHistory.tsx` (**new**): R1–R3 and the S10 entry warning. Its
  layout follows `StoryboardFrameHistory`.
- `Rc3Script/steps/Rc3SheetsStep.tsx`: renders `SheetHistory` under the row image, and the
  S10 current-image warning next to the image.
- `public/translations.csv` (KO first) + `npm run i18n:generate`: list title with `{n}`,
  **Use this sheet**, the D6 label, the "drawn from older text" warning on an entry and on the
  current image, and one message per error code plus a generic one.

### 5.3 Not changed

Backend (handler, routes, `rc3_direction.py`), the Prop Designer job, PropDesigner and
BgSheetGenerator pages, `propDesigner.ts` / `bgSheet.ts` writers, prompts, credits.

---

## 6. Tests

Vitest:
- `sheetHistory`: `outgoingDraw` with a matching `sheetDraw`, a mismatched one (A redraw), none
  with an image (D6 snapshot, `drawnAt: null`), none and no image (nothing). `historyList`
  order and null-last. `restoreStamp` for each `max` term, including a client clock behind the
  newest job's `completed_at`. `restorePatch` for each kind: field set, description untouched,
  background `referenceImageRef`, `entry_not_found`, `sheet_changed`.
- `rc3Sheets` transactions (mocked `runTransaction`, as `characterMasters` tests do): a draw
  appends exactly one entry; a replayed completion is a no-op (R8); a restore swaps and keeps
  the array length; the background writers leave other angles unchanged.
- `sheets.ts`: `currentDraw` null when `sheetDraw` does not match; `history` passthrough; docs
  without the fields give `null` / `[]` (R7).
- `useRc3Sheets`: submit writes the pending record with the returned `jobId`; completion uses the
  pending description, or the row's value when the `jobId` differs; a background draw uploads
  with a `drawId`; a restore waits for pending edits, is refused while `generating`, and reloads
  on a refusal.
- `SheetHistory`: hidden with no entries; order and labels; the S10 warning; disabled states;
  error text per code.
- S3 route: `background` with `drawId` builds the per-draw key; without it, the fixed key
  (A unchanged).
- Direction staleness: a restored stamp makes `isRc3DirectionSheetsCurrent` false (existing
  test gains this case).

`npm run lint` (exit code), `npm run test`, `npm run i18n:generate -- --check`. No backend
tests change.

---

## 7. Risks and proof

| Risk | Mitigation / proof |
|---|---|
| A restore stamp from a client clock running ahead silently drops a later job (S6). | Restore is refused while a job runs (S7), so only a job submitted *after* the restore is at risk, and only if the clock is ahead by more than the job's duration (30 s or more). Accepted; noted here. |
| A D6 entry's prompt is a later edit, not the text the image was drawn from (§1.2). | Unavoidable for images drawn before this ships: the doc keeps no record. The entry is labelled "drawn before history was kept". Restoring it puts back the image the PD saw and the prompt that was in the box. |
| An A page re-saves a whole background or prop doc and drops the new fields. | The A writers merge (`set(..., {merge: true})` / `updateDoc`). An A delete removes everything, as today. Out of scope (intent). |
| The direction uses a background's *first* angle image, but RC3 draws and restores only `medium` (`_first_angle_image`, `rc3_direction.py:26`). | Not changed here. RC3-made backgrounds have only `medium`. A background with an earlier A angle already has this mismatch today. Noted for a later issue. |
| History grows without bound. | A sheet is redrawn a handful of times; entries are small. Out of scope (intent). |
| Proof | Sandbox run (intent Measurement): one character, one item and one background, each drawn once before this ships and twice after. Each shows two earlier entries (one D6). Restore one of each, and the direction shows sheets changed. Run the direction: its `assetSources.imageRef` is the restored image. Reload: the restores hold (no job re-lands). |

---

## 8. Out of scope

As in the intent: pipeline A pages and writers, backfill from S3 or old jobs, RC3 frames
(#1019), clip draws, deleting old files. Also: the first-angle mismatch above, cost per entry
(sheet draws are not on the credits ledger yet, #1014), and a subscription for sheet rows.

## 9. Open questions

None.
