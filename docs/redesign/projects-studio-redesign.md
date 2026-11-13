# Mithril Redesign — Projects / Studio: Analysis, Direction & Plan

> Status: **draft for approval** · 2026-11-13 · branch `redesign/ui` (based on `origin/sandbox`)
> Scope: the signed-in area — `/projects`, the studio shell `/mithril?project=`, project creation
> (`/mithril/new-project`, `/mithril/video`, `/mithril/quickstart`), and the adjacent pages a user reaches from
> them (`/mithril/export`, `/mithril/credits`, `/mithril/studio`). Stage screens (IdConverter, PropDesigner,
> WebnovelTrailer, …) are out of scope for this phase except for their surrounding chrome.
> Inputs: the reference board (Home / My Projects / My Library / AI Studio / sidebar / top bar), the current code
> on this branch, and the earlier plan `ui-redesign-phase1-plan.md` (written against an older copy — the deltas
> are listed in §1.0).
>
> **Working principle: redesign the experience, not the business process.** Every action, rule, call sequence and
> URL below stays as it is; where the references show something the product does not do, this document says so
> and does not invent it.

---

## 0. Summary

- **What exists:** a projects list (list/grid, type tabs, rename + series settings, copy with rollback, delete and
  bulk delete with a confirm dialog), a studio stepper (stage rail, Simple/Expert overlay, hubs, side panel,
  Prev/Next/Finish), and four creation entry points. All data is Firestore client calls through
  `src/components/Mithril/services/firestore/*`.
- **What the references add visually** — a sidebar app shell, a top bar with search and an account menu,
  image-first project cards, a dashboard, a library and a 5-phase creation wizard — maps onto the product in three
  ways (§4): **exists** (re-skin), **derivable** from data already loaded (no backend change), or **does not
  exist** (hidden until a product decision).
- **Biggest current problems** (§2): four different near-black palettes and the old steel-blue brand on these
  screens vs the violet design system on `/` and `/mithril/login`; a failed project load that looks like "no
  projects"; project rows that keyboard users cannot open and actions invisible until hover; stage labels like
  "35단계"; no thumbnails; three pages nobody can reach.
- **Plan** (§7): Phase 1 = app shell + `/projects` re-skin (no behavior change). Phase 2 = studio chrome
  (header, rail, panels; DOM structure untouched). Phase 3 = creation flow and adjacent pages. Phase 4 =
  additive pages (Home, Library, Settings) **only if approved** (§8).

---

## 1. Existing functionality and business workflows

Full file-level inventory with line references: kept in the investigation notes; the essentials follow.

### 1.0 What changed since the earlier plan

