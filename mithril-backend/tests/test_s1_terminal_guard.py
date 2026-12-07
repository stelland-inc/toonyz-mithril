"""S-1 (CD-88, 2026-12-07; review PV1-D1 §3 S-1, probe P-2): a failed Firestore write after a paid generation.

Before the fix every handler below moved its state machine to COMPLETED in memory before writing COMPLETED, and its
``_handle_error`` began with ``transition_to(FAILED)``, which raises from COMPLETED. A failed COMPLETED write (or a
failed record write after it, or any error after it) therefore left the job ``uploading``, its record ``generating``,
with no failure, retry or DLQ entry.

Each handler runs here end to end on fakes: its stages up to the upload are stubbed (they walk the state machine as the
real ones do and count the provider call), its completion and its ``_handle_error`` are real, and every Firestore write
goes to an in-memory store that can be told to fail. No network, no Firestore, no S3, no provider, no real sleep.

- ``test_the_success_path_writes_are_the_bases``: every write of a successful run, pinned to the base's
  (``tests/golden/s1_success_writes.json``, recorded on integration ``b2ad483bf``).
- (a) the job's COMPLETED write fails: twice (lands on the third try) and always (job FAILED with the output's address,
  not retried, in the DLQ, provider called once).
- (b) the record write after the job's COMPLETED write fails always (job stays completed, marked).
- (c) any error after the job's COMPLETED write: ``_handle_error`` of every handler with a terminal state machine.
"""

from __future__ import annotations

import io
import json
import os
import sys
from enum import Enum
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from PIL import Image

from app.core.errors import VideoJobError, classify_exception
from app.core.state_machine import JobStateMachine
from app.core.style_scorer import StyleScore
from app.models.job import JobStatus
from app.workers.handlers import (
    bg_generation,
    id_converter_generation,
    image_generation,
    panel_colorizer_generation,
    panel_generation,
    panel_splitter_generation,
    prop_design_sheet_generation,
    storyboard_editor_generation,
    video_generation,
    video_inpaint_generation,
    video_splitter_generation,
    webtoon_bubble_detect_generation,
    webtoon_reframe_generation,
)

GOLDEN = Path(__file__).parent / "golden" / "s1_success_writes.json"
RECORD = os.environ.get("S1_RECORD_GOLDEN") == "1"
JOB_WRITE_FAILED = "output_saved_job_write_failed"
RECORD_WRITE_FAILED = "output_saved_record_write_failed"
# S-1 fix pass (review 04-review.md): plain words for the page (S1R-L-3); the technical detail goes to *_detail.
JOB_MESSAGE = "The result was made and saved, but its status could not be updated. It has not been made again."
RECORD_MESSAGE = ("The result was made and saved, but this item could not be updated to show it. "
                  "It has not been made again.")
LATE_MESSAGE = "The result was saved, but a step after it did not finish. The result is kept."


# --- the fake store ------------------------------------------------------------------------------------------------


class Down(Exception):
    """The store is unavailable."""




def _plain(value):
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return repr(value)


class World:
    def __init__(self):
        self.calls: list[list] = []
        self.fail: dict[str, int] = {}  # write key -> failures left (-1: always)
        self.job_doc: dict = {}
        self.records: dict[str, dict] = {}
        self.dlq: list[str] = []
        self.sleeps: list[float] = []
        self.provider = 0
        self.kiq = AsyncMock()

    def hit(self, key: str, name: str, args, kwargs) -> None:
        self.calls.append([name, _plain(list(args)), _plain(kwargs)])
        left = self.fail.get(key, 0)
        if left:
            self.fail[key] = left - 1 if left > 0 else left
            raise Down(f"{key}: the store is unavailable")

    def tries(self, key: str) -> int:
        return sum(1 for name, args, kwargs in self.calls if _key(name, args, kwargs) == key)

    def fail_always(self, key: str) -> None:
        self.fail[key] = -1


def _key(name: str, args, kwargs) -> str:
    status = kwargs.get("status")
    if name == "update_job_status":
        status = args[1]
    if name in ("update_step",):
        status = kwargs.get("current_step")
    return f"{name}:{_plain(status)}"


class FakeQueue:
    def __init__(self, world: World, job):
        self.w = world
        self.job = job

    def _apply(self, fields: dict) -> None:
        self.w.job_doc.update({k: _plain(v) for k, v in fields.items() if v is not None})

    async def get_job(self, job_id):
        self.w.calls.append(["get_job", [job_id], {}])
        return self.job

    async def update_job(self, job_id, **kwargs):
        self.w.hit(_key("update_job", [job_id], kwargs), "update_job", [job_id], kwargs)
        self._apply(kwargs)

    async def update_job_status(self, job_id, status, **kwargs):
        self.w.hit(_key("update_job_status", [job_id, status], kwargs), "update_job_status", [job_id, status], kwargs)
        self._apply({"status": status, **kwargs})

    async def move_to_dlq(self, job_id, error_code, error_message, failure_history):
        self.w.hit("move_to_dlq", "move_to_dlq", [job_id, error_code, error_message], {})
        self.w.dlq.append(error_code)

    async def update_webtoon_bubble_detect_job(self, **kwargs):
        self.w.hit(_key("update_webtoon_bubble_detect_job", [], kwargs), "update_webtoon_bubble_detect_job", [], kwargs)
        self._apply({"status": kwargs["status"], "bubble_detect_result": kwargs.get("bubble_items")})

    async def update_webtoon_panel_job(self, **kwargs):
        self.w.hit(_key("update_webtoon_panel_job", [], kwargs), "update_webtoon_panel_job", [], kwargs)
        self._apply({"status": kwargs["status"], "image_url": kwargs.get("image_url")})


