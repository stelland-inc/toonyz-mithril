"""Audit P1.4 (VIS-02/15/16; intent rc3-a-place-is-one-camera-relative-picture): place sets.

Every room shot reproduced the background's wide composition, angles it did not show were invented,
and people were drawn into backgrounds. The fixture place: a door and a bed on the far wall, a desk
on the left, a window on the right; Mira stands in the alley zone. No provider is called here.
"""

from types import SimpleNamespace

import pytest

from app.api.routes import rc3_places as places_route
from app.core import rc3_places, rc3_profiles, rc3_shot_spec, rc3_zone_views
from app.core import rc3_visual_qa as qa
from app.models.reference_roles import validate_reference_roles
from app.prompts.image import ACTIVE_IMAGE_REFERENCE_ROLES_PROMPT
from app.prompts.rc3_shot_rules import KEEP_THE_PLACE
from app.services import rc3_places as places
from app.workers.handlers import rc3_frame_generation as frame_handler
from tests.test_rc3_frame_handler import env  # noqa: F401
from tests.test_rc3_visual_qa import doc

RECORD = {
    "elements": [
        {"element": "door", "identity": "grey wood door, glass upper panel", "wall": "far"},
        {"element": "desk", "identity": "white desk with a lamp", "wall": "left"},
        {"element": "window", "identity": "sash window, blue curtains", "wall": "right"},
    ],
    "zones": {"hallway beyond the door": "behind"},
    "light": "night, desk lamp",
}


def spec(toward="Mira", zone="desk corner", zones=None):
    return {
        "framing": {"toward": toward},
        "visibleCast": [{"entityId": "P1", "name": "Mira", "zone": zone}],
        "place": {"zone": zone},
        "zones": zones or {},
    }


# --- the record -----------------------------------------------------------------------------------

def test_a_record_keeps_elements_by_wall_and_drops_bad_rows():
    record, errors = rc3_places.clean_record({
        "elements": [{"element": " door ", "identity": "grey", "wall": "far"}, {"element": "x", "wall": "up"}],
        "zones": {"hall": "behind", "": "far"}, "light": "day",
    })
    assert record == {"elements": [{"element": "door", "identity": "grey", "wall": "far"}],
                      "zones": {"hall": "behind"}, "light": "day"}
    assert errors == ["ELEMENT_INVALID", "ZONE_INVALID"]


def test_the_set_block_names_each_element_and_never_a_position():
    """VIS-T22 (in code): no screen position reaches the prompt."""
    block = rc3_places.set_block(RECORD)
    assert block.splitlines() == [
        "SET (this place's fixed elements; keep how each looks, wherever the camera is):",
        "- door: grey wood door, glass upper panel", "- desk: white desk with a lamp", "- window: sash window, blue curtains"]
    assert not any(w in block for w in ("left", "right", "far wall"))
    assert rc3_places.set_block({}) is None


# --- geometry -------------------------------------------------------------------------------------

def test_a_zone_is_at_the_wall_the_pd_linked_or_of_the_element_it_names():
    assert rc3_places.wall_for_zone(RECORD, "the hallway outside") == "behind"
    assert rc3_places.wall_for_zone(RECORD, "by the desk") == "left"
    assert rc3_places.wall_for_zone(RECORD, "at the window") == "right"
    assert rc3_places.wall_for_zone(RECORD, "middle of the room") is None
    assert rc3_places.wall_for_zone(None, "by the desk") is None


def test_the_camera_faces_the_wall_of_whoever_it_looks_towards():
    """VIS-T24 (in code): geometry picks the wall, not the words of the whole shot."""
    assert rc3_places.faced_wall(spec(), RECORD) == "left"
    assert rc3_places.faced_wall(spec(zone="z1", zones={"z1": "by the window"}), RECORD) == "right"
    assert rc3_places.faced_wall(spec(toward=None), RECORD) == "left"  # the first one in frame
    assert rc3_places.faced_wall(spec(), None) is None


