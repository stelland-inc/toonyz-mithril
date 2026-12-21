"""Slice 3 (owner brief "Slice 3 — Direction Must Respect Approved Facts", 2026-12-11): Step 4 uses the approved world
and never redefines it. Invented data only (the neutral fixture: Mina's flat, Jun at the door, the hallway).

Covered here, through the real readers on stamped graphs:
- the first moment (a waking shot starts asleep) at Step 4 and at the keyframe gate;
- where the camera stands (the S03_SH07 analog: Jun framed in the hallway, Mina inside, nobody in the foreground)
  through the hand-off, ``shot_inputs`` and the solver;
- the Direction's fact check (``direction_facts``): door, outfit and object contradictions and the viewpoint block its
  approval; a missing Step 3 fact is a task; valid actions and camera choices stay free;
- the approval, the edit, the worker's record, the viewpoint route and ``pack-staging``;
- the approved facts 03 is told, and every switch-off path unchanged.
"""

from __future__ import annotations

import copy

import pytest
from fastapi import HTTPException

from app.core import rc3_handoff_carry as carry
from app.core import rc3_world_model as wm
from app.core import rc4_direction_facts as dfacts
from app.core import rc4_fact_gate as g
from tests.test_rc4_fact_gate import SCENE_PACKAGE, _fake_places, _scene, use_places

SH07, SH08 = "S03_SH07", "S03_SH08"


@pytest.fixture
def registered(monkeypatch):
    """As ``tests.test_rc4_fact_gate.registered``: the v2 readers on their own, the approver allowlist, the place reads."""
    from app.config import get_settings
    from app.core import rc3_scene_graph as sg
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()
    monkeypatch.setattr(get_settings(), "rc3_step3_approver_uids", "owner-1")
    monkeypatch.setattr(get_settings(), "rc4_fact_gate_enabled", True)  # stands are read only with the switch on
    _fake_places(monkeypatch)


def _shot(**fields):
    return {"shot_id": "S1", "scene_id": "SC1", "acting": [], **fields}


# --- the first moment ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("shot, held", [
    # the waking shot starts with its result: one moment too late
    (_shot(entry_state="좁은 침대에 누운 미나가 허공에 손을 뻗은 채 눈을 번쩍 뜬다."), True),
    (_shot(entry_state="Mina lies in bed, eyes wide open.", purpose="Mina wakes from the dream."), True),
    (_shot(entry_state="침대에 누운 미나.", acting=[{"actor_ref": "C_MINA", "instruction": "잠에서 깨어 눈을 크게 뜬다."}],
           focus="미나의 놀란 눈"), False),  # the start is asleep; the change is the acting
    (_shot(entry_state="눈을 감고 잠든 미나.", acting=[{"actor_ref": "C_MINA", "instruction": "눈을 번쩍 뜬다."}],
           exit_state="미나가 눈을 뜨고 천장을 본다."), False),  # the end shows the result: right
    (_shot(entry_state="Mina stares at the door, eyes wide open."), False),  # no change performed: a state
    (_shot(entry_state="소파에 잠든 준.", acting=[{"actor_ref": "C_JUN", "instruction": "잠이 든다."}]), True),
    (_shot(entry_state="소파에 앉은 준이 졸린 눈으로 TV를 본다.", acting=[{"actor_ref": "C_JUN", "instruction": "잠이 든다."}]),
     False),
])
def test_a_first_frame_never_shows_the_result_of_the_shot_s_own_change(shot, held):
    found = dfacts.first_moment(shot, "S1")
    assert bool(found) is held
    if held:
        assert found[0]["code"] == g.FIRST_MOMENT and found[0]["step"] == "step4" and found[0]["level"] == g.HOLD
        assert found[0]["path"] == "direction.entry_state" and "first moment" in found[0]["message"]


def test_the_storyboard_start_of_a_waking_shot_is_held_at_step5():
    shot = _shot(entry_state="침대에 누운 미나.", acting=[{"actor_ref": "C_MINA", "instruction": "잠에서 깬다."}])
    late = {"shot_id": "S1", "start_state": "Mina lies in bed looking upward with wide surprised eyes.",
            "visual_instruction": "as she wakes up abruptly"}
    found = dfacts.first_moment(shot, "S1", frame=late)
    # review H3: the instruction sent with the start is part of the first frame too
    assert [(f["code"], f["step"], f["path"]) for f in found] == [
        (g.FIRST_MOMENT, "step5", "storyboard.start_state"), (g.FIRST_MOMENT, "step5", "storyboard.visual_instruction")]
    right = {**late, "start_state": "Mina lies asleep in bed, eyes closed, one arm outstretched.",
             "visual_instruction": "Hold on her still face a moment before she wakes."}
    assert dfacts.first_moment(shot, "S1", frame=right) == []


def test_a_staging_cue_says_the_change_is_performed():
    shot = _shot(entry_state="Mina in bed, eyes open.")
    assert dfacts.first_moment(shot, "S1") == []  # nothing says she wakes
    assert dfacts.first_moment(shot, "S1", cues=["wakes abruptly gasping"])[0]["code"] == g.FIRST_MOMENT


# --- where the camera stands ------------------------------------------------------------------------------------------------


def test_the_s03_sh07_analog_needs_a_camera_side_and_lists_both_sides(registered):
    doc = _scene()
    facts = carry.facts_for_shot(doc, SH07, partners=True, viewpoint=True)
    view = facts["viewpoint"]
    assert facts["camera"] is None and view["needed"] and not view["unknown"]
    assert [(c["zone"], c["people"]) for c in view["candidates"]] == [("zone_entry", ["Mina"]), ("zone_hallway", ["Jun"])]
    found = dfacts.viewpoint_findings(SH07, view)
    assert [(f["code"], f["step"], f["level"]) for f in found] == [(g.VIEWPOINT_MISSING, "step4", g.HOLD)]
    assert "Mina" in found[0]["message"] and "zone_" not in found[0]["message"]


def test_a_shot_with_one_foreground_side_needs_no_decision(registered):
    facts = carry.facts_for_shot(_scene(), SH08, partners=True, viewpoint=True)
    assert facts["viewpoint"]["needed"] is False and dfacts.viewpoint_findings(SH08, facts["viewpoint"]) == []


def _with_viewpoint(doc, stand, shot=SH07):
    return {**doc, "viewpoints": {shot: {"stand": stand, "by": "owner-1", "at": "t"}}}


