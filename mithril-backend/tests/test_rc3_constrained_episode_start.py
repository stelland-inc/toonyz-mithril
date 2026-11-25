"""RC4 D6, constrained staging: the episode's first scene starts released ("all", design §6.5.1).

The previous episode's end state (W0, ``rc3EndState``) lists its characters and props as entries with prop
descriptions. Constrained staging used to read it as a scene state (by ID) at the first scene and crashed
(``'list' object has no attribute 'items'``), failing the direction. It is never inherited there now; later scenes
keep their release and what is held."""

import copy
import json
from types import SimpleNamespace

import pytest

from app.core import rc3_episode_state, rc3_staging
from app.core import rc3_scene_graph as sg
from app.core import rc3_scene_state as ss
from app.core import rc3_state_v2 as v2
from app.workers.handlers import rc3_direction_generation as direction_handler
from app.workers.handlers import rc3_script_generation as script_handler
from tests.test_rc3_e1c_wiring import PREVIOUS, ROOM
from tests.test_rc3_entities import CarryRuns, _carry_gates
from tests.test_rc3_scene_state import NARIN, char, graph, shot
from tests.test_rc3_state_v2_episode_carry import _doc, _ref

LOC = "L_NARIN_STUDIO_APARTMENT"
ROOMS = {LOC: ROOM}
ALL = {"release": "all", "characters": [], "objects": []}
FIRST = {"scene_id": "S01", "location_ref": LOC, "time_context": "", "beats": []}

# Only the previous episode knows these: none of them may reach this episode's staging payloads.
PREDECESSOR = "C_PREDECESSOR_ONLY"
PREDECESSOR_TOKENS = (PREDECESSOR, "p_brass_key", "a brass key", "a red raincoat", "left arm in a sling", "run-ep1",
                      "cut-ep1")


def _w0_end_state() -> dict:
    """The previous episode's stored end state, as the cut writes it (a list of entries, prop descriptions)."""
    who = {**char(PREDECESSOR, holding=["p_brass_key"]), "outfit": "a red raincoat", "condition": "left arm in a sling"}
    last = graph("S09", [who], [shot("SH090", in_frame=(PREDECESSOR,))], props=[("p_brass_key", PREDECESSOR, None)])
    last["scene"]["entry"]["props"][0]["description"] = "a brass key"
    end = rc3_episode_state.end_state_from_graphs({"shots": [{"shot_id": "SH090", "scene_id": "S09"}]},
                                                  {"S09": {"graph": last}})
    return {**end, "runId": "run-ep1", "directionId": "dir-ep1", "cutJobId": "cut-ep1"}


def _carries_nothing_from_the_predecessor(value) -> None:
    text = json.dumps(value, ensure_ascii=False)
    assert not [t for t in PREDECESSOR_TOKENS if t in text]


@pytest.fixture
def registry(monkeypatch):
    """An empty v2 registry for this test; ``registry()`` registers every reader (as the worker-startup hook would)."""
    monkeypatch.setattr(sg, "_V2_READERS", {})
    return lambda: v2.register_readers()


# --- the builder: the first scene, whatever the previous episode left ----------------------------------------------


def test_the_first_scene_starts_released_from_a_v1_end_state():
    w0 = _w0_end_state()
    assert isinstance(w0["characters"], list) and w0["characters"][0]["holding"] == ["a brass key"]
    assert "stateModel" not in w0
    built = direction_handler._constrained_for(ROOMS)(FIRST, w0, None, "main")
    assert built["initial_state"] == ALL
    assert built["room_context"] == ss.room_context(ROOM)
    _carries_nothing_from_the_predecessor(built)


def test_the_first_scene_starts_released_from_a_stamped_end_state(registry):
    registry()
    s02, s03, _ = _ref()
    stamped = rc3_episode_state.episode_end_state(_doc(("S02_MEETING", s02), ("S03_WARNING", s03)), None)
    assert stamped["stateModel"] == "rc4.1" and isinstance(stamped["characters"], list) and stamped["characters"]
    built = direction_handler._constrained_for(ROOMS)(FIRST, stamped, None, "main")
    assert built["initial_state"] == ALL
    text = json.dumps(built, ensure_ascii=False)
    assert not [c["entityId"] for c in stamped["characters"] if c["entityId"] in text]
    assert not [h for c in stamped["characters"] for h in c.get("holding") or [] if h in text]


@pytest.mark.asyncio
async def test_the_first_scene_starts_released_from_an_identity_annotated_end_state(monkeypatch):
    monkeypatch.setattr(script_handler, "get_rc3_run_service", lambda: CarryRuns())
    _carry_gates(monkeypatch, "on")
    annotated, source = await script_handler._previous_state("p2")
    assert source == "p1" and annotated["characters"][0]["currentIds"] == ["C_YURA_PRESENT"]
    built = direction_handler._constrained_for(ROOMS)(FIRST, annotated, None, "main")
    assert built["initial_state"] == ALL
    text = json.dumps(built, ensure_ascii=False)
    assert "C_YOORA_PRESENT" not in text and "C_YURA_PRESENT" not in text


@pytest.mark.parametrize("opening", [
    None,
    {"version": 1, "lastScene": {"sceneId": "S09"}, "characters": [], "props": []},
    {"approvedFacts": [{"entryId": "e1", "entityId": PREDECESSOR, "attribute": "possession", "value": "a brass key"}],
     "worldState": []},
], ids=["none", "empty", "facts-only"])
def test_an_empty_or_facts_only_opening_starts_released(opening):
    built = direction_handler._constrained_for(ROOMS)(FIRST, opening, None, "main")
    assert built["initial_state"] == ALL
    _carries_nothing_from_the_predecessor(built)


