import inspect
from typing import TYPE_CHECKING

from app.core.camera_choreography import build_camera_rebalance_feedback
from app.core.location_binding import BoundPlace
from app.models.job import CharacterRefFormat
from app.prompts.base import PromptTemplate
from app.prompts.common_rules import (
    CHARACTER_REF_FORMAT_HASH_EXTRA,
    COMMON_RULES_HASH_EXTRA,
    character_slot_for,
    render_common_rules,
)
from app.prompts.expression_dictionary import (
    EXPRESSION_DICTIONARY_LEAD_IN,
    EXPRESSION_ENFORCEMENT_RULE,
    format_expression_dictionary_block,
)
from app.prompts.scene_redirection import build_redirection_block, format_redirection_block
from app.prompts.storyboard_clip_spec import (
    DIRECTION_PATTERN_TAGGING_INSTRUCTION,
    build_clip_spec_block,
    build_direction_pattern_block,
    build_translation_mode_instructions,
)

if TYPE_CHECKING:
    from app.models.job import JobDocument, TemplateSlot

MODEL_NAME = "gemini-3.8-flash"


# #938 (epic #899): `dialogue` / `narration` are read aloud by TTS, so they hold only the
# original spoken text — no speaker prefix, no glossary IDs. The speaker goes in `speaker`.
_DIALOGUE_PREFIX_RULE = """- 화자 이름·ID를 대사 앞에 붙이지 마세요 ("C_SUWAN_PRESENT: 너 최악이야." 금지 → "너 최악이야."). 화자는 speaker 필드에 적습니다."""

# Only where the storyboard itself draws clip boundaries. Clip-level (V2) mode translates
# Stage 35's clips one-to-one and forbids splitting them; Stage 35 applies this rule (#937).
_DIALOGUE_SPLIT_RULE = """
      - 한 클립의 dialogue는 한 명의 화자만의 말입니다. 두 인물이 대사를 주고받으면 화자마다 별도 클립으로 나누고, 한 dialogue에 두 화자의 말을 섞지 마세요."""

_DIALOGUE_ID_RULES = """
      - dialogue·narration에 글로서리 ID(C_·L_·I_로 시작하는 식별자)를 쓰지 마세요. 인물 ID는 원작에서 그 인물을 부르는 이름(호칭·조사 포함)으로, 장소 ID는 일상적인 낱말(예: 병원, 집)로 적으세요.
      - dialogueEn·narrationEn에도 글로서리 ID를 남기지 말고 인물의 이름으로 번역하세요."""


def _dialogue_rules(split_exchanges: bool, common_rules: bool = False) -> str:
    """#938 dialogue rules; `split_exchanges` is False only in clip-level (V2) mode.

    Gate ON (#977): the speaker-prefix and glossary-ID bullets are common rule 2, so only
    the exchange-splitting bullet is left.
    """
    split = _DIALOGUE_SPLIT_RULE if split_exchanges else ""
    if common_rules:
        return split.strip()
    return f"{_DIALOGUE_PREFIX_RULE}{split}{_DIALOGUE_ID_RULES}"

_SPEAKER_RULE = "dialogue의 화자 인물 ID. dialogue가 있으면 반드시 채우고, 없으면 빈 문자열."

_ORIGINAL_DIALOGUE_RULE = """- 위 "원문 대사" 블록은 이 원본 텍스트 대사의 원문입니다. 블록에 있는 대사는 dialogue에 따옴표를 빼고 글자 그대로 복사하세요. 단어를 빼거나 바꾸거나 지어내지 마세요.
- 블록에 없는 대사는 원본 텍스트에서 가져오되, 위 규칙(화자 접두어 금지, 글로서리 ID 대신 원작의 이름·낱말)을 지키세요."""

# Gate ON (#977): the prefix / glossary-ID rules live in common rule 2.
_ORIGINAL_DIALOGUE_RULE_COMMON = """- 위 "원문 대사" 블록은 이 원본 텍스트 대사의 원문입니다. 블록에 있는 대사는 dialogue에 따옴표를 빼고 글자 그대로 복사하세요. 단어를 빼거나 바꾸거나 지어내지 마세요.
- 블록에 없는 대사는 원본 텍스트에서 가져오되, 공통 규칙 2를 지키세요."""


def _build_original_dialogue_section(original_lines: list[str] | None, common_rules: bool = False) -> str:
    """The `원문 대사` block: the source text's quoted lines in their original wording (#938).

    The storyboard only sees IdConverter-tagged text, where a name is a glossary ID, so the
    speaker's own form of address and particle are gone. Empty when no original lines were
    recovered, leaving the prompt without the block and without the copy rule.
    """
    if not original_lines:
        return ""
    body = "\n".join(original_lines)
    rule = _ORIGINAL_DIALOGUE_RULE_COMMON if common_rules else _ORIGINAL_DIALOGUE_RULE
    return f"\n\n    원문 대사 (원작 표현 그대로):\n{body}\n    {rule}"


def _common_block(
    stage: str, common_rules: bool, character_ref_format: CharacterRefFormat | None = None
) -> str:
    """The common-rules block (#977), or "" with the gate OFF so the render is unchanged.

    `character_ref_format` (#978) swaps rule 3's character slot; None keeps the default.
    """
    if not common_rules:
        return ""
    return render_common_rules(stage, character_slot_for(stage, character_ref_format)) + "\n"


def _expression_rule_block(common_rules: bool) -> str:
    """Line above the expression dictionary. Gate ON keeps the table and swaps the rule
    sentence (common rule 7 says it) for a one-line lead-in."""
    return EXPRESSION_DICTIONARY_LEAD_IN if common_rules else EXPRESSION_ENFORCEMENT_RULE


def format_character_appearances_block(character_appearances: dict[str, str] | None) -> str:
    """Build the character-appearance anchor block injected into imagePromptC rules."""
    if not character_appearances:
        return ""
    lines = "\n".join(
        f"  - [{char_id}]: {appearance}"
        for char_id, appearance in character_appearances.items()
    )
    return f"""
**[CRITICAL: Character Appearance Lock — 캐릭터 외형 고정 규칙]**
아래 목록은 각 캐릭터의 **확정된(locked) 외형 묘사**입니다. 이 외형은 캐릭터 시트에서 추출된 것으로, 모든 클립에서 일관되게 유지되어야 합니다.

{lines}

이 외형 정보를 **imagePromptC**에 다음 3-파트 구조로 반드시 반영하십시오:
  1. **[Character sheet: <locked appearance>]** — 위 목록의 해당 캐릭터 외형을 그대로 사용
  2. **[Concrete expression: <attentionExpression>]** — 해당 클립의 attentionExpression에서 도출된 구체적인 표정/신체 반응
  3. **[Background: <background description>]** — imagePromptC의 단색 배경

**imagePromptC 적용 규칙:**
- 클립에 특정 캐릭터 ID가 등장할 경우, 반드시 해당 ID의 locked appearance를 프롬프트 앞에 삽입하십시오.
- 예: `[Character sheet: tall man in his 20s with black hair and sharp eyes] + [Concrete expression: furrowed brows and lips being bitten] + [Background: solid black]`

**일관성 규칙 (anti-"face flashing"):**
- 동일한 캐릭터 ID가 여러 클립에 걸쳐 반복 등장할 경우, 외형 묘사(hair color, eye shape, build)를 모든 클립에서 동일하게 유지하십시오. 클립마다 외모가 달라지는 "face flashing" 현상은 절대 금지입니다.
"""


