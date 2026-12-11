"""Phase A (CC-1 to CC-3) phase-end mutation follow-up: tests for the survivors of the full campaigns on
``app/core/rc4_picture_pins.py`` and ``app/api/routes/rc4_picture_pins.py`` (campaigns 20261211T215819 and
20261211T224145, ``docs/audit/character-identity-2026-12-11/phaseA/mutation``).

Each test names what a surviving mutant changed: the codes the page maps and the owner's words (an exact contract), the
defensive branches for malformed stored documents, and the route helpers the other tests replace with fakes.

Invented data only. Offline and $0.
"""

from __future__ import annotations

import hashlib
import logging
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.config import get_settings
from app.core import rc4_picture_pins as P  # noqa: N812 - the module under test
from app.services import rc3_identity_assets as assets
from tests import test_rc4_cc1_picture_pins as cc1
from tests import test_rc4_cc2_approved_crops as cc2

route_world = cc1.route_world  # the shared fixtures (bound by name, so pytest finds them here)
world = cc2.world
USER = cc1.USER
SESSION = cc1.SESSION


# --- the codes the page maps, and the owner's words ------------------------------------------------------------------------


def test_the_codes_are_the_pages_contract():
    assert {
        "SCHEMA": P.SCHEMA, "COLLECTION": P.COLLECTION, "CROPS_SCHEMA": P.CROPS_SCHEMA, "WHOLE": P.WHOLE,
        "NOT_APPROVED": P.NOT_APPROVED, "NO_CARD": P.NO_CARD, "OTHER_CARD": P.OTHER_CARD, "NO_PICTURE": P.NO_PICTURE,
        "DRAWN_FROM_OTHER": P.DRAWN_FROM_OTHER, "DRAWN_FROM_OLDER": P.DRAWN_FROM_OLDER,
        "SHEET_CHANGED": P.SHEET_CHANGED, "RECORD_CHANGED": P.RECORD_CHANGED, "BAD_KEY": P.BAD_KEY,
        "PIN_MISSING": P.PIN_MISSING, "PIN_STALE": P.PIN_STALE, "PIN_OTHER_CARD": P.PIN_OTHER_CARD,
        "PIN_OTHER_PICTURE": P.PIN_OTHER_PICTURE, "NOT_A_RECORD": P.NOT_A_RECORD,
        "CROPS_NONE": P.CROPS_NONE, "CROPS_WAITING": P.CROPS_WAITING, "CROPS_REJECTED": P.CROPS_REJECTED,
        "CROPS_OTHER_PICTURE": P.CROPS_OTHER_PICTURE, "NOT_PINNED": P.NOT_PINNED, "NO_PIN": P.NO_PIN,
        "CUT_CHANGED": P.CUT_CHANGED, "CROPS_UNREADABLE": P.CROPS_UNREADABLE, "CROPS_INCOMPLETE": P.CROPS_INCOMPLETE,
        "CROPS_CHANGED": P.CROPS_CHANGED,
    } == {
        "SCHEMA": "rc4.picture_pin.v1", "COLLECTION": "rc3StatePictures", "CROPS_SCHEMA": "rc4.pin_crops.v1",
        "WHOLE": "whole",
        "NOT_APPROVED": "state_not_approved", "NO_CARD": "state_has_no_sheet", "OTHER_CARD": "sheet_is_another_card",
        "NO_PICTURE": "sheet_has_no_picture", "DRAWN_FROM_OTHER": "drawn_from_another_record",
        "DRAWN_FROM_OLDER": "drawn_from_an_older_version", "SHEET_CHANGED": "sheet_changed",
        "RECORD_CHANGED": "record_changed", "BAD_KEY": "bad_key",
        "PIN_MISSING": "no_pin", "PIN_STALE": "pin_for_an_older_version", "PIN_OTHER_CARD": "pin_for_another_card",
        "PIN_OTHER_PICTURE": "not_the_pinned_picture", "NOT_A_RECORD": "no_approved_record",
        "CROPS_NONE": "no_crops_cut", "CROPS_WAITING": "crops_not_approved", "CROPS_REJECTED": "crops_rejected",
        "CROPS_OTHER_PICTURE": "crops_of_another_picture", "NOT_PINNED": "not_the_pinned_picture", "NO_PIN": "no_pin",
        "CUT_CHANGED": "cut_changed", "CROPS_UNREADABLE": "crops_unreadable", "CROPS_INCOMPLETE": "crops_incomplete",
        "CROPS_CHANGED": "crops_changed",
    }


@pytest.mark.parametrize("reason,words", [
    (P.PIN_MISSING, "has no picture the owner pinned for its approved look"),
    (P.PIN_STALE, "has a pinned picture from before its look was approved again (if the Direction then says Step 3 "
                  "changed, make a new direction too)"),
    (P.PIN_OTHER_CARD, "has a pinned picture on another sheet than the one its record names"),
    (P.PIN_OTHER_PICTURE, "would be drawn from a picture that is not the one the owner pinned"),
    (P.NOT_A_RECORD, "has no approved Step 3 record to pin a picture to"),
    ("anything else", "has no pinned picture"),
])
def test_the_hold_messages_word_for_word(reason, words):
    assert P.message(reason, "CHAR:C_NARIN", "SH01") == (
        f"SH01: CHAR:C_NARIN {words}. Pin the approved picture in Step 3 (Characters & Places), then draw this shot.")


