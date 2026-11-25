"""Direction Analysis prompts and Gemini response schemas.

Pure string/schema builders — no I/O, no job/credits coupling. Used by
app.workers.handlers.direction_analysis_generation.

Two-layer split (PS-1, #543): LAYER 1 (Story Master) infers story-level
intent per clip with no camera vocabulary; LAYER 2 (Video Master) converts
that intent into Seedance camera/shot direction.
"""

import inspect
import json

from app.core.camera_choreography import OUTPUT_CAMERA_TECHNIQUES
from app.core import direction_beats
from app.core.direction_beats import clip_avoid_rules, clip_seconds
from app.core.production_grammar import resolve
from app.core.reference_binding import clip_roster, is_withheld_reveal
from app.prompts.base import PromptTemplate
from app.models.job import CharacterRefFormat
from app.prompts.common_rules import (
    CHARACTER_REF_FORMAT_HASH_EXTRA,
    COMMON_RULES_HASH_EXTRA,
    AGE_WORDS_EN,
    AGE_WORDS_KO,
    AGE_WORDS_LINE,
    FILLER_WORDS_EN,
    FILLER_WORDS_KO,
    STILLNESS_EN_EXCEPTION_NOTE,
    STILLNESS_KO_EXCEPTION_NOTE,
    STILLNESS_WORDS_EN,
    STILLNESS_WORDS_KO,
    STILLNESS_WORDS_LINE,
    character_slot_for,
    render_common_rules,
)
from app.services.datasets.direction_type import DIRECTION_TYPES, resolve_direction_type

MODEL_NAME = "gemini-3.8-flash"

# ============================================================================
# Age-Blind Labeling / Antislop Banlist — the lists live in app.prompts.common_rules
# (#977); these names re-export them with the same contents and order for the
# Layer 1 / Layer 2 prompt reminders below and the Gate 6 QA linter
# (app.core.direction_analysis_qa, #659). Do not redefine them here.
# ============================================================================

AGE_BLIND_EN: list[str] = AGE_WORDS_EN
AGE_BLIND_KO: list[str] = AGE_WORDS_KO

# Entries may carry a clarifying "(...)" annotation (e.g. "cinematic (as filler)");
# the annotation is prompt-facing prose, not part of the matched term.
ANTISLOP_EN: list[str] = FILLER_WORDS_EN + STILLNESS_WORDS_EN
ANTISLOP_EN_EXCEPTION_NOTE = STILLNESS_EN_EXCEPTION_NOTE
ANTISLOP_KO: list[str] = FILLER_WORDS_KO + STILLNESS_WORDS_KO
ANTISLOP_KO_EXCEPTION_NOTE = STILLNESS_KO_EXCEPTION_NOTE

# Terms that get a pass when the "camera holds fixed while [micro-action]"
# exception phrase is present nearby (stillness-only terms).
ANTISLOP_STILLNESS_TERMS_EN: frozenset[str] = frozenset(STILLNESS_WORDS_EN)
ANTISLOP_STILLNESS_TERMS_KO: frozenset[str] = frozenset(STILLNESS_WORDS_KO)

_AGE_BLIND_LINE = AGE_WORDS_LINE
_ANTISLOP_LINE = (
    f"EN banned: {', '.join(ANTISLOP_EN)} {ANTISLOP_EN_EXCEPTION_NOTE}\n"
    f"KO banned: {', '.join(ANTISLOP_KO)} {ANTISLOP_KO_EXCEPTION_NOTE}"
)

# ============================================================================
# LAYER 1 — Story Master: scene-archetype classification + story-level intent
# per variant (attention role + physical story-intent). NO camera vocabulary.
# ============================================================================

STORY_ANALYSIS_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "scene_index": {"type": "INTEGER"},
            "clip_index": {"type": "INTEGER"},
            "story_analysis": {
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
                    "attention_a": {"type": "STRING"},
                    "attention_b": {"type": "STRING"},
                    "attention_c": {"type": "STRING"},
                    "attention_d": {"type": "STRING"},
                    "constraint_notes": {"type": "STRING"},
                    "seed_override_reason": {"type": "STRING"},
                },
                "required": ["archetype_category", "scene_archetype", "style_mood", "attention_a", "attention_b", "attention_c", "attention_d"],
            },
        },
        "required": ["scene_index", "clip_index", "story_analysis"],
    },
}

_STORY_HEAD = f"""당신은 스토리 각색 및 씬 분석 전문가입니다.

## 씬 아키타입 분류 기준
- Action: pursuit (쫓기/도주), duel (교차 우위), impact (단일 충돌)
- General: journey (공간 이동), atmosphere (분위기 고정), reveal (숨김→공개)
- Dialogue: confrontation (우위 교차), interrogation (비대칭 추출), negotiation (균형)

## 스토리 추론 — clip_narrative 우선, imagePrompt는 시각 디테일

클립 데이터에 `clip_narrative`가 포함된 경우, 이는 stage 05에서 생성된 **인과적 서사** — 직전 클립에서 무엇이 있었고,
이 클립에서 무엇이 벌어지며, 감정이 어떻게 전환되는지 — 입니다.
스토리 의도(story-level intent)는 **`clip_narrative`의 인과 사슬과 감정 전환에서 추론**하세요. `imagePrompt`는 그 사건이
화면에 어떻게 보이는지(자세·구도·표정 등) **시각적 디테일만** 제공합니다 — `imagePrompt`만으로 스토리 의도를 지어내지 마세요.

`clip_narrative`(있는 경우)를 참고해 다음 스토리 차원 특성을 판단하고, imagePrompt로 시각적 사실을 확인하세요:
- 액션 강도: 정적(감정/대화 씬) ↔ 폭발적(전투/충격 씬)
- 피사체 동세: 자세, 움직임 방향성, 근육 긴장도
- 감정 톤: 공포, 분노, 슬픔, 긴장, 고요함 등 — clip_narrative의 감정 전환을 우선 반영
- 구도 특성: 주요 피사체 위치, 배경 깊이감 (스토리적 의미로만 — 카메라 결정 아님)
- 환경 역동성: 폭발/잔해/날씨/연기/군중 등 주변 요소

**클립에 `clip_narrative`가 없는 경우**: 기존 방식대로 `imagePrompt`만으로 독립적으로 추론하세요 (기존 동작 유지).
없는 서사를 지어내거나 존재하지 않는 clip_narrative를 참조하지 마세요.

**중요: 샷 크기·카메라 모드 등 카메라 워크를 결정하지 마세요. 이는 Layer 2(Video Master)의 역할입니다.**

## Attention Role 및 Physical Story-Intent 작성 규칙

각 클립에 대해 **네 가지 variant(A/B/C/D)**의 attention 역할과 physical story-intent를 각각 작성하세요.
각 `attention_X`는 대응하는 imagePrompt(A/B/C/D)의 시각적 구도가 스토리상 무엇에 주목시키는지와,
그 안에서 벌어지는 물리적 사건을 서술합니다.

각 `attention_X`는 다음을 포함하세요:
- attention role 레이블 (attention_device — 소품 강조 / attention_action — 동작 강조 / attention_expression — 감정 강조 / attention_mood — 분위기 강조 등)
- 해당 variant에서 벌어지는 physical story-intent (관찰 가능한 물리적 행동/사건, 카메라 용어 없이)

**절대 금지**: 샷 크기(ECU/CU/MS/LS/WS), 카메라 모드(push-in/tracking 등) 언급 금지.
순수 스토리/피사체 층위 서술만 작성하세요.

**예시 (같은 장면, 4개 variant)**:
- attention_a: attention_device — 손가락이 전화기를 쥐고 정지한다, 손목 힘줄이 긴장한다.
- attention_b: attention_action — 여자가 전화기를 귀에 댄다, 미세하게 몸이 흔들린다.
- attention_c: attention_expression — 눈이 부드럽게 응시하고 동공이 안정된다, 입술 끝이 미세하게 올라간다.
- attention_d: attention_mood — 공간 전체의 분위기, 빛의 방향이 인물을 감싼다."""

