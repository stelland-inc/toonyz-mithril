"""W7, intent rc3-abilities-have-no-shape: ability profiles, verbs, effect references and checks."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_world as route
from app.core import rc3_ledger, rc3_visual_qa
from app.core import rc3_native_audio as native_core
from app.core import rc3_scene_graph as sg
from app.core import story_abilities as sa
from app.core import story_state as ss
from app.prompts import rc3_staging as staging_prompt
from app.prompts.rc3_shot_rules import ONE_CONTINUOUS_SHOT
from app.workers.handlers import rc3_clip_generation as clip_handler
from app.workers.handlers import rc3_direction_generation as direction_handler
from app.workers.handlers import rc3_frame_generation as frame_handler
from tests import test_rc3_clip_handler as clip_tests
from tests import test_rc3_frame_handler as frame_tests
from tests.test_rc3_staging import ASSETS, DIRECTION, SCRIPT, staging_reply

# Phase 0 P0-4f: these tests reach past the story-world and Voice Bible routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_world_access_allowed")

USER = SimpleNamespace(uid="u1", name="PD Kim", email=None)
FIRE = {"abilityId": sa.ability_id("나린", "fire manipulation"), "ownerName": "나린", "ownerKey": "나린",
        "name": "fire manipulation", "look": "orange-white flame with blue cores; palms glow first",
        "status": "approved", "initiallyAvailable": True, "effectImageRef": "https://cdn/fire.png",
        "effectLook": "orange-white flame with blue cores; palms glow first"}
FIRE_ID = FIRE["abilityId"]
GLOSSARY = [{"type": "CHARACTER", "name": "나린", "variants": [{"id": "P1"}]},
            {"type": "CHARACTER", "name": "은호", "variants": [{"id": "P2"}]}]
OWNERS = sa.owners(GLOSSARY, [FIRE, {**FIRE, "abilityId": "abl_draft", "status": "draft"}])

# Every clip ends with the one-framing line and native audio's sound line (both always on since
# intent/1080-rc3-switches-are-too-many-to-set).
CLIP_TAIL = f"\n{ONE_CONTINUOUS_SHOT}; {native_core.SOUND_SUFFIX_NO_LINE}"


def ev(verb, detail=FIRE_ID, actor="P1", refs=("P0001",)):
    return {"verb": verb, "actor": actor, "target": None, "to": None, "outfit": None, "detail": detail,
            "source_refs": list(refs)}


def episode(events_by_shot):
    shots = tuple(events_by_shot)
    graph = staging_reply("SC1", shots, events=events_by_shot)
    return ({"shots": [{"shot_id": s, "scene_id": "SC1"} for s in shots]},
            {"SC1": {"graph": graph, "violations": [], "error": None}})


def world(value, detail=""):
    return [{"entityId": "C_OLD", "currentIds": ["P1"], "name": "Narin",
             "facts": [{"attribute": "ability", "key": FIRE_ID, "value": value, "detail": detail}]}]


def codes(found):
    return [(f["code"], f["shotId"]) for f in found]


# --- audit §6.2 --------------------------------------------------------------------------------------


def test_fire_is_used_sealed_and_regained_as_the_ledger_says():
    direction, graphs = episode({"SH1": [ev("use_ability")]})
    assert OWNERS == {"P1": [FIRE]}  # the draft is not an ability yet
    assert sa.checks(direction, graphs, OWNERS, []) == []  # E2: available from the start
    assert codes(sa.checks(direction, graphs, OWNERS, world("unavailable"))) == [("ABILITY_UNAVAILABLE", "SH1")]  # E4
    assert sa.checks(direction, graphs, OWNERS, world("available", "level 3")) == []  # E6
    # inside one episode: sealed in SH1, refused in SH2, regained in SH3, fine in SH4
    direction, graphs = episode({"SH1": [ev("lose_ability")], "SH2": [ev("use_ability")],
                                 "SH3": [ev("gain_ability")], "SH4": [ev("use_ability")]})
    assert codes(sa.checks(direction, graphs, OWNERS, [])) == [("ABILITY_UNAVAILABLE", "SH2")]
    # an ability the character does not have
    direction, graphs = episode({"SH1": [ev("use_ability", detail="flight")]})
    assert codes(sa.checks(direction, graphs, OWNERS, [])) == [("ABILITY_UNKNOWN", "SH1")]
    # skipped scenes (W1: dreams) are not checked
    assert sa.checks(direction, graphs, OWNERS, [], skip={"SC1"}) == []


def test_losing_and_gaining_are_ledger_facts_keyed_by_the_ability():
    direction, graphs = episode({"SH1": [ev("lose_ability"), ev("lose_ability", detail="abl_other")],
                                 "SH2": [ev("gain_ability")]})
    out = rc3_ledger.proposals_from_graphs(direction, graphs, {"runId": "r"}, world=True)
    assert [(p["attribute"], p["key"], p["value"], p["detail"], p["permanence"]) for p in out] == [
        ("ability", FIRE_ID, "unavailable", "", "lasting"),
        ("ability", "abl_other", "unavailable", "", "lasting"),
        ("ability", FIRE_ID, "available", "", "lasting"),
    ]
    assert len({p["entryId"] for p in out}) == 3
    assert rc3_ledger.proposals_from_graphs(direction, graphs, {"runId": "r"}) == []  # without W3
    resolved = ss.resolve([{**p, "status": "approved", "projectId": "ep4"} for p in out], {"ep4": 4}, "ep5")
    assert {f["key"]: f["value"] for f in resolved[0]["facts"]} == {FIRE_ID: "available", "abl_other": "unavailable"}


# --- the payload, uses, the block and references ---------------------------------------------------------


def test_each_scene_lists_its_characters_abilities_and_the_shots_record_their_uses():
    scene = {"scene_id": "SC1", "beats": [{"actor_refs": ["P1", "P2"]}]}
    payload = sa.staging_abilities(scene, OWNERS, world("unavailable"))
    assert payload["note"] == sa.NOTE
    assert payload["abilities"] == [{"ability_id": FIRE_ID, "owner": "P1", "name": "fire manipulation",
                                     "look": FIRE["look"], "limits": "", "available": False}]
    assert sa.staging_abilities({"beats": [{"actor_refs": ["P2"]}]}, OWNERS, []) is None
    direction, graphs = episode({"SH1": [ev("use_ability"), ev("use_ability", detail="flight")]})
    uses = sa.uses(direction, graphs, [FIRE])
    assert uses == {"SH1": [
        {"abilityId": FIRE_ID, "name": "fire manipulation", "look": FIRE["look"], "actor": "P1", "known": True},
        {"abilityId": None, "name": "flight", "look": "", "actor": "P1", "known": False},
    ]}
    assert sa.block(uses["SH1"], [FIRE]) == (
        "ABILITY IN USE (keep the look):\nP1 uses fire manipulation: orange-white flame with blue cores; palms glow "
        "first.\nP1 uses flight."
    )
    assert sa.effect_references(uses["SH1"], [FIRE]) == [
        {"assetId": f"FX:{FIRE_ID}", "name": "fire manipulation effect", "role": "sheet", "imageRef": "https://cdn/fire.png"}]
    assert sa.effect_references(uses["SH1"], [{**FIRE, "look": "blue fire"}]) == []  # drawn from an older look
    assert sa.match("Fire Manipulation", [FIRE]) == FIRE and sa.match(FIRE_ID, [FIRE]) == FIRE


def test_ability_verbs_need_a_name_and_a_source_and_change_no_state():
    _, violations = sg.walk(staging_reply("SC1", ("SH1",), events={"SH1": [ev("use_ability", detail=None, refs=())]}))
    assert [v["code"] for v in sg.errors(violations)] == ["WORLD_CHANGE_WITHOUT_SOURCE", "ABILITY_WITHOUT_ID"]
    graph = staging_reply("SC1", ("SH1",), events={"SH1": [ev("use_ability")]})
    states, violations = sg.walk(graph)
    assert sg.errors(violations) == [] and states[0] == states[1]
    assert f"Mira uses {FIRE_ID}." in sg.compile_staging(graph, "SH1", {})


def test_the_verbs_are_offered_with_the_world_schema_only():
    verbs = lambda schema: schema["properties"]["scene"]["properties"]["shots"]["items"]["properties"]["events"][  # noqa: E731
        "items"]["properties"]["verb"]["enum"]
    _, with_world, _ = staging_prompt.staging_bundle(False, False, world=True, abilities=True)
    _, without_world, _ = staging_prompt.staging_bundle(False, False, abilities=True)
    assert set(sa.ABILITY_VERBS) <= set(verbs(with_world))
    assert not set(sa.ABILITY_VERBS) & set(verbs(without_world))


def test_the_vision_checks_ask_whether_the_ability_shows():
    graph = staging_reply("SC1", ("SH1",))
    doc = {"direction": {"shots": [{"shot_id": "SH1", "scene_id": "SC1"}]}, "directionDigest": "d",
           "sceneGraphDigest": "d", "sceneGraphs": {"SC1": {"graph": graph, "violations": [], "error": None}},
           "abilityUses": {"SH1": [{"abilityId": FIRE_ID, "name": "fire manipulation", "look": "orange flame",
                                    "actor": "P1", "known": True}]}}
    asked = [i["question"] for i in rc3_visual_qa.keyframe_checklist(doc, "SH1", abilities=True) if i["kind"] == "ability"]
    assert asked == ["Does Mira use fire manipulation, looking like: orange flame?"]
    clip = [i["question"] for i in rc3_visual_qa.clip_checklist(doc, "SH1", abilities=True) if i["kind"] == "ability"]
    assert clip == ["During the clip, does Mira use fire manipulation, looking like: orange flame?"]
    assert "ability" not in {i["kind"] for i in rc3_visual_qa.keyframe_checklist(doc, "SH1")}


# --- the route ------------------------------------------------------------------------------------------------


class AbilityRuns:
    def __init__(self):
        self.profiles = {}

    async def list_abilities(self, project_id):
        return list(self.profiles.values())

    async def get_ability(self, project_id, ability_id):
        return self.profiles.get(ability_id)

    async def set_ability(self, project_id, ability_id, fields):
        self.profiles[ability_id] = {**self.profiles.get(ability_id, {}), **fields, "abilityId": ability_id}

    async def get_project(self, project_id):
        return {"seriesId": "S"}


@pytest.fixture
def abilities(monkeypatch):
    runs = AbilityRuns()
    booked, requests = [], []
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: runs)
    settings = route.get_settings()
    monkeypatch.setattr(settings, "rc3_abilities_enabled", True)
    monkeypatch.setattr(settings, "rc3_world_state_enabled", True)
    monkeypatch.setattr(settings, "gemini_api_key", "key")

    class Provider:
        def validate_request(self, request):
            return None

        async def generate_image(self, request, api_key):
            requests.append(request)
            return frame_tests._png(32, 18)

    async def upload(data, key, content_type="image/png"):
        return f"https://cdn/{key}"

    async def book(user_id, project_id, cost):
        booked.append((user_id, project_id, cost))

    monkeypatch.setattr("app.providers.image.gemini_image_provider", Provider())
    monkeypatch.setattr("app.services.s3.upload_image", upload)
    monkeypatch.setattr(route, "_book_effect", book)
    return SimpleNamespace(runs=runs, booked=booked, requests=requests)


def ability_request(**kwargs):
    return route.AbilityRequest(project_id="p1", **kwargs)


@pytest.mark.asyncio
async def test_the_pd_writes_approves_and_draws_an_ability(abilities, monkeypatch):
    saved = await route.abilities(ability_request(action="save", profile={
        "ownerName": " 나린 ", "name": "fire manipulation", "look": "orange flame", "powerLevel": 2,
        "sourceRefs": ["P0012", " "], "initiallyAvailable": True}), USER)
    assert saved["abilityId"] == FIRE_ID and saved["status"] == "draft" and saved["ownerKey"] == "나린"
    assert (saved["powerLevel"], saved["sourceRefs"], saved["evidenceStatus"]) == (2, ["P0012"], "source")
    await route.abilities(ability_request(action="approve", ability_id=FIRE_ID), USER)
    again = await route.abilities(ability_request(action="save", ability_id=FIRE_ID, profile={
        "ownerName": "나린", "name": "fire manipulation", "look": "blue flame"}), USER)
    assert again["status"] == "approved" and again["evidenceStatus"] == "pd"  # an edit keeps the approval
    drawn = await route.abilities(ability_request(action="draw_effect", ability_id=FIRE_ID), USER)
    assert drawn["effectLook"] == "blue flame" and drawn["effectImageRef"].startswith("https://cdn/rc3/p1/abilities/")
    assert "blue flame" in abilities.requests[0].prompt and abilities.booked == [("u1", "p1", drawn["effectCostUsd"])]
    listed = await route.abilities(ability_request(action="list"), USER)
    assert listed["profiles"][0]["effectLook"] == "blue flame" and listed["costUsd"] > 0

    async def masters(series_id):
        return [{"name": "나린", "fixedAttributes": [
            {"category": "능력", "attributeName": "정령사 능력", "value": "불의 정령과 계약", "evidenceStatus": "원문"},
            {"category": "외형", "attributeName": "머리", "value": "검은 머리", "evidenceStatus": "원문"}]}]

    monkeypatch.setattr("app.workers.handlers.rc3_voices.load_masters", masters)
    suggested = await route.abilities(ability_request(action="candidates"), USER)
    assert [(c["ownerName"], c["name"]) for c in suggested["candidates"]] == [("나린", "정령사 능력")]


@pytest.mark.asyncio
async def test_abilities_are_checked_before_anything_is_written(abilities, monkeypatch):
    await route.abilities(ability_request(action="save", profile={"ownerName": "나린", "name": "flight"}), USER)
    flight = sa.ability_id("나린", "flight")
    for request, code, reason in (
        (ability_request(action="fly"), 422, "unknown_action"),
        (ability_request(action="save", profile={"name": "x"}), 422, "missing_fields"),
        (ability_request(action="approve", ability_id=flight), 422, "needs_look"),
        (ability_request(action="draw_effect", ability_id=flight), 422, "needs_look"),
        (ability_request(action="retire", ability_id="nope"), 404, "not_found"),
    ):
        with pytest.raises(HTTPException) as refused:
            await route.abilities(request, USER)
        assert (refused.value.status_code, refused.value.detail["code"]) == (code, reason)
    assert abilities.booked == []
    monkeypatch.setattr(route.get_settings(), "rc3_world_state_enabled", False)
    with pytest.raises(HTTPException) as off:
        await route.abilities(ability_request(action="list"), USER)
    assert off.value.status_code == 403


# --- the handlers -----------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_direction_reads_owners_and_stores_uses_and_checks(monkeypatch):
    class Runs:
        async def list_abilities(self, project_id):
            return [FIRE]

    class IdConverter:
        async def get_data(self, project_id):
            return {"glossary": GLOSSARY}

    settings = direction_handler.settings
    monkeypatch.setattr(direction_handler, "get_rc3_run_service", lambda: Runs())
    monkeypatch.setattr("app.services.firestore.get_id_converter_service", lambda: IdConverter())
    for name, value in (("rc3_abilities_enabled", False), ("rc3_world_state_enabled", True),
                        ("rc3_story_timeline_enabled", False), ("rc3_state_refs_enabled", False),
                        ("rc3_world_checks_enabled", False)):
        monkeypatch.setattr(settings, name, value)
    assert await direction_handler._ability_inputs("p") is None
    monkeypatch.setattr(settings, "rc3_abilities_enabled", True)
    inputs = await direction_handler._ability_inputs("p")
    assert inputs["owners"] == {"P1": [FIRE]}

    graph = staging_reply("SC1", ("SH1",), events={"SH1": [ev("use_ability")]})
    seen, bundles = {}, []

    async def stage_scenes(**kwargs):
        seen["abilities"] = kwargs["abilities_for"]({"beats": [{"actor_refs": ["P1"]}]}, world("unavailable"))
        return {"SC1": {"graph": graph, "violations": [], "error": None}}

    async def update(fields):
        return None

    real = direction_handler.staging_bundle
    monkeypatch.setattr(direction_handler, "staging_bundle", lambda *a: bundles.append(a) or real(*a))
    monkeypatch.setattr(direction_handler.rc3_staging, "stage_scenes", stage_scenes)
    recorder = SimpleNamespace(s3_prefix="rc3/p/r", update=update, job=None, calls=[])
    out = await direction_handler._stage(recorder, run={"script": SCRIPT}, direction=DIRECTION, assets=ASSETS,
                                         provider_id="gemini", model="m", api_key="k", world_state=world("unavailable"),
                                         abilities=inputs)
    assert bundles[-1][6] is True and seen["abilities"]["abilities"][0]["available"] is False
    assert out["abilityUses"]["SH1"][0]["abilityId"] == FIRE_ID
    assert [c["code"] for c in out["abilityChecks"]] == ["ABILITY_UNAVAILABLE"]


USES = {"SH1": [{"abilityId": FIRE_ID, "name": "fire manipulation", "look": FIRE["look"], "actor": "P1", "known": True}]}


@pytest.mark.asyncio
async def test_a_keyframe_sends_the_effect_and_names_the_look(monkeypatch):
    env = frame_tests.env.__wrapped__(monkeypatch)
    env.runs.direction["abilityUses"] = USES

    async def list_abilities(project_id):
        return [FIRE]

    env.runs.list_abilities = list_abilities
    monkeypatch.setattr(frame_handler.settings, "rc3_abilities_enabled", True)
    await frame_handler.process_rc3_frame("frame-1")
    request, _ = env.provider.requests[0]
    assert request.reference_labels[-1] == "fire manipulation effect" and "https://cdn/fire.png" in env.downloads
    assert request.prompt.endswith("ABILITY IN USE (keep the look):\nP1 uses fire manipulation: " + FIRE["look"] + ".")

    env = frame_tests.env.__wrapped__(monkeypatch)
    env.runs.direction["abilityUses"] = USES
    monkeypatch.setattr(frame_handler.settings, "rc3_abilities_enabled", False)
    await frame_handler.process_rc3_frame("frame-1")
    request, _ = env.provider.requests[0]
    assert request.reference_labels == ["P1", "Alley"] and "ABILITY" not in request.prompt


@pytest.mark.asyncio
async def test_a_clip_sends_the_effect_within_the_reference_limit(monkeypatch):
    env = clip_tests.env.__wrapped__(monkeypatch)
    env.runs.direction["abilityUses"] = USES

    async def list_abilities(project_id):
        return [FIRE]

    env.runs.list_abilities = list_abilities
    monkeypatch.setattr(clip_handler.settings, "rc3_abilities_enabled", True)
    await clip_handler.process_rc3_clip("clip-SH1")
    request, _ = clip_tests.FakeSeedance.instances[0].submits[0]
    assert request.reference_image_urls == ["https://cdn/p1.png", "https://cdn/l1.png", "https://cdn/fire.png"]
    assert request.prompt.endswith("ABILITY IN USE (keep the look):\nP1 uses fire manipulation: " + FIRE["look"] + "." + CLIP_TAIL)
