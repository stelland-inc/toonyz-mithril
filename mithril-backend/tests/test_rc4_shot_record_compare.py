"""The shadow shot record against what was sent (``app/core/rc4_shot_record_compare.py``): one row per fact, NOT_AVAILABLE
where nothing was sent, differences the code of the time explains said with their commit. Invented stories, offline, $0.
"""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2
from app.core import rc4_shot_record_compare as cmp
from app.core import rc4_shot_record_v2 as v2
from app.core.rc3_handoff_carry import AJAR_GLOSS
from tests.test_rc4_shot_record import MINA, SAID, document, told

ALL = v2.Readers(agree=True, place_plan=True, first_frame=True, story_in_clips=True, shot_spec=True, handoff=True,
                 consistency=True, performance=True, hidden_face_rules=True)


@pytest.fixture(autouse=True)
def readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    rc3_state_v2.register_readers()


def record(door="closed", entry="미나와 준호가 마주 서 있다."):
    doc = document([told("SH1", entry=entry, composition="미디엄 샷.", exit_state="준호가 떠난다.",
                         camera_movement="카메라는 고정된다.", primary_beat_ids=["B1"]),
                    told("SH2", entry="문이 닫혀 있다.")], door=door)
    script = {"scenes": [{"beats": [{"beat_id": "B1", "kind": "dialogue", "text": "가!", "actor_refs": ["C_MINA"]}]}]}
    return v2.build(v2.Inputs(direction=doc, readers=ALL, said_names=SAID, script=script))


def frame_of(shot, *, text=None, drawn="2026-12-20T00:00:00Z", camera=None):
    """The keyframe request as the record says it was built."""
    view = shot["requests"]["keyframe"]
    words = "\n".join(f"“{w}”" for w in (view["words"] or {}).values() if w)
    doors = "\n".join(f"{d['door']} is {AJAR_GLOSS if d['sent']['keyframe'][0] == 'narrow' else d['sent']['keyframe'][0]}"
                      " at the start." for d in shot["state"]["space"]["doors"] if d.get("sent"))
    return {"shotSpec": copy.deepcopy(view["spec"]), "drawnAt": drawn, "notYetInPicture": {"people": [], "items": []},
            "sentPrompt": text if text is not None else f"SHOT: medium shot.\n{words}\n{doors}",
            "worldModel": {"camera": camera} if camera else {}}


def clip_of(shot, *, text=None, provider=None, timed=("B1",)):
    words = shot["requests"]["clip"]["words"]
    story = (f"{cmp._STORY}:\n- The clip opens on: “{words['entry_state']}”\n- The clip ends on: “{words['exit_state']}”\n"
             f"- Camera: “{words['camera_movement']}”\nSound: No music.\n")
    staging = "STAGING (keep exactly):\n" + "\n".join(
        f"In frame: {c['name']}" for c in shot["state"]["start"]["cast"]) + "\n" + "\n".join(
        f"{d['door']} is {d['start']['state']} at the start." for d in shot["state"]["space"]["doors"] if d.get("start"))
    return {"sentPrompt": text if text is not None else story + staging, "providerPrompt": provider,
            "dialogueTiming": [{"beatId": b} for b in timed]}


def rows(found, request=None, state=None):
    return [r for r in found if request in (None, r["request"]) and state in (None, r["state"])]


# --- nothing compared that was not sent -------------------------------------------------------------------------------


def test_a_request_never_made_is_not_available():
    shot = record()["shots"]["SH1"]
    assert [r["state"] for r in cmp.keyframe(shot, None)] == [cmp.NOT_AVAILABLE]
    assert [r["state"] for r in cmp.clip(shot, {"sentPrompt": ""}, {})] == [cmp.NOT_AVAILABLE]
    assert rows(cmp.clip(shot, clip_of(shot), {}), cmp.VIDEO_TEXT)[0]["state"] == cmp.NOT_AVAILABLE  # no 06 text kept


def test_the_record_agrees_with_the_request_it_describes():
    shot = record()["shots"]["SH1"]
    found = cmp.keyframe(shot, frame_of(shot)) + cmp.clip(shot, clip_of(shot), {"B1": {"text": "가!"}})
    assert rows(found, state=cmp.DIFFER) == []
    assert {r["fact"] for r in rows(found, state=cmp.AGREE)} >= {"framing.size", "cast", "shotSpec", "words.entry_state",
                                                                  "words.exit_state", "music", "line.B1"}


