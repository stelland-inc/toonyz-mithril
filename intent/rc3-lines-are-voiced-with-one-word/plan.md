# Plan: Audio V2, the Performance Director

Source: intent/rc3-lines-are-voiced-with-one-word/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_VOICE_PERFORMANCE_ENABLED` | off | the staging call writes `line` per speaker; lip-sync and speech timing voice the compiled delivery |

The compiler also needs `RC3_PERFORMANCE_ENABLED` and `RC3_SCENE_GRAPH_ENABLED`, because the data comes from them. Expressiveness is read from the Voice Bible profile when V1 is on; without it, the default (natural) applies.

## Staging (one call, versioned)

`RC3_VOICE_TEXT` is appended to the staging prompt. There are two new templates, each v1 and locked (63 templates):
- `rc3_staging_performance_voice`;
- `rc3_staging_performance_transitions_voice`.

`staging_bundle(performance, transitions, voice)` uses them only with performances.

Each performance gains a required `line`. It is `null`, or an object with:
- `addressee`: an id, `self` or `all`;
- `conceal`: a nuance or null;
- `pace`: slow, normal or fast;
- `loudness`: whisper, soft, normal, loud or shout.

The existing `intent` is the line's intention. A speaker's start and end nuances are also the line's start and end.

## Compiler: `app/core/rc3_voice_performance.py` (pure)

**Segments.**
- The line splits into sentences.
- A single sentence that changes emotion splits at its last comma, or in the middle when it has 4 or more words.

**Emotion per segment.**
- Start → end.
- A reaction (`reacts_to`) changes after the first segment.
- A gradual shift changes at the middle.
- One segment that cannot split keeps the start, or the end for a reaction.

**Tags per segment,** in this order:
1. emotion: `tts_tag(nuance, intensity)`, the batch 7 map;
2. leak of the hidden feeling, by its family: fear gives "voice trembling slightly", anger "tense", cry "voice catching", and so on;
3. loudness: whispers, softly, loudly or shouting;
4. vocal condition from the scene state after the shot (`rc3_scene_graph.condition_of`): in pain, out of breath, weakly, shivering, slurring or hoarse. At most two.

A segment whose tag set equals the previous one's is written without tags. Tags go inline before their segment: `[calm] It is fine. [panicked] Run!`

**Settings.**
- `speed`: 0.9 for slow, 1.1 for fast.
- `stability`: from the profile's expressiveness:
  - robust gives 1.0;
  - creative gives 0.0, at intensity 4 or more;
  - natural sends nothing.
- `voice_settings` is sent only when one of these applies, so an undirected line keeps the voice's own settings.

**Seed.** The first 32 bits of SHA-256 over (voice, model, spoken text, settings).

**Key.** `perf1:` plus a hash of (spoken text, settings, seed). It is the line's tag for the TTS cache and the clip's input digest, so a new delivery is a new line and an unchanged one is reused.

**No direction.** `None` when there is no performance and no condition.

## Voice path

- **`tts.synthesize_dialogue`** takes `voice_settings` and `seed`, sent only when given. Every other caller's request is unchanged.
- **`rc3_lipsync.line_delivery`** compiles a line with the gates.
  - **`prepare`** uses it unless the PD set a delivery tag for the job; the PD tag wins, as before.
  - **`measure_lines`** (batch 10) uses the same delivery, so the clip reuses the measured line.
- **`v3_line(delivery=…)`** voices `delivery.spoken` with the settings and seed. The text without tags stays the reference for the word check.
- **The clip** stores `lipsyncDelivery`: spoken, segments, voiceSettings, seed, key and sources.

## Voice Bible (V1)

- **Profile:** the profile gains `voice.expressiveness` (robust, natural or creative). It is set through `/traits` (`with_traits`), and is not a new version because the voice itself is unchanged.
- **Reference:** `profile_ref` carries it to the compiler.

## UI

- **Staging panel:** each speaker's line reads "(to X · pace · loudness) [hides nuance]".
- **Clip card:** "Voice delivery: [calm] Wait. [panicked] Run! (speed 1.1)".
- **Voice Bible panel:** an expressiveness select.
- **Translations:** `rc3_voice_expressiveness*`, `rc3_staging_line*` and `rc3_video_delivery`.

## Not done

- **`previous_text` / `next_text`:** unavailable on eleven_v3 (request stitching).
- **`voice_settings` on eleven_v3:** the API reference gives no range for v3. The rule is kept narrow:
  - `stability` only at 0.0, 0.5 or 1.0;
  - `speed` only at 0.9 or 1.1.

  Whether v3 honours them, and how much identity moves, is QA test 2.
- **Tags inside one sentence:** a mid-sentence tag can be read aloud by v3. The word check then fails, and V0's mismatch fallback ships the clip.
- **Emphasis and pause timing (`emphasis`, `pauseBeforeMs` in audit §7.2):** not compiled. Ellipses would change the text the word check compares against.

## Verification

- **Backend:** full suite 3,933 passed; 8 failures, the same known environment failures as before. `tests/test_rc3_voice_performance.py` (new, 14) covers:
  - segments;
  - gradual, sudden and single-segment shifts;
  - the leak, loudness and condition tags;
  - settings by pace and expressiveness;
  - seed and key stability;
  - nothing to direct;
  - staging bundle templates and the `line` schema;
  - `condition_of`;
  - the `line_delivery` gate;
  - the TTS body only when given;
  - `v3_line` voicing the delivery under its own cache key;
  - `prepare` with and without a PD tag;
  - speech timing using the same delivery;
  - expressiveness on the profile.

  The prompt lock was regenerated (+2 entries only). Ruff is clean on the new files.
- **Frontend:** full suite 2,539 passed; `tsc` and ESLint are clean, and the translations are valid.
- **QA (paid, with a valid ElevenLabs key), audit §11:**
  - **Test 3:** stage a scene that goes normal → surprise → panic. Check that the tags match the plan, and that the PD puts three clips in order blind.
  - **Test 2:** the same character in six deliveries, with natural and creative. Check identity by ear now, and similarity in V5.
  - **Test 5:** one line in different deliveries.
  - **Check:** how many lines fall back because a tag was read aloud.
