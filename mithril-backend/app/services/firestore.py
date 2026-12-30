"""Firestore service for job queue operations."""

import asyncio
import base64
import copy
import difflib
import hashlib
import functools
import json
import logging
import math
import random
import re
import uuid
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

from google.api_core.exceptions import AlreadyExists
from google.cloud import firestore
from google.cloud.firestore_v1 import DocumentReference
from google.oauth2 import service_account

from app.config import get_settings
from app.core import (
    rc3_auto_start,
    rc3_place_plan,
    rc3_semantic_review,
    rc3_world_model,
    story_entities,
    story_position,
    story_state,
)
from app.core.character_registry import apply_registry
from app.core.clip_provenance import GENERATION_PROVENANCE_KEYS
from app.core.judge_rollup import rollup_judge_verdicts
from app.core.qa_rollup import rollup_qa_reports
from app.core.series_link import match_checked_series
from app.models.job import (
    AudioEmbedJobSubmitRequest,
    AudioExportJobSubmitRequest,
    BgJobSubmitRequest,
    CharacterLabelingJobSubmitRequest,
    CharacterRefFormat,
    IdConverterBatchJobSubmitRequest,
    IdConverterGlossaryJobSubmitRequest,
    ImageJobSubmitRequest,
    JobDocument,
    JobStatus,
    JobSubmitRequest,
    JobType,
    PanelColorizerJobSubmitRequest,
    PanelJobSubmitRequest,
    PanelSplitterJobSubmitRequest,
    PropDesignSheetJobSubmitRequest,
    StoryboardJobSubmitRequest,
    StorySplitterJobSubmitRequest,
    I2VStoryboardJobSubmitRequest,
    StoryboardEditorJobSubmitRequest,
    StyleConverterJobSubmitRequest,
    KreaStyleConverterJobSubmitRequest,
    ModelsLabStyleConverterJobSubmitRequest,
    Rc3DirectionJobSubmitRequest,
    Rc3FrameJobSubmitRequest,
    Rc3ClipJobSubmitRequest,
    Rc3CutJobSubmitRequest,
    Rc3FinishedVideoJobSubmitRequest,
    Rc3MusicJobSubmitRequest,
    Rc3ScriptJobSubmitRequest,
    Rc3StoryboardJobSubmitRequest,
    Rc3VideoRequestJobSubmitRequest,
    StoryAdaptationJobSubmitRequest,
    DirectionAnalysisJobSubmitRequest,
    GpuEvalJobSubmitRequest,
    ErrorCode,
    WebtoonBubbleDetectRequest,
    WebtoonPanelRequest,
    VideoAssembleJobSubmitRequest,
    VideoRestyleJobSubmitRequest,
    VideoSplitterJobSubmitRequest,
    rc3_original_problem,
)
from app.prompts.storyboard import STORYBOARD_PROMPT_ENGINE_VERSION
from app.services.datasets.direction_type import genre_lookup_keys
from app.services.s3 import get_story_splitter_input_key, upload_text_object
from app.observability import current_correlation_id, current_job_context
from app.services import health_metrics

logger = logging.getLogger(__name__)
settings = get_settings()


def _with_profile(data: dict) -> dict:
    """Stamp the RC3 quality profile on a new run or stage doc (audit P0.6), unless it has one. R0.1 (decision D8):
    the whole effective configuration too (``envConfig``: every rc3 switch with its source), unless it has one."""
    from app.core import rc3_env_config
    from app.core.rc3_profiles import profile_record

    if data.get("qualityProfile"):
        return data
    out = {**data, "qualityProfile": profile_record(get_settings())}
    if out.get("envConfig"):
        return out
    try:
        return {**out, "envConfig": rc3_env_config.record(get_settings())}
    except Exception:  # noqa: BLE001 - a record never stops a stage from being created
        logger.warning("[RC3] could not record the effective configuration", exc_info=True)
        return out


# Projection for `aggregate_qa_reports` — exactly the fields
# `app.core.qa_rollup.rollup_qa_reports` reads. Job docs also carry prompts,
# results and full storyboard/adaptation payloads that the rollup discards, and
# on a 5000-doc scan those dwarf everything here. Note Firestore cannot project
# into array elements, so `qa_report` is taken whole rather than
# `qa_report.items` / `qa_report.repaired` — that would only drop the scalar
# `overall_pass` while making the projection silently truncate if a rule ever
# reads another `qa_report` field. Keep in sync with `rollup_qa_reports`.
_QA_ROLLUP_FIELDS = (
    "status",
    "type",
    "completed_at",
    "created_at",
    "qa_report",
)

# Projection for `aggregate_judge_reports`. The parent job doc contributes only
# `type` (stamped onto each verdict) — verdicts and human decisions come from
# subcollections, and the window filter runs on the verdict's `evaluated_at`,
# not the job. `created_at` is here solely because `order_by` requires it.
# `doc.reference` is unaffected by projection, so the subcollection walk works.
_JUDGE_ROLLUP_FIELDS = ("type", "created_at")

# Max jobs whose subcollections are read concurrently in `aggregate_judge_reports`
# (each holds 2 queries: `eval_scores` + `human_review`). Unbounded gather over a
# 5000-job scan would fan out 10k simultaneous Firestore queries and risk
# resource-exhausted errors.
_JUDGE_ROLLUP_CONCURRENCY = 32

# Firestore client (lazily initialized)
_db: firestore.AsyncClient | None = None


def _parse_service_account(value: str) -> dict:
    """
    Parse service account JSON from env var.

    Supports:
    - Raw JSON string: {"type":"service_account",...}
    - Base64 encoded JSON
    """
    value = value.strip()

    # Try raw JSON first (starts with '{')
    if value.startswith("{"):
        return json.loads(value)

    # Try base64 decode
    try:
        decoded = base64.b64decode(value).decode("utf-8")
        return json.loads(decoded)
    except Exception:
        pass

    raise ValueError("Invalid service account format")


def get_db() -> firestore.AsyncClient:
    """Get or create Firestore async client."""
    global _db
    if _db is None:
        if settings.firebase_service_account_json:
            # Use service account credentials
            service_account_info = _parse_service_account(
                settings.firebase_service_account_json
            )
            credentials = service_account.Credentials.from_service_account_info(
                service_account_info
            )
            _db = firestore.AsyncClient(
                project=settings.firebase_project_id,
                credentials=credentials,
            )
            logger.info("Firestore client initialized with service account")
        else:
            # Fall back to default credentials (for local dev with gcloud auth)
            _db = firestore.AsyncClient(project=settings.firebase_project_id)
            logger.warning("Firestore client initialized with default credentials")
    return _db


async def _applied_source_revision(project_id: str) -> str | None:
    """Audit RC3-03: the applied story's ``idConverter/data.sourceRevision``; None when absent or unreadable."""
    try:
        doc = await get_id_converter_service().get_data(project_id) or {}
    except Exception:
        logger.warning(f"Could not read the applied story revision of {project_id}", exc_info=True)
        return None
    value = doc.get("sourceRevision")
    return value if isinstance(value, str) and value else None


#: Audit N3: the applied story's steps while it is being prepared (Story setup sets ``upload`` at Apply; the worker then
#: ``analysis`` and ``processing``, and ``completed`` at the end).
_PREPARING_STEPS = frozenset({"upload", "analysis", "processing"})


async def _story_being_prepared(project_id: str) -> bool:
    """Audit N3: whether the applied story (``idConverter/data``) is being prepared now. False when there is none or it
    cannot be read."""
    try:
        doc = await get_id_converter_service().get_data(project_id) or {}
    except Exception:
        logger.warning(f"Could not read whether the story of {project_id} is being prepared", exc_info=True)
        return False
    return doc.get("currentStep") in _PREPARING_STEPS


async def _rc3_split_texts(project_id: str) -> list[str]:
    """The current story parts' texts (inline, or the splitter's S3 result); ``[]`` when there is no split."""
    splits = await get_story_splits_service().get_story_splits(project_id) or {}
    parts = splits.get("parts") or []
    if not parts and splits.get("resultKey"):
        from app.services.s3 import download_json_object

        loaded = await download_json_object(splits["resultKey"])
        parts = loaded if isinstance(loaded, list) else (loaded or {}).get("parts") or []
    return [p["text"] for p in parts if isinstance(p, dict) and isinstance(p.get("text"), str)]


async def _rc3_chapter_text(project_id: str) -> str | None:
    """The project's chapter text (``projects/{id}/chapter/data.content``): the Script page's source when the splitter
    is skipped. None when there is none."""
    snapshot = await get_db().collection("projects").document(project_id).collection("chapter").document("data").get()
    content = (snapshot.to_dict() or {}).get("content") if snapshot.exists else None
    return content if isinstance(content, str) and content else None


async def _rc3_current_source_digests(project_id: str, part_index: int | None) -> tuple[bool, set[str]]:
    """Audit F4: ``(known, digests)`` of the texts a Script page may send now: the current part at ``part_index`` and
    the chapter. ``known`` is False when neither can be read, and the submit then goes ahead as before."""
    from app.core import rc3_source_version as sv

    known, digests = False, set()
    try:
        texts = await _rc3_split_texts(project_id)
        if texts:
            known = True
            index = part_index or 0
            if 0 <= index < len(texts):
                digests.update(sv.part_digests([texts[index]]))
    except Exception:
        logger.warning(f"RC3 submit: could not read the story parts of project {project_id}", exc_info=True)
    try:
        chapter = await _rc3_chapter_text(project_id)
        if chapter is not None:
            known = True
            digests.update(sv.part_digests([chapter]))
    except Exception:
        logger.warning(f"RC3 submit: could not read the chapter of project {project_id}", exc_info=True)
    return known, digests


async def _script_source_match(project_id: str, run: dict) -> tuple[str, str]:
    """Audit RC3-03: ``rc3_source_version.source_match`` of ``run`` against the applied story and its current parts
    (inline, or the splitter's S3 result); ``unknown`` when they cannot be read."""
    from app.core import rc3_source_version as sv

    try:
        story = await get_id_converter_service().get_data(project_id) or {}
        texts = await _rc3_split_texts(project_id)
        return sv.source_match(
            run,
            current_revision=story.get("sourceRevision") or None,
            digests=sv.part_digests(texts) or None,
            applied_at=story.get("sourceAppliedAt"),
            # Audit F5: the glossary in use now, against the one the run recorded.
            current_glossary_digest=sv.glossary_digest(story.get("glossary")),
        )
    except Exception:
        logger.warning(f"Could not check which story RC3 run {run.get('jobId')} came from", exc_info=True)
        return sv.UNKNOWN, "unreadable"


def hash_api_key(api_key: str | None) -> str | None:
    """Hash API key for audit purposes (never store plaintext)."""
    if not api_key:
        return None
    return hashlib.sha256(api_key.encode()).hexdigest()[:16]


def normalize_genre(genre: str | None) -> str:
    """Canonicalize a genre string for use as a production_templates document id.

    Lower-cases, trims, and collapses internal whitespace so model-produced variants
    ("Epic Fantasy", "epic  fantasy", " epic fantasy ") resolve to one template.
    Must be applied identically on both write (seeding/building) and read (lookup).
    """
    return " ".join((genre or "").split()).lower()


class Rc3ScriptRefused(Exception):
    """Audit RC3-03: an RC3 script job that must not start. ``reason`` ``source_changed``: the page read its text from
    a story that is no longer the applied one (a stale tab); ``source_preparing`` (audit N3): a new story is being
    prepared, so the text cannot be checked yet. The route maps it to 409 with ``str(self)`` and the reason in the
    ``X-Rc3-Refusal`` header."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


class Rc3DirectionRefused(Exception):
    """Raised when an RC3 direction job cannot start (#981).

    ``reason`` is ``run_not_found`` or ``script_not_approved``; the route maps it to
    404 / 409. An auto-start (#1023) adds ``already_started`` / ``already_exists`` (409), which
    carry the existing ``job_id``. An auto-start also refuses with ``sheets_missing`` (#1025)
    while script characters or places have no sheet; ``missing`` then carries those lists.
    """

    def __init__(
        self,
        reason: str,
        message: str,
        job_id: str | None = None,
        missing: dict[str, list[str]] | None = None,
    ):
        self.reason = reason
        self.job_id = job_id
        self.missing = missing
        super().__init__(message)


class Rc3ReviewRefused(Exception):
    """Raised when the PD can't continue an RC3 document the model marked for review.

    ``reason`` is ``not_found`` (route: 404), or one of ``rc3_review.refusal``'s codes:
    ``not_in_review``, ``no_result``, ``has_check_errors`` (route: 409).
    """

    def __init__(self, reason: str, message: str):
        self.reason = reason
        super().__init__(message)


class Rc3SemanticReviewRefused(Exception):
    """Raised when a meaning review cannot start (#1059 D8).

    ``reason`` is one of ``rc3_semantic_review.start_refusal``'s codes: ``run_not_found`` (route: 404),
    ``run_not_ready``, ``script_changed`` or ``review_running`` (409).
    """

    def __init__(self, reason: str, message: str):
        self.reason = reason
        super().__init__(message)


class Rc3StoryboardRefused(Exception):
    """Raised when an RC3 storyboard or frame job cannot start (#982).

    ``reason`` is ``run_not_found``, ``direction_not_found``, ``storyboard_not_found`` or
    ``shot_not_found`` (route: 404), or ``direction_not_approved``, ``storyboard_not_ready``
    or ``frame_drawing`` (route: 409). Video jobs (#983) add ``storyboard_not_approved``,
    ``budget_unset``, ``plan_not_found`` (404) and ``plan_not_ready``, ``clip_generating``,
    ``frame_text_changed`` (#1026)
    (409). #1027 adds ``shot_input_changed`` (409): a storyboard run while a shot shows a beat
    note (S3), a frame draw while the frame shows a direction note (S5), and a clip render while
    its prompt shows a direction or script note (S7). ``shot_not_found`` also covers a shot outside the plan. All four creators also
    refuse ``script_changed`` (route: 409) when the direction was made from a script that a
    PD edit has since replaced (#995). The frame, video-request and clip creators refuse
    ``direction_changed`` (409) when the storyboard pins an older direction digest (#996). All four also refuse
    ``sheets_changed`` (409) when a sheet the direction pinned was redrawn or re-described (#1000).
    Frame restore (#1019) adds ``frame_busy`` and ``frame_changed`` (409). An auto-start
    (#1023) adds ``already_started`` / ``already_exists`` (409), which carry the existing
    ``job_id``.
    """

    def __init__(self, reason: str, message: str, job_id: str | None = None,
                 not_ready: list[dict[str, Any]] | None = None, review: list[dict[str, Any]] | None = None):
        self.reason = reason
        self.job_id = job_id
        # CD-109 (3): with ``storyboard_not_approved`` and the Step 4/5 consistency gate on, the shots that block and
        # why (``rc3_video.storyboard_not_ready``), and the shots with review reasons to look at, which do not block
        # (``rc3_video.storyboard_review_summary``); None otherwise.
        self.not_ready = not_ready
        self.review = review
        super().__init__(message)


def _storyboard_not_approved(
    message: str,
    storyboard: dict[str, Any],
    frames: list[dict[str, Any]],
    sources: dict[str, dict[str, Any]] | None,
    doubles_only: frozenset[str] = frozenset(),
    staged: dict[str, Any] | None = None,
) -> Rc3StoryboardRefused:
    """The ``storyboard_not_approved`` refusal. CD-109 (3), with the acceptance gate on
    (``rc3_video._acceptance_gate``): the message also names each blocking shot and its codes, then the shots with
    review reasons (not blocking); ``not_ready`` and ``review`` carry them with their reasons
    (``rc3_video.storyboard_not_ready``, ``storyboard_review_summary``). Off: the message alone, as before.

    #1120, with the warn gate on and a shot blocking: the message only counts the frames, with no codes; the page words
    each shot's reasons from ``not_ready``."""
    from app.core import rc3_video

    on, qa_expected = rc3_video._acceptance_gate()
    if not on:
        return Rc3StoryboardRefused("storyboard_not_approved", message)
    not_ready = rc3_video.storyboard_not_ready(storyboard, frames, sources, doubles_only=doubles_only, staged=staged)
    review = rc3_video.storyboard_review_summary(
        storyboard, frames, qa_expected=qa_expected, doubles_only=doubles_only)
    if not_ready and rc3_video._warn_gate():
        count = len(not_ready)
        message = f"{count} {'frame needs' if count == 1 else 'frames need'} a look before video"
        return Rc3StoryboardRefused("storyboard_not_approved", message, not_ready=not_ready, review=review)
    if not_ready:
        message = f"{message}. Not ready: {rc3_video.not_ready_summary(not_ready)}"
    if review:
        message = f"{message}. To review (not blocking): {rc3_video.not_ready_summary(review)}"
    return Rc3StoryboardRefused("storyboard_not_approved", message, not_ready=not_ready, review=review)


class Rc3ScriptEditRefused(Exception):
    """Raised when a PD script edit cannot be written (#995).

    ``reason`` is ``run_not_found`` (route: 404), ``script_changed`` or ``run_not_editable``
    (409), or ``edit_limit`` (422).
    """

    def __init__(self, reason: str, message: str):
        self.reason = reason
        super().__init__(message)


class Rc3DirectionEditRefused(Exception):
    """Raised when a PD direction edit cannot be written (#996).

    ``reason`` is ``direction_not_found`` (route: 404), ``direction_changed``,
    ``direction_not_editable``, ``script_changed`` or ``sheets_changed`` (409), or ``edit_limit``
    (422).
    """

    def __init__(self, reason: str, message: str):
        self.reason = reason
        super().__init__(message)


# RC4 SA-P4 P4-C-7b (owner decision B8): a v4 direction (one with a ``stateValidationSummary``) is never edited or reset.
V4_NOT_EDITABLE_MESSAGE = "A v4 direction is not edited: its verified scene states belong to it as staged; re-run it"


class Rc3PromptEditRefused(Exception):
    """Raised when a PD video prompt edit cannot be written (#998).

    ``reason`` is ``plan_not_found`` (route: 404), ``plan_changed``, ``plan_not_editable`` or
    ``edit_limit`` (409).
    """

    def __init__(self, reason: str, message: str):
        self.reason = reason
        super().__init__(message)


async def storyboard_to_draw(
    runs: "Rc3RunService", project_id: str, run_id: str, direction_id: str, storyboard_id: str
) -> tuple[dict, dict, dict]:
    """``(run, direction, storyboard)`` when the storyboard's frames may change at all: a current direction and sheets,
    and a storyboard that is current, ``ready`` and clean. Raises ``Rc3StoryboardRefused`` otherwise."""
    run = await runs.get_run(project_id, run_id)
    direction = await runs.get_direction(project_id, run_id, direction_id)
    if not run or not direction:
        raise Rc3StoryboardRefused("direction_not_found", f"RC3 direction {direction_id} not found")
    _refuse_stale_direction(run, direction)
    _refuse_unapproved_staging(direction)
    await _refuse_stale_sheets(runs, project_id, direction)
    await _refuse_stale_step3(runs, project_id, run_id, direction_id, direction)
    storyboard = await runs.get_storyboard(project_id, run_id, direction_id, storyboard_id)
    if not storyboard:
        raise Rc3StoryboardRefused("storyboard_not_found", f"RC3 storyboard {storyboard_id} not found")
    _refuse_stale_storyboard(direction, storyboard)
    if (
        storyboard.get("status") != "ready"
        or storyboard.get("checkErrors")
        or not storyboard.get("storyboard")
    ):
        raise Rc3StoryboardRefused(
            "storyboard_not_ready", "The storyboard is not ready or failed its frame check"
        )
    return run, direction, storyboard


async def _refuse_frame_change(
    runs: "Rc3RunService",
    project_id: str,
    run_id: str,
    direction_id: str,
    storyboard_id: str,
    shot_id: str,
    drawing: bool = False,
) -> tuple[dict, dict, dict, int]:
    """The refusals every change to a shot's first frame shares (#982, #1019). A new draw (``drawing``) is also refused
    when it would lose its staging or use the wrong background (R0.2/R0.3, each behind its own switch); a restore of an
    earlier image is not.

    A draw and a restore both need: a current direction and sheets, a storyboard that is
    current, ``ready`` and clean, and a shot that is one of its frames. Returns
    ``(run, direction, storyboard, order)`` where ``order`` is the shot's index.
    """
    run, direction, storyboard = await storyboard_to_draw(runs, project_id, run_id, direction_id, storyboard_id)
    shots = (direction.get("direction") or {}).get("shots") or []
    order = next((i for i, s in enumerate(shots) if s.get("shot_id") == shot_id), None)
    frame_ids = [f.get("shot_id") for f in storyboard["storyboard"].get("frames") or []]
    if order is None or shot_id not in frame_ids:
        raise Rc3StoryboardRefused("shot_not_found", f"Shot {shot_id} is not in this storyboard")
    if drawing:
        _refuse_unsafe_draw(run, direction, storyboard, shot_id)
        _refuse_changed_shot(direction, storyboard, shot_id)
    return run, direction, storyboard, order


def _refuse_changed_shot(direction: dict, storyboard: dict, shot_id: str) -> None:
    """#1027 S5 (block): a frame written from direction text that has since changed waits for the PD to edit, reset or
    keep it. Audit: the frames follow their direction shot."""
    from app.core import rc3_storyboard

    if shot_id in rc3_storyboard.direction_changed_shots(direction, storyboard):
        raise Rc3StoryboardRefused(
            "shot_input_changed",
            "The direction shot changed after this frame was written; edit, reset or keep it",
        )


def rc3_cut_clips_refusal(plan_shots: set[str], clips: list[Any]) -> str | None:
    """Why a cut request's clips are refused, else None (pure; #1017, final-cut timeline fix 2026-12-18).

    Every entry's shot must be one of the plan's. A shot may appear more than once (the timeline's split halves
    and copies), each entry with its own trim, but always with one draw: the cut and its final approval name one
    take per shot. The 60-entry cap is the request model's.
    """
    draw_of: dict[str, str] = {}
    for clip in clips:
        shot_id, video_key = clip.shot_id, clip.video_key
        if shot_id not in plan_shots:
            return f"Shot {shot_id} is not in this plan"
        if draw_of.setdefault(shot_id, video_key) != video_key:
            return f"Shot {shot_id} is listed with two different draws"
    return None


def shot_refusal(run: dict, direction: dict, storyboard: dict, shot_id: str) -> Rc3StoryboardRefused | None:
    """Why this shot alone may not be drawn now (its staging, its background, its changed direction text), as
    ``create_rc3_frame_job`` would refuse it; None when nothing about the shot itself refuses. Reads nothing."""
    try:
        _refuse_unsafe_draw(run, direction, storyboard, shot_id)
        _refuse_changed_shot(direction, storyboard, shot_id)
    except Rc3StoryboardRefused as refused:
        return refused
    return None


def _refuse_unsafe_draw(run: dict, direction: dict, storyboard: dict, shot_id: str) -> None:
    """R0.2/R0.3: a draw that would lose the shot's staging, or use the wrong background, is refused before any job
    exists. Each refusal has its own switch; with both off nothing changes."""
    from app.core import rc3_background_binding, rc3_staging_status

    if (settings.rc3_staging_guard_enabled and settings.rc3_scene_graph_enabled
            and rc3_staging_status.staging_stale(direction) and not rc3_staging_status.staging_overridden(direction)):
        raise Rc3StoryboardRefused("staging_stale", rc3_staging_status.STAGING_STALE_MESSAGE)
    if settings.rc3_background_binding_check_enabled:
        frame = next((f for f in storyboard["storyboard"].get("frames") or [] if f.get("shot_id") == shot_id), {})
        result = rc3_background_binding.frame_binding(
            frame, direction.get("direction"), run.get("script"), direction.get("assets"),
            (storyboard.get("bindingExceptions") or {}).get(shot_id),
        )
        if result.get("code") in rc3_background_binding.ERRORS:
            raise Rc3StoryboardRefused("background_binding", rc3_background_binding.BINDING_MESSAGE)


class Rc3StoryboardEditRefused(Exception):
    """Raised when a PD storyboard edit cannot be written (#997).

    ``reason`` is ``storyboard_not_found`` (route: 404), ``storyboard_changed``,
    ``storyboard_not_editable``, ``script_changed``, ``sheets_changed`` or ``direction_changed``
    (409), or
    ``edit_limit`` (409).
    """

    def __init__(self, reason: str, message: str):
        self.reason = reason
        super().__init__(message)


def _refuse_stale_storyboard(direction: dict, storyboard: dict) -> None:
    """#996 D7/D8: a storyboard made from an older direction must not feed a downstream job."""
    from app.core import rc3_direction

    if not rc3_direction.storyboard_is_current(direction, storyboard):
        raise Rc3StoryboardRefused(
            "direction_changed", "The direction changed after this storyboard was made"
        )


def _refuse_stale_direction(run: dict, direction: dict) -> None:
    """#995 D5/D6: a direction made from an older script must not feed a downstream job."""
    from app.core import rc3_script

    if not rc3_script.direction_is_current(run, direction):
        raise Rc3StoryboardRefused(
            "script_changed", "The script changed after this direction was made"
        )


def _refuse_unapproved_staging(direction: dict) -> None:
    """Stage 2F (``rc4_staging_versions_enabled``): a direction approved with other positions than it has now must not feed a
    downstream job. Off: nothing is refused."""
    from app.core import rc4_staging_versions

    if not rc4_staging_versions.approval_stands(direction):
        raise Rc3StoryboardRefused(rc4_staging_versions.NOT_APPROVED, rc4_staging_versions.NOT_APPROVED_MESSAGE)


async def changed_sheets(runs: Any, project_id: str, direction: dict) -> list[str]:
    """#1000 D9: asset ids whose sheet changed since ``direction`` read it. Empty = current.

    A direction with no ``sheetPin`` (made before #1000) is current and costs no reads. An empty
    pin (``{}``, run when no sheet existed) is checked for sheets that appeared for something in
    ``missing`` (#1024), and costs no reads when every ``missing`` list is empty or absent.
    ``runs`` is the run service; its character, object and background lists are read once.
    """
    pin = direction.get("sheetPin")
    if not isinstance(pin, dict):
        return []
    if not pin:
        missing = direction.get("missing")
        if not isinstance(missing, dict) or not any(
            missing.get(key) for key in ("characters", "locations", "items")
        ):
            return []
    from app.core import rc3_direction

    props = await runs.list_character_props(project_id) + await runs.list_object_props(project_id)
    backgrounds = await runs.list_backgrounds(project_id)
    # Step 3 M0 (S3-007): with both switches on, the pinned image counts for a marked direction too.
    enforced = sheet_pin_enforced()
    changed = rc3_direction.direction_sheets_current(direction, props, backgrounds, pin_image=enforced)
    if get_settings().rc3_step3_foundation_enabled and not rc3_direction.sheet_pin_image_enforced(
        direction, enforced
    ):
        _log_sheet_pin_shadow(project_id, direction, rc3_direction.direction_image_changes(
            direction, props, backgrounds
        ), enforced)
    return changed


def sheet_pin_enforced() -> bool:
    """S3-007 SW-1 (O-10): sheet image pinning is enforced only with the foundation switch on too."""
    current = get_settings()
    return bool(current.rc3_step3_foundation_enabled and current.rc3_step3_sheet_pin_enforcement_enabled)


def _log_sheet_pin_shadow(project_id: str, direction: dict, assets: list[str], enforced: bool) -> None:
    """S3-007 shadow mode (O-8): a pinned image no longer on its sheet, for a direction the image does not count for
    (enforcement off, or the direction is not marked). Logged only; nothing is refused for it. Ids only, no address."""
    if not assets:
        return
    logger.info(
        "[RC3-SHEET-PIN] shadow: project %s direction %s: pinned image no longer on the sheet for %s "
        "(%s; not refused)",
        project_id,
        direction.get("jobId") or "?",
        ", ".join(assets),
        "direction not marked" if enforced else "enforcement off",
    )


async def live_asset_sources(runs: Any, project_id: str, direction: dict) -> dict:
    """#1027 S9: the direction's ``assetSources`` with each image read from the sheet now.

    A direction with no ``sheetPin`` (made before #1000) costs no reads and returns the snapshot.
    ``runs`` is the run service; its character, object and background lists are read once.
    """
    pin = direction.get("sheetPin")
    # Merge of integration/rc4-redesign (owner decision 2026-11-24): with #1027 off, the snapshot, as before #1027.
    if not isinstance(pin, dict) or not pin or not get_settings().rc3_per_shot_currency_enabled:
        return direction.get("assetSources") or {}
    from app.core import rc3_direction

    props = await runs.list_character_props(project_id) + await runs.list_object_props(project_id)
    backgrounds = await runs.list_backgrounds(project_id)
    return rc3_direction.live_asset_sources(direction, props, backgrounds)


def sheets_changed_message(changed: list[str]) -> str:
    return f"A sheet changed after this direction was made: {', '.join(changed)}"


async def _refuse_stale_sheets(runs: Any, project_id: str, direction: dict) -> None:
    """#1000 D10: a direction whose pinned sheets were redrawn or re-described must not feed a
    downstream job."""
    changed = await changed_sheets(runs, project_id, direction)
    if changed:
        raise Rc3StoryboardRefused("sheets_changed", sheets_changed_message(changed))


async def _refuse_stale_step3(runs: Any, project_id: str, run_id: str, direction_id: str, direction: dict) -> None:
    """CC-3 (``rc4_step3_staleness_enabled``): a direction whose approved Step 3 records changed since it was made must
    not feed a downstream job. Off: nothing is read."""
    from app.services import rc4_step3_staleness

    text = await rc4_step3_staleness.refusal(runs, project_id, run_id, direction_id, direction)
    if text is not None:
        raise Rc3StoryboardRefused(rc4_step3_staleness.STEP3_CHANGED, text)


class DuplicateGpuEvalJob(Exception):
    """Raised when a (source job, evaluator) pair already has a gpu_eval job.

    Carries the existing job ids and statuses so a caller is told which run to look at
    rather than having to query for it. Not an HTTP concern itself — the route maps it
    to 409.
    """

    def __init__(self, source_job_id: str, evaluator: str, existing: list[tuple[str, str]]):
        self.source_job_id = source_job_id
        self.evaluator = evaluator
        self.existing = existing
        super().__init__(
            f"gpu_eval job already exists for source_job_id={source_job_id} "
            f"evaluator={evaluator}: {existing}"
        )


# --- RC4 SA-P4 P4-E E3d-2: the continuity calibration store ------------------------------------------------------------

# E2-6: below Firestore's 500 writes per batch, with headroom.
CALIBRATION_BATCH = 400
CONTINUITY_LABELS = "continuityLabels"
CONTINUITY_CALIBRATION = "continuityCalibration"
# The fields of a stored label (``rc3_continuity_calibration.label_doc``) and of a rule's calibration record
# (``rc3_continuity_calibration.aggregates``); tests pin both to the functions that build them.
LABEL_FIELDS = frozenset({"key", "projectId", "runId", "directionId", "sceneId", "itemId", "answerId", "answer",
                          "accepted", "rules", "at", "source"})
AGGREGATE_FIELDS = frozenset({"ruleId", "labelled", "falseAlarms", "rate", "readyFor", "sources", "countFrom",
                              "labelsDigest"})
# E2-3: a rule ID is a document ID here, so it is plain (nothing that could name another path).
_RULE_ID = re.compile(r"^[A-Z][A-Z0-9_]*$")


class ContinuityConflictError(Exception):
    """E2-4: the enforcement record is not at the revision the caller expected (another change came first). Nothing was
    written."""


class ContinuityWriteError(Exception):
    """E2-5: a batched write failed after ``written`` of its writes were committed; ``pending`` were not. The store's
    writes are a diff of what is stored against what is derived, so the next run completes them."""

    def __init__(self, message: str, *, written: int, pending: int):
        self.written, self.pending = written, pending
        super().__init__(f"{message} ({written} written, {pending} pending)")


def _gpu_eval_last_progress_at(data: dict) -> datetime:
    """Most recent moment a gpu_eval job doc demonstrably moved, for staleness checks.

    `updated_at` is written by every status transition, so it covers both a job claimed
    but never picked up (SUBMITTED) and one picked up and then killed (GENERATING).
    Falls back through submitted_at/created_at, and to epoch when a doc carries no usable
    timestamp at all — an undatable in-flight job is stale by definition, since the only
    way it got there is a write that should have stamped it.
    """
    for field in ("updated_at", "submitted_at", "created_at"):
        raw = data.get(field)
        if raw is None:
            continue
        if isinstance(raw, datetime):
            return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
        try:
            parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            continue
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return datetime.min.replace(tzinfo=timezone.utc)


def _dump_chapter_sources(chapter_sources) -> list[dict] | None:
    """#1035: ChapterSource models -> the plain dicts the job doc stores."""
    if not chapter_sources:
        return None
    return [c.model_dump() for c in chapter_sources]


class JobQueueService:
    """Service for managing jobs in Firestore."""

    COLLECTION = "job_queue"
    DLQ_COLLECTION = "dead_letter_queue"

    def __init__(self) -> None:
        self.db = get_db()

    def _job_ref(self, job_id: str) -> DocumentReference:
        """Get document reference for a job."""
        return self.db.collection(self.COLLECTION).document(job_id)

    async def create_job(
        self,
        request: JobSubmitRequest,
        user_id: str,
        batch_id: str | None = None,
    ) -> JobDocument:
        """
        Create a new job in the queue.

        Args:
            request: Job submission request
            user_id: ID of the user creating the job
            batch_id: Optional batch ID for grouped jobs

        Returns:
            Created JobDocument
        """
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
            image_end_url=request.image_end_url,
            video_reference_image_urls=request.reference_image_urls,
            video_reference_ids=request.reference_ids,
            character_ref_format=request.character_ref_format,
            prompt_source=request.prompt_source,
            duration=request.duration,
            aspect_ratio=request.aspect_ratio,
            api_key_hash=hash_api_key(request.api_key),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            batch_id=batch_id,
            correlation_id=request.correlation_id or current_correlation_id(),
            is_trailer_mode=request.is_trailer_mode,
            # Render provenance: the storyboard clip this video is generated from.
            # Persisted unconditionally and never read by the worker — its only
            # consumer is the output-vs-intent join (ShotSpec, #867).
            origin_part_index=request.origin_part_index,
            origin_scene_index=request.origin_scene_index,
            origin_clip_index=request.origin_clip_index,
            origin_variant=request.origin_variant,
            origin_clip_uid=request.origin_clip_uid,
            origin_scene_uid=request.origin_scene_uid,
            hard_scene_text_hash=request.hard_scene_text_hash,
            # #799 re-voice inputs. Persisted unconditionally; the worker decides
            # whether to act on them based on the dialogue_lipsync_enabled gate,
            # so flipping the gate does not require resubmitting clips.
            revoice_dialogue=request.revoice_dialogue,
            revoice_voice_id=request.revoice_voice_id,
            revoice_dialogue_hash=request.revoice_dialogue_hash,
            revoice_delivery=request.revoice_delivery,
            generate_audio=request.generate_audio,
        )

        # Store in Firestore
        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(f"Created job {job_id} for project {request.project_id}")
        return job

    async def create_image_job(
        self,
        request: ImageJobSubmitRequest,
        user_id: str,
        batch_id: str | None = None,
    ) -> JobDocument:
        """
        Create a new image generation job in the queue.

        Args:
            request: Image job submission request
            user_id: ID of the user creating the job
            batch_id: Optional batch ID for grouped jobs

        Returns:
            Created JobDocument
        """
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        job = JobDocument(
            id=job_id,
            type=JobType.IMAGE,
            project_id=request.project_id,
            scene_index=request.scene_index,
            clip_index=request.clip_index,
            provider_id="gemini",  # Currently only Gemini for images
            prompt=request.prompt,
            style_prompt=request.style_prompt,
            reference_urls=request.reference_urls,
            reference_labels=request.reference_labels,
            reference_roles=request.reference_roles,
            aspect_ratio=request.aspect_ratio,
            api_key_hash=hash_api_key(request.api_key),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            batch_id=batch_id,
            # Image-specific fields
            frame_id=request.frame_id,
            frame_label=request.frame_label,
            max_retries=2,  # Fewer retries for images
            correlation_id=request.correlation_id or current_correlation_id(),
        )

        # Store in Firestore
        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(f"Created image job {job_id} for project {request.project_id}, frame {request.frame_id}")
        return job

    async def create_bg_job(
        self,
        request: BgJobSubmitRequest,
        user_id: str,
        batch_id: str | None = None,
    ) -> JobDocument:
        """
        Create a new background angle generation job in the queue.

        Args:
            request: Background job submission request
            user_id: ID of the user creating the job
            batch_id: Optional batch ID for grouped jobs

        Returns:
            Created JobDocument
        """
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        # Build reference URLs list from single reference URL if provided
        reference_urls = [request.reference_url] if request.reference_url else []

        job = JobDocument(
            id=job_id,
            type=JobType.BACKGROUND,
            project_id=request.project_id,
            scene_index=0,  # Not used for backgrounds
            clip_index=0,  # Not used for backgrounds
            provider_id="gemini",  # Currently only Gemini for backgrounds
            prompt=request.prompt,
            aspect_ratio=request.aspect_ratio,
            api_key_hash=hash_api_key(request.api_key),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            batch_id=batch_id,
            # Background-specific fields
            bg_id=request.bg_id,
            bg_angle=request.bg_angle,
            bg_name=request.bg_name,
            reference_urls=reference_urls,  # Master reference image for style consistency
            source=request.source,
            task=request.task,
            negatives=request.negatives,
            connected_places=request.connected_places,
            home=request.home.model_dump() if request.home else None,
            panel_urls=request.panel_urls,
            style_url=request.style_url,
            max_retries=2,  # Fewer retries for backgrounds
            correlation_id=current_correlation_id(),
        )

        # Store in Firestore
        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(f"Created bg job {job_id} for project {request.project_id}, bg {request.bg_id}, angle {request.bg_angle}")
        return job

    async def create_prop_design_sheet_job(
        self,
        request: PropDesignSheetJobSubmitRequest,
        user_id: str,
        batch_id: str | None = None,
    ) -> JobDocument:
        """
        Create a new prop design sheet generation job in the queue.

        Args:
            request: Prop design sheet job submission request
            user_id: ID of the user creating the job
            batch_id: Optional batch ID for grouped jobs

        Returns:
            Created JobDocument
        """
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        # #1071: a redraw after a text change edits the current picture.
        edit_fields = {
            name: value
            for name in ("edit_base_url", "edit_before", "edit_after", "style_text", "draw_flow")
            if (value := getattr(request, name))
        }

        job = JobDocument(
            id=job_id,
            type=JobType.PROP_DESIGN_SHEET,
            project_id=request.project_id,
            scene_index=0,  # Not used for props
            clip_index=0,  # Not used for props
            provider_id=request.provider,
            prompt=request.prompt,
            aspect_ratio=request.aspect_ratio,
            api_key_hash=hash_api_key(request.api_key),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            batch_id=batch_id,
            # Prop design sheet-specific fields
            prop_id=request.prop_id,
            prop_name=request.prop_name,
            prop_category=request.category,
            reference_urls=request.reference_urls,
            max_retries=2,  # Fewer retries for prop design sheets
            # Style consistency fields
            run_id=request.run_id,
            style_anchors_used=request.style_anchor_urls,
            identity_anchors_used=request.identity_anchor_urls,
            style_rules=request.style_rules,
            max_style_retries=request.max_style_retries,
            from_panels=request.from_panels,
            correlation_id=current_correlation_id(),
            **edit_fields,
        )

        # Store in Firestore
        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(f"Created prop design sheet job {job_id} for project {request.project_id}, prop {request.prop_id} ({request.prop_name})")
        return job

    async def create_panel_job(
        self,
        request: PanelJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """
        Create a new panel editor job in the queue.

        Args:
            request: Panel job submission request
            user_id: ID of the user creating the job

        Returns:
            Created JobDocument
        """
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        job = JobDocument(
            id=job_id,
            type=JobType.PANEL,
            project_id=request.project_id,  # Use actual project_id for S3 storage
            scene_index=0,  # Not used for panels
            clip_index=0,  # Not used for panels
            provider_id=request.provider,
            prompt="",  # Prompt is built in the handler
            aspect_ratio=request.target_aspect_ratio,
            api_key_hash=hash_api_key(request.api_key),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            # Panel-specific fields
            session_id=request.session_id,  # For real-time tracking
            panel_id=request.panel_id,
            file_name=request.file_name,
            # NOTE: image_base64 is passed through task queue, not stored in Firestore
            # to avoid the 1MB document size limit (same pattern as panel splitter)
            source_mime_type=request.mime_type,
            refinement_mode=request.refinement_mode,
            # Inpaint-specific fields (only set when refinement_mode="inpaint")
            inpaint_prompt=request.inpaint_prompt,
            inpaint_mask_url=None,  # Set by backend after uploading mask from base64
            inpaint_source_url=request.inpaint_source_url,
            inpaint_strength=request.inpaint_strength if request.refinement_mode == "inpaint" else None,
            inpaint_width=request.inpaint_width,
            inpaint_height=request.inpaint_height,
            max_retries=2,  # Fewer retries for panels
            correlation_id=current_correlation_id(),
        )

        # Store in Firestore
        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(f"Created panel job {job_id} for session {request.session_id}, panel {request.panel_id}")
        return job

    async def create_panel_colorizer_job(
        self,
        request: "PanelColorizerJobSubmitRequest",
        user_id: str,
    ) -> JobDocument:
        """
        Create a new panel colorizer job in the queue.

        Args:
            request: Panel colorizer job submission request
            user_id: ID of the user creating the job

        Returns:
            Created JobDocument
        """
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        job = JobDocument(
            id=job_id,
            type=JobType.PANEL_COLORIZER,
            project_id=request.project_id,
            scene_index=0,
            clip_index=0,
            provider_id=request.provider,
            prompt="",  # Prompt is built in the handler
            aspect_ratio=request.target_aspect_ratio,
            api_key_hash=hash_api_key(request.api_key),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            # Panel colorizer-specific fields (reuses panel fields)
            session_id=request.session_id,
            panel_id=request.panel_id,
            file_name=request.file_name,
            source_mime_type=request.mime_type,
            global_prompt=request.global_prompt,
            reference_image_count=len(request.reference_images),
            time_of_day=request.time_of_day,
            colorizer_mode=request.colorizer_mode,
            inpaint_prompt=request.inpaint_prompt,
            inpaint_source_url=request.inpaint_source_url,
            inpaint_strength=request.inpaint_strength,
            inpaint_width=request.inpaint_width,
            inpaint_height=request.inpaint_height,
            max_retries=2,
            correlation_id=current_correlation_id(),
        )

        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(f"Created panel colorizer job {job_id} for session {request.session_id}, panel {request.panel_id}")
        return job

    async def create_style_converter_job(
        self,
        request: "StyleConverterJobSubmitRequest",
        user_id: str,
    ) -> JobDocument:
        """
        Create a new style converter (pixAI) job in the queue.

        Args:
            request: Style converter job submission request
            user_id: ID of the user creating the job

        Returns:
            Created JobDocument
        """
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        job = JobDocument(
            id=job_id,
            type=JobType.STYLE_CONVERTER,
            project_id=request.project_id,
            scene_index=0,
            clip_index=0,
            provider_id="pixai",
            prompt="",
            aspect_ratio=request.target_aspect_ratio,
            api_key_hash=hash_api_key(request.api_key),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            # Reuses panel-editor fields for session/panel tracking
            session_id=request.session_id,
            panel_id=request.panel_id,
            file_name=request.file_name,
            source_mime_type=request.mime_type,
            # Style converter-specific
            pixai_prompts=request.prompts,
            pixai_image_weight=request.image_weight,
            max_retries=2,
            correlation_id=current_correlation_id(),
        )

        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(f"Created style converter job {job_id} for session {request.session_id}, panel {request.panel_id}")
        return job

    async def create_krea_style_converter_job(
        self,
        request: "KreaStyleConverterJobSubmitRequest",
        user_id: str,
    ) -> JobDocument:
        """Create a new Krea AI style converter job in the queue."""
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        job = JobDocument(
            id=job_id,
            type=JobType.KREA_STYLE_CONVERTER,
            project_id=request.project_id,
            scene_index=0,
            clip_index=0,
            provider_id="krea",
            prompt="",
            aspect_ratio=request.target_aspect_ratio,
            api_key_hash=hash_api_key(request.api_key),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            session_id=request.session_id,
            panel_id=request.panel_id,
            file_name=request.file_name,
            source_mime_type=request.mime_type,
            krea_prompts=request.prompts,
            max_retries=2,
            correlation_id=current_correlation_id(),
        )

        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(f"Created Krea style converter job {job_id} for session {request.session_id}, panel {request.panel_id}")
        return job

    async def create_modelslab_style_converter_job(
        self,
        request: "ModelsLabStyleConverterJobSubmitRequest",
        user_id: str,
    ) -> JobDocument:
        """Create a new ModelsLab style converter job in the queue."""
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        job = JobDocument(
            id=job_id,
            type=JobType.MODELSLAB_STYLE_CONVERTER,
            project_id=request.project_id,
            scene_index=0,
            clip_index=0,
            provider_id="modelslab",
            prompt="",
            aspect_ratio=request.target_aspect_ratio,
            api_key_hash=hash_api_key(request.api_key),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            session_id=request.session_id,
            panel_id=request.panel_id,
            file_name=request.file_name,
            source_mime_type=request.mime_type,
            modelslab_prompts=request.prompts,
            modelslab_reference_images=request.reference_image_urls,
            max_retries=2,
            correlation_id=current_correlation_id(),
        )

        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(f"Created ModelsLab style converter job {job_id} for session {request.session_id}, panel {request.panel_id}")
        return job

    async def create_id_converter_glossary_job(
        self,
        request: IdConverterGlossaryJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """
        Create a new ID converter glossary analysis job in the queue.

        Args:
            request: Glossary analysis job submission request
            user_id: ID of the user creating the job

        Returns:
            Created JobDocument
        """
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        # #984: the submit request carries no series; the project does. Read it here so the
        # handler can resolve character IDs against the series registry. Gated, so with the
        # registry off the job doc is exactly what it was. The #985 place registry needs it too.
        series_id = None
        settings = get_settings()
        if settings.character_registry_enabled or settings.place_registry_enabled:
            try:
                project = await self.db.collection("projects").document(request.project_id).get()
                value = (project.to_dict() or {}).get("seriesId") if project.exists else None
                series_id = value.strip() if isinstance(value, str) and value.strip() else None
            except Exception:
                logger.warning(
                    f"Could not read seriesId for project {request.project_id}", exc_info=True
                )

        job = JobDocument(
            id=job_id,
            type=JobType.ID_CONVERTER_GLOSSARY,
            project_id=request.project_id,
            scene_index=0,  # Not used for ID converter
            clip_index=0,  # Not used for ID converter
            provider_id="gemini",
            prompt="",  # Prompt is built in the handler
            aspect_ratio="",  # Not used for ID converter
            api_key_hash=hash_api_key(request.api_key),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            # ID Converter glossary-specific fields
            original_text=request.original_text,
            source_key=request.source_key,
            chapter_sources=_dump_chapter_sources(request.chapter_sources),
            file_uri=request.file_uri,
            series_id=series_id,
            max_retries=3,
            correlation_id=current_correlation_id(),
        )

        # Store in Firestore
        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(f"Created ID converter glossary job {job_id} for project {request.project_id}")
        return job

    async def create_id_converter_batch_job(
        self,
        request: IdConverterBatchJobSubmitRequest,
        user_id: str,
        total_chunks: int | None = None,
    ) -> JobDocument:
        """
        Create a new ID converter batch conversion job in the queue.

        Args:
            request: Batch conversion job submission request
            user_id: ID of the user creating the job
            total_chunks: Chunk count for source_key jobs, when the caller already
                chunked the text (else the handler fills it in on start)

        Returns:
            Created JobDocument
        """
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        # #895: with `source_key` the job doc carries no chunk text at all — the
        # worker downloads + chunks the source and writes tagged chunks to S3.
        # Inline chunks_data is the legacy path (manual fallback / old clients).
        chunks_data = None
        # #1035: a chapter_sources job is the same: no inline text on the doc.
        if not request.source_key and not request.chapter_sources:
            chunks_data = [
                {
                    "originalIndex": chunk.get("originalIndex", i),
                    "originalText": chunk.get("originalText", ""),
                    "translatedText": "",
                    "status": "pending",
                }
                for i, chunk in enumerate(request.chunks or [])
            ]

        job = JobDocument(
            id=job_id,
            type=JobType.ID_CONVERTER_BATCH,
            project_id=request.project_id,
            scene_index=0,  # Not used for ID converter
            clip_index=0,  # Not used for ID converter
            provider_id="gemini",
            prompt="",  # Prompt is built in the handler
            aspect_ratio="",  # Not used for ID converter
            api_key_hash=hash_api_key(request.api_key),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            # ID Converter batch-specific fields
            glossary_result=request.glossary,
            chunks_data=chunks_data,
            source_key=request.source_key,
            chapter_sources=_dump_chapter_sources(request.chapter_sources),
            total_chunks=len(chunks_data) if chunks_data is not None else total_chunks,
            completed_chunks=0,
            current_chunk_index=0,
            max_retries=3,
            correlation_id=current_correlation_id(),
        )

        # Store in Firestore
        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(
            f"Created ID converter batch job {job_id} for project {request.project_id} "
            f"with {job.total_chunks} chunks (source_key={bool(request.source_key)})"
        )
        return job

    async def create_story_splitter_job(
        self,
        request: StorySplitterJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """
        Create a new story splitter job in the queue.

        Args:
            request: Story splitter job submission request
            user_id: ID of the user creating the job

        Returns:
            Created JobDocument
        """
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        story_text_key = get_story_splitter_input_key(request.project_id, job_id)
        await upload_text_object(story_text_key, request.text)

        job = JobDocument(
            id=job_id,
            type=JobType.STORY_SPLITTER,
            project_id=request.project_id,
            scene_index=0,  # Not used for story splitter
            clip_index=0,  # Not used for story splitter
            provider_id="gemini",
            prompt="",  # Prompt is built in the handler
            aspect_ratio="",  # Not used for story splitter
            api_key_hash=hash_api_key(request.api_key),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            # Story splitter-specific fields
            story_text=None,
            story_text_s3_key=story_text_key,
            guidelines=request.guidelines,
            num_parts=request.num_parts,
            # Gate 2 episode auto-count (#679); inert unless auto_episodes is set.
            auto_episodes=request.auto_episodes,
            series_id=request.series_id,
            # #702: forwarded to the chained Series Video Guide call, not used by
            # the split itself.
            genre_hint=request.genre_hint,
            episode_min_chars=request.episode_min_chars,
            episode_max_chars=request.episode_max_chars,
            max_retries=3,
            correlation_id=current_correlation_id(),
        )

        # Store in Firestore
        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(f"Created story splitter job {job_id} for project {request.project_id} with {request.num_parts} parts")
        return job

    async def create_character_labeling_job(
        self,
        request: CharacterLabelingJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """
        Create a new character labeling job in the queue.

        The worker extracts episode characters and stores review-only upsert
        proposals on the job document. It does not write to characterMasters.
        """
        if not request.episode_text and not request.episode_text_s3_key:
            raise ValueError("Either episode_text or episode_text_s3_key is required")

        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        job = JobDocument(
            id=job_id,
            type=JobType.CHARACTER_LABELING,
            project_id=request.project_id,
            scene_index=0,  # Not used for character labeling
            clip_index=0,  # Not used for character labeling
            provider_id="gemini",
            prompt="",  # Prompt is built in the handler
            aspect_ratio="",  # Not used for character labeling
            api_key_hash=hash_api_key(request.api_key),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            # Character labeling-specific fields
            series_id=request.series_id,
            episode_label=request.episode_label,
            character_labeling_text=request.episode_text,
            character_labeling_text_s3_key=request.episode_text_s3_key,
            max_retries=3,
            correlation_id=current_correlation_id(),
        )

        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(
            f"Created character labeling job {job_id} for project {request.project_id} "
            f"and series {request.series_id}"
        )
        return job

    async def create_panel_splitter_job(
        self,
        request: PanelSplitterJobSubmitRequest,
        user_id: str,
        batch_id: str | None = None,
    ) -> JobDocument:
        """
        Create a new panel splitter job in the queue.

        Args:
            request: Panel splitter job submission request
            user_id: ID of the user creating the job
            batch_id: Optional batch ID for grouped jobs

        Returns:
            Created JobDocument
        """
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        job = JobDocument(
            id=job_id,
            type=JobType.PANEL_SPLITTER,
            project_id=request.project_id,
            scene_index=0,  # Not used for panel splitter
            clip_index=0,  # Not used for panel splitter
            provider_id="gemini",
            prompt="",  # Prompt is built in the handler
            aspect_ratio="",  # Not used for panel splitter
            api_key_hash=hash_api_key(request.api_key),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            batch_id=batch_id,
            # Panel splitter-specific fields
            page_id=request.page_id,
            page_index=request.page_index,
            file_name=request.file_name,
            reading_direction=request.reading_direction,
            # NOTE: image_url is passed through task queue (not stored here);
            # the handler downloads the image from S3 directly
            max_retries=3,
            correlation_id=current_correlation_id(),
        )

        # Store in Firestore
        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(f"Created panel splitter job {job_id} for page {request.page_id}")
        return job

    async def create_panel_splitter_jobs_batch(
        self,
        requests: list[tuple["PanelSplitterJobSubmitRequest", str]],
        user_id: str,
        batch_id: str,
    ) -> list["JobDocument"]:
        """
        Create multiple panel splitter jobs in a single Firestore WriteBatch commit.

        All documents are written in one RPC instead of N individual set() calls,
        which prevents 429 quota errors on large batches.

        Args:
            requests: List of (PanelSplitterJobSubmitRequest, image_url) tuples
            user_id: ID of the user creating the jobs
            batch_id: Shared batch ID for all jobs

        Returns:
            List of created JobDocument objects (in the same order as requests)
        """
        now = datetime.now(timezone.utc)
        jobs: list[JobDocument] = []

        # Build all JobDocument objects
        FIRESTORE_BATCH_LIMIT = 500
        for request, _ in requests:
            job_id = str(uuid.uuid4())
            job = JobDocument(
                id=job_id,
                type=JobType.PANEL_SPLITTER,
                project_id=request.project_id,
                scene_index=0,
                clip_index=0,
                provider_id="gemini",
                prompt="",
                aspect_ratio="",
                api_key_hash=hash_api_key(request.api_key),
                status=JobStatus.PENDING,
                created_at=now,
                updated_at=now,
                user_id=user_id,
                batch_id=batch_id,
                page_id=request.page_id,
                page_index=request.page_index,
                file_name=request.file_name,
                reading_direction=request.reading_direction,
                max_retries=3,
                correlation_id=current_correlation_id(),
            )
            jobs.append(job)

        # Commit in chunks to stay within Firestore's 500-write-per-batch limit
        for chunk_start in range(0, len(jobs), FIRESTORE_BATCH_LIMIT):
            chunk = jobs[chunk_start : chunk_start + FIRESTORE_BATCH_LIMIT]
            write_batch = self.db.batch()
            for job in chunk:
                write_batch.set(self._job_ref(job.id), job.model_dump(mode="json"))
            await write_batch.commit()
            if chunk_start + FIRESTORE_BATCH_LIMIT < len(jobs):
                await asyncio.sleep(0.1)

        logger.info(f"Batch-created {len(jobs)} panel splitter jobs (batch_id={batch_id})")
        return jobs

    async def create_storyboard_job(
        self,
        request: StoryboardJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """
        Create a new storyboard generation job in the queue.

        Args:
            request: Storyboard job submission request
            user_id: ID of the user creating the job

        Returns:
            Created JobDocument
        """
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        job = JobDocument(
            id=job_id,
            type=JobType.STORYBOARD,
            project_id=request.project_id,
            scene_index=0,  # Not used for storyboard
            clip_index=0,  # Not used for storyboard
            provider_id="gemini",
            prompt="",  # Prompt is built in the handler
            aspect_ratio="",  # Not used for storyboard
            api_key_hash=hash_api_key(request.api_key),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            # Storyboard-specific fields
            source_text=request.source_text,
            part_index=request.part_index,
            target_time=request.target_time,
            clip_count=request.clip_count,
            story_condition=request.story_condition,
            image_condition=request.image_condition,
            video_condition=request.video_condition,
            sound_condition=request.sound_condition,
            image_guide=request.image_guide,
            video_guide=request.video_guide,
            custom_instruction=request.custom_instruction,
            background_instruction=request.background_instruction,
            negative_instruction=request.negative_instruction,
            video_instruction=request.video_instruction,
            image_instruction=request.image_instruction,
            image_prompt_qa=request.image_prompt_qa,
            selected_trailer_script=request.selected_trailer_script,
            is_trailer_mode=request.is_trailer_mode,
            detected_locations=request.detected_locations,
            locations_source=request.locations_source,
            adapted_scenes=request.adapted_scenes,
            prev_part_context=request.prev_part_context,
            genre_hint=await self.get_work_genre(request.project_id, request.genre_hint),
            # #703: only used to look up the frozen Series Video Guide.
            series_id=request.series_id,
            skip_rag=request.skip_rag,
            max_retries=3,
            correlation_id=request.correlation_id or current_correlation_id(),
            prompt_engine_version=STORYBOARD_PROMPT_ENGINE_VERSION,
            character_appearances=request.character_appearances,
            llm_provider=request.llm_provider,
        )

        # Store in Firestore
        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(f"Created storyboard job {job_id} for project {request.project_id}")
        return job

    async def create_i2v_storyboard_job(
        self,
        request: I2VStoryboardJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """
        Create a new I2V storyboard generation job in the queue.

        Args:
            request: I2V storyboard job submission request
            user_id: ID of the user creating the job

        Returns:
            Created JobDocument
        """
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        job = JobDocument(
            id=job_id,
            type=JobType.I2V_STORYBOARD,
            project_id=request.project_id,
            scene_index=0,
            clip_index=0,
            provider_id="gemini",
            prompt="",
            aspect_ratio="",
            api_key_hash=hash_api_key(request.api_key),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            # I2V Storyboard-specific fields
            panel_urls=request.panel_urls,
            panel_labels=request.panel_labels,
            camera_compositions=request.camera_compositions,
            target_duration=request.target_duration,
            source_text=request.source_text,
            story_condition=request.story_condition,
            image_condition=request.image_condition,
            video_condition=request.video_condition,
            sound_condition=request.sound_condition,
            image_guide=request.image_guide,
            video_guide=request.video_guide,
            custom_instruction=request.custom_instruction,
            background_instruction=request.background_instruction,
            negative_instruction=request.negative_instruction,
            video_instruction=request.video_instruction,
            max_retries=3,
            correlation_id=current_correlation_id(),
        )

        # Store in Firestore
        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(f"Created I2V storyboard job {job_id} for project {request.project_id}")
        return job

    async def create_storyboard_editor_job(
        self,
        request: StoryboardEditorJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """
        Create a new storyboard editor job (generate or remix) in the queue.

        Args:
            request: Storyboard editor job submission request
            user_id: ID of the user creating the job

        Returns:
            Created JobDocument
        """
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        job = JobDocument(
            id=job_id,
            type=JobType.STORYBOARD_EDITOR,
            project_id=request.project_id,
            scene_index=request.scene_index,
            clip_index=request.clip_index,
            provider_id="gemini",
            prompt=request.prompt,
            aspect_ratio=request.aspect_ratio,
            api_key_hash=hash_api_key(request.api_key),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            # Storyboard Editor-specific fields
            frame_type=request.frame_type,
            operation=request.operation,
            reference_urls=[request.reference_image_url] if request.reference_image_url else [],
            asset_image_urls=request.asset_image_urls,
            original_image_url=request.original_image_url,
            original_context=request.original_context,
            remix_prompt=request.remix_prompt,
            max_retries=2,
            correlation_id=current_correlation_id(),
        )

        # Store in Firestore
        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(
            f"Created storyboard editor job {job_id} for project {request.project_id} "
            f"(scene={request.scene_index}, clip={request.clip_index}, "
            f"frame={request.frame_type}, op={request.operation})"
        )
        return job

    async def create_video_inpaint_job(
        self,
        request,  # VideoInpaintSubmitRequest — imported lazily to avoid circular deps
        user_id: str,
    ) -> JobDocument:
        """
        Create a new video inpainting job in the queue.

        Args:
            request: VideoInpaintSubmitRequest
            user_id: ID of the user creating the job

        Returns:
            Created JobDocument
        """
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        job = JobDocument(
            id=job_id,
            type=JobType.VIDEO_INPAINT,
            project_id=request.project_id,
            scene_index=0,
            clip_index=0,
            provider_id="vertex_inpaint",
            prompt=request.prompt,
            aspect_ratio=request.aspect_ratio,
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            # Inpaint-specific fields
            video_gcs_uri=request.video_gcs_uri,
            s3_video_url=request.s3_video_url,
            mask_gcs_uri=request.mask_gcs_uri,
            negative_prompt=request.negative_prompt,
            max_retries=1,  # Video inpainting is expensive; limit retries
            correlation_id=current_correlation_id(),
        )

        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(
            f"Created video inpaint job {job_id} for project {request.project_id}"
        )
        return job

    async def create_webtoon_bubble_detect_job(
        self,
        request: WebtoonBubbleDetectRequest,
        user_id: str,
    ) -> JobDocument:
        """
        Create a new webtoon bubble detect job in the queue.

        Args:
            request: Webtoon bubble detect job submission request
            user_id: ID of the user creating the job

        Returns:
            Created JobDocument
        """
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        job = JobDocument(
            id=job_id,
            type=JobType.WEBTOON_BUBBLE_DETECT,
            project_id=request.project_id,
            scene_index=0,
            clip_index=0,
            provider_id="gemini",
            prompt="",  # Prompt is built in the handler
            aspect_ratio="",  # Not applicable
            api_key_hash=hash_api_key(request.api_key),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            # Bubble detect-specific fields
            session_id=request.session_id,
            page_index=request.page_index,
            bubble_page_image_ref=request.page_image_ref,
            bubble_panel_bboxes=request.panel_bboxes,
            max_retries=3,
            correlation_id=current_correlation_id(),
        )

        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(
            f"Created webtoon bubble detect job {job_id} "
            f"for project {request.project_id}, page {request.page_index}"
        )
        return job

    async def update_webtoon_bubble_detect_job(
        self,
        job_id: str,
        project_id: str,
        page_index: int,
        status: JobStatus,
        bubble_items: list[dict] | None = None,
        error: str | None = None,
    ) -> None:
        """
        Update a webtoon bubble detect job with its result.

        Also writes bubble metadata to the project's webtoon/bubbles subcollection
        at ``projects/{project_id}/webtoon/bubbles/pages/page_{page_index}``.

        Args:
            job_id: The job ID
            project_id: The project ID (for subcollection write)
            page_index: The page index (for subcollection document name)
            status: New job status
            bubble_items: Serialized list of BubbleItem dicts (written on completion)
            error: Error message (written on failure)
        """
        job_updates: dict = {"status": status.value}

        if bubble_items is not None:
            job_updates["bubble_detect_result"] = bubble_items

        if error is not None:
            job_updates["error_message"] = error

        if status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED):
            job_updates["completed_at"] = datetime.now(timezone.utc).isoformat()

        if status == JobStatus.COMPLETED:
            job_updates["progress"] = 1.0

        await self.update_job(job_id, **job_updates)

        # Write bubble metadata to project subcollection on completion
        if status == JobStatus.COMPLETED and bubble_items is not None:
            try:
                doc_id = f"page_{page_index}"
                ref = (
                    self.db.collection("projects")
                    .document(project_id)
                    .collection("webtoon")
                    .document("bubbles")
                    .collection("pages")
                    .document(doc_id)
                )
                await ref.set(
                    {
                        "job_id": job_id,
                        "page_index": page_index,
                        "bubbles": bubble_items,
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                    },
                    merge=True,
                )
                logger.info(
                    f"Wrote {len(bubble_items)} bubbles to projects/{project_id}/webtoon/bubbles/pages/{doc_id}"
                )
            except Exception:
                logger.warning(
                    f"Failed to write bubble metadata to project subcollection for job {job_id}",
                    exc_info=True,
                )

    async def create_webtoon_panel_job(
        self,
        request: WebtoonPanelRequest,
        user_id: str,
    ) -> JobDocument:
        """
        Create a new webtoon panel reframe job in the queue.

        The source image (panel_image_ref) is an S3 key stored on the job document
        and downloaded by the handler; it is not passed through the task queue.

        Args:
            request: WebtoonPanelRequest
            user_id: ID of the user creating the job

        Returns:
            Created JobDocument
        """
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        job = JobDocument(
            id=job_id,
            type=JobType.WEBTOON_PANEL,
            project_id=request.project_id,
            scene_index=0,       # Not used for this job type
            clip_index=request.panel_index,  # Repurposed: stores panel_index for retrieval
            provider_id="gemini",
            prompt="",           # Prompts are built in the handler
            aspect_ratio="",     # Not used (target_aspect_ratio is stored separately)
            api_key_hash=hash_api_key(request.api_key),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            # Webtoon panel reframe-specific fields
            session_id=request.session_id,
            page_index=request.page_index,
            webtoon_panel_image_ref=request.panel_image_ref,
            webtoon_target_width=request.target_width,
            webtoon_target_aspect_ratio=request.target_aspect_ratio,
            webtoon_reserved_regions=request.reserved_regions or [],
            style_prompt=request.style_prompt,
            webtoon_previous_reframed_ref=request.previous_reframed_ref,
            webtoon_is_nsfw=request.is_nsfw,
            max_retries=2,
            correlation_id=current_correlation_id(),
        )

        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(
            f"Created webtoon panel job {job_id} for project {request.project_id}, "
            f"page {request.page_index}, panel {request.panel_index}"
        )
        return job

    async def update_webtoon_panel_job(
        self,
        job_id: str,
        project_id: str,
        page_index: int,
        panel_index: int,
        status: JobStatus,
        reframed_image_ref: str | None = None,
        image_url: str | None = None,
        error: str | None = None,
        placement: dict | None = None,
    ) -> None:
        """
        Update a webtoon panel reframe job with its result.

        On completion also writes the result to the project subcollection at:
        ``projects/{project_id}/webtoonReframe/panel_{page_index}_{panel_index}``

        Args:
            job_id: The job ID
            project_id: The project ID (for subcollection write)
            page_index: The page index
            panel_index: The panel index within the page
            status: New job status
            reframed_image_ref: S3 key of the completed reframed image
            image_url: CloudFront URL of the completed reframed image
            error: Error message (written on failure)
            placement: Canvas placement dict (camelCase keys: targetWidth, targetHeight,
                       offsetX, offsetY, scaledWidth, scaledHeight, origWidth, origHeight).
                       Written verbatim to the subcollection doc when status is COMPLETED.
        """
        job_updates: dict = {"status": status.value}

        if reframed_image_ref is not None:
            job_updates["webtoon_reframed_image_ref"] = reframed_image_ref
        if image_url is not None:
            job_updates["image_url"] = image_url
        if error is not None:
            job_updates["error_message"] = error
        if status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED):
            job_updates["completed_at"] = datetime.now(timezone.utc).isoformat()
        if status == JobStatus.COMPLETED:
            job_updates["progress"] = 1.0

        await self.update_job(job_id, **job_updates)

        # Write result metadata to project subcollection on completion
        if status == JobStatus.COMPLETED and reframed_image_ref is not None:
            try:
                doc_id = f"panel_{page_index}_{panel_index}"
                ref = (
                    self.db.collection("projects")
                    .document(project_id)
                    .collection("webtoonReframe")
                    .document(doc_id)
                )
                # Field names are camelCase to match the frontend reader
                # (getWebtoonReframe / WebtoonReframeDocument). merge=True keeps
                # the sourceImageRef/reframeJobId the frontend wrote at submit
                # time while flipping the status to completed.
                subcol_doc: dict = {
                    "reframeJobId": job_id,
                    "pageIndex": page_index,
                    "panelIndex": panel_index,
                    "reframeStatus": "completed",
                    "reframedImageRef": reframed_image_ref,
                    "imageUrl": image_url,
                    "updatedAt": datetime.now(timezone.utc).isoformat(),
                }
                if placement is not None:
                    subcol_doc["placement"] = placement
                    # The reframed image is resized to exactly target*x* pixels
                    # (see _scale_panel_to_width), so placement.target* ARE its
                    # native dims. Write them authoritatively on every completion
                    # so a re-reframe overwrites any stale dims from a prior run —
                    # the composer prefers persisted imageW/imageH over decoding,
                    # and a leftover (wrong-aspect) value distorts the panel.
                    target_w = placement.get("targetWidth")
                    target_h = placement.get("targetHeight")
                    if isinstance(target_w, int) and isinstance(target_h, int):
                        subcol_doc["imageW"] = target_w
                        subcol_doc["imageH"] = target_h
                await ref.set(subcol_doc, merge=True)
                logger.info(
                    f"Wrote webtoon reframe result to "
                    f"projects/{project_id}/webtoonReframe/{doc_id}"
                )
            except Exception:
                logger.warning(
                    f"Failed to write webtoon reframe result to project subcollection for job {job_id}",
                    exc_info=True,
                )

    async def get_job(self, job_id: str) -> JobDocument | None:
        """
        Get a job by ID.

        Args:
            job_id: The job ID

        Returns:
            JobDocument if found, None otherwise
        """
        doc = await self._job_ref(job_id).get()
        if not doc.exists:
            return None
        return JobDocument(**doc.to_dict())

    async def update_job(
        self,
        job_id: str,
        *,
        unset_fields: list[str] | None = None,
        **updates: Any,
    ) -> None:
        """
        Update job fields.

        Args:
            job_id: The job ID
            unset_fields: Optional list of fields to remove from the document.
            **updates: Fields to update
        """
        updates["updated_at"] = datetime.now(timezone.utc).isoformat()

        # Filter out None values (default behavior is to avoid overwriting with nulls).
        filtered_updates = {k: v for k, v in updates.items() if v is not None}

        # Explicitly unset fields when requested.
        if unset_fields:
            for field_name in unset_fields:
                filtered_updates[field_name] = firestore.DELETE_FIELD

        await self._job_ref(job_id).update(filtered_updates)
        logger.debug(f"Updated job {job_id}: {list(filtered_updates.keys())}")

    async def update_job_status(
        self,
        job_id: str,
        status: JobStatus,
        **kwargs: Any,
    ) -> None:
        """
        Update job status with optional additional fields.

        Args:
            job_id: The job ID
            status: New status
            **kwargs: Additional fields to update
        """
        updates = {"status": status.value, **kwargs}

        # Set timestamp based on status
        if status == JobStatus.SUBMITTED:
            updates["submitted_at"] = datetime.now(timezone.utc).isoformat()
        elif status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED):
            updates["completed_at"] = datetime.now(timezone.utc).isoformat()

        await self.update_job(job_id, **updates)
        if status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED):
            # After the write (S-1 review S1R-L-2): a write retried by app/workers/completion_guard counts once.
            self._emit_terminal_health_metrics(status, kwargs.get("error_code"))
        logger.info(f"Job {job_id} status changed to {status.value}")

    async def fail_job(
        self,
        job_id: str,
        error_code: str,
        error_message: str,
        retryable: bool = False,
    ) -> None:
        """Mark a job FAILED with an error code/message — the simple, no-retry-state
        path a handler reaches for on a fail-fast condition (bad input, exhausted its
        own retry loop) rather than going through the full RetryState/DLQ machinery
        `_handle_error`-style handlers use for transient provider errors.
        """
        await self.update_job_status(
            job_id,
            JobStatus.FAILED,
            error_code=error_code,
            error_message=error_message,
            error_retryable=retryable,
        )

    def _emit_terminal_health_metrics(self, status: JobStatus, error_code: str | None) -> None:
        """Fire-and-forget health metrics for a terminal status write (#784).

        Reads job_type/provider_id/queue-wait/processing-start off the
        worker's ContextVar (`bind_job_context` populates it per handler) so
        this costs zero Firestore reads. Scheduled as a background task, not
        awaited, so a slow or unavailable Redis never delays the job write
        that matters.
        """
        ctx = current_job_context()
        queue_wait = ctx.get("queue_wait_seconds") if ctx else None
        processing_seconds = health_metrics.monotonic_seconds_since(
            ctx.get("processing_start_monotonic") if ctx else None
        )
        asyncio.ensure_future(
            health_metrics.record_terminal_job(
                job_type=ctx.get("job_type") if ctx else None,
                status=status.value,
                error_code=error_code,
                queue_wait_seconds=queue_wait,
                processing_seconds=processing_seconds,
            )
        )
        # Piggyback queue-depth sampling on terminal writes rather than a
        # separate scheduler — self-throttled inside sample_queue_depth so
        # this stays cheap regardless of terminal-write volume.
        if random.random() < 0.1:
            asyncio.ensure_future(health_metrics.sample_queue_depth())

    async def append_prompt_provenance(
        self,
        job_id: str,
        *,
        prompt_id: str,
        prompt_version: str,
        prompt_hash: str,
        prompt_model: str,
    ) -> None:
        """
        Append one LLM call's prompt provenance to the job doc (#716).

        Uses ArrayUnion so multiple calls on the same job (multi-call stages
        like story_adaptation/storyboard/story_splitter) each add their own
        entry atomically, instead of racing a read-modify-write against
        concurrent updates or clobbering earlier calls.

        `promptStamps` is a flat `"{prompt_id}@{prompt_version}"` array so
        "all artifacts from prompt X version Y" is a single
        `where("promptStamps", "array_contains", "X@Y")` query — Firestore's
        array-contains can't do a partial match against `promptProvenance`'s
        maps (hash/model differences break map equality).
        """
        entry = {
            "promptId": prompt_id,
            "promptVersion": prompt_version,
            "promptHash": prompt_hash,
            "promptModel": prompt_model,
        }
        await self.update_job(
            job_id,
            promptProvenance=firestore.ArrayUnion([entry]),
            promptStamps=firestore.ArrayUnion([f"{prompt_id}@{prompt_version}"]),
        )

    async def mark_cancellation_requested(self, job_id: str) -> bool:
        """
        Mark a job for cancellation.

        Args:
            job_id: The job ID

        Returns:
            True if cancellation was requested, False if job already terminal
        """
        job = await self.get_job(job_id)
        if not job:
            return False

        # Can't cancel already completed/failed jobs
        if job.status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED):
            return False

        await self.update_job(job_id, cancellation_requested=True)
        logger.info(f"Cancellation requested for job {job_id}")
        return True

    async def get_oldest_pending_job_age_seconds(self) -> float | None:
        """Age of the longest-waiting `pending` job, or None if the queue is empty (#785).

        Single-field equality query (`status == "pending"`, no `order_by`) so it
        never needs a composite index. Capped at 50 docs — enough to find the
        min `created_at` in any queue depth this app has actually seen without
        turning into a qa-report-style scan.
        """
        query = (
            self.db.collection(self.COLLECTION)
            .where("status", "==", JobStatus.PENDING.value)
            .select(["created_at"])
            .limit(50)
        )
        docs = await query.get()
        if not docs:
            return None

        oldest: datetime | None = None
        for doc in docs:
            data = doc.to_dict() or {}
            created_at = data.get("created_at")
            if created_at is None:
                continue
            if isinstance(created_at, str):
                created_at = datetime.fromisoformat(created_at)
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            if oldest is None or created_at < oldest:
                oldest = created_at

        if oldest is None:
            return None
        return max(0.0, (datetime.now(timezone.utc) - oldest).total_seconds())

    async def get_project_jobs(
        self,
        project_id: str,
        status_filter: list[JobStatus] | None = None,
        limit: int = 50,
    ) -> list[JobDocument]:
        """
        Get jobs for a project.

        Args:
            project_id: The project ID
            status_filter: Optional list of statuses to filter by
            limit: Maximum number of jobs to return

        Returns:
            List of JobDocuments
        """
        query = self.db.collection(self.COLLECTION).where(
            "project_id", "==", project_id
        )

        if status_filter:
            status_values = [s.value for s in status_filter]
            query = query.where("status", "in", status_values)

        query = query.order_by("created_at", direction=firestore.Query.DESCENDING)
        query = query.limit(limit)

        docs = await query.get()
        return [JobDocument(**doc.to_dict()) for doc in docs]

    async def aggregate_qa_reports(
        self,
        start: datetime,
        end: datetime,
        job_type: str | None = None,
        scan_limit: int = 5000,
    ) -> dict:
        """Roll up non-blocking `qa_report` results across completed jobs (#657, path A).

        Feeds the measure-first gate on the reroll harness (#664): reports the
        per-rule violation rate so we know which deterministic rules fire often
        enough to justify wiring reroll (`qa_reroll.REROLL_RULES`).

        Scans the most-recent ``scan_limit`` jobs by ``created_at`` (single-field
        index — no composite index required), then filters status/type/window in
        memory. For a busy pipeline over a wide window, raise ``scan_limit``.

        Returns the rollup produced by ``app.core.qa_rollup.rollup_qa_reports``:
        ``window``, ``jobs_scanned``, ``jobs_with_report``, ``repaired_total``
        and a ``rules`` list (per job_type × rule item, sorted by fail_rate desc).
        """
        query = (
            self.db.collection(self.COLLECTION)
            .select(_QA_ROLLUP_FIELDS)
            .order_by("created_at", direction=firestore.Query.DESCENDING)
            .limit(scan_limit)
        )
        docs = await query.get()
        job_dicts = [doc.to_dict() or {} for doc in docs]
        return rollup_qa_reports(job_dicts, start, end, job_type)

    async def aggregate_judge_reports(
        self,
        start: datetime,
        end: datetime,
        gate: str | None = None,
        scan_limit: int = 5000,
    ) -> dict:
        """Roll up Path B judge-gate verdicts across recent jobs (#672, #683).

        Sibling of `aggregate_qa_reports` for the judge side. Feeds the
        calibration loop: measuring judge-vs-human agreement, tuning sample
        rates, and deciding which judges to trust, the same way path A's
        rollup does for deterministic rules.

        Judge verdicts live at `job_queue/{job_id}/eval_scores/judge_{gate}`
        (`write_judge_verdict`), one subcollection per job rather than a flat
        collection. Two ways to read that back:

          1. `collection_group("eval_scores")` — a single query across every
             job's subcollection. Cheaper in reads, but the `eval_scores`
             subcollection name is shared with the unrelated live-eval docs
             (`schema_validation`, `llm_judge`), and any collection-group
             query needs its indexed field(s) explicitly enabled for
             collection-group scope in the Firestore console (a one-time
             manual step, not auto-created like top-level indexes).
          2. Scan recent jobs by `created_at` (already single-field indexed,
             same as `aggregate_qa_reports`), then fetch each job's
             `eval_scores` subcollection directly by parent reference — no
             index of any kind required, since subcollection reads under a
             known document path never need one.

        This follows (2), the same index-dodging strategy as
        `aggregate_qa_reports`, to avoid introducing any new Firestore index
        requirement. Trade-off: `scan_limit` job reads plus one subcollection
        read per job (fetched concurrently), so for a busy pipeline over a
        wide window, raise `scan_limit` — and if judge-verdict volume grows
        enough that this gets expensive, switch to (1) and provision the
        collection-group index.

        Only docs whose id starts with `judge_` (i.e. carry a `gate` field)
        are treated as judge verdicts; `schema_validation`/`llm_judge` live-eval
        docs in the same subcollection are ignored.

        Also fetches each job's `human_review` subcollection (#682) by the
        same parent-reference walk — no new Firestore index, since
        subcollection reads under a known document path never need one — and
        joins each flagged verdict to its human decision (keyed by `gate`,
        the `human_review` doc id) so the rollup can compute judge-vs-human
        agreement (#695). This doubles the per-job reads on top of (2)'s
        existing `scan_limit` job scan; raise `scan_limit` accordingly for a
        busy pipeline over a wide window.

        Returns the rollup produced by
        `app.core.judge_rollup.rollup_judge_verdicts`: `window`,
        `verdicts_scanned`, and a `gates` list (per job_type x gate, sorted by
        `fire_rate` descending, each carrying `reviewed`/`released`/
        `acknowledged`/`regenerate_requested`/`false_positive_rate`/
        `review_coverage`).
        """
        query = (
            self.db.collection(self.COLLECTION)
            .select(_JUDGE_ROLLUP_FIELDS)
            .order_by("created_at", direction=firestore.Query.DESCENDING)
            .limit(scan_limit)
        )
        job_docs = await query.get()

        semaphore = asyncio.Semaphore(_JUDGE_ROLLUP_CONCURRENCY)

        async def _fetch_verdicts(job_doc) -> list[dict]:
            data = job_doc.to_dict() or {}
            job_type = data.get("type") or "unknown"
            async with semaphore:
                eval_docs, human_docs = await asyncio.gather(
                    job_doc.reference.collection("eval_scores").get(),
                    job_doc.reference.collection("human_review").get(),
                )
            human_by_gate = {d.id: (d.to_dict() or {}) for d in human_docs}
            out = []
            for eval_doc in eval_docs:
                if not eval_doc.id.startswith("judge_"):
                    continue
                entry = eval_doc.to_dict() or {}
                entry["job_type"] = job_type
                human_review = human_by_gate.get(entry.get("gate"))
                if human_review:
                    entry["human_decision"] = human_review.get("decision")
                out.append(entry)
            return out

        results = await asyncio.gather(*(_fetch_verdicts(doc) for doc in job_docs))
        entries = [entry for sub in results for entry in sub]
        return rollup_judge_verdicts(entries, start, end, gate)

    async def move_to_dlq(
        self,
        job_id: str,
        error_code: str,
        error_message: str,
        failure_history: list[dict],
    ) -> None:
        """
        Move a failed job to the dead letter queue.

        Args:
            job_id: The job ID
            error_code: Final error code
            error_message: Final error message
            failure_history: List of all failure attempts
        """
        job = await self.get_job(job_id)
        if not job:
            return

        dlq_id = str(uuid.uuid4())
        dlq_doc = {
            "id": dlq_id,
            "original_job_id": job_id,
            "project_id": job.project_id,
            "scene_index": job.scene_index,
            "clip_index": job.clip_index,
            "original_request": {
                "prompt": job.prompt,
                "image_url": job.image_url,
                "duration": job.duration,
                "aspect_ratio": job.aspect_ratio,
                "provider_id": job.provider_id,
            },
            "final_error_code": error_code,
            "final_error_message": error_message,
            "total_attempts": job.retry_count + 1,
            "failure_history": failure_history,
            "status": "pending",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        await self.db.collection(self.DLQ_COLLECTION).document(dlq_id).set(dlq_doc)
        logger.warning(f"Job {job_id} moved to DLQ as {dlq_id}")

    async def _rc3_provenance(self, request: Rc3ScriptJobSubmitRequest) -> dict[str, Any] | None:
        """Step 3 M1 H-1: the run's source as the server fixes it (``JobDocument.rc3_provenance``), or None, in which case
        the run is never bound.

        The page only names a conversion (the applied story's ``batchJobId``, a field clients can write until blocker B).
        That counts only when the job is a completed ID-converter batch of this very project that carries a well-formed
        record of the original it read (``rc3_original``, which the conversion worker writes; ``rc3_original_problem``). The record is copied from that job's own document and the text's digest is computed
        here from the submitted text: nothing comes from the page beyond the name, nor from ``idConverter/data`` or the
        run document. Any doubt gives None, never a refusal: the submit goes ahead as it did before H-1.
        """
        conversion_id = request.conversion_job_id
        if not isinstance(conversion_id, str) or not conversion_id:
            return None
        if len(conversion_id) > 128 or "/" in conversion_id:
            logger.warning(f"[RC3-SCRIPT] project {request.project_id}: the named conversion is not a job ID; "
                           "the run will not be bound")
            return None
        try:
            conversion = await self.get_job(conversion_id)
        except Exception:
            logger.warning(f"[RC3-SCRIPT] project {request.project_id}: conversion {conversion_id} could not be read; "
                           "the run will not be bound", exc_info=True)
            return None
        original = getattr(conversion, "rc3_original", None)
        if conversion is None:
            why = "no such job"
        elif conversion.id != conversion_id:
            why = "the job document is another job's"
        elif conversion.project_id != request.project_id:
            why = "another project's job"
        elif conversion.type != JobType.ID_CONVERTER_BATCH:
            why = "not a conversion"
        elif conversion.status != JobStatus.COMPLETED:
            why = f"not finished ({conversion.status})"
        else:
            # Review of H-1, M-2: the record is copied onto the run's job document, so it must be exactly what the
            # conversion worker writes (U3's own check). Anything else could not be stored or serialised there and would
            # fail the submit; it is not used instead.
            problem = rc3_original_problem(original)
            why = f"its record has {problem}" if problem else None
        if why:
            logger.warning(f"[RC3-SCRIPT] project {request.project_id}: conversion {conversion_id}: {why}; "
                           "the run will not be bound")
            return None
        return {
            "conversionJobId": conversion_id,
            "original": copy.deepcopy(original),
            "textDigest": hashlib.sha256(request.text.encode("utf-8")).hexdigest(),
        }

    async def create_rc3_script_job(
        self,
        request: Rc3ScriptJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """Create an RC3 story-understanding + script job (#980).

        The job id is also the run id: the run doc is
        ``projects/{projectId}/rc3Runs/{jobId}``, created here as ``running`` so the page
        shows the run before a worker picks it up.
        """
        # Audit RC3-03: stamp the applied story's revision on the run; refuse a page that read an earlier one.
        current_revision = await _applied_source_revision(request.project_id)
        if request.source_revision and current_revision and request.source_revision != current_revision:
            raise Rc3ScriptRefused(
                "source_changed",
                "The story changed after this page loaded. Reload the page to write the script from the current story.",
            )
        # Audit F4: a page that loaded its text before the story changed still reads the revision live, so the text
        # itself must be the current part's (or the chapter's).
        known, current_digests = await _rc3_current_source_digests(request.project_id, request.part_index)
        if known and hashlib.sha256(request.text.encode("utf-8")).hexdigest() not in current_digests:
            raise Rc3ScriptRefused(
                "source_changed",
                "The story's text changed after this page loaded. Reload the page to write the script from the "
                "current story.",
            )
        # Audit N3: a new story being prepared has no parts or chapter yet, so the text cannot be checked; it may be the
        # previous story's (a page that missed the change). No paid script from it: wait until the story is prepared.
        if not known and await _story_being_prepared(request.project_id):
            raise Rc3ScriptRefused(
                "source_preparing",
                "The new story is still being prepared. Write the script again when it's ready.",
            )

        # Step 3 M1 H-1: what U3 may bind this run against, fixed now (None: never bound).
        provenance = await self._rc3_provenance(request)

        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        from app.services.s3 import upload_text_object as _upload_text

        text_s3_key = f"rc3/{request.project_id}/{job_id}/source.txt"
        await _upload_text(text_s3_key, request.text)

        job = JobDocument(
            id=job_id,
            type=JobType.RC3_SCRIPT,
            project_id=request.project_id,
            scene_index=0,
            clip_index=0,
            provider_id="gemini",
            prompt="",
            aspect_ratio="",
            api_key_hash=hash_api_key(None),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            part_index=request.part_index,
            rc3_text_s3_key=text_s3_key,
            rc3_brief=request.brief,
            rc3_provenance=provenance,
            llm_provider=request.llm_provider,
            max_retries=1,
            correlation_id=current_correlation_id(),
        )

        await self._job_ref(job_id).set(job.model_dump(mode="json"))
        await get_rc3_run_service().create_run(
            request.project_id,
            job_id,
            {
                "status": "running",
                "source": {
                    "partIndex": request.part_index,
                    "textDigest": hashlib.sha256(request.text.encode("utf-8")).hexdigest(),
                    "paragraphCount": None,
                    # Audit RC3-03: which applied story the run was written from (None for older projects).
                    "sourceRevision": current_revision,
                },
                "brief": request.brief,
                "model": None,
                "storyPack": None,
                "storyIssues": [],
                "script": None,
                "scriptIssues": [],
                "checkErrors": [],
                "views": None,
                "approval": None,
                "calls": [],
                "error": None,
                "jobId": job_id,
                "createdBy": user_id,
            },
        )
        logger.info(f"Created RC3 script job {job_id} for project {request.project_id}")
        return job

    async def create_rc3_direction_job(
        self,
        request: Rc3DirectionJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """Create an RC3 direction (03) job on an approved run (#981).

        Refuses unless the run's ``approval.scriptDigest`` equals ``views.scriptDigest``
        (the same rule the page applies). Reads the project's sheets, snapshots the asset
        list, and creates the direction doc ``running`` under the run; the job id is the
        direction id.
        """
        runs = get_rc3_run_service()
        run = await runs.get_run(request.project_id, request.run_id)
        if not run:
            raise Rc3DirectionRefused("run_not_found", f"RC3 run {request.run_id} not found")
        script_digest = (run.get("views") or {}).get("scriptDigest")
        approval = run.get("approval") or {}
        if (
            not run.get("script")
            or not script_digest
            or approval.get("scriptDigest") != script_digest
        ):
            raise Rc3DirectionRefused(
                "script_not_approved", "The run's script is not approved (or changed since)"
            )
        from app.core import rc3_direction, rc3_direction_editor, rc3_direction_reading, rc3_script

        from app.core import rc3_workflow

        if run.get("checkErrors") and not rc3_workflow.approval_is_clean(run):
            raise Rc3DirectionRefused(
                "script_checks_failed",
                "The run's script fails its checks: " + rc3_script.check_error_message(run),
            )

        # Audit RC3-03: never a paid direction from a script of an earlier story, whatever the page showed. A run the
        # check cannot place (no record, unreadable) goes through, as before.
        source, why = await _script_source_match(request.project_id, run)
        if source == "outdated":
            # UX follow-up (21 Nov): a glossary-only change is named as such, not "an earlier story".
            raise Rc3DirectionRefused(
                "script_source_outdated",
                "The story's glossary changed after this script was written (glossary_changed). Write the script "
                "again with the current glossary."
                if why == "glossary_changed"
                else f"The script was written from an earlier story ({why}). Write it again from the current story.",
            )

        # #999 D11: the snapshot offers every drawn glossary item, so the PD can hand-add an
        # item no beat reaches. The glossary read is fail-open: an error or no doc means no
        # items (the snapshot is then exactly as before), never a refused direction.
        # ``missing`` still follows the run's stored paragraph match only (D8).
        item_refs = run.get("sourceItemRefs")
        items: list[str] = []
        try:
            glossary_doc = await get_id_converter_service().get_data(request.project_id)
            items = rc3_script.glossary_item_ids((glossary_doc or {}).get("glossary"))
        except Exception:
            logger.warning(
                f"RC3 direction: could not read the glossary for project "
                f"{request.project_id}; snapshot has no items",
                exc_info=True,
            )
        props = await runs.list_character_props(request.project_id)
        if items:
            props = props + await runs.list_object_props(request.project_id)
        built = rc3_direction.build_assets(
            props,
            await runs.list_backgrounds(request.project_id),
            items,
        )
        # IA F-2: the glossary's ITEM ids tell an item named as a beat actor from a character.
        missing = rc3_direction.missing_entities(run["script"], built["assets"], item_refs, items)
        # #1025: an automatic start waits for the script's characters and places to have
        # sheets. Before the lock claim, so a refusal leaves no lock, job or direction doc;
        # items never hold it (D1) and a manual start is never refused here (R3).
        # Merge of origin/sandbox into integration: checked first, so the refusal carries the lists
        # the page names (#1025 outcome 2) even when no sheet is drawn at all.
        if request.auto:
            blockers = rc3_direction.auto_start_blockers(missing)
            if blockers["characters"] or blockers["locations"]:
                raise Rc3DirectionRefused(
                    "sheets_missing",
                    "The script's characters or places have no sheet yet",
                    missing=blockers,
                )

        # An auto-start waits for the sheets: with none drawn the direction links no sheet to any
        # shot and has to be run again. A manual run is the PD's call and still goes ahead.
        # After #1025 it only holds a script with no character or place to wait for.
        if request.auto and not rc3_direction.any_sheet_drawn(run["script"], built["assets"]):
            raise Rc3DirectionRefused(
                "sheets_missing",
                "No sheet is drawn yet for this script's characters or places; draw them in the "
                "Character step, then run direction",
            )

        # #1023: an auto-start claims its per-version lock last, after every refusal and read.
        lock_key = None
        auto_start = None
        if request.auto:
            lock_key = await self._claim_rc3_auto_start(
                runs,
                request,
                stage="direction",
                upstream_id=request.run_id,
                digest=script_digest,
                existing=await runs.list_directions(request.project_id, request.run_id),
                digest_field="scriptDigest",
                # #1027 S17: a direction that still fits the script covers a re-approval.
                covers=lambda doc: rc3_script.direction_is_current(run, doc),
                refused=Rc3DirectionRefused,
                user_id=user_id,
            )
            auto_start = rc3_auto_start.auto_start_record(request.auto.trigger, approval)

        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        job = JobDocument(
            id=job_id,
            type=JobType.RC3_DIRECTION,
            project_id=request.project_id,
            scene_index=0,
            clip_index=0,
            provider_id="gemini",
            prompt="",
            aspect_ratio="",
            api_key_hash=hash_api_key(None),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            rc3_run_id=request.run_id,
            max_retries=1,
            correlation_id=current_correlation_id(),
        )

        await self._job_ref(job_id).set(job.model_dump(mode="json"))
        await runs.create_direction(
            request.project_id,
            request.run_id,
            job_id,
            {
                "status": "running",
                "scriptDigest": script_digest,
                "model": run.get("model"),
                "assets": built["assets"],
                "assetSources": built["assetSources"],
                "sheetPin": built["sheetPin"],
                # S3-007 (O-8, forward only): only a direction made with both switches on is marked, so only it is
                # ever refused for its pinned image. With either switch off the doc is exactly as before.
                **({rc3_direction.SHEET_PIN_IMAGE_MARK: True} if sheet_pin_enforced() else {}),
                # Step 4 direction reading (forward only): every new direction is marked with the reading version;
                # only a marked direction is directed with the reading and gets the shot rules.
                rc3_direction_reading.MARK: rc3_direction_reading.READING_VERSION,
                # Step 4 editor pass (forward only): only a marked direction is edited by a second call.
                **rc3_direction_editor.mark(),
                "unused": built["unused"],
                "unlinked": built["unlinked"],
                "missing": missing,
                "direction": None,
                "issues": [],
                "checkErrors": [],
                "directionDigest": None,
                "approval": None,
                "calls": [],
                "error": None,
                "jobId": job_id,
                "createdBy": user_id,
                **({"autoStart": auto_start} if auto_start else {}),
            },
        )
        if lock_key:
            await runs.finish_auto_start(request.project_id, request.run_id, lock_key, job_id)
        logger.info(
            f"Created RC3 direction job {job_id} for run {request.run_id} "
            f"in project {request.project_id}"
        )
        return job

    async def _claim_rc3_auto_start(
        self,
        runs: "Rc3RunService",
        request: Any,
        *,
        stage: str,
        upstream_id: str,
        digest: str,
        existing: list[dict],
        digest_field: str,
        refused: type[Exception],
        user_id: str,
        covers: Any = None,
    ) -> str:
        """Claim the one auto-start allowed per upstream version (#1023 S3, S4).

        Returns the lock key once the lock doc is created. Raises ``refused`` with
        ``already_started`` when the lock exists, or ``already_exists`` (lock written
        ``skipped``) when a running or ready doc already covers this version. Callers claim
        after every other refusal, so a refused submit never leaves a lock behind.
        """
        key = rc3_auto_start.lock_key(stage, upstream_id, digest)  # type: ignore[arg-type]
        claimed = await runs.claim_auto_start(
            request.project_id,
            request.run_id,
            key,
            {
                "stage": stage,
                "trigger": request.auto.trigger,
                "upstreamId": upstream_id,
                "upstreamDigest": digest,
                "jobId": None,
                "status": "started",
                "createdBy": user_id,
            },
        )
        if not claimed:
            lock = await runs.get_auto_start(request.project_id, request.run_id, key) or {}
            raise refused(
                "already_started",
                f"The {stage} was already auto-started for this version",
                job_id=lock.get("jobId"),
            )
        blocker = rc3_auto_start.blocking_doc(existing, digest_field, digest, covers)
        if blocker:
            blocker_id = blocker.get("jobId") or blocker.get("id")
            await runs.finish_auto_start(
                request.project_id, request.run_id, key, blocker_id, status="skipped"
            )
            raise refused(
                "already_exists",
                f"A {stage} already covers this version",
                job_id=blocker_id,
            )
        return key

    def _rc3_job(
        self, job_type: JobType, request: Any, user_id: str, **fields: Any
    ) -> JobDocument:
        now = datetime.now(timezone.utc)
        return JobDocument(
            id=str(uuid.uuid4()),
            type=job_type,
            project_id=request.project_id,
            scene_index=0,
            clip_index=0,
            provider_id="gemini",
            prompt="",
            aspect_ratio="",
            api_key_hash=hash_api_key(None),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            rc3_run_id=request.run_id,
            rc3_direction_id=request.direction_id,
            max_retries=1,
            correlation_id=current_correlation_id(),
            **fields,
        )

    LIVE_FRAME = ("queued", "drawing")
    FRAME_JOB_LOST_AFTER = timedelta(hours=2)  # as rc3_inflight.STUCK_AFTER; a keyframe takes minutes
    DONE_JOB = (JobStatus.COMPLETED.value, JobStatus.FAILED.value, JobStatus.CANCELLED.value)

    @staticmethod
    def refuse_drawn(frame: dict | None) -> None:
        """A first drawing never replaces a picture: only a person's own redraw does."""
        if frame and frame.get("imageKey"):
            raise Rc3StoryboardRefused("frame_drawn", "This shot already has a picture")

    async def _claim_frame(
        self, frame_ref: DocumentReference, job: JobDocument, frame_fields: dict, only_undrawn: bool = False
    ) -> None:
        """Audit P2.3 (PERF-13): create the job and queue the frame in one transaction, refusing a
        frame that a live job already holds. A frame held by a missing or finished job is free.
        ``only_undrawn``: also refuse a frame that got its picture meanwhile. A frame that does not exist yet
        is created, not set, so a second claim made at the same moment fails instead of replacing the first."""
        job_ref = self._job_ref(job.id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> None:
            snapshot = await frame_ref.get(transaction=transaction)
            current = (snapshot.to_dict() or {}) if snapshot.exists else {}
            holder_job = None
            if self.frame_holder(current, job.id):
                held = await self._job_ref(current["jobId"]).get(transaction=transaction)
                holder_job = (held.to_dict() or {}) if held.exists else None
            if self.frame_is_held(current, holder_job, job.id):
                raise Rc3StoryboardRefused("frame_drawing", "This shot is already queued or being drawn")
            if only_undrawn:
                self.refuse_drawn(current)
            transaction.set(job_ref, job.model_dump(mode="json"))
            if snapshot.exists:
                transaction.set(frame_ref, frame_fields, merge=True)
            else:
                transaction.create(frame_ref, frame_fields)

        try:
            await _txn(transaction)
        except AlreadyExists as exc:
            raise Rc3StoryboardRefused("frame_drawing", "This shot is already queued or being drawn") from exc

    @classmethod
    def job_is_live(cls, job: dict | None, now: datetime | None = None) -> bool:
        """Whether a frame job still holds its frame: it exists, is not finished, and is not lost. A job whose worker
        died stays unfinished for ever when nothing reaps it (``rc3_durable_runtime_enabled`` off), so one that has not
        moved for ``FRAME_JOB_LOST_AFTER`` holds nothing: its shot can be drawn again. A worker under a lease moves its
        job at every heartbeat."""
        if not job or job.get("status") in cls.DONE_JOB:
            return False
        moved = job.get("updated_at") or job.get("created_at")
        if isinstance(moved, str):
            try:
                moved = datetime.fromisoformat(moved.replace("Z", "+00:00"))
            except ValueError:
                return True
        if not isinstance(moved, datetime):
            return True
        moved = moved if moved.tzinfo else moved.replace(tzinfo=timezone.utc)
        return moved >= (now or datetime.now(timezone.utc)) - cls.FRAME_JOB_LOST_AFTER

    async def frame_job_is_live(self, job_id: str) -> bool:
        """Whether this job still holds its frame, read now."""
        snapshot = await self._job_ref(job_id).get()
        return self.job_is_live((snapshot.to_dict() or {}) if snapshot.exists else None)

    @classmethod
    def frame_holder(cls, frame: dict, job_id: str) -> bool:
        """The frame is queued or drawing for another job, whose doc must then be read."""
        holder = frame.get("jobId")
        return frame.get("status") in cls.LIVE_FRAME and bool(holder) and holder != job_id

    @classmethod
    def frame_is_held(cls, frame: dict, holder_job: dict | None, job_id: str) -> bool:
        """Audit P2.3 (PERF-13): a live job holds the frame; a missing, finished or lost one does not."""
        return cls.frame_holder(frame, job_id) and cls.job_is_live(holder_job)

    FRAME_RUN, FRAME_DRAWN, FRAME_SKIP = "run", "drawn", "skip"  # what ``begin_frame_job`` answers

    async def begin_frame_job(self, job_id: str) -> str:
        """The worker takes a delivered frame job, once: ``pending`` becomes ``preparing`` in one transaction
        (``run``). ``skip`` when there is nothing to run: the job was taken by another delivery, has ended, or its frame
        is another job's now (a lost job whose shot was started again; it is ended here). A queue can deliver a message
        twice, and each run is a paid picture. A retry the runtime schedules puts the job back to ``pending`` first; when
        its worker died after the picture was stored, that picture is the job's result: the job is completed here, once
        (``drawn``), and only its chain is left to go on. A job that does not exist is left to its handler."""
        job_ref = self._job_ref(job_id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> str:
            snapshot = await job_ref.get(transaction=transaction)
            if not snapshot.exists:
                return self.FRAME_RUN
            job = snapshot.to_dict() or {}
            if job.get("status") != JobStatus.PENDING.value:
                return self.FRAME_SKIP
            path = [job.get(k) for k in ("project_id", "rc3_run_id", "rc3_direction_id", "rc3_storyboard_id",
                                         "rc3_shot_id")]
            stamp = datetime.now(timezone.utc).isoformat()
            if all(path):
                snapshot = await get_rc3_run_service()._frame_ref(*path).get(transaction=transaction)
                frame = (snapshot.to_dict() or {}) if snapshot.exists else {}
                owner = frame.get("jobId")
                if owner and owner != job_id:
                    transaction.update(job_ref, {
                        "status": JobStatus.FAILED.value, "error_code": "invalid_request", "error_retryable": False,
                        "error_message": "Another job draws this shot now", "updated_at": stamp, "completed_at": stamp})
                    return self.FRAME_SKIP
                if frame.get("status") == "done" and str(frame.get("imageKey") or "").endswith(f"/{job_id}.png"):
                    transaction.update(job_ref, {"status": JobStatus.COMPLETED.value, "updated_at": stamp,
                                                 "completed_at": stamp})
                    return self.FRAME_DRAWN
            transaction.update(job_ref, {"status": JobStatus.PREPARING.value, "updated_at": stamp})
            return self.FRAME_RUN

        taken = await _txn(transaction)
        if taken != self.FRAME_RUN:
            logger.info(f"[RC3-FRAME] job {job_id} is not run ({taken}): it was taken, has ended, lost its frame, or "
                        "its picture is stored")
        return taken

    async def end_unstarted_job(self, job_id: str, message: str) -> bool:
        """Fail a job that could not be queued, only while no worker has taken it. False when one has: the queue took the
        message although it answered with an error, and the job runs."""
        job_ref = self._job_ref(job_id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> bool:
            snapshot = await job_ref.get(transaction=transaction)
            if not snapshot.exists or (snapshot.to_dict() or {}).get("status") != JobStatus.PENDING.value:
                return False
            stamp = datetime.now(timezone.utc).isoformat()
            transaction.update(job_ref, {"status": JobStatus.FAILED.value, "error_code": "internal_error",
                                         "error_message": message, "error_retryable": False, "updated_at": stamp,
                                         "completed_at": stamp})
            return True

        return await _txn(transaction)

    async def create_rc3_storyboard_job(
        self,
        request: Rc3StoryboardJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """Create an RC3 storyboard (05) job on an approved direction (#982).

        Refuses unless the direction's ``approval.directionDigest`` equals its
        ``directionDigest`` (the rule the page applies). Reads A's ``imageGen/settings`` and
        the project doc for the image style and aspect (read only) and creates the
        storyboard doc ``running``; the job id is the storyboard id.
        """
        from app.core import rc3_direction, rc3_storyboard

        runs = get_rc3_run_service()
        run = await runs.get_run(request.project_id, request.run_id)
        if not run:
            raise Rc3StoryboardRefused("run_not_found", f"RC3 run {request.run_id} not found")
        direction = await runs.get_direction(
            request.project_id, request.run_id, request.direction_id
        )
        if not direction:
            raise Rc3StoryboardRefused(
                "direction_not_found", f"RC3 direction {request.direction_id} not found"
            )
        digest = direction.get("directionDigest")
        approval = direction.get("approval") or {}
        if (
            not direction.get("direction")
            or not digest
            or approval.get("directionDigest") != digest
        ):
            raise Rc3StoryboardRefused(
                "direction_not_approved", "The direction is not approved (or changed since)"
            )
        from app.core import rc3_workflow

        # Audit P0.3 (UX-04): the direction was never re-checked; an approval with errors
        # stands only when each error was overridden with a reason.
        if not rc3_workflow.approval_is_clean(direction):
            raise Rc3StoryboardRefused(
                "direction_checks_failed",
                "The direction fails its checks: " + ", ".join(direction.get("checkErrors") or []),
            )
        _refuse_stale_direction(run, direction)
        _refuse_unapproved_staging(direction)
        await _refuse_stale_sheets(runs, request.project_id, direction)
        await _refuse_stale_step3(runs, request.project_id, request.run_id, request.direction_id, direction)
        # #1027 S3 (block): a shot written from beat text that has since changed waits for the PD
        # to edit, reset or keep it. Audit: 52.8% sandbox / 65.5% prod of shots echo their beats.
        noted = rc3_direction.beats_changed(direction, run.get("script") or {})
        if noted:
            raise Rc3StoryboardRefused(
                "shot_input_changed",
                "The script changed after these shots were written; edit, reset or keep them: "
                + ", ".join(noted),
            )

        image_settings = rc3_storyboard.resolve_image_settings(
            await runs.get_image_gen_settings(request.project_id),
            await runs.get_project(request.project_id),
            run.get("brief"),
            request.project_style,
            art_style=await runs.get_rc3_art_style(request.project_id),
        )
        # #1023: an auto-start claims its per-version lock last, after every refusal and read.
        lock_key = None
        auto_start = None
        if request.auto:
            lock_key = await self._claim_rc3_auto_start(
                runs,
                request,
                stage="storyboard",
                upstream_id=request.direction_id,
                digest=digest,
                existing=await runs.list_storyboards(
                    request.project_id, request.run_id, request.direction_id
                ),
                digest_field="directionDigest",
                # #1027 S17: a storyboard that still fits the direction covers a re-approval.
                covers=lambda doc: rc3_direction.storyboard_is_current(direction, doc),
                refused=Rc3StoryboardRefused,
                user_id=user_id,
            )
            auto_start = rc3_auto_start.auto_start_record(request.auto.trigger, approval)

        job = self._rc3_job(JobType.RC3_STORYBOARD, request, user_id)
        await self._job_ref(job.id).set(job.model_dump(mode="json"))
        await runs.create_storyboard(
            request.project_id,
            request.run_id,
            request.direction_id,
            job.id,
            {
                "status": "running",
                "directionDigest": digest,
                "model": run.get("model"),
                "providerProfile": rc3_storyboard.image_provider_profile(
                    image_settings["aspectRatio"]
                ),
                "imageSettings": image_settings,
                "storyboard": None,
                "issues": [],
                "checkErrors": [],
                "storyboardDigest": None,
                "calls": [],
                "error": None,
                "jobId": job.id,
                "createdBy": user_id,
                **({"autoStart": auto_start} if auto_start else {}),
                # Partial readiness: the person chose to write it with some shots held (read by the handler).
                **({"continueWithHeld": True} if request.continue_with_held else {}),
            },
        )
        if lock_key:
            await runs.finish_auto_start(request.project_id, request.run_id, lock_key, job.id)
        logger.info(
            f"Created RC3 storyboard job {job.id} for direction {request.direction_id} "
            f"in run {request.run_id}"
        )
        return job

    async def create_rc3_frame_job(
        self,
        request: Rc3FrameJobSubmitRequest,
        user_id: str,
        auto_redraw: dict | None = None,
    ) -> JobDocument:
        """Create a job that draws one RC3 shot's first frame (#982).

        Refuses unless the storyboard is ``ready`` with no check errors, the shot is one of
        its frames, and the frame is not being drawn. Upserts the frame doc ``queued`` (its
        ``approval`` is never touched); the job id is recorded on it.

        Audit P2.3 (PERF-13): the check and the claim are one transaction, and a frame ``queued`` or
        ``drawing`` for a job that is still live refuses, so a double click or two people starting at once
        cannot buy two draws (always, whatever ``RC3_QA_CALIBRATION_ENABLED`` says). ``auto_redraw``
        (``{of, corrections}``) is the vision check's own redraw: the corrections ride on the job, not on the frame.
        """
        from app.core import rc3_storyboard

        runs = get_rc3_run_service()
        args = (request.project_id, request.run_id, request.direction_id)
        run, direction, storyboard, order = await _refuse_frame_change(
            runs, request.project_id, request.run_id, request.direction_id,
            request.storyboard_id, request.shot_id, drawing=True,
        )
        shots = (direction.get("direction") or {}).get("shots") or []
        existing = await runs.get_frame(*args, request.storyboard_id, request.shot_id)
        if request.only_undrawn:
            self.refuse_drawn(existing)
        if (
            settings.rc3_neighbour_redraw_enabled and not auto_redraw and not request.chain
            and not request.redraw_following and existing and existing.get("imageKey")
        ):
            # R-2 neighbour lock: the PD's redraw is sent its neighbours, so it waits while one of them is being drawn.
            # The storyboard's own queue, a redraw chain and the check's redraws are never held here.
            from app.services import rc3_neighbours

            drawing = await rc3_neighbours.busy_neighbours(
                runs, (*args, request.storyboard_id), direction, request.shot_id, live=self.frame_job_is_live
            )
            if drawing:
                raise Rc3StoryboardRefused(
                    "neighbour_drawing",
                    f"Shot {', '.join(drawing)} next to this one is being drawn; redraw this shot when it is done",
                )

        job = self._rc3_job(
            JobType.RC3_FRAME,
            request,
            user_id,
            rc3_storyboard_id=request.storyboard_id,
            rc3_shot_id=request.shot_id,
            rc3_chain=request.chain or request.redraw_following,
            rc3_chain_redraw=request.redraw_following,
            **(
                {"rc3_qa_correction": list(auto_redraw.get("corrections") or []),
                 "rc3_auto_redraw_of": auto_redraw.get("of")}
                if auto_redraw
                else {}
            ),
        )
        # #1019 S2: the frame is still `done` here, so `prompt` is the text of its image. Once
        # it is `queued` that is no longer known (a failed draw leaves a `prompt` that never
        # became an image), so record the image's text now, only when the frame has none.
        snapshot = (
            rc3_storyboard.image_prompt_snapshot(existing) if existing and existing.get("imagePrompt") is None else None
        )
        frame_fields = {
            **({"imagePrompt": snapshot} if snapshot is not None else {}),
            "order": order,
            "status": "queued",
            "missing": rc3_storyboard.missing_for_shot(
                shots[order], run.get("script") or {}, direction.get("assets") or []
            ),
            "jobId": job.id,
            "error": None,
            # It waits for nothing any more: not for the shot before it, and not for its facts.
            **({"waitingFor": None} if existing and existing.get("waitingFor") else {}),
        }
        await self._claim_frame(
            runs._frame_ref(*args, request.storyboard_id, request.shot_id), job, frame_fields,
            only_undrawn=request.only_undrawn,
        )
        logger.info(
            f"Created RC3 frame job {job.id} for shot {request.shot_id} "
            f"of storyboard {request.storyboard_id}"
        )
        return job

    async def create_rc3_video_request_job(
        self,
        request: Rc3VideoRequestJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """Create an RC3 video request (06) job on an approved storyboard (#983).

        Refuses unless every frame is approved against the storyboard's digest and the cap
        is a positive number. Reads A's ``storyboard/video`` doc and the project doc for the
        aspect (read only) and creates the plan doc ``running``; the job id is the plan id.
        """
        from app.core import rc3_video, rc4_staging_versions
        from app.services import rc3_places

        runs = get_rc3_run_service()
        args = (request.project_id, request.run_id, request.direction_id)
        run = await runs.get_run(request.project_id, request.run_id)
        direction = await runs.get_direction(*args)
        if not run or not direction:
            raise Rc3StoryboardRefused(
                "direction_not_found", f"RC3 direction {request.direction_id} not found"
            )
        _refuse_stale_direction(run, direction)
        _refuse_unapproved_staging(direction)
        await _refuse_stale_sheets(runs, request.project_id, direction)
        await _refuse_stale_step3(runs, request.project_id, request.run_id, request.direction_id, direction)
        storyboard = await runs.get_storyboard(*args, request.storyboard_id)
        if not storyboard:
            raise Rc3StoryboardRefused(
                "storyboard_not_found", f"RC3 storyboard {request.storyboard_id} not found"
            )
        _refuse_stale_storyboard(direction, storyboard)
        budget = request.budget_usd
        if not math.isfinite(budget) or budget <= 0:
            raise Rc3StoryboardRefused("budget_unset", "The cost cap must be a positive number")
        frames = await runs.list_frames(*args, request.storyboard_id)
        sources = await live_asset_sources(runs, request.project_id, direction)
        doubles_only = await rc3_places.doubles_only_images(runs, request.project_id, frames)
        staged = rc4_staging_versions.staged(direction)
        if not rc3_video.storyboard_approved(storyboard, frames, sources, doubles_only=doubles_only, staged=staged):
            raise _storyboard_not_approved(
                "Every frame must be approved before a video plan", storyboard, frames, sources, doubles_only, staged
            )

        aspect = rc3_video.resolve_aspect(
            await runs.get_video_doc(request.project_id),
            await runs.get_project(request.project_id),
        )
        # #1023: an auto-start claims its per-version lock last, after every refusal and read.
        lock_key = None
        auto_start = None
        if request.auto:
            lock_key = await self._claim_rc3_auto_start(
                runs,
                request,
                stage="plan",
                upstream_id=request.storyboard_id,
                digest=storyboard.get("storyboardDigest"),
                existing=await runs.list_video_plans(*args, request.storyboard_id),
                digest_field="storyboardDigest",
                refused=Rc3StoryboardRefused,
                user_id=user_id,
                # #1026 S10: a plan that still fits the storyboard covers a re-approval.
                covers=lambda plan: rc3_video.plan_is_current(plan, storyboard),
            )
            auto_start = rc3_auto_start.auto_start_record(
                request.auto.trigger, rc3_auto_start.latest_frame_approval(frames)
            )
        job = self._rc3_job(
            JobType.RC3_VIDEO_REQUEST,
            request,
            user_id,
            rc3_storyboard_id=request.storyboard_id,
        )
        job.rc3_plan_id = job.id
        await self._job_ref(job.id).set(job.model_dump(mode="json"))
        await runs.create_video_plan(
            *args,
            request.storyboard_id,
            job.id,
            {
                "status": "running",
                "model": run.get("model"),
                "budgetUsd": budget,
                "aspectRatio": aspect,
                "frameAspectRatio": (storyboard.get("imageSettings") or {}).get("aspectRatio"),
                "storyboardDigest": storyboard.get("storyboardDigest"),
                # #1026 S1: every shot's frame text; a later frame edit shows as a per-shot note.
                "framePrompts": rc3_video.plan_frame_prompts(storyboard),
                "directionDigest": direction.get("directionDigest"),
                "plan": None,
                "brief": None,
                "planChecks": [],
                "waived": [],
                "totalSec": None,
                "targetSec": None,
                "generation": None,
                "issues": [],
                "calls": [],
                "error": None,
                "jobId": job.id,
                "createdBy": user_id,
                **({"autoStart": auto_start} if auto_start else {}),
            },
        )
        if lock_key:
            await runs.finish_auto_start(request.project_id, request.run_id, lock_key, job.id)
        # The run keeps its last cap so the page can pre-fill it and auto-start (#1023 S6).
        await runs.update_run(request.project_id, request.run_id, {"lastBudgetUsd": budget})
        logger.info(
            f"Created RC3 video request job {job.id} for storyboard {request.storyboard_id} "
            f"in run {request.run_id}"
        )
        return job

    async def create_rc3_clip_job(
        self,
        request: Rc3ClipJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """Create a job that generates one RC3 shot's silent clip (#983).

        Refuses unless the plan is ``ready`` and current (``plan_is_current``, #1026),
        every frame is still approved, the shot is in the plan and its clip is not in flight.
        Refuses ``frame_text_changed`` for a shot whose frame text moved since its prompt was
        written (#1026 S9); a chain skips such shots.
        Upserts the clip doc ``queued``; with ``chain`` the plan's other shots from this one
        on that have no clip yet, or a failed one, are queued too (D8).
        """
        from app.config import get_settings
        from app.core import rc3_video, rc4_approved_clip, rc4_staging_versions
        from app.services import rc3_places

        runs = get_rc3_run_service()
        args = (request.project_id, request.run_id, request.direction_id)
        run = await runs.get_run(request.project_id, request.run_id)
        direction = await runs.get_direction(*args)
        if not run or not direction:
            raise Rc3StoryboardRefused(
                "direction_not_found", f"RC3 direction {request.direction_id} not found"
            )
        _refuse_stale_direction(run, direction)
        _refuse_unapproved_staging(direction)
        await _refuse_stale_sheets(runs, request.project_id, direction)
        await _refuse_stale_step3(runs, request.project_id, request.run_id, request.direction_id, direction)
        storyboard = await runs.get_storyboard(*args, request.storyboard_id)
        if not storyboard:
            raise Rc3StoryboardRefused(
                "storyboard_not_found", f"RC3 storyboard {request.storyboard_id} not found"
            )
        _refuse_stale_storyboard(direction, storyboard)
        plan_doc = await runs.get_video_plan(*args, request.storyboard_id, request.plan_id)
        if not plan_doc:
            raise Rc3StoryboardRefused("plan_not_found", f"RC3 video plan {request.plan_id} not found")
        if plan_doc.get("status") != "ready" or not plan_doc.get("plan"):
            raise Rc3StoryboardRefused("plan_not_ready", "The video plan is not ready")
        frames = await runs.list_frames(*args, request.storyboard_id)
        sources = await live_asset_sources(runs, request.project_id, direction)
        doubles_only = await rc3_places.doubles_only_images(runs, request.project_id, frames)
        staged = rc4_staging_versions.staged(direction)
        # Stage 6 (rc4_clip_from_approved_enabled): a clip waits for its own picture and that of the shot it goes straight on from,
        # not for every picture; the final cut still does. None: the rule as before.
        ready = rc4_approved_clip.ready(
            storyboard, frames, sources, doubles_only=doubles_only, staged=staged) if rc4_approved_clip.enabled(get_settings()) else None
        if not rc3_video.plan_is_current(plan_doc, storyboard) or (ready is None and not rc3_video.storyboard_approved(
            storyboard, frames, sources, doubles_only=doubles_only, staged=staged
        )):
            raise _storyboard_not_approved(
                "Every frame must be approved, and the plan current", storyboard, frames, sources, doubles_only, staged
            )

        jobs = plan_doc["plan"]["jobs"]
        shot_ids = [j["shot_ids"][0] for j in jobs]
        if request.shot_id not in shot_ids:
            raise Rc3StoryboardRefused(
                "shot_not_found", f"Shot {request.shot_id} is not in this plan"
            )
        if ready is not None and (waits := rc4_approved_clip.waits_for(plan_doc, request.shot_id, ready)):
            raise Rc3StoryboardRefused(rc4_approved_clip.REFUSED, rc4_approved_clip.waits_message(waits))
        # #1026 S9 (block): a shot whose frame text moved since its prompt was written waits
        # for the PD to edit, reset or keep that prompt. Other shots render normally.
        # #1027 S7: the note names its cause. Frame text alone keeps #1026's code and message; a
        # direction or script cause (06 builds each shot from its direction entry and beats) is
        # ``shot_input_changed``.
        causes = rc3_video.shot_input_changed(plan_doc, storyboard, direction, run.get("script") or {})
        noted = set(causes)
        mine = causes.get(request.shot_id)
        if mine == [rc3_video.CAUSE_FRAME]:
            raise Rc3StoryboardRefused(
                "frame_text_changed",
                "The frame text changed after this prompt was written; edit, reset or keep it",
            )
        if mine:
            what = " and ".join(
                {"frame": "frame text", "direction": "direction shot", "script": "script"}[c]
                for c in mine
            )
            raise Rc3StoryboardRefused(
                "shot_input_changed",
                f"The {what} changed after this prompt was written; edit, reset or keep it",
            )
        clips = {
            c["shotId"]: c
            for c in await runs.list_clips(*args, request.storyboard_id, request.plan_id)
        }
        in_flight = ("submitting", "generating")
        if (clips.get(request.shot_id) or {}).get("status") in in_flight:
            raise Rc3StoryboardRefused("clip_generating", "This shot is already being generated")
        if request.revoice:
            return await self._create_rc3_revoice_job(request, user_id, clips.get(request.shot_id) or {})

        job = self._rc3_job(
            JobType.RC3_CLIP,
            request,
            user_id,
            rc3_storyboard_id=request.storyboard_id,
            rc3_plan_id=request.plan_id,
            rc3_shot_id=request.shot_id,
            rc3_chain=request.chain,
        )
        await self._job_ref(job.id).set(job.model_dump(mode="json"))

        async def queue(order: int, shot_id: str, job_id: str | None) -> None:
            # Batch 9: a shot queued without a job clears the job id of an earlier run (or a
            # claim left behind), so a lane can tell a claimed shot from a waiting one.
            fields = {
                "order": order,
                "jobKey": jobs[order]["job_id"],
                "status": "queued",
                "error": None,
                "jobId": job_id,
            }
            await runs.upsert_clip(
                *args, request.storyboard_id, request.plan_id, shot_id, fields
            )

        start = shot_ids.index(request.shot_id)
        await queue(start, request.shot_id, job.id)
        if request.chain and not request.lane:
            for order in range(start + 1, len(shot_ids)):
                if shot_ids[order] in noted:
                    continue
                if ready is not None and rc4_approved_clip.waits_for(plan_doc, shot_ids[order], ready):
                    continue  # its picture is not ready: the page says so, and the others are made
                existing = clips.get(shot_ids[order])
                if existing is None or existing.get("status") == "failed":
                    await queue(order, shot_ids[order], None)
        logger.info(
            f"Created RC3 clip job {job.id} for shot {request.shot_id} of plan {request.plan_id}"
        )
        return job

    async def _create_rc3_revoice_job(
        self, request: Rc3ClipJobSubmitRequest, user_id: str, clip: dict
    ) -> JobDocument:
        """Audio V5: a clip job that re-voices a finished clip onto its stored raw render.

        The clip stays ``done`` with its video; only its ``revoice`` field tracks the job, so a
        failed re-voice leaves the clip as it was.
        """
        from app.config import get_settings

        if not get_settings().rc3_revoice_enabled:
            raise Rc3StoryboardRefused("revoice_disabled", "Re-voicing is not enabled")
        from app.core.rc3_voice_identity import revoice_source

        # Audit P1.6 (VOX-12): with voice identity on, a clip that shipped silent is its own render.
        if not revoice_source(clip, get_settings().rc3_voice_identity_enabled):
            raise Rc3StoryboardRefused(
                "revoice_unavailable", "Only a finished clip with a stored raw render can be re-voiced"
            )
        if (clip.get("revoice") or {}).get("status") in ("queued", "running"):
            raise Rc3StoryboardRefused("revoice_running", "This line is already being re-voiced")
        reason = (request.revoice_reason or "").strip()[:200] or None
        job = self._rc3_job(
            JobType.RC3_CLIP,
            request,
            user_id,
            rc3_storyboard_id=request.storyboard_id,
            rc3_plan_id=request.plan_id,
            rc3_shot_id=request.shot_id,
            rc3_chain=False,
            rc3_revoice=True,
            rc3_revoice_reason=reason,
        )
        await self._job_ref(job.id).set(job.model_dump(mode="json"))
        await get_rc3_run_service().upsert_clip(
            request.project_id, request.run_id, request.direction_id, request.storyboard_id, request.plan_id,
            request.shot_id,
            {"revoice": {"status": "queued", "jobId": job.id, "reason": reason,
                         "requestedAt": datetime.now(timezone.utc).isoformat()}},
        )
        logger.info(f"Created RC3 re-voice job {job.id} for shot {request.shot_id} of plan {request.plan_id}")
        return job

    async def _refuse_cut_of_open_pictures(self, runs: Any, request: Rc3CutJobSubmitRequest) -> None:
        """Stage 6 (rc4_clip_from_approved_enabled): clips are made while other pictures still wait, so the final video asks here
        whether every picture is approved and drawn from the positions approved now. Off: nothing is read; the page alone saw to it."""
        from app.config import get_settings
        from app.core import rc3_video, rc4_approved_clip, rc4_staging_versions
        from app.services import rc3_places

        if not rc4_approved_clip.enabled(get_settings()):
            return
        args = (request.project_id, request.run_id, request.direction_id)
        direction = await runs.get_direction(*args)
        storyboard = await runs.get_storyboard(*args, request.storyboard_id)
        if not direction or not storyboard:
            raise Rc3StoryboardRefused("storyboard_not_found", f"RC3 storyboard {request.storyboard_id} not found")
        frames = await runs.list_frames(*args, request.storyboard_id)
        sources = await live_asset_sources(runs, request.project_id, direction)
        doubles_only = await rc3_places.doubles_only_images(runs, request.project_id, frames)
        staged = rc4_staging_versions.staged(direction)
        if not rc3_video.storyboard_approved(storyboard, frames, sources, doubles_only=doubles_only, staged=staged):
            raise _storyboard_not_approved(
                "Every picture must be approved before the final video", storyboard, frames, sources, doubles_only, staged)

    async def create_rc3_cut_job(
        self,
        request: Rc3CutJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """Create a job that exports one RC3 plan's clips as a single video (#1017).

        Refuses only what it can see without reading media: the plan must exist and every entry's
        shot must be in it (``rc3_cut_clips_refusal``). A shot may be listed more than once (a split
        clip, or a copy), each entry with its own trim, always with the same draw. The clip keys are checked against the clip docs by the handler
        (D14), so a bad key fails the job with ``invalid_request`` and uploads nothing. The cut
        doc ``.../videoPlans/{planId}/cuts/{jobId}`` is created ``pending`` so the page sees
        the export at once.
        """
        runs = get_rc3_run_service()
        args = (request.project_id, request.run_id, request.direction_id, request.storyboard_id)
        plan_doc = await runs.get_video_plan(*args, request.plan_id)
        if not plan_doc or not plan_doc.get("plan"):
            raise Rc3StoryboardRefused("plan_not_found", f"RC3 video plan {request.plan_id} not found")
        from app.services import rc4_step3_staleness

        if rc4_step3_staleness.enabled():
            # CC-3: the cut of a direction whose approved Step 3 records changed is refused (Step 7 takes no clip made
            # from an older approved character). Off: the cut reads nothing more, as before. A direction that cannot be
            # read is not known to be stale and refuses nothing (review L-1: no new way to fail).
            try:
                direction = await runs.get_direction(request.project_id, request.run_id, request.direction_id)
            except Exception:  # noqa: BLE001
                logger.warning(f"[RC4-STALE] direction {request.direction_id} could not be read for the cut",
                               exc_info=True)
                direction = None
            if direction:
                await _refuse_stale_step3(runs, request.project_id, request.run_id, request.direction_id, direction)
        await self._refuse_cut_of_open_pictures(runs, request)
        plan_shots = {j["shot_ids"][0] for j in plan_doc["plan"].get("jobs", [])}
        refusal = rc3_cut_clips_refusal(plan_shots, request.clips)
        if refusal:
            raise Rc3StoryboardRefused("shot_not_found", refusal)

        job = self._rc3_job(
            JobType.RC3_CUT,
            request,
            user_id,
            rc3_storyboard_id=request.storyboard_id,
            rc3_plan_id=request.plan_id,
            rc3_cut_clips=[c.model_dump(mode="json") for c in request.clips],
            rc3_cut_captions_enabled=request.captions_enabled,
            rc3_cut_options=request.export_options,
            rc3_cut_music=request.music.model_dump(mode="json") if request.music else None,
        )
        await self._job_ref(job.id).set(job.model_dump(mode="json"))
        await runs.create_cut(
            *args,
            request.plan_id,
            job.id,
            {"status": "pending", "progress": 0.0, "clipCount": len(request.clips), "createdBy": user_id},
        )
        logger.info(f"Created RC3 cut job {job.id} for plan {request.plan_id} ({len(request.clips)} clips)")
        return job

    async def create_rc3_music_job(
        self,
        request: Rc3MusicJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """Create a job that makes one music track for an RC3 plan's timeline (#1044 D2).

        The plan must exist. The track doc ``.../videoPlans/{planId}/musicTracks/{jobId}`` is
        created ``pending`` so the page lists the try at once; tracks are never deleted (D6).
        """
        runs = get_rc3_run_service()
        args = (request.project_id, request.run_id, request.direction_id, request.storyboard_id)
        plan_doc = await runs.get_video_plan(*args, request.plan_id)
        if not plan_doc or not plan_doc.get("plan"):
            raise Rc3StoryboardRefused("plan_not_found", f"RC3 video plan {request.plan_id} not found")

        job = self._rc3_job(
            JobType.RC3_MUSIC,
            request,
            user_id,
            rc3_storyboard_id=request.storyboard_id,
            rc3_plan_id=request.plan_id,
            rc3_music_length_sec=request.length_sec,
            **({"rc3_music_shots": [s.model_dump() for s in request.shots]} if request.shots else {}),
        )
        await self._job_ref(job.id).set(job.model_dump(mode="json"))
        await runs.create_music_track(
            *args,
            request.plan_id,
            job.id,
            {
                "status": "pending",
                "jobId": job.id,
                "lengthSec": None,
                "requestedSec": request.length_sec,
                "createdBy": user_id,
            },
        )
        logger.info(f"Created RC3 music job {job.id} for plan {request.plan_id}")
        return job

    async def create_rc3_finished_video_job(
        self,
        request: Rc3FinishedVideoJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """Create a job that finds the cuts of a finished video for one direction (#1186).

        The route checks the direction first. The video's address goes to the worker as a task argument, and the
        result is written on the direction (``finishedVideo``) only when the job succeeds.
        """
        job = self._rc3_job(JobType.RC3_FINISHED_VIDEO, request, user_id)
        await self._job_ref(job.id).set(job.model_dump(mode="json"))
        logger.info(f"Created RC3 finished video job {job.id} for direction {request.direction_id}")
        return job

    async def create_rc3_semantic_review_job(
        self,
        project_id: str,
        run_id: str,
        script_digest: str,
        user_id: str,
        trigger: str,
    ) -> JobDocument:
        """Create a meaning review job and its ``running`` document in one transaction (#1059 D4, D5, D8).

        The job id is the document id. The run and its reviews are read in the same transaction, so two starts at
        once cannot both run. The run is never written.
        """
        runs = get_rc3_run_service()
        job = self._rc3_job(
            JobType.RC3_SEMANTIC_REVIEW,
            SimpleNamespace(project_id=project_id, run_id=run_id, direction_id=None),
            user_id,
            rc3_script_digest=script_digest,
            rc3_review_trigger=trigger,
        )
        run_ref = runs._doc_ref(project_id, run_id)
        reviews = runs._semantic_reviews(project_id, run_id)
        job_ref = self._job_ref(job.id)
        review_ref = runs._semantic_review_ref(project_id, run_id, job.id)
        fields = rc3_semantic_review.new_document(script_digest, trigger, user_id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> None:
            snapshot = await run_ref.get(transaction=transaction)
            run = (snapshot.to_dict() or {}) if snapshot.exists else None
            docs = [doc.to_dict() or {} async for doc in reviews.stream(transaction=transaction)]
            code = rc3_semantic_review.start_refusal(run, script_digest, docs, datetime.now(timezone.utc))
            if code:
                raise Rc3SemanticReviewRefused(code, rc3_semantic_review.MESSAGES[code])
            transaction.set(job_ref, job.model_dump(mode="json"))
            transaction.set(review_ref, {**fields, "createdAt": firestore.SERVER_TIMESTAMP})

        await _txn(transaction)
        logger.info(f"Created RC3 semantic review job {job.id} ({trigger}) for run {run_id}")
        return job

    async def create_story_adaptation_job(
        self,
        request: StoryAdaptationJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """Create a new story adaptation job in the queue."""
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        from app.services.s3 import upload_text_object as _upload_text

        text_s3_key = f"story-adaptation/{request.project_id}/{job_id}/source.txt"
        await _upload_text(text_s3_key, request.text)

        # "Generate all parts": upload every queued part now, so each chained job
        # starts from an S3 key exactly like a hand-submitted one.
        chain: list[dict] = []
        for part in request.chain_parts:
            part_key = f"story-adaptation/{request.project_id}/{job_id}/chain_part_{part.part_index}.txt"
            await _upload_text(part_key, part.text)
            chain.append({"part_index": part.part_index, "text_s3_key": part_key})

        job = JobDocument(
            id=job_id,
            type=JobType.STORY_ADAPTATION,
            project_id=request.project_id,
            scene_index=0,
            clip_index=0,
            provider_id="gemini",
            prompt="",
            aspect_ratio="",
            api_key_hash=hash_api_key(request.api_key),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            part_index=request.part_index,
            story_adaptation_text=None,
            story_adaptation_text_s3_key=text_s3_key,
            genre_hint=await self.get_work_genre(request.project_id, request.genre_hint) or "",
            target_duration=request.target_duration,
            custom_instruction=request.custom_instruction,
            story_adaptation_mode=request.adaptation_mode,
            skip_rag=request.skip_rag,
            persist_result=request.persist_result,
            cliffhanger_sentence=request.cliffhanger_sentence,
            series_id=request.series_id,
            project_type=request.project_type,
            llm_provider=request.llm_provider,
            story_adaptation_chain=chain,
            max_retries=3,
            correlation_id=current_correlation_id(),
        )

        await self._job_ref(job_id).set(job.model_dump(mode="json"))
        logger.info(f"Created story adaptation job {job_id} for project {request.project_id}")
        return job

    async def create_chained_story_adaptation_job(self, previous: JobDocument) -> JobDocument | None:
        """Create the next job of a "generate all parts" run, or None when the run is done.

        Copies every setting from the job that just completed and points at the next
        queued part's already-uploaded text; the rest of the queue rides along.
        """
        if not previous.story_adaptation_chain:
            return None

        head, *tail = previous.story_adaptation_chain
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        job = JobDocument(
            id=job_id,
            type=JobType.STORY_ADAPTATION,
            project_id=previous.project_id,
            scene_index=0,
            clip_index=0,
            provider_id=previous.provider_id,
            prompt="",
            aspect_ratio="",
            api_key_hash=previous.api_key_hash,
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=previous.user_id,
            part_index=head["part_index"],
            story_adaptation_text=None,
            story_adaptation_text_s3_key=head["text_s3_key"],
            genre_hint=previous.genre_hint,
            target_duration=previous.target_duration,
            custom_instruction=previous.custom_instruction,
            story_adaptation_mode=previous.story_adaptation_mode,
            skip_rag=previous.skip_rag,
            persist_result=previous.persist_result,
            series_id=previous.series_id,
            project_type=previous.project_type,
            llm_provider=previous.llm_provider,
            story_adaptation_chain=tail,
            chained_from_job_id=previous.id,
            max_retries=3,
            correlation_id=current_correlation_id(),
        )

        await self._job_ref(job_id).set(job.model_dump(mode="json"))
        logger.info(
            f"Created chained story adaptation job {job_id} (part {head['part_index']}, "
            f"{len(tail)} left) after {previous.id} for project {previous.project_id}"
        )
        return job

    async def update_story_adaptation_result(
        self,
        job_id: str,
        result: dict,
    ) -> None:
        """Store story adaptation result on the job document."""
        await self._job_ref(job_id).update({
            "story_adaptation_result": result,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })

    async def has_downstream_story_adaptation_jobs(self, project_id: str, part_index: int) -> bool:
        """True if a storyboard/i2v_storyboard job already exists for this
        project+part (#696 promote guard).

        Every later stage (direction analysis, props, bg, images, video) only
        runs after a storyboard job, so checking storyboard/i2v_storyboard
        coverage is sufficient — no need to enumerate every downstream type.

        NOTE: needs a Firestore composite index (project_id ASC, part_index
        ASC, type ASC) — same story as the eval_scores collectionGroup index
        noted in `qaReview.ts`; the first failed-precondition error carries a
        console link to create it.
        """
        query = (
            self.db.collection(self.COLLECTION)
            .where("project_id", "==", project_id)
            .where("part_index", "==", part_index)
            .where("type", "in", [JobType.STORYBOARD.value, JobType.I2V_STORYBOARD.value])
            .limit(1)
        )
        docs = await query.get()
        return len(docs) > 0

    async def promote_story_adaptation_result(
        self,
        *,
        project_id: str,
        part_index: int,
        result: dict,
        job_id: str,
    ) -> None:
        """Write a regenerated adaptation into the authoritative per-part doc
        (#696). Mirrors the persist_result=True branch of
        `story_adaptation_generation.py`'s handler exactly — same collection
        path, same field shape, same write-once createdAt — so a promoted
        regen is indistinguishable from a normal completed adaptation.
        """
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        from app.core.clip_uids import backfill_scene_and_clip_uids

        adaptation_ref = (
            self.db.collection("projects")
            .document(project_id)
            .collection("storyAdaptation")
            .document("data")
            .collection("parts")
            .document(f"part_{part_index}")
        )
        # #806: `merge=True` merges keys, not array elements, so this replaces
        # `adaptedScenes` wholesale. The regen job's result normally already carries uids
        # (the handler backfills before writing the job doc); this covers a result
        # produced before that landed.
        adapted_scenes = backfill_scene_and_clip_uids(result["adaptedScenes"])
        adaptation_doc = {
            "projectId": project_id,
            "partIndex": part_index,
            "adaptedScenes": adapted_scenes,
            "shotPlan": result.get("shotPlan", []),
            "targetDurationSeconds": result.get("targetDurationSeconds"),
            "totalDurationSeconds": result.get("totalDurationSeconds"),
            "budgetOvershoot": result.get("budgetOvershoot"),
            "genre": result["genre"],
            "techLevel": result.get("techLevel"),
            "visualTheme": result.get("visualTheme"),
            "adaptationNotes": result["adaptationNotes"],
            "estimatedTotalDuration": result["estimatedTotalDuration"],
            "characterSummary": result["characterSummary"],
            "totalClipCount": result["totalClipCount"],
            "ragReferences": result["ragReferences"],
            "ragSkipped": result["ragSkipped"],
            "directionValidation": result.get("directionValidation", []),
            "jobId": job_id,
            "llmProvider": result.get("llmProvider"),
            "llmModel": result.get("llmModel"),
            "updatedAt": SERVER_TIMESTAMP,
        }
        existing = await adaptation_ref.get()
        if not existing.exists:
            adaptation_doc["createdAt"] = SERVER_TIMESTAMP
        await adaptation_ref.set(adaptation_doc, merge=True)

    async def create_direction_analysis_job(
        self,
        request: DirectionAnalysisJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """Create a new direction analysis job in the queue."""
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        job = JobDocument(
            id=job_id,
            type=JobType.DIRECTION_ANALYSIS,
            project_id=request.project_id,
            scene_index=0,
            clip_index=0,
            provider_id="gemini",
            prompt="",
            aspect_ratio="",
            api_key_hash=hash_api_key(request.api_key),
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            part_index=request.part_index,
            skip_rag=request.skip_rag,
            max_retries=3,
            correlation_id=current_correlation_id(),
        )

        await self._job_ref(job_id).set(job.model_dump(mode="json"))
        logger.info(f"Created direction analysis job {job_id} for project {request.project_id}")
        return job

    async def update_direction_analysis_progress(
        self,
        job_id: str,
        clips_count: int,
        completed_count: int,
    ) -> None:
        """Update direction analysis progress counters."""
        progress = completed_count / clips_count if clips_count > 0 else 0.0
        await self._job_ref(job_id).update({
            "direction_analysis_clips_count": clips_count,
            "direction_analysis_completed_count": completed_count,
            "progress": progress,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })

    async def find_gpu_eval_jobs_for(self, source_job_id: str, evaluator: str) -> list[JobDocument]:
        """Every gpu_eval job already recorded for one (source job, evaluator) pair.

        Three equality filters, no composite index, same shape as the other gpu_eval
        queries. Unordered and unlimited because the expected cardinality is 0 or 1 — a
        result with several entries is itself the thing the caller is looking for.
        """
        query = (
            self.db.collection(self.COLLECTION)
            .where("type", "==", JobType.GPU_EVAL.value)
            .where("gpu_eval_source_job_id", "==", source_job_id)
            .where("gpu_eval_evaluator", "==", evaluator)
        )
        docs = await query.get()
        return [JobDocument(**(doc.to_dict() or {})) for doc in docs]

    async def get_adapted_scenes(
        self, project_id: str, part_index: int | None = None
    ) -> list[dict]:
        """`adaptedScenes` for one stage-05 part, or [] when the doc is absent.

        The counterpart to the writer above. It did not exist while the only reader was
        `scripts/build_shotspec_eval_set.py`, which read the path inline; WP5's chaining
        site needs the same read from production code, so it belongs on the service rather
        than being duplicated into a handler.

        `part_index=None` reads `part_0`, matching the writer's default.
        """
        ref = (
            self.db.collection("projects")
            .document(project_id)
            .collection("storyAdaptation")
            .document("data")
            .collection("parts")
            .document(f"part_{part_index if part_index is not None else 0}")
        )
        snapshot = await ref.get()
        if not snapshot.exists:
            return []
        scenes = (snapshot.to_dict() or {}).get("adaptedScenes")
        return scenes if isinstance(scenes, list) else []

    async def create_gpu_eval_job(
        self,
        request: GpuEvalJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """Create a new GPU evaluator job in the queue (#868, WP2).

        Writes the job doc only, status PENDING. Nothing here pushes onto a Taskiq
        queue — `gpu_poller.py` (#868 amendment) is what turns a PENDING gpu_eval doc
        into a Taskiq message, running colocated with the Redis the GPU workers
        actually consume, so the backend (Seoul) never has to reach a GPU-box-local
        Redis (us-east-2) directly.

        Raises `DuplicateGpuEvalJob` when this (source job, evaluator) pair already has a
        job, unless `request.replace_existing` is set. A second evaluation of one pair does
        not add a data point — it overwrites the single verdict doc
        `eval_scores/judge_{gate}` that a human reviewer's decision joins to by that same
        pair, so a silent duplicate transfers a review onto a verdict nobody judged and
        corrupts #870's false-positive rate. The cheapest place to stop that is here,
        before a GPU is spent on it.
        """
        existing = await self.find_gpu_eval_jobs_for(request.source_job_id, request.evaluator)
        if existing and not request.replace_existing:
            raise DuplicateGpuEvalJob(
                source_job_id=request.source_job_id,
                evaluator=request.evaluator,
                existing=[
                    (job.id, str(getattr(job.status, "value", job.status))) for job in existing
                ],
            )
        if existing:
            logger.warning(
                f"[GPU-EVAL] re-evaluating {request.evaluator} for source job "
                f"{request.source_job_id} with replace_existing=True; "
                f"superseding {[job.id for job in existing]}"
            )

        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        job = JobDocument(
            id=job_id,
            type=JobType.GPU_EVAL,
            project_id=request.project_id,
            scene_index=0,
            clip_index=0,
            provider_id="",
            prompt="",
            aspect_ratio="",
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            gpu_eval_source_job_id=request.source_job_id,
            gpu_eval_evaluator=request.evaluator,
            gpu_eval_payload=request.payload,
        )

        await self._job_ref(job_id).set(job.model_dump(mode="json"))
        logger.info(
            f"[GPU-EVAL] Created gpu_eval job {job_id} evaluator={request.evaluator} "
            f"source_job_id={request.source_job_id}"
        )
        return job

    async def list_pending_gpu_eval_jobs(self, limit: int = 50) -> list[JobDocument]:
        """PENDING `gpu_eval` jobs for `gpu_poller.py` to claim and enqueue (#868 amendment).

        Single-field equality query (`type` + `status`, no `order_by`), same index-dodging
        shape as `get_oldest_pending_job_age_seconds` — this collection is swept every
        `gpu_eval_poll_interval_seconds`, so a composite index isn't worth provisioning
        for it.
        """
        query = (
            self.db.collection(self.COLLECTION)
            .where("type", "==", JobType.GPU_EVAL.value)
            .where("status", "==", JobStatus.PENDING.value)
            .limit(limit)
        )
        docs = await query.get()
        return [JobDocument(**(doc.to_dict() or {})) for doc in docs]

    async def claim_gpu_eval_job(self, job_id: str) -> bool:
        """Atomically flip a PENDING gpu_eval job to SUBMITTED (#868 amendment).

        A Taskiq queue has no "already enqueued" concept of its own, so this transaction
        is the only thing standing between two poller replicas and a double-enqueue.
        Returns False (already claimed, or gone) if the doc wasn't PENDING at read time —
        the caller must skip enqueueing in that case.
        """
        doc_ref = self._job_ref(job_id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> bool:
            snapshot = await doc_ref.get(transaction=transaction)
            data = snapshot.to_dict() or {}
            if data.get("status") != JobStatus.PENDING.value:
                return False
            transaction.update(
                doc_ref,
                {
                    "status": JobStatus.SUBMITTED.value,
                    "submitted_at": datetime.now(timezone.utc).isoformat(),
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                },
            )
            return True

        return await _txn(transaction)

    async def list_in_flight_gpu_eval_jobs(self, limit: int = 50) -> list[JobDocument]:
        """gpu_eval jobs that were claimed but have not reached a terminal status.

        Two single-field-equality queries rather than one `status in [...]`: a disjunction
        alongside an equality filter wants a composite index, while two equality filters
        do not — the same index-dodging shape as `list_pending_gpu_eval_jobs`.

        Age is filtered by the caller in Python, not by an inequality here, for the same
        reason. The in-flight set is naturally small (it is bounded by how many evaluator
        slots exist), so the unordered `limit` window is not a fairness problem the way it
        would be over a long PENDING backlog.
        """
        jobs: list[JobDocument] = []
        for status in (JobStatus.SUBMITTED, JobStatus.GENERATING):
            query = (
                self.db.collection(self.COLLECTION)
                .where("type", "==", JobType.GPU_EVAL.value)
                .where("status", "==", status.value)
                .limit(limit)
            )
            docs = await query.get()
            jobs.extend(JobDocument(**(doc.to_dict() or {})) for doc in docs)
        return jobs

    async def list_active_jobs(self, statuses: tuple[str, ...], limit: int = 300) -> list[dict]:
        """Audit P0.2: jobs in an active status, as raw dicts with their id (for the RC3 reaper)."""
        query = self.db.collection(self.COLLECTION).where("status", "in", list(statuses)).limit(limit)
        return [{**(doc.to_dict() or {}), "id": doc.id} async for doc in query.stream()]

    async def reclaim_rc3_job(
        self, job_id: str, now: datetime, action: str, decide, finished: bool = False
    ) -> str | None:
        """Audit P0.2: apply the reaper's ``action`` to one RC3 job, re-deciding inside a transaction.

        A worker that picks the job up, or finishes it, between the reaper's list and this write wins:
        ``decide(doc, now)`` must still return ``action``. ``retry``/``requeue`` put the job back to
        ``pending`` (``requeue`` counts a reclaim); ``fail`` fails it as ``lost_worker``. Returns the
        action taken, or None.
        """
        doc_ref = self._job_ref(job_id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> str | None:
            snapshot = await doc_ref.get(transaction=transaction)
            data = snapshot.to_dict() or {}
            if decide(data, now) != action:
                return None
            stamp = now.isoformat()
            if action == "fail" and finished:
                # Its stage doc is done: the worker stopped after the work, before the job's status.
                transaction.update(doc_ref, {
                    "status": JobStatus.COMPLETED.value,
                    "updated_at": stamp,
                    "completed_at": stamp,
                    "closed_by_reaper": True,
                    "lease_until": firestore.DELETE_FIELD,
                    "lease_worker": firestore.DELETE_FIELD,
                })
                return action
            if action == "fail":
                transaction.update(doc_ref, {
                    "status": JobStatus.FAILED.value,
                    "error_code": "lost_worker",
                    "error_message": "The worker running this job stopped; it was not finished",
                    "updated_at": stamp,
                    "completed_at": stamp,
                    "lease_until": firestore.DELETE_FIELD,
                    "lease_worker": firestore.DELETE_FIELD,
                })
                return action
            fields = {
                "status": JobStatus.PENDING.value,
                "updated_at": stamp,
                "next_attempt_at": firestore.DELETE_FIELD,
                "lease_until": firestore.DELETE_FIELD,
                "lease_worker": firestore.DELETE_FIELD,
            }
            if action == "requeue":
                fields["reclaim_count"] = int(data.get("reclaim_count") or 0) + 1
            transaction.update(doc_ref, fields)
            return action

        return await _txn(transaction)

    async def reclaim_stale_gpu_eval_job(
        self, job_id: str, stale_before: datetime, max_attempts: int
    ) -> str | None:
        """Return a stale claimed gpu_eval job to PENDING so the poller re-enqueues it.

        `ListQueueBroker` is BRPOP with no ack: a worker killed mid-job (CUDA OOM, deploy,
        SIGKILL) takes the only copy of the message with it, leaving this doc in
        SUBMITTED/GENERATING with nothing to sweep it. This is what makes delivery
        at-least-once.

        Transactional, and re-checks staleness inside the transaction, because the read
        that produced the candidate list is not part of it — a worker that picks the job
        up or finishes it between the list and the write must win. Returns the action
        taken ("requeued" / "failed") or None when the job turned out not to be stale
        after all.

        Deliberately NOT idempotent-by-overwrite: a job that keeps dying is failed at
        `max_attempts` rather than cycling forever and holding a GPU for the rest of the
        lease.
        """
        doc_ref = self._job_ref(job_id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> str | None:
            snapshot = await doc_ref.get(transaction=transaction)
            data = snapshot.to_dict() or {}

            if data.get("type") != JobType.GPU_EVAL.value:
                return None
            if data.get("status") not in (JobStatus.SUBMITTED.value, JobStatus.GENERATING.value):
                return None  # already finished, cancelled, or requeued by another reaper
            if _gpu_eval_last_progress_at(data) > stale_before:
                return None  # progressed since the candidate list was read

            attempts = int(data.get("retry_count") or 0) + 1
            now = datetime.now(timezone.utc).isoformat()

            if attempts > max_attempts:
                transaction.update(
                    doc_ref,
                    {
                        "status": JobStatus.FAILED.value,
                        "error_code": ErrorCode.INTERNAL_ERROR.value,
                        "error_message": (
                            f"gpu_eval job abandoned by its worker {attempts - 1} times "
                            f"(max_attempts={max_attempts}); not requeued again"
                        ),
                        "error_retryable": False,
                        "retry_count": attempts - 1,
                        "updated_at": now,
                        "completed_at": now,
                    },
                )
                return "failed"

            transaction.update(
                doc_ref,
                {
                    "status": JobStatus.PENDING.value,
                    "retry_count": attempts,
                    "updated_at": now,
                },
            )
            return "requeued"

        return await _txn(transaction)

    async def update_gpu_eval_job(
        self,
        job_id: str,
        status: JobStatus,
        verdict: dict | None = None,
        error: str | None = None,
    ) -> None:
        """Update a GPU evaluator job's status/result (#868, WP2).

        An `error` sets `error_code` alongside `error_message`: the status route builds
        its `JobError` only when `error_code` is present, so a message on its own leaves
        the API reporting FAILED with `error: null` and the reason visible only in logs.
        """
        kwargs: dict = {}
        if verdict is not None:
            kwargs["gpu_eval_verdict"] = verdict
        if error is not None:
            kwargs["error_message"] = error
            kwargs["error_code"] = ErrorCode.INTERNAL_ERROR.value
            kwargs["error_retryable"] = False

        await self.update_job_status(job_id, status, **kwargs)
        logger.info(f"[GPU-EVAL] Updated gpu_eval job {job_id} -> status={status.value}")

    async def get_work_genre(self, project_id: str, fallback: str | None = None) -> str | None:
        """The work's genre (#920): `genreHint` in `projects/{id}/settings/pipeline`, the one
        value picked at stage 1 / quickstart and shared by every part and stage.

        Wins over whatever genre a request carries — the storyboard callers send the stored
        adaptation's genre, which predates the freeze and may be a per-part guess. `fallback`
        (the request's own value) is used only when the project has no genre saved, or the
        read fails.
        """
        try:
            snap = await (
                self.db.collection("projects").document(project_id)
                .collection("settings").document("pipeline").get()
            )
        except Exception:
            logger.warning(f"Failed to read pipeline settings for project {project_id}", exc_info=True)
            return fallback
        genre = ((snap.to_dict() or {}).get("genreHint") if snap.exists else None) or ""
        return genre.strip() or fallback

    async def get_character_ref_format(self, project_id: str) -> CharacterRefFormat | None:
        """The project's character reference format (#978): `characterRefFormat` in
        `projects/{id}/settings/pipeline`. None (the default format) for a missing doc or
        field, a value outside the allowlist, or a failed read.
        """
        try:
            snap = await (
                self.db.collection("projects").document(project_id)
                .collection("settings").document("pipeline").get()
            )
        except Exception:
            logger.warning(f"Failed to read pipeline settings for project {project_id}", exc_info=True)
            return None
        raw = (snap.to_dict() or {}).get("characterRefFormat") if snap.exists else None
        if raw in (None, ""):
            return None
        try:
            return CharacterRefFormat(raw)
        except ValueError:
            logger.warning(f"Unknown characterRefFormat {raw!r} for project {project_id}; using default")
            return None

    async def get_production_template(self, genre: str) -> "ProductionTemplate | None":
        """
        Load and validate the production template for a genre from Firestore.

        Returns the parsed ProductionTemplate or None if the document is absent.
        Unknown mg_id/hook_id values are logged as warnings but are not fatal.
        """
        from app.models.job import ProductionTemplate
        from app.services.datasets.taxonomy import HOOK_TAXONOMY, MG_TAXONOMY

        # The v1.1 id first, then the pre-#920 doc ids it replaces ("sci_fi" -> "sci-fi").
        doc = None
        for key in genre_lookup_keys(genre) or [normalize_genre(genre)]:
            try:
                candidate = await self.db.collection("production_templates").document(key).get()
            except Exception:
                logger.exception(f"Failed to read production_templates/{key}")
                return None
            if candidate.exists:
                doc, genre = candidate, key
                break

        if doc is None:
            logger.debug(f"No production template found for genre '{genre}'")
            return None

        data = doc.to_dict()
        try:
            template = ProductionTemplate.model_validate(data)
        except Exception:
            logger.exception(f"Invalid production template schema for genre '{genre}'")
            return None

        for slot in template.slots:
            if slot.mg_id not in MG_TAXONOMY:
                logger.warning(
                    f"production_templates/{genre} slot {slot.order}: "
                    f"unknown mg_id '{slot.mg_id}'"
                )
            if slot.hook_id not in HOOK_TAXONOMY:
                logger.warning(
                    f"production_templates/{genre} slot {slot.order}: "
                    f"unknown hook_id '{slot.hook_id}'"
                )

        return template

    async def create_video_splitter_job(
        self,
        request: VideoSplitterJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """
        Create a new video splitter job in the queue.

        Args:
            request: VideoSplitterJobSubmitRequest
            user_id: ID of the user creating the job

        Returns:
            Created JobDocument
        """
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        job = JobDocument(
            id=job_id,
            type=JobType.VIDEO_SPLITTER,
            project_id=request.project_id,
            scene_index=0,
            clip_index=0,
            provider_id="ffmpeg",
            prompt="",
            aspect_ratio=request.aspect_ratio,
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            # Video splitter-specific fields
            source_video_url=request.s3_video_url,
            audio_mode=request.audio_mode.value,
            style_prompt=request.style_prompt,
            max_retries=2,
            correlation_id=current_correlation_id(),
        )

        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(
            f"Created video splitter job {job_id} for project {request.project_id}"
        )
        return job

    async def create_video_restyle_job(
        self,
        request: VideoRestyleJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """
        Create a new video restyle job in the queue.

        Args:
            request: VideoRestyleJobSubmitRequest
            user_id: ID of the user creating the job

        Returns:
            Created JobDocument
        """
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        job = JobDocument(
            id=job_id,
            type=JobType.VIDEO_RESTYLE,
            project_id=request.project_id,
            scene_index=request.shot_index,
            clip_index=request.segment_index,
            provider_id="seedance",
            prompt=request.style_prompt,
            duration=request.duration,
            aspect_ratio=request.aspect_ratio,
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            # Restyle-specific fields
            reference_video_url=request.reference_video_url,
            reference_audio_url=request.reference_audio_url,
            generate_audio=(request.audio_mode.value == "seedance"),
            parent_assemble_id=request.parent_assemble_id,
            model_override=request.model_override,
            audio_mode=request.audio_mode.value,
            max_retries=2,
            correlation_id=current_correlation_id(),
        )

        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(
            f"Created video restyle job {job_id} for project {request.project_id} "
            f"shot={request.shot_index} segment={request.segment_index}"
        )
        return job

    async def create_video_assemble_job(
        self,
        request: VideoAssembleJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """
        Create a new video assemble job in the queue.

        Args:
            request: VideoAssembleJobSubmitRequest
            user_id: ID of the user creating the job

        Returns:
            Created JobDocument
        """
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        job = JobDocument(
            id=job_id,
            type=JobType.VIDEO_ASSEMBLE,
            project_id=request.project_id,
            scene_index=0,
            clip_index=0,
            provider_id="ffmpeg",
            prompt="",
            aspect_ratio=request.aspect_ratio,
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            # Assemble-specific fields
            restyle_job_ids=request.restyle_job_ids,
            audio_url=request.audio_url,
            audio_mode=request.audio_mode.value,
            max_retries=1,
            correlation_id=current_correlation_id(),
        )

        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(
            f"Created video assemble job {job_id} for project {request.project_id} "
            f"restyle_count={len(request.restyle_job_ids)}"
        )
        return job

    async def create_audio_export_job(
        self,
        request: AudioExportJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """
        Create a new audio export job in the queue.

        Args:
            request: AudioExportJobSubmitRequest
            user_id: ID of the user creating the job

        Returns:
            Created JobDocument
        """
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        job = JobDocument(
            id=job_id,
            type=JobType.AUDIO_EXPORT,
            project_id=request.project_id,
            scene_index=0,
            clip_index=0,
            provider_id="elevenlabs",
            prompt="",
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            # Audio export-specific fields
            audio_export_clips=[c.model_dump() for c in request.clips],
            audio_export_completed_count=0,
            max_retries=1,
            correlation_id=current_correlation_id(),
        )

        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(
            f"Created audio export job {job_id} for project {request.project_id} "
            f"clip_count={len(request.clips)}"
        )
        return job

    async def update_audio_export_job(
        self,
        job_id: str,
        *,
        completed_count: int | None = None,
        audio_export_url: str | None = None,
        progress: float | None = None,
    ) -> None:
        """Update audio export progress fields on a job document."""
        updates: dict[str, Any] = {}
        if completed_count is not None:
            updates["audio_export_completed_count"] = completed_count
        if audio_export_url is not None:
            updates["audio_export_url"] = audio_export_url
        if progress is not None:
            updates["progress"] = progress
        if updates:
            await self.update_job(job_id, **updates)

    async def create_audio_embed_job(
        self,
        request: AudioEmbedJobSubmitRequest,
        user_id: str,
    ) -> JobDocument:
        """
        Create a new single-clip audio embed job in the queue (#801).

        Args:
            request: AudioEmbedJobSubmitRequest
            user_id: ID of the user creating the job

        Returns:
            Created JobDocument
        """
        job_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        job = JobDocument(
            id=job_id,
            type=JobType.AUDIO_EMBED,
            project_id=request.project_id,
            scene_index=request.scene_index,
            clip_index=request.clip_index,
            provider_id="elevenlabs",
            prompt="",
            aspect_ratio="16:9",
            status=JobStatus.PENDING,
            created_at=now,
            updated_at=now,
            user_id=user_id,
            # Audio embed-specific fields
            audio_embed_scene_index=request.scene_index,
            audio_embed_clip_index=request.clip_index,
            audio_embed_variant=request.variant,
            audio_embed_video_s3_file_name=request.video_s3_file_name,
            audio_embed_dialogue=request.dialogue,
            audio_embed_voice_id=request.voice_id,
            audio_embed_dialogue_hash=request.dialogue_hash,
            audio_embed_cached_audio_s3_key=request.cached_audio_s3_key,
            audio_embed_prewarm_only=request.prewarm_only,
            max_retries=1,
            correlation_id=current_correlation_id(),
        )

        await self._job_ref(job_id).set(job.model_dump(mode="json"))

        logger.info(
            f"Created audio embed job {job_id} for project {request.project_id} "
            f"scene={request.scene_index} clip={request.clip_index} "
            f"variant={request.variant}"
        )
        return job

    async def write_eval_scores(
        self,
        job_id: str,
        schema_score: dict,
        judge_score: dict,
    ) -> None:
        """Write schema and judge eval scores to the eval_scores subcollection.

        Writes to:
          job_queue/{job_id}/eval_scores/schema_validation
          job_queue/{job_id}/eval_scores/llm_judge

        The parent job document is not modified.
        """
        job_ref = self._job_ref(job_id)
        eval_col = job_ref.collection("eval_scores")
        await eval_col.document("schema_validation").set(schema_score)
        await eval_col.document("llm_judge").set(judge_score)
        logger.info(f"[EVAL] Wrote eval scores for job {job_id}")

    async def write_judge_verdict(self, job_id: str, gate: str, verdict_doc: dict) -> None:
        """Write one warn-only Path B judge gate's verdict (#673).

        Writes to job_queue/{job_id}/eval_scores/judge_{gate}. Sibling of
        write_eval_scores's live-eval docs in the same subcollection; the
        parent job document and the deterministic qa_report are untouched.

        There is exactly one verdict doc per (job, gate), and `judge_rollup` joins a human
        reviewer's decision to it by that same pair (`human_review/{gate}`). An overwrite
        therefore destroys evidence and, when the superseded verdict was already reviewed,
        silently re-points that decision at a verdict nobody judged — which would corrupt
        the false-positive rate that gates an evaluator's promotion (#870).

        So an overwrite archives the old verdict first, under `superseded_{gate}_{n}`. That
        id deliberately does NOT start with `judge_`, which is the prefix
        `aggregate_judge_reports` filters on — archived copies stay recoverable as evidence
        without entering any rollup's sample size and double-counting.
        """
        job_ref = self._job_ref(job_id)
        eval_col = job_ref.collection("eval_scores")
        verdict_ref = eval_col.document(f"judge_{gate}")

        previous = await verdict_ref.get()
        if previous.exists:
            await self._archive_superseded_verdict(job_id, gate, previous.to_dict() or {})

        await verdict_ref.set(verdict_doc)
        logger.info(f"[JUDGE_QA] Wrote judge verdict gate={gate} for job {job_id}")

    async def _archive_superseded_verdict(self, job_id: str, gate: str, previous: dict) -> None:
        """Copy a verdict that is about to be overwritten to a non-rollup doc id.

        Best-effort: a failure here is logged and does not block the new verdict. Losing an
        archive copy is bad; refusing to record the current evaluation because the archive
        failed would be worse, and the lane is warn-only throughout.
        """
        eval_col = self._job_ref(job_id).collection("eval_scores")
        reviewed = await self.get_human_review(job_id, gate)

        try:
            existing_archives = await eval_col.where("superseded_gate", "==", gate).get()
            n = len(existing_archives) + 1
        except Exception:
            logger.exception(f"[JUDGE_QA] could not count archives for gate={gate} job={job_id}")
            n = 1

        archive = dict(previous)
        archive.update(
            {
                "superseded_gate": gate,
                "superseded_at": datetime.now(timezone.utc).isoformat(),
                # The reason this archive matters: a decision already joined to the verdict
                # being replaced. Recorded as a field, not only a log line, so a later
                # rollup audit can find the affected pairs.
                "superseded_after_human_review": bool(reviewed),
            }
        )

        try:
            await eval_col.document(f"superseded_{gate}_{n}").set(archive)
        except Exception:
            logger.exception(
                f"[JUDGE_QA] failed to archive superseded verdict gate={gate} job={job_id}"
            )
            return

        if reviewed:
            # Not a warning: a human decision now describes a verdict that no longer
            # exists, and every rollup over this pair is suspect until someone looks.
            logger.error(
                f"[JUDGE_QA] overwrote an ALREADY-REVIEWED verdict gate={gate} job={job_id} "
                f"(decision={reviewed.get('decision')!r}); archived as superseded_{gate}_{n}. "
                f"#870 rollups over this pair are suspect."
            )
        else:
            logger.warning(
                f"[JUDGE_QA] overwrote verdict gate={gate} job={job_id}; "
                f"archived as superseded_{gate}_{n}"
            )

    async def write_human_review(self, job_id: str, gate: str, review_doc: dict) -> None:
        """Write a human reviewer's decision for one QA gate (#682).

        Writes to job_queue/{job_id}/human_review/{gate}. Mirror-image of
        write_judge_verdict's eval_scores subcollection; the parent job
        document and the deterministic qa_report are untouched.
        """
        job_ref = self._job_ref(job_id)
        await job_ref.collection("human_review").document(gate).set(review_doc, merge=True)
        logger.info(f"[QA_REVIEW] Wrote human review gate={gate} for job {job_id}")

    async def get_human_review(self, job_id: str, gate: str) -> dict | None:
        """Read job_queue/{job_id}/human_review/{gate}, or None if absent (#696)."""
        doc = await self._job_ref(job_id).collection("human_review").document(gate).get()
        return doc.to_dict() if doc.exists else None


class VideoClipService:
    """Service for updating video clips in project Firestore."""

    def __init__(self) -> None:
        self.db = get_db()

    def _clip_ref(self, project_id: str, scene_index: int, clip_index: int) -> DocumentReference:
        """Get document reference for a video clip."""
        clip_id = f"{scene_index}_{clip_index}"
        return (
            self.db.collection("projects")
            .document(project_id)
            .collection("storyboard")
            .document("video")
            .collection("clips")
            .document(clip_id)
        )

    async def update_clip_status(
        self,
        project_id: str,
        scene_index: int,
        clip_index: int,
        status: str,
        **kwargs: Any,
    ) -> None:
        """
        Update video clip status in project Firestore.

        Args:
            project_id: The project ID
            scene_index: Scene index
            clip_index: Clip index
            status: New status
            **kwargs: Additional fields (video_url, job_id, error, etc.)
        """
        updates = {"status": status, **kwargs}
        filtered_updates = {k: v for k, v in updates.items() if v is not None}

        await self._clip_ref(project_id, scene_index, clip_index).set(
            filtered_updates, merge=True
        )
        logger.debug(
            f"Updated clip {scene_index}_{clip_index} in project {project_id}"
        )


class ImageFrameService:
    """Service for updating image frames in project Firestore."""

    def __init__(self) -> None:
        self.db = get_db()

    def _frame_ref(self, project_id: str, frame_id: str) -> DocumentReference:
        """Get document reference for an image frame."""
        return (
            self.db.collection("projects")
            .document(project_id)
            .collection("imageGen")
            .document("settings")
            .collection("frames")
            .document(frame_id)
        )

    async def update_frame_status(
        self,
        project_id: str,
        frame_id: str,
        status: str,
        **kwargs: Any,
    ) -> None:
        """
        Update image frame status in project Firestore.

        Args:
            project_id: The project ID
            frame_id: Frame ID
            status: New status
            **kwargs: Additional fields (imageRef, s3FileName, jobId, error, etc.)
        """
        updates = {"status": status, **kwargs}
        filtered_updates = {k: v for k, v in updates.items() if v is not None}

        await self._frame_ref(project_id, frame_id).set(
            filtered_updates, merge=True
        )
        logger.debug(
            f"Updated frame {frame_id} in project {project_id}"
        )


class BackgroundAngleService:
    """Service for updating background angles in project Firestore."""

    def __init__(self) -> None:
        self.db = get_db()

    def _bg_ref(self, project_id: str, bg_id: str) -> DocumentReference:
        """Get document reference for a background."""
        return (
            self.db.collection("projects")
            .document(project_id)
            .collection("bgSheet")
            .document("settings")
            .collection("backgrounds")
            .document(bg_id)
        )

    async def list_background_names(self, project_id: str) -> dict[str, str]:
        """Return {name: bg_id} for every background already persisted in this
        project (`bgSheet/settings/backgrounds/{bg_id}` docs, `name` field set by
        the frontend on creation). Used by the bg-sheet QA harness (#662) to
        detect a location being assigned a second, different bg_id.
        """
        backgrounds_ref = (
            self.db.collection("projects")
            .document(project_id)
            .collection("bgSheet")
            .document("settings")
            .collection("backgrounds")
        )
        names: dict[str, str] = {}
        async for doc in backgrounds_ref.stream():
            data = doc.to_dict() or {}
            name = data.get("name")
            if name:
                names[name] = doc.id
        return names

    async def update_angle_status(
        self,
        project_id: str,
        bg_id: str,
        angle: str,
        status: str,
        imageRef: str | None = None,
        s3FileName: str | None = None,
        jobId: str | None = None,
        error: str | None = None,
    ) -> None:
        """
        Update background angle status in project Firestore.

        The backgrounds collection stores documents with an 'angles' array.
        Each angle has: { angle: string, imageRef: string, status: string, jobId: string }

        Args:
            project_id: The project ID
            bg_id: Background ID
            angle: Angle name (e.g., "Front View", "Worm View")
            status: New status
            imageRef: S3 URL of generated image
            s3FileName: S3 file path
            jobId: Job ID for tracking
            error: Error message if failed
        """
        bg_ref = self._bg_ref(project_id, bg_id)
        bg_doc = await bg_ref.get()

        if not bg_doc.exists:
            logger.warning(f"Background {bg_id} not found in project {project_id}")
            return

        bg_data = bg_doc.to_dict()
        angles = bg_data.get("angles", [])

        # Find and update the specific angle
        updated = False
        for i, angle_data in enumerate(angles):
            if angle_data.get("angle") == angle:
                angles[i]["status"] = status
                if imageRef is not None:
                    angles[i]["imageRef"] = imageRef
                if s3FileName is not None:
                    angles[i]["s3FileName"] = s3FileName
                if jobId is not None:
                    angles[i]["jobId"] = jobId
                if error is not None:
                    angles[i]["error"] = error
                elif status == "completed":
                    # Clear error on success
                    angles[i].pop("error", None)
                updated = True
                break

        if not updated:
            logger.warning(f"Angle {angle} not found in background {bg_id}")
            return

        await bg_ref.update({"angles": angles})
        logger.debug(
            f"Updated angle {angle} in background {bg_id} in project {project_id}"
        )


class PropDesignSheetService:
    """Service for updating prop design sheets in project Firestore."""

    def __init__(self) -> None:
        self.db = get_db()

    def _result_ref(self, project_id: str) -> DocumentReference:
        """Get document reference for propDesignerResult."""
        return (
            self.db.collection("projects")
            .document(project_id)
            .collection("mithril")
            .document("propDesignerResult")
        )

    async def update_prop_design_sheet(
        self,
        project_id: str,
        prop_id: str,
        status: str,
        designSheetImageRef: str | None = None,
        designSheetPrompt: str | None = None,
        s3FileName: str | None = None,
        jobId: str | None = None,
        error: str | None = None,
        headlessSheetImageRef: str | None = None,
    ) -> None:
        """
        Update prop design sheet in project Firestore.

        The propDesignerResult document stores a 'props' array.
        Each prop has: { id, name, category, designSheetImageRef, isGenerating, etc. }

        Args:
            project_id: The project ID
            prop_id: Prop ID
            status: New status ("generating", "completed", "failed")
            designSheetImageRef: S3 URL of generated design sheet
            designSheetPrompt: The prompt used for generation
            s3FileName: S3 file path
            jobId: Job ID for tracking
            error: Error message if failed
            headlessSheetImageRef: S3 URL of the head-cropped variant, when the opt-in
                head-crop pass ran and was accepted. Additive — never replaces
                designSheetImageRef, so the original sheet stays recoverable.
        """
        result_ref = self._result_ref(project_id)
        result_doc = await result_ref.get()

        if not result_doc.exists:
            logger.warning(f"propDesignerResult not found in project {project_id}")
            return

        result_data = result_doc.to_dict()
        props = result_data.get("props", [])

        # Find and update the specific prop
        updated = False
        for i, prop in enumerate(props):
            if prop.get("id") == prop_id:
                # Update status-related fields
                if status == "generating":
                    props[i]["isGenerating"] = True
                    props[i]["generationError"] = None
                elif status == "completed":
                    props[i]["isGenerating"] = False
                    props[i]["generationError"] = None
                    if designSheetImageRef is not None:
                        props[i]["designSheetImageRef"] = designSheetImageRef
                    if designSheetPrompt is not None:
                        props[i]["designSheetPrompt"] = designSheetPrompt
                    if headlessSheetImageRef is not None:
                        props[i]["headlessSheetImageRef"] = headlessSheetImageRef
                elif status == "failed":
                    props[i]["isGenerating"] = False
                    props[i]["generationError"] = error

                if jobId is not None:
                    props[i]["jobId"] = jobId
                if s3FileName is not None:
                    props[i]["s3FileName"] = s3FileName

                updated = True
                break

        if not updated:
            logger.warning(f"Prop {prop_id} not found in project {project_id}")
            return

        await result_ref.update({"props": props})
        logger.debug(
            f"Updated prop {prop_id} design sheet in project {project_id} (status: {status})"
        )


RENAME_SIMILARITY_THRESHOLD = 0.6


def _location_variants(glossary: list[dict] | None) -> dict[str, tuple[str, str]]:
    """{variant_id: (entity_name, description)} for LOCATION entities, in glossary order."""
    out: dict[str, tuple[str, str]] = {}
    for entity in glossary or []:
        if not isinstance(entity, dict):
            continue
        if str(entity.get("type") or "").strip().upper() != "LOCATION":
            continue
        name = str(entity.get("name") or "").strip()
        for variant in entity.get("variants") or []:
            if not isinstance(variant, dict):
                continue
            variant_id = variant.get("id")
            if not variant_id or variant_id in out:
                continue
            out[variant_id] = (name, str(variant.get("description") or "").strip())
    return out


def _diff_location_glossary(
    old_glossary: list[dict] | None, new_glossary: list[dict] | None
) -> tuple[dict[str, list], dict[str, str]]:
    """LOCATION-only glossary diff plus the alias pairs it implies (#771 B2-a/B2-b).

    Returns ``({"added", "removed", "renamed"}, {new_id: old_id})``. A rename is a
    disappeared id paired with an appeared id — same LOCATION entity name first
    (1:1 in glossary order), then description similarity for whatever is left. A
    renamed id is *not* also reported as added/removed: the room didn't change,
    only its label, and the alias is what keeps its location number stable.
    """
    old = _location_variants(old_glossary)
    new = _location_variants(new_glossary)

    removed = [i for i in old if i not in new]
    added = [i for i in new if i not in old]

    renames: list[tuple[str, str]] = []

    by_name_new: dict[str, list[str]] = {}
    for new_id in added:
        by_name_new.setdefault(new[new_id][0], []).append(new_id)
    by_name_old: dict[str, list[str]] = {}
    for old_id in removed:
        by_name_old.setdefault(old[old_id][0], []).append(old_id)
    for name, old_ids in by_name_old.items():
        if not name:
            continue
        renames.extend(zip(old_ids, by_name_new.get(name, [])))

    matched_old = {o for o, _ in renames}
    matched_new = {n for _, n in renames}

    candidates: list[tuple[float, str, str]] = []
    for old_id in removed:
        if old_id in matched_old or not old[old_id][1]:
            continue
        for new_id in added:
            if new_id in matched_new or not new[new_id][1]:
                continue
            ratio = difflib.SequenceMatcher(None, old[old_id][1], new[new_id][1]).ratio()
            if ratio >= RENAME_SIMILARITY_THRESHOLD:
                candidates.append((ratio, old_id, new_id))
    for _ratio, old_id, new_id in sorted(candidates, key=lambda c: (-c[0], c[1], c[2])):
        if old_id in matched_old or new_id in matched_new:
            continue
        renames.append((old_id, new_id))
        matched_old.add(old_id)
        matched_new.add(new_id)

    diff = {
        "added": [i for i in added if i not in matched_new],
        "removed": [i for i in removed if i not in matched_old],
        "renamed": [{"from": o, "to": n} for o, n in renames],
    }
    return diff, {n: o for o, n in renames}


class IdConverterService:
    """Service for updating ID converter data in project Firestore."""

    def __init__(self) -> None:
        self.db = get_db()

    def _doc_ref(self, project_id: str) -> DocumentReference:
        """Get document reference for idConverter/data."""
        return (
            self.db.collection("projects")
            .document(project_id)
            .collection("idConverter")
            .document("data")
        )

    async def update_glossary(
        self,
        project_id: str,
        glossary: list[dict],
        current_step: str | None = None,
        glossary_job_id: str | None = None,
        series_id: str | None = None,
    ) -> None:
        """
        Update glossary entities in project's idConverter document.

        Every write bumps `glossaryVersion` and stamps `glossaryUpdatedAt`, keeps the
        outgoing glossary as `glossaryPrevious` (one level, not a history), and — when
        the LOCATION ids actually moved — records `glossaryDiff`. Renames detected in
        that diff are registered as series-level location aliases so a re-scouted novel
        keeps its existing location numbers (#771 B2-a/B2-b).

        Args:
            project_id: The project ID
            glossary: List of entity objects with variants
            current_step: Optional step to update ("analysis", "processing", etc.)
            glossary_job_id: Optional job ID for tracking
            series_id: Optional series ID; required to register rename aliases
        """
        snapshot = await self._doc_ref(project_id).get()
        existing = (snapshot.to_dict() if snapshot.exists else None) or {}
        previous = existing.get("glossary")

        updates: dict[str, Any] = {
            "glossary": glossary,
            "glossaryVersion": int(existing.get("glossaryVersion") or 0) + 1,
            "glossaryUpdatedAt": datetime.now(timezone.utc),
        }
        if previous:
            updates["glossaryPrevious"] = previous
        if current_step is not None:
            updates["currentStep"] = current_step
        if glossary_job_id is not None:
            updates["glossaryJobId"] = glossary_job_id

        diff, alias_pairs = _diff_location_glossary(previous, glossary)
        if any(diff.values()):
            updates["glossaryDiff"] = diff

        await self._doc_ref(project_id).set(updates, merge=True)
        logger.debug(
            f"Updated glossary in project {project_id} ({len(glossary)} entities, "
            f"version {updates['glossaryVersion']})"
        )

        if alias_pairs and series_id:
            try:
                added = await get_location_registry_service().add_aliases(series_id, alias_pairs)
                logger.info(
                    f"[LOCATION-ALIAS] {series_id}: registered {added} alias(es) from "
                    f"{len(alias_pairs)} glossary rename(s) in project {project_id}"
                )
            except Exception:
                logger.warning(
                    f"Failed to register location aliases for series {series_id}", exc_info=True
                )

    async def get_glossary_version(self, project_id: str) -> int | None:
        """Current `glossaryVersion` for a project, or None if never versioned."""
        snapshot = await self._doc_ref(project_id).get()
        if not snapshot.exists:
            return None
        return (snapshot.to_dict() or {}).get("glossaryVersion")

    async def update_chunks(
        self,
        project_id: str,
        chunks: list[dict],
        batch_job_id: str | None = None,
    ) -> None:
        """
        Update converted chunks in project's idConverter document.

        Args:
            project_id: The project ID
            chunks: List of chunk data with translated text
            batch_job_id: Optional job ID for tracking
        """
        # Legacy inline path: drop any S3 pointer so readers (which prefer it) can't
        # serve older converted text over these chunks.
        updates: dict[str, Any] = {
            "chunks": chunks,
            "convertedTextUrl": firestore.DELETE_FIELD,
            "convertedTextKey": firestore.DELETE_FIELD,
        }
        if batch_job_id is not None:
            updates["batchJobId"] = batch_job_id

        await self._doc_ref(project_id).set(updates, merge=True)
        logger.debug(f"Updated chunks in project {project_id} ({len(chunks)} chunks)")

    async def set_converted_text(
        self,
        project_id: str,
        converted_text_key: str,
        converted_text_url: str,
        batch_job_id: str,
        tag_report: dict | None = None,
        converted_chapters: list[dict] | None = None,
    ) -> None:
        """Point the idConverter doc at the joined output in S3 (#895).

        Replaces the inline `chunks` array for new conversions. The stale `chunks`
        field from a previous run is deleted so readers that prefer `chunks` when
        present never serve the old text.

        #1035: ``converted_chapters`` (``[{id, key, url}]`` in chapter order) is written
        for a Single Chapter run. When absent the field is deleted, so a novel run never
        shows the chapter list of an earlier one.
        """
        await self._doc_ref(project_id).set(
            {
                "convertedTextKey": converted_text_key,
                "convertedTextUrl": converted_text_url,
                "batchJobId": batch_job_id,
                "chunks": firestore.DELETE_FIELD,
                # Audit RC3-01: the span tagging totals, only for an RC3 batch that tagged by reference.
                **({"tagReport": tag_report} if tag_report else {}),
                "convertedChapters": (
                    converted_chapters if converted_chapters else firestore.DELETE_FIELD
                ),
            },
            merge=True,
        )

    async def update_step(
        self,
        project_id: str,
        current_step: str,
        batch_job_id: str | None = None,
    ) -> None:
        """
        Update current step in project's idConverter document.

        Args:
            project_id: The project ID
            current_step: The step to set ("upload", "analysis", "processing", "completed")
            batch_job_id: Optional batch job ID to record on the doc (for frontend resume)
        """
        updates: dict[str, Any] = {"currentStep": current_step}
        if batch_job_id is not None:
            updates["batchJobId"] = batch_job_id
        await self._doc_ref(project_id).set(updates, merge=True)
        logger.debug(f"Updated idConverter step in project {project_id} to {current_step}")

    async def get_data(self, project_id: str) -> dict | None:
        """
        Get the idConverter data for a project.

        Args:
            project_id: The project ID

        Returns:
            The idConverter data dict or None if not found
        """
        doc = await self._doc_ref(project_id).get()
        if not doc.exists:
            return None
        return doc.to_dict()


class StorySplitsService:
    """Service for updating story splits data in project Firestore."""

    def __init__(self) -> None:
        self.db = get_db()

    def _doc_ref(self, project_id: str) -> DocumentReference:
        """Get document reference for storySplits/data."""
        return (
            self.db.collection("projects")
            .document(project_id)
            .collection("storySplits")
            .document("data")
        )

    async def save_story_splits(
        self,
        project_id: str,
        guidelines: str,
        parts: list[dict] | None = None,
        job_id: str | None = None,
        result_key: str | None = None,
        parts_metadata: list[dict] | None = None,
    ) -> None:
        """
        Save story split results to project's storySplits document.

        Args:
            project_id: The project ID
            guidelines: Guidelines used for splitting
            parts: List of part objects with text and cliffhangers
            job_id: Optional job ID for tracking
            parts_metadata: Text-less per-part metadata (#763). Always written
                when passed, including as an empty list, so a re-split cannot
                leave the previous split's boundaries behind under merge=True.
        """
        data: dict[str, Any] = {
            "guidelines": guidelines,
            "generatedAt": datetime.now(timezone.utc),
        }
        if parts is not None:
            data["parts"] = parts
        if parts_metadata is not None:
            data["partsMetadata"] = parts_metadata
        if job_id is not None:
            data["jobId"] = job_id
        if result_key is not None:
            data["resultKey"] = result_key

        await self._doc_ref(project_id).set(data, merge=True)
        parts_count = len(parts) if parts else 0
        logger.debug(f"Saved story splits in project {project_id} ({parts_count} parts)")

    async def get_story_splits(self, project_id: str) -> dict | None:
        """
        Get the story splits data for a project.

        Args:
            project_id: The project ID

        Returns:
            The storySplits data dict or None if not found
        """
        doc = await self._doc_ref(project_id).get()
        if not doc.exists:
            return None
        return doc.to_dict()

    async def delete_story_splits(self, project_id: str) -> None:
        """
        Delete story splits data for a project.

        Args:
            project_id: The project ID
        """
        await self._doc_ref(project_id).delete()
        logger.debug(f"Deleted story splits for project {project_id}")


class EpisodeSeriesService:
    """Serialization counter for Gate 2 episode auto-count (#679).

    A serialized web novel's episode numbers must continue across jobs and never
    restart at 1, so the last episode number is persisted per series in
    `episodeSeries/{series_id}` — the same series-scoped keying as
    `characterMasters/{series_id}`.

    Jobs submitted without a `series_id` are one-off: they always start at 1 and
    nothing is persisted.
    """

    COLLECTION = "episodeSeries"

    def __init__(self) -> None:
        self.db = get_db()

    def _doc_ref(self, series_id: str) -> DocumentReference:
        return self.db.collection(self.COLLECTION).document(series_id)

    async def get_last_episode_number(self, series_id: str) -> int:
        """Last episode number published for `series_id`; 0 when the series is new."""
        if not series_id:
            return 0
        doc = await self._doc_ref(series_id).get()
        if not doc.exists:
            return 0
        value = (doc.to_dict() or {}).get("lastEpisodeNumber")
        return value if isinstance(value, int) and value > 0 else 0

    async def set_last_episode_number(
        self,
        series_id: str,
        last_episode_number: int,
        job_id: str | None = None,
    ) -> None:
        """Advance the series counter. Never moves it backwards.

        A re-run of the same manuscript would otherwise rewind the series and
        make the next job re-issue numbers that are already published.
        """
        if not series_id or last_episode_number <= 0:
            return
        current = await self.get_last_episode_number(series_id)
        if last_episode_number <= current:
            logger.info(
                f"[EPISODE-SERIES] {series_id}: keeping counter at {current} "
                f"(job reported {last_episode_number})"
            )
            return
        data: dict[str, Any] = {
            "lastEpisodeNumber": last_episode_number,
            "updatedAt": datetime.now(timezone.utc),
        }
        if job_id is not None:
            data["lastJobId"] = job_id
        await self._doc_ref(series_id).set(data, merge=True)
        logger.info(f"[EPISODE-SERIES] {series_id}: counter advanced to {last_episode_number}")


class SeriesVideoGuideService:
    """Series Video Guide storage (#702, spec Part A).

    One frozen document per `series_id`, mirroring `EpisodeSeriesService`'s
    series-scoped keying. Full-replace on save (`merge=False`) — this is an
    explicit freeze/regenerate artifact, not an incremental counter, so a
    regeneration is meant to fully replace the previous guide rather than
    merge fields into it.
    """

    COLLECTION = "seriesVideoGuides"

    def __init__(self) -> None:
        self.db = get_db()

    def _doc_ref(self, series_id: str) -> DocumentReference:
        return self.db.collection(self.COLLECTION).document(series_id)

    async def get(self, series_id: str) -> dict | None:
        """The frozen guide for `series_id`, or None if never generated."""
        if not series_id:
            return None
        doc = await self._doc_ref(series_id).get()
        if not doc.exists:
            return None
        return doc.to_dict()

    async def save(self, series_id: str, guide: dict, version: int) -> None:
        """Freeze/replace the guide for `series_id`.

        Staleness propagation to previously-generated episodes on
        regeneration is #566 (artifact provenance/staleness) territory — not
        built here; this only bumps `version` and writes the new guide.
        """
        if not series_id:
            return
        data: dict[str, Any] = {
            **guide,
            "seriesId": series_id,
            "version": version,
            "updatedAt": datetime.now(timezone.utc),
        }
        await self._doc_ref(series_id).set(data, merge=False)
        logger.info(f"[SERIES-VIDEO-GUIDE] {series_id}: saved guide version={version}")


class LocationRegistryService:
    """Series-scoped, persisted background-location numbering (#769).

    Stops `_normalize_background_ids` from deriving location numbers per job —
    the number for a given slug is looked up (and allocated once) in
    `series/{series_id}/locationRegistry/map` so the same room resolves to the
    same number across every episode/part of a series, `nextNumber` only
    climbs (no recycling), and glossary reordering can't shift an existing
    number. Read-modify-write is a real Firestore transaction because two
    parts or two episodes of the same series can submit concurrently.

    Jobs without a `series_id` (one-off/legacy) get an empty map back and fall
    through to `_normalize_background_ids`' own first-appearance numbering,
    which is exactly the pre-#769 behavior — in particular it leaves an
    already-numeric location key on its own number instead of renumbering it.
    """

    COLLECTION = "series"

    # Keys the storyboard handler mints for a place that has no stable identity (a conflict
    # split, a model number outside the glossary). They get a reserved number, never a slug (#985).
    NEW_PLACE_PREFIX = "__NEW"

    def __init__(self) -> None:
        self.db = get_db()

    def _doc_ref(self, series_id: str) -> DocumentReference:
        return (
            self.db.collection(self.COLLECTION)
            .document(series_id)
            .collection("locationRegistry")
            .document("map")
        )

    @staticmethod
    def normalize_key(raw: str) -> str:
        """uppercase, strip leading L_, collapse -/spaces to _ (spec: key normalization)."""
        key = (raw or "").strip().upper()
        if key.startswith("L_"):
            key = key[2:]
        key = re.sub(r"[-\s]+", "_", key)
        return key

    @classmethod
    def _apply(
        cls, data: dict | None, raw_keys: list[str]
    ) -> tuple[dict[str, int], dict | None]:
        """Pure read-modify step: (registry doc, raw keys) -> (raw_key -> number, doc update).

        Split out of `allocate` so the allocation rules are testable without a
        Firestore transaction. Returns `None` as the update when nothing new was
        allocated, so a job that only reuses known locations does no write.

        Purely-numeric keys are skipped on purpose: a bare "3" is a location
        *number*, not a slug identity, so it carries no meaning across episodes
        (episode 1's "3" and episode 2's "3" are different rooms). Registering
        it would both alias unrelated rooms onto one number and renumber a
        project on re-run. Those keys fall through to the caller's local
        numbering, which preserves them as-is.

        ``__NEW`` keys are skipped for the same reason: they name a place for one job
        only (#985), so a slug entry would let another project's different room share it.
        """
        data = data or {}
        slugs: dict[str, int] = dict(data.get("slugs") or {})
        aliases: dict[str, str] = dict(data.get("aliases") or {})
        raw_variants: dict[str, list[str]] = {
            k: list(v) for k, v in (data.get("rawVariants") or {}).items()
        }
        next_number = int(data.get("nextNumber") or 1)

        result: dict[str, int] = {}
        changed = False
        for raw in dict.fromkeys(raw_keys):
            if not raw or raw.isdigit() or raw.startswith(cls.NEW_PLACE_PREFIX):
                continue
            norm = cls.normalize_key(raw)
            if not norm or norm.isdigit():
                continue
            resolved = aliases.get(norm, norm)
            if resolved not in slugs:
                slugs[resolved] = next_number
                next_number += 1
                changed = True
            result[raw] = slugs[resolved]
            variants = raw_variants.setdefault(resolved, [])
            if raw not in variants:
                variants.append(raw)
                changed = True

        if not changed:
            return result, None

        return result, {
            "slugs": slugs,
            "aliases": aliases,
            "rawVariants": raw_variants,
            "nextNumber": next_number,
            "updatedAt": datetime.now(timezone.utc),
        }

    async def allocate(self, series_id: str | None, raw_keys: list[str]) -> dict[str, int]:
        """Resolve each raw location key to a persisted number.

        Returns {raw_key: number}. Unseen (normalized) keys allocate from
        `nextNumber` and are written back atomically in the same transaction
        that read them. An empty dict means "number these locally" — no series,
        no slug-shaped keys, or nothing to allocate.
        """
        keys = [k for k in dict.fromkeys(raw_keys) if k and not k.isdigit()]
        if not series_id or not keys:
            return {}

        doc_ref = self._doc_ref(series_id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> dict[str, int]:
            snapshot = await doc_ref.get(transaction=transaction)
            data = snapshot.to_dict() if snapshot.exists else {}
            result, update = self._apply(data, keys)
            if update is not None:
                transaction.set(doc_ref, update, merge=True)
            return result

        return await _txn(transaction)

    @staticmethod
    def _reserve(data: dict | None, count: int) -> tuple[list[int], dict | None]:
        """Pure step for ``reserve``: (registry doc, count) -> (numbers, doc update).

        Takes the next ``count`` numbers and records nothing else: a reserved number has
        no slug, so it never resolves to an ``L_`` ID and is never handed out again.
        """
        if count <= 0:
            return [], None
        next_number = int((data or {}).get("nextNumber") or 1)
        numbers = list(range(next_number, next_number + count))
        return numbers, {
            "nextNumber": next_number + count,
            "updatedAt": datetime.now(timezone.utc),
        }

    async def reserve(self, series_id: str | None, count: int) -> list[int]:
        """Reserve ``count`` fresh numbers for places with no stable identity (#985).

        Same transaction pattern as ``allocate``: read ``nextNumber`` and bump it in one
        window, so parallel parts of a series never receive the same number. Numbers
        are never given back; a job that fails after reserving only wastes them.
        Returns ``[]`` when there is no series or nothing to reserve, which tells the
        caller to number locally.
        """
        if not series_id or count <= 0:
            return []

        doc_ref = self._doc_ref(series_id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> list[int]:
            snapshot = await doc_ref.get(transaction=transaction)
            data = snapshot.to_dict() if snapshot.exists else {}
            numbers, update = self._reserve(data, count)
            if update is not None:
                transaction.set(doc_ref, update, merge=True)
            return numbers

        return await _txn(transaction)

    async def get(self, series_id: str) -> dict | None:
        """Read-only fetch of the registry doc, or None if the series has never
        allocated a location number. No transaction — callers doing a lookup
        (not a read-modify-write) don't need one."""
        if not series_id:
            return None
        snapshot = await self._doc_ref(series_id).get()
        return snapshot.to_dict() if snapshot.exists else None

    async def add_aliases(self, series_id: str | None, alias_pairs: dict[str, str]) -> int:
        """Register `{new_key: old_key}` location renames as aliases (#771 B2-a).

        Aliases are append-only: an existing entry is never re-pointed, so a later
        re-scout can't silently move a room that jobs have already numbered. The old
        side is resolved through any existing alias chain first, so every alias points
        at the canonical slug rather than an intermediate hop. Returns the number of
        pairs actually added; nothing added means no write.
        """
        if not series_id or not alias_pairs:
            return 0

        doc_ref = self._doc_ref(series_id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> int:
            snapshot = await doc_ref.get(transaction=transaction)
            data = (snapshot.to_dict() if snapshot.exists else None) or {}
            aliases: dict[str, str] = dict(data.get("aliases") or {})

            added = 0
            for new_raw, old_raw in alias_pairs.items():
                new_norm = self.normalize_key(new_raw)
                old_norm = self.normalize_key(old_raw)
                if not new_norm or not old_norm or new_norm == old_norm:
                    continue
                if new_norm in aliases:
                    continue
                root = aliases.get(old_norm, old_norm)
                if root == new_norm:
                    continue
                aliases[new_norm] = root
                added += 1

            if added:
                transaction.set(
                    doc_ref,
                    {"aliases": aliases, "updatedAt": datetime.now(timezone.utc)},
                    merge=True,
                )
            return added

        return await _txn(transaction)

    async def seed_legacy(self, series_id: str, seed_data: dict) -> bool:
        """One-time backfill entry point (#770 task 1, `scripts/backfill_location_registry.py`).

        Seeds a series' registry from its newest episode's IdConverter glossary
        + storyboard so numbers already burned into that series' existing
        background docs keep resolving to the same plates. Never overwrites an
        existing registry doc — a series a storyboard job has already run
        against under #769 owns its own state, and re-seeding it would be a
        data race with live jobs, not a backfill. Returns False (no write) when
        one already exists, which is what makes re-running the script a no-op.
        """
        if not series_id:
            return False
        doc_ref = self._doc_ref(series_id)
        snapshot = await doc_ref.get()
        if snapshot.exists:
            return False
        await doc_ref.set(
            {
                "slugs": {},
                "aliases": {},
                "rawVariants": {},
                "nextNumber": 1,
                **seed_data,
                "updatedAt": datetime.now(timezone.utc),
                "seededFrom": "legacy-backfill",
            }
        )
        return True


_location_registry_service: "LocationRegistryService | None" = None


def get_location_registry_service() -> LocationRegistryService:
    """Get or create the LocationRegistryService singleton."""
    global _location_registry_service
    if _location_registry_service is None:
        _location_registry_service = LocationRegistryService()
    return _location_registry_service


class CharacterRegistryService:
    """Series-scoped character ID registry (#984): one ID name part per person.

    `series/{series_id}/characterRegistry/map` maps a Korean name key to the name part of its
    variant IDs (see `app.core.character_registry` for the doc shape and the rules). `resolve`
    runs the pure `apply_registry` step inside a Firestore transaction, so two glossary jobs of
    one series can never hand one name part to two names.

    A series with no registry doc yet is seeded from the glossaries of its other projects,
    oldest first, so the first project that ever ran sets the spelling. The seed reads happen
    outside the transaction (it cannot run the `seriesId` query and would hold its lock across
    many reads); inside it the seed is used only if the doc is still missing.

    Jobs without a `series_id` get `({}, empty report)`: nothing to join on.
    """

    COLLECTION = "series"
    REGISTRY_COLLECTION = "characterRegistry"
    KIND = "character"

    def __init__(self) -> None:
        self.db = get_db()

    def _doc_ref(self, series_id: str) -> DocumentReference:
        return (
            self.db.collection(self.COLLECTION)
            .document(series_id)
            .collection(self.REGISTRY_COLLECTION)
            .document("map")
        )

    @staticmethod
    def _created_key(project: dict) -> float:
        """Sort key for `createdAt`: a datetime, or a number in seconds or milliseconds."""
        value = project.get("createdAt")
        if isinstance(value, datetime):
            return value.timestamp()
        if isinstance(value, (int, float)):
            return value / 1000 if value > 1e11 else float(value)
        return 0.0

    async def _seed_from_series(self, series_id: str, current_project_id: str) -> dict | None:
        """Registry doc folded from the series' other projects' glossaries, oldest first."""
        projects = []
        async for doc in self.db.collection("projects").where("seriesId", "==", series_id).stream():
            if doc.id != current_project_id:
                projects.append((doc.id, doc.to_dict() or {}))
        projects.sort(key=lambda item: (self._created_key(item[1]), item[0]))

        seed: dict[str, Any] = {"names": {}}
        id_converter = get_id_converter_service()
        for project_id, _data in projects:
            data = await id_converter.get_data(project_id)
            glossary = (data or {}).get("glossary") or []
            _, update, _ = apply_registry(seed, glossary, project_id, kind=self.KIND)
            if update:
                seed["names"].update(update["names"])
        return seed if seed["names"] else None

    async def resolve(
        self, series_id: str | None, project_id: str, entities: list[dict]
    ) -> tuple[dict[str, str], dict]:
        """`({old_id: new_id}, report)` for the characters in `entities`.

        New names are registered in the same transaction that read the registry.
        """
        if not series_id:
            return {}, {"joins": [], "registered": [], "candidates": [], "skipped": []}

        doc_ref = self._doc_ref(series_id)
        existing = await doc_ref.get()
        seed = None if existing.exists else await self._seed_from_series(series_id, project_id)

        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> tuple[dict[str, str], dict]:
            snapshot = await doc_ref.get(transaction=transaction)
            exists = snapshot.exists
            data = (snapshot.to_dict() if exists else seed) or {}
            rewrites, update, report = apply_registry(data, entities, project_id, kind=self.KIND)
            write: dict[str, Any] = {}
            if not exists and seed:
                write["names"] = dict(seed["names"])
                write["seededFrom"] = "series-glossaries"
            if update:
                write.setdefault("names", {}).update(update["names"])
            if write:
                write["updatedAt"] = datetime.now(timezone.utc)
                transaction.set(doc_ref, write, merge=True)
            return rewrites, report

        return await _txn(transaction)


_character_registry_service: "CharacterRegistryService | None" = None


def get_character_registry_service() -> CharacterRegistryService:
    """Get or create the CharacterRegistryService singleton."""
    global _character_registry_service
    if _character_registry_service is None:
        _character_registry_service = CharacterRegistryService()
    return _character_registry_service


class PlaceRegistryService(CharacterRegistryService):
    """Series-scoped place ID registry (#985): one `L_` slug per place across a series.

    Same transaction, seeding and doc shape as `CharacterRegistryService`, on
    `series/{series_id}/placeRegistry/map`, with `apply_registry(kind="location")`: values are
    whole slugs after `L_`, single-variant places only, bare generic place names never join.
    The location *numbers* doc (`locationRegistry/map`, `LocationRegistryService`) is not touched.
    """

    REGISTRY_COLLECTION = "placeRegistry"
    KIND = "location"


_place_registry_service: "PlaceRegistryService | None" = None


def get_place_registry_service() -> PlaceRegistryService:
    """Get or create the PlaceRegistryService singleton."""
    global _place_registry_service
    if _place_registry_service is None:
        _place_registry_service = PlaceRegistryService()
    return _place_registry_service


class StoryboardService:
    """Service for updating storyboard data in project Firestore."""

    def __init__(self) -> None:
        self.db = get_db()

    def _storyboard_ref(self, project_id: str) -> DocumentReference:
        """Get document reference for storyboard/data."""
        return (
            self.db.collection("projects")
            .document(project_id)
            .collection("storyboard")
            .document("data")
        )

    def _voice_prompts_ref(self, project_id: str) -> DocumentReference:
        """Get document reference for storyboard/voicePrompts."""
        return (
            self.db.collection("projects")
            .document(project_id)
            .collection("storyboard")
            .document("voicePrompts")
        )

    def _scene_ref(self, project_id: str, scene_index: int) -> DocumentReference:
        """Get document reference for a scene."""
        return (
            self.db.collection("projects")
            .document(project_id)
            .collection("storyboard")
            .document("data")
            .collection("scenes")
            .document(f"scene_{scene_index}")
        )

    def _clip_ref(self, project_id: str, scene_index: int, clip_index: int) -> DocumentReference:
        """Get document reference for a clip within a scene."""
        return (
            self.db.collection("projects")
            .document(project_id)
            .collection("storyboard")
            .document("data")
            .collection("scenes")
            .document(f"scene_{scene_index}")
            .collection("clips")
            .document(f"clip_{clip_index}")
        )

    async def save_storyboard(
        self,
        project_id: str,
        scenes: list[dict],
        voice_prompts: list[dict],
        character_id_summary: list[dict] | None = None,
        genre: str | None = None,
        job_id: str | None = None,
        glossary_version: int | None = None,
        llm_provider: str | None = None,
        llm_model: str | None = None,
    ) -> None:
        """
        Save storyboard results to Firestore.

        This saves:
        - Storyboard metadata to storyboard/data
        - Voice prompts to storyboard/voicePrompts
        - Each scene to storyboard/data/scenes/scene_{index}
        - Each clip to storyboard/data/scenes/scene_{index}/clips/clip_{index}

        Args:
            project_id: The project ID
            scenes: List of scene objects with clips
            voice_prompts: List of voice prompt objects
            character_id_summary: List of character ID summary objects
            genre: Detected genre string
            job_id: Optional job ID for tracking
            glossary_version: Glossary version this storyboard was generated from (#771 B2-c)
            llm_provider: LLM provider that produced this storyboard (#865 provenance)
            llm_model: LLM model that produced this storyboard (#865 provenance)
        """
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        # Save storyboard metadata
        storyboard_data: dict[str, Any] = {
            "generatedAt": SERVER_TIMESTAMP,
            "aspectRatio": "16:9",
        }
        if job_id:
            storyboard_data["jobId"] = job_id
        if character_id_summary is not None:
            storyboard_data["characterIdSummary"] = character_id_summary
        if genre is not None:
            storyboard_data["genre"] = genre
        if glossary_version is not None:
            storyboard_data["glossaryVersion"] = glossary_version
        if llm_provider is not None:
            storyboard_data["llmProvider"] = llm_provider
        if llm_model is not None:
            storyboard_data["llmModel"] = llm_model

        await self._storyboard_ref(project_id).set(storyboard_data, merge=True)
        logger.debug(f"Saved storyboard metadata for project {project_id}")

        # Save voice prompts
        if voice_prompts:
            await self._voice_prompts_ref(project_id).set({"prompts": voice_prompts})
            logger.debug(f"Saved {len(voice_prompts)} voice prompts for project {project_id}")

        # Save scenes and clips
        for scene_index, scene in enumerate(scenes):
            # Save scene
            scene_data = {
                "sceneIndex": scene_index,
                "sceneTitle": scene.get("sceneTitle", ""),
                # #807: stage-05 scene identity, attached to the result by the storyboard
                # handler. Same write-only-when-present rule as the clip uids below.
                **({"sceneUid": scene["sceneUid"]} if scene.get("sceneUid") else {}),
                # #978: the character reference format this scene's prompts were built with.
                **({"characterRefFormat": scene["characterRefFormat"]} if scene.get("characterRefFormat") else {}),
            }
            await self._scene_ref(project_id, scene_index).set(scene_data)

            # Save clips for this scene
            clips = scene.get("clips", [])
            for clip_index, clip in enumerate(clips):
                clip_data = self._build_clip_data(clip_index, clip)
                # Debug: log attention field presence on first clip of first scene
                if scene_index == 0 and clip_index == 0:
                    logger.debug(
                        "[FIRESTORE] Saving clip 0-0 attention fields — "
                        "attentionDevice=%r, attentionAction=%r, attentionExpression=%r, attentionMood=%r | "
                        "imagePromptA present=%s, imagePromptB present=%s, imagePromptC present=%s, imagePromptD present=%s",
                        clip_data.get("attentionDevice"),
                        clip_data.get("attentionAction"),
                        clip_data.get("attentionExpression"),
                        clip_data.get("attentionMood"),
                        bool(clip_data.get("imagePromptA")),
                        bool(clip_data.get("imagePromptB")),
                        bool(clip_data.get("imagePromptC")),
                        bool(clip_data.get("imagePromptD")),
                    )
                await self._clip_ref(project_id, scene_index, clip_index).set(clip_data)

            logger.debug(f"Saved scene {scene_index} with {len(clips)} clips for project {project_id}")

        logger.info(f"Saved complete storyboard for project {project_id}: {len(scenes)} scenes")

    @staticmethod
    def _build_clip_data(clip_index: int, clip: dict) -> dict:
        """Build the clip document payload shared by the flat and per-part paths."""
        return {
            "clipIndex": clip_index,
            # #807: stage-05 identity, attached to the result by the storyboard
            # handler. Absent on legacy runs and on any scene the handler's
            # clip-count guard skipped, so it is written only when present.
            **({"clipUid": clip["clipUid"]} if clip.get("clipUid") else {}),
            **({"sceneUid": clip["sceneUid"]} if clip.get("sceneUid") else {}),
            # #809: generation provenance — which provider/model/params produced
            # this clip. Stamped on the result by the storyboard handler; written
            # only when present so a legacy or non-storyboard writer leaves the
            # field missing rather than claiming an unknown producer.
            **{k: clip[k] for k in GENERATION_PROVENANCE_KEYS if clip.get(k)},
            "story": clip.get("story", ""),
            "imagePrompt": clip.get("imagePrompt", ""),
            "attentionDevice": clip.get("attentionDevice", ""),
            "imagePromptA": clip.get("imagePromptA", ""),
            "attentionAction": clip.get("attentionAction", ""),
            "imagePromptB": clip.get("imagePromptB", ""),
            "attentionExpression": clip.get("attentionExpression", ""),
            "imagePromptC": clip.get("imagePromptC", ""),
            "attentionMood": clip.get("attentionMood", ""),
            "imagePromptD": clip.get("imagePromptD", ""),
            "videoPrompt": clip.get("videoPrompt", ""),
            "soraVideoPrompt": clip.get("soraVideoPrompt", ""),
            "veoVideoPrompt": clip.get("veoVideoPrompt", ""),
            "videoPromptA": clip.get("videoPromptA", ""),
            "videoPromptB": clip.get("videoPromptB", ""),
            "videoPromptC": clip.get("videoPromptC", ""),
            "videoPromptD": clip.get("videoPromptD", ""),
            "backgroundPrompt": clip.get("backgroundPrompt", ""),
            "backgroundId": clip.get("backgroundId", ""),
            "backgroundIdA": clip.get("backgroundIdA", ""),
            "backgroundIdB": clip.get("backgroundIdB", ""),
            "backgroundIdC": clip.get("backgroundIdC", ""),
            "backgroundIdD": clip.get("backgroundIdD", ""),
            "dialogue": clip.get("dialogue", ""),
            "dialogueEn": clip.get("dialogueEn", ""),
            # #938: written only when present, like the uids above.
            **({"speaker": clip["speaker"]} if clip.get("speaker") else {}),
            **({"glossaryIdLeaks": clip["glossaryIdLeaks"]} if clip.get("glossaryIdLeaks") else {}),
            "narration": clip.get("narration", ""),
            "narrationEn": clip.get("narrationEn", ""),
            "sfx": clip.get("sfx", ""),
            "sfxEn": clip.get("sfxEn", ""),
            "bgm": clip.get("bgm", ""),
            "bgmEn": clip.get("bgmEn", ""),
            "length": clip.get("length", ""),
            "accumulatedTime": clip.get("accumulatedTime", ""),
            "trailerScriptKo": clip.get("trailerScriptKo", ""),
            "trailerScriptEn": clip.get("trailerScriptEn", ""),
            "imageRef": "",  # Empty until image is generated
            "selectedBgId": None,  # User selection
        }

    def _part_ref(self, project_id: str, part_index: int) -> DocumentReference:
        """Get document reference for the per-part root (storyboard/data/parts/part_{N})."""
        return (
            self._storyboard_ref(project_id)
            .collection("parts")
            .document(f"part_{part_index}")
        )

    async def _clear_part(self, project_id: str, part_index: int) -> None:
        """Delete a part's scenes, clips, meta and voice prompts.

        Mirrors the frontend's `clearStoryboardPart`. Without it a regenerate that
        yields fewer clips than before would leave the old trailing clips behind.
        """
        part_ref = self._part_ref(project_id, part_index)
        for scene_doc in await part_ref.collection("scenes").get():
            for clip_doc in await scene_doc.reference.collection("clips").get():
                await clip_doc.reference.delete()
            await scene_doc.reference.delete()
        await part_ref.collection("meta").document("data").delete()
        await part_ref.collection("voicePrompts").document("data").delete()

    async def save_storyboard_part(
        self,
        project_id: str,
        part_index: int,
        scenes: list[dict],
        voice_prompts: list[dict],
        character_id_summary: list[dict] | None = None,
        genre: str | None = None,
        llm_provider: str | None = None,
        llm_model: str | None = None,
    ) -> None:
        """Write a storyboard to the per-part path (storyboard/data/parts/part_{N}/...).

        Direction Analysis reads this path and is chained the moment the storyboard
        job completes, so the backend owns this write (#956). The frontend used to
        write it after seeing the completed job, which left DA reading the previous
        storyboard.
        """
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        await self._clear_part(project_id, part_index)

        part_ref = self._part_ref(project_id, part_index)
        # Firestore needs the parent part doc to exist for its subcollections.
        await part_ref.set({"partIndex": part_index}, merge=True)

        meta: dict[str, Any] = {"partIndex": part_index, "generatedAt": SERVER_TIMESTAMP}
        if character_id_summary is not None:
            meta["characterIdSummary"] = character_id_summary
        if genre is not None:
            meta["genre"] = genre
        if llm_provider is not None:
            meta["llmProvider"] = llm_provider
        if llm_model is not None:
            meta["llmModel"] = llm_model
        await part_ref.collection("meta").document("data").set(meta, merge=True)
        await part_ref.collection("voicePrompts").document("data").set({"prompts": voice_prompts})

        for scene_index, scene in enumerate(scenes):
            scene_data = {
                "sceneIndex": scene_index,
                "partIndex": part_index,
                "sceneTitle": scene.get("sceneTitle", ""),
                **({"sceneUid": scene["sceneUid"]} if scene.get("sceneUid") else {}),
                # #978: the character reference format this scene's prompts were built with.
                **({"characterRefFormat": scene["characterRefFormat"]} if scene.get("characterRefFormat") else {}),
            }
            await part_ref.collection("scenes").document(f"scene_{scene_index}").set(scene_data)

            for clip_index, clip in enumerate(scene.get("clips", [])):
                clip_data = self._build_clip_data(clip_index, clip)
                clip_data["partIndex"] = part_index
                # Fields the frontend writes to the per-part path that the flat path omits.
                for key in ("imagePromptEnd", "pixAiPrompt", "patternBeat", "patternBeatIndex", "directionRuleIds"):
                    if clip.get(key) is not None:
                        clip_data[key] = clip[key]
                await self._part_clip_ref(project_id, part_index, scene_index, clip_index).set(clip_data)

        logger.info(
            f"Saved per-part storyboard for project {project_id} part {part_index}: {len(scenes)} scenes"
        )

    async def update_storyboard_job_id(
        self,
        project_id: str,
        job_id: str | None,
    ) -> None:
        """
        Update the job ID in the storyboard metadata.

        Args:
            project_id: The project ID
            job_id: The job ID (or None to clear)
        """
        await self._storyboard_ref(project_id).set({"jobId": job_id}, merge=True)
        logger.debug(f"Updated storyboard jobId for project {project_id}: {job_id}")

    def _part_clip_ref(
        self, project_id: str, part_index: int, scene_index: int, clip_index: int
    ) -> "DocumentReference":
        """Get document reference for a clip within the per-part path."""
        return (
            self.db.collection("projects")
            .document(project_id)
            .collection("storyboard")
            .document("data")
            .collection("parts")
            .document(f"part_{part_index}")
            .collection("scenes")
            .document(f"scene_{scene_index}")
            .collection("clips")
            .document(f"clip_{clip_index}")
        )

    async def get_all_clips(self, project_id: str, part_index: int | None = None) -> list[dict]:
        """
        Read all storyboard clips for a project from Firestore.

        When part_index is provided, reads from the per-part path
        (storyboard/data/parts/part_{N}/scenes/...) which is the primary
        storage path used by the frontend. Falls back to the flat path
        (storyboard/data/scenes/...) when part_index is None.

        Returns a flat list of clip dicts, each with __scene_index and __clip_index injected,
        plus __scene_char_ref_format (#978): the scene's `characterRefFormat` stamp, if any.
        """
        if part_index is not None:
            scenes_ref = (
                self.db.collection("projects")
                .document(project_id)
                .collection("storyboard")
                .document("data")
                .collection("parts")
                .document(f"part_{part_index}")
                .collection("scenes")
            )
        else:
            scenes_ref = (
                self.db.collection("projects")
                .document(project_id)
                .collection("storyboard")
                .document("data")
                .collection("scenes")
            )

        scene_docs = await scenes_ref.get()
        clips: list[dict] = []
        for scene_doc in scene_docs:
            scene_data = scene_doc.to_dict() or {}
            scene_index = scene_data.get("sceneIndex", int(scene_doc.id.replace("scene_", "")))
            clips_ref = scene_doc.reference.collection("clips")
            clip_docs = await clips_ref.get()
            for clip_doc in clip_docs:
                clip_data = clip_doc.to_dict() or {}
                clip_data["__scene_index"] = scene_index
                clip_data["__clip_index"] = clip_data.get("clipIndex", int(clip_doc.id.replace("clip_", "")))
                clip_data["__doc_path"] = clip_doc.reference.path
                clip_data["__scene_char_ref_format"] = scene_data.get("characterRefFormat")
                clips.append(clip_data)

        clips.sort(key=lambda c: (c["__scene_index"], c["__clip_index"]))
        return clips

    async def update_clip_direction_analysis(
        self,
        project_id: str,
        scene_index: int,
        clip_index: int,
        direction_analysis: dict,
        video_prompt_a: str,
        video_prompt_b: str,
        video_prompt_c: str,
        video_prompt_d: str,
        part_index: int | None = None,
    ) -> None:
        """Write direction analysis and per-variant video prompts back to a clip.

        Writes to the flat path always (backward compat). When part_index is
        provided, also writes to the per-part path which is the primary path
        read by the frontend on reload.
        """
        update_payload = {
            "directionAnalysis": direction_analysis,
            "videoPrompt": video_prompt_a,
            "videoPromptA": video_prompt_a,
            "videoPromptB": video_prompt_b,
            "videoPromptC": video_prompt_c,
            "videoPromptD": video_prompt_d,
        }
        await self._clip_ref(project_id, scene_index, clip_index).update(update_payload)
        if part_index is not None:
            await self._part_clip_ref(project_id, part_index, scene_index, clip_index).set(update_payload, merge=True)

    async def update_clip_hard_scene(
        self,
        project_id: str,
        scene_index: int,
        clip_index: int,
        hard_scene: dict,
        part_index: int | None = None,
    ) -> str:
        """Write `directionAnalysis.hardScene` only if it still describes the clip's current text (#971).

        Direction Analysis can run again while the tagger is working, and that replaces the whole
        `directionAnalysis` object. So the clip is re-read inside a transaction and the write is
        dropped unless its effective texts hash to exactly the `byText` keys being written; the new
        DA run has its own tagging pass. Only the nested field is written, never the whole clip.

        The per-part path is authoritative when `part_index` is given, and the flat path is then
        mirrored under the same check (as `update_clip_direction_analysis` does), so a flat clip that
        belongs to another part is left alone.

        Returns "written", "stale" (hashes differ), or "skipped" (no clip or no Direction Analysis).
        """
        from app.core.hard_scene import effective_texts

        wanted = set(hard_scene.get("byText") or {})

        async def _write_if_current(ref: DocumentReference) -> str:
            transaction = self.db.transaction()

            @firestore.async_transactional
            async def _txn(transaction: firestore.AsyncTransaction) -> str:
                snapshot = await ref.get(transaction=transaction)
                da = (snapshot.to_dict() or {}).get("directionAnalysis") if snapshot.exists else None
                if not isinstance(da, dict) or not da:
                    return "skipped"
                if set(effective_texts(da)) != wanted:
                    return "stale"
                transaction.update(ref, {"directionAnalysis.hardScene": hard_scene})
                return "written"

            return await _txn(transaction)

        if part_index is None:
            return await _write_if_current(self._clip_ref(project_id, scene_index, clip_index))
        outcome = await _write_if_current(self._part_clip_ref(project_id, part_index, scene_index, clip_index))
        if outcome == "written":
            await _write_if_current(self._clip_ref(project_id, scene_index, clip_index))
        return outcome


class I2VScriptService:
    """Service for saving I2V storyboard results to project Firestore."""

    def __init__(self) -> None:
        self.db = get_db()

    def _data_ref(self, project_id: str) -> DocumentReference:
        """Get document reference for i2vScript/data."""
        return (
            self.db.collection("projects")
            .document(project_id)
            .collection("i2vScript")
            .document("data")
        )

    def _scene_ref(self, project_id: str, scene_index: int) -> DocumentReference:
        """Get document reference for a scene."""
        return (
            self.db.collection("projects")
            .document(project_id)
            .collection("i2vScript")
            .document("data")
            .collection("scenes")
            .document(f"scene_{scene_index}")
        )

    def _clip_ref(self, project_id: str, scene_index: int, clip_index: int) -> DocumentReference:
        """Get document reference for a clip within a scene."""
        return (
            self.db.collection("projects")
            .document(project_id)
            .collection("i2vScript")
            .document("data")
            .collection("scenes")
            .document(f"scene_{scene_index}")
            .collection("clips")
            .document(f"clip_{clip_index}")
        )

    async def save_i2v_storyboard(
        self,
        project_id: str,
        scenes: list[dict],
        voice_prompts: list[dict],
        metadata: dict | None = None,
        job_id: str | None = None,
    ) -> None:
        """
        Save I2V storyboard results to Firestore.

        Writes to projects/{projectId}/i2vScript/ subcollection,
        matching the frontend's expected structure.

        Args:
            project_id: The project ID
            scenes: List of scene objects with clips
            voice_prompts: List of voice prompt objects
            metadata: Optional metadata (targetDuration, conditions, etc.)
            job_id: Optional job ID for tracking
        """
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        # Save metadata
        meta_data: dict[str, Any] = {
            "updatedAt": SERVER_TIMESTAMP,
        }
        if metadata:
            meta_data.update(metadata)
        if job_id:
            meta_data["jobId"] = job_id

        await self._data_ref(project_id).set(meta_data, merge=True)
        logger.debug(f"Saved I2V script metadata for project {project_id}")

        # Save voice prompts
        if voice_prompts:
            voice_ref = (
                self.db.collection("projects")
                .document(project_id)
                .collection("i2vScript")
                .document("voicePrompts")
            )
            await voice_ref.set({"prompts": voice_prompts})
            logger.debug(f"Saved {len(voice_prompts)} I2V voice prompts for project {project_id}")

        # Save scenes and clips
        for scene_index, scene in enumerate(scenes):
            scene_data = {
                "sceneIndex": scene_index,
                "sceneTitle": scene.get("sceneTitle", ""),
                "actionScript": scene.get("actionScript", ""),
            }
            await self._scene_ref(project_id, scene_index).set(scene_data)

            clips = scene.get("clips", [])
            for clip_index, clip in enumerate(clips):
                clip_data = {
                    "clipIndex": clip_index,
                    "referenceImageIndex": clip.get("referenceImageIndex", 0),
                    "refFileName": clip.get("refFileName", ""),
                    "pixAiPrompt": clip.get("pixAiPrompt", ""),
                    "facePresent": clip.get("facePresent"),
                    "story": clip.get("story", ""),
                    "storyDetailKo": clip.get("storyDetailKo", ""),
                    "storyGroupLabel": clip.get("storyGroupLabel", ""),
                    "storyGroupSize": clip.get("storyGroupSize"),
                    "clipNarrative": clip.get("clipNarrative", ""),
                    "imagePrompt": clip.get("imagePrompt", ""),
                    "imagePromptEnd": clip.get("imagePromptEnd", ""),
                    "videoPrompt": clip.get("videoPrompt", ""),
                    "videoApi": clip.get("videoApi", "Grok"),
                    "soraVideoPrompt": clip.get("soraVideoPrompt", ""),
                    "backgroundPrompt": clip.get("backgroundPrompt", ""),
                    "backgroundId": clip.get("backgroundId", ""),
                    "dialogue": clip.get("dialogue", ""),
                    "dialogueEn": clip.get("dialogueEn", ""),
                    "sfx": clip.get("sfx", ""),
                    "sfxEn": clip.get("sfxEn", ""),
                    "bgm": clip.get("bgm", ""),
                    "bgmEn": clip.get("bgmEn", ""),
                    "length": clip.get("length", ""),
                    "accumulatedTime": clip.get("accumulatedTime", ""),
                    "cameraComposition": clip.get("cameraComposition"),
                }
                await self._clip_ref(project_id, scene_index, clip_index).set(clip_data)

            logger.debug(f"Saved I2V scene {scene_index} with {len(clips)} clips for project {project_id}")

        logger.info(f"Saved complete I2V storyboard for project {project_id}: {len(scenes)} scenes")


# Lazy service instances
_job_queue_service: JobQueueService | None = None
_video_clip_service: VideoClipService | None = None
_image_frame_service: ImageFrameService | None = None
_bg_angle_service: BackgroundAngleService | None = None
_prop_design_sheet_service: PropDesignSheetService | None = None
_id_converter_service: IdConverterService | None = None
_story_splits_service: StorySplitsService | None = None
_episode_series_service: "EpisodeSeriesService | None" = None
_series_video_guide_service: "SeriesVideoGuideService | None" = None
_storyboard_service: StoryboardService | None = None
_i2v_script_service: I2VScriptService | None = None


def get_job_queue_service() -> JobQueueService:
    """Get or create JobQueueService instance."""
    global _job_queue_service
    if _job_queue_service is None:
        _job_queue_service = JobQueueService()
    return _job_queue_service


def get_video_clip_service() -> VideoClipService:
    """Get or create VideoClipService instance."""
    global _video_clip_service
    if _video_clip_service is None:
        _video_clip_service = VideoClipService()
    return _video_clip_service


def get_image_frame_service() -> ImageFrameService:
    """Get or create ImageFrameService instance."""
    global _image_frame_service
    if _image_frame_service is None:
        _image_frame_service = ImageFrameService()
    return _image_frame_service


def get_bg_angle_service() -> BackgroundAngleService:
    """Get or create BackgroundAngleService instance."""
    global _bg_angle_service
    if _bg_angle_service is None:
        _bg_angle_service = BackgroundAngleService()
    return _bg_angle_service


def get_prop_design_sheet_service() -> PropDesignSheetService:
    """Get or create PropDesignSheetService instance."""
    global _prop_design_sheet_service
    if _prop_design_sheet_service is None:
        _prop_design_sheet_service = PropDesignSheetService()
    return _prop_design_sheet_service


# --- RC4 SA-P4 N2-1a-3b-1: the ledger's condition guard and its transactional readers ----------------------------
#
# Owner decisions D-3b-1 to D-3b-10 and D-3b1-1 to D-3b1-4. Every writer that can change which condition facts the
# resolver sees reads and updates one guard document per series (per project without one) in its own transaction, so
# two such writers can never commit on the same stale view: correctness comes from the conflict on that document, never
# from its revision. The order, identity and ledger facts a guarded decision needs are read inside that transaction too.

LEDGER_GUARD_SCHEMA = 1
LEDGER_GUARD_OPS = ("heal_approve", "heal_create", "fact_create", "entry_update", "episode_order")
_LEDGER_GUARD_COLLECTION = "rc3LedgerGuards"
_LEDGER_GUARD_DOC = "conditions"
# The google-cloud-firestore message when a transaction's retries are exhausted (``_EXCEED_ATTEMPTS_TEMPLATE``, 2.34.1);
# the SDK raises it as a ValueError chained from the last Aborted.
_RETRIES_EXHAUSTED = "Failed to commit transaction in "


@dataclass(frozen=True)
class LedgerGuardState:
    """A condition guard as one transaction read it. ``exists`` False: the transaction creates it (revision 1)."""

    ref: Any
    scope: str
    scope_id: str
    exists: bool
    revision: int


@dataclass
class LedgerGuardAttempt:
    """One transaction attempt's guard bookkeeping: whether it wrote the guard, whether that write creates it, and how
    many other documents the attempt creates (a duplicate among those is never retried as a guard race)."""

    written: bool = False
    created: bool = False
    other_creates: int = 0


@dataclass(frozen=True)
class ConditionContext:
    """What one transaction read for a guarded condition write (``_read_condition_snapshot``). Nothing in it comes from
    the client: the owner and the series are the project document's, read in the same transaction."""

    project_id: str
    project: dict
    owner_uid: str
    series_id: str | None
    guard: LedgerGuardState
    timeline: bool
    registry: bool
    earlier: tuple
    rank: dict
    index: dict | None
    entries: tuple
    subject: dict | None
    reads: int


class _LedgerReads:
    """Documents read (a query that returns none counts as one, as Firestore bills it)."""

    def __init__(self) -> None:
        self.count = 0

    def add(self, documents: int) -> None:
        self.count += max(1, documents)


def _plain_id(value: Any) -> bool:
    return isinstance(value, str) and bool(value) and "/" not in value


def _ledger_guard_problem(data: Any, scope: str, scope_id: str) -> str | None:
    """Why a stored guard cannot be trusted (D-3b1, fail closed), or None."""
    if not isinstance(data, dict):
        return "fields"
    schema = data.get("schema")
    if not isinstance(schema, int) or isinstance(schema, bool) or schema != LEDGER_GUARD_SCHEMA:
        return "schema"
    if data.get("scope") != scope:
        return "scope"
    if data.get("scopeId") != scope_id:
        return "scopeId"
    revision = data.get("revision")
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
        return "revision"
    last = data.get("lastWrite")
    if "updatedAt" not in data or not (isinstance(data.get("updatedByUid"), str) and data["updatedByUid"]) \
            or not isinstance(last, dict) or last.get("op") not in LEDGER_GUARD_OPS \
            or not _plain_id(last.get("projectId")) \
            or not (last.get("entryId") is None or isinstance(last.get("entryId"), str)):
        return "fields"
    return None


def _identity_problem(registries: dict[str, Any], glossaries: dict[str, Any]) -> str | None:
    """Why the series identity data cannot be read as ``series_index`` reads it (malformed), or None. A missing
    registry or glossary document is not a problem: it reads as empty, as ``entity_index`` reads it (D-3b1-1)."""
    for kind, registry in registries.items():
        if not isinstance(registry, dict):
            return f"{kind} registry"
        for field in ("nameAliases", "nameSplits", "names"):
            if registry.get(field) is not None and not isinstance(registry.get(field), dict):
                return f"{kind} registry {field}"
        if any(v is not None and not isinstance(v, list) for v in (registry.get("nameSplits") or {}).values()):
            return f"{kind} registry nameSplits"
    for project_id, glossary in glossaries.items():
        if not isinstance(glossary, list) or not all(isinstance(entity, dict) for entity in glossary):
            return f"glossary of {project_id}"
    return None


def _is_retry_exhaustion(exc: BaseException) -> bool:
    """The SDK's own "retries exhausted" error: exactly a ValueError, with its message, chained from Aborted."""
    from google.api_core.exceptions import Aborted

    return type(exc) is ValueError and isinstance(exc.__cause__, Aborted) and str(exc).startswith(_RETRIES_EXHAUSTED)


# RC4 SA-P4 N2-1a-3b-2 (D-3b2-9): the only fields a PD fact takes from the client; never ``shot_id`` (D-N3-10), nor
# anything the server decides (origin, status, confidence, actor, timestamps).
_LEDGER_FACT_FIELDS = ("entity_id", "attribute", "value", "scene_id", "name", "key", "detail", "permanence",
                       "source_refs")


class _LedgerNoChange(Exception):  # noqa: N818 - a control signal, not an error
    """D-3b2-1: an approved heal asked for again with its own target. Raised inside the guarded transaction so it ends
    with no write at all; ``approve_ledger_heal`` catches it outside ``_run_guarded`` and returns ``result``."""

    def __init__(self, result: dict) -> None:
        super().__init__("the heal is already approved with this target")
        self.result = result


# O-14 (2026-11-25): saves of one project's identity records that overlap collide on the project's links guard. A commit
# that collides waits for the others' locks while it holds its own (about 2 s on the emulator; not known for a real
# Firestore), so saves retried at once collide again in step until the SDK gives up. A save that collided therefore
# waits a random time, from none to a limit that grows past that lock wait, before it reads again. No wait before the
# first attempt: a save that meets no other is as fast as before.
IDENTITY_SAVE_ATTEMPTS = 8  # in all, across transactions
IDENTITY_SAVE_WAIT_S = 2.0  # the limit of the first wait; doubled for each further one, up to
IDENTITY_SAVE_MAX_WAIT_S = 8.0
# No attempt STARTS after this; one that started may still wait on a lock (the emulator's longest: about 30 s). The page's
# proxy ends the request at 60 s.
IDENTITY_SAVE_DEADLINE_S = 20.0


class IdentitySaveBusyError(Exception):
    """One identity record save used up its attempts or its time on collisions with other saves. Nothing was written."""


def _transaction_error(exc: BaseException) -> BaseException:
    """The error that ended a transaction. The SDK rolls back before it raises, so when that rollback fails too, its error
    is raised with the one before it as its context: the earliest one says what happened to the transaction. The gRPC
    error each of the SDK's errors is made from is not one of them."""
    import grpc

    ended: BaseException = exc
    at: BaseException | None = exc
    while at is not None:
        if not isinstance(at, grpc.RpcError):
            ended = at
        at = at.__context__
    return ended


def _finished(fields: dict) -> dict:
    """#1059: a review's fields, with the server time when they finish it."""
    if fields.get("status") not in rc3_semantic_review.TERMINAL:
        return fields
    return {**fields, "finishedAt": firestore.SERVER_TIMESTAMP}


class Rc3RunService:
    """RC3 test-lane run docs: ``projects/{projectId}/rc3Runs/{runId}`` (#980).

    Additive and read only by the RC3 Script page; ``copyProject`` does not copy it.
    Raw source and every call's request/reply live in S3, not here (1 MiB doc limit).
    """

    def __init__(self) -> None:
        self.db = get_db()

    def _doc_ref(self, project_id: str, run_id: str) -> DocumentReference:
        return (
            self.db.collection("projects")
            .document(project_id)
            .collection("rc3Runs")
            .document(run_id)
        )

    async def create_run(self, project_id: str, run_id: str, data: dict) -> None:
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        await self._doc_ref(project_id, run_id).set({**_with_profile(data), "createdAt": SERVER_TIMESTAMP})

    async def update_run(self, project_id: str, run_id: str, fields: dict) -> None:
        """Merge ``fields`` onto the run. Never touches ``approval``."""
        if "approval" in fields:
            raise ValueError("The backend never writes a run's approval")
        await self._doc_ref(project_id, run_id).update(fields)

    async def get_run(self, project_id: str, run_id: str) -> dict | None:
        snapshot = await self._doc_ref(project_id, run_id).get()
        return snapshot.to_dict() if snapshot.exists else None

    MAX_SCRIPT_EDITS = 500

    async def apply_script_edit(
        self,
        project_id: str,
        run_id: str,
        base_digest: str,
        new_script: dict,
        views: dict,
        records: list[dict],
        editor: dict,
        reason: str | None,
        check_errors: list[str] | None = None,
        check_error_refs: dict | None = None,
        source_checks: dict | None = None,
        fidelity: dict | None = None,
        category: str | None = None,
    ) -> int:
        """Write one accepted PD edit atomically (#995 D3, D4, D8).

        Audit P0.3: ``check_errors`` (with the workflow contract) are the errors the edited script
        still has; without them the edit must be clean, as before.

        Audit P2: ``source_checks`` replaces the run's ``sourceChecks`` with the ones made for the
        edited script; None leaves them, stamped with the old script, for the page to show as stale.

        Audit F2: ``fidelity`` replaces the run's fidelity record with the edited script's
        (``rc3_fidelity.run_fidelity``: the contract check, or why the contract was not used).

        Re-reads the run inside the transaction: refuses unless it is ``ready`` and its
        ``views.scriptDigest`` still equals ``base_digest``. Sets ``modelScript`` once (the
        script as it stood before the first edit), replaces ``script``/``views``, clears
        ``checkErrors``, and appends one ``edits`` record per entry in ``records``. Never
        touches ``approval``: it stops matching the new digest by itself. Returns the number
        of records appended.
        """
        doc_ref = self._doc_ref(project_id, run_id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> int:
            snapshot = await doc_ref.get(transaction=transaction)
            if not snapshot.exists:
                raise Rc3ScriptEditRefused("run_not_found", f"RC3 run {run_id} not found")
            run = snapshot.to_dict() or {}
            if run.get("status") != "ready":
                raise Rc3ScriptEditRefused("run_not_editable", "Only a ready run can be edited")
            if (run.get("views") or {}).get("scriptDigest") != base_digest:
                raise Rc3ScriptEditRefused("script_changed", "The script changed since it was loaded")
            if len(run.get("edits") or []) + len(records) > self.MAX_SCRIPT_EDITS:
                raise Rc3ScriptEditRefused("edit_limit", "Too many edits on this run")

            now = datetime.now(timezone.utc)
            new_digest = views["scriptDigest"]
            stamped = [
                {
                    **record,
                    "reason": reason,
                    # #1072: only when the PD chose one (and the route let it through).
                    **({"category": category} if category is not None else {}),
                    "baseDigest": base_digest,
                    "newDigest": new_digest,
                    "by": {"id": editor["id"], "name": editor["name"]},
                    "at": now,
                }
                for record in records
            ]
            fields: dict[str, Any] = {
                "script": new_script,
                "views": views,
                "checkErrors": list(check_errors or []),
                "checkErrorRefs": dict(check_error_refs or {}),
                "edited": True,
                "edits": firestore.ArrayUnion(stamped),
            }
            if not run.get("modelScript"):
                fields["modelScript"] = run.get("script")
            if source_checks is not None:
                fields["sourceChecks"] = source_checks
            if fidelity is not None:
                fields["fidelity"] = fidelity
            transaction.update(doc_ref, fields)
            return len(stamped)

        return await _txn(transaction)

    MAX_DIRECTION_EDITS = 500

    async def apply_direction_edit(
        self,
        project_id: str,
        run_id: str,
        direction_id: str,
        base_digest: str,
        new_direction: dict,
        new_digest: str,
        records: list[dict],
        editor: dict,
        reason: str | None,
        check_errors: list[str] | None = None,
        staging_stale: dict | None = None,
        binding_details: list[dict] | None = None,
        shot_beats: dict[str, str] | None = None,
    ) -> int:
        """Write one accepted PD direction edit atomically (#996 D1, D6).

        R0.2: ``staging_stale`` (``rc3_scene_graph.staging_stale_record``) is written as ``stagingStale``: the edit left
        the staging for another version of the shots (None when it did not, which clears an earlier one).
        ``shot_beats`` (#1027 S3) maps shot IDs to their current beat text; they are merged into
        the direction's ``shotBeats`` in the same write, clearing those shots' notes. A direction
        with no ``shotBeats`` (old direction) is left alone. A ``keep`` record (every record is
        one) writes the pins and the record only: the direction, its digest and ``edited`` stay.

        Re-reads the run and direction inside the transaction: refuses unless the direction
        is ``ready``, clean, current against the run's script, and its ``directionDigest``
        still equals ``base_digest``. Sets ``modelDirection`` once, replaces
        ``direction``/``directionDigest``, clears ``checkErrors`` and appends one ``edits``
        record per entry in ``records``. Never touches ``approval``. Returns the number of
        records appended.
        """
        from app.core import rc3_script

        run_ref = self._doc_ref(project_id, run_id)
        doc_ref = self._direction_ref(project_id, run_id, direction_id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> int:
            snapshot = await doc_ref.get(transaction=transaction)
            if not snapshot.exists:
                raise Rc3DirectionEditRefused(
                    "direction_not_found", f"RC3 direction {direction_id} not found"
                )
            doc = snapshot.to_dict() or {}
            if doc.get("directionDigest") != base_digest:
                raise Rc3DirectionEditRefused(
                    "direction_changed", "The direction changed since it was loaded"
                )
            own_errors = [e for e in doc.get("checkErrors") or [] if e != "STAGING_STALE"]  # R0.2: never alone
            if (
                doc.get("status") != "ready"
                or not doc.get("direction")
                or (own_errors and check_errors is None)
            ):
                raise Rc3DirectionEditRefused(
                    "direction_not_editable", "Only a ready, clean direction can be edited"
                )
            if doc.get("stateValidationSummary") is not None:
                # RC4 SA-P4 P4-C-7b (owner decision B8): re-checked inside the transaction, so no edit or reset of a
                # v4 direction is ever written, whatever the route saw.
                raise Rc3DirectionEditRefused("direction_not_editable", V4_NOT_EDITABLE_MESSAGE)
            run_snapshot = await run_ref.get(transaction=transaction)
            run = (run_snapshot.to_dict() or {}) if run_snapshot.exists else {}
            if not rc3_script.direction_is_current(run, doc):
                raise Rc3DirectionEditRefused(
                    "script_changed", "The script changed after this direction was made"
                )
            changed = await changed_sheets(self, project_id, doc)
            if changed:
                raise Rc3DirectionEditRefused("sheets_changed", sheets_changed_message(changed))
            if len(doc.get("edits") or []) + len(records) > self.MAX_DIRECTION_EDITS:
                raise Rc3DirectionEditRefused("edit_limit", "Too many edits on this direction")

            now = datetime.now(timezone.utc)
            stamped = [
                {
                    **record,
                    "reason": reason,
                    "baseDigest": base_digest,
                    "newDigest": new_digest,
                    "by": {"id": editor["id"], "name": editor["name"]},
                    "at": now,
                }
                for record in records
            ]
            keep_only = all(r.get("kind") == "keep" for r in records)
            fields: dict[str, Any] = {"edits": firestore.ArrayUnion(stamped)}
            if not keep_only:
                fields.update(
                    {
                        "direction": new_direction,
                        "directionDigest": new_digest,
                        "checkErrors": list(check_errors or []),
                        "edited": True,
                        "stagingStale": staging_stale,
                        **({"bindingDetails": binding_details} if binding_details is not None else {}),
                    }
                )
                if not doc.get("modelDirection"):
                    fields["modelDirection"] = doc.get("direction")
            if shot_beats and isinstance(doc.get("shotBeats"), dict):
                fields["shotBeats"] = {**doc["shotBeats"], **shot_beats}
            transaction.update(doc_ref, fields)
            return len(stamped)

        return await _txn(transaction)

    async def list_directions(self, project_id: str, run_id: str) -> list[dict]:
        ref = self._doc_ref(project_id, run_id).collection("directions")
        return [{**(doc.to_dict() or {}), "id": doc.id} async for doc in ref.stream()]

    # --- auto-start locks (#1023 S3): rc3Runs/{r}/autoStarts/{key}, backend-only ---------

    def _auto_start_ref(self, project_id: str, run_id: str, key: str) -> DocumentReference:
        return self._doc_ref(project_id, run_id).collection("autoStarts").document(key)

    async def claim_auto_start(
        self, project_id: str, run_id: str, key: str, data: dict
    ) -> bool:
        """Create the lock doc. ``False`` when it already exists (``create()`` is atomic)."""
        from google.api_core.exceptions import AlreadyExists
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        try:
            await self._auto_start_ref(project_id, run_id, key).create(
                {**data, "createdAt": SERVER_TIMESTAMP}
            )
        except AlreadyExists:
            return False
        return True

    async def get_auto_start(self, project_id: str, run_id: str, key: str) -> dict | None:
        snapshot = await self._auto_start_ref(project_id, run_id, key).get()
        return snapshot.to_dict() if snapshot.exists else None

    async def finish_auto_start(
        self,
        project_id: str,
        run_id: str,
        key: str,
        job_id: str | None,
        status: str = "started",
    ) -> None:
        await self._auto_start_ref(project_id, run_id, key).update(
            {"jobId": job_id, "status": status}
        )

    # --- meaning reviews (#1059): rc3Runs/{r}/semanticReviews/{jobId} ----------------------

    def _semantic_reviews(self, project_id: str, run_id: str) -> Any:
        return self._doc_ref(project_id, run_id).collection("semanticReviews")

    def _semantic_review_ref(self, project_id: str, run_id: str, review_id: str) -> DocumentReference:
        return self._semantic_reviews(project_id, run_id).document(review_id)

    async def create_semantic_review(self, project_id: str, run_id: str, review_id: str, fields: dict) -> None:
        """A review document without a job (``not_run``, D7)."""
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        await self._semantic_review_ref(project_id, run_id, review_id).set(
            {**_finished(fields), "createdAt": SERVER_TIMESTAMP}
        )

    async def update_semantic_review(self, project_id: str, run_id: str, review_id: str, fields: dict) -> None:
        """Merge ``fields`` onto the review; a finishing status also writes ``finishedAt``."""
        await self._semantic_review_ref(project_id, run_id, review_id).update(_finished(fields))

    async def get_semantic_review(self, project_id: str, run_id: str, review_id: str) -> dict | None:
        snapshot = await self._semantic_review_ref(project_id, run_id, review_id).get()
        return snapshot.to_dict() if snapshot.exists else None

    async def list_semantic_reviews(self, project_id: str, run_id: str) -> list[dict]:
        return [
            {**(doc.to_dict() or {}), "id": doc.id}
            async for doc in self._semantic_reviews(project_id, run_id).stream()
        ]

    async def list_storyboards(
        self, project_id: str, run_id: str, direction_id: str
    ) -> list[dict]:
        ref = self._direction_ref(project_id, run_id, direction_id).collection("storyboards")
        return [{**(doc.to_dict() or {}), "id": doc.id} async for doc in ref.stream()]

    def _direction_ref(
        self, project_id: str, run_id: str, direction_id: str
    ) -> DocumentReference:
        return self._doc_ref(project_id, run_id).collection("directions").document(direction_id)

    async def create_direction(
        self, project_id: str, run_id: str, direction_id: str, data: dict
    ) -> None:
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        await self._direction_ref(project_id, run_id, direction_id).set(
            {**_with_profile(data), "createdAt": SERVER_TIMESTAMP}
        )

    async def get_direction(
        self, project_id: str, run_id: str, direction_id: str
    ) -> dict | None:
        snapshot = await self._direction_ref(project_id, run_id, direction_id).get()
        return snapshot.to_dict() if snapshot.exists else None

    async def update_direction(
        self, project_id: str, run_id: str, direction_id: str, fields: dict
    ) -> None:
        """Merge ``fields`` onto a direction. Never touches ``approval``."""
        if "approval" in fields:
            raise ValueError("The backend never writes a direction's approval")
        await self._direction_ref(project_id, run_id, direction_id).update(fields)

    async def transact_direction(
        self, project_id: str, run_id: str, direction_id: str, decide: Any
    ) -> dict | None:
        """Slice 3 (review N1): ``decide(direction as it is now)`` inside one transaction, and its fields written there.
        ``decide`` returns the fields, or None to write nothing (the direction changed under the caller); it never
        writes ``approval``. Returns what was written, or None."""
        ref = self._direction_ref(project_id, run_id, direction_id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> dict | None:
            snapshot = await ref.get(transaction=transaction)
            fields = decide(snapshot.to_dict() if snapshot.exists else None)
            if not fields:
                return None
            if "approval" in fields:
                raise ValueError("The backend never writes a direction's approval")
            transaction.update(ref, fields)
            return fields

        return await _txn(transaction)

    @staticmethod
    def _scene_version_ref(direction_ref: Any, version_id: str) -> DocumentReference:
        return direction_ref.collection("sceneVersions").document(version_id)

    async def put_scene_versions(
        self, project_id: str, run_id: str, direction_id: str, versions: dict[str, dict]
    ) -> None:
        """Stage 2F: store scene versions (``rc4_staging_versions.version_docs``), ``directions/{d}/sceneVersions/{versionId}``.
        A version is never written over: its ID names its content, and the first one keeps its reason and time."""
        ref = self._direction_ref(project_id, run_id, direction_id)
        for version_id, version in versions.items():
            try:
                await self._scene_version_ref(ref, version_id).create(version)
            except AlreadyExists:
                continue

    async def get_scene_version(self, project_id: str, run_id: str, direction_id: str, version_id: str) -> dict | None:
        """Stage 2F: one scene as it was staged once, or None."""
        snapshot = await self._scene_version_ref(self._direction_ref(project_id, run_id, direction_id), version_id).get()
        return snapshot.to_dict() if snapshot.exists else None

    async def _new_scene_versions(self, transaction: Any, direction_ref: Any, fields: dict) -> tuple[dict, list]:
        """Stage 2F: ``fields`` without the scene versions a decision put in them (``rc4_staging_versions.versioned``), and
        those to create in the same ``transaction``, ``[(reference, version)]``. It reads, so it comes before the first write."""
        versions = fields.get("sceneVersions")
        if versions is None:
            return fields, []
        new = []
        for version_id, version in versions.items():
            ref = self._scene_version_ref(direction_ref, version_id)
            if not (await ref.get(transaction=transaction)).exists:
                new.append((ref, version))
        return {k: v for k, v in fields.items() if k != "sceneVersions"}, new

    async def change_staging(self, project_id: str, run_id: str, direction_id: str, decide: Any) -> dict:
        """Stage 2F: the one way a scene of a stored Direction gets other Staging (scenes staged again, an earlier version
        used again), in one transaction: all of it or nothing. ``decide(direction as it is now)`` returns the fields to write as
        ``rc4_staging_versions.versioned`` gives them (it refuses a change made for another Staging), or raises. Never
        ``approval``: an approval of other Staging stops standing by itself. Returns what was written."""
        ref = self._direction_ref(project_id, run_id, direction_id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> dict:
            snapshot = await ref.get(transaction=transaction)
            if not snapshot.exists:
                raise ValueError(f"RC3 direction {direction_id} not found")
            fields = decide(snapshot.to_dict() or {})
            if "approval" in fields:
                raise ValueError("The backend never writes a direction's approval")
            if not {"sceneGraphs", "stagingRecord", "sceneVersions"} <= set(fields):
                raise ValueError("A change of Staging is written only with its record and its versions")
            fields, versions = await self._new_scene_versions(transaction, ref, fields)
            for version_ref, version in versions:
                transaction.create(version_ref, version)
            transaction.update(ref, fields)
            return fields

        return await _txn(transaction)

    async def decide_position(self, project_id: str, run_id: str, direction_id: str, decide: Any) -> dict:
        """Stage 4A: one answer about where people or doors are, in one transaction. ``decide(direction as it is now)`` returns
        ``(decision, fields)`` as ``rc4_position_review.decided`` gives them, or raises. The decision is created and never changed
        (``positionDecisions/{decisionId}``). Returns it. Never ``approval``: it stops standing by itself."""
        from app.core import rc4_position_review

        ref = self._direction_ref(project_id, run_id, direction_id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> dict:
            snapshot = await ref.get(transaction=transaction)
            if not snapshot.exists:
                raise rc4_position_review.PositionDecisionError("not_found", "The Direction is gone", 404)
            decision, fields = decide(snapshot.to_dict() or {})
            if set(fields) != {rc4_position_review.FIELD}:
                raise ValueError("An answer about positions writes nothing else on the Direction")
            transaction.create(ref.collection(rc4_position_review.DECISIONS).document(decision["decisionId"]), decision)
            transaction.update(ref, fields)
            return decision

        return await _txn(transaction)

    async def scene_restaging(self, project_id: str, run_id: str, direction_id: str, restaging_id: str | None, decide: Any) -> dict | None:
        """Stage 4B: one step of a scene staged again, in one transaction. ``decide(rc4_scene_restage.Moment)`` returns None (nothing
        is written) or ``{attempt, fields?, absent?}``: the attempt's whole document (``sceneRestagings/{id}``), which the Direction then names as
        its latest unless a later one has taken its place, and, for an approval or an undo, the Direction's fields with their scene
        versions, as ``rc4_staging_versions.versioned`` gives them. Stage 4C: or with their words written again and what follows from those,
        and no staging. Stage 4D: or with one scene's shots replaced and their staging. ``absent`` names the fields its undo takes away again. Never ``approval``: it stops standing by itself."""
        from app.core import rc4_direction_positions
        from app.core import rc4_scene_restage as core
        from app.services.rc4_scene_restage import Moment

        run_ref, ref = self._doc_ref(project_id, run_id), self._direction_ref(project_id, run_id, direction_id)
        attempts = ref.collection(core.COLLECTION)

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> dict | None:
            snapshot, run_snapshot = await ref.get(transaction=transaction), await run_ref.get(transaction=transaction)
            if not snapshot.exists or not run_snapshot.exists:
                raise core.SceneRestageError("not_found", "The Direction is gone", 404)
            doc = snapshot.to_dict() or {}
            created = doc.get("createdAt")
            newer = [] if created is None else await (
                run_ref.collection("directions").where("createdAt", ">", created).select(["createdAt"]).limit(1).get(transaction=transaction))
            answers = [s.to_dict() or {} for s in await ref.collection("stateAnswers").get(transaction=transaction)]
            named = (doc.get(core.FIELD) or {}).get("id")
            read = {i: (await attempts.document(i).get(transaction=transaction)).to_dict() for i in {restaging_id, named} - {None}}
            done = decide(Moment(doc, run_snapshot.to_dict() or {}, answers, created is None or bool(newer), read.get(restaging_id), read.get(named)))
            if done is None:
                return None
            attempt, fields = done["attempt"], dict(done.get("fields") or {})
            absent = set(done.get("absent") or [])
            words = {"direction", "directionDigest", "sceneGraphDigest", rc4_direction_positions.KEY} <= set(fields) and "sceneGraphs" not in fields
            if attempt["id"] != restaging_id or "approval" in {*fields, *absent} or (
                    fields and not words and not {"sceneGraphs", "stagingRecord", "sceneVersions"} <= set(fields)):
                raise ValueError("A scene staged again is written whole, with its versions, and never with an approval")
            fields, versions = await self._new_scene_versions(transaction, ref, fields)
            for version_ref, version in versions:
                transaction.create(version_ref, version)
            transaction.set(attempts.document(restaging_id), attempt)
            if read.get(restaging_id) is None or named == restaging_id:
                fields[core.FIELD] = {k: attempt[k] for k in ("id", "sceneId", "status", "startedAt")}
            fields.update(dict.fromkeys(absent, firestore.DELETE_FIELD))
            if fields:
                transaction.update(ref, fields)
            return done

        return await _txn(self.db.transaction())

    async def get_scene_restaging(self, project_id: str, run_id: str, direction_id: str, restaging_id: str) -> dict | None:
        """Stage 4B: one attempt, or None."""
        from app.core import rc4_scene_restage as core

        snapshot = await self._direction_ref(project_id, run_id, direction_id).collection(core.COLLECTION).document(restaging_id).get()
        return snapshot.to_dict() if snapshot.exists else None

    async def put_scene_state(
        self, project_id: str, run_id: str, direction_id: str, scenes: dict[str, dict]
    ) -> None:
        """RC4 E1 (S0): the Scene State engine's per-scene snapshots, ``directions/{d}/sceneState/{sceneId}``.
        Replaces each scene's doc; scenes not given are left as they are."""
        ref = self._direction_ref(project_id, run_id, direction_id).collection("sceneState")
        batch = self.db.batch()
        for scene_id, doc in scenes.items():
            batch.set(ref.document(str(scene_id)), doc)
        await batch.commit()

    def _shot_record_v2_ref(self, project_id: str, run_id: str, direction_id: str, key: str) -> DocumentReference:
        return self._direction_ref(project_id, run_id, direction_id).collection("shotRecords").document(key)

    async def get_shot_record_v2(self, project_id: str, run_id: str, direction_id: str, key: str) -> dict | None:
        """Prompt optimization v2 (``rc4_shot_record_v2_enabled``): the shadow shot record of one storyboard of the
        Direction (``key``: its ID, ``_direction`` without one), ``directions/{d}/shotRecords/{key}``; None if none."""
        snapshot = await self._shot_record_v2_ref(project_id, run_id, direction_id, key).get()
        return snapshot.to_dict() if snapshot.exists else None

    async def put_shot_record_v2(self, project_id: str, run_id: str, direction_id: str, key: str, record: dict) -> bool:
        """Replaces the shadow shot record of ``key``, unless the stored one was read from the store later (``readAt``):
        False, and nothing is written. Nothing else of the Direction is written."""
        ref = self._shot_record_v2_ref(project_id, run_id, direction_id, key)

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> bool:
            stored = await ref.get(field_paths=["readAt"], transaction=transaction)
            if stored.exists and str((stored.to_dict() or {}).get("readAt") or "") > str(record.get("readAt") or ""):
                return False
            transaction.set(ref, record)
            return True

        return await _txn(self.db.transaction())

    def _storyboard_ref(
        self, project_id: str, run_id: str, direction_id: str, storyboard_id: str
    ) -> DocumentReference:
        return (
            self._direction_ref(project_id, run_id, direction_id)
            .collection("storyboards")
            .document(storyboard_id)
        )

    async def create_storyboard(
        self, project_id: str, run_id: str, direction_id: str, storyboard_id: str, data: dict
    ) -> None:
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        await self._storyboard_ref(project_id, run_id, direction_id, storyboard_id).set(
            {**_with_profile(data), "createdAt": SERVER_TIMESTAMP}
        )

    async def get_storyboard(
        self, project_id: str, run_id: str, direction_id: str, storyboard_id: str
    ) -> dict | None:
        snapshot = await self._storyboard_ref(
            project_id, run_id, direction_id, storyboard_id
        ).get()
        return snapshot.to_dict() if snapshot.exists else None

    async def update_storyboard(
        self, project_id: str, run_id: str, direction_id: str, storyboard_id: str, fields: dict
    ) -> None:
        """Merge ``fields`` onto a storyboard. Never touches ``approval``."""
        if "approval" in fields:
            raise ValueError("The backend never writes an approval")
        await self._storyboard_ref(project_id, run_id, direction_id, storyboard_id).update(
            fields
        )

    def _frame_ref(
        self, project_id: str, run_id: str, direction_id: str, storyboard_id: str, shot_id: str
    ) -> DocumentReference:
        return (
            self._storyboard_ref(project_id, run_id, direction_id, storyboard_id)
            .collection("frames")
            .document(shot_id)
        )

    async def get_frame(
        self, project_id: str, run_id: str, direction_id: str, storyboard_id: str, shot_id: str
    ) -> dict | None:
        snapshot = await self._frame_ref(
            project_id, run_id, direction_id, storyboard_id, shot_id
        ).get()
        return snapshot.to_dict() if snapshot.exists else None

    async def transact_frame(
        self, project_id: str, run_id: str, direction_id: str, storyboard_id: str, shot_id: str, decide: Any
    ) -> dict | None:
        """Slice 5: ``decide(frame as it is now)`` inside one transaction, and its fields merged there. ``decide``
        returns the fields to merge (raising refuses); it never writes ``approval``. Returns what was written."""
        ref = self._frame_ref(project_id, run_id, direction_id, storyboard_id, shot_id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> dict | None:
            snapshot = await ref.get(transaction=transaction)
            fields = decide(snapshot.to_dict() if snapshot.exists else None)
            if not fields:
                return None
            if "approval" in fields:
                raise ValueError("The backend never writes an approval")
            transaction.set(ref, fields, merge=True)
            return fields

        return await _txn(transaction)

    async def upsert_frame(
        self,
        project_id: str,
        run_id: str,
        direction_id: str,
        storyboard_id: str,
        shot_id: str,
        fields: dict,
    ) -> None:
        """Create the frame doc or merge ``fields`` onto it. Never touches ``approval``."""
        if "approval" in fields:
            raise ValueError("The backend never writes an approval")
        await self._frame_ref(project_id, run_id, direction_id, storyboard_id, shot_id).set(
            fields, merge=True
        )

    async def write_carried_frame(
        self,
        project_id: str,
        run_id: str,
        direction_id: str,
        storyboard_id: str,
        shot_id: str,
        doc: dict,
    ) -> None:
        """Write a frame copied from an earlier storyboard, approval included (#1027 S14).

        The PD approved this exact image for these exact inputs, and ``frame_carry`` has checked
        that they are identical. The only other backend write of a frame ``approval`` is
        ``approve_frames``.
        """
        await self._frame_ref(project_id, run_id, direction_id, storyboard_id, shot_id).set(doc)

    async def list_frames(
        self, project_id: str, run_id: str, direction_id: str, storyboard_id: str
    ) -> list[dict]:
        ref = self._storyboard_ref(project_id, run_id, direction_id, storyboard_id).collection(
            "frames"
        )
        frames = [{**(doc.to_dict() or {}), "shotId": doc.id} async for doc in ref.stream()]
        return sorted(frames, key=lambda f: f.get("order", 0))

    MAX_STORYBOARD_EDITS = 500

    async def apply_storyboard_edit(
        self,
        project_id: str,
        run_id: str,
        direction_id: str,
        storyboard_id: str,
        base_digest: str,
        new_storyboard: dict,
        new_digest: str,
        records: list[dict],
        editor: dict,
        reason: str | None,
        source_ko_change: dict | None = None,
        binding: dict | None = None,
        shot_directions: dict[str, str] | None = None,
        fact_stamps: dict[str, dict] | None = None,
        movement: dict[str, dict] | None = None,
    ) -> int:
        """Write one accepted PD storyboard edit atomically (#997 D1, D5).

        R0.3 (decisions D3, D4): ``binding`` (``{checkErrors, checkDetails, bindingExceptions}``) is a background
        binding repair. It may be written on a storyboard whose only check errors are background binding errors, and
        it writes the recomputed check fields and exceptions in place of clearing ``checkErrors``.
        ``shot_directions`` (#1027 S5) maps shot IDs to their current direction text; they are
        merged into the storyboard's ``shotDirections`` in the same write, clearing those frames'
        notes. A storyboard with no ``shotDirections`` (old storyboard) is left alone. A ``keep``
        record (every record is one) writes the pins and the record only.

        ``fact_stamps`` (Slice 6, ``reset=resync``): shot IDs to the fact gate entry 05's words were
        checked against now (``rc4_fact_sync.restamped``), merged into ``factGate.shots`` in the
        same write. None: ``factGate`` is left alone.

        ``movement``: every edit of what happens during the shots, as it is now (``rc4_frame_words.MOVEMENT``; empty:
        none are left). It is outside ``storyboard`` and inside ``new_digest``. None: the field is left alone.

        ``source_ko_change`` (#1010 D6) updates ``textSourceKo``, the Korean reading copies, in
        the same write. It is outside ``storyboard``, so it never moves ``storyboardDigest``.
        ``None`` leaves the field alone.

        Re-reads the run, direction and storyboard inside the transaction: refuses unless the
        storyboard is ``ready``, clean, current against the direction and script, and its
        ``storyboardDigest`` still equals ``base_digest``. Sets ``modelStoryboard`` once,
        replaces ``storyboard``/``storyboardDigest``, clears ``checkErrors`` and appends one
        ``edits`` record per entry in ``records``. Never touches ``approval`` or any frame doc.
        Returns the number of records appended.
        """
        from app.core import rc3_direction, rc3_script

        run_ref = self._doc_ref(project_id, run_id)
        direction_ref = self._direction_ref(project_id, run_id, direction_id)
        doc_ref = self._storyboard_ref(project_id, run_id, direction_id, storyboard_id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> int:
            snapshot = await doc_ref.get(transaction=transaction)
            if not snapshot.exists:
                raise Rc3StoryboardEditRefused(
                    "storyboard_not_found", f"RC3 storyboard {storyboard_id} not found"
                )
            doc = snapshot.to_dict() or {}
            if doc.get("storyboardDigest") != base_digest:
                raise Rc3StoryboardEditRefused(
                    "storyboard_changed", "The storyboard changed since it was loaded"
                )
            from app.core import rc3_background_binding as bb

            blocking = [e for e in doc.get("checkErrors") or []
                        if binding is None or not e.startswith(f"{bb.FRAME_PREFIX}_BACKGROUND_")]
            if (
                doc.get("status") != "ready"
                or not doc.get("storyboard")
                or blocking
            ):
                raise Rc3StoryboardEditRefused(
                    "storyboard_not_editable", "Only a ready, clean storyboard can be edited"
                )
            run_snapshot = await run_ref.get(transaction=transaction)
            run = (run_snapshot.to_dict() or {}) if run_snapshot.exists else {}
            direction_snapshot = await direction_ref.get(transaction=transaction)
            direction = (direction_snapshot.to_dict() or {}) if direction_snapshot.exists else {}
            if not rc3_script.direction_is_current(run, direction):
                raise Rc3StoryboardEditRefused(
                    "script_changed", "The script changed after this direction was made"
                )
            changed = await changed_sheets(self, project_id, direction)
            if changed:
                raise Rc3StoryboardEditRefused("sheets_changed", sheets_changed_message(changed))
            if not rc3_direction.storyboard_is_current(direction, doc):
                raise Rc3StoryboardEditRefused(
                    "direction_changed", "The direction changed after this storyboard was made"
                )
            if len(doc.get("edits") or []) + len(records) > self.MAX_STORYBOARD_EDITS:
                raise Rc3StoryboardEditRefused("edit_limit", "Too many edits on this storyboard")

            now = datetime.now(timezone.utc)
            stamped = [
                {
                    **record,
                    "reason": reason,
                    "baseDigest": base_digest,
                    "newDigest": new_digest,
                    "by": {"id": editor["id"], "name": editor["name"]},
                    "at": now,
                }
                for record in records
            ]
            keep_only = all(r.get("kind") == "keep" for r in records)
            fields: dict[str, Any] = {"edits": firestore.ArrayUnion(stamped)}
            if not keep_only:
                fields.update(
                    {
                        "storyboard": new_storyboard,
                        "storyboardDigest": new_digest,
                        "checkErrors": [],
                        "edited": True,
                    }
                )
                if binding is not None:
                    fields.update(checkErrors=list(binding.get("checkErrors") or []),
                                  checkDetails=list(binding.get("checkDetails") or []),
                                  bindingExceptions=dict(binding.get("bindingExceptions") or {}))
                if not doc.get("modelStoryboard"):
                    fields["modelStoryboard"] = doc.get("storyboard")
            if shot_directions and isinstance(doc.get("shotDirections"), dict):
                fields["shotDirections"] = {**doc["shotDirections"], **shot_directions}
            if movement is not None:
                fields["frameMovement"] = movement or firestore.DELETE_FIELD
            if fact_stamps:
                gate_record = doc.get("factGate") if isinstance(doc.get("factGate"), dict) else {}
                shots = gate_record.get("shots") if isinstance(gate_record.get("shots"), dict) else {}
                fields["factGate"] = {**gate_record, "shots": {**shots, **fact_stamps}}
            if source_ko_change is not None:
                from app.core import rc3_language

                next_map = rc3_language.next_text_source_ko(
                    doc.get("textSourceKo"), **source_ko_change
                )
                fields["textSourceKo"] = (
                    firestore.DELETE_FIELD if next_map is None else next_map
                )
            transaction.update(doc_ref, fields)
            return len(stamped)

        return await _txn(transaction)

    async def restore_frame(
        self,
        project_id: str,
        run_id: str,
        direction_id: str,
        storyboard_id: str,
        shot_id: str,
        image_key: str,
        base_image_key: str,
    ) -> str:
        """Swap a history entry with the current first frame in one transaction (#1019 S5, S6).

        Refuses like a draw does (stale direction, sheets or storyboard; storyboard not
        ready; unknown shot), then re-reads the storyboard and frame inside the transaction:
        ``frame_busy`` while ``queued`` or ``drawing``, ``frame_changed`` unless ``imageKey``
        is ``base_image_key``, then the core's ``entry_not_found`` / ``entry_older_text``
        (``Rc3FrameRestoreError``). Never touches ``approval``. Returns the restored key.
        """
        from app.core import rc3_storyboard

        await _refuse_frame_change(
            self, project_id, run_id, direction_id, storyboard_id, shot_id
        )
        storyboard_ref = self._storyboard_ref(project_id, run_id, direction_id, storyboard_id)
        frame_ref = self._frame_ref(project_id, run_id, direction_id, storyboard_id, shot_id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> str:
            board_snapshot = await storyboard_ref.get(transaction=transaction)
            frame_snapshot = await frame_ref.get(transaction=transaction)
            board = (board_snapshot.to_dict() or {}) if board_snapshot.exists else {}
            frame = (frame_snapshot.to_dict() or {}) if frame_snapshot.exists else {}
            story_frame = next(
                (
                    f
                    for f in (board.get("storyboard") or {}).get("frames") or []
                    if f.get("shot_id") == shot_id
                ),
                None,
            )
            if story_frame is None:
                raise Rc3StoryboardRefused(
                    "shot_not_found", f"Shot {shot_id} is not in this storyboard"
                )
            if frame.get("status") in ("queued", "drawing"):
                held = (await self.db.collection("job_queue").document(frame["jobId"]).get(transaction=transaction)
                        if frame.get("jobId") else None)
                if held is None or JobQueueService.job_is_live((held.to_dict() or {}) if held.exists else None):
                    raise Rc3StoryboardRefused("frame_busy", "This shot is being drawn")
            if frame.get("imageKey") != base_image_key:
                raise Rc3StoryboardRefused(
                    "frame_changed", "The first frame changed since it was loaded"
                )
            fields = rc3_storyboard.restore_frame(
                frame, image_key, rc3_storyboard.frame_prompt(story_frame),
                evidence=get_settings().rc3_evidence_fixes_enabled,
                **({"cast": True} if get_settings().rc4_cast_integrity_enabled else {}),
            )
            transaction.update(frame_ref, fields)
            return fields["imageKey"]

        return await _txn(transaction)

    MAX_PROMPT_EDITS = 500

    async def apply_prompt_edit(
        self,
        project_id: str,
        run_id: str,
        direction_id: str,
        storyboard_id: str,
        plan_id: str,
        base_revision: int,
        new_generation: dict,
        records: list[dict],
        editor: dict,
        reason: str | None,
        source_ko_change: dict | None = None,
        frame_prompts: dict[str, str] | None = None,
        shot_contexts: dict[str, str] | None = None,
        new_plan: dict | None = None,
        prompt_warnings: dict[str, dict | None] | None = None,
    ) -> int:
        """Write one accepted PD video prompt edit atomically (#998 D1, D4, D5, D9).

        ``prompt_warnings`` (stage 6, switch on only): what each touched shot's text says otherwise than its approved positions; None
        clears it. Merged into the plan's ``promptWarnings``, told on the page, never a refusal.

        ``shot_contexts`` (#1027 S6) maps shot IDs to the 06 context they now read; they are
        merged into the plan's ``shotContexts`` in the same write, like ``frame_prompts``.
        ``new_plan`` replaces ``plan`` (a keep that rebuilt a job's ``reference_ids``).

        ``frame_prompts`` (#1026 S5) maps shot IDs to their current frame text; they are merged
        into the plan's ``framePrompts`` in the same write, clearing those shots' notes. A plan
        with no ``framePrompts`` (old plan) is left alone.

        ``source_ko_change`` (#1010 D6) updates ``promptSourceKo``, the Korean reading copies,
        in the same write. It is outside ``generation`` and ``promptRevision`` logic is
        unchanged. ``None`` leaves the field alone.

        Re-reads the plan inside the transaction: refuses unless it is ``ready`` with a plan and
        a generation, and its ``promptRevision`` (missing = 0) still equals ``base_revision``.
        Sets ``modelGeneration`` once, replaces ``generation``, bumps ``promptRevision`` by 1,
        tags ``edited`` and appends one ``edits`` record per entry in ``records``. Never touches
        a clip doc. Returns the new revision.
        """
        doc_ref = self._video_plan_ref(project_id, run_id, direction_id, storyboard_id, plan_id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> int:
            snapshot = await doc_ref.get(transaction=transaction)
            if not snapshot.exists:
                raise Rc3PromptEditRefused("plan_not_found", f"RC3 video plan {plan_id} not found")
            doc = snapshot.to_dict() or {}
            revision = doc.get("promptRevision") or 0
            if revision != base_revision:
                raise Rc3PromptEditRefused("plan_changed", "The prompts changed since they were loaded")
            if doc.get("status") != "ready" or not doc.get("plan") or not doc.get("generation"):
                raise Rc3PromptEditRefused(
                    "plan_not_editable", "Only a ready video plan can be edited"
                )
            if len(doc.get("edits") or []) + len(records) > self.MAX_PROMPT_EDITS:
                raise Rc3PromptEditRefused("edit_limit", "Too many edits on this plan")

            now = datetime.now(timezone.utc)
            stamped = [
                {
                    **record,
                    "reason": reason,
                    "baseRevision": revision,
                    "newRevision": revision + 1,
                    "by": {"id": editor["id"], "name": editor["name"]},
                    "at": now,
                }
                for record in records
            ]
            fields: dict[str, Any] = {
                "generation": new_generation,
                "promptRevision": revision + 1,
                "edited": True,
                "edits": firestore.ArrayUnion(stamped),
            }
            if not doc.get("modelGeneration"):
                fields["modelGeneration"] = doc.get("generation")
            if frame_prompts and isinstance(doc.get("framePrompts"), dict):
                fields["framePrompts"] = {**doc["framePrompts"], **frame_prompts}
            if shot_contexts and isinstance(doc.get("shotContexts"), dict):
                fields["shotContexts"] = {**doc["shotContexts"], **shot_contexts}
            if new_plan is not None:
                fields["plan"] = new_plan
            if prompt_warnings is not None:
                kept = {k: v for k, v in (doc.get("promptWarnings") or {}).items() if k not in prompt_warnings}
                fields["promptWarnings"] = {**kept, **{k: v for k, v in prompt_warnings.items() if v}}
            if source_ko_change is not None:
                from app.core import rc3_language

                next_map = rc3_language.next_prompt_source_ko(
                    doc.get("promptSourceKo"), **source_ko_change
                )
                fields["promptSourceKo"] = (
                    firestore.DELETE_FIELD if next_map is None else next_map
                )
            transaction.update(doc_ref, fields)
            return revision + 1

        return await _txn(transaction)

    async def list_video_plans(
        self, project_id: str, run_id: str, direction_id: str, storyboard_id: str
    ) -> list[dict]:
        ref = self._storyboard_ref(project_id, run_id, direction_id, storyboard_id).collection(
            "videoPlans"
        )
        return [{**(doc.to_dict() or {}), "id": doc.id} async for doc in ref.stream()]

    def _video_plan_ref(
        self, project_id: str, run_id: str, direction_id: str, storyboard_id: str, plan_id: str
    ) -> DocumentReference:
        return (
            self._storyboard_ref(project_id, run_id, direction_id, storyboard_id)
            .collection("videoPlans")
            .document(plan_id)
        )

    async def continue_review(
        self,
        kind: str,
        project_id: str,
        run_id: str,
        direction_id: str,
        storyboard_id: str | None,
        plan_id: str | None,
        editor: dict,
        reason: str,
    ) -> dict:
        """Continue a document the model marked ``review`` (batch 1, ``rc3_review``).

        Re-reads the doc in a transaction and refuses unless ``rc3_review.refusal`` is ``None``
        (status ``review``, a result present, no deterministic check errors). Writes status
        ``ready`` plus ``reviewOverride``. Returns the doc as it was read, so the caller can queue
        a storyboard's frames.
        """
        from datetime import datetime, timezone

        from app.core import rc3_review

        if kind == rc3_review.KIND_DIRECTION:
            doc_ref = self._direction_ref(project_id, run_id, direction_id)
        elif kind == rc3_review.KIND_STORYBOARD:
            doc_ref = self._storyboard_ref(project_id, run_id, direction_id, storyboard_id or "")
        else:
            doc_ref = self._video_plan_ref(
                project_id, run_id, direction_id, storyboard_id or "", plan_id or ""
            )
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> dict:
            snapshot = await doc_ref.get(transaction=transaction)
            if not snapshot.exists:
                raise Rc3ReviewRefused("not_found", f"RC3 {kind} not found")
            doc = snapshot.to_dict() or {}
            refused = rc3_review.refusal(kind, doc)
            if refused:
                raise Rc3ReviewRefused(refused, f"This {kind} can't be continued ({refused})")
            at = datetime.now(timezone.utc).isoformat()
            transaction.update(doc_ref, rc3_review.override_fields(doc, editor, reason, at))
            return doc

        return await _txn(transaction)

    async def create_video_plan(
        self,
        project_id: str,
        run_id: str,
        direction_id: str,
        storyboard_id: str,
        plan_id: str,
        data: dict,
    ) -> None:
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        await self._video_plan_ref(project_id, run_id, direction_id, storyboard_id, plan_id).set(
            {**_with_profile(data), "createdAt": SERVER_TIMESTAMP}
        )

    async def get_video_plan(
        self, project_id: str, run_id: str, direction_id: str, storyboard_id: str, plan_id: str
    ) -> dict | None:
        snapshot = await self._video_plan_ref(
            project_id, run_id, direction_id, storyboard_id, plan_id
        ).get()
        return snapshot.to_dict() if snapshot.exists else None

    async def update_video_plan(
        self,
        project_id: str,
        run_id: str,
        direction_id: str,
        storyboard_id: str,
        plan_id: str,
        fields: dict,
    ) -> None:
        """Merge ``fields`` onto a video plan. Never touches ``approval``."""
        if "approval" in fields:
            raise ValueError("The backend never writes an approval")
        await self._video_plan_ref(
            project_id, run_id, direction_id, storyboard_id, plan_id
        ).update(fields)

    async def get_clip(
        self,
        project_id: str,
        run_id: str,
        direction_id: str,
        storyboard_id: str,
        plan_id: str,
        shot_id: str,
    ) -> dict | None:
        snapshot = await self._clip_ref(
            project_id, run_id, direction_id, storyboard_id, plan_id, shot_id
        ).get()
        return snapshot.to_dict() if snapshot.exists else None

    def _clip_ref(
        self,
        project_id: str,
        run_id: str,
        direction_id: str,
        storyboard_id: str,
        plan_id: str,
        shot_id: str,
    ) -> DocumentReference:
        return (
            self._video_plan_ref(project_id, run_id, direction_id, storyboard_id, plan_id)
            .collection("clips")
            .document(shot_id)
        )

    async def upsert_clip(
        self,
        project_id: str,
        run_id: str,
        direction_id: str,
        storyboard_id: str,
        plan_id: str,
        shot_id: str,
        fields: dict,
    ) -> None:
        """Create the clip doc or merge ``fields`` onto it. Never touches ``approval``."""
        if "approval" in fields:
            raise ValueError("The backend never writes an approval")
        await self._clip_ref(
            project_id, run_id, direction_id, storyboard_id, plan_id, shot_id
        ).set(fields, merge=True)

    def _clip_reuse_ref(self, project_id: str, digest: str) -> DocumentReference:
        return self.db.collection("projects").document(project_id).collection("rc3ClipReuse").document(digest)

    async def get_clip_reuse(self, project_id: str, digest: str) -> dict | None:
        """Batch 13: the clip made from exactly these inputs in this project, or None."""
        snapshot = await self._clip_reuse_ref(project_id, digest).get()
        return snapshot.to_dict() if snapshot.exists else None

    async def put_clip_reuse(self, project_id: str, digest: str, entry: dict) -> None:
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        await self._clip_reuse_ref(project_id, digest).set({**entry, "storedAt": SERVER_TIMESTAMP})

    async def claim_clips(
        self,
        project_id: str,
        run_id: str,
        direction_id: str,
        storyboard_id: str,
        plan_id: str,
        pick: Any,
        claimer: str,
    ) -> list[str]:
        """Batch 9: claim the shots ``pick(clips)`` returns, in one transaction over every clip.

        A claimed shot stays ``queued`` with ``jobId = "claim:{claimer}"`` until its job is
        created; reading all clips in the transaction keeps two lane fillers from starting the
        same shot or more clips than the lanes allow.
        """
        col = self._video_plan_ref(project_id, run_id, direction_id, storyboard_id, plan_id).collection(
            "clips"
        )
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> list[str]:
            snapshots = await col.get(transaction=transaction)
            clips = [{**(s.to_dict() or {}), "shotId": s.id} for s in snapshots]
            shots = list(pick(clips))
            for shot_id in shots:
                transaction.update(col.document(shot_id), {"jobId": f"claim:{claimer}"})
            return shots

        return await _txn(transaction)

    async def list_clips(
        self, project_id: str, run_id: str, direction_id: str, storyboard_id: str, plan_id: str
    ) -> list[dict]:
        ref = self._video_plan_ref(
            project_id, run_id, direction_id, storyboard_id, plan_id
        ).collection("clips")
        clips = [{**(doc.to_dict() or {}), "shotId": doc.id} async for doc in ref.stream()]
        return sorted(clips, key=lambda c: c.get("order", 0))

    def _cut_ref(
        self,
        project_id: str,
        run_id: str,
        direction_id: str,
        storyboard_id: str,
        plan_id: str,
        job_id: str,
    ) -> DocumentReference:
        return (
            self._video_plan_ref(project_id, run_id, direction_id, storyboard_id, plan_id)
            .collection("cuts")
            .document(job_id)
        )

    async def create_cut(
        self,
        project_id: str,
        run_id: str,
        direction_id: str,
        storyboard_id: str,
        plan_id: str,
        job_id: str,
        fields: dict,
    ) -> None:
        """Create the cut doc (#1017 D17); the job id is the doc id."""
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        await self._cut_ref(project_id, run_id, direction_id, storyboard_id, plan_id, job_id).set(
            {**_with_profile(fields), "createdAt": SERVER_TIMESTAMP}
        )

    async def update_cut(
        self,
        project_id: str,
        run_id: str,
        direction_id: str,
        storyboard_id: str,
        plan_id: str,
        job_id: str,
        fields: dict,
    ) -> None:
        """Merge ``fields`` onto the cut doc."""
        await self._cut_ref(
            project_id, run_id, direction_id, storyboard_id, plan_id, job_id
        ).set(fields, merge=True)

    async def get_cut(
        self,
        project_id: str,
        run_id: str,
        direction_id: str,
        storyboard_id: str,
        plan_id: str,
        job_id: str,
    ) -> dict | None:
        snapshot = await self._cut_ref(project_id, run_id, direction_id, storyboard_id, plan_id, job_id).get()
        return snapshot.to_dict() if snapshot.exists else None

    async def list_cuts(
        self, project_id: str, run_id: str, direction_id: str, storyboard_id: str, plan_id: str
    ) -> list[dict]:
        """Slice 6: every cut doc of a plan, each with its ``cutId`` (the job id). Read only."""
        ref = self._video_plan_ref(project_id, run_id, direction_id, storyboard_id, plan_id).collection("cuts")
        return [{**(doc.to_dict() or {}), "cutId": doc.id} async for doc in ref.stream()]

    async def write_approval(self, ref: DocumentReference, decide) -> dict:
        """Audit P0.3: write ``approval`` on a run or direction in one transaction.

        ``decide(doc) -> approval`` applies the rule to the doc as it is now, or raises; the backend
        writes an approval only here, never through ``update_run``/``update_direction``.
        """
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> dict:
            snapshot = await ref.get(transaction=transaction)
            if not snapshot.exists:
                from app.core.rc3_workflow import ApprovalRefusedError

                raise ApprovalRefusedError("not_found", "The document is gone")
            approval = decide(snapshot.to_dict() or {})
            transaction.update(ref, {"approval": approval})
            return approval

        return await _txn(transaction)

    async def write_clip_voice_check(
        self, project_id: str, run_id: str, direction_id: str, storyboard_id: str, plan_id: str, shot_id: str, decide
    ) -> dict:
        """CC-13 (owner 2026-12-16): mark a clip's voice checked in one transaction. ``decide(clip or None) -> fields``
        applies the rule (``rc4_first_frame_voice.check_voice``) to the clip as it is now, or raises; only the
        approvals route calls this, never a worker."""
        ref = self._clip_ref(project_id, run_id, direction_id, storyboard_id, plan_id, shot_id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> dict:
            snapshot = await ref.get(transaction=transaction)
            fields = decide(snapshot.to_dict() or {} if snapshot.exists else None)
            transaction.update(ref, fields)
            return fields

        return await _txn(transaction)

    async def approve_frames(
        self, project_id: str, run_id: str, direction_id: str, storyboard_id: str, shot_ids: list[str], decide
    ) -> dict[str, dict]:
        """#1120: write ``approval`` on frames of one storyboard in one transaction, all or none.

        ``decide(storyboard_doc, {shot_id: frame or None}) -> {shot_id: approval}`` applies the rule to the docs as
        they are now, or raises; each approval replaces the frame's, with ``approvedAt`` set by the server.
        """
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        args = (project_id, run_id, direction_id, storyboard_id)
        storyboard_ref = self._storyboard_ref(*args)
        refs = {shot_id: self._frame_ref(*args, shot_id) for shot_id in shot_ids}
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> dict[str, dict]:
            storyboard = await storyboard_ref.get(transaction=transaction)
            if not storyboard.exists:
                from app.core.rc3_workflow import ApprovalRefusedError

                raise ApprovalRefusedError("not_found", "The storyboard is gone")
            frames: dict[str, dict | None] = {}
            for shot_id, ref in refs.items():
                snapshot = await ref.get(transaction=transaction)
                frames[shot_id] = {**(snapshot.to_dict() or {}), "shotId": shot_id} if snapshot.exists else None
            approvals = decide(storyboard.to_dict() or {}, frames)
            for shot_id, approval in approvals.items():
                transaction.update(refs[shot_id], {"approval": {**approval, "approvedAt": SERVER_TIMESTAMP}})
            return approvals

        return await _txn(transaction)

    async def answer_state_review(self, project_id: str, run_id: str, direction_id: str, decide) -> tuple[dict, dict]:
        """RC4 SA-P4 P4-D-3 (owner decisions D-2, D-7, D-10): one owner answer to a v4 direction, in one transaction.

        Reads the direction, its run, whether a newer direction of the run exists (any state) and the direction's
        stored answers; ``decide(doc, run, answers, replaced) -> (answer, fields)`` applies the rule to them as they
        are now, or raises. The answer is created in ``stateAnswers/{answerId}`` (create-only, immutable) and
        ``fields`` are written on the direction: together, or nothing at all.
        """
        from app.core.rc3_state_review import StateReviewRefusedError

        run_ref = self._doc_ref(project_id, run_id)
        doc_ref = self._direction_ref(project_id, run_id, direction_id)
        answers = doc_ref.collection("stateAnswers")
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> tuple[dict, dict]:
            snapshot = await doc_ref.get(transaction=transaction)
            if not snapshot.exists:
                raise StateReviewRefusedError("not_found", f"RC3 direction {direction_id} not found", 404)
            doc = snapshot.to_dict() or {}
            run_snapshot = await run_ref.get(transaction=transaction)
            if not run_snapshot.exists:
                raise StateReviewRefusedError("not_found", f"RC3 run {run_id} not found", 404)
            created = doc.get("createdAt")
            newer = [] if created is None else await (
                run_ref.collection("directions").where("createdAt", ">", created).select(["createdAt"]).limit(1)
                .get(transaction=transaction)
            )
            stored = [s.to_dict() or {} for s in await answers.get(transaction=transaction)]
            # A direction with no creation time cannot show that no newer one exists: it is treated as replaced.
            answer, fields = decide(doc, run_snapshot.to_dict() or {}, stored, created is None or bool(newer))
            fields, versions = await self._new_scene_versions(transaction, doc_ref, fields)
            for version_ref, version in versions:
                transaction.create(version_ref, version)
            transaction.create(answers.document(answer["answerId"]), answer)
            transaction.update(doc_ref, fields)
            return answer, fields

        return await _txn(transaction)

    def _fidelity_ref(self, project_id: str, part_index: int) -> DocumentReference:
        return self.db.collection("projects").document(project_id).collection("rc3Fidelity").document(
            f"part-{int(part_index)}"
        )

    async def get_fidelity_contract(self, project_id: str, part_index: int) -> dict | None:
        """Audit P1.1: the fidelity contract of one part of a project, or None."""
        snapshot = await self._fidelity_ref(project_id, part_index).get()
        return snapshot.to_dict() if snapshot.exists else None

    async def set_fidelity_contract(self, project_id: str, part_index: int, contract: dict, editor: dict) -> dict:
        """Write the contract with a version and who saved it; returns what was stored."""
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        ref = self._fidelity_ref(project_id, part_index)
        before = await ref.get()
        version = int(((before.to_dict() or {}) if before.exists else {}).get("version") or 0) + 1
        stored = {**contract, "version": version, "partIndex": int(part_index), "updatedBy": editor}
        await ref.set({**stored, "updatedAt": SERVER_TIMESTAMP})
        return stored

    def run_ref(self, project_id: str, run_id: str) -> DocumentReference:
        return self._doc_ref(project_id, run_id)

    def direction_ref(self, project_id: str, run_id: str, direction_id: str) -> DocumentReference:
        return self._direction_ref(project_id, run_id, direction_id)

    def _music_track_ref(
        self,
        project_id: str,
        run_id: str,
        direction_id: str,
        storyboard_id: str,
        plan_id: str,
        track_id: str,
    ) -> DocumentReference:
        return (
            self._video_plan_ref(project_id, run_id, direction_id, storyboard_id, plan_id)
            .collection("musicTracks")
            .document(track_id)
        )

    async def create_music_track(
        self,
        project_id: str,
        run_id: str,
        direction_id: str,
        storyboard_id: str,
        plan_id: str,
        track_id: str,
        fields: dict,
    ) -> None:
        """Create a music track doc (#1044 D6); the job id is the doc id."""
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        await self._music_track_ref(
            project_id, run_id, direction_id, storyboard_id, plan_id, track_id
        ).set({**fields, "createdAt": SERVER_TIMESTAMP})

    async def update_music_track(
        self,
        project_id: str,
        run_id: str,
        direction_id: str,
        storyboard_id: str,
        plan_id: str,
        track_id: str,
        fields: dict,
    ) -> None:
        """Merge ``fields`` onto a music track doc."""
        await self._music_track_ref(
            project_id, run_id, direction_id, storyboard_id, plan_id, track_id
        ).set(fields, merge=True)

    async def get_music_track(
        self,
        project_id: str,
        run_id: str,
        direction_id: str,
        storyboard_id: str,
        plan_id: str,
        track_id: str,
    ) -> dict | None:
        snapshot = await self._music_track_ref(
            project_id, run_id, direction_id, storyboard_id, plan_id, track_id
        ).get()
        return snapshot.to_dict() if snapshot.exists else None

    async def list_music_tracks(
        self, project_id: str, run_id: str, direction_id: str, storyboard_id: str, plan_id: str
    ) -> list[dict]:
        ref = self._video_plan_ref(
            project_id, run_id, direction_id, storyboard_id, plan_id
        ).collection("musicTracks")
        return [{**(doc.to_dict() or {}), "trackId": doc.id} async for doc in ref.stream()]

    async def set_project_final_video(self, project_id: str, url: str) -> None:
        """The project's ``finalVideoUrl``, the field A's export writes (#1017 D17)."""
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        await self.db.collection("projects").document(project_id).update(
            {"finalVideoUrl": url, "updatedAt": SERVER_TIMESTAMP}
        )

    # ----------------------------------------------------------------- final approval (#1105)

    @staticmethod
    def final_head_path(project_id: str, part_index: int) -> str:
        return f"projects/{project_id}/rc3FinalApprovals/part_{part_index}"

    async def get_final_heads(self, project_id: str, part_count: int) -> dict[int, dict | None]:
        """The head docs ``part_0 … part_{n-1}`` (None where a part has none). Plain read, for the checks before a write."""
        heads: dict[int, dict | None] = {}
        for index in range(part_count):
            snapshot = await self.db.document(self.final_head_path(project_id, index)).get()
            heads[index] = (snapshot.to_dict() or {}) if snapshot.exists else None
        return heads

    async def write_final_approval(
        self,
        project_id: str,
        part_index: int,
        record: dict,
        part_count: int,
        source_current: dict[int, bool],
    ) -> dict:
        """#1105 D12: one transaction writes the approve record, the part's head and, when it completes the set, ``finalVideoUrl``.

        ``record`` carries ``cut``, ``cutMadeAt``, ``pins``, ``pinsHash``, ``approvedBy``, ``codes``, ``reason``,
        ``reasonFrom``; this adds ``kind``, ``partIndex``, ``approvedAt`` (server time) and ``supersedes`` (the newest
        record the head names, an approval or a withdrawal). ``source_current`` says, per part, whether the run of its
        current approval still matches the story; it was read before the transaction and is not re-read here.
        Reads every head ``part_0 … part_{n-1}`` and the project first; whatever is current when the transaction
        runs is what the new record supersedes. Returns the record with its ``recordId``.
        """
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        from app.core.rc3_final_approval import set_complete

        head_ref = self.db.document(self.final_head_path(project_id, part_index))
        project_ref = self.db.document(f"projects/{project_id}")
        record_id = uuid.uuid4().hex
        record_ref = self.db.document(f"{self.final_head_path(project_id, part_index)}/records/{record_id}")
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> dict:
            heads: dict[int, dict | None] = {}
            for index in range(part_count):
                snapshot = await self.db.document(self.final_head_path(project_id, index)).get(transaction=transaction)
                heads[index] = (snapshot.to_dict() or {}) if snapshot.exists else None
            own = await head_ref.get(transaction=transaction)
            previous = (own.to_dict() or {}) if own.exists else None
            project = await project_ref.get(transaction=transaction)

            now = datetime.now(timezone.utc)
            stored = {
                **record,
                "kind": "approve",
                "partIndex": part_index,
                "approvedAt": now,
                "supersedes": (previous or {}).get("currentRecordId"),
            }
            head = {"partIndex": part_index, "currentRecordId": record_id, "current": stored, "updatedAt": now}

            transaction.create(record_ref, stored)
            transaction.set(head_ref, head)

            if project.exists and part_index < part_count:
                heads[part_index] = head
                if set_complete(part_count, heads, source_current):
                    first = (heads.get(0) or {}).get("current") or {}
                    url = (first.get("cut") or {}).get("videoUrl")
                    if url:
                        transaction.update(project_ref, {"finalVideoUrl": url, "updatedAt": SERVER_TIMESTAMP})
            return {**stored, "recordId": record_id}

        return await _txn(transaction)

    async def withdraw_final_approval(self, project_id: str, part_index: int, withdrawn_by: dict) -> dict:
        """#1105 D12: one transaction writes the withdraw record, sets the head's ``current`` to None and deletes ``finalVideoUrl``.

        Refuses ``no_approval`` when the head has no current approval. The head keeps ``currentRecordId`` = the newest
        record (the withdrawal), so the next approval supersedes it.
        """
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        from app.core.rc3_workflow import ApprovalRefusedError

        head_ref = self.db.document(self.final_head_path(project_id, part_index))
        project_ref = self.db.document(f"projects/{project_id}")
        record_id = uuid.uuid4().hex
        record_ref = self.db.document(f"{self.final_head_path(project_id, part_index)}/records/{record_id}")
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> dict:
            snapshot = await head_ref.get(transaction=transaction)
            head = (snapshot.to_dict() or {}) if snapshot.exists else {}
            current = head.get("current")
            if not current:
                raise ApprovalRefusedError("no_approval", "This part has no approval to withdraw")
            project = await project_ref.get(transaction=transaction)

            now = datetime.now(timezone.utc)
            stored = {
                "kind": "withdraw",
                "partIndex": part_index,
                "withdrawnBy": withdrawn_by,
                "withdrawnAt": now,
                "supersedes": head.get("currentRecordId"),
            }
            transaction.create(record_ref, stored)
            transaction.set(
                head_ref, {"partIndex": part_index, "currentRecordId": record_id, "current": None, "updatedAt": now}
            )
            if project.exists:
                transaction.update(project_ref, {"finalVideoUrl": firestore.DELETE_FIELD, "updatedAt": SERVER_TIMESTAMP})
            return {**stored, "recordId": record_id}

        return await _txn(transaction)

    async def get_video_doc(self, project_id: str) -> dict | None:
        """A's ``storyboard/video`` doc (aspect ratio). Read only."""
        snapshot = await (
            self.db.collection("projects")
            .document(project_id)
            .collection("storyboard")
            .document("video")
            .get()
        )
        return snapshot.to_dict() if snapshot.exists else None

    async def get_image_gen_settings(self, project_id: str) -> dict | None:
        """A's ``imageGen/settings`` (style prompt, aspect ratio). Read only."""
        snapshot = await (
            self.db.collection("projects")
            .document(project_id)
            .collection("imageGen")
            .document("settings")
            .get()
        )
        return snapshot.to_dict() if snapshot.exists else None

    async def _pipeline_text(self, project_id: str, field: str) -> str | None:
        """A text field of ``settings/pipeline``, None when not set. Read only; a failed read raises."""
        snapshot = await (
            self.db.collection("projects")
            .document(project_id)
            .collection("settings")
            .document("pipeline")
            .get()
        )
        value = (snapshot.to_dict() or {}).get(field) if snapshot.exists else None
        return value if isinstance(value, str) else None

    async def get_rc3_art_style(self, project_id: str) -> str:
        """``rc3ArtStyle`` from ``settings/pipeline`` (#1156), "" when not set. Read only.

        A failed read raises: falling back would pay for a storyboard in the wrong style.
        """
        return await self._pipeline_text(project_id, "rc3ArtStyle") or ""

    async def get_image_model(self, project_id: str) -> str | None:
        """``imageModel`` from ``settings/pipeline`` (#1200), None when not set. Read only; a failed read raises."""
        return await self._pipeline_text(project_id, "imageModel")

    async def get_project(self, project_id: str) -> dict | None:
        """The project doc. Read only."""
        snapshot = await self.db.collection("projects").document(project_id).get()
        return snapshot.to_dict() if snapshot.exists else None

    # --- Batch 8 (intent rc3-episodes-forget-the-episode-before) -------------------------------

    async def set_project_rc3_end_state(self, project_id: str, end_state: dict) -> None:
        """The episode's end state (``rc3EndState``), read by the next episode's script run."""
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        await self.db.collection("projects").document(project_id).update(
            {"rc3EndState": end_state, "updatedAt": SERVER_TIMESTAMP}
        )

    async def add_ledger_proposals(self, project_id: str, entries: list[dict]) -> int:
        """Batch 14: write proposals the project's ledger lacks; an existing entry (any status)
        is never touched, so a PD decision survives a re-cut. Returns how many were added."""
        from google.api_core.exceptions import AlreadyExists
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        col = self.db.collection("projects").document(project_id).collection("rc3Ledger")
        added = 0
        for entry in entries:
            try:
                await col.document(entry["entryId"]).create({**entry, "createdAt": SERVER_TIMESTAMP})
                added += 1
            except AlreadyExists:
                continue
        return added

    async def list_ledger(self, project_id: str) -> list[dict]:
        col = self.db.collection("projects").document(project_id).collection("rc3Ledger")
        return [{**(d.to_dict() or {}), "entryId": d.id} async for d in col.stream()]

    def _ledger_doc(self, project_id: str, entry_id: str) -> Any:
        return self.db.collection("projects").document(project_id).collection("rc3Ledger").document(entry_id)

    # --- W8 (intent rc3-relationships-and-personas-are-not-data): series profiles -------------

    async def _profiles_col(self, project_id: str, name: str) -> Any:
        """``series/{s}/{name}``, or the project's own without a series."""
        series_id = (await self.get_project(project_id) or {}).get("seriesId")
        match_checked_series(project_id, series_id)  # Phase 0 P0-4i (SR-30)
        root = (
            self.db.collection("series").document(series_id)
            if series_id
            else self.db.collection("projects").document(project_id)
        )
        return root.collection(name)

    async def list_profiles(self, project_id: str, name: str, id_field: str) -> list[dict]:
        col = await self._profiles_col(project_id, name)
        return [{**(d.to_dict() or {}), id_field: d.id} async for d in col.stream()]

    async def get_profile(self, project_id: str, name: str, profile_id: str, id_field: str) -> dict | None:
        snapshot = await (await self._profiles_col(project_id, name)).document(profile_id).get()
        return {**(snapshot.to_dict() or {}), id_field: profile_id} if snapshot.exists else None

    async def set_profile(self, project_id: str, name: str, profile_id: str, fields: dict) -> None:
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        col = await self._profiles_col(project_id, name)
        await col.document(profile_id).set({**fields, "updatedAt": SERVER_TIMESTAMP}, merge=True)

    # --- W7 (intent rc3-abilities-have-no-shape): ability profiles ---------------------------

    async def _abilities_col(self, project_id: str) -> Any:
        """``series/{s}/abilities``, or the project's own without a series."""
        series_id = (await self.get_project(project_id) or {}).get("seriesId")
        match_checked_series(project_id, series_id)  # Phase 0 P0-4i (SR-30)
        root = (
            self.db.collection("series").document(series_id)
            if series_id
            else self.db.collection("projects").document(project_id)
        )
        return root.collection("abilities")

    async def list_abilities(self, project_id: str) -> list[dict]:
        col = await self._abilities_col(project_id)
        return [{**(d.to_dict() or {}), "abilityId": d.id} async for d in col.stream()]

    async def get_ability(self, project_id: str, ability_id: str) -> dict | None:
        snapshot = await (await self._abilities_col(project_id)).document(ability_id).get()
        return {**(snapshot.to_dict() or {}), "abilityId": ability_id} if snapshot.exists else None

    async def set_ability(self, project_id: str, ability_id: str, fields: dict) -> None:
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        col = await self._abilities_col(project_id)
        await col.document(ability_id).set({**fields, "updatedAt": SERVER_TIMESTAMP}, merge=True)

    # --- W4 (intent rc3-lasting-state-never-reaches-the-picture): state sheets --------------

    def _state_sheets(self, project_id: str) -> Any:
        return self.db.collection("projects").document(project_id).collection("rc3StateSheets")

    async def list_state_sheets(self, project_id: str) -> list[dict]:
        return [{**(d.to_dict() or {}), "sheetId": d.id} async for d in self._state_sheets(project_id).stream()]

    async def get_state_sheet(self, project_id: str, sheet_id: str) -> dict | None:
        snapshot = await self._state_sheets(project_id).document(sheet_id).get()
        return {**(snapshot.to_dict() or {}), "sheetId": sheet_id} if snapshot.exists else None

    async def set_state_sheet(self, project_id: str, sheet_id: str, fields: dict) -> None:
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        await self._state_sheets(project_id).document(sheet_id).set({**fields, "updatedAt": SERVER_TIMESTAMP}, merge=True)

    def _sheet_cards(self, project_id: str):
        return self.db.collection("projects").document(project_id).collection("rc3SheetCards")

    async def get_sheet_card(self, project_id: str, key: str) -> dict | None:
        """Intent rc3-keyframes-drift-from-their-sheets: a cached card, by the image it was read from."""
        snapshot = await self._sheet_cards(project_id).document(key).get()
        return snapshot.to_dict() if snapshot.exists else None

    async def set_sheet_card(self, project_id: str, key: str, fields: dict) -> None:
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        await self._sheet_cards(project_id).document(key).set({**fields, "createdAt": SERVER_TIMESTAMP})

    def _identity_crops(self, project_id: str):
        return self.db.collection("projects").document(project_id).collection("rc3IdentityCrops")

    def _identity_records(self, project_id: str):
        return self.db.collection("projects").document(project_id).collection("rc3Identity")

    def _identity_links_guard(self, project_id: str):
        """Step 3 M0 (S3-005, fix pass 5): one document per project that every identity record save reads and writes in
        its transaction, so two saves of the project's links always conflict and the later one is retried on the newer
        links (a record created by another save is not something a transaction is documented to notice; this is)."""
        return self.db.collection("projects").document(project_id).collection("rc3IdentityLinks").document("guard")

    async def get_identity_crop(self, project_id: str, key: str) -> dict | None:
        """Audit P1.3: the crops cut from one sheet image, by that image (``rc3_identity.crop_key``)."""
        snapshot = await self._identity_crops(project_id).document(key).get()
        return snapshot.to_dict() if snapshot.exists else None

    async def set_identity_crop(self, project_id: str, key: str, fields: dict) -> None:
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        await self._identity_crops(project_id).document(key).set({**fields, "createdAt": SERVER_TIMESTAMP})

    def _identity_embeddings(self, project_id: str):
        return self.db.collection("projects").document(project_id).collection("rc4IdentityEmbeddings")

    async def get_identity_embedding(self, project_id: str, key: str) -> dict | None:
        """CC-10: the cached embedding of one face crop picture (``rc4_identity_drift.embedding_key``)."""
        snapshot = await self._identity_embeddings(project_id).document(key).get()
        return snapshot.to_dict() if snapshot.exists else None

    async def set_identity_embedding(self, project_id: str, key: str, fields: dict) -> None:
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        await self._identity_embeddings(project_id).document(key).set({**fields, "createdAt": SERVER_TIMESTAMP})

    async def decide_identity_crop(self, project_id: str, key: str, decision: str, by: dict) -> dict | None:
        """The PD's approval or rejection of one sheet's crops; None when there are none."""
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        ref = self._identity_crops(project_id).document(key)
        snapshot = await ref.get()
        if not snapshot.exists:
            return None
        await ref.update({"status": decision, "decidedBy": by, "decidedAt": SERVER_TIMESTAMP})
        return {**(snapshot.to_dict() or {}), "status": decision, "decidedBy": by}

    async def list_identity_records(self, project_id: str) -> dict[str, dict]:
        """Audit P1.3: every character's identity record (variant link, age note, source constraints)."""
        return {doc.id: doc.to_dict() or {} async for doc in self._identity_records(project_id).stream()}

    async def save_identity_record(
        self,
        project_id: str,
        entity_id: str,
        raw: dict,
        known: set[str],
        editor: dict,
        base_version: int | None = None,
    ) -> tuple[dict | None, list[str]]:
        """Step 3 M0 (S3-005, fix pass 5): check and write one identity record in ONE transaction. The only writer of
        ``rc3Identity`` records.

        The transaction reads the project's links guard and every stored record, decides the save from exactly what it
        read (``rc3_identity.plan_save``: a stale form, an unknown base, a link that would make a loop), and writes the
        record and the guard together. Two saves that overlap both read and write the guard, so Firestore commits one
        and retries the other, which then reads the first one's link and is checked again: the check and the write
        can no longer be split by another save. The very first save of a project creates the guard; if another save
        created it first, the create fails and the save runs again against the guard that now exists. An attempt after a
        collision waits a random time (``IDENTITY_SAVE_WAIT_S``), holding no lock, before it reads again; a save that
        runs out of attempts or time is refused (``RECORD_BUSY``). Returns the stored record and no errors, or None and
        the errors (nothing written)."""
        from google.api_core.exceptions import Aborted, AlreadyExists
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        from app.core import rc3_identity

        records_ref = self._identity_records(project_id)
        guard_ref = self._identity_links_guard(project_id)
        clock = asyncio.get_running_loop().time
        started, attempts = clock(), 0

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> tuple[dict | None, list[str]]:
            nonlocal attempts
            left = IDENTITY_SAVE_DEADLINE_S - (clock() - started)
            if attempts:
                if attempts >= IDENTITY_SAVE_ATTEMPTS or left <= 0:
                    raise IdentitySaveBusyError
                longest = min(IDENTITY_SAVE_MAX_WAIT_S, IDENTITY_SAVE_WAIT_S * 2 ** (attempts - 1))
                await asyncio.sleep(random.uniform(0, min(longest, left)))
            attempts += 1
            guard = await guard_ref.get(transaction=transaction)
            records = {snap.id: snap.to_dict() or {} for snap in await records_ref.get(transaction=transaction)}
            stored, errors = rc3_identity.plan_save(raw, entity_id, known, records, editor, base_version)
            if errors:
                return None, errors
            transaction.set(records_ref.document(entity_id), {**stored, "updatedAt": SERVER_TIMESTAMP})
            count = int(((guard.to_dict() or {}) if guard.exists else {}).get("saves") or 0) + 1
            marker = {"saves": count, "entityId": entity_id, "updatedAt": SERVER_TIMESTAMP}
            if guard.exists:
                transaction.set(guard_ref, marker)
            else:
                transaction.create(guard_ref, marker)
            return stored, []

        for _ in range(IDENTITY_SAVE_ATTEMPTS):
            try:
                return await _txn(self.db.transaction())
            except Exception as exc:
                ended = _transaction_error(exc)
                if isinstance(ended, IdentitySaveBusyError):
                    break
                # Run again only where nothing was written: another save created the guard between this one's read and
                # its commit, a read met a conflict (which the SDK does not retry), or every commit of the SDK's did.
                if not (isinstance(ended, (AlreadyExists, Aborted)) or _is_retry_exhaustion(ended)):
                    raise
        logger.warning(
            f"[RC3-IDENTITY] {project_id} {entity_id} not saved: {attempts} attempts in {clock() - started:.1f}s collided"
        )
        return None, [rc3_identity.RECORD_BUSY]

    def _place_records(self, project_id: str):
        return self.db.collection("projects").document(project_id).collection("rc3Places")

    def _people_checks(self, project_id: str):
        return self.db.collection("projects").document(project_id).collection("rc3PeopleChecks")

    async def get_world_record(self, project_id: str, place_key: str) -> dict | None:
        """The world model prototype: the ``rc4.world.v1`` record of one place (``BG:<id>``), or None."""
        snapshot = await (self.db.collection("projects").document(project_id).collection("rc3WorldModels")
                          .document(place_key).get())
        return rc3_place_plan.unpacked(snapshot.to_dict()) if snapshot.exists else None

    async def list_world_records(self, project_id: str, planned: bool = False) -> list[dict]:
        """Fact authority (review H5): every measured layout (``rc4.world.v1``) of the project, for a place pack import.
        ``planned``: the ones worked out from the script (``rc3_place_plan``) instead, which nobody measured."""
        docs = self.db.collection("projects").document(project_id).collection("rc3WorldModels").stream()
        records = [rc3_place_plan.unpacked(d.to_dict()) async for d in docs]
        return [r for r in records if rc3_world_model.planned(r or {}) == planned]

    async def change_world_records(self, project_id: str, place_keys: list[str], change, editor: dict) -> dict | None:
        """The place plan: one record written under each of its places' keys (``BG:<id>``) in one transaction.
        ``change(record now, or None) -> record``, or None to leave everything as it is. The version goes up by one; a
        record a person measured is never written over. Returns the record as written (``placeKey``: the first key)."""
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        col = self.db.collection("projects").document(project_id).collection("rc3WorldModels")
        refs = [col.document(key) for key in place_keys]

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> dict | None:
            now = []
            for ref in refs:
                snapshot = await ref.get(transaction=transaction)
                now.append(rc3_place_plan.unpacked(snapshot.to_dict()) if snapshot.exists else None)
            if any(r is not None and not rc3_world_model.planned(r) for r in now):
                return None
            made = change(next((r for r in now if r), None))
            if made is None:
                return None
            version = max([int((r or {}).get("version") or 0) for r in now], default=0) + 1
            for key, ref in zip(place_keys, refs, strict=True):
                stored = rc3_place_plan.packed({**made, "placeKey": key, "version": version, "updatedBy": editor})
                transaction.set(ref, {**stored, "updatedAt": SERVER_TIMESTAMP})
            return {**made, "placeKey": place_keys[0], "version": version, "updatedBy": editor}

        return await _txn(self.db.transaction())

    async def set_world_record(self, project_id: str, place_key: str, record: dict, editor: dict) -> dict | None:
        """One place's record, its version one more than the one it replaces (``change_world_records``)."""
        return await self.change_world_records(project_id, [place_key], lambda _: record, editor)

    async def get_place_record(self, project_id: str, background_id: str) -> dict | None:
        """Audit P1.4: the camera-independent record of one background's place, or None."""
        snapshot = await self._place_records(project_id).document(background_id).get()
        return snapshot.to_dict() if snapshot.exists else None

    async def set_place_record(self, project_id: str, background_id: str, record: dict, editor: dict) -> dict:
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        ref = self._place_records(project_id).document(background_id)
        before = await ref.get()
        version = int(((before.to_dict() or {}) if before.exists else {}).get("version") or 0) + 1
        stored = {**record, "backgroundId": background_id, "version": version, "updatedBy": editor}
        await ref.set({**stored, "updatedAt": SERVER_TIMESTAMP})
        return stored

    async def get_people_check(self, project_id: str, key: str) -> dict | None:
        """Audit P1.4 (VIS-02): a cached people check, by the image it read."""
        snapshot = await self._people_checks(project_id).document(key).get()
        return snapshot.to_dict() if snapshot.exists else None

    async def set_people_check(self, project_id: str, key: str, fields: dict) -> None:
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        await self._people_checks(project_id).document(key).set({**fields, "createdAt": SERVER_TIMESTAMP})

    async def people_checks_by_image(self, project_id: str, refs: Iterable[str]) -> dict[str, list[dict]]:
        """#1120 D16: every cached people check of each image in ``refs``, 30 images a query (Firestore's ``in``
        limit). An image with no check is absent."""
        from google.cloud.firestore_v1.base_query import FieldFilter

        wanted = list(dict.fromkeys(refs))
        out: dict[str, list[dict]] = {}
        for start in range(0, len(wanted), 30):
            query = self._people_checks(project_id).where(filter=FieldFilter("imageRef", "in", wanted[start:start + 30]))
            for snapshot in await query.get():
                check = snapshot.to_dict() or {}
                out.setdefault(check.get("imageRef"), []).append(check)
        return out

    def _qa_calibration_ref(self) -> DocumentReference:
        return self.db.collection("rc3Calibration").document("visualQa")

    async def get_qa_calibration(self) -> dict | None:
        """Audit P2.3: the stored vision check calibration ``{kinds: {kind: {n, kappa, ready}}, ...}``."""
        snapshot = await self._qa_calibration_ref().get()
        return snapshot.to_dict() if snapshot.exists else None

    async def set_qa_calibration(self, doc: dict) -> None:
        """Audit P2.3: written only by ``scripts/rc3_visual_qa_calibrate.py score --save``."""
        await self._qa_calibration_ref().set(doc)

    def _visual_facts_calibration_ref(self) -> DocumentReference:
        return self.db.collection("rc3Calibration").document("visualFacts")

    async def get_visual_facts_calibration(self) -> dict | None:
        """Fact authority Slice 5: the calibration of the hard fact check's kinds, stamped with its model and prompt
        (``rc4_visual_facts_check.acting_kinds``); its own record, apart from the Batch 6 check's."""
        snapshot = await self._visual_facts_calibration_ref().get()
        return snapshot.to_dict() if snapshot.exists else None

    async def set_visual_facts_calibration(self, doc: dict) -> None:
        """Slice 5: written only by ``scripts/rc3_visual_qa_calibrate.py score --check facts --save``."""
        await self._visual_facts_calibration_ref().set(doc)

    def _continuity_enforcement_ref(self) -> DocumentReference:
        return self.db.collection("rc3Calibration").document("continuityEnforcement")

    async def get_continuity_enforcement(self) -> dict | None:
        """RC4 SA-P4 P4-E E3c (C-1): the continuity enforcement record, or None when there is none. A v4 direction job
        reads it once and stores a snapshot of it (``rc3_state_review.staging_enforcement``). Only E3d's calibration
        script writes it."""
        snapshot = await self._continuity_enforcement_ref().get()
        return snapshot.to_dict() if snapshot.exists else None

    # --- RC4 SA-P4 P4-E E3d-2: the calibration store (written only by E3d-3's script) ------------------------------

    def _continuity_history_ref(self, revision: int) -> DocumentReference:
        return self._continuity_enforcement_ref().collection("history").document(f"{revision:06d}")

    async def iter_v4_directions(self, project_id: str | None = None) -> list[tuple[str, str, str, dict]]:
        """D-12, E2-1: ``[(projectId, runId, directionId, doc)]`` for every v4 direction, by path. With no project, one
        unfiltered collection-group stream of ``directions``, kept only at exactly ``projects/*/rc3Runs/*/directions/*``
        (whether such a stream needs an index is not verified here). With a project, a walk of its runs' directions:
        reads under known paths, which need no index. One read per direction document."""
        from app.core.rc3_workflow import is_v4

        out: list[tuple[str, str, str, dict]] = []
        if project_id is None:
            async for snap in self.db.collection_group("directions").stream():
                parts = snap.reference.path.split("/")
                if len(parts) == 6 and parts[0] == "projects" and parts[2] == "rc3Runs" and parts[4] == "directions":
                    doc = snap.to_dict() or {}
                    if is_v4(doc):
                        out.append((parts[1], parts[3], parts[5], doc))
        else:
            async for run in self.db.collection("projects").document(project_id).collection("rc3Runs").stream():
                async for snap in run.reference.collection("directions").stream():
                    doc = snap.to_dict() or {}
                    if is_v4(doc):
                        out.append((project_id, run.id, snap.id, doc))
        return sorted(out, key=lambda row: row[:3])

    async def _sync_collection(self, name: str, derived: dict[str, dict]) -> dict[str, int]:
        """D-10, E2-2: make ``name`` hold exactly ``derived`` (doc ID -> doc): write the new and changed documents,
        delete the ones no longer derived, leave the rest; batches of at most ``CALIBRATION_BATCH``. A failed batch
        raises ``ContinuityWriteError`` with what was committed; the next run's diff completes it."""
        collection = self.db.collection(name)
        stored = {snap.id: snap.to_dict() or {} async for snap in collection.stream()}
        puts = [key for key in sorted(derived) if stored.get(key) != derived[key]]
        deletes = sorted(set(stored) - set(derived))
        ops = [("set", key) for key in puts] + [("delete", key) for key in deletes]
        written = 0
        for start in range(0, len(ops), CALIBRATION_BATCH):
            chunk = ops[start:start + CALIBRATION_BATCH]
            batch = self.db.batch()
            for kind, key in chunk:
                if kind == "set":
                    batch.set(collection.document(key), derived[key])
                else:
                    batch.delete(collection.document(key))
            try:
                await batch.commit()
            except Exception as exc:
                raise ContinuityWriteError(f"{name}: a batch failed", written=written,
                                           pending=len(ops) - written) from exc
            written += len(chunk)
        return {"put": len(puts), "deleted": len(deletes), "unchanged": len(derived) - len(puts)}

    async def sync_continuity_labels(self, docs: list[dict]) -> dict[str, int]:
        """D-1, D-9, D-10, E2-3: ``continuityLabels`` made exactly ``docs``. Every label must be a stored label
        (``label_doc``'s fields, its key the identity of its own ids) and never synthetic; one that is not refuses the
        whole call before anything is written."""
        from app.core import rc3_continuity_calibration as cal

        derived: dict[str, dict] = {}
        for doc in docs:
            if not isinstance(doc, dict) or set(doc) != LABEL_FIELDS:
                raise ValueError(f"a stored label has exactly the fields {sorted(LABEL_FIELDS)}")
            if doc["source"] not in cal.COUNTED_SOURCES:
                raise ValueError(f"a {doc['source']!r} label is never stored")
            if doc["key"] != cal.label_key(doc["projectId"], doc["runId"], doc["directionId"], doc["itemId"]):
                raise ValueError(f"label {doc['key']!r} is not the identity of its own item")
            if doc["key"] in derived:
                raise ValueError(f"label {doc['key']!r} is given twice")
            derived[doc["key"]] = doc
        return await self._sync_collection(CONTINUITY_LABELS, derived)

    async def sync_continuity_aggregates(self, aggregates: dict[str, dict]) -> dict[str, int]:
        """D-10, E2-3: ``continuityCalibration/{ruleId}`` made exactly ``aggregates`` (``rc3_continuity_calibration
        .aggregates``). A rule ID must be plain and match its record, which must have exactly the aggregate fields."""
        for rule, doc in aggregates.items():
            if not isinstance(rule, str) or not _RULE_ID.match(rule):
                raise ValueError(f"{rule!r} is not a rule ID")
            if not isinstance(doc, dict) or set(doc) != AGGREGATE_FIELDS or doc["ruleId"] != rule:
                raise ValueError(f"the calibration record of {rule} has exactly the fields {sorted(AGGREGATE_FIELDS)}")
        return await self._sync_collection(CONTINUITY_CALIBRATION, dict(aggregates))

    async def list_continuity_aggregates(self) -> dict[str, dict]:
        """RC4 E4c (owner decision U-E4c-5, 2026-11-18): the stored per-rule calibration records
        (``continuityCalibration/{ruleId}``, written only by the calibration script's ``rebuild --save``), by rule ID,
        as stored. Read only."""
        return {snap.id: snap.to_dict() or {} async for snap in self.db.collection(CONTINUITY_CALIBRATION).stream()}

    async def save_continuity_enforcement(self, expect_revision: int, decide) -> tuple[dict, dict] | None:
        """D-5 to D-8, E2-4: one change of the enforcement record, in one transaction with its create-only history entry.

        The stored record is read and must be valid (``validate_record``; an invalid one is refused, never replaced) and
        at ``expect_revision`` (0 for none), else ``ContinuityConflictError``. ``decide(record or None)`` (E3d-1's
        ``calibrate`` or ``return_to_s2``) gives ``(record, history)`` or None (no change: nothing is written). The new
        record must be valid and the next revision, and its history entry that revision; the record is set and the entry
        created (``history/{revision:06d}``) together, or neither is. A contended transaction is retried by Firestore,
        which reads, checks and decides again."""
        from app.core import rc3_continuity_calibration as cal

        if not isinstance(expect_revision, int) or isinstance(expect_revision, bool) or expect_revision < 0:
            raise ValueError("expect_revision is the stored revision (0 when there is no record)")
        record_ref = self._continuity_enforcement_ref()
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> tuple[dict, dict] | None:
            snapshot = await record_ref.get(transaction=transaction)
            current = snapshot.to_dict() if snapshot.exists else None
            if current is not None:
                cal.validate_record(current)  # D-8: refused, never built on or replaced
            revision = 0 if current is None else current["revision"]
            if revision != expect_revision:
                raise ContinuityConflictError(f"the enforcement record is at revision {revision}, not {expect_revision}")
            result = decide(current)
            if result is None:
                return None
            record, history = result
            cal.validate_record(record)
            if record["revision"] != revision + 1 or (history or {}).get("revision") != record["revision"]:
                raise ValueError(f"a change makes revision {revision + 1}, with its history entry")
            transaction.set(record_ref, record)
            transaction.create(self._continuity_history_ref(record["revision"]), history)
            return record, history

        return await _txn(transaction)

    async def list_continuity_history(self, limit: int = 20) -> list[dict]:
        """E2-6: the enforcement record's latest history entries, newest first (read only)."""
        entries = [snap.to_dict() or {} async for snap in
                   self._continuity_enforcement_ref().collection("history").stream()]
        return sorted(entries, key=lambda entry: entry.get("revision") or 0, reverse=True)[:max(0, limit)]

    async def list_recent_runs(self, project_id: str, limit: int = 5) -> list[dict]:
        """Audit P2.5: the project's latest runs, newest first, each with its ``runId``."""
        ref = (
            self.db.collection("projects").document(project_id).collection("rc3Runs")
            .order_by("createdAt", direction=firestore.Query.DESCENDING).limit(limit)
        )
        return [{**(doc.to_dict() or {}), "runId": doc.id} async for doc in ref.stream()]

    async def create_sheet_copy(self, project_id: str, kind: str, data: dict, doc_id: str | None = None) -> str:
        """Audit P2.5: a series sheet copied into this project (a prop, or a background for a place).
        ``doc_id``: this project's undrawn entry for the ID, filled in place instead of a second doc."""
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        project_ref = self.db.collection("projects").document(project_id)
        collection = (
            project_ref.collection("bgSheet").document("settings").collection("backgrounds")
            if kind == "place"
            else project_ref.collection("propDesigner").document("settings").collection("props")
        )
        ref = collection.document(doc_id) if doc_id else collection.document()
        stamps = {"updatedAt": SERVER_TIMESTAMP, **({} if doc_id else {"createdAt": SERVER_TIMESTAMP})}
        await ref.set({**data, **stamps}, merge=True)
        return ref.id

    async def get_style_profile(self, project_id: str) -> dict | None:
        """The project's style profile, shared with Prop Designer (``propDesigner/settings.styleProfile``)."""
        snapshot = await (
            self.db.collection("projects").document(project_id).collection("propDesigner").document("settings").get()
        )
        return ((snapshot.to_dict() or {}).get("styleProfile") or None) if snapshot.exists else None

    async def get_ledger_entry(self, project_id: str, entry_id: str) -> dict | None:
        """W3: one ledger entry, or None."""
        snapshot = await self._ledger_doc(project_id, entry_id).get()
        return {**(snapshot.to_dict() or {}), "entryId": entry_id} if snapshot.exists else None

    async def list_series_ledger(self, project_id: str) -> list[dict]:
        """Batch 16: the ledger entries of every other project in this project's series, each
        with its ``projectId``; [] without a series."""
        series_id = (await self.get_project(project_id) or {}).get("seriesId")
        match_checked_series(project_id, series_id)  # Phase 0 P0-4i (SR-30)
        if not series_id:
            return []
        out: list[dict] = []
        async for doc in self.db.collection("projects").where("seriesId", "==", series_id).stream():
            if doc.id != project_id:
                out.extend({**entry, "projectId": doc.id} for entry in await self.list_ledger(doc.id))
        return story_state.revealed_by(out, [*await self.earlier_projects(project_id), project_id])  # P2-8

    async def earlier_projects(self, project_id: str, limit: int = 200) -> list[str]:
        """W0: the projects before this one in its series, nearest first, by ``predecessorId``.

        Stops at a cycle, a missing project, a project in another series, or ``limit`` hops; []
        without a series. Until episodes have an order (W1), the chain is the only order known.
        """
        project = await self.get_project(project_id) or {}
        series_id = project.get("seriesId")
        match_checked_series(project_id, series_id)  # Phase 0 P0-4i (SR-30)
        if not series_id:
            return []
        if get_settings().rc3_story_timeline_enabled:
            # W1: the series' episode order, when it places this project.
            view = await self.episode_order(project_id)
            earlier = story_position.earlier_in_order(view["order"], project_id) if view else None
            if earlier is not None:
                return earlier[:limit]
        out: list[str] = []
        seen = {project_id}
        current = project.get("predecessorId")
        while current and current not in seen and len(out) < limit:
            doc = await self.get_project(current)
            if not doc or doc.get("seriesId") != series_id:
                break
            out.append(current)
            seen.add(current)
            current = doc.get("predecessorId")
        return out

    # --- W1 (intent rc3-episodes-have-no-order-or-timeline): episode order -------------------

    def _episodes_col(self, series_id: str) -> Any:
        return self.db.collection("series").document(series_id).collection("episodes")

    async def series_projects(self, series_id: str) -> dict[str, dict]:
        """``{projectId: {predecessorId, name}}`` of every project in the series."""
        out: dict[str, dict] = {}
        async for doc in self.db.collection("projects").where("seriesId", "==", series_id).stream():
            data = doc.to_dict() or {}
            out[doc.id] = {"predecessorId": data.get("predecessorId"), "name": data.get("name") or ""}
        return out

    async def stored_episode_order(self, series_id: str) -> dict[str, Any]:
        """The PD's numbers: ``{projectId: order}`` from ``series/{s}/episodes``."""
        out: dict[str, Any] = {}
        async for doc in self._episodes_col(series_id).stream():
            out[doc.id] = (doc.to_dict() or {}).get("order")
        return out

    async def episode_order(self, project_id: str) -> dict | None:
        """``{seriesId, projects, order, source, problems}`` for the project's series; None without one."""
        series_id = (await self.get_project(project_id) or {}).get("seriesId")
        match_checked_series(project_id, series_id)  # Phase 0 P0-4i (SR-30)
        if not series_id:
            return None
        projects = await self.series_projects(series_id)
        result = story_position.episode_order(projects, await self.stored_episode_order(series_id))
        return {"seriesId": series_id, "projects": projects, **result}

    async def series_owner(self, series_id: str) -> str | None:
        """RC4 SA-P4 N2-1a-3c-2 (D-3c-6, T-5): the ``ownerId`` of ``series/{series_id}`` exactly as stored, read
        outside any transaction; None for a malformed ID (nothing is read), a missing document, or an ``ownerId`` that
        is not a string with something besides whitespace. Reads only: it never writes, repairs or infers an owner (no
        project, membership or editor fallback); the caller decides. A failed read is raised, never read as no
        owner."""
        if not _plain_id(series_id):
            return None
        snapshot = await self.db.collection("series").document(series_id).get()
        owner = (snapshot.to_dict() or {}).get("ownerId") if snapshot.exists else None
        return owner if isinstance(owner, str) and owner.strip() else None

    async def previous_episode(self, project_id: str) -> str | None:
        """The episode before this one by order when the order places it, else ``predecessorId``."""
        view = await self.episode_order(project_id)
        if view and project_id in view["order"]:
            return story_position.previous_in_order(view["order"], project_id)
        return (await self.get_project(project_id) or {}).get("predecessorId")

    # --- W2 (intent rc3-entities-have-no-series-identity): series identity ---------------------

    _IDENTITY_REGISTRIES = {"C": "characterRegistry", "L": "placeRegistry", "I": "itemRegistry"}

    def _identity_doc(self, series_id: str, letter: str) -> Any:
        return (
            self.db.collection("series").document(series_id)
            .collection(self._IDENTITY_REGISTRIES[letter]).document("map")
        )

    async def series_glossaries(self, series_id: str) -> dict[str, list]:
        """``{projectId: glossary}`` of every project in the series ([] for one without)."""
        id_converter = get_id_converter_service()
        out: dict[str, list] = {}
        for project_id in await self.series_projects(series_id):
            out[project_id] = ((await id_converter.get_data(project_id)) or {}).get("glossary") or []
        return out

    async def registry_docs(self, series_id: str) -> dict[str, dict]:
        """The #984 character, #985 place and W2 item registry docs, by kind name."""
        out: dict[str, dict] = {}
        for letter, kind in story_entities.REGISTRY_OF.items():
            snapshot = await self._identity_doc(series_id, letter).get()
            out[kind] = (snapshot.to_dict() or {}) if snapshot.exists else {}
        return out

    async def entity_index(self, project_id: str) -> dict | None:
        """The series identity index (``story_entities.series_index``) with ``seriesId`` and the
        registry docs; None without a series. Ordered by W1 when that is on."""
        series_id = (await self.get_project(project_id) or {}).get("seriesId")
        match_checked_series(project_id, series_id)  # Phase 0 P0-4i (SR-30)
        if not series_id:
            return None
        order = None
        if get_settings().rc3_story_timeline_enabled:
            view = await self.episode_order(project_id)
            if view:
                order = sorted(view["order"], key=lambda p: view["order"][p])
        registries = await self.registry_docs(series_id)
        index = story_entities.series_index(await self.series_glossaries(series_id), registries, order)
        return {"seriesId": series_id, "registries": registries, **index}

    async def set_identity_decision(
        self, series_id: str, action: str, letter: str, key: str, canonical: str | None = None,
        project_id: str | None = None,
    ) -> None:
        """One PD decision, merged into the kind's registry doc. The #984/#985 ID rewrite reads
        the same ``nameAliases`` and ``nameSplits``, so one decision serves both."""
        from google.cloud.firestore_v1 import (
            DELETE_FIELD,
            SERVER_TIMESTAMP,
            ArrayRemove,
            ArrayUnion,
        )

        changes = {
            "link": lambda: {"nameAliases": {key: canonical}},
            "unlink": lambda: {"nameAliases": {key: DELETE_FIELD}},
            "split": lambda: {"nameSplits": {project_id: ArrayUnion([key])}},
            "unsplit": lambda: {"nameSplits": {project_id: ArrayRemove([key])}},
            "confirm_item": lambda: {"names": {key: key}},
            "unconfirm_item": lambda: {"names": {key: DELETE_FIELD}},
        }
        await self._identity_doc(series_id, letter).set({**changes[action](), "updatedAt": SERVER_TIMESTAMP}, merge=True)

    async def list_earlier_ledger(self, project_id: str) -> list[dict]:
        """W0: the ledger entries of the earlier episodes only, each with its ``projectId``; a
        later episode's facts never reach an earlier one."""
        out: list[dict] = []
        earlier_ids = await self.earlier_projects(project_id)
        for earlier in earlier_ids:
            out.extend({**entry, "projectId": earlier} for entry in await self.list_ledger(earlier))
        return story_state.revealed_by(out, [*earlier_ids, project_id])  # P2-8: nothing revealed after this episode

    # --- RC4 SA-P4 N2-1a-3b-1: the condition guard and the transactional readers -----------------------------------

    def _condition_guard_ref(self, project_id: str, series_id: str | None) -> Any:
        """The one condition guard of a series (``series/{s}/rc3LedgerGuards/conditions``), or of a project without one
        (``projects/{p}/rc3LedgerGuards/conditions``). The caller passes the series its transaction read from the
        project document, never a requested one; no character identity is involved."""
        if not _plain_id(project_id) or (series_id is not None and not _plain_id(series_id)):
            raise TypeError("a guard is scoped by a project ID and an optional series ID, each one path segment")
        parent = (self.db.collection("series").document(series_id) if series_id
                  else self.db.collection("projects").document(project_id))
        return parent.collection(_LEDGER_GUARD_COLLECTION).document(_LEDGER_GUARD_DOC)

    async def _read_condition_guard(self, transaction: Any, project_id: str, series_id: str | None) -> LedgerGuardState:
        """The guard as ``transaction`` reads it. Missing: to be created by this transaction. Present but malformed,
        of an unknown schema or of another scope: 503 ``ledger_guard_invalid``; it is never overwritten or repaired."""
        from app.core.rc3_ledger import LedgerFactRefused

        ref = self._condition_guard_ref(project_id, series_id)
        scope, scope_id = ("series", series_id) if series_id else ("project", project_id)
        snapshot = await ref.get(transaction=transaction)
        if not snapshot.exists:
            return LedgerGuardState(ref, scope, scope_id, False, 0)
        data = snapshot.to_dict()
        problem = _ledger_guard_problem(data, scope, scope_id)
        if problem:
            raise LedgerFactRefused(
                "ledger_guard_invalid", f"The ledger's condition guard is invalid ({problem}); it needs an explicit repair",
                status=503, detail={"reason": problem, "scope": scope, "scopeId": scope_id},
            )
        return LedgerGuardState(ref, scope, scope_id, True, data["revision"])

    @staticmethod
    def _write_condition_guard(
        transaction: Any, state: LedgerGuardState, attempt: LedgerGuardAttempt, *, op: str, project_id: str,
        entry_id: str | None, actor_uid: str,
    ) -> int:
        """Queue the guard's update in ``transaction`` (the caller's, after all its reads): created with revision 1 when
        missing, else the next revision, with when, who and what. Once per attempt; returns the new revision."""
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        if not isinstance(state, LedgerGuardState) or not isinstance(attempt, LedgerGuardAttempt):
            raise TypeError("the guard state and the attempt come from this transaction")
        if attempt.written:
            raise TypeError("a guarded transaction updates its guard once")
        if op not in LEDGER_GUARD_OPS:
            raise TypeError(f"op must be one of {LEDGER_GUARD_OPS}")
        if not _plain_id(project_id) or not (entry_id is None or isinstance(entry_id, str)):
            raise TypeError("the guarded write names its project and entry")
        if not isinstance(actor_uid, str) or not actor_uid:
            raise TypeError("actor_uid is the authenticated, server-derived UID")
        revision = state.revision + 1
        payload = {"revision": revision, "updatedAt": SERVER_TIMESTAMP, "updatedByUid": actor_uid,
                   "lastWrite": {"op": op, "projectId": project_id, "entryId": entry_id}}
        if state.exists:
            transaction.update(state.ref, payload)
        else:
            transaction.create(state.ref, {"schema": LEDGER_GUARD_SCHEMA, "scope": state.scope,
                                           "scopeId": state.scope_id, **payload})
            attempt.created = True
        attempt.written = True
        return revision

    async def _run_guarded(self, fn: Callable[[Any, LedgerGuardAttempt], Awaitable[Any]]) -> Any:
        """Run ``fn(transaction, attempt)`` in one Firestore transaction that must update the condition guard (else
        nothing is written). Contention (Aborted) is retried by the SDK; its exhausted retries are 503 ``ledger_busy``
        (only that SDK error, D-3b1-3). A ``LedgerFactRefused`` passes unchanged. ``AlreadyExists`` is run once more
        only when the failed attempt's one create was the missing guard: another writer created it first (D-3b1-2);
        any other duplicate passes unchanged."""
        from google.api_core.exceptions import AlreadyExists

        from app.core.rc3_ledger import LedgerFactRefused

        for run in range(2):
            attempts: list[LedgerGuardAttempt] = []

            @firestore.async_transactional
            async def _txn(transaction: Any) -> Any:
                attempt = LedgerGuardAttempt()
                attempts.append(attempt)
                result = await fn(transaction, attempt)
                if not attempt.written:
                    raise RuntimeError("a guarded transaction must update its condition guard")
                return result

            try:
                return await _txn(self.db.transaction())
            except LedgerFactRefused:
                raise
            except AlreadyExists:
                last = attempts[-1] if attempts else None
                if run == 0 and last is not None and last.created and not last.other_creates:
                    continue
                raise
            except ValueError as exc:
                if _is_retry_exhaustion(exc):
                    raise LedgerFactRefused("ledger_busy", "The ledger is busy: try again", status=503) from exc
                raise
        raise RuntimeError("the guard race is retried once only")

    async def _series_projects_in(self, transaction: Any, series_id: str, reads: _LedgerReads) -> dict[str, dict]:
        """``series_projects`` read in ``transaction``."""
        docs = await self.db.collection("projects").where("seriesId", "==", series_id).get(transaction=transaction)
        reads.add(len(docs))
        out: dict[str, dict] = {}
        for doc in sorted(docs, key=lambda d: d.id):
            data = doc.to_dict() or {}
            out[doc.id] = {"predecessorId": data.get("predecessorId"), "name": data.get("name") or ""}
        return out

    async def _stored_order_in(self, transaction: Any, series_id: str, reads: _LedgerReads) -> dict[str, Any]:
        """``stored_episode_order`` read in ``transaction``."""
        docs = await self._episodes_col(series_id).get(transaction=transaction)
        reads.add(len(docs))
        return {doc.id: (doc.to_dict() or {}).get("order") for doc in sorted(docs, key=lambda d: d.id)}

    async def _earlier_projects_in(
        self, transaction: Any, project_id: str, project: dict, series_id: str | None, reads: _LedgerReads, *,
        limit: int = 200,
    ) -> tuple[list[str], dict | None]:
        """``earlier_projects`` read in ``transaction`` from the project document it already read: the W1 order when
        the timeline gate is on and it places this project (the pure ``story_position`` rules), else the predecessor
        chain with the same stop rules (a cycle, a missing project, another series, ``limit`` hops). Also returns the
        W1 view (None with the gate off), which the identity index orders by."""
        from app.core.rc3_ledger import LedgerFactRefused

        if not series_id:
            return [], None
        view = None
        if get_settings().rc3_story_timeline_enabled:
            projects = await self._series_projects_in(transaction, series_id, reads)
            stored = await self._stored_order_in(transaction, series_id, reads)
            view = {"seriesId": series_id, "projects": projects, **story_position.episode_order(projects, stored)}
            earlier = story_position.earlier_in_order(view["order"], project_id)
            if earlier is not None:
                return earlier[:limit], view
        out: list[str] = []
        seen = {project_id}
        current = project.get("predecessorId")
        while current and current not in seen and len(out) < limit:
            if not _plain_id(current):
                raise LedgerFactRefused("heal_context_invalid", "A project's predecessor link is malformed", status=409)
            snapshot = await self.db.collection("projects").document(current).get(transaction=transaction)
            reads.add(1)
            doc = snapshot.to_dict() if snapshot.exists else None
            if not doc or doc.get("seriesId") != series_id:
                break
            out.append(current)
            seen.add(current)
            current = doc.get("predecessorId")
        return out, view

    async def _identity_index_in(
        self, transaction: Any, series_id: str | None, view: dict | None, reads: _LedgerReads,
    ) -> dict | None:
        """``entity_index`` read in ``transaction``: the three registry documents and every series project's
        ``idConverter/data`` glossary, ordered by the W1 view as ``entity_index`` orders them. A missing document reads
        as empty (D-3b1-1); malformed data is 409 ``heal_context_invalid``; a failed read is never read as empty. No
        service is called."""
        from app.core.rc3_ledger import LedgerFactRefused

        if not series_id:
            return None
        order = sorted(view["order"], key=lambda p: view["order"][p]) if view else None
        registries: dict[str, Any] = {}
        for letter, kind in story_entities.REGISTRY_OF.items():
            snapshot = await self._identity_doc(series_id, letter).get(transaction=transaction)
            reads.add(1)
            registries[kind] = (snapshot.to_dict() or {}) if snapshot.exists else {}
        projects = view["projects"] if view else await self._series_projects_in(transaction, series_id, reads)
        glossaries: dict[str, Any] = {}
        for project_id in projects:
            ref = self.db.collection("projects").document(project_id).collection("idConverter").document("data")
            snapshot = await ref.get(transaction=transaction)
            reads.add(1)
            glossaries[project_id] = ((snapshot.to_dict() or {}) if snapshot.exists else {}).get("glossary") or []
        problem = _identity_problem(registries, glossaries)
        if problem:
            raise LedgerFactRefused("heal_context_invalid", f"The series identity data is malformed ({problem})",
                                    status=409, detail={"reason": problem})
        index = story_entities.series_index(glossaries, registries, order)
        return {"seriesId": series_id, "registries": registries, **index}

    async def _condition_entries_in(
        self, transaction: Any, project_id: str, earlier: list[str], reads: _LedgerReads,
    ) -> list[dict]:
        """Every condition entry (``attribute == condition``: keyless legacy entries included) of the earlier
        episodes, nearest first, then of this one, read in ``transaction``. An earlier entry carries its ``projectId``
        (as ``list_earlier_ledger`` gives it); this episode's keep their stored shape. Later episodes are never read."""
        out: list[dict] = []
        for source in [*earlier, project_id]:
            col = self.db.collection("projects").document(source).collection("rc3Ledger")
            docs = await col.where("attribute", "==", "condition").get(transaction=transaction)
            reads.add(len(docs))
            for doc in sorted(docs, key=lambda d: d.id):
                entry = {**(doc.to_dict() or {}), "entryId": doc.id}
                if source != project_id:
                    entry["projectId"] = source
                out.append(entry)
        return out

    async def _read_condition_snapshot(
        self, transaction: Any, project_id: str, actor_uid: str, *, subject_entry: dict | None = None,
        with_facts: bool = True,
    ) -> ConditionContext:
        """RC4 SA-P4 N2-1a-3b-1: everything a guarded condition write decides on, read in ``transaction`` before any
        write: the project (404 ``not_found`` when missing; 403 ``forbidden`` unless ``actor_uid``, the authenticated
        server-derived UID, is its owner: D-3b1-4), the guard of its series or of the project, and with ``with_facts``
        the earlier episodes and their rank, the identity index (registry mode ``on`` only) and every condition entry,
        annotated as the resolver reads them, with ``subject_entry`` annotated the same way. Pure reads."""
        from app.core import story_state
        from app.core.rc3_ledger import LedgerFactRefused

        if not _plain_id(project_id):
            raise TypeError("project_id must be a project ID")
        if not isinstance(actor_uid, str) or not actor_uid:
            raise TypeError("actor_uid is the authenticated, server-derived UID")
        reads = _LedgerReads()
        snapshot = await self.db.collection("projects").document(project_id).get(transaction=transaction)
        reads.add(1)
        if not snapshot.exists:
            raise LedgerFactRefused("not_found", "No such project", status=404)
        project = snapshot.to_dict() or {}
        if project.get("ownerId") != actor_uid:
            raise LedgerFactRefused("forbidden", "Only the project's owner can change its ledger", status=403)
        series_id = project.get("seriesId") or None
        # Phase 0 P0-4i (SR-30): on this transaction's own read, so a move after it aborts the commit and the retry
        # reads the new link and refuses it.
        match_checked_series(project_id, series_id)
        if series_id is not None and not _plain_id(series_id):
            raise LedgerFactRefused("heal_context_invalid", "The project's series is malformed", status=409)
        guard = await self._read_condition_guard(transaction, project_id, series_id)
        reads.add(1)
        settings = get_settings()
        timeline = bool(settings.rc3_story_timeline_enabled)
        registry = settings.rc3_entity_registry_mode == "on"
        earlier: list[str] = []
        index = None
        entries: list[dict] = []
        subject = None
        if with_facts:
            earlier, view = await self._earlier_projects_in(transaction, project_id, project, series_id, reads)
            if registry:
                index = await self._identity_index_in(transaction, series_id, view, reads)
            entries = await self._condition_entries_in(transaction, project_id, earlier, reads)
            if index:
                entries = story_entities.annotate_facts(entries, index, project_id, project_id)
            if subject_entry is not None:
                subject = copy.deepcopy(dict(subject_entry))
                if index:
                    subject = story_entities.annotate_facts([subject], index, project_id, project_id)[0]
        return ConditionContext(
            project_id=project_id, project=copy.deepcopy(project), owner_uid=actor_uid, series_id=series_id,
            guard=guard, timeline=timeline, registry=registry, earlier=tuple(earlier),
            rank=story_state.ranks_from_nearest(earlier), index=index, entries=tuple(entries), subject=subject,
            reads=reads.count,
        )

    # --- RC4 SA-P4 N2-1a-3b-2: the atomic heal transactions -----------------------------------------------------------

    async def approve_ledger_heal(self, project_id: str, entry_id: str, key: str | None, actor: Any) -> dict:
        """RC4 SA-P4 N2-1a-3b-2: the owner approves one staging heal proposal, bound to the one active condition ``key``
        names (always a staging heal: a permanent condition is refused). One guarded transaction reads everything
        first (the proposal, the project and its owner, the guard, the order, the identity data, every condition
        entry), then decides, then writes the proposal (``key``, ``status: approved``, ``permanence: lasting``,
        ``healTarget``, ``decidedBy``, ``decidedByUid``, ``decidedAt``) and the guard together. ``actor`` is
        ``{uid, name}`` from the authenticated principal.

        Refusals (D-3b2-2), after the owner check: 404 ``not_found``; 409 ``heal_context_changed`` when the entry is no
        longer a heal; 409 ``heal_already_decided`` when retired; 409 ``heal_context_invalid`` for an unknown status;
        422 ``heal_permanence_refused``; and the target decision's own. Asked again for an approved heal (D-3b2-1,
        D-3b2-3): the same stored key whose current target is the stored one (or has since ended) is 200 with no write
        (``changed: False``); another key, or a newer fact holding the key, is 409 ``heal_already_decided``; a
        malformed stored target is 409 ``heal_context_invalid``. Returns ``{entryId, status, key, healTarget,
        changed}``."""
        from collections.abc import Mapping

        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        from app.core import rc3_ledger, story_state
        from app.core.rc3_ledger import LedgerFactRefused

        if not isinstance(actor, Mapping) or not all(
            isinstance(actor.get(f), str) and actor.get(f) for f in ("uid", "name")
        ):
            raise TypeError("actor must be {uid, name}, resolved from the authenticated principal")
        uid, name = actor["uid"], actor["name"]
        if not _plain_id(project_id) or not _plain_id(entry_id):
            raise TypeError("project_id and entry_id must be IDs")
        if key is not None and not isinstance(key, str):
            raise TypeError("key must be a string or None")

        async def fn(transaction: Any, attempt: LedgerGuardAttempt) -> dict:
            ref = self._ledger_doc(project_id, entry_id)
            stored = await ref.get(transaction=transaction)
            proposal = {**(stored.to_dict() or {}), "entryId": entry_id} if stored.exists else None
            context = await self._read_condition_snapshot(transaction, project_id, uid, subject_entry=proposal)
            # Every read is done (the owner was checked first); from here on, decisions and then the writes.
            if proposal is None:
                raise LedgerFactRefused("not_found", "No such ledger entry", status=404)
            heal = context.subject
            if heal.get("attribute") != "condition" or not story_state.is_healing(heal):
                raise LedgerFactRefused("heal_context_changed", "This entry is no longer a heal to approve", status=409)
            entries = list(context.entries)
            status = heal.get("status")
            if status == "retired":
                raise LedgerFactRefused("heal_already_decided", "This heal was retired", status=409)
            if status == "approved":
                bound = heal.get("healTarget")
                try:
                    identity = rc3_ledger.heal_target_identity(bound)
                except TypeError:
                    identity = None
                if identity is None or heal.get("key") != identity[0]:
                    raise LedgerFactRefused("heal_context_invalid", "The approved heal's target record is malformed",
                                            status=409)
                if key != identity[0]:
                    raise LedgerFactRefused("heal_already_decided", "This heal ends another condition", status=409)
                listing = rc3_ledger.heal_candidates(entries, context.rank, project_id, heal, staging=True)
                current = next((c for c in listing["candidates"] if c["key"] == key), None)
                if current is not None and rc3_ledger.heal_target_identity(current) != identity:
                    raise LedgerFactRefused("heal_already_decided", "Another fact now holds this condition", status=409)
                raise _LedgerNoChange({"entryId": entry_id, "status": "approved", "key": identity[0],
                                       "healTarget": copy.deepcopy(dict(bound)), "changed": False})
            if status != "proposed":
                raise LedgerFactRefused("heal_context_invalid", "This heal has no known status", status=409)
            if heal.get("permanence") not in (None, "lasting"):
                raise LedgerFactRefused("heal_permanence_refused", "A heal is lasting: it ends its condition for good")
            decision = rc3_ledger.heal_target_decision(entries, context.rank, project_id, heal, key, staging=True)
            record = rc3_ledger.heal_target_record(decision["target"])
            transaction.update(ref, {"key": record["key"], "status": "approved", "permanence": "lasting",
                                     "healTarget": record, "decidedBy": name, "decidedByUid": uid,
                                     "decidedAt": SERVER_TIMESTAMP})
            self._write_condition_guard(transaction, context.guard, attempt, op="heal_approve", project_id=project_id,
                                        entry_id=entry_id, actor_uid=uid)
            return {"entryId": entry_id, "status": "approved", "key": record["key"], "healTarget": copy.deepcopy(record),
                    "changed": True}

        try:
            return await self._run_guarded(fn)
        except _LedgerNoChange as unchanged:
            return unchanged.result

    async def create_ledger_fact(self, project_id: str, fact: Any, actor: Any) -> dict:
        """RC4 SA-P4 N2-1a-3b-2: the owner adds one approved fact (any attribute, D-3b2-4), built by
        ``rc3_ledger.build_ledger_fact`` from the client fields only (``_LEDGER_FACT_FIELDS``, D-3b2-9; anything else is
        a ``TypeError``). A heal (a condition with a clearing value) is always an owner's heal: it may end an active
        permanent condition, and its target is decided in the transaction (never a staging heal).

        The builder runs first, as a dry run, so its refusals keep their order and need no transaction (D-3b2-6; a heal
        is checked against a placeholder target that is thrown away). One guarded transaction then reads the project
        and its owner and the guard (and for a heal, the order, the identity data and every condition entry), decides
        the heal's target, reads the new entry's document (409 ``exists`` when it is there), and creates the entry
        (with ``createdAt`` and ``decidedAt``, D-3b2-8) and updates the guard together. A commit that finds the entry
        created meanwhile is 409 ``exists``; one that lost only the guard's first creation is 503 ``ledger_busy``
        (D-3b2-5). Returns the entry with ``changed: True``."""
        from collections.abc import Mapping

        from google.api_core.exceptions import AlreadyExists
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        from app.core import rc3_ledger, story_state
        from app.core.rc3_ledger import LedgerFactRefused

        if not isinstance(actor, Mapping) or not all(
            isinstance(actor.get(f), str) and actor.get(f) for f in ("uid", "name")
        ):
            raise TypeError("actor must be {uid, name}, resolved from the authenticated principal")
        uid, name = actor["uid"], actor["name"]
        if not _plain_id(project_id):
            raise TypeError("project_id must be a project ID")
        if not isinstance(fact, Mapping) or set(fact) - set(_LEDGER_FACT_FIELDS):
            raise TypeError(f"a PD fact takes only the client fields {_LEDGER_FACT_FIELDS}")
        fields = {f: copy.deepcopy(fact[f]) for f in _LEDGER_FACT_FIELDS if f in fact}
        server = {"project_id": project_id, "origin": "pd", "cause": {"verb": "pd"}, "actor": {"uid": uid, "name": name}}
        value = fields.get("value")
        healing = fields.get("attribute") == "condition" and isinstance(value, str) and story_state.is_healing(
            {"attribute": "condition", "value": story_state._text(value)})
        placeholder = {"key": fields.get("key"), "entryId": "dry-run", "projectId": project_id} if healing else None
        draft = rc3_ledger.build_ledger_fact(**fields, **server, heal_target=placeholder)
        subject = {k: draft[k] for k in ("entityId", "attribute", "value", "validFrom")} if healing else None

        async def fn(transaction: Any, attempt: LedgerGuardAttempt) -> dict:
            context = await self._read_condition_snapshot(transaction, project_id, uid, subject_entry=subject,
                                                          with_facts=healing)
            entry = draft
            if healing:
                decision = rc3_ledger.heal_target_decision(list(context.entries), context.rank, project_id,
                                                           context.subject, draft["key"], staging=False)
                entry = rc3_ledger.build_ledger_fact(**fields, **server, heal_target=decision["target"])
            ref = self._ledger_doc(project_id, entry["entryId"])
            if (await ref.get(transaction=transaction)).exists:
                raise LedgerFactRefused("exists", "The same fact is already in the ledger", status=409)
            # Every read is done; the entry and the guard are written together.
            transaction.create(ref, {**entry, "createdAt": SERVER_TIMESTAMP, "decidedAt": SERVER_TIMESTAMP})
            attempt.other_creates += 1
            self._write_condition_guard(transaction, context.guard, attempt, op="heal_create" if healing else "fact_create",
                                        project_id=project_id, entry_id=entry["entryId"], actor_uid=uid)
            return {**copy.deepcopy(entry), "changed": True}

        try:
            return await self._run_guarded(fn)
        except AlreadyExists as exc:
            if (await self._ledger_doc(project_id, draft["entryId"]).get()).exists:
                raise LedgerFactRefused("exists", "The same fact is already in the ledger", status=409) from exc
            raise LedgerFactRefused("ledger_busy", "The ledger is busy: try again", status=503) from exc

    async def decide_ledger_entry(self, project_id: str, entry_id: str, actor: Any, decide: Any) -> dict:
        """RC4 SA-P4 N2-1a-3b-3a (D-3b3-1 to D-3b3-4): the owner's decision on one stored entry (approve, retire, edit,
        end), in one guarded transaction. It reads the entry, the project and its owner and the guard first; then
        ``decide(entry)`` (pure: given a deep copy, which it must not change, it returns only
        ``rc3_ledger.LEDGER_CHANGE_FIELDS``) is checked by ``rc3_ledger.ledger_change_problem`` (the D6 and D-I rules,
        422 with the code's message); then the entry update (with ``decidedBy``, ``decidedByUid`` and ``decidedAt``)
        and the guard update (``entry_update``) are written together. 404 ``not_found`` is reported only after the
        owner check. A heal is approved by ``approve_ledger_heal`` only. ``actor`` is ``{uid, name}`` from the
        authenticated principal. Returns ``{entryId, **fields, changed: True}``."""
        from collections.abc import Mapping

        from google.cloud.firestore_v1 import DELETE_FIELD, SERVER_TIMESTAMP

        from app.core import rc3_ledger
        from app.core.rc3_ledger import LedgerFactRefused

        if not isinstance(actor, Mapping) or not all(
            isinstance(actor.get(f), str) and actor.get(f) for f in ("uid", "name")
        ):
            raise TypeError("actor must be {uid, name}, resolved from the authenticated principal")
        uid, name = actor["uid"], actor["name"]
        if not _plain_id(project_id) or not _plain_id(entry_id):
            raise TypeError("project_id and entry_id must be IDs")
        if not callable(decide):
            raise TypeError("decide is the pure decision on the stored entry")
        # The SDK's sentinels are singletons: a copy keeps them as they are.
        singletons = {id(s): s for s in (SERVER_TIMESTAMP, DELETE_FIELD)}

        async def fn(transaction: Any, attempt: LedgerGuardAttempt) -> dict:
            ref = self._ledger_doc(project_id, entry_id)
            stored = await ref.get(transaction=transaction)
            context = await self._read_condition_snapshot(transaction, project_id, uid, with_facts=False)
            # Every read is done (the owner was checked first); from here on, decisions and then the writes.
            if not stored.exists:
                raise LedgerFactRefused("not_found", "No such ledger entry", status=404)
            entry = {**(stored.to_dict() or {}), "entryId": entry_id}
            given = copy.deepcopy(entry, dict(singletons))
            fields = decide(given)
            if given != entry:
                raise TypeError("decide must not change the entry it is given")
            if not isinstance(fields, Mapping):
                raise TypeError("decide returns the fields to change")
            fields = copy.deepcopy(dict(fields), dict(singletons))
            problem = rc3_ledger.ledger_change_problem(entry, fields)
            if problem:
                raise LedgerFactRefused(problem, rc3_ledger.LEDGER_CHANGE_MESSAGES[problem])
            transaction.update(ref, {**fields, "decidedBy": name, "decidedByUid": uid, "decidedAt": SERVER_TIMESTAMP})
            self._write_condition_guard(transaction, context.guard, attempt, op="entry_update", project_id=project_id,
                                        entry_id=entry_id, actor_uid=uid)
            return {"entryId": entry_id, **copy.deepcopy(fields, dict(singletons)), "changed": True}

        return await self._run_guarded(fn)

    # --- RC4 SA-P4 N2-3 (M94): the owner's answer with its ledger fact, atomically ------------------------------------

    async def answer_state_review_with_ledger(
        self, project_id: str, run_id: str, direction_id: str, decide: Any, actor: Any,
    ) -> tuple[dict, dict]:
        """RC4 SA-P4 N2-3 (M94; owner decisions Q6-a, Q6-b, Q6-g with the G2 amendment to D6/U-3): one owner answer to a
        v4 direction that accepts a staged permanent condition through an owner-origin ledger fact, or withdraws such
        an accept, in one guarded transaction: the answer, the direction, the ledger fact and the series' condition
        guard are written together, or nothing at all.

        Every read comes first: the direction, its run, whether a newer direction of the run exists and the stored
        answers (as ``answer_state_review`` reads them), then the project, its owner and the guard
        (``_read_condition_snapshot``; 403 ``forbidden`` unless ``actor`` is the project's owner). ``decide(doc, run,
        answers, replaced) -> (answer, fields, ledger)`` decides on them (``rc3_state_review.answer_item`` with its
        ``LedgerAnswer`` hook, which records ``ledger.created`` and ``ledger.retired``); one that touches no ledger fact
        is 409 ``answer_changed``. Then the new fact's document is read (409 ``exists`` when there) and, for a
        withdrawal, the withdrawn answer's fact, which only ``rc3_ledger.answer_fact_retirement`` may let this
        transaction retire (409 ``answer_fact_mismatch`` otherwise; an already retired fact is left as it is). Then the
        writes: the answer (create-only), the direction, the new fact (with ``createdAt`` and ``decidedAt``), the
        retirement (``status: retired`` with ``decidedBy``, ``decidedByUid`` and ``decidedAt``) and the guard once
        (``fact_create`` when a fact is made, else ``entry_update``). ``actor`` is ``{uid, name}`` from the
        authenticated principal. A duplicate at commit is 409 ``exists`` (the fact), 409 ``answer_changed`` (the
        answer) or 503 ``ledger_busy`` (only the guard's first creation was lost). Returns ``(answer, fields)``."""
        from collections.abc import Mapping

        from google.api_core.exceptions import AlreadyExists
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        from app.core import rc3_ledger
        from app.core.rc3_ledger import LedgerFactRefused
        from app.core.rc3_state_review import StateReviewRefusedError

        if not isinstance(actor, Mapping) or not all(
            isinstance(actor.get(f), str) and actor.get(f) for f in ("uid", "name")
        ):
            raise TypeError("actor must be {uid, name}, resolved from the authenticated principal")
        uid, name = actor["uid"], actor["name"]
        if not all(_plain_id(v) for v in (project_id, run_id, direction_id)):
            raise TypeError("project_id, run_id and direction_id must be IDs")
        if not callable(decide):
            raise TypeError("decide is the answer's pure decision")
        run_ref = self._doc_ref(project_id, run_id)
        doc_ref = self._direction_ref(project_id, run_id, direction_id)
        answers = doc_ref.collection("stateAnswers")
        last: dict[str, Any] = {}  # the last attempt's new IDs, to tell a duplicate at commit apart

        async def fn(transaction: Any, attempt: LedgerGuardAttempt) -> tuple[dict, dict]:
            snapshot = await doc_ref.get(transaction=transaction)
            if not snapshot.exists:
                raise StateReviewRefusedError("not_found", f"RC3 direction {direction_id} not found", 404)
            doc = snapshot.to_dict() or {}
            run_snapshot = await run_ref.get(transaction=transaction)
            if not run_snapshot.exists:
                raise StateReviewRefusedError("not_found", f"RC3 run {run_id} not found", 404)
            created = doc.get("createdAt")
            newer = [] if created is None else await (
                run_ref.collection("directions").where("createdAt", ">", created).select(["createdAt"]).limit(1)
                .get(transaction=transaction)
            )
            stored = [s.to_dict() or {} for s in await answers.get(transaction=transaction)]
            context = await self._read_condition_snapshot(transaction, project_id, uid, with_facts=False)
            # A direction with no creation time cannot show that no newer one exists: it is treated as replaced.
            answer, fields, ledger = decide(doc, run_snapshot.to_dict() or {}, stored, created is None or bool(newer))
            fact, withdrawn = ledger.created, ledger.retired
            if fact is None and withdrawn is None:
                raise StateReviewRefusedError("answer_changed", "This answer touches no ledger fact; it was loaded for one")
            last.clear()
            last.update(answerId=answer["answerId"], entryId=(fact or {}).get("entryId"))
            new_ref = None
            if fact is not None:
                new_ref = self._ledger_doc(project_id, fact["entryId"])
                if (await new_ref.get(transaction=transaction)).exists:
                    raise LedgerFactRefused("exists", "The same fact is already in the ledger", status=409)
            old_ref, retire = None, False
            if withdrawn is not None:
                old_id = withdrawn.get("ledgerEntryId")
                if not _plain_id(old_id):
                    raise LedgerFactRefused("answer_fact_mismatch", "The withdrawn answer names no ledger fact",
                                            status=409, detail={"entryId": old_id, "reason": "no fact named"})
                old_ref = self._ledger_doc(project_id, old_id)
                old = await old_ref.get(transaction=transaction)
                if not old.exists:
                    raise LedgerFactRefused("not_found", "No such ledger entry", status=404)
                retire = rc3_ledger.answer_fact_retirement({**(old.to_dict() or {}), "entryId": old_id},
                                                           answer=withdrawn, project_id=project_id)
            fields, versions = await self._new_scene_versions(transaction, doc_ref, fields)
            # Every read is done (the owner was checked first); from here on, only the writes.
            for version_ref, version in versions:
                transaction.create(version_ref, version)
                attempt.other_creates += 1
            transaction.create(answers.document(answer["answerId"]), answer)
            attempt.other_creates += 1
            transaction.update(doc_ref, fields)
            if fact is not None:
                transaction.create(new_ref, {**fact, "createdAt": SERVER_TIMESTAMP, "decidedAt": SERVER_TIMESTAMP})
                attempt.other_creates += 1
            if retire:
                transaction.update(old_ref, {"status": "retired", "decidedBy": name, "decidedByUid": uid,
                                             "decidedAt": SERVER_TIMESTAMP})
            self._write_condition_guard(transaction, context.guard, attempt,
                                        op="fact_create" if fact is not None else "entry_update", project_id=project_id,
                                        entry_id=fact["entryId"] if fact is not None else withdrawn["ledgerEntryId"],
                                        actor_uid=uid)
            return answer, fields

        try:
            return await self._run_guarded(fn)
        except AlreadyExists as exc:
            if last.get("entryId") and (await self._ledger_doc(project_id, last["entryId"]).get()).exists:
                raise LedgerFactRefused("exists", "The same fact is already in the ledger", status=409) from exc
            if last.get("answerId") and (await answers.document(last["answerId"]).get()).exists:
                raise StateReviewRefusedError("answer_changed", "This answer was already recorded") from exc
            raise LedgerFactRefused("ledger_busy", "The ledger is busy: try again", status=503) from exc

    async def set_episode_order_guarded(
        self, series_id: str, project_ids: list[str], actor: Any, project_id: str,
    ) -> None:
        """RC4 SA-P4 N2-1a-3b-3b (D-3b3-5, U-6 to U-11): the PD's order
        (``project_ids`` become episodes 1..n; every other stored number is removed), in one transaction with the
        series' condition guard (``episode_order``, recorded against ``project_id``, the project the PD acted from).
        The project is read first: 404 ``not_found`` when missing, 409 ``no_series`` without a series, 409
        ``series_changed`` when its stored series is not ``series_id``; the guard is that stored series'. Then the
        series' projects and its stored order; a listed project outside the series is 422 ``not_in_series``. Every
        read comes before the first write, and an unchanged order is written again (U-11). The authorization policy
        stays the caller's: no owner check here (U-6); the route checks the series' owner (D-3c-6). ``actor`` is
        ``{uid, name}``."""
        from collections.abc import Mapping

        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        from app.core.rc3_ledger import LedgerFactRefused

        if not isinstance(actor, Mapping) or not all(
            isinstance(actor.get(f), str) and actor.get(f) for f in ("uid", "name")
        ):
            raise TypeError("actor must be {uid, name}, resolved from the authenticated principal")
        uid, name = actor["uid"], actor["name"]
        if not _plain_id(series_id) or not _plain_id(project_id):
            raise TypeError("series_id and project_id must be IDs")
        if not isinstance(project_ids, list) or not project_ids:
            raise TypeError("project_ids is a non-empty list of project IDs")
        ids = list(project_ids)
        if not all(_plain_id(p) for p in ids) or len(set(ids)) != len(ids):
            raise TypeError("project_ids lists each project ID once")
        listed = set(ids)

        async def fn(transaction: Any, attempt: LedgerGuardAttempt) -> None:
            reads = _LedgerReads()
            snapshot = await self.db.collection("projects").document(project_id).get(transaction=transaction)
            reads.add(1)
            if not snapshot.exists:
                raise LedgerFactRefused("not_found", "No such project", status=404)
            stored = (snapshot.to_dict() or {}).get("seriesId") or None
            if stored is None:
                raise LedgerFactRefused("no_series", "The project is not in a series", status=409)
            if stored != series_id:  # a malformed stored series never equals a plain ID
                raise LedgerFactRefused("series_changed", "The project is no longer in this series", status=409)
            guard = await self._read_condition_guard(transaction, project_id, stored)
            reads.add(1)
            members = await self._series_projects_in(transaction, stored, reads)
            existing = await self._stored_order_in(transaction, stored, reads)
            # Every read is done; from here on, the membership check and then the writes.
            outside = [p for p in ids if p not in members]
            if outside:
                raise LedgerFactRefused("not_in_series", f"Not in this series: {', '.join(outside)}", status=422,
                                        detail={"projectIds": outside})
            col = self._episodes_col(stored)
            for i, episode in enumerate(ids):
                transaction.set(col.document(episode), {"order": i + 1, "status": "pd", "setBy": name,
                                                        "setByUid": uid, "setAt": SERVER_TIMESTAMP})
            for episode in existing:
                if episode not in listed:
                    transaction.delete(col.document(episode))
            self._write_condition_guard(transaction, guard, attempt, op="episode_order", project_id=project_id,
                                        entry_id=None, actor_uid=uid)

        await self._run_guarded(fn)

    async def _voice_cast_ref(self, project_id: str) -> Any:
        """``series/{s}/rc3VoiceCast`` when the project is in a series, else the project's own."""
        project = await self.get_project(project_id) or {}
        series_id = project.get("seriesId")
        match_checked_series(project_id, series_id)  # Phase 0 P0-4i (SR-30)
        if series_id:
            return self.db.collection("series").document(series_id).collection("rc3VoiceCast")
        return self.db.collection("projects").document(project_id).collection("rc3VoiceCast")

    async def list_cast_voices(self, project_id: str) -> dict[str, str]:
        """Identity -> voice id of every cast entry in the project's scope."""
        ref = await self._voice_cast_ref(project_id)
        out = {}
        async for doc in ref.stream():
            data = doc.to_dict() or {}
            if data.get("identity") and data.get("voiceId"):
                out[data["identity"]] = data["voiceId"]
        return out

    async def claim_cast_voice(self, project_id: str, identity: str, voice_id: str, gender: str | None) -> str:
        """Cast ``identity`` as ``voice_id`` unless it is cast already; return its voice.

        ``create()`` is atomic, so two clips casting the same identity at once agree.
        """
        import hashlib

        from google.api_core.exceptions import AlreadyExists
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        ref = await self._voice_cast_ref(project_id)
        doc = ref.document(hashlib.sha1(identity.encode("utf-8")).hexdigest())
        try:
            await doc.create(
                {"identity": identity, "voiceId": voice_id, "gender": gender, "projectId": project_id,
                 "createdAt": SERVER_TIMESTAMP}
            )
            return voice_id
        except AlreadyExists:
            snapshot = await doc.get()
            return (snapshot.to_dict() or {}).get("voiceId") or voice_id

    # --- Audio V1 (intent rc3-voices-have-no-identity): the Series Voice Bible -------------------

    async def voice_bible_scope(self, project_id: str) -> tuple[Any, str | None]:
        """(collection, series id): ``series/{s}/voiceBible`` in a series, else the project's own."""
        project = await self.get_project(project_id) or {}
        series_id = project.get("seriesId") or None
        match_checked_series(project_id, series_id)  # Phase 0 P0-4i (SR-30)
        if series_id:
            return self.db.collection("series").document(series_id).collection("voiceBible"), series_id
        return self.db.collection("projects").document(project_id).collection("voiceBible"), None

    async def list_voice_profiles(self, project_id: str) -> list[dict]:
        """Every profile in the project's scope, each with its ``docId``."""
        ref, _ = await self.voice_bible_scope(project_id)
        out = []
        async for doc in ref.stream():
            out.append({**(doc.to_dict() or {}), "docId": doc.id})
        return out

    async def create_voice_profile(self, project_id: str, profile: dict) -> dict:
        """Create the profile unless its key exists; return the stored one.

        ``create()`` is atomic, so two clips seeding one character at once agree.
        """
        from google.api_core.exceptions import AlreadyExists
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        from app.core import voice_bible

        ref, _ = await self.voice_bible_scope(project_id)
        doc = ref.document(voice_bible.doc_id(profile["characterKey"]))
        try:
            await doc.create({**profile, "createdAt": SERVER_TIMESTAMP, "updatedAt": SERVER_TIMESTAMP})
            return {**profile, "docId": doc.id}
        except AlreadyExists:
            snapshot = await doc.get()
            return {**(snapshot.to_dict() or {}), "docId": doc.id}

    async def note_voice_profile_use(self, project_id: str, doc_id: str, union: dict[str, list]) -> None:
        """Add the variant ids, names and projects a profile was newly seen with."""
        if not union:
            return
        ref, _ = await self.voice_bible_scope(project_id)
        await ref.document(doc_id).update({k: firestore.ArrayUnion(v) for k, v in union.items()})

    # --- Audio V3 (intent rc3-names-and-languages-drift): the pronunciation lexicon --------------

    async def lexicon_ref(self, project_id: str) -> Any:
        """``series/{s}/pronunciation/lexicon`` in a series, else the project's own."""
        project = await self.get_project(project_id) or {}
        series_id = project.get("seriesId") or None
        match_checked_series(project_id, series_id)  # Phase 0 P0-4i (SR-30)
        root = (
            self.db.collection("series").document(series_id)
            if series_id
            else self.db.collection("projects").document(project_id)
        )
        return root.collection("pronunciation").document("lexicon")

    async def get_lexicon(self, project_id: str) -> dict | None:
        snapshot = await (await self.lexicon_ref(project_id)).get()
        return snapshot.to_dict() if snapshot.exists else None

    async def change_lexicon(self, project_id: str, change: Any) -> dict:
        """Apply ``change(lexicon or None) -> lexicon`` in a transaction (creating it); return it."""
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        doc_ref = await self.lexicon_ref(project_id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> dict:
            snapshot = await doc_ref.get(transaction=transaction)
            new = change(snapshot.to_dict() if snapshot.exists else None)
            transaction.set(doc_ref, {**new, "changedAt": SERVER_TIMESTAMP})
            return new

        return await _txn(transaction)

    async def change_voice_profile(self, project_id: str, doc_id: str, change: Any) -> dict:
        """Apply ``change(profile) -> profile`` in a transaction; return the new profile.

        ``change`` is pure (``app.core.voice_bible``) and may raise ``voice_bible.Refused``.
        """
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        from app.core import voice_bible

        ref, _ = await self.voice_bible_scope(project_id)
        doc_ref = ref.document(doc_id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> dict:
            snapshot = await doc_ref.get(transaction=transaction)
            if not snapshot.exists:
                raise voice_bible.Refused("not_found", "No such voice profile")
            new = change(snapshot.to_dict() or {})
            stored = {k: v for k, v in new.items() if k != "docId"}
            transaction.set(doc_ref, {**stored, "updatedAt": SERVER_TIMESTAMP})
            return {**stored, "docId": doc_id}

        return await _txn(transaction)
    async def get_rc3_voice_picks(self, project_id: str) -> dict[str, str]:
        """The PD's RC3 voice picks, variant ID -> voice ID (#1033), from
        ``propDesigner/settings.rc3Voices``. Absent or malformed = ``{}``. Read only."""
        snapshot = await (
            self.db.collection("projects")
            .document(project_id)
            .collection("propDesigner")
            .document("settings")
            .get()
        )
        raw = (snapshot.to_dict() or {}).get("rc3Voices") if snapshot.exists else None
        if not isinstance(raw, dict):
            return {}
        return {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, str) and v}

    async def list_character_props(self, project_id: str) -> list[dict]:
        """Character props (``category == "character"``), each with its doc ``id``. Read only."""
        ref = (
            self.db.collection("projects")
            .document(project_id)
            .collection("propDesigner")
            .document("settings")
            .collection("props")
            .where("category", "==", "character")
        )
        return [{**(doc.to_dict() or {}), "id": doc.id} async for doc in ref.stream()]

    async def list_object_props(self, project_id: str) -> list[dict]:
        """Object props (``category == "object"``, item sheets, #999), each with its doc ``id``.
        Read only."""
        ref = (
            self.db.collection("projects")
            .document(project_id)
            .collection("propDesigner")
            .document("settings")
            .collection("props")
            .where("category", "==", "object")
        )
        return [{**(doc.to_dict() or {}), "id": doc.id} async for doc in ref.stream()]

    async def list_backgrounds(self, project_id: str) -> list[dict]:
        """BgSheet backgrounds, each with its doc ``id``. Read only."""
        ref = (
            self.db.collection("projects")
            .document(project_id)
            .collection("bgSheet")
            .document("settings")
            .collection("backgrounds")
        )
        return [{**(doc.to_dict() or {}), "id": doc.id} async for doc in ref.stream()]

    def _background(self, project_id: str, background_id: str):
        return (
            self.db.collection("projects")
            .document(project_id)
            .collection("bgSheet")
            .document("settings")
            .collection("backgrounds")
            .document(background_id)
        )

    async def get_background(self, project_id: str, background_id: str) -> dict | None:
        """One BgSheet background with its doc ``id``, or None."""
        snapshot = await self._background(project_id, background_id).get()
        return {**(snapshot.to_dict() or {}), "id": background_id} if snapshot.exists else None

    async def set_planned_links(self, project_id: str, background_id: str, links: list[str]) -> bool:
        """The place plan (G6): the places this one opens onto, worked out from the script. Never over a person's own
        list: ``connectedToPlan`` keeps what was written here, and a list that differs from it is theirs, also an empty
        one. Returns whether it was written."""
        ref = self._background(project_id, background_id)

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> bool:
            snapshot = await ref.get(transaction=transaction)
            doc = (snapshot.to_dict() or {}) if snapshot.exists else None
            if doc is None or not rc3_place_plan.links_are_ours(doc) or doc.get("connectedTo") == links:
                return False
            transaction.update(ref, {"connectedTo": links, "connectedToPlan": links})
            return True

        return await _txn(self.db.transaction())

    async def set_planned_picture(self, project_id: str, background_id: str, image: str, words: str, drawn_at: int,
                                  model: str | None = None) -> bool:
        """The place plan: its picture becomes the place's own main picture, the one it replaces goes to the history
        (``rc3_place_plan.as_sheet``). Returns whether it was written."""
        ref = self._background(project_id, background_id)

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> bool:
            snapshot = await ref.get(transaction=transaction)
            if not snapshot.exists:
                return False
            transaction.update(ref, rc3_place_plan.as_sheet(snapshot.to_dict() or {}, image, words, drawn_at, model))
            return True

        return await _txn(self.db.transaction())

    async def repin_planned_picture(self, project_id: str, background: dict, place: str, digest: str) -> list[str]:
        """The place plan: every direction that was told exactly this list of ``place`` goes on with the place's new
        picture (``rc3_direction.repinned``), each in its own transaction. Returns the directions changed."""
        from app.core import rc3_direction

        at, changed = datetime.now(timezone.utc).isoformat(), []
        runs = self.db.collection("projects").document(project_id).collection("rc3Runs")
        for run_id in [doc.id async for doc in runs.select([]).stream()]:
            for direction in await self.list_directions(project_id, run_id):
                decide = functools.partial(rc3_direction.repinned, background=background, place=place, digest=digest, at=at)
                if decide(direction) and await self.transact_direction(project_id, run_id, direction["id"], decide):
                    changed.append(direction["id"])
        return changed

    async def change_background_angles(self, project_id: str, background_id: str, change) -> dict | None:
        """Intent rc3-one-background-for-every-zone: rewrite a background's ``angles`` in one
        transaction, so a view written while the PD redraws the medium angle loses neither.
        ``change(doc) -> angles``; returns the doc as written, or None when it is gone."""
        doc_ref = self._background(project_id, background_id)
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _txn(transaction: firestore.AsyncTransaction) -> dict | None:
            snapshot = await doc_ref.get(transaction=transaction)
            if not snapshot.exists:
                return None
            data = {**(snapshot.to_dict() or {}), "id": background_id}
            angles = change(data)
            transaction.update(doc_ref, {"angles": angles})
            return {**data, "angles": angles}

        return await _txn(transaction)


_rc3_run_service: Rc3RunService | None = None


def get_rc3_run_service() -> Rc3RunService:
    """Get or create Rc3RunService instance."""
    global _rc3_run_service
    if _rc3_run_service is None:
        _rc3_run_service = Rc3RunService()
    return _rc3_run_service


def get_id_converter_service() -> IdConverterService:
    """Get or create IdConverterService instance."""
    global _id_converter_service
    if _id_converter_service is None:
        _id_converter_service = IdConverterService()
    return _id_converter_service


def get_story_splits_service() -> StorySplitsService:
    """Get or create StorySplitsService instance."""
    global _story_splits_service
    if _story_splits_service is None:
        _story_splits_service = StorySplitsService()
    return _story_splits_service


def get_episode_series_service() -> EpisodeSeriesService:
    """Get or create EpisodeSeriesService instance."""
    global _episode_series_service
    if _episode_series_service is None:
        _episode_series_service = EpisodeSeriesService()
    return _episode_series_service


def get_series_video_guide_service() -> SeriesVideoGuideService:
    """Get or create SeriesVideoGuideService instance."""
    global _series_video_guide_service
    if _series_video_guide_service is None:
        _series_video_guide_service = SeriesVideoGuideService()
    return _series_video_guide_service


def get_storyboard_service() -> StoryboardService:
    """Get or create StoryboardService instance."""
    global _storyboard_service
    if _storyboard_service is None:
        _storyboard_service = StoryboardService()
    return _storyboard_service


def get_i2v_script_service() -> I2VScriptService:
    """Get or create I2VScriptService instance."""
    global _i2v_script_service
    if _i2v_script_service is None:
        _i2v_script_service = I2VScriptService()
    return _i2v_script_service


# Backwards compatible aliases (use getter functions for lazy init)
job_queue_service = None  # Use get_job_queue_service() instead
video_clip_service = None  # Use get_video_clip_service() instead
image_frame_service = None  # Use get_image_frame_service() instead
