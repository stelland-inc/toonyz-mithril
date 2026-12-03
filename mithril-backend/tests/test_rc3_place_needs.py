"""Owner decision B-3 (2026-11-18): the walls a direction's shots face, and which have no plate yet.

Read before keyframes are drawn (they start right after the storyboard), so the PD can draw a missing wall
first instead of paying for keyframes that each make it up anew. The wall and the plate are chosen exactly
as keyframes choose them (``faced_wall`` and ``pick_plate``); nothing here calls a provider.
"""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_places as route
from app.core import rc3_shot_spec
from app.services import rc3_places as places
from tests.test_rc3_places import ANGLES, RECORD, spec
from tests.test_rc3_visual_qa import doc

# Phase 0 P0-4g: these tests reach past the place routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_read_access_allowed")

USER = SimpleNamespace(uid="u1", name="PD Kim", email=None)
BG = {"sheetType": "background", "docId": "b1", "name": "Narin's room"}


class Runs:
    def __init__(self, record=RECORD, angles=ANGLES, direction=None, name="room"):
        self.record, self.angles, self.direction, self.name = record, angles, direction, name
        self.reads: list[tuple[str, str]] = []

    async def get_place_record(self, project_id, background_id):
        self.reads.append(("record", background_id))
        return self.record

    async def get_background(self, project_id, background_id):
        self.reads.append(("background", background_id))
        return {"id": background_id, "name": self.name, "angles": self.angles}

    async def get_direction(self, project_id, run_id, direction_id):
        return self.direction


def direction(shots, sources=None):
    return {"assetSources": sources or {"BG:L1": BG, "CHAR:P1": {"sheetType": "character", "docId": "c1"}},
            "direction": {"shots": shots}}


def shot(shot_id, *assets):
    return {"shot_id": shot_id, "asset_ids": list(assets or ["BG:L1", "CHAR:P1"])}


@pytest.fixture
def specs(monkeypatch):
    """The shot spec per shot id; a missing id raises, as a shot whose graph cannot be read."""
    table: dict[str, dict | None] = {}

    def build(direction_doc, shot_id, face_hidden=None):
        if shot_id not in table:
            raise RuntimeError("no graph")
        return table[shot_id]

    monkeypatch.setattr(rc3_shot_spec, "build", build)
    return table


@pytest.mark.asyncio
async def test_each_wall_once_in_wall_order_with_its_shots_and_whether_it_has_a_plate(specs):
    # SH3 looks at the door, but the PD linked "hallway beyond the door" to the wall behind: zone links win.
    specs.update(SH1=spec(zone="at the window"), SH2=spec(), SH3=spec(toward="door"), SH4=spec(zone="desk corner"),
                 SH5=spec(zone="glass panel"))
    shots = [shot(s) for s in ("SH1", "SH2", "SH3", "SH4", "SH5")]
    needs = await places.walls_needed(Runs(), "p", direction(shots))
    assert needs == [{
        "assetId": "BG:L1", "backgroundId": "b1", "name": "Narin's room", "hasRecord": True,
        "walls": [
            {"wall": "far", "shots": ["SH5"], "covered": True},  # the master itself
            {"wall": "left", "shots": ["SH2", "SH4"], "covered": True},  # the desk plate
            {"wall": "right", "shots": ["SH1"], "covered": False},  # no plate faces the window
            {"wall": "behind", "shots": ["SH3"], "covered": False},
        ],
        "unknown": [],
    }]


@pytest.mark.asyncio
async def test_a_plate_keyframes_would_not_use_does_not_cover_its_wall(specs):
    """A plate that failed its people check, or has no image, is never sent, so its wall is still missing."""
    specs.update(SH1=spec())
    failed = [ANGLES[0], {**ANGLES[1], "peopleCheck": "fail"}]
    blank = [ANGLES[0], {**ANGLES[1], "imageRef": None}]
    unchecked = [ANGLES[0], {**ANGLES[1], "peopleCheck": None}]
    for angles, covered in ((failed, False), (blank, False), (unchecked, True)):
        needs = await places.walls_needed(Runs(angles=angles), "p", direction([shot("SH1")]))
        assert needs[0]["walls"] == [{"wall": "left", "shots": ["SH1"], "covered": covered}]


@pytest.mark.asyncio
async def test_shots_whose_wall_is_not_known_are_listed_apart(specs):
    """Across an opening, no spec, or a spec that cannot be read: the word match stands for these shots."""
    across = {**spec(), "visibleCast": [{"name": "Mira", "zone": "desk corner"}, {"name": "Eunho", "zone": "hallway"}]}
    specs.update(SH1=across, SH2=None, SH4=spec())  # SH3 raises
    needs = await places.walls_needed(Runs(), "p", direction([shot("SH1"), shot("SH2"), shot("SH3"), shot("SH4")]))
    assert needs[0]["unknown"] == ["SH1", "SH2", "SH3"]
    assert needs[0]["walls"] == [{"wall": "left", "shots": ["SH4"], "covered": True}]


