"""Production overhaul (2026-12-18): the Story Reasoning review after Direction (``rc4_story_reasoning_review`` and its
hook in the Direction handler). Mocked provider only: no network, no paid call. Invented data."""

from __future__ import annotations

import asyncio
import copy
import json
from types import SimpleNamespace

import pytest

from app.core import rc3_direction as core
from app.core import rc4_story_reasoning_review as review
from app.core.model_routing import NEON
from app.models.job import JobStatus
from app.prompts.rc3 import contracts
from app.prompts.rc4_story_reasoning import ACTIVE_RC4_STORY_REASONING_PROMPT, reply_schema
from app.providers.llm.base import Usage, attempts_list, now_iso, record_attempt
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_direction_generation as handler

TESTS = contracts.ROOT / "tests"
SCRIPT = json.loads((TESTS / "script_fixture.json").read_text(encoding="utf-8"))
DIRECTION = json.loads((TESTS / "direction_fixture.json").read_text(encoding="utf-8"))
BEATS = {b["beat_id"] for s in SCRIPT["scenes"] for b in s["beats"]}
SHOTS = [s["shot_id"] for s in DIRECTION["shots"]]

APPROVED = {
    "places": [{"place": "L1", "name": "Alley", "backgrounds": ["BG:L1"],
                "doorways": [{"label": "back door", "kind": "door", "opens": "into this room", "leadsTo": "kitchen"}],
                "objects": ["a red lantern"]}],
    "people_by_scene": [{"scene_id": "SC1", "people": [{"ids": ["P1"], "look": "short black hair, grey coat"}]}],
}

# Fields a later stage, the raw source, another episode or an earlier review would add; none may reach the review.
LEAKS = {
    "run": {"storyboards": ["FUTURE_STORYBOARD"], "sourceText": "FUTURE_SOURCE", "nextEpisode": {"x": "FUTURE_EP2"},
            "frames": ["FUTURE_FRAME"], "approval": {"scriptDigest": "sd", "note": "FUTURE_APPROVAL"}},
    "doc": {"storyboard": "FUTURE_BOARD", "reading": {"note": "FUTURE_READING"}, "keyframes": ["FUTURE_KEY"],
            "storyReasoning": {"issues": [{"why": "FUTURE_OLD_REVIEW"}]}, "sceneGraphs": {"SC1": "FUTURE_GRAPH"}},
}


def _run():
    return {
        "brief": {"package_version": "RC3", "target_duration_sec": 30, "purpose": "series_regular"},
        "storyPack": {"entities": [{"entity_id": "P1", "display_name": "Mina", "facts": "calm, never shouts",
                                    "source_refs": ["SRC1"]}],
                      "locations": [], "events": [{"event_id": "E1", "cause": "c", "result": "r",
                                                   "knowledge_state": "only Mina knows", "source_refs": ["SRC1"]}],
                      "unknowns": []},
        "script": copy.deepcopy(SCRIPT),
        "views": {"story": "story text", "screenplay": "s", "scriptDigest": "sd"},
        "model": {"provider": "gemini", "model": "gemini-test-pro"},
        "approval": {"scriptDigest": "sd"},
    }


def _assets():
    return core.build_assets(
        [{"id": "d1", "name": "P1", "category": "character", "designSheetImageRef": "https://cdn/p1.png"}],
        [{"id": "b1", "name": "Alley", "matchedLocationId": "L1", "partIndex": 0,
          "angles": [{"angle": "front", "imageRef": "https://cdn/a.png"}]}],
    )["assets"]


def direction_reply():
    return {"status": "ready", "payload": copy.deepcopy(DIRECTION), "issues": []}


def review_reply(issues=None, verdict="fix_required"):
    return {"verdict": verdict, "issues": issues if issues is not None else [
        {"code": "KNOWLEDGE_LEAK", "severity": "critical", "refs": ["B2", SHOTS[0]], "introducedAt": "direction",
         "why": "She asks for help before she sees the danger.", "fix": "Show B1 before B2.", "factRefs": []},
    ]}


class FakeProvider:
    def __init__(self, replies, name="gemini"):
        self.replies = list(replies)
        self.calls = []
        self.name = name

    async def generate_structured(self, model, prompt, response_schema, **kwargs):
        self.calls.append({"model": model, "prompt": prompt, "schema": response_schema, **kwargs})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if callable(reply):
            return await reply(model, kwargs)
        return copy.deepcopy(reply), Usage(10, 20, 30)


