# Plan: The RC3 script, direction and storyboard say which version is the approved one

Source: intent/1104-rc3-approved-revision-is-not-shown/intent.md, spec.md
Issue: #1104
Status: draft
Date: 2026-12-10

## Context

The script, direction and storyboard frames show who approved them but not which version. After an edit or a
redraw they say only "an earlier version", and the run list and direction buttons can't tell "approved earlier"
from "never approved".

The spec (D1–D17) derives a version number on the page: "v{n}" per script run and direction from the edit log,
grouped by save, and "Image {n}" per frame by draw time. A pure helper does the numbering and refuses to number
anything the data can't back. The screens name the approved version, the approver, the time and the current version,
and the two lists get a muted mark for "approved earlier".

Frontend only. No backend, data or approval-rule change.

## Files that change (frontend only; backend none)

| File | Change | Req |
|------|--------|-----|
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | 12 new keys from spec §4; 7 renamed for D18 | R17, R18 |
| `src/components/Mithril/services/firestore/types.ts` | `'keep'` added to `Rc3DirectionEdit.kind` (D17) | — |
| `src/components/Mithril/Rc3Script/utils/revision.ts` (new) + `.test.ts` (new) | `docVersions`, `versionOfDigest`, `frameImages`, `drawOfKey`, and two small view helpers (step 3) | R1–R7 |
| `src/components/Mithril/Rc3Script/components/RunDetail.tsx` | "v{n}" by the pill in both layouts; approved and approved-earlier lines | R8–R10 |
| `src/components/Mithril/Rc3Script/components/DirectionSection.tsx` | "v{n}" and the lines in the readiness card; marks on the version buttons | R11, R15 |
| `src/components/Mithril/Rc3Script/components/StoryboardSection.tsx` | Frame card lines | R12, R13 |
| `src/components/Mithril/Rc3Script/components/StoryboardFrameHistory.tsx` | "Image {n}" on each row; "Approved" on the approved row | R12 |
| `src/components/Mithril/Rc3Script/index.tsx` | Muted check and hint in the run list | R14 |
| `RunDetail.test.tsx`, `RunDetail.workspace.test.tsx`, `DirectionSection.test.tsx`, `StoryboardSection.test.tsx`, `StoryboardFrameHistory.test.tsx` | New cases; old assertions on replaced lines updated | R8–R16 |

The approval rules in `rc3Runs.ts` (`isRc3ScriptApproved`, `isRc3DirectionApproved`, `isRc3FrameApproved` and the
`…ApprovedEarlier` helpers), the pickers in `useRc3Upstream.ts` and the storyboard tabs are not changed (R16).

## Order of work

Each step leaves the tree green. After each step run `npx tsc --noEmit` and the touched tests. On local Node 26,
run vitest with `NODE_OPTIONS=--no-experimental-webstorage`.

1. **i18n** (R17). Add the 12 keys from spec §4. Run `npm run i18n:generate`.
   Done when: `npm run i18n:check` and `npm run i18n:generate -- --check` pass.

2. **Type** (D17). Add `'keep'` to `Rc3DirectionEdit.kind` (`types.ts:3223`). The backend writes it from
   `keep_shot` (`rc3_direction.py:893`, `rc3_direction_jobs.py:371-374`).
   Check first: `grep -rn "Rc3DirectionEdit\b" src` for a `switch` on `kind` that would need a case. Add one only if
   tsc asks for it, with no change in what it renders.
   Done when: tsc is green.