def build_detected_locations_block(detected_locations: list[dict] | None) -> str:
    """Glossary location block for the free-form storyboard prompt (binding off)."""
    if not detected_locations:
        return ""
    loc_lines = "\n".join(
        f'  [{loc.get("id", "")}] {loc.get("name", "")} — {loc.get("description", "")}'
        for loc in detected_locations
    )
    return f"""
**[ID 컨버터에서 감지된 장소 전체 목록 — 필수 참조]**
아래는 원본 소설 전체에서 이미 식별·등록된 고유 장소 목록입니다. 콘티 작성 시 반드시 이 목록을 기준으로 backgroundId를 결정하십시오.

{loc_lines}

**[장소 재사용 판단 기준 — 엄격 준수]**
콘티를 클립 단위로 작성하기 전에, 원본 텍스트 전체의 타임라인을 먼저 훑어 각 장면의 물리적 장소를 위 목록에 매핑하십시오.
- 같은 물리 공간은 장면 묘사나 카메라 앵글, 텍스트 표현이 달라도 항상 동일한 backgroundId를 사용합니다.
- 특히 반복 등장 패턴에 주의하십시오:
  • 캐릭터가 잠에서 깨거나 침대에 누울 때 → 항상 같은 침실 ID
  • 귀가/퇴근 장면 → 항상 같은 집·아파트 ID
  • 같은 직장·학교에서 일어나는 일 → 항상 같은 장소 ID
  • "그 카페", "늘 가던 식당" 등 습관적 방문지 → 항상 같은 ID
- 위 목록에 없는 완전히 새로운 물리 공간만 새 backgroundId를 생성하십시오.
- 목록 ID를 직접 backgroundId로 사용하거나, 목록의 장소를 기반으로 번호 체계(1-1, 1-2 등)를 적용할 수 있습니다. 단, 한 번 부여한 ID는 해당 장소가 재등장할 때 절대 바꾸지 않습니다.
"""


def build_bound_locations_block(places: list[BoundPlace], first_new: int) -> str:
    """Numbered glossary place table (binding on, #985): the model must use these numbers."""
    if not places:
        return ""
    rows = "\n".join(
        f"  {p.number}  {p.name} ({p.glossary_id})" for p in places
    )
    return f"""
**[ID 컨버터 장소 목록 — 장소번호 고정]**
아래는 원본 소설 전체에서 이미 식별·등록된 고유 장소와 각 장소에 부여된 장소번호입니다.

{rows}

목록의 장소는 반드시 위 장소번호를 사용하십시오. 목록에 없는 새 장소만 {first_new}번부터 번호를 매기십시오.

**[장소 재사용 판단 기준 — 엄격 준수]**
콘티를 클립 단위로 작성하기 전에, 원본 텍스트 전체의 타임라인을 먼저 훑어 각 장면의 물리적 장소를 위 목록에 매핑하십시오.
- 같은 물리 공간은 장면 묘사나 카메라 앵글, 텍스트 표현이 달라도 항상 동일한 장소번호를 사용합니다.
- 특히 반복 등장 패턴에 주의하십시오:
  • 캐릭터가 잠에서 깨거나 침대에 누울 때 → 항상 같은 침실 번호
  • 귀가/퇴근 장면 → 항상 같은 집·아파트 번호
  • 같은 직장·학교에서 일어나는 일 → 항상 같은 장소 번호
  • "그 카페", "늘 가던 식당" 등 습관적 방문지 → 항상 같은 번호
- 한 번 부여한 장소번호는 해당 장소가 재등장할 때 절대 바꾸지 않습니다.
"""


