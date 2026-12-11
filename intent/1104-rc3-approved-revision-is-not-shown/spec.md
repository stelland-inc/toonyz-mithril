# Spec: The RC3 script, direction and storyboard say which version is the approved one

- **Issue:** #1104
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Isakh
- **Status:** draft
- **Date:** 2026-12-10

Frontend only: the Script step (stage 40) and its Direction and Storyboard sections, both layouts. No change to the
backend, the data model, the approval rules, the prompts or the `app/prompts/rc3` package. Behind the existing RC3
switches (`RC3_ENABLED`, `NEXT_PUBLIC_RC3_ENABLED`). Old docs are read as they are.

The intent's open decisions are settled with their recommendations (2026-12-10): versions are derived on the page
from the edit log (1), direction is included (2), a frame's version is "Image {n}" per shot (3), the script run list
and direction buttons get marks (4), keeping the approved version in use during an edit is out of scope (5), and so
is marking which approved run later steps use (6).

---

## 1. Summary

Every script run and direction shows its current version, "v{n}": v1 is what the model wrote, and each saved change
that changed the text adds one. Every frame image has a number per shot, "Image {n}", by draw time. The approval line
names the version it approved. When an earlier version is approved, the page names it, with the approver and time,
and the current version, instead of "an earlier version". The script run list and the direction buttons mark a
version whose approval stopped counting. When the data can't back a number, the page shows no number and keeps
today's sentence.

## 2. Facts (from code, 2026-12-10)

1. A script edit appends one record per changed field or reset, all stamped with the same `baseDigest`, `newDigest`
   and `at` (`firestore.py:6599-6613`; "a text+speaker save is two records", `types.ts:3133-3135`). A direction edit
   does the same, one record per changed field, `acting` entry or `asset_ids` (`firestore.py:6711-6721`,
   `types.ts:3219-3222`). So **one save is a group of records**, not one record.
2. A save may leave the digest where it was: a direction save of only `keep` records writes the records but not the
   direction or its digest (`firestore.py:6722-6734`). The frontend `Rc3DirectionEdit.kind` type does not list `keep`
   (`types.ts:3223`).
3. Resets are records too (`reset_beat`, `reset_all`, `reset_shot`). A reset to the model's text brings the model's
   digest back (`rc3_script.py:416` hashes the content). One digest can belong to several versions.
4. The log is never trimmed. Past 500 records the edit is refused (`firestore.py:6547`, `:6596-6597`; the same for
   directions, `:6705-6706`). The log is `ArrayUnion`, oldest first (`types.ts:4689-4690`).
5. Only the edit paths change a finished script or direction. The script is written by generation when the run is
   created and by `apply_script_edit`. Other run writers touch timeline overrides, voice acknowledgement, budget and
   status only (`rc3_world.py:162`, `rc3_voice_bible.py:253`, `firestore.py:3225`, `reaper.py:170`). The direction
   and `directionDigest` are written by generation (`rc3_direction_generation.py:1290-1299`) and
   `apply_direction_edit`; other writers set status, errors and the gate copy (`rc3_direction_jobs.py:184`, `:247`,
   `reaper.py:172`).
6. An approval can only pin the digest that was current when it was given (`rc3_workflow.py:160-168`, `:200`). So on
   a doc whose log is complete, the approved digest is always in the chain: the first `baseDigest` or some
   `newDigest`.
7. Approvals carry `approvedAt` (`types.ts:3126-3131`, `:3202-3207`, `:3830-3837`). Server approvals stamp it with
   the backend clock (`rc3_workflow.py:148-157`), as edits stamp `at` (fact 1). Edit `at` may be `null` in the type.
8. Script approved: `approval.scriptDigest === views.scriptDigest` (`rc3Runs.ts:102-106`); approved earlier: an
   approval that doesn't match (`:112-114`). Direction: the same on `directionDigest` (`:611-622`).
9. Frame approved: the approval's `imageKey` is the frame's and the image was drawn from the current text
   (`rc3Runs.ts:907-919`). The page's `approvedEarlier` is "has an approval, not approved, status done"
   (`StoryboardSection.tsx:211`). It covers two cases: the image was redrawn (keys differ), or the same image is no
   longer current for its text (`olderText`, `:210`).
10. A redraw pushes the old image onto `history` (`rc3_frame_generation.py:760-762`). A restore swaps a history entry
    with the current image and keeps `drawnAt` (`rc3Runs.ts:854`, `firestore.py:7096`). `drawnAt` is an ISO string or
    `null`. `rc3FrameDraws` drops entries without `imageUrl` (`rc3Runs.ts:857-883`).
