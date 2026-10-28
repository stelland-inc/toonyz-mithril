"""Common required rules shared by Story Adaptation, Storyboard and Direction Analysis (#977).

Pure strings — no I/O. Defines once:

- the age / filler / stillness word lists. `app.prompts.direction_analysis` re-exports them
  under their old names, and `app.core.direction_analysis_qa` / `series_video_guide` read
  them from there, so the QA linters see the same lists in the same order as before;
- the rule texts (numbered as in the CEO's 10/27 block, so a number means the same thing in
  every stage);
- `render_common_rules(stage)`, which returns the block for one stage.

No template calls the renderer until the gate (`COMMON_PROMPT_RULES_ENABLED`) is wired in,
so importing this module changes no prompt.
"""

import inspect
from typing import Final

from app.models.job import CharacterRefFormat

# ============================================================================
# Word lists — single source of truth for rules 5/6 and the Gate 6 QA linter
# (app.core.direction_analysis_qa, #659). Do not redefine these lists elsewhere.
# ============================================================================

AGE_WORDS_EN: list[str] = [
    "teenager", "teen", "young", "youth", "minor", "child", "boy", "girl",
    "adolescent", "juvenile", "underage", "youthful", "young-looking", "childlike",
]
AGE_WORDS_KO: list[str] = [
    "10대", "청소년", "어린", "미성년", "소년", "소녀", "아이", "어린이",
    "어린아이", "유년", "어려 보이는", "아이 같은",
]

# Stillness-only filler terms. They get a pass when the "camera holds fixed while
# [micro-action]" exception phrase is present nearby.
STILLNESS_WORDS_EN: list[str] = ["still shot", "static shot", "motionless", "frozen frame"]
STILLNESS_WORDS_KO: list[str] = ["정지 화면", "가만히", "고정된 장면"]

STILLNESS_EN_EXCEPTION_NOTE = (
    '(단, "camera holds fixed while [micro-action]" 형태의 의도적 정지 표현은 예외)'
)
STILLNESS_KO_EXCEPTION_NOTE = (
    '(단독 사용 시 — "카메라는 고정된 채 [미세 동작]"처럼 micro 동작과 함께 '
    "쓰이는 의도적 정지 표현은 예외)"
)

# Filler adjectives only (rule 6). The stillness terms are a video-direction rule and stay
# in the Direction Analysis video pass; its ANTISLOP lists are these plus STILLNESS_WORDS.
# Entries may carry a clarifying "(...)" annotation (e.g. "cinematic (as filler)");
# the annotation is prompt-facing prose, not part of the matched term.
FILLER_WORDS_EN: list[str] = [
    "ethereal", "haunting", "mesmerizing", "surreal", "breathtaking", "stunning",
    "majestic", "epic", "transcendent", "luminous", "enchanting", "captivating",
    "vibrant", "dreamlike", "cinematic (as filler)", "beautiful", "gorgeous",
    "incredible", "amazing", "magical", "mystical", "otherworldly",
]
FILLER_WORDS_KO: list[str] = [
    "황홀한", "몽환적인", "신비로운", "눈부신", "장엄한", "환상적인", "매혹적인",
    "숨막히는", "경이로운", "황홀하다", "눈부시다", "아름답다 (감탄 형용사)",
    "전율하는", "경외로운",
]

AGE_WORDS_LINE: Final[str] = (
    f"EN banned words: {', '.join(AGE_WORDS_EN)}\n"
    f"KO banned words: {', '.join(AGE_WORDS_KO)}"
)
FILLER_WORDS_LINE: Final[str] = (
    f"EN banned: {', '.join(FILLER_WORDS_EN)}\n"
    f"KO banned: {', '.join(FILLER_WORDS_KO)}"
)
STILLNESS_WORDS_LINE: Final[str] = (
    f"EN: {', '.join(STILLNESS_WORDS_EN)} {STILLNESS_EN_EXCEPTION_NOTE}\n"
    f"KO: {', '.join(STILLNESS_WORDS_KO)} {STILLNESS_KO_EXCEPTION_NOTE}"
)

# ============================================================================
# Rule texts
# ============================================================================

HEADER = (
    "[공통 필수 규칙 — 이 단계의 모든 출력에 적용]\n"
    "이 단계의 개별 지시와 충돌하면 이 규칙을 따르세요."
)

# Rules 5 and 6 apply to text the model writes, not to text it copies from the source.
SOURCE_TEXT_EXEMPTION = (
    "단, 원작에서 그대로 옮긴 글(대사, 인용한 나레이션)과 그 번역에는 5·6번을 적용하지 않습니다."
)

RULE_1_NO_INVENTION = (
    "1. 원작에 없는 사건·인물·장소·관계를 지어내지 마세요. 원작이 명시한 외형과 모순되는 "
    "묘사도 금지입니다. 원작이 말하지 않은 세부(복장·구도 등)를 채우는 것은 원작과 "
    "모순되지 않는 한 허용됩니다."
)