@pytest.mark.parametrize("reason,words", [
    (P.CROPS_NONE, "has no identity crops cut from its pinned picture"),
    (P.CROPS_WAITING, "has identity crops waiting for the owner's approval"),
    (P.CROPS_REJECTED, "has identity crops the owner rejected"),
    (P.CROPS_OTHER_PICTURE, "has approved identity crops of another picture than the pinned one"),
    (P.NOT_PINNED, "would be sent a sheet that is not its pinned picture"),
    ("anything else", "has no approved identity crops"),
])
def test_the_crop_hold_messages_word_for_word(reason, words):
    assert P.crops_message(reason, "CHAR:C_NARIN", "SH01") == (
        f"SH01: CHAR:C_NARIN {words}. Cut and approve the crops of its pinned picture in Step 3 "
        "(Characters & Places), then draw this shot.")


def test_history_keeps_at_most_twenty_earlier_pins():
    doc = None
    for n in range(25):
        doc = P.with_history(doc, {**cc2.pin(), "at": str(n)})
    assert len(doc["history"]) == 20 and doc["history"][0]["at"] == "23" and doc["history"][-1]["at"] == "4"


# --- the look a picture must show: malformed stored records ------------------------------------------------------------------


def fact(text):
    return {"text": {"en": text}, "origin": "design", "evidence": [], "by": "owner:o", "at": "t", "suggestedBy": None,
            "unverified": False, "override": None, "others": []}


def test_look_of_reads_only_a_named_state_and_only_dict_layers():
    content = {"shared": "not a layer", "states": [{"appearance": {"outfit": fact("coat")}},  # a state with no key
                                                   {"stateKey": "adult", "appearance": {"outfit": fact("coat")}}]}
    assert P.look_of(content, None) is None  # a key that is no string names no state, even one stored without a key
    assert P.look_of(content, "adult") == [{"outfit": {"en": "coat"}}, {"visibility": []}]  # no modifies: no base layer
    assert P.look_of({"states": [{"stateKey": "adult", "modifies": 5, "appearance": {}}]}, "adult") == [
        {}, {}, {"visibility": []}]


def test_look_of_counts_lists_and_values_and_drops_what_is_no_fact():
    content = {"states": [{"stateKey": "adult", "appearance": {
        "accessories": [fact("umbrella"), "a bare string"], "outfit": "a bare string", "notes": fact("no look field")}}]}
    assert P.look_of(content, "adult")[1] == {"accessories": [{"en": "umbrella"}, None], "outfit": None}


def test_look_of_reads_the_visibility_rules_as_they_count():
    content = {"states": [{"stateKey": "adult", "appearance": {}}], "visibility": [
        {"ruleKey": "b", "when": "rain", "stated": fact("face hidden")},
        {"when": "always", "stated": "not a fact"},
        "not a rule",
    ]}
    assert P.look_of(content, "adult")[-1] == {"visibility": [
        ["", {"when": "always"}, None],
        ["b", {"when": "rain"}, {"en": "face hidden"}],
    ]}


def test_a_state_named_by_the_approved_parts_but_missing_from_the_content_is_not_approved():
    approved = {"content": {"states": []}, "parts": ["state_adult"], "digest": "dg3"}
    assert cc1.make(approved=approved) == (None, P.NOT_APPROVED)


# --- crops: malformed stored documents and exact shapes ----------------------------------------------------------------------


def test_a_cut_keeps_the_crop_calls_reading_and_never_none_for_its_lists():
    doc = cc2.crop_doc(boxes=None, errors=None)
    out = P.cut_of(cc2.pin(), doc, "c1", "t1")
    assert out == {"cutId": "c1", "imageRef": cc2.IMAGE, "sheetSha256": cc2.SHA,
                   "refs": {"face": cc2.FACE, "body": cc2.BODY, "torso": cc2.TORSO},
                   "sha256": {"face": cc2.CROP_SHA[cc2.FACE], "body": cc2.CROP_SHA[cc2.BODY],
                              "torso": cc2.CROP_SHA[cc2.TORSO]},
                   "boxes": {}, "errors": [], "hairColour": "black", "eyeColour": "brown", "at": "t1"}
    assert P.cut_of(cc2.pin(), cc2.crop_doc(), "c1", "t1")["boxes"] == {"face": [1, 2, 3, 4]}


def test_a_decision_records_when_it_was_made():
    assert cc2.decided()["at"] == "t2"
    rejected, _ = P.decide_crops(cc2.pin(cut=cc2.cut()), "c1", "rejected", None, by="b", at="t9", decided_in="s")
    assert rejected == {"schema": P.CROPS_SCHEMA, "status": "rejected", "cutId": "c1", "imageRef": cc2.IMAGE,
                        "sheetSha256": cc2.SHA, "refs": {"face": cc2.FACE, "body": cc2.BODY, "torso": cc2.TORSO},
                        "by": "b", "at": "t9", "decidedIn": "s"}