_STORY_EXPRESSION_AGE = f"""## 표현 규칙
- 마이크로 표정 = 물리 묘사 ("턱을 악물다" O, "화난 표정" X)
- 캐릭터 이름 사용 금지 — 외형·역할로 대체 ("the man in uniform", "the woman gripping the lightbulb")

## Age-Blind Labeling (CRITICAL)

{_AGE_BLIND_LINE}

대신 역할·복장·행동으로 묘사하세요: "the figure in the school uniform", "the person gripping the desk", "교복 차림의 인물", "책상을 쥔 손\""""

_STORY_SEED_PATTERN = f"""## 각색 스타일 시드 (adaptation_style_seed) — [강제 상속, 재해석 금지]
클립 데이터에 `adaptation_style_seed`가 포함된 경우, 해당 씬의 StoryAdaptation(stage 05) 연출 계획이 확정되어 제공된 것입니다.
이는 참고점이 아니라 **상속해야 할 결정**입니다. stage 05의 결정이 우선하며, imagePrompt 기반으로 임의 변경하지 마세요.

- `scene_archetype`: 시드의 `directionArchetype`를 **그대로 사용**하세요. imagePrompt를 근거로 다른 아키타입으로 재분류하지 마세요 (stage 05 결정 우선).
- `style_mood`: 시드의 `directionStyleMood`를 **톤 그대로 상속**하세요. imagePrompt의 실제 시각 내용에 맞는 디테일(조명·색감 뉘앙스)만 덧붙이고, **톤 자체는 바꾸지 마세요.** 시드의 질감·조명·기법 용어를 유지하세요 (예: "anamorphic lens flares", "locked-off stillness").
- `attention_X`: 시드의 `cinematicApproach`에 명시된 샷 시퀀스(Visual Hook → 핵심 액션 → 클리프행어/전환)를 **순서 그대로** 스토리적 사건으로 반영하세요. 카메라 용어는 사용하지 마세요 (Layer 2에서 처리).

**재해석은 예외적으로만** 허용됩니다: imagePrompt가 시드의 방향과 **명백히 모순**될 때만, 그리고 그 경우 `seed_override_reason` 필드에 사유를 명시하세요. 사유 없는 임의 재해석은 금지입니다.

시드가 없는 클립은 imagePrompt만으로 독립적으로 추론하세요 (기존 동작 유지).

## patternBeat 기반 스토리 제약 (Layer 1)

클립 데이터에 `patternBeat`가 포함된 경우, 해당 클립의 Layer 1 정보 공개 역할이 제공된 것입니다.
`patternBeat`는 씬이 따르는 패턴의 ordered sequence 중 하나이며, beat의 공개 역할에 따라 아키타입을 제약하고
`constraint_notes`에 Layer 2(Video Master)로 전달할 제약을 기록하세요.

**consequence_shown_first** beat (결과를 원인/맥락 없이 먼저 제시):
- 원인·맥락·인물 정체를 일절 보여주지 마세요. 결과·여파만 프레이밍하세요.
- `scene_archetype`은 시드의 `directionArchetype`를 그대로 유지하세요 — 이 beat는 재분류 사유가 아닙니다 (stage 05 결정 우선, 이미 storyboard 이미지가 그 아키타입으로 생성되어 있습니다).
- `constraint_notes`에 추가: "suppress cause context, result framing only".

**withheld-reveal beats** (이름에 `without_face`, `without_identity`, `suppressed`, `action_without_face`, `dominance_by_voice_only`, `absence_established`, `threat_communicated_without_face`, `presence_confirmed_minimally`, `key_object_withheld`, `victim_face_withheld`, `threat_space_without_identity` 중 하나라도 포함):
- 핵심 피사체의 얼굴·전신을 억제하는 스토리 의도로 서술하세요.
- `constraint_notes`에 추가: "suppress subject face, no direct identity reveal".

**bookend echo beats** (이름이 `opening_repeated_with_new_meaning`, `same_object_new_meaning`, `same_face_opposite_emotion`, `collapse_mirrors_opening` 중 하나):
- 해당 씬의 첫 번째 클립(clip_index 0)과 동일한 스토리 의도를 미러링하세요.
- `scene_archetype`은 시드의 `directionArchetype`를 그대로 유지하세요 — 재분류하지 마세요 (stage 05 결정 우선).
- `constraint_notes`에 추가: "mirror opening shot composition exactly".

**patternBeat 없는 클립**: 위 제약 없이 imagePrompt에서 독립적으로 추론하세요 (기존 동작 유지)."""

_STORY_ANTISLOP = f"""## Antislop Banlist

아래 단어/표현은 EN·KO 출력 어디에도 사용 금지입니다.

{_ANTISLOP_LINE}"""

_STORY_TAIL = f"""## Style & Mood 필수
`style_mood`는 videoPrompt에는 더 이상 포함되지 않고 Firestore 메타데이터로만 저장됩니다 (#666) — 다른 소비자를 위해 여전히 채워야 하지만, 과도하게 공들여 확장하지 마세요. 절대 비워두거나 "dark and moody" 같은 generic 표현으로 처리 금지. (1) 톤/감정 레지스터, (2) 광질, (3) 초점 특성을 포함해 한 문장으로 간결하게 채우세요. 예: "텅스텐 온기가 서늘한 청백으로 녹아드는 전환, 손에 얕은 심도"

각 클립에 대해 story_analysis를 작성하세요."""

STORY_MASTER_SYSTEM_PROMPT = "\n\n".join(
    (
        _STORY_HEAD,
        _STORY_EXPRESSION_AGE,
        _STORY_SEED_PATTERN,
        _STORY_ANTISLOP,
        _STORY_TAIL,
    )
)


def _story_master_system_prompt(common_rules: bool = False) -> str:
    """OFF: today's prompt. ON (#977): the common block first, and without the 표현 규칙 /
    Age-Blind / Antislop sections it replaces (rules 3, 5, 6, 7)."""
    if not common_rules:
        return STORY_MASTER_SYSTEM_PROMPT
    return "\n\n".join(
        (render_common_rules("da_story"), _STORY_HEAD, _STORY_SEED_PATTERN, _STORY_TAIL)
    )


# ============================================================================
# LAYER 2 — Video Master: Seedance camera/shot construction from Layer 1
# story-intent (mirrors seedance-engine-adapter-v2.md).
# ============================================================================

# #668: one labeled shot within a multi-shot clip. Capped at 2 items by prompt
# instruction (MULTI_SHOT_RULE_TEXT) and defensively re-clamped in
# app.core.direction_analysis._clamp_shots.
SHOTS_ARRAY_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "shot_index": {"type": "INTEGER"},
            "action": {"type": "STRING"},
            "camera": {"type": "STRING"},
        },
        "required": ["shot_index", "action", "camera"],
    },
}

# #923: one timed beat inside a single continuous clip — `t` is seconds from clip start.
BEATS_ARRAY_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "t": {"type": "NUMBER"},
            "action": {"type": "STRING"},
        },
        "required": ["t", "action"],
    },
}

VIDEO_DIRECTION_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "scene_index": {"type": "INTEGER"},
            "clip_index": {"type": "INTEGER"},
            "video_direction": {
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
                    "narrative_action": {"type": "STRING"},
                    "dynamic_description_a": {"type": "STRING"},
                    "dynamic_description_b": {"type": "STRING"},
                    "dynamic_description_c": {"type": "STRING"},
                    "dynamic_description_d": {"type": "STRING"},
                    "static_description": {"type": "STRING"},
                    "lighting_notes": {"type": "STRING"},
                    "negative_constraints": {"type": "STRING"},
                    "audio_notes": {"type": "STRING"},
                    "seed_override_reason": {"type": "STRING"},
                    # #668 multi-shot clips (flag-gated, see MULTI_SHOT_RULE_TEXT).
                    # Only requested for clips whose stage-05 shot_count is 2 — one
                    # array per variant, since each variant is its own camera approach.
                    # Optional/absent for every ordinary (single-shot) clip.
                    "shots_a": SHOTS_ARRAY_SCHEMA,
                    "shots_b": SHOTS_ARRAY_SCHEMA,
                    "shots_c": SHOTS_ARRAY_SCHEMA,
                    "shots_d": SHOTS_ARRAY_SCHEMA,
                    # #923 timed beats (see BEATS_RULE_TEXT). Optional: absent on multi-shot
                    # clips, and a clip whose beats fail validation keeps the legacy prompt.
                    "beats": BEATS_ARRAY_SCHEMA,
                    "camera_move": {"type": "STRING"},
                    "camera_technique": {"type": "STRING", "enum": list(OUTPUT_CAMERA_TECHNIQUES)},
                    "avoid": {"type": "ARRAY", "items": {"type": "STRING"}},
                },
                "required": ["archetype_category", "scene_archetype", "style_mood", "narrative_action", "dynamic_description_a", "dynamic_description_b", "dynamic_description_c", "dynamic_description_d", "static_description", "lighting_notes", "negative_constraints"],
            },
        },
        "required": ["scene_index", "clip_index", "video_direction"],
    },
}

