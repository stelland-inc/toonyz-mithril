"""Story Adaptation generation task handler."""

import json
import logging
from datetime import datetime, timezone

from google import genai
from google.genai import types

from app.config import get_settings
from app.core.direction_grammar import DIRECTION_PATTERNS, GOAL_FAMILY_DESCRIPTIONS, build_classifier_context, get_patterns_by_goal
from app.core.direction_grammar_rules import validate_direction_sequence
from app.core.errors import VideoJobError, classify_exception
from app.core.state_machine import JobStateMachine
from app.models.job import JobDocument, JobStatus
from app.services.credits import get_credits_service, get_text_cost
from app.services.examples import query_examples
from app.services.firestore import get_job_queue_service

logger = logging.getLogger(__name__)
settings = get_settings()

MODEL_NAME = "gemini-2.5-pro"
REASONING_MODEL_NAME = "gemini-2.5-flash"

_NARRATIVE_FUNCTIONS = (
    "foreshadowing", "conflict_start", "twist", "emotional_transition",
    "information_delivery", "setup", "payoff", "resolution",
)
_REVEAL_TIMINGS = ("immediate", "delayed", "withheld", "gradual")

# ── Layer 1 direction grammar classifier data ────────────────────────────────
# Imported from app.core.direction_grammar (canonical source with useWhen triggers).

# scene_purpose → default goal (used as fallback when model abstains)
_SCENE_PURPOSE_TO_GOAL: dict[str, str] = {
    "betrayal": "shock",
    "reveal": "shock",
    "regression": "shock",
    "danger": "tension",
    "cliffhanger": "tension",
    "battle": "tension",
    "confession": "emotion",
    "romance_tension": "emotion",
    "grief": "emotion",
    "awakening": "emotion",
    "revenge": "tension",
}
# default pattern id per goal when full fallback is needed
_GOAL_DEFAULT_PATTERN: dict[str, str] = {
    "shock": "S-01",
    "tension": "T-01",
    "emotion": "E-01",
}

STORY_ADAPTATION_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "adapted_scenes": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "scene_title": {"type": "STRING"},
                    "narrative_beat": {"type": "STRING"},
                    "hook_type": {
                        "type": "STRING",
                        "enum": ["opening_hook", "escalation", "cliffhanger", "reveal", "climax", "resolution"],
                    },
                    "adaptation_action": {
                        "type": "STRING",
                        "enum": ["keep", "reorder", "visualize", "compress", "omit"],
                    },
                    "characters_featured": {"type": "ARRAY", "items": {"type": "STRING"}},
                    "direction_archetype": {
                        "type": "STRING",
                        "enum": ["pursuit", "duel", "impact", "journey", "atmosphere", "reveal", "confrontation", "interrogation", "negotiation"],
                    },
                    "scene_purpose": {
                        "type": "STRING",
                        "enum": ["betrayal", "danger", "reveal", "regression", "confession", "awakening", "battle", "romance_tension", "grief", "revenge", "cliffhanger"],
                    },
                    "direction_style_mood": {"type": "STRING"},
                    "cinematic_approach": {"type": "STRING"},
                    "follows_reference_index": {"type": "INTEGER"},
                    "direction_goal": {
                        "type": "STRING",
                        "enum": ["shock", "tension", "emotion"],
                    },
                    "direction_pattern_id": {"type": "STRING"},
                    "direction_pattern_confidence": {"type": "NUMBER"},
                    "direction_matched_triggers": {"type": "ARRAY", "items": {"type": "STRING"}},
                    "clips": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "clip_index": {"type": "INTEGER"},
                                "action": {"type": "STRING"},
                                "dialogue": {"type": "STRING"},
                                "internal_thought": {"type": "STRING"},
                                "emotional_beat": {"type": "STRING"},
                                "characters_featured": {"type": "ARRAY", "items": {"type": "STRING"}},
                                "character_emotions": {
                                    "type": "ARRAY",
                                    "items": {
                                        "type": "OBJECT",
                                        "properties": {
                                            "character": {"type": "STRING"},
                                            "emotion": {"type": "STRING"},
                                        },
                                        "required": ["character", "emotion"],
                                    },
                                },
                                "focus_character": {"type": "STRING"},
                                "shot_type": {
                                    "type": "STRING",
                                    "enum": ["extreme_close_up", "close_up", "medium_close_up", "medium", "medium_wide", "wide", "extreme_wide", "over_shoulder", "pov"],
                                },
                                "camera_movement": {
                                    "type": "STRING",
                                    "enum": ["static", "pan", "tilt", "zoom_in", "zoom_out", "dolly", "tracking", "handheld"],
                                },
                                "transition_out": {
                                    "type": "STRING",
                                    "enum": ["cut", "smash_cut", "fade", "match_cut", "whip_pan", "dissolve"],
                                },
                                "color_palette": {"type": "ARRAY", "items": {"type": "STRING"}},
                                "lighting_mood": {"type": "STRING"},
                                "atmosphere": {"type": "STRING"},
                                "estimated_duration_seconds": {"type": "NUMBER"},
                                "background_context": {"type": "STRING"},
                                "prop_notes": {"type": "STRING"},
                                "sound_design_hint": {"type": "STRING"},
                            },
                            "required": ["clip_index", "action", "emotional_beat", "characters_featured", "shot_type", "camera_movement", "transition_out", "color_palette", "lighting_mood", "atmosphere", "estimated_duration_seconds"],
                        },
                    },
                },
                "required": ["scene_title", "narrative_beat", "hook_type", "characters_featured", "clips"],
            },
        },
        "genre": {"type": "STRING"},
        "adaptation_notes": {"type": "STRING"},
        "estimated_total_duration": {"type": "STRING"},
        "character_summary": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": ["adapted_scenes", "genre", "adaptation_notes", "estimated_total_duration", "character_summary"],
}


# Pass 1 (Reasoning) — spec docs/story-reasoning-schema-spec.md §5. Emits SceneReasoning +
# ImportanceRanking per scene, keyed to the scenes Pass 2 (adaptation) will produce. Runs
# against each scene's own narrativeBeat/clip text (not the raw source), which keeps it cheap
# and guarantees index alignment with the final adaptedScenes — the alternative of segmenting
# the raw source text independently risks a scene count/order mismatch with Pass 2's output.
SCENE_REASONING_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "scenes": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "scene_index": {"type": "INTEGER"},
                    "scene_goal": {"type": "STRING"},
                    "narrative_function": {"type": "STRING", "enum": list(_NARRATIVE_FUNCTIONS)},
                    "emotional_arc_from": {"type": "STRING"},
                    "emotional_arc_to": {"type": "STRING"},
                    "audience_question": {"type": "STRING"},
                    "audience_must_notice": {"type": "STRING"},
                    "reveal_timing": {"type": "STRING", "enum": list(_REVEAL_TIMINGS)},
                    "confidence": {"type": "NUMBER"},
                    "primary_focus": {"type": "STRING"},
                    "secondary_focus": {"type": "STRING"},
                    "ignore": {"type": "ARRAY", "items": {"type": "STRING"}},
                },
                "required": ["scene_index", "scene_goal", "narrative_function", "emotional_arc_from", "emotional_arc_to", "audience_must_notice", "primary_focus"],
            },
        },
    },
    "required": ["scenes"],
}


