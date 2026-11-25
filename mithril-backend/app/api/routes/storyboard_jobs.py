"""Storyboard generation job management API endpoints."""

import json
import logging
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Query, status
from google import genai
from google.genai import types
from pydantic import BaseModel

from app.api.deps import AuthenticatedUser
from app.config import get_settings
from app.models.job import (
    JobDocument,
    JobError,
    JobStatus,
    JobSubmitResponse,
    JobType,
    StoryboardCharacterIdSummary,
    StoryboardClip,
    StoryboardJobSubmitRequest,
    StoryboardJobStatusResponse,
    StoryboardScene,
    StoryboardVoicePrompt,
)
from app.services.firestore import get_job_queue_service
from app.services.monitoring import warn_locations_source
from app.workers.tasks import process_storyboard_job, process_storyboard_reference_job

logger = logging.getLogger(__name__)
settings = get_settings()

TRAILER_OPTIONS_MODEL = "gemini-3.8-flash"
TRAILER_JUDGE_MODEL = "gemini-3.5-flash-lite"
JUDGE_FLAG_THRESHOLD = 3.0   # avg score below this triggers regen
MAX_REGEN_ATTEMPTS = 1

TRAILER_OPTIONS_PROMPT_TEMPLATE = """다음 웹소설 텍스트를 기반으로 트레일러 더빙 스크립트 옵션 3가지를 생성해주세요.

{adapted_scenes_block}옵션 1: Input 텍스트상 chronological 흐름을 따라가되, 긴박함/초조 -> 일상 -> 긴박함/초조 이렇게 alternate 하는식으로 대사, 나레이션 발췌해서 Reel 형식으로 발췌기반 출력해줘. 초반에 일상적인 부분에서, '나중에 비극으로 변할' 현재 행복한 장면, 사망 플래그 혹은 비극 플래그가 되는 대사/나레이션 발췌일수록 좋음.
옵션 2: 대사 및 나레이션 중 "왜 이런 말을 하지?" "왜 이런 행동을 하지"? 등 상식과 도덕 선에서 수용하거나 이해하기 어려운 대사/나레이션을 Highlight Reel 형식으로 발췌
옵션 3: 주인공이 독백하는 스크립트 형식, 감정의 변화가 명확하며 끝에가서 더는 가만히 있지 않겠다, 바꾸겠다, 뭐 하겠다는 결의가 마무리부분에서 표출되어야 함. 그리고 주인공이 누군지 정도는 시청자에게 정보적으로 제공되어야함.

**[CRITICAL: 카피라이팅 페르소나 — 나레이션/독백 라인]**
이 스크립트는 더빙 트레일러를 위한 카피라이팅 결과물입니다. 다음 규칙을 반드시 준수하십시오:

- **독백(monologue) 라인 — 카피라이팅 방식으로 작성:**
  - `캐릭터이름(독백):` 형식의 나레이션/독백 라인은 원본 텍스트를 그대로 발췌하지 마십시오.
  - 짧고 강렬한 트레일러 카피로 **새로 써야** 합니다 — "귀에 꽂히는" 한 문장, 시청자의 감정을 한 방에 관통하는 임팩트 있는 표현.
  - 씬 묘사("~한 장면에서", "~가 일어났다", "~를 보며" 등 시각적 설명)는 절대 포함하지 마십시오. 더빙 카피는 감정과 의지의 언어이지, 화면 설명이 아닙니다.
  - 예: ❌ "그 순간 성벽이 무너지는 것을 보며 그는 절망했다." → ✅ "모든 것이 무너지던 그 날, 나는 살아남았다."

- **대사(dialogue) 라인 — 원본 충실 발췌:**
  - `캐릭터이름:` 형식의 캐릭터 대사 라인은 원본 텍스트에서 충실하게 발췌하십시오.
  - 발화자가 실제로 한 말을 임의로 수정하거나 재창작하지 마십시오.

- **중복/반복 표현 금지:**
  - 하나의 옵션 내에서 유사한 어구, 동일한 감정 표현, 반복되는 단어 패턴이 여러 라인에 걸쳐 등장하지 않도록 하십시오.
  - 각 라인은 독립적으로 읽혔을 때도 신선하고 고유한 임팩트를 가져야 합니다.

**[CRITICAL: 전체 텍스트 분석 및 캐릭터 반영 규칙]**
- 제공된 원본 텍스트 전체(처음부터 끝까지)를 반드시 모두 읽고 분석하십시오. 초반부(예: 1~2화) 내용에만 편중되지 않도록 주의하며, 중후반부의 핵심 사건과 대사도 트레일러에 골고루 발췌해야 합니다.
- 텍스트 내에서 2번 이상 등장하거나 서사에 영향을 미치는 조연 및 주요 캐릭터들을 절대 임의로 누락하지 마십시오. 다양한 인물들의 대사와 시점이 트레일러 스크립트에 고르게 반영되도록 구성하십시오.

**[CRITICAL: 스크립트 분량 및 분할 규칙]**
- 각 옵션의 전체 길이는 영상으로 제작했을 때 약 1분 15초(75초) 분량이 되어야 합니다.
- 각 대사/나레이션 라인(배열의 한 요소)은 영상에서 약 4초 길이의 한 클립에 해당한다고 가정하십시오.
- 따라서 1분 15초 분량을 채우기 위해 각 옵션당 약 18~20개의 라인(배열 요소)이 생성되어야 합니다.
- 하나의 긴 대사나 나레이션이 있다면, 4초 분량(읽는 속도 기준)에 맞게 여러 개의 라인(배열 요소)으로 쪼개어 분리하십시오.

**[CRITICAL: 스크립트 출력 형식 규칙]**
- 각 대사 및 나레이션은 반드시 개별 문자열(배열의 요소)로 분리되어야 하며, 화면에 출력될 때 줄바꿈으로 구분될 수 있도록 해야 합니다.
- 각 대사/나레이션은 반드시 누가 말하는지, 어떤 감정/톤으로 말하는지 명시하는 다음 형식을 엄격히 따라야 합니다:
  캐릭터이름: [감정/톤] 대사 내용
  캐릭터이름(독백): [감정/톤] 독백 내용
- 예시:
  레온: [울먹이며] 어마어마, 왜 저를 나으셨습니까?
  엘리사(독백): [슬프게] 왜 이렇게 돼 버린걸까?

각 옵션마다, 다음 3개의 무음 화면 스크립트 라인이 반드시 포함되어야 합니다:
- [무음] Revell 회사로고 기입화면
- [무음] 원작 작가 크레딧 기입화면
- [무음] 작품로고 타이틀 화면

원본 텍스트:
---
{source_text}
---
"""

