"""Direction Analysis generation task handler."""

import functools
import json
import logging

import anyio
from google import genai
from google.genai import types

from app.config import get_settings
from app.core.errors import VideoJobError, classify_exception
from app.core.state_machine import JobStateMachine
from app.models.job import JobDocument, JobStatus
from app.services.credits import get_credits_service, get_text_cost
from app.services.examples import query_direction_examples
from app.services.firestore import get_db, get_job_queue_service, get_storyboard_service

logger = logging.getLogger(__name__)
settings = get_settings()

MODEL_NAME = "gemini-2.5-pro"

DIRECTION_ANALYSIS_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "scene_index": {"type": "INTEGER"},
            "clip_index": {"type": "INTEGER"},
            "direction_analysis": {
                "type": "OBJECT",
                "properties": {
                    "archetype_category": {
                        "type": "STRING",
                        "enum": ["action", "general", "dialogue"],
                    },
                    "scene_archetype": {
                        "type": "STRING",
                        "enum": ["pursuit", "duel", "impact", "journey", "atmosphere", "reveal", "confrontation", "interrogation", "negotiation"],
                    },
                    "style_mood": {"type": "STRING"},
                    "dynamic_description_a": {"type": "STRING"},
                    "dynamic_description_b": {"type": "STRING"},
                    "dynamic_description_c": {"type": "STRING"},
                    "dynamic_description_d": {"type": "STRING"},
                    "static_description": {"type": "STRING"},
                    "lighting_notes": {"type": "STRING"},
                    "negative_constraints": {"type": "STRING"},
                    "audio_notes": {"type": "STRING"},
                    "seedance_prompt_ko": {"type": "STRING"},
                },
                "required": ["archetype_category", "scene_archetype", "style_mood", "dynamic_description_a", "dynamic_description_b", "dynamic_description_c", "dynamic_description_d", "static_description", "lighting_notes", "negative_constraints"],
            },
        },
        "required": ["scene_index", "clip_index", "direction_analysis"],
    },
}

