"""W8, intent rc3-relationships-and-personas-are-not-data: relationships and identity states."""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_world as route
from app.core import rc3_ledger, rc3_state_refs
from app.core import rc3_scene_graph as sg
from app.core import story_identity as si
from app.core import story_relations as sr
from app.core import story_state as ss
from app.prompts import rc3_staging as staging_prompt
from app.workers.handlers import rc3_direction_generation as direction_handler
from app.workers.handlers import rc3_lipsync
from tests.test_rc3_staging import ASSETS, SCRIPT, staging_reply

# Phase 0 P0-4f: these tests reach past the story-world and Voice Bible routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_world_access_allowed")

USER = SimpleNamespace(uid="u1", name="PD Kim", email=None)
MOTHER = {"relationshipId": sr.relationship_id("수진", "나린", "parent"), "fromName": "수진", "fromKey": "수진",
          "toName": "나린", "toKey": "나린", "type": "parent", "label": "엄마", "dynamics": "protective",
          "status": "approved"}
KEYS = {"나린": ["P1"], "수진": ["P2"]}
FOX = {"stateId": si.identity_id("나린", "possessed by the fox spirit"), "ownerName": "나린", "ownerKey": "나린",
       "kind": "possession", "label": "possessed by the fox spirit", "look": "eyes amber, posture loose",
       "voiceId": "v-fox", "status": "approved"}


def ev(verb, detail, actor="P1", refs=("P0201",)):
    return {"verb": verb, "actor": actor, "target": None, "to": None, "outfit": None, "detail": detail,
            "source_refs": list(refs)}


# --- relationships (audit §6.3) ----------------------------------------------------------------------


def test_mother_and_child_reach_staging_with_their_current_status():
    scene = {"scene_id": "SC1", "beats": [{"actor_refs": ["P1", "P2"]}]}
    payload = sr.scene_relationships(scene, [MOTHER], KEYS, [])
    assert payload["note"] == sr.NOTE
    assert payload["relationships"] == [{"relationship_id": MOTHER["relationshipId"], "from": "P2", "to": "P1",
                                         "type": "parent", "inverse": "child", "label": "엄마",
                                         "dynamics": "protective", "status": ""}]
    estranged = {"entryId": "e5", "projectId": "ep5", "entityId": MOTHER["relationshipId"], "attribute": "relationship",
                 "value": "estranged", "validFrom": {"sceneId": "S02"}, "status": "approved"}
    world = ss.resolve([estranged], {"ep5": 5}, "ep6")
    assert sr.scene_relationships(scene, [MOTHER], KEYS, world)["relationships"][0]["status"] == "estranged"
    reconciled = ss.resolve([{**estranged, "validUntil": {"projectId": "ep8", "sceneId": "S10"}}],
                            {"ep5": 5, "ep8": 8}, "ep9")
    assert sr.scene_relationships(scene, [MOTHER], KEYS, reconciled)["relationships"][0]["status"] == ""
    assert sr.scene_relationships({"beats": [{"actor_refs": ["P1"]}]}, [MOTHER], KEYS, []) is None
    assert sr.scene_relationships(scene, [{**MOTHER, "status": "draft"}], KEYS, []) is None


def test_character_bible_relationships_are_suggested_with_their_direction():
    masters = [{"name": "나린", "relationships": [
        {"targetName": "수진", "relationshipType": "어머니", "description": "보호적"},
        {"targetName": "민호", "relationshipType": "아들"},
        {"targetName": "유라", "relationshipType": "언니"},
        {"targetName": "태섭", "relationshipType": "라이벌"},
        {"targetName": "은인", "relationshipType": "생명의 은인"},
        {"targetName": "", "relationshipType": "친구"},
    ]}]
    out = [(c["fromName"], c["toName"], c["type"], c["label"]) for c in sr.candidates(masters)]
    assert out == [
        ("수진", "나린", "parent", "어머니"),  # the target is the mother
        ("나린", "민호", "parent", "아들"),  # the master is the parent
        ("나린", "유라", "sibling", "언니"),
        ("나린", "태섭", "enemy", "라이벌"),
        ("나린", "은인", "other", "생명의 은인"),
    ]


