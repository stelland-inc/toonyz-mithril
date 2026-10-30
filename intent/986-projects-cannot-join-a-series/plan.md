# Plan: Projects can join a series

Source: intent/986-projects-cannot-join-a-series/intent.md, spec.md
Issue: #986
Status: accepted
Date: 2026-10-30

## Context

The series picker was removed by mistake on 10-02 (`e0c4c6fb`), so `projects.seriesId` is set on 0 of 81 sandbox projects. Every series-scoped feature runs per project: the location registry, character canon, series guide and continuity. The live creation page never offered a series. The three free-text boxes left over can silently create series under typo'd IDs. Storyboard submit also never sends `seriesId`, so the registry would stay empty even with the picker back.

Outcome: the creator makes a required, explicit series choice (existing / new / Standalone) at creation, and can change it in Project Settings. One function writes it. Every job reads it from the project. A series belongs to one exact project type and one owner (admins see all). Existing projects are grouped only through proposals a PD approves.

Requirements are cited as spec IDs (FR1–FR13, NFR1–NFR4). Spec decisions Q1–Q5 are all answered (2026-10-30).

## Files that change

Frontend
| File | Change | Req |
|---|---|---|
| `src/components/Mithril/services/firestore/types.ts` | `SeriesDocument.projectType?`, `ownerId?`; `CreateSeriesInput`; last step: drop the four series fields from `UpdateProjectInput` | FR1, FR5 |
| `src/components/Mithril/services/firestore/characterMasters.ts` | `normalizeSeriesName`, `createSeries` (auto ID + duplicate refusal), `listSeriesFor({projectType, user})` | FR1–FR3 |
| `src/components/Mithril/services/firestore/projects.ts` | `validateSeriesAssignment` (shared), `setProjectSeries`, `createProject` validation, `listProjectsBySeries(seriesId, user, exclude)` filtered by `hasProjectAccess` | FR4, FR5, FR11 |
| `src/components/Mithril/ContinuitySection.tsx` | Rework: `projectType` + `user` props, `listSeriesFor`/`createSeries`, duplicate → "use existing", legacy value shown read-only, `mode: 'create' \| 'settings'` (create: series choice + Standalone, no preselection; settings: series + collapsed "Continues from" with predecessor and continues/recap), episode number input removed, dark style, `t()` | FR2, FR3, FR6, FR7 |
| `src/components/Mithril/RenameProjectModal.tsx` | Restore the section for text-to-video types; save name via `updateProject` and series via `setProjectSeries` only when changed; confirm when `getIdConverter(projectId)` is non-null and the series changes or is cleared | FR7, FR8 |
| `src/components/Mithril/CreateProjectPage.tsx` | Section in step 2 when `isTextToVideoType(selectedType)`; Create disabled until a choice is made; choice reset when the type changes; passed to `createProject` | FR6 |
| `src/components/Mithril/shared/ProjectSeriesNote.tsx` (new) | Read-only "Series: X · change in Project Settings" line used by three stages | FR10 |
| `src/components/Mithril/MithrilContext.tsx` | `startStoryboardGeneration` body adds `seriesId: currentProject?.seriesId` (`:1476`) | FR9 |
| `src/components/Mithril/IdConverter.tsx` | Drop `seriesId` state + input (`:223`, `:1542`); send `currentProject?.seriesId`; show `ProjectSeriesNote` in episode mode | FR10 |
| `src/components/Mithril/StorySplitter.tsx` | Same (`:63`, `:160`, `:422-437`) | FR10 |
| `src/components/Mithril/CharacterLabeling/index.tsx` | Drop the input, link button and `updateProject` write (`:95-122`); submit with the project's series; `canSubmit` needs one; reject an imported review file whose `seriesId` differs | FR5, FR10 |
| `public/translations.csv` + `src/lib/i18n/translations.generated.ts` | Add `series_section_*`, `series_note_*`; remove the keys the old boxes used once unused (`id_converter_series_id`, `storysplitter_series_id*`, `charlabel_series_id`, `charlabel_link*`, `charlabel_linked*`, `charlabel_not_linked`, `charlabel_series_not_created`) | NFR2 |

Backend (scripts only, no app code — NFR1)
| File | Change | Req |
|---|---|---|
| `mithril-backend/scripts/audit_series.py` (new) | Read-only counts per environment | FR12 |
| `mithril-backend/scripts/propose_series_groups.py` (new) | Dry-run CSV of proposals; `--apply --input` writes approved rows | FR13 |
| `mithril-backend/tests/test_audit_series.py`, `tests/test_propose_series_groups.py` (new) | Pure-helper tests | FR12, FR13 |

Tests (new, frontend)
`services/firestore/__tests__/characterMasters.series.test.ts`, `__tests__/projects.series.test.ts`, `src/components/Mithril/__tests__/ContinuitySection.test.tsx`, `RenameProjectModal.test.tsx`, `CreateProjectPage.series.test.tsx`, `CharacterLabeling/__tests__/seriesReadOnly.test.tsx`. Mocks follow `projects-style-inheritance.test.ts` (`vi.mock('firebase/firestore')`).