def test_malformed_stored_crops_are_never_usable_and_never_raise():
    assert P._refs(["face"]) == {} and P._refs(None) == {}
    assert P.approved_crops("not a pin") is None
    assert P.approved_crops(cc2.pin(cut=cc2.cut(), crops={**cc2.decided(), "sha256": ["x"]})) is None
    assert P.crops_refusal(cc2.pin(crops="not a decision"), cc2.IMAGE) == P.CROPS_NONE
    assert P.crops_refusal(cc2.pin(crops=cc2.decided("rejected"), cut="not a cut"), cc2.IMAGE) == P.CROPS_REJECTED
    assert P.crops_summary(cc2.pin(cut="not a cut", crops="not a decision")) is None


def test_the_pages_crop_summary_word_for_word():
    assert P.crops_summary(cc2.pinned_with_crops()) == {
        "cut": {"cutId": "c1", "imageRef": cc2.IMAGE, "refs": {"face": cc2.FACE, "body": cc2.BODY, "torso": cc2.TORSO},
                "errors": [], "at": "t1"},
        "decision": {"status": "approved", "cutId": "c1", "imageRef": cc2.IMAGE,
                     "refs": {"face": cc2.FACE, "body": cc2.BODY, "torso": cc2.TORSO}, "at": "t2"},
        "usable": True,
    }
    assert P.crops_summary(cc2.pin(cut=cc2.cut()))["decision"] is None
    assert P.crops_summary(cc2.pin(crops=cc2.decided()))["cut"] is None


@pytest.mark.parametrize("package", [
    None, {}, {"lookup": {"C_NARIN": "not an item"}},
    {"lookup": {"C_NARIN": {"approved": False, "recordKey": "chr_narin"}}},
    {"lookup": {"C_NARIN": {"approved": True}}},
    {"lookup": {"C_NARIN": {"approved": True, "recordKey": "chr_narin"}}, "entries": {"chr_narin": "not an entry"}},
])
def test_entry_of_is_none_none_none_for_anything_not_an_approved_record(package):
    assert P.entry_of(package, "C_NARIN") == (None, None, None)


def test_a_pin_never_counts_for_an_unknown_card():
    package = cc1.package()
    pin = {**cc1.make()[0], "cardId": None}
    assert P.judge(pin, package, "C_NARIN", None, cc1.IMAGE) == P.PIN_OTHER_CARD


# --- the routes: paths, limits, words ----------------------------------------------------------------------------------------


def test_the_routes_and_their_paths():
    from app.api.routes import rc4_picture_pins as route

    assert route.router.prefix == "/rc4-picture-pins" and route.MOST_PINS == 500
    assert sorted((r.path, sorted(r.methods)) for r in route.router.routes) == [
        ("/rc4-picture-pins", ["GET"]), ("/rc4-picture-pins", ["POST"]),
        ("/rc4-picture-pins/crops", ["POST"]), ("/rc4-picture-pins/crops/decision", ["POST"]),
    ]


BODY_DEFAULTS = {"PicturePinRequest": {"image_ref": "x", "version": 1}, "CropCutRequest": {"image_ref": "x"},
                 "CropDecisionRequest": {"cut_id": "c1", "decision": "approved"}}


@pytest.mark.parametrize("model,over", [
    ("PicturePinRequest", {"image_ref": ""}), ("PicturePinRequest", {"image_ref": "x" * 2049}),
    ("PicturePinRequest", {"version": 0}),
    ("CropCutRequest", {"image_ref": ""}), ("CropCutRequest", {"image_ref": "x" * 2049}),
    ("CropDecisionRequest", {"cut_id": "a/b"}), ("CropDecisionRequest", {"image_ref": "x" * 2049}),
    ("CropDecisionRequest", {"decision": "maybe"}),
])
def test_the_bodies_refuse_what_is_out_of_bounds(model, over):
    from app.api.routes import rc4_picture_pins as route

    base = {"project_id": "p", "record_key": "chr_narin", "state_key": "adult", **BODY_DEFAULTS[model]}
    with pytest.raises(ValidationError):
        getattr(route, model)(**{**base, **over})


@pytest.mark.parametrize("model,over", [
    ("PicturePinRequest", {"image_ref": "x" * 2048, "version": 1}), ("CropCutRequest", {"image_ref": "x" * 2048}),
    ("CropDecisionRequest", {"image_ref": "x" * 2048, "cut_id": None, "decision": "whole"}),
])
def test_the_bodies_take_what_is_at_the_bounds(model, over):
    from app.api.routes import rc4_picture_pins as route

    base = {"project_id": "p", "record_key": "chr_narin", "state_key": "adult", **BODY_DEFAULTS[model]}
    getattr(route, model)(**{**base, **over})


