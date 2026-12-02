"""W3, intent rc3-lasting-facts-cannot-change-or-end: ledger v2, world verbs and the state resolver."""

import copy
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_world as route
from app.core import rc3_ledger, rc3_staging
from app.core import rc3_scene_graph as sg
from app.core import story_state as ss
from app.prompts import rc3_staging as staging_prompt
from app.workers.handlers import rc3_cut_generation as cut_handler
from app.workers.handlers import rc3_direction_generation as direction_handler
from app.workers.handlers import rc3_script_generation as script_handler
from tests.test_rc3_staging import ASSETS, DIRECTION, PARAGRAPHS, SCRIPT, staging_reply

# Phase 0 P0-4f: these tests reach past the story-world and Voice Bible routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_world_access_allowed")

USER = SimpleNamespace(uid="u1", name="PD Kim", email=None)


def fact(project, attribute, value, entity="A", key=None, scene="S01", shot="S01_SH010", status="approved", **extra):
    return {"entryId": f"{project}-{entity}-{attribute}-{value}", "projectId": project, "entityId": entity, "name": entity,
            "attribute": attribute, "key": key, "value": value, "validFrom": {"sceneId": scene, "shotId": shot},
            "status": status, **extra}


def facets(snapshots):
    return {(row["entityId"], f["attribute"], f["key"]): f["value"] for row in snapshots for f in row["facts"]}


# --- ledger v2 -------------------------------------------------------------------------------------


def test_v1_entries_read_as_v2_with_defaults():
    outfit = ss.normalize({"attribute": "outfit", "value": "school uniform"})
    assert (outfit["key"], outfit["permanence"], outfit["origin"], outfit["timeline"], outfit["validUntil"]) == (
        "outfit", "scene", "staging", "main", None)
    assert ss.normalize({"attribute": "possession", "value": "a bag"})["permanence"] == "lasting"
    injured = ss.normalize({"attribute": "condition", "value": "injured"})
    assert (injured["key"], injured["permanence"]) == ("injury", "lasting")
    assert ss.normalize({"attribute": "item_condition", "value": "destroyed"})["permanence"] == "permanent"
    assert ss.normalize({"attribute": "place_condition", "value": "burning"})["permanence"] == "scene"
    assert ss.normalize({"attribute": "place_condition", "value": "burned"})["permanence"] == "permanent"
    kept = ss.normalize({"attribute": "condition", "value": "blind", "key": "vision", "permanence": "permanent"})
    assert (kept["key"], kept["permanence"]) == ("vision", "permanent")
    assert ss.ranks_from_nearest(["ep3", "ep2", "ep3", None, "ep1"]) == {"ep3": 3, "ep2": 2, "ep1": 1}


# --- the resolver over the audit's §6 scenarios ------------------------------------------------------


def test_a_blinding_holds_for_episodes_and_ends_where_the_pd_says():
    blind = fact("ep1", "condition", "blind", key="vision", detail="eyes clouded", permanence="permanent", scene="S05")
    rank = {"ep1": 1, "ep2": 2, "ep3": 3}
    assert facets(ss.resolve([blind], rank, "ep2")) == {("A", "condition", "vision"): "blind"}
    assert facets(ss.resolve([blind], rank, "ep4")) == {("A", "condition", "vision"): "blind"}  # three episodes on
    ended = {**blind, "validUntil": {"projectId": "ep3", "sceneId": "S09"}}
    assert facets(ss.resolve([ended], rank, "ep3")) == {("A", "condition", "vision"): "blind"}  # ends during ep.3
    assert ss.resolve([ended], rank, "ep4") == []
    healed = fact("ep3", "condition", "healed", key="vision", scene="S09")
    assert ss.resolve([blind, healed], rank, "ep4") == []


