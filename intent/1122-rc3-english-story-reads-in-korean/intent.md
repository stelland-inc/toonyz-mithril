# Intent: An English story comes out in Korean, so an international audience cannot read the demo

- **Author:** rafiisakh-io
- **Issue:** #1122
- **Type:** feature
- **Status:** draft
- **Date:** 2026-12-14
- **Related:** #1010 (the output language rule this extends)

## Problem

Mithril will be demoed at an international event in a few weeks, from a project prepared in advance. The audience does
not read Korean.

The UI already has English strings (`src/lib/i18n/translations.generated.ts`). The generated content does not: every
RC3 stage writes its human-readable fields in Korean, whatever language the story is in.

The rule is #1010's language block (`mithril-backend/app/prompts/rc3_language.py`). It is a constant, added after the
package text of every RC3 stage prompt (`rc3_templates.py:76`, and the candidates in `rc3_candidates.py`):

| Stage | Fields | Language today |
|---|---|---|
| 01 Story understanding | `entities[].display_name`, `entities[].facts`, `events[].*`, `locations[].facts`, `unknowns[]` | Korean |
| 02 Adaptation script | `scenes[].beats[].text`, `scenes[].purpose`, `scenes[].time_context`, `adaptation_changes[].reason` | Korean |
| 03 Direction | `shots[].composition`, `focus`, `purpose`, `camera_movement`, `entry_state`, `exit_state`, `audio_intent`, `acting[].instruction` | Korean |
| 05 Storyboard | `frames[].start_state`, `frames[].visual_instruction` | English (sent to the image model) |
| 06 Video request | `jobs[].provider_prompt` | English (sent to the video model) |
| 07 Semantic review | `findings[].observation`, `findings[].suggested_fix`, `unverified_items[]` | Korean |
| All stages | `issues[].message` | Korean |

Names and quoted dialogue or on-screen text stay as written in the source.

So an English story shows the audience:
- a script, direction notes and review findings in Korean;
- English names and English dialogue mixed into that Korean.

The older, non-RC3 prompts hardcode Korean as well, independently of #1010:
- `sceneTitle`, the attention fields and `reason` in `prompts/storyboard.py` and `workers/handlers/storyboard_generation.py`;
- the `reason` fields in `episode_splitter.py` and `story_splitter.py`;
- the variant `description` in `id_converter.py`.

Korean output stays right for the product. Every PD reads Korean, and the PD, not the story's author, is the reader. So
the output language should not follow the story's language: a Korean PD adapting an English novel still wants Korean
notes. This is a per-project choice, made for the demo project.

## Proposed outcome

1. **A project has an output language: Korean (default) or English.**
   - It is set on the project. The story's language never sets it.
   - When the story is English and nobody has chosen yet, the upload asks which language to write in, with Korean
     preselected. This catches a forgotten setting.
   - A project without the setting is Korean. No existing project changes.
2. **An English project writes its human-readable fields in English.**
   - The same field table as #1010, with English in place of Korean for every narrative field and `issues[].message`.
   - Fields that reach a provider stay English, as today.
   - Names and quoted dialogue or on-screen text stay as written in the source, as today.
   - It applies to every RC3 stage (01, 02, 03, 05, 06, 07) and to every template variant a stage can pick: canon,
     one-framing, shot budget, neighbour and room rules, direction reading, and the 02 and 07 candidates.
3. **Korean projects are byte-for-byte unchanged.**
   - The rendered prompt, the template hash and the version of every existing template stay as they are.
   - The golden and replay fixtures (`tests/fixtures/rc3_replay`, `tests/fixtures/rc3_source_binding`) pass untouched.
4. **An English run records its language.** The run's prompt record shows which language block was sent, so an English
   result is never compared against a Korean baseline by mistake.
5. **The older prompts follow the setting only where the demo needs them.** Each older prompt the demo flow calls gets
   the same switch. The rest stay Korean until there is a reason to change them.

## Known gap

Several rule-based checks match Korean words in what the model wrote. Examples:
- door materials such as "철문" in the direction prose (`rc3_step45_consistency.py`);
- state phrases in `rc3_step5_request_fixes.py`;
- Korean look terms in `rc3_step3_look_terms.json` (this one already holds English terms beside them).

On English output these checks mostly find nothing. They are warning-only, so nothing breaks, but some guarding of
keyframe quality is lost. For the demo this is covered by preparing the project in advance and reviewing every output
by hand. English word lists for these checks are out of scope here.

## Measurement

The demo project, an English story run end to end with the setting on, read with the UI set to English:
- **No stray Korean.** No Hangul in the fields this intent covers. Hangul inside names or quoted text from the source
  does not count. `rc3_language.hangul_share` can measure this field by field.
- **Korean unchanged.** Every existing RC3 template's hash and version is the same before and after the change, and
  the fixture tests pass without being regenerated.
- **Quality held.** The demo project's script, direction and keyframes pass the PD's own review. Any shot a Korean-only
  check would have caught is fixed or redrawn before the event.

## Out of scope

- Setting the output language from the story without asking.
- An English reading view (translating stored Korean text for display). The existing layer,
  `usePromptReadingTranslation`, only translates English into Korean.
- English word lists for the rule-based checks that read Korean (see Known gap).
- Languages other than Korean and English.
- Backend messages that are not model output: gate reasons, warnings, check findings worded in code. Any that appear
  in the demo flow are listed during the dry run and handled separately.
- Generating the demo live at the event.
