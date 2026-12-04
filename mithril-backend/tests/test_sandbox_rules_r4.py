"""Sandbox rules revision 4: the job queue (SR-20, P4j-SW-5, P4k-SW-4) and who may put a project in a series
(P4i-O-3, SR-26's root). Checked on the proposed rules (``tests/candidate_rules.py``, revision 4 by default).

**The job queue (SR-20).** Only the Python backend writes ``job_queue`` (service account, no rules). Clients read it in
three ways, and in no other (``src/``, 2026-12-05):
- one job by its ID (``getDoc`` / ``onSnapshot`` of ``job_queue/{id}``), and its ``human_review/{gate}``;
- the browser's job trackers: queries pinned by equality to one project (``project_id ==``, with ``type`` and the RC3
  run, direction, storyboard and plan IDs), or to one tool session (``session_id ==`` a random UUID, with ``type``);
- the Next.js server's video-file access check: ``s3_file_name ==`` one name, or ``in`` a chunk of names;
- one job's ``eval_scores`` (score badges, judge verdicts), and the admin QA queue's collection-group query of the
  flagged verdicts (``verdict in ['fail', 'needs_human_review']``) across every job.
Every other listing is refused: the whole queue, a query by type, run or user alone, a range or inequality on the
pinned field, a project that does not exist, a short session ID, a collection-group query of every score, and any
``eval_scores`` read outside ``job_queue`` (A09-R-I1; a flagged-verdict list there stays possible, and nothing writes
there). Rules are not filters, so such a query is refused
whole. Without an identity (blocker B) the rules cannot tell whether the caller owns the project they name.

No client may write a job (create, update, delete, by commit): also checked statically and as a black box by
``test_rc3_step3_rules_a09.py::test_the_proposed_rules_keep_bindings_and_jobs_closed``.

**Who may put a project in a series (P4i-O-3).** The identity-free half of "an owner may name only a series they own":
a project created in a series, or one that joins or switches a series, must name an existing series whose ``ownerId``
is the project's ``ownerId``. Leaving a series, keeping it and every other field stay as they were. The server (service
account) is not bound by it. The Q13-a membership guard (A-09) still refuses any change for a project with Step 3 records.

Run with an emulator:

    FIRESTORE_EMULATOR_HOST=127.0.0.1:8096 python -m pytest -q -rs tests/test_sandbox_rules_r4.py
"""

from __future__ import annotations

import uuid

from tests.candidate_rules import candidate_rules
from tests.deployed_rules import report_source
from tests.test_rc3_source_binding_rules import CALLERS, _call, _doc, _value, emulator
from tests.test_rc3_step3_rules_a09 import _load, _server

SESSION = "0f8e9a52-3c1d-4b7e-9a6f-2d5c8e1b4a70"  # a uuid4, as the tools make them
OTHER_SESSION = "7d2b6c14-91ae-4f30-8c55-e0a3b9f61d28"
# The session rule's floor is 32 characters (a uuid4 has 36): 32 is allowed, 31 refused (review R4-R-I1).
FLOOR_SESSION, BELOW_FLOOR_SESSION = "s" * 32, "s" * 31
JOBS = {
    "job_queue/j1": dict(id="j1", project_id="p1", user_id="u1", type="image", status="pending", s3_file_name="a.mp4"),
    "job_queue/j2": dict(id="j2", project_id="p2", user_id="u2", type="rc3_script", status="completed",
                         rc3_run_id="run-1"),
    "job_queue/j3": dict(id="j3", user_id="u1", type="panel", status="pending", session_id=SESSION),
    "job_queue/j1/human_review/g1": dict(decision="approve"),
    "job_queue/j1/eval_scores/judge_g1": dict(gate="g1", verdict="fail", sampled=True),
    "job_queue/j2/eval_scores/schema": dict(gate="schema", verdict="pass"),
    # nothing writes scores anywhere else; a stray one must stay unreadable (A09-R-I1)
    "projects/p1/rc3Runs/run-1/eval_scores/stray": dict(gate="g1", verdict="fail"),
}
QUEUE_PARENTS = {"projects/p1": dict(ownerId="u1", name="one"), "projects/p2": dict(ownerId="u2", name="two")}