class FakeQueue:
    def __init__(self, job):
        self.job = job
        self.statuses = []
        self.failures = []

    async def get_job(self, job_id):
        return self.job

    async def update_job_status(self, job_id, status, **kwargs):
        self.statuses.append(status)

    async def fail_job(self, job_id, code, message, retryable=False):
        self.failures.append((code, message))


class FakeRuns:
    def __init__(self):
        self.run = _run()
        self.doc = {"assets": _assets(), "status": "running"}
        self.writes = []
        self.enforcement = None

    async def get_run(self, project_id, run_id):
        return self.run

    async def get_continuity_enforcement(self):
        return self.enforcement

    async def get_direction(self, project_id, run_id, direction_id):
        return self.doc

    async def update_direction(self, project_id, run_id, direction_id, fields):
        self.writes.append(copy.deepcopy(fields))
        self.doc.update(fields)


@pytest.fixture
def env(monkeypatch):
    uploads = {}

    async def fake_upload(key, payload, **_):
        uploads[key] = payload

    job = SimpleNamespace(id="dir-1", project_id="proj-1", rc3_run_id="run-1", status=JobStatus.PENDING,
                          cancellation_requested=False)
    queue = FakeQueue(job)
    runs = FakeRuns()
    state = SimpleNamespace(job=job, queue=queue, runs=runs, uploads=uploads, provider=None, approved=None)

    async def approved_facts(runs_, project_id, run_id):
        return state.approved

    async def no_plan(project_id, run_id):
        return None

    monkeypatch.setattr(handler, "get_job_queue_service", lambda: queue)
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(rc3_calls, "upload_json_object", fake_upload)
    monkeypatch.setattr(handler, "bind_job_context", lambda job: None)
    monkeypatch.setattr(handler, "get_llm_provider", lambda provider_id: state.provider)
    # ask_stage takes the routed provider from app.providers.llm when the route differs from the run's.
    monkeypatch.setattr("app.providers.llm.get_llm_provider", lambda provider_id: state.provider)
    monkeypatch.setattr(handler.settings, "gemini_api_key", "key")
    monkeypatch.setattr(handler.settings, "rc3_story_reasoning_enabled", True)
    monkeypatch.setattr(handler, "_approved_facts", approved_facts)
    monkeypatch.setattr("app.services.rc4_continuity.source.load", no_plan)
    return state


async def _process(env, replies):
    env.provider = FakeProvider(replies)
    return await handler.process_rc3_direction("dir-1")


# ------------------------------------------------------------------------------------------------- switch and route


@pytest.mark.asyncio
async def test_switch_off_makes_no_call_and_writes_no_field(env, monkeypatch):
    monkeypatch.setattr(handler.settings, "rc3_story_reasoning_enabled", False)
    result = await _process(env, [direction_reply()])
    assert result["status"] == "completed"
    assert len(env.provider.calls) == 1  # 03 only
    assert review.FIELD not in env.runs.doc
    assert not any(review.FIELD in w for w in env.runs.writes)


@pytest.mark.asyncio
async def test_review_runs_after_direction_on_neon_and_is_stored(env):
    result = await _process(env, [direction_reply(), review_reply()])
    assert result["status"] == "completed" and result["direction_status"] == "ready"
    assert len(env.provider.calls) == 2
    call = env.provider.calls[1]
    assert call["model"] == NEON  # the route the call used
    assert call["meta"] == {"stage": review.STAGE, "prompt_version": ACTIVE_RC4_STORY_REASONING_PROMPT.version}
    assert call["system_instruction"] == ACTIVE_RC4_STORY_REASONING_PROMPT.render()
    stored = env.runs.doc[review.FIELD]
    assert stored["status"] == "ok"
    assert stored["model"] == {"provider": "gemini", "model": NEON}
    assert stored["promptVersion"] == "rc4_story_reasoning@v1"
    assert stored["verdict"] == "fix_required" and stored["criticalCount"] == 1
    assert stored["issues"][0]["code"] == "KNOWLEDGE_LEAK"
    assert stored["directionDigest"] == env.runs.doc["directionDigest"]
    assert stored["costRef"]["ledgerTask"] == review.STAGE
    assert stored["costRef"]["s3Key"].endswith(review.FILE_NAME)
    # Recorded in the direction's one calls list, after 03; the direction itself is not touched by the review.
    assert [c["stage"] for c in env.runs.doc["calls"]] == ["rc3_direction", review.STAGE]
    assert env.runs.doc["status"] == "ready"
    assert env.runs.doc["checkErrors"] == []  # advice only: a critical issue never becomes a blocking error


