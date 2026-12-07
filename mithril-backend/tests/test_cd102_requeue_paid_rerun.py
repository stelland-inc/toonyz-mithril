"""CD-102 (2026-12-07, CD-101 finding F-1): a failed store or S3 step after the paid output never requeues the provider.

On the base, every handler with a ``_handle_error`` requeue (S-1's list) sent any retryable error to
``retry_failed_*_job``, which runs the whole handler again, the paid provider call included. S-1 guarded only the
COMPLETED write and the record write after it; a progress or status write, a cancellation read, the S3 upload or any
other step between the paid call and COMPLETED still paid the provider again (``classify_exception`` reads a store
error as a retryable ``provider_error``).

Each handler runs here end to end with its real stages from the paid call on: the store (the S-1 harness's ``World``),
S3, the provider, the credit ledger and every sleep are fakes. No network, no Firestore, no S3, no provider.

- ``test_the_calls_are_the_bases``: the success path, and every failure that must behave exactly as before (a provider
  failure before the paid output, a provider step after a paid submit, a batch's resume), pinned to a recording made on
  the base (``tests/golden/cd102_success_calls.json``, ``CD102_RECORD_GOLDEN=1`` on integration ``45c5887a4``).
- ``test_a_step_after_the_paid_output_that_never_lands``: each store or S3 step after the paid output fails on every
  try: a progress/status write or a cancellation read is ridden out (the job completes); the upload and any other step
  fail the job, not retryable, with its saved output, a DLQ entry and the record ``failed``; never a second provider
  call or a queued retry.
- The guard's own pieces (``completion_guard``): the marker, the skippable write, the cancellation read, the upload
  retry, the provider-failure tag, the settle path's outage behaviour.

Video splitter has no paid call (ffprobe, scene detection and ffmpeg cuts run locally) and is unchanged.
"""

from __future__ import annotations

import json
import logging
import os
import re
import socket
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.errors import ErrorCode, VideoJobError
from app.core.state_machine import JobStateMachine
from app.core.style_scorer import StyleScore
from app.models.job import JobStatus
from app.workers import completion_guard as guard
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
    webtoon_bubble_detect_generation,
    webtoon_reframe_generation,
)
from tests.test_s1_terminal_guard import (
    Down,
    FakeQueue,
    FakeRecords,
    World,
    _fake_httpx,
    _job,
    _key,
    _plain,
    _png,
)

GOLDEN = Path(__file__).parent / "golden" / "cd102_success_calls.json"
RECORD = os.environ.get("CD102_RECORD_GOLDEN") == "1"
PAID_MESSAGE = "The result was made, but a step after it did not finish. It has not been made again."

# --- the fake world: the S-1 store, plus failures that start at a given call, and a counted provider -------------


class W(World):
    def __init__(self):
        super().__init__()
        self.plan: dict[str, tuple[int, int]] = {}  # key -> (first failing call, 1-based; how many: -1 always)
        self.provider_errors: list[BaseException | None] = []  # per provider call: raise this
        self.cancel_at: int | None = None  # the cancellation read (1-based) that finds the job cancelled
        self.s3: dict[str, object] = {}
        self.content_types: list[str | None] = []  # each S3 upload's content type, in order
        self.bookings: list[dict] = []  # each credit booking's provider and cost
        self.sent: list[str] = []  # each chunk text sent to the batch's provider
        self.score = StyleScore(0.87, True, "ok", "")

    def hit(self, key: str, name: str, args, kwargs) -> None:
        super().hit(key, name, args, kwargs)
        if key in self.plan:
            start, count = self.plan[key]
            n = self.tries(key)
            if n >= start and (count < 0 or n < start + count):
                raise Down(f"{key}: the store is unavailable")

    def call_provider(self, name: str):
        self.provider += 1
        self.calls.append(["provider", [name], {}])
        if self.provider_errors:
            error = self.provider_errors.pop(0)
            if error is not None:
                raise error


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Every store, S3 and provider here is a fake; a socket that tries to connect (a mutant reaching a real client)
    fails the test instead of opening a connection."""

    def refuse(self, *args, **kwargs):
        raise OSError("CD-102 tests: no network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)


@pytest.fixture
def make_world(monkeypatch):
    """A fresh world per run, with the guard's sleeps and every queued task faked (a world per run: a probe first)."""

    def make() -> W:
        w = W()

        async def fake_sleep(delay):
            w.sleeps.append(delay)

        monkeypatch.setattr(guard, "_sleep", fake_sleep)
        from app.workers import tasks

        for name in dir(tasks):
            task = getattr(tasks, name)
            if hasattr(task, "kiq"):
                monkeypatch.setattr(task, "kiq", w.kiq)
        monkeypatch.setattr("app.services.credits.get_credits_service", lambda: MagicMock(record_credit=AsyncMock()))
        return w

    return make


def _setup(mp, module, w: W, job) -> FakeQueue:
    queue = FakeQueue(w, job)
    mp.setattr(module, "get_job_queue_service", lambda: queue)
    mp.setattr(module, "bind_job_context", lambda _job: None)
    for name in ("check_cancellation", "_check_cancellation"):
        if hasattr(module, name):
            mp.setattr(module, name, _reader(module, w))
    if hasattr(module, "_get_api_key"):
        mp.setattr(module, "_get_api_key", lambda *_a, **_k: "key")
    return queue


def _reader(module, w: W):
    async def read(job_id):
        w.hit("cancel_read:None", "cancel_read", [job_id], {})
        if w.cancel_at is not None and w.tries("cancel_read:None") == w.cancel_at:
            raise module.CancellationRequested(f"Job {job_id} was cancelled")

    return read


def _uploader(w: W, name: str):
    async def upload(data, key, *args, **kwargs):
        w.hit(f"{name}:None", name, [key], {})
        w.content_types.append(args[0] if args else kwargs.get("content_type"))
        return f"https://cdn/{key}"

    return upload


def _stage(walk: tuple[JobStatus, ...], returns=None):
    """A stubbed stage before the paid call: walks the state machine as the real one does."""

    async def stage(*args, **kwargs):
        machine = next(a for a in [*args, *kwargs.values()] if isinstance(a, JobStateMachine))
        for status in walk:
            machine.transition_to(status)
        return returns

    return stage


class ImageProvider:
    def __init__(self, w: W):
        self.w = w

    def validate_request(self, request):
        return None

    async def generate_image(self, request, api_key):
        self.w.call_provider("generate_image")
        return _png()


async def _image_call(w: W, *args, **kwargs) -> bytes:
    w.call_provider("generate")
    return _png()


# --- one driver per handler: the real stages from the paid call on ----------------------------------------------


async def drive_bg(mp, w, **fields):
    m = bg_generation
    _setup(mp, m, w, _job(**{"bg_id": "bg1", "bg_angle": "front", "bg_name": "Cafe", **fields}))
    mp.setattr(m, "get_bg_angle_service", lambda: FakeRecords(w))
    mp.setattr(m, "build_bg_sheet_qa_report", lambda *a, **k: {"items": [], "overall_pass": True})
    mp.setattr(m, "gemini_image_provider", ImageProvider(w))
    mp.setattr(m, "upload_image", _uploader(w, "upload_image"))
    return await m.process_bg_generation("job-1", "worker-1")


async def drive_image(mp, w, provider=None, **fields):
    m = image_generation
    _setup(mp, m, w, _job(**{"frame_id": "f1", **fields}))
    mp.setattr(m, "get_image_frame_service", lambda: FakeRecords(w))
    mp.setattr(m, "_stage_prepare", _stage((JobStatus.PREPARING,), returns=([], [], [])))
    mp.setattr(m, "gemini_image_provider", provider or ImageProvider(w))
    mp.setattr(m, "upload_image", _uploader(w, "upload_image"))
    return await m.process_image_generation("job-1", "worker-1")


async def drive_panel(mp, w):
    m = panel_generation
    _setup(mp, m, w, _job())
    mp.setattr(m, "_stage_prepare", _stage((JobStatus.PREPARING,), returns="prompt"))
    mp.setattr(m, "generate_panel_image_for_provider", lambda **k: _image_call(w))
    mp.setattr(m, "upload_image", _uploader(w, "upload_image"))
    return await m.process_panel_generation("job-1", "img64", "worker-1")


async def drive_panel_colorizer(mp, w):
    m = panel_colorizer_generation
    _setup(mp, m, w, _job())
    mp.setattr(m, "_stage_prepare", _stage((JobStatus.PREPARING,), returns="prompt"))
    mp.setattr(m, "generate_colorized_image_for_provider", lambda **k: _image_call(w))
    mp.setattr(m, "upload_image", _uploader(w, "upload_image"))
    return await m.process_panel_colorizer_generation("job-1", "img64", [], "worker-1")


async def drive_storyboard_editor(mp, w):
    m = storyboard_editor_generation
    _setup(mp, m, w, _job(operation="generate"))
    mp.setattr(m, "_stage_prepare", _stage((JobStatus.PREPARING,), returns=([], None, None)))
    mp.setattr(m, "genai", SimpleNamespace(Client=lambda api_key: None))
    mp.setattr(m, "_call_gemini_generate", lambda *a, **k: _image_call(w))
    mp.setattr(m, "upload_image", _uploader(w, "upload_image"))
    return await m.process_storyboard_editor_generation("job-1", "worker-1")


async def drive_prop(mp, w, **fields):
    m = prop_design_sheet_generation
    job = _job(**{"prop_id": "prop-1", "prop_name": "C_A", "prop_category": "character", "style_retry_count": 0,
                  "max_style_retries": 2, "style_attempt": 0, **fields})
    _setup(mp, m, w, job)
    mp.setattr(m, "get_prop_design_sheet_service", lambda: FakeRecords(w))
    mp.setattr(m.settings, "judge_gate7_enabled", False, raising=False)
    mp.setattr(m, "_stage_prepare", _stage((JobStatus.PREPARING,), returns=([], [], [], [], None)))
    mp.setattr(m, "_generate_with_gemini", lambda *a, **k: _image_call(w))
    mp.setattr(m, "upload_image", _uploader(w, "upload_image"))

    async def score(*args, **kwargs):
        w.hit("score:None", "score", [], {})
        return w.score

    mp.setattr(m, "_stage_score", score)
    mp.setattr(m, "_stage_head_crop", AsyncMock(return_value=(None, "disabled")))
    return await m.process_prop_design_sheet_generation("job-1", "worker-1")


class VideoProvider:
    id = "veo"

    def __init__(self, w: W, statuses):
        self.w = w
        self.statuses = list(statuses)

    def validate_request(self, request):
        return None

    async def submit_job(self, request, api_key):
        self.w.call_provider("submit_job")
        return SimpleNamespace(job_id="pj1")

    def get_constraints(self):
        return SimpleNamespace(polling=SimpleNamespace(interval_ms=0, max_attempts=8))

    async def check_status(self, provider_job_id, api_key):
        self.w.hit("check_status:None", "check_status", [provider_job_id], {})
        status = self.statuses.pop(0) if self.statuses else "running"
        return SimpleNamespace(status=status, total_tokens=None, error="the render failed")

    async def download_video(self, provider_job_id, api_key):
        self.w.hit("download_video:None", "download_video", [provider_job_id], {})
        return b"mp4"


# Six polls: a cancellation read at the sixth (attempt 5), then completed.
POLLS = ["running"] * 5 + ["completed"]


async def drive_video(mp, w, statuses=POLLS):
    m = video_generation
    _setup(mp, m, w, _job(scene_index=2, clip_index=3, provider_id="veo", duration=5))
    provider = VideoProvider(w, statuses)
    mp.setattr(m, "get_video_clip_service", lambda: FakeRecords(w))
    mp.setattr(m, "get_provider", lambda _pid: provider)
    mp.setattr(m.settings, "video_technical_qc_enabled", False, raising=False)
    mp.setattr(m, "_dispatch_intent_eval", AsyncMock())
    mp.setattr(m, "upload_video", _uploader(w, "upload_video"))
    return await m.process_video_generation("job-1", "worker-1")


async def drive_video_poll_fails(mp, w):
    return await drive_video(mp, w, statuses=["running", "failed"])


async def drive_video_poll_times_out(mp, w):
    return await drive_video(mp, w, statuses=["running"] * 8)


