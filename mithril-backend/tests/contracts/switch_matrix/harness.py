"""D-01 harness: build the requests of the driven stages under one switch configuration, offline.

``requests_under(config)`` returns ``{name: exact text}`` for the requests the backend sends from the driven stages:
the text-stage requests as S3-008 builds them (its recorded runs), the keyframe image requests, the model calls the
render stages make on the way (people check, identity crops, cards, visual checks, the 06 video request), the S3 reads
and TTS requests of the voiced paths, and the clip submits. It does not drive sheet requests, the text-stage handlers,
speech alignment or post-render audio (see ``registry.NOT_REACHED``). Nothing leaves the process:

- these entry points are recording fakes or refusals (``_PATCHED``): the LLM and image providers, Seedance, TTS
  (``synthesize_dialogue``), S3 uploads, downloads and the S3 client (reads find nothing), the run and job services,
  credits, Redis (fails as in an outage), ``get_db`` (refused before a client is built), the daily voice check;
- any httpx request is recorded (method, host, path, body digest; never headers) and refused before it is sent;
- the socket layer refuses any connection (``NetworkGuard``); an attempt is recorded and fails the matrix test;
- settings are built from the given values only (``build_settings``): no OS environment, no env file.

A handler that stops (a guard refuses, a reply fails its check) is recorded as its outcome, so the matrix still sees
the difference between configurations.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import socket
import sys
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any, Iterator

from app.config import Settings, get_settings
from app.models.job import JobStatus, JobType
from app.models.provider import VideoStatusResult, VideoSubmitResult
from app.providers.llm.base import Usage
from tests.contracts.switch_matrix import episode as ep

AUDIO_MODES = ("silent_draft", "voiced")
FAKE_KEY = "switch-matrix-not-a-key"
KEY_FIELDS = ("gemini_api_key", "ark_api_key", "elevenlabs_api_key", "anthropic_api_key", "openai_api_key")


class ProviderCallBlocked(RuntimeError):
    """A connection was attempted. The matrix never reaches a provider."""


class FirestoreRefused(RuntimeError):
    """A direct Firestore client was asked for. The matrix never builds one (no shared-sandbox reads or writes)."""


class NetworkGuard:
    def __init__(self) -> None:
        self.attempts: list[str] = []

    @contextmanager
    def active(self) -> Iterator[None]:
        real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex
        real_getaddrinfo, real_create = socket.getaddrinfo, socket.create_connection
        guard = self

        def refuse(*args: Any, **kwargs: Any) -> Any:
            target = repr(args[1:] if args and isinstance(args[0], socket.socket) else args)[:200]
            guard.attempts.append(target)
            raise ProviderCallBlocked(f"switch matrix: network refused ({target})")

        socket.socket.connect = refuse  # type: ignore[method-assign]
        socket.socket.connect_ex = refuse  # type: ignore[method-assign]
        socket.getaddrinfo = refuse  # type: ignore[assignment]
        socket.create_connection = refuse  # type: ignore[assignment]
        try:
            yield
        finally:
            socket.socket.connect, socket.socket.connect_ex = real_connect, real_connect_ex  # type: ignore[method-assign]
            socket.getaddrinfo, socket.create_connection = real_getaddrinfo, real_create  # type: ignore[assignment]


# --- settings -----------------------------------------------------------------------------------------------------


def build_settings(values: dict[str, Any]) -> Settings:
    """``Settings`` exactly as the stack would build them from ``values`` (explicit, so the profile fills the rest).

    Review M-2: only ``values`` count. Neither the OS environment nor an env file is read, so an exported
    ``RC3_*`` or ``VIDEOS_BUCKET`` in the shell running the tests cannot change the baseline.

    12-17: pictures draw with OpenAI by default whenever an OpenAI key is set, and every key here is set (``FAKE_KEY``).
    The recorded requests are Gemini's, so the matrix draws with Gemini unless ``values`` says otherwise; OpenAI's
    request is checked in tests/test_openai_image_provider_1217.py. The same for text and vision (12-17 migration):
    every routed task stays on Gemini (``ai_default_provider``) unless ``values`` says otherwise."""
    return _Hermetic(**{"image_draw_provider": "gemini", "ai_default_provider": "gemini", **values})


class _Hermetic(Settings):
    @classmethod
    def settings_customise_sources(cls, settings_cls, init_settings, env_settings, dotenv_settings,
                                   file_secret_settings):  # type: ignore[override]
        return (init_settings,)


@contextmanager
def applied(settings: Settings) -> Iterator[None]:
    """Copy ``settings`` onto every settings object the process uses, then restore each.

    That is the cached ``get_settings()`` object **and** any other ``Settings`` instance an ``app`` module holds. Most
    modules hold the cached one (``settings = get_settings()`` at import), but a module imported while a test had
    cleared the cache keeps another object for the rest of the process. The phase gate's ``-n 4`` run showed it
    (59ad1dc2, full suite seed 0): such a module saw no API key and stopped before its request."""
    targets = _settings_objects()
    saved = [(obj, dict(obj.__dict__)) for obj in targets]
    try:
        for obj in targets:
            obj.__dict__.update(settings.__dict__)
            for name in KEY_FIELDS:
                if name in obj.__dict__:
                    obj.__dict__[name] = FAKE_KEY
        yield
    finally:
        for obj, state in saved:
            obj.__dict__.clear()
            obj.__dict__.update(state)


def _settings_objects() -> list[Settings]:
    found: dict[int, Settings] = {}
    live = get_settings()
    found[id(live)] = live
    for module in list(sys.modules.values()):
        if not getattr(module, "__name__", "").startswith("app."):
            continue
        for value in list(getattr(module, "__dict__", {}).values()):
            if isinstance(value, Settings):
                found[id(value)] = value
    return list(found.values())


# --- canonical text -------------------------------------------------------------------------------------------------


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _digest_bytes(data: bytes) -> str:
    """``sha256:<hex>`` of the bytes; a PNG as ``png:<hex>`` of its decoded pixels (mode, size, pixel bytes).

    L5-15 (2026-12-16): the stages re-encode pictures before they send them, and two zlib builds (the 3.12 venv's
    1.2.12, the 3.11 image's 1.3.1) compress the same pixels to other bytes; a PNG encoded at another compression level
    broke 27 matrix tests while every pixel was the same. PNG is lossless, so the pixels are what was sent: any change
    of the picture still changes the digest. JPEG stays by its bytes: it is lossy, so another encoder changes the
    pixels too, and decoding would hide nothing it can tell apart. Bytes that only start like a PNG stay by their
    bytes."""
    if data[:8] == PNG_SIGNATURE:
        from PIL import Image, UnidentifiedImageError

        try:
            with Image.open(io.BytesIO(data)) as image:
                image.load()
                return "png:" + hashlib.sha256(
                    f"{image.mode}|{image.size[0]}x{image.size[1]}|".encode() + image.tobytes()).hexdigest()
        except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
            pass  # a fake's stand-in that only starts like a PNG: by its bytes
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _plain(value: Any) -> Any:
    """JSON-able form of a request: bytes become their digest, models their dump."""
    if isinstance(value, (bytes, bytearray)):
        return _digest_bytes(bytes(value))
    if hasattr(value, "model_dump"):
        dumped = value.model_dump()
        # ``ImageGenerateRequest.prompt_version`` (#1071) only labels the AI call log and is never sent; while unset it
        # is left out, so the requests recorded before it existed still match. A set value is kept.
        if isinstance(dumped, dict) and "prompt_version" in dumped and dumped["prompt_version"] is None:
            del dumped["prompt_version"]
        return _plain(dumped)
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted(_plain(v) for v in value)
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return repr(type(value).__name__)


def sent(value: Any) -> str:
    return json.dumps(_plain(value), ensure_ascii=False, sort_keys=True)


# --- fakes -----------------------------------------------------------------------------------------------------------


def _png(seed: str) -> bytes:
    """A small PNG unique to ``seed``, so a changed reference changes the request digest. Stored uncompressed
    (review L-4), so its bytes do not depend on the Pillow or zlib build."""
    from PIL import Image

    h = hashlib.sha256(seed.encode()).digest()
    out = io.BytesIO()
    Image.new("RGB", (16, 9), (h[0], h[1], h[2])).save(out, format="PNG", compress_level=0)
    return out.getvalue()


class Recorder:
    """Every outbound request, in order, as (kind, payload)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []

    def add(self, kind: str, payload: Any) -> None:
        self.calls.append((kind, payload))


class _NoRedis:
    """A Redis client whose every command fails, as in an outage: the rate limits run without their slot (fail-open)."""

    def __getattr__(self, name: str) -> Any:
        async def refused(*a: Any, **k: Any) -> Any:
            raise ConnectionError("switch matrix: no Redis")

        return refused


def _silence() -> bytes:
    import wave

    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0" * 16000)
    return out.getvalue()


def _no_such_key(operation: str) -> BaseException:
    """A "NoSuchKey" error that every caller catches: an instance of botocore's ``ClientError`` and of every other
    ``ClientError`` class an ``app`` module holds. In a shared -n 4 worker an earlier test leaves some modules bound to
    another ``ClientError`` class (phase gates bb22064f, 065b7995), and a real one would slip past their ``except``."""
    from botocore.exceptions import ClientError

    found: list[type] = [ClientError]
    for module in list(sys.modules.values()):
        if not getattr(module, "__name__", "").startswith("app."):
            continue
        cls = getattr(module, "__dict__", {}).get("ClientError")
        if isinstance(cls, type) and issubclass(cls, BaseException) and cls not in found:
            found.append(cls)
    bases = tuple(c for c in found if not any(o is not c and issubclass(o, c) for o in found))
    miss = type("SwitchMatrixNoSuchKey", bases, {})
    exc = miss.__new__(miss)
    BaseException.__init__(exc, f"switch matrix: NoSuchKey ({operation})")
    exc.response = {"Error": {"Code": "NoSuchKey", "Message": "switch matrix"}}
    exc.operation_name = operation
    return exc


class _FakeS3:
    """The boto3 S3 client the handlers read with: every call is recorded as a request and finds nothing
    (``NoSuchKey`` for reads), as for an empty bucket. Nothing is sent; no boto3 client is built."""

    def __init__(self, rec: "Recorder") -> None:
        self.rec = rec

    def __getattr__(self, name: str) -> Any:
        def call(*a: Any, **k: Any) -> Any:
            self.rec.add("s3", {"op": name, **{key: k[key] for key in ("Bucket", "Key", "Prefix") if key in k}})
            if name in ("get_object", "head_object"):
                raise _no_such_key(name)
            if name.startswith("list_objects"):
                return {"Contents": [], "KeyCount": 0}
            raise ProviderCallBlocked(f"switch matrix: S3 {name} is not faked")

        return call


class FakeLLM:
    """Records ``generate_structured`` calls and answers from ``REPLIES`` by stage; unknown stages get ``{}``."""

    def __init__(self, rec: Recorder) -> None:
        self.rec = rec

    async def generate_structured(self, model: str, prompt: Any, response_schema: Any, **kwargs: Any):
        meta = kwargs.get("meta") or {}
        self.rec.add("llm", {"model": model, "prompt": prompt, "schema": response_schema,
                             **{k: v for k, v in kwargs.items() if k != "api_key"}})
        reply = REPLIES.get(meta.get("stage"), lambda p: {})(prompt)
        return json.loads(json.dumps(reply)), Usage(10, 20, 30)


def _video_reply(prompt: Any) -> dict[str, Any]:
    return {"status": "ready", "issues": [],
            "payload": {"jobs": [{"job_id": f"VJ-{s}", "shot_ids": [s], "provider_prompt": f"{s}: the moment plays."}
                                 for s in ep.SHOTS]}}


REPLIES: dict[str, Any] = {"rc3_video_request": _video_reply, "rc3_06_video_request": _video_reply}


class FakeImageProvider:
    model_name = "switch-matrix-image"

    def __init__(self, rec: Recorder) -> None:
        self.rec = rec

    def validate_request(self, request: Any) -> None:
        return None

    def get_constraints(self) -> Any:
        return SimpleNamespace(max_reference_images=14)

    async def generate_image(self, request: Any, api_key: str) -> bytes:
        self.rec.add("image", request)
        return _png("drawn:" + (getattr(request, "prompt", "") or ""))


class FakeSeedance:
    rec: Recorder | None = None

    def get_constraints(self) -> Any:
        return SimpleNamespace(polling=SimpleNamespace(interval_ms=0, max_attempts=2))

    async def submit_job(self, request: Any, api_key: str) -> Any:
        assert FakeSeedance.rec is not None
        FakeSeedance.rec.add("video", request)
        return VideoSubmitResult(job_id="task-1")

    async def check_status(self, job_id: str, api_key: str) -> Any:
        return VideoStatusResult(job_id=job_id, status="completed", total_tokens=100_000)

    async def download_video(self, job_id: str, api_key: str) -> bytes:
        return b"not-an-mp4"


class FakeRuns:
    """The run service over the QA-S1 episode. Unknown reads return None (the handlers' fail-open paths)."""

    def __init__(self, *, drawn: bool, audio_mode: str = "silent_draft") -> None:
        self.run = ep.run_doc()
        self.direction = ep.direction_doc()
        self.storyboard = ep.storyboard_doc()
        self.frames = {s: ep.frame_doc(s, drawn=drawn) for s in ep.SHOTS}
        self.plan = ep.video_plan_doc(audio_mode)
        self.clips = {s: {"shotId": s, "order": i, "status": "queued"} for i, s in enumerate(ep.SHOTS)}
        self.props, self.backgrounds = ep.props_and_backgrounds()

    async def get_run(self, *a: Any) -> Any:
        return self.run

    async def get_direction(self, *a: Any) -> Any:
        return self.direction

    async def get_storyboard(self, *a: Any) -> Any:
        return self.storyboard

    async def get_frame(self, project_id: str, run_id: str, direction_id: str, storyboard_id: str, shot_id: str):
        return self.frames.get(shot_id)

    async def list_frames(self, *a: Any) -> Any:
        return list(self.frames.values())

    async def upsert_frame(self, project_id, run_id, direction_id, storyboard_id, shot_id, fields) -> None:
        self.frames.setdefault(shot_id, {}).update(fields)

    async def list_character_props(self, project_id: str) -> Any:
        return [p for p in self.props if p.get("category") == "character"]

    async def list_object_props(self, project_id: str) -> Any:
        return [p for p in self.props if p.get("category") == "object"]

    async def list_backgrounds(self, project_id: str) -> Any:
        return self.backgrounds

    async def get_video_plan(self, *a: Any) -> Any:
        return self.plan

    async def update_video_plan(self, *a: Any) -> None:
        self.plan.update(a[-1])

    async def list_voice_profiles(self, project_id: str) -> Any:
        """An approved Voice Bible profile per speaking character (the voice gate passes)."""
        return [{"characterKey": f"name:{ep.NAMES[c]}", "variantIds": [c], "status": "approved",
                 "voice": {"providerVoiceId": f"voice-{c}", "provider": "elevenlabs"}}
                for c in (ep.HAYUN, ep.MIRA, ep.DOGYEOM, ep.TAEO)]

    async def list_clips(self, *a: Any) -> Any:
        return sorted(self.clips.values(), key=lambda c: c["order"])

    async def upsert_clip(self, project_id, run_id, direction_id, storyboard_id, plan_id, shot_id, fields) -> None:
        self.clips.setdefault(shot_id, {"shotId": shot_id, "order": 0}).update(fields)

    async def get_project(self, project_id: str) -> Any:
        # #1122: ``call_stage`` reads the project's ``outputLanguage``; the golden was recorded on a Korean project.
        return {}

    def __getattr__(self, name: str) -> Any:
        async def unknown(*a: Any, **k: Any) -> Any:
            return None

        return unknown


class FakeQueue:
    def __init__(self, job: Any) -> None:
        self.job = job

    async def get_job(self, job_id: str) -> Any:
        return self.job

    async def update_job_status(self, *a: Any, **k: Any) -> None:
        return None

    async def fail_job(self, *a: Any, **k: Any) -> None:
        return None

    def __getattr__(self, name: str) -> Any:
        async def unknown(*a: Any, **k: Any) -> Any:
            return SimpleNamespace(id=f"job-{name}")

        return unknown


class FakeCredits:
    async def record_credit(self, **k: Any) -> None:
        return None

    async def is_admin(self, user_id: str) -> bool:
        return True

    async def get_user_summary(self, user_id: str) -> Any:
        return {}

    def __getattr__(self, name: str) -> Any:
        async def unknown(*a: Any, **k: Any) -> Any:
            return None

        return unknown


def _job(kind: str, shot_id: str | None = None) -> Any:
    return SimpleNamespace(
        id=f"{kind}-{shot_id or 'plan'}", project_id="qa-s1", rc3_run_id="run", rc3_direction_id="dir",
        rc3_storyboard_id="sb", rc3_plan_id="plan", rc3_shot_id=shot_id, rc3_chain=False, user_id="u-matrix",
        type=JobType.RC3_FRAME if kind == "frame" else JobType.RC3_CLIP, status=JobStatus.PENDING,
        cancellation_requested=False, retry_count=0, rc3_qa_correction=None, rc3_auto_redraw_of=None,
    )


_PATCHED = (
    "get_llm_provider", "upload_json_object", "upload_image", "upload_video", "download_image", "get_rc3_run_service",
    "get_job_queue_service", "get_credits_service", "bind_job_context", "gemini_image_provider", "SeedanceProvider",
    "enqueue_clip", "enqueue_frame", "get_id_converter_service", "get_job_metrics", "get_db", "get_redis", "_get_redis",
    # #1033 R8: once per process per UTC day, the first dialogue job starts a background health check of the listed
    # voices (logged only). Which configuration would carry it depends on test order and the date, so it is held off.
    "maybe_check_voices", "maybe_check_used_voice",
    # S3 reads (the TTS cache, dialogue audio): a recording fake that answers "no such key" (review M-2).
    "get_s3_client",
    # ElevenLabs TTS: recorded as a request ("tts"); answers one second of silence as WAV.
    "synthesize_dialogue",
    # The TTS cache read itself (``dialogue_mux``): a miss, recorded as the same S3 read. Faked above the S3 client
    # because, in a shared -n 4 worker, an earlier test leaves ``dialogue_mux.ClientError`` bound to another class,
    # so a real ``ClientError`` from the fake client was not caught (phase gate bb22064f).
    "_get_object_or_none",
)

# Review M-2: the voiced dialogue shots used to stop after their TTS request (their ElevenLabs line needs speech
# alignment, which this harness does not run). Since native audio is always on (intent/1080-rc3-switches-are-too-many-to-set)
# Seedance voices them and none stops. ``tests/test_rc3_switch_matrix.py`` checks that exactly these shots end so.
VOICED_PINNED_FAILURES: tuple[str, ...] = ()
VOICED_PINNED_ERROR = "The line's voice could not be prepared"


@contextmanager
def fakes(rec: Recorder, runs: FakeRuns, job: Any) -> Iterator[None]:
    """Replace every outbound entry point in every loaded ``app`` module, then restore."""
    llm, image, credits = FakeLLM(rec), FakeImageProvider(rec), FakeCredits()
    FakeSeedance.rec = rec

    async def upload(data: Any, key: str, *a: Any, **k: Any) -> str:
        return f"https://example.invalid/{key}"

    async def download(url: str) -> bytes:
        return _png(url)

    async def nothing(*a: Any, **k: Any) -> None:
        return None

    async def metrics(*a: Any, **k: Any) -> dict[str, Any]:
        return {}

    async def s3_miss(key: str) -> None:
        rec.add("s3", {"op": "get_object", "Bucket": get_settings().videos_bucket, "Key": key})
        return None

    async def tts(text: str, voice_id: str, api_key: str = "", **k: Any) -> bytes:
        rec.add("tts", {"text": text, "voiceId": voice_id, **k})
        return _silence()

    def no_redis(*a: Any, **k: Any) -> Any:
        return _NoRedis()

    def no_firestore(*a: Any, **k: Any) -> Any:
        rec.add("firestore_refused", "get_db")
        raise FirestoreRefused("switch matrix: no Firestore client is built")

    values = {
        "get_llm_provider": lambda *a, **k: llm, "upload_json_object": upload, "upload_image": upload,
        "upload_video": upload, "download_image": download, "get_rc3_run_service": lambda: runs,
        "get_job_queue_service": lambda: FakeQueue(job), "get_credits_service": lambda: credits,
        "bind_job_context": lambda *a, **k: None, "gemini_image_provider": image, "SeedanceProvider": FakeSeedance,
        "enqueue_clip": nothing, "enqueue_frame": nothing,
        "get_id_converter_service": lambda: SimpleNamespace(get_data=nothing),
        "get_job_metrics": metrics,
        "get_db": no_firestore,
        "get_redis": no_redis,
        "_get_redis": no_redis,
        "maybe_check_voices": lambda *a, **k: False,
        "maybe_check_used_voice": lambda *a, **k: False,
        "get_s3_client": lambda *a, **k: _FakeS3(rec),
        "synthesize_dialogue": tts,
        "_get_object_or_none": s3_miss,
    }
    import httpx

    def http_record(request: Any) -> None:
        url = request.url
        rec.add("http", {"method": request.method, "url": f"{url.scheme}://{url.host}{url.path}",
                         "body": _digest_bytes(bytes(request.content or b""))})

    async def refuse_async(self: Any, request: Any, *a: Any, **k: Any) -> Any:
        http_record(request)
        raise ProviderCallBlocked(f"switch matrix: {request.method} {request.url.host} refused before sending")

    def refuse_sync(self: Any, request: Any, *a: Any, **k: Any) -> Any:
        http_record(request)
        raise ProviderCallBlocked(f"switch matrix: {request.method} {request.url.host} refused before sending")

    import shutil
    import subprocess

    # Phase gate bb22064f (Python 3.11 container): ffmpeg is installed there and not on the developer Mac, so clip
    # checks and audio muxing took different paths. Every external program is "not installed" here, on every machine.
    async def no_program_async(*a: Any, **k: Any) -> Any:
        raise FileNotFoundError("switch matrix: no external program is run")

    def no_program(*a: Any, **k: Any) -> Any:
        raise FileNotFoundError("switch matrix: no external program is run")

    saved: list[tuple[Any, str, Any]] = [(httpx.AsyncClient, "send", httpx.AsyncClient.send),
                                         (httpx.Client, "send", httpx.Client.send)]
    for owner, name, value in ((shutil, "which", lambda *a, **k: None),
                               (asyncio, "create_subprocess_exec", no_program_async),
                               (asyncio, "create_subprocess_shell", no_program_async),
                               (subprocess, "run", no_program), (subprocess, "Popen", no_program),
                               (subprocess, "check_output", no_program), (subprocess, "call", no_program)):
        saved.append((owner, name, getattr(owner, name)))
        setattr(owner, name, value)
    httpx.AsyncClient.send = refuse_async  # type: ignore[method-assign]
    httpx.Client.send = refuse_sync  # type: ignore[method-assign]
    for module in list(sys.modules.values()):
        if not getattr(module, "__name__", "").startswith("app."):
            continue
        for name in _PATCHED:
            if name in getattr(module, "__dict__", {}):
                saved.append((module, name, module.__dict__[name]))
                setattr(module, name, values[name])
    try:
        yield
    finally:
        for module, name, value in reversed(saved):
            setattr(module, name, value)


# --- producers ------------------------------------------------------------------------------------------------------


def _outcome(result: Any) -> str:
    if isinstance(result, dict):
        return sent({k: result.get(k) for k in ("status", "error") if k in result})
    return sent(result)


def _calls(prefix: str, rec: Recorder) -> dict[str, str]:
    return {f"{prefix}.call{n:02d}.{kind}": sent(payload) for n, (kind, payload) in enumerate(rec.calls)}


async def _frames(drawn: bool) -> dict[str, str]:
    from app.workers.handlers import rc3_frame_generation as handler

    out: dict[str, str] = {}
    runs = FakeRuns(drawn=drawn)
    label = "redraw" if drawn else "draw"
    for shot_id in ep.SHOTS:
        rec, job = Recorder(), _job("frame", shot_id)
        with fakes(rec, runs, job):
            try:
                result = await handler.process_rc3_frame(job.id)
            except Exception as exc:  # the handler catches its own; anything left is an outcome too
                result = {"status": "raised", "error": type(exc).__name__}
        out.update(_calls(f"frame.{label}.{shot_id}", rec))
        out[f"frame.{label}.{shot_id}.outcome"] = _outcome(result)
    return out


async def _video_request(audio_mode: str) -> dict[str, str]:
    from app.workers.handlers import rc3_video_request_generation as handler

    runs = FakeRuns(drawn=True, audio_mode=audio_mode)
    rec, job = Recorder(), _job("video")
    job.id = "plan"
    with fakes(rec, runs, job):
        try:
            result = await handler.process_rc3_video_request(job.id)
        except Exception as exc:
            result = {"status": "raised", "error": type(exc).__name__}
    prefix = f"video_request.{audio_mode}"
    return {**_calls(prefix, rec), f"{prefix}.outcome": _outcome(result)}


async def _clips(audio_mode: str) -> dict[str, str]:
    from app.workers.handlers import rc3_clip_generation as handler

    out: dict[str, str] = {}
    runs = FakeRuns(drawn=True, audio_mode=audio_mode)
    for shot_id in ep.SHOTS:
        rec, job = Recorder(), _job("clip", shot_id)
        with fakes(rec, runs, job):
            try:
                result = await handler.process_rc3_clip(job.id)
            except Exception as exc:
                result = {"status": "raised", "error": type(exc).__name__}
        out.update(_calls(f"clip.{audio_mode}.{shot_id}", rec))
        out[f"clip.{audio_mode}.{shot_id}.outcome"] = _outcome(result)
    return out


def _text_s3008() -> dict[str, str]:
    """S3-008's recorded text-stage requests (calls 01, 02, 03, 05, schemas, item tags, sheet snapshot)."""
    from tests.test_rc3_step3_regression import built_requests

    return {f"text.{k}": v for k, v in built_requests().items()}


def reset_caches() -> None:
    """Module-level caches the render path keeps between jobs: emptied before each configuration, so neither an earlier
    configuration nor an earlier test can change what this one sends."""
    from app.runtime import progress
    from app.workers.handlers import rc3_visual_qa_check

    progress._eta_cache.clear()
    rc3_visual_qa_check._calibration.update({"at": None, "doc": None, "reason": None})


def requests_under(settings: Settings, guard: NetworkGuard) -> dict[str, str]:
    """Every request of the episodes under ``settings``, by name."""
    out: dict[str, str] = {}
    reset_caches()
    with applied(settings), guard.active():
        out.update(_text_s3008())

        async def render() -> None:
            out.update(await _frames(drawn=False))
            out.update(await _frames(drawn=True))
            for audio_mode in AUDIO_MODES:
                out.update(await _video_request(audio_mode))
                out.update(await _clips(audio_mode))

        asyncio.run(render())
    return out
