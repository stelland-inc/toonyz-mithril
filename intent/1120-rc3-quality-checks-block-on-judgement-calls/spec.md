# Spec: RC3 quality checks warn on judgement calls, and the director can go on

- **Issue:** #1120
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Isakh
- **Status:** draft
- **Date:** 2026-12-14

Backend and frontend:
- **Backend:** the keyframe acceptance gate, the people check, the video-request and clip refusals, and a server
  route for frame approval.
- **Frontend:** the Storyboard step's frame cards and approve action, the Video step's refusal, and the Background
  Bible's place panel.

No change to the checks themselves (visual QA questions, the people-check prompt, the spec check), to the prompts, or
to what counts as a current image.

Everything is behind a new switch, `rc3_keyframe_gate_warn_enabled`, off by default (D1). With it off, every path
behaves as today. The switch only matters while the CD-109 gate is on.

The intent's open decisions are settled with their recommendations (2026-12-14):

- `REFERENCE_SHEETS_MISSING` and the spec checks become review reasons, like every other judgement (D2).
- A frame nobody has looked at is held until the director accepts it (D3).
- Frames approved before this change are accepted with one action (D8).
- Accepting needs no typed reason (D5).

Correction to the intent: the keyframe gate refuses at the **video plan** (Video step), before the #1105 final
approval panel (Final cut step). Frames approved before the change are handled on the Storyboard and Video steps
(D8), not on that panel.

---

## 1. Summary

**What blocks.** Only a frame with no picture, or a failed draw, blocks the video plan. Every other reason the gate
finds is shown on the frame card as a plain sentence. The director either redraws the frame or approves it; on a
frame with reasons, the approve button reads "Approve anyway". The approval records which reasons were accepted, and
the gate lets the frame through.

**What the page shows.**
- The page reads the reasons from the server, so it no longer shows "approved" for a frame the video plan will
  refuse.
- The people check reports people and doubled fixed items apart. Only people mark a frame. Doubled items are a quiet
  note on the place panel.
- The refusal message names shots and sentences, not codes.

## 2. Facts (from code, 2026-12-14)

1. `evaluate(frame, qa_expected)` returns `{schema, status, reasons}`, with reasons as `{code, detail, source}`.
   `status` is `failed` when any reason is in `FAILED_CODES` (`rc3_keyframe_acceptance.py:91-94`):
   - **facts:** `KEYFRAME_NOT_DRAWN`, `KEYFRAME_DRAW_ERROR`;
   - **judgements:** `VISUAL_QA_HARD_FINDING`, `VISUAL_QA_UNANSWERED`, `SPEC_PERSON_ADDED`, `SPEC_PERSON_DROPPED`,
     `REFERENCE_SHEETS_MISSING`, `BACKGROUND_PEOPLE_CHECK_FAILED`.

   The other twelve codes are `REVIEW_CODES` (`:95-98`).
2. `unacknowledged(acceptance, approval)` blocks every failed reason. It blocks review reasons only while the module
   constant `REVIEW_BLOCKS_STEP6` is True (`:103`, `:282-290`); then a review reason is admitted when its code is in
   `approval.acknowledgedReasons` (`:277-280`). Nothing writes `acknowledgedReasons` today. The comment at `:99-102`
   says to turn the constant on only with its writer. `to_review` lists the review reasons not acknowledged
   (`:293`).
3. The gate runs only when `rc3_step45_consistency_enabled`, `rc3_handoff_carry_enabled` and
   `rc3_scene_graph_enabled` are all on (`rc3_video.py:555-566`). `frame_approved` is `_director_approved` and no
   blockers (`:592-610`). `storyboard_not_ready` lists blocking shots with `NOT_APPROVED` or the blockers
   (`:633-658`). `storyboard_review_summary` lists review reasons (`:661-683`). `not_ready_summary` words them as
   `S01_SH02 (failed: CODE, CODE)` (`:686-692`).