def _build_reasoning_prompt(scenes: list[dict]) -> str:
    """Build the Pass 1 reasoning prompt from already-adapted scenes (spec §5)."""
    scene_lines = []
    for i, s in enumerate(scenes):
        clip_actions = "; ".join(c.get("action", "") for c in s.get("clips", []) if c.get("action"))
        scene_lines.append(
            f"[{i}] 제목: {s.get('sceneTitle', '')}\n비트: {s.get('narrativeBeat', '')}\n"
            f"클립 액션 요약: {clip_actions}"
        )
    scenes_block = "\n\n".join(scene_lines)
    return f"""당신은 스토리 각색 분석가입니다. 아래 각 씬에 대해, 클립을 만들기 전에 먼저 이 씬이
왜 존재하고 시청자가 무엇을 느껴야 하는지 추론하세요.

각 씬에 대해 다음을 JSON으로 출력하세요 (scene_index는 아래 [N] 번호와 정확히 일치해야 합니다):
- scene_goal: 이 씬이 끝날 때 시청자가 느껴야 할 감정을 한 문장으로
- narrative_function: 다음 중 하나 — {", ".join(_NARRATIVE_FUNCTIONS)}
- emotional_arc_from / emotional_arc_to: 씬 시작 감정 → 종료 감정 (예: "calm" → "shock")
- audience_question: 이 씬이 던지거나 답하는 단 하나의 질문 (선택)
- audience_must_notice: 시청자가 절대 놓치면 안 되는 변화 (짧게)
- reveal_timing: 정보 공개 타이밍 — {", ".join(_REVEAL_TIMINGS)} 중 하나 (선택)
- confidence: 이 추론의 확신도, 0.0~1.0
- primary_focus: 시청자가 반드시 봐야 할 핵심 대상 (가능하면 캐릭터 이름)
- secondary_focus: 두 번째로 중요한 정보 (선택)
- ignore: 이 씬에서 의도적으로 덜 강조할 요소 목록 (선택)

씬 목록:
{scenes_block}

위 원칙에 따라 JSON으로 출력하세요."""


def _validate_reveal_timing(value) -> str | None:
    return value if value in _REVEAL_TIMINGS else None


def _apply_scene_reasoning(scenes: list[dict], reasoning_items: list[dict]) -> None:
    """Merge validated Pass 1 reasoning onto `scenes` in place, keyed by scene_index.
    Invalid/out-of-range/malformed items are skipped — fail open, adaptation is unaffected."""
    for item in reasoning_items:
        try:
            idx = int(item.get("scene_index"))
        except (TypeError, ValueError):
            continue
        if not (0 <= idx < len(scenes)):
            continue
        narrative_function = item.get("narrative_function")
        if narrative_function not in _NARRATIVE_FUNCTIONS:
            continue
        scene_goal = item.get("scene_goal")
        audience_must_notice = item.get("audience_must_notice")
        arc_from = item.get("emotional_arc_from")
        arc_to = item.get("emotional_arc_to")
        primary_focus = item.get("primary_focus")
        if not (scene_goal and audience_must_notice and arc_from and arc_to and primary_focus):
            continue

        reasoning = {
            "sceneGoal": scene_goal,
            "narrativeFunction": narrative_function,
            "emotionalArc": {"from": arc_from, "to": arc_to},
            "audienceMustNotice": audience_must_notice,
        }
        if item.get("audience_question"):
            reasoning["audienceQuestion"] = item["audience_question"]
        reveal_timing = _validate_reveal_timing(item.get("reveal_timing"))
        if reveal_timing:
            reasoning["revealTiming"] = reveal_timing
        confidence = item.get("confidence")
        if isinstance(confidence, (int, float)):
            reasoning["confidence"] = max(0.0, min(1.0, float(confidence)))

        importance = {"primaryFocus": primary_focus}
        if item.get("secondary_focus"):
            importance["secondaryFocus"] = item["secondary_focus"]
        ignore = item.get("ignore")
        if isinstance(ignore, list) and ignore:
            importance["ignore"] = [x for x in ignore if isinstance(x, str)]

        scenes[idx]["reasoning"] = reasoning
        scenes[idx]["importance"] = importance


async def _generate_scene_reasoning(job_id: str, job: JobDocument, api_key: str, scenes: list[dict]) -> None:
    """Run Pass 1 (Reasoning) and merge onto `scenes` in place. Never raises — any failure
    (bad JSON, API error, validation failure) leaves reasoning/importance absent so the
    adaptation result is unaffected (fail open, per spec §5 acceptance)."""
    if not scenes:
        return
    try:
        client = genai.Client(api_key=api_key)
        response = await client.aio.models.generate_content(
            model=REASONING_MODEL_NAME,
            contents=_build_reasoning_prompt(scenes),
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=SCENE_REASONING_SCHEMA,
                temperature=0.4,
            ),
        )
        _u = response.usage_metadata
        await get_credits_service().record_credit(
            user_id=job.user_id, project_id=job.project_id, job_id=job_id,
            job_type=job.type.value, provider_id="gemini_text",
            cost_usd=get_text_cost(REASONING_MODEL_NAME, _u.prompt_token_count or 0, _u.candidates_token_count or 0),
        )
        raw_data = json.loads(response.text or "")
        reasoning_items = raw_data.get("scenes", [])
        if isinstance(reasoning_items, list):
            _apply_scene_reasoning(scenes, reasoning_items)
    except Exception as exc:
        logger.warning(f"[STORY-ADAPTATION] Job {job_id} reasoning pass failed, proceeding without reasoning: {exc}")


# RS-3 (spec §4) — bias directionGoal/directionPatternId from the Pass-1 reasoning output
# instead of trusting only the cold raw-text classification made during Pass 2.
def _rising_arc(arc_from: str, arc_to: str) -> bool:
    """Heuristic for 'rising' emotionalArc: any change in stated emotion. The free-text arc
    values aren't an ordered scale, so exact escalation can't be detected — a changed arc is
    treated as evidence of rising stakes, per spec §4's conflict_start rule."""
    return bool(arc_from) and bool(arc_to) and arc_from.strip().lower() != arc_to.strip().lower()


def _bias_goal_from_reasoning(reasoning: dict) -> str | None:
    """First-match-wins per spec §4 pseudo-code. Returns None when reasoning gives no basis
    to override — caller must then leave the existing directionGoal untouched (no regression)."""
    arc = reasoning.get("emotionalArc") or {}
    if (arc.get("to") or "").strip().lower() == "shock":
        return "shock"
    if reasoning.get("narrativeFunction") == "conflict_start" and _rising_arc(arc.get("from", ""), arc.get("to", "")):
        return "tension"
    if reasoning.get("narrativeFunction") == "emotional_transition":
        return "emotion"
    return None