def _inpaint_vertex(w: W, polls):
    polls = list(polls)

    async def submit(**kwargs):
        w.call_provider("submit_inpaint_job")
        return "operations/op1"

    async def poll(**kwargs):
        w.hit("poll_inpaint_job:None", "poll_inpaint_job", [kwargs["operation_name"]], {})
        return polls.pop(0) if polls else {"done": False, "error": None}

    async def download(**kwargs):
        w.hit("download_video_from_gcs:None", "download_video_from_gcs", [kwargs["gcs_uri"]], {})
        return b"mp4"

    return SimpleNamespace(submit_inpaint_job=submit, poll_inpaint_job=poll, download_video_from_gcs=download,
                           POLL_MAX_ATTEMPTS=8, POLL_INTERVAL_SECONDS=0)


INPAINT_POLLS = [{"done": False, "error": None}] * 5 + [
    {"done": True, "error": None, "videos": [{"gcsUri": "gs://out/v.mp4"}]}]


async def drive_video_inpaint(mp, w, polls=INPAINT_POLLS):
    m = video_inpaint_generation
    _setup(mp, m, w, _job(video_gcs_uri="gs://in/p1/video.mp4", mask_gcs_uri="gs://in/p1/mask.png"))
    for name, value in (("vertex_service_account_json", "{}"), ("vertex_ai_project_id", "vp"),
                        ("gcs_output_bucket", "out"), ("vertex_ai_location", "us")):
        mp.setattr(m.settings, name, value, raising=False)
    mp.setattr(m, "check_project", AsyncMock())
    mp.setattr(m, "gcs_upload_ok", lambda *a: True)
    mp.setattr(m, "vertex_inpaint", _inpaint_vertex(w, polls))
    mp.setattr(m, "upload_video", _uploader(w, "upload_video"))
    return await m.process_video_inpaint_generation("job-1", "worker-1")


async def drive_video_inpaint_poll_fails(mp, w):
    return await drive_video_inpaint(mp, w, polls=[{"done": False, "error": None}, {"done": True, "error": "bad"}])


async def drive_panel_splitter(mp, w):
    m = panel_splitter_generation
    _setup(mp, m, w, _job(page_id="page1", page_index=1, reading_direction="rtl"))
    mp.setattr(m, "httpx", _fake_httpx(_png((200, 300))))
    mp.setattr(m, "uuid", SimpleNamespace(uuid4=lambda: "panel-uuid"))

    async def detect(*args, **kwargs):
        w.call_provider("detect_panels")
        return [{"box_2d": [0, 0, 500, 500], "label": "P1"}, {"box_2d": [500, 500, 1000, 1000], "label": "P2"}], None

    mp.setattr(m, "detect_panels_with_gemini", detect)
    mp.setattr(m, "upload_image", _uploader(w, "upload_image"))
    return await m.process_panel_splitter("job-1", "https://cdn/page.png", None, "worker-1")


async def drive_bubble_detect(mp, w):
    m = webtoon_bubble_detect_generation
    _setup(mp, m, w, _job(page_index=4))
    mp.setattr(m, "_stage_prepare", _stage((JobStatus.PREPARING,), returns=_png((400, 600))))

    async def detect(image_bytes, api_key):
        w.call_provider("detect_bubbles")
        return [{"box_2d": [100, 100, 300, 300], "text": "hi", "kind": "speech"},
                {"box_2d": [500, 500, 700, 700], "text": "yo", "kind": "thought"}], None

    mp.setattr(m, "_detect_bubbles_gemini", detect)
    mp.setattr(m, "get_credits_service", lambda: SimpleNamespace(record_credit=_booking(w)))
    mp.setattr(m, "uuid", SimpleNamespace(uuid4=_counter("bubble")))
    mp.setattr(m, "upload_image", _uploader(w, "upload_image"))
    return await m.process_webtoon_bubble_detect("job-1", api_key="key", worker_id="worker-1")


def _counter(prefix: str):
    seen = []

    def next_id():
        seen.append(1)
        return f"{prefix}-{len(seen)}"

    return next_id


def _booking(w: W):
    async def record_credit(**kwargs):
        w.hit("record_credit:None", "record_credit", [], {"provider_id": kwargs.get("provider_id")})
        w.bookings.append({"provider_id": kwargs.get("provider_id"), "cost_usd": kwargs.get("cost_usd")})

    return record_credit


PLACEMENT = {"offsetX": 0, "offsetY": 10, "scaledWidth": 800, "scaledHeight": 600, "origWidth": 64, "origHeight": 48,
             "targetWidth": 800, "targetHeight": 1066}


async def drive_reframe(mp, w, cleaned=None, **fields):
    m = webtoon_reframe_generation
    _setup(mp, m, w, _job(**{"page_index": 2, "clip_index": 5, "webtoon_panel_image_ref": "https://cdn/panel.png",
                             **fields}))
    mp.setattr(m, "download_image", AsyncMock(return_value=_png()))

    async def gemini(**kwargs):
        w.call_provider("gemini_cleanup")
        return (_png() if cleaned is None else cleaned), None

    mp.setattr(m, "_call_gemini_generate", gemini)
    mp.setattr(m, "get_credits_service", lambda: SimpleNamespace(record_credit=_booking(w)))
    mp.setattr(m, "_contain_panel_in_portrait_frame", lambda *a: (b"framed", dict(PLACEMENT)))
    mp.setattr(m, "upload_image", _uploader(w, "upload_image"))
    return await m.process_webtoon_reframe_generation("job-1", "worker-1")


def _glossary_entities() -> list[dict]:
    return [{"name": "유라", "type": "CHARACTER", "role": "main", "variants": [{"id": "C_YURA", "description": "d"}]},
            {"name": "카페", "type": "LOCATION", "role": "extra", "variants": [{"id": "L_CAFE", "description": "d"}]}]


async def drive_glossary(mp, w, entities=None):
    from tests.test_id_converter_character_registry import Wiring

    h = id_converter_generation
    wiring = Wiring(mp, gate=False, series_id=None, resolve=AsyncMock())
    wiring.job.max_retries, wiring.job.retry_count = 3, 0
    _setup(mp, h, w, wiring.job)

    async def analyze(*args, **kwargs):
        w.call_provider("analyze_glossary")
        return (_glossary_entities() if entities is None else entities), MagicMock()

    async def upload_json(key, value, bucket=None):
        w.hit("upload_json_object:None", "upload_json_object", [key], {})
        w.s3[key] = value

    mp.setattr(h, "_analyze_glossary_with_gemini", analyze)
    mp.setattr(h, "get_id_converter_service", lambda: FakeRecords(w))
    mp.setattr(h, "upload_json_object", upload_json)
    mp.setattr(h.settings, "pictures_bucket", "pics", raising=False)
    mp.setattr(h, "build_id_converter_qa_report", lambda *a, **k: {"items": [], "overall_pass": True})
    return await h.process_glossary_analysis("job1")


def _batch(mp, w, *, inline: bool = False, span: bool = False, repair: bool = False, job_fields=None):
    from contextlib import asynccontextmanager

    h = id_converter_generation
    mp.setattr(h.settings, "id_converter_parallel_chunks_enabled", False, raising=False)
    mp.setattr(h.settings, "pictures_bucket", "pics", raising=False)

    @asynccontextmanager
    async def no_limit(provider):
        yield

    mp.setattr(h, "distributed_rate_limit", no_limit)
    job = SimpleNamespace(
        id="job1", project_id="proj", user_id="u", type=SimpleNamespace(value="id_converter_batch"),
        status=JobStatus.PENDING, source_key=None if inline else "mithril/proj/id-converter/source.txt",
        chunks_data=[{"originalIndex": 0, "originalText": "abc"}, {"originalIndex": 1, "originalText": "def"}]
        if inline else None,
        completed_chunks=0, total_chunks=None, current_chunk_index=0, glossary_result=[],
        cancellation_requested=False, max_retries=3, retry_count=0, chapter_sources=None,
        completed_chunk_indexes=None,
    )
    for name, value in (job_fields or {}).items():
        setattr(job, name, value)
    _setup(mp, h, w, job)
    mp.setattr(h, "get_id_converter_service", lambda: FakeRecords(w))
    mp.setattr(h, "record_prompt_call", AsyncMock())
    mp.setattr(h, "validate_id_converter_batch_chunk_output", lambda *a, **k: None)
    mp.setattr(h, "_tagging_mode",
               AsyncMock(return_value=h.SPAN_MODE if span else h.REPAIR_MODE if repair else None))
    mp.setattr(h, "create_chunks", lambda text: [{"originalIndex": 0, "originalText": "abc\n"},
                                                 {"originalIndex": 1, "originalText": "def\n"}])

    async def download(key, bucket=None):
        w.hit("download_text_object:None", "download_text_object", [key], {})
        return "abc\ndef\n" if key == job.source_key else w.s3[key]

    async def upload(key, text, bucket=None):
        w.hit("upload_text_object:None", "upload_text_object", [key], {})
        w.s3[key] = text

    async def upload_json(key, value, bucket=None):
        w.hit("upload_json_object:None", "upload_json_object", [key], {})
        w.s3[key] = value

    async def download_json(key, bucket=None):
        w.hit("download_json_object:None", "download_json_object", [key], {})
        return w.s3[key]

    async def convert(chunk_text, glossary, prev, api_key, template=None):
        w.call_provider("convert_chunk")
        w.sent.append(chunk_text)
        return f"T[{chunk_text[:3]}]", {}

    async def span_tagger(prompt, api_key):
        w.call_provider("span_tagger")
        return "", {}

    mp.setattr(h, "download_text_object", download)
    mp.setattr(h, "upload_text_object", upload)
    mp.setattr(h, "upload_json_object", upload_json)
    mp.setattr(h, "download_json_object", download_json)
    mp.setattr(h, "_convert_chunk_with_gemini", convert)
    mp.setattr(h, "_call_span_tagger", span_tagger)
    mp.setattr("app.services.credits.get_text_cost_from_usage", lambda *a: 0.0)
    return h.process_batch_conversion("job1")


async def drive_batch(mp, w):
    return await _batch(mp, w)


async def drive_batch_inline(mp, w):
    return await _batch(mp, w, inline=True)


async def drive_batch_span(mp, w):
    return await _batch(mp, w, span=True)


DRIVERS = {
    "bg": drive_bg, "image": drive_image, "panel": drive_panel, "panel_colorizer": drive_panel_colorizer,
    "storyboard_editor": drive_storyboard_editor, "prop": drive_prop, "video": drive_video,
    "video_inpaint": drive_video_inpaint, "panel_splitter": drive_panel_splitter,
    "bubble_detect": drive_bubble_detect, "reframe": drive_reframe, "id_converter_glossary": drive_glossary,
    "id_converter_batch": drive_batch, "id_converter_batch_inline": drive_batch_inline,
    "id_converter_batch_span": drive_batch_span,
}
# The record each handler's failed form is written to, with the method's identity fields.
# The provider each handler names in its saved output.
PROVIDERS = {"bg": "gemini", "image": "gemini", "panel": "gemini", "panel_colorizer": "flux_klein",
             "storyboard_editor": "gemini", "prop": "gemini", "video": "veo", "video_inpaint": "vertex_inpaint",
             "panel_splitter": "gemini", "bubble_detect": "gemini", "reframe": "gemini_flash",
             "id_converter_glossary": "gemini", "id_converter_batch": "gemini", "id_converter_batch_inline": "gemini",
             "id_converter_batch_span": "gemini"}
RECORDS = {"bg": "update_angle_status", "image": "update_frame_status", "prop": "update_prop_design_sheet",
           "video": "update_clip_status"}


# --- the recording: the success path and every failure that must stay as before ------------------------------------


def _fail_provider(w: W, at: int = 0):
    w.provider_errors = [None] * at + [Down("the provider is unavailable")]


