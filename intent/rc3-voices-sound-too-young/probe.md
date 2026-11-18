# Probe: can Seedance make the RC3 dialogue voice (and SFX)?

- **Status:** dropped 2026-11-18 (Rafi: too costly). The Seedance voice ships later as its own
  issue, behind a default-OFF flag, with the measures below logged from normal renders instead.
- **Belongs to:** `intent.md` in this folder (#1033, task 3 of #1031); also answers part of task 2a
- **Date:** 2026-11-18

## Question

Today every RC3 clip ships ElevenLabs audio, and Seedance's own audio is stripped. Should Seedance
make the voice instead, guided by our ElevenLabs line as reference audio, plus the clip's SFX?
That would remove the lip-sync warp (#1009, task 4) and give SFX timed to the motion (task 2a).
BGM stays in `rc3_cut` either way.

What we already have from the 2026-11-17 probes (about 4 renders per question, judged by ear):

- No reference audio: lip-sync good, but Yeoreum's voice changed between `S02_SH03` and
  `S02_SH04`. A 10 s clip added words, an 8 s clip did not.
- Reference audio + `Audio 1` prompt line: seemed to keep Taewook's voice, but there was no
  untagged control, and Yeoreum's reference was a male voice (glossary gender `unknown`).
- The copyright filter refused 2 of 5 reference-audio renders and 0 of 3 without.

## Arms

All on the same plan runs and the same shots, Seedance 2.0 fast, `generate_audio=True`:

| Arm | Seedance input | What it tells us |
|---|---|---|
| **N** none | line in the prompt, no reference audio | baseline: voice drift, age from the picture alone |
| **T** tagged reference | ElevenLabs line per speaker + `Audio N: <name>` prompt line | the candidate |
| **U** untagged reference | same audio, no `Audio N` line | is the tag doing anything (control) |
| **P** pipeline | today's shipped clip (ElevenLabs warp or mux) | current quality, free, already rendered or rendered by the normal flow |

Reference voices for **T**/**U** come from a hand-picked fixed list chosen by ear (the right
gender, closest age), not from the current pool hash, so the broken Elli → Peter mapping and the
`unknown` gender gap do not confound the result.

## Shots

- 4 characters × 2 single-speaker shots each, spread over different scenes, so cross-clip voice
  consistency can be measured. At least **one child and one elderly character**. The current
  sandbox projects (`OFfO2U7z`, `mJAIrIoS`) may have neither (open question 1).
- 1 two-speaker shot (e.g. `OFfO2U7z S02_SH03`), arm **T** only: two reference audios, two tags.
- 2 no-dialogue shots, prompt adds "effects only, no speech, no music": SFX quality and invented
  speech (task 2a option C).
- Clip length: tight to the line (5/8/10 grid, line close to clip length), since slack let
  Seedance invent words.

Render count: N 8 + T 9 + U 4 (2 characters only) + no-dialogue 2 = **23 renders**, about
**$15–17** at $0.61 (5 s) to $0.97 (8 s). Renders already paid for on 2026-11-17 are reused
where shot and plan still match (check the plan's `createdAt`).

## Measures

| # | Measure | How | Pass for arm T |
|---|---|---|---|
| 1 | Words | ElevenLabs STT on the clip, CER against the line (`WORD_CER_MAX` 0.15); count added words | ≥ 9 of 10 dialogue clips pass, no added sentence |
| 2 | Same voice across clips | ECAPA speaker embedding (speechbrain) on the speech span from STT timestamps; cosine for same-character pairs vs different-character pairs | every same-character pair scores above every cross-character pair |
| 3 | Age and gender fit | PD listens blind (no picture, shuffled across arms) and tags gender + age band per clip; compare with the source | as good as or better than arm P |
| 4 | Refusals | copyright / sensitive-content rejections per arm | ≤ 1 of 9 |
| 5 | Onset | first-word start from STT | recorded only (affects the #1030 timing plan) |
| 6 | Lip-sync | PD watches | no worse than arm P |
| 7 | SFX | PD rates each clip: fitting / missing / distracting; any speech in the no-dialogue shots | recorded; informs task 2a |

## Decision

- **T passes 1–4:** write the Seedance-voice option into the task 3 spec (ElevenLabs stays as
  the reference and as the mux fallback for refusals), and fold the SFX result into task 2a.
- **T fails any of 1–4:** keep the ElevenLabs path. Task 3 then fixes the pool (replacement
  voices with age labels, a real female voice in place of Elli → Peter, a narrator no character
  shares) and adds age.
- Either way the pool fix is needed, because the reference audio and the mux fallback both use it.

## Not measured here

Cost per clip change (Seedance audio is the same price), BGM, the full model
(`dreamina-seedance-2-0-260128`, no resource pack on the account), other video providers.

## Open questions

1. Which sandbox project has a child and an elderly speaking character, or should one be made
   from a short test story (text stages cost cents, plus 4 sheets)? (Rafi)
2. Who listens for measure 3: the PD who gave the feedback, or Rafi? (Rafi)
3. Is about $15–17 approved? (Rafi)