# --- differences ------------------------------------------------------------------------------------------------------


def test_a_spec_the_record_would_not_build_is_an_unexplained_conflict():
    shot = record()["shots"]["SH1"]
    frame = frame_of(shot)
    frame["shotSpec"]["framing"]["size"] = "ECU"
    found = cmp.keyframe(shot, frame)
    bad = [r for r in found if r["state"] == cmp.DIFFER]
    assert {r["fact"] for r in bad} == {"framing.size", "shotSpec"}
    assert all(r["class"] == v2.TRUE_CONFLICT and not r["explained"] for r in bad)


def test_a_request_built_before_a_known_change_is_explained_by_its_commit():
    shot = record()["shots"]["SH1"]
    for c in shot["requests"]["keyframe"]["spec"]["visibleCast"]:
        c["faceShown"] = True
    frame = frame_of(shot, drawn="2026-12-19T19:00:00Z")
    for c in frame["shotSpec"]["visibleCast"]:
        c.pop("faceShown")
    spec = next(r for r in cmp.keyframe(shot, frame) if r["fact"] == "shotSpec")
    assert spec["state"] == cmp.DIFFER and spec["class"] == v2.TEMPORAL and "b5008738c" in spec["cause"] and spec["explained"]
    after = next(r for r in cmp.keyframe(shot, {**frame, "drawnAt": "2026-12-21T00:00:00Z"}) if r["fact"] == "shotSpec")
    assert after["class"] == v2.TRUE_CONFLICT and not after["explained"]


def test_a_camera_moved_by_a_later_fix_is_explained_and_a_near_one_agrees():
    shot = record()["shots"]["SH1"]
    shot["requests"]["keyframe"]["camera"] = {"room": "hall", "x": 1.0, "y": 2.0, "z": 1.5, "yaw": 90.0}
    near = cmp.keyframe(shot, frame_of(shot, camera={"room": "hall", "x": 1.01, "y": 2.0, "z": 1.5, "yaw": 90.3}))
    assert next(r for r in near if r["fact"] == "camera.position")["state"] == cmp.AGREE
    moved = {"room": "hall", "x": 1.4, "y": 2.0, "z": 1.5, "yaw": 70.0}
    old = next(r for r in cmp.keyframe(shot, frame_of(shot, camera=moved, drawn="2026-12-19T21:00:00Z"))
               if r["fact"] == "camera.position")
    assert old["state"] == cmp.DIFFER and "10dbed273" in old["cause"] and old["class"] == v2.TEMPORAL
    new = next(r for r in cmp.keyframe(shot, frame_of(shot, camera=moved)) if r["fact"] == "camera.position")
    assert new["class"] == v2.TRUE_CONFLICT and not new["explained"]


def test_compact_clip_text_quotes_no_words_so_none_are_compared():
    shot = record()["shots"]["SH1"]
    found = cmp.clip(shot, clip_of(shot, text="Start exactly from the first frame. Mina faces Jun. No music."), {})
    words = [r for r in found if r["fact"].startswith("words.")]
    assert words and all(r["state"] == cmp.NOT_AVAILABLE and "compact" in r["cause"] for r in words)


def test_a_line_that_was_not_timed_is_a_difference():
    shot = record()["shots"]["SH1"]
    found = cmp.clip(shot, clip_of(shot, timed=("B9",)), {"B1": {"text": "가!"}})
    line = next(r for r in found if r["fact"] == "line.B1")
    assert line["state"] == cmp.DIFFER and line["cause"] == "the line was not timed in the clip"
    assert line["explained"] is False  # a cause that names a real difference explains nothing


# --- the readers of the request's text --------------------------------------------------------------------------------


