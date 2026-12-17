"""CD-101 (2026-12-07, review S1R-M-3): a failed write after the paid calls never runs the provider again.

On the base, direction analysis ran its paid Gemini calls, the credit bookings, the clip writes and the COMPLETED write
inside one ``for attempt in range(3)`` loop whose ``except`` classified every error (``classify_exception`` defaults
to a retryable ``provider_error``) and started the attempt again: a failed store write after the paid calls called
Gemini again and rewrote every clip. The three style converters (pixAI, Krea, ModelsLab) had the same shape in their
``while True`` retry loops, and Story Adaptation's ``_generate_adaptation`` loop re-ran its paid call when the credit
booking after it failed.

Every handler runs here end to end on fakes: an in-memory store that can be told to fail, a fake provider that counts
its calls, fake S3, fake sleeps. No network, no Firestore, no S3, no provider.

- The success path of each handler is pinned to the base's recording (``tests/golden/cd101_success_calls.json``,
  recorded on integration ``d15dab601`` with ``CD101_RECORD_GOLDEN=1``).
- A provider failure before the paid output (and, as on the base, a provider step after it) is retried as before.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
from enum import Enum
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.errors import ErrorCode, VideoJobError
from app.core.state_machine import JobStateMachine
from app.models.job import JobStatus
from app.workers import completion_guard as guard
from app.workers.handlers import direction_analysis_generation as da
from app.workers.handlers import krea_style_converter_generation as krea
from app.workers.handlers import modelslab_style_converter_generation as modelslab
from app.workers.handlers import story_adaptation_generation as adaptation
from app.workers.handlers import style_converter_generation as pixai

GOLDEN = Path(__file__).parent / "golden" / "cd101_success_calls.json"
RECORD = os.environ.get("CD101_RECORD_GOLDEN") == "1"
JOB_WRITE_FAILED = "output_saved_job_write_failed"
JOB_MESSAGE = "The result was made and saved, but its status could not be updated. It has not been made again."
PAID_MESSAGE = "The result was made, but a step after it did not finish. It has not been made again."

# --- the fake world ------------------------------------------------------------------------------------------------


class Down(Exception):
    """The store (or S3) is unavailable. ``classify_exception`` reads it as a retryable provider_error."""


CLOCK_FIELDS = {"completed_at", "generated_at"}  # wall-clock stamps, left out of the recording


def _masked(value):
    if isinstance(value, dict):
        return {k: _masked(v) for k, v in value.items() if k not in CLOCK_FIELDS}
    if isinstance(value, list):
        return [_masked(v) for v in value]
    return value


def _plain(value, short: bool = True):
    """JSON-able; with ``short`` (the recording), a long text is kept as its hash and length."""
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {str(k): _plain(v, short) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v, short) for v in value]
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    if short and isinstance(value, str) and len(value) > 160:
        return f"<sha256:{hashlib.sha256(value.encode()).hexdigest()[:16]} len={len(value)}>"
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return repr(value)


class World:
    def __init__(self):
        self.calls: list[list] = []
        self.script: dict[str, list[bool]] = {}  # key -> per call: fail?
        self.always: set[str] = set()  # keys that always fail
        self.provider_errors: list[BaseException | None] = []  # per provider call: raise this
        self.provider = 0
        self.job_doc: dict = {}
        self.dlq: list[str] = []
        self.sleeps: list[float] = []  # the handler's own sleeps (its retry loop)
        self.guard_sleeps: list[float] = []  # completion_guard's write retries
        self.cancel_on_get: int | None = None  # the get_job call (1-based) that reports a cancellation

    def tries(self, key: str) -> int:
        return sum(1 for c in self.calls if c[3] == key)

    def hit(self, key: str, name: str, args=(), kwargs=None) -> None:
        kwargs = kwargs or {}
        n = self.tries(key)
        self.calls.append([name, _plain(list(args)), _plain(kwargs), key])
        planned = self.script.get(key, [])
        if key in self.always or (n < len(planned) and planned[n]):
            raise Down(f"{key}: the store is unavailable")

    def provider_call(self, name: str, args=(), kwargs=None) -> None:
        self.provider += 1
        self.calls.append([name, _plain(list(args)), _plain(kwargs or {}), name])
        if self.provider_errors:
            error = self.provider_errors.pop(0)
            if error is not None:
                raise error

    def recording(self) -> list[list]:
        return [[name, _masked(args), _masked(kwargs)] for name, args, kwargs, _ in self.calls]


def _key(name: str, args, kwargs) -> str:
    if name == "update_job_status":
        return f"update_job_status:{_plain(args[1])}"
    return name


class Job(SimpleNamespace):
    def __getattr__(self, name):  # a field a handler only logs or passes on
        return None


class FakeQueue:
    def __init__(self, world: World, job: Job):
        self.w = world
        self.job = job

    def _apply(self, fields: dict) -> None:
        self.w.job_doc.update({k: _plain(v, short=False) for k, v in fields.items() if v is not None})

    async def _write(self, name, args, kwargs, fields):
        self.w.hit(_key(name, args, kwargs), name, args, kwargs)
        self._apply(fields)

    async def get_job(self, job_id):
        self.w.hit("get_job", "get_job", [job_id])
        if self.w.cancel_on_get is not None and self.w.tries("get_job") >= self.w.cancel_on_get:
            return Job(**{**vars(self.job), "cancellation_requested": True})
        return self.job

    async def update_job_status(self, job_id, status, **kwargs):
        await self._write("update_job_status", [job_id, status], kwargs, {"status": status, **kwargs})

    async def update_job(self, job_id, **kwargs):
        await self._write("update_job", [job_id], kwargs, kwargs)

    async def update_direction_analysis_progress(self, job_id, total, completed):
        await self._write("update_direction_analysis_progress", [job_id, total, completed], {}, {})

    async def get_work_genre(self, project_id):
        self.w.hit("get_work_genre", "get_work_genre", [project_id])
        return "drama"

    async def cancel_job(self, job_id):
        await self._write("cancel_job", [job_id], {}, {"status": JobStatus.CANCELLED})

    async def fail_job(self, job_id, error_code, error_message, retryable=False):
        await self._write("fail_job", [job_id, error_code, error_message], {"retryable": retryable},
                          {"status": JobStatus.FAILED, "error_code": error_code, "error_message": error_message,
                           "error_retryable": retryable})

    async def move_to_dlq(self, job_id, error_code, error_message, failure_history):
        self.w.hit("move_to_dlq", "move_to_dlq", [job_id, error_code, error_message])
        self.w.dlq.append(error_code)


class FakeCredits:
    def __init__(self, world: World):
        self.w = world

    async def record_credit(self, **kwargs):
        # 12-17: the cost-ledger detail record (``ledger=``) is new since the base and carries a fresh call key per call;
        # the booking the base pinned is the rest. Its contents are tested in test_legacy_text_ledger_1217.py.
        kwargs.pop("ledger", None)
        self.w.hit("record_credit", "record_credit", [], kwargs)


def _sleeps(monkeypatch, world: World) -> None:
    real_sleep = asyncio.sleep

    async def handler_sleep(delay, *args, **kwargs):
        world.sleeps.append(delay)
        await real_sleep(0)

    async def guard_sleep(delay):
        world.guard_sleeps.append(delay)

    monkeypatch.setattr(asyncio, "sleep", handler_sleep)
    monkeypatch.setattr(guard, "_sleep", guard_sleep)


def _golden(name: str, calls: list) -> None:
    data = json.loads(GOLDEN.read_text()) if GOLDEN.exists() else {}
    if RECORD:
        data[name] = calls
        GOLDEN.write_text(json.dumps(data, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
        return
    assert calls == data[name]


# --- direction analysis --------------------------------------------------------------------------------------------


class _Settings:
    """The handler's settings with the switches it reads pinned, so the recording does not move with the env."""

    PINNED = dict(
        direction_analysis_llm_provider="gemini", direction_analysis_llm_model="gemini-test",
        common_prompt_rules_enabled=False, multi_shot_clips_enabled=False, direction_beat_timestamps_enabled=False,
        direction_final_shot_enabled=False, hard_scene_tagging_enabled=False, heldout_project_ids=[],
        gemini_api_key="KEY",
    )

    def __init__(self, real):
        self._real = real

    def __getattr__(self, name):
        return self.PINNED[name] if name in self.PINNED else getattr(self._real, name)


