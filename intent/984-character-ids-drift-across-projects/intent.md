# Intent: Character IDs drift across projects of the same IP

- **Author:** Rafi Ramadhan
- **Issue:** #984 (under epic #979, RC3; related #832 canon)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-10-29 (revised 2026-11-06: RC3 is the main pipeline and the first consumer)

## Problem
The same character gets a different ID in every project made from the same IP, so nothing that is keyed by character ID can be joined across episodes.

Cause, from code: the glossary job (`mithril-backend/app/workers/handlers/id_converter_generation.py`) creates every ID from scratch per project. It stores `series_id` but does not read anything from earlier projects.

**RC3 inherits the drift unchanged.** RC3 prompt 01 receives the glossary and reuses its IDs (`app/core/rc3_script.py` `build_source_bundle`; `01_story_understanding.txt:3`). The script, the sheets step and the direction all carry those IDs, and every character asset is keyed by them (`CHAR:` + prop `name`, `app/core/rc3_direction.py` `build_assets`). On RC3 a drifting ID means:
- a new character sheet per project for the same person (`rc3-sheets`), with no way to reuse the last episode's sheet, reference images (#1000) or style anchors (#1002);
- frames and clips of one person drawn from different sheets across episodes.

Within one project RC3 is stable: two pairs of same-text reruns gave identical character IDs (sandbox, 2026-11-06).

Evidence.

Glossary audit, sandbox 2026-10-29 (read-only; 81 projects, 61 with an IdConverter glossary; IP groups inferred from at least two shared character names, 8 groups, mostly reruns of one source file):
- A character that appears in more than one project of a group gets the same set of variant IDs in **6 of 97** cases.
- Spelling drifts: `C_TAESEOB` / `C_TAESEOP`, `C_DOKYEOM` / `C_DOGYEOM` / `C_DOGYUM`, `C_YOONJAE` / `C_YUNJAE`, `C_ROSALYN` / `C_ROZALIN`. One ID was malformed: `id_C_JUYEON_PRESENT`.
- The age suffix drifts for the same text: 나린 is `CHILD+PRESENT` in 13 projects and `CHILD+YOUNG` in 2. 수완 is `_YOUNG` in 6 and `_PRESENT` in 5.
- The glossary name itself drifts: 수완 / 이수완, 은호 / 백은호, 태섭 / 윤태섭.

RC3 story packs, sandbox 2026-11-06 (read-only; 6 projects, 11 RC3 runs), same character in two projects of one IP:

| Character | Project A | Project B |
|---|---|---|
| 유라 | `C_YOORA_PRESENT` | `C_YURA_PRESENT` |
| 민준 | `C_LEEMINJUN_PRESENT` | `C_MINJUN_PRESENT` |
| 윤재 | `C_CHOI_YUNJAE_PRESENT` | `C_CHOI_YOONJAE_PRESENT` |
| blond man | `C_BLONDE_MAN_PRESENT` | `C_BLOND_HAIRED_MAN_PRESENT` |
| 이사벨 | `C_ISABEL_PRESENT` | `C_ISABELLE_PRESENT` |
| 블레미르 | `C_BLEMIRE_PRESENT` | `C_BLAIRMIR_PRESENT` |
| 한여름 in 한겨울's body | `C_HANYEOREUM_IN_HANGYEOUL_BODY_PRESENT` | `C_HANGYEOUL_AFTER_ACCIDENT_YEORUM_BODY` |

The body-swap pair does not only differ in spelling: the two IDs name the swap from opposite sides.

