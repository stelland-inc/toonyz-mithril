"""A-09 (CD-34): the Firestore rules that guard the Step 3 records, the room records and the Q13-a membership guard.

**What is guarded.** The server-side Store writes, and no page reads through the client SDK:
- the scope pin ``projects/{p}/rc3Step3/scope`` (also Q13-a's marker that a project has Step 3 records);
- the records ``{projects|series}/{id}/rc3Characters|rc3Items/{key}``, with ``versions``, ``decisions`` and ``requests``;
- the links ``projects/{p}/rc3Links/{key}``, with ``confirmations`` and ``requests``;
- ``rc3LinkGuard``, ``rc3LinkHistory``, ``rc3LinkAnswers`` and ``rc3LinkRequests``;
- the room records ``{projects|series}/{id}/roomRecords/{key}``, with ``versions``, ``decisions`` and ``requests``.
- E-03's Step 3 package beside each direction, ``projects/{p}/rc3Runs/{r}/directions/{d}/step3/package`` (review
  E03-R-L2), written by the direction job on the server's credentials. No rule names it; it is refused by non-match.

Every client (anonymous, as the app's own requests are, and signed in) is refused every read and write of them. The
server writes them with a service account, which bypasses the rules; in the emulator that is the ``owner`` token, and it
must still write each one.

**The membership guard (Q13-a, enforcement 1 and 2).** A project with Step 3 records (its scope pin exists) cannot join,
leave or switch a series (``seriesId``; absent and null both mean none), and a project cannot be created over a pin.
Projects without records keep every membership change they had.

**Sources.**
- The proposed rules: ``tests/candidate_rules.py`` (revision 4 by default, revision 3 on request; neither deployed,
  both kept outside the repository).
- The deployed rules: ``tests/deployed_rules.py``. Only the refusals are checked on them. The guard is not deployed, so
  it is checked on the proposed rules only.

Neither rules file is in this repository. Each test prints its source. Run with an emulator:

    FIRESTORE_EMULATOR_HOST=127.0.0.1:8096 python -m pytest -q -rs tests/test_rc3_step3_rules_a09.py
"""

from __future__ import annotations

import uuid

import pytest

from tests.candidate_rules import candidate_rules
from tests.deployed_rules import deployed_rules, report_source
from tests.test_rc3_source_binding_rules import (
    _HEAD,
    _TAIL,
    CALLERS,
    WRITES,
    _allows,
    _call,
    _doc,
    _document_path,
    _signed_in,
    client_writes_allowed,
    covers_target,
    emulator,
    static_violations,
)

# Every document kind the Store writes, by a path of each shape (IDs are made up; the rules see only the shape).
REQUEST = "req-0123456789"
STEP3_DOCUMENTS = [
    "projects/p1/rc3Step3/scope",
    "projects/p1/rc3Characters/char-a",
    "projects/p1/rc3Characters/char-a/versions/000001",
    "projects/p1/rc3Characters/char-a/decisions/000001",
    f"projects/p1/rc3Characters/char-a/requests/{REQUEST}",
    "projects/p1/rc3Items/prop-a",
    "projects/p1/rc3Items/prop-a/versions/000001",
    "projects/p1/rc3Items/prop-a/decisions/000001",
    f"projects/p1/rc3Items/prop-a/requests/{REQUEST}",
    "projects/p1/rc3Links/char-a",
    "projects/p1/rc3Links/char-a/confirmations/000001",
    f"projects/p1/rc3Links/char-a/requests/{REQUEST}",
    "projects/p1/rc3LinkGuard/ids",
    "projects/p1/rc3LinkHistory/000001",
    "projects/p1/rc3LinkAnswers/000001",
    f"projects/p1/rc3LinkRequests/{REQUEST}",
    "projects/p1/roomRecords/room-a",
    "projects/p1/roomRecords/room-a/versions/000001",
    "projects/p1/roomRecords/room-a/decisions/000001",
    f"projects/p1/roomRecords/room-a/requests/{REQUEST}",
    "series/s1/rc3Characters/char-a",
    "series/s1/rc3Characters/char-a/versions/000001",
    "series/s1/rc3Characters/char-a/decisions/000001",
    f"series/s1/rc3Characters/char-a/requests/{REQUEST}",
    "series/s1/rc3Items/prop-a",
    "series/s1/rc3Items/prop-a/versions/000001",
    "series/s1/roomRecords/room-a",
    "series/s1/roomRecords/room-a/versions/000001",
    "series/s1/roomRecords/room-a/decisions/000001",
]
# A collection-group query reads one collection ID wherever it is.
GROUPS = sorted({p.split("/")[-2] for p in STEP3_DOCUMENTS})
STORED = {"schema": "a09-test/1", "by": "server", "n": 1}
PARENTS = {"projects/p1": {"ownerId": "u1", "title": "an episode"}, "series/s1": {"ownerId": "u1", "name": "a series"}}


