"""Series Video Guide prompt + schema (issue #702, spec Part A).

Pure string/schema builder — no I/O, no job/credits coupling. Mirrors
`_build_global_context_prompt` (app/prompts/story_adaptation.py) one level
broader: instead of inferring genre/tech_level/visual_theme once per
adaptation, this infers the whole series' directing identity once and freezes
it as `app.core.series_video_guide.normalize_guide_output` output.

Gemini structured `response_schema` does not support arbitrary-keyed objects,
so `characterDirectingNotes` (A.1: `{<characterId>: string}`) is NOT emitted
directly. It is requested as an ARRAY of `{character_id, note}` objects —
the same shape glossary `variants` use (`id`, `description`) in
`app.workers.handlers.id_converter_generation`) — and converted to a dict in
`app.core.series_video_guide._character_notes_to_dict` after the call
returns.
"""

from app.prompts.base import PromptTemplate

MAX_GUIDE_MOTIFS = 6
MAX_GUIDE_PROHIBITIONS = 8
MAX_GUIDE_CHARACTER_NOTES = 10

# Which guide fields each consumer reads (#703 Part 1). Deliberately NOT
# "everything everywhere": the block enters every prompt of that stage, and a
# stage that cannot act on a field only pays tokens for it.
#   storyboard        -> composition/visual identity; per-character notes are
#                        DirectionAnalysis's business, not the storyboard's
#   direction_analysis -> per-clip camera/motion; worldTone and motifs are
#                        already baked into the imagePrompt it reads
STORYBOARD_GUIDE_FIELDS = (
    "directingPhilosophy", "worldTone", "recurringVisualMotifs", "prohibitions",
)
DIRECTION_ANALYSIS_GUIDE_FIELDS = (
    "directingPhilosophy", "characterDirectingNotes", "prohibitions",
)
ALL_GUIDE_FIELDS = (
    "directingPhilosophy", "worldTone", "recurringVisualMotifs",
    "characterDirectingNotes", "prohibitions",
)


def build_series_guide_block(
    guide: dict | None,
    fields: tuple[str, ...] = ALL_GUIDE_FIELDS,
    header: str = (
        "[시리즈 연출 가이드 (고정, 회차 전체 공통)] 이 시리즈는 아래 연출 정체성을 "
        "따릅니다. 여기서 벗어나면 안 됩니다."
    ),
) -> str:
    """Render the frozen guide as a read-only constraint block (#703 Part 1).

    **Fail-open by construction**: an absent/empty guide, or one whose selected
    fields are all empty, renders "" — so the consuming prompt is byte-identical
    to what it is today. That is what lets every injection site be added without
    a separate "guide off" code path.

    `fields` picks which guide fields this consumer reads (see the
    `*_GUIDE_FIELDS` tuples above). Lists are truncated because the block enters
    every prompt of the stage and an unbounded motif/prohibition list would
    crowd out the scene it is meant to be background for.

    `characterDirectingNotes` lookup is fail-open per-character by nature: the
    block lists only the characters the frozen guide happens to know, and a
    character introduced by a later manuscript in a serialized series simply
    gets no note rather than a wrong one.
    """
    if not guide:
        return ""

    philosophy = (guide.get("directingPhilosophy") or "").strip()
    world_tone = (guide.get("worldTone") or "").strip()
    motifs = [str(m).strip() for m in (guide.get("recurringVisualMotifs") or []) if m]
    prohibitions = [str(p).strip() for p in (guide.get("prohibitions") or []) if p]
    character_notes = guide.get("characterDirectingNotes") or {}

    lines: list[str] = []
    if "directingPhilosophy" in fields and philosophy:
        lines.append(f"- 연출 철학: {philosophy}")
    if "worldTone" in fields and world_tone:
        lines.append(f"- 세계관 톤: {world_tone}")
    if "recurringVisualMotifs" in fields and motifs:
        lines.append("- 반복 비주얼 모티프: " + "; ".join(motifs[:MAX_GUIDE_MOTIFS]))
    if "characterDirectingNotes" in fields and character_notes:
        note_items = list(character_notes.items())[:MAX_GUIDE_CHARACTER_NOTES]
        rendered = "; ".join(f"{char_id}: {note}" for char_id, note in note_items)
        lines.append(f"- 인물별 연출 노트: {rendered}")
    if "prohibitions" in fields and prohibitions:
        lines.append(
            "- 금지 사항 (반드시 준수): "
            + "; ".join(prohibitions[:MAX_GUIDE_PROHIBITIONS])
        )

    if not lines:
        return ""
    return "\n".join([header, *lines])


def _build_series_guide_constraints_line(guide: dict | None) -> str:
    """StoryAdaptation's variant (#702, A.6) — the whole guide, prefixed with a
    newline so it appends cleanly to `_build_global_constraints_line`'s output."""
    block = build_series_guide_block(
        guide,
        header=(
            "[시리즈 연출 가이드 (고정, 회차 전체 공통)] 이 시리즈는 아래 연출 정체성을 "
            "따릅니다. 각 씬의 각색은 여기서 벗어나면 안 됩니다."
        ),
    )
    return f"\n{block}" if block else ""