def test_a_camera_on_an_opening_faces_its_wall_and_a_shot_across_zones_guesses_none():
    """Sandbox QA 2026-11-15: SH006 looked at the door ("o_door"); SH009 was a two-shot across it."""
    assert rc3_places.faced_wall(spec(toward="o_door"), {**RECORD, "zones": {}}) == "far"
    across = spec()
    across["visibleCast"] = [{"entityId": "P1", "name": "Mira", "zone": "room"}, {"entityId": "P2", "name": "Eunho", "zone": "hall"}]
    assert rc3_places.faced_wall(across, RECORD) is None


def test_a_plate_must_face_the_wall_and_pass_its_people_check():
    views = [{"name": "desk", "faces": "left", "imageRef": "d1", "peopleCheck": "fail"},
             {"name": "desk-2", "faces": "left", "imageRef": "d2", "peopleCheck": "pass"},
             {"name": "win", "faces": "right", "imageRef": "w"}]
    assert rc3_places.pick_plate(views, "left")["name"] == "desk-2"
    assert rc3_places.pick_plate(views, "far") is None and rc3_places.pick_plate(views, None) is None
    assert rc3_places.pick_plate(views, "behind") is None


def test_people_results():
    """VIS-T03 (in code): one person drawn into a background fails it."""
    assert rc3_places.people_result({"people": 0, "where": ""})["status"] == "pass"
    assert rc3_places.people_result({"people": 2, "where": "at the door"}) == {
        "people": 2, "where": "at the door", "duplicates": [], "status": "fail"}


def test_a_plate_that_draws_a_fixed_element_twice_fails():
    """Sandbox QA 2026-11-15: the first bed-wall plate drew two beds; the place has one bed, two ACs."""
    record = {"elements": [{"element": "bed", "wall": "left"}, {"element": "air conditioner", "wall": "left"},
                           {"element": "air conditioner", "wall": "right"}]}
    reply = {"people": 0, "where": "", "counts": [{"element": "bed", "count": 2},
                                                   {"element": "air conditioner", "count": 2}, {"element": "sofa", "count": 1}]}
    result = rc3_places.people_result(reply, record)
    assert result["duplicates"] == [{"element": "bed", "count": 2, "expected": 1}] and result["status"] == "fail"
    assert rc3_places.element_names(record) == ["bed", "air conditioner"]
    assert rc3_places.people_key("img", record) != rc3_places.people_key("img")
    assert rc3_places.people_errors({"people": "two"}) == ["SCHEMA:$.people"]


# --- #1120: people apart from doubled items -------------------------------------------------------

DOUBLED = {"people": 0, "where": "", "duplicates": [{"element": "window", "count": 12, "expected": 2}],
           "status": "fail"}
PEOPLED = {"people": 2, "where": "at the door", "duplicates": [], "status": "fail"}


def test_with_warn_only_people_fail_a_picture():
    assert rc3_places.people_status(None, warn=True) is None and rc3_places.people_status(None, warn=False) is None
    assert rc3_places.people_status(DOUBLED, warn=True) == "pass"
    assert rc3_places.people_status(PEOPLED, warn=True) == "fail"
    assert rc3_places.people_status(DOUBLED, warn=False) == "fail"


@pytest.mark.asyncio
@pytest.mark.parametrize("warn, people, sent", [(True, "pass", "desk"), (False, "fail", "master")])
async def test_the_fallback_to_the_master_does_not_fire_for_doubles_alone(monkeypatch, warn, people, sent):
    async def check(runs, job, project_id, image_ref, image=None, *, check_now=True, record=None):
        return DOUBLED

    monkeypatch.setattr(places, "people_check", check)
    monkeypatch.setattr(places.rc3_video, "_warn_gate", lambda: warn)
    out, choice, _ = await places.place_sources(PlaceRuns(RECORD, ANGLES), None, "p", SOURCES, spec(), integrity=True)
    assert choice["BG:L1"]["people"] == people
    assert out["BG:L1"]["imageRef"] == f"https://cdn/{sent}.png"


