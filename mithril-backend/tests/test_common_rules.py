"""#977 child 2: the common rules module and the list move. No template uses it yet."""

import pytest

from app.prompts import common_rules as cr
from app.prompts import direction_analysis as da

# Copies of the pre-#977 lists. The QA linters read these in order, so a reorder is a change.
_AGE_EN = [
    "teenager", "teen", "young", "youth", "minor", "child", "boy", "girl",
    "adolescent", "juvenile", "underage", "youthful", "young-looking", "childlike",
]
_AGE_KO = [
    "10대", "청소년", "어린", "미성년", "소년", "소녀", "아이", "어린이",
    "어린아이", "유년", "어려 보이는", "아이 같은",
]
_ANTISLOP_EN = [
    "ethereal", "haunting", "mesmerizing", "surreal", "breathtaking", "stunning",
    "majestic", "epic", "transcendent", "luminous", "enchanting", "captivating",
    "vibrant", "dreamlike", "cinematic (as filler)", "beautiful", "gorgeous",
    "incredible", "amazing", "magical", "mystical", "otherworldly", "still shot",
    "static shot", "motionless", "frozen frame",
]
_ANTISLOP_KO = [
    "황홀한", "몽환적인", "신비로운", "눈부신", "장엄한", "환상적인", "매혹적인",
    "숨막히는", "경이로운", "황홀하다", "눈부시다", "아름답다 (감탄 형용사)",
    "전율하는", "경외로운", "정지 화면", "가만히", "고정된 장면",
]


def test_reexported_lists_equal_old_values_in_order():
    assert da.AGE_BLIND_EN == _AGE_EN
    assert da.AGE_BLIND_KO == _AGE_KO
    assert da.ANTISLOP_EN == _ANTISLOP_EN
    assert da.ANTISLOP_KO == _ANTISLOP_KO
    assert da.ANTISLOP_STILLNESS_TERMS_EN == frozenset(
        {"still shot", "static shot", "motionless", "frozen frame"}
    )
    assert da.ANTISLOP_STILLNESS_TERMS_KO == frozenset({"정지 화면", "가만히", "고정된 장면"})


def test_rule_6_bans_filler_only_not_stillness():
    # Stillness is a video-direction rule; it stays in the DA video pass (#977 spec §5.2).
    for term in cr.STILLNESS_WORDS_EN + cr.STILLNESS_WORDS_KO:
        assert term not in cr.FILLER_WORDS_EN + cr.FILLER_WORDS_KO
        assert term not in cr.RULE_6_NO_FILLER
    assert cr.STILLNESS_EN_EXCEPTION_NOTE not in cr.RULE_6_NO_FILLER
    assert da.ANTISLOP_EN == cr.FILLER_WORDS_EN + cr.STILLNESS_WORDS_EN
    assert da.ANTISLOP_KO == cr.FILLER_WORDS_KO + cr.STILLNESS_WORDS_KO


def test_prompt_lines_unchanged():
    assert da._AGE_BLIND_LINE == (
        f"EN banned words: {', '.join(_AGE_EN)}\nKO banned words: {', '.join(_AGE_KO)}"
    )
    assert da._ANTISLOP_LINE == (
        f"EN banned: {', '.join(_ANTISLOP_EN)} {cr.STILLNESS_EN_EXCEPTION_NOTE}\n"
        f"KO banned: {', '.join(_ANTISLOP_KO)} {cr.STILLNESS_KO_EXCEPTION_NOTE}"
    )


@pytest.mark.parametrize("stage", ["storyboard", "storyboard_derive", "da_story", "da_video"])
def test_exemption_renders_with_rules_5_and_6(stage):
    block = cr.render_common_rules(stage)
    assert cr.SOURCE_TEXT_EXEMPTION in block
    assert cr.RULE_5_NO_AGE_WORDS in block and cr.RULE_6_NO_FILLER in block


@pytest.mark.parametrize("stage", ["story_adaptation", "action_script", "reasoning"])
def test_no_exemption_without_rules_5_and_6(stage):
    assert cr.SOURCE_TEXT_EXEMPTION not in cr.render_common_rules(stage)


@pytest.mark.parametrize("stage,numbers", sorted(cr.STAGE_RULES.items()))
def test_block_has_header_once_and_only_mapped_rules(stage, numbers):
    block = cr.render_common_rules(stage)
    assert block.startswith(cr.HEADER)
    assert block.count(cr.HEADER) == 1
    for n in range(1, 8):
        starts = [l for l in block.splitlines() if l.startswith(f"{n}. ")]
        assert len(starts) == (1 if n in numbers else 0)


def test_unmapped_stage_raises():
    with pytest.raises(KeyError):
        cr.render_common_rules("id_converter")


def test_rule_2_only_where_mapped():
    assert cr.RULE_2_DIALOGUE_VERBATIM in cr.render_common_rules("storyboard")
    assert cr.RULE_2_DIALOGUE_VERBATIM in cr.render_common_rules("story_adaptation")
    for stage in ("da_story", "da_video", "storyboard_derive", "action_script", "reasoning"):
        assert cr.RULE_2_DIALOGUE_VERBATIM not in cr.render_common_rules(stage)


def test_rule_2_carries_todays_detail():
    text = cr.RULE_2_DIALOGUE_VERBATIM
    for needle in ("C_SUWAN_PRESENT:", "dialogueEn", "narrationEn", "조사", "병원"):
        assert needle in text


@pytest.mark.parametrize("stage", ["storyboard", "storyboard_derive", "da_story", "da_video"])
def test_default_slot_renders(stage):
    assert cr.DEFAULT_CHARACTER_SLOT[stage] in cr.render_common_rules(stage)


def test_slot_override_replaces_default():
    block = cr.render_common_rules("storyboard", character_slot="SLOT-X")
    assert "SLOT-X" in block
    assert cr.DEFAULT_CHARACTER_SLOT["storyboard"] not in block


def test_stages_without_slot_default_have_none():
    block = cr.render_common_rules("reasoning")
    assert block == "\n".join([cr.HEADER, "", cr.RULE_3_CHARACTER_BASE])


def test_da_default_slots_keep_appearance_only_and_roster_formats():
    assert "외형" in cr.DEFAULT_CHARACTER_SLOT["da_story"]
    video = cr.DEFAULT_CHARACTER_SLOT["da_video"]
    assert "narrative_action" in video and "{C_ID}" in video


def test_block_length_cap():
    assert len(cr.render_common_rules("storyboard")) < 2500


def test_hash_extra_covers_rule_text():
    assert cr.RULE_7_VISIBLE_BODY in cr.COMMON_RULES_HASH_EXTRA
    assert cr.DEFAULT_CHARACTER_SLOT["da_video"] in cr.COMMON_RULES_HASH_EXTRA

