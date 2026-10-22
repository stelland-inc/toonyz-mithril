"""#970: the place a part starts in, derived from the split text. Pure."""

from app.core.place_continuity import (
    build_place_context,
    carried_place,
    classify_place,
    location_ids,
    location_names,
    part_place_ids,
)

PART_1 = "수완은 L_SUWAN_YARD까지 걸어 나왔다. “내가 그린 거거든.”"
PART_2 = "“그래?” 태섭이 웃었다. " + "가" * 50 + " 그는 L_TAESEOB_HOUSE에 도착했다. L_SUWAN_KITCHEN"
GLOSSARY = [
    {"type": "LOCATION", "name": "수완의 집 마당", "variants": [{"id": "L_SUWAN_YARD"}]},
    {"type": "LOCATION", "name": "수완의 집 주방", "variants": [{"id": "L_SUWAN_KITCHEN"}]},
    {"type": "LOCATION", "name": "태섭의 집", "variants": [{"id": "L_TAESEOB_HOUSE"}]},
    {"type": "CHARACTER", "name": "수완", "variants": [{"id": "C_SUWAN"}]},
]


def test_location_ids_find_an_id_glued_to_a_particle():
    assert location_ids("L_SUWAN_YARD까지, L_SUWAN_YARD에서") == ["L_SUWAN_YARD", "L_SUWAN_YARD"]


def test_location_ids_skip_characters_and_items():
    assert location_ids("C_SUWAN과 I_KEY는 L_HOME에") == ["L_HOME"]
    assert location_ids("") == []
    assert location_ids(None) == []


def test_carried_place_is_the_last_location_tag():
    assert carried_place("L_A 에서 L_B 로 갔다 C_X") == "L_B"


def test_carried_place_is_none_without_tags():
    assert carried_place("장소가 없다") is None
    assert carried_place("C_X만 있다") is None


def test_part_place_ids_keep_first_appearance_order():
    assert part_place_ids("L_B L_A L_B C_X L_A") == ["L_B", "L_A"]


def test_classify_text_carried_outside_none():
    assert classify_place("L_A", ["L_A"], "L_B") == "text"
    assert classify_place("L_B", ["L_A"], "L_B") == "carried"
    assert classify_place("L_C", ["L_A"], "L_B") == "outside"
    assert classify_place(None, ["L_A"], "L_B") == "none"
    assert classify_place("", [], None) == "none"


def test_classify_a_text_place_wins_over_the_same_carried_place():
    assert classify_place("L_A", ["L_A"], "L_A") == "text"


def test_classify_a_character_id_is_outside():
    assert classify_place("C_SUWAN", ["L_A"], "L_B") == "outside"


def test_classify_without_a_carried_place():
    assert classify_place("L_B", ["L_A"], None) == "outside"


def test_location_names_only_locations():
    assert location_names(GLOSSARY) == {
        "L_SUWAN_YARD": "수완의 집 마당",
        "L_SUWAN_KITCHEN": "수완의 집 주방",
        "L_TAESEOB_HOUSE": "태섭의 집",
    }
    assert location_names(None) == {}
    assert location_names(["bad", {"type": "LOCATION"}]) == {}


def test_location_names_read_a_top_level_id():
    assert location_names([{"type": "location", "name": "집", "id": "L_HOME"}]) == {"L_HOME": "집"}


def test_context_for_the_repro_part():
    ctx = build_place_context(PART_2, PART_1, 0, GLOSSARY)
    assert ctx == {
        "carriedPlaceId": "L_SUWAN_YARD",
        "carriedFromPart": 0,
        "partPlaceIds": ["L_TAESEOB_HOUSE", "L_SUWAN_KITCHEN"],
        "placeNames": {
            "L_SUWAN_YARD": "수완의 집 마당",
            "L_TAESEOB_HOUSE": "태섭의 집",
            "L_SUWAN_KITCHEN": "수완의 집 주방",
        },
    }


def test_context_for_the_first_part_has_nothing_to_carry():
    ctx = build_place_context(PART_1, None, None, GLOSSARY)
    assert ctx["carriedPlaceId"] is None
    assert ctx["carriedFromPart"] is None
    assert ctx["partPlaceIds"] == ["L_SUWAN_YARD"]


def test_context_when_the_previous_part_has_no_tag():
    ctx = build_place_context(PART_2, "장소가 없다", 0, GLOSSARY)
    assert ctx["carriedPlaceId"] is None
    assert ctx["carriedFromPart"] is None


def test_context_leaves_out_ids_missing_from_the_glossary():
    ctx = build_place_context("L_GHOST 에서", "L_OLD 에서", 2, [])
    assert ctx == {
        "carriedPlaceId": "L_OLD",
        "carriedFromPart": 2,
        "partPlaceIds": ["L_GHOST"],
        "placeNames": {},
    }


def test_context_names_only_usable_places():
    glossary = GLOSSARY + [{"type": "LOCATION", "name": "병원", "variants": [{"id": "L_HOSPITAL"}]}]
    ctx = build_place_context("L_TAESEOB_HOUSE", None, None, glossary)
    assert "L_HOSPITAL" not in ctx["placeNames"]
