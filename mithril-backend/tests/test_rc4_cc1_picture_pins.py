"""CC-1 (character consistency audit 2026-12-11, G-01/G-02/G-10; ``rc4_picture_pins_enabled``): an approved character
state is pinned to the exact picture the owner approved for it, and with the fact gate on a person's sheet picture is
approved only by that pin.

- the pin (``app/core/rc4_picture_pins.py``): what it names, what it refuses, when it counts;
- the fact gate: with pins, a person's sheet is ``step3_pin`` or held, never the Direction's stand-in; without pins (the
  switch off) exactly as before; items keep today's rule; the keyframe holds bytes that are not the pinned bytes;
- the reads (``pins_for``) and the owner's route (``/rc4-picture-pins``): switch, guards, approver, write, list;
- the page config says ``picturePins`` only while it is on, and the handlers read pins only with the switch.

Invented data only. Offline and $0.
"""

from __future__ import annotations

import hashlib
import inspect
import textwrap
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.config import get_settings
from app.core import rc4_fact_gate as g
from app.core import rc4_picture_pins as P  # noqa: N812 - the module under test
from app.services import rc4_fact_gate as gate_service
from app.workers.handlers import rc3_clip_generation, rc3_frame_generation

SWITCH = "rc4_picture_pins_enabled"
IMAGE = "https://cdn/narin-v3.png"
BYTES = b"narin picture"
SHA = hashlib.sha256(BYTES).hexdigest()


def approved(version_parts=("record", "state_adult"), card="prop_narin"):
    return {"content": {"states": [{"stateKey": "adult", "sheet": {"cardId": card} if card else None},
                                   {"stateKey": "child", "sheet": {"cardId": "prop_child"}}]},
            "parts": list(version_parts), "digest": "dg3"}


def prop(**over):
    base = {"id": "prop_narin", "designSheetImageRef": IMAGE, "sheetDrawnAt": 1700,
            "sheetDraw": {"fromRecord": {"source": {"recordKey": "chr_narin", "stateKey": "adult", "version": 3,
                                                    "digest": "dg3", "faceHiddenBy": []}}}}
    base.update(over)
    return base


def make(**over):
    kw = {"record_key": "chr_narin", "state_key": "adult", "version": 3, "approved": approved(), "prop": prop(),
          "sha256": SHA, "by": "owner:owner-1", "at": "2026-12-11T00:00:00+00:00", "decided_in": "k1:" + "a" * 64}
    kw.update(over)
    return P.make(**kw)


# --- the pin ------------------------------------------------------------------------------------------------------------


def test_the_switch_is_off_by_default_and_in_no_profile():
    from app.config import Settings
    from app.core import rc3_profiles

    assert Settings.model_fields[SWITCH].default is False
    assert all(SWITCH not in p for p in rc3_profiles.PROFILES.values())


def test_a_pin_names_the_version_the_card_the_picture_and_its_bytes():
    pin, why = make()
    assert why is None
    assert pin == {"schema": P.SCHEMA, "recordKey": "chr_narin", "stateKey": "adult", "version": 3, "digest": "dg3",
                   "cardId": "prop_narin", "imageRef": IMAGE, "sha256": SHA, "drawnAt": 1700,
                   "drawnFrom": {"recordKey": "chr_narin", "stateKey": "adult", "version": 3, "digest": "dg3"},
                   "by": "owner:owner-1", "at": "2026-12-11T00:00:00+00:00", "decidedIn": "k1:" + "a" * 64}


