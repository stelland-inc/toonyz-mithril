"""Storyboard generation task handler."""

import copy
import functools
import json
import logging
import re
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.models.job import ProductionTemplate, TemplateSlot

import anyio


from app.config import get_settings
from app.core.clip_duration import snap_to_grid
from app.core.clip_provenance import (
    attach_generation_provenance,
    build_generation_provenance,
)
from app.core.direction_grammar import get_pattern
from app.core.original_dialogue import annotate_glossary_id_leaks
from app.core.llm_stage_selection import (
    resolve_max_output_tokens,
    resolve_stage_llm,
    stage_effort,
    with_effort,
)
from app.core.errors import (
    ErrorCode,
    VideoJobError,
    classify_exception,
)
from app.core.state_machine import JobStateMachine
from app.core.qa_reroll import select_reroll_targets
from app.core.storyboard_qa import build_storyboard_qa_report, repair_clip_durations
from app.core.validators import validate_storyboard_output
from app.core.character_ref_format import char_ref_meta
from app.core.location_binding import (
    BoundPlace,
    KnownPlaces,
    assign_local_new_numbers,
    bind_clip_numbers,
    find_new_place_values,
    first_new_number,
    known_places,
    number_places_locally,
    previous_part_numbers,
)
from app.models.job import CharacterRefFormat, JobDocument, JobStatus
from app.prompts.scene_redirection import detect_hard_categories
from app.prompts.series_video_guide import build_storyboard_series_guide_block
from app.prompts.storyboard import (
    ACTIVE_STORYBOARD_FREE_FORM_PROMPT,
    ACTIVE_STORYBOARD_FREE_FORM_LOCATION_BOUND_PROMPT,
    build_bound_locations_block,
    build_detected_locations_block,
    ACTIVE_STORYBOARD_TRAILER_PROMPT,
    ACTIVE_STORYBOARD_SLOT_PROMPT,
    format_character_appearances_block,
)
from app.prompts.storyboard_clip_spec import (
    build_clip_spec_block,
    build_translation_mode_instructions,
)
from app.prompts.storyboard_derive import (
    ACTIVE_STORYBOARD_DERIVE_PROMPT,
    CLIP_DERIVE_SCHEMA,
    build_derive_prompt,
)
from app.services.examples import query_storyboard_examples
from app.services.firestore import (
    LocationRegistryService,
    get_job_queue_service,
    get_location_registry_service,
)
from app.services.prompt_provenance import record_prompt_call
from app.workers.handlers.original_dialogue import (
    load_original_dialogue_lines,
    load_original_text,
    recover_original_lines,
)
from app.workers.handlers.series_video_guide import load_series_video_guide
from app.providers.llm import Usage, get_llm_provider
from app.services.gemini import _is_transient_gemini_error
from app.observability import bind_job_context

logger = logging.getLogger(__name__)
settings = get_settings()

# Targeted-reroll opt-in for Gate 5 QA rules (#664). MEASURE-FIRST: stays empty
# until >=1 week of observe-only data shows a rule fires often enough to justify
# the reroll cost. Add a rule's `item` name (e.g. "exact_clip_count") here — and
# supply the per-clip reroll callbacks to run_targeted_reroll — to enable it.
REROLL_RULES: frozenset[str] = frozenset()

TEMPORARY_STORYBOARD_PROVIDER_ERROR = (
    "Storyboard generation is temporarily unavailable from the AI provider. "
    "Please try again in a moment."
)

IMAGE_PROMPT_SUFFIX = "No vfx or visual effects, no dust particles"
PIXAI_PROMPT_SUFFIX = "Maintain the original eyes and hair color. Do not change cultural nuance, don't render random Japanese elements that didn't exist"
VIDEO_PROMPT_SUFFIX = "Don't generate random Japanese element"
SEEDANCE_VIDEO_PROMPT_SUFFIX = (
    "Camera fixed, locked-off. Soft natural window light. "
    "Style high-quality anime film tone. "
    "Avoid jitter, avoid temporal flicker, avoid bent limbs, avoid identity drift, "
    "don't generate random Japanese elements."
)

BATCH_SIZE = 50  # Max panels per Gemini call; above this, batch automatically

# Keywords that identify a scene as a dynamic spatial/state transformation that AI cannot
# render in a single continuous shot — requires a forced before/after 2-clip split (#298).
_TRANSFORMATION_KEYWORDS: frozenset[str] = frozenset([
    "transform", "morph", "teleport", "metamorphos", "scale change",
    "environment shift", "state change", "sudden shift", "instant change",
    "before and after", "변신", "텔레포트", "순간이동", "변형", "환경 전환",
])

# #938: clip fields TTS voices; checked for leftover glossary IDs.
_TTS_TEXT_FIELDS = ("dialogue", "dialogueEn", "narration", "narrationEn")

STORYBOARD_RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "scenes": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "sceneTitle": {"type": "STRING"},
                    "clips": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "story": {"type": "STRING"},
                                "attentionDevice": {"type": "STRING"},
                                "attentionAction": {"type": "STRING"},
                                "attentionExpression": {"type": "STRING"},
                                "attentionMood": {"type": "STRING"},
                                "imagePromptA": {"type": "STRING"},
                                "imagePromptB": {"type": "STRING"},
                                "imagePromptC": {"type": "STRING"},
                                "imagePromptD": {"type": "STRING"},
                                "imagePrompt": {"type": "STRING"},
                                "emotionIntensity": {"type": "INTEGER"},
                                "dialogue": {"type": "STRING"},
                                "dialogueEn": {"type": "STRING"},
                                # #938: glossary ID of who speaks `dialogue`.
                                "speaker": {"type": "STRING"},
                                "narration": {"type": "STRING"},
                                "narrationEn": {"type": "STRING"},
                                "sfx": {"type": "STRING"},
                                "sfxEn": {"type": "STRING"},
                                "bgm": {"type": "STRING"},
                                "bgmEn": {"type": "STRING"},
                                "length": {"type": "STRING"},
                                "accumulatedTime": {"type": "STRING"},
                                "backgroundPrompt": {"type": "STRING"},
                                "backgroundId": {"type": "STRING"},
                                "backgroundIdA": {"type": "STRING"},
                                "backgroundIdB": {"type": "STRING"},
                                "backgroundIdC": {"type": "STRING"},
                                "backgroundIdD": {"type": "STRING"},
                                "trailerScriptKo": {"type": "STRING"},
                                "trailerScriptEn": {"type": "STRING"},
                                "patternBeat": {"type": "STRING"},
                                "patternBeatIndex": {"type": "INTEGER"},
                            },
                            "required": [
                                "story", "attentionDevice", "attentionAction", "attentionExpression", "attentionMood",
                                "imagePromptA", "imagePromptB", "imagePromptC", "imagePromptD",
                                "imagePrompt", "emotionIntensity",
                                "dialogue", "dialogueEn", "narration", "narrationEn",
                                "sfx", "sfxEn", "bgm", "bgmEn",
                                "length", "accumulatedTime", "backgroundPrompt", "backgroundId",
                                "backgroundIdA", "backgroundIdB", "backgroundIdC", "backgroundIdD",
                                "trailerScriptKo", "trailerScriptEn",
                            ],
                        },
                    },
                },
                "required": ["sceneTitle", "clips"],
            },
        },
        "voicePrompts": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "promptKo": {"type": "STRING"},
                    "promptEn": {"type": "STRING"},
                },
                "required": ["promptKo", "promptEn"],
            },
        },
        "characterIdSummary": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "characterId": {"type": "STRING"},
                    "description": {"type": "STRING"},
                },
                "required": ["characterId", "description"],
            },
        },
        "genre": {"type": "STRING"},
        "adaptation_log": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "id": {"type": "STRING"},
                    "original": {"type": "STRING"},
                    "action": {"type": "STRING"},
                    "reason": {"type": "STRING"},
                    "output_cuts": {"type": "ARRAY", "items": {"type": "STRING"}},
                },
                "required": ["id", "original", "action", "reason", "output_cuts"],
                "propertyOrdering": ["id", "original", "action", "reason", "output_cuts"],
            },
        },
    },
    "required": ["scenes", "voicePrompts", "characterIdSummary", "genre", "adaptation_log"],
    "propertyOrdering": ["scenes", "voicePrompts", "characterIdSummary", "genre", "adaptation_log"],
}

_DERIVED_CLIP_FIELDS = (
    "imagePromptA", "imagePromptB", "imagePromptC", "imagePromptD",
    "backgroundIdA", "backgroundIdB", "backgroundIdC", "backgroundIdD",
)


def _strip_derived_fields(schema: dict) -> dict:
    """Deep-copy a storyboard response schema with imagePromptA-D / backgroundIdA-D
    removed from the clip item properties + required list (two-stage split, #613)."""
    stripped = copy.deepcopy(schema)
    clip_items = stripped["properties"]["scenes"]["items"]["properties"]["clips"]["items"]
    for field in _DERIVED_CLIP_FIELDS:
        clip_items["properties"].pop(field, None)
    clip_items["required"] = [f for f in clip_items["required"] if f not in _DERIVED_CLIP_FIELDS]
    return stripped


# Stage-1 (creative) schema for the two-stage split: same as STORYBOARD_RESPONSE_SCHEMA
# minus the four derived cut-type fields, which Stage 2 (storyboard_derive.py) fills in.
# Legacy single-call path keeps using STORYBOARD_RESPONSE_SCHEMA unchanged.
STORYBOARD_CREATIVE_SCHEMA = _strip_derived_fields(STORYBOARD_RESPONSE_SCHEMA)

# Schema for a single slot/clip in template-driven generation
SLOT_CLIP_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "sceneTitle": {"type": "STRING"},
        "story": {"type": "STRING"},
        "attentionDevice": {"type": "STRING"},
        "attentionAction": {"type": "STRING"},
        "attentionExpression": {"type": "STRING"},
        "attentionMood": {"type": "STRING"},
        "imagePromptA": {"type": "STRING"},
        "imagePromptB": {"type": "STRING"},
        "imagePromptC": {"type": "STRING"},
        "imagePromptD": {"type": "STRING"},
        "imagePrompt": {"type": "STRING"},
        "emotionIntensity": {"type": "INTEGER"},
        "dialogue": {"type": "STRING"},
        "dialogueEn": {"type": "STRING"},
        # #938: glossary ID of who speaks `dialogue`.
        "speaker": {"type": "STRING"},
        "narration": {"type": "STRING"},
        "narrationEn": {"type": "STRING"},
        "sfx": {"type": "STRING"},
        "sfxEn": {"type": "STRING"},
        "bgm": {"type": "STRING"},
        "bgmEn": {"type": "STRING"},
        "length": {"type": "STRING"},
        "accumulatedTime": {"type": "STRING"},
        "backgroundPrompt": {"type": "STRING"},
        "backgroundId": {"type": "STRING"},
        "backgroundIdA": {"type": "STRING"},
        "backgroundIdB": {"type": "STRING"},
        "backgroundIdC": {"type": "STRING"},
        "backgroundIdD": {"type": "STRING"},
        "trailerScriptKo": {"type": "STRING"},
        "trailerScriptEn": {"type": "STRING"},
        "characterIdSummary": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "characterId": {"type": "STRING"},
                    "description": {"type": "STRING"},
                },
                "required": ["characterId", "description"],
            },
        },
    },
    "required": [
        "sceneTitle", "story",
        "attentionDevice", "attentionAction", "attentionExpression", "attentionMood",
        "imagePromptA", "imagePromptB", "imagePromptC", "imagePromptD",
        "imagePrompt", "emotionIntensity",
        "dialogue", "dialogueEn", "narration", "narrationEn",
        "sfx", "sfxEn", "bgm", "bgmEn",
        "length", "accumulatedTime", "backgroundPrompt", "backgroundId",
        "backgroundIdA", "backgroundIdB", "backgroundIdC", "backgroundIdD",
        "trailerScriptKo", "trailerScriptEn", "characterIdSummary",
    ],
}


def _strip_derived_fields_flat(schema: dict) -> dict:
    """Deep-copy a flat (single-clip) response schema with imagePromptA-D /
    backgroundIdA-D removed from properties + required (two-stage split, #613)."""
    stripped = copy.deepcopy(schema)
    for field in _DERIVED_CLIP_FIELDS:
        stripped["properties"].pop(field, None)
    stripped["required"] = [f for f in stripped["required"] if f not in _DERIVED_CLIP_FIELDS]
    return stripped


# Stage-1 (creative) schema for the template/slot two-stage split: same as
# SLOT_CLIP_SCHEMA minus the four derived cut-type fields. Legacy path keeps
# using SLOT_CLIP_SCHEMA unchanged.
SLOT_CLIP_CREATIVE_SCHEMA = _strip_derived_fields_flat(SLOT_CLIP_SCHEMA)


class CancellationRequested(Exception):
    """Raised when job cancellation is detected."""
    pass


_char_ref_meta = char_ref_meta  # #978: shared with Direction Analysis


async def check_cancellation(job_id: str) -> None:
    """
    Check if cancellation has been requested for a job.

    Args:
        job_id: The job ID to check

    Raises:
        CancellationRequested: If cancellation was requested
    """
    job_queue_service = get_job_queue_service()
    job = await job_queue_service.get_job(job_id)
    if job and job.cancellation_requested:
        logger.info(f"Cancellation detected for storyboard job {job_id}")
        raise CancellationRequested(f"Job {job_id} was cancelled by user")


def _get_api_key(job: JobDocument, custom_api_key: str | None = None) -> str:
    """Get API key for Gemini.

    Priority:
    1. Custom API key passed through task queue
    2. Fallback to environment variable settings
    """
    if custom_api_key:
        return custom_api_key

    if not settings.gemini_api_key:
        raise VideoJobError.invalid_request("No Gemini API key configured")
    return settings.gemini_api_key


def _build_cinematic_palette_block(job: JobDocument) -> str:
    """Build a cinematic style palette from adapted_scenes for trailer prompts."""
    adapted_scenes = getattr(job, "adapted_scenes", None)
    if not adapted_scenes:
        return ""

    entries = []
    for scene in adapted_scenes:
        mood = (scene.get("directionStyleMood") or "").strip()
        approach = (scene.get("cinematicApproach") or "").strip()
        if mood or approach:
            entries.append(f"- {mood} | {approach}" if (mood and approach) else f"- {mood or approach}")

    if not entries:
        return ""

    lines = ["**[이 작품의 연출 스타일 팔레트 — image/video prompt 작성 시 이 스타일을 참고하세요]**"]
    lines.extend(entries)
    return "\n    ".join(lines) + "\n\n    "