def _preferred_pattern_id(goal: str, reveal_timing: str | None) -> str:
    """Prefer bookend/delayed-disclosure patterns within the goal family when revealTiming
    is withheld/delayed (spec §4); otherwise fall back to the existing goal default."""
    if reveal_timing in ("withheld", "delayed"):
        for p in get_patterns_by_goal(goal):
            name = p.get("patternName", "")
            if "bookend" in name or "withheld" in name:
                return p["id"]
    return _GOAL_DEFAULT_PATTERN[goal]


def _apply_reasoning_direction_prior(scenes: list[dict]) -> None:
    """Override directionGoal/directionPatternId using reasoning as a stronger prior than the
    cold classification. Only touches scenes where reasoning was attached (RS-2 fail-open) and
    where a rule actually matches — leaves directionMatchedTriggers/directionPatternConfidence
    untouched, since those remain diagnostics from the original classification pass."""
    for scene in scenes:
        reasoning = scene.get("reasoning")
        if not reasoning:
            continue
        biased_goal = _bias_goal_from_reasoning(reasoning)
        if biased_goal is None:
            continue
        scene["directionGoal"] = biased_goal
        scene["directionPatternId"] = _preferred_pattern_id(biased_goal, reasoning.get("revealTiming"))


# RS-4 (spec §5 Pass 2) — make clip authoring honor RS-2's reasoning/importance output.
# `focusCharacter` seeding and `ignore` suppression are pure data operations (no ambiguity in
# what "honoring" means), so they're deterministic — no LLM call, no failure surface.
# `emotionalArc` progression is a prose-quality concern (the clips' `emotionalBeat` text was
# authored without knowledge of the arc), so it goes through one more cheap, text-only,
# fail-open revision pass — same shape as RS-2's reasoning pass.
def _seed_focus_character(scene: dict) -> None:
    importance = scene.get("importance")
    primary_focus = importance.get("primaryFocus") if importance else None
    if not primary_focus:
        return
    for clip in scene.get("clips", []):
        if not clip.get("focusCharacter"):
            clip["focusCharacter"] = primary_focus


def _suppress_ignored_hints(scene: dict) -> None:
    importance = scene.get("importance")
    ignore_terms = [t.lower() for t in (importance.get("ignore") or []) if isinstance(t, str)] if importance else []
    if not ignore_terms:
        return
    for clip in scene.get("clips", []):
        for field in ("propNotes", "backgroundContext"):
            value = clip.get(field)
            if value and any(term in value.lower() for term in ignore_terms):
                clip[field] = None


CLIP_EMOTION_PROGRESSION_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "scenes": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "scene_index": {"type": "INTEGER"},
                    "clips": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "clip_index": {"type": "INTEGER"},
                                "emotional_beat": {"type": "STRING"},
                            },
                            "required": ["clip_index", "emotional_beat"],
                        },
                    },
                },
                "required": ["scene_index", "clips"],
            },
        },
    },
    "required": ["scenes"],
}


def _build_emotion_progression_prompt(qualifying_scenes: list[tuple[int, dict]]) -> str:
    blocks = []
    for scene_index, scene in qualifying_scenes:
        arc = scene["reasoning"]["emotionalArc"]
        clip_lines = "\n".join(
            f"  [clip {c.get('clipIndex', i)}] action: {c.get('action', '')} | 현재 emotional_beat: {c.get('emotionalBeat', '')}"
            for i, c in enumerate(scene.get("clips", []))
        )
        blocks.append(
            f"씬 {scene_index} (감정 아크: '{arc['from']}' → '{arc['to']}'):\n{clip_lines}"
        )
    scenes_block = "\n\n".join(blocks)
    return f"""각 씬의 클립들은 물리적 액션(action)은 그대로 두고, emotional_beat(감정 변화 한 문장)만
씬의 감정 아크(emotionalArc)를 따라 첫 클립은 시작 감정에 가깝게, 마지막 클립은 종료 감정에
가깝게 자연스럽게 진행되도록 다시 작성하세요. 액션 자체를 바꾸지 마세요.

{scenes_block}

각 씬(scene_index)과 클립(clip_index)에 대해 다시 작성된 emotional_beat를 JSON으로 출력하세요."""


def _apply_emotion_progression(scenes: list[dict], revised_scenes: list[dict]) -> None:
    for rs in revised_scenes:
        try:
            scene_index = int(rs.get("scene_index"))
        except (TypeError, ValueError):
            continue
        if not (0 <= scene_index < len(scenes)):
            continue
        clip_map = {c.get("clipIndex"): c for c in scenes[scene_index].get("clips", [])}
        for rc in rs.get("clips", []):
            try:
                clip_index = int(rc.get("clip_index"))
            except (TypeError, ValueError):
                continue
            emotional_beat = rc.get("emotional_beat")
            clip = clip_map.get(clip_index)
            if clip is not None and emotional_beat:
                clip["emotionalBeat"] = emotional_beat


async def _generate_clip_emotion_progression(job_id: str, job: JobDocument, api_key: str, scenes: list[dict]) -> None:
    """Fail-open: any failure leaves each clip's original emotionalBeat untouched."""
    qualifying = [(i, s) for i, s in enumerate(scenes) if s.get("reasoning") and s.get("clips")]
    if not qualifying:
        return
    try:
        client = genai.Client(api_key=api_key)
        response = await client.aio.models.generate_content(
            model=REASONING_MODEL_NAME,
            contents=_build_emotion_progression_prompt(qualifying),
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=CLIP_EMOTION_PROGRESSION_SCHEMA,
                temperature=0.4,
            ),
        )
        _u = response.usage_metadata
        await get_credits_service().record_credit(
            user_id=job.user_id, project_id=job.project_id, job_id=job_id,
            job_type=job.type.value, provider_id="gemini_text",
            cost_usd=get_text_cost(REASONING_MODEL_NAME, _u.prompt_token_count or 0, _u.candidates_token_count or 0),
        )
        raw_data = json.loads(response.text or "")
        revised_scenes = raw_data.get("scenes", [])
        if isinstance(revised_scenes, list):
            _apply_emotion_progression(scenes, revised_scenes)
    except Exception as exc:
        logger.warning(f"[STORY-ADAPTATION] Job {job_id} clip emotion-progression pass failed, keeping original emotionalBeat: {exc}")


def _format_rag_context(examples: list[dict]) -> str:
    if not examples:
        return ""
    lines = ["PD가 승인한 유사 각색 사례 (참고용):"]
    for i, ex in enumerate(examples, 1):
        entry = (
            f"\n[사례 {i}] 슬롯: {ex['structure_slot']} | 각색: {ex['adaptation_action']} | 강도: {ex['hook_strength']}/5"
            f"\n핵심 대사: {ex['key_line']}"
            f"\n연출 메모: {ex['transition_note']}"
        )
        if ex.get("mg_scene_type"):
            entry += f"\n장면 유형: {ex['mg_scene_type']}"
        if ex.get("mg_direction"):
            entry += f"\n카메라 연출: {ex['mg_direction']}"
        if ex.get("hook_type_en") and ex.get("hook_definition"):
            entry += f"\n훅 유형: {ex['hook_type_en']} — {ex['hook_definition']}"
        lines.append(entry)
    lines.append("\n위 사례의 각색 방식과 연출 톤을 참고하여 아래 소설을 각색하세요.")
    return "\n".join(lines)


