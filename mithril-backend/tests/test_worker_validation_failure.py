"""Integration tests: handlers must write terminal failed state on validation failure
and must NOT write project-level Firestore/S3 data.

Uses pytest-asyncio and unittest.mock. No network, no Firestore, no Gemini calls.

Strategy: We stub sys.modules for every transitive dependency that requires
unavailable C extensions or cloud SDKs (boto3, redis, google-cloud-firestore, etc.),
then import the specific handler module under test directly. The stubs must be
established BEFORE the module is first imported.
"""

import importlib
import sys
import types
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.job import JobDocument, JobStatus, JobType


# ---------------------------------------------------------------------------
# Module stub infrastructure
# ---------------------------------------------------------------------------

def _make_module(name: str) -> types.ModuleType:
    mod = types.ModuleType(name)
    mod.__package__ = name
    mod.__path__ = []  # makes Python treat it as a package
    return mod


# Modules this file made itself. Only these may be given attributes: a real, installed SDK module is shared by every
# later test in the process, so it is never replaced and never changed (X-B1, 2026-11-27).
_CREATED: set[str] = set()


def _register(name: str) -> types.ModuleType:
    """Make ``name`` importable: the installed module if there is one, otherwise a stub (and stub parents)."""
    parts = name.split(".")
    path = ""
    mod = None
    for part in parts:
        full = f"{path}.{part}" if path else part
        mod = sys.modules.get(full)
        if mod is None:
            try:
                mod = importlib.import_module(full)
            except ImportError:
                mod = None
        if mod is None:
            mod = _make_module(full)
            sys.modules[full] = mod
            _CREATED.add(full)
            if path in _CREATED:
                setattr(sys.modules[path], part, mod)
        path = full
    return mod


def _stub_attr(name: str, attr: str, value: object) -> None:
    """Give a stub module made by ``_register`` the attribute the handlers need; a real module keeps its own."""
    if name in _CREATED:
        setattr(sys.modules[name], attr, value)


def _stub_all_heavy_deps() -> None:
    """
    Pre-stub every transitive dependency that the handler modules need but that
    is not installed in this dev environment. Must be called before the first
    import of any handler module.
    """
    heavy = [
        # Cloud / storage SDKs
        "boto3", "botocore", "botocore.exceptions",
        "firebase_admin", "firebase_admin.credentials", "firebase_admin.firestore",
        # Redis
        "redis", "redis.asyncio",
        # Taskiq
        "taskiq", "taskiq.brokers", "taskiq_redis",
        # Google AI / cloud
        "google", "google.cloud", "google.cloud.firestore",
        "google.cloud.firestore_v1",
        "google.auth", "google.oauth2", "google.oauth2.service_account",
        "google.genai", "google.genai.types",
        # Misc provider SDKs
        "openai", "anthropic",
        "httpx",
        "pixai_api", "wavespeed",
    ]
    for name in heavy:
        _register(name)

    # botocore.exceptions needs ClientError
    _stub_attr("botocore.exceptions", "ClientError", type("ClientError", (Exception,), {}))

    # redis.asyncio needs a Redis class
    _stub_attr("redis.asyncio", "Redis", MagicMock)
    _stub_attr("redis.asyncio", "from_url", MagicMock(return_value=MagicMock()))

    # taskiq_redis needs broker classes
    _stub_attr("taskiq_redis", "RedisAsyncResultBackend", MagicMock)
    _stub_attr("taskiq_redis", "ListQueueBroker", MagicMock)

    # google.cloud.firestore needs Client, AsyncClient, DELETE_FIELD, SERVER_TIMESTAMP
    _stub_attr("google.cloud.firestore", "Client", MagicMock)
    _stub_attr("google.cloud.firestore", "AsyncClient", MagicMock)
    _stub_attr("google.cloud.firestore", "DELETE_FIELD", object())
    _stub_attr("google.cloud.firestore", "SERVER_TIMESTAMP", object())

    # google.cloud.firestore_v1 needs DocumentReference, SERVER_TIMESTAMP
    _stub_attr("google.cloud.firestore_v1", "DocumentReference", type("DocumentReference", (), {}))
    _stub_attr("google.cloud.firestore_v1", "SERVER_TIMESTAMP", object())
    _stub_attr("google.cloud.firestore_v1", "DELETE_FIELD", object())

    # google.oauth2.service_account needs Credentials
    _stub_attr(
        "google.oauth2.service_account",
        "Credentials",
        type("Credentials", (), {"from_service_account_info": classmethod(lambda cls, *a, **kw: cls())}),
    )

    # firebase_admin
    _stub_attr("firebase_admin", "initialize_app", MagicMock())
    _stub_attr("firebase_admin", "get_app", MagicMock(side_effect=ValueError("no app")))
    _stub_attr("firebase_admin.credentials", "Certificate", type("Certificate", (), {}))
    _stub_attr("firebase_admin.firestore", "client", MagicMock())

    # google.genai
    _stub_attr("google.genai", "Client", MagicMock)

    # google.genai.types
    _stub_attr("google.genai.types", "Part", MagicMock)
    _stub_attr("google.genai.types", "Content", MagicMock)
    _stub_attr("google.genai.types", "GenerateContentConfig", MagicMock)