@pytest.mark.asyncio
async def test_an_anthropic_run_is_reviewed_on_neon_too(env, monkeypatch):
    env.runs.run["model"] = {"provider": "anthropic", "model": "claude-x"}
    gemini = FakeProvider([direction_reply(), review_reply()])

    class Refuses:
        async def generate_structured(self, *args, **kwargs):
            raise AssertionError("the review must not run on the run's provider")

    monkeypatch.setattr(handler, "get_llm_provider", lambda provider_id: Refuses())
    monkeypatch.setattr("app.providers.llm.get_llm_provider",
                        lambda provider_id: gemini if provider_id == "gemini" else Refuses())
    result = await handler.process_rc3_direction("dir-1")
    assert result["status"] == "completed"
    assert [c["model"] for c in gemini.calls] == [NEON, NEON]
    assert env.runs.doc[review.FIELD]["model"] == {"provider": "gemini", "model": NEON}


def test_the_stage_is_routed_as_story_reasoning():
    assert rc3_calls.RC3_STAGE_TASKS[review.STAGE] == review.TASK
    route = rc3_calls.stage_route(review.STAGE, "openai", "gpt-6.2-sol", review.TASK)
    assert (route.provider, route.model) == ("gemini", NEON)


# ------------------------------------------------------------------------------------------------- fail-open


@pytest.mark.asyncio
async def test_a_provider_error_is_recorded_and_never_fails_the_direction(env):
    result = await _process(env, [direction_reply(), RuntimeError("503 unavailable")])
    assert result["status"] == "completed" and result["direction_status"] == "ready"
    assert env.queue.failures == []
    assert env.queue.statuses[-1] == JobStatus.COMPLETED
    stored = env.runs.doc[review.FIELD]
    assert (stored["status"], stored["reason"], stored["issues"], stored["verdict"]) == ("failed", "call_failed", [],
                                                                                         None)
    assert env.runs.doc["status"] == "ready" and "error" not in env.runs.doc
    assert env.runs.doc["calls"][-1]["status"] == "failed"  # the failed call is still recorded


@pytest.mark.asyncio
async def test_a_timeout_is_recorded_and_never_fails_the_direction(env, monkeypatch):
    monkeypatch.setattr(review, "TIMEOUT_SEC", 0.01)

    async def slow(model, kwargs):
        await asyncio.sleep(1)
        return review_reply(), Usage(1, 1, 1)

    result = await _process(env, [direction_reply(), slow])
    assert result["status"] == "completed"
    assert env.runs.doc[review.FIELD]["reason"] == "timed_out"
    assert env.runs.doc["status"] == "ready"


@pytest.mark.asyncio
async def test_an_unusable_reply_shape_is_recorded_as_failed(env):
    result = await _process(env, [direction_reply(), {"verdict": "pass", "issues": "none"}])
    assert result["status"] == "completed"
    assert env.runs.doc[review.FIELD]["status"] == "failed"
    assert env.runs.doc["status"] == "ready"


@pytest.mark.asyncio
async def test_a_blocked_direction_is_not_reviewed(env):
    blocked = {"status": "blocked", "payload": None, "issues": [{"code": "C", "path": "p", "message": "m",
                                                                  "repair_owner": "o"}]}
    await _process(env, [blocked])
    assert len(env.provider.calls) == 1 and review.FIELD not in env.runs.doc


# ------------------------------------------------------------------------------------------------- the payload


def _payload(run=None, doc=None, approved=None, plan=None, **kw):
    run = run or _run()
    doc = doc if doc is not None else {"issues": [], "checkErrors": [], "shotBudget": {"targetSec": 30, "shots": 2,
                                                                                       "low": 5, "high": 7,
                                                                                       "over": False, "under": True}}
    return review.build_payload(run=run, direction=copy.deepcopy(DIRECTION), direction_doc=doc,
                                approved_facts=approved, narrative_plan=plan, **kw)


