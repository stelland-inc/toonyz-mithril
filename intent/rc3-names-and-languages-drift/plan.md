# Plan: Audio V3, languages and pronunciation

Source: intent/rc3-names-and-languages-drift/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_VOICE_LANGUAGE_ENABLED` / `NEXT_PUBLIC_RC3_VOICE_LANGUAGE_ENABLED` | off | line language to TTS, romanisation flag, per-language voice, the lexicon in every RC3 line, the lexicon and reference routes, the panels |

- The **lexicon routes** need only this gate.
- The **per-language voice and reference routes** also need `RC3_VOICE_BIBLE_ENABLED`.

## Language (`app/core/speech_language.py`)

**`resolve_line(text, fallback)`.** V0's script detection, plus:
- a line with no letters takes the character's primary language from the Voice Bible;
- `flags.romanisedKorean` lists Latin words that look like romanised Korean.

**The romanisation flag.** A word is flagged when it is either of these:
- a word in a short list of common words (oppa, saranghae, daebak…);
- 5 or more letters made only of Revised Romanization syllables, holding eo, eu, ae or ui.

A few English words that fit (people, museum…) are excluded. It is a flag only, and no model is called.

**`tts_language_code(language)`.** Gives the primary language of a one-language line, else None.

**Segments.** Each V2 delivery segment already gets its own language from `detect`, recorded in the delivery.

## Voice path (`rc3_lipsync`)

**`voice_plan(project, text, voice, profile)`** returns `(voice, language, v3 options, v2 options)`.
- Without the gate it keeps V0's behaviour.
- With the gate:
  - **Language:** `resolve_line`.
  - **Voice:** the profile's voice for that language, when one is set.
  - **eleven_v3 line:** `language_code` (one-language lines only) and the dictionaries.
  - **multilingual_v2 lines:** the dictionaries only, because v2 takes no `language_code`.

**Callers.**
- `prepare` and `measure_lines` both use `voice_plan`, so speech timing and the clip voice the same line.
- `reference_url`, `plain_mux` and `v2_line` take the v2 options.
- `Prepared.v2_options` and `Skipped.v2_options` carry them to the clip handler's two plain-mux sites.

**Request and cache.**
- Options are folded into the cache tag (`_options_tag`), so a new dictionary version is a new line.
- Options are sent only when set, so a request without them is exactly as before.
- `tts.synthesize_dialogue` takes `language_code` and `pronunciation_dictionary_locators` (at most 3), each only when given.

**Clip record.** The clip stores `lipsyncLanguage` (primary, secondary and flags).

**Trailers.** `v3_line` is shared with Pipeline A trailers, which pass no options, so they are unchanged.

## Lexicon

- **`app/core/pronunciation.py`** (pure):
  - `clean_terms` checks the term, language, alias and IPA, and refuses duplicates;
  - `seed_terms` adds the glossary's CHARACTER, LOCATION and ITEM names with no alias;
  - `rules` gives one rule per term:
    - alias over IPA;
    - Hangul terms without word boundaries, for particles;
    - longest term first;
    - terms with neither alias nor IPA skipped;
  - `with_terms` makes a new version, and `with_sync` records the provider state;
  - `locators` gives the last synced version, or [] before a sync or when it had no rules.
- **Store:**
  - `lexicon_ref` points at `series/{s}/pronunciation/lexicon` or `projects/{p}/pronunciation/lexicon`;
  - `get_lexicon`;
  - `change_lexicon`, a transaction that creates the doc when it is missing.
- **`app/services/pronunciation_dictionary.py`:**
  - `create` calls `add-from-rules`;
  - `set_rules` calls `{id}/set-rules`, which replaces every rule.

  Both take the shared rate-limit slot and retry. They are not booked, because no price is published.
- **Routes:**
  - `/lexicon/seed`: no provider call;
  - `/lexicon/terms`: makes a new version;
  - `/lexicon/sync`: creates or updates the dictionary. It is refused with `nothing_to_sync` before any term has an alias or IPA.

## Voice Bible per language

- **`with_language_voice`:**
  - sets the voice for one language, as a new version back to draft;
  - setting the main voice removes the entry, and the same voice is refused.
- **`language_voice`** returns that language's voice, else the main one.
- **`profile_ref`** carries `primaryLanguage` and `languageVoices` to the voice path.
- **References:**
  - `/reference` voices a 10–300-character line with the language's voice, its `language_code` and the dictionary.
  - The line is uploaded to `voice-bible/{scope}/{doc}/ref/{lang}-neutral-{digest}.mp3` and booked (`rc3_voice_reference`).
  - The new sample replaces the one of the same language and delivery, and is unapproved.
  - `/reference/approve` approves one sample.
- **`/voice`** takes `lang` for a per-language voice.

## UI

- **`PronunciationPanel`** (in the video step, with the flag): it shows the terms (term, language, read as, IPA) and lets the PD add or remove them. It has seed, save and sync buttons, and a status of not synced, synced v{n}, or behind. Sync and seed are disabled while edits are unsaved.
- **Voice Bible panel:** a voice select for each other language, a reference-sample maker (language and text), and approve on unapproved samples.
- **Clip card:** "Language: en + ko", and an amber "May be romanised Korean: oppa".

## Not done

- **Making a per-language voice with Voice Remix or the Voice Changer:** the PD picks one from the list.
- **IPA on eleven_v3 for Korean:** unverified, which is why aliases win.
- **The dictionary on Pipeline A:** its TTS calls pass no locators.
- **Measuring cross-language identity** (test 4) and term recognition (test 9): V5 and paid QA.

## Open points

- **Firestore read rules:** the client reads `series/{s}/pronunciation/lexicon` (or the project's). Check the rules before turning the gate on.
- **Dictionary limits per account:** not published. One dictionary per series is used.

## Verification

- **Backend:** full suite 3,947 passed; 8 failures, the same known environment failures as before. `tests/test_rc3_voice_language.py` (new, 14) covers:
  - romanisation flags;
  - the fallback language;
  - the TTS language code;
  - term checks and seeding;
  - rule order and boundaries;
  - locators across versions and syncs;
  - the TTS body;
  - `voice_plan` with the gate off and on (language voice, mixed line, no letters, no lexicon);
  - v3 and v2 options in request and cache;
  - language voices and references;
  - the lexicon routes (gate, seed, save, nothing to sync, create then set rules);
  - the reference route;
  - a per-language voice through `/voice`;
  - `prepare` giving the dictionary to the reference and fallback lines.

  V1 and V2 tests were updated for the new profile reference fields. Without options a request is exactly as before, so the older TTS-booking fakes still pass. Ruff is clean.
- **Frontend:** full suite 2,545 passed, including `PronunciationPanel.test.tsx` (new, 4) and new cases in the Voice Bible and clip tests. `tsc` and ESLint are clean, and the translations are valid.
- **QA (paid, valid ElevenLabs key), audit §11:**
  - **Test 4:** Korean → English → Korean lines of one character. STT in the detected language must meet CER ≤ 0.10 (ko) and WER ≤ 0.15 (en). Judge identity by ear now, and with similarity in V5.
  - **Test 9:** sync three coined terms. Check that STT recognises each term and that the PD hears the same reading in two episodes.
