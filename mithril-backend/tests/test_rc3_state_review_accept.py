"""RC4 SA-P4 P4-D-4c: accepting a staged value (``rc3_state_review.answer_item`` with a ``Derivation``). Pure: no I/O.

Owner decisions AS-1 to AS-19 and R1-R6:
- **AS-17.** An accept, and any answer that supersedes one, takes the full path; a change of mind restores the state and
  the derived fields exactly. Every other answer keeps the D-3 path (``test_rc3_state_review_d3_golden``).
- **AS-18.** A permanent condition, or one of unknown kind, is never accepted (422 ``permanent_not_supported``).
- **AS-19.** A stale accept stays staged (the engine still applies its owner's staged value) but is no longer valid: its
  item reopens and blocks approval until answered again.
- **AS-2, AS-7, R5.** Only the answered scene and the scenes after it change; an unwalked later scene refuses
  (``rerun_required``); an answer that leads to a never-acceptable state anywhere in the replay refuses
  (``impossible_state``).
- **AS-10, AS-13, AS-14, AS-15.** The stored fingerprint and the fresh one must agree, and the stored derived fields
  must be what the fresh inputs give for the stored state; the derived fields are recomputed.
- **R4.** Over a whole direction job: the stored fields are recomputed exactly, an accept recomputes them, and a change
  of mind gives the job's own fields back byte for byte.

Offline and $0; synthetic fixtures only.
"""

from __future__ import annotations

import asyncio
import copy
import json
from typing import Any

import pytest

from app.core import rc3_derived
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_review as rs
from app.core import rc3_state_v2 as v2
from app.services import rc3_derived_inputs as inputs_
from tests import rc4_e1_support as s
from tests import test_rc3_derived_golden as golden
from tests.rc4_e1_support import HOST, char, ev, graph, shot
from tests.test_rc3_state_review import CHAINS, _episode, _scenario

PLACE = "L_HOST_STUDIO_APARTMENT"
DIGEST = "dd"
OWNER = {"uid": "owner-1", "role": "owner"}
REASON = "the owner's own reason"
ASSETS = [{"asset_id": f"CHAR:{HOST}", "kind": "character", "entity_ref": HOST}]
CLOCK = iter(f"2026-11-16T13:{m:02d}:{x:02d}+00:00" for m in range(60) for x in range(60))
OFF = {**dict.fromkeys(rc3_derived.FLAGS, False), "rc3_entity_registry_mode": "off"}
# The derived fields that read the verified state, over a world state of no earlier facts.
SOME = {**OFF, "rc3_world_state_enabled": True, "rc3_state_refs_enabled": True, "rc3_sound_bed_enabled": True,
        "rc3_identity_assets_enabled": True}


