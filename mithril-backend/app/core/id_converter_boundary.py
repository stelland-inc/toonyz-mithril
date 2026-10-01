"""Variant-flip detection across IdConverter chunk boundaries (#898).

Parallel tagging gives chunk k+1 the *untagged* tail of chunk k, so it cannot see which
variant (e.g. ``C_001_YOUNG``) chunk k ended on. After all chunks finish, compare each
boundary: if an entity's last variant in chunk k differs from its first variant in
chunk k+1, the caller re-runs k+1 sequentially with chunk k's tagged tail.

Pure logic — no I/O, no genai.
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class VariantFlip:
    entity: str
    from_id: str  # last variant of the entity in chunk k
    to_id: str  # first variant of the entity in chunk k+1


def _entity_key(entity: dict) -> str:
    return str(entity.get("id") or entity.get("name") or "")


def build_variant_index(glossary: list[dict]) -> tuple[dict[str, str], "re.Pattern[str] | None"]:
    """Map every variant ID to its entity, plus one regex matching any of them.

    Longest IDs first and ID-character lookarounds, so ``ELISA_PRESENT`` never matches
    inside ``ELISA_PRESENT_2``.
    """
    owner: dict[str, str] = {}
    for entity in glossary:
        key = _entity_key(entity)
        for variant in entity.get("variants", []):
            vid = variant.get("id")
            if vid:
                owner.setdefault(str(vid), key)
    if not owner:
        return owner, None
    alternation = "|".join(re.escape(v) for v in sorted(owner, key=len, reverse=True))
    return owner, re.compile(rf"(?<![A-Za-z0-9_])(?:{alternation})(?![A-Za-z0-9_])")


def find_variant_flips(
    prev_tagged: str, next_tagged: str, glossary: list[dict]
) -> list[VariantFlip]:
    """Entities whose variant differs between the end of ``prev_tagged`` and the start of ``next_tagged``."""
    owner, pattern = build_variant_index(glossary)
    if pattern is None:
        return []

    last_in_prev: dict[str, str] = {}
    for m in pattern.finditer(prev_tagged):
        last_in_prev[owner[m.group(0)]] = m.group(0)

    first_in_next: dict[str, str] = {}
    for m in pattern.finditer(next_tagged):
        first_in_next.setdefault(owner[m.group(0)], m.group(0))

    return [
        VariantFlip(entity=entity, from_id=last_in_prev[entity], to_id=to_id)
        for entity, to_id in first_in_next.items()
        if entity in last_in_prev and last_in_prev[entity] != to_id
    ]
