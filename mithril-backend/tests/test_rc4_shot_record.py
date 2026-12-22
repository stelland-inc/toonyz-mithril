"""The shot record in shadow (prompt optimization Slice 1; ``app/core/rc4_shot_record.py``, ``app/services/rc4_shot_record.py``):
one structured record per shot, what each value came from, and where the Direction's words and staging differ. Invented
stories only, offline and $0.
"""

from __future__ import annotations

import datetime
import json
from types import SimpleNamespace

import pytest

from app.core import rc3_camera_side, rc3_handoff_carry, rc3_state_v2
from app.core import rc3_scene_graph as sg
from app.core import rc3_world_model as wm
from app.core import rc4_shot_record as rec
from app.services import rc4_shot_record as service
from tests.rc4_e1_support import char, ev, graph, scene_input, shot

MINA, JUN = "C_MINA", "C_JUN"
SAID = {MINA: "미나", JUN: "준호"}
BOTH = [{"entity_id": MINA, "screen": "left", "depth": "mid"}, {"entity_id": JUN, "screen": "right", "depth": "mid"}]


@pytest.fixture(autouse=True)
def readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # registered for these tests only
    rc3_state_v2.register_readers()


def told(shot_id, scene="S1", *, entry="", composition="", focus="", acting=(), assets=(), **extra):
    return {"shot_id": shot_id, "scene_id": scene, "entry_state": entry, "composition": composition, "focus": focus,
            "acting": [{"actor_ref": a, "instruction": i} for a, i in acting], "asset_ids": list(assets), **extra}


def named(cid, zone, name):
    return {**char(cid, zone), "name": name}


def document(shots, *, in_frame=BOTH, camera=None, door="closed", performances=None, events=(), jun_present=True):
    """A Direction of one scene (two people, one door), stamped by the engine as a stored one is."""
    staged = [shot("SH1", list(events), in_frame=in_frame, camera=camera), shot("SH2", [], in_frame=in_frame)]
    if performances is not None:
        staged[0]["performances"] = performances
    jun = named(JUN, "ext_z_door", "Jun") if jun_present else {**named(JUN, None, "Jun"), "present": False}
    g = graph("S1", [named(MINA, "z_door", "Mina"), jun], staged,
              openings=[{"opening_id": "obj_door", "state": door}])
    walked = rc3_state_v2.evaluate_episode([scene_input(g, "S1", release="all", with_beats=False)])
    return {"direction": {"shots": shots}, "sceneGraphs": {"S1": rc3_state_v2.scene_record(g, walked["scenes"][0])},
            "assets": [], "sceneGraphDigest": "d1", "directionDigest": "d1"}


def plain(composition, **extra):
    return document([told("SH1", entry="미나와 준호가 마주 서 있다.", composition=composition, assets=("BG:L_HALL",)),
                     told("SH2", entry="문이 닫혀 있다.")], **extra)


def of(record, shot_id="SH1"):
    return record["shots"][shot_id]


def kinds(record, outcome=None):
    return [(c["shotId"], c["kind"], c["outcome"]) for c in record["conflicts"] if outcome in (None, c["outcome"])]


# --- the record --------------------------------------------------------------------------------------------------------


def test_a_shot_has_one_record_with_its_camera_cast_doors_and_sources():
    record = rec.build(plain("미디엄 샷."), SAID)
    assert record["schema"] == rec.SCHEMA and record["order"] == ["SH1", "SH2"] and record["unbuilt"] == []
    assert record["directionDigest"] == "d1" and record["graphsDigest"] == rec.graphs_digest(plain("미디엄 샷."))
    one = of(record)
    assert one["camera"]["size"] == "MS" and one["camera"]["angle"] == "eye"
    assert [(c["who"], c["screen"], c["depth"]) for c in one["start"]["cast"]] == [(MINA, "left", "mid"), (JUN, "right", "mid")]
    assert all(c["face"] == "seen" for c in one["start"]["cast"])
    assert [d["position"] for d in one["start"]["doors"]] == ["closed"]
    assert one["place"]["places"] == ["L_HALL"]
    assert one["from"]["camera.size"] == rec.STAGING and one["from"][f"start.cast.{MINA}.screen"] == rec.STAGING
    assert one["from"]["start.doors"] == rec.WALK
    assert kinds(record) == []