SCENARIOS = {
    **{f"{name}/success": (name, None) for name in DRIVERS},
    # A provider failure before the paid output: requeued exactly as before.
    **{f"{name}/provider_fails": (name, _fail_provider) for name in DRIVERS},
    # A provider step after a paid submit (a poll that fails, a render reported failed, a poll timeout): as before.
    "video/poll_raises": ("video", lambda w: w.plan.update({"check_status:None": (3, -1)})),
    "video/render_failed": ("video_poll_fails", None),
    "video/poll_times_out": ("video_poll_times_out", None),
    "video_inpaint/poll_raises": ("video_inpaint", lambda w: w.plan.update({"poll_inpaint_job:None": (2, -1)})),
    "video_inpaint/render_failed": ("video_inpaint_poll_fails", None),
    # The batch resumes: the second chunk's provider call fails once the first chunk is saved; a write after every
    # chunk is saved fails. Both are requeued (a resume that pays for nothing already made), as before.
    "id_converter_batch/second_chunk_fails": ("id_converter_batch", lambda w: _fail_provider(w, at=1)),
    "id_converter_batch/final_write_fails": ("id_converter_batch",
                                             lambda w: w.plan.update({"upload_text_object:None": (3, -1)})),
    "id_converter_batch_inline/second_chunk_fails": ("id_converter_batch_inline", lambda w: _fail_provider(w, at=1)),
    "id_converter_batch_span/second_chunk_fails": ("id_converter_batch_span", lambda w: _fail_provider(w, at=1)),
    # A real cancellation after the paid output still cancels.
    "bg/cancelled_after_paid": ("bg", lambda w: setattr(w, "cancel_at", 3)),
}
EXTRA_DRIVERS = {"video_poll_fails": drive_video_poll_fails, "video_poll_times_out": drive_video_poll_times_out,
                 "video_inpaint_poll_fails": drive_video_inpaint_poll_fails}


CLOCK_FIELDS = {"cancelled_at", "completed_at", "generated_at"}  # wall-clock stamps
STAMP = re.compile(r"\d{13}")  # a millisecond stamp in a file name (generate_bg_filename)


def _normal(value):
    """The recording without wall-clock stamps or the retry delay's jitter."""
    if isinstance(value, dict):
        return {k: ("<delay>" if k == "retry_after" else _normal(v)) for k, v in value.items() if k not in CLOCK_FIELDS}
    if isinstance(value, list):
        return [_normal(v) for v in value]
    if isinstance(value, str):
        return STAMP.sub("<ms>", value)
    return value


