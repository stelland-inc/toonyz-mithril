"""Owner, 2026-12-19: the storyboard is made from what was approved in Step 3 and Step 4 (``rc4_source_approvals_enabled``).

- a place counts as approved only as its card showed it (``rc3_place_plan.approval_of``);
- a shot waits while a place or an object in it has no approval, an object carried through it included;
- each shot lists what its picture is made from (``rc3_prompt_sources``);
- the light and the check follow the camera.

Invented data only. Offline and $0."""

from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

from app.config import Settings, get_settings
from app.core import rc3_frame_prompt as fp
from app.core import rc3_place_plan as pp
from app.core import rc3_prompt_sources as sources
from app.core import rc3_world_model as wm
from app.core import rc4_cast_gate as core
from app.core import rc4_fact_gate as g
from app.services import rc3_world_model as world_service
from app.services import rc4_cast_gate as service
from app.services import rc4_fact_gate as gate_service
from tests.test_rc3_place_plan import HALL, HOME, shot, world

SWITCH = "rc4_source_approvals_enabled"
PLACE = f"BG:{HOME}"


def drawn(record=None, refs="v1"):
    record = record or {**world()[0], "plan": {"places": [HOME]}}
    stamp = pp.layout_digest(record)
    return {**record, "pictures": [{"pictureId": f"{r}:{v}", "room": r, "view": v, "imageRef": f"https://cdn/{refs}/{r}{v}.png",
                                    "layoutDigest": stamp} for r in (HOME, HALL) for v in (pp.IN, pp.BACK)]}


# --- a person's approval of a place ---------------------------------------------------------------------------------------


def test_a_place_is_approved_as_it_is_and_any_change_asks_again():
    record = drawn()
    assert pp.approval_of(record, HOME) is None
    yes = pp.approved(record, HOME, "u1", "2026-12-19T00:00:00+00:00")
    assert pp.approval_of(yes, HOME)["by"] == "u1" and yes["approval"]["by"] == "person"
    assert pp.card_rooms(yes, HOME) == [HOME, HALL]  # the corridor behind its door is on the same card
    moved = copy.deepcopy(yes)
    moved["objects"][0]["look"] = "another look"
    behind = copy.deepcopy(yes)
    next(o for o in behind["objects"] if o["room"] == HALL)["look"] = "another look"
    redrawn = {**yes, "pictures": drawn(record, "v2")["pictures"]}
    for changed in (moved, behind, redrawn):
        assert pp.approval_of(changed, HOME) is None
    assert pp.approval_of(yes, "L_OTHER") is None


def test_there_is_nothing_to_approve_before_its_pictures_match_the_list():
    record = drawn()
    for lacking in ({**record, "pictures": record["pictures"][1:]},
                    {**record, "pictures": [{**p, "layoutDigest": "older"} for p in record["pictures"]]}):
        assert pp.approval_digest(lacking, HOME) is None
        with pytest.raises(pp.ChangeRefused):
            pp.approved(lacking, HOME, "u1", "now")


# --- what holds a shot ----------------------------------------------------------------------------------------------------

ITEM = "ITEM:I_PHONE"
DOC = {"approval": {"by": "u1"},
       "assets": [{"asset_id": ITEM, "description": "Mina's phone"}],
       "direction": {"shots": [{"shot_id": "SH1", "asset_ids": ["CHAR:P1", PLACE], "entry_state": "Mina waits at the door.",
                                "camera_movement": "A still camera.", "composition": "Mina in the middle."}]}}


def package(approved):
    return {"lookup": {"I_PHONE": {"recordKey": "itm_1", "stateKey": None, "approved": approved}}, "entries": {}}


SPEC = {"props": [{"entityId": "I_PHONE", "heldBy": "P1", "description": "phone"}]}


def held(record, approved=True, spec=None, **over):
    return [(f["code"], f["step"], f["name"]) for f in core.check_sources(
        DOC, "SH1", package=package(approved), places={PLACE: record}, spec=spec, **over)]


def test_a_shot_waits_for_its_place_and_for_an_object_carried_through_it():
    record = drawn()
    yes = pp.approved(record, HOME, "u1", "now")
    label = next(r["label"] for r in record["rooms"] if r["roomId"] == HOME)
    assert held(record) == [(g.PLACE_NOT_APPROVED, "step3", label)]
    assert held(yes) == [] and held(yes, approved=False) == []  # the shot does not show the phone
    assert held(yes, approved=False, spec=SPEC) == [(g.PROP_NOT_APPROVED, "step3", "Mina's phone")]
    assert held(yes, approved=False, frame={"asset_ids": [PLACE, ITEM]}) == [(g.PROP_NOT_APPROVED, "step3", "Mina's phone")]
    assert held(yes, spec=SPEC) == []
    # no plan, no card: there would be no way to approve it
    assert held(None) == [] and core.check_sources(DOC, "SH1", package=None, places={}, spec=SPEC) == []


