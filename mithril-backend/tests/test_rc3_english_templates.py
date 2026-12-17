"""#1122 D3: the English language block is a twin of the Korean one, and the Korean one did not move."""

import inspect
import re

import pytest

from app.prompts import rc3_language as lang
from app.prompts.registry import _BASE_TEMPLATES, ALL_PROMPT_TEMPLATES, ENGLISH_TEMPLATES

# The text of RC3_LANGUAGE_RULES before #1122.
KOREAN_BEFORE = {
    'story': (
        '## 출력 언어 규칙\n'
        '- 출력의 모든 자유 서술 필드는 한국어로 작성한다. 영어 단어나 영어 문장으로 쓰지 않는다. (`entities[].display_name`, `entities[].facts`, `events[].cause`, `events[].result`, `events[].knowledge_state`, `locations[].facts`, `unknowns[]`)\n'
        '- `issues[].message`는 한국어로 작성한다.\n'
        '- 인물·장소·사물의 고유명사와, 큰따옴표 등으로 묶인 대사·화면 속 글자는 원문 표기 그대로 둔다. 번역하거나 바꾸지 않는다.'
    ),
    'adaptation': (
        '## 출력 언어 규칙\n'
        '- 출력의 모든 자유 서술 필드는 한국어로 작성한다. 영어 단어나 영어 문장으로 쓰지 않는다. (`scenes[].beats[].text`, `scenes[].purpose`, `scenes[].time_context`, `adaptation_changes[].reason`)\n'
        '- `issues[].message`는 한국어로 작성한다.\n'
        '- 인물·장소·사물의 고유명사와, 큰따옴표 등으로 묶인 대사·화면 속 글자는 원문 표기 그대로 둔다. 번역하거나 바꾸지 않는다.'
    ),
    'direction': (
        '## 출력 언어 규칙\n'
        '- 출력의 모든 자유 서술 필드는 한국어로 작성한다. 영어 단어나 영어 문장으로 쓰지 않는다. (`shots[].composition`, `shots[].focus`, `shots[].purpose`, `shots[].camera_movement`, `shots[].entry_state`, `shots[].exit_state`, `shots[].audio_intent`, `shots[].acting[].instruction`)\n'
        '- `issues[].message`는 한국어로 작성한다.\n'
        '- 인물·장소·사물의 고유명사와, 큰따옴표 등으로 묶인 대사·화면 속 글자는 원문 표기 그대로 둔다. 번역하거나 바꾸지 않는다.'
    ),
    'storyboard': (
        '## 출력 언어 규칙\n'
        '- `frames[].start_state`와 `frames[].visual_instruction`은 값 전체를 영어로 작성한다. 샷 종류 같은 앞머리만 영어로 쓰고 나머지를 한국어로 쓰지 않는다. 이 두 필드는 이미지 생성 모델에 그대로 전달된다.\n'
        '- `issues[].message`는 한국어로 작성한다.\n'
        '- 인물·장소·사물의 고유명사와, 큰따옴표 등으로 묶인 대사·화면 속 글자는 원문 표기 그대로 둔다. 번역하거나 바꾸지 않는다.'
    ),
    'video_request': (
        '## 출력 언어 규칙\n'
        '- `jobs[].provider_prompt`는 값 전체를 영어로 작성한다. 이 필드는 영상 생성 모델에 그대로 전달된다.\n'
        '- `issues[].message`는 한국어로 작성한다.\n'
        '- 인물·장소·사물의 고유명사와, 큰따옴표 등으로 묶인 대사·화면 속 글자는 원문 표기 그대로 둔다. 번역하거나 바꾸지 않는다.'
    ),
    'semantic_review': (
        '## 출력 언어 규칙\n'
        '- 출력의 모든 자유 서술 필드는 한국어로 작성한다. 영어 단어나 영어 문장으로 쓰지 않는다. (`findings[].observation`, `findings[].suggested_fix`, `unverified_items[]`)\n'
        '- `issues[].message`는 한국어로 작성한다.\n'
        '- 인물·장소·사물의 고유명사와, 큰따옴표 등으로 묶인 대사·화면 속 글자는 원문 표기 그대로 둔다. 번역하거나 바꾸지 않는다.'
    ),
}