TRAILER_JUDGE_PROMPT_TEMPLATE = """You are a quality judge for Korean dubbing trailer scripts. Score the following script on four dimensions, each from 1 to 5.

**Script lines to evaluate:**
{script_lines}

**Source text (first 3000 chars for fidelity reference):**
{source_text}

**Scoring dimensions:**

1. scene_description_free (1–5):
   Do monologue/narration lines (캐릭터이름(독백): format) avoid scene descriptions (e.g. "~한 장면에서", "~가 일어났다", "~를 보며")?
   5 = no scene descriptions at all; 1 = most monologue lines are scene descriptions.

2. copywriting_style (1–5):
   Are monologue lines short, punchy, "sticks in the ear" trailer copy rather than verbose extractions?
   5 = every monologue line is concise and impactful; 1 = all monologue lines are verbose or lifted verbatim from prose.

3. dialogue_fidelity (1–5):
   Do character dialogue lines (캐릭터이름: format, NOT 독백) faithfully reflect something plausible from the source text?
   5 = all dialogue is clearly grounded in the source; 1 = dialogue is clearly invented with no source basis.

4. no_repetition (1–5):
   How unique is each line across the entire script?
   5 = every line is distinct in phrasing and emotional beat; 1 = many near-duplicate phrases or repeated emotional beats.

Return a JSON object with integer scores for each dimension plus a single-line English critique summarising the main issue (or "Looks good." if no major issues).
"""

