"""CC-1 (character consistency audit 2026-12-11, G-01/G-02/G-10; ``rc4_picture_pins_enabled``): an approved character
state is pinned to the exact picture the owner approved for it.

**Why.** A Step 3 record state names its sheet card (``states[].sheet.cardId``, the sheet document), never the picture:
the picture was whatever ``designSheetImageRef`` held, and any earlier draw could be restored onto the card. The fact
gate therefore took the picture the owner-approved Direction held as a temporary stand-in for a person's picture
(``direction_compat``; "the version a sheet was drawn from (M2) is not built"). Nothing tied a picture to the approved
version of the look it must show.

**A pin** (``make``): written only by the owner's explicit action (the route ``POST /rc3-step3-records/picture-pin``),
never by a model or a draw. It names the record, the state, the approved version and its digest the picture was approved
under, the sheet card, the exact image address, the SHA-256 of the image's bytes, when the sheet was drawn, and what the
draw was drawn from (C-12's ``fromRecord``), with who decided and in which session. Refused when the state is not part of
the approved version, when the state names no card or another card, when the card has no picture, or when the picture
was drawn from another record, another state or an older approved version (it may not show the approved look).

**A pin counts** (``judge``) only while it was made under the record's current approved version (digest and number), for
the state the script ID stands for, with the card that state names, and for exactly the picture that would be sent. A
newer approval, a redraw, a restore or another card makes it not count: the shot holds until the owner pins again.

Pure: no I/O, no clock, no settings.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_records as records

SCHEMA = "rc4.picture_pin.v1"
COLLECTION = "rc3StatePictures"  # projects/{p}/rc3StatePictures/{recordKey}__{stateKey}
PART_PREFIX = "state_"  # rc3_step3_versions.state_part
_KEY = re.compile(r"[A-Za-z0-9_-]{1,128}")
_SHA = re.compile(r"[0-9a-f]{64}")

# Why a pin was refused (the route's codes).
NOT_APPROVED = "state_not_approved"  # the state is not part of the record's approved version
NO_CARD = "state_has_no_sheet"  # the approved state names no sheet card
OTHER_CARD = "sheet_is_another_card"  # the picture's card is not the one the state names
NO_PICTURE = "sheet_has_no_picture"
DRAWN_FROM_OTHER = "drawn_from_another_record"  # drawn from another record or state
DRAWN_FROM_OLDER = "drawn_from_an_older_version"  # drawn from an older approved version whose look of the state changed
SHEET_CHANGED = "sheet_changed"  # the card holds another picture than the one the owner saw (review H-1)
RECORD_CHANGED = "record_changed"  # the record was approved again since the owner's page read it (review H-1)
BAD_KEY = "bad_key"

# Why a picture is not the pinned one (``judge``).
PIN_MISSING = "no_pin"
PIN_STALE = "pin_for_an_older_version"
PIN_OTHER_CARD = "pin_for_another_card"
PIN_OTHER_PICTURE = "not_the_pinned_picture"
NOT_A_RECORD = "no_approved_record"


def doc_id(record_key: Any, state_key: Any) -> str | None:
    """The pin document's ID, or None when a key could not name a document."""
    if not (isinstance(record_key, str) and _KEY.fullmatch(record_key)
            and isinstance(state_key, str) and _KEY.fullmatch(state_key)):
        return None
    return f"{record_key}__{state_key}"


def _state(content: dict[str, Any], state_key: str) -> dict[str, Any] | None:
    return next((s for s in content.get("states") or [] if isinstance(s, dict) and s.get("stateKey") == state_key), None)


_LOOK_FIELDS = (*records.APPEARANCE, *records.IDENTITY, *records.APPEARANCE_LISTS)


def look_of(content: dict[str, Any] | None, state_key: Any) -> list[dict[str, Any]] | None:
    """What a state's picture shows, as the facts that count: the record's shared traits, the age state the state
    modifies, and the state's own appearance (C-12's layers), by field, then the record's visibility rules as they count
    (review N-1: a face C-12 would hide); None when the state is not in ``content``."""
    state = _state(content or {}, state_key) if isinstance(state_key, str) else None
    if state is None:
        return None
    layers = [(content or {}).get("shared") or {}]
    base = state.get("modifies")
    if isinstance(base, str):
        layers.append(((_state(content or {}, base) or {}).get("appearance")) or {})
    layers.append(state.get("appearance") or {})

    def counted(value: Any) -> Any:
        if isinstance(value, list):
            return [facts.value(v) if isinstance(v, dict) else None for v in value]
        return facts.value(value) if isinstance(value, dict) else None

    out: list[dict[str, Any]] = [{k: counted(v) for k, v in sorted(layer.items()) if k in _LOOK_FIELDS}
                                 for layer in layers if isinstance(layer, dict)]
    # Review N-1: whether a face is drawn also follows the record's visibility rules (C-12 hides it for a rule that
    # applies in every scene, or one nobody decided). The rules as they count are part of what a picture must show.
    rules = sorted(((r.get("ruleKey") or ""), {k: v for k, v in sorted(r.items()) if k not in ("ruleKey", "stated")},
                    counted(r.get("stated"))) for r in (content or {}).get("visibility") or [] if isinstance(r, dict))
    out.append({"visibility": [list(rule) for rule in rules]})
    return out


