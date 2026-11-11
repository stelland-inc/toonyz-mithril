"""#1016: the place-ID probe's pure classifier."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from probe_rc3_place_ids import (  # noqa: E402
    classify_location_id,
    glossary_location_ids,
    summarize_locations,
)

GLOSSARY = {"L_HOSPITAL_PRESENT", "L_SCHOOL_PRESENT"}


def test_classify_glossary_new_other():
    assert classify_location_id("L_HOSPITAL_PRESENT", GLOSSARY) == "glossary"
    assert classify_location_id("L_NEW_ALLEY", GLOSSARY) == "new"
    assert classify_location_id("L_HOSPITAL_ER", GLOSSARY) == "other"


def test_empty_glossary_only_new_marker_is_not_other():
    assert classify_location_id("L_NEW_ALLEY", set()) == "new"
    assert classify_location_id("L_HOSPITAL_PRESENT", set()) == "other"


def test_glossary_wins_over_new_prefix():
    assert classify_location_id("L_NEW_X", {"L_NEW_X"}) == "glossary"


def test_glossary_location_ids_filters_type():
    entries = [
        {"id": "L_HOSPITAL_PRESENT", "type": "LOCATION"},
        {"id": "C_KIM_PRESENT", "type": "CHARACTER"},
        {"id": "L_SCHOOL_PRESENT", "type": "location"},
    ]
    assert glossary_location_ids(entries) == GLOSSARY


def test_summarize_locations():
    pack = {
        "locations": [
            {"location_id": "L_HOSPITAL_ER", "source_refs": ["P0001", "P0002"], "facts": []},
            {"location_id": "L_SCHOOL_PRESENT", "facts": []},
        ]
    }
    rows = summarize_locations(pack, GLOSSARY)
    assert [r["class"] for r in rows] == ["other", "glossary"]
    assert rows[0]["source_refs"] == ["P0001", "P0002"]
    assert rows[1]["source_refs"] == []
    assert summarize_locations({}, GLOSSARY) == []
