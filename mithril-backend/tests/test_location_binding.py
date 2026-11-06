"""Pure location binding helpers (#985, FR1/FR3/FR4/FR9)."""

import pytest

from app.core.location_binding import (
    assign_local_new_numbers,
    bind_clip_numbers,
    find_new_place_values,
    first_new_number,
    known_places,
    number_places_locally,
    split_background_id,
)

ROWS = [
    {"id": "L_SUWAN_HOUSE_PRESENT", "name": "수완의 집", "description": "a"},
    {"id": "L_NARU_POLICE_BOX", "name": "나루 파출소", "description": "b"},
    {"id": "L_DA_NANG_AIRPORT", "name": "공항", "description": "c"},
    {"id": "L_SEOUL_AIRPORT", "name": "공항", "description": "d"},
]


def _result(*ids: str) -> dict:
    return {"scenes": [{"clips": [{"backgroundId": i} for i in ids]}]}


def _ids(result: dict) -> list[str]:
    return [c["backgroundId"] for s in result["scenes"] for c in s["clips"]]


def test_local_numbering_is_1_to_n_in_glossary_order():
    places = number_places_locally(ROWS)
    assert [(p.glossary_id, p.number) for p in places] == [
        ("L_SUWAN_HOUSE_PRESENT", 1),
        ("L_NARU_POLICE_BOX", 2),
        ("L_DA_NANG_AIRPORT", 3),
        ("L_SEOUL_AIRPORT", 4),
    ]


def test_single_variant_flag_counts_rows_per_name():
    flags = {p.glossary_id: p.single_variant for p in number_places_locally(ROWS)}
    assert flags == {
        "L_SUWAN_HOUSE_PRESENT": True,
        "L_NARU_POLICE_BOX": True,
        "L_DA_NANG_AIRPORT": False,
        "L_SEOUL_AIRPORT": False,
    }


def test_local_numbering_skips_rows_without_id_and_repeats():
    rows = [{"id": "", "name": "x"}, {"id": "L_A", "name": "a"}, {"id": "L_A", "name": "a"}, {"id": "L_B", "name": "b"}]
    assert [(p.glossary_id, p.number) for p in number_places_locally(rows)] == [("L_A", 1), ("L_B", 2)]
    assert number_places_locally(None) == []


def test_known_number_is_kept():
    known = known_places(number_places_locally(ROWS))
    result = _result("2-1", "2-3")
    assert find_new_place_values(result, known) == []
    rewritten, stats = bind_clip_numbers(result, known, {})
    assert rewritten == 0
    assert _ids(result) == ["2-1", "2-3"]
    assert stats.as_dict() == {"glossary": 1, "previous_part": 0, "new": 0, "split": 0, "total": 1}


def test_glossary_id_maps_to_its_number():
    known = known_places(number_places_locally(ROWS))
    result = _result("L_NARU_POLICE_BOX-3", "L_SUWAN_HOUSE_PRESENT")
    assert find_new_place_values(result, known) == []
    rewritten, stats = bind_clip_numbers(result, known, {})
    assert _ids(result) == ["2-3", "1-1"]
    assert rewritten == 2
    assert stats.glossary == 2


def test_glossary_id_and_its_number_count_as_one_place():
    known = known_places(number_places_locally(ROWS))
    result = _result("L_NARU_POLICE_BOX-1", "2-2")
    _, stats = bind_clip_numbers(result, known, {})
    assert stats.glossary == 1


def test_previous_part_numbers_are_known():
    known = known_places(number_places_locally(ROWS), previous_numbers=[9, 10])
    result = _result("9-1", "10-2", "11-1")
    assert find_new_place_values(result, known) == ["11"]
    _, stats = bind_clip_numbers(result, known, {"11": 12})
    assert _ids(result) == ["9-1", "10-2", "12-1"]
    assert (stats.previous_part, stats.new) == (2, 1)


def test_glossary_wins_over_previous_when_number_in_both():
    known = known_places(number_places_locally(ROWS), previous_numbers=[1])
    _, stats = bind_clip_numbers(_result("1-1"), known, {})
    assert (stats.glossary, stats.previous_part) == (1, 0)


