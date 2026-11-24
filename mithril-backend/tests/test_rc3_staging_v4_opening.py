"""RC4 SA-P4 P4-C-7c-2: the verified episode opening on the v4 path of ``rc3_staging.stage_scenes``.

Owner decisions QFC-16 (an episode mode composes only on the verified opening), U-7 (the first main-timeline scene),
U-8 (``decisionContinuous`` for ``episode_none``), P-4 (never an ``all`` opening) and Q1 to Q6: the opening reaches
staging only as ``V4Staging.opening``; it opens the first main-timeline scene with shots, which its
``release.firstSceneId`` must name; staging refuses with ``ValueError`` and lets the engine's own errors through;
``episode_positions`` is not continuous; an ``all`` opening is refused. Offline and $0: every staging call is a fake,
and the engine is unchanged."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys

import pytest

from app.core import rc3_continuity_calibration as cal
from app.core import rc3_scene_graph as sg
from app.core import rc3_staging
from app.core import rc3_state_v2 as v2
from app.core import story_entities as se
from tests.rc4_e1_support import HOST, VISITOR, ev, graph, shot
from tests.test_rc3_staging_v4_chain import (
    NOT_TRIED,
    PLACE,
    ROOMS,
    Calls,
    _direction,
    _script,
    _stage,
)
from tests.test_rc3_state_v2_episode_carry import (
    BAG,
    ELSEWHERE_NOW,
    IDENTITY,
    NO_EVIDENCE,
    PHONE,
    SAME_PLACE_NOW,
    _with,
)
from tests.test_rc3_state_v2_episode_entry import (
    BAG_WORN,
    PHONE_IN_BAG,
    ZONES,
    _host,
    _previous,
    _visitor,
)
from tests.test_rc3_state_v2_readers import BACKEND

SECOND = {"scene_id": "S02_NEXT", "location_ref": PLACE, "time_context": "직후", "beats": []}
FLASH = {"scene_id": "F01_FLASH", "location_ref": PLACE, "time_context": "십 년 전", "beats": []}
EARLIER = {"scene_id": "S00_EARLIER", "location_ref": PLACE, "time_context": "직후", "beats": []}
ENTRY = {"graph": None, "violations": [], "repaired": False, "error": None, "model": None}


def _reply(scene_id="S01_NEXT", characters=None, shots=None, props=(BAG_WORN, PHONE_IN_BAG)):
    return graph(scene_id, list(characters or [_host(), _visitor()]), shots or [shot(f"{scene_id}_SH1", kind="scene_change")],
                 props=list(props), zones=ZONES)


def _record(first=SAME_PLACE_NOW, exit_v2=None, id_map=None):
    exit_v2 = exit_v2 or _previous()
    return {"exit": exit_v2, "release": v2.episode_release(exit_v2, first),
            "idMap": dict(IDENTITY if id_map is None else id_map)}


async def _open(first=SAME_PLACE_NOW, reply=None, *, record=None, more=(), replies=None, timelines=None, **v4):
    """Stage ``first`` (and ``more``: ``(script scene, reply)`` pairs, in order) with the opening ``record``."""
    record = _record(first) if record is None else record
    reply = _reply(first["scene_id"]) if reply is None else reply
    scenes = [first, *(scene for scene, _ in more)]
    graphs = {first["scene_id"]: reply, **{scene["scene_id"]: g for scene, g in more}}
    calls = Calls(replies or {sid: [g, g] for sid, g in graphs.items()})
    staged = await _stage(_script(*scenes), _direction(**graphs), calls, timelines, opening=record, **v4)
    return staged, calls, record


def _direct(reply, record, first=SAME_PLACE_NOW, *, enforcement=None, unavailable=False):
    """What the engine gives the opening scene on its own: its episode mode, the record, the opening state."""
    opened = v2.episode_opening_state(record["exit"], record["release"], record["idMap"])
    mode = f"episode_{opened['release']}"
    scene = {"sceneId": first["scene_id"], "room": v2.derive_room(ROOMS.get(first["location_ref"])),
             "beats": first.get("beats"), "release": mode, "decisionContinuous": mode == "episode_none",
             "episodeOpening": copy.deepcopy(record), "graph": reply}
    if unavailable:
        scene["roomUnavailable"] = True
    result = cal.enforce(v2.evaluate_scene, scene, opened["state"], enforcement=enforcement or {}, facts=None,
                         previous_camera=None)
    return result, opened, mode


def _stored(reply, result, repairs=NOT_TRIED):
    record = v2.scene_record(reply, result, base=ENTRY)
    record["stateValidation"]["repairs"] = copy.deepcopy(repairs)
    return record


def _reader(graphs, scene_id="S01_NEXT"):
    return graphs[scene_id]["graph"]["stamp"]["reader"]


# --- the opening scene: the engine's episode payload, its episode mode, the opening state ----------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("first", "characters", "mode"), [
    (SAME_PLACE_NOW, None, "episode_none"),
    (ELSEWHERE_NOW, [_host(zone="z_door"), _visitor(zone="z_bed")], "episode_positions"),
])
async def test_the_first_scene_opens_on_the_verified_opening_in_its_episode_mode(first, characters, mode):
    reply = _reply(characters=characters)
    graphs, calls, record = await _open(first, reply)
    result, opened, expected_mode = _direct(reply, record, first)
    assert expected_mode == mode and calls.attempts() == [("S01_NEXT", 1)]
    payload = calls.payload("S01_NEXT")
    room = ROOMS.get(first["location_ref"])
    assert payload["initial_state"] == v2.initial_state_v2(opened["state"], mode, room) \
        == v2.constrained_for_v4(ROOMS)(first, record, None, "main")["initial_state"]
    assert payload["initial_state"]["release"] == v2.EPISODE_MODES[mode]  # the prompt's vocabulary (QFC-16)
    assert graphs["S01_NEXT"] == _stored(reply, result)  # exactly the engine's own evaluation of the same inputs
    assert _reader(graphs)["release"] == mode and _reader(graphs)["passthrough"] is None
    assert "ENGINE_ERROR" not in {f["rule"] for f in graphs["S01_NEXT"]["stateValidation"]["findings"]}


@pytest.mark.asyncio
async def test_the_opening_stamp_re_walks_to_its_verified_exit():
    graphs, _, _ = await _open()
    _states, exit_state = v2.effective_states(graphs["S01_NEXT"]["graph"])
    assert exit_state == graphs["S01_NEXT"]["stateValidation"]["effectiveExit"]


@pytest.mark.asyncio
@pytest.mark.parametrize(("first", "kind", "kept"), [
    (SAME_PLACE_NOW, "continuous", "running"),  # U-8: verified continuity in the same place, a continuous first shot
    (SAME_PLACE_NOW, "cut_in", "stationary"),
])
async def test_u8_movement_survives_only_a_continuous_start_under_episode_none(first, kind, kept):
    running = _previous(lambda e: e["characters"][HOST].update(movement="running"))
    reply = _reply(characters=[_host(movement="running", zone="z_door"), _visitor(zone="z_bed")],
                   shots=[shot("S01_NEXT_SH1", kind=kind)])
    graphs, _, _ = await _open(first, reply, record=_record(first, running))
    assert _reader(graphs)["entry"]["characters"][HOST]["movement"] == kept


@pytest.mark.asyncio
async def test_q4_another_place_never_carries_the_previous_episode_s_movement():
    """``episode_positions`` carries presence only: the previous movement is not inherited (staging, saying nothing,
    starts the host stationary); a movement staging states itself there is staging's own, never compared."""
    running = _previous(lambda e: e["characters"][HOST].update(movement="running"))
    record = _record(ELSEWHERE_NOW, running)
    silent = _reply(characters=[_host(zone="z_door"), _visitor(zone="z_bed")], shots=[shot("S01_NEXT_SH1", kind="continuous")])
    graphs, _, _ = await _open(ELSEWHERE_NOW, silent, record=record)
    assert _reader(graphs)["release"] == "episode_positions"
    assert _reader(graphs)["entry"]["characters"][HOST]["movement"] == "stationary"
    stated = _reply(characters=[_host(movement="running", zone="z_door"), _visitor(zone="z_bed")],
                    shots=[shot("S01_NEXT_SH1", kind="continuous")])
    graphs, _, _ = await _open(ELSEWHERE_NOW, stated, record=record)
    entry = _reader(graphs)["entry"]
    assert entry["characters"][HOST]["movement"] == "running" and entry["prov"][f"c:{HOST}:movement"]["provenance"] != "inherited"


