"""RC4 SA-P4 N2-1a-2: the cut stores world-mode ledger proposals with condition facet keys (Q7-f D1, D4; N2-1a D-A,
D-D; N2-1a-2 D-1 to D-3).

``_keep_end_state`` passes its proposals through ``rc3_ledger.storable_proposals`` right before the create-only ledger
write, the whole list before the first write, and only when its ``world`` local (the world-state gate, which also makes
``proposals_from_graphs`` world-shaped) is on: an injury is stored under its own ``cond:`` key, a heal under the
reserved ``heal:unresolved``, and everything else, the entry IDs and the order exactly as built. With the gate off the
very list ``proposals_from_graphs`` returned is stored, as before. ``proposals_from_graphs`` and its in-memory readers
(W4, W5) are unchanged. A transformation that fails writes nothing and only warns, as any other failure there (D-3).

D-1: this path must not run where the world gate is on until N2-1a-3, the W4/W5 healing alignment, D8 and D-L land.
Offline: fakes and an in-memory create-only ledger; no Firestore, no provider."""

from __future__ import annotations

import copy
import hashlib
import json
import logging
from types import SimpleNamespace

import pytest

from app.core import rc3_ledger
from app.core import story_state as ss
from app.workers.handlers import rc3_cut_generation as handler
from tests import rc4_e1_support as s
from tests import test_rc3_cut_end_state_stamped as stamped_cut
from tests.test_rc3_state_v2_episode_carry import _doc as ref_doc
from tests.test_rc3_world_state import ev, world_graph

JOB = SimpleNamespace(project_id="ep1", id="cut-1")
IDS = ("ep1", "r1", "d1")
EPISODE = {"projectId": "ep1", "runId": "r1", "directionId": "d1"}
SCRIPT = {"scenes": [{"scene_id": "SC1", "location_ref": "L_ALLEY", "time_context": "밤"}]}
LOCATIONS = {"SC1": "L_ALLEY"}
WARNING = "[RC3-CUT] cut-1 could not keep the episode end state"
EVENTS = [
    ev("injure", target="P1", detail="Left eye burned."),
    ev("injure", target="P1", detail="right leg broken"),
    ev("injure", target="P1"),  # no detail: the generic key
    ev("heal", target="P1"),
    ev("injure", target="P1", detail="  LEFT eye  burned. "),  # the first one's text, written differently
    ev("change_hair", detail="short silver bob"),
    ev("destroy", target="sword"),
    ev("burn"),
    ev("lose_ability", detail="flight"),  # an explicit key (the ability's)
]
# What the cut stored with the gate off before N2-1a-2 (db7cad51): sha256 of the canonical JSON, first 16 digits.
V1_DIGEST = "34dbc480c98cb420"


