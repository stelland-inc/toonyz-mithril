"""E-04 (S3-206, S3-110): the off-baseline of every Direction (03), staging and storyboard (05) request, recorded on the
base ``93c174340`` before any code of E-04 exists.

Each case runs a whole job: the direction job (03, then the staging pass) or the storyboard job (05). Only the provider
at the end of the real ``rc3_calls.call_stage`` is a recording fake; the templates, payload builders, staging engine and
every handler step run as in production. For every request the fixture holds the SHA-256 of exactly what reaches the
provider (model, system instruction, user text, response schema and the call options) and of each part alone, so a
difference names the part that moved.

The cases cover the paths E-04 touches: the v4 staging path with a repair, with the direction reading's takes and the
SC-2 blocking rules, with E-02's source paragraphs, with the PERFORMANCE gates; the v1 constrained path; Direction alone
(no staging); and the storyboard with and without the room block. Each is run with the Step 3 records closed and, where
it matters, **open with a real package built** (the QA-S1 episode of ``tests/rc4_e04_support.py``, with approved
behaviour facts and outfits for the scenes' people): the package exists and is stored (E-03), and must still reach no
request while E-04's switch is off. Every RC3 / RC4 switch is pinned to its own default first, so neither the shell nor
an env file reaches a case.

E-04's switch, off, must leave every hash as recorded. Re-recording is only for a deliberate, recorded change of a
request: ``E04_WRITE_OFF_BASELINE=1 pytest tests/test_rc4_e04_planning_off_baseline.py``. Offline and $0.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.core import rc3_scene_graph as sg
from app.models.job import JobStatus
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_direction_generation as handler
from app.workers.handlers import rc3_storyboard_generation as storyboard_handler
from tests import rc4_e04_support as w
from tests.rc4_direction_source_cases import BLOCKED
from tests.test_rc3_direction_handler import FakeQueue, _assets, direction_reply, env  # noqa: F401 - env is a fixture
from tests.test_rc3_sc2_staging_off_baseline import (
    GRAPHS, PAIR_TAKES, PATHS, PERFORMANCE, SCENES, _bad_s03, _take, _unasked, pin_switches)

FIXTURE = Path(__file__).parent / "fixtures" / "rc4_e04_planning_off_baseline.json"
WRITE = os.environ.get("E04_WRITE_OFF_BASELINE") == "1"
BASE = "93c174340+pd-prompts-a20735f0f"  # re-recorded at the 2026-12-05 sandbox sync: only the PD's 2026-12-04 prompt text and versions moved
# 12-18 (Gemini 4 Neon, 2b6443b9d): re-recorded on 2b6443b9d, where Direction (03, its editor and staging) is fixed
# on gemini-4-neon whatever the run's model; only the model of those requests moved (and the hashes holding it).
BASE = f"{BASE}+neon-2b6443b9d"

ALL_SCENES = ("S02_MEETING", "S03_WARNING", "E4_S1", "E4_S2")
# Every shot of the E-04 scenes gets a take; the SC-2 pair keeps SC-2's takes.
TAKES = {**PAIR_TAKES, "SH401": ["C_HAYUN"], "SH402": ["C_MIRA", "C_HAYUN"], "SH411": ["C_HAYUN"],
         "SH412": ["C_DOGYEOM"]}

DIRECTION_CASES: dict[str, dict[str, Any]] = {
    "v4_records_off": {"records": False},
    "v4_records_on": {"records": True},
    "v4_repair_records_on": {"records": True, "replies": {"S03_WARNING": [_bad_s03, _unasked]}},
    "v4_reading_blocking_records_on": {"records": True, "takes": TAKES, "gates": ("rc3_blocking_prompt_enabled",)},
    "v4_source_records_on": {"records": True, "gates": ("rc4_direction_source_paragraphs_enabled",)},
    "v4_performance_records_on": {"records": True, "takes": TAKES, "gates": PERFORMANCE},
    "v1_constrained_records_on": {"records": True, "path": "constrained"},
    "direction_only_records_on": {"records": True, "path": None},
}
STORYBOARD_CASES: dict[str, dict[str, Any]] = {
    "storyboard_records_off": {"records": False},
    "storyboard_records_on": {"records": True},
    "storyboard_room_records_on": {"records": True, "gates": ("rc3_room_rules_enabled",)},
}
ROOM_SETS = {w.PLACE: {"name": "studio apartment", "fixed_elements": ["single bed", "desk", "front door"]}}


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
    """The provider at the end of ``call_stage``: records exactly what it is asked, answers the given reply."""

    def __init__(self, sent: list[dict[str, Any]], stage: str, scene: str | None, attempt: int, reply: Any):
        self.sent, self.stage, self.scene, self.attempt, self.reply = sent, stage, scene, attempt, reply

    async def generate_structured(self, model, prompt, response_schema, **kwargs):
        self.sent.append({"stage": self.stage, "scene": self.scene, "attempt": self.attempt, "model": model,
                          "user": prompt, "schema": copy.deepcopy(response_schema),
                          "system": kwargs.pop("system_instruction"),
                          "options": {k: kwargs[k] for k in sorted(kwargs) if k != "api_key"}})
        if self.reply is None:
            raise RuntimeError("no reply in the off-baseline")  # the scene fails; the chain goes on, as in production
        return copy.deepcopy(self.reply), SimpleNamespace(input_tokens=1, output_tokens=1, thinking_tokens=0,
                                                          total_tokens=2)


def hashes(sent: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"stage": x["stage"], "scene": x["scene"], "attempt": x["attempt"], "system": _sha(x["system"]),
             "user": _sha(x["user"]), "schema": _sha(x["schema"]), "options": _sha({"model": x["model"], **x["options"]}),
             "request": _sha({k: x[k] for k in ("model", "system", "user", "schema", "options")})} for x in sent]


def open_records(monkeypatch, settings: Any, records: bool) -> None:
    """The Step 3 records (with the foundation switch) and the project's opt-in, open or closed."""
    monkeypatch.setattr(settings, "rc3_step3_foundation_enabled", records)
    monkeypatch.setattr(settings, "rc3_step3_records_enabled", records)
    monkeypatch.setattr(settings, "rc3_step3_records_projects_csv", w.PROJECT_ID if records else "")