4. The refusal is built in `_storyboard_not_approved` (`firestore.py:382-403`): "Every frame must be approved before
   a video plan" (`:3158`), then "Not ready: …" and "To review (not blocking): …". The `Rc3StoryboardRefused`
   carries `not_ready` and `review`, but the route's `refusal_detail(reason, message, job_id)` drops them
   (`rc3_video_request_jobs.py:92`; the clip route is the same, `rc3_clip_jobs.py:78`). `refusal_detail` takes an
   `extra` dict (`rc3_auto_start.py:84-89`). The page shows `data.error` as text (`refusal.ts:65-72`,
   `useRc3VideoRequestOrchestrator.ts:142`).
5. A frame approval is a browser write: `markRc3FrameApproved` sets `approval {imageKey, storyboardDigest,
   approvedBy, approvedAt}` with `merge: true` (`rc3Runs.ts:941-972`), called from `StoryboardSection.tsx:664`. The
   page's `isRc3FrameApproved` does not know the acceptance gate (`rc3Runs.ts:907-919`). So the page showed all six
   frames of `H4hKO0TN2a3sPHknxfpW` approved while the video plan refused all six.
6. Script and direction approvals go through `POST /rc3-approvals/script` and `/direction`. Remaining check errors
   are overridden with a reason of at least 10 characters, recorded as `approval.override {codes, reason}`
   (`rc3_workflow.py:130-157`, `ApproveAnyway.tsx`). That intent (`rc3-approvals-skip-their-own-checks`) left
   "frame approval with a hard finding needing a reason" for later. `GET /rc3-approvals/config` tells the page what
   the backend runs (`rc3_approvals.py:345`).
7. The people check sets `status = PASS if count == 0 and not doubled else FAIL` (`rc3_places.py:597-601`). It is
   cached by image and record in `rc3PeopleChecks` with `people`, `duplicates`, `where` and `status`
   (`services/rc3_places.py:45-77`). Four places read `status`:
   - the frame's background choice: `entry["people"]`, which also drives the R0.4 fallback to the master
     (`services/rc3_places.py:152-166`);
   - a new view's `peopleCheck` (`rc3_background_views.py:108`);
   - a re-check's `peopleCheck` (`routes/rc3_places.py:174`);
   - the place panel's main-picture pill, `mediumPeopleCheck` (`routes/rc3_places.py:66-76`).

   `pick_plate` skips a view whose `peopleCheck` is `fail` (`rc3_places.py:536`). `envTrace` writes
   `BACKGROUND_PEOPLE_CHECK_FAILED` when the sent picture's `peopleCheck` is `fail` (`rc3_env_trace.py:67`, `:174`).

   The frame stores the result but not why. Each `envTrace.backgrounds[].picture` keeps the `imageRef` it was sent and
   its `peopleCheck`, never `people` or `duplicates` (`rc3_env_trace.py:167-178`). The cached check does keep `imageRef`
   and `people` (`services/rc3_places.py:71-74`), so a frame's people result can be traced back by image.
8. In `H4hKO0TN2a3sPHknxfpW`, two of four people checks found 0 people and failed on duplicates only. The cafe record
   (read 01:32:19) failed its own source picture at 01:32:24: door 2 against 1, window 12 against 2.
9. The place panel shows one pill: unchecked, `rc3_place_people_pass` ("No people, nothing doubled") or
   `rc3_place_people_fail` ("People or a doubled fixed element: not used for keyframes")
   (`PlaceSetPanel.tsx:34-38`, `:229`). Nothing on the page shows `duplicates`.
10. Visual QA findings carry `kind` (e.g. `crowd`), `seen` and `expected`. The gate flattens them into `detail`
    (`rc3_keyframe_acceptance.py:121-128`).

## 3. Decisions