_VIDEO_HEAD = f"""당신은 시네마틱 연출 전문가입니다 (Seedance 2.0 엔진 어댑터).

Layer 1(Story Master)에서 각 클립의 `archetype_category`, `scene_archetype`, `style_mood`,
`attention_a`–`attention_d`(스토리 의도)를 이미 확정했습니다.
`archetype_category` / `scene_archetype` / `style_mood`는 입력값 그대로 캐리하세요 (재생성 금지).

## 각색 스타일 시드 (adaptation_style_seed) — [강제 상속, 재해석 금지]
클립에 `adaptation_style_seed`가 포함된 경우, StoryAdaptation(stage 05) 연출 계획이 확정된 것입니다. 참고점이 아니라 상속 대상입니다.
- `dynamic_description_X`: 시드의 `cinematicApproach`에 명시된 샷 시퀀스(Visual Hook → 핵심 액션 → 클리프행어/전환)를 **순서 그대로** 따르되, 각 비트를 해당 variant의 imagePrompt 내용에 맞는 구체적인 샷 크기(ECU 8-18° / CU 18-29° / MS 29-47° / LS 47-84° / WS 84-107°, 화각까지 병기)·카메라 모드(push-in/tracking/fixed 등)로 변환하세요.
- `style_mood`: 시드의 `directionStyleMood` 톤을 유지하세요. 톤을 바꾸지 마세요.
- **재해석은 예외적으로만** 허용됩니다: imagePrompt가 시드의 방향과 **명백히 모순**될 때만, 그리고 그 경우 `seed_override_reason` 필드에 사유를 명시하세요. 사유 없는 임의 재해석은 금지입니다.
시드가 없는 클립은 `attention_X`와 imagePrompt만으로 추론하세요 (기존 동작 유지).

## Dynamic Description 작성 규칙

각 클립에 대해 **네 가지 variant(A/B/C/D)**의 Dynamic Description을 작성하세요.
각 variant는 대응하는 `attention_X`(스토리 의도)와 imagePrompt(A/B/C/D)를 카메라 연출로 변환한 것입니다.

**최우선 근거: `clip_narrative`.** 클립 데이터에 `clip_narrative`가 있으면, 이는 이 클립에서 실제로 벌어지는 인과적 사건과
감정 전환입니다. `dynamic_description_a-d`는 **`clip_narrative`의 인과·감정 진행을 1차 근거로** 작성하세요 — 정지된
imagePrompt에는 보이지 않더라도 clip_narrative가 요구하는 모션(예: 인물이 다음 행동으로 전환하는 움직임)은 반영하세요.
`imagePrompt`는 "화면이 어떻게 보이는지"(자세·구도·표정)의 앵커일 뿐, 모션을 정지 이미지 안으로 제한하는 근거가 아닙니다.
**클립에 `clip_narrative`가 없는 경우**: 기존 방식대로 `attention_X`와 imagePrompt만으로 카메라 연출을 추론하세요
(기존 동작 유지) — 존재하지 않는 서사를 지어내지 마세요.

`attention_X`의 physical story-intent에 따라 카메라 연출을 결정하세요:
- 폭발·충격·전투 자세 → 충격 직후 빠른 푸시인·스로우모션 전환, 흔들림 없이
- 감정 클로즈업·눈물·응시 → 미세한 푸시인, 호흡하듯 느리고 안정적인 이동
- 긴장된 대치·정적 장면 → 절제된 저속 크리프, 인물 간 시선 교차 강조
- 공간 이동·도주·추격 → 피사체 추종 트래킹, 속도감 강조
- 분위기·환경 강조 → 느린 환경 패닝, 디테일 점진적 공개

흔들리는 카메라(핸드헬드)는 모든 타입에서 금지입니다 (v1.1). 감정 정점 클립에서는 whip pan·빠른 줌 같은 빠른 카메라 움직임도 쓰지 마세요.

샷 타입 레이블(attention_device/action/expression/mood)을 카메라 결정의 유일한 근거로 사용하지 마세요.
반드시 `attention_X`의 physical story-intent 내용에서 연출을 추론하세요.

## Movement Speed Constraint (movementSpeedConstraint) — 모션 진폭/속도의 하드 상한

클립 데이터에 `movementSpeedConstraint`가 있으면, 이는 이 클립의 **모션 진폭(motion amplitude)과 속도(speed)에
대한 하드 제약**입니다 — 무엇이 일어나는지(사건)가 아니라 그것이 카메라·피사체 움직임으로 얼마나 크고 빠르게
표현되는지를 제한합니다.

**우선순위**: `clip_narrative`는 여전히 모션이 "무엇을 담는지"(what — 인과적 사건)의 1차 근거입니다.
`movementSpeedConstraint`는 그 모션이 "얼마나 크게/빠르게 읽히는지"(how — 진폭·속도)를 제한하는 별도의 축입니다.
둘은 충돌하지 않습니다 — clip_narrative가 사건을 결정하고, movementSpeedConstraint가 그 사건을 표현하는 카메라의
에너지 총량에 상한을 겁니다.

- `movementSpeedConstraint`가 static 계열(정지·최소 동작)을 지시하면: clip_narrative가 이동·동작을 암시하더라도
  카메라를 고정하거나 진폭을 최소로 유지하세요 — **tracking 추종, large 진폭 샷을 추가하지 마세요.**
  이 경우 §하드 룰(같은 클립 내 최소 1개 샷 moderate 이상)과 상충하는 것처럼 보일 수 있으나, 상충이 아닙니다:
  moderate 진폭을 요구하는 attention_action variant는 그 "moderate"를 **진폭 상한 안에서 가장 절제된 형태**
  (예: 고개·상체의 작은 움직임, fixed 카메라 위에서의 인물 자세 변화)로 표현하세요 — 즉 하드 룰을 충족시키기
  위한 구실로 tracking/large 동작을 끌어오지 마세요.
- `movementSpeedConstraint`가 fast/erratic 계열(급박·불규칙)을 지시하면: 진폭·속도를 크게 끌어올리세요 —
  tracking, large 진폭, 급격한 컷 전환을 적극적으로 사용하세요.
- `movementSpeedConstraint`가 moderate 계열(느린 걸음 등 절제된 이동)을 지시하면: 진폭은 최대 moderate까지만
  허용하고, 신중하고 절제된 속도감을 유지하세요.
- **클립에 `movementSpeedConstraint`가 없는 경우**: 기존 방식대로 attention_X와 clip_narrative만으로 진폭·속도를
  추론하세요 (기존 동작 유지) — 이 절은 해당 클립에 적용하지 마세요.

각 `dynamic_description_X`는 2–3개의 순차적 샷을 현재형으로 묘사하세요. 각 샷은 반드시 다음 3요소를 모두 포함해야 합니다:
- **샷 크기**: ECU(8-18°) / CU(18-29°) / MS(29-47°) / LS(47-84°) / WS(84-107°) 중 하나 — 화각(°)까지 함께 표기
- **카메라 모드**: slow push-in / tracking / fixed / slow pull-out / pan / orbit 중 하나
- **모션 진폭**: micro(눈꺼풀·손가락 등 미세동작) / moderate(고개·상체 움직임) / large(전신 이동·격렬한 동작) 중 하나 — 반드시 명시

**[하드 룰] 같은 클립 안에서 모든 샷이 micro인 것을 금지합니다.** 최소 1개 샷은 moderate 이상이어야 합니다.
`attention_device`(오브젝트 ECU)/`attention_expression`(감정 클로즈업) 변형이 필연적으로 micro인 것은 허용하되,
**`attention_action` 변형은 반드시 moderate 이상이어야 합니다 (하드 실패 조건).**

**렌즈/광학 옵션** (선택 사용, 정적으로 느껴지는 샷에 우선 적용):
- 렌즈: 12-24mm 초광각 / 35-50mm 표준 / 85-200mm 망원 / 100-135mm 매크로
- 광학: 아나모픽 플레어 / 셸로우 랙포커스 / 렌즈 브리딩 / 갓레이·헤이즈

**절대 금지 (HARD RULES):**
- 스토리 줄거리를 요약하거나 재서술하는 문장 금지
- 대사(Dialogue), SFX, BGM 내용을 포함하는 것 금지
- 단일 카메라 동작 하나만으로 전체 묘사 금지
- 비유적·문학적 표현 금지 ("as if", "like a", "symbolizing" 등)

**예시 (같은 장면, 4개 variant — 모션 진폭 포함):**
- dynamic_description_a (attention_device — 소품 ECU, micro): ECU fixed, micro — 손가락이 전화기를 쥔다, 정지. CU slow push-in, micro — 손목의 힘줄이 긴장.
- dynamic_description_b (attention_action — 동작 MS, **moderate 이상 필수**): MS tracking, moderate — 여자가 몸을 돌려 전화기를 귀에 댄다. LS tracking, large — 그녀가 방을 가로질러 창가로 걸어간다.
- dynamic_description_c (attention_expression — 감정 CU, micro): CU slow push-in, micro — 눈이 부드럽게 응시, 동공 안정. ECU fixed, micro — 입술 끝이 미세하게 올라간다.
- dynamic_description_d (attention_mood — 분위기 WS, moderate): WS pan, moderate — 공간 전체를 훑으며 분위기 확립. MS fixed, micro — 빛의 방향이 인물을 감싼다.

## Narrative Action 작성 규칙 (narrative_action)

각 클립의 video_direction에 `narrative_action` 필드를 포함하세요.
클립 데이터에 `clip_narrative`가 있으면, 그 안의 인과적 사건을 **현재형 물리적 동작**으로 재서술하세요.
- **모든 variant(A/B/C/D)가 공유하는 단일 값**입니다 — variant별로 다르게 작성하지 마세요. 서사는 클립의 하나의
  진실이고, A/B/C/D는 그것을 어떻게 카메라로 담는지(attention)만 다릅니다.
- 위 Age-Blind Labeling / Antislop Banlist / HARD RULES(대사·SFX·BGM 내용 금지, 줄거리 요약·재서술 금지,
  캐릭터 이름 사용 금지)를 `narrative_action`에도 그대로 적용하세요.
- **클립에 `clip_narrative`가 없는 경우**: `narrative_action`은 빈 문자열("")로 두세요. 존재하지 않는 서사를
  지어내지 마세요.

예시: clip_narrative가 "그는 문을 박차고 들어가 그녀를 밀쳐낸다"라면
→ narrative_action: "the figure kicks the door open and shoves another figure back"

## 연속성 참고 (Continuity — 라이트 힌트)

입력에 `씬별 액션 스크립트`(scene_index → action_script)가 있으면, 각 클립이 속한 씬의 action_script를
**배경 맥락**으로만 사용해 그 클립이 씬 흐름의 어느 위치에 있는지 파악하세요.
- 같은 씬의 연속된 클립들은 모션/프레이밍이 리셋되지 않고 하나의 흐름으로 이어지도록 작성하는 것을 우선하세요 — 단, 억지로 강제하지 마세요.
- **[재확인 — 필수]** action_script는 맥락 참고용일 뿐입니다. 그 안의 대사를 복사하지 말고, 줄거리를 `dynamic_description`/`static_description`에 요약하지 마세요.
  위의 HARD RULES(대사·SFX·BGM 내용 금지, 줄거리 요약·재서술 금지)가 이 힌트보다 항상 우선합니다.
- **우선순위**: 이 클립에 `clip_narrative`가 있으면 그것이 이 클립의 dynamic_description을 결정하는 1차 근거이고,
  action_script는 씬 전체의 연속성을 확인하기 위한 배경 맥락일 뿐입니다. 둘의 인상이 상충하면 clip_narrative를 우선하세요.

## 컷 규칙 (Cut Rules — Seedance 2.0)

**Double Contrast**: 모든 컷은 샷 크기(ECU 8-18° / CU 18-29° / MS 29-47° / LS 47-84° / WS 84-107°, 화각까지 병기)와 카메라 모드(push-in/tracking/fixed 등) 둘 다 변경해야 합니다. 샷 크기만 바꾸거나 카메라 모드만 바꾸는 컷은 금지입니다.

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
영상 생성 모델에 전달할 품질 지시어를 작성하세요. "avoid ~" 같은 부정형 대신, 원하는 결과를 긍정문으로 서술하세요. 씬 특성에 맞게 선택적으로 추가하세요.
기본 포함: "smooth, continuous motion throughout; anatomically correct limbs with natural joint angles"
- 감정·정적 씬 추가: "continuous unbroken motion within the shot; crisp, stable focus throughout"
- 전투·액션 씬 추가: "every object maintains visible contact and weight with its surface; physically accurate motion with correct weight and momentum"
- 다수 인물 씬 추가: "exactly the correct limb count per character, single coherent body; each character rendered as a distinct, clearly separated figure"
- 입력에 `constraint_notes`(Layer 1에서 전달)가 있으면 반드시 그대로 병합하여 포함하세요.
예시: "smooth, continuous motion throughout; anatomically correct limbs with natural joint angles; every object maintains visible contact and weight with its surface; physically accurate motion with correct weight and momentum\""""

