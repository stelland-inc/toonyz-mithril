# Plan: Seedream draws by default, Nano Banana is a choice in the app

Issue: #1200
Status: draft
Date: 2026-12-28

Part 1 adds the Seedream engine and is tried on sandbox. Part 2 adds the picker. Work is committed on `sandbox`.

## Decisions

| | Decision |
|---|---|
| D1 | Model: `seedream-4-5-251128`. 5.5 (`dola-seedream-5-5-261028`) is a choice in the picker beside 4.5, never a default (owner, 2026-12-30). It takes 10 input pictures and bills them: $0.02 + $0.008 each. |
| D2 | Seedream draws all seven routed picture tasks (`IMAGE_TASKS`). |
| D3 | Alternative: Nano Banana Pro (`gemini-3-pro-image`), picked in the app, one choice per project. GPT Image 2.6 (`gpt-image-2.6-sunburst`) is offered too where the server has `OPENAI_API_KEY` (owner, 2026-12-29). The picker is on the Sheets step and the Storyboard step; both set the same choice. |
| D4 | No automatic fallback. A failed draw offers a switch, and the person decides. |
| D5 | Order: `<TASK>_PROVIDER` / `<TASK>_MODEL` > the project's choice > `IMAGE_DRAW_PROVIDER` > `AI_DEFAULT_PROVIDER` > auto. Seedream is the default where `IMAGE_DRAW_PROVIDER=seedream` is set. Auto never picks it. Text and vision tasks do not change. |
| D6 | Request 2560x1440, 1440x2560 or 1920x1920 (4.5 needs at least 3,686,400 pixels). Shrink and crop to today's size, save as PNG. |
| D7 | Adult projects, a user's own Gemini key, jobs from outside the text-to-video flow, and tools that call Gemini directly stay on Gemini. |
| D8 | Places on the Sheets page follow D3 like every other picture (owner, 2026-12-28). They run as a background job since #1161 (`source: "rc3"`, task `location_image`), which already falls to Nano Banana Pro. The older place tools that call `generate_bg_sheet/generate-image` keep `z-image-turbo`. |

D5 means that Seedream is turned on by setting, on each server, backend and frontend. `ARK_API_KEY` only gives access:
Seedance video already uses it, so its presence must not change which model draws pictures. A new server draws with
Seedream only once the setting is added.

## What the probe showed

`mithril-backend/scripts/probe_seedream_draw.py`, one sandbox keyframe, 5 references, 2026-12-28:

- 1376x768 was refused (400, size too small). 2560x1440 worked: 41 s, JPEG, usage `output_tokens: 14400`.
- Both characters matched their sheets. The framing was too wide, as in the Nano Banana original.
- List price $0.04. The bill has not been checked.
- Error shapes seen: `InvalidParameter` (400), `ModelNotOpen` (404, model not activated on the account).

## Part 1: Seedream engine

| File | Change |
|------|--------|
| `mithril-backend/app/core/image_models.py`, `src/lib/ai/imageModels.ts` | `SEEDREAM_IMAGE_MODEL` |
| `mithril-backend/app/config.py`, `.env.example`, `.env.sandbox.example` | `seedream` as an `IMAGE_DRAW_PROVIDER` value (`ark_api_key` already exists) |
| `mithril-backend/app/core/model_routing.py` | `seedream` in `IMAGE_PROVIDERS`, `_family`, the default model (D5); auto unchanged |
| `mithril-backend/app/providers/image/seedream.py` (new) | the provider; reuses `layout()` from `openai.py`; resize (D6) |
| `mithril-backend/app/providers/image/openai.py` | `draw_provider`, `draw_provider_id`: pick by the route's provider, not "OpenAI or not" |
| `mithril-backend/app/core/rate_limiter.py` | `seedream_image` limit |
| `mithril-backend/app/services/credits.py`, `cost_ledger.py`, `app/api/routes/credits.py` | $0.04 per picture, a price version, `seedream` as a known provider id |
| `mithril-backend/app/core/credit_limit.py`, `app/services/picture_price.py`, `app/api/rc3_spend.py`, `rc3_places.py` | estimates by provider instead of an `openai` yes/no |
| `bg_generation.py`, `image_generation.py`, `prop_design_sheet_generation.py` | key checks and branches that test for `"openai"` |
| `src/lib/ai/routing.ts`, `imageRouter.ts`, `seedreamImage.ts` (new) | the same provider and order; reuses `layoutRequest`; `sharp` for the resize |
| `src/components/Mithril/Rc3Script/hooks/useRc3Sheets.ts` | provenance names the model that drew (today: OpenAI, else Gemini) |

1. **Provider.** One attempt. Attempts, usage and model go to `IMAGE_USAGE` / `IMAGE_MODEL_USED`, as for OpenAI. A
   content block raises `ContentPolicyBlockedError`; quota and inactive-model errors are never retried as rate limits.
   Look up the reference limit, input charges, rate limits and content-block codes in the BytePlus docs first.
   Done when: mocked tests cover the request, the size for each ratio, the PNG result and each error.
