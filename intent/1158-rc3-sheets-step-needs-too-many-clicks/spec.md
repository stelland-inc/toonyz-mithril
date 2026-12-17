# Spec: Sheets step says what to do first, and draws all remaining sheets at once

- **Issue:** #1158
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Isakh
- **Status:** accepted (2026-12-17)
- **Date:** 2026-12-17

Frontend only, `rc3-sheets` stage. No backend, Firestore field, prompt or gate change.

---

## 1. Summary

Part 1: an instruction box holding the Prepare sheets button, and a shorter count.
Part 2: a "Draw all remaining (n)" button that queues the existing per-entry draw.

## 2. Facts (from code, 2026-12-17)

1. Prepare sheets (`Rc3SheetsStep.tsx:354`) shows in the toolbar while a row has no `docId`. `createEntries` only
   writes empty entries; it draws nothing. Draw is disabled without a `docId` (`:582`).
2. The count is `rc3_sheets_drawn_count`, used as the progress bar's label and as visible text (`:346`, `:350`). It
   counts rows with an `imageRef`.
3. `sheets.draw` runs per row and guards against a second draw of the same row. Different rows can draw together.
4. Characters and props: `draw` resolves when the job is **submitted**. The row stays `generating` until the job's
   snapshot lands the picture or fails. These jobs survive a reload.
5. Places: the open page requests the picture, uploads it and saves it (`drawBackground`). Reloading or closing the
   page can lose a picture being drawn.
6. A character linked through `inheritsFrom` is drawn with its base's picture. If the base has none, it is drawn
   without that reference (`variantAnchorDetails`, `rc3Identity.ts:182`).
7. With the age switch on, the base comes from `variantBases` and only its **approved** face crop is used
   (`recordAnchor`). Drawing the base is then not enough: the PD must approve the crop.
8. The identity list is read again when a character's picture changes, and `identity.forDraw` waits for a running read.
9. `series.offerFor(row.id)` gives a reusable sheet from another episode.
10. The backend allows 6 Gemini image calls at once across all projects (`rate_limiter.py`).
11. `ConfirmDialog` exists in `@/ui`.

## 3. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | The box shows when `!sheets.loading` and a row has no `docId`, and stays while `sheets.creating`. It sits first in the page body, above the intro. | It is the first thing to do. It returns if a later script adds an entry. |
| D2 | The button moves from the toolbar into the box. | One button, next to its explanation. |
| D3 | The box gives the number of unprepared entries and says that preparing draws nothing yet. | Otherwise "0/9 drawn" after the click looks like a failure. |
| D4 | The count becomes `{drawn}/{total} drawn` / `{drawn}/{total} 완성`. | Intent D4. Same style as `rc3_video_progress_done`. |
| D5 | "Remaining" = has a `docId`, has no `imageRef`, is not drawing now. Failed entries without a picture count. | Never replaces a picture or draws one twice. |
| D6 | Entries with a series offer are left out and counted in the confirmation. | Intent D5, fact 9. |
| D7 | The button sits in the toolbar beside the count. It is hidden while entries need preparing or when it has nothing to draw. Its number is what it would draw, without the entries left out by D6, D11 and D12. | One clear action at a time, and the number matches the confirmation. |
| D8 | A `ConfirmDialog` lists the split by kind, says each picture is a paid generation, and asks to keep the page open. It warns when there is neither a style text nor style images. | Cost, fact 5, and the existing no-style hint. |
| D9 | At most 3 entries of the batch draw at once. | Fact 10: leaves room for others, and Stop still has an effect. |
| D10 | Each entry goes through `sheets.draw(row, identity.forDraw)`, as its own button does. | The same request, checks and errors. |
| D11 | A linked character waits until its base has a picture. If the base fails or is stopped, it is not drawn, and the result says so. Right before the draw, the base's picture is confirmed on the list that draw then uses. A character whose base gets no sheet here at all is left out, and the confirmation says so. | Fact 6: drawing it anyway pays for a face that may not match. |
| D12 | With `variantBases`, a character whose base has no approved face is left out, and the confirmation says so. | Fact 7: the batch cannot approve a crop. |
| D13 | If the identity list cannot be read, characters known to be linked are not drawn. With no list at all, Draw all does not start and says why. | The order is unknown without it. Only applies with identity assets on. |
| D14 | While running, the button becomes Stop. Stop starts nothing new; entries already drawing finish. | No cancel exists for a started drawing (out of scope). |
| D15 | One failure does not stop the others. The entry shows its usual error, and Draw all can be pressed again. | D5 counts it as remaining. |
| D16 | The queue lives in the open page. Leaving the step ends it; started jobs finish. | No backend change. The rest are still "remaining" on return. |