@pytest.mark.asyncio
async def test_the_c7a_formula_would_have_ended_the_movement():
    """The fix is what keeps it: the same scene evaluated with ``release == "none"`` as continuity ends the movement."""
    running = _previous(lambda e: e["characters"][HOST].update(movement="running"))
    record = _record(SAME_PLACE_NOW, running)
    reply = _reply(characters=[_host(movement="running"), _visitor()], shots=[shot("S01_NEXT_SH1", kind="continuous")])
    opened = v2.episode_opening_state(record["exit"], record["release"], record["idMap"])
    old = v2.evaluate_scene({"sceneId": "S01_NEXT", "room": v2.derive_room(ROOMS[PLACE]), "beats": None,
                             "release": "episode_none", "decisionContinuous": "episode_none" == "none",
                             "episodeOpening": record, "graph": reply}, opened["state"])
    assert old["reader"]["entry"]["characters"][HOST]["movement"] == "stationary"


# --- the chain after the opening: Q9, passthrough, repair, timelines, E3c ---------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("timelines", [None, {"S01_NEXT": {"timeline": "main"}, "S02_NEXT": {"timeline": "main"}}])
async def test_q9_a_failed_opening_scene_passes_the_opening_state_on(timelines):
    record = _record()
    second = _reply("S02_NEXT")
    graphs, calls, _ = await _open(more=[(SECOND, second)], record=record, timelines=timelines,
                                   replies={"S01_NEXT": [RuntimeError("the call failed")], "S02_NEXT": [second, second]})
    assert graphs["S01_NEXT"]["graph"] is None and "RuntimeError" in graphs["S01_NEXT"]["error"]
    opened = v2.episode_opening_state(record["exit"], record["release"], record["idMap"])
    expected = v2.constrained_for_v4(ROOMS)(SECOND, opened["state"], SAME_PLACE_NOW, "main")
    assert calls.payload("S02_NEXT")["initial_state"] == expected["initial_state"]  # the state, never the record
    assert _reader(graphs, "S02_NEXT")["release"] == expected["initial_state"]["release"]


