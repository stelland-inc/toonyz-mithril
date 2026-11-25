"""RC4 SA-P4 N2-2b (owner decisions Q7-j, Q7-k, N2B-1 to N2B-3): the direction job stages with each scene's engine
facts and stores them as ``stateFacts``.

On the v4 path with carry-forward and the world state on (Q7-j: no new setting), ``_stage`` turns on
``V4Staging.ledger_facts``: each scene is evaluated with its own facts (N2-2a's ``scene_facts``, D9 exclusions kept),
the first evaluation and an accepted repair with the same object, and each record with a staged graph stores exactly
those facts, in the job's one final write, inside ``sceneGraphs`` and never in ``derivedInputs``. The self-check
replays each scene with its own stored facts, so the state chain is kept. A failed call stores none; a scene the engine
did not walk (``ENGINE_ERROR``, ``ROOM_UNAVAILABLE``) keeps the facts it was given. With either gate off nothing changes.

The whole job runs over the derived golden's synthetic series (its ledger gives the host a lasting ``injured`` and the
visitor a permanent ``blind``): 03 and every staging call are fakes; ``stage_scenes``, the engine, the readers and the
review module are real. Offline and $0."""

from __future__ import annotations

import asyncio
import copy
import dataclasses
import json
from types import SimpleNamespace
from typing import Any

import pytest

from app.core import rc3_continuity_calibration as cal
from app.core import rc3_scene_graph as sg
from app.core import rc3_staging
from app.core import rc3_state_review as rs
from app.workers.handlers import rc3_direction_generation as handler
from tests import rc4_e1_support as s
from tests import test_rc3_derived_golden as golden
from tests.rc4_e1_support import HOST, VISITOR
from tests.test_rc3_direction_handler import direction_reply
from tests.test_rc3_direction_v4 import _bad_s03
from tests.test_rc3_staging_v4_facts import WORLD, heal, reply, scene

ROOMS = s.load("bible_rooms.json")
SCENES = {x["scene_id"]: x for x in s.load("script_scenes.json")}
ON = golden.combos()["all-on"]  # carry-forward and the world state on, with every other derived gate
GATES = ("rc3_carry_forward_enabled", "rc3_world_state_enabled")
INJURED = f"ep1-{HOST}-condition-injured"
BLIND = f"ep1-{VISITOR}-condition-blind"


def canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def run_job(settings: dict[str, Any], *, graphs: dict[str, Any] | None = None, script: dict[str, Any] | None = None,
            replies: dict[str, list[Any]] | None = None, world: list[dict[str, Any]] | None = None,
            rooms_fail: bool = False, force_off: bool = False) -> SimpleNamespace:
    """One whole v4 direction job: its direction doc, every direction write in order, every evaluation (its phase, scene
    and the facts object it was given, and a copy) and the ``V4Staging`` it staged with. ``world`` replaces the W3
    world state read; ``force_off`` stages with ``ledger_facts`` off whatever the settings say (the code before
    N2-2b)."""
    graphs = graphs or {"S02_MEETING": s.ref_s02(), "S03_WARNING": s.ref_s03()}
    script = script or {"scenes": [SCENES[sid] for sid in graphs]}
    replies = replies or {sid: [g, g] for sid, g in graphs.items()}
    every = [a["asset_id"] for a in golden.ASSETS]
    direction = {"shots": [{**x, "scene_id": sid, "asset_ids": every} for sid in graphs
                           for x in sg._scene(graphs[sid])["shots"]]}
    out = SimpleNamespace(seen=[], v4=[])
    phase = ["staging"]
    with pytest.MonkeyPatch.context() as mp:
        runs = golden._Runs("plain", golden._run_doc(script, "plain"),
                            {"assets": copy.deepcopy(golden.ASSETS), "status": "running"})
        golden._patch(mp, settings, runs, "plain")
        for name in golden.V4_ON:
            mp.setattr(handler.settings, name, True)

        async def bible(project_id):
            return ({}, True) if rooms_fail else (copy.deepcopy(ROOMS), False)

        async def call_stage(recorder, **kwargs):
            if kwargs["stage"] == "rc3_direction":
                return direction_reply()
            scene_id, attempt = kwargs["file_name"][len("03s_staging_"):-len(".json")].rsplit("_a", 1)
            value = replies[scene_id][int(attempt) - 1]
            if isinstance(value, Exception):
                raise value
            return copy.deepcopy(value)

        real_enforce, real_check, real_stage = cal.enforce, rs.self_check, rc3_staging.stage_scenes

        def enforce(evaluate, scene_input, inherited, **kw):
            out.seen.append({"phase": phase[0], "scene": scene_input["sceneId"], "given": kw.get("facts"),
                             "facts": copy.deepcopy(kw.get("facts"))})
            return real_enforce(evaluate, scene_input, inherited, **kw)

        def self_check(*args, **kwargs):
            phase[0] = "self-check"
            try:
                return real_check(*args, **kwargs)
            finally:
                phase[0] = "after"

        async def stage_scenes(**kwargs):
            out.v4.append(kwargs.get("v4"))
            if force_off and kwargs.get("v4") is not None:
                kwargs = {**kwargs, "v4": dataclasses.replace(kwargs["v4"], ledger_facts=False)}
            return await real_stage(**kwargs)

        mp.setattr(handler, "_bible_room_read", bible)
        mp.setattr(handler, "call_stage", call_stage)
        mp.setattr(handler.rc3_direction, "link_asset_ids", lambda *a, **k: copy.deepcopy(direction))
        mp.setattr(handler.rc3_direction, "run_check_direction", lambda *a, **k: [])
        mp.setattr(handler.rc3_direction, "direction_payload", lambda run: {})
        mp.setattr(cal, "enforce", enforce)
        mp.setattr(rs, "self_check", self_check)
        mp.setattr(handler.rc3_staging, "stage_scenes", stage_scenes)
        if world is not None:
            async def world_state(project_id):
                return copy.deepcopy(world)

            mp.setattr(handler, "_world_state", world_state)
        out.result = asyncio.run(handler.process_rc3_direction("dir-1"))
        out.doc, out.writes, out.script = copy.deepcopy(runs.doc), copy.deepcopy(runs.writes), script
    return out