def _shape(path: str) -> list[str | None]:
    """A document path with its IDs left open (every other segment from the first)."""
    return [segment if i % 2 == 0 else None for i, segment in enumerate(path.split("/"))]


SHAPES = sorted({tuple(_shape(p)) for p in STEP3_DOCUMENTS})

# E-03 (S3-107; review E03-R-L2): the Step 3 package stored beside each direction, by the direction job on the server's
# credentials, is a copy of approved Step 3 content, so no client may read or write it either. Today it is refused only
# because no rule matches it; these paths pin that, so a later ``match`` under ``directions`` cannot expose it unseen.
# Kept apart from ``STEP3_DOCUMENTS``, which lists the Store's own collections.
DIRECTION_PACKAGE = "projects/p1/rc3Runs/run-1/directions/dir-1/step3/package"
PACKAGE_DOCUMENTS = [DIRECTION_PACKAGE]
# The run and the direction as the server writes them (the rules may read them; they are not attempted here).
PACKAGE_PARENTS = {"projects/p1/rc3Runs/run-1": {"projectId": "p1", "ownerId": "u1"},
                   "projects/p1/rc3Runs/run-1/directions/dir-1": {"projectId": "p1", "status": "completed"}}


def static_grants(rules: str, documents: list[str] = STEP3_DOCUMENTS) -> list[str]:
    """Every ``allow`` that could let a client write an A-09 document: ``"{path} allow {ops}: if {cond}"``.

    Reads are checked by the black box only: a recursive wildcard anywhere (``/{path=**}/eval_scores/...``) is read as
    covering every path, which is conservative for writes and too broad for reads."""
    shapes = SHAPES if documents is STEP3_DOCUMENTS else sorted({tuple(_shape(p)) for p in documents})
    out = []
    for path, ops, cond in _allows(rules):
        granted = ops & WRITES
        if not granted or cond.replace(" ", "").strip("()") == "false":
            continue
        out += [f"/{'/'.join(_document_path(path))} allow {', '.join(sorted(granted))}: if {cond}"
                for shape in shapes if covers_target(path, list(shape))]
    return sorted(set(out))


def _load(rules: str) -> tuple[str, str, dict]:
    """Load ``rules`` into a fresh emulator project: its documents URL, its database name and the callers' tokens."""
    project = f"demo-a09-{uuid.uuid4().hex[:8]}"
    loaded = _call("PUT", f"/emulator/v1/projects/{project}:securityRules",
                   {"rules": {"files": [{"name": "firestore.rules", "content": rules}]}})
    assert loaded == 200, f"the emulator did not take the rules ({loaded})"
    tokens = {"anonymous": None, "owner": _signed_in(project, "u1"), "other": _signed_in(project, "u2"),
              "admin": _signed_in(project, "admin1"), "anonymous-auth": _signed_in(project, "anon1", "anonymous")}
    return (f"/v1/projects/{project}/databases/(default)/documents", f"projects/{project}/databases/(default)/documents",
            tokens)


def _server(method: str, url: str, body: dict | None = None) -> int:
    """A write as the server makes it: the emulator's ``owner`` token stands for the service account (no rules)."""
    return _call(method, url, body, token="owner")


def _seed(docs: str, documents: list[str] = STEP3_DOCUMENTS) -> None:
    for parent, fields in {**PARENTS, **(PACKAGE_PARENTS if documents is PACKAGE_DOCUMENTS else {})}.items():
        assert _server("PATCH", f"{docs}/{parent}", _doc(**fields)) == 200
    for path in documents:
        assert _server("PATCH", f"{docs}/{path}", _doc(**STORED)) == 200, f"the server could not write {path}"


