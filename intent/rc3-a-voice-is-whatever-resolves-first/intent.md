# Intent: a voice is whatever resolves first

- **Author:** mizan
- **Issue:** none yet. Roadmap task P1.6 of the 2026-11-14 audit (`docs/audit/MITHRIL_IMPLEMENTATION_ROADMAP.md`, local; VOX-09, VOX-12).
- **Type:** feature (gated: `RC3_VOICE_IDENTITY_ENABLED` with `RC3_VOICE_BIBLE_ENABLED`, both on in `rc3.v2`, with `RC3_REVOICE_ENABLED`)
- **Status:** draft
- **Date:** 2026-11-15

## Problem

**One character could speak in two voices (VOX-09).** A line was voiced by the first of these that resolved:

1. the Voice Bible's profile, approved or still a draft;
2. the batch 8 cast;
3. a hash into ten English premade voices.

A Bible error fell through to the hash with nothing recorded. The Bible itself was gated and never required.

**A silent clip could only be rendered again (VOX-12).** When ElevenLabs failed, the clip shipped without its voice. Re-voice needed a stored raw render, and only lip-synced clips have one, so recovery meant a new Seedance render.

## Proposed outcome

1. **Only allowed voices speak.** A line is voiced only by:
   - the speaker's approved Voice Bible profile; or
   - a draft profile the PD acknowledged for this run, at that profile version. A later change to the profile makes a new version, which needs approval or a new acknowledgement.

   There is no fallback to the cast or the hash.
2. **The plan is refused before any TTS** (`VOICE_NOT_APPROVED`) while a speaker has no allowed voice. The plan lists who is blocked and why (draft or missing), and the PD can acknowledge the drafts from the plan view. A silent draft plan is not gated.
3. **A clip whose voice is not allowed stops before Seedance.** Nothing is rendered or paid.
4. **Re-voice without a render.** A finished clip that shipped without its voice is its own raw render. Re-voicing lays the line over that video, as over a closed mouth: the TTS is paid, Seedance is not, and the old draw goes to history at $0.

## Deviations from the audit design

- **The model is not separately pinned.** The voice model stays the profile's `voice.model`, recorded on every clip. Refusing a mismatched model waits for a second model in use.
- **Acknowledgements live on the run.** The plan copies them, so the plan and its clips use the same set.

## Out of scope

- Voice Bible approval itself (it exists).
- Re-voicing a lip-synced clip, which already worked through its raw render.
