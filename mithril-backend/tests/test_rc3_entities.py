"""W2, intent rc3-entities-have-no-series-identity: one identity key per character, place and item."""

import copy
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_world as route
from app.core import rc3_ledger
from app.core import story_entities as se
from app.services import firestore as firestore_module
from app.services.firestore import Rc3RunService
from app.workers.handlers import rc3_direction_generation as direction_handler
from app.workers.handlers import rc3_script_generation as script_handler
from tests.test_rc3_direction_handler import _process, direction_reply, env  # noqa: F401
from tests.test_rc3_series_ledger import BAG, HURT
from tests.test_rc3_series_ledger import episode as ledger_episode
from tests.test_rc3_staging import staging_reply

# Phase 0 P0-4f: these tests reach past the story-world and Voice Bible routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_world_access_allowed")

USER = SimpleNamespace(uid="u1", name="PD Kim", email=None)


def ent(name, kind="CHARACTER", *ids, role="main"):
    return {"name": name, "type": kind, "role": role, "variants": [{"id": i} for i in ids]}


# #984: the same person respelled across two projects of one IP; plus look-alikes that must not join.
GLOSSARIES = {
    "p1": [
        ent("유라", "CHARACTER", "C_YOORA_PRESENT"),
        ent("수완", "CHARACTER", "C_SUWAN_PRESENT"),
        ent("엄마", "CHARACTER", "C_MOM"),
        ent("금발머리 남자", "CHARACTER", "C_BLONDE_MAN_PRESENT", role="extra"),
        ent("한여름", "CHARACTER", "C_HANYEOREUM_PRESENT"),
        ent("한겨울 몸의 한여름", "CHARACTER", "C_HANYEOREUM_IN_HANGYEOUL_BODY_PRESENT"),
        ent("유라 대표실", "LOCATION", "L_YURA_OFFICE"),
        ent("카페", "LOCATION", "L_CAFE"),
        ent("공항", "LOCATION", "L_DANANG_AIRPORT", "L_SEOUL_AIRPORT"),
        ent("나린의 목걸이", "ITEM", "I_NECKLACE"),
    ],
    "p2": [
        ent("유라", "CHARACTER", "C_YURA_PRESENT"),
        ent("이수완", "CHARACTER", "C_LEE_SUWAN_PRESENT"),
        ent("엄마", "CHARACTER", "C_MOM"),
        ent("금발머리 남자", "CHARACTER", "C_BLOND_HAIRED_MAN_PRESENT", role="extra"),
        ent("수완", "CHARACTER", "C_SUWAN_PRESENT", role="extra"),
        ent("한여름 몸의 한겨울", "CHARACTER", "C_HANGYEOUL_AFTER_ACCIDENT_YEORUM_BODY"),
        ent("유라의 대표실", "LOCATION", "L_YURA_CEO_ROOM"),
        ent("카페", "LOCATION", "L_CAFE"),
        ent("나린의 목걸이", "ITEM", "I_NARIN_NECKLACE"),
    ],
}


def codes(index, code):
    return [i for i in index["issues"] if i["code"] == code]


# --- keys --------------------------------------------------------------------------------------------


def test_an_exact_name_joins_across_episodes_and_look_alikes_stay_apart():
    index = se.series_index(GLOSSARIES)
    keys = index["keys"]
    # a respelled ID is one person (#984)
    assert keys["p1"]["C_YOORA_PRESENT"] == keys["p2"]["C_YURA_PRESENT"] == "C:유라"
    # a role-only name is a different person per episode, even with the same ID
    assert keys["p1"]["C_MOM"] == "C:엄마#p1" and keys["p2"]["C_MOM"] == "C:엄마#p2"
    # extras join only a named character; two descriptive extras stay apart
    assert keys["p1"]["C_BLONDE_MAN_PRESENT"] == "C:금발머리남자#p1"
    assert keys["p2"]["C_SUWAN_PRESENT"] == "C:수완"
    # a body swap named from opposite sides stays apart, and apart from the plain name
    swaps = {keys["p1"]["C_HANYEOREUM_IN_HANGYEOUL_BODY_PRESENT"], keys["p2"]["C_HANGYEOUL_AFTER_ACCIDENT_YEORUM_BODY"],
             keys["p1"]["C_HANYEOREUM_PRESENT"]}
    assert len(swaps) == 3
    # places: a possessive is the same place; a bare generic place and a multi-variant entry are not joined
    assert keys["p1"]["L_YURA_OFFICE"] == keys["p2"]["L_YURA_CEO_ROOM"] == "L:유라대표실"
    assert keys["p1"]["L_CAFE"] == "L:카페#p1" and keys["p2"]["L_CAFE"] == "L:카페#p2"
    assert keys["p1"]["L_DANANG_AIRPORT"] == keys["p1"]["L_SEOUL_AIRPORT"] == "L:공항#p1"
    # items join only once the PD confirms them
    assert keys["p1"]["I_NECKLACE"] == "I:나린의목걸이#p1"
    assert index["summary"] == {"entities": 16, "recurring": 3, "episodeOnly": 9, "projects": 2}