@pytest.mark.parametrize("over,code", [
    ({"record_key": "bad/key"}, P.BAD_KEY),
    ({"state_key": "a b"}, P.BAD_KEY),
    ({"approved": approved(version_parts=("record",))}, P.NOT_APPROVED),
    ({"state_key": "gone"}, P.NOT_APPROVED),
    ({"approved": approved(card=None)}, P.NO_CARD),
    ({"prop": prop(id="prop_other")}, P.OTHER_CARD),
    ({"prop": None}, P.OTHER_CARD),
    ({"prop": prop(designSheetImageRef="")}, P.NO_PICTURE),
    ({"sha256": None}, P.NO_PICTURE),
    ({"sha256": "abc"}, P.NO_PICTURE),
    ({"prop": prop(sheetDraw={"fromRecord": {"source": {"recordKey": "chr_eunho", "stateKey": "adult", "version": 3}}})},
     P.DRAWN_FROM_OTHER),
    ({"prop": prop(sheetDraw={"fromRecord": {"source": {"recordKey": "chr_narin", "stateKey": None, "version": 3}}})},
     P.DRAWN_FROM_OTHER),  # review L-1: a person's picture names its state
    ({"prop": prop(sheetDraw={"fromRecord": {"source": {"recordKey": "chr_narin", "stateKey": "adult", "version": 4}}})},
     P.DRAWN_FROM_OTHER),  # a newer version than the approved one
    ({"prop": prop(sheetDraw={"fromRecord": {"source": {"recordKey": "chr_narin", "stateKey": "adult", "version": 3,
                                                        "digest": "other"}}})}, P.DRAWN_FROM_OTHER),
    ({"prop": prop(sheetDraw={"fromRecord": {"source": {"recordKey": "chr_narin", "stateKey": "adult", "version": "3"}}})},
     P.DRAWN_FROM_OTHER),
    ({"prop": prop(sheetDraw={"fromRecord": {"source": {"recordKey": "chr_narin", "stateKey": "adult", "version": 2}}})},
     P.DRAWN_FROM_OLDER),  # older, and its look is not known (no drawn content)
])
def test_what_cannot_be_pinned(over, code):
    assert make(**over) == (None, code)


def test_a_sheet_not_drawn_from_a_record_can_be_pinned_and_says_so():
    pin, _ = make(prop=prop(sheetDraw={"fromRecord": {"source": None, "fallback": "not_approved"}}))
    assert pin["drawnFrom"] is None
    pin, _ = make(prop=prop(sheetDraw=None))
    assert pin["drawnFrom"] is None
    pin, _ = make(prop=prop(sheetDraw={"fromRecord": {"source": {"recordKey": "chr_narin", "stateKey": "adult",
                                                                 "version": 3}}}))
    assert pin["drawnFrom"]["digest"] is None  # the same version, its digest not recorded by the draw: allowed


def look(hair="black", outfit="coat", name="Narin"):
    fact = lambda text: {"text": {"en": text}, "origin": "design", "evidence": [], "by": "owner:o", "at": "t",  # noqa: E731
                         "suggestedBy": None, "unverified": False, "override": None, "others": []}
    return {"names": {"display": {"en": name}},
            "shared": {"hairColour": fact(hair)},
            "states": [{"stateKey": "adult", "sheet": {"cardId": "prop_narin"}, "appearance": {"outfit": fact(outfit)}},
                       {"stateKey": "child", "sheet": {"cardId": "prop_child"}, "appearance": {}}]}


OLDER = prop(sheetDraw={"fromRecord": {"source": {"recordKey": "chr_narin", "stateKey": "adult", "version": 2}}})


def test_review_m1_a_picture_from_before_an_approval_that_left_the_look_as_it_was_can_be_pinned():
    now = {**approved(), "content": look(name="Narin Kim")}  # only the name changed in version 3
    pin, why = make(approved=now, prop=OLDER, drawn_content=look())
    assert why is None and pin["drawnFrom"]["version"] == 2


def test_review_m1_only_the_look_fields_are_compared():
    drawn = look()
    drawn["shared"]["notes"] = "a field that is no look"
    now = {**approved(), "content": look()}
    assert make(approved=now, prop=OLDER, drawn_content=drawn)[1] is None


@pytest.mark.parametrize("drawn", [look(hair="red"), look(outfit="suit"), {"states": []}, None])
def test_review_m1_a_picture_from_before_the_look_changed_cannot_be_pinned(drawn):
    now = {**approved(), "content": look()}
    assert make(approved=now, prop=OLDER, drawn_content=drawn) == (None, P.DRAWN_FROM_OLDER)


CHILD_DRAWN = prop(sheetDraw={"fromRecord": {"source": {"recordKey": "chr_narin", "stateKey": "child", "version": 3}}})


def test_a_picture_drawn_for_another_state_with_another_look_cannot_be_pinned():
    now = {**approved(), "content": look()}  # adult wears a coat; child has no outfit of its own
    assert make(approved=now, prop=CHILD_DRAWN) == (None, P.DRAWN_FROM_OTHER)
    older = prop(sheetDraw={"fromRecord": {"source": {"recordKey": "chr_narin", "stateKey": "child", "version": 2}}})
    assert make(approved=now, prop=older, drawn_content=None) == (None, P.DRAWN_FROM_OTHER)


