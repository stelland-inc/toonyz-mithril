"""More checks of the offline comparer (``app/core/rc4_shot_record_compare.py``), written to make each branch observable: a
golden run of ``compare`` over invented requests, then one behaviour per test. Invented people (C_MINA/C_JUN, 미나/준호),
offline, $0.

The golden file is ``tests/fixtures/shot_record_v2_compare/golden.json``. After a deliberate change of the comparer's
output, write it again with ``SHOT_RECORD_COMPARE_GOLDEN_WRITE=1 pytest tests/test_rc4_shot_record_compare_mut.py`` and
read the diff before committing it.
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path

import pytest

from app.core import rc4_shot_record_compare as cmp
from app.core import rc4_shot_record_v2 as v2
from app.core.rc3_handoff_carry import AJAR_GLOSS
from app.core.rc3_scene_graph import HIDDEN_FACE_CUE
from tests.test_rc4_shot_record_compare import (
    clip_of,
    frame_of,
    readers,  # noqa: F401 - the readers the record is built with (autouse)
    record,
)

GOLDEN = Path(__file__).parent / "fixtures" / "shot_record_v2_compare" / "golden.json"
EARLY = "2026-12-19T01:00:00Z"  # before every dated change
LATE = "2026-12-21T00:00:00Z"  # after every dated change
HALL = {"room": "hall", "x": 1.0, "y": 2.0, "z": 1.5, "yaw": 90.0}
BEATS = {"B1": {"text": "가!"}}


def sh1():
    return record()["shots"]["SH1"]


def fact(found, name, request=None):
    hits = [r for r in found if r["fact"] == name and request in (None, r["request"])]
    assert len(hits) <= 1, hits
    return hits[0] if hits else None


def facts(found, prefix=""):
    return [r["fact"] for r in found if r["fact"].startswith(prefix)]


def keyframe_text(*blocks):
    return "\n".join(["SHOT: medium shot, eye level.", "“미나와 준호가 마주 서 있다.”", "“미디엄 샷.”",
                      "door is closed at the start.", *blocks])


# --- the golden run ------------------------------------------------------------------------------------------------------


def _agreeing(built):
    shot = built["shots"]["SH1"]
    view = shot["requests"]["keyframe"]
    view["camera"] = dict(HALL)
    view["people"][0]["acting"] = "worried; looking at Jun"
    view["notYet"] = {"people": [], "items": ["phone"], "names": []}
    shot["requests"]["clip"]["faces"] = {"C_MINA": v2.SEEN}
    shot["state"]["space"]["doors"][0]["start"]["width"] = {"staging": "closed", "words": "closed"}
    frame = frame_of(shot, text=keyframe_text("- Mina, a woman in a grey coat. Expression (start): worried; looking at "
                                              "Jun. Hands at her sides.", "- Jun, a man by the door."),
                     drawn=LATE, camera=dict(HALL))
    frame["notYetInPicture"] = {"people": [], "items": ["phone"]}
    clip = clip_of(shot, provider="Mina waits by the closed door while Jun stands outside.")
    return {"SH1": {"frame": frame, "clip": clip}}


def _old(built):
    """Requests drawn before every dated change, each with the kind of difference that change makes."""
    shot = built["shots"]["SH1"]
    view = shot["requests"]["keyframe"]
    view["camera"] = dict(HALL)
    view["people"][0]["acting"] = "worried"
    shot["state"]["space"]["doors"][0]["sent"]["keyframe"] = ["half"]
    for c in view["spec"]["visibleCast"]:
        c["faceShown"] = True
    shot["requests"]["clip"]["faces"] = {"C_JUN": v2.HIDDEN}
    frame = frame_of(shot, drawn=EARLY, camera={**HALL, "x": 1.4, "yaw": 70.0},
                     text=f"A medium shot.\ndoor is {AJAR_GLOSS} at the start.\n"
                          "- Mina, a woman. Expression: furrowed brow, tight lips. Hands still.")
    for c in frame["shotSpec"]["visibleCast"]:
        c.pop("faceShown")
    compact = ("Start exactly from the first frame.\nCharacters:\n- Mina (screen left): female.\n"
               "- Jun (screen right): male. Jun's face stays hidden for the whole clip.\n"
               "The dialogue audio is supplied separately. Music: make none.")
    clip = {"sentPrompt": compact, "providerPrompt": "The door is wide open as Mina waits.", "dialogueTiming": []}
    return {"SH1": {"frame": frame, "clip": clip}, "SH2": {"frame": {"sentPrompt": ""}}}


def _missing_parts(built):
    shot = built["shots"]["SH1"]
    view = shot["requests"]["keyframe"]
    view["people"][1]["acting"] = "calm"
    shot["requests"]["clip"]["words"]["exit_state"] = None
    shot["requests"]["clip"]["faces"] = {"C_NOBODY": v2.SEEN}
    shot["state"]["audio"]["music"] = "words"
    frame = {"sentPrompt": "A picture of two people.", "drawnAt": LATE, "worldModel": {"camera": dict(HALL)}}
    story = (f"{cmp._STORY}:\n- The clip opens on: “미나와 준호가 마주 서 있다.”\n- Camera: “카메라가 천천히 다가간다.”\n"
             "Sound: rain.\n")
    clip = {"sentPrompt": story, "providerPrompt": "", "dialogueTiming": []}
    return {"SH1": {"frame": frame, "clip": clip}, "SH2": {"clip": {"sentPrompt": story}}}


def _unnamed(built):
    shot = built["shots"]["SH1"]
    view = shot["requests"]["keyframe"]
    view["props"] = [{"item": "cup"}]
    view["spec"]["props"] = [{"entityId": "cup"}]
    view["unnamedLeftOut"] = ["phone"]
    frame = frame_of(shot, drawn=EARLY)
    frame["shotSpec"]["props"] = [{"entityId": "cup"}, {"entityId": "phone"}]
    return {"SH1": {"frame": frame}}


SCENARIOS = {"agreeing": _agreeing, "old": _old, "missing": _missing_parts, "unnamed": _unnamed}


def golden_run():
    out = {}
    for name, make in SCENARIOS.items():
        built = record()
        observed = make(built)
        out[name] = cmp.compare(built, observed, BEATS)
    return json.loads(json.dumps(out, ensure_ascii=False, sort_keys=True))


def test_the_whole_comparison_of_invented_requests_is_unchanged():
    found = golden_run()
    if os.environ.get("SHOT_RECORD_COMPARE_GOLDEN_WRITE") == "1":
        GOLDEN.parent.mkdir(parents=True, exist_ok=True)
        GOLDEN.write_text(json.dumps(found, ensure_ascii=False, sort_keys=True, indent=1) + "\n", encoding="utf-8")
    assert found == json.loads(GOLDEN.read_text(encoding="utf-8"))


def test_the_golden_run_holds_each_kind_of_row():
    found = golden_run()
    assert found["agreeing"]["counts"][cmp.DIFFER] == 0 and found["agreeing"]["unexplained"] == []
    old = found["old"]["byClass"]
    assert old[v2.TEMPORAL] >= 7 and old[v2.HUMAN] == 1 and old[v2.COMPLEMENTARY] == 1
    causes = " ".join(str(r["cause"]) for r in found["old"]["rows"])
    for commit, _at, what, _fact in cmp.TIMELINE:
        if _fact != "unnamed":
            assert f"before {commit} ({what})" in causes
    assert any("54468d65e" in str(r["cause"]) and r["fact"] == "shotSpec" for r in found["unnamed"]["rows"])


# --- one row ---------------------------------------------------------------------------------------------------------------


def test_a_row_s_class_meaning_and_explanation_follow_its_state():
    differ = cmp._row("SH1", cmp.KEYFRAME, "f", 1, 2)
    assert differ["state"] == cmp.DIFFER and differ["class"] is None and differ["meaningful"] is True
    assert differ["explained"] is False and differ["human"] is False and differ["cause"] is None
    agree = cmp._row("SH1", cmp.KEYFRAME, "f", 1, 1)
    assert agree["class"] == v2.NONE and agree["meaningful"] is False and agree["explained"] is True
    agreed = cmp._row("SH1", cmp.KEYFRAME, "f", 1, 1, cls=v2.TRUE_CONFLICT)  # what a difference would have been
    assert agreed["class"] == v2.NONE and agreed["meaningful"] is False  # is never shown on an agreement
    asked = cmp._row("SH1", cmp.KEYFRAME, "f", 1, 2, cls=v2.HUMAN)  # a difference a person must judge says so
    assert asked["human"] is True and asked["explained"] is False
    assert cmp._row("SH1", cmp.KEYFRAME, "f", 1, 1, cls=v2.HUMAN)["human"] is False  # an agreement asks no one
    assert cmp._row("SH1", cmp.KEYFRAME, "f", 1, 2, cls=v2.TRUE_CONFLICT)["human"] is False
    assert cmp._row("SH1", cmp.KEYFRAME, "f", 1, 2, cls=v2.TRUE_CONFLICT)["meaningful"] is True
    assert cmp._row("SH1", cmp.KEYFRAME, "f", 1, 2, cls=v2.SCOPE)["meaningful"] is False
    assert cmp._row("SH1", cmp.KEYFRAME, "f", 1, 2, cls=v2.NONE)["meaningful"] is False
    na = cmp._row("SH1", cmp.KEYFRAME, "f", 1, None, cls=v2.TRUE_CONFLICT, state=cmp.NOT_AVAILABLE)
    assert na["class"] is None and na["meaningful"] is False and na["explained"] is True
    assert set(differ) == {"shotId", "request", "fact", "record", "sent", "state", "meaningful", "class", "cause", "human",
                           "explained"}


# --- times -----------------------------------------------------------------------------------------------------------------


def test_a_time_without_a_zone_is_utc_and_a_zoned_time_is_converted():
    assert cmp._built_before("2026-12-19T01:00:00", "size")[0] == "2f7e6e965"
    assert cmp._built_before("2026-12-19T08:30:00+07:00", "size")[0] == "2f7e6e965"  # 01:30 UTC
    assert cmp._built_before("2026-12-19T09:30:00+07:00", "size") is None  # 02:30 UTC
    assert cmp._built_before(LATE, "camera") is None


def test_a_missing_quote_is_dated_only_when_the_words_went_missing():
    words = cmp._dated("SH1", cmp.KEYFRAME, "text.words.entry_state", True, False, EARLY, "words")
    assert words["class"] == v2.TEMPORAL
    assert words["cause"] == ("drawn 2026-12-19T01:00:00Z before 54468d65e (the Direction's entry_state and composition "
                              "are sent word for word)")
    assert cmp._dated("SH1", cmp.KEYFRAME, "w", None, False, EARLY, "words")["class"] == v2.TRUE_CONFLICT
    assert cmp._dated("SH1", cmp.KEYFRAME, "w", True, False, LATE, "words")["class"] == v2.TRUE_CONFLICT


def test_a_list_of_stock_face_cues_is_dated_and_any_other_expression_is_a_conflict():
    early = cmp._dated("SH1", cmp.KEYFRAME, "e", "worried", "furrowed brow, tight lips", EARLY, "expression")
    assert early["class"] == v2.TEMPORAL and early["explained"]
    assert early["cause"] == ("drawn 2026-12-19T01:00:00Z before 8203226c4 (for written acting the stock face cues are not "
                              "sent: the feeling is named)")
    for mine, sent, at in (("worried", "calm", EARLY), ("tense, sad", "furrowed brow, tight lips", EARLY),
                           ("worried", "furrowed brow, tight lips", "2026-12-19T12:00:00Z")):
        row = cmp._dated("SH1", cmp.KEYFRAME, "e", mine, sent, at, "expression")
        assert row["class"] == v2.TRUE_CONFLICT and not row["explained"], (mine, sent, at)


# --- the keyframe: spec ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("code,words", [("ECU", "extreme close-up"), ("CU", "close-up"), ("MCU", "medium close-up"),
                                        ("MS", "medium shot"), ("MLS", "medium long shot"), ("WS", "wide shot"),
                                        ("EWS", "extreme wide shot")])
def test_every_size_is_read_back_from_its_own_words(code, words):
    shot = sh1()
    shot["requests"]["keyframe"]["framing"]["size"] = code
    row = fact(cmp.keyframe(shot, frame_of(shot, text=f"SHOT: {words}, eye level.")), "text.size")
    assert row["state"] == cmp.AGREE and row["record"] == row["sent"] == words


def test_a_shot_line_without_size_words_is_reported_as_it_stands():
    assert cmp.size_said("SHOT: tight on the hands") == "SHOT: tight on the hands"
    long = "SHOT: " + "a" * 80
    assert cmp.size_said(long) == long[:60] and len(cmp.size_said(long)) == 60


def test_a_size_the_record_has_no_words_for_reads_no_shot_line():
    shot = sh1()
    shot["requests"]["keyframe"]["framing"]["size"] = None
    assert fact(cmp.keyframe(shot, frame_of(shot)), "text.size") is None


def test_a_request_without_a_spec_says_so_and_still_reads_its_text():
    shot = sh1()
    frame = frame_of(shot, drawn=LATE)
    frame.pop("shotSpec")
    found = cmp.keyframe(shot, frame)
    row = fact(found, "shotSpec")
    assert row["state"] == cmp.NOT_AVAILABLE and row["cause"] == "the request kept no shot spec"
    assert row["record"] == shot["requests"]["keyframe"]["framing"]
    assert facts(found, "framing.") == [] and fact(found, "text.size")["state"] == cmp.AGREE


def test_faces_from_behind_and_hidden_are_read_from_the_spec_and_odd_entries_are_skipped():
    shot = sh1()
    view = shot["requests"]["keyframe"]
    view["faces"] = {"C_MINA": v2.BEHIND, "C_JUN": "hidden"}
    view["props"] = [{"item": "cup"}]
    frame = frame_of(shot, drawn=LATE)
    mina, jun = frame["shotSpec"]["visibleCast"]
    mina["fromBehind"], jun["faceHidden"] = True, True
    frame["shotSpec"]["visibleCast"].append("not a person")
    frame["shotSpec"]["props"] = [{"entityId": "cup"}, "not a prop"]
    view["spec"] = copy.deepcopy(frame["shotSpec"])
    found = cmp.keyframe(shot, frame)
    assert fact(found, "face.C_MINA")["sent"] == v2.BEHIND and fact(found, "face.C_MINA")["state"] == cmp.AGREE
    assert fact(found, "face.C_JUN")["sent"] == "hidden" and fact(found, "face.C_JUN")["state"] == cmp.AGREE
    assert fact(found, "props")["record"] == ["cup"] and fact(found, "props")["state"] == cmp.AGREE
    assert facts(found, "side.") == ["side.C_JUN", "side.C_MINA"] and facts(found, "depth.") == ["depth.C_JUN", "depth.C_MINA"]
    assert fact(found, "side.C_MINA")["record"] == "left" and fact(found, "depth.C_JUN")["sent"] == "mid"


def test_only_people_in_both_casts_are_compared_one_by_one():
    shot = sh1()
    frame = frame_of(shot, drawn=LATE)
    frame["shotSpec"]["visibleCast"] = frame["shotSpec"]["visibleCast"][:1]
    found = cmp.keyframe(shot, frame)
    cast = fact(found, "cast")
    assert cast["state"] == cmp.DIFFER and cast["record"] == ["C_JUN", "C_MINA"] and cast["sent"] == ["C_MINA"]
    assert facts(found, "side.") == ["side.C_MINA"] and facts(found, "face.") == ["face.C_MINA"]


def test_a_spec_that_differs_beyond_faces_and_unnamed_objects_is_never_dated():
    shot = sh1()
    frame = frame_of(shot, drawn=EARLY)
    frame["shotSpec"]["framing"]["angle"] = "low"
    row = fact(cmp.keyframe(shot, frame), "shotSpec")
    assert row["state"] == cmp.DIFFER and row["class"] == v2.TRUE_CONFLICT and row["cause"] is None
    other = frame_of(shot, drawn=EARLY)
    other["shotSpec"]["props"] = [{"entityId": "cup"}]  # an extra object the words do not leave out
    found = cmp.keyframe(shot, other)
    assert fact(found, "shotSpec")["class"] == v2.TRUE_CONFLICT and fact(found, "props")["class"] == v2.TRUE_CONFLICT


def test_a_record_without_a_spec_has_no_spec_row():
    shot = sh1()
    frame = frame_of(shot)
    shot["requests"]["keyframe"]["spec"] = {}
    assert fact(cmp.keyframe(shot, frame), "shotSpec") is None
    shot = sh1()
    row = fact(cmp.keyframe(shot, frame_of(shot)), "shotSpec")
    assert row["state"] == cmp.AGREE and row["record"] == row["sent"] == "as built now"


# --- the keyframe: text ----------------------------------------------------------------------------------------------------


def test_only_words_the_record_has_are_looked_for_in_the_text():
    shot = sh1()
    shot["requests"]["keyframe"]["words"]["composition"] = ""
    found = cmp.keyframe(shot, frame_of(shot, text=keyframe_text(), drawn=LATE))
    assert facts(found, "text.words.") == ["text.words.entry_state"]
    row = fact(found, "text.words.entry_state")
    assert row["state"] == cmp.AGREE and row["cause"] is None
    missing = fact(cmp.keyframe(shot, frame_of(shot, text="SHOT: medium shot.", drawn=LATE)), "text.words.entry_state")
    assert missing["state"] == cmp.DIFFER and missing["cause"] == "the words were not quoted whole"
    assert missing["record"] is True and missing["sent"] is False


def test_a_door_is_read_from_the_keyframe_only_when_it_was_sent_there():
    shot = sh1()
    found = cmp.keyframe(shot, frame_of(shot, text=keyframe_text(), drawn=LATE))
    row = fact(found, "door.door")
    assert row["state"] == cmp.AGREE and row["record"] == row["sent"] == "closed"
    gone = fact(cmp.keyframe(shot, frame_of(shot, text="SHOT: medium shot.", drawn=LATE)), "door.door")
    assert gone["state"] == cmp.NOT_AVAILABLE and gone["record"] == "closed"
    assert gone["cause"] == "the request has no line for this door"
    frame = frame_of(shot, text=keyframe_text())
    shot["state"]["space"]["doors"][0]["sent"] = {"clip": ["closed"]}
    assert fact(cmp.keyframe(shot, frame), "door.door") is None


@pytest.mark.parametrize("mine,theirs,cause", [
    (None, None, "no place plan in either"),
    (None, HALL, "the place plan is in only one of them"),
    (HALL, None, "the place plan is in only one of them"),
])
def test_a_camera_kept_by_one_side_only_is_not_compared(mine, theirs, cause):
    shot = sh1()
    shot["requests"]["keyframe"]["camera"] = copy.deepcopy(mine)
    row = fact(cmp.keyframe(shot, frame_of(shot, camera=copy.deepcopy(theirs))), "camera.position")
    assert row["state"] == cmp.NOT_AVAILABLE and row["cause"] == cause and row["record"] == mine


def test_a_place_plan_that_is_not_a_record_counts_as_none():
    shot = sh1()
    shot["requests"]["keyframe"]["camera"] = dict(HALL)
    frame = frame_of(shot)
    frame["worldModel"] = "not a plan"
    row = fact(cmp.keyframe(shot, frame), "camera.position")
    assert row["state"] == cmp.NOT_AVAILABLE and row["cause"] == "the place plan is in only one of them"


@pytest.mark.parametrize("axis,by", [("x", 0.1), ("y", 0.1), ("z", 0.1), ("yaw", 1.0)])
def test_each_camera_axis_is_compared(axis, by):
    shot = sh1()
    shot["requests"]["keyframe"]["camera"] = dict(HALL)
    row = fact(cmp.keyframe(shot, frame_of(shot, camera={**HALL, axis: HALL[axis] + by})), "camera.position")
    assert row["state"] == cmp.DIFFER and row["class"] == v2.TRUE_CONFLICT


@pytest.mark.parametrize("side", ["record", "request"])
def test_a_camera_axis_one_side_lacks_counts_as_zero(side):
    shot = sh1()
    lacking = {k: v for k, v in HALL.items() if k != "x"}
    mine, theirs = (lacking, dict(HALL)) if side == "record" else (dict(HALL), lacking)
    shot["requests"]["keyframe"]["camera"] = mine
    row = fact(cmp.keyframe(shot, frame_of(shot, camera=theirs)), "camera.position")
    assert row["state"] == cmp.DIFFER


def test_a_camera_is_shown_rounded_to_two_places():
    assert cmp._rounded({"room": "hall", "x": 1.2345, "y": 2, "z": "high", "yaw": 90.004}) == \
        {"room": "hall", "x": 1.23, "y": 2, "z": "high", "yaw": 90.0}
    shot = sh1()
    shot["requests"]["keyframe"]["camera"] = {**HALL, "x": 1.2345}
    row = fact(cmp.keyframe(shot, frame_of(shot, camera={**HALL, "x": 1.2312})), "camera.position")
    assert row["state"] == cmp.AGREE and row["record"] == row["sent"] == {**HALL, "x": 1.23} and row["cause"] is None


def test_who_is_left_for_later_is_compared_only_when_the_frame_marks_it():
    shot = sh1()
    shot["requests"]["keyframe"]["notYet"] = {"people": [], "items": ["phone"], "names": []}
    frame = frame_of(shot)
    frame["notYetInPicture"] = {"people": [], "items": ["phone"]}
    row = fact(cmp.keyframe(shot, frame), "notYet")
    assert row["state"] == cmp.AGREE and row["sent"] == {"people": [], "items": ["phone"]}
    frame.pop("notYetInPicture")
    assert fact(cmp.keyframe(shot, frame), "notYet") is None


# --- the keyframe: expressions ---------------------------------------------------------------------------------------------


def expression_rows(text, acting=("", ""), drawn=LATE, shot=None):
    shot = shot or sh1()
    for p, a in zip(shot["requests"]["keyframe"]["people"], acting, strict=True):
        p["acting"] = a or None
    return {r["fact"]: r for r in cmp.keyframe(shot, frame_of(shot, text=text, drawn=drawn))
            if r["fact"].startswith("expression.")}


def test_an_expression_is_read_from_the_person_s_own_block_without_the_gaze():
    found = expression_rows(keyframe_text("- Mina, a woman. Expression (start): worried; looking at Jun. Hands still.",
                                          "- Jun, a man by the door."), acting=("worried; looking at Jun", ""))
    assert list(found) == ["expression.C_MINA"]  # Jun: no acting and no expression, so no row
    assert found["expression.C_MINA"]["state"] == cmp.AGREE and found["expression.C_MINA"]["sent"] == "worried"
    assert found["expression.C_MINA"]["record"] == "worried"


def test_acting_the_request_draws_no_expression_for_is_not_available():
    found = expression_rows(keyframe_text("- Mina, a woman.", "- Jun, a man."), acting=("worried", ""))
    row = found["expression.C_MINA"]
    assert row["state"] == cmp.NOT_AVAILABLE and row["record"] == "worried"
    assert row["cause"] == "the request draws no expression for this person (asleep, from behind or a detail)"


def test_an_expression_the_record_has_no_acting_for_is_a_difference():
    found = expression_rows(keyframe_text("- Mina, a woman. Expression: smiling. Hands still."))
    row = found["expression.C_MINA"]
    assert row["state"] == cmp.DIFFER and row["record"] == "" and row["sent"] == "smiling"


def test_each_person_s_block_ends_where_the_next_person_s_begins():
    found = expression_rows(keyframe_text("- Mina, a woman.", "- Jun, a man. Expression: smiling. Arms folded."),
                            acting=("calm", "smiling"))
    assert found["expression.C_MINA"]["state"] == cmp.NOT_AVAILABLE  # Jun's expression is not Mina's
    assert found["expression.C_JUN"]["state"] == cmp.AGREE and found["expression.C_JUN"]["sent"] == "smiling"


def test_a_block_at_the_very_start_or_end_of_the_text_is_read_whole():
    at_start = expression_rows("- Mina, a woman. Expression: calm. Still.\n- Jun, a man. Expression: tired.",
                               acting=("calm", "tired"))
    assert at_start["expression.C_MINA"]["state"] == cmp.AGREE
    assert at_start["expression.C_JUN"]["state"] == cmp.AGREE  # the last block runs to the text's very last full stop


def test_a_person_the_cast_gives_no_english_name_is_found_by_their_story_name():
    shot = sh1()
    shot["state"]["start"]["cast"][0]["name"] = None
    found = expression_rows(keyframe_text("- 미나, 여자. Expression: calm. Still."), acting=("calm", ""), shot=shot)
    assert found["expression.C_MINA"]["state"] == cmp.AGREE


# --- the clip --------------------------------------------------------------------------------------------------------------


def test_words_the_record_lacks_are_not_available_and_changed_words_name_their_label():
    shot = sh1()
    shot["requests"]["clip"]["words"]["exit_state"] = None
    clip = clip_of(shot)
    clip["sentPrompt"] = clip["sentPrompt"].replace("카메라는 고정된다.", "카메라가 다가간다.")
    found = cmp.clip(shot, clip, BEATS)
    gone = fact(found, "words.exit_state")
    assert gone["state"] == cmp.NOT_AVAILABLE and gone["record"] is None and gone["cause"] == "the record has no words for it"
    cam = fact(found, "words.camera_movement")
    assert cam["state"] == cmp.DIFFER and cam["cause"] == "the clip's 'camera' words differ from the record's"
    opens = fact(found, "words.entry_state")
    assert opens["state"] == cmp.AGREE and opens["cause"] is None


def test_the_staging_block_names_who_is_in_frame():
    shot = sh1()
    found = cmp.clip(shot, clip_of(shot), BEATS)
    assert fact(found, "staging.cast")["state"] == cmp.AGREE and fact(found, "staging.cast")["sent"] == ["C_JUN", "C_MINA"]
    clip = clip_of(shot)
    clip["sentPrompt"] = clip["sentPrompt"].replace("In frame: Jun\n", "")
    row = fact(cmp.clip(shot, clip, BEATS), "staging.cast")
    assert row["state"] == cmp.DIFFER and row["sent"] == ["C_MINA"]
    clip["sentPrompt"] = clip["sentPrompt"].split("STAGING")[0]
    none = fact(cmp.clip(shot, clip, BEATS), "staging.cast")
    assert none["state"] == cmp.NOT_AVAILABLE and none["cause"] == "the clip text has no STAGING block (compact text)"


def test_a_clip_door_is_read_only_when_it_was_sent_to_the_clip():
    shot = sh1()
    found = cmp.clip(shot, clip_of(shot), BEATS)
    assert fact(found, "door.door", cmp.CLIP)["state"] == cmp.AGREE and fact(found, "door.door", cmp.CLIP)["sent"] == ["closed"]
    clip = clip_of(shot)
    clip["sentPrompt"] = clip["sentPrompt"].replace("door is closed at the start.", "")
    gone = fact(cmp.clip(shot, clip, BEATS), "door.door", cmp.CLIP)
    assert gone["state"] == cmp.NOT_AVAILABLE and gone["cause"] == "the clip text has no line for this door"
    assert gone["record"] == ["closed"]
    shot["state"]["space"]["doors"][0]["sent"] = {"keyframe": ["closed"]}
    assert fact(cmp.clip(shot, clip_of(shot), BEATS), "door.door", cmp.CLIP) is None


def test_a_narrow_door_whose_opening_words_have_it_half_open_is_both():
    shot = sh1()
    shot["state"]["space"]["doors"][0]["sent"]["clip"] = ["half", "narrow"]
    text = f"{cmp._STORY}:\n- The clip opens on: “반쯤 열린 문 앞에 선다”\nSTAGING:\ndoor is {AJAR_GLOSS} at the start."
    row = fact(cmp.clip(shot, {"sentPrompt": text}, BEATS), "door.door", cmp.CLIP)
    assert row["state"] == cmp.AGREE and row["sent"] == ["half", "narrow"]
    closed = fact(cmp.clip(shot, {"sentPrompt": text.replace(AJAR_GLOSS, "closed")}, BEATS), "door.door",
                  cmp.CLIP)
    assert closed["sent"] == ["closed"]  # half-open words never add "half" to a door the text has otherwise


def test_a_timed_line_agrees_with_no_cause_and_odd_timing_entries_are_skipped():
    shot = sh1()
    clip = clip_of(shot)
    clip["dialogueTiming"] = ["not a timing", {"beatId": "B1"}]
    row = fact(cmp.clip(shot, clip, BEATS), "line.B1")
    assert row["state"] == cmp.AGREE and row["cause"] is None


def test_an_untimed_line_must_be_in_the_text():
    shot = sh1()
    clip = clip_of(shot, timed=())
    row = fact(cmp.clip(shot, clip, BEATS), "line.B1")
    assert row["state"] == cmp.DIFFER and row["cause"] == "the line is not in the text"
    clip["sentPrompt"] += "\nSay exactly this."  # the text has an "x" but no script text for the beat
    row = fact(cmp.clip(shot, clip, {}), "line.B1")
    assert row["state"] == cmp.DIFFER and row["cause"] == "the line is not in the text"
    clip["sentPrompt"] += "\nMina says: {가!}"
    assert fact(cmp.clip(shot, clip, BEATS), "line.B1")["state"] == cmp.AGREE


def test_a_re_voiced_clip_s_lines_are_not_available():
    shot = sh1()
    clip = clip_of(shot, timed=())
    clip["sentPrompt"] += "\nThe dialogue audio is supplied separately."
    row = fact(cmp.clip(shot, clip, BEATS), "line.B1")
    assert row["state"] == cmp.NOT_AVAILABLE and row["cause"] == "the lines are given separately (re-voiced)"


@pytest.mark.parametrize("words,said", [("Sound: No music.", "made_later"), ("Music: make none.", "made_later"),
                                        ("Sound: soft piano.", "as_words")])
def test_music_is_read_from_either_way_of_saying_none(words, said):
    shot = sh1()
    clip = clip_of(shot)
    clip["sentPrompt"] = clip["sentPrompt"].replace("Sound: No music.", words)
    assert fact(cmp.clip(shot, clip, BEATS), "music")["sent"] == said
    shot["state"]["audio"]["music"] = "words"
    row = fact(cmp.clip(shot, clip, BEATS), "music")
    assert row["record"] == "as_words" and row["state"] == (cmp.AGREE if said == "as_words" else cmp.DIFFER)


def test_a_clip_face_is_read_from_that_person_s_own_line():
    shot = sh1()
    shot["requests"]["clip"]["faces"] = {"C_JUN": v2.HIDDEN, "C_MINA": v2.BEHIND, "C_NOBODY": v2.SEEN}
    clip = clip_of(shot)
    clip["sentPrompt"] += "\nCharacters:\n- Jun (screen right): male. Jun's face stays hidden for the whole clip."
    found = cmp.clip(shot, clip, BEATS)
    jun = fact(found, "face.C_JUN")
    assert jun["state"] == cmp.AGREE and jun["cause"] is None and jun["sent"] == v2.HIDDEN
    mina = fact(found, "face.C_MINA")
    assert mina["state"] == cmp.DIFFER and mina["sent"] == v2.SEEN
    assert mina["cause"] == "the clip text says this person's face otherwise"
    nobody = fact(found, "face.C_NOBODY")
    assert nobody["state"] == cmp.NOT_AVAILABLE and nobody["cause"] == "not in the picture at the clip's start"


# --- 06 ----------------------------------------------------------------------------------------------------------------------


def test_06_names_whom_it_retells_and_an_empty_06_is_not_available():
    shot = sh1()
    shot["state"]["start"]["cast"].append({"who": "C_EXTRA", "name": None})
    found = cmp.clip(shot, clip_of(shot, provider="Mina waits alone."), BEATS)
    assert facts(found, "named.") == ["named.C_MINA", "named.C_JUN"]
    mina, jun = fact(found, "named.C_MINA"), fact(found, "named.C_JUN")
    assert mina["state"] == cmp.AGREE and mina["cause"] is None
    assert jun["state"] == cmp.DIFFER and jun["class"] == v2.COMPLEMENTARY and jun["explained"]
    assert jun["cause"] == "06 retells the shot and need not name everyone"
    empty = fact(cmp.clip(shot, clip_of(shot, provider=""), BEATS), "providerPrompt")
    assert empty["state"] == cmp.NOT_AVAILABLE and empty["cause"] == "no 06 text stored with the clip"


def test_06_s_door_agrees_when_it_is_one_of_the_widths_and_otherwise_is_for_a_person():
    shot = sh1()
    shot["state"]["space"]["doors"][0]["start"]["width"] = {"staging": "closed", "words": "half"}
    agree = fact(cmp.clip(shot, clip_of(shot, provider="She waits by the half-open door."), BEATS), "door.door", cmp.VIDEO_TEXT)
    assert agree["state"] == cmp.AGREE and agree["class"] == v2.NONE and agree["cause"] is None
    assert agree["record"] == ["closed", "half"] and agree["sent"] == ["half"]
    other = fact(cmp.clip(shot, clip_of(shot, provider="The door is wide open."), BEATS), "door.door", cmp.VIDEO_TEXT)
    assert other["state"] == cmp.DIFFER and other["class"] == v2.HUMAN and not other["explained"]
    assert other["cause"] == ("06's opening sentence has the door otherwise than staging and the words (a reading of free "
                              "text: a person should look)")
    silent = fact(cmp.clip(shot, clip_of(shot, provider="Mina waits."), BEATS), "door.door", cmp.VIDEO_TEXT)
    assert silent["state"] == cmp.NOT_AVAILABLE and silent["record"] == {"staging": "closed", "words": "half"}
    assert silent["cause"] == "06's opening sentence says nothing of the door's start"


def test_06_s_door_is_not_read_when_the_shot_has_two_doors_or_a_door_has_no_start():
    shot = sh1()
    doors = shot["state"]["space"]["doors"]
    doors.append({**copy.deepcopy(doors[0]), "door": "back door"})
    doors.append({"door": "gate", "start": None, "sent": {}})
    found = cmp.clip(shot, clip_of(shot, provider="The door is wide open."), BEATS)
    six = [r for r in found if r["request"] == cmp.VIDEO_TEXT and r["fact"].startswith("door.")]
    assert [r["fact"] for r in six] == ["door.door", "door.back door"]
    assert all(r["state"] == cmp.NOT_AVAILABLE and r["cause"] == "06 does not say which of the shot's doors it means"
               for r in six)


# --- clip_face -------------------------------------------------------------------------------------------------------------


def test_a_face_block_ends_at_the_first_line_that_is_not_a_person_s():
    text = "SEEN FROM BEHIND (the approved direction):\n- Mina: “…” behind Mina.\nSound: rain.\n- Jun: male."
    assert cmp.clip_face(text, "Mina") == v2.BEHIND and cmp.clip_face(text, "Jun") == v2.SEEN


def test_a_hidden_face_without_the_mouth_is_hidden_whole():
    text = "FACES THAT MUST STAY UNSEEN (the approved story):\n- Jun: “…” No part of Jun's face shows."
    assert cmp.clip_face(text, "Jun") == v2.HIDDEN


def test_compact_face_words_count_only_on_the_person_s_own_line():
    text = "Note: Jun's eyes and nose stay hidden for the whole clip.\n- Jun (screen right): male."
    assert cmp.clip_face(text, "Jun") == v2.SEEN
    behind = "Characters:\n- Mina (screen left): Seen only from behind for the whole clip: the back of Mina's head."
    assert cmp.clip_face(behind, "Mina") == v2.BEHIND


def test_the_performance_cue_hides_only_the_face_of_whom_its_line_names():
    text = f"PERFORMANCE:\nMina: {HIDDEN_FACE_CUE}.\nJun speaks to Mina."
    assert cmp.clip_face(text, "Mina") == v2.HIDDEN
    assert cmp.clip_face(text, "Jun") == v2.SEEN  # Jun's name is in the text, but not on a line with the cue


# --- second round: what the first round left unobserved ------------------------------------------------------------------


def test_every_door_word_of_a_request_line_maps_to_its_width():
    assert cmp.door_line("Hall Door is ajar at the start.", "Hall Door") == "narrow"
    assert cmp.door_line("Hall Door is wide open at the start.", "Hall Door") == "open"
    assert cmp.door_line("Hall Door is closed at the start.", "Hall Door") == "closed"


def test_changed_ending_words_name_the_ends_on_label():
    shot = sh1()
    clip = clip_of(shot)
    clip["sentPrompt"] = clip["sentPrompt"].replace("준호가 떠난다.", "준호가 남는다.")
    row = fact(cmp.clip(shot, clip, BEATS), "words.exit_state")
    assert row["state"] == cmp.DIFFER and row["cause"] == "the clip's 'ends on' words differ from the record's"


def test_a_person_with_no_name_anywhere_is_found_by_their_id():
    shot = sh1()
    shot["state"]["start"]["cast"][0]["name"] = None
    shot["state"]["visibility"].pop("C_MINA")
    found = expression_rows(keyframe_text("- C_MINA, a woman. Expression: calm. Still."), acting=("calm", ""), shot=shot)
    assert found["expression.C_MINA"]["state"] == cmp.AGREE


def test_only_names_after_the_staging_heading_count_as_staged():
    shot = sh1()
    text = f"{cmp._STORY}:\n- The clip opens on: “문 앞.”\nJun waits.\nSTAGING:\nIn frame: Mina\n"
    row = fact(cmp.clip(shot, {"sentPrompt": text}, BEATS), "staging.cast")
    assert row["state"] == cmp.DIFFER and row["sent"] == ["C_MINA"]


def test_an_untimed_line_found_in_the_text_has_no_cause():
    shot = sh1()
    clip = clip_of(shot, timed=())
    clip["sentPrompt"] += "\nMina says: {가!}"
    row = fact(cmp.clip(shot, clip, BEATS), "line.B1")
    assert row["state"] == cmp.AGREE and row["cause"] is None
