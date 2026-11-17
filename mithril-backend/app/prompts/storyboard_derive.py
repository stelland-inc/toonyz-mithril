"""Storyboard derive-stage prompt: pure schema + prompt builder.

Two-stage split (#613): Stage 1 (creative, storyboard.py) writes the primary
`imagePrompt` with full attention. This module builds Stage 2 (derive) — a
cheaper-model pass that generates the four attention-cut variants
(`imagePromptA-D`) and their `backgroundIdA-D` angle picks from Stage-1
output. No genai, no credits, no I/O — used by
app.workers.handlers.storyboard_generation.

`ACTIVE_STORYBOARD_DERIVE_PROMPT` was added by #717 — the handler previously
called `build_derive_prompt` directly with a bare `"prompt_version": "v1"`
meta literal, uncoupled from this module (a gap the issue's grep-derived
handler list missed; caught while wiring the #717 guard test).
"""

from app.models.job import CharacterRefFormat
from app.prompts.base import PromptTemplate
from app.prompts.common_rules import (
    CHARACTER_REF_FORMAT_HASH_EXTRA,
    COMMON_RULES_HASH_EXTRA,
    character_slot_for,
    render_common_rules,
)

CLIP_DERIVE_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "sceneIndex": {"type": "INTEGER"},
            "clipIndex": {"type": "INTEGER"},
            "imagePromptA": {"type": "STRING"},
            "imagePromptB": {"type": "STRING"},
            "imagePromptC": {"type": "STRING"},
            "imagePromptD": {"type": "STRING"},
            "backgroundIdA": {"type": "STRING"},
            "backgroundIdB": {"type": "STRING"},
            "backgroundIdC": {"type": "STRING"},
            "backgroundIdD": {"type": "STRING"},
        },
        "required": [
            "sceneIndex",
            "clipIndex",
            "imagePromptA",
            "imagePromptB",
            "imagePromptC",
            "imagePromptD",
            "backgroundIdA",
            "backgroundIdB",
            "backgroundIdC",
            "backgroundIdD",
        ],
    },
}


def _format_clips_digest(clips_digest: list[dict]) -> str:
    lines = []
    for c in clips_digest:
        lines.append(
            f"[scene {c.get('sceneIndex')}, clip {c.get('clipIndex')}]\n"
            f"  imagePrompt: {c.get('imagePrompt', '')}\n"
            f"  attentionDevice: {c.get('attentionDevice', '')}\n"
            f"  attentionAction: {c.get('attentionAction', '')}\n"
            f"  attentionExpression: {c.get('attentionExpression', '')}\n"
            f"  attentionMood: {c.get('attentionMood', '')}\n"
            f"  backgroundId: {c.get('backgroundId', '')}\n"
            f"  backgroundPrompt: {c.get('backgroundPrompt', '')}"
        )
    return "\n\n".join(lines)


