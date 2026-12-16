# Sandbox walk: the script, direction and frames say which version is approved (#1104)

Plan step 8. Each scene says what to do, what the PD should see, and which requirement it proves.
About 20 minutes. Scenes 1–4 only read. Scenes 5 and 6 edit a test project and undo the edit themselves.

---

## Before the walk

1. **Run the app** from `sandbox`: `npm run dev:sandbox` (needs `NEXT_PUBLIC_RC3_ENABLED=true`). UI language
   **Korean**.
2. **Re-run the audit** in case the data changed since 2026-12-10:
   ```bash
   cd mithril-backend && .venv/bin/python scripts/audit_rc3_approved_versions.py
   ```
   On 2026-12-10 it read: 59 approved scripts, 38 directions, 410 frames. **0 scripts and 0 directions were approved
   earlier, and 0 fallback cases.** Only 5 frames were approved earlier. So the plan's "no Firestore writes" can't
   cover the script and direction scenes. Scenes 5 and 6 create those cases in P1, then put the text back.
3. **Where.** Almost everything is in one test project, **P1 New Pipeline Test** (`mJAIrIoSgLEMrrXw3yvl`), the same
   one the #1097 walk used.

   | Name | Doc | State on 2026-12-10 |
   |---|---|---|
   | **Run A** | run `9eac4edd…` | Approved at **v2** (one edit on `S03_B08`, then approved 11-16 01:52 UTC by Admin) |
   | **Run B** | run `c49d029e…` | Approved, shows **v3** (two edits on `S01_B01`) |
   | **Dir A** | Run A › direction `1f305127…` | Approved at **v4**; stale (made on an older script). Log: edit SH01, reset SH01, edit SH02 |
   | **Dir B** | Run B › direction `d0c91299…` | Approved at **v1**, never edited, not stale |
   | **Board A** | Dir A › storyboard `806e7c46…` | `S01_SH01`: Image 3 approved, Image 4 current. `S01_SH02`, `S01_SH03`: Image 1 approved, Image 2 current |

   Backups: frame `S02_SH05` in P4 (`JxeExj1HOGNXoYYUm8S1`) and `S02_020` in `s7F9pS2pAAmehqcCYIcO` (Image 1 → 2).
   Script approved and never edited: project `02rdswA3klSdSpRPkG4W`, run `d3b2b46c…` (v1).

---

## Scene 1: an approved script names its version (R9, R14, R18)

**Do:** P1 › Script step. Look at the run list, then open **Run A**, then **Run B**.

**The PD sees:**
- The run list is headed `초안` (was `버전`). Each entry is a draft; `v{n}` counts the saved edits inside it.
- Run list: Run A and Run B each have the **solid** check, as before.
- Run A: `v2` next to the status pill; the approval line reads `v2 승인: Admin · {time}`.
- Run B: `v3` and `v3 승인: …`.
- Both layouts (workspace and stacked) show the same.

**Optional:** project `02rdswA3klSdSpRPkG4W`, run `d3b2b46c…`: `v1` and `v1 승인: …`.

**Note for the issue:** Run B was approved 11-15 16:09, before its last edit on 11-16 00:54, yet the approval still
counts (its digest is the current one). Spec fact 6 says that can't happen on current data. The page follows D5 and
shows `v3 승인`, which is right for the text on screen, but the record is odd. Check it before relying on it.

## Scene 2: direction version and draft buttons (R11, R15, R18)

**Do:** P1 › Run A › Direction. Look at the draft buttons, then open **Dir A**.

**The PD sees:**
- The buttons are headed `연출 초안` (was `연출 버전`). The storyboard list in Scene 4 reads `스토리보드 초안`.
- Buttons: Dir A and `59b4f388…` have the **solid** check after `#n`, **then** the existing stale mark
  (`오래됨 · 대본이 바뀜`). The two unapproved directions have no check; their stale marks are unchanged.
- Hovering the solid check shows `v4` (Dir A).
- Dir A's readiness card: `v4`, then `v4 승인: Admin · {time}`.

**Talking point (D3):** Dir A's log is: edit SH01 (v2), undo SH01 (v3, the same text as v1), edit SH02 (v4). The undo
did not reuse "v1". Numbers only go up.

## Scene 3: a frame redrawn after approval (R12)

**Do:** P1 › Run A › Dir A › Storyboard (**Board A**). Open shot `S01_SH01`.

**The PD sees:**
- On the card: `승인 이미지: 이미지 3 (Admin, {time}). 지금 이미지는 승인 뒤 다시 그린 이미지 4입니다.` and
  then `이 이미지를 승인해야 스토리보드에 쓸 수 있습니다.`
- The old `이전 버전을 승인했습니다. 다시 그린 뒤 승인하세요.` line is gone.
- `이전 이미지 (3)`: each row starts with `이미지 1`, `이미지 2`, `이미지 3` before its time. The `이미지 3` row has
  `승인됨` in **muted** grey.

