# Plan: Each account has a balance it can see and a spend limit

Source: intent/1053-account-balance-and-spend-limit/intent.md, spec.md (accepted, aee73d53)
Issue: #1053
Status: accepted
Date: 2026-11-23
Branch: `sandbox` (intent bbf8339c and spec aee73d53 are already there)

## Context
Users can't see what they have spent or what they have left, and no account is limited. The
ledger (`credit_transactions`, `user_credits.total_used_usd`) is record-only. The spec adds:
admin grants, a balance stored on every charge, a live balance chip with a charges panel on
RC3 stages, and refusals behind `CREDIT_LIMIT_ENABLED` (default OFF). Admins are never
blocked. The backend works in USD. Credits are a frontend display rate
(`NEXT_PUBLIC_CREDITS_PER_USD`, unset = USD).

Deploy order: backend first. Every new field is additive and the gate is OFF, so the old
frontend keeps working.

## Files that change

**Backend (`mithril-backend/`)**
| File | Change | Req |
|---|---|---|
| `scripts/audit_rc3_job_cost.py` (new) | Read-only. Per rc3 job type: jobs, median, p90 and max cost per job (rows summed by `job_id`), and the estimated-row share. | S10, §4.1 |
| `app/config.py` | `credit_limit_enabled: bool = False` | S7 |
| `app/core/credit_limit.py` (new) | Pure: `remaining_usd(doc)`, `estimate_usd(job_type, ctx)` (p90 constants from step 1, frame 0.039, clip `durationSec × 0.121968` + TTS), `check(doc, is_admin, estimate) -> SpendDecision` | S2, S3, S8, S10, S10a |
| `app/services/credits.py` | `record_credit` becomes a transaction over the row, `user_credits` and `user_credits/{uid}/projects/{pid}`, writing `used_after_usd` and `balance_after_usd`. Global stats and the job doc stay outside the transaction. On transaction failure it falls back to today's batch. Adds `grant()` (sets the S2 baseline on the first grant), `list_grants()`, `list_balances()`, and `is_admin(uid)` (reads `mithrilUsers/{uid}.role`). | S1, S2, S4, S5, S10a, S11 |
| `app/api/deps.py` | `require_admin` dependency built on `is_admin`, plus an `AdminUser` alias | S11 |
| `app/api/rc3_spend.py` (new) | `enforce_spend(user, job_type, ctx)`: no-op when the gate is OFF; otherwise loads `user_credits`, calls `check`, and raises 402 `{code, message, balanceUsd, estimateUsd}` | S8 |
| `app/api/routes/rc3_{script,direction,storyboard,frame,video_request,clip,music}_jobs.py` | Call `enforce_spend` before the `create_rc3_*` call. Storyboard ctx = shot count of the approved direction; clip ctx = plan-job `durationSec`. Cut is not checked. | S8, S9 |
| `app/workers/handlers/rc3_clip_generation.py` | `BALANCE_TOO_LOW` stop next to `BUDGET_REACHED` (`:327-340`), gate-checked, admins skipped | S9, S10a |
| `app/api/routes/credits.py` | `POST /grants`, `GET /grants?user_id=`, `GET /balances` (all `AdminUser`). Optionally `AdminUser` on `/usage/*` too (spec §5). | S11 |
| `tests/test_credit_limit.py`, `tests/test_credits_balance.py`, `tests/test_credit_grants.py`, `tests/test_rc3_spend_gate.py` (new); `tests/test_rc3_clip_handler.py` (extended) | see Proof | all |