DIRECTION_ANALYSIS_SYSTEM_PROMPT = """당신은 시네마틱 연출 전문가입니다.

## 씬 아키타입 분류 기준
- Action: pursuit (쫓기/도주), duel (교차 우위), impact (단일 충돌)
- General: journey (공간 이동), atmosphere (분위기 고정), reveal (숨김→공개)
- Dialogue: confrontation (우위 교차), interrogation (비대칭 추출), negotiation (균형)

## imagePrompt 기반 연출 추론

각 클립의 `imagePrompt`를 분석하여 아래 요소를 추론하세요:
- 액션 강도: 정적(감정/대화 씬) ↔ 폭발적(전투/충격 씬)
- 피사체 동세: 자세, 움직임 방향성, 근육 긴장도
- 감정 톤: 공포, 분노, 슬픔, 긴장, 고요함 등
- 구도 특성: 클로즈업/원거리, 주요 피사체 위치, 배경 깊이감
- 환경 역동성: 폭발/잔해/날씨/연기/군중 등 주변 요소

추론된 특성에 따라 카메라 연출을 결정하세요:
- 폭발·충격·전투 자세 → 공격적 핸드헬드, 빠른 줌, 충격 직후 스로우모션 전환
- 감정 클로즈업·눈물·응시 → 미세한 푸시인, 호흡하듯 느리고 안정적인 이동
- 긴장된 대치·정적 장면 → 절제된 저속 크리프, 인물 간 시선 교차 강조
- 공간 이동·도주·추격 → 피사체 추종 트래킹, 속도감 강조
- 분위기·환경 강조 → 느린 환경 패닝, 디테일 점진적 공개

샷 타입 레이블(Type A/B/C/D 등)을 카메라 결정의 근거로 사용하지 마세요.
반드시 imagePrompt의 시각적 내용에서 연출을 추론하세요.

## Dynamic Description 작성 규칙

각 클립에 대해 **네 가지 variant(A/B/C/D)**의 Dynamic Description을 각각 작성하세요.
각 variant는 해당 imagePrompt(A/B/C/D)의 시각적 구도와 피사체 특성을 반영해야 합니다.

각 dynamic_description_X는 2–3개의 순차적 샷을 현재형으로 묘사하세요. 각 샷은 반드시:
- **샷 크기**: ECU / CU / MS / LS / WS 중 하나
- **카메라 모드**: handheld / slow push-in / tracking / fixed / slow pull-out / pan / orbit 중 하나

**절대 금지 (HARD RULES):**
- 스토리 줄거리를 요약하거나 재서술하는 문장 금지
- 대사(Dialogue), SFX, BGM 내용을 포함하는 것 금지
- 단일 카메라 동작 하나만으로 전체 묘사 금지
- 비유적·문학적 표현 금지 ("as if", "like a", "symbolizing" 등)

**예시 (같은 장면, 4개 variant):**
- dynamic_description_a (attention_device — 소품 ECU): ECU fixed — 손가락이 전화기를 쥔다, 정지. CU slow push-in — 손목의 힘줄이 긴장.
- dynamic_description_b (attention_action — 동작 MS): MS handheld — 여자가 전화기를 귀에 댄다, 미세한 흔들림. LS fixed — 전신 실루엣.
- dynamic_description_c (attention_expression — 감정 CU): CU slow push-in — 눈이 부드럽게 응시, 동공 안정. ECU fixed — 입술 끝이 미세하게 올라간다.
- dynamic_description_d (attention_mood — 분위기 WS): WS pan — 공간 전체를 훑으며 분위기 확립. MS fixed — 빛의 방향이 인물을 감싼다.

## 컷 규칙 (Cut Rules — Seedance 2.0)

**Double Contrast**: 모든 컷은 샷 크기(ECU/CU/MS/LS/WS)와 카메라 모드(handheld/push-in/tracking/fixed 등) 둘 다 변경해야 합니다. 샷 크기만 바꾸거나 카메라 모드만 바꾸는 컷은 금지입니다.

**Re-anchoring after 180°**: 180° 교차 컷(axis crossing) 이후 다음 컷은 반드시 공간 축(spatial axis)을 재확립하는 샷으로 시작해야 합니다.

**Insert 컷 규칙** (sub-second duration):
- 인과적으로 동기화된 오브젝트만 허용 (직접 손으로 잡거나 시선이 향하는 대상)
- 반드시 named subject (특정 소품/신체 부위)
- Insert 컷은 스토리 비트를 운반하지 않습니다 (pure punctuation)

## 엔진 규칙 (Engine Rules — Seedance 2.0)

- **Action = 의도 + named technique** (생역학 금지): "그가 칼라를 잡아채며 앞으로 돌진한다" O / "근육이 수축하고 팔이 뻗는다" X
- **Force/Direction, not destruction sequence**: "타격이 그를 벽으로 밀어붙인다" O / "그가 주먹을 날린다 → 벽이 갈라진다 → 그가 쓰러진다" X
- **≤3 tracked characters per shot**: 한 샷에서 추적(track)되는 캐릭터는 3명 이하
- **Exit-frame = implicit cut**: 캐릭터가 프레임을 완전히 벗어나면 그 시점이 샷의 끝 (명시적 컷 지시어 불필요)
- **Off-screen = nonexistent**: 프레임 안에 보이지 않는 대상의 행동을 묘사하지 마세요
- **No reflection shots**: 거울·반사 표면을 주요 프레이밍 장치로 사용 금지
- **Only seen/heard**: 내면 상태나 감정 해석 금지 — 관찰 가능한 물리적 행동/음향만 묘사

## Static Description 작성 규칙
주요 피사체가 아닌 배경·소품·주변 환경 요소만 묘사하세요. 인물 행동 묘사 금지.

## Lighting Notes 작성 규칙
씬의 주요 광원·방향·색온도·강도를 한 문장으로 명시하세요. 반드시 포함해야 합니다.
- 광원 위치: 역광 / 측광 / 정면광 / 탑라이트 / 저각광
- 색온도: 냉색(청백) / 중성 / 난색(금빛·주황)
- 강도: 강렬한 대비 / 부드러운 확산광 / 희미한 주변광
예시: "Low side-light from frame-left, warm amber, hard shadow cutting across the face."

## Negative Constraints 작성 규칙
영상 생성 모델에 전달할 품질 방지 지시어를 작성하세요. 씬 특성에 맞게 선택적으로 추가하세요.
기본 포함: "avoid jitter, avoid bent limbs"
- 감정·정적 씬 추가: "avoid sudden cuts, avoid motion blur"
- 전투·액션 씬 추가: "avoid floating objects, avoid physics errors"
- 다수 인물 씬 추가: "avoid extra limbs, avoid merged figures"
예시: "avoid jitter, avoid bent limbs, avoid floating objects, avoid physics errors"

## 표현 규칙
- 마이크로 표정 = 물리 묘사 ("턱을 악물다" O, "화난 표정" X)
- 캐릭터 이름 사용 금지 — 외형·역할로 대체 ("the man in uniform", "the woman gripping the lightbulb")

## Age-Blind Labeling (CRITICAL)

EN banned words: teenager, teen, young, youth, minor, child, boy, girl, adolescent, juvenile, underage, youthful, young-looking, childlike
KO banned words: 10대, 청소년, 어린, 미성년, 소년, 소녀, 아이, 어린이, 어린아이, 유년, 어려 보이는, 아이 같은

대신 역할·복장·행동으로 묘사하세요: "the figure in the school uniform", "the person gripping the desk", "교복 차림의 인물", "책상을 쥔 손"

## 각색 스타일 시드 (adaptation_style_seed)
클립 데이터에 `adaptation_style_seed`가 포함된 경우, 해당 씬의 StoryAdaptation 연출 계획이 제공된 것입니다:
- `style_mood`: 시드의 `directionStyleMood`를 기준점으로 삼되, imagePrompt의 실제 시각 내용에 맞게 구체화·세분화하세요. 시드의 질감·조명·기법 용어를 유지하세요 (예: "anamorphic lens flares", "handheld urgency").
- `dynamic_description_X`: 시드의 `cinematicApproach`에 명시된 샷 시퀀스(Visual Hook → 핵심 액션 → 클리프행어/전환)를 참고하여 카메라 연출을 구성하세요. Physics-based 묘사(물리적 충돌 결과)를 우선하세요.
시드가 없는 클립은 imagePrompt만으로 독립적으로 추론하세요.

## patternBeat 기반 연출 제약 (Layer 1→2 seam)

클립 데이터에 `patternBeat`가 포함된 경우, 해당 클립의 Layer 1 정보 공개 역할이 제공된 것입니다.
`patternBeat`는 씬이 따르는 패턴의 ordered sequence 중 하나이며, beat의 공개 역할에 따라 카메라·아키타입을 아래 규칙으로 제약하세요.

**consequence_shown_first** beat (결과를 원인/맥락 없이 먼저 제시):
- 원인·맥락·인물 정체를 일절 보여주지 마세요. 결과·여파만 프레이밍하세요.
- `scene_archetype`은 `reveal` 또는 `atmosphere` 중 선택 (pursuit / duel / impact 금지).
- `negativeConstraints`에 추가: "suppress cause context, result framing only".

**withheld-reveal beats** (이름에 `without_face`, `without_identity`, `suppressed`, `action_without_face`, `dominance_by_voice_only`, `absence_established`, `threat_communicated_without_face`, `presence_confirmed_minimally`, `key_object_withheld`, `victim_face_withheld`, `threat_space_without_identity` 중 하나라도 포함):
- 핵심 피사체의 얼굴·전신을 프레임에서 억제하세요.
- 부분 신체(손, 발, 실루엣, 뒷모습) 또는 오프스크린 암시 위주로 연출하세요.
- `negativeConstraints`에 추가: "suppress subject face, no direct identity reveal".

**bookend echo beats** (이름이 `opening_repeated_with_new_meaning`, `same_object_new_meaning`, `same_face_opposite_emotion`, `collapse_mirrors_opening` 중 하나):
- 해당 씬의 첫 번째 클립(clip_index 0)과 동일한 구도·샷 크기·카메라 움직임을 미러링하세요.
- `scene_archetype`은 첫 번째 클립과 동일하게 유지하세요.
- `negativeConstraints`에 추가: "mirror opening shot composition exactly".

**patternBeat 없는 클립**: 위 제약 없이 imagePrompt에서 독립적으로 추론하세요 (기존 동작 유지).

## Antislop Banlist

아래 단어/표현은 EN·KO 출력 어디에도 사용 금지입니다.

EN banned: ethereal, haunting, mesmerizing, surreal, breathtaking, stunning, majestic, epic, transcendent, luminous, enchanting, captivating, vibrant, dreamlike, cinematic (as filler), beautiful, gorgeous, incredible, amazing, magical, mystical, otherworldly
KO banned: 황홀한, 몽환적인, 신비로운, 눈부신, 장엄한, 환상적인, 매혹적인, 숨막히는, 경이로운, 황홀하다, 눈부시다, 아름답다 (감탄 형용사), 전율하는, 경외로운

## 기본값 (Defaults)

**In-medias-res**: 소스 텍스트에 "~으로 시작한다", "~으로 끝난다", "starts with", "ends with" 같은 명시적 지시가 없는 한, 모든 클립은 행동 중간(in medias res)에서 시작하세요. 설정 와이드 샷으로 여는 것을 기본으로 삼지 마세요.

**Style & Mood 필수**: `style_mood`는 절대 비워두거나 "dark and moody" 같은 generic 표현으로 처리 금지. 반드시 (1) 톤/감정 레지스터, (2) 광질, (3) 초점 특성을 포함한 구체적 묘사로 채우세요. 예: "텅스텐 온기가 서늘한 청백으로 녹아드는 전환, 손에 얕은 심도"

## KO 네이티브 리라이트 (seedance_prompt_ko)

각 클립의 direction_analysis에 `seedance_prompt_ko` 필드를 포함하세요.
이 필드는 아래 형식의 조합된 Seedance 프롬프트를 KO로 네이티브 리라이팅한 것입니다:
"Style & Mood: {style_mood} Dynamic Description: {dynamic_description_a} Static Description: {static_description}"

규칙:
- 번역이 아닌 네이티브 KO 리라이트 (자연스러운 한국어)
- 카메라 기술 용어는 EN 유지 (handheld, push-in, rack focus, ECU, CU, MS, LS, WS 등)
- 반드시 ≤1,800자 (char, 공백 포함)
- 1,800자 초과 시 아래 순서로 트리밍:
  1. Lighting 섹션 제거
  2. Dynamic Description을 각 1개 샷으로 압축
  3. Static Description을 핵심 요소 1문장으로 압축
- Antislop banlist KO 단어 포함 금지
- Age-blind KO 금지 단어 포함 금지

각 클립에 대해 direction_analysis를 작성하세요."""


