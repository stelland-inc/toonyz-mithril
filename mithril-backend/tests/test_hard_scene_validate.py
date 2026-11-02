"""#971 R3/R4: a tag is accepted only with a real quote from the action text; everything else is withheld."""

import json

import pytest

from app.core.hard_scene import (
    BLOCKED,  # noqa: F401  (reason vocabulary the handler uses)
    CODE_CONFLICT,
    INVALID_RESPONSE,
    NEEDS_REVIEW,
    UNBACKED_EVIDENCE,
    HardSceneAssessment,
    TextAssessment,
    effective_da_text,
    grade,
    parse_response,
    text_hash,
    validate,
)

BEAT_DA = {
    "staticDescription": "A rain-soaked rooftop at night",
    "beats": [
        {"t": 0, "action": "Mina does not touch the railing as she turns."},
        {"t": 2, "action": "Joon catches her wrist and pulls her close."},
    ],
    "cameraMove": "slow push-in on both faces",
    "lightingNotes": "neon glow",
    "styleMood": "noir",
}
BEAT = effective_da_text(BEAT_DA, "A")
LEGACY_NARRATIVE = effective_da_text(
    {"narrativeAction": "Mina shoves Joon back hard.", "dynamicDescriptionA": "whip pan to the door", "staticDescription": "A narrow alley", "styleMood": "gritty"},
    "A",
)
LEGACY_PLAIN = effective_da_text(
    {"dynamicDescriptionA": "She hands him the sealed letter.", "staticDescription": "A quiet kitchen", "styleMood": "warm"}, "A"
)


def item(codes, evidence, needs_review=False, reasons=None):
    return {
        "clip_key": "c1",
        "codes": codes,
        "evidence": [{"code": c, "quote": q} for c, q in evidence],
        "needs_review": needs_review,
        "review_reasons": reasons or [],
    }


def test_valid_tag_passes_with_one_quote_per_code():
    v = validate(item(["A2"], [("A2", "Joon catches her wrist")]), BEAT)
    assert v.ok and v.codes == ["A2"] and v.evidence[0].quote == "Joon catches her wrist"


def test_no_codes_and_no_evidence_is_a_valid_level_zero_input():
    v = validate(item([], []), BEAT)
    assert v.ok and v.codes == []
    assert grade(v.codes).level == 0


def test_duplicate_codes_are_counted_once():
    v = validate(item(["A2", "A2"], [("A2", "Joon catches her wrist"), ("A2", "pulls her close")]), BEAT)
    assert v.ok and v.codes == ["A2"] and len(v.evidence) == 1


@pytest.mark.parametrize(
    "response, reason",
    [
        (item(["A2"], [("A2", "Joon grabs her wrist tightly")]), UNBACKED_EVIDENCE),  # quote not in text
        (item(["A2"], []), UNBACKED_EVIDENCE),  # code without evidence
        (item([], [("A2", "Joon catches her wrist")]), UNBACKED_EVIDENCE),  # evidence for an untagged code
        (item(["A2"], [("A2", "Joon")]), UNBACKED_EVIDENCE),  # under 8 chars
        (item(["A2"], [("A2", "Joon catches her wrist and pulls her close." + "x" * 200)]), UNBACKED_EVIDENCE),
        (item(["Z"], [("Z", "Joon catches her wrist")]), INVALID_RESPONSE),  # unknown code
        (item(["D"], [("D", "A rain-soaked rooftop")]), INVALID_RESPONSE),  # D is never a tag
        (item(["A1", "A2"], [("A1", "Joon catches her wrist"), ("A2", "Joon catches her wrist")]), CODE_CONFLICT),
        (item(["A2"], [("A2", "Joon catches her wrist")], needs_review=True, reasons=["unclear"]), NEEDS_REVIEW),
        ({"clip_key": "c1", "codes": ["A2"]}, INVALID_RESPONSE),  # no evidence field
        ({"clip_key": "c1", "codes": [], "evidence": [], "review_reasons": []}, INVALID_RESPONSE),  # no needs_review
        (None, INVALID_RESPONSE),
        ("A2", INVALID_RESPONSE),
        ({}, INVALID_RESPONSE),
    ],
)
def test_bad_response_is_withheld_never_trimmed(response, reason):
    v = validate(response, BEAT)
    assert not v.ok and v.reason == reason and v.codes == []