def test_the_switch_refusals_word_for_word(monkeypatch):
    from app.api.routes import rc4_picture_pins as route

    s = get_settings()
    monkeypatch.setattr(s, "rc4_picture_pins_enabled", False)
    monkeypatch.setattr(s, "rc4_approved_crops_enabled", False)
    with pytest.raises(HTTPException) as err:
        route._on()
    assert (err.value.status_code, err.value.detail) == (404, {"code": "picture_pins_disabled",
                                                               "message": "Picture pins are off for this deployment"})
    with pytest.raises(HTTPException) as err:
        route._crops_on()
    assert (err.value.status_code, err.value.detail) == (404, {"code": "approved_crops_disabled",
                                                               "message": "Approved crops are off for this deployment"})
    assert route._refused("c", "m").detail == {"code": "c", "message": "m"} and route._refused("c", "m").status_code == 409


# --- the route helpers the other tests replace with fakes ---------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_sheet_card_is_found_among_the_character_and_object_sheets(monkeypatch):
    from app.api.routes import rc4_picture_pins as route
    from app.services import firestore

    class Runs:
        async def list_character_props(self, project_id):
            return [{"id": "prop_a"}, {"id": "prop_narin", "name": "C_NARIN"}]

        async def list_object_props(self, project_id):
            return [{"id": "prop_sword"}]

    monkeypatch.setattr(firestore, "get_rc3_run_service", lambda: Runs())
    assert await route._sheet_card("p", "prop_narin") == {"id": "prop_narin", "name": "C_NARIN"}
    assert await route._sheet_card("p", "prop_sword") == {"id": "prop_sword"}
    assert await route._sheet_card("p", "prop_gone") is None


@pytest.mark.asyncio
async def test_a_pictures_bytes_are_read_and_a_failed_read_is_no_picture(monkeypatch, caplog):
    from app.api.routes import rc4_picture_pins as route
    from app.services import s3

    async def download(url):
        if url == "bad":
            raise RuntimeError("unreachable")
        return b"bytes of " + url.encode()

    monkeypatch.setattr(s3, "download_image", download)
    assert await route._image_sha("u") == hashlib.sha256(b"bytes of u").hexdigest()
    assert await route._bytes_sha("u") == (b"bytes of u", hashlib.sha256(b"bytes of u").hexdigest())
    with caplog.at_level(logging.WARNING, logger=route.logger.name):
        assert await route._image_sha("bad") is None
        assert await route._bytes_sha("bad") == (None, None)
    assert [r.getMessage() for r in caplog.records] == ["[RC4-PIN] the sheet picture could not be read",
                                                        "[RC4-PIN] a picture could not be read"]


@pytest.mark.asyncio
async def test_a_pin_is_read_when_it_exists(monkeypatch):
    from app.api.routes import rc4_picture_pins as route
    from app.services import firestore

    stored = {"projects/p/rc3StatePictures/a__b": {"schema": P.SCHEMA}}

    class Ref:
        def __init__(self, path):
            self.path = path

        async def get(self, transaction=None):
            doc = stored.get(self.path)
            return SimpleNamespace(exists=doc is not None, to_dict=lambda: doc)

    monkeypatch.setattr(firestore, "get_db", lambda: SimpleNamespace(document=Ref))
    assert await route._read_pin("projects/p/rc3StatePictures/a__b") == {"schema": P.SCHEMA}
    assert await route._read_pin("projects/p/rc3StatePictures/none") is None


@pytest.mark.asyncio
async def test_a_first_pin_and_a_first_change_start_from_nothing(monkeypatch):
    from google.cloud import firestore as gcf

    from app.api.routes import rc4_picture_pins as route
    from app.services import firestore

    seen, written = [], []

    class Tx:
        def set(self, ref, doc):
            written.append(doc)

    class Ref:
        async def get(self, transaction=None):
            return SimpleNamespace(exists=False, to_dict=lambda: {"left": "over"})

    def transactional(fn):
        async def run(tx):
            return await fn(tx)
        return run

    monkeypatch.setattr(gcf, "async_transactional", transactional)
    monkeypatch.setattr(firestore, "get_db", lambda: SimpleNamespace(document=lambda path: Ref(), transaction=Tx))
    doc = await route._store("x", cc2.pin())
    assert doc == {**cc2.pin(), "history": []}

    def change(now):
        seen.append(now)
        return {"made": True}, None

    assert await route._update("x", change) == ({"made": True}, None) and seen == [None]


@pytest.mark.asyncio
async def test_the_list_reads_at_most_five_hundred_pins(monkeypatch):
    from app.api.routes import rc3_step3_records as step3_routes
    from app.api.routes import rc4_picture_pins as route
    from app.services import firestore

    monkeypatch.setattr(get_settings(), "rc4_picture_pins_enabled", True)
    limits = []

    async def allowed(project_id, user, *, write):
        return "projects/p"

    class Coll:
        def limit(self, n):
            limits.append(n)
            return self

        async def stream(self):
            return
            yield

    monkeypatch.setattr(step3_routes, "_allowed", allowed)
    monkeypatch.setattr(firestore, "get_db", lambda: SimpleNamespace(collection=lambda path: Coll()))
    assert await route.list_pins("p", USER) == {"pins": []} and limits == [500]