RULE_2_DIALOGUE_VERBATIM = (
    "2. 원작 대사는 글자 그대로 옮기세요. dialogue·narration·internalThought와 그 번역"
    "(dialogueEn·narrationEn)에는 화자 이름·ID를 앞에 붙이지 말고 (\"C_SUWAN_PRESENT: 너 "
    "최악이야.\" 금지 → \"너 최악이야.\"; 화자는 speaker 필드에 적습니다), 글로서리 ID"
    "(C_·L_·I_로 시작하는 식별자)도 쓰지 마세요. 인물 ID는 원작에서 그 인물을 부르는 "
    "이름(호칭·조사 포함)으로, 장소 ID는 일상적인 낱말(예: 병원, 집)로 적으세요. 번역문에서는 "
    "인물의 이름으로 번역하세요."
)

RULE_3_CHARACTER_BASE = (
    "3. 인물 참조: ID 전용 필드(charactersFeatured, speaker, focusCharacter, "
    "characterEmotions.character, primary_focus)에는 C_ ID를 철자 그대로 쓰세요. "
    "\"두 사람\", \"한 남자\", \"그 남자\", 다른 묘사 없이 쓴 \"the woman\"처럼 누구인지 "
    "가리키지 못하는 지칭은 금지입니다. "
    "장면에 맞는 시간대 변형(_PAST / _PRESENT 등)을 고르세요. 대사 안에서는 2번에 따라 "
    "원작의 호칭을 쓰세요."
)

RULE_3_NARRATIVE_BY_ID = (
    "서사 필드는 인물을 C_ ID로 지칭하세요."
)

RULE_4_LANGUAGE = (
    "4. 언어: 필드에 언어가 지정되어 있으면 그 언어로, 아니면 원작과 같은 언어로 쓰세요. "
    "지시문이나 예시가 한국어라는 이유로 번역하지 마세요."
)

RULE_5_NO_AGE_WORDS = (
    "5. 나이를 드러내는 단어를 쓰지 마세요. 대신 역할·복장·행동으로 묘사하세요 "
    "(\"the figure in the school uniform\", \"교복 차림의 인물\").\n"
    f"{AGE_WORDS_LINE}"
)

RULE_6_NO_FILLER = (
    "6. 내용 없는 수식어를 쓰지 마세요. 아래 단어/표현은 EN·KO 출력 어디에도 사용 금지입니다.\n"
    f"{FILLER_WORDS_LINE}"
)

RULE_7_VISIBLE_BODY = (
    "7. 감정은 감정 단어가 아니라 눈에 보이는 신체 변화로 쓰세요 "
    "(\"턱을 악물다\" O, \"화난 표정\" X; \"clenches jaw\" O, \"angry expression\" X)."
)

# ============================================================================
# Character reference (rule 3) slot — what reaches the image or video model.
# Default = today's formats. #978 passes its arm's text through `character_slot`.
# ============================================================================

DEFAULT_CHARACTER_SLOT: Final[dict[str, str]] = {
    "storyboard": (
        "imagePrompt* 안에서는 인물을 C_ ID로, 철자 그대로 쓰세요. 두 명 이상이 "
        "등장하면 각 인물의 왼쪽/오른쪽 위치를 명시하세요."
    ),
    "storyboard_derive": (
        "imagePrompt* 안에서는 인물을 C_ ID로, 철자 그대로 쓰세요. 두 명 이상이 "
        "등장하면 각 인물의 왼쪽/오른쪽 위치를 명시하세요."
    ),
    "da_story": "인물은 이름이나 ID가 아니라 외형·역할로 묘사하세요.",
    "da_video": (
        "narrative_action, static_description, dynamic_description_X에서는 인물을 이름이나 "
        "맨 ID가 아니라 외형·역할로 묘사하세요. beats[].action에서는 로스터 규칙을 따르세요: "
        "외형 묘사 뒤에 {C_ID}."
    ),
}

# #978: the two arms of the character reference A/B (spec §5.4). Selected per job by
# `character_slot_for`; the format value only picks among these constants and never appears
# in prompt text. A stage with no entry keeps its DEFAULT_CHARACTER_SLOT text, which is how
# ID + appearance keeps today's wording at `da_video` (the binder needs its braces).
_STORYBOARD_ID_ONLY_SLOT: Final[str] = (
    "imagePrompt* 안에서는 인물을 C_ ID만으로, 철자 그대로 쓰세요. 머리색·얼굴·체형·복장 "
    "같은 외형은 쓰지 마세요. 외형은 캐릭터 시트가 정합니다. 두 명 이상이 등장하면 각 "
    "인물의 왼쪽/오른쪽 위치를 명시하세요."
)
_STORYBOARD_ID_APPEARANCE_SLOT: Final[str] = (
    "imagePrompt* 안에서는 각 프롬프트에서 인물이 처음 나올 때 \"C_ID (외형)\"으로 쓰고, "
    "이후에는 C_ID만 쓰세요. 외형은 캐릭터 외형 목록에 그 인물이 있으면 그 문구를 쓰고, "
    "없으면 원작에서 가져오세요. C_ ID는 철자 그대로 쓰세요. 두 명 이상이 등장하면 각 "
    "인물의 왼쪽/오른쪽 위치를 명시하세요."
)

