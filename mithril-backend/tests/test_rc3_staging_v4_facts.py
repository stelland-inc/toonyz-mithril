"""RC4 SA-P4 N2-2a (Q7-g, D9): ledger facts on the v4 staging chain (``V4Staging.ledger_facts``).

With the opt-in, each scene's engine facts are ``story_state.engine_facts`` of the scene's own world state (an anchored
flashback's or an alternate's from ``scene_world``, every other scene's, the opening included, from ``world_state``),
the same facts for the first evaluation and a verified repair. A fact whose part the verified walk of a scene ended (a
heal) is never applied again in that scene's chain; the main chain and each block keep their own, and a failed call
passes it on. Each evaluated scene's record carries the facts it was given as ``stateFacts``. Without the opt-in nothing
changes. Offline and $0: every staging call is a fake; the chain, the calibration wrapper and the engine are real."""

from __future__ import annotations

import asyncio
import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.core import rc3_continuity_calibration as cal
from app.core import rc3_scene_graph as sg
from app.core import rc3_staging
from app.core import story_state as ss
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot
from tests.test_rc3_staging_v4_chain import _bad_s03
from tests.test_rc3_staging_v4_opening import _record, _reply
from tests.test_rc3_state_v2_episode_carry import SAME_PLACE_NOW

BACKEND = Path(__file__).resolve().parents[1]
ROOMS = s.load("bible_rooms.json")
SCENES = {x["scene_id"]: x for x in s.load("script_scenes.json")}
PLACE = "L_HOST_STUDIO_APARTMENT"


def fact(fid, text, permanence="lasting"):
    return {"entryId": fid, "projectId": "ep1", "attribute": "condition", "key": f"cond:{text}", "value": text,
            "detail": "", "permanence": permanence, "validFrom": {"sceneId": "S01", "shotId": "SH1"}, "scope": "series"}


def row(entity, *facts, current_ids=None):
    out = {"entityId": entity, "name": entity, "facts": list(facts)}
    if current_ids is not None:
        out["currentIds"] = current_ids
    return out


# The W3 world state at the episode's start, and a flashback's as-of state.
WORLD = [row(HOST, fact("arm", "left arm cut"), fact("leg", "broken leg"), fact("scar", "a scar on the cheek", "permanent")),
         row(VISITOR, fact("burn", "burned hand"))]
EPISODE = ss.engine_facts(WORLD)
OLD = [row(HOST, fact("old-burn", "an old burn"))]
SHARED = [row("C_OLD", fact("arm", "left arm cut"), current_ids=[HOST, VISITOR])]


def scene(scene_id):
    return {"scene_id": scene_id, "location_ref": PLACE, "time_context": "직후", "beats": []}


def reply(scene_id, *events):
    shots = [shot(f"{scene_id}_SH1", kind="scene_change")]
    if events:
        shots.append(shot(f"{scene_id}_SH2", list(events)))
    return graph(scene_id, [char(HOST, "z_door"), char(VISITOR, "z_door")], shots)


def heal(who, detail):
    return ev("heal", who, target=who, detail=detail, refs=["P1"])


def without(facts, *pairs):
    return {cid: kept for cid, items in facts.items() if (kept := [f for f in items if (cid, f["id"]) not in pairs])}


class Calls:
    """A fake staging call: ``replies[scene_id][attempt - 1]`` is a reply or an exception to raise."""

    def __init__(self, replies):
        self.replies, self.made = replies, []

    async def __call__(self, payload, scene_id, attempt):
        self.made.append((scene_id, attempt))
        value = self.replies[scene_id][attempt - 1]
        if isinstance(value, Exception):
            raise value
        return copy.deepcopy(value)


async def stage(pairs, *, world=WORLD, timelines=None, scene_world=None, replies=None, **v4):
    """Stage ``pairs`` (script scene, reply) in order: ``{scene_id: record}``."""
    graphs = {sc["scene_id"]: g for sc, g in pairs}
    direction = {"shots": [{**x, "scene_id": sid} for sid, g in graphs.items() for x in sg._scene(g)["shots"]]}
    return await rc3_staging.stage_scenes(
        script={"scenes": [sc for sc, _ in pairs]}, direction=direction, assets=[], paragraphs=[],
        call_pass=Calls(replies or {sid: [g] for sid, g in graphs.items()}), with_time=True, world_state=world,
        timelines=timelines, scene_world=scene_world, v4=rc3_staging.V4Staging(rooms=ROOMS, **v4))


@pytest.fixture
def engine(monkeypatch):
    """Every evaluation the chain makes: its scene, the facts object it was given (and a copy), and its result."""
    seen = []
    real = cal.enforce

    def spy(evaluate, scene_input, inherited, **kw):
        result = real(evaluate, scene_input, inherited, **kw)
        seen.append({"scene": scene_input["sceneId"], "given": kw.get("facts"), "facts": copy.deepcopy(kw.get("facts")),
                     "result": result})
        return result

    monkeypatch.setattr(cal, "enforce", spy)
    return seen


def facts_for(engine, scene_id):
    return [e["facts"] for e in engine if e["scene"] == scene_id]