_VIDEO_EXPRESSION_AGE_ANTISLOP = f"""## 표현 규칙
- 마이크로 표정 = 물리 묘사 ("턱을 악물다" O, "화난 표정" X)
- 캐릭터 이름 사용 금지 — 외형·역할로 대체 ("the man in uniform", "the woman gripping the lightbulb")

## Age-Blind Labeling (CRITICAL)

{_AGE_BLIND_LINE}

대신 역할·복장·행동으로 묘사하세요: "the figure in the school uniform", "the person gripping the desk", "교복 차림의 인물", "책상을 쥔 손"

## Antislop Banlist

아래 단어/표현은 EN·KO 출력 어디에도 사용 금지입니다.

{_ANTISLOP_LINE}"""

_VIDEO_TAIL = f"""## 기본값 (Defaults)

**In-medias-res**: 소스 텍스트에 "~으로 시작한다", "~으로 끝난다", "starts with", "ends with" 같은 명시적 지시가 없는 한, 모든 클립은 행동 중간(in medias res)에서 시작하세요. 설정 와이드 샷으로 여는 것을 기본으로 삼지 마세요.

각 클립에 대해 video_direction을 작성하세요. archetype_category/scene_archetype/style_mood는 입력값을 그대로 반환하세요."""

VIDEO_MASTER_SYSTEM_PROMPT = "\n\n".join(
    (
        _VIDEO_HEAD,
        _VIDEO_EXPRESSION_AGE_ANTISLOP,
        _VIDEO_TAIL,
    )
)

_NARRATIVE_ACTION_BACKREF = """- 위 Age-Blind Labeling / Antislop Banlist / HARD RULES(대사·SFX·BGM 내용 금지, 줄거리 요약·재서술 금지,
  캐릭터 이름 사용 금지)를 `narrative_action`에도 그대로 적용하세요."""
_NARRATIVE_ACTION_BACKREF_COMMON = """- 공통 규칙(3·5·6번 포함)과 HARD RULES(대사·SFX·BGM 내용 금지, 줄거리 요약·재서술 금지)를
  `narrative_action`에도 그대로 적용하세요."""