def _build_adapted_scenes_block(job: JobDocument) -> str:
    """Build a mandatory scene-structure block from adapted_scenes. The AI must follow this exactly."""
    adapted_scenes = getattr(job, "adapted_scenes", None)
    if not adapted_scenes:
        return ""

    total_clips = sum(s.get("estimatedClipCount", 0) for s in adapted_scenes)
    lines = [
        "**[CRITICAL: 스토리 각색 결과 — 반드시 이 구조를 그대로 따르십시오]**",
        f"총 씬 수: **{len(adapted_scenes)}개** (이 숫자에서 벗어나는 것은 절대 금지)",
        f"총 클립 수: **{total_clips}개** (각 씬의 클립 수를 합산한 값)",
        "아래 각 씬의 sceneTitle, 클립 수, 연출 방향을 반드시 그대로 사용하십시오. AI가 씬을 임의로 추가·삭제·병합하는 것은 금지입니다.",
        "",
    ]
    for i, scene in enumerate(adapted_scenes, 1):
        clip_count = scene.get("estimatedClipCount", 0)
        lines.append(
            f"씬 {i}: {scene.get('sceneTitle', '')} "
            f"[{scene.get('hookType', '')}] "
            f"→ **정확히 {clip_count}개 클립** — "
            f"{scene.get('narrativeBeat', '')}"
        )
        if scene.get("charactersFeatured"):
            lines.append(f"  등장 캐릭터: {', '.join(scene['charactersFeatured'])}")
        if scene.get("keyDialogue"):
            lines.append(f"  핵심 대사: {scene['keyDialogue']}")
        if _is_transformation_scene(scene):
            lines.append(
                "  ⚠️ **TRANSFORMATION SCENE** (#298): 이 씬은 AI가 단일 연속 샷으로 "
                "렌더링할 수 없는 동적 변환(변신/텔레포트/환경 전환 등)을 묘사합니다. "
                "반드시 **정확히 2개의 클립**으로 분할하십시오: "
                "클립 1 = 변환 전 상태(before-state), 클립 2 = 변환 후 상태(after-state). "
                "이 2-클립 규칙은 위의 estimatedClipCount를 재정의합니다."
            )
        if scene.get("directionArchetype"):
            lines.append(f"  연출 아키타입: {scene['directionArchetype']}")
        if scene.get("directionStyleMood"):
            lines.append(f"  스타일/무드: {scene['directionStyleMood']}")
        if scene.get("directingIntent"):
            lines.append(f"  연출 의도: {scene['directingIntent']}")
        if scene.get("emotion"):
            lines.append(f"  감정 흐름: {scene['emotion']}")
        if scene.get("cinematicApproach"):
            approach = scene['cinematicApproach']
            style = scene.get('directionStyleMood', '')
            lines.append(f"  연출 방식: {approach}")
            lines.append(
                f"  → 이 씬의 모든 video 프롬프트 공통 스타일 기준 (soraVideoPrompt / videoPrompt / videoPromptA~D): "
                f"\"Style & Mood: {style} | {approach}\""
            )
            lines.append(
                f"  ※ videoPromptA~D는 카메라 지시어(slow push-in / tracking shot / fixed / slow pull-out)는 유지하되, "
                f"조명·질감·물리적 액션 묘사는 위 스타일 기준을 따르세요."
            )
    lines.append("")
    lines.append("**위 구조를 벗어난 출력은 허용되지 않습니다. 씬 수·클립 수·제목은 반드시 위와 일치해야 합니다.**")
    lines.append("")
    return "\n    ".join(lines) + "\n\n    "


def _has_v2_clips(adapted_scenes: list[dict]) -> bool:
    """Return True if any scene in adapted_scenes contains a non-empty 'clips' list (V2 format)."""
    return any(bool(scene.get("clips")) for scene in adapted_scenes)


def _append_suffix(prompt: str) -> str:
    """Append the image prompt suffix if not already present."""
    if not prompt:
        return prompt
    trimmed = prompt.strip()
    suffix_lower = IMAGE_PROMPT_SUFFIX.lower()
    prompt_lower = trimmed.lower()

    # Check if suffix is already included (with or without period)
    if prompt_lower.endswith(suffix_lower) or prompt_lower.endswith(suffix_lower + '.'):
        return trimmed

    # Connect naturally based on punctuation
    connector = " " if (trimmed.endswith('.') or trimmed.endswith(',')) else ", "
    return f"{trimmed}{connector}{IMAGE_PROMPT_SUFFIX}"


def _sanitize_storyboard_error_message(exc: Exception) -> str:
    """Collapse raw provider/HTML failures into a short user-facing message."""
    message = str(exc).strip()
    if not message:
        return "Storyboard generation failed due to an unexpected error."

    if _is_transient_gemini_error(message) or "<!doctype html" in message.lower():
        return TEMPORARY_STORYBOARD_PROVIDER_ERROR

    if "empty response from gemini api" in message.lower():
        return (
            "Storyboard generation returned an empty response from the AI provider. "
            "Please try again."
        )

    return message


def _normalize_attention_fields(clip: dict) -> None:
    """Normalize attention fields from alternate key styles into canonical keys."""
    alias_map = {
        "attentionDevice": ["attentionDeviceA", "attention_device", "attention_device_a"],
        "attentionAction": ["attentionActionB", "attention_action", "attention_action_b"],
        "attentionExpression": ["attentionExpressionC", "attention_expression", "attention_expression_c"],
        "attentionMood": ["attentionMoodD", "attention_mood", "attention_mood_d"],
    }

    for canonical, aliases in alias_map.items():
        current = str(clip.get(canonical, "")).strip()
        if current:
            continue
        for alias in aliases:
            value = str(clip.get(alias, "")).strip()
            if value:
                clip[canonical] = value
                break


def _first_sentence(text: str) -> str:
    """Return the first sentence of a prompt (up to the first period), lowercased and stripped."""
    return text.split(".")[0].strip().lower()


def _background_location_key(background_id: str) -> str:
    """Return the location portion of a background ID like '3-7' -> '3'."""
    bg_id = background_id.strip()
    if not bg_id:
        return ""
    return bg_id.split("-", 1)[0]


def _split_background_id(background_id: str) -> tuple[str, str] | None:
    """
    Split a backgroundId into (location_key, angle).

    Handles both the numeric scheme ('1-3' -> ('1', '3')) and the semantic
    scheme where the model reuses an ID-Converter location code as the location
    ('L_HANGYEOUL_NEWLYWED_HOME-3' -> ('L_HANGYEOUL_NEWLYWED_HOME', '3')).
    Everything before the trailing '-<digits>' is the location key. A value with
    no trailing angle defaults to angle '1' (Front View). Returns None if empty.
    """
    bg_id = (background_id or "").strip()
    if not bg_id:
        return None
    m = re.match(r"^(.+)-(\d+)$", bg_id)
    if m:
        return m.group(1), m.group(2)
    return bg_id, "1"


def _collect_background_location_keys(
    result: dict, detected_locations: list[dict] | None
) -> list[str]:
    """Distinct raw location keys referenced by a storyboard result, in first-appearance
    order (detected_locations first, then whatever clips actually use). Pure — feeds the
    registry allocator before any Firestore call happens."""
    id_fields = ("backgroundId", "backgroundIdA", "backgroundIdB", "backgroundIdC", "backgroundIdD")
    seen: set[str] = set()
    keys: list[str] = []

    for loc in (detected_locations or []):
        key = str(loc.get("id", "")).strip()
        if key and key not in seen:
            seen.add(key)
            keys.append(key)

    for scene in result.get("scenes", []):
        for clip in scene.get("clips", []):
            for field in id_fields:
                parsed = _split_background_id(clip.get(field, ""))
                if parsed is None:
                    continue
                location_key = parsed[0]
                if location_key not in seen:
                    seen.add(location_key)
                    keys.append(location_key)

    return keys


def _normalize_background_ids(
    result: dict,
    detected_locations: list[dict] | None,
    seed_map: dict[str, int] | None = None,
) -> tuple[int, dict[str, int]]:
    """
    Rewrite every backgroundId (and backgroundIdA/B/C/D) location key to a
    sequential integer, preserving the '{location}-{angle}' shape.

    The storyboard prompt lets the model reuse ID-Converter location codes
    directly as the backgroundId location, producing ids like
    'L_HANGYEOUL_NEWLYWED_HOME-3'. That slug is a good *consistency* key (the
    same physical place always maps to the same code, so a background sheet is
    reused rather than redrawn) but the frontend and the rest of the pipeline
    expect a numeric location scheme ('1-3'). This maps each distinct location
    key to a number, keeping that consistency intact.

    `seed_map` is the series-scoped registry's already-allocated raw-key -> number
    mapping (#769), built by the caller via `LocationRegistryService.allocate()` over
    `_collect_background_location_keys()`. This function stays pure — no Firestore
    access. Keys absent from seed_map fall back to local first-appearance numbering,
    which is the whole story for a job with no series (the registry returns an empty
    map) and for already-numeric keys (the registry never claims those, so a numeric
    id keeps its own number instead of being renumbered).

    Returns (rewritten_field_count, location_to_number).
    """
    id_fields = ("backgroundId", "backgroundIdA", "backgroundIdB", "backgroundIdC", "backgroundIdD")

    location_to_number: dict[str, int] = dict(seed_map or {})
    used_numbers: set[int] = set(location_to_number.values())

    def claim(location_key: str) -> int:
        if location_key in location_to_number:
            return location_to_number[location_key]
        # A purely-numeric key keeps its own value when that number is free
        # (covers projects generated without a detected-locations list).
        if location_key.isdigit() and int(location_key) not in used_numbers:
            num = int(location_key)
        else:
            num = 1
            while num in used_numbers:
                num += 1
        location_to_number[location_key] = num
        used_numbers.add(num)
        return num

    # detected_locations still seeds, but only for keys absent from seed_map.
    for loc in (detected_locations or []):
        key = str(loc.get("id", "")).strip()
        if key:
            claim(key)

    rewritten = 0
    for scene in result.get("scenes", []):
        for clip in scene.get("clips", []):
            for field in id_fields:
                parsed = _split_background_id(clip.get(field, ""))
                if parsed is None:
                    continue
                location_key, angle = parsed
                new_id = f"{claim(location_key)}-{angle}"
                if clip.get(field) != new_id:
                    clip[field] = new_id
                    rewritten += 1
    return rewritten, location_to_number


def _apply_cross_part_background_consistency(result: dict, prev_part_context: dict | None) -> int:
    """
    Overwrite backgroundPrompt for any clip whose backgroundId exists in the previous
    part's registry, ensuring prompt text is identical across parts for the same location.
    Returns the number of clips patched.
    """
    if not prev_part_context:
        return 0
    registry: dict[str, str] = prev_part_context.get("background_registry", {})
    if not registry:
        return 0

    patched = 0
    for scene in result.get("scenes", []):
        for clip in scene.get("clips", []):
            bg_id = (clip.get("backgroundId") or "").strip()
            if not bg_id:
                continue

            location_key = _background_location_key(bg_id)
            prompt = registry.get(bg_id) or registry.get(location_key)
            if prompt:
                clip["backgroundPrompt"] = prompt
                patched += 1
    return patched


NEW_PLACE_KEY_PREFIX = LocationRegistryService.NEW_PLACE_PREFIX

_SPLIT_KEY_RE = re.compile(rf"{re.escape(NEW_PLACE_KEY_PREFIX)}_SPLIT(\d+)")


def _offset_split_keys(result: dict, offset: int) -> int:
    """Shift every ``__NEW_SPLIT<n>`` key in a batch result by ``offset``; return the batch's split count.

    Each batch numbers its splits from 1, so merged batches would otherwise share
    ``__NEW_SPLIT1`` for different rooms.
    """
    id_fields = ("backgroundId", "backgroundIdA", "backgroundIdB", "backgroundIdC", "backgroundIdD")
    seen: set[int] = set()
    for scene in result.get("scenes", []):
        for clip in scene.get("clips", []):
            for name in id_fields:
                value = clip.get(name)
                if not isinstance(value, str):
                    continue
                found = [int(m.group(1)) for m in _SPLIT_KEY_RE.finditer(value)]
                if not found:
                    continue
                seen.update(found)
                if offset:
                    clip[name] = _SPLIT_KEY_RE.sub(
                        lambda m: f"{NEW_PLACE_KEY_PREFIX}_SPLIT{int(m.group(1)) + offset}", value
                    )
    return len(seen)


@dataclass(frozen=True)
class _LocationBinding:
    """Glossary places numbered before the storyboard model runs (#985)."""

    places: list[BoundPlace]
    known: KnownPlaces
    first_new: int


async def _prepare_location_binding(job: JobDocument) -> "_LocationBinding | None":
    """Number the glossary places before the model runs; ``None`` leaves the job on today's path.

    A series job takes registry numbers for the glossary ids (slug keys, as `allocate` always
    did) and reserves a number for any id the registry does not key (a numeric id). A job
    without a series numbers 1..N in glossary order. Trailer jobs and jobs without a glossary
    are not bound (NFR4).
    """
    if not settings.storyboard_location_binding_enabled:
        return None
    if job.is_trailer_mode and job.selected_trailer_script:
        return None
    rows = [r for r in (job.detected_locations or []) if str(r.get("id", "")).strip()]
    if not rows:
        return None

    places = number_places_locally(rows)
    if job.series_id:
        registry = get_location_registry_service()
        numbers = await registry.allocate(job.series_id, [p.glossary_id for p in places])
        unkeyed = [p.glossary_id for p in places if p.glossary_id not in numbers]
        if unkeyed:
            numbers.update(zip(unkeyed, await registry.reserve(job.series_id, len(unkeyed))))
        places = [replace(p, number=numbers[p.glossary_id]) for p in places]

    known = known_places(places, previous_part_numbers(job.prev_part_context))
    return _LocationBinding(places=places, known=known, first_new=first_new_number(known))