def test_the_words_moving_people_are_followed_and_recorded():
    record = rec.build(plain("화면 오른쪽에 미나가 서고, 왼쪽에 준호가 선다."), SAID)
    one = of(record)
    assert {c["who"]: c["screen"] for c in one["start"]["cast"]} == {MINA: "right", JUN: "left"}
    assert one["from"][f"start.cast.{MINA}.screen"] == rec.WORDS
    moved = [c for c in record["conflicts"] if c["kind"] == "position"]
    assert {c["who"] for c in moved} == {MINA, JUN}
    assert all(c["outcome"] == rec.FOLLOWED and c["change"] == "moved" for c in moved)
    assert record["counts"][rec.FOLLOWED] == 2


def test_without_the_agreement_the_record_is_the_scene_as_staged():
    record = rec.build(plain("화면 오른쪽에 미나가 서고, 왼쪽에 준호가 선다."), SAID, agree=False)
    assert {c["who"]: c["screen"] for c in of(record)["start"]["cast"]} == {MINA: "left", JUN: "right"}
    assert kinds(record, rec.FOLLOWED) == [] and kinds(record, rec.PERSON) == []
    assert record["readers"] == {"firstFrame": True, "agree": False, "stands": True, "requestFixes": False,
                                 "handsOff": False, "asDrawn": False}


def test_a_size_the_words_say_and_staging_does_not_is_both_sent():
    record = rec.build(plain("미나의 얼굴을 꽉 채운 클로즈업."), SAID)
    sizes = [c for c in record["conflicts"] if c["kind"] == "framing_size"]
    assert len(sizes) == 1 and sizes[0]["outcome"] == rec.BOTH
    assert sizes[0]["staging"] == "MS" and sizes[0]["words"] == "close-up" and sizes[0]["steps"] == -2
    assert of(record)["camera"]["size"] == "MS"  # the record holds staging's value; the difference is listed


def test_the_same_size_in_words_is_no_difference():
    assert [c for c in rec.build(plain("미디엄 샷으로 두 사람을 잡는다."), SAID)["conflicts"] if c["kind"] == "framing_size"] == []


def test_a_side_the_agreement_leaves_is_both_sent():
    # "in the middle" beside somebody whose side is not said: the agreement keeps staging's sides, both still reach the prompts
    record = rec.build(plain("화면 중앙에 미나가 선다."), SAID)
    assert {c["who"]: c["screen"] for c in of(record)["start"]["cast"]} == {MINA: "left", JUN: "right"}
    left = [c for c in record["conflicts"] if c["kind"] == "position"]
    assert left == [{"shotId": "SH1", "kind": "position", "outcome": rec.BOTH, "who": MINA, "staging": "left",
                     "words": "center"}]


def test_acting_and_lines_come_from_staging():
    performances = [{"entity_id": MINA, "role": "speaker", "intent": "ask him to leave", "start_nuance": "calm",
                     "end_nuance": "anger", "intensity": 3, "gaze": JUN, "reacts_to": None,
                     "line": {"addressee": JUN, "loudness": "loud", "pace": "fast", "conceal": None}},
                    {"entity_id": JUN, "role": "listener", "intent": "listen", "start_nuance": "calm",
                     "end_nuance": None, "nuance": "hurt", "intensity": 2, "gaze": MINA, "line": None}]
    one = of(rec.build(document(
        [told("SH1", entry="미나가 준호에게 말한다."), told("SH2", entry="문이 닫혀 있다.")], performances=performances), SAID))
    assert [(a["who"], a["from"], a["to"], a["strength"]) for a in one["acting"]] == [(MINA, "calm", "anger", 3),
                                                                                       (JUN, "calm", "hurt", 2)]
    assert one["lines"] == [{"speaker": MINA, "to": JUN, "loudness": "loud", "pace": "fast", "conceal": None}]


# --- what has no record ------------------------------------------------------------------------------------------------


def test_a_shot_without_words_or_scene_is_listed_unbuilt():
    doc = document([told("SH1", entry="미나가 서 있다."), told("SH2"), told("SH9", entry="아무도 없다.")])
    record = rec.build(doc, SAID)
    assert record["order"] == ["SH1"]
    assert record["unbuilt"] == [{"shotId": "SH2", "reason": rec.NO_WORDS}, {"shotId": "SH9", "reason": rec.NO_SCENE}]
    assert record["counts"]["shots"] == 1 and record["counts"]["unbuilt"] == 2


def test_without_the_readers_every_shot_is_unreadable(monkeypatch):
    doc = plain("미디엄 샷.")
    monkeypatch.setattr(sg, "_V2_READERS", {})
    record = rec.build(doc, SAID, agree=False, stands=False)
    assert record["order"] == [] and {u["reason"] for u in record["unbuilt"]} == {rec.UNREADABLE}