def test_the_report_names_drift_collisions_and_what_the_pd_may_join():
    index = se.series_index(GLOSSARIES)
    drift = {i["entityKey"]: i["ids"] for i in codes(index, "ID_DRIFT")}
    assert drift["C:유라"] == {"p1": ["C_YOORA_PRESENT"], "p2": ["C_YURA_PRESENT"]}
    assert "L:유라대표실" in drift and "C:수완" not in drift  # p2's extra reused the same ID
    assert [(i["id"], i["entityKeys"]) for i in codes(index, "ID_COLLISION")] == [
        ("C_MOM", ["C:엄마#p1", "C:엄마#p2"]),
        ("L_CAFE", ["L:카페#p1", "L:카페#p2"]),
    ]
    maybe = [i["names"] for i in codes(index, "MAYBE_SAME")]
    assert ["수완", "이수완"] in maybe and ["한여름", "한겨울 몸의 한여름"] in maybe
    assert [(i["name"], i["projects"]) for i in codes(index, "SAME_NAME_ITEM")] == [("나린의 목걸이", ["p1", "p2"])]


def test_pd_decisions_link_split_and_confirm():
    registries = {
        "character": {"nameAliases": {"이수완": "수완"}, "nameSplits": {"p2": ["유라"]}},
        "location": {"nameSplits": {"p2": ["유라대표실"]}},
        "item": {"names": {"나린의목걸이": "나린의목걸이"}},
    }
    index = se.series_index(GLOSSARIES, registries)
    keys = index["keys"]
    assert keys["p2"]["C_LEE_SUWAN_PRESENT"] == keys["p1"]["C_SUWAN_PRESENT"] == "C:수완"
    assert keys["p2"]["C_YURA_PRESENT"] == "C:유라#p2" and keys["p1"]["C_YOORA_PRESENT"] == "C:유라"
    assert keys["p2"]["L_YURA_CEO_ROOM"] == "L:유라대표실#p2"
    assert keys["p1"]["I_NECKLACE"] == keys["p2"]["I_NARIN_NECKLACE"] == "I:나린의목걸이"
    assert ["수완", "이수완"] not in [i["names"] for i in codes(index, "MAYBE_SAME")]
    assert codes(index, "SAME_NAME_ITEM") == []


def test_the_order_decides_which_name_is_shown_first():
    glossaries = {"p1": [ent("유라", "CHARACTER", "C_A")], "p2": [ent("유 라", "CHARACTER", "C_B")]}
    assert se.series_index(glossaries)["entities"]["C:유라"]["name"] == "유라"
    shown = se.series_index(glossaries, order=["p2", "p1"])
    assert shown["projects"] == ["p2", "p1"] and shown["entities"]["C:유라"]["name"] == "유 라"
    assert shown["entities"]["C:유라"]["names"] == ["유 라", "유라"]
    assert shown["entities"]["C:유라"]["projectNames"] == {"p2": "유 라", "p1": "유라"}


# --- the carried state and the ledger check ---------------------------------------------------------


def test_the_carried_state_says_who_each_character_and_fact_is_in_this_episode():
    index = se.series_index(GLOSSARIES)
    state = {
        "characters": [{"entityId": "C_YOORA_PRESENT", "name": "Yura"}, {"entityId": "C_MOM", "name": "Mom"}],
        "approvedFacts": [
            {"entryId": "f1", "entityId": "C_YOORA_PRESENT", "attribute": "condition"},
            {"entryId": "f2", "entityId": "L_NEW_ROOF", "projectId": "p1"},
        ],
    }
    out = se.annotate_state(state, index, "p1", "p2")
    assert out["characters"][0] == {"entityId": "C_YOORA_PRESENT", "name": "Yura", "entityKey": "C:유라",
                                    "currentIds": ["C_YURA_PRESENT"]}
    assert out["characters"][1]["entityKey"] == "C:엄마#p1" and out["characters"][1]["currentIds"] == []
    assert out["approvedFacts"][0]["currentIds"] == ["C_YURA_PRESENT"]
    assert out["approvedFacts"][1] == state["approvedFacts"][1]  # unknown to the glossary: as before
    assert se.annotate_state(state, None, "p1", "p2") is state