**Frontend (`src/`)**
| File | Change | Req |
|---|---|---|
| `services/firestore/types.ts` | `UserCredits`, `CreditTransaction` (new optional fields), `CreditGrant`, `ProjectSpend` | S1–S5 |
| `lib/credits/format.ts` (new) + test | `formatSpend(usd, rate)` and `groupChargesByJob(rows)` (S6 before/deducted/after) | S6, S12 |
| `services/firestore/credits.ts` (new) + test | `subscribeToUserCredits`, `subscribeToProjectSpend`, `subscribeToProjectCharges` (limit 50), `subscribeToUserCharges` | S13, S14 |
| `Mithril/hooks/useAccountBalance.ts` (new) + test | Combines the subscriptions; resets on `userId`/`projectId` change; `isAdmin` from `MithrilAuthContext` | S13 |
| `Mithril/shared/BalanceChip.tsx`, `Mithril/shared/ChargesPanel.tsx` (new) | Chip (amber below 10% of granted, red at 0 or less, "not limited" for an admin with no grant) and the panel | S13, S14, S10a |
| `Mithril/StageRail.tsx`, `Mithril/Mithril.tsx` | Chip in the title row for `isRc3ProjectType` (`config/projectTypes.ts:688`) | S13 |
| `app/api/rc3-*/orchestrator/submit/route.ts` (8) | Pass object `detail` and status 402 through `submitError` (`rc3-script/orchestrator/autoStart.ts`) | S16 |
| `Rc3Script/hooks/useRc3AutoStart.ts`, `Rc3Script/utils/autoStart.ts` | `balance_too_low` / `no_credits` shown as non-silent failures with localized text | S16 |
| `Rc3Script/components/VideoSection.tsx` | `clipErrorText` (`:88`) maps `BALANCE_TOO_LOW` to localized text | S9, S16 |
| `Mithril/CreditsPage.tsx` | Balance card plus user charges list (S6); new strings via `t()` | S15 |
| `app/api/mithril/admin/credits/{grants,balances}/route.ts` (new) | Admin-session proxies | S11 |
| `app/mithril/admin/page.tsx` | Users table Balance column (USD) and Grant dialog (amount ±, note, past grants) | S11 |
| `public/translations.csv` + generated module | ko/en strings for the chip, panel, refusals, card and dialog | S12–S16 |

**Added during implementation (not in the original table)**
| File | Change | Req |
|---|---|---|
| `mithril-backend/app/workers/handlers/rc3_calls.py` | `spend_decision(user_id, estimate_usd)`: the clip worker's check, shared with the route gate | S9, S10a |
| `mithril-backend/tests/test_credit_admin.py` (new) | `is_admin` / `require_admin` tests (step 3) | S11, S10a |
| `src/lib/credits/refusal.ts` + test (new) | Maps `balance_too_low` / `no_credits` to localized text with balance and estimate; shared by the hooks, auto-start and clip errors | S16 |
| `src/components/Mithril/shared/AccountBalanceCard.tsx` + test (new) | Credits page balance card plus the user-wide charges list (`subscribeToUserCharges`, limit 100) | S15 |
| `src/components/Mithril/shared/GrantCreditsDialog.tsx` + test (new) | Admin Grant dialog (amount ±, note, past grants) | S11 |
| `src/app/api/mithril/admin/credits/routes.test.ts` (new) | Admin proxy tests | S11 |
| `services/firestore/credits.ts` | Also `subscribeToAllBalances` (admin Balance column) | S11 |
| `Rc3Script/hooks/useRc3*Orchestrator.ts` (8), `RunDetail.tsx`, `DirectionSection.tsx`, `StoryboardSection.tsx`, `Rc3Script/utils/video.ts` | Show spend refusals through `refusal.ts` | S16 |
| `mithril-backend/app/workers/handlers/prop_design_sheet_generation.py` | A Gemini sheet books `image_call()["costUsd"]` (gemini-3-pro-image tokens, else its list price) instead of the flat 0.039. Found in step 16: 9 sheets booked $0.35 against about $1.45 real. | S4 |
| `mithril-backend/tests/test_prop_sheet_credit.py` (new) | Token cost, no-usage list price, and Flash fallback price | S4 |
| `Rc3Script/components/StoryboardSection.tsx`, `VideoSection.tsx` + tests | A frame redraw or clip redo error shows on that frame card or shot row (it was one line above the grid, off-screen). Found in step 16 B1. | S16 |
| `public/translations.csv` (+ generated) | Refusal, clip-stop and no-grant texts no longer say "ask an admin": users do not know who the admin is | S16 |
| `mithril-backend/app/services/rc3_inflight.py` + `tests/test_rc3_inflight.py` (new); `core/credit_limit.py` `check(..., committed)`; `api/rc3_spend.py`; `rc3_calls.spend_decision`; `rc3_clip_generation._check_balance` | Hold the estimates of the account's unfinished RC3 jobs against the balance (stuck after 2 h; the asking clip left out). 402 adds `committedUsd`; new `credit_refusal_balance_too_low_running` text. Found in step 16 B2. | S8, S9, S16 |