def staged(job: SimpleNamespace, scene_id: str, phase: str = "staging") -> list[dict[str, Any]]:
    return [e for e in job.seen if e["scene"] == scene_id and e["phase"] == phase]


def records(job: SimpleNamespace) -> dict[str, Any]:
    return job.doc["sceneGraphs"]


# --- the gate (Q7-j: no new setting) ----------------------------------------------------------------------------------


@pytest.mark.parametrize("carry_forward", [True, False])
@pytest.mark.parametrize("world_state", [True, False])
def test_ledger_facts_are_on_exactly_with_carry_forward_and_the_world_state_on_the_v4_path(carry_forward, world_state):
    job = run_job({**ON, "rc3_carry_forward_enabled": carry_forward, "rc3_world_state_enabled": world_state})
    [v4] = job.v4
    assert v4.ledger_facts is (carry_forward and world_state) and v4.facts is None
    carried = [sid for sid, r in records(job).items() if rs.FACTS_KEY in r]
    assert carried == (sorted(records(job)) if carry_forward and world_state else [])


# --- the snapshot: exactly the engine's input, in the one final write (Q7-k) ---------------------------------------------


def test_each_record_stores_exactly_the_facts_its_first_evaluation_and_its_accepted_repair_were_given():
    job = run_job(ON, replies={"S02_MEETING": [s.ref_s02()], "S03_WARNING": [_bad_s03(), s.ref_s03()]})
    assert job.doc["sceneGraphs"]["S03_WARNING"]["stateValidation"]["repairs"]["model"]["accepted"] is True
    for sid, record in records(job).items():
        evaluations = staged(job, sid)
        assert len(evaluations) == (2 if sid == "S03_WARNING" else 1)
        assert all(e["given"] is evaluations[0]["given"] for e in evaluations)  # one object for both evaluations
        assert all(canon(e["facts"]) == canon(record[rs.FACTS_KEY]) for e in evaluations)
    assert {cid: [f["id"] for f in items] for cid, items in records(job)["S03_WARNING"][rs.FACTS_KEY].items()} == {
        HOST: [INJURED], VISITOR: [BLIND]}
    assert records(job)["S03_WARNING"][rs.FACTS_KEY][VISITOR][0]["kind"] == "permanent"
    assert records(job)["S03_WARNING"][rs.FACTS_KEY][HOST][0]["kind"] == "physical"


def test_the_snapshots_reach_only_the_one_final_write_inside_scene_graphs_never_derived_inputs():
    job = run_job(ON)
    carrying = [n for n, w in enumerate(job.writes) if "sceneGraphs" in w]
    assert carrying == [len(job.writes) - 1]  # the job's single final write, and nothing before it
    assert not any(rs.FACTS_KEY in canon(w) for w in job.writes[:-1])
    final = job.writes[-1]
    assert {sid: r[rs.FACTS_KEY] for sid, r in final["sceneGraphs"].items()} == {
        sid: staged(job, sid)[0]["facts"] for sid in final["sceneGraphs"]}
    assert final["status"] == job.doc["status"] and final["stateChain"] is not None
    assert rs.FACTS_KEY not in canon(job.doc["derivedInputs"])
    assert rs.FACTS_KEY not in job.doc  # per scene only: no top-level copy


