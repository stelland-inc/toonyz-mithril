# Intent: RC3 clips send reference images that the prompt never names

- **Author:** Rafi Ramadhan
- **Issue:** #1005 (child of #979, beside #983 and #998)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-04

## Problem
An RC3 clip (`rc3-video` step, `mithril-backend/app/workers/handlers/rc3_clip_generation.py`)
sends Seedance the shot's approved frame and its sheets as `reference_image` items: the frame
first, then the plan's `reference_ids` in order (`app/core/rc3_video.py` `clip_request`). Seedance
numbers these by position as "Image 1, Image 2, ...". The prompt that goes with them is prompt 06's
`provider_prompt`, sent as written, and it never says which image is which.

Measured on sandbox, 2026-11-04, every `ready` RC3 video plan that has references:

| Plan | Jobs | Jobs with 2+ character sheets | Prompts with raw asset IDs | Korean prompts |
|---|---|---|---|---|
| WUQo `b8431a51` | 16 | 7 | 16 | 0 |
| mJAI `4d3b1431` | 11 | 7 | 11 | 0 |
| mJAI `878f0fe7` | 16 | 6 | 0 | 16 |

- **Raw asset IDs reach the provider.** The two English plans write the asset ID into the
  prompt, e.g. `Extreme Close Up on Elisa's (CHAR:C_ELISA_PRESENT) face`. Seedance gets that
  literal string; nothing turns it into an image number.
- **Names only, with no IDs.** The Korean plan names people only (`중년의 유모 수아레가 ...
  어린 레온이 ...`), with no link to the images at all.
- **Almost half the jobs have two or more characters.** In those (20 of 43 jobs) Seedance must
  guess which sheet is which person. In mJAI `878f0fe7` VJ-S02_SH02, for example, it gets
  Suare's sheet, Leon's sheet and the background, and a prompt that names neither by image.
- **The start frame isn't called the opening frame.** It is sent as a plain `reference_image`,
  like the sheets, and the prompt doesn't say it is the first frame.

Pipeline A already solves this. #962/#963 bind `{C_…}` placeholders to "Image N" at submit,
from the same image order the provider puts on the wire (`app/core/reference_binding.py`,
used by `video_generation.py` behind `seedance_reference_binding_enabled`). The RC3 clip path
does not use it.

Prompt 06 is the RC3 package text, used as delivered (`app/prompts/rc3_templates.py`). The
fix must not change it, or the RC3-vs-pipeline-A comparison (#979) stops being a test of the
package.

## Proposed outcome
- Every RC3 clip submit says which image is which. For each image sent, the request says
  "Image N" is the opening frame or the named sheet. The number always matches the image's
  position in the content array.
- No raw asset ID (`CHAR:` / `ITEM:` / `BG:`) reaches Seedance in an RC3 prompt.
- Prompt 06's text, version and lockfile hash are unchanged. The model's original
  `provider_prompt` stays stored and visible; the text actually sent is stored as well, so the
  PD can see both.
- A clip with no sheets still says the start frame is Image 1.

## Affected users and systems
- Users: admin / PD running the RC3 test lane.
- Pipelines and project types: text-to-video, RC3 lane only. Pipeline A video is untouched.
- Stages: `rc3-video` (submit and clip display). `rc3-direction` and `rc3-storyboard` unchanged.
- Backend: `rc3_clip` job: `rc3_clip_generation.py`, `app/core/rc3_video.py`; reads
  `assetSources` names from the direction doc.
- Data: RC3 clip docs under `.../videoPlans/{planId}/clips/{shotId}`. Old clips that have no
  "sent prompt" field must still load.
- Prompts: none. Prompt 06 must not change.

## Constraints
- Do not edit prompt 06 or its schema (package fidelity, #979).
- Numbering must come from the same ordering the provider uses (`ordered_references`: start,
  end, extras, deduplicated, at most 9), so text and payload cannot disagree.
- Internal test lane: no credit calls. One Seedance 2.0 fast clip costs about $0.60 per 5 s.
- Sandbox first. RC3 is not on prod.
- PD prompt edits (#998) must keep working; binding applies to the edited prompt as well.

## Out of scope
- Timed motion beats in RC3 prompts. That is feedback for the package owner, not a server change.
- Choosing between Korean and English prompts.
- Missing sheets (4YAo had no assets at all). Blocking or warning on direction approval is a
  separate intent.
- Locking the start frame as a true first frame instead of a reference image.
- Pipeline A's binding.

## Measurement
- **Baseline: none.** No RC3 clip has yet been rendered with any sheet attached. The only
  rendered clips (4YAo `22e69e9b`, 9 done) sent zero sheets.
- First step: render a small fixed set of multi-character shots from mJAI `878f0fe7` and
  WUQo `b8431a51` without binding. Then render the same shots with binding: same frame, same
  references, seed held if Seedance allows.
- PD judges blind, per character: is each person's face and costume the right one, yes or no.
- Static check, no rendering: for every submit, no `CHAR:`/`ITEM:`/`BG:` string in the sent
  prompt, and each "Image N" maps to the URL in position N of the submitted payload.

## Open questions
- Should the binding line be in the prompt's own language (Korean for a Korean prompt), or
  always in English? — Rafi / PD
- Where raw `(CHAR:…)` tags appear, should they be replaced in place with "Image N"
  (pipeline A style), or removed and replaced by one roster line? — Rafi
- Does adding a server line count as changing the package output for the A/B? It changes
  what Seedance reads, not what 06 wrote. Is that acceptable? — stella
- Default on for every RC3 clip, or a per-plan toggle so one plan can render both ways for
  the measurement? — Rafi
- Should the stage 44 page show the sent text next to the model's prompt, or only on
  request? — PD