def test_payload_is_an_allow_list_with_no_later_or_outside_knowledge():
    run = {**_run(), **copy.deepcopy(LEAKS["run"])}
    run["script"]["scenes"][0]["beats"][0]["secret_next_episode"] = "FUTURE_BEAT_FIELD"
    doc = {"issues": [{"code": "C", "path": "p", "message": "m", "repair_owner": "o"}], "checkErrors": ["X"],
           **copy.deepcopy(LEAKS["doc"])}
    payload, meta = _payload(run=run, doc=doc, approved=APPROVED)
    text = json.dumps(payload, ensure_ascii=False)
    assert "FUTURE" not in text
    assert set(payload) == {"output_language", "brief", "script", "story_pack", "approved_facts", "direction"}
    assert set(payload["brief"]) == {"target_duration_sec", "purpose"}
    beat = payload["script"]["scenes"][0]["beats"][0]
    assert set(beat) <= {"beat_id", "kind", "actor_refs", "text", "delivery", "event_refs"}  # no source_refs
    shot = payload["direction"]["shots"][0]
    assert set(shot) <= {"shot_id", "scene_id", "primary_beat_ids", "purpose", "entry_state", "exit_state", "focus",
                         "acting"}  # no camera, composition, audio or asset ids
    assert payload["direction"]["issues"] == [{"code": "C", "path": "p", "message": "m"}]
    assert "source_refs" not in json.dumps(payload["story_pack"])
    assert meta["chars"] == len(text)


def test_payload_never_changes_the_approved_facts_or_the_run():
    approved, run = copy.deepcopy(APPROVED), _run()
    payload, _ = _payload(run=run, approved=approved)
    assert approved == APPROVED and run == _run()
    ids = [f["id"] for f in payload["approved_facts"]]
    assert ids == ["F:place:L1", "F:door:L1:1", "F:object:L1:1", "F:look:SC1:P1"]
    payload["approved_facts"][1]["opens"] = "changed"
    assert APPROVED["places"][0]["doorways"][0]["opens"] == "into this room"


def test_payload_keeps_the_plan_compact_and_trims_it_first_when_too_large():
    plan = {"premise": "p", "central_conflict": "c", "protagonist_ids": ["P1"],
            "characters": [{"id": "P1", "name": "Mina", "motivation": "m", "relationships": [], "arc": "a"}],
            "beats": [{"beat_id": "B001", "event": "x" * 200, "narrative_role": "climax", "importance": "critical",
                       "importance_scores": {"plot": 5}, "estimated_duration_sec": 9, "reason_for_duration": "r",
                       "causal_dependencies": [], "pays_off": [], "knowledge_changes": [{"character_id": "P1",
                                                                                         "learns": "k"}]}],
            "climax": {"beat_id": "B001", "kind": "revelation", "reason": "why"},
            "adaptation": {"kept_beat_ids": ["B001"], "tradeoffs": ["t"]}}
    payload, _ = _payload(plan=plan)
    beat = payload["narrative_plan"]["beats"][0]
    assert beat["plan_beat_id"] == "B001" and beat["on_screen"] is True
    assert "importance_scores" not in beat and "reason_for_duration" not in beat and "beat_id" not in beat
    full = len(json.dumps(payload, ensure_ascii=False))
    trimmed, meta = _payload(plan=plan, max_chars=full - 100)
    assert trimmed["narrative_plan"]["beats"] == [] and meta["trimmed"][0] == "narrative_plan.beats"
    nothing, meta = _payload(plan=plan, max_chars=50)
    assert nothing is None and meta["chars"] > 50


# ------------------------------------------------------------------------------------------------- the reply


def _known(approved=APPROVED):
    payload, _ = _payload(approved=approved)
    return review.known_ids(payload)


def test_validation_drops_unknown_codes_refs_and_facts():
    beats, shots, facts = _known()
    good = {"code": "FACT_CONTRADICTION", "severity": "major", "refs": [SHOTS[0]], "introducedAt": "nowhere",
            "why": "The door opens outward.", "fix": "Open it inward in SH1.", "factRefs": ["F:door:L1:1"]}
    issues = [
        {**good, "code": "STYLE"},  # not a code
        {**good, "severity": "blocker"},
        {**good, "refs": ["B001"]},  # a plan beat id, not a script beat
        {**good, "refs": []},
        {**good, "factRefs": ["F:door:L9:1"]},  # an invented fact
        {**good, "factRefs": []},  # a fact contradiction that names no fact
        {**good, "why": " "},
        "not an issue",
        good,
        {**good},  # a repeat
        {"code": "PACING", "severity": "minor", "refs": ["B1"], "introducedAt": "adaptation", "why": "w",
         "fix": "f", "factRefs": []},
        {"code": "BROKEN_CAUSE", "severity": "critical", "refs": ["B3"], "introducedAt": "adaptation", "why": "w",
         "fix": "f"},  # factRefs left out reads as none
    ]
    kept, dropped = review.normalise({"verdict": "pass", "issues": issues}, beats=beats, shots=shots, facts=facts)
    assert [i["code"] for i in kept] == ["BROKEN_CAUSE", "FACT_CONTRADICTION", "PACING"]  # critical first
    assert kept[1]["introducedAt"] == "unknown"
    assert [d["reason"] for d in dropped] == ["unknown_code", "unknown_severity", "unknown_ref", "no_refs",
                                              "unknown_fact_ref", "no_fact_ref", "no_text", "not_an_object",
                                              "repeat"]
    stored = review.record(status=review.OK, reply={"verdict": "pass"}, issues=kept, dropped=dropped)
    assert stored["verdict"] == "fix_required" and stored["modelVerdict"] == "pass"