TRAILER_JUDGE_RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "scene_description_free": {"type": "INTEGER"},
        "copywriting_style": {"type": "INTEGER"},
        "dialogue_fidelity": {"type": "INTEGER"},
        "no_repetition": {"type": "INTEGER"},
        "critique": {"type": "STRING"},
    },
    "required": [
        "scene_description_free",
        "copywriting_style",
        "dialogue_fidelity",
        "no_repetition",
        "critique",
    ],
}

TRAILER_OPTIONS_RESPONSE_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "id": {"type": "INTEGER"},
            "title": {"type": "STRING"},
            "script": {
                "type": "ARRAY",
                "items": {"type": "STRING"},
            },
        },
        "required": ["id", "title", "script"],
    },
}


class GenerateTrailerOptionsRequest(BaseModel):
    source_text: str
    project_id: str = ""
    adapted_scenes: list[dict] = []  # From StoryAdaptation stage: [{sceneTitle, hookType, narrativeBeat, ...}]


def _build_adapted_scenes_seed(adapted_scenes: list[dict]) -> str:
    """Build an adapted scenes context block to seed trailer option generation."""
    if not adapted_scenes:
        return ""

    lines = [
        "**[스토리 각색 결과 — 트레일러 스크립트 선택의 기준]**",
        "아래는 이미 각색된 씬 목록입니다. 트레일러 스크립트를 구성할 때 반드시 이 씬들의 hookType과 narrativeBeat를 기준으로 삼아야 합니다.",
        "각 씬의 hookType이 제시하는 감정적 훅과 narrativeBeat가 묘사하는 서사적 순간에 해당하는 대사/나레이션을 원본 텍스트에서 발췌하십시오.",
        "씬 순서와 감정 흐름은 반드시 반영되어야 합니다 — 트레일러 스크립트 전체에 걸쳐 아래 씬들의 아크가 느껴져야 합니다.",
        "",
    ]
    for i, scene in enumerate(adapted_scenes, 1):
        title = scene.get("sceneTitle", "")
        hook = scene.get("hookType", "")
        beat = scene.get("narrativeBeat", "")
        key_dialogue = scene.get("keyDialogue", "")
        clip_count = scene.get("estimatedClipCount", "")
        line = f"씬 {i}: {title} [{hook}]"
        if beat:
            line += f" — {beat}"
        if clip_count:
            line += f" (약 {clip_count}클립)"
        lines.append(line)
        if key_dialogue:
            lines.append(f"  → 핵심 대사/나레이션 힌트: {key_dialogue}")

    lines.append("")
    return "\n".join(lines) + "\n\n"


async def _judge_trailer_option(client: genai.Client, option: dict, source_text: str) -> dict:
    """Call the rubric LLM judge for a single trailer option.

    Returns a scores dict with keys:
        scene_description_free, copywriting_style, dialogue_fidelity, no_repetition, critique

    Never raises — on any failure returns default all-3 scores so judging stays non-blocking.
    """
    _default = {
        "scene_description_free": 3,
        "copywriting_style": 3,
        "dialogue_fidelity": 3,
        "no_repetition": 3,
        "critique": "Judge call failed",
    }
    try:
        script_lines = "\n".join(option.get("script", []))
        prompt = TRAILER_JUDGE_PROMPT_TEMPLATE.format(
            script_lines=script_lines,
            source_text=source_text[:3000],
        )
        response = await client.aio.models.generate_content(
            model=TRAILER_JUDGE_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=TRAILER_JUDGE_RESPONSE_SCHEMA,
            ),
        )
        response_text = response.text.strip() if response.text else ""
        if not response_text:
            logger.warning(f"[TRAILER-JUDGE] Empty response for option id={option.get('id')}")
            return _default
        return json.loads(response_text)
    except Exception as exc:
        logger.warning(f"[TRAILER-JUDGE] Judge call failed for option id={option.get('id')}: {exc}")
        return _default


router = APIRouter(prefix="/storyboard-jobs", tags=["storyboard-jobs"])