3. **Helper, pure** (R1–R7). New `utils/revision.ts`. No Firestore imports except the `Timestamp` type, no React.

   ```ts
   export interface DocVersion { n: number; digest: string; at: Date | null } // v1: at null ("before any time")
   export function docVersions(currentDigest: string | null | undefined,
                               edits: ReadonlyArray<{ baseDigest: string; newDigest: string; at: Timestamp | null }> | undefined)
     : DocVersion[] | null;
   export function versionOfDigest(versions: DocVersion[], digest: string, approvedAt: Timestamp | null | undefined,
                                   counts: boolean): DocVersion | null;
   export interface FrameImage { n: number; imageKey: string }
   export function frameImages(frame: Pick<Rc3Frame, 'imageKey' | 'drawnAt' | 'history'>): FrameImage[] | null;
   export function drawOfKey(images: FrameImage[] | null, key: string | null | undefined): number | null;
   ```

   - `docVersions` (D2–D4): no `currentDigest` → `null`. No edits → `[{ n: 1, digest: currentDigest, at: null }]`.
     Otherwise walk the log, grouping consecutive records with equal `baseDigest`, `newDigest` and `at` (compare
     `at` by millis; two `null`s are equal). Skip a group whose `newDigest === baseDigest`. Each other group must
     start from the last version's digest, else `null`; it adds `{ n: last.n + 1, digest: newDigest, at }`.
     At the end, the last digest must equal `currentDigest`, else `null`.
   - `versionOfDigest` (D5): `counts` → the last version (the caller passes `isRc3ScriptApproved(run)` /
     `isRc3DirectionApproved(direction)`). Else, no `approvedAt` → `null`. Otherwise, among versions with that
     digest, take those with `at === null && n === 1` or `at <= approvedAt`; if a candidate other than v1 has
     `at: null`, return `null`; return the highest `n`, or `null` when there is none.
   - `frameImages` (D6): the current image (when `imageKey`) plus every `history` entry, whether or not it has an
     `imageUrl`. `null` when any has `drawnAt: null`, or two share an `imageKey`. Sort by `drawnAt` (ISO strings
     compare as text, as `rc3FrameDraws` does), oldest first, number from 1.
   - `drawOfKey`: the `n` of `key`, `null` when `images` or `key` is missing or not found.

   Two thin view helpers, in the same file, keep the three screens alike:
   - `approvalLabels(versions, approval digest, approvedAt, counts)` → `{ approved: number | null; current: number | null }`.
   - `frameApprovalLabels(frame, counts)` → `{ approved: number | null; current: number | null; sameImage: boolean }`.

   Done when: `revision.test.ts` covers R1–R7 one case each, plus: `at` equal to `approvedAt` (included), an approval
   at v1, then edit, reset to v1's text, edit again, so it doesn't count (v1, not v3), and an empty `history` (Image 1 only).

4. **Script** (R8–R10). In `RunDetail.tsx`, compute once, above both layouts:
   `const versions = docVersions(run.views?.scriptDigest, run.edits)` and the labels from step 3.
   - Next to `statusPill` (`RunDetail.tsx:427` workspace, `:597` stacked): `rc3_version_tag` in muted mono, only when
     `current` is set (`data-testid="script-version"`).
   - `approvedLine` (`:273-284`): with `approved` set, `rc3_version_approved_by`; else today's key.
   - The `approvedEarlier` block (`:307-310`): with both numbers, `rc3_version_approved_earlier` then
     `rc3_script_approve_to_use` (`data-testid="script-approved-earlier"`). Else today's
     `rc3_script_edit_approve_again`, then `rc3_script_approved_by` in `text-ink-muted`.
   Reuse `approvedAtLabel` for `{time}`.
   Existing tests: in `RunDetail.test.tsx`, assertions on `rc3_script_edit_approve_again` where the fixture's log
   links up change to the new key. Fixtures with no `edits` and a moved digest have a broken chain (D4) and keep the
   old text, which is the R10 case.
   Done when: R8–R10 tests pass in both test files.

5. **Direction** (R11, R15). In `DirectionSection.tsx`:
   - The readiness card (`:409-419`): "v{n}" before the approval lines; the same three lines as step 4, with
     `rc3_direction_approved_by`, `rc3_direction_edit_approve_again` and `rc3_direction_approve_to_use`.
   - Version buttons (`:653-680`): after `#n`, a solid `CheckCircle` (`text-status-completed`) when
     `isRc3DirectionApproved`, or an outline one (`text-ink-subtle`) when `isRc3DirectionApprovedEarlier`, each with
     `role="img"`, an `aria-label` and a `title`. The solid one uses `rc3_version_tag` of the current version; the
     muted one uses `rc3_version_list_approved_earlier` (numbers) or `rc3_version_list_approved_earlier_plain`.
     The stale marks stay after them.
   Computing `docVersions` per button is cheap (500 records at most) and needs no memo.
   Done when: R11 and R15 tests pass in `DirectionSection.test.tsx`; `DirectionShotEditor.test.tsx` passes unchanged
   or with only the replaced-line assertions updated.