def test_a_direction_whose_staging_is_not_its_own_or_has_no_shots_has_no_record():
    assert rec.build(None) is None
    doc = plain("미디엄 샷.")
    assert rec.build({**doc, "sceneGraphDigest": "old"}, SAID) is None  # staged for another Direction
    assert rec.build({**doc, "sceneGraphs": {}}, SAID) is None
    assert rec.build({**doc, "direction": {"shots": []}}, SAID) is None


# --- kept as it is stored ------------------------------------------------------------------------------------------------


def test_the_record_is_stable_and_storable():
    doc = plain("화면 오른쪽에 미나가 서고, 왼쪽에 준호가 선다.")
    a, b = rec.build(doc, SAID), rec.build(doc, SAID)
    assert a["digest"] == b["digest"] and a == b

    def no_nested_lists(x):  # Firestore keeps no list directly inside a list
        if isinstance(x, list):
            return all(not isinstance(i, list) and no_nested_lists(i) for i in x)
        return all(no_nested_lists(v) for v in x.values()) if isinstance(x, dict) else True

    assert no_nested_lists(a)
    json.dumps(a, allow_nan=False)
    assert "entry_state" not in json.dumps(a)  # the Korean words stay in direction.shots


def test_the_stored_direction_is_not_changed():
    doc = plain("화면 오른쪽에 미나가 서고, 왼쪽에 준호가 선다.")
    before = json.dumps(doc, sort_keys=True)
    rec.build(doc, SAID)
    assert json.dumps(doc, sort_keys=True) == before


def test_a_record_is_current_only_for_the_words_and_scenes_it_was_built_from():
    doc = plain("미디엄 샷.")
    record = rec.build(doc, SAID)
    assert rec.current(record, doc)
    assert not rec.current(record, {**doc, "directionDigest": "d2"})
    restaged = {**doc, "sceneGraphs": {"S1": {**doc["sceneGraphs"]["S1"], "repaired": True}}}  # same Direction, staged again
    assert not rec.current(record, restaged)
    assert not rec.current(None, doc) and not rec.current({**record, "schema": "x"}, doc)


# --- the service: shadow, fail-open --------------------------------------------------------------------------------------


def settings(on=True):
    return SimpleNamespace(rc4_shot_record_enabled=on, rc3_keyframe_fixes_enabled=True, rc4_shot_agreement_enabled=True,
                           rc3_place_plan_enabled=True)


class Runs:
    def __init__(self, doc, fail=False):
        self.doc, self.fail, self.reads, self.writes = doc, fail, 0, []

    async def get_direction(self, *_):
        self.reads += 1
        if self.fail:
            raise RuntimeError("down")
        return self.doc

    async def get_run(self, *_):
        return {"storyPack": {}}

    async def transact_direction(self, _p, _r, _d, decide):
        out = decide(self.doc)
        if out is not None:
            self.writes.append(out)
        return out


@pytest.mark.asyncio
async def test_off_nothing_is_read_or_stored(monkeypatch):
    monkeypatch.setattr(service, "get_settings", lambda: settings(False))
    runs, stored = Runs(plain("미디엄 샷.")), []

    async def update(fields):
        stored.append(fields)

    await service.after_direction(runs, "p", "r", "d", update)
    await service.before_approval(runs, "p", "r", "d", runs.doc, {})
    assert runs.reads == 0 and stored == [] and runs.writes == []


@pytest.mark.asyncio
async def test_on_the_record_is_stored_once_the_direction_is_written(monkeypatch):
    monkeypatch.setattr(service, "get_settings", lambda: settings(True))
    runs, stored = Runs(plain("미디엄 샷.")), []

    async def update(fields):
        stored.append(fields)

    await service.after_direction(runs, "p", "r", "d", update)
    assert len(stored) == 1 and stored[0][rec.FIELD]["schema"] == rec.SCHEMA


@pytest.mark.asyncio
async def test_a_failure_never_fails_the_direction_or_its_approval(monkeypatch, caplog):
    monkeypatch.setattr(service, "get_settings", lambda: settings(True))
    runs = Runs(plain("미디엄 샷."), fail=True)

    async def update(_fields):
        raise AssertionError("nothing is stored")

    await service.after_direction(runs, "p", "r", "d", update)
    monkeypatch.setattr(service, "build_for", lambda *_: (_ for _ in ()).throw(RuntimeError("bad")))
    await service.before_approval(runs, "p", "r", "d", plain("미디엄 샷."), {})
    assert "shot record" in caplog.text