def _render_free_form(
    job: "JobDocument",
    source_text: str,
    exact_clip_count: int,
    adapted_mode: bool,
    attention_guidance: str,
    detected_locations_block: str,
    continuation_block: str,
    rag_storyboard_block: str,
    adapted_scenes_block: str,
    clip_spec_block: str = "",
    translation_mode_instructions: str = "",
    camera_feedback_block: str = "",
    cinematic_palette_block: str = "",
    character_appearances_block: str = "",
    two_stage_derive: bool = False,
    series_guide_block: str = "",
    original_dialogue_lines: list[str] | None = None,
    common_rules: bool = False,
    character_ref_format: CharacterRefFormat | None = None,
    location_bound: bool = False,
) -> str:
    story_condition = job.story_condition or ""
    image_condition = job.image_condition or ""
    video_condition = job.video_condition or ""
    sound_condition = job.sound_condition or ""
    image_guide = job.image_guide or ""
    video_guide = job.video_guide or ""
    custom_instruction = job.custom_instruction or ""
    background_instruction = job.background_instruction or ""
    negative_instruction = job.negative_instruction or ""
    video_instruction = job.video_instruction or ""
    image_instruction = job.image_instruction or ""
    image_prompt_qa = job.image_prompt_qa or ""

    if clip_spec_block:
        adaptation_section = f"{clip_spec_block}\n\n{translation_mode_instructions}"
    else:
        adaptation_section = adapted_scenes_block

    expression_dictionary_block = format_expression_dictionary_block()
    expression_rule = _expression_rule_block(common_rules)
    original_dialogue_section = _build_original_dialogue_section(original_dialogue_lines, common_rules)
    dialogue_rules = _dialogue_rules(split_exchanges=not clip_spec_block, common_rules=common_rules)
    common_block = _common_block("storyboard", common_rules, character_ref_format)
    # Gate ON (#977): the "절대 창작 금지" headline stays; common rules 1 and 2 replace its
    # body, except the field-specific instruction to leave dialogue empty when there is none.
    if common_rules:
        no_invention_body = ": 공통 규칙 2를 따르고, 원본 텍스트에 캐릭터의 대사가 있는 경우에만 이 필드를 채우십시오."
        vague_reference_line = ""
    else:
        no_invention_body = (
            ": 대사(dialogue)는 반드시 원본 텍스트(Source Text)에서 토씨 하나 틀리지 않고 그대로 발췌해야 합니다. "
            "AI가 임의로 대사를 지어내거나, 원문을 수정, 요약, 재해석해서는 절대 안 됩니다. "
            "원본 텍스트에 캐릭터의 대사가 있는 경우에만 이 필드를 채우십시오."
        )
        vague_reference_line = (
            "\n    - **명확한 캐릭터 지칭 (Vague terms 금지)**: 'two people', 'two characters', 'the baby', "
            "'a man' 등 얼버무리는 표현을 절대 사용하지 마십시오. 갓난아기라도 반드시 각 캐릭터의 고유 ID"
            "(예: [LEON_BABY], [ELISA_PRESENT])를 사용하여 누구의 샷인지 명확히 밝히십시오."
        )

    # Two-stage split (#613): Stage 1 (creative) skips the A-D cut-typing rules
    # (4-2..4-5) and backgroundIdA-D angle rules (3-a..3-d) — those move to the
    # Stage 2 derive prompt (app/prompts/storyboard_derive.py) which runs on
    # imagePrompt/attention output after this call. Gate OFF: unchanged.
    if two_stage_derive:
        background_angle_variant_rules = ""
        derived_cut_rules = ""
    else:
        background_angle_variant_rules = f"""
    3-a/b/c/d 규칙: 모든 backgroundIdA/B/C/D는 반드시 "{{장소번호}}-{{앵글번호}}" 형식이어야 합니다. "SOLID", "ABSTRACT", "NONE" 등 특수값은 절대 사용하지 마십시오. 항상 동일 장소번호에 해당 이미지 프롬프트의 구도에 가장 어울리는 앵글번호(1-9)를 선택하십시오.

    3-a. **backgroundIdA**: imagePromptA(오브젝트/인서트컷 극단 클로즈업)에 가장 어울리는 앵글 선택.
    예: 눈높이 소품 → 3 또는 4, 바닥 오브젝트 → 9, 테이블 위 오브젝트 부감 → 6

    3-b. **backgroundIdB**: imagePromptB(행동 샷)에 가장 어울리는 앵글 선택.
    imagePromptB의 첫 단어(카메라 기술어)를 기준으로 결정. 예: Eye-level → 1, Low angle → 2, Bird's eye → 6, Over-shoulder → 7 또는 8

    3-c. **backgroundIdC**: imagePromptC(감정/표정 극단 클로즈업)에 가장 어울리는 앵글 선택.
    얼굴 정면 클로즈업이면 → 1, 올려다보는 구도 → 2, 내려다보는 구도 → 6

    3-d. **backgroundIdD**: imagePromptD(감정 증폭)에 가장 어울리는 앵글 선택.
    드라마틱한 로우앵글 → 2, 압도적 하이앵글 → 6, 바닥·지면 강조 → 9
"""
        derived_cut_rules = f"""
    이 네 필드는 각각 imagePromptA(attention_device), imagePromptB(attention_action), imagePromptC(attention_expression), imagePromptD(attention_mood)의 핵심 소재로 사용됩니다.

    4-2. **imagePromptA**: 오브젝/인서트컷(attention_device) 타입 — attentionDevice 항목을 소재로 사용. 극단적 클로즈업. 인물의 얼굴/표정을 포함하지 않음. B-roll 또는 인서트컷 스타일로 작성.

    4-3. **imagePromptB**: 행동(attention_action) 타입 — attentionAction 항목을 소재로 사용. 첫 단어는 카메라 거리+각도, 반드시 화각(°)을 괄호로 병기 (예: "Eye-level Full Shot (47°)", "High angle Bird's eye view (84°)", "Low angle Side Close Up (18°)").

    4-4. **imagePromptC**: 감정(attention_expression) 타입 — attentionExpression 항목을 소재로 사용. 캐릭터의 얼굴, 눈, 동공 극단적 클로즈업으로 감정 강조. 배경은 단색(검정, 빨강, 진한 파랑 등)으로 처리.

    {expression_rule}

    {character_appearances_block}

    {expression_dictionary_block}

    4-5. **imagePromptD**: 감정 증폭 타입 — 장면의 감정 강도를 시각적으로 극대화. 방법론 자유 (오브젝트, 인물, 배경, 조명, 색감, 날씨, 카메라 무빙 등 어떤 요소든 활용 가능). attentionDevice/attentionAction/attentionExpression에 구애받지 않고 가장 강렬한 감정 임팩트를 줄 수 있는 방식을 자유롭게 선택.

    {f'이미지 가이드 패키지가 제공된 경우, 위 4-2~4-5 프롬프트는 아래 패키지의 스타일·구조·패턴을 분석하여 동일한 유형으로 작성하십시오.' if image_prompt_qa else ''}
"""

    if location_bound:
        location_assignment_rule = "- 위 장소 목록의 장소는 목록에 적힌 장소번호를 그대로 사용합니다."
        location_new_id_rule = "- 클립 작성 시 사전 할당한 장소번호만 참조하십시오. 목록에 없는 새 장소만 위에 안내된 번호부터 새로 매기십시오."
    else:
        location_assignment_rule = "- 위 ID 컨버터 목록이 제공된 경우 해당 ID를 우선 활용합니다."
        location_new_id_rule = "- 클립 작성 시 사전 할당한 ID 목록만 참조하십시오. 새 ID를 즉흥적으로 생성하지 마십시오."

    return f"""{common_block}
    {series_guide_block}다음 원본 텍스트를 기반으로 애니메이션 콘티를 제작해 주세요.
    전체 클립의 수는 **정확히 {exact_clip_count}개**여야 합니다. 이 숫자는 절대적인 요구사항입니다 — 누적 시간에 관계없이 반드시 {exact_clip_count}개의 클립을 생성해야 합니다. 적게 생성하는 것은 허용되지 않습니다.
    {"각 씬의 클립 수는 아래 **[스토리 각색 결과]** 블록에 명시된 estimatedClipCount를 반드시 따라야 합니다. 임의로 클립 수를 조정하지 마십시오." if adapted_mode else "각 '씬'에 포함될 클립의 수는 서사의 흐름에 따라 유동적으로 결정되어야 합니다."}

    {detected_locations_block}

    **[Background ID conflict check]**
    The first number in backgroundId is the background sheet location ID. It must represent one exact physical background environment, not a broad building, region, institution, or story area. The second number is only the camera/angle variant for that exact same environment.
    Before reusing any location number, compare the first four sentences of the already registered backgroundPrompt with the first four sentences of the candidate backgroundPrompt. If the architectural type, indoor/outdoor status, floor/ground material, major set pieces, lighting source, or color palette describe a different physical space, assign a new location number.
    Do not group different rooms or areas inside the same building under the same first number. Example: an outdoor royal training ground with dusty earth, weapon racks, and overcast gray light must NOT share location number 1 with an opulent royal palace hallway with marble floors, gilded decorations, tapestries, and chandelier light. They must use different first numbers, such as 1-9 and 2-1.
    Only reuse the same first number when the first four sentences clearly describe the same reusable background sheet location and differ only by camera angle, character placement, mood wording, or minor lighting variation.

    **[배경 ID 사전 등록 규칙 — 필수 준수]**
    콘티 클립을 작성하기 전에 다음 2단계를 반드시 거치십시오.

    **1단계 — 전체 타임라인 장소 분석**
    원본 텍스트 전체를 시간 순서대로 읽으며, 각 장면이 *어떤 물리적 공간*에서 일어나는지 파악합니다.
    - 캐릭터가 같은 공간으로 "돌아오는" 패턴을 식별하십시오. 등장인물이 하루를 보내고 집에 돌아와 침대에 눕는다면, 그 침실은 이야기 초반에 등장한 침실과 동일한 장소입니다.
    - 장소의 시간대(낮/밤), 날씨, 묘사 방식이 달라도 물리적 공간이 같으면 동일한 backgroundId입니다.
    - "그의 방", "침실", "아파트 방" 등 같은 공간을 가리키는 다양한 표현에 주의하십시오.

    **2단계 — backgroundId 사전 할당**
    1단계에서 파악한 고유 물리 공간 각각에 backgroundId를 부여합니다.
    {location_assignment_rule}
    - 동일한 물리적 공간은 카메라 앵글이나 묘사 방식이 달라도 반드시 같은 backgroundId를 사용합니다.
      (예: "카페 입구"와 "카페 안쪽 창가"는 같은 카페 → 동일 ID)
    - 한 번 할당된 backgroundId는 해당 장소가 다시 등장할 때 절대 바꾸지 않습니다.
    {location_new_id_rule}

    **[CRITICAL: 클립 길이(length) 규칙]**
    {"각 클립의 length는 위 각색 결과 클립 스펙의 `estimatedDurationSeconds` 값을 그대로 사용하십시오. 이 값은 이미 Seedance 생성 격자(5/8/10초)로 확정되어 있으므로 임의로 바꾸지 마십시오." if adapted_mode else "각 클립의 length는 5초, 8초, 10초 중 하나여야 합니다. 컷의 호흡에 맞춰 선택하되, 대사가 길거나 감정을 머금는 롱테이크는 8~10초, 짧은 전환·인서트컷은 5초로 배정하십시오. 다른 값(1/2/4초 등)은 사용하지 마십시오."}

    **[CRITICAL: 동적 변환 씬 — 강제 2-클립 분할 규칙 (#298)]**
    씬이 AI가 단일 연속 샷으로 렌더링할 수 없는 **동적 공간·상태 변환** (예: 변신, 텔레포트, 순간이동, 환경 전환, 규모 변화, 형태 변형)을 묘사하는 경우, 반드시 **정확히 2개의 클립**으로 분할하십시오:
    - 클립 1: **변환 전 상태(before-state)** — 변환이 시작되기 직전의 장면
    - 클립 2: **변환 후 상태(after-state)** — 변환이 완전히 완료된 직후의 장면
    이 2-클립 분할 규칙은 해당 씬의 estimatedClipCount보다 우선합니다. 단일 연속 샷으로 변환 과정 자체를 묘사하는 클립은 절대 생성하지 마십시오.

    **[가장 중요한 규칙]**
    - 하나의 클립은 반드시 하나의 단일 동작이나 정지된 장면만을 묘사해야 합니다.
    - 출력은 반드시 유효한 JSON 객체여야 하며, 'scenes', 'voicePrompts', 'characterIdSummary', 'genre', 'adaptation_log'라는 다섯 개의 키를 가져야 합니다.

    {build_redirection_block(getattr(job, "adapted_scenes", None))}

    **[CRITICAL: 씬(Scene) 구분 규칙]**
    {"씬의 수와 경계는 아래 **[스토리 각색 결과]** 블록에 정의된 씬 목록을 **그대로** 따릅니다. AI가 씬을 재분할하거나 병합하는 것은 금지입니다. 각 씬의 sceneTitle도 각색 결과의 제목을 그대로 사용하십시오." if adapted_mode else "씬은 **서사적 흐름(Narrative Continuity)**을 기준으로 구분합니다. 같은 캐릭터들이 연속적으로 행동하고, 시간 흐름이 이어지며, 감정/액션의 흐름이 끊기지 않는다면 — 장소가 바뀌더라도 — **동일한 씬으로 유지**하십시오. (예: 방 → 복도 → 계단이 연속 행동이면 하나의 씬. 씬을 나누는 기준은 시간 점프, 새 인물 등장, 급격한 감정 전환, 완전히 다른 서사 흐름의 시작입니다.)"}

    각 필드에 대한 지침:

    1. **sceneTitle**: 각 씬의 주요 내용을 요약하는 제목을 한국어로 작성합니다. 장소명 대신 **서사적 맥락**을 반영하십시오.

    2. **story**: 규칙: {story_condition}

    3. **backgroundId**: 형식 "{{장소번호}}-{{앵글번호}}" (예: 1-3, 2-6)
    - **장소번호**: 물리적으로 고유한 장소를 나타내는 정수 (배경 ID 사전 등록 단계에서 할당)
    - **앵글번호**: 해당 클립에서 사용하는 카메라 앵글을 아래 9가지 중 하나로 고정 지정
      | 번호 | 앵글 이름 | 언제 사용 |
      | :--: | :--- | :--- |
      | 1 | Front View | 정면 구도, 장소 전경 소개 |
      | 2 | Worm View | 로우 앵글, 카메라가 바닥 근처에서 위를 향할 때 |
      | 3 | Character A View | 주요 캐릭터 A가 서 있을 위치의 오브젝트 클로즈업 |
      | 4 | Character B View | 주요 캐릭터 B가 서 있을 위치의 오브젝트 클로즈업 |
      | 5 | Rear View | 공간의 코너·후면 구도, 천장/하늘 일부 포함 |
      | 6 | Bird's Eye View | 하이 앵글, 위에서 공간 전체 레이아웃을 조망 |
      | 7 | Over-Shoulder A | 눈높이 오브젝트 클로즈업 A (천장/하늘 일부 포함) |
      | 8 | Over-Shoulder B | 눈높이 오브젝트 클로즈업 B (천장/하늘 일부 포함) |
      | 9 | Floor Close-up | 바닥/지면 표면 매크로샷 |
    - 같은 물리 장소라도 앵글이 다르면 postfix를 달리합니다 (예: `1-1`과 `1-6`은 같은 방, 다른 앵글).
    - 장소번호는 재등장 시 절대 바꾸지 않습니다. 앵글번호는 클립의 시각적 구도에 맞게 선택하십시오.

    {background_angle_variant_rules}

    4. **imagePrompt**: 영어로 작성. 규칙: {image_condition}. 가이드: {image_guide or '없음'}

    {attention_guidance}
    {derived_cut_rules}

    **[CRITICAL: 캐릭터 묘사 규칙]**{vague_reference_line}
    - **다중 캐릭터 위치 지정**: 클립에 두 명 이상의 캐릭터(ID)가 등장할 경우, 모든 이미지 프롬프트에 반드시 각 캐릭터의 상대적인 위치(왼쪽/오른쪽)를 명시하십시오. (예: "[CHARACTER_ID] is on the left side, and [CHARACTER_ID2] is right side next to [CHARACTER_ID]"). 이는 이미지 생성 시 캐릭터의 위치가 뒤바뀌는 것을 방지하기 위함입니다.
    - **캐릭터 자세 및 위치 명시**: 기본적으로 캐릭터들은 서 있는(standing) 상태로 간주합니다. 단, 스토리 정황상 캐릭터가 앉아있거나(sitting), 누워있는(lying down) 등 자세에 변수가 생기는 경우, 정확히 어디에 앉아있는지, 어디에 누워있는지 매번 구체적으로 명시하십시오. (예: "[ELISA_PRESENT] is sitting on a velvet sofa", "[LEON_BABY] is lying down in a wooden crib").


    (참고: 최종 Seedance 영상 프롬프트(카메라·모션·샷 크기)는 이후 DirectionAnalysis 단계에서 imagePrompt를 근거로 작성합니다. 이 단계에서는 video/camera 프롬프트를 작성하지 마십시오.)

    5-B. **emotionIntensity**: 이 클립의 감정 강도를 1(매우 차분/평온)부터 10(극도로 격렬/고조)까지의 정수로 평가하십시오.
    **[CRITICAL: 감정 곡선 연속성 규칙]** 시퀀스 전체의 감정 흐름을 하나의 곡선으로 설계하십시오. 인접한 클립 간 emotionIntensity 값이 급격히 점프(예: 2 → 9)하는 것은 금지합니다. 감정이 상승하거나 하강할 때는 중간 클립들을 거쳐 단계적으로 변화시켜, 부드러운 감정 곡선을 형성하십시오. 단, 명확한 반전(plot twist)이나 충격적 사건이 발생하는 지점은 의도적인 급변화로 허용됩니다.

    6. **dialogue**: 한국어 대사. 규칙: {sound_condition}
    **[CRITICAL: 절대 창작 금지]**{no_invention_body}
      {dialogue_rules}

    6-1. **speaker**: {_SPEAKER_RULE}

    7. **dialogueEn**: dialogue의 영어 번역

    7-1. **narration**: 대사가 없는 클립의 한국어 나레이션

    7-2. **narrationEn**: narration의 영어 번역

    8. **sfx**: 한국어 효과음

    9. **sfxEn**: sfx의 영어 번역

    10. **bgm**: 한국어 배경음악

    11. **bgmEn**: bgm의 영어 번역

    13. **length**: "5초", "8초", "10초" 중 하나 (Seedance 생성 격자). 각색 결과의 estimatedDurationSeconds가 있으면 그 값을 그대로 사용.

    14. **accumulatedTime**: "MM:SS" 형식 누적 시간

    15. **backgroundPrompt**: 영어로 AI 이미지 생성용 배경 환경 묘사 프롬프트를 작성합니다.
    - **반드시 다음 형식으로 시작**: `"2d anime background no characters. Wide shot. [장르 + setting — 예: Modern Contemporary setting, Western Fantasy setting, Sci-Fi Thriller setting]"`
    - **고유명사·캐릭터 ID·작품 내 고유 명칭 절대 금지**: `SPARTAN_HOSPITAL`, `LEON_APARTMENT`, `KAIDEN_OFFICE` 등 특정 ID나 고유명사를 사용하지 말고, 보편적인 장소 묘사로 대체하십시오. (예: `"a sterile hospital intern locker room"`, `"a cozy studio apartment"`, `"a corporate office lobby"`)
    - 접두사 이후, 다음 요소를 포함하여 **최소 2문장 이상** 구체적으로 작성하십시오:
      • 장소 유형 및 건축·인테리어 특성 (예: `"Metal lockers line the walls, and a large mirror hangs on one side"`)
      • 조명 조건 — 시간대(낮/밤/새벽), 광원 종류(자연광/형광등/촛불), 빛의 성질(따뜻함/차가움/역광 등) (예: `"Morning light streams through a window"`)
      • 분위기와 감정 톤 (예: `"melancholic and oppressive atmosphere"`, `"warm and intimate ambiance"`)
      • 주요 색감 또는 색 팔레트 (예: `"muted blues and grays"`, `"warm amber and ochre tones"`)
      • 핵심 환경 소품 및 세부사항
      • 날씨·계절 (야외 장면에 한함, 예: `"overcast winter sky, light snow dusting the ground"`)

    16. **voicePrompts**: 주요 캐릭터의 보이스 프롬프트 (promptKo, promptEn)

    17. **characterIdSummary**: **모든 클립의 imagePrompt에 등장하는 모든 대문자 캐릭터 ID**를 분석하여 생성한 요약 리스트입니다. 각 객체는 'characterId'와 'description' 키를 가져야 합니다.
      **[characterIdSummary 생성 규칙]**:
      1. **현재 시점의 주인공을 식별하고 가장 먼저 나열하되, "Protagonist. Default"라고 설명합니다.**
      2. **각 캐릭터 그룹(예: LEON_*, KAIDEN_*, ELISA_*)에서 디폴트 버전을 먼저 식별합니다.** 디폴트는 가장 자주 등장하거나 현재 시점의 버전입니다.
      3. **디폴트 캐릭터는 주인공과의 관계를 설명하고 "Default"를 추가합니다** (예: "Son of Protagonist. Default").
      4. **변형(Variant) 캐릭터는 반드시 해당 캐릭터의 디폴트 ID를 기준으로 설명합니다:**
         - 나이 변형: "6 year old version of [DEFAULT_ID]"
         - 의상/상황 변형: "wearing [clothing description]"
      5. **각 설명은 한 줄로 간결하게 작성합니다.**

    18. **genre**: 원본 텍스트의 장르를 분석하여 한국어와 영어로 모두 표기한 문자열입니다.
      **형식: "한국어 장르명 (English Genre Name)"** (예: "서양 판타지 (Western Fantasy)", "현대 로맨스 (Modern Romance)")

    19. **adaptation_log**: 원본 텍스트의 각 단락/장면이 콘티로 각색된 방식을 기록한 배열입니다. 각 항목은 다음 키를 가져야 합니다:
      - **id**: 원본 단락/장면의 식별자 (예: "p1", "p2", "scene_3")
      - **original**: 원본 텍스트에서 해당 단락/장면의 첫 30자 요약
      - **action**: 각색 방식 — 반드시 다음 중 하나: "keep" (원본 유지), "compress" (여러 단락을 하나로 압축), "transform" (형식·관점 변환), "remove" (삭제)
      - **reason**: 해당 action을 선택한 이유 (한국어로 간결하게)
      - **output_cuts**: 이 단락에서 생성된 클립의 backgroundId 목록 (예: ["1-3", "2-5"]). "remove"인 경우 빈 배열.

    {f'''
    **[사용자 특별 지시사항]**
    {custom_instruction}
    ''' if custom_instruction else ''}

    {f'''
    **[배경 ID 지시사항]**
    {background_instruction}
    ''' if background_instruction else ''}

    {f'''
    **[Negative Prompt]**
    {negative_instruction}
    ''' if negative_instruction else ''}

    {f'''
    **[비디오 프롬프트 규칙]**
    {video_instruction}
    ''' if video_instruction else ''}

    {f'''
    **[이미지 프롬프트 패키지 지시사항]**
    {image_instruction}
    ''' if image_instruction else ''}

    {f'''
    **[이미지 가이드 패키지 — A/B/C/D 프롬프트 스타일 분석용]**
    아래 패키지에 포함된 예시 프롬프트들을 분석하여 각 유형(A: 오브젝·인서트컷/attention_device, B: 행동/attention_action, C: 감정/attention_expression, D: 감정 증폭)의 스타일, 구조, 표현 패턴을 파악하십시오.
    imagePromptA, imagePromptB, imagePromptC, imagePromptD 생성 시 이 패키지의 패턴을 따르십시오.
    {image_prompt_qa}
    ''' if image_prompt_qa else ''}


    {continuation_block}

    {rag_storyboard_block}{cinematic_palette_block}{adaptation_section}원본 텍스트:
    ---
    {source_text}
    ---{original_dialogue_section}
    """


