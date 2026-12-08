"""CD-109 mutation remediation (2026-12-09) for the keyframe acceptance gate, its Step 6 use and the Step 5 identity and
shot-spec helpers: ``rc3_keyframe_acceptance``, ``rc3_video`` (CD-109 lines), ``rc3_identity`` (edge references) and
``rc3_shot_spec`` (CD-109 lines).

The reason codes, the schema and the reason texts are stored on keyframe docs and shown to people, so they are pinned
literally here, and every reason's ``detail`` and ``source`` is compared whole. Synthetic data only (Mina, Jun).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.config import get_settings
from app.core import rc3_identity, rc3_shot_spec, rc3_video
from app.core import rc3_keyframe_acceptance as ka

# --- the stored words ---------------------------------------------------------------------------------------------


def test_the_schema_statuses_and_every_code_are_pinned_literally():
    assert (ka.SCHEMA, ka.PASSED, ka.REVIEW, ka.FAILED) == ("rc4.keyframe_acceptance.v1", "passed", "review", "failed")
    assert ka.FAILED_CODES == (
        "KEYFRAME_NOT_DRAWN", "KEYFRAME_DRAW_ERROR", "VISUAL_QA_HARD_FINDING", "VISUAL_QA_UNANSWERED",
        "SPEC_PERSON_ADDED", "SPEC_PERSON_DROPPED", "REFERENCE_SHEETS_MISSING", "BACKGROUND_PEOPLE_CHECK_FAILED",
    )
    assert ka.REVIEW_CODES == (
        "VISUAL_QA_SOFT_FINDING", "VISUAL_QA_UNSURE", "VISUAL_QA_OVERRULED", "VISUAL_QA_NOT_RECORDED",
        "VISUAL_QA_ERROR", "PROVIDER_TEXT_FLAGGED", "FAR_SIDE_HAS_NO_PICTURE", "DOOR_SWING_UNKNOWN",
        "STAGING_NOT_SENT", "CLOSE_UP_PARTNER_NOT_READ", "ENV_TRACE_ERROR", "ENV_TRACE_WARNING",
    )
    named = {
        "NOT_DRAWN": "KEYFRAME_NOT_DRAWN", "DRAW_ERROR": "KEYFRAME_DRAW_ERROR", "QA_HARD": "VISUAL_QA_HARD_FINDING",
        "QA_UNANSWERED": "VISUAL_QA_UNANSWERED", "SPEC_PERSON_ADDED": "SPEC_PERSON_ADDED",
        "SPEC_PERSON_DROPPED": "SPEC_PERSON_DROPPED", "SHEETS_MISSING": "REFERENCE_SHEETS_MISSING",
        "BACKGROUND_PEOPLE_CHECK_FAILED": "BACKGROUND_PEOPLE_CHECK_FAILED", "QA_SOFT": "VISUAL_QA_SOFT_FINDING",
        "QA_UNSURE": "VISUAL_QA_UNSURE", "QA_OVERRULED": "VISUAL_QA_OVERRULED",
        "QA_NOT_RECORDED": "VISUAL_QA_NOT_RECORDED", "QA_ERROR": "VISUAL_QA_ERROR",
        "PROVIDER_TEXT_FLAGGED": "PROVIDER_TEXT_FLAGGED", "FAR_SIDE_HAS_NO_PICTURE": "FAR_SIDE_HAS_NO_PICTURE",
        "DOOR_SWING_UNKNOWN": "DOOR_SWING_UNKNOWN", "STAGING_NOT_SENT": "STAGING_NOT_SENT",
        "PARTNER_NOT_READ": "CLOSE_UP_PARTNER_NOT_READ", "ENV_TRACE_ERROR": "ENV_TRACE_ERROR",
        "ENV_TRACE_WARNING": "ENV_TRACE_WARNING",
    }
    assert {name: getattr(ka, name) for name in named} == named
    assert (ka.HARD, ka.SOFT) == ("hard", "soft")
    assert ka.FAILING_WARNINGS == ("BACKGROUND_PEOPLE_CHECK_FAILED",)
    assert ka.REVIEW_WARNINGS == ("FAR_SIDE_HAS_NO_PICTURE", "DOOR_SWING_UNKNOWN", "STAGING_NOT_SENT")
    assert ka.INFORMATIONAL_WARNINGS == ("PLACE_RECORD_FROM_OLD_PICTURE", "STATE_SHEET_REPLACED")
    assert rc3_video.NOT_APPROVED == "NOT_APPROVED"


def _done(**extra):
    return {"status": "done", "imageKey": "k1", **extra}


def _reasons(frame, **kw):
    return [(r["code"], r["detail"], r["source"]) for r in ka.evaluate(frame, **kw)["reasons"]]


# --- evaluate: the frame itself -------------------------------------------------------------------------------------


def test_a_frame_that_is_not_a_dict_is_not_drawn():
    assert ka.evaluate(None) == {"schema": "rc4.keyframe_acceptance.v1", "status": "failed", "reasons": [
        {"code": "KEYFRAME_NOT_DRAWN", "detail": "status None, image none", "source": "frame"}]}
    assert _reasons(["k1"]) == [("KEYFRAME_NOT_DRAWN", "status None, image none", "frame")]


def test_the_not_drawn_detail_says_the_status_and_whether_an_image_is_set():
    assert _reasons({"status": "drawing", "imageKey": "k1"}) == [
        ("KEYFRAME_NOT_DRAWN", "status 'drawing', image set", "frame")]
    assert _reasons({"status": "done", "imageKey": ""}) == [("KEYFRAME_NOT_DRAWN", "status 'done', image none", "frame")]


def test_a_draw_error_partner_error_and_trace_error_are_cut_to_300_characters():
    long = "e" * 299 + "XYZ"
    assert _reasons(_done(error=f"  {long}  ")) == [("KEYFRAME_DRAW_ERROR", "e" * 299 + "X", "frame")]
    assert _reasons(_done(partnersError=long)) == [("CLOSE_UP_PARTNER_NOT_READ", "e" * 299 + "X", "frame")]
    assert _reasons(_done(envTrace={"error": long})) == [("ENV_TRACE_ERROR", "e" * 299 + "X", "envTrace")]


def test_a_flagged_provider_text_names_its_hangul_share():
    assert _reasons(_done(providerTextCheck={"flagged": True, "hangulShare": 0.62})) == [
        ("PROVIDER_TEXT_FLAGGED", "Hangul share 0.62", "providerTextCheck")]
    assert _reasons(_done(providerTextCheck={"flagged": False, "hangulShare": 0.9})) == []
    assert _reasons(_done(providerTextCheck=None)) == []


# --- evaluate: the visual check -------------------------------------------------------------------------------------


def test_each_finding_detail_is_worded_whole():
    findings = [
        {"id": "q1", "kind": "count", "severity": "hard", "seen": " two people ", "expected": "one", "correction": ""},
        {"kind": "expression", "severity": "soft", "seen": "smiling", "expected": "crying", "correction": " frown "},
        {"id": "q3", "severity": "hard", "seen": None, "expected": "no text", "overruledBy": "gemini-pro",
         "correction": "   "},
        {"id": "q4", "kind": "holding", "severity": "soft", "unsure": True, "seen": "?", "expected": "a phone"},
    ]
    assert _reasons(_done(visualQa={"findings": findings, "level": "hard"})) == [
        ("VISUAL_QA_HARD_FINDING", "q1 count: seen 'two people', expected 'one'", "visualQa"),
        ("VISUAL_QA_SOFT_FINDING", "expression: seen 'smiling', expected 'crying'; correction: frown", "visualQa"),
        ("VISUAL_QA_UNSURE", "q4 holding: seen '?', expected 'a phone'", "visualQa"),
        ("VISUAL_QA_OVERRULED", "q3: seen '', expected 'no text'; overruled by gemini-pro", "visualQa"),
    ]


def test_a_finding_that_is_not_a_dict_is_skipped():
    qa = {"findings": ["q1 failed", None, {"id": "q2", "kind": "edge", "severity": "soft", "seen": "a", "expected": "b"}]}
    assert _reasons(_done(visualQa=qa)) == [("VISUAL_QA_SOFT_FINDING", "q2 edge: seen 'a', expected 'b'", "visualQa")]


def test_a_hard_level_with_no_hard_finding_is_a_hard_reason_of_its_own():
    assert _reasons(_done(visualQa={"level": "hard", "findings": []})) == [
        ("VISUAL_QA_HARD_FINDING", "the check's level is hard", "visualQa")]


def test_one_unanswered_question_is_enough():
    assert _reasons(_done(visualQa={"findings": [], "asked": 4, "unanswered": 1})) == [
        ("VISUAL_QA_UNANSWERED", "1 of 4 questions had no answer", "visualQa")]
    assert _reasons(_done(visualQa={"findings": [], "asked": 4, "unanswered": 0})) == []
    assert _reasons(_done(visualQa={"findings": [], "asked": 4, "unanswered": True})) == []


def test_a_check_error_is_cut_to_300_characters():
    assert _reasons(_done(visualQa={"error": "x" * 299 + "AB"})) == [("VISUAL_QA_ERROR", "x" * 299 + "A", "visualQa")]


def test_no_check_recorded_and_a_stale_check_are_worded_apart():
    assert _reasons(_done(), qa_expected=True) == [("VISUAL_QA_NOT_RECORDED", "no check is recorded", "visualQa")]
    stale = _done(drawnAt="2026-12-09T10:00:10Z", visualQa={"findings": [], "checkedAt": "2026-12-09T10:00:05Z"})
    assert _reasons(stale, qa_expected=True) == [
        ("VISUAL_QA_NOT_RECORDED", "the check recorded is for an earlier draw", "visualQa")]
    assert _reasons(stale) == []


@pytest.mark.parametrize(("checked", "drawn"), [
    (None, "2026-12-09T10:00:10+00:00"),  # no check time
    ("2026-12-09T10:00:05+00:00", None),  # no draw time
    ("not a date", "2026-12-09T10:00:10+00:00"),  # unreadable check time
    ("2026-12-09T10:00:05+00:00", "later"),  # unreadable draw time
    ("2026-12-09T10:00:05", "2026-12-09T10:00:10+00:00"),  # naive against aware
    ("2026-12-09T10:00:05+00:00", "2026-12-09T10:00:10"),  # aware against naive
    (12345, "2026-12-09T10:00:10+00:00"),  # not text
    ("", "2026-12-09T10:00:10+00:00"),
])
def test_a_check_whose_times_cannot_be_compared_is_read(checked, drawn):
    qa = {"findings": [], "checkedAt": checked}
    assert ka._stale({"drawnAt": drawn}, qa) is False
    assert _reasons(_done(drawnAt=drawn, visualQa=qa), qa_expected=True) == []


def test_stale_compares_times_written_with_a_z():
    assert ka._when("2026-12-09T10:00:05Z") == ka._when("2026-12-09T10:00:05+00:00")
    assert ka._stale({"drawnAt": "2026-12-09T10:00:10Z"}, {"checkedAt": "2026-12-09T10:00:05Z"}) is True
    assert ka._stale({"drawnAt": "2026-12-09T10:00:05Z"}, {"checkedAt": "2026-12-09T10:00:10Z"}) is False
    assert ka._when("never") is None and ka._when(None) is None


# --- evaluate: who is in the frame ----------------------------------------------------------------------------------


def test_the_spec_check_reasons_are_worded_whole():
    frame = _done(shotSpec={"visibleCast": [{"entityId": "C_JUN"}]},
                  specCheck={"added": ["CHAR:C_MINA", "ITEM:I_PHONE"], "dropped": ["CHAR:C_JUN", "CHAR:C_X"]})
    assert _reasons(frame) == [
        ("SPEC_PERSON_ADDED", "CHAR:C_MINA is in the frame but the storyboard did not name them", "specCheck"),
        ("SPEC_PERSON_DROPPED", "CHAR:C_JUN is in the frame but their sheet was not sent", "specCheck"),
    ]


def test_a_visible_cast_entry_that_is_not_a_dict_is_ignored():
    frame = _done(shotSpec={"visibleCast": ["C_JUN", None, {"entityId": "C_MINA"}, {"entityId": ""}]},
                  missing=["C_JUN", "C_MINA"])
    assert _reasons(frame) == [("REFERENCE_SHEETS_MISSING", "C_MINA", "frame")]


def test_missing_reads_bare_ids_and_char_ids_and_lists_them_joined():
    frame = _done(shotSpec={"visibleCast": [{"entityId": "C_LEX"}, {"entityId": "C_MINA"}, {"entityId": "LOC:L1"}]},
                  missing=["C_LEX", "CHAR:C_MINA", "LOC:L1", "ITEM:C_MINA"])
    assert _reasons(frame) == [("REFERENCE_SHEETS_MISSING", "C_LEX, CHAR:C_MINA", "frame")]


# --- evaluate: the environment trace -------------------------------------------------------------------------------


def test_a_far_side_warning_names_each_door_and_zone():
    trace = {"warnings": ["FAR_SIDE_HAS_NO_PICTURE"],
             "farSide": [{"door": " front door ", "zone": "zone_hall"}, "junk", {"door": "back door", "zone": None}]}
    assert _reasons(_done(envTrace=trace)) == [
        ("FAR_SIDE_HAS_NO_PICTURE", "front door (zone_hall); back door ()", "envTrace")]


def test_a_far_side_warning_with_no_readable_door_is_its_code():
    assert _reasons(_done(envTrace={"warnings": ["FAR_SIDE_HAS_NO_PICTURE"], "farSide": ["junk"]})) == [
        ("FAR_SIDE_HAS_NO_PICTURE", "FAR_SIDE_HAS_NO_PICTURE", "envTrace")]
    assert _reasons(_done(envTrace={"warnings": ["FAR_SIDE_HAS_NO_PICTURE"]})) == [
        ("FAR_SIDE_HAS_NO_PICTURE", "FAR_SIDE_HAS_NO_PICTURE", "envTrace")]


def test_far_side_doors_are_read_for_that_warning_only():
    trace = {"warnings": ["DOOR_SWING_UNKNOWN", "BACKGROUND_PEOPLE_CHECK_FAILED", "NEW_WARNING"],
             "farSide": [{"door": "front door", "zone": "zone_hall"}]}
    assert _reasons(_done(envTrace=trace)) == [
        ("BACKGROUND_PEOPLE_CHECK_FAILED", "BACKGROUND_PEOPLE_CHECK_FAILED", "envTrace"),
        ("DOOR_SWING_UNKNOWN", "DOOR_SWING_UNKNOWN", "envTrace"),
        ("ENV_TRACE_WARNING", "NEW_WARNING", "envTrace"),
    ]


# --- acknowledgements ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("approval", ["yes", ["VISUAL_QA_SOFT_FINDING"], 1, None, {"acknowledgedReasons": "x"}])
def test_an_approval_that_is_not_a_dict_or_lists_nothing_acknowledges_nothing(approval):
    acceptance = ka.evaluate(_done(visualQa={"findings": [{"severity": "soft", "seen": "a", "expected": "b"}]}))
    assert [r["code"] for r in ka.to_review(acceptance, approval)] == ["VISUAL_QA_SOFT_FINDING"]
    assert ka._acknowledged(approval) == set()


# --- rc3_video: Step 6 -----------------------------------------------------------------------------------------------


def _frame(shot="A", key="k1", **extra):
    doc = {"shotId": shot, "status": "done", "imageKey": key, "prompt": f"S-{shot}\n\nV-{shot}",
           "imageUrl": f"https://cdn/{key}.png", "approval": {"imageKey": key, "storyboardDigest": "d1"},
           "error": None, "missing": []}
    doc.update(extra)
    return doc


def _storyboard(shots=("A",)):
    return {"storyboardDigest": "d1", "storyboard": {"frames": [
        {"shot_id": s, "start_state": f"S-{s}", "visual_instruction": f"V-{s}"} for s in shots]}}


@pytest.fixture
def gate_on(monkeypatch):
    settings = get_settings()
    for name in ("rc3_step45_consistency_enabled", "rc3_handoff_carry_enabled", "rc3_scene_graph_enabled"):
        monkeypatch.setattr(settings, name, True)
    monkeypatch.setattr(settings, "rc3_visual_qa_enabled", False)


def test_the_gate_expects_no_check_when_the_visual_check_setting_is_absent(monkeypatch):
    on = SimpleNamespace(rc3_step45_consistency_enabled=True, rc3_handoff_carry_enabled=True,
                         rc3_scene_graph_enabled=True)
    monkeypatch.setattr("app.config.get_settings", lambda: on)
    assert rc3_video._acceptance_gate() == (True, False)


def test_not_ready_words_each_reason_whole_and_puts_the_approval_first(gate_on):
    unapproved = _frame("B", approval=None, envTrace={"warnings": ["BACKGROUND_PEOPLE_CHECK_FAILED"]})
    not_ready = rc3_video.storyboard_not_ready(_storyboard(("B", "C")), [unapproved])
    assert not_ready == [
        {"shotId": "B", "acceptance": "failed", "reasons": [
            {"code": "NOT_APPROVED", "detail": "no approval of the current image", "source": "approval"},
            {"code": "BACKGROUND_PEOPLE_CHECK_FAILED", "detail": "BACKGROUND_PEOPLE_CHECK_FAILED",
             "source": "envTrace"}]},
        {"shotId": "C", "acceptance": None, "reasons": [
            {"code": "KEYFRAME_NOT_DRAWN", "detail": "no frame", "source": "frame"}]},
    ]
    assert rc3_video.not_ready_summary(not_ready) == (
        "B (failed: NOT_APPROVED, BACKGROUND_PEOPLE_CHECK_FAILED); C (no frame: KEYFRAME_NOT_DRAWN)")


def test_not_ready_compares_no_references_unless_given_live_sheets(gate_on):
    sent = [{"assetId": "CHAR:C_MINA", "role": "sheet", "imageRef": "https://cdn/m.png"}]
    frame = _frame("A", references=sent, inputReferences=sent)
    assert rc3_video.storyboard_not_ready(_storyboard(), [frame]) == []


def test_not_ready_summary_lists_a_code_once():
    shot = {"shotId": "A", "acceptance": "review", "reasons": [{"code": "DOOR_SWING_UNKNOWN"}, {"code": "X"},
                                                               {"code": "DOOR_SWING_UNKNOWN"}]}
    assert rc3_video.not_ready_summary([shot]) == "A (review: DOOR_SWING_UNKNOWN, X)"
    assert rc3_video.not_ready_summary([]) == ""


# --- rc3_identity: hair and outfit only -------------------------------------------------------------------------------


def test_the_hair_and_outfit_labels_are_worded_whole():
    assert rc3_identity.EDGE_MARK == "edge"
    assert rc3_identity.hair_outfit_label("Mina") == "Mina's hair and outfit only (never copy or show the face)"
    assert rc3_identity.hair_outfit_label("Mina", edge=True) == (
        "Mina's hair and outfit only (at the frame edge only; never copy or show the face)")


def test_edge_references_read_a_reference_with_no_role_as_a_sheet_and_pass_other_roles_through():
    bare = {"assetId": "CHAR:C_MINA", "imageRef": "s"}
    background = {"assetId": "CHAR:C_MINA", "role": "background", "imageRef": "b"}
    item = {"assetId": "ITEM:C_MINA", "role": "sheet", "imageRef": "i"}
    no_id = {"role": "sheet", "imageRef": "n"}
    out = rc3_identity.edge_references([bare, background, item, no_id], {"C_MINA": "Mina"})
    assert out == [{**bare, "edge": True, "name": "Mina's hair and outfit only (at the frame edge only; never copy or "
                                                  "show the face)"}, background, item, no_id]


def test_edge_references_split_the_asset_id_once():
    ref = {"assetId": "CHAR:C_MINA:v2", "role": "sheet", "imageRef": "s"}
    assert rc3_identity.edge_references([ref], {"C_MINA:v2": "Mina"})[0]["edge"] is True
    assert rc3_identity.edge_references([ref], {"C_MINA": "Mina"}) == [ref]


# --- rc3_shot_spec ----------------------------------------------------------------------------------------------------


def test_validate_keeps_an_edge_partners_sheet_in_its_place():
    spec = {"visibleCast": [{"entityId": "C_JUN"}], "knownCharacters": ["C_JUN", "C_MINA"]}
    sources = {"CHAR:C_MINA": {"imageRef": "m"}, "CHAR:C_JUN": {"imageRef": "j"}}
    out = rc3_shot_spec.validate(spec, ["CHAR:C_MINA", "CHAR:C_JUN", "BG:L1"], sources, partners=["C_MINA"])
    assert out == {"assetIds": ["CHAR:C_MINA", "CHAR:C_JUN", "BG:L1"], "missing": [], "added": [], "dropped": [],
                   "partners": ["CHAR:C_MINA"]}
    assert "partners" not in rc3_shot_spec.validate(spec, ["CHAR:C_JUN"], sources)


def test_the_prose_framing_head_is_worded_whole():
    assert rc3_shot_spec.FRAMING_HEAD_PROSE == (
        "FRAMING (this shot's camera; it wins over how the background picture is framed and over any shot size or "
        "angle named in the text below)")
    spec = {"framing": {"size": "CU", "angle": "eye"}, "visibleCast": []}
    assert rc3_shot_spec.framing_line(spec, prose=True).startswith(rc3_shot_spec.FRAMING_HEAD_PROSE + ": ")
    assert rc3_shot_spec.framing_line(spec).startswith(rc3_shot_spec.FRAMING_HEAD + ": ")
