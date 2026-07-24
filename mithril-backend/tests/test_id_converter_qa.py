"""Unit tests for the IdConverter deterministic rule-check QA harness (#658)."""

from app.core.id_converter_qa import (
    build_id_converter_qa_report,
    evaluate_dialogue_tag_leak_qa,
    evaluate_protagonist_qa,
    evaluate_tag_prefix_qa,
    repair_tag_prefixes,
)


def _clean_glossary() -> list[dict]:
    return [
        {
            "name": "Elisa",
            "type": "CHARACTER",
            "role": "main",
            "isProtagonist": True,
            "variants": [{"id": "C_ELISA_PRESENT", "description": "d"}],
        },
        {
            "name": "James",
            "type": "CHARACTER",
            "role": "supporting",
            "isProtagonist": False,
            "variants": [{"id": "C_JAMES_PRESENT", "description": "d"}],
        },
        {
            "name": "Demon Sword",
            "type": "ITEM",
            "role": "extra",
            "isProtagonist": False,
            "variants": [{"id": "I_DEMON_SWORD", "description": "d"}],
        },
        {
            "name": "Capital City",
            "type": "LOCATION",
            "role": "extra",
            "isProtagonist": False,
            "variants": [{"id": "L_CAPITAL_CITY", "description": "d"}],
        },
    ]


def test_tag_prefix_clean_pass() -> None:
    item = evaluate_tag_prefix_qa(_clean_glossary())
    assert item.status == "pass"
    assert item.metrics["violation_count"] == 0


def test_tag_prefix_violation() -> None:
    glossary = _clean_glossary()
    glossary[1]["variants"][0]["id"] = "X_JAMES_PRESENT"
    item = evaluate_tag_prefix_qa(glossary)
    assert item.status == "fail"
    assert item.metrics["violation_count"] == 1
    assert item.metrics["violations"][0]["variant_id"] == "X_JAMES_PRESENT"


def test_protagonist_exactly_one_pass() -> None:
    item = evaluate_protagonist_qa(_clean_glossary())
    assert item.status == "pass"
    assert item.metrics["protagonist_count"] == 1


def test_protagonist_zero_fails() -> None:
    glossary = _clean_glossary()
    glossary[0]["isProtagonist"] = False
    item = evaluate_protagonist_qa(glossary)
    assert item.status == "fail"
    assert item.metrics["protagonist_count"] == 0


def test_protagonist_multiple_fails() -> None:
    glossary = _clean_glossary()
    glossary[1]["isProtagonist"] = True
    item = evaluate_protagonist_qa(glossary)
    assert item.status == "fail"
    assert item.metrics["protagonist_count"] == 2


def test_dialogue_tag_leak_clean_pass() -> None:
    text = 'C_ELISA_PRESENT walked into the room. "Hello, James," she said.'
    item = evaluate_dialogue_tag_leak_qa(text)
    assert item.status == "pass"
    assert item.metrics["violation_count"] == 0


def test_dialogue_tag_leak_violation() -> None:
    text = 'C_ELISA_PRESENT walked in. "Hello, C_JAMES_PRESENT," she said.'
    item = evaluate_dialogue_tag_leak_qa(text)
    assert item.status == "fail"
    assert item.metrics["violation_count"] == 1
    assert item.metrics["violations"][0]["matched_tag"] == "C_JAMES_PRESENT"


def test_dialogue_tag_leak_empty_text() -> None:
    item = evaluate_dialogue_tag_leak_qa("")
    assert item.status == "pass"


def test_build_report_clean_pass() -> None:
    report = build_id_converter_qa_report(
        "job-1", _clean_glossary(), source_text='"Hello, James," Elisa said.'
    )
    assert report["overall_pass"] is True
    assert len(report["items"]) == 3
    assert all(item["status"] == "pass" for item in report["items"])


def test_build_report_never_raises_on_malformed_input() -> None:
    report = build_id_converter_qa_report("job-2", [{"type": "CHARACTER"}], source_text=None or "")
    assert isinstance(report, dict)
    assert report["overall_pass"] is False


# ---------------------------------------------------------------------------
# Repair-in-code: safe deterministic tag-prefix fix (#658)
# ---------------------------------------------------------------------------


def test_repair_prepends_missing_prefix() -> None:
    glossary = _clean_glossary()
    glossary[1]["variants"][0]["id"] = "JAMES_PRESENT"  # missing C_
    glossary[2]["variants"][0]["id"] = "DEMON_SWORD"    # missing I_
    repaired = repair_tag_prefixes(glossary)

    assert glossary[1]["variants"][0]["id"] == "C_JAMES_PRESENT"
    assert glossary[2]["variants"][0]["id"] == "I_DEMON_SWORD"
    assert len(repaired) == 2
    assert repaired[0]["old_id"] == "JAMES_PRESENT"
    assert repaired[0]["new_id"] == "C_JAMES_PRESENT"


def test_repair_leaves_clean_glossary_untouched() -> None:
    glossary = _clean_glossary()
    repaired = repair_tag_prefixes(glossary)
    assert repaired == []
    assert glossary[0]["variants"][0]["id"] == "C_ELISA_PRESENT"


def test_repair_skips_wrong_recognized_prefix_conflict() -> None:
    # I_ on a CHARACTER = genuine conflict, not a missing prefix -> leave for reroll
    glossary = _clean_glossary()
    glossary[1]["variants"][0]["id"] = "I_JAMES_PRESENT"
    repaired = repair_tag_prefixes(glossary)
    assert repaired == []
    assert glossary[1]["variants"][0]["id"] == "I_JAMES_PRESENT"


def test_repair_skips_unknown_entity_type() -> None:
    glossary = _clean_glossary()
    glossary[1]["type"] = "MYSTERY"
    glossary[1]["variants"][0]["id"] = "JAMES_PRESENT"
    repaired = repair_tag_prefixes(glossary)
    assert repaired == []
    assert glossary[1]["variants"][0]["id"] == "JAMES_PRESENT"


def test_repair_makes_prefix_check_pass_afterwards() -> None:
    glossary = _clean_glossary()
    glossary[1]["variants"][0]["id"] = "JAMES_PRESENT"
    repair_tag_prefixes(glossary)
    item = evaluate_tag_prefix_qa(glossary)
    assert item.status == "pass"


def test_build_report_surfaces_repaired_records() -> None:
    repaired = [{"entity_index": 0, "old_id": "X", "new_id": "C_X"}]
    report = build_id_converter_qa_report(
        "job-3", _clean_glossary(), source_text="", repaired=repaired
    )
    assert report["repaired"] == repaired