## Order of work
Backend steps 1–8 are committable alone, with pytest green. Frontend steps 9–15 each pass
`npx tsc --noEmit`, the vitest for touched files, and `npm run lint` (checked by exit code).

1. **Baseline audit** (S10, §4.1). Run read-only on sandbox; prod only with Rafi's OK. Post the table on #1053. Done when: p90 per rc3 job type is posted and the constants are chosen.
2. **Gate and pure core** (S2, S3, S7, S8, S10, S10a): `config.py` and `core/credit_limit.py`. Done when: `test_credit_limit.py` covers no grant, the fresh-start baseline, a negative grant, refusal at exactly the remaining amount, an admin passing at zero, and each estimate.
3. **Admin lookup** (S11, S10a): `is_admin` and `require_admin`. Done when: tests show a non-admin gets 403, an admin passes, and a missing user doc counts as non-admin.
4. **Ledger transaction** (S4, S5). *Riskiest step.* Done when: `test_credits_balance.py` covers the balance fields with and without a grant, the project counter increments, and the batch fallback runs when the transaction raises (row written, balance fields absent). `test_credits_estimated.py` stays green.
5. **Grants and admin routes** (S1, S2, S11). Done when: `test_credit_grants.py` shows the first grant sets the baseline, a second grant leaves it alone, a negative amount works, and routes refuse a non-admin.
6. **Submit gate** (S8, S9). Done when: `test_rc3_spend_gate.py` shows that with the gate OFF nothing changes; with the gate ON a low balance returns 402 `balance_too_low` and no job doc; no grant returns `no_credits`; an admin passes; cut is never checked.
7. **Clip chain stop** (S9). Done when: the extended `test_rc3_clip_handler.py` shows a chain stops with `BALANCE_TOO_LOW` before the render and no provider call is made.
8. **Deploy backend to sandbox** (gate OFF). Done when: a normal RC3 job books rows with `balance_after_usd` (null with no grant) and nothing else changes.
9. **Types and format** (S6, S12). Done when: tests show `format.test.ts` handles USD and the credits rate, and grouping is correct on interleaved jobs and on old rows with no balance.
10. **Subscriptions and hook** (S13, S14). Composite indexes `(user_id, project_id, created_at desc)` and `(user_id, created_at desc)` are created on sandbox (Rafi, console). Done when: the hook tests show it resets on project change and handles a missing doc.
11. **Refusal plumbing** (S16, S9). Done when: proxy tests show a 402 object detail reaches the hook as `{error, code}`, auto-start shows it, and the clip error text is localized.
12. **Chip and panel** (S13, S14, S10a). Done when: the component test renders all four states (balance, low, no grant, admin not limited) and the panel lists grouped charges.
13. **Credits page** (S15). Done when: the balance card and charges render; with no grant it says so.
14. **Admin grants UI** (S11). Done when: a grant made from the dialog appears in the Balance column live and in the grant history.
15. **i18n** (S12–S16): run `npm run i18n:generate` (and `-- --check`). Strings are added in each step; this step is the final check. Done when: the check passes and there are no raw-Hangul lint errors.
16. **Sandbox verification** (§4.3, §4.4). This needs a paid RC3 run (~$5–15) and Rafi's OK. Done when: every check in spec §4.3 and §4.4 passes, and the results are recorded in this plan.