# Call once at module load so it applies before any handler import
_stub_all_heavy_deps()

# Now we can safely import the handlers
import app.workers.handlers.storyboard_generation as _sg  # noqa: E402
import app.workers.handlers.story_splitter_generation as _ss  # noqa: E402
import app.workers.handlers.image_generation as _ig  # noqa: E402
import app.workers.handlers.id_converter_generation as _ic  # noqa: E402


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now():
    return datetime.now(timezone.utc)


def _make_job(**kwargs) -> JobDocument:
    """Build a minimal JobDocument suitable for handler tests."""
    defaults = dict(
        id=str(uuid.uuid4()),
        project_id="proj-test",
        scene_index=0,
        clip_index=0,
        provider_id="gemini",
        prompt="test prompt",
        aspect_ratio="16:9",
        status=JobStatus.PENDING,
        created_at=_now(),
        updated_at=_now(),
        user_id="user-test",
        max_retries=3,
        retry_count=0,
    )
    defaults.update(kwargs)
    return JobDocument(**defaults)


def _make_job_queue_service(job: JobDocument) -> MagicMock:
    """Build a mock JobQueueService that returns the given job from get_job."""
    svc = MagicMock()
    svc.get_job = AsyncMock(return_value=job)
    svc.get_character_ref_format = AsyncMock(return_value=None)
    svc.update_job = AsyncMock()
    svc.update_job_status = AsyncMock()
    svc.move_to_dlq = AsyncMock()
    return svc


# ---------------------------------------------------------------------------
# TestStoryboardValidationFailure
# ---------------------------------------------------------------------------

class TestStoryboardValidationFailure:
    """Storyboard handler rejects empty scenes from Gemini and writes terminal failed."""

    @pytest.mark.asyncio
    async def test_empty_scenes_triggers_terminal_failure(self):
        job = _make_job(
            type=JobType.STORYBOARD,
            source_text="Some story text",
            clip_count=5,
        )
        mock_svc = _make_job_queue_service(job)
        bad_result = {"scenes": []}
        mock_usage = MagicMock(prompt_token_count=0, candidates_token_count=0)

        # Monkey-patch module-level names
        orig = {
            "get_job_queue_service": _sg.get_job_queue_service,
            "_generate_storyboard_with_gemini": _sg._generate_storyboard_with_gemini,
            "_save_storyboard": _sg._save_storyboard,
            "settings": _sg.settings,
        }
        _sg.get_job_queue_service = lambda: mock_svc
        _sg._generate_storyboard_with_gemini = AsyncMock(return_value=(bad_result, mock_usage))
        mock_save = AsyncMock()
        _sg._save_storyboard = mock_save
        _sg.settings = MagicMock(gemini_api_key="test-key")

        try:
            result = await _sg.process_storyboard(job.id, custom_api_key="test-key")
        finally:
            for k, v in orig.items():
                setattr(_sg, k, v)

        assert result["status"] == "failed"
        assert result["error_code"] == "validation_error"
        assert result["retryable"] is False

        mock_svc.update_job_status.assert_called_with(
            job.id,
            JobStatus.FAILED,
            error_code="validation_error",
            error_message="scenes is missing or empty",
            error_retryable=False,
            validation_stage="storyboard",
        )
        mock_save.assert_not_called()

    @pytest.mark.asyncio
    async def test_not_dict_result_triggers_terminal_failure(self):
        job = _make_job(
            type=JobType.STORYBOARD,
            source_text="Some story",
            clip_count=3,
        )
        mock_svc = _make_job_queue_service(job)
        mock_usage = MagicMock(prompt_token_count=0, candidates_token_count=0)

        orig = {
            "get_job_queue_service": _sg.get_job_queue_service,
            "_generate_storyboard_with_gemini": _sg._generate_storyboard_with_gemini,
            "_save_storyboard": _sg._save_storyboard,
            "settings": _sg.settings,
        }
        _sg.get_job_queue_service = lambda: mock_svc
        _sg._generate_storyboard_with_gemini = AsyncMock(return_value=([], mock_usage))
        mock_save = AsyncMock()
        _sg._save_storyboard = mock_save
        _sg.settings = MagicMock(gemini_api_key="test-key")

        try:
            result = await _sg.process_storyboard(job.id, custom_api_key="test-key")
        finally:
            for k, v in orig.items():
                setattr(_sg, k, v)

        assert result["status"] == "failed"
        assert result["error_code"] == "validation_error"
        mock_save.assert_not_called()