Other effects (both pipelines): the series canon (#828/#832, `master ⊕ override`) has no stable key to join on. Per-character data (embeddings, adaptation pairs #733, `characterDirectingNotes` in the series video guide, `canonicalIds` on the master, voice choice) is split across spellings. A producer cannot rely on `C_X` meaning the same person in episode 3 and episode 7.

Offline test of one candidate rule (deterministic romanization of the full Korean name plus a fixed age list): matching sets rose from 6/97 to 29/97. The name part matched 97/97. Of the 68 still differing, 49 came from missing or ambiguous age tokens (`_YOUNG`, or none at all, as in `C_ARIN_ACTRESS`), 17 from runs choosing different ages, and 2 from a different number of variants. Spelling alone is therefore not enough. Scripts and data are in a session scratchpad (not tracked); they need re-running for the spec.

Series membership: #986 (closed 2026-10-30) brought back the series picker; a project now picks an existing series, a new one, or Standalone at creation. RC3 project types join the same series as their base type (`fromRc3ProjectType`, `config/projectTypes.ts:701`), so RC3 and older projects of one IP can share a series.

## Proposed outcome
- Two projects of the same series give the same **named** character the same identity ID, whenever the glossary was created after this change ships. Checkable on RC3: the same person has the same `CHAR:` ID in the story packs, scripts and sheets of two projects of one series. Role-only characters (의사, 사장님, guards) may keep separate IDs: they are often different people per episode, and a wrong merge is worse than a miss.
- An exact match on the Korean name joins automatically. The PD is asked only when it is unsure: short vs full name (수완 / 이수완) and the spelling of foreign names. A joined pair can be undone as "different person".
- One person has one identity ID, even when the source calls them by a short name in one episode and a full name in another.
- Two different people never share an identity ID, including look-alike cases: same role name (사장님), or a body swap (한여름 in 한겨울's body, `unnie_01-05`).
- Per-project appearance (sheet, costume, art style) can still differ under the same identity. One project's look does not leak into another.
- Existing projects keep loading and rendering with their current IDs.

## Affected users and systems
- Users: PD (confirms identity and spelling), creator.
- Pipelines and project types: text-to-video types that run IdConverter. First consumer: RC3 (`text-to-video-rc3`, `webnovel-trailer-rc3`). Also the older chain (`text-to-video`, `text-to-video-nsfw`, `webnovel-trailer`, `webnovel-trailer-nsfw`). Anime-bg variants are being deprecated. Image-to-video character IDs are not covered by this audit.
- Stages: `IdConverter` (glossary, where the ID is made). RC3: `rc3-script` (prompt 01 copies the IDs), `rc3-sheets`, `rc3-direction`, `rc3-storyboard`, `rc3-video` (all keyed by `CHAR:` IDs). Older chain: `PropDesigner`, `StoryAdaptation`, `WebnovelStoryboardGenerator`, `DirectionAnalysis`, `ImageGenerator`, `WebnovelTrailer`.
- Backend: `id_converter_glossary` and `id_converter_batch` jobs; series registry (`LocationRegistryService`, `firestore.py`, being extended by #985); `character_canon.py`, `series_video_guide` (older chain only).
- Data: `projects/{id}/idConverter/data.glossary`, `projects.seriesId`, `projects/{id}/rc3Runs` (story packs, read for measurement), `characterMasters/{seriesId}/characters` (`canonicalIds`), `seriesVideoGuides/{seriesId}`. Old glossaries, IDs and RC3 runs must still load.
- Prompts: likely `app/prompts/id_converter.py` (backend lockfile, version bump). RC3 package prompts are not edited.

## Constraints
- Existing projects' IDs are already used in sheets, frames and prompts, so they must keep working as they are.
- New gates default OFF.
- The age part of the ID follows #968's accepted rule as it stands (`_PRESENT` never `_YOUNG`; spec and plan accepted). #984 does not define a second age vocabulary; if #968's audit later changes the rule, #984 follows it.
- Must work with the Korean-original glossary from #882 (IdConverter tags names only; it no longer translates).
- One series registry for characters and places. #985 child 3 is adding a Korean-name key to the location registry; character IDs reuse that design rather than build a second registry.
- RC3 package files (`app/prompts/rc3/`) are checksum-locked and are not edited; the fix lands upstream, in the glossary, so RC3 needs no change of its own.
- Merging two names into one person must never happen automatically when it is uncertain. A wrong merge corrupts the canon of both characters.
- Originator suggests (for design, not decided):
  - Build the name part of the ID from the full Korean name with standard Revised Romanization, done in code rather than by the LLM.
  - Have the PD spell foreign names once per IP.
  - Fix the age-variant list per IP from episode 1.
  - Keep old IDs as aliases of the canonical ID.
  - Let the PD confirm merges where one name contains the other.
  - The offline test showed that splitting a 3-syllable name into surname + given name breaks foreign names: 제이콥 becomes `JE_IKOP`.

## Out of scope
- Rewriting IDs on existing projects.
- Appearance consistency of sheets and frames across projects (identity only, not look).
- Reusing a previous episode's RC3 sheets, reference images or style anchors. A stable ID makes that possible; building it is a separate change.
- RC3 reading the series character canon (`master ⊕ override`). RC3 does not read it today; wiring it in is a separate change.
- Characters the glossary misses entirely (#1013 shows them on RC3; making IdConverter catch them is separate).
- Location IDs (#985).
- Image-to-video and video-to-video character handling.

## Measurement
Baselines:
- Glossary, sandbox 2026-10-29: 6/97 identical ID sets across projects of the same inferred IP.
- RC3 story packs, sandbox 2026-11-06: the seven cross-project pairs above; no same-text drift within a project.

Both use inferred IP groups, because no sandbox project had `seriesId` when they were taken. Sandbox is enough to prove the problem: the cause is in code that prod runs unchanged (fresh IDs per project, no seeding). No prod audit before design. First steps:
- Re-run both audits as tracked scripts.
- Count projects with a `seriesId` on sandbox since #986.

After the change, on new sandbox projects of one series:
- identical identity IDs per named character, in the glossary and in RC3 story packs;
- wrong merges (different people, one ID), which must be zero;
- PD confirmations per episode, to measure the producer's workload.

## Open questions
Answered 2026-11-06 (Rafi):
1. Epic: under #979 (RC3), with #832 (canon) linked as related.
2. Age rule: adopt #968's accepted rule as it stands; do not wait for its audit.
3. Success target: named characters. Role-only characters may keep separate IDs.
4. PD load: only when unsure. Exact Korean-name matches join automatically; the PD confirms short/full name pairs and foreign spellings, with a "different person" undo.
5. Prod rate: not measured. Sandbox proves the problem because the cause is in code prod runs unchanged; the after-change check runs on sandbox.

Still open, for the spec (code check, no one to ask):
- Does any older-chain consumer parse the ID string for meaning (age, timeline)? RC3: no. Its code reads only the `CHAR:` / `ITEM:` / `BG:` asset prefix (`asset_kind`, `app/core/rc3_binding.py:48`) and never the age or name parts (checked 2026-11-06).
