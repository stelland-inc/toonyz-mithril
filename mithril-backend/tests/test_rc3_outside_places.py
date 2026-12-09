"""E2E 2026-11-18 (owner: "Pause, fix code first"): the far side of a door in the room's own words.

사방신 ep.1, direction a4f5209a: constrained staging describes only the room's six zones, so the hallway outside the
front door was only an endpoint (``ext_z_door``). Keyframes 2-4, 2-6, 2-7, 3-1 and 3-2 were sent the room picture, and
STAGING never said where Baek Eunho stood, so he was drawn inside Narin's room. Now the far side takes the room
geometry's label ("outside the front door"): the zone view sends the hallway picture for it, a shot seen from outside
(its foreground outside) takes the outside alone, and STAGING says which side of the door each person is on.
Clip 2-4 (the owner, after the run): someone arriving during the shot takes the side the arrival takes them to, and
the arrival reads "arrives outside the front door", not "comes in". Offline and $0."""

from __future__ import annotations

import asyncio
import copy
import re

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from app.workers.handlers.rc3_calls import zone_view_sources
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR
from tests.test_rc3_state_v2_readers_b2_3 import Z_DOOR, _doc, _ref_s02, registered  # noqa: F401  (fixture)
from tests.test_rc3_zone_views import SOURCES, Runs, background

OUT = "outside the front door"


def _bare(frames: dict[str, list[dict]] | None = None) -> dict:
    """REF S02 whose staging describes only the room's zones, as constrained staging does: the visitor's space beyond
    the door is labelled only by the room geometry ("outside the front door (not modelled)")."""
    g = copy.deepcopy(_ref_s02(describe_outside=False)[0])
    for shot_id, in_frame in (frames or {}).items():
        next(x for x in g["scene"]["shots"] if x["shot_id"] == shot_id)["in_frame"] = in_frame
    res = v2.evaluate_scene(s.scene_input(g, "S02_MEETING", release="all"), None)
    return v2.scene_record(g, res)["graph"]


def _front(fore: str, back: str) -> list[dict]:
    return [{"entity_id": fore, "depth": "fore"}, {"entity_id": back, "depth": "mid"}]


# --- the place itself ------------------------------------------------------------------------------------------------


def test_the_far_side_takes_the_room_s_label_else_the_door_s_name_never_an_id():
    zones = {"z_door": {"description": "front-door area (room boundary)"}}
    openings = {"obj_door": {"opening_id": "obj_door", "between": ["z_door", "ext_z_door"], "description": "door"}}
    geo = {"spaces": {"ext_z_door": {"opening_id": "obj_door", "label": "outside the front door (not modelled)"}},
           "openings": {"obj_door": {"between": ["z_door", "ext_z_door"], "name": "door"}}}
    assert v2._outside_places(zones, openings, geo) == {
        "ext_z_door": {"zone_id": "ext_z_door", "description": "outside the front door", "outside": True}}
    # no label: the opening's name, as it reads after "outside"
    assert v2._outside_places(zones, openings, {**geo, "spaces": {}})["ext_z_door"]["description"] == "outside the door"
    named = {"obj_door": {**openings["obj_door"], "description": "Narin's apartment front door"}}
    assert v2._outside_places(zones, named, {})["ext_z_door"]["description"] == "outside Narin's apartment front door"
    # nothing names it: no place, never the ID
    assert v2._outside_places(zones, {"obj_door": {"between": ["z_door", "ext_z_door"]}}, {}) == {}
    unlabelled = {"spaces": {"ext_z_door": {"opening_id": "obj_door", "label": ""}}}
    assert v2._outside_places(zones, {"obj_door": {"between": ["z_door", "ext_z_door"]}}, unlabelled) == {}
    # a side the scene describes as a zone stays the zone's
    described = {**zones, "ext_z_door": {"description": "the hallway"}}
    assert v2._outside_places(described, openings, geo) == {}