| # | Decision | Chosen | Why |
|---|---|---|---|
| D1 | Switch | `rc3_keyframe_gate_warn_enabled: bool = False` in `config.py`, in no `rc3_profiles` profile (the CD-109 gate it depends on is in none either); on in sandbox by `RC3_KEYFRAME_GATE_WARN_ENABLED=true`, added to the tracked `sandbox/.env.example` next to `RC3_STEP45_CONSISTENCY_ENABLED` and set by hand in the sandbox's untracked `sandbox/.env`. `GET /rc3-approvals/config` adds `keyframeWarn`; the page follows it. Off: today's behaviour everywhere. | Intent outcome; the house rule for behaviour changes. |
| D2 | What blocks | With the switch on, failed is only `KEYFRAME_NOT_DRAWN` and `KEYFRAME_DRAW_ERROR` (`FACT_CODES`). The six judgement codes join the review codes. `evaluate` takes `warn: bool` (pure, the caller reads the switch) and sets `status` from the matching table. Codes and their order are unchanged. | Fact 1: a judgement made a dead end. The module says "no kind is calibrated to act". |
| D3 | Review reasons hold until accepted | With the switch on, `REVIEW_BLOCKS_STEP6` is read from the switch instead of the constant: an unacknowledged review reason blocks. | Fact 2: the comment requires its writer in the same change, and D4 is that writer. A frame nobody looked at is not sent to video unseen. |
| D4 | Who writes the acceptance | New `POST /rc3-approvals/frames` (owner or admin, as P0.3). Body: `{projectId, runId, directionId, storyboardId, frames: [{shotId, imageKey, seen: [code]}]}`. For each frame, in one transaction: the image is current, then `evaluate` and `to_review`. The route writes `approval {imageKey, storyboardDigest, approvedBy, approvedAt, via: "server", reasonsAtApproval, acknowledgedReasons}`, where `acknowledgedReasons` is the review codes. If `seen` differs from the server's codes (a check finished after the page read them), nothing is written and the route returns 409 `reasons_changed` with the current reasons. | Fact 5: a browser write can't be trusted to name the server's codes. Fact 6: script and direction already approve on the server. `seen` means the director accepted what they saw, never a code that arrived later. |
| D5 | No typed reason | Accepting needs no reason text, unlike P0.3's 10 characters. | Intent: don't make the director leave. These are model judgements on a picture the director can see; a frame is approved one click at a time. |
| D6 | The approve action | On a frame with review reasons, the card lists them (D10). The Approve button reads "Approve anyway" (`rc3_frame_approve_anyway`) and sends the shown codes as `seen`. A **Redraw** button sits beside it. With no reasons, the label and action are today's, via the route when the switch is on. On `reasons_changed` the card shows the new list and "The check found something new. Look again." (`rc3_frame_reasons_changed`). | No extra click for a new approval: approving is accepting. |
| D7 | The page reads reasons from the server | New `POST /rc3-approvals/frames/reasons` with `{projectId, runId, directionId, storyboardId}` (read only, writes nothing; POST so the page reuses the approvals proxy `forwardApproval`, which only posts) returns per shot `{shotId, imageKey, status, reasons, acknowledged}` from `evaluate` and `to_review`, and a `{kind}` per visual-QA reason (D11). The page fetches it when the storyboard opens and again when a frame's `imageKey`, `visualQa.checkedAt` or `approval` changes (snapshot listener, debounced 1 s). A frame that is approved but has unacknowledged reasons shows "Approved, needs a look" (`rc3_frame_needs_look`), not "Approved". | Fact 5: the page said "approved" while the server refused. One rule on the server, no TypeScript copy of `evaluate`. |
| D8 | Frames approved before the switch | Their approval has no `acknowledgedReasons`, so D3 holds any with review reasons. The Storyboard step shows one banner, "{n} approved frames need a look before video" (`rc3_frames_need_look_banner`), with **Review** (scrolls to the first such frame) and **Use these frames anyway** (`rc3_frames_use_anyway`). That button calls D4 for all of them with their shown codes. The Video step's refusal (D9) offers the same action. | Intent decision: held, not passed silently; one action, not one per frame. |
| D9 | Refusal | `storyboard_not_approved` passes `extra={"notReady": not_ready, "review": review}` to `refusal_detail` in the video-request and clip routes. The message becomes "{n} frames need a look before video." Codes stay in `notReady` and in logs. The Video step renders `notReady` as a list: shot, then one sentence per reason (D10), with D8's action and a link to the Storyboard step. Old message text is kept when the switch is off. | Fact 4: the structured lists exist but are dropped; the user saw raw codes. |
| D10 | Sentences | One string key per code (§4). Visual QA hard findings of kind `crowd` get their own sentence. Each card shows a muted **Details** toggle with the raw `detail` text, for debugging. Under the list, one line: "Video from this frame may show these problems." (`rc3_frame_reasons_cost`). | Intent outcome 4. `detail` is model text in English, too raw to show by default. |
| D11 | Reason kind | `_visual_qa` adds `kind` to the reasons it makes (`{code, detail, source, kind}`). It is not part of the sort key, so the order is unchanged. | Fact 10: the page needs the kind without parsing `detail`. |
| D12 | People apart from doubles | With the switch on, `people_status(check)` = `fail` only when `people > 0`, and the four readers of fact 7 use it instead of `check["status"]`. `people_result` still stores `status` as today, so the cache and the switch-off path are unchanged; old cache entries are read right because `people` is stored. `duplicates` is never read by the gate. | Fact 8: a clean picture was reported as "people". Reading through one function keeps cached checks valid with no migration. |
| D13 | Plates | Follows from D12: a view re-checked with the switch on gets `peopleCheck` from `people_status`, so `pick_plate` stops skipping doubles-only plates. Views checked earlier keep their stored `fail` until re-checked (the existing button). | Fact 7. No rewrite of stored views. |
| D14 | Doubles on the place panel | With the switch on the pill shows people only (`rc3_place_people_none`, `rc3_place_people_found`). Below it, when `duplicates` is non-empty, a muted line in neutral tone, not failed: "Drawn more often than the place record: {items}" (`rc3_place_doubled_note`), with items like "window 12 (record 2)". The people-check route returns `duplicates`. | Intent outcome 3: doubles stay visible, never blocking. |
| D15 | Counting overrides | D4 logs `[RC3-FRAME-ACK] {projectId} {shotId} {codes}`. `reasonsAtApproval` is stored, so a report can be built from Firestore later. No report in this change. | Intent outcome 5: the data, not the dashboard. |
| D16 | Frames already drawn | With the switch on, a frame's `BACKGROUND_PEOPLE_CHECK_FAILED` is dropped when every background it was sent with `peopleCheck: "fail"` is **doubles-only**. Doubles-only means the image has at least one cached check in `rc3PeopleChecks` (queried by `imageRef`), and every one of those checks has `people == 0`. An image with no cached check, or any check with `people > 0`, keeps the reason. The async callers (the D4 route, the D7 endpoint, and the gate's callers in `firestore.py` that build the refusal and check `storyboard_approved`) collect the distinct failing `imageRef`s of the frames and read their checks with `imageRef in […]` queries, 30 images per query. They pass the doubles-only set to `evaluate(…, doubles_only=set)`, so `evaluate` stays pure. Stored `envTrace` is not rewritten. | Fact 7: the frame keeps the image, and the cache keeps the people count. The page and the gate must agree, so the lookup runs everywhere the gate is read. Missing evidence keeps the reason, so a real people finding is never dropped by a lost cache entry. |

