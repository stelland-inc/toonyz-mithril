"""G2 (Direction and storyboard audit 2026-12-19): whether the picture on a person's sheet shows the version of the person
this episode uses (cut hair, a bandaged leg, another outfit), or still shows another one.

The words of a shot follow the version the script ID stands for; the picture is whatever the sheet card holds, and the
picture often wins. A version is drawn on the card of the age it changes (``rc4_picture_pins.sheet_of``), so switching to a
version leaves the old picture there until the sheet is drawn again.

``other_version`` compares what the picture was drawn from (the card's ``sheetDraw``: the words of the approved look and the
record version they came from, C-12) with the approved look now:

- drawn from this very state and version, or from the same words: it shows the version;
- drawn from another person's record, another state, or an older approval whose words differ: it does not;
- drawn before the records existed (no source): only a version on the card of the age it changes is doubted, since
  nothing drew it (its way out is a sheet drawn from the records, ``rc4_sheet_from_record_enabled``, or a pin);
- a picture the owner pinned for this version counts as shown: they looked at it and said so.

Pure: no I/O, no clock, no settings.
"""

from __future__ import annotations

from typing import Any

from app.core import rc3_step3_records as records
from app.core import rc4_approved_look as looks
from app.core import rc4_picture_pins as pins
from app.core import rc4_sheet_from_record as sheet_looks
from app.core.rc4_fact_gate import SHEET_OTHER_VERSION

# Why (``why``).
OTHER_PERSON = "other_person"  # drawn from another person's card
OTHER_STATE = "other_version"  # drawn for another version of this person
OLDER_LOOK = "older_look"  # drawn for this version before its look was approved again with other words
NOT_DRAWN = "version_not_drawn"  # drawn before the version existed, so it cannot show what the version changes


def _look(entry: dict[str, Any], state_key: Any) -> dict[str, Any] | None:
    """A state's look as the facts that count: shared, the age it changes, then its own. None: no such state."""
    states = entry.get("states") or {}
    state = states.get(state_key) if isinstance(state_key, str) else None
    if not isinstance(state, dict):
        return None
    base = state.get("modifies")
    return looks.compose(entry, ["shared", *([f"states.{base}"] if base else []), f"states.{state_key}"])


def label_of(package: dict[str, Any] | None, record_key: Any, state_key: Any) -> str:
    """The version's name as the owner wrote it (English first), or ""."""
    entry = ((package or {}).get("entries") or {}).get(record_key)
    state = (entry.get("states") or {}).get(state_key) if isinstance(entry, dict) else None
    return looks.model_text((state or {}).get("label")) or ""


def _draw(sheet: dict[str, Any]) -> dict[str, Any]:
    """The record of the picture on the card now; {} when the stored one is of an earlier picture, or there is none."""
    draw = sheet.get("sheetDraw")
    return draw if isinstance(draw, dict) and draw.get("imageRef") == sheet.get("designSheetImageRef") else {}


def other_version(package: dict[str, Any] | None, script_id: str, sheet: dict[str, Any] | None,
                  pin: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """``{code, why, recordKey, stateKey, label, drawnStateKey, drawnLabel}`` when the picture on ``sheet`` (the sheet
    document as read now) does not show the approved version ``script_id`` stands for, else None. A person with no
    approved version, or a sheet with no picture, is another check's: None."""
    item = ((package or {}).get("lookup") or {}).get(script_id)
    entry = ((package or {}).get("entries") or {}).get((item or {}).get("recordKey"))
    if not isinstance(item, dict) or item.get("approved") is not True or not isinstance(entry, dict):
        return None
    key, state_key = item["recordKey"], item.get("stateKey")
    look = _look(entry, state_key) if entry.get("kind") in records.WITH_STATES else None
    image = (sheet or {}).get("designSheetImageRef")
    if look is None or not image:
        return None
    if isinstance(pin, dict) and (pin.get("recordKey"), pin.get("stateKey"), pin.get("imageRef")) == (
            key, state_key, image) and pin.get("version") == entry.get("version"):
        return None

    def found(why: str, drawn_state: Any) -> dict[str, Any]:
        return {"code": SHEET_OTHER_VERSION, "why": why, "recordKey": key, "stateKey": state_key,
                "label": label_of(package, key, state_key), "drawnStateKey": drawn_state,
                "drawnLabel": label_of(package, key, drawn_state)}

    draw = _draw(sheet or {})
    source = (draw.get("fromRecord") or {}).get("source") if isinstance(draw.get("fromRecord"), dict) else None
    if not isinstance(source, dict):
        state = entry["states"][state_key]
        base = state.get("modifies")
        shared = (pins.sheet_of(entry, state_key) or {}).get("cardId") == (pins.sheet_of(entry, base) or {}).get("cardId")
        return found(NOT_DRAWN, base) if base and shared and _look(entry, base) != look else None
    drawn_state = source.get("stateKey")
    if source.get("recordKey") != key:
        return found(OTHER_PERSON, None)
    if drawn_state == state_key and source.get("version") == entry.get("version"):
        return None
    words = draw.get("description")
    said = {(sheet_looks.look_of(package or {}, script_id, hidden)[0] or {}).get("text") for hidden in (False, True)}
    if isinstance(words, str) and words.strip() in said:
        return None
    if drawn_state != state_key:
        return None if _look(entry, drawn_state) == look else found(OTHER_STATE, drawn_state)
    return found(OLDER_LOOK, drawn_state) if isinstance(words, str) and words.strip() else None


def message(found: dict[str, Any], name: str) -> str:
    """The owner's words for it, with the way to fix it."""
    version = f"'{found['label']}'" if found["label"] else "the look you approved"
    shows = {
        OTHER_PERSON: "The sheet picture shows another person",
        OLDER_LOOK: f"The sheet picture of {name} was drawn before you changed the look",
    }.get(found["why"], f"The sheet picture of {name} shows " + (
        f"'{found['drawnLabel']}'" if found["drawnLabel"] else "the original look"))
    return f"{shows}, but this episode uses {version}. Draw the sheet again in Step 3 (Characters & Places)."
