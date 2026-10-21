# Plan: Scene images use the right references and follow their image prompt

Source: intent/967-scene-images-miss-sheets-and-scene/intent.md, spec.md
Issue: #967
Status: accepted
Date: 2026-10-20

## Context

User report: scene frames (stage key `image-gen`) don't seem to use their character sheet, and the
images don't match their storyboard image prompt. Cause, verified in code:
- Sheets are matched from prompt text only, so plain names get no sheet.
- Labels don't use the prompt's token.
- Up to 4 earlier frames are sent under "draw exactly as shown".
- More than 10 references fails the job.
- A failed reference download is skipped silently.
- The card shows none of this.

The spec measures first, then adds one shared reference builder (clip roster first, cap, roles),
role-aware prompt text, a read-only reference strip on the card, and a paid A/B on earlier frames.
Everything is gated, default OFF.

Requirement IDs below are the spec's: FR1–FR8, NFR1–NFR6.

## Files that change

### Backend (`mithril-backend/`)
| File | Change | Req |
|---|---|---|
| `scripts/audit_frame_references.py` (new) | Read-only audit. CLI shape copied from `scripts/audit_adaptation_order.py` (`--days`, `--project-id`, `--env-file`, `--csv`). Roster via `app/core/reference_binding.py:clip_roster` | FR1, FR2 baseline |
| `tests/test_audit_frame_references.py` (new) | Classification logic on fixture docs | FR1, FR2 |
| `app/models/job.py` | `reference_roles: list[str] = []` on the image request (line ~208); length + allowlist validator; `reference_loaded` on the job doc model | FR3, FR6 |
| `app/services/firestore.py` | Persist `reference_roles` at create (~line 310); add `set_reference_loaded(job_id, list[bool])` | FR3, FR6 |
| `app/workers/handlers/image_generation.py` | `_stage_prepare` records per-index fetch success and writes `reference_loaded`; passes roles to the request | FR6 |
| `app/providers/image/base.py` | `ImageGenerateRequest.reference_roles: list[str] = []` | FR5 |
| `app/prompts/image.py` | New `ACTIVE_IMAGE_REFERENCE_ROLES_PROMPT` (`id="image_reference_roles"`, `version="v1"`): header, per-role intro, closing line | FR5, NFR4 |
| `app/prompts/registry.py` | Register the new template | FR5 |
| `prompts.lock.json` | `python -m scripts.prompts lock` | FR5 |
| `app/providers/image/gemini.py` | New branch before `named_references` (line ~233): roles non-empty **and** gate ON → role template; every other path unchanged | FR5, NFR1 |
| `app/config.py` | `image_reference_roles_enabled: bool = False` (same pattern as `lighting_panel_fix_enabled`, line 162) | NFR1 |
| `tests/test_image_reference_roles.py` (new) | Validator; gate OFF gives byte-identical `parts`; gate ON gives role lines in order; label sanitizing; added-text length ≤ 300 | FR3, FR5, NFR1, NFR4 |
| `tests/test_image_generation_references.py` (new) | `reference_loaded` written when one download raises | FR6 |
| `scripts/probe_frame_reference_ab.py` (new) | A/B arms A–D, judge, per-arm S3 keys | FR4 default |

