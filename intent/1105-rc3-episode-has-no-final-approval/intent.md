# Intent: An RC3 episode has no final approval

- **Author:** Rafi Isakh
- **Issue:** #1105 (follows #1017, audit P0.4 and intent/rc3-approvals-skip-their-own-checks)
- **Type:** feature (changes business logic: what counts as the finished video)
- **Status:** draft
- **Date:** 2026-12-09

## Problem

The target Series flow is: source → story understanding → character sheets → storyboard edits and approval → video →
shot QA and revisions → **final approval**. RC3 has every step except the last one.

Every earlier level has a sign-off that a person gives and that later steps check:
- the script: `approval.scriptDigest` against `views.scriptDigest` (`rc3_workflow.py:160-168`, `rc3Runs.ts:102-106`);
- the direction: `approval.directionDigest` (`rc3_workflow.py:187-213`, `rc3Runs.ts:611-617`);
- the storyboard: every frame approved on its current image (`rc3Runs.ts:907-933`).

The final cut has none. Today a cut is "final" by a check, not by a person:

| Cut | "Final"? | Source |
|---|---|---|
| finished, no export contract, no error | yes | `isRc3CutDeliverable`, `Rc3FinalCutStep.tsx:74-79` |
| export check `pass` | yes | same; backend `rc3_export_check.is_deliverable` (`:206-212`) |
| export check `blocked`, PD gave a reason (10+ characters) | yes | "Accept as the final video", `Rc3FinalCutStep.tsx:155-163`; `rc3_cut_jobs.py:143-176` |
| export check `blocked`, no reason | no | |
| silent draft | never | `rc3_cut_jobs.py:161` |

The accept form overrides a failed check. It is not a sign-off: a cut that passes is final with no one looking at
it.

What this causes:
1. **Every passing cut becomes the project's video, at once.** The cut handler writes the project's `finalVideoUrl`
   for any deliverable cut (`rc3_cut_generation.py:519-524`). The accept route does the same
   (`rc3_cut_jobs.py:174`). The newest one wins, whatever part, direction, storyboard or plan it came from.
2. **"Completed" means "a cut passed".** The projects list counts a project completed when `finalVideoUrl` is set
   (`features/projects/projectDisplay.ts:33`). So a project is "done" before the PD has watched the cut.
3. **The page doesn't say which cut is the video.** `finalVideoUrl` isn't read on the Final Cut step. The badge
   "Final video ready" looks only at the newest cut of the picked plan (`Rc3FinalCutStep.tsx:515`, `:525`,
   `:539-551`). Each row that passed is shown as final, so several rows can look final at once (`:186`).
4. **Nothing goes out of date.** A cut is a fixed file. After it is made, the PD can edit the script, redraw a frame
   or redo a shot. The cut stays "final" and stays the project's video. Nothing compares it with what is approved
   now.
5. **The cut checks only part of what it is made from.** It refuses only a missing plan or an unknown shot
   (`firestore.py:3398-3444`) and a key that isn't one of the clip's draws (`rc3_cut_generation.py:154-163`). Stale
   clips and left-out shots are notes, not checks (`finalCut.ts:20-24`, `:103-136`).
6. **The next episode starts from any finished cut.** With carry-forward on (`rc3_carry_forward_enabled` and
   `rc3_scene_graph_enabled`), every completed cut stores the episode's end state on the project (`rc3EndState`,
   `_keep_end_state`, `rc3_cut_generation.py:525-527`), deliverable or not. The next episode (the next project, by
   `predecessorId` or `previous_episode`) sends it to its script step as `previous_state`
   (`rc3_script_generation.py:177-200`). A project has one `rc3EndState`, and the newest cut of any part overwrites it.
   So a test cut, a blocked cut, or a re-cut of part 1 decides where episode 2 starts. The setting's comment says "a
   completed final cut" (`config.py:666-668`); the code doesn't check that.

## Evidence

From the code (2026-12-09), and one read-only Firestore audit (2026-12-11, below).

- No final-approval action, field or route exists. `grep` for `final_approv`, `finalApprov` and `episodeApprov` in
  `src/` and `mithril-backend/app/` finds nothing. `PRD.md` names approval only for the storyboard (`:33`).
