# Spec: An RC3 episode has a final approval

- **Issue:** #1105
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Isakh
- **Status:** draft
- **Date:** 2026-12-11

RC3 only (`text-to-video-rc3`, `webnovel-trailer-rc3`), behind `RC3_ENABLED` / `NEXT_PUBLIC_RC3_ENABLED`. No switch of its
own (D1). Backend and frontend. No prompt, no job type, no new
stage. The intent's decisions are settled (2026-12-11): an episode is one story part (1), the approval pins the cut and
its inputs (2), it goes out of date on read (3), owner or admin (4), two steps with one reason (5), only approvals
write `finalVideoUrl` (6), a panel on the Final Cut step (7), withdrawal without a reason (8), carry-forward unchanged
(9). #1104 is merged (PR #1106) and supplies the version labels.

---

## 1. Summary

On the Final Cut step the PD approves one finished cut per story part as that episode's final video. The server
writes the approval in a transaction, after checking that the cut is deliverable and that everything it was made from
is approved and current. The approval pins the cut and its inputs. The page works out on read whether each pinned
input still matches; when one doesn't, the approval shows as out of date and names what changed. Only approvals and
withdrawals write the project's `finalVideoUrl`: it is set when every part has an approval, to part 1's approved cut,
and cleared by any withdrawal. The cut job and the accept route stop writing it.

## 2. Facts (from code, 2026-12-11)

1. Server approvals are applied by `rc3_approvals.py` routes. Each calls `require_project_decider`
   (`rc3_access.py:25-35`: admin, or `ownerId == uid`), applies a pure rule from `core/rc3_workflow.py` inside
   `write_approval` (`firestore.py:7506-7525`, one transaction), and answers a refusal as 409
   `{code, message, errors}` (`_refused`). The record carries `approvedBy {id, name}`, `approvedAt: datetime.now(UTC)`
   (stored as a Firestore Timestamp), `via: "server"`, `override {codes, reason}` (`rc3_workflow.py:148-157`). An
   override needs a reason of `MIN_REASON = 10` characters (`:100`, `:130-145`).
2. The accept route (`rc3_cut_jobs.py:143-176`) loads the job with `_get_owned_job` (`:38-55`: 404 when missing, 400
   when not `RC3_CUT`, 403 when `job.user_id != uid`), then requires project access and the decider. It writes
   `manifest.override {by, reason, at (ISO string), codes}` on the cut and calls `set_project_final_video`.
3. The cut handler writes `finalVideoUrl` for a deliverable cut (`rc3_cut_generation.py:519-524`) and runs
   `_keep_end_state` for every completed cut when carry-forward is on (`:525-527`). Deliverable: with a manifest,
   `rc3_export_check.is_deliverable` (`pass`, or `blocked` with an override reason, `:206-212`); without one, a
   completed cut with no error. The page mirrors it in `isRc3CutDeliverable` (`Rc3FinalCutStep.tsx:74-79`).
4. `set_project_final_video` updates `finalVideoUrl` and `updatedAt` on the project doc (`firestore.py:7661-7667`).
   The project list's `isCompleted` is `Boolean(project.finalVideoUrl)` (`projectDisplay.ts:33`).
5. A cut doc lives at `projects/{p}/rc3Runs/{run}/directions/{dir}/storyboards/{sb}/videoPlans/{plan}/cuts/{jobId}`
   (`firestore.py:7462-7477`) with `status`, `videoKey`, `videoUrl`, `durationSec`, `leftOut` (plan shots not in the
   cut, `rc3_cut_generation.py:248`, `:491-502`), `manifest`, `createdAt` (server time, `firestore.py:7479-7491`). The draws it used are on the job: `rc3_cut_clips: [{shot_id, video_key, ...}]` (`job.py:622`,
   `Rc3CutClip` `:2350-2362`).
6. A clip doc (`.../videoPlans/{plan}/clips/{shotId}`) holds the current draw (`videoKey`, `videoUrl`, `drawnAt`) and
   older draws in `history[]` (each with `videoKey`). A redo writes a new `drawnAt` and clears `chosenVideoKey`
   (`rc3_clip_generation.py:1293`, `:1805`, `:2192`). Picking a draw sets `chosenVideoKey` only.
