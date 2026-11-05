"""Pure RC3 language check (#1010 D5)."""

from app.core.rc3_language import FLAG_SHARE, hangul_share, provider_text_check


def test_pure_english_is_zero():
    assert hangul_share("A knight draws a sword in the hall.") == 0.0


def test_pure_korean_is_one():
    assert hangul_share("기사가 홀에서 검을 뽑는다") == 1.0


def test_mixed_is_between():
    share = hangul_share("knight 기사")  # 6 latin, 2 hangul
    assert share == 2 / 8


def test_empty_and_no_letters_are_zero():
    assert hangul_share("") == 0.0
    assert hangul_share("12 ... !!") == 0.0


def test_quoted_dialogue_is_excluded():
    text = 'She whispers "안녕하세요, 엘리사" and turns away.'
    assert hangul_share(text) == 0.0
    assert hangul_share("He says “안녕” softly") == 0.0
    assert hangul_share("The sign reads 「출입금지」 on the door") == 0.0


def test_names_are_excluded():
    text = "엘리사 stands beside 카이 in the hall"
    assert hangul_share(text) > 0
    assert hangul_share(text, ["엘리사", "카이"]) == 0.0


def test_longer_name_stripped_first():
    # "엘리" must not leave "사" behind when "엘리사" is also a name.
    assert hangul_share("엘리사 waves", ["엘리", "엘리사"]) == 0.0


def test_check_not_flagged_at_boundary():
    # 5 hangul + 95 latin letters = exactly 0.05, not above it.
    text = "가" * 5 + "a" * 95
    check = provider_text_check(text)
    assert check["hangulShare"] == FLAG_SHARE
    assert check["flagged"] is False


def test_check_flagged_above_boundary():
    text = "가" * 6 + "a" * 94
    assert provider_text_check(text)["flagged"] is True


def test_korean_prompt_flagged():
    check = provider_text_check("기사가 검을 뽑는다")
    assert check == {"hangulShare": 1.0, "flagged": True}