@pytest.mark.asyncio
async def test_the_approval_builds_it_again_only_when_the_direction_changed(monkeypatch):
    monkeypatch.setattr(service, "get_settings", lambda: settings(True))
    doc = plain("미디엄 샷.")
    runs = Runs({**doc, rec.FIELD: rec.build(doc, {})})
    await service.before_approval(runs, "p", "r", "d", runs.doc, {})
    assert runs.writes == []  # current: nothing to do
    changed = {**runs.doc, "directionDigest": "d2", "sceneGraphDigest": "d2"}
    runs.doc = changed
    await service.before_approval(runs, "p", "r", "d", changed, {})
    assert len(runs.writes) == 1 and runs.writes[0][rec.FIELD]["directionDigest"] == "d2"


@pytest.mark.asyncio
async def test_the_approval_leaves_a_direction_changed_again_meanwhile(monkeypatch):
    monkeypatch.setattr(service, "get_settings", lambda: settings(True))
    doc = plain("미디엄 샷.")
    runs = Runs({**doc, "directionDigest": "d3", "sceneGraphDigest": "d3"})  # what the transaction meets
    await service.before_approval(runs, "p", "r", "d", {**doc, "directionDigest": "d2", "sceneGraphDigest": "d2"}, {})
    assert runs.writes == []


def test_the_service_builds_as_the_readers_are_switched():
    doc = plain("화면 오른쪽에 미나가 서고, 왼쪽에 준호가 선다.")
    on = service.build_for(doc, {"storyPack": {}}, settings(True))
    off = service.build_for(doc, {"storyPack": {}}, SimpleNamespace(**{**vars(settings(True)), "rc4_shot_agreement_enabled": False}))
    assert on["readers"]["agree"] is True and off["readers"]["agree"] is False
    assert kinds(off, rec.FOLLOWED) == []


def test_the_direction_worker_and_the_approval_route_build_it():
    """Wiring: the worker stores it right after the agreement's check; the approval refreshes it outside any refusal."""
    from pathlib import Path

    from app.api.routes import rc3_approvals
    from app.workers.handlers import rc3_direction_generation as handler

    worker = Path(handler.__file__).read_text(encoding="utf-8")
    agree = worker.index("rc4_shot_agreement_service.after_direction(")
    assert worker.index("rc4_shot_record_service.after_direction(runs, project_id, run_id, job_id, update_direction)") > agree
    route = Path(rc3_approvals.__file__).read_text(encoding="utf-8")
    call = route.index("await rc4_shot_record.before_approval(")
    assert route.rindex("try:", 0, call) < route.rindex("except Exception", 0, call)  # not inside a try that refuses



# --- review fixes (independent review of 7875324d6) -----------------------------------------------------------------------


DOOR_INPUTS = {"people": [{"entityId": MINA, "zone": "z_door"}, {"entityId": JUN, "zone": "ext_z_door"}],
               "doors": {"obj_door": "open"},
               "doorZones": {"obj_door": {"between": ["z_door", "ext_z_door"], "labels": ["inside the front door", "corridor outside"]}}}


@pytest.fixture
def walk_camera(monkeypatch):
    """The words' stand is read through the world model's door zones; the walk stands the camera inside unless a stand
    is declared (the fixture's scene has no room geometry of its own)."""
    monkeypatch.setattr(wm, "shot_inputs", lambda doc, shot_id: DOOR_INPUTS)
    real = rc3_handoff_carry.facts_for_shot

    def facts(doc, shot_id, **kw):
        out = real(doc, shot_id, **kw)
        zone = ((doc.get(rc3_camera_side.STANDS) or {}).get(shot_id) or {}).get("stand") or "z_door"
        zone = (sg.viewpoint_stands(doc) or {}).get(shot_id, zone)
        return {**out, "camera": {"zone": zone, "opening": "obj_door", "line": f"Camera: in {zone}."}} if out else out

    monkeypatch.setattr(rc3_handoff_carry, "facts_for_shot", facts)


def door_shot(camera_words, **extra):
    return document([told("SH1", entry="문이 열려 있고 미나와 준호가 마주 서 있다.", composition="투샷.",
                          camera_movement=camera_words), told("SH2", entry="문이 열려 있다.")], door="open", **extra)