class FakeRecords:
    """A project-record service: any method is a write, applied to ``world.records[method]``."""

    def __init__(self, world: World):
        self._w = world

    def __getattr__(self, method):
        async def write(*args, **kwargs):
            self._w.hit(_key(method, list(args), kwargs), method, list(args), kwargs)
            self._w.records[method] = {**self._w.records.get(method, {}), **_plain(kwargs)}

        return write


class Job(SimpleNamespace):
    def __getattr__(self, name):  # a field a handler only logs or passes on
        return None


def _job(**fields) -> Job:
    base = dict(id="job-1", project_id="p1", user_id="u1", status=JobStatus.PENDING, type=SimpleNamespace(value="t"),
                prompt="PROMPT", aspect_ratio="16:9", max_retries=3, retry_count=0, reference_urls=[])
    return Job(**{**base, **fields})


def _machine(args, kwargs) -> JobStateMachine:
    return next(a for a in [*args, *kwargs.values()] if isinstance(a, JobStateMachine))


def _stage(world: World, *walk: JobStatus, returns=None, provider: bool = False):
    """A stubbed stage: walks the state machine as the real stage does, counts a provider call, returns ``returns``."""

    async def stage(*args, **kwargs):
        machine = _machine(args, kwargs)
        for status in walk:
            machine.transition_to(status)
        if provider:
            world.provider += 1
        return returns

    return stage