def test_the_door_line_is_read_from_the_request_s_own_line_only():
    assert cmp.door_line(f"Hall Door is {AJAR_GLOSS} at the start.", "Hall Door") == "narrow"
    assert cmp.door_line("Hall Door is half open at the start.", "Hall Door") == "half"
    assert cmp.door_line("Hall Door is open.", "Hall Door") == "open"
    assert cmp.door_line("“반쯤 열린 문”", "Hall Door") is None
    assert cmp.words_half("- The clip opens on: “반쯤 열린 문 앞에 선다”") and not cmp.words_half("half open, not quoted")
    assert not cmp.words_half("- The clip opens on: “반쯤 닫혀 멈춘 좁은 문틈 너머”")  # half shut: the workers' reader says no
    assert not cmp.words_half("- Just before: “반쯤 열린 문”\n- The clip opens on: “문이 닫혀 있다”")  # another clip's words


def test_06_s_door_is_read_next_to_the_word_door():
    assert cmp.door_06("Mina stands inside the open front door, her mouth slightly open.") == "open"
    assert cmp.door_06("The front door starts and stays narrowly ajar.") == "narrow"
    assert cmp.door_06("She steps through the half-open door.") == "half"
    assert cmp.door_06("The gap keeps narrowing as she pushes.") is None


def test_compare_counts_every_row_and_lists_the_unexplained():
    built = record()
    shot = built["shots"]["SH1"]
    frame = frame_of(shot)
    frame["shotSpec"]["framing"]["angle"] = "low"
    result = cmp.compare(built, {"SH1": {"frame": frame, "clip": clip_of(shot)}}, {})
    assert result["counts"][cmp.DIFFER] == len([r for r in result["rows"] if r["state"] == cmp.DIFFER])
    assert {r["fact"] for r in result["unexplained"]} == {"framing.angle", "shotSpec"}
    assert all(r["state"] == cmp.NOT_AVAILABLE for r in result["rows"] if r["shotId"] == "SH2")


# --- the workers' own forms -------------------------------------------------------------------------------------------


def test_who_is_left_for_later_is_compared_by_id_as_the_frame_marks_it():
    shot = copy.deepcopy(record()["shots"]["SH1"])
    shot["requests"]["keyframe"]["notYet"] = {"people": ["C_JUN"], "items": [], "names": ["Jun"]}
    frame = frame_of(shot)
    frame["notYetInPicture"] = {"imageKey": "k", "people": ["C_JUN"], "items": []}  # rc4_clip_story.drawn_without
    row = next(r for r in cmp.keyframe(shot, frame) if r["fact"] == "notYet")
    assert row["state"] == cmp.AGREE
    frame["notYetInPicture"]["people"] = []
    assert next(r for r in cmp.keyframe(shot, frame) if r["fact"] == "notYet")["state"] == cmp.DIFFER


def test_a_line_is_found_in_its_spoken_form():
    shot = record()["shots"]["SH1"]
    clip = clip_of(shot, timed=())
    clip["sentPrompt"] += "\nSpeaker 1 says: {설마. 정말?}"
    line = next(r for r in cmp.clip(shot, clip, {"B1": {"text": "설마... 정말...?"}}) if r["fact"] == "line.B1")
    assert line["state"] == cmp.AGREE  # rc3_dialogue.calm_pauses: each ellipsis a full stop
    assert shot["state"]["audio"]["lines"][0]["spokenAs"] == "rc3_dialogue.calm_pauses"


def test_a_format_change_after_the_draw_dates_the_difference_and_one_before_does_not():
    shot = record()["shots"]["SH1"]
    early = frame_of(shot, text="no shot line", drawn="2026-12-19T01:00:00+00:00")
    late = frame_of(shot, text="no shot line", drawn="2026-12-19T03:00:00+00:00")
    size = [next(r for r in cmp.keyframe(shot, f) if r["fact"] == "text.size") for f in (early, late)]
    assert size[0]["class"] == v2.TEMPORAL and "2f7e6e965" in size[0]["cause"] and size[0]["explained"]
    assert size[1]["class"] == v2.TRUE_CONFLICT and not size[1]["explained"]
    assert cmp._built_before("not a time", "size") is None


# --- review round: what a reading may and may not claim -----------------------------------------------------------------


def test_a_size_is_read_whole_never_as_part_of_a_longer_size():
    assert cmp.size_said("SHOT: medium close-up, eye level.") == "medium close-up"
    assert cmp.size_said("SHOT: extreme wide shot.") == "extreme wide shot"
    assert cmp.size_said("SHOT: close-up.") == "close-up" and cmp.size_said("") == ""