# --- the pin route: refusals word for word, what it reads, what it logs --------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("read", [
    SimpleNamespace(exists=False, history={"head": {"approvedVersion": 3}}, stored_errors=[], seal_errors=[]),
    SimpleNamespace(exists=True, history=None, stored_errors=[], seal_errors=[]),
    SimpleNamespace(exists=True, history={"head": {"approvedVersion": 3}}, stored_errors=["x"], seal_errors=[]),
    SimpleNamespace(exists=True, history={"head": {"approvedVersion": 3}}, stored_errors=[], seal_errors=["x"]),
])
async def test_an_unreadable_record_is_refused(route_world, monkeypatch, read):
    from app.api.routes import rc3_step3_records as step3_routes

    route, state = route_world

    async def read_for_page(root, key):
        return read

    monkeypatch.setattr(step3_routes, "read_for_page", read_for_page)
    with pytest.raises(HTTPException) as err:
        await route.pin_picture(route.PicturePinRequest(project_id="p", record_key="chr_narin", state_key="adult",
                                                        image_ref=cc1.IMAGE, version=3), USER, SESSION)
    assert err.value.detail == {"code": "record_unreadable", "message": "This record cannot be read"}
    assert state.written == []


@pytest.mark.asyncio
@pytest.mark.parametrize("case,detail,http", [
    ("not_approver", {"code": "not_an_approver", "message": "Only the approver may pin a picture"}, 403),
    ("no_version", {"code": P.NOT_APPROVED, "message": "This record has no approved version"}, 409),
    ("approved_again", {"code": P.RECORD_CHANGED, "message": "This look was approved again since the page was read"},
     409),
    ("sheet_changed", {"code": P.SHEET_CHANGED, "message": "The sheet's picture changed since the page showed it"}, 409),
    ("other_state", {"code": P.NOT_APPROVED, "message": "This picture cannot be pinned"}, 409),
])
async def test_the_pin_routes_refusals_word_for_word(route_world, case, detail, http):
    route, state = route_world
    key, image, version = "adult", cc1.IMAGE, 3
    if case == "not_approver":
        state.approver = False
    elif case == "no_version":
        state.number = None
    elif case == "approved_again":
        version = 2
    elif case == "sheet_changed":
        image = "https://cdn/what-the-owner-saw.png"
    else:
        key = "elderly"
    with pytest.raises(HTTPException) as err:
        await route.pin_picture(route.PicturePinRequest(project_id="p", record_key="chr_narin", state_key=key,
                                                        image_ref=image, version=version), USER, SESSION)
    assert (err.value.status_code, err.value.detail) == (http, detail)


@pytest.mark.asyncio
async def test_the_pin_route_reads_the_state_card_and_picture_it_pins(route_world, monkeypatch):
    """The state is found among stored entries that are not all states; its card is read by its ID; a picture drawn from
    the current version reads no older content; the pin is logged."""
    from app.core import rc3_step3_versions

    route, state = route_world
    asked_cards, asked_versions = [], []
    content = {"states": ["not a state", {"stateKey": "child", "sheet": {"cardId": "prop_child"}},
                          {"stateKey": "adult", "sheet": {"cardId": "prop_narin"}}]}

    def approved(history, n):
        asked_versions.append(n)
        return {"content": content, "parts": ["state_adult"], "digest": "dg3"}

    async def sheet_card(project_id, card_id):
        asked_cards.append(card_id)
        return cc1.prop() if card_id == "prop_narin" else None

    monkeypatch.setattr(rc3_step3_versions, "approved", approved)
    monkeypatch.setattr(route, "_sheet_card", sheet_card)
    logs = []
    monkeypatch.setattr(route.logger, "info", lambda text: logs.append(text))
    out = await route.pin_picture(route.PicturePinRequest(project_id="p", record_key="chr_narin", state_key="adult",
                                                          image_ref=cc1.IMAGE, version=3), USER, SESSION)
    assert out["pin"]["cardId"] == "prop_narin" and asked_cards == ["prop_narin"]
    assert asked_versions == [3]  # drawn from version 3, the approved one: no older content read
    assert logs == ["[RC4-PIN] chr_narin/adult v3 pinned in p"]


@pytest.mark.asyncio
@pytest.mark.parametrize("content,asked", [
    ({"states": [{"stateKey": "adult", "sheet": None}]}, []),  # a state with no sheet: no card is read
    ({"states": [{"stateKey": "adult", "sheet": {"cardId": ""}}]}, []),
    ({"states": [{"stateKey": "adult", "sheet": {"cardId": 7}}]}, []),
    ({}, []),
])
async def test_the_pin_route_reads_no_card_a_state_does_not_name(route_world, monkeypatch, content, asked):
    from app.core import rc3_step3_versions

    route, state = route_world
    asked_cards = []

    async def sheet_card(project_id, card_id):
        asked_cards.append(card_id)
        return cc1.prop()

    monkeypatch.setattr(rc3_step3_versions, "approved", lambda h, n: {"content": content, "parts": ["state_adult"],
                                                                     "digest": "dg3"})
    monkeypatch.setattr(route, "_sheet_card", sheet_card)
    with pytest.raises(HTTPException) as err:
        await route.pin_picture(route.PicturePinRequest(project_id="p", record_key="chr_narin", state_key="adult",
                                                        image_ref=cc1.IMAGE, version=3), USER, SESSION)
    assert asked_cards == asked and err.value.detail["code"] in (P.NO_CARD, P.NOT_APPROVED)