- The RC3 stepper ends at `rc3-final-cut` (stage 45, `projectTypes.ts:232-241`), shared by both RC3 project types
  (`:356-375`).
- A run is one part of the story (`useRc3Upstream.ts:106-118`, `source.partIndex`). A cut lives under one run,
  direction, storyboard and plan (`.../videoPlans/{planId}/cuts/{jobId}`, `firestore.py:7462-7477`). A project has
  one `finalVideoUrl` (`firestore.py:7661-7667`).
- A redo of a shot clears `chosenVideoKey` and writes a new `drawnAt` (`rc3_clip_generation.py:1293`, `:1805`,
  `:2192`), so the shot's chosen draw changes. The old draws stay in the clip's `history`. Once the PD picks a draw,
  `chosenVideoKey` is set again, so a cleared field doesn't show a redo; `drawnAt` does. The cut doc doesn't record
  which draws it used; the job doc does (`rc3_cut_clips`, `job.py:622`).
- A cut may use any of a clip's draws, not only the chosen one (`Rc3CutClip.video_key`, `job.py:2350-2362`, checked
  at `rc3_cut_generation.py:154-163`).
- The end state is passed between episodes (projects), never between parts of one project. Parts don't read each
  other's ending.
- The accept route requires both the cut's maker (`_get_owned_job`) and the owner or an admin
  (`require_project_decider`) (`rc3_cut_jobs.py:151-153`). An admin can't accept a cut someone else made.

Data (2026-12-11, **sandbox Firestore**, one-off read-only audit script, not kept in
the repo; no writes, no spend). 50 RC3 projects, 9 with any cut; 11 cuts, all completed, 9
deliverable (1 accepted with a reason).
- **Cuts in more than one part: 0 projects** (0 with deliverable cuts in more than one part). Decision 1 (one
  approval per project) holds on today's data.
- **More than one deliverable cut: 2 projects**, both within one plan. `finalVideoUrl` names the newest deliverable
  cut in all 7 projects that have one; none names an older cut, a non-deliverable cut, or a non-RC3 video.
- **RC3 projects counted "completed": 7**, all from an RC3 cut, none approved by a person. With the switch on, these
  7 show the "set before final approval" line (decision 7) until the PD approves.
- **Carry-forward:** off in the loaded env file (`rc3_carry_forward_enabled=False`, `rc3_scene_graph_enabled=False`;
  the env file, not the deploy). 0 projects have an `rc3EndState`; 0 RC3 projects are episode 2+ (`predecessorId`).
  Decision 9 is not urgent: nothing carries forward today, so moving `_keep_end_state` to the approval changes no
  existing project.

Production (2026-12-11, same script). 26 RC3 projects, 5 with any cut; 6 cuts, all completed, all
deliverable (0 accepted with a reason). Same picture as sandbox:
- **Cuts in more than one part: 0 projects.** Decision 1 holds in production too.
- **More than one deliverable cut: 1 project**, within one plan. `finalVideoUrl` names the newest deliverable cut in
  all 5 projects that have one.
- **Production projects using an RC3 `finalVideoUrl` today: 5**, all counted "completed" in the project list, none
  approved by a person. With the switch on, these 5 show the "set before final approval" line (decision 7).
- **Carry-forward:** off in the production env file; 0 `rc3EndState`; 0 episode 2+. Decision 9 changes no existing
  production project.

## Proposed outcome

The PD approves one finished cut as the episode's final video. The page shows that approved revision. It says
plainly when something it was made from has changed since.

- **Final approval is a person's sign-off.** "Approve as final" on a finished cut writes a server-side approval,
  like the script and direction approvals. It is refused while any earlier level is not approved or not current.
- **The approval pins what was approved.** The cut, and the digests and keys of what it was made from: script,
  direction, storyboard, frames, the draw used for each shot.
- **It goes out of date on its own.** When any pinned input no longer matches, the page shows the approval as out of
  date and says what changed. The approval record is kept.
- **The export check stays.** A cut must still pass, or be accepted with a reason, before it can be approved. It is
  no longer the last word.
- **Only the approved cut is the project's video.** With the switch on, `finalVideoUrl` is written by the approval,
  not by the cut job or the accept route.