2. **Routing.** Add D5 without the project's choice, on both sides.
   Done when: tests on both sides give the same provider for the same settings, `ARK_API_KEY` alone changes no route, and text and
   vision routes are unchanged.
3. **Costs.** Price by picture, not by token.
   Done when: a Seedream draw books $0.04 as `seedream`, and the estimate and spend check use its price.
4. **Checks.** Backend `pytest`; frontend lint, `npx tsc --noEmit` and tests.
   Done when: green, apart from failures that also fail without the change.
5. **Sandbox check (paid, about $0.40; ask before running).** About 10 pictures: close-ups, three or more characters,
   on-screen items, a character sheet, a place and a prop. Compare likeness, framing, style and the bill.
   Done when: the owner accepts Seedream as the default, or names the picture types that should stay on another model.

## Part 2: Picker

| File | Change |
|------|--------|
| `src/components/Mithril/services/firestore/types.ts` | `imageModel?: 'seedream' \| 'nano_banana'` in `settings/pipeline`, beside `rc3ArtStyle` (#1156) |
| `mithril-backend/app/services/firestore.py` | read it, as `get_rc3_art_style` does |
| `model_routing.py` and every `draw_provider` caller; `picture_price.py` | take the project's choice (D5) |
| `src/lib/ai/routing.ts`, `imageRouter.ts`, the picture routes and their callers | the same |
| `mithril-backend/app/workers/handlers/bg_generation.py` | the Sheets page's place job uses the project's choice (D8) |
| `Rc3Script/steps/Rc3SheetsStep.tsx`, `useRc3Step.ts`, a new field beside `ArtStyleField` | the picker |
| `StoryboardSection.tsx` | "Image settings" shows the model |
| translations | Korean and English |

6. **Save and read the choice.** The server reads it from the project when the job runs, so automatic redraws follow it.
   An unknown value counts as no choice.
   Done when: every `draw_provider` caller with a project passes the choice, and a test covers each picture task.
7. **Page routes.** A route with a project uses its choice, after its existing access check. A tool without a project
   uses the server default.
   Done when: on the Sheets page, a project on Seedream draws places with Seedream and one on Nano Banana draws them with
   `gemini-3-pro-image`, each with the home picture and booked under the model that drew.
8. **Picker.** "Image model": Seedream 4.5, Nano Banana Pro, GPT Image 2.6, with the server's default shown until the person picks. Note: only new pictures change, and mixing models
   can change the style. A server without `ARK_API_KEY` does not offer Seedream. Adult projects: locked, with the reason.
   Done when: the choice survives a reload, and the estimates on screen follow it.
9. **Failed draw.** The error offers "Switch to Nano Banana", which saves the choice. The person then draws again.
   Done when: a test shows that a failed draw starts no second draw.
10. **Checks and sandbox.** As step 4, then one project on each model on sandbox (paid; ask first).

## Rollout

1. Sandbox: set `ARK_API_KEY` and `IMAGE_DRAW_PROVIDER=seedream`, on the backend and the frontend.
2. Production: only after step 5 is accepted. Activate the model on the account that production uses, then set the same
   two settings on both sides.
3. To go back: `IMAGE_DRAW_PROVIDER=gemini` (or `openai`). Projects that picked a model keep their choice. To move those
   off Seedream too, set `<TASK>_PROVIDER=gemini` for each picture task, which outranks the choice (D5). Keep
   `ARK_API_KEY`: video needs it.

## Risks

| Risk | Mitigation |
|------|------------|
| **Riskiest: a draw point misses the project's choice** and draws with the other model | Step 6: a test per picture task; the picture's record names the model that drew it |
| Seedream is worse on some picture types: the probe covered one keyframe | Step 5; D5 lets a server keep one task on another model |
| Seedream is booked as Gemini, because code asks "is it OpenAI?" | Step 3 replaces those checks |
| The setting is missing on one side, so some pictures come from another model | Rollout sets it on both; the picture's record names the model |
| The larger picture is slower to draw and heavier to handle | Shrink before upload; compare times in step 5 |

## Open questions

- Is Seedream good enough to be the production default? (step 5)
- Adult projects (step 8): answered. No adult project type maps to RC3 (`toRc3ProjectType`), so the picker, on the
  RC3 Sheets page, never shows for one and no lock was built.

## Rejected alternatives

- **`z-image-turbo` as the fallback for places on the Sheets page:** #1161 removed it there. It would have to be added to
  the job, and the old route does not send it the home picture.
- **A model dropdown on each draw:** mixes styles within an episode, and automatic redraws have nobody to ask.
- **Automatic fallback to Nano Banana:** a failed call may already be billed, and the style would change unannounced.
- **A server setting only:** changing it needs a developer, and it changes every project at once.