async def _bind_result_locations(job: JobDocument, result: dict, binding: _LocationBinding) -> dict:
    """Rewrite the result's backgroundIds onto glossary, previous-part and new numbers; return stats.

    Any place that is not known gets a number nobody else has: reserved from the registry for a
    series job, the next number above every known one otherwise (FR3, FR4).
    """
    values = find_new_place_values(result, binding.known)
    reserved = await get_location_registry_service().reserve(job.series_id, len(values)) if values else []
    new_numbers = dict(zip(values, reserved)) if reserved else assign_local_new_numbers(values, binding.known)
    _, stats = bind_clip_numbers(result, binding.known, new_numbers)
    return {**stats.as_dict(), "series": bool(job.series_id)}


def _free_form_prompt_version(binding: "_LocationBinding | None") -> str:
    template = ACTIVE_STORYBOARD_FREE_FORM_LOCATION_BOUND_PROMPT if binding else ACTIVE_STORYBOARD_FREE_FORM_PROMPT
    return template.version


async def _allocate_location_numbers(series_id: str | None, location_keys: list[str]) -> dict[str, int]:
    """Registry numbers for the location keys of one job (#769), plus reserved numbers
    for ``__NEW`` keys (#985).

    ``__NEW`` keys (conflict splits) are places with no stable identity, so they never
    enter the registry's ``slugs``; they take fresh numbers from ``nextNumber``. A job
    without a series gets nothing back for them and `_normalize_background_ids` numbers
    them locally, as it does for every key it is not seeded with.
    """
    registry = get_location_registry_service()
    seed_map = await registry.allocate(series_id, location_keys)
    new_keys = [k for k in dict.fromkeys(location_keys) if k.startswith(NEW_PLACE_KEY_PREFIX)]
    if new_keys:
        reserved = await registry.reserve(series_id, len(new_keys))
        seed_map.update(zip(new_keys, reserved))
    return seed_map


def _fix_background_id_conflicts(result: dict) -> int:
    """
    Detect clips where the same backgroundId maps to a different physical location
    and split the conflicting clip onto its own location key.

    Two prompts are considered the same location if their first sentences match,
    so atmosphere/vibe variations on the same space are not flagged as conflicts.

    The split location is minted as a ``__NEW_SPLIT<n>`` key (#985), not a number and
    not a slug. A job-local number would hand out a value the registry already owns
    for a different room in another episode (#769 B1-b). A slug derived from the
    conflicting id (``L_CAFE__SPLIT1``) entered the registry's ``slugs``, so the same
    key in another project, a different room, got the same number. The ``__NEW`` key
    is skipped by the registry and given a reserved number by
    `_allocate_location_numbers`, so a split never joins anything. A rerun of the same
    episode reserves a fresh number: it is not known to be the same room.

    Returns the number of conflicts fixed.
    """
    all_clips = [
        clip
        for scene in result.get("scenes", [])
        for clip in scene.get("clips", [])
    ]

    split_seq = 0

    # First pass: build canonical {bg_id -> first sentence of first-seen prompt}
    id_to_first_sentence: dict[str, str] = {}
    for clip in all_clips:
        bg_id = (clip.get("backgroundId") or "").strip()
        bg_prompt = (clip.get("backgroundPrompt") or "").strip()
        if bg_id and bg_prompt and bg_id not in id_to_first_sentence:
            id_to_first_sentence[bg_id] = _first_sentence(bg_prompt)

    # Second pass: detect conflicts and reassign IDs
    # remap[(old_bg_id, first_sentence)] -> new_bg_id so the same conflicting location reuses the same new ID
    remap: dict[tuple[str, str], str] = {}
    conflicts_fixed = 0

    for clip in all_clips:
        bg_id = (clip.get("backgroundId") or "").strip()
        bg_prompt = (clip.get("backgroundPrompt") or "").strip()

        if not bg_id or not bg_prompt:
            continue

        canonical_sentence = id_to_first_sentence.get(bg_id, "")
        clip_sentence = _first_sentence(bg_prompt)

        if not canonical_sentence or canonical_sentence == clip_sentence:
            continue

        # Conflict: same ID, different physical location
        key = (bg_id, clip_sentence)
        if key not in remap:
            split_seq += 1
            parsed = _split_background_id(bg_id)
            location_key, angle = parsed if parsed else (bg_id, "1")
            remap[key] = f"{NEW_PLACE_KEY_PREFIX}_SPLIT{split_seq}-{angle}"
            logger.warning(
                "[STORYBOARD] Background ID conflict on '%s': canonical='%s...' vs clip='%s...'. "
                "Reassigning to '%s'.",
                bg_id,
                canonical_sentence[:60],
                clip_sentence[:60],
                remap[key],
            )
            conflicts_fixed += 1

        new_bg_id = remap[key]
        old_loc = bg_id.split("-")[0]
        new_loc = new_bg_id.split("-")[0]

        clip["backgroundId"] = new_bg_id

        # Update angle variants so their location number stays in sync
        for letter in ("A", "B", "C", "D"):
            variant = (clip.get(f"backgroundId{letter}") or "").strip()
            if variant and "-" in variant:
                v_loc, v_angle = variant.split("-", 1)
                if v_loc == old_loc:
                    clip[f"backgroundId{letter}"] = f"{new_loc}-{v_angle}"

    return conflicts_fixed


def _merge_duplicate_background_locations(result: dict) -> int:
    """Collapse clips that share one physical location onto a single location number.

    The storyboard LLM sometimes assigns the *same* physical space (byte-identical
    ``backgroundPrompt`` text) two or more different location numbers across clips —
    typically bumping the main ``backgroundId`` on a narrative/tonal shift (e.g. a
    memory beat) while the ``backgroundPrompt`` text and the A/B/C/D angle variants
    stay pinned to the original location. Observed live: one dragon-lair prompt got
    main ids 6/7/8/10 across 11 clips while every variant stayed on 6.

    Neither existing pass reconciles this: ``_normalize_background_ids`` renumbers
    keys 1:1, and ``_fix_background_id_conflicts`` only *splits* (same id, different
    prompt). This is the inverse — *merge* different ids that describe the same
    prompt.

    Identity key is the exact backgroundPrompt (whitespace-normalized), NOT the
    first sentence: these prompts share a boilerplate prefix ("2d anime background
    no characters. Western Fantasy setting.") so ``_first_sentence`` collides across
    genuinely different locations. Exact match merges only true duplicates and never
    over-merges distinct spaces.

    Canonical location per group is chosen by majority vote across *all* id fields
    (main + A/B/C/D) in the group, so a drifted main loses to the consistent
    variants regardless of clip order; ties break to the smallest numeric location.
    Each field keeps its own angle digit. Returns the number of id fields rewritten.
    """
    from collections import Counter

    id_fields = ("backgroundId", "backgroundIdA", "backgroundIdB", "backgroundIdC", "backgroundIdD")

    groups: dict[str, list[dict]] = {}
    for scene in result.get("scenes", []):
        for clip in scene.get("clips", []):
            prompt_key = " ".join((clip.get("backgroundPrompt") or "").split())
            if not prompt_key:
                continue
            groups.setdefault(prompt_key, []).append(clip)

    def _loc_rank(location_key: str) -> int:
        # Smaller numeric locations sort first; non-numeric slugs sort last.
        return int(location_key) if location_key.isdigit() else 10**9

    rewritten = 0
    for group in groups.values():
        counts: Counter[str] = Counter()
        for clip in group:
            for field in id_fields:
                parsed = _split_background_id(clip.get(field, ""))
                if parsed is not None:
                    counts[parsed[0]] += 1

        # Nothing to merge when every id field already agrees on one location.
        if len(counts) <= 1:
            continue

        # Majority location wins; tie-break to the smallest numeric location.
        canonical = max(counts.items(), key=lambda kv: (kv[1], -_loc_rank(kv[0])))[0]

        for clip in group:
            for field in id_fields:
                parsed = _split_background_id(clip.get(field, ""))
                if parsed is None:
                    continue
                location_key, angle = parsed
                if location_key != canonical:
                    clip[field] = f"{canonical}-{angle}"
                    rewritten += 1
    return rewritten


def _split_source_into_batches(source_text: str, batch_size: int) -> list[str]:
    """Split source text into batches of at most batch_size [PANEL XXX] blocks."""
    parts = re.split(r'(?=\[PANEL \d+\])', source_text)
    if parts and not re.match(r'\[PANEL \d+\]', parts[0].strip()):
        header = parts[0]
        panel_parts = parts[1:]
    else:
        header = ""
        panel_parts = parts

    batches = []
    for i in range(0, len(panel_parts), batch_size):
        group = panel_parts[i : i + batch_size]
        batch_header = re.sub(
            r'총 분석된 패널 수:\s*\d+개',
            f'총 분석된 패널 수: {len(group)}개',
            header,
        )
        batches.append(batch_header + "".join(group))
    return batches


def _is_transformation_scene(scene: dict) -> bool:
    """Return True if a V1 adapted scene depicts a dynamic transformation (#298).

    Checks narrative_beat, cinematic_approach, direction_archetype, and scene_title
    for keywords indicating a morph/teleport/environment-shift that AI cannot render
    in a single continuous shot.
    """
    fields = (
        str(scene.get("narrativeBeat") or scene.get("narrative_beat") or ""),
        str(scene.get("cinematicApproach") or scene.get("cinematic_approach") or ""),
        str(scene.get("directionArchetype") or scene.get("direction_archetype") or ""),
        str(scene.get("sceneTitle") or scene.get("scene_title") or ""),
    )
    haystack = " ".join(fields).lower()
    return any(kw in haystack for kw in _TRANSFORMATION_KEYWORDS)


def _slot_source_window(
    source_text: str,
    slot_idx: int,
    total_slots: int,
    window_panels: int = BATCH_SIZE,
) -> str:
    """Return a contiguous [PANEL n] window of source_text for this slot.

    The window is positioned proportionally to the slot's position so that each
    slot sees the portion of the source most relevant to it. The original header
    and [PANEL n] markers are preserved verbatim; always non-empty when the input
    is non-empty.
    """
    parts = re.split(r'(?=\[PANEL \d+\])', source_text)
    if parts and not re.match(r'\[PANEL \d+\]', parts[0].strip()):
        header = parts[0]
        panel_parts = parts[1:]
    else:
        header = ""
        panel_parts = parts

    n = len(panel_parts)
    if n == 0:
        return source_text
    if total_slots <= 1 or n <= window_panels:
        return source_text

    center = round((slot_idx + 0.5) / total_slots * n)
    half = window_panels // 2
    start = center - half
    end = center + (window_panels - half)

    if start < 0:
        end += -start
        start = 0
    if end > n:
        start = max(0, start - (end - n))
        end = n

    group = panel_parts[start:end]
    batch_header = re.sub(
        r'총 분석된 패널 수:\s*\d+개',
        f'총 분석된 패널 수: {len(group)}개',
        header,
    )
    return batch_header + "".join(group)


def _parse_clip_seconds(length_str: str) -> int:
    """Parse a Korean length string like '2초', '4초', '1초' to integer seconds."""
    m = re.match(r'(\d+)', (length_str or "2").strip())
    return int(m.group(1)) if m else 2


def _format_accumulated_time(total_seconds: int) -> str:
    """Format total seconds to MM:SS string."""
    mins = total_seconds // 60
    secs = total_seconds % 60
    return f"{mins:02d}:{secs:02d}"


def _extract_continuation_context(result: dict, prev_context: dict | None = None) -> dict:
    """Extract state from a completed batch result needed by the next batch."""
    scenes = result.get("scenes", [])
    last_background_id = ""
    last_accumulated_time = "00:00"
    last_scene_title = ""

    # Carry forward the accumulated background registry from previous batches
    background_registry: dict[str, str] = dict(prev_context.get("background_registry", {})) if prev_context else {}

    for scene in scenes:
        if scene.get("sceneTitle"):
            last_scene_title = scene["sceneTitle"]
        for clip in scene.get("clips", []):
            bg_id = (clip.get("backgroundId") or "").strip()
            bg_prompt = (clip.get("backgroundPrompt") or "").strip()
            if bg_id:
                last_background_id = bg_id
                location_key = _background_location_key(bg_id)
                if bg_prompt and location_key and location_key not in background_registry:
                    background_registry[location_key] = bg_prompt
            accumulated_time = (clip.get("accumulatedTime") or "").strip()
            if accumulated_time:
                last_accumulated_time = accumulated_time

    return {
        "last_background_id": last_background_id,
        "last_accumulated_time": last_accumulated_time,
        "last_scene_title": last_scene_title,
        "scene_count": len(scenes),
        "character_id_summary": result.get("characterIdSummary", []),
        "background_registry": background_registry,
    }


def _flatten_clips(result: dict) -> list[dict]:
    """Flatten all clips across all scenes in a storyboard result into a single list."""
    return [
        clip
        for scene in result.get("scenes", [])
        for clip in scene.get("clips", [])
    ]


def _build_shot_count_lookup(result: dict, adapted_scenes: list[dict] | None) -> dict[tuple[int, int], int]:
    """Map (scene_idx, clip_idx) -> shot_count for multi-shot clips only (#667/#668).

    Storyboard output carries no `shotCount` of its own — the field lives on the
    upstream adapted clips — so it is resolved positionally here, using the same
    per-scene clip-count mismatch guard as
    `app.prompts.direction_analysis.build_shot_count_lookup`: when a scene's
    storyboard clip count diverges from its adapted clip count the indices no
    longer line up, so that scene is skipped rather than mapped wrongly.

    Single-shot clips are absent from the result, so callers default to 1.
    """
    lookup: dict[tuple[int, int], int] = {}
    if not adapted_scenes:
        return lookup

    sb_scenes = result.get("scenes") or []
    for scene_idx, adapted in enumerate(adapted_scenes):
        if scene_idx >= len(sb_scenes) or not isinstance(adapted, dict):
            continue
        adapted_clips = adapted.get("clips") or []
        sb_clips = (sb_scenes[scene_idx] or {}).get("clips") or []
        if len(sb_clips) != len(adapted_clips):
            continue
        for clip_idx, clip in enumerate(adapted_clips):
            if not isinstance(clip, dict):
                continue
            try:
                shot_count = int(clip.get("shotCount") or 1)
            except (TypeError, ValueError):
                continue
            if shot_count >= 2:
                lookup[(scene_idx, clip_idx)] = shot_count
    return lookup