@pytest.mark.asyncio
@pytest.mark.parametrize("image", [None, "", 7])
async def test_the_pin_route_reads_no_bytes_of_a_card_without_a_picture(route_world, monkeypatch, image):
    route, state = route_world
    read = []

    async def sheet_card(project_id, card_id):
        return cc1.prop(designSheetImageRef=image)

    async def image_sha(url):
        read.append(url)
        return cc1.SHA

    monkeypatch.setattr(route, "_sheet_card", sheet_card)
    monkeypatch.setattr(route, "_image_sha", image_sha)
    with pytest.raises(HTTPException) as err:
        await route.pin_picture(route.PicturePinRequest(project_id="p", record_key="chr_narin", state_key="adult",
                                                        image_ref=cc1.IMAGE, version=3), USER, SESSION)
    assert read == [] and err.value.detail["code"] == P.NO_PICTURE


@pytest.mark.asyncio
async def test_the_pin_route_reads_the_older_content_a_picture_was_drawn_from(route_world, monkeypatch):
    from app.core import rc3_step3_versions

    route, state = route_world
    asked = []

    def approved(history, n):
        asked.append(n)
        return cc1.approved() if n == 3 else {"content": {"states": []}}

    async def sheet_card(project_id, card_id):
        return cc1.prop(sheetDraw={"fromRecord": {"source": {"recordKey": "chr_narin", "stateKey": "adult",
                                                             "version": 2}}})

    monkeypatch.setattr(rc3_step3_versions, "approved", approved)
    monkeypatch.setattr(route, "_sheet_card", sheet_card)
    with pytest.raises(HTTPException) as err:
        await route.pin_picture(route.PicturePinRequest(project_id="p", record_key="chr_narin", state_key="adult",
                                                        image_ref=cc1.IMAGE, version=3), USER, SESSION)
    assert asked == [3, 2] and err.value.detail["code"] == P.DRAWN_FROM_OLDER  # version 2 shows another look


# --- the crop routes: words, logs, the card name the cut is given --------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_crop_routes_word_for_word_and_their_logs(world, monkeypatch):
    route, state = world
    logs = []
    monkeypatch.setattr(route.logger, "info", lambda text: logs.append(text))
    state.pin = None
    with pytest.raises(HTTPException) as err:
        await route.cut_crops(cc2.cut_body(route), USER, SESSION)
    assert err.value.detail == {"code": P.NO_PIN, "message": "Pin the picture first"}
    state.pin = cc2.pin()
    with pytest.raises(HTTPException) as err:
        await route.cut_crops(cc2.cut_body(route, image_ref="https://cdn/shown.png"), USER, SESSION)
    assert err.value.detail == {"code": P.SHEET_CHANGED, "message": "The pinned picture changed since the page showed it"}
    state.downloads[cc2.IMAGE] = b"redrawn"
    with pytest.raises(HTTPException) as err:
        await route.cut_crops(cc2.cut_body(route), USER, SESSION)
    assert err.value.detail == {"code": P.SHEET_CHANGED, "message": "The pinned picture's file is not the one the "
                                                                    "owner pinned; pin it again"}
    state.downloads[cc2.IMAGE] = cc2.BYTES
    state.crops_doc = None
    with pytest.raises(HTTPException) as err:
        await route.cut_crops(cc2.cut_body(route), USER, SESSION)
    assert (err.value.status_code, err.value.detail) == (502, {"code": "crop_failed", "message": "The crops could not "
                                                                                                "be cut from the pinned "
                                                                                                "picture"})
    state.crops_doc = cc2.crop_doc(cutId=None)
    state.meanwhile = lambda p: {**p, "sha256": "a" * 64}
    with pytest.raises(HTTPException) as err:
        await route.cut_crops(cc2.cut_body(route), USER, SESSION)
    assert err.value.detail == {"code": P.SHEET_CHANGED, "message": "The pin changed while the crops were cut"}
    state.meanwhile = None
    await route.cut_crops(cc2.cut_body(route), USER, SESSION)
    cut_id = state.pin["cut"]["cutId"]
    assert logs == [f"[RC4-PIN] crops {cut_id} cut for chr_narin/adult in p by owner:owner-1"]
    assert cut_id.count("-") == 1 and len(cut_id.split("-")[0]) == 14  # a time and random bytes, never one ID twice
    with pytest.raises(HTTPException) as err:
        await route.decide_crops(cc2.decision_body(route, cut_id="c0"), USER, SESSION)
    assert err.value.detail == {"code": P.CUT_CHANGED, "message": "These crops cannot be decided"}
    state.meanwhile = lambda p: {**p, "cut": {**p["cut"], "cutId": "other"}}
    with pytest.raises(HTTPException) as err:
        await route.decide_crops(cc2.decision_body(route, cut_id=cut_id), USER, SESSION)
    assert err.value.detail == {"code": P.CUT_CHANGED, "message": "The crops changed since the page showed them"}
    state.meanwhile = None
    await route.decide_crops(cc2.decision_body(route, cut_id=cut_id, decision="rejected"), USER, SESSION)
    assert logs[-1] == f"[RC4-PIN] crops {cut_id} rejected for chr_narin/adult in p"


