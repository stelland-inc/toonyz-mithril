"""Unit tests for the IdConverter deterministic rule-check QA harness (#658)."""

from app.core.id_converter_qa import (
    build_id_converter_qa_report,
    evaluate_dialogue_tag_leak_qa,
    evaluate_protagonist_qa,
    evaluate_tag_prefix_qa,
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