def test_a_camera_the_words_stand_on_the_other_side_is_followed_and_listed(walk_camera):
    record = rec.build(door_shot("복도 쪽 눈높이에 카메라를 고정한다."), SAID)
    one = of(record)
    assert one["camera"]["stand"] == "ext_z_door" and one["camera"]["door_side"] == rc3_camera_side.OUT
    assert one["from"]["camera.stand"] == rec.WORDS and one["from"]["camera.door_side"] == rec.WORDS
    assert [c for c in record["conflicts"] if c["kind"] == "camera_stand"] == [
        {"shotId": "SH1", "kind": "camera_stand", "outcome": rec.FOLLOWED, "walk": "z_door", "words": "ext_z_door",
         "side": rc3_camera_side.OUT}]


def test_a_camera_the_words_stand_where_the_walk_does_is_no_difference(walk_camera):
    record = rec.build(door_shot("현관 안쪽에서 문밖을 바라보도록 카메라를 고정한다."), SAID)
    assert of(record)["camera"]["stand"] == "z_door" and of(record)["from"]["camera.stand"] == rec.WORDS
    assert [c for c in record["conflicts"] if c["kind"] == "camera_stand"] == []


def test_the_owners_stand_wins_and_is_never_a_difference(walk_camera):
    doc = {**door_shot("복도 쪽 눈높이에 카메라를 고정한다."), "viewpoints": {"SH1": {"stand": "z_door"}}}
    record = rec.build(doc, SAID)
    assert of(record)["camera"]["stand"] == "z_door" and of(record)["from"]["camera.stand"] == rec.OWNER
    assert [c for c in record["conflicts"] if c["kind"] == "camera_stand"] == []


def test_a_walk_without_a_camera_claims_no_source_for_it():
    one = of(rec.build(plain("미디엄 샷."), SAID))
    assert one["camera"]["stand"] is None and "camera.stand" not in one["from"]


def test_a_door_the_words_open_is_followed_and_its_source_is_the_words():
    doc = document([told("SH1", entry="문이 활짝 열려 있고 미나가 서 있다.", composition="미나."), told("SH2", entry="문이 열려 있다.")],
                   events=[ev("open", MINA, target="obj_door", to="open")])
    record = rec.build(doc, SAID)
    assert [d["position"] for d in of(record)["start"]["doors"]] == ["open"]
    assert of(record)["from"]["start.doors"] == rec.WORDS
    assert ("SH1", "door_at_start", rec.FOLLOWED) in kinds(record)


def test_what_the_agreement_cannot_settle_needs_a_person():
    doc = document([told("SH1", entry="미나와 준호가 마주 서 있다.", composition="투샷.", acting=[(MINA, "."), (JUN, ".")]),
                    told("SH2", entry="문이 닫혀 있다.")], in_frame=BOTH[:1], jun_present=False)
    record = rec.build(doc, SAID)
    assert ("SH1", "person_not_there", rec.PERSON) in kinds(record)
    assert record["counts"][rec.PERSON] >= 1


def test_a_face_the_words_hide_is_hidden_in_the_record():
    doc = document([told("SH1", entry="준호의 얼굴은 강한 역광에 가려진 채 미나를 바라본다.", composition="투샷."),
                    told("SH2", entry="문이 닫혀 있다.")])
    one = of(rec.build(doc, SAID))
    faces = {c["who"]: c["face"] for c in one["start"]["cast"]}
    assert faces[JUN] == "hidden" and faces[MINA] == "seen" and one["from"][f"start.cast.{JUN}.face"] == rec.WORDS


def test_the_place_says_where_each_part_came_from():
    one = of(rec.build(plain("미디엄 샷."), SAID))
    assert {k: v for k, v in one["from"].items() if k.startswith("place")} == {
        "place.places": rec.WORDS, "place.shown": rec.WALK, "place.look": rec.STAGING}


def test_s2a_wording_is_applied_as_the_storyboard_applies_it_and_said():
    doc = plain("미디엄 샷.")
    on = rec.build(doc, SAID, request_fixes=True, hands_off=True)
    assert on["readers"]["requestFixes"] is True and on["readers"]["handsOff"] is True
    assert rec.build(doc, SAID, hands_off=True)["readers"]["handsOff"] is False  # hands-off acts only with the fixes


@pytest.mark.parametrize("odd", [float("nan"), datetime.datetime(2026, 12, 21, tzinfo=datetime.UTC), {"a", "b"}])
def test_odd_stored_values_never_raise_and_change_the_digest(odd):
    doc = plain("미디엄 샷.")
    record = rec.build(doc, SAID)
    later = {**doc, "sceneGraphs": {"S1": {**doc["sceneGraphs"]["S1"], "reviewedAt": odd}}}
    assert rec.graphs_digest(later) != rec.graphs_digest(doc) and not rec.current(record, later)


