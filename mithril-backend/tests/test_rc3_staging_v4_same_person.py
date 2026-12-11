"""PV12-F2 on the v4 staging chain and in the direction job.

``V4Staging.people`` (``rc3_step3_people.same_person``): each evaluation of a scene (first reply and verified repair) is
given the map, so a person's injury recorded under one state ID in S02 is evidence for the same injury staged under the
person's other ID in S03: no ``PHYSICAL_WITHOUT_EVIDENCE``, so no repair call. Each evaluated record carries the map as
``statePeople``. Without it (the default) the repair call is made with the violation, exactly as today.

The direction job makes the map from the package E-03 already built, only with ``rc3_step3_planning_enabled`` on the v4
path; with the planning switch off (records open, a package built) nothing reaches staging. Offline and $0: every
staging call is a fake; the chain, the calibration wrapper and the engine are real."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_continuity_calibration as cal
from app.core import rc3_scene_graph as sg
from app.core import rc3_staging
from app.core import rc3_state_review as rs
from app.workers.handlers import rc3_direction_generation as handler
from tests import rc4_e1_support as s
from tests import test_rc4_e04_planning_off_baseline as base
from tests.rc4_e1_support import VISITOR, char, ev, graph, shot
from tests.test_rc3_direction_handler import env  # noqa: F401 - env is a fixture

ROOMS = s.load("bible_rooms.json")
PLACE = "L_HOST_STUDIO_APARTMENT"
A, B = "C_HOST_SIGHTED", "C_HOST_BLIND"
PEOPLE = {A: "chr_host", B: "chr_host"}
BANDAGES = "white bandages over both eyes"
HURT = {"text": BANDAGES, "kind": "physical"}
VIOLATION = f"{B} is staged {BANDAGES!r} (physical) with no evidence"


def scene(scene_id, time_context, ref):
    return {"scene_id": scene_id, "location_ref": PLACE, "time_context": time_context,
            "beats": [{"beat_id": f"{scene_id}_B1", "kind": "action", "actor_refs": [A], "text": "x",
                       "source_refs": [ref]}]}


S02 = scene("S02", "아침", "P0010")
S03 = scene("S03", "그날 밤", "P0020")  # a time skip: release "positions", as PV-12's S03_AFTERMATH


def reply_s02():
    return graph("S02", [char(A, "z_door"), char(VISITOR, "z_door")],
                 [shot("S02_SH1", kind="scene_change"),
                  shot("S02_SH2", [ev("injure", A, target=A, detail=BANDAGES, refs=["P0010"])])])


def reply_s03():
    return graph("S03", [char(B, "z_door", conditions=[HURT]), char(A, None, present=False, conditions=[HURT]),
                         char(VISITOR, "z_door")], [shot("S03_SH1", kind="scene_change")])


class Calls:
    def __init__(self, replies):
        self.replies, self.made = replies, []

    async def __call__(self, payload, scene_id, attempt):
        self.made.append((scene_id, attempt, copy.deepcopy(payload.get("violations"))))
        return copy.deepcopy(self.replies[scene_id][min(attempt, len(self.replies[scene_id])) - 1])


async def stage(**v4):
    pairs = [(S02, reply_s02()), (S03, reply_s03())]
    direction = {"shots": [{**x, "scene_id": sc["scene_id"]} for sc, g in pairs for x in sg._scene(g)["shots"]]}
    calls = Calls({"S02": [reply_s02()], "S03": [reply_s03(), reply_s03()]})
    out = await rc3_staging.stage_scenes(
        script={"scenes": [S02, S03]}, direction=direction, assets=[], paragraphs=[], call_pass=calls, with_time=True,
        v4=rc3_staging.V4Staging(rooms=ROOMS, **v4))
    return out, calls


@pytest.fixture
def seen(monkeypatch):
    """The keywords of every evaluation the chain makes."""
    got = []
    real = cal.enforce

    def spy(evaluate, scene_input, inherited, **kw):
        got.append((scene_input["sceneId"], sorted(kw)))
        return real(evaluate, scene_input, inherited, **kw)

    monkeypatch.setattr(cal, "enforce", spy)
    return got


# --- off: exactly today -----------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_without_the_map_s03_is_repaired_for_the_injury_under_the_other_id(seen):
    out, calls = await stage()
    assert [m[:2] for m in calls.made] == [("S02", 1), ("S03", 1), ("S03", 2)]
    assert calls.made[2][2] == [{"level": "error", "code": "PHYSICAL_WITHOUT_EVIDENCE", "shot_id": None,
                                 "message": VIOLATION}]
    assert not any("statePeople" in r for r in out.values())
    assert all("people" not in kw for _, kw in seen)


@pytest.mark.asyncio
@pytest.mark.parametrize("people", [None, {}])
async def test_an_empty_map_is_no_map(seen, people):
    out, calls = await stage(people=people)
    today, _ = await stage()
    assert out == today and [m[:2] for m in calls.made] == [("S02", 1), ("S03", 1), ("S03", 2)]
    assert all("people" not in kw for _, kw in seen)


@pytest.mark.asyncio
async def test_ids_of_two_records_are_repaired_as_today(seen):
    out, calls = await stage(people={A: "chr_host", B: "chr_other"})
    assert [m[:2] for m in calls.made] == [("S02", 1), ("S03", 1), ("S03", 2)]
    assert calls.made[2][2][0]["code"] == "PHYSICAL_WITHOUT_EVIDENCE"


# --- on: one person ---------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_with_the_map_no_repair_call_is_made_and_the_scene_is_accepted(seen):
    out, calls = await stage(people=dict(PEOPLE))
    assert [m[:2] for m in calls.made] == [("S02", 1), ("S03", 1)]
    assert out["S03"]["violations"] == [] and out["S03"]["stateValidation"]["status"] == "accepted"
    assert out["S03"]["stateValidation"]["repairs"]["model"]["attempted"] is False
    assert [p["text"] for p in out["S03"]["stateValidation"]["effectiveExit"]["characters"][B]["conditions"]] == [BANDAGES]
    assert all("people" in kw for _, kw in seen)


@pytest.mark.asyncio
async def test_every_evaluated_record_carries_the_map_and_the_review_replay_reproduces_it():
    out, _ = await stage(people=dict(PEOPLE))
    assert out["S02"]["statePeople"] == out["S03"]["statePeople"] == PEOPLE
    chain = rs.state_chain({"scenes": [S02, S03]}, out)
    assert rs.self_check(out, chain, rs.script_beats({"scenes": [S02, S03]})) == []


# --- the direction job ------------------------------------------------------------------------------------------------


@pytest.fixture
def staged(monkeypatch):
    """The V4Staging each staging pass of the job was given."""
    got = []
    real = rc3_staging.stage_scenes

    async def spy(**kw):
        got.append(kw.get("v4"))
        return await real(**kw)

    monkeypatch.setattr(rc3_staging, "stage_scenes", spy)
    return got


def _second_id(monkeypatch):
    """The job's package, with a second script ID linked to 하윤's approved record (as a "same person" answer would)."""
    real = handler._step3_package

    async def two_ids(job, run_id, run):
        built = await real(job, run_id, run)
        if built is not None:
            built = copy.deepcopy(built)
            built["lookup"]["C_HAYUN_LATER"] = {**built["lookup"]["C_HAYUN"], "approved": False}
        return built

    monkeypatch.setattr(handler, "_step3_package", two_ids)


@pytest.mark.asyncio
async def test_the_job_passes_the_map_with_the_planning_switch_on(env, monkeypatch, staged):  # noqa: F811
    _second_id(monkeypatch)
    _, job = await base.direction_requests(env, monkeypatch, "v4_records_on", on=("rc3_step3_planning_enabled",))
    [v4] = staged
    key = v4.people["C_HAYUN"]
    assert v4.people == {"C_HAYUN": key, "C_HAYUN_LATER": key}


@pytest.mark.asyncio
async def test_the_job_passes_nothing_with_the_planning_switch_off_though_the_records_are_open(env, monkeypatch,  # noqa: F811
                                                                                                  staged):
    _second_id(monkeypatch)
    _, job = await base.direction_requests(env, monkeypatch, "v4_records_on")
    assert job.puts, "the package was built and stored"
    [v4] = staged
    assert getattr(v4, "people", None) is None


@pytest.mark.asyncio
async def test_the_job_passes_nothing_when_no_two_ids_share_a_record(env, monkeypatch, staged):  # noqa: F811
    _, job = await base.direction_requests(env, monkeypatch, "v4_records_on", on=("rc3_step3_planning_enabled",))
    [v4] = staged
    assert v4.people is None


@pytest.mark.asyncio
async def test_a_map_that_cannot_be_made_stages_as_today(env, monkeypatch, staged):  # noqa: F811
    _second_id(monkeypatch)

    def boom(package):
        raise RuntimeError("no map")

    monkeypatch.setattr(handler.rc3_step3_people, "same_person", boom)
    await base.direction_requests(env, monkeypatch, "v4_records_on", on=("rc3_step3_planning_enabled",))
    [v4] = staged
    assert v4.people is None


def test_v4_staging_has_no_map_by_default():
    assert rc3_staging.V4Staging().people is None


# --- F2R-7: a verified repair is evaluated with the map too ------------------------------------------------------------


def reply_s03_unmapped():
    """S03 as ``reply_s03``, plus one unrelated integrity finding a repair can fix: a move to a zone the room lacks."""
    bad = reply_s03()
    bad["scene"]["shots"][0]["events"].append(ev("move", VISITOR, to="z_nowhere", refs=["P0020"]))
    return bad


async def stage_with_repair(**v4):
    pairs = [(S02, reply_s02()), (S03, reply_s03_unmapped())]
    direction = {"shots": [{**x, "scene_id": sc["scene_id"]} for sc, g in pairs for x in sg._scene(g)["shots"]]}
    calls = Calls({"S02": [reply_s02()], "S03": [reply_s03_unmapped(), reply_s03()]})
    out = await rc3_staging.stage_scenes(
        script={"scenes": [S02, S03]}, direction=direction, assets=[], paragraphs=[], call_pass=calls, with_time=True,
        v4=rc3_staging.V4Staging(rooms=ROOMS, **v4))
    return out, calls


@pytest.mark.asyncio
async def test_with_the_map_a_repair_for_another_reason_is_evaluated_with_it_and_replays():
    out, calls = await stage_with_repair(people=dict(PEOPLE))
    assert [m[:2] for m in calls.made] == [("S02", 1), ("S03", 1), ("S03", 2)]
    assert {v["code"] for v in calls.made[2][2]} == {"ZONE_UNMAPPED"}  # the repair was for the unmapped move only
    s03 = out["S03"]
    assert s03["stateValidation"]["repairs"]["model"] == {"attempted": True, "accepted": True, "rejectedFor": None}
    assert not [v for v in s03["violations"] if v["code"] == "PHYSICAL_WITHOUT_EVIDENCE"]
    assert s03["stateValidation"]["status"] == "accepted"
    assert [p["text"] for p in s03["stateValidation"]["effectiveExit"]["characters"][B]["conditions"]] == [BANDAGES]
    chain = rs.state_chain({"scenes": [S02, S03]}, out)
    assert rs.self_check(out, chain, rs.script_beats({"scenes": [S02, S03]})) == []


@pytest.mark.asyncio
async def test_without_the_map_the_same_repair_leaves_the_injury_without_evidence():
    out, calls = await stage_with_repair()
    assert {v["code"] for v in calls.made[2][2]} == {"PHYSICAL_WITHOUT_EVIDENCE", "ZONE_UNMAPPED"}
