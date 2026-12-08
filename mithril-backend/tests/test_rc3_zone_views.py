"""QA Q2 finding (intent rc3-one-background-for-every-zone): one background for the flat and its hallway.

The flat's only RC3 background showed the room facing its door, so the hallway shots (SH008, SH009,
SH011) each invented a hallway and a door, and SH008 put the visitor inside the room. A background
can now carry more views, and a frame is sent the one that fits the zone on screen. The zone and
background texts below are the Q2 direction's own.
"""

import asyncio

from app.core import rc3_scene_graph as sg
from app.core import rc3_storyboard
from app.core import rc3_zone_views as zv
from app.workers.handlers.rc3_calls import zone_view_sources
from tests.test_rc3_staging import staging_reply

ROOM = ("A cramped tiny one-room studio apartment in Seoul, empty and unoccupied: one single bed with a rumpled "
        "blanket, a small desk, a smartphone on the pillow, morning sunlight through one small window, the front "
        "door visible.")
HALLWAY = "The narrow hallway outside the apartment's front door, seen from the hallway"
Z_ROOM = "A cramped one-room studio apartment with a single bed, a small desk, and a front door."
Z_HALL = "The hallway outside the apartment door."
Z_ENTRANCE = "The cramped entrance area of Narin's small studio apartment."


def background(with_view=True):
    angles = [{"angle": "medium", "imageRef": "https://cdn/medium.webp", "sheetDrawnAt": 1}]
    if with_view:
        angles.append({"angle": "view:hallway", "rc3View": True, "description": HALLWAY,
                       "imageRef": "https://cdn/hallway.png"})
    # a Pipeline A angle without rc3View is never an RC3 view
    angles.append({"angle": "Worm View", "imageRef": "https://cdn/worm.png", "description": "hallway door outside"})
    return {"id": "bg1", "name": "나린의 자취방", "description": ROOM, "angles": angles}


SOURCES = {
    "BG:L_FLAT": {"imageRef": "https://cdn/medium.webp", "name": "나린의 자취방", "sheetType": "background", "docId": "bg1"},
    "CHAR:P1": {"imageRef": "https://cdn/p1.png", "name": "P1", "sheetType": "prop", "docId": "p1"},
}


def test_the_view_that_fits_the_zone_on_screen():
    views = zv.views_of(background())
    assert [v["view"] for v in views] == ["medium", "view:hallway"]
    assert zv.pick_view(views, Z_HALL)["view"] == "view:hallway"
    assert zv.pick_view(views, Z_ROOM)["view"] == "medium"
    assert zv.pick_view(views, Z_ENTRANCE)["view"] == "medium"  # inside the flat: the room's own image
    assert zv.pick_view(views, None)["view"] == "medium"
    assert zv.pick_view(views, "a rooftop at night")["view"] == "medium"  # nothing fits better: medium


def test_only_backgrounds_are_swapped_and_the_view_is_recorded():
    out = zv.sources_for_shot(SOURCES, [background()], Z_HALL)
    assert out["BG:L_FLAT"]["imageRef"] == "https://cdn/hallway.png" and out["BG:L_FLAT"]["view"] == "view:hallway"
    assert out["CHAR:P1"] == SOURCES["CHAR:P1"]
    room = zv.sources_for_shot(SOURCES, [background()], Z_ROOM)
    assert room["BG:L_FLAT"]["imageRef"] == "https://cdn/medium.webp" and room["BG:L_FLAT"]["view"] == "medium"
    # no RC3 view, or no doc: as the direction pinned it
    assert zv.sources_for_shot(SOURCES, [background(with_view=False)], Z_HALL) == SOURCES
    assert zv.sources_for_shot(SOURCES, [], Z_HALL) == SOURCES
    frame = {"start_state": "s", "visual_instruction": "v", "asset_ids": ["CHAR:P1", "BG:L_FLAT"]}
    refs = rc3_storyboard.frame_request(frame, out)["references"]
    assert refs[1]["view"] == "view:hallway" and "view" not in refs[0]


def test_adding_a_view_twice_replaces_it():
    doc = background()
    angles = zv.add_view(doc, "hallway", HALLWAY, "https://cdn/hallway2.png", "p", 5)
    assert [a["angle"] for a in angles] == ["medium", "Worm View", "view:hallway"]
    assert angles[-1]["imageRef"] == "https://cdn/hallway2.png" and angles[-1]["rc3View"] is True


