# Spec: Each RC3 output field has one language

- **Issue:** #1010 (child of #979, beside #994 and #1005)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-11-05

Sandbox only, RC3 lane only, behind the RC3 kill-switch (`RC3_ENABLED` /
`NEXT_PUBLIC_RC3_ENABLED`). The package files in `app/prompts/rc3/` are not touched.

---

## 1. Summary

There are three parts, and they ship in this order:

1. **Measure.** A read-only audit counts Korean, Latin and mixed values per RC3 output field
   over the sandbox runs. This is the baseline.
2. **Rule.** Mithril adds one language block of its own after the package text in the RC3
   system prompts. It says which fields are English and which are Korean. The template
   versions go v1 → v2. The same block goes to @stella for the next RC3 release, and once
   that release has the rule, ours is removed.
3. **Screens.** Every provider-bound field on the RC3 pages uses the #804 reading layer, so
   a `ko` PD reads English in Korean. Frame and clip prompt edits use the #803 save path, so
   Korean typed by the PD reaches the provider in English.

At the provider boundary (frame draw, clip submit), a deterministic Hangul check records
how much Korean is in the text that is sent. It only warns and never blocks.

What the code showed:

1. **The package names no language anywhere.** `00_common.txt` and `01`–`06` contain no
   output-language directive. `rc3_templates._system_text` is `COMMON + "\n\n" + stage`,
   and `call_stage` sends it as `system_instruction` (`rc3_calls.py:162`, `:188`). The
   user payload goes out as JSON with `ensure_ascii=False`, so the Korean source and Korean
   upstream outputs reach every stage.
2. **Free-text fields per schema** (strings that are not enums, IDs or patterns):
   - story (01): `entities[].display_name`, `entities[].facts`, `events[].cause / result /
     knowledge_state`, `locations[].facts`, `unknowns[]`
   - adaptation (02): `scenes[].beats[].text`, `scenes[].purpose`, `scenes[].time_context`,
     `adaptation_changes[].reason`
   - direction (03): `shots[].composition / focus / purpose / camera_movement / entry_state /
     exit_state / audio_intent`, `shots[].acting[].instruction`
   - storyboard (05): `frames[].start_state`, `frames[].visual_instruction`
   - generation (06): `jobs[].provider_prompt`
   - every schema: `issues[].message`, written by the model.
