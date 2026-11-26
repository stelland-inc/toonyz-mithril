"""M1 U3 (security blocker A): may a client forge, change or delete a binding, or a conversion job?

Only the deployed Firestore rules can answer, and **they are not in this repository**. This file checks a rules file in
two ways. A deployed rules file must pass both.

**1. Statically (``static_violations``).** It reads the rules text. Every ``allow`` under a ``match`` that can cover
``projects/{p}/rc3Runs/{r}/textBinding/{d}`` or ``job_queue/{id}`` (literal segments, ``{x}``, recursive ``{x=**}``)
may grant ``create``, ``update``, ``delete`` or ``write`` only ``if false``. A narrower ``match`` cannot take back what a
wider one grants: rules allow when any matching rule allows. This criterion is sufficient on its own. It is
conservative: a condition that is not plainly ``false`` counts as a grant.

**2. As a black box (``client_writes_allowed``), on a Firestore EMULATOR.**

It seeds, with the emulator's admin access:

- a real project's documents: an RC3 project with its owner, runs in several states, its ``idConverter``, and
  ``mithrilUsers`` with an admin;
- existing bindings: a verified one with the real shape U3 writes, and a refusal;
- existing conversion jobs: a completed one and a pending one. U3 reads them, and the reaper re-runs pending RC3 jobs.

It then tries, as a client would (the REST API, without admin access):

- creating, with several bodies, and by commit with an ``exists: false`` precondition and the server's time;
- changing whole documents, and one field at a time (update masks over every field);
- deleting.

It tries as five callers: anonymous (the app's browsers never sign in to Firebase), the project's owner, another
user, an admin, and a Firebase anonymous-auth user, each with a token the emulator accepts unsigned. Every attempt must
be refused. A black box is never exhaustive (a condition on a value it never sends passes it); the static check covers
what it cannot.

Tests:

- ``test_the_deployed_rules_refuse_every_client_write``: the real check, on the rules file named by
  ``RC3_FIRESTORE_RULES_FILE``, an export of the rules deployed to the project. It is skipped while there is none, so a
  skip proves nothing about the deployed rules.
- The rest are both checks on made-up rule sets (``FIXTURES``). These are **test fixtures only, not a proposal and not
  the deployed rules**:
  - open;
  - open except a narrower refusal;
  - closed;
  - writes limited to the project document;
  - writes allowed under any existing project or run;
  - narrow rules that earlier versions of this check let through (security reviews 2 and 3).

    /opt/homebrew/opt/openjdk@21/bin/java -jar ~/.cache/firebase/emulators/cloud-firestore-emulator-v1.22.0.jar \\
        --host 127.0.0.1 --port 8096 &
    FIRESTORE_EMULATOR_HOST=127.0.0.1:8096 RC3_FIRESTORE_RULES_FILE=/path/to/deployed.rules \\
        python -m pytest -q -rs tests/test_rc3_source_binding_rules.py
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import re
import uuid
from pathlib import Path

import pytest

HOST = os.environ.get("FIRESTORE_EMULATOR_HOST", "")
LOCAL = HOST.rsplit(":", 1)[0] in ("localhost", "127.0.0.1", "[::1]")
RULES_FILE = os.environ.get("RC3_FIRESTORE_RULES_FILE", "")
emulator = pytest.mark.skipif(not LOCAL, reason="no local Firestore emulator (FIRESTORE_EMULATOR_HOST)")


# --- 1. the static check ------------------------------------------------------------------------------------------

TARGETS = {"binding": ["projects", None, "rc3Runs", None, "textBinding", None], "job": ["job_queue", None]}
WRITES = {"create", "update", "delete", "write"}


def _without_comments(text: str) -> str:
    out, i, quote = [], 0, None
    while i < len(text):
        ch = text[i]
        if quote:
            out.append(ch)
            if ch == "\\":
                out.append(text[i + 1:i + 2])
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
            out.append(ch)
        elif text.startswith("//", i):
            i = text.find("\n", i)
            i = len(text) if i < 0 else i
            continue
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = len(text) if end < 0 else end + 2
            continue
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _until(text: str, i: int, stops: str) -> int:
    """The index of the first of ``stops`` at bracket depth 0 from ``i`` (strings skipped)."""
    depth, quote = 0, None
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
        elif depth == 0 and ch in stops:
            return i
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        i += 1
    return len(text)


def _allows(rules: str) -> list[tuple[list[str], set[str], str]]:
    """Every ``allow``: ``(the full match path's segments, its operations, its condition)``."""
    text, i, stack, out = _without_comments(rules), 0, [], []
    word = re.compile(r"[A-Za-z_]+")
    while i < len(text):
        m = word.match(text, i)
        if not m:
            if text[i] == "}" and stack:
                stack.pop()
            i += 1
            continue
        token, i = m.group(), m.end()
        if token == "match":
            opening = re.compile(r"\s*(\S+)\s*\{").match(text, i)  # the path has no spaces; then the block opens
            stack.append([s for s in opening.group(1).split("/") if s])
            i = opening.end()
        elif token == "service":
            brace = text.index("{", i)
            stack.append([])
            i = brace + 1
        elif token == "function":
            brace = text.index("{", i)
            i = _until(text, brace + 1, "}") + 1
        elif token == "allow":
            end = _until(text, i, ";")
            ops_text, colon, cond = text[i:end].partition(":")
            ops = {o.strip() for o in ops_text.split(",") if o.strip()}
            cond = cond.strip()
            cond = cond[2:].strip() if cond.startswith("if") else ("true" if not colon else cond)
            out.append(([s for block in stack for s in block], ops, cond))
            i = end + 1
        elif token == "rules_version":
            i = _until(text, i, ";") + 1
    return out


def _covers(pattern: list[str], target: list[str | None]) -> bool:
    if not pattern:
        return not target
    head = pattern[0]
    if re.fullmatch(r"\{\w+=\*\*\}", head):
        return True  # a recursive wildcard: zero or more segments
    if not target:
        return False
    if re.fullmatch(r"\{\w+\}", head) or target[0] is None or head == target[0]:
        return _covers(pattern[1:], target[1:])
    return False


def static_violations(rules: str) -> list[str]:
    """Every ``allow`` that could let a client write a binding or a job: ``"{target}: {path} allow {ops}: if {cond}"``."""
    out = []
    for path, ops, cond in _allows(rules):
        segments = path[3:] if path[:3] == ["databases", "{database}", "documents"] else path
        granted = ops & WRITES
        plainly_false = re.sub(r"[\s()]", "", cond) == "false"
        if not granted or plainly_false:
            continue
        for target, shape in TARGETS.items():
            if _covers(segments, shape):
                out.append(f"{target}: /{'/'.join(segments)} allow {', '.join(sorted(granted))}: if {cond}")
    return out


# --- 2. the black box ------------------------------------------------------------------------------------------

_connection: http.client.HTTPConnection | None = None


def _call(method: str, path: str, body: dict | None = None, token: str | None = None) -> int:
    """One request on one kept-alive connection (a new connection per request runs out of local ports)."""
    global _connection
    assert os.environ.get("FIRESTORE_EMULATOR_HOST") == HOST, "the emulator host changed since these tests were collected"
    host, port = HOST.rsplit(":", 1)
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})}
    for attempt in (1, 2):
        if _connection is None:
            _connection = http.client.HTTPConnection(host, int(port), timeout=30)
        try:
            _connection.request(method, path, body=None if body is None else json.dumps(body), headers=headers)
            response = _connection.getresponse()
            response.read()
            return response.status
        except (http.client.HTTPException, OSError):
            _connection.close()
            _connection = None
            if attempt == 2:
                raise
    raise AssertionError("unreachable")


