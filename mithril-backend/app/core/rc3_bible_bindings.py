"""RC4 D8 (design §4.12): Bible-owned background bindings. Pure: no I/O.

A **binding** links one existing background sheet (``projectId``, ``backgroundId``) to one canonical room
(``envId``, ``roomId``). It lives in the Background Bible (``{root}/backgroundBindings/{bindingId}``), never
on the background document. Every change returns the new binding and a **version entry** for its
append-only history (``…/versions/{n}``); history is never rewritten.

Rules:
- **U1** one binding per (project, background, environment, room): the ID is derived from them;
- **U2** a background's live bindings point at one room unless every one carries a ``multiRoom`` justification;
- **U3** a room has at most one live ``master`` binding;
- **U4** canonical only when ``approved`` and ``verified`` and the room is approved;
- **U5** stored identity evidence only: names, words or visual similarity never create a binding.

Actors are ``series_pd:<uid>`` (the Series PD, T1), ``pd:<uid>`` (a project PD) and ``script:<name>``. Only the
Series PD approves; a script can only create and update drafts.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from typing import Any

SCHEMA = "rc4.binding.v1"
STATES = ("draft", "approved", "deprecated")
ROLES = ("candidate", "master", "view")
MUTABLE = ("role", "evidenceGroup", "basis", "multiRoom", "state", "verified")
# Stored identity evidence (U5). Name, description and picture similarity are deliberately absent.
STORED_IDENTITY = frozenset({"same_place_key", "same_place_id", "series_copy", "same_doc_id"})


class BindingError(ValueError):
    """A refused change. ``code`` names the rule."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


def binding_id(project_id: str, background_id: str, env_id: str, room_id: str) -> str:
    """U1: one binding per (project, background, environment, room)."""
    key = "\x1f".join(str(x) for x in (project_id, background_id, env_id, room_id))
    return "bind_" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:20]


def actor_kind(by: str) -> str:
    """``series_pd`` | ``pd`` | ``script`` | ``unknown``."""
    head = str(by or "").split(":", 1)[0]
    return head if head in ("series_pd", "pd", "script") else "unknown"


def is_human(by: str) -> bool:
    return actor_kind(by) in ("series_pd", "pd")


def fields(binding: dict[str, Any] | None) -> dict[str, Any] | None:
    """The mutable fields a version entry records."""
    return None if binding is None else {k: binding.get(k) for k in MUTABLE}


def _check_basis(basis: list[dict[str, Any]]) -> None:
    if not any(str(b.get("kind")) in STORED_IDENTITY for b in basis or []):
        raise BindingError("IDENTITY_BASIS", "a binding needs stored identity evidence (U5), not a name or a picture")


def _check_role(role: str, by: str) -> None:
    if role not in ROLES:
        raise BindingError("ROLE", f"unknown role {role!r}")
    if role == "master" and not is_human(by):
        raise BindingError("MASTER_BY_PD", "a room's master is selected by a PD, never by a script")


def _entry(version: int, change: str, before: dict | None, after: dict | None, by: str, at: str, reason: str) -> dict:
    return {"version": version, "change": change, "before": before, "after": after, "by": by, "at": at,
            "reason": reason}


def new_binding(*, project_id: str, background_id: str, env_id: str, room_id: str, evidence_group: str | None,
                basis: list[dict[str, Any]], by: str, at: str, role: str = "candidate",
                multi_room: dict[str, Any] | None = None, reason: str = "") -> tuple[dict, dict]:
    """A new **draft**, unverified binding (version 1) and its ``create`` entry."""
    _check_basis(basis)
    _check_role(role, by)
    binding = {
        "bindingId": binding_id(project_id, background_id, env_id, room_id), "schema": SCHEMA,
        "projectId": project_id, "backgroundId": background_id, "envId": env_id, "roomId": room_id,
        "role": role, "evidenceGroup": evidence_group, "basis": list(basis), "multiRoom": multi_room,
        "state": "draft", "verified": False, "version": 1, "decision": None,
        "createdBy": by, "createdAt": at, "updatedBy": by, "updatedAt": at,
    }
    return binding, _entry(1, "create", None, fields(binding), by, at, reason or "created as a draft")