6. **Frame card and history** (R12, R13). In `StoryboardSection.tsx` (`:360-384`), from `frameApprovalLabels`:
   - approved: `rc3_image_approved_by` with `approved`; else today's key.
   - approved earlier, `sameImage` false, both numbers: `rc3_image_approved_earlier` then `rc3_image_approve_to_use`,
     in place of `rc3_storyboard_edit_approved_earlier`.
   - approved earlier, `sameImage` true: the approved line in `text-ink-muted` (with "Image {n}" when known), and
     today's `rc3_storyboard_edit_older_text` (already shown by `olderText`); `rc3_storyboard_edit_approved_earlier`
     is not shown for this case.
   - numbers missing: today's strings.
   In `StoryboardFrameHistory.tsx`, compute `frameImages(frame)` once; on each row put `rc3_image_tag` before the
   time when known, and `rc3_frame_history_approved` on the row whose key is `frame.approval?.imageKey` (solid
   `text-status-completed` when `isRc3FrameApproved`, else `text-ink-subtle`). The component already receives the
   frame and storyboard; pass `approved` from `StoryboardSection` as a new optional prop rather than re-reading
   asset sources there.
   Done when: R12 and R13 pass; `StoryboardFrameHistory.test.tsx` passes with its existing cases unchanged.

7. **Run list** (R14). In `Rc3Script/index.tsx` (`:539-544`): keep the solid check; add the outline check with
   `title` and `aria-label` from `rc3_version_list_approved_earlier` (numbers from step 3) or the plain key, when
   `isRc3ScriptApprovedEarlier(run)`. Keep the `ml-auto` rule the solid check uses.
   Done when: R14 passes (in `RunDetail.workspace.test.tsx` if the list is mounted there, else a new small test of
   the list item).

7a. **Drafts, not versions** (D18, R18, added 2026-12-10). Change the text of the 7 keys in spec §4 "Renamed". No
   code change: the components already read these keys. Run `npm run i18n:generate`.
   Done when: both i18n checks pass and the Rc3Script tests pass unchanged (they assert by key).

8. **Full checks and sandbox** (all). `npm run lint` (check the exit code, including `mithril/no-raw-hangul`),
   `npx tsc --noEmit`, `npm test`, both i18n checks. Then the walk below.
   Done when: all pass and the walk matches the spec's sandbox check.

## Sandbox walk

`npm run dev:sandbox`. No Firestore writes. The candidates come from the intent's open items (read-only query, not yet
run): a run and a direction whose approval digest differs from the current one, and a frame whose approval key
differs from its image.

1. The run edited after approval: the pill shows "v{n}"; the panel names the approved version, approver, time and
   current version; the run list shows the muted check with the hint.
2. An approved run never edited: "v1" and "v1 approved by …"; the solid check.
3. The direction edited after approval: the same on the readiness card; its button has the muted check.
4. The redrawn frame: the card names both images; "Earlier images" numbers every row and marks the approved one.
5. If a candidate has a broken log: no numbers, today's sentence and the muted "Approved by …" line. Note it for the
   issue.

## Proof

- Helper: `revision.test.ts` (R1–R7 and step 3's extra cases).
- Screens: the tests named in steps 4–7 (R8–R15).
- Unchanged behaviour: the existing suites for the five components, `rc3Runs` approval tests and the upstream
  pickers pass (R16).
- Strings and lint: step 8 (R17).

## Risks

- **Clock order.** D5 compares edit `at` with `approvedAt`; both come from the backend clock (spec fact 7). An
  approval written by an older page, before audit P0.3, uses a server timestamp. A tie or a few milliseconds of skew
  can only pick between two versions with the same digest, which have the same text, so the label may be off by
  one save but never names different text. Accepted.
- **Old frame entries without `drawnAt`.** Those frames show no numbers (D6). The sandbox check tells how common
  that is; if common, a follow-up can number from the newest known draw instead.
- **`StoryboardFrameHistory` prop.** Adding `approved` is optional, so its existing test mounts don't change.
