"""W1, intent rc3-episodes-have-no-order-or-timeline: episode order and scene timelines."""

import copy
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.api.routes import rc3_world as route
from app.core import rc3_episode_state as es
from app.core import rc3_ledger
from app.core import story_position as sp
from app.services.firestore import Rc3RunService
from app.workers.handlers import rc3_cut_generation as cut_handler
from app.workers.handlers import rc3_direction_generation as direction_handler
from app.workers.handlers import rc3_script_generation as script_handler
from tests.test_rc3_direction_handler import _process, direction_reply, env  # noqa: F401
from tests.test_rc3_series import doc as series_doc
from tests.test_rc3_series_ledger import HURT
from tests.test_rc3_series_ledger import episode as ledger_episode
from tests.test_rc3_staging import staging_reply

# Phase 0 P0-4f: these tests reach past the story-world and Voice Bible routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_world_access_allowed")

USER = SimpleNamespace(uid="u1", name="PD Kim", email=None)


def chain(*links):
    """``chain(("ep1", None), ("ep2", "ep1"))`` -> the projects map ``episode_order`` reads."""
    return {p: {"predecessorId": q, "name": p.upper()} for p, q in links}


# --- episode order -------------------------------------------------------------------------------


def test_a_clean_chain_is_ordered_from_its_links():
    out = sp.episode_order(chain(("ep3", "ep2"), ("ep1", None), ("ep2", "ep1"), ("ep4", "elsewhere")))
    # ep4 continues a project outside the series: a second start, so nothing is guessed for it
    assert out["order"] == {}
    assert out["problems"][0]["code"] == "SEVERAL_STARTS" and out["problems"][0]["projectIds"] == ["ep1", "ep4"]
    clean = sp.episode_order(chain(("ep3", "ep2"), ("ep1", None), ("ep2", "ep1")))
    assert clean == {"order": {"ep1": 1, "ep2": 2, "ep3": 3}, "source": dict.fromkeys(("ep1", "ep2", "ep3"), "chain"),
                     "problems": []}


def test_a_fork_stops_the_order_and_names_the_episodes():
    out = sp.episode_order(chain(("ep1", None), ("ep2", "ep1"), ("ep2b", "ep1"), ("ep3", "ep2")))
    assert out["order"] == {"ep1": 1}
    assert [(p["code"], p["projectIds"]) for p in out["problems"]] == [
        ("FORK", ["ep1", "ep2", "ep2b"]),
        ("NOT_ORDERED", ["ep3"]),
    ]


def test_a_cycle_is_reported():
    out = sp.episode_order(chain(("a", "b"), ("b", "a")))
    assert out["order"] == {} and out["problems"][0]["code"] == "CYCLE"


def test_the_pd_order_stands_and_a_new_last_episode_extends_it():
    projects = chain(("ep1", None), ("ep2", "ep1"), ("ep3", "ep2"), ("ep4", "ep1"))
    out = sp.episode_order(projects, {"ep1": 1, "ep3": 2, "ep2": 3, "ghost": 9, "ep9": True})
    assert out["order"] == {"ep1": 1, "ep3": 2, "ep2": 3}
    assert out["source"] == dict.fromkeys(("ep1", "ep3", "ep2"), "pd")
    assert [(p["code"], p["projectIds"]) for p in out["problems"]] == [("NOT_ORDERED", ["ep4"])]
    extended = sp.episode_order({**projects, "ep5": {"predecessorId": "ep4"}}, {"ep1": 1, "ep3": 2, "ep2": 3, "ep4": 4})
    assert extended["order"]["ep5"] == 5 and extended["source"]["ep5"] == "chain"
    assert extended["problems"] == []
    # continuing an episode that is not the last one is not placed
    middle = sp.episode_order({**projects, "ep5": {"predecessorId": "ep2"}}, {"ep1": 1, "ep3": 2, "ep2": 3, "ep4": 4})
    assert "ep5" not in middle["order"] and middle["problems"][0]["projectIds"] == ["ep5"]


def test_duplicate_pd_numbers_are_reported_not_resolved():
    out = sp.episode_order(chain(("ep1", None), ("ep2", "ep1")), {"ep1": 1, "ep2": 1})
    assert out["order"] == {} and out["problems"][0]["code"] == "DUPLICATE_ORDER"