## Risks
| Risk | Why it matters | Mitigation |
|---|---|---|
| **Step 4: `record_credit` is shared by every pipeline.** | A bug loses or double-books spend everywhere, not only in RC3. | Transaction covers only the row, user doc and project doc. Global stats and job doc keep their current writes. Any transaction exception falls back to today's batch, so a row is always written. Booking stays fail-open in the callers. |
| Contention: parallel frame draws (13+) all write `user_credits/{uid}`. | Transaction retries add latency. Exhausted retries would mean rows with no balance. | The fallback keeps the row. The panel shows "—" for a missing before/after. Measure the fallback rate in step 16 (log line). |
| Estimates too low or too high. | Too low lets a balance go further negative; too high refuses work that would fit. | Use the p90 from step 1. Constants live in one pure module and are easy to re-tune. The gate is OFF until payments arrive. |
| Composite index missing in prod. | The panel query fails. | The step 10 note and the step 16 checklist include creating it in prod before the frontend deploy. The hook shows the chip without the panel on a query error. |
| No firestore.rules in the repo. | The client reading `user_credits` and `credit_transactions` follows the existing open-read practice (`job_queue`). | Not changed here. Noted on #1053 for a security pass. |
| `is_admin` adds a Firestore read per submit. | Small latency. | One doc get, done only when the gate is ON. |

## Rejected alternatives
- **Reserve or hold the estimate at submit.** It needs release logic on every failure path. The intent accepts a slightly negative balance.
- **Summing project rows on the client for "this project spent".** It is unbounded per project and inaccurate past a 50-row limit. The S5 counter doc is one read.
- **A balance API polled by the frontend.** It breaks the no-polling rule. `onSnapshot` on `user_credits` is live for free.
- **Checking every frame of a storyboard fan-out.** That leaves half-drawn storyboards. The storyboard estimate covers its frames (S9).
- **Gating in the worker for every job type.** The job doc gets created and then fails. Checking at submit refuses before anything exists. Only the clip chain, which has no submit per clip, checks in the worker.

## Proof
- S1, S2, S11: `tests/test_credit_grants.py`; admin dialog check (step 14).
- S3, S8, S10, S10a: `tests/test_credit_limit.py`, `tests/test_rc3_spend_gate.py`.
- S4, S5: `tests/test_credits_balance.py`; sandbox §4.3 (remaining = grant − ledger sum within ±$0.01).
- S6, S12: `src/lib/credits/format.test.ts`.
- S9: `tests/test_rc3_clip_handler.py`; sandbox §4.4 clip chain stop.
- S13, S14: `useAccountBalance.test.ts`, `BalanceChip.test.tsx` (the panel is tested through the chip and the card, not on its own); sandbox §4.3 live update without reload.
- S15: `AccountBalanceCard.test.tsx` (it replaced the planned CreditsPage test; the page only mounts the card).
- S16: proxy tests; sandbox §4.4 refusal message.
- Baseline: step 1 p90 table on #1053. There is no threshold beyond the spec's ±$0.01 balance match.
- Every step: pytest, `npx tsc --noEmit`, vitest, `npm run lint` exit code, and `npm run i18n:generate -- --check`.

## Out of scope
Payments and purchase packs. A-pipeline stages. Booking `rc3_cut` and the scene-text vision
check (separate issue). Converting the existing RC3 cost labels and plan cap to credits.
Translating CreditsPage's existing English strings. Firestore rules.