def test_a_forest_that_burns_stays_burned_and_a_fire_does_not_carry():
    burning = fact("ep1", "place_condition", "burning", entity="L_FOREST", scene="S07")
    burned = fact("ep1", "place_condition", "burned", entity="L_FOREST", scene="S08", detail="charred trunks")
    rank = {"ep1": 1}
    assert facets(ss.resolve([burning], rank, "ep2")) == {}
    out = ss.resolve([burning, burned], rank, "ep2")
    assert facets(out) == {("L_FOREST", "place_condition", "whole"): "burned"}
    assert out[0]["facts"][0]["detail"] == "charred trunks" and out[0]["facts"][0]["permanence"] == "permanent"
    regrowing = fact("ep9", "place_condition", "regrowing", entity="L_FOREST", scene="S01", origin="pd")
    later = ss.resolve([{**burned, "validUntil": {"projectId": "ep9", "sceneId": "S01"}}, regrowing],
                       {"ep1": 1, "ep9": 9}, "ep10")
    assert facets(later) == {("L_FOREST", "place_condition", "whole"): "regrowing"}


def test_an_object_has_one_owner_and_what_is_not_approved_or_main_is_ignored():
    rank = {"ep1": 1, "ep2": 2}
    first = fact("ep1", "possession", "a short sword", entity="A")
    second = fact("ep2", "possession", "a short sword", entity="B")
    assert facets(ss.resolve([second, first], rank, "ep3")) == {("B", "possession", "owner"): "a short sword"}
    ignored = [
        fact("ep1", "condition", "injured", status="proposed"),
        fact("ep1", "condition", "injured", entity="B", status="retired"),
        fact("ep1", "condition", "injured", entity="C", timeline="dream"),
        fact("ep1", "condition", "fever", entity="D", permanence="temporary"),
        fact("ep1", "outfit", "a raincoat", entity="E"),
    ]
    assert ss.resolve(ignored, rank, "ep3") == []


def test_identity_folds_respelled_facts_and_the_scene_gets_its_own():
    old = fact("ep1", "condition", "injured", entity="C_YOORA", entityKey="C:유라", currentIds=["C_YURA"])
    healed = fact("ep2", "condition", "healed", entity="C_YURA_PRESENT", entityKey="C:유라", currentIds=["C_YURA"])
    assert ss.resolve([old, healed], {"ep1": 1, "ep2": 2}, "ep3") == []
    snapshots = ss.resolve([old, fact("ep1", "item_condition", "destroyed", entity="prop:a short sword"),
                            fact("ep1", "condition", "injured", entity="C_OTHER")], {"ep1": 1}, "ep2")
    assert [r["entityId"] for r in ss.for_scene(snapshots, {"C_YURA"})] == ["C_YOORA", "prop:a short sword"]
    flat = ss.active_facts(snapshots)
    assert {f["entityId"]: f.get("currentIds") for f in flat}["C_YOORA"] == ["C_YURA"]


# --- the scene graph's world verbs --------------------------------------------------------------------


def ev(verb, actor="P1", target=None, detail=None, source_refs=("P0001",), to=None):
    return {"verb": verb, "actor": actor, "target": target, "to": to, "outfit": None, "detail": detail,
            "source_refs": list(source_refs)}


def world_graph(events):
    graph = staging_reply("SC1", tuple(f"SH{i}" for i in range(1, len(events) + 1)),
                          events={f"SH{i}": [e] for i, e in enumerate(events, 1)})
    scene = graph["scene"]
    scene["geography"]["zones"].append({"zone_id": "shed", "description": "the wooden shed"})
    scene["entry"]["place_condition"] = ""
    scene["entry"]["characters"][0]["condition"] = "out of breath"
    scene["entry"]["characters"][0]["holding"] = ["sword"]
    scene["entry"]["props"] = [{"prop_id": "sword", "description": "a short sword", "holder": "P1", "zone": None,
                                "condition": ""},
                               {"prop_id": "lamp", "description": "an oil lamp", "holder": None, "zone": "alley",
                                "condition": ""}]
    return graph


