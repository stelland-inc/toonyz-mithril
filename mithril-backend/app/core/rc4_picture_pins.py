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


def sheet_of(content: dict[str, Any] | None, state_key: Any) -> dict[str, Any] | None:
    """The sheet card of one state: its own, else (a version: an outfit, a haircut, a bandage) the one of the age it
    changes, whose card it is drawn on until it has its own. None: neither names a card."""
    states = (content or {}).get("states")
    by_key = states if isinstance(states, dict) else {
        s.get("stateKey"): s for s in states or [] if isinstance(s, dict)}
    state = by_key.get(state_key) if isinstance(state_key, str) else None
    base = by_key.get(state.get("modifies")) if isinstance(state, dict) and state.get("modifies") else None
    for holder in (state, base):
        sheet = holder.get("sheet") if isinstance(holder, dict) else None
        if isinstance(sheet, dict) and isinstance(sheet.get("cardId"), str) and sheet["cardId"]:
            return sheet
    return None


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
    card = (sheet_of(content, state_key) or {}).get("cardId")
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
        if (drawn_from.get("recordKey") != record_key
                or not isinstance(drawn_version, int) or drawn_version > version
                or (drawn_version == version and drawn_from.get("digest") not in (None, approved.get("digest")))):
            return None, DRAWN_FROM_OTHER  # review L-1: another record, a newer or another version of this one
        drawn_state = drawn_from.get("stateKey")
        source = content if drawn_version == version else drawn_content
        if drawn_state != state_key:
            # Phase review L-e: two states may name one sheet card. A picture drawn for another state of this record
            # shows this state only when that state's look (as drawn) equals this state's look now.
            if look_of(source, drawn_state) != look_of(content, state_key):
                return None, DRAWN_FROM_OTHER
        # Not known (no older content, the state not in it) is never equal to the current look (a list): refused.
        elif drawn_version < version and look_of(drawn_content, state_key) != look_of(content, state_key):
            return None, DRAWN_FROM_OLDER
    pin = {"schema": SCHEMA, "recordKey": record_key, "stateKey": state_key, "version": version,
           "digest": approved.get("digest"), "cardId": card, "imageRef": image, "sha256": sha256,
           "drawnAt": prop.get("sheetDrawnAt"),
           "drawnFrom": ({k: drawn_from.get(k) for k in ("recordKey", "stateKey", "version", "digest")}
                         if isinstance(drawn_from, dict) else None),
           "by": by, "at": at, "decidedIn": decided_in}
    return pin, None


def with_history(earlier: dict[str, Any] | None, pin: dict[str, Any], most: int = 20) -> dict[str, Any]:
    """The document to store: the new pin, with the earlier pins it replaces kept (newest first, at most ``most``).

    CC-2: a pin made again for the very same picture (same address and the same bytes) keeps the crops cut from that
    picture and the owner's decision on them; a pin of any other picture starts with none."""
    history = []
    carried: dict[str, Any] = {}
    if isinstance(earlier, dict) and earlier.get("schema") == SCHEMA:
        history = [{k: v for k, v in earlier.items() if k != "history"}, *(earlier.get("history") or [])]
        if earlier.get("imageRef") == pin.get("imageRef") and earlier.get("sha256") == pin.get("sha256"):
            carried = {k: earlier[k] for k in (CUT, CROPS) if isinstance(earlier.get(k), dict)}
    return {**pin, **carried, "history": history[:most]}


# --- CC-2 (rc4_approved_crops_enabled): the approved identity crops of a pinned picture ----------------------------------

CUT = "cut"  # the pin's latest crops, cut from its picture and waiting for the owner (or already decided)
CROPS = "crops"  # the owner's decision on a cut: approved (with each crop's SHA-256) or rejected
CROPS_SCHEMA = "rc4.pin_crops.v1"
CROP_KINDS = ("face", "body", "torso")  # rc3_identity.KINDS
NEEDED_KINDS = ("face", "body")  # rc3_identity.usable: a face and a body cut