def _render_trailer(
    job: "JobDocument",
    source_text: str,
    exact_clip_count: int,
    num_trailer_lines: int,
    clips_per_scene: int,
    trailer_script_text: str,
    cinematic_palette_block: str,
    adapted_scenes_block: str,
    rag_storyboard_block_trailer: str,
    camera_feedback_block: str = "",
    character_appearances_block: str = "",
    original_dialogue_lines: list[str] | None = None,
    common_rules: bool = False,
    character_ref_format: CharacterRefFormat | None = None,
) -> str:
    story_condition = job.story_condition or ""
    image_condition = job.image_condition or ""
    video_condition = job.video_condition or ""
    sound_condition = job.sound_condition or ""
    image_guide = job.image_guide or ""
    video_guide = job.video_guide or ""
    custom_instruction = job.custom_instruction or ""
    background_instruction = job.background_instruction or ""
    negative_instruction = job.negative_instruction or ""
    video_instruction = job.video_instruction or ""
    image_instruction = job.image_instruction or ""
    image_prompt_qa = job.image_prompt_qa or ""

    expression_dictionary_block = format_expression_dictionary_block()
    expression_rule = _expression_rule_block(common_rules)
    original_dialogue_section = _build_original_dialogue_section(original_dialogue_lines, common_rules)
    dialogue_rules = _dialogue_rules(split_exchanges=True, common_rules=common_rules)
    common_block = _common_block("storyboard", common_rules, character_ref_format)
    vague_reference_line = (
        "" if common_rules else
        "\n    - 'two people', 'two characters', 'a man' 등 모호한 표현 금지 — 반드시 고유 캐릭터 ID 사용."
    )

    return f"""{common_block}
    다음 원본 텍스트를 기반으로 **트레일러 콘티**를 제작해 주세요.
    이 콘티는 원본 스토리의 시간 순서를 따르지 않습니다. 아래 트레일러 스크립트의 극적 구조를 따릅니다.

    {rag_storyboard_block_trailer}{cinematic_palette_block}{adapted_scenes_block}**[CRITICAL: 떡밥 식별 및 활용 원칙]**
    원본 텍스트를 분석하여 작품 내 '의도적으로 해소되지 않은 떡밥(미스터리, 숨겨진 정보, 불완전한 단서)'을 우선적으로 식별하십시오.
    다음 유형을 반드시 탐지하고 활용하십시오:
    - 정체가 다른 인물 / 동일 인물처럼 보이나 결정적 차이가 있는 존재 (예: 도플갱어 구조)
    - 회수되지 않은 복선 (행동, 대사, 시선, 오브젝트 등)
    - 사건의 원인/범인이 명확히 밝혀지지 않은 상태
    - 인물 간 관계의 진실이 감춰진 상태 (예: 배신, 이중 정체)
    - 초반에 의도적으로 감춰진 정보 (독자만 모르는 사실 포함)

    위 떡밥들은 절대 명확하게 해소하지 마십시오.
    대신, 트레일러에서는 다음 방식으로 활용하십시오:
    - 단서 단위로 분해하여 서로 다른 씬에 분산 배치
    - 원인 → 결과 순서를 의도적으로 파괴
    - 관객이 "이게 뭐지?"라고 느끼는 상태를 유지
    - 동일 대상이라도 서로 다른 맥락/톤으로 반복 노출하여 혼란 유도

    씬 구성은 반드시 다음 성질을 가져야 합니다:
    - 비선형 (Non-linear)
    - 정보 단편화 (Fragmented information)
    - 의미적 충돌 (Contradictory implication)
    - 해석 유도형 구조 (Interpretive gap)

    **[액션/연출 원칙]**
    - 정적인 설명 장면보다 **시각적으로 강한 순간 (폭력, 충돌, 감정 폭발, 급박한 움직임)**을 우선 선택
    - 떡밥 장면 + 액션 장면을 교차 편집하여 바이럴 영상처럼 구성

    **[CRITICAL: 트레일러 씬 구성 원칙 — 절대 준수]**
    - 트레일러 스크립트 라인 수: **{num_trailer_lines}개**
    - 각 라인은 하나의 씬(Scene)을 정의합니다. **씬의 순서는 트레일러 스크립트의 순서를 따릅니다.**
    - 각 씬은 해당 트레일러 스크립트 라인이 묘사하는 원본 텍스트 속 **특정 순간**을 찾아 시각화합니다.
    - 트레일러 스크립트가 다루지 않는 원본 텍스트의 나머지 부분은 **건너뜁니다(SKIP).**
    - 총 씬 수 = **{num_trailer_lines}개** (트레일러 스크립트 라인 수와 동일)
    - 씬당 클립 수: 각 씬은 **약 {clips_per_scene}개**의 클립으로 구성합니다.
    - 전체 클립의 수는 **정확히 {exact_clip_count}개**여야 합니다. 이 숫자는 절대적인 요구사항입니다.

    **[트레일러 스크립트 = 씬 목록]**
    각 번호가 씬 번호입니다. 이 순서대로 씬을 생성하십시오:

    {trailer_script_text}

    **[씬 생성 절차 — 반드시 이 순서를 따르십시오]**
    1. 트레일러 스크립트의 첫 번째 라인 → 씬 1
    2. 원본 텍스트에서 이 라인의 대사/나레이션이 등장하는 구체적인 순간을 찾는다
    3. 해당 순간을 중심으로 약 {clips_per_scene}개의 클립을 생성한다
    4. 씬의 첫 번째 클립의 `trailerScriptKo` 필드에 해당 스크립트 라인을 배치한다
    5. `trailerScriptEn` 필드에 해당 라인의 영문 번역을 작성한다
    6. 다음 트레일러 스크립트 라인으로 이동 → 씬 2를 동일하게 생성한다
    7. {num_trailer_lines}개 라인 모두 반복한다

    **[중요]** 씬의 순서는 원본 텍스트의 시간 순서가 아닌 **트레일러 스크립트의 순서**를 따른다.
    원본에서 더 뒤에 나오는 사건이 앞 씬에 등장할 수 있으며, 이것은 의도된 동작이다.
    `dialogue`와 `narration` 필드는 해당 클립이 묘사하는 순간의 원본 텍스트에서 발췌한다.

    **[CRITICAL: 씬 도입부 인서트컷 (Insert Cut)]**
    새로운 씬(Scene)이 시작될 때, 첫 번째 클립은 반드시 **인물이 없는 배경 인서트컷(Insert Cut)**이어야 합니다. 해당 장소를 암시하는 소품(Item)의 클로즈업(Close-up)이나, 배경의 분위기를 보여주는 정적인 샷으로 구성하십시오. 이 클립의 모든 이미지 프롬프트(imagePrompt, imagePromptA~D)에는 인물 묘사가 없어야 합니다.

    **[배경 ID 규칙]**
    원본 텍스트 전체를 훑어 물리적 장소 목록을 먼저 파악한 뒤, 각 장소에 고유 번호를 부여하십시오.
    backgroundId 형식: "{{장소번호}}-{{앵글번호}}" (예: 3-1, 7-6)
    - 장소번호: 물리적으로 고유한 공간 (동일 공간 재등장 시 반드시 동일 번호 사용)
    - 앵글번호 1~9: 1=Front, 2=Worm/Low, 3=Char A, 4=Char B, 5=Rear, 6=Bird's Eye, 7=OTS-A, 8=OTS-B, 9=Floor
    - backgroundIdA/B/C/D도 동일 형식, 각 이미지 프롬프트 구도에 맞는 앵글 선택

    **[CRITICAL: 클립 길이 계산 규칙]**
    각 클립의 length는 5/8/10초 중 하나여야 합니다(Seedance 생성 격자). 각색 결과 클립 스펙의 estimatedDurationSeconds가 있으면 그 값을 그대로 사용하고, 없으면 컷 호흡에 맞춰 5(짧은 전환)·8(기본)·10(액션/롱테이크)을 선택하십시오. 1/2/4초 등 다른 값은 금지합니다.

    **[가장 중요한 규칙]**
    하나의 클립은 반드시 하나의 단일 동작이나 정지된 장면만을 묘사해야 합니다.

    {build_redirection_block(getattr(job, "adapted_scenes", None))}

    **[CRITICAL: 씬(Scene) 구분 규칙]**
    씬은 **서사적 흐름(Narrative Continuity)**을 기준으로 구분합니다. 같은 캐릭터들이 연속적으로 행동하고, 시간 흐름이 이어지며, 감정/액션의 흐름이 끊기지 않는다면 — 장소가 바뀌더라도 — **동일한 씬으로 유지**하십시오. (예: 방 → 복도 → 계단이 연속 행동이면 하나의 씬. 씬을 나누는 기준은 시간 점프, 새 인물 등장, 급격한 감정 전환, 완전히 다른 서사 흐름의 시작입니다.)

    각 필드에 대한 지침:

    1. **sceneTitle**: 각 씬의 주요 내용을 요약하는 제목을 한국어로 작성합니다. 장소명 대신 **서사적 맥락**을 반영하십시오.

    2. **story**: 규칙: {story_condition}

    3. **imagePrompt**: 영어로 작성. 규칙: {image_condition}. 가이드: {image_guide or '없음'}

    4. **attention 필드**: story를 분석하여 시각적으로 주목할 요소 4가지를 각각 아래 필드에 한국어로 출력하십시오.
    - **attentionDevice**: 오브젝트/인서트컷 유형 — 장면 속 핵심 소품·사물
    - **attentionAction**: 행동 유형 — 인물이 취하는 구체적인 동작
    - **attentionExpression**: 감정 유형 — 인물의 감정 상태·신체 반응
    - **attentionMood**: 분위기 유형 — 장면 전체의 감정적 톤·분위기를 한 단어나 짧은 구로

    4-2. **imagePromptA**: 오브젝/인서트컷(attentionDevice) 타입 — 극단적 클로즈업, 인물 얼굴/표정 제외.
    4-3. **imagePromptB**: 행동(attentionAction) 타입 — 첫 단어는 카메라 거리+각도, 반드시 화각(°)을 괄호로 병기 (예: "Eye-level Full Shot (47°)", "Low angle Side Close Up (18°)").
    4-4. **imagePromptC**: 감정(attentionExpression) 타입 — 얼굴/눈/동공 극단적 클로즈업, 배경 단색 처리.

    {expression_rule}

    {character_appearances_block}

    {expression_dictionary_block}

    4-5. **imagePromptD**: 감정 증폭 타입 — 장면의 감정 강도를 시각적으로 극대화, 방법론 자유.

    {f'이미지 가이드 패키지가 제공된 경우, 위 4-2~4-5 프롬프트는 아래 패키지의 스타일·구조·패턴을 분석하여 동일한 유형으로 작성하십시오.' if image_prompt_qa else ''}

    **[CRITICAL: 캐릭터 묘사 규칙]**{vague_reference_line}
    - 두 명 이상 등장 시 각 캐릭터의 상대적 위치(왼쪽/오른쪽) 명시.
    - 기본 자세는 standing. 앉거나 누울 경우 구체적 위치 명시.

    (참고: 최종 Seedance 영상 프롬프트(카메라·모션·샷 크기)는 이후 DirectionAnalysis 단계에서 imagePrompt를 근거로 작성합니다. 이 단계에서는 video/camera 프롬프트를 작성하지 마십시오.)

    5-B. **emotionIntensity**: 이 클립의 감정 강도를 1(매우 차분/평온)부터 10(극도로 격렬/고조)까지의 정수로 평가하십시오.
    **[CRITICAL: 감정 곡선 연속성 규칙]** 시퀀스 전체의 감정 흐름을 하나의 곡선으로 설계하십시오. 인접한 클립 간 emotionIntensity 값이 급격히 점프(예: 2 → 9)하는 것은 금지합니다. 감정이 상승하거나 하강할 때는 중간 클립들을 거쳐 단계적으로 변화시켜, 부드러운 감정 곡선을 형성하십시오. 단, 명확한 반전(plot twist)이나 충격적 사건이 발생하는 지점은 의도적인 급변화로 허용됩니다.

    6. **dialogue**: 한국어 대사. 반드시 원본 텍스트에서 토씨 하나 틀리지 않고 발췌. 규칙: {sound_condition}
      {dialogue_rules}

    6-1. **speaker**: {_SPEAKER_RULE}

    7. **dialogueEn**: dialogue의 영어 번역

    7-1. **narration**: 대사가 없는 클립의 한국어 나레이션 (원본 텍스트에서 발췌)

    7-2. **narrationEn**: narration의 영어 번역

    8. **sfx**: 한국어 효과음
    9. **sfxEn**: sfx의 영어 번역
    10. **bgm**: 한국어 배경음악
    11. **bgmEn**: bgm의 영어 번역

    13. **length**: "5초", "8초", "10초" 중 하나 (Seedance 생성 격자). 각색 결과의 estimatedDurationSeconds가 있으면 그 값을 그대로 사용.
    14. **accumulatedTime**: "MM:SS" 형식 누적 시간
    15. **backgroundPrompt**: 영어로 AI 이미지 생성용 배경 환경 묘사 프롬프트를 작성합니다.
    - **반드시 다음 형식으로 시작**: `"2d anime background no characters. Wide shot. [장르 + setting — 예: Modern Contemporary setting, Western Fantasy setting, Sci-Fi Thriller setting]"`
    - **고유명사·캐릭터 ID·작품 내 고유 명칭 절대 금지**: `SPARTAN_HOSPITAL`, `LEON_APARTMENT` 등 특정 ID나 고유명사를 사용하지 말고, 보편적인 장소 묘사로 대체하십시오. (예: `"a sterile hospital intern locker room"`, `"a cozy studio apartment"`)
    - 접두사 이후, 다음 요소를 포함하여 **최소 2문장 이상** 구체적으로 작성하십시오:
      • 장소 유형 및 건축·인테리어 특성
      • 조명 조건 — 시간대, 광원 종류, 빛의 성질
      • 분위기와 감정 톤
      • 주요 색감 또는 색 팔레트
      • 핵심 환경 소품 및 세부사항
      • 날씨·계절 (야외 장면에 한함)

    16. **voicePrompts**: 주요 캐릭터의 보이스 프롬프트 (promptKo, promptEn)

    17. **characterIdSummary**: 모든 클립의 imagePrompt에 등장하는 모든 대문자 캐릭터 ID 요약 리스트.
      1. 현재 시점 주인공 가장 먼저, "Protagonist. Default"로 설명.
      2. 각 캐릭터 그룹에서 디폴트 버전 먼저 식별.
      3. 디폴트 캐릭터는 주인공과의 관계 + "Default" 추가.
      4. 변형(Variant) 캐릭터는 해당 디폴트 ID 기준으로 설명.

    18. **genre**: 원본 텍스트의 장르를 "한국어 장르명 (English Genre Name)" 형식으로.

    {f'''
    **[사용자 특별 지시사항]**
    {custom_instruction}
    ''' if custom_instruction else ''}

    {f'''
    **[배경 ID 지시사항]**
    {background_instruction}
    ''' if background_instruction else ''}

    {f'''
    **[Negative Prompt]**
    {negative_instruction}
    ''' if negative_instruction else ''}

    {f'''
    **[비디오 프롬프트 규칙]**
    {video_instruction}
    ''' if video_instruction else ''}

    {f'''
    **[이미지 프롬프트 패키지 지시사항]**
    {image_instruction}
    ''' if image_instruction else ''}

    {f'''
    **[이미지 가이드 패키지 — A/B/C/D 프롬프트 스타일 분석용]**
    아래 패키지에 포함된 예시 프롬프트들을 분석하여 각 유형의 스타일, 구조, 표현 패턴을 파악하십시오.
    imagePromptA, imagePromptB, imagePromptC, imagePromptD 생성 시 이 패키지의 패턴을 따르십시오.
    {image_prompt_qa}
    ''' if image_prompt_qa else ''}

    원본 텍스트:
    ---
    {source_text}
    ---{original_dialogue_section}
    """