- **Only the approved cut carries forward.** With the switch on, the episode's end state is stored on approval, not
  when a cut finishes (decision 9).
- **The design is not tied to text.** The record names a deliverable and a list of pinned inputs. RC3 fills them from
  its run chain; other source types fill them from theirs when they move to RC3.

Outcomes:
- With the switch on, `finalVideoUrl` changes only on an approval or a withdrawal.
- With the switch and carry-forward on, `rc3EndState` changes only on an approval (or a withdrawal, decision 9).
- The Final Cut step shows the approved cut, who approved it and when, on any run or plan the PD has picked.
- An approval whose inputs changed shows as out of date, with the changed level named, and no longer counts as final.
- Approving is refused for a cut whose chain is not approved and current, for a cut that isn't deliverable, and for a
  person who isn't the project's owner or an admin.
- Measurable on sandbox (after deploy, a throwaway project): approve a cut → `finalVideoUrl` equals its URL; redo one
  shot → the approval shows "out of date: shot N changed"; approve a new cut → the old record is marked superseded and
  `finalVideoUrl` moves.

## Affected users and systems

- Users: PD (approves), anyone who reads the project list or ExportScreen (sees "completed").
- Pipelines and project types: RC3 only (`text-to-video-rc3`, `webnovel-trailer-rc3`), behind `RC3_ENABLED` /
  `NEXT_PUBLIC_RC3_ENABLED` and a new switch, default off.
- Stages: Final Cut (45). The earlier steps only feed the "current" check. No new stage: the approval lives in the
  Final Cut step, as the script, direction and frame approvals live in their own steps. `projectTypes.ts` and
  `Mithril.tsx` are unchanged. (Agreed 2026-12-10.)
- Backend: `rc3_approvals.py` (new routes), a new pure rule module in `app/core/`, a reader in `app/services/`,
  `config.py` (switch), `rc3_cut_generation.py` and `rc3_cut_jobs.py` (stop writing `finalVideoUrl` when on),
  `rc3_cut_generation.py` `_keep_end_state` (moves to the approval when on; the comment at `config.py:666-668` is
  corrected).
- Frontend: `Rc3FinalCutStep.tsx`, a pure helper, a Firestore subscription, the `/api/rc3-approvals` proxy,
  `useRc3Config.ts`, `public/translations.csv`.
- Data: a new approval record per project. Existing cuts and `finalVideoUrl` are not migrated.
- Prompts: none. No job type: approval is a synchronous route, like the script approval.

## Constraints

- Approvals go through the server, in a transaction, as audit P0.3 set (`rc3_approvals.py:1-9`,
  `firestore.py:7506-7525`). No browser write.
- The record is append-only. A new approval supersedes the old one; nothing is deleted.
- The switch defaults off. Off, everything behaves as today: cut job and accept route write `finalVideoUrl`, and
  every completed cut stores the end state.
- Turning the switch off after approvals exist goes back to today's behaviour: the next deliverable cut overwrites the
  approved `finalVideoUrl` (and, with carry-forward, the end state). The approval records stay. This is accepted, not
  guarded.
- The export check, its manifest and the accept form keep their meaning and their tests. One exception, if
  decision 4 is taken as recommended: the accept route drops its cut-maker check (`_get_owned_job`), so the test that
  refuses a decider who didn't make the cut changes.
- The "current" rule is pure and has a mirror on each side, with a shared fixture, like the frame restore rule
  (`rc3Runs.ts:884-895`, "the two sides share a fixture" at `:889`).
- New text goes through `t()` and `public/translations.csv`, KO and EN. No Korean literals in components.
- New UI uses `src/ui` tokens and `cn`.
- Version numbers are labels only. Whether the approval is current is decided by the pinned digests and keys, never
  by a version number. With the labels missing, the approval behaves the same.
