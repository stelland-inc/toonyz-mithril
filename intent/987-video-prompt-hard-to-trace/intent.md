# Intent: The video prompt Seedance receives cannot be traced from one place

- **Author:** Rafi Ramadhan
- **Issue:** #987
- **Type:** improvement
- **Status:** accepted
- **Date:** 2026-10-30

## Problem
When a render looks wrong, a dev cannot answer "what text did the provider get, and where did
each line come from?" without reading code in both languages and replaying the steps by hand.
The text is assembled in four places:

1. Direction Analysis Layer 2 (`direction_analysis_video` v7) emits fields per clip.
2. The backend assembles them (`core/direction_analysis.py`, `core/direction_beats.py`) and writes
   `videoPrompt` / `videoPromptA-D` onto the storyboard clip.
3. The trailer stage ignores those fields: frames built from the storyboard never copy them
   (`WebnovelTrailer/utils/storyboardImport.ts:116`, #959). It re-assembles the prompt from
   `directionAnalysis` with the TS twin (`assembleSeedancePrompt.ts`), unless the director edited it.
   At submit it then prepends the visual style line and movement tokens (`WebnovelTrailer/index.tsx:2926-2942`).
4. The worker swaps `{C_ID}` for `from Image N` (`core/reference_binding.py`). The job doc keeps
   the client text as `prompt` (`services/firestore.py:244`) and adds `resolved_prompt` only when
   that swap changed it, and Seedance sends that text as-is (`providers/seedance.py:104`). So the
   final text can already be recovered as `resolved_prompt` or else `prompt`. What cannot be
   recovered is where it came from: which format, which DA run and prompt version, or a manual
   edit or CSV import.

On top of that, three prompt formats coexist: beat (#923), legacy Action/Camera or Dynamic
Description, and multi-shot. The two legacy assemblers disagree. Python has `Avoid:` and conditional
`Lighting:` but no Setting/Style; TS has `Setting:` and `Style & Mood:` but no Avoid/Lighting. So the
backend-written prompt and the one actually sent can differ, and nothing on the job says which
path produced the text.

## Proposed outcome
- For any video job, one Firestore read gives the exact final text the provider received, whatever
  path produced it (DA, manual edit, CSV import).
- From that job a dev can see where the text came from: the DA fields and prompt version, or
  "manual edit" / "CSV".
- One assembler defines the DA-to-prompt shape for every format. No second copy can drift from it.
- All three formats stay (beat, legacy, multi-shot). Removing legacy was considered and deferred
  (originator, 2026-10-30): today it is the fallback when the model omits beats (`beats` is optional
  in `VIDEO_DIRECTION_SCHEMA`) and the only path for clips made before #923.

## Affected users and systems
- Users: dev (primary); PD only indirectly, through edits that must keep working
- Pipelines and project types: text-to-video: `text-to-video`, `text-to-video-nsfw`, `webnovel-trailer`, `webnovel-trailer-nsfw`
- Stages: DirectionAnalysis, WebnovelTrailer (video); `VideoGeneratorOrchestrator.tsx:563` also calls the assembler (anime-bg path, being deprecated)
- Backend: `direction_analysis` and `video` job types; `direction_analysis_generation.py`, `video_generation.py`
- Data: storyboard clip `directionAnalysis`, `videoPrompt*`; trailer frame `videoPromptA-D`; video job doc `resolved_prompt`. Old clips without beats must still load.
- Prompts: none expected; `direction_analysis_video` text is not meant to change

## Constraints
- A director's manual edit and a CSV-imported prompt must keep winning over DA (#959 behaviour).
- `{ID}` binding stays at submit time; the image order is only known then (#963).
- The style line and movement tokens stay client-side (originator, 2026-10-30); the job records
  which style was applied instead.
- Old clips keep rendering with no new step for the director.
- The legacy shape is the TS one (`Action`/`Camera`/`Setting`/`Style & Mood`, or `Style & Mood`/
  `Dynamic Description`/`Static Description`), because that is what Seedance gets today
  (originator, 2026-10-30). The Python legacy shape (`Avoid`, conditional `Lighting`) is not kept.
- Backend gates (`seedance_reference_binding_enabled`, `MULTI_SHOT_CLIPS_ENABLED`) keep their defaults.
- Sandbox first, then prod.

## Out of scope
- Changing what the prompt says (wording, rules, the beat format itself).
- Removing the legacy or multi-shot format.
- Showing the final prompt to PD in the app.
- Image prompts and other stages' prompts.

## Measurement
Baseline: today no video job says where its prompt came from. Done means every new video job
records its source (DA format and prompt version, manual edit, or CSV) and the style applied, and
the same clip renders to the same text before and after the change (no wording drift from
merging the assemblers).

## Open questions
- Do other readers depend on the backend-written storyboard `videoPrompt*` fields
  (`storyboard_qa.py`, `final_shot.py`, `camera_choreography.py`, the Storyboard tab #931)? Answer from code in design. (dev)
