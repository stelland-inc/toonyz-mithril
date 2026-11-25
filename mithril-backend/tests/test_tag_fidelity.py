"""Audit RC3-01: the deterministic checker of a rewritten A2 chunk against its original (real 사방신 lines)."""

from app.core import tag_fidelity as tf
from tests.rc3_tagging_fixtures import (
    ALARM,
    DIALOGUE,
    FACELESS,
    GLOSSARY,
    MAY,
    NAMED,
    PURE_SWAP,
    UNCHANGED,
)

NAMED_TAGGED = NAMED.replace("나린은", "C_NARIN_PRESENT은")


def kinds(violations):
    return {v.kind for v in violations}


def test_pure_name_to_id_swaps_pass():
    assert tf.check_chunk(NAMED + PURE_SWAP[0], NAMED_TAGGED + PURE_SWAP[1], GLOSSARY) == []


def test_an_unchanged_chunk_passes():
    assert tf.check_chunk(UNCHANGED, UNCHANGED, GLOSSARY) == []


def test_the_deleted_faceless_boy_fails():
    violations = tf.check_chunk(NAMED + FACELESS[0], NAMED_TAGGED + FACELESS[1], GLOSSARY)
    assert any(v.kind == "reference_replaced" and "얼굴이 보이지 않는 그 남자아이는" in v.original for v in violations)


def test_may_turned_into_a_place_fails():
    violations = tf.check_chunk(MAY[0], MAY[1], GLOSSARY)
    assert any(v.kind == "reference_replaced" and v.original.startswith("싱그러운 5월의") for v in violations)
    assert any("푸르른 하늘에서" in v.original for v in violations)


def test_the_removed_alarm_fails():
    violations = tf.check_chunk(NAMED + ALARM[0], NAMED_TAGGED + ALARM[1], GLOSSARY)
    assert any("알람이 맹렬하게 울리고 있는 핸드폰뿐이었다." in v.original for v in violations)


def test_a_pronoun_before_the_story_names_him_is_premature():
    violations = tf.check_chunk(
        NAMED + "그의 보기 좋은 붉은 입술이 열렸다.", NAMED_TAGGED + "C_EUNHO_PRESENT의 보기 좋은 붉은 입술이 열렸다.", GLOSSARY
    )
    assert kinds(violations) == {"premature_identity"}
    named = "내 이름은 은호다, 백은호.\n"
    assert tf.check_chunk(
        named + "그의 입술이 열렸다.", named + "C_EUNHO_PRESENT의 입술이 열렸다.", GLOSSARY
    ) == []


def test_particle_allomorphs_and_the_friendly_suffix_pass():
    assert tf.check_chunk(NAMED + "그녀는 웃었다.", NAMED_TAGGED + "C_NARIN_PRESENT은 웃었다.", GLOSSARY) == []
    assert tf.check_chunk(NAMED + "나린이는 웃었다.", NAMED_TAGGED + "C_NARIN_PRESENT는 웃었다.", GLOSSARY) == []
    assert tf.check_chunk(NAMED + "그녀였기에 웃었다.", NAMED_TAGGED + "C_NARIN_PRESENT이었기에 웃었다.", GLOSSARY) == []


def test_an_id_inside_dialogue_is_flagged():
    tagged = DIALOGUE.replace("은호다,", "C_EUNHO_PRESENT다,")
    assert "id_in_dialogue" in kinds(tf.check_chunk(DIALOGUE, tagged, GLOSSARY))


def test_an_id_the_glossary_lacks_is_flagged():
    assert "unknown_id" in kinds(tf.check_chunk(NAMED + "나린은 웃었다.", NAMED_TAGGED + "C_NOBODY은 웃었다.", GLOSSARY))


def test_a_changed_line_break_is_flagged_but_blank_line_counts_are_not():
    assert "line_break_changed" in kinds(tf.check_chunk("가.\n나.", "가. 나.", GLOSSARY))
    assert tf.check_chunk("가.\n\n\n나.", "가.\n나.", GLOSSARY) == []


def test_added_words_and_added_references_are_flagged():
    assert "added_text" in kinds(tf.check_chunk("문을 열었다.", "문을 활짝 열었다.", GLOSSARY))
    assert "added_reference" in kinds(
        tf.check_chunk(NAMED + "볼우물이 귀여웠다.", NAMED_TAGGED + "C_NARIN_CHILD의 볼우물이 귀여웠다.", GLOSSARY)
    )