## Order of work

Each step is one commit and leaves the tree green (`npx tsc --noEmit`, `npm run test`, `npm run lint` exit 0 for frontend; `pytest` for backend). One child issue at a time.

**Child 1: Audit**
1. `audit_series.py` with pure helpers (`classify_series_ids`, `type_mix`, `cross_owner`) + `--env-file`, following `audit_adaptation_places.py` (FR12). Done when: pytest passes, sandbox run prints the counts. Running it on prod waits for your go-ahead (read-only, but prod data).

**Child 2: Series data and write path**

2. Types: `projectType?`/`ownerId?` on `SeriesDocument`, `CreateSeriesInput` (FR1, FR11). Done when: tsc is green.
3. `normalizeSeriesName` (trim → NFC → lowercase → collapse whitespace), `createSeries`, `listSeriesFor` in `characterMasters.ts`, with tests:
   - `createSeries` uses `doc(collection(db,'series'))` for the auto ID, then `setDoc` with `id`, `projectType` and `ownerId`.
   - The duplicate check queries `ownerId` + `projectType` and compares normalized names (FR1–FR3).

   Done when: the tests cover the auto ID, duplicate refusal (returns the existing doc), type filter, owner filter, admin sees all, and legacy docs hidden.
4. `projects.ts`: `validateSeriesAssignment(project, value, user)`, `setProjectSeries` (writes `seriesId`, `predecessorId`, `continuity`; never `episodeNumber`; a series change clears predecessor and continuity), `createProject` calling the validator (series only, no predecessor), and `listProjectsBySeries` taking `user` (FR4, FR5). `copyProject` keeps copying `seriesId` (same type; noted in Risks). `resolvePredecessor`'s `episodeNumber` fallback stays for legacy data. Done when: `projects.series.test.ts` covers access denied, missing series, type mismatch, foreign-owner series for a non-admin, a predecessor outside the series, continuity without a predecessor refused, a series change clearing predecessor and continuity, clearing with null, and the sibling access filter; `projects-style-inheritance.test.ts` still passes.

**Child 3: Picker UI**
5. Translation keys (Korean first), then `npm run i18n:generate` (NFR2). Done when: `i18n:check` and `i18n:generate -- --check` pass.
6. Rework `ContinuitySection` (FR2, FR3, FR6, FR7). Done when: `ContinuitySection.test.tsx` covers:
   - lists only same-type, own series;
   - a duplicate name offers the existing series;
   - Standalone appears only in `create` mode;
   - nothing is preselected in `create`;
   - `create` shows no predecessor or continuity; `settings` shows them in a collapsed "Continues from" section, with continues/recap only after a predecessor is picked;
   - no episode number input in either mode;
   - a legacy value shows read-only;
   - no raw strings.
7. `RenameProjectModal` restore + confirm (FR7, FR8). Done when: the tests cover:
   - load, save, clear;
   - "Continues from" saves predecessor and continuity through `setProjectSeries`, and a legacy `episodeNumber` is left untouched;
   - the section is hidden for image-to-video and video-to-video types;
   - confirm appears only when the idConverter doc exists and the series changed;
   - `onProjectRenamed` carries the new series fields, so `MithrilHeader` updates `currentProject`.
8. `CreateProjectPage` (FR6). Done when: the tests show Create disabled with no choice; no predecessor control on the page; Standalone creates with no `seriesId`; picking a series passes it to `createProject`; switching variant resets the choice; the section is absent for non-text-to-video categories.

**Child 4: Jobs read from the project**

9. Storyboard submit sends `seriesId` (FR9). Done when: tsc is green and a grep shows the body field. It is proven on sandbox in step 14 (see Proof gap).
10. `ProjectSeriesNote` + IdConverter + StorySplitter (FR10). Done when: the tests show no input, the note renders, and the story-split options carry the project's series.
11. CharacterLabeling read-only (FR5, FR10). Done when: the tests show submit disabled with no series and the reason shown, a mismatched import rejected, and no `updateProject` call.
12. Narrow `UpdateProjectInput` (remove `seriesId`, `episodeNumber`, `predecessorId`, `continuity`) and remove the unused translation keys (FR5, NFR2). Done when: tsc proves no other writer remains, and the i18n guards and lint pass.

