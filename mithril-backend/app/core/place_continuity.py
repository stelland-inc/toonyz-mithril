"""Where a part starts: the place carried over from the previous part (#970).

StorySplitter cuts at cliffhanger sentences, so a part can begin in the middle of a scene that the
previous part placed somewhere, and name no place for the first lines. IdConverter leaves location
tags (`L_...`) in the split text, so the last one in the previous part is the place to carry. This
reads the split text, not the previous part's adaptation, so it works whatever order parts run in.

Pure functions only: no I/O, no LLM calls, no credits.
"""

from app.core.original_dialogue import _GLOSSARY_ID

PLACE_TEXT = "text"
PLACE_CARRIED = "carried"
PLACE_OUTSIDE = "outside"
PLACE_NONE = "none"


def location_ids(text: str) -> list[str]:
    """Location IDs (`L_...`) in order of appearance, repeats kept. An ID glued to a Korean particle
    (`L_SUWAN_YARD까지`) is found; character and item IDs are not."""
    return [m.group(0) for m in _GLOSSARY_ID.finditer(text or "") if m.group(0).startswith("L_")]


def carried_place(previous_part_text: str) -> str | None:
    """The last location ID in the previous part's text, or None."""
    ids = location_ids(previous_part_text)
    return ids[-1] if ids else None


def part_place_ids(part_text: str) -> list[str]:
    """Location IDs in this part's text, in order of first appearance."""
    return list(dict.fromkeys(location_ids(part_text)))


def classify_place(place_id: str | None, part_ids: list[str], carried: str | None) -> str:
    """Where a scene's `place_id` comes from: "text" (named in this part), "carried" (the previous
    part's last place), "outside" (an ID the source does not support, including a `C_` ID) or "none"."""
    if not place_id:
        return PLACE_NONE
    if place_id in part_ids:
        return PLACE_TEXT
    if carried and place_id == carried:
        return PLACE_CARRIED
    return PLACE_OUTSIDE


def location_names(glossary: list | None) -> dict[str, str]:
    """{location ID: name} from the IdConverter glossary (`type == "LOCATION"`)."""
    names: dict[str, str] = {}
    for entry in glossary or []:
        if not isinstance(entry, dict) or str(entry.get("type") or "").upper() != "LOCATION":
            continue
        name = str(entry.get("name") or "").strip()
        ids = [entry.get("id")] + [v.get("id") for v in entry.get("variants") or [] if isinstance(v, dict)]
        for entry_id in ids:
            if isinstance(entry_id, str) and entry_id.startswith("L_"):
                names[entry_id] = name
    return names


def build_place_context(
    part_text: str,
    previous_part_text: str | None,
    previous_part_index: int | None,
    glossary: list | None,
) -> dict:
    """The record persisted on the part doc as `placeContext`.

    `previous_part_text` is None for the first part. Names are kept only for the IDs the part can
    use (its own and the carried one), so the record stays small. An ID missing from the glossary
    has no name.
    """
    carried = carried_place(previous_part_text) if previous_part_text else None
    part_ids = part_place_ids(part_text)
    names = location_names(glossary)
    usable = ([carried] if carried else []) + [i for i in part_ids if i != carried]
    return {
        "carriedPlaceId": carried,
        "carriedFromPart": previous_part_index if carried else None,
        "partPlaceIds": part_ids,
        "placeNames": {i: names[i] for i in usable if i in names},
    }