def _filter(field: str, op: str, value) -> dict:
    return {"fieldFilter": {"field": {"fieldPath": field}, "op": op, "value": _value(value)}}


def _query(*filters: dict, group: bool = False, order: str | None = None, collection: str = "job_queue") -> dict:
    query: dict = {"from": [{"collectionId": collection, **({"allDescendants": True} if group else {})}]}
    if filters:
        query["where"] = filters[0] if len(filters) == 1 else {"compositeFilter": {"op": "AND", "filters": list(filters)}}
    if order:
        query["orderBy"] = [{"field": {"fieldPath": order}, "direction": "ASCENDING"}]
    return {"structuredQuery": query}


P1 = _filter("project_id", "EQUAL", "p1")
# Every read the app makes, as (what, method, path under the documents root, body): each must be allowed. One more row
# pins the session floor from below.
APP_READS = [
    ("get a job", "GET", "job_queue/j1", None),
    ("get a job's human review", "GET", "job_queue/j1/human_review/g1", None),
    ("list a job's scores", "POST", "job_queue/j1:runQuery", _query(collection="eval_scores")),
    ("list a job's sampled scores", "POST", "job_queue/j1:runQuery",
     _query(_filter("sampled", "EQUAL", True), collection="eval_scores")),
    ("a project's jobs", "POST", ":runQuery", _query(P1)),
    ("a project's jobs of one type", "POST", ":runQuery", _query(P1, _filter("type", "EQUAL", "image"))),
    ("a project's jobs of some types", "POST", ":runQuery",
     _query(P1, _filter("type", "IN", ["id_converter_glossary", "id_converter_batch"]))),
    ("a project's RC3 clip jobs", "POST", ":runQuery", _query(
        _filter("project_id", "EQUAL", "p2"), _filter("type", "EQUAL", "rc3_clip"), _filter("rc3_run_id", "EQUAL", "run-1"),
        _filter("rc3_direction_id", "EQUAL", "d1"), _filter("rc3_storyboard_id", "EQUAL", "sb1"),
        _filter("rc3_plan_id", "EQUAL", "plan1"))),
    ("a tool session's jobs", "POST", ":runQuery",
     _query(_filter("session_id", "EQUAL", SESSION), _filter("type", "EQUAL", "panel"))),
    ("another tool session's jobs (none yet)", "POST", ":runQuery",
     _query(_filter("session_id", "EQUAL", OTHER_SESSION), _filter("type", "EQUAL", "style_converter"))),
    # not a read the app makes: the floor's lowest allowed length, so the boundary is pinned both ways
    ("a session ID of exactly 32 characters", "POST", ":runQuery", _query(_filter("session_id", "EQUAL", FLOOR_SESSION))),
    ("the job of one output file", "POST", ":runQuery", _query(_filter("s3_file_name", "EQUAL", "a.mp4"))),
    ("the jobs of a chunk of output files", "POST", ":runQuery",
     _query(_filter("s3_file_name", "IN", ["a.mp4", "b.mp4", "c.mp4"]))),
    ("the admin QA queue's flagged verdicts", "POST", ":runQuery", _query(
        _filter("gate", "IN", ["g1", "g2"]), _filter("verdict", "IN", ["fail", "needs_human_review"]),
        group=True, collection="eval_scores")),
]
# Listings no page makes, across projects or of the whole queue: each must be refused.
FOREIGN_READS = [
    ("the whole queue", "POST", ":runQuery", _query()),
    ("the whole queue, ordered by project", "POST", ":runQuery", _query(order="project_id")),
    ("the whole queue as a collection group", "POST", ":runQuery", _query(group=True)),
    ("a project's jobs as a collection group", "POST", ":runQuery", _query(P1, group=True)),
    ("every job of one type", "POST", ":runQuery", _query(_filter("type", "EQUAL", "rc3_script"))),
    ("every job of one user", "POST", ":runQuery", _query(_filter("user_id", "EQUAL", "u1"))),
    ("the jobs of one run, without its project", "POST", ":runQuery", _query(_filter("rc3_run_id", "EQUAL", "run-1"))),
    ("the jobs of a project that does not exist", "POST", ":runQuery", _query(_filter("project_id", "EQUAL", "ghost"))),
    ("every project's jobs by a range", "POST", ":runQuery", _query(_filter("project_id", "GREATER_THAN", ""))),
    ("every project's jobs but one", "POST", ":runQuery", _query(_filter("project_id", "NOT_EQUAL", "p1"))),
    ("a short session ID", "POST", ":runQuery", _query(_filter("session_id", "EQUAL", "abc"))),
    ("a session ID of 31 characters", "POST", ":runQuery", _query(_filter("session_id", "EQUAL", BELOW_FLOOR_SESSION))),
    ("every session's jobs by a range", "POST", ":runQuery", _query(_filter("session_id", "GREATER_THAN", ""))),
    ("every file's job by a range", "POST", ":runQuery", _query(_filter("s3_file_name", "GREATER_THAN", ""))),
    ("every file's job but none", "POST", ":runQuery", _query(_filter("s3_file_name", "NOT_EQUAL", ""))),
    ("an empty file name", "POST", ":runQuery", _query(_filter("s3_file_name", "EQUAL", ""))),
    ("every job's scores as a collection group", "POST", ":runQuery", _query(group=True, collection="eval_scores")),
    ("every job's passing scores", "POST", ":runQuery",
     _query(_filter("verdict", "IN", ["fail", "pass"]), group=True, collection="eval_scores")),
    ("every job's scores of one gate", "POST", ":runQuery",
     _query(_filter("gate", "IN", ["g1"]), group=True, collection="eval_scores")),
    # a disjunct on another field must not widen the group rule (review R4-R-L3)
    ("every job's sampled scores", "POST", ":runQuery",
     _query(_filter("sampled", "EQUAL", True), group=True, collection="eval_scores")),
    ("every job's passing scores, by equality", "POST", ":runQuery",
     _query(_filter("verdict", "EQUAL", "pass"), group=True, collection="eval_scores")),
    ("every job's passing or not-applicable scores", "POST", ":runQuery",
     _query(_filter("verdict", "IN", ["pass", "not_applicable"]), group=True, collection="eval_scores")),
    ("a score outside the job queue", "GET", "projects/p1/rc3Runs/run-1/eval_scores/stray", None),
    ("the scores outside the job queue", "POST", "projects/p1/rc3Runs/run-1:runQuery", _query(collection="eval_scores")),
]