def test_every_part_of_the_request_names_where_it_comes_from():
    yes = pp.approved(drawn(), HOME, "u1", "now")
    items = sources.of_shot(DOC, "SH1", package=package(False), places={PLACE: yes}, spec=SPEC, own=["She smiles."])["items"]
    assert [(i["part"], i["step"], i["approved"]) for i in items] == [
        ("camera", "step4", True), ("person", "step3", None), ("action", "step4", True), ("framing", "step4", True),
        ("place", "step3", True), ("object", "step3", False), ("own", "step5", True)]
    assert items[0]["said"] == "A still camera." and items[5]["name"] == "Mina's phone" and items[6]["said"] == "She smiles."


# --- the service ----------------------------------------------------------------------------------------------------------


@pytest.fixture
def on(monkeypatch):
    settings = get_settings()
    for name, value in (("rc4_cast_gate_enabled", True), ("rc4_fact_gate_enabled", False), (SWITCH, True),
                        ("rc3_place_plan_enabled", True)):
        monkeypatch.setattr(settings, name, value)

    async def read(*_args):
        return {**package(True), "lookup": {}}, None

    monkeypatch.setattr(gate_service, "package", read)
    doc = copy.deepcopy(DOC)
    doc["direction"]["shots"][0]["asset_ids"] = [PLACE]
    return SimpleNamespace(settings=settings, doc=doc, set=lambda v: monkeypatch.setattr(settings, SWITCH, v))


def runs_with(record):
    async def get(_project, key):
        assert key == PLACE
        return record

    return SimpleNamespace(get_world_record=get)


def test_the_switch_is_off_by_default():
    assert Settings.model_fields[SWITCH].default is False


@pytest.mark.asyncio
async def test_the_job_holds_only_with_the_switch_on(on):
    record = {**drawn(), "approval": {"by": "auto"}}
    ask = lambda r: service.shots(runs_with(r), "p", "r", on.doc, {}, None, ["SH1"])  # noqa: E731
    assert (await ask(record))["SH1"]["status"] == g.HELD
    assert (await ask(pp.approved(record, HOME, "u1", "now")))["SH1"]["status"] == g.PASS
    listed = await service.prompt_sources(runs_with(record), "p", "r", on.doc, {}, {"SH1": {"shot_id": "SH1", "asset_ids": [PLACE]}})
    assert [i["part"] for i in listed["SH1"]["items"]] == ["camera", "action", "framing", "place"]
    on.set(False)
    assert (await ask(record))["SH1"]["status"] == g.PASS
    assert await service.prompt_sources(runs_with(record), "p", "r", on.doc, {}, {"SH1": {}}) == {}


# --- the light and the check follow the camera ----------------------------------------------------------------------------

ROOM = {"openings": [{"openingId": "front", "label": "Front Door", "kind": "door"}],
        "objects": [{"objectId": "w1", "label": "East Window"}, {"objectId": "w2", "label": "Corridor Window"}]}


def seen(*ids):
    return {"view": {"items": [{"id": i, "kind": "object"} for i in ids]},
            "placed": {"P1": {"name": "Mina"}, "P2": {"name": "Joon"}}}


@pytest.mark.parametrize("light,ids,now", [
    ("morning, bright sunlight streaming through the east window", [], "morning, bright sunlight"),
    ("morning, bright sunlight streaming through the east window", ["w1"],
     "morning, bright sunlight streaming through the east window"),
    ("morning, sunlight streaming through the east window of the studio apartment and soft light from the corridor", [],
     "morning, sunlight and soft light from the corridor"),
    ("soft daylight filtering through the corridor window and the east window", ["w2"],
     "soft daylight through the corridor window"),
    ("evening, warm lamp light", [], "evening, warm lamp light"),
])
def test_the_light_names_no_window_outside_the_picture(light, ids, now):
    assert fp.light_in_frame(light, ROOM, seen(*ids)) == now


def test_the_check_asks_nothing_about_a_door_or_a_person_outside_the_picture():
    items = [{"kind": "opening", "question": "Is Front Door ajar?"}, {"kind": "opening", "question": "Is Joon blocking Front Door?"},
             {"kind": "cast", "question": "Is Mina visible?"}, {"kind": "absent", "question": "Is Joon visible?"}]
    asked = lambda plan: [i["question"] for i in world_service.qa_items(items, None, wm.out_of_frame(ROOM, plan))]  # noqa: E731
    assert asked(seen("P1")) == ["Is Mina visible?", "Is Joon visible?"]
    assert asked(seen("P1", "front")) == ["Is Front Door ajar?", "Is Mina visible?", "Is Joon visible?"]
    assert asked(seen("P1", "P2", "front", "w1", "w2")) == [i["question"] for i in items]


def test_the_planned_camera_says_what_it_does_not_see():
    record, _ = world()
    plan = shot(record, "CN", "s2", "corridor outside")
    names = wm.out_of_frame(record, plan)
    shown = {it["id"] for it in plan["view"]["items"]}
    assert "Narin" not in names
    assert {o["label"] for o in record["objects"] if o["objectId"] not in shown} <= set(names)
    assert not {o["label"] for o in record["objects"] if o["objectId"] in shown} & set(names)