def _png(size=(64, 48)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (200, 30, 30)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture
def world(monkeypatch):
    w = World()
    try:
        from app.workers import completion_guard
    except ImportError:  # the base: no bounded retry exists
        completion_guard = None
    if completion_guard is not None:
        async def fake_sleep(delay):
            w.sleeps.append(delay)

        monkeypatch.setattr(completion_guard, "_sleep", fake_sleep)
    from app.workers import tasks

    for name in dir(tasks):  # every retry and follow-up task the handlers queue
        task = getattr(tasks, name)
        if hasattr(task, "kiq"):
            monkeypatch.setattr(task, "kiq", w.kiq)
    monkeypatch.setattr("app.services.credits.get_credits_service", lambda: MagicMock(record_credit=AsyncMock()))
    return w


def _common(monkeypatch, module, world: World, job):
    queue = FakeQueue(world, job)
    monkeypatch.setattr(module, "get_job_queue_service", lambda: queue)
    monkeypatch.setattr(module, "bind_job_context", lambda _job: None)
    for cancellation in ("check_cancellation", "_check_cancellation"):
        if hasattr(module, cancellation):
            monkeypatch.setattr(module, cancellation, AsyncMock())
    if hasattr(module, "_get_api_key"):
        monkeypatch.setattr(module, "_get_api_key", lambda *_a, **_k: "key")
    return queue


# --- one driver per handler: the whole process_* with the stages before completion stubbed -------------------------

IMAGE = {"image_url": "https://cdn/out.png", "s3_file_name": "out.png"}
VIDEO = {"video_url": "https://cdn/out.mp4", "s3_file_name": "out.mp4"}


async def run_image(mp, w, frame_id="f1"):
    m = image_generation
    _common(mp, m, w, _job(frame_id=frame_id))
    mp.setattr(m, "get_image_frame_service", lambda: FakeRecords(w))
    mp.setattr(m, "_stage_prepare", _stage(w, JobStatus.PREPARING, returns=([], [], [])))
    mp.setattr(m, "_stage_generate", _stage(w, JobStatus.GENERATING, returns=b"png", provider=True))
    mp.setattr(m, "_stage_upload", _stage(w, JobStatus.UPLOADING, returns={**IMAGE, "qa_report": {"overall_pass": True}}))
    return await m.process_image_generation("job-1", "worker-1")


async def run_bg(mp, w, bg_id="bg1"):
    m = bg_generation
    _common(mp, m, w, _job(bg_id=bg_id, bg_angle="front", bg_name="Cafe"))
    mp.setattr(m, "get_bg_angle_service", lambda: FakeRecords(w))
    mp.setattr(m, "build_bg_sheet_qa_report", lambda *a, **k: {"items": [], "overall_pass": True})
    mp.setattr(m, "_stage_prepare", _stage(w, JobStatus.PREPARING, returns=[]))
    mp.setattr(m, "_stage_generate", _stage(w, JobStatus.GENERATING, returns=b"png", provider=True))
    mp.setattr(m, "_stage_upload", _stage(w, JobStatus.UPLOADING, returns=dict(IMAGE)))
    return await m.process_bg_generation("job-1", "worker-1")


async def run_prop(mp, w, head_crop=(None, "disabled"), prop_id="prop-1"):
    m = prop_design_sheet_generation
    _common(mp, m, w, _job(prop_id=prop_id, prop_name="C_A", prop_category="character", style_retry_count=0,
                           max_style_retries=2, style_attempt=0))
    mp.setattr(m, "get_prop_design_sheet_service", lambda: FakeRecords(w))
    mp.setattr(m.settings, "judge_gate7_enabled", False, raising=False)
    mp.setattr(m, "_stage_prepare", _stage(w, JobStatus.PREPARING, returns=([], [], [], [], None)))
    mp.setattr(m, "_stage_generate", _stage(w, JobStatus.GENERATING, returns=b"png", provider=True))
    mp.setattr(m, "_stage_upload", _stage(w, JobStatus.UPLOADING, returns=dict(IMAGE)))
    mp.setattr(m, "_stage_score", AsyncMock(return_value=StyleScore(0.87, True, "ok", "")))
    mp.setattr(m, "_stage_head_crop", AsyncMock(return_value=head_crop))
    return await m.process_prop_design_sheet_generation("job-1", "worker-1")


async def run_video(mp, w):
    m = video_generation
    _common(mp, m, w, _job(scene_index=2, clip_index=3, provider_id="veo"))
    mp.setattr(m, "get_video_clip_service", lambda: FakeRecords(w))
    mp.setattr(m, "get_provider", lambda _pid: object())
    mp.setattr(m.settings, "video_technical_qc_enabled", False, raising=False)
    mp.setattr(m, "_dispatch_intent_eval", AsyncMock())
    mp.setattr(m, "_stage_submit", _stage(w, JobStatus.SUBMITTED, returns={"provider_job_id": "pj1"}, provider=True))
    mp.setattr(m, "_stage_poll", _stage(w, JobStatus.POLLING, returns=None))
    mp.setattr(m, "_stage_upload", _stage(w, JobStatus.UPLOADING, returns=dict(VIDEO)))
    return await m.process_video_generation("job-1", "worker-1")


async def run_video_inpaint(mp, w):
    m = video_inpaint_generation
    _common(mp, m, w, _job())
    mp.setattr(m, "_stage_submit", _stage(w, JobStatus.SUBMITTED, returns="op1", provider=True))
    mp.setattr(m, "_stage_poll", _stage(w, JobStatus.POLLING, returns="gs://out"))
    mp.setattr(m, "_stage_upload", _stage(w, JobStatus.UPLOADING, returns=dict(VIDEO)))
    return await m.process_video_inpaint_generation("job-1", "worker-1")


async def run_panel_colorizer(mp, w):
    m = panel_colorizer_generation
    _common(mp, m, w, _job())
    mp.setattr(m, "_stage_prepare", _stage(w, JobStatus.PREPARING, returns="prompt"))
    mp.setattr(m, "_stage_generate", _stage(w, JobStatus.GENERATING, returns=b"png", provider=True))
    mp.setattr(m, "_stage_upload", _stage(w, JobStatus.UPLOADING, returns=dict(IMAGE)))
    return await m.process_panel_colorizer_generation("job-1", "img64", [], "worker-1")


async def run_panel(mp, w):
    m = panel_generation
    _common(mp, m, w, _job())
    mp.setattr(m, "_stage_prepare", _stage(w, JobStatus.PREPARING, returns="prompt"))
    mp.setattr(m, "_stage_generate", _stage(w, JobStatus.GENERATING, returns=b"png", provider=True))
    mp.setattr(m, "_stage_upload", _stage(w, JobStatus.UPLOADING, returns=dict(IMAGE)))
    return await m.process_panel_generation("job-1", "img64", "worker-1")


async def run_storyboard_editor(mp, w):
    m = storyboard_editor_generation
    _common(mp, m, w, _job())
    mp.setattr(m, "_stage_prepare", _stage(w, JobStatus.PREPARING, returns=([], None, None)))
    mp.setattr(m, "_stage_generate", _stage(w, JobStatus.GENERATING, returns=b"png", provider=True))
    mp.setattr(m, "_stage_upload", _stage(w, JobStatus.UPLOADING, returns=dict(IMAGE)))
    return await m.process_storyboard_editor_generation("job-1", "worker-1")


BUBBLES = [{"id": "b1", "owner_panel_index": 0, "text": "hi", "kind": "speech", "image_ref": "https://cdn/b1.png"},
           {"id": "b2", "owner_panel_index": 1, "text": "yo", "kind": "speech", "image_ref": "https://cdn/b2.png"}]


async def run_bubble_detect(mp, w, bubbles=BUBBLES):
    m = webtoon_bubble_detect_generation
    _common(mp, m, w, _job(page_index=4))
    mp.setattr(m, "_stage_prepare", _stage(w, JobStatus.PREPARING, returns=b"page"))
    mp.setattr(m, "_stage_generate", _stage(w, JobStatus.GENERATING, returns=[{"box_2d": [0, 0, 1, 1]}], provider=True))
    mp.setattr(m, "_stage_upload", _stage(w, JobStatus.UPLOADING, returns=[dict(b) for b in bubbles]))
    return await m.process_webtoon_bubble_detect("job-1", api_key="key", worker_id="worker-1")


class _FakeResponse:
    def __init__(self, content: bytes):
        self.content = content

    def raise_for_status(self):
        return None


def _fake_httpx(content: bytes):
    class Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, url):
            return _FakeResponse(content)

    return SimpleNamespace(AsyncClient=Client)