def _address(text, speaker="P1", addressee="P2"):
    graph = staging_reply("SC1", ("SH1",))
    graph["scene"]["shots"][0]["performances"] = [{"entity_id": speaker, "line": {"addressee": addressee}}]
    direction = {"shots": [{"shot_id": "SH1", "scene_id": "SC1", "primary_beat_ids": ["B1"]}]}
    script = {"scenes": [{"scene_id": "SC1", "beats": [
        {"beat_id": "B1", "kind": "dialogue", "actor_refs": [speaker], "text": text}]}]}
    return sr.address_checks(direction, {"SC1": {"graph": graph, "violations": [], "error": None}}, script,
                             [MOTHER], KEYS)


def test_a_wrong_kinship_address_is_flagged_only_as_a_vocative():
    found = _address("언니, 왜 그래?")
    assert [(f["code"], f["shotId"]) for f in found] == [("WRONG_ADDRESS", "SH1")]
    assert "P1 calls P2 '언니', but P1 is the child" in found[0]["message"]
    assert _address("엄마, 왜 그래?") == []
    assert _address("언니가 그랬어.") == []  # not an address
    assert _address("엄마가 해줄게.", speaker="P2", addressee="P1") == []  # a parent speaking of herself
    assert [f["code"] for f in _address("엄마!", speaker="P2", addressee="P1")] == ["WRONG_ADDRESS"]
    assert [f["code"] for f in _address("Sister, wait!")] == ["WRONG_ADDRESS"]


# --- identity states ------------------------------------------------------------------------------------


def test_identity_verbs_need_an_id_and_a_source_and_propose_lasting_facts():
    _, violations = sg.walk(staging_reply("SC1", ("SH1",), events={"SH1": [ev("switch_identity", None, refs=())]}))
    assert [v["code"] for v in sg.errors(violations)] == ["WORLD_CHANGE_WITHOUT_SOURCE", "IDENTITY_WITHOUT_ID"]
    graph = staging_reply("SC1", ("SH1", "SH2"), events={"SH1": [ev("switch_identity", FOX["stateId"])],
                                                        "SH2": [ev("transform", "none")]})
    assert f"Mira becomes {FOX['stateId']}." in sg.compile_staging(graph, "SH1", {})
    direction = {"shots": [{"shot_id": s, "scene_id": "SC1"} for s in ("SH1", "SH2")]}
    graphs = {"SC1": {"graph": graph, "violations": [], "error": None}}
    out = rc3_ledger.proposals_from_graphs(direction, graphs, {"runId": "r"}, world=True)
    assert [(p["attribute"], p["key"], p["value"], p["detail"]) for p in out] == [
        ("identity_state", "identity", FOX["stateId"], ""), ("identity_state", "identity", "none", "")]


def test_an_emotion_is_never_an_identity_state():
    graph = staging_reply("SC1", ("SH1",))
    graph["scene"]["shots"][0]["performances"] = [{"entity_id": "P1", "nuance": "fear.panic", "start_nuance": "fear.panic",
                                                   "end_nuance": "anger.open", "intent": "become someone else"}]
    direction = {"shots": [{"shot_id": "SH1", "scene_id": "SC1"}]}
    assert rc3_ledger.proposals_from_graphs(direction, {"SC1": {"graph": graph, "violations": [], "error": None}},
                                            {"runId": "r"}, world=True) == []


