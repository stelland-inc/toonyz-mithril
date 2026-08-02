"""Series Video Guide — pure logic (issue #702, spec Part A).

No I/O, no genai, no credits. Consumed by the Series Video Guide chained call
in `app.workers.handlers.story_splitter_generation` and by the (separate)
regeneration route.
"""

import logging

from app.core.direction_analysis_qa import _STILLNESS_EXCEPTION_RE, _strip_annotation
from app.prompts.direction_analysis import (
    ANTISLOP_EN,
    ANTISLOP_KO,
    ANTISLOP_STILLNESS_TERMS_EN,
    ANTISLOP_STILLNESS_TERMS_KO,
)

logger = logging.getLogger(__name__)

# Reuse the Antislop banlist, not reimplement it — single source of truth stays
# app.prompts.direction_analysis (see that module's docstring).
_ANTISLOP_EN_TERMS = [_strip_annotation(t) for t in ANTISLOP_EN]
_ANTISLOP_KO_TERMS = [_strip_annotation(t) for t in ANTISLOP_KO]
_ANTISLOP_STILLNESS_EN = {_strip_annotation(t) for t in ANTISLOP_STILLNESS_TERMS_EN}
_ANTISLOP_STILLNESS_KO = {_strip_annotation(t) for t in ANTISLOP_STILLNESS_TERMS_KO}


def build_glossary_summary(glossary: list[dict]) -> str:
    """Compact "characterId: name (type/role) — description" list, one line per
    glossary variant.

    `characterDirectingNotes` (A.1) is keyed by the glossary **variant id**
    (e.g. `LEON_PRESENT`), not the entity's free-text name, so the summary fed
    to the model must expose those ids directly rather than just names.
    """
    lines: list[str] = []
    for entity in glossary or []:
        if not isinstance(entity, dict):
            continue
        name = entity.get("name") or ""
        entity_type = entity.get("type") or ""
        role = entity.get("role") or ""
        for variant in entity.get("variants") or []:
            if not isinstance(variant, dict):
                continue
            variant_id = variant.get("id")
            if not variant_id:
                continue
            description = variant.get("description") or ""
            lines.append(f"{variant_id}: {name} ({entity_type}/{role}) — {description}")
    return "\n".join(lines)


def sample_episode_slices(parts: list, max_chars_per_part: int = 800) -> str:
    """One prose slice per episode/part, NOT a single head-truncated blob.

    Load-bearing anti-head-bias sampling rule (spec A.2). Pass-0 truncates to
    `source_text[:4000]` which is head-biased — openings are unrepresentative
    (prologue, worldbuilding, the calm register before the story establishes
    itself). One slice per part covers the whole story and scales with the
    series instead of reproducing the same bias at larger size.

    `parts` is the `StorySplitterPart`-shaped list produced by the splitter
    (list[dict] or list[pydantic model], both handled) — each part exposes a
    `.text` field and, on the `EPISODE_AUTO_SPLIT_ENABLED` path, a
    `.cliffhangerSentence`.

    The cliffhanger is appended when present because it is free (A.2): the
    episode-split planner already picked it as that episode's emotional peak,
    so it supplies the one high-tension line a head slice is least likely to
    contain — the exact register the guide needs and the head is worst at.
    """
    slices: list[str] = []
    for i, part in enumerate(parts or []):
        if isinstance(part, dict):
            text = part.get("text") or ""
            cliffhanger = part.get("cliffhangerSentence") or ""
        else:
            text = getattr(part, "text", "") or ""
            cliffhanger = getattr(part, "cliffhangerSentence", "") or ""
        text = text.strip()
        if not text:
            continue
        block = f"--- Episode {i + 1} sample ---\n{text[:max_chars_per_part]}"
        cliffhanger = cliffhanger.strip()
        if cliffhanger:
            block += f"\n[감정 정점 / 클리프행어] {cliffhanger}"
        slices.append(block)
    return "\n\n".join(slices)


def lint_banned_terms(text: str) -> list[str]:
    """Scan a plain text string for Antislop banned terms.

    Applies the same "camera holds fixed while [micro-action]" stillness
    exception `evaluate_antislop_qa` (`app.core.direction_analysis_qa`) uses
    for clip fields. Deliberately does NOT call `evaluate_antislop_qa` itself
    — it expects `list[dict]` clip-shaped input with specific field names,
    and this needs to scan a single free-text string
    (`directingPhilosophy` / `worldTone`).
    """
    if not text:
        return []
    text_lower = text.lower()
    exception_present = bool(_STILLNESS_EXCEPTION_RE.search(text))
    violations: list[str] = []
    for term in _ANTISLOP_EN_TERMS:
        if term in _ANTISLOP_STILLNESS_EN and exception_present:
            continue
        if term.lower() in text_lower:
            violations.append(term)
    for term in _ANTISLOP_KO_TERMS:
        if term in _ANTISLOP_STILLNESS_KO and exception_present:
            continue
        if term in text:
            violations.append(term)
    return violations


def _character_notes_to_dict(raw: object) -> dict[str, str]:
    """Gemini's array-of-`{character_id, note}` -> `{characterId: note}` dict
    (A.1 schema). Structured `response_schema` cannot emit an arbitrary-keyed
    object directly, so the model produces an array and this converts it."""
    if isinstance(raw, dict):
        # Already a dict (e.g. a caller passing normalized input through again).
        return {str(k): str(v) for k, v in raw.items() if k and v}
    result: dict[str, str] = {}
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            char_id = item.get("character_id") or item.get("characterId")
            note = item.get("note")
            if char_id and note:
                result[str(char_id)] = str(note)
    return result


def normalize_guide_output(raw: dict, fallback_genre: str) -> dict:
    """Raw snake_case Gemini JSON -> camelCase Firestore-ready dict (A.1 schema).

    Lints `directingPhilosophy` / `worldTone` for banned Antislop terms and
    logs a warning on hits. Never fails/blocks generation on a lint hit — the
    banned-word discipline this buys is enforced deterministically downstream
    (#703's `prohibitions` lint on generated prompt text); this is
    observability at generation time only.
    """
    raw = raw or {}
    directing_philosophy = str(raw.get("directing_philosophy") or "").strip()
    world_tone = str(raw.get("world_tone") or "").strip()

    for field_name, value in (
        ("directingPhilosophy", directing_philosophy),
        ("worldTone", world_tone),
    ):
        violations = lint_banned_terms(value)
        if violations:
            logger.warning(
                "[SERIES-VIDEO-GUIDE] %s contains banned Antislop term(s): %s",
                field_name, violations,
            )

    return {
        "seriesTitle": str(raw.get("series_title") or "").strip(),
        "genre": str(raw.get("genre") or fallback_genre or "").strip(),
        "directingPhilosophy": directing_philosophy,
        "worldTone": world_tone,
        "recurringVisualMotifs": [
            str(m) for m in (raw.get("recurring_visual_motifs") or []) if m
        ],
        "characterDirectingNotes": _character_notes_to_dict(raw.get("character_directing_notes")),
        "prohibitions": [str(p) for p in (raw.get("prohibitions") or []) if p],
    }
