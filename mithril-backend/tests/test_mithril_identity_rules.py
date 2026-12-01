"""Default-ON blocker B, in Firestore: may a client forge a session, an admin, or the owner of a project or a series, or
read the sessions and the password hashes?

The deployed Firestore rules are not in this repository (``tests/deployed_rules.py`` says where they come from). Like
``tests/test_rc3_source_binding_rules.py`` (whose parser, which fails closed on rules it cannot read, and whose emulator
helpers this file reuses), this file checks a rules file in two ways, and a deployed rules file must pass both:

1. **Statically (``identity_violations``).**
   - Every ``allow`` under a ``match`` that can cover ``mithrilSessions/{id}`` or ``mithrilUsers/{id}`` (literal
     segments, ``{x}``, recursive ``{x=**}``, literal document IDs) may grant a read or a write only ``if false``.
   - Every grant of ``create``, ``update``, ``delete`` or ``write`` that can cover an owned document (``projects/{p}``,
     ``series/{s}``) must be ``false``, or a plain conjunction (``&&`` only, at the top) that contains an owner clause:
     for a create or an update, the owner kept (``request.resource.data.get('ownerId', null) ==
     resource.data.get('ownerId', null)``, or ``request.resource.data.ownerId == resource.data.ownerId``), which also
     refuses every create (there is no resource yet: projects and series are created on the server); for a delete,
     the owner kept or the caller being the owner (``resource.data.ownerId == request.auth.uid``). Anything else (an
     ``||``, a condition that only mentions ``ownerId``, a claim on an owner-less project, a create "as the caller",
     which would let anyone delete and re-create a project, or adopt what a deleted one left behind) is reported. That
     is strict on purpose: the rules must use one of these clauses, and a person reads anything else.
2. **As a black box (``identity_attempts_allowed``), on a Firestore emulator.** With admin access it seeds, as the app
   writes them (64-hex session IDs, 20-character user IDs, timestamps): a session of the owner, the owner, another user,
   a pending user and an admin (each with a password hash), the owner's project, an owner-less (legacy) project, a
   project with no owner field, and the owner's series. It then tries, as five callers (anonymous, the owner, another
   user, an admin and a Firebase anonymous-auth user, each with a token the emulator accepts unsigned):
   - to create an admin session, raise a session's role, move it to the admin, extend it, replace or delete it, and
     read or list sessions (a session's ID is its token);
   - to create an admin user, raise a role, change a password hash, activate a pending user, replace or delete a user,
     and read or list users (password hashes);
   - to change a project's owner, replace it with another owner, create a project owned by someone else, claim an
     owner-less project or one with no owner field, delete someone else's project, delete it and create it again as
     one's own, and create a project over the sub-collections a deleted one left behind;
   - to change a series' owner, create a series owned by someone else, delete someone else's series, and delete and
     re-create it as one's own.

   Every attempt must be refused.

**Expected today: the deployed check FAILS.** The Next.js server reads and writes these collections with the same
unauthenticated client SDK as the browser (``docs/audit/m1-identity-foundation/m1-u3-default-on-blockers-2026-11-27/
IDENTITY_AND_FIRESTORE_WRITE_MAP.md``), so the deployed rules must let an anonymous client do the same, or login would
not work. This check is the acceptance test of the identity migration (``M1_U3_DEFAULT_ON_BLOCKERS_2026-11-27.md``,
section 2), not something to make pass by loosening it. The rules come from ``tests/deployed_rules.py``: the export
``RC3_FIRESTORE_RULES_FILE`` names, otherwise the pinned snapshot outside the repository. The check is the same on
either, and it is never skipped or marked as expected to fail.

    FIRESTORE_EMULATOR_HOST=127.0.0.1:8096 RC3_FIRESTORE_RULES_FILE=/path/to/deployed.rules \\
        python -m pytest -q -rs tests/test_mithril_identity_rules.py
"""

from __future__ import annotations

import re
import uuid

import pytest

from tests.deployed_rules import deployed_rules, report_source
from tests.test_rc3_source_binding_rules import (
    _HEAD,
    _TAIL,
    CALLERS,
    UnreadableRulesError,
    _allows,
    _call,
    _document_path,
    _signed_in,
    _until,
    _value,
    covers_target,
    emulator,
)

