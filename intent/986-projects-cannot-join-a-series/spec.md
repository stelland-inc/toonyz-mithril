# Spec: Projects can join a series

- **Issue:** #986
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-10-30

Ship in child issues, one at a time, in the order in [§10](#10-delivery-plan-child-issues-one-at-a-time).
Blocks #984 and #985.

---

## 1. Summary

A creator can't put a project into a series, so every series-scoped feature runs as if each project
stood alone. This spec brings the picker back, makes it safe, and makes sure the jobs that need the
series actually receive it.

What the code showed:

1. **Restoring the picker is cheap.** `ContinuitySection.tsx` (309 lines) still exists, with series,
   episode number, predecessor and continuity controls. `e0c4c6fb` removed about 50 lines from
   `RenameProjectModal.tsx` by mistake during a UI update (Q5): the import, the state, the change check and the `updateProject` fields.
   `createProject` already accepts `seriesId`, `episodeNumber`, `predecessorId` and `continuity`, and
   already inherits the predecessor's `styleId` (`projects.ts:55-89`). Neither caller passes them.
2. **The picker isn't safe as it stands.**
   - `SeriesDocument` (`types.ts:997`) has no project type and no owner. `listSeries()`
     (`characterMasters.ts:123`) returns every series in the database, to every user.
   - `listProjectsBySeries` (`projects.ts:178`) returns every project with that `seriesId`, whoever
     owns it, so the predecessor list would show another owner's project names.
   - "New series" builds the ID with `slugifySeriesName` (`ContinuitySection.tsx:41`), and
     `upsertSeries` overwrites an existing doc with that ID. Two names with the same slug become one
     series. A Korean name becomes `series-<timestamp>`.
   - The component's copy is raw English, not `t()` keys.
3. **Storyboard never receives a series, even when the project has one.** The storyboard submit
   route accepts `seriesId` (`src/app/api/storyboard/orchestrator/submit/route.ts:56`, `:134`), but
   the only browser caller doesn't send it (`MithrilContext.tsx:1476-1516`). So
   `LocationRegistryService.allocate(job.series_id, …)` (`storyboard_generation.py:1565`, `:1613`)
   always gets `None` and returns `{}`. The storyboard QA canon (`:1757`) and series guide (`:2183`)
   get `None` too. Restoring the picker alone would not make the intent's sandbox check pass.
4. **There are three free-text boxes, not two.**
   - IdConverter (`IdConverter.tsx:1542-1550`, episode mode only) and StorySplitter
     (`StorySplitter.tsx:429`) send their text to the story-splitter job as `series_id`. The project
     is never updated. The value keys the episode counter (`episodeSeries/{id}`) and, with
     `series_video_guide_enabled`, freezes a guide under `seriesVideoGuides/{id}`
     (`story_splitter_generation.py:296-346`). A typo creates both under a new ID.
   - CharacterLabeling (`CharacterLabeling/index.tsx:99-103`) writes `project.seriesId` directly.
5. **Jobs that do send it read it from `currentProject.seriesId`**: Story Adaptation
   (`StoryAdaptation/index.tsx:329`, `:352`), guided adaptation (`useGuidedAdaptation.ts:155`), and
   the storyboard panels' master/override fetch (`StoryAdaptation/index.tsx:1109`). So once the
   project field is set, these work with no change.
6. **The IdConverter glossary job never receives a series.** It reads
   `getattr(job, "series_id", None)` (`id_converter_generation.py:279`), but no request sets it.
   Seeding the glossary from the series is #984's job. This spec only makes sure the series is on
   the project before IdConverter runs.
7. **Image-to-video and video-to-video don't read `seriesId`.** No component under `ImageToVideo/`
   or `VideoToVideo/` references it.
8. **`scripts/repoint_series_id.py` exists** and moves projects from one `seriesId` to another,
   dry-run by default, refusing when the source owns character masters or a guide.

The design in one line: **the project doc holds the series, one function writes it, every job
reads it from the project, and a series belongs to one project type and one owner.**

---

## 2. Sources and policies applied

| Asked for | What exists | Applied as |
|---|---|---|
| Security | No written policy and no `firestore.rules` in the repo. In code: `hasProjectAccess` (admin or owner, `projects.ts:95`), `X-Internal-Secret` on frontend→backend. | §8. The series list and the predecessor list are scoped to what the user can already open. Conflict C1. |
| UX | No written standard. `guides/i18n.md`: typed `t()`, Korean first, `mithril/no-raw-hangul`. Project Settings keeps `e0c4c6fb`'s dark style. | §5.4: every string a `t()` key; the restored section takes the dialog's dark classes. |
| Engineering | `CLAUDE.md`; measure first; one child at a time. Fat files split bottom-up. | Child 1 is a read-only audit. Writes go through one function (§5.2). |
| Data safety | Intent: a wrong series is worse than none; never assign automatically. | Every write is a creator's explicit choice or a PD-approved proposal (§5.6). No migration writes without `--apply`. |

---

## 3. Requirements

### Functional

| ID | Requirement | Check |
|---|---|---|
| FR1 | A series doc records `projectType` and `ownerId` at creation. | Unit tests |
| FR2 | A new series gets a generated ID that never collides with an existing doc. The name is not part of the ID. Creating a series whose normalized name (trimmed, NFC, case-folded) already exists for the same owner and project type is refused, and the existing series is offered instead. | Unit tests |
| FR3 | The picker lists only series of exactly the project's type (§5.1) that the user may see: their own, or all for an admin. A series doc with no `projectType` is never listed. | Unit + component tests |
| FR4 | The predecessor list shows only projects in the series that the user can open (`hasProjectAccess`). | Unit tests |
| FR5 | One function, `setProjectSeries(projectId, value, user)`, writes `seriesId`, `predecessorId` and `continuity`; nothing writes `episodeNumber` any more. It checks project access, that the series exists, and that its type equals the project's. `createProject` validates the same way. No other code writes `projects.seriesId`. | Unit tests; grep in review |
| FR6 | Project creation shows the series section for the types in §5.3, and Create stays disabled until the creator makes an explicit choice: an existing series, a new series, or "Standalone". Nothing is preselected. | Component tests |
| FR7 | Project Settings shows the restored section in the dark style and saves through `setProjectSeries`. Clearing the series is allowed. Predecessor and continuity sit in a collapsed "Continues from" section there only; creation has neither. No episode number input exists (§5.4). | Component tests |
| FR8 | Changing or clearing the series on a project that has already run IdConverter asks for confirmation, explaining that existing IDs and location numbers stay as they are. | Component tests |
| FR9 | Storyboard submit sends `currentProject.seriesId`. | Unit test on the submit body |
| FR10 | IdConverter, StorySplitter and CharacterLabeling no longer take free text. They show the project's series read-only, with a link to Project Settings, and send `currentProject.seriesId`. CharacterLabeling can't submit without one and says why. | Component tests |
| FR11 | Projects and series docs without the new fields keep loading, and features behave as today when `seriesId` is missing. | Unit tests |
| FR12 | A read-only audit script reports, per environment: projects with and without `seriesId`, distinct `seriesId`s, `seriesId`s with no series doc, series docs with no type or with members of several types, and cross-owner series. | Script run on sandbox and prod |
| FR13 | A proposal script groups existing projects into candidate series (same type, same owner, overlapping glossary names) and writes a CSV. Nothing is written to Firestore until a PD marks rows approved and the script runs with `--apply`. | Script dry run on sandbox |

### Non-functional

| ID | Requirement |
|---|---|
| NFR1 | No new route, job type, backend model field or prompt. |
| NFR2 | All new UI copy is typed `t()` keys, Korean first; `npm run i18n:check`, `i18n:generate -- --check` and `npm run lint` pass (exit code). |
| NFR3 | No automatic assignment anywhere. |
| NFR4 | Scripts are dry-run by default and idempotent. |

---

## 4. Current state (verified in code)

| Area | Fact | Where |
|---|---|---|
| Picker | Exists, no caller; raw English; slug ID; global series list | `ContinuitySection.tsx` |
| Settings dialog | Rename only, dark style | `RenameProjectModal.tsx` |
| Creation | `createProject({ name, projectType, ownerId })` only | `CreateProjectPage.tsx:275` |
| Create API | Accepts series fields, inherits predecessor style | `projects.ts:55-89` |
| Series doc | `id`, `name`, `ipCode`, timestamps | `types.ts:997` |
| Series list | Whole collection, sorted by name | `characterMasters.ts:123` |
| Series write | `setDoc` merge-overwrite by ID | `characterMasters.ts:137` |
| Siblings | `where('seriesId', '==', id)`, no owner filter | `projects.ts:178` |
| Copy | Keeps `seriesId` | `projects.ts:400` |
| Storyboard submit | Route takes `seriesId`; browser omits it | `route.ts:134`; `MithrilContext.tsx:1476` |
| Story-splitter submit | Takes `seriesId` from options; IdConverter/StorySplitter free text | `MithrilContext.tsx:1178`; `IdConverter.tsx:317`; `StorySplitter.tsx:160` |
| Story Adaptation submit | From `currentProject.seriesId` | `StoryAdaptation/index.tsx:329`, `:352` |
| Series-keyed data | `characterMasters/{id}`, `seriesVideoGuides/{id}`, `episodeSeries/{id}`, `series/{id}/locationRegistry/map` | `firestore.py:3548`, `:3606`, `:3659` |
| Repair | `repoint_series_id.py`, `backfill_location_registry.py` | `mithril-backend/scripts/` |
| Access | Admin or owner | `projects.ts:95` |

---

## 5. Design

### 5.1 Series doc

```ts
interface SeriesDocument {
  id: string;
  name: string;
  ipCode?: string;
  projectType?: ProjectType; // required on new docs; missing = legacy, never listed
  ownerId?: string;          // required on new docs
  createdAt?: Timestamp;
  updatedAt?: Timestamp;
}
```

- **Type match is exact.** `text-to-video` and `text-to-video-nsfw` are different series; NSFW
  never shares with SFW (Q1, product owner, 2026-10-30).
- **Creation.** `createSeries({ name, ipCode, projectType, ownerId })` generates the ID with
  `addDoc`, after the duplicate-name check (FR2). `upsertSeries` stays for scripts and the
  character-master tools, but the picker no longer calls it.
- **Listing.** `listSeriesFor({ projectType, user })` filters by `projectType`, and by `ownerId`
  unless the user is an admin (Q4).

### 5.2 One write path

`setProjectSeries(projectId, { seriesId, predecessorId, continuity }, user)` in
`projects.ts`:

1. `getProject(projectId, user)`; no access → error.
2. If `seriesId` is set: load the series, check it exists and its `projectType` equals the project's. For a
   non-admin, the series' `ownerId` must be the user.
3. If `predecessorId` is set, it must be in the same series and accessible. `continuity` needs a
   predecessor.
4. Write the three fields (null clears them). A series change clears `predecessorId` and
   `continuity` unless the same call sets them.

It never writes `episodeNumber` (§5.4). `createProject` runs step 2 on its input; creation takes no
predecessor. `UpdateProjectInput` drops `seriesId`, so
`updateProject` can't be used to write it (FR5). CharacterLabeling's direct write is removed.

### 5.3 Where the picker appears

| Place | Types | Behavior |
|---|---|---|
| `CreateProjectPage`, step 2 | text-to-video pipeline types (the six `isTextToVideoType` types) | Required explicit choice, nothing preselected: existing series, new series, or "Standalone (not part of a series)". Passed to `createProject`. Standalone writes no `seriesId`. |
| Project Settings (`RenameProjectModal`) | Same | Series, plus a collapsed "Continues from" section (predecessor, then continues / recap). Loads the project's current values; saves through `setProjectSeries`. |
| IdConverter, StorySplitter, CharacterLabeling | — | Read-only series name and a "change in Project Settings" link. |

Image-to-video and video-to-video types don't show it, because nothing they run reads it (§1, item 7).
Turning it on for them later is a one-line change in the type list.

### 5.4 The restored section

- **Fewer controls than #561 (decided 2026-10-30).**
  - Creation shows the series choice only.
  - Project Settings shows the series and a collapsed "Continues from" section: the predecessor
    (same-series projects the user can open), then continues / recap once one is picked. These feed
    the #559/#562 anchor frame and recap clip; no series-scoped feature reads them.
  - **No episode number input anywhere.** It only served as a fallback way to find the predecessor
    (`resolvePredecessor`, `episodeContinuity.ts:54`), which the picker states directly. In episode
    mode one project holds several episodes numbered by the series counter (`episodeSeries/{id}`),
    so a per-project number is ambiguous. Existing values stay readable and the fallback stays for
    legacy data.
- Dark style matching the dialog (`bg-black`, `border-white/15`, white text).
- "New series" takes a name and optional IP code. On a duplicate name it shows the existing series
  with a "use this one" action instead of creating.
- A legacy `seriesId` with no doc, or a doc of another type, still shows as the current value, with
  a note that it can't be picked again once changed. The project keeps loading.
- **Change after IdConverter (FR8).** If the project's `idConverter` doc exists, a confirm step
  says: the glossary IDs and location numbers already made stay as they are; only future
  allocations use the new series; a PD can merge with `repoint_series_id.py`. No data moves (Q3).
- Strings: new keys `series_section_*` in `public/translations.csv`, Korean first, then
  `npm run i18n:generate`.

### 5.5 Jobs read the series from the project

- `startStoryboardGeneration` adds `seriesId: currentProject?.seriesId` to the submit body.
- IdConverter and StorySplitter episode mode send `currentProject.seriesId` to the story splitter
  instead of the box's text. Episode numbers then continue across projects in a series, which is
  what the boxes were for.
- CharacterLabeling submits with `currentProject.seriesId`, and is disabled with an explanation when
  there is none.
- No backend change. The routes and models already take `series_id`.

### 5.6 Existing projects

Two backend scripts, both dry-run by default:

- `scripts/audit_series.py` (FR12). Read-only. Output feeds the measurement in the intent and tells
  us how many legacy series docs need a type.
- `scripts/propose_series_groups.py` (FR13).
  - Candidates: projects with no `seriesId`, grouped by owner and project type, linked when their
    glossaries share two or more Korean character names (the same rule as the #984 audit). File
    name similarity is reported as a column but doesn't link projects on its own.
  - Legacy series: a doc with no `projectType` whose members all share one type gets that type
    proposed. Mixed-type series are listed for a PD to split with `repoint_series_id.py`.
  - Output: a CSV, one row per proposed series with its member projects, plus an `approved` column.
  - `--apply --input <csv>` creates series docs and sets `seriesId` only for approved rows, and
    refuses rows whose projects gained a `seriesId` since the dry run.

UI suggestions ("this looks like series X") are left out of this spec. The intent allows them but
doesn't require them, and they need the glossary to exist, which is after the point where the
series matters most. They can follow once the audit shows how often creators skip the picker.

---

## 6. Data changes

| Where | Change | Old data |
|---|---|---|
| `series/{id}` | `projectType?`, `ownerId?` | Missing = legacy, not listed, still readable |
| `projects/{id}` | No new field; `seriesId` now written only by `setProjectSeries` | Missing = no series |
| Storyboard job | `series_id` now filled | Missing = as today |
| `public/translations.csv` + generated module | New `series_section_*` keys; free-text box keys removed when unused | — |

No migration runs on deploy. Legacy docs are changed only by an approved `--apply`.

## 7. Deploy order

Frontend only, apart from the scripts. Child 2 (data and write path) ships before the UI so the
picker never writes an untyped series. Child 4 (jobs read from the project) can ship any time after
child 2. On deploy, the storyboard starts sending `seriesId` for any project that already has one
(0 on sandbox; prod per the audit), so the first storyboard run on such a project creates its
location registry. That is the intended behavior.

## 8. Security

- **Series visibility.** Today any user can list every series and see other owners' project names
  through the predecessor list. After: series are listed by owner and predecessors by access
  (FR3, FR4). Admins see all.
- **Writes.** `setProjectSeries` checks access in the browser, as `updateProject` does today. With
  no `firestore.rules` in the repo, a user writing through the SDK directly could still set any
  `seriesId` on a project they can already open (C1). The damage is to their own project's series
  data and the target series' registry.
- **Scripts** use the backend service account, run by an engineer, dry-run by default.

## 9. Testing

| Layer | Tests |
|---|---|
| Firestore services | `createSeries` ID and duplicate refusal; `listSeriesFor` by type, owner, admin; legacy docs hidden; `setProjectSeries` access, type mismatch, predecessor checks; `createProject` validation; `listProjectsBySeries` access filter |
| Components | Section in creation for the six types only; settings load and save; confirm on change after IdConverter; legacy value shown; free-text boxes gone, read-only series shown; CharacterLabeling disabled without a series |
| Submit | Storyboard body carries `seriesId`; story-splitter body takes the project's series |
| Scripts | Audit counts on a fixture; proposal grouping (owner, type, two-name rule); `--apply` writes only approved rows and refuses changed projects |
| Guards | `npx tsc --noEmit`, `npm run test`, `i18n:check`, `i18n:generate -- --check`, `npm run lint` exit code |

## 10. Delivery plan (child issues, one at a time)

1. **Audit** (`audit_series.py`), run on sandbox and prod. Baseline for the intent's measurement.
2. **Series data and the write path.** `projectType`/`ownerId`, `createSeries`, `listSeriesFor`,
   `setProjectSeries`, `createProject` validation, scoped predecessor list.
3. **Picker UI.** Restyled `ContinuitySection` with `t()` keys in Project Settings and creation;
   confirm on change.
4. **Jobs read from the project.** Storyboard sends `seriesId`; the three free-text boxes become
   read-only.
5. **Existing projects.** `propose_series_groups.py`; PD reviews the sandbox CSV, then prod.
6. **Sandbox check.** Two new text-to-video projects in one series, storyboard on both: one
   `series/{seriesId}/locationRegistry/map`, both projects' storyboard jobs carry the `series_id`.

---

## 11. Concerns and policy conflicts

**C1. Access is enforced in the browser only.** Same as every other project write today. A real
fix is `firestore.rules` or a backend write route, which is wider than this issue.

**C2. Changing a series after IdConverter leaves a split.** Glossary IDs, location numbers and any
character masters made under the old series stay there. The confirm step says so, and
`repoint_series_id.py` is the repair tool. Moving data automatically could merge two IPs, which the
intent ranks as worse.

**C3. Sending the project's series to the story splitter changes episode numbering.** A project in a
series continues the series' episode counter instead of starting at 1, and may freeze the series
video guide on its first run. That is what the free-text boxes did for whoever typed in them; now it
happens for every project in a series. PD should know before child 4 ships.

**C4. Owner-scoped series may not match how the team works.** If PDs set up series for creators,
a creator won't see a series the PD owns. Admins see everything, so a PD with the admin role is fine.
Owner-only was confirmed (Q4); this is recorded so it isn't mistaken for a bug.

**C6. Predecessor style inheritance becomes rare.** `createProject` copies the predecessor's
`styleId` only at creation, and creation no longer takes a predecessor. A predecessor set later in
Project Settings doesn't copy the style; the creator picks it. Accepted with the narrowed picker
(2026-10-30).

**C5. No setting guarantees cross-project ID consistency.** A Standalone project, or one that joins a
series after IdConverter, keeps IDs that only aliases can link. Even inside a series, IDs drift until
#984 seeds the glossary from it. The required choice (Q2) stops the series from being skipped
silently. The Standalone share is measured after launch (intent, Measurement).

---

## 12. Open questions

| # | Question | Who |
|---|---|---|
| Q1 | ~~Does an NSFW variant share a series with its SFW counterpart?~~ No, 2026-10-30. Type match is exact. | Product owner |
| Q2 | ~~Is a series required at creation?~~ A required explicit choice with nothing preselected (existing / new / Standalone), 2026-10-30. Standalone gets no cross-project ID consistency (C5). | Product owner |
| Q3 | ~~On a series change after IdConverter, warn and move nothing, or block the change?~~ Warn and move nothing, 2026-10-30. | Design / PD |
| Q4 | ~~Owner only, admins see all?~~ Yes, 2026-10-30. | Product owner |
| Q5 | ~~Was dropping the picker in `e0c4c6fb` intended?~~ No, a mistake during the UI update, 2026-10-30. | wjdalss21 |

| Q6 | ~~Keep episode number and predecessor in the picker?~~ Episode number removed; predecessor and continuity only in Project Settings, collapsed, 2026-10-30 (§5.4, C6). | Rafi |

All answered 2026-10-30. Next step: `plan.md`, then child 1.