@router.post("/generate-trailer-options")
async def generate_trailer_options(
    request: GenerateTrailerOptionsRequest,
    user: AuthenticatedUser,
) -> list[dict]:
    """
    Generate 3 trailer dubbing script options from source text.

    Each option contains a list of script lines in the format:
    - Dialogue: `캐릭터명: [감정] 대사`
    - Monologue: `캐릭터명(독백): [감정] 대사`
    """
    if not settings.gemini_api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Gemini API key not configured",
        )

    adapted_scenes_block = _build_adapted_scenes_seed(request.adapted_scenes)
    prompt = TRAILER_OPTIONS_PROMPT_TEMPLATE.format(
        source_text=request.source_text,
        adapted_scenes_block=adapted_scenes_block,
    )
    client = genai.Client(api_key=settings.gemini_api_key)

    try:
        response = await client.aio.models.generate_content(
            model=TRAILER_OPTIONS_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=TRAILER_OPTIONS_RESPONSE_SCHEMA,
                max_output_tokens=16384,
            ),
        )
    except Exception as e:
        logger.exception(f"[TRAILER-OPTIONS] Gemini call failed for user {user.uid}: {e}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to generate trailer options: {e}",
        )

    response_text = response.text.strip() if response.text else ""
    if not response_text:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Empty response from Gemini API",
        )

    try:
        result = json.loads(response_text)
    except json.JSONDecodeError as e:
        logger.error(f"[TRAILER-OPTIONS] Invalid JSON from Gemini: {e}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Invalid JSON response from Gemini API",
        )

    logger.info(f"[TRAILER-OPTIONS] Generated {len(result)} options for user {user.uid}")

    # --- Rubric LLM-as-judge pass ---
    async def _judge_and_attach(options: list[dict]) -> list[dict]:
        judged = []
        for option in options:
            scores = await _judge_trailer_option(client, option, request.source_text)
            avg = sum([
                scores["scene_description_free"],
                scores["copywriting_style"],
                scores["dialogue_fidelity"],
                scores["no_repetition"],
            ]) / 4
            option["rubric_scores"] = scores
            option["rubric_avg"] = round(avg, 2)
            option["flagged"] = avg < JUDGE_FLAG_THRESHOLD
            logger.info(
                f"[TRAILER-JUDGE] option id={option.get('id')} avg={option['rubric_avg']} "
                f"flagged={option['flagged']} critique={scores.get('critique', '')!r}"
            )
            judged.append(option)
        return judged

    judged_options = await _judge_and_attach(result)

    # Bounded regen: if any option is flagged, make one more Gemini call (hard cap MAX_REGEN_ATTEMPTS=1)
    if any(o["flagged"] for o in judged_options):
        flagged_ids = [o.get("id") for o in judged_options if o["flagged"]]
        logger.info(f"[TRAILER-JUDGE] Flagged options {flagged_ids} — triggering one regen pass")
        try:
            regen_response = await client.aio.models.generate_content(
                model=TRAILER_OPTIONS_MODEL,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=TRAILER_OPTIONS_RESPONSE_SCHEMA,
                    max_output_tokens=16384,
                ),
            )
            regen_text = regen_response.text.strip() if regen_response.text else ""
            if regen_text:
                regen_result = json.loads(regen_text)
                # Re-judge the regenerated set and replace judged_options entirely
                judged_options = await _judge_and_attach(regen_result)
                logger.info(f"[TRAILER-JUDGE] Regen complete — {len(judged_options)} options re-judged")
            else:
                logger.warning("[TRAILER-JUDGE] Regen returned empty response — keeping original judged options")
        except Exception as regen_exc:
            logger.warning(f"[TRAILER-JUDGE] Regen call failed: {regen_exc} — keeping original judged options")

    return judged_options


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_storyboard_job(
    request: StoryboardJobSubmitRequest,
    user: AuthenticatedUser,
    x_correlation_id: str | None = Header(default=None),
) -> JobSubmitResponse:
    """
    Submit a storyboard generation job.

    Generates a storyboard with scenes, clips, and voice prompts from source text.
    The job will be queued for processing by background workers.
    """
    # Use header as fallback if correlation_id was not in the request body
    if not request.correlation_id and x_correlation_id:
        request.correlation_id = x_correlation_id

    logger.info(f"[STORYBOARD-API] ========== Received storyboard job ==========")
    logger.info(f"[STORYBOARD-API] User: {user.uid}, Project: {request.project_id}")
    logger.info(f"[STORYBOARD-API] Text length: {len(request.source_text)} chars")
    logger.info(f"[STORYBOARD-API] Target time: {request.target_time}")
    logger.info(f"[STORYBOARD-API] Part index: {request.part_index}")
    logger.info(f"[STORYBOARD-API] Has custom API key: {bool(request.api_key)}")
    logger.info(f"[STORYBOARD-API] Correlation ID: {request.correlation_id}")

    job_queue_service = get_job_queue_service()

    # Create job in Firestore
    logger.debug(f"[STORYBOARD-API] Creating storyboard job in Firestore...")
    job = await job_queue_service.create_storyboard_job(request, user.uid)
    logger.info(f"[STORYBOARD-API] Job created: {job.id}")
    warn_locations_source(request.project_id, job.id, request.locations_source)

    # Queue for processing (pass API key through task queue, not stored in DB)
    logger.debug(f"[STORYBOARD-API] Queuing job {job.id} for processing...")
    await process_storyboard_job.kiq(job.id, request.api_key)
    logger.info(f"[STORYBOARD-API] Job {job.id} queued successfully")

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