def test_phase_review_le_two_states_with_one_look_may_share_a_sheet_card():
    content = look()
    content["states"][1]["appearance"] = dict(content["states"][0]["appearance"])  # the child state looks the same
    now = {**approved(), "content": content}
    pin, why = make(approved=now, prop=CHILD_DRAWN)
    assert why is None and pin["drawnFrom"]["stateKey"] == "child"
    older = prop(sheetDraw={"fromRecord": {"source": {"recordKey": "chr_narin", "stateKey": "child", "version": 2}}})
    assert make(approved=now, prop=older, drawn_content=content)[1] is None  # drawn so in an older version, same look
    # mutation follow-up: the other state's look is read as it was drawn (the older version), not as it is now
    assert make(approved=now, prop=older, drawn_content=look(outfit="suit")) == (None, P.DRAWN_FROM_OTHER)


def test_look_of_layers_shared_the_base_age_and_the_own_state():
    content = look()
    content["states"].append({"stateKey": "rain", "modifies": "adult", "appearance": {"accessories": [
        {"text": {"en": "umbrella"}, "origin": "design", "evidence": [], "by": "o", "at": "t", "suggestedBy": None,
         "unverified": False, "override": None, "others": []}]}})
    layers = P.look_of(content, "rain")
    assert [sorted(layer) for layer in layers] == [["hairColour"], ["outfit"], ["accessories"], ["visibility"]]
    assert layers[2]["accessories"] == [{"en": "umbrella"}]
    assert P.look_of(content, "gone") is None and P.look_of(None, "adult") is None


def test_history_keeps_the_pins_it_replaces():
    first, _ = make()
    second, _ = make(prop=prop(designSheetImageRef="https://cdn/narin-v4.png"))
    doc = P.with_history(P.with_history(None, first), second)
    assert doc["imageRef"] == "https://cdn/narin-v4.png" and [h["imageRef"] for h in doc["history"]] == [IMAGE]
    assert "history" not in doc["history"][0]
    capped = P.with_history({**doc, "history": [first] * 30}, second, most=5)
    assert len(capped["history"]) == 5
    assert P.with_history({"schema": "other"}, second)["history"] == []


# --- when a pin counts ---------------------------------------------------------------------------------------------------


def package(version=3, digest="dg3", card="prop_narin", approved_=True):
    return {"lookup": {"C_NARIN": {"recordKey": "chr_narin", "stateKey": "adult", "approved": approved_}},
            "entries": {"chr_narin": {"version": version, "digest": digest, "kind": "person"}},
            "pins": {"sheets": {"chr_narin": {"adult": {"cardId": card}}}}}


def test_judge():
    pin, _ = make()
    assert P.judge(pin, package(), "C_NARIN", "prop_narin", IMAGE) is None
    assert P.judge(None, package(), "C_NARIN", "prop_narin", IMAGE) == P.PIN_MISSING
    assert P.judge({**pin, "schema": "x"}, package(), "C_NARIN", "prop_narin", IMAGE) == P.PIN_MISSING
    assert P.judge({**pin, "stateKey": "child"}, package(), "C_NARIN", "prop_narin", IMAGE) == P.PIN_MISSING
    assert P.judge(pin, package(version=4), "C_NARIN", "prop_narin", IMAGE) == P.PIN_STALE
    assert P.judge(pin, package(digest="dg3b"), "C_NARIN", "prop_narin", IMAGE) == P.PIN_STALE
    assert P.judge(pin, package(), "C_NARIN", "prop_other", IMAGE) == P.PIN_OTHER_CARD
    assert P.judge(pin, package(), "C_NARIN", None, IMAGE) == P.PIN_OTHER_CARD
    assert P.judge(pin, package(), "C_NARIN", "prop_narin", "https://cdn/restored.png") == P.PIN_OTHER_PICTURE
    assert P.judge(pin, package(approved_=False), "C_NARIN", "prop_narin", IMAGE) == P.NOT_A_RECORD
    assert P.judge(pin, None, "C_NARIN", "prop_narin", IMAGE) == P.NOT_A_RECORD
    for reason in (P.PIN_MISSING, P.PIN_STALE, P.PIN_OTHER_CARD, P.PIN_OTHER_PICTURE, P.NOT_A_RECORD, "other"):
        assert "Pin the approved picture in Step 3" in P.message(reason, "CHAR:C_NARIN", "S1")