@pytest.mark.asyncio
async def test_an_unwalked_opening_scene_passes_the_opening_state_on():
    reply = _reply()
    graphs, calls, record = await _open(more=[(SECOND, _reply("S02_NEXT"))], unavailable=frozenset({PLACE}))
    result, opened, mode = _direct(reply, record, unavailable=True)
    assert graphs["S01_NEXT"] == _stored(reply, result)
    assert _reader(graphs)["passthrough"] == "ROOM_UNAVAILABLE" and _reader(graphs)["release"] == mode
    assert graphs["S01_NEXT"]["stateValidation"]["effectiveExit"] == opened["state"]
    expected = v2.constrained_for_v4(ROOMS)(SECOND, opened["state"], SAME_PLACE_NOW, "main")
    assert calls.payload("S02_NEXT")["initial_state"] == expected["initial_state"]


@pytest.mark.asyncio
async def test_a_verified_repair_of_the_opening_scene_keeps_its_episode_mode():
    bad = _reply(shots=[shot("S01_NEXT_SH1", [ev("move", HOST, to="z_nowhere")], kind="scene_change")])
    good = _reply()
    graphs, calls, record = await _open(reply=bad, replies={"S01_NEXT": [bad, good]})
    first, _, _ = _direct(bad, record)
    brief = [v for v in first["violations"] if v["level"] == "error" and v["code"] in v2.INTEGRITY
             and v["code"] not in rc3_staging.V4_NOT_REPAIRED]
    assert brief and calls.attempts() == [("S01_NEXT", 1), ("S01_NEXT", 2)]
    repair_payload = calls.payload("S01_NEXT", 2)
    assert repair_payload["initial_state"] == calls.payload("S01_NEXT")["initial_state"]
    assert repair_payload["violations"] == brief
    kept, _, mode = _direct(good, record)
    assert graphs["S01_NEXT"] == {**_stored(good, kept, {"model": {"attempted": True, "accepted": True,
                                                                     "rejectedFor": None}}), "repaired": True}
    assert _reader(graphs)["release"] == mode


