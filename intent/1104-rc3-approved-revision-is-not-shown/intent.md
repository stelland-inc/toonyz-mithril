# Intent: The RC3 script, direction and storyboard don't say which version is the approved one

- **Author:** Rafi Isakh
- **Issue:** #1104
- **Type:** feature (UX)
- **Status:** draft
- **Date:** 2026-12-09

## Problem

The target product flow says: "Show the approved revision" on screen, and "direction changes require a new draft and
approval." The RC3 delivery notes say the same in their own words: a script approval leaves "승인 버전" (the approved
version), and an approval of an earlier hash stops counting once the script or direction changes
(`mithril-backend/app/prompts/rc3/README.md:107`, `:112`).

The second half already works. The first half doesn't, on three screens.

Character records, the Voice Bible and rooms show a version number next to their approval:

| Screen | What the PD sees | Source |
|---|---|---|
| Character record (Step 3) | "Approved (version {version})" | `rc3_s3rec_approved`, `Step3CharacterRecords.tsx:398` |
| Voice Bible | "Approved · v{version}" | `rc3_voice_bible_approved`, `VoiceBiblePanel.tsx:353` |
| Room review | "… active v{n} stays until you approve the change" | `rc3_bible_layout_outcome_pending`, `RoomReviewDecisions.tsx:274` |
| Sheet history | "Drawn from the approved character record (version {version})" | `rc3_sheets_history_from_record`, `SheetHistory.tsx:106` |

The script, the direction and the storyboard frames don't. They have no version number at all. What the PD sees:

1. **Approved, but no version.** An approved script reads "Approved by {name} · {time}" (`RunDetail.tsx:278`). The
   direction and each frame say the same (`DirectionSection.tsx:415`, `StoryboardSection.tsx:365`). Nothing says
   which version of the text or image that was.
2. **After an edit, the approval only says "earlier".** Editing an approved script or direction keeps the old
   approval on the doc, but it stops counting (the digest moved). The page then reads "You approved an earlier
   version. Approve the edited script again." (`rc3_script_edit_approve_again`, `RunDetail.tsx:307-310`) or "An
   earlier version was approved. Approve the edited direction again." (`rc3_direction_edit_approve_again`,
   `DirectionSection.tsx:410`). It doesn't say which version, who approved it, or when. The approval line with the
   name and time is hidden, because it shows only while the approval still counts (`RunDetail.tsx:273-274`).
3. **The storyboard has the same gap, per frame.** Redrawing an approved frame leaves "An earlier version was
   approved. Redraw and approve again." (`rc3_storyboard_edit_approved_earlier`, `StoryboardSection.tsx:381-383`).
   The approved image may still be in the frame's "Earlier images", but nothing there marks it
   (`StoryboardFrameHistory.tsx:62-104`).
4. **The lists don't help.** The script run list shows a check only while the approval counts (`index.tsx:539`).
   A run whose approval stopped counting looks the same as one that was never approved. Direction version buttons
   show no approval mark at all (`DirectionSection.tsx:653-680`), nor do storyboard tabs
   (`StoryboardSection.tsx:1121-1137`).
5. **What the earlier approval means for later steps isn't said.** Once the script is edited, the run drops out of
   the Direction, Storyboard and Video pickers until it is approved again (`useRc3Upstream.ts:107-112`,
   `isRc3ScriptApproved`). The page says "approve again" but not that later steps can't use this run until then.

