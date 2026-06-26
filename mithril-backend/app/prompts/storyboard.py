from typing import TYPE_CHECKING

from app.prompts.base import PromptTemplate
from app.prompts.expression_dictionary import (
    EXPRESSION_ENFORCEMENT_RULE,
    format_expression_dictionary_block,
)
from app.prompts.scene_redirection import format_redirection_block

if TYPE_CHECKING:
    from app.models.job import JobDocument, TemplateSlot

MODEL_NAME = "gemini-2.5-pro"


def format_character_appearances_block(character_appearances: dict[str, str] | None) -> str:
    """Build the character-appearance anchor block injected into imagePromptC / videoPrompt rules."""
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

이 외형 정보를 **imagePromptC** 및 **videoPrompt**에 다음 3-파트 구조로 반드시 반영하십시오:
  1. **[Character sheet: <locked appearance>]** — 위 목록의 해당 캐릭터 외형을 그대로 사용
  2. **[Concrete expression: <attentionExpression>]** — 해당 클립의 attentionExpression에서 도출된 구체적인 표정/신체 반응
  3. **[Background: <background description>]** — imagePromptC의 단색 배경 또는 videoPrompt의 배경 환경

**imagePromptC 적용 규칙:**
- 클립에 특정 캐릭터 ID가 등장할 경우, 반드시 해당 ID의 locked appearance를 프롬프트 앞에 삽입하십시오.
- 예: `[Character sheet: tall man in his 20s with black hair and sharp eyes] + [Concrete expression: furrowed brows and lips being bitten] + [Background: solid black]`

**videoPrompt 적용 규칙:**
- 캐릭터가 포함된 클립의 videoPrompt에는 BG[...] 블록 직후, 씬 동작 묘사 직전에 해당 캐릭터의 locked appearance를 반드시 포함하십시오.
- 예: `BG[tense, modern-era underground, blue-gray palette, harsh LED, claustrophobic] + [Character sheet: tall man in his 20s with black hair] [Concrete expression: jaw clenched, pupils dilated] [Background: dark gray underground room] + CHARACTER stands rigid...`

