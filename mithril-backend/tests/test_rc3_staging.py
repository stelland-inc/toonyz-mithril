"""Batch 3, intent rc3-shots-have-no-scene-state: the staging pass (spec S1)."""

import copy

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_staging
from app.prompts import rc3_staging as staging_prompt
from app.workers.handlers import rc3_direction_generation as handler
from tests.test_rc3_direction_handler import _process, direction_reply, env  # noqa: F401


def staging_reply(scene_id="SC1", shot_ids=("SH1",), events=None, in_frame=None, outfit="grey hoodie, black jeans"):
    """A schema-valid staging reply: P1 in the alley, opening nothing unless told."""
    return {
        "status": "ready",
        "issues": [],
        "scene": {
            "scene_id": scene_id,
            "look": {"time_of_day": "night", "light": "a flickering street lamp"},
            "geography": {
                "zones": [{"zone_id": "alley", "description": "a narrow wet alley"}],
                "openings": [{"opening_id": "back_door", "between": ["alley", "alley"], "description": "a rusted back door"}],
            },
            "entry": {
                "characters": [
                    {
                        "entity_id": "P1", "name": "Mira", "present": True, "zone": "alley", "posture": "standing",
                        "facing": "back_door", "holding": [], "outfit": outfit, "condition": "",
                    }
                ],
                "props": [],
                "openings": [{"opening_id": "back_door", "state": "closed"}],
            },
            "shots": [
                {
                    "shot_id": sid,
                    "camera": {"size": "MS", "angle": "eye", "move": "static", "toward": "P1"},
                    "in_frame": in_frame if in_frame is not None else [{"entity_id": "P1", "screen": "center", "depth": "mid"}],
                    "events": (events or {}).get(sid, []),
                }
                for sid in shot_ids
            ],
        },
    }


def open_door(actor="P1"):
    return {"verb": "open", "actor": actor, "target": "back_door", "to": None, "outfit": None, "source_refs": []}


ASSETS = [
    {"asset_id": "CHAR:P1", "kind": "character", "entity_ref": "P1", "description": "hero"},
    {"asset_id": "BG:L1", "kind": "background", "entity_ref": "L1", "description": "alley"},
    {"asset_id": "CHAR:P9", "kind": "character", "entity_ref": "P9", "description": "not in this scene"},
]
SCRIPT = {
    "scenes": [
        {"scene_id": "SC1", "location_ref": "L1", "beats": [{"beat_id": "B1", "kind": "action", "actor_refs": ["P1"], "text": "t1", "source_refs": ["P0001"]}]},
        {"scene_id": "SC2", "location_ref": "L1", "beats": [{"beat_id": "B2", "kind": "action", "actor_refs": ["P1"], "text": "t2", "source_refs": ["P0003"]}]},
    ]
}
DIRECTION = {
    "shots": [
        {"shot_id": "SH1", "scene_id": "SC1", "primary_beat_ids": ["B1"], "composition": "c1", "asset_ids": ["CHAR:P1", "BG:L1"]},
        {"shot_id": "SH2", "scene_id": "SC2", "primary_beat_ids": ["B2"], "composition": "c2", "asset_ids": ["CHAR:P1"]},
    ]
}
PARAGRAPHS = [{"id": "P0001", "text": "one"}, {"id": "P0002", "text": "two"}, {"id": "P0003", "text": "three"}]


def test_the_fixture_reply_matches_the_schema():
    assert staging_prompt.staging_schema_errors(staging_reply()) == []
    bad = staging_reply()
    bad["scene"]["shots"][0]["events"] = [{"verb": "teleport", "actor": "P1"}]
    assert staging_prompt.staging_schema_errors(bad)