def test_reading_a_door_name_after_outside():
    assert v2._the("door") == "the door"
    assert v2._the("The front door") == "the front door"
    assert v2._the("Narin's apartment front door") == "Narin's apartment front door"
    assert v2._the("a side door") == "a side door"


def test_the_shot_across_the_door_lists_both_sides_and_a_view_from_outside_only_the_outside():
    assert v2.places_for_shot_v2(_doc(_bare()), "SH009") == [Z_DOOR, OUT]
    seen_from_outside = _bare({"SH009": _front(VISITOR, HOST)})
    assert v2.places_for_shot_v2(_doc(seen_from_outside), "SH009") == [OUT]
    seen_from_inside = _bare({"SH009": _front(HOST, VISITOR)})
    assert v2.places_for_shot_v2(_doc(seen_from_inside), "SH009") == [Z_DOOR, OUT]


# --- the zone view -----------------------------------------------------------------------------------------------------


def test_the_far_side_is_sent_the_hallway_picture(registered):  # noqa: F811
    def view(graph: dict, shot_id: str) -> str:
        out = asyncio.run(zone_view_sources(Runs([background()]), "p", _doc(graph), shot_id, SOURCES, True,
                                            first_frame=True))
        return out["BG:L_FLAT"]["view"]

    assert view(_bare({"SH008": [{"entity_id": VISITOR}]}), "SH008") == "view:hallway"  # only the visitor, outside
    assert view(_bare({"SH009": _front(VISITOR, HOST)}), "SH009") == "view:hallway"  # over his shoulder, from outside
    assert view(_bare({"SH009": _front(HOST, VISITOR)}), "SH009") == "medium"  # from inside: the room and its door
    assert view(_bare(), "SH004") == "medium"  # HOST in bed: the room


# --- STAGING ------------------------------------------------------------------------------------------------------------


def _staging(graph: dict, shot_id: str) -> str:
    return v2.compile_staging_v2(graph, shot_id, {}, first_frame=True) or ""


def _line(text: str, who: str) -> str:
    return next(x for x in text.splitlines() if re.match(rf"In frame: {re.escape(who)}[ ,.]", x))


def test_staging_says_which_side_of_the_door_each_person_is_on():
    text = _staging(_bare({"SH009": _front(HOST, VISITOR)}), "SH009")
    assert OUT in _line(text, VISITOR)
    assert _line(text, HOST).startswith(f"In frame: {HOST} in the foreground, {Z_DOOR},")  # "inside the …" as it is
    assert "ext_z_door" not in text and "not modelled" not in text


def test_a_shot_of_the_far_side_alone_takes_it_as_its_place():
    text = _staging(_bare({"SH008": [{"entity_id": VISITOR}]}), "SH008")
    assert re.search(rf"^Place: {OUT}[;.]", text, re.MULTILINE)
    assert OUT in _line(text, VISITOR)


def test_a_shot_across_the_door_is_placed_on_the_camera_s_side():
    def place(frames: list[dict]) -> str:
        text = _staging(_bare({"SH009": frames}), "SH009")
        return next(x for x in text.splitlines() if x.startswith("Place: "))

    both_mid = [{"entity_id": VISITOR, "depth": "mid"}, {"entity_id": HOST, "depth": "mid"}]
    assert place(both_mid).startswith(f"Place: {Z_DOOR}")  # seen from inside, though the visitor is named first
    assert place(_front(VISITOR, HOST)).startswith(f"Place: {OUT}")  # over his shoulder: seen from outside
    assert place(_front(HOST, VISITOR)).startswith(f"Place: {Z_DOOR}")


def test_someone_outside_and_out_of_frame_is_named_with_the_far_side():
    text = _staging(_bare({"SH008": [{"entity_id": HOST}]}), "SH008")
    assert f"Not in frame: {VISITOR} ({OUT})." in text
    assert OUT not in _line(text, HOST) and "inside" not in _line(text, HOST)  # nobody outside in frame: as before