def _seed_queue(docs: str) -> None:
    for path, fields in {**QUEUE_PARENTS, **JOBS}.items():
        assert _server("PATCH", f"{docs}/{path}", _doc(**fields)) == 200, path


def job_reads(rules: str) -> tuple[list[str], list[str]]:
    """``(app reads refused, foreign listings allowed)``, as ``"{who} {what}: {status}"``: both empty when the rules
    allow exactly the app's reads."""
    docs, _name, tokens = _load(rules)
    _seed_queue(docs)
    refused, allowed = [], []
    for who in CALLERS:
        for what, method, path, body in APP_READS:
            url = f"{docs}/{path}" if not path.startswith(":") else f"{docs}{path}"
            status = _call(method, url, body, token=tokens[who])
            if status != 200:
                refused.append(f"{who} {what}: {status}")
        for what, method, path, body in FOREIGN_READS:
            url = f"{docs}/{path}" if not path.startswith(":") else f"{docs}{path}"
            status = _call(method, url, body, token=tokens[who])
            assert status in (200, 400, 403, 404), f"{who} {what}: unexpected {status}"
            if status in (200, 404):  # 404: the rules let the request reach the data
                allowed.append(f"{who} {what}: {status}")
    return refused, allowed


# --- who may put a project in a series (P4i-O-3) --------------------------------------------------------------------

