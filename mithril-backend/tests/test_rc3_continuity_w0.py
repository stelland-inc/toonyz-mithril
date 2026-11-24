"""W0, intent rc3-continuity-leaks-between-episodes: the continuity fixes in what exists."""

import copy
from types import SimpleNamespace

import pytest

from app.core import rc3_episode_state as es
from app.core import rc3_ledger, rc3_staging, rc3_visual_qa
from app.core import rc3_scene_graph as sg
from app.services.firestore import Rc3RunService
from app.workers.handlers import rc3_cut_generation as cut_handler
from app.workers.handlers import rc3_direction_generation as direction_handler
from app.workers.handlers import rc3_script_generation as script_handler
from tests.test_rc3_series import doc as series_doc
from tests.test_rc3_series_ledger import BAG, HURT, OUTFIT
from tests.test_rc3_series_ledger import episode as ledger_episode
from tests.test_rc3_staging import ASSETS, DIRECTION, PARAGRAPHS, SCRIPT, staging_reply


def _fixes(monkeypatch, on=True):
    for settings in (script_handler.settings, direction_handler.settings):
        monkeypatch.setattr(settings, "rc3_continuity_fixes_enabled", on)
        monkeypatch.setattr(settings, "rc3_carry_forward_enabled", True)
        monkeypatch.setattr(settings, "rc3_scene_graph_enabled", True)


# --- 1. earlier episodes only --------------------------------------------------------------------


def service(docs, ledgers=None):
    svc = Rc3RunService.__new__(Rc3RunService)

    async def get_project(project_id):
        return docs.get(project_id)

    async def list_ledger(project_id):
        return list((ledgers or {}).get(project_id, []))

    svc.get_project, svc.list_ledger = get_project, list_ledger
    return svc


SERIES = {
    "ep1": {"seriesId": "S"},
    "ep2": {"seriesId": "S", "predecessorId": "ep1"},
    "ep3": {"seriesId": "S", "predecessorId": "ep2"},
    "ep5": {"seriesId": "S", "predecessorId": "ep3"},
    "loop_a": {"seriesId": "S", "predecessorId": "loop_b"},
    "loop_b": {"seriesId": "S", "predecessorId": "loop_a"},
    "x": {"seriesId": "S", "predecessorId": "y"},
    "y": {"seriesId": "T"},
    "orphan": {"seriesId": "S", "predecessorId": "gone"},
    "lone": {"predecessorId": "ep1"},
}


@pytest.mark.asyncio
async def test_earlier_projects_walk_the_chain_inside_the_series_and_stop_safely():
    svc = service(SERIES)
    assert await svc.earlier_projects("ep3") == ["ep2", "ep1"]
    assert await svc.earlier_projects("ep1") == []
    assert await svc.earlier_projects("loop_a") == ["loop_b"]  # a cycle stops
    assert await svc.earlier_projects("x") == []  # another series stops
    assert await svc.earlier_projects("orphan") == []  # a missing project stops
    assert await svc.earlier_projects("lone") == []  # no series
    assert await svc.earlier_projects("ep5", limit=2) == ["ep3", "ep2"]


@pytest.mark.asyncio
async def test_a_later_episode_s_facts_never_reach_an_earlier_one():
    ledgers = {"ep1": [{"entryId": "a"}], "ep2": [{"entryId": "b"}], "ep5": [{"entryId": "later"}]}
    svc = service(SERIES, ledgers)
    assert await svc.list_earlier_ledger("ep3") == [
        {"entryId": "b", "projectId": "ep2"},
        {"entryId": "a", "projectId": "ep1"},
    ]
    assert await svc.list_earlier_ledger("ep2") == [{"entryId": "a", "projectId": "ep1"}]


# --- 2. no scene facts carried --------------------------------------------------------------------


def test_scene_scoped_facts_are_not_carried_only_with_the_fix():
    entries = [{**f, "status": "approved"} for f in (BAG, HURT, OUTFIT)]
    assert [f["entryId"] for f in rc3_ledger.approved_facts(entries)] == ["e1", "e2", "e3"]
    assert [f["entryId"] for f in rc3_ledger.approved_facts(entries, lasting_only=True)] == ["e1", "e2"]


class Runs:
    """ep2 follows ep1 in a series; ep9 is a later episode of the same series."""

    def __init__(self, raises=False):
        self.raises = raises
        self.asked = []

    async def get_project(self, project_id):
        return {"ep2": {"predecessorId": "ep1"}, "ep1": {"rc3EndState": {"version": 1}}}.get(project_id)

    async def list_ledger(self, project_id):
        return []

    async def list_series_ledger(self, project_id):
        self.asked.append("series")
        return [{**OUTFIT, "status": "approved"}, {**BAG, "projectId": "ep9", "entryId": "later", "status": "approved"}]

    async def list_earlier_ledger(self, project_id):
        self.asked.append("earlier")
        if self.raises:
            raise RuntimeError("firestore down")
        return [{**OUTFIT, "status": "approved"}, {**HURT, "status": "approved"}]