def test_the_ledger_check_follows_identity_when_facts_carry_it():
    direction, graphs = ledger_episode(holder="P1", condition="")
    respelled = {**HURT, "entityId": "C_OLD_MIRA", "currentIds": ["P1"]}
    assert [c["code"] for c in rc3_ledger.contradictions([respelled], direction, graphs)] == ["LEDGER_CONDITION"]
    # by ID alone, the respelled character is never checked
    assert rc3_ledger.contradictions([{**HURT, "entityId": "C_OLD_MIRA"}], direction, graphs) == []
    # an identity with no ID in this episode is not in it
    assert rc3_ledger.contradictions([{**HURT, "currentIds": []}], direction, graphs) == []
    owned = {**BAG, "entityId": "C_OLD_MIRA", "currentIds": ["P1"]}
    assert rc3_ledger.contradictions([owned], direction, graphs) == []
    assert [c["code"] for c in rc3_ledger.contradictions([{**owned, "currentIds": ["P2"]}], direction, graphs)] == [
        "LEDGER_POSSESSION"
    ]


# --- the service ------------------------------------------------------------------------------------


class Snap:
    def __init__(self, data):
        self.data = data
        self.exists = data is not None

    def to_dict(self):
        return self.data


class Doc:
    def __init__(self, data=None):
        self.data, self.sets = data, []

    async def get(self):
        return Snap(self.data)

    async def set(self, data, merge=False):
        self.sets.append((data, merge))


@pytest.mark.asyncio
async def test_the_service_reads_glossaries_and_registries_and_builds_the_index(monkeypatch):
    svc = Rc3RunService.__new__(Rc3RunService)
    docs = {"C": Doc({"nameAliases": {"이수완": "수완"}}), "L": Doc(None), "I": Doc({"names": {}})}
    svc._identity_doc = lambda series_id, letter: docs[letter]

    async def series_projects(series_id):
        return {"p1": {}, "p2": {}, "p3": {}}

    async def get_project(project_id):
        return {"seriesId": "S"} if project_id != "lone" else {}

    class IdConverter:
        async def get_data(self, project_id):
            return {"glossary": GLOSSARIES.get(project_id)} if project_id != "p3" else None

    svc.series_projects, svc.get_project = series_projects, get_project
    monkeypatch.setattr(firestore_module, "get_id_converter_service", lambda: IdConverter())
    monkeypatch.setattr(firestore_module.get_settings(), "rc3_story_timeline_enabled", False)
    assert (await svc.series_glossaries("S"))["p3"] == []
    assert await svc.registry_docs("S") == {"character": {"nameAliases": {"이수완": "수완"}}, "location": {}, "item": {"names": {}}}
    index = await svc.entity_index("p2")
    assert index["seriesId"] == "S" and index["keys"]["p2"]["C_LEE_SUWAN_PRESENT"] == "C:수완"
    assert index["registries"]["character"]["nameAliases"] == {"이수완": "수완"}
    assert await svc.entity_index("lone") is None


@pytest.mark.asyncio
async def test_each_decision_is_merged_into_its_kind_s_registry_doc():
    from google.cloud.firestore_v1 import DELETE_FIELD

    svc = Rc3RunService.__new__(Rc3RunService)
    docs = {"C": Doc(), "L": Doc(), "I": Doc()}
    svc._identity_doc = lambda series_id, letter: docs[letter]
    await svc.set_identity_decision("S", "link", "C", "이수완", "수완")
    await svc.set_identity_decision("S", "unlink", "C", "이수완")
    await svc.set_identity_decision("S", "split", "L", "유라대표실", project_id="p2")
    await svc.set_identity_decision("S", "confirm_item", "I", "나린의목걸이")
    await svc.set_identity_decision("S", "unconfirm_item", "I", "나린의목걸이")
    link, unlink = (d for d, _ in docs["C"].sets)
    assert link["nameAliases"] == {"이수완": "수완"} and unlink["nameAliases"] == {"이수완": DELETE_FIELD}
    split, merge = docs["L"].sets[0]
    assert merge and list(split["nameSplits"]["p2"].values) == ["유라대표실"]
    assert [d["names"] for d, _ in docs["I"].sets] == [{"나린의목걸이": "나린의목걸이"}, {"나린의목걸이": DELETE_FIELD}]
    assert all(merge for doc in docs.values() for _, merge in doc.sets)


