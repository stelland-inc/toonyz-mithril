# Mithril UI Redesign — Phase 1: Exploration, Workflow Map & Implementation Plan

> Status: **draft for approval** · 2026-11-12 · Phase 1 is read-only — no source file, dependency or config was changed.
> Scope: the Next.js frontend in `src/` (the FastAPI backend in `mithril-backend/` is only traced where the UI depends on it).
> Inputs: the two Mithril reference boards (landing, showcase, sign-in, dashboard, My Projects, My Library, AI Studio), the live code, and screenshots of the current UI taken from a local `next dev` run (signed-out pages only — authenticated pages need Firebase credentials this checkout doesn't have).

---

## 0. Executive summary

**What Mithril actually is today.** A professional, multi-stage AI pre-production pipeline ("Story In, Motion Out"): 15 project types (novel → video, webnovel trailer, webtoon/manga → video, manga → webtoon, video → video, plus NSFW / 3D-BG variants), each a stepper of 2–9 stages (ID converter → story adaptation → character / prop / background sheets → image generation → video generation → timeline review → export). A *Simple* mode collapses the main novel/trailer flows to 4 visible steps; an *Expert* mode exposes everything.

**What the reference boards show.** A consumer-style "AI Animation Studio": a cinematic marketing site, a streaming-style dashboard (hero banner, Continue Watching, My Projects with Draft / Generating / Completed / Failed, My Library), Google sign-in, and a 5-step creation wizard (Input → Analyze → Customize → Generate → Preview).

**The gap is not only visual.** About half of what the boards show can be done as pure restyling. The other half references data or features that **do not exist** in the codebase:

| Shown in references | Exists today? |
|---|---|
| Dashboard / home for signed-in users | ✗ — sign-in lands on `/projects` (a plain table/grid) |
| Project status Draft / Generating / Completed / Failed | ✗ — projects only store `currentStage` (a number); status exists per clip/frame only |
| My Library of finished videos | ✗ — `finalVideoUrl` exists, only Trailer projects set it, only `/mithril/export` shows it |
| Continue Watching (playback position) | ✗ — nothing persists playback time |
| Google sign-in, Forgot password, Remember me | ✗ — email + password only, new accounts need admin approval |
| Settings / account page | ✗ — only header toggles (Expert mode, language, logout) |
| Showcase / examples with genre filter | ✗ — landing uses static images; no examples data source |
| Notifications bell, "Upgrade to Pro" | ✗ — no notification system; pricing CTAs have no handler, no billing |
| 5-step creation wizard | ≈ — real flow is Quickstart (ingest → adaptation approval → choice) + 4-step Simple stepper; can be *presented* as 5 phases |

**My recommendation:** adopt the references' *visual language* everywhere, map their *information architecture* onto real data (derive what can be derived, e.g. "Completed" = has final video, "Resume" = last-updated project at its current stage), and **hide** elements whose backing feature doesn't exist until you approve building it. Nothing fake, nothing mocked. §I lists the decisions I need from you.

**Five findings that shape the plan (all verified in code):**
1. **Every studio stage mounts twice.** `Mithril.tsx:466` (desktop tree) and `Mithril.tsx:527` (mobile tree) both render `<StageComponent />`; the other tree is only hidden with CSS. Effects and Firestore subscriptions run twice. Restructuring that layout is a *behavioral* change → needs approval (§H).
2. **There is no design-token layer.** `#619CD1` is hard-coded 819 times in 100 files; 11 different near-black surface colors; semantic tokens (`bg-background`, `bg-card`) are used ~10 times total. A later `:root{--background:#fff}` block in `globals.css:291-305` silently breaks shadcn's HSL tokens.
3. **Stage components are 1.5k–4.4k-line monoliths** mixing Firestore writes, job orchestration and JSX (e.g. `BgSheetGenerator/index.tsx` 4,391 lines, `WebnovelTrailer/index.tsx` 4,089). Job completions arrive via Firestore listeners owned by these components, so they must stay mounted exactly as today. They can only be restyled safely by token/class substitution, not restructuring.
4. **The checkout has no git and no env files.** Phase 2 needs a version-control baseline and a way to run authenticated pages (Firestore emulator or real credentials), or regressions can't be detected or reverted.
5. **~27k lines of dead legacy Toonyz code** (86/91 top-level components, all of `components/UI/`, 11/13 contexts, 18/19 stylesheets) plus unused MUI / flowbite / bootstrap / emotion. It isn't in the way, but it inflates search results and must not be "restyled" by accident.

---

## A. Project architecture

### A.1 Stack

| Layer | What's actually used (live code) |
|---|---|
| Framework | Next.js **14.2** App Router (`src/app`), React 18.3, TypeScript strict. PWA via `next-pwa` (prod only), Sentry, Vercel Analytics, GA. |
| Styling | Tailwind 3.4 (`darkMode: "class"`, `<body class="dark">` hard-coded in `app/layout.tsx:61`), `tailwindcss-animate`, `@tailwindcss/typography`. 13 shadcn/Radix wrappers in live use (Button, Input, Select, Label, Dialog, Card, Badge, Table, DropdownMenu, Toast, Switch, Popover, Textarea). Mithril code mostly uses raw elements (1,022 `<button>` vs 40 `<Button>`). Icons: `lucide-react` + 144 inline SVGs. |
| Fonts | Pretendard (jsDelivr CDN, `app/layout.tsx:55`) for body; `Instrument_Sans` via `next/font` on the landing page only. `public/fonts/*.woff2` (Pretendard variable/JP/Std) exist but are **not referenced**. |
| Motion | `framer-motion` 11 (8 live files: landing, QuickstartChatBox, Home/OutputGallery, VideoTimeline reorder, noise-background), `motion` 12 (`motion/react`, Tools/BgGenerator only), `gsap` 3.15 + `@gsap/react` (pricing cards only), `lottie-react` (route loader). `lenis` installed, **unused**. |
| Data | Firebase JS SDK v12 — **client components call Firestore directly** via `components/Mithril/services/firestore/*`. Firestore `onSnapshot` only for job-queue documents. S3 via Next API routes (`/api/mithril/s3/*` presign/proxy/copy/clear), CloudFront for videos. No React Query / SWR in Mithril (both installed, unused there). |
| Server | ~150 Next API route handlers. Long-running AI work uses an `orchestrator/{submit,status,cancel}` pattern for ~30 job families, proxied (with session + `X-User-Id` headers) to the FastAPI + taskiq + Redis service in `mithril-backend/`; results stream back through Firestore `job_queue` listeners (see §B.4). Some capabilities call Gemini / ModelsLab / ffmpeg directly from Next routes. The browser never talks to FastAPI. |
| Lint | Custom ESLint rule `mithril/no-raw-hangul` (error) — **all UI copy must go through `t()` / `translations.csv`**. |
| Auth | Custom email/password: bcrypt, Firestore-stored session, httpOnly cookie `mithril_session` (7 days) — `lib/mithrilAuth.ts`. Registration creates a *pending* user that an admin must approve. Roles `user` / `admin`. `src/auth.ts` + root `middleware.ts` (NextAuth v5 with Google/Kakao/Apple) are legacy Toonyz and not wired to any route. |
| i18n | `public/translations.csv` (9 languages, ko/en required) → `npm run i18n:generate` → typed `translations.generated.ts` (2,262 keys). Components use `useLanguage().t('key')` (2,492 calls); 21 files still use legacy `phrase()` (333 calls); the landing page keeps its own `pageLanguage` state. Default language `ko`. |
| Tests | Vitest unit tests for some services/utils; **no tests for the studio shell, StageRail or project-type config**. Storybook 8 is configured but has **no Mithril stories** and no `globals.css`/provider decorator. |

### A.2 Provider tree

```
app/layout.tsx
└─ ToastProvider › LanguageProvider (+ LanguageSetter) › MithrilAuthProvider › ProjectProvider
   └─ /mithril  → MithrilAuthGate › MithrilProjectLoader › Mithril
                   └─ CostProvider › StageSidebarProvider › MithrilProvider (2,732-line context) › MithrilContent
```

- `MithrilAuthProvider` (`auth/MithrilAuthContext.tsx`) — `GET /api/mithril/auth/session` on mount; exposes `user {id,email,role,displayName,preferences}`, `login/register/logout/refreshSession`.
- `ProjectProvider` — in-memory "current project" only.
- `MithrilProvider` — all studio state: stage navigation, per-stage domain state + async actions, pipeline settings, uiMode, job ids. Hydrated by `loadFromFirestore` (sequential + 7 parallel stage loaders); writes are immediate, per action, fire-and-forget. Its `value` is an un-memoized object literal, so every consumer re-renders on any change.
- `StageSidebarProvider` — a portal slot that lets a stage render controls into the shell's left "Settings" panel.

### A.3 Route map

| Route | Gate | Renders | Role today |
|---|---|---|---|
| `/` | none (same for guest & signed-in) | `app/page.tsx` (1,866 lines) | Marketing page + Trailer quick-start popup + inline login/register modal + intro chooser |
| `/mithril/login` | none | `auth/MithrilLoginPage` | Sign in / Create account → `/projects` |
| `/projects` | `MithrilAuthGate` | `ProjectListPage` | **De-facto post-login home** |
| `/mithril/new-project` | gate | `CreateProjectPage` | Category → settings → create |
| `/mithril/quickstart?project=` | gate + loader | `Studio/QuickstartIngest` | Trailer auto-pipeline |
| `/mithril/video` | gate | `QuickstartChatBox` + `SideNav` | Chat-style novel/series creation |
| `/mithril?project=&stage=` | gate + loader | `Mithril` | **The studio stepper** |
| `/mithril/studio` | gate | `Home/Home` (+ `OutputGallery`); with `?project=` → server redirect to `/mithril` | Legacy simple-mode door, kept for old links |
| `/mithril/export?projectId=` | gate | `ExportScreen` | Final video: play, download, share |
| `/mithril/credits` | gate | `CreditsPage` | USD spend tracker — **no inbound link** (only link was in dead `MithrilSidebar`) |
| `/mithril/admin` | `AdminAuthGate` | admin tabs | Users, credits, usage, templates, QA review |
| `/mithril/video-edit` | server session check | `VideoEditTabs` | PoC (badge says so), unlinked, timeline uses mock clips |
| `/tools/{anime-bg-studio,bg-generator,pano-crop,3d-screenshot}` | gate | `components/Tools/*` | Internal tools, only link to each other |
| `/poster`, `/mithril/3d-bg-test` | none | test/poster pages | Dev/test, unlinked |

### A.4 Component organization

```
src/components/Mithril/
  Mithril.tsx, MithrilContext.tsx, MithrilProjectLoader.tsx   ← studio shell + state
  MithrilHeader.tsx, StageRail.tsx, SidebarAssetSection.tsx    ← studio chrome
  config/projectTypes.ts                                       ← project types → ordered stages (+ simple-mode overlay)
  <Stage>/index.tsx (+ hooks/, components/, utils/)            ← one folder per stage (IdConverter, StoryAdaptation, …)
  ImageToVideo/                                                ← webtoon/manga pipeline (~34k lines)
  Studio/                                                      ← guided hooks (ingest, adaptation, design…), style config, VisualStylePackGrid
  Home/, ExportScreen/, VideoTimeline/, VideoEdit/, QaReview/, audio/
  services/{firestore,s3,datasets}, loaders/, hooks/, shared/, utils/, auth/
src/components/shadcnUI/      ← primitives (13 live, 22 dead)
src/components/{aceternity,magicui,pricing}/ ← noise-background, rainbow-button, CreatorPricingCards (GSAP)
src/components/Tools/          ← internal tool pages
src/components/*.tsx, UI/**    ← legacy Toonyz (dead except GlassButton, GoogleAnalytics, LanguageSetter, LottieLoader, Types)
```

---

## B. Complete workflow map

Notation: **Entry** · **Actions** · **Components** · **API / data** · **States** · **Navigation** · **Depends on**. File refs are under `src/`.

### B.1 Guest experience

#### W1 — Marketing homepage `/`
- **Entry:** root URL; also linked from every logo.
- **Actions:** browse sections (Features, How it works, Who it's for, Pricing, Contact); pick *Trailer* or *Series* (intro modal opened on **every** load, `app/page.tsx:376-380`, and repeated as hero cards `:752-787`); "Get started" → `/mithril`; EN/KO toggle.
- **Components:** `app/page.tsx` (sections at `:678`, `:1388`, `:1566`, `:1646`, `:1674`, `:1759`, `:1800`), `SideNav` (fixed 230px left rail shown to guests too), `CreatorPricingCards` (GSAP), `GlassButton`, `NoiseBackground`, `RainbowButton`, `BorderBeam`, `VisualStylePackGrid`.
- **Data:** static — cover thumbnails (`:33`, folder **missing** in this checkout → 400s), feature preview webps, intro mp4s (missing here), "How it works" video from CloudFront (~120 MB, local poster).
- **States:** framer-motion entrance + scroll-linked hero fade; no loading state needed.
- **Navigation:** Trailer → quick-start popup (W2); Series → `/mithril/video` (W6); Sign in / Get started → `/mithril` → gate → `/mithril/login` (signed-out) or `/projects` (signed-in, via loader redirect).
- **Notes:** header always says "Sign in" even when signed in (`:667`); no logout here. Pricing CTAs have no `onClick` (`pricing/CreatorPricingCards.tsx:352`). Hero copy says "Story In, **Moving** Out." (`translations.generated.ts:2063`) while the PRD slogan is "Story In, **Motion** Out."

#### W2 — Trailer quick-start popup (on `/`)
- **Actions:** paste story (or drag-drop a text file), choose model (Seedance / Veo3), novel vs chapter, duration 30/60/90 s, aspect ratio (4:3 & 3:4 are display-only and get clamped, `:257-268`), episode count (novel only), directing style *or* visual style pack, optional instruction → Submit.
- **Data:** `createProject({projectType:'webnovel-trailer', name: first 40 chars, ownerId, styleId?})` → `savePipelineSettings` → story text to `sessionStorage['mithril_quickstart_text_{id}']` → `router.push('/mithril/quickstart?project=…')` (`:419-463`).
- **States:** empty-text error; submitting label; inline `submitError`; backdrop locked while submitting.
- **Auth interplay:** signed-out submit stores a pending submit and opens the inline login modal; successful login auto-resumes (`:571-578`).
- **Bug:** the "Upload file" button calls `fileInputRef.current?.click()` (`:1022`) but no `<input type="file">` exists → button is a no-op; only drag-drop works.

#### W3 — Showcase / examples
- **Not implemented.** No examples page, no data source. `/api/examples` is unrelated (it stores RAG few-shot examples in the backend from the studio, `MithrilContext.tsx:1542`). Any showcase needs **official example videos + metadata** from the team.

### B.2 Authentication

#### W4 — Sign in / register `/mithril/login` and the homepage modal
- **Components:** `auth/MithrilLoginPage.tsx` (tabs Sign In / Create Account), homepage modal (`app/page.tsx:1256-1385`).
- **Sign in:** `POST /api/mithril/auth/login` → bcrypt check, `isActive` / `approvalStatus` check → Firestore session + `mithril_session` cookie → `router.push('/projects')`. Errors inline: invalid credentials, *pending approval*, *rejected*, *disabled*.
- **Register:** client checks password match + ≥ 8 chars; `POST /api/mithril/auth/register` → user created with `isActive:false, approvalStatus:'pending'` → "pending approval" screen; **user is not signed in**.
- **Session:** `GET /api/mithril/auth/session` on app mount; `MithrilAuthGate` shows a spinner, then `router.push('/mithril/login')` **without a return URL** (deep links are lost).
- **Logout:** only in `MithrilHeader` (`:211-219`) → `POST /api/mithril/auth/logout` → gate redirects to login.
- **Missing:** Google/OAuth, forgot/reset password (admin can reset in `/mithril/admin`), remember-me (cookie is fixed 7 days), already-signed-in redirect on the login page.

### B.3 Authenticated experience

#### W5 — "Dashboard"
- **Not implemented.** Signed-in users land on `/projects`. The closest thing, `Home/Home.tsx` + `Home/OutputGallery.tsx` at `/mithril/studio`, is reachable only via *New project* in Simple mode without a category.

#### W6 — Series / novel chat creation `/mithril/video`
- **Components:** `QuickstartChatBox.tsx` (1,057 lines) + `SideNav` + a page-local header (which shows "Sign in" although the page is gated).
- **Actions:** choose Novel / Webtoon / Manga tab → type or attach a text file (`file.text()`) → send.
- **Data:** first send → `createProject({projectType: text-to-video | webtoon-to-video | manga-to-video})` → chat transcript; runs the same guided hooks as W8 (ingest → adaptation); *Proceed* opens the settings popup (genre, model, duration, aspect, style/pack, episodes, instruction) → `savePipelineSettings` + `updateProject({styleId})` → choice cards: *Set up characters* (`/mithril?project=&stage=3`) or *Generate video directly* (design → storyboard → props/bg → frames → `stage=8`).
- **Notes:** the novel/chapter toggle is UI-only; Webtoon/Manga tabs feed text-only ingest and jump to text-to-video stage numbers → treat as **PoC**; free text while awaiting approval just re-runs adaptation.

#### W7 — Create project `/mithril/new-project`
- **Components:** `CreateProjectPage.tsx`. Step 1: six category cards; `?category=` deep-link skips to step 2. Step 2: variant chips (General / NSFW / 3D BG), name, and for text-to-video types the full settings form (mirrors W2). Trailer pre-fills "Sample Trailer" + `/samples/sample1.txt`.
- **Data:** `createProject` (double-submit ref guard) → `savePipelineSettings` / `updateProject({styleId})`.
- **Navigation:** Trailer → `/mithril/quickstart?project=`; other text types → `/mithril?project=` (stage 1); image/video types → `/mithril?project=`.
- **States:** "Creating…" spinner, inline error. `CreateProjectModal.tsx` (the only create UI with series/continuity fields) is **dead**.

#### W8 — Trailer quick-start pipeline `/mithril/quickstart?project=`
- **Components:** `Studio/QuickstartIngest.tsx` inside `CostProvider › StageSidebarProvider › MithrilProvider`; `thinking-orbs` indicator; `PipelineProgress`.
- **Flow:** ingest from sessionStorage (missing → error + "Go home") → story adaptation → **approval card** (genre, duration, characters, scenes, notes) → *Proceed* → choice: *Set up characters* (`setCurrentStage(3)`) or *Generate video directly* (design → storyboard → props/bg → frames → `setCurrentStage(8)`). Video generation itself is never auto-triggered.
- **States:** per-step progress, failing-step error with Retry / Home. *Revise* re-runs adaptation but **ignores the typed feedback** (`:336-346`). All guided hooks can run mocked via `NEXT_PUBLIC_MITHRIL_MOCK_PIPELINE`.

#### W9 — The studio stepper `/mithril?project=&stage=`
- **Loader:** no `?project` → `router.replace('/projects')`; `getProject(id, user)` (client-side owner-or-admin check) → null → "Project not found or access denied" + "Go to Projects".
- **Stages per type** (`config/projectTypes.ts`; array order = stepper order; step numbers are positional):

| Type | Expert steps | Simple mode |
|---|---|---|
| `text-to-video` (+nsfw) | ID Converter → Story Adaptation → Item (props) → Background sheet → Image gen → Video gen ⇢ Timeline review | **4 steps:** ID Converter → Character Sheet → Image gen → Video gen ⇢ Timeline review |
| `webnovel-trailer` (+nsfw) | same, trailer variants of BG/Image gen | same 4 steps |
| `text-to-video-anime-bg` (+nsfw) | ID Converter → Storyboard → Props → AnimeBgStudio → Image gen → Video gen | 5 steps (differs from PRD) |
| `manga-to-video` / `webtoon-to-video` (+nsfw) | Image splitter → (Panel editor / Character designer / Panel colorizer) → Image→Script → Style converter → CSV video gen | unchanged |
| `manga-to-webtoon` (+nsfw) | Image splitter → Character designer → Panel colorizer → Webtoon reframe → Webtoon composer | unchanged |
| `video-to-video` (+nsfw) | Clip upload & style → Restyle review | unchanged |

  Tool-only stages (no step, reachable via hubs/links): Story splitter, Character sheet (Expert), Character labeling, Video script, Webnovel storyboard, Direction analysis, Timeline review.
- **Navigation:** Next/Prev buttons; any rail step is clickable (no locking); the only gate is `nextStageBlockedReason` set by the ID Converter and only on *Next*. `setCurrentStage` pushes `?stage=` and writes `projects/{id}.currentStage`. Deep links to tool stages are normalized to the nearest visible step (e.g. `?stage=3` in Expert lands on stage 1). *Finish* → `/projects?category=…`.
- **Completion:** none stored — "completed" on the rail is positional; `currentStage` is the only persisted progress.
- **Chrome:** `MithrilHeader` (logo, projects dropdown, current project name → rename/settings modal, avatar initial, **Expert mode switch**, language dialog, admin shield, logout); desktop: StageRail card + optional left "Settings" panel (collapsed by default; hosts Character/Item/Background hubs, cost tracker, the stage portal slot, the asset section) + center panel; mobile: sticky compact rail, hub row, stage card, Prev/Next.
- **Copy bug:** Simple mode's Character Sheet step uses `labelKey: 'mithril_stage3'` = "Prop Designer / 프롭 디자이너".

#### W10 — Story input (upload / paste)
- **ID Converter (stage 1, `IdConverter.tsx`, 1,679 lines):** accepts **`.txt` / `.json` only** (`:649`; `.json` re-imports a saved project), ≤ 10 MB, read with `file.text()`; text stored via `POST /api/mithril/s3/text`, read back via `/api/mithril/s3/proxy`; sample novels from `public/samples`. No paste textarea here (the only textarea is custom instructions).
- **Paste** exists in the homepage popup (W2), `CreateProjectPage` (W7) and the chat box (W6, whose `+` input has no `accept` filter).
- **No PDF / EPUB / DOCX parsing for novels.** `pdfjs-dist` is used only to split manga pages; `@gxl/epub-parser` and `react-pdf` are unused. The reference's "Supported: PDF, TXT, DOCX" would be a **new feature**.

#### W11 — Story processing (glossary → split → adaptation → storyboard → direction)
- **Glossary / character extraction:** `submitGlossaryJob` → `/api/id-converter/orchestrator/submit` (+ chunked `submit-batch` from `IdConverter/ProcessingView.tsx`); inline `JobErrorDetails`; `GlossaryStaleBadge` for staleness. Sets the only Next-blocking reason.
- **Story splitter (tool):** `startStorySplit` in the context → `/api/story-splitter/orchestrator/submit`; on load a pending job older than 45 s is auto-cancelled (`MithrilContext.tsx:754-760`).
- **Story adaptation (stage 35):** async job; results written by backend *and* browser; scene reorder (up/down) and delete; **every edit calls `capturePair`** (writes training pairs to `adaptationPairs` via `ReasonCodePrompt`) — must be kept when restyling; A/B run without RAG; provider choice.
- **Storyboard (tool 4 / anime-bg stage):** `startStoryboardGeneration` → `/api/storyboard/orchestrator/submit`; inline prompt editing via `updateClipPrompt`; JSON / CSV / XLSX import; scene revise via synchronous `/api/storyboard/revise-scene`; clips carry `imagePromptA–D`, `videoPromptA–D`, `attention{Device,Action,Expression,Mood}`; clips can't be reordered.
- **Direction analysis (tool 36):** requires a storyboard; its output drives the Seedance variant prompts; the trailer **refuses to generate without it** (`WebnovelTrailer/index.tsx:2651-2656`).

#### W12 — Characters, props, backgrounds ("customization")
- **Character sheet (Simple step 2 / Expert tool):** synchronous Next routes calling Gemini directly (`/api/generate_character_sheet/{analyze, generate-profile, edit-profile, generate-mode, generate-master-sheet, detect-modes}`); images via `services/s3/images.ts`; series-level characters in `characterMasters`. `ProfileEditModal`, `StyleSlots`, `CharacterCardList`.
- **Character labeling (tool 37):** episode text → labeling job → review panels → master promotion; links project to a series.
- **Prop designer (stage 5, "Item"):** synchronous detect; async prop-sheet jobs (+ batch) with style-consistency judge fields; characters are props with `category: "character"`.
- **Background sheet (stage 6):** two near-duplicate implementations (4,391 vs 3,764 lines); synchronous analyze / plan / reference routes; async bg jobs only when `NEXT_PUBLIC_USE_BG_ORCHESTRATOR=true`.
- Hubs in the studio's left panel (W9) and the shell's `SidebarAssetSection` expose pushed characters / objects / backgrounds.

#### W13 — Animation style configuration
- Two separate concepts: **directing style** (camera/movement; `lib/ai/directing-style/*`; saved as `project.styleId`; its movement tokens are prepended to video prompts) and **visual style pack** (`Studio/styleConfig.ts` + `VisualStylePackGrid`; 12 packs). Chosen at creation (W2/W6/W7) and inside the trailer stage — where `selectedVisualStyleId` is local state only (lost on reload).

#### W14 — Image generation (stage 7)
- **Simple mode & trailer projects:** `WebnovelTrailerImageGenerator/index.tsx` (grid / list / kanban views) → synchronous `/api/nano_banana` (Gemini); references via `/api/image-proxy`; style prompt + aspect ratio controls are **portalled into the shell's left panel**.
- **Expert:** `ImageGeneratorWrapper` → legacy `ImageGenerator/index.tsx` (synchronous) or, with `NEXT_PUBLIC_USE_IMAGE_ORCHESTRATOR=true`, `ImageGeneratorOrchestrator.tsx` (async jobs + inpainting). NSFW has its own fork.
- **Guided quick-start frames** use the async `/api/image/orchestrator/submit` + `subscribeToProjectImageJobs`.

#### W15 — Video generation, voice & progress (stage 8, `WebnovelTrailer/index.tsx`, 4,089 lines)
- **Per clip, four variants** (A Device, B Action, C Expression, D Mood) — *directing-attention* variants of the same reference image (not camera angles), each with its own `status / videoUrl / jobId / s3FileName`; jobs routed to variants via `variantJobMapRef`.
- **Providers:** Seedance, Sora, Veo3, Grok I2V, Grok Imagine I2V (Wan variants exist but are unregistered).
- **Actions:** generate one / generate all (sequential, 200 ms gap, stoppable), cancel (UI resets immediately; cancel sent without waiting; cancels during in-flight submit are queued), regenerate (new job; old job not cancelled; guard against stale completions), per-variant upload / drag-drop, bulk image upload, CSV import/append, inpaint modal, clip review modal, client-side sequential preview, zip download, project JSON export/import.
- **Voice & narration:** on submit a TTS prewarm audio-embed job fires; on completion an auto-mux job swaps in the voiced video; dialogue-language picker; ElevenLabs voices assigned deterministically (`utils/voiceAssignment.ts`); `AudioExportPanel` (dialogue > narration priority, keyword-matched SFX from a catalog, BGM as text only, voice preview via `/api/audio/tts/synthesize`). No standalone voice stage.
- **Progress UI:** cards show a status pulse (*generating* / *retrying*) — no percentage, although jobs carry `progress` (0–1). Backend auto-retries retryable errors (shown as *retrying*); there is no user-facing retry button. Per-variant job error messages are **not** displayed (status only); submit failures show a destructive toast.
- **anime-bg projects** use `VideoGeneratorWrapper` → legacy `VideoGenerator/index.tsx` (direct `/api/video/submit` + browser polling) unless `NEXT_PUBLIC_USE_VIDEO_ORCHESTRATOR=true`.

#### W16 — Assembly, preview & export
- **Timeline review (tool 39):** `WebnovelTrailerTimelineReview` → `VideoTimeline/VideoTimelineEditor` (trim, drag-reorder via framer-motion `Reorder`, undo/redo, snapping, zoom, double-buffered `PreviewPlayer`). **Edits are local only** — export concatenates in Firestore order and ignores trims/reorders.
- **Merge:** `POST /api/mithril/trailer/concat` (server ffmpeg, 300 s) → `finalVideoUrl` (via `updateProject` in the trailer, `updateMetadata` in the timeline) → `/mithril/export`.
- **Export screen:** native `<video controls>`, cross-origin `<a download>` (likely opens a tab instead of downloading), share row (only X is a real intent; others copy the link). Only Trailer flows ever reach it; V2V uses the backend `video-assemble` job instead.
- **Webtoon / manga / V2V pipelines** (`ImageToVideo/*`, ~34k lines; `VideoToVideo/*`) follow the same job pattern with their own stage components (image splitter, panel editor/colorizer, image→script, style converters, CSV video generator, webtoon reframe/composer, clip upload & restyle review — V2V polls status every 3 s and shows raw 0–1 progress as "%" — `RestyleReview.tsx:88`).

### B.4 The async job pattern (shared by every generation workflow)

```
UI (stage component / guided hook)
  └─ POST /api/<type>/orchestrator/submit        (Next route: getCurrentSession, camel→snake, data-URL images → S3 first)
       └─ FastAPI /api/v1/<type>-jobs/submit     (creates Firestore job_queue doc, enqueues taskiq task on Redis)
            └─ worker: pending → submitted → polling → uploading → completed | failed | cancelled
                 (progress 0.1 … 0.7 polling, 0.8 uploading, 1.0 done; retryable errors → pending + retry_count)
UI ◀── Firestore onSnapshot on job_queue (per-type listeners in services/firestore/jobQueue.ts)
       first snapshot → pendingUpdates (applied after the stage's own data has loaded)
       later snapshots → onClipUpdate/onJobUpdate → stage state (+ browser writes results to Firestore)
cancel → POST /orchestrator/cancel → cooperative flag; 409 "already finished" treated as success
```

- The browser never calls FastAPI directly. Several capabilities skip the backend and call providers from Next routes (character/bg/prop sheet routes, `nano_banana`, thumbnails, scene revise, legacy video submit/status, trailer concat, zip).
- HTTP *polling* exists only in V2V (3 s) and the legacy `VideoGenerator`; HTTP *status* is otherwise used only for one-off restores on project load.
- Mock mode: `NEXT_PUBLIC_MITHRIL_MOCK_PIPELINE=true` short-circuits guided hooks, video submit and the timeline — useful for UI work (Firestore is still required).
- **Redesign implication:** stage components must stay mounted exactly as they are while jobs run; changing when a stage mounts/unmounts, or the order of its effects, can drop or misroute completions (first-snapshot `pendingUpdates`, `variantJobMapRef` rebuilt before pending updates are applied).

### B.5 Projects, library, account & admin

#### W17 — My Projects `/projects`
- **Components:** `ProjectListPage.tsx` + `MithrilHeader` + `RenameProjectModal` + `CopyProjectModal`.
- **Data:** `listProjects(user)` — admin: all; user: `ownerId == id`; ordered by `updatedAt`; **no pagination, no status**.
- **Actions:** category tabs All / Trailer / Novel / Webtoon / Manga with counts (synced to `?category=`); list/grid toggle (localStorage); open (Simple → `/mithril/studio?project=` → server redirect → `/mithril`; Expert → `/mithril?project=&stage=currentStage`); rename (also edits series/continuity fields); copy (`copyProject` + `POST /api/mithril/s3/copy-project`, rollback on failure, toast); delete (native `confirm()` → S3 clear → `deleteProject`; failure `alert()`); *New project* (category-aware).
- **States:** skeleton rows/cards while loading; errors only logged (failure looks like the empty state); empty state.
- **Gaps:** grid shows a stage icon, never `thumbnailRef`; no search, sort or status filter; Korean copy hard-coded.

#### W18 — Output gallery `/mithril/studio` (no project)
- `Home.tsx`: three-step guide stills, "Create a project" (creates an empty `text-to-video` project), Gallery toggle. `OutputGallery.tsx`: lists Trailer + Novel projects, resolves a thumbnail per project (`thumbnailRef` → first video clip → scene-0 image → category icon; **N+1 Firestore reads**, concurrency 3); tiles open the editor; ignores `finalVideoUrl`; sample fallback when empty. The best existing building block for a Library.

#### W19 — Library, Continue Watching, Drafts
- **Not implemented.** No playback-position persistence anywhere; "draft" exists only in marketing copy; finished videos = projects with `finalVideoUrl` (Trailer only).

#### W20 — Settings & account
- **Not implemented as a page.** Available controls: Expert mode switch (localStorage `mithril_ui_mode` + `POST /api/mithril/user/preferences` — the API accepts **only** `uiMode`), language dialog, logout — all inside `MithrilHeader`. No profile edit, password change or delete-account.

#### W21 — Credits `/mithril/credits`
- `GET /api/credits?type=dashboard…` (session-checked proxy to backend `/credits/me/*`) → date presets, project filter, totals (Total / Video / Image / Text), per-provider / per-stage / per-project bars; loading + error screens. Shows **USD spend, not a balance**. Orphaned (no link).

#### W22 — Admin `/mithril/admin`
- Tabs: Users (list / create / edit / reset password / approve / deactivate / delete via `/api/mithril/admin/users*`), Credits (admin mode), Usage (`JobHealthPanel` + Firestore metrics), Templates (`ProductionTemplateEditor`), QA Review. Entry: admin shield in `MithrilHeader`. Uses a light `#f0f4f9` palette under forced dark.

#### W23 — Rename / project settings, Copy, Delete
- See W17. `copyProject` doesn't copy `styleId`, `guidedSettings`, `thumbnailRef`, `finalVideoUrl` or the `webnovelTrailer` subtree; `deleteProject` misses several stage subcollections. (Pre-existing data bugs — out of redesign scope, listed in §H.)

### B.6 Workflow dependency graph

```
/ ──(Trailer)──▶ quick-start popup ──(auth?)──▶ login modal ──▶ /mithril/quickstart ──▶ /mithril?stage=3|8 ──▶ … ──▶ /mithril/export
/ ──(Series)───▶ /mithril/video ──────────────────────────────────────────────────────▶ /mithril?stage=3|8
/ ──(Sign in / Get started)──▶ /mithril ──(signed out)──▶ /mithril/login ──▶ /projects
/projects ──▶ /mithril/new-project ──▶ /mithril/quickstart (Trailer) | /mithril (others)
/projects ──(open)──▶ /mithril?project=&stage=   (Simple: via /mithril/studio redirect)
/projects ──(Simple, New, no category)──▶ /mithril/studio (Home / Gallery)
studio Finish ──▶ /projects?category=        Trailer merge/export ──▶ /mithril/export
```

---

## C. Existing UI inventory

### C.1 Pages / layouts (current look)

| Screen | Current visual | Reuse verdict |
|---|---|---|
| Landing `/` | `#080808`, brand blue `#619CD1`, Instrument Sans, centered hero "Story In, Moving Out.", scrolling cover-art columns at 28 % opacity, cards with 1px white/6 % borders, fixed left `SideNav` even for guests | Keep all logic (quick-start, login modal, pending-submit resume, language); rebuild sections visually |
| Login | Centered `#211F21` card, lock icon, segmented tabs, blue button | Keep logic; new split-screen `AuthShell` |
| `/projects` | `#0F0F0F`, table/grid, stage icons, Korean hard-coded | Keep data/actions; new card grid + list rows |
| New project | `#0d0e10`, category cards, long settings form | Keep logic; restyle as "AI Studio" entry |
| Quickstart / chat | `#0A0A0A` / black, chat bubbles, thinking-orbs | Keep hooks; restyle around a 5-phase indicator |
| Studio shell | Header `bg-black/90`, StageRail card, `#0B0B0D` side panel, `#111` canvas | Restyle; **don't restructure** |
| Stage screens | Each its own palette (slate / yellow / cyan / zinc / gray) | Token substitution only |
| Export | `#0a0a0a`, native `<video controls>`, share row | Restyle, unify player |
| Credits / Admin | `#0F0F0F` / light `#f0f4f9` | Restyle late (low traffic) |

### C.2 Shared building blocks worth keeping

- **Pure presentation, safe to restyle:** `StageRail.tsx` (231 lines), `CopyProjectModal`, `ExportScreen`, `VideoTimeline/PreviewPlayer.tsx` (double-buffered clip sequencer — best base for a unified player), `PipelineProgress`, `VisualStylePackGrid`.
- **Presentation with wide reach:** `MithrilHeader.tsx` (studio, projects, credits, admin).
- **Logic worth reusing in new screens:** `listProjects`, OutputGallery's thumbnail resolver, `finalVideoUrl`, `useUiMode`, `useLanguage`, `useMithrilAuth`.
- **Landing effects already present:** `FadeIn` (useInView), `ScrollColumn`, `GlassButton`, `NoiseBackground` (Aceternity), `RainbowButton` (Magic UI, animation removed), `BorderBeam`, GSAP pricing cards.
- **shadcn primitives:** the 13 live ones become the base of the new primitives once the token bug is fixed (§E.1).

### C.3 Responsive & accessibility baseline

- Breakpoints: <¼ of 215 live files use any; shell uses only `md:` / `sm:`; 60 fixed `min-w-[…px]` tables; no "desktop recommended" notice.
- Dark only (light-mode classes are dead weight; 2,630 `dark:` tokens always apply).
- Reduced motion: only `StageRail` (`motion-reduce:`) and the pricing cards check it; endless loops on the landing ignore it.
- Imagery weight: `public/images/style-packs` = 30 MB of 2–3 MB PNGs rendered `unoptimized`; character templates 37 MB.

---

## D. Design gap analysis

### D.1 Visual language — reference vs current

| Aspect | References | Current | Change |
|---|---|---|---|
| Canvas | Deep indigo-black with violet ambience (≈ `#0B0912`) | Neutral near-black, 11 variants | Single token set, subtle violet tint |
| Primary color | Violet (≈ `#7C5CFF`→`#6D28D9` gradient), glowing | Steel blue `#619CD1` (819 hard-codes) | **Brand decision** (§I-1) |
| Display type | Elegant high-contrast serif ("Your Stories, Reimagined as Animation."), accent word in violet | Geometric sans (Instrument Sans) | Add display serif; keep Pretendard body (Korean) |
| Imagery | Full-bleed cinematic anime key art (sunset sky, castles, characters), image-first cards | Text-first; low-opacity cover walls; icons | Needs an art pipeline (§I-6) |
| Buttons | Pills: gradient primary with glow, ghost secondary with arrow/play glyph | Rounded-lg rectangles | New `Button` variants |
| Cards | 12–16px radius, thumbnail with bottom scrim, title + meta in overlay, circular play button, kebab menu | Bordered text cards | New `MediaCard` / `ProjectCard` |
| Status | Colored dot + label (Generating 68 % violet, Draft amber, Completed green, Failed red), progress bars | Stage name text | `StatusBadge` + derived status (§E.4) |
| Navigation (app) | Left sidebar: Home, My Projects, My Library, AI Studio, Settings; promo card; top search + bell + avatar | Top header only; dropdown of categories | New `AppShell` |
| Navigation (marketing) | Top nav: Product ▾, Examples, Pricing, FAQ, Sign in (ghost), Get started (primary) | Top nav + left SideNav | Drop guest SideNav; nav anchors |
| Auth | Split screen: art panel (glowing book / figure over castle) + form card | Centered card | `AuthShell` |
| Wizard | 5 numbered steps with connecting line; option cards (Upload / Paste / Template) | StageRail of 4–9 steps | Restyle StageRail; present Simple flow as 5 phases |

### D.2 Screen-by-screen

| Reference screen | Maps to | Visual-only? | Needs data derivation | Needs new feature / backend |
|---|---|---|---|---|
| Landing hero, What is Mithril, How it works, Features, CTA band, footer | `/` | ✓ | — | Official artwork/video |
| Animation Showcase (genre chips, 2-col grid) | new section/page | — | — | Example videos + metadata (content) |
| Sign in (Google, email, remember, forgot) | `/mithril/login` | ✓ form + layout | — | Google OAuth, password reset, remember-me |
| Dashboard hero "Continue your story" | new | — | Last-updated project + its stage/thumbnail | Real *watch* progress needs persistence |
| Continue Watching row | new | — | Could be "Recent projects" | Playback position store |
| My Projects with status filters | `/projects` | ✓ grid | Completed = `finalVideoUrl`; Generating = active job (extra reads) | Persisted project status (backend) |
| My Library (sort/filter) | new | — | Projects with `finalVideoUrl` | Final video for non-Trailer types |
| AI Studio 5-step (Upload / Paste / Template) | `/mithril/new-project` + quickstart + Simple stepper | ✓ | "Template" = sample story (`/samples/*.txt`); upload = `.txt` only | PDF / DOCX / EPUB parsing; real templates |
| "Voice and Narration" feature card | trailer stage audio (W15) | ✓ (marketing copy) | — | — (exists inside the video stage) |
| Generation progress "68 %" | job `progress` 0–1 on clip/frame jobs | ✓ per clip | Per-project aggregate needs extra reads | — |
| Settings | new | ✓ | Existing prefs | Profile / password APIs |
| Bell, Upgrade to Pro | — | — | — | Notifications, billing |

### D.3 Must remain functionally untouched

Auth flows and messages (pending/rejected/disabled), `MithrilAuthGate`/`AdminAuthGate` behavior, every Firestore read/write and its timing, `createProject → savePipelineSettings → sessionStorage → route` sequences, the pending-submit resume after login, `?stage=` normalization, Simple/Expert overlay, `nextStageBlockedReason`, StageSidebar portals, both mobile/desktop stage trees, job submit/status/cancel and subscriptions, copy/delete rollback, export/merge, admin operations, i18n keys, env-flag variants (`NEXT_PUBLIC_USE_*_ORCHESTRATOR`).

---

## E. Proposed redesign architecture

### E.1 Design tokens (single source of truth)

1. **Fix the token base first:** remove/rename the later hex `--background/--foreground` block in `globals.css:291-305` so shadcn's HSL tokens resolve (this *visibly* changes shadcn Dialog/Toast/Input/Badge backgrounds — they currently render transparent — so it's part of Phase 1 of implementation, verified per component).
2. **Re-use shadcn's semantic names** (`background`, `card`, `popover`, `primary`, `muted`, `border`, `ring`, …) with Mithril values in `.dark`, so existing primitives restyle automatically; add Mithril extras:

| Token | Proposed value (if violet is approved) | Replaces |
|---|---|---|
| `--background` | `#0B0912` | `#080808`, `#0A0A0A`, `#0F0F0F`, `#0d0e10`, `#111`… |
| `--surface-1` / `--card` | `#13101C` | `#0B0B0D`, `#14151A`, `#1A1A1C` |
| `--surface-2` / `--popover` | `#1B1727` | `#211F21`, `#272727`, `#2A282A` |
| `--border` | `rgba(255,255,255,.08)` (strong `.14`) | `white/[0.06–0.14]` (496 uses) |
| `--foreground` / `--muted-foreground` / `--subtle` | `#F4F2FA` / `#A8A2BB` / `#6E6884` | `#E2DED8`, `#9A9490`, `#8A8480` |
| `--primary` / hover / soft | `#7C5CFF` / `#6A48F0` / `rgba(124,92,255,.14)` | `#619CD1` (819), `#4A84BA` (119), `#4A85BA` |
| `--primary-gradient` | `linear-gradient(135deg,#8B6CFF,#6D28D9)` | — |
| `--glow-primary` | `0 0 0 1px rgba(139,108,255,.45), 0 10px 32px -8px rgba(124,92,255,.55)` | ad-hoc `shadow-[0_0_20px_rgba(97,156,209,.4)]` |
| `--status-generating / draft / completed / failed` | `#8B6CFF` / `#F5A524` / `#22C55E` / `#EF4444` | per-file reds/greens |
| `--scrim-bottom` | `linear-gradient(to top, rgba(11,9,18,.92), transparent 60%)` | per-card gradients |
| Radius | 8 / 12 / 16 / 20 / pill (wire `--radius` into Tailwind) | mixed |

   Tailwind: expose as `bg-surface-1`, `text-subtle`, `shadow-glow`, `bg-primary-gradient`, `text-status-*`, plus a typographic scale (`text-display-xl` … `text-micro`).
3. **Hex migration** is done screen by screen, never by global find-replace: some hex values are used in canvas/mask/SFX rendering and SVG data, not CSS.

### E.2 Typography

- **Display:** a high-contrast serif for marketing headlines, auth and page titles (candidates: *Fraunces*, *Playfair Display*, *Cormorant Garamond*; Korean pairing *Gowun Batang* (already referenced) or *Noto Serif KR*) via `next/font`.
- **UI/body:** Pretendard self-hosted with `next/font/local` from the unused `public/fonts/*.woff2` (removes the CDN request and finally defines `--font-pretendard`, which `font-pretendard` already expects).
- Scale: display-xl `clamp(44px,6vw,80px)/1.02`, display-l 48, h1 32, h2 24, h3 18, body 15–16, small 13, micro 11 caps + tracking. Serif only for headings ≥ 24px; never in dense studio UI.

### E.3 Layout shells (components, not route groups — URLs and segment layouts stay unchanged)

| Shell | Used by | Contents |
|---|---|---|
| `MarketingShell` | `/` (+ showcase section/page if approved) | Top nav (Product ▾ anchors, Examples, Pricing, FAQ, auth-aware CTA*), footer. No left SideNav for guests. |
| `AuthShell` | `/mithril/login`, homepage auth modal skin | Split: cinematic art panel + form card; collapses to form-only on mobile |
| `AppShell` | Dashboard*, `/projects`, Library*, Settings*, `/mithril/credits`, `/mithril/new-project`, `/mithril/video` | 240px sidebar (Home*, My Projects, My Library*, AI Studio, Settings*; admin link for admins) + top bar (project search, language, avatar menu with **Expert mode**, Admin, Logout). Mobile: top bar + bottom tab bar. Absorbs every `MithrilHeader` function used on these pages. |
| `StudioShell` | `/mithril?project=`, `/mithril/quickstart` | Restyled `MithrilHeader` + `StageRail` + side panel + `PanelCard`. **Same DOM structure**: both trees, the collapsed-by-default panel, and the portal slot are preserved. |

\* = depends on decisions in §I.

### E.4 New and restyled components

```
src/components/Mithril/ui/            (new design-system folder, wraps shadcn/Radix where possible)
  Button (primary-gradient | secondary-ghost | subtle | icon; sizes; loading)
  Chip / FilterTabs (with motion layoutId indicator)
  Card, MediaCard (thumbnail + scrim + play button + meta + kebab), ProjectCard, ProjectRow
  StatusBadge, ProgressBar (animated), StepIndicator (numbered, connector line)
  SectionHeader (title + subtitle + "View all →"), EmptyState, Skeleton, ErrorState (with retry)
  Dropzone, SearchField, AvatarMenu, Sidebar/BottomTabs, PageHeader
  VideoPlayer (one player built on VideoTimeline/PreviewPlayer + native controls)
  Dialog / Toast / DropdownMenu skins (via tokens)
src/components/Mithril/layout/        MarketingShell, AuthShell, AppShell (StudioShell = restyled existing files)
src/components/Mithril/marketing/     Hero, WhatIsMithril, HowItWorks, Showcase, Features, CtaBand, Footer
src/components/Mithril/motion/        MotionProvider (MotionConfig reducedMotion="user"), Reveal, Stagger presets, gsap setup
```

**Derived project status (no backend change):** `Completed` if `finalVideoUrl`; otherwise `In progress · <stage label>` from `currentStage`. *Generating* / *Failed* need job state per project (extra Firestore reads or a backend-maintained field) — only with approval (§I-2).

### E.5 Page structure (target)

- **Landing:** Hero (full-bleed key art, serif headline, Start creating / Explore examples) → What is Mithril (copy + video card using the existing how-it-works video) → How it works (5 steps = PRD's 5 phases: Import → Structure → Scene script → Production assets → Animation draft) → Showcase (only with official examples) → Features (existing 3 features + audiences, re-skinned as cards) → Pricing (existing GSAP cards, re-skinned; CTAs stay inert or link to contact until billing exists) → Contact → CTA band → Footer. Trailer/Series choice stays (as hero cards and/or the intro modal — §I-7).
- **Sign in:** AuthShell; Sign In / Create account tabs; pending-approval screen restyled; Google / Forgot password only if approved.
- **Dashboard (if approved):** "Pick up where you left off" hero = most recently updated project (thumbnail, stage, Resume → existing open logic); Recent projects row; Finished videos row (Library); quick-create cards (Trailer / Series / New project).
- **My Projects:** page header + *Create new animation*; category tabs (existing) + optional derived-status chips; search (client-side over the already-loaded list); grid of `ProjectCard` with real thumbnails (reuse OutputGallery resolver, lazily, to bound N+1 reads) or list rows with Resume / Watch actions; rename / copy / delete unchanged (confirm dialogs restyled — native `confirm()` replacement is a behavior change, needs approval).
- **My Library (if approved):** grid of finished videos (`finalVideoUrl`), sort newest/oldest, click → existing `/mithril/export`.
- **AI Studio (create):** `/mithril/new-project` as "Turn your ideas into cinematic animation": category cards → settings; *Upload .txt / Paste text / Use sample story* (no PDF/DOCX claim until parsing exists). Quickstart & chat flows get a 5-phase indicator: **Input** (ingest) → **Analyze** (adaptation + approval) → **Customize** (character sheet / style) → **Generate** (images + video) → **Preview** (timeline review / export). The real stepper keeps its own steps; the 5-phase indicator is a *view* over them.
- **Settings (if approved):** Account (name/email/role read-only), Workspace (Expert mode, language), Usage (link to credits), Admin (admins), Sign out.

---

## F. Animation strategy

**Principles:** one library per job, no overlapping implementations; transform/opacity only; marketing pages may be cinematic, the studio stays calm and fast; everything respects `prefers-reduced-motion` (`MotionConfig reducedMotion="user"` + `gsap.matchMedia()`); infinite loops pause off-screen.

**Already installed:** `motion` 12, `framer-motion` 11 (same engine, older API surface), `gsap` 3.15 + `@gsap/react` (ScrollTrigger and SplitText ship free with gsap ≥ 3.13), `lenis` (unused). **Not installed:** React Bits and Aceternity are copy-in source components — each pick lands as a reviewed file under `src/components/Mithril/effects/`, pulling only the deps it needs.

| Library | Use it for | Where | Why this tool |
|---|---|---|---|
| **Motion** (`motion/react`) — primary | Card hover lift + image zoom, press feedback; staggered reveals of grids/rows; `layoutId` active indicator on tabs/chips; `AnimatePresence` for modals, menus, toasts, quickstart chat bubbles, wizard phase transitions, status changes; animated progress bars; enter-only page fades inside shells | Everywhere (studio: hover/presence/progress only) | Declarative, React-state driven, already in the bundle. **Consolidate**: new code imports `motion/react`; migrate the 8 live `framer-motion` files, then drop `framer-motion` (dependency change → your approval). Avoid `template.tsx` page transitions — it remounts children and would re-run effects. |
| **GSAP** (+ ScrollTrigger, SplitText) | Landing hero entrance timeline (layered key-art parallax + headline line reveal + CTA), *How it works* pinned scroll sequence (connector line draws, steps light up), CTA band parallax; keep existing pricing-card timelines | Landing only | Timeline sequencing and scrubbed scroll storytelling are what GSAP does best; already used for pricing. Scoped with `useGSAP` for cleanup. |
| **Lenis** (optional) | Smooth scroll on the landing page only, synced to ScrollTrigger | Landing only | Already installed; disabled on touch and reduced motion. Skip if it fights native scroll on Korean IMEs/trackpads. |
| **React Bits** (selective, ≤ 3) | `Magnet` on the hero primary CTA (pointer: fine only); `ShinyText` for the eyebrow badge; `GradientText` for the emphasized headline word | Landing (+ auth headline) | Small, distinctive text/interaction effects. **Not** used for the hero headline reveal (GSAP owns it) and **no WebGL** components (`ogl`-based Aurora/Galaxy) — too heavy for the gain. |
| **Aceternity UI** (selective, ≤ 3) | `Spotlight` behind the hero; `AuroraBackground` (CSS-only) on the auth art panel and CTA band; `GlowingEffect` / card spotlight on feature & showcase cards; keep existing `NoiseBackground` | Landing, auth, dashboard hero (lightly) | Premium ambient treatments that are mostly CSS + motion. Avoid three.js/tsparticles-based components. |

**Studio rule:** inside `/mithril?project=` only Motion micro-interactions (no ambient backgrounds, no GSAP, no React Bits / Aceternity). Stage components are heavy and often render videos/canvases.

**Budgets:** ≤ ~60 KB gz of new effect JS on the landing route; LCP image (`priority`, AVIF/WebP, ≤ 250 KB); no animation on scroll containers inside the studio; CLS 0 for reveals (animate from opacity/translate, not layout).

---

## G. Implementation roadmap

Each phase ends with a regression pass of the workflows it touches (§H.4) and is shippable on its own.

| # | Phase | Scope | Key files | Risk |
|---|---|---|---|---|
| 0 | **Safety net** (prerequisite) | Version-control baseline (git init or work in the real repo); runnable authenticated env (Firestore emulator + Java, or real creds) with `NEXT_PUBLIC_MITHRIL_MOCK_PIPELINE=true` for UI work without providers; confirm production values of the `NEXT_PUBLIC_USE_*_ORCHESTRATOR` flags (decides which stage forks are live); screenshot baseline of every screen; written smoke checklist per workflow | — | Low |
| 1 | **Design system foundations** | Fix CSS token override; Mithril tokens + Tailwind theme; fonts (`next/font` serif + local Pretendard); `Mithril/ui/*` primitives; `MotionProvider`; optional Storybook decorator + stories for primitives | `globals.css`, `tailwind.config.js`, `app/layout.tsx`, new `Mithril/ui/*` | Medium (token fix changes shadcn visuals globally) |
| 2 | **Guest landing** | Split `app/page.tsx` into presentational section components **without changing its handlers/state**; new hero, How it works (GSAP), features, CTA band, footer; drop guest SideNav; keep quick-start popup + login modal + intro logic intact (only skins) | `app/page.tsx`, `Mithril/marketing/*` | Medium (1,866-line file holds auth + project-creation logic) |
| 3 | **Authentication** | `AuthShell`; restyle `/mithril/login` and homepage auth modal; pending-approval screen | `auth/MithrilLoginPage.tsx`, `app/page.tsx` modal | Low |
| 4 | **App shell + dashboard** | `AppShell` replacing `MithrilHeader` on non-studio pages (all its functions preserved); dashboard page if approved | new shell, `ProjectListPage`, `CreditsPage` | Medium |
| 5 | **Projects & library** | `/projects` cards/rows with thumbnails, search, chips; Library view if approved; restyled rename/copy modals | `ProjectListPage`, `OutputGallery`, modals | Medium (thumbnail N+1) |
| 6 | **AI Studio & creation** | `new-project`, quickstart, chat box, 5-phase indicator; then the studio shell (`MithrilHeader`, `StageRail`, side panel); then stage screens by traffic: ID Converter → Character Sheet → Trailer Image Gen → Trailer/Video Gen → Timeline Review → Export → Expert-only stages → webtoon/manga/V2V → Tools → Admin | `CreateProjectPage`, `QuickstartIngest`, `QuickstartChatBox`, `Mithril.tsx` (classes only), `StageRail`, stage folders | **High** (monoliths, env-flag variants, portals) |
| 7 | **Motion polish** | Motion consolidation, GSAP sequences, React Bits / Aceternity picks, reduced-motion audit | effects folder | Low–Medium |
| 8 | **Responsive & regression** | Mobile passes for every shell (bottom tabs, studio mobile tree), image optimization (style packs), a11y (focus rings, contrast, labels), full workflow regression on all 15 project types × Simple/Expert × both orchestrator flags | all | Medium |

---

## H. Risk assessment

### H.1 Potential breaking changes

| Risk | Where | Mitigation |
|---|---|---|
| **Double-mounted stages** — merging the desktop/mobile trees would halve effects/subscriptions and change portal behavior | `Mithril.tsx:383-546` | Keep both trees in the redesign; propose a single-tree refactor separately (needs approval + its own testing) |
| **Portal slot unmounting** — the left panel starts collapsed and unmounts the slot; `WebnovelTrailerImageGenerator` style prompt & aspect controls live there; AnimeBgStudio controls never render (existing bug) | `Mithril.tsx:350-455`, `StageSidebarContext.tsx` | Don't change panel mount logic; restyle only |
| **Token fix** makes shadcn backgrounds appear where they were transparent | `globals.css:291-305` | Phase 1 visual check of Dialog/Toast/Input/Badge/Button outline |
| **Global hex replacement** hitting non-CSS colors (canvas, masks, SFX, SVG) | 100 files | Per-file migration, review each diff |
| **Landing monolith** — handlers, auth modal, pending-submit resume, sessionStorage hand-off share state with markup | `app/page.tsx` | Extract only presentational JSX; keep state & handlers in place; test W1/W2/W4 each step |
| **Job completion routing** — first-snapshot `pendingUpdates`, `variantJobMapRef`, provider-level subscriptions that write to Firestore | `jobQueue.ts`, stage hooks, `MithrilContext.tsx:1007-1033` | No conditional rendering/unmounting of stage subtrees (tabs, accordions, `AnimatePresence` exits) around job-owning components; hide with CSS instead |
| **Copy rules** — `mithril/no-raw-hangul` lint error; 2,262 typed keys; 26 `alert()` + native `confirm()` in Mithril | i18n, stages | All new copy via `translations.csv` → `i18n:generate`; replacing `alert`/`confirm` with dialogs is a behavior change (approval) |
| **`template.tsx` / route groups** re-mount or move segments | app router | Not used; shells are components |
| **Removing `framer-motion`** | 8 live files | Only after all imports migrate |
| **Login redirect / gate return URL** | `MithrilLoginPage`, `MithrilAuthGate` | Unchanged unless you approve |

### H.2 Tightly coupled components (restyle by class/token only)

`MithrilContext.tsx` (2,732), `BgSheetGenerator/index.tsx` (4,391), `WebnovelTrailer/index.tsx` (4,089), `WebnovelTrailerBgSheetGenerator/index.tsx` (3,764), `ImageGenerator/ImageGeneratorOrchestrator.tsx` (3,454), `useWebtoonComposer.ts` (3,528), `WebnovelTrailerImageGenerator/index.tsx` (2,669), `ImageGenerator/index.tsx` (2,645), `PropDesigner/index.tsx` (2,545), `NsfwImageGeneratorOrchestrator.tsx` (2,502), `CharacterSheetGenerator/index.tsx` (2,025), `StoryboardGenerator.tsx` (1,936), `IdConverter.tsx` (1,679), `StoryAdaptation/index.tsx` (1,444), `VideoGenerator/index.tsx` (1,171), `QuickstartChatBox.tsx` (1,057). `ImageGeneratorWrapper` / `NsfwImageGeneratorWrapper` / `VideoGeneratorWrapper` switch implementations on env flags — both variants must be restyled and tested.

### H.3 Missing / incomplete functionality (not to be faked)

Dashboard, project status, library, continue watching, drafts, settings page, Google sign-in, password reset, showcase data, notifications, billing/upgrade, real templates; PoC: `/mithril/video-edit`, Webtoon/Manga tabs in the chat box, adaptation *Revise* feedback, 4:3/3:4 ratios. Pre-existing bugs found (I won't fix silently — §I-5): homepage upload button no-op; V2V shows raw 0–1 progress as "%"; per-variant video job errors never shown; trailer visual-style choice lost on reload; timeline trims/reorders ignored by export; Simple-mode "Prop Designer" label on Character Sheet; "Moving Out" slogan; `/mithril/video` shows "Sign in" while gated; gates drop the return URL; `copyProject` / `deleteProject` skip trailer data; anime-bg stage-6 controls never render. Security (outside scope, flagging): project access control is client-side only (no `firestore.rules` in the repo); `/api/mithril/s3/copy-project`, `/api/mithril/s3/clear-project`, `/api/mithril/s3/image`, `/api/examples`, `/api/nano_banana`, `/api/video/{submit,status,zip}`, `/api/image-proxy` and `/api/generate_bg_sheet/generate-image` have no session check.

### H.4 Regression checklist (per phase)

Guest → Trailer popup → login modal → resume → quickstart → approval → both choices; register → pending; login errors (wrong password / pending / rejected); `/projects` tabs, view toggle, open in Simple & Expert, rename, copy (+ rollback), delete; new project for every category & variant; studio: every stage of each project type in both modes, `?stage=` deep links, Next-blocked reason, hubs, portal controls, mobile tree; job submit / progress / cancel / retry on each stage; merge → export → play / download / share; credits filters; admin user ops; EN/KO on every screen.

### H.5 Performance

N+1 thumbnail reads (bound with lazy loading / viewport-triggered fetch), 30 MB unoptimized style-pack PNGs (convert to WebP/AVIF), ~120 MB how-it-works video (poster + `preload="none"` until visible), key-art LCP, duplicate motion libraries, un-memoized `MithrilContext` value (avoid adding consumers that animate on every change), double-mounted stages.

---

## I. Decisions needed before Phase 2

1. **Brand color & logo** — switch the primary from steel blue `#619CD1` to the references' violet? Keep the current `MITHRIL` wordmark (`/mithril.png`) or do you have the new mark shown in the references?
2. **Features shown but not built** — hide them for now (recommended), or approve building any of: Google sign-in, password reset, persisted project status (Generating / Failed), playback "Continue Watching", notifications, billing/upgrade.
3. **New authenticated pages** — approve additive routes for Dashboard, Library and Settings (proposed `/mithril/home`, `/mithril/library`, `/mithril/settings`), and whether sign-in should land on the dashboard instead of `/projects`.
4. **Version control** — OK to `git init` this checkout as a baseline (or should I work in the real repository)? And can you provide env/credentials or should I set up the Firestore emulator (needs Java) for authenticated testing?
5. **Pre-existing bugs** — fix during the redesign (each is a small behavior change) or leave them strictly alone?
6. **Artwork** — do you have licensed key art / official example videos, or should Phase 2 use the existing marketing assets and placeholders?
7. **Landing intro modal** — keep opening the Trailer/Series chooser on every visit, or show it only in the hero?
8. **Dependencies** — approve consolidating on `motion` (later removing `framer-motion`), adding copy-in React Bits / Aceternity components (+ their small deps), and new fonts.
9. **Document language** — this plan is in English; want an Indonesian summary version as well?