def test_world_verbs_change_people_objects_and_the_place():
    graph = world_graph([
        ev("injure", target="P1", detail="left eye burned"),
        ev("heal", target="P1"),
        ev("change_hair", detail="short silver bob"),
        ev("damage", target="lamp", detail="cracked glass"),
        ev("destroy", target="sword"),
        ev("burn"),
        ev("extinguish"),
        ev("flood", target="shed"),
    ])
    states, violations = sg.walk(graph)
    assert sg.errors(violations) == []
    assert states[1]["characters"]["P1"]["condition"] == "out of breath, injured, left eye burned"
    assert states[2]["characters"]["P1"]["condition"] == "out of breath, left eye burned"
    assert states[3]["characters"]["P1"]["appearance"] == "short silver bob"
    assert states[4]["props"]["lamp"]["condition"] == "damaged: cracked glass"
    assert states[5]["props"]["sword"] == {"description": "a short sword", "holder": None, "zone": None,
                                           "condition": "destroyed"}
    assert "sword" not in states[5]["characters"]["P1"]["holding"]
    assert [s["place"]["condition"] for s in states[6:9]] == ["burning", "burned", "flooded: the wooden shed"]
    staging = sg.compile_staging(graph, "SH8", {})
    assert "The place is burned." in staging and "hair: short silver bob" in staging


def test_world_verbs_need_a_source_and_a_known_target_and_old_graphs_are_unchanged():
    _, violations = sg.walk(world_graph([ev("burn", source_refs=()), ev("damage", target="ghost")]))
    assert [v["code"] for v in sg.errors(violations)] == ["WORLD_CHANGE_WITHOUT_SOURCE", "UNKNOWN_ENTITY"]
    old = staging_reply()
    assert "place" not in sg.initial_state(old)
    assert "The place is" not in sg.compile_staging(old, "SH1", {})


# --- the staging prompt, schema and payload ----------------------------------------------------------


def test_the_world_block_rides_on_any_template_and_its_schema():
    for flags in ((False, False, False), (True, True, True), (True, False, False)):
        base, _, _ = staging_prompt.staging_bundle(*flags)
        template, schema, validator = staging_prompt.staging_bundle(*flags, world=True)
        assert template.id == f"{base.id}_world"
        assert template.render() == base.render() + "\n\n" + staging_prompt.RC3_WORLD_TEXT
    _, schema, validator = staging_prompt.staging_bundle(False, False, False, world=True)
    reply = world_graph([ev("burn")])
    assert validator(reply) == []
    without = copy.deepcopy(reply)
    del without["scene"]["shots"][0]["events"][0]["detail"]
    assert validator(without)
    _, _, plain = staging_prompt.staging_bundle(False, False, False)
    assert plain(reply)  # the world verbs and fields are not in the plain schema


@pytest.mark.asyncio
async def test_every_scene_gets_the_world_state_about_its_own_entities():
    world = [
        {"entityId": "P1", "name": "Mira", "facts": [{"attribute": "condition", "value": "blind"}]},
        {"entityId": "P9", "name": "Other", "facts": [{"attribute": "condition", "value": "injured"}]},
        {"entityId": "prop:a short sword", "name": "a short sword", "facts": [{"attribute": "item_condition",
                                                                               "value": "destroyed"}]},
        {"entityId": "L1", "name": "alley", "facts": [{"attribute": "place_condition", "value": "flooded"}]},
    ]
    payloads = []

    async def call_pass(payload, scene_id, attempt):
        payloads.append(payload)
        return staging_reply(scene_id, tuple(s["shot_id"] for s in payload["shots"]))

    await rc3_staging.stage_scenes(script=SCRIPT, direction=DIRECTION, assets=ASSETS, paragraphs=PARAGRAPHS,
                                   call_pass=call_pass, world_state=world)
    assert [[r["entityId"] for r in p["world_state"]] for p in payloads] == [
        ["P1", "prop:a short sword", "L1"], ["P1", "prop:a short sword", "L1"]]
    payloads.clear()
    await rc3_staging.stage_scenes(script=SCRIPT, direction=DIRECTION, assets=ASSETS, paragraphs=PARAGRAPHS,
                                   call_pass=call_pass)
    assert "world_state" not in payloads[0]


# --- proposals and checks -----------------------------------------------------------------------------

EPISODE = {"projectId": "ep1", "runId": "r1", "directionId": "d1"}