def test_korean_blocks_are_unchanged():
    assert lang.RC3_LANGUAGE_RULES == KOREAN_BEFORE


@pytest.mark.parametrize("stage", KOREAN_BEFORE)
def test_english_block_twins_the_korean_one(stage):
    korean = lang.language_lines(stage).split("\n")
    english = lang.language_lines_en(stage).split("\n")
    fields = re.compile(r"`[^`]+`")
    assert fields.findall("\n".join(english)) == fields.findall("\n".join(korean))
    assert english[0] == korean[0]  # header
    assert english[-1] == korean[-1]  # names and quoted text stay as written
    assert english[2] == korean[2].replace("한국어로", "영어로")  # issues[].message
    if stage in (lang.STORYBOARD, lang.VIDEO_REQUEST):
        assert english[1] == korean[1]
    else:
        assert "영어로 작성한다" in english[1] and "한국어로" not in english[1]


@pytest.mark.parametrize("stage", KOREAN_BEFORE)
def test_stage_of_block(stage):
    assert lang.stage_of_block("앞\n\n" + lang.language_lines(stage) + "\n\n뒤") == stage
    assert lang.stage_of_block(lang.language_lines_en(stage)) is None


def test_stage_of_block_refuses_two_blocks():
    story = lang.language_lines(lang.STORY)
    with pytest.raises(ValueError):
        lang.stage_of_block(story + story)
    with pytest.raises(ValueError):
        lang.stage_of_block(story + lang.language_lines(lang.DIRECTION))


def _has_korean_block(template) -> bool:
    if inspect.signature(template._render).parameters:
        return False
    return any(block in template.render() for block in lang.RC3_LANGUAGE_RULES.values())


def test_every_template_with_a_korean_block_has_an_english_sibling():
    """R4: walks the registry, so a new RC3 template with the block gets a sibling or fails here."""
    carrying = {t.id for t in _BASE_TEMPLATES if _has_korean_block(t)}
    assert carrying == set(ENGLISH_TEMPLATES)
    # 61 on sandbox; 73 after the 2026-12-16 sandbox sync: integration's twelve hands-off door-block templates
    # (rc3_door_hands_off_enabled, off) carry the block, so each gets its English sibling. 75 with Stream B's two 02
    # templates with the narrative plan block (rc4_narrative_plan_enabled, off).
    assert len(carrying) == 75
    registered = {t.id for t in ALL_PROMPT_TEMPLATES}
    assert {f"{base}_en" for base in carrying} <= registered


def test_no_template_with_arguments_carries_the_block():
    """The siblings skip templates that render from arguments, so none of them may hold the block in its source."""
    for template in _BASE_TEMPLATES:
        if inspect.signature(template._render).parameters:
            assert "language_lines" not in inspect.getsource(template._render), template.id


@pytest.mark.parametrize("base_id", ENGLISH_TEMPLATES)
def test_sibling_is_the_base_with_the_english_block_last(base_id):
    """R5."""
    base = next(t for t in _BASE_TEMPLATES if t.id == base_id)
    sibling = ENGLISH_TEMPLATES[base_id]
    stage = lang.stage_of_block(base.render())
    english_block = lang.language_lines_en(stage)
    rendered = sibling.render()

    assert (sibling.id, sibling.version, sibling.model) == (f"{base.id}_en", f"{base.version}-en", base.model)
    assert rendered == base.render().replace("\n\n" + lang.language_lines(stage), "") + "\n\n" + english_block
    assert rendered.count(english_block) == 1
    body = rendered.removesuffix(english_block)
    for block in lang.RC3_LANGUAGE_RULES.values():
        for line in block.split("\n"):
            assert line not in body
