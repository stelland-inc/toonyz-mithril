"""#968 child 1: the fixture passages load and the scorer reads a glossary correctly."""

from scripts.probe_character_source_facts import load_passages, score_passage


def test_fixture_shape():
    passages = load_passages()
    assert len(passages) == 20
    assert len({p["id"] for p in passages}) == 20
    groups = {}
    for p in passages:
        groups[p["group"]] = groups.get(p["group"], 0) + 1
    assert groups == {
        "pronoun_she": 4, "pronoun_he": 3, "title_kinship": 3, "mixed": 2,
        "no_cue": 2, "scene_state": 3, "present_day": 3,
    }


def _passage(pid):
    return next(p for p in load_passages() if p["id"] == pid)


def test_score_passes_clean_present_day_glossary():
    entities = [{"name": "수아", "type": "CHARACTER", "variants": [
        {"id": "C_SUA_PRESENT", "description": "25세, 단발", "gender": "female"},
        {"id": "C_SUA_CHILD", "description": "10세, 땋은 머리", "gender": "female"},
    ]}]
    row = score_passage(_passage("present_day_1"), entities)["rows"][0]
    assert row["gender_ok"] and row["present_ok"] and row["transient_ok"]


def test_score_flags_young_present_and_leaked_state():
    young = [{"name": "수아", "type": "CHARACTER", "variants": [
        {"id": "C_SUA_YOUNG", "description": "25세", "gender": "male"},
    ]}]
    row = score_passage(_passage("present_day_1"), young)["rows"][0]
    assert row["gender_ok"] is False and row["present_ok"] is False

    leaked = [{"name": "레온", "type": "CHARACTER", "variants": [
        {"id": "C_LEON_PRESENT", "description": "이마에 피, 땀에 젖음", "gender": "male"},
    ]}]
    row = score_passage(_passage("scene_state_1"), leaked)["rows"][0]
    assert row["transient_ok"] is False


def test_score_scar_must_stay():
    entities = [{"name": "가르시아", "type": "CHARACTER", "variants": [
        {"id": "C_GARCIA_PRESENT", "description": "건장한 용병", "gender": "male"},
    ]}]
    assert score_passage(_passage("scene_state_3"), entities)["rows"][0]["lasting_ok"] is False


def test_missing_character_is_reported():
    row = score_passage(_passage("no_cue_1"), [])["rows"][0]
    assert row["found"] is False
