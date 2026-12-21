"""E-04c (E04B-D1 option b, E04B-D3; AC-R4, AC-E04B-6), with ``rc3_step3_planning_enabled`` on:

- the storyboard (05) compares the Step 3 package it builds now with the one its direction stored (E-03) and records
  ``step3Planning.directionPackage`` = ``{status: current | changed | unknown, changed, ids, reason, more}``. ``current``
  only on proof; a missing, unbuilt, unreadable or unreadable-to-compare stored package is ``unknown``; nothing blocks
  and the 05 request is the same whatever it says;
- the Direction submit route copies what the gate said onto the direction document (``step3Gate``: status, automatic
  or not, the override's time, reason and script IDs, never who), before the job is queued, a failed copy failing the
  start as a failed gate record does;
- the page config says the switch is on (``step3Planning``), only while it is.

The packages are real: built through the entry point from the QA-S1 Step 3 episode (``tests/rc4_e04_support.py``); the
end-to-end cases store the package with E-03's own direction job and read it back in the storyboard job. The switch off
is ``tests/test_rc4_e04c_off_baseline.py``. Offline and $0: no Firestore client is ever made (``no_firestore``).
"""

from __future__ import annotations

import ast
import copy
import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_approvals
from app.api.routes import rc3_direction_jobs as route
from app.core import rc3_script
from app.core import rc3_step3_gate as G
from app.core import rc3_step3_package as K
from app.services import rc3_direction_step3, rc4_render_pins
from app.workers.handlers import rc3_storyboard_generation as storyboard_handler
from tests import rc4_e04_support as w
from tests import test_rc3_step3_gate_route as gate_route
from tests import test_rc4_e04_planning_off_baseline as base
from tests.test_rc3_direction_handler import env  # noqa: F401 - env is a fixture
from tests.test_rc4_e04_planning import ON, package

APP = Path(__file__).resolve().parents[1] / "app"
SCRIPT = {"scenes": [w.E4_S1, w.E4_S2]}
RUN = {"script": SCRIPT, "views": {"scriptDigest": "sd"}, "source": w.source()}
DIRECTION_DOC = {"scriptDigest": "sd"}  # a direction made with the planning switch off (no step3Planning)
R = rc4_render_pins


@pytest.fixture(autouse=True)
def no_firestore(monkeypatch):
    """No test here may reach a Firestore client: the stored package is always given."""
    from app.services import firestore

    def refuse():
        raise AssertionError("a Firestore client was asked for")

    monkeypatch.setattr(firestore, "get_db", refuse)