def build_storyboard_series_guide_block(guide: dict | None) -> str:
    """Storyboard's variant (#703 Part 1) — trailing blank lines so it drops into
    the free-form prompt's `{...}` slot without collapsing the surrounding
    sections, and "" when there is no guide (no stray whitespace either)."""
    block = build_series_guide_block(guide, fields=STORYBOARD_GUIDE_FIELDS)
    return f"{block}\n\n" if block else ""


SERIES_VIDEO_GUIDE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "series_title": {"type": "STRING"},
        "genre": {"type": "STRING"},
        "directing_philosophy": {"type": "STRING"},
        "world_tone": {"type": "STRING"},
        "recurring_visual_motifs": {
            "type": "ARRAY",
            "items": {"type": "STRING"},
        },
        "character_directing_notes": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "character_id": {"type": "STRING"},
                    "note": {"type": "STRING"},
                },
                "required": ["character_id", "note"],
            },
        },
        "prohibitions": {
            "type": "ARRAY",
            "items": {"type": "STRING"},
        },
    },
    "required": [
        "series_title",
        "genre",
        "directing_philosophy",
        "world_tone",
        "recurring_visual_motifs",
        "prohibitions",
    ],
}


def _build_series_video_guide_prompt(
    glossary_summary: str,
    episode_samples: str,
    genre_hint: str | None,
) -> str:
    """One Gemini call over the glossary + one prose slice per episode.

    The glossary already compresses the whole manuscript into structured
    entities, so the sampled prose only has to supply register and rhythm —
    the glossary summary carries most of the weight here (A.2).

    Banned-word discipline is what makes this usable downstream: the model is
    explicitly told to avoid vague adjectives ("cinematic", "epic",
    "majestic") in favor of concrete equipment/technique language, because a
    banlist linter (`app.core.series_video_guide.lint_banned_terms`) rejects
    vague filler on the two prose fields.
    """
    genre_hint_line = f"\n작가/제출 시점 장르 힌트: {genre_hint}" if genre_hint else ""

    return f"""당신은 시리즈 전체를 총괄하는 프로덕션 디렉터입니다. 아래 등장인물 글로서리와
회차별 텍스트 샘플을 훑어보고, 이 시리즈 전체에 일관되게 적용될 "연출 정체성"을 한 번만
판단하세요. 이 결과는 이후 모든 회차/씬/클립에 고정된 제약으로 주입되므로, 특정 장면이
아니라 시리즈 전체를 기준으로 판단해야 합니다.

**중요 — 형용사 금지, 장비/기법 언어만 사용**:
"cinematic", "epic", "majestic", "황홀한", "장엄한" 같은 막연한 형용사는 절대 쓰지
마세요. 대신 카메라 홀드 길이, 렌즈 선택, 편집 리듬, 블로킹 같은 구체적이고 검증 가능한
장비/기법 언어로 서술하세요.
예시 (directing_philosophy): "감정적 대치 장면에서는 길고 절제된 홀드를 유지하다가,
폭력이나 배신의 순간에 갑작스러운 핸드헬드로 전환한다."
예시 (world_tone): "제국풍의, 금박을 두른, 차가운 세계관 — 웅장함은 축하가 아니라
고립을 강조하는 데 쓰인다."

각 필드:
- series_title: 시리즈 제목 (알 수 없으면 빈 문자열)
- genre: 이 시리즈의 장르를 자유 텍스트로 (예: "복수/회귀 멜로드라마")
- directing_philosophy: 위 예시처럼 장비/기법 언어로 쓴 한 단락. 형용사 나열 금지.
- world_tone: 한두 문장으로 세계관의 톤.
- recurring_visual_motifs: 시리즈 전체에서 반복되는 비주얼 모티프 목록 (예: "왕관/왕좌는
  승리가 아니라 상실과 연결된다")
- character_directing_notes: 주요 등장인물별 연출 노트. 반드시 아래 글로서리에 있는
  character_id를 그대로 사용하세요 (이름이 아니라 ID). 등장인물마다 하나의 항목.
- prohibitions: 이 시리즈에서 하지 말아야 할 것을 부정형/체크 가능한 제약으로
  나열하세요 (예: "일반적인 epic/majestic 형용사 금지", "동기 없는 슬로우모션 금지").
  긍정형 지시("~답게 연출하라")가 아니라 검증 가능한 부정형 제약이어야 합니다.{genre_hint_line}

등장인물 글로서리 (character_id: 이름 (유형/역할) — 설명):
{glossary_summary or "(글로서리 없음)"}

회차별 텍스트 샘플 (전체 스토리를 대표하도록 회차마다 발췌됨):
{episode_samples or "(샘플 없음)"}

위 기준에 따라 JSON으로 출력하세요."""


ACTIVE_SERIES_VIDEO_GUIDE_PROMPT = PromptTemplate(
    id="series_video_guide",
    version="v1",
    model="",  # model is chosen at runtime via settings.story_adaptation_reasoning_llm_model
    _render=_build_series_video_guide_prompt,
)