@pytest.mark.asyncio
@pytest.mark.parametrize("warn", [True, False])
async def test_a_rechecked_plate_that_only_doubles_items_is_picked_with_warn(monkeypatch, warn):
    background = {"id": "b1", "angles": [dict(ANGLES[0]), {**ANGLES[1], "peopleCheck": "fail"}]}

    class Runs:
        async def get_background(self, project_id, background_id):
            return background

        async def get_place_record(self, project_id, background_id):
            return RECORD

        async def change_background_angles(self, project_id, background_id, change):
            background["angles"] = change({**background})
            return dict(background)

    async def check(runs, job, project_id, image_ref, image=None, *, check_now=True, record=None):
        return DOUBLED

    async def allowed(*args):
        return None

    monkeypatch.setattr(places, "people_check", check)
    monkeypatch.setattr(places_route, "get_rc3_run_service", Runs)
    monkeypatch.setattr(places_route, "require_project_decider", allowed)
    monkeypatch.setattr(places_route.rc3_video, "_warn_gate", lambda: warn)
    monkeypatch.setattr(places_route.get_settings(), "rc3_place_sets_enabled", True)
    answer = await places_route.post_rc3_place_people(
        places_route.Rc3PlacePeopleRequest(project_id="p", background_id="b1", view_name="desk"),
        SimpleNamespace(uid="u1", name="PD", email=None))
    plate = rc3_places.pick_plate(rc3_zone_views.pd_views(background), "left")
    assert (plate or {}).get("name") == ("desk" if warn else None)
    assert answer["check"]["duplicates"] == DOUBLED["duplicates"]
    assert answer["mediumPeopleCheck"] == ("pass" if warn else "fail")
    assert answer.get("mediumDuplicates") == (DOUBLED["duplicates"] if warn else None)

# --- plates in the sources ------------------------------------------------------------------------

class PlaceRuns:
    def __init__(self, record, angles):
        self.record, self.angles = record, angles

    async def get_place_record(self, project_id, background_id):
        return self.record

    async def get_background(self, project_id, background_id):
        return {"id": background_id, "angles": self.angles}


ANGLES = [
    {"angle": "medium", "imageRef": "https://cdn/master.png"},
    {"angle": "view:desk", "rc3View": True, "description": "the desk corner", "imageRef": "https://cdn/desk.png",
     "faces": "left", "peopleCheck": "pass"},
]
SOURCES = {"BG:L1": {"sheetType": "background", "docId": "b1", "imageRef": "https://cdn/master.png"},
           "CHAR:P1": {"sheetType": "prop", "imageRef": "https://cdn/p1.png"}}


@pytest.fixture
def no_people_calls(monkeypatch):
    async def check(runs, job, project_id, image_ref, image=None, *, check_now=True, record=None):
        return {"status": "pass"}
    monkeypatch.setattr(places, "people_check", check)


@pytest.mark.asyncio
async def test_the_plate_facing_the_wall_is_sent(no_people_calls):
    """VIS-T23 (in code): a desk-corner shot gets the desk plate, not the master's wide picture."""
    out, choice, records = await places.place_sources(PlaceRuns(RECORD, ANGLES), None, "p", SOURCES, spec())
    assert out["BG:L1"]["imageRef"] == "https://cdn/desk.png" and out["CHAR:P1"] == SOURCES["CHAR:P1"]
    assert choice["BG:L1"] == {"wall": "left", "view": "desk", "reason": "faces_wall", "people": "pass"}
    assert records == {"BG:L1": RECORD}


@pytest.mark.asyncio
async def test_a_zone_view_the_words_chose_is_never_replaced_by_the_master(no_people_calls):
    """Sandbox QA 2026-11-15: a hallway shot names the door (far wall), but the hallway view is another
    zone, not a wall of the room; the master must not replace it."""
    hallway = {**SOURCES["BG:L1"], "imageRef": "https://cdn/hallway.png", "view": "view:hallway"}
    out, choice, _ = await places.place_sources(
        PlaceRuns({**RECORD, "zones": {}}, ANGLES), None, "p", {"BG:L1": hallway},
        spec(zone="z1", zones={"z1": "outside the door"}))
    assert out["BG:L1"]["imageRef"] == "https://cdn/hallway.png"
    assert choice["BG:L1"]["wall"] == "far" and choice["BG:L1"]["reason"] == "words"


