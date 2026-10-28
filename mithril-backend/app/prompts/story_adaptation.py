"""Story Adaptation prompts and Gemini response schemas.

Pure string/schema builders — no I/O, no job/credits coupling. Used by
app.workers.handlers.story_adaptation_generation.
"""

import copy
import inspect
import json

from app.core.clip_duration import SEEDANCE_DURATIONS, parse_target_seconds
from app.core.direction_grammar import build_classifier_context
from app.core.original_dialogue import find_glossary_ids
from app.core.shot_camera import (
    PLANNABLE_CAMERA_MOVEMENTS,
    SHORT_CLIP_CAMERA_MOVEMENTS,
    SHORT_CLIP_MAX_SECONDS,
    VALID_SHOT_TYPES,
)
from app.core.story_adaptation_coverage import CoverageReport
from app.core.story_reasoning import _NARRATIVE_FUNCTIONS, _REVEAL_TIMINGS
from app.prompts.base import PromptTemplate
from app.prompts.common_rules import COMMON_RULES_HASH_EXTRA, render_common_rules
from app.prompts.direction_analysis import _direction_type_hash_extra, build_direction_type_section
from app.prompts.direction_staging import build_direction_staging_block, staging_hash_extra
from app.prompts import character_canon as _character_canon
from app.services.datasets.direction_type import DIRECTION_TYPES
from app.services.datasets.scene_tags import (
    HOOK_TYPE_VALUES,
    SCENE_PURPOSE_VALUES,
    render_hook_type_glosses,
    render_scene_purpose_glosses,
)

MODEL_NAME = "gemini-2.5-pro"
REASONING_MODEL_NAME = "gemini-2.5-flash"

# #942: `earlier` = a rewind to a time before the story's present (including the jump back after a
# moved opening hook); `flashback` = a remembered scene; `future` = a flash-forward.
TIME_FRAME_VALUES = ["present", "earlier", "flashback", "dream", "future", "imagined"]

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
                        "enum": HOOK_TYPE_VALUES,
                    },
                    "adaptation_action": {
                        "type": "STRING",
                        "enum": ["keep", "reorder", "visualize", "compress", "omit", "merge"],
                    },
                    "conversion_reason": {"type": "STRING"},
                    # #942: when the scene happens relative to the story's present, and the
                    # viewer-facing wording for it. Both optional; absent means present/unmarked.
                    "time_frame": {
                        "type": "STRING",
                        "enum": TIME_FRAME_VALUES,
                    },
                    "time_label": {"type": "STRING"},
                    # Source-provenance fields (#759, A4 sheet). Optional — the model reports
                    # what it consumed/dropped from source_text, not new adaptation work.
                    "source_excerpt": {"type": "STRING"},
                    "compression_note": {"type": "STRING"},
                    "source_segment_id": {"type": "STRING"},
                    "characters_featured": {"type": "ARRAY", "items": {"type": "STRING"}},
                    "scene_purpose": {
                        "type": "STRING",
                        "enum": SCENE_PURPOSE_VALUES,
                    },
                    "scene_tier": {
                        "type": "STRING",
                        "enum": ["standard", "filler"],
                    },
                    "follows_reference_index": {"type": "INTEGER"},
                    "direction_goal": {
                        "type": "STRING",
                        "enum": ["shock", "tension", "emotion"],
                    },
                    "direction_pattern_id": {"type": "STRING"},
                    "direction_pattern_confidence": {"type": "NUMBER"},
                    "direction_matched_triggers": {"type": "ARRAY", "items": {"type": "STRING"}},
                    # Scene-level environment (issue #643) — canonical for the whole scene;
                    # clips inherit unless they emit an override axis + env_override_reason.
                    "environment": {
                        "type": "OBJECT",
                        "properties": {
                            "location": {"type": "STRING", "enum": ["indoor", "outdoor", "vehicle", "mixed"]},
                            "time_of_day": {"type": "STRING", "enum": ["dawn", "day", "dusk", "night"]},
                            "weather": {"type": "STRING", "enum": ["clear", "rain", "snow", "fog", "storm", "none"]},
                        },
                    },
                    "clips": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "clip_index": {"type": "INTEGER"},
                                "action": {"type": "STRING"},
                                # #926: bookend intent lives here, not in `action`. Optional.
                                "callback": {
                                    "type": "OBJECT",
                                    "properties": {
                                        "scene_index": {"type": "INTEGER"},
                                        "clip_index": {"type": "INTEGER"},
                                        "kind": {"type": "STRING", "enum": ["repeat", "echo", "mirror"]},
                                        "change": {"type": "STRING"},
                                    },
                                    "required": ["scene_index", "clip_index", "kind"],
                                },
                                "dialogue": {"type": "STRING"},
                                # #937: glossary ID of who speaks `dialogue`; the thinker of
                                # `internal_thought` is `focus_character`.
                                "speaker": {"type": "STRING"},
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
                                "movement_speed": {
                                    "type": "STRING",
                                    "enum": ["walk_slow", "run_fast", "static", "erratic"],
                                },
                                "lighting_style": {
                                    "type": "STRING",
                                    "enum": ["dramatic_backlight", "soft_ambient", "harsh_spotlight"],
                                },
                                "estimated_duration_seconds": {"type": "NUMBER"},
                                # #687 (epic #686): replaces the old `shot_count: INTEGER` field.
                                # Only meaningful when the shots instruction block is present in
                                # the prompt (multi_shot_clips_enabled or clip_splitting_enabled);
                                # otherwise the model has no reason to emit this and the handler
                                # treats an absent/1-item list as single-shot. Each shot carries an
                                # explicit `subject` so the split-vs-multi-shot decision is
                                # deterministic in the handler, not a second model judgment.
                                "shots": {
                                    "type": "ARRAY",
                                    # #707 (epic #686): bounds the blast radius of relaxing the
                                    # 2-shot prompt ceiling to 5 — the absent bound was why the
                                    # defensive clamp in clip_splitting.cap_shots existed.
                                    "maxItems": 5,
                                    "items": {
                                        "type": "OBJECT",
                                        "properties": {
                                            "subject": {"type": "STRING"},
                                            "size": {"type": "STRING"},
                                            "content": {"type": "STRING"},
                                            "transition_out": {
                                                "type": "STRING",
                                                "enum": ["cut", "smash_cut", "fade", "match_cut", "whip_pan", "dissolve"],
                                            },
                                        },
                                        "required": ["subject", "content"],
                                    },
                                },
                                "background_context": {"type": "STRING"},
                                # Clip env OVERRIDES (issue #643) — leave absent to inherit the
                                # scene's environment; fill an axis only to override it, and then
                                # env_override_reason must state the story justification.
                                "location": {
                                    "type": "STRING",
                                    "enum": ["indoor", "outdoor", "vehicle", "mixed"],
                                },
                                "time_of_day": {
                                    "type": "STRING",
                                    "enum": ["dawn", "day", "dusk", "night"],
                                },
                                "weather": {
                                    "type": "STRING",
                                    "enum": ["clear", "rain", "snow", "fog", "storm", "none"],
                                },
                                "env_override_reason": {"type": "STRING"},
                                "prop_notes": {"type": "STRING"},
                                # Stage 4 pilot rules: freeze the last 2s (title / final clip),
                                # and tag clips that are hard to render (#971's A1-F codes).
                                "hold": {"type": "BOOLEAN"},
                                "difficulty_flags": {
                                    "type": "OBJECT",
                                    "properties": {
                                        "level": {"type": "INTEGER"},
                                        "codes": {
                                            "type": "ARRAY",
                                            "items": {"type": "STRING", "enum": ["A1", "A2", "B", "C", "D", "E", "F"]},
                                        },
                                    },
                                    "required": ["level", "codes"],
                                },
                            },
                            "required": ["clip_index", "action", "emotional_beat", "characters_featured", "movement_speed", "lighting_style", "estimated_duration_seconds"],
                        },
                    },
                },
                "required": ["scene_title", "narrative_beat", "hook_type", "characters_featured", "clips"],
            },
        },
        "genre": {"type": "STRING"},
        "adaptation_notes": {"type": "STRING"},
        "character_summary": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": ["adapted_scenes", "genre", "adaptation_notes", "character_summary"],
}


# B5a (#677) — curiosity/spoiler telemetry per scene. Kept OUT of the base schema on
# purpose: the control arm of the A/B must see the byte-identical schema it sees today,
# since an optional property still nudges the model. `build_story_adaptation_schema`
# splices these in only when the flag is on, and they are never `required` — a scene
# that omits them is valid.
_OPEN_QUESTION_SCENE_PROPS = {
    "open_question_count": {"type": "INTEGER"},
    "spoiler_score": {"type": "NUMBER"},
}


# #970 — the location a scene is set in, a glossary ID (`L_...`). Kept out of the base schema for
# the same reason as the B5a fields; spliced in only when place continuity is on. Never required:
# a scene with no fitting place leaves it out.
_PLACE_SCENE_PROPS = {
    "place_id": {"type": "STRING"},
}


def build_story_adaptation_schema(
    open_question_fields_enabled: bool = False,
    place_continuity_enabled: bool = False,
) -> dict:
    """Response schema for the main adaptation call.

    Returns `STORY_ADAPTATION_SCHEMA` unchanged when every flag is off, so the control
    arm and every pre-#677 caller are unaffected. When one is on, returns a deep-ish copy
    with that flag's scene properties added (the copy only forks the nodes on the mutation
    path — nothing shared is written to).
    """
    extra: dict = {}
    if open_question_fields_enabled:
        extra.update(_OPEN_QUESTION_SCENE_PROPS)
    if place_continuity_enabled:
        extra.update(_PLACE_SCENE_PROPS)
    if not extra:
        return STORY_ADAPTATION_SCHEMA

    scenes = STORY_ADAPTATION_SCHEMA["properties"]["adapted_scenes"]
    items = scenes["items"]
    return {
        **STORY_ADAPTATION_SCHEMA,
        "properties": {
            **STORY_ADAPTATION_SCHEMA["properties"],
            "adapted_scenes": {
                **scenes,
                "items": {
                    **items,
                    "properties": {**items["properties"], **extra},
                },
            },
        },
    }


# Pass 1 (Reasoning) — spec docs/story-reasoning-schema-spec.md §5. Emits SceneReasoning +
# ImportanceRanking per scene, keyed to the scenes Pass 2 (adaptation) will produce. Prompted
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


ACTION_SCRIPT_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        # Episode-level (#704, spec Part B §5.1). Optional — the whole action-script
        # pass is fail-open, so a miss here just leaves the EVS projection without
        # episodeGoal/emotionCurve rather than failing the job.
        "episode_goal": {"type": "STRING"},
        "emotion_curve": {"type": "STRING"},
        "scenes": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "scene_index": {"type": "INTEGER"},
                    # #704 (spec §5.2): array of beats, not one continuous string —
                    # Part C's shot breakdown consumes this per beat.
                    "action_script": {"type": "ARRAY", "items": {"type": "STRING"}},
                    "clips": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "clip_index": {"type": "INTEGER"},
                                "clip_narrative": {"type": "STRING"},
                            },
                            "required": ["clip_index", "clip_narrative"],
                        },
                    },
                },
                "required": ["scene_index", "action_script", "clips"],
            },
        },
    },
    "required": ["scenes"],
}


# Pass B (direction) — spec docs/story-adaptation-narrative-direction-split-spec.md §2-3
# (issue #653/SAS-2). B-owned fields only: directorial intent (scene) + visual/atmosphere/
# sound (clip). No authority over narrative content, scene order, hookType, or
# adaptationAction — those are frozen by Pass A and merged back untouched (see
# _apply_direction, app/core/story_reasoning.py).
DIRECTION_PASS_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "scenes": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "scene_index": {"type": "INTEGER"},
                    "direction_archetype": {
                        "type": "STRING",
                        "enum": ["pursuit", "duel", "impact", "journey", "atmosphere", "reveal", "confrontation", "interrogation", "negotiation"],
                    },
                    "direction_style_mood": {"type": "STRING"},
                    "cinematic_approach": {"type": "STRING"},
                    # EVS new scene fields (#686/#691): free-text, optional. directing_intent
                    # feeds #687's subject-split decision + storyboard composition; emotion is
                    # the scene-level emotional flow, distinct from clip-level emotional_beat.
                    "directing_intent": {"type": "STRING"},
                    "emotion": {"type": "STRING"},
                    # Episode Video Script scene-tier promotion (#686/#690): all optional —
                    # clips inherit via app.core.production_context's effective_* resolvers
                    # when their own per-clip field is absent (#643 pattern).
                    "movement": {
                        "type": "STRING",
                        "enum": ["static", "pan", "tilt", "zoom_in", "zoom_out", "dolly", "tracking"],
                    },
                    "shot_transition": {
                        "type": "STRING",
                        "enum": ["cut", "smash_cut", "fade", "match_cut", "whip_pan", "dissolve"],
                    },
                    "sound_cue": {"type": "STRING"},
                    "rhythm": {
                        "type": "STRING",
                        "enum": ["climax_explosive", "slow_burn", "fast_paced", "steady"],
                    },
                    "clips": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "clip_index": {"type": "INTEGER"},
                                "color_palette": {"type": "ARRAY", "items": {"type": "STRING"}},
                                "lighting_mood": {"type": "STRING"},
                                "atmosphere": {"type": "STRING"},
                                "transition_out": {
                                    "type": "STRING",
                                    "enum": ["cut", "smash_cut", "fade", "match_cut", "whip_pan", "dissolve"],
                                },
                                "sound_design_hint": {"type": "STRING"},
                            },
                            "required": ["clip_index", "color_palette", "lighting_mood", "atmosphere", "transition_out"],
                        },
                    },
                },
                "required": ["scene_index", "direction_archetype", "direction_style_mood", "cinematic_approach", "clips"],
            },
        },
    },
    "required": ["scenes"],
}