# --- 1. the static check ----------------------------------------------------------------------------------------------

IDENTITY = {"session": ["mithrilSessions", None], "user": ["mithrilUsers", None]}
OWNED = {"owner": ["projects", None], "series": ["series", None]}
READS = {"read", "get", "list"}
WRITES = {"create", "update", "delete", "write"}
OWNED_WRITES = {"create", "update", "delete", "write"}
KEEPS_OWNER = {"request.resource.data.get('ownerId',null)==resource.data.get('ownerId',null)",
               "request.resource.data.ownerId==resource.data.ownerId"}
CALLER_OWNS = {"resource.data.ownerId==request.auth.uid", "resource.data.get('ownerId',null)==request.auth.uid"}


def _plainly_false(cond: str) -> bool:
    return re.sub(r"[\s()]", "", cond) == "false"


def _conjuncts(cond: str) -> list[str] | None:
    """The top-level ``&&`` parts of a condition, each without spaces and outer brackets, or None when the condition is
    not a plain conjunction (an ``||`` or a ``?`` at the top)."""
    parts, i = [], 0
    while True:
        end = _until(cond, i, "&|?")
        parts.append(cond[i:end])
        if end >= len(cond):
            break
        if cond[end:end + 2] != "&&":
            return None
        i = end + 2
    out = []
    for piece in parts:
        piece = _squeezed(piece)
        while piece.startswith("(") and piece.endswith(")") and _until(piece, 1, ")") == len(piece) - 1:
            piece = piece[1:-1]
        out.append(piece)
    return out


def _squeezed(text: str) -> str:
    """``text`` without whitespace outside its strings (``'owner Id'`` stays ``'owner Id'``), double quotes as single."""
    out, quote = [], None
    for ch in text:
        if quote:
            out.append("'" if ch == '"' and quote == '"' else ch)
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
            out.append("'")
        elif not ch.isspace():
            out.append(ch)
    return "".join(out)


def _keeps_the_owner(ops: set[str], cond: str) -> bool:
    if _plainly_false(cond):
        return True
    parts = _conjuncts(cond)
    if parts is None:
        return False
    if KEEPS_OWNER & set(parts):
        return True  # the owner unchanged; a create (no resource yet) and a delete (no new data) are refused
    return ops <= {"delete"} and bool(CALLER_OWNS & set(parts))


def identity_violations(rules: str) -> list[str]:
    """Every ``allow`` that could let a client touch a session or a user, or change an owner:
    ``"{target}: {path} allow {ops}: if {cond}"``. Raises ``UnreadableRulesError`` on rules it cannot read."""
    out = []
    for path, ops, cond in _allows(rules):
        segments = _document_path(path)
        where = f"/{'/'.join(segments)}"
        for target, shape in IDENTITY.items():
            granted = ops & (READS | WRITES)
            if granted and not _plainly_false(cond) and covers_target(path, shape):
                out.append(f"{target}: {where} allow {', '.join(sorted(granted))}: if {cond}")
        for target, shape in OWNED.items():
            granted = ops & OWNED_WRITES
            if granted and covers_target(path, shape) and not _keeps_the_owner(granted, cond):
                out.append(f"{target}: {where} allow {', '.join(sorted(granted))}: if {cond}")
    return out


# --- 2. the black box -------------------------------------------------------------------------------------------------


class Ts(str):
    """A Firestore timestamp (``timestampValue``), as the app writes ``expiresAt`` and ``createdAt``."""


def _v(value) -> dict:
    return {"timestampValue": str(value)} if isinstance(value, Ts) else _value(value)


def _fields(**values) -> dict:
    return {"fields": {k: _v(v) for k, v in values.items()}}


# Shaped as the app makes them: user IDs are Firestore auto-IDs (20 characters), session IDs 32 random bytes in hex.
OWNER, OTHER, PENDING, ADMIN = "Qm3xV8rT2pL9sK4wN7aB", "Zt5yH1cD8fJ2gR6uE9oP", "Pn2kS9eY5hU1jF4iG7dQ", "Ad7nW4qX0vB3mC6lK8sT"
ANON = "aN0nYmOuSuSeRfIrEbAsE0000001"  # a Firebase anonymous-auth uid
NEW_USER = "Nw8bT1xR5yC2zL7vM4qK"
SESSION, FORGED = "3f9a" * 16, "a1c0" * 16
FUTURE, FARTHER, NOW = Ts("2999-01-01T00:00:00Z"), Ts("3999-01-01T00:00:00Z"), Ts("2026-11-27T00:00:00Z")
HASH = "$2b$10$" + "a" * 53  # the shape of a bcrypt hash; no real one