def test_earlier_and_previous_follow_the_numbers():
    order = {"ep1": 1, "ep3": 2, "ep2": 3}
    assert sp.earlier_in_order(order, "ep2") == ["ep3", "ep1"]
    assert sp.previous_in_order(order, "ep3") == "ep1"
    assert sp.earlier_in_order(order, "ep1") == [] and sp.previous_in_order(order, "ep1") is None
    assert sp.earlier_in_order(order, "unplaced") is None


# --- scene timelines -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        # from sandbox runs
        ("현재, 아침, 현관 앞", ("main", "현재")),
        ("과거, 나린의 꿈 속", ("dream", "꿈")),
        ("이른 아침, 꿈속", ("dream", "꿈")),
        ("나린의 꿈 속, 과거의 어느 날", ("dream", "꿈")),
        ("계속해서 아침", None),
        ("밤", None),
        # more
        ("회상, 10년 전 여름", ("flashback", "회상")),
        ("3년 전 겨울", ("flashback", "3년 전")),
        ("악몽", ("dream", "악몽")),
        ("교실, 상상 속 무대", ("imagined", "상상")),
        ("Flashback, ten years earlier", ("flashback", "Flashback")),
        ("Two years ago, a rainy night", ("flashback", "years ago")),
        ("Night, present day; she thinks about the past", ("main", "present")),
        ("A daydream during class", ("imagined", "daydream")),
        ("Her nightmare", ("dream", "nightmare")),
        ("The presentation day", None),
        ("", None),
        (None, None),
    ],
)
def test_the_script_s_words_decide_the_timeline(text, expected):
    assert sp.timeline_from_text(text) == expected


def _graph_opening_with(kind):
    graph = staging_reply("S2", ("SH2",))
    graph["scene"]["shots"][0]["transition_in"] = {"kind": kind, "reason": "r"}
    return {"graph": graph, "violations": [], "error": None}


SCRIPT = {"scenes": [
    {"scene_id": "S1", "time_context": "밤"},
    {"scene_id": "S2", "time_context": "아침"},
    {"scene_id": "S3", "time_context": "과거"},
    {"scene_id": "S4", "time_context": "현재"},
]}


def test_scene_timelines_come_from_the_pd_the_text_a_waking_transition_or_the_default():
    graphs = {"S2": _graph_opening_with("dream_exit")}
    out = sp.scene_timelines(SCRIPT, graphs, {"S4": "alternate", "S2": "bogus"})
    assert out == {
        "S1": {"timeline": "dream", "source": "transition", "cue": "dream_exit"},
        "S2": {"timeline": "main", "source": "default", "cue": None},
        "S3": {"timeline": "flashback", "source": "text", "cue": "과거"},
        "S4": {"timeline": "alternate", "source": "pd", "cue": None},
    }
    assert sp.non_main(out) == frozenset({"S1", "S3", "S4"})
    plain = sp.scene_timelines(SCRIPT, {"S2": _graph_opening_with("scene_change")})
    assert plain["S1"]["source"] == "default"
    assert sp.scene_timelines(None) == {} and sp.non_main(None) == frozenset()


# --- non-main scenes change no lasting state --------------------------------------------------------

INJURE = {"verb": "injure", "actor": "P1", "target": "P1", "to": None, "outfit": None, "source_refs": ["P0002"]}


def dream_doc():
    doc = series_doc()
    doc["sceneGraphs"]["SC2"]["graph"]["scene"]["shots"][0]["events"].append(INJURE)
    return doc


def test_a_dream_proposes_no_fact_and_is_not_the_end_state():
    doc = dream_doc()
    episode = {"projectId": "ep1", "runId": "r", "directionId": "d"}
    assert [p["attribute"] for p in rc3_ledger.proposals_from_graphs(doc["direction"], doc["sceneGraphs"], episode)] == [
        "condition"
    ]
    assert rc3_ledger.proposals_from_graphs(doc["direction"], doc["sceneGraphs"], episode, {"SC2"}) == []
    assert es.episode_end_state(doc)["lastScene"]["sceneId"] == "SC2"
    assert es.episode_end_state(doc, skip={"SC2"})["lastScene"]["sceneId"] == "SC1"
    assert es.episode_end_state(doc, skip={"SC1", "SC2"}) is None


