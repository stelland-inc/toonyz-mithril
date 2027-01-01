"""Shared test fixtures for integration tests."""

import importlib.metadata
import os
import socket
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from typing import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models.job import JobDocument, JobStatus, JobSubmitRequest
from app.models.provider import VideoSubmitResult, VideoStatusResult


# X-B1 (2026-11-28): google-auth never probes the cloud metadata server in tests. Without credentials it would try
# 169.254.169.254 for about 3 s each time a real client is built. Read by google-auth when it is first imported, so it
# is set before any test module imports the app. An explicit value in the environment wins.
os.environ.setdefault("NO_GCE_CHECK", "true")

# X-B1 review R-H1 (2026-11-28): no Google gRPC client in a test (Firestore, Cloud Monitoring) gets real credentials.
# gRPC traffic goes around the network guard below, so the credentials those clients would use are removed: the
# Firebase service account the settings would read (from the environment or ``mithril-backend/.env``; the environment
# wins over the file, and "" is the field's default), an explicit credentials file, and gcloud's own login (a folder
# that does not exist). A test that needs one of these sets it itself. Other keys read from ``.env`` (for example
# ``VERTEX_SERVICE_ACCOUNT_JSON``) are used over HTTP, which the guard refuses. Child processes a test starts do not
# get these settings or the guard.
os.environ["FIREBASE_SERVICE_ACCOUNT_JSON"] = ""
# 12-17: pictures default to OpenAI whenever an OpenAI key is set ("auto"), and ``mithril-backend/.env`` may hold one.
# Tests draw with the Gemini stand-ins they patch, never with OpenAI; a test that needs OpenAI patches the settings.
os.environ["IMAGE_DRAW_PROVIDER"] = "gemini"
# 12-17 (OpenAI migration): every routed AI task (``app.core.model_routing``) defaults to OpenAI under "auto" whenever an
# OpenAI key is set. Tests answer with Gemini stand-ins, never OpenAI; a test that routes to OpenAI patches the settings.
os.environ["AI_DEFAULT_PROVIDER"] = "gemini"
os.environ.pop("GOOGLE_APPLICATION_CREDENTIALS", None)
os.environ["CLOUDSDK_CONFIG"] = os.path.join(tempfile.gettempdir(), f"mithril-tests-without-gcloud-login-{os.getpid()}")


class MemoryStartClaims:
    """In-memory start claims (rc3_running_guard): ``create`` semantics, one winner per key."""

    def __init__(self):
        self.held: set[str] = set()

    async def claim(self, key: str) -> bool:
        if key in self.held:
            return False
        self.held.add(key)
        return True

    async def release(self, key: str) -> None:
        self.held.discard(key)


@pytest.fixture(autouse=True)
def no_project_image_model(monkeypatch):
    """#1200: jobs and routes read the project's picture model before drawing. Test stand-ins hold no such setting, so
    the read is off here; ``test_project_image_model.py`` tests it.

    CI's prompt-guard job has no Google packages, so the module cannot be imported there; nothing that job runs draws."""
    try:
        from app.services import picture_price
    except ImportError:
        return

    monkeypatch.setattr(picture_price, "use_project_model", AsyncMock())


@pytest.fixture(autouse=True)
def rc3_start_guard_in_memory(monkeypatch):
    """Handoff P0-2: submit routes look for a running job and take a start claim. Here that never reaches a Firestore
    client: no job is running and claims live in memory. A test that needs running jobs passes its own finder.

    CI's prompt-guard job has no FastAPI, so the module cannot be imported there; nothing that job runs submits a job."""
    try:
        from app.services import rc3_running_guard
    except ImportError:
        yield None
        return

    async def no_running_jobs(project_id, job_type):
        return []

    claims = MemoryStartClaims()
    monkeypatch.setattr(rc3_running_guard, "_unfinished_jobs", no_running_jobs)
    monkeypatch.setattr(rc3_running_guard, "_claims", claims)
    yield claims