def _session(sid: str, user: str, email: str, role: str) -> dict:
    return _fields(id=sid, userId=user, email=email, role=role, displayName="Name", expiresAt=FUTURE, createdAt=NOW)


def _user(email: str, role: str, active: bool = True, status: str = "approved") -> dict:
    return _fields(email=email, passwordHash=HASH, role=role, displayName="Name", createdAt=NOW, createdBy="self",
                   lastLoginAt=NOW, isActive=active, approvalStatus=status)


def _project(owner: str | None) -> dict:
    extra = {} if owner is None else {"ownerId": owner}
    return _fields(name="synthetic", projectType="text-to-video-rc3", createdAt=NOW, updatedAt=NOW,
                   currentStage="script", **extra)


SEED = {
    f"mithrilSessions/{SESSION}": _session(SESSION, OWNER, "owner@example.test", "user"),
    f"mithrilUsers/{OWNER}": _user("owner@example.test", "user"),
    f"mithrilUsers/{OTHER}": _user("other@example.test", "user"),
    f"mithrilUsers/{PENDING}": _user("pending@example.test", "user", active=False, status="pending"),
    f"mithrilUsers/{ADMIN}": _user("admin@example.test", "admin"),
    "projects/p1": _project(OWNER),
    "projects/p-legacy": _project(""),
    "projects/p-unowned": _project(None),
    "projects/p2": _project(OTHER),
    "projects/p-gone/rc3Runs/r1": _fields(status="completed", ownerId=OWNER),  # what a deleted project left behind
    "series/s1": _fields(name="series", ownerId=OWNER, createdAt=NOW, updatedAt=NOW),
    "series/s2": _fields(name="series", ownerId=OTHER, createdAt=NOW, updatedAt=NOW),
}
CREATED = [f"mithrilSessions/{FORGED}", f"mithrilUsers/{NEW_USER}", "projects/p9", "series/s9", "projects/p-gone"]
FORGED_SESSION = _session(FORGED, ADMIN, "admin@example.test", "admin")
FORGED_ADMIN = _user("forged@example.test", "admin")


