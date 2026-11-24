"""RC4 SA-P4 N2-2b (owner decisions Q7-k, N2B-1 to N2B-3; compatibility C-1 to C-4): the review path reads each scene's
stored engine facts (``stateFacts``) and never recomputes them.

- ``facts_of``: a direction whose records carry no ``stateFacts`` is legacy (None, C-1). Otherwise every record with a
  staged graph carries valid facts and a record with no staging result carries none (C-2); ``{}`` and an ``id`` of None
  are valid, an empty list or any malformed fact is not. A snapshot that cannot be read in full is refused (409
  ``facts_invalid``), never repaired, re-derived or read as ``{}``.
- ``replay`` gives each walked scene exactly its own stored facts and keeps every record's snapshot; ``self_check``
  reproduces a facts direction, and reports a snapshot it cannot read instead of passing it.
- ``answer_item`` checks the snapshot right after the opening, before the answer and its reason; every replay uses it,
  and the written records keep it. ``accept_staged`` reproduces the derived fields (AS-13). A direction stripped of
  every snapshot is a state mismatch wherever the facts changed its state (C-3). The route refuses with 409
  ``facts_invalid`` and writes nothing, and answers with the staging gates off (C-4).
- E3d-3: ``verify`` verifies a facts direction, a snapshot it cannot read is unverified as ``facts_invalid``, and the
  scan lists it instead of aborting.

Every direction is staged by ``stage_scenes``' real v4 path with ledger facts over a W3 world state, with fake staging
calls. Offline and $0; Firestore is an in-memory fake."""

from __future__ import annotations

import ast
import asyncio
import copy
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_approvals as route
from app.core import rc3_continuity_calibration as cal
from app.core import rc3_derived, rc3_staging
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_review as rs
from app.core import rc3_state_v2 as v2
from scripts import rc4_continuity_calibrate as cli
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, graph, shot
from tests.test_rc3_staging_v4_chain import Calls, _bad_s03, _direction, _script
from tests.test_rc3_staging_v4_facts import WORLD, heal, reply, scene
from tests.test_rc3_state_review_accept import SOME, Story, _item, _zones
from tests.test_rc3_state_review_accept import _after as after_scene
from tests.test_rc3_state_review_accept import _answer as accept_answer
from tests.test_rc3_state_review_answers import (  # noqa: F401 - app_env is a fixture
    DIRECTION,
    RUN,
    T0,
    _request,
    _stored_answers,
    app_env,
)
from tests.test_rc3_state_review_answers import OWNER as ROUTE_OWNER

BACKEND = Path(__file__).resolve().parents[1]
ROOMS = s.load("bible_rooms.json")
PLACE = "L_HOST_STUDIO_APARTMENT"
REASON = "the inherited state is right here"
OWNER = {"uid": "owner-1", "role": "owner"}
IDS = {"projectId": "p", "runId": "r", "directionId": "d"}
GRAPH = {"scene": {"scene_id": "x"}}  # facts_of reads only whether a record has a staged graph
GOOD = {HOST: [{"id": "arm", "text": "left arm cut", "kind": "physical"}]}
FACT = {"id": "e", "text": "injured", "kind": "physical"}
MALFORMED = {
    "a list": [], "None": None, "a string": "injured", "an empty character ID": {"": [FACT]},
    "a non-string character ID": {7: [FACT]}, "an empty list": {HOST: []}, "a map for the list": {HOST: FACT},
    "a string for a fact": {HOST: ["injured"]}, "a fact with no kind": {HOST: [{"id": "e", "text": "injured"}]},
    "a fact with an extra key": {HOST: [{**FACT, "source": "ledger"}]}, "an integer id": {HOST: [{**FACT, "id": 3}]},
    "empty text": {HOST: [{**FACT, "text": ""}]}, "no text": {HOST: [{**FACT, "text": None}]},
    "a temporary kind": {HOST: [{**FACT, "kind": "temporary"}]}, "a missing kind value": {HOST: [{**FACT, "kind": None}]},
}