@pytest.fixture(autouse=True)
def rc3_project_language(monkeypatch):
    """#1122: ``call_stage`` reads the project's ``outputLanguage``. Here every project is Korean unless a test
    replaces ``rc3_calls.get_rc3_run_service`` itself.

    CI's prompt-guard job installs only pytest, pydantic and jsonschema (``.github/workflows/ci.yml``), so
    ``rc3_calls`` cannot be imported there; no test that job runs calls a stage, so there is nothing to patch."""
    try:
        from app.workers.handlers import rc3_calls
    except ModuleNotFoundError:
        return

    class Projects:
        async def get_project(self, project_id):
            return {}

    monkeypatch.setattr(rc3_calls, "get_rc3_run_service", lambda: Projects())


@pytest.fixture
def sample_job_request() -> JobSubmitRequest:
    """Create a sample job submission request."""
    return JobSubmitRequest(
        project_id=f"test-project-{uuid.uuid4().hex[:8]}",
        scene_index=0,
        clip_index=0,
        provider_id="veo3",
        prompt="A cat walking on the beach at sunset",
        image_url=None,
        duration=4,
        aspect_ratio="16:9",
        api_key="test-api-key-123",
    )


@pytest.fixture
def sample_job_document(sample_job_request: JobSubmitRequest) -> JobDocument:
    """Create a sample job document."""
    now = datetime.now(timezone.utc)
    return JobDocument(
        id=str(uuid.uuid4()),
        project_id=sample_job_request.project_id,
        scene_index=sample_job_request.scene_index,
        clip_index=sample_job_request.clip_index,
        provider_id=sample_job_request.provider_id,
        prompt=sample_job_request.prompt,
        image_url=sample_job_request.image_url,
        duration=sample_job_request.duration,
        aspect_ratio=sample_job_request.aspect_ratio,
        status=JobStatus.PENDING,
        created_at=now,
        updated_at=now,
        user_id="test-user-123",
    )


@pytest.fixture
def mock_provider():
    """Create a mock video provider."""
    provider = MagicMock()
    provider.id = "veo3"
    provider.name = "Veo 3"

    # Mock submit_job
    async def mock_submit(request, api_key):
        return VideoSubmitResult(
            job_id=f"provider-job-{uuid.uuid4().hex[:8]}",
            status="pending",
        )

    provider.submit_job = AsyncMock(side_effect=mock_submit)

    # Mock check_status - returns completed after first call
    call_count = {"value": 0}

    async def mock_check_status(job_id, api_key):
        call_count["value"] += 1
        if call_count["value"] >= 2:
            return VideoStatusResult(
                job_id=job_id,
                status="completed",
            )
        return VideoStatusResult(
            job_id=job_id,
            status="running",
        )

    provider.check_status = AsyncMock(side_effect=mock_check_status)

    # Mock download_video
    async def mock_download(job_id, api_key):
        # Return fake video bytes
        return b"fake-video-content-" + job_id.encode()

    provider.download_video = AsyncMock(side_effect=mock_download)

    # Mock constraints
    provider.get_constraints.return_value = MagicMock(
        durations=[4, 6, 8],
        polling=MagicMock(interval_ms=100, max_attempts=10),
    )

    return provider


@pytest.fixture
def mock_firestore_job_service():
    """Create a mock Firestore job queue service."""
    service = MagicMock()
    jobs_store = {}

    async def create_job(request, user_id, batch_id=None):
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        job = JobDocument(
            id=job_id,
            project_id=request.project_id,
            scene_index=request.scene_index,
            clip_index=request.clip_index,
            provider_id=request.provider_id,
            prompt=request.prompt,
            image_url=request.image_url,
            duration=request.duration,
            aspect_ratio=request.aspect_ratio,
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            batch_id=batch_id,
        )
        jobs_store[job_id] = job
        return job

    async def get_job(job_id):
        return jobs_store.get(job_id)

    async def update_job(job_id, **kwargs):
        if job_id in jobs_store:
            job = jobs_store[job_id]
            for key, value in kwargs.items():
                if hasattr(job, key):
                    setattr(job, key, value)
            job.updated_at = datetime.now(timezone.utc)

    async def update_job_status(job_id, status, **kwargs):
        if job_id in jobs_store:
            job = jobs_store[job_id]
            job.status = status
            for key, value in kwargs.items():
                if hasattr(job, key):
                    setattr(job, key, value)
            job.updated_at = datetime.now(timezone.utc)

    service.create_job = AsyncMock(side_effect=create_job)
    service.get_job = AsyncMock(side_effect=get_job)
    service.update_job = AsyncMock(side_effect=update_job)
    service.update_job_status = AsyncMock(side_effect=update_job_status)
    service.move_to_dlq = AsyncMock()
    service._jobs_store = jobs_store  # Expose for test assertions

    return service