@router.post("/submit-reference", response_model=JobSubmitResponse)
async def submit_storyboard_reference_job(
    request: StoryboardJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """
    Submit a storyboard generation job using the reference-style prompt variant.

    This is intended for A/B comparison against the default `/submit` pipeline.
    """
    logger.info(f"[STORYBOARD-API-REF] ========== Received storyboard reference job ==========")
    logger.info(f"[STORYBOARD-API-REF] User: {user.uid}, Project: {request.project_id}")
    logger.info(f"[STORYBOARD-API-REF] Text length: {len(request.source_text)} chars")
    logger.info(f"[STORYBOARD-API-REF] Target time: {request.target_time}")
    logger.info(f"[STORYBOARD-API-REF] Part index: {request.part_index}")
    logger.info(f"[STORYBOARD-API-REF] Has custom API key: {bool(request.api_key)}")

    job_queue_service = get_job_queue_service()
    job = await job_queue_service.create_storyboard_job(request, user.uid)
    logger.info(f"[STORYBOARD-API-REF] Job created: {job.id}")

    await process_storyboard_reference_job.kiq(job.id, request.api_key)
    logger.info(f"[STORYBOARD-API-REF] Job {job.id} queued successfully")

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


@router.get("/{job_id}/status", response_model=StoryboardJobStatusResponse)
async def get_storyboard_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> StoryboardJobStatusResponse:
    """
    Get the current status of a storyboard generation job.

    Returns detailed status including progress, scenes, clips, voice prompts,
    and error information (if failed).
    """
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    # Verify this is a storyboard job
    if job.type != JobType.STORYBOARD:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not a storyboard job",
        )

    # Verify user owns this job
    if job.user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this job",
        )

    # Build error object if job has error
    error = None
    if job.error_code:
        error = JobError(
            code=job.error_code,
            message=job.error_message or "Unknown error",
            retryable=job.error_retryable or False,
        )

    # Convert storyboard_result to typed objects
    scenes = None
    voice_prompts = None
    character_id_summary = None
    genre = None
    scene_count = None
    clip_count = None

    if job.storyboard_result:
        result = job.storyboard_result
        if "scenes" in result:
            scenes = [
                StoryboardScene(
                    sceneTitle=s.get("sceneTitle", ""),
                    clips=[StoryboardClip(**c) for c in s.get("clips", [])],
                )
                for s in result["scenes"]
            ]
            scene_count = len(scenes)
            clip_count = sum(len(s.clips) for s in scenes)

        if "voicePrompts" in result:
            voice_prompts = [
                StoryboardVoicePrompt(**vp)
                for vp in result["voicePrompts"]
            ]

        if "characterIdSummary" in result:
            character_id_summary = [
                StoryboardCharacterIdSummary(**c)
                for c in result["characterIdSummary"]
            ]

        genre = result.get("genre")

    return StoryboardJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        scenes=scenes,
        voice_prompts=voice_prompts,
        character_id_summary=character_id_summary,
        genre=genre,
        scene_count=scene_count,
        clip_count=clip_count,
        qa_report=job.qa_report,
        prompt_engine_version=job.prompt_engine_version,
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel")
async def cancel_storyboard_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """
    Request cancellation of a storyboard generation job.

    The job will be cancelled if still in progress.
    Jobs that have already completed or failed cannot be cancelled.
    """
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    # Verify this is a storyboard job
    if job.type != JobType.STORYBOARD:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not a storyboard job",
        )

    # Verify user owns this job
    if job.user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this job",
        )

    # Request cancellation
    cancelled = await job_queue_service.mark_cancellation_requested(job_id)

    if not cancelled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Job {job_id} cannot be cancelled (status: {job.status.value})",
        )

    logger.info(f"Cancellation requested for storyboard job {job_id} by user {user.uid}")

    return {
        "job_id": job_id,
        "message": "Cancellation requested",
        "previous_status": job.status.value,
    }


