"""Glossary-ID detection and original quoted-line recovery (#936, epic #899)."""

import time

import pytest

from app.core.original_dialogue import find_glossary_ids, original_quoted_lines


@pytest.mark.parametrize(
    "text, expected",
    [
        ("C_SUWAN_PRESENT: 너 최악이야.", ["C_SUWAN_PRESENT"]),
        ("L_HOSPITAL에 온 이유, 혹시 나 때문인가?", ["L_HOSPITAL"]),
        ("오늘 C_HYEONUNG_PRESENT이랑 같이 왔던데.", ["C_HYEONUNG_PRESENT"]),
        ("C_AREL_YOUNG_CHILD가 웃었다.", ["C_AREL_YOUNG_CHILD"]),
        ("I_WYVERN_LIVING을 봤어.", ["I_WYVERN_LIVING"]),
        ("윤태섭이는 이수완 씨가 아니었어도, 누구라도 그렇게 했을 거야.", []),
        ("OK, tell the CEO.", []),
        ("HI_C_THERE", []),
        ("C_A와 C_B, 그리고 C_A가", ["C_A", "C_B"]),
        ("", []),
    ],
)
def test_find_glossary_ids(text, expected):
    assert find_glossary_ids(text) == expected


def test_particle_change_resolves():
    original = "그가 말했다. “윤태섭이는 이수완 씨가 아니었어도, 누구라도 그렇게 했을 거야.”"
    tagged = "C_TAESEOP_PRESENT_POLICE가 말했다. “C_TAESEOP_PRESENT_POLICE는 C_SUWAN_PRESENT 씨가 아니었어도, 누구라도 그렇게 했을 거야.”"
    assert original_quoted_lines(original, tagged) == [
        "“윤태섭이는 이수완 씨가 아니었어도, 누구라도 그렇게 했을 거야.”"
    ]


def test_line_that_lost_words_recovers_full_original():
    original = "“오늘 현웅이랑 정말 같이 왔던데, 몰랐어?”"
    tagged = "“오늘 C_HYEONUNG_PRESENT이랑 같이 왔던데.”"
    assert original_quoted_lines(original, tagged) == [original]


def test_span_without_counterpart_is_skipped():
    original = "“안녕, 수완아.”"
    tagged = "“C_SUWAN_PRESENT, 전혀 다른 문장이다.” “안녕, C_SUWAN_PRESENT.”"
    assert original_quoted_lines(original, tagged) == ["“안녕, 수완아.”"]


def test_thought_and_straight_quotes_and_apostrophes():
    original = "‘왜 하필 병원이야.’ He said \"tell the boss\" and didn't stop."
    tagged = "‘왜 하필 L_HOSPITAL이야.’ He said \"tell the boss\" and didn't stop."
    assert original_quoted_lines(original, tagged) == [
        "‘왜 하필 병원이야.’",
        '"tell the boss"',
    ]


def test_duplicated_previous_context_returns_each_original_once_in_order():
    original = "“첫째 줄이야.” “둘째 줄이지, 수완아.”"
    tagged = "“둘째 줄이지, C_SUWAN_PRESENT.” “첫째 줄이야.” “둘째 줄이지, C_SUWAN_PRESENT.”"
    assert original_quoted_lines(original, tagged) == [
        "“둘째 줄이지, 수완아.”",
        "“첫째 줄이야.”",
    ]


def test_same_shape_earlier_in_novel_resolves_inside_the_parts_region():
    # Part = chapter 2. `“C_SUWAN_PRESENT, 괜찮아?”` also fits chapter 1's
    # `“엄마, 괜찮아?”`; the unique line anchors the part, so chapter 2 wins.
    original = (
        "1장. “엄마, 괜찮아?” 그녀가 물었다. “밥은 먹었니?” "
        + "그렇게 하루가 지났다. " * 5
        + "2장. “수완아, 괜찮아?” 태섭이 물었다. “병원에는 내일 가자.”"
    )
    tagged = "“C_SUWAN_PRESENT, 괜찮아?” C_TAESEOP이 물었다. “L_HOSPITAL에는 내일 가자.”"
    assert original_quoted_lines(original, tagged) == [
        "“수완아, 괜찮아?”",
        "“병원에는 내일 가자.”",
    ]


def test_short_line_resolves_by_reading_order_inside_the_region():
    original = "“엄마!” " + "“다른 말.” " * 30 + "“수완아!” “같이 가자, 태섭아.”"
    tagged = "“C_SUWAN_PRESENT!” “같이 가자, C_TAESEOP.”"
    assert original_quoted_lines(original, tagged) == ["“수완아!”", "“같이 가자, 태섭아.”"]


def test_ambiguous_span_without_any_anchor_is_skipped():
    original = "“엄마, 괜찮아?” “수완아, 괜찮아?”"
    tagged = "“C_SUWAN_PRESENT, 괜찮아?”"
    assert original_quoted_lines(original, tagged) == []


def test_identical_wording_at_several_places_is_not_ambiguous():
    original = "“괜찮아?” “다른 말.” “괜찮아?”"
    tagged = "“괜찮아?”"
    assert original_quoted_lines(original, tagged) == ["“괜찮아?”"]


