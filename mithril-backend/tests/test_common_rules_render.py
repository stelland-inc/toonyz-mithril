"""#977 FR1-FR4, FR6: with the common-rules gate ON each in-scope template renders the block
once, at the front, with only its stage's rules, and without the stage copies it replaces.

Extended per template as the storyboard and direction-analysis wiring lands.
"""

import pytest

from app.prompts.common_rules import render_common_rules
from app.prompts.story_adaptation import (
    _build_action_script_prompt,
    _build_prompt,
    _build_reasoning_prompt,
)
from types import SimpleNamespace

from app.prompts.expression_dictionary import (
    EXPRESSION_DICTIONARY_LEAD_IN,
    EXPRESSION_ENFORCEMENT_RULE,
)
from app.prompts.storyboard import (
    ACTIVE_STORYBOARD_FREE_FORM_PROMPT,
    ACTIVE_STORYBOARD_SLOT_PROMPT,
    ACTIVE_STORYBOARD_TRAILER_PROMPT,
)
from app.prompts.storyboard_derive import ACTIVE_STORYBOARD_DERIVE_PROMPT
from tests.common_rules_fixtures import (
    _ADAPTED_SCENES,
    DIALOGUE_LINES,
    SOURCE,
    _da_story,
    _da_video,
    _derive,
    _free_form,
    _job,
)


def _animation(common_rules: bool) -> str:
    return _build_prompt(
        SOURCE, "romance", "30초", "", adaptation_mode="animation",
        original_dialogue_lines=DIALOGUE_LINES, common_rules=common_rules,
    )


def _trailer(common_rules: bool) -> str:
    return _build_prompt(
        SOURCE, "romance", "30초", "", adaptation_mode="trailer",
        original_dialogue_lines=DIALOGUE_LINES, common_rules=common_rules,
    )


def _action_script(common_rules: bool) -> str:
    return _build_action_script_prompt(_ADAPTED_SCENES, "문이 닫혔다.", common_rules)


def _reasoning(common_rules: bool) -> str:
    return _build_reasoning_prompt(_ADAPTED_SCENES, common_rules)


STAGE_4 = [
    ("story_adaptation", _animation),
    ("story_adaptation", _trailer),
    ("action_script", _action_script),
    ("reasoning", _reasoning),
]


@pytest.mark.parametrize("stage,render", STAGE_4)
def test_block_is_first_and_appears_once(stage, render):
    block = render_common_rules(stage)
    prompt = render(True)
    assert prompt.startswith(block)
    assert prompt.count(block) == 1
    assert prompt.count("[공통 필수 규칙") == 1


@pytest.mark.parametrize("stage,render", [s for s in STAGE_4 if s[1] is not _animation])
def test_gate_off_has_no_block(stage, render):
    assert "[공통 필수 규칙" not in render(False)


def test_animation_always_renders_the_block():
    """Stage 4 v24: the animation prompt carries the block whatever the gate says."""
    assert _animation(False) == _animation(True)


@pytest.mark.parametrize("stage,render", STAGE_4)
def test_only_the_stage_rules_render(stage, render):
    prompt = render(True)
    # Rules 5-7 (age words, filler, visible body) are not mapped to Stage 4.
    assert "5. 나이를 드러내는" not in prompt
    assert "6. 내용 없는 수식어" not in prompt
    assert "7. 감정은 감정 단어가 아니라" not in prompt


@pytest.mark.parametrize("render", [_trailer])
def test_main_prompt_drops_the_stage_copies(render):
    off, on = render(False), render(True)
    for phrase in (
        "원작에 없는 사건은 절대 창작하지 말 것",
        "원작에 없는\n사건은 절대 창작하지 말 것",
        "등장하지 않는 캐릭터를 임의로 생성하지 마세요",
        "언어 규칙 (반드시 준수)",
        "화자 이름·ID를 대사 앞에 붙이지 마세요",
        "대사 안에 글로서리 ID",
        "화자 접두어와 글로서리 ID",
        "위 dialogue 규칙",
    ):
        assert phrase not in on, phrase
    # The OFF render still carries the copies the golden pins.
    assert "등장하지 않는 캐릭터를 임의로 생성하지 마세요" in off
    assert "언어 규칙 (반드시 준수)" in off


@pytest.mark.parametrize("render", [_trailer])
def test_subtitle_compression_is_gone(render):
    """FR3: no instruction to compress anything into a subtitle line."""
    assert "자막" not in render(True)
    assert "자막 한 줄" in render(False)