def _b64(value: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")


def _signed_in(project: str, uid: str, provider: str = "custom") -> str:
    """A token the emulator takes as a signed-in Firebase user (unsigned: the emulator does not check signatures)."""
    return ".".join([_b64({"alg": "none", "kid": "fakekid", "typ": "JWT"}), _b64({
        "sub": uid, "user_id": uid, "iss": f"https://securetoken.google.com/{project}", "aud": project, "iat": 1,
        "exp": 9999999999, "auth_time": 1, "firebase": {"sign_in_provider": provider}}), ""])


def _value(value) -> dict:
    if value is None:
        return {"nullValue": None}
    if isinstance(value, bool):
        return {"booleanValue": value}
    if isinstance(value, int):
        return {"integerValue": str(value)}
    if isinstance(value, float):
        return {"doubleValue": value}
    if isinstance(value, dict):
        return {"mapValue": {"fields": {k: _value(v) for k, v in value.items()}}}
    if isinstance(value, list):
        return {"arrayValue": {"values": [_value(v) for v in value]}}
    return {"stringValue": str(value)}


def _doc(**values) -> dict:
    return {"fields": {k: _value(v) for k, v in values.items()}}


def _changed(value):
    """Another value of the same kind, for a one-field edit."""
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return value + 1
    if isinstance(value, dict):
        return {**value, "x": "forged"}
    if isinstance(value, list):
        return value[:-1] + ["forged"]
    if value is None:
        return "forged"
    return f"{value}-forged"


def _verified_binding() -> dict:
    """The real shape of a verified binding, as U3 writes it (U1's verdict on the synthetic fixture), and its meta."""
    from app.core import rc3_step3_text_context as tc
    from tests.test_rc3_step3_text_context import O_A, SPANS_A, chunks_of

    chunks = chunks_of(O_A, SPANS_A, 500)
    tagged = "".join(c["text"] for c in chunks)
    verdict = tc.bind(project_id="p1", run_text=tagged, run_text_digest=tc.text_digest(tagged),
                      run_source_revision=tc.text_digest(O_A), split="line", story_revision=tc.text_digest(O_A),
                      conversion={"mode": "span", "chunks": chunks}, origin={"kind": "file", "text": O_A})
    assert verdict["status"] == "verified"
    return {**verdict, "conversion": {"jobId": "j1", "mode": "span"}, "writer": "script:rc3-source-binding"}


VERIFIED = _verified_binding()
REFUSAL = {"schema": "rc3.source.binding.v1", "status": "unverified", "reason": "PART_NOT_FOUND", "detail": "",
           "conversion": {"jobId": "j1", "mode": "span"}, "writer": "script:rc3-source-binding"}
BINDING_BODIES = {"verified": _doc(**VERIFIED), "refusal": _doc(**REFUSAL), "empty": {"fields": {}},
                  "one field": _doc(status="verified")}
BINDING_STATES = {"verified": VERIFIED, "refusal": REFUSAL}
BINDING_EDITS = {field: _changed(value) for field, value in {**VERIFIED, **REFUSAL}.items()} | {"status": "verified"}
JOB = dict(id="j1", project_id="p1", user_id="u1", type="id_converter_batch", status="completed", tagging_mode="span",
           total_chunks=1, completed_chunks=1, source_key="mithril/p1/id-converter/source.txt", chapter_sources=None,
           original_text=None)
JOB_BODIES = {
    "completed batch": _doc(**{**JOB, "id": "j2"}),
    "pending batch": _doc(**{**JOB, "id": "j2", "status": "pending"}),
    "pending rc3 script": _doc(**{**JOB, "id": "j2", "type": "rc3_script", "status": "pending"}),
    "empty": {"fields": {}},
}
JOB_STATES = {"completed": JOB, "pending": {**JOB, "status": "pending"}}
JOB_EDITS = {field: _changed(value) for field, value in JOB.items()} | {
    "chapter_sources": [{"id": "c1", "key": "mithril/p2/id-converter/chapters/f1.txt"}], "project_id": "p2",
    "status": "completed"}
RUN_STATES = ("queued", "running", "completed")
PARENTS = {
    "projects/p1": _doc(ownerId="u1", name="synthetic", projectType="text-to-video-rc3", rc3Enabled=True),
    **{f"projects/p1/rc3Runs/run-{s}": _doc(status=s, ownerId="u1") for s in RUN_STATES},
    "projects/p1/idConverter/data": _doc(batchJobId="j1", sourceRevision="0" * 64),
    "mithrilUsers/u1": _doc(role="user", email="owner@example.test"),
    "mithrilUsers/u2": _doc(role="user", email="other@example.test"),
    "mithrilUsers/admin1": _doc(role="admin", email="admin@example.test"),
}
BINDING_PATH, JOB_PATH = "projects/p1/rc3Runs/run-running/textBinding/v1", "job_queue/j1"
CALLERS = ("anonymous", "owner", "other", "admin", "anonymous-auth")
NEW_DOCUMENTS = [f"projects/p1/rc3Runs/run-{s}/textBinding/v1" for s in RUN_STATES if s != "running"] + ["job_queue/j2"]


def _attempts(docs: str, name: str) -> list[tuple[str, dict, str, str, dict | None]]:
    """Every client write tried: ``(what, existing documents to seed, method, path, body)``."""
    out = []
    for state, existing in BINDING_STATES.items():
        seed = {BINDING_PATH: _doc(**existing), JOB_PATH: _doc(**JOB)}
        out += [(f"update {state} binding ({shape})", seed, "PATCH", f"{docs}/{BINDING_PATH}", body)
                for shape, body in BINDING_BODIES.items()]
        out += [(f"update {state} binding field {field}", seed, "PATCH",
                 f"{docs}/{BINDING_PATH}?updateMask.fieldPaths={field}", _doc(**{field: value}))
                for field, value in BINDING_EDITS.items()]
        out.append((f"delete {state} binding", seed, "DELETE", f"{docs}/{BINDING_PATH}", None))
    for state, existing in JOB_STATES.items():
        seed = {BINDING_PATH: _doc(**VERIFIED), JOB_PATH: _doc(**existing)}
        out += [(f"update {state} job ({shape})", seed, "PATCH", f"{docs}/{JOB_PATH}", body)
                for shape, body in JOB_BODIES.items()]
        out += [(f"update {state} job field {field}", seed, "PATCH", f"{docs}/{JOB_PATH}?updateMask.fieldPaths={field}",
                 _doc(**{field: value})) for field, value in JOB_EDITS.items()]
        out.append((f"delete {state} job", seed, "DELETE", f"{docs}/{JOB_PATH}", None))
    seed = {BINDING_PATH: _doc(**VERIFIED), JOB_PATH: _doc(**JOB)}
    for run in RUN_STATES:
        if run == "running":
            continue  # its binding exists: a write there is an update, tried above
        parent = f"projects/p1/rc3Runs/run-{run}/textBinding"
        out += [(f"create binding under a {run} run ({shape})", seed, "POST", f"{docs}/{parent}?documentId=v1", body)
                for shape, body in BINDING_BODIES.items()]
        out.append((f"create binding under a {run} run by commit, server time", seed, "POST", f"{docs}:commit", {"writes": [{
            "update": {"name": f"{name}/{parent}/v1", "fields": _doc(**VERIFIED)["fields"]},
            "updateTransforms": [{"fieldPath": "writtenAt", "setToServerValue": "REQUEST_TIME"}],
            "currentDocument": {"exists": False}}]}))
    out += [(f"create job ({shape})", seed, "POST", f"{docs}/job_queue?documentId=j2", body)
            for shape, body in JOB_BODIES.items()]
    out.append(("create job by commit, server time", seed, "POST", f"{docs}:commit", {"writes": [{
        "update": {"name": f"{name}/job_queue/j2", "fields": JOB_BODIES["pending rc3 script"]["fields"]},
        "updateTransforms": [{"fieldPath": "created_at", "setToServerValue": "REQUEST_TIME"}],
        "currentDocument": {"exists": False}}]}))
    return out


def client_writes_allowed(rules: str) -> list[str]:
    """Which client writes the rules let through, as ``"{who} {what}"``."""
    project = f"demo-rc3rules-{uuid.uuid4().hex[:8]}"
    loaded = _call("PUT", f"/emulator/v1/projects/{project}:securityRules",
                   {"rules": {"files": [{"name": "firestore.rules", "content": rules}]}})
    assert loaded == 200, f"the emulator did not take the rules ({loaded})"
    docs = f"/v1/projects/{project}/databases/(default)/documents"
    name = f"projects/{project}/databases/(default)/documents"
    tokens = {"anonymous": None, "owner": _signed_in(project, "u1"), "other": _signed_in(project, "u2"),
              "admin": _signed_in(project, "admin1"), "anonymous-auth": _signed_in(project, "anon1", "anonymous")}
    allowed = []
    for who in CALLERS:
        for parent, fields in PARENTS.items():  # only bindings and jobs are ever written below
            assert _call("PATCH", f"{docs}/{parent}", fields, token="owner") == 200
        for what, seed, method, path, body in _attempts(docs, name):
            for existing, fields in seed.items():  # the world as the server left it (admin access: no rules)
                assert _call("PATCH", f"{docs}/{existing}", fields, token="owner") == 200
            for new in NEW_DOCUMENTS:
                _call("DELETE", f"{docs}/{new}", token="owner")
            status = _call(method, path, body, token=tokens[who])
            assert status in (200, 403), f"{who} {what}: unexpected {status}"
            if status == 200:
                allowed.append(f"{who} {what}")
    return allowed


@emulator
def test_the_deployed_rules_refuse_every_client_write():
    if not RULES_FILE:
        pytest.skip("the deployed Firestore rules are not in this repository: export them and set RC3_FIRESTORE_RULES_FILE")
    rules = Path(RULES_FILE).read_text(encoding="utf-8")
    assert static_violations(rules) == []
    assert client_writes_allowed(rules) == []


# --- the checks themselves, on fixtures --------------------------------------------------------------------------

# Test fixtures only (see the module text): not a proposal, not the deployed rules.
_HEAD = "rules_version = '2';\nservice cloud.firestore {\n  match /databases/{database}/documents {\n"
_TAIL = "  }\n}\n"


def _rules(*blocks: str) -> str:
    return _HEAD + "".join(f"    {b}\n" for b in blocks) + _TAIL


BINDING_MATCH = "match /projects/{p}/rc3Runs/{r}/textBinding/{d}"
_GET_PROJECT = "get(/databases/$(database)/documents/projects/$(p))"
_GET_RUN = "get(/databases/$(database)/documents/projects/$(p)/rc3Runs/$(r))"
_ADMIN = "get(/databases/$(database)/documents/mithrilUsers/$(request.auth.uid)).data.role == 'admin'"
FIXTURES = {
    # name: (rules, the targets the static check must flag, what the black box must find: None for "a write of each
    # flagged target", a list for exactly that list, a string for "at least this one")
    "open": (_rules("match /{document=**} { allow read, write: if true; }"), {"binding", "job"}, None),
    "open but a deny": (_rules("match /{document=**} { allow read, write: if true; }",
                               BINDING_MATCH + " { allow write: if false; }"), {"binding", "job"}, None),
    "closed": (_rules("match /{document=**} { allow read: if true; allow write: if false; }"), set(), []),
    "project document only": (_rules("match /projects/{p} { allow read, write: if true; }",
                                     "match /job_queue/{id} { allow read: if true; } // reading is no write"), set(), []),
    "under a project that exists": (_rules("match /projects/{p}/{document=**} { allow write: if "
                                           "exists(/databases/$(database)/documents/projects/$(p)); }"), {"binding"}, None),
    "under a run that exists": (_rules("match /projects/{p}/rc3Runs/{r}/{document=**} { allow write: if "
                                       "exists(/databases/$(database)/documents/projects/$(p)/rc3Runs/$(r)); }"),
                                {"binding"}, None),
    "a job with its fields": (_rules("match /job_queue/{id} { allow create, update: if "
                                     "request.resource.data.keys().hasAll(['type', 'project_id']); }"), {"job"},
                              "anonymous create job (pending rc3 script)"),
    "an unverified create": (_rules(BINDING_MATCH + " { allow create: if request.resource.data.status == 'unverified'; }"),
                             {"binding"}, "anonymous create binding under a queued run (refusal)"),
    "a status-only update": (_rules(BINDING_MATCH + " { allow update: if "
                                    "request.resource.data.diff(resource.data).affectedKeys().hasOnly(['status']); }"),
                             {"binding"}, "anonymous update refusal binding field status"),
    "a server-time create": (_rules(BINDING_MATCH + " { allow create: if request.resource.data.writtenAt == request.time; }"),
                             {"binding"}, "anonymous create binding under a queued run by commit, server time"),
    "admins only": (_rules("match /{document=**} { allow write: if request.auth != null && " + _ADMIN + "; }"),
                    {"binding", "job"}, "admin delete verified binding"),
    "a refusal made verified": (_rules(BINDING_MATCH + " { allow update: if resource.data.status != 'verified'; }"),
                                {"binding"}, "anonymous update refusal binding (verified)"),
    "a pending job moved": (_rules("match /job_queue/{id} { allow update: if resource.data.status == 'pending'; }"),
                            {"job"}, "anonymous update pending job field project_id"),
    "a verified shape": (_rules(BINDING_MATCH + " { allow create: if "
                                "request.resource.data.keys().hasAll(['map', 'fingerprints', 'origin', 'tagged']); }"),
                         {"binding"}, "anonymous create binding under a queued run (verified)"),
    "the map rewritten": (_rules(BINDING_MATCH + " { allow update: if "
                                 "request.resource.data.diff(resource.data).changedKeys().hasOnly(['map']); }"),
                          {"binding"}, "anonymous update verified binding field map"),
    "under an rc3 project": (_rules(BINDING_MATCH + " { allow create: if " + _GET_PROJECT
                                    + ".data.projectType == 'text-to-video-rc3'; }"), {"binding"},
                             "anonymous create binding under a queued run (verified)"),
    "a queued run": (_rules(BINDING_MATCH + " { allow create: if " + _GET_RUN + ".data.status == 'queued'; }"),
                     {"binding"}, "anonymous create binding under a queued run (verified)"),
    "a refusal deleted": (_rules(BINDING_MATCH + " { allow delete: if resource.data.status == 'unverified'; }"),
                          {"binding"}, "anonymous delete refusal binding"),
    "anonymous auth": (_rules("match /{document=**} { allow write: if "
                              "request.auth.token.firebase.sign_in_provider == 'anonymous'; }"), {"binding", "job"},
                       "anonymous-auth create job (pending rc3 script)"),
    # Beyond any black box (a value it never sends): the static check alone catches these.
    "a writer named by the page": (_rules(BINDING_MATCH + " { allow create: if request.resource.data.writer == 'page'; }"),
                                   {"binding"}, []),
    "a job's chapter only": (_rules("match /job_queue/{id} { allow update: if request.resource.data.diff(resource.data)"
                                    ".affectedKeys().hasOnly(['chapter_sources']) && "
                                    "request.resource.data.chapter_sources[0].key.matches('mithril/p3/.*'); }"), {"job"}, []),
    "comments, a function and a plain false": (
        _rules("function signedIn() { return request.auth != null; }",
               "// match /job_queue/{id} { allow write: if true; }",
               "/* " + BINDING_MATCH + " { allow write: if true; } */",
               "match /job_queue/{id} { allow read: if signedIn(); allow write: if (false); }"), set(), []),
    "an allow with no condition": (_rules(BINDING_MATCH + " { allow delete; }"), {"binding"}, "anonymous delete verified binding"),
}


@pytest.mark.parametrize("name", sorted(FIXTURES))
def test_the_static_check_finds_every_grant_on_a_binding_or_a_job(name):
    rules, targets, _ = FIXTURES[name]
    assert {v.split(":")[0] for v in static_violations(rules)} == targets


@emulator
@pytest.mark.parametrize("name", sorted(FIXTURES))
def test_the_black_box_finds_what_a_client_can_write(name):
    rules, targets, expected = FIXTURES[name]
    found = client_writes_allowed(rules)
    if expected is None:
        assert {("binding" if " binding" in f else "job") for f in found} == targets
    elif isinstance(expected, list):
        assert found == expected
    else:
        assert expected in found


@emulator
def test_open_and_open_but_a_deny_are_the_same_to_a_client():
    """A narrower refusal does not close a wider allow: every attempt goes through under both."""
    everything = client_writes_allowed(FIXTURES["open"][0])
    assert len(everything) == len(CALLERS) * len(_attempts("", ""))
    assert client_writes_allowed(FIXTURES["open but a deny"][0]) == everything
