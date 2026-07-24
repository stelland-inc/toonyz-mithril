"""Unit tests for the BgSheet deterministic rule-check QA harness (#662)."""

from app.core.bg_sheet_qa import (
    NOVEL_VIEW_CLAUSE,
    build_bg_sheet_qa_report,
    evaluate_angle_pair_distinct_qa,
    evaluate_banned_words_qa,
    evaluate_glossary_reuse_qa,
    evaluate_novel_view_clause_qa,
    repair_novel_view_clause,
    resolve_glossary_bg_id,
)


def _clean_prompt(subject: str = "a wooden bookshelf") -> str:
    return (
        f"Detect a large noticeable object at eye level and make a closeup of {subject}. "
        f"Distance: mid shot, object at ~40% of frame height. {NOVEL_VIEW_CLAUSE} "
        "No characters, no people. 2d anime background style."
    )


# ---------------------------------------------------------------------------
# Banned-word linter
# ---------------------------------------------------------------------------


def test_banned_words_clean_pass() -> None:
    item = evaluate_banned_words_qa({"Front View": _clean_prompt()})
    assert item.status == "pass"


def test_banned_words_person_violation() -> None:
    item = evaluate_banned_words_qa({"Front View": "A man stands near the window."})
    assert item.status == "fail"
    assert any(v["matched_word"] == "man" for v in item.metrics["violations"])


def test_banned_words_does_not_false_positive_on_substring() -> None:
    # "human" contains "man" as a substring but word-boundary matching must
    # still flag "human" itself as banned (it's in the list) without
    # double-flagging via a bare "man" match inside it.
    item = evaluate_banned_words_qa({"Front View": "A humanoid statue stands here."})
    assert item.status == "pass"


def test_banned_words_speech_bubble_phrase() -> None:
    item = evaluate_banned_words_qa({"Front View": "A wall with a speech bubble sticker."})
    assert item.status == "fail"
    assert any(v["matched_word"] == "speech bubble" for v in item.metrics["violations"])


def test_banned_words_empty_input_not_applicable() -> None:
    item = evaluate_banned_words_qa({})
    assert item.status == "not_applicable"


# ---------------------------------------------------------------------------
# Novel-view clause
# ---------------------------------------------------------------------------


def test_novel_view_clause_present_pass() -> None:
    item = evaluate_novel_view_clause_qa({"Front View": _clean_prompt()})
    assert item.status == "pass"


def test_novel_view_clause_missing_fail() -> None:
    item = evaluate_novel_view_clause_qa({"Front View": "A plain background prompt."})
    assert item.status == "fail"
    assert "Front View" in item.metrics["missing_angles"]


# ---------------------------------------------------------------------------
# N-3/N-4, N-7/N-8 object distinctness
# ---------------------------------------------------------------------------


def test_angle_pair_distinct_pass() -> None:
    item = evaluate_angle_pair_distinct_qa(
        {
            "Character A View": _clean_prompt("a wooden bookshelf"),
            "Character B View": _clean_prompt("a brass telescope on a tripod"),
        },
        "Character A View", "Character B View",
        item_id="n3_n4_object_distinct", label="N-3/N-4 distinct",
    )
    assert item.status == "pass"


def test_angle_pair_near_duplicate_fail() -> None:
    prompt = _clean_prompt("a wooden bookshelf")
    item = evaluate_angle_pair_distinct_qa(
        {"Character A View": prompt, "Character B View": prompt},
        "Character A View", "Character B View",
        item_id="n3_n4_object_distinct", label="N-3/N-4 distinct",
    )
    assert item.status == "fail"


def test_angle_pair_missing_sibling_not_applicable() -> None:
    item = evaluate_angle_pair_distinct_qa(
        {"Character A View": _clean_prompt()},
        "Character A View", "Character B View",
        item_id="n3_n4_object_distinct", label="N-3/N-4 distinct",
    )
    assert item.status == "not_applicable"


# ---------------------------------------------------------------------------
# Glossary number reuse
# ---------------------------------------------------------------------------


def test_glossary_reuse_no_conflict_pass() -> None:
    item = evaluate_glossary_reuse_qa("bg_5", "Throne Room", {"Armory": "bg_2"})
    assert item.status == "pass"


def test_glossary_reuse_same_id_pass() -> None:
    item = evaluate_glossary_reuse_qa("bg_5", "Throne Room", {"Throne Room": "bg_5"})
    assert item.status == "pass"


