"""RC3 output language rule (#1010): which language each output field is written in.

The RC3 package prompts name no output language, so the model picks one per run. This block is
Mithril's own rule, appended after the package text (the package files stay byte-identical, see
`SHA256SUMS.txt`). It is written in Korean to match the package. When an RC3 release ships its
own rule, this module is removed and the templates are bumped again (spec D10).

Field table (spec D1): English for the three fields that reach a provider (`start_state`,
`visual_instruction`, `provider_prompt`); Korean for every other free-text field, including
`issues[].message`. Names and quoted dialogue / on-screen text stay as written in the source.

Pure: no I/O.
"""

from __future__ import annotations

STORY = "story"
ADAPTATION = "adaptation"
DIRECTION = "direction"
STORYBOARD = "storyboard"
VIDEO_REQUEST = "video_request"
SEMANTIC_REVIEW = "semantic_review"

_HEADER = "## 출력 언어 규칙"

_KOREAN_ALL = (
    "- 출력의 모든 자유 서술 필드는 한국어로 작성한다. 영어 단어나 영어 문장으로 쓰지 않는다."
)
_ISSUES_KO = "- `issues[].message`는 한국어로 작성한다."
_KEEP = (
    "- 인물·장소·사물의 고유명사와, 큰따옴표 등으로 묶인 대사·화면 속 글자는 원문 표기 그대로 둔다. "
    "번역하거나 바꾸지 않는다."
)

_BY_STAGE: dict[str, tuple[str, ...]] = {
    STORY: (
        _KOREAN_ALL
        + " (`entities[].display_name`, `entities[].facts`, `events[].cause`, `events[].result`, "
        "`events[].knowledge_state`, `locations[].facts`, `unknowns[]`)",
        _ISSUES_KO,
        _KEEP,
    ),
    ADAPTATION: (
        _KOREAN_ALL
        + " (`scenes[].beats[].text`, `scenes[].purpose`, `scenes[].time_context`, "
        "`adaptation_changes[].reason`)",
        _ISSUES_KO,
        _KEEP,
    ),
    DIRECTION: (
        _KOREAN_ALL
        + " (`shots[].composition`, `shots[].focus`, `shots[].purpose`, `shots[].camera_movement`, "
        "`shots[].entry_state`, `shots[].exit_state`, `shots[].audio_intent`, "
        "`shots[].acting[].instruction`)",
        _ISSUES_KO,
        _KEEP,
    ),
    STORYBOARD: (
        "- `frames[].start_state`와 `frames[].visual_instruction`은 값 전체를 영어로 작성한다. "
        "샷 종류 같은 앞머리만 영어로 쓰고 나머지를 한국어로 쓰지 않는다. 이 두 필드는 이미지 생성 모델에 "
        "그대로 전달된다.",
        _ISSUES_KO,
        _KEEP,
    ),
    VIDEO_REQUEST: (
        "- `jobs[].provider_prompt`는 값 전체를 영어로 작성한다. 이 필드는 영상 생성 모델에 그대로 "
        "전달된다.",
        _ISSUES_KO,
        _KEEP,
    ),
    SEMANTIC_REVIEW: (
        _KOREAN_ALL
        + " (`findings[].observation`, `findings[].suggested_fix`, `unverified_items[]`)",
        _ISSUES_KO,
        _KEEP,
    ),
}

RC3_LANGUAGE_RULES: dict[str, str] = {
    stage: _HEADER + "\n" + "\n".join(lines) for stage, lines in _BY_STAGE.items()
}


def language_lines(stage: str) -> str:
    """The language block for one stage. Raises KeyError for an unknown stage."""
    return RC3_LANGUAGE_RULES[stage]