def test_the_owner_s_stand_places_the_camera_inside_with_mina(registered):
    doc = _with_viewpoint(_scene(), "C_MINA")
    facts = carry.facts_for_shot(doc, SH07, partners=True, viewpoint=True)
    assert facts["camera"]["zone"] == "zone_entry" and facts["camera"]["declared"] == "C_MINA"
    assert "inside" in facts["camera"]["line"].lower() or "entryway" in facts["camera"]["line"].lower()
    assert facts["viewpoint"]["needed"] is False and dfacts.viewpoint_findings(SH07, facts["viewpoint"]) == []


def test_a_zone_stand_and_an_unknown_stand(registered):
    doc = _with_viewpoint(_scene(), "zone_hallway")
    assert carry.facts_for_shot(doc, SH07, viewpoint=True)["camera"]["zone"] == "zone_hallway"
    bad = carry.facts_for_shot(_with_viewpoint(_scene(), "zone_nowhere"), SH07, viewpoint=True)
    assert bad["camera"] is None and bad["viewpoint"]["unknown"]
    assert [f["code"] for f in dfacts.viewpoint_findings(SH07, bad["viewpoint"])] == [g.VIEWPOINT_UNKNOWN]


def test_no_viewpoints_reads_exactly_as_before(registered):
    doc = _scene()
    plain = carry.facts_for_shot(doc, SH07, partners=True)
    asked = carry.facts_for_shot(doc, SH07, partners=True, viewpoint=True)
    assert "viewpoint" not in plain and {k: v for k, v in asked.items() if k != "viewpoint"} == plain


def test_the_solver_stands_where_the_owner_said_and_not_in_the_hallway(registered):
    from tests.test_rc3_world_model import FLAT

    doc = _scene()
    without = wm.shot_inputs(doc, SH07, carry.facts_for_shot(doc, SH07))
    assert without["cameraZone"] is None
    assert wm.shot_plan(copy.deepcopy(FLAT), without, 16 / 9, None)["camera"]["room"] == "hall"  # why it holds
    declared = _with_viewpoint(doc, "C_MINA")
    inputs = wm.shot_inputs(declared, SH07, carry.facts_for_shot(declared, SH07))
    assert inputs["cameraZone"] == "zone_entry"
    plan = wm.shot_plan(copy.deepcopy(FLAT), inputs, 16 / 9, None)
    assert plan["ok"] and plan["camera"]["room"] != "hall"


# --- the Direction's fact check ------------------------------------------------------------------------------------------


def _door_rooms(doc, material="pale wood"):
    rooms = use_places(doc)
    pack = rooms["room_flat"]["pack"]
    pack["openings"] = [{"openingId": "door_front", "objectId": "obj_door", "kind": "door", "label": "front door",
                         "span": [[4.0, 0.0], [5.0, 0.0]], "height": 2.0, "hinge": [4.0, 0.0], "swingInto": "room_hall",
                         "leadsTo": "room_hall", "stagingIds": ["door_front"]}]
    pack["objects"] += [{"objectId": "obj_door", "box": [4.0, 0.0, 5.0, 0.05], "z": [0.0, 2.0], "designId": "d_door",
                         "anchor": "wall"}]
    pack["designs"] += [{"designId": "d_door", "name": "front door", "category": "structural",
                         "size": {"w": 1.0, "d": 0.05, "h": 2.0}, "material": material, "colour": "light brown",
                         "look": None, "front": None, "back": None, "reference": None}]
    return rooms


def _check(doc, rooms=None, package=SCENE_PACKAGE):
    from app.services import rc4_fact_gate as service

    return service.direction_facts(doc, built=package, refused=None, rooms=rooms if rooms is not None else use_places(doc),
                                   keyframe_fixes=True)


def _set(doc, shot_id, **fields):
    for shot in doc["direction"]["shots"]:
        if shot["shot_id"] == shot_id:
            shot.update(fields)
    return doc


def test_the_direction_check_blocks_the_viewpoint_and_lists_step3_tasks(registered):
    doc = _scene()
    record = _check(doc)
    assert record["schema"] == dfacts.SCHEMA and record["status"] == g.HELD
    assert [(b["shotId"], b["code"]) for b in record["blocking"]] == [(SH07, g.VIEWPOINT_MISSING)]
    assert {t["step"] for t in record["tasks"] if t["level"] == g.HOLD} == {"step3", "step4"}
    assert dfacts.codes(record) == [f"FACT:{g.VIEWPOINT_MISSING}:{SH07}"]
    # the owner chooses: nothing of Step 4 blocks any more; the Step 3 tasks stay tasks
    clean = _check(_with_viewpoint(doc, "C_MINA"))
    assert clean["blocking"] == [] and clean["status"] == g.PASS


def test_a_steel_door_against_the_approved_wooden_door_blocks_and_names_both(registered):
    doc = _with_viewpoint(_scene(), "C_MINA")
    _set(doc, "S03_SH02", composition="육중한 회색 철문이 화면 오른쪽을 막고 있다.")
    record = _check(doc, _door_rooms(doc))
    doors = [b for b in record["blocking"] if b["code"] == g.DOOR_CONFLICT]
    assert [(b["shotId"], b["step"]) for b in doors] == [("S03_SH02", "step4")]
    assert "metal" in doors[0]["message"] and "wood" in doors[0]["message"]
    assert {f["source"] for f in doors[0]["fields"]} == {"direction", "place_pack"}
    # the corrected text: no conflict; the approved fact was never changed
    _set(doc, "S03_SH02", composition="밝은 갈색 나무 현관문이 화면 오른쪽을 막고 있다.")
    assert [b for b in _check(doc, _door_rooms(doc))["blocking"] if b["code"] == g.DOOR_CONFLICT] == []


def test_without_an_approved_door_material_nothing_is_assumed(registered):
    doc = _with_viewpoint(_scene(), "C_MINA")
    _set(doc, "S03_SH02", composition="육중한 철문.")
    record = _check(doc, _door_rooms(doc, material=None))
    assert [b for b in record["blocking"] if b["code"] == g.DOOR_CONFLICT] == []  # CD-109's staging note at most


