"""G2 and G1a of the Direction and storyboard audit (2026-12-19).

- G2 (``app/core/rc4_sheet_version.py``): a version of a person (cut hair, a bandage) is drawn on the card of the age it
  changes; the picture on that card is flagged while it shows another version;
- G1a (``app/core/rc4_cast_gate.py``, ``rc4_cast_gate_enabled``): with the whole fact gate off, a shot whose person is not
  approved, or is drawn as another version, is held before anything is paid for; off, nothing is read.

Invented data only. Offline and $0."""

from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

from app.config import Settings, get_settings
from app.core import rc3_step3_package as package_module
from app.core import rc4_cast_gate as core
from app.core import rc4_fact_gate as g
from app.core import rc4_picture_pins as pins
from app.core import rc4_sheet_version as V  # noqa: N812 - the module under test
from app.services import rc4_cast_gate as service
from app.services import rc4_fact_gate as gate_service
from tests.test_rc3_keyframe_start import world  # noqa: F401
from tests.test_rc3_storyboard_handler import _process, env, frames_reply  # noqa: F401
from tests.test_rc4_fact_gate import registered  # noqa: F401

SWITCH = "rc4_cast_gate_enabled"
IMAGE = "https://cdn/p1.png"


def both(ko, en):
    return {"ko": ko, "en": en}


def entry(**over):
    states = {
        "adult": {"stateKey": "adult", "label": both("20대", "in her twenties"), "modifies": None,
                  "sheet": {"cardId": "d1"}},
        "short": {"stateKey": "short", "label": both("짧은 머리", "short hair"), "modifies": "adult",
                  "sheet": None},
    }
    facts = {"shared.hairStyle": both("긴 머리", "long"),
             "states.adult.outfit": both("교복", "school uniform"),
             "states.short.hairStyle": both("짧은 머리", "cut short")}
    return {"kind": "person", "version": 2, "digest": "dg", "display": both("미나", "Mina"), "facts": facts,
            "states": states, **over}


def package(state="short", approved=True, **over):
    e = entry(**over)
    return {"lookup": {"P1": {"recordKey": "chr_p1", "stateKey": state, "approved": approved}},
            "entries": {"chr_p1": e} if approved else {}, "kinds": {"chr_p1": "person"}, "roles": {"chr_p1": "main"},
            "pins": {"sheets": {"chr_p1": {s: pins.sheet_of(e, s) for s in e["states"]}}}}


def sheet(state=None, version=2, description="", **source):
    draw = None if state is None else {"imageRef": IMAGE, "description": description, "fromRecord": {"source": {
        "recordKey": "chr_p1", "stateKey": state, "version": version, **source}}}
    return {"id": "d1", "designSheetImageRef": IMAGE, "sheetDraw": draw}


# --- G2: the picture of a version ---------------------------------------------------------------------------------------


def test_a_version_is_drawn_on_the_card_of_the_age_it_changes():
    e = entry()
    assert pins.sheet_of(e, "short") == {"cardId": "d1"} == pins.sheet_of(e, "adult")
    assert pins.sheet_of({**e, "states": list(e["states"].values())}, "short") == {"cardId": "d1"}
    e["states"]["short"]["sheet"] = {"cardId": "own"}
    assert pins.sheet_of(e, "short") == {"cardId": "own"}


@pytest.mark.parametrize("drawn,why", [
    (sheet("adult"), V.OTHER_STATE),
    (sheet("gone"), V.OTHER_STATE),
    (sheet("adult", recordKey="chr_other"), V.OTHER_PERSON),
    (sheet(), V.NOT_DRAWN),  # drawn before the cards existed: it cannot show the cut hair
    (sheet("short", version=1, description="hair long."), V.OLDER_LOOK),
    (sheet("short"), None),
    (sheet("short", version=1), None),  # an older drawing whose words are not known: the page's newer-version note
])
def test_a_picture_of_another_version_is_flagged(drawn, why):
    found = V.other_version(package(), "P1", drawn)
    assert (found or {}).get("why") == why
    if found:
        assert (found["code"], found["label"]) == ("FACT_SHEET_OTHER_VERSION", "short hair")
        assert "Draw the sheet again in Step 3" in V.message(found, "Mina")