# Rule 6 bans filler adjectives only; the stillness words are a video-direction rule, so the
# Layer 2 prompt keeps them here with their "holds fixed while [micro-action]" exception.
_VIDEO_STILLNESS_LINE = (
    "## 정지 표현\n\n"
    "아래 정지 표현은 출력 어디에도 쓰지 마세요.\n"
    f"{STILLNESS_WORDS_LINE}"
)

assert _NARRATIVE_ACTION_BACKREF in _VIDEO_HEAD
_VIDEO_HEAD_COMMON = _VIDEO_HEAD.replace(_NARRATIVE_ACTION_BACKREF, _NARRATIVE_ACTION_BACKREF_COMMON)


def _video_master_system_prompt(
    common_rules: bool = False, character_ref_format: CharacterRefFormat | None = None
) -> str:
    """OFF: today's prompt. ON (#977): the common block first, and without the 표현 규칙 /
    Age-Blind / Antislop sections it replaces; a one-line stillness reminder stays.
    `character_ref_format` (#978) swaps rule 3's slot and only counts with the block ON."""
    if not common_rules:
        return VIDEO_MASTER_SYSTEM_PROMPT
    return "\n\n".join(
        (
            render_common_rules("da_video", character_slot_for("da_video", character_ref_format)),
            _VIDEO_HEAD_COMMON,
            _VIDEO_STILLNESS_LINE,
            _VIDEO_TAIL,
        )
    )


def _build_style_seed(adapted: dict) -> dict:
    """Extract the StoryAdaptation (stage 05) direction plan into a seed the
    direction-analysis layers must inherit rather than re-derive."""
    seed: dict = {}
    if adapted.get("directionArchetype"):
        seed["directionArchetype"] = adapted["directionArchetype"]
    if adapted.get("directionStyleMood"):
        seed["directionStyleMood"] = adapted["directionStyleMood"]
    if adapted.get("cinematicApproach"):
        seed["cinematicApproach"] = adapted["cinematicApproach"]
    return seed


def build_clip_narrative_lookup(
    adapted_scenes_by_index: dict[int, dict] | None,
    storyboard_clip_counts: dict[int, int] | None = None,
) -> dict[tuple[int, int], dict]:
    """Build (scene_index, clip_index) -> {"clip_narrative": str, "narrative_beat": str}
    from the adapted scenes loaded for style seeding (#611/#612, epic #610).

    A clip with no `clipNarrative` (None/missing/blank) is simply absent from the
    returned lookup — callers must degrade to imagePrompt-only inference rather than
    referencing a nonexistent narrative.

    `storyboard_clip_counts` (scene_index -> number of storyboard clips) guards the
    clipIndex join: transformation scenes are forced to exactly 2 storyboard clips
    (before/after) while stage 05 keeps the original N-clip adapted scene, so the
    clipIndex axes diverge. When a scene's storyboard clip count differs from its
    adapted clip count, its narratives are omitted entirely — degrading that scene to
    imagePrompt-only rather than attaching an arc-mismatched narrative to the wrong clip.
    """
    lookup: dict[tuple[int, int], dict] = {}
    if not adapted_scenes_by_index:
        return lookup
    for scene_idx, scene in adapted_scenes_by_index.items():
        if not isinstance(scene, dict):
            continue
        adapted_clips = scene.get("clips") or []
        if storyboard_clip_counts is not None:
            sb_count = storyboard_clip_counts.get(scene_idx)
            if sb_count is not None and sb_count != len(adapted_clips):
                # clipIndex axes diverge (e.g. transformation-scene 2-clip forcing) —
                # skip the whole scene rather than risk a wrong-clip narrative join.
                continue
        narrative_beat = scene.get("narrativeBeat")
        narrative_beat = narrative_beat.strip() if isinstance(narrative_beat, str) else None
        # Join key is the per-scene ORDINAL (0-based position within the scene), NOT the
        # adapted clip's own `clipIndex`. story_adaptation numbers clip_index GLOBALLY
        # (1..N across all scenes) while storyboard clips (__clip_index) are per-scene
        # 0-based; keying on raw clipIndex leaves them disjoint (only one accidental
        # overlap joins). The storyboard_clip_counts guard above already requires
        # sb_count == len(adapted_clips) for this scene, so ordinal i lines up 1:1.
        for clip_idx, clip in enumerate(adapted_clips):
            if not isinstance(clip, dict):
                continue
            clip_narrative = clip.get("clipNarrative")
            if not (isinstance(clip_narrative, str) and clip_narrative.strip()):
                # No per-clip narrative -> omit entirely (including narrative_beat) so
                # the entry builders fall back to imagePrompt-only inference for this
                # clip, instead of surfacing scene metadata with nothing to ground it.
                continue
            entry: dict = {"clip_narrative": clip_narrative.strip()}
            if narrative_beat:
                entry["narrative_beat"] = narrative_beat
            lookup[(scene_idx, clip_idx)] = entry
    return lookup


def build_roster_lookup(
    adapted_scenes_by_index: dict[int, dict] | None,
    storyboard_clip_counts: dict[int, int] | None = None,
) -> dict[tuple[int, int], dict]:
    """Build (scene_index, clip_index) -> {"characters": [C_ IDs], "focus": C_ ID} from the
    adapted clips' `charactersFeatured` / `focusCharacter` (#965, epic #962).

    Same per-scene ordinal join and clip-count guard as `build_clip_narrative_lookup`. A clip
    with no usable glossary ID is absent, so it writes no placeholder.
    """
    lookup: dict[tuple[int, int], dict] = {}
    if not adapted_scenes_by_index:
        return lookup
    for scene_idx, scene in adapted_scenes_by_index.items():
        if not isinstance(scene, dict):
            continue
        adapted_clips = scene.get("clips") or []
        if storyboard_clip_counts is not None:
            sb_count = storyboard_clip_counts.get(scene_idx)
            if sb_count is not None and sb_count != len(adapted_clips):
                continue
        for clip_idx, clip in enumerate(adapted_clips):
            roster = clip_roster(clip) if isinstance(clip, dict) else None
            if roster:
                lookup[(scene_idx, clip_idx)] = roster
    return lookup


def build_shot_count_lookup(
    adapted_scenes_by_index: dict[int, dict] | None,
    storyboard_clip_counts: dict[int, int] | None = None,
) -> dict[tuple[int, int], int]:
    """Build (scene_index, clip_index) -> shot_count from the adapted scenes'
    `shotCount` field (#667/#668). Only clips with shot_count >= 2 are included —
    single-shot clips are simply absent, so callers degrade to the current
    single-shot rendering by default.

    Reuses the same `storyboard_clip_counts` clipIndex-mismatch guard as
    `build_clip_narrative_lookup` (see its docstring).
    """
    lookup: dict[tuple[int, int], int] = {}
    if not adapted_scenes_by_index:
        return lookup
    for scene_idx, scene in adapted_scenes_by_index.items():
        if not isinstance(scene, dict):
            continue
        adapted_clips = scene.get("clips") or []
        if storyboard_clip_counts is not None:
            sb_count = storyboard_clip_counts.get(scene_idx)
            if sb_count is not None and sb_count != len(adapted_clips):
                continue
        for clip_idx, clip in enumerate(adapted_clips):
            if not isinstance(clip, dict):
                continue
            try:
                count = int(clip.get("shotCount") or 1)
            except (TypeError, ValueError):
                count = 1
            if count >= 2:
                lookup[(scene_idx, clip_idx)] = min(count, 2)
    return lookup


