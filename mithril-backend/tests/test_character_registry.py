"""Series character registry, pure core (#984). Shapes come from the sandbox audit."""

import pytest

from app.core.character_registry import (
    apply_registry,
    is_generic_place_name,
    is_generic_role_name,
    name_key,
    name_part,
    place_key,
    place_slug,
    rewrite_entity,
)


def char(name: str, ids: list[str], role: str = "main", type_: str = "CHARACTER") -> dict:
    return {"type": type_, "name": name, "role": role, "variants": [{"id": i} for i in ids]}


# --- name_key / name_part ----------------------------------------------------


def test_name_key_strips_whitespace_and_middle_dot():
    assert name_key("이 수 완") == "이수완"
    assert name_key("제이콥·스미스") == "제이콥스미스"


def test_name_part_single_variant_strips_suffix_tokens():
    assert name_part(char("유라", ["C_YOORA_PRESENT"])) == "YOORA"
    assert name_part(char("유라", ["C_YOORA_YOUNG_ADULT"])) == "YOORA"
    assert name_part(char("할머니", ["C_GRANDMOTHER_ELDERLY"])) == "GRANDMOTHER"


def test_name_part_multi_variant_uses_common_prefix():
    entity = char("한여름", ["C_HANYEOREUM_BEFORE_ACCIDENT", "C_HANYEOREUM_IN_HANGYEOUL_BODY_PRESENT"])
    assert name_part(entity) == "HANYEOREUM"


def test_name_part_none_when_nothing_in_common_or_empty():
    assert name_part(char("x", ["C_CHOI_YUNJAE_YOUNG", "C_YOUNG_TEEN"])) is None
    assert name_part(char("x", [])) is None
    assert name_part(char("x", ["C_PRESENT"])) is None


# --- rewrite_entity ----------------------------------------------------------


def test_rewrite_keeps_suffix():
    entity = char("유라", ["C_YOORA_PRESENT", "C_YOORA_TEEN"])
    assert rewrite_entity(entity, "YOORA", "YURA") == {
        "C_YOORA_PRESENT": "C_YURA_PRESENT",
        "C_YOORA_TEEN": "C_YURA_TEEN",
    }


def test_rewrite_same_part_is_empty():
    assert rewrite_entity(char("유라", ["C_YURA_PRESENT"]), "YURA", "YURA") == {}


# --- apply_registry ----------------------------------------------------------


def test_miss_registers_and_changes_nothing():
    rewrites, update, report = apply_registry({}, [char("유라", ["C_YURA_PRESENT"])], "p1")
    assert rewrites == {}
    assert update == {"names": {"유라": "YURA"}}
    assert report["registered"] == [{"name": "유라", "namePart": "YURA"}]


def test_hit_rewrites_name_part_and_keeps_suffix():
    data = {"names": {"유라": "YURA"}}
    rewrites, update, report = apply_registry(data, [char("유라", ["C_YOORA_PRESENT"])], "p2")
    assert rewrites == {"C_YOORA_PRESENT": "C_YURA_PRESENT"}
    assert update is None
    assert report["joins"] == [{"name": "유라", "from": "YOORA", "to": "YURA"}]


def test_multi_variant_split_joins_to_canonical():
    data = {"names": {"한여름": "HANYEOREUM"}}
    entity = char("한여름", ["C_HANYEOREUM_BEFORE_ACCIDENT", "C_HANYEOREUM_IN_HANGYEOUL_BODY_PRESENT"])
    rewrites, _, _ = apply_registry(data, [entity], "p2")
    assert rewrites == {}  # already canonical: no rewrite


def test_name_spaces_do_not_matter():
    data = {"names": {"이수완": "SUWAN"}}
    rewrites, _, _ = apply_registry(data, [char("이 수완", ["C_SOOWAN_PRESENT"])], "p2")
    assert rewrites == {"C_SOOWAN_PRESENT": "C_SUWAN_PRESENT"}