SERIES = {"series/s1": dict(ownerId="u1", name="one"), "series/s2": dict(ownerId="u1", name="two"),
          "series/s3": dict(ownerId="u2", name="another owner's"), "series/legacy": dict(name="no owner"),
          "series/7": dict(ownerId="u1", name="an own series whose ID is digits")}
PROJECTS = {"projects/free": dict(ownerId="u1", title="t"),
            "projects/free-in-s1": dict(ownerId="u1", title="t", seriesId="s1"),
            "projects/placed-in-s3": dict(ownerId="u1", title="t", seriesId="s3"),  # an admin's earlier placement
            "projects/ownerless": dict(title="t"),
            "projects/pinned": dict(ownerId="u1", title="t")}
PIN = "projects/pinned/rc3Step3/scope"


def _series_attempts(docs: str, name: str) -> list[tuple[str, str, str, dict | None, bool]]:
    """``(what, method, url, body, allowed)``."""
    mask = "?updateMask.fieldPaths="
    free, inside, placed = f"{docs}/projects/free", f"{docs}/projects/free-in-s1", f"{docs}/projects/placed-in-s3"
    return [
        # allowed: a series of the project's own owner, leaving, keeping, other fields, no series at all
        ("join an own series", "PATCH", f"{free}{mask}seriesId", _doc(seriesId="s1"), True),
        ("join an own series by overwrite", "PATCH", free, _doc(ownerId="u1", title="t", seriesId="s2"), True),
        ("join an own series by commit", "POST", f"{docs}:commit", {"writes": [{
            "update": {"name": f"{name}/projects/free", "fields": _doc(seriesId="s1")["fields"]},
            "updateMask": {"fieldPaths": ["seriesId"]}, "currentDocument": {"exists": True}}]}, True),
        ("switch to another own series", "PATCH", f"{inside}{mask}seriesId", _doc(seriesId="s2"), True),
        ("leave (null)", "PATCH", f"{inside}{mask}seriesId", _doc(seriesId=None), True),
        ("leave (field removed)", "PATCH", f"{inside}{mask}seriesId", _doc(), True),
        ("keep its series, change another field", "PATCH", f"{inside}{mask}title", _doc(title="t2"), True),
        ("overwrite keeping its series", "PATCH", inside, _doc(ownerId="u1", title="t3", seriesId="s1"), True),
        ("an earlier placement keeps its series", "PATCH", f"{placed}{mask}title", _doc(title="t2"), True),
        ("an earlier placement leaves", "PATCH", f"{placed}{mask}seriesId", _doc(seriesId=None), True),
        ("an earlier placement moves to an own series", "PATCH", f"{placed}{mask}seriesId", _doc(seriesId="s1"), True),
        ("an owner-less project changes another field", "PATCH", f"{docs}/projects/ownerless{mask}title",
         _doc(title="t2"), True),
        ("create in an own series", "POST", f"{docs}/projects?documentId=new-1", _doc(ownerId="u1", seriesId="s1"), True),
        ("create with no series", "POST", f"{docs}/projects?documentId=new-2", _doc(ownerId="u1"), True),
        ("create with series null", "POST", f"{docs}/projects?documentId=new-3", _doc(ownerId="u1", seriesId=None), True),
        # refused: another owner's series, a series that does not exist or has no owner, a malformed series ID
        ("join another owner's series", "PATCH", f"{free}{mask}seriesId", _doc(seriesId="s3"), False),
        ("join another owner's series by overwrite", "PATCH", free, _doc(ownerId="u1", title="t", seriesId="s3"), False),
        ("join another owner's series by commit", "POST", f"{docs}:commit", {"writes": [{
            "update": {"name": f"{name}/projects/free", "fields": _doc(seriesId="s3")["fields"]},
            "updateMask": {"fieldPaths": ["seriesId"]}, "currentDocument": {"exists": True}}]}, False),
        ("switch to another owner's series", "PATCH", f"{inside}{mask}seriesId", _doc(seriesId="s3"), False),
        ("join a series that does not exist", "PATCH", f"{free}{mask}seriesId", _doc(seriesId="ghost"), False),
        ("join a series without an owner", "PATCH", f"{free}{mask}seriesId", _doc(seriesId="legacy"), False),
        ("an owner-less project joins a series without an owner", "PATCH",
         f"{docs}/projects/ownerless{mask}seriesId", _doc(seriesId="legacy"), False),
        ("an owner-less project joins a series", "PATCH", f"{docs}/projects/ownerless{mask}seriesId",
         _doc(seriesId="s1"), False),
        ("join an empty series ID", "PATCH", f"{free}{mask}seriesId", _doc(seriesId=""), False),
        # a number (not the string "7") naming an own series' ID: refused, the backend reads series IDs as strings
        ("join a numeric series ID", "PATCH", f"{free}{mask}seriesId", _doc(seriesId=7), False),
        ("create with a numeric series ID", "POST", f"{docs}/projects?documentId=new-8", _doc(ownerId="u1", seriesId=7),
         False),
        ("join a map as series ID", "PATCH", f"{free}{mask}seriesId", _doc(seriesId={"id": "s1"}), False),
        ("create in another owner's series", "POST", f"{docs}/projects?documentId=new-4",
         _doc(ownerId="u1", seriesId="s3"), False),
        ("create in a series that does not exist", "POST", f"{docs}/projects?documentId=new-5",
         _doc(ownerId="u1", seriesId="ghost"), False),
        ("create in a series without an owner", "POST", f"{docs}/projects?documentId=new-6",
         _doc(ownerId="u1", seriesId="legacy"), False),
        ("create by commit in another owner's series", "POST", f"{docs}:commit", {"writes": [{
            "update": {"name": f"{name}/projects/new-7", "fields": _doc(ownerId="u1", seriesId="s3")["fields"]},
            "currentDocument": {"exists": False}}]}, False),
        # the A-09 guard still holds for an own series
        ("a project with Step 3 records joins an own series", "PATCH", f"{docs}/projects/pinned{mask}seriesId",
         _doc(seriesId="s1"), False),
    ]