async def _run(mp, w: W, name: str, **kwargs):
    return await {**DRIVERS, **EXTRA_DRIVERS}[name](mp, w, **kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", list(SCENARIOS))
async def test_the_calls_are_the_bases(monkeypatch, make_world, scenario):
    name, setup = SCENARIOS[scenario]
    w = make_world()
    if setup:
        setup(w)
    result = await _run(monkeypatch, w, name)
    assert w.sleeps == []
    recorded = _normal({"result": _plain(result), "calls": w.calls, "kiq": len(w.kiq.await_args_list)})
    if RECORD:
        golden = json.loads(GOLDEN.read_text(encoding="utf-8")) if GOLDEN.exists() else {}
        golden[scenario] = recorded
        GOLDEN.write_text(json.dumps(golden, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    assert recorded == json.loads(GOLDEN.read_text(encoding="utf-8"))[scenario]


# --- a step after the paid output fails on every try ---------------------------------------------------------------


def _raiser(w: W, key: str, real):
    """``real`` with a counted step in front of it, so a plan can fail it (a bug after the paid output)."""

    def call(*args, **kwargs):
        w.hit(key, key.split(":")[0], [], {})
        return real(*args, **kwargs)

    return call


def _bug(module_attr: str):
    """Setup: the module's ``module_attr`` raises (a pure step after the paid output, standing for any bug)."""

    def setup(mp, module, w):
        mp.setattr(module, module_attr, _raiser(w, "bug:None", getattr(module, module_attr)))

    return setup


MODULES = {"bg": bg_generation, "image": image_generation, "panel": panel_generation,
           "panel_colorizer": panel_colorizer_generation, "storyboard_editor": storyboard_editor_generation,
           "prop": prop_design_sheet_generation, "video": video_generation, "video_inpaint": video_inpaint_generation,
           "panel_splitter": panel_splitter_generation, "bubble_detect": webtoon_bubble_detect_generation,
           "reframe": webtoon_reframe_generation, "id_converter_glossary": id_converter_generation,
           "id_converter_batch": id_converter_generation, "id_converter_batch_inline": id_converter_generation,
           "id_converter_batch_span": id_converter_generation}

# (handler, step, the failing key, which of its calls after the first paid call fails first, the outcome, setup)
# skip: ridden out (bounded retry, then left out), the job completes. read: a cancellation read, not retried, not a
# cancellation; the job completes. once: a fail-open step (a credit booking, tried once), the job completes. fail:
# FAILED, not retryable, saved output, DLQ, record failed; never a second paid call. resume (R-2): a batch chunk's
# save, requeued as before (the resume pays only for that chunk; tests below show the resume and the last retry).
IMAGE_STEPS = [("progress", "update_job:None", 1, "skip"), ("cancel read", "cancel_read:None", 1, "read"),
               ("uploading status", "update_job_status:uploading", 1, "skip"),
               ("upload", "upload_image:None", 1, "fail")]
CASES = [
    *[("bg", *step) for step in IMAGE_STEPS],
    ("bg", "filename (a bug)", "bug:None", 1, "fail", _bug("generate_bg_filename")),
    *[("image", *step) for step in IMAGE_STEPS],
    ("image", "filename (a bug)", "bug:None", 1, "fail", _bug("generate_image_filename")),
    ("panel", "uploading status", "update_job_status:uploading", 1, "skip"),
    ("panel", "upload", "upload_image:None", 1, "fail"),
    ("panel", "filename (a bug)", "bug:None", 1, "fail", _bug("generate_panel_filename")),
    *[("panel_colorizer", *step) for step in IMAGE_STEPS],
    *[("storyboard_editor", *step) for step in IMAGE_STEPS],
    *[("prop", *step) for step in IMAGE_STEPS],
    ("video", "submitted status", "update_job_status:submitted", 1, "fail"),
    ("video", "cancel read after the submit", "cancel_read:None", 1, "read"),
    ("video", "cancel read in the poll", "cancel_read:None", 2, "read"),
    ("video", "polling status", "update_job_status:polling", 1, "skip"),
    ("video", "poll progress", "update_job:None", 1, "skip"),
    ("video", "uploading status", "update_job_status:uploading", 1, "skip"),
    ("video", "download", "download_video:None", 1, "fail"),
    ("video", "upload", "upload_video:None", 1, "fail"),
    ("video", "filename (a bug)", "bug:None", 1, "fail", _bug("generate_video_filename")),
    ("video_inpaint", "submitted status", "update_job_status:submitted", 1, "fail"),
    ("video_inpaint", "cancel read after the submit", "cancel_read:None", 1, "read"),
    ("video_inpaint", "cancel read in the poll", "cancel_read:None", 2, "read"),
    ("video_inpaint", "polling status", "update_job_status:polling", 1, "skip"),
    ("video_inpaint", "poll progress", "update_job:None", 1, "skip"),
    ("video_inpaint", "uploading status", "update_job_status:uploading", 1, "skip"),
    ("video_inpaint", "download", "download_video_from_gcs:None", 1, "fail"),
    ("video_inpaint", "upload", "upload_video:None", 1, "fail"),
    ("panel_splitter", "cancel read", "cancel_read:None", 1, "read"),
    ("panel_splitter", "uploading status", "update_job_status:uploading", 1, "skip"),
    ("panel_splitter", "page address", "update_job:None", 1, "fail"),
    ("panel_splitter", "progress", "update_job_status:uploading", 2, "skip"),
    ("panel_splitter", "panel progress", "update_job_status:uploading", 3, "skip"),
    ("panel_splitter", "panel upload (left out, as before)", "upload_image:None", 1, "skip"),
    ("panel_splitter", "a panel's encoding (a bug)", "bug:None", 1, "fail", _bug("fit_for_webp")),
    ("bubble_detect", "credit booking", "record_credit:None", 1, "once"),
    ("bubble_detect", "progress", "update_job:None", 1, "skip"),
    ("bubble_detect", "cancel read", "cancel_read:None", 1, "read"),
    ("bubble_detect", "uploading status", "update_job_status:uploading", 1, "skip"),
    ("bubble_detect", "crop upload (left out, as before)", "upload_image:None", 1, "skip"),
    ("bubble_detect", "last progress", "update_job:None", 2, "skip"),
    ("bubble_detect", "page size (a bug)", "bug:None", 1, "fail", _bug("_page_dimensions")),
    ("reframe", "credit booking", "record_credit:None", 1, "once"),
    ("reframe", "progress", "update_job:None", 1, "skip"),
    ("reframe", "later progress", "update_job:None", 2, "skip"),
    ("reframe", "cancel read", "cancel_read:None", 1, "read"),
    ("reframe", "uploading status", "update_job_status:uploading", 1, "skip"),
    ("reframe", "upload", "upload_image:None", 1, "fail"),
    ("reframe", "upload key (a bug)", "bug:None", 1, "fail", _bug("get_webtoon_reframe_key")),
    ("id_converter_glossary", "glossary save", "update_glossary:None", 1, "fail"),
    ("id_converter_glossary", "cancel read", "cancel_read:None", 1, "read"),
    ("id_converter_glossary", "series check (a bug)", "bug:None", 1, "fail", _bug("_usable_series")),
    ("id_converter_batch", "cancel read while the chunk is saved", "cancel_read:None", 1, "read"),
    ("id_converter_batch", "chunk text upload", "upload_text_object:None", 1, "resume"),
    ("id_converter_batch", "chunk count write", "update_job:None", 1, "resume"),
    ("id_converter_batch_inline", "chunk write", "update_job:None", 1, "resume"),
    ("id_converter_batch_inline", "project chunks write", "update_chunks:None", 1, "resume"),
    ("id_converter_batch_span", "chunk report upload", "upload_json_object:None", 1, "resume"),
    ("id_converter_batch_span", "chunk text upload", "upload_text_object:None", 1, "resume"),
]


def _case_id(case) -> str:
    return f"{case[0]}/{case[1]}"


async def _probe(mp, make_world, case) -> tuple[int, int]:
    """On a successful run: which call of ``key`` (1-based) is the ``nth`` one after the first paid call, and how many
    paid calls the run makes (a batch makes one per chunk)."""
    name, _step, key, nth = case[:4]
    probe = make_world()
    if len(case) > 5:
        case[5](mp, MODULES[name], probe)
    assert (await _run(mp, probe, name))["status"] == "completed"
    paid = next(i for i, call in enumerate(probe.calls) if call[0] == "provider")
    before = sum(1 for call in probe.calls[:paid] if _key(call[0], call[1], call[2]) == key)
    return before + nth, probe.provider


async def _probe_start(mp, make_world, case) -> int:
    return (await _probe(mp, make_world, case))[0]


def _assert_failed_with_saved_output(w: W, result: dict, name: str, caplog) -> dict:
    doc = w.job_doc
    assert result["status"] == "failed", result
    assert w.provider == 1
    w.kiq.assert_not_awaited()
    assert doc["status"] == "failed" and doc["error_retryable"] is False
    assert isinstance(doc.get("saved_output"), dict) and doc["saved_output"]["provider"] == PROVIDERS[name]
    assert doc["error_detail"].startswith("a step after the paid call failed (")
    assert w.dlq == [doc["error_code"]]
    if name in RECORDS:
        assert w.records[RECORDS[name]]["status"] == "failed"
        assert w.records[RECORDS[name]]["error"] == doc["error_message"]
    assert any(r.getMessage().startswith("S1_SAVED_OUTPUT job=job") for r in caplog.records)
    return doc


@pytest.mark.asyncio
@pytest.mark.parametrize("case", CASES, ids=[_case_id(c) for c in CASES])
async def test_a_step_after_the_paid_output_that_never_lands(monkeypatch, make_world, case, caplog):
    name, _step, key, _nth, outcome = case[:5]
    start, paid_calls = await _probe(monkeypatch, make_world, case)
    w = make_world()
    if len(case) > 5:
        case[5](monkeypatch, MODULES[name], w)
    w.plan[key] = (start, 1 if outcome == "read" else -1)  # a read fails once: the next read checks again
    caplog.set_level(logging.INFO)
    result = await _run(monkeypatch, w, name)
    if outcome == "resume":
        assert result["status"] == "retry_scheduled", result
        assert w.provider == 1 and w.tries(key) - (start - 1) == 3 and w.sleeps[:2] == [0.5, 1.5]
        w.kiq.assert_awaited_once()
        assert w.job_doc["status"] == "pending" and "saved_output" not in w.job_doc and w.dlq == []
        return
    if outcome == "fail":
        doc = _assert_failed_with_saved_output(w, result, name, caplog)
        assert doc["error_message"] == PAID_MESSAGE
        if key not in ("bug:None", "score:None"):  # a store or S3 step: the bounded retry, three tries
            assert w.tries(key) - (start - 1) == 3 and w.sleeps[:2] == [0.5, 1.5]
        return
    assert result["status"] == "completed", result
    assert w.provider == paid_calls
    w.kiq.assert_not_awaited()
    assert w.job_doc["status"] == "completed" and w.dlq == []
    if outcome == "skip":
        assert w.tries(key) - (start - 1) >= 3 and w.sleeps[:2] == [0.5, 1.5]
    elif outcome == "read":  # the read failed once: not retried, nothing slept
        assert w.tries(key) - (start - 1) >= 1 and w.sleeps == []
    else:  # a fail-open credit booking: tried once, never retried
        assert w.tries(key) - (start - 1) == 1 and w.sleeps == []


TWICE = [("bg", "upload", "upload_image:None", 1), ("video", "download", "download_video:None", 1),
         ("video", "upload", "upload_video:None", 1),
         ("video_inpaint", "download", "download_video_from_gcs:None", 1),
         ("video_inpaint", "upload", "upload_video:None", 1), ("reframe", "upload", "upload_image:None", 1),
         ("id_converter_glossary", "glossary save", "update_glossary:None", 1),
         ("id_converter_batch", "chunk text upload", "upload_text_object:None", 1),
         ("id_converter_batch", "chunk count write", "update_job:None", 1),
         ("id_converter_batch_inline", "chunk write", "update_job:None", 1),
         ("id_converter_batch_inline", "project chunks write", "update_chunks:None", 1),
         ("id_converter_batch_span", "chunk report upload", "upload_json_object:None", 1)]


@pytest.mark.asyncio
@pytest.mark.parametrize("case", TWICE, ids=[_case_id(c) for c in TWICE])
async def test_a_step_after_the_paid_output_that_fails_twice_lands_on_the_third_try(monkeypatch, make_world, case):
    name, _step, key, _nth = case
    start, paid_calls = await _probe(monkeypatch, make_world, case)
    w = make_world()
    w.plan[key] = (start, 2)
    result = await _run(monkeypatch, w, name)
    assert result["status"] == "completed", result
    assert w.provider == paid_calls and w.sleeps == [0.5, 1.5] and w.dlq == []
    w.kiq.assert_not_awaited()
    assert w.tries(key) - (start - 1) >= 3


@pytest.mark.asyncio
async def test_the_upload_that_never_lands_keeps_the_provider_reference(monkeypatch, make_world, caplog):
    """The bytes are lost; the saved output (and the log line) names the provider and the size."""
    case = ("bg", "upload", "upload_image:None", 1)
    w = make_world()
    w.plan["upload_image:None"] = (await _probe_start(monkeypatch, make_world, case), -1)
    caplog.set_level(logging.INFO)
    await drive_bg(monkeypatch, w)
    assert w.job_doc["saved_output"] == {"provider": "gemini", "image_bytes": len(_png())}
    assert 'S1_SAVED_OUTPUT job=job-1 output={"image_bytes": %d, "provider": "gemini"}' % len(_png()) in caplog.text
    assert "saved output: provider: gemini; image_bytes: %d" % len(_png()) in w.job_doc["error_detail"]


@pytest.mark.asyncio
async def test_a_video_whose_download_never_lands_keeps_the_provider_job(monkeypatch, make_world):
    case = ("video", "download", "download_video:None", 1)
    w = make_world()
    w.plan["download_video:None"] = (await _probe_start(monkeypatch, make_world, case), -1)
    await drive_video(monkeypatch, w)
    assert w.job_doc["saved_output"] == {"provider": "veo", "provider_job_id": "pj1"}
    assert w.records["update_clip_status"] == {"project_id": "p1", "scene_index": 2, "clip_index": 3,
                                               "status": "failed", "error": PAID_MESSAGE}


@pytest.mark.asyncio
async def test_an_inpaint_whose_upload_never_lands_keeps_the_provider_output(monkeypatch, make_world):
    case = ("video_inpaint", "upload", "upload_video:None", 1)
    w = make_world()
    w.plan["upload_video:None"] = (await _probe_start(monkeypatch, make_world, case), -1)
    await drive_video_inpaint(monkeypatch, w)
    assert w.job_doc["saved_output"] == {"provider": "vertex_inpaint", "provider_job_id": "operations/op1",
                                         "output_gcs_uri": "gs://out/v.mp4"}


@pytest.mark.asyncio
async def test_a_prop_whose_style_attempt_write_fails_keeps_the_saved_sheet(monkeypatch, make_world):
    """A drifting sheet with retries left: its style-attempt write (after the paid sheet) never lands. The job fails
    with the sheet in its saved output and on the prop's failed record."""
    w = make_world()
    w.score = StyleScore(0.2, False, "drift", "too dark")
    w.plan["update_job:None"] = (3, -1)  # the worker id and the 0.7 progress land; the style attempts never
    result = await drive_prop(monkeypatch, w)
    saved = w.job_doc["saved_output"]
    assert result["status"] == "failed" and w.provider == 1 and saved["image_url"].startswith("https://cdn/")
    w.kiq.assert_not_awaited()
    record = w.records["update_prop_design_sheet"]
    assert record["status"] == "failed" and record["designSheetImageRef"] == saved["image_url"]


@pytest.mark.asyncio
async def test_a_style_drift_after_the_last_retry_keeps_its_code_and_words(monkeypatch, make_world):
    """A non-retryable verdict after the paid output keeps its own code and message (the RC3 sheet page reads
    ``style_drift``); it gains the saved output; it was never retried and still is not."""
    w = make_world()
    w.score = StyleScore(0.2, False, "drift", "too dark")
    result = await drive_prop(monkeypatch, w, style_retry_count=2)
    doc = w.job_doc
    assert result["status"] == "failed" and w.provider == 1
    w.kiq.assert_not_awaited()
    assert doc["error_code"] == "style_drift" and doc["error_message"] == "Style drift after 2 retries: too dark"
    assert doc["error_retryable"] is False and doc["saved_output"]["image_url"].startswith("https://cdn/")
    assert w.dlq == ["style_drift"]
    assert w.records["update_prop_design_sheet"]["status"] == "failed"
    assert w.records["update_prop_design_sheet"]["error"] == "Style drift after 2 retries: too dark"


@pytest.mark.asyncio
async def test_the_glossary_that_cannot_be_saved_is_in_the_saved_output(monkeypatch, make_world, caplog):
    case = ("id_converter_glossary", "glossary save", "update_glossary:None", 1)
    w = make_world()
    w.plan["update_glossary:None"] = (await _probe_start(monkeypatch, make_world, case), -1)
    caplog.set_level(logging.INFO)
    await drive_glossary(monkeypatch, w)
    assert w.job_doc["saved_output"]["glossary"] == _glossary_entities()
    assert "S1_SAVED_OUTPUT job=job1" in caplog.text and "C_YURA" in caplog.text


@pytest.mark.asyncio
async def test_a_batch_chunk_that_cannot_be_saved_names_the_chunk(monkeypatch, make_world):
    case = ("id_converter_batch", "chunk text upload", "upload_text_object:None", 1)
    w = make_world()
    w.plan["upload_text_object:None"] = (await _probe_start(monkeypatch, make_world, case), -1)
    await _batch(monkeypatch, w, job_fields={"retry_count": 2})  # the last retry: no resume left
    assert w.job_doc["saved_output"] == {"provider": "gemini", "unsaved_chunk": 0, "saved_chunks": 0}


@pytest.mark.asyncio
async def test_a_total_outage_after_the_paid_output_never_raises_and_never_retries(monkeypatch, make_world, caplog):
    """Every store write after the paid output fails: the handler still returns, never calls the provider again, and
    the saved output is in the log (the job stays as it was in the store: the documented full-outage case)."""
    w = make_world()
    for key in ("update_job:None", "update_job_status:uploading", "upload_image:None", "update_job_status:failed",
                "update_angle_status:failed"):
        w.plan[key] = (1, -1)
    w.fail_always("move_to_dlq")  # the S-1 store's key for the DLQ write
    w.plan["update_job:None"] = (3, -1)  # the worker id and the 0.2 progress before the paid call land
    caplog.set_level(logging.INFO)
    result = await drive_bg(monkeypatch, w)
    assert result["status"] == "failed" and result["failed_status_written"] is False
    assert result["moved_to_dlq"] is False and w.provider == 1
    w.kiq.assert_not_awaited()
    assert "S1_SAVED_OUTPUT job=job-1" in caplog.text


# --- the guard's own pieces ---------------------------------------------------------------------------------------


@pytest.fixture
def sleeps(monkeypatch):
    seen: list[float] = []

    async def fake_sleep(delay):
        seen.append(delay)

    monkeypatch.setattr(guard, "_sleep", fake_sleep)
    return seen


def _failing(times: int, seen: list):
    async def write():
        seen.append(1)
        if len(seen) <= times:
            raise Down("down")
        return "landed"

    return write


def test_the_marker_adds_to_the_output_and_is_cleared():
    machine = JobStateMachine("j", JobStatus.GENERATING)
    assert guard.paid_output(machine) is None
    guard.mark_paid_output(machine, provider="gemini")
    guard.mark_paid_output(machine, image_url="u")
    assert guard.paid_output(machine) == {"provider": "gemini", "image_url": "u"}
    assert guard.paid_output(JobStateMachine("j", JobStatus.GENERATING)) is None  # one marker per run
    guard.clear_paid_output(machine)
    assert guard.paid_output(machine) is None
    guard.clear_paid_output(machine)  # clearing twice is harmless


@pytest.mark.asyncio
async def test_a_skippable_write_before_the_paid_output_is_called_once_and_raises(sleeps):
    seen: list = []
    with pytest.raises(Down):
        await guard.skippable_write(JobStateMachine("j"), _failing(5, seen), job_id="j", what="the progress")
    assert seen == [1] and sleeps == []


@pytest.mark.asyncio
async def test_a_skippable_write_after_the_paid_output_is_retried_then_left_out(sleeps, caplog):
    machine = JobStateMachine("j")
    guard.mark_paid_output(machine, provider="p")
    seen: list = []
    assert await guard.skippable_write(machine, _failing(5, seen), job_id="j", what="the progress") is None
    assert seen == [1, 1, 1] and sleeps == [0.5, 1.5]
    record = next(r for r in caplog.records if "left out" in r.getMessage())
    assert record.levelno == logging.WARNING and record.exc_info[0] is Down
    assert record.getMessage() == "[j] the progress could not be written after the paid output; left out, going on"
    seen.clear()
    sleeps.clear()
    assert await guard.skippable_write(machine, _failing(1, seen), job_id="j", what="the progress") is None
    assert seen == [1, 1] and sleeps == [0.5]


@pytest.mark.asyncio
async def test_a_cancellation_read_after_the_paid_output_that_fails_is_not_a_cancellation(caplog):
    class Cancelled(Exception):
        pass

    async def down():
        raise Down("down")

    async def cancelled():
        raise Cancelled()

    machine = JobStateMachine("j")
    with pytest.raises(Down):  # before the paid output: as before
        await guard.cancel_check(machine, down, job_id="j", cancelled=Cancelled)
    guard.mark_paid_output(machine, provider="p")
    assert await guard.cancel_check(machine, down, job_id="j", cancelled=Cancelled) is None
    record = next(r for r in caplog.records if "cancellation check" in r.getMessage())
    assert record.levelno == logging.WARNING and record.exc_info[0] is Down
    assert record.getMessage() == "[j] cancellation check failed after the paid output; not a cancellation, going on"
    with pytest.raises(Cancelled):  # a real cancellation still cancels
        await guard.cancel_check(machine, cancelled, job_id="j", cancelled=Cancelled)
    seen: list = []
    assert await guard.cancel_check(machine, _failing(0, seen), job_id="j", cancelled=Cancelled) is None
    assert seen == [1]


@pytest.mark.asyncio
async def test_an_upload_is_tried_three_times_then_its_failure_raised(sleeps, caplog):
    seen: list = []
    with pytest.raises(Down):
        await guard.upload_with_retry(_failing(5, seen), job_id="j", what="the image")
    assert seen == [1, 1, 1] and sleeps == [0.5, 1.5]
    assert "[j] uploading the image failed (try 1/3, Down: down); trying again in 0.5s" in caplog.text
    seen.clear()
    assert await guard.upload_with_retry(_failing(2, seen), job_id="j", what="the image") == "landed"


class _Store:
    def __init__(self, fail: bool = False):
        self.calls: list = []
        self.fail = fail

    async def update_job_status(self, job_id, status, **fields):
        self.calls.append(("status", status, fields))
        if self.fail:
            raise Down("down")

    async def move_to_dlq(self, job_id, code, message, history):
        self.calls.append(("dlq", code, message, history))
        if self.fail:
            raise Down("down")


def _paid_machine() -> JobStateMachine:
    machine = JobStateMachine("j", JobStatus.UPLOADING)
    guard.mark_paid_output(machine, provider="gemini", image_bytes=3)
    return machine


JOB = SimpleNamespace(id="j", max_retries=3, retry_count=1)


@pytest.mark.asyncio
async def test_settle_error_fails_a_run_with_a_paid_output_and_never_retries(sleeps, caplog):
    store, machine, written = _Store(), _paid_machine(), []

    async def record_failed(**fields):
        written.append(fields)

    caplog.set_level(logging.INFO)
    result = await guard.settle_error(store, JOB, VideoJobError.internal("S3 upload failed: down"), machine,
                                      record_failed=record_failed)
    detail = ("a step after the paid call failed (VideoJobError: S3 upload failed: down); "
              "saved output: provider: gemini; image_bytes: 3")
    assert result == {"job_id": "j", "status": "failed", "error_code": "internal_error",
                      "error_message": PAID_MESSAGE, "failed_status_written": True, "moved_to_dlq": True}
    assert machine.status is JobStatus.FAILED
    assert store.calls[0] == ("status", JobStatus.FAILED, {
        "error_code": "internal_error", "error_message": PAID_MESSAGE, "error_detail": detail,
        "error_retryable": False, "saved_output": {"provider": "gemini", "image_bytes": 3}})
    assert store.calls[1][:3] == ("dlq", "internal_error", detail)
    assert store.calls[1][3][-1]["error_code"] == "internal_error" and len(store.calls[1][3]) == 1
    assert written == [{"error": PAID_MESSAGE}]
    assert 'S1_SAVED_OUTPUT job=j output={"image_bytes": 3, "provider": "gemini"}' in caplog.text


@pytest.mark.asyncio
async def test_settle_error_keeps_a_verdicts_own_words(sleeps):
    store, written = _Store(), []

    async def record_failed(**fields):
        written.append(fields)

    error = VideoJobError(ErrorCode.STYLE_DRIFT, "Style drift after 2 retries: dark")
    result = await guard.settle_error(store, JOB, error, _paid_machine(), record_failed=record_failed)
    assert result["error_code"] == "style_drift" and result["error_message"] == "Style drift after 2 retries: dark"
    assert store.calls[0][2]["error_message"] == "Style drift after 2 retries: dark"
    assert written == [{"error": "Style drift after 2 retries: dark"}]


@pytest.mark.asyncio
async def test_settle_error_lets_a_tagged_provider_failure_be_retried_as_before(sleeps, caplog):
    store, machine = _Store(), _paid_machine()
    no_record = await guard.settle_error(_Store(), JOB, VideoJobError.internal("x"), _paid_machine())
    assert no_record["moved_to_dlq"] is True and "record's failed status" not in caplog.text
    error = guard.provider_failure(VideoJobError.provider_error("the render failed"))
    assert error.provider_failure is True
    assert await guard.settle_error(store, JOB, error, machine) is None
    assert store.calls == [] and machine.status is JobStatus.UPLOADING
    assert await guard.settle_error(store, JOB, VideoJobError.provider_error("x"), JobStateMachine("k")) is None


@pytest.mark.asyncio
async def test_settle_error_after_the_paid_output_never_raises_in_an_outage(sleeps, caplog):
    store, machine, tries = _Store(fail=True), _paid_machine(), []

    async def record_failed(**fields):
        tries.append(fields)
        raise Down("down")

    result = await guard.settle_error(store, JOB, VideoJobError.internal("boom"), machine,
                                      record_failed=record_failed)
    assert result["failed_status_written"] is False and result["moved_to_dlq"] is False
    assert len(tries) == 3 and len(store.calls) == 6
    for what in ("the job's failed status", "the DLQ entry", "the record's failed status"):
        assert f"[j] {what} could not be written" in caplog.text


@pytest.mark.asyncio
async def test_settle_error_keeps_the_s1_paths_first(sleeps):
    """A completed job is marked, and a COMPLETED write that never landed is settled by S-1, marker or not."""
    store = MagicMock(update_job=AsyncMock(), update_job_status=AsyncMock(), move_to_dlq=AsyncMock())
    done = _paid_machine()
    done.transition_to(JobStatus.COMPLETED)
    marked = await guard.settle_error(store, JOB, VideoJobError.internal("late"), done)
    assert marked["status"] == "completed"
    saved = guard.OutputSavedWriteFailed(ErrorCode.OUTPUT_SAVED_JOB_WRITE_FAILED, job_id="j", output={"a": 1},
                                         what="the job's completed status", cause=Down("down"))
    failed = await guard.settle_error(store, JOB, saved, _paid_machine())
    assert failed["error_code"] == "output_saved_job_write_failed"


# --- mutation remediation: what the saved output, the record and the log lines say ----------------------------------

# The provider and its output size each handler records right after the paid call (an upload that never lands).
PAID_REFERENCE = {"bg": "gemini", "image": "gemini", "panel": "gemini", "panel_colorizer": "flux_klein",
                  "storyboard_editor": "gemini", "prop": "gemini", "reframe": "gemini_flash"}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(PAID_REFERENCE))
async def test_an_upload_that_never_lands_keeps_the_provider_and_size(monkeypatch, make_world, name):
    case = (name, "upload", "upload_image:None", 1)
    w = make_world()
    w.plan["upload_image:None"] = (await _probe_start(monkeypatch, make_world, case), -1)
    await _run(monkeypatch, w, name)
    assert w.job_doc["saved_output"] == {"provider": PAID_REFERENCE[name], "image_bytes": len(_png())}


# The S3 address each handler adds to its saved output once the upload landed.
ADDRESS = {"bg": "image_url", "image": "image_url", "panel": "image_url", "panel_colorizer": "image_url",
           "storyboard_editor": "image_url", "prop": "image_url", "video": "video_url", "video_inpaint": "video_url"}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(ADDRESS))
async def test_a_bug_after_the_upload_keeps_the_saved_address(monkeypatch, make_world, name):
    w = make_world()

    async def broken(*args, **kwargs):
        raise RuntimeError("a bug after the upload")

    monkeypatch.setattr(MODULES[name], "complete_job", broken)
    result = await _run(monkeypatch, w, name)
    saved = w.job_doc["saved_output"]
    assert result["status"] == "failed" and w.provider == 1
    w.kiq.assert_not_awaited()
    assert saved[ADDRESS[name]] == "https://cdn/" + saved["s3_file_name"]


@pytest.mark.asyncio
# (bg is not here: its prepare stage rejects a job without bg_id or angle before the paid call, so a bg run with a paid
# output always has its angle.)
@pytest.mark.parametrize("name,fields,method", [("image", {"frame_id": None}, "update_frame_status"),
                                                ("prop", {"prop_id": None}, "update_prop_design_sheet")])
async def test_a_job_without_a_record_fails_without_writing_one(monkeypatch, make_world, name, fields, method,
                                                                 caplog):
    case = (name, "upload", "upload_image:None", 1)
    w = make_world()
    w.plan["upload_image:None"] = (await _probe_start(monkeypatch, make_world, case), -1)
    caplog.set_level(logging.INFO)
    result = await _run(monkeypatch, w, name, **fields)
    assert result["status"] == "failed" and w.dlq == [w.job_doc["error_code"]]
    assert not [c for c in w.calls if c[0] == method and c[2].get("status") == "failed"]
    assert "record's failed status" not in caplog.text


@pytest.mark.asyncio
async def test_an_empty_image_answer_is_still_the_providers_failure(monkeypatch, make_world):
    """``validate_image_output`` runs before the marker: an empty answer fails as on the base (validation_error, the
    DLQ branch, no saved output), never as a paid output."""
    w = make_world()

    class Empty(ImageProvider):
        async def generate_image(self, request, api_key):
            self.w.call_provider("generate_image")
            return b""

    result = await drive_image(monkeypatch, w, provider=Empty(w))
    assert result["status"] == "failed" and result["error_code"] == "validation_error"
    assert "saved_output" not in w.job_doc and w.dlq == ["validation_error"]
    assert not [c for c in w.calls if c[0] == "upload_image"]


@pytest.mark.asyncio
async def test_the_uploads_keep_their_content_types(monkeypatch, make_world):
    expected = {"bg": ["image/png"], "image": ["image/png"], "panel": ["image/png"],
                "panel_colorizer": ["image/png"], "storyboard_editor": ["image/png"], "prop": ["image/png"],
                "reframe": ["image/png"], "bubble_detect": ["image/png", "image/png"],
                "panel_splitter": ["image/webp", "image/webp"], "video": [None], "video_inpaint": [None]}
    for name, types in expected.items():
        w = make_world()
        assert (await _run(monkeypatch, w, name))["status"] == "completed"
        assert w.content_types == types, name


# The log line each step leaves: a skippable write's "left out" warning, an upload's or a save's retry warning, a
# fail-open booking's warning. (Pinned: the what of each bounded retry is the only trace of which step failed.)
def _log_line(case) -> str | None:
    name, step, key, _nth, outcome = case[:5]
    job = "job1" if name.startswith("id_converter") else "job-1"
    if outcome == "skip" and not key.startswith("upload"):
        what = {"poll progress": "progress", "last progress": "progress", "panel progress": "progress",
                "later progress": "progress"}.get(step, step)
        return f"[{job}] the {what} could not be written after the paid output; left out, going on"
    if outcome == "once":
        return f"{job} - Failed to record credit"
    return RETRY_LINES.get(_case_id(case))


RETRY_LINES = {
    "bg/upload": "uploading the background image failed (try 1/3",
    "image/upload": "uploading the image failed (try 1/3",
    "panel/upload": "uploading the panel image failed (try 1/3",
    "panel_colorizer/upload": "uploading the colorized panel failed (try 1/3",
    "storyboard_editor/upload": "uploading the storyboard image failed (try 1/3",
    "prop/upload": "uploading the design sheet failed (try 1/3",
    "video/submitted status": "writing the submitted status failed (try 1/3",
    "video_inpaint/submitted status": "writing the submitted status failed (try 1/3",
    "panel_splitter/page address": "writing the page address failed (try 1/3",
    "video/download": "fetching the finished video failed (try 1/3",
    "video/upload": "uploading the video failed (try 1/3",
    "video_inpaint/download": "fetching the finished video failed (try 1/3",
    "video_inpaint/upload": "uploading the video failed (try 1/3",
    "panel_splitter/panel upload (left out, as before)": "uploading panel 0 failed (try 1/3",
    "bubble_detect/crop upload (left out, as before)": "uploading bubble bubble-1 failed (try 1/3",
    "reframe/upload": "uploading the reframed panel failed (try 1/3",
    "id_converter_glossary/glossary save": "writing the glossary failed (try 1/3",
    "id_converter_batch/chunk text upload": "uploading chunk 0 failed (try 1/3",
    "id_converter_batch/chunk count write": "writing chunk 0's count failed (try 1/3",
    "id_converter_batch_inline/chunk write": "writing chunk 0 failed (try 1/3",
    "id_converter_batch_inline/project chunks write": "writing the project's chunks after chunk 0 failed (try 1/3",
    "id_converter_batch_span/chunk report upload": "uploading chunk 0's report failed (try 1/3",
    "id_converter_batch_span/chunk text upload": "uploading chunk 0 failed (try 1/3",
}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", [c for c in CASES if _log_line(c)], ids=[_case_id(c) for c in CASES if _log_line(c)])
async def test_each_step_after_the_paid_output_names_itself_in_the_log(monkeypatch, make_world, case, caplog):
    name, _step, key = case[:3]
    start = await _probe_start(monkeypatch, make_world, case)
    w = make_world()
    w.plan[key] = (start, 3)  # only this step fails (every try), so the line can only be its own
    caplog.set_level(logging.INFO)
    await _run(monkeypatch, w, name)
    assert _log_line(case) in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("done,message", [({"done": True, "error": None, "videos": []}, "No videos in Vertex AI response"),
                                          ({"done": True, "error": None, "videos": [{}]},
                                           "Missing gcsUri in Vertex AI response")])
async def test_an_inpaint_the_provider_finished_without_a_video_is_retried_as_before(monkeypatch, make_world, done,
                                                                                   message):
    w = make_world()
    result = await drive_video_inpaint(monkeypatch, w, polls=[{"done": False, "error": None}, done])
    assert result["status"] == "retry_scheduled" and w.provider == 1
    assert w.job_doc["error_message"] == message and "saved_output" not in w.job_doc
    w.kiq.assert_awaited_once()


@pytest.mark.asyncio
async def test_a_bubble_detection_that_fails_logs_it_and_is_retried_as_before(monkeypatch, make_world, caplog):
    w = make_world()
    _fail_provider(w)
    caplog.set_level(logging.INFO)
    result = await drive_bubble_detect(monkeypatch, w)
    assert result["status"] == "retry_scheduled" and w.bookings == []
    assert "[BUBBLE-DETECT] job-1 - Gemini detection failed: Down: the provider is unavailable" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("name,label", [("bubble_detect", "[BUBBLE-DETECT] job-1 - Failed to record credit"),
                                        ("reframe", "[WEBTOON-REFRAME] job-1 - Failed to record credit")])
async def test_a_failed_booking_is_a_warning_with_its_traceback(monkeypatch, make_world, name, label, caplog):
    w = make_world()
    w.plan["record_credit:None"] = (1, -1)
    caplog.set_level(logging.INFO)
    assert (await _run(monkeypatch, w, name))["status"] == "completed"
    record = next(r for r in caplog.records if r.getMessage() == label)
    assert record.levelno == logging.WARNING and record.exc_info[0] is Down


@pytest.mark.asyncio
async def test_reframe_books_the_cleanup_at_its_own_price(monkeypatch, make_world):
    from app.services.credits import get_credit_cost

    w = make_world()
    assert (await drive_reframe(monkeypatch, w, type=SimpleNamespace(value="webtoon_panel")))["status"] == "completed"
    assert w.bookings == [{"provider_id": "gemini_flash", "cost_usd": get_credit_cost("webtoon_panel", "gemini_flash")}]


@pytest.mark.asyncio
async def test_an_unusable_glossary_is_still_the_providers_failure(monkeypatch, make_world):
    """The glossary's check runs before the marker: an unusable answer fails as on the base, never as a paid output."""
    w = make_world()

    async def empty(*args, **kwargs):
        w.call_provider("analyze_glossary")
        return [{"name": "", "type": "CHARACTER", "role": "main", "variants": []}], MagicMock()

    async def run(mp, world):
        from tests.test_id_converter_character_registry import Wiring

        h = id_converter_generation
        wiring = Wiring(mp, gate=False, series_id=None, resolve=AsyncMock())
        wiring.job.max_retries, wiring.job.retry_count = 3, 0
        _setup(mp, h, world, wiring.job)
        mp.setattr(h, "_analyze_glossary_with_gemini", empty)
        mp.setattr(h, "get_id_converter_service", lambda: FakeRecords(world))
        return await h.process_glossary_analysis("job1")

    result = await run(monkeypatch, w)
    assert result["status"] == "failed" and result["error_code"] == "validation_error"
    assert "saved_output" not in w.job_doc and w.dlq == ["validation_error"]
    assert not [c for c in w.calls if c[0] == "update_glossary"]


@pytest.mark.asyncio
async def test_a_batch_whose_repair_fails_after_the_paid_chunk_is_not_retried(monkeypatch, make_world):
    """Inline repair mode: the repair runs after the chunk's paid answer, so its failure is not retried."""
    w = make_world()

    def broken(*args, **kwargs):
        raise RuntimeError("the repair broke")

    monkeypatch.setattr(id_converter_generation.span_tagging, "repair", broken)
    result = await _batch(monkeypatch, w, inline=True, repair=True)
    assert result["status"] == "failed" and w.provider == 1
    w.kiq.assert_not_awaited()
    assert w.job_doc["saved_output"] == {"provider": "gemini", "unsaved_chunk": 0, "saved_chunks": 0}
    assert w.job_doc["error_retryable"] is False and w.dlq == [w.job_doc["error_code"]]


# --- CD-102 R-2 (coordinator's decision): a batch chunk whose save never lands is resumed, not failed ---------------
# The batch resumes from the chunks it saved, so the requeue pays only for the unsaved chunk again (bounded by the
# job's max_retries), where failing it would make a restart from the page pay for every chunk. Once the retries are
# spent the job ends FAILED, not retryable, with the saved chunks in its saved output.

# (variant, the failing key of chunk 1's save, the plan's first failing call of that key)
# (inline: chunk 1's job write, the fifth update_job after the worker id, chunk 0's two writes and chunk 1's start)
SECOND_CHUNK_SAVE = {"sequential": ("upload_text_object:None", 2), "inline": ("update_job:None", 5),
                     "span": ("upload_json_object:None", 2)}


def _variant(variant: str) -> dict:
    return {"inline": variant == "inline", "span": variant == "span"}


@pytest.mark.asyncio
@pytest.mark.parametrize("variant", list(SECOND_CHUNK_SAVE))
async def test_a_batch_chunk_whose_save_never_lands_is_requeued_to_resume(monkeypatch, make_world, variant):
    key, start = SECOND_CHUNK_SAVE[variant]
    w = make_world()
    w.plan[key] = (start, -1)
    result = await _batch(monkeypatch, w, **_variant(variant))
    assert result["status"] == "retry_scheduled", result
    assert w.provider == 2 and w.tries(key) - (start - 1) == 3  # chunk 1's save: the bounded retry, then the requeue
    w.kiq.assert_awaited_once()
    assert w.job_doc["status"] == "pending" and w.job_doc["retry_count"] == 1
    assert w.job_doc["completed_chunks"] == 1 and "saved_output" not in w.job_doc and w.dlq == []


@pytest.mark.asyncio
@pytest.mark.parametrize("variant", ["sequential", "span"])
async def test_the_resume_never_sends_a_saved_chunk_to_the_provider_again(monkeypatch, make_world, variant):
    key, start = SECOND_CHUNK_SAVE[variant]
    first = make_world()
    first.plan[key] = (start, -1)
    await _batch(monkeypatch, first, **_variant(variant))
    resumed = make_world()
    resumed.s3 = dict(first.s3)  # what the first run saved: chunk 0's text (and report)
    result = await _batch(monkeypatch, resumed, **_variant(variant), job_fields={
        "completed_chunks": first.job_doc["completed_chunks"], "retry_count": first.job_doc["retry_count"]})
    assert result["status"] == "completed", result
    assert resumed.provider == 1  # chunk 1 only
    if variant == "sequential":
        assert resumed.sent == ["def\n"]
    chunk0 = id_converter_generation.get_id_converter_chunk_key("proj", "job1", 0)
    assert chunk0 in first.s3  # saved by the first run, read back by the resume, never written again
    assert ["download_text_object", [chunk0], {}] in resumed.calls
    assert ["upload_text_object", [chunk0], {}] not in resumed.calls


@pytest.mark.asyncio
@pytest.mark.parametrize("variant", list(SECOND_CHUNK_SAVE))
async def test_a_batch_chunk_save_after_the_last_retry_fails_with_the_saved_chunks(monkeypatch, make_world, variant,
                                                                                   caplog):
    key, start = SECOND_CHUNK_SAVE[variant]
    w = make_world()
    w.plan[key] = (start, -1)
    caplog.set_level(logging.INFO)
    result = await _batch(monkeypatch, w, **_variant(variant), job_fields={"retry_count": 2})
    doc = w.job_doc
    assert result["status"] == "failed" and w.provider == 2
    w.kiq.assert_not_awaited()
    assert doc["status"] == "failed" and doc["error_retryable"] is False
    assert doc["saved_output"] == {"provider": "gemini", "unsaved_chunk": 1, "saved_chunks": 1}
    assert w.dlq == [doc["error_code"]] and doc["error_message"] == PAID_MESSAGE
    assert "S1_SAVED_OUTPUT job=job1" in caplog.text


@pytest.mark.asyncio
async def test_settle_error_resumes_a_resumable_failure_only_while_retries_remain(sleeps):
    def error():
        return guard.resumable_failure(VideoJobError.provider_error("the chunk save failed"))

    assert error().resumable is True
    store = _Store()
    assert await guard.settle_error(store, SimpleNamespace(id="j", max_retries=3, retry_count=1), error(),
                                    _paid_machine()) is None
    assert store.calls == []
    spent = await guard.settle_error(store, SimpleNamespace(id="j", max_retries=3, retry_count=2), error(),
                                     _paid_machine())
    assert spent["status"] == "failed" and spent["moved_to_dlq"] is True
    never = guard.resumable_failure(VideoJobError.invalid_request("not retryable"))
    assert (await guard.settle_error(_Store(), SimpleNamespace(id="j", max_retries=3, retry_count=0), never,
                                     _paid_machine()))["status"] == "failed"


# --- CD-102 fix pass (review 03-review.md) --------------------------------------------------------------------------
# CD102R-Medium-2: the R-2 requeue's own writes get the bounded retry; if they never land, the job fails with its
# saved chunks and the handler never raises.
@pytest.mark.asyncio
@pytest.mark.parametrize("variant", ["sequential", "inline"])
@pytest.mark.parametrize("what", ["pending write", "queue"])
async def test_a_resume_requeue_that_never_lands_fails_with_the_saved_chunks(monkeypatch, make_world, variant,
                                                                              what):
    key, start = SECOND_CHUNK_SAVE[variant]
    w = make_world()
    w.plan[key] = (start, -1)
    if what == "pending write":
        w.plan["update_job:pending"] = (1, -1)
    else:
        w.kiq.side_effect = Down("the queue is unavailable")
    result = await _batch(monkeypatch, w, **_variant(variant))
    doc = w.job_doc
    assert result["status"] == "failed" and w.provider == 2
    assert doc["status"] == "failed" and doc["error_retryable"] is False
    assert doc["saved_output"] == {"provider": "gemini", "unsaved_chunk": 1, "saved_chunks": 1}
    assert w.dlq == [doc["error_code"]]
    if what == "pending write":
        assert w.tries("update_job:pending") == 3
        w.kiq.assert_not_awaited()
    else:
        assert w.kiq.await_count == 3


@pytest.mark.asyncio
async def test_a_resume_requeue_write_that_fails_twice_still_requeues(monkeypatch, make_world):
    key, start = SECOND_CHUNK_SAVE["sequential"]
    w = make_world()
    w.plan[key] = (start, -1)
    w.plan["update_job:pending"] = (1, 2)
    result = await _batch(monkeypatch, w)
    assert result["status"] == "retry_scheduled" and w.tries("update_job:pending") == 3
    w.kiq.assert_awaited_once()


# CD102R-Medium-3: an inline batch whose last chunk's project write never landed writes the project's chunks again
# on the resume, so the project record has every chunk's text.
@pytest.mark.asyncio
async def test_an_inline_resume_writes_the_last_chunk_to_the_project(monkeypatch, make_world):
    first = make_world()
    first.plan["update_chunks:None"] = (2, -1)  # chunk 1 (the last): its job write lands, the project's never
    assert (await _batch(monkeypatch, first, inline=True))["status"] == "retry_scheduled"
    assert first.job_doc["completed_chunks"] == 2
    resumed = make_world()
    result = await _batch(monkeypatch, resumed, inline=True, job_fields={
        "completed_chunks": 2, "retry_count": 1, "chunks_data": first.job_doc["chunks_data"]})
    assert result["status"] == "completed" and resumed.provider == 0
    chunks = resumed.records["update_chunks"]["chunks"]
    assert [c.get("translatedText") for c in chunks] == ["T[abc]", "T[def]"]


@pytest.mark.asyncio
async def test_an_inline_resume_whose_project_write_never_lands_is_requeued(monkeypatch, make_world):
    first = make_world()
    first.plan["update_chunks:None"] = (2, -1)
    await _batch(monkeypatch, first, inline=True)
    resumed = make_world()
    resumed.plan["update_chunks:None"] = (1, -1)
    result = await _batch(monkeypatch, resumed, inline=True, job_fields={
        "completed_chunks": 2, "retry_count": 1, "chunks_data": first.job_doc["chunks_data"]})
    assert result["status"] == "retry_scheduled" and resumed.provider == 0
    assert resumed.tries("update_chunks:None") == 3 and resumed.job_doc.get("status") != "completed"


# CD102R-Medium-4: the record's failed form keeps the saved address, as S-1's does.
RECORD_ADDRESS = {"bg": ("update_angle_status", "imageRef"), "image": ("update_frame_status", "imageRef"),
                  "prop": ("update_prop_design_sheet", "designSheetImageRef"),
                  "video": ("update_clip_status", "videoRef")}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(RECORD_ADDRESS))