# --- the routes -----------------------------------------------------------------------------------------


class IdentityRuns:
    def __init__(self):
        self.decisions = []

    async def entity_index(self, project_id):
        if project_id == "lone":
            return None
        return {"seriesId": "S", "registries": {"character": {"nameAliases": {"이수완": "수완"},
                                                               "nameSplits": {"p2": ["유라"], "p1": ["엄마"]}}},
                **se.series_index(GLOSSARIES)}

    async def set_identity_decision(self, series_id, action, letter, key, canonical=None, project_id=None):
        self.decisions.append((series_id, action, letter, key, canonical, project_id))


@pytest.fixture
def identity(monkeypatch):
    runs = IdentityRuns()
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(route.get_settings(), "rc3_entity_registry_mode", "shadow")
    return runs


@pytest.mark.asyncio
async def test_the_report_lists_recurring_entities_first_by_kind(identity, monkeypatch):
    view = await route.entities(route.ProjectRequest(project_id="p2"), USER)
    assert view["entities"][0]["entityKey"] in ("C:유라", "C:수완")
    kinds = [e["kind"] for e in view["entities"]]
    assert kinds == sorted(kinds, key={"C": 0, "L": 1, "I": 2}.get)
    assert view["aliases"]["C"] == {"이수완": "수완"} and view["aliases"]["I"] == {}
    assert view["splits"] == {"C": ["유라"], "L": [], "I": []}  # this episode's only
    assert view["summary"]["recurring"] == 3
    with pytest.raises(HTTPException) as no_series:
        await route.entities(route.ProjectRequest(project_id="lone"), USER)
    assert no_series.value.status_code == 409
    monkeypatch.setattr(route.get_settings(), "rc3_entity_registry_mode", "off")
    with pytest.raises(HTTPException) as off:
        await route.entities(route.ProjectRequest(project_id="p2"), USER)
    assert off.value.status_code == 403


@pytest.mark.asyncio
async def test_decisions_are_checked_and_keys_computed_on_the_server(identity):
    for request, reason in (
        (route.DecisionRequest(project_id="p2", action="link", kind="X", name="a", canonical="b"), "unknown_kind"),
        (route.DecisionRequest(project_id="p2", action="split", kind="I", name="목걸이"), "unknown_action"),
        (route.DecisionRequest(project_id="p2", action="link", kind="C", name="이수완"), "bad_names"),
        (route.DecisionRequest(project_id="p2", action="link", kind="C", name="이 수완", canonical="이수완"), "bad_names"),
    ):
        with pytest.raises(HTTPException) as refused:
            await route.entity_decision(request, USER)
        assert refused.value.status_code == 422 and refused.value.detail["code"] == reason
    await route.entity_decision(route.DecisionRequest(project_id="p2", action="link", kind="C", name="이 수완",
                                                      canonical="수완"), USER)
    await route.entity_decision(route.DecisionRequest(project_id="p2", action="split", kind="L", name="유라의 대표실"), USER)
    await route.entity_decision(route.DecisionRequest(project_id="p2", action="confirm_item", kind="I",
                                                      name="나린의 목걸이"), USER)
    assert identity.decisions == [
        ("S", "link", "C", "이수완", "수완", "p2"),
        ("S", "split", "L", "유라대표실", None, "p2"),
        ("S", "confirm_item", "I", "나린의목걸이", None, "p2"),
    ]


# --- the handlers ---------------------------------------------------------------------------------------


