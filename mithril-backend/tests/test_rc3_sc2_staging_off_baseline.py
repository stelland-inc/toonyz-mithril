"""SC-2 / E-01 (E12): the off-baseline of every v4 staging request, recorded on the base 86179f24a before any code of
the blocking prompt rules exists.

Each case runs the whole direction job: 03 is a fake reply, ``stage_scenes``, the v2 engine and the real ``call_stage``
run, and only the provider at the end is a recording fake. For every staging request the fixture holds the SHA-256 of
exactly what reaches the provider (model, system instruction, user text, response schema and the call options), and
of each part alone, so a difference names the part that moved.

The cases: two-person scenes with and without the direction reading's takes (``faces_seen`` on some shots, an empty
list on one, no take on others), an empty scene after them, a repair request, a one-person and a three-person scene,
and the PERFORMANCE / transitions / voice gates. Every RC3 / RC4 switch is pinned to its own default first, so neither
the shell nor an env file reaches a case.

The blocking prompt switch (SC-2), off, must leave every hash as recorded. Re-recording is only for a deliberate,
recorded change of a request: ``SC2_WRITE_OFF_BASELINE=1 pytest tests/test_rc3_sc2_staging_off_baseline.py``.
Offline and $0."""

from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.config import Settings
from app.core import rc3_scene_graph as sg
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_direction_generation as handler
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, graph, shot
from tests.test_rc3_direction_handler import direction_reply, env  # noqa: F401 - env is a fixture

FIXTURE = Path(__file__).parent / "fixtures" / "rc3_sc2_staging_off_baseline.json"
WRITE = os.environ.get("SC2_WRITE_OFF_BASELINE") == "1"

ROOMS = s.load("bible_rooms.json")
SCENES = {x["scene_id"]: x for x in s.load("script_scenes.json")}
PLACE = "L_HOST_STUDIO_APARTMENT"
NEIGHBOUR = "C_NEIGHBOUR_PRESENT"
PHONE = "I_HOST_PHONE"
V4 = ("rc3_scene_graph_enabled", "rc3_constrained_staging_enabled", "rc3_constrained_staging_v4_enabled",
      "rc3_state_v2_readers_enabled")
PERFORMANCE = ("rc3_performance_enabled", "rc3_transitions_enabled", "rc3_voice_performance_enabled")


def _beat(beat_id, kind, actors, text, refs):
    return {"beat_id": beat_id, "kind": kind, "actor_refs": list(actors), "text": text, "source_refs": list(refs)}


# One person alone in the apartment, and three people in it (no saved script has three in one scene).
SOLO = {"scene_id": "S10_SOLO", "location_ref": PLACE, "time_context": "밤", "beats": [
    _beat("S10_B01", "action", [HOST], "ba po ruloso vi hi.", ["P0035"]),
    _beat("S10_B02", "reaction", [HOST, PHONE], "vizeru hi ru rukaru.", ["P0036"]),
    _beat("S10_B03", "action", [HOST], "ba popomi mi ru.", ["P0038"]),
]}
TRIO = {"scene_id": "S11_TRIO", "location_ref": PLACE, "time_context": "직후", "beats": [
    _beat("S11_B01", "action", [NEIGHBOUR], "ne ka vi ru dojo.", ["P0040"]),
    _beat("S11_B02", "dialogue", [NEIGHBOUR, HOST], "ruru gepo, ka ne?", ["P0041"]),
    _beat("S11_B03", "reaction", [VISITOR], "ba fupo vi ne.", ["P0042"]),
    _beat("S11_B04", "action", [HOST, VISITOR, NEIGHBOUR], "futa vijoru fu so.", ["P0043"]),
    _beat("S11_B05", "reaction", [HOST], "vimine hi tagedi jo.", ["P0044"]),
]}
CUSTOM = {x["scene_id"]: x for x in (SOLO, TRIO)}