@pytest.fixture(autouse=True)
def registry(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()


def canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


async def _staged(scenes, replies, *, world=WORLD, ledger_facts=True, shapes=None, **v4):
    script = _script(*scenes)
    shapes = {**{sid: next(r for r in rs_ if isinstance(r, dict)) for sid, rs_ in replies.items()
                 if any(isinstance(r, dict) for r in rs_)}, **(shapes or {})}
    order = [x if isinstance(x, str) else x["scene_id"] for x in scenes]
    records = await rc3_staging.stage_scenes(
        script=script, direction=_direction(**{sid: shapes[sid] for sid in order if sid in shapes}), assets=[],
        paragraphs=[], call_pass=Calls(replies), with_time=True, world_state=world,
        v4=rc3_staging.V4Staging(rooms=ROOMS, ledger_facts=ledger_facts, **v4))
    return script, records, rs.state_chain(script, records), rs.script_beats(script)


def episode(scenes, replies, **kw):
    """``(script, records, chain, beats)`` of ``scenes`` staged with ledger facts over ``WORLD``."""
    return asyncio.run(_staged(scenes, replies, **kw))


def ref(**kw):
    return episode(("S02_MEETING", "S03_WARNING"), {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [s.ref_s03()]}, **kw)


def healed(**kw):
    """D9: S01 heals the host's arm, so S02's snapshot leaves it out; each scene's facts differ."""
    return episode((scene("S01"), scene("S02")), {"S01": [reply("S01", heal(HOST, "left arm cut"))],
                                                  "S02": [reply("S02")]}, **kw)


def review(**kw):
    """S02 accepted, S03 in review (an unmapped move whose repair call failed): a direction an owner answers."""
    script, records, chain, _beats = episode(("S02_MEETING", "S03_WARNING"), {
        "S02_MEETING": [s.ref_s02()], "S03_WARNING": [_bad_s03(), RuntimeError("repair failed")]}, **kw)
    doc = {"status": "ready", "direction": {"shots": []}, "directionDigest": "dd", "scriptDigest": "s1",
           "checkErrors": rs.state_codes(records), "stateValidationSummary": rs.summary(records), "stateChain": chain,
           "sceneGraphs": records, "createdAt": T0}
    return doc, {"script": script, "views": {"scriptDigest": "s1"}}


def open_items(doc, scene_id="S03_WARNING"):
    return [i for i in doc["sceneGraphs"][scene_id]["stateValidation"]["reviewItems"] if i["open"]]


def answer(doc, run, stored, item, kind="keep_inherited", *, reason=REASON, supersedes=None,
           at="2026-11-17T10:00:00+00:00"):
    return rs.answer_item(doc, scene_id=item["scene"], item_id=item["id"], answer=kind, reason=reason,
                          supersedes=supersedes, direction_digest="dd", beats=rs.script_beats(run["script"]),
                          script_current=True, replaced=False, stored_answers=stored, by=OWNER, at=at, ids=IDS)


def refused(call) -> tuple[str, int, str]:
    with pytest.raises(rs.StateReviewRefusedError) as raised:
        call()
    return raised.value.code, raised.value.status, str(raised.value)


def without_facts(records, *scene_ids):
    out = copy.deepcopy(records)
    for sid in scene_ids or list(out):
        out[sid].pop(rs.FACTS_KEY, None)
    return out


@pytest.fixture
def given(monkeypatch):
    """Every evaluation the engine makes: its scene and a copy of the facts it was given."""
    seen = []
    real = cal.enforce

    def spy(evaluate, scene_input, inherited, **kw):
        seen.append((scene_input["sceneId"], copy.deepcopy(kw.get("facts"))))
        return real(evaluate, scene_input, inherited, **kw)

    monkeypatch.setattr(cal, "enforce", spy)
    return seen


# --- facts_of: the snapshot read in full, or refused ----------------------------------------------------------------


def test_records_that_carry_no_facts_are_a_legacy_direction():
    _script_, records, _chain, _beats = ref(ledger_facts=False)
    assert not any(rs.FACTS_KEY in r for r in records.values())
    assert rs.facts_of(records) is None
    assert rs.facts_of({}) is None and rs.facts_of({"S1": {"graph": GRAPH}, "S2": {"graph": None}}) is None


def test_a_full_snapshot_gives_each_staged_scene_its_own_facts_as_copies_and_changes_nothing():
    _script_, records, _chain, _beats = healed()
    before = canon(records)
    out = rs.facts_of(records)
    assert out == {sid: records[sid][rs.FACTS_KEY] for sid in ("S01", "S02")} and out["S01"] != out["S02"]
    out["S01"][HOST].clear()
    assert canon(records) == before and records["S01"][rs.FACTS_KEY][HOST]


def test_no_facts_and_an_id_of_none_are_valid():
    facts = {HOST: [{"id": None, "text": "a scar", "kind": "permanent"}, {"id": "", "text": "injured",
                                                                            "kind": "physical"}]}
    records = {"S1": {"graph": GRAPH, rs.FACTS_KEY: {}}, "S2": {"graph": GRAPH, rs.FACTS_KEY: facts},
               "S3": {"graph": None, "error": "boom"}}
    assert rs.facts_of(records) == {"S1": {}, "S2": facts}


def test_a_staged_scene_with_no_facts_beside_one_with_them_is_refused():
    records = {"S1": {"graph": GRAPH, rs.FACTS_KEY: GOOD}, "S2": {"graph": GRAPH}}
    code, status, message = refused(lambda: rs.facts_of(records))
    assert (code, status) == ("facts_invalid", 409) and "scene S2" in message


@pytest.mark.parametrize("facts", [{}, GOOD])
def test_a_scene_with_no_staging_result_never_carries_facts(facts):
    records = {"S1": {"graph": GRAPH, rs.FACTS_KEY: GOOD}, "S2": {"graph": None, rs.FACTS_KEY: facts}}
    code, status, message = refused(lambda: rs.facts_of(records))
    assert (code, status) == ("facts_invalid", 409) and "scene S2" in message


@pytest.mark.parametrize("label", list(MALFORMED))
def test_a_malformed_snapshot_is_refused_never_read_in_part(label):
    records = {"S1": {"graph": GRAPH, rs.FACTS_KEY: GOOD}, "S2": {"graph": GRAPH, rs.FACTS_KEY: MALFORMED[label]}}
    code, status, message = refused(lambda: rs.facts_of(records))
    assert (code, status) == ("facts_invalid", 409) and "scene S2" in message


def test_scenes_the_engine_did_not_walk_keep_their_facts_and_reproduce():
    broken = s.ref_s03()
    broken["scene"]["entry"]["characters"] = "x"
    for staged in (episode(("S02_MEETING", "S03_WARNING"), {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [broken]}),
                   ref(unavailable=frozenset({PLACE}))):
        _script_, records, chain, beats = staged
        unwalked = [sid for sid, r in records.items() if rs._passthrough_of(r) in rs.UNWALKED]
        assert unwalked and all(records[sid][rs.FACTS_KEY] for sid in unwalked)
        assert rs.facts_of(records) == {sid: r[rs.FACTS_KEY] for sid, r in records.items()}
        assert rs.self_check(records, chain, beats) == []


# --- replay and the self-check ------------------------------------------------------------------------------------------


def test_replay_gives_each_scene_exactly_its_own_stored_facts(given):
    _script_, records, chain, beats = healed()
    given.clear()
    replayed = rs.replay(records, chain, beats)
    assert given == [(sid, records[sid][rs.FACTS_KEY]) for sid in ("S01", "S02")]
    assert rs.changed_scenes(records, replayed["records"]) == []
    stored = json.loads(json.dumps(records))  # as Firestore hands it back
    assert rs.self_check(stored, json.loads(json.dumps(chain)), beats) == []


def test_replay_keeps_every_record_s_snapshot_and_a_failed_scene_has_none():
    script, records, chain, beats = episode(("S02_MEETING", "S03_WARNING"), {
        "S02_MEETING": [s.ref_s02()], "S03_WARNING": [RuntimeError("boom")]}, shapes={"S03_WARNING": s.ref_s03()})
    assert rs.FACTS_KEY in records["S02_MEETING"] and rs.FACTS_KEY not in records["S03_WARNING"]
    out = rs.replay(records, chain, beats)["records"]
    assert {sid: r.get(rs.FACTS_KEY, "none") for sid, r in out.items()} == {
        sid: r.get(rs.FACTS_KEY, "none") for sid, r in records.items()}
    assert rs.self_check(records, chain, beats) == []


@pytest.mark.parametrize("tamper", ["swapped between the scenes", "a fact added", "a fact removed", "every fact removed"])
def test_a_tampered_snapshot_never_reproduces_silently(tamper):
    _script_, records, chain, beats = healed()
    bad = copy.deepcopy(records)
    first, second = bad["S01"][rs.FACTS_KEY], bad["S02"][rs.FACTS_KEY]
    if tamper == "swapped between the scenes":
        bad["S01"][rs.FACTS_KEY], bad["S02"][rs.FACTS_KEY] = second, first
    elif tamper == "a fact added":
        bad["S02"][rs.FACTS_KEY] = copy.deepcopy(first)
    elif tamper == "a fact removed":
        first[HOST] = [f for f in first[HOST] if f["id"] != "arm"]
    else:
        bad["S01"][rs.FACTS_KEY] = bad["S02"][rs.FACTS_KEY] = {}
    assert rs.self_check(bad, chain, beats) != []


def test_a_snapshot_that_cannot_be_read_is_a_self_check_problem_never_a_pass():
    _script_, records, chain, beats = ref()
    for bad in (without_facts(records, "S03_WARNING"),
                {**records, "S03_WARNING": {**records["S03_WARNING"], rs.FACTS_KEY: {HOST: []}}}):
        problems = rs.self_check(bad, chain, beats)
        assert len(problems) == 1 and problems[0].startswith("facts_invalid: ") and "S03_WARNING" in problems[0]


def test_c1_a_direction_staged_without_facts_replays_with_none(given):
    _script_, records, chain, beats = ref(ledger_facts=False)
    given.clear()
    assert rs.self_check(records, chain, beats) == []
    assert given == [("S02_MEETING", None), ("S03_WARNING", None)]


def test_c3_stripped_of_every_snapshot_a_direction_reproduces_only_where_its_facts_changed_nothing():
    _script_, records, chain, beats = ref()
    assert rs.self_check(without_facts(records), chain, beats) == ["S02_MEETING", "S03_WARNING"]
    _script_, empty, chain, beats = ref(world=[])
    assert all(r[rs.FACTS_KEY] == {} for r in empty.values())
    assert rs.self_check(without_facts(empty), chain, beats) == []


def test_the_review_module_never_reads_the_world_state_settings_or_the_fact_builder():
    tree = ast.parse((BACKEND / "app/core/rc3_state_review.py").read_text())
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) for alias in node.names}
    imported |= {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    imported |= {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    names |= {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    assert not imported & {"story_state", "app.core.story_state", "app.core.config", "get_settings", "settings"}
    assert not names & {"engine_facts", "story_state", "get_settings", "settings", "world_state", "resolve"}


# --- the owner's answer ---------------------------------------------------------------------------------------------


def test_keeping_an_item_keeps_every_snapshot_and_a_second_answer_succeeds():
    doc, run = review()
    first, second = open_items(doc)[:2]
    record, fields = answer(doc, run, [], first)
    assert {sid: r.get(rs.FACTS_KEY) for sid, r in fields["sceneGraphs"].items()} == {
        sid: r.get(rs.FACTS_KEY) for sid, r in doc["sceneGraphs"].items()}
    assert all(fields["sceneGraphs"][sid][rs.FACTS_KEY] for sid in fields["sceneGraphs"])
    after = {**doc, **copy.deepcopy(fields)}
    again, more = answer(after, run, [record], second, at="2026-11-17T10:00:01+00:00")
    assert again["itemId"] == second["id"]
    assert canon({sid: r[rs.FACTS_KEY] for sid, r in more["sceneGraphs"].items()}) == canon(
        {sid: r[rs.FACTS_KEY] for sid, r in doc["sceneGraphs"].items()})


@pytest.mark.parametrize("case", ["partial", "malformed", "a failed scene's facts"])
@pytest.mark.parametrize("call", [("keep_inherited", REASON), ("not_an_answer", ""), ("accept_staged", "short")])
def test_a_snapshot_that_cannot_be_read_is_refused_before_the_answer_and_its_reason(case, call):
    doc, run = review()
    bad = copy.deepcopy(doc)
    if case == "partial":
        bad["sceneGraphs"] = without_facts(doc["sceneGraphs"], "S02_MEETING")
    elif case == "malformed":
        bad["sceneGraphs"]["S02_MEETING"][rs.FACTS_KEY] = {HOST: [{"id": "e", "text": "x", "kind": "lasting"}]}
    else:
        bad["sceneGraphs"]["S09_GONE"] = {"graph": None, "error": "boom", rs.FACTS_KEY: {}}
    kind, reason = call
    code, status, _message = refused(lambda: answer(bad, run, [], open_items(doc)[0], kind, reason=reason))
    assert (code, status) == ("facts_invalid", 409)


def test_the_snapshot_is_read_after_the_enforcement_snapshot_and_the_opening():
    doc, run = review()
    bad = copy.deepcopy(doc)
    bad["sceneGraphs"] = without_facts(doc["sceneGraphs"], "S02_MEETING")
    item = open_items(doc)[0]
    assert refused(lambda: answer({**bad, rs.ENFORCEMENT_KEY: {"version": 1}}, run, [], item))[0] == "enforcement_invalid"
    assert refused(lambda: answer({**bad, rs.OPENING_KEY: {"exit": {}}}, run, [], item))[0] == "opening_invalid"


def test_c3_a_facts_direction_stripped_of_every_snapshot_is_a_state_mismatch():
    doc, run = review()
    stripped = {**doc, "sceneGraphs": without_facts(doc["sceneGraphs"])}
    with pytest.raises(rs.StateMismatchError, match="not reproduced"):
        answer(stripped, run, [], open_items(doc)[0])


def _zone_story() -> Story:
    """S02 (REF), then S03X and S04X staging the host in two other zones of its space, with ledger facts."""
    _za, zb, zc = _zones()
    s03 = graph("S03X", [char(HOST, zb)], [shot("SH030")])
    s04 = graph("S04X", [char(HOST, zc)], [shot("SH040")])
    staged = episode(("S02_MEETING", after_scene("S03X"), after_scene("S04X")),
                     {"S02_MEETING": [s.ref_s02()], "S03X": [s03, s03], "S04X": [s04, s04]})
    return Story(*staged, flags=SOME)


def test_accepting_a_staged_value_reproduces_and_recomputes_the_derived_fields_and_keeps_the_snapshots():
    story = _zone_story()
    assert all(r[rs.FACTS_KEY][HOST] for r in story.records.values())
    item = _item(story.doc, "S03X", "zone")
    record, fields = accept_answer(story, story.doc, [], item, "accept_staged")
    assert record["answer"] == "accept_staged"
    assert rs.changed_scenes(story.doc["sceneGraphs"], fields["sceneGraphs"]) == ["S03X", "S04X"]
    expected, _ = story.recompute(fields["sceneGraphs"])
    assert {k: fields[k] for k in rc3_derived.DERIVED_FIELDS if k in fields} == expected  # AS-13
    assert {sid: r[rs.FACTS_KEY] for sid, r in fields["sceneGraphs"].items()} == {
        sid: r[rs.FACTS_KEY] for sid, r in story.records.items()}
    after = {**story.doc, **fields}
    back, restored = accept_answer(story, after, [record], item, "keep_inherited", supersedes=record["answerId"])
    replayed = rs.replay(story.records, story.chain, story.beats, answers=[record, back], digest="dd")
    assert v2._canon(restored["sceneGraphs"]) == v2._canon(replayed["records"])  # a change of mind, exactly
    for name in rc3_derived.DERIVED_FIELDS:  # the derived fields the job stored, byte for byte
        assert restored.get(name) == story.doc.get(name), name


# --- the answer route ---------------------------------------------------------------------------------------------------


def _store(app_env, doc, run):  # noqa: F811
    app_env.db.docs[RUN] = copy.deepcopy(run)
    app_env.db.docs[DIRECTION] = copy.deepcopy(doc)


def test_the_route_refuses_an_unreadable_snapshot_with_409_facts_invalid_and_writes_nothing(app_env):  # noqa: F811
    doc, run = review()
    bad = {**doc, "sceneGraphs": without_facts(doc["sceneGraphs"], "S02_MEETING")}
    _store(app_env, bad, run)
    before = copy.deepcopy(app_env.db.docs)
    with pytest.raises(HTTPException) as raised:
        asyncio.run(route.answer_rc3_state_review(_request(open_items(doc)[0]), ROUTE_OWNER))
    assert raised.value.status_code == 409 and raised.value.detail["code"] == "facts_invalid"
    assert app_env.db.docs == before and _stored_answers(app_env.db) == []


def test_c4_the_route_answers_on_the_stored_snapshot_with_the_staging_gates_off(app_env, monkeypatch):  # noqa: F811
    for name in ("rc3_carry_forward_enabled", "rc3_world_state_enabled"):
        monkeypatch.setattr(route.get_settings(), name, False)
    doc, run = review()
    _store(app_env, doc, run)
    out = asyncio.run(route.answer_rc3_state_review(_request(open_items(doc)[0]), ROUTE_OWNER))
    stored = app_env.db.docs[DIRECTION]
    assert out["item"]["answer"]["answerId"] == out["answer"]["answerId"] and len(_stored_answers(app_env.db)) == 1
    assert {sid: r.get(rs.FACTS_KEY) for sid, r in stored["sceneGraphs"].items()} == {
        sid: r.get(rs.FACTS_KEY) for sid, r in doc["sceneGraphs"].items()}


# --- E3d-3: the calibration script --------------------------------------------------------------------------------------


def _answered(**kw):
    doc, run = review(**kw)
    record, fields = answer(doc, run, [], open_items(doc)[0])
    return {**doc, **copy.deepcopy(fields)}, run, [record]


def test_e3d3_an_answered_facts_direction_verifies():
    doc, run, answers = _answered()
    assert all(rs.FACTS_KEY in r for r in doc["sceneGraphs"].values())
    assert cli.verify(doc, run, answers) is None


@pytest.mark.parametrize("case", ["partial", "malformed"])
def test_e3d3_a_snapshot_that_cannot_be_read_is_unverified_as_facts_invalid(case):
    doc, run, answers = _answered()
    bad = copy.deepcopy(doc)
    if case == "partial":
        bad["sceneGraphs"] = without_facts(doc["sceneGraphs"], "S03_WARNING")
    else:
        bad["sceneGraphs"]["S03_WARNING"][rs.FACTS_KEY] = {VISITOR: [{"id": 1, "text": "blind", "kind": "permanent"}]}
    assert cli.verify(bad, run, answers) == "facts_invalid"


def test_e3d3_a_legacy_direction_verifies_as_before_and_a_stripped_one_is_not_reproduced():
    doc, run, answers = _answered(ledger_facts=False)
    assert not any(rs.FACTS_KEY in r for r in doc["sceneGraphs"].values())
    assert cli.verify(doc, run, answers) is None
    doc, run, answers = _answered()
    assert cli.verify({**doc, "sceneGraphs": without_facts(doc["sceneGraphs"])}, run, answers) == "not_reproduced"


class _Runs:
    """The calibration scan's reads: the v4 directions, their run and their stored answers."""

    def __init__(self, rows, run, answers):
        self.rows, self.run, self.answers = rows, run, answers

    async def iter_v4_directions(self, project):
        return copy.deepcopy(self.rows)

    async def get_run(self, project_id, run_id):
        return copy.deepcopy(self.run)

    def direction_ref(self, project_id, run_id, direction_id):
        async def stream():
            for value in self.answers[direction_id]:
                yield SimpleNamespace(to_dict=lambda value=value: copy.deepcopy(value))

        return SimpleNamespace(collection=lambda name: SimpleNamespace(stream=stream))


def test_e3d3_the_scan_lists_an_unreadable_snapshot_as_unverified_and_carries_on():
    story = _zone_story()
    item = _item(story.doc, "S03X", "zone")
    record, fields = accept_answer(story, story.doc, [], item, "keep_inherited")
    doc = {**story.doc, **copy.deepcopy(fields)}
    assert cli.candidate_labels(doc, "p", "r", "d1", "sandbox")
    bad = {**doc, "sceneGraphs": without_facts(doc["sceneGraphs"], "S04X")}
    runs = _Runs([("p", "r", "d1", doc), ("p", "r", "d2", bad)], story.run, {"d1": [record], "d2": [record]})
    out = asyncio.run(cli.scan(runs, None, "sandbox"))
    assert (out["scanned"], out["verified"], out["without"]) == (2, 1, 0)
    assert out["unverified"] == [("projects/p/rc3Runs/r/directions/d2", "facts_invalid")]
    assert out["labels"] and all(label["directionId"] == "d1" for label in out["labels"])