def exit_facts(engine, scene_id, cid=HOST):
    result = [e for e in engine if e["scene"] == scene_id][-1]["result"]
    return sorted((p.get("source") or {}).get("fact") for p in result["effectiveExit"]["characters"][cid]["conditions"]
                  if (p.get("source") or {}).get("fact"))


# --- off by default: nothing changes ----------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy", [None, {HOST: [{"id": "x", "text": "a scar on the cheek", "kind": "permanent"}]}])
async def test_off_by_default_the_legacy_facts_reach_the_engine_unchanged(engine, legacy):
    out = await stage([(scene("S01"), reply("S01", heal(HOST, "scar"))), (scene("S02"), reply("S02"))], facts=legacy)
    assert len(engine) == 2 and all(e["given"] is legacy for e in engine)
    assert not any("stateFacts" in record for record in out.values())


@pytest.mark.asyncio
async def test_off_by_default_the_world_state_never_reaches_the_engine_and_the_ref_chain_is_unchanged(engine):
    pairs = [(SCENES["S02_MEETING"], s.ref_s02()), (SCENES["S03_WARNING"], s.ref_s03())]
    with_world = await stage(pairs)
    without_world = await stage(pairs, world=None)
    assert with_world == without_world and all(e["given"] is None for e in engine)


# --- each scene's own facts (Q7-g) ------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_main_scenes_get_the_episode_facts_and_record_them(engine):
    out = await stage([(scene("S01"), reply("S01")), (scene("S02"), reply("S02"))], ledger_facts=True)
    assert facts_for(engine, "S01") == facts_for(engine, "S02") == [EPISODE]
    assert out["S01"]["stateFacts"] == out["S02"]["stateFacts"] == EPISODE
    assert exit_facts(engine, "S02") == ["arm", "leg", "scar"] and exit_facts(engine, "S02", VISITOR) == ["burn"]


@pytest.mark.asyncio
async def test_the_opening_scene_gets_its_facts(engine):
    first = SAME_PLACE_NOW
    record = _record(first)
    out = await stage([(first, _reply(first["scene_id"]))], opening=record, ledger_facts=True)
    assert facts_for(engine, first["scene_id"]) == [EPISODE] and out[first["scene_id"]]["stateFacts"] == EPISODE
    assert exit_facts(engine, first["scene_id"]) == ["arm", "leg", "scar"]


@pytest.mark.asyncio
async def test_a_flashback_gets_its_as_of_facts_an_alternate_none_and_a_dream_the_episode_s(engine):
    timelines = {"F1": {"timeline": "flashback", "asOf": {"projectId": "ep1"}}, "A1": {"timeline": "alternate"},
                 "D1": {"timeline": "dream"}}
    out = await stage([(scene(x), reply(x)) for x in ("M1", "F1", "A1", "D1", "M2")], timelines=timelines,
                      scene_world={"F1": OLD, "A1": []}, ledger_facts=True)
    assert facts_for(engine, "F1") == [ss.engine_facts(OLD)] and facts_for(engine, "A1") == [{}]
    assert facts_for(engine, "M1") == facts_for(engine, "D1") == facts_for(engine, "M2") == [EPISODE]
    assert out["F1"]["stateFacts"] == ss.engine_facts(OLD) and out["A1"]["stateFacts"] == {}


# --- D9: a fact a heal ended is never applied again in its chain ------------------------------------------------------


@pytest.mark.asyncio
async def test_a_healed_fact_is_never_re_imposed_later_in_its_chain(engine):
    out = await stage([(scene("S01"), reply("S01", heal(HOST, "left arm"))), (scene("S02"), reply("S02")),
                       (scene("S03"), reply("S03"))], ledger_facts=True)
    assert facts_for(engine, "S01") == [EPISODE] and exit_facts(engine, "S01") == ["leg", "scar"]
    healed = without(EPISODE, (HOST, "arm"))
    assert facts_for(engine, "S02") == facts_for(engine, "S03") == [healed]
    assert out["S02"]["stateFacts"] == out["S03"]["stateFacts"] == healed
    assert exit_facts(engine, "S03") == ["leg", "scar"]


@pytest.mark.asyncio
async def test_a_heal_of_one_character_never_ends_another_s_shared_fact(engine):
    await stage([(scene("S01"), reply("S01", heal(HOST, "left arm"))), (scene("S02"), reply("S02"))],
                world=SHARED, ledger_facts=True)
    assert facts_for(engine, "S02") == [{VISITOR: [{"id": "arm", "text": "left arm cut", "kind": "physical"}]}]
    assert exit_facts(engine, "S02") == [] and exit_facts(engine, "S02", VISITOR) == ["arm"]