def test_one_model_value_gets_one_new_number():
    known = known_places(number_places_locally(ROWS))
    result = _result("7-1", "8-1", "7-2", "7-3")
    values = find_new_place_values(result, known)
    assert values == ["7", "8"]
    new_numbers = assign_local_new_numbers(values, known)
    assert new_numbers == {"7": 5, "8": 6}
    _, stats = bind_clip_numbers(result, known, new_numbers)
    assert _ids(result) == ["5-1", "6-1", "5-2", "5-3"]
    assert stats.new == 2


def test_new_value_never_takes_a_known_number():
    # model's "3" is a glossary number; its "5" is not, and 5 must not become a glossary number
    known = known_places(number_places_locally(ROWS), previous_numbers=[8])
    assert first_new_number(known) == 9
    new_numbers = assign_local_new_numbers(["5", "6"], known)
    assert set(new_numbers.values()).isdisjoint(known.numbers)


def test_split_keys_are_new_places_counted_as_splits():
    known = known_places(number_places_locally(ROWS))
    result = _result("1-1", "__NEW_SPLIT1-2", "__NEW_SPLIT2-1")
    values = find_new_place_values(result, known)
    assert values == ["__NEW_SPLIT1", "__NEW_SPLIT2"]
    _, stats = bind_clip_numbers(result, known, {"__NEW_SPLIT1": 20, "__NEW_SPLIT2": 21})
    assert _ids(result) == ["1-1", "20-2", "21-1"]
    assert (stats.glossary, stats.split, stats.new) == (1, 2, 0)


def test_all_background_id_fields_are_rewritten():
    known = known_places(number_places_locally(ROWS))
    result = {"scenes": [{"clips": [{"backgroundId": "L_SEOUL_AIRPORT-1", "backgroundIdA": "L_NARU_POLICE_BOX-2", "backgroundIdD": "9-4"}]}]}
    bind_clip_numbers(result, known, {"9": 5})
    clip = result["scenes"][0]["clips"][0]
    assert (clip["backgroundId"], clip["backgroundIdA"], clip["backgroundIdD"]) == ("4-1", "2-2", "5-4")


def test_bare_value_gets_angle_one_and_empty_is_skipped():
    known = known_places(number_places_locally(ROWS))
    result = {"scenes": [{"clips": [{"backgroundId": "2"}, {"backgroundId": ""}, {}]}]}
    rewritten, _ = bind_clip_numbers(result, known, {})
    assert result["scenes"][0]["clips"][0]["backgroundId"] == "2-1"
    assert rewritten == 1


def test_missing_new_number_raises():
    known = known_places(number_places_locally(ROWS))
    with pytest.raises(KeyError):
        bind_clip_numbers(_result("9-1"), known, {})


def test_empty_glossary_everything_is_new():
    known = known_places([])
    result = _result("1-1", "2-1")
    new_numbers = assign_local_new_numbers(find_new_place_values(result, known), known)
    assert new_numbers == {"1": 1, "2": 2}


def test_split_background_id():
    assert split_background_id("3-2") == ("3", "2")
    assert split_background_id("L_X-3") == ("L_X", "3")
    assert split_background_id("3") == ("3", "1")
    assert split_background_id(" ") is None
    assert split_background_id(None) is None


def test_three_part_id_resolves_by_its_place_part():
    # probe 2026-11-06: the model wrote "12-3-1"; split_background_id reads the place as "12-3"
    known = known_places(number_places_locally(ROWS))
    result = _result("2-3-1", "1-5-2")
    assert find_new_place_values(result, known) == []
    rewritten, stats = bind_clip_numbers(result, known, {})
    assert _ids(result) == ["2-3", "1-5"]
    assert rewritten == 2
    assert stats.glossary == 2


def test_three_part_id_with_unknown_place_part_is_new():
    known = known_places(number_places_locally(ROWS))
    result = _result("9-3-1")
    assert find_new_place_values(result, known) == ["9-3"]
    bind_clip_numbers(result, known, {"9-3": 5})
    assert _ids(result) == ["5-1"]


def test_three_part_id_uses_previous_part_numbers():
    known = known_places(number_places_locally(ROWS), previous_numbers=[9])
    result = _result("9-2-1")
    assert find_new_place_values(result, known) == []
    _, stats = bind_clip_numbers(result, known, {})
    assert _ids(result) == ["9-2"] and stats.previous_part == 1
