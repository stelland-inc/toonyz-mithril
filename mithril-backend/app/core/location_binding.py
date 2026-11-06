"""Pure helpers that bind storyboard clip places to numbered glossary places (#985).

No Firestore, no genai, no credits. The handler numbers the glossary places before
the storyboard model runs (registry numbers for a series, local numbers otherwise),
shows those numbers in the prompt, and after generation calls these helpers:

1. ``find_new_place_values``  -> distinct clip place values that are not known places
2. (handler reserves that many numbers from the registry, or calls
   ``assign_local_new_numbers`` when the job has no series)
3. ``bind_clip_numbers``      -> rewrites every ``backgroundId*`` field and reports stats

A "place value" is the location part of ``{place}-{angle}``: a plain number the model
chose, a glossary ID the model wrote (``L_X-3``), or a ``__NEW_SPLIT<n>`` key minted by
the conflict-split step.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Mapping

BACKGROUND_ID_FIELDS = (
    "backgroundId",
    "backgroundIdA",
    "backgroundIdB",
    "backgroundIdC",
    "backgroundIdD",
)

SPLIT_KEY_MARKERS = ("__NEW_SPLIT", "__SPLIT")

_ANGLE_RE = re.compile(r"^(.+)-(\d+)$")
# The model sometimes writes {place}-{angle}-{n}; the place part then reads "12-3" (#985 probe).
_PLACE_ANGLE_RE = re.compile(r"^(\d+)-(\d+)$")


@dataclass(frozen=True)
class BoundPlace:
    glossary_id: str  # variant id, e.g. "L_SUWAN_HOUSE_PRESENT"
    name: str  # entity name, e.g. "수완의 집"
    single_variant: bool  # the entity has exactly one variant row
    number: int


@dataclass(frozen=True)
class KnownPlaces:
    """Numbers a clip may use without being a new place."""

    glossary: Mapping[str, int] = field(default_factory=dict)  # glossary id -> number
    previous: frozenset[int] = frozenset()  # numbers carried from earlier parts

    @property
    def numbers(self) -> set[int]:
        return set(self.glossary.values()) | set(self.previous)


@dataclass
class BindingStats:
    """Distinct places referenced by the clips, by how they were bound (FR9)."""

    glossary: int = 0
    previous_part: int = 0
    new: int = 0
    split: int = 0

    @property
    def total(self) -> int:
        return self.glossary + self.previous_part + self.new + self.split

    def as_dict(self) -> dict[str, int]:
        return {
            "glossary": self.glossary,
            "previous_part": self.previous_part,
            "new": self.new,
            "split": self.split,
            "total": self.total,
        }


def split_background_id(background_id: str | None) -> tuple[str, str] | None:
    """``"3-2"`` -> ``("3", "2")``; ``"3"`` -> ``("3", "1")``; empty -> ``None``."""
    bg_id = (background_id or "").strip()
    if not bg_id:
        return None
    m = _ANGLE_RE.match(bg_id)
    if m:
        return m.group(1), m.group(2)
    return bg_id, "1"


def is_split_key(place_value: str) -> bool:
    return any(marker in place_value for marker in SPLIT_KEY_MARKERS)


def number_places_locally(rows: Iterable[Mapping] | None) -> list[BoundPlace]:
    """Number glossary location rows 1..N in glossary order (no series).

    ``single_variant`` is true when the row's name appears on exactly one row. Rows
    without an ``id`` are skipped; a repeated ``id`` keeps its first number.
    """
    rows = [r for r in (rows or []) if str(r.get("id", "")).strip()]
    name_counts = Counter(str(r.get("name", "")).strip() for r in rows)

    places: list[BoundPlace] = []
    seen: set[str] = set()
    for row in rows:
        glossary_id = str(row.get("id", "")).strip()
        if glossary_id in seen:
            continue
        seen.add(glossary_id)
        name = str(row.get("name", "")).strip()
        places.append(
            BoundPlace(
                glossary_id=glossary_id,
                name=name,
                single_variant=name_counts[name] == 1,
                number=len(places) + 1,
            )
        )
    return places


def known_places(places: Iterable[BoundPlace], previous_numbers: Iterable[int] = ()) -> KnownPlaces:
    return KnownPlaces(
        glossary={p.glossary_id: p.number for p in places},
        previous=frozenset(previous_numbers),
    )


def previous_part_numbers(prev_part_context: Mapping | None) -> set[int]:
    """Place numbers earlier parts used: the numeric keys of the continuation's background registry."""
    registry = (prev_part_context or {}).get("background_registry") or {}
    return {int(key) for key in registry if str(key).isdigit()}


