# Intent: RC3 clip sound is made apart from the picture

- **Author:** Rafi Ramadhan
- **Issue:** #1041 (replaces task 2a and covers task 4 in #1031)
- **Type:** feature
- **Status:** accepted
- **Date:** 2026-11-20

## Problem

The PD's RC3 video (feedback 2026-11-17, #1031) had no sound effects and lip movements that
did not match the voice. Both come from making the sound apart from the picture.

Confirmed in code:

- **No effects.** Direction writes `shots[].audio_intent` for every shot (required in
  `app/prompts/rc3/schemas/direction.schema.json`); nothing downstream turns it into sound.
  Prompt 06 calls the effects policy "separate" (`06_video_request.txt:4`), and no separate path
  exists. Since #1030 the only sound in a clip is dialogue; a shot with no line is silent.
- **Loose lip-sync.** Dialogue is ElevenLabs audio laid onto Seedance video. One known speaker
  goes through the #1009 warp; every other clip renders silent and the line is muxed on
  (`rc3_clip_generation.py:414`). The mouth is never driven by the line that ships.
- **Effects from text alone would miss the motion.** ElevenLabs sound effects do not see the
  picture, so a door slam or footstep would be placed by guess and mixed in by hand.

Seedance can make the sound with the picture (`generate_audio`). What is already measured
(`app/providers/seedance.py:88-102`, #799, probe 2026-11-17):

- With `generate_audio` and no reference audio, an 8 s clip said a 6 s line exactly; a 10 s
  clip of the same line added words. A two-speaker 8 s clip said both lines exactly, lip-sync
  good. The same character got a different voice in a different clip.
- With an ElevenLabs line as `reference_audio`, the clip speaks that line in a voice stable per
  reference speaker, but it is NOT the reference speaker and cannot be chosen. Seedance's audio
  copyright filter refused 2 of 5 reference-audio tasks (0 of 3 without).
- Cost: audio-on renders cost the same as silent ($0.61 per 5 s, $0.973 per 8 s).
- Never measured: effects, music, and clips with no dialogue.

## Proposed outcome

Seedance makes each RC3 clip's dialogue and effects in the same render as the picture, so:

- every spoken line in the shot is heard, word for word as in the script;
- mouths move with the line, with no warp step;
- effects (beds and spot hits) land on the motion that makes them;
- each character keeps one recognisable voice across every clip of the run;
- no clip has speech the script does not have, or music.

When a clip fails any of these checks it never ships wrong: it falls back to today's path
(silent render plus ElevenLabs mux, #1030), which stays in place.

BGM is not part of this. It stays in `rc3_cut` on the final timeline (task 2b).

## Affected users and systems

- Users: PD.
- Pipelines and project types: text-to-video, RC3 only (`webnovel-trailer-rc3`). A pipeline is
  retired.
- Stages: RC3 Direction (`audio_intent`), RC3 Sheets (PD voice picker, #1033), RC3 video plan
  and clips, RC3 final cut.
- Backend: `rc3_video_request_generation` (prompt 06, clip lengths), `rc3_clip_generation`,
  `rc3_lipsync`, `dialogue_mux`, `providers/seedance.py` (one audio reference only today),
  `services/stt.py`.
- Data: clip docs under `.../videoPlans/{planId}/clips/{shotId}`. Old muxed clips must still load,
  play and stay current.
- Prompts: prompt 06 (how dialogue and effects are asked for), maybe prompt 03 if
  `audio_intent` is too loose. Lockfile applies.

## Constraints

- Behind a gate, default OFF. Today's path stays as the fallback and as the OFF behaviour.
- Dialogue must never ship wrong or missing: that was the PD's first complaint.
- The PD voice picker (#1033) shipped in prod 2026-11-19 and stays: the picked voice is sent
  as each speaker's `reference_audio` (Open question 1). The provider sends one audio item
  today; multi-speaker clips need one per speaker (the 2026-11-17 probe built that by hand).
- Seedance's audio copyright filter refused 2 of 5 reference-audio tasks; a refusal must fall
  back, not fail the clip.
- Clips with dialogue need tight lengths: spare time invites invented words (probe 2026-11-17).
  This touches the #1030 timing rules (lengthen to fit, 1.15× speed-up).
- No PD knobs for thresholds; reasons go to logs.
- Every Seedance and ElevenLabs spend on the credits ledger (#1014). A fallback means a second
  render: that cost counts.
- Paid probes need Rafi's go-ahead.

## Out of scope

- BGM (task 2b).
- A video-to-audio model, speech-to-speech conversion, or source separation, unless the probe
  rules native out.
- A PD editor for individual effects.
- Re-rendering old clips (they stay current).
- Further tuning of the #1009 warp on the fallback path (task 4 closes).

## Measurement

Baseline: zero effects on every clip; lip-sync loose on every mux clip (PD 2026-11-17).

Already measured (2026-11-17 probe, ~8 renders ~$6.57; #799 2026-08): exact words in tight
clips, invented words in loose ones, two-speaker lines and lip-sync, voice drift without a
reference, stable but unchosen voice with one, filter refusals. Cost: audio-on renders cost
$0.61 per 5 s and $0.973 per 8 s, the same as silent. Not repeated.

Measure first, before spec, only what is missing:

1. **Free, on the old probe clips:** re-listen for effects (present, on the motion) and music;
   never checked, only words and lips were. Speaker-embedding similarity (ECAPA) per character
   across clips, reference vs no reference; the earlier "same voice" calls were ear judgments
   Rafi marked unreliable.
2. ~~**Paid, 2–3 renders:** clips with no dialogue.~~ Dropped 2026-11-20; checked on the first
   sandbox run instead.

Go / no-go for the build comes from those numbers.

**Decided 2026-11-20 (Rafi): the existing probe is enough; Seedance native audio gives good
quality. GO.** Results kept in `docs/probes/2026-11-17-seedance-native-audio/` (clips, scripts,
`voice-check-2026-11-20.md`). Speaker-embedding check: Taewook across two shots with his
reference 0.710 (likely same voice); one clip vs its ElevenLabs reference 0.884, the other 0.627;
the two-speaker split failed, so Yeoreum's drift across clips without a reference stays an ear
judgment. Effects, music and no-dialogue clips were not checked before the decision. If voice cannot be held per character, only
clips with no dialogue go native and dialogue stays on today's path.

## Open questions

1. ~~Native voice vs the PD's pick (#1033)?~~ **Answered 2026-11-20 (Rafi):** each speaker's
   PD-picked ElevenLabs voice goes to Seedance as `reference_audio`, so the picker still shapes
   the voice. A filter refusal falls back to today's mux path.
2. ~~Probe no-dialogue clips first?~~ **Answered 2026-11-20 (Rafi):** no separate probe. Effects,
   music and invented speech on no-dialogue clips are judged on the first sandbox run; STT check
   and fallback stay.
All answered 2026-11-20 (Rafi):

3. "Word for word" = exact match to the script (CER 0). Any miss falls back.
4. Multi-speaker clips go native too, one reference voice per speaker.
5. Clips already done stay as they are and stay current; only new renders go native.
6. #1031 task 4 (lip-sync tuning) closes when this lands; the fallback path keeps today's warp
   untuned.

## Amendment 2026-11-20: music check

The outcome already says "no clip has ... music", but nothing enforces it. The spec left music
detection out ("no reliable cheap check", judged by ear in step 8), and step 8 recorded all six
clips as music-free by ear.

Measured after step 8 (#1031 task 2b intent, `intent/rc3-final-cut-has-no-music/`): on the same
sandbox run (`WcvhTaxgG2cXu017eqRd`, run `d7456370`, plan `b9f50a4b`) the AudioSet tagger AST
scores SH01 (effects-only) Music 0.66, piano, in every 2 s window; the other five ≤ 0.13. A clean
split, so a cheap automatic check exists. Stray clip music clashes with the task 2b bed laid in
the final cut and cannot be removed from the mixed track.

**Decided (Rafi), then changed the same day:** first, #1041's clip checks gain a music check
(fail rule accepted: one re-render; still music → a clip with no line ships silent, a clip with
lines ships flagged). Spec §8 was drafted. Then **deferred**: one case seen, and the threshold
cannot be set from one positive with no music under speech measured. For the MVP, stray clip
music is fixed by hand: the PD redraws the clip, or mutes the task 2b bed on it.
`scripts/count_rc3_clip_music.py` counts it on every new native run; the check is built if the
rate is high.

Were open for the spec amendment (now in deferred §8):

1. What happens when a clip fails? The shipped design (`211b93e8`) has no warp or mux fallback.
   Candidates: one re-render as for invented speech (D7), then ship flagged for the PD, or strip
   the audio (an effects-only clip goes silent; a dialogue clip would lose its lines). Rafi.
2. Where does the classifier run? Torch is kept out of the CPU worker image on purpose
   (`requirements-gpu.txt`). Candidates: the same model on CPU via ONNX Runtime, the GPU worker,
   or a Gemini audio judge (unmeasured; flash judges false-positived before). Spec.