# Why a person's pinned picture has no crops a draw may use (``crops_refusal``), and the route's refusals.
CROPS_NONE = "no_crops_cut"  # no crops were cut from the pinned picture, or none decided
CROPS_WAITING = "crops_not_approved"  # crops were cut and wait for the owner
CROPS_REJECTED = "crops_rejected"  # the owner rejected the crops of the pinned picture
CROPS_OTHER_PICTURE = "crops_of_another_picture"  # the decided crops were cut from another picture than the pinned one
NOT_PINNED = "not_the_pinned_picture"  # the sheet to be sent is not the pinned picture (and not an approved state sheet)
NO_PIN = "no_pin"  # route: the state has no pin
CUT_CHANGED = "cut_changed"  # route: the crops the owner saw are not the pin's latest cut any more
CROPS_UNREADABLE = "crops_unreadable"  # route: a crop's file could not be read to record its bytes
CROPS_INCOMPLETE = "crops_incomplete"  # route: the cut has no face or no body crop
CROPS_CHANGED = "crops_changed"  # route: a crop's file is not the one cut (and shown to the owner) any more

_REASONS = {
    CROPS_NONE: "has no identity crops cut from its pinned picture",
    CROPS_WAITING: "has identity crops waiting for the owner's approval",
    CROPS_REJECTED: "has identity crops the owner rejected",
    CROPS_OTHER_PICTURE: "has approved identity crops of another picture than the pinned one",
    NOT_PINNED: "would be sent a sheet that is not its pinned picture",
}


def _refs(raw: Any) -> dict[str, str]:
    return {k: v for k, v in (raw or {}).items() if k in CROP_KINDS and isinstance(v, str) and v} \
        if isinstance(raw, dict) else {}


def cut_of(pin: dict[str, Any] | None, doc: dict[str, Any] | None, cut_id: str, at: str) -> dict[str, Any] | None:
    """The pin's new cut from a crop document (``rc3_identity_assets.crops_for``), or None when the document was not cut
    from the pinned picture's bytes (its ``sheetSha256``) or has no face and body crop."""
    if not isinstance(pin, dict) or not isinstance(doc, dict) or not isinstance(cut_id, str) or not cut_id:
        return None
    if doc.get("imageRef") != pin.get("imageRef") or doc.get("sheetSha256") != pin.get("sha256"):
        return None
    refs = _refs(doc.get("crops"))
    if not all(refs.get(k) for k in NEEDED_KINDS):
        return None
    shas = doc.get("cropSha256") if isinstance(doc.get("cropSha256"), dict) else {}
    if not all(isinstance(shas.get(k), str) and _SHA.fullmatch(shas[k]) for k in refs):
        return None  # review L-2: the bytes of each crop as cut are part of the cut
    return {"cutId": cut_id, "imageRef": pin["imageRef"], "sheetSha256": pin["sha256"], "refs": refs,
            "sha256": {k: shas[k] for k in refs},
            "boxes": doc.get("boxes") or {}, "errors": list(doc.get("errors") or []),
            "hairColour": doc.get("hairColour"), "eyeColour": doc.get("eyeColour"), "at": at}