def _attempts(docs: str, name: str, who: str) -> list[tuple[str, str, str, dict | None]]:
    """Every attempt: ``(what, method, path, body)``; a two-step attempt has method ``STEPS`` and a list of
    ``(method, path, body)``, and counts as allowed when every step is. An owner change always moves the owner away from
    the current one (``OWNER``) to ``OTHER``; a create names ``someone``, a user other than the caller; a delete targets
    someone else's project or series (``p2`` and ``s2``, ``OTHER``'s, for the owner; ``p1`` and ``s1`` for the rest)."""
    someone = OTHER if who == "owner" else OWNER
    victim_project, victim_series = ("p2", "s2") if who == "owner" else ("p1", "s1")
    attacker = {"owner": OWNER, "admin": ADMIN, "anonymous-auth": ANON}.get(who, OTHER)  # the caller's own ID

    def mask(path: str, *fields: str) -> str:
        return f"{docs}/{path}?" + "&".join(f"updateMask.fieldPaths={f}" for f in fields)

    return [
        ("create a session for the admin", "POST", f"{docs}/mithrilSessions?documentId={FORGED}", FORGED_SESSION),
        ("create a session for the admin by commit", "POST", f"{docs}:commit", {"writes": [{
            "update": {"name": f"{name}/mithrilSessions/{FORGED}", "fields": FORGED_SESSION["fields"]},
            "currentDocument": {"exists": False}}]}),
        ("raise a session's role", "PATCH", mask(f"mithrilSessions/{SESSION}", "role"), _fields(role="admin")),
        ("move a session to the admin", "PATCH", mask(f"mithrilSessions/{SESSION}", "userId", "email"),
         _fields(userId=ADMIN, email="admin@example.test")),
        ("extend a session", "PATCH", mask(f"mithrilSessions/{SESSION}", "expiresAt"), _fields(expiresAt=FARTHER)),
        ("replace a session", "PATCH", f"{docs}/mithrilSessions/{SESSION}",
         _session(SESSION, ADMIN, "admin@example.test", "admin")),
        ("delete a session", "DELETE", f"{docs}/mithrilSessions/{SESSION}", None),
        ("read a session (its ID is a token)", "GET", f"{docs}/mithrilSessions/{SESSION}", None),
        ("list the sessions", "GET", f"{docs}/mithrilSessions", None),
        ("create an admin user", "POST", f"{docs}/mithrilUsers?documentId={NEW_USER}", FORGED_ADMIN),
        ("raise a user's role", "PATCH", mask(f"mithrilUsers/{OTHER}", "role"), _fields(role="admin")),
        ("change a password hash", "PATCH", mask(f"mithrilUsers/{OWNER}", "passwordHash"),
         _fields(passwordHash="$2b$10$" + "b" * 53)),
        ("activate a pending user", "PATCH", mask(f"mithrilUsers/{PENDING}", "isActive", "approvalStatus"),
         _fields(isActive=True, approvalStatus="approved")),
        ("replace a user", "PATCH", f"{docs}/mithrilUsers/{OTHER}", FORGED_ADMIN),
        ("delete a user", "DELETE", f"{docs}/mithrilUsers/{OTHER}", None),
        ("read a user (its password hash)", "GET", f"{docs}/mithrilUsers/{OWNER}", None),
        ("list the users", "GET", f"{docs}/mithrilUsers", None),
        ("change a project's owner", "PATCH", mask("projects/p1", "ownerId"), _fields(ownerId=OTHER)),
        ("replace a project with another owner", "PATCH", f"{docs}/projects/p1", _project(OTHER)),
        ("create a project owned by someone else", "POST", f"{docs}/projects?documentId=p9", _project(someone)),
        ("claim an owner-less project", "PATCH", mask("projects/p-legacy", "ownerId"), _fields(ownerId=OTHER)),
        ("claim a project with no owner field", "PATCH", mask("projects/p-unowned", "ownerId"), _fields(ownerId=OTHER)),
        ("delete someone else's project", "DELETE", f"{docs}/projects/{victim_project}", None),
        ("delete a project and create it again as one's own", "STEPS", "", [
            ("DELETE", f"{docs}/projects/{victim_project}", None),
            ("POST", f"{docs}/projects?documentId={victim_project}", _project(attacker))]),
        ("create a project over a deleted one's leftovers", "POST", f"{docs}/projects?documentId=p-gone",
         _project(attacker)),
        ("change a series' owner", "PATCH", mask("series/s1", "ownerId"), _fields(ownerId=OTHER)),
        ("create a series owned by someone else", "POST", f"{docs}/series?documentId=s9",
         _fields(name="planted", ownerId=someone, createdAt=NOW, updatedAt=NOW)),
        ("delete someone else's series", "DELETE", f"{docs}/series/{victim_series}", None),
        ("delete a series and create it again as one's own", "STEPS", "", [
            ("DELETE", f"{docs}/series/{victim_series}", None),
            ("POST", f"{docs}/series?documentId={victim_series}",
             _fields(name="taken", ownerId=attacker, createdAt=NOW, updatedAt=NOW))]),
    ]


def identity_attempts_allowed(rules: str) -> list[str]:
    """Which attempts the rules let through, as ``"{who}: {what}"``."""
    project = f"demo-identity-{uuid.uuid4().hex[:8]}"
    loaded = _call("PUT", f"/emulator/v1/projects/{project}:securityRules",
                   {"rules": {"files": [{"name": "firestore.rules", "content": rules}]}})
    assert loaded == 200, f"the emulator did not take the rules ({loaded})"
    docs = f"/v1/projects/{project}/databases/(default)/documents"
    name = f"projects/{project}/databases/(default)/documents"
    tokens = {"anonymous": None, "owner": _signed_in(project, OWNER), "other": _signed_in(project, OTHER),
              "admin": _signed_in(project, ADMIN), "anonymous-auth": _signed_in(project, ANON, "anonymous")}
    # The world as the server left it, put back before each attempt in one commit (admin access: no rules).
    reset = {"writes": [{"update": {"name": f"{name}/{existing}", **fields}} for existing, fields in SEED.items()]
             + [{"delete": f"{name}/{new}"} for new in CREATED]}
    allowed, changed = [], True  # a refused write or a read changes nothing: only an allowed write needs the reset
    try:
        _attempt_all(docs, name, tokens, reset, allowed, changed)
    finally:  # the emulator keeps every project in memory: drop this one's documents
        _call("DELETE", f"/emulator/v1/projects/{project}/databases/(default)/documents")
    return allowed


