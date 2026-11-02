"""#968 child 1: pure lint helpers for character source facts."""

import pytest

from app.core.character_facts_lint import (
    check_gender_evidence,
    find_transient_state_terms,
    has_gender_cue,
    lint_present_variant,
)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("얼굴에 땀이 맺힌 청년", ["땀"]),
        ("피투성이가 된 갑옷", ["피"]),
        ("피를 흘리는 모습", ["피"]),
        ("눈물 젖은 눈, 멍이 든 뺨", ["눈물", "멍"]),
        ("찢어진 옷, 흙투성이 얼굴", ["흙투성이", "찢어진"]),
        ("술에 취한 채 서 있다", ["술에 취"]),
        ("sweat on his brow, torn sleeve", ["sweat", "torn"]),
        ("bleeding wound and a bruise", ["bleeding", "wound", "bruise"]),
        ("her tears fell", ["tears"]),
        ("사고 후 병원에 입원해 초췌해진 얼굴", ["입원", "초췌"]),
        ("사고로 인한 팔 깁스를 한 상태", ["깁스"]),
        ("소매가 찢어진 채", ["찢어진"]),
    ],
)
def test_transient_terms_found(text, expected):
    assert sorted(find_transient_state_terms(text)) == sorted(expected)


@pytest.mark.parametrize(
    "text",
    [
        "하얀 피부에 긴 흑발",  # 피부 = skin, not blood
        "멍청해 보이는 표정은 아니다",  # 멍청 is not 멍
        "왼쪽 뺨에 오래된 흉터",
        "왼팔은 의수, 한쪽 눈은 실명",
        "a scar across the cheek, an eyepatch, a sweater",
        "old wound on the shoulder",
        "쌍꺼풀 없이 길게 찢어진 눈, 큰 키",  # eye shape, not torn clothing
        "",
        None,
    ],
)
def test_lasting_and_lookalikes_not_flagged(text):
    assert find_transient_state_terms(text) == []


def test_lasting_mark_does_not_hide_a_separate_transient_term():
    assert find_transient_state_terms("뺨에 흉터, 이마에 땀") == ["땀"]


def _entity(name, ids, type_="CHARACTER"):
    return {"name": name, "type": type_, "variants": [{"id": i, "description": ""} for i in ids]}


def test_lint_present_variant_flags_young_without_present():
    entities = [
        _entity("엘리사", ["C_ELISA_YOUNG"]),
        _entity("카일", ["C_KYLE_YOUNG", "C_KYLE_PRESENT"]),
        _entity("노라", ["C_NORA_PRESENT_LIGHT"]),
        _entity("마차", ["I_CARRIAGE_YOUNG"], type_="ITEM"),
        _entity("루나", ["C_LUNA_CHILD", "C_LUNA_PRESENT_ARMOR", "C_LUNA_YOUNG"]),
    ]
    assert lint_present_variant(entities) == ["엘리사"]


def test_lint_present_variant_tolerates_empty_and_malformed():
    assert lint_present_variant(None) == []
    assert lint_present_variant([None, "x", {"type": "CHARACTER"}]) == []


SOURCE = (
    "그녀는 창가에 앉아 있었다. 아가씨, 마차가 도착했습니다. 그는 검을 뽑았다. "
    "오빠가 웃었다. 그 사람은 갔다. 그녀는 창가에 앉아 있었다. 아가씨, 마차가 도착했습니다. "
    "그는 검을 뽑았다. 오빠가 웃었다. 그 사람은 갔다."
)
LONG_QUOTE = SOURCE[: 45]


@pytest.mark.parametrize(
    "evidence, gender, ok",
    [
        ("그녀는 창가에 앉아", "female", True),
        ("아가씨, 마차가 도착", "female", True),
        ("그는 검을 뽑았다", "male", True),
        ("오빠가 웃었다", "male", True),
        ("그녀는  창가에 앉아", "female", True),  # whitespace ignored
        ("그녀는 창가에 앉아", "male", False),  # cue is the other gender
        ("그 사람은 갔다", "male", False),  # 그 + noun is not a pronoun
        ("그는 검을 뽑았다", "female", False),
        ("그녀는 문을 열었다", "female", False),  # not in source
        ("", "female", False),
        ("그녀는 창가에 앉아", "unknown", False),
        ("그녀는 창가에 앉아", None, False),
        (LONG_QUOTE, "female", False),  # > 40 chars
    ],
)
def test_check_gender_evidence(evidence, gender, ok):
    assert check_gender_evidence(evidence, gender, SOURCE) is ok


def test_check_gender_evidence_pronoun_outranks_kinship():
    source = "그녀는 오빠를 불렀다"
    assert check_gender_evidence("그녀는 오빠를 불렀다", "female", source) is True
    assert check_gender_evidence("그녀는 오빠를 불렀다", "male", source) is False


def test_check_gender_evidence_missing_source():
    assert check_gender_evidence("그녀는", "female", None) is False


@pytest.mark.parametrize(
    "quote, gender, ok",
    [
        ("그녀는", "female", True),
        ("그는", "male", True),
        ("그가", "male", True),
        ("그를", "male", True),
        ("아가씨", "female", True),
        ("오빠가", "male", True),
        ("나는", "female", False),  # first person is not a cue
        ("나는", "male", False),
        ("김 검사님", "male", False),  # neutral job title
        ("민 박사", "male", False),
        ("그 사람은", "male", False),  # 그 + noun
        ("그녀는", "male", False),
        ("그는", "female", False),
        ("그녀는 오빠를", "female", True),
        ("그녀는 오빠를", "male", False),
        ("그녀석이", "female", False),  # 그 + 녀석, not 그녀
        ("그녀석이", "male", False),
        ("그녀석은 그녀를", "female", True),
        ("그는", "unknown", False),
        ("", "female", False),
        (None, "male", False),
    ],
)
def test_has_gender_cue(quote, gender, ok):
    assert has_gender_cue(quote, gender) is ok