3. **Only three field groups reach a provider.** These are `start_state` +
   `visual_instruction`, which become the frame image prompt (`app/core/rc3_storyboard.py:120`,
   `:145`), and `provider_prompt`, which goes to Seedance after #1005 binding
   (`rc3_clip_generation.py:201-204`, `:301`). The third is the sheet image prompt (#1000),
   which `useRc3Sheets.defaultPrompt` builds from Pipeline A's English sheet templates.
4. **Sheets already use #803.** `useRc3Sheets` calls `useTranslateOnSave` and stores
   `promptSourceKo` (`useRc3Sheets.ts:312`). Frame edits (`useRc3StoryboardEdit`) and clip
   prompt edits (`useRc3PromptEdit`) do not. Nothing in `Rc3Script/*` uses
   `usePromptReadingTranslation`.
5. **The reading layer is drop-in.** One `usePromptReadingTranslation(projectId)` per
   section returns `{active, registerNode, getDisplay(text, sourceKo)}`. A's
   `EditablePromptCell` shows how it combines with editing: reading while viewing, the
   canonical text or the Korean source while editing, translate on save, and Reset clears
   `sourceKo`. The translate route masks glossary IDs and passes the text through
   unchanged when the glossary read fails.
6. **The language already varies by run.** #1005 counted 3 `ready` plans: 2 were all-English
   `provider_prompt`, and mJAI `878f0fe7` was 16/16 Korean.

---

## 2. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | **Language per field.** English: `start_state`, `visual_instruction` and `provider_prompt`. Korean: every other free-text field in §1 finding 2, including `issues[].message`. Two exceptions inside English fields stay as written in the source: proper names, and quoted on-screen text or dialogue. | The provider-bound fields are exactly the three that reach an image model or Seedance (finding 3). Everything else is read only by the PD or by later RC3 stages, and the later stages read Korean fine (the source is Korean already). Names follow #1005. Quoted text must match the script. |
| D2 | **Our rule is one code constant, `RC3_LANGUAGE_RULES`, in a new `app/prompts/rc3_language.py`.** It is written in Korean to match the package. Each stage gets only the lines for its own schema's fields. `_system_text` becomes `COMMON + "\n\n" + stage + "\n\n" + language_lines(stage)`. | It sits outside `app/prompts/rc3/`, so SHA256SUMS stays valid. Placing it last gives the language rule the final word without rewording the package. Per-stage lines keep 01–03 from being told about fields they don't produce. |
| D3 | **All five RC3 templates go v1 → v2 and are relocked.** The block text goes into `_hash_extra`. `prompt_version` is already recorded on every call (`rc3_calls.py:194`), so v1 and v2 runs can be told apart. | Prompt management requires the bump. The recorded version is what lets the A/B and the audit split old runs from new. |
| D4 | **No gate.** v2 applies to every RC3 run once merged. | Same reasoning as #1005 D8: sandbox and kill-switch only, the baseline is taken first, and reverting is cheap. Open point O1 covers @stella's A/B fidelity. |
| D5 | **Warn-only Hangul check at the provider boundary.** The frame draw and the clip submit compute `hangulShare` (Hangul characters ÷ letter characters) of the text actually sent. Quoted spans and known glossary or display names are excluded first. The result is stored as `providerTextCheck: {hangulShare, flagged}`, where `flagged` means `hangulShare > 0.05`. The page shows a muted badge on flagged frames and clips. Nothing blocks or auto-translates. | Measure-first. Auto-translating at submit would need backend translation with ID masking, which is a separate piece of work (O2). The 0.05 threshold is a starting value that the baseline (§6) confirms or moves. |
| D6 | **Frame and clip prompt edits use the #803 path.** The edit box runs `useTranslateOnSave(text, 'image' \| 'video', projectId)` before the edit request. The canonical field gets the English text. The Korean original is sent as an optional `sourceKo`, and the backend stores it outside the digested payload. | This is the same contract as A and RC3 sheets (finding 4). Keeping `sourceKo` out of the digest means a reading copy can't mark a shot stale (#994). |
| D7 | **Edits to Korean fields are not translated.** Script, direction and messages save as typed. | Under D1 those fields are Korean. |
| D8 | **Reading layer on every English field shown.** Frame `start_state` and `visual_instruction` (`StoryboardSection`, `StoryboardFrameEditor`), clip `provider_prompt` and #1005's `sentPrompt` (`VideoSection`, `ClipPromptEditor`), and the sheet default prompt (`SheetEditArea`). One hook instance per section, and `getDisplay(text, sourceKo)` per cell. A "show original" toggle shows the English that is sent. | This meets the intent outcome. Showing the original keeps the sent text one click away, because what the PD approves is the English (intent: out of scope to change that). |
| D9 | **Old runs load as they are.** Korean values in English fields display unchanged, since the reading layer passes through text that is already Korean. Old docs get no `providerTextCheck` and no badge. No migration. | Old docs are read-only history. The audit covers them. |
| D10 | **The @stella hand-off is the block text itself, plus the field table from D1.** When a release ships its own rule, a follow-up removes `rc3_language.py` and bumps the versions again. | This is intent decision 1. One source of truth at a time. |

---

## 3. Data

New optional fields. Old docs don't have them and load as today.

| Doc | Field | Type | Meaning |
|---|---|---|---|
| frame `.../storyboards/{s}/frames/{shotId}` | `providerTextCheck` | `{hangulShare: number, flagged: boolean}` | D5, for the prompt sent to draw |
| clip `.../videoPlans/{p}/clips/{shotId}` | `providerTextCheck` | same | D5, for `sentPrompt` |
| storyboard doc | `textSourceKo` | `{[shotId]: {start_state?: string, visual_instruction?: string}}` | D6, outside the payload digest |
| video plan doc | `promptSourceKo` | `{[shotId]: string}` | D6, outside the plan digest |

Reset to the model's text clears that shot's entry.

---

## 4. Backend

- **`app/prompts/rc3_language.py`** (new): `RC3_LANGUAGE_RULES` and
  `language_lines(stage) -> str`. Pure.
- **`app/prompts/rc3_templates.py`**: `_system_text(stage_text, stage)` appends
  `language_lines`. Every template goes to `version="v2"` and gets
  `_hash_extra += (language_lines(stage),)`. Then run `python -m scripts.prompts lock`.
- **`app/core/rc3_language.py`** (new, pure): `hangul_share(text, exclude_names) -> float`
  and `provider_text_check(text, names) -> dict`. The names come from the same lookup #1005
  uses (`rc3_binding.asset_names`).
- **Handlers:** `rc3_frame_generation.py` and `rc3_clip_generation.py` write
  `providerTextCheck` beside the prompt they send.
- **Edit endpoints:** `Rc3StoryboardEditRequest` and `Rc3PromptEditRequest` gain an optional
  `source_ko`. The write stores it in `textSourceKo` / `promptSourceKo`, and the backend's
  existing checks run on the English text only.
- No changes to the package files, routes, credits or config.

---

## 5. Frontend

- **Types:** add `providerTextCheck?` on `Rc3Frame` and `Rc3Clip`, `textSourceKo?` on the
  storyboard, and `promptSourceKo?` on the video plan.
- **Hooks:** `useRc3StoryboardEdit` and `useRc3PromptEdit` call `useTranslateOnSave` first,
  send `sourceKo`, and send `null` on reset.
- **Sections:** `StoryboardSection`, `VideoSection` and the sheets step each get one
  `usePromptReadingTranslation(projectId)`. Cells call `registerNode` and `getDisplay` as
  in `EditablePromptCell`. Edit boxes open on `sourceKo ?? canonical`, the same as
  `SheetEditArea` already does.
- **Badge:** on flagged frames and clips, a muted "Korean in prompt (N%)" badge.
- **Copy:** new `rc3_language_*` keys in `public/translations.csv` (ko + en), then
  `npm run i18n:generate`. Typed `t()` only.

---

## 6. Measurement

1. **Baseline (before any prompt change).** `scripts/audit_rc3_language.py` reads
   `projects/*/rc3Runs/**` on sandbox and writes nothing. For each field in §1 finding 2 it
   counts values that are Hangul-only, Latin-only and mixed, plus `hangul_share` per
   provider-bound value. It is free.
2. **Decide the threshold.** Set the D5 threshold from the spread in step 1. Also note
   whether Korean in provider fields is rare (like #1005's single plan) or common.
3. **After v2.** Make 3 new RC3 runs on the same sandbox parts as the baseline (paid at the
   normal run cost; needs a go-ahead) and rerun the audit. **Pass:** 0 provider-bound values
   flagged, and PD-only fields are at least 95% Hangul-led. **Fail:** fix the block wording
   and repeat once. If it still fails, stop and go back to the intent.
4. **Paid KO vs EN provider probe.** This runs only if step 1 shows Korean reaching
   providers in more than one run (intent decision 3). Otherwise it is skipped.

Order: audit → core + block + v2 lock → handlers → frontend → step 3.

---

## 7. Risks

- **The model ignores a rule placed after a long Korean prompt.** Step 3 catches this.
  The fallback is O2.
- **An English `visual_instruction` loses nuance compared with the Korean direction it
  came from.** That is the same risk A carries. The reading layer lets the PD spot it.
- **A bad reading translation hides a wrong prompt.** "Show original" is always there, and
  the badge flags Korean that leaked into the sent text.
- **Changing to v2 could move other behavior on 02, 03 or 06.** The additional block only
  adds language lines. Step 3 reruns the same parts, so the PD compares the outputs as well
  as the language.

---

## 8. Open

- **O1 (@stella):** do v2 runs still count for the #979 A/B, given that the package text
  is unchanged and only our block is added? If not, make the block a per-run choice set
  when the run is created (as #1005 §8 proposed), so A/B runs stay on v1.
- **O2:** if step 3 fails twice, should the provider boundary auto-translate (backend
  KO→EN with glossary ID masking, a port of #803), instead of only warning?
- Has @stella agreed to put the rule into the next release? (Carried over from the intent.)
