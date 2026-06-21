from app.prompts.base import PromptTemplate

MODEL_NAME = "gemini-2.5-pro"

# Balance thresholds (mirrored from handler for render consistency)
_BALANCE_MAX_RATIO = 1.8
_BALANCE_MIN_RATIO = 0.4


def _render_pass1(
    text: str,
    guidelines: str,
    num_parts: int,
    target_chars: int,
    min_chars: int,
    max_chars: int,
    balance_feedback: str = "",
) -> str:
    balance_section = (
        f"\n\n**[이전 분할 결과 피드백 — 반드시 반영하세요]**\n{balance_feedback}"
        if balance_feedback else ""
    )

    return (
        f"당신은 텍스트 분할 전문가입니다. 주어진 텍스트를 {num_parts}개의 파트로 나누기 위해,\n"
        f"각 파트(마지막 파트 제외)를 마무리할 **마지막 문장**을 정확히 {num_parts - 1}개 찾아내세요.\n\n"
        f"**[크기 목표 — 최우선 순위]**\n"
        f"파트당 목표 글자 수: 약 {target_chars:,}자\n"
        f"허용 범위: 최소 {min_chars:,}자 ~ 최대 {max_chars:,}자\n"
        f"글자 수 목표를 클리프행어 품질보다 우선시하세요.\n"
        f"{max_chars:,}자를 초과하거나 {min_chars:,}자 미만인 파트가 생기면 안 됩니다.\n\n"
        f"**[내러티브 분할 규칙]**\n"
        f"1. 각 파트는 반드시 최소 1개의 독립적인 내러티브 이벤트(전투, 만남, 갈등, 발견, 반전 등)를 포함해야 합니다.\n"
        f"2. 분할 지점은 이벤트 중간이 아닌, 이벤트와 이벤트 사이의 자연스러운 전환점이어야 합니다.\n"
        f"3. 하나의 이벤트(예: 하나의 전투 장면)가 여러 파트에 분산되는 것을 최대한 피하세요.\n"
        f"4. 페이싱, 사건 밀도, 이야기 리듬을 고려하여 분할하세요.\n"
        f"5. 주요 이벤트를 특정 파트에 집중시키지 마세요. 흥미로운 사건과 갈등은 모든 파트에 고르게 분포되어야 합니다.\n"
        f"6. 각 파트는 스토리보드 제작에 적합하도록 독립적으로 이해 가능한 완결된 내러티브 흐름을 가져야 합니다.\n"
        f"7. 각 파트의 내러티브는 명확해야 합니다. 앞 파트의 맥락 없이는 이해 불가능하게 시작하거나 서사가 중간에 흐지부지 끊기는 분할은 피하세요.\n\n"
        f"**[절대적인 규칙]**\n"
        f"1. \"cliffhangerSentences\" 배열에는 **정확히 {num_parts - 1}개**의 문장이 포함되어야 합니다.\n"
        f"2. 모든 문장은 원본 텍스트에 있는 문장과 **정확히 일치**해야 합니다. 단어, 구두점, 띄어쓰기 등을 절대 변경하지 마십시오.\n"
        f"3. 선택된 각 문장은 그 자체로 독자의 궁금증을 유발하는 클리프행어여야 합니다.\n\n"
        f"사용자 가이드라인: {guidelines or '추가 가이드라인 없음.'}"
        f"{balance_section}"
    )


def _render_pass2(
    guidelines: str,
    part_index: int,
    total_parts: int,
) -> str:
    return (
        f"당신은 클리프행어 분석 전문가입니다. 주어진 파트({part_index + 1}/{total_parts})에서\n"
        f"3개의 핵심 클리프행어 포인트를 분석하세요:\n\n"
        f"1. BEGINNING (도입부 훅) - 파트 초반에서 독자를 끌어들이는 문장\n"
        f"2. MIDDLE (중반부) - 파트 중간에서 긴장감을 유지하는 문장\n"
        f"3. ENDING (절단면) - 파트 끝에서 다음 파트로 이어지는 클리프행어 문장\n\n"
        f"**절대적인 규칙:**\n"
        f"1. \"cliffhangers\" 배열에는 **정확히 3개**의 항목이 포함되어야 합니다 (BEGINNING, MIDDLE, ENDING 순서).\n"
        f"2. 모든 \"sentence\"는 원본 텍스트에 있는 문장과 **정확히 일치**해야 합니다.\n"
        f"3. 각 \"reason\"은 왜 이 문장이 해당 위치에서 효과적인 클리프행어인지 한국어로 간결하게 설명해야 합니다.\n\n"
        f"사용자 가이드라인: {guidelines or '추가 가이드라인 없음.'}"
    )


ACTIVE_STORY_SPLITTER_PASS1_PROMPT = PromptTemplate(
    id="story_splitter_pass1",
    version="v1",
    model=MODEL_NAME,
    _render=_render_pass1,
)

ACTIVE_STORY_SPLITTER_PASS2_PROMPT = PromptTemplate(
    id="story_splitter_pass2",
    version="v1",
    model=MODEL_NAME,
    _render=_render_pass2,
)