Direction has a third string, `rc3_direction_approve_direction_changed` ("Not approved: the direction changed after
you opened it"). That one is a refused approval (`directionReading.ts:157-158`), a race, not this gap. It stays as is.

## What a "revision" is today

There is no revision number for the script, the direction or a frame. There are three different things:

- **Script and direction: a content digest, changed in place.** One run doc holds one script; one direction doc holds
  one direction. An edit overwrites `script` / `direction` and its digest on the same doc and appends records to
  `edits` (`firestore.py:6614-6620`, `:6722-6734`). The approval pins one digest (`rc3_workflow.py:148-157`). The
  digest is a hash of the content (`rc3_script.py:416`), so a reset to the model's text brings an old digest back.
- **A new draft is a new doc.** "Write script" makes a new run ("Part 1 · #3", `runLabel.ts:42-45`). A new direction
  is a new direction doc ("#2", `DirectionSection.tsx:670`). Each has its own approval. Approving one never touches
  another (`rc3_approvals.py:119-125` writes only the named run).
- **A frame: an image key.** A frame approval pins `imageKey` (`rc3Runs.ts:900-919`). Each redraw pushes the old image
  onto `history` (`rc3_frame_generation.py:760-762`).

So "which revision is approved" has no human-readable answer today. The run tag or direction number says which doc;
nothing says which version of that doc. This is the core design question (Open decision 1).

The data to answer it is already on the client: the `edits` log, oldest first, with `baseDigest`, `newDigest` and
`at` on every record (`types.ts:3137-3153`, `:3222-3238`, `:4689-4690`), and the frame's `history` with `drawnAt`
(`types.ts:3844-3850`, `:3929`). So a frontend-only design is possible.

## Evidence

From the code (verified 2026-12-09):
- The four strings in the Problem are the only places the script, direction and frame approvals are shown.
- An approved script or direction can be edited. Neither the routes nor the edit services check `approval`
  (`rc3_script_jobs.py:187-191`, `firestore.py:6576-6581`, `:6660-6665`).
- After an edit, `approval` stays on the doc with the old digest (`firestore.py:6580`: "it stops matching the new
  digest by itself").
- Nothing in the repo numbers script or direction versions.

Not checked (no Firestore reads for this draft; see Open items):
- how many runs and directions on sandbox carry an approval that no longer counts;
- whether each such approval's digest is found in the doc's `edits` log;
- how many frames carry an approval whose image is in `history`, or gone.

## Proposed outcome

On the script, direction and storyboard screens, the PD can tell at a glance which version is approved, and whether
it is the one on screen.

- Each script run and each direction has a version number: **v1** is what the model wrote, and each saved change
  adds one. The current number is shown next to the status pill.
- When the version on screen is approved: "v3 approved by {name} · {time}".
- When an earlier version is approved: "Approved version: v2 ({name}, {time}). This is v4, edited after approval.
  Approve it to use it in later steps." This replaces today's "approve again" line.
- Each frame image has a number per shot: **Image 1** is the first draw. The approved image is named on the card,
  and marked "Approved" in "Earlier images" when it is there.
- In the script run list and on direction version buttons, a version whose approval stopped counting gets a muted
  mark with a hint, so it no longer looks like it was never approved.

Outcomes:
- No screen says "an earlier version" without naming it, when the edit log can name it.
- Measurable, on sandbox with no Firestore edits: open one run whose script was edited after approval, one direction
  edited after approval, and one frame redrawn after approval (each to be found by the Open items check). Each names
  the approved version, the approver, the time and the current version.
- Where the log can't name it (Open items), the page falls back to today's sentence plus "Approved by {name} ·
  {time}". It never shows a wrong number.

## Affected users and systems

- Users: PD.
- Pipelines and project types: RC3 only, behind `RC3_ENABLED` / `NEXT_PUBLIC_RC3_ENABLED`. Text-to-video first;
  other project types get it when they adopt RC3.
- Stages: Script (40), Direction, Storyboard; workspace and stacked layouts.
- Frontend: `RunDetail.tsx`, `Rc3Script/index.tsx` (run list), `DirectionSection.tsx`, `StoryboardSection.tsx`,
  `StoryboardFrameHistory.tsx`, a new pure helper under `Rc3Script/utils/`, `public/translations.csv`.
- Backend: none (Open decision 1).
- Data: none. Old docs are read as they are.
- Prompts: none.

## Constraints

- Never show a number the data can't back. If the log doesn't reach the approved digest, say "an earlier version"
  as today.
- Numbers are stable: a new edit or draw never renumbers an older one.
- Approval rules don't change: what counts as approved stays `isRc3ScriptApproved`, `isRc3DirectionApproved` and
  `isRc3FrameApproved` (`rc3Runs.ts:102`, `:611`, `:907`).
- New text goes through `t()` and `public/translations.csv`, with KO and EN, no Korean literals in components, and
  `src/ui` tokens. KO strings avoid a particle right after `{n}` placeholders.
- `StatusTone` in `features/studio/Workspace.tsx` is shared and doesn't change.

## Used by the final approval

`intent/1105-rc3-episode-has-no-final-approval/` pins the script digest, direction digest, storyboard and each frame's
`imageKey`, and shows them to the PD. This draft is where those pins get their human names, so it goes first and
owns:

- **The numbering rule** (Open decision 1): "v{n}" for a script run or a direction, "Image {n}" for a frame image.
  The final approval doesn't make its own labels.
- **The strings** `rc3_version_tag`, `rc3_image_tag` and the shape "{what} approved by {name} · {time}".
- **A lookup by digest**: "which version has this digest?" (a display-only helper). The final approval uses it to write
  "script v3" next to a pinned digest, and "v3 → v4" when it went out of date.

Two rules keep the drafts from tangling:
- A number is a label only. The final approval decides "current" and "out of date" by digest and key, as every RC3
  approval does, and never by comparing version numbers.
- The storyboard and the video plan get no number here (out of scope), so the final approval names them as today.

## Out of scope

- Keeping the approved version in use while a new one is drafted, as rooms and character records do (Open decision
  5). Today an edit stops the approval at once.
- Showing the text of the approved version (a diff or a read-only view). The log has `before` / `after` per field, so
  this is possible later.
- Storyboard text edits (`storyboardDigest`). A frame approval doesn't compare it (`rc3Runs.ts:903-905`).
- Which of several approved runs of a part later steps use (Open decision 6).
- Moving the frame approval to the server. It is written by the page today (`rc3Runs.ts:941-975`).
- The refused-approval string `rc3_direction_approve_direction_changed`.

## Open decisions

Settled 2026-12-10: every recommendation below was taken (see [spec.md](spec.md)). Decision 5's question for the PD
still stands, for a follow-up issue.

1. **What a version number is.**
   - **Recommended: derived on the page from the edit log.** v1 is the doc's first digest (the first record's
     `baseDigest`, or the current digest when there are no edits). Each saved change that moved the digest adds one.
     The approved version is the one whose digest the approval pins, at or before the approval time. Frontend only;
     works on every existing doc; stable because the log is append-only (`ArrayUnion`, at most 500 records,
     `firestore.py:6547`).
   - Alternative A: a `revision` counter written by the backend on each edit, and copied into `approval.revision`.
     Exact and cheap to read, but it needs backend changes on three edit paths and the approval route, and old docs
     still need the derived number as a fallback.
   - Alternative B: no numbers. Name the approval by time and approver only ("Approved on 12-08 14:02 by X; edited 3
     times since"). Smallest change, but it doesn't match "v{n}" on records, Voice Bible and rooms.
2. **Include direction.** Recommended: yes. It has the same gap in the same shape (Problem 2, 4). Alternative: script
   only first, direction in a follow-up.
3. **What a storyboard "version" is.** Recommended: per frame, "Image {n}" by draw time, oldest first, over the current
   image and its history; mark the approved one in "Earlier images". Alternative: storyboard level only (count of
   approved frames), which the "Every frame approved" pill already partly does (`StoryboardSection.tsx:733-738`).
4. **Marks in the lists.** Recommended: the script run list and direction version buttons get a muted outline check
   for "an earlier version is approved", with a hint naming it; a solid check stays for "approved". Direction
   buttons get the solid check too (they have none today). Storyboard tabs unchanged. Alternative: change only the
   detail pages, not the lists.
5. **Should the approved version stay in use while a new one is drafted?** Rooms and character records keep the
   approved version active until a change is approved (`rc3_bible_layout_outcome_pending`;
   `rc3_step3_versions.py:7-9`). Script and direction drop it at the first edit. Recommended: out of scope here; this
   issue only shows what is approved. Ask the PD whether "direction changes require a new draft and approval" means
   the rooms model; if so, that's a backend issue of its own. Alternative: do it here (backend and data model change).
6. **Several approved runs in one part.** Every approved run gets a check, and later steps use the PD's pick, else
   the newest approved one (`selection.ts:7-20`, `useRc3Upstream.ts:107-118`). Recommended: out of scope; file a
   follow-up to mark the run later steps use. Alternative: mark it here.

## Open items (data checks, not done for this draft)

To run read-only on sandbox before the spec is written:
- runs with `approval.scriptDigest != views.scriptDigest`, and for each, whether the digest is in `edits` (as a
  first `baseDigest` or a `newDigest`);
- the same for directions (`approval.directionDigest` vs `directionDigest`);
- any run or direction whose approval digest appears more than once in its log (a reset back to an approved text);
- any edit record with `at: null`;
- frames with `approval.imageKey != imageKey`, and whether that key is in `history` with an `imageUrl`;
- frames with `drawnAt: null` on the current image or a history entry;
- parts with more than one approved run.