@pytest.mark.asyncio
async def test_only_the_frames_own_backgrounds_are_looked_at(no_people_calls):
    """Sandbox QA 2026-11-15: a meadow shot was given the apartment's SET block."""
    meadow = {"sheetType": "background", "docId": "b2", "imageRef": "https://cdn/meadow.png"}
    _, choice, records = await places.place_sources(
        PlaceRuns(RECORD, ANGLES), None, "p", {**SOURCES, "BG:MEADOW": meadow}, spec(), asset_ids=["BG:MEADOW"])
    assert set(choice) == {"BG:MEADOW"} and set(records) == {"BG:MEADOW"}
    _, choice, records = await places.place_sources(
        PlaceRuns(RECORD, ANGLES), None, "p", {**SOURCES, "BG:MEADOW": meadow}, spec(), asset_ids=["CHAR:P1"])
    assert choice == {} and records == {}


@pytest.mark.asyncio
async def test_a_wall_without_a_plate_keeps_the_word_match_and_says_so(no_people_calls):
    _, choice, _ = await places.place_sources(PlaceRuns(RECORD, ANGLES), None, "p", SOURCES, spec(zone="at the window"))
    assert choice["BG:L1"]["reason"] == "no_plate_for_wall" and choice["BG:L1"]["wall"] == "right"
    out, choice, _ = await places.place_sources(PlaceRuns(None, ANGLES), None, "p", SOURCES, spec())
    assert out == SOURCES and choice["BG:L1"]["reason"] == "words"


# --- prompt, roles, checks ------------------------------------------------------------------------

def test_the_previous_shot_no_longer_keeps_the_place_or_who_is_where():
    assert validate_reference_roles(["continuity"], ["u"]) == ["continuity"]
    intro = ACTIVE_IMAGE_REFERENCE_ROLES_PROMPT.render(part="intro", index=2, label="previous shot", role="continuity")
    assert "framing and positions from the prompt" in intro and "who is where" not in intro


def test_the_place_check_asks_against_the_record_not_the_picture():
    """VIS-T25 (in code): a wall the background does not show is no longer an extra door."""
    items = qa.keyframe_checklist(doc(), "SH1", background="background: Alley", place_record=RECORD)
    place = [i for i in items if i["kind"] == "place"]
    assert len(place) == 1 and "door, desk, window" in place[0]["question"]
    assert "Compare the place" not in place[0]["question"]
    old = [i for i in qa.keyframe_checklist(doc(), "SH1", background="background: Alley") if i["kind"] == "place"]
    assert "Compare the place" in old[0]["question"]


def test_the_spec_lists_its_zones_and_views_carry_their_wall():
    assert rc3_shot_spec.build(doc(), "SH1")["zones"] == {"alley": "a narrow wet alley"}
    tagged = rc3_zone_views.set_view_fields({"angles": ANGLES}, "desk", {"faces": "right"})
    assert rc3_zone_views.pd_views({"angles": tagged})[0]["faces"] == "right"


def test_place_sets_are_in_rc3_v2_only():
    assert rc3_profiles.PROFILES["rc3.v2"]["rc3_place_sets_enabled"] is True
    assert "rc3_place_sets_enabled" not in rc3_profiles.PROFILES["rc3.v1"]


# --- the keyframe handler -------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_a_keyframe_gets_the_set_not_keep_the_place(env, monkeypatch, no_people_calls):  # noqa: F811
    env.runs.direction.update(doc())
    monkeypatch.setattr(frame_handler.settings, "rc3_place_sets_enabled", True)
    monkeypatch.setattr(frame_handler.settings, "rc3_keyframe_fixes_enabled", True)
    monkeypatch.setattr(frame_handler.settings, "rc3_scene_graph_enabled", True)

    async def record(project_id, background_id):
        return RECORD

    async def background(project_id, background_id):
        return {"id": background_id, "angles": [{"angle": "medium", "imageRef": "https://cdn/a.png"}]}

    env.runs.get_place_record, env.runs.get_background = record, background
    await frame_handler.process_rc3_frame("frame-1")
    prompt = env.provider.requests[-1][0].prompt
    assert rc3_places.SET_RULE in prompt and KEEP_THE_PLACE not in prompt
    assert "SET (this place's fixed elements" in prompt and "- door: grey wood door" in prompt
    assert env.runs.frame["placeSet"]["BG:L1"]["reason"] in ("words", "no_plate_for_wall", "faces_wall")
