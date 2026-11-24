# Plan: Audio V1, the Series Voice Bible

Source: intent/rc3-voices-have-no-identity/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_VOICE_BIBLE_ENABLED` / `NEXT_PUBLIC_RC3_VOICE_BIBLE_ENABLED` | off | lip-sync and speech timing take the profile's voice; the routes; the panel; Pipeline A's sync |
| `RC3_VOICE_DESIGN_ENABLED` / `NEXT_PUBLIC_RC3_VOICE_DESIGN_ENABLED` | off | the two paid Voice Design routes and their panel section (needs the Bible gate too) |
| `RC3_VOICE_DESIGN_MODEL` | `eleven_ttv_v3` | `eleven_multilingual_ttv_v2` is the other value the API takes |
| `RC3_VOICE_DESIGN_USD_PER_CALL` | 0.25 | estimate booked per design call; the provider publishes no price |

With the Bible gate on, it takes precedence over `RC3_SERIES_VOICES_ENABLED` (batch 8).

## Profile

**Where it lives:**
- `series/{s}/voiceBible/{sha1(characterKey)}` for a project in a series;
- `projects/{p}/voiceBible/...` for a project without one.

**What it holds:** a subset of audit §7.1.
- **Identity:** `characterKey`, `masterId`, `displayName`, `names[]`, `variantIds[]`, `projectIds[]`, `role`.
- **Approval:** `status` (draft | approved), `version`, `approvedBy`, `approvedAt`, `approvedVersion`.
- **Voice:** `{provider, providerVoiceId, origin: premade|designed, model}`, plus `source`, which records where the first voice came from.
- **Description:** `traits{…}`, `languages{primary, secondary[]}`, `references[]`, `history[]`.
- **Voice Design:** `designPreviews[]` and `design{description, text, by, at}` while a design is open.

`voice.settings`, `seedPolicy`, the pronunciation lexicon and `storyEvolution` are left for V2 and V3.

## Changes

1. **`app/core/voice_bible.py`** (new, pure).
   - **Keys:** `doc_id`, `match_master` (exact name or alias, else unique containment; ambiguous gives None, as in #834) and `character_key`.
   - **Lookup:** `find_profile` tries the key, then a unique variant id, then a unique name.
   - **Seeding:** `new_profile` makes a draft, v1, with the glossary's gender and life stage as traits. `usage_union` returns the ids and names a profile has not seen yet.
   - **Voice changes:** `with_voice` makes a new version and returns the profile to draft. It also writes a history entry, clears the approval and drops open previews. The same `(voice, model)` is refused.
   - **Approval:** `approve` and `conflict` refuse a shared voice when either profile is a main character, and stamp the reference samples.
   - **Description:** `with_traits` keeps known keys and checks the languages. `design_description` uses the PD's text, else builds one from the traits; it must be 20–1,000 characters.
   - **Voice Design:** `preview_text`, `with_previews`, `picked_preview` and `designed_reference`.
2. **Store** (`Rc3RunService`):
   - `voice_bible_scope`;
   - `list_voice_profiles`;
   - `create_voice_profile`, an atomic create that returns the stored profile on a race;
   - `note_voice_profile_use` (ArrayUnion);
   - `change_voice_profile`, a transaction applying a pure change.
3. **`app/workers/handlers/rc3_voices.py`** (new).
   - **`resolve`** finds the profile, or creates a draft seeded in this order:
     1. from the old cast;
     2. else from the master's `voiceId`;
     3. else from `pick_voice`, which avoids voices the Bible and the cast already use.

     It notes new ids and names on the profile, and returns None on any error.
   - **`seed_all`** makes one draft per glossary character.
   - **`master_profile`** serves Pipeline A.
4. **`rc3_lipsync.choose_voice`** picks the Bible voice with its gate, else the batch 8 cast with its gate, else the hash.
   - `prepare` and `measure_lines` use it.
   - `Prepared.voice_profile` is stored on the clip as `lipsyncVoice.profile` (`{key, docId, version, status, model}`).
   - The clip's input digest already includes the voice id, so a new voice re-renders a clip and an approval does not.
5. **`app/services/voice_design.py`** (new).
   - `design_previews` calls `POST /v1/text-to-voice/design`; `create_voice` calls `POST /v1/text-to-voice`.
   - Both take the shared rate-limit slot and retry.
6. **Routes** (`/api/v1/rc3-voice-bible`, behind the RC3 kill switch and the Bible gate):
   - `/seed`;
   - `/voice` (by `doc_id`, or by `master_id` for Pipeline A);
   - `/traits`;
   - `/approve`;
   - `/design` and `/design/pick`, which also need the design gate.

   **On a design call:**
   - The previews go to S3 at `voice-bible/{scope}/{doc}/design/{id}.mp3`.
   - Each call is booked as an estimate (`rc3_voice_design`).

   **On a pick:**
   - The picked preview becomes the voice, with origin `designed`.
   - Its preview is kept as the first reference sample.
   - The unpicked previews are reported to the provider as played but not selected.
7. **Frontend.**
   - **Shared code:**
     - `src/lib/rc3/rc3VoiceBible.ts` holds the flags and `callVoiceBible`;
     - the proxy is `src/app/api/rc3-voice-bible/orchestrator/route.ts`;
     - the read-only subscription is `services/firestore/rc3VoiceBible.ts`.
   - **`VoiceBiblePanel`** replaces `VoiceCastPanel` in the video step with the flag on. It has:
     - seed, with counts;
     - per character: status and version, a voice select and approve;
     - details: traits, primary language, references, history newest first, and Voice Design previews with pick.
   - **Pipeline A:** `handleSetCharacterVoice` also sends a master-linked pick to the Bible, best-effort.
   - **Translations:** `rc3_voice_bible_*` and `rc3_voice_trait_*`.

## Decisions

- **The key prefers the series master** over the glossary id or name, because ids and names drift between episodes and the master is the series' own record (#984).
- **Writes go through the backend.** The client only reads. This keeps versions and the shared-voice check in one place and avoids depending on Firestore rules for client writes.
- **A draft voice is still used to render.** Blocking renders on approval would stop every run until the PD acts. The clip records the profile's status, so drafts can be found later.
- **Approval's shared-voice check reads the other profiles outside the transaction.** Two PDs approving two characters with one voice at the same moment could both pass. That race is judged unlikely, and it is noted here.
- **The old `rc3VoiceCast` is not migrated in bulk.** It is read when a draft is seeded and is otherwise left alone.

## Not done

- **Cloning (IVC/PVC):** needs a consent record, and never from a minor's recording.
- **`voice_settings`, seed and per-profile TTS model:** V2. `voice.model` is recorded but not enforced.
- **Per-language references and the pronunciation lexicon:** V3.
- **Similarity against references:** V5. Tests 1 and 12 need paid audio.
- **Retire or merge profiles:** a wrong match (for example, two masters that should be one) is fixed by hand today.

## Open points

- **Firestore read rules:** the client needs to read `series/{s}/voiceBible` and `projects/{p}/voiceBible`. These rules are not in this repo, so check them before the gate is turned on.
- **Voice slots:** designed voices take custom voice slots on the ElevenLabs plan.
- **Voice Design price:** not published; the estimate needs checking against the account's usage page after the first call.

## Verification

- **Backend:** full suite 3,917 passed; 8 failures, the same known environment failures as before. `test_rc3_clip_lipsync` now expects `lipsyncVoice.profile`. `tests/test_rc3_voice_bible.py` (new, 17) covers:
  - keys and ambiguous joins;
  - lookup after a rename, with and without a series;
  - drafts seeded from cast, master and pool, with distinct voices;
  - seeding is idempotent;
  - versions, same-voice refusal and model change;
  - shared-voice approval;
  - traits and languages;
  - design description;
  - `choose_voice` precedence;
  - `prepare` keeps the profile;
  - routes: the gates, voice and approve, Pipeline A's master pick, design with upload and booking, and pick to a designed version.

  Also: the gate test lists the new prefix, and ruff is clean on the new files.
- **Frontend:** full suite 2,537 passed, including `VoiceBiblePanel.test.tsx` (new, 5). `tsc` and ESLint are clean, and the translations are valid. The panel was not opened in a browser: it needs the flag at build time, a project with a glossary and a running backend.
- **QA (needs a valid ElevenLabs key; paid):**
  1. Seed drafts in an ep.1 project of a series. Check:
     - one profile per character;
     - main characters have distinct voices.
  2. Make ep.2 of the same series, where the glossary spells a name differently. The same profile and voice are used.
  3. Design voices for one main character (one paid call), pick one, approve it, and render one line with it.
  4. Record the test 1 and test 12 baselines (audit §11).