def _panel_splitter(mp, w, panels):
    m = panel_splitter_generation
    _common(mp, m, w, _job(page_id="page1", page_index=1, reading_direction="rtl"))
    mp.setattr(m, "httpx", _fake_httpx(_png((200, 300))))
    mp.setattr(m, "uuid", SimpleNamespace(uuid4=lambda: "panel-uuid"))

    async def detect(*args, **kwargs):
        w.provider += 1
        return [dict(p) for p in panels], None

    mp.setattr(m, "detect_panels_with_gemini", detect)
    mp.setattr(m, "upload_image", AsyncMock(side_effect=lambda data, key, mime: f"https://cdn/{key}"))
    return m.process_panel_splitter("job-1", "https://cdn/page.png", None, "worker-1")


async def run_panel_splitter(mp, w):
    return await _panel_splitter(mp, w, [{"box_2d": [0, 0, 500, 500], "label": "P1"},
                                         {"box_2d": [500, 500, 1000, 1000], "label": "P2"}])


async def run_panel_splitter_empty(mp, w):
    return await _panel_splitter(mp, w, [])


async def run_video_splitter(mp, w):
    m = video_splitter_generation
    _common(mp, m, w, _job(source_video_url="https://cdn/v.mp4"))
    mp.setattr(m, "check_source", AsyncMock(return_value="https://cdn/v.mp4"))
    mp.setattr(m, "httpx", _fake_httpx(b"mp4"))
    mp.setattr(m, "_run_ffprobe", lambda path: {"format": {"duration": "4.0"}})
    mp.setitem(sys.modules, "scenedetect", SimpleNamespace(ContentDetector=lambda: None, detect=lambda *a: []))

    def cut(src, dst, start, end):
        w.provider += 1
        Path(dst).write_bytes(b"seg")

    mp.setattr(m, "_run_ffmpeg_cut", cut)
    mp.setattr(m, "_run_ffmpeg_extract_audio", lambda src, dst: Path(dst).write_bytes(b"aud"))
    mp.setattr(m, "upload_video", AsyncMock(side_effect=lambda data, key, mime: f"https://cdn/{key}"))
    return await m.process_video_splitter_generation("job-1", "https://cdn/v.mp4", None, "worker-1")


PLACEMENT = {"offsetX": 0, "offsetY": 10, "scaledWidth": 800, "scaledHeight": 600, "origWidth": 64, "origHeight": 48,
             "targetWidth": 800, "targetHeight": 1066}


async def run_reframe(mp, w):
    m = webtoon_reframe_generation
    _common(mp, m, w, _job(page_index=2, clip_index=5, webtoon_panel_image_ref="https://cdn/panel.png"))
    mp.setattr(m, "download_image", AsyncMock(return_value=_png()))

    async def gemini(**kwargs):
        w.provider += 1
        return _png(), None

    mp.setattr(m, "_call_gemini_generate", gemini)
    mp.setattr(m, "get_credits_service", lambda: MagicMock(record_credit=AsyncMock()))
    mp.setattr(m, "_contain_panel_in_portrait_frame", lambda *a: (b"framed", dict(PLACEMENT)))
    mp.setattr(m, "upload_image", AsyncMock(side_effect=lambda data, key, mime: f"https://cdn/{key}"))
    return await m.process_webtoon_reframe_generation("job-1", "worker-1")


def _glossary_entities() -> list[dict]:
    return [{"name": "유라", "type": "CHARACTER", "role": "main", "variants": [{"id": "C_YURA", "description": "d"}]},
            {"name": "카페", "type": "LOCATION", "role": "extra", "variants": [{"id": "L_CAFE", "description": "d"}]}]


async def run_glossary(mp, w):
    from tests.test_id_converter_character_registry import Wiring

    h = id_converter_generation
    wiring = Wiring(mp, gate=False, series_id=None, resolve=AsyncMock())
    wiring.job.max_retries, wiring.job.retry_count = 3, 0
    _common(mp, h, w, wiring.job)

    async def analyze(*args, **kwargs):
        w.provider += 1
        return _glossary_entities(), MagicMock()

    mp.setattr(h, "_analyze_glossary_with_gemini", analyze)
    mp.setattr(h, "build_id_converter_qa_report", lambda *a, **k: {"items": [], "overall_pass": True})
    return await h.process_glossary_analysis("job1")