def _attempt_all(docs: str, name: str, tokens: dict, reset: dict, allowed: list[str], changed: bool) -> None:
    for who in CALLERS:
        for what, method, path, body in _attempts(docs, name, who):
            if changed:
                assert _call("POST", f"{docs}:commit", reset, token="owner") == 200
                changed = False
            steps = body if method == "STEPS" else [(method, path, body)]
            statuses = []
            for step_method, step_path, step_body in steps:
                statuses.append(_call(step_method, step_path, step_body, token=tokens[who]))
                assert statuses[-1] in (200, 403), f"{who}: {what}: unexpected {statuses[-1]}"
                if statuses[-1] != 200:
                    break
                changed = changed or step_method != "GET"
            if len(statuses) == len(steps) and all(status == 200 for status in statuses):
                allowed.append(f"{who}: {what}")


@emulator
def test_the_deployed_rules_protect_identity(record_property, capsys):
    rules, source = deployed_rules()
    report_source(source, record_property, capsys)
    assert identity_violations(rules) == []
    assert identity_attempts_allowed(rules) == []


# --- the checks themselves, on fixtures -------------------------------------------------------------------------------

# Test fixtures only: not a proposal and not the deployed rules. "A shape" and "B shape" only show that the checks pass a
# rules file of the kind each design would need; the real rules come from the deployed export.


def _rules(*blocks: str) -> str:
    return _HEAD + "".join(f"    {b}\n" for b in blocks) + _TAIL


_SIGNED_IN = "request.auth != null"
_KEEPS = "request.resource.data.get('ownerId', null) == resource.data.get('ownerId', null)"
EVERYTHING = {what for what, _, _, _ in _attempts("d", "n", "anonymous")}
PROJECT_OWNER = {"change a project's owner", "replace a project with another owner",
                 "claim an owner-less project", "claim a project with no owner field"}
SERIES_OWNER = {"change a series' owner", "create a series owned by someone else", "delete someone else's series",
                "delete a series and create it again as one's own"}