def _planned(shot_id, scene_id, beats, composition, assets=()):
    acting = [{"beat_id": b, "actor_ref": a, "note": "a held look"} for sc in (SOLO, TRIO) for x in sc["beats"]
              if x["beat_id"] in beats for b, a in [(x["beat_id"], x["actor_refs"][0])]]
    return {"shot_id": shot_id, "scene_id": scene_id, "primary_beat_ids": list(beats), "composition": composition,
            "camera_movement": "static", "focus": "face", "entry_state": None, "exit_state": None,
            "acting": acting, "asset_ids": list(assets)}


CUSTOM_SHOTS = {
    "S10_SOLO": [_planned("SH101", "S10_SOLO", ["S10_B01"], "MS"), _planned("SH102", "S10_SOLO", ["S10_B02"], "CU"),
                 _planned("SH103", "S10_SOLO", ["S10_B03"], "WS")],
    "S11_TRIO": [_planned("SH111", "S11_TRIO", ["S11_B01"], "WS"), _planned("SH112", "S11_TRIO", ["S11_B02"], "MS"),
                 _planned("SH113", "S11_TRIO", ["S11_B03"], "CU"), _planned("SH114", "S11_TRIO", ["S11_B04"], "WS"),
                 _planned("SH115", "S11_TRIO", ["S11_B05"], "CU")],
}


def _s04():
    return graph("S04_AFTER", [], [shot("SH040")])


S04 = {"scene_id": "S04_AFTER", "location_ref": PLACE, "time_context": "직후", "beats": []}
GRAPHS = {"S02_MEETING": s.ref_s02, "S03_WARNING": s.ref_s03, "S04_AFTER": _s04}


def _bad_s03():
    bad = s.ref_s03()
    bad["scene"]["shots"][0]["events"].append(s.ev("move", HOST, to="z_nowhere", refs=["P0074"]))
    return bad


def _unasked():
    out = s.ref_s03()
    out["scene"]["shots"][1]["events"].insert(0, s.ev("put_down", HOST, target="p_host_bag", refs=["P0084"]))
    return out


def _take(*faces):
    return {"path": "static", "reason": "a still look", "faces_seen": list(faces)}


# shot_id -> faces the take sees; None: the shot has no take at all.
PAIR_TAKES = {"SH004": [HOST], "SH005": [], "SH006": None, "SH007": [HOST, VISITOR], "SH009": [VISITOR],
              "SH010": [VISITOR], "SH012": [HOST, VISITOR]}
CUSTOM_TAKES = {"SH101": [HOST], "SH102": [HOST], "SH111": [NEIGHBOUR], "SH112": [NEIGHBOUR, HOST],
                "SH113": [VISITOR], "SH114": [HOST, VISITOR, NEIGHBOUR], "SH115": None}

CASES: dict[str, dict[str, Any]] = {
    "pair_no_reading": {"scenes": ("S02_MEETING", "S03_WARNING")},
    "pair_reading_faces": {"scenes": ("S02_MEETING", "S03_WARNING"), "takes": PAIR_TAKES},
    "pair_then_empty_scene": {"scenes": ("S02_MEETING", "S03_WARNING", "S04_AFTER"), "takes": PAIR_TAKES},
    "pair_repair": {"scenes": ("S02_MEETING", "S03_WARNING"), "takes": PAIR_TAKES,
                    "replies": {"S03_WARNING": [_bad_s03, _unasked]}},
    "solo_and_trio_no_reading": {"scenes": ("S10_SOLO", "S11_TRIO")},
    "solo_and_trio_reading_faces": {"scenes": ("S10_SOLO", "S11_TRIO"), "takes": CUSTOM_TAKES},
    "pair_performance_reading_faces": {"scenes": ("S02_MEETING", "S03_WARNING"), "takes": PAIR_TAKES,
                                       "gates": PERFORMANCE},
    # Review SC2-R-L6 (recorded on the 26febeee7 tree): the v1 paths, whose shared payload code SC-2 also touches.
    "v1_plain_reading_faces": {"scenes": ("S02_MEETING", "S03_WARNING"), "takes": PAIR_TAKES, "path": "plain"},
    "v1_constrained_reading_faces": {"scenes": ("S02_MEETING", "S03_WARNING"), "takes": PAIR_TAKES,
                                     "path": "constrained"},
}
PATHS = {"v4": V4, "constrained": ("rc3_scene_graph_enabled", "rc3_constrained_staging_enabled"),
         "plain": ("rc3_scene_graph_enabled",)}