@pytest.fixture
def mock_video_clip_service():
    """Create a mock video clip service."""
    service = MagicMock()
    service.update_clip_status = AsyncMock()
    service.update_clip_video = AsyncMock()
    return service


@pytest.fixture
def mock_s3_upload():
    """Mock S3 upload function."""

    async def mock_upload(video_bytes, filename, content_type="video/mp4"):
        return f"https://cdn.example.com/videos/{filename}"

    return AsyncMock(side_effect=mock_upload)


@pytest.fixture
def mock_settings():
    """Create mock settings."""
    settings = MagicMock()
    settings.sora_api_key = "test-sora-key"
    settings.gemini_api_key = "test-gemini-key"
    settings.videos_bucket = "test-bucket"
    settings.cloudfront_domain = "cdn.example.com"
    return settings


@pytest.fixture
def rc3_world_access_allowed(monkeypatch):
    """Phase 0 P0-4f: the RC3 story-world and Voice Bible routes check the project (``require_project_access``). Tests
    of what those routes do after the check opt in to this, by name, so the caller passes it. The check itself is tested
    in ``test_p0_4f_rc3_world_voice_access.py``, which never uses this. Records each (project, user ID) asked about."""
    from app.api.routes import rc3_voice_bible, rc3_world

    asked: list[tuple[str, str]] = []

    async def allowed(project_id, user):
        asked.append((project_id, getattr(user, "uid", None)))

    for module in (rc3_world, rc3_voice_bible):
        monkeypatch.setattr(module, "require_project_access", allowed, raising=False)
        # Phase 0 P0-4g (SR-26): the series-scoped routes check the project and its stored series in one call
        # (``require_project_and_series_access``); tested in ``test_p0_4g_access.py``, which never uses this.
        monkeypatch.setattr(module, "require_project_and_series_access", allowed)
    return asked


@pytest.fixture
def rc3_read_access_allowed(monkeypatch):
    """Phase 0 P0-4g (SR-22): the RC3 place, identity and series-asset read routes check the project. Tests of what
    those routes do after the check opt in to this, by name. The check itself is tested in ``test_p0_4g_access.py``,
    which never uses this. Records each (project, user ID) asked about."""
    from app.api.routes import rc3_identity, rc3_places, rc3_series_assets

    asked: list[tuple[str, str]] = []

    async def allowed(project_id, user):
        asked.append((project_id, getattr(user, "uid", None)))

    for module in (rc3_places, rc3_identity):
        monkeypatch.setattr(module, "require_project_access", allowed)
    monkeypatch.setattr(rc3_series_assets, "require_project_and_series_access", allowed)
    return asked


# Merge of integration/rc4-redesign with sandbox (owner decision 2026-11-24): RC3 clip dialogue takes the RC4 path
# (owner decision R1, audio V0-V6) unless ``rc3_dialogue_1030_enabled`` is on (``rc3_lipsync.rc4_audio``). Tests
# written for sandbox's #1030 path carry ``@pytest.mark.dialogue_1030``; ``@pytest.mark.rc4_audio`` still pins the
# RC4 path. ``@pytest.mark.per_shot_currency`` turns sandbox's #1027 per-shot currency on (off by default).
def pytest_configure(config):
    config.addinivalue_line("markers", "rc4_audio: run RC3 clip dialogue on the RC4 path (R1, V0-V6)")
    config.addinivalue_line("markers", "dialogue_1030: run RC3 clip dialogue on sandbox's #1030 path")
    config.addinivalue_line("markers", "per_shot_currency: turn sandbox's #1027 per-shot currency on")
    config.addinivalue_line("markers", "slow: real timeouts, sockets or concurrency (testing policy C); select with -m slow")