# --- the fact gate ------------------------------------------------------------------------------------------------------


def direction():
    return {"assetSources": {"CHAR:C_NARIN": {"docId": "prop_narin", "imageRef": IMAGE},
                             "ITEM:I_PHONE": {"docId": "prop_phone", "imageRef": "https://cdn/phone.png"}}}


CANDIDATES = [{"assetId": "CHAR:C_NARIN", "imageRef": IMAGE, "kind": "sheet"},
              {"assetId": "ITEM:I_PHONE", "imageRef": "https://cdn/phone.png", "kind": "sheet"}]


def test_off_the_direction_still_stands_in_for_the_picture():
    found, approved_ = g.approved_pictures(direction(), CANDIDATES, "S1")
    assert found == [] and approved_ == {IMAGE: g.DIRECTION_COMPAT, "https://cdn/phone.png": g.DIRECTION_COMPAT}


def test_on_a_persons_picture_counts_only_by_its_pin_and_an_item_keeps_todays_rule():
    pin, _ = make()
    found, approved_ = g.approved_pictures(direction(), CANDIDATES, "S1", pins={"CHAR:C_NARIN": pin}, package=package())
    assert found == [] and approved_ == {IMAGE: g.STEP3_PIN, "https://cdn/phone.png": g.DIRECTION_COMPAT}


@pytest.mark.parametrize("pins,pkg,reason", [
    ({}, package(), P.PIN_MISSING),
    ({"CHAR:C_NARIN": None}, package(), P.PIN_MISSING),
    ("pin", package(version=4), P.PIN_STALE),
    ("pin", package(card="prop_other"), P.PIN_OTHER_CARD),
])
def test_on_a_picture_without_a_current_pin_holds_even_when_the_direction_holds_it(pins, pkg, reason):
    pin, _ = make()
    pins = {"CHAR:C_NARIN": pin} if pins == "pin" else pins
    found, approved_ = g.approved_pictures(direction(), CANDIDATES[:1], "S1", pins=pins, package=pkg)
    assert approved_ == {}
    assert [(f["code"], f["subject"], f["pin"]) for f in found] == [(g.REFERENCE_NOT_APPROVED, "CHAR:C_NARIN", reason)]
    assert g.LEVEL[found[0]["code"]] == g.HOLD


def test_on_a_restored_picture_is_not_the_pinned_one():
    pin, _ = make()
    restored = [{"assetId": "CHAR:C_NARIN", "imageRef": "https://cdn/narin-v1.png", "kind": "sheet"}]
    found, approved_ = g.approved_pictures(direction(), restored, "S1", pins={"CHAR:C_NARIN": pin}, package=package())
    assert approved_ == {} and found[0]["pin"] == P.PIN_OTHER_PICTURE


def test_the_keyframe_holds_bytes_that_are_not_the_pinned_bytes():
    pin, _ = make()
    refs = [{"imageRef": IMAGE}, {"imageRef": "https://cdn/room.png"}]
    assert g.pin_byte_findings(refs, [BYTES, b"room"], {"CHAR:C_NARIN": pin}, "S1") == []
    found = g.pin_byte_findings(refs, [b"redrawn in place", b"room"], {"CHAR:C_NARIN": pin}, "S1")
    assert [(f["code"], f["subject"], f["pin"]) for f in found] == [(g.REFERENCE_NOT_APPROVED, "CHAR:C_NARIN",
                                                                      "bytes_changed")]
    assert g.pin_byte_findings(refs, [b"x", b"y"], {"CHAR:C_NARIN": None, "CHAR:C_X": {"imageRef": 1}}, "S1") == []