@pytest.mark.asyncio
async def test_the_cut_is_given_the_cards_name_or_the_record_key(world, monkeypatch):
    route, state = world
    names = []

    async def sheet_card(project_id, card_id):
        names.append(card_id)
        return None

    monkeypatch.setattr(route, "_sheet_card", sheet_card)
    await route.cut_crops(cc2.cut_body(route), USER, SESSION)
    assert names == ["prop_narin"] and state.cut_calls[0]["name"] == "chr_narin"
    state.pin = {**cc2.pin(), "cardId": None}
    names.clear()
    await route.cut_crops(cc2.cut_body(route, force=True), USER, SESSION)
    assert names == []  # no card to read


@pytest.mark.asyncio
async def test_approving_reads_only_the_crops_of_the_cut_the_owner_saw(world, monkeypatch):
    route, state = world
    state.pin = cc2.pin(cut=cc2.cut())
    read = []
    real = route._bytes_sha

    async def bytes_sha(url):
        read.append(url)
        return await real(url)

    monkeypatch.setattr(route, "_bytes_sha", bytes_sha)
    with pytest.raises(HTTPException):
        await route.decide_crops(cc2.decision_body(route, cut_id="c0"), USER, SESSION)
    assert read == []  # another cut than the page showed: nothing read
    await route.decide_crops(cc2.decision_body(route, decision="rejected"), USER, SESSION)
    assert read == []  # a rejection reads no crop
    state.pin = cc2.pin(cut=cc2.cut())
    await route.decide_crops(cc2.decision_body(route), USER, SESSION)
    assert sorted(read) == sorted([cc2.FACE, cc2.BODY, cc2.TORSO])


@pytest.mark.asyncio
async def test_the_approver_rule_for_crops_word_for_word(world):
    route, state = world
    state.approver = False
    with pytest.raises(HTTPException) as err:
        await route.cut_crops(cc2.cut_body(route), USER, SESSION)
    assert (err.value.status_code, err.value.detail) == (403, {"code": "not_an_approver",
                                                               "message": "Only the approver may decide a picture's crops"})


@pytest.mark.asyncio
async def test_the_whole_picture_needs_the_identity_crops_and_the_fact_gate_word_for_word(world, monkeypatch):
    route, state = world
    monkeypatch.setattr(get_settings(), "rc3_identity_assets_enabled", False)
    with pytest.raises(HTTPException) as err:
        await route.decide_crops(cc2.decision_body(route, cut_id=None, decision="whole", image_ref=cc2.IMAGE), USER,
                                 SESSION)
    assert (err.value.status_code, err.value.detail) == (404, {"code": "approved_crops_disabled",
                                                               "message": "Approved crops are off for this deployment"})


def test_the_service_imports_the_pin_rules_it_uses():
    assert assets.pins_core is P


# --- second follow-up: survivors of the final campaigns on c86a234f6 (phaseA/final2) --------------------------------------------


def test_the_whole_picture_decision_word_for_word():
    decision, why = P.decide_whole(cc2.pin(), by="owner:owner-1", at="t5", decided_in="s1")
    assert why is None and decision == {"schema": P.CROPS_SCHEMA, "status": P.WHOLE, "cutId": None,
                                        "imageRef": cc2.IMAGE, "sheetSha256": cc2.SHA, "refs": {},
                                        "by": "owner:owner-1", "at": "t5", "decidedIn": "s1"}


def test_a_cut_keeps_the_crop_calls_errors():
    assert P.cut_of(cc2.pin(), cc2.crop_doc(errors=["FACE_BOX_TOO_SMALL"]), "c1", "t")["errors"] == [
        "FACE_BOX_TOO_SMALL"]


def test_the_router_and_one_character_addresses():
    from app.api.routes import rc4_picture_pins as route

    assert route.router.tags == ["rc4-picture-pins"]
    base = {"project_id": "p", "record_key": "chr_narin", "state_key": "adult"}
    route.PicturePinRequest(**base, image_ref="x", version=1)
    route.CropCutRequest(**base, image_ref="x")


@pytest.mark.asyncio
async def test_the_crop_routes_ask_step3s_rule_for_a_write(world, monkeypatch):
    """Like a pin (CC-1 review M-5): cutting and deciding crops are writes, so Step 3's rule is asked for one."""
    from app.api.routes import rc3_step3_records as step3_routes

    route, state = world
    asked = []

    async def allowed(project_id, user, *, write):
        asked.append(write)
        return f"projects/{project_id}"

    monkeypatch.setattr(step3_routes, "_allowed", allowed)
    state.pin = cc2.pin(cut=cc2.cut())
    await route.cut_crops(cc2.cut_body(route), USER, SESSION)
    await route.decide_crops(cc2.decision_body(route, decision="rejected"), USER, SESSION)
    await route.decide_crops(cc2.decision_body(route, cut_id=None, decision="whole", image_ref=cc2.IMAGE), USER, SESSION)
    assert asked == [True, True, True]