def test_a_hidden_face_is_read_from_that_person_s_own_line():
    block = ("FACES THAT MUST STAY UNSEEN (the approved story; this wins over every reference picture):\n"
             "- Jun: “…” No readable eyes or nose of Jun anywhere in this picture, however near they are; of the face only "
             "the mouth shows.\nSpeaker 1 says: {가!}, only Speaker 1's mouth moves")
    assert cmp.clip_face(block, "Jun") == v2.EYES_HIDDEN
    assert cmp.clip_face(block, "Mina") == v2.SEEN  # "mouth" elsewhere in the text says nothing of Mina
    behind = "SEEN FROM BEHIND (the approved direction):\n- Mina: “…” In this picture the camera is behind Mina."
    assert cmp.clip_face(behind, "Mina") == v2.BEHIND
    compact = "Characters:\n- Jun (screen right): male. Jun's eyes and nose stay hidden for the whole clip, exactly as ..."
    assert cmp.clip_face(compact, "Jun") == v2.EYES_HIDDEN and cmp.clip_face(compact, "Ju") == v2.SEEN


def test_06_s_door_is_its_opening_sentence_and_a_difference_is_for_a_person():
    assert cmp.door_06("The front door starts narrowly ajar. Later she pulls the door shut.") == "narrow"
    assert cmp.door_06("Narin stands by the window. She pulls the door shut.") is None  # a later sentence is a movement


def test_a_dated_change_explains_only_the_kind_of_difference_it_makes():
    shot = record()["shots"]["SH1"]
    early = "2026-12-19T01:00:00+00:00"
    assert cmp._dated("SH1", "keyframe", "door.x", "half", "narrow", early, "door")["explained"]
    assert not cmp._dated("SH1", "keyframe", "door.x", "open", "closed", early, "door")["explained"]
    assert not cmp._dated("SH1", "keyframe", "text.size", "close-up", "medium shot", early, "size")["explained"]
    assert cmp._dated("SH1", "keyframe", "text.size", "close-up", "", early, "size")["explained"]
    other_room = frame_of(shot, drawn=early, camera={"room": "corridor", "x": 0, "y": 0, "z": 1, "yaw": 0})
    shot = copy.deepcopy(shot)
    shot["requests"]["keyframe"]["camera"] = {"room": "hall", "x": 0, "y": 0, "z": 1, "yaw": 0}
    row = next(r for r in cmp.keyframe(shot, other_room) if r["fact"] == "camera.position")
    assert row["state"] == cmp.DIFFER and not row["explained"]  # another room is not 10dbed273's doing


def test_an_object_the_words_do_not_name_explains_a_spec_drawn_before_it_was_left_out():
    shot = copy.deepcopy(record()["shots"]["SH1"])
    shot["requests"]["keyframe"]["unnamedLeftOut"] = ["phone"]
    phone = {"entityId": "phone", "heldBy": MINA, "description": "Mina's phone"}

    def props_row(drawn, extra=(phone,)):
        frame = frame_of(shot, drawn=drawn)
        frame["shotSpec"]["props"] = [*frame["shotSpec"].get("props", []), *extra]
        found = cmp.keyframe(shot, frame)
        return next(r for r in found if r["fact"] == "props"), next(r for r in found if r["fact"] == "shotSpec")

    props, spec = props_row("2026-12-19T01:16:02Z")
    assert props["class"] == spec["class"] == v2.TEMPORAL and props["explained"] and spec["explained"]
    assert "54468d65e" in props["cause"]
    props, spec = props_row("2026-12-20T00:00:00Z")  # drawn after: the object should have been left out
    assert props["class"] == v2.TRUE_CONFLICT and not props["explained"] and not spec["explained"]
    other = {"entityId": "cup", "heldBy": MINA, "description": "a cup"}
    props, _ = props_row("2026-12-19T01:16:02Z", extra=(other,))  # not the object the words leave out
    assert not props["explained"]
    shot["requests"]["keyframe"]["unnamedLeftOut"] = ["phone", "cap"]  # the cap also comes later: the old request had
    props, _ = props_row("2026-12-19T01:16:02Z")  # already left it out, so only the phone is extra, and that is explained
    assert props["class"] == v2.TEMPORAL and props["explained"]