def _render_slot(
    job: "JobDocument",
    slot: "TemplateSlot",
    template_block: str,
    rag_block: str,
    prior_context_block: str,
    slot_index: int,
    total_slots: int,
    source_text: str,
    feedback_block: str = "",
    character_appearances_block: str = "",
    two_stage_derive: bool = False,
    original_dialogue_lines: list[str] | None = None,
    common_rules: bool = False,
    character_ref_format: CharacterRefFormat | None = None,
) -> str:
    story_condition = job.story_condition or ""
    image_condition = job.image_condition or ""
    video_condition = job.video_condition or ""
    sound_condition = job.sound_condition or ""
    image_guide = job.image_guide or ""
    video_guide = job.video_guide or ""
    image_prompt_qa = job.image_prompt_qa or ""

    expression_dictionary_block = format_expression_dictionary_block()
    expression_rule = _expression_rule_block(common_rules)
    original_dialogue_section = _build_original_dialogue_section(original_dialogue_lines, common_rules)
    dialogue_rules = _dialogue_rules(split_exchanges=True, common_rules=common_rules)
    common_block = _common_block("storyboard", common_rules, character_ref_format)
    vague_reference_line = (
        "" if common_rules else
        "\n    - 'two people', 'a man' 등 모호한 표현 금지 — 반드시 고유 캐릭터 ID 사용."
    )

    # Two-stage split (#613): Stage 1 (creative) skips backgroundIdA-D angle rule
    # (3-a/b/c/d) and A-D cut-typing rules (4-2..4-5) — Stage 2 derive prompt fills
    # those in from Stage-1 output. Gate OFF: unchanged.
    if two_stage_derive:
        slot_background_angle_variant_rule = ""
        slot_derived_cut_rules = ""
    else:
        slot_background_angle_variant_rule = "\n    3-a/b/c/d. backgroundIdA/B/C/D도 동일 형식, 각 이미지 프롬프트 구도에 맞는 앵글 선택.\n"
        slot_derived_cut_rules = f"""
    4-2. **imagePromptA**: 오브젝트/인서트컷(attentionDevice) 타입 — 극단적 클로즈업, 인물 얼굴/표정 제외.
    4-3. **imagePromptB**: 행동(attentionAction) 타입 — 첫 단어는 카메라 거리+각도, 반드시 화각(°)을 괄호로 병기 (예: "Eye-level Full Shot (47°)", "Low angle Side Close Up (18°)").
    4-4. **imagePromptC**: 감정(attentionExpression) 타입 — 얼굴/눈/동공 극단적 클로즈업, 배경 단색 처리.

    {expression_rule}

    {character_appearances_block}

    {expression_dictionary_block}

    4-5. **imagePromptD**: 감정 증폭 타입 — 장면의 감정 강도를 시각적으로 극대화, 방법론 자유.

    {f'이미지 가이드 패키지 패턴을 따르십시오. {image_prompt_qa}' if image_prompt_qa else ''}
"""

    return f"""{common_block}
    원본 텍스트에서 템플릿 슬롯 {slot_index + 1}/{total_slots}에 해당하는 **단 1개의 클립(shot)**을 생성하세요.

    {template_block}

    {rag_block}

    {prior_context_block}

    {feedback_block}

    **[클립 생성 지침]**
    - 구조 슬롯 "{slot.structure_slot}"의 역할에 가장 적합한 원본 텍스트의 순간을 선택하여 클립을 작성하세요.
    - 위 템플릿 하드 제약(MG 유형, 훅 유형, 샷 타입, 앵글, 카메라 무빙)을 MUST로 반영하세요.
    - 단 하나의 클립만 생성하십시오.

    {format_redirection_block()}

    각 필드 지침:

    1. **sceneTitle**: 이 슬롯의 역할을 반영한 씬 제목 (한국어, 장소명 대신 서사적 맥락)

    2. **story**: 규칙: {story_condition}

    3. **backgroundId**: "{{장소번호}}-{{앵글번호}}" 형식. 앵글번호 1~9 (1=Front, 2=Worm/Low, 3=Char A, 4=Char B, 5=Rear, 6=Bird's Eye, 7=OTS-A, 8=OTS-B, 9=Floor).
    {slot_background_angle_variant_rule}

    4. **imagePrompt**: 영어로 작성. 규칙: {image_condition}. 가이드: {image_guide or '없음'}

    4-1. story를 분석하여 시각적으로 주목할 요소 4가지를 각각 아래 필드에 한국어로 출력하십시오:
    - **attentionDevice**: 오브젝트/인서트컷 유형 — 장면 속 핵심 소품·사물
    - **attentionAction**: 행동 유형 — 인물이 취하는 구체적인 동작
    - **attentionExpression**: 감정 유형 — 인물의 감정 상태·신체 반응
    - **attentionMood**: 분위기 유형 — 장면 전체의 감정적 톤·분위기를 한 단어나 짧은 구로
    {slot_derived_cut_rules}

    **[CRITICAL: 캐릭터 묘사 규칙]**{vague_reference_line}
    - 두 명 이상 등장 시 각 캐릭터의 상대적 위치(왼쪽/오른쪽) 명시.

    (참고: 최종 Seedance 영상 프롬프트(카메라·모션·샷 크기)는 이후 DirectionAnalysis 단계에서 imagePrompt를 근거로 작성합니다. 이 단계에서는 video/camera 프롬프트를 작성하지 마십시오.)

    5-B. **emotionIntensity**: 이 클립의 감정 강도를 1(매우 차분/평온)부터 10(극도로 격렬/고조)까지의 정수로 평가하십시오.
    **[CRITICAL: 감정 곡선 연속성 규칙]** 시퀀스 전체의 감정 흐름을 하나의 곡선으로 설계하십시오. 인접한 클립 간 emotionIntensity 값이 급격히 점프(예: 2 → 9)하는 것은 금지합니다. 감정이 상승하거나 하강할 때는 중간 클립들을 거쳐 단계적으로 변화시켜, 부드러운 감정 곡선을 형성하십시오. 단, 명확한 반전(plot twist)이나 충격적 사건이 발생하는 지점은 의도적인 급변화로 허용됩니다.

    9. **dialogue**: 한국어 대사. 반드시 원본 텍스트에서 발췌. 규칙: {sound_condition}
      {dialogue_rules}
    9-1. **speaker**: {_SPEAKER_RULE}
    10. **dialogueEn**: dialogue의 영어 번역
    11. **narration/narrationEn**: 대사 없는 클립의 나레이션 (원본 발췌)
    12. **sfx/sfxEn**: 효과음
    13. **bgm/bgmEn**: 배경음악
    14. **length**: "5초", "8초", "10초" 중 하나 (Seedance 생성 격자). estimatedDurationSeconds가 있으면 그 값을 사용.
    15. **accumulatedTime**: "MM:SS" 형식 (이전 슬롯 누적에서 이어짐)

    16. **backgroundPrompt**: "2d anime background no characters. Wide shot. [setting]"로 시작.
    장소 유형, 조명 조건, 분위기, 색감, 핵심 소품을 2문장 이상 구체적으로 작성. 고유명사·캐릭터 ID 금지.

    17. **characterIdSummary**: 이 클립에 등장하는 모든 대문자 캐릭터 ID 목록.

    18. **trailerScriptKo/trailerScriptEn**: 빈 문자열로 작성.

    원본 텍스트:
    ---
    {source_text}
    ---{original_dialogue_section}
    """