@pytest.mark.asyncio
@pytest.mark.parametrize("odd", [float("nan"), datetime.datetime(2026, 12, 21, tzinfo=datetime.UTC)])
async def test_a_stored_record_beside_odd_values_never_fails_the_approval(monkeypatch, odd):
    monkeypatch.setattr(service, "get_settings", lambda: settings(True))
    doc = plain("미디엄 샷.")
    stored = {**doc, rec.FIELD: rec.build(doc, {}), "sceneGraphs": {"S1": {**doc["sceneGraphs"]["S1"], "at": odd}}}
    runs = Runs(stored)
    await service.before_approval(runs, "p", "r", "d", stored, {})  # never raises; the stale record is built again
    assert len(runs.writes) == 1


@pytest.mark.asyncio
async def test_settings_that_cannot_be_read_never_fail_either(monkeypatch):
    def broken():
        raise RuntimeError("settings")

    monkeypatch.setattr(service, "get_settings", broken)
    await service.before_approval(Runs({}), "p", "r", "d", {"x": 1}, {})
    await service.after_direction(Runs({}), "p", "r", "d", None)


# --- mutation follow-up (service campaign on 7875324d6) ------------------------------------------------------------------


def test_the_service_passes_the_runs_names_and_every_readers_switch(monkeypatch):
    seen = {}
    monkeypatch.setattr(service.rc3_script, "entity_names", lambda pack: {"from": pack})
    monkeypatch.setattr(rec, "build", lambda doc, names, **kw: seen.update(names=names, **kw) or {"ok": 1})
    all_on = SimpleNamespace(**{**vars(settings(True)), "rc3_step5_request_fixes_enabled": True,
                                "rc3_step45_consistency_enabled": True, "rc3_handoff_carry_enabled": True,
                                "rc3_scene_graph_enabled": True, "rc3_door_hands_off_enabled": True})
    assert service.build_for({}, {"storyPack": {"cast": "x"}}, all_on) == {"ok": 1}
    assert seen == {"names": {"from": {"cast": "x"}}, "first_frame": True, "agree": True, "stands": True,
                    "request_fixes": True, "hands_off": True}
    service.build_for({}, None, settings(True))
    assert seen["names"] == {"from": {}} and seen["request_fixes"] is False and seen["hands_off"] is False


@pytest.mark.asyncio
async def test_no_record_means_nothing_is_written(monkeypatch):
    monkeypatch.setattr(service, "get_settings", lambda: settings(True))
    monkeypatch.setattr(service, "build_for", lambda *_: None)
    runs, stored = Runs(plain("미디엄 샷.")), []

    async def update(fields):
        stored.append(fields)

    await service.after_direction(runs, "p", "r", "d", update)
    await service.before_approval(runs, "p", "r", "d", runs.doc, {})
    assert stored == [] and runs.writes == []


@pytest.mark.asyncio
async def test_each_failure_is_logged_as_its_own(monkeypatch, caplog):
    monkeypatch.setattr(service, "get_settings", lambda: settings(True))
    monkeypatch.setattr(service, "build_for", lambda *_: (_ for _ in ()).throw(RuntimeError("bad")))
    with caplog.at_level("WARNING", logger=service.__name__):
        await service.after_direction(Runs(plain("미디엄 샷.")), "p", "r", "d1", None)
    assert "direction d1: the shot record could not be built" in caplog.text and "RuntimeError" in caplog.text
    caplog.clear()
    with caplog.at_level("WARNING", logger=service.__name__):
        await service.before_approval(Runs({}), "p", "r", "d2", plain("미디엄 샷."), {})
    assert "direction d2: the shot record could not be refreshed" in caplog.text and "RuntimeError" in caplog.text


# --- mutation follow-up (core campaign on 7875324d6): the whole record of one shot, and each branch --------------------


RICH_ACTING = [{"entity_id": MINA, "role": "speaker", "intent": "warn", "start_nuance": "tense", "end_nuance": "relieved",
                "intensity": 2, "gaze": JUN, "reacts_to": None,
                "line": {"addressee": JUN, "loudness": "quiet", "pace": "slow", "conceal": True}},
               "not a performance",
               {"entity_id": JUN, "role": "listener", "nuance": "calm", "line": "no"}]


def rich():
    doc = document([told("SH1", entry="미나와 준호가 마주 서 있다.", composition="미디엄 샷.", assets=("BG:L_HALL", MINA),
                         primary_beat_ids=["B1", "B2"]), told("SH2", entry="문이 닫혀 있다.")], performances=RICH_ACTING)
    doc["sceneGraphs"]["S1"]["graph"]["scene"]["look"] = {"time_of_day": "night", "light": "lamp"}
    doc["reading"] = {"shots": ["x", {"shot_id": "SH2"},
                                {"shot_id": "SH1", "take": {"path": "two_shot", "faces_seen": [MINA]}}]}
    return doc