def test_a_possessed_body_keeps_its_sheet_with_the_state_s_look_and_voice():
    graph = staging_reply("SC1", ("SH1", "SH2", "SH3"), events={"SH1": [ev("switch_identity", FOX["stateId"])],
                                                                "SH2": [ev("switch_identity", "none")]})
    direction = {"shots": [{"shot_id": s, "scene_id": "SC1", "asset_ids": ["CHAR:P1"]} for s in ("SH1", "SH2", "SH3")]}
    graphs = {"SC1": {"graph": graph, "violations": [], "error": None}}
    assets = [{"asset_id": "CHAR:P1", "kind": "character", "entity_ref": "P1", "description": "hero"}]
    states = rc3_state_refs.shot_states(direction, graphs, [], {}, assets, labels=si.labels([FOX]))
    assert states == {"SH2": [{"assetId": "CHAR:P1", "stateKey": states["SH2"][0]["stateKey"],
                               "stateText": "possessed by the fox spirit (eyes amber, posture loose)", "destroyed": False}]}
    facts = rc3_state_refs.asset_facts(direction, graphs, [], {}, assets)
    by_shot = si.by_shot(facts, [FOX])
    assert by_shot == {"SH2": {"P1": {"stateId": FOX["stateId"], "label": FOX["label"], "voiceId": "v-fox"}}}
    doc = {"identityStates": by_shot}
    assert si.persona_voice(doc, "SH2", "P1") == "v-fox" and si.persona_voice(doc, "SH3", "P1") is None
    owners = {"P1": [FOX]}
    world = [{"entityId": "P1", "name": "Narin", "facts": [{"attribute": "identity_state", "value": FOX["stateId"]}]}]
    payload = si.scene_identities({"beats": [{"actor_refs": ["P1"]}]}, owners, world)
    assert payload["identity_states"][0]["active"] is True and payload["note"] == si.NOTE


def test_the_identity_verbs_are_offered_with_the_world_schema_and_the_gate():
    verbs = lambda schema: schema["properties"]["scene"]["properties"]["shots"]["items"]["properties"]["events"][  # noqa: E731
        "items"]["properties"]["verb"]["enum"]
    _, on, _ = staging_prompt.staging_bundle(False, False, world=True, identities=True)
    _, off, _ = staging_prompt.staging_bundle(False, False, world=True)
    assert set(si.IDENTITY_VERBS) <= set(verbs(on)) and not set(si.IDENTITY_VERBS) & set(verbs(off))


@pytest.mark.asyncio
async def test_a_laid_line_speaks_with_the_persona_s_voice(monkeypatch):
    seen = {}

    async def gender(project_id, speaker):
        return None

    async def choose(project_id, speaker, gender, voice_id):
        return voice_id, None

    async def plan(project_id, text, voice_id, profile):
        return voice_id, None, None, None

    async def v3_line(project_id, text, voice_id, tag, api_key, on_tts, **kwargs):
        seen["voice"] = voice_id
        return SimpleNamespace(audio=b"", words=[])

    monkeypatch.setattr(rc3_lipsync, "speaker_gender", gender)
    monkeypatch.setattr(rc3_lipsync, "listed_voice", lambda project_id, speaker: asyncio.sleep(0, "v-body"))
    monkeypatch.setattr(rc3_lipsync, "choose_voice", choose)
    monkeypatch.setattr(rc3_lipsync, "voice_plan", plan)
    monkeypatch.setattr(rc3_lipsync, "line_delivery", lambda *a, **k: None)
    monkeypatch.setattr(rc3_lipsync, "v3_line", v3_line)
    doc = {"identityStates": {"SH2": {"P1": {"stateId": FOX["stateId"], "voiceId": "v-fox"}}}}
    line = {"speaker": "P1", "text": "흐흐.", "shotId": "SH2"}
    settings = rc3_lipsync.get_settings()
    monkeypatch.setattr(settings, "rc3_relationships_enabled", True)
    await rc3_lipsync.voice_layer("p", line, doc, {"shot_ids": ["SH2"]})
    assert seen["voice"] == "v-fox"
    monkeypatch.setattr(settings, "rc3_relationships_enabled", False)
    await rc3_lipsync.voice_layer("p", line, doc, {"shot_ids": ["SH2"]})
    assert seen["voice"] == "v-body"


