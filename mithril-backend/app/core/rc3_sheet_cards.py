"""Sheet cards (intent rc3-keyframes-drift-from-their-sheets). Pure: no I/O.

A card is what a vision model read once from a character sheet or background image: the fixed
hair, face and costume of a character, or the door, windows and furniture of a place, in short
English. It is cached by the image it was read from, so a redrawn sheet gets a new card. Keyframes
print the cards first (LOOK and PLACE) and their checks ask against them.
"""

from __future__ import annotations

import hashlib
from typing import Any

CHARACTER = "character"
BACKGROUND = "background"
FIELDS = {
    CHARACTER: ("hair", "eyes", "face", "build", "costume", "accessories"),
    BACKGROUND: ("door", "windows", "furniture", "walls_floor", "layout"),
}


def card_key(kind: str, image_ref: str) -> str:
    """The cache key: the kind and the exact image the card was read from."""
    return hashlib.sha1(f"{kind}|{image_ref}".encode()).hexdigest()[:32]


def payload(kind: str, name: str, notes: str) -> dict[str, Any]:
    return {"kind": kind, "name": name, "notes": notes or ""}


def reply_schema(kind: str) -> dict[str, Any]:
    fields = FIELDS[kind]
    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(fields),
        "properties": {f: {"type": "string"} for f in fields},
    }


def reply_errors(kind: str):
    def errors(reply: Any) -> list[str]:
        if not isinstance(reply, dict):
            return ["SCHEMA:not an object"]
        return [f"SCHEMA:$.{f}" for f in FIELDS[kind] if not isinstance(reply.get(f), str)]

    return errors


def clean(reply: dict[str, Any], kind: str) -> dict[str, str]:
    """The card's fields, trimmed, without trailing full stops."""
    return {f: str(reply.get(f) or "").strip().rstrip(".") for f in FIELDS[kind]}


def look_line(name: str, card: dict[str, Any], costume: bool = True) -> str:
    """One character's LOOK line: "Narin: hair …; eyes …; face …; build …; wearing …; accessories …".

    ``costume`` False leaves the outfit out (the scene changes it from a source; see ``look_for_shot``).
    """
    parts = [f"{label} {card[f]}" for f, label in (("hair", "hair"), ("eyes", "eyes"), ("face", "face"),
                                                    ("build", "build")) if card.get(f)]
    if costume and card.get("costume"):
        parts.append(f"wearing {card['costume']}")
    accessories = card.get("accessories") or ""
    if costume and accessories and accessories.lower() not in ("none", "no accessories"):
        parts.append(f"accessories {accessories}")
    return f"{name}: " + "; ".join(parts) + "." if parts else ""


def place_block(card: dict[str, Any] | None) -> str | None:
    """The PLACE block from a background card, or None."""
    if not card:
        return None
    parts = [f"{label}: {card[f]}" for f, label in (("door", "Door"), ("windows", "Windows"),
                                                    ("furniture", "Furniture"), ("walls_floor", "Walls and floor"),
                                                    ("layout", "Layout")) if card.get(f)]
    if not parts:
        return None
    return "\n".join(["PLACE (keep exactly, as in the background reference; the same in every shot):", *parts])