def _direction_shots(scenes: tuple[str, ...]) -> list[dict[str, Any]]:
    return [x for sid in scenes for x in (
        copy.deepcopy(w.E4_SHOTS[sid]) if sid in w.E4_SHOTS
        else [{**y, "scene_id": sid} for y in sg._scene(GRAPHS[sid]())["shots"]])]


class DirectionJob:
    """The direction job for one case; ``sent`` is every 03 and staging request as the provider received it."""

    def __init__(self, env, monkeypatch, case: dict[str, Any], *, on=(), world: str = "main",  # noqa: F811
                 access: bool = True, project_id: str = w.PROJECT_ID):
        self.env, self.sent, self.puts, self.checks, self.reads = env, [], [], [], []
        scenes = case.get("scenes", ALL_SCENES)
        env.job.project_id, env.job.user_id = project_id, w.USER
        env.runs.run["script"] = {"scenes": [copy.deepcopy(w.E4_SCENES.get(sid) or SCENES[sid]) for sid in scenes]}
        env.runs.run["source"] = w.source()
        direction = {"shots": _direction_shots(scenes)}
        path = case.get("path", "v4")
        pin_switches(monkeypatch, (*(PATHS[path] if path else ()), *case.get("gates", ()), *on))
        open_records(monkeypatch, handler.settings, case["records"])
        monkeypatch.setattr(handler.rc3_direction, "link_asset_ids", lambda *a, **k: copy.deepcopy(direction))
        monkeypatch.setattr(handler.rc3_direction, "run_check_direction", lambda *a, **k: [])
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
        self.store = w.Store(w.world(world))

        async def bible(project_id):
            from tests.test_rc3_sc2_staging_off_baseline import ROOMS
            return copy.deepcopy(ROOMS), False

        async def opening(project_id):
            return None

        async def download(key):
            self.reads.append(key)
            if key != w.SOURCE_KEY:
                raise FileNotFoundError(key)
            return w.SOURCE_TEXT

        async def has_project_access(project_id, user):
            self.checks.append((project_id, user.uid))
            return access

        async def put_package(project_id, run_id, direction_id, doc):
            self.puts.append((project_id, run_id, direction_id, copy.deepcopy(doc)))

        async def call_stage(recorder, **kwargs):
            if kwargs["stage"] == "rc3_direction":
                provider = _Provider(self.sent, "03", None, 1, self.direction_reply)
            else:
                scene_id, attempt = kwargs["file_name"][len("03s_staging_"):-len(".json")].rsplit("_a", 1)
                answers = replies.get(scene_id) or []
                reply = answers[int(attempt) - 1]() if int(attempt) <= len(answers) else None
                provider = _Provider(self.sent, "staging", scene_id, int(attempt), reply)
            # The fixtures' replies are minimal, not full schema replies, so the reply check is skipped: the check is
            # applied to a reply after the request was sent, and is no part of the request.
            return await rc3_calls.call_stage(_Quiet(), **{**kwargs, "provider": provider, "validator": _any_reply})

        from app.services import rc3_direction_step3

        monkeypatch.setattr(rc3_direction_step3, "put_package", put_package)
        monkeypatch.setattr(handler, "_bible_room_read", bible)
        monkeypatch.setattr(handler, "_opening_state", opening)
        monkeypatch.setattr(handler, "call_stage", call_stage)
        monkeypatch.setattr(handler, "download_text_object", download)
        monkeypatch.setattr(handler, "has_project_access", has_project_access)
        monkeypatch.setattr(handler, "_step3_store", lambda: self.store)

    async def run(self) -> dict[str, Any]:
        self.env.provider = None  # every call goes through ``call_stage`` above, to a recording provider
        return await handler.process_rc3_direction("dir-1")