def test_a_later_scene_keeps_its_release_and_what_is_held():
    build = direction_handler._constrained_for(ROOMS)
    for time, release in (("직후", "none"), ("다음 날 아침", "positions")):
        scene = {"scene_id": "S02", "location_ref": LOC, "time_context": time, "beats": []}
        out = build(scene, PREVIOUS, FIRST, "main")["initial_state"]
        assert out == ss.initial_state(PREVIOUS, release)
        assert out["release"] == release and out["characters"][0]["holding"] == ["p_phone"]


# --- the staging pass ------------------------------------------------------------------------------------------------


SCRIPT = {"scenes": [FIRST, {"scene_id": "S02", "location_ref": LOC, "time_context": "직후", "beats": []}]}
DIRECTION = {"shots": [{"shot_id": "SH001", "scene_id": "S01"}, {"shot_id": "SH002", "scene_id": "S02"}]}


def _reply(scene_id: str, shot_id: str) -> dict:
    return graph(scene_id, [char(NARIN, holding=["p_phone"])], [shot(shot_id)], props=[("p_phone", NARIN, None)])


async def _stage(monkeypatch, opening, constrained=True) -> tuple[dict, dict]:
    """``(staging fields, {call file name: payload})`` of the direction job's staging pass."""
    replies = {"S01": _reply("S01", "SH001"), "S02": _reply("S02", "SH002")}
    payloads: dict[str, dict] = {}

    async def call_stage(recorder, **kwargs):
        payloads[kwargs["file_name"]] = copy.deepcopy(kwargs["payload"])
        return copy.deepcopy(replies[kwargs["file_name"].split("_")[2]])  # 03s_staging_<scene>_a<n>.json

    async def update(fields):
        return None

    monkeypatch.setattr(direction_handler, "call_stage", call_stage)
    monkeypatch.setattr(direction_handler.settings, "rc3_constrained_staging_enabled", constrained)
    recorder = SimpleNamespace(s3_prefix="rc3/p/r", update=update, job=None, calls=[])
    out = await direction_handler._stage(recorder, run={"script": SCRIPT}, direction=DIRECTION, assets=[],
                                         provider_id="gemini", model="m", api_key="k", opening_state=opening,
                                         rooms=ROOMS)
    return out, payloads


@pytest.mark.asyncio
async def test_constrained_staging_stages_every_scene_after_an_episode_with_an_end_state(monkeypatch):
    out, payloads = await _stage(monkeypatch, _w0_end_state())
    graphs = out["sceneGraphs"]
    assert sorted(graphs) == ["S01", "S02"] and all(g["graph"] and not g["error"] for g in graphs.values())
    first, second = payloads["03s_staging_S01_a1.json"], payloads["03s_staging_S02_a1.json"]
    assert "previous_state" not in first and first["initial_state"] == ALL
    assert first["room_context"]["room_id"] == "room_narin"
    # The next scene still inherits the first scene's state: its release and what is held.
    assert second["initial_state"]["release"] == "none"
    assert second["initial_state"]["characters"][0]["entity_id"] == NARIN
    assert second["initial_state"]["characters"][0]["holding"] == ["p_phone"]
    _carries_nothing_from_the_predecessor(payloads)
    # Under constrained staging the previous episode's end state changes no payload at all.
    _, without = await _stage(monkeypatch, None)
    assert payloads == without


@pytest.mark.asyncio
async def test_without_the_gate_the_first_scene_still_gets_the_end_state(monkeypatch):
    w0 = _w0_end_state()
    out, payloads = await _stage(monkeypatch, w0, constrained=False)
    first = payloads["03s_staging_S01_a1.json"]
    assert first["previous_state"] == w0
    assert "initial_state" not in first and "room_context" not in first
    assert all(g["graph"] and not g["error"] for g in out["sceneGraphs"].values())


@pytest.mark.asyncio
async def test_a_flashback_first_episode_starts_its_main_chain_released():
    script = {"scenes": [{"scene_id": "S01", "location_ref": LOC, "time_context": "", "beats": []},
                         {"scene_id": "S02", "location_ref": LOC, "time_context": "", "beats": []},
                         {"scene_id": "S03", "location_ref": LOC, "time_context": "직후", "beats": []}]}
    direction = {"shots": [{"shot_id": f"SH00{i}", "scene_id": f"S0{i}"} for i in (1, 2, 3)]}
    timelines = {"S01": {"timeline": "flashback"}, "S02": {"timeline": "main"}, "S03": {"timeline": "main"}}
    seen, payloads = [], {}

    async def call_pass(payload, scene_id, attempt):
        payloads.setdefault(scene_id, payload)
        return _reply(scene_id, f"SH00{scene_id[-1]}")

    def constrained_for(scene, previous, last, timeline):
        seen.append((scene["scene_id"], (last or {}).get("scene_id"), timeline))
        return direction_handler._constrained_for(ROOMS)(scene, previous, last, timeline)

    graphs = await rc3_staging.stage_scenes(script=script, direction=direction, assets=[], paragraphs=[],
                                            call_pass=call_pass, opening_state=_w0_end_state(), timelines=timelines,
                                            constrained_for=constrained_for)
    assert sorted(graphs) == ["S01", "S02", "S03"] and all(g["graph"] for g in graphs.values())
    assert seen == [("S01", None, "flashback"), ("S02", None, "main"), ("S03", "S02", "main")]
    assert payloads["S01"]["initial_state"] == ALL  # the flashback block starts on its own
    assert payloads["S02"]["initial_state"] == ALL  # the main chain's first scene: released, not the end state
    assert payloads["S03"]["initial_state"]["release"] == "none"
    assert payloads["S03"]["initial_state"]["characters"][0]["holding"] == ["p_phone"]
    _carries_nothing_from_the_predecessor(payloads)