def series_mismatches(rules: str) -> list[str]:
    """The cases where the rules decide otherwise than P4i-O-3: ``"{who} {what}: allowed|refused"``."""
    docs, name, tokens = _load(rules)
    out = []
    for who in CALLERS:
        for what, method, url, body, allowed in _series_attempts(docs, name):
            for path, fields in {**SERIES, **PROJECTS}.items():
                assert _server("PATCH", f"{docs}/{path}", _doc(**fields)) == 200, path
            assert _server("PATCH", f"{docs}/{PIN}", _doc(schema="a09-test/1")) == 200
            for n in range(1, 9):
                _server("DELETE", f"{docs}/projects/new-{n}")
            status = _call(method, url, body, token=tokens[who])
            assert status in (200, 400, 403), f"{who} {what}: unexpected {status}"
            if (status == 200) != allowed:
                out.append(f"{who} {what}: {'allowed' if status == 200 else f'refused ({status})'}")
    return out


# --- on the proposed rules ------------------------------------------------------------------------------------------

@emulator
def test_the_proposed_rules_allow_the_apps_job_reads_and_refuse_every_other_listing(record_property, capsys):
    rules, source = candidate_rules()
    report_source(source, record_property, capsys, "proposed rules")
    refused, allowed = job_reads(rules)
    assert refused == []
    assert allowed == []


@emulator
def test_the_proposed_rules_let_a_project_join_only_a_series_of_its_owner(record_property, capsys):
    rules, source = candidate_rules()
    report_source(source, record_property, capsys, "proposed rules")
    assert series_mismatches(rules) == []