## 4. New and changed strings

KO is a draft for the PD to check.

**Reasons**

| Key | KO | EN |
|---|---|---|
| `rc3_frame_reason_crowd` | 계획보다 사람이 많이 그려졌습니다. | More people are drawn than the shot has. |
| `rc3_frame_reason_qa_hard` | 그림이 계획과 다른 곳이 있습니다. | Part of the picture doesn't match the plan. |
| `rc3_frame_reason_qa_unanswered` | 그림 검사가 일부 질문에 답하지 못했습니다. | The picture check couldn't answer every question. |
| `rc3_frame_reason_person_added` | 스토리보드에 없는 인물이 그림에 있습니다. | Someone is in the picture whom the storyboard doesn't name. |
| `rc3_frame_reason_sheet_missing` | 그림 속 인물 중 캐릭터 시트 없이 그려진 인물이 있습니다. | A person in the picture was drawn without their character sheet. |
| `rc3_frame_reason_background_people` | 배경 그림에 사람이 있어, 추가 인물로 보일 수 있습니다. | The background picture has people in it; they may show up as extra people. |
| `rc3_frame_reason_qa_soft` | 그림 검사가 작은 문제를 발견했습니다. | The picture check noticed something small. |
| `rc3_frame_reason_qa_unsure` | 그림 검사가 일부를 확신하지 못했습니다. | The picture check wasn't sure about part of the picture. |
| `rc3_frame_reason_qa_overruled` | 두 검사의 판단이 다릅니다. | Two checks disagree about this picture. |
| `rc3_frame_reason_qa_not_recorded` | 그림 검사가 아직 없습니다. | This picture hasn't been checked yet. |
| `rc3_frame_reason_qa_error` | 그림 검사를 실행하지 못했습니다. | The picture check couldn't run. |
| `rc3_frame_reason_korean_text` | 요청 문장이 대부분 한국어라 글자가 그려질 수 있습니다. | The drawing request was mostly Korean, so lettering may appear. |
| `rc3_frame_reason_door_swing` | 문이 열리는 방향을 알 수 없습니다. | Which way the door opens isn't known. |
| `rc3_frame_reason_partner` | 클로즈업 상대 인물 없이 그려졌습니다. | The close-up was drawn without the other person. |
| `rc3_frame_reason_record` | 그리기 기록 일부를 읽지 못했습니다. | Part of the drawing record couldn't be read. |

