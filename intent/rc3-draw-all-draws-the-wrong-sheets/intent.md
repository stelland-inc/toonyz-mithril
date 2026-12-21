# Intent: "Draw all remaining" pays for characters the script never uses and leaves the script's own characters empty

- **Author:** Rafi Isakh
- **Issue:** [#1182](https://github.com/stelland-inc/toonyz-mithril/issues/1182) (follows #1158)
- **Type:** bug
- **Status:** accepted (2026-12-21)
- **Date:** 2026-12-21

## Problem

Seen on sandbox project `1mLGhlj6QIGqG0b4ivwd` ("Long Story Test", series `VUYBvuds5qeUwKn8hmso`), Sheets step (stage
41), run `ad8ec423-b5dd-4afb-8cc0-dbc0d5ea474e`. The step shows 6 character cards and 1 place card; only 3 have a
picture, and "Draw all remaining" is hidden.

| Card | In the script | Series offer | What Draw all did | Picture |
|---|---|---|---|---|
| 엘리사 `C_ELISA_PRESENT` | yes (7 refs) | yes, but the sheet of `C_ELISA_PAST_ADULT` | left out | none |
| 레온 `C_LEON_PRESENT` | yes (10 refs) | yes, but the sheet of `C_LEON_PAST_YOUNG` | left out | none |
| 2황비궁 `L_SECOND_EMPRESS_PALACE` | yes | yes, same ID, not approved | left out | none |
| 윌리엄 `C_WILLIAM_PRESENT` | no (0 refs) | yes, same ID, approved | left out | none |
| 카이든, 아센시오, 이자벨 | no (0 refs) | none | drawn and paid (06:39, one batch of 3) | yes |

The offers come from episode `s7F9pS2pAAmehqcCYIcO` ("Webnovel 11/25"). The earlier single draws of 엘리사, 레온 and
2황비궁 failed at 06:22 with "Quota exceeded"; that is not part of this problem (a failed entry counts as remaining,
#1158 D15).

The result is backwards: the batch paid for three characters who never appear, and the two who appear have no picture.

### P1. An entry with a series offer is left out, and nothing follows

#1158 D5 leaves it out so a second, different face is not drawn: right for consistency. But nothing applies the series
sheet, and the reason is shown only in the confirmation. When every remaining entry has an offer, the button is hidden
(#1158 spec D7) and the page says nothing. The PD sees empty cards and presses Draw on each one: the drift D5 was meant
to prevent.

### P2. An offer can be for another age of the person

`offers()` (`mithril-backend/app/core/rc3_series_assets.py`) takes the first drawn sheet among the other episode's IDs
with the same identity key, in glossary order. It does not prefer the same ID: `C_LEON_PRESENT` is offered
`C_LEON_PAST_YOUNG` although that episode drew `C_LEON_PRESENT` too. Use copies the whole source doc (`copy_fields`),
so the description changes to the other age as well. Any fix of P1 that applies offers without the PD looking would
spread this.

### P3. The batch draws characters the script never uses

With `shotSpec` on, `buildRc3SheetRows` gives every `C_` entity of the story pack a row (`allStoryCharacters`, Audit
P1.2), so a listener seen in a shot can have a sheet. These four are in no scene at all. A card costs nothing; a batch
draw of it is a paid generation.

### P4. The numbers do not explain each other

The toolbar says "3/6", the button said "(3)" while 7 entries had no picture, and now it is hidden with 4 empty. The
difference is never stated on the page.

## Proposed outcome

- **R1.** An offer is the same ID's sheet when the other episode has one. A sheet of another age of the person is not
  offered as the same picture.
- **R2.** Draw all reuses: an entry with a same-ID offer gets the series sheet applied (no AI call), the rest are drawn.
  The confirmation shows both groups ("Reuse from series n · Draw m"), and the button counts both.
- **R3.** Draw all draws only entries the script's scenes reach. Story-pack-only characters keep their cards and their
  own Draw button; the confirmation names them as left out.
- **R4.** A short line beside the button says what is left out and why (reused, not in the script, linked base
  missing), also while the button is hidden.

Expected on the project above: reuse 엘리사 and 레온 (R1 now offers the series' own `C_ELISA_PRESENT` and
`C_LEON_PRESENT` sheets) and 2황비궁 (D1, listed as not approved), leave out 윌리엄 (outside the script, D2), and draw
nothing. Every card the script reaches ends with a picture of its own age, at no drawing cost.

## Affected users and systems

- Users: PD.
- Stages: Sheets (41).
- Frontend: `Rc3Script/utils/drawAll.ts`, `Rc3Script/hooks/useDrawAll.ts`, `Rc3Script/steps/Rc3SheetsStep.tsx`,
  `public/translations.csv`.
- Backend: `app/core/rc3_series_assets.py` (`offers`), its tests.
- Data, prompts: none.

## Constraints

- Nothing paid starts without the PD's confirmation; a reuse is free but still listed in it.
- A reuse goes through the same `POST /rc3-series-assets/use` as the card's Use button.
- A sheet already on an entry is never replaced.
- One face per person across the series: the batch never draws an entry that has a same-ID series sheet.

## Out of scope

- The quota failure itself.
- Which story-pack characters get a card (only the batch changes; see Q2).
- Series master (canon) offers beyond what R1 needs.
- A server-side batch that continues after the page is closed.

## Measurement

No metric. Check on sandbox with the project above: the confirmation lists the reuses and the draws, no character
outside the script is drawn, and every card the script reaches ends with a picture of its own age.

## Decisions (2026-12-21)

- **D1 (Q1).** The batch reuses an unapproved series sheet too. The confirmation lists it apart, as not approved in
  the episode it comes from.
- **D2 (Q2).** Story-pack-only characters keep their cards and their own Draw button, and leave only the batch. The
  confirmation and the line beside the button name them.
- **D3 (Q3).** When the series has only another age of the person, the batch draws this age with that sheet as its
  face reference (`identityAnchorImages`, as a linked version's anchor is sent today), and the confirmation says which
  sheet it is drawn from. Checked: the character draw request already takes anchor URLs, so the draw needs no change;
  the backend reports such a sheet as a reference, not as an offer of the same picture.

## Open questions

None.