@pytest.mark.parametrize(
    "original, tagged",
    [
        ("“피넬리아 공녀, 오셨군요.”", "“C_FINELIA_PRESENT, 오셨군요.”"),
        ("“피넬리아 공녀께서 오셨군요.”", "“C_FINELIA_PRESENT께서 오셨군요.”"),
        ("“이수완 씨가 그랬어.”", "“C_SUWAN_PRESENT 씨가 그랬어.”"),
    ],
)
def test_spaced_name_or_title_behind_one_id(original, tagged):
    assert original_quoted_lines(original, tagged) == [original]


def test_empty_inputs():
    assert original_quoted_lines("", "“a b”") == []
    assert original_quoted_lines("“a b”", "") == []


def test_full_chapter_is_fast():
    lines = [f"“{i}번째 대사, 수완이는 병원에 갔다 그리고 {i}번 울었다.”" for i in range(1500)]
    original = " 그가 말했다. ".join(lines)
    tagged_lines = [
        f"“{i}번째 대사, C_SUWAN_PRESENT는 L_HOSPITAL에 갔다 그리고 {i}번 울었다.”"
        for i in range(1000, 1040)
    ]
    tagged = " ".join(tagged_lines)
    start = time.perf_counter()
    result = original_quoted_lines(original, tagged)
    elapsed = time.perf_counter() - start
    assert len(result) == 40
    assert elapsed < 0.1, f"{elapsed:.3f}s"


# --- #937: leak annotation on adapted clips -----------------------------------

from app.core.original_dialogue import annotate_glossary_id_leaks  # noqa: E402


def test_annotate_flags_only_leaking_fields():
    scenes = [{"clips": [
        {"dialogue": "C_SUWAN_PRESENT 씨가 아니었어도", "internalThought": "미쳤어."},
        {"dialogue": "신경 쓰지 마."},
        {"internalThought": "L_HOSPITAL에 온 이유"},
    ]}]
    assert annotate_glossary_id_leaks(scenes) == 2
    clips = scenes[0]["clips"]
    assert clips[0]["glossaryIdLeaks"] == {"dialogue": ["C_SUWAN_PRESENT"]}
    assert "glossaryIdLeaks" not in clips[1]
    assert clips[2]["glossaryIdLeaks"] == {"internalThought": ["L_HOSPITAL"]}


def test_annotate_clears_stale_flag_and_tolerates_missing_fields():
    scenes = [{"clips": [{"dialogue": None, "glossaryIdLeaks": {"dialogue": ["C_X"]}}]}, {}]
    assert annotate_glossary_id_leaks(scenes) == 0
    assert "glossaryIdLeaks" not in scenes[0]["clips"][0]


def test_annotate_non_id_characters_flags_names_only():
    from app.core.original_dialogue import annotate_non_id_characters

    scenes = [{"clips": [
        {"charactersFeatured": ["C_SUWAN_PRESENT"], "focusCharacter": "C_SUWAN_PRESENT",
         "speaker": "C_SUWAN_PRESENT", "characterEmotions": {"C_SUWAN_PRESENT": "분노"},
         "nonIdCharacters": ["stale"]},
        {"charactersFeatured": ["수완", "C_MINJUN_PRESENT"], "focusCharacter": "수완",
         "characterEmotions": {"민준": "슬픔"}},
    ]}]
    assert annotate_non_id_characters(scenes) == 1
    clean, dirty = scenes[0]["clips"]
    assert "nonIdCharacters" not in clean
    assert dirty["nonIdCharacters"] == ["수완", "민준"]
    assert dirty["charactersFeatured"] == ["수완", "C_MINJUN_PRESENT"]  # never rewritten


def test_annotate_non_id_characters_flags_description_unknown_id_and_scene_level():
    from app.core.original_dialogue import annotate_non_id_characters

    source = "C_TAESEOB_PRESENT가 웃었다. C_SUWAN_PAST가 울었다."
    scenes = [
        {"charactersFeatured": ["C_TAESEOB_PRESENT", "태섭"], "clips": [
            {"charactersFeatured": ["C_TAESEOB_PRESENT", "C_SUWAN_PAST"],
             "focusCharacter": "C_SUWAN_PAST", "speaker": "C_TAESEOB_PRESENT"},
            {"charactersFeatured": ["C_TAESEOB_PRESENT"],
             "focusCharacter": "태섭과 수완의 상호작용", "speaker": "C_SUWAN_PRESENT"},
        ]},
        {"charactersFeatured": ["C_SUWAN_PAST"], "nonIdCharacters": ["stale"], "clips": []},
    ]
    assert annotate_non_id_characters(scenes, source) == 1
    first, second = scenes
    assert first["nonIdCharacters"] == ["태섭"]
    assert "nonIdCharacters" not in second
    clean, dirty = first["clips"]
    assert "nonIdCharacters" not in clean
    # A description and an ID the source never uses (only _PAST is tagged).
    assert dirty["nonIdCharacters"] == ["태섭과 수완의 상호작용", "C_SUWAN_PRESENT"]


def test_annotate_non_id_characters_untagged_source_checks_format_only():
    from app.core.original_dialogue import annotate_non_id_characters

    scenes = [{"clips": [{"charactersFeatured": ["C_ANY_ID", "수완"]}]}]
    assert annotate_non_id_characters(scenes, "수완이 울었다.") == 1
    assert scenes[0]["clips"][0]["nonIdCharacters"] == ["수완"]