### Frontend (`src/`)
| File | Change | Req |
|---|---|---|
| `components/Mithril/shared/frameReferences.ts` (new) | `buildFrameReferences()`, pure. Reuses `selectReferenceSheets` (`shared/referenceSelection.ts`), `matchSheetsForPrompt` / `missingCharacterSheets` (`shared/sheetMatching.ts`), `humanizeIdTokens` (`shared/displayName.ts`) | FR1–FR4, FR7 |
| `components/Mithril/shared/frameReferences.test.ts` (new) | Spec §9 unit cases | FR1–FR4 |
| `components/Mithril/shared/frameReferenceFlags.ts` (new) | Reads `NEXT_PUBLIC_USE_FRAME_REFERENCE_BUILDER` and `NEXT_PUBLIC_IMAGE_PRIOR_FRAME_POLICY` (default `legacy`) | NFR1 |
| `components/Mithril/ImageGenerator/types.ts`, `WebnovelTrailerImageGenerator/types.ts`, `NsfwImageGenerator/types.ts` | `clipUid?: string`; `references?: FrameReferenceSnapshot[]` | FR1, FR6 |
| `components/Mithril/services/firestore/imageGen.ts` | `SaveImageGenFrameInput` gains `clipUid?` and `references?`; load maps them; missing means an older doc | FR6, NFR3 |
| `components/Mithril/services/firestore/jobQueue.ts` | `JobQueueDocument` gains `reference_labels?`, `reference_roles?`, `reference_loaded?`; `FrameUpdate` + `mapImageJobToFrameUpdate` (line 563) carry `references` | FR6 |
| `components/Mithril/ImageGenerator/useImageOrchestrator.ts` (+ NSFW twin) | `SubmitImageJobParams.referenceRoles?` | FR3 |
| `app/api/image/orchestrator/submit/route.ts` | Forward `referenceRoles` → `reference_roles` (line ~71) | FR3 |
| `test/routes/image-orchestrator-submit.test.ts` | Roles forwarded; absent roles send `[]` | FR3 |
| `components/Mithril/ImageGenerator/ImageGeneratorOrchestrator.tsx` | Fill `clipUid` in `loadFramesFromStoryboard`; with the gate ON, `collectReferenceUrls` → `buildFrameReferences`; `saveCompletedFrame` persists `references` | FR1–FR4, FR6 |
| `ImageGenerator/index.tsx`, `WebnovelTrailerImageGenerator/{ImageGeneratorOrchestrator,index}.tsx`, `NsfwImageGenerator/NsfwImageGeneratorOrchestrator.tsx` | Same swap. Non-orchestrator files also load `getStoryAdaptations` the way the orchestrator does (line ~696) | FR8 |
| `components/Mithril/shared/FrameReferenceStrip.tsx` (new) + `.test.tsx` | Read-only strip: thumbnails, role, name, not-loaded state, missing-sheet warning, `ImageModal` on click, a11y | FR6, FR7, NFR5 |
| `ImageGenerator/FrameCard.tsx` (+ trailer / NSFW cards) | Mount the strip under the Story box (line ~474) | FR6 |
| `ImageGenerator/FrameCard.test.tsx` | Strip present; old frame with no `references` renders | FR6, NFR3 |
| `public/translations.csv` + `src/lib/i18n/translations.generated.ts` | 7 keys from spec §5.4, ko + en | NFR5 |

## Order of work

Child issues are opened one at a time. Each step leaves the tree green; run `npx tsc --noEmit`
after every frontend step.

**Child 1: audit (no model cost)**
1. Audit script + tests (FR1, FR2 baseline). Done when: pytest passes, and a sandbox run
   (`--env-file sandbox/.env --days 30 --csv`) prints the missing-sheet rate split by
   `plain_name` / `token_variant_miss` / `no_roster_join`, p50/p95 references per job, earlier-frame
   share, and jobs over 10.
2. Prod read-only run, **with user go-ahead**. Post numbers on #967. Done when: comment posted.
   **Decision point:** under 2% missing and 0 over 10 means drop step 6's roster work and keep
   roles + card (spec §5.1).

**Child 2: backend contract + role prompt (gate OFF)**
3. `reference_roles` field, validator, persist, `JobQueueDocument` types (FR3). Done when:
   validator tests pass; an old request with no roles is still accepted.
4. `reference_loaded` in `_stage_prepare` (FR6). Done when: handler test shows `[True, False, True]`
   when the 2nd download raises; the job still completes.
5. Role template in `app/prompts/image.py`, registry, lock, `gemini.py` branch, config gate
   (FR5, NFR1, NFR4). Done when: byte-identical test passes with the gate OFF;
   `pytest tests/test_prompt_lockfile.py tests/test_prompt_version_guard.py` is green; deployed to
   sandbox backend.

**Child 3: shared builder (gate OFF)**
6. `frameReferences.ts` + tests: pure, no callers yet (FR1–FR4). Done when: vitest passes.
7. `clipUid` on frame types + `imageGen.ts` persist/load (FR1, NFR3). Done when: tsc passes; an old
   frame doc loads with `clipUid` undefined.
8. Swap the 5 collectors behind `NEXT_PUBLIC_USE_FRAME_REFERENCE_BUILDER`; send `referenceRoles`;
   proxy forwards them (FR3, FR8). Done when:
   - route contract test passes
   - with the flag OFF, the submit payload equals today's (snapshot test on the orchestrator collector)
   - with the flag ON in sandbox, one frame per component submits and the job doc shows roles