@pytest.mark.asyncio
async def test_only_the_first_main_timeline_scene_with_shots_opens():
    """A flashback before it starts empty, as ever; a main scene with no shots is never staged."""
    flash = graph("F01_FLASH", [_host(zone="z_bed")], [shot("F01_FLASH_SH1", kind="scene_change")], zones=ZONES)
    record = _record()
    script = _script(FLASH, EARLIER, SAME_PLACE_NOW)  # EARLIER: a main scene with no shots
    calls = Calls({"F01_FLASH": [flash, flash], "S01_NEXT": [_reply(), _reply()]})
    graphs = await _stage(script, _direction(F01_FLASH=flash, S01_NEXT=_reply()), calls,
                          {"F01_FLASH": {"timeline": "flashback"}}, opening=record)
    assert calls.payload("F01_FLASH")["initial_state"]["release"] == "all" and _reader(graphs, "F01_FLASH")["release"] == "all"
    assert "S00_EARLIER" not in graphs and _reader(graphs)["release"] == "episode_none"


@pytest.mark.asyncio
async def test_the_opening_scene_is_evaluated_under_the_enforcement_stages():
    reply = _reply()
    graphs, _, record = await _open(reply=reply, enforcement={"CT23": cal.S1})
    result, _, _ = _direct(reply, record, enforcement={"CT23": cal.S1})
    assert graphs["S01_NEXT"] == _stored(reply, result)


@pytest.mark.asyncio
async def test_the_identity_map_decides_who_the_opening_carries():
    """C-7c-1's map: the host keeps her identity, the visitor has none in this episode, the items are confirmed."""
    glossaries = {
        "p1": [{"name": "호스트", "type": "CHARACTER", "role": "main", "variants": [{"id": HOST}]},
               {"name": "방문자", "type": "CHARACTER", "role": "main", "variants": [{"id": VISITOR}]},
               {"name": "휴대폰", "type": "ITEM", "role": "main", "variants": [{"id": PHONE}]},
               {"name": "가방", "type": "ITEM", "role": "main", "variants": [{"id": BAG}]}],
        "p2": [{"name": "호스트", "type": "CHARACTER", "role": "main", "variants": [{"id": "C_HOST_NOW"}]},
               {"name": "휴대폰", "type": "ITEM", "role": "main", "variants": [{"id": "I_PHONE_NOW"}]},
               {"name": "가방", "type": "ITEM", "role": "main", "variants": [{"id": "P_BAG_NOW"}]}],
    }
    exit_v2 = _previous()
    built = se.episode_id_map(se.series_index(glossaries, {"item": {"names": {"휴대폰": "휴대폰", "가방": "가방"}}}),
                              "p1", "p2", sorted({*exit_v2["exit"]["characters"], *exit_v2["exit"]["props"]}))
    record = _record(exit_v2=exit_v2, id_map=built["idMap"])
    host_now = graph("S01_NEXT", [{**_host(), "entity_id": "C_HOST_NOW"}], [shot("S01_NEXT_SH1", kind="scene_change")],
                     props=[], zones=ZONES)
    graphs, calls, _ = await _open(reply=host_now, record=record)
    assert [c["entity_id"] for c in calls.payload("S01_NEXT")["initial_state"]["characters"]] == ["C_HOST_NOW"]
    assert set(_reader(graphs)["entry"]["characters"]) == {"C_HOST_NOW"}
    assert not {HOST, VISITOR} & set(_reader(graphs)["entry"]["characters"])


# --- every refusal, before any staging call -------------------------------------------------------------------------


