# Spec: "Draw all remaining" reuses the series' own sheets and draws only what the script uses

- **Issue:** [#1182](https://github.com/stelland-inc/toonyz-mithril/issues/1182) (follows #1158)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Isakh
- **Status:** draft
- **Date:** 2026-12-21

`rc3-sheets` stage (41). Backend: the series offer (`app/core/rc3_series_assets.py`, `app/services/rc3_series_assets.py`).
Frontend: the Draw all plan, queue and page. No Firestore field, prompt text, gate or route is added.

Supersedes #1158 D5 (intent) and spec D6 ("entries with a series offer are left out").

---

## 1. Summary

1. **Offers match the age.** An offer is the series' sheet of the same ID, else of a variant with the same age. A
   sheet of another age is returned as a face reference, not as an offer.
2. **Draw all fills, not only draws.** Entries with an offer get the series sheet applied (free). Entries with only a
   face reference are drawn with it. The rest are drawn as today.
3. **Draw all stays inside the script.** Entries the script's scenes do not reach are left out and named.
4. **The page says what is left out**, beside the button, also while it is hidden.

## 2. Facts (from code and sandbox data, 2026-12-21)

1. `offers()` (`rc3_series_assets.py:47`) walks the other episodes and, for the first one that has IDs with the same
   identity key, takes the first drawn sheet among those IDs in glossary order (`ids` from `index["keys"]`). The same
   ID is not preferred. Sandbox: `C_LEON_PRESENT` is offered `C_LEON_PAST_YOUNG` although `C_LEON_PRESENT` is drawn
   in the same episode.
2. Glossary character variants carry `ageCategory` (`young_child`, `young_adult`, `middle_aged`, …, or `unknown`).
   Sandbox: 엘리사 has `C_ELISA_PAST_YOUNG` and `C_ELISA_PRESENT` both `young_adult`, `C_ELISA_PAST_ADULT`
   `middle_aged`. `series_index` reads every glossary of the series but does not return the ages.
3. Places and items have no ages. A place or item with another ID and the same key is the same thing renamed.
4. Canon offers (`rc3_canon.sheet_offers`) give one master sheet to every ID of the person, whatever the age.
5. `POST /rc3-series-assets/use` recomputes the offer, refuses if it no longer stands, and copies the whole source doc
   onto this project's undrawn entry for the ID (`copy_fields`, `own_entry`): description included. It needs the
   project decider (`require_project_decider`). It makes no AI call.
6. The page proxy (`src/app/api/rc3-series-assets/[[...action]]/route.ts`) returns the backend's JSON unchanged.
7. `planDrawAll` (`utils/drawAll.ts:58`): remaining = `docId && !imageRef && !drawing`; entries with an offer go to
   `series` and are not drawn. The button is hidden when `draw` is empty (`Rc3SheetsStep.tsx:534`); the left-out
   groups are shown only in the confirmation.
8. With `shotSpec` on, `buildRc3SheetRows` adds every `C_` entity of the story pack (`allStoryCharacters`); the row does
   not record whether the script reaches it. Item rows carry `reached` (false: a glossary item no beat tags). Places
   come only from the scenes.
9. A character draw sends its anchor and references as `identityAnchorImages` (`submitSheetJob`, `useRc3Sheets.ts`).
   The anchor comes from `variantAnchorDetails` (`rc3Identity.ts`): an image URL plus the sentence "This is the same
   person as {name}, at another age. Keep the identity anchor's hair colour, eye colour and face shape; change only
   what the age changes." `source: "sheet"` is an existing kind.
10. The OpenAI provider builds its request with Gemini's `build_parts` (`providers/image/openai.py`), identity anchors
    included. Anchors are fetched by the worker from their URL; series sheets live on the same CloudFront domain as
    this project's.
11. After a picture lands, `useRc3SeriesAssets` and the identity list re-read (their refresh keys include the rows'
    `imageRef`).

## 3. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | **Character offer match**, per other episode in the current order: (a) the same ID's drawn sheet; else (b) a drawn sheet of a variant with the same key whose `ageCategory` equals this ID's, both known and not `unknown`; else no offer from that episode. Places and items keep today's rule. | Intent R1. (b) keeps a renamed ID of the same age reusable (fact 2). |
| D2 | **Face reference.** A character with no offer from any episode, but a drawn sheet of the same key in one, gets a `references` entry: `{entityId, fromProjectId, fromEpisode, fromId, docId, imageRef, approved}`, nearest episode first. `GET /rc3-series-assets` returns it beside `offers`. | Intent D3. The card's Use never shows another age's picture. |
| D3 | Ages come from the glossaries `series_index` already reads: it also returns `ages: {projectId: {variantId: ageCategory}}`. | One read; no second glossary load. |
| D4 | **Canon offers** are made as before, except for an ID that has a D2 reference: it gets none. In the batch a canon offer counts as a face reference, not a reuse. | Fact 4: the age is unknown; an episode's sheet of the person at another age is the better anchor. |
| D5 | **Plan groups.** Remaining (as #1158 D5) splits into: `reuse` (same-ID/same-age offer, D1), `reference` (D2 or D4), `draw` (no series sheet), and the left-out groups `outside` (D7), `unapproved` and `blocked` (as #1158 D11–D12). An entry is in exactly one group, first match in this order: outside, reuse, unapproved, reference, draw/blocked. | Intent R2, R3. |
| D6 | **Unapproved reuse.** A `reuse` entry whose offer has `approved: false` is reused and listed apart in the confirmation. | Intent D1. |
| D7 | **Outside the script.** A character row added only by `allStoryCharacters` gets `inScript: false`; an item row with `reached: false` is outside too. Their own Draw button is unchanged. | Intent D2, R3. |
| D8 | **Order.** The batch applies every `reuse` first, one at a time through `applyRc3SeriesSheet`, then refreshes the rows once, then runs the draw queue (#1158 D9–D11) over `reference` and `draw`. A linked character whose base is a `reuse` counts its base as coming. | A reused base gives the linked one its anchor (#1158 D11). Reuses are free and quick. |
| D9 | **Reference draw.** A `reference` entry is drawn with the series sheet as its anchor, in the slot and with the sentence of `variantAnchorDetails` (`source: "sheet"`, name = this card's display name, which is the same person's name in every episode). A link inside the project wins when both exist. | Intent D3, fact 9. No new prompt text, and no name field on `references`. |
| D10 | **Failures.** A refused or failed reuse leaves the entry as it was, shows the card's usual Use error, and does not stop the batch. The entry is not drawn instead. | One face per person (intent constraint). |
| D11 | **Button.** Its number is `reuse + reference + draw`. Hidden when that is 0 or entries need preparing (#1158 D7). | Intent R2. |
| D12 | **Confirmation.** Title counts all three. Lines: reuse (free) with names, unapproved reuse with names and episode, reference draws with names, the paid split by kind for `reference + draw`, then the left-out groups. The cost line shows only when something is paid. | Intent R2, D1–D3. |
| D13 | **Line beside the button.** One short line per left-out group (`outside`, `unapproved`, `blocked`) with names, shown whenever the group is not empty, with or without the button. | Intent R4. |
| D14 | The card's own Draw and Use buttons behave as today, except that Use is offered only for D1 matches. | Scope. |

## 4. Wording

| Key | KO | EN |
|---|---|---|
| `rc3_sheets_draw_all_title` (changed) | 설정화 {count}개를 채울까요? | Sheets to fill: {count}. Start? |
| `rc3_sheets_draw_all_reuse` (new) | 시리즈 설정화를 그대로 사용(무료): {names} | Reused from the series, free: {names} |
| `rc3_sheets_draw_all_reuse_unapproved` (new) | {episode}화에서 아직 승인되지 않은 설정화: {names} | Not approved yet in episode {episode}: {names} |
| `rc3_sheets_draw_all_reference` (new) | 다른 나이의 설정화를 얼굴 기준으로 그림: {names} | Drawn with their sheet at another age as the face reference: {names} |
| `rc3_sheets_draw_all_outside` (new) | 이번 대본에 나오지 않아 제외(카드에서 따로 그릴 수 있음): {names} | Left out, not in this script (each can be drawn on its card): {names} |
| `rc3_sheets_draw_all_series` (removed) | | |

`rc3_sheets_draw_all_unapproved` and `rc3_sheets_draw_all_skipped` are reused for D13. Names are display names, never
IDs.

## 5. Requirements

Backend
- R1. Same ID drawn in another episode: the offer is that sheet, even when another variant of the person comes first.
- R2. Same ID not drawn, a variant of the same age drawn: the offer is that variant's sheet.
- R3. Only another age drawn: no offer; one `references` entry for it.
- R4. `unknown` age on either side: no age match; a reference.
- R5. Places and items: offers as before. Canon offers: as before, but none for an ID that has a reference (D4).
- R5a. An ID that the other episode uses for another identity is never matched by D1 (a), even when it is drawn there.
- R6. `use` accepts exactly the offers of R1–R2 and refuses a reference.

Frontend
- R7. The plan puts each remaining entry in exactly one group (D5), including a story-pack-only character with a
  series offer (outside, not reuse).
- R8. Nothing starts before the PD confirms. Cancel applies and draws nothing.
- R9. Every reuse is applied before any draw starts; a linked character whose base is reused is drawn with the base's
  new picture.
- R10. A failed reuse is not drawn, the others continue (D10).
- R11. A reference draw sends the series sheet as its identity anchor with the same-person sentence; a project link
  wins over it.
- R12. The button counts reuse + reference + draw, and is hidden at 0.
- R13. The line beside the button lists the left-out groups, also when the button is hidden.
- R14. The card's own Draw and Use behave as before (except D14).
- R15. Sandbox project `1mLGhlj6QIGqG0b4ivwd`: the button reads 3; the confirmation lists 엘리사 and 레온 as reuse,
  2황비궁 as unapproved reuse, 윌리엄 as outside; nothing is paid. After it, 엘리사's and 레온's pictures are their
  `_PRESENT` sheets.
- R16. `npm run i18n:check` and `npm run i18n:generate -- --check` pass; backend `pytest tests/test_rc3_series_assets.py`
  passes.

## 6. Risks

- **A reuse rewrites the card's description** with the other episode's (fact 5). Accepted: it is what Use does today,
  and the description then matches the picture. Named in the plan's sandbox check.
- **Same age is not same look** (e.g. past and present both `young_adult`, different outfit). D1 prefers the same ID
  first, so this only happens when the same ID was never drawn.
- **A reuse made by another tab meanwhile.** The server recomputes the offer (fact 5); the refusal falls under D10 and
  the refresh shows the picture.
- **A non-decider PD** gets every reuse refused. The draws still go; the line shows the Use error on each card.

## 7. Open questions

None.