@pytest.mark.asyncio
async def test_pins_for_reads_each_persons_pin_once(monkeypatch):
    from app.services import firestore

    pin, _ = make()
    asked = []

    class Doc:
        def __init__(self, path):
            self.path = path

        async def get(self):
            asked.append(self.path)
            if self.path.endswith("broken"):
                raise RuntimeError("down")
            found = self.path.endswith("chr_narin__adult")
            return SimpleNamespace(exists=found, to_dict=lambda: dict(pin))

    monkeypatch.setattr(firestore, "get_db", lambda: SimpleNamespace(document=Doc))
    cands = [*CANDIDATES, CANDIDATES[0], {"assetId": "CHAR:C_NARIN", "imageRef": "x", "kind": "state"},
             {"assetId": "CHAR:C_NOBODY", "imageRef": "y", "kind": "sheet"},
             {"assetId": "CHAR:C_EUNHO", "imageRef": "z", "kind": "sheet"}]
    pkg = package()
    pkg["lookup"]["C_EUNHO"] = {"recordKey": "chr_eunho", "stateKey": "adult", "approved": True}
    pkg["entries"]["chr_eunho"] = {"version": 1, "digest": "d", "kind": "person"}
    got = await gate_service.pins_for("proj", pkg, cands)
    assert got == {"CHAR:C_NARIN": pin, "CHAR:C_NOBODY": None, "CHAR:C_EUNHO": None}  # no document: no pin
    assert asked == ["projects/proj/rc3StatePictures/chr_narin__adult", "projects/proj/rc3StatePictures/chr_eunho__adult"]


def test_the_service_gives_the_gate_the_package_with_the_pins():
    pin, _ = make()
    result = {"shotId": "S1", "status": g.PASS, "findings": [], "tasks": [], "approvals": {}, "versions": {}}
    out, approved_ = gate_service.pictures(direction(), result, CANDIDATES[:1], built=package(), sources=direction()["assetSources"],
                                           pins={"CHAR:C_NARIN": pin})
    assert approved_ == {IMAGE: g.STEP3_PIN} and out["status"] == g.PASS
    out, approved_ = gate_service.pictures(direction(), result, CANDIDATES[:1], built=package(),
                                           sources=direction()["assetSources"])
    assert approved_ == {IMAGE: g.DIRECTION_COMPAT}  # no pins: as before


# --- the owner's route --------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_review_m5_the_route_uses_step3s_own_decision_rule(monkeypatch):
    """The real ``_allowed``: with the Step 3 records switch off a pin is refused (404) before anything is read, and
    the route asks it for a write."""
    from app.api.routes import rc3_step3_records as step3_routes
    from app.api.routes import rc4_picture_pins as route

    monkeypatch.setattr(get_settings(), SWITCH, True)
    monkeypatch.setattr(get_settings(), "rc3_step3_records_enabled", False)
    body = route.PicturePinRequest(project_id="p", record_key="chr_narin", state_key="adult", image_ref=IMAGE, version=3)
    with pytest.raises(HTTPException) as err:
        await route.pin_picture(body, USER, SESSION)
    assert err.value.status_code == 404 and err.value.detail["code"] == "step3_records_disabled"
    asked = []

    async def allowed(project_id, user, *, write):
        asked.append(write)
        raise HTTPException(status_code=403, detail={"code": "forbidden"})

    monkeypatch.setattr(step3_routes, "_allowed", allowed)
    for call in (route.pin_picture(body, USER, SESSION), route.list_pins("p", USER)):
        with pytest.raises(HTTPException):
            await call
    assert asked == [True, False]


@pytest.fixture
def route_world(monkeypatch):
    from app.api.routes import rc3_step3_records as step3_routes
    from app.api.routes import rc4_picture_pins as route
    from app.core import rc3_step3_approvers, rc3_step3_versions

    monkeypatch.setattr(get_settings(), SWITCH, True)
    state = SimpleNamespace(written=[], earlier=None, approver=True, number=3)

    async def allowed(project_id, user, *, write):
        return f"projects/{project_id}"

    async def read_for_page(root, key):
        return SimpleNamespace(exists=True, history={"head": {"approvedVersion": state.number}}, stored_errors=[],
                               seal_errors=[])

    async def sheet_card(project_id, card_id):
        return prop() if card_id == "prop_narin" else None

    async def image_sha(url):
        return SHA

    class Ref:
        async def get(self):
            return SimpleNamespace(exists=state.earlier is not None, to_dict=lambda: state.earlier)

        async def set(self, doc):
            state.written.append(doc)

    monkeypatch.setattr(step3_routes, "_allowed", allowed)
    monkeypatch.setattr(step3_routes, "read_for_page", read_for_page)
    monkeypatch.setattr(rc3_step3_versions, "approved", lambda history, n: approved())
    monkeypatch.setattr(route, "_sheet_card", sheet_card)
    monkeypatch.setattr(route, "_image_sha", image_sha)
    monkeypatch.setattr(rc3_step3_approvers, "configured", lambda: frozenset({"owner-1"} if state.approver else set()))
    from app.services import firestore

    monkeypatch.setattr(firestore, "get_db", lambda: SimpleNamespace(document=lambda path: Ref()))

    async def store(path, pin):
        from app.core import rc4_picture_pins as pins_core

        doc = pins_core.with_history(state.earlier, pin)
        state.written.append(doc)
        state.paths.append(path)
        return doc

    state.paths = []
    monkeypatch.setattr(route, "_store", store)
    return route, state