def test_world_proposals_carry_v2_fields_and_only_with_the_gate():
    graph = world_graph([ev("injure", target="P1", detail="left eye burned"), ev("heal", target="P1"),
                         ev("change_hair", detail="short silver bob"), ev("destroy", target="sword"), ev("burn"),
                         ev("extinguish")])
    direction = {"shots": [{"shot_id": f"SH{i}", "scene_id": "SC1"} for i in range(1, 7)]}
    graphs = {"SC1": {"graph": graph, "violations": [], "error": None}}
    out = rc3_ledger.proposals_from_graphs(direction, graphs, EPISODE, world=True, locations={"SC1": "L_ALLEY"})
    assert [(p["entityId"], p["attribute"], p["key"], p["value"], p["permanence"]) for p in out] == [
        ("P1", "condition", "injury", "injured", "lasting"),
        ("P1", "condition", "injury", "healed", "lasting"),
        ("P1", "appearance", "hair", "short silver bob", "lasting"),
        ("prop:short sword", "item_condition", "whole", "destroyed", "permanent"),  # articles dropped, as matched
        ("L_ALLEY", "place_condition", "whole", "burning", "scene"),
        ("L_ALLEY", "place_condition", "whole", "burned", "permanent"),
    ]
    assert out[0]["detail"] == "left eye burned" and out[3]["name"] == "a short sword"
    assert out[2]["detail"] == ""  # a hair change's detail is its value
    assert all(p["origin"] == "staging" and p["status"] == "proposed" for p in out)
    plain = rc3_ledger.proposals_from_graphs(direction, graphs, EPISODE)
    assert [(p["attribute"], p["value"]) for p in plain] == [("condition", "injured")] and "key" not in plain[0]


def test_the_checks_cover_any_condition_destroyed_objects_and_places():
    graph = world_graph([ev("injure", target="P1")])
    direction = {"shots": [{"shot_id": "SH1", "scene_id": "SC1"}]}
    graphs = {"SC1": {"graph": graph, "violations": [], "error": None}}
    blind = {**fact("ep0", "condition", "blind", entity="P1", detail="eyes clouded"), "permanence": "permanent"}
    sword = fact("ep0", "item_condition", "destroyed", entity="prop:a short sword", name="a short sword")
    flooded = fact("ep0", "place_condition", "flooded", entity="L_ALLEY", name="the alley")
    found = rc3_ledger.contradictions([blind, sword, flooded], direction, graphs, locations={"SC1": "L_ALLEY"})
    assert [c["code"] for c in found] == ["LEDGER_CONDITION", "LEDGER_ITEM_DESTROYED", "LEDGER_PLACE"]
    assert "P1 is blind (eyes clouded) since an earlier episode" in found[0]["message"]
    graph["scene"]["entry"]["characters"][0]["condition"] = "blind, eyes clouded"
    graph["scene"]["entry"]["props"] = []
    graph["scene"]["entry"]["place_condition"] = "flooded to the ankles"
    assert rc3_ledger.contradictions([blind, sword, flooded], direction, graphs, locations={"SC1": "L_ALLEY"}) == []


# --- the handlers ---------------------------------------------------------------------------------------


class WorldRuns:
    def __init__(self, raises=False):
        self.raises = raises

    async def list_earlier_ledger(self, project_id):
        if self.raises:
            raise RuntimeError("firestore down")
        return [
            fact("ep2", "condition", "healed", entity="P1", key="injury"),
            fact("ep1", "condition", "injured", entity="P1", scope="arc"),
            fact("ep1", "item_condition", "destroyed", entity="prop:a short sword", name="a short sword"),
        ]

    async def list_series_ledger(self, project_id):
        return await self.list_earlier_ledger(project_id)

    async def get_project(self, project_id):
        return {"ep3": {"predecessorId": "ep2"}, "ep2": {"rc3EndState": {"characters": []}}}.get(project_id)

    async def list_ledger(self, project_id):
        return []