@pytest.mark.asyncio
@pytest.mark.parametrize("timeline", ["dream", "flashback"])
async def test_a_heal_in_a_block_ends_the_fact_in_that_block_only(engine, timeline):
    timelines = {x: {"timeline": timeline, **({"asOf": {"projectId": "ep1"}} if timeline == "flashback" else {})}
                 for x in ("B1", "B2", "B3")}
    scene_world = {x: WORLD for x in ("B1", "B2", "B3")} if timeline == "flashback" else None
    await stage([(scene("M1"), reply("M1")), (scene("B1"), reply("B1", heal(HOST, "left arm"))),
                 (scene("B2"), reply("B2")), (scene("M2"), reply("M2")), (scene("B3"), reply("B3"))],
                timelines=timelines, scene_world=scene_world, ledger_facts=True)
    healed = without(EPISODE, (HOST, "arm"))
    assert facts_for(engine, "B2") == [healed]  # the block's own chain
    assert facts_for(engine, "M2") == [EPISODE] and exit_facts(engine, "M2") == ["arm", "leg", "scar"]  # main untouched
    assert facts_for(engine, "B3") == [EPISODE]  # a block after the main chain starts again, empty


@pytest.mark.asyncio
async def test_a_failed_call_passes_the_ended_facts_on_and_records_none(engine):
    pairs = [(scene("S01"), reply("S01", heal(HOST, "left arm"))), (scene("S02"), reply("S02")),
             (scene("S03"), reply("S03"))]
    replies = {"S01": [pairs[0][1]], "S02": [RuntimeError("timeout")], "S03": [pairs[2][1]]}
    out = await stage(pairs, replies=replies, ledger_facts=True)
    assert out["S02"]["error"] and "stateFacts" not in out["S02"] and not facts_for(engine, "S02")
    assert facts_for(engine, "S03") == [without(EPISODE, (HOST, "arm"))]


@pytest.mark.asyncio
async def test_a_failed_block_call_passes_its_block_s_ended_facts_on(engine):
    timelines = {x: {"timeline": "dream"} for x in ("B1", "B2", "B3")}
    pairs = [(scene("B1"), reply("B1", heal(HOST, "left arm"))), (scene("B2"), reply("B2")), (scene("B3"), reply("B3"))]
    replies = {"B1": [pairs[0][1]], "B2": [RuntimeError("timeout")], "B3": [pairs[2][1]]}
    await stage(pairs, replies=replies, timelines=timelines, ledger_facts=True)
    assert facts_for(engine, "B3") == [without(EPISODE, (HOST, "arm"))]


@pytest.mark.asyncio
@pytest.mark.parametrize("detail", ["scar", None])
async def test_a_permanent_fact_is_never_ended_and_an_ambiguous_heal_ends_nothing(engine, detail):
    await stage([(scene("S01"), reply("S01", heal(HOST, detail))), (scene("S02"), reply("S02"))], ledger_facts=True)
    rules = {f["rule"] for f in [e for e in engine if e["scene"] == "S01"][-1]["result"]["findings"]}
    assert ("HEAL_WITHOUT_INJURY" if detail else "HEAL_TARGET_AMBIGUOUS") in rules
    assert facts_for(engine, "S02") == [EPISODE] and exit_facts(engine, "S02") == ["arm", "leg", "scar"]


# --- the contract -----------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_verified_repair_is_evaluated_with_the_same_facts(engine):
    pairs = [(SCENES["S02_MEETING"], s.ref_s02()), (SCENES["S03_WARNING"], _bad_s03())]
    replies = {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [_bad_s03(), s.ref_s03()]}
    out = await stage(pairs, replies=replies, ledger_facts=True)
    assert out["S03_WARNING"]["stateValidation"]["repairs"]["model"]["accepted"] is True
    assert facts_for(engine, "S03_WARNING") == [out["S03_WARNING"]["stateFacts"]] * 2
    assert out["S03_WARNING"]["stateFacts"] == EPISODE


@pytest.mark.asyncio
async def test_ledger_facts_never_combine_with_legacy_facts():
    for legacy in ({}, EPISODE):
        with pytest.raises(ValueError, match="ledger_facts"):
            await stage([(scene("S01"), reply("S01"))], facts=legacy, ledger_facts=True)


@pytest.mark.asyncio
async def test_the_records_never_depend_on_the_world_state_s_order(engine):
    pairs = [(scene("S01"), reply("S01", heal(HOST, "left arm"))), (scene("S02"), reply("S02"))]
    first = await stage(pairs, ledger_facts=True)
    shuffled = [{**r, "facts": list(reversed(r["facts"]))} for r in reversed(WORLD)]
    assert await stage(pairs, world=shuffled, ledger_facts=True) == first


def seeded_output() -> str:
    """Each scene's stateFacts and exit facts for a healed chain, as canonical JSON (run under other hash seeds)."""
    pairs = [(scene("S01"), reply("S01", heal(HOST, "left arm"))), (scene("S02"), reply("S02"))]
    out = asyncio.run(stage(pairs, ledger_facts=True))
    return json.dumps({sid: record.get("stateFacts") for sid, record in out.items()}, sort_keys=True)


def test_the_result_is_the_same_under_every_hash_seed():
    here = seeded_output()
    code = "from tests.test_rc3_staging_v4_facts import seeded_output; print(seeded_output())"
    for seed in ("0", "1", "4242"):
        done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True,
                              env={**os.environ, "PYTHONHASHSEED": seed}, timeout=120)
        assert done.returncode == 0, done.stderr[-2000:]
        assert done.stdout.strip().splitlines()[-1] == here, seed