## 4. Wording

Accepted (intent D6).

| Key | KO | EN |
|---|---|---|
| `rc3_sheets_prepare_title` | 준비가 필요한 설정화가 있습니다 | Some sheets need preparing |
| `rc3_sheets_prepare_body` | 대본에 나오는 캐릭터·배경·소품 중 {count}개가 아직 준비되지 않았습니다. ‘설정화 준비’를 누르면 그릴 수 있는 상태가 됩니다. 이때 그림을 그리거나 기존 설정화를 바꾸지는 않습니다. | Characters, places and props from your script still to prepare: {count}. Press Prepare sheets to make them ready to draw. This does not draw anything or change sheets you already have. |
| `rc3_sheets_drawn_count` (changed) | {drawn}/{total} 완성 | {drawn}/{total} drawn |
| `rc3_sheets_draw_all` | 남은 설정화 모두 그리기 ({count}) | Draw all remaining ({count}) |
| `rc3_sheets_draw_all_stop` | 중지 | Stop |
| `rc3_sheets_draw_all_stopping` | 그리던 설정화를 마치는 중… | Finishing the sheets already started… |
| `rc3_sheets_draw_all_title` | 설정화 {count}개를 그릴까요? | Sheets to draw: {count}. Start? |
| `rc3_sheets_draw_all_split` | 캐릭터 {characters} · 배경 {places} · 소품 {props} | Characters {characters} · Places {places} · Props {props} |
| `rc3_sheets_draw_all_cost` | 그림마다 비용이 듭니다. 끝날 때까지 이 페이지를 열어 두세요. | Each picture is a paid generation. Keep this page open until it finishes. |
| `rc3_sheets_draw_all_no_style` | 아트 스타일이 정해지지 않아 사진처럼 그려질 수 있습니다. | No art style is set, so drawings may look like photos. |
| `rc3_sheets_draw_all_series` | 시리즈의 설정화를 쓸 수 있어 제외: {count} | Left out, as a sheet from the series can be reused: {count} |
| `rc3_sheets_draw_all_unapproved` | 기준 얼굴이 승인되지 않아 제외: {names} | Left out until their base face is approved: {names} |
| `rc3_sheets_draw_all_skipped` | 연결된 인물의 설정화가 없어 그리지 않음: {names} | Not drawn, as the character they are linked to has no sheet: {names} |
| `rc3_sheets_draw_all_no_links` | 인물 연결 정보를 확인하지 못해 시작하지 않았습니다. 다시 시도해 주세요. | Couldn't check which characters are linked, so nothing was started. Please try again. |

## 5. Requirements

Part 1
- R1. With 2 of 4 rows unprepared, the box shows the number 2 and the page has exactly one Prepare sheets button.
- R2. With every row prepared, or while rows first load, there is no box.
- R3. While creating, the box stays and its button is disabled and reads "Preparing…".
- R4. 0 of 4 drawn reads "0/4 drawn" / "0/4 완성", also as the progress bar's label.

Part 2
- R5. Nothing is drawn before the PD confirms. Cancel draws nothing.
- R6. Only remaining entries (D5) are drawn, each once. An entry with a picture is never sent.
- R7. Characters, places and props are all included, and the split matches what is drawn.
- R8. Never more than 3 of the batch draw at once. The next starts when one ends.
- R9. A linked character starts only after its base has a picture, also across a chain of links.
- R10. If the base fails, its linked characters are not drawn and are named. Unrelated entries continue.
- R11. After Stop, no new drawing starts.
- R12. Entries left out (D6, D11, D12) are shown in the confirmation.
- R13. The no-style warning shows only with no style text and no style images.
- R14. The single Draw and Redraw buttons behave as before.
- R15. `npm run i18n:check` and `npm run i18n:generate -- --check` pass.

## 6. Risks

- **Linked drawing starts before the new base picture is known.** `forDraw` waits for a running read (fact 8), but the
  read must have begun first. R9 is tested with the real identity hook, not only a fake.
- **A wrong style is paid for many times.** The confirmation warns, and Stop limits the loss to those already started.
- **Versions of one person that the PD has not linked** are drawn independently, as today.

## 7. Open questions

None.