CLOSED = [{"door": "door", "position": "closed", "held_by": None}]


def test_the_whole_record_of_one_shot():
    record = rec.build(rich(), SAID)
    assert of(record) == {
        "shot_id": "SH1", "scene_id": "S1", "beat_ids": ["B1", "B2"], "assets": ["BG:L_HALL", MINA],
        "place": {"places": ["L_HALL"], "shown": ["ext_z_door", "z_door"], "roomless": False, "time": "night", "light": "lamp"},
        "camera": {"size": "MS", "angle": "eye", "move": None, "toward": "C_HOST_PRESENT", "detail": False, "stand": None,
                   "door": None, "door_side": None, "line": None},
        "start": {"cast": [
            {"who": MINA, "name": "Mina", "screen": "left", "depth": "mid", "where": "outside the door", "pose": "standing",
             "facing": None, "holding": [], "face": "seen"},
            {"who": JUN, "name": "Jun", "screen": "right", "depth": "mid", "where": "outside the front door",
             "pose": "standing", "facing": None, "holding": [], "face": "seen"}],
            "partly": [], "not_in_frame": [], "objects": [], "doors": CLOSED},
        "action": [], "end": {"doors": CLOSED},
        "acting": [{"who": MINA, "role": "speaker", "intent": "warn", "from": "tense", "to": "relieved", "strength": 2,
                    "gaze": JUN, "reacts_to": None},
                   {"who": JUN, "role": "listener", "intent": None, "from": None, "to": "calm", "strength": None,
                    "gaze": None, "reacts_to": None}],
        "lines": [{"speaker": MINA, "to": JUN, "loudness": "quiet", "pace": "slow", "conceal": True}],
        "transition_in": "cut_in",
        "take": {"path": "two_shot", "faces_seen": [MINA]},
        "from": {"camera.size": rec.STAGING, "camera.angle": rec.STAGING, "camera.move": rec.STAGING,
                 "camera.toward": rec.STAGING, "camera.detail": rec.STAGING, f"start.cast.{MINA}.screen": rec.STAGING,
                 f"start.cast.{JUN}.screen": rec.STAGING, "start.doors": rec.WALK, "start.objects": rec.WALK,
                 "action": rec.WALK, "end": rec.WALK, "acting": rec.STAGING, "lines": rec.STAGING,
                 "place.places": rec.WORDS, "place.shown": rec.WALK, "place.look": rec.STAGING}}
    assert of(record, "SH2")["take"] == {"path": None, "faces_seen": []}
    assert of(rec.build(plain("미디엄 샷."), SAID))["take"] is None  # no reading
    assert record["counts"] == {"shots": 2, "unbuilt": 0} and record["conflicts"] == []
    assert record["digest"] == rec._digest(record["shots"]) and record["digest"] != rec.build(plain("미디엄 샷."), SAID)["digest"]


def test_whoever_is_in_the_scene_but_out_of_frame_is_listed_with_where():
    doc = document([told("SH1", entry="미나가 서 있다.", composition="미나."), told("SH2", entry="문.")], in_frame=BOTH[:1])
    start = of(rec.build(doc, SAID, agree=False))["start"]
    assert [c["who"] for c in start["cast"]] == [MINA]
    assert start["not_in_frame"] == [{"who": JUN, "where": "outside the front door"}]


@pytest.mark.parametrize("words,steps,name", [("하이 앵글로 내려다본다.", 1, "high angle"), ("로우 앵글 미디엄 샷.", -1, "low angle")])
def test_an_angle_the_words_and_staging_both_send_is_named(words, steps, name):
    record = rec.build(plain(words), SAID)
    assert record["conflicts"] == [{"shotId": "SH1", "kind": "framing_angle", "outcome": rec.BOTH, "steps": steps,
                                    "staging": "eye", "words": name}]
    assert record["counts"] == {"shots": 2, "unbuilt": 0, rec.BOTH: 1}


@pytest.mark.parametrize("walked,reason", [(None, rec.NO_SCENE), ({}, rec.NO_SCENE),
                                           ({"unwalked": "loop", "sceneId": "S1"}, rec.UNWALKED)])