7. The chain rules exist on both sides:
   - script approved: `approval.scriptDigest == views.scriptDigest` (`rc3Runs.ts:102-106`; backend
     `rc3_direction_jobs.py:124`); script source current: `_script_source_match` (`firestore.py`, `rc3_source_version`:
     `source.sourceRevision`, `textDigest`, `glossaryDigest`);
   - direction approved: `approval.directionDigest == directionDigest` (`rc3Runs.ts:611-617`); made from the current
     script: `rc3_script.direction_is_current` (`rc3_script.py:524`); sheets unchanged: `changed_sheets`;
   - storyboard made from the current direction: `rc3_direction.storyboard_is_current`; every frame approved:
     `rc3_video.storyboard_approved` / `frame_approved` (`rc3_video.py:592-630`), mirror of `isRc3StoryboardApproved`
     (`rc3Runs.ts:922-933`);
   - plan current: `rc3_video.plan_is_current` (`:787`), mirror of `isRc3VideoPlanCurrent` (`rc3Runs.ts:1446-1456`);
   - clip current: `rc3_video.clip_is_current` (`:828`), mirror of `isRc3ClipCurrent` (`rc3Runs.ts:1499`).
   The video-plan edit route applies the chain in this order (`rc3_video_request_jobs.py:148-170`).
8. The page's final-cut notes: `leftOut` (plan jobs with no usable draw) and `stale` (a used clip that is not
   current) are warn-only (`finalCut.ts:20-24`, `:103-136`). The export check's blocking codes are
   `DIALOGUE_NOT_AUDIBLE`, `DIALOGUE_LEFT_OUT`, `LENGTH_OUT_OF_TOLERANCE`, `SPEECH_TRUNCATION`,
   `FINAL_AUDIO_MEASUREMENT_MISSING`, `STATE_UNAVAILABLE` (`rc3_export_check.py:33-42`). None is about a stale clip;
   `DIALOGUE_LEFT_OUT` is about dialogue lines missing from the cut, which a left-out shot with dialogue causes.
