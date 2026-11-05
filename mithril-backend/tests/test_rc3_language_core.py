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


# --- sourceKo helpers (#1010 D6) ---

from app.core.rc3_language import next_prompt_source_ko, next_text_source_ko  # noqa: E402


def test_text_source_ko_edit_set_and_drop():
    nxt = next_text_source_ko(
        None, reset=None, shot_id="A", fields={"start_state": "x"}, source_ko={"start_state": "가"}
    )
    assert nxt == {"A": {"start_state": "가"}}
    # An English-only edit of the same field drops its copy; the empty map becomes None.
    assert next_text_source_ko(
        nxt, reset=None, shot_id="A", fields={"start_state": "y"}, source_ko=None
    ) is None
    # Blank Korean counts as none.
    assert next_text_source_ko(
        None, reset=None, shot_id="A", fields={"start_state": "x"}, source_ko={"start_state": "  "}
    ) is None


def test_text_source_ko_reset_and_other_shots_survive():
    cur = {"A": {"start_state": "가"}, "B": {"visual_instruction": "나"}}
    assert next_text_source_ko(cur, reset="shot", shot_id="A", fields=None, source_ko=None) == {
        "B": {"visual_instruction": "나"}
    }
    assert next_text_source_ko(cur, reset="all", shot_id=None, fields=None, source_ko=None) is None
    # The input is never mutated.
    assert cur == {"A": {"start_state": "가"}, "B": {"visual_instruction": "나"}}


def test_prompt_source_ko_set_drop_reset():
    nxt = next_prompt_source_ko({"B": "나"}, reset=None, shot_id="A", source_ko="가")
    assert nxt == {"A": "가", "B": "나"}
    assert next_prompt_source_ko(nxt, reset=None, shot_id="A", source_ko=None) == {"B": "나"}
    assert next_prompt_source_ko(nxt, reset="shot", shot_id="B", source_ko=None) == {"A": "가"}
    assert next_prompt_source_ko(nxt, reset="all", shot_id=None, source_ko=None) is None
