# Intent: Each account has a balance it can see and a spend limit

- **Author:** Rafi Ramadhan
- **Issue:** #1053
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-23

## Problem
Users cannot see how much they have spent or how much they have left, and no account has a
spending limit. Requirement from users (2026-11-23): "Users should always be able to check
their usage and remaining balance in Mithril, and their usage must be limited based on their
allocated budget."

What exists today:
- Spend is recorded, not limited. `credit_transactions` (one row per job, USD provider cost)
  and `user_credits.total_used_usd` per user (`mithril-backend/app/services/credits.py`).
  RC3 spend reaches it since #1014. There is no balance, no allocation, no deduction.
- Usage is visible only on a separate page (`/mithril/credits`, and the admin view in
  `/mithril/admin`), in USD, as totals. Nothing on a stage shows what one generation cost or
  what is left.
- Some RC3 spend is still unbooked: `rc3_cut` (#1017). Subscription providers (ModelsLab
  backgrounds) book $0.
- The only limit in the product is RC3's per-run video cost cap (`lastBudgetUsd`, #1023),
  which caps one run, not an account.

A payment system will come later and set each account's balance from purchases. During the
current testing phase, no limits are enforced.

## Proposed outcome
1. **Per-account allocation.** An admin can grant a user account an amount and add more
   later (top-up). Accounts hold different amounts. One running balance per user account,
   drawn down by spend; no periodic reset. Spend counts from the first grant: an account
   starts at its granted amount, whatever it spent before.
2. **Credits, when a rate exists.** Balance and deductions show in credits, converted from
   the ledger's USD cost at one rate held in a setting. Until that rate is set, everything
   shows in USD. Admins can always see USD.
3. **Every charge is visible when it happens.** After any operation that books cost, the user
   can see the balance before, the credits deducted for that operation, and the balance after.
4. **Every RC3 stage shows the balance and what was spent.** Remaining balance and credits
   spent (on this run / project) are visible on each RC3 stage, updating live as jobs finish,
   without reloading.
5. **Limit enforcement exists but is off in testing.** Behind a gate that defaults OFF:
   when on, a submit whose estimated cost exceeds the remaining balance is refused with a
   clear message, before any provider is called. Actual cost is deducted when the job
   finishes, so a balance may go slightly negative. An account with no grant is blocked
   ("no credits") until an admin grants some. When the gate is OFF, balances and
   deductions still show; nothing is blocked.
6. Subscription-priced spend (ModelsLab backgrounds, $0 in the ledger) costs 0 and still
   shows as a 0 charge.
7. Full charge history: the existing credits page for the user, plus a per-project history
   opened from the balance shown on each stage.
8. Spend that is booked today still books the same way; no job loses its ledger row.

## Affected users and systems
- Users: PD / creator (see balance and charges), admin (sets and tops up allocations).
- Pipelines and project types: RC3 (the main pipeline; A is retired). Both RC3 project types.
- Stages: RC3 stages, by key: the `rc3-*` stages 40-45 (story, sheets, script, direction,
  storyboard/frames, video, final cut).
- Backend: `services/credits.py` (ledger), `api/routes/credits.py`, every RC3 submit route
  (refusal when gated on), RC3 handlers that book cost (`book_rc3_cost` in
  `workers/handlers/rc3_calls.py`).
- Data: `credit_transactions`, `user_credits`, `mithril_users`; existing ledger rows and users
  with no allocation must still load (no allocation = shown as such, never a crash).
- Prompts: none.

## Constraints
- New enforcement gate defaults OFF.
- No backfill decisions are made here; past spend already in `user_credits.total_used_usd`
  is a fact the design must account for (see Open questions).
- Cost estimates come from the backend; no pricing knobs for users.
- Must survive concurrent jobs from the same account (two tabs, chained auto-starts).
- Later payment system must be able to add to a balance without redesign.
- Korean-first UI strings via `public/translations.csv`.

## Out of scope
- Payment, purchase packs, invoices.
- Retired A-pipeline stages.
- Changing provider prices or how cost is computed per job (only how it is shown and limited).
- Booking `rc3_cut` spend (tracked under #1014/#1017; noted as a gap, not fixed here).

## Measurement
- Baseline to take first: share of RC3 jobs in the last N days whose ledger row exists and
  whose cost is exact vs. `estimated: true`; and how far estimates differ from actual cost
  per job type (decides how negative a balance can go).
- Done when: on sandbox, an account with an allocation runs an RC3 episode; each charge
  shows before / deducted / after; the per-stage balance matches the ledger total within
  rounding; with the gate ON, a submit above the remaining balance is refused and no
  provider call is made.

## Decisions (Rafi, 2026-11-23)
- D1 Unit: credits at a rate chosen when purchase packs are priced; rate is a setting;
  USD shown until it is set.
- D2 Prior spend: start fresh; spend counts from the first grant.
- D3 No grant with gate ON: blocked until an admin grants.
- D4 Subscription spend: 0 credits, still shown.
- D5 Balance owner: per user account (ledger is already keyed by `user_id`); no team pool.
- D6 History: credits page + per-project history from each stage's balance.

## Open questions
1. Credits per USD. Owner: product owner, when purchase packs are priced. Not blocking:
   USD is shown until then.