# --- the routes ---------------------------------------------------------------------------------------------


class ProfileRuns:
    def __init__(self):
        self.store = {}

    async def list_profiles(self, project_id, name, id_field):
        return [v for (n, _), v in self.store.items() if n == name]

    async def get_profile(self, project_id, name, profile_id, id_field):
        return self.store.get((name, profile_id))

    async def set_profile(self, project_id, name, profile_id, fields):
        key = (name, profile_id)
        self.store[key] = {**self.store.get(key, {}), **fields,
                           ("relationshipId" if name == "relationships" else "stateId"): profile_id}

    async def get_project(self, project_id):
        return {"seriesId": "S"}


@pytest.fixture
def profiles(monkeypatch):
    runs = ProfileRuns()
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: runs)
    settings = route.get_settings()
    monkeypatch.setattr(settings, "rc3_relationships_enabled", True)
    monkeypatch.setattr(settings, "rc3_world_state_enabled", True)
    return runs


@pytest.mark.asyncio
async def test_the_pd_writes_and_approves_relationships(profiles, monkeypatch):
    saved = await route.relationships(route.RelationshipRequest(project_id="p", action="save", profile={
        "fromName": "수진", "toName": "나린", "type": "parent", "label": "엄마", "sourceRefs": ["P0002"]}), USER)
    assert saved["relationshipId"] == MOTHER["relationshipId"] and saved["inverse"] == "child"
    assert (saved["status"], saved["evidenceStatus"]) == ("draft", "source")
    await route.relationships(route.RelationshipRequest(project_id="p", action="approve",
                                                        relationship_id=saved["relationshipId"]), USER)
    listed = await route.relationships(route.RelationshipRequest(project_id="p", action="list"), USER)
    assert listed["relationships"][0]["status"] == "approved"
    for profile, reason in (({"fromName": "a", "toName": "b", "type": "cousin"}, "unknown_type"),
                            ({"fromName": "나린", "toName": "나 린", "type": "friend"}, "missing_fields")):
        with pytest.raises(HTTPException) as refused:
            await route.relationships(route.RelationshipRequest(project_id="p", action="save", profile=profile), USER)
        assert refused.value.detail["code"] == reason

    async def masters(series_id):
        return [{"name": "나린", "relationships": [{"targetName": "수진", "relationshipType": "어머니"}]}]

    monkeypatch.setattr("app.workers.handlers.rc3_voices.load_masters", masters)
    suggested = await route.relationships(route.RelationshipRequest(project_id="p", action="candidates"), USER)
    assert suggested["candidates"][0]["fromName"] == "수진"


@pytest.mark.asyncio
async def test_the_pd_writes_and_approves_identity_states(profiles, monkeypatch):
    saved = await route.identity_states(route.IdentityStateRequest(project_id="p", action="save", profile={
        "ownerName": "나린", "kind": "possession", "label": "possessed by the fox spirit", "voiceId": "v-fox"}), USER)
    assert saved["stateId"] == FOX["stateId"] and saved["look"] == "" and saved["voiceId"] == "v-fox"
    with pytest.raises(HTTPException) as no_look:
        await route.identity_states(route.IdentityStateRequest(project_id="p", action="approve",
                                                               state_id=saved["stateId"]), USER)
    assert no_look.value.detail["code"] == "needs_look"
    await route.identity_states(route.IdentityStateRequest(project_id="p", action="save", state_id=saved["stateId"],
                                                           profile={"ownerName": "나린", "kind": "possession",
                                                                    "label": "possessed by the fox spirit",
                                                                    "look": "eyes amber"}), USER)
    out = await route.identity_states(route.IdentityStateRequest(project_id="p", action="approve",
                                                                 state_id=saved["stateId"]), USER)
    assert out["status"] == "approved"
    with pytest.raises(HTTPException) as bad_kind:
        await route.identity_states(route.IdentityStateRequest(project_id="p", action="save", profile={
            "ownerName": "나린", "kind": "mood", "label": "angry"}), USER)
    assert bad_kind.value.detail["code"] == "unknown_kind"  # an emotion is not an identity
    monkeypatch.setattr(route.get_settings(), "rc3_relationships_enabled", False)
    with pytest.raises(HTTPException) as off:
        await route.identity_states(route.IdentityStateRequest(project_id="p", action="list"), USER)
    assert off.value.status_code == 403