USER = SimpleNamespace(uid="owner-1")
SESSION = "k1:" + "b" * 64


@pytest.mark.asyncio
async def test_the_route_pins_the_picture_and_keeps_the_earlier_pin(route_world):
    route, state = route_world
    earlier, _ = make(prop=prop(designSheetImageRef="https://cdn/old.png"))
    state.earlier = earlier
    body = route.PicturePinRequest(project_id="p", record_key="chr_narin", state_key="adult", image_ref=IMAGE, version=3)
    out = await route.pin_picture(body, USER, SESSION)
    assert out["pin"]["imageRef"] == IMAGE and out["pin"]["sha256"] == SHA and out["pin"]["decidedIn"] == SESSION
    assert state.written[0]["history"][0]["imageRef"] == "https://cdn/old.png"
    assert state.paths == ["projects/p/rc3StatePictures/chr_narin__adult"]


@pytest.mark.asyncio
@pytest.mark.parametrize("case,code,http", [
    ("not_approver", "not_an_approver", 403),
    ("no_session", "session_ref", 409),
    ("no_version", P.NOT_APPROVED, 409),
    ("other_state", P.NOT_APPROVED, 409),
    ("approved_again", P.RECORD_CHANGED, 409),
    ("sheet_changed", P.SHEET_CHANGED, 409),
])
async def test_the_route_refuses(route_world, case, code, http):
    route, state = route_world
    session, key, image, version = SESSION, "adult", IMAGE, 3
    if case == "not_approver":
        state.approver = False
    elif case == "no_session":
        session = None
    elif case == "no_version":
        state.number = None
    elif case == "other_state":
        key = "elderly"
    elif case == "approved_again":
        version = 2
    else:
        image = "https://cdn/what-the-owner-saw.png"
    body = route.PicturePinRequest(project_id="p", record_key="chr_narin", state_key=key, image_ref=image,
                                   version=version)
    with pytest.raises(HTTPException) as err:
        await route.pin_picture(body, USER, session)
    assert err.value.status_code == http and err.value.detail["code"] == code and state.written == []


@pytest.mark.asyncio
async def test_off_the_route_is_not_there(route_world, monkeypatch):
    route, state = route_world
    monkeypatch.setattr(get_settings(), SWITCH, False)
    body = route.PicturePinRequest(project_id="p", record_key="chr_narin", state_key="adult", image_ref=IMAGE, version=3)
    for call in (route.pin_picture(body, USER, SESSION), route.list_pins("p", USER)):
        with pytest.raises(HTTPException) as err:
            await call
        assert err.value.status_code == 404
    assert state.written == []


@pytest.mark.asyncio
async def test_the_list_says_no_who_and_no_session(monkeypatch, route_world):
    route, _state = route_world
    pin, _ = make()
    from app.services import firestore

    class Coll:
        def limit(self, n):
            return self

        async def stream(self):
            for doc in (pin, {"schema": "other"}):
                yield SimpleNamespace(to_dict=lambda d=doc: d)

    monkeypatch.setattr(firestore, "get_db", lambda: SimpleNamespace(collection=lambda path: Coll()))
    out = await route.list_pins("p", USER)
    assert out == {"pins": [{"recordKey": "chr_narin", "stateKey": "adult", "version": 3, "cardId": "prop_narin",
                             "imageRef": IMAGE, "drawnAt": 1700, "at": "2026-12-11T00:00:00+00:00"}]}


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [False, True])
async def test_the_page_config_says_picture_pins_only_while_on(monkeypatch, on):
    from app.api.routes import rc3_approvals

    s = get_settings()
    for name in ("rc3_step3_foundation_enabled", "rc3_step3_records_enabled", "rc4_fact_gate_enabled"):
        monkeypatch.setattr(s, name, True)
    monkeypatch.setattr(s, SWITCH, on)
    config = await rc3_approvals.rc3_config(USER)
    assert ("picturePins" in config) is on
    monkeypatch.setattr(s, "rc4_fact_gate_enabled", False)  # review L-3: no gate, no line
    assert "picturePins" not in await rc3_approvals.rc3_config(USER)