def stored_doc(built: dict, *, status: str = "STORED", inputs: dict | None = None, **over) -> dict:
    """The document E-03 stores for a direction (``rc3_direction_generation._step3_record``) for ``built``."""
    doc = {"schema": built["schema"], "status": status, "digest": built["digest"],
           "versions": {k: p["version"] for k, p in built["pins"]["records"].items()},
           "inputs": inputs if inputs is not None else {"scriptDigest": "sd", "sourceKey": w.SOURCE_KEY,
                                                        "paragraphSplit": rc3_script.PARAGRAPH_SPLIT_LINE}}
    if status == "STORED":
        doc["packageJson"] = json.dumps(built, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    doc.update(over)
    return doc


def with_roles(built: dict, role: str) -> dict:
    """``built`` with every role changed (a role is no planning input) and its digest made again."""
    out = copy.deepcopy(built)
    out["roles"] = {k: role for k in out["roles"]}
    out["digest"] = K.digest(out)
    return out


def planned_doc(stored, **over) -> dict:
    """The direction document of a direction that planned from ``stored`` (E-04a's record: nothing refused, the
    package's digest), made on script ``sd``."""
    digest = stored.get("digest") if isinstance(stored, dict) and isinstance(stored.get("digest"), str) else "d0"
    return {"scriptDigest": "sd", "step3Planning": {"refused": None, "packageDigest": digest}, **over}


def compare(stored, built, run=RUN, direction_doc=None):
    return R.compare_direction_package(stored, built, run, planned_doc(stored) if direction_doc is None
                                       else direction_doc)


def unknown(reason):
    return {"status": "unknown", "changed": [], "ids": [], "reason": reason, "more": 0}


# --- the comparison ------------------------------------------------------------------------------------------------------


def test_the_same_package_is_current():
    built = package()
    assert compare(stored_doc(built), built) == {"status": "current", "changed": [], "ids": [], "reason": None,
                                                 "more": 0}
    assert compare(stored_doc(built, status="TOO_LARGE"), built)["status"] == "current"


def test_records_approved_since_the_direction_are_changed_by_key_and_named_by_script_id():
    earlier, now = package("none"), package()
    keys = K.changed_records(earlier, now)
    assert keys  # 하윤 and 미라 were approved after the direction
    got = compare(stored_doc(earlier), now)
    assert got["status"] == "changed" and got["changed"] == keys and got["reason"] is None
    assert {"C_HAYUN", "C_MIRA"} <= set(got["ids"]) and "C_DOGYEOM" not in got["ids"]
    assert all(now["lookup"][i]["recordKey"] in keys for i in got["ids"])


def test_a_role_change_alone_is_current_with_the_whole_package_and_never_current_from_versions_alone():
    built = package()
    later = with_roles(built, "extra")
    assert later["digest"] != built["digest"] and K.changed_records(built, later) == []
    assert compare(stored_doc(built), later)["status"] == "current"
    assert compare(stored_doc(built, status="TOO_LARGE"), later) == unknown("TOO_LARGE")


def test_too_large_compares_the_pinned_versions():
    earlier, now = package("none"), package()
    got = compare(stored_doc(earlier, status="TOO_LARGE"), now)
    assert got["status"] == "changed" and got["changed"] == sorted(now["pins"]["records"])
    assert {"C_HAYUN", "C_MIRA"} <= set(got["ids"])
    # One record's version moved on, the other's did not: only that one is named.
    one = next(iter(now["pins"]["records"]))
    stale = stored_doc(now, status="TOO_LARGE", digest="other")
    stale["versions"][one] -= 1
    assert compare(stale, now)["changed"] == [one]
    gone = stored_doc(now, status="TOO_LARGE", digest="other", versions={**stale["versions"], "rec_gone": 1})
    gone["versions"][one] += 2  # a version ahead of the one built now differs too
    assert compare(gone, now)["changed"] == sorted([one, "rec_gone"])


@pytest.mark.parametrize("what", ["script", "source", "split", "direction_made_on", "no_inputs"])
def test_other_inputs_compare_versions_only(what):
    """A beat edit, a text read again, another split, or E04B-S-I2 (the direction planned on a script other than the
    one it was made on): ``changed_records`` would compare different scripts or texts, so only versions are compared."""
    built = package()
    run, made_on = copy.deepcopy(RUN), {}
    inputs = {"scriptDigest": "sd", "sourceKey": w.SOURCE_KEY, "paragraphSplit": rc3_script.PARAGRAPH_SPLIT_LINE}
    if what == "script":
        run["views"]["scriptDigest"] = "sd2"
    elif what == "source":
        run["source"] = {**run["source"], "s3Key": "other.txt"}
    elif what == "split":
        run["source"] = {k: v for k, v in run["source"].items() if k != "paragraphSplit"}
    elif what == "direction_made_on":
        made_on = {"scriptDigest": "sd0"}
    stored = stored_doc(with_roles(built, "extra"), inputs=None if what == "no_inputs" else inputs)
    if what == "no_inputs":
        del stored["inputs"]
    assert compare(stored, built, run, planned_doc(stored, **made_on)) == unknown("INPUTS_CHANGED")
    older = stored_doc(package("none"), inputs=inputs)
    got = compare(older, built, run, planned_doc(older, **made_on))
    assert got["status"] == "changed" and got["changed"] == sorted(built["pins"]["records"])
    # Unchanged inputs and a direction with no script digest of its own (legacy): the whole package is compared.
    legacy = stored_doc(with_roles(built, "extra"))
    doc = planned_doc(legacy)
    del doc["scriptDigest"]
    assert compare(legacy, built, RUN, doc)["status"] == "current"


@pytest.mark.parametrize("case", ["missing", "source_unavailable", "failed", "schema", "not_a_map", "no_digest",
                                  "versions", "versions_keys", "json", "json_list", "json_digest", "body_digest",
                                  "no_body", "built_broken"])
def test_what_cannot_be_compared_is_unknown_never_current(case):
    built = package()
    stored = stored_doc(with_roles(built, "extra"))  # would be current if it could be read
    body = json.loads(stored["packageJson"])
    expected = "UNREADABLE"
    if case == "missing":
        stored, expected = None, "MISSING"
    elif case in ("source_unavailable", "failed"):
        stored, expected = {"schema": K.SCHEMA, "status": case.upper(), "code": "X"}, "NOT_BUILT"
    elif case == "schema":
        stored["schema"] = "rc3.step3.package.v9"
    elif case == "not_a_map":
        stored = ["STORED"]
    elif case == "no_digest":
        del stored["digest"]
    elif case == "versions":
        stored["versions"] = ["v"]
    elif case == "versions_keys":
        stored["versions"] = {1: 1}
    elif case == "json":
        stored["packageJson"] = stored["packageJson"][:-1]
    elif case == "json_list":
        stored["packageJson"] = "[]"
    elif case == "json_digest":
        stored["packageJson"] = json.dumps({**body, "digest": "x"})
    elif case == "body_digest":
        body["entries"] = {}
        stored["packageJson"] = json.dumps(body)  # its digest field no longer is its own
    elif case == "no_body":
        del stored["packageJson"]
    elif case == "built_broken":
        built = {"digest": "other"}
    assert compare(stored, built) == unknown(expected)


def test_a_v1_package_stored_before_the_amendment_is_compared():
    built = package()
    v1 = {k: v for k, v in built.items() if k not in ("roles", "kinds", "undecidedRules")}
    v1["schema"] = K.SCHEMA_V1
    v1["digest"] = K.digest(v1)
    assert compare(stored_doc(v1), built)["status"] == "current"
    got = compare(stored_doc(v1, status="TOO_LARGE"), built)
    assert got == unknown("TOO_LARGE")


def test_the_lists_are_capped_and_what_is_over_is_counted():
    built = package()
    many = {f"rec_{i:03d}": 1 for i in range(150)}
    got = compare(stored_doc(built, status="TOO_LARGE", digest="other", versions={**many}), built)
    assert got["status"] == "changed" and len(got["changed"]) == R.MOST_CHANGED
    total = 150 + len(built["pins"]["records"])
    assert got["more"] == total - R.MOST_CHANGED
    assert got["changed"] == sorted([*many, *built["pins"]["records"]])[:R.MOST_CHANGED]


def test_the_record_holds_keys_ids_and_codes_never_a_text_or_a_role():
    got = compare(stored_doc(package("none")), package())
    text = json.dumps(got, ensure_ascii=False)
    for word in (*w.KOREAN_FACTS, "main", "supporting", "extra", "role", "black", "uniform"):
        assert word not in text, word
    assert set(got) == {"status", "changed", "ids", "reason", "more"}


@pytest.mark.asyncio
async def test_the_read_is_of_the_directions_own_document_and_a_failed_read_is_unknown(monkeypatch):
    built, asked = package(), []

    async def get_package(project_id, run_id, direction_id):
        asked.append((project_id, run_id, direction_id))
        return stored_doc(built)

    monkeypatch.setattr(rc3_direction_step3, "get_package", get_package)
    doc = planned_doc(stored_doc(built))
    assert (await R.direction_package("p", "r", "d", built, RUN, doc))["status"] == "current"
    assert asked == [("p", "r", "d")]

    async def boom(*_a):
        raise RuntimeError("read failed")

    monkeypatch.setattr(rc3_direction_step3, "get_package", boom)
    assert await R.direction_package("p", "r", "d", built, RUN, doc) == unknown("READ_FAILED")


@pytest.mark.asyncio
async def test_get_package_reads_the_package_path(monkeypatch):
    from app.services import firestore

    asked = []

    class Snap:
        exists, to_dict = True, staticmethod(lambda: {"status": "STORED"})

    class Doc:
        def __init__(self, path):
            asked.append(path)

        async def get(self):
            return Snap()

    monkeypatch.setattr(firestore, "get_db", lambda: SimpleNamespace(document=Doc))
    assert await rc3_direction_step3.get_package("p", "r", "d") == {"status": "STORED"}
    Snap.exists = False
    assert await rc3_direction_step3.get_package("p", "r", "d") is None
    assert asked == [rc3_direction_step3.package_path("p", "r", "d")] * 2


# --- the storyboard job, end to end from E-03's stored package --------------------------------------------------------


async def _direction_stored(env, monkeypatch, world, *, on=ON):  # noqa: F811
    """``(the document E-03's own direction job stores for the four E-04 scenes in world, the direction's own
    step3Planning record)``: made with the planning switch on unless ``on=()`` (then the record is None)."""
    _, job = await base.direction_requests(env, monkeypatch, "v4_records_on", world=world, on=on)
    [(_, _, _, doc)] = job.puts
    planning = copy.deepcopy(env.runs.doc.get("step3Planning"))
    env.runs.doc.pop("step3Planning", None)  # the next direction of the same test starts without it
    return doc, planning


# A direction that planned from a package whose stored copy the test gives (or not).
PLANNED = {"refused": None, "packageDigest": "d0"}


def _storyboard(monkeypatch, stored, planning=None, **kw):
    """The storyboard job against a direction whose own ``step3Planning`` record is ``planning`` (None: none)."""
    job = base.StoryboardJob(monkeypatch, {"records": True, "scenes": base.ALL_SCENES}, on=ON, **kw)
    job.stored = stored
    if planning is not None:
        job.runs.direction["step3Planning"] = copy.deepcopy(planning)
    return job


def _record(job):
    return next(x["step3Planning"] for x in job.runs.writes if "step3Planning" in x)


@pytest.mark.asyncio
@pytest.mark.parametrize(("direction_world", "status"), [("main", "current"), ("none", "changed")])
async def test_the_storyboard_compares_with_the_package_e03_stored(env, monkeypatch, direction_world, status):  # noqa: F811
    stored, planning = await _direction_stored(env, monkeypatch, direction_world)
    assert stored["status"] == "STORED" and stored["inputs"]["scriptDigest"] == "sd"
    assert planning["refused"] is None and planning["packageDigest"] == stored["digest"]  # 03 planned from it
    job = _storyboard(monkeypatch, stored, planning)
    assert (await job.run())["status"] == "completed"
    assert job.stored_reads == [(w.PROJECT_ID, "run-1", "dir-1")]
    got = _record(job)[R.DIRECTION_PACKAGE_FIELD]
    assert got["status"] == status
    if status == "changed":
        assert {"C_HAYUN", "C_MIRA"} <= set(got["ids"]) and got["changed"]
    else:
        assert got == {"status": "current", "changed": [], "ids": [], "reason": None, "more": 0}


@pytest.mark.asyncio
async def test_the_05_request_is_the_same_whatever_the_comparison_says(env, monkeypatch):  # noqa: F811
    sent = {}
    for name, (stored, planning) in (("current", await _direction_stored(env, monkeypatch, "main")),
                                     ("changed", await _direction_stored(env, monkeypatch, "none")),
                                     ("missing", (None, PLANNED)), ("garbage", ({"schema": "x"}, PLANNED)),
                                     ("not_planned", ({"schema": "x"}, None))):
        job = _storyboard(monkeypatch, stored, planning)
        assert (await job.run())["status"] == "completed"
        sent[name] = base.hashes(job.sent)
        assert _record(job)[R.DIRECTION_PACKAGE_FIELD]["status"] == {
            "current": "current", "changed": "changed"}.get(name, "unknown")
        # The rest of the planning record is E-04a's, unchanged.
        assert set(_record(job)) == {"schema", "language", "refused", "packageDigest", "storyboard",
                                     R.DIRECTION_PACKAGE_FIELD}
    assert sent["current"] == sent["changed"] == sent["missing"] == sent["garbage"] == sent["not_planned"]


@pytest.mark.asyncio
async def test_a_failed_read_of_the_stored_package_never_fails_the_storyboard(monkeypatch):
    job = _storyboard(monkeypatch, None, PLANNED)

    async def boom(*_a):
        raise RuntimeError("read failed")

    monkeypatch.setattr(rc3_direction_step3, "get_package", boom)
    assert (await job.run())["status"] == "completed" and job.queue.failures == []
    assert _record(job)[R.DIRECTION_PACKAGE_FIELD] == unknown("READ_FAILED")
    assert _record(job)["storyboard"]["sent"]  # the looks were still sent


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["closed", "frozen", "person_refused", "person_unknown", "no_source"])
async def test_with_no_package_built_the_stored_one_is_never_read(monkeypatch, case):
    kw = {}
    if case == "closed":
        job = base.StoryboardJob(monkeypatch, base.STORYBOARD_CASES["storyboard_records_off"], on=ON)
    else:
        if case == "frozen":
            kw["project_id"] = "IvPqLgt2BOLTYtxQHMAu"
        if case == "person_refused":
            kw["access"] = False
        job = base.StoryboardJob(monkeypatch, base.STORYBOARD_CASES["storyboard_records_on"], on=ON, **kw)
    if case == "person_unknown":
        async def boom(project_id, user):
            raise RuntimeError("users read failed")
        monkeypatch.setattr(storyboard_handler, "has_project_access", boom)
    if case == "no_source":
        job.runs.run["source"] = {}
    job.stored = {"schema": K.SCHEMA, "status": "STORED"}
    assert (await job.run())["status"] == "completed"
    assert job.stored_reads == []
    assert _record(job)[R.DIRECTION_PACKAGE_FIELD] == unknown("NO_PACKAGE")
    # Nothing is added to the 05 request on any of these paths (round-3 survivor: the looks value at a refusal).
    off = base.recorded()["cases"]["storyboard_records_off" if case == "closed" else "storyboard_records_on"]
    assert base.hashes(job.sent) == off


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["identity_unreadable", "build_failed"])
async def test_a_later_refusal_still_records_the_comparison(monkeypatch, case):
    kw = {}
    if case == "identity_unreadable":
        async def unreadable(project_id):
            raise RuntimeError("identity read failed")
        kw["identity"] = unreadable
    job = _storyboard(monkeypatch, None, PLANNED, **kw)
    if case == "build_failed":
        def broken(*_a, **_k):
            raise KeyError("x")
        monkeypatch.setattr(storyboard_handler.rc3_step3_planning, "storyboard_block", broken)
    assert (await job.run())["status"] == "completed"
    record = _record(job)
    assert record["refused"] in (storyboard_handler.STEP3_IDENTITY_UNREADABLE, storyboard_handler.STEP3_BUILD_FAILED)
    assert record[R.DIRECTION_PACKAGE_FIELD] == unknown("MISSING") and job.stored_reads


