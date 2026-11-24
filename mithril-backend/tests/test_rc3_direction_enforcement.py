"""RC4 SA-P4 P4-E E3c: the direction job stores the enforcement snapshot it staged under (owner decisions C-1 to C-13;
acceptance C-AC1 to C-AC12).

The job reads ``rc3Calibration/continuityEnforcement`` once per run, before any scene is staged, and builds one
snapshot (``rc3_state_review.staging_enforcement``). Staging, the self-check, the summary and the stored
``stateEnforcement`` all come from that one snapshot, written in the job's single direction update. Offline and $0:
every staging call is a fake, Firestore is a fake."""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from app.core import rc3_continuity_calibration as cal
from app.core import rc3_derived
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_review as rs
from app.core import rc3_state_v2 as v2
from app.services import firestore as fs
from app.workers.handlers import rc3_direction_generation as handler
from tests import rc4_e1_support as s
from tests import test_rc3_derived_golden as golden
from tests.rc4_e1_support import HOST
from tests.test_rc3_continuity_calibration import BACKEND
from tests.test_rc3_direction_handler import FakeRuns, env  # noqa: F401 - env is a fixture
from tests.test_rc3_direction_v4 import Job, _s04
from tests.test_rc3_state_review_answers import app_env  # noqa: F401 - app_env is a fixture
from tests.test_rc3_state_review_route_accept import _answer, _staged, _stored

S1, S2 = cal.S1, cal.S2
READ_AT = "2026-11-16T12:00:00+00:00"
RECORD = {"version": 1, "updatedAt": "2026-11-16T08:00:00+00:00",
          "rules": {"CT07": {"stage": "S1", "at": "2026-11-16T08:00:00+00:00", "by": {"uid": "owner-1"},
                             "evidence": {"labelled": 20, "accepted": 6}, "history": [{"from": "S2", "to": "S1"}]},
                    "CT23": {"stage": "S2", "at": "2026-11-15T08:00:00+00:00"}}}
S2_ONLY = {"version": 1, "rules": {"CT07": {"stage": "S2"}, "CT23": {"stage": "S2"}}}
INVALID = {
    "not a map": ["CT07"], "a string": "S1", "no rules": {"version": 1}, "another version": {"version": 2, "rules": {}},
    "rules that are no map": {"version": 1, "rules": []}, "a malformed entry": {"version": 1, "rules": {"CT07": "S1"}},
    "an unknown stage": {"version": 1, "rules": {"CT07": {"stage": "S3"}}},
    "a side change at S1": {"version": 1, "rules": {"SIDE_CHANGE": {"stage": "S1"}}},
    "an unknown rule at S1": {"version": 1, "rules": {"CT99": {"stage": "S1"}}},
    "one good rule beside a bad one": {"version": 1, "rules": {"CT07": {"stage": "S1"}, "NOT_HOLDING": {"stage": "S1"}}},
}