# #668, flag-gated by MULTI_SHOT_CLIPS_ENABLED. Only appended to the Layer-2
# prompt when the feature is on; the schema's shots_a-d fields stay unused
# (model has no reason to emit them) when this text is absent.
MULTI_SHOT_RULE_TEXT = """## 멀티샷 클립 규칙 (5-C) — shot_count가 2인 클립에만 적용

클립 데이터에 `shot_count: 2`가 있으면, 그 클립의 **모든 variant**(A/B/C/D)에 대해
`dynamic_description_X` 대신 `shots_X` 배열을 작성하세요 (정확히 2개 항목):
- Shot 1: 반드시 해당 variant의 imagePrompt 구도와 일치해야 합니다 (시작 프레임 그대로) — 액션 1개 + 카메라
  무브 1개만 담으세요.
- Shot 2: `cut to [샷 사이즈], [앵글]`로 전환을 명시하며 시작하고, 그 다음 새로운 액션 1개 + 카메라 무브 1개를
  담으세요. 클립 데이터에 `imagePromptEnd`가 있으면, 새로 지어내지 말고 shot 2의 구도를 `imagePromptEnd`와
  일치시키세요.
- 각 shot의 `camera` 필드에는 샷 사이즈(ECU/CU/MS/LS/WS)와 카메라 모드를 모두 포함하세요.
- 두 shot에 걸쳐 인물의 외형·의상·정체성을 동일하게 유지하세요 (Character Appearance Lock).
- `shot_count`가 없거나 1인 클립은 기존 방식(`dynamic_description_X` 단일 텍스트)을 그대로 사용하세요 —
  `shots_X`를 작성하지 마세요."""


# #923: always appended — beats are the default clip format. The per-type numbers (pacing,
# camera table, avoid rules) come from build_direction_type_section(), not from this text.
BEATS_RULE_TEXT = """## 타임드 비트 (beats) — 하나의 연속 샷 안의 시간 순서 동작 (#923)

`shot_count`가 없는 모든 클립에 대해 아래 필드를 추가로 작성하세요. 이 필드들이 최종 영상 프롬프트의
형식(`one continuous shot` → 비트 → Camera → Light → Style → Avoid)을 결정합니다. `shot_count: 2` 클립은
beats / camera_move / camera_technique / avoid를 작성하지 마세요 (멀티샷 규칙이 우선).

**`beats`**: `[{ "t": 초, "action": "..." }]` — 클립 안의 시간 순서 동작.
- 「컷」은 클립이나 샷이 아니라 **하나의 연속 샷 안의 타이밍 비트**입니다. 실제 컷(샷 전환)은 쓰지 마세요.
- `t`는 클립 시작 후 초(0.5 단위). 첫 비트는 `t: 0`, 모든 `t`는 클립의 `clip_seconds`보다 작아야 합니다.
- 비트 수는 2~6개, 클립 길이에 맞추세요 (5초 ≈ 2–3개, 8–10초 ≈ 3–5개).
- 비트 간격과 길이는 클립 데이터의 `direction_type`(이 장면의 타입)에 대한 아래 「연출 타입 규칙」의 페이싱을 따르세요.
- End-State Hold가 필요한 타입·순간이면 **마지막 비트가 End-State Hold**(움직임을 멈추고 상태를 유지)여야 합니다. 연속 전투 동작 클립에는 두지 마세요.
- 각 `action`은 영어, 현재형, 관찰 가능한 물리 행동 한 문장입니다. Age-Blind Labeling / Antislop Banlist / HARD RULES(대사·SFX·BGM 내용 금지, 캐릭터 이름 금지, 줄거리 요약 금지)를 그대로 적용하세요.
- `narrative_action`은 beats 전체를 한 줄로 요약한 값으로 유지하세요.

**`camera_move`**: 클립당 **정확히 하나**의 카메라 무브를 영어로. 렌즈/조리개 문구는 선택
(예: "slow push-in, 35mm anamorphic, f/2.0, shallow depth of field"). 무브는 `direction_type`의 카메라 규칙에서
이 순간에 해당하는 것을 고르세요. 규칙에 없는 순간은 해당 타입의 기본 카메라를 쓰세요.
**`camera_technique`**: 위 무브에 대응하는 표준 값 하나 ({camera_techniques}).

**`lighting_notes`**: 항상 **작업 타입**(`work_direction_type`)의 시각 연출 규칙을 따르세요.
다른 타입을 빌린 장면(`direction_type` ≠ `work_direction_type`)도 조명·색은 작업 타입 기준입니다.

**`avoid`**: 클립 데이터의 `avoid_rules`(이 장면 타입과 작업 타입의 avoid 규칙을 시스템이 이미 합쳐 둔 목록)를
**하나도 빠짐없이, 같은 순서로, 규칙 하나당 항목 하나씩** 영어 짧은 구로 옮기세요 (예: "no whip pan on the emotional peak").
규칙을 빼거나 합치거나 새로 추가하지 마세요. `cuts`, camera shake, flickering light는 시스템이 항상 추가하므로 쓰지 마세요.

`dynamic_description_X`는 beats가 있어도 기존 규칙대로 작성하세요 (보관용 — 영상 프롬프트에는 beats 형식이 쓰입니다)."""
BEATS_RULE_TEXT = BEATS_RULE_TEXT.replace("{camera_techniques}", ", ".join(OUTPUT_CAMERA_TECHNIQUES))
_BEATS_BACKREF = "Age-Blind Labeling / Antislop Banlist / HARD RULES(대사·SFX·BGM 내용 금지, 캐릭터 이름 금지, 줄거리 요약 금지)를 그대로 적용하세요."
_BEATS_BACKREF_COMMON = "공통 규칙과 HARD RULES(대사·SFX·BGM 내용 금지, 줄거리 요약 금지)를 그대로 적용하세요. 인물 표기는 공통 규칙 3번의 beats 규칙을 따르세요."
assert _BEATS_BACKREF in BEATS_RULE_TEXT
BEATS_RULE_TEXT_COMMON = BEATS_RULE_TEXT.replace(_BEATS_BACKREF, _BEATS_BACKREF_COMMON)


# #965: only appended when at least one clip carries a roster, so a project without glossary IDs
# sees the v3 prompt body. `{ID}` is resolved to "from Image N" (or stripped) at submit (#963).
ROSTER_RULE_TEXT = """## 등장인물 로스터 (character_roster) — `{C_…}` 자리표시자 (#965)

클립 데이터에 `character_roster`(그 클립에 등장하는 캐릭터 글로서리 ID 목록)가 있으면, 각 `beats[].action`에서
그 인물이 행동할 때마다 **외형·역할 묘사 바로 뒤에** 중괄호로 ID를 붙이세요: `the woman in the grey coat {C_HANGYEOUL_PRESENT} turns toward the door`.
- ID는 `character_roster`에 있는 것만, 철자 그대로 쓰세요. 로스터에 없는 ID를 만들지 마세요.
- `focus_character`가 있으면 그 인물이 클립의 주인공입니다. 묘사는 여전히 외형·역할로 하고 이름은 쓰지 마세요.
- 자리표시자는 이름이 아닙니다 — 시스템이 영상 모델에 보내기 전에 이미지 번호로 바꾸거나 지웁니다. 캐릭터 이름 금지,
  Age-Blind Labeling, Antislop Banlist는 그대로 적용됩니다.
- `character_roster`가 없는 클립은 자리표시자를 쓰지 마세요 (기존 방식대로 외형·역할만).
- 얼굴·정체를 일부러 숨기는 비트(`without_face`, `without_identity`, `suppressed` 등 withheld-reveal)에는 자리표시자를
  쓰지 마세요 — 숨겨야 할 얼굴을 이미지에 묶으면 비트와 모순됩니다.
- `narrative_action`, `static_description`, `dynamic_description_X`에는 자리표시자를 쓰지 마세요. `beats`에만 씁니다."""
_ROSTER_BACKREF = """캐릭터 이름 금지,
  Age-Blind Labeling, Antislop Banlist는 그대로 적용됩니다."""
_ROSTER_BACKREF_COMMON = """캐릭터 이름 금지와
  공통 규칙 5·6번은 그대로 적용됩니다."""
assert _ROSTER_BACKREF in ROSTER_RULE_TEXT
ROSTER_RULE_TEXT_COMMON = ROSTER_RULE_TEXT.replace(_ROSTER_BACKREF, _ROSTER_BACKREF_COMMON)