async def run_batch(mp, w):
    from contextlib import asynccontextmanager

    from tests.test_id_converter_s3_895 import _batch_job, _wire

    h = id_converter_generation
    mp.setattr(h.settings, "id_converter_parallel_chunks_enabled", False, raising=False)

    @asynccontextmanager
    async def no_limit(provider):
        yield

    mp.setattr(h, "distributed_rate_limit", no_limit)
    job = _batch_job()
    job.max_retries, job.retry_count = 3, 0
    _wire(mp, job, "abc def\n", {})

    async def convert(chunk_text, glossary, prev, api_key, template=None):
        w.provider += 1
        return f"T[{chunk_text[:3]}]", {}

    mp.setattr(h, "_convert_chunk_with_gemini", convert)
    _common(mp, h, w, job)
    mp.setattr(h, "get_id_converter_service", lambda: FakeRecords(w))
    return await h.process_batch_conversion("job1")


# name -> (driver, the job's COMPLETED write key, the record write key after it or None, the saved output)
SITES = {
    "image": (run_image, "update_job_status:completed", "update_frame_status:completed", IMAGE),
    "bg": (run_bg, "update_job_status:completed", "update_angle_status:completed", IMAGE),
    "prop": (run_prop, "update_job_status:completed", "update_prop_design_sheet:completed", IMAGE),
    "video": (run_video, "update_job_status:completed", "update_clip_status:completed", VIDEO),
    "id_converter_batch": (run_batch, "update_job_status:completed", "update_step:completed",
                           {"completed_chunks": 1, "saved_on": "the project's ID converter document"}),
    "id_converter_glossary": (run_glossary, "update_job_status:completed", None,
                              {"entity_count": 2, "saved_on": "the project's ID converter document"}),
    "video_inpaint": (run_video_inpaint, "update_job_status:completed", None, VIDEO),
    "panel_colorizer": (run_panel_colorizer, "update_job_status:completed", None, IMAGE),
    "panel": (run_panel, "update_job_status:completed", None, IMAGE),
    "storyboard_editor": (run_storyboard_editor, "update_job_status:completed", None, IMAGE),
    "bubble_detect": (run_bubble_detect, "update_webtoon_bubble_detect_job:completed", None,
                      {"bubble_crop_urls": ["https://cdn/b1.png", "https://cdn/b2.png"]}),
    "panel_splitter": (run_panel_splitter, "update_job_status:completed", None,
                       {"panel_count": 2, "panel_urls": ["https://cdn/mithril/p1/i2v/panels/1_0_job-1.webp",
                                                         "https://cdn/mithril/p1/i2v/panels/1_1_job-1.webp"]}),
    "panel_splitter_no_panels": (run_panel_splitter_empty, "update_job_status:completed", None,
                                 {"panel_count": 0, "panel_urls": []}),
    "video_splitter": (run_video_splitter, "update_job_status:completed", None,
                       {"segment_urls": ["https://cdn/video-splitter/p1/job-1/shot_0_seg_0.mp4"],
                        "audio_url": "https://cdn/video-splitter/p1/job-1/audio.m4a"}),
    "reframe": (run_reframe, "update_webtoon_panel_job:completed", None,
                {"image_url": "https://cdn/projects/p1/webtoon/reframe/page_2/panel_5_job-1.png",
                 "reframed_image_ref": "projects/p1/webtoon/reframe/page_2/panel_5_job-1.png"}),
}
WITH_RECORD = [name for name, site in SITES.items() if site[2]]
# The record each handler names when its write after the job's completed write never lands.
RECORD_NAMES = {"image": "image frame f1", "bg": "background bg1 angle front", "prop": "prop prop-1",
                "video": "clip 2-3", "id_converter_batch": "the ID converter step"}
# The record each handler writes as on success when its job's completed write never landed (S1R-M-2): the
# method, and the fields that carry the saved result (the failed fallback carries the same fields).
RECORD_RESULT = {
    "image": ("update_frame_status", {"imageRef": "https://cdn/out.png", "s3FileName": "out.png", "jobId": "job-1"}),
    "bg": ("update_angle_status", {"imageRef": "https://cdn/out.png", "s3FileName": "out.png", "jobId": "job-1"}),
    "prop": ("update_prop_design_sheet",
             {"designSheetImageRef": "https://cdn/out.png", "s3FileName": "out.png", "jobId": "job-1"}),
    "video": ("update_clip_status",
              {"videoRef": "https://cdn/out.mp4", "s3FileName": "out.mp4", "jobId": "job-1", "providerId": "veo"}),
    "id_converter_batch": ("update_step", {"current_step": "completed"}),
}


def _marker(job_id: str, output: dict) -> str:
    return f"S1_SAVED_OUTPUT job={job_id} output={json.dumps(output, sort_keys=True, ensure_ascii=False, default=str)}"