@pytest.mark.asyncio
async def test_a_place_with_no_record_says_so_and_knows_no_wall(specs):
    specs.update(SH1=spec(), SH2=spec(toward="door"))
    needs = await places.walls_needed(Runs(record=None), "p", direction([shot("SH1"), shot("SH2")]))
    assert needs == [{"assetId": "BG:L1", "backgroundId": "b1", "name": "Narin's room", "hasRecord": False,
                      "walls": [], "unknown": ["SH1", "SH2"]}]


@pytest.mark.asyncio
async def test_only_each_shots_own_backgrounds_are_read_once_each(specs):
    """Like keyframes: a shot's own backgrounds only; props, people and shots with no background are skipped."""
    specs.update(SH1=spec(), SH2=spec(), SH3=spec(), SH4=spec())
    sources = {"BG:L1": BG, "BG:L2": {**BG, "name": ""}, "BG:NODOC": {"sheetType": "background"},
               "PROP:BAG": {"sheetType": "prop", "docId": "bag"}}
    runs = Runs(name="")
    needs = await places.walls_needed(runs, "p", direction(
        [shot("SH1", "BG:L1"), shot("SH2", "BG:L1", "BG:L2"), shot("SH3", "PROP:BAG", "BG:NODOC"),
         shot("SH4", "BG:GONE"), "not a shot", {"asset_ids": ["BG:L1"]}, {"shot_id": "SH5"}],
        sources))
    assert [(n["assetId"], n["name"], n["walls"][0]["shots"]) for n in needs] == [
        ("BG:L1", "Narin's room", ["SH1", "SH2"]),
        ("BG:L2", "BG:L2", ["SH2"]),  # no name anywhere: the asset id
    ]
    assert runs.reads == [("record", "b1"), ("background", "b1")]  # two assets share b1: one read


@pytest.mark.asyncio
async def test_the_name_falls_back_to_the_background_document():
    needs = await places.walls_needed(
        Runs(record=None, name="나린의 자취방"), "p", direction([shot("SH1", "BG:L1")], {"BG:L1": {**BG, "name": ""}}))
    assert needs[0]["name"] == "나린의 자취방"


@pytest.mark.asyncio
async def test_the_wall_comes_from_the_real_shot_spec():
    """No stub: SH1's Mira stands in the alley, which this record puts on the right wall."""
    record = {**RECORD, "zones": {"alley": "right"}}
    plate = {"angle": "view:alley", "rc3View": True, "imageRef": "https://cdn/alley.png", "faces": "right"}
    graph_doc = {**doc(), **direction([shot("SH1", "BG:L1")])}
    assert rc3_shot_spec.build(graph_doc, "SH1", set())["place"]["zone"] == "alley"
    needs = await places.walls_needed(Runs(record=record, angles=[ANGLES[0], plate]), "p", graph_doc)
    assert needs[0]["walls"] == [{"wall": "right", "shots": ["SH1"], "covered": True}]
    needs = await places.walls_needed(Runs(record=record), "p", graph_doc)
    assert needs[0]["walls"] == [{"wall": "right", "shots": ["SH1"], "covered": False}]


# --- the route --------------------------------------------------------------------------------------

@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(route.get_settings(), "rc3_place_sets_enabled", True)


@pytest.mark.asyncio
async def test_the_route_returns_the_walls_of_the_direction(monkeypatch, on, specs):
    specs.update(SH1=spec(zone="at the window"))
    runs = Runs(direction=direction([shot("SH1")]))
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: runs)
    reply = await route.get_rc3_place_needs("p", "r", "d", USER)
    assert reply == {"backgrounds": await places.walls_needed(runs, "p", runs.direction)}
    assert reply["backgrounds"][0]["walls"] == [{"wall": "right", "shots": ["SH1"], "covered": False}]


@pytest.mark.asyncio
async def test_the_route_refuses_a_missing_direction_and_is_off_without_place_sets(monkeypatch, on):
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: Runs(direction=None))
    with pytest.raises(HTTPException) as missing:
        await route.get_rc3_place_needs("p", "r", "d", USER)
    assert missing.value.status_code == 404 and missing.value.detail["code"] == "not_found"
    monkeypatch.setattr(route.get_settings(), "rc3_place_sets_enabled", False)
    with pytest.raises(HTTPException) as off:
        await route.get_rc3_place_needs("p", "r", "d", USER)
    assert off.value.status_code == 404 and off.value.detail["code"] == "place_sets_disabled"