class _Ref:
    """A Firestore path whose document does not exist (no StoryAdaptation data)."""

    def collection(self, *_):
        return self

    def document(self, *_):
        return self

    async def get(self):
        return SimpleNamespace(exists=False, to_dict=lambda: {})


def _clips(n: int) -> list[dict]:
    return [{"__scene_index": i // 2, "__clip_index": i % 2, "imagePrompt": f"shot {i}", "story": f"story {i}"}
            for i in range(n)]


def _direction(i: int) -> dict:
    return {
        "archetype_category": "dialogue", "scene_archetype": "two_shot", "style_mood": f"calm {i}",
        "narrative_action": f"she turns {i}", "dynamic_description_a": f"slow push in {i}",
        "dynamic_description_b": "pan", "dynamic_description_c": "tilt", "dynamic_description_d": "hold",
        "static_description": f"a room {i}", "audio_notes": "", "beats": [{"action": f"walks {i}"}],
    }


class DAProvider:
    def __init__(self, world: World, clips: list[dict]):
        self.w = world
        self.clips = clips
        self.cursor = 0

    async def generate_structured(self, model, prompt, schema, **kwargs):
        stage = kwargs["meta"]["stage"]
        self.w.provider_call("generate_structured", [model, prompt, stage], kwargs)
        if stage == "direction_analysis_story":
            self.cursor = 0
            return [{"scene_index": c["__scene_index"], "clip_index": c["__clip_index"],
                     "story_analysis": {"intent": f"intent {i}"}} for i, c in enumerate(self.clips)], "usage"
        batch = self.clips[self.cursor:self.cursor + 12]
        start, self.cursor = self.cursor, self.cursor + 12
        return [{"scene_index": c["__scene_index"], "clip_index": c["__clip_index"],
                 "video_direction": _direction(start + i)} for i, c in enumerate(batch)], "usage"


class FakeStoryboard:
    def __init__(self, world: World, clips: list[dict]):
        self.w = world
        self.clips = clips
        self.written: dict[str, dict] = {}

    async def get_all_clips(self, project_id, part_index=None):
        self.w.hit("get_all_clips", "get_all_clips", [project_id, part_index])
        return [dict(c) for c in self.clips]

    async def update_clip_direction_analysis(self, project_id, scene_index, clip_index, doc, **kwargs):
        self.w.hit("update_clip_direction_analysis", "update_clip_direction_analysis",
                   [project_id, scene_index, clip_index, doc], kwargs)
        self.written[f"{scene_index}-{clip_index}"] = doc


def _da_job(**fields) -> Job:
    base = dict(id="job-1", project_id="p1", user_id="u1", status=JobStatus.PENDING, part_index=None, skip_rag=True,
                type=SimpleNamespace(value="direction_analysis"), cancellation_requested=False, max_retries=3,
                retry_count=0)
    return Job(**{**base, **fields})


async def _run_da(monkeypatch, world: World, n_clips: int = 3, **job_fields):
    clips = _clips(n_clips)
    job = _da_job(**job_fields)
    queue = FakeQueue(world, job)
    storyboard = FakeStoryboard(world, clips)
    provider = DAProvider(world, clips)
    credits = FakeCredits(world)

    async def record_prompt_call(_queue, job_id, prompt, model):
        world.calls.append(["record_prompt_call", [job_id, prompt.version, model], {}, "record_prompt_call"])

    def get_llm_provider(provider_id):
        world.calls.append(["get_llm_provider", [provider_id], {}, "get_llm_provider"])
        return provider

    monkeypatch.setattr(da, "settings", _Settings(da.settings))
    monkeypatch.setattr(da, "get_job_queue_service", lambda: queue)
    monkeypatch.setattr(da, "get_storyboard_service", lambda: storyboard)
    monkeypatch.setattr(da, "get_db", lambda: _Ref())
    monkeypatch.setattr(da, "get_llm_provider", get_llm_provider)
    monkeypatch.setattr(da, "get_credits_service", lambda: credits)
    monkeypatch.setattr(da, "get_text_cost_from_usage", lambda model, usage: 0.01)
    monkeypatch.setattr(da, "record_prompt_call", record_prompt_call)
    monkeypatch.setattr(da, "query_direction_examples", _no_rag)  # skip_rag=True: the example store is never read
    _sleeps(monkeypatch, world)
    result = await da.process_direction_analysis("job-1", "KEY")
    return result, storyboard


def _no_rag(*args, **kwargs):
    raise AssertionError("the example store was queried although the job skips RAG")


def _da_clip_writes(world: World) -> int:
    return world.tries("update_clip_direction_analysis")


@pytest.mark.asyncio
@pytest.mark.parametrize("n_clips,name", [(3, "da_one_batch"), (13, "da_two_batches")])
async def test_da_success_path_is_the_bases(monkeypatch, n_clips, name):
    world = World()
    result, storyboard = await _run_da(monkeypatch, world, n_clips)
    assert result == {"job_id": "job-1", "status": "completed", "clips_updated": n_clips}
    assert world.provider == (2 if n_clips <= 12 else 3)
    assert world.job_doc["status"] == "completed" and world.sleeps == [] and world.guard_sleeps == []
    assert len(storyboard.written) == n_clips
    _golden(name, world.recording())


@pytest.mark.asyncio
async def test_da_completed_write_failing_twice_lands_on_the_third_try_without_a_new_provider_call(monkeypatch):
    world = World()
    world.script["update_job_status:completed"] = [True, True]
    result, _ = await _run_da(monkeypatch, world)
    assert result == {"job_id": "job-1", "status": "completed", "clips_updated": 3}
    assert world.provider == 2
    assert world.tries("update_job_status:completed") == 3 and world.guard_sleeps == [0.5, 1.5]
    assert _da_clip_writes(world) == 3 and world.sleeps == []
    assert world.job_doc["status"] == "completed" and world.dlq == []


@pytest.mark.asyncio
async def test_da_completed_write_always_failing_fails_the_job_with_the_clips_it_saved(monkeypatch, caplog):
    world = World()
    world.always.add("update_job_status:completed")
    with caplog.at_level(logging.ERROR, logger="app.workers.completion_guard"):
        result, storyboard = await _run_da(monkeypatch, world)
    assert world.provider == 2 and _da_clip_writes(world) == 3 and world.sleeps == []
    assert world.tries("update_job_status:completed") == 3
    assert world.tries("fail_job") == 0
    doc = world.job_doc
    assert doc["status"] == "failed" and doc["error_code"] == JOB_WRITE_FAILED
    assert doc["error_retryable"] is False and doc["error_message"] == JOB_MESSAGE
    saved = {"project_id": "p1", "part_index": None, "clips_total": 3, "clips_updated": 3,
             "clips_written": ["0-0", "0-1", "1-0"]}
    assert doc["saved_output"] == saved
    assert "saved output: project_id: p1; clips_total: 3; clips_updated: 3; clips_written: 3 item(s)" in doc[
        "error_detail"]
    assert world.dlq == [JOB_WRITE_FAILED]
    assert sorted(storyboard.written) == ["0-0", "0-1", "1-0"]
    assert result["status"] == "failed" and result["error_code"] == JOB_WRITE_FAILED
    lines = [r.getMessage() for r in caplog.records if "S1_SAVED_OUTPUT" in r.getMessage()]
    assert lines == ['S1_SAVED_OUTPUT job=job-1 output={"clips_total": 3, "clips_updated": 3, '
                     '"clips_written": ["0-0", "0-1", "1-0"], "part_index": null, "project_id": "p1"}']


@pytest.mark.asyncio
async def test_da_failed_status_and_dlq_writes_are_retried_through_an_outage(monkeypatch):
    world = World()
    world.always.add("update_job_status:completed")
    world.script["update_job_status:failed"] = [True, True]
    world.script["move_to_dlq"] = [True, True]
    result, _ = await _run_da(monkeypatch, world)
    assert world.tries("update_job_status:failed") == 3 and world.tries("move_to_dlq") == 3
    assert world.job_doc["status"] == "failed" and world.dlq == [JOB_WRITE_FAILED]
    assert world.provider == 2 and result["moved_to_dlq"] is True


@pytest.mark.asyncio
async def test_da_nothing_lands_and_the_handler_still_returns_without_a_new_provider_call(monkeypatch):
    world = World()
    world.always |= {"update_job_status:completed", "update_job_status:failed", "move_to_dlq"}
    result, _ = await _run_da(monkeypatch, world)
    assert result["status"] == "failed" and result.get("error_code") == JOB_WRITE_FAILED
    assert world.provider == 2 and world.sleeps == [] and world.tries("fail_job") == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("failing", [[True], [False, True], [True, True]], ids=["story", "video", "both"])
async def test_da_a_failed_credit_booking_is_logged_and_the_job_completes(monkeypatch, caplog, failing):
    world = World()
    world.script["record_credit"] = failing
    with caplog.at_level(logging.WARNING, logger=da.__name__):
        result, _ = await _run_da(monkeypatch, world)
    assert result == {"job_id": "job-1", "status": "completed", "clips_updated": 3}
    assert world.provider == 2 and world.tries("record_credit") == 2 and world.sleeps == []
    records = [r for r in caplog.records if "Failed to record credit for job job-1" in r.getMessage()]
    assert len(records) == sum(failing) and all(r.exc_info and r.exc_info[0] is Down for r in records)


@pytest.mark.asyncio
@pytest.mark.parametrize("failing_get,n_clips,providers", [(3, 3, 1), (4, 3, 1), (5, 13, 2)],
                         ids=["after-story", "before-video-batch-1", "before-video-batch-2"])
async def test_da_a_failed_cancellation_read_after_a_paid_call_is_not_retried(monkeypatch, caplog, failing_get, n_clips,
                                                                              providers):
    # get_job calls: the job read, the attempt's first check, after the Story Master call, before each batch.
    world = World()
    world.script["get_job"] = [False] * (failing_get - 1) + [True]
    with caplog.at_level(logging.WARNING, logger=da.__name__):
        result, storyboard = await _run_da(monkeypatch, world, n_clips)
    assert "[DIRECTION-ANALYSIS] Attempt 1/3 failed after Gemini: get_job: the store is unavailable" in [
        r.getMessage() for r in caplog.records]
    assert world.provider == providers and world.sleeps == []
    assert storyboard.written == {} and world.tries("fail_job") == 0
    doc = world.job_doc
    assert doc["status"] == "failed" and doc["error_retryable"] is False and doc["error_message"] == PAID_MESSAGE
    assert doc["error_code"] == "provider_error" and "saved_output" not in doc
    assert "Down: get_job: the store is unavailable" in doc["error_detail"]
    assert result == {"job_id": "job-1", "status": "failed", "error_code": "provider_error",
                      "error_message": PAID_MESSAGE, "failed_status_written": True}


@pytest.mark.asyncio
async def test_da_a_failed_cancel_write_after_a_paid_call_is_not_retried(monkeypatch):
    world = World()
    world.cancel_on_get = 3  # the check after the Story Master call
    world.always.add("cancel_job")
    result, _ = await _run_da(monkeypatch, world)
    assert world.provider == 1 and world.sleeps == [] and world.tries("cancel_job") == 1
    assert world.job_doc["status"] == "failed" and world.job_doc["error_retryable"] is False
    assert result["status"] == "failed"


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel_on_get,providers", [(2, 0), (3, 1), (4, 1)])
async def test_da_a_requested_cancel_still_cancels(monkeypatch, cancel_on_get, providers):
    world = World()
    world.cancel_on_get = cancel_on_get
    result, _ = await _run_da(monkeypatch, world)
    assert result == {"job_id": "job-1", "status": "cancelled"}
    assert world.provider == providers and world.job_doc["status"] == "cancelled"


@pytest.mark.asyncio
async def test_da_an_error_after_the_first_clip_write_is_not_retried_and_names_the_saved_clip(monkeypatch):
    world = World()
    real = da.stamp_video_prompts
    built = []

    def stamp(doc, **kwargs):
        built.append(1)
        if len(built) == 2:
            raise KeyError("beats")
        return real(doc, **kwargs)

    monkeypatch.setattr(da, "stamp_video_prompts", stamp)
    result, storyboard = await _run_da(monkeypatch, world)
    assert world.provider == 2 and world.sleeps == [] and sorted(storyboard.written) == ["0-0"]
    doc = world.job_doc
    assert doc["status"] == "failed" and doc["error_retryable"] is False and doc["error_message"] == PAID_MESSAGE
    assert doc["saved_output"] == {"project_id": "p1", "part_index": None, "clips_total": 3, "clips_updated": 1,
                                   "clips_written": ["0-0"]}
    assert "KeyError: 'beats'" in doc["error_detail"] and "clips_written: 1 item(s)" in doc["error_detail"]
    assert result["status"] == "failed"


@pytest.mark.asyncio
async def test_da_an_error_before_the_first_clip_write_is_not_retried_either(monkeypatch):
    world = World()

    def stamp(doc, **kwargs):
        raise KeyError("beats")

    monkeypatch.setattr(da, "stamp_video_prompts", stamp)
    await _run_da(monkeypatch, world)
    assert world.provider == 2 and world.sleeps == [] and _da_clip_writes(world) == 0
    assert world.job_doc["saved_output"] == {"project_id": "p1", "part_index": None, "clips_total": 3,
                                             "clips_updated": 0, "clips_written": []}


@pytest.mark.asyncio
async def test_da_with_no_clip_answer_a_failed_completed_write_is_not_retried(monkeypatch):
    world = World()
    world.always.add("update_job_status:completed")

    async def empty(self, model, prompt, schema, **kwargs):
        self.w.provider_call("generate_structured", [model, prompt], kwargs)
        return [], "usage"

    monkeypatch.setattr(DAProvider, "generate_structured", empty)
    await _run_da(monkeypatch, world)
    assert world.provider == 2 and world.sleeps == []
    assert world.job_doc["error_code"] == JOB_WRITE_FAILED


@pytest.mark.asyncio
async def test_da_an_error_after_the_completed_write_landed_keeps_the_job_completed_and_marked(monkeypatch):
    world = World()

    async def dispatch(job_id, completed):
        raise RuntimeError("tagging queue down")

    monkeypatch.setattr(da, "_dispatch_hard_scene_tagging", dispatch)
    result, _ = await _run_da(monkeypatch, world)
    assert world.provider == 2 and world.sleeps == [] and world.tries("fail_job") == 0
    assert world.tries("update_job_status:completed") == 1 and world.tries("update_job_status:failed") == 0
    doc = world.job_doc
    assert doc["status"] == "completed" and doc["post_completion_error_code"] == "provider_error"
    assert doc["post_completion_error_detail"] == "tagging queue down"
    assert result["status"] == "completed" and result["post_completion_error_code"] == "provider_error"


@pytest.mark.asyncio
async def test_da_a_failed_clip_write_is_still_caught_per_clip(monkeypatch):
    world = World()
    world.script["update_clip_direction_analysis"] = [False, True, False]
    result, storyboard = await _run_da(monkeypatch, world)
    assert result == {"job_id": "job-1", "status": "completed", "clips_updated": 2}
    assert world.provider == 2 and sorted(storyboard.written) == ["0-0", "1-0"]


@pytest.mark.asyncio
async def test_da_completed_in_memory_only_after_the_write_lands(monkeypatch):
    world = World()
    seen = []
    real = JobStateMachine.transition_to

    def watch(self, status):
        seen.append((status, world.tries("update_job_status:completed")))
        return real(self, status)

    monkeypatch.setattr(JobStateMachine, "transition_to", watch)
    await _run_da(monkeypatch, world)
    assert seen[-1] == (JobStatus.COMPLETED, 1)


# Pinned as on the base: a provider failure is retried, the loop's own sleeps, the final fail_job.


@pytest.mark.asyncio
async def test_da_a_503_on_the_first_story_call_is_retried_as_before(monkeypatch):
    world = World()
    world.provider_errors = [VideoJobError.provider_error("503 UNAVAILABLE")]
    result, _ = await _run_da(monkeypatch, world)
    assert result == {"job_id": "job-1", "status": "completed", "clips_updated": 3}
    assert world.provider == 3 and world.sleeps == [1] and _da_clip_writes(world) == 3


@pytest.mark.asyncio
async def test_da_a_503_on_a_video_call_after_the_story_call_is_retried_as_before(monkeypatch):
    world = World()
    world.provider_errors = [None, VideoJobError.provider_error("503 UNAVAILABLE")]
    result, _ = await _run_da(monkeypatch, world)
    assert result["status"] == "completed"
    assert world.provider == 4 and world.sleeps == [1]


@pytest.mark.asyncio
async def test_da_a_failure_reading_the_models_answer_before_the_writes_is_retried_as_before(monkeypatch):
    world = World()
    real = da._build_video_prompt_input
    calls = []

    def build(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise ValueError("malformed story answer")
        return real(*args, **kwargs)

    monkeypatch.setattr(da, "_build_video_prompt_input", build)
    result, _ = await _run_da(monkeypatch, world)
    assert result["status"] == "completed" and world.provider == 3 and world.sleeps == [1]


@pytest.mark.asyncio
async def test_da_a_failed_top_cancellation_read_is_retried_as_before(monkeypatch):
    world = World()
    world.script["get_job"] = [False, True]  # the job read, then the attempt's first check
    result, _ = await _run_da(monkeypatch, world)
    assert result["status"] == "completed" and world.provider == 2 and world.sleeps == [1]


@pytest.mark.asyncio
async def test_da_three_503s_fail_the_job_retryable_as_before(monkeypatch):
    world = World()
    world.provider_errors = [VideoJobError.provider_error("503 UNAVAILABLE")] * 3
    result, _ = await _run_da(monkeypatch, world)
    assert result == {"job_id": "job-1", "status": "failed", "error": "503 UNAVAILABLE"}
    assert world.provider == 3 and world.sleeps == [1, 2]
    assert world.calls[-1][:3] == ["fail_job", ["job-1", "provider_error", "503 UNAVAILABLE"], {"retryable": True}]


@pytest.mark.asyncio
async def test_da_a_non_retryable_provider_error_fails_at_once_as_before(monkeypatch):
    world = World()
    world.provider_errors = [RuntimeError("API key not valid")]
    result, _ = await _run_da(monkeypatch, world)
    assert result["status"] == "failed" and world.provider == 1 and world.sleeps == []
    assert world.calls[-1][:3] == ["fail_job", ["job-1", "invalid_request", "API key not valid"], {"retryable": False}]


# --- the three style converters ------------------------------------------------------------------------------------


IMAGE = "aGVsbG8="  # base64 "hello"


def _converter_job(kind: str) -> Job:
    return Job(id="job-1", project_id="p1", user_id="u1", panel_id="panel-1", type=SimpleNamespace(value=kind),
               max_retries=3, retry_count=0, source_mime_type="image/png", aspect_ratio="9:16",
               cancellation_requested=False)


def _provider_step(world: World, name: str, returns):
    async def step(*args, **kwargs):
        world.provider_call(name, args, kwargs)
        return returns

    return step


def _store_step(world: World, name: str, returns):
    async def step(*args, **kwargs):
        world.hit(name, name, args, kwargs)
        return returns

    return step


def _wire_pixai(monkeypatch, world: World):
    import app.services.credits as credits_module

    monkeypatch.setattr(pixai, "_upload_source_to_s3", _store_step(world, "upload_source", "https://s3/src.png"))
    monkeypatch.setattr(pixai, "_submit_task", _provider_step(world, "submit", "task-1"))
    monkeypatch.setattr(pixai, "_poll_task", _provider_step(world, "poll", "media-1"))
    monkeypatch.setattr(pixai, "_fetch_result_image", _provider_step(world, "fetch", b"png-bytes"))
    monkeypatch.setattr(pixai, "upload_image", _store_step(world, "upload_image", "https://cdn/out.png"))
    monkeypatch.setattr(credits_module, "get_credit_cost", lambda job_type, provider: 0.02)
    monkeypatch.setattr(credits_module, "get_credits_service", lambda: FakeCredits(world))
    return pixai, pixai.process_style_converter_generation, "style_converter"


def _wire_krea(monkeypatch, world: World):
    monkeypatch.setattr(krea, "_upload_source_to_krea", _provider_step(world, "upload_source", "https://krea/src"))
    monkeypatch.setattr(krea, "_submit_task", _provider_step(world, "submit", "krea-1"))
    monkeypatch.setattr(krea, "_poll_task", _provider_step(world, "poll", "https://krea/out.png"))
    monkeypatch.setattr(krea, "_fetch_result_image", _provider_step(world, "fetch", b"png-bytes"))
    monkeypatch.setattr(krea, "upload_image", _store_step(world, "upload_image", "https://cdn/out.png"))
    return krea, krea.process_krea_style_converter_generation, "krea_style_converter"


def _wire_modelslab(monkeypatch, world: World):
    monkeypatch.setattr(modelslab, "_upload_source_to_s3", _store_step(world, "upload_source", "https://s3/src.png"))
    monkeypatch.setattr(modelslab, "_submit_task", _provider_step(world, "submit", (None, "https://ml/fetch/1")))
    monkeypatch.setattr(modelslab, "_poll_for_result", _provider_step(world, "poll", "https://ml/out.png"))
    monkeypatch.setattr(modelslab, "_download_image", _provider_step(world, "fetch", b"png-bytes"))
    monkeypatch.setattr(modelslab, "upload_image", _store_step(world, "upload_image", "https://cdn/out.png"))
    monkeypatch.setattr(modelslab, "get_credit_cost",
                        lambda job_type, provider: {("modelslab_style_converter", "modelslab"): 0.03}[job_type, provider])
    monkeypatch.setattr(modelslab, "get_credits_service", lambda: FakeCredits(world))
    return modelslab, modelslab.process_modelslab_style_converter_generation, "modelslab_style_converter"


CONVERTERS = {"pixai": _wire_pixai, "krea": _wire_krea, "modelslab": _wire_modelslab}
CONVERTER_MODULES = {"pixai": pixai, "krea": krea, "modelslab": modelslab}
CONVERTER_LABELS = {"pixai": "Style converter", "krea": "Krea style converter", "modelslab": "ModelsLab style converter"}


def _panel_filename(project_id, panel_id, job_id):
    return f"mithril/{project_id}/i2v/edited-panels/{panel_id}_{job_id}.png"  # the real one adds the clock


async def _run_converter(monkeypatch, world: World, which: str):
    module, process, kind = CONVERTERS[which](monkeypatch, world)
    monkeypatch.setattr(module, "generate_panel_filename", _panel_filename)
    queue = FakeQueue(world, _converter_job(kind))
    monkeypatch.setattr(module, "get_job_queue_service", lambda: queue)
    _sleeps(monkeypatch, world)
    return await process("job-1", IMAGE, "worker-1", api_key="KEY")


def _submits(world: World) -> int:
    return sum(1 for c in world.calls if c[0] == "submit")


SAVED_IMAGE = {"image_url": "https://cdn/out.png", "s3_file_name": "mithril/p1/i2v/edited-panels/panel-1_job-1.png"}
# Fix pass (review 03-review.md): once the poll returned, the provider's finished result is the saved output.
RESULT_REF = {"pixai": {"media_id": "media-1"}, "krea": {"result_url": "https://krea/out.png"},
              "modelslab": {"result_url": "https://ml/out.png"}}


@pytest.mark.asyncio
@pytest.mark.parametrize("which", list(CONVERTERS))
async def test_converter_success_path_is_the_bases(monkeypatch, which):
    world = World()
    result = await _run_converter(monkeypatch, world, which)
    assert result == {"job_id": "job-1", "status": "completed", "image_url": "https://cdn/out.png"}
    assert _submits(world) == 1 and world.sleeps == [] and world.guard_sleeps == []
    assert world.job_doc["status"] == "completed"
    _golden(f"converter_{which}", world.recording())


# After the paid submit: a failed store step. Each converter's get_job calls: the job read, the PREPARING check, the
# GENERATING check, then the UPLOADING check (after the poll).
AFTER_SUBMIT = {
    "generating-write": ("update_job_status:generating", [False, True]),
    "cancel-read": ("get_job", [False, False, False, True]),
    "uploading-write": ("update_job_status:uploading", [True]),
    "s3-upload": ("upload_image", None),
}
# Before the poll returned there is no result to keep; after it, the job keeps the provider's result reference.
AFTER_POLL = {"cancel-read", "uploading-write", "s3-upload"}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", list(AFTER_SUBMIT))
@pytest.mark.parametrize("which", list(CONVERTERS))
async def test_converter_a_failed_store_step_after_the_submit_is_not_retried(monkeypatch, caplog, which, case):
    world = World()
    key, plan = AFTER_SUBMIT[case]
    if plan is None:
        world.always.add(key)
    else:
        world.script[key] = plan
    with caplog.at_level(logging.ERROR, logger=CONVERTER_MODULES[which].__name__):
        result = await _run_converter(monkeypatch, world, which)
    assert _submits(world) == 1 and world.sleeps == []
    assert f"[worker-1] {CONVERTER_LABELS[which]} job job-1 failed after the paid submit: {key}: the store is " \
           f"unavailable" in [r.getMessage() for r in caplog.records]
    doc = world.job_doc
    assert doc["status"] == "failed" and doc["error_retryable"] is False and doc["error_message"] == PAID_MESSAGE
    assert doc["error_code"] == "provider_error" and doc["progress"] == 0.0
    assert doc.get("saved_output") == (RESULT_REF[which] if case in AFTER_POLL else None)
    assert f"Down: {key}: the store is unavailable" in doc["error_detail"]
    assert result == {"job_id": "job-1", "status": "failed", "error_code": "provider_error",
                      "error_message": PAID_MESSAGE, "failed_status_written": True}


@pytest.mark.asyncio
@pytest.mark.parametrize("which", list(CONVERTERS))
async def test_converter_completed_write_always_failing_keeps_the_image_address(monkeypatch, which, caplog):
    world = World()
    world.always.add("update_job_status:completed")
    with caplog.at_level(logging.ERROR, logger="app.workers.completion_guard"):
        result = await _run_converter(monkeypatch, world, which)
    assert _submits(world) == 1 and world.sleeps == [] and world.guard_sleeps == [0.5, 1.5]
    assert world.tries("update_job_status:completed") == 3 and world.tries("upload_image") == 1
    doc = world.job_doc
    assert doc["status"] == "failed" and doc["error_code"] == JOB_WRITE_FAILED and doc["error_retryable"] is False
    assert doc["error_message"] == JOB_MESSAGE and doc["saved_output"] == SAVED_IMAGE and doc["progress"] == 0.0
    assert "saved output: image_url: https://cdn/out.png" in doc["error_detail"]
    assert result["status"] == "failed" and result["error_code"] == JOB_WRITE_FAILED
    assert any(r.getMessage().startswith("S1_SAVED_OUTPUT job=job-1 output=") for r in caplog.records)


@pytest.mark.asyncio
@pytest.mark.parametrize("which", list(CONVERTERS))
async def test_converter_completed_write_failing_twice_lands_on_the_third_try(monkeypatch, which):
    world = World()
    world.script["update_job_status:completed"] = [True, True]
    result = await _run_converter(monkeypatch, world, which)
    assert result == {"job_id": "job-1", "status": "completed", "image_url": "https://cdn/out.png"}
    assert _submits(world) == 1 and world.tries("update_job_status:completed") == 3
    assert world.guard_sleeps == [0.5, 1.5] and world.sleeps == []


@pytest.mark.asyncio
async def test_modelslab_a_failed_credit_booking_is_logged_and_the_job_completes(monkeypatch, caplog):
    world = World()
    world.always.add("record_credit")
    with caplog.at_level(logging.WARNING, logger=modelslab.__name__):
        result = await _run_converter(monkeypatch, world, "modelslab")
    assert result["status"] == "completed" and _submits(world) == 1 and world.sleeps == []
    (record,) = [r for r in caplog.records if "Failed to record credit for job job-1" in r.getMessage()]
    assert record.exc_info and record.exc_info[0] is Down


def _provider_fails(world: World, failing: str, times: int) -> None:
    """The provider step ``failing`` raises a retryable 503 its first ``times`` calls (-1: always)."""
    real = world.provider_call
    failed = []

    def provider_call(name, args=(), kwargs=None):
        if name == failing and (times < 0 or len(failed) < times):
            failed.append(name)
            world.calls.append([name, [], {}, name])
            raise VideoJobError.provider_error("503 overloaded")
        return real(name, args, kwargs)

    world.provider_call = provider_call


# Pinned as on the base: a provider failure of the submit or the poll is retried. (The fetch of a finished image is
# no longer retried by a new submit: CDR-Medium-1, the tests below.)


@pytest.mark.asyncio
@pytest.mark.parametrize("failing", ["submit", "poll"])
@pytest.mark.parametrize("which", list(CONVERTERS))
async def test_converter_a_provider_failure_is_retried_as_before(monkeypatch, which, failing):
    world = World()
    _provider_fails(world, failing, 1)
    result = await _run_converter(monkeypatch, world, which)
    assert result["status"] == "completed" and len(world.sleeps) == 1 and _submits(world) == 2
    assert world.job_doc["status"] == "completed"


# CDR-Medium-1: a failed download of the finished image is retried on its own, never by a new (paid) submit.


@pytest.mark.asyncio
@pytest.mark.parametrize("which", list(CONVERTERS))
async def test_converter_a_fetch_failing_twice_is_retried_on_its_own(monkeypatch, caplog, which):
    world = World()
    _provider_fails(world, "fetch", 2)
    with caplog.at_level(logging.WARNING, logger="app.workers.completion_guard"):
        result = await _run_converter(monkeypatch, world, which)
    assert any(r.getMessage().startswith("[job-1] fetching the finished image failed (try 1/3") for r in caplog.records)
    assert result == {"job_id": "job-1", "status": "completed", "image_url": "https://cdn/out.png"}
    assert _submits(world) == 1 and world.sleeps == [] and world.guard_sleeps == [0.5, 1.5]
    assert sum(1 for c in world.calls if c[0] == "fetch") == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("which", list(CONVERTERS))
async def test_converter_a_fetch_that_never_lands_fails_the_job_with_the_result_reference(monkeypatch, which, caplog):
    world = World()
    _provider_fails(world, "fetch", -1)
    with caplog.at_level(logging.ERROR, logger="app.workers.completion_guard"):
        result = await _run_converter(monkeypatch, world, which)
    assert _submits(world) == 1 and world.sleeps == [] and world.guard_sleeps == [0.5, 1.5]
    assert sum(1 for c in world.calls if c[0] == "fetch") == 3 and world.tries("upload_image") == 0
    doc = world.job_doc
    assert doc["status"] == "failed" and doc["error_retryable"] is False and doc["error_message"] == PAID_MESSAGE
    assert doc["saved_output"] == RESULT_REF[which] and doc["progress"] == 0.0
    assert "VideoJobError: 503 overloaded" in doc["error_detail"]
    assert result["status"] == "failed" and result["failed_status_written"] is True
    assert any(r.getMessage().startswith("S1_SAVED_OUTPUT job=job-1 output=") for r in caplog.records)


# CDR-High-1: the REAL poll loop, with its own cancellation read, on a fake HTTP client (no network).

POLL_FUNCTION = {"pixai": "_poll_task", "krea": "_poll_task", "modelslab": "_poll_for_result"}
POLL_ANSWER = {
    "pixai": {"status": "completed", "outputs": {"mediaIds": ["media-1"]}},
    "krea": {"status": "completed", "result": {"urls": ["https://krea/out.png"]}},
    "modelslab": {"status": "success", "output": ["https://ml/out.png"]},
}
BOOKINGS = {"pixai": 1, "krea": 0, "modelslab": 1}  # pixAI books after the submit, ModelsLab after the upload


class FakeHttp:
    """httpx.AsyncClient for the poll: answers ``answers`` in order (the last one repeats); counts every request."""

    def __init__(self, world: World, answers: list[dict]):
        self.w, self.answers = world, answers

    def __call__(self, *args, **kwargs):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def _answer(self, url):
        n = sum(1 for c in self.w.calls if c[0] == "http")
        self.w.calls.append(["http", [url], {}, "http"])
        body = self.answers[min(n, len(self.answers) - 1)]
        return SimpleNamespace(is_success=True, status_code=200, json=lambda: body, text="")

    async def get(self, url, **kwargs):
        return await self._answer(url)

    async def post(self, url, **kwargs):
        return await self._answer(url)


async def _run_with_real_poll(monkeypatch, world: World, which: str, answers: list[dict]):
    import httpx

    module, wire = CONVERTER_MODULES[which], CONVERTERS[which]
    real_poll = getattr(module, POLL_FUNCTION[which])

    def wire_real(mp, w):
        res = wire(mp, w)
        mp.setattr(module, POLL_FUNCTION[which], real_poll)
        return res

    monkeypatch.setitem(CONVERTERS, which, wire_real)
    monkeypatch.setattr(httpx, "AsyncClient", FakeHttp(world, answers))
    return await _run_converter(monkeypatch, world, which)


@pytest.mark.asyncio
@pytest.mark.parametrize("which", list(CONVERTERS))
async def test_converter_a_failed_cancellation_read_in_the_real_poll_keeps_polling(monkeypatch, caplog, which):
    world = World()
    world.script["get_job"] = [False, False, False, True]  # the job read, PREPARING, GENERATING, then the poll's own
    processing = {"status": "processing"} if which == "modelslab" else {"status": "pending"}
    with caplog.at_level(logging.WARNING, logger=CONVERTER_MODULES[which].__name__):
        result = await _run_with_real_poll(monkeypatch, world, which, [processing, POLL_ANSWER[which]])
    assert result == {"job_id": "job-1", "status": "completed", "image_url": "https://cdn/out.png"}
    assert _submits(world) == 1 and world.tries("record_credit") == BOOKINGS[which]
    assert world.tries("http") == 2  # the round with the failed read still polled ("processing"); the next finished
    assert world.tries("get_job") == 6  # the job read, PREPARING, GENERATING, the failed read, round 2, UPLOADING
    (record,) = [r for r in caplog.records if "cancellation check failed while polling" in r.getMessage()]
    assert record.getMessage() == "[job-1] cancellation check failed while polling; polling on"
    assert record.exc_info and record.exc_info[0] is Down


@pytest.mark.asyncio
@pytest.mark.parametrize("which", list(CONVERTERS))
async def test_converter_a_cancel_requested_during_the_real_poll_still_cancels(monkeypatch, which):
    world = World()
    world.cancel_on_get = 4  # the poll's own read
    result = await _run_with_real_poll(monkeypatch, world, which, [POLL_ANSWER[which]])
    assert result == {"job_id": "job-1", "status": "cancelled"}
    assert _submits(world) == 1 and world.tries("http") == 0 and world.job_doc["status"] == "cancelled"


# CDR-Medium-2: after the paid submit, the CANCELLED write and the retry branch's status write never raise out.


@pytest.mark.asyncio
@pytest.mark.parametrize("which", list(CONVERTERS))
async def test_converter_a_cancelled_write_failing_twice_lands_on_the_third_try(monkeypatch, caplog, which):
    world = World()
    world.cancel_on_get = 4  # the UPLOADING check (the poll is stubbed)
    world.script["update_job_status:cancelled"] = [True, True]
    with caplog.at_level(logging.WARNING, logger="app.workers.completion_guard"):
        result = await _run_converter(monkeypatch, world, which)
    assert any(r.getMessage().startswith("[job-1] writing the job's cancelled status failed (try 1/3")
               for r in caplog.records)
    assert result == {"job_id": "job-1", "status": "cancelled"}
    assert world.tries("update_job_status:cancelled") == 3 and world.guard_sleeps == [0.5, 1.5]
    assert world.job_doc["status"] == "cancelled" and _submits(world) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("which", list(CONVERTERS))
async def test_converter_a_cancelled_write_that_never_lands_returns_without_raising(monkeypatch, caplog, which):
    world = World()
    world.cancel_on_get = 4
    world.always.add("update_job_status:cancelled")
    with caplog.at_level(logging.ERROR, logger=CONVERTER_MODULES[which].__name__):
        result = await _run_converter(monkeypatch, world, which)
    assert result == {"job_id": "job-1", "status": "cancelled"}
    assert world.tries("update_job_status:cancelled") == 3 and _submits(world) == 1
    (record,) = [r for r in caplog.records
                 if r.getMessage() == "[worker-1] the cancelled status of job job-1 could not be written"]
    assert record.exc_info and record.exc_info[0] is Down


@pytest.mark.asyncio
@pytest.mark.parametrize("which", list(CONVERTERS))
async def test_converter_a_retry_status_write_failing_twice_still_retries(monkeypatch, caplog, which):
    world = World()
    _provider_fails(world, "poll", 1)
    world.script["update_job_status:generating"] = [False, False, True, True]  # 0.3, 0.5, then the retry's 0.3
    with caplog.at_level(logging.WARNING, logger="app.workers.completion_guard"):
        result = await _run_converter(monkeypatch, world, which)
    assert any(r.getMessage().startswith("[job-1] writing the job's retry status failed (try 1/3")
               for r in caplog.records)
    assert result["status"] == "completed" and _submits(world) == 2 and len(world.sleeps) == 1
    assert world.guard_sleeps == [0.5, 1.5]


@pytest.mark.asyncio
@pytest.mark.parametrize("which", list(CONVERTERS))
async def test_converter_a_retry_status_write_that_never_lands_after_the_submit_fails_the_job(monkeypatch, which):
    world = World()
    _provider_fails(world, "poll", 1)
    world.script["update_job_status:generating"] = [False, False, True, True, True]
    result = await _run_converter(monkeypatch, world, which)
    assert _submits(world) == 1 and world.sleeps == []
    doc = world.job_doc
    assert doc["status"] == "failed" and doc["error_retryable"] is False and doc["error_message"] == PAID_MESSAGE
    assert "Down: update_job_status:generating: the store is unavailable" in doc["error_detail"]
    assert result["status"] == "failed" and result["failed_status_written"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("which", list(CONVERTERS))
async def test_converter_a_retry_status_write_that_never_lands_before_the_submit_raises_as_before(monkeypatch, which):
    # Nothing is paid yet: the handler behaves as on the base (residual CDR-M2-R in the fix report).
    world = World()
    _provider_fails(world, "submit", 1)
    world.script["update_job_status:generating"] = [False, True, True, True]  # 0.3, then the retry's 0.3
    with pytest.raises(Down):
        await _run_converter(monkeypatch, world, which)
    assert _submits(world) == 1  # the one submit raised: nothing was paid
    assert world.tries("update_job_status:generating") == 4


@pytest.mark.asyncio
@pytest.mark.parametrize("which", list(CONVERTERS))
async def test_converter_a_failed_store_step_before_the_submit_is_retried_as_before(monkeypatch, which):
    world = World()
    world.script["update_job_status:preparing"] = [True]
    result = await _run_converter(monkeypatch, world, which)
    assert result["status"] == "completed" and len(world.sleeps) == 1 and _submits(world) == 1


# --- story adaptation: the credit booking after the paid call ------------------------------------------------------


@pytest.mark.asyncio
async def test_adaptation_book_text_credit_never_raises_and_books_as_before(monkeypatch, caplog):
    world = World()
    monkeypatch.setattr(adaptation, "get_credits_service", lambda: FakeCredits(world))
    monkeypatch.setattr(adaptation, "get_text_cost_from_usage", lambda model, usage: 0.04)
    job = SimpleNamespace(user_id="u1", project_id="p1", type=SimpleNamespace(value="story_adaptation"))
    await adaptation._book_text_credit(job, "job-1", "gemini", "m", "usage")
    assert world.calls[-1][:3] == ["record_credit", [], {
        "user_id": "u1", "project_id": "p1", "job_id": "job-1", "job_type": "story_adaptation",
        "provider_id": "gemini_text", "cost_usd": 0.04}]
    world.always.add("record_credit")
    with caplog.at_level(logging.WARNING, logger=adaptation.__name__):
        assert await adaptation._book_text_credit(job, "job-1", "gemini", "m", "usage") is None
    (record,) = [r for r in caplog.records if "Failed to record credit for job job-1" in r.getMessage()]
    assert record.exc_info and record.exc_info[0] is Down


@pytest.mark.asyncio
async def test_adaptation_a_failed_booking_of_a_discarded_runaway_attempt_does_not_stop_the_guard(monkeypatch):
    loop = "Okay. The prop note is complete. I'm satisfied. Done. Final. Yes. " * 400
    answers = [{"scenes": [{"prop_notes": "watch " + loop}]}, {"scenes": [{"prop_notes": "watch"}]}]
    world = World()
    world.always.add("record_credit")
    monkeypatch.setattr(adaptation, "get_credits_service", lambda: FakeCredits(world))
    monkeypatch.setattr(adaptation, "get_text_cost_from_usage", lambda model, usage: 0.01)
    monkeypatch.setattr(adaptation.settings, "story_adaptation_degeneration_max_attempts", 2)
    calls = []

    async def call():
        calls.append(1)
        return answers[len(calls) - 1], "usage"

    job = SimpleNamespace(user_id="u1", project_id="p1", type=SimpleNamespace(value="story_adaptation"))
    data, _ = await adaptation._guarded_structured(call, job_id="job-1", job=job, provider_id="gemini", model="m",
                                                   stage="story_adaptation", degeneration=[])
    assert data == {"scenes": [{"prop_notes": "watch"}]} and len(calls) == 2
    assert world.tries("record_credit") == 1
    assert world.calls[-1][2]["provider_id"] == "gemini_text"


def test_adaptation_every_booking_in_the_main_call_and_the_guard_goes_through_the_fail_open_booker():
    import inspect

    main = inspect.getsource(adaptation.process_story_adaptation)
    guarded = inspect.getsource(adaptation._guarded_structured)
    assert "record_credit(" not in main and "record_credit(" not in guarded
    assert main.count("await _book_text_credit(job, job_id, resolved_provider_id, model, _u)") == 1
    assert guarded.count("await _book_text_credit(job, job_id, provider_id, model, usage, task=stage)") == 1


# --- completion_guard.fail_after_paid ------------------------------------------------------------------------------


class _Store:
    def __init__(self, fails: int = 0):
        self.fails = fails
        self.writes: list[tuple] = []

    async def update_job_status(self, job_id, status, **kwargs):
        self.writes.append((job_id, status, kwargs))
        if self.fails:
            self.fails -= 1 if self.fails > 0 else 0
            raise Down("store down")


def _generating() -> JobStateMachine:
    machine = JobStateMachine("job-1", JobStatus.PENDING)
    machine.transition_to(JobStatus.GENERATING)
    return machine


@pytest.mark.asyncio
async def test_fail_after_paid_fails_the_job_with_its_saved_output(monkeypatch, caplog):
    sleeps: list = []

    async def fake_sleep(delay):
        sleeps.append(delay)

    monkeypatch.setattr(guard, "_sleep", fake_sleep)
    store, machine = _Store(fails=2), _generating()
    with caplog.at_level(logging.WARNING, logger="app.workers.completion_guard"):
        result = await guard.fail_after_paid(store, "job-1", Down("store down"), output={"clips": ["0-0"]},
                                             state_machine=machine, progress=0.0)
    assert machine.status is JobStatus.FAILED and sleeps == [0.5, 1.5] and len(store.writes) == 3
    job_id, status, fields = store.writes[-1]
    assert (job_id, status) == ("job-1", JobStatus.FAILED)
    assert fields == {"error_code": "provider_error", "error_message": guard.PAID_MESSAGE,
                      "error_detail": ("a step after the paid call failed (Down: store down); "
                                       "saved output: clips: 1 item(s)"),
                      "error_retryable": False, "saved_output": {"clips": ["0-0"]}, "progress": 0.0}
    assert result == {"job_id": "job-1", "status": "failed", "error_code": "provider_error",
                      "error_message": guard.PAID_MESSAGE, "failed_status_written": True}
    lines = [r.getMessage() for r in caplog.records]
    assert 'S1_SAVED_OUTPUT job=job-1 output={"clips": ["0-0"]}' in lines
    assert any(line.startswith("[job-1] failed after the paid call, not retried: provider_error") for line in lines)
    assert any(line.startswith("[job-1] writing the job's failed status failed (try 1/3") for line in lines)


@pytest.mark.asyncio
async def test_fail_after_paid_without_output_or_machine_and_a_store_that_never_lands(monkeypatch, caplog):
    async def fake_sleep(delay):
        return None

    monkeypatch.setattr(guard, "_sleep", fake_sleep)
    store = _Store(fails=-1)
    with caplog.at_level(logging.ERROR, logger="app.workers.completion_guard"):
        result = await guard.fail_after_paid(store, "job-1", VideoJobError.invalid_request("bad"))
    assert len(store.writes) == 3 and "saved_output" not in store.writes[-1][2]
    assert store.writes[-1][2]["error_code"] == "invalid_request"
    assert store.writes[-1][2]["error_detail"] == ("a step after the paid call failed (VideoJobError: bad); "
                                                   "saved output: no address recorded")
    assert result["failed_status_written"] is False
    assert not any("S1_SAVED_OUTPUT" in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_fail_after_paid_with_a_saved_output_error_uses_its_code_message_detail_and_output(monkeypatch):
    async def fake_sleep(delay):
        return None

    monkeypatch.setattr(guard, "_sleep", fake_sleep)
    error = guard.OutputSavedWriteFailed(ErrorCode.OUTPUT_SAVED_JOB_WRITE_FAILED, job_id="job-1",
                                         output={"image_url": "u"}, what=guard.JOB_STATUS, cause=Down("x"))
    store = _Store()
    result = await guard.fail_after_paid(store, "job-1", error, output={"ignored": True})
    fields = store.writes[-1][2]
    assert fields["error_code"] == JOB_WRITE_FAILED and fields["error_message"] == JOB_MESSAGE
    assert fields["error_detail"] == error.detail and fields["saved_output"] == {"image_url": "u"}
    assert result["error_code"] == JOB_WRITE_FAILED and result["error_message"] == JOB_MESSAGE


@pytest.mark.asyncio
async def test_fail_after_paid_leaves_a_terminal_machine_as_it_is(monkeypatch):
    async def fake_sleep(delay):
        return None

    monkeypatch.setattr(guard, "_sleep", fake_sleep)
    machine = _generating()
    machine.transition_to(JobStatus.COMPLETED)
    await guard.fail_after_paid(_Store(), "job-1", Down("x"), state_machine=machine)
    assert machine.status is JobStatus.COMPLETED