@emulator
def test_the_server_still_places_any_project_in_any_series_under_the_proposed_rules(record_property, capsys):
    rules, source = candidate_rules()
    report_source(source, record_property, capsys, "proposed rules")
    docs, _name, _tokens = _load(rules)
    for path, fields in {**SERIES, **PROJECTS}.items():
        assert _server("PATCH", f"{docs}/{path}", _doc(**fields)) == 200
    mask = "?updateMask.fieldPaths=seriesId"
    for series in ("s3", "ghost", "legacy"):
        assert _server("PATCH", f"{docs}/projects/free{mask}", _doc(seriesId=series)) == 200, series
    assert _server("POST", f"{docs}/projects?documentId=server-1", _doc(ownerId="u1", seriesId="s3")) == 200
    for path, fields in JOBS.items():  # the backend still writes and removes jobs
        assert _server("PATCH", f"{docs}/{path}", _doc(**fields)) == 200, path
        assert _server("DELETE", f"{docs}/{path}") == 200, path


# --- the checks themselves, on made-up rules (test fixtures only: not a proposal, not the deployed rules) -----------

_HEAD = "rules_version = '2';\nservice cloud.firestore {\n  match /databases/{database}/documents {\n"
_TAIL = "  }\n}\n"
OPEN_QUEUE = _HEAD + (
    "    match /job_queue/{j} { allow get, list: if true;\n"
    "      match /human_review/{g} { allow get: if true; } }\n"
    "    match /{path=**}/eval_scores/{s} { allow get, list: if true; }\n"
) + _TAIL
CLOSED_QUEUE = _HEAD + "    match /job_queue/{j} { allow get: if true; }\n" + _TAIL
OPEN_SERIES = _HEAD + (
    "    match /projects/{p} { allow get, create, update: if true; }\n    match /series/{s} { allow get: if true; }\n"
) + _TAIL


@emulator
def test_the_job_check_finds_an_open_queue_and_a_closed_one():
    refused, allowed = job_reads(OPEN_QUEUE)
    assert refused == []
    assert "anonymous the whole queue: 200" in allowed
    assert "other every job of one user: 200" in allowed
    assert "owner every job's scores as a collection group: 200" in allowed
    assert "anonymous a score outside the job queue: 200" in allowed
    refused, allowed = job_reads(CLOSED_QUEUE)
    assert "anonymous a project's jobs: 403" in refused
    assert "admin the job of one output file: 403" in refused
    assert allowed == []


@emulator
def test_the_series_check_finds_rules_without_the_owner_rule():
    missing = series_mismatches(OPEN_SERIES)
    assert "anonymous join another owner's series: allowed" in missing
    assert "owner create in a series that does not exist: allowed" in missing
    assert not [m for m in missing if ": refused" in m]


def _pinned_fields(body: dict) -> set[str]:
    where = body["structuredQuery"].get("where", {})
    filters = where.get("compositeFilter", {}).get("filters", [where] if where else [])
    return {f["fieldFilter"]["field"]["fieldPath"] for f in filters if f["fieldFilter"]["op"] in ("EQUAL", "IN")}


def test_every_app_read_and_every_foreign_listing_is_named_once():
    names = [what for what, *_ in APP_READS] + [what for what, *_ in FOREIGN_READS]
    assert len(names) == len(set(names))
    for what, _method, path, body in APP_READS:
        if path.startswith(":") and "eval_scores" not in str(body):  # a queue listing pins one of the three fields
            assert _pinned_fields(body) & {"project_id", "session_id", "s3_file_name"}, what


def test_the_series_cases_cover_join_switch_and_create_both_ways():
    attempts = _series_attempts("docs", "name")
    assert len({what for what, *_ in attempts}) == len(attempts)
    for word in ("join", "switch", "create"):
        assert {allowed for what, *_r, allowed in attempts if what.startswith(word)} == {True, False}, word
    assert uuid.UUID(SESSION).version == 4 and uuid.UUID(OTHER_SESSION).version == 4
    assert (len(FLOOR_SESSION), len(BELOW_FLOOR_SESSION)) == (32, 31)
