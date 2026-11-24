# Spec: Each account has a balance it can see and a spend limit

- **Issue:** #1053
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** accepted
- **Date:** 2026-11-23

Additive. Ledger rows and `user_credits` docs written before this ships load as today. No
prompt change, no new job type. One new gate, `CREDIT_LIMIT_ENABLED` (default OFF), and one
new frontend setting, `NEXT_PUBLIC_CREDITS_PER_USD` (unset = show USD). The backend works
in USD everywhere; credits are a display conversion only.

---

## 1. Summary

- An admin grants an amount to a user account (and can add or subtract later). Grants are
  stored as their own rows. A running `granted_usd` total sits on `user_credits`.
- Balance = granted − spend since the first grant. Spend from before that grant is not
  counted (intent D2).
- Every ledger row records the account's balance after that charge. A row with no balance
  values (old rows, or an account with no grant) shows its cost only.
- On every RC3 stage, the step header shows a live balance chip: what is left, and what
  this project has spent. Clicking it opens this project's charges: per job, the amount
  deducted and the balance before and after.
- With the gate ON, the backend refuses work whose estimated cost exceeds the remaining
  balance before any provider call. An account with no grant is refused outright.

What the code showed:

1. **The ledger records spend but never limits it.** `record_credit` (`services/credits.py:178`)
   writes in one batch: a `credit_transactions` row (uuid id), then
   `user_credits/{uid}.total_used_usd += cost`, then global stats. Many rows per job is
   normal: there is one per LLM call. The ledger has no balance, grant or allocation
   concept anywhere.
2. **The user id is trustworthy and already joined.** Proxies send `X-User-Id` from the
   `mithril_session` cookie, and the backend books `job.user_id`. Ledger `user_id` =
   `mithrilUsers` doc id = `MithrilAuthContext.user.id`.
3. **RC3 bookings** (`book_rc3_cost`, `rc3_calls.py:39`, fail-open):
   - LLM calls in `rc3_script`, `rc3_direction`, `rc3_storyboard` and `rc3_video_request`
     book exact token cost.
   - `rc3_frame` books a flat $0.039.
   - `rc3_clip` books Seedance tokens, or `durationSec × 0.121968` marked `estimated`.
   - `rc3_music` books 2 rows.
   - TTS books through `record_tts_credit`.
   - Not booked: `rc3_cut` (free by design) and the scene-text vision check
     (`rc3_scene_text_check.read_frames`).
4. **There is no estimate before work starts.** The only cap is the RC3 video plan cap: the
   clip worker stops a chain with `ClipStopped("BUDGET_REACHED")` (`rc3_clip_generation.py:327`)
   by summing clip-doc costs.