**Child 4: card strip (read-only; may ship ON, it only reads)**
9. `FrameUpdate.references` + `saveCompletedFrame` snapshot (FR6). Done when: after a sandbox
   reload, the strip still shows references on a completed frame.
10. `FrameReferenceStrip` + i18n keys + mount on 3 cards (FR6, FR7, NFR5). Done when:
    `FrameCard.test.tsx` and strip tests pass; `npm run i18n:check`,
    `npm run i18n:generate -- --check` and `npm run lint` (incl. `mithril/no-raw-hangul`) pass.

**Child 5: A/B (paid; needs budget approval and a chosen sandbox project)**
SKIPPED (2026-10-20): est. ~$26 (ceiling $35) was too much. Consequence: no measured basis to
flip the roles prompt or change the earlier-frame default. Child 6 ships the builder only
(`legacy` earlier frames, roles OFF); `identity_only` is a reactive switch. Probe stays
unwritten; revisit if carried-forward errors show up or the roles prompt is wanted.
11. Probe arms A–D, 20 frames × 2 seeds, judge on identity / prompt match / carried-forward error,
    decision rule pre-registered in spec §5.5 (FR4). Done when: results posted on #967 and the
    default policy is chosen.

**Child 6: default ON**
IN PROGRESS: `NEXT_PUBLIC_USE_FRAME_REFERENCE_BUILDER=true` on sandbox as of 2026-10-21 (roles OFF,
policy `legacy`). Sandbox re-audit due 2026-11-04 (`--days 14`); prod flip only after it passes.
12. Flip the gates per the A/B: backend `IMAGE_REFERENCE_ROLES_ENABLED` first, then the frontend
    flags. Done when: sandbox, then prod, re-audit (step 1 script) two weeks later shows 0 missing
    on new jobs, 0 over 10, and no rise in Gemini 400s in `error_message` (NFR4 watch).
13. Follow-up release: delete the old collectors + `labelReferenceUrls` callers + the gate.

## Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: step 8, swapping 5 collectors on the live image stage** | Every scene frame goes through it; NSFW and trailer change behavior too | Gate OFF by default; payload snapshot test with the flag OFF; enable per environment; NSFW owner sign-off in sandbox |
| `clipUid` join misses after an adaptation regenerate | Could bind the wrong clip's characters | Mismatch → `clip = null` → prompt text decides (same rule as #964, `WebnovelTrailer/index.tsx:2945`) |
| Role text pushes the request over the Gemini 400 threshold | Image jobs fail | NFR4 test ≤ 300 chars; watch `error_message` for a week; drop the closing line first |
| Gate-OFF path not truly identical | Silent prompt change on a live stage without a version bump | Byte-identical `parts` test in step 5 |
| Job docs removed by `/admin` cleanup | Strip goes empty on old frames | Snapshot `references` onto the frame doc at completion (step 9) |
| Labels carry user-written names into the model | Prompt-injection surface | Sanitize (strip newlines/control chars, 80 chars) on both sides; the role, never the label, picks the instruction; unknown roles rejected |
| Firestore rules not in repo | Can't verify job-doc read scope | No new read paths; ask the Firebase owner before child 4 ships |
| A/B budget unpriced | Paid run with no approval | Child 5 blocked until the budget is approved |

## Departures from spec.md (update spec in the same commit)

- The role template lives in the existing `app/prompts/image.py`, not a new `image_references.py`.
  Same domain, one module, matches how `ACTIVE_IMAGE_PROMPT` sits there.
- Child 2: the role allowlist, label sanitiser and validator live in `app/models/reference_roles.py`
  (pure), not inline in `models/job.py`. `app/core/` can't hold it: its `__init__` imports the state
  machine, which imports `models.job`. No new `set_reference_loaded` method: `update_job` already
  takes arbitrary fields.
- Child 2: the role template writes the legend once (sheet / background / earlier frame = identity
  only) and tags each reference `Reference n — label (role):`, instead of one long intro per role.
  Spec §5.3's table cannot meet NFR4 (about 280 characters for 10 references); the legend keeps fixed
  text under 300 characters (tested) and per-reference overhead to the label plus a role word.
- Child 3 step 8: `ImageGenerator/index.tsx` and `WebnovelTrailerImageGenerator/index.tsx` (legacy direct-API
  paths) are NOT swapped. They send compressed base64 references straight to the API, with no job queue
  or backend roles, and local uploads there often have no URL. Needs its own issue; FR8 is met for the
  three orchestrator paths only. Production runs the orchestrator path.