CHARACTER_REF_FORMAT_SLOTS: Final[dict[CharacterRefFormat, dict[str, str]]] = {
    CharacterRefFormat.ID_ONLY: {
        "storyboard": _STORYBOARD_ID_ONLY_SLOT,
        "storyboard_derive": _STORYBOARD_ID_ONLY_SLOT,
        "da_video": (
            "beats[].action에서 주어는 외형 없이 {C_ID}만 쓰세요 "
            "(예: {C_HANA_PRESENT} turns toward the door). static_description은 장소만 "
            "묘사하고 인물은 쓰지 마세요."
        ),
    },
    CharacterRefFormat.ID_APPEARANCE: {
        "storyboard": _STORYBOARD_ID_APPEARANCE_SLOT,
        "storyboard_derive": _STORYBOARD_ID_APPEARANCE_SLOT,
    },
}


def character_slot_for(stage: str, character_ref_format: CharacterRefFormat | None) -> str | None:
    """The rule 3 slot text for `stage` under `character_ref_format`, or None for the default."""
    if character_ref_format is None:
        return None
    return CHARACTER_REF_FORMAT_SLOTS.get(character_ref_format, {}).get(stage)


# Rule numbers per stage (spec §5.4). Stages 1–3, 7, 8, 9, 10 are absent on purpose.
STAGE_RULES: Final[dict[str, tuple[int, ...]]] = {
    "story_adaptation": (1, 2, 3, 4),
    "action_script": (1, 3, 4),
    "reasoning": (3,),
    "storyboard": (1, 2, 3, 4, 5, 6, 7),
    "storyboard_derive": (1, 3, 5, 6, 7),
    "da_story": (1, 3, 4, 5, 6, 7),
    "da_video": (1, 3, 4, 5, 6, 7),
}

_RULE_TEXT: Final[dict[int, str]] = {
    1: RULE_1_NO_INVENTION,
    2: RULE_2_DIALOGUE_VERBATIM,
    4: RULE_4_LANGUAGE,
    5: RULE_5_NO_AGE_WORDS,
    6: RULE_6_NO_FILLER,
    7: RULE_7_VISIBLE_BODY,
}

# Stages whose narrative fields refer to characters by ID (base of rule 3).
_NARRATIVE_BY_ID_STAGES = frozenset({"story_adaptation", "action_script"})


def render_common_rules(stage: str, character_slot: str | None = None) -> str:
    """Return the common-rules block for `stage`.

    `character_slot` replaces the default model-facing text of rule 3 (#978); None uses
    `DEFAULT_CHARACTER_SLOT`. Raises KeyError for a stage without common rules.
    """
    numbers = STAGE_RULES[stage]
    lines = [HEADER, ""]
    for number in numbers:
        if number == 3:
            lines.append(_render_rule_3(stage, character_slot))
        else:
            lines.append(_RULE_TEXT[number])
    if 5 in numbers or 6 in numbers:
        lines.append(SOURCE_TEXT_EXEMPTION)
    return "\n".join(lines)


def _render_rule_3(stage: str, character_slot: str | None) -> str:
    parts = [RULE_3_CHARACTER_BASE]
    if stage in _NARRATIVE_BY_ID_STAGES:
        parts.append(RULE_3_NARRATIVE_BY_ID)
    slot = character_slot if character_slot is not None else DEFAULT_CHARACTER_SLOT.get(stage)
    if slot:
        parts.append(slot)
    return " ".join(parts)


# Templates that take a format (#978) hash its slot texts on top of COMMON_RULES_HASH_EXTRA, so
# the default-format templates (story adaptation) keep the hash they have today.
CHARACTER_REF_FORMAT_HASH_EXTRA: Final[str] = "".join(
    (
        repr(sorted((fmt.value, sorted(slots.items())) for fmt, slots in CHARACTER_REF_FORMAT_SLOTS.items())),
        inspect.getsource(character_slot_for),
    )
)

# Every template that renders the block lists this in its `_hash_extra`: the constants
# the renderer interpolates are not in its source, so an edit to a rule text must change
# the hash on its own.
COMMON_RULES_HASH_EXTRA: Final[str] = "".join(
    (
        HEADER,
        SOURCE_TEXT_EXEMPTION,
        RULE_1_NO_INVENTION,
        RULE_2_DIALOGUE_VERBATIM,
        RULE_3_CHARACTER_BASE,
        RULE_3_NARRATIVE_BY_ID,
        RULE_4_LANGUAGE,
        RULE_5_NO_AGE_WORDS,
        RULE_6_NO_FILLER,
        RULE_7_VISIBLE_BODY,
        repr(sorted(DEFAULT_CHARACTER_SLOT.items())),
        repr(sorted(STAGE_RULES.items())),
        inspect.getsource(render_common_rules),
        inspect.getsource(_render_rule_3),
    )
)