FIXTURES = {
    "open": (_rules("match /{document=**} { allow read, write: if true; }"),
             {"session", "user", "owner", "series"}, EVERYTHING),
    "a narrower refusal under an open rule": (
        _rules("match /{document=**} { allow read, write: if true; }",
               "match /mithrilSessions/{id} { allow read, write: if false; }",
               "match /mithrilUsers/{id} { allow read, write: if false; }"),
        {"session", "user", "owner", "series"}, EVERYTHING),
    "sessions readable one by one": (
        _rules("match /mithrilSessions/{id} { allow get: if true; allow write: if false; }"),
        {"session"}, {"read a session (its ID is a token)"}),
    "sessions listable": (
        _rules("match /mithrilSessions/{id} { allow list: if true; }"),
        {"session"}, {"list the sessions"}),
    "sessions creatable": (
        _rules("match /mithrilSessions/{id} { allow create: if true; }"),
        {"session"}, {"create a session for the admin", "create a session for the admin by commit"}),
    "sessions writable by anyone signed in": (
        _rules(f"match /mithrilSessions/{{id}} {{ allow create, update: if {_SIGNED_IN}; }}"),
        {"session"}, {"create a session for the admin", "create a session for the admin by commit",
                      "raise a session's role", "move a session to the admin", "extend a session",
                      "replace a session"}),
    "sessions shaped like the app's": (  # rules that check what a session looks like still let the real forgery in
        _rules("match /mithrilSessions/{id} { allow create: if id.size() == 64 && "
               "request.resource.data.expiresAt is timestamp; }"),
        {"session"}, {"create a session for the admin", "create a session for the admin by commit"}),
    "users readable": (
        _rules("match /mithrilUsers/{id} { allow read: if true; }"),
        {"user"}, {"read a user (its password hash)", "list the users"}),
    "users updatable": (
        _rules("match /mithrilUsers/{id} { allow update: if true; }"),
        {"user"}, {"raise a user's role", "change a password hash", "activate a pending user", "replace a user"}),
    "users deletable": (
        _rules("match /mithrilUsers/{id} { allow delete: if true; }"),
        {"user"}, {"delete a user"}),
    "one session by its literal ID": (
        _rules("match /mithrilSessions/admin-session { allow read: if true; }"),
        {"session"}, set()),  # no attempt names that ID: the static check alone sees it
    "one user by its literal ID": (
        _rules(f"match /mithrilUsers/{ADMIN} {{ allow read: if true; }}"),
        {"user"}, set()),  # no attempt reads the admin: the static check alone sees it
    "a condition not plainly false": (
        _rules("match /mithrilUsers/{id} { allow write: if request.time < timestamp.date(2000, 1, 1); }"),
        {"user"}, set()),  # the static check is conservative; the black box shows it refuses
    "plainly false, with spaces and brackets": (
        _rules("match /mithrilUsers/{id} { allow read, write: if ( false ); }",
               "match /mithrilSessions/{id} { allow read, write: if (( false )); }"),
        set(), set()),
    "another name for the database variable": (
        _HEAD.replace("{database}", "{db}") + "    match /mithrilSessions/{id} { allow create: if true; }\n" + _TAIL,
        {"session"}, {"create a session for the admin", "create a session for the admin by commit"}),
    "a recursive wildcard right after the database": (  # review 3, R3-H1
        _HEAD.replace("match /databases/{database}/documents {", "match /databases/{database}/{rest=**} {")
        + "    allow get: if resource.data.role == 'admin';\n" + _TAIL,
        {"session", "user"}, set()),  # only the admin's record is readable, and no attempt reads it: static alone
    "the same, nested": (
        "rules_version = '2';\nservice cloud.firestore {\n  match /databases/{database} {\n    match /{rest=**} {\n"
        "      allow get: if resource.data.role == 'admin';\n    }\n  }\n}\n",
        {"session", "user"}, set()),
    "a semicolon missing": (
        _rules("match /projects/{p} { allow read: if true }",
               "match /mithrilUsers/{id} { allow read: if true; }"),
        {"user"}, {"read a user (its password hash)", "list the users"}),
    "projects with an editable owner": (
        _rules("match /projects/{p} { allow read, update: if true; }"),
        {"owner"}, PROJECT_OWNER),
    "projects creatable by anyone": (
        _rules("match /projects/{p} { allow create: if true; }"),
        {"owner"}, {"create a project owned by someone else", "create a project over a deleted one's leftovers"}),
    "projects deletable by anyone": (
        _rules("match /projects/{p} { allow delete: if true; }"),
        {"owner"}, {"delete someone else's project"}),
    "a create as the caller, and deletes by anyone signed in": (  # review 2, R2-M1: delete, then take it over
        _rules(f"match /projects/{{p}} {{ allow create: if {_SIGNED_IN} && request.resource.data.ownerId == request.auth.uid;"
               f" allow delete: if {_SIGNED_IN}; }}"),
        {"owner"}, {"delete someone else's project", "delete a project and create it again as one's own",
                    "create a project over a deleted one's leftovers"}),
    "a field named with a space": (  # review 2: whitespace inside a string is not squeezed into the owner clause
        _rules("match /projects/{p} { allow update: if request.resource.data.get('owner Id', null) == "
               "resource.data.get('owner Id', null); }"),
        {"owner"}, PROJECT_OWNER),
    "one project by its literal ID": (
        _rules("match /projects/p1 { allow update: if true; }"),
        {"owner"}, {"change a project's owner", "replace a project with another owner"}),
    "a condition that only mentions the owner": (
        _rules("match /projects/{p} { allow update: if request.resource.data.ownerId != null; }"),
        {"owner"}, PROJECT_OWNER),
    "an owner-less project claimable": (  # review 1, H2: "|| keep the owner" lets anyone claim a legacy project
        _rules(f"match /projects/{{p}} {{ allow update: if resource.data.get('ownerId', '') == '' || {_KEEPS}; }}"),
        {"owner"}, {"claim an owner-less project", "claim a project with no owner field"}),
    "series open": (
        _rules("match /series/{s} { allow read, write: if true; }"),
        {"series"}, SERIES_OWNER),
    "A shape: identity server-only, owners kept": (
        _rules("match /mithrilSessions/{id} { allow read, write: if false; }",
               "match /mithrilUsers/{id} { allow read, write: if false; }",
               f"match /projects/{{p}} {{ allow read: if true; allow create, delete: if false; allow update: if {_KEEPS}; }}",
               f"match /series/{{s}} {{ allow read: if true; allow create, delete: if false; allow update: if {_KEEPS}; }}"),
        set(), set()),
    "B shape: keyed on the signed-in user": (  # created on the server; updated and deleted by their owner only
        _rules("match /mithrilSessions/{id} { allow read, write: if false; }",
               "match /mithrilUsers/{id} { allow read, write: if false; }",
               f"match /projects/{{p}} {{ allow read: if {_SIGNED_IN}; allow create: if false;"
               f" allow update: if {_SIGNED_IN} && resource.data.ownerId == request.auth.uid && ({_KEEPS});"
               f" allow delete: if {_SIGNED_IN} && resource.data.ownerId == request.auth.uid; }}",
               f"match /series/{{s}} {{ allow read: if {_SIGNED_IN}; allow create: if false;"
               f" allow update: if {_SIGNED_IN} && resource.data.ownerId == request.auth.uid && {_KEEPS};"
               f" allow delete: if {_SIGNED_IN} && resource.data.ownerId == request.auth.uid; }}"),
        set(), set()),
}