def test_containment_is_candidate_only():
    data = {"names": {"이수완": "SUWAN"}}
    rewrites, update, report = apply_registry(data, [char("수완", ["C_SOOWAN_PRESENT"])], "p2")
    assert rewrites == {}
    assert update == {"names": {"수완": "SOOWAN"}}
    assert report["candidates"] == [{"short": "수완", "long": "이수완"}]


def test_item_location_untouched_and_extra_without_entry_skipped():
    data = {"names": {"카페": "CAFE"}}
    entities = [
        char("유라", ["C_YOORA_PRESENT"], role="extra"),
        char("유라", ["I_YOORA_BAG"], type_="ITEM"),
        char("카페", ["L_CAFE"], type_="LOCATION"),
    ]
    rewrites, update, report = apply_registry(data, entities, "p2")
    assert (rewrites, update) == ({}, None)
    assert report["skipped"] == [{"name": "유라", "reason": "extra_not_registered"}]


def test_extra_joins_a_registered_spelling_but_never_registers():
    data = {"names": {"수아의엄마": "SUAH_MOTHER"}}
    entities = [
        char("수아의 엄마", ["C_SUAS_MOM_PRESENT"], role="extra"),
        char("금발머리 남자", ["C_BLOND_MAN_PRESENT"], role="extra"),
    ]
    rewrites, update, report = apply_registry(data, entities, "p2")
    assert rewrites == {"C_SUAS_MOM_PRESENT": "C_SUAH_MOTHER_PRESENT"}
    assert update is None
    assert report["skipped"] == [{"name": "금발머리 남자", "reason": "extra_not_registered"}]


def test_extra_follows_alias_and_split_and_generic_guard():
    data = {"names": {"이수완": "SUWAN", "민": "MIN"}, "nameAliases": {"수완": "이수완"},
            "nameSplits": {"p2": ["민"]}}
    entities = [
        char("수완", ["C_SOOWAN_PRESENT"], role="extra"),
        char("민", ["C_MIN_PRESENT"], role="extra"),  # split for p2: no entry of its own
        char("할머니", ["C_HALMONI_PRESENT"], role="extra"),
    ]
    rewrites, _, report = apply_registry(data, entities, "p2")
    assert rewrites == {"C_SOOWAN_PRESENT": "C_SUWAN_PRESENT"}
    assert {s["reason"] for s in report["skipped"]} == {"extra_not_registered", "generic_role"}


def test_supporting_registers_then_later_extra_joins():
    _, update, _ = apply_registry({}, [char("수아의 엄마", ["C_SUAH_MOTHER_PRESENT"], role="supporting")], "p1")
    rewrites, _, _ = apply_registry(update, [char("수아의 엄마", ["C_SUAS_MOM_PRESENT"], role="extra")], "p2")
    assert rewrites == {"C_SUAS_MOM_PRESENT": "C_SUAH_MOTHER_PRESENT"}


def test_generic_role_name_skipped_possessive_joins():
    assert is_generic_role_name("할머니")
    assert not is_generic_role_name("수완의 할머니")
    data = {"names": {"수완의할머니": "SOOWAN_GRANDMOTHER", "할머니": "GRANDMOTHER"}}
    entities = [
        char("할머니", ["C_HALMONI_ELDERLY"], role="supporting"),
        char("수완의 할머니", ["C_SUWAN_GRANDMOTHER"], role="supporting"),
    ]
    rewrites, update, report = apply_registry(data, entities, "p2")
    assert rewrites == {"C_SUWAN_GRANDMOTHER": "C_SOOWAN_GRANDMOTHER"}
    assert update is None
    assert report["skipped"] == [{"name": "할머니", "reason": "generic_role"}]


def test_alias_resolves_to_canonical():
    data = {"names": {"이수완": "SUWAN"}, "nameAliases": {"수완": "이수완"}}
    rewrites, update, _ = apply_registry(data, [char("수완", ["C_SOOWAN_PRESENT"])], "p2")
    assert rewrites == {"C_SOOWAN_PRESENT": "C_SUWAN_PRESENT"}
    assert update is None


