# Intent: series assets are redrawn, and place IDs drift

- **Author:** mizan
- **Issue:** none yet. Roadmap task P2.5 of the 2026-11-14 audit (`docs/audit/MITHRIL_IMPLEMENTATION_ROADMAP.md`, local).
- **Type:** feature (gated: `RC3_SERIES_ASSETS_ENABLED`, on in `rc3.v3`)
- **Status:** draft
- **Date:** 2026-11-15

## Problem

- **SER-01/02: place IDs drift and orphan sheets.**
  - Prompt 01 picks a new `L_NEW_*` name for the same place on each run (`L_NEW_DREAMSCAPE`, then none, then `L_NEW_DREAM_FIELD`).
  - The sheet drawn for the first name stops matching, and the PD has to re-link it by hand.
- **SER-05, VIS-22: no series reuse.**
  - Sheets are per project. A character who recurs in episode 2 is drawn again, although the W2 identity index already knows that episode 1's ID is the same person.
- **STY-10: inferred relationships read as fact.**
  - Staging received the approved relationships with no word on where each came from.
  - The PD saw relationship candidates without their source.

## Proposed outcome

1. **Place IDs are kept across reruns.**
   - After 01, a new place ID is mapped back onto the ID an earlier run of the project used for the same place, if that ID has a drawn sheet. Two signals count:
     - the same slug once `NEW_` is dropped;
     - mostly the same source paragraphs (≥ 60 % of the smaller set) as exactly one earlier place.
   - The remapped story pack goes to 02. The run records `placeIdRepairs`.
   - A place that overlaps less clearly, or with more than one earlier place, is left as it is and listed in `placeIdQueue` for the PD.
   - Glossary IDs are never changed.
2. **A series visual library.**
   - For each ID of this episode with no drawn sheet, the sheets step offers the sheet another episode drew for the same W2 identity. Earlier episodes come first, and approved (pushed) sheets are marked: "Use series sheet (ep. 1)".
   - Using it copies the sheet's document into this project, linked to this episode's ID, with `seriesSource`. It fills this project's undrawn entry when there is one. The direction then binds it, with no redraw.
   - The offer is recomputed on the server, and only the project's owner or an admin can use it.
   - The step also shows the shadow join report: how many IDs recur in the series and how many have a sheet there.
3. **Facts carry their source.**
   - Each relationship sent to staging says whether it comes from the source (with `source_refs`), from the PD, or is inferred. The note tells the model never to state an inferred one as fact.
   - Relationship candidates show their source quote, or say they have none.
4. **`rc3.v3` puts W2's identity report in shadow mode**, so the PD's series report and decisions run. Carried state still goes by ID.

## Deviations

- **No stored entity registry yet.** There is no `series/{s}/entities/{entityKey}` collection with versioned decisions. The W2 index is computed from the glossaries and registry docs, and its decision route (link, split, confirm, with undo) stays as it is. A stored, versioned registry follows once the shadow join rate is measured on the client's episodes.
- **`known_places` is not passed to 01.** The remap after 01 is deterministic and does not depend on the model following a new rule.
- **No page for the place queue yet.** `placeIdQueue` is recorded on the run only.
- **Characters and items are not remapped.** Their IDs come from the glossary, which the #984 registry already stabilises.

## Out of scope

- Series canon and evaluation (P3.2).