**Then:** `S01_SH02` and `S01_SH03`: the same with Image 1 approved, Image 2 current.

**Then:** any other frame of Board A (still approved): `이미지 {n} 승인: … · {time}`. If it has earlier images, the
current row's `승인됨` is **solid**.

**Do not** press `이 이미지 사용` or approve here. Either one changes the frame.

## Scene 4: storyboard tabs are unchanged (R16, R18)

**Do:** look at the storyboard tabs of Board A.

**The PD sees:** the heading reads `스토리보드 초안` (was `스토리보드 버전`). Otherwise the same tabs and pill as before #1104: no numbers, no new marks.

---

## Scene 5: edit an approved direction, then undo it (R11, R15) — writes

Works on **Dir B** (approved v1, not stale). The undo puts the text back, so the approval counts again.

**Do:**
1. P1 › **Run B** › Direction. Check: Dir B shows `v1` and a solid check.
2. Open any shot of Dir B, change one field (e.g. camera movement) and save.

**The PD sees:**
- The card: `v2`, then `승인 버전: v1 (Admin, {time}). 지금 보는 것은 승인 뒤 수정한 v2입니다.` and
  `이 버전을 승인해야 스토리보드에 이 연출을 쓸 수 있습니다.`
- The old `이전 버전을 승인했습니다. 수정된 연출을 다시 승인하세요.` line is gone.
- Dir B's button: a **muted outline** check; hovering shows `v1 승인 후 수정됨 (지금 v2)`.

**Undo:** press `이 샷 되돌리기` on the same shot.

**The PD sees:** `v3`, a solid check, `v3 승인: Admin · {the original time}`. The text equals the approved text, so the
approval counts again (D5), and the number goes on to v3 (D3).

**If the check doesn't come back** (the shot didn't return to the exact approved text), approve Dir B again. That
replaces the approver and time.

## Scene 6: edit an approved script, then undo it (R8, R14) — writes

Last on purpose: while Run A is edited, it drops out of the Direction, Storyboard and Video pickers, and its unstale
direction `1d1d6478…` turns stale.

**Do:**
1. P1 › **Run A**. Check: `v2`, solid check in the run list.
2. Change the text of a beat **other than `S03_B08`** (that one was edited before approval, so undoing it would not
   go back to the approved text). Save.

**The PD sees:**
- The pill: `v3`.
- The panel: `승인 버전: v2 (Admin, {time}). 지금 보는 것은 승인 뒤 수정한 v3입니다.` and
  `이 버전을 승인해야 연출·스토리보드·영상 단계에서 이 대본을 쓸 수 있습니다.`
- The old `이전 버전을 승인했습니다. 수정한 대본을 다시 승인해 주세요.` line is gone.
- Run list: Run A has the **muted outline** check; hovering shows `v2 승인 후 수정됨 (지금 v3)`. Run B keeps its solid
  check.
- **Proof of the new sentence:** open the Direction / Storyboard / Video run picker. Run A is not offered there.
- Same in the other layout.

**Undo:** press `이 줄 되돌리기` on the same beat.

**The PD sees:** `v4`, the solid check back in the list, `v4 승인: Admin · {the original time}`. Run A is back in the
pickers, and `1d1d6478…` is no longer stale.

**If not:** approve Run A again, as in Scene 5.

---

## Not on sandbox: covered by tests only

| Case | Why it can't be walked | Test |
|---|---|---|
| Broken log: no numbers, old sentence and muted `승인: {name} · {time}` (R10) | Audit found 0 fallback cases | `RunDetail.test.tsx` R10 |
| Same image, text changed after approval (R13) | The audit can't tell it apart from "approved". Making one means editing a frame's text in Board A, which leaves the frame needing a redraw | `StoryboardSection.test.tsx` R13 |
| Approved image without a URL, so not in `이전 이미지` | Audit found none | `revision.test.ts` R7 |

## Sign-off

| # | Check | Scene |
|---|---|---|
| 1 | An approved script and direction name their version (`v{n} 승인`) | 1, 2 |
| 1a | Lists say `초안`, the pill says `v{n}`: a draft and its edits are told apart | 1, 2 |
| 2 | An edited script or direction names the approved version, approver, time and current version | 5, 6 |
| 3 | It says what approving again unlocks, and the pickers agree | 5, 6 |
| 4 | Run list and direction buttons tell "approved earlier" from "never approved" | 2, 5, 6 |
| 5 | A redrawn frame names both images; earlier images are numbered and the approved one marked | 3 |
| 6 | Stale marks, storyboard tabs and what counts as approved are unchanged | 2, 4 |
| 7 | Run B's approval-before-edit record looked at | 1 (note) |

**After the walk:** P1's Run A and Dir B each have two more log entries (one edit, one undo), so they now read v4
and v3. Their approvals are the originals unless an approval had to be redone.