def _build_direction_shot_plan_schema() -> dict:
    """Pass B schema plus a per-clip shot plan (#969). `movement` and `camera_movement` leave out
    `handheld`: v1.1 bans camera shake on every direction type."""
    schema = copy.deepcopy(DIRECTION_PASS_SCHEMA)
    scene_props = schema["properties"]["scenes"]["items"]["properties"]
    scene_props["movement"]["enum"] = list(PLANNABLE_CAMERA_MOVEMENTS)
    clip_items = scene_props["clips"]["items"]
    clip_items["properties"]["shot_size"] = {"type": "STRING", "enum": list(VALID_SHOT_TYPES)}
    clip_items["properties"]["camera_movement"] = {"type": "STRING", "enum": list(PLANNABLE_CAMERA_MOVEMENTS)}
    clip_items["required"] = [*clip_items["required"], "shot_size", "camera_movement"]
    return schema


DIRECTION_SHOT_PLAN_SCHEMA = _build_direction_shot_plan_schema()


# Global tier foundation (issue #635, epic #634) — pass-0 whole-story inference, frozen
# before the per-scene call and injected as a hard constraint into both prompt builders below.
# genre is NOT inferred here (#920): the work's genre is picked once by the user and frozen from
# job.genre_hint, so it cannot drift between parts. Only tech_level and visual_theme are inferred.
GLOBAL_CONTEXT_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "tech_level": {
            "type": "STRING",
            "enum": ["low_tech", "modern", "sci_fi_advanced"],
        },
        "visual_theme": {
            "type": "STRING",
            "enum": ["neon_dark", "pastel_bright", "monochrome", "vintage"],
        },
    },
    "required": ["tech_level", "visual_theme"],
}


def _build_global_context_prompt(source_text: str) -> str:
    """Cheap pass-0 prompt: read (a sample of) the whole story once and infer the
    project-wide production context that must stay frozen across every scene. Truncates to
    the first 4000 chars — more context than the RAG query's 600-char slice (this needs to
    see enough of the story to judge tech_level/visual_theme), but still small vs. the full
    per-scene adaptation call."""
    sample = source_text[:4000]
    return f"""당신은 스토리 프로덕션 분석가입니다. 아래 소설/스토리 전체를 훑어보고, 이 작품
전체에 일관되게 적용될 프로덕션 컨텍스트를 한 번만 판단하세요. 이 값은 이후 모든 씬에
고정된 제약으로 적용되므로, 개별 장면이 아닌 작품 전체를 기준으로 판단하세요.

- tech_level: 이 작품 세계관의 기술 수준 — low_tech(전근대/저기술), modern(현대/동시대),
  sci_fi_advanced(미래/고도로 발달한 기술) 중 하나
- visual_theme: 이 작품의 전반적인 비주얼 톤 — neon_dark(네온·어둡고 강렬한 대비),
  pastel_bright(파스텔·밝고 부드러운 톤), monochrome(무채색·저채도), vintage(빈티지·클래식한
  질감) 중 하나

소설 텍스트 (일부):
{sample}

위 기준에 따라 JSON으로 출력하세요."""


def _build_global_constraints_line(global_context: dict) -> str:
    """Render the frozen pass-0 result as a hard-constraint line injected into both
    per-scene prompt builders. `global_context` is the camelCase dict produced by
    _generate_global_context (genre/techLevel/visualTheme)."""
    genre = global_context.get("genre") or ""
    tech_level = global_context.get("techLevel") or ""
    visual_theme = global_context.get("visualTheme") or ""
    if not (genre or tech_level or visual_theme):
        return ""
    return (
        f"\n[전역 제약 (고정, 모순 금지)] 이 작품 전체에 걸쳐 다음 값과 모순되지 않게 각색하세요: "
        f"genre={genre}, tech_level={tech_level}, visual_theme={visual_theme}"
    )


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


# #687 (epic #686): only injected when multi_shot_clips_enabled or clip_splitting_enabled
# is on. Off by default — without this block the model has no instruction to ever emit
# `shots`, so estimatedDurationSeconds stays on the 5/8/10 grid unchanged. Replaces the old
# shot_count instruction: the model no longer decides split-vs-multi-shot itself, it only
# declares each shot's subject, and the handler branches deterministically on whether the
# subjects match.
_SHOTS_INSTRUCTION = """- shots (선택, 기본값 없음 = 이 클립은 단일 shot): 이 클립 안에 뚜렷이 구분되는 시각적
  순간이 여러 개 있을 때만 2~5개의 shot 객체 배열로 작성하세요.
  각 shot은 {{subject, size, content, transitionOut}}을 가집니다 — subject는 그 shot에서 화면을
  실제로 채우는 인물/사물(예: "용", "루안", "왕관"), size는 샷 사이즈(예: "Extreme Close-up"),
  content는 그 shot에서 벌어지는 내용, transitionOut은 그 shot이 끝나는 방식입니다.
  **subject를 정직하게 판단하세요 — 이 값이 이후 처리(분리할지, 한 클립으로 유지할지)를 결정합니다:**
  - 두 shot의 subject가 동일한 물리적 대상이면 (예: 굴러가던 왕관 → 같은 왕관이 튕겨 멈춤) 하나의
    연속된 사건이므로 두 shot을 그대로 작성하세요. 참조 이미지 한 장으로 두 shot 모두 성립합니다.
  - 두 shot의 subject가 서로 다른 대상이면 (예: 용의 눈 클로즈업 → 인간이 고개를 드는 순간) 참조
    이미지 한 장으로는 두 번째 shot의 주체가 화면에 존재하지 않으므로, 각기 독립된 시각적 사건입니다.
    이 경우에도 그대로 두 shot을 작성하세요 — 분리 여부는 이후 단계에서 자동으로 결정됩니다.
  대부분의 클립은 shots 필드를 생략합니다(단일 shot)."""


# B5a (#677): only injected when story_adaptation_open_question_fields_enabled is on.
# Off by default — without this block the model is never asked for either field, and the
# schema doesn't carry them either (see build_story_adaptation_schema), so the control
# arm is byte-identical to today's prompt. Deliberately worded as measurement-only:
# these are telemetry the Gate 4 judge (B5b) will read, NOT new adaptation objectives.
# The model must not change how it adapts a scene in order to move either number.
_OPEN_QUESTION_INSTRUCTION = """- openQuestionCount: 이 씬을 본 직후 시청자에게 아직 답이 주어지지 않은 궁금증(미해결 질문)이 몇 개 남는지 0 이상의 정수로 기입하세요. 이 씬에서 새로 생긴 질문뿐 아니라 앞 씬에서 넘어와 아직 해소되지 않은 질문도 함께 세되, 이 씬에서 답이 밝혀진 질문은 빼세요. 클리프행어 직후에는 보통 이 값이 커집니다.
- spoilerScore: 이 씬이 원작의 핵심 반전·결말을 미리 노출하는 정도를 0.0~1.0 사이의 소수로 기입하세요 (0.0 = 전혀 노출하지 않음, 1.0 = 핵심 반전을 그대로 드러냄).
- 위 두 값은 각색 품질을 측정하기 위한 관찰용 지표입니다. 이 숫자를 좋게 만들려고 각색 방식(씬 순서, adaptationAction, 클립 구성)을 바꾸지 마세요 — 각색은 위 원칙 그대로 수행하고, 그 결과를 있는 그대로 측정해 기입하세요."""


# #970: place continuity. A part can begin in the middle of a scene the previous part placed
# somewhere and name no place for its first lines; the model then invents one (a gallery for
# Suwan's yard). Only injected when story_adaptation_place_continuity_enabled is on; the section
# follows the source text. The carried-place sentences are left out when there is nothing to
# carry (the first part, or a previous part with no location tag) and the rest stays.
_PLACE_CARRIED_LINE = (
    "이 파트 앞부분의 장소: 이 파트는 장소를 말하지 않고 시작할 수 있습니다. "
    "직전 파트의 마지막 장소는 {place}입니다. "
    "원작이 다른 장소를 말하기 전까지의 씬은 이 장소에서 이어집니다.\n"
)
_PLACE_CONTINUITY_INSTRUCTION = (
    "각 씬의 place_id에는 이 파트 본문에 나오는 L_ 장소 ID 또는 위 장소를 쓰세요. "
    "맞는 장소가 없으면 비워 두세요. 원작에 없는 장소(예: 미술관, 카페)를 지어내지 마세요. "
    "backgroundContext는 place_id의 장소를 묘사해야 합니다."
)


def _build_place_section(
    place_continuity_enabled: bool,
    carried_place_id: str | None = None,
    carried_place_name: str | None = None,
) -> str:
    """The #970 place section, or "" when the flag is off (the prompt is then byte-identical)."""
    if not place_continuity_enabled:
        return ""
    carried_line = ""
    if carried_place_id:
        place = f"{carried_place_id} ({carried_place_name})" if carried_place_name else carried_place_id
        carried_line = _PLACE_CARRIED_LINE.format(place=place)
    return f"\n\n장소 규칙:\n{carried_line}{_PLACE_CONTINUITY_INSTRUCTION}"


# #942: scene time markers. The instruction goes in both modes; the rewind rule only in
# animation, since a trailer orders scenes by impact rather than time.
_TIME_FRAME_INSTRUCTION = """- timeFrame (선택): 이 씬이 이야기의 현재 시점에서 일어나는 일이면 present(또는 생략), 아니면 다음 중 하나를 기입하세요: earlier(현재보다 앞선 시점으로 되돌아간 씬), flashback(인물의 회상 씬), dream(꿈 씬), future(미래를 앞서 보여주는 씬), imagined(인물의 상상·망상 씬). 현재가 아닌 씬(과거·꿈·미래·상상)에는 반드시 present가 아닌 timeFrame을 기입하세요.
- timeLabel (선택): 시청자에게 보여줄 짧은 시간 표지입니다(예: "5개월 전", "3년 전", "꿈"). 원작에 "N개월 전", "* * * 과거" 같은 시간 표지가 있으면 그 표현을 timeLabel에 그대로 옮기고 절대 생략하지 마세요. 원작에 표현이 없으면 지어낸 수치 대신 "과거", "꿈" 처럼 짧게 쓰고, 원작과 같은 언어로 쓰세요."""

_TIME_FRAME_REWIND_RULE = """- 오프닝 훅 전치 직후 되감기: 오프닝 훅을 원작보다 앞으로 전치했다면, 바로 다음 씬은 반드시 timeFrame을 earlier로 하고 timeLabel에 얼마나 앞선 시점으로 돌아가는지를 쓰세요. 원작이 시점 차이를 밝히고 있거나 원작에서 알 수 있으면(예: 원작의 "다음 날"에서 하루 전임을 알 수 있음) 그 표현을 쓰고, 알 수 없으면 지어낸 시점 대신 "그 전", "이전" 처럼만 쓰세요."""