def _sha(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _any_reply(_reply: Any) -> list[str]:
    return []


class _Quiet:
    """The recorder ``call_stage`` writes the call record to: nothing is stored, no cost is booked."""

    job = None

    async def record_call(self, **_kwargs):
        return None

    async def update(self, _fields):
        return None


class _Provider:
    """The provider at the end of ``call_stage``: records exactly what it is asked, answers the case's reply."""

    def __init__(self, sent: list[dict[str, Any]], scene_id: str, attempt: int, reply: Any):
        self.sent, self.scene_id, self.attempt, self.reply = sent, scene_id, attempt, reply

    async def generate_structured(self, model, prompt, response_schema, **kwargs):
        self.sent.append({"scene": self.scene_id, "attempt": self.attempt, "model": model, "user": prompt,
                          "schema": copy.deepcopy(response_schema), "system": kwargs.pop("system_instruction"),
                          "options": {k: kwargs[k] for k in sorted(kwargs) if k != "api_key"}})
        if self.reply is None:
            raise RuntimeError("no reply in the off-baseline")  # the scene fails; the chain goes on, as in production
        return copy.deepcopy(self.reply), SimpleNamespace(input_tokens=1, output_tokens=1, thinking_tokens=0,
                                                          total_tokens=2)


def pin_switches(monkeypatch, on=()) -> None:
    """Every RC3 / RC4 setting of the handler at its own default, the shell and env files left out, then ``on``."""
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    defaults = Settings(_env_file=None)
    for name in Settings.model_fields:
        if name.startswith(("rc3_", "rc4_")) and isinstance(getattr(defaults, name), bool):
            monkeypatch.setattr(handler.settings, name, getattr(defaults, name))
    for name in on:
        monkeypatch.setattr(handler.settings, name, True)


class Arranged:
    """The direction job for one case; ``sent`` is every staging request as the provider received it."""

    def __init__(self, env, monkeypatch, case: dict[str, Any], *, on=()):  # noqa: F811
        self.env, self.sent = env, []
        scenes = case["scenes"]
        env.runs.run["script"] = {"scenes": [S04 if sid == "S04_AFTER" else CUSTOM.get(sid) or SCENES[sid]
                                              for sid in scenes]}
        direction = {"shots": [x for sid in scenes for x in (
            copy.deepcopy(CUSTOM_SHOTS[sid]) if sid in CUSTOM_SHOTS
            else [{**y, "scene_id": sid} for y in sg._scene(GRAPHS[sid]())["shots"]])]}
        pin_switches(monkeypatch, (*PATHS[case.get("path", "v4")], *case.get("gates", ()), *on))
        monkeypatch.setattr(handler.rc3_direction, "link_asset_ids", lambda *a, **k: copy.deepcopy(direction))
        monkeypatch.setattr(handler.rc3_direction, "run_check_direction", lambda *a, **k: [])
        monkeypatch.setattr(handler.rc3_direction, "direction_payload", lambda run: {})
        self.direction_reply = direction_reply()
        takes = case.get("takes")
        if takes is not None:
            # A direction made with the reading: the model's reply carries each shot's take. Nothing of it is stubbed.
            env.runs.doc["directionReading"] = 3
            self.direction_reply = {"status": "ready", "issues": [], "reading": None, "payload": {"shots": [
                {"shot_id": x["shot_id"], "scene_id": x["scene_id"],
                 **({"take": _take(*takes[x["shot_id"]])} if takes.get(x["shot_id"]) is not None else {})}
                for x in direction["shots"]]}}
            monkeypatch.setattr(handler.rc3_direction_editor, "shot_rules", lambda doc: False)  # keeps these ids
        replies = {sid: [GRAPHS[sid]] for sid in scenes if sid in GRAPHS}
        replies.update(case.get("replies") or {})

        async def bible(project_id):
            return copy.deepcopy(ROOMS), False

        async def opening(project_id):
            return None

        async def call_stage(recorder, **kwargs):
            if kwargs["stage"] == "rc3_direction":
                return copy.deepcopy(self.direction_reply)
            scene_id, attempt = kwargs["file_name"][len("03s_staging_"):-len(".json")].rsplit("_a", 1)
            answers = replies.get(scene_id) or []
            reply = answers[int(attempt) - 1]() if int(attempt) <= len(answers) else None
            provider = _Provider(self.sent, scene_id, int(attempt), reply)
            # The fixtures' replies are minimal engine graphs, not full schema replies, so the reply check is skipped:
            # the check is applied to a reply after the request was sent, and is no part of the request.
            return await rc3_calls.call_stage(_Quiet(), **{**kwargs, "provider": provider, "validator": _any_reply})

        monkeypatch.setattr(handler, "_bible_room_read", bible)
        monkeypatch.setattr(handler, "_opening_state", opening)
        monkeypatch.setattr(handler, "call_stage", call_stage)

    async def run(self):
        self.env.provider = None  # 03 is the fake reply above; only staging reaches a (recording) provider
        return await handler.process_rc3_direction("dir-1")

    def hashes(self) -> list[dict[str, str]]:
        return [{"scene": x["scene"], "attempt": x["attempt"], "system": _sha(x["system"]), "user": _sha(x["user"]),
                 "schema": _sha(x["schema"]), "options": _sha({"model": x["model"], **x["options"]}),
                 "request": _sha({k: x[k] for k in ("model", "system", "user", "schema", "options")})}
                for x in self.sent]


def recorded() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


async def requests_of(env, monkeypatch, name: str, *, on=()) -> tuple[list[dict[str, str]], Arranged]:  # noqa: F811
    job = Arranged(env, monkeypatch, CASES[name], on=on)
    result = await job.run()
    assert result["status"] == "completed", result
    return job.hashes(), job


@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(CASES))
async def test_every_v4_staging_request_is_byte_identical_to_the_off_baseline(env, monkeypatch, name):  # noqa: F811
    got, job = await requests_of(env, monkeypatch, name)
    assert got, "the case sent no staging request"
    assert all("faces_seen" not in x for sent in job.sent for x in json.loads(sent["user"])["shots"])
    if WRITE:
        data = recorded() if FIXTURE.exists() else {"base": "86179f24a", "cases": {}}
        data["cases"][name] = got
        FIXTURE.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        return
    assert got == recorded()["cases"][name]