9. Story parts: the backend reads them with `_rc3_split_texts` (`firestore.py:210-219`, the `storySplits` parts,
   inline or from S3), and the chapter with `_rc3_chapter_text`. The page uses `loadStoryParts`
   (`loaders/storyParts.ts`): the splitter's parts; with the splitter skipped, the IdConverter's per-file parts
   (#1035), else the chapter as one part. A run names its part in `source.partIndex`.
10. RC3 has been removing switches for behaviour that should always hold: `workflowContract` is always on since
    `intent/1080-rc3-switches-are-too-many-to-set` (`rc3_approvals.py:352-353`).
    Approval proxies live in `src/app/api/rc3-approvals/*/route.ts` with `forward.ts`.
11. #1104 (`Rc3Script/utils/revision.ts`): `docVersions(currentDigest, edits)`, `versionOfDigest(versions, digest,
    approvedAt: Timestamp, counts)`, `frameImages`, `drawOfKey`; strings `rc3_version_tag` ("v{n}"),
    `rc3_image_tag` ("Image {n}"). Lists call an entry a draft (D18). Run tags come from `rc3RunTags`
    (`utils/runLabel.ts:25`).
12. Shared fixtures for mirrored rules live in `mithril-backend/tests/fixtures/` (e.g. `rc3_frame_restore_cases.json`,
    `rc3_plan_current_cases.json`) and are read by both test suites.

## 3. Decisions

| # | Decision | Chosen | Why |
|---|---|---|---|
| D1 | Switch | None. The final approval is always on, like the script, direction and frame approvals. Backend and frontend ship in one release (deploy order, §6). Undo is a revert. | Fact 10 (#1080). Production has 5 RC3 project videos, no multi-part project and no carry-forward (intent Evidence); the old videos are kept, so nothing visible breaks. A switch would double the tests and add an on→off case. |
| D2 | Where it is stored | Per part, a head doc `projects/{p}/rc3FinalApprovals/part_{n}` and an append-only `records` subcollection under it. The head holds `currentRecordId` and a copy of the current approve record (`current`, or `null` after a withdrawal). | The page subscribes to one small collection; history is kept, never rewritten (intent Constraints). |
| D3 | What a record holds | §4. The cut by path, video key and URL; the pins; `pinsHash`; `approvedBy`; `approvedAt` (server Timestamp); `cutMadeAt` (the cut's `createdAt`); `reason`, `reasonFrom`, `codes`; `supersedes`. | Intent decision 2; Timestamp because `versionOfDigest` needs `.toDate()` (intent decision 7). |
| D4 | Pins | `script` (run id, `scriptDigest`), `direction` (direction id, `directionDigest`), `storyboard` (storyboard id, `storyboardDigest`), one `frame` per used shot (shot id, approved `imageKey`), one `draw` per used shot (shot id, `video_key` from `rc3_cut_clips`). `pinsHash` = SHA-256 of the canonical JSON of the pins sorted by `(kind, id)`. | Intent decision 2. The plan has no approval and no digest of its own; a plan that stopped fitting the storyboard shows through the storyboard pin. |
| D5 | When a redo counts | A shot is out of date when its clip's `drawnAt` is later than `cutMadeAt`, or its pinned draw key is neither the clip's `videoKey` nor in its `history`. A clip with no `drawnAt` is compared on the key only. | Refines intent decision 3 ("later than the approval"): a redo finished between the export and the approval would otherwise pass unseen, since the cut used the older draw. Comparing with the cut's time makes the approve check and the read check one rule (D7). |
| D6 | The "out of date" rule | Pure `final_approval_changes(record, now)` in `app/core/rc3_final_approval.py`, mirrored by `finalApprovalChanges` in `Rc3Script/utils/finalApproval.ts`, with the shared fixture `tests/fixtures/rc3_final_approval_cases.json`. §5. Each side builds `now` with its own readers; the rule never reads anything. | Intent Constraints; fact 12. |
| D7 | Approve checks | §6, in order. The chain checks are fact 7's rules; then `final_approval_changes(candidate, now)` must be empty. Refusals are 409 with a code (§6). | Intent decision 3 and Outcomes: refused while anything earlier is not approved or not current. |
| D8 | Left-out shots and stale clips | Worked out by the server at approve time: `shots_left_out` = the cut doc's `leftOut` (fact 5); `clips_stale` = used clips for which `clip_is_current` is false, with the inputs the clip job reads (live sheets, direction, script, voices, picks, scene texts). Each needs a reason of 10+ characters. | Intent decision 5; the server never trusts the page for a check (audit P0.3). |
| D9 | One reason | The cut's accept reason covers `shots_left_out` when its `override.codes` include `DIALOGUE_LEFT_OUT`. Nothing covers `clips_stale` (no export-check code is about stale clips, fact 8). When every code is covered and the request has no reason, the record takes the accept reason with `reasonFrom: "accept"`; a reason in the request always wins (`reasonFrom: "approval"`). | Intent decision 5b. |
| D10 | Who | `require_project_decider`, after `require_project_access`, on approve and withdraw. The accept route's `_get_owned_job` becomes `_get_project_job`: same 404 and 400, no maker check. | Intent decision 4 and its Constraints exception. |
| D11 | Part count | Server: `len(_rc3_split_texts(p))` when non-zero, else 1 when `_rc3_chapter_text(p)` exists, else 0. Page: the `splitParts` the Script page already has. | Fact 9. The two can differ only for a project whose splitter was skipped and that has an old split; the server's count decides `finalVideoUrl`. |
| D12 | `finalVideoUrl` | Written only in the approve and withdraw transactions. After an approval: if the part count `n > 0` and each of `part_0 … part_{n-1}` has a non-null `current` whose run's source still matches (checked before the transaction), set `finalVideoUrl = part_0.current.cut.videoUrl`; otherwise leave the field as it is. After a withdrawal: delete the field. | Intent decision 1 ("only when every part has a current approval, names part 1's cut"; out of date doesn't clear it, decision 6). Legacy values stay until every part is approved or one is withdrawn (intent Out of scope). |
| D13 | Re-split | Heads with `partIndex >= n` are ignored, by the server and the page. A part whose text changed makes its run's source outdated, which the rule reports as `source` (§5). | Intent decision 1 risk. |
| D14 | Cut job and accept route | They stop calling `set_project_final_video`. The accept route still writes the override. `_keep_end_state` is unchanged; the `config.py:666-668` comment says "a completed cut". | Intent decisions 6 and 9. |
| D15 | Page | A panel at the top of the Final Cut step (§7). "Approve as final" on deliverable rows, "Withdraw approval" in the panel. | Intent decision 7. |
| D16 | Labels | "Made from" names each draft with the tag its list shows (`rc3RunTags` for script runs, `#n` for directions) and its version with `rc3_version_tag` through `docVersions` + `versionOfDigest(…, record.approvedAt, counts)`; frames with `rc3_image_tag` through `frameImages` + `drawOfKey`. A label that can't be worked out is left out. A cut is never called a version. | Intent decision 7; #1104 D18. |
| D17 | KO export labels | `rc3_cut_latest` "최신 버전" → "최신 내보내기", `rc3_cut_earlier` "이전 버전 ({n})" → "이전 내보내기 ({n})". EN unchanged. `rc3_cut_note_older_draw` unchanged. | Intent decision 7; #1104 D18. |