def make(*, record_key: str, state_key: str, version: int, approved: dict[str, Any], prop: dict[str, Any] | None,
         sha256: str | None, by: str, at: str, decided_in: str,
         drawn_content: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, str | None]:
    """``(pin, None)`` or ``(None, refusal code)``. ``approved``: ``rc3_step3_versions.approved`` of ``version``;
    ``prop``: the sheet document (with its ``id``) as read now; ``sha256``: of the picture's bytes, read now;
    ``drawn_content``: the approved content of the older version the picture was drawn from, when it was (review M-1:
    a picture drawn before an approval that left this state's look as it was may be pinned without a paid redraw)."""
    if doc_id(record_key, state_key) is None:
        return None, BAD_KEY
    content = approved.get("content") or {}
    state = _state(content, state_key)
    if state is None or f"{PART_PREFIX}{state_key}" not in (approved.get("parts") or []):
        return None, NOT_APPROVED
    card = (state.get("sheet") or {}).get("cardId")
    if not isinstance(card, str) or not card:
        return None, NO_CARD
    if not isinstance(prop, dict) or prop.get("id") != card:
        return None, OTHER_CARD
    image = prop.get("designSheetImageRef")
    if not isinstance(image, str) or not image or not isinstance(sha256, str) or not _SHA.fullmatch(sha256):
        return None, NO_PICTURE
    drawn_from = (((prop.get("sheetDraw") or {}).get("fromRecord") or {}).get("source")) or None
    if isinstance(drawn_from, dict):
        drawn_version = drawn_from.get("version")
        if (drawn_from.get("recordKey") != record_key or drawn_from.get("stateKey") != state_key
                or not isinstance(drawn_version, int) or drawn_version > version
                or (drawn_version == version and drawn_from.get("digest") not in (None, approved.get("digest")))):
            return None, DRAWN_FROM_OTHER  # review L-1: another record, state, a newer or another version of this one
        # Not known (no older content, the state not in it) is never equal to the current look (a list): refused.
        if drawn_version < version and look_of(drawn_content, state_key) != look_of(content, state_key):
            return None, DRAWN_FROM_OLDER
    pin = {"schema": SCHEMA, "recordKey": record_key, "stateKey": state_key, "version": version,
           "digest": approved.get("digest"), "cardId": card, "imageRef": image, "sha256": sha256,
           "drawnAt": prop.get("sheetDrawnAt"),
           "drawnFrom": ({k: drawn_from.get(k) for k in ("recordKey", "stateKey", "version", "digest")}
                         if isinstance(drawn_from, dict) else None),
           "by": by, "at": at, "decidedIn": decided_in}
    return pin, None


def with_history(earlier: dict[str, Any] | None, pin: dict[str, Any], most: int = 20) -> dict[str, Any]:
    """The document to store: the new pin, with the earlier pins it replaces kept (newest first, at most ``most``)."""
    history = []
    if isinstance(earlier, dict) and earlier.get("schema") == SCHEMA:
        history = [{k: v for k, v in earlier.items() if k != "history"}, *(earlier.get("history") or [])]
    return {**pin, "history": history[:most]}


def entry_of(package: dict[str, Any] | None, script_id: str) -> tuple[dict[str, Any] | None, str | None, str | None]:
    """``(the record's package entry, its record key, the ID's state key)`` for an approved person, item or other record,
    or ``(None, None, None)``."""
    item = ((package or {}).get("lookup") or {}).get(script_id)
    if not isinstance(item, dict) or item.get("approved") is not True or not item.get("recordKey"):
        return None, None, None
    entry = ((package or {}).get("entries") or {}).get(item["recordKey"])
    return (entry, item["recordKey"], item.get("stateKey")) if isinstance(entry, dict) else (None, None, None)


def judge(pin: dict[str, Any] | None, package: dict[str, Any] | None, script_id: str, card_id: str | None,
          image_ref: str) -> str | None:
    """None when ``image_ref`` is the picture pinned for ``script_id``'s state under its record's current approved
    version and card; else why not."""
    entry, record_key, state_key = entry_of(package, script_id)
    if entry is None:
        return NOT_A_RECORD
    if not isinstance(pin, dict) or pin.get("schema") != SCHEMA or pin.get("recordKey") != record_key \
            or pin.get("stateKey") != state_key:
        return PIN_MISSING
    if pin.get("version") != entry.get("version") or pin.get("digest") != entry.get("digest"):
        return PIN_STALE
    if card_id is None or pin.get("cardId") != card_id:
        return PIN_OTHER_CARD
    if pin.get("imageRef") != image_ref:
        return PIN_OTHER_PICTURE
    return None


def message(reason: str, asset_id: str, shot_id: str) -> str:
    """The hold's words for the owner."""
    what = {
        PIN_MISSING: "has no picture the owner pinned for its approved look",
        PIN_STALE: "has a pinned picture from before its look was approved again",
        PIN_OTHER_CARD: "has a pinned picture on another sheet than the one its record names",
        PIN_OTHER_PICTURE: "would be drawn from a picture that is not the one the owner pinned",
        NOT_A_RECORD: "has no approved Step 3 record to pin a picture to",
    }.get(reason, "has no pinned picture")
    return (f"{shot_id}: {asset_id} {what}. Pin the approved picture in Step 3 (Characters & Places), "
            "then draw this shot.")