**Actions and states**

| Key | KO | EN |
|---|---|---|
| `rc3_frame_approve_anyway` | 그래도 승인 | Approve anyway |
| `rc3_frame_reasons_changed` | 검사에서 새 항목이 나왔습니다. 다시 확인해 주세요. | The check found something new. Look again. |
| `rc3_frame_reasons_cost` | 이 프레임으로 만든 영상에 위 문제가 보일 수 있습니다. | Video from this frame may show these problems. |
| `rc3_frame_needs_look` | 승인됨, 확인 필요 | Approved, needs a look |
| `rc3_frame_reasons_details` | 자세히 | Details |
| `rc3_frames_need_look_banner` | 승인된 프레임 {n}개를 영상 전에 확인해야 합니다. | {n} approved frames need a look before video. |
| `rc3_frames_use_anyway` | 이 프레임들을 그대로 사용 | Use these frames anyway |
| `rc3_video_frames_need_look` | 영상 전에 프레임 {n}개를 확인해야 합니다. | {n} frames need a look before video. |

**Place panel**

| Key | KO | EN |
|---|---|---|
| `rc3_place_people_none` | 사람 없음 | No people |
| `rc3_place_people_found` | 사람이 있음: 키프레임에 쓰지 않습니다 | People in the picture: not used for keyframes |
| `rc3_place_doubled_note` | 장소 기록보다 많이 그려짐: {items} | Drawn more often than the place record: {items} |

Reused:
- `rc3_room_warning_far_side` for `FAR_SIDE_HAS_NO_PICTURE`, and `rc3_room_warning_staging` for `STAGING_NOT_SENT`
  (`RoomWarningsLine.tsx`).
- `rc3_frame_reason_sheet_missing` covers both `SPEC_PERSON_DROPPED` and `REFERENCE_SHEETS_MISSING`.
- `rc3_frame_reason_record` covers `ENV_TRACE_ERROR` and `ENV_TRACE_WARNING`.

`rc3_place_people_pass` and `rc3_place_people_fail` stay for the switch-off path. No key is removed.

## 5. Requirements

Gate (`test_cd109_keyframe_acceptance.py`):
- R1. `warn=True`: a frame with only `VISUAL_QA_HARD_FINDING` or `BACKGROUND_PEOPLE_CHECK_FAILED` is `review`. With
  `KEYFRAME_NOT_DRAWN` or `KEYFRAME_DRAW_ERROR` it is `failed`. `warn=False`: every current test passes unchanged.
