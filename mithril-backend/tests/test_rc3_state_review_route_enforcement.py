"""RC4 SA-P4 P4-E E3b: the owner's answer route on a direction staged under an enforcement snapshot (owner decisions
PE-7, PE-10, B-1, B-2, B-4, B-5; acceptance B-AC1, B-AC3, B-AC4, B-AC8 at the route).

The whole direction job is real (``test_rc3_state_review_route_accept``'s fixture); the direction is then staged under a
snapshot as the E3c job will store it. On an active direction (a rule at S1) every answer reads its derived inputs and
takes the full path; on any other the approved D2 rule is unchanged. Offline and $0; Firestore is the in-memory fake."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_continuity_calibration as cal
from app.core import rc3_derived
from app.core import rc3_state_review as rs
from tests.rc4_e1_support import HOST
from tests.test_rc3_state_review_answers import OWNER, app_env  # noqa: F401 - app_env is a fixture
from tests.test_rc3_state_review_enforcement import snapshot
from tests.test_rc3_state_review_route_accept import (  # noqa: F401 - registry is a fixture
    ANSWERS,
    DIRECTION,
    _answer,
    _refused,
    _retrying,
    _staged,
    _stored,
    registry,
)

S1, S2 = cal.S1, cal.S2


@pytest.fixture
def staged(app_env, monkeypatch, registry):  # noqa: F811
    """The answer route's whole v4 direction job in the fake Firestore (``test_rc3_state_review_route_accept``)."""
    return _staged(app_env, monkeypatch)


def activate(st, rules, **meta):
    """Stage the stored direction under a snapshot of ``rules``, as the E3c job will store it."""
    snap = snapshot(rules, **meta)
    doc = copy.deepcopy(st.db.docs[DIRECTION])
    stages = rs.enforcement_of({rs.ENFORCEMENT_KEY: snap})[1]
    records = rs.replay(doc["sceneGraphs"], doc["stateChain"], rs.script_beats(st.run["script"]),
                        enforcement=stages)["records"]
    fields, left_out = st.derivation.recompute(records)
    assert left_out == []
    doc.update({rs.ENFORCEMENT_KEY: snap, "sceneGraphs": records, "checkErrors": rs.check_errors(doc["checkErrors"], records),
                "stateValidationSummary": rs.summary(records, [], snap), **fields})
    st.db.docs[DIRECTION] = doc
    st.doc = doc
    return doc


@pytest.fixture
def full_path(monkeypatch):
    """Each call of the full path (``_changes_state``)."""
    calls = []
    real = rs._changes_state
    monkeypatch.setattr(rs, "_changes_state", lambda *a, **k: calls.append(1) or real(*a, **k))
    return calls


def _posture(doc):
    return next(i for i in doc["sceneGraphs"]["S03_WARNING"]["stateValidation"]["reviewItems"]
                if i["attribute"] == "posture")


def _derived(doc):
    return {k: doc[k] for k in rc3_derived.DERIVED_FIELDS if k in doc}


def test_keeping_a_demoted_item_reads_the_inputs_takes_the_full_path_and_writes_one_answer(staged, full_path):
    doc = activate(staged, {"CT07": S1})
    item = _posture(doc)
    assert item["demoted"]["rules"] == ["CT07"] and not item["open"]
    out = _answer(staged, "keep_inherited")
    assert staged.reads and full_path == [1]
    assert out["item"]["answer"]["answerId"] == out["answer"]["answerId"] and not out["item"]["open"]
    assert out["stateValidationSummary"]["enforcement"]["demotedItems"] == []
    after = staged.db.docs[DIRECTION]
    assert _derived(after) == staged.derivation.recompute(after["sceneGraphs"])[0]
    assert _stored(staged) == [out["answer"]] and out["answer"]["by"] == {"uid": OWNER.uid, "role": "owner"}
    assert not any(a.get("mechanism") == cal.DEMOTION for a in _stored(staged))
    writes = staged.db.transactions[-1].writes
    assert [(kind, path[:-1] == ANSWERS or path == DIRECTION) for kind, path, _ in writes] == [("create", True),
                                                                                              ("update", True)]
    assert writes[1][1] == DIRECTION


@pytest.mark.parametrize("answer", ["keep_inherited", "restage"])
def test_an_active_direction_with_nothing_demoted_still_reads_the_inputs_and_takes_the_full_path(staged, full_path,
                                                                                                  answer):
    doc = activate(staged, {"CT23": S1})
    assert "demoted" not in _posture(doc) and doc["stateValidationSummary"]["enforcement"]["demotedItems"] == []
    out = _answer(staged, answer)
    assert staged.reads and full_path == [1] and out["answer"]["answer"] == answer