async def test_a_failed_record_keeps_the_saved_picture(monkeypatch, make_world, name):
    w = make_world()

    async def broken(*args, **kwargs):
        raise RuntimeError("a bug after the upload")

    monkeypatch.setattr(MODULES[name], "complete_job", broken)
    await _run(monkeypatch, w, name)
    method, field = RECORD_ADDRESS[name]
    saved = w.job_doc["saved_output"]
    record = w.records[method]
    assert record["status"] == "failed" and record["error"] == PAID_MESSAGE
    assert record[field] == saved[ADDRESS[name]] and record["s3FileName"] == saved["s3_file_name"]
    assert record["jobId"] == "job-1"


@pytest.mark.asyncio
async def test_a_failed_record_without_a_saved_picture_names_none(monkeypatch, make_world):
    case = ("bg", "upload", "upload_image:None", 1)
    w = make_world()
    w.plan["upload_image:None"] = (await _probe_start(monkeypatch, make_world, case), -1)
    await drive_bg(monkeypatch, w)
    failed = [c for c in w.calls if c[0] == "update_angle_status" and c[2].get("status") == "failed"]
    assert len(failed) == 1 and "imageRef" not in failed[0][2] and "jobId" not in failed[0][2]


# CD102R-Medium-4 (prop): a style scorer that fails after the sheet is drawn and uploaded is not a reason to lose the
# sheet: the job completes with the picture, the score recorded as not measured ("scorer_failed").
@pytest.mark.asyncio
async def test_a_prop_whose_scorer_fails_completes_with_the_sheet_unmeasured(monkeypatch, make_world, caplog):
    w = make_world()
    w.plan["score:None"] = (1, -1)
    caplog.set_level(logging.INFO)
    result = await drive_prop(monkeypatch, w)
    assert result["status"] == "completed" and w.provider == 1
    w.kiq.assert_not_awaited()
    assert w.job_doc["style_reason"] == "scorer_failed" and w.job_doc["style_pass"] is True
    assert w.records["update_prop_design_sheet"]["status"] == "completed"
    record = next(r for r in caplog.records if "style scorer failed" in r.getMessage())
    assert record.levelno == logging.WARNING and record.exc_info[0] is Down


