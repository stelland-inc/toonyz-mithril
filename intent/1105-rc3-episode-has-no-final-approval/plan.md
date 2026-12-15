# Plan: An RC3 episode has a final approval

Source: intent/1105-rc3-episode-has-no-final-approval/intent.md, spec.md
Issue: #1105
Status: accepted (2026-12-11; one PR into `sandbox`)
Date: 2026-12-11

## Files that change

**Backend**

| File | Change | Req |
|------|--------|-----|
| `mithril-backend/tests/fixtures/rc3_final_approval_cases.json` (new) | Shared cases for the "out of date" rule (spec §5 list) | R8, R9 |
| `mithril-backend/app/core/rc3_final_approval.py` (new) | Pure: `pins_of`, `pins_hash`, `final_approval_changes`, `approval_codes` (D8), `resolve_reason` (D9), `set_complete` (D12) | R5, R6, R8 |
| `mithril-backend/app/services/rc3_final_approval_inputs.py` (new) | Reads `now` for one chain and the D8 codes with the readers `rc3_calls.py:640-725` uses (`live_asset_sources`, `changed_sheets`, `rc3_lipsync.read_voice_context`, `clip_is_current`); part count (D11) from `_rc3_split_texts` / `_rc3_chapter_text` | R3, R5, R6 |
| `mithril-backend/app/services/firestore.py` | `Rc3RunService`: head/record refs, `write_final_approval(...)`, `withdraw_final_approval(...)` (one transaction each, D12) | R6, R7 |
| `mithril-backend/app/api/routes/rc3_approvals.py` | `POST /final`, `POST /final/withdraw`; checks in spec §6 order | R3–R7 |
| `mithril-backend/app/api/routes/rc3_cut_jobs.py` | `_get_owned_job` → `_get_project_job` (no maker check); accept stops calling `set_project_final_video` | R2, R3 |
| `mithril-backend/app/workers/handlers/rc3_cut_generation.py` | Drop the `set_project_final_video` call (`:519-524`); `_keep_end_state` unchanged | R2 |
| `mithril-backend/app/config.py` | Comment at `:666-668` says "a completed cut" | — |
| `tests/test_rc3_final_approval_core.py` (new), `tests/test_rc3_final_approval_route.py` (new), `tests/test_rc3_cut_route.py`, `tests/test_rc3_cut_handler.py` | New tests; replace the maker-check and `finalVideoUrl`-write tests | R1–R8 |

**Frontend**

| File | Change | Req |
|------|--------|-----|
| `src/components/Mithril/Rc3Script/utils/finalApproval.ts` (new) + `.test.ts` (new) | `finalApprovalChanges` mirror; test reads the backend fixture | R9 |
| `src/components/Mithril/services/firestore/types.ts` | `Rc3FinalApproval`, `Rc3FinalApprovalHead` (spec §4) | — |
| `src/components/Mithril/services/firestore/rc3Runs.ts` | `subscribeToRc3FinalApprovals(projectId, cb)`; one-shot getters for run, direction, storyboard, frames, clips if missing | R10 |
| `src/app/api/rc3-approvals/final/route.ts` (new), `final/withdraw/route.ts` (new) | Proxies via `forward.ts` | R3 |
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | 22 new keys (spec §8), `rc3_cut_accept`, D17 KO texts | R13 |
| `src/components/Mithril/Rc3Script/components/Rc3FinalApprovalPanel.tsx` (new) + test (new) | Panel, parts line, legacy line, "Made from" (D16) | R10, R12 |
| `src/components/Mithril/Rc3Script/steps/Rc3FinalCutStep.tsx` + `.test.tsx` | Mount panel; "Approve as final" / "Approved" on export rows with confirm; badge swap | R11 |

## Order of work

One branch, one commit per step, tree green after each, merged to `sandbox` as **one PR** (deploy order, spec §6).
Step 11 is the only behaviour change and goes last.

1. **Fixture + Python rule** (R8). `rc3_final_approval_cases.json` with every spec §5 case; `core/rc3_final_approval.py`.
   Done when: `pytest tests/test_rc3_final_approval_core.py` passes all fixture cases plus unit cases for `pins_hash`
   order, `resolve_reason` (D9), `set_complete` (D12, D13).
2. **TS mirror** (R9). `utils/finalApproval.ts` reading the same fixture.
   Done when: `npx vitest run src/components/Mithril/Rc3Script/utils/finalApproval.test.ts` passes; `npx tsc --noEmit`
   clean.
3. **Firestore service** (R6, R7). Head/record refs; approve transaction reads `part_0 … part_{n-1}` + project, writes
   record + head + `finalVideoUrl` by D12; withdraw transaction writes record, `current: null`, `DELETE_FIELD` on
   `finalVideoUrl`. Times `datetime.now(UTC)` (Timestamps).
   Done when: service tests with the existing Firestore mock show append-only records, `supersedes`, `current` = newest,
   both times `datetime`.
4. **`now` reader** (R3, R5). `services/rc3_final_approval_inputs.py` builds spec §5 `now` and D8 codes;
   `shots_left_out` from the cut doc's `leftOut`; `clips_stale` via `clip_is_current` with `rc3_calls.py`'s inputs.
   Read failure fails closed (503 `sheets_unreadable`).
   Done when: tests show stale clip → `clips_stale`, left-out shot → `shots_left_out`, a non-chosen draw stays current.
