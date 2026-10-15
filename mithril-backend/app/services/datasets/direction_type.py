"""Direction type rules v1.1 — PD's spec (`direction_type_rules_v1.1.json`) loaded as data.

A work's genre decides its direction type once; `resolve_direction_type` is the only mapping.
Unknown or missing genres resolve to `default`. Edit the JSON, not the callers.
"""

import json
import re
from pathlib import Path

_SPEC_PATH = Path(__file__).with_name("direction_type_rules_v1.1.json")
_SPEC: dict = json.loads(_SPEC_PATH.read_text(encoding="utf-8"))

DEFAULT_DIRECTION_TYPE = "default"

DIRECTION_TYPES: dict[str, dict] = {t["direction_type"]: t for t in _SPEC["types"]}

GENRE_TO_DIRECTION_TYPE: dict[str, str] = {
    genre: t["direction_type"] for t in _SPEC["types"] for genre in t["genres"]
}

GENRE_IDS: tuple[str, ...] = tuple(GENRE_TO_DIRECTION_TYPE)


def normalize_genre_id(genre: str | None) -> str:
    """'Sci-Fi' / 'Slice of Life' -> 'sci_fi' / 'slice_of_life'; None -> ''."""
    return re.sub(r"[\s\-]+", "_", (genre or "").strip().lower())


def resolve_direction_type(genre: str | None) -> str:
    return GENRE_TO_DIRECTION_TYPE.get(normalize_genre_id(genre), DEFAULT_DIRECTION_TYPE)


def get_direction_rules(genre: str | None) -> dict:
    return DIRECTION_TYPES[resolve_direction_type(genre)]