# Clip budget. Rebalancing (`core/clip_duration.py`) can only shorten clips, never drop
# them, so the clip COUNT is the model's call alone — and 8 clips can never fit 30s on a
# 5s-floor grid. State the ceiling as a number derived from the target instead of
# leaving "목표 영상 길이" for the model to divide out. `recommended` assumes the 8s
# floor that core/standard clips snap to.
#
# The over-budget instruction differs by mode (#910). Animation must cover the source
# start to end (#906), so it compresses evenly and never drops a stretch. A trailer picks
# highlights and hides the ending by design, so leaving parts out is fine there and it
# keeps the plain "fewer scenes" wording.
def _build_clip_budget_line(target_duration: str, adaptation_mode: str = "animation") -> str:
    target_seconds = parse_target_seconds(target_duration)
    if not target_seconds:
        return ""
    min_clip = SEEDANCE_DURATIONS[0]
    max_clips = max(1, target_seconds // min_clip)
    recommended = max(1, min(max_clips, round(target_seconds / 8)))
    # Every scene but the animation's one-clip opening hook needs at least 2 clips, so the
    # clip cap also caps the scene count. Stating it saves the model from planning scenes
    # first and finding the clip total over budget afterwards.
    if adaptation_mode == "trailer":
        max_scenes = max(1, max_clips // 2)
        hook_exception = ""
    else:
        max_scenes = max(1, 1 + (max_clips - 1) // 2)
        hook_exception = "(오프닝 훅 씬은 1개라 제외) "
    if adaptation_mode == "trailer":
        over_budget = "예산을 넘을 것 같으면 씬 수를 줄이고 merge·compress·omit으로 압축하세요."
    else:
        over_budget = (
            "예산을 넘을 것 같으면 원작 전체에 걸쳐 고르게 merge·compress·omit으로 압축하세요. "
            "씬 수를 줄이더라도 어느 한 구간(특히 뒷부분)을 통째로 빼지 마세요."
        )
    return (
        f"\n클립 예산 (엄격 준수): 목표 길이는 {target_seconds}초입니다. 모든 클립 길이의 합계가 "
        f"{target_seconds}초를 넘지 않아야 하며, 클립 최소 길이가 {min_clip}초이므로 전체 클립 수"
        f"(모든 씬 합계)는 최대 {max_clips}개입니다. 핵심·일반 씬의 클립은 보통 8초 이상으로 "
        f"확정되므로 {recommended}개 내외를 권장합니다. 이 총량 제한은 아래 '씬당 클립 수' "
        f"규칙보다 우선합니다 — {over_budget}\n"
        f"씬 수는 최대 {max_scenes}개입니다: 씬마다 최소 2개의 클립이 필요하므로 {hook_exception}"
        f"씬이 그보다 많으면 클립 합계가 예산을 넘습니다. 씬을 나누기 전에 클립 총량 "
        f"{max_clips}개 이하를 먼저 정하고 씬에 배분하세요. 출력하기 전에 모든 씬의 클립 수를 합산해 "
        f"{max_clips}개 이하인지 확인하고, 넘으면 씬을 합치세요."
    )


# Source-provenance fields (#759, A4 sheet spec A4b_원작별_작성규칙). sourceSegmentId's
# format and compressionNote's semantics both branch by source type — do not collapse
# to one regex/sentence, the spec is explicit that this breaks parsing downstream.
_SOURCE_PROVENANCE_INSTRUCTION_NOVEL = """- sourceExcerpt: 이 씬이 각색한 원작 구간에서 원문 그대로 2~3문장을 인용하세요. 첫 문장은 반드시 그 구간이 시작되는 지점의 문장이어야 합니다 — 이 씬에서 compress·omit으로 줄이거나 생략한 앞부분까지 포함해, 이 씬이 다루는 원작 구간의 맨 처음 문장입니다. 그 문장이 공백·문장부호를 빼고 15자 미만이거나(예: 짧은 대사 한 줄) 원작에 같은 문장이 여러 번 나오면, 구간 안에서 그 뒤에 처음 나오는 15자 이상의 문장을 첫 문장으로 쓰세요. 나머지 1~2문장은 이 씬의 핵심 문장을 인용하세요. 요약하지 말고 원작 문장을 그대로 가져오세요. 원작에 C_로 시작하는 ID 태그(예: C_SUARE_PRESENT_ADULT)가 있으면 이름으로 바꾸지 말고 태그 그대로 인용하세요.
- compressionNote: 이 씬을 만들며 원작에서 무엇이 제거되었는지 한 줄로 요약하세요 (어떤 서술/묘사/문단이 생략되었는지). 아무것도 생략하지 않았다면(keep) "없음"으로 기입하세요.
- sourceSegmentId: 이 씬이 원작 어디에서 왔는지 나타내는 식별자를 "seg_{episode}_{paragraph}" 형식으로 기입하세요 (예: seg_13_004 = 13화 4번째 문단). episode는 주어지지 않으면 1로 기입하고, paragraph는 원작 텍스트 내 문단 순번(1부터)입니다."""

_SOURCE_PROVENANCE_INSTRUCTION_IMAGE = """- sourceExcerpt: 이 씬이 각색된 원작 컷들의 내용을 산문으로 서술하세요. 컷 안의 대사는 따옴표로 그대로 인용하세요.
- compressionNote: 원작 컷 수가 이 씬에서 몇 개의 클립으로 압축되었는지 "N컷 → M컷" 형식으로 기입하세요 (예: "12컷 → 3컷"). 압축이 없었다면(keep) "없음"으로 기입하세요.
- sourceSegmentId: 이 씬이 원작 어디에서 왔는지 나타내는 식별자를 "ep{episode}_c{cut}" 형식으로 기입하세요 (예: ep13_c042 = 13화 42번째 컷)."""

# #937 (epic #899): dialogue / internalThought hold only what the character says or
# thinks, as in the original. The speaker goes in `speaker`, never in front of the line.
_DIALOGUE_INSTRUCTION = """- dialogue (선택): 대사가 있을 경우, 인물이 실제로 말하는 대사만 원작 그대로 기입하세요.
  · 화자 이름·ID를 대사 앞에 붙이지 마세요 ("C_SUWAN_PRESENT: 너 최악이야." 금지 → "너 최악이야."). 화자는 speaker 필드에 적습니다.
  · 한 클립의 dialogue는 한 명의 화자만의 말입니다. 두 인물이 대사를 주고받으면 화자마다 별도 클립으로 나누고, 한 dialogue에 두 화자의 말을 섞지 마세요.
  · 대사 안에 글로서리 ID(C_·L_·I_로 시작하는 식별자)를 쓰지 마세요. 인물 ID는 화자가 원작에서 그 인물을 부르는 이름(호칭·조사 포함)으로, 장소 ID는 일상적인 낱말(예: 병원, 집)로 적으세요.
- speaker (선택): dialogue의 화자 인물 ID. dialogue가 있으면 반드시 채우고, 없으면 생략하세요.
- internalThought (선택): 캐릭터의 내면 독백이 있을 경우, 인물이 실제로 생각하는 말만 원작 그대로 기입하세요. 화자 접두어와 글로서리 ID는 dialogue와 같은 규칙으로 금지입니다. 생각하는 인물은 focusCharacter입니다."""

# Gate ON (#977): the speaker-prefix and glossary-ID bullets are common rule 2.
_DIALOGUE_INSTRUCTION_COMMON = """- dialogue (선택): 대사가 있을 경우, 인물이 실제로 말하는 대사만 원작 그대로 기입하세요.
  · 한 클립의 dialogue는 한 명의 화자만의 말입니다. 두 인물이 대사를 주고받으면 화자마다 별도 클립으로 나누고, 한 dialogue에 두 화자의 말을 섞지 마세요.
- speaker (선택): dialogue의 화자 인물 ID. dialogue가 있으면 반드시 채우고, 없으면 생략하세요.
- internalThought (선택): 캐릭터의 내면 독백이 있을 경우, 인물이 실제로 생각하는 말만 원작 그대로 기입하세요. 생각하는 인물은 focusCharacter입니다."""

_ORIGINAL_DIALOGUE_RULE = """- 위 "원문 대사" 블록은 이 파트 대사의 원문입니다. 블록에 있는 대사는 dialogue와 internalThought에 따옴표를 빼고 글자 그대로 복사하세요. 단어를 빼거나 바꾸거나 지어내지 마세요.
- 블록에 없는 대사는 소설 텍스트에서 가져오되, 위 dialogue 규칙(화자 접두어 금지, 글로서리 ID 대신 원작의 이름·낱말)을 지키세요."""


# #954: the character fields hold glossary IDs, never display names. The source text is
# IdConverter-tagged, so the model copies the tag; the example list pins the exact spelling
# (including time variants such as _PAST / _PRESENT) the downstream stages join on.
_ORIGINAL_DIALOGUE_RULE_COMMON = """- 위 "원문 대사" 블록은 이 파트 대사의 원문입니다. 블록에 있는 대사는 dialogue와 internalThought에 따옴표를 빼고 글자 그대로 복사하세요. 단어를 빼거나 바꾸거나 지어내지 마세요.
- 블록에 없는 대사는 소설 텍스트에서 가져오되, 공통 규칙 2를 지키세요."""


_CHARACTER_ID_INSTRUCTION = """- charactersFeatured: 이 클립에 등장하는 인물의 ID 목록. 이름이 아니라 소설 텍스트의 C_로 시작하는 ID를 철자 그대로 쓰세요.
- characterEmotions: {"character": 인물 ID, "emotion": 감정 상태} 형태의 객체 배열. character에도 이름이 아니라 ID를 쓰세요 (예: [{"character": "C_SUWAN_PRESENT", "emotion": "분노와 절망이 교차하는 표정"}])
- focusCharacter, speaker, 씬 레벨 charactersFeatured(scene.charactersFeatured, 이 씬 전체에 등장하는 인물)도 같은 ID 규칙을 따릅니다. 같은 인물이라도 시점이 다른 ID(예: _PAST와 _PRESENT)는 서로 다른 ID이므로, 이 클립의 시점에 맞는 ID를 고르세요.
- 인물 필드에는 이름(예: 수완)이나 설명(예: 태섭과 수완의 상호작용)을 쓰지 마세요. 아래 dialogue 규칙의 "글로서리 ID 대신 원작의 이름"은 dialogue와 internalThought 텍스트에만 적용되며, 인물 필드는 항상 ID입니다."""


def _build_character_id_section(source_text: str) -> str:
    """The `등장 인물 ID` block: every character ID tagged in this part's source (#954).

    Empty when the source carries no `C_` tag (untagged or image-to-video text), leaving
    the prompt with the ID rule but without a list to choose from.
    """
    ids = [i for i in find_glossary_ids(source_text) if i.startswith("C_")]
    if not ids:
        return ""
    return "\n\n등장 인물 ID (이 파트의 소설 텍스트에 등장하는 ID, 인물 필드에는 이 중에서만 고르세요):\n" + "\n".join(ids)


def _build_original_dialogue_section(original_lines: list[str] | None, common_rules: bool = False) -> str:
    """The `원문 대사` block: this part's quoted lines in their original wording (#937).

    Stage 35 only sees IdConverter-tagged text, where a name is a glossary ID, so the
    speaker's own form of address and particle are gone. Empty when no original lines
    were recovered, leaving the prompt without the block and without the copy rule.
    """
    if not original_lines:
        return ""
    body = "\n".join(original_lines)
    rule = _ORIGINAL_DIALOGUE_RULE_COMMON if common_rules else _ORIGINAL_DIALOGUE_RULE
    return f"\n\n원문 대사 (원작 표현 그대로):\n{body}\n{rule}"


# Stage 4 rewrite (PD/CEO "2_업데이트_Stage4_미스릴용_현재형식", 2026-10-28): a short
# condition list plus the manual-pilot rules (hold, difficultyFlags, match cut, ...) in
# place of the worked example and the long principle list. Field definitions reuse the
# existing constants. Data blocks (character IDs, 원문 대사, place, canon, RAG) and the
# flag-gated shots / openQuestion lines still splice in; with all of them empty the
# rendered text is the PD file. Common rules always render here — `common_rules` only
# matters to the trailer builder now.
_ANIMATION_CONDITIONS = """# 조건
- 원작 처음부터 끝까지 다뤄. 뒷부분을 다음 편으로 미루지 말고, 시간이 모자라면 전체를 고르게 줄여.
- 원작에서 제일 강렬한 순간(반전·배신·위기) 하나를 클립 1개로 맨 앞에 보여줘(훅). 그다음부터는 원작 처음으로 돌아가서 순서대로 가.
- 훅으로 보여준 순간은 원작 제자리에서 다시 나오게 하되, 똑같이 반복하지 말고 훅에서는 몰랐던 정보나 의미를 더해.
- 마지막 15~20% 구간은 다음 편이 궁금해지는 장면으로 끝내.
- 세계관 설명·긴 독백은 줄이고, 아낀 시간을 표정과 몸 연기에 써. 훅·배신·위기 장면은 줄이지 마.
- 클립 길이는 5초(동작 1개), 8초(동작 1개+전환), 10초(동작 2개+전환) 중 하나. 전체 합계는 {target}{object_particle} 넘지 마. 클립 수는 최대 (목표 초 ÷ 5)개, 권장 (목표 초 ÷ 7.5)개 내외로 (60초 = 최대 12개·권장 8개, 90초 = 최대 18개·권장 12개).
- 중요한 대사나 사건 뒤에는 대사 없는 반응 클립을 하나 넣어.
- 원작 대사는 그대로 쓰고, 한 클립에는 한 사람 대사만 넣어.
- 원작에 없는 사건이나 인물은 만들지 마.
- 씬마다 아래 연출 패턴 목록에서 하나를 골라서, 그 패턴의 비트 순서대로 클립을 배치해."""

_PILOT_CONDITIONS = """# 파일럿에서 추가한 조건 (영상 단계 문제 예방)
- 클립의 첫 1초에 가장 큰 시각적 변화를 둬.
- 인물 의상이 평소(캐릭터 시트)와 다르면(교복, 잠옷, 어린 시절 옷 등) action에 의상을 적어.
- 대사 없는 클립은 dialogue와 speaker를 비우고, action에 말하는 입 모양을 쓰지 마.
- 정지 구간: 영상의 마지막 클립과 제목이 들어갈 클립(보통 훅 바로 다음) 두 개에 "hold": true를 달고 8초 이상으로 잡아. action 끝에 "마지막 2초는 화면이 멈춘 채 유지된다"를 적고, 그 2초에는 대사를 넣지 마.
- 이야기에 꼭 필요한 등장·소멸(괴물이 나타나거나 사라짐, 인물이 빛으로 사라짐, 중요한 소품 등장)은 다른 동작과 섞지 말고 클립 하나를 따로 줘.
- 변신·순간이동·환경 전환·크기 변화처럼 한 클립에 담기 어려운 변환은 "변환 전" 클립과 "변환 후" 클립 2개로 나눠. 두 클립도 클립 수 안에 넣어.
- 매치컷: 같은 이미지(뻗은 손, 같은 물건 등)로 바로 붙은 두 클립을 이을 때만, 두 action에 그 이미지를 똑같이 적고 propNotes에 "매치컷: …"으로 남겨.
- difficultyFlags(선택): 영상으로 만들기 어려운 클립에 표시만 해. 동작을 빼거나 바꾸지는 마.
  · 레벨 2: A2 두 인물의 움직이는 신체 접촉(받아 안기, 밀치기, 부딪힘) / B 소품 상태 변화(문 열고 닫기, 물건 건네기) / C 두 인물이 한 화면에서 주고받는 연기 / D 한 클립 안에서 장소 이동
  · 레벨 1: A1 정지된 접촉(손잡기, 기대기) / E 생성·소멸·크기 변화 / F 정밀한 손동작(새끼손가락 약속). 레벨 1이 두 개 이상이면 레벨 2
  · 형식: {"level": 1|2, "codes": ["A2", "B"]}"""

_ANIMATION_OUTPUT_FORMAT = """# 출력 형식
JSON 하나로만 출력해줘. 서사 내용은 소설과 같은 언어로 써.
scenes[] 각 씬:
- sceneTitle, narrativeBeat
- hookType: opening_hook / escalation / reveal / climax / resolution / cliffhanger
- adaptationAction: keep / reorder / visualize / compress / omit / merge
- scenePurpose(선택), sceneTier: standard / filler
- timeFrame, timeLabel: 훅은 future, 훅 바로 다음 씬은 earlier + "그 전날"·"그 전" 같은 시간 표지
- sourceExcerpt(원문 2~3문장 그대로), compressionNote(뺀 것 한 줄), sourceSegmentId({segment_format})
- directionGoal(shock / tension / emotion), directionPatternId
- environment: location, timeOfDay, weather
- charactersFeatured
- clips[] 각 클립:
  - action: 화면에 보이는 동작만 구체적으로 ("주먹이 얼굴에 꽂히며 고개가 꺾인다" 수준). 다른 클립이나 순서는 언급하지 마.
  - dialogue, speaker, internalThought (있을 때만)
  - estimatedDurationSeconds: 5 / 8 / 10
  - movementSpeed: walk_slow / run_fast / static / erratic
  - emotionalBeat, charactersFeatured, characterEmotions, focusCharacter
  - lightingStyle: dramatic_backlight / soft_ambient / harsh_spotlight
  - callback: 훅을 다시 보여주는 클립만 {{"scene_index":0,"clip_index":0,"kind":"repeat|echo|mirror","change":"달라진 점"}}
  - backgroundContext, propNotes (선택)
  - hold (해당 클립만 true), difficultyFlags (선택)
  - location / timeOfDay / weather + envOverrideReason (씬 환경과 달라질 때만)"""

_CLIP_DETAIL_INSTRUCTION = """클립 상세 작성 원칙 — 각 씬의 clips 배열에 적용:
- 각 씬은 2~8개의 클립을 가져야 합니다. 단, 오프닝 훅 씬은 예외로 정확히 1개이며, 클립 예산 때문에 불가피하면 다른 씬도 더 적게 둘 수 있습니다
- action: 해당 클립에서 일어나는 물리적 동작을 구체적으로 묘사하세요 (예: "주먹이 얼굴에 꽂히며 고개가 꺾이고 땀방울이 비산한다")
  · action에는 이 클립에서 화면에 보이는 것만 쓰세요. 오프닝·훅·다른 클립·다른 씬·클립 번호, 그리고 "첫 장면"·"처음 장면"·"마지막 장면" 같은 순서 표현을 언급하지 마세요 (예: "오프닝 훅처럼", "클립 3이 반복된다", "첫 장면의 수술 자국" 금지 — 대신 "왼쪽 옆구리의 수술 자국"처럼 그 대상을 직접 묘사하세요).
  · 이 클립이 앞선 샷을 반복하거나 되울리는 경우에도 그 샷을 누가·무엇을·어디서 하는지 처음부터 다시 완전하게 묘사하세요. action을 읽는 쪽은 다른 클립을 볼 수 없습니다.
- callback (선택): 이 클립이 앞선 클립으로 의도적으로 돌아가는 경우(opening_repeated_with_new_meaning, same_object_new_meaning, opening_emotion_completed 같은 수미상관 비트)에만 채우세요. {"scene_index": 대상 씬의 출력 순서 인덱스, "clip_index": 그 씬 clips 배열 안의 인덱스, "kind": "repeat"|"echo"|"mirror", "change": 이번에 달라지는 점 (원작과 같은 언어)}. 반드시 출력 순서상 앞쪽 클립을 가리켜야 합니다. 해당 없으면 생략하세요. 수미상관 의도는 action이 아니라 callback에 적습니다.
  · 훅의 순간을 원작의 제자리에서 다시 다루는 클립(훅 해소)은 반드시 훅 클립(scene_index 0, clip_index 0)을 가리키는 callback을 채우고, change에는 훅에서는 알 수 없던 새로운 정보나 달라진 의미를 비워 두지 말고 적으세요. 훅과 똑같이 반복하는 것은 허용되지 않습니다.
  · kind=repeat: 같은 샷을 다시 보여줍니다 — 같은 장소·인물·구도이며, change에 적은 점만 달라집니다.
  · kind=echo: 다른 샷이지만 대상 클립의 구체적인 시각 요소(소품·동작·이미지)를 화면에 다시 사용합니다. 그 요소가 무엇인지 change에 적으세요.
  · kind=mirror: 대상 클립의 구도를 뒤집습니다 — 위치가 바뀌거나, 힘의 관계가 역전되거나, 같은 연출을 반대편에서 보여줍니다.
  · 화면에 보이는 요소를 하나도 공유하지 않는 유사성(분위기·주제·감정의 평행)은 callback이 아닙니다. 이 경우 callback을 생략하세요.
- movementSpeed: 이 클립의 동작 속도감 — walk_slow(느긋하고 절제된 페이싱) / run_fast(긴급하고 추격전 같은 에너지) / static(정지·움직임 없는 고정 숏) / erratic(불규칙하고 예측 불가능한 혼돈스러운 움직임) 중 하나
- emotionalBeat: 이 클립에서 느껴지는 핵심 감정 변화를 한 문장으로 서술하세요"""

_CLIP_DETAIL_INSTRUCTION_TAIL = """- lightingStyle: 조명 카테고리 — dramatic_backlight(강한 역광/실루엣) / soft_ambient(부드럽고 확산된 은은한 조명) / harsh_spotlight(강한 직사광 스포트라이트, 고대비) 중 하나
- environment (씬 레벨, scene.environment): 이 씬 전체의 기본 환경을 씬마다 한 번만 지정하세요 — location(indoor/outdoor/vehicle/mixed), timeOfDay(dawn/day/dusk/night), weather(clear/rain/snow/fog/storm/none). 같은 씬의 모든 클립은 기본적으로 이 환경을 상속합니다.
- 클립의 location / timeOfDay / weather (선택, 오버라이드 전용): 씬 환경과 동일하면 **반드시 비워 두세요** (상속됨). 스토리상 이 클립에서 환경이 실제로 바뀔 때만(예: 인물이 실내에서 실외로 나감, 시간 경과) 바뀐 축만 채우고, envOverrideReason에 그 사유를 반드시 적으세요. 씬 환경과 같은 값을 클립마다 반복해서 채우지 마세요 — 이렇게 해야 씬 내 연속성이 구조적으로 보장됩니다.
- 클립 길이별 전개 구조 (엄격 준수): 각 클립이 담는 내용의 양은 배정한 길이와 반드시 일치해야 합니다.
  · 5초 = 정확히 1개의 액션 비트. 단일 동작 또는 표정 하나. 전개(development) 없음.
  · 8초 = 1개 액션 비트 + 짧은 전환 1개. 시작-전개 2단계 구조.
  · 10초 = 최대 2개 액션 비트 + 전환 1개. 코어 씬의 멀티컷 시퀀스에 적합.
  5초 분량에 10초짜리 전개를 욱여넣거나, 10초 클립을 5초 분량 내용으로 늘어뜨리는 것은 모두 하드 실패입니다.
- estimatedDurationSeconds: 위 '클립 길이별 전개 구조'에 따라, 이 클립이 담은 액션 비트 수를 기준으로 5·8·10초 중 하나를 추정하세요 (비트 없음/단일 동작=5, 1비트+전환=8, 2비트+전환=10). 실제 생성 길이는 이후 단계에서 5/8/10초 격자로 확정됩니다."""

_CLASSIFIER_OUTPUT_FIELDS_MARKER = "\n\n출력 필드 (scene 객체에 추가):"


def _object_particle(word: str) -> str:
    """을 after a final consonant (5분을), 를 otherwise (30초를)."""
    last = word[-1:]
    if "가" <= last <= "힣":
        return "을" if (ord(last) - ord("가")) % 28 else "를"
    return "을"


def _build_animation_prompt(
    source_text: str,
    genre_hint: str,
    target_duration: str,
    custom_instruction: str,
    rag_context: str = "",
    global_constraints: str = "",
    multi_shot_enabled: bool = False,
    open_question_fields_enabled: bool = False,
    clip_split_enabled: bool = False,
    image_to_video: bool = False,
    original_dialogue_lines: list[str] | None = None,
    place_continuity_enabled: bool = False,
    carried_place_id: str | None = None,
    carried_place_name: str | None = None,
    common_rules: bool = False,
) -> str:
    target_seconds = parse_target_seconds(target_duration)
    target = f"{target_seconds}초" if target_seconds else target_duration
    rag_section = f"\n{rag_context}\n" if rag_context else ""
    reference_attribution_line = (
        "\n- followsReferenceIndex: 이 씬을 각색할 때 위 참고 사례 중 하나를 직접 참고했다면 해당 사례 번호(1부터 시작, [사례 N]의 N)를 정수로 기입하세요. 참고하지 않았다면 이 필드를 생략하세요."
        if rag_context else ""
    )
    shot_count_line = f"\n{_SHOTS_INSTRUCTION}" if (multi_shot_enabled or clip_split_enabled) else ""
    open_question_line = (
        f"\n{_OPEN_QUESTION_INSTRUCTION}" if open_question_fields_enabled else ""
    )
    source_provenance = (
        _SOURCE_PROVENANCE_INSTRUCTION_IMAGE if image_to_video else _SOURCE_PROVENANCE_INSTRUCTION_NOVEL
    )
    output_format = _ANIMATION_OUTPUT_FORMAT.format(
        segment_format="ep화_c컷" if image_to_video else "seg_화_문단",
    )
    original_dialogue_section = _build_original_dialogue_section(original_dialogue_lines, common_rules=True)
    place_section = _build_place_section(place_continuity_enabled, carried_place_id, carried_place_name)
    character_id_section = _build_character_id_section(source_text)
    # The classifier's "출력 필드" tail moves up into the field definitions; the pattern
    # list keeps its own section.
    classifier_body, classifier_fields = build_classifier_context().split(_CLASSIFIER_OUTPUT_FIELDS_MARKER, 1)
    classifier_fields = _CLASSIFIER_OUTPUT_FIELDS_MARKER.strip() + classifier_fields
    return f"""{render_common_rules("story_adaptation")}

# 역할
너는 웹소설을 숏폼 애니메이션으로 각색하는 시나리오 작가야.

# 작업
아래 소설 텍스트를 {target} 분량의 숏폼 2D 애니메이션 1편으로 각색해서, 씬·클립 단위 JSON으로 줘.
장르: {genre_hint or "없음"} / 추가 지시: {custom_instruction or "없음"}{global_constraints}{rag_section}

{_ANIMATION_CONDITIONS.format(target=target, object_particle=_object_particle(target))}

{_PILOT_CONDITIONS}

{output_format}


# 필드 정의 (현재 미스릴 Stage 4와 같은 값만 써)
씬 태깅 — 각 씬에 대해:
- scenePurpose: 이 씬에서 일어나는 일(감정·서사적 목적)을 다음 중 하나로 태깅하세요: {render_scene_purpose_glosses()}
  - reveal(공개)과 cliffhanger(클리프행어)는 hookType 전용이며 scenePurpose에는 쓰지 않습니다. 인물이 스스로 숨겨진 사실을 찾아내면 discovery, 숨겨진 사실이 관객·상대에게 드러나면 hookType reveal입니다.
  - 연애 감정의 고백은 romance_tension으로 태깅하고, confession은 숨기고 있던 사실을 털어놓을 때만 사용하세요.
  - 확신이 없으면 생략해도 됩니다.{reference_attribution_line}
- sceneTier: 이 씬의 정보 밀도를 standard 또는 filler 중 하나로 태깅하세요 (핵심 반전·위기·클리프행어급 씬은 별도로 자동 분류되므로 여기서는 태깅하지 마세요)
  - standard: 고조·갈등·대화 등 일반적인 스토리 진행 씬
  - filler: 세계관 설명, 이동, 분위기 조성 등 정보 밀도가 낮은 씬{open_question_line}
{_TIME_FRAME_INSTRUCTION}
- 원작 출처 기록 (반드시 기입):
{source_provenance}

{classifier_fields}

{_CLIP_DETAIL_INSTRUCTION}
{_CHARACTER_ID_INSTRUCTION}
{_CLIP_DETAIL_INSTRUCTION_TAIL}{shot_count_line}
{_DIALOGUE_INSTRUCTION_COMMON}

- backgroundContext (선택): 배경 장소 및 설정 설명
- propNotes (선택): 중요한 소품이나 오브젝트 메모

# 연출 패턴 목록{classifier_body}


# 소설 텍스트
{source_text}{character_id_section}{original_dialogue_section}{place_section}
"""


def _build_trailer_prompt(
    source_text: str,
    genre_hint: str,
    target_duration: str,
    custom_instruction: str,
    rag_context: str = "",
    global_constraints: str = "",
    multi_shot_enabled: bool = False,
    open_question_fields_enabled: bool = False,
    clip_split_enabled: bool = False,
    image_to_video: bool = False,
    original_dialogue_lines: list[str] | None = None,
    place_continuity_enabled: bool = False,
    carried_place_id: str | None = None,
    carried_place_name: str | None = None,
    common_rules: bool = False,
) -> str:
    genre_line = f"\n장르 힌트: {genre_hint}" if genre_hint else ""
    rag_section = f"\n{rag_context}\n" if rag_context else ""
    custom_line = f"\n추가 지시사항: {custom_instruction}" if custom_instruction else ""
    reference_attribution_line = (
        "\n- followsReferenceIndex: 이 씬을 각색할 때 위 참고 사례 중 하나를 직접 참고했다면 해당 사례 번호(1부터 시작, [사례 N]의 N)를 정수로 기입하세요. 참고하지 않았다면 이 필드를 생략하세요."
        if rag_context else ""
    )
    shot_count_line = f"\n{_SHOTS_INSTRUCTION}" if (multi_shot_enabled or clip_split_enabled) else ""
    open_question_line = (
        f"\n{_OPEN_QUESTION_INSTRUCTION}" if open_question_fields_enabled else ""
    )
    source_provenance_line = (
        f"\n{_SOURCE_PROVENANCE_INSTRUCTION_IMAGE}" if image_to_video else f"\n{_SOURCE_PROVENANCE_INSTRUCTION_NOVEL}"
    )
    original_dialogue_section = _build_original_dialogue_section(original_dialogue_lines, common_rules)
    common_block = render_common_rules("story_adaptation") + "\n\n" if common_rules else ""
    dialogue_instruction = _DIALOGUE_INSTRUCTION_COMMON if common_rules else _DIALOGUE_INSTRUCTION
    filler_compress_line = (
        "- 필러 압축: 세계관 설명, 긴 독백, 부연 묘사는 과감히 생략하세요. 이렇게 절약한 시간과 분량은 표정 묘사와 신체 동작 묘사에 재배분하세요"
        if common_rules else
        "- 필러 압축: 세계관 설명, 긴 독백, 부연 묘사는 자막 한 줄로 압축하거나 과감히 생략하세요. 이렇게 절약한 시간과 분량은 표정 묘사와 신체 동작 묘사에 재배분하세요"
    )
    invent_language_lines = "" if common_rules else """
- 원작 텍스트에 등장하지 않는 캐릭터를 임의로 생성하지 마세요
- 언어 규칙 (반드시 준수): sceneTitle, narrativeBeat, action, dialogue, internalThought,
  emotionalBeat, backgroundContext, propNotes 등 서사 내용을 담는 모든 필드는 위 지시문이나
  각색 예시가 한국어라도 그 언어를 따르지 말고, 반드시 아래 "소설 텍스트"와 동일한 언어로
  작성하세요 — 번역하지 마세요."""
    place_section = _build_place_section(place_continuity_enabled, carried_place_id, carried_place_name)
    character_id_section = _build_character_id_section(source_text)
    classifier_section = build_classifier_context()
    staging_section = build_direction_staging_block(genre_hint, adaptation_mode="trailer")
    clip_budget_line = _build_clip_budget_line(target_duration, adaptation_mode="trailer")
    no_invent_sentence = "" if common_rules else " 원작에 없는\n사건은 절대 창작하지 말 것."
    return f"""{common_block}당신은 숏폼 트레일러 각색 전문가입니다.

소설/스토리에서 가장 자극적이고 매력적인 장면들을 선별해 트레일러 구조로 재구성하세요.
{genre_line}{global_constraints}{rag_section}
목표 영상 길이: {target_duration}{clip_budget_line}
{custom_line}

**[각색 예시 - 아래 발췌문과 결과를 참고하여 동일한 수준의 각색 강도를 적용하세요]**
원작 발췌 (시간 순):
"민준은 3년 전 그 사건 이후로 검을 놓았다. 오늘도 도장 바닥을 다시 닦으며 하루를 보냈다.
그날 저녁, 이상한 편지 한 통이 도착했다. '네 아버지는 살해당했다.' 민준의 손이 떨렸다.
다음 날 그는 사부를 찾아가 진실을 물었다. 사부는 침묵했다. 그날 밤, 사부가 남긴 유품 상자
속에서 3년 전 사건 현장 사진을 발견했다 - 범인은 다름 아닌 자신의 형이었다."

각색 결과 (JSON 요약, 감정 파고 순 - 시간 순 아님):
- 씬1 [opening_hook, reorder]: 형의 정체를 알게 되는 순간(원작 마지막 문단)을 최우선 배치
  - 원작 전체에서 가장 폭발적인 반전이므로 시간 순서를 완전히 무시하고 맨 앞으로
- 씬2 [reveal, visualize]: 편지를 열고 손이 떨리는 순간을 감각적으로 확장 - 임팩트 직후 긴장을
  다시 끌어올리는 두 번째 파고
- 씬3 [escalation, compress]: 사부에게 진실을 캐묻는 장면의 핵심만 추려 축소 (도장 생활 등 다른
  씬은 아예 발췌하지 않음 - 이 씬 자체는 축소된 내용만으로도 재구성 가능)
- 씬4 [cliffhanger, omit]: 유품 상자를 여는 손까지만 보여주고, 상자 속 사진과 결말(대면/복수)은
  드러내지 않음 - 축소된 내용만으로는 사건을 재구성할 수 없고 다음 장면을 궁금하게 만드는
  최소한의 연결고리만 남음
핵심 요점: (1) 시간 순서가 아닌 감정 파고 순서로 배열할 것 (2) 가장 자극적인 장면만 발췌하고
일상·설명 장면은 과감히 생략할 것 (3) 결말을 직접 보여주지 말고 여운을 남길 것 (4) 정보가
보존되는 축소는 compress, 정보가 사실상 소실되는 축소만 omit으로 구분할 것.{no_invent_sentence}

각색 원칙:
- 오프닝 훅: 원작 전체에서 가장 폭발적인 장면으로 시작하세요 (시간 순서 무시, 임팩트 최우선)
- 감정적 임팩트 순서: 시간 순서가 아닌 감정의 파고(波高) 순서로 씬을 배열하세요
- 캐릭터 부각: 주인공과 핵심 캐릭터의 매력·갈등·감정을 최대한 부각시키세요
- 하이라이트 선별: 스토리 전체에서 가장 긴장감 높은 순간들만 발췌하세요
- 여운 남기기: 결말을 직접 보여주지 말고 호기심과 궁금증을 남기며 마무리하세요
{filler_compress_line}
- 핵심 콘텐츠 강조: 훅, 클리프행어, 배신·위험이 걸린 비트는 시청 이탈을 막는 핵심 콘텐츠입니다. 절대 압축하거나 생략하지 말고 시각적으로 최대한 부각시키세요
- 클리프행어: 각 씬 말미에 다음 씬으로 당기는 요소를 삽입해 시청 이탈을 막으세요
- 각 씬에는 2~8개의 클립을 포함하세요 (총 목표 길이 기준). 클립 예산이 주어진 경우 전체 클립 수 상한이 이 범위보다 우선합니다 — 목표 길이가 짧으면 씬 수와 씬당 클립 수를 줄이세요.
- hookType: 이 씬의 에피소드 내 위치를 다음 중 하나로 기입하세요: {render_hook_type_glosses()}
- adaptationAction: 이 씬이 원작 텍스트로부터 어떻게 도출되었는지를 나타내는 값으로, 다음 중 하나를 반드시 기입하세요
  - keep: 원작의 순서와 내용을 거의 그대로 유지한 씬
  - reorder: 원작과 다른 시간/감정 순서로 재배치된 씬 (트레일러 특성상 흔히 발생, 내용 자체는 변경 없음)
  - visualize: 원작의 짧은 묘사나 암시를 구체적인 액션이 있는 여러 클립으로 확장한 씬
  - compress: 하나의 씬 길이를 줄이되, 축소된 내용만 보고도 원작 사건을 재구성할 수 있는 씬
  - omit: 정보 손실이 커서 축소된 내용만으로는 원작 사건을 재구성할 수 없고, 다음 씬으로 넘어가기 위한 최소한의 연결고리만 남은 씬 (compress보다 더 강한 축소)
  - merge: 원작에서 별도로 서술된 2개 이상의 사건/씬을 하나의 하이라이트 씬으로 결합한 씬 (compress와 다름 - compress는 하나의 씬을 줄이는 것이고, merge는 여러 씬을 하나로 합치는 것입니다)
  compress vs omit 판단 기준: 축소된 씬만 보고도 원작 사건을 재구성할 수 있다면 compress, 재구성이 불가능하고 다음 씬으로 넘어가기 위한 최소한의 연결고리만 남았다면 omit입니다.
  각 씬을 원작에서 실제로 어떻게 가져왔는지 가장 정확히 설명하는 값을 선택하세요

씬 태깅 — 각 씬에 대해:
- scenePurpose: 이 씬에서 일어나는 일(감정·서사적 목적)을 다음 중 하나로 태깅하세요: {render_scene_purpose_glosses()}
  - reveal(공개)과 cliffhanger(클리프행어)는 hookType 전용이며 scenePurpose에는 쓰지 않습니다. 인물이 스스로 숨겨진 사실을 찾아내면 discovery, 숨겨진 사실이 관객·상대에게 드러나면 hookType reveal입니다.
  - 연애 감정의 고백은 romance_tension으로 태깅하고, confession은 숨기고 있던 사실을 털어놓을 때만 사용하세요.
  - 확신이 없으면 생략해도 됩니다.{reference_attribution_line}
- sceneTier: 이 씬의 정보 밀도를 standard 또는 filler 중 하나로 태깅하세요 (핵심 반전·위기·클리프행어급 씬은 별도로 자동 분류되므로 여기서는 태깅하지 마세요)
  - standard: 고조·갈등·대화 등 일반적인 스토리 진행 씬
  - filler: 세계관 설명, 이동, 분위기 조성 등 정보 밀도가 낮은 씬{open_question_line}
{_TIME_FRAME_INSTRUCTION}
- 원작 출처 기록 (반드시 기입):{source_provenance_line}
{classifier_section}

{staging_section}

클립 상세 작성 원칙 — 각 씬의 clips 배열에 적용:
- 각 씬은 반드시 2~8개의 클립을 가져야 합니다
- action: 해당 클립에서 일어나는 물리적 동작을 구체적으로 묘사하세요 (예: "주먹이 얼굴에 꽂히며 고개가 꺾이고 땀방울이 비산한다")
  · action에는 이 클립에서 화면에 보이는 것만 쓰세요. 오프닝·훅·다른 클립·다른 씬·클립 번호, 그리고 "첫 장면"·"처음 장면"·"마지막 장면" 같은 순서 표현을 언급하지 마세요 (예: "오프닝 훅처럼", "클립 3이 반복된다", "첫 장면의 수술 자국" 금지 — 대신 "왼쪽 옆구리의 수술 자국"처럼 그 대상을 직접 묘사하세요).
  · 이 클립이 앞선 샷을 반복하거나 되울리는 경우에도 그 샷을 누가·무엇을·어디서 하는지 처음부터 다시 완전하게 묘사하세요. action을 읽는 쪽은 다른 클립을 볼 수 없습니다.
- callback (선택): 이 클립이 앞선 클립으로 의도적으로 돌아가는 경우(opening_repeated_with_new_meaning, same_object_new_meaning, opening_emotion_completed 같은 수미상관 비트)에만 채우세요. {{"scene_index": 대상 씬의 출력 순서 인덱스, "clip_index": 그 씬 clips 배열 안의 인덱스, "kind": "repeat"|"echo"|"mirror", "change": 이번에 달라지는 점 (원작과 같은 언어)}}. 반드시 출력 순서상 앞쪽 클립을 가리켜야 합니다. 해당 없으면 생략하세요. 수미상관 의도는 action이 아니라 callback에 적습니다.
  · kind=repeat: 같은 샷을 다시 보여줍니다 — 같은 장소·인물·구도이며, change에 적은 점만 달라집니다.
  · kind=echo: 다른 샷이지만 대상 클립의 구체적인 시각 요소(소품·동작·이미지)를 화면에 다시 사용합니다. 그 요소가 무엇인지 change에 적으세요.
  · kind=mirror: 대상 클립의 구도를 뒤집습니다 — 위치가 바뀌거나, 힘의 관계가 역전되거나, 같은 연출을 반대편에서 보여줍니다.
  · 화면에 보이는 요소를 하나도 공유하지 않는 유사성(분위기·주제·감정의 평행)은 callback이 아닙니다. 이 경우 callback을 생략하세요.
- movementSpeed: 이 클립의 동작 속도감 — walk_slow(느긋하고 절제된 페이싱) / run_fast(긴급하고 추격전 같은 에너지) / static(정지·움직임 없는 고정 숏) / erratic(불규칙하고 예측 불가능한 혼돈스러운 움직임) 중 하나
- emotionalBeat: 이 클립에서 느껴지는 핵심 감정 변화를 한 문장으로 서술하세요
{_CHARACTER_ID_INSTRUCTION}
- lightingStyle: 조명 카테고리 — dramatic_backlight(강한 역광/실루엣) / soft_ambient(부드럽고 확산된 은은한 조명) / harsh_spotlight(강한 직사광 스포트라이트, 고대비) 중 하나
- environment (씬 레벨, scene.environment): 이 씬 전체의 기본 환경을 씬마다 한 번만 지정하세요 — location(indoor/outdoor/vehicle/mixed), timeOfDay(dawn/day/dusk/night), weather(clear/rain/snow/fog/storm/none). 같은 씬의 모든 클립은 기본적으로 이 환경을 상속합니다.
- 클립의 location / timeOfDay / weather (선택, 오버라이드 전용): 씬 환경과 동일하면 **반드시 비워 두세요** (상속됨). 스토리상 이 클립에서 환경이 실제로 바뀔 때만(예: 인물이 실내에서 실외로 나감, 시간 경과) 바뀐 축만 채우고, envOverrideReason에 그 사유를 반드시 적으세요. 씬 환경과 같은 값을 클립마다 반복해서 채우지 마세요 — 이렇게 해야 씬 내 연속성이 구조적으로 보장됩니다.
- 클립 길이별 전개 구조 (엄격 준수): 각 클립이 담는 내용의 양은 배정한 길이와 반드시 일치해야 합니다.
  · 5초 = 정확히 1개의 액션 비트. 단일 동작 또는 표정 하나. 전개(development) 없음.
  · 8초 = 1개 액션 비트 + 짧은 전환 1개. 시작-전개 2단계 구조.
  · 10초 = 최대 2개 액션 비트 + 전환 1개. 코어 씬의 멀티컷 시퀀스에 적합.
  5초 분량에 10초짜리 전개를 욱여넣거나, 10초 클립을 5초 분량 내용으로 늘어뜨리는 것은 모두 하드 실패입니다.
- estimatedDurationSeconds: 위 '클립 길이별 전개 구조'에 따라, 이 클립이 담은 액션 비트 수를 기준으로 5·8·10초 중 하나를 추정하세요 (비트 없음/단일 동작=5, 1비트+전환=8, 2비트+전환=10). 실제 생성 길이는 이후 단계에서 5/8/10초 격자로 확정됩니다.{shot_count_line}
{dialogue_instruction}
- backgroundContext (선택): 배경 장소 및 설정 설명
- propNotes (선택): 중요한 소품이나 오브젝트 메모{invent_language_lines}

소설 텍스트:
{source_text}{character_id_section}{original_dialogue_section}{place_section}

위 원칙에 따라 JSON으로 출력하세요."""


def _build_prompt(
    source_text: str,
    genre_hint: str,
    target_duration: str,
    custom_instruction: str,
    adaptation_mode: str = "animation",
    rag_context: str = "",
    global_constraints: str = "",
    multi_shot_enabled: bool = False,
    clip_split_enabled: bool = False,
    open_question_fields_enabled: bool = False,
    image_to_video: bool = False,
    original_dialogue_lines: list[str] | None = None,
    place_continuity_enabled: bool = False,
    carried_place_id: str | None = None,
    carried_place_name: str | None = None,
    common_rules: bool = False,
) -> str:
    if adaptation_mode == "trailer":
        return _build_trailer_prompt(source_text, genre_hint, target_duration, custom_instruction, rag_context=rag_context, global_constraints=global_constraints, multi_shot_enabled=multi_shot_enabled, open_question_fields_enabled=open_question_fields_enabled, clip_split_enabled=clip_split_enabled, image_to_video=image_to_video, original_dialogue_lines=original_dialogue_lines, place_continuity_enabled=place_continuity_enabled, carried_place_id=carried_place_id, carried_place_name=carried_place_name, common_rules=common_rules)
    return _build_animation_prompt(source_text, genre_hint, target_duration, custom_instruction, rag_context=rag_context, global_constraints=global_constraints, multi_shot_enabled=multi_shot_enabled, open_question_fields_enabled=open_question_fields_enabled, clip_split_enabled=clip_split_enabled, image_to_video=image_to_video, original_dialogue_lines=original_dialogue_lines, place_continuity_enabled=place_continuity_enabled, carried_place_id=carried_place_id, carried_place_name=carried_place_name, common_rules=common_rules)
    

def _build_gate_feedback(current_share: float, target_share: float) -> str:
    """Korean feedback block appended to the prompt when the regen gate fires. Asks the model
    to judge narrative validity BEFORE converting a keep scene, and to state a conversion_reason
    when it can't be converted, rather than force-converting keep scenes to hit the ratio.
    current_share/target_share are fractions 0.0-1.0."""
    return (
        f"\n\n[재각색 피드백]\n"
        f"직전 결과의 reorder+visualize 비율이 {current_share * 100:.1f}%로 목표치 "
        f"{target_share * 100:.1f}%에 미치지 못했습니다.\n\n"
        f"이번에는 keep으로 분류된 모든 씬을 다음 순서로 다시 검토하세요:\n"
        f"1. 이 씬을 reorder 또는 visualize로 전환할 경우 인과관계, 인물관계, 독자의 이해도가 "
        f"깨지지 않는지 먼저 판단하세요.\n"
        f"2. 전환 후에도 스토리가 자연스럽게 성립한다면 reorder 또는 visualize로 전환하세요.\n"
        f"3. 전환 시 스토리가 깨지거나 인과관계 모순이 생긴다면 adaptationAction을 keep으로 "
        f"유지하고, conversionReason 필드에 전환하지 않은 구체적인 이유를 기입하세요.\n"
        f"4. 목표 비율({target_share * 100:.1f}%)은 반드시 달성해야 하는 할당량이 아니라 지향점입니다 - "
        f"전환 가능한 모든 씬을 전환해도 목표치에 못 미치더라도, 숫자를 맞추기 위해 스토리를 "
        f"억지로 깨뜨리지 마세요.\n\n"
        f"원작에 없는 사건을 새로 만들어내지 말고, 각 씬의 adaptationAction 값은 실제 각색 방식을 "
        f"정확히 반영해야 합니다."
    )


def build_gap_feedback(report: CoverageReport) -> str:
    """Korean feedback block appended to the prompt on the coverage retry (#909), naming
    each uncovered stretch by position and opening text. Empty when there is nothing to
    ask for — only a `partial` report with gaps produces feedback. Sibling of
    `_build_gate_feedback`; the report comes from `core/story_adaptation_coverage.py`."""
    if report.status != "partial" or not report.gaps:
        return ""
    lines = [
        "\n\n[재각색 피드백]",
        "직전 결과에는 원작의 아래 구간을 다루는 씬이 하나도 없었습니다. "
        "원작을 처음부터 끝까지 각색해야 합니다.\n",
    ]
    for i, gap in enumerate(report.gaps, start=1):
        lines.append(
            f"{i}. 원작의 {gap.start_ratio * 100:.0f}%~{gap.end_ratio * 100:.0f}% 구간 "
            f'(시작: "{gap.preview}")'
        )
    lines.append(
        "\n위 구간마다 씬을 최소 하나 이상 포함하세요. 모든 문장을 각색할 필요는 없으며 "
        "merge·compress·omit으로 압축해도 됩니다. 다만 구간 전체를 통째로 빼지는 마세요. "
        "원작에 없는 사건을 새로 만들어내지 말고, 각 씬의 sourceExcerpt는 원문 그대로 인용하세요."
    )
    return "\n".join(lines)


def build_order_feedback(displaced: list[dict]) -> str:
    """Korean feedback block appended to the prompt on the order retry (#944), naming each
    scene that played out of source order by its position and title. Empty when nothing is
    displaced. Sibling of `build_gap_feedback`; `displaced` items are
    `{"index": int (0-based scene position), "title": str, "preview": str}`."""
    if not displaced:
        return ""
    lines = [
        "\n\n[재각색 피드백]",
        "직전 결과에서 아래 씬들이 원작의 순서와 어긋나 있었습니다. 오프닝 훅 한 컷을 제외한 "
        "모든 사건은 원작의 순서를 그대로 따라야 합니다.\n",
    ]
    for i, item in enumerate(displaced, start=1):
        title = (item.get("title") or "").strip()
        preview = (item.get("preview") or "").strip()
        label = f"{item.get('index', 0) + 1}번째 씬"
        if title:
            label += f" ({title})"
        lines.append(f"{i}. {label}" + (f' - 원작 시작: "{preview}"' if preview else ""))
    lines.append(
        "\n위 씬들을 원작에서 등장하는 순서대로 다시 배치하세요. 오프닝 훅은 첫 씬의 한 클립으로만 "
        "허용되며, 그 이후에는 원작의 처음부터 끝까지 순서대로 진행해야 합니다. 원작에 없는 사건을 "
        "새로 만들어내지 말고, 각 씬의 sourceExcerpt는 원문 그대로 인용하세요."
    )
    return "\n".join(lines)


def _build_reasoning_prompt(scenes: list[dict], common_rules: bool = False) -> str:
    """Build the Pass 1 reasoning prompt from already-adapted scenes (spec §5)."""
    scene_lines = []
    for i, s in enumerate(scenes):
        clip_actions = "; ".join(c.get("action", "") for c in s.get("clips", []) if c.get("action"))
        scene_lines.append(
            f"[{i}] 제목: {s.get('sceneTitle', '')}\n비트: {s.get('narrativeBeat', '')}\n"
            f"클립 액션 요약: {clip_actions}"
        )
    scenes_block = "\n\n".join(scene_lines)
    common_block = render_common_rules("reasoning") + "\n\n" if common_rules else ""
    primary_focus_hint = "인물이면 C_ ID" if common_rules else "가능하면 캐릭터 이름"
    return f"""{common_block}당신은 스토리 각색 분석가입니다. 아래 각 씬에 대해, 클립을 만들기 전에 먼저 이 씬이
왜 존재하고 시청자가 무엇을 느껴야 하는지 추론하세요.

각 씬에 대해 다음을 JSON으로 출력하세요 (scene_index는 아래 [N] 번호와 정확히 일치해야 합니다):
- scene_goal: 이 씬이 끝날 때 시청자가 느껴야 할 감정을 한 문장으로
- narrative_function: 다음 중 하나 — {", ".join(_NARRATIVE_FUNCTIONS)}
- emotional_arc_from / emotional_arc_to: 씬 시작 감정 → 종료 감정 (예: "calm" → "shock")
- audience_question: 이 씬이 던지거나 답하는 단 하나의 질문 (선택)
- audience_must_notice: 시청자가 절대 놓치면 안 되는 변화 (짧게)
- reveal_timing: 정보 공개 타이밍 — {", ".join(_REVEAL_TIMINGS)} 중 하나 (선택)
- confidence: 이 추론의 확신도, 0.0~1.0
- primary_focus: 시청자가 반드시 봐야 할 핵심 대상 ({primary_focus_hint})
- secondary_focus: 두 번째로 중요한 정보 (선택)
- ignore: 이 씬에서 의도적으로 덜 강조할 요소 목록 (선택)

씬 목록:
{scenes_block}

위 원칙에 따라 JSON으로 출력하세요."""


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


def _build_action_script_prompt(
    scenes: list[dict], cliffhanger_sentence: str | None = None, common_rules: bool = False,
) -> str:
    blocks = []
    for scene_index, scene in enumerate(scenes):
        clips = scene.get("clips", [])
        if not clips:
            continue
        clip_lines = []
        for i, c in enumerate(clips):
            featured = c.get("charactersFeatured") or []
            subject = c.get("focusCharacter") or (featured[0] if featured else "")
            emotions = c.get("characterEmotions")
            if isinstance(emotions, dict):
                emotion_str = ", ".join(f"{k}: {v}" for k, v in emotions.items() if v)
            elif isinstance(emotions, list):
                emotion_str = ", ".join(
                    f"{e.get('character', '')}: {e.get('emotion', '')}"
                    for e in emotions if isinstance(e, dict)
                )
            else:
                emotion_str = ""
            clip_lines.append(
                f"  [clip {c.get('clipIndex', i)}] subject: {subject}"
                f" | action: {c.get('action', '')}"
                f" | emotional_beat: {c.get('emotionalBeat', '')}"
                f" | character_emotions: {emotion_str}"
                f" | dialogue: {c.get('dialogue') or ''}"
                f" | transition_out: {c.get('transitionOut', 'cut')}"
            )
        blocks.append(f"씬 {scene_index}:\n" + "\n".join(clip_lines))
    scenes_block = "\n\n".join(blocks)
    cliffhanger_rule = (
        f'- emotion_curve는 반드시 이 에피소드의 클리프행어 문장에서 끝나야 합니다: "{cliffhanger_sentence}"\n'
        if cliffhanger_sentence
        else "- emotion_curve는 이 에피소드가 도달하는 감정적 종착점으로 마무리하세요.\n"
    )
    common_block = render_common_rules("action_script") + "\n\n" if common_rules else ""
    subject_rule = (
        "- 캐릭터를 문장의 주어로 사용하세요." if common_rules
        else "- 캐릭터의 이름(NAME)을 문장의 주어로 사용하세요."
    )
    no_invent_rule = "" if common_rules else "\n- 클립에 없는 사건을 새로 지어내지 마세요."
    same_language_rule = (
        "" if common_rules
        else "\n- action_script는 클립의 action/dialogue 텍스트와 반드시 같은 언어로 작성하세요 — 번역하지 마세요."
    )
    narrative_rules = (
        "- action_script와 동일한 규칙을 따르세요: 현재 시제, 캐릭터를 주어로 사용, 카메라 용어\n  절대 금지(액션 / 표정 / 대사만 서술)."
        if common_rules else
        "- action_script와 동일한 규칙을 따르세요: 현재 시제, 캐릭터 이름(NAME)을 주어로 사용, 카메라 용어\n  절대 금지(액션 / 표정 / 대사만 서술), 클립에 없는 사건을 새로 지어내지 마세요."
    )
    narrative_language_rule = (
        "" if common_rules
        else "\n- clip_narrative는 클립의 action/dialogue 텍스트와 반드시 같은 언어로 작성하세요 — 번역하지 마세요."
    )
    return f"""{common_block}각 씬의 순서대로 정렬된 클립들을 엮어, 그 씬을 관통하는 액션 라인 대본(action_script)을
비트(beat) 단위 배열로 작성하세요. 다음 규칙을 반드시 지키세요:

- action_script는 문자열 하나가 아니라, 비트마다 하나씩 담은 문자열 배열입니다. 각 원소는
  현재 시제(present tense)의 짧은 문장 1~2개로, 대체로 클립 하나 또는 인접한 소수의 클립과 대응합니다.
{subject_rule}
- 클립 순서를 존중하고, 배열 순서 자체가 흐름을 나타내므로 "Suddenly / Then / As" 같은 연결어는
  각 비트 내부에서만 필요할 때 사용하세요.
- transition_out이 smash_cut 또는 whip_pan인 경우, 그 비트는 급격하고 갑작스러운 어조로 쓰세요.
- 대사(dialogue)는 그 감정 톤과 함께 자연스럽게 비트 문장에 녹여 넣으세요.
- 카메라 용어(ECU, push-in, pan 등)는 절대 사용하지 마세요 — 오직 액션 / 표정 / 대사만 서술하세요.{no_invent_rule}{same_language_rule}

추가로, 각 씬의 clips 배열에 있는 클립마다 clip_narrative(클립별 인과적 서술)를 작성하세요:
- clip_narrative는 "직전 클립에서 방금 무슨 일이 일어났는지 → 이 클립에서 무엇을 하는지"로 이어지는
  인과적 연결과, 그 과정에서 발생하는 감정적 변화(emotional shift)를 함께 담은 1~2문장이어야 합니다.
{narrative_rules}
- 씬의 첫 클립은 직전 클립이 없으므로, 씬 진입 시점의 상황 → 이 클립이 하는 일로 서술하세요.{narrative_language_rule}
- 씬의 모든 클립(clip_index)에 대해 빠짐없이 clip_narrative를 작성하세요.

마지막으로, 전체 에피소드에 대해 딱 한 번씩 다음 두 필드를 작성하세요 (씬 단위가 아닌 최상위 필드):
- episode_goal: 이 에피소드가 서사적으로 무엇을 성취하는지 1~2문장으로.
- emotion_curve: 에피소드 전체를 관통하는 감정적 궤적을 화살표로 연결해 작성하세요
  (예: "호기심 → 긴장 → 공포 → 카타르시스").
{cliffhanger_rule}
씬 목록:
{scenes_block}

최상위에 {{episode_goal, emotion_curve, scenes: [...]}}를, 각 씬(scene_index)마다 하나의
{{scene_index, action_script: [...], clips: [{{clip_index, clip_narrative}}, ...]}}를
JSON으로 출력하세요."""


def _build_direction_prompt(scenes: list[dict]) -> str:
    """Pass B (direction) — spec §2-3 (issue #653/SAS-2). Takes Pass A's finished scenes as
    read-only input context and asks only for directorial intent (scene) + visual/atmosphere/
    sound (clip). Mirrors #542's "carry as-is, no regeneration" contract: Pass B has no
    authority to reorder scenes, change hookType/adaptationAction, or edit narrative content
    (action/dialogue/internalThought) — those are echoed back for context only."""
    blocks = []
    for scene_index, scene in enumerate(scenes):
        clips = scene.get("clips", [])
        if not clips:
            continue
        clip_lines = []
        for i, c in enumerate(clips):
            clip_lines.append(
                f"  [clip {c.get('clipIndex', i)}]"
                f" action: {c.get('action', '')}"
                f" | emotional_beat: {c.get('emotionalBeat', '')}"
                f" | dialogue: {c.get('dialogue') or ''}"
                f" | duration: {c.get('estimatedDurationSeconds', 5)}s"
                f" | background: {c.get('backgroundContext') or ''}"
            )
        env = scene.get("environment") or {}
        env_str = ", ".join(f"{k}={v}" for k, v in env.items() if v) or "미지정"
        blocks.append(
            f"씬 {scene_index} [{scene.get('sceneTitle', '')}]"
            f" (hookType: {scene.get('hookType', '')}, scenePurpose: {scene.get('scenePurpose') or '미지정'},"
            f" environment: {env_str}):\n"
            f"  narrative_beat: {scene.get('narrativeBeat', '')}\n"
            + "\n".join(clip_lines)
        )
    scenes_block = "\n\n".join(blocks)
    return f"""당신은 연출(direction) 전문가입니다. 아래는 이미 확정된 스토리 각색 결과입니다 —
씬의 순서, 내용, 대사, 내면 독백은 절대 변경할 수 없으며 참고용으로만 제공됩니다.

**금지 사항 (반드시 준수):**
- 씬 순서를 바꾸거나 씬을 추가/삭제/병합하지 마세요.
- hookType, adaptationAction 값을 변경하거나 재해석하지 마세요.
- action, dialogue, internalThought 등 서사 내용을 새로 쓰거나 수정하지 마세요 — 오직
  아래에 명시된 연출 필드만 채우세요.
- 흔들리는 카메라(핸드헬드)는 모든 타입에서 금지입니다 (v1.1).

각 씬에 대해 다음 연출 필드를 작성하세요:
- directionArchetype: 9가지 중 하나 (pursuit/duel/impact/journey/atmosphere/reveal/confrontation/interrogation/negotiation)
- directionStyleMood: 시각적 톤과 분위기를 영어로. 'Beautiful'·'Breathtaking' 같은 감탄사 대신 'Anamorphic lens flares', 'Grainy 35mm film', 'Slow push-in tension' 같은 장비·기법 용어를 사용하세요 (예: "high-contrast chiaroscuro, slow push-in tension, anamorphic lens flares")
- cinematicApproach: 씬 연출 방식을 영어로 작성하되, 샷 사이즈·카메라 모드 전환을 명시하세요. 다단계 시각 변화(Visual Hook → 핵심 액션 → 클리프행어/전환)는 8초 이상 클립이 포함된 씬에 적용하고, 짧은 5초 단일 비트 클립에는 강요하지 마세요 (예: "Open with a 1s extreme close-up of clenched fists [static], cut to a wide tracking shot as the punch lands and sweat scatters, close with a pull-back revealing the crowd's reaction")
- directingIntent (선택): 이 씬의 연출 의도를 산문으로. 카메라·공간·리듬에 대한 감독의 의도를 서술하세요 (예: "인간은 매우 작아 보인다. 용은 거의 움직이지 않는다. 침묵을 길게 사용한다.")
- emotion (선택): 씬 전체의 감정 흐름을 화살표로 연결해 작성하세요 (예: "긴장 → 압박 → 경외"). 클립 단위의 emotionalBeat와는 별개로, 씬 전체를 관통하는 감정 곡선입니다.
- movement (선택): 씬 전체에 걸친 기본 카메라 움직임 — static/pan/tilt/zoom_in/zoom_out/dolly/tracking 중 하나. 씬의 모든 클립에 공통으로 적용되지 않으면 생략하세요.
- shotTransition (선택): 씬 안의 클립들이 기본으로 사용할 전환 — cut/smash_cut/fade/match_cut/whip_pan/dissolve 중 하나. 개별 클립이 다르게 요구할 때만 그 클립의 transitionOut으로 덮어쓰세요.
- soundCue (선택): 씬 전체에 깔리는 음향/BGM 힌트. 개별 클립에 더 구체적인 힌트가 필요할 때만 그 클립의 soundDesignHint로 덮어쓰세요.
- rhythm (선택): 씬의 편집 리듬 — climax_explosive/slow_burn/fast_paced/steady 중 하나. 확신이 없으면 생략하세요 (생략 시 씬 길이·티어로부터 자동 유추됩니다).

각 씬의 clips 배열에 있는 클립마다 다음 필드를 작성하세요:
- colorPalette: 2~3개의 색감 키워드 (한국어 또는 영어 서술 형식, 헥스코드 사용 금지, 예: ["차가운 청회색", "어두운 군청", "창백한 흰색"])
- lightingMood: 조명 분위기를 한 문장으로 (예: "역광으로 윤곽만 드러나는 실루엣 조명")
- atmosphere: 클립의 전반적 분위기와 공간감을 서술하세요
- transitionOut: cut / smash_cut / fade / match_cut / whip_pan / dissolve 중 하나
- soundDesignHint (선택): 음향 효과 또는 BGM 힌트

씬 목록 (읽기 전용 컨텍스트):
{scenes_block}

각 씬(scene_index)마다 하나의 {{scene_index, direction_archetype, direction_style_mood,
cinematic_approach, directing_intent, emotion, movement, shot_transition, sound_cue, rhythm,
clips: [{{clip_index, color_palette, lighting_mood, atmosphere, transition_out,
sound_design_hint}}, ...]}}를 JSON으로 출력하세요."""


def _build_direction_shot_plan_prompt(scenes: list[dict]) -> str:
    """Pass B with a per-clip shot plan (#969, STORY_ADAPTATION_SHOT_PLAN_ENABLED). Same contract
    as `_build_direction_prompt` - Pass A's scenes are read-only context - plus each scene's
    stamped `directionType` with that type's shot and camera rules, and a `shot_size` /
    `camera_movement` per clip that must agree with the scene's `cinematic_approach`.

    The text carries no instruction for a shaking camera: v1.1 bans it on every direction type."""
    blocks = []
    scene_types: set[str] = set()
    for scene_index, scene in enumerate(scenes):
        clips = scene.get("clips", [])
        if not clips:
            continue
        direction_type = scene.get("directionType")
        if direction_type in DIRECTION_TYPES:
            scene_types.add(direction_type)
        clip_lines = []
        for i, c in enumerate(clips):
            clip_lines.append(
                f"  [clip {c.get('clipIndex', i)}]"
                f" action: {c.get('action', '')}"
                f" | emotional_beat: {c.get('emotionalBeat', '')}"
                f" | dialogue: {c.get('dialogue') or ''}"
                f" | duration: {c.get('estimatedDurationSeconds', 5)}s"
                f" | background: {c.get('backgroundContext') or ''}"
            )
        env = scene.get("environment") or {}
        env_str = ", ".join(f"{k}={v}" for k, v in env.items() if v) or "미지정"
        blocks.append(
            f"씬 {scene_index} [{scene.get('sceneTitle', '')}]"
            f" (hookType: {scene.get('hookType', '')}, scenePurpose: {scene.get('scenePurpose') or '미지정'},"
            f" direction_type: {direction_type or '미지정'}, environment: {env_str}):\n"
            f"  narrative_beat: {scene.get('narrativeBeat', '')}\n"
            + "\n".join(clip_lines)
        )
    scenes_block = "\n\n".join(blocks)
    type_section = build_direction_type_section(scene_types, set())
    type_block = f"\n{type_section}\n" if type_section else ""
    shot_sizes = "/".join(VALID_SHOT_TYPES)
    camera_moves = "/".join(PLANNABLE_CAMERA_MOVEMENTS)
    # Same cap `select_shot_and_camera` applies, stated up front so the plan survives it.
    short_clip_seconds = f"{SHORT_CLIP_MAX_SECONDS:g}"
    short_clip_moves = "/".join(SHORT_CLIP_CAMERA_MOVEMENTS)
    return f"""당신은 연출(direction) 전문가입니다. 아래는 이미 확정된 스토리 각색 결과입니다 —
씬의 순서, 내용, 대사, 내면 독백은 절대 변경할 수 없으며 참고용으로만 제공됩니다.

**금지 사항 (반드시 준수):**
- 씬 순서를 바꾸거나 씬을 추가/삭제/병합하지 마세요.
- hookType, adaptationAction 값을 변경하거나 재해석하지 마세요.
- action, dialogue, internalThought 등 서사 내용을 새로 쓰거나 수정하지 마세요 — 오직
  아래에 명시된 연출 필드만 채우세요.
- 카메라 흔들림은 어떤 타입에서도 쓰지 마세요. 움직임은 아래 목록의 값만 사용합니다.
{type_block}
각 씬에 대해 다음 연출 필드를 작성하세요:
- directionArchetype: 9가지 중 하나 (pursuit/duel/impact/journey/atmosphere/reveal/confrontation/interrogation/negotiation)
- directionStyleMood: 시각적 톤과 분위기를 영어로. 'Beautiful'·'Breathtaking' 같은 감탄사 대신 'Anamorphic lens flares', 'Grainy 35mm film', 'Slow push-in tension' 같은 장비·기법 용어를 사용하세요 (예: "high-contrast chiaroscuro, slow push-in tension, anamorphic lens flares")
- cinematicApproach: 씬 연출 방식을 영어로 작성하되, 샷 사이즈·카메라 모드 전환을 명시하세요. 다단계 시각 변화(Visual Hook → 핵심 액션 → 클리프행어/전환)는 8초 이상 클립이 포함된 씬에 적용하고, 짧은 5초 단일 비트 클립에는 강요하지 마세요 (예: "Open with a 1s extreme close-up of clenched fists [static], cut to a wide tracking shot as the punch lands and sweat scatters, close with a pull-back revealing the crowd's reaction")
- directingIntent (선택): 이 씬의 연출 의도를 산문으로. 카메라·공간·리듬에 대한 감독의 의도를 서술하세요 (예: "인간은 매우 작아 보인다. 용은 거의 움직이지 않는다. 침묵을 길게 사용한다.")
- emotion (선택): 씬 전체의 감정 흐름을 화살표로 연결해 작성하세요 (예: "긴장 → 압박 → 경외"). 클립 단위의 emotionalBeat와는 별개로, 씬 전체를 관통하는 감정 곡선입니다.
- movement (선택): 씬 전체에 걸친 기본 카메라 움직임 — {camera_moves} 중 하나. 씬의 모든 클립에 공통으로 적용되지 않으면 생략하세요.
- shotTransition (선택): 씬 안의 클립들이 기본으로 사용할 전환 — cut/smash_cut/fade/match_cut/whip_pan/dissolve 중 하나. 개별 클립이 다르게 요구할 때만 그 클립의 transitionOut으로 덮어쓰세요.
- soundCue (선택): 씬 전체에 깔리는 음향/BGM 힌트. 개별 클립에 더 구체적인 힌트가 필요할 때만 그 클립의 soundDesignHint로 덮어쓰세요.
- rhythm (선택): 씬의 편집 리듬 — climax_explosive/slow_burn/fast_paced/steady 중 하나. 확신이 없으면 생략하세요 (생략 시 씬 길이·티어로부터 자동 유추됩니다).

각 씬의 clips 배열에 있는 클립마다 다음 필드를 작성하세요:
- shot_size: 이 클립의 시작 프레임 샷 사이즈 — {shot_sizes} 중 하나
- camera_movement: 이 클립의 카메라 움직임 — {camera_moves} 중 하나
- colorPalette: 2~3개의 색감 키워드 (한국어 또는 영어 서술 형식, 헥스코드 사용 금지, 예: ["차가운 청회색", "어두운 군청", "창백한 흰색"])
- lightingMood: 조명 분위기를 한 문장으로 (예: "역광으로 윤곽만 드러나는 실루엣 조명")
- atmosphere: 클립의 전반적 분위기와 공간감을 서술하세요
- transitionOut: cut / smash_cut / fade / match_cut / whip_pan / dissolve 중 하나
- soundDesignHint (선택): 음향 효과 또는 BGM 힌트

샷 계획 규칙 (shot_size, camera_movement):
- 씬의 direction_type에 해당하는 「샷·카메라」 규칙을 따르세요.
- 씬의 cinematicApproach가 말하는 샷 사이즈와 카메라 움직임이 클립 순서대로 shot_size와 camera_movement에 그대로 나타나야 합니다. 둘이 서로 어긋나면 안 됩니다.
- 한 씬에 클립이 둘 이상이면 연속한 클립은 서로 다른 shot_size를 쓰세요. 클립이 하나뿐인 씬에는 강요하지 않습니다.
- 감정 정점 클립은 해당 타입이 정한 정점 프레이밍을 쓰고, camera_movement는 static 또는 dolly만 쓰세요.
- duration이 {short_clip_seconds}초 이하인 클립은 여러 단계의 카메라 이동을 담을 시간이 없으므로 camera_movement는 {short_clip_moves} 중 하나만 쓰세요.

씬 목록 (읽기 전용 컨텍스트):
{scenes_block}

각 씬(scene_index)마다 하나의 {{scene_index, direction_archetype, direction_style_mood,
cinematic_approach, directing_intent, emotion, movement, shot_transition, sound_cue, rhythm,
clips: [{{clip_index, shot_size, camera_movement, color_palette, lighting_mood, atmosphere,
transition_out, sound_design_hint}}, ...]}}를 JSON으로 출력하세요."""


# PromptTemplate wrappers (#714). Handlers keep calling the bare builder functions above
# directly for rendering; these exist so handler `meta={...}` dicts can read `.version`
# instead of hardcoding a literal string.
#
# `_hash_extra` on ACTIVE_STORY_ADAPTATION_PROMPT is load-bearing, not decoration (#826).
# `content_hash` is `inspect.getsource(_render)` plus `_hash_extra` (see prompts/base.py),
# and `_build_prompt` is only a dispatcher — its source does not change when the prompt
# bodies it dispatches to do. Without the two entries below, every line of instruction text
# in `_build_animation_prompt` / `_build_trailer_prompt` could be rewritten under an
# unchanged version and the CI guard would stay green, which is the exact failure the
# lockfile exists to catch. Any new branch added to `_build_prompt` must be added here too.
#
# The canon block (#829) is here for the same reason one level out: it reaches the
# model as prompt text, but it arrives through the `global_constraints` *argument*
# rather than through `_build_prompt`'s source, so nothing else would guard its
# wording. Stricter than the series guide, whose equivalent constraints line is
# unguarded today — a pre-existing hole, not a precedent to copy.
#
# **The whole module, not its entry points.** Naming `build_character_canon_block`
# here reproduced #826's exact defect one commit after fixing it: that function is a
# dispatcher, the Korean labels live in `build_character_canon_entry`, and
# `CANON_BLOCK_HEADER` is referenced by name rather than inlined — so an edit to the
# block's actual wording left the hash unchanged and CI green. `getsource` on the
# module covers the header, both builders, the line formatters and the
# appearance deny-list, all of which change the rendered text. It also means a
# comment or docstring edit there forces a version bump, which is the correct
# direction to be wrong in and the same trade the frontend's `hashPromptModule`
# already makes.
#
# **The instruction constants, by value (#910).** Both builders interpolate module
# constants by name, so `getsource` saw `{source_provenance_line}`, never the text: an
# edit to `_SOURCE_PROVENANCE_INSTRUCTION_NOVEL` could ship unversioned with CI green. Any new
# constant a builder interpolates must be added here too.
ACTIVE_STORY_ADAPTATION_PROMPT = PromptTemplate(
    id="story_adaptation", version="v24", model=MODEL_NAME, _render=_build_prompt,
    _hash_extra=(
        inspect.getsource(_build_animation_prompt),
        _ANIMATION_CONDITIONS,
        _PILOT_CONDITIONS,
        _ANIMATION_OUTPUT_FORMAT,
        _CLIP_DETAIL_INSTRUCTION,
        _CLIP_DETAIL_INSTRUCTION_TAIL,
        inspect.getsource(_build_trailer_prompt),
        inspect.getsource(_build_clip_budget_line),
        inspect.getsource(_build_original_dialogue_section),
        _DIALOGUE_INSTRUCTION,
        _DIALOGUE_INSTRUCTION_COMMON,
        _ORIGINAL_DIALOGUE_RULE_COMMON,
        COMMON_RULES_HASH_EXTRA,
        _CHARACTER_ID_INSTRUCTION,
        inspect.getsource(_build_character_id_section),
        _ORIGINAL_DIALOGUE_RULE,
        inspect.getsource(_character_canon),
        _SHOTS_INSTRUCTION,
        _OPEN_QUESTION_INSTRUCTION,
        _SOURCE_PROVENANCE_INSTRUCTION_NOVEL,
        _SOURCE_PROVENANCE_INSTRUCTION_IMAGE,
        _TIME_FRAME_INSTRUCTION,
        _TIME_FRAME_REWIND_RULE,
        _PLACE_CARRIED_LINE,
        _PLACE_CONTINUITY_INSTRUCTION,
        inspect.getsource(_build_place_section),
        json.dumps(_PLACE_SCENE_PROPS, sort_keys=True),
        *staging_hash_extra(),
    ),
)
ACTIVE_STORY_ADAPTATION_REASONING_PROMPT = PromptTemplate(
    id="story_adaptation_reasoning", version="v2", model=REASONING_MODEL_NAME, _render=_build_reasoning_prompt,
    _hash_extra=(COMMON_RULES_HASH_EXTRA,),
)
ACTIVE_STORY_ADAPTATION_EMOTION_PROGRESSION_PROMPT = PromptTemplate(
    id="story_adaptation_emotion_progression", version="v1", model=REASONING_MODEL_NAME, _render=_build_emotion_progression_prompt,
)
ACTIVE_STORY_ADAPTATION_ACTION_SCRIPT_PROMPT = PromptTemplate(
    id="story_adaptation_action_script", version="v3", model=REASONING_MODEL_NAME, _render=_build_action_script_prompt,
    _hash_extra=(COMMON_RULES_HASH_EXTRA,),
)
ACTIVE_STORY_ADAPTATION_DIRECTION_PROMPT = PromptTemplate(
    id="story_adaptation_direction", version="v2", model=REASONING_MODEL_NAME, _render=_build_direction_prompt,
)
ACTIVE_STORY_ADAPTATION_DIRECTION_SHOT_PLAN_PROMPT = PromptTemplate(
    id="story_adaptation_direction_shot_plan", version="v2", model=REASONING_MODEL_NAME,
    _render=_build_direction_shot_plan_prompt,
    _hash_extra=(json.dumps(DIRECTION_SHOT_PLAN_SCHEMA, sort_keys=True), *_direction_type_hash_extra()),
)
ACTIVE_STORY_ADAPTATION_GLOBAL_CONTEXT_PROMPT = PromptTemplate(
    id="story_adaptation_global_context", version="v2", model=REASONING_MODEL_NAME, _render=_build_global_context_prompt,
)