def build_derive_prompt(
    clips_digest: list[dict],
    backgrounds_block: str = "",
    character_appearances_block: str = "",
    common_rules: bool = False,
    character_ref_format: CharacterRefFormat | None = None,
) -> str:
    """Build the Stage-2 derive prompt.

    clips_digest: list of {sceneIndex, clipIndex, imagePrompt, attentionDevice,
    attentionAction, attentionExpression, attentionMood, backgroundId,
    backgroundPrompt} — Stage-1 output, fixed inputs. Do NOT re-derive
    story/emotion here, only reframe composition per cut type.
    """
    digest_block = _format_clips_digest(clips_digest)
    common_block = (
        render_common_rules("storyboard_derive", character_slot_for("storyboard_derive", character_ref_format)) + "\n"
        if common_rules else ""
    )
    # Gate ON (#977): common rule 1 says it.
    no_invention_line = (
        "" if common_rules else
        "\n    - 등장하지 않는 사건이나 캐릭터를 새로 지어내지 마십시오."
    )

    return f"""{common_block}
    아래는 이미 확정된 콘티 클립들입니다. 각 클립의 story, imagePrompt, attention 필드는 **고정 입력**이며
    재해석하거나 다시 창작하지 마십시오. 당신의 임무는 오직 각 클립의 imagePromptA-D와 backgroundIdA-D
    (4가지 어텐션-컷 변형)를 생성하는 것입니다.

    **[CRITICAL: imagePromptA-D는 별개 컷 타입이지 단순 포맷 변형이 아닙니다]**
    각 변형은 imagePrompt와 다른 구도의 **독립된 인서트/클로즈업 샷**입니다. 다음 원칙을 절대 준수하십시오:
    - imagePromptA-D는 반드시 imagePrompt의 피사체 정체성(subject-identity), 톤(tone), 핵심 사건(primary event)을 보존해야 합니다.
    - 구도(composition)만 컷 타입에 맞게 재구성하십시오. imagePrompt의 사실관계를 절대 모순시키지 마십시오.{no_invention_line}

    **[imagePromptA-D 작성 규칙]**

    4-2. **imagePromptA**: 오브젝/인서트컷(attentionDevice) 타입 — attentionDevice 항목을 소재로 사용. 극단적 클로즈업. 인물의 얼굴/표정을 포함하지 않음. B-roll 또는 인서트컷 스타일로 작성.

    4-3. **imagePromptB**: 행동(attentionAction) 타입 — attentionAction 항목을 소재로 사용. 첫 단어는 카메라 거리+각도, 반드시 화각(°)을 괄호로 병기 (예: "Eye-level Full Shot (47°)", "High angle Bird's eye view (84°)", "Low angle Side Close Up (18°)").

    4-4. **imagePromptC**: 감정(attentionExpression) 타입 — attentionExpression 항목을 소재로 사용. 캐릭터의 얼굴, 눈, 동공 극단적 클로즈업으로 감정 강조. 배경은 단색(검정, 빨강, 진한 파랑 등)으로 처리.

    {character_appearances_block}

    4-5. **imagePromptD**: 감정 증폭 타입 — 장면의 감정 강도를 시각적으로 극대화. 방법론 자유 (오브젝트, 인물, 배경, 조명, 색감, 날씨, 카메라 무빙 등 어떤 요소든 활용 가능). attentionDevice/attentionAction/attentionExpression에 구애받지 않고 가장 강렬한 감정 임팩트를 줄 수 있는 방식을 자유롭게 선택.

    **[backgroundIdA-D 앵글 선택 규칙]**
    모든 backgroundIdA/B/C/D는 반드시 "{{장소번호}}-{{앵글번호}}" 형식이어야 합니다. "SOLID", "ABSTRACT", "NONE" 등 특수값은 절대 사용하지 마십시오.
    장소번호는 해당 클립의 backgroundId와 **동일한 장소번호를 그대로 사용**하십시오 — 새 장소를 만들지 마십시오. 앵글번호(1-9)만 각 이미지 프롬프트의 구도에 맞게 선택하십시오.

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

    3-a. **backgroundIdA**: imagePromptA(오브젝트/인서트컷 극단 클로즈업)에 가장 어울리는 앵글 선택.
    예: 눈높이 소품 → 3 또는 4, 바닥 오브젝트 → 9, 테이블 위 오브젝트 부감 → 6

    3-b. **backgroundIdB**: imagePromptB(행동 샷)에 가장 어울리는 앵글 선택.
    imagePromptB의 첫 단어(카메라 기술어)를 기준으로 결정. 예: Eye-level → 1, Low angle → 2, Bird's eye → 6, Over-shoulder → 7 또는 8

    3-c. **backgroundIdC**: imagePromptC(감정/표정 극단 클로즈업)에 가장 어울리는 앵글 선택.
    얼굴 정면 클로즈업이면 → 1, 올려다보는 구도 → 2, 내려다보는 구도 → 6

    3-d. **backgroundIdD**: imagePromptD(감정 증폭)에 가장 어울리는 앵글 선택.
    드라마틱한 로우앵글 → 2, 압도적 하이앵글 → 6, 바닥·지면 강조 → 9

    {backgrounds_block}

    **[대상 클립 목록 — sceneIndex/clipIndex별 고정 입력]**
    {digest_block}

    출력은 대상 클립 목록과 동일한 sceneIndex/clipIndex 쌍마다 정확히 하나씩, imagePromptA-D와 backgroundIdA-D를 포함하는 객체의 배열이어야 합니다.
    """


ACTIVE_STORYBOARD_DERIVE_PROMPT = PromptTemplate(
    id="storyboard_derive",
    version="v4",
    model="gemini-3.5-flash-lite",
    # The gate-ON block is rendered from constants the function source doesn't contain (#977).
    _hash_extra=(COMMON_RULES_HASH_EXTRA, CHARACTER_REF_FORMAT_HASH_EXTRA),
    _render=build_derive_prompt,
)