def test_the_state_chain_is_kept_and_the_self_check_replays_each_scene_with_its_stored_facts():
    job = run_job(ON)
    assert job.doc["stateChain"] is not None
    for sid, record in records(job).items():
        [replayed] = staged(job, sid, "self-check")
        assert canon(replayed["facts"]) == canon(record[rs.FACTS_KEY])
    stored = json.loads(json.dumps(job.doc, default=str))  # as Firestore hands it back
    beats = rs.script_beats(job.script)
    assert rs.self_check(stored["sceneGraphs"], stored["stateChain"], beats) == []
    # C-3: the facts changed the state, so the records reproduce only with them.
    stripped = {sid: {k: v for k, v in r.items() if k != rs.FACTS_KEY} for sid, r in stored["sceneGraphs"].items()}
    assert rs.self_check(stripped, stored["stateChain"], beats) == ["S02_MEETING", "S03_WARNING"]


def test_d9_a_fact_a_scene_heals_is_left_out_of_the_next_scene_s_snapshot_and_its_replay():
    graphs = {"S01": reply("S01", heal(HOST, "left arm cut")), "S02": reply("S02")}
    job = run_job(ON, graphs=graphs, script={"scenes": [scene("S01"), scene("S02")]}, world=WORLD)
    host = {sid: [f["id"] for f in r[rs.FACTS_KEY].get(HOST, [])] for sid, r in records(job).items()}
    assert "arm" in host["S01"] and "arm" not in host["S02"] and set(host["S02"]) == set(host["S01"]) - {"arm"}
    assert job.doc["stateChain"] is not None
    for sid in graphs:
        assert canon(staged(job, sid)[0]["facts"]) == canon(records(job)[sid][rs.FACTS_KEY])
        assert canon(staged(job, sid, "self-check")[0]["facts"]) == canon(records(job)[sid][rs.FACTS_KEY])


# --- failed and unwalked scenes ---------------------------------------------------------------------------------------


def test_a_failed_call_stores_no_snapshot_and_the_chain_is_kept():
    job = run_job(ON, replies={"S02_MEETING": [s.ref_s02()], "S03_WARNING": [RuntimeError("boom")]})
    failed = records(job)["S03_WARNING"]
    assert failed["graph"] is None and rs.FACTS_KEY not in failed and staged(job, "S03_WARNING") == []
    assert rs.FACTS_KEY in records(job)["S02_MEETING"]
    assert "STAGING_FAILED:S03_WARNING" in job.doc["checkErrors"] and job.doc["stateChain"] is not None
    assert sorted(rs.facts_of(records(job))) == ["S02_MEETING"]


def test_a_scene_the_engine_could_not_walk_keeps_the_facts_it_was_given():
    broken = s.ref_s03()
    broken["scene"]["entry"]["characters"] = "x"
    job = run_job(ON, replies={"S02_MEETING": [s.ref_s02()], "S03_WARNING": [broken, broken]})
    record = records(job)["S03_WARNING"]
    assert "STATE_REVIEW:S03_WARNING:ENGINE_ERROR" in job.doc["checkErrors"]
    assert canon(record[rs.FACTS_KEY]) == canon(staged(job, "S03_WARNING")[0]["facts"]) and record[rs.FACTS_KEY]
    assert job.doc["stateChain"] is not None and set(rs.facts_of(records(job))) == {"S02_MEETING", "S03_WARNING"}


def test_scenes_whose_room_could_not_be_read_keep_the_facts_they_were_given():
    job = run_job(ON, rooms_fail=True)
    assert {c for c in job.doc["checkErrors"] if c.startswith("STATE_UNVERIFIED:")} == {
        "STATE_UNVERIFIED:S02_MEETING", "STATE_UNVERIFIED:S03_WARNING"}
    for sid, record in records(job).items():
        assert record["graph"] and canon(record[rs.FACTS_KEY]) == canon(staged(job, sid)[0]["facts"])
    assert job.doc["stateChain"] is not None


# --- gate off: nothing changes ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("gate", GATES)
def test_with_either_gate_off_the_job_is_byte_identical_to_staging_without_ledger_facts(gate):
    off = {**ON, gate: False}
    job, before = run_job(off), run_job(off, force_off=True)
    assert not any(rs.FACTS_KEY in r for r in records(job).values())
    assert all(e["given"] is None for e in job.seen)
    assert canon(golden._baseline_doc(job.doc)) == canon(golden._baseline_doc(before.doc))
    assert canon(job.result) == canon(before.result)


def test_with_the_gates_on_the_job_differs_from_staging_without_ledger_facts_only_by_the_facts():
    job, before = run_job(ON), run_job(ON, force_off=True)
    assert all(rs.FACTS_KEY not in r for r in records(before).values())
    assert job.doc["stateChain"] is not None and before.doc["stateChain"] is not None
    exits = {sid: r["stateValidation"]["effectiveExit"]["characters"][HOST]["conditions"]
             for sid, r in records(job).items()}
    assert all(any((c.get("source") or {}).get("fact") == INJURED for c in conditions) for conditions in exits.values())
    assert not any((c.get("source") or {}).get("fact") for r in records(before).values()
                   for c in r["stateValidation"]["effectiveExit"]["characters"][HOST]["conditions"])