def test_the_handlers_read_pins_only_with_the_switch_and_the_keyframe_checks_bytes():
    frame = textwrap.dedent(inspect.getsource(rc3_frame_generation.process_rc3_frame))
    assert "if settings.rc4_picture_pins_enabled:\n                fact_gate_pins = await rc4_fact_gate_service.pins_for(" in frame
    assert '**({"pins": fact_gate_pins} if fact_gate_pins is not None else {})' in frame
    # CC-2 added an optional ``crops`` argument to this call; the call and its arguments are the same.
    at = frame.index("rc4_fact_gate.pin_byte_findings(\n                references, images, fact_gate_pins, shot_id,")
    assert "return await fail(" in frame[at:at + 400]
    assert frame.index("cards, place_card = await _cards(") > at  # held before the paid card call
    assert '**({"pins": fact_gate_pins, "package": built}' in frame
    clip = textwrap.dedent(inspect.getsource(rc3_clip_generation._fact_gate))
    assert "if settings.rc4_picture_pins_enabled else None)" in clip
    assert '**({"pins": pins} if pins is not None else {})' in clip
    assert '**({"pins": pins, "package": built} if pins is not None else {})' in clip


# --- review H-2: a person's state sheet must be drawn from the pinned picture -------------------------------------------

STATE_SHEET = {"assetId": "CHAR:C_NARIN", "stateKey": "hurt", "status": "approved", "imageRef": "https://cdn/hurt.png",
               "decidedById": "owner-1", "decidedImageRef": "https://cdn/hurt.png"}
STATE_CANDIDATE = [{"assetId": "CHAR:C_NARIN", "imageRef": "https://cdn/hurt.png", "kind": "state", "stateKey": "hurt"}]


@pytest.mark.parametrize("base,pinned,ok,pkg", [
    (IMAGE, True, True, package()),                       # drawn from the pinned picture
    ("https://cdn/old.png", True, False, package()),      # drawn from the Direction's old picture, not the pinned one
    (IMAGE, False, False, package()),                     # no pin
    (IMAGE, True, False, package(version=4)),             # the pin is from before the look was approved again
])
def test_review_h2_state_sheets_with_pins(base, pinned, ok, pkg):
    pin, _ = make()
    doc = {"assetSources": {"CHAR:C_NARIN": {"docId": "prop_narin", "imageRef": "https://cdn/old.png"}}}
    found, approved_ = g.approved_pictures(doc, STATE_CANDIDATE, "S1", state_sheets=[{**STATE_SHEET, "baseImageRef": base}],
                                           approvers={"owner-1"}, pins={"CHAR:C_NARIN": pin if pinned else None},
                                           package=pkg)
    assert (approved_ == {"https://cdn/hurt.png": g.STATE_SHEET}) is ok and (found == []) is ok
    still = g.state_checker(doc, [{**STATE_SHEET, "baseImageRef": base}], {"owner-1"},
                            pins={"CHAR:C_NARIN": pin if pinned else None}, package=pkg)
    assert still("CHAR:C_NARIN", {"imageRef": "https://cdn/hurt.png", "stateKey": "hurt"}) is ok


def test_review_h2_off_the_state_sheet_rule_is_todays():
    doc = {"assetSources": {"CHAR:C_NARIN": {"docId": "prop_narin", "imageRef": "https://cdn/old.png"}}}
    found, approved_ = g.approved_pictures(doc, STATE_CANDIDATE, "S1",
                                           state_sheets=[{**STATE_SHEET, "baseImageRef": "https://cdn/old.png"}],
                                           approvers={"owner-1"})
    assert approved_ == {"https://cdn/hurt.png": g.STATE_SHEET} and found == []