def _canon(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _doc(events=None, graph=None):
    graph = graph or world_graph(events)
    return {"direction": {"shots": [{"shot_id": x["shot_id"], "scene_id": "SC1"} for x in graph["scene"]["shots"]]},
            "directionDigest": "d", "sceneGraphDigest": "d",
            "sceneGraphs": {"SC1": {"graph": graph, "violations": [], "error": None}}}


class Runs:
    """The project store the cut writes to: the end state, and a ledger with Firestore's create-only rule
    (``add_ledger_proposals``: an existing entry ID, whatever its status, is never touched). ``trace`` is the order of
    the writes and of the storage transformation."""

    def __init__(self, doc, ledger=None, trace=None):
        self.doc, self.ledger = doc, copy.deepcopy(ledger or {})
        self.trace = trace if trace is not None else []
        self.end_states, self.writes, self.added = [], [], []

    async def get_direction(self, *ids):
        return self.doc

    async def get_run(self, *ids):
        return {"script": copy.deepcopy(SCRIPT)}

    async def set_project_rc3_end_state(self, project_id, state):
        self.trace.append("end_state")
        self.end_states.append((project_id, state))

    async def add_ledger_proposals(self, project_id, entries):
        self.trace.append("ledger")
        self.writes.append((project_id, entries))
        added = []
        for entry in entries:  # one create per entry, in order, as Firestore's: an existing ID raises AlreadyExists
            if entry["entryId"] in self.ledger:
                continue
            self.ledger[entry["entryId"]] = copy.deepcopy(entry)
            added.append(entry["entryId"])
        self.added.append(added)
        return len(added)


@pytest.fixture
def world(monkeypatch):
    """``world(on)``: the world-state gate; the end state's own gates (W0 fixes, W1 timeline) stay off. On by default."""
    settings = handler.get_settings()
    monkeypatch.setattr(settings, "rc3_continuity_fixes_enabled", False)
    monkeypatch.setattr(settings, "rc3_story_timeline_enabled", False)

    def gate(on: bool) -> None:
        monkeypatch.setattr(settings, "rc3_world_state_enabled", on)

    gate(True)
    return gate


@pytest.fixture
def trace():
    return []


@pytest.fixture
def built(monkeypatch):
    """Each list ``proposals_from_graphs`` returns to the cut, with a deep copy taken as it was returned."""
    real = rc3_ledger.proposals_from_graphs
    lists = []

    def recorded(*args, **kwargs):
        out = real(*args, **kwargs)
        lists.append((out, copy.deepcopy(out)))
        return out

    monkeypatch.setattr(handler.rc3_ledger, "proposals_from_graphs", recorded)
    return lists


@pytest.fixture
def transformed(monkeypatch, trace):
    """Each list ``storable_proposals`` is given by the cut; the real transformation runs, and is traced."""
    real = rc3_ledger.storable_proposals
    given = []

    def recorded(proposals):
        given.append(proposals)
        out = real(proposals)
        trace.append("transformed")
        return out

    monkeypatch.setattr(handler.rc3_ledger, "storable_proposals", recorded)
    return given


async def _keep(runs):
    await handler._keep_end_state(JOB, IDS, runs)


def _conditions(entries):
    return [p for p in entries if p["attribute"] == "condition"]


# --- the world-mode storage path ---------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_world_injuries_get_their_own_keys_and_a_heal_the_unresolved_sentinel(world, built, transformed, trace):
    runs = Runs(_doc(EVENTS), trace=trace)
    await _keep(runs)
    (project, stored), = runs.writes
    assert project == "ep1"
    assert [(p["value"], p["key"], p["detail"]) for p in _conditions(stored)] == [
        ("injured", "cond:left eye burned", "Left eye burned"),
        ("injured", "cond:right leg broken", "right leg broken"),
        ("injured", "cond:injured", ""),  # a detail-less injury: the generic key (N2-1a D-B)
        ("healed", ss.UNRESOLVED_HEAL_KEY, ""),
        ("injured", "cond:left eye burned", "LEFT eye  burned"),
    ]
    first, second, _, _, again = _conditions(stored)
    assert first["key"] != second["key"]  # distinct injuries: distinct facets
    assert first["key"] == again["key"] and first["entryId"] != again["entryId"]  # equivalent text: one facet
    (original, _), = built
    assert transformed == [original]  # transformed once, the whole list as built
    assert trace == ["end_state", "transformed", "ledger"]  # the whole transformation before the first write


@pytest.mark.asyncio
async def test_everything_but_a_condition_key_is_stored_exactly_as_built(world, built):
    runs = Runs(_doc(EVENTS))
    await _keep(runs)
    (_, stored), = runs.writes
    (original, _), = built
    assert len(stored) == len(original) == len(EVENTS)
    assert [p["entryId"] for p in stored] == [p["entryId"] for p in original]  # the same IDs, in the same order
    for before, after in zip(original, stored, strict=True):
        if before["attribute"] == "condition":
            assert before["key"] == ss.LEGACY_CONDITION_KEY
            assert _canon({**after, "key": ss.LEGACY_CONDITION_KEY}) == _canon(before)  # only the key differs
        else:
            assert _canon(after) == _canon(before)  # byte for byte
    assert [(p["attribute"], p["key"]) for p in stored if p["attribute"] != "condition"] == [
        ("appearance", "hair"), ("item_condition", "whole"), ("place_condition", "whole"), ("ability", "flight")]


@pytest.mark.asyncio
async def test_the_built_proposals_are_never_changed_and_w4_w5_still_read_the_legacy_key(world, built):
    doc = _doc(EVENTS)
    runs = Runs(doc)
    await _keep(runs)
    (_, stored), = runs.writes
    (original, snapshot), = built
    assert original == snapshot  # not modified by the storage step
    assert stored is not original and all(a is not b for a, b in zip(stored, original, strict=True))
    fresh = rc3_ledger.proposals_from_graphs(doc["direction"], doc["sceneGraphs"], EPISODE, world=True,
                                             locations=LOCATIONS)
    assert _canon(fresh) == _canon(snapshot)  # the in-memory representation W4 and W5 read
    assert {p["key"] for p in _conditions(fresh)} == {ss.LEGACY_CONDITION_KEY}


# --- the gate off: the v1 path as before ---------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_with_the_gate_off_the_built_list_itself_is_stored_and_never_transformed(world, built, transformed, trace):
    world(False)
    runs = Runs(_doc(EVENTS), trace=trace)
    await _keep(runs)
    (_, stored), = runs.writes
    (original, snapshot), = built
    assert transformed == []
    assert stored is original  # the very list proposals_from_graphs returned
    assert _canon(stored) == _canon(snapshot) and not any("key" in p for p in stored)
    assert hashlib.sha256(_canon(stored).encode("utf-8")).hexdigest()[:16] == V1_DIGEST  # as before N2-1a-2
    assert trace == ["end_state", "ledger"]


# --- create-only: a re-cut never rewrites or migrates a stored entry -------------------------------------------------------


def _legacy_ledger():
    """Two of the episode's conditions as a cut before N2-1a-2 stored them (on ``injury``): the PD approved the first;
    the second is still proposed."""
    doc = _doc(EVENTS)
    legacy = rc3_ledger.proposals_from_graphs(doc["direction"], doc["sceneGraphs"], EPISODE, world=True,
                                              locations=LOCATIONS)
    approved = {**copy.deepcopy(legacy[0]), "status": "approved", "decidedBy": "PD Kim"}
    proposed = copy.deepcopy(legacy[1])
    return doc, {approved["entryId"]: approved, proposed["entryId"]: proposed}


@pytest.mark.asyncio
async def test_a_re_cut_keeps_stored_legacy_and_approved_entries_and_keys_only_new_ones(world):
    doc, existing = _legacy_ledger()
    runs = Runs(doc, ledger=existing)
    await _keep(runs)
    (_, sent), = runs.writes
    assert {i: runs.ledger[i] for i in existing} == existing  # untouched: still on injury, still approved/proposed
    assert [runs.ledger[i]["key"] for i in existing] == [ss.LEGACY_CONDITION_KEY] * 2
    assert [runs.ledger[i]["status"] for i in existing] == ["approved", "proposed"]
    new = [p for p in sent if p["entryId"] not in existing]
    assert runs.added == [[p["entryId"] for p in new]] and len(new) == len(EVENTS) - 2
    assert [runs.ledger[p["entryId"]]["key"] for p in _conditions(new)] == [
        "cond:injured", ss.UNRESOLVED_HEAL_KEY, "cond:left eye burned"]
    assert {p["entryId"] for p in sent} == {p["entryId"] for p in rc3_ledger.proposals_from_graphs(
        doc["direction"], doc["sceneGraphs"], EPISODE, world=True, locations=LOCATIONS)}  # the same IDs as ever


@pytest.mark.asyncio
async def test_cutting_the_same_run_again_adds_nothing_and_changes_nothing(world):
    runs = Runs(_doc(EVENTS))
    await _keep(runs)
    stored = copy.deepcopy(runs.ledger)
    await _keep(runs)
    first, second = (entries for _, entries in runs.writes)
    assert _canon(second) == _canon(first)  # the same IDs and keys again (deterministic)
    assert runs.added[1] == [] and runs.ledger == stored  # create-only: every entry already exists


# --- D-2: two injuries of one character in one shot (an accepted limitation) ------------------------------------------------


@pytest.mark.asyncio
async def test_two_injuries_in_one_shot_share_an_entry_id_so_only_the_first_is_kept(world):
    """N2-1a-2 D-2, an ACCEPTED LIMITATION pinned here, not a guarantee to rely on: the entry ID (run, scene, shot,
    entity, attribute, value) does not include the condition, so two different injuries of one character in one shot
    get the same ID, and the create-only ledger keeps only the first. Distinct conditions in one shot are NOT stored
    distinctly; the ID scheme is kept unchanged on purpose (re-cuts of stored episodes depend on it)."""
    graph = world_graph([ev("injure", target="P1", detail="left arm cut")])
    graph["scene"]["shots"][0]["events"].append(ev("injure", target="P1", detail="right leg broken"))
    runs = Runs(_doc(graph=graph))
    await _keep(runs)
    (_, sent), = runs.writes
    assert [p["key"] for p in sent] == ["cond:left arm cut", "cond:right leg broken"]  # both keyed, as built
    assert sent[0]["entryId"] == sent[1]["entryId"]
    assert [(e["key"], e["detail"]) for e in runs.ledger.values()] == [("cond:left arm cut", "left arm cut")]
    assert runs.added == [[sent[0]["entryId"]]]


# --- D-3: a transformation that fails writes nothing and only warns --------------------------------------------------------


def _broken(proposals):
    raise ValueError("a condition key needs condition text")


@pytest.mark.asyncio
async def test_a_failed_transformation_writes_no_ledger_entry_and_only_warns(world, monkeypatch, caplog):
    monkeypatch.setattr(handler.rc3_ledger, "storable_proposals", _broken)
    runs = Runs(_doc(EVENTS))
    with caplog.at_level(logging.DEBUG, logger=handler.__name__):
        await _keep(runs)  # never raises
    assert runs.writes == [] and runs.ledger == {}  # no ledger write at all: no v1 fallback, nothing partial
    (project, state), = runs.end_states
    assert project == "ep1" and state["cutJobId"] == "cut-1"  # the end state stays saved
    logged = [(r.levelno, r.getMessage(), r.exc_info[0] if r.exc_info else None)
              for r in caplog.records if r.name == handler.__name__ and r.levelno >= logging.WARNING]
    assert logged == [(logging.WARNING, WARNING, ValueError)]  # the existing generic WARNING, no new ERROR


@pytest.mark.asyncio
async def test_a_failed_transformation_leaves_the_cut_completed(monkeypatch, caplog):
    """Through the cut handler: the cut and its job complete exactly as before, the end state is kept, no ledger entry
    is written, and the one log is the generic warning (the REF episode's world proposal reaches the transformation)."""
    env = stamped_cut._env(monkeypatch, ref_doc(("S02_MEETING", s.ref_s02()), ("S03_WARNING", s.ref_s03())),
                           *stamped_cut.CARRY)
    monkeypatch.setattr(handler.get_settings(), "rc3_world_state_enabled", True)
    calls = []

    def broken(proposals):
        calls.append([p["attribute"] for p in proposals])
        raise ValueError("a condition key needs condition text")

    monkeypatch.setattr(handler.rc3_ledger, "storable_proposals", broken)
    result = await stamped_cut._cut(env, caplog)
    assert result["status"] == "completed"
    stamped_cut._completed(env)
    assert calls == [["outfit"]] and env.proposed == []
    assert stamped_cut._stored(env)["cutJobId"] == stamped_cut.JOB
    assert stamped_cut._warned(caplog)
    assert [r.getMessage() for r in caplog.records if r.name == handler.__name__ and r.levelno >= logging.ERROR] == []


@pytest.mark.asyncio
async def test_through_the_cut_handler_the_world_proposals_pass_the_transformation(monkeypatch, caplog, transformed):
    env = stamped_cut._env(monkeypatch, ref_doc(("S02_MEETING", s.ref_s02()), ("S03_WARNING", s.ref_s03())),
                           *stamped_cut.CARRY)
    monkeypatch.setattr(handler.get_settings(), "rc3_world_state_enabled", True)
    await stamped_cut._cut(env, caplog)
    stamped_cut._completed(env)
    (given,) = transformed
    (project, stored), = env.proposed
    assert [p["attribute"] for p in given] == ["outfit"] and stored is not given  # the transformation's own output
    assert project == "proj-1" and [(p["attribute"], p["key"], p["value"]) for p in stored] == [
        ("outfit", "outfit", "day clothes")]  # a non-condition proposal: unchanged


# --- the invariant: no world condition is stored on the legacy key --------------------------------------------------------


@pytest.mark.parametrize("events", [
    EVENTS,
    [ev("heal", target="P1")],
    [ev("injure")],  # no target: the actor is hurt
    [ev("injure", target="P1", detail="왼팔에 깊게 베인 상처가 있고 붕대를 감았으며 며칠 동안 움직이기 힘들다고 원작에 쓰여 있다 그리고 더 이어진다")],
    [ev("injure", target="P1", detail="."), ev("heal", target="P1"), ev("injure", target="P1", detail="burned hand")],
])
@pytest.mark.asyncio
async def test_no_world_condition_is_stored_on_the_legacy_key(world, events):
    runs = Runs(_doc(events))
    await _keep(runs)
    (_, stored), = runs.writes
    conditions = _conditions(stored)
    assert conditions and all(p["key"] != ss.LEGACY_CONDITION_KEY for p in conditions)
    for p in conditions:
        expected = (ss.UNRESOLVED_HEAL_KEY if p["cause"]["verb"] == "heal"
                    else ss.condition_key(ss.condition_text(p)))
        assert p["key"] == expected and (p["key"] == ss.UNRESOLVED_HEAL_KEY or ss.is_canonical_condition_key(p["key"]))