def test_a_picture_of_the_same_look_is_not_flagged():
    assert V.other_version(package("adult"), "P1", sheet()) is None  # the age itself: no version to show
    same = package()
    del same["entries"]["chr_p1"]["facts"]["states.short.hairStyle"]  # a version that changes nothing visible
    assert V.other_version(same, "P1", sheet("adult")) is None and V.other_version(same, "P1", sheet()) is None
    own = package()
    own["entries"]["chr_p1"]["states"]["short"]["sheet"] = {"cardId": "own"}
    assert V.other_version(own, "P1", sheet()) is None  # a card of its own holds its own picture
    said = V.sheet_looks.look_of(package(), "P1")[0]["text"]
    assert V.other_version(package(), "P1", sheet("adult", description=said)) is None


def test_the_owners_pin_for_this_version_settles_it():
    pin = {"schema": pins.SCHEMA, "recordKey": "chr_p1", "stateKey": "short", "version": 2, "digest": "dg",
           "cardId": "d1", "imageRef": IMAGE}
    assert V.other_version(package(), "P1", sheet(), pin) is None
    for change in ({"stateKey": "adult"}, {"version": 1}, {"imageRef": "https://cdn/old.png"}):
        assert V.other_version(package(), "P1", sheet(), {**pin, **change})["why"] == V.NOT_DRAWN


def test_a_picture_restored_over_its_record_has_no_known_source():
    """``sheetDraw`` tells about its own picture only."""
    stale = sheet("short")
    stale["sheetDraw"]["imageRef"] = "https://cdn/older.png"
    assert V.other_version(package(), "P1", stale)["why"] == V.NOT_DRAWN


# --- G1a: one shot ------------------------------------------------------------------------------------------------------

DOC = {"direction": {"shots": [{"shot_id": "SH1", "asset_ids": ["CHAR:P1", "BG:L1"]}]}}
SOURCES = {"CHAR:P1": {"docId": "d1", "imageRef": IMAGE}}


def check(built, refused=None, drawn=None, sources=SOURCES, **over):
    return core.check_cast(DOC, "SH1", package=built, refused=refused, sources=sources,
                           sheets={"CHAR:P1": drawn or sheet("short")}, **over)


def codes(record):
    return [(f["code"], f["level"], f["step"]) for f in record["findings"]]


def test_an_approved_person_drawn_as_approved_passes():
    assert check(package())["status"] == g.PASS
    assert check(package(), frame={"shot_id": "SH1", "asset_ids": ["BG:L1"]}, drawn=sheet("adult"))["status"] == g.PASS


@pytest.mark.parametrize("built,over,code", [
    (package(approved=False), {}, g.CAST_NOT_APPROVED),
    ({"lookup": {}, "entries": {}}, {}, g.CAST_NOT_APPROVED),
    (package(), {"sources": {}}, g.CAST_NO_REFERENCE),
    (package(), {"sources": {"CHAR:P1": {"docId": "d9", "imageRef": IMAGE}}}, g.SHEET_NOT_STEP3_CARD),
    (package(), {"drawn": sheet("adult")}, V.SHEET_OTHER_VERSION),
    (None, {"refused": "READ_FAILED"}, g.SOURCE_UNAVAILABLE),
])
def test_what_holds_a_person(built, over, code):
    record = check(built, **over)
    assert record["status"] == g.HELD and codes(record) == [(code, g.HOLD, "step3")]
    assert "Nothing was drawn or charged" in g.hold_message(record)


def test_extras_and_projects_without_cards_are_not_held():
    extra = package(approved=False)
    extra["roles"]["chr_p1"] = "extra"
    assert check(extra)["findings"] == []
    for refused in (package_module.OFF, package_module.NOT_OPTED_IN):
        assert check(None, refused)["status"] == g.PASS


def test_a_pin_of_another_picture_holds_and_no_pin_does_not():
    pin = {"schema": pins.SCHEMA, "recordKey": "chr_p1", "stateKey": "short", "version": 2, "digest": "dg",
           "cardId": "d1", "imageRef": "https://cdn/pinned.png"}
    assert codes(check(package(), pins={"CHAR:P1": pin})) == [(g.PICTURE_NOT_APPROVED, g.HOLD, "step3")]
    assert check(package(), pins={"CHAR:P1": None})["status"] == g.PASS
    assert check(package(), pins={"CHAR:P1": {**pin, "imageRef": IMAGE}}, drawn=sheet("adult"))["status"] == g.PASS