def test_a_flashback_is_not_checked_against_an_approved_injury():
    direction, graphs = ledger_episode(holder="P1", condition="")
    assert [c["sceneId"] for c in rc3_ledger.contradictions([HURT], direction, graphs)] == ["SC1"]
    # SC1 is a flashback, so the check moves on to Mira's first main-timeline scene
    assert [c["sceneId"] for c in rc3_ledger.contradictions([HURT], direction, graphs, {"SC1"})] == ["SC2"]
    assert rc3_ledger.contradictions([HURT], direction, graphs, {"SC1", "SC2"}) == []


# --- the service ------------------------------------------------------------------------------------


def service(docs, stored=None):
    svc = Rc3RunService.__new__(Rc3RunService)
    stored = dict(stored or {})

    async def get_project(project_id):
        return docs.get(project_id)

    async def series_projects(series_id):
        return {p: {"predecessorId": d.get("predecessorId"), "name": p} for p, d in docs.items() if d.get("seriesId") == series_id}

    async def stored_episode_order(series_id):
        return stored

    svc.get_project, svc.series_projects, svc.stored_episode_order = get_project, series_projects, stored_episode_order
    return svc


DOCS = {
    "ep1": {"seriesId": "S"},
    "ep2": {"seriesId": "S", "predecessorId": "ep1"},
    "ep3": {"seriesId": "S", "predecessorId": "ep2"},
    "lone": {"predecessorId": "ep1"},
}


@pytest.mark.asyncio
async def test_the_service_reads_the_order_and_uses_it_with_the_gate(monkeypatch):
    settings = script_handler.settings
    svc = service(DOCS, {"ep1": 1, "ep3": 2, "ep2": 3})
    view = await svc.episode_order("ep2")
    assert view["seriesId"] == "S" and view["order"] == {"ep1": 1, "ep3": 2, "ep2": 3}
    assert await svc.episode_order("lone") is None
    assert await svc.previous_episode("ep2") == "ep3"  # the PD's order, not the predecessor link
    assert await svc.previous_episode("lone") == "ep1"

    monkeypatch.setattr(settings, "rc3_story_timeline_enabled", False)
    assert await svc.earlier_projects("ep2") == ["ep1"]  # W0's chain walk
    monkeypatch.setattr(settings, "rc3_story_timeline_enabled", True)
    assert await svc.earlier_projects("ep2") == ["ep3", "ep1"]
    unplaced = service({**DOCS, "ep4": {"seriesId": "S", "predecessorId": "ep1"}}, {"ep1": 1, "ep3": 2, "ep2": 3})
    assert await unplaced.earlier_projects("ep4") == ["ep1"]  # no number: the chain walk


# --- the routes ----------------------------------------------------------------------------------------


class WorldRuns:
    def __init__(self):
        self.set_orders, self.updates = [], []
        self.owners = {"S": "u1"}  # series/S.ownerId: USER owns the series (D-3c-6)
        self.run = {"script": {"scenes": [{"scene_id": "S1"}, {"scene_id": "S2"}]}}

    async def episode_order(self, project_id):
        if project_id == "lone":
            return None
        projects = chain(("ep1", None), ("ep2", "ep1"), ("ep2b", "ep1"))
        return {"seriesId": "S", "projects": projects, **sp.episode_order(projects)}

    async def series_owner(self, series_id):
        return self.owners.get(series_id)

    async def set_episode_order_guarded(self, series_id, ids, actor, project_id):
        self.set_orders.append((series_id, ids, actor, project_id))

    async def get_run(self, project_id, run_id):
        return self.run if run_id == "r1" else None

    async def update_run(self, project_id, run_id, fields):
        self.updates.append(fields)


@pytest.fixture
def world(monkeypatch):
    runs = WorldRuns()
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(route.get_settings(), "rc3_story_timeline_enabled", True)
    return runs


@pytest.mark.asyncio
async def test_the_order_view_lists_numbered_episodes_first_with_the_problems(world, monkeypatch):
    view = await route.episodes(route.ProjectRequest(project_id="ep1"), USER)
    assert [(e["projectId"], e["order"], e["source"]) for e in view["episodes"]] == [
        ("ep1", 1, "chain"), ("ep2", None, None), ("ep2b", None, None),
    ]
    assert view["problems"][0]["code"] == "FORK"
    with pytest.raises(HTTPException) as no_series:
        await route.episodes(route.ProjectRequest(project_id="lone"), USER)
    assert no_series.value.status_code == 409
    monkeypatch.setattr(route.get_settings(), "rc3_story_timeline_enabled", False)
    with pytest.raises(HTTPException) as off:
        await route.episodes(route.ProjectRequest(project_id="ep1"), USER)
    assert off.value.status_code == 403