def test_animation_has_no_stage_copies_or_subtitle_line():
    prompt = _animation(True)
    assert "자막" not in prompt
    for phrase in ("언어 규칙 (반드시 준수)", "화자 이름·ID를 대사 앞에 붙이지 마세요", "위 dialogue 규칙"):
        assert phrase not in prompt, phrase


@pytest.mark.parametrize("render", [_animation, _trailer])
def test_kept_lines_still_render(render):
    on = render(True)
    assert "한 클립의 dialogue는 한 명의 화자만의 말입니다" in on
    assert "- speaker (선택)" in on
    assert "charactersFeatured: 이 클립에 등장하는 인물의 ID 목록" in on  # ID field list stays
    assert "공통 규칙 2를 지키세요" in on  # original-dialogue block points at rule 2


def test_action_script_stops_asking_for_names():
    off, on = _action_script(False), _action_script(True)
    assert "(NAME)" in off
    assert "(NAME)" not in on
    assert "클립에 없는 사건을 새로 지어내지 마세요" not in on
    assert "같은 언어로 작성하세요" not in on
    assert "- 캐릭터를 문장의 주어로 사용하세요." in on


def test_reasoning_asks_for_an_id():
    """FR6: `primary_focus` is an ID, so `_seed_focus_character` seeds IDs."""
    off, on = _reasoning(False), _reasoning(True)
    assert "가능하면 캐릭터 이름" in off
    assert "가능하면 캐릭터 이름" not in on
    assert "primary_focus: 시청자가 반드시 봐야 할 핵심 대상 (인물이면 C_ ID)" in on


def test_rules_1_to_4_render_with_the_main_prompt():
    prompt = _animation(True)
    for number in ("1. ", "2. ", "3. ", "4. "):
        assert f"\n{number}" in prompt.split("당신은 숏폼")[0]


def test_block_stays_under_the_length_cap():
    """NFR4: ~2,500 Korean characters at the largest (Storyboard)."""
    assert len(render_common_rules("storyboard")) < 2500


# ---------------------------------------------------------------------------
# Storyboard (Stage 5)
# ---------------------------------------------------------------------------

def _sb_free_form_v1(common_rules: bool) -> str:
    return _free_form(common_rules=common_rules)


def _sb_free_form_v2(common_rules: bool) -> str:
    return _free_form(
        common_rules=common_rules, exact_clip_count=2, adapted_mode=True,
        clip_spec_block="CLIP SPECIFICATIONS (follow exactly — do not invent content):",
        translation_mode_instructions="Do not merge or split clips.",
    )


def _sb_trailer(common_rules: bool) -> str:
    return ACTIVE_STORYBOARD_TRAILER_PROMPT.render(
        job=_job(), source_text=SOURCE, exact_clip_count=3, num_trailer_lines=1,
        clips_per_scene=3, trailer_script_text="1. 수완이 병원에 도착한다",
        cinematic_palette_block="", adapted_scenes_block="", rag_storyboard_block_trailer="",
        original_dialogue_lines=DIALOGUE_LINES, common_rules=common_rules,
    )


def _sb_slot(common_rules: bool) -> str:
    return ACTIVE_STORYBOARD_SLOT_PROMPT.render(
        job=_job(), slot=SimpleNamespace(structure_slot="hook"), template_block="",
        rag_block="", prior_context_block="", slot_index=0, total_slots=1,
        source_text=SOURCE, original_dialogue_lines=DIALOGUE_LINES, common_rules=common_rules,
    )


def _sb_derive(common_rules: bool) -> str:
    digest = [{
        "sceneIndex": 0, "clipIndex": 0, "imagePrompt": "C_SUWAN_PRESENT opens the door",
        "attentionDevice": "door handle", "attentionAction": "pushes the door",
        "attentionExpression": "tense eyes", "attentionMood": "dread",
        "backgroundId": "1", "backgroundPrompt": "hospital corridor",
    }]
    return ACTIVE_STORYBOARD_DERIVE_PROMPT.render(clips_digest=digest, common_rules=common_rules)


STORYBOARD_MAIN = [
    _sb_free_form_v1, _sb_free_form_v2, _sb_trailer, _sb_slot,
]
STORYBOARD_ALL = [(("storyboard"), r) for r in STORYBOARD_MAIN] + [("storyboard_derive", _sb_derive)]


@pytest.mark.parametrize("stage,render", STORYBOARD_ALL)
def test_storyboard_block_is_first_and_appears_once(stage, render):
    block = render_common_rules(stage)
    prompt = render(True)
    assert prompt.startswith(block)
    assert prompt.count(block) == 1
    assert prompt.count("[공통 필수 규칙") == 1