def _attach_stage_05_uids(result: dict, adapted_scenes: list[dict] | None) -> int:
    """Carry `clipUid`/`sceneUid` from the stage-05 adapted scenes onto the storyboard
    result scenes and clips, joined deterministically by (scene_idx, clip_idx) (#807).

    Storyboard documents are addressed positionally (`scenes/scene_{i}/clips/clip_{j}`),
    so a stage-05 delete or reorder silently repoints them at different content. The uids
    minted in #806 ride along as fields so the stage-05 clip and the stage-06 document it
    produced stay joinable by something other than their slot.

    The model is deliberately not asked to echo the ids — clip count is already enforced
    by `exact_clip_count`, so position is the reliable join and the model is not a
    trustworthy id carrier. Same per-scene clip-count mismatch guard as
    `_build_shot_count_lookup`: when the counts diverge the indices no longer line up, so
    that scene is skipped rather than mis-attributed.

    Returns the number of clips that received a `clipUid`.
    """
    if not adapted_scenes:
        return 0

    attached = 0
    sb_scenes = result.get("scenes") or []
    for scene_idx, adapted in enumerate(adapted_scenes):
        if scene_idx >= len(sb_scenes) or not isinstance(adapted, dict):
            continue
        adapted_clips = adapted.get("clips") or []
        sb_scene = sb_scenes[scene_idx] or {}
        sb_clips = sb_scene.get("clips") or []
        if len(sb_clips) != len(adapted_clips):
            continue

        scene_uid = adapted.get("sceneUid")
        # Stamp the scene as well as its clips. The per-clip copy is what downstream
        # provenance joins on, but `SceneDocument` and `storyboard_result.scenes[]` both
        # declare the field, and a declared-but-never-written field reads as built.
        if scene_uid and isinstance(sb_scenes[scene_idx], dict):
            sb_scene["sceneUid"] = scene_uid
        for clip_idx, adapted_clip in enumerate(adapted_clips):
            sb_clip = sb_clips[clip_idx]
            if not isinstance(adapted_clip, dict) or not isinstance(sb_clip, dict):
                continue
            clip_uid = adapted_clip.get("clipUid")
            if clip_uid:
                sb_clip["clipUid"] = clip_uid
                attached += 1
            if scene_uid:
                sb_clip["sceneUid"] = scene_uid
    return attached


def _snap_clip_lengths_to_grid(result: dict, adapted_scenes: list[dict] | None = None) -> int:
    """Force every clip's `length` (and `estimatedDurationSeconds`, if present)
    onto the Seedance grid. Returns the number of clips whose length string
    changed. Idempotent for already-on-grid values.

    Single-shot clips snap to 5/8/10; clips whose upstream adapted clip carries
    `shotCount` >= 2 snap to the multi-shot grid (12/15) instead (#667/#668).
    Without that carve-out this safety net silently clamps a 12s multi-shot clip
    back to 10s, leaving DirectionAnalysis to render `Shot 1:`/`Shot 2:` into a
    clip too short to hold them. Omitting `adapted_scenes` keeps the pure
    single-shot behaviour (the trailer path authors its own durations and has no
    adapted clips to align against).

    `length` is stored as a Korean string like "8초"; the leading digits are
    parsed, snapped, and rewritten in the same format. Clips with no parseable
    length are set to the grid default.
    """
    shot_counts = _build_shot_count_lookup(result, adapted_scenes)
    changed = 0
    for scene_idx, scene in enumerate(result.get("scenes") or []):
        for clip_idx, clip in enumerate((scene or {}).get("clips") or []):
            raw_length = clip.get("length")
            digits = re.search(r"\d+", str(raw_length)) if raw_length is not None else None
            current = int(digits.group()) if digits else None
            shot_count = shot_counts.get((scene_idx, clip_idx), 1)
            snapped = snap_to_grid(
                current if current is not None else clip.get("estimatedDurationSeconds"),
                shot_count,
            )
            new_length = f"{snapped}초"
            if new_length != raw_length:
                clip["length"] = new_length
                changed += 1
            if "estimatedDurationSeconds" in clip:
                clip["estimatedDurationSeconds"] = snapped
    return changed


def _merge_batch_results(batch_results: list[dict]) -> dict:
    """Merge multiple batch results into a single storyboard result dict."""
    merged_scenes: list[dict] = []
    seen_voice_prompts: set[str] = set()
    merged_voice_prompts: list[dict] = []

    split_offset = 0
    for batch_result in batch_results:
        # Each batch numbers its conflict splits from 1; keep them distinct across batches (#985).
        split_offset += _offset_split_keys(batch_result, split_offset)
        merged_scenes.extend(batch_result.get("scenes", []))
        for vp in batch_result.get("voicePrompts", []):
            key = vp.get("promptKo", "")
            if key and key not in seen_voice_prompts:
                seen_voice_prompts.add(key)
                merged_voice_prompts.append(vp)

    merged_exact_clip_count = sum(
        r.get("_exactClipCount", 0) or 0 for r in batch_results
    ) or None

    return {
        "scenes": merged_scenes,
        "voicePrompts": merged_voice_prompts,
        "characterIdSummary": batch_results[-1].get("characterIdSummary", []),
        "genre": batch_results[0].get("genre", ""),
        "_exactClipCount": merged_exact_clip_count,
    }


async def _generate_template_storyboard_with_gemini(
    job: "JobDocument",
    api_key: str,
    template: "ProductionTemplate",
    character_ref_format: CharacterRefFormat | None = None,
) -> tuple[dict, object]:
    """
    Template-driven generation: one shot per slot, sequentially.

    Each slot gets its own format_template_context block + slot-scoped RAG.
    Prior clips' stories are carried forward for transition coherence.
    """
    from app.models.job import ProductionTemplate, TemplateSlot
    from app.services.examples import format_template_context, query_slot_examples
    from app.services.slot_validation import evaluate_slot

    _resolved_provider_id, _resolved_model = resolve_stage_llm(
        "storyboard", settings.storyboard_llm_provider,
        settings.storyboard_llm_model, getattr(job, "llm_provider", None),
    )
    provider = with_effort(get_llm_provider(_resolved_provider_id),
                           stage_effort("storyboard", _resolved_provider_id, _resolved_model))
    source_text = job.source_text or ""
    genre = job.genre_hint or None
    total_slots = len(template.slots)
    two_stage_derive = settings.storyboard_two_stage_enabled
    common_rules = settings.common_prompt_rules_enabled  # #977: read once per job

    panel_count = len(re.findall(r'\[PANEL \d+\]', source_text))
    use_windowing = panel_count > BATCH_SIZE and total_slots > 1
    logger.info(
        "[STORYBOARD-TEMPLATE] windowing=%s panel_count=%d slots=%d",
        use_windowing, panel_count, total_slots,
    )

    # #938: the original is read once per job, then matched against each slot's text.
    template_log_prefix = f"[STORYBOARD-TEMPLATE] Job {job.id}"
    original_text = await load_original_text(job.project_id, template_log_prefix)

    collected_scenes: list[dict] = []
    prior_clip_summaries: list[str] = []
    adherence_records: list[dict] = []
    accumulated_time_sec = 0
    last_bg_id = ""
    all_character_ids: dict[str, str] = {}
    total_usage_input = 0
    total_usage_output = 0
    total_usage_thinking = 0

    logger.info(
        "[STORYBOARD-TEMPLATE] Starting template-driven generation: %d slots for genre=%s",
        total_slots, genre,
    )

    ordered_slots = sorted(template.slots, key=lambda s: s.order)
    character_appearances_block = format_character_appearances_block(job.character_appearances)
    for slot_idx, slot in enumerate(ordered_slots):
        await check_cancellation(job.id)

        template_block = format_template_context(slot)

        rag_block = await anyio.to_thread.run_sync(
            functools.partial(
                query_slot_examples,
                slot,
                source_text[:300],
                api_key,
                genre=genre,
                heldout_project_ids=settings.heldout_project_ids,
            )
        )

        if prior_clip_summaries:
            prior_lines = "\n".join(
                f"- 슬롯 {i + 1}: {s}" for i, s in enumerate(prior_clip_summaries)
            )
            prior_context_block = (
                f"\n**[이전 슬롯 요약 — 전환 일관성 유지]**\n"
                f"{prior_lines}\n"
                f"마지막 backgroundId: {last_bg_id or '없음'}\n"
                f"현재 누적 시간: {_format_accumulated_time(accumulated_time_sec)}\n"
            )
        else:
            prior_context_block = ""

        logger.info(
            "[STORYBOARD-TEMPLATE] Generating slot %d/%d: %s",
            slot_idx + 1, total_slots, slot.structure_slot,
        )

        slot_source_text = (
            _slot_source_window(source_text, slot_idx, total_slots, BATCH_SIZE)
            if use_windowing else source_text
        )

        # Per-slot validation gate: generate, validate against the slot contract, and
        # regenerate ONLY this slot on failure (up to the configured retry cap). Keep the
        # best-scoring attempt so a slot that never passes still completes the job.
        max_attempts = (
            settings.slot_validation_max_retries + 1
            if settings.slot_validation_enabled else 1
        )
        best_clip: dict | None = None
        best_adherence = None
        best_attempt_index = 0
        feedback_block = ""

        hard_categories = detect_hard_categories(slot_source_text)
        if hard_categories:
            logger.info(
                "[STORYBOARD] %s - hard categories detected in source text: %s",
                job.id, hard_categories,
            )

        for attempt in range(max_attempts):
            prompt = ACTIVE_STORYBOARD_SLOT_PROMPT.render(
                job=job,
                slot=slot,
                template_block=template_block,
                rag_block=rag_block,
                prior_context_block=prior_context_block,
                slot_index=slot_idx,
                total_slots=total_slots,
                source_text=slot_source_text,
                feedback_block=feedback_block,
                character_appearances_block=character_appearances_block,
                two_stage_derive=two_stage_derive,
                original_dialogue_lines=recover_original_lines(
                    original_text, slot_source_text, template_log_prefix
                ),
                common_rules=common_rules,
                character_ref_format=character_ref_format,
            )

            clip_response, usage = await provider.generate_structured(
                _resolved_model,
                prompt,
                SLOT_CLIP_CREATIVE_SCHEMA if two_stage_derive else SLOT_CLIP_SCHEMA,
                api_key=api_key,
                max_output_tokens=resolve_max_output_tokens(_resolved_model, 65536),
                meta={
                    "stage": "storyboard_slot",
                    "prompt_version": ACTIVE_STORYBOARD_SLOT_PROMPT.version,
                    "common_rules": common_rules,
                    **_char_ref_meta(character_ref_format, common_rules),
                },
            )
            total_usage_input += usage.input_tokens
            total_usage_output += usage.output_tokens
            total_usage_thinking += usage.thinking_tokens
            try:
                await record_prompt_call(
                    get_job_queue_service(), job.id,
                    ACTIVE_STORYBOARD_SLOT_PROMPT, _resolved_model,
                )
            except Exception:
                logger.warning(f"Failed to record prompt provenance for job {job.id}", exc_info=True)
            candidate_clip = dict(clip_response)

            if not settings.slot_validation_enabled:
                best_clip = candidate_clip
                break

            adherence = await anyio.to_thread.run_sync(
                functools.partial(evaluate_slot, candidate_clip, slot, api_key)
            )

            if best_adherence is None or adherence.score > best_adherence.score:
                best_clip = candidate_clip
                best_adherence = adherence
                best_attempt_index = attempt

            if adherence.passed:
                break

            if attempt < max_attempts - 1:
                feedback_block = (
                    "**[직전 시도 검증 실패 — 아래를 반드시 교정하세요]**\n"
                    f"- MG 유형 일치: {'OK' if adherence.mg_match else f'실패 (요구: {slot.mg_id})'}\n"
                    f"- 훅 유형 일치: {'OK' if adherence.hook_match else f'실패 (요구: {slot.hook_id})'}\n"
                    f"- 훅 강도: {adherence.observed_hook_strength}/5 "
                    f"(목표 {slot.target_hook_strength}/5 이상 필요)\n"
                    "위 템플릿 하드 제약을 더 강하게 반영하여 이 슬롯을 다시 작성하세요."
                )
                logger.info(
                    "[STORYBOARD-TEMPLATE] Slot %d/%d attempt %d failed validation "
                    "(mg_match=%s hook_match=%s strength=%d/%d), regenerating",
                    slot_idx + 1, total_slots, attempt + 1,
                    adherence.mg_match, adherence.hook_match,
                    adherence.observed_hook_strength, slot.target_hook_strength,
                )

        clip = best_clip if best_clip is not None else {}

        total_attempts = attempt + 1  # total generation attempts actually made for this slot

        if best_adherence is not None:
            # 1-based index of the attempt that produced the kept (best-scoring) result
            best_adherence.attempts = best_attempt_index + 1
            adherence_records.append(best_adherence.to_dict())
            if not best_adherence.passed:
                logger.warning(
                    "[STORYBOARD-TEMPLATE] Slot %d/%d accepted WITHOUT passing validation "
                    "after %d attempt(s) — correlation_id=%s job_id=%s slot=%s "
                    "mg_match=%s hook_match=%s strength=%d/%d score=%.2f",
                    slot_idx + 1, total_slots, total_attempts,
                    job.correlation_id, job.id, slot.structure_slot,
                    best_adherence.mg_match, best_adherence.hook_match,
                    best_adherence.observed_hook_strength, slot.target_hook_strength,
                    best_adherence.score,
                )

        # Compute accumulated time externally; override whatever Gemini put
        clip_secs = _parse_clip_seconds(clip.get("length", "2초"))
        accumulated_time_sec += clip_secs
        clip["accumulatedTime"] = _format_accumulated_time(accumulated_time_sec)

        if clip.get("backgroundId"):
            last_bg_id = clip["backgroundId"]

        for char in clip.pop("characterIdSummary", []) or []:
            cid = char.get("characterId", "")
            if cid and cid not in all_character_ids:
                all_character_ids[cid] = char.get("description", "")

        prior_clip_summaries.append((clip.get("story") or "")[:100])

        scene_title = clip.pop("sceneTitle", slot.structure_slot)
        collected_scenes.append({"sceneTitle": scene_title, "clips": [clip]})

        logger.info(
            "[STORYBOARD-TEMPLATE] Slot %d/%d done — scene=%r",
            slot_idx + 1, total_slots, scene_title,
        )

    result = {
        "scenes": collected_scenes,
        "voicePrompts": [],
        "characterIdSummary": [
            {"characterId": k, "description": v} for k, v in all_character_ids.items()
        ],
        "genre": genre or "",
        "adaptation_log": [],
        "templateAdherence": adherence_records,
        "_exactClipCount": total_slots,
    }

    if adherence_records:
        passed_count = sum(1 for r in adherence_records if r.get("passed"))
        logger.info(
            "[STORYBOARD-TEMPLATE] Slot adherence: %d/%d slots passed validation (job_id=%s)",
            passed_count, len(adherence_records), job.id,
        )

    usage = Usage(
        input_tokens=total_usage_input,
        output_tokens=total_usage_output,
        total_tokens=total_usage_input + total_usage_output + total_usage_thinking,
        thinking_tokens=total_usage_thinking,
    )

    if two_stage_derive:
        # One batched derive call across all slots' clips (accumulated, not per-slot) —
        # slot-validation already ran against the creative fields above, unaffected.
        derive_usage = await _derive_clip_variants(result, job, api_key, character_ref_format)
        usage = _merge_usage(usage, derive_usage)

    _postprocess_storyboard_result(result)

    return result, usage


