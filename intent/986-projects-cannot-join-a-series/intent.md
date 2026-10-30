# Intent: Projects cannot join a series

- **Author:** Rafi Ramadhan
- **Issue:** #986
- **Type:** bug
- **Status:** draft
- **Date:** 2026-10-29

## Problem
A creator cannot assign a project to a series in the normal UI, so `seriesId` is effectively never set. Every series-scoped feature behaves as if each project stood alone.

- Sandbox, 2026-10-29: `seriesId` is set on 0 of 81 projects; `characterMasters` is empty. Prod is not checked.
- The series picker (`src/components/Mithril/ContinuitySection.tsx`, #561) lived in Project Settings (`RenameProjectModal.tsx`). Commit `e0c4c6fb` (2026-10-02, "dark project settings dialog, drop series picker") restyled the dialog and removed the picker in the same change, with no stated reason. `ContinuitySection` now has no caller. The originator believes the removal was a mistake.
- The live creation page (`CreateProjectPage`) has never had a series field. #561 (`14ab7507`) did wire `ContinuitySection` into `CreateProjectModal.tsx`, but that modal already had no caller and was deleted as dead code in `b8d8955e` (2026-09-26).
- The picker cannot meet the outcome below as it stands:
  - Series docs carry no project type. `SeriesDocument` (`services/firestore/types.ts:997`) is `id`, `name`, `ipCode`; `listSeries()` returns every series.
  - "Create new series" derives the ID with `slugifySeriesName`, which keeps only `[a-z0-9]`. A Korean name becomes `series-<timestamp>`; two names with the same slug (e.g. "Moon Knight" and "moon-knight") land on one doc, and `upsertSeries` overwrites it, silently merging two series.
- The remaining ways to set it are free text, where a typo silently creates a new series:
  - IdConverter (`IdConverter.tsx:1542`): episode mode only. The value goes to the job; the project is not updated.
  - CharacterLabeling (`CharacterLabeling/index.tsx:101`): writes `project.seriesId`, but it's a hidden tool stage.
- Consumers that do nothing without it:
  - the location registry (`LocationRegistryService.allocate` returns `{}` without `series_id`, `mithril-backend/app/services/firestore.py:3745`);
  - character canon (#828/#832) and the series video guide;
  - continuity and predecessor style inheritance (#560/#561);
  - planned: #984 (character IDs) and #985 (location keying).

Expected: a creator can put a project into a series, and series-scoped features see it.

## Proposed outcome
- A creator can assign a series when creating a project, and change it later in Project Settings. They pick an existing series or create a new one; no free text.
- The choices offered are only series of the same project type. A series never spans project types (product owner, 2026-10-29). Existing series docs have no type, so they need one, either filled in from their member projects or left out of the picker.
- Creating a series never reuses or overwrites an existing one by accident.
- The app may suggest a series, but never assigns one without the creator accepting it.
- After assignment, `projects/{id}.seriesId` is set and the series-scoped consumers above read it. Checkable on sandbox: assign two projects to one series, run storyboard on both, and see one `series/{seriesId}/locationRegistry/map`.
- Existing projects can be grouped into series through proposals a PD approves before anything is written.

## Affected users and systems
- Users: creator (assigns), PD (approves groupings, fixes mistakes).
- Pipelines and project types: all types that have series-scoped features. In practice text-to-video and webnovel-trailer (SFW + NSFW) today. Image-to-video only if it reads `seriesId` (unchecked).
- Stages: project creation and Project Settings (outside the stepper); `IdConverter`, `CharacterLabeling` (existing free-text writers).
- Backend: jobs that receive `series_id` (storyboard, id_converter_glossary, story_splitter, character_labeling, story_adaptation, series_video_guide); `scripts/repoint_series_id.py` and the backfill scripts for old projects.
- Data: `projects.seriesId`, `episodeNumber`, `predecessorId`, `continuity`; the `series` collection (gains a project type); `series/{id}/locationRegistry`; `characterMasters/{seriesId}`. Projects with no `seriesId` must keep loading.
- Prompts: none.

## Constraints
- A wrong series is worse than none: it merges another IP's characters and locations, and undoing it needs `repoint_series_id.py`. Never assign a series automatically.
- The series should be known before IdConverter runs, because seeding a glossary from the series (#984) needs it then. Setting it later only helps future allocations.
- Project Settings keeps its current dark styling (`e0c4c6fb`).
- Originator suggests (for design, not decided):
  - Restore `ContinuitySection` (restyled) in Project Settings and add it to project creation.
  - Base suggestions on the uploaded file name and on character-name overlap after the glossary step.
  - Remove or redirect the two free-text boxes.

## Out of scope
- Character ID stability (#984) and location keying (#985). This only makes them possible.
- Grouping or episode logic beyond what `ContinuitySection` already offers (episode number, predecessor, continuity).
- Series spanning project types.

## Measurement
Baseline: 0 of 81 sandbox projects have `seriesId`; prod is unmeasured. First step: count prod projects with and without `seriesId`, and how many look like same-IP groups (file name or character overlap). After the change:
- the share of new projects created with a series;
- wrong assignments found by PD review (target 0);
- whether the location registry doc exists for series that ran storyboard.

## Open questions
- ~~Was dropping the picker in `e0c4c6fb` intended?~~ No, a mistake during the UI update (2026-10-30).
- ~~Does an NSFW variant share a series with its SFW counterpart?~~ No; a different project type (2026-10-30).
- ~~What happens when a project's series changes after IdConverter has run?~~ Warn and move nothing; a PD repairs with `repoint_series_id.py` (2026-10-30).
- ~~Is a series required at creation?~~ Yes, as an explicit choice with nothing preselected: existing, new, or Standalone (2026-10-30).