| Earlier plan said | Current code |
|---|---|
| Delete uses `confirm()` / `alert()` | Delete and **bulk delete** use an `AlertDialog` + toasts (`ProjectListPage.tsx:824-851`, `:316-369`) |
| Tabs All / Trailer / Novel / Webtoon / Manga | Adds **IP** (`ip-to-video`) (`:117`) |
| Series fields only in a dead modal | **Series picker restored (#986)** in `CreateProjectPage` (required choice for text-to-video types) and `RenameProjectModal` |
| — | **RC3** types created when `NEXT_PUBLIC_RC3_ENABLED` is on (`projects.ts:146`) |
| New project → `/mithril/studio` | New project (no category) → `/mithril/video` source picker (`ProjectListPage.tsx:270-276`) |
| Simple mode = separate flow | Same stepper, fewer steps: **35 → 3 → 7 → 8** (+39) (`projectTypes.ts:504-614`) |
| Prev/Next inside the rail | Prev/Next in the centre panel footer; the rail also portals a mini rail into the header on `xl` |

### 1.1 Workflows (what the user does → what the system does)

| # | Workflow | Entry | System behavior (unchanged by the redesign) |
|---|---|---|---|
| W1 | **See my projects** | Login → `/projects`; header "← All Projects"; studio *Finish* | `listProjects(user)`: admin = all, user = own, `updatedAt desc`, no pagination. Type tabs with counts synced to `?category=`; list/grid view in `localStorage.mithril_projects_view_mode`. |
| W2 | **Open a project** | Row/card click | `setCurrentProject(p)` then Simple → `/mithril/studio?project=` (server redirect to `/mithril?project=`), Expert → `/mithril?project=&stage=<currentStage>`. |
| W3 | **Rename / project settings** | Row action, studio header project name | `RenameProjectModal`: `[getIdConverter → confirm if series changes]` → `updateProject({name})` → `setProjectSeries(series, predecessor, continuity)`. |
| W4 | **Copy** | Row action | `copyProject` → `copyAllProjectFiles` (S3) → on S3 failure `clearAllProjectFiles(copy)` + `deleteProject(copy)` and an error toast; success prepends the copy. |
| W5 | **Delete / bulk delete** | Row action; select mode (list view) | Confirm dialog → `clearAllProjectFiles` (failure tolerated) → `deleteProject(id, user)`; bulk = sequential, failed ids stay selected, partial-failure toast. |
| W6 | **Create a project** | *New Project* CTA (category-aware), `/mithril/video` picker, landing | With a category → `/mithril/new-project?category=`: 6 categories, variants, name, series (required for T2V), full settings for Trailer (RC3 off) → `createProject` → `savePipelineSettings` → `updateProject({styleId})` → `sessionStorage` → `/mithril/quickstart` / `/mithril?project=`. Without category → `/mithril/video` picker → Novel/Webtoon/Manga → `new-project?category=`, IP → `createProject(ip-to-video)` → `/mithril?project=&stage=2`. |
| W7 | **Guided start** | `/mithril/quickstart?project=` | Ingest staged text → adaptation → approval → "Set up characters" (stage 3) or "Generate video directly" (… → stage 8). RC3 projects are redirected to the stepper (`QuickstartGate`). |
| W8 | **Work in the studio** | `/mithril?project=&stage=` | Stage list from `getPipelineStages(type, uiMode)`; any non-skipped step clickable; `setCurrentStage` → URL push + `currentStage` write (+ `visitedStages` for 5/6); Next blocked while `nextStageBlockedReason`; hub detour 3→5→6→7; 39 after 8; Finish → `/projects?category=`. Side panel with hubs, cost tracker, the stage portal slot and the asset list. |
| W9 | **Switch Simple / Expert** | Header switch | `writeUiMode` (localStorage + event) + fire-and-forget `POST /api/mithril/user/preferences {uiMode}`; the studio re-derives its stage list live. |
| W10 | **Language** | Header language dialog | `setLanguageOverride` → `localStorage.language_override`. |
| W11 | **Admin** | Header shield (admins) | `/mithril/admin` tabs: users, credits, database, templates, QA review. |
| W12 | **Export / watch** | Timeline review → export | `/mithril/export?projectId=`: `finalVideoUrl`, native player, download, share. |
| W13 | **Sign out** | Header logout | `logout()` → the auth gate redirects to `/mithril/login`. |

### 1.2 Data the UI can use without any backend change

`ProjectMetadata` (`services/firestore/types.ts:29-68`): `id, name, projectType, seriesId, copiedFromProjectId,
createdAt, updatedAt, currentStage, ownerId, thumbnailRef, thumbnailOptions, guidedSettings, styleId,
predecessorId, continuity, finalVideoUrl, visitedStages, ipPrompt`. **There is no status or progress field.**
`thumbnailRef` is written only by the thumbnail creator inside image generation; `finalVideoUrl` only by Timeline
Review (trailer / novel types). User: `id, email, displayName, role`.

---

## 2. Current UI/UX problems

| Area | Problem | Evidence |
|---|---|---|
| Visual identity | `/` and `/mithril/login` use the violet design system; the signed-in area still uses steel blue `#619CD1` (55 occurrences in the five files listed; 873 across 120 `.tsx` files app-wide) and five near-black palettes (`#0F0F0F`, `#111`, `#0B0B0D`, `#0d0e10`, `dark:bg-gray-900`) | `ProjectListPage`, `MithrilHeader`, `Mithril.tsx`, `StageRail.tsx:40` (`ACCENT`), `CreateProjectPage` |
| Hierarchy | Projects are text rows with a folder icon; the grid shows a stage icon, never the project's image; no project status at a glance | `ProjectListPage.tsx:542-699` |
| Errors | A failed load renders the "no projects" empty state; S3 delete failures are silent; header dropdown errors read "No projects" | `:235-236`, `:300-304`, `MithrilHeader.tsx:97-98` |
| Copy | Korean literals throughout `/projects` (lint-exempt), English in modals/header; stage labels map is incomplete → "35단계"; dates always `ko-KR` | `ProjectListPage.tsx:442-470` |
| Accessibility | Rows/cards are `div onClick` (no keyboard); action icons have no names and are invisible until hover (also on touch); tabs and view toggle have no roles/states; avatar is not interactive | `:546-550`, `:583-606`, `:722-770`, `MithrilHeader.tsx:179` |
| Discoverability | `/mithril/credits` and `/mithril/studio` (gallery) have no in-app link; select mode exists only in list view | §1.0 |
| Studio chrome | Mixed light/dark classes, blue-tinted gray panels, header `bg-black/90`; mobile has no side panel, so panel-only controls are missing on phones | `Mithril.tsx:445-620` |
| Modals | `CopyProjectModal` and the header language dialog use the default `DialogContent`, which the `--background:#000` override likely renders transparent (not yet confirmed visually) | `src/styles/globals.css:304-318` (`--background:#fff/#000` overrides the HSL channels `bg-background` expects) |
| Performance | Header re-runs `listProjects` (all projects for admins) on every dropdown open | `MithrilHeader.tsx:91-102` |

Pre-existing behavior issues found while mapping (listed, **not** fixed by the redesign unless approved — §8):
IP tab → *New Project* → `?category=ip-to-video` that the create page does not know; quickstart *Revise* ignores
typed feedback; `/mithril/video` chat UI unreachable behind an always-open picker; Rename saves the name even if
the series write fails.

---

## 3. Proposed visual direction

The references are inspiration, adapted to a production tool (dense data, long sessions), not a streaming app.

### 3.1 Principles

1. **One product, one language.** The signed-in area uses the same tokens, type and motion as `/` and the login
   page (`src/ui`): canvas `--m-canvas`, surfaces `surface / raised / overlay`, violet brand gradient, Pretendard UI
   + serif display for page titles only.
2. **Image first, data close.** Projects are shown by their picture (when one exists) with type, stage and dates
   one glance away; text-only states get designed placeholders by type, not icons on gray.
3. **Calm workspace, cinematic edges.** Rich gradients and glow live in page headers, empty states and the
   promo card; working surfaces (lists, studio panels) stay quiet and legible.
4. **Every state designed.** Loading = skeletons in the final layout; empty = illustration + one action; error =
   message + retry; success = toast. No state falls back to another.
5. **Motion with a job.** Layout transitions for filters and view switches, shared-element expansion from a card
   to its detail where it helps orientation, reduced-motion respected; nothing loops in the workspace.

### 3.2 App shell (all signed-in pages except the studio canvas)

```
┌────────────┬──────────────────────────────────────────────────────────────┐
│ Mithril    │  ⌕ Search your projects…            KO|EN   Studio ↗   (◉) ▾ │  top bar (sticky, glass)
│            ├──────────────────────────────────────────────────────────────┤
│ ▣ Projects │                                                              │
│ ✦ Create   │   page header (serif title, subtitle, primary action)        │
│ ◷ Usage    │   filters / tabs                                             │
│ ⚙ Admin*   │   content                                                    │
│            │                                                              │
│ ┌────────┐ │                                                              │
│ │ promo  │ │                                                              │
│ │ + New  │ │                                                              │
│ └────────┘ │                                                              │
└────────────┴──────────────────────────────────────────────────────────────┘
```

- **Sidebar (≥ lg, 248px):** only destinations that exist: *My Projects* (`/projects`), *Create* (the existing New
  Project action — category-aware, same routes), *Usage* (`/mithril/credits`, today unreachable — linking it is
  additive), *Admin* (admins only). Home / Library / Settings appear only if §8 approves those pages. Bottom: the
  "Create new animation" promo card (glowing art, same action as *New Project*).
- **Top bar:** client-side project search (name, over the already-loaded list; on `/projects` it filters in place,
  elsewhere it links to `/projects?q=` — **new URL param, additive**), language, *Expert mode* switch (moved into
  the account menu on small screens), and the **account menu** already built for the landing page (name, email,
  sign out) + Admin. No notification bell (no notification model exists).
- **Mobile (< lg):** top bar + a bottom tab bar with the same destinations; search behind an icon.

### 3.3 `/projects` — My Projects

- **Header:** serif title "My Projects", subtitle with the count, primary *New Project* (keeps its English label —
  explicit product request, `ProjectListPage.tsx:143-149`), view toggle (grid/list, same localStorage key),
  select mode available in **both** views.
- **Filters:** the existing type tabs (All / Trailer / Novel / Webtoon / Manga / IP) as a `FilterTabs` row with a
  sliding active pill and counts; optional **progress chips** derived without backend change: *All · In progress
  · Completed* (Completed = `finalVideoUrl` present) — see §8-2. Sort menu: Updated (default, current order) /
  Created / Name — client-side.
- **Project card (grid):** 16:10 media area — `thumbnailRef` when set, otherwise a designed placeholder per type
  (gradient + type glyph); scrim with type badge (+ "18+" for NSFW variants), name, "Stage · <i18n stage label>",
  "Updated <relative time>"; a visible kebab menu (`Menu`): Open, Project settings (rename/series), Copy, Delete.
  Whole card is a focusable link-button (Enter/Space opens). Completed projects show a play affordance that opens
  `/mithril/export?projectId=` (W12, existing route).
- **List row:** same data in columns, checkbox in select mode, same kebab menu; keyboard-operable.
- **States:** skeleton cards/rows; empty per category with the matching create action; **error state with
  Retry** (today a failed load looks empty); per-item busy overlay while copying/deleting.
- **Dialogs:** Rename/Settings and Copy restyled on the `src/ui` `Dialog`; delete confirm on the same Dialog
  (still a confirmation step).

### 3.4 Studio shell (`/mithril?project=`)

- **Header** = the app top bar in "project mode": back to *My Projects*, project name (opens Project settings),
  the existing header-slot rail on `xl`, Expert switch, account menu. Same slot id `mithril-header-stage-rail`.
- **Stage rail:** violet `StepIndicator` styling — numbered nodes, connector line filling to the current step,
  skipped steps dashed; same click/skip/positional-completion rules; same props.
- **Panels:** surfaces from tokens (no light-theme classes), the side panel as a glass column with section headers
  (Characters / Items / Backgrounds hubs, cost, stage controls slot, assets); centre panel with the stage title
  block and a sticky footer for Back / Next / Finish (Next keeps its disabled reason, now also shown as text).
- **Structure is not touched:** both desktop and mobile trees stay mounted, the portal slot keeps its mount rule,
  provider order and hydration gate unchanged (§6).

### 3.5 Creation (`/mithril/new-project`, `/mithril/video`, `/mithril/quickstart`)

- `/mithril/video` picker and `/mithril/new-project` step 1 share one **"What will you make?"** card grid (image
  cards per category, the same 4 + 6 choices and routes).
- `/mithril/new-project` step 2 reuses the restyled quick-start form patterns already shipped on the landing
  (numbered sections, genre chips, design-system `Select`, footer summary + Start), plus the series section.
- `/mithril/quickstart` gets the **5-phase indicator** as a *view* over the real steps: Input (ingest) → Analyze
  (adaptation + approval) → Customize (character setup) → Generate (frames / video) → Preview (timeline / export).
  The real stepper keeps its own stages.

### 3.6 Tokens and components

Reuse `src/ui` (Button, IconButton, Badge/StatusBadge, Card, MediaCard, FilterTabs, StepIndicator, ProgressBar,
Field, SectionHeader, Empty/ErrorState, Skeleton, Spinner, Avatar, Dialog, SegmentedControl, Select, Menu).
New, in `src/ui` or `src/features/app`: `AppShell` (Sidebar, TopBar, BottomTabs), `ProjectCard`, `ProjectRow`,
`ProjectActionsMenu`, `PageHeader`, `SearchField`, `TypePlaceholder` art, `RelativeTime`.

---

## 4. Mapping: reference → existing functionality → redesigned UI

Legend: **E** exists · **D** derivable from data already loaded, no backend change · **X** extra client reads
(no backend change, costs reads) · **N** does not exist.

| Reference element | Status | In the redesign |
|---|---|---|
| Sidebar: My Projects | E | `/projects` |
| Sidebar: AI Studio | E | *Create* → existing New Project routing |
| Sidebar: Home (dashboard) | D | Only if approved (§8-1): "Continue your project" = most recent `updatedAt`, Resume = W2 |
| Sidebar: My Library | D | Only if approved: projects with `finalVideoUrl` → `/mithril/export` |
| Sidebar: Settings | N (controls E) | Account menu holds Expert mode, language, sign out; a Settings page only if approved |
| Promo card "Create new animation" | E | Same action as *New Project* |
| Top bar search | D | Client-side name filter |
| Notifications bell | N | Hidden |
| Avatar menu | E | Account menu (name, email, Admin, sign out) |
| Project card thumbnail | D / X | `thumbnailRef` (free); fallback resolver costs up to 2 reads per project — only if approved (§8-3), lazy and bounded |
| Status: Completed | D (partial) | From `finalVideoUrl` (trailer / novel types only) |
| Status: Generating | X | Needs one job-queue query per project — not in Phase 1 |
| Status: Draft / Failed | N | Not shown; "In progress" replaces Draft without claiming a failure state |
| Generation % on cards | N per project | Not shown |
| Kebab menu actions | E | Open / Settings / Copy / Delete (+ Watch when completed) |
| Continue Watching (playback position) | N | Not shown |
| Library sort / filter | D | Client-side |
| AI Studio 5-step wizard | D as a view | Phase indicator over quickstart; real stages unchanged |
| Upload file / Paste text / Use template | E / E / D | `.txt` (+ `.docx` on the landing) / paste / sample stories — no PDF/EPUB claims |
| Google sign-in, Forgot password | N | Out of scope |

---

## 5. Components and pages affected

| Phase | Files (presentation) | Notes |
|---|---|---|
| 1 | new `src/features/app/*` (AppShell, Sidebar, TopBar, BottomTabs, AccountMenu reuse), `src/app/projects/page.tsx`, `ProjectListPage.tsx` (JSX + classes; state/handlers kept), `RenameProjectModal.tsx`, `CopyProjectModal.tsx`, `ContinuitySection.tsx` (skin), new `ProjectCard` / `ProjectRow` / `ProjectActionsMenu` | Keep `TYPE_CATEGORY_MAP`, `CATEGORY_CONFIG`, `TypeCategory` exports (or re-export) — used by `Mithril.tsx`, `MithrilHeader`, `OutputGallery`. Update test mocks for `Dialog`/`Select` if those components move to `@/ui`. |
| 2 | `MithrilHeader.tsx`, `StageRail.tsx`, `Mithril.tsx` (classes only), `MithrilProjectLoader.tsx` (loading/error UI), `CostTrackerDashboard` (inside `Mithril.tsx`) | Class/markup only; no change to mount conditions, providers, slot, trees. |
| 3 | `CreateProjectPage.tsx`, `app/mithril/video/page.tsx` + picker part of `QuickstartChatBox.tsx`, `Studio/QuickstartIngest.tsx` (chrome + phase indicator), `ExportScreen`, `CreditsPage` (skin) | Keep handlers and sequences; `isSubmittingRef` guard. |
| 4* | `/mithril/home`, `/mithril/library`, `/mithril/settings` (new, additive) | *Only if approved.* |

---

## 6. Business logic and behaviors that must not change

**URLs:** `/projects?category=` (7 ids; invalid → All; `router.replace` on tab change) · open routes (Simple via
`/mithril/studio?project=`, Expert `/mithril?project=&stage=`) with `setCurrentProject` first · `/mithril` without
project → `/projects`; not-found screen · `?stage=` push/normalization and the #709 guard · `/mithril/new-project
?category=` deep link, Back = `router.back()` · quickstart / `QuickstartGate` / export routes · post-login
`/projects` · Finish → `/projects?category=`.

**Storage:** `mithril_projects_view_mode`, `mithril_ui_mode` (+ `mithril-ui-mode-change` event),
`language_override`, `mithril_quickstart_text_<id>`; preferences POST `{uiMode}` only.

**Call sequences:** copy with rollback; delete (S3 tolerated → Firestore); sequential bulk delete keeping failures
selected; rename `[confirm] → updateProject({name}) → setProjectSeries`; creation sequence with the submit guard,
series required for T2V types, RC3 mapping inside `createProject`; `setCurrentStage` (state → URL → Firestore →
visited); `goToNextStage` hub detour; header `listProjects` only on demand; `document.title`.

**Rules:** admin sees/acts on all projects, copies keep the source owner; delete always behind a confirmation;
Next disabled while blocked; Back disabled on the first step; all non-skipped steps clickable; RC3 never enters
quickstart; Simple == Expert for RC3.

**Studio structure:** both trees mounted; provider order; hydration gate; portal slot only while the panel is
open and after the asset list on hub stages; nested provider on mobile; `CharacterHubStack` + `StageSidebarGate`;
`ContinueAutomationBanner` in both trees; header slot id.

**Tests that pin these:** `RenameProjectModal`, `ContinuitySection`, `CreateProjectPage.series` / `.rc3`,
`QuickstartGate`, `projectTypes.*`, `projects.*`, `ContinueAutomationBanner`, `useLandingFlows`. New tests will be
added for `/projects` (tabs ↔ URL, view mode key, open routing, copy/delete sequences, keyboard access) before the
JSX changes, so behavior is pinned first.

---

## 7. Implementation plan

| Phase | Deliverable | Verification |
|---|---|---|
| 0 | Characterization tests for `ProjectListPage` (URL ↔ tabs, view mode, open routing Simple/Expert, copy rollback, delete, bulk) and `MithrilHeader` (dropdown links, mode switch POST, logout) | Tests green on current code first |
| 1 | AppShell + `/projects` redesign + restyled Rename/Copy/Delete dialogs; error state; keyboard access; i18n of the page copy (CSV keys, KO/EN) | Phase-0 tests unchanged and green; browser pass desktop / tablet / 375px; admin and user accounts |
| 2 | Studio chrome: top bar in project mode, rail, panels, footer, loader states | Click-through of each project type's stages in Simple + Expert; `?stage=` deep links; hub detour; Next-blocked reason |
| 3 | Creation + adjacent pages (picker, new-project, quickstart phase indicator, export, usage) | Create every category/variant; quickstart both choices; RC3 on/off |
| 4* | Home / Library / Settings pages | Only after approval |

**Risks**

| Risk | Mitigation |
|---|---|
| Re-skinning `ProjectListPage` breaks a sequence (copy rollback, bulk delete) | Characterization tests first; handlers moved verbatim into a hook if the JSX is split |
| Moving dialogs/selects to `@/ui` breaks tests that mock shadcn module paths | Update mocks in the same commit; keep labels/i18n names the tests query |
| Studio class changes affect stage components that inherit colors | Only chrome files touched in Phase 2; stage screens later, one at a time |
| Thumbnail resolver adds reads | Not in Phase 1 unless approved; if approved: viewport-lazy, concurrency-bounded, cached per session |
| `--background:#000` override makes shadcn dialogs transparent | Use `src/ui` Dialog on these pages; fix the token only with a visual check of remaining shadcn users |
| Login needed to verify signed-in screens | Sandbox test account from the team, or the Firestore emulator; no real credentials entered by the agent |

---

## 8. Decisions needed

1. **New pages** — add Home (dashboard), Library and Settings as additive routes built only from existing data?
   Recommended: *not yet*; ship Phase 1–3 first, then decide.
2. **Progress chips on My Projects** — show *All / In progress / Completed* (Completed = has a final video,
   trailer/novel only)? Recommended: *yes* (no backend change, no invented states).
3. **Thumbnails** — use `thumbnailRef` only (free), or also the fallback resolver (up to 2 extra reads per project,
   lazy)? Recommended: `thumbnailRef` + designed placeholders in Phase 1.
4. **Search param** — allow the top-bar search to open `/projects?q=` (new, additive URL param)? Recommended: yes.
5. **Pre-existing behavior bugs** (IP tab create route, quickstart Revise feedback, unreachable `/mithril/video`
   chat, non-atomic rename) — fix in separate commits or leave? Recommended: separate, explicitly approved fixes.
6. **Linking `/mithril/credits`** as "Usage" in the sidebar — OK to surface an existing page? Recommended: yes.
7. **Test account** — a sandbox login for visual verification of signed-in screens.

---

## 9. Decisions and Phase 0–1 status (2026-11-13)

Decisions (§8) taken as recommended: no new Home/Library/Settings pages yet; progress chips *All / In progress /
Completed* (Completed = `finalVideoUrl`); `thumbnailRef` + type artwork only (no extra reads); search with `?q=`
read on load; pre-existing behavior bugs left for separate, approved fixes; `/mithril/credits` linked as *Usage*.

**Phase 0** — `src/components/Mithril/__tests__/ProjectListPage.test.tsx` pins URL ↔ tabs, the view-mode key, open
routing (Simple / Expert, stage fallback, `setCurrentProject` first), New Project routing, delete (S3 tolerated),
copy with rollback, and sequential bulk delete keeping failures selected. Run against the old markup first: 14/15
passed; the one failure was the missing error state (fixed in Phase 1).

**Phase 1** — shipped on `redesign/ui`:

| Piece | Where |
|---|---|
| App shell: sidebar (Projects / Create / Usage / Admin*), top bar (search, KO/EN, Expert mode, account menu), bottom tabs < 1024px | `src/features/app/AppShell.tsx`, `AccountMenu.tsx` (shared with the landing header), `hooks.ts` |
| `/projects` view: type tabs, progress chips, sort, select mode in both views, cards with thumbnail or type artwork, list rows, kebab menu (Open / Watch video* / Settings / Duplicate / Delete), skeletons, empty, filtered-empty, error + retry | `src/features/projects/ProjectsView.tsx`, `ProjectItems.tsx`, `projectDisplay.ts` |
| Container (state, service calls, routing — handlers unchanged) | `src/components/Mithril/ProjectListPage.tsx` |
| Dialogs on the design system: Project settings, Duplicate, delete confirm (`ConfirmDialog`, role="alertdialog") | `RenameProjectModal.tsx`, `CopyProjectModal.tsx`, `src/ui/primitives/ConfirmDialog.tsx` |
| All page copy in `translations.csv` (KO/EN); stage names from the stage's own label key (no more "35단계") | `mithril_projects_*`, `mithril_app_*` |
| Fixture preview without a session (dev only) | `/design-system/projects` (`?state=loading\|error\|empty`, `?dialog=…`, `?view=list`, `?admin=1`) |

\* Watch video only for projects with a final video → existing `/mithril/export?projectId=`. Admin only for admins.

Experience changes worth a reviewer's eye: in select mode a click on a card toggles its selection instead of opening
the project; the expert switch / language move into the account menu below 768px; the studio header (`MithrilHeader`)
is untouched until Phase 2.

## 10. Phase 2 status — studio chrome (2026-11-13)

**Pinned first** (both suites passed on the old code before any change):
`MithrilHeader.test.tsx` — the projects menu calls `listProjects` only when opened and links to `/projects` and
`/projects?category=…`; the Expert switch calls `setUiMode` and POSTs `{ uiMode }`; sign out calls `logout()`; the
project name opens Project settings on `/mithril*` only; Admin only for admins; `document.title`.
`StageRail.test.tsx` — every non-skipped step selectable, skipped steps disabled, `aria-current="step"`, passed steps
show a check, the header copy is portalled into `mithril-header-stage-rail`.

**Changed (presentation only):**

| Piece | Change |
|---|---|
| `MithrilHeader` | Glass top bar on the tokens; projects menu (`Menu`) with type icons; project name with edit affordance; Expert switch pill; Admin icon; the shared account menu now holds language (was a dialog) and sign out (was an icon), plus Expert mode below 768px. The rail slot keeps its id but is a flex item between the two sides instead of absolutely centred, so it cannot overlap a long project name. |
| `StageRail` | Violet numbered nodes, gradient connectors, serif stage title; same props, same click / skip / completion rules. In the header, steps other than the current one show their name from 1700px (always in the tooltip and to screen readers). On phones the rail scrolls the current step into view. |
| `Mithril.tsx` | Classes only: canvas background, surface panels, hub buttons, footer. Next's disabled reason is now also shown as text beside the buttons. Same mount conditions, providers, portal slot and both layout trees. `PanelCard` / `PrevNextButtons` moved verbatim to `StudioChrome.tsx`. |
| `MithrilProjectLoader` | Loading and error screens on the tokens; messages translated; "Go to My Projects" unchanged. |
| Dev preview | `/design-system/studio` (`?blocked=1`, `?admin=1`) renders the frame with fixture steps without `MithrilProvider`, so nothing touches Firestore. |

Not changed: stage screens themselves (they keep their own colours until Phase 3+), `MithrilContext`, routing.
Credits and Admin pages still use `MithrilHeader` and pick up the new look; moving them to the app shell is Phase 3.

## 11. `/projects` as a catalogue (2026-11-13, product request)

Request: make `/projects` feel like a streaming catalogue and remove the sidebar. Layout changed; behaviour did not.

| Before (Phase 1) | Now |
|---|---|
| Sidebar (Projects / Create / Usage / Admin) + bottom tabs on phones | One top bar: logo, project types as sections (Home / Trailer / Novel → Video / …; a "Browse" menu below 1280px), search that opens from its icon (covers the bar on phones), New Project, account menu (Usage, Admin for admins, Expert mode below 1536px, language, sign out). Type sections call the same `handleCategorySelect` (`router.replace('/projects?category=…')`). |
| Page title, type tabs, toolbar, grid | **Billboard**: the most recently edited project of the selected type (first of `listProjects`' `updatedAt desc` order), full-bleed artwork, Continue (= open, same routing), Project settings, Watch video when it has a final video. Empty view: the same frame inviting New Project. |
| — | **Rows** (horizontal, arrow paging on wide screens): Continue editing (no final video), Finished videos, and on Home one row per type. Capped at 24; derived from the loaded list, no extra reads. Rows open projects; selecting happens below. |
| Grid / list with toolbar | **All projects**: the same tools (progress chips, sort, select + bulk delete, grid/list with the same localStorage key). Cards are landscape posters with the name and state on the artwork; a finished project has a direct Watch button. |
| Search filtered the grid | Typing a search replaces the billboard and rows with **Results for "…"** plus "More to explore" chips (types that have matches; a chip switches the type). Progress counts follow the search. |

Tests: `ProjectListPage.test.tsx` now scopes per-project actions to the "All projects" / results region (the same
project also appears in the billboard and rows) and adds the billboard's Continue. All routing and service-call
assertions are unchanged.

## 12. Browse vs. search mode (2026-11-13, product request)

Request: the results grid is the **search mode** and the filters live there; the default view is by type; no
"Novel → Video"-style labels; designed loading / error / empty states.

- **Browse (default):** billboard + one row per type on Home (each row: type icon, count, *See all*). Inside a type:
  billboard + *In progress* and *Finished videos* rows. No filters here; cards still have their actions menu.
- **Search mode:** opened from the search icon (even before typing), from `/` or from a row's *See all* (which
  pre-selects that type and progress). It shows "All projects" or "Results for “…”", type chips with counts
  (*More to explore*), and a sticky toolbar with progress, sort, Select, grid/list; in select mode the toolbar turns
  into the selection actions (select all, clear, delete selected, done). ✕ / Escape closes search (clears the text and
  any selection); a section in the top bar also leaves search.
- **Labels:** Trailers / Web Novels / Webtoons / Manga / Original IP (KO: 트레일러 / 웹소설 / 웹툰 / 망가 / 오리지널 IP);
  hidden types: Webtoon Adaptations, Video Restyle.
- **States:** browse loading = billboard + row skeletons; search loading = chip + grid skeletons; error = the same
  panel in the failure colour with Try again (role="alert"); no projects = billboard / panel with New Project;
  no results = "No results for “…”" with Clear search and, when filtered, Clear filters.

Behaviour unchanged: the type still writes `?category=` with `router.replace`, open / copy / delete / bulk delete /
view mode as pinned by `ProjectListPage.test.tsx` (now 21 tests, including See all and leaving search).

## 13. Playback, hover preview, search reset (2026-11-13, product request)

- **No "See all".** The full list is reached only through search. Opening search starts from *All types / All*;
  closing it (✕, Escape) or picking a section in the top bar clears type, progress, sort, text and selection and
  returns to Home (`router.replace('/projects')`).
- **Progress tabs:** one segmented control with a sliding white thumb, status dots and quiet counts.
- **Type follows the scroll:** the type chips fade and lift as they slide under the top bar (scroll-linked); once
  they are gone, a type picker (current type, count, menu of all types) docks into the sticky toolbar beside the
  progress tabs — same row, not stacked.
- **Covers from finished work:** a finished project's cover is a still from its `finalVideoUrl` (frame at 1s, loaded
  only near the viewport, video metadata only — no Firestore reads); `thumbnailRef` still wins when set; otherwise the
  type artwork. The video's length is shown on the card.
