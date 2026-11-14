# Plan: no IDs in provider text, one person-guard rule set

Source: intent/rc3-ids-are-drawn-as-lettering/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`)
Date: 2026-11-14

## Settings

None. Both changes are ungated bug fixes. Removing metadata from provider text never changes what a shot asks for.

## Changes

| File | Change |
|---|---|
| `mithril-backend/app/core/provider_text.py` (new) | `find_ids`, `harvest_names`, `names_for`, `clean`, `label`. |
| `mithril-backend/app/workers/handlers/rc3_frame_generation.py` | The sent prompt and the reference labels pass through `provider_text` last. The consistency-only `strip_ids` call goes, because the boundary covers every mode. |
| `mithril-backend/app/workers/handlers/rc3_clip_generation.py` | The Seedance prompt passes through `provider_text.clean`. |
| `mithril-backend/app/core/person_exclusion_rules.json` (new) | Keywords, negation grammar, benign idioms. |
| `mithril-backend/app/core/person_exclusion.py` | Reads the rule file. List negations, plurals and benign idioms now match the TS guard. |
| `src/lib/ai/personExclusion.ts` | Imports the same rule file. |
| `mithril-backend/tests/fixtures/person_exclusion_golden.json` (new) | 16 shared cases. |
| `mithril-backend/tests/test_provider_text.py` (new) | The 11-13 printed label; names or kind words; other words untouched; name priority; labels; VIS-T05 (no ID in prompt or labels, consistency on and off, no graph). |
| `mithril-backend/tests/test_person_exclusion.py` (new), `src/lib/ai/__tests__/personExclusion.test.ts` | The golden list in both languages (VIS-T01). |

## Verification

- **Tests:** pytest for provider text, person guard, frame, clip, storyboard and profile (all passed). vitest for `personExclusion` (16 passed).
- **Pending (paid, by the PD):** VIS-T06 / VIS-T09 (draw keyframes and OCR them for IDs and English UI text).