def test_the_handler_compares_after_building_and_before_the_identity_read_and_never_names_the_package():
    path = APP / "workers" / "handlers" / "rc3_storyboard_generation.py"
    text = path.read_text(encoding="utf-8")
    assert "rc3_step3_package" not in text and "rc3_step3_store" not in text and "read_for_package" not in text
    assert "get_package" not in text and "packageJson" not in text  # the read and the body are the render pins'
    fn = next(n for n in ast.parse(text).body if isinstance(n, ast.AsyncFunctionDef) and n.name == "_step3_looks")
    first = {}
    for node in ast.walk(fn):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute | ast.Name):
            first.setdefault(node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id,
                             (node.lineno, node.col_offset))
    # Phase B review L-7: the identity read goes through the job's memo (``rc4_identity_records.read``).
    order = [first[n] for n in ("package_for", "direction_package", "read", "storyboard_block")]
    assert order == sorted(order)
    reads = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "read"]
    assert [ast.unparse(r.func) for r in reads] == ["rc4_identity_records.read"]  # the one "read" is the identity read


# --- the Direction submit route: the copy on the direction --------------------------------------------------------------


class _Order:
    """What the route did, in order: the gate record, the direction writes and the queue."""

    def __init__(self, monkeypatch, world, *, copy_error=None):
        self.events = []
        runs_class = type(route.get_rc3_run_service())
        queue = route.process_rc3_direction_job
        put = rc3_direction_step3.put_gate
        order = self

        class Runs(runs_class):
            async def update_direction(self, project_id, run_id, direction_id, fields):
                order.events.append(("update", direction_id, copy.deepcopy(fields)))
                if copy_error is not None and G.DIRECTION_FIELD in fields:
                    raise copy_error
                await super().update_direction(project_id, run_id, direction_id, fields)

        class Task:
            async def kiq(self, job_id):
                order.events.append(("queued", job_id))
                await queue.kiq(job_id)

        async def put_gate(project_id, run_id, direction_id, doc):
            order.events.append(("gate", direction_id))
            await put(project_id, run_id, direction_id, doc)

        monkeypatch.setattr(route, "get_rc3_run_service", lambda: Runs())
        monkeypatch.setattr(route, "process_rc3_direction_job", Task())
        monkeypatch.setattr(rc3_direction_step3, "put_gate", put_gate)