def first_new_number(known: KnownPlaces) -> int:
    """One above the highest known number, so a model's new numbers never look known."""
    numbers = known.numbers
    return (max(numbers) if numbers else 0) + 1


def _resolve_known(place_value: str, known: KnownPlaces) -> tuple[int, str] | None:
    """(number, kind) when the value is a known place, else ``None``.

    Glossary wins over previous-part when a number is in both. A value written as
    ``{place}-{angle}`` (three-part id) resolves by its place part.
    """
    malformed = _PLACE_ANGLE_RE.match(place_value)
    if malformed and place_value not in known.glossary:
        return _resolve_known(malformed.group(1), known)
    if place_value in known.glossary:
        return known.glossary[place_value], "glossary"
    if place_value.isdigit():
        number = int(place_value)
        if number in known.glossary.values():
            return number, "glossary"
        if number in known.previous:
            return number, "previous_part"
    return None


def _iter_place_values(result: Mapping) -> Iterable[str]:
    for scene in result.get("scenes", []):
        for clip in scene.get("clips", []):
            for name in BACKGROUND_ID_FIELDS:
                parsed = split_background_id(clip.get(name, ""))
                if parsed is not None:
                    yield parsed[0]


def find_new_place_values(result: Mapping, known: KnownPlaces) -> list[str]:
    """Distinct clip place values that are not known places, in first-appearance order."""
    seen: set[str] = set()
    values: list[str] = []
    for value in _iter_place_values(result):
        if value in seen or _resolve_known(value, known) is not None:
            continue
        seen.add(value)
        values.append(value)
    return values


def assign_local_new_numbers(values: Iterable[str], known: KnownPlaces) -> dict[str, int]:
    """Numbers for new places when the job has no series: above every known number."""
    next_number = first_new_number(known)
    return {value: next_number + i for i, value in enumerate(dict.fromkeys(values))}


def bind_clip_numbers(
    result: dict,
    known: KnownPlaces,
    new_numbers: Mapping[str, int],
) -> tuple[int, BindingStats]:
    """Rewrite every ``backgroundId*`` to ``{number}-{angle}``.

    A value in ``known`` keeps (or maps to) its known number; every other value takes
    ``new_numbers[value]`` (one number per distinct value). Raises ``KeyError`` when a
    new value has no number: the caller must reserve numbers for
    ``find_new_place_values`` first.

    Returns ``(rewritten_field_count, stats)``; stats count distinct places.
    """
    stats = BindingStats()
    counted: set[tuple[str, int]] = set()
    rewritten = 0

    for scene in result.get("scenes", []):
        for clip in scene.get("clips", []):
            for name in BACKGROUND_ID_FIELDS:
                parsed = split_background_id(clip.get(name, ""))
                if parsed is None:
                    continue
                value, angle = parsed
                resolved = _resolve_known(value, known)
                malformed = _PLACE_ANGLE_RE.match(value)
                if resolved is not None and malformed:
                    angle = malformed.group(2)  # keep the angle the model chose for the place
                if resolved is not None:
                    number, kind = resolved
                else:
                    number, kind = new_numbers[value], ("split" if is_split_key(value) else "new")

                # One count per place: "3" and "L_X" for the same glossary place count once.
                place_key = (kind, number)
                if place_key not in counted:
                    counted.add(place_key)
                    setattr(stats, kind, getattr(stats, kind) + 1)

                new_id = f"{number}-{angle}"
                if clip.get(name) != new_id:
                    clip[name] = new_id
                    rewritten += 1

    return rewritten, stats