def _world_gates(monkeypatch, on=True):
    for settings in (script_handler.settings, direction_handler.settings):
        for name, value in (("rc3_world_state_enabled", on), ("rc3_carry_forward_enabled", True),
                            ("rc3_scene_graph_enabled", True), ("rc3_continuity_fixes_enabled", False),
                            ("rc3_story_timeline_enabled", False), ("rc3_entity_registry_mode", "off")):
            monkeypatch.setattr(settings, name, value)


@pytest.mark.asyncio
async def test_story_understanding_and_staging_get_the_resolved_state(monkeypatch):
    monkeypatch.setattr(script_handler, "get_rc3_run_service", lambda: WorldRuns())
    _world_gates(monkeypatch)
    world = await script_handler._world_state("ep3")
    assert facets(world) == {("prop:a short sword", "item_condition", "whole"): "destroyed"}  # the injury healed
    state, _ = await script_handler._previous_state("ep3")
    assert state["worldState"] == world
    assert await direction_handler._world_state("ep3") == world
    monkeypatch.setattr(script_handler, "get_rc3_run_service", lambda: WorldRuns(raises=True))
    assert await script_handler._world_state("ep3") is None
    _world_gates(monkeypatch, on=False)
    assert await script_handler._world_state("ep3") is None and await direction_handler._world_state("ep3") is None


@pytest.mark.asyncio
async def test_the_check_skips_a_healed_injury_but_not_a_destroyed_object(monkeypatch):
    graph = staging_reply("SC1", ("SH1",))
    graph["scene"]["entry"]["props"] = [{"prop_id": "s", "description": "A short sword.", "holder": None,
                                         "zone": "alley", "condition": ""}]
    direction = {"shots": [{"shot_id": "SH1", "scene_id": "SC1"}]}
    graphs = {"SC1": {"graph": graph, "violations": [], "error": None}}
    monkeypatch.setattr(direction_handler, "get_rc3_run_service", lambda: WorldRuns())
    _world_gates(monkeypatch, on=False)
    by_v1 = await direction_handler._ledger_conflicts("ep3", direction, graphs)
    assert [c["code"] for c in by_v1] == ["LEDGER_CONDITION"]  # v1 still checks the healed injury
    _world_gates(monkeypatch)
    found = await direction_handler._ledger_conflicts("ep3", direction, graphs, locations={"SC1": "L1"})
    assert [c["code"] for c in found] == ["LEDGER_ITEM_DESTROYED"]


@pytest.mark.asyncio
async def test_staging_uses_the_world_template_and_passes_the_state(monkeypatch):
    _world_gates(monkeypatch)
    seen = {}

    async def stage_scenes(**kwargs):
        seen.update(kwargs)
        return {}

    async def call_stage(*args, **kwargs):
        return {}

    monkeypatch.setattr(direction_handler.rc3_staging, "stage_scenes", stage_scenes)

    async def update(fields):
        return None

    recorder = SimpleNamespace(s3_prefix="rc3/p/r", update=update, job=None, calls=[])
    world = [{"entityId": "P1", "name": "Mira", "facts": []}]
    bundles = []
    real = direction_handler.staging_bundle
    monkeypatch.setattr(direction_handler, "staging_bundle", lambda *a: bundles.append(a) or real(*a))
    await direction_handler._stage(recorder, run={"script": SCRIPT}, direction=DIRECTION, assets=ASSETS,
                                   provider_id="gemini", model="m", api_key="k", world_state=world)
    assert seen["world_state"] == world and bundles[0][3] is True  # world (W3), before expression (W5)