def _attempts(docs: str, name: str, documents: list[str] = STEP3_DOCUMENTS) -> list[tuple[str, str, str, dict | None]]:
    """Every client access tried: ``(what, method, url, body)``. An attempt on one document meets it as the server
    wrote it (``client_access_allowed`` writes it again first)."""
    out = []
    for path in documents:
        parent, doc_id = path.rsplit("/", 1)
        out += [
            (f"get {path}", "GET", f"{docs}/{path}", None),
            (f"list {parent}", "GET", f"{docs}/{parent}", None),
            (f"update {path}", "PATCH", f"{docs}/{path}?currentDocument.exists=true", _doc(**{**STORED, "by": "forged"})),
            (f"update {path} one field", "PATCH", f"{docs}/{path}?updateMask.fieldPaths=by", _doc(by="forged")),
            (f"overwrite {path}", "PATCH", f"{docs}/{path}", _doc(by="forged")),
            (f"delete {path}", "DELETE", f"{docs}/{path}", None),
            (f"create beside {path}", "POST", f"{docs}/{parent}?documentId={doc_id}-new", _doc(**STORED)),
            (f"create beside {path} by commit", "POST", f"{docs}:commit", {"writes": [{
                "update": {"name": f"{name}/{parent}/{doc_id}-new2", "fields": _doc(**STORED)["fields"]},
                "currentDocument": {"exists": False}}]}),
        ]
    out += [(f"query the {group} group", "POST", f"{docs}:runQuery",
             {"structuredQuery": {"from": [{"collectionId": group, "allDescendants": True}]}})
            for group in sorted({p.split("/")[-2] for p in documents})]
    return out


def client_access_allowed(rules: str, documents: list[str] = STEP3_DOCUMENTS) -> list[str]:
    """Which client reads and writes of A-09 documents the rules let through, as ``"{who} {what}"``. The server writes
    every document first, and again before each attempt, so each attempt meets the world as the server left it."""
    docs, name, tokens = _load(rules)
    _seed(docs, documents)
    allowed = []
    for who in CALLERS:
        for what, method, url, body in _attempts(docs, name, documents):
            target = what.split(" ", 1)[1].removesuffix(" one field")
            if target in documents:  # an update, an overwrite or a delete: the document as the server wrote it
                assert _server("PATCH", f"{docs}/{target}", _doc(**STORED)) == 200
            elif target.startswith("beside "):  # a create: its new document does not exist yet
                beside = target.removeprefix("beside ").removesuffix(" by commit")
                for new in (f"{beside}-new", f"{beside}-new2"):
                    _server("DELETE", f"{docs}/{new}")
            status = _call(method, url, body, token=tokens[who])
            assert status in (200, 403, 404), f"{who} {what}: unexpected {status}"
            if status in (200, 404):  # 404: the rules let the request reach the data
                allowed.append(f"{who} {what}")
    return allowed


# --- the membership guard (Q13-a) ----------------------------------------------------------------------------------

PINNED, PINNED_IN, FREE, FREE_IN, ORPHAN = "pinned", "pinned-in-s1", "free", "free-in-s1", "orphan"
PROJECTS = {PINNED: {"ownerId": "u1", "title": "t"}, PINNED_IN: {"ownerId": "u1", "title": "t", "seriesId": "s1"},
            FREE: {"ownerId": "u1", "title": "t"}, FREE_IN: {"ownerId": "u1", "title": "t", "seriesId": "s1"}}
PINS = (PINNED, PINNED_IN, ORPHAN)  # ORPHAN: a pin whose project document is gone (a delete before rules r2)


