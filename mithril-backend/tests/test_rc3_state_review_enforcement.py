"""RC4 SA-P4 P4-E E3b: replay, the self-check, the summary and the owner's answer under a direction's stored enforcement
snapshot (owner decisions PE-6, PE-7, PE-10, B-1 to B-10). Acceptance B-AC1 to B-AC8 at the module level (the route is
``test_rc3_state_review_route_enforcement``).

A direction "staged under a snapshot" is built as the E3c job will build it: its records replayed with the snapshot's
stages, its derived fields recomputed, and the snapshot and the summary stored. What it shows is also checked against
the engine directly (the zones, provenance "demoted"), never only against itself. Offline and $0; synthetic fixtures."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import subprocess
import sys

import pytest

from app.core import rc3_continuity_calibration as cal
from app.core import rc3_derived
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_review as rs
from app.core import rc3_state_v2 as v2
from tests import test_rc3_state_review_accept as acc
from tests.rc4_e1_support import HOST
from tests.test_rc3_continuity_calibration import BACKEND

S1, S2 = cal.S1, cal.S2
B6 = {"status", "reviewScenes", "unstagedScenes", "rejectedRepairs", "staleAnswers"}
WRITTEN = {"sceneGraphs", "checkErrors", "stateValidationSummary"}


@pytest.fixture(autouse=True)
def registry(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()


def snapshot(rules=None, status=rs.ENFORCEMENT_OK, **meta):
    out = {"version": cal.ENFORCEMENT_VERSION, "status": status,
           "rules": {rule: {"stage": stage, "at": "2026-11-16T09:00:00+00:00"} for rule, stage in (rules or {}).items()},
           "readAt": "2026-11-16T12:00:00+00:00",
           "source": {"collection": "rc3Calibration", "document": "continuityEnforcement"}}
    out.update(meta)
    return out


def staged_under(story, snap):
    """The direction the E3c job would store: the records replayed under ``snap``, their derived fields, the snapshot."""
    _, stages = rs.enforcement_of({rs.ENFORCEMENT_KEY: snap})
    records = rs.replay(story.records, story.chain, story.beats, enforcement=stages)["records"]
    fields, left_out = story.recompute(records)
    assert left_out == []
    return {**story.doc, rs.ENFORCEMENT_KEY: copy.deepcopy(snap), "sceneGraphs": records,
            "checkErrors": rs.check_errors(story.doc["checkErrors"], records),
            "stateValidationSummary": rs.summary(records, [], snap), **fields,
            "derivedInputs": story.fingerprint(fields)}


def _with_readers(build):
    """``build()`` with every v2 reader registered, and the global registry given back exactly as it was: nothing this
    module registers outlives it (the registry tests elsewhere expect it empty)."""
    saved = dict(sg._V2_READERS)
    sg._V2_READERS.clear()
    v2.register_readers()
    try:
        return build()
    finally:
        sg._V2_READERS.clear()
        sg._V2_READERS.update(saved)


@pytest.fixture(scope="module")
def zone():
    """S02, then S03X and S04X staging the host in two other zones of the same space (a CT23 zone item each)."""
    return _with_readers(lambda: acc._zone_story(acc.SOME))


def stages_of(doc):
    return rs.enforcement_of(doc)[1]


def demoted_ids(doc):
    return [(d["sceneId"], d["itemId"]) for d in doc["stateValidationSummary"]["enforcement"]["demotedItems"]]


def derived(fields):
    return {k for k in fields if k in rc3_derived.DERIVED_FIELDS}


# --- B-AC1: no snapshot, nothing changes ---------------------------------------------------------------------------------


def test_with_no_snapshot_every_result_is_what_it_was(zone):
    assert rs.enforcement_of({}) == (None, {}) and not rs.demotion_active({}) and not rs.demotion_active(None)
    plain = rs.replay(zone.records, zone.chain, zone.beats)
    assert json.dumps(rs.replay(zone.records, zone.chain, zone.beats, enforcement={}), sort_keys=True) == \
        json.dumps(plain, sort_keys=True)
    assert rs.summary(zone.records, [], None) == rs.summary(zone.records) == zone.doc["stateValidationSummary"]
    assert set(rs.summary(zone.records)) == B6
    assert rs.self_check(zone.records, zone.chain, zone.beats) == rs.self_check(zone.records, zone.chain, zone.beats,
                                                                                 {}) == []


@pytest.mark.parametrize("answer", ["keep_inherited", "restage"])
def test_with_no_snapshot_a_d3_answer_keeps_the_d3_path(zone, answer):
    it = acc._item(zone.doc, "S03X", "zone")
    record, fields = acc._answer(zone, zone.doc, [], it, answer, derived=None)
    assert set(fields) == WRITTEN and set(fields["stateValidationSummary"]) == B6


# --- B-AC2 (E-AC8): a direction staged under a snapshot, replayed and self-checked ----------------------------------------


def test_a_direction_staged_under_a_snapshot_demotes_as_the_engine_does_and_replays_exactly(zone):
    za, zb, zc = acc._zones()
    doc = staged_under(zone, snapshot({"CT23": S1}))
    assert (acc._zone(zone.doc, "S03X"), acc._zone(zone.doc, "S04X")) == (za, za)  # S2: nothing applied
    assert (acc._zone(doc, "S03X"), acc._zone(doc, "S04X")) == (zb, zc)  # S1: staging's values, downstream
    for sid in ("S03X", "S04X"):
        it = acc._item(doc, sid, "zone")
        assert it["demoted"]["rules"] == ["CT23"] and not it["open"] and it["answer"]["mechanism"] == cal.DEMOTION
        entry = doc["sceneGraphs"][sid]["graph"]["stamp"]["reader"]["entry"]
        assert entry["prov"][f"c:{HOST}:zone"]["provenance"] == "demoted"
    assert demoted_ids(doc) == [(sid, acc._item(doc, sid, "zone")["id"]) for sid in ("S03X", "S04X")]
    # Only the CT23 items stop gating; the props staging dropped (ENTRY_DEPARTURE, CT25: not at S1) still gate (C-1).
    assert doc["checkErrors"] == [c for c in zone.doc["checkErrors"] if not c.endswith(":CT23")]
    assert {"STATE_REVIEW:S03X:CT25", "STATE_REVIEW:S04X:ENTRY_DEPARTURE"} <= set(doc["checkErrors"])
    stages = stages_of(doc)
    again = rs.replay(doc["sceneGraphs"], doc["stateChain"], zone.beats, enforcement=stages)
    assert rs.changed_scenes(doc["sceneGraphs"], again["records"]) == [] and again["staleAnswers"] == []
    assert rs.self_check(doc["sceneGraphs"], doc["stateChain"], zone.beats, stages) == []


@pytest.mark.parametrize("other", [None, {}, {"CT23": S2}, {"CT07": S1}])
def test_the_self_check_validates_the_exact_snapshot_the_records_were_staged_under(zone, other):
    doc = staged_under(zone, snapshot({"CT23": S1}))
    stages = None if other is None else stages_of({rs.ENFORCEMENT_KEY: snapshot(other)})
    assert rs.self_check(doc["sceneGraphs"], doc["stateChain"], zone.beats, stages) == ["S03X", "S04X"]


# --- B-AC3 (PE-10): the snapshot is validated in full and bound by its digest --------------------------------------------


def test_the_summary_binds_the_whole_snapshot_by_its_digest(zone):
    snap = snapshot({"CT23": S1, "CT07": S2})
    block = staged_under(zone, snap)["stateValidationSummary"]["enforcement"]
    assert block["status"] == "ok" and block["rules"] == ["CT23"] and block["digest"] == rs.snapshot_digest(snap)
    assert len({rs.snapshot_digest(snap), rs.snapshot_digest(snapshot({"CT23": S1, "CT07": S2}, readAt="t2")),
                rs.snapshot_digest(snapshot({"CT23": S1, "CT07": S2}, source={"document": "elsewhere"})),
                rs.snapshot_digest(snapshot({"CT23": S1}))}) == 4  # its time and source count too


BAD = {
    "a null snapshot": None, "a list": [], "a missing key": {k: v for k, v in snapshot().items() if k != "readAt"},
    "an extra key": snapshot(extra=1), "another version": snapshot(version=2), "an unknown status": snapshot(status="x"),
    "an empty time": snapshot(readAt=""), "no time": snapshot(readAt=None), "no source": snapshot(source=None),
    "a source that is no map": snapshot(source="calibration"), "no rules": {**snapshot(), "rules": None},
    "rules that are no map": {**snapshot(), "rules": []}, "a malformed entry": {**snapshot(), "rules": {"CT23": "S1"}},
    "an entry with no stage": {**snapshot(), "rules": {"CT23": {"at": "t"}}},
    "an unknown stage": snapshot({"CT23": "S3"}), "a side change at S1": snapshot({"SIDE_CHANGE": S1}),
    "a never acceptable rule at S1": snapshot({"NOT_HOLDING": S1}), "an unknown rule at S1": snapshot({"CT99": S1}),
    "an unavailable read with a rule at S1": snapshot({"CT23": S1}, status=rs.ENFORCEMENT_UNAVAILABLE),
}


@pytest.mark.parametrize("label", list(BAD))
def test_a_snapshot_that_cannot_be_read_in_full_is_refused_never_read_as_empty(zone, label):
    with pytest.raises(rs.StateReviewRefusedError) as refused:
        rs.enforcement_of({rs.ENFORCEMENT_KEY: BAD[label]})
    assert (refused.value.code, refused.value.status) == ("enforcement_invalid", 409)
    assert rs.demotion_active({rs.ENFORCEMENT_KEY: BAD[label]})  # the route reads the inputs; the answer refuses
    doc = {**zone.doc, rs.ENFORCEMENT_KEY: BAD[label]}
    it = acc._item(doc, "S03X", "zone")
    assert acc._refused(lambda: acc._answer(zone, doc, [], it, "keep_inherited")) == ("enforcement_invalid", 409)


def test_an_unavailable_read_and_a_snapshot_with_nothing_at_s1_demote_nothing(zone):
    for snap in (snapshot(status=rs.ENFORCEMENT_UNAVAILABLE), snapshot({"CT07": S2}, status=rs.ENFORCEMENT_UNAVAILABLE),
                 snapshot({"CT23": S2})):
        doc = staged_under(zone, snap)
        assert rs.changed_scenes(zone.records, doc["sceneGraphs"]) == [] and not rs.demotion_active(doc)
        assert doc["stateValidationSummary"] == {**zone.doc["stateValidationSummary"], "enforcement": {
            "status": snap["status"], "digest": rs.snapshot_digest(snap), "rules": [], "demotedItems": []}}
        it = acc._item(doc, "S03X", "zone")
        _record, fields = acc._answer(zone, doc, [], it, "keep_inherited", derived=None)  # the D-3 path
        assert set(fields) == WRITTEN and fields["stateValidationSummary"]["enforcement"]["status"] == snap["status"]


@pytest.mark.parametrize("change", ["the time", "the source", "the rules", "nothing at S1", "removed"])
def test_a_snapshot_changed_after_the_staging_is_refused(zone, change):
    doc = staged_under(zone, snapshot({"CT23": S1}))
    if change == "removed":
        doc.pop(rs.ENFORCEMENT_KEY)
    else:
        doc[rs.ENFORCEMENT_KEY] = {"the time": snapshot({"CT23": S1}, readAt="2026-11-17T00:00:00+00:00"),
                                   "the source": snapshot({"CT23": S1}, source={"document": "elsewhere"}),
                                   "the rules": snapshot({"CT23": S1, "CT07": S1}),
                                   "nothing at S1": snapshot({"CT23": S2})}[change]
    it = acc._item(doc, "S04X", "zone")
    with pytest.raises(rs.StateMismatchError):
        acc._answer(zone, doc, [], it, "keep_inherited")


# --- B-AC4, B-AC5 (PE-7): on an active direction every answer takes the full path ----------------------------------------


@pytest.mark.parametrize("answer", ["keep_inherited", "restage", "accept_staged"])
@pytest.mark.parametrize("rules", [{"CT23": S1}, {"CT07": S1}])
def test_on_an_active_direction_every_answer_needs_fresh_inputs_demoted_item_or_not(zone, answer, rules):
    doc = staged_under(zone, snapshot(rules))
    it = acc._item(doc, "S03X", "zone")
    assert ("demoted" in it) is ("CT23" in rules)  # with CT07 at S1 nothing is demoted, and the snapshot is still active
    code = "answer_not_supported" if answer == "accept_staged" else "inputs_unavailable"
    assert acc._refused(lambda: acc._answer(zone, doc, [], it, answer, derived=None))[0] == code
    record, fields = acc._answer(zone, doc, [], it, answer)
    assert derived(fields) and set(fields) == WRITTEN | derived(fields)  # the full path: derived fields recomputed
    assert record["by"]["role"] == "owner" and record.get("mechanism") != cal.DEMOTION
    assert fields["stateValidationSummary"]["enforcement"]["digest"] == rs.snapshot_digest(doc[rs.ENFORCEMENT_KEY])


def test_keeping_the_inherited_value_of_a_demoted_item_restores_it_and_recomputes_downstream(zone):
    za, zb, zc = acc._zones()
    doc = staged_under(zone, snapshot({"CT23": S1}))
    it = acc._item(doc, "S03X", "zone")
    record, fields = acc._answer(zone, doc, [], it, "keep_inherited")  # no supersedes: a demotion is not an answer
    after = {**doc, **fields}
    assert (acc._zone(after, "S03X"), acc._zone(after, "S04X")) == (za, zc)
    s03, s04 = acc._item(after, "S03X", "zone"), acc._item(after, "S04X", "zone")
    assert s03["answer"]["answerId"] == record["answerId"] and not s03["open"] and "demoted" not in s03
    assert s04["demoted"] and (s04["inherited"], s04["staged"]) == (za, zc) and not s04["answer"]["stale"]
    assert s04["answer"]["mechanism"] == cal.DEMOTION and s04["answer"]["inheritedValue"] == za  # made afresh
    assert demoted_ids(after) == [("S04X", s04["id"])] and fields["stateValidationSummary"]["staleAnswers"] == []
    assert {k: fields[k] for k in derived(fields)} == zone.recompute(fields["sceneGraphs"])[0]


def test_restaging_a_demoted_item_reopens_it_and_accepting_it_makes_it_the_owner_s(zone):
    za, zb, _zc = acc._zones()
    doc = staged_under(zone, snapshot({"CT23": S1}))
    it = acc._item(doc, "S03X", "zone")
    _record, restaged = acc._answer(zone, doc, [], it, "restage")
    assert acc._item({**doc, **restaged}, "S03X", "zone")["open"]
    assert "STATE_REVIEW:S03X:CT23" in restaged["checkErrors"] and acc._zone({**doc, **restaged}, "S03X") == za
    record, accepted = acc._answer(zone, doc, [], it, "accept_staged")
    s03 = acc._item({**doc, **accepted}, "S03X", "zone")
    assert s03["answer"]["answerId"] == record["answerId"] and "demoted" not in s03
    entry = accepted["sceneGraphs"]["S03X"]["graph"]["stamp"]["reader"]["entry"]
    assert entry["prov"][f"c:{HOST}:zone"]["provenance"] == "reblock" and acc._zone({**doc, **accepted}, "S03X") == zb
    assert cal.label(s03)["accepted"] is True  # an owner's accept on a demoted rule is a label (OD-3 rule 2)


def test_a_change_of_mind_on_an_active_direction_takes_the_full_path(zone):
    doc = staged_under(zone, snapshot({"CT23": S1}))
    it = acc._item(doc, "S03X", "zone")
    first, fields = acc._answer(zone, doc, [], it, "keep_inherited")
    after = {**doc, **fields}
    again, fields2 = acc._answer(zone, after, [first], acc._item(after, "S03X", "zone"), "restage",
                                 supersedes=first["answerId"])
    assert derived(fields2) and again["supersedes"] == first["answerId"]


# --- B-AC6, B-AC7 (PE-6, B-6, B-7) ----------------------------------------------------------------------------------------


def test_an_owner_answer_bound_to_another_digest_still_suppresses_the_demotion(zone):
    doc = staged_under(zone, snapshot({"CT23": S1}))
    it = acc._item(zone.doc, "S03X", "zone")
    other = v2.build_answer_record(it, "keep_inherited", reason=acc.REASON, by=acc.OWNER, at="2026-11-16T10:00:00Z",
                                   direction_digest="another-digest")
    out = rs.replay(doc["sceneGraphs"], doc["stateChain"], zone.beats, answers=[other], digest=acc.DIGEST,
                    enforcement=stages_of(doc))
    s03 = next(i for i in out["records"]["S03X"]["stateValidation"]["reviewItems"] if i["id"] == it["id"])
    assert s03["open"] and not s03.get("answer") and "demoted" not in s03  # not applied, and never demoted
    assert out["staleAnswers"] == [{"sceneId": "S03X", "itemId": it["id"], "answerId": other["answerId"]}]


def test_a_stale_owner_accept_stays_applied_reopens_and_is_never_demoted(zone):
    za, _zb, zc = acc._zones()
    doc = staged_under(zone, snapshot({"CT23": S1}))
    old = acc._item(zone.doc, "S04X", "zone")  # bound to za -> zc; under the snapshot S04X inherits zb
    record = v2.build_answer_record(old, "accept_staged", reason=acc.REASON, by=acc.OWNER, at="2026-11-16T10:00:00Z",
                                    direction_digest=acc.DIGEST)
    out = rs.replay(doc["sceneGraphs"], doc["stateChain"], zone.beats, answers=[record], digest=acc.DIGEST,
                    enforcement=stages_of(doc))
    s04 = next(i for i in out["records"]["S04X"]["stateValidation"]["reviewItems"] if i["id"] == old["id"])
    assert s04["answer"]["answerId"] == record["answerId"] and s04["answer"]["stale"] and s04["open"]
    assert "demoted" not in s04 and out["records"]["S04X"]["stateValidation"]["effectiveExit"]["characters"][HOST][
        "zone"] == zc  # AS-19: still applied
    assert [s["answerId"] for s in out["staleAnswers"]] == [record["answerId"]]


def test_a_stale_demotion_is_never_a_stale_answer(zone, monkeypatch):
    real = cal.demotion_answer
    monkeypatch.setattr(cal, "demotion_answer", lambda item: {**real(item), "stagedValue": "z_elsewhere"})
    out = rs.replay(zone.records, zone.chain, zone.beats, enforcement={"CT23": S1})
    items = [i for sid in ("S03X", "S04X") for i in out["records"][sid]["stateValidation"]["reviewItems"]
             if i["attribute"] == "zone"]
    assert items and all(i["open"] and i["answer"]["stale"] and i["answer"]["mechanism"] == cal.DEMOTION for i in items)
    assert out["staleAnswers"] == []


def test_a_demotion_is_never_the_answer_record_and_the_d3_path_never_sees_a_snapshot_it_cannot_reproduce(zone):
    doc = staged_under(zone, snapshot({"CT23": S1}))
    record, _fields = acc._answer(zone, doc, [], acc._item(doc, "S04X", "zone"), "keep_inherited")
    assert record["by"] == {"uid": "owner-1", "role": "owner"} and record["provenance"] == "inherited"
    assert record.get("mechanism") is None


# --- independence from the hash seed -----------------------------------------------------------------------------------


def _digest():
    def build():
        story = acc._zone_story(acc.SOME)
        doc = staged_under(story, snapshot({"CT23": S1}))
        it = acc._item(doc, "S03X", "zone")
        _record, fields = rs.answer_item(doc, scene_id="S03X", item_id=it["id"], answer="keep_inherited",
                                         reason=acc.REASON, supersedes=None, direction_digest=acc.DIGEST,
                                         beats=story.beats, script_current=True, replaced=False, stored_answers=[],
                                         by=acc.OWNER, at="2026-11-16T15:00:00+00:00", ids={}, derived=story.derivation())
        payload = {k: v for k, v in fields.items() if k != "stateValidationSummary"}
        return [doc["sceneGraphs"], doc["stateValidationSummary"], payload, fields["stateValidationSummary"]]

    return hashlib.sha256(json.dumps(_with_readers(build), sort_keys=True, default=str).encode()).hexdigest()


def test_the_enforced_replay_does_not_depend_on_the_hash_seed():
    here = _digest()
    code = "from tests.test_rc3_state_review_enforcement import _digest; print(_digest())"
    for seed in ("0", "1", "4242"):
        done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True,
                              env={**os.environ, "PYTHONHASHSEED": seed}, timeout=300)
        assert done.returncode == 0, done.stderr[-2000:]
        assert done.stdout.strip().splitlines()[-1] == here, seed