## 4. Data

`projects/{p}/rc3FinalApprovals/part_{n}` (head; written only by the server):

```
partIndex: number
currentRecordId: string | null
current: ApproveRecord | null      // copy of the current approve record; null after a withdrawal
updatedAt: Timestamp
```

`projects/{p}/rc3FinalApprovals/part_{n}/records/{recordId}` (append-only):

```
ApproveRecord:
  kind: "approve"
  partIndex: number
  cut: { runId, directionId, storyboardId, planId, cutId, videoKey, videoUrl, durationSec | null }
  cutMadeAt: Timestamp               // the cut doc's createdAt
  pins: [{ kind: "script" | "direction" | "storyboard" | "frame" | "draw", id: string, pin: string }]
  pinsHash: string
  approvedBy: { id, name }
  approvedAt: Timestamp              // server time
  codes: string[]                    // shots_left_out, clips_stale present at approval
  reason: string | null
  reasonFrom: "approval" | "accept" | null
  supersedes: string | null          // the record it replaced

WithdrawRecord:
  kind: "withdraw"
  partIndex: number
  withdrawnBy: { id, name }
  withdrawnAt: Timestamp
  supersedes: string                 // the approve record it withdrew
```

`cut.videoKey` is the cut doc's `videoKey`. Nothing is migrated. The
frontend types go in `services/firestore/types.ts` (`Rc3FinalApproval`, `Rc3FinalApprovalHead`).

## 5. The "out of date" rule

`final_approval_changes(record, now) -> list[Change]`, `Change = {kind, id?}`, in this order, one entry per finding:

| Kind | Changed when (`now` field) |
|---|---|
| `cut` | the cut is gone, not `completed`, or its video key differs (`now.cut`) |
| `source` | the run's source no longer matches the current story (`now.sourceCurrent == false`) |
| `script` | the pinned digest differs from `now.script.digest`, or `now.script.approved` is false |
| `direction` | the pinned digest differs from `now.direction.digest`, `now.direction.approved` is false, or `now.direction.current` is false (made from an older script, or a sheet changed) |
| `storyboard` | the pinned digest differs from `now.storyboard.digest`, or `now.storyboard.current` is false (made from an older direction) |
| `frame` (id = shot) | the frame's `imageKey` differs from the pin, or `now.frames[shot].approved` is false |
| `shot` (id = shot) | D5: the pinned draw key is not in `now.clips[shot].drawKeys`, or `now.clips[shot].drawnAt` is later than `record.cutMadeAt` |

`now` is plain data: `{cut: {exists, status, videoKey}, sourceCurrent, script: {digest, approved}, direction:
{digest, approved, current}, storyboard: {digest, current}, frames: {shotId: {imageKey, approved}}, clips: {shotId:
{drawKeys: string[], drawnAt: string | null}}}`. A missing entry (a frame or clip doc that is gone) counts as changed.
Times are compared in milliseconds. The approval counts as final while the list is empty.

The fixture covers at least: nothing changed; each kind alone; a draw that isn't the chosen one (current); the
chosen mark moved to another existing draw (current); a redo after the cut (out of date); a redo followed by a new
pick (out of date); a clip with no `drawnAt` (key only); a missing frame doc; two changes at once (order).

## 6. API

`POST /api/v1/rc3-approvals/final` — body `{project_id, cut_job_id, approver_name?, reason?}`; answer
`{record}`. Checks, in order (first failure answers):