class CarryRuns:
    def __init__(self, raises=False):
        self.raises, self.asked = raises, 0

    async def get_project(self, project_id):
        return {"p2": {"predecessorId": "p1"}, "p1": {"rc3EndState": {"characters": [{"entityId": "C_YOORA_PRESENT"}]}}}.get(
            project_id
        )

    async def list_series_ledger(self, project_id):
        return [{"entryId": "f1", "projectId": "p1", "entityId": "C_YOORA_PRESENT", "attribute": "condition",
                 "value": "injured", "scope": "arc", "status": "approved"}]

    async def list_ledger(self, project_id):
        return []

    async def entity_index(self, project_id):
        self.asked += 1
        if self.raises:
            raise RuntimeError("firestore down")
        return se.series_index(GLOSSARIES)


def _carry_gates(monkeypatch, mode):
    for name, value in (("rc3_carry_forward_enabled", True), ("rc3_scene_graph_enabled", True),
                        ("rc3_continuity_fixes_enabled", False), ("rc3_story_timeline_enabled", False),
                        ("rc3_entity_registry_mode", mode)):
        monkeypatch.setattr(script_handler.settings, name, value)


@pytest.mark.asyncio
async def test_story_understanding_gets_the_carried_state_by_identity_only_when_on(monkeypatch):
    runs = CarryRuns()
    monkeypatch.setattr(script_handler, "get_rc3_run_service", lambda: runs)
    _carry_gates(monkeypatch, "on")
    state, _ = await script_handler._previous_state("p2")
    assert state["characters"][0]["currentIds"] == ["C_YURA_PRESENT"]
    assert state["approvedFacts"][0]["entityKey"] == "C:유라"
    _carry_gates(monkeypatch, "shadow")
    state, _ = await script_handler._previous_state("p2")
    assert "currentIds" not in state["characters"][0] and runs.asked == 1
    _carry_gates(monkeypatch, "on")
    monkeypatch.setattr(script_handler, "get_rc3_run_service", lambda: CarryRuns(raises=True))
    state, source = await script_handler._previous_state("p2")
    assert source == "p1" and "currentIds" not in state["characters"][0]  # unread index: as before


@pytest.mark.asyncio
async def test_the_direction_checks_by_identity(monkeypatch):
    direction, graphs = ledger_episode(holder="P1", condition="")

    class Runs:
        async def list_series_ledger(self, project_id):
            return [{**HURT, "entityId": "C_OLD_MIRA", "projectId": "p1", "status": "approved"}]

        async def entity_index(self, project_id):
            return {"keys": {"p1": {"C_OLD_MIRA": "C:미라"}, "p2": {"P1": "C:미라"}}}

    monkeypatch.setattr(direction_handler, "get_rc3_run_service", lambda: Runs())
    monkeypatch.setattr(direction_handler.settings, "rc3_continuity_fixes_enabled", False)
    assert await direction_handler._ledger_conflicts("p2", direction, graphs) == []
    found = await direction_handler._ledger_conflicts("p2", direction, graphs, by_entity=True)
    assert [c["code"] for c in found] == ["LEDGER_CONDITION"]


@pytest.mark.parametrize("mode, shadow, by_entity", [("shadow", True, False), ("on", False, True), ("off", False, False)])
@pytest.mark.asyncio
async def test_the_mode_decides_which_check_is_the_result(env, monkeypatch, mode, shadow, by_entity):  # noqa: F811
    settings = direction_handler.settings
    for name, value in (("rc3_scene_graph_enabled", True), ("rc3_carry_forward_enabled", True),
                        ("rc3_story_timeline_enabled", False), ("rc3_entity_registry_mode", mode)):
        monkeypatch.setattr(settings, name, value)
    calls = []

    async def conflicts(project_id, direction, graphs, skip=frozenset(), **kwargs):
        calls.append(kwargs.get("by_entity", False))
        return [{"code": "BY_ENTITY" if kwargs.get("by_entity") else "BY_ID"}]

    async def no_source(run):
        return []

    monkeypatch.setattr(direction_handler, "_ledger_conflicts", conflicts)
    monkeypatch.setattr(direction_handler, "_source_paragraphs", no_source)
    env.runs.run = copy.deepcopy(env.runs.run)
    await _process(env, [direction_reply(), staging_reply("SC1", ("SH1",))])
    assert env.runs.doc["ledgerConflicts"] == [{"code": "BY_ENTITY" if by_entity else "BY_ID"}]
    assert ("ledgerConflictsShadow" in env.runs.doc) is shadow
    if shadow:
        assert env.runs.doc["ledgerConflictsShadow"] == [{"code": "BY_ENTITY"}] and calls == [False, True]