@pytest.mark.asyncio
async def test_the_pd_order_is_checked_then_stored(world):
    for order, reason in ((["ep1", "ep1"], "duplicate_episode"), (["ep1", "elsewhere"], "not_in_series")):
        with pytest.raises(HTTPException) as refused:
            await route.set_order(route.OrderRequest(project_id="ep1", order=order), USER)
        assert refused.value.status_code == 422 and refused.value.detail["code"] == reason
    await route.set_order(route.OrderRequest(project_id="ep1", order=["ep1", "ep2b", "ep2"],
                                             editor_name="Someone Else"), USER)
    # N2-1a-3c-2: the guarded writer, as the authenticated principal, recorded against the project acted from.
    assert world.set_orders == [("S", ["ep1", "ep2b", "ep2"], {"uid": "u1", "name": "PD Kim"}, "ep1")]


@pytest.mark.asyncio
async def test_a_non_owner_is_refused_before_the_order_is_checked(world):
    world.owners["S"] = "u-other"
    with pytest.raises(HTTPException) as refused:
        await route.set_order(route.OrderRequest(project_id="ep1", order=["ep1", "ep1"]), USER)
    # 403, not the 422 the duplicate would get: the owner check comes first (T-1), and nothing is stored.
    assert refused.value.status_code == 403
    assert refused.value.detail == {"code": "forbidden", "message": "Only the series' owner can change its episode order"}
    assert world.set_orders == []


@pytest.mark.asyncio
async def test_a_scene_timeline_is_set_and_cleared_on_the_run(world):
    from google.cloud.firestore_v1 import DELETE_FIELD

    out = await route.set_timeline(route.TimelineRequest(project_id="p", run_id="r1", scene_id="S2", timeline="dream"), USER)
    assert out == {"sceneId": "S2", "timeline": "dream", "asOf": None}
    await route.set_timeline(route.TimelineRequest(project_id="p", run_id="r1", scene_id="S2", timeline=None), USER)
    # W6: a scene that is not a flashback has no anchor either
    assert world.updates == [
        {"sceneTimelineOverrides.S2": "dream", "sceneTimelineAnchors.S2": DELETE_FIELD},
        {"sceneTimelineOverrides.S2": DELETE_FIELD, "sceneTimelineAnchors.S2": DELETE_FIELD},
    ]
    for request, code in (
        (route.TimelineRequest(project_id="p", run_id="r1", scene_id="S2", timeline="vision"), 422),
        (route.TimelineRequest(project_id="p", run_id="nope", scene_id="S2", timeline="dream"), 404),
        (route.TimelineRequest(project_id="p", run_id="r1", scene_id="S9", timeline="dream"), 404),
    ):
        with pytest.raises(HTTPException) as refused:
            await route.set_timeline(request, USER)
        assert refused.value.status_code == code
    with pytest.raises(ValidationError):
        route.TimelineRequest(project_id="p", run_id="r1", scene_id="S.2", timeline="dream")


# --- the handlers ---------------------------------------------------------------------------------------


class OrderedProjects:
    def __init__(self):
        self.asked = []

    async def previous_episode(self, project_id):
        self.asked.append(project_id)
        return "ep3"

    async def get_project(self, project_id):
        return {"ep2": {"predecessorId": "ep1"}, "ep1": {"rc3EndState": {"version": 1}},
                "ep3": {"rc3EndState": {"version": 3}}}.get(project_id)

    async def list_series_ledger(self, project_id):
        return []

    async def list_ledger(self, project_id):
        return []


@pytest.mark.asyncio
async def test_story_understanding_reads_the_previous_episode_by_order(monkeypatch):
    runs = OrderedProjects()
    monkeypatch.setattr(script_handler, "get_rc3_run_service", lambda: runs)
    for name, value in (("rc3_carry_forward_enabled", True), ("rc3_scene_graph_enabled", True),
                        ("rc3_continuity_fixes_enabled", False), ("rc3_story_timeline_enabled", True)):
        monkeypatch.setattr(script_handler.settings, name, value)
    assert await script_handler._previous_state("ep2") == ({"version": 3}, "ep3")
    monkeypatch.setattr(script_handler.settings, "rc3_story_timeline_enabled", False)
    assert await script_handler._previous_state("ep2") == ({"version": 1}, "ep1")
    assert runs.asked == ["ep2"]