def test_split_registers_apart_for_that_project_only():
    data = {"names": {"민": "MIN"}, "nameSplits": {"p2": ["민"]}}
    entity = char("민", ["C_MIN_PRESENT"])
    rewrites, update, _ = apply_registry(data, [entity], "p2")
    assert rewrites == {"C_MIN_PRESENT": "C_MIN_2_PRESENT"}  # a different person needs a different part
    assert update == {"names": {"민#p2": "MIN_2"}}
    rewrites, update, _ = apply_registry(data, [char("민", ["C_MEEN_PRESENT"])], "p3")
    assert rewrites == {"C_MEEN_PRESENT": "C_MIN_PRESENT"}


def test_name_part_collision_gets_suffix():
    data = {"names": {"김민": "MIN"}}
    rewrites, update, report = apply_registry(data, [char("이민", ["C_MIN_PRESENT"])], "p2")
    assert update == {"names": {"이민": "MIN_2"}}
    assert rewrites == {"C_MIN_PRESENT": "C_MIN_2_PRESENT"}
    assert report["registered"][0]["namePart"] == "MIN_2"


def test_two_new_names_same_part_in_one_glossary():
    entities = [char("김민", ["C_MIN_PRESENT"]), char("이민", ["C_MIN_PRESENT"])]
    _, update, _ = apply_registry({}, entities, "p1")
    assert sorted(update["names"].values()) == ["MIN", "MIN_2"]


def test_unsplittable_and_duplicate_reported():
    entities = [
        char("최윤재", ["C_CHOI_YUNJAE_YOUNG", "C_YOUNG_TEEN"]),
        char("유라", ["C_YURA_PRESENT"]),
        char("유라", ["C_YURA_TEEN"]),
    ]
    rewrites, update, report = apply_registry({}, entities, "p1")
    assert update == {"names": {"유라": "YURA"}}
    assert {s["reason"] for s in report["skipped"]} == {"no_name_part", "duplicate_in_glossary"}


def test_junk_variant_id_is_ignored_and_left_alone():
    entity = char("엘리사", ["C_ELISA_TEEN", "id", "C_ELISA_PRESENT"])
    assert name_part(entity) == "ELISA"
    rewrites, _, _ = apply_registry({"names": {"엘리사": "ELISA_X"}}, [entity], "p2")
    assert rewrites == {"C_ELISA_TEEN": "C_ELISA_X_TEEN", "C_ELISA_PRESENT": "C_ELISA_X_PRESENT"}


# --- kind="location" (#985) ----------------------------------------------------


def place(name: str, ids: list[str]) -> dict:
    return char(name, ids, type_="LOCATION")


def test_place_slug_is_whole_slug_after_prefix():
    assert place_slug(place("다낭 공항", ["L_DANANG_AIRPORT_PRESENT"])) == "DANANG_AIRPORT_PRESENT"
    assert place_slug(place("x", ["L_A", "L_B"])) is None
    assert place_slug(place("x", ["C_A"])) is None
    assert place_slug(place("x", ["L_"])) is None
    assert place_slug(place("x", [])) is None


def test_place_hit_rewrites_whole_slug():
    data = {"names": {"다낭공항": "DANANG_AIRPORT_PRESENT"}}
    rewrites, update, report = apply_registry(
        data, [place("다낭 공항", ["L_DA_NANG_AIRPORT"])], "p2", kind="location"
    )
    assert rewrites == {"L_DA_NANG_AIRPORT": "L_DANANG_AIRPORT_PRESENT"}
    assert update is None
    assert report["joins"] == [
        {"name": "다낭 공항", "from": "DA_NANG_AIRPORT", "to": "DANANG_AIRPORT_PRESENT"}
    ]


def test_place_miss_registers_slug_as_written():
    rewrites, update, _ = apply_registry(
        {}, [place("핑크 성당", ["L_PINK_CATHEDRAL_PRESENT"])], "p1", kind="location"
    )
    assert rewrites == {}
    assert update == {"names": {"핑크성당": "PINK_CATHEDRAL_PRESENT"}}