def _copies(order):
    return [(e[1], e[2][G.DIRECTION_FIELD]) for e in order.events if e[0] == "update" and G.DIRECTION_FIELD in e[2]]


@pytest.mark.asyncio
@pytest.mark.parametrize(("verdict", "auto"), [("READY", False), ("WARN", False), ("READY", True)])
async def test_a_start_the_gate_let_go_is_copied_onto_its_direction_before_it_is_queued(
        monkeypatch, rc3_project_access_allowed, verdict, auto):
    world = gate_route.World(monkeypatch, verdict={"READY": gate_route.READY, "WARN": gate_route.WARN}[verdict])
    order = _Order(monkeypatch, world)
    await route.submit_rc3_direction_job(gate_route.request(auto=auto), gate_route.USER)
    assert _copies(order) == [("job-1", {"status": verdict, "auto": auto, "override": None})]
    assert [e[0] for e in order.events] == ["gate", "update", "queued"]
    assert world.updates == [("job-1", {G.DIRECTION_FIELD: {"status": verdict, "auto": auto, "override": None}})]


@pytest.mark.asyncio
async def test_an_overridden_stop_is_copied_with_when_the_reason_and_the_ids_never_who(
        monkeypatch, rc3_project_access_allowed):
    world = gate_route.World(monkeypatch, verdict=gate_route.STOP)
    order = _Order(monkeypatch, world)
    await route.submit_rc3_direction_job(
        gate_route.request(override={"reason": f" {gate_route.REASON}  ", "ids": ["C_MIRA", "C_EXTRA"]}),
        gate_route.USER)
    [(direction, copied)] = _copies(order)
    [(_, _, _, record)] = world.puts
    assert direction == "job-1" and copied["status"] == "STOP" and copied["auto"] is False
    override = copied["override"]
    assert set(override) == {"at", "reason", "ids"}
    assert override == {"at": record["override"]["at"], "reason": gate_route.REASON, "ids": ["C_MIRA"]}
    assert isinstance(override["at"], datetime) and override["at"].tzinfo is not None
    assert "u1" not in json.dumps(copied, default=str) and "by" not in override
    assert [e[0] for e in order.events] == ["gate", "update", "queued"]