def test_validation_keeps_the_reply_and_the_facts_unchanged():
    approved = copy.deepcopy(APPROVED)
    beats, shots, facts = _known(approved)
    reply = review_reply([{"code": "FACT_CONTRADICTION", "severity": "critical", "refs": [SHOTS[0]],
                           "introducedAt": "direction", "why": "w", "fix": "f", "factRefs": ["F:look:SC1:P1"]}])
    before = copy.deepcopy(reply)
    kept, _ = review.normalise(reply, beats=beats, shots=shots, facts=facts)
    kept[0]["refs"].append("X")
    assert reply == before and approved == APPROVED


def test_reply_check_is_lenient_and_the_schema_is_closed():
    assert review.reply_errors({"verdict": "pass", "issues": []}) == []
    assert review.reply_errors({"issues": [{"code": "STYLE"}]}) == []  # bad items are dropped later, not the reply
    assert review.reply_errors([]) and review.reply_errors({"issues": None})
    schema = reply_schema()
    item = schema["properties"]["issues"]["items"]
    assert item["properties"]["code"]["enum"] == list(review.CODES)
    assert item["properties"]["introducedAt"]["enum"] == list(review.STAGES)
    assert schema["properties"]["verdict"]["enum"] == list(review.VERDICTS)


def test_prompt_forbids_style_notes_and_rewriting():
    text = ACTIVE_RC4_STORY_REASONING_PROMPT.render()
    assert "Taste and style" in text and "never rewrite" in text
    for code in review.CODES:
        assert code in text


# ------------------------------------------------------------------------------------------------- the ledger


@pytest.mark.asyncio
async def test_each_attempt_is_booked_once(env, monkeypatch):
    """A retried call (one failed attempt with usage, one completed): one ledger record per attempt, through the
    existing ``call_stage`` booking (``book_rc3_call``), under the review's own stage."""
    from app.services import cost_ledger

    booked, recorded, books = [], [], []
    real_book_call = rc3_calls.book_rc3_call

    async def book_call(job, **kwargs):
        books.append(kwargs)
        await real_book_call(job, **kwargs)

    async def book_cost(job, provider_id, cost_usd, **kwargs):
        booked.append((provider_id, cost_usd))

    async def record_operation(record, **kwargs):
        recorded.append(record)

    monkeypatch.setattr(rc3_calls, "book_rc3_call", book_call)
    monkeypatch.setattr(rc3_calls, "book_rc3_cost", book_cost)
    monkeypatch.setattr(cost_ledger, "record_operation", record_operation)

    async def retried(model, kwargs):
        attempts = attempts_list(kwargs.get("meta"))
        record_attempt(attempts, provider="gemini", model=model, started_at=now_iso(), usage=Usage(100, 0, 0),
                       error="503", error_kind="http", http_status=503)
        record_attempt(attempts, provider="gemini", model=model, started_at=now_iso(), usage=Usage(1000, 200, 300))
        return review_reply(), Usage(1000, 200, 300)

    env.provider = FakeProvider([retried])
    recorder = rc3_calls.CallRecorder("rc3/proj-1/run-1/direction/dir-1",
                                      lambda fields: env.runs.update_direction("p", "r", "d", fields), job=env.job)
    direction = core.link_asset_ids(copy.deepcopy(DIRECTION), SCRIPT, _assets(), None)
    out = await handler._story_reasoning_review(
        recorder, job_id="dir-1", runs=env.runs, project_id="proj-1", run_id="run-1", run=env.runs.run,
        direction=direction, provider_id="gemini", model="gemini-test-pro", approved_facts=None, facts_read=True,
        narrative_plan=None, narrative_read=True, update=lambda fields: env.runs.update_direction("p", "r", "d", fields))
    assert out["status"] == "ok"
    assert len(books) == 1  # one booking per call
    assert books[0]["task"] == review.STAGE and books[0]["model"] == NEON and books[0]["provider_id"] == "gemini"
    assert len(books[0]["attempts"]) == 2
    assert len(booked) + len(recorded) == 2  # one ledger record per attempt
