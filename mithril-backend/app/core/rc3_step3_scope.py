"""Step 3 M1-6 (S3-101), phase 4 (A-07): where a project's records live, and the pin that holds it. Pure: no I/O.

**One scope rule** (owner decision 2026-12-19, in place of Q13's option D of 2026-11-27): a project's records live under
the project, also when it belongs to a series. Each episode has its own cards. What an earlier episode decided of a person
is copied into the next one by the server (``app/services/rc3_step3_carry.py``), in the owner's name and only between
projects of one owner, so a card that was filled in is never lost and an earlier episode's card never changes with a later
one. ``root_of`` says the root.

**The series gate stays closed** (Q13 condition 4): no record is ever kept under ``series/{id}``. ``SERIES_GATE_OPEN`` is a
constant, not a setting: no switch, argument or configuration opens it (K-9), and every series root is refused
(``SERIES_GATE_CLOSED``).

**Membership is read, never trusted.** A project's series is its document's ``seriesId``, which the browser writes. It
decides nothing here: no root, no refusal. Where it is used (the carry above), the server asks for the owner of both
projects.

**The pin** (preflight §6.2, Q13-a): ``projects/{p}/rc3Step3/scope``, created once, in the same transaction as the project's
first write through the store, and never written again. Every later write and every read for a page compares the root with
it: a project whose pin says another root is refused (``SCOPE_MOVED``). Records are never moved by the store; an
authorized move mechanism does not exist yet (Q13 condition 3). The pin is also Q13-a's marker that the project has Step 3 records, written by the store only,
for the Firestore rules to refuse a membership change (A-09).

**Not written here:** the series dependants marker (Q13-a): no series record can be written while the gate is closed.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_store_plan as planner

SERIES_GATE_OPEN = False  # Q13 condition 4. Never opened: each episode keeps its own cards (owner, 2026-12-19)

SCOPE_SCHEMA = "rc3Step3Scope/1"
SCOPE_COLLECTION, SCOPE_DOC = "rc3Step3", "scope"

SERIES_GATE_CLOSED = "SERIES_GATE_CLOSED"  # a series' records are out of reach until design A
NO_PROJECT = "NO_PROJECT"  # the project the root names does not exist
SERIES_ID = "SERIES_ID"  # kept for what older answers say: a project's series is no longer read here
SCOPE_MOVED = "SCOPE_MOVED"  # the project's records were pinned to another root, or would now live elsewhere
PIN_STORED = "PIN_STORED"  # the pin is not one the store writes

_PIN_FIELDS = frozenset({"schema", "projectId", "root", "by", "at"})
_ID = re.compile(planner._ID)  # a document ID, as the planner takes one


def _project_id(project_id: Any) -> str:
    if type(project_id) is not str or not _ID.fullmatch(project_id):
        raise planner.PlanError("ADDRESS", "this is no project ID", what="project")
    return project_id


def project_root(project_id: str) -> str:
    """The root of a project's own records: ``projects/{id}``."""
    return f"projects/{_project_id(project_id)}"


def pin_path(project_id: str) -> str:
    return f"{project_root(project_id)}/{SCOPE_COLLECTION}/{SCOPE_DOC}"


def require_open(root: str) -> None:
    """A root the store may use at all: a series' only once the gate is open (it is not)."""
    if planner.from_series(root) and not SERIES_GATE_OPEN:
        raise planner.PlanError(SERIES_GATE_CLOSED, "a series' records are out of reach until design A", root=root)


def project_of(root: str) -> str:
    """The project whose records ``root`` holds. Only a project root names one; a series root is refused first."""
    require_open(root)
    if planner.from_series(root):  # unreachable while the gate is closed; a series root names no one project
        raise planner.PlanError(SERIES_GATE_CLOSED, "a series root names no project", root=root)
    return planner.episode_of(root)


def root_of(project_id: str, project: Any) -> str:
    """Where the project's records live: under the project itself, in a series or not (owner, 2026-12-19). ``project`` is
    the project's document as read (None: there is none). Refused when there is no project."""
    own = project_root(project_id)
    if not isinstance(project, dict):
        raise planner.PlanError(NO_PROJECT, "there is no such project", project=project_id)
    return own


def pin_doc(root: str, project_id: str, *, by: str, at: str) -> dict[str, Any]:
    """The pin, in the store's form: ``{doc, meta}``."""
    if facts.writer_kind(by) == facts.UNKNOWN_WRITER or not facts.is_time(at):
        raise planner.PlanError("WRITER", "the pin records who wrote first, and when")
    return planner.wrap({"schema": SCOPE_SCHEMA, "projectId": _project_id(project_id), "root": root, "by": by, "at": at},
                        rules=planner.RULES)


def pinned(project_id: str, pin: Any) -> str:
    """The root a stored pin holds. Refused when it is not a pin the store writes, or another project's."""
    doc = pin.get("doc") if isinstance(pin, dict) and set(pin) == {"doc", "meta"} else None
    if not isinstance(doc, dict) or set(doc) != _PIN_FIELDS or doc["schema"] != SCOPE_SCHEMA or (
            doc["projectId"] != _project_id(project_id) or type(doc["root"]) is not str):
        raise planner.PlanError(PIN_STORED, "the project's pin is not one the store writes", project=project_id)
    return doc["root"]


def scope_of(root: str, project: Any, pin: Any) -> str | None:
    """The scope's verdict on reading or writing ``root``: the project's ID when the pin holds it (None when the project has
    no pin yet). Refused when the gate is closed, the project is gone, or its records live elsewhere now or were pinned
    elsewhere."""
    project_id = project_of(root)
    chosen = root_of(project_id, project)
    if chosen != root:  # no project root is another's today; kept so a later rule cannot move records unseen
        raise planner.PlanError(SCOPE_MOVED, "the project's records live elsewhere now", root=root, now=chosen)
    if pin is None:
        return None
    held = pinned(project_id, pin)
    if held != root:
        raise planner.PlanError(SCOPE_MOVED, "the project's records are pinned to another root", root=root, pinned=held)
    return project_id


def scope_writes(root: str, project: Any, pin: Any, *, by: str, at: str) -> list[dict[str, Any]]:
    """What a write under ``root`` adds for its scope: the pin, created, for the project's first write; nothing once it is
    there and holds. Refused as ``scope_of`` refuses."""
    if scope_of(root, project, pin) is not None:
        return []
    project_id = project_of(root)
    return [{"op": "create", "path": pin_path(project_id), "data": pin_doc(root, project_id, by=by, at=at)}]
