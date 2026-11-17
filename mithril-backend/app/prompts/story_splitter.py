from app.prompts.base import PromptTemplate

MODEL_NAME = "gemini-3.8-flash"


def _render_candidates(
    text: str,
    guidelines: str,
    num_parts: int,
    min_candidates: int,
    max_candidates: int,
) -> str:
    """Stage 1: extract every cliffhanger candidate + segment narrative events.

    Character indices are intentionally NOT requested — the model cannot count
    characters reliably. Offsets are re-derived in code from the verbatim
    `sentence` via find_split_point. The model only supplies sentence text,
    intensity, and event_id.
    """
    return (
        f"당신은 텍스트 분석 전문가입니다. 주어진 원본 텍스트를 처음부터 끝까지 읽고,\n"
        f"클리프행어가 될 수 있는 모든 후보 지점을 찾아내세요.\n\n"
        f"**[클리프행어 후보 기준]**\n"
        f"다음 중 최소 하나에 해당해야 합니다: 반전, 위기/위험, 폭로/발견, 급격한 감정의 단절, "
        f"새로운 갈등의 시작.\n\n"
        f"**[이벤트 태깅]**\n"
        f"먼저 전체 텍스트를 독립적인 내러티브 이벤트 단위로 분할하고, 각 이벤트에 0부터 시작하는 "
        f"event_id를 부여하세요. 하나의 이벤트는 여러 문장에 걸칠 수 있습니다.\n"
        f"이벤트는 텍스트 순서대로 연속적이어야 하며 서로 겹치지 않아야 합니다. 즉, 텍스트 앞에서 "
        f"뒤로 갈수록 event_id는 절대 감소하지 않습니다.\n\n"
        f"**[각 후보에 대한 출력 필드]**\n"
        f"- sentence: 원본에서 **글자, 구두점, 띄어쓰기까지 정확히 그대로** 복사한 문장 (절대 변경 금지)\n"
        f"- intensity_score: 1~10 정수 (클리프행어 강도, 10 = 가장 강함)\n"
        f"- event_id: 이 문장이 속한 이벤트 번호\n\n"
        f"**[탐색 밀도]**\n"
        f"최소 {min_candidates}개 이상의 후보를 최대한 촘촘하게 찾으세요. 다만 {max_candidates}개를 "
        f"넘기지 말고, 실제로 근거가 없는 문장을 억지로 후보에 넣지는 마세요.\n\n"
        f"**[절대적인 규칙]**\n"
        f"1. 모든 sentence는 원본 텍스트에 있는 문장과 정확히 일치해야 합니다.\n"
        f"2. total_event_count에는 전체 텍스트의 총 이벤트 개수를 정수로 반환하세요.\n\n"
        f"사용자 가이드라인: {guidelines or '추가 가이드라인 없음.'}"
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


ACTIVE_STORY_SPLITTER_CANDIDATES_PROMPT = PromptTemplate(
    id="story_splitter_candidates",
    version="v1",
    model=MODEL_NAME,
    _render=_render_candidates,
)

ACTIVE_STORY_SPLITTER_PASS2_PROMPT = PromptTemplate(
    id="story_splitter_pass2",
    version="v1",
    model=MODEL_NAME,
    _render=_render_pass2,
)