- This draft depends on `intent/1104-rc3-approved-revision-is-not-shown` (#1104) for the numbering (its D1, D16) and the strings
  `rc3_version_tag`, `rc3_image_tag`. That draft ships first. If it doesn't, this one still works, without numbers.

## Out of scope

- Joining the cuts of several parts into one episode file.
- Delivery after approval (upload to a platform, sharing, ExportScreen changes).
- Per-shot sign-off as a separate step. Shot QA stays the clip checks, redo and draw choice.
- Pipeline A's final video.
- Approval by several people, or roles beyond owner and admin.
- Migrating old projects: their `finalVideoUrl` stays until the first approval.
- Showing an out-of-date approval in the project list. `isCompleted` (`projectDisplay.ts:33`) reads only
  `finalVideoUrl`, so a project whose approval went out of date still shows "completed". Changing that touches the
  shared project list, outside RC3.
- Warning a later episode whose start came from an approval that was later withdrawn or replaced. Episode 2 may already
  have sent `rc3EndState` to its script step as `previous_state`; a withdrawal (decision 8) or new approval clears or
  changes the field, but episode 2's script stays as it was, with nothing to say so.

## Open decisions

None of these is settled with the PD. Each has a recommendation. The data items are answered (Evidence), so the
spec can be written once the PD settles these.

1. **What is one episode?**
   - **Recommendation:** the project. One current final approval per project, naming one cut. A project is one
     episode of a series (`episodeNumber`, `predecessorId`, `types.ts:59-66`) and has one `finalVideoUrl`.
   - Alternatives: (a) one approval per part (run), with the project done when every part is; (b) one per plan.
   - Why: matches the one field the rest of the app reads. A project with several parts can approve one part's cut
     only; joining parts is out of scope. The data (2026-12-11) has no project with cuts in more than one part, so
     the case doesn't occur today.

2. **What exactly is approved?**
   - **Recommendation:** one completed cut, by its path (run, direction, storyboard, plan, cut) and video key, plus
     its pinned inputs: `scriptDigest`, `directionDigest`, `storyboardDigest`, each shot's approved frame
     `imageKey`, and each shot's draw key as the cut job used it (`rc3_cut_clips`). Kept as a list of
     `{kind, id, pin}`, plus one hash of the list.
   - The draw keys are copied from the cut's job doc into the approval record when it is written. The "current"
     check then never reads the job collection. A cut whose job doc or `rc3_cut_clips` is missing can't be approved
     (fail closed).
   - Alternatives: (a) only the cut id (nothing could go out of date); (b) only a hash (the page couldn't say what
     changed).
   - Music track, trims and captions are part of the cut file itself, so they aren't pinned. Changing them means a new
     export, which the PD approves again.

3. **What makes it out of date?**
   - **Recommendation:** any pinned input that no longer matches, worked out on read, as every other RC3 approval is.
     That covers: a script or direction edit (digest), a new storyboard, a redrawn or re-approved frame, a redo of a
     shot, and a level that is no longer approved. The cut being deleted or failing also counts.
   - **Draws are compared with what the cut used, not with the chosen draw.** A cut may use a draw that isn't the
     chosen one (Evidence). The shot is out of date when its clip's `drawnAt` is later than the approval's time (the
     shot was redone), or when the draw the cut used is no longer one of the clip's draws. A cleared `chosenVideoKey`
     is not the signal: it is set again as soon as the PD picks a draw. Moving the "chosen" mark to another existing
     draw doesn't count. Otherwise, approving a cut made from a draw that isn't chosen would show out of date at once.
     The shared fixture includes that case, a redo after the approval, and a redo followed by a new pick.
   - Alternative: every upstream writer clears the approval when it writes. There are many writers, some in the
     browser (`markRc3FrameApproved`, `rc3Runs.ts:941`), so one would be missed.
   - Consequence: `finalVideoUrl` still points at the out-of-date cut until the PD approves another or withdraws.
     The page says so. See decision 6.

4. **Who may approve?**
   - **Recommendation:** the project's owner or an admin: `require_project_decider` (`rc3_access.py:25-35`), the
     rule the script, direction and accept routes use (`rc3_approvals.py:109`, `:154`; `rc3_cut_jobs.py:152`).
   - Alternatives: (a) the Step 3 allowlist (`rc3_step3_approvers.py`, `rc3_step3_approver_uids`), which trusts
     neither the `admin` role nor `ownerId` (`rc3_step3_approvers.py:12-13`) but is empty by default, so nobody could
     approve; (b) the cut's maker only, as the accept route does today (`_get_owned_job`, `rc3_cut_jobs.py:50-54`).
   - Why: one rule for every RC3 sign-off. Move all of them to the allowlist together, later, if the PD wants it.
   - The accept route today requires the cut's maker as well as the decider (Evidence). The spec either drops the
     maker check from accept, so both actions follow one rule, or says why accept stays stricter. Recommendation:
     drop it, so an admin can accept and approve any cut of the project.

5. **How does it relate to the export check and the accept form?**
   - **Recommendation:** two steps. The export check and "Accept as the final video" stay, but accept only makes a
     blocked cut *eligible*. Approval is offered only on a deliverable cut. Left-out shots and stale clips refuse the
     approval unless the PD gives a reason (10+ characters), the override rule of the script approval
     (`rc3_workflow.py:130-145`). The accept button is renamed "Accept despite the check".
   - Alternatives: (a) one step: approving a blocked cut asks for the reason and does both; (b) drop the accept form
     and let the approval carry every override.
   - Why: the check and the sign-off answer different questions. Keeping them apart keeps today's tests and records.
   - **One reason, not two.** A blocked cut with stale clips or left-out shots could ask for a reason to accept and
     another to approve. Recommendation: when the cut was accepted, the approval reuses the accept reason for any
     code that override already covers, and asks for a reason only for codes it didn't cover. The spec lists which
     export-check codes overlap with left-out shots and stale clips.

6. **What does "deliverable" mean after this?**
   - **Recommendation:** "deliverable" stays the export check's word for "may be approved". "Final" means "approved
     and current". With the switch on, only the approval and the withdrawal write `finalVideoUrl`. Every completed
     cut stays downloadable; only the approved one is labelled final.
   - Alternative: keep writing `finalVideoUrl` from the cut job, and add the approval as a label only. The project
     list would still say "completed" with nothing approved.
   - An out-of-date approval keeps `finalVideoUrl` (decision 3). Clearing it on read is not possible without a
     writer.

7. **How is the approved revision shown?** (aligned with #1104, `intent/1104-rc3-approved-revision-is-not-shown`)
   - **Recommendation:** a panel at the top of the Final Cut step: the approved cut's time, length, approver, date,
     a player and a download. It is shown whatever run or plan is picked, with a link to open that plan. Out of date:
     amber, with each changed level named. In the export list, the approved row has an "Approved" badge, and other
     eligible rows have "Approve as final". The "Final video ready" badge becomes "Approved" or "Not approved yet".
   - **Version labels come from the approved-revision draft.** The panel's "Made from" line and the out-of-date
     list name script and direction by "v{n}" and frames by "Image {n}", through that draft's `versionOfDigest` /
     `drawOfKey`. The final approval has no numbering rule of its own. The storyboard and the plan have no number, so
     they are named as they are today. When a label can't be worked out, the line leaves the number out; it never
     guesses.
   - **A project video from before approvals.** With the switch on, a project with a `finalVideoUrl` and no approval
     record (not migrated, see Out of scope) shows a neutral line in the panel: "Project video set before final
     approval: not approved", with the video and an "Approve" action when its cut can be found and is eligible. The
     project list still says "completed" for it.
   - Alternative: only a badge on the row. The PD would have to find the right run and plan first.

8. **Can an approval be withdrawn?**
   - **Recommendation:** yes. "Withdraw approval" writes a record that supersedes the current one and clears
     `finalVideoUrl`. It needs no reason.
   - Alternative: only a new approval replaces the old one. A wrong approval could then not be undone without
     approving another cut.

9. **Where does the next episode start?**
   - **Recommendation:** with the switch on, `_keep_end_state` runs on approval, from the approved cut, not when a
     cut finishes. A withdrawal clears `rc3EndState`, as it clears `finalVideoUrl`. Off, nothing changes.
   - Alternatives: (a) leave it on cut completion (a test cut still decides episode 2); (b) store the end state per
     part and let the next episode read the last part's.
   - Limit: with one approval per project (decision 1), an approved cut of part 1 still hands episode 2 the middle of
     the story. The data (2026-12-11) has no multi-part project, no `rc3EndState` and no episode 2+, so this limit is
     accepted and named, not built for. Revisit with (b) when multi-part projects appear.
   - An out-of-date approval keeps its end state, like `finalVideoUrl` (decision 3).
