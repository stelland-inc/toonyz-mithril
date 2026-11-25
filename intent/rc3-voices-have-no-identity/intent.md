# Intent: RC3 voices have no identity, only a pool slot

- **Author:** mizan
- **Issue:** none yet (audio phase V1 of `docs/audit/MITHRIL_CHARACTER_VOICE_AUDIT.md` §10, problem P1)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-14

## Problem

A character's voice is a slot in a pool of ten premade voices, not an asset of the character:

1. **Two stores, never reconciled.**
   - RC3 casts into `rc3VoiceCast` (batch 8, `app/services/firestore.py` `claim_cast_voice`).
   - Pipeline A writes `characterMasters/{s}/characters/{id}.voiceId` from the character card (`CharacterSheetGenerator/index.tsx` `handleSetCharacterVoice`).
   - Neither reads the other.
2. **The identity key is a display name.**
   - RC3 keys the cast by the glossary entity's name (`voice_assignment.glossary_identities`).
   - Glossary names drift between episodes of one IP: 수완 / 이수완, 은호 / 백은호 (#984).
   - So a rename gives the character a new voice, and two characters with the same name share one.
3. **Five voices per gender.** Beyond five speakers of one gender, voices are shared by force.
4. **Nothing is recorded about the voice.** There is no:
   - description, language or reference sample;
   - version or history;
   - approval.

   A PD pick overwrites the cast doc in place.

## Proposed outcome

**Behind `RC3_VOICE_BIBLE_ENABLED`** (default off). Each character has one versioned profile at `series/{s}/voiceBible/{sha1(characterKey)}`, or `projects/{p}/voiceBible/...` without a series.

1. **Key.**
   - The key is the series master character (`master:{id}`) when the glossary name matches exactly one master by name or alias, else the glossary name (`name:{name}`).
   - The profile keeps every variant id and name it has been seen with. A later lookup by variant id or name finds it, so a rename keeps the voice.
2. **Lookup at render.**
   - The clip and the speech-timing pass take the profile's voice.
   - A character with no profile gets a **draft**, seeded in this order:
     1. from the old RC3 cast;
     2. else from the master's `voiceId`;
     3. else from the pool, avoiding voices already in the Bible.
   - Nothing is approved automatically. Any error falls back to today's choice.
3. **Versions.**
   - Changing the voice makes a new version, records the change in the profile's history and returns the profile to draft.
   - Editing traits or languages does not change the version.
   - The clip records which profile and version spoke.
4. **Approval.**
   - The PD approves a profile.
   - Approval is refused when a main character would share a provider voice with another approved profile.
5. **Seeding.** One action makes draft profiles for every character in the glossary, with no paid call, so the PD can review voices before rendering.
6. **Pipeline A.** A voice picked on a character card linked to a master is written to that master's profile too.
7. **Panel.** The voice cast panel becomes the Voice Bible panel. Per character it shows status, version, voice, traits, primary language, references and history, with approve.

**Behind `RC3_VOICE_DESIGN_ENABLED` as well** (default off; paid):

8. **Voice Design.**
   - From a profile's traits, ElevenLabs Voice Design makes three previews.
   - The PD listens and picks one. It becomes the profile's voice (origin `designed`, a new version), and its preview is kept as a reference sample.
   - Each design call is booked as an estimate.

## Out of scope

- **Instant or professional voice cloning:** it needs a consent record, and the provider forbids cloning any recording of a minor (audit §9).
- **Sending `voice_settings`, a seed or per-profile models to TTS:** this is V2, and it changes audio and cache keys.
- **Per-language references and the pronunciation lexicon:** V3.
- **Similarity scoring against references:** V5. Tests 1 and 12 need the paid QA run.
- **Migrating `rc3VoiceCast` in bulk:** profiles are seeded on demand from it, and the old store is left in place, read-only to this feature.
