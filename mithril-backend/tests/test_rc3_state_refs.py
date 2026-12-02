"""W4, intent rc3-lasting-state-never-reaches-the-picture: lasting state in keyframes and clips."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_world as route
from app.core import rc3_native_audio as native_core
from app.core import rc3_state_refs as sr
from app.prompts.rc3_shot_rules import ONE_CONTINUOUS_SHOT
from app.workers.handlers import rc3_clip_generation as clip_handler
from app.workers.handlers import rc3_direction_generation as direction_handler
from app.workers.handlers import rc3_frame_generation as frame_handler
from app.workers.handlers.rc3_calls import state_sources
from tests import test_rc3_clip_handler as clip_tests
from tests import test_rc3_frame_handler as frame_tests
from tests.test_rc3_staging import ASSETS, DIRECTION, SCRIPT, staging_reply

# Phase 0 P0-4f: these tests reach past the story-world and Voice Bible routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_world_access_allowed")

USER = SimpleNamespace(uid="u1", name="PD Kim", email=None)

# Every clip ends with the one-framing line and native audio's sound line (both always on since
# intent/1080-rc3-switches-are-too-many-to-set).
CLIP_TAIL = f"\n{ONE_CONTINUOUS_SHOT}; {native_core.SOUND_SUFFIX_NO_LINE}"


def ev(verb, actor="P1", target=None, detail=None):
    return {"verb": verb, "actor": actor, "target": target, "to": None, "outfit": None, "detail": detail,
            "source_refs": ["P0001"]}


SHOTS = [
    {"shot_id": "SH1", "scene_id": "SC1", "asset_ids": ["CHAR:P1", "BG:L1", "ITEM:I_SWORD"]},
    {"shot_id": "SH2", "scene_id": "SC1", "asset_ids": ["CHAR:P1", "BG:L1", "ITEM:I_SWORD"]},
    {"shot_id": "SH3", "scene_id": "SC2", "asset_ids": ["CHAR:P1", "BG:L1", "ITEM:I_SWORD"]},
]
STATE_ASSETS = [
    {"asset_id": "CHAR:P1", "kind": "character", "entity_ref": "P1", "description": "hero"},
    {"asset_id": "BG:L1", "kind": "background", "entity_ref": "L1", "description": "alley"},
    {"asset_id": "ITEM:I_SWORD", "kind": "prop", "entity_ref": "I_SWORD", "description": "A short sword."},
]
WORLD = [
    {"entityId": "C_OLD_P1", "currentIds": ["P1"], "name": "Mira",
     "facts": [{"attribute": "condition", "key": "vision", "value": "blind", "detail": "eyes clouded"}]},
    {"entityId": "L1", "name": "alley", "facts": [{"attribute": "place_condition", "key": "whole", "value": "flooded"}]},
    {"entityId": "prop:short sword", "name": "a short sword",
     "facts": [{"attribute": "item_condition", "key": "whole", "value": "damaged"}]},
]


def graphs():
    sc1 = staging_reply("SC1", ("SH1", "SH2"), events={"SH1": [ev("change_hair", detail="short silver bob"), ev("burn")],
                                                        "SH2": [ev("destroy", target="sword")]})
    sc1["scene"]["entry"]["place_condition"] = ""
    sc1["scene"]["entry"]["characters"][0]["holding"] = ["sword"]
    sc1["scene"]["entry"]["props"] = [{"prop_id": "sword", "description": "a short sword", "holder": "P1",
                                       "zone": None, "condition": ""}]
    sc2 = staging_reply("SC2", ("SH3",))
    return {"SC1": {"graph": sc1, "violations": [], "error": None},
            "SC2": {"graph": sc2, "violations": [], "error": None}}


def texts(states):
    return {s["assetId"]: (s["stateText"], s["destroyed"]) for s in states}


# --- shot states -------------------------------------------------------------------------------------


def test_each_shot_gets_the_lasting_state_true_at_its_start():
    out = sr.shot_states({"shots": SHOTS}, graphs(), WORLD, {"SC1": "L1", "SC2": "L1"}, STATE_ASSETS)
    assert texts(out["SH1"]) == {
        "CHAR:P1": ("blind (eyes clouded)", False),
        "BG:L1": ("flooded", False),
        "ITEM:I_SWORD": ("damaged", False),
    }
    # changes in SH1 hold from SH2 on; a fire is the scene's own
    assert texts(out["SH2"]) == {
        "CHAR:P1": ("hair: short silver bob; blind (eyes clouded)", False),
        "BG:L1": ("burning", False),
        "ITEM:I_SWORD": ("damaged", False),
    }
    assert texts(out["SH3"]) == {
        "CHAR:P1": ("hair: short silver bob; blind (eyes clouded)", False),
        "BG:L1": ("flooded", False),
        "ITEM:I_SWORD": ("destroyed", True),
    }
    key = {s["assetId"]: s["stateKey"] for s in out["SH2"]}["CHAR:P1"]
    assert key == {s["assetId"]: s["stateKey"] for s in out["SH3"]}["CHAR:P1"]
    assert key != {s["assetId"]: s["stateKey"] for s in out["SH1"]}["CHAR:P1"]
    # a dream scene changes nothing; no state, no entry
    dreamt = sr.shot_states({"shots": SHOTS}, graphs(), None, {"SC1": "L1"}, STATE_ASSETS, skip={"SC1"})
    assert dreamt == {}
    needed = sr.needed(out)
    assert [(n["assetId"], n["shots"]) for n in needed if n["assetId"] == "BG:L1"] == [
        ("BG:L1", ["SH1", "SH3"]), ("BG:L1", ["SH2"])]


def test_a_healed_or_repaired_state_ends_inside_the_episode():
    sc = staging_reply("SC1", ("SH1", "SH2"), events={"SH1": [ev("heal", target="P1"), ev("repair")]})
    sc["scene"]["entry"]["place_condition"] = "flooded"
    world = [{"entityId": "P1", "name": "Mira", "facts": [{"attribute": "condition", "key": "injury", "value": "injured"}]},
             WORLD[1]]
    out = sr.shot_states({"shots": SHOTS[:2]}, {"SC1": {"graph": sc, "violations": [], "error": None}}, world,
                         {"SC1": "L1"}, STATE_ASSETS)
    assert set(texts(out["SH1"])) == {"CHAR:P1", "BG:L1"} and "SH2" not in out


# --- sources and the text block ------------------------------------------------------------------------

SOURCES = {
    "CHAR:P1": {"sheetType": "prop", "name": "P1", "imageRef": "https://cdn/p1.png"},
    "BG:L1": {"sheetType": "background", "name": "Alley", "imageRef": "https://cdn/a.png"},
    "ITEM:I_SWORD": {"sheetType": "prop", "name": "I_SWORD", "imageRef": "https://cdn/sword.png"},
}
STATES = [
    {"assetId": "CHAR:P1", "stateKey": "k1", "stateText": "blind (eyes clouded)", "destroyed": False},
    {"assetId": "BG:L1", "stateKey": "k2", "stateText": "burned", "destroyed": False},
    {"assetId": "ITEM:I_SWORD", "stateKey": "k3", "stateText": "destroyed", "destroyed": True},
]


def test_only_an_approved_current_sheet_replaces_the_identity_sheet():
    sheets = [
        {"assetId": "CHAR:P1", "stateKey": "k1", "status": "approved", "baseImageRef": "https://cdn/p1.png",
         "imageRef": "https://cdn/p1-blind.png"},
        {"assetId": "BG:L1", "stateKey": "k2", "status": "approved", "baseImageRef": "https://cdn/old-alley.png",
         "imageRef": "https://cdn/burned.png"},  # stale: the plate changed since
    ]
    out = sr.sources_for_shot(SOURCES, STATES, sheets)
    assert out["CHAR:P1"]["imageRef"] == "https://cdn/p1-blind.png"
    assert out["CHAR:P1"]["name"] == "P1 (blind (eyes clouded))"
    assert out["BG:L1"] == SOURCES["BG:L1"]
    assert out["ITEM:I_SWORD"]["imageRef"] == ""  # destroyed: not sent
    draft = [{**sheets[0], "status": "draft"}]
    assert sr.sources_for_shot(SOURCES, STATES[:1], draft)["CHAR:P1"] == SOURCES["CHAR:P1"]
    assert SOURCES["CHAR:P1"]["imageRef"] == "https://cdn/p1.png"  # the direction's sources are not changed
    assert sr.lasting_block(STATES, SOURCES) == (
        "LASTING STATE (keep):\nP1: blind (eyes clouded).\nAlley: burned.\nI_SWORD is destroyed and does not appear."
    )
    assert sr.lasting_block([], SOURCES) is None
    assert "the place is now burned" in sr.edit_prompt("background", "burned")
    assert "Keep the same person" in sr.edit_prompt("character", "blind")


@pytest.mark.asyncio
async def test_state_sources_fail_open():
    class Runs:
        def __init__(self, raises=False):
            self.raises = raises

        async def list_state_sheets(self, project_id):
            if self.raises:
                raise RuntimeError("firestore down")
            return []

    doc = {"assetSources": SOURCES, "shotStates": {"SH1": STATES}}
    assert await state_sources(Runs(), "p", doc, "SH1", False) == (SOURCES, [])
    sources, states = await state_sources(Runs(raises=True), "p", doc, "SH1", True)
    assert states == STATES and sources["ITEM:I_SWORD"]["imageRef"] == ""
    assert await state_sources(Runs(), "p", doc, "SH9", True) == (SOURCES, [])


# --- handlers ----------------------------------------------------------------------------------------------


def _gates(settings, monkeypatch, refs=True, world=True):
    monkeypatch.setattr(settings, "rc3_state_refs_enabled", refs)
    monkeypatch.setattr(settings, "rc3_world_state_enabled", world)


@pytest.mark.asyncio
async def test_staging_stores_each_shot_s_states_only_with_both_gates(monkeypatch):
    staged = {"SC1": {"graph": staging_reply("SC1", ("SH1",)), "violations": [], "error": None}}

    async def stage_scenes(**kwargs):
        return staged

    async def update(fields):
        return None

    monkeypatch.setattr(direction_handler.rc3_staging, "stage_scenes", stage_scenes)
    monkeypatch.setattr(direction_handler.settings, "rc3_story_timeline_enabled", False)
    recorder = SimpleNamespace(s3_prefix="rc3/p/r", update=update, job=None, calls=[])
    world = [{"entityId": "P1", "name": "Mira", "facts": [{"attribute": "condition", "key": "vision", "value": "blind"}]}]
    kwargs = dict(run={"script": SCRIPT}, direction=DIRECTION, assets=ASSETS + [
        {"asset_id": "CHAR:P1", "kind": "character", "entity_ref": "P1", "description": "hero"}],
        provider_id="gemini", model="m", api_key="k", world_state=world)
    _gates(direction_handler.settings, monkeypatch)
    out = await direction_handler._stage(recorder, **kwargs)
    assert {s["stateText"] for s in out["shotStates"]["SH1"]} == {"blind"}
    _gates(direction_handler.settings, monkeypatch, world=False)
    assert "shotStates" not in await direction_handler._stage(recorder, **kwargs)
    _gates(direction_handler.settings, monkeypatch, refs=False)
    assert "shotStates" not in await direction_handler._stage(recorder, **kwargs)


SHEET = {"assetId": "CHAR:P1", "stateKey": "k1", "status": "approved", "baseImageRef": "https://cdn/p1.png",
         "imageRef": "https://cdn/p1-blind.png"}


@pytest.mark.asyncio
async def test_a_keyframe_uses_the_state_sheet_and_names_the_lasting_state(monkeypatch):
    env = frame_tests.env.__wrapped__(monkeypatch)
    env.runs.direction["shotStates"] = {"SH1": STATES[:2]}

    async def list_state_sheets(project_id):
        return [SHEET]

    env.runs.list_state_sheets = list_state_sheets
    _gates(frame_handler.settings, monkeypatch)
    await frame_handler.process_rc3_frame("frame-1")
    request, _ = env.provider.requests[0]
    assert request.reference_labels == ["P1 (blind (eyes clouded))", "Alley"]
    assert env.downloads[:2] == ["https://cdn/p1-blind.png", "https://cdn/a.png"]
    assert request.prompt.endswith("LASTING STATE (keep):\nP1: blind (eyes clouded).\nAlley: burned.")
    assert env.runs.frame["prompt"] == "Start.\n\nDraw it."  # the storyboard text is unchanged

    env = frame_tests.env.__wrapped__(monkeypatch)
    env.runs.direction["shotStates"] = {"SH1": STATES[:2]}
    _gates(frame_handler.settings, monkeypatch, refs=False)
    await frame_handler.process_rc3_frame("frame-1")
    request, _ = env.provider.requests[0]
    assert request.reference_labels == ["P1", "Alley"] and "LASTING STATE" not in request.prompt


@pytest.mark.asyncio
async def test_a_clip_uses_the_state_sheet_and_names_the_lasting_state(monkeypatch):
    env = clip_tests.env.__wrapped__(monkeypatch)
    env.runs.direction["shotStates"] = {"SH1": STATES[:1]}

    async def list_state_sheets(project_id):
        return [SHEET]

    env.runs.list_state_sheets = list_state_sheets
    _gates(clip_handler.settings, monkeypatch)
    await clip_handler.process_rc3_clip("clip-SH1")
    request, _ = clip_tests.FakeSeedance.instances[0].submits[0]
    assert request.reference_image_urls == ["https://cdn/p1-blind.png", "https://cdn/l1.png"]
    assert request.prompt.endswith("\n\nLASTING STATE (keep):\nP1: blind (eyes clouded)." + CLIP_TAIL)
    assert env.runs.clips["SH1"]["references"][0]["name"] == "P1 (blind (eyes clouded))"


# --- the route --------------------------------------------------------------------------------------------


class SheetRuns:
    def __init__(self):
        self.sheets = {}
        self.direction = {
            "assets": STATE_ASSETS,
            "assetSources": SOURCES,
            "shotStates": {"SH1": STATES, "SH2": STATES[:1]},
        }

    async def get_direction(self, *ids):
        return self.direction if ids[2] == "d1" else None

    async def list_state_sheets(self, project_id):
        return list(self.sheets.values())

    async def get_state_sheet(self, project_id, sheet_id):
        return self.sheets.get(sheet_id)

    async def set_state_sheet(self, project_id, sheet_id, fields):
        self.sheets[sheet_id] = {**self.sheets.get(sheet_id, {}), **fields, "sheetId": sheet_id}


class Provider:
    def __init__(self, error=None):
        self.requests, self.error = [], error

    def validate_request(self, request):
        return None

    async def generate_image(self, request, api_key):
        self.requests.append(request)
        if self.error:
            raise self.error
        return frame_tests._png(32, 18)


@pytest.fixture
def sheets(monkeypatch):
    runs = SheetRuns()
    provider = Provider()
    booked = []
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: runs)
    settings = route.get_settings()
    _gates(settings, monkeypatch)
    monkeypatch.setattr(settings, "gemini_api_key", "key")

    async def download(url):
        return frame_tests._png(160, 90)

    async def upload(data, key, content_type="image/png"):
        return f"https://cdn/{key}"

    async def book(user_id, project_id, cost):
        booked.append((user_id, project_id, cost))

    monkeypatch.setattr("app.providers.image.gemini_image_provider", provider)
    monkeypatch.setattr("app.services.s3.download_image", download)
    monkeypatch.setattr("app.services.s3.upload_image", upload)
    monkeypatch.setattr(route, "_book_state_sheet", book)
    return SimpleNamespace(runs=runs, provider=provider, booked=booked)


def sheet_request(**kwargs):
    return route.StateSheetRequest(project_id="p1", **kwargs)


@pytest.mark.asyncio
async def test_the_pd_sees_the_needed_states_draws_one_and_approves_it(sheets):
    listed = await route.state_sheets(sheet_request(action="list", run_id="r1", direction_id="d1"), USER)
    assert [(s["assetId"], s["shots"], s["kind"], s["sheet"]) for s in listed["states"]] == [
        ("CHAR:P1", ["SH1", "SH2"], "character", None),
        ("BG:L1", ["SH1"], "background", None),
        ("ITEM:I_SWORD", ["SH1"], "prop", None),
    ]
    assert listed["costUsd"] > 0
    drawn = await route.state_sheets(sheet_request(action="draw", run_id="r1", direction_id="d1", asset_id="CHAR:P1",
                                       state_key="k1"), USER)
    request = sheets.provider.requests[0]
    assert request.edit_image and request.aspect_ratio == "16:9" and "blind (eyes clouded)" in request.prompt
    assert (drawn["status"], drawn["baseImageRef"], drawn["drawnBy"]) == ("draft", "https://cdn/p1.png", "PD Kim")
    assert sheets.booked == [("u1", "p1", drawn["costUsd"])]
    await route.state_sheets(sheet_request(action="approve", sheet_id=drawn["sheetId"]), USER)
    listed = await route.state_sheets(sheet_request(action="list", run_id="r1", direction_id="d1"), USER)
    assert listed["states"][0]["sheet"] == {"status": "approved", "imageRef": drawn["imageRef"], "stale": False}
    sheets.runs.direction["assetSources"] = {**SOURCES, "CHAR:P1": {**SOURCES["CHAR:P1"], "imageRef": "https://cdn/new.png"}}
    listed = await route.state_sheets(sheet_request(action="list", run_id="r1", direction_id="d1"), USER)
    assert listed["states"][0]["sheet"]["stale"] is True


@pytest.mark.asyncio
async def test_draws_are_refused_for_unknown_or_destroyed_states_and_fail_without_booking(sheets, monkeypatch):
    for request, code, reason in (
        (sheet_request(action="fly"), 422, "unknown_action"),
        (sheet_request(action="list"), 422, "missing_fields"),
        (sheet_request(action="list", run_id="r1", direction_id="dX"), 404, "not_found"),
        (sheet_request(action="draw", run_id="r1", direction_id="d1", asset_id="CHAR:P1", state_key="nope"), 404, "unknown_state"),
        (sheet_request(action="draw", run_id="r1", direction_id="d1", asset_id="ITEM:I_SWORD", state_key="k3"), 409, "destroyed"),
        (sheet_request(action="approve", sheet_id="nope"), 404, "not_found"),
    ):
        with pytest.raises(HTTPException) as refused:
            await route.state_sheets(request, USER)
        assert (refused.value.status_code, refused.value.detail["code"]) == (code, reason)
    sheets.provider.error = RuntimeError("quota")
    with pytest.raises(HTTPException) as failed:
        await route.state_sheets(sheet_request(action="draw", run_id="r1", direction_id="d1", asset_id="BG:L1", state_key="k2"), USER)
    assert failed.value.status_code == 502 and sheets.booked == [] and sheets.runs.sheets == {}
    monkeypatch.setattr(route.get_settings(), "rc3_state_refs_enabled", False)
    with pytest.raises(HTTPException) as off:
        await route.state_sheets(sheet_request(action="list", run_id="r1", direction_id="d1"), USER)
    assert off.value.status_code == 403