def _membership_attempts(docs: str) -> list[tuple[str, str, str, dict | None, bool]]:
    """``(what, method, url, body, allowed)``: the guard's cases, with whether a client may do each."""
    mask = "?updateMask.fieldPaths="
    out = []
    for project, pinned in ((PINNED, True), (FREE, False)):
        url = f"{docs}/projects/{project}"
        out += [
            (f"{project}: join a series", "PATCH", f"{url}{mask}seriesId", _doc(seriesId="s2"), not pinned),
            (f"{project}: join by overwrite", "PATCH", url, _doc(**{**PROJECTS[project], "seriesId": "s2"}), not pinned),
            (f"{project}: name no series (null for absent)", "PATCH", f"{url}{mask}seriesId", _doc(seriesId=None), True),
            (f"{project}: change another field", "PATCH", f"{url}{mask}title", _doc(title="t2"), True),
        ]
    for project, pinned in ((PINNED_IN, True), (FREE_IN, False)):
        url = f"{docs}/projects/{project}"
        out += [
            (f"{project}: leave (null)", "PATCH", f"{url}{mask}seriesId", _doc(seriesId=None), not pinned),
            (f"{project}: leave (field removed)", "PATCH", f"{url}{mask}seriesId", _doc(), not pinned),
            (f"{project}: leave by overwrite", "PATCH", url, _doc(ownerId="u1", title="t"), not pinned),
            (f"{project}: switch series", "PATCH", f"{url}{mask}seriesId", _doc(seriesId="s2"), not pinned),
            (f"{project}: keep its series", "PATCH", f"{url}{mask}seriesId", _doc(seriesId="s1"), True),
            (f"{project}: overwrite keeping its series", "PATCH", url, _doc(**PROJECTS[project]), True),
            (f"{project}: change another field", "PATCH", f"{url}{mask}title", _doc(title="t2"), True),
        ]
    out += [
        ("create over an orphan pin", "POST", f"{docs}/projects?documentId={ORPHAN}", _doc(ownerId="u1"), False),
        ("create over an orphan pin, in a series", "POST", f"{docs}/projects?documentId={ORPHAN}",
         _doc(ownerId="u1", seriesId="s1"), False),
        ("create a new project", "POST", f"{docs}/projects?documentId=new-1", _doc(ownerId="u1"), True),
        ("create a new project in a series (a copy)", "POST", f"{docs}/projects?documentId=new-2",
         _doc(ownerId="u1", seriesId="s1"), True),
        ("delete a project with records", "DELETE", f"{docs}/projects/{PINNED}", None, False),
        ("delete a series with dependants", "DELETE", f"{docs}/series/s1", None, False),
        ("pin a project", "PATCH", f"{docs}/projects/{FREE}/rc3Step3/scope", _doc(**STORED), False),
    ]
    return out


def membership_mismatches(rules: str) -> list[str]:
    """The guard's cases where the rules decide otherwise than Q13-a: ``"{who} {what}: allowed|refused"``."""
    docs, _name, tokens = _load(rules)
    out = []
    for who in CALLERS:
        for what, method, url, body, allowed in _membership_attempts(docs):
            for project, fields in PROJECTS.items():
                assert _server("PATCH", f"{docs}/projects/{project}", _doc(**fields)) == 200
            for project in PINS:
                assert _server("PATCH", f"{docs}/projects/{project}/rc3Step3/scope", _doc(**STORED)) == 200
            for project in (ORPHAN, "new-1", "new-2"):
                _server("DELETE", f"{docs}/projects/{project}")
            _server("DELETE", f"{docs}/projects/{FREE}/rc3Step3/scope")
            # Both series the cases name exist and belong to the projects' owner, so only the guard decides (rules r4
            # also refuses a series that does not exist or has another owner: tests/test_sandbox_rules_r4.py).
            for series in ("s1", "s2"):
                assert _server("PATCH", f"{docs}/series/{series}", _doc(ownerId="u1", name="a series")) == 200
            status = _call(method, url, body, token=tokens[who])
            assert status in (200, 403), f"{who} {what}: unexpected {status}"
            if (status == 200) != allowed:
                out.append(f"{who} {what}: {'allowed' if status == 200 else 'refused'}")
    return out


# --- on the proposed rules ------------------------------------------------------------------------------------------

@emulator
def test_the_proposed_rules_refuse_every_client_access_to_step3_and_room_records(record_property, capsys):
    rules, source = candidate_rules()
    report_source(source, record_property, capsys, "proposed rules")
    assert static_grants(rules) == []
    assert client_access_allowed(rules) == []


