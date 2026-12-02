# Intent: RC3 video stage shows no overall progress

- **Author:** Rafi Ramadhan
- **Issue:** #1069
- **Type:** improvement
- **Status:** accepted
- **Date:** 2026-11-27

## Problem

Video generation on the RC3 video stage (`rc3-video`) is slow, and the clips render one at a
time: a chained clip starts the next `queued` shot when it ends (`rc3_clip_generation.py`
module docstring). A PD watching an episode render cannot see at a glance how far along it is.

The request (PD, with a reference mock of a "전체 진행률 44% · 4/9 컷 완료" bar) asks for:

1. overall progress (%) at the top of the screen;
2. the status of each cut in a list beside the detail;
3. each cut marked Completed / In Progress / Pending.

What the stage already has (`src/components/Mithril/Rc3Script/components/VideoSection.tsx`):

- Items 2 and 3 exist. The clip grid gives every shot a badge with five states: done, review,
  failed, busy, waiting (`VideoSection.tsx:1123-1155`, `:1414`). Clicking a cut opens it in the
  detail column next to the grid. A running clip shows its phase and ETA (`Rc3Progress`).
- Item 1 is missing. The plan card header has count chips ("N total · N done · N failed ·
  N busy", `:1175-1189`), but no single bar or percentage.
- The only bar in the plan card is the cost bar: spent vs. the plan's typed cap, which turns amber
  at 90% (`:1228-1233`). It sits where a reader expects a progress bar. Next to a new progress
  bar, two look-alike bars would measure different things (money vs. cuts).

## Proposed outcome

- The plan card shows one overall progress bar with a percentage and "x / y cuts done" for the
  plan's shots. It updates live as clips finish, with no reload.
- The cost bar is gone. Cost stays as text ("Cap: $x · Spent: $y") until #1054 changes that line.
- The plan card has exactly one bar, and it measures cuts.
- The per-cut grid, its five states and the detail column are unchanged.

## Affected users and systems

- Users: PD / creator on the video stage.
- Pipelines and project types: text-to-video, the project types whose stage list includes
  `rc3-video`.
- Stages: `rc3-video` only.
- Backend: none. The counts already come from clip docs the page subscribes to.
- Data: none new. Reads the existing clip `status` and plan `jobs`. Old plans must still load.
- Prompts: none.

## Constraints

- Frontend only. No new job type, field or gate.
- New label text goes through `public/translations.csv` (ko + en) and the typed `t()`.
- Must not conflict with #1054 (`intent/1054-rc3-video-two-money-limits/`). That intent keeps
  ownership of the cost text (balance / "Not limited" / "Cap (set before)"). This change only
  removes the bar, so #1054 no longer has a bar to touch.

## Out of scope

- Reworking the per-cut grid into a text table like the mock. The thumbnail grid stays.
- An ETA for the whole episode.
- Any change to cost limits, the cap field or the balance (#1054).
- Other RC3 stages.

## Measurement

No metric. Check on sandbox: start an episode render and watch the bar move from 0% to 100% as
clips finish. The x / y numbers must match the count chips. The plan card must show no cost bar.

## Decisions (Rafi, 2026-11-27)

- **D1 (Q1 → yes).** A clip in `review` (rendered, but its frame or prompt changed since) counts
  as done for the bar: it has a video. Its badge still says review.
- **D2 (Q2 → no).** A `failed` clip does not count as done. The bar stops short of 100% until the
  clip is redone; the failed count chip already says why.
- **D3 (Q3 → whole cuts).** The bar counts whole cuts only. Per-clip progress has a phase and an
  ETA, no percentage, so a running clip adds nothing until it finishes.
- **D4 (Q4 → always).** The bar shows whenever the plan has shots, including 0 / y before
  generation starts, the same as the count chips (`jobs.length > 0`).

## Open questions

None.