def test_an_outfit_the_approved_look_does_not_have_holds_only_when_the_scene_traces_outfits():
    doc = copy.deepcopy(DOC)
    doc["direction"]["shots"][0] |= {"scene_id": "SC1", "composition": "Mina wears pajamas."}
    built = {**package(), "scenes": {"SC1": {"cast": [{"recordKey": "chr_p1", "ids": ["P1"], "states": ["short"]}]}}}
    spec = {"visibleCast": [{"entityId": "P1", "name": "Mina", "outfit": {"source": "record"}}]}
    found = core.check_cast(doc, "SH1", package=built, refused=None, sources=SOURCES,
                            sheets={"CHAR:P1": sheet("short")}, spec=spec)
    assert [f["code"] for f in found["findings"]] == [g.OUTFIT_CONFLICT]
    assert core.check_cast(doc, "SH1", package=built, refused=None, sources=SOURCES,
                           sheets={"CHAR:P1": sheet("short")},
                           spec={"visibleCast": [{"entityId": "P1", "name": "Mina"}]})["findings"] == []


# --- G1a: the jobs ------------------------------------------------------------------------------------------------------


def use(monkeypatch, built, docs, refused=None, on=True):
    monkeypatch.setattr(get_settings(), SWITCH, on)

    async def read(*_args):
        return built, refused

    async def props(_project_id):
        return docs

    monkeypatch.setattr(gate_service, "package", read)
    return props


def test_the_switch_is_off_by_default_and_gives_way_to_the_whole_gate(monkeypatch):
    from app.core import rc3_profiles

    assert Settings.model_fields[SWITCH].default is False
    assert all(SWITCH not in p for p in rc3_profiles.PROFILES.values())
    monkeypatch.setattr(get_settings(), SWITCH, True)
    assert service.enabled() is True
    monkeypatch.setattr(get_settings(), "rc4_fact_gate_enabled", True)
    assert service.enabled() is False


@pytest.mark.asyncio
async def test_the_storyboard_stops_before_the_paid_call_and_names_the_task(env, monkeypatch):  # noqa: F811
    env.runs.list_character_props = use(monkeypatch, package(), [sheet("adult")])
    done = await _process(env, [frames_reply()])
    assert done["storyboard_status"] == "review" and env.provider.calls == []
    gate = env.runs.doc["factGate"]
    assert (gate["schema"], gate["status"]) == (core.SCHEMA, "hold")
    assert env.runs.doc["checkErrors"] == [V.SHEET_OTHER_VERSION]
    assert [(t["step"], t["name"]) for t in gate["tasks"]] == [("step3", "Mina")]


@pytest.mark.asyncio
@pytest.mark.parametrize("on,built", [(False, None), (True, package())])
async def test_the_storyboard_goes_on_when_off_or_when_everyone_is_as_approved(env, monkeypatch, on, built):  # noqa: F811
    env.runs.list_character_props = use(monkeypatch, built, [sheet("short")], on=on)
    done = await _process(env, [frames_reply()])
    assert done["storyboard_status"] == "ready" and len(env.provider.calls) == 1
    assert (env.runs.doc.get("factGate") or {}).get("status") == ("pass" if on else None)


@pytest.mark.asyncio
async def test_a_held_shot_is_not_started_and_a_check_that_fails_holds(world, monkeypatch):  # noqa: F811
    from app.services import rc3_keyframe_start as keyframes
    from app.services.firestore import Rc3StoryboardRefused
    from tests.test_rc3_keyframe_start import BOARD, IDS, _readiness

    monkeypatch.setattr(world.settings, "rc4_fact_gate_enabled", False)
    monkeypatch.setattr(world.settings, SWITCH, True)
    world.package = (None, "READ_FAILED")
    found = await _readiness(world)
    people = [s for s in world.direction["direction"]["shots"] if any(a.startswith("CHAR:") for a in s["asset_ids"])]
    assert people and found["counts"]["held"] == len(people)
    shot = people[0]["shot_id"]
    board = await world.runs.get_storyboard(*IDS)
    world.db.put(BOARD, {**board, "factGate": {"shots": {shot: {"status": "hold"}}}})
    with pytest.raises(Rc3StoryboardRefused, match="SOURCE_UNAVAILABLE"):
        await keyframes.refuse_held(world.runs, *IDS, shot)


@pytest.mark.asyncio
async def test_a_failed_read_holds_every_shot(monkeypatch):
    async def broken(*_args):
        raise RuntimeError("store")

    monkeypatch.setattr(gate_service, "package", broken)
    found = await service.shots(SimpleNamespace(), "p", "r", DOC, SOURCES, None, ["SH1"])
    assert found["SH1"]["status"] == g.HELD