def test_an_object_of_another_material_blocks(registered):
    doc = _with_viewpoint(_scene(), "C_MINA")
    _set(doc, "S02_SH01", composition="창가의 철제 single bed 위에 미나가 앉아 있다.")
    found = [b for b in _check(doc)["blocking"] if b["code"] == g.OBJECT_CONFLICT]
    assert [(b["shotId"], b["subject"]) for b in found] == [("S02_SH01", "S02_SH01:d_bed")]
    _set(doc, "S02_SH01", composition="창가의 single bed 위에 미나가 앉아 있다.")  # no material said: free
    assert [b for b in _check(doc)["blocking"] if b["code"] == g.OBJECT_CONFLICT] == []


def test_an_outfit_against_the_approved_one_blocks(monkeypatch, registered):
    from tests.test_rc4_fact_gate import _looks

    _looks(monkeypatch, {"C_MINA": "grey hoodie, blue jeans", "C_JUN": "long black coat, white shirt, black trousers"})
    doc = _with_viewpoint(_scene(), "C_MINA")
    _set(doc, "S03_SH02", composition="남자의 검은 정장 가슴팍이 화면을 가린다.")
    found = [b for b in _check(doc)["blocking"] if b["code"] == g.OUTFIT_CONFLICT]
    assert [(b["shotId"], b["subject"], b["step"]) for b in found] == [("S03_SH02", "C_JUN", "step4")]


def test_actions_emotions_and_camera_choices_stay_free(registered):
    doc = _with_viewpoint(_scene(), "C_MINA")
    before = _check(doc)
    _set(doc, "S03_SH02", composition="카메라가 낮은 각도에서 천천히 다가간다. 차가운 푸른 빛.",
         acting=[{"actor_ref": "C_MINA", "beat_id": "b", "instruction": "숨을 죽이고 문고리를 잡는다."}])
    assert dfacts.added(before, _check(doc)) == []


def test_a_missing_package_is_a_step3_task_not_a_block(registered):
    record = _check(_with_viewpoint(_scene(), "C_MINA"), package=None)
    assert record["blocking"] == [] and any(t["code"] == g.SOURCE_UNAVAILABLE and t["step"] == "step3"
                                            for t in record["tasks"])


def test_an_edited_direction_is_checked_against_its_last_staging(registered):
    doc = _with_viewpoint(_scene(), "C_MINA")
    _set(doc, "S03_SH02", composition="육중한 철문.")
    doc["directionDigest"] = "edited"  # the edit made the staging stale
    record = _check(doc, _door_rooms(doc))
    assert record["stagingStale"] is True and any(b["code"] == g.DOOR_CONFLICT for b in record["blocking"])


def test_a_check_that_cannot_run_fails_closed(monkeypatch, registered):
    from app.services import rc4_fact_gate as service

    monkeypatch.setattr(service, "plan_shots", lambda *a, **k: 1 / 0)
    record = _check(_scene())
    assert record["failed"] is True and record["status"] == g.HELD


def test_the_storyboard_gate_holds_the_same_viewpoint_and_first_moment(registered):
    from app.services import rc4_fact_gate as service

    doc = _scene()
    _set(doc, "S02_SH01", entry_state="침대에 누운 미나가 눈을 번쩍 뜬다.")
    record = service.storyboard_shots(doc, built=SCENE_PACKAGE, refused=None, sources=doc["assetSources"],
                                      frames=None, keyframe_fixes=True, rooms=use_places(doc))
    codes = {(t["code"], tuple(t["shots"])) for t in record["tasks"]}
    assert (g.VIEWPOINT_MISSING, (SH07,)) in codes and (g.FIRST_MOMENT, ("S02_SH01",)) in codes
    assert {SH07, "S02_SH01"} <= set(record["held"])


# --- approval, edit, worker, route --------------------------------------------------------------------------------------


def _ready(doc):
    return {**doc, "status": "ready", "checkErrors": [f"FACT:{g.VIEWPOINT_MISSING}:{SH07}"]}


def _approve(doc, fact_check):
    from app.core import rc3_workflow

    return rc3_workflow.approve_direction(doc, doc["directionDigest"], {"id": "owner-1", "name": "Owner"},
                                          strict=True, script_current=True, fact_check=fact_check)


def test_the_approval_refuses_a_contradiction_without_any_override(registered):
    from app.core import rc3_workflow

    doc = _ready(_scene())
    with pytest.raises(rc3_workflow.ApprovalRefusedError) as refused:
        rc3_workflow.approve_direction(doc, doc["directionDigest"], {"id": "owner-1"}, strict=True,
                                       script_current=True, reason="approve anyway", fact_check=_check(doc))
    assert refused.value.code == dfacts.REFUSED and refused.value.facts[0]["code"] == g.VIEWPOINT_MISSING
    assert refused.value.detail()["facts"]


def test_the_approval_of_a_clean_direction_records_the_viewpoints(registered):
    doc = _ready(_with_viewpoint(_scene(), "C_MINA"))
    record = _approve(doc, _check(doc))
    assert record["checkErrorsAtApproval"] == [] and record["viewpointsDigest"] == g.viewpoints_digest(doc)
    approved = {**doc, "approval": record}
    assert g.owner_approved(approved, {"owner-1"})
    moved = {**approved, "viewpoints": {SH07: {"stand": "zone_hallway"}}}
    assert not g.owner_approved(moved, {"owner-1"})  # a change after approval needs a new one


@pytest.mark.parametrize("fact_check, code", [({"failed": True}, "facts_unreadable"),
                                              ({"directionDigest": "other", "blocking": []}, "direction_changed")])
def test_an_unchecked_or_outdated_check_refuses(fact_check, code, registered):
    from app.core import rc3_workflow

    with pytest.raises(rc3_workflow.ApprovalRefusedError) as refused:
        _approve(_ready(_scene()), fact_check)
    assert refused.value.code == code


def test_switch_off_the_approval_is_as_before(registered):
    doc = {**_scene(), "status": "ready", "checkErrors": []}
    record = _approve(doc, None)
    assert "viewpointsDigest" not in record and record["checkErrorsAtApproval"] == []
    assert g.viewpoints_digest(doc) is None


def _fake_reads(monkeypatch, rooms=None):
    from app.services import rc4_fact_gate as service

    async def package(runs, project_id, run_id):
        return SCENE_PACKAGE, None

    async def places(project_id, strict=False):
        return rooms if rooms is not None else use_places(_scene())

    monkeypatch.setattr(service, "package", package)
    monkeypatch.setattr(service, "approved_places", places)


