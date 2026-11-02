# Plan: Character reference format switch for A/B tests in Mithril

Source: intent/978-character-reference-format-untested/intent.md, spec.md
Issue: #978
Status: accepted
Date: 2026-10-28

## Context
The CEO and PD want to compare two ways of referring to characters, ID only and ID + appearance,
by running both in Mithril and comparing the frames and videos by eye. Prompt wording is fixed
per deploy today, and Copy loses Story Adaptation. The spec adds an admin-only per-project format
(`settings/pipeline.characterRefFormat`). Storyboard picks it once and stamps it; Direction
Analysis and video inherit the stamp. Copy brings Stage 35 along. The switch is temporary: a
separate removal issue follows the CEO's decision.

Requirement ids are the spec's (FR1–FR11, NFR1–NFR6). Delivery follows spec §10: children 1–5
here, one child at a time; child 6 (removal) is its own issue.

## Two departures from the spec (fix spec.md in the same commit as plan.md)
1. **How video gets the format (FR5).** The video job has `scene_index` / `clip_index` but no
   part index, so the backend can't find the clip's DA stamp cheaply. The browser already holds
   the clip's `directionAnalysis` when it submits, so it sends `characterRefFormat` with the
   submit request, following the `reference_ids` plumbing (#963). The backend validates it
   against the enum. Same rule as the spec (the format comes from the DA stamp), but it travels
   on the request.
2. **Mixed stamps in one DA job (FR4).** The format slot sits in DA's system prompt, which is one
   per job, not per clip. If the scenes a DA job reads carry different stamps (for example a
   scene regenerated through `storyboard/revise-scene`, which doesn't stamp), DA uses Default,
   logs a warning and stamps Default. The spec says "per clip when mixed"; that isn't possible
   without splitting DA jobs.

## Files that change

### Frontend
| File | Change | Req |
|---|---|---|
| `src/components/Mithril/services/firestore/projects.ts` | `copyProject` copies `storyAdaptation/data` + `parts` (approval kept); stamps `copiedFromProjectId` on root + copied parts | FR9 |
| `src/components/Mithril/services/firestore/storyAdaptation.ts` | `listAdaptationSceneCounts`, `listAdaptationDocSummaries` skip parts with `copiedFromProjectId` unless asked | FR10 |
| `scripts/adaptation-pairs-stats.ts` | skips copies; `--include-copies` flag | FR10 |
| `src/components/Mithril/services/firestore/types.ts` | `CharacterRefFormat` type; `PipelineSettings.characterRefFormat?`; `characterRefFormat?` on storyboard scene and `DirectionAnalysis` | FR1, FR8 |
| `src/components/Mithril/StoryAdaptation/CharRefFormatControl.tsx` (new) | admin-only selector + "made with" label + mismatch note | FR2, FR8 |
| `src/components/Mithril/StoryAdaptation/index.tsx` | renders the control next to the generate-storyboard button (`:1808`); passes `isAdmin`, part scenes, running state | FR2, FR8 |
| `src/components/Mithril/WebnovelTrailer/components/CharRefFormatBadge.tsx` (new) | per-clip "made with" chip, admin only (pattern: `HardSceneBadge.tsx`) | FR8 |
| `src/components/Mithril/WebnovelTrailer/index.tsx` | renders the chip; adds `characterRefFormat` from the clip's DA to the video submit body (next to `referenceIds`, `:3002`) | FR5, FR8 |
| `src/components/Mithril/VideoGenerator/useVideoOrchestrator.ts` | `characterRefFormat?` on the submit params | FR5 |
| `src/app/api/video/orchestrator/submit/route.ts`, `submit-batch/route.ts` | forward `character_ref_format` | FR5 |
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | 7 keys (spec §5.5), ko first | NFR5 |

### Backend
| File | Change | Req |
|---|---|---|
| `app/models/job.py` | `CharacterRefFormat` enum; `character_ref_format: CharacterRefFormat \| None` on `JobSubmitRequest` + `JobDocument` | FR1, FR5 |
| `app/services/firestore.py` | `get_character_ref_format(project_id)` shaped like `get_work_genre` (`:2447`); `create_job` maps the new field | FR1, FR5 |
| `app/prompts/common_rules.py` | `CHARACTER_REF_FORMAT_SLOTS` (spec §5.4) + `CHARACTER_REF_FORMAT_HASH_EXTRA`; helper `character_slot_for(stage, fmt)` | FR6, NFR2, NFR3 |
| `app/prompts/storyboard.py`, `storyboard_derive.py` | builders take `character_ref_format`, pass the slot into `render_common_rules`; `_hash_extra` + version bumps (free-form v10→v11, trailer v6→v7, slot v5→v6, derive +1) | FR6, NFR3 |
| `app/prompts/direction_analysis.py` | `_video_master_system_prompt(common_rules, fmt)`; `ROSTER_RULE_TEXT_COMMON_ID_ONLY` sibling; DA video v6→v7 | FR6, NFR3 |
| `app/workers/handlers/storyboard_generation.py` | read format once beside each `common_rules` read (`:1120`, `:1934`, `:2201`, `:2378`); stamp scene dicts before `save_storyboard` / `save_storyboard_part`; meta fields | FR3, FR11 |
| `app/workers/handlers/direction_analysis_generation.py` | format from the scene stamps (Default + warning when mixed); stamp the `directionAnalysis` dict before `update_clip_direction_analysis`; meta fields | FR4, FR11 |
| `app/core/reference_binding.py` | `resolve_placeholders(..., subject_noun=None)` | FR5, FR7 |
| `app/workers/handlers/video_generation.py` | pass `"the character"` when `job.character_ref_format == id_only` (`:518`) | FR5 |
| `prompts.lock.json` | 5 relocked entries | NFR3 |
| `guides/prompt-management.md` | dated #978 exception under `:169` (approved 2026-10-28) | spec C2 |

Tests listed under Proof.

## Order of work

**Child 1: copy (frontend)**
1. `copyProject` copies Stage 35 and stamps `copiedFromProjectId` (FR9). Done when: copy unit
   test passes; `npx tsc --noEmit` clean.
2. Audits and `pairs:stats` skip copies (FR10). Done when: unit tests pass; `npm run pairs:stats`
   on sandbox prints the same case count before and after copying a reviewed project.
3. Manual check on sandbox: copy a project with an approved part; storyboard generation is enabled
   on the copy. Done when: the copy's Stage 35 shows the source's parts as approved.

**Child 2: format value, Storyboard (backend)**
4. Enum, `get_character_ref_format`, slot texts + hash extra in `common_rules.py`; no caller yet
   (FR1, FR6). Done when: `pytest tests/test_common_rules*.py` green; golden tests unchanged.
5. Storyboard + derive builders take the format; version bumps; relock (FR6, FR7, NFR3). Done when:
   render tests per format pass; golden tests (no format) pass; `python -m scripts.prompts lock`
   then the lock guard is clean.
6. Storyboard handler reads, stamps and records meta (FR3, FR11). Done when: handler tests pass.
7. Guide exception note. Done when: `guides/prompt-management.md` carries the dated note.

**Child 3: DA, binder, video (backend first, then the frontend submit field)**
8. DA prompt takes the format; roster sibling; version bump; relock (FR6, NFR3). Done when: render
   + golden tests pass; lock guard clean.
9. DA handler inherits from scene stamps, Default on mixed, stamps output (FR4, FR11). Done when:
   handler tests incl. the mixed case pass; `test_storyboard_da_chain_956.py` still green.
10. Binder `subject_noun` (FR5, FR7). Done when: `test_reference_binding.py` unchanged cases green
    plus the new ID-only cases.
11. `character_ref_format` on submit request + job doc; video handler passes the noun (FR5). Done
    when: model + handler tests pass. Deploy backend to sandbox.
12. Frontend: submit body carries the clip's DA stamp (both submit routes) (FR5). Done when: route
    test asserts the forwarded field; `tsc` clean.

**Child 4: admin UI (frontend)**
13. Translation keys, ko then en; `npm run i18n:generate` (NFR5). Done when: `i18n:check` and
    `i18n:generate -- --check` pass.
14. `CharRefFormatControl` in Story Adaptation (FR2, FR8). Done when: component tests (hidden for
    non-admin, saves/clears via `savePipelineSettings`, disabled while generating, "made with",
    mismatch note) pass.
15. `CharRefFormatBadge` in video-gen (FR8). Done when: component test passes; `npm run lint` exits 0.

**Child 5: sandbox check (no paid probe without your go-ahead)**
16. Gate ON in sandbox (#977). One project, copy twice, set ID only / ID + appearance, regenerate
    storyboard (DA auto-chains), generate frames + video for a few two-character clips. Done when:
    scene docs, `directionAnalysis` and video jobs carry the right stamp; Storyboard `imagePrompt*`
    and the resolved video prompt match each format by reading the docs; a Default project is
    unchanged.

## Risks
| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: steps 5 and 8, five live prompt templates bumped and relocked.** | Storyboard and DA run on every text-to-video project. A wrong default path changes prod wording. | Golden tests pin the no-format path byte for byte (FR7); prod gets the deploy with nobody using the switch. |
| Format mixes inside a project | The whole point is a clean comparison | Format chosen once at Storyboard; DA and video inherit stamps; mixed → Default + warning. |
| Contract change on video submit | Frontend sending a field an old backend doesn't know | Backend deploys first (step 11 before 12); field optional. |
| Admin-only only in the UI | Firestore rules aren't in the repo | Allowlist enum; value never in prompt text (spec C1). |
| Copy now copies more for every user | Larger copies, approval carried | Same helpers as other stages; approval decision confirmed (Q4). |
| Big files (`WebnovelTrailer/index.tsx`, `StoryAdaptation/index.tsx`) | Hard to review | New UI lives in its own small components; the big files only render them. |

## Rejected alternatives
- **Backend reads the live setting in every stage**: a change mid-run would mix formats.
- **Backend looks up the clip's DA stamp at video submit**: the job has no part index; the browser
  already has the DA.
- **Per-clip format inside one DA job**: the slot sits in the job-wide system prompt.
- **Admin-checked backend route for writing the setting**: a new route for a temporary feature.
- **Deploy-wide flag**: loses the side-by-side, the problem the intent starts from.

## Proof
- FR1: `tests/test_character_ref_format.py` (new): firestore read cases.
- FR2, FR8: `StoryAdaptation/CharRefFormatControl.test.tsx`, `WebnovelTrailer/components/CharRefFormatBadge.test.tsx` (new).
- FR3, FR11: `tests/test_storyboard_char_ref_format.py` (new).
- FR4: `tests/test_direction_analysis_char_ref_format.py` (new), mixed case included.
- FR5: `tests/test_reference_binding.py` (extended), `tests/test_video_char_ref_format.py` (new), submit route test.
- FR6: `tests/test_common_rules_render.py` (extended per format × stage).
- FR7: `tests/test_common_rules_golden.py` unchanged and green; #963 binder fixtures unchanged.
- FR9: `services/firestore/projects.copy.test.ts` (new).
- FR10: `services/firestore/storyAdaptation.copies.test.ts` (new); `pairs:stats` count unchanged on sandbox.
- NFR3: backend lock guard. NFR5: `i18n:check`, `i18n:generate -- --check`, `npm run lint` exit 0.
- End to end: step 16 on sandbox. No measured baseline; the result of the comparison is the CEO's call.

## Out of scope
Judging results, blind setup, a compare screen, rollout of the winner and removal of the switch
(separate issue), the common rules themselves (#977), on-screen text (#973), and image-to-video
project types.