def test_payload_holds_the_scene_its_shots_its_sheets_and_its_paragraphs():
    payload = rc3_staging.staging_payload(SCRIPT["scenes"][0], DIRECTION["shots"][:1], ASSETS, PARAGRAPHS, None)
    assert payload["scene"]["scene_id"] == "SC1" and payload["scene"]["beats"][0]["source_refs"] == ["P0001"]
    assert payload["shots"][0]["shot_id"] == "SH1" and payload["shots"][0]["composition"] == "c1"
    assert [a["asset_id"] for a in payload["assets"]] == ["CHAR:P1", "BG:L1"]  # P9 is not in the scene
    assert payload["source"] == [{"id": "P0001", "text": "one"}]
    assert payload["previous_state"] is None


@pytest.mark.asyncio
async def test_scenes_run_in_order_and_each_starts_where_the_last_ended():
    calls = []

    async def call_pass(payload, scene_id, attempt):
        calls.append((scene_id, attempt, copy.deepcopy(payload)))
        if scene_id == "SC1":
            return staging_reply("SC1", ("SH1",), outfit="pajamas")
        return staging_reply("SC2", ("SH2",), outfit="pajamas")

    graphs = await rc3_staging.stage_scenes(
        script=SCRIPT, direction=DIRECTION, assets=ASSETS, paragraphs=PARAGRAPHS, call_pass=call_pass,
        model={"provider": "gemini", "model": "m"},
    )

    assert [(c[0], c[1]) for c in calls] == [("SC1", 1), ("SC2", 1)]
    second_payload = calls[1][2]
    assert second_payload["previous_state"]["characters"]["P1"]["outfit"] == "pajamas"
    assert graphs["SC1"]["violations"] == [] and graphs["SC1"]["repaired"] is False
    assert graphs["SC2"]["model"] == {"provider": "gemini", "model": "m"}


@pytest.mark.asyncio
async def test_errors_go_back_once_for_repair():
    calls = []
    first = staging_reply("SC1", ("SH1",), events={"SH1": [open_door(), open_door()]})  # opened twice
    fixed = staging_reply("SC1", ("SH1",), events={"SH1": [open_door()]})

    async def call_pass(payload, scene_id, attempt):
        calls.append((attempt, payload))
        if scene_id == "SC2":
            return staging_reply("SC2", ("SH2",))
        return first if attempt == 1 else fixed

    graphs = await rc3_staging.stage_scenes(
        script=SCRIPT, direction=DIRECTION, assets=ASSETS, paragraphs=PARAGRAPHS, call_pass=call_pass
    )

    repair = calls[1][1]
    assert [v["code"] for v in repair["violations"]] == ["ALREADY_OPEN"]
    assert repair["previous_reply"] == first
    assert graphs["SC1"]["repaired"] is True and graphs["SC1"]["violations"] == []
    assert graphs["SC1"]["graph"] == fixed


@pytest.mark.asyncio
async def test_a_failed_repair_keeps_the_first_reply_and_its_violations():
    first = staging_reply("SC1", ("SH1",), events={"SH1": [open_door(), open_door()]})

    async def call_pass(payload, scene_id, attempt):
        if scene_id == "SC2":
            return staging_reply("SC2", ("SH2",))
        if attempt == 2:
            raise RuntimeError("provider down")
        return first

    graphs = await rc3_staging.stage_scenes(
        script=SCRIPT, direction=DIRECTION, assets=ASSETS, paragraphs=PARAGRAPHS, call_pass=call_pass
    )
    entry = graphs["SC1"]
    assert entry["graph"] == first and [v["code"] for v in entry["violations"]] == ["ALREADY_OPEN"]
    assert entry["repairError"] == "RuntimeError: provider down"


@pytest.mark.asyncio
async def test_a_failed_scene_is_recorded_and_the_next_starts_fresh():
    seen = {}

    async def call_pass(payload, scene_id, attempt):
        seen[scene_id] = payload
        if scene_id == "SC1":
            raise RuntimeError("schema")
        return staging_reply("SC2", ("SH2",))

    graphs = await rc3_staging.stage_scenes(
        script=SCRIPT, direction=DIRECTION, assets=ASSETS, paragraphs=PARAGRAPHS, call_pass=call_pass
    )
    assert graphs["SC1"]["graph"] is None and graphs["SC1"]["error"] == "RuntimeError: schema"
    assert seen["SC2"]["previous_state"] is None and graphs["SC2"]["graph"] is not None