# --- the success path is the base's ----------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(SITES))
async def test_the_success_path_writes_are_the_bases(monkeypatch, world, name):
    result = await SITES[name][0](monkeypatch, world)
    assert result["status"] == "completed"
    assert world.provider >= 1 and world.sleeps == [] and world.dlq == []
    world.kiq.assert_not_awaited()
    if RECORD:
        golden = json.loads(GOLDEN.read_text(encoding="utf-8")) if GOLDEN.exists() else {}
        golden[name] = world.calls
        GOLDEN.write_text(json.dumps(golden, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    assert world.calls == json.loads(GOLDEN.read_text(encoding="utf-8"))[name]


def test_the_saved_output_table_names_real_addresses():
    """The expected outputs above match what the drivers produce (so the failure tests assert real addresses)."""
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    for name, (_, job_key, _, output) in SITES.items():
        completed = [c for c in golden[name] if _key(*c) == job_key]
        assert len(completed) == 1, name
        text = json.dumps(completed[0], ensure_ascii=False)
        for value in output.values():
            for item in value if isinstance(value, list) else [value]:
                if isinstance(item, str) and item.startswith("https://"):
                    assert item in text, (name, item)


# --- (a) the job's COMPLETED write fails ----------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(SITES))
async def test_a_completed_write_that_fails_twice_lands_on_the_third_try(monkeypatch, world, name):
    driver, job_key, record_key, _ = SITES[name]
    world.fail[job_key] = 2
    result = await driver(monkeypatch, world)
    assert result["status"] == "completed"
    assert world.tries(job_key) == 3 and world.sleeps == [0.5, 1.5]
    assert world.job_doc["status"] == "completed"
    assert world.provider == SITES_PROVIDER_CALLS[name] and world.dlq == []
    world.kiq.assert_not_awaited()
    if record_key:
        assert world.tries(record_key) == 1
        assert next(iter(r for r in world.records.values() if r.get("status") == "completed"
                         or r.get("current_step") == "completed"))


SITES_PROVIDER_CALLS = {name: 1 for name in SITES}  # one provider call (video splitter: one ffmpeg cut) per run


@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(SITES))
async def test_a_completed_write_that_never_lands_fails_the_job_with_its_saved_output(monkeypatch, world, name, caplog):
    driver, job_key, record_key, output = SITES[name]
    caplog.set_level("ERROR", logger="app.workers.completion_guard")
    world.fail_always(job_key)
    result = await driver(monkeypatch, world)  # _handle_error returns; nothing raises

    assert result["status"] == "failed" and result["error_code"] == JOB_WRITE_FAILED
    assert world.tries(job_key) == 3 and world.sleeps == [0.5, 1.5]
    doc = world.job_doc
    assert doc["status"] == "failed" and doc["error_code"] == JOB_WRITE_FAILED
    assert doc["error_retryable"] is False
    assert doc["saved_output"] == output
    assert doc["error_message"] == JOB_MESSAGE  # plain words; the addresses and the exception are in the detail
    assert "Down" in doc["error_detail"]
    for value in output.values():
        if isinstance(value, str):
            assert value in doc["error_detail"]
    assert world.dlq == [JOB_WRITE_FAILED]
    world.kiq.assert_not_awaited()  # no retry: the provider is not called again
    assert world.provider == SITES_PROVIDER_CALLS[name]
    assert _marker(result["job_id"], output) in [r.getMessage() for r in caplog.records]
    assert result["record_restored"] is (record_key is not None)
    if record_key:  # S1R-M-2: the record shows the saved result, as on success
        method, fields = RECORD_RESULT[name]
        assert world.tries(record_key) == 1 and not any(_key(*c).endswith(":failed") and c[0] == method
                                                         for c in world.calls)
        assert {k: world.records[method].get(k) for k in fields} == fields
        assert world.records[method].get("status", "completed") == "completed"


@pytest.mark.asyncio
@pytest.mark.parametrize("name", [n for n in WITH_RECORD if n != "id_converter_batch"])
async def test_a_record_that_cannot_show_the_result_is_failed_with_the_saved_address(monkeypatch, world, name):
    driver, job_key, record_key, output = SITES[name]
    world.fail_always(job_key)
    world.fail_always(record_key)
    result = await driver(monkeypatch, world)

    method, fields = RECORD_RESULT[name]
    assert result["status"] == "failed" and result["record_restored"] is False
    assert world.tries(record_key) == 3 and world.tries(f"{method}:failed") == 1
    record = world.records[method]
    assert record["status"] == "failed" and record["error"] == JOB_MESSAGE
    assert {k: record.get(k) for k in fields} == fields
    assert world.job_doc["status"] == "failed" and world.job_doc["saved_output"] == output


@pytest.mark.asyncio
async def test_a_batch_whose_step_cannot_be_restored_keeps_its_step(monkeypatch, world, caplog):
    caplog.set_level("ERROR", logger="app.workers.completion_guard")
    world.fail_always("update_job_status:completed")
    world.fail_always("update_step:completed")
    result = await run_batch(monkeypatch, world)
    assert result["record_restored"] is False and world.tries("update_step:completed") == 3
    assert world.sleeps == [0.5, 1.5, 0.5, 1.5]  # the job's write, then the step's; the step has no failed form
    assert world.records["update_step"]["current_step"] == "processing"
    assert world.job_doc["status"] == "failed"
    assert "[job1] the ID converter step could not be written" in [r.getMessage() for r in caplog.records]


@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(SITES))
async def test_an_outage_past_the_completed_retries_still_records_the_failure(monkeypatch, world, name):
    """S1R-M-1: the FAILED write and the DLQ write get the same bounded retry."""
    driver, job_key, _, output = SITES[name]
    world.fail_always(job_key)
    world.fail["update_job_status:failed"] = 2
    world.fail["move_to_dlq"] = 2
    result = await driver(monkeypatch, world)
    assert result["status"] == "failed" and result["moved_to_dlq"] is True
    assert world.tries("update_job_status:failed") == 3 and sum(1 for c in world.calls if c[0] == "move_to_dlq") == 3
    assert world.job_doc["status"] == "failed" and world.job_doc["saved_output"] == output
    assert world.dlq == [JOB_WRITE_FAILED] and world.provider == SITES_PROVIDER_CALLS[name]
    world.kiq.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(SITES))