def test_place_multi_variant_untouched():
    data = {"names": {"튜토리얼타워": "TUTORIAL_TOWER"}}
    entity = place("튜토리얼 타워", ["L_TUTORIAL_TOWER_F1", "L_TUTORIAL_TOWER_F2"])
    rewrites, update, report = apply_registry(data, [entity], "p2", kind="location")
    assert (rewrites, update) == ({}, None)
    assert report["skipped"] == [{"name": "튜토리얼 타워", "reason": "multi_variant"}]


def test_place_containment_neither_joined_nor_candidate():
    data = {"names": {"수완집": "SUWAN_HOUSE"}}
    rewrites, update, report = apply_registry(
        data, [place("수완의 집 주방", ["L_SUWAN_HOUSE_KITCHEN"])], "p2", kind="location"
    )
    assert rewrites == {}
    assert update == {"names": {"수완집주방": "SUWAN_HOUSE_KITCHEN"}}
    assert report["candidates"] == []


def test_generic_place_skipped_possessive_joins():
    assert is_generic_place_name("카페")
    assert is_generic_place_name("차 안")
    assert not is_generic_place_name("다낭 카페")
    data = {"names": {"카페": "CAFE", "수완집": "SUWAN_HOUSE"}}
    entities = [place("카페", ["L_CAFE_PRESENT"]), place("수완의 집", ["L_SOOWAN_HOME"])]
    rewrites, update, report = apply_registry(data, entities, "p2", kind="location")
    assert rewrites == {"L_SOOWAN_HOME": "L_SUWAN_HOUSE"}
    assert update is None
    assert report["skipped"] == [{"name": "카페", "reason": "generic_place"}]


def test_place_alias_split_and_unique_slug():
    data = {"names": {"한시장": "HAN_MARKET", "해변": "BEACH"},
            "nameAliases": {"한시시장": "한시장"}, "nameSplits": {"p2": ["리조트해변"]}}
    entities = [
        place("한시시장", ["L_HANSI_MARKET"]),
        place("리조트 해변", ["L_BEACH"]),
    ]
    rewrites, update, _ = apply_registry(data, entities, "p2", kind="location")
    assert rewrites == {"L_HANSI_MARKET": "L_HAN_MARKET", "L_BEACH": "L_BEACH_2"}
    assert update == {"names": {"리조트해변#p2": "BEACH_2"}}


def test_location_kind_ignores_characters_and_character_kind_ignores_places():
    entities = [char("유라", ["C_YOORA_PRESENT"]), place("다낭 공항", ["L_DA_NANG_AIRPORT"])]
    data = {"names": {"유라": "YURA", "다낭공항": "DANANG_AIRPORT"}}
    assert apply_registry(data, entities, "p2", kind="location")[0] == {
        "L_DA_NANG_AIRPORT": "L_DANANG_AIRPORT"
    }
    assert apply_registry(data, entities, "p2")[0] == {"C_YOORA_PRESENT": "C_YURA_PRESENT"}


def test_place_key_drops_possessive_before_a_space_only():
    assert place_key("유라의 대표실") == place_key("유라 대표실") == "유라대표실"
    assert place_key("한여름의 빈소") == "한여름빈소"
    assert place_key("회의실") == "회의실"           # no space: kept
    assert place_key("회의 장소") == "회의장소"       # noun ending in 의: kept
    assert place_key("의 방") == "의방"              # one-letter word: kept
    assert place_key("수완의") == "수완의"            # last word: kept
    assert name_key("유라의 대표실") == "유라의대표실"  # characters unchanged


def test_place_possessive_spellings_join():
    _, update, _ = apply_registry({}, [place("유라 대표실", ["L_YURA_CEO_OFFICE_PRESENT"])], "p1",
                                  kind="location")
    rewrites, _, _ = apply_registry(update, [place("유라의 대표실", ["L_YURA_CEO_OFFICE"])], "p2",
                                    kind="location")
    assert rewrites == {"L_YURA_CEO_OFFICE": "L_YURA_CEO_OFFICE_PRESENT"}


def test_unknown_kind_raises():
    with pytest.raises(ValueError):
        apply_registry({}, [], "p1", kind="item")
