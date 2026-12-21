# Plan: "Draw all remaining" reuses the series' own sheets and draws only what the script uses

Source: intent/rc3-draw-all-draws-the-wrong-sheets/intent.md, spec.md
Issue: none yet (follows #1158)
Status: draft
Date: 2026-12-21

Two pull requests. Part 1 (backend offer) is safe alone: it only removes wrong-age offers from the card. Part 2
(frontend batch) depends on its `references` field and changes what a paid batch does.

## Files that change

Frontend paths are under `src/components/Mithril/Rc3Script/` unless they start at the root.

| File | Change | Req |
|------|--------|-----|
| `mithril-backend/app/core/story_entities.py` | `series_index` also returns `ages` (D3) | R2, R4 |
| `mithril-backend/app/core/rc3_series_assets.py` | `offers()`: D1 match, D2 `references` | R1–R5 |
| `mithril-backend/app/services/rc3_series_assets.py` | pass `ages`; `use()` refuses a reference | R6 |
| `mithril-backend/tests/test_rc3_series_assets.py` | the sandbox layout (레온, 엘리사, 윌리엄, a place) as fixtures | R1–R6 |
| `src/lib/rc3/rc3SeriesAssets.ts` | `Rc3SeriesSheetReference`, `references` on `Rc3SeriesAssets` | R11 |
| `hooks/useRc3SeriesAssets.ts` | `referenceFor(entityId)`, and canon offers as references for the batch (D4) | R7 |
| `utils/sheets.ts` | `inScript` on character rows (D7) | R7 |
| `utils/drawAll.ts` | D5 groups; reuse counts as a coming base (D8) | R7, R9, R12 |
| `hooks/useDrawAll.ts` | reuse phase, then refresh, then the queue; reference anchor on the draw | R8–R11 |
| `hooks/useRc3Sheets.ts`, `utils/nextDrawing.ts` | `Rc3DrawOptions.seriesAnchor`, used when no project anchor (D9) | R11, R14 |
| `steps/Rc3SheetsStep.tsx` | button count, confirmation lines, line beside the button | R12, R13 |
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | spec §4; the second file is regenerated | R16 |
| `utils/drawAll.test.ts`, `hooks/useDrawAll.test.tsx`, `steps/Rc3SheetsStep*.test.tsx` | tests | R7–R14 |

## Part 1: the offer matches the age (backend)

1. **Ages in the index.** `series_index` collects `ageCategory` per variant ID per project, from the glossaries it
   already walks.
   Done when: a unit test reads the ages of a two-episode fixture.
2. **Offer rule.** In `offers()`, per other episode: same ID, else same known age, else nothing; collect the
   other-age sheets as `references` (nearest episode first). Places and items unchanged.
   Done when: R1–R5 tests pass, and every existing test in `test_rc3_series_assets.py` still passes unchanged.
3. **Use refuses a reference.** `use()` matches only `offers` (already true once references are a separate list);
   add the test.
   Done when: R6 passes.
4. **Check on sandbox (read only).** Rerun the offer computation on project `1mLGhlj6QIGqG0b4ivwd` with the local
   script used for the intent.
   Done when: 엘리사 → `C_ELISA_PRESENT`, 레온 → `C_LEON_PRESENT`, 윌리엄 and 2황비궁 unchanged, no references.

## Part 2: the batch fills (frontend)

5. **Types and row flag.** `references` in the client type; `referenceFor`; `inScript` on character rows.
   Done when: `npx tsc --noEmit` passes and existing sheets tests stay green.
6. **Plan groups (pure).** `planDrawAll` returns `reuse`, `reference`, `draw`, `outside`, `unapproved`, `blocked`;
   one group per entry (D5); a reused base counts as coming (D8).
   Done when: unit tests cover R7, R9's ordering input and R12, with the sandbox project as one fixture.
7. **Reference anchor.** `Rc3DrawOptions.seriesAnchor` becomes the anchor in `rc3NextDrawing` when the row has no
   project anchor, as `Rc3VariantAnchorDetails` with `source: "sheet"`.
   Done when: R11 tests pass, and a draw without the option sends exactly what it sent before (R14).
8. **Queue.** `useDrawAll.confirm`: apply each reuse in turn (errors kept per entry, D10), refresh rows, then start
   the existing queue over `reference` + `draw`; a reference entry is drawn with its `seriesAnchor`.
   Done when: R8–R10 pass with a faked `applyRc3SeriesSheet`, including one refusal and a linked base that is reused.
9. **Page.** Button count, confirmation (D12), line beside the button (D13), wording.
   Done when: R12, R13 component tests pass; both i18n checks pass.
10. **Checks and sandbox.** Lint, `npx tsc --noEmit`, `npm run test`, backend tests. On sandbox, project
    `1mLGhlj6QIGqG0b4ivwd` (no paid call expected, R15). The reference path draws a real picture, so ask before it:
    a project whose series has only another age of a character.
    Done when: R15 holds, and the reference draw's job shows the series sheet in `identity_anchors_used`.

## Risks

| Risk | Mitigation |
|------|------------|
| **Riskiest: step 8.** Draws starting before reuses land would redraw a reused entry or miss a linked base | The queue starts only after the refresh; the plan recomputes from the refreshed rows; tested with a slow fake |
| Step 2 removes offers someone relied on (a renamed ID of another age) | That case becomes a reference draw, which keeps the face; covered by R3 |
| `utils/drawAll.ts` and `useDrawAll.ts` are fresh (#1158) | Extend the plan types; keep `nextDrawAll` unchanged |
| A reuse rewrites the description (spec §6) | Shown in the sandbox check; no change to `copy_fields` here |

## Rejected alternatives

- **Exact ID only for offers:** a renamed ID of the same age would be redrawn and paid for.
- **Keep leaving series entries out, with a note only:** leaves the cards empty and invites one-by-one redraws.
- **Remove story-pack-only cards:** Direction can still put a listener in a shot (Audit P1.2); intent D2 keeps them.
- **Apply reuses on the server in one call:** a new route; the existing `use` already recomputes and guards each one.