@pytest.mark.parametrize("rules", [{"CT07": S2}, {}])
def test_an_inactive_snapshot_keeps_the_approved_d2_rule_and_the_d3_path(staged, full_path, rules):
    activate(staged, rules)
    out = _answer(staged, "keep_inherited")
    assert staged.reads == [] and full_path == []
    assert out["stateValidationSummary"]["enforcement"] == {
        "status": "ok", "digest": rs.snapshot_digest(staged.doc[rs.ENFORCEMENT_KEY]), "rules": [], "demotedItems": []}


def test_with_no_snapshot_d2_and_the_b6_summary_are_unchanged(staged, full_path):
    # P4-E E3c (C-12d): the job now stores a snapshot; a direction staged before E3c has none.
    doc = copy.deepcopy(staged.db.docs[DIRECTION])
    doc.pop(rs.ENFORCEMENT_KEY)
    doc["stateValidationSummary"].pop("enforcement")
    staged.db.docs[DIRECTION] = doc
    staged.doc = doc
    out = _answer(staged, "keep_inherited")
    assert staged.reads == [] and full_path == [] and "enforcement" not in out["stateValidationSummary"]


@pytest.mark.parametrize("active", [True, False])
def test_a_failed_read_before_the_answer_reads_the_inputs_and_the_transaction_decides(staged, full_path, monkeypatch,
                                                                                    active):
    if active:
        activate(staged, {"CT07": S1})

    async def broken(*args, **kwargs):
        raise RuntimeError("Firestore unavailable")

    monkeypatch.setattr(staged.service, "get_direction", broken)
    out = _answer(staged, "keep_inherited")
    assert staged.reads and full_path == ([1] if active else []) and out["answer"]["answer"] == "keep_inherited"


def test_an_unreadable_snapshot_is_refused_with_nothing_written(staged):
    staged.db.docs[DIRECTION] = {**staged.db.docs[DIRECTION], rs.ENFORCEMENT_KEY: {**snapshot(), "rules": None}}
    assert _refused(staged, "keep_inherited")[:2] == (409, "enforcement_invalid")
    assert staged.reads  # read as active: the inputs are read, and the transaction refuses


@pytest.mark.parametrize("change", [{"readAt": "2026-11-17T00:00:00+00:00"}, {"source": {"document": "elsewhere"}}])
def test_a_snapshot_changed_after_the_staging_is_refused_with_nothing_written(staged, change):
    doc = activate(staged, {"CT07": S1})
    staged.db.docs[DIRECTION] = {**doc, rs.ENFORCEMENT_KEY: {**doc[rs.ENFORCEMENT_KEY], **change}}
    assert _refused(staged, "keep_inherited")[:2] == (409, "state_mismatch")


def test_without_the_readers_every_answer_on_an_active_direction_is_refused(staged, monkeypatch):
    activate(staged, {"CT07": S1})
    from app.api.routes import rc3_approvals as route

    monkeypatch.setattr(route.get_settings(), "rc3_state_v2_readers_enabled", False)
    assert _refused(staged, "keep_inherited")[:2] == (409, "inputs_unavailable")
    assert staged.reads == []


def test_a_retried_transaction_on_an_active_direction_decides_again_and_writes_once(staged, monkeypatch):
    activate(staged, {"CT07": S1})
    attempts = _retrying(monkeypatch)
    out = _answer(staged, "keep_inherited")
    assert attempts == [1, 2] and _stored(staged) == [out["answer"]]
    after = staged.db.docs[DIRECTION]
    assert _derived(after) == staged.derivation.recompute(after["sceneGraphs"])[0]
    assert staged.reads.count("glossary") == 2  # read once per request, not per attempt


def test_accepting_a_demoted_item_makes_it_the_owner_s(staged):
    doc = activate(staged, {"CT07": S1})
    entry = doc["sceneGraphs"]["S03_WARNING"]["graph"]["stamp"]["reader"]["entry"]
    assert entry["prov"][f"c:{HOST}:posture"]["provenance"] == "demoted"
    out = _answer(staged, "accept_staged")
    after = staged.db.docs[DIRECTION]
    item = _posture(after)
    assert item["answer"]["answerId"] == out["answer"]["answerId"] and "demoted" not in item
    entry = after["sceneGraphs"]["S03_WARNING"]["graph"]["stamp"]["reader"]["entry"]
    assert entry["prov"][f"c:{HOST}:posture"]["provenance"] == "reblock"  # the owner's: an owner_instruction reblock
    assert out["stateValidationSummary"]["enforcement"]["demotedItems"] == []
    assert cal.label(item)["accepted"] is True