# CD102R-Medium-1: the lip-sync stage (switch off by default) gets the same treatment as the rest.
def _lipsync_env(monkeypatch, w: W, script, *, provider=None):
    from app.workers.handlers import trailer_lipsync

    m = video_generation
    queue = FakeQueue(w, _job(scene_index=2, clip_index=3, provider_id="seedance"))
    monkeypatch.setattr(m, "get_job_queue_service", lambda: queue)
    monkeypatch.setattr(m, "check_cancellation", _reader(m, w))

    class Media:
        async def run_ffmpeg(self, args, label):
            with open(args[-1], "wb") as f:
                f.write(b"SILENT")

    monkeypatch.setattr(m, "FfmpegMedia", Media)
    monkeypatch.setattr("app.services.credits.get_seedance_token_cost", lambda t: 0.0)
    monkeypatch.setattr(m, "upload_video", _uploader(w, "upload_video"))

    async def fake_run(params, **kwargs):
        return await script(kwargs)

    monkeypatch.setattr(m, "run_lipsync", fake_run)
    monkeypatch.setattr(m, "_stage_poll", AsyncMock(return_value=100))

    class Provider:
        async def download_video(self, task_id, api_key):
            w.hit("download_video:None", "download_video", [task_id], {})
            return b"RAW"

        async def submit_job(self, request, api_key):
            w.call_provider("submit_job")
            return SimpleNamespace(job_id="t2")

    prepared = trailer_lipsync.Prepared("도와줘!", "voice-1", "[angry]", None, "A woman shouts.")
    monkeypatch.setattr(trailer_lipsync, "params_for", lambda *a, **k: None)
    machine = JobStateMachine("job-1", JobStatus.POLLING)
    guard.mark_paid_output(machine, provider="seedance", provider_job_id="t1")
    return m, provider or Provider(), prepared, machine