@pytest.mark.asyncio
async def test_story_understanding_gets_earlier_lasting_facts_only_with_the_fix(monkeypatch):
    runs = Runs()
    monkeypatch.setattr(script_handler, "get_rc3_run_service", lambda: runs)
    _fixes(monkeypatch)
    state, source = await script_handler._previous_state("ep2")
    assert source == "ep1" and [f["entryId"] for f in state["approvedFacts"]] == ["e2"]
    _fixes(monkeypatch, on=False)
    state, _ = await script_handler._previous_state("ep2")
    assert [f["entryId"] for f in state["approvedFacts"]] == ["e3", "later"]  # as before
    assert runs.asked == ["earlier", "series"]


@pytest.mark.asyncio
async def test_the_contradiction_check_reads_earlier_lasting_facts_only_with_the_fix(monkeypatch):
    direction, graphs = ledger_episode(holder="P1", condition="")
    runs = Runs()
    monkeypatch.setattr(direction_handler, "get_rc3_run_service", lambda: runs)
    _fixes(monkeypatch)
    found = await direction_handler._ledger_conflicts("ep2", direction, graphs)
    assert [c["code"] for c in found] == ["LEDGER_CONDITION"]  # ep9's bag is a later episode
    _fixes(monkeypatch, on=False)
    found = await direction_handler._ledger_conflicts("ep2", direction, graphs)
    assert [c["code"] for c in found] == ["LEDGER_POSSESSION"]
    _fixes(monkeypatch)
    monkeypatch.setattr(direction_handler, "get_rc3_run_service", lambda: Runs(raises=True))
    assert await direction_handler._ledger_conflicts("ep2", direction, graphs) == []


# --- 3-4. the first scene starts from the previous episode; the script's time of day -----------

OPENING = {"version": 1, "note": "last seen", "characters": [{"entityId": "P1", "condition": "left arm in a sling"}],
           "approvedFacts": [{"entryId": "e2", "attribute": "condition", "value": "injured"}]}


async def _stage_payloads(**kwargs):
    payloads = []

    async def call_pass(payload, scene_id, attempt):
        payloads.append(payload)
        shot_ids = tuple(s["shot_id"] for s in payload["shots"])
        return staging_reply(scene_id, shot_ids)

    script = copy.deepcopy(SCRIPT)
    script["scenes"][0]["time_context"] = "late at night, after the fight"
    graphs = await rc3_staging.stage_scenes(
        script=script, direction=DIRECTION, assets=ASSETS, paragraphs=PARAGRAPHS, call_pass=call_pass, **kwargs
    )
    return payloads, graphs


@pytest.mark.asyncio
async def test_the_first_scene_starts_from_the_opening_state_and_gets_the_time():
    payloads, graphs = await _stage_payloads(opening_state=OPENING, with_time=True)
    assert payloads[0]["previous_state"] == OPENING
    assert payloads[1]["previous_state"] == sg.end_state(graphs["SC1"]["graph"])
    assert payloads[0]["scene"]["time_context"] == "late at night, after the fight"
    assert payloads[1]["scene"]["time_context"] is None
    assert list(payloads[0]["scene"]) == ["scene_id", "location_ref", "time_context", "beats"]


@pytest.mark.asyncio
async def test_without_the_fix_the_payload_is_as_before():
    payloads, _ = await _stage_payloads()
    assert payloads[0]["previous_state"] is None
    assert list(payloads[0]["scene"]) == ["scene_id", "location_ref", "beats"]


@pytest.mark.asyncio
async def test_the_direction_stages_from_the_state_01_receives(monkeypatch):
    async def previous_state(project_id):
        return OPENING, "ep1"

    monkeypatch.setattr(script_handler, "_previous_state", previous_state)
    _fixes(monkeypatch, on=False)
    assert await direction_handler._opening_state("ep2") is None
    _fixes(monkeypatch)
    assert await direction_handler._opening_state("ep2") == OPENING

    async def broken(project_id):
        raise RuntimeError("firestore down")

    monkeypatch.setattr(script_handler, "_previous_state", broken)
    assert await direction_handler._opening_state("ep2") is None

    seen = {}

    async def stage_scenes(**kwargs):
        seen.update(kwargs)
        return {}

    monkeypatch.setattr(direction_handler.rc3_staging, "stage_scenes", stage_scenes)

    async def update(fields):
        return None

    recorder = SimpleNamespace(s3_prefix="rc3/p/r", update=update, job=None, calls=[])
    await direction_handler._stage(
        recorder, run={"script": SCRIPT}, direction=DIRECTION, assets=ASSETS,
        provider_id="gemini", model="m", api_key="k", opening_state=OPENING,
    )
    assert seen["opening_state"] == OPENING and seen["with_time"] is True


# --- 5-6. props in STAGING; condition questions ----------------------------------------------------

INJURE = {"verb": "injure", "actor": "P1", "target": "P1", "to": None, "outfit": None, "source_refs": ["P0001"]}