@pytest.mark.asyncio
async def test_a_stop_and_a_refused_start_copy_nothing(monkeypatch, rc3_project_access_allowed):
    world = gate_route.World(monkeypatch, verdict=gate_route.STOP)
    order = _Order(monkeypatch, world)
    with pytest.raises(HTTPException):
        await route.submit_rc3_direction_job(gate_route.request(), gate_route.USER)
    assert order.events == [] and world.updates == []


@pytest.mark.asyncio
async def test_a_copy_that_cannot_be_written_fails_the_start_and_queues_nothing(monkeypatch, rc3_project_access_allowed):
    world = gate_route.World(monkeypatch, verdict=gate_route.STOP)
    order = _Order(monkeypatch, world, copy_error=RuntimeError("write failed"))
    with pytest.raises(RuntimeError):
        await route.submit_rc3_direction_job(
            gate_route.request(override={"reason": gate_route.REASON, "ids": ["C_MIRA"]}), gate_route.USER)
    assert world.queued == [] and ("queued", "job-1") not in order.events
    assert world.updates[-1][1]["status"] == "failed" and world.failed_jobs == [("job-1", "step3_gate", False)]


def test_the_copy_is_made_from_the_record_only():
    at = datetime(2026, 12, 4)
    record = G.record({**gate_route.STOP, "scriptDigest": "sd"}, by="u9", at=at, auto=False, reason="r" * 12,
                      ids=["C_MIRA", "X"])
    assert G.direction_copy(record) == {"status": "STOP", "auto": False,
                                        "override": {"at": at, "reason": "r" * 12, "ids": ["C_MIRA"]}}
    ready = G.record({**gate_route.READY, "scriptDigest": "sd"}, by="u9", at=at, auto=True)
    assert G.direction_copy(ready) == {"status": "READY", "auto": True, "override": None}
    assert G.direction_copy(record)["override"]["ids"] is not record["override"]["ids"]