async def process_storyboard(
    job_id: str,
    custom_api_key: str | None = None,
    worker_id: str = "worker-1",
    prompt_variant: str = "default",
) -> dict:
    """
    Generate a storyboard from source text.

    This job:
    1. Calls Gemini to generate storyboard scenes and clips
    2. Saves result to Firestore storyboard document
    3. Updates job status

    Args:
        job_id: The job ID to process
        custom_api_key: Optional custom API key (passed through task queue)
        worker_id: ID of the worker processing this job

    Returns:
        dict with status and result information
    """
    job_queue_service = get_job_queue_service()

    logger.info(
        f"[{worker_id}] ========== Starting storyboard job {job_id} "
        f"(prompt_variant={prompt_variant}) =========="
    )

    # Fetch job from Firestore
    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[STORYBOARD] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    logger.info(f"[STORYBOARD] Job {job_id} loaded: project={job.project_id}, status={job.status}")
    logger.info(f"[STORYBOARD] Text length: {len(job.source_text or '')} chars")
    logger.info(f"[STORYBOARD] Clip count: {job.clip_count}, Target time: {job.target_time}")
    if job.correlation_id:
        logger.info(f"[STORYBOARD] correlation_id={job.correlation_id} job_id={job_id} project_id={job.project_id}")

    # Per-job llm_provider override (#859) — resolved once so credit attribution and
    # generation-provenance stamping agree with whichever provider the generation
    # helpers below independently resolve (same pure inputs, same result).
    _job_llm_provider = getattr(job, "llm_provider", None)
    resolved_provider_id, resolved_model = resolve_stage_llm(
        "storyboard", settings.storyboard_llm_provider, settings.storyboard_llm_model, _job_llm_provider,
    )
    resolved_derive_provider_id, resolved_derive_model = resolve_stage_llm(
        "storyboard_derive", settings.storyboard_derive_llm_provider,
        settings.storyboard_derive_llm_model, _job_llm_provider,
    )

    # #978: the project's character reference format, read once so every part, pass and
    # retry of this job uses the same one. A change to the setting waits for the next job.
    character_ref_format = await job_queue_service.get_character_ref_format(job.project_id)
    if character_ref_format and not settings.common_prompt_rules_enabled:
        logger.warning(
            f"[STORYBOARD] {job_id} - characterRefFormat={character_ref_format.value} ignored: "
            "COMMON_PROMPT_RULES_ENABLED is off"
        )

    # Initialize state machine
    state_machine = JobStateMachine(job_id, job.status)

    # Mark job as being processed by this worker
    await job_queue_service.update_job(job_id, worker_id=worker_id)

    try:
        # Get API key
        api_key = _get_api_key(job, custom_api_key)

        # Transition to GENERATING
        state_machine.transition_to(JobStatus.GENERATING)
        await job_queue_service.update_job_status(job_id, JobStatus.GENERATING, progress=0.2)
        logger.info(f"[STORYBOARD] {job_id} - Status updated to GENERATING")

        # Check for cancellation before AI call
        await check_cancellation(job_id)

        # Detect panel count to decide batching
        source_text = job.source_text or ""
        panel_count = len(re.findall(r'\[PANEL \d+\]', source_text))
        logger.info(f"[STORYBOARD] {job_id} - Detected {panel_count} panels in source text")

        # Template-driven path: load production template when RAG is enabled and genre is
        # known. Skipped in trailer mode, which uses its own non-sequential generation path.
        template = None
        is_trailer = job.is_trailer_mode and bool(job.selected_trailer_script)
        if not job.skip_rag and job.genre_hint and not is_trailer:
            template = await job_queue_service.get_production_template(job.genre_hint)
            if template:
                logger.info(
                    f"[STORYBOARD] {job_id} - Production template loaded for genre={job.genre_hint} "
                    f"({len(template.slots)} slots)"
                )
            else:
                logger.info(
                    f"[STORYBOARD] {job_id} - No production template for genre={job.genre_hint}, "
                    "falling back to free-form path"
                )

        # #809: which path produced the clips, and which prompt template it rendered.
        # Set in each branch beside the call that answers, so a new path cannot quietly
        # inherit another's identity — an unset mode is a bug, not a default.
        generation_mode: str | None = None
        generation_prompt_version: str | None = None
        # Only the free-form paths take `prompt_variant`; template and trailer render their
        # own prompts and ignore it. Recording it on those would name a lever that was
        # never pulled, so it stays None there.
        generation_prompt_variant: str | None = None

        # #985: glossary places numbered before the model runs. Free-form paths only; the
        # template path and trailer mode keep their own numbering.
        location_binding = None if template else await _prepare_location_binding(job)
        location_binding_stats: dict | None = None
        location_bind_kwargs = (
            {"bound_places": location_binding.places, "first_new_place_number": location_binding.first_new}
            if location_binding else {}
        )

        if template:
            # Template-driven: one shot per slot, in order
            logger.info(f"[STORYBOARD] {job_id} - Starting template-driven storyboard generation...")
            result, _usage = await _generate_template_storyboard_with_gemini(
                job, api_key, template, character_ref_format=character_ref_format
            )
            generation_mode = "template"
            generation_prompt_version = ACTIVE_STORYBOARD_SLOT_PROMPT.version
            validate_storyboard_output(result)
            logger.info(
                f"[STORYBOARD] {job_id} - Template generation complete: "
                f"{len(result.get('scenes', []))} scenes / "
                f"{sum(len(s.get('clips', [])) for s in result.get('scenes', []))} clips"
            )

            try:
                from app.services import cost_ledger
                from app.services.credits import get_credits_service, get_text_cost_from_usage
                _cost = get_text_cost_from_usage(resolved_model, _usage)
                await get_credits_service().record_credit(
                    user_id=job.user_id, project_id=job.project_id,
                    job_id=job.id, job_type=job.type.value,
                    provider_id=f"{resolved_provider_id}_text", cost_usd=_cost,
                    ledger=cost_ledger.job_text_record(job, provider=resolved_provider_id, model=resolved_model,
                                                       usage=_usage, task="storyboard_template"),
                )
            except Exception:
                logger.warning(f"Failed to record credit for job {job_id}", exc_info=True)

        elif panel_count > BATCH_SIZE and not (job.is_trailer_mode and bool(job.selected_trailer_script)):
            # Batched path: split into chunks, run sequential Gemini calls
            batches = _split_source_into_batches(source_text, BATCH_SIZE)
            total_batches = len(batches)
            logger.info(f"[STORYBOARD] {job_id} - Batching into {total_batches} calls (BATCH_SIZE={BATCH_SIZE})")

            batch_results = []
            total_usage_input = 0
            total_usage_output = 0
            total_usage_thinking = 0
            continuation_context = job.prev_part_context or None

            for batch_idx, batch_text in enumerate(batches):
                await check_cancellation(job_id)
                batch_progress = 0.2 + (0.7 * (batch_idx / total_batches))
                await job_queue_service.update_job_status(
                    job_id, JobStatus.GENERATING, progress=round(batch_progress, 2)
                )
                logger.info(f"[STORYBOARD] {job_id} - Batch {batch_idx + 1}/{total_batches}")

                batch_result, batch_usage = await _generate_storyboard_with_gemini(
                    job, api_key,
                    source_text_override=batch_text,
                    continuation_context=continuation_context,
                    prompt_variant=prompt_variant,
                    character_ref_format=character_ref_format,
                    **location_bind_kwargs,
                )
                total_usage_input += batch_usage.input_tokens
                total_usage_output += batch_usage.output_tokens
                total_usage_thinking += batch_usage.thinking_tokens
                batch_results.append(batch_result)
                continuation_context = _extract_continuation_context(batch_result, continuation_context)
                logger.info(
                    f"[STORYBOARD] {job_id} - Batch {batch_idx + 1} done: "
                    f"{sum(len(s.get('clips', [])) for s in batch_result.get('scenes', []))} clips"
                )

            try:
                from app.services import cost_ledger
                from app.services.credits import get_credits_service, get_text_cost
                _cost = get_text_cost(
                    resolved_model, total_usage_input, total_usage_output, total_usage_thinking
                )
                # 12-17: the batches' summed tokens, the same ones the cost above is priced from.
                _batched_usage = Usage(
                    input_tokens=total_usage_input, output_tokens=total_usage_output,
                    total_tokens=total_usage_input + total_usage_output + total_usage_thinking,
                    thinking_tokens=total_usage_thinking,
                )
                await get_credits_service().record_credit(
                    user_id=job.user_id, project_id=job.project_id,
                    job_id=job.id, job_type=job.type.value,
                    provider_id=f"{resolved_provider_id}_text", cost_usd=_cost,
                    ledger=cost_ledger.job_text_record(job, provider=resolved_provider_id, model=resolved_model,
                                                       usage=_batched_usage, task="storyboard_batched"),
                )
            except Exception:
                logger.warning(f"Failed to record credit for job {job_id}", exc_info=True)

            result = _merge_batch_results(batch_results)
            generation_mode = "batched"
            generation_prompt_version = _free_form_prompt_version(location_binding)
            generation_prompt_variant = prompt_variant
            logger.info(f"[STORYBOARD] {job_id} - Merged: {len(result.get('scenes', []))} scenes total")
            validate_storyboard_output(result)

            # Normalize backgroundId location keys to numbers (see single-call
            # path below for rationale). Run on the merged result so every batch
            # shares one consistent location→number map. Numbers come from the
            # series-scoped registry (#769), not a per-job counter.
            if location_binding:
                location_binding_stats = await _bind_result_locations(job, result, location_binding)
                logger.info(f"[STORYBOARD] {job_id} - Location binding: {location_binding_stats}")
                normalized = 0
            else:
                location_keys = _collect_background_location_keys(result, job.detected_locations)
                seed_map = await _allocate_location_numbers(job.series_id, location_keys)
                normalized, _location_to_number = _normalize_background_ids(
                    result, job.detected_locations, seed_map=seed_map
                )
            if normalized:
                logger.info(f"[STORYBOARD] {job_id} - Normalized {normalized} background id field(s) to numeric location keys")

            merged = _merge_duplicate_background_locations(result)
            if merged:
                logger.info(f"[STORYBOARD] {job_id} - Merged {merged} background id field(s) onto canonical locations for duplicate prompts")

        else:
            # Single-call path. Camera direction (shot size / mode / motion amplitude) is
            # authored downstream by DirectionAnalysis (Seedance), so the storyboard stage
            # generates once with no camera-choreography gate.
            await check_cancellation(job_id)

            if job.is_trailer_mode and job.selected_trailer_script:
                logger.info(f"[STORYBOARD] {job_id} - Trailer mode: non-sequential storyboard generation...")
                result, _usage = await _generate_trailer_storyboard_with_gemini(
                    job, api_key, character_ref_format=character_ref_format
                )
                generation_mode = "trailer"
                generation_prompt_version = ACTIVE_STORYBOARD_TRAILER_PROMPT.version
            else:
                logger.info(f"[STORYBOARD] {job_id} - Calling Gemini API for storyboard generation...")
                result, _usage = await _generate_storyboard_with_gemini(
                    job, api_key,
                    continuation_context=job.prev_part_context or None,
                    prompt_variant=prompt_variant,
                    character_ref_format=character_ref_format,
                    **location_bind_kwargs,
                )
                generation_mode = "single"
                generation_prompt_version = _free_form_prompt_version(location_binding)
                generation_prompt_variant = prompt_variant

            validate_storyboard_output(result)
            logger.info(f"[STORYBOARD] {job_id} - Generated {len(result.get('scenes', []))} scenes")

            # Normalize backgroundId location keys to numbers before any
            # continuity/conflict logic runs. The model may emit semantic
            # location codes (e.g. "L_HANGYEOUL_NEWLYWED_HOME-3") when reusing
            # the ID-Converter location list; the rest of the pipeline and the
            # frontend expect the numeric "{location}-{angle}" scheme ("1-3").
            # Numbers come from the series-scoped registry (#769), not a
            # per-job counter, so the same room gets the same number across
            # every episode/part of the series.
            if location_binding:
                location_binding_stats = await _bind_result_locations(job, result, location_binding)
                logger.info(f"[STORYBOARD] {job_id} - Location binding: {location_binding_stats}")
                normalized = 0
            else:
                location_keys = _collect_background_location_keys(result, job.detected_locations)
                seed_map = await _allocate_location_numbers(job.series_id, location_keys)
                normalized, _location_to_number = _normalize_background_ids(
                    result, job.detected_locations, seed_map=seed_map
                )
            if normalized:
                logger.info(f"[STORYBOARD] {job_id} - Normalized {normalized} background id field(s) to numeric location keys")

            merged = _merge_duplicate_background_locations(result)
            if merged:
                logger.info(f"[STORYBOARD] {job_id} - Merged {merged} background id field(s) onto canonical locations for duplicate prompts")

            try:
                from app.services import cost_ledger
                from app.services.credits import get_credits_service, get_text_cost_from_usage
                _cost = get_text_cost_from_usage(resolved_model, _usage)
                await get_credits_service().record_credit(
                    user_id=job.user_id, project_id=job.project_id,
                    job_id=job.id, job_type=job.type.value,
                    provider_id=f"{resolved_provider_id}_text", cost_usd=_cost,
                    ledger=cost_ledger.job_text_record(job, provider=resolved_provider_id, model=resolved_model,
                                                       usage=_usage, task="storyboard"),
                )
            except Exception:
                logger.warning(f"Failed to record credit for job {job_id}", exc_info=True)

        # Check for cancellation after AI call
        await check_cancellation(job_id)

        # Deterministic safety net: force every clip's `length` onto the Seedance
        # grid regardless of path. The free-form path already receives
        # grid-snapped estimatedDurationSeconds from story-adaptation, but the
        # trailer path authors durations itself (non-sequential restructure, no
        # upstream assignment), so this guarantees no off-grid length reaches the
        # video stage and gets clamped/discarded at generation time.
        # adapted_scenes is passed so multi-shot clips (#667/#668) snap to the
        # 12/15 grid instead of being clamped back down to 10.
        snapped_lengths = _snap_clip_lengths_to_grid(
            result, getattr(job, "adapted_scenes", None)
        )
        if snapped_lengths:
            logger.info(f"[STORYBOARD] {job_id} - Snapped {snapped_lengths} clip length(s) to Seedance grid")

        # #807: carry the stage-05 identities onto the result clips before either write,
        # so both the storyboard document and `job.storyboard_result` name the adapted
        # clip that specified them. Positional join, guarded on a count mismatch.
        attached_uids = _attach_stage_05_uids(result, getattr(job, "adapted_scenes", None))
        logger.info(f"[STORYBOARD] {job_id} - Attached stage-05 uids to {attached_uids} clip(s)")

        # #809: stamp what produced these clips onto the clips themselves, before either
        # write, so the storyboard document and `job.storyboard_result` agree. A model
        # version that rolls mid-batch is then findable by query instead of by eye.
        # The derive identity is recorded only on the paths that actually make that second
        # call — trailer mode never does, so claiming it there would be a lie. Its prompt
        # version rides along with it: a bad derive prompt can ship while the derive model
        # stays put, and then the model string alone finds nothing.
        if generation_mode:
            derives = settings.storyboard_two_stage_enabled and generation_mode != "trailer"
            stamped = attach_generation_provenance(result, build_generation_provenance(
                provider=resolved_provider_id,
                model=resolved_model,
                mode=generation_mode,
                prompt_version=generation_prompt_version,
                prompt_variant=generation_prompt_variant,
                derive_provider=resolved_derive_provider_id if derives else None,
                derive_model=resolved_derive_model if derives else None,
                derive_prompt_version=ACTIVE_STORYBOARD_DERIVE_PROMPT.version if derives else None,
            ))
            logger.info(
                f"[STORYBOARD] {job_id} - Stamped generation provenance on {stamped} clip(s) "
                f"(mode={generation_mode} model={resolved_model})"
            )

        # #978: stamp the format the prompts were built with on each scene, only when it took
        # effect, so Direction Analysis and the admin UI can read what produced the storyboard.
        if character_ref_format and settings.common_prompt_rules_enabled:
            for scene in result.get("scenes", []):
                scene["characterRefFormat"] = character_ref_format.value

        # Overwrite backgroundPrompt for any clip reusing a previous-part background ID
        patched = _apply_cross_part_background_consistency(result, job.prev_part_context)
        if patched:
            logger.info(f"[STORYBOARD] {job_id} - Patched {patched} clip(s) with previous-part background prompts")

        # Pop the internal exact-clip-count marker before persisting/saving the result —
        # it is QA-harness-only bookkeeping, not part of the canonical storyboard schema.
        exact_clip_count_for_qa = result.pop("_exactClipCount", None)

        # #865: stamp the provider/model that actually produced this storyboard — frozen
        # provenance, not user-editable, not backfilled.
        result["llmProvider"] = resolved_provider_id
        result["llmModel"] = resolved_model

        # Save to project's storyboard document
        logger.debug(f"[STORYBOARD] {job_id} - Updating storyboard document in project")
        await _save_storyboard(
            job.project_id,
            result,
            job_id,
        )
        logger.info(f"[STORYBOARD] {job_id} - Storyboard document updated")

        # Emotion-arc continuity check: observability-only. Flatten all clips in order and
        # compute the max absolute jump in emotionIntensity between adjacent clips. This does
        # not gate, fail, or trigger regeneration — it is purely informational signal for #279.
        try:
            all_clips = _flatten_clips(result)
            intensities = [c.get("emotionIntensity", 0) or 0 for c in all_clips]
            max_jump = max(
                (abs(intensities[i] - intensities[i - 1]) for i in range(1, len(intensities))),
                default=0,
            )
            logger.info(
                "[STORYBOARD] %s - max adjacent emotionIntensity jump: %d",
                job_id, max_jump,
            )
        except Exception:
            logger.warning(f"[STORYBOARD] {job_id} - Failed to compute emotionIntensity jump", exc_info=True)

        # Safe deterministic repair (#661): snap off-grid / Stage-05-drifted clip
        # durations onto the Seedance grid (7->8, 11->10). Runs BEFORE the QA
        # report and the result persist so the stored storyboard carries the
        # snapped durations. Mutates result["scenes"] clips in place; non-blocking.
        repaired_records: list[dict] = []
        try:
            repaired_records = repair_clip_durations(
                result.get("scenes", []) or [],
                adapted_scenes=getattr(job, "adapted_scenes", None) or [],
            )
            if repaired_records:
                logger.info(
                    "[STORYBOARD] %s - repaired %d off-grid/drifted clip duration(s)",
                    job_id, len(repaired_records),
                )
        except Exception:
            logger.warning(f"[STORYBOARD] {job_id} - clip-duration repair failed", exc_info=True)
            repaired_records = []

        # Automated sequence-QA harness (#280): non-blocking, observability-only. Any
        # exception here is caught, logged, and results in qa_report=None — it must
        # never fail or gate the storyboard job.
        qa_report = None
        try:
            # #703 Part 2 step 1: re-read the guide so the prohibitions linter can
            # check the generated clips against what the guide actually banned. Own
            # try/except-free — `load_series_video_guide` is already fail-open, and
            # the surrounding block keeps QA non-blocking regardless.
            qa_series_guide = await load_series_video_guide(
                getattr(job, "series_id", None), f"[STORYBOARD-QA] {job_id}"
            )
            qa_report = build_storyboard_qa_report(
                job_id,
                result,
                exact_clip_count_for_qa,
                character_appearances=job.character_appearances,
                adapted_scenes=getattr(job, "adapted_scenes", None) or [],
                is_trailer_mode=is_trailer,
                selected_trailer_script=job.selected_trailer_script,
                source_text=job.source_text,
                repaired=repaired_records,
                series_guide=qa_series_guide,
            )
            qa_items = qa_report.get("items", [])
            failed_items = [item["item"] for item in qa_items if item.get("status") == "fail"]
            logger.info(
                "[STORYBOARD] %s - QA harness: overall_pass=%s failed_items=%s",
                job_id, qa_report.get("overall_pass"), failed_items,
            )

            # Targeted per-unit reroll (#664). No-op while REROLL_RULES is empty
            # (measure-first): select_reroll_targets returns [] so nothing is
            # re-called. When a rule is opted in, build the per-clip reroll
            # callbacks and drive run_targeted_reroll here, then rebuild
            # qa_report so any exhausted unit stays surfaced.
            reroll_targets = select_reroll_targets(qa_items, REROLL_RULES)
            if reroll_targets:
                logger.info(
                    "[STORYBOARD] %s - %d QA rule(s) opted into reroll: %s",
                    job_id, len(reroll_targets),
                    [t.rule_item for t in reroll_targets],
                )
        except Exception:
            logger.warning(f"[STORYBOARD] {job_id} - QA harness failed to build report", exc_info=True)
            qa_report = None

        # #956: Direction Analysis is chained at COMPLETED and reads the per-part path, so
        # this handler owns that write (the frontend no longer makes it). Write it here,
        # after the duration repair, so DA analyzes this storyboard and not the last one.
        per_part_saved = job.part_index is None
        if job.part_index is not None:
            try:
                from app.services.firestore import get_storyboard_service

                await get_storyboard_service().save_storyboard_part(
                    project_id=job.project_id,
                    part_index=job.part_index,
                    scenes=result.get("scenes", []),
                    voice_prompts=result.get("voicePrompts", []),
                    character_id_summary=result.get("characterIdSummary", []),
                    genre=result.get("genre", ""),
                    llm_provider=result.get("llmProvider"),
                    llm_model=result.get("llmModel"),
                )
                per_part_saved = True
            except Exception:
                logger.warning(
                    f"[STORYBOARD] {job_id} - Failed to save per-part storyboard; skipping DA chain",
                    exc_info=True,
                )

        # Update job with results
        state_machine.transition_to(JobStatus.COMPLETED)
        await job_queue_service.update_job_status(
            job_id,
            JobStatus.COMPLETED,
            progress=1.0,
            storyboard_result=result,
            qa_report=qa_report,
            # The storyboard itself is fine; record why DA was not chained so the skip is
            # visible on the job, not only in the worker log.
            **({} if per_part_saved else {"direction_analysis_skipped_reason": "per_part_save_failed"}),
            # #985: how the clip places were bound; absent when binding was off for this job.
            **({"location_binding": location_binding_stats} if location_binding_stats else {}),
        )

        scene_count = len(result.get("scenes", []))
        clip_count = sum(len(s.get("clips", [])) for s in result.get("scenes", []))

        logger.info(f"[STORYBOARD] {job_id} ========== JOB COMPLETED SUCCESSFULLY ==========")

        # Chain direction analysis automatically — only once the per-part path holds this
        # storyboard, or DA would analyze a stale one (#956).
        if per_part_saved:
            try:
                from app.models.job import DirectionAnalysisJobSubmitRequest
                from app.workers.tasks import process_direction_analysis_job

                da_request = DirectionAnalysisJobSubmitRequest(
                    project_id=job.project_id,
                    part_index=job.part_index,
                    skip_rag=job.skip_rag or False,
                    api_key=custom_api_key,
                )
                da_job = await job_queue_service.create_direction_analysis_job(da_request, job.user_id)
                await process_direction_analysis_job.kiq(da_job.id, custom_api_key)
                logger.info(f"[STORYBOARD] {job_id} - Chained direction analysis job {da_job.id}")
            except Exception as da_exc:
                logger.warning(f"[STORYBOARD] {job_id} - Failed to chain direction analysis: {da_exc}")

        try:
            from app.config import get_settings as _get_settings
            if _get_settings().live_eval_enabled:
                from app.workers.tasks import run_live_eval_job
                await run_live_eval_job.kiq(job_id, job.type.value, result)
                logger.info(f"[STORYBOARD] Dispatched live eval task for job {job_id}")
        except Exception as _eval_exc:
            logger.warning(f"[STORYBOARD] Failed to dispatch live eval task for job {job_id}: {_eval_exc}")

        return {
            "job_id": job_id,
            "status": "completed",
            "scene_count": scene_count,
            "clip_count": clip_count,
        }

    except CancellationRequested:
        logger.info(f"[STORYBOARD] {job_id} - Job was cancelled")
        await job_queue_service.update_job_status(
            job_id,
            JobStatus.CANCELLED,
            progress=0.0,
        )
        return {
            "job_id": job_id,
            "status": "cancelled",
        }

    except VideoJobError as e:
        logger.error(f"[STORYBOARD] {job_id} - VideoJobError: {e.code.value} - {e.message}")
        await job_queue_service.update_job_status(
            job_id,
            JobStatus.FAILED,
            error_code=e.code.value,
            error_message=e.message,
            error_retryable=False,
            validation_stage=getattr(e, "_stage", None),
        )
        return {
            "job_id": job_id,
            "status": "failed",
            "error_code": e.code.value,
            "error_message": e.message,
            "retryable": False,
        }

    except Exception as e:
        logger.exception(f"[STORYBOARD] {job_id} - Error during processing: {e}")

        # Classify the error
        error_info = classify_exception(e)
        friendly_error_message = _sanitize_storyboard_error_message(e)

        # Update job status to failed
        await job_queue_service.update_job_status(
            job_id,
            JobStatus.FAILED,
            error_code=error_info.code.value,
            error_message=friendly_error_message,
            error_retryable=error_info.retryable,
        )

        return {
            "job_id": job_id,
            "status": "failed",
            "error": friendly_error_message,
            "error_code": error_info.code.value,
            "retryable": error_info.retryable,
        }