async def _fallback_script(kw):
    from app.workers.handlers.lipsync_dialogue import LipsyncResult

    regen = await kw["render_fn"](2)
    await kw["before_regen"](2)
    raw = regen.video_path
    return LipsyncResult(status="fallback", video_path=raw, raw_video_path=raw, renders=2, reason="wrong_line")


async def _run_lipsync(m, provider, prepared, machine):
    request = SimpleNamespace()
    return await m._stage_lipsync(_job(scene_index=2, clip_index=3, provider_id="seedance"), provider, "t1", "k",
                                  request, prepared, 100, machine)


@pytest.mark.asyncio
async def test_lipsync_rides_out_store_and_s3_blips_and_records_every_render(monkeypatch, make_world):
    w = make_world()
    m, provider, prepared, machine = _lipsync_env(monkeypatch, w, _fallback_script)
    w.plan["update_job_status:uploading"] = (1, -1)  # left out
    w.plan["upload_video:None"] = (1, 2)  # the first upload lands on its third try
    w.plan["download_video:None"] = (1, 2)  # the first render's download lands on its third try
    w.plan["cancel_read:None"] = (1, -1)  # the read before the regeneration is not a cancellation
    result = await _run_lipsync(m, provider, prepared, machine)
    saved = guard.paid_output(machine)
    assert result["video_url"] == "https://cdn/" + result["s3_file_name"]
    assert saved["regenerated_provider_job_ids"] == ["t2"]
    assert saved["video_url"] == result["video_url"] and saved["s3_file_name"] == result["s3_file_name"]
    assert saved["raw_s3_file_name"] == result["job_fields"]["seedance_raw_s3_file_name"]
    assert w.tries("upload_video:None") == 4 and w.tries("update_job_status:uploading") == 3


@pytest.mark.asyncio
async def test_lipsync_whose_shipped_upload_never_lands_keeps_the_raw_clip(monkeypatch, make_world):
    w = make_world()
    m, provider, prepared, machine = _lipsync_env(monkeypatch, w, _fallback_script)
    w.plan["upload_video:None"] = (2, -1)  # the raw clip lands, the shipped one never
    with pytest.raises(VideoJobError):
        await _run_lipsync(m, provider, prepared, machine)
    saved = guard.paid_output(machine)
    assert saved["raw_s3_file_name"] and saved["raw_video_url"] == "https://cdn/" + saved["raw_s3_file_name"]
    assert saved["regenerated_provider_job_ids"] == ["t2"] and "video_url" not in saved
    assert w.tries("upload_video:None") == 4


# CD102R-Low-1: the splitter's page address is data: bounded retry, then the job fails with its saved output.
@pytest.mark.asyncio
async def test_a_page_address_that_never_lands_fails_the_split(monkeypatch, make_world):
    case = ("panel_splitter", "page address", "update_job:None", 1)
    w = make_world()
    w.plan["update_job:None"] = (await _probe_start(monkeypatch, make_world, case), -1)
    result = await drive_panel_splitter(monkeypatch, w)
    assert result["status"] == "failed" and w.provider == 1 and w.tries("update_job:None") >= 3
    w.kiq.assert_not_awaited()
    assert w.job_doc["error_retryable"] is False and w.job_doc["saved_output"]["provider"] == "gemini"


# CD102R-Low-2: the SUBMITTED write carries the provider's job id: bounded retry, then the job fails with it.
@pytest.mark.asyncio
@pytest.mark.parametrize("name,provider_job_id", [("video", "pj1"), ("video_inpaint", "operations/op1")])
async def test_a_submitted_status_that_never_lands_fails_with_the_provider_job(monkeypatch, make_world, name,
                                                                                provider_job_id):
    w = make_world()
    w.plan["update_job_status:submitted"] = (1, -1)
    result = await _run(monkeypatch, w, name)
    assert result["status"] == "failed" and w.provider == 1 and w.tries("update_job_status:submitted") == 3
    w.kiq.assert_not_awaited()
    assert w.job_doc["saved_output"]["provider_job_id"] == provider_job_id
    assert not [c for c in w.calls if c[0] == "check_status" or c[0] == "poll_inpaint_job"]


# CD102R-Low-3: reframe checks that the cleanup answer is an image before it counts as the paid output.
@pytest.mark.asyncio
async def test_an_unreadable_reframe_cleanup_is_still_the_providers_failure(monkeypatch, make_world):
    w = make_world()
    result = await drive_reframe(monkeypatch, w, cleaned=b"not an image")
    assert result["status"] == "retry_scheduled" and w.provider == 1
    w.kiq.assert_awaited_once()
    assert "saved_output" not in w.job_doc and w.bookings == []


# CD102R-Low-4: the saved output stays small: long lists are cut to SAVED_LIST_CAP with their count kept.
@pytest.mark.asyncio
async def test_a_long_glossary_is_capped_in_the_saved_output_and_the_log(monkeypatch, make_world, caplog):
    entities = [{"name": f"인물{i}", "type": "CHARACTER", "role": "extra",
                 "variants": [{"id": f"C_P{i}", "description": "d"}]} for i in range(120)]
    case = ("id_converter_glossary", "glossary save", "update_glossary:None", 1)
    w = make_world()
    w.plan["update_glossary:None"] = (await _probe_start(monkeypatch, make_world, case), -1)
    caplog.set_level(logging.INFO)
    await drive_glossary(monkeypatch, w, entities=entities)
    saved = w.job_doc["saved_output"]
    assert len(saved["glossary"]) == guard.SAVED_LIST_CAP == 50 and saved["glossary_count"] == 120
    assert "C_P49" in caplog.text and "C_P50" not in caplog.text
    assert "glossary: 50 item(s); glossary_count: 120" in w.job_doc["error_detail"]


def test_an_oversized_saved_output_keeps_only_its_counts_and_addresses():
    big = {"image_url": "https://cdn/x.png", "provider": "gemini", "items": ["x" * 5000] * 40}
    capped = guard._capped(big)
    assert capped == {"image_url": "https://cdn/x.png", "provider": "gemini", "items": "40 item(s), not kept: too large"}
    small = {"items": list(range(60)), "n": 1}
    assert guard._capped(small) == {"items": list(range(50)), "items_count": 60, "n": 1}
    assert guard._capped({"a": [1, 2]}) == {"a": [1, 2]}