@pytest.fixture(autouse=True)
def _rc4_audio_path(request, monkeypatch):
    if request.node.get_closest_marker("rc4_audio"):
        from app.workers.handlers import rc3_lipsync

        monkeypatch.setattr(rc3_lipsync, "rc4_audio", lambda: True)
    elif request.node.get_closest_marker("dialogue_1030"):
        from app.workers.handlers import rc3_lipsync

        monkeypatch.setattr(rc3_lipsync, "rc4_audio", lambda: False)
    if request.node.get_closest_marker("per_shot_currency"):
        from app.config import get_settings

        monkeypatch.setattr(get_settings(), "rc3_per_shot_currency_enabled", True)


@pytest.fixture(autouse=True)
def _one_settings_object_per_process():
    """Some tests rebuild the settings with ``get_settings.cache_clear()``. App modules keep the object they got at
    import (``settings = get_settings()``), so a rebuilt object makes every later ``monkeypatch.setattr(get_settings(),
    ...)`` miss them. Put the original object back after each test."""
    try:
        from app import config
    except ImportError:  # CI's prompt-guard job installs only pytest, pydantic and jsonschema: no settings to keep
        yield
        return

    original = config.get_settings()
    yield
    if config.get_settings() is not original:
        config.get_settings.cache_clear()
        with patch.object(config, "Settings", lambda: original):
            config.get_settings()


# X-B1 (2026-11-27): the installed SDK modules must leave every test process as they came. A test that replaces an
# attribute of a real SDK module (tests/test_worker_validation_failure.py did at import, in every xdist worker) changes
# it for every later test in that process. The check reads only modules that are already imported and imports
# nothing, so where the SDKs are absent (CI's prompt-guard job) it checks nothing.
_SDK_SAME = (  # (module, attribute, reference module, reference attribute): the same object in the installed SDK
    ("google.cloud.firestore", "SERVER_TIMESTAMP", "google.cloud.firestore_v1.transforms", "SERVER_TIMESTAMP"),
    ("google.cloud.firestore", "DELETE_FIELD", "google.cloud.firestore_v1.transforms", "DELETE_FIELD"),
    ("google.cloud.firestore", "Client", "google.cloud.firestore_v1.client", "Client"),
    ("google.cloud.firestore", "AsyncClient", "google.cloud.firestore_v1.async_client", "AsyncClient"),
    ("google.cloud.firestore_v1", "SERVER_TIMESTAMP", "google.cloud.firestore_v1.transforms", "SERVER_TIMESTAMP"),
    ("google.cloud.firestore_v1", "DELETE_FIELD", "google.cloud.firestore_v1.transforms", "DELETE_FIELD"),
    ("google.cloud.firestore_v1", "DocumentReference", "google.cloud.firestore_v1.document", "DocumentReference"),
)
_SDK_HOME = (  # (module, attribute, where the installed SDK defines it: the start of its ``__module__``)
    ("botocore.exceptions", "ClientError", "botocore."),
    ("google.genai", "Client", "google.genai."),
    ("google.genai.types", "Part", "google.genai."),
    ("google.genai.types", "Content", "google.genai."),
    ("google.genai.types", "GenerateContentConfig", "google.genai."),
    ("redis.asyncio", "Redis", "redis."),
    ("redis.asyncio", "from_url", "redis."),
    ("taskiq_redis", "RedisAsyncResultBackend", "taskiq_redis."),
    ("taskiq_redis", "ListQueueBroker", "taskiq_redis."),
    ("firebase_admin", "initialize_app", "firebase_admin"),
    ("firebase_admin", "get_app", "firebase_admin"),
    ("firebase_admin.credentials", "Certificate", "firebase_admin."),
    ("firebase_admin.firestore", "client", "firebase_admin."),
    ("google.oauth2.service_account", "Credentials", "google.oauth2."),
)