def _example_to_ref(ex: dict) -> dict:
    """Map a retrieved RAG example (snake_case) to a camelCase RagReference dict."""
    return {
        "structureSlot": ex.get("structure_slot"),
        "adaptationAction": ex.get("adaptation_action"),
        "hookStrength": ex.get("hook_strength"),
        "keyLine": ex.get("key_line"),
        "transitionNote": ex.get("transition_note"),
        "mgSceneType": ex.get("mg_scene_type"),
        "mgDirection": ex.get("mg_direction"),
        "hookTypeEn": ex.get("hook_type_en"),
        "hookDefinition": ex.get("hook_definition"),
    }


def _build_animation_prompt(
    source_text: str,
    genre_hint: str,
    target_duration: str,
    custom_instruction: str,
    rag_context: str = "",
) -> str:
    genre_line = f"\n장르 힌트: {genre_hint}" if genre_hint else ""
    rag_section = f"\n{rag_context}\n" if rag_context else ""
    custom_line = f"\n추가 지시사항: {custom_instruction}" if custom_instruction else ""
    reference_attribution_line = (
        "\n- followsReferenceIndex: 이 씬을 각색할 때 위 참고 사례 중 하나를 직접 참고했다면 해당 사례 번호(1부터 시작, [사례 N]의 N)를 정수로 기입하세요. 참고하지 않았다면 이 필드를 생략하세요."
        if rag_context else ""
    )
    classifier_section = build_classifier_context()
    return f"""당신은 숏폼 애니메이션 각색 전문가입니다.

소설/스토리를 숏폼 애니메이션에 최적화된 구조로 재구성하세요.
{genre_line}{rag_section}
목표 영상 길이: {target_duration}
{custom_line}

각색 원칙:
- 오프닝 훅 전치: 원작에서 가장 강렬한 훅 비트(반전·배신·위기 등 reveal/climax급 사건)를 첫 장면으로 끌어오세요. 해당 비트가 원작 시간 순서상 뒤에 있더라도 가장 먼저 보여주는 것을 우선하세요. 단, 나머지 사건들은 서로의 상대적 순서를 유지하세요 (전치되는 것은 가장 강력한 훅 하나뿐입니다)
- 타임라인 배분: 목표 영상 길이({target_duration})에 비례하여 씬·클립 배치를 조율하세요. openingHook은 전체 타임라인의 약 첫 10% 구간(예: 30초 영상이라면 0~3초)에 배치하고, cliffhanger는 마지막 약 15~20% 구간(예: 30초 영상이라면 25~30초)에 배치하세요. 위 30초 예시는 비율 감각을 보여주기 위한 예시일 뿐이며, 실제 목표 길이에 맞게 비례적으로 조정하세요
- 필러 압축: 세계관 설명, 긴 독백, 부연 묘사는 자막 한 줄로 압축하거나 과감히 생략하세요. 이렇게 절약한 시간과 분량은 표정 묘사와 신체 동작 묘사에 재배분하세요
- 핵심 콘텐츠 강조: 훅, 클리프행어, 배신·위험이 걸린 비트는 시청 이탈을 막는 핵심 콘텐츠입니다. 절대 압축하거나 생략하지 말고 시각적으로 최대한 부각시키세요
- 스토리 흐름 유지: 전치된 오프닝 훅을 제외한 나머지 사건들은 서로의 상대적 순서를 존중하되, 숏폼에 맞게 불필요한 장면을 압축하세요
- 감정 페이싱: 씬 내부에서 감정의 고조와 해소를 조율하여 각 씬이 독립적으로 몰입감을 가지도록 하세요
- 클리프행어: 각 씬 말미에 다음 씬으로 당기는 요소를 삽입해 시청 이탈을 막으세요
- 각 씬에는 2~8개의 클립을 포함하세요 (총 목표 길이 기준)
- hookType: opening_hook(도입부 훅), escalation(고조), cliffhanger(클리프행어), reveal(반전/공개), climax(클라이맥스), resolution(결말)
- adaptationAction: 이 씬이 원작 텍스트로부터 어떻게 도출되었는지를 나타내는 값으로, 다음 중 하나를 반드시 기입하세요
  - keep: 원작의 순서와 내용을 거의 그대로 유지한 씬
  - reorder: 원작과 다른 시간 순서로 배치된 씬 (사건 자체는 원작 기반이지만 순서가 바뀜)
  - visualize: 원작의 짧은 묘사나 암시를 시각적으로 확장·구체화한 씬 (원작 텍스트 분량보다 훨씬 풍부하게 표현됨)
  - compress: 원작의 여러 사건/장면을 하나의 씬으로 압축한 씬
  - omit: 원작에 거의 근거가 없고 대부분 새로 창작된(필러) 씬
  각 씬을 원작에서 실제로 어떻게 가져왔는지 가장 정확히 설명하는 값을 선택하세요

액션 밀도 원칙 (각 클립에 적용):
- Visual Hook: 클립의 첫 1초에 가장 큰 시각적 변화(폭발, 빠른 줌인, Fast Motion 등)를 배치하세요
- Time-Slice Structure: 각 클립(약 5초)을 [0-1.5s / 1.5-3.5s / 3.5-5s] 3구간으로 나눠, 구간마다 카메라 앵글 또는 동작 강도가 달라지도록 구성하세요
- Double Contrast: 모든 씬 전환 시 샷 사이즈(Close-up → Wide 등)와 카메라 모드(Static → Handheld 등)를 동시에 바꾸세요
- Physics-Based Action: "싸운다"가 아니라 "주먹이 얼굴에 꽂히며 고개가 꺾이고 땀방울이 비산한다"처럼 물리적 충돌 결과를 묘사하세요

연출 계획 (direction plan) — 각 씬에 대해:
- directionArchetype: 9가지 중 하나 (pursuit/duel/impact/journey/atmosphere/reveal/confrontation/interrogation/negotiation)
- directionStyleMood: 시각적 톤과 분위기를 영어로. 'Beautiful'·'Breathtaking' 같은 감탄사 대신 'Anamorphic lens flares', 'Grainy 35mm film', 'Handheld urgency' 같은 장비·기법 용어를 사용하세요 (예: "high-contrast chiaroscuro, handheld urgency, anamorphic lens flares")
- cinematicApproach: 씬 연출 방식을 영어로 작성하되, 반드시 3단계 시각 변화(Visual Hook → 핵심 액션 → 클리프행어/전환)와 샷 사이즈·카메라 모드 전환을 명시하세요 (예: "Open with a 1s extreme close-up of clenched fists [static], cut to a wide handheld shot as the punch lands and sweat scatters, close with a pull-back revealing the crowd's reaction")
- scenePurpose: 이 씬의 감정·서사적 목적을 다음 중 하나로 태깅하세요: betrayal(배신·반전 핵심), danger(위기·위험 핵심), reveal(정보 공개·충격 폭로), regression(회귀·시간역행), confession(고백·감정 집중), awakening(각성·결심), battle(물리적 전투·액션), romance_tension(미묘한 로맨스 긴장), grief(상실·슬픔), revenge(복수·반격 예고), cliffhanger(다음 장면 궁금증). 확신이 없으면 생략해도 됩니다.{reference_attribution_line}
{classifier_section}

클립 상세 작성 원칙 — 각 씬의 clips 배열에 적용:
- 각 씬은 반드시 2~8개의 클립을 가져야 합니다
- action: 해당 클립에서 일어나는 물리적 동작을 구체적으로 묘사하세요 (예: "주먹이 얼굴에 꽂히며 고개가 꺾이고 땀방울이 비산한다")
- shotType: extreme_close_up / close_up / medium_close_up / medium / medium_wide / wide / extreme_wide / over_shoulder / pov 중 하나
- cameraMovement: static / pan / tilt / zoom_in / zoom_out / dolly / tracking / handheld 중 하나
- transitionOut: cut / smash_cut / fade / match_cut / whip_pan / dissolve 중 하나
- emotionalBeat: 이 클립에서 느껴지는 핵심 감정 변화를 한 문장으로 서술하세요
- charactersFeatured: 이 클립에 등장하는 캐릭터 이름 목록
- characterEmotions: {{"character": 캐릭터명, "emotion": 감정 상태}} 형태의 객체 배열 (예: [{{"character": "민준", "emotion": "분노와 절망이 교차하는 표정"}}])
- colorPalette: 2~3개의 색감 키워드 (한국어 또는 영어 서술 형식, 헥스코드 사용 금지, 예: ["차가운 청회색", "어두운 군청", "창백한 흰색"])
- lightingMood: 조명 분위기를 한 문장으로 (예: "역광으로 윤곽만 드러나는 실루엣 조명")
- atmosphere: 클립의 전반적 분위기와 공간감을 서술하세요
- estimatedDurationSeconds: 이 클립의 예상 재생 시간 (초, 통상 2~8초)
- dialogue (선택): 대사가 있을 경우 실제 대사 텍스트
- internalThought (선택): 캐릭터의 내면 독백이 있을 경우 텍스트
- backgroundContext (선택): 배경 장소 및 설정 설명
- propNotes (선택): 중요한 소품이나 오브젝트 메모
- soundDesignHint (선택): 음향 효과 또는 BGM 힌트
- 원작 텍스트에 등장하지 않는 캐릭터를 임의로 생성하지 마세요

소설 텍스트:
{source_text}

위 원칙에 따라 JSON으로 출력하세요."""