def test_a1_and_a2_on_different_quotes_are_allowed():
    v = validate(item(["A1", "A2"], [("A1", "does not touch the railing"), ("A2", "Joon catches her wrist")]), BEAT)
    # "does not touch" is a negation the model should not tag, but that is the model's call; the
    # validator's job is that both quotes are real and in the action text.
    assert v.ok and v.codes == ["A1", "A2"]


@pytest.mark.parametrize("quote", ["slow push-in on both faces", "Avoid: cuts", "neon glow", "noir"])
def test_quote_only_in_camera_light_style_or_avoid_is_rejected_beat(quote):
    v = validate(item(["C"], [("C", quote)]), BEAT)
    assert not v.ok and v.reason == UNBACKED_EVIDENCE


def test_legacy_narrative_accepts_action_and_setting_not_camera_or_style():
    assert validate(item(["A2"], [("A2", "Mina shoves Joon back hard")]), LEGACY_NARRATIVE).ok
    assert validate(item(["C"], [("C", "A narrow alley")]), LEGACY_NARRATIVE).ok
    assert not validate(item(["C"], [("C", "whip pan to the door")]), LEGACY_NARRATIVE).ok
    assert not validate(item(["C"], [("C", "gritty gritty")]), LEGACY_NARRATIVE).ok


def test_legacy_plain_accepts_dynamic_and_static_not_style():
    assert validate(item(["B"], [("B", "hands him the sealed letter")]), LEGACY_PLAIN).ok
    assert validate(item(["C"], [("C", "A quiet kitchen")]), LEGACY_PLAIN).ok
    assert not validate(item(["B"], [("B", "Style & Mood: warm")]), LEGACY_PLAIN).ok


def test_quote_matches_after_normalization():
    text = "Hall, one continuous shot.\r\nJoon catches her wrist.\r\nAvoid: cuts"
    assert validate(item(["A2"], [("A2", "Joon catches her wrist")]), text).ok


def test_review_reasons_are_capped():
    v = validate(item(["A2"], [("A2", "Joon catches her wrist")], True, ["r" * 500, "b", "c", "d"]), BEAT)
    assert v.reason == NEEDS_REVIEW and len(v.review_reasons) == 3 and len(v.review_reasons[0]) == 200


def test_parse_response_handles_bad_json_empty_and_missing_keys():
    good = {"results": [item([], [])]}
    assert parse_response(good, ["c1"])["c1"] is not None
    assert parse_response(json.dumps(good), ["c1"])["c1"] is not None
    assert parse_response([item([], [])], ["c1"])["c1"] is not None
    assert parse_response("{not json", ["c1"]) == {"c1": None}
    assert parse_response({}, ["c1"]) == {"c1": None}
    assert parse_response(None, ["c1"]) == {"c1": None}
    assert parse_response(good, ["c1", "c2"]) == {"c1": good["results"][0], "c2": None}
    twice = {"results": [item([], []), item([], [])]}
    assert parse_response(twice, ["c1"]) == {"c1": None}  # a repeated key is ambiguous


def test_assessment_doc_shape_and_size_cap():
    v = validate(item(["A2"], [("A2", "Joon catches her wrist")]), BEAT)
    ok = TextAssessment.from_result(v, grade(v.codes))
    bad = TextAssessment.from_result(validate(None, BEAT), grade([]))
    doc = HardSceneAssessment("0.1-m1", "v1", "gemini-2.5-flash", "2026-10-27T00:00:00Z", "job1", {text_hash(BEAT): ok, "h2": bad}).to_doc()
    assert doc["dChecked"] is False
    assert doc["byText"][text_hash(BEAT)]["level"] == 2
    assert doc["byText"]["h2"] == {"status": "withheld", "level": None, "codes": [], "evidence": [], "reviewReasons": [], "withheldReason": INVALID_RESPONSE}
    with pytest.raises(ValueError):
        HardSceneAssessment("0.1-m1", "v1", "m", "t", "j", {str(i): ok for i in range(5)}).to_doc()
    oversized = TextAssessment("withheld", review_reasons=["y" * 200] * 3, withheld_reason=NEEDS_REVIEW, codes=["A2"] * 2000)
    with pytest.raises(ValueError):
        HardSceneAssessment("0.1-m1", "v1", "m", "t", "j", {"h": oversized}).to_doc()


def test_withheld_when_grade_has_no_level():
    v = validate(item([], []), BEAT)
    strict = grade(v.codes, "0.1")
    assert TextAssessment.from_result(v, strict).withheld_reason == "no_location_path"