def test_glossary_reuse_conflict_fail() -> None:
    item = evaluate_glossary_reuse_qa("bg_9", "Throne Room", {"Throne Room": "bg_5"})
    assert item.status == "fail"
    assert item.metrics["existing_id"] == "bg_5"


def test_glossary_reuse_no_data_not_applicable() -> None:
    item = evaluate_glossary_reuse_qa("bg_5", "Throne Room", None)
    assert item.status == "not_applicable"


# ---------------------------------------------------------------------------
# Top-level report
# ---------------------------------------------------------------------------


def test_build_report_full_9_angle_set() -> None:
    prompts = {
        "Front View": _clean_prompt("a stone fountain"),
        "Character A View": _clean_prompt("a wooden bookshelf"),
        "Character B View": _clean_prompt("a brass telescope"),
        "Over-Shoulder A": _clean_prompt("an iron chandelier"),
        "Over-Shoulder B": _clean_prompt("a stained-glass window"),
    }
    report = build_bg_sheet_qa_report("job1", "bg_5", "Throne Room", prompts)
    assert report["overall_pass"] is True
    items_by_id = {i["item"]: i for i in report["items"]}
    assert items_by_id["n3_n4_object_distinct"]["status"] == "pass"
    assert items_by_id["n7_n8_object_distinct"]["status"] == "pass"
    assert items_by_id["glossary_number_reuse"]["status"] == "not_applicable"


def test_build_report_single_angle_degrades_pair_checks() -> None:
    report = build_bg_sheet_qa_report(
        "job1", "bg_5", "Throne Room", {"Front View": _clean_prompt()},
    )
    items_by_id = {i["item"]: i for i in report["items"]}
    assert items_by_id["n3_n4_object_distinct"]["status"] == "not_applicable"
    assert items_by_id["n7_n8_object_distinct"]["status"] == "not_applicable"
    assert items_by_id["banned_word_linter"]["status"] == "pass"


# ---------------------------------------------------------------------------
# Repair-in-code: append novel-view clause + resolve glossary bg_id (#662)
# ---------------------------------------------------------------------------


def test_repair_novel_view_appends_when_missing() -> None:
    prompt = "Closeup of a wooden bookshelf. No characters, no people."
    new, changed = repair_novel_view_clause(prompt)
    assert changed is True
    assert NOVEL_VIEW_CLAUSE in new
    assert new.startswith(prompt)


def test_repair_novel_view_idempotent_when_present() -> None:
    prompt = _clean_prompt()
    new, changed = repair_novel_view_clause(prompt)
    assert changed is False
    assert new == prompt


def test_repair_novel_view_then_check_passes() -> None:
    prompt = "Closeup of a stone fountain. No characters, no people."
    new, _ = repair_novel_view_clause(prompt)
    item = evaluate_novel_view_clause_qa({"Front View": new})
    assert item.status == "pass"


def test_repair_novel_view_empty_prompt() -> None:
    new, changed = repair_novel_view_clause("")
    assert changed is True
    assert new == NOVEL_VIEW_CLAUSE


def test_resolve_glossary_bg_id_overwrites_conflict() -> None:
    bg_id, changed = resolve_glossary_bg_id("bg_9", "Throne Room", {"Throne Room": "bg_5"})
    assert changed is True
    assert bg_id == "bg_5"


def test_resolve_glossary_bg_id_no_change_when_matching() -> None:
    bg_id, changed = resolve_glossary_bg_id("bg_5", "Throne Room", {"Throne Room": "bg_5"})
    assert changed is False
    assert bg_id == "bg_5"


def test_resolve_glossary_bg_id_no_change_when_absent() -> None:
    bg_id, changed = resolve_glossary_bg_id("bg_9", "New Cavern", {"Throne Room": "bg_5"})
    assert changed is False
    assert bg_id == "bg_9"


def test_resolve_glossary_bg_id_no_glossary() -> None:
    bg_id, changed = resolve_glossary_bg_id("bg_9", "Throne Room", None)
    assert changed is False
    assert bg_id == "bg_9"


def test_build_report_surfaces_repaired_records() -> None:
    repaired = [{"bg_angle": "Front View", "field": "prompt", "reason": "appended_novel_view_clause"}]
    report = build_bg_sheet_qa_report(
        "job1", "bg_5", "Throne Room", {"Front View": _clean_prompt()}, repaired=repaired,
    )
    assert report["repaired"] == repaired