def test_the_baseline_covers_what_it_says():
    """Every case recorded; several shots and scenes; a repair; one, two and three people; takes with faces."""
    cases = recorded()["cases"]
    assert set(cases) == set(CASES)
    assert any(x["attempt"] == 2 for x in cases["pair_repair"])
    assert {x["scene"] for x in cases["pair_then_empty_scene"]} == {"S02_MEETING", "S03_WARNING", "S04_AFTER"}
    assert [x["scene"] for x in cases["solo_and_trio_reading_faces"]] == ["S10_SOLO", "S11_TRIO"]
    assert len({x["system"] for x in cases["pair_reading_faces"] + cases["pair_performance_reading_faces"]}) == 2
    assert len({x["schema"] for x in cases["pair_reading_faces"] + cases["pair_performance_reading_faces"]}) == 2
    assert {x["system"] for x in cases["v1_plain_reading_faces"]}.isdisjoint({x["system"] for x in cases["pair_reading_faces"]})
    assert {x["system"] for x in cases["v1_constrained_reading_faces"]}.isdisjoint(
        {x["system"] for x in cases["pair_reading_faces"] + cases["v1_plain_reading_faces"]})
    people = {sid: {a for b in scene["beats"] for a in b["actor_refs"] if a.startswith("C_")}
              for sid, scene in {**SCENES, **CUSTOM}.items()}
    assert {len(people[sid]) for sid in ("S10_SOLO", "S02_MEETING", "S11_TRIO")} == {1, 2, 3}
    assert any(PAIR_TAKES.values()) and any(v == [] for v in PAIR_TAKES.values()) and None in PAIR_TAKES.values()