_FREE_FORM_HASH_EXTRA = (
    inspect.getsource(build_clip_spec_block),
    inspect.getsource(build_translation_mode_instructions),
    inspect.getsource(build_direction_pattern_block),
    # The rebalance feedback is appended to a regeneration prompt, so its wording reaches the model (#969).
    inspect.getsource(build_camera_rebalance_feedback),
    DIRECTION_PATTERN_TAGGING_INSTRUCTION,
    inspect.getsource(_build_original_dialogue_section),
    inspect.getsource(_dialogue_rules),
    _DIALOGUE_PREFIX_RULE,
    _DIALOGUE_SPLIT_RULE,
    _DIALOGUE_ID_RULES,
    _SPEAKER_RULE,
    _ORIGINAL_DIALOGUE_RULE,
    _ORIGINAL_DIALOGUE_RULE_COMMON,
    # Gate-ON text is built from these at call time (#977).
    COMMON_RULES_HASH_EXTRA,
    EXPRESSION_DICTIONARY_LEAD_IN,
    inspect.getsource(_common_block),
    # #978: the format slot texts reach the prompt through _common_block.
    CHARACTER_REF_FORMAT_HASH_EXTRA,
    inspect.getsource(_expression_rule_block),
    # Rendered from data at call time, so the render source never carried its text (#919).
    EXPRESSION_ENFORCEMENT_RULE,
    format_expression_dictionary_block(),
    # The glossary place blocks are spliced into the prompt as finished strings (#985).
    inspect.getsource(build_detected_locations_block),
    inspect.getsource(build_bound_locations_block),
)