def _merge_usage(a: Usage, b: Usage) -> Usage:
    """Field-wise add two Usage instances (creative call + derive call)."""
    return Usage(
        input_tokens=a.input_tokens + b.input_tokens,
        output_tokens=a.output_tokens + b.output_tokens,
        total_tokens=a.total_tokens + b.total_tokens,
        thinking_tokens=a.thinking_tokens + b.thinking_tokens,
    )


async def _derive_clip_variants(
    result: dict,
    job: JobDocument,
    api_key: str,
    character_ref_format: CharacterRefFormat | None = None,
) -> Usage:
    """Stage 2 of the two-stage split (#613): fill imagePromptA-D + backgroundIdA-D on
    every clip in ``result`` in-place via a single derive-model call. Degrades to copying
    imagePrompt/backgroundId onto the A-D fields on failure — image generation needs 4
    frames per clip, so this must never leave a clip without them."""
    clips_by_index: dict[tuple[int, int], dict] = {}
    clips_digest = []
    for scene_index, scene in enumerate(result.get("scenes", [])):
        for clip_index, clip in enumerate(scene.get("clips", [])):
            clips_by_index[(scene_index, clip_index)] = clip
            clips_digest.append({
                "sceneIndex": scene_index,
                "clipIndex": clip_index,
                "imagePrompt": clip.get("imagePrompt", ""),
                "attentionDevice": clip.get("attentionDevice", ""),
                "attentionAction": clip.get("attentionAction", ""),
                "attentionExpression": clip.get("attentionExpression", ""),
                "attentionMood": clip.get("attentionMood", ""),
                "backgroundId": clip.get("backgroundId", ""),
                "backgroundPrompt": clip.get("backgroundPrompt", ""),
            })

    if not clips_digest:
        return Usage(0, 0, 0)

    character_appearances_block = format_character_appearances_block(job.character_appearances)
    common_rules = settings.common_prompt_rules_enabled  # #977
    prompt = build_derive_prompt(
        clips_digest,
        character_appearances_block=character_appearances_block,
        common_rules=common_rules,
        character_ref_format=character_ref_format,
    )
    _derive_provider_id, _derive_model = resolve_stage_llm(
        "storyboard_derive", settings.storyboard_derive_llm_provider,
        settings.storyboard_derive_llm_model, getattr(job, "llm_provider", None),
    )
    provider = with_effort(get_llm_provider(_derive_provider_id),
                           stage_effort("storyboard_derive", _derive_provider_id, _derive_model))

    derived_list = None
    usage = Usage(0, 0, 0)
    for attempt in range(2):  # one retry on failure
        try:
            derived_list, derive_usage = await provider.generate_structured(
                _derive_model,
                prompt,
                CLIP_DERIVE_SCHEMA,
                api_key=api_key,
                max_output_tokens=resolve_max_output_tokens(_derive_model, 65536),
                meta={"stage": "storyboard_derive", "prompt_version": ACTIVE_STORYBOARD_DERIVE_PROMPT.version, "common_rules": common_rules, **_char_ref_meta(character_ref_format, common_rules)},
            )
            usage = derive_usage
            break
        except Exception:
            logger.warning(
                "[STORYBOARD] %s - derive call failed (attempt %d/2)",
                job.id, attempt + 1, exc_info=True,
            )

    degraded_count = 0
    derived_by_index: dict[tuple[int, int], dict] = {}
    if derived_list:
        for entry in derived_list:
            key = (entry.get("sceneIndex"), entry.get("clipIndex"))
            derived_by_index[key] = entry

    for key, clip in clips_by_index.items():
        derived = derived_by_index.get(key)
        if derived:
            for letter in ("A", "B", "C", "D"):
                clip[f"imagePrompt{letter}"] = derived.get(f"imagePrompt{letter}", "") or clip.get("imagePrompt", "")
                clip[f"backgroundId{letter}"] = derived.get(f"backgroundId{letter}", "") or clip.get("backgroundId", "")
        else:
            degraded_count += 1
            for letter in ("A", "B", "C", "D"):
                clip[f"imagePrompt{letter}"] = clip.get("imagePrompt", "")
                clip[f"backgroundId{letter}"] = clip.get("backgroundId", "")

    if degraded_count:
        logger.warning(
            "[STORYBOARD] %s - derive stage degraded %d/%d clip(s) to imagePrompt/backgroundId fallback",
            job.id, degraded_count, len(clips_by_index),
        )

    return usage