def decide_crops(pin: dict[str, Any] | None, cut_id: str, decision: str, sha_by_kind: dict[str, str] | None, *,
                 by: str, at: str, decided_in: str) -> tuple[dict[str, Any] | None, str | None]:
    """``(the pin's crops decision, None)`` or ``(None, refusal)``. Only the pin's latest cut, cut from the pinned
    picture, can be decided, and only as the owner saw it (``cut_id``). Approving records each crop's SHA-256
    (``sha_by_kind``, read now): a crop file replaced later is not the approved crop."""
    if not isinstance(pin, dict) or pin.get("schema") != SCHEMA:
        return None, NO_PIN
    cut = pin.get(CUT)
    if not isinstance(cut, dict) or cut.get("cutId") != cut_id:
        return None, CUT_CHANGED
    if cut.get("imageRef") != pin.get("imageRef") or cut.get("sheetSha256") != pin.get("sha256"):
        return None, CROPS_OTHER_PICTURE
    refs = _refs(cut.get("refs"))
    if not all(refs.get(k) for k in NEEDED_KINDS):
        return None, CROPS_INCOMPLETE
    out = {"schema": CROPS_SCHEMA, "status": decision, "cutId": cut_id, "imageRef": pin["imageRef"],
           "sheetSha256": pin["sha256"], "refs": refs, "by": by, "at": at, "decidedIn": decided_in}
    if decision == "approved":
        shas = {k: (sha_by_kind or {}).get(k) for k in refs}
        if not all(isinstance(v, str) and _SHA.fullmatch(v) for v in shas.values()):
            return None, CROPS_UNREADABLE
        if shas != (cut.get("sha256") or {}):
            return None, CROPS_CHANGED  # review L-2: approved only as cut, never other bytes at the same address
        out["sha256"] = shas
    elif decision != "rejected":
        return None, "bad_decision"
    return out, None


WHOLE = "whole"  # review M-2 (phase A): the owner chose to send the pinned picture whole, no crops


def decide_whole(pin: dict[str, Any] | None, *, by: str, at: str, decided_in: str
                 ) -> tuple[dict[str, Any] | None, str | None]:
    """Review M-2 (phase A): the owner's decision to send the pinned picture itself, whole, for this look (for example
    when its crops cannot be cut). Recorded with the picture's address and bytes; any other picture is not covered."""
    if not isinstance(pin, dict) or pin.get("schema") != SCHEMA or not isinstance(pin.get("sha256"), str):
        return None, NO_PIN
    return {"schema": CROPS_SCHEMA, "status": WHOLE, "cutId": None, "imageRef": pin.get("imageRef"),
            "sheetSha256": pin["sha256"], "refs": {}, "by": by, "at": at, "decidedIn": decided_in}, None


def whole_approved(pin: dict[str, Any] | None) -> bool:
    """Review M-2: the owner chose to send this pin's own picture (address and bytes) whole."""
    crops = (pin or {}).get(CROPS) if isinstance(pin, dict) else None
    return (isinstance(crops, dict) and crops.get("schema") == CROPS_SCHEMA and crops.get("status") == WHOLE
            and crops.get("imageRef") == pin.get("imageRef") and crops.get("sheetSha256") == pin.get("sha256"))


def drawn_as(pin: dict[str, Any] | None) -> str | None:
    """Review M-1 (phase A): what a draw sends for this pin now: the approved cut's ID, ``WHOLE``, or None (it holds).
    A keyframe records it, and a later reuse of the keyframe compares it."""
    doc = approved_crops(pin)
    if doc is not None:
        return str(doc["key"])
    return WHOLE if whole_approved(pin) else None


def approved_crops(pin: dict[str, Any] | None) -> dict[str, Any] | None:
    """The pinned picture's approved crops as a crop document ``rc3_identity.choose`` reads (``key``, ``status``,
    ``crops``), or None: approved by the owner, cut from the pin's own picture and bytes, with a face and a body crop,
    and the bytes of every crop recorded."""
    crops = (pin or {}).get(CROPS) if isinstance(pin, dict) else None
    if not isinstance(crops, dict) or crops.get("schema") != CROPS_SCHEMA or crops.get("status") != "approved":
        return None
    if crops.get("imageRef") != pin.get("imageRef") or crops.get("sheetSha256") != pin.get("sha256"):
        return None
    refs = _refs(crops.get("refs"))
    shas = crops.get("sha256") if isinstance(crops.get("sha256"), dict) else {}
    if not all(refs.get(k) for k in NEEDED_KINDS) or not all(
            isinstance(shas.get(k), str) and _SHA.fullmatch(shas[k]) for k in refs):
        return None
    return {"key": crops.get("cutId"), "status": "approved", "crops": refs}