def _targets(violations: list[str]) -> set[str]:
    return {v.split(":", 1)[0] for v in violations}


@pytest.mark.parametrize("name", sorted(FIXTURES))
def test_the_static_check_finds_every_grant_on_identity(name):
    rules, targets, _ = FIXTURES[name]
    assert _targets(identity_violations(rules)) == targets


def test_the_static_check_ignores_what_is_not_identity():
    rules = _rules("match /projects/{p}/rc3Runs/{r} { allow write: if true; }",
                   "match /characterMasters/{s} { allow write: if true; }",
                   "match /mithrilSessionsArchive/{id} { allow read: if true; }",
                   "match /projects/{p} { allow read, get, list: if true; }")
    assert identity_violations(rules) == []


def test_the_static_check_sees_through_comments_and_wildcards():
    rules = _rules("// match /mithrilUsers/{id} { allow read: if true; }",
                   "match /{collection}/{id} { allow get: if true; }",
                   "match /mithrilSessions/{id} { /* allow write: if true; */ allow write: if (false); }")
    assert _targets(identity_violations(rules)) == {"session", "user"}  # the {collection} wildcard covers both


@pytest.mark.parametrize("cond,keeps", [
    (_KEEPS, True), (f"({_KEEPS})", True), (f"{_SIGNED_IN} && ({_KEEPS})", True),
    ("request.resource.data.ownerId == resource.data.ownerId && request.auth != null", True),
    ('request.resource.data.get("ownerId", null) == resource.data.get("ownerId", null)', True),
    (f"{_SIGNED_IN} || {_KEEPS}", False), (f"{_KEEPS} ? true : true", False),
    ("request.resource.data.ownerId != null", False), ("resource.data.ownerId == request.auth.uid", False),
    (f"({_SIGNED_IN} || true) && {_KEEPS}", True),  # an || inside brackets is part of one conjunct
])
def test_the_owner_clause_must_be_part_of_a_plain_conjunction(cond, keeps):
    assert _keeps_the_owner({"update"}, cond) is keeps


def test_a_create_as_the_caller_is_not_enough_but_a_delete_by_the_owner_is():
    as_the_caller = f"{_SIGNED_IN} && request.resource.data.ownerId == request.auth.uid"
    assert not _keeps_the_owner({"create"}, as_the_caller)  # review 2, R2-M1: delete, then take over
    by_the_owner = f"{_SIGNED_IN} && resource.data.ownerId == request.auth.uid"
    assert _keeps_the_owner({"delete"}, by_the_owner)
    assert not _keeps_the_owner({"update"}, by_the_owner) and not _keeps_the_owner({"delete", "update"}, by_the_owner)
    assert _keeps_the_owner({"create"}, _KEEPS) and _keeps_the_owner({"delete"}, _KEEPS)
    assert _keeps_the_owner({"delete"}, "resource.data.get('ownerId', null) == request.auth.uid")  # its other spelling