# --- the page config -----------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [False, True])
async def test_the_config_says_the_planning_switch_only_while_it_is_on(monkeypatch, on):
    monkeypatch.setattr(rc3_approvals.get_settings(), "rc3_step3_planning_enabled", on)
    config = await rc3_approvals.rc3_config(SimpleNamespace(uid="u1", role="user"))
    if on:
        assert config["step3Planning"] is True
    else:
        assert "step3Planning" not in config


# --- added after the diff-scoped campaign on ee48fd63b (survivors in rc4_render_pins) ---------------------------------


def test_the_record_field_and_the_cap_are_the_ones_the_page_and_the_packet_name():
    """The page reads ``step3Planning.directionPackage``; the cap is 100 (00-scope AD4)."""
    assert R.DIRECTION_PACKAGE_FIELD == "directionPackage" and R.MOST_CHANGED == 100


def test_more_counts_what_was_left_out_of_both_lists():
    got = R._direction_record("changed", changed=[f"rec_{i:03d}" for i in range(150)],
                              ids=[f"C_{i:03d}" for i in range(120)])
    assert len(got["changed"]) == len(got["ids"]) == 100 and got["more"] == 50 + 20


def test_a_direction_document_that_is_not_a_map_did_not_plan():
    built = package()
    assert R.compare_direction_package(stored_doc(built), built, RUN, None) == unknown("NOT_PLANNED")
    assert R.compare_direction_package(stored_doc(built), built, RUN, ["x"]) == unknown("NOT_PLANNED")