@pytest.mark.asyncio
async def test_an_edit_that_writes_a_steel_door_is_refused_and_its_correction_is_not(monkeypatch, registered):
    from app.api.routes import rc3_direction_jobs as route
    from app.core import rc3_direction

    doc = _with_viewpoint(_scene(), "C_MINA")
    _fake_reads(monkeypatch, _door_rooms(doc))

    class Request:
        project_id, run_id, direction_id = "p1", "r1", "d1"

    steel = _set(copy.deepcopy(doc), "S03_SH02", composition="육중한 철문.")["direction"]
    refused, _record = await route._edit_fact_check(None, Request, {}, doc, steel)
    assert isinstance(refused, HTTPException) and refused.status_code == 422
    assert refused.detail["code"] == dfacts.REFUSED and refused.detail["errors"] == [f"FACT:{g.DOOR_CONFLICT}:S03_SH02"]
    bad = {**doc, "direction": steel, "directionDigest": rc3_direction.direction_digest(steel)}
    fixed = _set(copy.deepcopy(bad), "S03_SH02", composition="나무 현관문.")["direction"]
    refusal, record = await route._edit_fact_check(None, Request, {}, bad, fixed)
    assert refusal is None and record["blocking"] == []


@pytest.mark.asyncio
async def test_the_worker_stores_the_check_and_replaces_old_fact_codes(monkeypatch, registered):
    from app.workers.handlers import rc3_direction_generation as handler

    doc = _scene()
    _fake_reads(monkeypatch)
    writes = []

    class Runs:
        async def get_direction(self, *ids):
            return doc

    async def update(fields):
        writes.append(fields)

    errors = await handler.direction_fact_check(Runs(), "p1", "r1", "d1", ["SCHEMA:x", "FACT:OLD:S1"], update)
    assert errors == ["SCHEMA:x", f"FACT:{g.VIEWPOINT_MISSING}:{SH07}"]
    assert writes[0]["factCheck"]["schema"] == dfacts.SCHEMA and writes[0]["checkErrors"] == errors


@pytest.mark.asyncio
async def test_the_viewpoint_route_keeps_a_valid_stand_and_refuses_an_unknown_one(monkeypatch, registered):
    from app.api.routes import rc3_direction_jobs as route
    from app.config import get_settings

    doc = _scene()
    stored = {}

    class Service:
        async def get_direction(self, *ids):
            return doc

        async def transact_direction(self, *args):
            fields = args[-1](copy.deepcopy(doc))
            stored.update(fields or {})
            return fields

    async def decider(project_id, user):
        return None

    _fake_reads(monkeypatch)
    monkeypatch.setattr(get_settings(), "rc4_fact_gate_enabled", True)
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: Service())
    monkeypatch.setattr(route, "require_project_access", decider)

    class User:
        uid = "owner-1"

    ok = await route.set_rc3_viewpoint(route.Rc3ViewpointRequest(
        project_id="p1", run_id="r1", direction_id="d1", base_digest=doc["directionDigest"], shot_id=SH07,
        stand="C_MINA"), User())
    assert ok["camera"]["zone"] == "zone_entry" and stored["viewpoints"][SH07]["stand"] == "C_MINA"
    with pytest.raises(HTTPException) as refused:
        await route.set_rc3_viewpoint(route.Rc3ViewpointRequest(
            project_id="p1", run_id="r1", direction_id="d1", base_digest=doc["directionDigest"], shot_id=SH07,
            stand="zone_nowhere"), User())
    assert refused.value.detail["code"] == "viewpoint_unknown"
    monkeypatch.setattr(get_settings(), "rc4_fact_gate_enabled", False)
    with pytest.raises(HTTPException) as off:
        await route.set_rc3_viewpoint(route.Rc3ViewpointRequest(
            project_id="p1", run_id="r1", direction_id="d1", base_digest=doc["directionDigest"], shot_id=SH07,
            stand="C_MINA"), User())
    assert off.value.status_code == 404


def test_pack_staging_reads_the_approved_direction_first(monkeypatch):
    from app.api.routes import rc4_room_records as route
    from tests.test_rc4_place_pack_routes import _with_suggested_pack, _Worlds

    api, key = _with_suggested_pack(monkeypatch)
    monkeypatch.setattr(api.settings, "rc3_step3_approver_uids", "owner-1")  # the route's own settings
    seen = []
    approved = {"id": "old", "updatedAt": "2026-12-01", "directionDigest": "a",
                "approval": {"via": "server", "approvedBy": {"id": "owner-1"}, "directionDigest": "a"}}

    class Directions(_Worlds):
        async def list_directions(self, project_id, run_id):
            return [approved, {"id": "new", "updatedAt": "2026-12-09"}]

    from app.services import rc4_fact_gate as service

    monkeypatch.setattr(route, "world_reader", lambda: Directions())
    monkeypatch.setattr(service, "staging_lists", lambda doc, places: seen.append(doc["id"]) or {"zones": [], "doors": []})
    out = api.get("/pack-staging", room_key=key, run_id="run1").json()
    assert seen == ["old"] and out["directionSource"] == "approved"


# --- what 03 is told ------------------------------------------------------------------------------------------------------


def test_03_is_told_the_approved_place_and_nothing_when_nothing_is_approved(registered):
    from app.prompts import rc4_direction_facts as prompts
    from app.prompts.rc3_templates import direction_template

    doc = _scene()
    facts = dfacts.approved_facts(None, _door_rooms(doc))
    place = facts["places"][0]
    assert place["backgrounds"] == ["BG:L1"] and place["doorways"][0]["design"].startswith("light brown pale wood")
    assert place["doorways"][0]["opens"] == "away from this room" and "pale wood single bed" in " ".join(place["objects"])
    assert dfacts.approved_facts(None, {}) is None and dfacts.approved_facts({}, None) is None
    base = direction_template(True, True, False)
    variant = prompts.with_facts(base)
    assert variant.render().startswith(base.render()) and prompts.RC4_DIRECTION_FACTS_RULES in variant.render()
    assert variant.id == f"{base.id}_facts" and variant.content_hash != base.content_hash
    assert prompts.with_facts(base) is variant


# --- review fix pass (NOT READY round 1: H1–H4, M1–M8, L1–L2) -------------------------------------------------------------