def test_a_shot_the_walk_does_not_reach_is_unbuilt_and_the_next_still_built(monkeypatch, walked, reason):
    real = rc3_handoff_carry.facts_for_shot
    monkeypatch.setattr(rc3_handoff_carry, "facts_for_shot",
                        lambda doc, shot_id, **kw: walked if shot_id == "SH1" else real(doc, shot_id, **kw))
    record = rec.build(plain("미디엄 샷."), SAID, agree=False)
    assert record["order"] == ["SH2"]
    assert record["unbuilt"] == [{"shotId": "SH1", "reason": reason, **({"detail": "loop"} if reason == rec.UNWALKED else {})}]


def test_only_shots_with_an_id_count():
    doc = plain("미디엄 샷.")
    doc["direction"]["shots"] = [{"scene_id": "S1"}, *doc["direction"]["shots"]]
    assert rec.build(doc, SAID)["order"] == ["SH1", "SH2"]


def test_the_digest_follows_the_value():
    assert rec._digest({"a": 1, "b": [1]}) == rec._digest({"b": [1], "a": 1}) != rec._digest({"a": 2, "b": [1]})
    assert rec.graphs_digest(None) == rec.graphs_digest({}) == rec._digest({})


# --- mutation follow-up, round 2: the stored words, and what the agreement changes -----------------------------------


def test_the_stored_vocabulary_is_fixed():
    """What is stored is read later by other code and by people: its words never drift."""
    assert (rec.SCHEMA, rec.FIELD) == ("rc4.shot_record.v1", "shotRecord")
    assert (rec.STAGING, rec.WORDS, rec.WALK, rec.OWNER) == ("staging", "direction", "walk", "owner")
    assert (rec.FOLLOWED, rec.BOTH, rec.PERSON) == ("followed_words", "both_sent", "needs_person")
    assert (rec.NO_WORDS, rec.NO_SCENE, rec.UNWALKED, rec.UNREADABLE) == ("no_words", "no_scene", "unwalked", "unreadable")
    assert rec._FOLLOWED_KIND == {"moved": "position", "put_in": "in_frame", "left_out": "in_frame",
                                  "door_open": "door_at_start", "on_a_detail": "camera_detail", "laid_down": "holding"}


def test_a_thing_the_words_lay_down_leaves_the_hand_and_says_so():
    from tests import test_rc4_shot_agreement as agreement

    record = rec.build(agreement.holding("미나가 자고 있다. 베개 옆에는 랜턴이 놓여 있다."), agreement.KO)
    one = of(record)
    assert one["start"]["cast"][0]["holding"] == [] and one["start"]["objects"] == [{"item": "a brass lantern", "where": "outside the door"}]
    assert one["from"][f"start.cast.{MINA}.holding"] == rec.WORDS and one["from"]["start.objects"] == rec.WORDS
    assert record["conflicts"] == [{"shotId": "SH1", "kind": "holding", "outcome": rec.FOLLOWED, "change": "laid_down",
                                    "item": "I_LAMP", "from": MINA}]


def test_a_close_up_on_a_detail_is_the_words():
    from tests import test_rc4_shot_agreement as agreement

    doc = agreement.closeup(entry="미나의 손이 문손잡이를 쥔다.", acting=[(MINA, "손가락에 힘을 준다.")])
    record = rec.build(doc, agreement.KO)
    assert of(record)["camera"]["detail"] is True and of(record)["from"]["camera.detail"] == rec.WORDS
    assert record["conflicts"] == [{"shotId": "SH1", "kind": "camera_detail", "outcome": rec.FOLLOWED, "change": "on_a_detail"}]


def test_a_back_seen_is_from_behind():
    doc = document([told("SH1", entry="복도 끝으로 멀어지는 준호의 뒷모습이 보인다.", composition="투샷."), told("SH2", entry="문.")])
    cast = of(rec.build(doc, SAID))["start"]["cast"]
    assert {c["who"]: c["face"] for c in cast}[JUN] == "from_behind"


def test_a_person_the_words_moved_is_not_listed_twice():
    record = rec.build(plain("화면 오른쪽에 미나가 서고, 왼쪽에 준호가 선다."), SAID)
    moved = [c for c in record["conflicts"] if c["kind"] == "position"]
    assert moved and all(c["outcome"] == rec.FOLLOWED for c in moved)
    assert {c["who"]: c["screen"] for c in of(record)["start"]["cast"]} == {MINA: "right", JUN: "left"}
    assert {k: v for k, v in of(record)["from"].items() if k.endswith(".screen")} == {
        f"start.cast.{MINA}.screen": rec.WORDS, f"start.cast.{JUN}.screen": rec.WORDS}