- R2. `warn=True`, review reasons, approval without `acknowledgedReasons`: blocked. Every code acknowledged:
  admitted. One code missing: blocked on that code only.
- R3. Visual-QA reasons carry `kind`; the reason order of every existing golden is unchanged.

Route (`test_rc3_frame_approval.py`, new):
- R4. `seen` equal to the server's codes: the approval is written with `via: "server"`, `reasonsAtApproval` and
  `acknowledgedReasons`; the frame is then admitted by `frame_approved`.
- R5. `seen` missing a code the server has: 409 `reasons_changed` with the current reasons; nothing written.
- R6. Image key not current, a frame not found, a caller who is not owner or admin: refused as P0.3. Several frames
  in one call: all or none.

People check (`test_rc3_r0_core.py`, place tests):
- R7. `people_status`: people 0 with duplicates gives `pass`; people 2 gives `fail`. Switch off: `status` as stored.
- R8. Switch on: a doubles-only plate is picked by `pick_plate` after a re-check. The R0.4 fallback does not fire
  for doubles only.

Frames already drawn (D16):
- R9. `evaluate`, pure (`test_cd109_keyframe_acceptance.py`), on a frame with `BACKGROUND_PEOPLE_CHECK_FAILED`:
  - **dropped:** one failing background whose `imageRef` is in `doubles_only`;
  - **kept:** two failing backgrounds with only one of them in `doubles_only`;
  - **kept:** `doubles_only` empty or not passed;
  - **unchanged:** with `warn=False`, `doubles_only` is ignored and today's result holds.

  The frame's other reasons and their order are unchanged in every case.
- R10. The lookup (`test_rc3_frame_approval.py`, fake store), per image:
  - **doubles-only:** two cached checks, both `people: 0` with duplicates;
  - **not doubles-only:** one check with `people: 0` and one with `people: 3` (any people keeps the reason);
  - **not doubles-only:** no cached check (missing evidence keeps the reason).

  Two frames on the same image make one query, and 31 distinct images make two batches. The D7 endpoint and
  `storyboard_not_ready` give the same reasons for the same frames: a frame drawn on the doubles-only cafe picture
  shows no background reason on the page, and is not refused for it at the video plan.

Refusal:
- R11. Video request and clip: the detail holds `notReady` and `review`; the message has no code. Switch off: today's
  message, byte for byte.

Screens (component tests):
- R12. A frame with a crowd hard finding: the card shows `rc3_frame_reason_crowd`, **Redraw** and
  `rc3_frame_approve_anyway`. Clicking sends `seen: ["VISUAL_QA_HARD_FINDING"]`.
- R13. `reasons_changed`: the list updates and `rc3_frame_reasons_changed` shows; nothing is marked approved.
- R14. An approved frame with unacknowledged reasons shows `rc3_frame_needs_look`, not approved. The banner counts it,
  and **Use these frames anyway** sends one call for all such frames.
- R15. Video step refusal with `notReady`: the list renders sentences, not codes; the action is offered.
- R16. Place panel, switch on: people 0 with duplicates shows `rc3_place_people_none` and the doubled note in neutral
  tone.
- R17. Switch off: the cards, the approve action (browser write), the refusal text and the place pill are as today.
- R18. Every new key has non-empty KO and EN; `npm run i18n:check` and `npm run i18n:generate -- --check` pass; no
  Korean literals in components (`mithril/no-raw-hangul`); new UI uses `src/ui` tokens and `cn`.

Sandbox check, on `H4hKO0TN2a3sPHknxfpW` with the switch on:
- The six frames show sentences and "Approved, needs a look".
- **Use these frames anyway** lets the video plan start.
- The cafe's clean picture shows "No people" with the doubled note.

## 6. Out of scope

As in the intent. Also:
- Firestore rules denying browser writes to `approval` (the P0.3 note stands; the server re-check at the video plan
  is the guard).
- Rewriting stored `envTrace` on frames already drawn. D16 reads it differently instead.
- An override report or dashboard (D15).
- Gates before Step 5, and the script and direction override flow (P0.3).