@pytest.mark.asyncio
async def test_the_direction_stores_derived_timelines_and_skips_overridden_scenes(env, monkeypatch):  # noqa: F811
    settings = direction_handler.settings
    for name in ("rc3_scene_graph_enabled", "rc3_carry_forward_enabled", "rc3_story_timeline_enabled"):
        monkeypatch.setattr(settings, name, True)
    seen = {}

    async def conflicts(project_id, direction, graphs, skip=frozenset()):
        seen["skip"] = skip
        return []

    async def no_source(run):
        return []

    monkeypatch.setattr(direction_handler, "_ledger_conflicts", conflicts)
    monkeypatch.setattr(direction_handler, "_source_paragraphs", no_source)
    env.runs.run = {**copy.deepcopy(env.runs.run), "sceneTimelineOverrides": {"SC1": "dream"}}
    await _process(env, [direction_reply(), staging_reply("SC1", ("SH1",))])
    assert env.runs.doc["sceneTimelines"]["SC1"] == {"timeline": "main", "source": "default", "cue": None}
    assert seen["skip"] == frozenset({"SC1"})


@pytest.mark.asyncio
async def test_without_the_gate_the_direction_has_no_timelines(env, monkeypatch):  # noqa: F811
    settings = direction_handler.settings
    for name, value in (("rc3_scene_graph_enabled", True), ("rc3_carry_forward_enabled", True),
                        ("rc3_story_timeline_enabled", False)):
        monkeypatch.setattr(settings, name, value)
    seen = {}

    async def conflicts(project_id, direction, graphs, skip=frozenset()):
        seen["skip"] = skip
        return []

    async def no_source(run):
        return []

    monkeypatch.setattr(direction_handler, "_ledger_conflicts", conflicts)
    monkeypatch.setattr(direction_handler, "_source_paragraphs", no_source)
    env.runs.run = {**copy.deepcopy(env.runs.run), "sceneTimelineOverrides": {"SC1": "dream"}}
    await _process(env, [direction_reply(), staging_reply("SC1", ("SH1",))])
    assert "sceneTimelines" not in env.runs.doc and seen["skip"] == frozenset()


class CutRuns:
    def __init__(self, run):
        self.run, self.stored, self.proposed = run, [], []

    async def get_direction(self, *ids):
        return dream_doc()

    async def get_run(self, project_id, run_id):
        return self.run

    async def set_project_rc3_end_state(self, project_id, state):
        self.stored.append(state)

    async def add_ledger_proposals(self, project_id, entries):
        self.proposed.extend(entries)
        return len(entries)


@pytest.mark.asyncio
async def test_the_cut_keeps_dreams_out_of_the_end_state_and_the_ledger(monkeypatch):
    settings = cut_handler.get_settings()
    monkeypatch.setattr(settings, "rc3_continuity_fixes_enabled", False)
    monkeypatch.setattr(settings, "rc3_story_timeline_enabled", True)
    job = SimpleNamespace(project_id="ep1", id="cut-1")
    script = {"scenes": [{"scene_id": "SC1", "time_context": "밤"}, {"scene_id": "SC2", "time_context": "꿈속"}]}
    runs = CutRuns({"script": script})
    await cut_handler._keep_end_state(job, ("ep1", "r", "d"), runs)
    assert runs.stored[0]["lastScene"]["sceneId"] == "SC1" and runs.proposed == []

    overridden = CutRuns({"script": script, "sceneTimelineOverrides": {"SC2": "main"}})
    await cut_handler._keep_end_state(job, ("ep1", "r", "d"), overridden)
    assert overridden.stored[0]["lastScene"]["sceneId"] == "SC2"
    assert [p["attribute"] for p in overridden.proposed] == ["condition"]

    monkeypatch.setattr(settings, "rc3_story_timeline_enabled", False)
    off = CutRuns({"script": script})
    await cut_handler._keep_end_state(job, ("ep1", "r", "d"), off)
    assert off.stored[0]["lastScene"]["sceneId"] == "SC2"