# --- direction handler -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_with_the_gate_the_direction_carries_its_scene_graphs(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(handler.settings, "rc3_scene_graph_enabled", True)

    async def no_source(run):
        return [{"id": "SRC1", "text": "the source"}]

    monkeypatch.setattr(handler, "_source_paragraphs", no_source)
    await _process(env, [direction_reply(), staging_reply("SC1", ("SH1",))])

    doc = env.runs.doc
    assert doc["status"] == "ready"
    assert doc["sceneGraphDigest"] == doc["directionDigest"]
    entry = doc["sceneGraphs"]["SC1"]
    assert entry["graph"]["scene"]["scene_id"] == "SC1" and entry["error"] is None
    assert [c["stage"] for c in doc["calls"]] == ["rc3_direction", "rc3_staging"]
    staging_call = env.provider.calls[1]
    assert "continuity supervisor" in staging_call["system_instruction"]
    assert '"source": [{"id": "SRC1"' in staging_call["prompt"]
    assert sg.graph_is_current(doc)


@pytest.mark.asyncio
async def test_a_failed_staging_call_never_fails_the_direction(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(handler.settings, "rc3_scene_graph_enabled", True)

    async def no_source(run):
        return []

    monkeypatch.setattr(handler, "_source_paragraphs", no_source)
    await _process(env, [direction_reply(), RuntimeError("provider down")])

    doc = env.runs.doc
    assert doc["status"] == "ready" and doc.get("error") is None
    assert doc["sceneGraphs"]["SC1"]["error"].startswith("RunStoppedError")
    assert env.queue.failures == []


@pytest.mark.asyncio
async def test_without_the_gate_there_is_no_staging_call(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(handler.settings, "rc3_scene_graph_enabled", False)
    await _process(env, [direction_reply()])
    assert "sceneGraphs" not in env.runs.doc and len(env.provider.calls) == 1


def test_a_close_up_in_which_both_people_speak_keeps_both():
    """Paid test 2026-12-19: the proposal's close-up two-shot was drawn without the one who answers it."""
    from app.core import rc3_scene_graph, rc3_staging

    def shot(size="CU", depth="mid", line=True):
        return {"shot_id": "SH", "camera": {"size": size, "toward": "E"},
                "in_frame": [{"entity_id": "N", "screen": "left", "depth": depth},
                             {"entity_id": "E", "screen": "right", "depth": "mid"}],
                "performances": [{"entity_id": "E", "line": {"addressee": "N"}},
                                 {"entity_id": "N", "line": {"addressee": "E"} if line else None}]}

    def sizes(*shots):
        given = {"scene": {"shots": list(shots)}}
        before = repr(given)
        out = [s["camera"]["size"] for s in rc3_staging.speaking_two_shots(given)["scene"]["shots"]]
        assert repr(given) == before
        return out

    assert sizes(shot(), shot("ECU"), shot(depth="fore"), shot(line=False), shot("MS")) == ["MCU", "ECU", "CU", "CU", "MS"]
    state = {"characters": {i: {"present": True} for i in "NE"}}
    kept = rc3_staging.speaking_two_shots({"scene": {"shots": [shot()]}})["scene"]["shots"][0]
    assert [i["entity_id"] for i in rc3_scene_graph.first_frame_cast(state, kept)] == ["N", "E"]
    assert [i["entity_id"] for i in rc3_scene_graph.first_frame_cast(state, shot())] == ["E"]
    for odd in (None, [], {}, {"scene": None}, {"scene": {"shots": [None, {}]}}):
        assert rc3_staging.speaking_two_shots(odd) == odd