# --- the direction handler ------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_direction_gives_staging_relationships_and_identities_and_stores_both(monkeypatch):
    class Runs:
        async def list_profiles(self, project_id, name, id_field):
            return [MOTHER] if name == "relationships" else [FOX]

    class IdConverter:
        async def get_data(self, project_id):
            return {"glossary": [{"type": "CHARACTER", "name": "나린", "variants": [{"id": "P1"}]},
                                 {"type": "CHARACTER", "name": "수진", "variants": [{"id": "P2"}]}]}

    settings = direction_handler.settings
    monkeypatch.setattr(direction_handler, "get_rc3_run_service", lambda: Runs())
    monkeypatch.setattr("app.services.firestore.get_id_converter_service", lambda: IdConverter())
    for name, value in (("rc3_relationships_enabled", False), ("rc3_world_state_enabled", True),
                        ("rc3_story_timeline_enabled", False), ("rc3_state_refs_enabled", True),
                        ("rc3_world_checks_enabled", False), ("rc3_abilities_enabled", False)):
        monkeypatch.setattr(settings, name, value)
    assert await direction_handler._relation_inputs("p") is None
    monkeypatch.setattr(settings, "rc3_relationships_enabled", True)
    relations = await direction_handler._relation_inputs("p")
    assert relations["keys"] == KEYS and relations["owners"] == {"P1": [FOX]}

    graph = staging_reply("SC1", ("SH1", "SH2"), events={"SH1": [ev("switch_identity", FOX["stateId"])]})
    seen, bundles = {}, []

    async def stage_scenes(**kwargs):
        seen["extras"] = kwargs["extras_for"]({"beats": [{"actor_refs": ["P1", "P2"]}]}, [])
        return {"SC1": {"graph": graph, "violations": [], "error": None}}

    async def update(fields):
        return None

    real = direction_handler.staging_bundle
    monkeypatch.setattr(direction_handler, "staging_bundle", lambda *a: bundles.append(a) or real(*a))
    monkeypatch.setattr(direction_handler.rc3_staging, "stage_scenes", stage_scenes)
    recorder = SimpleNamespace(s3_prefix="rc3/p/r", update=update, job=None, calls=[])
    direction = {"shots": [{"shot_id": s, "scene_id": "SC1", "asset_ids": ["CHAR:P1"]} for s in ("SH1", "SH2")]}
    assets = ASSETS + [{"asset_id": "CHAR:P1", "kind": "character", "entity_ref": "P1", "description": "hero"}]
    out = await direction_handler._stage(recorder, run={"script": SCRIPT}, direction=direction, assets=assets,
                                         provider_id="gemini", model="m", api_key="k", world_state=[], relations=relations)
    assert bundles[-1][7] is True
    assert seen["extras"]["relationships"]["relationships"][0]["type"] == "parent"
    assert seen["extras"]["identity_states"]["identity_states"][0]["state_id"] == FOX["stateId"]
    assert out["identityStates"]["SH2"]["P1"]["voiceId"] == "v-fox"
    assert out["shotStates"]["SH2"][0]["stateText"] == "possessed by the fox spirit (eyes amber, posture loose)"
    assert out["relationshipChecks"] == []
