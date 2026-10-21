# Intent: Character design ignores source facts

- **Author:** Rafi Ramadhan
- **Issue:** #968
- **Type:** bug
- **Status:** draft
- **Date:** 2026-10-20

## Problem
A user reported three defects in character design output. Verbatim: "Character design: decide gender from source pronouns (그녀/그), keep scene-specific states (wound, sweat) out of permanent features, and don't use _YOUNG IDs for present-day scenes."

No project id, character, or source line was provided; the stage where each was observed is unknown. Code reading shows a plausible cause for each:

1. **Gender ignores source pronouns.** The PropDesigner character-detect prompt (`src/app/api/generate_prop_sheet/detect/route.ts:435`) says "gender: Male or Female. 미정의 시 주인공과 반대 성별." There is no rule to read 그녀/그 from the source. The protagonist-opposite fallback (`:409`) applies whenever the prompt considers gender undefined.
2. **Scene-specific states leak into permanent features.** The IdConverter glossary prompt already excludes scene states and temporary injuries from variants (`mithril-backend/app/prompts/id_converter.py:55-67`). The detect prompt has no such rule for `description` or `variantVisuals` (`detect/route.ts:427,446`), so a wound or sweat in one clip can be written into the character's standing look.
3. **`_YOUNG` used for present-day scenes.** `id_converter.py:102` defines `_YOUNG` as the 18-29 age bracket, and `_PRESENT` only as middle-aged (30-55). A present-day 25-year-old therefore gets a `_YOUNG` ID, which reads as a past-timeline variant downstream.

Unverified: whether each defect reproduces on a real project.

## Proposed outcome
- A character whose source text uses 그녀 (or 그) for them is assigned female (or male) gender. The protagonist-opposite fallback applies only when the source gives no gendered pronoun or term.
- A wound, sweat, or other state tied to a single scene does not appear in a character's permanent description. Permanent traits (scar defined as a lasting trait) still do.
- A character shown only in the present-day timeline never receives a `_YOUNG` ID because of their age. `_YOUNG` is used only for a distinct earlier-timeline variant.
- Each outcome is checkable against a fixed set of source passages (see Measurement).

## Affected users and systems
- Users: PD, creator.
- Pipelines and project types: text-to-video and the webnovel-trailer types that run IdConverter and PropDesigner (SFW and NSFW).
- Stages: `IdConverter`, `PropDesigner` (character detect).
- Backend: IdConverter glossary prompt (`id_converter.py`). The detect route is frontend-only (`src/app/api/generate_prop_sheet/detect`).
- Data: existing projects keep old IDs and descriptions; only new conversions and detections change (same as #882). Whether a stale `_YOUNG` ID needs migration is an open question.
- Prompts: `id_converter.py` (backend lockfile, `python -m scripts.prompts lock`, version bump `v1` to `v2`); detect prompt only if it is registered in `lockRegistry.ts`, which is unchecked.

## Constraints
- Prompt text and version are bound by the lockfile; a changed prompt needs a version bump on that side.
- Do not change the `_CHILD/_PRETEEN/_TEEN/_YOUNG/_ADULT/_PRESENT/_ELDER` suffix vocabulary for past or future variants without checking every consumer of those IDs.
- Any new gate defaults OFF.
- Original-language dialogue and names stay as in the source (#899).

## Out of scope
- Changing the "opposite of protagonist" defaults for hair, eyes, outfit, expression, and personality.
- Migrating or rewriting IDs and descriptions on existing projects.
- Sheet image generation quality (see character-sheet memory notes).

## Measurement
No baseline exists. First step: take one. Run the glossary and detect stages on a small set of passages (gendered-pronoun characters, a character with a one-scene wound or sweat, a present-day 18-29 character) and record, per passage, the gender, any scene state in `description`, and the ID suffix. Compare after the prompt change.

## Open questions
- Which project and character did the reporter see this on? Which stage showed the wrong output? (Requester)
- Is there a GitHub issue to attach? (Rafi)
- Is `_YOUNG` ever correct for a present-day character, for example when the story is explicitly about a young adult's present and the PD relies on the suffix? (PD)
- Does any downstream consumer parse the ID suffix for meaning (age, timeline)? (Needs a code check before design.)
- Is the detect prompt in the frontend prompt lockfile? (Needs a code check before design.)
- Should a pronoun-less character with no gender cues still get the protagonist-opposite gender, or be left unset? (PD)