@pytest.mark.asyncio
async def test_the_cut_proposes_world_facts_with_the_scene_location(monkeypatch):
    graph = world_graph([ev("burn")])
    doc = {"direction": {"shots": [{"shot_id": "SH1", "scene_id": "SC1"}]}, "directionDigest": "d",
           "sceneGraphDigest": "d", "sceneGraphs": {"SC1": {"graph": graph, "violations": [], "error": None}}}

    class Runs:
        def __init__(self):
            self.proposed, self.stored = [], []

        async def get_direction(self, *ids):
            return doc

        async def get_run(self, *ids):
            return {"script": {"scenes": [{"scene_id": "SC1", "location_ref": "L_ALLEY", "time_context": "밤"}]}}

        async def set_project_rc3_end_state(self, project_id, state):
            self.stored.append(state)

        async def add_ledger_proposals(self, project_id, entries):
            self.proposed.extend(entries)
            return len(entries)

    settings = cut_handler.get_settings()
    for name, value in (("rc3_world_state_enabled", True), ("rc3_continuity_fixes_enabled", False),
                        ("rc3_story_timeline_enabled", False)):
        monkeypatch.setattr(settings, name, value)
    runs = Runs()
    await cut_handler._keep_end_state(SimpleNamespace(project_id="ep1", id="cut-1"), ("ep1", "r", "d"), runs)
    assert [(p["entityId"], p["value"], p["permanence"]) for p in runs.proposed] == [("L_ALLEY", "burning", "scene")]
    monkeypatch.setattr(settings, "rc3_world_state_enabled", False)
    off = Runs()
    await cut_handler._keep_end_state(SimpleNamespace(project_id="ep1", id="cut-1"), ("ep1", "r", "d"), off)
    assert off.proposed == []


# --- the PD's ledger route --------------------------------------------------------------------------------


ACTOR = {"uid": "u1", "name": "PD Kim"}  # USER as the route resolves it (N2-1a-3c-1, D-3c-1)


class LedgerRuns:
    """The guarded ledger methods the route calls (N2-1a-3c-1), recording what they were given. A decision is the
    route's pure ``decide`` run on the stored entry; a fact is built by the real builder, as ``create_ledger_fact``
    builds it."""

    def __init__(self):
        self.entries = {"e1": {"entryId": "e1", "attribute": "condition", "value": "injured", "origin": "staging"},
                        "h1": {"entryId": "h1", "attribute": "condition", "value": "healed", "status": "proposed"}}
        self.decisions, self.heals, self.facts, self.added = [], [], [], []

    async def get_ledger_entry(self, project_id, entry_id):
        return copy.deepcopy(self.entries.get(entry_id))

    async def decide_ledger_entry(self, project_id, entry_id, actor, decide):
        if entry_id not in self.entries:
            raise rc3_ledger.LedgerFactRefused("not_found", "No such ledger entry", status=404)
        fields = decide(copy.deepcopy(self.entries[entry_id]))
        self.entries[entry_id].update(fields)
        self.decisions.append((entry_id, actor, fields))
        return {"entryId": entry_id, **fields, "changed": True}

    async def approve_ledger_heal(self, project_id, entry_id, key, actor):
        self.heals.append((entry_id, key, actor))
        return {"entryId": entry_id, "status": "approved", "key": key, "healTarget": {"key": key}, "changed": True}

    async def create_ledger_fact(self, project_id, fact, actor):
        self.facts.append((fact, actor))
        entry = rc3_ledger.build_ledger_fact(**fact, project_id=project_id, origin="pd", cause={"verb": "pd"},
                                             actor=actor)
        if entry["entryId"] in self.entries:
            raise rc3_ledger.LedgerFactRefused("exists", "The same fact is already in the ledger", status=409)
        self.entries[entry["entryId"]] = entry
        self.added.append(entry)
        return {**entry, "changed": True}


@pytest.fixture
def ledger(monkeypatch):
    runs = LedgerRuns()
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(route.get_settings(), "rc3_world_state_enabled", True)
    return runs


def ledger_request(**kwargs):
    return route.LedgerRequest(project_id="ep1", **kwargs)


