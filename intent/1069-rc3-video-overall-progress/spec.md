# Spec: RC3 video stage shows overall progress

- **Issue:** #1069
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** accepted (Rafi, 2026-11-27)
- **Date:** 2026-11-27

Frontend only, `rc3-video` stage. No backend, Firestore field, prompt or gate change.

---

## 1. Summary

The video plan card gets one overall progress bar, built from the clip states the page already
computes. It shows a percentage and "x / y cuts done" and updates live from the clip subscription.
The cost spend bar is removed, and the cost line stays as text.

## 2. Facts (from code, 2026-11-27)

1. The plan card is the first `<section>` of `VideoSection`'s plan detail (`VideoSection.tsx:1162`).
   Its first row holds the status pill, the count chips and the action buttons (`:1163-1219`). Under
   that row sits a three-column grid: cost, length, aspect (`:1221-1258`).
2. The page's shots are `jobs = plan.plan?.jobs ?? []`, with one shot per job:
   `shotIds = jobs.map((job) => job.shot_ids[0])` (`:996-997`).
3. `clipState(shotId)` gives each shot one of `done | review | failed | busy | waiting`.
   `counts` tallies them over `shotIds` (`:1123-1146`). The count chips render only when
   `jobs.length > 0` (`:1175`).
4. Clip docs arrive live from a Firestore subscription, and `counts` is recomputed on every render.
   No new subscription is needed.
5. The cost column holds the text "Cap: $x · Spent: $y" (`:1224-1227`) and, under it, a bar of
   `spentShare = spent / plan.budgetUsd` that turns amber at 90% (`:1156`, `:1228-1233`).
   `spentShare` is used nowhere else.
6. Per-clip progress (`Rc3Progress`, `:468`) has a phase and an ETA, no percentage.
7. The existing test "shows cap, spent with redo history…" (`VideoSection.test.tsx:284`) checks the
   cap and spent text, not the bar.
8. `src/components/shadcnUI/Progress.tsx` (Radix) is styled with `bg-primary`, which the Mithril
   theme does not use. The cost bar's own markup uses the Mithril tokens
   (`bg-white/[0.06]`, `bg-brand-gradient`).

## 3. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | Done = `counts.done + counts.review`. Total = `shotIds.length`. | Intent D1 and D2: `review` has a video, `failed` does not count. |
| D2 | Percent = `Math.floor(done * 100 / total)`. 0 when total is 0. | Floor, so 100% only when every cut is done. Intent D3: whole cuts only. |
| D3 | The bar renders when `jobs.length > 0`, the same condition as the count chips. | Intent D4: 0 / y shows before generation starts. |
| D4 | Placement: a full-width row in the plan card, between the status row and the cost/length/aspect grid. | Fact 1. It sits at the top of the card, under the status, as in the mock. |
| D5 | Row content: label left, "NN%" and "x / y cuts done" right, bar below at full width. New keys `rc3_video_progress` (KO `전체 진행률`, EN `Overall progress`) and `rc3_video_progress_done` (KO `{done}/{total} 컷 완료`, EN `{done} / {total} cuts done`). | Follows the mock. Typed `t()`, Korean first. |
| D6 | Bar markup reuses the cost bar's Mithril tokens: track `bg-white/[0.06]`, fill `bg-brand-gradient`, fill `bg-status-completed` at 100%. It carries `role="progressbar"`, `aria-valuenow`, `aria-valuemin=0`, `aria-valuemax=100` and the D5 label as `aria-label`. Width eases with a CSS transition. `data-testid="video-overall-progress"`. | Fact 8: the shadcn `Progress` does not match the theme. The ARIA attributes give screen readers the value. |
| D7 | The percentage is computed by a pure, exported helper `overallClipProgress(counts, total) -> { done, total, percent }` next to `clipState`. | It can be unit-tested without rendering. |
| D8 | Remove the cost bar `<div>` and `spentShare` (fact 5). The cost column keeps its label and the "Cap · Spent" text unchanged. | Intent outcome: one bar on the card. #1054 owns the text. |
| D9 | Failed clips get no special bar colour. The failed count chip already shows them. | Intent D2. Keeps the bar one meaning: cuts done. |

## 4. Requirements

- R1. With a plan whose shots are 2 done, 1 review, 1 failed, 1 busy and 4 waiting (9 total), the
  bar shows `33%` and "3 / 9 cuts done", and `aria-valuenow` is 33.
- R2. All shots done (or review) shows `100%` and uses the completed fill. 8 of 9 shows `88%`, never 100%.
- R3. A plan with jobs and no clips yet shows `0%` and "0 / y cuts done".
- R4. A plan with no jobs renders no bar.
- R5. When a clip doc changes from `generating` to `done`, the bar updates without a reload.
- R6. The plan card has no element showing the spend share. The cap and spent text still render
  (the existing test at `VideoSection.test.tsx:284` still passes).
- R7. `overallClipProgress` returns `{0, 0, 0}` for total 0, and floors the percentage.
- R8. Both new keys exist in `public/translations.csv` with ko and en. `npm run i18n:check` and
  `npm run i18n:generate -- --check` pass.

## 5. Risks and proof

- **Risk: the count can disagree with the chips.** Both read the same `counts`, so they cannot drift.
  R1 checks them side by side.
- **Risk: "review counts as done" reads as finished while a cut still needs a look.** Accepted
  (intent D1). The review chip and badge still flag it.
- **Risk: #1054 edits the same cost column.** This change removes only the bar and leaves the text
  as it is, so #1054 rebases onto a smaller block.

Proof:

1. Unit: `overallClipProgress` for total 0, a mixed case (R1), 8/9 (R2) and 9/9 (R7).
2. Component (`VideoSection.test.tsx`): the mixed plan (R1), all done (R2), no clips (R3), no jobs
   (R4), a rerender with one clip flipped to `done` (R5), and no spend bar (R6).
3. `npm run lint` (exit code), `npx tsc --noEmit`, `npm run test`, the i18n checks (R8).
4. Sandbox: open an RC3 project's video stage and start a render. The bar steps up as each clip
   finishes, its x / y matches the chips, and no cost bar shows.

## 6. Open questions

None.
