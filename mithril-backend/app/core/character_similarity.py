"""Appearance-based similarity scorer for character identity resolution.

Produces the confidence score `_resolve_identity` (character_labeling.py) uses to
flag re-appearing characters for human review. Never auto-merges — see CR-1 in
docs/character-runtime-leftover-issues.md.

Weights (docs/character-runtime-divergence-reconciliation.md — corrected from the
plan's original, which over-weighted volatile per-episode attributes):
    face (embedding, CR-2 fallback)        35
    narrative context (alias/role/co-cast) 25
    body proportion / height               20
    hair shape                             10
    costume / accessory                    10

The face term only activates when BOTH sides carry an embedding. That is an
image-input scenario: the master has a reference image, but a character extracted
from prose (the current text pipeline) has no image to embed, so the face term is
inert there and its weight-35 redistributes across the text features. Face-based
matching is wired on for the image pipeline as a follow-up (#532); this scorer is
already ready for it — it needs both operands, nothing more.
"""

from __future__ import annotations

from difflib import SequenceMatcher
from typing import Any

FEATURE_WEIGHTS: dict[str, float] = {
    "face": 35,
    "context": 25,
    "body": 20,
    "hair": 10,
    "costume": 10,
}


def score(extracted: dict[str, Any], master: dict[str, Any]) -> dict[str, Any]:
    """Score an extracted episode character against a master character.

    Returns {"score": float 0-1, "breakdown": {feature: {"weight", "score"}}}.
    Only features with an actual signal on both sides are included in the
    breakdown and contribute to the final score; missing features (most
    commonly "face", until CR-2 ships embeddings) drop out and their weight
    is redistributed across the rest.
    """
    raw_scores: dict[str, float | None] = {
        "face": _face_feature_score(extracted, master),
        "context": _context_feature_score(extracted, master),
        "body": _text_feature_score(
            extracted.get("appearance"), _master_attribute(master, "appearance")
        ),
        "hair": _text_feature_score(
            extracted.get("traits"), _master_attribute(master, "visual_traits")
        ),
        "costume": _text_feature_score(
            extracted.get("clothing"), _master_attribute(master, "clothing")
        ),
    }

    active = {name: value for name, value in raw_scores.items() if value is not None}
    if not active:
        return {"score": 0.0, "breakdown": {}}

    active_weight_total = sum(FEATURE_WEIGHTS[name] for name in active)
    rescale = 100 / active_weight_total if active_weight_total else 0

    breakdown: dict[str, dict[str, float]] = {}
    total = 0.0
    for name, value in active.items():
        effective_weight = FEATURE_WEIGHTS[name] * rescale
        breakdown[name] = {"weight": round(effective_weight, 2), "score": round(value, 4)}
        total += effective_weight * value

    return {"score": min(total / 100, 1.0), "breakdown": breakdown}


def _face_feature_score(extracted: dict[str, Any], master: dict[str, Any]) -> float | None:
    """Cosine similarity between face embeddings, when both sides have one.

    No embedding pipeline exists yet (CR-2 dependency) — extractor/master both
    lack the field today, so this always returns None and the weight
    redistributes to the text-based features below.
    """
    extracted_embedding = extracted.get("face_embedding")
    master_embedding = master.get("face_embedding") or master.get("faceEmbedding")
    if not extracted_embedding or not master_embedding:
        return None
    return _cosine_similarity(extracted_embedding, master_embedding)


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(y * y for y in b) ** 0.5
    if norm_a == 0 or norm_b == 0:
        return 0.0
    similarity = dot / (norm_a * norm_b)
    return max(0.0, min(similarity, 1.0))


def _context_feature_score(extracted: dict[str, Any], master: dict[str, Any]) -> float | None:
    """Narrative-context signal: alias overlap + role continuity + co-cast overlap."""
    signals: list[float] = []

    alias_score = _alias_overlap_score(extracted, master)
    if alias_score is not None:
        signals.append(alias_score)

    role_score = _role_continuity_score(extracted, master)
    if role_score is not None:
        signals.append(role_score)

    co_present_score = _co_present_overlap_score(extracted, master)
    if co_present_score is not None:
        signals.append(co_present_score)

    if not signals:
        return None
    return sum(signals) / len(signals)


def _alias_overlap_score(extracted: dict[str, Any], master: dict[str, Any]) -> float | None:
    extracted_name = str(extracted.get("name") or "").strip()
    aliases = master.get("aliases") or []
    if not extracted_name or not isinstance(aliases, list) or not aliases:
        return None

    best = 0.0
    for alias in aliases:
        alias_text = str(alias or "").strip()
        if not alias_text:
            continue
        best = max(best, SequenceMatcher(None, extracted_name.casefold(), alias_text.casefold()).ratio())
    return best if best else None


def _role_continuity_score(extracted: dict[str, Any], master: dict[str, Any]) -> float | None:
    extracted_role = str(extracted.get("role") or "").strip()
    master_role = str(master.get("role") or "").strip()
    if not extracted_role or not master_role:
        return None
    return 1.0 if extracted_role == master_role else 0.0


def _co_present_overlap_score(extracted: dict[str, Any], master: dict[str, Any]) -> float | None:
    extracted_cast = extracted.get("co_present_characters")
    master_cast = master.get("co_present_characters") or master.get("coPresentCharacters")
    if not isinstance(extracted_cast, list) or not isinstance(master_cast, list):
        return None
    extracted_set = {str(name).strip().casefold() for name in extracted_cast if str(name or "").strip()}
    master_set = {str(name).strip().casefold() for name in master_cast if str(name or "").strip()}
    if not extracted_set or not master_set:
        return None
    overlap = extracted_set & master_set
    return len(overlap) / max(len(extracted_set | master_set), 1)


def _text_feature_score(extracted_text: str | None, master_text: str | None) -> float | None:
    extracted_value = str(extracted_text or "").strip()
    master_value = str(master_text or "").strip()
    if not extracted_value or not master_value:
        return None
    return SequenceMatcher(None, extracted_value.casefold(), master_value.casefold()).ratio()


def _master_attribute(master: dict[str, Any], category: str) -> str | None:
    """Look up a fixed-attribute value by category from a loaded master character.

    Master docs also carry the field directly at the top level in some legacy
    records, so check that first.
    """
    direct = master.get(category)
    if isinstance(direct, str) and direct.strip():
        return direct

    attributes = master.get("fixedAttributes") or master.get("fixed_attributes") or []
    if not isinstance(attributes, list):
        return None
    for attribute in attributes:
        if not isinstance(attribute, dict):
            continue
        if attribute.get("category") == category:
            value = attribute.get("value")
            if isinstance(value, str) and value.strip():
                return value
    return None