5. **Jobs that start without a user submit:** storyboard fan-out of frame jobs
   (`rc3_storyboard_generation.py:195`) and the clip chain (`rc3_clip_generation.py:189`).
   Auto-start (#1023) already goes through the submit routes.
6. **The backend has no admin check.** `/credits/usage/*` takes any authenticated user and
   any `user_id`; only the Next.js proxy checks `session.role === 'admin'`. Admin role
   lives in `mithrilUsers/{id}.role`.
7. **No firestore.rules file in the repo.** The client already reads `job_queue` and the
   `rc3*` collections with `onSnapshot`. No client reads the credits collections today.
8. **One shell for all stages.** `Mithril.tsx` renders `StageRail` for every stage. On
   `integration/rc4-redesign` (988eb951) RC3 puts Prev/Next in that header through
   `StageRail`'s `nav` slot.

---

## 2. Decisions

| # | Decision | Why |
|---|---|---|
| S1 | **Grant rows.** New collection `credit_grants/{id}`: `user_id, amount_usd, note, granted_by, created_at`. The amount may be negative (a correction). Writing a grant also does `user_credits/{uid}.granted_usd += amount` in the same transaction. | Audit trail for every change to a balance. The payment system later writes the same rows (`granted_by: "payment"`), so it needs no redesign. |
| S2 | **Fresh start (D2).** The first grant on an account also sets `user_credits.baseline_used_usd = total_used_usd` and `first_grant_at`, read in the same transaction. Balance = `granted_usd − (total_used_usd − baseline_used_usd)`. Later grants leave the baseline alone. | One stored number, no rewrite of old rows, and `record_credit`'s increments stay as they are. |
| S3 | **No grant = no balance.** An account with no `granted_usd` shows "no credits granted" plus its spend. With the gate ON it is refused (D3). | Old docs load unchanged. |
| S4 | **Balance on every row.** `record_credit` becomes a Firestore transaction. It reads `user_credits`, then writes the row with `used_after_usd`, plus `balance_after_usd` when the account has a grant (`null` otherwise). If the transaction fails after retries, it falls back to today's batch write with no balance fields. | Before / deducted / after needs the balance at the moment of the charge. The fallback means a booking is never lost to contention: parallel frame draws hit the same doc. |
| S5 | **Per-project spend counter.** The same transaction increments `user_credits/{uid}/projects/{projectId}.used_usd`. | The chip shows "this project spent" live without summing rows on the client. |
| S6 | **Per job, not per row.** The charge list groups rows by `job_id`. Deducted = the sum of the job's rows. After = `balance_after_usd` of the job's latest row. Before = after + deducted. | One script job is several LLM rows, and the user thinks in operations. Defining "before" this way keeps the three numbers consistent even when jobs run in parallel. |
| S7 | **Gate `CREDIT_LIMIT_ENABLED`, default OFF.** Display (S4–S6, S10–S12) is always on. The gate only switches refusals (S8, S9). | Intent outcome 5: no limits during testing. |
| S8 | **Refusal at submit.** A pure `app/core/credit_limit.py` holds `remaining_usd(doc)`, `estimate_usd(job_type, request, context)` and `check(...)`. Every RC3 submit route that leads to a provider call (script, direction, storyboard, frame, video_request, clip, music) calls it before creating the job. When the check fails it returns 402 with `{code: "balance_too_low" \| "no_credits", message, balanceUsd, estimateUsd}`. `rc3_cut` is not checked because it is free. There is no reservation: two parallel submits can both pass, and the overshoot is bounded by one estimate each. **Unfinished jobs (step 16).** The check holds the estimates of the account's own unfinished RC3 jobs (`app/services/rc3_inflight.py`) against the balance: refuse when balance − held − estimate < 0. A job stops being held when it completes, fails, or has sat unfinished for 2 hours (stuck). The clip worker leaves out its own job. | "Before any provider call" (intent outcome 5). The intent accepts a slightly negative balance, so a hold or reserve system isn't worth building. A job is charged when it finishes, so without the hold, clips submitted while another renders all saw the same balance: step 16 had $0.86 pass two $0.61 clips and end at −$0.36. The hold needs no release logic, unlike a reservation. |
| S9 | **Chained work.** A storyboard's estimate includes its frames (`shots × 0.039`), so fan-out frames are not checked one by one and a storyboard is never left half drawn. The clip worker checks before each render, next to `BUDGET_REACHED`, and stops the chain with `ClipStopped("BALANCE_TOO_LOW")`. | Clips are where the money goes (90% of an episode), and the chain already has a clean stop path. |
| S10 | **Estimates come from measurement.** A frame costs $0.039. A clip costs `durationSec × 0.121968` plus a TTS estimate when it lip-syncs. Script, direction, storyboard (LLM part), video_request and music use the p90 actual cost per job from the ledger, taken by the step-1 audit (§4) and kept as constants in `credit_limit.py`. | Follows the measure-first rule. The p90 makes few refusals wrong in either direction. |
| S10a | **Admins are never blocked.** `check(...)` (S8) and the clip worker check (S9) skip any account whose `mithrilUsers/{uid}.role == "admin"`, read through the same `is_admin(uid)` lookup that `require_admin` uses. Admin spend is still booked with balance fields when the admin has a grant, and it shows in the chip, the panel and the credits page like anyone else's. A role change takes effect at the next submit or clip. | Rafi, 2026-11-23: admins are internal staff testing the product. Letting admins grant themselves would make the limit cosmetic anyway, so exempting them is the honest version, with no grant bookkeeping for internal accounts. |
| S11 | **Admin grants.** Backend route `POST /api/v1/credits/grants` and `GET /api/v1/credits/grants?user_id=`. The backend checks `mithrilUsers/{uid}.role == "admin"` through a new `require_admin` dependency. The Next.js proxy checks the session role too. In the admin Users tab, each user row gets a Balance column (USD) and a "Grant" action. Its dialog takes an amount in USD (may be negative) and a note, and lists past grants. | Admins always see USD (D1). The backend must not trust the proxy alone (finding 6). |
| S12 | **Display unit (D1).** `NEXT_PUBLIC_CREDITS_PER_USD` is unset by default, which shows `$x.xx`. When it is set, user-facing amounts show `round(usd × rate, 1)` credits. One formatter is used everywhere a balance or charge is shown to a user. Existing RC3 cost labels (clip cost, frame history, plan cap) keep USD for now. | The backend and ledger stay in USD, and the rate is chosen once when packs are priced. Converting the plan cap is a separate change (out of scope). |
| S13 | **Balance chip.** It sits in the `StageRail` title row on every stage of the RC3 project types, including stages 1–2. It shows the remaining balance (or "no credits granted", or "not limited" for an admin with no grant) and "this project: spent". It reads `user_credits/{uid}` and the S5 project doc through `onSnapshot`, so there is no polling. It turns amber below 10% of `granted_usd` and red at ≤ 0. | One place serves "every stage" (intent outcome 4). Placing it in the title row works whether or not 988eb951's header nav is present. |
| S14 | **Charges panel.** Clicking the chip opens a panel with this project's recent charges (S6): stage label, deducted, before → after, and an "estimated" mark. It is fed by `onSnapshot` on `credit_transactions where user_id == uid and project_id == pid order by created_at desc limit 50`. A new composite index is needed. | Intent outcome 3 and D6. |
| S15 | **Credits page (D6).** `/mithril/credits` gets a balance card on top (granted, spent since first grant, remaining) and the user's charges list (S6, all projects). New strings go through `t()`. The rest of the page stays as it is. | D6. The rest of the page's English strings are out of scope. |
| S16 | **Refusal messages.** The two new codes are mapped to localized text that includes the balance and the estimate. Every RC3 submit proxy passes an object `detail` through `submitError` (`rc3-script/orchestrator/autoStart.ts`). Today script, frame, clip, music and cut do not, and they drop or mangle object details. Auto-start shows the refusal as a normal failure, not a silent one. | A refusal must say why: the balance and what the step needs. It names no next step, because users do not know who the admin is (Rafi, 2026-11-24, step 16). A frame redraw or clip redo refusal shows on that frame card or shot row. |

---

## 3. Data

| Doc | New fields | Old docs |
|---|---|---|
| `user_credits/{uid}` | `granted_usd`, `baseline_used_usd`, `first_grant_at` | Missing = no grant (S3). |
| `user_credits/{uid}/projects/{pid}` | `used_usd`, `last_updated` (new) | Missing = 0. Spend before ship is not backfilled, so "this project" counts from ship. |
| `credit_transactions/{id}` | `used_after_usd`, `balance_after_usd` (nullable) | Missing = cost only, no before/after. |
| `credit_grants/{id}` | new collection (S1) | — |

There is no migration. Composite index: `credit_transactions (user_id, project_id, created_at desc)`.
The user-wide list on the credits page uses `(user_id, created_at desc)`.

## 4. Proof

1. **Baseline audit first (read-only, sandbox + prod with Rafi's OK).**
   `scripts/audit_rc3_job_cost.py` reports, per rc3 job type: jobs, median, p90 and max cost
   per job (rows summed by `job_id`), and the share of `estimated` rows. It sets the S10
   constants. The results get posted on #1053.
2. **Unit tests.**
   - `credit_limit` covers: remaining with and without a grant, fresh-start baseline, a
     negative grant, an estimate per job type, and a refusal at exactly the remaining amount.
   - `record_credit` covers: balance fields, the project counter, and the fallback write on
     transaction failure.
   - `require_admin` rejects a non-admin uid.
   - `check` passes an admin with no grant and a zero balance, and refuses the same
     account once its role is `user`.
   - The frontend formatter covers USD and the credits rate; the S6 grouping is tested on
     interleaved jobs.
3. **Sandbox, gate OFF.**
   - Grant $5 to a test account.
   - Run an RC3 episode.
   - Every charge in the panel shows before − deducted = after.
   - The chip's remaining = $5 − the ledger sum since the grant, within ±$0.01.
   - Nothing is refused.
4. **Sandbox, gate ON.**
   - Lower the balance below one storyboard estimate. Submit, and expect 402
     `balance_too_low` with a localized message and no job doc or provider call.
   - Let a clip chain cross zero, and expect it to stop with `BALANCE_TOO_LOW` after the
     current clip.
   - An account with no grant gets `no_credits` on its first submit.
   - An admin account with no grant submits and renders normally, and the chip shows
     "not limited".

## 5. Found, not fixed here

- `/api/v1/credits/usage/*` has no backend admin check (finding 6). The proxy checks the role,
  but any caller the backend authenticates directly (internal secret, Firebase bearer token)
  can read global usage. S11 adds `require_admin`. Applying it to
  `/usage/*` is a one-line follow-up and is listed in the plan as optional.
- Unbooked spend that makes the balance read high: `rc3_cut` (free by design) and the
  scene-text vision check (a Gemini call with no booking). This needs a separate issue.
- The `$199/month` subscription line hardcoded in `CreditsPage.tsx` is unrelated to balances
  (D4). It is left as is.

## 6. Open questions

None blocking. The credits-per-USD rate (intent Q1) only sets `NEXT_PUBLIC_CREDITS_PER_USD`.