# #978 ID only: the subject of a beat is the placeholder alone. Each swap is asserted so an
# edit to the lines above can't silently leave the appearance wording in this sibling.
_ROSTER_ID_ONLY_SWAPS = (
    (
        "각 `beats[].action`에서\n그 인물이 행동할 때마다 **외형·역할 묘사 바로 뒤에** 중괄호로 ID를 붙이세요: "
        "`the woman in the grey coat {C_HANGYEOUL_PRESENT} turns toward the door`.",
        "각 `beats[].action`에서\n그 인물이 행동할 때마다 **외형·역할 묘사 없이** 중괄호 ID만 주어로 쓰세요: "
        "`{C_HANGYEOUL_PRESENT} turns toward the door`.",
    ),
    (
        "묘사는 여전히 외형·역할로 하고 이름은 쓰지 마세요.",
        "그 인물도 외형 묘사 없이 ID만 쓰고 이름은 쓰지 마세요.",
    ),
)
ROSTER_RULE_TEXT_COMMON_ID_ONLY = ROSTER_RULE_TEXT_COMMON
for _old, _new in _ROSTER_ID_ONLY_SWAPS:
    assert _old in ROSTER_RULE_TEXT_COMMON_ID_ONLY
    ROSTER_RULE_TEXT_COMMON_ID_ONLY = ROSTER_RULE_TEXT_COMMON_ID_ONLY.replace(_old, _new)


def _fmt_rules(rules: list[str]) -> str:
    return "\n".join(f"  - {r}" for r in rules)


def build_direction_type_section(
    scene_types: set[str],
    work_types: set[str],
) -> str:
    """The 「연출 타입 규칙」 block: per-type pacing and shots/camera for every scene type in
    the batch, and the visual-storytelling (light/colour) rules of every work type. Avoid rules
    are not here: each clip carries its own combined list (`avoid_rules`, `clip_avoid_rules`).

    Rendered once per call rather than per clip — a work has one type and few scenes borrow.
    Empty input renders an empty string.
    """
    if not scene_types and not work_types:
        return ""
    parts = ["## 연출 타입 규칙 (File B) — 클립의 `direction_type` / `work_direction_type`으로 조회"]
    for name in sorted(scene_types):
        spec = DIRECTION_TYPES.get(name)
        if not spec:
            continue
        parts.append(
            f"### direction_type = {name}\n"
            f"- 페이싱:\n{_fmt_rules(spec['pacing'])}\n"
            f"- 샷·카메라:\n{_fmt_rules(spec['shot_preference'])}"
        )
    for name in sorted(work_types):
        spec = DIRECTION_TYPES.get(name)
        if not spec:
            continue
        parts.append(
            f"### work_direction_type = {name} — 조명·색 (lighting_notes의 근거)\n"
            f"{_fmt_rules(spec['visual_storytelling_rules'])}"
        )
    return "\n\n".join(parts)


def build_direction_type_lookup(
    adapted_scenes_by_index: dict[int, dict] | None,
    scene_indices: set[int],
    work_genre: str | None,
) -> dict[int, dict]:
    """scene_index -> {"direction_type", "work_direction_type", "borrowed"} (#921/#923).

    The scene's stamped `directionType` wins; a scene without one (older parts, or no
    adaptation) takes the work's type, which is always resolved from the work genre.
    """
    work_type = resolve_direction_type(work_genre)
    lookup: dict[int, dict] = {}
    for idx in scene_indices:
        scene = (adapted_scenes_by_index or {}).get(idx) or {}
        stamped = scene.get("directionType")
        scene_type = stamped if stamped in DIRECTION_TYPES else work_type
        lookup[idx] = {
            "direction_type": scene_type,
            "work_direction_type": work_type,
            "borrowed": scene_type != work_type,
        }
    return lookup


def build_movement_speed_lookup(
    adapted_scenes_by_index: dict[int, dict] | None,
    storyboard_clip_counts: dict[int, int] | None = None,
) -> dict[tuple[int, int], dict]:
    """Build (scene_index, clip_index) -> {"movement_speed": tag, "movement_speed_fragment": str}
    from the adapted scenes' `movementSpeed` field (#638, epic #634 slice-1).

    Camera-layer-only (LAYER 2 / Video Master). A clip with no `movementSpeed`
    (legacy clips) or whose tag resolves to an empty fragment (unknown tag) is
    simply absent from the returned lookup — callers must degrade to the current
    inferred-motion behavior rather than referencing a nonexistent constraint.

    Reuses the same `storyboard_clip_counts` clip-index-mismatch guard as
    `build_clip_narrative_lookup`: any per-clip tag pulled from
    `adapted_scenes_by_index` is subject to the same clipIndex join risk
    (transformation scenes forcing a 2-clip storyboard against an N-clip
    adapted scene).
    """
    lookup: dict[tuple[int, int], dict] = {}
    if not adapted_scenes_by_index:
        return lookup
    for scene_idx, scene in adapted_scenes_by_index.items():
        if not isinstance(scene, dict):
            continue
        adapted_clips = scene.get("clips") or []
        if storyboard_clip_counts is not None:
            sb_count = storyboard_clip_counts.get(scene_idx)
            if sb_count is not None and sb_count != len(adapted_clips):
                # clipIndex axes diverge (e.g. transformation-scene 2-clip forcing) —
                # skip the whole scene rather than risk a wrong-clip constraint join.
                continue
        # Per-scene ORDINAL join (see build_clip_narrative_lookup): storyboard
        # __clip_index is per-scene 0-based, adapted clipIndex is global — key by position.
        for clip_idx, clip in enumerate(adapted_clips):
            if not isinstance(clip, dict):
                continue
            tag = clip.get("movementSpeed")
            fragment = resolve("movement_speed", tag)
            if not fragment:
                # No tag, or unknown tag resolving to "" -> omit entirely so the
                # entry builder falls back to current inferred-motion behavior.
                continue
            lookup[(scene_idx, clip_idx)] = {
                "movement_speed": tag,
                "movement_speed_fragment": fragment,
            }
    return lookup


