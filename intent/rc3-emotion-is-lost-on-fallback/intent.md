# Intent: emotion is lost on every fallback, and delivery is coarse

- **Author:** mizan
- **Issue:** none yet. Roadmap task P3.1 of the 2026-11-14 audit (`docs/audit/MITHRIL_IMPLEMENTATION_ROADMAP.md`, local).
- **Type:** fix (gated: `RC3_VOICE_DELIVERY_ENABLED`, on in `rc3.v4`)
- **Status:** draft
- **Date:** 2026-11-15

## Problem

- **VOX-08: emotion is lost everywhere except a successful sync.**
  - The emotional eleven_v3 take shipped only when lip-sync applied.
  - Every other path shipped a flat eleven_multilingual_v2 read with no tags: the talking and closed-mouth fallbacks, a line too long to sync, and a re-voice of a fallback. Seedance's reference audio was flat too.
  - Changing a delivery tag and re-voicing a fallback changed nothing, because the v2 cache returned the same bytes.
- **VOX-10: delivery is coarse.**
  - Intensity did not matter: `anger.open` at 2 and at 5 both gave `[angry]`.
  - Up to about 5 tags stacked in one segment.
  - Vocal conditions came only from what the picture shows, so no voice stayed hoarse after a scream.
  - The PD's per-job tag switched the compiled delivery off instead of steering it, and could not direct one line of a job.

## Proposed outcome

1. **One take everywhere (L5).**
   - The line's v3 take is laid by every fallback, by a line too long to sync and by the re-voice. Its timing comes from the take's own words, so no extra STT call is made.
   - Seedance's reference audio is that take, padded when short.
   - The plan's early measurement compiles the line the same way, so the clip reuses the measured take.
   - Each clip records `lipsyncTake`: the take's digest and model, or `flat` when only a v2 read was possible (`prepare_failed`).
   - A re-voice whose take is unchanged is flagged `revoice.unchanged`.
2. **The compiler (L4, `perf2`).**
   - A one-word emotion tag is graded by intensity: "slightly angry" at 2, "angry" at 3, "very angry" at 4–5.
   - A segment carries at most 2 tags, in this order: emotion, loudness, condition, leak.
3. **Voice-only states (L2).** These states last to the end of the scene, and each names its source:
   - a speaker who shouted earlier in the scene is **hoarse**;
   - one who cried at intensity 3 or more is **sniffling**;
   - one who fell or was pushed is **out of breath**.
4. **The PD directs each line (L3).**
   - `plan.lineDirection[lineId]` holds `{tag, loudness, pace}`. It is edited on each lip-synced line of the dialogue record, after the job's tag.
   - The direction steers the compiled delivery instead of replacing it.
5. **Listening test.** `scripts/rc3_listening_test.py` exports one row per voiced clip, with the compiled delivery, which take shipped and the clip link, for the PD to mark. `score` gives the share that matches (the bar is 80 %) and the number of flat reads.
6. **`rc3.v4`** turns this on with the performance gates it needs.

## Deviations

- **No plain "sad" nuance.** Adding one changes the staging schema's nuance enum, which is a prompt change.
- **No per-line split for short lines.** A short line still cannot change emotion mid-line.
- **Laid lines and vocal cues ignore the PD's line direction**, as before. They already use the compiled v3 delivery.
- **Similarity and emotion checks on the take are not built.** They stay a PD listening test until calibrated.
- **The Seedance reference following the take's energy is a hypothesis.** It needs the paid probe.

## Out of scope

- Per-language voices, and dictionaries beyond the existing ones.
