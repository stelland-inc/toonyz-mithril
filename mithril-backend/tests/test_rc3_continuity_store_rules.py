"""RC4 SA-P4 P4-E E3d-1: the calibration store's pure rules (owner decisions D-1 to D-13; acceptance A1 to A7).

Stored labels (``label_doc``), the per-rule calibration record (``aggregates``), and the enforcement record E3c reads
(``validate_record``, ``calibrate``, ``return_to_s2``) with the history entry each change writes. Pure and offline:
nothing here touches Firestore."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import random
import subprocess
import sys

import pytest

from app.core import rc3_continuity_calibration as cal
from app.core import rc3_state_review as rs
from app.core import rc3_workflow
from tests.test_rc3_continuity_calibration import BACKEND, answered, item

S1, S2 = cal.S1, cal.S2
T0, T1, T2 = "2026-11-16T10:00:00+00:00", "2026-11-17T10:00:00+00:00", "2026-11-18T10:00:00+00:00"
IDS = {"project_id": "p", "run_id": "r", "direction_id": "d"}


def doc(n, rules, accepted, at=T0, source="sandbox"):
    return {"key": f"k{n:04d}", "projectId": "p", "runId": "r", "directionId": "d", "sceneId": "S", "itemId": f"i{n}",
            "answerId": f"a{n}", "answer": "accept_staged" if accepted else "keep_inherited", "accepted": accepted,
            "rules": list(rules), "at": at, "source": source}


def docs(rule, labelled, accepted, at=T0, start=0):
    return [doc(start + n, [rule], n < accepted, at) for n in range(labelled)]


def change(record, labels, at=T1):
    return cal.calibrate(record, labels, at=at, owner_uid="owner-1", operator="ops")


# --- A1: label() and rates() without a window are what they were ------------------------------------------------------


def test_rates_without_a_window_are_unchanged():
    labels = docs("CT23", 20, 5) + docs("CT07", 3, 1, start=100)
    assert cal.rates(labels) == cal.rates(labels, count_from=None) == cal.rates(labels, count_from={})


# --- A2: the stored label ---------------------------------------------------------------------------------------------


def test_a_stored_label_is_the_label_with_its_identity_time_and_source():
    it = answered(item(["PROP_ID_REPLACED", "CT25"], kind="prop", attribute="prop"), at=T0)
    got = cal.label_doc(it, source="sandbox", **IDS)
    assert got == {"key": cal.label_key("p", "r", "d", "i1"), "projectId": "p", "runId": "r", "directionId": "d",
                   **{k: v for k, v in cal.label(it).items()}, "at": T0, "source": "sandbox"}
    assert "roomApproval" not in got  # D-3: no scene record keeps it


def test_a_stored_label_without_a_time_keeps_none_and_none_where_label_gives_none():
    assert cal.label_doc(answered(item(["CT23"])), source="sandbox", **IDS)["at"] is None
    assert cal.label_doc(answered(item(["CT23"]), stale=True), source="sandbox", **IDS) is None
    assert cal.label_doc(answered(item(["SIDE_CHANGE", "CT23"])), source="sandbox", **IDS) is None
    assert cal.label_doc(answered(item(["CT23"]), mechanism=cal.DEMOTION), source="sandbox", **IDS) is None


@pytest.mark.parametrize("source", ["staging", "", None])
def test_an_unknown_source_is_refused(source):
    with pytest.raises(ValueError):
        cal.label_doc(answered(item(["CT23"])), source=source, **IDS)


# --- A3: the counting window after a return (D-4) --------------------------------------------------------------------


@pytest.mark.parametrize(("at", "counts"), [
    (T1, True), ("2026-11-17T10:00:00Z", True), ("2026-11-17T10:00:00.000001+00:00", True),
    ("2026-11-17T09:59:59.999999+00:00", False), (T0, False), (None, False), ("", False), ("not a time", False),
    ("2026-11-17T10:00:00", False),  # naive: never compared
])
def test_a_windowed_rule_counts_only_answers_given_at_or_after_its_start(at, counts):
    got = cal.rates([doc(1, ["CT23", "CT07"], True, at)], count_from={"CT23": T1})
    assert ("CT23" in got) is counts
    assert got["CT07"]["labelled"] == 1  # a rule with no window counts every label


def test_a_window_that_cannot_be_read_counts_nothing_toward_its_rule():
    got = cal.rates(docs("CT23", 20, 20, at=T2), count_from={"CT23": "garbage"})
    assert "CT23" not in got


# --- aggregates (D-10) ------------------------------------------------------------------------------------------------


def test_aggregates_are_recomputed_per_rule_with_their_own_labels_digest():
    labels = docs("CT23", 20, 5) + docs("NOT_HOLDING", 20, 20, start=100) + [doc(200, ["CT07"], False, source="synthetic")]
    out = cal.aggregates(labels, None)
    assert list(out) == ["CT07", "CT23", "NOT_HOLDING"]
    assert out["CT23"] == {"ruleId": "CT23", "labelled": 20, "falseAlarms": 5, "rate": 0.25, "readyFor": S1,
                           "sources": {"production": 0, "sandbox": 20, "synthetic": 0}, "countFrom": None,
                           "labelsDigest": cal.labels_digest(labels[:20])}
    assert out["NOT_HOLDING"]["readyFor"] is None  # never demotable, whatever its rate
    assert out["CT07"]["labelled"] == 0 and out["CT07"]["sources"]["synthetic"] == 1  # synthetic: reported only


def test_aggregates_follow_the_record_s_windows():
    record = cal.return_to_s2(change(None, docs("CT23", 20, 5))[0], "CT23", at=T1, owner_uid="owner-1", operator="ops",
                              reason="the staged zones were wrong")[0]
    old, new = docs("CT23", 20, 5, at=T0), docs("CT23", 2, 1, at=T2, start=500)
    out = cal.aggregates(old + new, record)
    assert out["CT23"]["labelled"] == 2 and out["CT23"]["countFrom"] == T1
    assert out["CT23"]["labelsDigest"] == cal.labels_digest(new)
    assert cal.aggregates(old, record)["CT23"]["labelled"] == 0  # a window with nothing in it is still listed


# --- A4: calibrate (D-5, D-6, D-7, OD-3 rules 1, 3, 4, 7) -------------------------------------------------------------


def test_no_stage_change_makes_no_record():
    assert change(None, docs("CT23", 20, 4)) is None  # 20 %: not above the threshold
    assert change(None, docs("CT23", 19, 19)) is None  # 19 labels: not enough
    assert change(None, []) is None


def test_the_first_change_creates_revision_1_with_its_history():
    labels = docs("CT23", 20, 5)
    record, history = change(None, labels)
    evidence = {"labelled": 20, "accepted": 5, "rate": 0.25}
    assert record == {"version": 1, "revision": 1, "updatedAt": T1, "rules": {"CT23": {
        "stage": S1, "since": T1, "by": {"uid": "owner-1", "via": "script"}, "reason": cal.DEMOTION_REASON,
        "evidence": evidence}}}
    assert history == {"revision": 1, "at": T1, "by": {"uid": "owner-1", "via": "script"}, "operator": "ops",
                       "command": "rebuild", "changes": [{"rule": "CT23", "from": S2, "to": S1, "evidence": evidence}],
                       "labelsDigest": cal.labels_digest(labels), "previousRecordDigest": None}


def test_a_later_change_increments_the_revision_and_names_the_record_it_replaced():
    first = change(None, docs("CT23", 20, 5))[0]
    record, history = change(first, docs("CT23", 20, 5) + docs("CT07", 20, 6, start=100), at=T2)
    assert record["revision"] == 2 and set(record["rules"]) == {"CT23", "CT07"}
    assert record["rules"]["CT23"] == first["rules"]["CT23"]  # unchanged
    assert history["previousRecordDigest"] == cal.record_digest(first)
    assert [c["rule"] for c in history["changes"]] == ["CT07"]
    assert change(record, docs("CT23", 20, 5) + docs("CT07", 20, 6, start=100), at=T2) is None  # idempotent


def test_a_demoted_rule_never_returns_by_itself():
    record = change(None, docs("CT23", 20, 5))[0]
    assert change(record, docs("CT23", 100, 0)) is None and cal.stages(record) == {"CT23": S1}


def test_a_rule_that_can_never_be_demoted_never_reaches_s1():
    labels = [doc(n, rule, True) for n, rule in enumerate(
        [["NOT_HOLDING"]] * 20 + [["SIDE_CHANGE"]] * 20 + [["CONDITION_KIND_MISSING"]] * 20 + [["CT99"]] * 20)]
    assert change(None, labels) is None


def test_the_record_is_what_e3c_snapshots_with_the_same_rules_at_s1():
    record = change(None, docs("CT23", 20, 5) + docs("CT07", 20, 6, start=100))[0]
    assert cal.validate_record(record) == {"CT07": S1, "CT23": S1}
    snapshot, stages = rs.staging_enforcement(record, T2)
    assert snapshot["status"] == "ok" and stages == {"CT07": S1, "CT23": S1}
    assert snapshot["source"]["recordDigest"] == cal.record_digest(record)  # one digest for one record


WHO = "a change needs the owner's"


@pytest.mark.parametrize(("field", "value", "refusal"), [
    ("at", "yesterday", "a change needs its time"), ("at", "2026-11-17T10:00:00", "a change needs its time"),
    ("owner_uid", " ", WHO), ("owner_uid", None, WHO), ("operator", "", WHO), ("operator", " ", WHO),
])
def test_a_change_needs_its_time_the_owner_and_the_operator(field, value, refusal):
    # Refused before any record is built, with the reason the operator needs (validate_record would refuse later too).
    kwargs = {"at": T1, "owner_uid": "owner-1", "operator": "ops", field: value}
    with pytest.raises(cal.EnforcementError, match=refusal):
        cal.calibrate(None, docs("CT23", 20, 5), **kwargs)
    record = change(None, docs("CT23", 20, 5), at=T0)[0]
    with pytest.raises(cal.EnforcementError, match=refusal):
        cal.return_to_s2(record, "CT23", reason="the staged zones were wrong", **kwargs)


# --- A5: return_to_s2 (OD-3 rule 7, D-4) ------------------------------------------------------------------------------


def returned(at=T1):
    record = change(None, docs("CT23", 20, 5), at=T0)[0]
    return cal.return_to_s2(record, "CT23", at=at, owner_uid="owner-1", operator="ops",
                            reason="  the staged zones were wrong  ")


def test_returning_a_rule_sets_s2_and_its_window_with_an_audit_entry():
    first = change(None, docs("CT23", 20, 5), at=T0)[0]
    record, history = returned()
    assert record["revision"] == 2 and record["updatedAt"] == T1
    assert record["rules"]["CT23"] == {"stage": S2, "since": T1, "countFrom": T1,
                                       "by": {"uid": "owner-1", "via": "script"},
                                       "reason": "the staged zones were wrong",
                                       "evidence": first["rules"]["CT23"]["evidence"]}
    assert history == {"revision": 2, "at": T1, "by": {"uid": "owner-1", "via": "script"}, "operator": "ops",
                       "command": "return-to-s2",
                       "changes": [{"rule": "CT23", "from": S1, "to": S2, "reason": "the staged zones were wrong"}],
                       "labelsDigest": None, "previousRecordDigest": cal.record_digest(first)}
    assert cal.validate_record(record) == {}


def test_after_a_return_only_new_answers_can_demote_the_rule_again():
    record = returned()[0]
    assert change(record, docs("CT23", 40, 20, at=T0), at=T2) is None  # the answers before the return do not count
    assert change(record, docs("CT23", 20, 4, at=T2, start=100), at=T2) is None
    again, history = change(record, docs("CT23", 40, 20, at=T0) + docs("CT23", 20, 5, at=T2, start=100), at=T2)
    assert again["rules"]["CT23"]["stage"] == S1 and "countFrom" not in again["rules"]["CT23"]
    assert again["revision"] == 3 and history["changes"][0]["evidence"]["labelled"] == 20


@pytest.mark.parametrize(("rule", "kwargs"), [
    ("CT07", {}), ("CT23", {"reason": "too short"}), ("CT23", {"reason": None}), ("CT23", {"owner_uid": ""}),
    ("CT23", {"operator": " "}), ("CT23", {"at": "2026-11-17"}),
])
def test_a_return_is_refused_unless_the_rule_is_at_s1_with_a_reason_an_owner_and_a_time(rule, kwargs):
    record = change(None, docs("CT23", 20, 5), at=T0)[0]
    args = {"at": T1, "owner_uid": "owner-1", "operator": "ops", "reason": "the staged zones were wrong", **kwargs}
    with pytest.raises(cal.EnforcementError):
        cal.return_to_s2(record, rule, **args)
    with pytest.raises(cal.EnforcementError):
        cal.return_to_s2(None, "CT23", at=T1, owner_uid="owner-1", operator="ops", reason="the staged zones were wrong")


def test_the_reason_length_is_the_workflow_s():
    assert cal.MIN_REASON == rc3_workflow.MIN_REASON


# --- A6: validate_record (D-8) ----------------------------------------------------------------------------------------


def _valid():
    return copy.deepcopy(returned()[0])


def _with(path, value):
    record = _valid()
    target = record
    for key in path[:-1]:
        target = target[key]
    if value is KeyError:
        target.pop(path[-1])
    else:
        target[path[-1]] = value
    return record


INVALID = {
    "not a mapping": ["CT23"], "an extra key": {**_valid(), "note": "x"},
    "no revision": _with(("revision",), KeyError), "revision 0": _with(("revision",), 0),
    "a string revision": _with(("revision",), "2"), "a boolean revision": _with(("revision",), True),
    "another version": _with(("version",), 2), "a naive time": _with(("updatedAt",), "2026-11-17T10:00:00"),
    "no time": _with(("updatedAt",), None), "rules that are no map": _with(("rules",), []),
    "an entry that is no map": _with(("rules", "CT23"), "S2"),
    "an entry missing its reason": _with(("rules", "CT23", "reason"), KeyError),
    "an entry with an extra key": _with(("rules", "CT23", "note"), "x"),
    "an entry without an owner": _with(("rules", "CT23", "by"), {"via": "script"}),
    "an entry not from the script": _with(("rules", "CT23", "by"), {"uid": "owner-1", "via": "console"}),
    "a reason that is no text": _with(("rules", "CT23", "reason"), 7),
    "evidence that is a list": _with(("rules", "CT23", "evidence"), []),
    "a naive since": _with(("rules", "CT23", "since"), "2026-11-17T10:00:00"),
    "a window on a rule at S1": _with(("rules", "CT23", "stage"), S1),
    "a window that cannot be read": _with(("rules", "CT23", "countFrom"), "later"),
    "an unknown stage": _with(("rules", "CT23", "stage"), "S3"),
    "S1 on a rule never demoted": {**_valid(), "rules": {"NOT_HOLDING": {
        "stage": S1, "since": T1, "by": {"uid": "owner-1", "via": "script"}, "reason": "x", "evidence": None}}},
}


@pytest.mark.parametrize("label", list(INVALID))
def test_a_record_not_in_the_store_s_shape_is_refused(label):
    with pytest.raises(cal.EnforcementError):
        cal.validate_record(INVALID[label])
    with pytest.raises(cal.EnforcementError):
        change(INVALID[label], docs("CT07", 20, 6))  # never built upon, never replaced automatically


# --- A7: deterministic --------------------------------------------------------------------------------------------------


def test_the_results_do_not_depend_on_the_order_of_the_labels():
    labels = docs("CT23", 20, 5) + docs("CT07", 30, 7, start=100) + docs("PROP_ID_REPLACED", 25, 6, start=200)
    shuffled = copy.deepcopy(labels)
    random.Random(7).shuffle(shuffled)
    assert change(None, labels) == change(None, shuffled)
    assert cal.aggregates(labels, None) == cal.aggregates(shuffled, None)


def _digest():
    record = returned()[0]
    labels = docs("CT23", 20, 5, at=T2) + docs("CT07", 30, 7, start=100) + docs("PROP_ID_REPLACED", 25, 6, start=200)
    out = [change(record, labels, at=T2), cal.aggregates(labels, record), cal.labels_digest(labels),
           cal.record_digest(record)]
    return hashlib.sha256(json.dumps(out, sort_keys=True, default=str).encode()).hexdigest()


def test_the_store_rules_do_not_depend_on_the_hash_seed():
    here = _digest()
    code = "from tests.test_rc3_continuity_store_rules import _digest; print(_digest())"
    for seed in ("0", "1", "4242"):
        done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True,
                              env={**os.environ, "PYTHONHASHSEED": seed}, timeout=120)
        assert done.returncode == 0, done.stderr[-2000:]
        assert done.stdout.strip().splitlines()[-1] == here, seed