@pytest.mark.asyncio
async def test_bubble_detect_saves_the_converted_bubbles_not_the_raw_answer(monkeypatch, make_world):
    w = make_world()
    monkeypatch.setattr(webtoon_bubble_detect_generation, "_pad_bbox", _raiser(
        w, "bug:None", webtoon_bubble_detect_generation._pad_bbox))
    w.plan["bug:None"] = (1, -1)
    result = await drive_bubble_detect(monkeypatch, w)
    saved = w.job_doc["saved_output"]
    assert result["status"] == "failed" and saved["bubble_count"] == 2
    assert all(set(b) == {"bbox", "text", "kind"} for b in saved["bubbles"])


# --- fix-pass mutation remediation --------------------------------------------------------------------------------


def test_the_saved_output_cap_is_on_its_json_characters():
    at_cap = {"text": "x" * (guard.SAVED_CHARS_CAP - len('{"text": ""}'))}
    assert len(json.dumps(at_cap, ensure_ascii=False)) == guard.SAVED_CHARS_CAP == 100_000
    assert guard._capped(at_cap) == at_cap  # at the cap: kept
    over = {"text": at_cap["text"] + "x", "n": [1]}
    assert guard._capped(over) == {"text": over["text"], "n": "1 item(s), not kept: too large"}
    korean = {"glossary": ["유라" * 15_000]}  # 30,000 characters; escaped (\\uXXXX) it would be 180,000
    assert guard._capped(korean) == korean


@pytest.mark.asyncio
async def test_fail_after_paid_caps_the_saved_output_itself(sleeps):
    store = _Store()
    await guard.fail_after_paid(store, "j", VideoJobError.internal("x"), output={"items": list(range(60))})
    assert store.calls[0][2]["saved_output"] == {"items": list(range(50)), "items_count": 60}


@pytest.mark.asyncio
async def test_a_requeue_without_a_paid_output_is_one_call_and_raises_as_before(sleeps):
    seen: list = []
    with pytest.raises(Down):
        await guard.requeue_or_fail(_Store(), JOB, VideoJobError.internal("x"), JobStateMachine("j"),
                                    _failing(5, seen))
    assert seen == [1] and sleeps == []
    assert await guard.requeue_or_fail(_Store(), JOB, VideoJobError.internal("x"), JobStateMachine("j"),
                                       _failing(0, [])) is None


@pytest.mark.asyncio
async def test_a_requeue_that_never_lands_names_itself_and_writes_no_record(sleeps, caplog):
    seen: list = []
    caplog.set_level(logging.INFO)
    result = await guard.requeue_or_fail(_Store(), JOB, VideoJobError.internal("x"), _paid_machine(),
                                         _failing(5, seen))
    assert result["status"] == "failed" and seen == [1, 1, 1]
    assert "[j] writing the requeue failed (try 1/3" in caplog.text
    record = next(r for r in caplog.records if "the requeue could not be written" in r.getMessage())
    assert record.getMessage() == "[j] the requeue could not be written; the job fails with its saved output"
    assert record.exc_info[0] is Down and "record's failed status" not in caplog.text


@pytest.mark.asyncio
async def test_each_lipsync_step_names_itself_in_its_retries(monkeypatch, make_world, caplog):
    async def script(kw):
        first = kw["first_render"].video_path
        await kw["archive_render"](2, first)
        assert await kw["report_sink"]({"r": 1}) == "projects/p1/lipsync-reports/job-1.json"
        return await _fallback_script(kw)

    w = make_world()
    m, provider, prepared, machine = _lipsync_env(monkeypatch, w, script)

    async def upload_json(key, value, *a, **k):
        w.hit("upload_json_object:None", "upload_json_object", [key], {})

    monkeypatch.setattr("app.services.s3.upload_json_object", upload_json)
    for key in ("update_job_status:uploading", "upload_video:None", "download_video:None", "upload_json_object:None"):
        w.plan[key] = (1, 1)  # each step's first try fails once
    caplog.set_level(logging.INFO)
    await _run_lipsync(m, provider, prepared, machine)
    for line in ("fetching render 1 failed (try 1/3", "uploading render 2's archive failed (try 1/3",
                 "uploading the lip-sync report failed (try 1/3", "writing the uploading status failed (try 1/3"):
        assert line in caplog.text, line
    w2 = make_world()
    m, provider, prepared, machine = _lipsync_env(monkeypatch, w2, _fallback_script)
    w2.plan["upload_video:None"] = (1, 1)
    await _run_lipsync(m, provider, prepared, machine)
    w3 = make_world()
    m, provider, prepared, machine = _lipsync_env(monkeypatch, w3, _fallback_script)
    w3.plan["upload_video:None"] = (2, 1)
    caplog.clear()
    await _run_lipsync(m, provider, prepared, machine)
    assert "uploading the lip-synced clip failed (try 1/3" in caplog.text
    caplog.clear()
    w4 = make_world()
    m, provider, prepared, machine = _lipsync_env(monkeypatch, w4, _fallback_script)
    w4.plan["upload_video:None"] = (1, 1)
    await _run_lipsync(m, provider, prepared, machine)
    assert "uploading the raw clip failed (try 1/3" in caplog.text


@pytest.mark.asyncio
async def test_a_failed_style_scorer_logs_its_job(monkeypatch, make_world, caplog):
    w = make_world()
    w.plan["score:None"] = (1, -1)
    caplog.set_level(logging.INFO)
    await drive_prop(monkeypatch, w)
    assert "[PROP-GEN] job-1 - style scorer failed; the sheet is kept, not measured" in caplog.text


@pytest.mark.asyncio
async def test_an_unreadable_reframe_cleanup_says_so(monkeypatch, make_world):
    w = make_world()
    await drive_reframe(monkeypatch, w, cleaned=b"not an image")
    assert w.job_doc["error_message"] == "The cleaned panel from Gemini is not a readable image"


@pytest.mark.asyncio
async def test_an_inline_resume_names_its_project_write(monkeypatch, make_world, caplog):
    first = make_world()
    first.plan["update_chunks:None"] = (2, -1)
    await _batch(monkeypatch, first, inline=True)
    resumed = make_world()
    resumed.plan["update_chunks:None"] = (1, 1)
    caplog.set_level(logging.INFO)
    await _batch(monkeypatch, resumed, inline=True, job_fields={
        "completed_chunks": 2, "retry_count": 1, "chunks_data": first.job_doc["chunks_data"]})
    assert "[job1] writing the project's chunks failed (try 1/3" in caplog.text



# --- CD-102 spot-check of the fix pass (03-review.md "Spot-check of the fix pass") ---------------------------------
# Strict xfail on d99e0293d (cd102-2026-12-07/logs/05-xfail-first-spot-fix.log); removed by the fixes.
SPOT = pytest.mark.xfail(strict=True, raises=(AssertionError, AttributeError, KeyError, TypeError, Down),
                         reason="CD-102 spot-check: not built on d99e0293d (logs/05-xfail-first-spot-fix.log)")

LONG_GLOSSARY = [{"name": f"인물{i}", "type": "CHARACTER", "role": "extra",
                  "variants": [{"id": f"C_P{i}", "description": "d"}]} for i in range(120)]
GLOSSARY_COPY = "mithril/p1/id-converter/job1/glossary.json"


# CD102R-FP-Medium-1: the cap never loses a paid result: the field stays capped, the S1_SAVED_OUTPUT line carries the
# whole output, and the glossary is also copied whole to S3 (its address in the saved output).
@SPOT
@pytest.mark.asyncio
async def test_a_glossary_that_cannot_be_saved_is_copied_whole_to_s3_and_the_log(monkeypatch, make_world, caplog):
    case = ("id_converter_glossary", "glossary save", "update_glossary:None", 1)
    w = make_world()
    w.plan["update_glossary:None"] = (await _probe_start(monkeypatch, make_world, case), -1)
    caplog.set_level(logging.INFO)
    await drive_glossary(monkeypatch, w, entities=LONG_GLOSSARY)
    saved = w.job_doc["saved_output"]
    assert saved["glossary_key"] == GLOSSARY_COPY and w.s3[GLOSSARY_COPY] == LONG_GLOSSARY
    assert len(saved["glossary"]) == 50 and saved["glossary_count"] == 120  # the field stays capped
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("S1_SAVED_OUTPUT job=job1"))
    assert json.loads(line.split(" output=", 1)[1])["glossary"] == LONG_GLOSSARY


@SPOT
@pytest.mark.asyncio
async def test_a_glossary_copy_that_cannot_be_saved_leaves_the_whole_glossary_in_the_log(monkeypatch, make_world,
                                                                                          caplog):
    case = ("id_converter_glossary", "glossary save", "update_glossary:None", 1)
    w = make_world()
    w.plan["update_glossary:None"] = (await _probe_start(monkeypatch, make_world, case), -1)
    w.plan["upload_json_object:None"] = (1, -1)
    caplog.set_level(logging.INFO)
    await drive_glossary(monkeypatch, w, entities=LONG_GLOSSARY)
    assert "glossary_key" not in w.job_doc["saved_output"] and w.tries("upload_json_object:None") == 3
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("S1_SAVED_OUTPUT job=job1"))
    assert json.loads(line.split(" output=", 1)[1])["glossary"] == LONG_GLOSSARY
    assert "[job1] the glossary's copy could not be saved either; it is in the S1_SAVED_OUTPUT line" in caplog.text


@SPOT
@pytest.mark.asyncio
async def test_cd101_clips_written_is_complete_in_the_log(sleeps, caplog):
    clips = [f"1-{i}" for i in range(60)]
    store = _Store()
    caplog.set_level(logging.INFO)
    await guard.fail_after_paid(store, "j", VideoJobError.internal("x"), output={"clips_written": clips})
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("S1_SAVED_OUTPUT job=j "))
    assert json.loads(line.split(" output=", 1)[1]) == {"clips_written": clips}
    assert store.calls[0][2]["saved_output"] == {"clips_written": clips[:50], "clips_written_count": 60}


# CD102R-FP-Medium-2: a store blip right after the submit leaves the SUBMITTED write out (the clip still completes);
# the provider's job id then goes with the POLLING (and UPLOADING) write.
@SPOT
@pytest.mark.asyncio
@pytest.mark.parametrize("name,provider_job_id", [("video", "pj1"), ("video_inpaint", "operations/op1")])
async def test_a_store_blip_after_the_submit_no_longer_fails_the_clip(monkeypatch, make_world, name, provider_job_id):
    w = make_world()
    w.plan["update_job_status:submitted"] = (1, -1)
    result = await _run(monkeypatch, w, name)
    assert result["status"] == "completed" and w.provider == 1 and w.tries("update_job_status:submitted") == 3
    w.kiq.assert_not_awaited()
    for status in ("polling", "uploading"):
        write = next(c for c in w.calls if c[0] == "update_job_status" and c[1][1] == status)
        assert write[2]["provider_job_id"] == provider_job_id


# CD102R-FP-Low-1: only the PENDING write is retried; the resume is queued once, and a queue that fails fails the job
# with its saved chunks (never two resumes).
@SPOT
@pytest.mark.asyncio
async def test_a_resume_is_queued_once_and_a_failed_queue_fails_with_the_saved_chunks(monkeypatch, make_world):
    key, start = SECOND_CHUNK_SAVE["sequential"]
    w = make_world()
    w.plan[key] = (start, -1)
    w.kiq.side_effect = Down("the queue is unavailable")
    result = await _batch(monkeypatch, w)
    assert result["status"] == "failed" and w.kiq.await_count == 1 and w.tries("update_job:pending") == 1
    assert w.job_doc["saved_output"] == {"provider": "gemini", "unsaved_chunk": 1, "saved_chunks": 1}


@SPOT
@pytest.mark.asyncio
async def test_requeue_or_fail_retries_the_pending_write_only(sleeps, caplog):
    writes: list = []
    queued: list = []

    async def queue():
        queued.append(1)

    assert await guard.requeue_or_fail(_Store(), JOB, VideoJobError.internal("x"), _paid_machine(),
                                       _failing(2, writes), queue) is None
    assert writes == [1, 1, 1] and queued == [1]
    seen: list = []
    caplog.set_level(logging.INFO)
    failed = await guard.requeue_or_fail(_Store(), JOB, VideoJobError.internal("x"), _paid_machine(),
                                         _failing(0, []), _failing(5, seen))
    assert failed["status"] == "failed" and seen == [1]
    assert "[j] the resume could not be queued; the job fails with its saved output" in caplog.text