def _refusals():
    record = _record()
    other_exit = _with(record["exit"], lambda e: e["characters"][HOST].update(zone="z_bed"))
    return {
        "not a record": ({"version": 1, "characters": []}, None, ValueError, "verified episode opening record"),
        "a key missing": ({"exit": record["exit"], "release": record["release"]}, None, ValueError,
                          "verified episode opening record"),
        "an extra key": ({**record, "state": {}}, None, ValueError, "verified episode opening record"),
        "a tampered exit": ({**record, "exit": {**record["exit"], "stateModel": "v1"}}, None, sg.StampedGraphError,
                            "episode_exit_v2"),
        "a release of another exit": ({**record, "release": v2.episode_release(other_exit, SAME_PLACE_NOW)}, None,
                                      ValueError, "not derived for this episode exit"),
        "a bare release": ({**record, "release": "none"}, None, TypeError, "bare release"),
        "a malformed map": ({**record, "idMap": {HOST: 3}}, None, ValueError, "id_map"),
        "an all opening": (_record(NO_EVIDENCE), None, ValueError, "'all' episode opening"),
        "derived for another scene": (record, [EARLIER, SAME_PLACE_NOW], ValueError, "derived for scene 'S01_NEXT'"),
        "no main scene with shots": (record, "flashback", ValueError, "needs a main-timeline scene with shots to open on"),
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(_refusals()))
async def test_every_refusal_happens_before_any_staging_call(case):
    opening, scenes, error, match = _refusals()[case]
    timelines = None
    if scenes == "flashback":
        scenes, timelines = [SAME_PLACE_NOW], {"S01_NEXT": {"timeline": "flashback"}}
    scenes = scenes or [SAME_PLACE_NOW]
    replies = {scene["scene_id"]: _reply(scene["scene_id"]) for scene in scenes}
    calls = Calls({sid: [g, g] for sid, g in replies.items()})
    with pytest.raises(error, match=match):
        await _stage(_script(*scenes), _direction(**replies), calls, timelines, opening=opening)
    assert calls.made == []


@pytest.mark.asyncio
async def test_opening_state_stays_refused_on_v4_even_beside_an_opening():
    calls = Calls({"S01_NEXT": [_reply(), _reply()]})
    with pytest.raises(ValueError, match="opening_state"):
        await rc3_staging.stage_scenes(script=_script(SAME_PLACE_NOW), direction=_direction(S01_NEXT=_reply()),
                                       assets=[], paragraphs=[], call_pass=calls, opening_state={"version": 1},
                                       v4=rc3_staging.V4Staging(rooms=ROOMS, opening=_record()))
    assert calls.made == []


# --- nothing else changes -------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_without_an_opening_every_scene_is_staged_exactly_as_before():
    reply, second = _reply(), _reply("S02_NEXT")
    script, direction = _script(SAME_PLACE_NOW, SECOND), _direction(S01_NEXT=reply, S02_NEXT=second)
    default = Calls({"S01_NEXT": [reply, reply], "S02_NEXT": [second, second]})
    explicit = Calls({"S01_NEXT": [reply, reply], "S02_NEXT": [second, second]})
    before = await _stage(script, direction, default)
    after = await _stage(script, direction, explicit, opening=None)
    assert json.dumps(after, sort_keys=True) == json.dumps(before, sort_keys=True) and explicit.made == default.made
    assert _reader(before)["release"] == "all" and "episodeOpening" not in json.dumps(before)
    assert rc3_staging.V4Staging().opening is None


@pytest.mark.asyncio
async def test_the_record_is_never_changed():
    record = _record()
    kept = copy.deepcopy(record)
    await _open(record=record, more=[(SECOND, _reply("S02_NEXT"))])
    assert record == kept


_SEED_RUN = """
import asyncio, json
from tests.test_rc3_staging_v4_opening import SECOND, _open, _reply
graphs, calls, _ = asyncio.run(_open(more=[(SECOND, _reply("S02_NEXT"))]))
print(json.dumps({"graphs": graphs, "payloads": calls.made}, sort_keys=True, ensure_ascii=False, default=str))
"""


def test_the_staged_opening_does_not_depend_on_the_hash_seed():
    outputs = set()
    for seed in ("0", "1", "4242"):
        done = subprocess.run([sys.executable, "-c", _SEED_RUN], cwd=BACKEND, capture_output=True, text=True,
                              env={**os.environ, "PYTHONHASHSEED": seed}, timeout=300)
        assert done.returncode == 0, done.stderr[-2000:]
        outputs.add(done.stdout)
    assert len(outputs) == 1