@pytest.mark.parametrize("stage,render", STORYBOARD_ALL)
def test_storyboard_gate_off_has_no_block(stage, render):
    assert "[공통 필수 규칙" not in render(False)


def test_storyboard_rules_per_stage():
    main, derive = _sb_free_form_v1(True), _sb_derive(True)
    for number in range(1, 8):
        assert f"{chr(10)}{number}. " in main.split("다음 원본 텍스트")[0]
    head = derive.split("아래는")[0]
    for number in (1, 3, 5):
        assert f"{chr(10)}{number}. " in head
    for number in (2, 4):  # derive writes no dialogue or prose fields
        assert f"{chr(10)}{number}. " not in head


@pytest.mark.parametrize("render", STORYBOARD_MAIN)
def test_storyboard_drops_the_dialogue_copies(render):
    off, on = render(False), render(True)
    for phrase in (
        "화자 이름·ID를 대사 앞에 붙이지 마세요",
        "dialogue·narration에 글로서리 ID",
        "dialogueEn·narrationEn에도 글로서리 ID",
        "위 규칙(화자 접두어 금지",
    ):
        assert phrase in off, phrase
        assert phrase not in on, phrase
    assert "공통 규칙 2를 지키세요" in on  # original-dialogue block points at rule 2


@pytest.mark.parametrize("render", [_sb_trailer, _sb_slot, _sb_free_form_v1])
def test_storyboard_exchange_split_rule_stays(render):
    assert "한 클립의 dialogue는 한 명의 화자만의 말입니다" in render(True)


def test_storyboard_clip_level_mode_still_forbids_no_split_rule():
    """V2 never carried the split bullet; the gate must not add it."""
    assert "한 클립의 dialogue는 한 명의 화자만의 말입니다" not in _sb_free_form_v2(True)
    assert "한 클립의 dialogue는 한 명의 화자만의 말입니다" not in _sb_free_form_v2(False)


@pytest.mark.parametrize("render", STORYBOARD_MAIN)
def test_storyboard_drops_the_vague_reference_item(render):
    off, on = render(False), render(True)
    assert "'two people'" in off
    assert "'two people'" not in on
    assert "Vague terms 금지" not in on and "모호한 표현 금지" not in on
    assert "상대적인 위치(왼쪽/오른쪽)" in on or "상대적 위치(왼쪽/오른쪽)" in on or "왼쪽/오른쪽 위치" in on  # position wording stays


@pytest.mark.parametrize("render", STORYBOARD_MAIN)
def test_storyboard_expression_sentence_becomes_a_lead_in(render):
    off, on = render(False), render(True)
    assert EXPRESSION_ENFORCEMENT_RULE in off
    assert EXPRESSION_ENFORCEMENT_RULE not in on
    assert EXPRESSION_DICTIONARY_LEAD_IN in on
    assert "| Korean keywords | Visual descriptor | Lighting/color cue |" in on  # table stays


def test_free_form_keeps_the_headline_only():
    off, on = _sb_free_form_v1(False), _sb_free_form_v1(True)
    assert "[CRITICAL: 절대 창작 금지]**: 대사(dialogue)는 반드시" in off
    assert "[CRITICAL: 절대 창작 금지]**: 공통 규칙 2를 따르고" in on
    assert "토씨 하나 틀리지 않고" not in on
    # Field-specific instruction rule 2 doesn't cover: leave dialogue empty when there is none.
    assert "원본 텍스트에 캐릭터의 대사가 있는 경우에만 이 필드를 채우십시오" in on


def test_derive_drops_the_no_invention_line():
    off, on = _sb_derive(False), _sb_derive(True)
    assert "새로 지어내지 마십시오" in off
    assert "새로 지어내지 마십시오" not in on
    assert "imagePrompt의 사실관계를 절대 모순시키지 마십시오" in on  # rest of the bullet list stays


@pytest.mark.parametrize("stage,render", STORYBOARD_ALL)
def test_storyboard_rule_3_uses_the_default_slot(stage, render):
    prompt = render(True)
    assert "imagePrompt* 안에서는 인물을 C_ ID로, 철자 그대로 쓰세요" in prompt


# ---------------------------------------------------------------------------
# Direction Analysis (Stages 9 and 10)
# ---------------------------------------------------------------------------

def _da_story_render(common_rules: bool) -> str:
    return _da_story(common_rules)


def _da_video_render(common_rules: bool) -> str:
    return _da_video(roster=True, common_rules=common_rules)