def test_what_cannot_be_compared_or_read_is_logged_with_its_cause(monkeypatch, caplog):
    import asyncio
    import logging

    built = package()
    with caplog.at_level(logging.WARNING, logger=R.logger.name):
        compare(stored_doc(built, digest="other", packageJson="{"), built)
    [record] = [r for r in caplog.records if "stored Step 3 package could not be compared" in r.getMessage()]
    assert "the direction's stored Step 3 package" in record.getMessage()
    assert record.exc_info and isinstance(record.exc_info[1], json.JSONDecodeError)  # the cause, not a bare flag
    caplog.clear()

    async def boom(*_a):
        raise RuntimeError("read failed")

    monkeypatch.setattr(rc3_direction_step3, "get_package", boom)
    with caplog.at_level(logging.WARNING, logger=R.logger.name):
        asyncio.run(R.direction_package("p", "r", "dir-9", built, RUN, planned_doc(stored_doc(built))))
    [record] = [r for r in caplog.records if "dir-9" in r.getMessage()]
    assert record.getMessage() == "[RC4-PINS] the stored Step 3 package of direction dir-9 could not be read"
    assert record.exc_info and str(record.exc_info[1]) == "read failed"


def test_the_direction_field_is_the_one_the_page_reads():
    """The page reads ``direction.step3Gate`` (``Step3DirectionMark``); survivor of the gate-core campaign."""
    assert G.DIRECTION_FIELD == "step3Gate"


@pytest.mark.asyncio
@pytest.mark.parametrize(("direction_world", "logged"), [("main", False), ("none", True)])
async def test_a_changed_direction_is_logged_and_a_current_one_is_not(env, monkeypatch, caplog,  # noqa: F811
                                                                     direction_world, logged):
    import logging

    stored, planning = await _direction_stored(env, monkeypatch, direction_world)
    job = _storyboard(monkeypatch, stored, planning)
    with caplog.at_level(logging.WARNING, logger=storyboard_handler.logger.name):
        assert (await job.run())["status"] == "completed"
    changed = _record(job)[R.DIRECTION_PACKAGE_FIELD]["changed"]
    lines = [r.getMessage() for r in caplog.records if "changed since direction" in r.getMessage()]
    assert lines == ([f"[RC3-STORYBOARD] sb-1: {len(changed)} Step 3 record(s) changed since direction dir-1 was "
                      "planned; recorded, not refused"] if logged else [])



