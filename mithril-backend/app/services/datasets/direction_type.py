"""Direction type rules v1.1 — PD's spec (`direction_type_rules_v1.1.json`) loaded as data.

A work's genre decides its direction type once; `resolve_direction_type` is the only mapping.
Unknown or missing genres resolve to `default`. Edit the JSON, not the callers.
"""

import json
import re
from pathlib import Path

from app.services.datasets.scene_tags import HOOK_TYPE_LEAN, SCENE_PURPOSE_LEAN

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


def resolve_scene_direction_type(
    work_genre: str | None, scene_purpose: str | None, hook_type: str | None = None
) -> tuple[str, bool]:
    """(directionType, directionTypeBorrowed) for one scene.

    A tag that leans to a type (File A's 액션형 / 감정형 column) switches the scene to that
    type; every 공통 tag, or no tag, keeps the work's type. Borrowed = differs from the work's.
    """
    work_type = resolve_direction_type(work_genre)
    lean = SCENE_PURPOSE_LEAN.get(scene_purpose or "") or HOOK_TYPE_LEAN.get(hook_type or "")
    scene_type = lean or work_type
    return scene_type, scene_type != work_type


def get_direction_rules(genre: str | None) -> dict:
    return DIRECTION_TYPES[resolve_direction_type(genre)]


# Genre labels written before the v1.1 ids (#920): production_templates doc ids made by
# `normalize_genre` ("sci-fi", "slice of life") and RAG example metadata from
# scripts/ingest_train_jsonl.py GENRE_MAP ("romance fantasy", "fantasy", "martial arts").
# Lookups try the new id first, then these, so old data keeps resolving without a rewrite.
# Ids whose old label is just their lowercase ("romance", "bl") need no entry.
LEGACY_GENRE_ALIASES: dict[str, tuple[str, ...]] = {
    "romance_fantasy": ("romance fantasy",),
    "battle_fantasy": ("fantasy",),
    "wuxia": ("martial arts",),
    "sci_fi": ("sci-fi",),
    "slice_of_life": ("slice of life", "slice-of-life"),
}


def genre_lookup_keys(genre: str | None) -> list[str]:
    """Stored genre labels to try for `genre`, in priority order (empty for no genre).

    The genre as given (lowercased, whitespace collapsed) comes first, so a free-text or
    legacy value still finds its own exact match; then its v1.1 id and that id's legacy
    aliases.
    """
    given = " ".join((genre or "").split()).lower()
    if not given:
        return []
    keys = [given]
    genre_id = normalize_genre_id(genre)
    if genre_id in GENRE_TO_DIRECTION_TYPE:
        keys += [genre_id, *LEGACY_GENRE_ALIASES.get(genre_id, ())]
    return list(dict.fromkeys(keys))