- **Billboard:** features the most recently edited *finished* project of the view and plays its video like a
  streaming billboard (muted autoplay ~1.5s after it is on screen, pauses off-screen or in a hidden tab, fades back
  to the still at the end with Replay; sound toggle shared with the hover previews). Buttons: Play (→ existing
  `/mithril/export?projectId=`), Open project, settings. **Fallback:** no finished project → the most recently edited
  one with Continue (static); no projects → the "Turn a story into video" billboard with New Project. Reduced motion:
  no autoplay.
- **Cards and hover:** the green "Completed | Watch" badge is gone; finished cards show a quiet ✓ Completed, the
  video length and a play mark on hover. Hovering a card for ~0.45s grows it into a preview (origin = the card,
  1.5× wide, clamped to the viewport) with an action row (Play/Continue, settings, duplicate, delete, open) and
  meta; a finished project plays its first 5 seconds with a progress line. Mouse only (`hover: hover`); closes on
  scroll, resize, Escape or leaving it. Keyboard and touch use the card and its actions menu.

## 14. Sound, hover timing, smoother scroll (2026-11-13, product request)

- **Sound on by default** for the billboard (and hover previews, which share the setting). Browsers refuse audible
  autoplay until the person interacts with the page; then the video plays muted and sound turns on by itself at the
  first click, tap or key press (`playPreview` in `media.tsx`, pinned by `media.test.tsx`). The sound button is the
  person's choice and wins.