async def test_a_total_outage_never_raises_and_leaves_the_saved_output_in_the_log(monkeypatch, world, name, caplog):
    driver, job_key, record_key, output = SITES[name]
    caplog.set_level("ERROR", logger="app.workers.completion_guard")
    for key in (job_key, "update_job_status:failed", "move_to_dlq"):
        world.fail_always(key)
    if record_key:
        world.fail_always(record_key)
        world.fail_always(f"{RECORD_RESULT[name][0]}:failed")
    result = await driver(monkeypatch, world)
    assert result["status"] == "failed" and result["moved_to_dlq"] is False and result["record_restored"] is False
    assert world.job_doc.get("status") != "failed" and world.dlq == []
    assert world.provider == SITES_PROVIDER_CALLS[name]
    world.kiq.assert_not_awaited()
    assert _marker(result["job_id"], output) in [r.getMessage() for r in caplog.records]


# --- (b) the record write after the job's COMPLETED write fails -------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("name", WITH_RECORD)
async def test_a_record_write_that_never_lands_keeps_the_job_completed_and_marked(monkeypatch, world, name):
    driver, job_key, record_key, _ = SITES[name]
    world.fail_always(record_key)
    result = await driver(monkeypatch, world)

    assert result["status"] == "completed"
    assert result["post_completion_error_code"] == RECORD_WRITE_FAILED
    assert world.tries(job_key) == 1 and world.tries(record_key) == 3 and world.sleeps == [0.5, 1.5]
    doc = world.job_doc
    assert doc["status"] == "completed"
    assert doc["post_completion_error_code"] == RECORD_WRITE_FAILED
    assert doc["post_completion_error_message"] == RECORD_MESSAGE
    assert doc["record_write_failed"] == RECORD_NAMES[name]
    assert doc["post_completion_error_detail"].startswith(f"saving {RECORD_NAMES[name]} failed")
    assert "error_code" not in doc  # the completed job is not shown as failed
    assert not any(_key(*c) == "update_job_status:failed" for c in world.calls)
    assert world.dlq == [] and world.provider == SITES_PROVIDER_CALLS[name]
    world.kiq.assert_not_awaited()


# --- (c) any error after the job's COMPLETED write ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_error_after_the_prop_sheet_completed_keeps_it_completed(monkeypatch, world):
    """The PV1-D1 trigger: an error in the final log line, after the sheet and its prop record were written."""
    monkeypatch.setattr(prop_design_sheet_generation, "_score_text", MagicMock(side_effect=TypeError("format")))
    result = await run_prop(monkeypatch, world)
    assert result["status"] == "completed"
    assert world.job_doc["status"] == "completed"
    assert world.job_doc["post_completion_error_code"] == classify_exception(TypeError("format")).code.value
    assert world.records["update_prop_design_sheet"]["status"] == "completed"
    assert world.dlq == [] and world.provider == 1
    world.kiq.assert_not_awaited()


# Every _handle_error the fix touches, with the handler's extra positional arguments.
ERROR_HANDLERS = {
    "image": (image_generation, "_handle_error", ()),
    "bg": (bg_generation, "_handle_error", ()),
    "prop": (prop_design_sheet_generation, "_handle_error", ()),
    "video": (video_generation, "_handle_error", ()),
    "id_converter_glossary": (id_converter_generation, "_handle_glossary_error", ()),
    "id_converter_batch": (id_converter_generation, "_handle_batch_error", ()),
    "video_inpaint": (video_inpaint_generation, "_handle_error", ()),
    "panel_colorizer": (panel_colorizer_generation, "_handle_error", ("img64", [])),
    "panel": (panel_generation, "_handle_error", ("img64",)),
    "storyboard_editor": (storyboard_editor_generation, "_handle_error", ()),
    "bubble_detect": (webtoon_bubble_detect_generation, "_handle_error", ()),
    "panel_splitter": (panel_splitter_generation, "_handle_error", ("https://cdn/page.png",)),
    "video_splitter": (video_splitter_generation, "_handle_error", ("https://cdn/v.mp4",)),
    "reframe": (webtoon_reframe_generation, "_handle_error", ()),
}
RECORD_GETTERS = ("get_image_frame_service", "get_bg_angle_service", "get_prop_design_sheet_service",
                  "get_video_clip_service", "get_id_converter_service")


