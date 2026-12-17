# Plan: Sheets step says what to do first, and draws all remaining sheets at once

Source: intent/1158-rc3-sheets-step-needs-too-many-clicks/intent.md, spec.md
Issue: #1158
Status: accepted (2026-12-17)
Date: 2026-12-17

Two pull requests: Part 1 is small and useful alone; Part 2 spends money and needs its own review.

## Files that change

Paths are under `src/components/Mithril/Rc3Script/` unless they start at the root.

| File | Change | Req |
|------|--------|-----|
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | keys of spec §4; the second file is regenerated | R4, R15 |
| `steps/Rc3SheetsStep.tsx` | Part 1: the box, button moved. Part 2: Draw all / Stop, dialog, result line | R1–R7, R11–R14 |
| `utils/drawAll.ts` (new) | pure functions: what remains, what is left out, what may start next | R6–R10, R12 |
| `hooks/useDrawAll.ts` (new) | runs the queue over `sheets.draw`, watching rows and states | R5, R8–R11 |
| `utils/drawAll.test.ts`, `hooks/useDrawAll.test.tsx` (new), `steps/Rc3Steps.test.tsx` | tests | all |

## Part 1: instruction box and count

1. **Wording.** Add the two `prepare` keys, change `rc3_sheets_drawn_count`, regenerate.
   Done when: both i18n checks pass.
2. **Box.** Add it first in the page body and move the button into it (D1–D3).
   Done when: R1–R4 tests pass and the existing sheets tests stay green.
3. **Checks and sandbox.** Lint, `npx tsc --noEmit`, `npm run test`. On sandbox, open Sheets with a new script in
   Korean and English.
   Done when: the box shows, Prepare sheets removes it, and Draw becomes available.

## Part 2: Draw all remaining

4. **Pure functions.** Given rows, states, the identity list and the series offers: the entries to draw, those left
   out and why, and the next ones to start under the limit of 3.
   Done when: unit tests cover R6–R10 and R12, including a chain of links and a failed base.
5. **Queue hook.** Start, stop, and continue as rows and states change. A character or prop ends when its state
   leaves `generating`, not when `draw` resolves (spec fact 4).
   Done when: R5, R8 and R11 pass, and R9 passes with the real `useRc3Identity` and a faked fetch.
6. **Page.** Button, dialog, Stop and the result line.
   Done when: R7, R12, R13 and R14 component tests pass.
7. **Checks and sandbox.** As step 3. This step draws real, paid pictures, so ask before running it. Use a script with
   a linked child and adult, one finished sheet, and at least one place and one prop.
   Done when: the finished sheet is unchanged, the base is drawn before its linked version, and Stop starts nothing new.

## Risks

| Risk | Mitigation |
|------|------------|
| **Riskiest: step 5.** Ending on `draw` resolving would break both the limit and the order | The rule is stated in step 5 and tested with jobs that finish later |
| A row is drawn twice | `sheets.draw` guards each row; the queue keeps its own set of started rows |
| `Rc3SheetsStep.tsx` was just changed by #1156 | New blocks only; Part 1 goes first |

## Rejected alternatives

- **Prepare entries automatically:** opening a page would write to the project.
- **Start every drawing at once:** breaks linked characters, makes Stop useless and fills the shared image limit.
- **A backend batch job:** survives leaving the page, but places are drawn by the page today, so it is a much larger change.