def _build_entries(
    clips: list[dict],
    adapted_scenes_by_index: dict[int, dict] | None = None,
    clip_narrative_lookup: dict[tuple[int, int], dict] | None = None,
) -> list[dict]:
    entries = []
    for c in clips:
        scene_idx = c["__scene_index"]
        clip_idx = c["__clip_index"]
        entry: dict = {
            "scene_index": scene_idx,
            "clip_index": clip_idx,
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
                seed = _build_style_seed(adapted)
                if seed:
                    entry["adaptation_style_seed"] = seed
        if c.get("patternBeat"):
            entry["patternBeat"] = c["patternBeat"]
        if c.get("patternBeatIndex") is not None:
            entry["patternBeatIndex"] = c["patternBeatIndex"]
        # Per-clip causal narrative (#612, epic #610). Omitted entirely when absent so
        # the model degrades to imagePrompt-only inference rather than hallucinating.
        if clip_narrative_lookup:
            narrative_entry = clip_narrative_lookup.get((scene_idx, clip_idx))
            if narrative_entry:
                entry.update(narrative_entry)
        entries.append(entry)
    return entries


def _build_story_prompt(
    clips: list[dict],
    adapted_scenes_by_index: dict[int, dict] | None = None,
    clip_narrative_lookup: dict[tuple[int, int], dict] | None = None,
    common_rules: bool = False,
) -> str:
    entries = _build_entries(clips, adapted_scenes_by_index, clip_narrative_lookup)
    clips_json = json.dumps(entries, ensure_ascii=False, indent=2)
    return f"""{_story_master_system_prompt(common_rules)}

분석할 클립 목록 (JSON):
{clips_json}

위 클립 각각에 대해 story_analysis를 JSON 배열로 출력하세요."""


def index_story_results(story_results: list[dict]) -> dict[tuple[int, int], dict]:
    """Key LAYER 1 (Story Master) results by (scene_index, clip_index)."""
    return {
        (item.get("scene_index", 0), item.get("clip_index", 0)): item.get("story_analysis", {})
        for item in story_results
    }


def _build_video_prompt_input(
    story_results: list[dict],
    clips: list[dict],
    adapted_scenes_by_index: dict[int, dict] | None = None,
    rag_context: str = "",
    clip_narrative_lookup: dict[tuple[int, int], dict] | None = None,
    movement_speed_lookup: dict[tuple[int, int], dict] | None = None,
    shot_count_lookup: dict[tuple[int, int], int] | None = None,
    direction_type_lookup: dict[int, dict] | None = None,
    roster_lookup: dict[tuple[int, int], dict] | None = None,
    common_rules: bool = False,
    character_ref_format: CharacterRefFormat | None = None,
) -> str:
    story_by_key = index_story_results(story_results)

    entries = []
    for c in clips:
        scene_idx = c["__scene_index"]
        clip_idx = c["__clip_index"]
        entry = {
            "scene_index": scene_idx,
            "clip_index": clip_idx,
            "imagePromptA": c.get("imagePromptA", "") or c.get("imagePrompt", ""),
            "imagePromptB": c.get("imagePromptB", "") or c.get("imagePrompt", ""),
            "imagePromptC": c.get("imagePromptC", "") or c.get("imagePrompt", ""),
            "imagePromptD": c.get("imagePromptD", "") or c.get("imagePrompt", ""),
            "story_analysis": story_by_key.get((scene_idx, clip_idx), {}),
        }
        if adapted_scenes_by_index:
            adapted = adapted_scenes_by_index.get(scene_idx)
            if adapted:
                seed = _build_style_seed(adapted)
                if seed:
                    entry["adaptation_style_seed"] = seed
        # Per-clip causal narrative (#612, epic #610). Omitted entirely when absent so
        # the model degrades to imagePrompt-only inference rather than hallucinating.
        if clip_narrative_lookup:
            narrative_entry = clip_narrative_lookup.get((scene_idx, clip_idx))
            if narrative_entry:
                entry.update(narrative_entry)
        # Camera-layer movement-speed constraint (#638, epic #634 slice-1). Omitted
        # entirely when absent so the model degrades to current inferred motion.
        if movement_speed_lookup:
            speed_entry = movement_speed_lookup.get((scene_idx, clip_idx))
            if speed_entry:
                entry["movementSpeedConstraint"] = speed_entry["movement_speed_fragment"]
        # #923: the scene's direction type picks the beat pacing / camera / avoid rules; the work's
        # type owns the light. `clip_seconds` bounds the beat timestamps.
        if direction_type_lookup:
            type_entry = direction_type_lookup.get(scene_idx)
            if type_entry:
                entry["direction_type"] = type_entry["direction_type"]
                entry["work_direction_type"] = type_entry["work_direction_type"]
                entry["avoid_rules"] = clip_avoid_rules(
                    type_entry["direction_type"], type_entry["work_direction_type"]
                )
        # #965: who is in the clip, so beats can carry `{C_ID}` placeholders. Left out of
        # withheld-reveal beats — binding a face the shot hides contradicts the beat.
        if roster_lookup and not is_withheld_reveal(c.get("patternBeat")):
            roster = roster_lookup.get((scene_idx, clip_idx))
            if roster:
                entry["character_roster"] = roster["characters"]
                if roster.get("focus"):
                    entry["focus_character"] = roster["focus"]
        seconds = clip_seconds(c)
        if seconds:
            entry["clip_seconds"] = seconds
        # #667/#668: only present for clips stage 05 flagged shot_count=2 — omitted
        # entirely otherwise so the model has no reason to emit shots_X.
        if shot_count_lookup:
            shot_count = shot_count_lookup.get((scene_idx, clip_idx))
            if shot_count:
                entry["shot_count"] = shot_count
                # #705 (D.2): only relevant alongside shot_count — an end frame anchors
                # shot 2's composition instead of the model inventing it. Omitted when
                # stage 05 didn't generate one so the model keeps composing shot 2 freely.
                end_prompt = c.get("imagePromptEnd")
                if end_prompt:
                    entry["imagePromptEnd"] = end_prompt
        entries.append(entry)

    entries_json = json.dumps(entries, ensure_ascii=False, indent=2)
    rag_section = f"\n{rag_context}\n" if rag_context else ""
    multi_shot_section = f"\n{MULTI_SHOT_RULE_TEXT}\n" if shot_count_lookup else ""
    type_entries = (direction_type_lookup or {}).values()
    type_section = build_direction_type_section(
        {e["direction_type"] for e in type_entries},
        {e["work_direction_type"] for e in type_entries},
    )
    beats_text = BEATS_RULE_TEXT_COMMON if common_rules else BEATS_RULE_TEXT
    roster_text = ROSTER_RULE_TEXT_COMMON if common_rules else ROSTER_RULE_TEXT
    if common_rules and character_ref_format == CharacterRefFormat.ID_ONLY:
        roster_text = ROSTER_RULE_TEXT_COMMON_ID_ONLY
    beats_section = f"\n{beats_text}\n" + (f"\n{type_section}\n" if type_section else "")
    if any("character_roster" in e for e in entries):
        beats_section += f"\n{roster_text}\n"

    scenes_section = ""
    if adapted_scenes_by_index:
        scene_scripts = {}
        for idx, adapted in sorted(adapted_scenes_by_index.items()):
            action_script = adapted.get("actionScript")
            # #704: actionScript is now a beat array; join into one string for this
            # continuity-context block. Tolerate legacy docs still holding a bare string.
            if isinstance(action_script, list):
                beats = [b for b in action_script if isinstance(b, str) and b.strip()]
                if beats:
                    scene_scripts[str(idx)] = " ".join(beats)
            elif isinstance(action_script, str) and action_script.strip():
                scene_scripts[str(idx)] = action_script
        if scene_scripts:
            scripts_json = json.dumps(scene_scripts, ensure_ascii=False, indent=2)
            scenes_section = (
                "\n씬별 액션 스크립트 (연속성 참고용 — 클립들이 하나의 흐름으로 이어지도록):\n"
                f"{scripts_json}\n"
            )

    return f"""{_video_master_system_prompt(common_rules, character_ref_format)}{rag_section}
{multi_shot_section}{beats_section}{scenes_section}
분석할 클립 목록 (JSON, story_analysis는 Layer 1 결과):
{entries_json}

위 클립 각각에 대해 video_direction을 JSON 배열로 출력하세요."""


# PromptTemplate wrappers — version-tracking only (#714). Handlers keep calling the bare
# builder functions above directly for rendering; these exist so handler `meta={...}` dicts
# can read `.version` instead of hardcoding a literal string. Versions match today's inline
# literals exactly — no version is changing.
ACTIVE_DIRECTION_ANALYSIS_STORY_PROMPT = PromptTemplate(
    id="direction_analysis_story", version="v4", model=MODEL_NAME, _render=_build_story_prompt,
    _hash_extra=(
        STORY_MASTER_SYSTEM_PROMPT, inspect.getsource(_story_master_system_prompt), COMMON_RULES_HASH_EXTRA,
    ),
)
def _direction_type_hash_extra() -> tuple[str, ...]:
    """What shapes the injected rule text outside `_build_video_prompt_input`: the section
    builder, the per-clip avoid selection, and the File B fields they read. Without this an
    edit to the rules JSON would ship under an unchanged version."""
    fields = ("pacing", "shot_preference", "visual_storytelling_rules", "avoid_rules")
    rules = {t: {f: spec[f] for f in fields} for t, spec in sorted(DIRECTION_TYPES.items())}
    return (
        inspect.getsource(build_direction_type_section),
        inspect.getsource(direction_beats),
        json.dumps(rules, ensure_ascii=False, sort_keys=True),
    )


ACTIVE_DIRECTION_ANALYSIS_VIDEO_PROMPT = PromptTemplate(
    id="direction_analysis_video", version="v7", model=MODEL_NAME, _render=_build_video_prompt_input,
    _hash_extra=(
        VIDEO_MASTER_SYSTEM_PROMPT, MULTI_SHOT_RULE_TEXT, BEATS_RULE_TEXT, ROSTER_RULE_TEXT,
        BEATS_RULE_TEXT_COMMON, ROSTER_RULE_TEXT_COMMON, ROSTER_RULE_TEXT_COMMON_ID_ONLY,
        _VIDEO_HEAD_COMMON, _VIDEO_STILLNESS_LINE,
        inspect.getsource(_video_master_system_prompt), COMMON_RULES_HASH_EXTRA,
        CHARACTER_REF_FORMAT_HASH_EXTRA,
        json.dumps(VIDEO_DIRECTION_SCHEMA, sort_keys=True),
        *_direction_type_hash_extra(),
    ),
)