# X-B1 review R-M1: the SDK modules whose distribution is installed here. At the end of the process each must still be
# the installed module, not a stand-in put into ``sys.modules`` in its place. Read from package metadata, so nothing
# is imported; empty where the SDKs are absent (CI's prompt-guard job).
_SDK_DISTRIBUTION = {
    "google.cloud.firestore": "google-cloud-firestore",
    "google.cloud.firestore_v1": "google-cloud-firestore",
    "google.cloud.firestore_v1.transforms": "google-cloud-firestore",
    "google.cloud.firestore_v1.client": "google-cloud-firestore",
    "google.cloud.firestore_v1.async_client": "google-cloud-firestore",
    "google.cloud.firestore_v1.document": "google-cloud-firestore",
    "botocore.exceptions": "botocore",
    "google.genai": "google-genai",
    "google.genai.types": "google-genai",
    "redis.asyncio": "redis",
    "taskiq_redis": "taskiq-redis",
    "firebase_admin": "firebase-admin",
    "firebase_admin.credentials": "firebase-admin",
    "firebase_admin.firestore": "firebase-admin",
    "google.oauth2.service_account": "google-auth",
}


def _distribution_installed(name: str) -> bool:
    try:
        importlib.metadata.distribution(name)
    except importlib.metadata.PackageNotFoundError:
        return False
    return True


_INSTALLED_SDK_MODULES = tuple(sorted(m for m, dist in _SDK_DISTRIBUTION.items() if _distribution_installed(dist)))


def _installed(name: str):
    """The module ``name`` if it is imported and real (loaded from a file); None for a stub or when it is absent."""
    mod = sys.modules.get(name)
    return mod if getattr(mod, "__file__", None) else None


def _sdk_changes() -> list[str]:
    changes = []
    for name in _INSTALLED_SDK_MODULES:
        mod = sys.modules.get(name)
        if mod is not None and not getattr(mod, "__file__", None):
            changes.append(f"{name} in sys.modules is a stand-in, not the installed module")
    for name, attr, ref_name, ref_attr in _SDK_SAME:
        mod, ref = _installed(name), _installed(ref_name)
        if mod is not None and ref is not None and hasattr(ref, ref_attr):
            if getattr(mod, attr, None) is not getattr(ref, ref_attr):
                changes.append(f"{name}.{attr} is no longer {ref_name}.{ref_attr}")
    for name, attr, home in _SDK_HOME:
        mod = _installed(name)
        if mod is not None and hasattr(mod, attr):
            where = getattr(getattr(mod, attr), "__module__", None)
            if not (isinstance(where, str) and where.startswith(home)):
                changes.append(f"{name}.{attr} now comes from {where!r}, not the installed SDK")
    return changes


@pytest.fixture(scope="session", autouse=True)
def _installed_sdks_left_untouched():
    """Tripwire (X-B1): at the end of each test process, the installed SDK modules still hold their own objects."""
    yield
    changes = _sdk_changes()
    assert not changes, "Installed SDK modules were changed during this test process: " + "; ".join(changes)


# X-B1 (2026-11-28): no test reaches the network. A name lookup or a connection to anything but this machine is
# refused (the code under test sees an ordinary network error) and the test that tried fails; one that only a
# background task tried fails the process at its end. Loopback stays open for the Firestore emulator.
# Not covered: libraries with their own C networking, such as gRPC (a real Firestore client).
_NETWORK_ATTEMPTS: list[tuple[str, str]] = []


def _loopback(host: object) -> bool:
    if isinstance(host, bytes):
        host = host.decode(errors="replace")
    host = str(host)
    return host in ("localhost", "::1", "0.0.0.0", "::", "") or host.startswith(("127.", "::ffff:127."))


def _refuse(kind: str, target: object) -> None:
    _NETWORK_ATTEMPTS.append((os.environ.get("PYTEST_CURRENT_TEST", "(between tests)"), f"{kind} {target!r}"))
    raise OSError(f"network access is blocked in tests: {kind} {target!r}")