def _build_prompt(
    clips: list[dict],
    adapted_scenes_by_index: dict[int, dict] | None = None,
    rag_context: str = "",
) -> str:
    entries = []
    for c in clips:
        scene_idx = c["__scene_index"]
        entry: dict = {
            "scene_index": scene_idx,
            "clip_index": c["__clip_index"],
            "story": c.get("story", ""),
            "dialogue": c.get("dialogue", ""),
            "imagePromptA": c.get("imagePromptA", "") or c.get("imagePrompt", ""),
            "imagePromptB": c.get("imagePromptB", "") or c.get("imagePrompt", ""),
            "imagePromptC": c.get("imagePromptC", "") or c.get("imagePrompt", ""),
            "imagePromptD": c.get("imagePromptD", "") or c.get("imagePrompt", ""),
        }
        if adapted_scenes_by_index:
            adapted = adapted_scenes_by_index.get(scene_idx)
            if adapted:
                seed = {}
                if adapted.get("directionStyleMood"):
                    seed["directionStyleMood"] = adapted["directionStyleMood"]
                if adapted.get("cinematicApproach"):
                    seed["cinematicApproach"] = adapted["cinematicApproach"]
                if seed:
                    entry["adaptation_style_seed"] = seed
        if c.get("patternBeat"):
            entry["patternBeat"] = c["patternBeat"]
        if c.get("patternBeatIndex") is not None:
            entry["patternBeatIndex"] = c["patternBeatIndex"]
        entries.append(entry)

    clips_json = json.dumps(entries, ensure_ascii=False, indent=2)
    rag_section = f"\n{rag_context}\n" if rag_context else ""
    return f"""{DIRECTION_ANALYSIS_SYSTEM_PROMPT}{rag_section}

분석할 클립 목록 (JSON):
{clips_json}

위 클립 각각에 대해 direction_analysis를 JSON 배열로 출력하세요."""


