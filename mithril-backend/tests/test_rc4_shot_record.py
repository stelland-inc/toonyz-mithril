"""The shot record in shadow (prompt optimization Slice 1; ``app/core/rc4_shot_record.py``, ``app/services/rc4_shot_record.py``):
one structured record per shot, what each value came from, and where the Direction's words and staging differ. Invented
stories only, offline and $0.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2
from app.core import rc4_shot_record as rec
from app.services import rc4_shot_record as service
from tests.rc4_e1_support import char, graph, scene_input, shot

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


def document(shots, *, in_frame=BOTH, camera=None, door="closed", performances=None):
    """A Direction of one scene (two people, one door), stamped by the engine as a stored one is."""
    staged = [shot("SH1", [], in_frame=in_frame, camera=camera), shot("SH2", [], in_frame=in_frame)]
    if performances is not None:
        staged[0]["performances"] = performances
    g = graph("S1", [named(MINA, "z_door", "Mina"), named(JUN, "ext_z_door", "Jun")], staged,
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
    assert record["readers"] == {"firstFrame": True, "agree": False, "stands": True}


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
