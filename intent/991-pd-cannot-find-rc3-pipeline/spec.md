# Spec: RC3 as the sandbox text-to-video stepper

- **Issue:** #991 (child 5 of epic #979)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** accepted
- **Date:** 2026-11-02

Branch `rc3-test`, merged to `sandbox` behind the RC3 kill-switch (`RC3_ENABLED` /
`NEXT_PUBLIC_RC3_ENABLED`, 105be28e). Prod leaves both unset, so nothing here is visible there.

---

## 1. Summary

With the kill-switch ON, a new `text-to-video` or `webnovel-trailer` project is created as an
RC3 project. Its stepper is: source → script → sheets → direction → storyboard → video, one step
per RC3 stage. The same steps are used for both types. The sheets step creates one character
entry per actor and one background entry per location that the approved script names. The PD
then draws each sheet with A's existing sheet generators. Existing projects keep A. The RC3
jobs (#980–#983) don't change.

What the code showed:

1. **Stages are keyed by project type.** `PROJECT_TYPE_CONFIGS[type].stages` feeds
   `getModeStages` / `getPipelineStages` / `getStageIdByKey`, which `Mithril.tsx`,
   `MithrilContext` and the sidebar all call with `projectType` (`projectTypes.ts:558-585`).
   Nothing else picks the stage list.
2. **One choke point creates projects.** `createProject` (`services/firestore/projects.ts:132`)
   writes `projectType` as given. Callers: `CreateProjectPage` (the picker), `Home`
   (`text-to-video`), `QuickstartChatBox` (`ip-to-video`, out of scope).
3. **The backend doesn't care about project type.** No route validates it. One comment
   mentions it (`job.py:1569`). RC3 jobs take `project_id` / `run_id` only.
4. **Only five string comparisons on type.** `clipCount.ts:15`, `isTrailerProjectType`,
   `CreateProjectPage.tsx:211` (trailer → `QuickstartIngest`), `useGuidedStoryboard.ts:212`.
   `isTextToVideoType` reads `pipeline`.
5. **The direction job snapshots sheets when it is submitted.** `create_rc3_direction_job` calls
   `build_assets(list_character_props, list_backgrounds)` (`firestore.py:2063`). Frames (#982)
   and clips (#983) use that snapshot's `assetSources`. A sheet drawn after direction never
   reaches the frames, so **sheets must come before direction**. The intent listed them
   after direction; this order still meets its outcome ("a sheet before the storyboard step").
6. **Sheet linking is by ID, not by detection.** `build_assets` takes props under
   `propDesigner/settings/props` with `category == "character"`, keyed by `name`, plus
   `designSheetImageRef`. It takes backgrounds under `bgSheet/settings/backgrounds`, keyed by
   `matchedLocationId`, plus the first angle image. `link_asset_ids` matches beat `actor_refs` /
   scene `location_ref` against those keys. Prompt 01 is told to reuse glossary IDs
   (`01_story_understanding.txt:3`), so script refs are glossary IDs (verified only by the paid
   run).
7. **A's detection reads A's storyboard.** `generate_prop_sheet/detect` needs `scenes`
   (A's clips). `generate_bg_sheet/analyze` needs `text` + the location glossary. Both re-guess
   what the approved script already lists.
8. **RC3 UI is nested.** `RunDetail` renders `DirectionSection` once the script is approved, which renders
   `StoryboardSection`, which renders `VideoSection` (5.7k lines across `Rc3Script/`). Each
   section already takes its parent item as a prop (`run`, `direction`, ...).
9. **The admin gate is in two places.** `requireAdminSession` in `adminSession.ts`, shared by all 18 RC3
   proxies, and `isAdmin` in `Rc3Script/index.tsx`.

---

## 2. Decisions

| # | Decision | Recommended | Why |
|---|---|---|---|
| D1 | How a project is RC3 | Two new project types, `text-to-video-rc3` and `webnovel-trailer-rc3`, `pipeline: 'text-to-video'`, `isNsfw: false`, `deprecated: true` (never in the picker), both `stages: RC3_STAGES`. Labels "Novel to Video (RC3)" / "Webnovel Trailer (RC3)". | Fact 1: the type alone picks the stages, so nothing else changes. The marker stays on the project, so a later flag flip doesn't re-route old projects. Two types keep the PD's choice visible in the project list. |
| D2 | Where the switch happens | `createProject` maps `text-to-video` → `text-to-video-rc3` and `webnovel-trailer` → `webnovel-trailer-rc3` when `isRc3Enabled()`. Other types pass through. | Fact 2: one place covers the picker and Home. Prod (flag OFF) never makes RC3 types. |
| D3 | Quick-start entry | Quick-start is off for RC3 projects. `CreateProjectPage`: when the created type is RC3, open stage 1 like Novel to Video, not `QuickstartIngest`. `/mithril/quickstart` itself sends any RC3 project to `/mithril?project=` (`QuickstartGate`), which covers the homepage "Make a trailer" flow (`src/app/page.tsx`), the resume banner and old links. RC3 stage 1 (IdConverter) takes the story the homepage staged in sessionStorage, once, on a fresh project. *(Revised 2026-11-02: the homepage flow was missed; it created an RC3 project and still ran `QuickstartIngest` on it.)* | `QuickstartIngest` runs A's pipeline automatically (fact 4). A single guard on the page catches every caller; keeping the typed story means the homepage button still works. |
| D4 | Stages | `RC3_STAGES`: `id-converter` (1), `story-splitter` (2, tool, as A), `rc3-script` (40), `rc3-sheets` (41), `rc3-direction` (42), `rc3-storyboard` (43), `rc3-video` (44). All except 2 are `pipeline`. RC3 types are not in `CHARACTER_HUB_PROJECT_TYPES`. | Fact 5 sets sheets before direction. Source stays A's IdConverter + splitter: RC3 01 needs the glossary and split parts (#980). |
| D5 | Splitting the page | One component per step. Each hosts one existing section with nesting off (`nested={false}`), so a section stops rendering its child. The current all-in-one admin page (stage 40 on A types) stays unchanged for the paid run. | Fact 8: sections already take their parent as a prop. The paid run runs in parallel on A projects (intent). |
| D6 | Which item a step works on | Each step defaults to the newest approved item upstream: script run → its newest approved direction → newest fully approved storyboard. A picker appears when there is more than one. The choice is kept in `MithrilContext` for the session; nothing new is stored. A step with nothing approved upstream says what to approve and links that step. | No new Firestore field. The newest approved item matches how the PD works through the steps. |
| D7 | Sheets step | No LLM detection. From the selected approved run, the step lists the script's actors (beat `actor_refs`, first-seen order) and locations (scene `location_ref`). The PD's **Create entries** writes the missing ones: a prop `{category: 'character', name: <id>, description}` and a background `{name, matchedLocationId: <id>, description}`. Descriptions come from the glossary variant, else the story pack `facts`. Entries that already exist with the same `name` / `matchedLocationId` are reused, never duplicated. Each row then has a **Draw** action using A's existing character-sheet and background generators, writing the same image fields A writes. Rows show drawn / not drawn. Missing sheets don't block direction (#981). | Facts 6–7: the script already names the exact IDs, so detection would only re-guess them. Same collections and keys mean `build_assets` works unchanged. Drawing reuses A's generators and prompts as they are. |
| D8 | Admin gate | `requireAdminSession` → `requireRc3Session`: kill-switch 404, no session 401, any role passes. The page drops `isAdmin`. The Story Adaptation link on A projects stays admin-only. | Intent: not admin-only on sandbox. The kill-switch is the env gate (prod 404). |
| D9 | Flag OFF on an RC3 project | Steps render the existing "RC3 is not enabled" notice; proxies 404. | Already true from 105be28e. |
| D10 | Backend | No changes. | Fact 3. RC3 jobs already guard approvals. |
| D11 | Copy | New i18n keys (step labels, descriptions, sheets step, pickers) via `translations.csv` + typed `t()`. | CLAUDE.md. |

---

## 3. Out of scope

Same as the intent: prod rollout, credits, audio, assembly, NSFW / anime-bg variants, image- and
video-to-video, deleting A, migrating existing projects. Also: changing A's PropDesigner /
BgSheet components, and any prompt text (RC3's or A's sheet prompts).

---

## 4. Risks

| Risk | Mitigation |
|---|---|
| Script refs aren't glossary IDs (01 invents IDs) | Entries are still created under the script's own IDs, so linking holds within RC3. `check_script` already reports `UNKNOWN_*`. The paid run shows which case we're in. |
| A's sheet generators can't be called outside their components | The plan's first step finds the generation calls (route + payload + write path) and confirms they are reusable. If not, the sheets step uploads/draws through the same routes with its own thin caller. |
| Hidden type checks assume A for `text-to-video` (fact 4 list, `isTextToVideoType` true) | The plan walks every `isTextToVideoType` / `isTrailerProjectType` / `CHARACTER_HUB` caller reached from RC3 steps. `isTrailerProjectType` stays false for RC3 types. |
| PD loses the step-picked item on reload | Newest approved is the default after reload (D6); accepted for the test. |

---

## 5. Proof

- Unit: `createProject` mapping (flag ON / OFF, each type); `RC3_STAGES` order and visibility;
  `getStageIdByKey` for every RC3 key on both RC3 types; sheets list built from a fixture script
  (order, dedupe, reuse of existing entries); `requireRc3Session` (404 / 401 / non-admin 200).
- Component: each step with nothing upstream, one approved item, two (picker); sections with
  `nested={false}` render no child section.
- Sandbox (manual, free up to sheet drawing): as a non-admin, create both types and walk to the
  video step; an existing A project still shows A's stepper; with the frontend flag OFF a
  preview shows the notice.
- tsc, lint exit code, vitest, `i18n:generate -- --check`.