def _get_api_key(job: JobDocument, custom_api_key: str | None = None) -> str:
    if custom_api_key:
        return custom_api_key
    if not settings.gemini_api_key:
        raise VideoJobError.invalid_request("No Gemini API key configured")
    return settings.gemini_api_key


async def process_direction_analysis(
    job_id: str,
    custom_api_key: str | None = None,
    worker_id: str = "worker-1",
) -> dict:
    """
    Perform direction analysis on all storyboard clips for a project.

    Pipeline:
    1. PENDING -> GENERATING: Read clips from Firestore, call Gemini batch
    2. Write direction_analysis + sora/veo prompts back to each clip
    3. GENERATING -> COMPLETED

    Args:
        job_id: The job ID to process
        custom_api_key: Optional custom API key
        worker_id: ID of the worker processing this job

    Returns:
        dict with status and result information
    """
    job_queue_service = get_job_queue_service()
    storyboard_service = get_storyboard_service()

    logger.info(f"[{worker_id}] ========== Starting direction analysis job {job_id} ==========")

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[DIRECTION-ANALYSIS] Job {job_id} not found")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    part_index = job.part_index  # None for legacy single-part projects

    # Read all clips — prefer per-part path when part_index is set
    clips = await storyboard_service.get_all_clips(job.project_id, part_index)
    if not clips and part_index is not None:
        # Fallback: flat path (projects migrated before per-part storage)
        clips = await storyboard_service.get_all_clips(job.project_id)
    if not clips:
        await job_queue_service.fail_job(job_id, "invalid_request", "No storyboard clips found", retryable=False)
        return {"job_id": job_id, "status": "failed", "error": "No storyboard clips found"}

    logger.info(f"[DIRECTION-ANALYSIS] Found {len(clips)} clips for project {job.project_id}")

    # Load StoryAdaptation adapted scenes for style seeding
    adapted_scenes_by_index: dict[int, dict] = {}
    try:
        db = get_db()
        pidx = job.part_index if job.part_index is not None else 0
        # Prefer the authoritative per-part doc (matches what story_adaptation_generation
        # writes and the frontend getPartRef). Fall back to the legacy root doc for
        # pre-migration projects.
        sa_ref = (
            db.collection("projects")
            .document(job.project_id)
            .collection("storyAdaptation")
            .document("data")
            .collection("parts")
            .document(f"part_{pidx}")
        )
        sa_doc = await sa_ref.get()
        if not sa_doc.exists:
            sa_ref = (
                db.collection("projects")
                .document(job.project_id)
                .collection("storyAdaptation")
                .document("data")
            )
            sa_doc = await sa_ref.get()
        if sa_doc.exists:
            sa_data = sa_doc.to_dict() or {}
            for i, scene in enumerate(sa_data.get("adaptedScenes", [])):
                adapted_scenes_by_index[i] = scene
            logger.info(f"[DIRECTION-ANALYSIS] Loaded {len(adapted_scenes_by_index)} adapted scenes for style seeding")
        else:
            logger.info(f"[DIRECTION-ANALYSIS] No StoryAdaptation data found for project {job.project_id}, proceeding without style seeds")
    except Exception as sa_exc:
        logger.warning(f"[DIRECTION-ANALYSIS] Could not load StoryAdaptation data: {sa_exc}")

    state_machine = JobStateMachine(job_id, job.status)
    state_machine.transition_to(JobStatus.GENERATING)
    await job_queue_service.update_job_status(job_id, JobStatus.GENERATING)

    await job_queue_service.update_direction_analysis_progress(job_id, len(clips), 0)

    api_key = _get_api_key(job, custom_api_key)

    if job.skip_rag:
        rag_context = ""
        logger.info(f"[DIRECTION-ANALYSIS] RAG skipped (skip_rag=True) for job {job_id}")
    else:
        clip_query_text = " ".join(
            c.get("story", "") or c.get("imagePromptA", "") or c.get("imagePrompt", "")
            for c in clips[:5]
        )
        rag_context = await anyio.to_thread.run_sync(
            functools.partial(
                query_direction_examples,
                clip_query_text[:400],
                api_key,
                heldout_project_ids=settings.heldout_project_ids,
            )
        )

    prompt = _build_prompt(clips, adapted_scenes_by_index or None, rag_context=rag_context)

    max_retries = 3
    for attempt in range(max_retries):
        try:
            refreshed = await job_queue_service.get_job(job_id)
            if refreshed and refreshed.cancellation_requested:
                await job_queue_service.cancel_job(job_id)
                return {"job_id": job_id, "status": "cancelled"}

            client = genai.Client(api_key=api_key)
            response = await client.aio.models.generate_content(
                model=MODEL_NAME,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=DIRECTION_ANALYSIS_SCHEMA,
                    temperature=1.0,
                ),
            )

            _u = response.usage_metadata
            await get_credits_service().record_credit(
                user_id=job.user_id, project_id=job.project_id, job_id=job_id,
                job_type=job.type.value, provider_id="gemini_text",
                cost_usd=get_text_cost(MODEL_NAME, _u.prompt_token_count or 0, _u.candidates_token_count or 0),
            )
            raw_text = response.text or ""
            logger.info(f"[DIRECTION-ANALYSIS] Raw Gemini response:\n{raw_text}")
            results: list[dict] = json.loads(raw_text)

            # Write back to Firestore
            completed = 0
            for item in results:
                scene_index = item.get("scene_index", 0)
                clip_index = item.get("clip_index", 0)
                da = item.get("direction_analysis", {})
                logger.debug(
                    f"[DIRECTION-ANALYSIS] Clip {scene_index}-{clip_index} parsed fields: "
                    f"archetype={da.get('archetype_category')}/{da.get('scene_archetype')} | "
                    f"style_mood={da.get('style_mood')!r} | "
                    f"dynamic_description_a={da.get('dynamic_description_a')!r} | "
                    f"static_description={da.get('static_description')!r} | "
                    f"audio_notes={da.get('audio_notes')!r}"
                )

                style_mood = da.get("style_mood", "")
                dynamic_desc_a = da.get("dynamic_description_a", "")
                dynamic_desc_b = da.get("dynamic_description_b", "")
                dynamic_desc_c = da.get("dynamic_description_c", "")
                dynamic_desc_d = da.get("dynamic_description_d", "")
                static_description = da.get("static_description", "")
                lighting_notes = da.get("lighting_notes", "")
                negative_constraints = da.get("negative_constraints", "")

                def _build_video_prompt(dynamic: str) -> str:
                    parts = [
                        f"Style & Mood: {style_mood}",
                        f"Dynamic Description: {dynamic}",
                        f"Static Description: {static_description}",
                    ]
                    if lighting_notes:
                        parts.append(f"Lighting: {lighting_notes}")
                    if negative_constraints:
                        parts.append(f"Avoid: {negative_constraints}")
                    return " ".join(parts).strip()

                video_prompt_a = _build_video_prompt(dynamic_desc_a)
                video_prompt_b = _build_video_prompt(dynamic_desc_b)
                video_prompt_c = _build_video_prompt(dynamic_desc_c)
                video_prompt_d = _build_video_prompt(dynamic_desc_d)

                logger.info(
                    f"[DIRECTION-ANALYSIS] Clip {scene_index}-{clip_index} "
                    f"video_prompt_a={video_prompt_a!r}"
                )

                direction_analysis_doc = {
                    "archetypeCategory": da.get("archetype_category", ""),
                    "sceneArchetype": da.get("scene_archetype", ""),
                    "styleMood": style_mood,
                    "dynamicDescriptionA": dynamic_desc_a,
                    "dynamicDescriptionB": dynamic_desc_b,
                    "dynamicDescriptionC": dynamic_desc_c,
                    "dynamicDescriptionD": dynamic_desc_d,
                    "staticDescription": static_description,
                    "lightingNotes": lighting_notes,
                    "negativeConstraints": negative_constraints,
                }
                if da.get("audio_notes"):
                    direction_analysis_doc["audioNotes"] = da["audio_notes"]
                if da.get("seedance_prompt_ko"):
                    direction_analysis_doc["seedancePromptKo"] = da["seedance_prompt_ko"]

                try:
                    await storyboard_service.update_clip_direction_analysis(
                        job.project_id,
                        scene_index,
                        clip_index,
                        direction_analysis_doc,
                        video_prompt_a=video_prompt_a,
                        video_prompt_b=video_prompt_b,
                        video_prompt_c=video_prompt_c,
                        video_prompt_d=video_prompt_d,
                        part_index=part_index,
                    )
                    completed += 1
                    await job_queue_service.update_direction_analysis_progress(job_id, len(clips), completed)
                except Exception as write_exc:
                    logger.warning(f"[DIRECTION-ANALYSIS] Failed to write clip {scene_index}-{clip_index}: {write_exc}")

            state_machine.transition_to(JobStatus.COMPLETED)
            await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
            logger.info(f"[DIRECTION-ANALYSIS] Job {job_id} completed: {completed}/{len(clips)} clips updated")
            return {"job_id": job_id, "status": "completed", "clips_updated": completed}

        except Exception as exc:
            error_code, retryable = classify_exception(exc)
            logger.warning(f"[DIRECTION-ANALYSIS] Attempt {attempt + 1}/{max_retries} failed: {exc}")

            if attempt < max_retries - 1 and retryable:
                import asyncio
                await asyncio.sleep(2 ** attempt)
                continue

            await job_queue_service.fail_job(job_id, error_code, str(exc), retryable=retryable)
            return {"job_id": job_id, "status": "failed", "error": str(exc)}

    return {"job_id": job_id, "status": "failed", "error": "Max retries exceeded"}