class _StoryboardRuns:
    """The run service of the storyboard job: one run, its direction and the storyboard document."""

    def __init__(self, run: dict[str, Any], direction_doc: dict[str, Any], storyboard_doc: dict[str, Any]):
        self.run, self.direction, self.storyboard, self.writes = run, direction_doc, storyboard_doc, []

    async def get_run(self, project_id, run_id):
        return copy.deepcopy(self.run)

    async def get_direction(self, project_id, run_id, direction_id):
        return copy.deepcopy(self.direction)

    async def get_storyboard(self, project_id, run_id, direction_id, storyboard_id):
        return copy.deepcopy(self.storyboard)

    async def update_storyboard(self, project_id, run_id, direction_id, storyboard_id, fields):
        self.writes.append(copy.deepcopy(fields))

    async def list_identity_records(self, project_id):
        return []


class StoryboardJob:
    """The storyboard (05) job for one case; ``sent`` is its one 05 request as the provider received it."""

    def __init__(self, monkeypatch, case: dict[str, Any], *, on=(), world: str = "main", access: bool = True,
                 project_id: str = w.PROJECT_ID, identity: Any = None):
        self.sent, self.checks, self.reads = [], [], []
        # E-04c: the package the direction stored (None: none stored), and each read of it.
        self.stored: Any = None
        self.stored_reads: list[tuple[str, str, str]] = []
        scenes = case.get("scenes", ("S02_MEETING", "E4_S1", "E4_S2"))
        script = {"scenes": [copy.deepcopy(w.E4_SCENES.get(sid) or SCENES[sid]) for sid in scenes]}
        run = {"brief": {"package_version": "RC3"}, "storyPack": {"entities": [], "locations": [], "events": [],
                                                                    "unknowns": []},
               "script": script, "views": {"story": "story text", "scriptDigest": "sd"},
               "model": {"provider": "gemini", "model": "gemini-test-pro"}, "approval": {"scriptDigest": "sd"},
               "source": w.source()}
        direction_doc = {"status": "approved", "direction": {"shots": _direction_shots(scenes)}, "assets": _assets(),
                         "directionDigest": "dd", "scriptDigest": "sd"}
        storyboard_doc = {"status": "running", "directionDigest": "dd"}
        self.job = SimpleNamespace(id="sb-1", project_id=project_id, rc3_run_id="run-1", rc3_direction_id="dir-1",
                                   status=JobStatus.PENDING, cancellation_requested=False, user_id=w.USER)
        self.runs = _StoryboardRuns(run, direction_doc, storyboard_doc)
        if identity is not None:
            self.runs.list_identity_records = identity
        self.queue = FakeQueue(self.job)
        self.store = w.Store(w.world(world))
        pin_switches(monkeypatch, (*case.get("gates", ()), *on))
        open_records(monkeypatch, storyboard_handler.settings, case["records"])

        class Provider:
            async def generate_structured(inner, model, prompt, response_schema, **kwargs):
                return await _Provider(self.sent, "05", None, 1, BLOCKED).generate_structured(
                    model, prompt, response_schema, **kwargs)

        async def room_sets_for(runs, project_id, direction_doc):
            return copy.deepcopy(ROOM_SETS)

        async def unchanged(*_a, **_k):
            return False

        async def download(key):
            self.reads.append(key)
            if key != w.SOURCE_KEY:
                raise FileNotFoundError(key)
            return w.SOURCE_TEXT

        async def has_project_access(project_id, user):
            self.checks.append((project_id, user.uid))
            return access

        from app.services import rc4_render_pins

        monkeypatch.setattr(storyboard_handler, "get_job_queue_service", lambda: self.queue)
        monkeypatch.setattr(storyboard_handler, "get_rc3_run_service", lambda: self.runs)
        monkeypatch.setattr(storyboard_handler, "get_llm_provider", lambda provider_id: Provider())
        monkeypatch.setattr(storyboard_handler, "bind_job_context", lambda job: None)
        monkeypatch.setattr(storyboard_handler.rc3_places_service, "room_sets_for", room_sets_for)
        monkeypatch.setattr(storyboard_handler, "script_changed_since", unchanged)
        monkeypatch.setattr(storyboard_handler, "direction_changed_since", unchanged)
        monkeypatch.setattr(storyboard_handler.settings, "gemini_api_key", "key")
        monkeypatch.setattr(rc3_calls, "upload_json_object", self._upload)
        monkeypatch.setattr(rc3_calls, "book_rc3_cost", self._book)
        monkeypatch.setattr(rc4_render_pins, "download_text_object", download)
        monkeypatch.setattr(rc4_render_pins, "_store", lambda: self.store)
        # E-04's own seam, where it exists (absent on the base, where nothing calls it).
        monkeypatch.setattr(storyboard_handler, "has_project_access", has_project_access, raising=False)

        async def get_package(project_id, run_id, direction_id):
            self.stored_reads.append((project_id, run_id, direction_id))
            return copy.deepcopy(self.stored)

        from app.services import rc3_direction_step3

        # E-04c's read of the direction's stored package (absent before E-04c), never the real Firestore client.
        monkeypatch.setattr(rc3_direction_step3, "get_package", get_package, raising=False)

    @staticmethod
    async def _upload(key, payload, **_):
        return None

    @staticmethod
    async def _book(*_a, **_k):
        return None

    async def run(self) -> dict[str, Any]:
        return await storyboard_handler.process_rc3_storyboard("sb-1")