def test_a_shot_inside_the_room_is_printed_as_before():
    bare, described = _bare(), _ref_s02()[1]
    for shot_id in ("SH001", "SH004"):
        assert _staging(bare, shot_id) == _staging(described, shot_id)


@pytest.mark.parametrize("description,expected", [
    ("front-door area (room boundary)", "inside, in the front-door area (room boundary)"),
    ("inside the front door", "inside the front door"),
    ("by the window", "inside, by the window"),
])
def test_the_inside_side_reads_naturally(description, expected):
    zones = {"z_door": {"description": description}}
    assert v2._side_of("z_door", zones, {"ext": {"description": OUT}}, True) == expected
    assert v2._side_of("z_door", zones, {"ext": {"description": OUT}}, False) is None
    assert v2._side_of("ext", zones, {"ext": {"description": OUT}}, False) == OUT


def test_the_dispatch_serves_the_new_places(registered):  # noqa: F811
    doc = _doc(_bare({"SH009": _front(VISITOR, HOST)}))
    assert sg.places_for_shot(doc, "SH009", first_frame=True) == [OUT]


# --- an arrival during the shot (E2E 2026-11-18, clip 2-4) -------------------------------------------------------------
#
# Owner: as Narin pulls the door open, Baek Eunho is already inside the room. REF S02's SH006 is the same beat: the
# visitor is absent at the first frame and arrives during the shot (``enter`` to ``ext_z_door``) as the host opens the
# door. STAGING said "{visitor} comes in" and gave him no side, so the clip put him in the room.


def _clip(graph: dict, shot_id: str) -> str:
    return v2.compile_staging_v2(graph, shot_id, {}, first_frame=False) or ""


def _events(text: str) -> str:
    return next(x for x in text.splitlines() if x.startswith("In this shot: "))


def test_an_arrival_beyond_the_door_reads_as_arriving_outside_it():
    text = _clip(_bare(), "SH006")
    assert f"{VISITOR} arrives {OUT}." in _events(text)
    assert "comes in" not in text and "ext_z_door" not in text and "not modelled" not in text


def test_someone_arriving_beyond_the_door_is_printed_on_that_side():
    text = _clip(_bare(), "SH006")
    assert _line(text, VISITOR) == f"In frame: {VISITOR}, {OUT}, standing, wearing dark coat, arriving during the shot."
    assert f"{HOST}, {Z_DOOR}, running" in _line(text, HOST)  # the host is inside: "inside the front door"
    assert re.search(rf"^Place: {Z_DOOR}[;.]", text, re.MULTILINE)  # seen from inside, as the direction framed it


def test_an_arrival_in_the_foreground_beyond_the_door_puts_the_camera_outside():
    text = _clip(_bare({"SH006": _front(VISITOR, HOST)}), "SH006")
    assert re.search(rf"^Place: {OUT}[;.]", text, re.MULTILINE)
    assert _line(text, VISITOR).startswith(f"In frame: {VISITOR} in the foreground, {OUT},")


def test_the_keyframe_still_shows_nobody_arriving():
    for graph in (_bare(), _bare({"SH006": _front(VISITOR, HOST)})):
        text = _staging(graph, "SH006")
        assert VISITOR not in text and OUT not in text and "In this shot" not in text
        assert re.search(rf"^Place: {Z_DOOR}[;.]", text, re.MULTILINE)


def test_an_arrival_into_a_zone_staging_describes_reads_as_before():
    described = _ref_s02()[1]  # the far side is a staging zone here, so it is not an outside place
    text = _clip(described, "SH006")
    assert f"{VISITOR} comes in to outside the front door (not modelled)." in _events(text)
    assert f"In frame: {VISITOR}, standing," in text  # no side: nobody is across a door staging leaves undescribed