def test_the_owner_s_stand_reaches_the_05_06_shot_facts_and_staging_too(registered):
    """H2: one stand for every reader, even against the foreground (Mina in front, the owner chose the hallway)."""
    doc = _with_viewpoint(_scene(), "zone_hallway", shot=SH08)
    facts = carry.facts_for_shot(doc, SH08, shot_facts=True)
    camera = facts["shotFacts"]["start_frame"]["camera"]
    assert camera and "corridor" in camera.lower()
    from app.core import rc3_scene_graph as sg

    assert sg._current_graph_with(doc, SH08)["scene"]["shots"][-1]["camera"]["stand"] == "zone_hallway"
    plain = carry.facts_for_shot(_scene(), SH08, shot_facts=True)["shotFacts"]["start_frame"]["camera"]
    assert plain != camera  # without the stand: the foreground's side, as before


def test_only_the_switched_route_writes_a_stand_and_none_reads_as_before(registered):
    """M8 as built after the phase gate (test_rc3_derived: the scene graph reads no settings): the viewpoint route is
    the only writer and refuses with the switch off (see the route test); a Direction without stands reads as before."""
    from app.core import rc3_scene_graph as sg

    assert sg.viewpoint_stands(_scene()) == {} and sg.with_stands(g_ := sg._current_graph_with(_scene(), SH07), {}) is g_
    assert sg.viewpoint_stands(_with_viewpoint(_scene(), "C_MINA")) == {SH07: "C_MINA"}


@pytest.mark.parametrize("fields, held", [
    ({"entry_state": "침대에 누운 미나.", "composition": "눈을 번쩍 뜬 미나의 얼굴 클로즈업."}, True),  # H3
    ({"entry_state": "Mina in bed.", "focus": "her eyes wide open", "purpose": "Mina wakes up."}, True),  # a state
    # M1: no waking performed, so nothing to hold
    ({"entry_state": "Mina is awake beside Jun.", "acting": [{"instruction": "Mina wakes Jun."}]}, False),
    ({"entry_state": "눈을 크게 뜬 미나.", "acting": [{"instruction": "컵을 바닥에 떨어뜨려 깬다."}]}, False),
    ({"entry_state": "Wide-eyed, Mina stands up.", "purpose": "In the wake of the crash."}, False),
    ({"entry_state": "Mina, who woke an hour ago, is awake."}, False),
    ({"entry_state": "눈을 크게 뜬 미나.", "purpose": "그 말에 눈이 번쩍 뜨인다."}, False),
    # The idiom in its polite and other forms is a realisation, never a waking (run 2026-12-16, S02_SH02).
    ({"entry_state": "침대 위에서 넋이 나간 표정으로 굳어 있던 나린의 눈이 번쩍 뜨입니다."}, False),
    ({"entry_state": "그 말에 미나의 눈이 번쩍 뜨여 고개를 든다."}, False),
    ({"entry_state": "눈이 번쩍 뜨일 만큼 놀란 미나."}, False),
])
def test_the_first_moment_reads_the_whole_start_and_only_a_real_waking(fields, held):
    assert bool(dfacts.first_moment(_shot(**fields), "S1")) is held


@pytest.mark.parametrize("text", ["침대에 누운 미나가 눈을 번쩍 뜬다.", "누워 있던 미나의 눈이 번쩍 뜨고 숨을 몰아쉰다.",
                                  "잠든 미나가 눈을 번쩍 떴다."])
def test_a_waking_written_after_the_idiom_fix_still_holds(text):
    """The idiom's forms are left out, never the waking itself: an eyes-open start still holds."""
    assert bool(dfacts.first_moment(_shot(entry_state=text), "S1")) is True


def test_a_waking_shot_s_keyframe_request_says_the_instant_before():
    line = dfacts.start_line(_shot(entry_state="침대에 누운 미나.", acting=[{"instruction": "잠에서 깬다."}]))
    assert line.startswith("FIRST MOMENT:") and "asleep, eyes closed" in line and "do not draw them awake" in line
    assert dfacts.start_line(_shot(entry_state="Mina reads at the desk.")) is None


@pytest.mark.parametrize("text", [
    # Independent review 2026-12-17, H-2: the same waking in the 합니다 and 해요 styles, and with how the eyes open
    "잠든 미나가 눈을 번쩍 뜹니다", "미나가 눈을 뜹니다.", "미나가 눈을 떠요.", "미나가 눈을 떴습니다.", "미나가 눈을 떴어요.",
    "미나가 눈을 떠 천장을 본다.", "미나가 눈을 떠서 천장을 본다.", "미나가 눈을 뜨자 천장이 보인다.", "미나가 눈을 천천히 뜬다.",
    "미나의 눈이 스르르 떠진다.", "미나의 눈이 번쩍 떠집니다.", "미나가 잠에서 깨어납니다.", "미나가 깨어났다.", "미나가 깨어납니다.",
    "미나가 잠에서 깹니다.", "침대에서 막 눈을 뜬 미나",
])
def test_a_waking_is_read_in_every_speech_style(text):
    shot = _shot(entry_state="침대에 누운 미나.", acting=[{"instruction": text}])
    assert "the person who wakes is asleep" in (dfacts.start_line(shot) or "")  # the act is read on its own (``doing``)
    late = {"start_state": "Mina sits up, her eyes wide open."}
    assert [f["change"] for f in dfacts.first_moment(shot, "S1", frame=late)] == ["waking"]


@pytest.mark.parametrize("text", ["미나가 눈을 뜹니다.", "미나의 눈이 번쩍 떠집니다.", "미나가 깨어났습니다.", "눈을 천천히 뜬 미나.",
                                  "미나가 잠에서 깹니다."])
def test_a_start_that_shows_the_waking_s_result_is_read_in_every_speech_style(text):
    shot = _shot(entry_state=text, acting=[{"instruction": "미나가 잠에서 깬다."}])  # the act from elsewhere: ``result`` alone
    assert bool(dfacts.first_moment(shot, "S1")) is True


@pytest.mark.parametrize("text", [
    "그 말에 눈이 번쩍 뜨입니다.", "눈이 번쩍 뜨인다.", "눈이 번쩍 뜨였다.", "눈이 번쩍 뜨임을 느낀다.",  # the idiom
    "상태창이 번쩍 뜬다.", "조명이 번쩍 떴다.", "귀가 번쩍 떴다.",  # M-4: not an eye
    "미나가 눈을 보고 떠난다.", "미나가 눈을 뜨지 못한다.", "미나가 눈을 감았다 뜬다.", "미나가 눈을 크게 뜬다.",  # no waking
    "미나가 첫눈을 떠올린다.", "눈을 뜬 채 누운 미나.",
])
def test_what_is_no_waking_says_no_first_moment(text):
    """Each is read by the act's pattern alone: the start's result words are in the entry state (review M-5)."""
    shot = _shot(entry_state="눈을 크게 뜬 미나.", purpose=text)
    assert dfacts.start_line(shot) is None
    assert dfacts.first_moment(shot, "S1") == []