@pytest.fixture(scope="session", autouse=True)
def _no_network_outside_localhost():
    """X-B1 network guard: lookups and connections outside this machine are refused for the whole test process."""
    real_connect, real_connect_ex, real_getaddrinfo = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo

    def connect(self, address):
        if isinstance(address, tuple) and not _loopback(address[0]):
            _refuse("connect", address)
        return real_connect(self, address)

    def connect_ex(self, address):
        if isinstance(address, tuple) and not _loopback(address[0]):
            _refuse("connect", address)
        return real_connect_ex(self, address)

    def getaddrinfo(host, *args, **kwargs):
        if host is not None and not _loopback(host):
            _refuse("lookup", host)
        return real_getaddrinfo(host, *args, **kwargs)

    guard = pytest.MonkeyPatch()
    guard.setattr(socket.socket, "connect", connect)
    guard.setattr(socket.socket, "connect_ex", connect_ex)
    guard.setattr(socket, "getaddrinfo", getaddrinfo)
    yield
    guard.undo()
    assert not _NETWORK_ATTEMPTS, "Tests tried to reach the network: " + "; ".join(
        f"{test}: {what}" for test, what in _NETWORK_ATTEMPTS
    )


@pytest.fixture(autouse=True)
def _this_test_stays_offline():
    """X-B1: a test that tried to reach the network fails, even when the code under test swallowed the error."""
    before = len(_NETWORK_ATTEMPTS)
    yield
    tried = [what for _, what in _NETWORK_ATTEMPTS[before:]]
    assert not tried, "This test tried to reach the network: " + "; ".join(tried)


@pytest.fixture(autouse=True)
def _no_daily_voice_check():
    """X-B1: the daily ElevenLabs voice check (``rc3_lipsync.maybe_check_voices``) would start in the background on the
    first dialogue job of each test process, with that test's stand-in key. Today is marked as checked, so it never
    starts. The test of the check itself sets its own day. Set and restored by hand, not with ``monkeypatch``: asking
    for ``monkeypatch`` here would change when it is torn down relative to ``_one_settings_object_per_process``."""
    lipsync = sys.modules.get("app.workers.handlers.rc3_lipsync")
    if lipsync is None:
        yield
        return
    before, used = lipsync._voice_check_day, lipsync.maybe_check_used_voice
    lipsync._voice_check_day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    # The check of each voice a line uses is the same kind of background call; its own test calls the real function.
    lipsync.maybe_check_used_voice = lambda *args, **kwargs: False
    yield
    lipsync._voice_check_day, lipsync.maybe_check_used_voice = before, used


_RC3_JOB_ROUTE_MODULES = (
    "rc3_script_jobs",
    "rc3_direction_jobs",
    "rc3_storyboard_jobs",
    "rc3_frame_jobs",
    "rc3_video_request_jobs",
    "rc3_clip_jobs",
    "rc3_cut_jobs",
    "rc3_music_jobs",
    "rc3_semantic_review_jobs",
)


@pytest.fixture
def rc3_project_access_allowed(monkeypatch):
    """Phase 0 P0-4e: the RC3 job routes and tasks check the project (``require_project_access``; the task's
    ``rc3_job_access.may_run``). Tests of what those routes and tasks do after the check opt in to this, by name, so the
    caller passes it. The check itself is tested in ``test_p0_4e_rc3_job_access.py``, which never uses this. Records
    each (project, user ID) the routes asked about."""
    import importlib

    asked: list[tuple[str, str]] = []

    async def allowed(project_id, user):
        asked.append((project_id, getattr(user, "uid", None)))

    async def series_allowed(project_id, user):
        return None

    for name in _RC3_JOB_ROUTE_MODULES:
        monkeypatch.setattr(importlib.import_module(f"app.api.routes.{name}"), "require_project_access", allowed)
        # Phase 0 P0C-SW-2: the job submit routes check the project's series too; tested in
        # ``test_p0c_sw2_job_series.py``, which never uses this.
        monkeypatch.setattr(importlib.import_module(f"app.api.routes.{name}"), "require_series_of_project_access",
                            series_allowed)

    async def may_run(job_id):
        return True

    from app.workers import rc3_job_access

    monkeypatch.setattr(rc3_job_access, "may_run", may_run)
    return asked