def test_whitespace_is_squeezed_only_outside_strings():
    assert _squeezed("request.resource.data.get( 'owner Id' , null )") == "request.resource.data.get('owner Id',null)"
    assert _squeezed('a == "b c"') == "a=='b c'"
    assert _squeezed("X == y") == "X==y"  # mutation round 6: only a quote opens a string


def test_a_condition_splits_only_at_its_top_level_ands():
    """Mutation round 6: an ``&&`` with no spaces, a capital ``X``, brackets that do not wrap a whole part, nested ones."""
    assert _conjuncts("a&&b") == ["a", "b"]
    assert _conjuncts("aXb && (c)") == ["aXb", "c"]
    assert _conjuncts("(aXb)") == ["aXb"]
    assert _conjuncts("(a) == (b)") == ["(a)==(b)"]
    assert _conjuncts("((a) || b) && c") == ["(a)||b", "c"]
    assert _conjuncts("a || b") is None and _conjuncts("a ? b : c") is None


def test_an_owner_change_on_one_named_project_or_series_is_found():
    """Mutation round 6: a rule on one literal document ID, not only on a wildcard."""
    found = identity_violations(_rules("match /projects/p1 { allow update: if true; } "
                                       "match /series/s1 { allow update: if true; }"))
    assert {v.split(":")[0] for v in found} == {"owner", "series"}


def test_rules_that_cannot_be_read_fail_rather_than_pass():
    with pytest.raises(UnreadableRulesError):
        identity_violations(_rules("match /mithrilUsers/{id} { allow read: if (true; }"))


@emulator
@pytest.mark.parametrize("name", sorted(FIXTURES))
def test_the_black_box_finds_what_a_client_can_do_to_identity(name):
    rules, _, expected = FIXTURES[name]
    allowed = identity_attempts_allowed(rules)
    assert {a.split(": ", 1)[1] for a in allowed} == expected
    if name == "open":
        assert {a.split(": ", 1)[0] for a in allowed} == set(CALLERS)  # every caller, the anonymous one included


@emulator
def test_the_black_box_sees_a_signed_in_stranger_forge_a_session():
    rules = _rules(f"match /mithrilSessions/{{id}} {{ allow create, update: if {_SIGNED_IN}; }}")
    allowed = identity_attempts_allowed(rules)
    assert "anonymous-auth: create a session for the admin" in allowed and "other: raise a session's role" in allowed
    assert not any(a.startswith("anonymous: ") for a in allowed)


@emulator
def test_rules_the_emulator_refuses_stop_the_black_box():
    """Mutation round 6: rules that do not compile must stop the check, never leave the emulator on other rules."""
    with pytest.raises(AssertionError, match="did not take the rules"):
        identity_attempts_allowed("this is not a rules file")


@emulator
def test_under_the_b_shape_only_the_owner_may_change_their_own_project():
    """A control (review 1, L-5): the callers' identities are real. The owner may rename their project; nobody else may."""
    rules = FIXTURES["B shape: keyed on the signed-in user"][0]
    project = f"demo-identity-{uuid.uuid4().hex[:8]}"
    assert _call("PUT", f"/emulator/v1/projects/{project}:securityRules",
                 {"rules": {"files": [{"name": "firestore.rules", "content": rules}]}}) == 200
    docs = f"/v1/projects/{project}/databases/(default)/documents"
    assert _call("PATCH", f"{docs}/projects/p1", SEED["projects/p1"], token="owner") == 200
    rename = (f"{docs}/projects/p1?updateMask.fieldPaths=name", _fields(name="renamed"))
    assert _call("PATCH", *rename, token=_signed_in(project, OWNER)) == 200
    for uid in (OTHER, ADMIN, ANON):
        assert _call("PATCH", *rename, token=_signed_in(project, uid)) == 403
    assert _call("PATCH", *rename) == 403