def _build_trailer_prompt(
    source_text: str,
    genre_hint: str,
    target_duration: str,
    custom_instruction: str,
    rag_context: str = "",
) -> str:
    genre_line = f"\n장르 힌트: {genre_hint}" if genre_hint else ""
    rag_section = f"\n{rag_context}\n" if rag_context else ""
    custom_line = f"\n추가 지시사항: {custom_instruction}" if custom_instruction else ""
    reference_attribution_line = (
        "\n- followsReferenceIndex: 이 씬을 각색할 때 위 참고 사례 중 하나를 직접 참고했다면 해당 사례 번호(1부터 시작, [사례 N]의 N)를 정수로 기입하세요. 참고하지 않았다면 이 필드를 생략하세요."
        if rag_context else ""
    )
    classifier_section = build_classifier_context()
    return f"""당신은 숏폼 트레일러 각색 전문가입니다.

소설/스토리에서 가장 자극적이고 매력적인 장면들을 선별해 트레일러 구조로 재구성하세요.
{genre_line}{rag_section}
목표 영상 길이: {target_duration}
{custom_line}

각색 원칙:
- 오프닝 훅: 원작 전체에서 가장 폭발적인 장면으로 시작하세요 (시간 순서 무시, 임팩트 최우선)
- 감정적 임팩트 순서: 시간 순서가 아닌 감정의 파고(波高) 순서로 씬을 배열하세요
- 캐릭터 부각: 주인공과 핵심 캐릭터의 매력·갈등·감정을 최대한 부각시키세요
- 하이라이트 선별: 스토리 전체에서 가장 긴장감 높은 순간들만 발췌하세요
- 여운 남기기: 결말을 직접 보여주지 말고 호기심과 궁금증을 남기며 마무리하세요
- 필러 압축: 세계관 설명, 긴 독백, 부연 묘사는 자막 한 줄로 압축하거나 과감히 생략하세요. 이렇게 절약한 시간과 분량은 표정 묘사와 신체 동작 묘사에 재배분하세요
- 핵심 콘텐츠 강조: 훅, 클리프행어, 배신·위험이 걸린 비트는 시청 이탈을 막는 핵심 콘텐츠입니다. 절대 압축하거나 생략하지 말고 시각적으로 최대한 부각시키세요
- 클리프행어: 각 씬 말미에 다음 씬으로 당기는 요소를 삽입해 시청 이탈을 막으세요
- 각 씬에는 2~8개의 클립을 포함하세요 (총 목표 길이 기준)
- hookType: opening_hook(도입부 훅), escalation(고조), cliffhanger(클리프행어), reveal(반전/공개), climax(클라이맥스), resolution(결말)
- adaptationAction: 이 씬이 원작 텍스트로부터 어떻게 도출되었는지를 나타내는 값으로, 다음 중 하나를 반드시 기입하세요
  - keep: 원작의 순서와 내용을 거의 그대로 유지한 씬
  - reorder: 원작과 다른 시간/감정 순서로 재배치된 씬 (트레일러 특성상 흔히 발생, 사건 자체는 원작 기반)
  - visualize: 원작의 짧은 묘사나 암시를 시각적으로 확장·구체화한 씬
  - compress: 원작의 여러 사건/장면을 하나의 하이라이트 씬으로 압축한 씬
  - omit: 원작에 거의 근거가 없고 대부분 새로 창작된(필러) 씬
  각 씬을 원작에서 실제로 어떻게 가져왔는지 가장 정확히 설명하는 값을 선택하세요

연출 계획 (direction plan) — 각 씬에 대해:
- directionArchetype: 9가지 중 하나 (pursuit/duel/impact/journey/atmosphere/reveal/confrontation/interrogation/negotiation)
- directionStyleMood: 시각적 톤과 분위기를 영어로 (예: "dark suspense, kinetic close-up energy")
- cinematicApproach: 씬 연출 방식 1-2문장 영어 (예: "Open with an insert cut, escalate through tight cross-cuts, resolve with a wide pull-back")
- scenePurpose: 이 씬의 감정·서사적 목적을 다음 중 하나로 태깅하세요: betrayal(배신·반전 핵심), danger(위기·위험 핵심), reveal(정보 공개·충격 폭로), regression(회귀·시간역행), confession(고백·감정 집중), awakening(각성·결심), battle(물리적 전투·액션), romance_tension(미묘한 로맨스 긴장), grief(상실·슬픔), revenge(복수·반격 예고), cliffhanger(다음 장면 궁금증). 확신이 없으면 생략해도 됩니다.{reference_attribution_line}
{classifier_section}

클립 상세 작성 원칙 — 각 씬의 clips 배열에 적용:
- 각 씬은 반드시 2~8개의 클립을 가져야 합니다
- action: 해당 클립에서 일어나는 물리적 동작을 구체적으로 묘사하세요 (예: "주먹이 얼굴에 꽂히며 고개가 꺾이고 땀방울이 비산한다")
- shotType: extreme_close_up / close_up / medium_close_up / medium / medium_wide / wide / extreme_wide / over_shoulder / pov 중 하나
- cameraMovement: static / pan / tilt / zoom_in / zoom_out / dolly / tracking / handheld 중 하나
- transitionOut: cut / smash_cut / fade / match_cut / whip_pan / dissolve 중 하나
- emotionalBeat: 이 클립에서 느껴지는 핵심 감정 변화를 한 문장으로 서술하세요
- charactersFeatured: 이 클립에 등장하는 캐릭터 이름 목록
- characterEmotions: {{"character": 캐릭터명, "emotion": 감정 상태}} 형태의 객체 배열 (예: [{{"character": "민준", "emotion": "분노와 절망이 교차하는 표정"}}])
- colorPalette: 2~3개의 색감 키워드 (한국어 또는 영어 서술 형식, 헥스코드 사용 금지, 예: ["차가운 청회색", "어두운 군청", "창백한 흰색"])
- lightingMood: 조명 분위기를 한 문장으로 (예: "역광으로 윤곽만 드러나는 실루엣 조명")
- atmosphere: 클립의 전반적 분위기와 공간감을 서술하세요
- estimatedDurationSeconds: 이 클립의 예상 재생 시간 (초, 통상 2~8초)
- dialogue (선택): 대사가 있을 경우 실제 대사 텍스트
- internalThought (선택): 캐릭터의 내면 독백이 있을 경우 텍스트
- backgroundContext (선택): 배경 장소 및 설정 설명
- propNotes (선택): 중요한 소품이나 오브젝트 메모
- soundDesignHint (선택): 음향 효과 또는 BGM 힌트
- 원작 텍스트에 등장하지 않는 캐릭터를 임의로 생성하지 마세요

소설 텍스트:
{source_text}

위 원칙에 따라 JSON으로 출력하세요."""