def recorded() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


async def direction_requests(env, monkeypatch, name: str, **kw) -> tuple[list[dict[str, Any]], DirectionJob]:  # noqa: F811
    job = DirectionJob(env, monkeypatch, DIRECTION_CASES[name], **kw)
    result = await job.run()
    assert result["status"] == "completed", result
    return hashes(job.sent), job


async def storyboard_requests(monkeypatch, name: str, **kw) -> tuple[list[dict[str, Any]], StoryboardJob]:
    job = StoryboardJob(monkeypatch, STORYBOARD_CASES[name], **kw)
    result = await job.run()
    assert result["status"] == "completed", result
    return hashes(job.sent), job


def _write(name: str, got: list[dict[str, Any]]) -> None:
    data = recorded() if FIXTURE.exists() else {"base": BASE, "cases": {}}
    data["cases"][name] = got
    FIXTURE.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(DIRECTION_CASES))
async def test_every_direction_and_staging_request_is_byte_identical_to_the_off_baseline(env, monkeypatch, name):  # noqa: F811
    got, job = await direction_requests(env, monkeypatch, name)
    assert got and got[0]["stage"] == "03"
    if DIRECTION_CASES[name]["records"]:
        assert job.store.calls == [f"projects/{w.PROJECT_ID}"] and job.puts, "the package was built and stored"
    else:
        assert job.store.calls == [] and job.puts == []
    if WRITE:
        _write(name, got)
        return
    assert got == recorded()["cases"][name]