# ---------------------------------------------------------------------------
# TestStorySplitterValidationFailure
# ---------------------------------------------------------------------------

class TestStorySplitterValidationFailure:
    """Story splitter handler rejects empty parts from Gemini and writes terminal failed."""

    @pytest.mark.asyncio
    async def test_empty_parts_triggers_terminal_failure(self):
        job = _make_job(
            type=JobType.STORY_SPLITTER,
            story_text="Long text here",
            num_parts=8,
        )
        mock_svc = _make_job_queue_service(job)
        mock_usage = MagicMock(prompt_token_count=0, candidates_token_count=0)

        mock_s3 = MagicMock()
        mock_s3.get_story_splitter_result_key = MagicMock(return_value="key/path")
        mock_s3.upload_json_object = AsyncMock()

        orig = {
            "get_job_queue_service": _ss.get_job_queue_service,
            "_split_story_with_gemini": _ss._split_story_with_gemini,
            "_save_story_splits": _ss._save_story_splits,
            "s3_service": _ss.s3_service,
            "settings": _ss.settings,
        }
        _ss.get_job_queue_service = lambda: mock_svc
        # Returns (parts, selection, usage); empty parts trips validation before
        # selection is read, so a bare stub suffices for the selection slot.
        _ss._split_story_with_gemini = AsyncMock(return_value=([], MagicMock(), mock_usage))
        mock_save = AsyncMock()
        _ss._save_story_splits = mock_save
        _ss.s3_service = mock_s3
        # episode_auto_split_enabled must be an explicit False: a bare MagicMock
        # attribute is truthy, which would route this job into Gate 2 episode mode
        # (#679) instead of the classic split this test stubs.
        _ss.settings = MagicMock(gemini_api_key="test-key", episode_auto_split_enabled=False)

        try:
            result = await _ss.process_story_splitter(job.id, custom_api_key="test-key")
        finally:
            for k, v in orig.items():
                setattr(_ss, k, v)

        assert result["status"] == "failed"
        assert result["error_code"] == "validation_error"
        assert result["retryable"] is False

        mock_svc.update_job_status.assert_called_with(
            job.id,
            JobStatus.FAILED,
            error_code="validation_error",
            error_message="parts is empty or not a list",
            error_retryable=False,
            validation_stage="storySplitter",
        )
        mock_save.assert_not_called()
        mock_s3.upload_json_object.assert_not_called()


# ---------------------------------------------------------------------------
# TestImageValidationFailure
# ---------------------------------------------------------------------------