@router.get("/project/{project_id}", response_model=list[StoryboardJobStatusResponse])
async def get_project_storyboard_jobs(
    project_id: str,
    user: AuthenticatedUser,
    status_filter: Annotated[list[str] | None, Query(alias="status")] = None,
    limit: int = Query(default=50, le=100),
) -> list[StoryboardJobStatusResponse]:
    """
    Get all storyboard generation jobs for a project.

    Optionally filter by status.
    """
    job_queue_service = get_job_queue_service()

    # Convert status strings to enum
    status_enums = None
    if status_filter:
        try:
            status_enums = [JobStatus(s) for s in status_filter]
        except ValueError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid status filter: {e}",
            )

    # Get jobs from Firestore
    db = job_queue_service.db
    query = (
        db.collection(job_queue_service.COLLECTION)
        .where("project_id", "==", project_id)
        .where("type", "==", JobType.STORYBOARD.value)
    )

    if status_enums:
        status_values = [s.value for s in status_enums]
        query = query.where("status", "in", status_values)

    query = query.order_by("created_at", direction="DESCENDING")
    query = query.limit(limit)

    docs = await query.get()
    jobs = [JobDocument(**doc.to_dict()) for doc in docs]

    # Filter to only jobs owned by this user
    user_jobs = [j for j in jobs if j.user_id == user.uid]

    responses = []
    for job in user_jobs:
        error = None
        if job.error_code:
            error = JobError(
                code=job.error_code,
                message=job.error_message or "Unknown error",
                retryable=job.error_retryable or False,
            )

        scenes = None
        voice_prompts = None
        character_id_summary = None
        genre = None
        scene_count = None
        clip_count = None

        if job.storyboard_result:
            result = job.storyboard_result
            if "scenes" in result:
                scenes = [
                    StoryboardScene(
                        sceneTitle=s.get("sceneTitle", ""),
                        clips=[StoryboardClip(**c) for c in s.get("clips", [])],
                    )
                    for s in result["scenes"]
                ]
                scene_count = len(scenes)
                clip_count = sum(len(s.clips) for s in scenes)

            if "voicePrompts" in result:
                voice_prompts = [
                    StoryboardVoicePrompt(**vp)
                    for vp in result["voicePrompts"]
                ]

            if "characterIdSummary" in result:
                character_id_summary = [
                    StoryboardCharacterIdSummary(**c)
                    for c in result["characterIdSummary"]
                ]

            genre = result.get("genre")

        responses.append(
            StoryboardJobStatusResponse(
                job_id=job.id,
                status=job.status,
                progress=job.progress,
                scenes=scenes,
                voice_prompts=voice_prompts,
                character_id_summary=character_id_summary,
                genre=genre,
                scene_count=scene_count,
                clip_count=clip_count,
                qa_report=job.qa_report,
                prompt_engine_version=job.prompt_engine_version,
                error=error,
                created_at=job.created_at,
                updated_at=job.updated_at,
                completed_at=job.completed_at,
            )
        )

    return responses