11. Where approvals are shown today:
    - script: `rc3_script_approved_by` (`RunDetail.tsx:273-284`), `rc3_script_edit_approve_again` (`:307-310`);
    - direction: `rc3_direction_approved_by` and `rc3_direction_edit_approve_again` in the readiness card
      (`DirectionSection.tsx:409-419`);
    - frame: `rc3_storyboard_frame_approved_by`, `rc3_storyboard_edit_older_text` and
      `rc3_storyboard_edit_approved_earlier` (`StoryboardSection.tsx:360-384`);
    - frame history: `rc3_frame_history_current` on the current row (`StoryboardFrameHistory.tsx:72`);
    - run list: a solid check while `isRc3ScriptApproved` (`Rc3Script/index.tsx:539-544`);
    - direction buttons: `#n` with a status dot and stale marks, no approval mark (`DirectionSection.tsx:653-680`).
12. Elsewhere RC3 shows versions as "v{version}" (`rc3_voice_bible_approved`) and "version {version}"
    (`rc3_s3rec_approved`).

## 3. Decisions

| # | Decision | Chosen | Why |
|---|---|---|---|
| D1 | Where the rule lives | New pure module `Rc3Script/utils/revision.ts` with `docVersions`, `versionOfDigest` and `frameImages`, `drawOfKey`. No Firestore, no React. Unit-tested on its own. | Intent: a display-only helper the final-approval draft reuses. |
| D2 | Saves | `docVersions(currentDigest, edits)` groups the log into saves: consecutive records with the same `baseDigest`, `newDigest` and `at`. A save whose `newDigest` equals its `baseDigest` is not a version. | Facts 1, 2. Counting records would turn one save into several versions. |
| D3 | Numbering | v1 is the first record's `baseDigest`, or `currentDigest` when there is no log. Each save that changes the digest adds the next number, with its `newDigest` and `at`. Numbers are never reused, even when a reset brings an old digest back. | Intent decision 1. The log is append-only and never trimmed (fact 4), so numbers are stable. |
| D4 | Trust check | `docVersions` returns `null`, and the page shows no numbers for the doc, when: a save's `baseDigest` isn't the previous version's digest (ignoring digest-neutral saves), the last version's digest isn't `currentDigest`, or `currentDigest` is missing. | Intent constraint: never show a number the data can't back. Fact 5 says this shouldn't happen on current data; old docs may differ. |
| D5 | The approved version | `versionOfDigest(versions, digest, approvedAt)`: when the approval counts (fact 8), it is the current version. Otherwise it is the newest version with that digest whose `at` is at or before `approvedAt`; v1 counts as before any time. `null` when there is none, when a candidate's `at` is `null`, or `approvedAt` is missing. | Fact 3: one digest can be several versions; the time picks the one the PD saw. A counting approval names the version on screen because its text is identical. |
| D6 | Frame images | `frameImages(frame)` numbers the current image and every `history` entry, with or without `imageUrl`, by `drawnAt`, oldest first: Image 1 is the first draw. Returns `null` when any of them has `drawnAt: null` or two share a key. `drawOfKey(images, key)` gives the number of one key, `null` when absent. | Intent decision 3. Restore keeps `drawnAt` (fact 10), so numbers stay put. Entries without a URL are still draws, so they keep their place. All-or-nothing per frame, so no number is a guess. |
| D7 | Script and direction, approved | The approval line reads "v{n} approved by {name} · {time}" (`rc3_version_approved_by`). Without a number, today's `rc3_script_approved_by` / `rc3_direction_approved_by`. | Intent outcome. |
| D8 | Script and direction, approved earlier | Replaces `rc3_script_edit_approve_again` / `rc3_direction_edit_approve_again` with two lines: "Approved version: v{approved} ({name}, {time}). This is v{current}, edited after approval." (`rc3_version_approved_earlier`), then the step sentence (D9). When either number is missing: today's sentence, plus "Approved by {name} · {time}" in muted text. | Intent problem 2: the approver and time are hidden today. The fallback still adds them, since they don't depend on numbers. |
| D9 | What "approved earlier" means for later steps | Script: "Approve it to use this run in Direction, Storyboard and Video." (`rc3_script_approve_to_use`). Direction: "Approve it to use this direction for the storyboard." (`rc3_direction_approve_to_use`). | Intent problem 5: today's line doesn't say that later steps drop the run. |
| D10 | Current version | "v{n}" (`rc3_version_tag`) next to the status pill in `RunDetail` (both layouts), and next to the readiness card's heading in the direction detail. Not shown when `docVersions` is `null`. | Intent outcome. |
| D11 | Frame card | Approved: "Image {n} approved by {name} · {time}" (`rc3_image_approved_by`). Redrawn after approval (keys differ): "Approved image: Image {approved} ({name}, {time}). This is Image {current}, drawn after approval." (`rc3_image_approved_earlier`), then today's "Redraw and approve again" is replaced by "Approve it to use it in the storyboard." (`rc3_image_approve_to_use`). Same image, older text (keys equal): the approved line in muted text with "Image {n}", and today's `rc3_storyboard_edit_older_text` stays. Missing numbers: today's strings. | Fact 9: two different cases behind one flag. |
| D12 | Earlier images | Each row shows "Image {n}" (`rc3_image_tag`) before its time. The row whose key is the approval's `imageKey` gets "Approved" (`rc3_frame_history_approved`), solid when the approval counts, muted otherwise. When the approved image isn't in the list (no URL), nothing is marked and the card's line says which image it was. | Intent outcome; problem 3. |
| D13 | Run list | A run with an approval that stopped counting gets a muted outline check (`CheckCircle`, `text-ink-subtle`) with the hint "v{approved} approved, edited since (now v{current})" (`rc3_version_list_approved_earlier`), or `rc3_version_list_approved_earlier_plain` ("An earlier version was approved") without numbers. The solid check stays for approved. | Intent decision 4, problem 4. |
| D14 | Direction buttons | The same two marks after `#n`: solid check when approved, muted outline check with the same hint when approved earlier. Existing stale marks stay, after them. | Intent decision 4: buttons have no approval mark today. |
| D15 | Storyboard tabs | Unchanged. | Intent decision 4. |
| D16 | Strings for the final approval | `rc3_version_tag` ("v{n}") and `rc3_image_tag` ("Image {n}") are the labels `intent/1105-rc3-episode-has-no-final-approval` reuses. `versionOfDigest` and `drawOfKey` are exported for it. | Intent "Used by the final approval". |
| D17 | Direction edit type | Add `'keep'` to `Rc3DirectionEdit.kind`. | Fact 2: the data has it; the helper doesn't depend on the kind, but the type should be honest. |
| D18 | One word per meaning: "draft" and "version" | The lists of script runs, directions and storyboards are **drafts** (초안 / "Drafts"), not "versions": each entry is a new doc, made by generation. "Version" (`v{n}`) is kept for a saved edit inside one draft (D3). The list headings and the two lines that call a run a version change (§4, renamed). The video list (`rc3_video_list`) stays "Versions": its entries are takes of one clip. | Added 2026-12-10 after the sandbox walk prep: the list read "버전" while the pill read "v2", so "버전 #3 · v2" looked like a contradiction. The intent already calls a new run or direction a new draft. "초안 / Draft" also names an unapproved state on Voice Bible profiles and rooms; here it names a doc in a list, and a draft can be approved. |

