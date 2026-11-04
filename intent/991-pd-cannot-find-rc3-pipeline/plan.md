# Plan: RC3 as the sandbox text-to-video stepper

Source: intent/991-pd-cannot-find-rc3-pipeline/intent.md, spec.md (both accepted)
Issue: #991 (child 5 of epic #979)
Status: accepted
Date: 2026-11-02

## Context
The CEO asked to replace text-to-video pipeline A with RC3. RC3's jobs (#980–#983) run on
sandbox behind the kill-switch (105be28e, PR #992), but only as a hidden, admin-only page
reached through A's stepper. This change gives new `text-to-video` / `webnovel-trailer`
projects on sandbox their own RC3 stepper: source → script → sheets → direction →
storyboard → video. Any signed-in user can use it, sheets come from the approved script,
and A plus prod are untouched. Spec decisions D1–D11 are cited per step. Frontend only;
no backend change (D10).

## Files that change

Frontend
| File | Change | Req |
|---|---|---|
| `src/components/Mithril/Rc3Script/utils/sheets.ts` (new) | pure: script + story pack + glossary + existing props/bgs → sheet rows | D7 |
| `src/components/Mithril/Rc3Script/utils/selection.ts` (new) | pure: newest approved run / direction / storyboard | D6 |
| `src/app/api/rc3-script/orchestrator/adminSession.ts` → `rc3Session.ts` | `requireRc3Session`: 404 switch, 401 no session, any role OK; 18 proxies re-import | D8 |
| `src/components/Mithril/Rc3Script/index.tsx` | drop `isAdmin`; `nested` prop (default true) | D5, D8 |
| `Rc3Script/components/{RunDetail,DirectionSection,StoryboardSection}.tsx` | `nested?: boolean` (default true); off = no child section | D5 |
| `src/components/Mithril/Studio/hooks/useGuidedPropBgDesign.ts` | `export` `buildBgImagePrompt` + bg negative prompt (no behavior change) | D7 |
| `Rc3Script/hooks/useRc3Sheets.ts` (new) | create entries (`saveProp` / `saveBackground`), draw (generate-image routes → S3 → Firestore) | D7 |
| `src/components/Mithril/MithrilContext.tsx` | `rc3Selection {runId, directionId, storyboardId}` + setter, reset on project change | D6 |
| `Rc3Script/steps/{Rc3SheetsStep,Rc3DirectionStep,Rc3StoryboardStep,Rc3VideoStep,Rc3UpstreamPicker}.tsx` (new) | one step per section; picker + "approve X first" link | D5, D6, D7 |
| `src/components/Mithril/Mithril.tsx` | register `Rc3ScriptStep` + 4 step components | D4 |
| `src/components/Mithril/config/projectTypes.ts` | `RC3_STAGES`, two types (`deprecated: true`), `isRc3ProjectType`, `toRc3ProjectType` | D1, D4 |
| `src/components/Mithril/services/firestore/projects.ts` | `createProject` maps type via `toRc3ProjectType` when `isRc3Enabled()` | D2 |
| `src/components/Mithril/CreateProjectPage.tsx` | flag ON: trailer behaves like Novel to Video (no inline text form); RC3 project → `/mithril?project=` (never `/mithril/quickstart`, never `QuickstartIngest`) | D3 |
| `src/components/Mithril/Studio/QuickstartGate.tsx` (new) + `src/app/mithril/quickstart/page.tsx` | RC3 project on `/mithril/quickstart` → `/mithril?project=`; `QuickstartIngest` never mounts | D3 |
| `src/lib/rc3/stagedText.ts` (new) + `src/components/Mithril/IdConverter.tsx` | RC3 stage 1 takes the homepage's staged story once (fresh project only) via the normal upload path | D3 |
| `src/components/Mithril/ProjectListPage.tsx` | `TYPE_CATEGORY_MAP` entries for the two types | D1 |
| `public/translations.csv` + `src/lib/i18n/translations.generated.ts` | type labels, step labels/descriptions, sheets step, picker copy | D11 |
| `intent/991-.../spec.md` | D7: drop `partIndex` (`saveBackground` has no such field; one entry per location, so ranking is moot) | D7 |

Backend: none.

## Reused code (do not rewrite)
- Character prompt: `getCharacterDesignSheetPrompt({name, description}, genre, styleKeyword)`, `PropDesigner/types.ts:382`. The same call A's IP-prompt character path uses (`PropDesigner/index.tsx:1842`).
- Draw + store: `/api/generate_prop_sheet/generate-image` → `uploadPropDesignSheetImage` → `updatePropDesignSheetImage`; `/api/generate_bg_sheet/generate-image` → `uploadBackgroundImage` → `updateBackgroundAngleImage(…, "medium", …)` + `updateBackgroundReferenceData`. Exactly the guided flow's path (`useGuidedPropBgDesign.ts:280-410`), including its person-exclusion retry (`stripPersonAssoc`).
- Entries: `saveProp` (`propDesigner.ts:155`), `saveBackground` with `matchedLocationId` (`bgSheet.ts:116`); `getProps` / `getBackgrounds` for reuse checks; `getIdConverter` for glossary descriptions.
- Style: `getProjectStylePrompt(project)` (`Studio/styleConfig`), else the run's `brief` style (same fallback as #982 D7).
- Data: `subscribeToRc3Runs/Directions/Storyboards/Frames`, `isRc3ScriptApproved`, `isRc3DirectionApproved`, `isRc3StoryboardApproved` (`services/firestore/rc3Runs.ts`).
- Kill-switch: `isRc3Enabled()` (`src/lib/rc3/rc3Enabled.ts`).

## Order of work
Bottom-up. `npx tsc --noEmit` after every step; each step is one commit on `rc3-test`.
1. **Pure utils** (D6, D7). `sheets.ts`: actors from beat `actor_refs` in first-seen order, locations from scene `location_ref`. Description = glossary variant description, else story-pack `facts`. Mark each row reused or new against existing props (`category=character`, `name`) and bgs (`matchedLocationId`), and drawn when `designSheetImageRef` / first angle `imageRef` exists. `selection.ts`: newest approved per level. Done when: `sheets.test.ts`, `selection.test.ts` pass (order, dedupe, reuse, fallbacks, none approved).
2. **Session gate** (D8). Rename to `requireRc3Session` and drop the role check; the page drops `isAdmin`; the SA link stays `isAdmin` (A projects). Done when: the 6 `routes.test.ts` assert non-admin → forwarded and still 404 / 401; `Rc3Script/index.test.tsx` non-admin sees the page.
3. **Section nesting** (D5). `nested` prop, default true, so the admin page is unchanged. Done when: tests show `nested={false}` renders no child section and existing section tests pass untouched.
4. **Sheets hook** (D7). Export the two bg helpers from the guided hook. `useRc3Sheets(projectId, run)`: `createEntries()` (idempotent: re-run makes no duplicates) and `draw(row)` per the reused path. Spec D7 `partIndex` edit goes in this commit. Done when: `useRc3Sheets.test.ts` (mocked Firestore/fetch) covers create, reuse, draw prop, draw bg, bg 400 retry, failure state.
5. **Selection state** (D6). `MithrilContext` `rc3Selection` + `setRc3Selection`, reset on `currentProjectId` change. Done when: a context test shows set → keep → reset on project switch.
6. **Step components + registration** (D4–D7, D11). `Rc3UpstreamPicker` defaults from `selection.ts`, writes `rc3Selection`, shows "approve X first" + link via `getStageIdByKey`. Sheets step: rows, Create entries, Draw / Redraw, drawn / missing counts, note that direction snapshots sheets. Direction / Storyboard / Video steps host the existing section with `nested={false}`. i18n rows + regenerate. Done when: component tests for each step (nothing upstream / one / two → picker); `npm run i18n:generate -- --check` clean.
7. **Types, stages, creation** (D1–D4). `RC3_STAGES` (1, 2 tool, 40, 41, 42, 43, 44), two types, helpers, `createProject` mapping, CreateProjectPage routing, ProjectListPage map. Last on purpose: nothing creates RC3 projects until the steps exist. Done when: `projectTypes.test.ts` (order, visibility, `getStageIdByKey` for every key on both types, simple `uiMode` leaves RC3 stages alone, both types absent from `getAvailableProjectTypes`), `projects.test.ts` (flag ON/OFF × each type), CreateProjectPage test (RC3 → `/mithril?project=`).
8. **Type-check sweep** (risk 3). Walk callers of `isTextToVideoType`, `isTrailerProjectType`, `CHARACTER_HUB_PROJECT_TYPES`, `clipCount.ts`, sidebar asset section reached on RC3 types. Fix only what breaks an RC3 step. Done when: findings are listed in the commit message; full vitest, tsc and `npm run lint` all exit 0.
9. **Sandbox check** (intent measurement). Needs your go-ahead: push `rc3-test`, open a PR to `sandbox` (as #992), Vercel builds. Free part: as a non-admin, create both types, check the stepper order and that an old A project still shows A. Paid part (Gemini images): draw sheets for one short run. Done when: results recorded in `plan.md`; any break is fixed before the PD gets it.
   **Result 2026-11-02 (Rafi, sandbox at d2f8224f, pushed directly to `sandbox`, no PR):** all four checks pass.
   (1) As a non-admin, new Novel to Video and Trailer projects show source → script → sheets → direction →
   storyboard → video. (2) Homepage "Make a trailer" lands on RC3 stage 1 with the story uploaded, not
   quick-start. (3) An existing A project still shows A's stepper. (4) Sheets drawn for one short run.
   No breaks found.

## Risks
| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: step 7 / Novel-to-Video create flow.** `CreateProjectPage` sends Novel to Video to `/mithril/quickstart`, which runs A's whole pipeline automatically, and trailer to `QuickstartIngest` | An RC3 project would run A's stages or land on A's screens | Route on the *created* type (`isRc3ProjectType(newProject.projectType)`), tested; flag ON hides the trailer's inline text form so nothing is collected and dropped |
| Script refs aren't glossary IDs | Descriptions fall back to `facts`; glossary sheets don't line up | Rows use the script's own IDs, so `build_assets` still links within RC3; the paid run tells us |
| Hidden A assumptions on `pipeline: 'text-to-video'` (sidebar asset hub, character hub detour at stage 3, simple-mode reorder) | Wrong sidebar or broken nav on RC3 projects | RC3 types stay out of `CHARACTER_HUB`; RC3 stages don't use id 3/5/6; step 8 sweep |
| Dropping the admin check opens RC3 on A projects too (stage 40 tool page) | Non-admins could reach the old page by direct navigation | Sandbox-only by switch; the SA link stays admin-only; accepted (intent: not admin-only on sandbox) |
| Selection lost on reload | PD re-picks | Default = newest approved (D6); accepted |

## Rejected alternatives
- **Per-project `pipelineVariant` field instead of new types:** every `getStageIdByKey(projectType, …)` caller (dozens) would need the field. Types need zero caller changes.
- **Reuse PropDesigner / BgSheetGenerator components in an RC3 mode:** both are wired to A's storyboard (`storyboardGenerator.scenes`) and run on prod; a mode flag inside them risks A.
- **LLM detection from the script:** re-guesses IDs the script already states (spec D7).
- **bg orchestrator (`/bg-jobs`) for drawing:** async job + hook is more work for one image per location; the guided flow already draws backgrounds synchronously in prod.

## Proof
- D1/D4: `config/projectTypes.test.ts` additions.
- D2: `services/firestore/projects.test.ts` (new or extended).
- D3: `CreateProjectPage.rc3.test.tsx` RC3 routing; `Studio/QuickstartGate.test.tsx`; `src/lib/rc3/stagedText.test.ts`.
- D5: section tests with `nested={false}`; existing RC3 tests unchanged and green.
- D6: `selection.test.ts`, context test, picker tests.
- D7: `sheets.test.ts`, `useRc3Sheets.test.ts`, `Rc3SheetsStep.test.tsx`.
- D8: 6 × `routes.test.ts`, `Rc3Script/index.test.tsx`.
- D9: existing kill-switch tests (105be28e) stay green.
- D10: `git diff --stat` shows no `mithril-backend/` change.
- D11: `npm run i18n:generate -- --check`; `npm run lint` exit 0 (no-raw-hangul).
- Whole: `npx tsc --noEmit`, `npm run test`, `npm run lint`, all exit 0; step 9 sandbox walk.

## Out of scope
From the intent: prod rollout, credits, audio, assembly, NSFW / anime-bg, image- and video-to-video,
deleting A, migrating projects. Deferred: persisting the step selection across reloads; character variants (one row per ID).