# --- fix pass E04C-R-M1: only a direction that planned from the stored package is compared ---------------------------


@pytest.mark.asyncio
async def test_r4a_a_direction_made_with_the_planning_switch_off_is_not_planned(env, monkeypatch):  # noqa: F811
    """The reviewer's probe R4a as a test: E-03 stores its package whatever the planning switch says, but a direction
    made while the switch was off sent 03 nothing of it (the off-baseline request) and has no step3Planning record.
    The storyboard, made after the switch is turned on, must not call it current: unknown, NOT_PLANNED, and the
    stored package is not read."""
    sent, job = await base.direction_requests(env, monkeypatch, "v4_records_on")  # planning off, records on
    assert sent == base.recorded()["cases"]["v4_records_on"]
    [(_, _, _, stored)] = job.puts
    assert stored["status"] == "STORED" and "step3Planning" not in env.runs.doc
    sb = _storyboard(monkeypatch, stored, planning=None)
    assert (await sb.run())["status"] == "completed"
    assert _record(sb)[R.DIRECTION_PACKAGE_FIELD] == unknown("NOT_PLANNED") and sb.stored_reads == []


@pytest.mark.asyncio
async def test_a_direction_whose_planning_reads_were_refused_is_not_planned(env, monkeypatch):  # noqa: F811
    """With the switch on, a direction whose planning reads failed (BUILD_FAILED) still has its package stored and
    its digest recorded, but sent 03 nothing of it: unknown, NOT_PLANNED, nothing read."""
    from app.core import rc3_step3_planning as P

    def broken(*_a, **_k):
        raise KeyError("x")

    with pytest.MonkeyPatch.context() as only_here:  # the direction's planning reads fail; the storyboard's do not
        only_here.setattr(P, "direction_block", broken)
        stored, planning = await _direction_stored(env, monkeypatch, "main")
    assert planning["refused"] == "BUILD_FAILED" and planning["packageDigest"] == stored["digest"]
    sb = _storyboard(monkeypatch, stored, planning)
    assert (await sb.run())["status"] == "completed"
    assert _record(sb)[R.DIRECTION_PACKAGE_FIELD] == unknown("NOT_PLANNED") and sb.stored_reads == []


@pytest.mark.parametrize("planning", [None, {}, {"refused": "NO_PACKAGE", "packageDigest": None},
                                      {"refused": "BUILD_FAILED", "packageDigest": "D"},
                                      {"refused": None, "packageDigest": None}, {"refused": None, "packageDigest": ""},
                                      {"refused": None, "packageDigest": 7}, "planned"])
def test_only_a_record_that_refused_nothing_and_names_a_digest_is_planning(planning):
    built = package()
    stored = stored_doc(built)
    doc = {"scriptDigest": "sd", **({} if planning is None else {"step3Planning": planning})}
    assert compare(stored, built, RUN, doc) == unknown("NOT_PLANNED")
    assert compare(stored, built, RUN, planned_doc(stored))["status"] == "current"


def test_a_stored_package_other_than_the_one_the_direction_planned_from_is_not_compared():
    """An earlier attempt's package left behind (a retried direction whose second write failed), or any stored package
    whose digest is not the one 03 recorded: unknown, OTHER_PACKAGE, never current or changed."""
    built, older = package(), package("none")
    for stored in (stored_doc(built), stored_doc(older), stored_doc(older, status="TOO_LARGE")):
        doc = {"scriptDigest": "sd", "step3Planning": {"refused": None, "packageDigest": "another"}}
        assert compare(stored, built, RUN, doc) == unknown("OTHER_PACKAGE")


def test_a_direction_that_planned_but_has_nothing_stored_is_missing():
    built = package()
    assert compare(None, built, RUN, planned_doc(None)) == unknown("MISSING")
    assert compare(None, built, RUN, DIRECTION_DOC) == unknown("NOT_PLANNED")