def _build_prompt(
    source_text: str,
    genre_hint: str,
    target_duration: str,
    custom_instruction: str,
    adaptation_mode: str = "animation",
    rag_context: str = "",
) -> str:
    if adaptation_mode == "trailer":
        return _build_trailer_prompt(source_text, genre_hint, target_duration, custom_instruction, rag_context=rag_context)
    return _build_animation_prompt(source_text, genre_hint, target_duration, custom_instruction, rag_context=rag_context)


def _build_gate_feedback(current_share: float, target_share: float) -> str:
    """Korean feedback block appended to the prompt when the regen gate fires, asking the
    model to raise the reorder/visualize ratio. current_share/target_share are fractions 0.0-1.0."""
    return (
        f"\n\n[재각색 피드백]\n"
        f"직전 결과의 reorder+visualize 비율이 {current_share * 100:.1f}%로 목표치 "
        f"{target_share * 100:.1f}%에 미치지 못했습니다. 이번에는 원작에 충실한 범위 내에서 "
        f"keep으로 분류된 씬들을 가능한 한 reorder(원작과 다른 시간/감정 순서로 재배치) 또는 "
        f"visualize(원작의 짧은 묘사·암시를 시각적으로 확장·구체화)로 적극 전환하여 "
        f"reorder+visualize 비율을 {target_share * 100:.1f}% 이상으로 높이세요. "
        f"단, 원작에 없는 사건을 새로 만들어내지 말고 각 씬의 adaptationAction 값은 실제 각색 방식을 "
        f"정확히 반영해야 합니다."
    )


def _get_api_key(job: JobDocument, custom_api_key: str | None = None) -> str:
    if custom_api_key:
        return custom_api_key
    if not settings.gemini_api_key:
        raise VideoJobError.invalid_request("No Gemini API key configured")
    return settings.gemini_api_key


def _emotions_to_dict(raw) -> dict:
    """Normalize character_emotions (array of {character, emotion} from Gemini,
    or already a dict) into a {character: emotion} map."""
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, list):
        result = {}
        for item in raw:
            if isinstance(item, dict):
                name = item.get("character")
                if name:
                    result[name] = item.get("emotion", "")
        return result
    return {}


def _to_camel_case_result(raw: dict, num_references: int = 0) -> dict:
    scenes = []
    for s in raw.get("adapted_scenes", []):
        clips = []
        for c in s.get("clips", []):
            clips.append({
                "clipIndex": c.get("clip_index", 0),
                "action": c.get("action", ""),
                "dialogue": c.get("dialogue"),
                "internalThought": c.get("internal_thought"),
                "emotionalBeat": c.get("emotional_beat", ""),
                "charactersFeatured": c.get("characters_featured", []),
                "characterEmotions": _emotions_to_dict(c.get("character_emotions")),
                "focusCharacter": c.get("focus_character"),
                "shotType": c.get("shot_type", "medium"),
                "cameraMovement": c.get("camera_movement", "static"),
                "transitionOut": c.get("transition_out", "cut"),
                "colorPalette": c.get("color_palette", []),
                "lightingMood": c.get("lighting_mood", ""),
                "atmosphere": c.get("atmosphere", ""),
                "estimatedDurationSeconds": c.get("estimated_duration_seconds", 5),
                "backgroundContext": c.get("background_context"),
                "propNotes": c.get("prop_notes"),
                "soundDesignHint": c.get("sound_design_hint"),
            })
        follows_ref_index = None
        raw_ref_idx = s.get("follows_reference_index")
        try:
            idx = int(raw_ref_idx)
            if 1 <= idx <= num_references:
                follows_ref_index = idx
        except (TypeError, ValueError):
            follows_ref_index = None

        direction_goal = s.get("direction_goal") or None
        direction_pattern_id = s.get("direction_pattern_id") or None

        # Validate goal value; ignore unknown strings
        if direction_goal not in ("shock", "tension", "emotion"):
            direction_goal = None

        # Validate pattern id against known library (must match goal prefix)
        if direction_pattern_id:
            matched = DIRECTION_PATTERNS.get(direction_pattern_id)
            if not matched:
                direction_pattern_id = None
            elif direction_goal and matched["goal"] != direction_goal:
                # Mismatch: trust the pattern id, correct the goal
                direction_goal = matched["goal"]

        # Fallback: infer goal from scenePurpose when model abstained
        if direction_goal is None:
            scene_purpose = s.get("scene_purpose")
            direction_goal = _SCENE_PURPOSE_TO_GOAL.get(scene_purpose or "", None)
        if direction_goal is not None and direction_pattern_id is None:
            direction_pattern_id = _GOAL_DEFAULT_PATTERN[direction_goal]

        scenes.append({
            "sceneTitle": s.get("scene_title", ""),
            "narrativeBeat": s.get("narrative_beat", ""),
            "hookType": s.get("hook_type", ""),
            "adaptationAction": s.get("adaptation_action") or "keep",
            "charactersFeatured": s.get("characters_featured", []),
            "directionArchetype": s.get("direction_archetype"),
            "directionStyleMood": s.get("direction_style_mood"),
            "cinematicApproach": s.get("cinematic_approach"),
            "followsReferenceIndex": follows_ref_index,
            "scenePurpose": s.get("scene_purpose"),
            "directionGoal": direction_goal,
            "directionPatternId": direction_pattern_id,
            "directionPatternConfidence": s.get("direction_pattern_confidence"),
            "directionMatchedTriggers": s.get("direction_matched_triggers"),
            "clips": clips,
        })
    total_clip_count = sum(len(s["clips"]) for s in scenes)
    return {
        "adaptedScenes": scenes,
        "genre": raw.get("genre", ""),
        "adaptationNotes": raw.get("adaptation_notes", ""),
        "estimatedTotalDuration": raw.get("estimated_total_duration", ""),
        "characterSummary": raw.get("character_summary", []),
        "totalClipCount": total_clip_count,
    }