class TestImageValidationFailure:
    """Image handler rejects empty bytes from provider and writes terminal failed."""

    @pytest.mark.asyncio
    async def test_empty_image_bytes_triggers_terminal_failure(self):
        job = _make_job(
            type=JobType.IMAGE,
            frame_id="frame-1",
            reference_urls=[],
        )
        mock_svc = _make_job_queue_service(job)
        mock_frame_svc = MagicMock()
        mock_frame_svc.update_frame_status = AsyncMock()

        mock_provider = MagicMock()
        mock_provider.generate_image = AsyncMock(return_value=b"")
        mock_provider.validate_request = MagicMock(return_value=None)

        mock_upload = AsyncMock(return_value="https://cdn.example.com/img.png")

        orig = {
            "get_job_queue_service": _ig.get_job_queue_service,
            "get_image_frame_service": _ig.get_image_frame_service,
            "gemini_image_provider": _ig.gemini_image_provider,
            "upload_image": _ig.upload_image,
            "download_image": _ig.download_image,
            "settings": _ig.settings,
        }
        _ig.get_job_queue_service = lambda: mock_svc
        _ig.get_image_frame_service = lambda: mock_frame_svc
        _ig.gemini_image_provider = mock_provider
        _ig.upload_image = mock_upload
        _ig.download_image = AsyncMock(return_value=b"ref")
        _ig.settings = MagicMock(gemini_api_key="test-key")

        try:
            result = await _ig.process_image_generation(job.id, custom_api_key="test-key")
        finally:
            for k, v in orig.items():
                setattr(_ig, k, v)

        assert result["status"] == "failed"
        mock_upload.assert_not_called()

        status_calls = mock_svc.update_job_status.call_args_list
        terminal_call = next(
            (c for c in status_calls
             if len(c.args) >= 2 and c.args[1] == JobStatus.FAILED
             and c.kwargs.get("error_retryable") is False),
            None,
        )
        assert terminal_call is not None, f"No terminal FAILED call found in: {status_calls}"
        assert terminal_call.kwargs.get("error_code") == "validation_error"
        assert terminal_call.kwargs.get("validation_stage") == "image"


# ---------------------------------------------------------------------------
# TestIdConverterGlossaryValidationFailure
# ---------------------------------------------------------------------------

class TestIdConverterGlossaryValidationFailure:
    """Glossary handler rejects bad entity data from Gemini and writes terminal failed."""

    @pytest.mark.asyncio
    async def test_invalid_entity_name_triggers_terminal_failure(self, monkeypatch):
        # #1122: the glossary job reads its project before the model call.
        projects = SimpleNamespace(get_project=AsyncMock(return_value={}))
        monkeypatch.setattr("app.services.firestore.get_rc3_run_service", lambda: projects)
        job = _make_job(
            type=JobType.ID_CONVERTER_GLOSSARY,
            original_text="Some webnovel text",
        )
        mock_svc = _make_job_queue_service(job)
        mock_id_conv_svc = MagicMock()
        mock_id_conv_svc.update_glossary = AsyncMock()

        bad_entities = [
            {
                "name": "",  # Empty name — fails validation
                "type": "CHARACTER",
                "role": "main",
                "variants": [{"id": "x", "description": "y"}],
            }
        ]
        mock_usage = MagicMock(prompt_token_count=0, candidates_token_count=0)

        orig = {
            "get_job_queue_service": _ic.get_job_queue_service,
            "get_id_converter_service": _ic.get_id_converter_service,
            "_analyze_glossary_with_gemini": _ic._analyze_glossary_with_gemini,
            "settings": _ic.settings,
        }
        _ic.get_job_queue_service = lambda: mock_svc
        _ic.get_id_converter_service = lambda: mock_id_conv_svc
        _ic._analyze_glossary_with_gemini = AsyncMock(return_value=(bad_entities, mock_usage))
        _ic.settings = MagicMock(gemini_api_key="test-key")

        try:
            result = await _ic.process_glossary_analysis(job.id, custom_api_key="test-key")
        finally:
            for k, v in orig.items():
                setattr(_ic, k, v)

        assert result["status"] == "failed"
        mock_id_conv_svc.update_glossary.assert_not_called()

        status_calls = mock_svc.update_job_status.call_args_list
        terminal_call = next(
            (c for c in status_calls
             if len(c.args) >= 2 and c.args[1] == JobStatus.FAILED
             and c.kwargs.get("error_retryable") is False),
            None,
        )
        assert terminal_call is not None, f"No terminal FAILED call found in: {status_calls}"
        assert terminal_call.kwargs.get("error_code") == "validation_error"
        assert terminal_call.kwargs.get("validation_stage") == "idConverter.glossary"