async def _generate_storyboard_with_gemini(
    job: JobDocument,
    api_key: str,
    source_text_override: str | None = None,
    continuation_context: dict | None = None,
    prompt_variant: str = "default",
    camera_feedback_block: str = "",
    character_ref_format: CharacterRefFormat | None = None,
    bound_places: list[BoundPlace] | None = None,
    first_new_place_number: int | None = None,
) -> dict:
    """
    Call Gemini API to generate storyboard.

    Args:
        job: Job document with all parameters
        api_key: Gemini API key
        source_text_override: If provided, replaces job.source_text (used for batching)
        continuation_context: If provided, injects continuation state into the prompt
        camera_feedback_block: If provided, appended after the cameraTechnique instructions
            to ask the model to rebalance the camera technique distribution on a retry.
        bound_places: Glossary places already numbered (#985). When given, the prompt
            lists those numbers and uses the location-bound sibling template; None keeps
            today's prompt byte for byte.
        first_new_place_number: First number the model may use for a place not in the
            list; required with ``bound_places``.

    Returns:
        dict with scenes and voicePrompts
    """
    _resolved_provider_id, _resolved_model = resolve_stage_llm(
        "storyboard", settings.storyboard_llm_provider,
        settings.storyboard_llm_model, getattr(job, "llm_provider", None),
    )
    provider = with_effort(get_llm_provider(_resolved_provider_id),
                           stage_effort("storyboard", _resolved_provider_id, _resolved_model))

    # Determine exact clip count — adapted_scenes takes priority, then clip_count, then target_time
    adapted_scenes_list = getattr(job, "adapted_scenes", None) or []
    is_v2 = bool(adapted_scenes_list) and _has_v2_clips(adapted_scenes_list)
    if is_v2:
        # V2: count clips directly from the clip-level data
        exact_clip_count = sum(len(scene.get("clips") or []) for scene in adapted_scenes_list)
    elif adapted_scenes_list:
        exact_clip_count = sum(s.get("estimatedClipCount", 0) for s in adapted_scenes_list)
    elif job.clip_count and job.clip_count > 0:
        exact_clip_count = job.clip_count
    else:
        # Fall back to target_time-based estimate for legacy jobs
        target_time = job.target_time or "03:00"
        parts = target_time.split(":")
        minutes = int(parts[0]) if len(parts) > 0 else 3
        seconds = int(parts[1]) if len(parts) > 1 else 0
        total_seconds = minutes * 60 + seconds
        exact_clip_count = round(total_seconds / 1.8)

    # Transformation-split accounting (#298): for V1 scenes with estimatedClipCount < 2
    # that depict a dynamic transformation, add an extra clip to the target count so the
    # before/after split the prompt demands is reflected in exact_clip_count.
    if not is_v2 and adapted_scenes_list:
        transformation_extra = sum(
            1
            for s in adapted_scenes_list
            if _is_transformation_scene(s) and (s.get("estimatedClipCount") or 0) < 2
        )
        if transformation_extra:
            logger.info(
                "[STORYBOARD] %s - transformation split: bumping exact_clip_count %d → %d "
                "(%d transformation scene(s) with estimatedClipCount < 2)",
                job.id, exact_clip_count, exact_clip_count + transformation_extra,
                transformation_extra,
            )
            exact_clip_count += transformation_extra

    detected_locations = job.detected_locations or []
    source_text = source_text_override if source_text_override is not None else (job.source_text or "")

    if bound_places is not None:
        if first_new_place_number is None:
            raise ValueError("first_new_place_number is required with bound_places")
        detected_locations_block = build_bound_locations_block(bound_places, first_new_place_number)
        free_form_template = ACTIVE_STORYBOARD_FREE_FORM_LOCATION_BOUND_PROMPT
    else:
        detected_locations_block = build_detected_locations_block(detected_locations)
        free_form_template = ACTIVE_STORYBOARD_FREE_FORM_PROMPT

    continuation_block = ""
    if continuation_context:
        char_summary_text = json.dumps(
            continuation_context.get("character_id_summary", []),
            ensure_ascii=False, indent=2
        )
        background_registry = continuation_context.get("background_registry", {})
        if background_registry:
            registry_lines = "\n".join(
                f'  "{bg_id}" → {desc}' for bg_id, desc in background_registry.items()
            )
            background_registry_block = f"""
- **기존 배경 레지스트리 (재사용 필수)**:
{registry_lines}
  위 목록의 장소와 동일한 배경이 등장하면 새 ID를 만들지 말고 해당 기존 ID를 그대로 사용하십시오.
"""
        else:
            background_registry_block = ""

        continuation_block = f"""
**[이전 배치에서 이어지는 콘티입니다 - 연속성 필수 유지]**
이 텍스트는 전체 원본의 일부입니다. 아래 이전 배치의 마지막 상태에서 자연스럽게 이어가야 합니다.

- **backgroundId 시작점**: "{continuation_context.get('last_background_id', '')}" 다음 번호부터 시작하십시오.
- **accumulatedTime 시작점**: "{continuation_context.get('last_accumulated_time', '00:00')}" 이후부터 누적 시간을 계산하십시오.
- **이전 마지막 씬 제목**: "{continuation_context.get('last_scene_title', '')}"
- **이전 씬 수**: {continuation_context.get('scene_count', 0)}개
- **캐릭터 ID 요약 (일관성 유지)**:
{char_summary_text}
{background_registry_block}"""

    if prompt_variant == "reference":
        attention_guidance = """
    4-1. story를 분석하여 시선을 끄는 주요 요소 4가지를 다음 4개 필드로 나누어 한국어로 작성하십시오. 각 필드는 반드시 비어있지 않아야 합니다.
    - **attentionDevice**: 행동 및 인물 강조 (A유형). 단순 인물명 대신 구체적인 신체 부위/디테일을 포함하십시오.
      예: "전화를 쥔 엘리사의 떨리는 손"
    - **attentionAction**: 오브젝트/인서트컷 (B유형). 핵심 소품·사물을 짧고 명확하게 작성하십시오.
      예: "전화기", "깨진 찻잔"
    - **attentionExpression**: 표정/감정 반응 (C유형). 얼굴·눈·표정 중심으로 작성하십시오.
      예: "절망한 엘리사의 눈동자"
    - **attentionMood**: 장면의 핵심 감정/무드 (D유형). 한 단어나 짧은 구로 요약하십시오.
      예: "절망", "긴장", "허탈함"
    """
    else:
        attention_guidance = """
    4-1. story를 분석하여 시각적으로 주목할 요소 4가지를 각각 아래 필드에 한국어로 출력하십시오. 반드시 유형별로 1개씩 분리하여 출력해야 합니다. **빈 문자열은 절대 금지**하며, 각 필드는 최소 2단어 이상으로 구체적으로 작성하십시오:
    - **attentionDevice**: 오브젝트/인서트컷 유형 — 장면 속 핵심 소품·사물 (예: "전화기")
    - **attentionAction**: 행동 유형 — 인물이 취하는 구체적인 동작 (예: "전화를 받는 엘리사")
    - **attentionExpression**: 감정 유형 — 인물의 감정 상태·신체 반응 (예: "절망한 엘리사의 눈동자")
    - **attentionMood**: 분위기 유형 — 장면 전체의 감정적 톤·분위기를 한 단어나 짧은 구로 (예: "절망", "긴장감", "허탈함")
    - 레거시 스타일 키(`attentionDeviceA`, `attentionActionB`, `attentionExpressionC`, `attentionMoodD`)를 쓰지 말고, 위의 표준 키 이름만 사용하십시오.
    """

    adapted_mode = bool(adapted_scenes_list)

    # Series Video Guide (#703 Part 1, injection site 1 of 2). Loaded once per job
    # and threaded to both the prompt block and the production-context resolver, so
    # the guide reaches the storyboard through exactly one read. Fail-open: a None
    # guide renders "" and this prompt is byte-identical to today's.
    series_guide = await load_series_video_guide(
        getattr(job, "series_id", None), f"[STORYBOARD] {job.id}"
    )
    series_guide_block = build_storyboard_series_guide_block(series_guide)

    # V2: build clip-spec block and translation instructions; V1: use existing adapted_scenes_block
    if is_v2:
        _adaptation_result = getattr(job, "story_adaptation_result", None) or {}
        _global_ctx = {
            "genre": getattr(job, "genre_hint", None) or _adaptation_result.get("genre"),
            "techLevel": _adaptation_result.get("techLevel"),
            "visualTheme": _adaptation_result.get("visualTheme"),
        }
        clip_spec_block = build_clip_spec_block(
            adapted_scenes_list, _global_ctx, series_guide,
            honor_shot_plan=settings.story_adaptation_shot_plan_enabled,
        )
        translation_mode_instructions = build_translation_mode_instructions()
        adapted_scenes_block = ""
        logger.info(
            "[STORYBOARD] %s - V2 clip-level mode: %d total clips across %d scenes",
            job.id, exact_clip_count, len(adapted_scenes_list),
        )
    else:
        clip_spec_block = ""
        translation_mode_instructions = ""
        adapted_scenes_block = _build_adapted_scenes_block(job)

    if job.skip_rag:
        rag_storyboard_block = ""
        logger.info(f"[STORYBOARD] RAG skipped (skip_rag=True) for job {job.id}")
    else:
        _rag_raw = await anyio.to_thread.run_sync(
            functools.partial(
                query_storyboard_examples,
                source_text[:300],
                api_key,
                genre=job.genre_hint or None,
                heldout_project_ids=settings.heldout_project_ids,
            )
        )
        rag_storyboard_block = f"{_rag_raw}\n\n" if _rag_raw else ""

    hard_categories = detect_hard_categories(source_text)
    if hard_categories:
        logger.info(
            "[STORYBOARD] %s - hard categories detected in source text: %s",
            job.id, hard_categories,
        )

    cinematic_palette_block = _build_cinematic_palette_block(job)
    character_appearances_block = format_character_appearances_block(job.character_appearances)

    two_stage_derive = settings.storyboard_two_stage_enabled
    common_rules = settings.common_prompt_rules_enabled  # #977: read once per job

    # Original quoted lines (#938): the tagged source has lost each speaker's own names
    # and particles, so the model copies dialogue from these. Fail-open.
    original_dialogue_lines = await load_original_dialogue_lines(
        job.project_id, source_text, f"[STORYBOARD] Job {job.id}"
    )

    prompt = free_form_template.render(
        job=job,
        source_text=source_text,
        exact_clip_count=exact_clip_count,
        adapted_mode=adapted_mode,
        attention_guidance=attention_guidance,
        detected_locations_block=detected_locations_block,
        continuation_block=continuation_block,
        rag_storyboard_block=rag_storyboard_block,
        adapted_scenes_block=adapted_scenes_block,
        clip_spec_block=clip_spec_block,
        translation_mode_instructions=translation_mode_instructions,
        camera_feedback_block=camera_feedback_block,
        cinematic_palette_block=cinematic_palette_block,
        character_appearances_block=character_appearances_block,
        two_stage_derive=two_stage_derive,
        series_guide_block=series_guide_block,
        original_dialogue_lines=original_dialogue_lines,
        common_rules=common_rules,
        character_ref_format=character_ref_format,
    )
    result, usage_metadata = await provider.generate_structured(
        _resolved_model,
        prompt,
        STORYBOARD_CREATIVE_SCHEMA if two_stage_derive else STORYBOARD_RESPONSE_SCHEMA,
        api_key=api_key,
        max_output_tokens=resolve_max_output_tokens(_resolved_model, 65536),
        meta={
            "stage": "storyboard_free_form",
            "prompt_version": free_form_template.version,
            "common_rules": common_rules,
            **_char_ref_meta(character_ref_format, common_rules),
        },
    )
    try:
        await record_prompt_call(
            get_job_queue_service(), job.id,
            free_form_template, _resolved_model,
        )
    except Exception:
        logger.warning(f"Failed to record prompt provenance for job {job.id}", exc_info=True)
    if two_stage_derive:
        derive_usage = await _derive_clip_variants(result, job, api_key, character_ref_format)
        usage_metadata = _merge_usage(usage_metadata, derive_usage)
    _postprocess_storyboard_result(result)
    if is_v2:
        _attach_direction_rule_trace(result, adapted_scenes_list)
    result["_exactClipCount"] = exact_clip_count
    return result, usage_metadata


