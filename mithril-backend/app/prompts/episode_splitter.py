"""Gate 2 — web-novel episode splitting prompts (#679).

Pure prompt builders + schemas, no I/O. Korean, matching the rest of the
StorySplitter stage (`prompts/story_splitter.py`).

Two prompts:
  * `ACTIVE_EPISODE_SPLIT_PROMPT` — read one reading-sized batch, decide how
    many episodes it contains, and mark a verbatim cliffhanger at each episode
    end. The episode COUNT is the model's decision; nothing in the prompt tells
    it a number.
  * `ACTIVE_EPISODE_BATCH_SUMMARY_PROMPT` — condense the end of a batch (event
    + characters so far) so batch N+1 starts with continuity instead of amnesia.

Character indices are never requested: models cannot count characters. The
model returns only the verbatim cliffhanger sentence; `core/episode_splitting.
resolve_episodes` derives every index in code.
"""

from app.prompts.base import PromptTemplate

MODEL_NAME = "gemini-3.8-flash"


def _render_episode_split(
    guidelines: str,
    min_chars: int,
    max_chars: int,
    next_episode_number: int,
    previous_summary: str,
    is_final_batch: bool,
) -> str:
    continuation = (
        (
            f"\n**[이전 회차 요약 — 연재 연속성]**\n"
            f"아래는 지금까지의 전개와 직전 배치가 끝난 지점입니다. 이번 배치는 이 지점 "
            f"바로 다음부터 이어집니다. 이야기를 처음부터 다시 시작하지 마세요.\n"
            f"---\n{previous_summary}\n---\n"
        )
        if previous_summary
        else ""
    )

    tail_rule = (
        "이번 배치가 원고의 마지막 부분입니다. 남는 분량이 한 회차에 못 미치면 "
        "마지막 클리프행어를 억지로 만들지 말고 그 앞에서 끊으세요."
        if is_final_batch
        else "이번 배치의 마지막 부분에 한 회차에 못 미치는 분량이 남으면, 그 부분은 "
        "다음 배치로 넘깁니다. 남는 분량을 억지로 한 회차로 만들지 마세요."
    )

    return (
        f"당신은 웹소설 연재 편집자입니다. 주어진 원고를 처음부터 끝까지 읽고, "
        f"이 원고가 몇 회차로 나뉘어야 하는지 **당신이 직접 판단**하세요.\n\n"
        f"**[가장 중요한 원칙]**\n"
        f"회차 수는 미리 정해져 있지 않습니다. 분량을 기계적으로 균등 분할하지 마세요. "
        f"한 회차는 '작은 사건 하나가 마무리되고, 다음 회차를 읽고 싶게 만드는 "
        f"클리프행어가 걸리는 지점'에서 끝납니다.\n\n"
        f"**[회차 분량 기준]**\n"
        f"한 회차는 대략 {min_chars}~{max_chars}자입니다. 이것은 목표 범위이지 "
        f"절대 규칙이 아닙니다. 사건의 마무리와 클리프행어가 우선이며, 분량은 그 다음입니다.\n\n"
        f"**[클리프행어 기준]**\n"
        f"다음 중 최소 하나에 해당해야 합니다: 반전, 위기/위험, 폭로/발견, "
        f"급격한 감정의 단절, 새로운 갈등의 시작.\n"
        f"cliffhanger_sentence는 그 회차의 **마지막 문장**이어야 합니다.\n\n"
        f"**[연재 번호]**\n"
        f"이번 배치의 첫 회차 번호는 {next_episode_number}입니다. 이후 회차는 1씩 "
        f"증가시키세요. 절대 1부터 다시 시작하지 마세요.\n"
        f"{continuation}\n"
        f"**[각 회차에 대한 출력 필드]**\n"
        f"- episode_number: 회차 번호 ({next_episode_number}부터 1씩 증가)\n"
        f"- cliffhanger_sentence: 회차의 마지막 문장을 원본에서 **글자, 구두점, "
        f"띄어쓰기까지 정확히 그대로** 복사 (요약/수정/번역 절대 금지)\n"
        f"- reason: 왜 이 지점이 회차의 끝으로 적절한지 한국어로 간결하게 설명\n\n"
        f"**[절대적인 규칙]**\n"
        f"1. cliffhanger_sentence는 원본 텍스트에 있는 문장과 정확히 일치해야 합니다. "
        f"일치하지 않으면 그 회차는 버려집니다.\n"
        f"2. 회차는 원고 순서대로 나열하며, 앞 회차의 끝보다 앞선 문장을 뒤 회차의 "
        f"클리프행어로 쓸 수 없습니다.\n"
        f"3. {tail_rule}\n"
        f"4. 글자 수(인덱스)를 직접 세지 마세요. 문장만 정확히 인용하면 됩니다.\n\n"
        f"사용자 가이드라인: {guidelines or '추가 가이드라인 없음.'}"
    )


def _render_batch_summary(previous_summary: str) -> str:
    carry = (
        f"\n지금까지의 요약:\n---\n{previous_summary}\n---\n"
        if previous_summary
        else ""
    )
    return (
        f"당신은 웹소설 연재 편집자입니다. 다음 배치를 읽을 때 필요한 최소한의 "
        f"연속성 정보를 정리하세요.{carry}\n"
        f"**[출력 필드]**\n"
        f"- summary: 이 배치가 끝나는 시점의 상황 요약. 마지막에 어떤 사건이 "
        f"어디까지 진행됐는지, 지금 무엇이 미해결로 남았는지 400자 이내 한국어로.\n"
        f"- characters: 지금까지 등장한 주요 인물 이름 목록 (최대 12명).\n\n"
        f"줄거리 전체를 다시 쓰지 말고, 다음 배치를 이어 읽는 데 꼭 필요한 것만 남기세요."
    )


EPISODE_SPLIT_RESPONSE_SCHEMA: dict = {
    "type": "OBJECT",
    "properties": {
        "episodes": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "episode_number": {"type": "INTEGER"},
                    "cliffhanger_sentence": {
                        "type": "STRING",
                        "description": "Exact verbatim last sentence of the episode.",
                    },
                    "reason": {"type": "STRING"},
                },
                "required": ["episode_number", "cliffhanger_sentence", "reason"],
            },
        },
    },
    "required": ["episodes"],
}


BATCH_SUMMARY_RESPONSE_SCHEMA: dict = {
    "type": "OBJECT",
    "properties": {
        "summary": {"type": "STRING"},
        "characters": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": ["summary", "characters"],
}


ACTIVE_EPISODE_SPLIT_PROMPT = PromptTemplate(
    id="episode_split",
    version="v1",
    model=MODEL_NAME,
    _render=_render_episode_split,
)

ACTIVE_EPISODE_BATCH_SUMMARY_PROMPT = PromptTemplate(
    id="episode_batch_summary",
    version="v1",
    model=MODEL_NAME,
    _render=_render_batch_summary,
)
