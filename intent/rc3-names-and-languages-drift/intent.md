# Intent: RC3 names are pronounced differently and languages are not held per character

- **Author:** mizan
- **Issue:** none yet (audio phase V3 of `docs/audit/MITHRIL_CHARACTER_VOICE_AUDIT.md` §10; problem P2, §3.3, §3.6)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-14

## Problem

1. **Pronunciation is not controlled.**
   - There is no dictionary, alias or phoneme anywhere (audit §3.6).
   - A coined name or term (사방신, a foreign name in a Korean line) is read however the model guesses, and the guess can change from line to line and episode to episode.
2. **Language is per line only, and only for STT** (V0).
   - TTS never gets the line's language.
   - A sentence in another language inside a line is not recorded.
   - Korean written in Latin letters ("saranghae") is detected as English, and nobody is told.
3. **The Voice Bible holds one voice for every language.**
   - The provider does not promise that a voice keeps its identity from Korean to English (audit §9).
   - The audit's fallback is a per-language voice, but there is nowhere to keep one or a reference sample per language.

## Proposed outcome

**Behind `RC3_VOICE_LANGUAGE_ENABLED`** (default off):

1. **Language.**
   - **Per line and per segment.** Each line, and each segment of a V2 delivery, records its language from its script.
   - **Fallback.** A line with no letters takes the character's primary language from the Voice Bible.
   - **TTS.** eleven_v3 gets `language_code` when the line is in one language. A mixed line is left to the model. multilingual_v2 does not take `language_code`, so it never gets one.
   - **Flag.** Latin-script words that look like romanised Korean are flagged on the clip for the PD. No model call is made.
2. **Series pronunciation lexicon,** at `series/{s}/pronunciation/lexicon`, or the project's own without a series.
   - **Terms.** Each term has a language and an alias (written as it should be read) or IPA.
   - **Seeding.** The PD seeds terms from the glossary's names and fills in the ones that need it. Each save is a new version.
   - **Sync.** One action syncs the lexicon to an ElevenLabs pronunciation dictionary (create, then replace rules). This is a provider write but not a billed call.
   - **Rules.** Alias wins over IPA, because aliases work on every model and Korean IPA on v3 is unverified. A Hangul term matches without word boundaries, so 수완이 and 수완은 still match 수완.
   - **Use.** Every RC3 TTS line (the v3 line and the v2 reference or fallback) takes the synced dictionary version. The version is part of the cache key.
3. **Voice Bible per language.**
   - **Per-language voice.** A profile can hold a voice per language (the audit's documented fallback). Setting one is a new version, back to draft. A line in that language is voiced with it.
   - **Reference samples.** The PD makes a short reference sample per language with the character's voice (a paid TTS line, booked). Each sample is approved on its own.

## Out of scope

- **Making the per-language voice with Voice Remix or the Voice Changer:** the PD picks or pastes the voice. Creating one is a separate provider operation.
- **A model call to decide ambiguous romanisation:** flagged only.
- **Measuring cross-language similarity** (test 4): V5 and the paid QA.