def _error_world(monkeypatch, world, name):
    module, fn_name, extra = ERROR_HANDLERS[name]
    job = _job(frame_id="f1", bg_id="bg1", bg_angle="front", prop_id="prop-1", scene_index=0, clip_index=0,
               completed_chunks=0, current_chunk_index=0)
    _common(monkeypatch, module, world, job)
    for getter in RECORD_GETTERS:
        if hasattr(module, getter):
            monkeypatch.setattr(module, getter, lambda: FakeRecords(world))
    machine = JobStateMachine("job-1", JobStatus.GENERATING)
    return getattr(module, fn_name), job, machine, extra


@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(ERROR_HANDLERS))
@pytest.mark.parametrize("error", [VideoJobError.internal("boom after completion"),
                                   VideoJobError.invalid_request("bad after completion")])
async def test_handle_error_on_a_completed_job_never_raises_retries_or_fails_it(monkeypatch, world, name, error):
    handle, job, machine, extra = _error_world(monkeypatch, world, name)
    machine.transition_to(JobStatus.COMPLETED)

    result = await handle(job, error, machine, *extra)

    assert result["status"] == "completed" and result["post_completion_error_code"] == error.code.value
    assert machine.status is JobStatus.COMPLETED
    assert world.job_doc == {"post_completion_error_code": error.code.value,
                             "post_completion_error_message": LATE_MESSAGE,
                             "post_completion_error_detail": error.message}
    assert world.records == {} and world.dlq == []
    world.kiq.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(ERROR_HANDLERS))
async def test_handle_error_on_a_completed_job_returns_even_when_its_mark_cannot_be_written(monkeypatch, world, name):
    handle, job, machine, extra = _error_world(monkeypatch, world, name)
    machine.transition_to(JobStatus.COMPLETED)
    world.fail_always("update_job:None")

    result = await handle(job, VideoJobError.internal("boom"), machine, *extra)

    assert result["status"] == "completed" and world.tries("update_job:None") == 3
    assert world.job_doc == {} and world.dlq == []
    world.kiq.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(ERROR_HANDLERS))
async def test_handle_error_before_completion_is_unchanged(monkeypatch, world, name):
    """A retryable error on a running job still schedules the handler's retry, exactly as on the base."""
    handle, job, machine, extra = _error_world(monkeypatch, world, name)

    result = await handle(job, VideoJobError.internal("transient"), machine, *extra)

    assert result["status"] == "retry_scheduled" and machine.status is JobStatus.FAILED
    assert world.job_doc["status"] == "pending" and world.job_doc["error_retryable"] is True
    assert "saved_output" not in world.job_doc and "post_completion_error_code" not in world.job_doc
    world.kiq.assert_awaited_once()


@pytest.mark.asyncio
async def test_a_bubble_whose_crop_failed_to_upload_is_left_out_of_the_saved_output(monkeypatch, world):
    world.fail_always("update_webtoon_bubble_detect_job:completed")
    lost = {"id": "b3", "owner_panel_index": 0, "text": "", "kind": "speech", "image_ref": ""}
    await run_bubble_detect(monkeypatch, world, bubbles=[*BUBBLES, lost])
    assert world.job_doc["saved_output"] == {"bubble_crop_urls": ["https://cdn/b1.png", "https://cdn/b2.png"]}


@pytest.mark.asyncio
async def test_a_prop_sheet_s_headless_copy_is_part_of_its_saved_output(monkeypatch, world):
    world.fail_always("update_job_status:completed")
    monkeypatch.setattr(prop_design_sheet_generation, "_upload_head_crop",
                        AsyncMock(return_value="https://cdn/out-headless.png"))
    result = await run_prop(monkeypatch, world, head_crop=(b"edited", "ok"))
    assert result["error_code"] == JOB_WRITE_FAILED
    assert world.job_doc["saved_output"] == {**IMAGE, "headless_image_url": "https://cdn/out-headless.png"}
    assert world.records["update_prop_design_sheet"]["headlessSheetImageRef"] == "https://cdn/out-headless.png"
    assert world.records["update_prop_design_sheet"]["status"] == "completed"


@pytest.mark.asyncio
@pytest.mark.parametrize("driver,record_id,method", [(run_image, "frame_id", "update_frame_status"),
                                                     (run_bg, "bg_id", "update_angle_status"),
                                                     (run_prop, "prop_id", "update_prop_design_sheet")])
async def test_a_job_with_no_record_restores_nothing_when_its_completed_write_never_lands(
        monkeypatch, world, driver, record_id, method):
    world.fail_always("update_job_status:completed")
    result = await driver(monkeypatch, world, **{record_id: None})
    assert result["status"] == "failed" and result["record_restored"] is False
    assert world.sleeps == [0.5, 1.5]  # only the job's write was retried
    assert not any(c[0] == method and c[2].get("status") != "generating" for c in world.calls)