def canon(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def digest_of(record):
    return hashlib.sha256(canon(record).encode()).hexdigest()


# --- the snapshot (C-2 to C-8, C-AC2, C-AC3, C-AC12) ----------------------------------------------------------------


def test_a_record_read_in_full_is_ok_with_its_rules_normalized_and_its_digest():
    snap = rs.enforcement_snapshot(RECORD, READ_AT)
    assert snap == {"version": 1, "status": "ok", "rules": {"CT07": {"stage": "S1"}, "CT23": {"stage": "S2"}},
                    "readAt": READ_AT, "source": {**rs.ENFORCEMENT_SOURCE, "exists": True,
                                                  "recordDigest": digest_of(RECORD)}}


def test_no_record_is_ok_with_no_rules():
    assert rs.enforcement_snapshot(None, READ_AT) == {
        "version": 1, "status": "ok", "rules": {}, "readAt": READ_AT, "source": {**rs.ENFORCEMENT_SOURCE, "exists": False}}


@pytest.mark.parametrize("label", list(INVALID))
def test_a_record_that_cannot_be_read_in_full_is_unavailable_with_no_rule_never_a_partial_copy(label):
    record = INVALID[label]
    snap = rs.enforcement_snapshot(record, READ_AT)
    assert snap == {"version": 1, "status": "unavailable", "rules": {}, "readAt": READ_AT,
                    "source": {**rs.ENFORCEMENT_SOURCE, "exists": True, "recordDigest": digest_of(record),
                               "error": "invalid"}}


def test_a_failed_read_is_unavailable_with_the_error_s_type_only():
    snap = rs.enforcement_snapshot(None, READ_AT, error=RuntimeError("token abc123 refused"))
    assert snap == {"version": 1, "status": "unavailable", "rules": {}, "readAt": READ_AT,
                    "source": {**rs.ENFORCEMENT_SOURCE, "error": "read_failed", "errorType": "RuntimeError"}}
    assert "abc123" not in canon(snap)


@pytest.mark.parametrize("record", [RECORD, S2_ONLY, None, *INVALID.values()])
def test_every_snapshot_is_read_in_full_and_survives_a_round_trip_unchanged(record):
    snap = rs.enforcement_snapshot(record, READ_AT)
    stored = json.loads(json.dumps(snap))  # what a JSON-shaped store gives back (C-AC12)
    assert stored == snap and rs.snapshot_digest(stored) == rs.snapshot_digest(snap)
    assert rs.enforcement_of({rs.ENFORCEMENT_KEY: stored}) == (snap, rs.staging_enforcement(record, READ_AT)[1])


def test_the_stages_come_from_parsing_the_snapshot_built():
    snap, stages = rs.staging_enforcement(RECORD, READ_AT)
    assert snap == rs.enforcement_snapshot(RECORD, READ_AT) and stages == {"CT07": S1}
    assert rs.staging_enforcement(S2_ONLY, READ_AT)[1] == {} and rs.staging_enforcement(None, READ_AT)[1] == {}
    assert rs.staging_enforcement(None, READ_AT, error=OSError())[1] == {}


def test_a_snapshot_enforcement_of_would_refuse_is_never_kept(monkeypatch):
    real = rs.enforcement_of

    def refusing(doc):
        if doc[rs.ENFORCEMENT_KEY]["status"] == "ok":
            raise rs.StateReviewRefusedError("enforcement_invalid", "refused")
        return real(doc)

    monkeypatch.setattr(rs, "enforcement_of", refusing)
    snap = rs.enforcement_snapshot(RECORD, READ_AT)
    assert snap == {"version": 1, "status": "unavailable", "rules": {}, "readAt": READ_AT,
                    "source": {**rs.ENFORCEMENT_SOURCE, "error": "invalid_snapshot"}}
    assert real({rs.ENFORCEMENT_KEY: snap})[1] == {}


@pytest.mark.parametrize("read_at", ["", None, 0])
def test_the_time_of_the_read_is_required(read_at):
    with pytest.raises(ValueError):
        rs.enforcement_snapshot(None, read_at)


def test_the_read_time_is_an_iso_string_and_the_getter_reads_the_snapshot_s_source():
    assert isinstance(handler._read_time(), str) and "T" in handler._read_time()
    db = SimpleNamespace(collection=lambda c: SimpleNamespace(document=lambda d: (c, d)))
    path = fs.Rc3RunService._continuity_enforcement_ref(SimpleNamespace(db=db))
    assert path == (rs.ENFORCEMENT_SOURCE["collection"], rs.ENFORCEMENT_SOURCE["document"])


# --- the job (C-AC1, C-AC4 to C-AC10) ---------------------------------------------------------------------------------


@pytest.fixture
def clock(monkeypatch):
    monkeypatch.setattr(handler, "_read_time", lambda: READ_AT)


@pytest.fixture
def evaluations(monkeypatch):
    calls = []
    real = v2.evaluate_scene

    def counted(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(v2, "evaluate_scene", counted)
    return calls


def _sitting_s03():
    g = s.ref_s03()
    for c in g["scene"]["entry"]["characters"]:
        if c["entity_id"] == HOST:
            c["posture"] = "sitting"
    return g


REPLIES = {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [_sitting_s03(), _sitting_s03()], "S04_AFTER": [_s04(), _s04()]}


async def _run(env, monkeypatch, record=None, *, fails=False, v4=True):  # noqa: F811
    env.runs.enforcement = copy.deepcopy(record)
    env.runs.__dict__.pop("get_continuity_enforcement", None)  # the fake's own getter, unless this run's read fails
    if fails:
        async def broken():
            env.runs.enforcement_reads += 1
            raise RuntimeError("Firestore unavailable")

        env.runs.get_continuity_enforcement = broken
    job = Job(env, monkeypatch, copy.deepcopy(REPLIES), v4=v4)
    result = await job.run()
    return job, result


def _snapshot_writes(env):  # noqa: F811
    return [w for w in env.runs.writes if rs.ENFORCEMENT_KEY in w]


def _host(payload):
    return next(c for c in payload["initial_state"]["characters"] if c["entity_id"] == HOST)


def _posture(doc):
    return next(i for i in doc["sceneGraphs"]["S03_WARNING"]["stateValidation"]["reviewItems"]
                if i["attribute"] == "posture")


def _beats(env):  # noqa: F811
    return rs.script_beats(env.runs.run["script"])


@pytest.mark.asyncio
async def test_a_v4_job_reads_once_and_stores_its_snapshot_in_the_single_direction_write(env, monkeypatch, clock):  # noqa: F811
    job, result = await _run(env, monkeypatch)
    doc = job.doc
    assert result["status"] == "completed" and env.runs.enforcement_reads == 1  # one read, though a repair was asked
    assert doc[rs.ENFORCEMENT_KEY] == rs.enforcement_snapshot(None, READ_AT)
    snap, stages = rs.enforcement_of(doc)
    assert snap == doc[rs.ENFORCEMENT_KEY] and stages == {} and job.stage_kwargs[0]["v4"].enforcement == {}
    written = _snapshot_writes(env)
    assert len(written) == 1 and written[0] is env.runs.writes[-1]  # the job's final, single direction update
    assert {"sceneGraphs", "stateValidationSummary", "stateChain", "checkErrors", "status", "derivedInputs"} <= set(
        written[0])
    assert doc["stateValidationSummary"] == rs.summary(doc["sceneGraphs"], [], snap)
    assert doc["stateChain"] and rs.self_check(doc["sceneGraphs"], doc["stateChain"], _beats(env), stages) == []
    assert doc["derivedInputs"]["version"] == rc3_derived.FINGERPRINT_VERSION == 1
    assert rs.ENFORCEMENT_KEY not in doc["derivedInputs"]["fields"]


@pytest.mark.asyncio
async def test_a_direction_off_the_v4_path_reads_and_stores_no_snapshot(env, monkeypatch, clock):  # noqa: F811
    job, _result = await _run(env, monkeypatch, RECORD, v4=False)
    assert rs.ENFORCEMENT_KEY not in job.doc and env.runs.enforcement_reads == 0 and _snapshot_writes(env) == []


@pytest.mark.asyncio
async def test_a_rule_at_s1_is_staged_stored_and_replayed_from_one_snapshot(env, monkeypatch, clock):  # noqa: F811
    job, _result = await _run(env, monkeypatch, RECORD)
    doc = job.doc
    snap, stages = rs.enforcement_of(doc)
    assert snap == rs.enforcement_snapshot(RECORD, READ_AT) and stages == {"CT07": S1}
    assert job.stage_kwargs[0]["v4"].enforcement == stages  # C-AC4: staged under exactly what is stored
    item = _posture(doc)
    assert item["demoted"]["rules"] == ["CT07"] and not item["open"]
    assert doc["stateValidationSummary"]["enforcement"] == {
        "status": "ok", "digest": rs.snapshot_digest(snap), "rules": ["CT07"],
        "demotedItems": [{"sceneId": "S03_WARNING", "itemId": item["id"], "rules": ["CT07"]}]}
    s04 = next(p for sid, _a, _t, p in job.calls if sid == "S04_AFTER")
    assert _host(s04)["posture"] == "sitting"  # C-AC6: the demoted value is the next scene's verified input
    assert doc["stateChain"] and rs.self_check(doc["sceneGraphs"], doc["stateChain"], _beats(env), stages) == []
    assert rs.self_check(doc["sceneGraphs"], doc["stateChain"], _beats(env)) != []  # only its own snapshot replays it
    replayed = rs.replay(doc["sceneGraphs"], doc["stateChain"], _beats(env), enforcement=stages)["records"]
    assert rs.check_errors(doc["checkErrors"], replayed) == doc["checkErrors"]
    assert rs.summary(replayed, [], snap) == doc["stateValidationSummary"]


@pytest.mark.parametrize("case", ["invalid record", "failed read"])
@pytest.mark.asyncio
async def test_an_unreadable_record_or_a_failed_read_leaves_every_rule_at_s2(env, monkeypatch, clock, caplog, case):  # noqa: F811
    caplog.set_level(logging.ERROR)
    job, result = await _run(env, monkeypatch, INVALID["one good rule beside a bad one"],
                             fails=case == "failed read")
    snap = job.doc[rs.ENFORCEMENT_KEY]
    assert result["status"] == "completed" and snap["status"] == "unavailable" and snap["rules"] == {}
    assert snap["source"]["error"] == ("read_failed" if case == "failed read" else "invalid")
    assert job.stage_kwargs[0]["v4"].enforcement == {} and "demoted" not in _posture(job.doc)
    assert env.runs.enforcement_reads == 1 and any("every rule stays at S2" in r.message for r in caplog.records)


def _without_snapshot(doc):
    out = {k: v for k, v in doc.items() if k != rs.ENFORCEMENT_KEY}
    out["stateValidationSummary"] = {k: v for k, v in doc["stateValidationSummary"].items() if k != "enforcement"}
    return out


@pytest.mark.asyncio
async def test_with_no_rule_at_s1_the_job_is_byte_identical_and_makes_no_extra_engine_pass(env, monkeypatch, clock,  # noqa: F811
                                                                                           evaluations):
    outcomes, assets = [], copy.deepcopy(env.runs.doc["assets"])
    for record, fails in ((None, False), (S2_ONLY, False), (None, True), (INVALID["a malformed entry"], False)):
        env.runs.doc = {"assets": copy.deepcopy(assets), "status": "running"}
        env.runs.writes.clear()
        evaluations.clear()
        job, _result = await _run(env, monkeypatch, record, fails=fails)
        outcomes.append((canon(_without_snapshot(job.doc)), canon(job.calls), len(evaluations)))
    # Every staging call, record, code, derived field and fingerprint is the same, and so is the number of engine passes.
    assert len({o[0] for o in outcomes}) == 1 and len({o[1] for o in outcomes}) == 1
    assert len({o[2] for o in outcomes}) == 1


@pytest.mark.asyncio
async def test_a_rule_at_s1_adds_only_the_passes_its_demotions_need(env, monkeypatch, clock, evaluations):  # noqa: F811
    assets = copy.deepcopy(env.runs.doc["assets"])
    await _run(env, monkeypatch)
    plain = len(evaluations)
    evaluations.clear()
    env.runs.doc = {"assets": assets, "status": "running"}
    await _run(env, monkeypatch, RECORD)
    # S03's posture is demoted at its reply and its verified repair, in staging and again in the self-check's replay.
    assert len(evaluations) == plain + 3


@pytest.mark.asyncio
async def test_a_second_run_of_the_job_writes_its_own_complete_snapshot(env, monkeypatch, clock):  # noqa: F811
    first, _ = await _run(env, monkeypatch, None)
    assert "demoted" not in _posture(first.doc)
    second, _ = await _run(env, monkeypatch, RECORD)
    doc = second.doc
    snap, stages = rs.enforcement_of(doc)
    assert env.runs.enforcement_reads == 2 and stages == {"CT07": S1} and len(_snapshot_writes(env)) == 2
    assert _posture(doc)["demoted"] and doc["stateValidationSummary"]["enforcement"]["digest"] == rs.snapshot_digest(snap)
    assert rs.self_check(doc["sceneGraphs"], doc["stateChain"], _beats(env), stages) == []


@pytest.mark.asyncio
async def test_a_job_that_fails_after_staging_writes_no_snapshot(env, monkeypatch, clock):  # noqa: F811
    def boom(records):
        raise RuntimeError("after staging")

    monkeypatch.setattr(rs, "state_codes", boom)
    job, result = await _run(env, monkeypatch, RECORD)
    assert result["status"] == "failed" and job.doc["status"] == "failed"
    assert _snapshot_writes(env) == [] and rs.ENFORCEMENT_KEY not in job.doc and env.runs.enforcement_reads == 1


# --- the derived golden's v4 docs (C-12b): the new fields, pinned here --------------------------------------------------


def _golden_doc(record=None):
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(sg, "_V2_READERS", {})
        v2.register_readers()
        mp.setattr(handler, "_read_time", lambda: READ_AT)

        async def getter(self):
            return copy.deepcopy(record)

        mp.setattr(FakeRuns, "get_continuity_enforcement", getter)
        _result, doc = golden.run_v4_job(golden.combos()["mode:shadow"], "plain")
    return doc


def test_the_golden_s_v4_docs_carry_a_valid_snapshot_and_only_it_is_left_out_of_their_baseline():
    doc = _golden_doc()
    snap, _stages = rs.enforcement_of(doc)
    assert snap == rs.enforcement_snapshot(None, READ_AT)
    assert doc["stateValidationSummary"]["enforcement"]["digest"] == rs.snapshot_digest(snap)
    # RC4 SA-P4 P4-C-7c-4 (U-4, D2, D4a): the registry in shadow opens released, with only its summary part.
    assert doc["stateValidationSummary"]["opening"] == rs.released_opening("identity_registry_shadow")
    assert rs.OPENING_KEY not in doc
    # R0, pinned by its own tests; #1027 S1 shotBeats (merged 2026-11-24), pinned by test_rc3_direction_core.
    r0_records = ("runConfig", "roomResolution", "bindingDetails", "shotBeats")
    assert golden._baseline_doc(doc) == {**{k: v for k, v in doc.items()
                                            if k not in ("derivedInputs", rs.ENFORCEMENT_KEY, *r0_records)},
                                         "stateValidationSummary": {k: v for k, v in doc["stateValidationSummary"].items()
                                                                    if k not in ("enforcement", "opening")}}
    with_rule = _golden_doc(RECORD)  # REF S03 has no posture item: CT07 at S1 demotes nothing there
    assert golden._baseline_doc(with_rule) == golden._baseline_doc(doc)


def _digest():
    doc = _golden_doc(RECORD)
    # R0's runConfig records the process's own configuration (the test process and a fresh one differ by design).
    doc.pop("runConfig", None)
    return hashlib.sha256(canon(doc).encode()).hexdigest()


def test_the_stored_snapshot_does_not_depend_on_the_hash_seed():
    here = _digest()
    code = "from tests.test_rc3_direction_enforcement import _digest; print(_digest())"
    for seed in ("0", "1", "4242"):
        done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True,
                              env={**os.environ, "PYTHONHASHSEED": seed}, timeout=300)
        assert done.returncode == 0, done.stderr[-2000:]
        assert done.stdout.strip().splitlines()[-1] == here, seed


# --- C-AC11: end to end, a job-made direction under a rule at S1 answered through the route ---------------------------


@pytest.fixture
def staged_s1(app_env, monkeypatch):  # noqa: F811
    """The answer route's whole v4 direction job (S03 staging the host sitting), staged under a record with CT07 at S1."""
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()
    monkeypatch.setattr(handler, "_read_time", lambda: READ_AT)

    async def getter(self):
        return copy.deepcopy(RECORD)

    monkeypatch.setattr(FakeRuns, "get_continuity_enforcement", getter)
    return _staged(app_env, monkeypatch)


def test_a_job_made_direction_under_a_rule_at_s1_is_answered_through_the_full_path(staged_s1):
    doc = staged_s1.doc
    assert rs.enforcement_of(doc)[1] == {"CT07": S1} and _posture(doc)["demoted"]["rules"] == ["CT07"]
    out = _answer(staged_s1, "keep_inherited")
    assert staged_s1.reads  # the inputs were read: an active direction takes the full path
    assert out["stateValidationSummary"]["enforcement"]["demotedItems"] == []
    assert _stored(staged_s1) == [out["answer"]]