def _action_counts(scenes: list[dict]) -> dict[str, int]:
    """Count adaptationAction values across scenes (normalizing unknowns to 'keep')."""
    actions = ["keep", "reorder", "visualize", "compress", "omit"]
    counts = {action: 0 for action in actions}
    for s in scenes:
        action = s.get("adaptationAction") or "keep"
        if action not in counts:
            action = "keep"
        counts[action] += 1
    return counts


def _reorder_visualize_share(scenes: list[dict]) -> float:
    """Return the (reorder+visualize)/total share as a fraction 0.0-1.0.

    Shared by the monitoring logger and the regen gate so the math lives in one place.
    """
    counts = _action_counts(scenes)
    total = len(scenes)
    if not total:
        return 0.0
    return (counts["reorder"] + counts["visualize"]) / total


def _log_adaptation_action_distribution(job_id: str, scenes: list[dict]) -> None:
    """Log the per-job distribution of adaptationAction values (monitoring only,
    no enforcement)."""
    counts = _action_counts(scenes)
    reorder_visualize_share = _reorder_visualize_share(scenes) * 100
    logger.info(
        f"[STORY-ADAPTATION] Job {job_id} adaptation_action distribution: "
        f"keep={counts['keep']} reorder={counts['reorder']} visualize={counts['visualize']} "
        f"compress={counts['compress']} omit={counts['omit']} "
        f"(reorder+visualize share: {reorder_visualize_share:.1f}%)"
    )