def _attach_direction_rule_trace(result: dict, adapted_scenes: list[dict]) -> None:
    """Stamp `directionRuleIds` onto every clip the model tagged with a `patternBeat`
    (#813 3/3) — the record of which Layer-1 rule produced that shot.

    Joined by scene position: the model is told the scene count and order and is not
    asked to echo the pattern id back, since it is not a trustworthy id carrier. All
    tagged clips in a scene take that scene's pattern, so the clip axis is not joined
    and the transformation-scene clip-count divergence that
    `build_clip_narrative_lookup` guards against does not reach here.

    The *scene* axis can still diverge if the model merges or drops a scene, and then
    every scene after the divergence would be stamped with a neighbour's pattern. A
    wrong rule id is worse than a missing one — the whole point of this field is a
    trace you can trust — so a scene-count mismatch skips the trace entirely, the same
    "skip rather than mis-join" rule `build_clip_narrative_lookup` applies to its axis.

    A clip whose scene has no resolvable pattern, or which the model left untagged,
    is unchanged.
    """
    result_scenes = result.get("scenes", [])
    if len(result_scenes) != len(adapted_scenes):
        logger.warning(
            "[STORYBOARD] direction rule trace skipped: %d result scenes vs %d adapted "
            "scenes — positional join unsafe",
            len(result_scenes), len(adapted_scenes),
        )
        return
    for scene_idx, scene in enumerate(result_scenes):
        pattern_id = adapted_scenes[scene_idx].get("directionPatternId")
        if not pattern_id or not get_pattern(pattern_id):
            continue
        for clip in scene.get("clips", []):
            if clip.get("patternBeat"):
                clip["directionRuleIds"] = [pattern_id]


def _postprocess_storyboard_result(result: dict) -> None:
    """Apply prompt suffixes, background ID appending, and normalization to all clips in-place."""
    # Debug: log attention field presence on the first clip
    first_scene = result.get("scenes", [{}])[0] if result.get("scenes") else {}
    first_clip = first_scene.get("clips", [{}])[0] if first_scene.get("clips") else {}
    logger.debug(
        "[STORYBOARD] First clip attention fields — "
        "attentionDevice=%r, attentionAction=%r, attentionExpression=%r, attentionMood=%r | "
        "imagePromptA present=%s, imagePromptB present=%s, imagePromptC present=%s, imagePromptD present=%s",
        first_clip.get("attentionDevice", ""),
        first_clip.get("attentionAction", ""),
        first_clip.get("attentionExpression", ""),
        first_clip.get("attentionMood", ""),
        bool(first_clip.get("imagePromptA")),
        bool(first_clip.get("imagePromptB")),
        bool(first_clip.get("imagePromptC")),
        bool(first_clip.get("imagePromptD")),
    )

    # #938: warn-only check for glossary IDs left in the fields TTS reads aloud.
    leaking = annotate_glossary_id_leaks(result.get("scenes", []), _TTS_TEXT_FIELDS)
    logger.info(
        "[STORYBOARD] glossary-ID leaks in dialogue/narration: %d of %d clips",
        leaking, sum(len(sc.get("clips") or []) for sc in result.get("scenes", [])),
    )

    # Conflict splits mint slug keys, not numbers — the registry numbers them in
    # `_normalize_background_ids` downstream (#769 B1-b). See that function.
    fixed_count = _fix_background_id_conflicts(result)
    if fixed_count:
        logger.info("[STORYBOARD] Fixed %d background ID conflict(s).", fixed_count)

    attention_filled = 0
    attention_empty = 0
    for scene in result.get("scenes", []):
        for clip in scene.get("clips", []):
            _normalize_attention_fields(clip)

            clip["imagePrompt"] = _append_suffix(clip.get("imagePrompt", ""))

            raw = (clip.get("pixAiPrompt") or "").strip()
            clip["pixAiPrompt"] = f"{raw}, {PIXAI_PROMPT_SUFFIX}" if raw else PIXAI_PROMPT_SUFFIX

            for letter in ("A", "B", "C", "D"):
                val = clip.get(f"imagePrompt{letter}", "")
                if val:
                    val = _append_suffix(val)
                    clip[f"imagePrompt{letter}"] = val

            filled = sum(1 for f in ("attentionDevice", "attentionAction", "attentionExpression", "attentionMood") if clip.get(f))
            if filled == 4:
                attention_filled += 1
            else:
                attention_empty += 1

    total_clips = attention_filled + attention_empty
    logger.info(
        "[STORYBOARD] Attention fields coverage: %d/%d clips have all 4 fields populated (%d missing)",
        attention_filled, total_clips, attention_empty,
    )


async def _generate_trailer_storyboard_with_gemini(
    job: JobDocument,
    api_key: str,
    camera_feedback_block: str = "",
    character_ref_format: CharacterRefFormat | None = None,
) -> tuple[dict, object]:
    """
    Generate a non-sequential trailer storyboard where each trailer script line
    anchors one scene. Scenes are ordered by the trailer script's dramatic arc,
    not the source text's chronological order.

    Args:
        camera_feedback_block: If provided, appended after the cameraTechnique
            instructions to ask the model to rebalance the camera technique
            distribution on a retry (only applies to the single-call path).
    """
    _resolved_provider_id, _resolved_model = resolve_stage_llm(
        "storyboard", settings.storyboard_llm_provider,
        settings.storyboard_llm_model, getattr(job, "llm_provider", None),
    )
    provider = with_effort(get_llm_provider(_resolved_provider_id),
                           stage_effort("storyboard", _resolved_provider_id, _resolved_model))

    exact_clip_count = job.clip_count if (job.clip_count and job.clip_count > 0) else 95
    common_rules = settings.common_prompt_rules_enabled  # #977: read once per job

    # #938: the original is read once per job, then matched against each batch's text.
    trailer_log_prefix = f"[STORYBOARD] Job {job.id}"
    original_text = await load_original_text(job.project_id, trailer_log_prefix)

    # Parse trailer script lines to determine scene structure
    trailer_lines_raw: list[str] = []
    try:
        parsed = json.loads(job.selected_trailer_script or "[]")
        if isinstance(parsed, list):
            trailer_lines_raw = [str(line) for line in parsed if str(line).strip()]
    except (json.JSONDecodeError, TypeError):
        pass

    num_trailer_lines = len(trailer_lines_raw)
    clips_per_scene = max(1, round(exact_clip_count / num_trailer_lines)) if num_trailer_lines else 5
    trailer_script_text = "\n".join(
        f"{i + 1}. {line}" for i, line in enumerate(trailer_lines_raw)
    )

    source_text = job.source_text or ""

    cinematic_palette_block = _build_cinematic_palette_block(job)
    adapted_scenes_block = _build_adapted_scenes_block(job)

    import functools
    import anyio
    _rag_raw_trailer = await anyio.to_thread.run_sync(
        functools.partial(
            query_storyboard_examples,
            source_text[:300],
            api_key,
            genre=job.genre_hint or None,
            heldout_project_ids=settings.heldout_project_ids,
        )
    )
    rag_storyboard_block_trailer = f"{_rag_raw_trailer}\n\n" if _rag_raw_trailer else ""

    panel_count = len(re.findall(r'\[PANEL \d+\]', source_text))
    character_appearances_block = format_character_appearances_block(job.character_appearances)

    # Single-call path: small source or a degenerate trailer (0/1 lines).
    if panel_count <= BATCH_SIZE or num_trailer_lines <= 1:
        hard_categories = detect_hard_categories(source_text)
        if hard_categories:
            logger.info(
                "[STORYBOARD] %s - hard categories detected in source text: %s",
                job.id, hard_categories,
            )

        prompt = ACTIVE_STORYBOARD_TRAILER_PROMPT.render(
            job=job,
            source_text=source_text,
            exact_clip_count=exact_clip_count,
            num_trailer_lines=num_trailer_lines,
            clips_per_scene=clips_per_scene,
            trailer_script_text=trailer_script_text,
            cinematic_palette_block=cinematic_palette_block,
            adapted_scenes_block=adapted_scenes_block,
            rag_storyboard_block_trailer=rag_storyboard_block_trailer,
            camera_feedback_block=camera_feedback_block,
            character_appearances_block=character_appearances_block,
            original_dialogue_lines=recover_original_lines(
                original_text, source_text, trailer_log_prefix
            ),
            common_rules=common_rules,
            character_ref_format=character_ref_format,
        )

        result, usage_metadata = await provider.generate_structured(
            _resolved_model,
            prompt,
            STORYBOARD_RESPONSE_SCHEMA,
            api_key=api_key,
            max_output_tokens=resolve_max_output_tokens(_resolved_model, 65536),
            meta={
                "stage": "storyboard_trailer",
                "prompt_version": ACTIVE_STORYBOARD_TRAILER_PROMPT.version,
                "common_rules": common_rules,
                **_char_ref_meta(character_ref_format, common_rules),
            },
        )
        try:
            await record_prompt_call(
                get_job_queue_service(), job.id,
                ACTIVE_STORYBOARD_TRAILER_PROMPT, _resolved_model,
            )
        except Exception:
            logger.warning(f"Failed to record prompt provenance for job {job.id}", exc_info=True)
        _postprocess_storyboard_result(result)
        result["_exactClipCount"] = exact_clip_count
        logger.info(
            "[STORYBOARD-TRAILER] Generated %d scenes (expected %d trailer lines)",
            len(result.get("scenes", [])),
            num_trailer_lines,
        )
        return result, usage_metadata

    # Batch path: large source + >=2 trailer lines. Partition the trailer lines
    # into contiguous groups and give each group its chronological source slice.
    source_batches = _split_source_into_batches(source_text, BATCH_SIZE)
    num_batches = len(source_batches)

    logger.info(
        "[STORYBOARD-TRAILER] Batching %d panels / %d trailer lines into %d source batches",
        panel_count, num_trailer_lines, num_batches,
    )

    total_usage_input = 0
    total_usage_output = 0
    total_usage_thinking = 0
    group_results: list[dict] = []

    for g in range(num_batches):
        start = round(g * num_trailer_lines / num_batches)
        end = round((g + 1) * num_trailer_lines / num_batches)
        group_lines = trailer_lines_raw[start:end]
        if not group_lines:
            continue

        group_num_lines = len(group_lines)
        group_trailer_script_text = "\n".join(
            f"{i + 1}. {line}" for i, line in enumerate(group_lines)
        )

        hard_categories = detect_hard_categories(source_batches[g])
        if hard_categories:
            logger.info(
                "[STORYBOARD] %s - hard categories detected in source text: %s",
                job.id, hard_categories,
            )

        prompt = ACTIVE_STORYBOARD_TRAILER_PROMPT.render(
            job=job,
            source_text=source_batches[g],
            exact_clip_count=exact_clip_count,
            num_trailer_lines=group_num_lines,
            clips_per_scene=clips_per_scene,
            trailer_script_text=group_trailer_script_text,
            cinematic_palette_block=cinematic_palette_block,
            adapted_scenes_block=adapted_scenes_block,
            rag_storyboard_block_trailer=rag_storyboard_block_trailer,
            character_appearances_block=character_appearances_block,
            original_dialogue_lines=recover_original_lines(
                original_text, source_batches[g], trailer_log_prefix
            ),
            common_rules=common_rules,
            character_ref_format=character_ref_format,
        )

        group_result, usage = await provider.generate_structured(
            _resolved_model,
            prompt,
            STORYBOARD_RESPONSE_SCHEMA,
            api_key=api_key,
            max_output_tokens=resolve_max_output_tokens(_resolved_model, 65536),
            meta={
                "stage": "storyboard_trailer",
                "prompt_version": ACTIVE_STORYBOARD_TRAILER_PROMPT.version,
                "common_rules": common_rules,
                **_char_ref_meta(character_ref_format, common_rules),
            },
        )
        total_usage_input += usage.input_tokens
        total_usage_output += usage.output_tokens
        total_usage_thinking += usage.thinking_tokens
        try:
            await record_prompt_call(
                get_job_queue_service(), job.id,
                ACTIVE_STORYBOARD_TRAILER_PROMPT, _resolved_model,
            )
        except Exception:
            logger.warning(f"Failed to record prompt provenance for job {job.id}", exc_info=True)
        group_results.append(group_result)

    result = _merge_batch_results(group_results)
    _postprocess_storyboard_result(result)
    result["_exactClipCount"] = exact_clip_count
    logger.info(
        "[STORYBOARD-TRAILER] Generated %d scenes across %d batches (expected %d trailer lines)",
        len(result.get("scenes", [])),
        num_batches,
        num_trailer_lines,
    )
    usage_metadata = Usage(
        input_tokens=total_usage_input,
        output_tokens=total_usage_output,
        total_tokens=total_usage_input + total_usage_output + total_usage_thinking,
        thinking_tokens=total_usage_thinking,
    )
    return result, usage_metadata


async def process_storyboard_reference(
    job_id: str,
    custom_api_key: str | None = None,
    worker_id: str = "worker-1",
) -> dict:
    """Storyboard handler using reference-style attention prompting for A/B comparison."""
    return await process_storyboard(
        job_id=job_id,
        custom_api_key=custom_api_key,
        worker_id=worker_id,
        prompt_variant="reference",
    )


async def _save_storyboard(
    project_id: str,
    result: dict,
    job_id: str,
) -> None:
    """
    Save storyboard results to Firestore.

    Args:
        project_id: The project ID
        result: Storyboard generation result
        job_id: The job ID
    """
    from app.services.firestore import get_id_converter_service, get_storyboard_service

    # Stamp the glossary the storyboard was built from (#771 B2-c) so the frontend
    # can tell a re-scouted glossary has moved on from this storyboard.
    glossary_version: int | None = None
    try:
        glossary_version = await get_id_converter_service().get_glossary_version(project_id)
    except Exception:
        logger.warning(
            f"Failed to read glossary version for project {project_id}", exc_info=True
        )

    storyboard_service = get_storyboard_service()
    await storyboard_service.save_storyboard(
        project_id=project_id,
        scenes=result.get("scenes", []),
        voice_prompts=result.get("voicePrompts", []),
        character_id_summary=result.get("characterIdSummary", []),
        genre=result.get("genre", ""),
        job_id=job_id,
        glossary_version=glossary_version,
        llm_provider=result.get("llmProvider"),
        llm_model=result.get("llmModel"),
    )