**Child 5: Existing projects**
13. `propose_series_groups.py` (FR13, NFR3, NFR4).
    - Pure helpers: `character_names(glossary)` (CHARACTER entities' Korean `name`), `group_projects` (union-find within owner + exact `projectType`, edge = ≥2 shared names), `propose_legacy_type` (all members one type → that type, else "split").
    - The dry run writes the CSV to a directory outside the repo, refused if inside, because names are client data (same rule as `audit_adaptation_places.py`).
    - Columns: `proposal_id, owner_id, project_type, project_ids, project_names, shared_names, file_name_hint, series_name, approved`.
    - `--apply --input` creates series (auto ID, the PD-filled `series_name`) and writes `projects.seriesId` for `approved=yes` rows. It skips rows whose projects gained a `seriesId` since the dry run.

    Done when:
    - pytest covers the grouping rules, the legacy split, apply-skips-changed and the in-repo path refusal;
    - a sandbox dry run produces the CSV;
    - `--apply` runs only after a PD approves rows.

**Child 6: Sandbox check**

14. Two new text-to-video projects, same owner, one new series; run through storyboard (outcome). Done when:
    - `series/{seriesId}/locationRegistry/map` exists once;
    - both storyboard job docs carry `series_id`;
    - the series doc has `projectType` and `ownerId`;
    - a third project of `text-to-video-nsfw` does not see the series in its picker.

## Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: step 9 + 10 change live behavior for projects that already have `seriesId`** | The first storyboard run creates a registry, and story splits continue the series' episode counter and may freeze a series guide (spec C3) | Child 1 audit counts affected prod projects first; PD told before child 4 ships; sandbox has 0 such projects |
| Narrowing `UpdateProjectInput` (step 12) misses a dynamic write | A spread object could still carry `seriesId` past tsc | Grep `seriesId` writers in review; tsc catches typed callers |
| Browser-only enforcement | No `firestore.rules`; SDK write bypasses `setProjectSeries` (spec C1) | Accepted, recorded in spec §8 |
| `copyProject` writes `seriesId` outside `setProjectSeries` | An admin copying another owner's project keeps a series the new owner can't see in the picker | Copy keeps the same type, so the series stays valid; shown as a legacy read-only value; accepted |
| Duplicate check races (two tabs create the same name) | Two series docs with one name | Low frequency; the audit (child 1) and proposal script list same-name series; no transaction needed |
| Predecessor no longer chosen at creation | `createProject` style inheritance (#560) rarely fires; a predecessor set later doesn't copy `styleId` (spec C6) | Accepted 2026-10-30; the creator picks the style |
| Old series docs vanish from the picker | Legacy docs without `projectType` are hidden (FR3) | The project still shows its current value read-only; child 5 proposes types |
| CreateProjectPage mounted in tests | 642-line page with many contexts | Mock contexts like the existing component tests; if too heavy, extract the series block as a small component and test that |

## Rejected alternatives

- **Slug IDs with a collision suffix.** These are readable but still couple ID to name; an auto ID plus a name check is simpler and can't merge.
- **Backend route for series writes (fixes C1).** That is a new route plus auth on the backend side, larger than the bug. Deferred.
- **Backend reads `seriesId` from the project doc instead of the request.** It would fix storyboard without a frontend change, but it changes four handlers and the contract. The browser already holds `currentProject`, and story adaptation already works this way.
- **In-app series suggestions.** The spec leaves them out; they come after the audit.
- **Auto-filling `projectType` on legacy series during deploy.** That is an unapproved write; it goes through child 5 instead.

## Proof

- FR1, FR2, FR3: `characterMasters.series.test.ts`; `ContinuitySection.test.tsx`
- FR4, FR5: `projects.series.test.ts`; step 12 tsc + review grep
- FR6: `CreateProjectPage.series.test.tsx`
- FR7, FR8: `RenameProjectModal.test.tsx`
- FR9: **gap, no unit test.** `MithrilContext` is too large to mount. Proven by step 14 (job doc carries `series_id`). Alternative if you want it unit-tested: extract the body builder into a pure function (a small refactor).
- FR10: `IdConverter`/`StorySplitter` tests in step 10; `CharacterLabeling/__tests__/seriesReadOnly.test.tsx`
- FR11: `projects.series.test.ts` legacy cases; existing `projects-style-inheritance.test.ts`, `episodeContinuity.test.ts`
- FR12: `test_audit_series.py`; sandbox run output
- FR13: `test_propose_series_groups.py`; sandbox dry-run CSV
- NFR1: diff touches no `app/` or `job.py`
- NFR2: `npm run i18n:check`, `npm run i18n:generate -- --check`, `npm run lint` exit code
- NFR3: no code path sets `seriesId` without a user action or `--apply`; reviewer greps
- NFR4: script tests (dry-run default, idempotent apply)
- Measurement (intent):
  - baseline is 0/81 on sandbox; prod comes from child 1;
  - after launch: share of new text-to-video projects created with a series vs Standalone, PD-found wrong assignments (target 0), registry docs present for series that ran storyboard.

## Out of scope

- From the intent:
  - #984 character ID stability and #985 location keying;
  - grouping or episode logic beyond `ContinuitySection`;
  - series spanning project types.
- Deferred by this plan:
  - `firestore.rules` / backend write route (C1);
  - in-app suggestions;
  - sending `series_id` to the IdConverter glossary job (#984 adds it with seeding);
  - image-to-video and video-to-video types.