ACTIVE_STORYBOARD_FREE_FORM_PROMPT = PromptTemplate(
    id="storyboard_free_form",
    version="v12",
    model=MODEL_NAME,
    _hash_extra=_FREE_FORM_HASH_EXTRA,
    _render=_render_free_form,
)


def _render_free_form_location_bound(**kwargs) -> str:
    return _render_free_form(location_bound=True, **kwargs)


# Sibling used when STORYBOARD_LOCATION_BINDING_ENABLED is on (#985): glossary places carry
# fixed numbers. The render source of _render_free_form is hashed so edits to it move both.
ACTIVE_STORYBOARD_FREE_FORM_LOCATION_BOUND_PROMPT = PromptTemplate(
    id="storyboard_free_form_location_bound",
    version="v1",
    model=MODEL_NAME,
    _hash_extra=(inspect.getsource(_render_free_form), *_FREE_FORM_HASH_EXTRA),
    _render=_render_free_form_location_bound,
)

ACTIVE_STORYBOARD_TRAILER_PROMPT = PromptTemplate(
    id="storyboard_trailer",
    version="v7",
    model=MODEL_NAME,
    _hash_extra=(
        inspect.getsource(_build_original_dialogue_section),
        inspect.getsource(_dialogue_rules),
        _DIALOGUE_PREFIX_RULE,
        _DIALOGUE_SPLIT_RULE,
        _DIALOGUE_ID_RULES,
        _SPEAKER_RULE,
        _ORIGINAL_DIALOGUE_RULE,
        _ORIGINAL_DIALOGUE_RULE_COMMON,
        # Gate-ON text is built from these at call time (#977).
        COMMON_RULES_HASH_EXTRA,
        EXPRESSION_DICTIONARY_LEAD_IN,
        inspect.getsource(_common_block),
        # #978: the format slot texts reach the prompt through _common_block.
        CHARACTER_REF_FORMAT_HASH_EXTRA,
        inspect.getsource(_expression_rule_block),
        # Rendered from data at call time, so the render source never carried its text (#919).
        EXPRESSION_ENFORCEMENT_RULE,
        format_expression_dictionary_block(),
    ),
    _render=_render_trailer,
)