- Child 3 step 8: no payload snapshot test on the component collectors (they live inside 2,500-line
  components). Gate-OFF is covered by review: the OFF path is the old code, except that the NSFW
  background lookup became a shared helper with the same logic. Pure parts are tested instead
  (`frameReferences`, `collectFrameReferences`, `resolveFrameBackgroundRef`, route contract, gate parsing).
- Child 4: the snapshot (`FrameReferenceSnapshot`: url, label, optional role, optional loaded) is built by
  `snapshotJobReferences` in `jobQueue.ts` and rides on `FrameUpdate.references`. It is saved on completion and
  restored by one by-id merge before the active-jobs fetch, not in each of the four merge branches.
  `undefined` means a frame from before this (no strip); `[]` means the job sent nothing ("none" line).
- Child 4: the strip has no show/hide label; the header ("References (n)") is the toggle, so the 7 spec keys
  suffice. Role copy: `upload` and `master` read "Character sheet", `ref_frame` reads "Earlier frame".
- Child 4: the missing-sheet list comes from `missingSheetsForFrame` (prompt tokens plus clip roster, local
  uploads count, a removed one blocks the PropDesigner sheet) and is passed to the card as `missingSheets`.
  NSFW has no roster, so its warning covers prompt tokens only. The trailer roster loads only with the
  builder flag on, so with it off the trailer warning is prompt-only too.
- The card reads references from a snapshot on the frame doc, filled from the job update, rather
  than from the job doc only. Job docs can be cleaned up; frame docs persist.

## Rejected alternatives

- **Backend chooses references** (send roster + sheets, backend picks): would duplicate PropDesigner
  and local-asset logic in Python, and `isRemoved` / local replacement is frontend state. Lost on scope.
- **Raise the backend cap instead of capping the client:** Gemini's limit is the real ceiling, and
  more images dilute the prompt (the problem being fixed).
- **Rewrite the legacy NAMED/PROP wording in place:** changes every `gemini_image_provider` caller's
  prompt; separate issue (spec C3).
- **Read the card strip only from the job doc:** lost to cleanup (see Risks).
- **Decide the earlier-frame policy by opinion now:** spec C4. A/B decides; `identity_only` is the
  fallback if the user keeps earlier frames regardless.

## Proof

- FR1: `frameReferences.test.ts` (plain-name prompt + roster gets the sheet); re-audit missing rate = 0 on new jobs.
- FR2: `frameReferences.test.ts` (cap, priority); re-audit over-10 = 0, no `Too many reference images` errors.
- FR3: `frameReferences.test.ts` (roles + token labels); `image-orchestrator-submit.test.ts`; `test_image_reference_roles.py` validator.
- FR4: `frameReferences.test.ts` per policy; A/B result on #967.
- FR5: `test_image_reference_roles.py` (role lines, order); prompt lockfile + version guard.
- FR6: `FrameReferenceStrip.test.tsx`, `FrameCard.test.tsx`, `test_image_generation_references.py`; sandbox reload check.
- FR7: `FrameReferenceStrip.test.tsx` missing-sheet case.
- FR8: grep shows no `collectSuccessfulCharacterFrameRefs` / `matchSheetsForPrompt(promptText` left in the 5 components once the gate is removed (step 13); sandbox check of each component in step 8.
- NFR1: byte-identical test (backend); payload snapshot with the flag OFF (frontend).
- NFR2: no new provider calls in the diff (review).
- NFR3: old frame doc / old job doc tests in `imageGen` and `FrameCard`.
- NFR4: length test ≤ 300 chars; 400-rate watch after the flip.
- NFR5: `npm run i18n:check`, `npm run i18n:generate -- --check`, `npm run lint`.
- NFR6: no new fetch path (review); the A/B script uses `download_image`.
- All steps: `npm run lint`, `npm test`, `npx tsc --noEmit`, backend `pytest`.
- Baseline: step 1 audit (none exists today). Thresholds: missing sheet 0 on new jobs, over-10 = 0; A/B decision rule per spec §5.5.

Verified on: steps 1, 3–11 on sandbox; step 2 prod read-only; step 12 sandbox then prod.

## Out of scope

From the intent: sheet quality, video reference binding (#962), storyboard prompt quality, editing
references by hand. Also deferred: migrating the legacy reference wording into the lockfile (spec
C3), deleting old collectors (step 13, a later release).