@pytest.mark.asyncio
async def test_the_pd_approves_corrects_and_ends_a_fact(ledger):
    assert await route.ledger(ledger_request(action="approve", entry_id="e1"), USER) == {
        "entryId": "e1", "status": "approved"}
    out = await route.ledger(ledger_request(action="edit", entry_id="e1", value="blind.", detail="eyes clouded",
                                            permanence="permanent", editor_name="Someone Else"), USER)
    assert out == {"entryId": "e1", "value": "blind", "detail": "eyes clouded", "permanence": "permanent",
                   "origin": "staging+pd"}
    await route.ledger(ledger_request(action="end", entry_id="e1", until_scene_id="S09", until_project_id="ep3"), USER)
    await route.ledger(ledger_request(action="end", entry_id="e1", until_scene_id="S02"), USER)
    assert ledger.decisions == [
        ("e1", ACTOR, {"status": "approved"}),
        ("e1", ACTOR, {"value": "blind", "detail": "eyes clouded", "permanence": "permanent", "origin": "staging+pd"}),
        ("e1", ACTOR, {"validUntil": {"projectId": "ep3", "sceneId": "S09"}}),
        ("e1", ACTOR, {"validUntil": {"projectId": "ep1", "sceneId": "S02"}}),
    ]
    # A heal is approved by approve_ledger_heal only, with the key the request names.
    healed = await route.ledger(ledger_request(action="approve", entry_id="h1", key="cond:arm"), USER)
    assert healed["changed"] and ledger.heals == [("h1", "cond:arm", ACTOR)] and len(ledger.decisions) == 4
    for request, code, reason in (
        (ledger_request(action="fly", entry_id="e1"), 422, "unknown_action"),
        (ledger_request(action="edit", entry_id="e1", permanence="forever"), 422, "unknown_permanence"),
        (ledger_request(action="edit", entry_id="e1"), 422, "missing_fields"),
        (ledger_request(action="edit", entry_id="e1", value=" "), 422, "missing_fields"),
        (ledger_request(action="end", entry_id="e1"), 422, "missing_fields"),
        (ledger_request(action="approve", entry_id="nope"), 404, "not_found"),
    ):
        with pytest.raises(HTTPException) as refused:
            await route.ledger(request, USER)
        assert (refused.value.status_code, refused.value.detail["code"]) == (code, reason)


@pytest.mark.asyncio
async def test_the_pd_adds_a_fact_marked_as_theirs_or_sourced(ledger, monkeypatch):
    out = await route.ledger(ledger_request(action="add", entity_id="C_NARIN", name="Narin", attribute="condition", key="vision",
                               value="blind", scene_id="S05", permanence="permanent"), USER)
    added = ledger.added[0]
    assert out == {"entryId": added["entryId"], "status": "approved"}
    # Only the client fields reach create_ledger_fact, with the principal as the actor (N2-1a-3c-1, D-3c-5).
    assert ledger.facts[0] == ({"entity_id": "C_NARIN", "attribute": "condition", "value": "blind", "scene_id": "S05",
                                "name": "Narin", "key": "vision", "detail": None, "permanence": "permanent",
                                "source_refs": []}, ACTOR)
    assert (added["origin"], added["confidence"], added["status"], added["key"], added["permanence"]) == (
        "pd", "pd", "approved", "vision", "permanent")
    assert added["validFrom"] == {"sceneId": "S05", "shotId": None} and added["decidedBy"] == "PD Kim"
    assert added["decidedByUid"] == "u1"
    with pytest.raises(HTTPException) as again:
        await route.ledger(ledger_request(action="add", entity_id="C_NARIN", name="Narin", attribute="condition", key="vision",
                             value="blind", scene_id="S05"), USER)
    assert again.value.status_code == 409
    await route.ledger(ledger_request(action="add", entity_id="L_FOREST", attribute="place_condition", value="burned",
                         scene_id="S08", source_refs=["P0093"]), USER)
    sourced = ledger.added[1]
    assert (sourced["confidence"], sourced["permanence"], sourced["key"]) == ("source", "permanent", "whole")
    for request, reason in (
        (ledger_request(action="add", entity_id="A", attribute="mood", value="sad", scene_id="S1"), "unknown_attribute"),
        (ledger_request(action="add", attribute="condition", value="sad", scene_id="S1"), "missing_fields"),
    ):
        with pytest.raises(HTTPException) as refused:
            await route.ledger(request, USER)
        assert refused.value.detail["code"] == reason
    monkeypatch.setattr(route.get_settings(), "rc3_world_state_enabled", False)
    with pytest.raises(HTTPException) as off:
        await route.ledger(ledger_request(action="approve", entry_id="e1"), USER)
    assert off.value.status_code == 403