def test_the_idiom_at_the_start_of_a_waking_shot_is_not_its_result():
    """Review M-5: the result's pattern alone (the act is read from the acting)."""
    shot = _shot(entry_state="미나의 눈이 번쩍 뜨여 고개를 든다.", acting=[{"instruction": "미나가 잠에서 깬다."}])
    assert dfacts.first_moment(shot, "S1") == []


@pytest.mark.parametrize("text, waking", [
    ("알람 소리에 미나의 눈이 번쩍 뜨입니다.", True), ("잠들어 있던 미나의 눈이 번쩍 뜨인다.", True),
    ("악몽에서 벗어난 미나의 눈이 번쩍 뜨였다.", True), ("그 이름에 미나의 눈이 번쩍 뜨입니다.", False)])
def test_the_idiom_beside_a_word_for_sleep_is_the_waking_itself(text, waking):
    """Review M-3: "눈이 번쩍 뜨이다" is ambiguous; what wakes a sleeper in the same text settles it."""
    shot = _shot(acting=[{"instruction": text}])
    assert bool(dfacts.start_line(shot)) is waking
    assert bool(dfacts.first_moment(shot, "S1", frame={"start_state": "Mina, her eyes wide open."})) is waking


def test_the_idiom_s_cue_in_another_text_does_not_count():
    shot = _shot(acting=[{"instruction": "그 말에 미나의 눈이 번쩍 뜨인다."}, {"instruction": "잠든 준을 본다."}])
    assert dfacts.start_line(shot) is None


@pytest.mark.parametrize("text", ["미나가 잠듭니다.", "미나가 잠이 듭니다.", "미나가 잠들었다.", "미나가 눈을 감습니다."])
def test_falling_asleep_is_read_in_every_speech_style(text):
    assert "the person who falls asleep is awake" in (dfacts.start_line(_shot(acting=[{"instruction": text}])) or "")


def test_one_who_had_fallen_asleep_is_not_falling_asleep():
    assert dfacts.start_line(_shot(acting=[{"instruction": "잠들었던 자리를 본다."}])) is None


def test_a_genitive_name_is_no_material():
    assert dfacts._material_before("유리의 책상 앞", "책상") == []  # 유리 is a given name here (M1)
    assert dfacts._material_before("철제 책상", "책상") == [("metal", "철제 책상")]


def test_the_direction_s_point_of_view_against_the_staging_s_camera_side(registered):
    """H4: Mina is in the foreground inside; the text says the shot is Jun's point of view from the hallway."""
    doc = _scene()
    _set(doc, SH08, composition="Jun's point of view through the gap of the door.")
    found = [b for b in _check(doc)["blocking"] if b["code"] == g.VIEWPOINT_CONFLICT]
    assert [(b["shotId"], b["candidates"][0]["members"]) for b in found] == [
        (SH08, [{"entityId": "C_JUN", "name": "Jun"}])]
    # the owner decides: Jun's place (or any stand on purpose) clears it
    assert [b for b in _check(_with_viewpoint(doc, "C_JUN", shot=SH08))["blocking"]
            if b["code"] == g.VIEWPOINT_CONFLICT] == []
    _set(doc, SH08, composition="미나의 시선으로 문틈을 본다.")  # her own side: no conflict
    assert [b for b in _check(doc)["blocking"] if b["code"] == g.VIEWPOINT_CONFLICT] == []


def test_the_candidates_pair_each_person_with_their_own_id(registered):
    view = carry.facts_for_shot(_scene(), SH07, viewpoint=True)["viewpoint"]
    assert [c["members"] for c in view["candidates"]] == [[{"entityId": "C_MINA", "name": "Mina"}],
                                                          [{"entityId": "C_JUN", "name": "Jun"}]]


def test_a_closed_door_needs_no_camera_side():
    """M5: through a closed door the camera can only stand on the side the frame shows."""
    from app.core import rc3_state_v2 as v2

    zones = {"in": {"description": "inside"}, "out": {"description": "outside"}}
    state = {"characters": {"A": {"present": True, "zone": "in", "name": "A"}, "B": {"present": True, "zone": "out",
                                                                                   "name": "B"}},
             "openings": {"door": "closed"}}
    shot = {"camera": {"toward": "B"}, "in_frame": [{"entity_id": "B", "depth": "mid"}]}
    relevant = [("door", "in", "out")]
    assert v2._viewpoint_need(state, shot, zones, relevant, None, None)["needed"] is False
    state["openings"]["door"] = "ajar"
    assert v2._viewpoint_need(state, shot, zones, relevant, None, None)["needed"] is True


@pytest.mark.asyncio
async def test_failed_reads_fail_the_check(monkeypatch, registered):
    """M4: a read that failed is a failed check (the approval refuses it), never a check with nothing approved."""
    from app.services import rc4_fact_gate as service

    async def package(runs, project_id, run_id):
        return None, "READ_FAILED"

    async def places(project_id, strict=False):
        raise RuntimeError("firestore down")

    monkeypatch.setattr(service, "package", package)
    reads = await service.check_reads(None, "p1", "r1")
    assert reads["reads_failed"] is True
    assert service.direction_facts(_scene(), **reads, keyframe_fixes=True)["failed"] is True
    monkeypatch.setattr(service, "approved_places", places)
    _fake_reads(monkeypatch)  # package fine again
    monkeypatch.setattr(service, "approved_places", places)
    assert (await service.check_reads(None, "p1", "r1"))["reads_failed"] is True


@pytest.mark.asyncio
async def test_the_worker_keeps_the_paid_direction_when_the_check_cannot_run(monkeypatch, registered):
    """M6: a storage error after the paid work is a failed check stored on the Direction, never a failed job."""
    from app.workers.handlers import rc3_direction_generation as handler

    class Runs:
        async def get_direction(self, *ids):
            raise RuntimeError("firestore down")

    writes = []

    async def update(fields):
        writes.append(fields)

    errors = await handler.direction_fact_check(Runs(), "p1", "r1", "d1", ["SCHEMA:x"], update)
    assert errors == ["SCHEMA:x", dfacts.FAILED_CODE] and writes[0]["factCheck"]["failed"] is True