ACTIVE_STORYBOARD_SLOT_PROMPT = PromptTemplate(
    id="storyboard_slot",
    version="v6",
    model=MODEL_NAME,
    _hash_extra=(
        inspect.getsource(_build_original_dialogue_section),
        inspect.getsource(_dialogue_rules),
        _DIALOGUE_PREFIX_RULE,
        _DIALOGUE_SPLIT_RULE,
        _DIALOGUE_ID_RULES,
        _SPEAKER_RULE,
        _ORIGINAL_DIALOGUE_RULE,
        _ORIGINAL_DIALOGUE_RULE_COMMON,
        # Gate-ON text is built from these at call time (#977).
        COMMON_RULES_HASH_EXTRA,
        EXPRESSION_DICTIONARY_LEAD_IN,
        inspect.getsource(_common_block),
        # #978: the format slot texts reach the prompt through _common_block.
        CHARACTER_REF_FORMAT_HASH_EXTRA,
        inspect.getsource(_expression_rule_block),
        # Rendered from data at call time, so the render source never carried its text (#919).
        EXPRESSION_ENFORCEMENT_RULE,
        format_expression_dictionary_block(),
    ),
    _render=_render_slot,
)

# Overall storyboard prompt-engine identifier, stamped onto every storyboard job at
# creation time (#281). Bump this whenever the prompt set changes meaningfully, so the
# QA harness (#280) can group/compare metrics across engine versions (e.g. Set A vs Set B).
STORYBOARD_PROMPT_ENGINE_VERSION = "v9"