def test_the_clip_check_times_the_arrival_in_the_same_words(registered):  # noqa: F811
    questions = [i["question"] for i in v2.clip_checklist_v2(_doc(_bare()), "SH006", timing=True)
                 if i["kind"] == "timing"]
    assert f"Does this happen in the clip: {VISITOR} arrives {OUT}? If it does, give the second it happens in " \
           "seconds." in questions
    assert not any("comes in" in q for q in questions)


@pytest.mark.parametrize("verb,to,expected", [
    ("enter", "ext", f"{VISITOR} arrives {OUT}"),
    ("appear", "ext", f"{VISITOR} appears {OUT}"),
    ("enter", "hall", f"{VISITOR} arrives in the hallway"),
    ("enter", "z_door", f"{VISITOR} comes in to the room's door area"),  # a room zone: as before
])
def test_an_arrival_sentence(verb, to, expected):
    outside = {"ext": {"description": OUT}, "hall": {"description": "hallway"}}
    say = {VISITOR: VISITOR, "z_door": "the room's door area"}.get
    event = {"verb": verb, "actor": VISITOR, "to": to}
    assert v2._event_sentence_v2(event, say, {}, {}, outside) == expected
    if to in outside:  # without the outside places the far side has no name, as before
        assert v2._event_sentence_v2(event, say, {}, {}) == f"{VISITOR} {'comes in' if verb == 'enter' else 'appears'}"
    assert v2._event_sentence_v2({**event, "actor": "C_NOBODY"}, say, {}, {}, outside) is None  # never an ID


# --- CD-105 (rc3_handoff_carry_enabled): with a room, its own geometry still decides ------------------------------------


@pytest.mark.parametrize("shot_id,frames", [
    ("SH009", _front(HOST, VISITOR)), ("SH009", _front(VISITOR, HOST)), ("SH008", [{"entity_id": VISITOR}]),
    ("SH008", [{"entity_id": HOST}]), ("SH004", None), ("SH005", None), ("SH006", None), ("SH007", None),
])
def test_cd105_the_carry_leaves_a_room_s_far_side_as_it_is(shot_id, frames):
    """The far side here is the room's ``ext_`` space, which staging does not describe: no door between two described
    zones, so the hand-off carry adds nothing; the room's outside rules print as before."""
    graph = _bare({shot_id: frames} if frames else None)
    on = v2.compile_staging_v2(graph, shot_id, {}, first_frame=True, handoff=True)
    assert on and on == _staging(graph, shot_id)


def test_cd105_with_a_room_a_described_hallway_is_never_beyond_the_place():
    """REF S02 with a room, the hallway described as a zone and a staging door between it and the entryway (review R-7:
    the first version of this test had no staging door, so no side clause ran and its asserts held vacuously). The
    F-5b rule is for roomless places only: each person is "across the front door" from the other side, never "on the
    outside of" it."""
    from app.core import rc3_handoff_carry as carry

    described = copy.deepcopy(_ref_s02()[1])
    geography = described["scene"]["geography"]
    geography["zones"] = [{"zone_id": "z_bed", "description": "the bed"},
                          {"zone_id": "z_door", "description": "the entryway"},
                          {"zone_id": "ext_z_door", "description": "the hallway outside the flat"}]
    geography["openings"] = [{"opening_id": "d_front", "between": ["z_door", "ext_z_door"],
                              "description": "the front door"}]
    zones, openings = sg._zones(described["scene"]), sg._openings(described["scene"])
    assert carry.beyond_zones(zones, openings, roomless=False) == {}
    text = v2.compile_staging_v2(described, "SH009", {}, first_frame=True, handoff=True)
    assert _line(text, HOST).startswith(f"In frame: {HOST}, in the entryway, across the front door from the hallway "
                                        "outside the flat,")
    assert _line(text, VISITOR).startswith(f"In frame: {VISITOR}, in the hallway outside the flat, across the front door "
                                           "from the entryway,")
    assert "on the outside of" not in text and "on the inside of" not in text
