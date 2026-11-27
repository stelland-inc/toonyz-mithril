# Plan: RC3 video stage shows overall progress

Source: intent/1069-rc3-video-overall-progress/intent.md, spec.md
Issue: #1069
Status: accepted (Rafi, 2026-11-27)
Date: 2026-11-27

## Files that change

Frontend only. No backend, Firestore field, prompt or gate. Covers every project type whose stage
list includes `rc3-video`.

| File | Change | Req |
|------|--------|-----|
| `public/translations.csv` | add `rc3_video_progress` (전체 진행률 / Overall progress) and `rc3_video_progress_done` ({done}/{total} 컷 완료 / {done} / {total} cuts done), next to `rc3_video_count_*` | R8 |
| `src/lib/i18n/translations.generated.ts` | regenerated | R8 |
| `src/components/Mithril/Rc3Script/components/VideoSection.tsx` | lift `ClipState` to module level (today inside `PlanDetail`); add exported pure `overallClipProgress(counts, total)`; render the progress row in the plan card between the status row and the cost/length/aspect grid; remove `spentShare` and the cost bar `<div>` | R1–R7 |
| `src/components/Mithril/Rc3Script/components/VideoSection.test.tsx` | new `describe('overall progress (#1069)')`: helper unit cases and component cases | R1–R7 |

## Order of work

Each step is committable on its own and leaves the tree green. Run `npx tsc --noEmit` after each.

1. **i18n keys** (R8). Add the two rows (ko and en filled, other columns empty, like the
   neighbouring `rc3_video_count_*` rows). Run `npm run i18n:generate`.
   Done when: `npm run i18n:check` and `npm run i18n:generate -- --check` pass.
2. **Pure helper** (R7; R1/R2 numbers). Lift `type ClipState` to module level. Add
   `export function overallClipProgress(counts: Record<ClipState, number>, total: number)`
   returning `{ done: counts.done + counts.review, total, percent: total ? Math.floor(done * 100 / total) : 0 }`.
   Unit cases: total 0 → `{0, 0, 0}`; 2 done + 1 review + 1 failed + 1 busy + 4 waiting →
   `{3, 9, 33}`; 8 / 9 → 88; 9 / 9 → 100.
   Done when: tests green, tsc clean.
3. **Progress row** (R1–R5). Render only when `jobs.length > 0`. Label left; `NN%` and "x / y"
   text right; full-width bar below. Track `bg-white/[0.06]`, fill `bg-brand-gradient`
   (`bg-status-completed` at 100%), `transition-[width]`. `role="progressbar"`,
   `aria-valuenow` / `aria-valuemin=0` / `aria-valuemax=100`, `aria-label` = the label,
   `data-testid="video-overall-progress"`. Add as a new block only; do not move existing JSX.
   Component cases on the existing 2-shot fixture: SH1 done + SH2 generating → 50%, "1 / 2";
   rerender with SH2 done → 100% with the completed fill (R2, R5); no clips → 0%, "0 / 2" (R3);
   plan with `jobs: []` → no bar (R4).
   Done when: tests green, tsc clean.
4. **Remove the cost bar** (R6). Delete `spentShare` and the bar `<div>`; keep the "Cap · Spent"
   text. Test: the cost column has no bar element; the existing "shows cap, spent with redo
   history…" test still passes.
   Done when: tests green, tsc clean.
5. **Full checks.** `npm run lint` (report exit code), `npx tsc --noEmit`, `npm run test`.
   Done when: all exit 0.
6. **Sandbox check** (manual; an existing render or one Rafi starts). Open an RC3 project's video
   stage and start a render. Done when: the bar steps up as each clip finishes, x / y matches the
   count chips, and no cost bar shows.

## Risks

| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: step 3**, editing `VideoSection.tsx` (1,795 lines). The `PlanDetail` header is also #1054's next edit. | Merge conflict, or a broken existing header test | New block only, no moved JSX; the full `VideoSection.test.tsx` suite must stay green |
| Bar and count chips disagree | Users stop trusting the page | Both read the same `counts`; step 3 test checks them together |
| Test fixture has only 2 shots | The R1 mixed-state numbers cannot be shown in a render | R1 numbers covered by the step 2 helper unit cases; the render test proves the wiring |
| `review` counted as done reads as finished | A PD may miss a stale cut | Accepted (intent D1); the review badge and chip still flag it |

## Rejected alternatives

- **shadcn `Progress` (Radix):** styled with `bg-primary`, which the Mithril theme does not use;
  overriding it is more code than the plain markup.
- **Separate util file for the helper:** about five lines and tied to `ClipState`, which only
  `VideoSection.tsx` has. A separate file would also have to export the type.
- **Partial progress for a running clip:** per-clip progress has no percentage (spec fact 6,
  intent D3).

## Proof

- R1, R2, R7: helper unit cases (step 2), `VideoSection.test.tsx`.
- R2, R3, R4, R5: component cases (step 3), `VideoSection.test.tsx`.
- R6: no-bar case plus the existing cap/spent test (step 4), `VideoSection.test.tsx`.
- R8: `npm run i18n:check`, `npm run i18n:generate -- --check`.
- All: `npm run lint` exit 0, `npx tsc --noEmit`, `npm run test`; then the sandbox check (step 6).
- No baseline needed: display-only change, no metric.

## Out of scope

- Per-cut table redesign (the thumbnail grid stays).
- An ETA for the whole episode.
- Cost text, cap field and balance (#1054).
- Other RC3 stages.