def test_a_check_made_before_a_viewpoint_change_is_not_accepted(registered):
    """L2: a stand set or cleared after the check was made refuses the approval (made again on the next try)."""
    from app.core import rc3_workflow

    checked = _ready(_with_viewpoint(_scene(), "C_MINA"))
    record = _check(checked)
    moved = {**checked, "viewpoints": {}}
    with pytest.raises(rc3_workflow.ApprovalRefusedError) as refused:
        _approve(moved, record)
    assert refused.value.code == "direction_changed"


def test_switch_off_stored_fact_codes_never_block_an_approval(registered):
    doc = {**_scene(), "status": "ready", "checkErrors": [f"FACT:{g.DOOR_CONFLICT}:S03_SH02"]}
    assert _approve(doc, None)["checkErrorsAtApproval"] == []


class _ApprovalService:
    def __init__(self, direction):
        self.direction, self.updates = direction, []

    def direction_ref(self, *ids):
        return ids

    async def get_run(self, *ids):
        return {"views": {}}

    async def get_direction(self, *ids):
        return copy.deepcopy(self.direction)

    async def write_approval(self, ref, decide):
        return decide(copy.deepcopy(self.direction))

    async def update_direction(self, *args):
        self.updates.append(args[-1])
        self.direction.update(args[-1])

    async def transact_direction(self, *args):
        fields = args[-1](copy.deepcopy(self.direction))
        if fields:
            self.updates.append(fields)
            self.direction.update(fields)
        return fields


async def _route_approve(monkeypatch, service):
    from app.api.routes import rc3_approvals as route
    from app.config import get_settings

    async def allowed(*a):
        return None

    async def unchanged(*a):
        return []

    monkeypatch.setattr(get_settings(), "rc3_keyframe_fixes_enabled", True)
    monkeypatch.setattr(route, "require_project_decider", allowed)
    monkeypatch.setattr(route, "_changed_sheets_for_approval", unchanged)
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)

    class User:
        uid = "owner-1"

    return await route.approve_rc3_direction(route.Rc3DirectionApprovalRequest(
        project_id="p1", run_id="r1", direction_id="d1", direction_digest=service.direction["directionDigest"]), User())


@pytest.mark.asyncio
async def test_the_approval_route_refuses_and_stores_what_blocks_an_old_direction(monkeypatch, registered):
    """H1 / M7: a Direction made before the check (no FACT codes, no factCheck) is refused through the real route, and
    the check that refused it is stored, so the page shows the rows and the camera-side choice."""
    _fake_reads(monkeypatch)
    service = _ApprovalService({**_scene(), "status": "ready", "checkErrors": []})
    with pytest.raises(HTTPException) as refused:
        await _route_approve(monkeypatch, service)
    assert refused.value.status_code == 409 and refused.value.detail["code"] == dfacts.REFUSED
    stored = service.updates[-1]
    assert stored["checkErrors"] == [f"FACT:{g.VIEWPOINT_MISSING}:{SH07}"]
    assert stored["factCheck"]["blocking"][0]["candidates"]
    # the owner chooses through the route; then the route approves with the stand recorded
    service.direction.update({"viewpoints": {SH07: {"stand": "C_MINA"}}})
    approval = (await _route_approve(monkeypatch, service))["approval"]
    assert approval["viewpointsDigest"] == g.viewpoints_digest(service.direction)


@pytest.mark.asyncio
async def test_the_viewpoint_route_stores_the_new_check_and_its_codes(monkeypatch, registered):
    """H1: after a stand, the stored check and the FACT codes are the new ones (the picker's row goes away)."""
    from app.api.routes import rc3_direction_jobs as route

    _fake_reads(monkeypatch)
    doc = {**_scene(), "checkErrors": ["SCHEMA:x", f"FACT:{g.VIEWPOINT_MISSING}:{SH07}"]}
    stored = {}

    class Service:
        async def get_direction(self, *ids):
            return doc

        async def transact_direction(self, *args):
            fields = args[-1](copy.deepcopy(doc))
            stored.update(fields or {})
            return fields

    async def decider(project_id, user):
        return None

    monkeypatch.setattr(route, "get_rc3_run_service", lambda: Service())
    monkeypatch.setattr(route, "require_project_access", decider)

    class User:
        uid = "owner-1"

    out = await route.set_rc3_viewpoint(route.Rc3ViewpointRequest(
        project_id="p1", run_id="r1", direction_id="d1", base_digest=doc["directionDigest"], shot_id=SH07,
        stand="C_MINA"), User())
    assert stored["checkErrors"] == ["SCHEMA:x"] == out["checkErrors"]
    assert stored["factCheck"]["blocking"] == [] and stored["viewpointsDigest"] == out["viewpointsDigest"]


def test_pack_staging_switch_off_reads_as_before(monkeypatch):
    from app.api.routes import rc4_room_records as route
    from tests.test_rc4_place_pack_routes import _with_suggested_pack, _Worlds

    api, key = _with_suggested_pack(monkeypatch, gate=False)

    class Directions(_Worlds):
        async def list_directions(self, project_id, run_id):
            return [{"id": "new", "updatedAt": "2026-12-09"}]

    monkeypatch.setattr(route, "world_reader", lambda: Directions())
    out = api.get("/pack-staging", room_key=key, run_id="run1")
    assert "directionSource" not in out.json()



# --- re-review conditions (READY WITH CONDITIONS: N1, N2) and N3, N4, R1 ---------------------------------------------------


@pytest.mark.asyncio
async def test_a_viewpoint_never_overwrites_a_change_made_meanwhile(monkeypatch, registered):
    """N1: the write is decided on the direction as it is at the write; an edit that landed meanwhile refuses it."""
    from app.api.routes import rc3_direction_jobs as route

    _fake_reads(monkeypatch)
    doc = {**_scene(), "checkErrors": []}

    class Service:
        async def get_direction(self, *ids):
            return doc

        async def transact_direction(self, *args):
            meanwhile = {**doc, "directionDigest": "edited", "checkErrors": ["STAGING_STALE"]}
            return args[-1](meanwhile)

    async def decider(project_id, user):
        return None

    monkeypatch.setattr(route, "get_rc3_run_service", lambda: Service())
    monkeypatch.setattr(route, "require_project_access", decider)

    class User:
        uid = "owner-1"

    with pytest.raises(HTTPException) as refused:
        await route.set_rc3_viewpoint(route.Rc3ViewpointRequest(
            project_id="p1", run_id="r1", direction_id="d1", base_digest=doc["directionDigest"], shot_id=SH07,
            stand="C_MINA"), User())
    assert refused.value.detail["code"] == "direction_changed"