def prop_doc():
    graph = staging_reply("SC1", ("SH1", "SH2"), events={"SH2": [INJURE]})
    scene = graph["scene"]
    scene["geography"]["zones"].append({"zone_id": "hall", "description": "the dark hall"})
    scene["entry"]["characters"][0]["condition"] = "left arm in a sling"
    scene["entry"]["characters"][0]["holding"] = ["lantern"]
    scene["entry"]["props"] = [
        {"prop_id": "lantern", "description": "a lantern.", "holder": "P1", "zone": None, "condition": "cracked"},
        {"prop_id": "sword", "description": "a short sword", "holder": None, "zone": "alley", "condition": "broken."},
        {"prop_id": "key", "description": "a brass key", "holder": None, "zone": "hall", "condition": ""},
    ]
    direction = {"shots": [{"shot_id": "SH1", "scene_id": "SC1"}, {"shot_id": "SH2", "scene_id": "SC1"}]}
    return {"direction": direction, "directionDigest": "d", "sceneGraphDigest": "d",
            "sceneGraphs": {"SC1": {"graph": graph, "violations": [], "error": None}}}


def test_staging_prints_prop_conditions_and_props_lying_on_screen_only_with_the_fix():
    before = sg.staging_for_shot(prop_doc(), "SH1", {})
    assert "holding a lantern." in before and "(cracked)" not in before and "Also in the place" not in before
    after = sg.staging_for_shot(prop_doc(), "SH1", {}, continuity=True)
    assert "holding a lantern (cracked)." in after
    assert "Also in the place: a short sword, broken (a narrow wet alley)." in after
    assert "brass key" not in after  # in a zone nobody on screen is in
    assert after.splitlines()[-1] == "Nobody else is in the frame."


def test_vision_checks_ask_about_a_visible_condition_only_with_the_fix():
    doc = prop_doc()
    kinds = [i["kind"] for i in rc3_visual_qa.keyframe_checklist(doc, "SH1")]
    assert "condition" not in kinds
    asked = [i for i in rc3_visual_qa.keyframe_checklist(doc, "SH1", conditions=True) if i["kind"] == "condition"]
    assert [(i["question"], i["expect"], i["severity"]) for i in asked] == [
        ("Does Mira visibly show this condition: left arm in a sling?", "yes", "soft")
    ]
    steady = [i["question"] for i in rc3_visual_qa.clip_checklist(doc, "SH1", conditions=True) if i["kind"] == "condition"]
    assert steady == ["Does Mira visibly show this condition throughout the clip: left arm in a sling?"]
    hurt = [i["question"] for i in rc3_visual_qa.clip_checklist(doc, "SH2", conditions=True) if i["kind"] == "condition"]
    assert hurt == ["At the end of the clip, does Mira visibly show this condition: left arm in a sling, injured?"]
    assert "condition" not in [i["kind"] for i in rc3_visual_qa.clip_checklist(doc, "SH2")]


# --- 7. the end state's location_ref -----------------------------------------------------------------

PLACES = {"scenes": [{"scene_id": "SC1", "location_ref": "L_ALLEY"}, {"scene_id": "SC2", "location_ref": "L_STREET"}]}


def test_the_end_state_records_the_script_location_beside_the_description():
    state = es.episode_end_state(series_doc(), PLACES)
    assert state["lastScene"] == {"sceneId": "SC2", "place": "a narrow wet alley", "time": "night", "locationRef": "L_STREET"}
    assert {c["entityId"]: c["locationRef"] for c in state["characters"]} == {"P1": "L_STREET", "P2": "L_ALLEY"}
    assert state["props"][0]["locationRef"] == "L_STREET"
    plain = es.episode_end_state(series_doc())
    assert "locationRef" not in plain["lastScene"] and "locationRef" not in plain["characters"][0]


class CutRuns:
    def __init__(self, raises=False):
        self.raises, self.stored, self.read = raises, [], 0

    async def get_direction(self, *ids):
        return series_doc()

    async def get_run(self, project_id, run_id):
        self.read += 1
        if self.raises:
            raise RuntimeError("firestore down")
        return {"script": PLACES}

    async def set_project_rc3_end_state(self, project_id, state):
        self.stored.append(state)

    async def add_ledger_proposals(self, project_id, entries):
        return len(entries)


@pytest.mark.asyncio
async def test_the_cut_passes_the_script_with_the_fix_and_fails_open(monkeypatch):
    settings = cut_handler.get_settings()
    job = SimpleNamespace(project_id="ep2", id="cut-1")
    ids = ("ep2", "run-1", "dir-1")
    monkeypatch.setattr(settings, "rc3_continuity_fixes_enabled", True)
    runs = CutRuns()
    await cut_handler._keep_end_state(job, ids, runs)
    assert runs.stored[0]["lastScene"]["locationRef"] == "L_STREET"

    broken = CutRuns(raises=True)
    await cut_handler._keep_end_state(job, ids, broken)
    assert broken.stored and "locationRef" not in broken.stored[0]["lastScene"]

    monkeypatch.setattr(settings, "rc3_continuity_fixes_enabled", False)
    off = CutRuns()
    await cut_handler._keep_end_state(job, ids, off)
    assert off.read == 0 and "locationRef" not in off.stored[0]["lastScene"]