## 4. New and changed strings

KO is a draft for the PD to check. KO avoids a particle right after `{n}` (intent constraint).

| Key | KO | EN |
|---|---|---|
| `rc3_version_tag` | v{n} | v{n} |
| `rc3_image_tag` | 이미지 {n} | Image {n} |
| `rc3_version_approved_by` | v{n} 승인: {name} · {time} | v{n} approved by {name} · {time} |
| `rc3_version_approved_earlier` | 승인 버전: v{approved} ({name}, {time}). 지금 보는 것은 승인 뒤 수정한 v{current}입니다. | Approved version: v{approved} ({name}, {time}). This is v{current}, edited after approval. |
| `rc3_script_approve_to_use` | 이 버전을 승인해야 연출·스토리보드·영상 단계에서 이 대본을 쓸 수 있습니다. | Approve it to use this run in Direction, Storyboard and Video. |
| `rc3_direction_approve_to_use` | 이 버전을 승인해야 스토리보드에 이 연출을 쓸 수 있습니다. | Approve it to use this direction for the storyboard. |
| `rc3_image_approved_by` | 이미지 {n} 승인: {name} · {time} | Image {n} approved by {name} · {time} |
| `rc3_image_approved_earlier` | 승인 이미지: 이미지 {approved} ({name}, {time}). 지금 이미지는 승인 뒤 다시 그린 이미지 {current}입니다. | Approved image: Image {approved} ({name}, {time}). This is Image {current}, drawn after approval. |
| `rc3_image_approve_to_use` | 이 이미지를 승인해야 스토리보드에 쓸 수 있습니다. | Approve it to use it in the storyboard. |
| `rc3_frame_history_approved` | 승인됨 | Approved |
| `rc3_version_list_approved_earlier` | v{approved} 승인 후 수정됨 (지금 v{current}) | v{approved} approved, edited since (now v{current}) |
| `rc3_version_list_approved_earlier_plain` | 이전 버전이 승인됨 | An earlier version was approved |

Renamed (D18), same keys, new text:

| Key | KO before → after | EN before → after |
|---|---|---|
| `rc3_script_runs` | 버전 → 초안 | Versions → Drafts |
| `rc3_script_no_runs` | … 첫 버전을 만드세요. → … 첫 초안을 만드세요. | … make the first version. → … make the first draft. |
| `rc3_fidelity_no_dialogue` | 이 버전에는 대사가 없습니다 → 이 대본에는 대사가 없습니다 | This version has no dialogue → This script has no dialogue |
| `rc3_direction_title` | 연출 버전 → 연출 초안 | Direction versions → Direction drafts |
| `rc3_direction_list` | 버전 → 초안 | Versions → Drafts |
| `rc3_storyboard_title` | 스토리보드 버전 → 스토리보드 초안 | Storyboard versions → Storyboard drafts |
| `rc3_storyboard_list` | 버전 → 초안 | Versions → Drafts |
| `rc3_version_earlier` | 이전 버전 → 이전 초안 | Earlier versions → Earlier drafts |

Not renamed: `rc3_draft_*` ("Compared with the first version") compares the AI's first pass inside one generation,
not a list entry; `rc3_staging_stale` and `rc3_review_staging_stale_title` ("an earlier version of this direction")
mean an edit, which D18 keeps as "version".

Reused: `rc3_script_approved_by`, `rc3_direction_approved_by`, `rc3_storyboard_frame_approved_by` (fallback, and the
muted "Approved by" line), `rc3_script_edit_approve_again`, `rc3_direction_edit_approve_again`,
`rc3_storyboard_edit_approved_earlier`, `rc3_storyboard_edit_older_text` (fallback). No key is removed.

## 5. Requirements

Helper (`revision.test.ts`):
- R1. No log: one version, v1, with the current digest.
- R2. One save of two records (text and speaker): v2, not v3.
- R3. A direction save of only `keep` records (`newDigest === baseDigest`): no new version.
- R4. Edit, edit, reset all back to the model's text: v4, whose digest equals v1's.
- R5. The chain broken (a save's `baseDigest` isn't the previous digest), or the last digest isn't the current one:
  `null`.
- R6. `versionOfDigest`: an approval at v2 time, then two edits: v2. A counting approval after a reset to v1's text:
  the current version. An approval at v1, then an edit, a reset to v1's text and another edit (the approval doesn't
  count): v1, not v3. A digest not in the chain,
  a `null` `at` on a candidate, or no `approvedAt`: `null`.
- R7. `frameImages`: three draws, restored once: numbers by `drawnAt`, unchanged by the restore. A history entry
  without `imageUrl` keeps its number. One `drawnAt: null`: `null`.

Screens (component tests, both layouts where the screen has both):
- R8. A script edited twice after approval at v1: the pill shows "v3"; the panel shows `rc3_version_approved_earlier`
  with v1, the approver and time, v3, and `rc3_script_approve_to_use`; `rc3_script_edit_approve_again` is not shown.
- R9. An approved, never edited script: "v1" and `rc3_version_approved_by` with v1.
- R10. The same as R8 with a broken chain: no "v{n}" anywhere, `rc3_script_edit_approve_again` and the muted
  "Approved by" line.
- R11. Direction: R8 and R9 on the readiness card, with `rc3_direction_approve_to_use`.
- R12. Frame redrawn after approval (Image 2 approved, Image 3 current): `rc3_image_approved_earlier` with 2 and 3,
  `rc3_image_approve_to_use`; in "Earlier images" the Image 2 row is marked `rc3_frame_history_approved`, muted.
- R13. Frame approved, then its text changed (same key): the muted approved line with the image number and
  `rc3_storyboard_edit_older_text`; no `rc3_image_approved_earlier`.
- R14. Run list: an approved run has the solid check; a run approved earlier has the muted check with the hint naming
  both versions; a never-approved run has neither.
- R15. Direction buttons: the same three cases as R14, with the stale marks unchanged.
- R16. Unchanged: what counts as approved (`isRc3ScriptApproved`, `isRc3DirectionApproved`, `isRc3FrameApproved`),
  later steps' pickers, storyboard tabs, and every existing test except assertions on the replaced lines.
- R18. The script run list heading, the direction and storyboard list headings and their `aria-label`s read
  "초안" / "Drafts" (D18), and so does the direction list's dropdown of older entries ("이전 초안" / "Earlier
  drafts"); no list heading of the script, direction or storyboard says "version".
- R17. Every new key has non-empty KO and EN; `npm run i18n:check` and `npm run i18n:generate -- --check` pass; no
  Korean literals in components (`mithril/no-raw-hangul`); new UI uses `src/ui` tokens and `cn`.

Sandbox check, walked in [sandbox-demo.md](sandbox-demo.md): one run edited after approval, one direction edited
after approval, one frame redrawn after approval each show the approved version, the approver, the time and the
current version. The audit of 2026-12-10 found no script or direction approved earlier on sandbox, so the walk makes
those two cases in a test project with one edit each and undoes it (not "no Firestore writes", as first planned).

## 6. Out of scope

As in the intent. Also:
- Numbers on the storyboard or the video plan (D15).
- Showing the approved text or a diff.
- Any backend `revision` field (intent decision 1, alternative A).