@pytest.fixture(autouse=True)
def registry(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()


def _after(sid: str, refs=("P1",)) -> dict[str, Any]:
    return {"scene_id": sid, "location_ref": PLACE, "time_context": "직후",
            "beats": [{"beat_id": f"{sid}_B1", "kind": "action", "text": "a beat", "actor_refs": [HOST],
                       "source_refs": list(refs)}]}


def _zones() -> tuple[str, str, str]:
    exit02 = s.ref_episode()["scenes"][0]["effectiveExit"]
    room = s.room()
    za = exit02["characters"][HOST]["zone"]
    same = [z for z in room["zones"] if z != za and v2.space_of(room, z) == v2.space_of(room, za)]
    return za, same[0], same[1]


def _statuses(flags: dict[str, Any]) -> dict[str, str]:
    world = flags["rc3_world_state_enabled"]
    on = {"worldState": world,
          "sceneWorld": flags["rc3_timeline_state_enabled"] and flags["rc3_story_timeline_enabled"],
          "abilities": world and flags["rc3_abilities_enabled"], "relations": world and flags["rc3_relationships_enabled"],
          "ledgerFacts": flags["rc3_carry_forward_enabled"],
          "ledgerFactsShadow": flags["rc3_carry_forward_enabled"] and flags["rc3_entity_registry_mode"] == "shadow"}
    return {name: rc3_derived.OK if on.get(name, True) else rc3_derived.OFF for name in rc3_derived.INPUTS}


class Story:
    """A staged v4 episode as a direction: its records, chain, derived fields and fingerprint, and the derivation an
    answer path would build from fresh reads of the same inputs."""

    def __init__(self, script, records, chain, beats, flags=OFF, inputs=None):
        self.script, self.records, self.chain, self.beats, self.flags = script, records, chain, beats, flags
        self.run = {"script": script}
        self.direction = {"shots": [{**x, "scene_id": sid, "asset_ids": [a["asset_id"] for a in ASSETS]}
                                    for sid in records if (records[sid] or {}).get("graph")
                                    for x in sg._scene(records[sid]["graph"])["shots"]]}
        self.inputs = {"worldState": [] if flags["rc3_world_state_enabled"] else None, **(inputs or {})}
        fields, left_out = self.recompute(records)
        assert left_out == []
        self.doc = {"status": "ready", "direction": self.direction, "directionDigest": DIGEST, "scriptDigest": "s1",
                    "checkErrors": rs.state_codes(records), "stateValidationSummary": rs.summary(records),
                    "stateChain": chain, "sceneGraphs": records, **fields,
                    "derivedInputs": self.fingerprint(fields)}

    def recompute(self, records):
        return rc3_derived.derive(run=self.run, direction=self.direction, graphs=records, assets=ASSETS,
                                  inputs=self.inputs, flags=self.flags)

    def fingerprint(self, fields=None, **changes):
        values = {"worldState": self.inputs.get("worldState"), "assets": ASSETS, "script": self.script,
                  "timelineOverrides": None, "timelineAnchors": None}
        statuses = _statuses(self.flags)
        for name, value in changes.items():
            if value in (rc3_derived.FAILED, rc3_derived.OFF):
                statuses[name] = value
            else:
                values[name] = value
        return rc3_derived.derived_inputs(values, statuses, self.flags, fields or {})

    def derivation(self, **changes) -> rs.Derivation:
        return rs.Derivation(self.fingerprint(**changes), self.recompute)


def _items(doc, sid):
    return doc["sceneGraphs"][sid]["stateValidation"]["reviewItems"]


def _item(doc, sid, attribute=None, rule=None, kind=None):
    return next(i for i in _items(doc, sid) if (attribute is None or i["attribute"] == attribute)
                and (rule is None or rule in i["rules"]) and (kind is None or i["kind"] == kind))


def _answer(story, doc, stored, it, answer, *, supersedes=None, derived="fresh"):
    derivation = story.derivation() if derived == "fresh" else derived
    return rs.answer_item(doc, scene_id=it["scene"], item_id=it["id"], answer=answer, reason=REASON,
                          supersedes=supersedes, direction_digest=DIGEST, beats=story.beats, script_current=True,
                          replaced=False, stored_answers=stored, by=OWNER, at=next(CLOCK), ids={}, derived=derivation)


def _zone(doc, sid):
    return doc["sceneGraphs"][sid]["stateValidation"]["effectiveExit"]["characters"][HOST]["zone"]


async def _story(scenes, replies, flags=OFF) -> Story:
    return Story(*(await _episode(scenes, replies)), flags=flags)


def _zone_story(flags=OFF) -> Story:
    """S02 (REF), then S03X and S04X staging the host in two other zones of the same space: a zone item each."""
    _za, zb, zc = _zones()
    s03 = graph("S03X", [char(HOST, zb)], [shot("SH030")])
    s04 = graph("S04X", [char(HOST, zc)], [shot("SH040")])
    return asyncio.run(_story(("S02_MEETING", _after("S03X"), _after("S04X")),
                              {"S02_MEETING": [s.ref_s02()], "S03X": [s03, s03], "S04X": [s04, s04]}, flags))


def _refused(call) -> tuple[str, int]:
    with pytest.raises(rs.StateReviewRefusedError) as refused:
        call()
    return refused.value.code, refused.value.status


# --- AS-17: an accept, and a change of mind ---------------------------------------------------------------------------


def test_an_accept_changes_its_scene_and_the_scenes_after_it_and_recomputes_the_derived_fields():
    story = _zone_story(SOME)
    za, zb, _zc = _zones()
    item = _item(story.doc, "S03X", "zone")
    record, fields = _answer(story, story.doc, [], item, "accept_staged")
    assert record["answer"] == "accept_staged" and record["provenance"] == "reblock"
    assert rs.changed_scenes(story.doc["sceneGraphs"], fields["sceneGraphs"]) == ["S03X", "S04X"]
    after = {**story.doc, **fields}
    assert (_zone(story.doc, "S03X"), _zone(after, "S03X")) == (za, zb)
    assert not _item(after, "S03X", "zone")["open"]
    expected, _ = story.recompute(fields["sceneGraphs"])
    assert {k: fields[k] for k in rc3_derived.DERIVED_FIELDS if k in fields} == expected
    assert fields["checkErrors"] == rs.check_errors(story.doc["checkErrors"], fields["sceneGraphs"])
    assert set(fields) == {"sceneGraphs", "checkErrors", "stateValidationSummary", *expected}


@pytest.mark.parametrize("answer", ["keep_inherited", "restage"])
def test_a_change_of_mind_about_an_accept_restores_the_state_and_the_derived_fields_exactly(answer):
    story = _zone_story(SOME)
    item = _item(story.doc, "S03X", "zone")
    accepted, fields = _answer(story, story.doc, [], item, "accept_staged")
    after = {**story.doc, **fields}
    back, restored = _answer(story, after, [accepted], item, answer, supersedes=accepted["answerId"])
    assert back["supersedes"] == accepted["answerId"]
    replayed = rs.replay(story.records, story.chain, story.beats, answers=[accepted, back], digest=DIGEST)
    assert v2._canon(restored["sceneGraphs"]) == v2._canon(replayed["records"])
    for name in rc3_derived.DERIVED_FIELDS:  # the derived fields the job stored, byte for byte
        assert (name in restored) == (name in story.doc) and restored.get(name) == story.doc.get(name), name
    assert _item({**after, **restored}, "S03X", "zone")["open"] is (answer == "restage")


def test_without_derived_inputs_an_accept_stays_unsupported_and_a_change_of_mind_is_unavailable():
    story = _zone_story()
    item = _item(story.doc, "S03X", "zone")
    assert _refused(lambda: _answer(story, story.doc, [], item, "accept_staged", derived=None)) == (
        "answer_not_supported", 422)
    accepted, fields = _answer(story, story.doc, [], item, "accept_staged")
    after = {**story.doc, **fields}
    assert _refused(lambda: _answer(story, after, [accepted], item, "keep_inherited", supersedes=accepted["answerId"],
                                    derived=None)) == ("inputs_unavailable", 409)


def test_an_answer_that_supersedes_no_accept_keeps_the_d3_path(monkeypatch):
    story = _zone_story()
    accepted, fields = _answer(story, story.doc, [], _item(story.doc, "S03X", "zone"), "accept_staged")
    after = {**story.doc, **fields}
    calls = []
    real = rs._changes_state
    monkeypatch.setattr(rs, "_changes_state", lambda *a, **k: calls.append(1) or real(*a, **k))
    _record, kept = _answer(story, after, [accepted], _item(after, "S04X", "zone"), "keep_inherited", derived=None)
    assert calls == [] and rs.changed_scenes(after["sceneGraphs"], kept["sceneGraphs"]) == ["S04X"]
    assert set(kept) == {"sceneGraphs", "checkErrors", "stateValidationSummary"}  # D-3: no derived field is rewritten


# --- AS-19: a stale accept stays staged, but no longer valid ------------------------------------------------------------


def test_a_stale_accept_stays_staged_reopens_its_item_and_blocks_until_answered_again():
    story = _zone_story()
    za, zb, zc = _zones()
    s04 = _item(story.doc, "S04X", "zone")
    accept04, fields = _answer(story, story.doc, [], s04, "accept_staged")
    doc = {**story.doc, **fields}
    assert _zone(doc, "S04X") == zc and not _item(doc, "S04X", "zone")["open"]
    assert "STATE_REVIEW:S04X:CT23" not in doc["checkErrors"]  # the zone item's own code (CT23)
    accept03, fields = _answer(story, doc, [accept04], _item(doc, "S03X", "zone"), "accept_staged")
    report = rs.answer_report(doc, fields)
    doc = {**doc, **fields}
    stale = _item(doc, "S04X", "zone")
    assert stale["answer"]["stale"] and stale["open"] and stale["inherited"] == zb
    assert _zone(doc, "S04X") == zc  # still staged: the engine applies its owner's staged value
    assert doc["sceneGraphs"]["S04X"]["stateValidation"]["status"] == "review"
    assert "STATE_REVIEW:S04X:CT23" in doc["checkErrors"]  # normal approval is blocked again
    entry = {"sceneId": "S04X", "itemId": s04["id"], "answerId": accept04["answerId"]}
    assert entry in doc["stateValidationSummary"]["staleAnswers"] and entry in report["staleAnswers"]
    assert report["changedScenes"] == ["S03X", "S04X"]
    assert {"sceneId": "S04X", "itemId": s04["id"], "rules": stale["rules"]} in report["newItems"]
    stored = [accept04, accept03]
    kept, back = _answer(story, doc, stored, stale, "keep_inherited", supersedes=accept04["answerId"])
    assert _zone({**doc, **back}, "S04X") == zb and not _item({**doc, **back}, "S04X", "zone")["open"]
    assert "STATE_REVIEW:S04X:CT23" not in back["checkErrors"]
    again, fresh = _answer(story, doc, stored, stale, "accept_staged", supersedes=accept04["answerId"])
    assert _zone({**doc, **fresh}, "S04X") == zc and not _item({**doc, **fresh}, "S04X", "zone")["open"]
    assert "STATE_REVIEW:S04X:CT23" not in fresh["checkErrors"]


# --- AS-18: never a permanent condition ---------------------------------------------------------------------------------


def _condition_story(conditions, first=None) -> Story:
    """S03C staging the host with ``conditions``, after S02 (REF) or after ``first``."""
    za, _zb, _zc = _zones()
    s03 = graph("S03C", [char(HOST, za, conditions=conditions)], [shot("SH030")])
    if first is None:
        order, replies = ("S02_MEETING", _after("S03C")), {"S02_MEETING": [s.ref_s02()], "S03C": [s03, s03]}
    else:
        sid = first["scene"]["scene_id"]
        order, replies = (_after(sid), _after("S03C")), {sid: [first, first], "S03C": [s03, s03]}
    return asyncio.run(_story(order, replies))


@pytest.mark.parametrize(("label", "conditions", "rule"), [
    ("new permanent, no evidence", [{"text": "missing finger", "kind": "permanent"}], "PERMANENT_WITHOUT_EVIDENCE"),
    ("kind missing", [{"text": "a limp"}], "CONDITION_KIND_MISSING"),
])
def test_a_permanent_condition_or_one_of_unknown_kind_is_never_accepted(label, conditions, rule):
    story = _condition_story(conditions)
    item = _item(story.doc, "S03C", rule=rule)
    assert "accept_staged" in item["answers"] and rs.permanent(item)
    assert _refused(lambda: _answer(story, story.doc, [], item, "accept_staged")) == ("permanent_not_supported", 422)
    for answer in ("keep_inherited", "restage"):  # still answered on the D-3 path
        assert _answer(story, story.doc, [], item, answer)[0]["answer"] == answer


def _dropped_permanent_item() -> dict[str, Any]:
    """The engine's own item for a permanent condition that staging drops (G-1): it offers ``accept_staged``."""
    za, _zb, _zc = _zones()
    base = {"room": s.room(), "beats": None}
    first = graph("S1", [char(HOST, za, conditions=[{"text": "scar", "kind": "permanent"}])], [shot("SH1")])
    exit1 = v2.evaluate_scene({**base, "sceneId": "S1", "graph": first, "release": "all", "decisionContinuous": False},
                              None, facts={HOST: [{"id": "f1", "text": "scar", "kind": "permanent"}]})["effectiveExit"]
    second = graph("S2", [char(HOST, za)], [shot("SH2")])
    result = v2.evaluate_scene({**base, "sceneId": "S2", "graph": second, "release": "none",
                                "decisionContinuous": True}, exit1)
    return next(i for i in result["reviewItems"] if i["attribute"] == "condition:scar")


def test_a_permanent_condition_dropped_by_staging_is_never_accepted():
    """G-1: the engine itself would accept the departure and drop the scar. The v4 path cannot carry a permanent
    condition today (no ledger facts, B9; no opening, B10), so the item stands in a stored record here, with the
    engine's own shape; the refusal comes before anything is replayed."""
    dropped = _dropped_permanent_item()
    assert dropped["inherited"]["kind"] == "permanent" and dropped.get("conditionKind") is None
    assert "accept_staged" in dropped["answers"] and rs.permanent(dropped)
    story = _zone_story()
    doc = copy.deepcopy(story.doc)
    item = _item(doc, "S03X", "zone")
    item.update({k: copy.deepcopy(dropped[k]) for k in ("attribute", "rules", "inherited", "staged", "answers")})
    assert _refused(lambda: _answer(story, doc, [], item, "accept_staged")) == ("permanent_not_supported", 422)


def test_a_physical_condition_is_accepted_with_the_owner_s_provenance():
    story = _condition_story([{"text": "cut lip", "kind": "physical"}])
    item = _item(story.doc, "S03C", rule="PHYSICAL_WITHOUT_EVIDENCE")
    assert not rs.permanent(item)
    record, fields = _answer(story, story.doc, [], item, "accept_staged")
    assert record["mechanism"] == "owner_provenance" and record["ledgerEntryId"] is None
    exit_ = fields["sceneGraphs"]["S03C"]["stateValidation"]["effectiveExit"]["characters"][HOST]["conditions"]
    assert [c["text"] for c in exit_] == ["cut lip"]


def test_the_permanence_rule_on_the_engine_s_own_items():
    facts = {HOST: [{"id": "f1", "text": "scar", "kind": "permanent"}]}
    za, _zb, _zc = _zones()
    base = {"room": s.room(), "beats": None}
    first = graph("S1", [char(HOST, za, conditions=[{"text": "scar", "kind": "permanent"}])], [shot("SH1")])
    exit1 = v2.evaluate_scene({**base, "sceneId": "S1", "graph": first, "release": "all",
                               "decisionContinuous": False}, None, facts=facts)["effectiveExit"]
    seen = {}
    for label, conditions in {"dropped": [], "kept with a cut lip": [{"text": "scar", "kind": "permanent"},
                                                                     {"text": "cut lip", "kind": "physical"}]}.items():
        second = graph("S2", [char(HOST, za, conditions=conditions)], [shot("SH2")])
        result = v2.evaluate_scene({**base, "sceneId": "S2", "graph": second, "release": "none",
                                    "decisionContinuous": True}, exit1)
        seen.update({(label, i["attribute"]): rs.permanent(i) for i in result["reviewItems"]})
    assert seen == {("dropped", "condition:scar"): True, ("kept with a cut lip", "condition:cut lip"): False}
    assert rs.permanent({"attribute": "zone", "inherited": {"kind": "permanent"}}) is False
    assert rs.permanent({"attribute": "condition", "staged": [{"kind": "permanent"}]}) is True
    # Each of AS-18's four conditions holds on its own (the engine sets the first two together).
    assert rs.permanent({"attribute": "condition", "conditionKind": "permanent", "rules": []}) is True
    assert rs.permanent({"attribute": "condition", "rules": ["PERMANENT_WITHOUT_EVIDENCE"]}) is True
    assert rs.permanent({"attribute": "condition", "rules": ["CONDITION_KIND_MISSING"]}) is True
    assert rs.permanent({"attribute": "condition:x", "inherited": {"kind": "permanent"}, "rules": []}) is True
    assert rs.permanent({"attribute": "condition", "conditionKind": "physical",
                         "rules": ["PHYSICAL_WITHOUT_EVIDENCE"]}) is False


# --- AS-2, AS-7, R5 -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", list(CHAINS))
def test_downstream_follows_the_chain_staging_used(name):
    _script, records, chain, _beats = asyncio.run(_scenario(name))
    for link in chain:
        expected = set()
        frontier = [link["sceneId"]]
        while frontier:
            sid = frontier.pop()
            kids = {x["sceneId"] for x in chain if x.get("inheritsFrom") == sid}
            frontier += list(kids - expected)
            expected |= kids
        assert rs.downstream(chain, link["sceneId"]) == expected
    assert rs.downstream(chain, "no-such-scene") == set()
    if name == "dream, main, dream (K-1)":
        assert rs.downstream(chain, "S01_DREAM") == set()  # a block resets: the main scene is not after it


def test_an_answer_that_would_change_a_scene_outside_its_chain_is_a_mismatch(monkeypatch):
    story = _zone_story()
    real, calls = rs.replay, []

    def replay(*a, **k):
        out = real(*a, **k)
        calls.append(1)
        if len(calls) == 2:
            out["records"]["S02_MEETING"]["stateValidation"]["status"] = "review"
        return out

    monkeypatch.setattr(rs, "replay", replay)
    with pytest.raises(rs.StateMismatchError, match="outside its chain"):
        _answer(story, story.doc, [], _item(story.doc, "S03X", "zone"), "accept_staged")


def test_an_item_that_does_not_take_the_accept_is_a_mismatch(monkeypatch):
    story = _zone_story()
    real, calls = rs.replay, []

    def replay(*a, **k):
        out = real(*a, **k)
        calls.append(1)
        if len(calls) == 2:
            for i in out["records"]["S03X"]["stateValidation"]["reviewItems"]:
                i["answer"] = None
        return out

    monkeypatch.setattr(rs, "replay", replay)
    with pytest.raises(rs.StateMismatchError, match="did not take the answer"):
        _answer(story, story.doc, [], _item(story.doc, "S03X", "zone"), "accept_staged")


def test_an_unwalked_scene_after_the_answer_refuses_as_a_rerun():
    _za, zb, zc = _zones()
    s03 = graph("S03X", [char(HOST, zb)], [shot("SH030")])
    broken = graph("S04B", [char(HOST, zc)], [shot("SH042")])
    broken["scene"]["entry"]["characters"] = "x"
    story = asyncio.run(_story(("S02_MEETING", _after("S03X"), _after("S04B")),
                               {"S02_MEETING": [s.ref_s02()], "S03X": [s03, s03], "S04B": [broken, broken]}))
    assert rs._passthrough_of(story.records["S04B"]) == "ENGINE_ERROR"
    item = _item(story.doc, "S03X", "zone")
    code, status = _refused(lambda: _answer(story, story.doc, [], item, "accept_staged"))
    assert (code, status) == ("rerun_required", 409)
    with pytest.raises(rs.UnwalkedChangedError, match="S04B: a scene the engine did not walk") as raised:
        rs.replay(story.records, story.chain, story.beats,
                  answers=[v2.build_answer_record(item, "accept_staged", reason=REASON, by=OWNER, at="t",
                                                  direction_digest=DIGEST)], digest=DIGEST)
    assert isinstance(raised.value, rs.StateMismatchError)  # every existing handler still sees a mismatch


def _bag_story() -> Story:
    za, _zb, _zc = _zones()
    s03 = graph("S03P", [char(HOST, za)], [shot("SH031")])  # staging leaves the host's things out: prop departures
    s04 = graph("S04P", [char(HOST, za)], [shot("SH041", [ev("put_down", HOST, target="p_host_bag", refs=["P1"])])])
    return asyncio.run(_story(("S02_MEETING", _after("S03P"), _after("S04P")),
                              {"S02_MEETING": [s.ref_s02()], "S03P": [s03, s03], "S04P": [s04, s04]}))


def test_an_accept_that_leads_to_an_impossible_state_later_in_the_chain_is_refused():
    story = _bag_story()
    bag = next(i for i in _items(story.doc, "S03P") if i["entity"] == "p_host_bag")
    assert not any(set(i["rules"]) & v2.NOT_ACCEPTABLE for i in _items(story.doc, "S04P"))
    with pytest.raises(rs.StateReviewRefusedError) as refused:
        _answer(story, story.doc, [], bag, "accept_staged")
    assert (refused.value.code, refused.value.status) == ("impossible_state", 409)
    assert "S04P:UNKNOWN_ENTITY" in str(refused.value)
    phone = next(i for i in _items(story.doc, "S03P") if i["entity"] == "I_HOST_PHONE")
    assert _answer(story, story.doc, [], phone, "accept_staged")[0]["answer"] == "accept_staged"  # nothing impossible


def test_impossible_counts_rules_and_unwalked_scenes_that_appear():
    story = _bag_story()
    bag = next(i for i in _items(story.doc, "S03P") if i["entity"] == "p_host_bag")
    after = rs.replay(story.records, story.chain, story.beats, answers=[v2.build_answer_record(
        bag, "accept_staged", reason=REASON, by=OWNER, at="t", direction_digest=DIGEST)], digest=DIGEST)["records"]
    assert rs.impossible(story.records, after, {"S03P", "S04P"}) == ["S04P:UNKNOWN_ENTITY"]
    assert rs.impossible(after, after, {"S03P", "S04P"}) == []  # what was already there is not new
    assert rs.impossible(story.records, after, {"S03P"}) == []  # only the scenes it is asked about


# --- AS-10, AS-13, AS-14, AS-15: the fingerprint and the derived fields -----------------------------------------------


@pytest.mark.parametrize(("case", "code"), [
    ("no fingerprint", "derived_inputs_missing"),
    ("an unknown version", "derived_inputs_missing"),
    ("a failed read at staging", "derived_inputs_failed"),
    ("a failed read now", "inputs_unavailable"),
    ("a changed input", "inputs_changed"),
    ("changed settings", "inputs_changed"),
    ("a stored field changed", "derived_mismatch"),
    ("a stored field missing", "derived_mismatch"),
    ("the stored state not reproduced", "derived_mismatch"),
    ("a field left out after the answer", "derived_unavailable"),
    ("a field gone after the answer", "derived_mismatch"),
])
def test_every_fingerprint_and_derived_field_refusal(case, code):
    story = _zone_story(SOME)
    doc, derivation = copy.deepcopy(story.doc), story.derivation()
    if case == "no fingerprint":
        del doc["derivedInputs"]
    elif case == "an unknown version":
        doc["derivedInputs"]["version"] = 2
    elif case == "a failed read at staging":
        doc["derivedInputs"]["inputs"]["worldState"] = {"status": rc3_derived.FAILED, "sha256": None}
    elif case == "a failed read now":
        derivation = story.derivation(worldState=rc3_derived.FAILED)
    elif case == "a changed input":
        derivation = story.derivation(script={"scenes": []})
    elif case == "changed settings":
        derivation = rs.Derivation({**story.fingerprint(), "settings": {**SOME, "rc3_sound_bed_enabled": False}},
                                   story.recompute)
    elif case == "a stored field changed":
        doc["soundPlan"] = {"scenes": []}
    elif case == "a stored field missing":
        del doc["soundPlan"]
    elif case == "the stored state not reproduced":
        derivation = rs.Derivation(story.fingerprint(), lambda records: ({}, []))
    else:
        calls = []

        def recompute(records):
            fields, left_out = story.recompute(records)
            calls.append(1)
            if len(calls) == 2:
                if case == "a field left out after the answer":
                    return {k: v for k, v in fields.items() if k != "soundPlan"}, ["soundPlan"]
                return {k: v for k, v in fields.items() if k != "soundPlan"}, []
            return fields, left_out

        derivation = rs.Derivation(story.fingerprint(), recompute)
    item = _item(doc, "S03X", "zone")
    with pytest.raises(rs.StateReviewRefusedError) as refused:
        _answer(story, doc, [], item, "accept_staged", derived=derivation)
    assert (refused.value.code, refused.value.status) == (code, 409)
    if case == "a changed input":
        assert str(refused.value).endswith("script")  # names only, never values
    if case == "changed settings":
        assert str(refused.value).endswith("settings")


def test_fingerprint_drift_names_what_differs():
    story = _zone_story(SOME)
    stored = story.doc["derivedInputs"]
    assert rs.fingerprint_drift(stored, story.fingerprint()) == ([], [])
    assert rs.fingerprint_drift(stored, story.fingerprint(worldState=rc3_derived.FAILED)) == (["worldState"], [])
    assert rs.fingerprint_drift(stored, story.fingerprint(assets=[])) == ([], ["assets"])
    assert rs.fingerprint_drift(stored, {**story.fingerprint(), "version": 2}) == ([], ["version"])
    assert rs.fingerprint_drift(stored, None) == ([], sorted(rc3_derived.INPUTS) + ["settings", "version"])


def _event_story() -> Story:
    """S03E with two changes staging cannot source: an outfit change (no source at all) and an injury (a paragraph of
    another scene), then a later shot."""
    za, _zb, _zc = _zones()
    s03 = graph("S03E", [char(HOST, za)], [shot("SH033", [ev("change_outfit", HOST, outfit="a red scarf", refs=[]),
                                                          ev("injure", HOST, target=HOST, detail="cut hand",
                                                             refs=["P9"])]), shot("SH034")])
    return asyncio.run(_story(("S02_MEETING", _after("S03E")), {"S02_MEETING": [s.ref_s02()], "S03E": [s03, s03]},
                              SOME))


# An accepted outfit change produces a lasting outfit (the later shot's state sheet); an accepted injury never produces a
# ledger proposal (M98, QF3-2), but its sound does follow the walk.
@pytest.mark.parametrize(("rule", "moved"), [("OUTFIT_WITHOUT_SOURCE", ["shotStates"]),
                                             ("CHANGE_WITHOUT_SOURCE", ["soundPlan"])])
def test_an_accepted_event_moves_the_derived_fields_that_read_the_verified_state(rule, moved):
    story = _event_story()
    item = _item(story.doc, "S03E", rule=rule)
    record, fields = _answer(story, story.doc, [], item, "accept_staged")
    assert sorted(k for k in rc3_derived.DERIVED_FIELDS if k in fields and fields[k] != story.doc[k]) == moved
    if rule == "OUTFIT_WITHOUT_SOURCE":
        assert "a red scarf" in json.dumps(fields["shotStates"]["SH034"])
    expected, _ = story.recompute(fields["sceneGraphs"])
    assert {k: fields[k] for k in expected} == expected
    _back, restored = _answer(story, {**story.doc, **fields}, [record], item, "keep_inherited",
                              supersedes=record["answerId"])
    assert all(restored[k] == story.doc[k] for k in expected)


# --- R4: a whole direction job ----------------------------------------------------------------------------------------


def _job(monkeypatch) -> tuple[dict, rs.Derivation, dict]:
    """The v4 direction job end to end (every derived gate on, the registry in shadow), with S03 staging the host
    sitting: one acceptable posture item. The derivation is built as the answer path will: the strict readers over the
    same services, recorded, and the job's own status rules."""
    ref03 = s.ref_s03

    def s03():
        g = ref03()
        for c in g["scene"]["entry"]["characters"]:
            if c["entity_id"] == HOST:
                c["posture"] = "sitting"
        return g

    monkeypatch.setattr(s, "ref_s03", s03)
    flags = golden.combos()["mode:shadow"]
    _result, doc = golden.run_v4_job(flags, "plain")
    by_id = {x["scene_id"]: x for x in s.load("script_scenes.json")}
    run = golden._run_doc({"scenes": [by_id["S02_MEETING"], by_id["S03_WARNING"]]}, "plain")

    async def fresh():
        runs, converter = (lambda: golden._Runs("plain", run, {})), (lambda: golden._Converter("plain"))
        with inputs_.recording() as reads:
            world = (await inputs_.world_state(runs, golden.PROJECT, flags)).value
            timelines, scene_world = await inputs_.scene_world(runs, golden.PROJECT, run, world, flags)
            abilities = (await inputs_.abilities(runs, converter, golden.PROJECT, flags)).value
            relations = (await inputs_.relations(runs, converter, golden.PROJECT, flags)).value
            await inputs_.ledger_facts(runs, golden.PROJECT, flags, by_entity=False)
            await inputs_.ledger_facts(runs, golden.PROJECT, flags, by_entity=True)
        values, statuses = inputs_.job_inputs(dict(reads), world=world, scene_world=scene_world.value,
                                              abilities=abilities, relations=relations, run=run,
                                              assets=golden.ASSETS, flags=flags)
        derive_inputs = {"worldState": world, "timelines": timelines, "sceneWorld": scene_world.value,
                         "abilities": abilities, "relations": relations, "ledgerFacts": values["ledgerFacts"],
                         "ledgerFactsShadow": values["ledgerFactsShadow"]}
        return values, statuses, derive_inputs

    values, statuses, derive_inputs = asyncio.run(fresh())

    def recompute(records):
        return rc3_derived.derive(run=run, direction=doc["direction"], graphs=records, assets=golden.ASSETS,
                                  inputs=derive_inputs, flags=flags)

    return doc, rs.Derivation(rc3_derived.derived_inputs(values, statuses, flags, doc), recompute), run


def test_a_whole_direction_job_is_reproduced_accepted_and_given_back(monkeypatch):
    doc, derivation, run = _job(monkeypatch)
    stored = {k: doc[k] for k in rc3_derived.DERIVED_FIELDS if k in doc}
    assert len(stored) == 11 and doc["derivedInputs"]["fields"] == list(stored)
    for _ in range(2):  # R4 / AS-13: the job's fields, from the fresh inputs, twice
        fields, left_out = derivation.recompute(doc["sceneGraphs"])
        assert left_out == [] and v2._canon(fields) == v2._canon(stored)
    assert rs.fingerprint_drift(doc["derivedInputs"], derivation.fingerprint) == ([], [])
    item = _item(doc, "S03_WARNING", "posture")
    beats = rs.script_beats(run["script"])

    def answer(d, stored_answers, answer_, supersedes=None):
        return rs.answer_item(d, scene_id="S03_WARNING", item_id=item["id"], answer=answer_, reason=REASON,
                              supersedes=supersedes, direction_digest=d["directionDigest"], beats=beats,
                              script_current=True, replaced=False, stored_answers=stored_answers, by=OWNER,
                              at=next(CLOCK), ids={}, derived=derivation)

    accepted, fields = answer(doc, [], "accept_staged")
    expected, _ = derivation.recompute(fields["sceneGraphs"])
    assert {k: fields[k] for k in expected} == expected and list(expected) == list(stored)
    after = {**doc, **fields}
    _back, restored = answer(after, [accepted], "keep_inherited", accepted["answerId"])
    assert all(json.dumps(restored[k], sort_keys=True) == json.dumps(doc[k], sort_keys=True) for k in stored)


# --- AS-9 ---------------------------------------------------------------------------------------------------------------


def test_the_answer_report_names_what_changed():
    story = _zone_story()
    item = _item(story.doc, "S03X", "zone")
    _record, fields = _answer(story, story.doc, [], item, "accept_staged")
    report = rs.answer_report(story.doc, fields)
    assert report["changedScenes"] == ["S03X", "S04X"] and report["staleAnswers"] == []
    reopened = {(x["sceneId"], x["itemId"]) for x in report["newItems"]}
    now_open = {("S04X", i["id"]) for i in _items({**story.doc, **fields}, "S04X") if i["open"]}
    was_open = {("S04X", i["id"]) for i in _items(story.doc, "S04X") if i["open"]}
    assert reopened == now_open - was_open
    assert rs.answer_report(story.doc, {}) == {"changedScenes": [], "newItems": [], "staleAnswers": []}