- **Hover preview:** opens after 220 ms (was 450), closes 40 ms after leaving (was 90) with a shorter exit; 1.25× the
  card, at most 360 px (was 1.5×, 440 px); compact action row (32 px buttons) and a one-line meta.
- **Search scroll:** docking is now scroll-linked through motion values (spring-smoothed) instead of a state toggle —
  the grid no longer re-renders while scrolling. The chips fade, lift and shrink slightly; the type picker grows in
  (width, offset, opacity) beside the progress tabs and only becomes focusable once mostly shown; the toolbar's glass
  and a soft edge under it fade in as it sticks.

## 15. Row counts, hover timing, no hover while scrolling (2026-11-13, product request)

- **Row counts:** each row now holds *every* project of its kind and its title shows that total (it used to show the
  24 cards a row was capped at, so "Web Novels 24" disagreed with the search chip's 71). Cards mount in batches of
  20 as the row is scrolled within a screen of its end (`ProjectCarousel`), so large accounts (admins see all
  projects) stay light.
- **Hover timing:** opens after 400 ms of resting on a card; closes as soon as the pointer leaves (no delay; a 90 ms
  exit). Cards without a size (not laid out) never open a preview.
- **No hover while scrolling:** any scroll (page or row) closes an open preview, drops a pending one, ignores cards
  that slide under a still cursor, and sets `<html data-scrolling>` so cards drop their hover look (scale, artwork
  zoom, play mark, actions) until scrolling has been idle for 180 ms. Pinned by `HoverPreview.test.tsx`.

## 16. Phase 3 status — creation and adjacent pages (2026-11-13)

**Pinned first:** `CreateProjectPage.flow.test.tsx` (type grid and Back, deep-link Back = `router.back()`, image types →
`/mithril?project=`, double-submit guard, Trailer: sample prefill, required genre, `createProject` →
`savePipelineSettings({targetDuration, videoProvider, aspectRatio, genreHint, episodeCount})` → staged story →
`/mithril/quickstart?project=`), alongside the existing series and RC3 suites. All 13 passed on the old page and on
the new one without changes.

| Page | Change (presentation only) |
|---|---|
| `/mithril/new-project` | Focused top bar (back, logo, title, 2-step indicator). Step 1 "What will you make?": image cards per type (art from `/public` samples, type icon, serif title, 2-line description). Step 2: the chosen type as a banner (Change type when not deep-linked), numbered section cards (variant chips with 18+ tag, name, series — `ContinuitySection`'s own frame becomes the card —, and for the inline Trailer settings: story with character count + genre, output as segmented controls + episode stepper (same 2–50 clamp), style via the design-system `Select` + style packs + instructions), inline error alert, sticky footer with a summary, Back and Start. With the RC3 flag on (sandbox) Trailer has no inline settings, as before. |
| `/mithril/video` | The always-open source picker becomes a full-screen page: back + logo bar, "What do you want to make?", four poster cards (Web Novel, Webtoon, Manga, Original IP — no arrows), a spinner on the IP card while its project is created and a visible error (it used to sit behind the overlay). Same routes. |
| `/mithril/quickstart` | Sticky top bar with back, logo and a five-phase indicator over the real steps (Input · Analyze · Customize · Generate · Preview); canvas + glow; buttons and cards on the brand tokens. Steps, hooks and choices unchanged. |
| `/mithril/export` | "Theatre" layout: back to My Projects, finished-video eyebrow + serif title, large player with a brand glow, gradient Download, round share buttons; skeleton while loading; designed no-video panel. Missing project id message translated. |
| `/mithril/credits` | Colour tokens only (canvas, surfaces, lines, brand accent; provider colours unchanged) and a spinner while loading. |
| `WorkGenreChips` | Token colours, `aria-pressed` (shared by New Project and quickstart). |
| Dev preview | `/design-system/new-project` (`?category=…`, `?picker=1` for the source picker) renders the real pages under a preview account — never press Start or the IP card there. |

Not done here: the quickstart story/choice screens' inner layouts beyond colours, the hidden `/mithril/video` chat UI
(still unreachable, untouched), `/mithril/studio` gallery (orphaned), and stage screens.

## 17. Toasts (2026-11-13, product request)

`useToast()` keeps its API (`toast({ variant, title, description, duration, action, altText })`, `dismiss`,
`toasts`; adds `clear()` and returns the toast id). Rendering moved to `src/features/app/ToastStack.tsx`:

- **Stack:** newest card in front, two older ones peeking behind (scaled, offset); hover or focus fans it out into a
  list and pauses every timer (progress bars pause too). Past five, toasts wait in a queue shown as "+N more" with
  Clear all. Identical toasts fold into one card with "×N" and a restarted timer. Swipe sideways to dismiss; touch
  taps fan the stack out.
- **Kinds:** success = green orb with a self-drawing check, "SUCCESS" label, green edge and progress, `role=status`;
  failure = red orb with a warning that shakes once, "FAILED" label, red edge and progress, `role=alert`
  (assertive); notice = violet. Reduced motion: fades only.
- **Placement:** top right under the top bar on desktop (380px), full width at the top on phones.
- `LanguageProvider` now wraps `ToastProvider` in `app/layout.tsx` (neither depends on the other) so toasts are
  translated. Dev playground: `/design-system/toasts`. Tests: `src/hooks/__tests__/use-toast.test.tsx`.