@pytest.mark.asyncio
async def test_the_whole_picture_route_word_for_word_and_its_log(world, monkeypatch):
    route, state = world
    logs = []
    monkeypatch.setattr(route.logger, "info", lambda text: logs.append(text))
    whole = {"cut_id": None, "decision": "whole", "image_ref": cc2.IMAGE}
    cases = [
        ("no_pin", {"code": P.NO_PIN, "message": "Pin the picture first"}),
        ("shown", {"code": P.SHEET_CHANGED, "message": "The pinned picture changed since the page showed it"}),
        ("bytes", {"code": P.SHEET_CHANGED, "message": "The pinned picture's file is not the one the owner pinned; pin "
                                                       "it again"}),
        ("meanwhile", {"code": P.SHEET_CHANGED, "message": "The pin changed since the page showed it"}),
    ]
    for case, detail in cases:
        state.pin, state.meanwhile, state.downloads[cc2.IMAGE] = cc2.pin(), None, cc2.BYTES
        body = cc2.decision_body(route, **whole)
        if case == "no_pin":
            state.pin = None
        elif case == "shown":
            body = cc2.decision_body(route, **{**whole, "image_ref": "https://cdn/shown.png"})
        elif case == "bytes":
            state.downloads[cc2.IMAGE] = b"redrawn"
        else:
            state.meanwhile = lambda p: {**p, "sha256": "a" * 64}
        with pytest.raises(HTTPException) as err:
            await route.decide_crops(body, USER, SESSION)
        assert err.value.detail == detail, case
    state.pin, state.meanwhile = cc2.pin(), None
    await route.decide_crops(cc2.decision_body(route, **whole), USER, SESSION)
    assert logs == ["[RC4-PIN] whole picture chosen for chr_narin/adult in p"]


@pytest.mark.asyncio
async def test_the_cut_is_booked_under_its_own_job_and_named_by_time_and_random_bytes(world):
    route, state = world
    await route.cut_crops(cc2.cut_body(route), USER, SESSION)
    cut_id = state.cut_calls[0]["cut_id"]
    stamp, random_part = cut_id.split("-")
    assert len(stamp) == 14 and stamp.isdigit() and len(random_part) == 8 and int(random_part, 16) >= 0
    assert state.cut_calls[0]["job"] == f"identity-crop-chr_narin-adult-{cut_id}"


@pytest.mark.asyncio
async def test_failed_reads_are_logged_with_their_trace(monkeypatch, caplog):
    from app.api.routes import rc4_picture_pins as route
    from app.services import s3

    async def download(url):
        raise RuntimeError("unreachable")

    monkeypatch.setattr(s3, "download_image", download)
    with caplog.at_level(logging.WARNING, logger=route.logger.name):
        await route._image_sha("bad")
        await route._bytes_sha("bad")
    assert [bool(r.exc_info) for r in caplog.records] == [True, True]


@pytest.mark.asyncio
async def test_the_list_reads_the_projects_pin_collection(monkeypatch):
    from app.api.routes import rc3_step3_records as step3_routes
    from app.api.routes import rc4_picture_pins as route
    from app.services import firestore

    monkeypatch.setattr(get_settings(), "rc4_picture_pins_enabled", True)
    paths = []

    async def allowed(project_id, user, *, write):
        return "projects/p"

    class Coll:
        def limit(self, n):
            return self

        async def stream(self):
            return
            yield

    def collection(path):
        paths.append(path)
        return Coll()

    monkeypatch.setattr(step3_routes, "_allowed", allowed)
    monkeypatch.setattr(firestore, "get_db", lambda: SimpleNamespace(collection=collection))
    await route.list_pins("p", USER)
    assert paths == ["projects/p/rc3StatePictures"]


@pytest.mark.asyncio
async def test_the_pin_answer_carries_no_history(route_world):
    route, state = route_world
    earlier, _ = cc1.make(prop=cc1.prop(designSheetImageRef="https://cdn/old.png"))
    state.earlier = earlier
    out = await route.pin_picture(route.PicturePinRequest(project_id="p", record_key="chr_narin", state_key="adult",
                                                          image_ref=cc1.IMAGE, version=3), USER, SESSION)
    assert "history" not in out["pin"] and state.written[0]["history"]


@pytest.mark.asyncio
async def test_a_picture_drawn_from_version_one_reads_version_ones_look(route_world, monkeypatch):
    """The oldest version (1) counts as an older version a picture may have been drawn from."""
    from app.core import rc3_step3_versions

    route, state = route_world
    asked = []

    def approved(history, n):
        asked.append(n)
        return cc1.approved()

    async def sheet_card(project_id, card_id):
        return cc1.prop(sheetDraw={"fromRecord": {"source": {"recordKey": "chr_narin", "stateKey": "adult",
                                                             "version": 1}}})

    monkeypatch.setattr(rc3_step3_versions, "approved", approved)
    monkeypatch.setattr(route, "_sheet_card", sheet_card)
    out = await route.pin_picture(route.PicturePinRequest(project_id="p", record_key="chr_narin", state_key="adult",
                                                          image_ref=cc1.IMAGE, version=3), USER, SESSION)
    assert asked == [3, 1] and out["pin"]["drawnFrom"]["version"] == 1  # the same look in version 1: pinned
