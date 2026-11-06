# Intent: RC3 never says which language each output is written in

- **Author:** Rafi Ramadhan
- **Issue:** #1010 (child of #979)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-05

## Problem

The RC3 prompts (`mithril-backend/app/prompts/rc3/prompts/00`–`06`, used as delivered via
`app/prompts/rc3_templates.py`) are written in Korean, and none of them says which language an
output field should be written in. A grep of all nine `.txt` files for 영어 / 한국어 / English /
Korean / 언어 finds nothing. The language of each field is therefore whatever the model picks
on that run.

Two kinds of field are affected, and they need opposite answers:

- **Text that goes to a provider.** `storyboard.frames[].start_state` + `visual_instruction`
  become the frame image prompt (`app/core/rc3_storyboard.py:120`, `:145`).
  `generation.jobs[].provider_prompt` is the Seedance request text (`app/core/rc3_video.py`).
  Nothing guarantees these are English. A-pipeline prompts pin these fields to English
  explicitly (e.g. `storyboard.py:304` `imagePrompt: 영어로 작성`).
- **Text only the PD reads** (script lines, direction notes, check messages). Nothing
  guarantees these are Korean.

The Korean-director reading layer that A uses (`usePromptReadingTranslation`, #804) is not
wired into any `Rc3Script/*` component. So when RC3 writes English, a Korean PD sees English
on the script / direction / storyboard / video pages, and edits it there (#995–#998) in
English. When RC3 writes Korean into a provider field, Korean goes to the image model or
Seedance.

There is one partial data point, from #1005 (sandbox, 2026-11-04). Of 3 `ready` RC3 video
plans, 2 had all-English `provider_prompt`s (16 and 11 jobs), and plan mJAI `878f0fe7` had
**16 of 16 in Korean**. So the same prompt 06 produced different languages on different
runs, and Korean did reach Seedance. Nobody has counted the frame, sheet or PD-only fields.

## Proposed outcome

- Every RC3 output field has one declared language: English for text sent to a provider,
  Korean for text only the PD reads. The declaration is written down where the team can see
  it.
- On sandbox runs after the change, provider-bound fields contain no Hangul outside names
  and quoted dialogue (threshold to be set from the baseline), and PD-only fields are Korean.
- A PD whose UI language is `ko` reads every English provider-bound field on the RC3 pages
  in Korean, the same way A's pages show it. What is saved and sent stays the English
  original.
- A PD edit made in Korean to a provider-bound field reaches the provider in English, as on
  A's pages (#803).

## Affected users and systems

- Users: PD (reads and edits RC3 outputs); indirectly the client viewing the video.
- Pipelines and project types: text-to-video; `text-to-video-rc3`, `webnovel-trailer-rc3`
  (sandbox only, `RC3_ENABLED` / `NEXT_PUBLIC_RC3_ENABLED`).
- Stages: `rc3-script`, RC3 sheets, direction, storyboard, video (#991 stepper).
- Backend: RC3 jobs for 01/02, 03, 05, frame drawing, 06; the edit endpoints from
  #995–#998.
- Data: `projects/{id}/rc3Runs/...` docs already written in mixed languages must still load
  and show.
- Prompts: possibly all `rc3_*` templates. Their text comes from the RC3 package.

## Constraints

- **The package files are frozen.** Files in `app/prompts/rc3/` are byte-for-byte as
  delivered (SHA256SUMS, `.gitattributes`). Wording changes come from the authors (@stella)
  as a new release, not from us editing them. Any language rule we add ourselves has to go
  outside those files, or into a release they ship.
- Any prompt text change bumps the template version and relocks (`guides/prompt-management.md`).
- Sandbox only; RC3 stays behind its kill-switch, and prod stays unset.
- Reading-layer translation must stay display-only. It must never be written back to a
  canonical field (#804 contract).
- Must not break the approval and staleness rules from #994 (an edit unapproves the output
  and marks everything downstream stale).

## Out of scope

- A-pipeline prompts and screens. The gaps there (image-to-video, NSFW, CharacterSheet,
  RestyleReview) are a separate question.
- Making the PD approve the exact text that is sent instead of a translation of it.
- Dialogue voice and lip-sync language (#1009).
- Translating the RC3 prompts themselves into English.

## Measurement

Baseline first. Extend #1005's `provider_prompt` count. Over the existing sandbox RC3 runs, count per field (`visual_instruction`,
`start_state`, `provider_prompt`, script lines, direction text) how many values contain
Hangul, are pure Latin, or are mixed. Then compare the image and Seedance results for
Korean and English provider prompts on the same shot, if the baseline shows Korean reaching
providers often enough to matter. After the change, rerun the same count on new runs.

## Answered (2026-11-05, Rafi)

1. **Where the rule lives: both.** Mithril adds a language rule outside the package files
   now, under its own template version. The same rule is also requested from @stella for
   the next RC3 release. Once their release ships it, ours is removed.
2. **What the PD reads (checked in `Rc3Script/*`): every provider-bound field, and all of
   them are editable.** These are frame `start_state` + `visual_instruction`
   (`StoryboardSection`, `StoryboardFrameEditor`), clip `provider_prompt`
   (`ClipPromptEditor`), and the sheet description plus its exact image prompt
   (`SheetEditArea`). The PD also reads script beat `text`, direction `camera_movement`,
   edit `reason`, and check `message`. This adds the sheet image prompt (#1000) to the
   provider-bound list above.
3. **Is Korean worse on providers: take the free baseline count first.** A paid Korean vs
   English probe runs only if the count shows Korean reaching providers often enough to
   matter.
4. **Names: not decided here.** #1005 owns how names and image bindings appear in provider
   text. This intent pins the language of the prose only.
5. **Issue: a child of #979.**

## Open questions

- Has @stella agreed to put the language rule into the next RC3 release? (Rafi to ask.)
- Check `message` strings come from `contracts.py`. Are they Korean, English, or codes, and
  should they go through the reading layer too? Spec can answer this from the code.