## Progress
| Step | State | Evidence |
|---|---|---|
| 1 Baseline audit | Done (sandbox) | Table posted on #1053. Frame p90 0.1687 was the real gemini-3-pro-image price booked by rc4-redesign runs (8a9d60ffd), not retries. 8a9d60ffd cherry-picked as c7440033d; `FRAME_USD` raised to 0.17. Prod not audited. |
| 2–7 Backend | Done | 73f2f62e. 90 backend tests pass. |
| 8 Sandbox deploy (gate OFF) | Done | Deployed 0323ef98f 2026-11-23. Script job 0fe2255c: 2 rows, used_after_usd matches user total, balance_after_usd null (no grant), project counter = job cost. Frame job 75054512 (SH03): 0.16499 = 751 in x $2 + 1340 out x $120 + 224 thinking x $12 per 1M, imageCall on frame doc, under FRAME_USD 0.17. No fallback rows. Grant: $5 by an admin to a `user` account 05:43; baseline_used_usd = the 999 pre-grant rows (diff 0.0); 2 script rows after it, balance_after 4.9644 then 4.9141 = granted - spend since grant (diff 0.0). `GET /api/v1/credits/balances` on the server: non-admin 403, admin 200. |
| 9–15 Frontend | Done | Committed with this update. 986 vitest pass in 74 files; `tsc --noEmit` exit 0; `npm run lint` exit 0; `i18n:check` and `i18n:generate -- --check` exit 0. |
| 10 Firestore indexes | Done | `(user_id, project_id, created_at desc)` and `(user_id, created_at desc)` already existed on sandbox and prod (Rafi, 2026-11-23); charges panel and credits page load with no index error. |
| 16 Sandbox verification | Done | Part A (gate OFF) up to frames, 2026-11-23: 42 rows since the $5 grant, none missing a balance; every `balance_after_usd` = granted − (used_after − baseline); remaining 1.692542 = 5 − 3.307458. All 15 frames recomputed from their tokens by hand match ledger and frame doc. Prop sheets were booked at the flat 0.039 though drawn by gemini-3-pro-image; fixed to book the real call cost. Clips and music, 2026-11-24: 67 rows since the grant, none missing a balance, every balance exact; 2 clips × 5 s booked 0.60984 each (= 5 × 0.121968, equal to the clip docs' `costUsd`); 2 music jobs; balance crossed zero to −0.669686 with nothing refused (gate OFF). Plan `budgetUsd` 5.0 not reached. Sheet redraw after `ac06acb85` (job 1a12af6f, character): booked 0.198684 from token usage (not the 0.039 flat or 0.134 list price), balance −0.669686 → −0.86837 exact. Final cut skipped in Part A (ffmpeg only, $0); checked unrefused in Part B. UI (Rafi): chip updated live without reload; charges panel before/deducted/after and the credits page look right. Worker log: 0 `balance transaction failed` lines. Part A done. Part B: gate ON on sandbox 2026-11-24. B1: frame redraw at −$0.87 got 402, but the message rendered above the frames grid, off-screen; moved onto the frame card (and clip redo onto the shot row), wording without "ask an admin". B1 re-check after `a3ddd4306`: no job doc and no charge for the account since the refusal, balance unchanged at −0.86837. B2 (single-shot clips): $0.8636 passed SH003 at 01:39:07 and SH004 at 01:39:53, since a clip is charged only when it finishes; ended at −0.356124 (every charge exact). Fixed by holding unfinished jobs' estimates against the balance. B2 re-check after `2ba8290b3`: grant +1.25 (balance 0.893876); clip SH005 job f89087b2 accepted and charged 0.60984 (balance 0.284036, never below zero); no second clip job was created while it rendered (refused). B5: grant −2.0 (balance −1.715964), final cut export e584beec completed, not refused. B3: fresh `user` account RozN97 (no grant) ran project setup (id_converter, story_splitter: unchecked by design, $0.08) and no RC3 job was created (script refused). B4: admin zbRS2H with no grant submitted music 767e580b, completed, charged with no balance. On screen (Rafi): B1 refusal on the frame card; B3 "no credits yet"; B4 chip "Not limited". All §4.3 and §4.4 checks passed 2026-11-24. Not checked yet, left for later: sheets (`/prop-design-jobs` submit, ~$0.17 each) and project setup. |

Not done (optional, spec §5): `AdminUser` on `/credits/usage/*`.
No standalone test for `services/firestore/credits.ts`; it is exercised through the hook and card tests.