@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(STORYBOARD_CASES))
async def test_every_storyboard_request_is_byte_identical_to_the_off_baseline(monkeypatch, name):
    got, job = await storyboard_requests(monkeypatch, name)
    assert [x["stage"] for x in got] == ["05"]
    if WRITE:
        _write(name, got)
        return
    assert got == recorded()["cases"][name]


def test_the_baseline_covers_what_it_says():
    """Every case recorded on the base; 03 and staging in one job; a repair; the reading, blocking, source, performance,
    v1 and Direction-alone arms; the storyboard with and without the room block; and the package open in each arm."""
    data = recorded()
    cases = data["cases"]
    assert data["base"] == BASE
    # MC-1 / E04-R-M4: SC-2b changed the blocking template; only that arm was re-recorded, on the integration that
    # holds SC-2b and none of E-04's code (141f0312a). Every other arm is as recorded on the base.
    # CD-104 (2026-12-08): the 03 reading template changed (the watcher rule); the two arms that send it were re-recorded,
    # with E-04's switch off, and only their 03 call's system text and prompt version moved.
    cd104 = {"on": "082ace45b + CD-104", "reason": data["rerecorded"]["v4_performance_records_on"]["reason"]}
    assert data["rerecorded"] == {
        "v4_reading_blocking_records_on": {
            "on": "141f0312a", "without": "E-04's code", "reason": data["rerecorded"]["v4_reading_blocking_records_on"]["reason"],
            "cd104": cd104},
        "v4_performance_records_on": {**cd104, "without": "E-04's switch"}}
    assert set(cases) == {*DIRECTION_CASES, *STORYBOARD_CASES}
    assert any(x["attempt"] == 2 for x in cases["v4_repair_records_on"])
    v4 = cases["v4_records_on"]
    assert [x["stage"] for x in v4][0] == "03" and {x["scene"] for x in v4 if x["stage"] == "staging"} == set(ALL_SCENES)
    assert [x["stage"] for x in cases["direction_only_records_on"]] == ["03"]
    # Records closed and open: the same requests on the base (the package reached nothing before E-04).
    assert cases["v4_records_off"] == cases["v4_records_on"]
    assert cases["storyboard_records_off"] == cases["storyboard_records_on"]
    # Each arm is its own system text for 03 or staging, so a planning block appended to any of them is seen.
    systems_03 = {name: cases[name][0]["system"] for name in DIRECTION_CASES}
    assert len({systems_03[n] for n in ("v4_records_on", "v4_reading_blocking_records_on", "v4_source_records_on")}) == 3
    staging = {name: {x["system"] for x in cases[name] if x["stage"] == "staging"} for name in DIRECTION_CASES}
    assert len({frozenset(staging[n]) for n in ("v4_records_on", "v4_reading_blocking_records_on",
                                                 "v4_performance_records_on", "v1_constrained_records_on")}) == 4
    assert cases["storyboard_records_on"][0]["system"] != cases["storyboard_room_records_on"][0]["system"]