**일관성 규칙 (anti-"face flashing"):**
- 동일한 캐릭터 ID가 여러 클립에 걸쳐 반복 등장할 경우, 외형 묘사(hair color, eye shape, build)를 모든 클립에서 동일하게 유지하십시오. 클립마다 외모가 달라지는 "face flashing" 현상은 절대 금지입니다.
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
    camera_purpose_block: str = "",
    cinematic_palette_block: str = "",
    character_appearances_block: str = "",
    direction_pattern_block: str = "",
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

    return f"""
    다음 원본 텍스트를 기반으로 애니메이션 콘티를 제작해 주세요.
    전체 클립의 수는 **정확히 {exact_clip_count}개**여야 합니다. 이 숫자는 절대적인 요구사항입니다 — 누적 시간에 관계없이 반드시 {exact_clip_count}개의 클립을 생성해야 합니다. 적게 생성하는 것은 허용되지 않습니다.
    {"각 씬의 클립 수는 아래 **[스토리 각색 결과]** 블록에 명시된 estimatedClipCount를 반드시 따라야 합니다. 임의로 클립 수를 조정하지 마십시오." if adapted_mode else "각 '씬'에 포함될 클립의 수는 서사의 흐름에 따라 유동적으로 결정되어야 합니다."}

    {direction_pattern_block}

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
    - 위 ID 컨버터 목록이 제공된 경우 해당 ID를 우선 활용합니다.
    - 동일한 물리적 공간은 카메라 앵글이나 묘사 방식이 달라도 반드시 같은 backgroundId를 사용합니다.
      (예: "카페 입구"와 "카페 안쪽 창가"는 같은 카페 → 동일 ID)
    - 한 번 할당된 backgroundId는 해당 장소가 다시 등장할 때 절대 바꾸지 않습니다.
    - 클립 작성 시 사전 할당한 ID 목록만 참조하십시오. 새 ID를 즉흥적으로 생성하지 마십시오.

    **[CRITICAL: 클립 길이 계산 규칙 (엄격 준수)]**
    모든 클립의 길이는 **절대로 4초를 넘을 수 없습니다.** 대사가 있는 경우, **'dialogueEn'의 단어 수를 직접 세어서** 아래 표에 따라 시간을 할당하십시오.

    | dialogueEn 단어 수 | 할당 시간 | 비고 |
    | :--- | :--- | :--- |
    | **0 ~ 5 단어** | **2초** | 짧은 감탄사, 단답 |
    | **6 단어 이상** | **4초** | **최대 길이**. 만약 4초 안에 대사를 다 칠 수 없을 정도로 길다면, **반드시 대사를 쪼개어 B-roll 클립과 함께 여러 클립으로 나누세요.** |

    **[CRITICAL: 동적 변환 씬 — 강제 2-클립 분할 규칙 (#298)]**
    씬이 AI가 단일 연속 샷으로 렌더링할 수 없는 **동적 공간·상태 변환** (예: 변신, 텔레포트, 순간이동, 환경 전환, 규모 변화, 형태 변형)을 묘사하는 경우, 반드시 **정확히 2개의 클립**으로 분할하십시오:
    - 클립 1: **변환 전 상태(before-state)** — 변환이 시작되기 직전의 장면
    - 클립 2: **변환 후 상태(after-state)** — 변환이 완전히 완료된 직후의 장면
    이 2-클립 분할 규칙은 해당 씬의 estimatedClipCount보다 우선합니다. 단일 연속 샷으로 변환 과정 자체를 묘사하는 클립은 절대 생성하지 마십시오.

    **[가장 중요한 규칙]**
    - 하나의 클립은 반드시 하나의 단일 동작이나 정지된 장면만을 묘사해야 합니다.
    - 출력은 반드시 유효한 JSON 객체여야 하며, 'scenes', 'voicePrompts', 'characterIdSummary', 'genre', 'adaptation_log'라는 다섯 개의 키를 가져야 합니다.

    {format_redirection_block()}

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

    3-a/b/c/d 규칙: 모든 backgroundIdA/B/C/D는 반드시 "{{장소번호}}-{{앵글번호}}" 형식이어야 합니다. "SOLID", "ABSTRACT", "NONE" 등 특수값은 절대 사용하지 마십시오. 항상 동일 장소번호에 해당 이미지 프롬프트의 구도에 가장 어울리는 앵글번호(1-9)를 선택하십시오.

    3-a. **backgroundIdA**: imagePromptA(오브젝트/인서트컷 극단 클로즈업)에 가장 어울리는 앵글 선택.
    예: 눈높이 소품 → 3 또는 4, 바닥 오브젝트 → 9, 테이블 위 오브젝트 부감 → 6

    3-b. **backgroundIdB**: imagePromptB(행동 샷)에 가장 어울리는 앵글 선택.
    imagePromptB의 첫 단어(카메라 기술어)를 기준으로 결정. 예: Eye-level → 1, Low angle → 2, Bird's eye → 6, Over-shoulder → 7 또는 8

    3-c. **backgroundIdC**: imagePromptC(감정/표정 극단 클로즈업)에 가장 어울리는 앵글 선택.
    얼굴 정면 클로즈업이면 → 1, 올려다보는 구도 → 2, 내려다보는 구도 → 6

    3-d. **backgroundIdD**: imagePromptD(감정 증폭)에 가장 어울리는 앵글 선택.
    드라마틱한 로우앵글 → 2, 압도적 하이앵글 → 6, 바닥·지면 강조 → 9

    4. **imagePrompt**: 영어로 작성. 규칙: {image_condition}. 가이드: {image_guide or '없음'}

    {attention_guidance}
    이 네 필드는 각각 imagePromptA(attention_device), imagePromptB(attention_action), imagePromptC(attention_expression), imagePromptD(attention_mood)의 핵심 소재로 사용됩니다.

    4-2. **imagePromptA**: 오브젝/인서트컷(attention_device) 타입 — attentionDevice 항목을 소재로 사용. 극단적 클로즈업. 인물의 얼굴/표정을 포함하지 않음. B-roll 또는 인서트컷 스타일로 작성.

    4-3. **imagePromptB**: 행동(attention_action) 타입 — attentionAction 항목을 소재로 사용. 첫 단어는 카메라 거리+각도 (예: Eye-level Full Shot, High angle Bird's eye view, Low angle Side Close Up).

    4-4. **imagePromptC**: 감정(attention_expression) 타입 — attentionExpression 항목을 소재로 사용. 캐릭터의 얼굴, 눈, 동공 극단적 클로즈업으로 감정 강조. 배경은 단색(검정, 빨강, 진한 파랑 등)으로 처리.

    {EXPRESSION_ENFORCEMENT_RULE}

    {character_appearances_block}

    {expression_dictionary_block}

    4-5. **imagePromptD**: 감정 증폭 타입 — 장면의 감정 강도를 시각적으로 극대화. 방법론 자유 (오브젝트, 인물, 배경, 조명, 색감, 날씨, 카메라 무빙 등 어떤 요소든 활용 가능). attentionDevice/attentionAction/attentionExpression에 구애받지 않고 가장 강렬한 감정 임팩트를 줄 수 있는 방식을 자유롭게 선택.

    {f'이미지 가이드 패키지가 제공된 경우, 위 4-2~4-5 프롬프트는 아래 패키지의 스타일·구조·패턴을 분석하여 동일한 유형으로 작성하십시오.' if image_prompt_qa else ''}

    **[CRITICAL: 캐릭터 묘사 규칙]**
    - **명확한 캐릭터 지칭 (Vague terms 금지)**: 'two people', 'two characters', 'the baby', 'a man' 등 얼버무리는 표현을 절대 사용하지 마십시오. 갓난아기라도 반드시 각 캐릭터의 고유 ID(예: [LEON_BABY], [ELISA_PRESENT])를 사용하여 누구의 샷인지 명확히 밝히십시오.
    - **다중 캐릭터 위치 지정**: 클립에 두 명 이상의 캐릭터(ID)가 등장할 경우, 모든 이미지 프롬프트에 반드시 각 캐릭터의 상대적인 위치(왼쪽/오른쪽)를 명시하십시오. (예: "[CHARACTER_ID] is on the left side, and [CHARACTER_ID2] is right side next to [CHARACTER_ID]"). 이는 이미지 생성 시 캐릭터의 위치가 뒤바뀌는 것을 방지하기 위함입니다.
    - **캐릭터 자세 및 위치 명시**: 기본적으로 캐릭터들은 서 있는(standing) 상태로 간주합니다. 단, 스토리 정황상 캐릭터가 앉아있거나(sitting), 누워있는(lying down) 등 자세에 변수가 생기는 경우, 정확히 어디에 앉아있는지, 어디에 누워있는지 매번 구체적으로 명시하십시오. (예: "[ELISA_PRESENT] is sitting on a velvet sofa", "[LEON_BABY] is lying down in a wooden crib").


    5. **videoPrompt**: 영어로 작성. 규칙: {video_condition}. 가이드: {video_guide or '없음'}
    **Seedance/default baseline rule**: videoPrompt is the default editable prompt for Seedance 2.0. It MUST follow the 6-step Seedance structure in natural English: specific subject/role, one concrete action, environment with one lighting detail, exactly one primary camera instruction, specific style anchor, and constraints. Keep it 40-80 words. Do not output a short fragment. Do not use "cinematic" alone, "epic", "amazing", or "lots of movement". Include avoid jitter, avoid temporal flicker; include avoid bent limbs for character clips and avoid identity drift for recurring characters. If the scene has no better camera direction, use "Camera fixed, locked-off."
    **[CRITICAL: Mandatory Background Descriptor Block]** Every videoPrompt MUST open with a bracketed background block that covers all five required dimensions — mood, era/time setting, color palette, lighting, emotional tone — in this exact format: `BG[{{mood}}, {{era/time setting}}, {{color palette}}, {{lighting}}, {{emotional tone}}]` followed by ` + ` and then the scene/action description. All five comma-separated fields are required; omitting any field is a hard failure. Example: `BG[cold, modern-era underground, blue-gray desaturated palette, harsh LED overhead, tense-claustrophobic] + AGENT crouches behind a steel desk scanning shadows, camera slow push-in, high-quality anime, avoid jitter, avoid temporal flicker, avoid bent limbs.`
    스토리나 대사에서 캐릭터가 떨고있거나(shivering), 기침하거나(coughing), 눈물을 흘리거나(tears flowing) 등 신체적/감정적 상태가 암시되는 경우, 해당 키워드를 반드시 videoPrompt에 명시하십시오.
    감정 표현 시 위 감정-시각 사전을 참고하여 추상적 감정어 대신 구체적 묘사를 사용하십시오.

    5-A. **cameraTechnique**: 이 클립의 주요 카메라 기법을 다음 6가지 중 정확히 하나로 지정하십시오: `push_in`, `pull_out`, `tracking`, `fixed`, `dutch_angle`, `handheld`.
    **[CRITICAL: 시퀀스 전체 카메라 분배 규칙]** 전체 클립 시퀀스를 한 번에 고려하여 기법을 배분하십시오. 단일 기법이 전체 클립의 30%를 초과하면 목표 위반이며 재분배해야 합니다. 50%를 초과하면 절대 금지(하드 실패)입니다. 최소 3종 이상(가능하면 6종 모두)의 기법을 사용하십시오. **모든 컷을 기본값으로 `fixed`로 처리하지 마십시오.** `videoPrompt`의 카메라 지시문은 여기서 선택한 `cameraTechnique`과 일치해야 합니다.
    {camera_feedback_block}
    {camera_purpose_block}

    5-B. **emotionIntensity**: 이 클립의 감정 강도를 1(매우 차분/평온)부터 10(극도로 격렬/고조)까지의 정수로 평가하십시오.
    **[CRITICAL: 감정 곡선 연속성 규칙]** 시퀀스 전체의 감정 흐름을 하나의 곡선으로 설계하십시오. 인접한 클립 간 emotionIntensity 값이 급격히 점프(예: 2 → 9)하는 것은 금지합니다. 감정이 상승하거나 하강할 때는 중간 클립들을 거쳐 단계적으로 변화시켜, 부드러운 감정 곡선을 형성하십시오. 단, 명확한 반전(plot twist)이나 충격적 사건이 발생하는 지점은 의도적인 급변화로 허용됩니다.

    6. **dialogue**: 한국어 대사. 규칙: {sound_condition}
    **[CRITICAL: 절대 창작 금지]**: 대사(dialogue)는 반드시 원본 텍스트(Source Text)에서 토씨 하나 틀리지 않고 그대로 발췌해야 합니다. AI가 임의로 대사를 지어내거나, 원문을 수정, 요약, 재해석해서는 절대 안 됩니다. 원본 텍스트에 캐릭터의 대사가 있는 경우에만 이 필드를 채우십시오.

    7. **dialogueEn**: dialogue의 영어 번역

    7-1. **narration**: 대사가 없는 클립의 한국어 나레이션

    7-2. **narrationEn**: narration의 영어 번역

    8. **sfx**: 한국어 효과음

    9. **sfxEn**: sfx의 영어 번역

    10. **bgm**: 한국어 배경음악

    11. **bgmEn**: bgm의 영어 번역

    12. **soraVideoPrompt**: Sora 비디오 AI용 영어 프롬프트

    19. **veoVideoPrompt**: Google Veo 비디오 AI용 영어 프롬프트. 다음 3가지 템플릿 중 하나를 선택하여 생성합니다:
      - **캐릭터 + 대사가 있는 클립**: `Static shot of [imagePrompt의 시각적 묘사], saying "[dialogueEn 내용]"`
      - **배경만 있는 클립 (캐릭터 없음)**: `Fixed lo-fi static background wallpaper, slow dolly-in`
      - **캐릭터 + 나레이션이 있는 클립 (대사 없음)**: `Static storybook lofi wallpaper, narration says "[narrationEn 내용]"`

    19-A. **videoPromptA/B/C/D** (Seedance 카메라 변형): videoPrompt와 **동일한 씬**을 묘사하되, 각각 지정된 카메라 지시어 하나만 사용합니다.
      **[공통 규칙]**
      - 조명 묘사 1개 포함 필수 (예: soft golden hour, dramatic rim light, natural window light, neon-lit, backlit, overcast)
      - 'cinematic' 단독·'epic'·'amazing' 금지. 스타일 레퍼런스는 반드시 "high-quality anime"로 고정 사용.
      - 대사가 있는 클립은 "(pronoun) speaks [tone]" 형식으로 말하는 동작 포함
      - 각 프롬프트는 60단어 이내
      - **videoPromptA** (Seedance Variant A — slow push-in): 카메라 지시어는 반드시 "camera slow push-in"만 사용. 감정 강조·클로즈업 집중에 적합.
      - **videoPromptB** (Seedance Variant B — tracking shot): 카메라 지시어는 반드시 "camera tracking shot"만 사용. 이동·액션 장면 추적에 적합.
      - **videoPromptC** (Seedance Variant C — fixed/locked-off): 카메라 지시어는 반드시 "camera fixed, locked-off"만 사용. 피사체 행동 자체에 집중하는 데 적합.
      - **videoPromptD** (Seedance Variant D — slow pull-out): 카메라 지시어는 반드시 "camera slow pull-out"만 사용. 배경·공간을 서서히 공개하는 데 적합.

    13. **length**: "1초", "2초", "4초" 형식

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
    ---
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
    camera_purpose_block: str = "",
    character_appearances_block: str = "",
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

    return f"""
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
    모든 클립의 길이는 **절대로 4초를 넘을 수 없습니다.** dialogueEn 단어 수 기준: 0~5단어=2초, 6단어 이상=4초(최대).

    **[가장 중요한 규칙]**
    하나의 클립은 반드시 하나의 단일 동작이나 정지된 장면만을 묘사해야 합니다.

    {format_redirection_block()}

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
    4-3. **imagePromptB**: 행동(attentionAction) 타입 — 첫 단어는 카메라 거리+각도.
    4-4. **imagePromptC**: 감정(attentionExpression) 타입 — 얼굴/눈/동공 극단적 클로즈업, 배경 단색 처리.

    {EXPRESSION_ENFORCEMENT_RULE}

    {character_appearances_block}

    {expression_dictionary_block}

    4-5. **imagePromptD**: 감정 증폭 타입 — 장면의 감정 강도를 시각적으로 극대화, 방법론 자유.

    {f'이미지 가이드 패키지가 제공된 경우, 위 4-2~4-5 프롬프트는 아래 패키지의 스타일·구조·패턴을 분석하여 동일한 유형으로 작성하십시오.' if image_prompt_qa else ''}

    **[CRITICAL: 캐릭터 묘사 규칙]**
    - 'two people', 'two characters', 'a man' 등 모호한 표현 금지 — 반드시 고유 캐릭터 ID 사용.
    - 두 명 이상 등장 시 각 캐릭터의 상대적 위치(왼쪽/오른쪽) 명시.
    - 기본 자세는 standing. 앉거나 누울 경우 구체적 위치 명시.

    5. **videoPrompt**: 영어로 작성. 규칙: {video_condition}. 가이드: {video_guide or '없음'}
    **Seedance/default baseline rule**: videoPrompt is the default editable prompt for Seedance 2.0. It MUST follow the 6-step Seedance structure in natural English: specific subject/role, one concrete action, environment with one lighting detail, exactly one primary camera instruction, specific style anchor, and constraints. Keep it 40-80 words. Do not output a short fragment. Do not use "cinematic" alone, "epic", "amazing", or "lots of movement". Include avoid jitter, avoid temporal flicker; include avoid bent limbs for character clips and avoid identity drift for recurring characters. If the scene has no better camera direction, use "Camera fixed, locked-off."
    **[CRITICAL: Mandatory Background Descriptor Block]** Every videoPrompt MUST open with a bracketed background block that covers all five required dimensions — mood, era/time setting, color palette, lighting, emotional tone — in this exact format: `BG[{{mood}}, {{era/time setting}}, {{color palette}}, {{lighting}}, {{emotional tone}}]` followed by ` + ` and then the scene/action description. All five comma-separated fields are required; omitting any field is a hard failure. Example: `BG[cold, modern-era underground, blue-gray desaturated palette, harsh LED overhead, tense-claustrophobic] + AGENT crouches behind a steel desk scanning shadows, camera slow push-in, high-quality anime, avoid jitter, avoid temporal flicker, avoid bent limbs.`
    감정 표현 시 위 감정-시각 사전을 참고하여 추상적 감정어 대신 구체적 묘사를 사용하십시오.

    5-A. **cameraTechnique**: 이 클립의 주요 카메라 기법을 다음 6가지 중 정확히 하나로 지정하십시오: `push_in`, `pull_out`, `tracking`, `fixed`, `dutch_angle`, `handheld`.
    **[CRITICAL: 시퀀스 전체 카메라 분배 규칙]** 전체 클립 시퀀스를 한 번에 고려하여 기법을 배분하십시오. 단일 기법이 전체 클립의 30%를 초과하면 목표 위반이며 재분배해야 합니다. 50%를 초과하면 절대 금지(하드 실패)입니다. 최소 3종 이상(가능하면 6종 모두)의 기법을 사용하십시오. **모든 컷을 기본값으로 `fixed`로 처리하지 마십시오.** `videoPrompt`의 카메라 지시문은 여기서 선택한 `cameraTechnique`과 일치해야 합니다.
    {camera_feedback_block}
    {camera_purpose_block}

    5-B. **emotionIntensity**: 이 클립의 감정 강도를 1(매우 차분/평온)부터 10(극도로 격렬/고조)까지의 정수로 평가하십시오.
    **[CRITICAL: 감정 곡선 연속성 규칙]** 시퀀스 전체의 감정 흐름을 하나의 곡선으로 설계하십시오. 인접한 클립 간 emotionIntensity 값이 급격히 점프(예: 2 → 9)하는 것은 금지합니다. 감정이 상승하거나 하강할 때는 중간 클립들을 거쳐 단계적으로 변화시켜, 부드러운 감정 곡선을 형성하십시오. 단, 명확한 반전(plot twist)이나 충격적 사건이 발생하는 지점은 의도적인 급변화로 허용됩니다.

    6. **dialogue**: 한국어 대사. 반드시 원본 텍스트에서 토씨 하나 틀리지 않고 발췌. 규칙: {sound_condition}

    7. **dialogueEn**: dialogue의 영어 번역

    7-1. **narration**: 대사가 없는 클립의 한국어 나레이션 (원본 텍스트에서 발췌)

    7-2. **narrationEn**: narration의 영어 번역

    8. **sfx**: 한국어 효과음
    9. **sfxEn**: sfx의 영어 번역
    10. **bgm**: 한국어 배경음악
    11. **bgmEn**: bgm의 영어 번역

    12. **soraVideoPrompt**: Sora 비디오 AI용 영어 프롬프트

    19. **veoVideoPrompt**: Google Veo 비디오 AI용 영어 프롬프트. 템플릿:
      - 대사 있음: `Static shot of [imagePrompt 시각적 묘사], saying "[dialogueEn]"`
      - 배경만: `Fixed lo-fi static background wallpaper, slow dolly-in`
      - 나레이션 있음 (대사 없음): `Static storybook lofi wallpaper, narration says "[narrationEn]"`

    19-A. **videoPromptA/B/C/D** (Seedance 카메라 변형): videoPrompt와 **동일한 씬**을 묘사하되, 각각 지정된 카메라 지시어 하나만 사용합니다.
      **[공통 규칙]**
      - 조명 묘사 1개 포함 필수 (예: soft golden hour, dramatic rim light, natural window light, neon-lit, backlit, overcast)
      - 'cinematic' 단독·'epic'·'amazing' 금지. 스타일 레퍼런스는 반드시 "high-quality anime"로 고정 사용.
      - 대사가 있는 클립은 "(pronoun) speaks [tone]" 형식으로 말하는 동작 포함
      - 각 프롬프트는 60단어 이내
      - **videoPromptA** (Seedance Variant A — slow push-in): 카메라 지시어는 반드시 "camera slow push-in"만 사용. 감정 강조·클로즈업 집중에 적합.
      - **videoPromptB** (Seedance Variant B — tracking shot): 카메라 지시어는 반드시 "camera tracking shot"만 사용. 이동·액션 장면 추적에 적합.
      - **videoPromptC** (Seedance Variant C — fixed/locked-off): 카메라 지시어는 반드시 "camera fixed, locked-off"만 사용. 피사체 행동 자체에 집중하는 데 적합.
      - **videoPromptD** (Seedance Variant D — slow pull-out): 카메라 지시어는 반드시 "camera slow pull-out"만 사용. 배경·공간을 서서히 공개하는 데 적합.

    13. **length**: "1초", "2초", "4초" 형식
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
    ---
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
) -> str:
    story_condition = job.story_condition or ""
    image_condition = job.image_condition or ""
    video_condition = job.video_condition or ""
    sound_condition = job.sound_condition or ""
    image_guide = job.image_guide or ""
    video_guide = job.video_guide or ""
    image_prompt_qa = job.image_prompt_qa or ""

    expression_dictionary_block = format_expression_dictionary_block()

    return f"""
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
    3-a/b/c/d. backgroundIdA/B/C/D도 동일 형식, 각 이미지 프롬프트 구도에 맞는 앵글 선택.

    4. **imagePrompt**: 영어로 작성. 규칙: {image_condition}. 가이드: {image_guide or '없음'}

    4-1. story를 분석하여 시각적으로 주목할 요소 4가지를 각각 아래 필드에 한국어로 출력하십시오:
    - **attentionDevice**: 오브젝트/인서트컷 유형 — 장면 속 핵심 소품·사물
    - **attentionAction**: 행동 유형 — 인물이 취하는 구체적인 동작
    - **attentionExpression**: 감정 유형 — 인물의 감정 상태·신체 반응
    - **attentionMood**: 분위기 유형 — 장면 전체의 감정적 톤·분위기를 한 단어나 짧은 구로

    4-2. **imagePromptA**: 오브젝트/인서트컷(attentionDevice) 타입 — 극단적 클로즈업, 인물 얼굴/표정 제외.
    4-3. **imagePromptB**: 행동(attentionAction) 타입 — 첫 단어는 카메라 거리+각도.
    4-4. **imagePromptC**: 감정(attentionExpression) 타입 — 얼굴/눈/동공 극단적 클로즈업, 배경 단색 처리.

    {EXPRESSION_ENFORCEMENT_RULE}

    {character_appearances_block}

    {expression_dictionary_block}

    4-5. **imagePromptD**: 감정 증폭 타입 — 장면의 감정 강도를 시각적으로 극대화, 방법론 자유.

    {f'이미지 가이드 패키지 패턴을 따르십시오. {image_prompt_qa}' if image_prompt_qa else ''}

    **[CRITICAL: 캐릭터 묘사 규칙]**
    - 'two people', 'a man' 등 모호한 표현 금지 — 반드시 고유 캐릭터 ID 사용.
    - 두 명 이상 등장 시 각 캐릭터의 상대적 위치(왼쪽/오른쪽) 명시.

    5. **videoPrompt**: 영어로 작성. 규칙: {video_condition}. 가이드: {video_guide or '없음'}
    Seedance 6-step 구조 (40-80단어): 피사체, 동작, 환경+조명, 카메라 지시어 1개, 스타일 앵커, 제약 조건.
    Include avoid jitter, avoid temporal flicker; avoid bent limbs for character clips; avoid identity drift for recurring characters.
    **[CRITICAL: Mandatory Background Descriptor Block]** Every videoPrompt MUST open with a bracketed background block that covers all five required dimensions — mood, era/time setting, color palette, lighting, emotional tone — in this exact format: `BG[{{mood}}, {{era/time setting}}, {{color palette}}, {{lighting}}, {{emotional tone}}]` followed by ` + ` and then the scene/action description. All five comma-separated fields are required; omitting any field is a hard failure. Example: `BG[cold, modern-era underground, blue-gray desaturated palette, harsh LED overhead, tense-claustrophobic] + AGENT crouches behind a steel desk scanning shadows, camera slow push-in, high-quality anime, avoid jitter, avoid temporal flicker, avoid bent limbs.`
    감정 표현 시 위 감정-시각 사전을 참고하여 추상적 감정어 대신 구체적 묘사를 사용하십시오.

    5-A. **cameraTechnique**: 이 클립의 주요 카메라 기법을 다음 6가지 중 정확히 하나로 지정하십시오: `push_in`, `pull_out`, `tracking`, `fixed`, `dutch_angle`, `handheld`.
    **[CRITICAL: 시퀀스 전체 카메라 분배 규칙]** 전체 클립 시퀀스를 한 번에 고려하여 기법을 배분하십시오. 단일 기법이 전체 클립의 30%를 초과하면 목표 위반이며 재분배해야 합니다. 50%를 초과하면 절대 금지(하드 실패)입니다. 최소 3종 이상(가능하면 6종 모두)의 기법을 사용하십시오. **모든 컷을 기본값으로 `fixed`로 처리하지 마십시오.** `videoPrompt`의 카메라 지시문은 여기서 선택한 `cameraTechnique`과 일치해야 합니다.

    5-B. **emotionIntensity**: 이 클립의 감정 강도를 1(매우 차분/평온)부터 10(극도로 격렬/고조)까지의 정수로 평가하십시오.
    **[CRITICAL: 감정 곡선 연속성 규칙]** 시퀀스 전체의 감정 흐름을 하나의 곡선으로 설계하십시오. 인접한 클립 간 emotionIntensity 값이 급격히 점프(예: 2 → 9)하는 것은 금지합니다. 감정이 상승하거나 하강할 때는 중간 클립들을 거쳐 단계적으로 변화시켜, 부드러운 감정 곡선을 형성하십시오. 단, 명확한 반전(plot twist)이나 충격적 사건이 발생하는 지점은 의도적인 급변화로 허용됩니다.

    6. **soraVideoPrompt**: Sora 비디오 AI용 영어 프롬프트

    7. **veoVideoPrompt**: Google Veo용 영어 프롬프트:
      - 대사 있음: `Static shot of [imagePrompt 시각적 묘사], saying "[dialogueEn]"`
      - 배경만: `Fixed lo-fi static background wallpaper, slow dolly-in`
      - 나레이션 있음: `Static storybook lofi wallpaper, narration says "[narrationEn]"`

    8. **videoPromptA/B/C/D** (Seedance 카메라 변형, 각 60단어 이내):
      - A: "camera slow push-in" 고정
      - B: "camera tracking shot" 고정
      - C: "camera fixed, locked-off" 고정
      - D: "camera slow pull-out" 고정
      공통: 조명 묘사 1개 필수, 스타일은 "high-quality anime" 고정.

    9. **dialogue**: 한국어 대사. 반드시 원본 텍스트에서 발췌. 규칙: {sound_condition}
    10. **dialogueEn**: dialogue의 영어 번역
    11. **narration/narrationEn**: 대사 없는 클립의 나레이션 (원본 발췌)
    12. **sfx/sfxEn**: 효과음
    13. **bgm/bgmEn**: 배경음악
    14. **length**: "2초" 또는 "4초" (dialogueEn 단어 수 기준: 0~5=2초, 6+=4초)
    15. **accumulatedTime**: "MM:SS" 형식 (이전 슬롯 누적에서 이어짐)

    16. **backgroundPrompt**: "2d anime background no characters. Wide shot. [setting]"로 시작.
    장소 유형, 조명 조건, 분위기, 색감, 핵심 소품을 2문장 이상 구체적으로 작성. 고유명사·캐릭터 ID 금지.

    17. **characterIdSummary**: 이 클립에 등장하는 모든 대문자 캐릭터 ID 목록.

    18. **trailerScriptKo/trailerScriptEn**: 빈 문자열로 작성.

    원본 텍스트:
    ---
    {source_text}
    ---
    """


ACTIVE_STORYBOARD_FREE_FORM_PROMPT = PromptTemplate(
    id="storyboard_free_form",
    version="v1",
    model=MODEL_NAME,
    _render=_render_free_form,
)

ACTIVE_STORYBOARD_TRAILER_PROMPT = PromptTemplate(
    id="storyboard_trailer",
    version="v1",
    model=MODEL_NAME,
    _render=_render_trailer,
)

ACTIVE_STORYBOARD_SLOT_PROMPT = PromptTemplate(
    id="storyboard_slot",
    version="v1",
    model=MODEL_NAME,
    _render=_render_slot,
)

# Overall storyboard prompt-engine identifier, stamped onto every storyboard job at
# creation time (#281). Bump this whenever the prompt set changes meaningfully, so the
# QA harness (#280) can group/compare metrics across engine versions (e.g. Set A vs Set B).
STORYBOARD_PROMPT_ENGINE_VERSION = "v5"