def crops_refusal(pin: dict[str, Any] | None, image_ref: Any) -> str:
    """Why ``image_ref``, a person's sheet about to be sent, has no approved crops (``approved_crops`` gave None)."""
    if not isinstance(pin, dict) or pin.get("imageRef") != image_ref:
        return NOT_PINNED
    crops = pin.get(CROPS) if isinstance(pin.get(CROPS), dict) else None
    if crops is not None and (crops.get("imageRef") != pin.get("imageRef")
                              or crops.get("sheetSha256") != pin.get("sha256")):
        return CROPS_OTHER_PICTURE
    if crops is not None and crops.get("status") == "rejected":
        cut = pin.get(CUT) if isinstance(pin.get(CUT), dict) else {}
        # A cut made after the rejection waits for the owner; the rejected one is never sent.
        return CROPS_WAITING if cut.get("cutId") and cut.get("cutId") != crops.get("cutId") else CROPS_REJECTED
    if isinstance(pin.get(CUT), dict):
        return CROPS_WAITING
    return CROPS_NONE


def crops_message(reason: str, asset_id: str, shot_id: str) -> str:
    """The hold's words for the owner."""
    what = _REASONS.get(reason, "has no approved identity crops")
    return (f"{shot_id}: {asset_id} {what}. Cut and approve the crops of its pinned picture in Step 3 "
            "(Characters & Places), then draw this shot.")


def crop_shas(pins: dict[str, Any] | None) -> dict[str, tuple[str, str]]:
    """``{crop address: (asset ID, its approved SHA-256)}`` for every approved crop of the pins (the byte check)."""
    out: dict[str, tuple[str, str]] = {}
    for asset_id, pin in sorted((pins or {}).items()):
        if approved_crops(pin) is None:
            continue
        crops = pin[CROPS]
        for kind, ref in _refs(crops.get("refs")).items():
            out[ref] = (asset_id, crops["sha256"][kind])
    return out


def after_decision(pin: dict[str, Any], decision: dict[str, Any]) -> dict[str, Any]:
    """The pin with the owner's decision on its latest cut. Review L-1: rejecting a newer cut while other crops are
    approved only discards that cut; the approved crops stay the ones a draw uses."""
    if decision.get("status") == "rejected" and drawn_as(pin) is not None \
            and pin[CROPS].get("cutId") != decision.get("cutId"):
        return {k: v for k, v in pin.items() if k != CUT}
    return {**pin, CROPS: decision}


def crops_summary(pin: dict[str, Any] | None) -> dict[str, Any] | None:
    """What the page shows of a pin's crops: the latest cut and the owner's decision, without who or session."""
    if not isinstance(pin, dict):
        return None
    cut = pin.get(CUT) if isinstance(pin.get(CUT), dict) else None
    crops = pin.get(CROPS) if isinstance(pin.get(CROPS), dict) else None
    if cut is None and crops is None:
        return None
    return {
        "cut": ({k: cut.get(k) for k in ("cutId", "imageRef", "refs", "errors", "at")} if cut else None),
        "decision": ({k: crops.get(k) for k in ("status", "cutId", "imageRef", "refs", "at")} if crops else None),
        "usable": drawn_as(pin) is not None,
    }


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
        PIN_STALE: "has a pinned picture from before its look was approved again (if the Direction then says Step 3 "
                   "changed, make a new direction too)",
        PIN_OTHER_CARD: "has a pinned picture on another sheet than the one its record names",
        PIN_OTHER_PICTURE: "would be drawn from a picture that is not the one the owner pinned",
        NOT_A_RECORD: "has no approved Step 3 record to pin a picture to",
    }.get(reason, "has no pinned picture")
    return (f"{shot_id}: {asset_id} {what}. Pin the approved picture in Step 3 (Characters & Places), "
            "then draw this shot.")