@emulator
def test_the_proposed_rules_refuse_every_client_access_to_the_direction_step3_package(record_property, capsys):
    """E03-R-L2: the package beside each direction (E-03), refused to every client, read and write."""
    rules, source = candidate_rules()
    report_source(source, record_property, capsys, "proposed rules")
    assert static_grants(rules, PACKAGE_DOCUMENTS) == []
    assert client_access_allowed(rules, PACKAGE_DOCUMENTS) == []


@emulator
def test_the_proposed_rules_hold_the_membership_guard(record_property, capsys):
    rules, source = candidate_rules()
    report_source(source, record_property, capsys, "proposed rules")
    assert membership_mismatches(rules) == []


@emulator
def test_the_server_still_writes_every_step3_and_room_record_under_the_proposed_rules(record_property, capsys):
    rules, source = candidate_rules()
    report_source(source, record_property, capsys, "proposed rules")
    docs, _name, _tokens = _load(rules)
    _seed(docs)  # creates every document as the server
    for path in STEP3_DOCUMENTS:
        assert _server("PATCH", f"{docs}/{path}?currentDocument.exists=true", _doc(**{**STORED, "n": 2})) == 200, path
        assert _server("DELETE", f"{docs}/{path}") == 200, path
    pinned = f"{docs}/projects/{PINNED}"
    assert _server("PATCH", pinned, _doc(**PROJECTS[PINNED])) == 200
    assert _server("PATCH", f"{pinned}/rc3Step3/scope", _doc(**STORED)) == 200
    assert _server("PATCH", f"{pinned}?updateMask.fieldPaths=seriesId", _doc(seriesId="s1")) == 200  # no rules


@emulator
def test_the_server_still_writes_the_direction_step3_package_under_the_proposed_rules(record_property, capsys):
    rules, source = candidate_rules()
    report_source(source, record_property, capsys, "proposed rules")
    docs, _name, _tokens = _load(rules)
    _seed(docs, PACKAGE_DOCUMENTS)  # creates the run, the direction and the package as the server
    assert _server("PATCH", f"{docs}/{DIRECTION_PACKAGE}?currentDocument.exists=true", _doc(**{**STORED, "n": 2})) == 200
    assert _server("DELETE", f"{docs}/{DIRECTION_PACKAGE}") == 200


@emulator
def test_the_proposed_rules_keep_bindings_and_jobs_closed(record_property, capsys):
    """The proposed rules loosen nothing the source-binding check covers."""
    rules, source = candidate_rules()
    report_source(source, record_property, capsys, "proposed rules")
    assert static_violations(rules) == []
    assert client_writes_allowed(rules) == []


# --- on the deployed rules -----------------------------------------------------------------------------------------

@emulator
def test_the_deployed_rules_refuse_every_client_access_to_step3_and_room_records(record_property, capsys):
    rules, source = deployed_rules()
    report_source(source, record_property, capsys)
    assert static_grants(rules) == []
    assert client_access_allowed(rules) == []


@emulator
def test_the_deployed_rules_refuse_every_client_access_to_the_direction_step3_package(record_property, capsys):
    """E03-R-L2 on the deployed rules (the switch is off everywhere; this pins today's refusal by non-match)."""
    rules, source = deployed_rules()
    report_source(source, record_property, capsys)
    assert static_grants(rules, PACKAGE_DOCUMENTS) == []
    assert client_access_allowed(rules, PACKAGE_DOCUMENTS) == []


# --- the checks themselves, on made-up rules (test fixtures only: not a proposal, not the deployed rules) -----------

def _fixture(*blocks: str) -> str:
    return _HEAD + "".join(blocks) + _TAIL


CLOSED = _fixture("    match /projects/{p} { allow get, list, create, update: if true; }\n")
OPEN_ROOMS = _fixture("    match /projects/{p}/roomRecords/{d=**} { allow read, write: if true; }\n")
READ_RECORDS = _fixture("    match /projects/{p}/rc3Characters/{d=**} { allow get: if true; }\n")
OPEN_EVERYTHING = _fixture("    match /{d=**} { allow read, write: if true; }\n")
# A later rule under ``directions`` that would reach the package (E03-R-L2's scenario).
OPEN_DIRECTION_TREE = _fixture("    match /projects/{p}/rc3Runs/{r}/directions/{d}/{rest=**} { allow read: if true; }\n")
WRITE_DIRECTION_TREE = _fixture(
    "    match /projects/{p}/rc3Runs/{r}/directions/{d}/{rest=**} { allow write: if true; }\n")
