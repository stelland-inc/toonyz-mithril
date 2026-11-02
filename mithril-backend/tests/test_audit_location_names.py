"""Pure helpers of the location-name audit (#985). No Firestore."""

from scripts import audit_location_names as audit


def _loc(name, ids, desc=""):
    return {"name": name, "ids": ids, "descriptions": [desc] * len(ids)}


def test_slug_key_matches_registry_rule():
    from app.services.firestore import LocationRegistryService

    for raw in ["L_DANANG_AIRPORT", "l_da nang-airport", "  L_PINK_CHURCH_PRESENT ", "3", ""]:
        assert audit.slug_key(raw) == LocationRegistryService.normalize_key(raw)


def test_name_key_ignores_whitespace():
    assert audit.name_key("다낭 공항") == audit.name_key("다낭공항") == "다낭공항"


def test_locations_of_keeps_only_locations():
    glossary = [
        {"type": "CHARACTER", "name": "수완", "variants": [{"id": "C_SUWAN"}]},
        {"type": "LOCATION", "name": "공항", "variants": [{"id": "L_AIRPORT", "description": "big"}]},
    ]
    assert audit.locations_of(glossary) == [{"name": "공항", "ids": ["L_AIRPORT"], "descriptions": ["big"]}]


def test_group_projects_by_characters_and_series():
    projects = [
        {"id": "a", "seriesId": None, "characters": {"x", "y", "z"}},
        {"id": "b", "seriesId": None, "characters": {"x", "y"}},
        {"id": "c", "seriesId": "s1", "characters": {"q"}},
        {"id": "d", "seriesId": "s1", "characters": set()},
        {"id": "e", "seriesId": None, "characters": {"x"}},
    ]
    assert sorted(audit.group_projects(projects)) == [["a", "b"], ["c", "d"]]


def test_analyze_group_counts_baseline_and_misses():
    f = audit.analyze_group({
        "p1": [_loc("공항", ["L_DANANG_AIRPORT"], "airport hall"), _loc("카페", ["L_CAFE"], "small wooden cafe")],
        "p2": [_loc("공항", ["L_DA_NANG_AIRPORT"], "airport hall"), _loc("다낭 공항", ["L_AIRPORT"], "x")],
        "p3": [_loc("카페", ["L_CAFE"], "rooftop bar at night")],
    })
    assert f.same_name_cases == 2
    assert f.identical_ids == 1  # 카페
    assert f.identical_after_normalize == 1  # DANANG vs DA_NANG is word choice, not formatting
    assert {"short": "공항", "long": "다낭 공항", "projects": [2, 1]} in f.contained_pairs


def test_analyze_group_flags_duplicates_variants_and_shared_slugs():
    f = audit.analyze_group({
        "p1": [_loc("방", ["L_ROOM"]), _loc("방", ["L_ROOM_2"]), _loc("집", ["L_HOME_PAST", "L_HOME_PRESENT"])],
        "p2": [_loc("숙소", ["L_ROOM"]), _loc("다낭공항", ["L_X"])],
        "p3": [_loc("다낭 공항", ["L_X"])],
    })
    assert f.duplicate_in_glossary == [{"name": "방", "project": "p1", "count": 2}]
    assert f.multi_variant == [{"name": "집", "project": "p1", "ids": ["L_HOME_PAST", "L_HOME_PRESENT"]}]
    assert {"slug": "ROOM", "names": ["방", "숙소"]} in f.shared_slug_pairs
    assert f.whitespace_drift == [["다낭 공항", "다낭공항"]]


def test_clip_numbers_and_clip_only_proxy():
    clips = [{"backgroundId": "1-2", "backgroundIdA": "4-1"}, {"backgroundId": "L_X-3"}, {"backgroundId": ""}]
    numbers = audit.clip_location_numbers(clips)
    assert numbers == {1, 4}
    assert audit.clip_only_numbers(3, numbers) == {4}