async def process_story_adaptation(
    job_id: str,
    custom_api_key: str | None = None,
    worker_id: str = "worker-1",
) -> dict:
    """
    Adapt a story for short-form animation.

    Pipeline:
    1. PENDING -> GENERATING: Call Gemini to restructure story
    2. GENERATING -> COMPLETED: Save result to Firestore

    Args:
        job_id: The job ID to process
        custom_api_key: Optional custom API key
        worker_id: ID of the worker processing this job

    Returns:
        dict with status and result information
    """
    job_queue_service = get_job_queue_service()

    logger.info(f"[{worker_id}] ========== Starting story adaptation job {job_id} ==========")

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[STORY-ADAPTATION] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    # Load source text from S3
    source_text = ""
    if job.story_adaptation_text_s3_key:
        try:
            from app.services.s3 import download_text_object
            source_text = await download_text_object(job.story_adaptation_text_s3_key)
        except Exception as exc:
            logger.warning(f"[STORY-ADAPTATION] Failed to download source text from S3: {exc}")
    if not source_text:
        source_text = job.story_adaptation_text or ""

    if not source_text:
        await job_queue_service.fail_job(job_id, "invalid_request", "No source text provided", retryable=False)
        return {"job_id": job_id, "status": "failed", "error": "No source text provided"}

    state_machine = JobStateMachine(job_id, job.status)
    state_machine.transition_to(JobStatus.GENERATING)
    await job_queue_service.update_job_status(job_id, JobStatus.GENERATING)

    api_key = _get_api_key(job, custom_api_key)

    examples: list[dict] = []
    rag_skipped: bool = job.skip_rag

    if job.skip_rag:
        rag_context = ""
        examples = []
        rag_skipped = True
        logger.info(f"[STORY-ADAPTATION] RAG skipped (skip_rag=True) for job {job_id}")
    else:
        try:
            examples = query_examples(
                genre=job.genre_hint or "general",
                source_text=source_text[:600],
                api_key=api_key,
                n_results=5,
                heldout_project_ids=settings.heldout_project_ids,
            )
            rag_context = _format_rag_context(examples)
            rag_skipped = False
            logger.info(f"[STORY-ADAPTATION] Retrieved {len(examples)} RAG examples for genre={job.genre_hint}")
        except Exception as exc:
            logger.warning(f"[STORY-ADAPTATION] RAG query failed, proceeding without context: {exc}")
            rag_context = ""
            examples = []
            rag_skipped = True

    base_prompt = _build_prompt(
        source_text=source_text,
        genre_hint=job.genre_hint or "",
        target_duration=job.target_duration or "5분",
        custom_instruction=job.custom_instruction or "",
        adaptation_mode=job.story_adaptation_mode or "animation",
        rag_context=rag_context,
    )

    async def _generate_adaptation(prompt: str) -> dict:
        """Single generate+parse with the existing exception-retry behavior for transient
        errors. Returns the camelCase result dict, or raises on non-retryable / exhausted retries."""
        max_retries = 3
        last_exc: Exception | None = None
        for attempt in range(max_retries):
            try:
                client = genai.Client(api_key=api_key)
                response = await client.aio.models.generate_content(
                    model=MODEL_NAME,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=STORY_ADAPTATION_SCHEMA,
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
                raw_data = json.loads(raw_text)
                result = _to_camel_case_result(raw_data, num_references=len(examples))
                result["ragReferences"] = [_example_to_ref(ex) for ex in examples]
                result["ragSkipped"] = rag_skipped
                return result
            except Exception as exc:
                last_exc = exc
                _, retryable = classify_exception(exc)
                logger.warning(f"[STORY-ADAPTATION] Attempt {attempt + 1}/{max_retries} failed: {exc}")
                if attempt < max_retries - 1 and retryable:
                    import asyncio
                    await asyncio.sleep(2 ** attempt)
                    continue
                raise
        # Defensive: loop always returns or raises above.
        raise last_exc if last_exc else RuntimeError("Max retries exceeded")

    try:
        # Soft regen gate: regenerate a valid-but-weak result until the reorder/visualize
        # share meets the threshold or attempts are exhausted. Disabled (no-op) when the
        # threshold is <= 0, in which case this runs exactly one generation.
        threshold = settings.story_adaptation_min_reorder_visualize_ratio
        gate_max_attempts = max(1, settings.story_adaptation_gate_max_attempts)

        best_result: dict | None = None
        best_share = -1.0
        result: dict | None = None

        for gate_attempt in range(1, gate_max_attempts + 1):
            # Check for cancellation before each generation pass.
            refreshed = await job_queue_service.get_job(job_id)
            if refreshed and refreshed.cancellation_requested:
                await job_queue_service.cancel_job(job_id)
                return {"job_id": job_id, "status": "cancelled"}

            prompt = base_prompt
            if gate_attempt > 1 and best_result is not None:
                prompt = base_prompt + _build_gate_feedback(best_share, threshold)

            result = await _generate_adaptation(prompt)
            share = _reorder_visualize_share(result["adaptedScenes"])

            if share > best_share:
                best_share = share
                best_result = result

            if threshold <= 0:
                # Gate disabled — accept first result immediately.
                break
            if share >= threshold:
                logger.info(
                    f"[STORY-ADAPTATION] Job {job_id} gate: share {share * 100:.1f}% "
                    f">= threshold {threshold * 100:.1f}%"
                )
                break
            if gate_attempt >= gate_max_attempts:
                logger.info(
                    f"[STORY-ADAPTATION] Job {job_id} gate: exhausted {gate_max_attempts} attempts, "
                    f"accepting best share {best_share * 100:.1f}%"
                )
                break
            logger.info(
                f"[STORY-ADAPTATION] Job {job_id} gate: share {share * 100:.1f}% "
                f"< threshold {threshold * 100:.1f}%, regenerating "
                f"(attempt {gate_attempt + 1}/{gate_max_attempts})"
            )

        # Use the best result seen across gate passes (highest reorder/visualize share).
        result = best_result if best_result is not None else result

        # Pass 1 (Reasoning) — spec docs/story-reasoning-schema-spec.md §5. Runs against the
        # final scenes so reasoning stays index-aligned with what's persisted. Fail-open:
        # never blocks or fails the adaptation.
        await _generate_scene_reasoning(job_id, job, api_key, result["adaptedScenes"])

        # RS-3 (spec §4) — feed the reasoning into directionGoal selection as a stronger prior
        # than the cold classification. No-op on scenes without reasoning (fail open, no
        # regression for old docs / failed reasoning passes).
        _apply_reasoning_direction_prior(result["adaptedScenes"])

        # RS-4 (spec §5 Pass 2) — clip authoring honors importance/emotionalArc. Deterministic
        # seeding/suppression first, then the fail-open emotional-progression revision pass.
        for scene in result["adaptedScenes"]:
            _seed_focus_character(scene)
            _suppress_ignored_hints(scene)
        await _generate_clip_emotion_progression(job_id, job, api_key, result["adaptedScenes"])

        # Run direction-grammar validation on the final coerced scenes.
        # DG_UNKNOWN_PATTERN and DG_GOAL_PATTERN_MISMATCH won't fire here because
        # _parse_adapted_story already coerces those fields — no double-correction.
        # HARD messages (e.g. DG_TRIPLE_SAME_GOAL) are advisory; they do not fail the job.
        dg_result = validate_direction_sequence(result["adaptedScenes"])
        result["directionValidation"] = [
            {
                "ruleId": m.rule_id,
                "severity": m.severity.value,
                "message": m.message,
                "sceneIndex": m.scene_index,
            }
            for m in dg_result.messages
        ]
        severity_counts = {
            s.value: len(msgs)
            for s, msgs in dg_result.by_severity().items()
            if msgs
        }
        if severity_counts:
            log_fn = logger.warning if not dg_result.is_valid else logger.info
            log_fn(
                f"[STORY-ADAPTATION] Job {job_id} direction-grammar validation: {severity_counts}"
            )
        else:
            logger.info(
                f"[STORY-ADAPTATION] Job {job_id} direction-grammar validation: clean"
            )

        _log_adaptation_action_distribution(job_id, result["adaptedScenes"])

        # Save result to job document
        await job_queue_service.update_story_adaptation_result(job_id, result)

        # Save to storyAdaptation Firestore collection.
        # Writes the AUTHORITATIVE per-part doc
        # (projects/{projectId}/storyAdaptation/data/parts/part_{partIndex}) — the same
        # location the frontend reads/writes as the source of truth (see
        # src/components/Mithril/services/firestore/storyAdaptation.ts getPartRef). This
        # avoids drift with the legacy root data doc.
        # When persist_result is False (comparison "without RAG context" run), skip
        # writing the per-part doc so it never clobbers the saved adaptation. The job
        # result above is written either way. Missing field on older in-flight job docs
        # is treated as True (default behavior).
        if getattr(job, "persist_result", True):
            from google.cloud.firestore_v1 import SERVER_TIMESTAMP
            from app.services.firestore import get_db
            db = get_db()
            part_index = job.part_index if job.part_index is not None else 0
            adaptation_ref = (
                db.collection("projects")
                .document(job.project_id)
                .collection("storyAdaptation")
                .document("data")
                .collection("parts")
                .document(f"part_{part_index}")
            )
            adaptation_doc = {
                "projectId": job.project_id,
                "partIndex": part_index,
                "adaptedScenes": result["adaptedScenes"],
                "genre": result["genre"],
                "adaptationNotes": result["adaptationNotes"],
                "estimatedTotalDuration": result["estimatedTotalDuration"],
                "characterSummary": result["characterSummary"],
                "totalClipCount": result["totalClipCount"],
                "ragReferences": result["ragReferences"],
                "ragSkipped": result["ragSkipped"],
                "directionValidation": result.get("directionValidation", []),
                "jobId": job_id,
                "updatedAt": SERVER_TIMESTAMP,
            }
            # createdAt is write-once: only stamp it when the doc doesn't exist yet,
            # so re-adaptation doesn't clobber the original creation time.
            existing = await adaptation_ref.get()
            if not existing.exists:
                adaptation_doc["createdAt"] = SERVER_TIMESTAMP
            await adaptation_ref.set(adaptation_doc, merge=True)
        else:
            logger.info(f"[STORY-ADAPTATION] persist_result=False — skipping authoritative storyAdaptation/data/parts/part_<partIndex> write for comparison job {job_id}")

        state_machine.transition_to(JobStatus.COMPLETED)
        await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
        logger.info(f"[STORY-ADAPTATION] Job {job_id} completed with {len(result['adaptedScenes'])} scenes, {result['totalClipCount']} clips")

        try:
            from app.config import get_settings as _get_settings
            if _get_settings().live_eval_enabled:
                from app.workers.tasks import run_live_eval_job
                await run_live_eval_job.kiq(job_id, job.type.value, result)
                logger.info(f"[STORY-ADAPTATION] Dispatched live eval task for job {job_id}")
        except Exception as _eval_exc:
            logger.warning(f"[STORY-ADAPTATION] Failed to dispatch live eval task for job {job_id}: {_eval_exc}")

        return {"job_id": job_id, "status": "completed", "result": result}

    except Exception as exc:
        error_code, retryable = classify_exception(exc)
        logger.warning(f"[STORY-ADAPTATION] Job {job_id} failed: {exc}")
        await job_queue_service.fail_job(job_id, error_code, str(exc), retryable=retryable)
        return {"job_id": job_id, "status": "failed", "error": str(exc)}