5. **Approve + withdraw routes** (R3–R7). Spec §6 checks in order; refusals in the `_refused` shape.
   Done when: `pytest tests/test_rc3_final_approval_route.py` covers each refusal code in order, 403 non-decider, admin
   approving another's cut, and the R6 two-part sequence.
6. **Accept access** (R3). `_get_project_job` replaces `_get_owned_job`, keeps 404/400.
   Done when: `test_rc3_cut_route.py` maker test replaced by "admin accepts another's cut"; rest unchanged and passing.
7. **Types, subscription, proxies**. Types, `subscribeToRc3FinalApprovals`, two proxies.
   Done when: `npx tsc --noEmit` clean; proxy test (pattern of `rc3-approvals/script`) forwards body and auth header.
8. **Strings** (R13). Spec §8 keys, `rc3_cut_accept`, D17 KO texts; `npm run i18n:generate`.
   Done when: `npm run i18n:check` and `npm run i18n:generate -- --check` pass.
9. **Panel** (R10, R12). `Rc3FinalApprovalPanel.tsx`: `now` from what the step loads for the picked part, one-shot
   reads for another approved chain; "Made from" with `rc3RunTags`, `docVersions`,
   `versionOfDigest(…, record.approvedAt, counts)`, `frameImages`, `drawOfKey`; parts line from `splitParts`; legacy line.
   Done when: panel tests cover approved, each change kind's line, not approved, legacy, labels left out when helpers
   give `null`; `npx tsc --noEmit` clean.
10. **Export rows** (R11). Mount the panel in `Rc3FinalCutStep.tsx`; "Approve as final" on completed deliverable rows
    with a confirm (foreseeable codes + reason field); "Approved" badge; badge swap.
    Done when: `Rc3FinalCutStep.test.tsx` passes with R11 cases added and old badge assertions updated.
11. **Stop the other writers** (R1, R2). Remove `set_project_final_video` from the cut handler and accept route; fix
    the `config.py` comment.
    Done when: handler and route tests assert no `finalVideoUrl` write; `_keep_end_state` tests unchanged; R1 test: an
    old `finalVideoUrl` survives a cut, an accept, and an approval that doesn't complete the set.
12. **Full checks** (all). Backend `pytest`, `npm test`, `npx tsc --noEmit`, `npm run lint` (exit code, incl.
    `mithril/no-raw-hangul`), both i18n checks.
    Done when: all exit 0. Then open the PR.
13. **Sandbox walk** (spec "Sandbox check"). After the PR merges and sandbox deploys: throwaway two-part project, the
    five-step walk. Writes sandbox Firestore; the shot redo is one paid video call — ask before running.
    Done when: each step matches the spec.

## Risks

| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: `now` read differently in steps 4 and 9** | Page can show current while the server refuses, or the reverse; the fixture tests the rule, not the readers | Server reuses the exact readers of `rc3_calls.py` clip carry-over; page reuses `isRc3ClipCurrent` / `isRc3FrameApproved` with the step's inputs; refusal returns the changes and the page shows them; sandbox walk checks both on one project |
| Deploy order | Step 11 without 9–10 → no new project can become "completed" | One PR, step 11 last; no partial merge |
| `drawnAt` vs cut time (D5) | ISO string vs Timestamp; a parse or timezone slip marks all or nothing out of date | UTC milliseconds on both sides; fixture cases one second before and after |
| Part count differs server vs page (D11) | Parts line may show a part the server doesn't count | Server decides `finalVideoUrl`; page only displays; test for a split with fewer parts than heads |
| Old tests encode today's behaviour | Maker check and `finalVideoUrl` writes are tested | Replaced in steps 6 and 11, named in the commits |
| One-shot reads in the panel | Opening a non-picked approved chain reads several docs | Only then; nothing subscribed |

## Rejected alternatives

- A switch: dropped (spec D1, #1080).
- Approval on the cut doc: a part's cuts spread over runs/directions/storyboards/plans; many subscriptions, and the
  transaction can't see other parts.
- One flat collection with a "current" query: query inside the transaction plus an index; per-part head = one read per part.
- Page sends left-out/stale codes: server would trust the page (against audit P0.3).
- Redo compared with the approval time: misses a redo between export and approval (spec D5).

## Proof

- R1: `test_rc3_cut_handler.py`, `test_rc3_cut_route.py`, `test_rc3_final_approval_route.py` (old `finalVideoUrl` kept).
- R2: `test_rc3_cut_handler.py`, `test_rc3_cut_route.py` (no `set_project_final_video`; `_keep_end_state` tests unchanged).
- R3: `test_rc3_final_approval_route.py` (codes in order, 403, admin); `test_rc3_cut_route.py` (admin accepts).
- R4: `test_rc3_final_approval_route.py` (`cut_draws_unknown`).
- R5: `test_rc3_final_approval_core.py` (`resolve_reason`), `test_rc3_final_approval_route.py`.
- R6: `test_rc3_final_approval_route.py` (two-part sequence, extra head, outdated source).
- R7: step 3 service tests.
- R8: `test_rc3_final_approval_core.py` over the fixture.
- R9: `finalApproval.test.ts` over the same fixture.
- R10, R12: `Rc3FinalApprovalPanel.test.tsx`.
- R11: `Rc3FinalCutStep.test.tsx`.
- R13: `npm run i18n:check`, `npm run i18n:generate -- --check`, `npm run lint` (exit code).
- Sandbox: step 13, sandbox only. No measurement, so no baseline.

## Out of scope

As in the intent and spec §10. Also deferred: a migration for the legacy project videos (5 production, 7 sandbox),
marking approvals in the project list, carry-forward between parts.