def _da_video_no_roster(common_rules: bool) -> str:
    return _da_video(roster=False, common_rules=common_rules)


DA_ALL = [
    ("da_story", _da_story_render),
    ("da_video", _da_video_render),
    ("da_video", _da_video_no_roster),
]


@pytest.mark.parametrize("stage,render", DA_ALL)
def test_da_block_is_first_and_appears_once(stage, render):
    block = render_common_rules(stage)
    prompt = render(True)
    assert prompt.startswith(block)
    assert prompt.count(block) == 1
    assert prompt.count("[공통 필수 규칙") == 1


@pytest.mark.parametrize("stage,render", DA_ALL)
def test_da_gate_off_has_no_block(stage, render):
    assert "[공통 필수 규칙" not in render(False)


@pytest.mark.parametrize("stage,render", DA_ALL)
def test_da_rules_1_3_4_5_6_7_render_and_2_does_not(stage, render):
    head = render(True).split("당신은")[0]
    for number in (1, 3, 4, 5, 6, 7):
        assert f"{chr(10)}{number}. " in head
    assert f"{chr(10)}2. " not in head  # DA writes no dialogue


@pytest.mark.parametrize("stage,render", DA_ALL)
def test_da_drops_the_stage_rules_sections(stage, render):
    off, on = render(False), render(True)
    for phrase in ("## 표현 규칙", "## Age-Blind Labeling (CRITICAL)", "## Antislop Banlist"):
        assert phrase in off, phrase
        assert phrase not in on, phrase
    # The lists reach the model once, through rules 5 and 6.
    assert off.count("EN banned words:") == 1
    assert on.count("EN banned words:") == 1
    assert on.count("EN banned:") == 1


@pytest.mark.parametrize("render", [_da_video_render, _da_video_no_roster])
def test_da_video_keeps_a_stillness_line_with_the_hold_exception(render):
    off, on = render(False), render(True)
    assert "## 정지 표현" not in off
    assert "## 정지 표현" in on
    assert "camera holds fixed while [micro-action]" in on.split("## 정지 표현")[1].split("\n\n")[1]
    # Every stillness term is stated once, in this section only (not in rule 6).
    for term in ("still shot", "static shot", "motionless", "frozen frame", "정지 화면", "가만히", "고정된 장면"):
        assert on.count(term) == 1, term


@pytest.mark.parametrize("render", [_da_story_render, *STORYBOARD_MAIN, _sb_derive])
def test_no_stillness_ban_outside_the_da_video_pass(render):
    on = render(True)
    for term in ("still shot", "static shot", "frozen frame", "고정된 장면"):
        assert term not in on, term


def test_da_video_back_references_point_at_the_common_rules():
    off, on = _da_video_render(False), _da_video_render(True)
    for gone in (
        "위 Age-Blind Labeling / Antislop Banlist / HARD RULES",
        "Age-Blind Labeling / Antislop Banlist / HARD RULES(대사·SFX·BGM 내용 금지, 캐릭터 이름 금지",
        "Age-Blind Labeling, Antislop Banlist는 그대로 적용됩니다",
    ):
        assert gone in off, gone
        assert gone not in on, gone
        assert "Age-Blind" not in on.split("[공통 필수 규칙")[1].split("당신은")[1]
    assert "공통 규칙(3·5·6번 포함)과 HARD RULES" in on
    assert "공통 규칙과 HARD RULES(대사·SFX·BGM 내용 금지, 줄거리 요약 금지)" in on
    assert "공통 규칙 5·6번은 그대로 적용됩니다" in on


def test_da_video_without_roster_has_no_roster_text_either_way():
    assert "등장인물 로스터" not in _da_video_no_roster(True)
    assert "등장인물 로스터" in _da_video_render(True)


@pytest.mark.parametrize("stage,render", DA_ALL)
def test_da_rule_3_uses_the_default_slot(stage, render):
    from app.prompts.common_rules import DEFAULT_CHARACTER_SLOT

    assert DEFAULT_CHARACTER_SLOT[stage] in render(True)


def test_da_video_rule_3_slot_keeps_bare_ids_out_of_narrative_fields():
    prompt = _da_video_render(True)
    assert "맨 ID가 아니라 외형·역할로 묘사하세요" in prompt
    assert "beats[].action에서는 로스터 규칙을 따르세요" in prompt


def test_da_block_fits_the_length_cap():
    assert len(render_common_rules("da_story")) < 2500
    assert len(render_common_rules("da_video")) < 2500