@pytest.mark.parametrize("fields, held", [
    # N2: waking someone else is not this shot's own waking
    ({"entry_state": "Mina is awake.", "acting": [{"instruction": "Mina wakes up her brother Jun."}]}, False),
    ({"entry_state": "눈을 뜬 미나.", "acting": [{"instruction": "동생을 흔들어 잠에서 깨운다."}]}, False),
    # N3: the composition and focus may narrate the change; only a state is the first frame's
    ({"entry_state": "침대에 누운 미나.", "composition": "카메라가 다가가자 미나가 눈을 번쩍 뜨고 숨을 몰아쉰다."}, False),
    ({"entry_state": "침대에 누운 미나.", "focus": "눈을 뜨는 순간의 미나"}, False),
    ({"entry_state": "눈을 뜬 미나.", "acting": [{"instruction": "미나가 깬다."}]}, True),
    ({"entry_state": "Mina, eyes open.", "acting": [{"instruction": "알람 소리에 눈을 뜬다."}]}, True),
    ({"entry_state": "The kids are awake.", "purpose": "The kids wake as the alarm rings."}, True),
    ({"entry_state": "Mina is awake.", "acting": [{"instruction": "Mina wakes him up gently."}]}, False),  # spot-check L1
])
def test_the_re_review_first_moment_cases(fields, held):
    assert bool(dfacts.first_moment(_shot(**fields), "S1")) is held


def test_the_start_line_names_who_performs_the_change():
    line = dfacts.start_line(_shot(acting=[{"instruction": "잠에서 깬다."}]))
    assert "the person who wakes is asleep, eyes closed" in line
    assert dfacts.start_line(_shot(acting=[{"instruction": "Mina wakes up her brother Jun."}])) is None


def test_a_character_s_gaze_is_no_camera_point_of_view_and_the_staging_side_is_offered(registered):
    """N4: "미나의 시선이 준에게" is a gaze; "Jun's point of view" asks for the camera, and both sides are offered."""
    doc = _scene()
    _set(doc, SH08, composition="문틈 너머 Jun의 시선이 미나에게 꽂힌다.")
    assert [b for b in _check(doc)["blocking"] if b["code"] == g.VIEWPOINT_CONFLICT] == []
    _set(doc, SH08, composition="Jun's point of view through the gap of the door.")
    found = [b for b in _check(doc)["blocking"] if b["code"] == g.VIEWPOINT_CONFLICT][0]
    assert [c["zone"] for c in found["candidates"]] == ["zone_hallway", "zone_entry"]
    assert found["candidates"][1]["members"] == [{"entityId": "C_MINA", "name": "Mina"}]


@pytest.mark.asyncio
async def test_the_storyboard_gate_gives_an_old_direction_its_camera_choice(registered):
    """R1: a Direction with no check of its own gets the camera-side holds the storyboard gate found."""
    from app.services import rc4_fact_gate as service
    from app.workers.handlers import rc3_storyboard_generation as handler

    doc = {**_scene(), "checkErrors": ["SCHEMA:x"]}
    record = service.storyboard_shots(doc, built=SCENE_PACKAGE, refused=None, sources=doc["assetSources"],
                                      frames=None, keyframe_fixes=True, rooms=use_places(doc))
    service_ = _ApprovalService(doc)
    await handler.store_step4_holds(service_, "p1", "r1", "d1", doc, record)
    stored = service_.updates[-1]
    assert stored["checkErrors"] == ["SCHEMA:x", f"FACT:{g.VIEWPOINT_MISSING}:{SH07}"]
    assert stored["factCheck"]["blocking"][0]["candidates"]
    # a Direction that has its own check for this text is left as it is
    service_.updates.clear()
    await handler.store_step4_holds(service_, "p1", "r1", "d1", service_.direction, record)
    assert service_.updates == []


@pytest.mark.asyncio
async def test_the_edit_route_stores_the_edited_direction_s_codes_and_check(monkeypatch, registered):
    """M7 (re-review): through the real edit route, an edit keeps the camera-side row (its FACT code) and stores the
    edited text's check."""
    from app.api.routes import rc3_direction_jobs as route
    from app.config import get_settings

    _fake_reads(monkeypatch)
    doc = {**_scene(), "status": "ready", "checkErrors": [f"FACT:{g.VIEWPOINT_MISSING}:{SH07}"]}
    doc.pop("stateValidationSummary", None)
    written = {}

    class Service:
        async def get_run(self, *ids):
            return {"script": {}, "views": {}}

        async def get_direction(self, *ids):
            return copy.deepcopy(doc)

        async def list_storyboards(self, *ids):
            return []

        async def apply_direction_edit(self, *args, check_errors=None, **kw):
            written["checkErrors"] = check_errors
            return 1

        async def transact_direction(self, *args):
            fields = args[-1]({**doc, "directionDigest": written.get("digest")})
            written.update(fields or {})
            return fields

    async def access(*a):
        return None

    async def unchanged(*a):
        return []

    real_digest = route.rc3_direction.direction_digest
    monkeypatch.setattr(route.rc3_direction, "direction_digest",
                        lambda d: written.setdefault("digest", real_digest(d)))
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: Service())
    monkeypatch.setattr(route, "require_project_access", access)
    monkeypatch.setattr(route, "changed_sheets", unchanged)
    from app.core import rc3_script

    monkeypatch.setattr(rc3_script, "direction_is_current", lambda run, d: True)
    monkeypatch.setattr(rc3_script, "validate", lambda *a, **k: [])
    monkeypatch.setattr(route.rc3_direction, "run_check_direction", lambda *a, **k: [])
    monkeypatch.setattr(get_settings(), "rc3_staging_guard_enabled", False)
    shot = doc["direction"]["shots"][0]
    request = route.Rc3DirectionEditRequest(project_id="p1", run_id="r1", direction_id="d1",
                                            base_digest=doc["directionDigest"], shot_id=shot["shot_id"],
                                            fields={"purpose": "A calmer purpose."},
                                            editor={"id": "owner-1", "name": "Owner"})

    class User:
        uid = "owner-1"

    await route.edit_rc3_direction(request, User())
    assert f"FACT:{g.VIEWPOINT_MISSING}:{SH07}" in written["checkErrors"]
    assert written["factCheck"]["directionDigest"] == written["digest"]