1. `require_project_access`, `require_project_decider` → 403;
2. the job exists and is `RC3_CUT` of this project → 404 / 400;
3. the cut exists, `completed`, has `videoUrl`, and is deliverable (fact 3) → 409 `cut_not_deliverable`;
4. the job has `rc3_cut_clips` → 409 `cut_draws_unknown` (fail closed);
5. the run's script is approved and its source current → 409 `script_not_approved` / `script_source_outdated`;
6. the direction is approved, made from the current script, sheets unchanged (read failure → 503 `sheets_unreadable`)
   → 409 `direction_not_approved` / `script_changed` / `sheets_changed`;
7. the storyboard is made from the current direction and every frame is approved → 409 `storyboard_not_approved`;
8. the plan is current → 409 `storyboard_changed`;
9. `final_approval_changes(candidate, now)` is empty → 409 `inputs_changed` with the changes;
10. D8 codes need a reason (D9) → 409 `reason_required` with the codes.

Then one transaction: read every head `part_0 … part_{n-1}` and the project; write the record, the head, and, by D12,
`finalVideoUrl`. A head whose `currentRecordId` changed since step 9 read it is not an error: the new record
supersedes whatever is current when the transaction runs.

`POST /api/v1/rc3-approvals/final/withdraw` — body `{project_id, part_index}`; answer `{record}`. Access and decider as
above; 409 `no_approval` when the head has no `current`. One transaction: write the withdraw record, set the
head's `current` to `null`, delete `finalVideoUrl`.

Accept route: D10, D14. Proxies: `src/app/api/rc3-approvals/final/route.ts` and `final/withdraw/route.ts` through
`forward.ts`.

**Deploy order.** The cut handler and the accept route stop writing `finalVideoUrl` in the same release that adds the
approve button. Shipped apart, the backend first, no new project could become "completed" until the page catches up.
The plan keeps both in one merge.

## 7. Page

On the Final Cut step:

- **Panel** (`Rc3FinalApprovalPanel.tsx`), above the export section. For the picked part: the approved cut's time,
  length, approver, date, a player and a download, a link that opens its run, direction, storyboard and plan, and the
  "Made from" line (D16). Out of date: amber, "Out of date", and one line per change (§8). "Withdraw approval" for the
  owner or an admin (the page doesn't hide it for others; the server refuses). No approval: "Not approved yet".
- **Parts line** under it: one chip per part, `n` from `splitParts` — approved, out of date, or not approved.
- **Legacy line**: `finalVideoUrl` set and no head with a `current` record → "Project video set before final
  approval: not approved", with the video, and "Approve" when a cut of this project with that `videoUrl` is found in
  the loaded plan and is deliverable.
- **Export rows**: the approved row has an "Approved" badge; other deliverable, completed rows have "Approve as final".
  Approving opens a small confirm with the D8 codes the page can foresee (`leftOut`, `stale` notes) and a reason field;
  the server's answer decides. The accept button reads "Accept despite the check".
- **Badge**: `rc3_cut_state_exported` ("Final video ready") is replaced by "Approved" or "Not approved yet" for the
  picked part.

The page builds `now` from what the step already loads (`useRc3Upstream`, clips, frames, `isRc3ClipCurrent` inputs)
for the picked part. For the panel of an approved chain that isn't the picked one, it reads that run, direction,
storyboard, frames and clips once (one-shot reads, not subscriptions). Approvals come from
`subscribeToRc3FinalApprovals(projectId)`; reset on project change like every RC3 subscription.


## 8. Strings

New, KO and EN (KO is a draft for the PD):

| Key | KO | EN |
|---|---|---|
| `rc3_final_approve` | 최종 승인 | Approve as final |
| `rc3_final_approved` | 승인됨 | Approved |
| `rc3_final_not_approved` | 아직 승인되지 않음 | Not approved yet |
| `rc3_final_out_of_date` | 승인 이후 변경됨 | Out of date |
| `rc3_final_approved_by` | {name} 님이 {time}에 승인 | Approved by {name} at {time} |
| `rc3_final_made_from` | 만든 재료: {items} | Made from: {items} |
| `rc3_final_withdraw` | 승인 철회 | Withdraw approval |
| `rc3_final_withdraw_confirm` | 이 파트의 최종 승인을 철회할까요? 프로젝트 영상도 비워집니다. | Withdraw this part's final approval? The project video is cleared too. |
| `rc3_final_reason_placeholder` | 사유 (10자 이상) | Reason (10+ characters) |
| `rc3_final_reason_from_accept` | 받아들일 때 쓴 사유를 씁니다 | Uses the reason given when the cut was accepted |
| `rc3_final_part_chip` | 파트 {n} | Part {n} |
| `rc3_final_legacy` | 최종 승인 전에 정해진 프로젝트 영상: 승인되지 않음 | Project video set before final approval: not approved |
| `rc3_final_open_chain` | 이 영상의 계획 열기 | Open this video's plan |
| `rc3_final_change_cut` | 내보낸 영상이 없거나 실패했습니다 | The export is gone or failed |
| `rc3_final_change_source` | 이야기 원문이 바뀌었습니다 | The story text changed |
| `rc3_final_change_script` | 대본이 바뀌었거나 승인이 풀렸습니다 | The script changed or is no longer approved |
| `rc3_final_change_direction` | 연출이 바뀌었거나 승인이 풀렸습니다 | The direction changed or is no longer approved |
| `rc3_final_change_storyboard` | 스토리보드가 바뀌었습니다 | The storyboard changed |
| `rc3_final_change_frame` | 샷 {n}: 프레임이 바뀌었습니다 | Shot {n}: the frame changed |
| `rc3_final_change_shot` | 샷 {n}: 영상이 바뀌었습니다 | Shot {n} changed |
| `rc3_final_code_shots_left_out` | 빠진 샷이 있습니다 ({n}) | Shots left out ({n}) |
| `rc3_final_code_clips_stale` | 최신이 아닌 클립이 있습니다 ({n}) | Clips out of date ({n}) |

Changed: `rc3_cut_accept` → "그래도 받아들이기" / "Accept despite the check"; D17's two KO texts. Reused:
`rc3_version_tag`, `rc3_image_tag`, `rc3_cut_download`. Refusal messages come from the server, as for the other
approvals.

## 9. Requirements

Backend (pytest):
- R1. A project whose `finalVideoUrl` was set before this ships keeps it until every part is approved or one part's
  approval is withdrawn (D12); nothing rewrites it on read or on deploy.
- R2. The cut handler and the accept route never call `set_project_final_video` (the tests that expect it are
  replaced); `_keep_end_state` runs as before.
- R3. Each check in §6 refuses with its code, in order; a non-decider gets 403; an admin who didn't make the cut can
  approve and accept (accept's old maker test is replaced).
- R4. A cut job without `rc3_cut_clips` is refused (`cut_draws_unknown`).
- R5. D8/D9: left-out shots need a reason unless the accept override has `DIALOGUE_LEFT_OUT`; stale clips always need
  one; a request reason wins; `reasonFrom` is set accordingly.
- R6. D12 with two parts: approve part 0 → `finalVideoUrl` untouched; approve part 1 → set to part 0's cut URL;
  re-approve part 0 with another cut → follows it; withdraw part 1 → deleted; a head with `partIndex >= n` is ignored;
  a part whose run's source is outdated keeps the set incomplete.
- R7. Records are only added; a new approval's `supersedes` names the previous record; the head's `current` matches
  the newest record; `approvedAt` and `cutMadeAt` are Timestamps.
- R8. `final_approval_changes` passes every fixture case.

Frontend (vitest):
- R9. `finalApprovalChanges` passes the same fixture cases.
- R10. Panel: approved, out of date (each change kind's line), not approved, legacy line; "Made from" with draft tags
  and `v{n}` / `Image {n}`, and without numbers when `docVersions` or `frameImages` give `null`.
- R11. Export rows: "Approved" on the approved cut only; "Approve as final" only on deliverable completed rows.
- R12. Parts line counts `splitParts` and shows each part's state.
- R13. Strings: every new key has KO and EN; `npm run i18n:check`, `npm run i18n:generate -- --check`; no Korean
  literals (`mithril/no-raw-hangul`); `src/ui` tokens and `cn`.

Sandbox check (after deploy, a throwaway project with two parts): approve part 1's cut → `finalVideoUrl`
stays empty; approve part 2's cut → `finalVideoUrl` is part 1's cut URL; redo one shot of part 2 → its panel shows
"Shot N changed"; approve a new part 2 cut → the old record is superseded; withdraw part 1 → `finalVideoUrl` is gone and
the project list no longer says "completed".

## 10. Out of scope

As in the intent. Also:
- Firestore security rules for `rc3FinalApprovals` (the repo holds none; no browser writer is added).
- Numbering clip takes (intent decision 7).
- Marking out-of-date approvals in the project list.