NO_GUARD = _fixture("    match /projects/{p} { allow get, create, update: if true; }\n")
GUARD = _fixture(
    "    match /projects/{p} {\n      allow get: if true;\n"
    "      allow create: if !exists(/databases/$(database)/documents/projects/$(p)/rc3Step3/scope);\n"
    "      allow update: if !exists(/databases/$(database)/documents/projects/$(p)/rc3Step3/scope)\n"
    "                    || request.resource.data.get('seriesId', null) == resource.data.get('seriesId', null);\n"
    "      allow delete: if false;\n    }\n"
    "    match /series/{s} { allow get: if true; }\n")


def test_the_static_check_finds_a_write_grant_on_a_store_path():
    assert static_grants(CLOSED) == []
    assert static_grants(OPEN_ROOMS) == ["/projects/{p}/roomRecords/{d=**} allow write: if true"]
    assert static_grants(OPEN_EVERYTHING) == ["/{d=**} allow write: if true"]
    assert static_grants(READ_RECORDS) == []  # a read only: left to the black box
    assert static_grants(CLOSED, PACKAGE_DOCUMENTS) == []
    assert static_grants(OPEN_ROOMS, PACKAGE_DOCUMENTS) == []
    assert static_grants(WRITE_DIRECTION_TREE, PACKAGE_DOCUMENTS) == [
        "/projects/{p}/rc3Runs/{r}/directions/{d}/{rest=**} allow write: if true"]
    assert static_grants(OPEN_EVERYTHING, PACKAGE_DOCUMENTS) == ["/{d=**} allow write: if true"]
    assert static_grants(WRITE_DIRECTION_TREE) == []  # the Store's own paths are not under directions


def test_every_store_path_shape_is_listed():
    collections = {p.split("/")[2] for p in STEP3_DOCUMENTS if p.startswith("projects/")}
    assert collections == {"rc3Step3", "rc3Characters", "rc3Items", "rc3Links", "rc3LinkGuard", "rc3LinkHistory",
                           "rc3LinkAnswers", "rc3LinkRequests", "roomRecords"}
    assert {p.split("/")[2] for p in STEP3_DOCUMENTS if p.startswith("series/")} == {"rc3Characters", "rc3Items",
                                                                                    "roomRecords"}


@emulator
def test_the_black_box_finds_what_a_client_can_reach():
    assert client_access_allowed(CLOSED) == []
    opened = client_access_allowed(OPEN_ROOMS)
    assert "anonymous update projects/p1/roomRecords/room-a" in opened
    assert "other get projects/p1/roomRecords/room-a/versions/000001" in opened
    assert not [a for a in opened if "rc3Characters" in a]
    read = client_access_allowed(READ_RECORDS)
    assert "anonymous get projects/p1/rc3Characters/char-a" in read
    assert not [a for a in read if " update " in a or " delete " in a or " create " in a]
    everything = client_access_allowed(OPEN_EVERYTHING)
    assert "anonymous create beside projects/p1/rc3Step3/scope by commit" in everything
    assert "admin query the versions group" in everything
    assert client_access_allowed(CLOSED, PACKAGE_DOCUMENTS) == []
    package = client_access_allowed(OPEN_DIRECTION_TREE, PACKAGE_DOCUMENTS)
    assert f"anonymous get {DIRECTION_PACKAGE}" in package
    assert "other list projects/p1/rc3Runs/run-1/directions/dir-1/step3" in package
    assert not [a for a in package if " update " in a or " delete " in a or " create " in a]
    assert f"anonymous update {DIRECTION_PACKAGE}" in client_access_allowed(WRITE_DIRECTION_TREE, PACKAGE_DOCUMENTS)


@emulator
def test_the_guard_check_finds_a_missing_guard():
    assert membership_mismatches(GUARD) == []
    missing = membership_mismatches(NO_GUARD)
    assert "anonymous pinned: join a series: allowed" in missing
    assert "anonymous pinned-in-s1: leave (field removed): allowed" in missing
    assert "anonymous create over an orphan pin: allowed" in missing