def direction():
    g = staging_reply("SC1", ("SH1", "SH2"), in_frame=[{"entity_id": "P1", "screen": "center", "depth": "mid"}])
    g["scene"]["geography"]["zones"] = [{"zone_id": "z_apt", "description": Z_ROOM},
                                        {"zone_id": "z_hall", "description": Z_HALL}]
    g["scene"]["entry"]["characters"][0]["zone"] = "z_hall"
    return {"directionDigest": "dd", "sceneGraphDigest": "dd", "assetSources": SOURCES,
            "sceneGraphs": {"SC1": {"graph": g, "violations": [], "error": None}}}


class Runs:
    def __init__(self, backgrounds=None, fail=False):
        self.backgrounds, self.fail = backgrounds or [], fail

    async def list_backgrounds(self, project_id):
        if self.fail:
            raise RuntimeError("firestore down")
        return self.backgrounds


def test_a_frame_reads_the_place_staging_prints():
    doc = direction()
    assert sg.places_for_shot(doc, "SH1") == [Z_HALL]
    assert sg.compile_staging(doc["sceneGraphs"]["SC1"]["graph"], "SH1", {}).splitlines()[1].startswith(
        "Place: The hallway outside the apartment door")
    swapped = asyncio.run(zone_view_sources(Runs([background()]), "p", doc, "SH1", SOURCES, True))
    assert swapped["BG:L_FLAT"]["view"] == "view:hallway"
    # gate off, unreadable backgrounds: unchanged
    assert asyncio.run(zone_view_sources(Runs([background()]), "p", doc, "SH1", SOURCES, False)) is SOURCES
    assert asyncio.run(zone_view_sources(Runs(fail=True), "p", doc, "SH1", SOURCES, True)) is SOURCES


def split_direction():
    """QA Q2's SH009: the visitor (P1) in the hallway, Narin (P2) inside the flat, the door open between."""
    doc = direction()
    g = doc["sceneGraphs"]["SC1"]["graph"]
    g["scene"]["geography"]["openings"] = [{"opening_id": "o_door", "between": ["z_apt", "z_hall"],
                                            "description": "The front door of the apartment."}]
    g["scene"]["entry"]["openings"] = [{"opening_id": "o_door", "state": "open"}]
    g["scene"]["entry"]["characters"][0]["name"] = "Baek Eunho"
    g["scene"]["entry"]["characters"].append(
        {"entity_id": "P2", "name": "Narin", "present": True, "zone": "z_apt", "posture": "fallen", "facing": "P1",
         "holding": [], "outfit": "", "condition": ""})
    for shot in g["scene"]["shots"]:
        shot["in_frame"] = [{"entity_id": "P1", "screen": "left", "depth": "mid"},
                            {"entity_id": "P2", "screen": "right", "depth": "mid"}]
    return doc


def test_a_shot_across_the_door_keeps_the_room_and_says_who_is_where():
    doc = split_direction()
    assert sg.places_for_shot(doc, "SH1") == [Z_HALL, Z_ROOM]
    swapped = asyncio.run(zone_view_sources(Runs([background()]), "p", doc, "SH1", SOURCES, True))
    assert swapped["BG:L_FLAT"]["view"] == "medium"  # not the hallway: Narin is inside
    graph = doc["sceneGraphs"]["SC1"]["graph"]
    old = sg.compile_staging(graph, "SH1", {})
    assert old.splitlines()[1].startswith("Place: The hallway outside the apartment door;")  # gate off: as before
    new = sg.compile_staging(graph, "SH1", {}, split_place=True).splitlines()[1]
    assert new == ("Place: Either side of the front door of the apartment: Baek Eunho in the hallway outside the "
                   "apartment door; Narin in a cramped one-room studio apartment with a single bed, a small desk, "
                   "and a front door; night, a flickering street lamp.")
    # both in the hallway: the hallway view, and the place as before
    assert zv.pick_for_places(zv.views_of(background()), [Z_HALL, Z_HALL])["view"] == "view:hallway"
    assert zv.pick_for_places(zv.views_of(background()), [])["view"] == "medium"


def test_cd105_the_carry_keeps_this_v1_scene_s_split_place_and_adds_no_side():
    """CD-105 (rc3_handoff_carry_enabled): an unstamped (v1) graph has no door positions or room geometry, so the
    hand-off carry adds nothing to its STAGING; the split place is the zone-view rule's, as before (F-1 passes it to
    the clip the same way)."""
    graph = split_direction()["sceneGraphs"]["SC1"]["graph"]
    for split in (False, True):
        assert sg.compile_staging(graph, "SH1", {}, split_place=split, handoff=True) == \
            sg.compile_staging(graph, "SH1", {}, split_place=split)