def test_review_h2_an_items_state_sheet_keeps_todays_base_with_pins():
    item_sheet = {**STATE_SHEET, "assetId": "ITEM:I_PHONE", "baseImageRef": "https://cdn/phone.png"}
    cand = [{"assetId": "ITEM:I_PHONE", "imageRef": "https://cdn/hurt.png", "kind": "state", "stateKey": "hurt"}]
    doc = {"assetSources": {"ITEM:I_PHONE": {"docId": "prop_phone", "imageRef": "https://cdn/phone.png"}}}
    _found, approved_ = g.approved_pictures(doc, cand, "S1", state_sheets=[item_sheet], approvers={"owner-1"}, pins={},
                                            package=package())
    assert approved_ == {"https://cdn/hurt.png": g.STATE_SHEET}


@pytest.mark.asyncio
async def test_pins_for_reads_the_pin_of_a_state_sheet_alone(monkeypatch):
    from app.services import firestore

    pin, _ = make()

    class Doc:
        def __init__(self, path):
            self.path = path

        async def get(self):
            return SimpleNamespace(exists=True, to_dict=lambda: dict(pin))

    monkeypatch.setattr(firestore, "get_db", lambda: SimpleNamespace(document=Doc))
    got = await gate_service.pins_for("proj", package(), STATE_CANDIDATE)
    assert got == {"CHAR:C_NARIN": pin}


@pytest.mark.asyncio
async def test_review_m1_the_route_pins_a_picture_from_before_an_approval_that_kept_the_look(route_world, monkeypatch):
    route, state = route_world

    async def older_card(project_id, card_id):
        return OLDER

    monkeypatch.setattr(route, "_sheet_card", older_card)
    body = route.PicturePinRequest(project_id="p", record_key="chr_narin", state_key="adult", image_ref=IMAGE, version=3)
    out = await route.pin_picture(body, USER, SESSION)  # version 2's look (the fixture's) is version 3's
    assert out["pin"]["drawnFrom"]["version"] == 2


def test_review_n1_a_new_face_rule_is_a_changed_look():
    fact = {"text": {"en": "never shown"}, "origin": "design", "evidence": [], "by": "owner:o", "at": "t",
            "suggestedBy": None, "unverified": False, "override": None, "others": []}
    rule = {"ruleKey": "r1", "what": "face", "shown": False, "part": "face", "scope": "always", "how": "backlight",
            "stated": fact}
    hidden = {**look(), "visibility": [rule]}
    now = {**approved(), "content": hidden}
    assert make(approved=now, prop=OLDER, drawn_content=look()) == (None, P.DRAWN_FROM_OLDER)
    assert make(approved=now, prop=OLDER, drawn_content={**look(), "visibility": [rule]})[1] is None
    undecided = {**rule, "stated": {**fact, "origin": "suggested"}}  # the same rule, not decided then
    assert make(approved=now, prop=OLDER, drawn_content={**look(), "visibility": [undecided]})[1] == P.DRAWN_FROM_OLDER


@pytest.mark.asyncio
async def test_review_n2_the_pin_is_written_with_its_history_in_one_transaction(monkeypatch):
    from google.cloud import firestore as gcf

    from app.api.routes import rc4_picture_pins as route
    from app.services import firestore

    earlier, _ = make(prop=prop(designSheetImageRef="https://cdn/old.png"))
    pin, _ = make()
    calls = []

    class Tx:
        def set(self, ref, doc):
            calls.append(("set", ref.path, doc))

    class Ref:
        def __init__(self, path):
            self.path = path

        async def get(self, transaction=None):
            calls.append(("get", self.path, transaction is not None))
            return SimpleNamespace(exists=True, to_dict=lambda: dict(earlier))

    def transactional(fn):
        async def run(tx):
            return await fn(tx)
        return run

    monkeypatch.setattr(gcf, "async_transactional", transactional)
    monkeypatch.setattr(firestore, "get_db", lambda: SimpleNamespace(document=Ref, transaction=Tx))
    doc = await route._store("projects/p/rc3StatePictures/chr_narin__adult", pin)
    assert calls[0] == ("get", "projects/p/rc3StatePictures/chr_narin__adult", True)
    assert [c[0] for c in calls] == ["get", "set"] and calls[1][2] == doc
    assert doc["imageRef"] == IMAGE and doc["history"][0]["imageRef"] == "https://cdn/old.png"