def update_draft(binding: dict[str, Any], changes: dict[str, Any], by: str, at: str,
                 reason: str = "") -> tuple[dict, dict | None]:
    """Change a **draft**'s role, evidence group, basis or multi-room note. ``(binding, None)`` when nothing
    changes (a re-run writes nothing)."""
    if binding.get("state") != "draft":
        raise BindingError("NOT_DRAFT", f"only a draft is updated; this one is {binding.get('state')}")
    allowed = {"role", "evidenceGroup", "basis", "multiRoom"}
    if set(changes) - allowed:
        raise BindingError("FIELDS", f"cannot update {sorted(set(changes) - allowed)}")
    after = {**binding, **changes}
    if fields(after) == fields(binding):
        return binding, None
    _check_basis(after["basis"])
    if after["role"] != binding.get("role"):
        _check_role(after["role"], by)
    version = int(binding.get("version") or 1) + 1
    after.update(version=version, updatedBy=by, updatedAt=at)
    return after, _entry(version, "update", fields(binding), fields(after), by, at, reason or "draft updated")


def conflicts(bindings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """U2 and U3 violations among live (not deprecated) bindings. Never resolved here: listed for the PD."""
    live = [b for b in bindings if b.get("state") != "deprecated"]
    out = []
    by_sheet: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for b in live:
        by_sheet[(b["projectId"], b["backgroundId"])].append(b)
    for (project_id, background_id), items in sorted(by_sheet.items()):
        rooms = sorted({(b["envId"], b["roomId"]) for b in items})
        if len(rooms) > 1 and not all((b.get("multiRoom") or {}).get("justification") for b in items):
            out.append({"code": "BINDING_MULTI_ROOM", "projectId": project_id, "backgroundId": background_id,
                        "rooms": [f"{e}/{r}" for e, r in rooms], "bindings": sorted(b["bindingId"] for b in items)})
    by_room: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for b in live:
        if b.get("role") == "master":
            by_room[(b["envId"], b["roomId"])].append(b)
    for (env_id, room_id), items in sorted(by_room.items()):
        if len(items) > 1:
            out.append({"code": "ROOM_MULTIPLE_MASTERS", "envId": env_id, "roomId": room_id,
                        "bindings": sorted(b["bindingId"] for b in items)})
    return out


def multi_room_refusal(candidate: dict[str, Any], existing: list[dict[str, Any]]) -> dict[str, Any] | None:
    """U2 for a binding about to be created: the conflict it would cause with the sheet's other live
    bindings, or None."""
    others = [b for b in existing if b.get("state") != "deprecated" and b["bindingId"] != candidate["bindingId"]
              and (b["projectId"], b["backgroundId"]) == (candidate["projectId"], candidate["backgroundId"])]
    found = [c for c in conflicts([*others, candidate]) if c["code"] == "BINDING_MULTI_ROOM"]
    return found[0] if found else None


def transition(binding: dict[str, Any], to: str, by: str, at: str, reason: str,
               siblings: list[dict[str, Any]] | None = None) -> tuple[dict, dict]:
    """``draft → approved`` (Series PD only), ``draft|approved → deprecated``, ``deprecated → draft`` (reopen).
    ``siblings`` are the scope's other bindings, checked for U2 and U3 before an approval."""
    state = binding.get("state")
    if to not in STATES:
        raise BindingError("STATE", f"unknown state {to!r}")
    if not reason:
        raise BindingError("REASON", "every decision carries a reason")
    if to == "approved":
        if state != "draft":
            raise BindingError("TRANSITION", f"{state} → approved")
        if actor_kind(by) != "series_pd":
            raise BindingError("APPROVER", "only the Series PD approves a binding (T1)")
        clash = conflicts([*(siblings or []), {**binding, "state": "approved"}])
        mine = [c for c in clash if binding["bindingId"] in c.get("bindings", [])]
        if mine:
            raise BindingError(mine[0]["code"], "resolve the conflict before approving")
        change, verified = "approve", True
    elif to == "deprecated":
        if state not in ("draft", "approved"):
            raise BindingError("TRANSITION", f"{state} → deprecated")
        if state == "approved" and actor_kind(by) != "series_pd":
            raise BindingError("APPROVER", "only the Series PD un-approves a binding (T1)")
        if not is_human(by):
            raise BindingError("APPROVER", "a PD deprecates a binding")
        change, verified = "deprecate", False
    else:  # draft
        if state != "deprecated":
            raise BindingError("TRANSITION", f"{state} → draft")
        if not is_human(by):
            raise BindingError("APPROVER", "a PD reopens a binding")
        change, verified = "reopen", False
    version = int(binding.get("version") or 1) + 1
    after = {**binding, "state": to, "verified": verified, "version": version, "updatedBy": by, "updatedAt": at,
             "decision": {"change": change, "by": by, "at": at, "reason": reason}}
    return after, _entry(version, change, fields(binding), fields(after), by, at, reason)


def rollback(binding: dict[str, Any], history: list[dict[str, Any]], to_version: int, by: str, at: str,
             reason: str) -> tuple[dict, dict]:
    """Restore version ``to_version``'s fields as a **new** version. A PD only; restoring an approved state
    needs the Series PD."""
    if not is_human(by):
        raise BindingError("APPROVER", "a PD rolls a binding back")
    if not reason:
        raise BindingError("REASON", "every decision carries a reason")
    target = next((h for h in history if int(h.get("version") or 0) == int(to_version)), None)
    if not target or not target.get("after"):
        raise BindingError("VERSION", f"no version {to_version}")
    restored = dict(target["after"])
    if restored.get("state") == "approved" and actor_kind(by) != "series_pd":
        raise BindingError("APPROVER", "only the Series PD restores an approved binding (T1)")
    version = int(binding.get("version") or 1) + 1
    after = {**binding, **restored, "version": version, "updatedBy": by, "updatedAt": at,
             "decision": {"change": "rollback", "by": by, "at": at, "reason": reason, "toVersion": int(to_version)}}
    return after, _entry(version, "rollback", fields(binding), fields(after), by, at, reason)


def canonical(binding: dict[str, Any], room: dict[str, Any] | None) -> bool:
    """U4."""
    return (binding.get("state") == "approved" and binding.get("verified") is True
            and ((room or {}).get("approval") or {}).get("state") == "approved")


def resolve(project_id: str, background_id: str, bindings: list[dict[str, Any]],
            rooms: dict[tuple[str, str], dict[str, Any]]) -> dict[str, Any]:
    """Which room a shot drawing this background resolves to. ``bible`` only through exactly one canonical
    binding; otherwise ``legacy`` (today's ``BG:<L_id>`` → sheet, place record, plates), with the draft rooms
    it would have used reported as shadow."""
    mine = [b for b in bindings if (b.get("projectId"), b.get("backgroundId")) == (project_id, background_id)
            and b.get("state") != "deprecated"]
    canon = [b for b in mine if canonical(b, rooms.get((b["envId"], b["roomId"])))]
    shadow = sorted({f"{b['envId']}/{b['roomId']}" for b in mine})
    if len(canon) == 1:
        b = canon[0]
        return {"binding": "bible", "envId": b["envId"], "roomId": b["roomId"], "bindingId": b["bindingId"]}
    if len(canon) > 1:
        reason = "several approved rooms: the scene must name one"
    elif mine:
        reason = "bound only by draft or unverified bindings, or the room is not approved"
    else:
        reason = "no Bible binding"
    return {"binding": "legacy", "reason": reason, "shadowRooms": shadow}
