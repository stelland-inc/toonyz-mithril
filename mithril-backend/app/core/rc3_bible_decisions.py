"""RC4 T1 (owner model, design §4.10 and §4.12): the Environment Owner's decisions on a room. Pure: no I/O.

Three states stay distinct and are never merged:
- **recommended candidate**: ``masterSelection.recommendation`` (a script, or the owner's instruction recorded
  by a script). It changes nothing else;
- **selected master**: ``masterSelection.state = "selected"`` (the owner). It creates a layout version from the
  selected group and sets binding roles; the room stays ``draft``;
- **approved canonical environment**: ``approval.state = "approved"`` on the room, its layout version and the
  selected group's bindings (the owner).

Every function returns a **decision result**: ``{room, env, versions, bindings, decision}``, where ``versions``
are layout-version docs to write, ``bindings`` are ``{binding, entry}`` changes, and ``decision`` is the entry
for the room's append-only log (``rooms/{roomId}/decisions/{n}``): ``{n, kind, by, at, reason, before, after}``,
with ``before`` and ``after`` holding the room's decision fields and every binding's mutable fields. A revert
restores an earlier ``after`` as a new decision. Recommendations never become decisions on their own.
"""

from __future__ import annotations

import copy
from typing import Any

from app.core import rc3_bible_bindings as bindings
from app.core.rc3_bible_bindings import BindingError
from app.core.rc3_bible_drafts import NOTE

ROOM_FIELDS = ("masterSelection", "approval", "currentVersion", "pendingVersion")
KINDS = ("recommend", "reject_recommendation", "select_master", "approve", "propose_change", "approve_change", "revert")
AWAITING = "the environment owner's selection"
_DRAFT = {"state": "draft", "by": None, "at": None}


def _snap(room: dict[str, Any], bindings_: list[dict[str, Any]]) -> dict[str, Any]:
    return {"room": {k: copy.deepcopy(room.get(k)) for k in ROOM_FIELDS},
            "bindings": {b["bindingId"]: bindings.fields(b) for b in bindings_}}


def _need_reason(reason: str) -> None:
    if not str(reason or "").strip():
        raise BindingError("REASON", "every decision carries a reason")


def _result(kind: str, room: dict[str, Any], room_after: dict[str, Any], before_bindings: list[dict[str, Any]],
            changes: list[dict[str, Any]], by: str, at: str, reason: str, env: dict[str, Any] | None = None,
            versions: list[dict[str, Any]] | None = None, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    after_bindings = {b["bindingId"]: b for b in before_bindings}
    for change in changes:
        after_bindings[change["binding"]["bindingId"]] = change["binding"]
    n = int(room.get("decisionVersion") or 0) + 1
    room_after = {**room_after, "decisionVersion": n, "updatedBy": by, "updatedAt": at}
    decision = {"n": n, "kind": kind, "by": by, "at": at, "reason": reason,
                "before": _snap(room, before_bindings), "after": _snap(room_after, list(after_bindings.values())),
                **(extra or {})}
    return {"room": room_after, "env": env, "versions": versions or [], "bindings": changes, "decision": decision}


def _selection(room: dict[str, Any]) -> dict[str, Any]:
    return dict(room.get("masterSelection") or {"state": "pending", "candidates": []})


# --- recommended candidate -----------------------------------------------------------------------


def recommend(room: dict[str, Any], room_bindings: list[dict[str, Any]], group: str, reasons: list[str],
              evidence: dict[str, Any], source: str, by: str, at: str) -> dict[str, Any] | None:
    """Record ``group`` as the recommended candidate (status ``provisional``). Selects nothing. ``None`` when
    the same recommendation is already recorded."""
    if bindings.actor_kind(by) == "unknown":
        raise BindingError("ACTOR", f"unknown actor {by!r}")
    selection = _selection(room)
    if selection.get("state") != "pending":
        raise BindingError("MASTER_SELECTED", "a master is already selected; revert it before recommending")
    if group not in (selection.get("candidates") or []):
        raise BindingError("GROUP", f"{group!r} is not an evidence group of this room")
    reasons = [r for r in reasons if str(r).strip()]
    if not reasons:
        raise BindingError("REASON", "a recommendation documents its reasoning")
    current = selection.get("recommendation") or {}
    wanted = {"group": group, "status": "provisional", "reasons": reasons, "source": source, "awaiting": AWAITING}
    if {k: current.get(k) for k in wanted} == wanted and selection.get("note") == NOTE:
        return None
    recommendation = {**wanted, "evidence": evidence, "recordedBy": by, "at": at}
    after = {**room, "masterSelection": {**selection, "note": NOTE, "recommendation": recommendation}}
    return _result("recommend", room, after, room_bindings, [], by, at, f"recommend group {group}")


def reject_recommendation(room: dict[str, Any], room_bindings: list[dict[str, Any]], by: str, owner_id: str | None,
                          at: str, reason: str) -> dict[str, Any]:
    """The owner rejects the provisional recommendation. It stays on record as ``rejected``."""
    bindings.require_owner(by, owner_id)
    _need_reason(reason)
    selection = _selection(room)
    current = selection.get("recommendation") or {}
    if current.get("status") != "provisional":
        raise BindingError("NO_RECOMMENDATION", "there is no provisional recommendation to reject")
    rejected = {**current, "status": "rejected", "rejectedBy": by, "rejectedAt": at, "rejectionReason": reason}
    after = {**room, "masterSelection": {**selection, "recommendation": rejected}}
    return _result("reject_recommendation", room, after, room_bindings, [], by, at, reason)


# --- selected master -----------------------------------------------------------------------------


def _master_version(base: dict[str, Any], group: str, number: int, views: list[dict[str, Any]], by: str, at: str) -> dict:
    def split(items: list[dict[str, Any]]) -> tuple[list[dict], dict[str, list[dict]]]:
        mine = [i for i in items if i.get("evidenceGroup") in (group, None)]
        others: dict[str, list[dict]] = {}
        for i in items:
            if i.get("evidenceGroup") not in (group, None):
                others.setdefault(i["evidenceGroup"], []).append(i)
        return mine, others

    objects, other_objects = split(base.get("objects") or [])
    zones, other_zones = split(base.get("zones") or [])
    coverage = base.get("coverage") or {}
    if coverage and all(isinstance(v, dict) for v in coverage.values()):
        coverage = coverage.get(group) or {}
    light = (base.get("look") or {}).get("light")
    if isinstance(light, dict):
        light = light.get(group)
    seen = {v["viewId"] for v in views if v.get("evidenceGroup") == group}
    walls = [{**w, "seenFrom": [v for v in w.get("seenFrom") or [] if v in seen]} for w in base.get("walls") or []]
    return {
        **copy.deepcopy(base), "version": number, "basedOn": base.get("version"), "kind": "master_selection",
        "reason": f"master selected: group {group}", "layoutBasis": f"group {group} (selected master)",
        "objects": objects, "zones": zones, "walls": walls, "coverage": coverage, "look": {"light": light},
        "otherEvidence": {g: {"objects": other_objects.get(g, []), "zones": other_zones.get(g, [])}
                          for g in sorted(set(other_objects) | set(other_zones))},
        "approval": dict(_DRAFT), "approvedBy": None, "approvedAt": None, "confidence": "inferred",
        "createdBy": by, "createdAt": at,
    }


def select_master(room: dict[str, Any], base_version: dict[str, Any], views: list[dict[str, Any]],
                  room_bindings: list[dict[str, Any]], group: str, by: str, owner_id: str | None, at: str,
                  reason: str, next_version: int, view_id: str | None = None) -> dict[str, Any] | None:
    """The owner selects ``group``'s picture as the master. Creates layout version ``next_version`` from the
    evidence version, sets the binding roles, keeps every other group as evidence. The room stays ``draft``.
    ``None`` when that view is already the selected master."""
    bindings.require_owner(by, owner_id)
    _need_reason(reason)
    if ((room.get("approval") or {}).get("state") or "draft") != "draft":
        raise BindingError("APPROVED", "the room is approved: revert the approval before changing its master")
    selection = _selection(room)
    if group not in (selection.get("candidates") or []):
        raise BindingError("GROUP", f"{group!r} is not an evidence group of this room")
    mine = [v for v in views if v.get("evidenceGroup") == group]
    if view_id is None:
        masters = [v for v in mine if v.get("kind") == "sheet_master"] or mine
        if not masters:
            raise BindingError("VIEW", f"group {group} has no view")
        view = sorted(masters, key=lambda v: v["viewId"])[0]
    else:
        view = next((v for v in mine if v["viewId"] == view_id), None)
        if view is None:
            raise BindingError("VIEW", f"{view_id!r} is not a view of group {group}")
    if selection.get("state") == "selected" and (selection.get("group"), selection.get("viewId")) == (group, view["viewId"]):
        return None  # already the selected master: nothing to decide
    master_sheet = (view["sources"][0]["projectId"], view["sources"][0]["backgroundId"])
    changes = []
    for b in sorted(room_bindings, key=lambda x: x["bindingId"]):
        if b.get("state") == "deprecated":
            continue
        if b.get("evidenceGroup") == group:
            role = "master" if (b["projectId"], b["backgroundId"]) == master_sheet else "view"
        else:
            role = "candidate"
        if role == b.get("role"):
            continue
        if b.get("state") != "draft":
            raise BindingError("NOT_DRAFT", f"binding {b['bindingId']} is {b.get('state')}; revert it first")
        updated, entry = bindings.update_draft(b, {"role": role}, by, at, reason, owner_id=owner_id)
        changes.append({"binding": updated, "entry": entry})
    recommendation = selection.get("recommendation")
    if recommendation and recommendation.get("status") in ("provisional", "accepted", "not_followed"):
        recommendation = {**recommendation, "status": "accepted" if recommendation.get("group") == group else "not_followed"}
    version = _master_version(base_version, group, next_version, views, by, at)
    after = {**room, "currentVersion": next_version,
             "masterSelection": {**selection, "state": "selected", "group": group, "viewId": view["viewId"],
                                 "selectedBy": by, "selectedAt": at, "reason": reason,
                                 "recommendation": recommendation}}
    return _result("select_master", room, after, room_bindings, changes, by, at, reason, versions=[version],
                   extra={"group": group, "viewId": view["viewId"], "version": next_version})


# --- approved canonical environment ------------------------------------------------------------------


def approve(room: dict[str, Any], env: dict[str, Any], version: dict[str, Any], room_bindings: list[dict[str, Any]],
            by: str, owner_id: str | None, at: str, reason: str, other_rooms_approved: bool = True) -> dict[str, Any]:
    """The owner approves the room with its current layout version (and object inventory) and the selected
    group's bindings. Needs a selected master."""
    bindings.require_owner(by, owner_id)
    _need_reason(reason)
    selection = _selection(room)
    if selection.get("state") != "selected":
        raise BindingError("NO_MASTER", "select the master before approving the room")
    if ((room.get("approval") or {}).get("state") or "draft") != "draft":
        raise BindingError("ALREADY_APPROVED", "the room is already approved; approve a change instead")
    if int(version.get("version") or 0) != int(room.get("currentVersion") or 0):
        raise BindingError("VERSION", "approve the room's current layout version")
    stamp = {"state": "approved", "by": by, "at": at}
    approved_version = {**version, "approval": stamp, "approvedBy": by, "approvedAt": at}
    changes, siblings = [], list(room_bindings)
    chosen = [b for b in room_bindings if b.get("evidenceGroup") == selection.get("group") and b.get("state") == "draft"]
    for b in sorted(chosen, key=lambda x: (x.get("role") != "master", x["bindingId"])):
        others = [s for s in siblings if s["bindingId"] != b["bindingId"]]
        updated, entry = bindings.transition(b, "approved", by, at, reason, owner_id, siblings=others)
        siblings = [*others, updated]
        changes.append({"binding": updated, "entry": entry})
    after = {**room, "approval": {**stamp, "version": room.get("currentVersion"), "reason": reason}}
    env_after = {**env, "approval": dict(stamp) if other_rooms_approved else env.get("approval")}
    return _result("approve", room, after, room_bindings, changes, by, at, reason, env=env_after,
                   versions=[approved_version], extra={"version": room.get("currentVersion")})


def propose_change(room: dict[str, Any], room_bindings: list[dict[str, Any]], version: dict[str, Any],
                   impact: dict[str, Any], by: str, at: str, reason: str, next_version: int) -> dict[str, Any]:
    """A change to an **approved** room arrives as a pending layout version, with its impact assessment.
    Anyone may propose; only the owner approves it."""
    if bindings.actor_kind(by) == "unknown":
        raise BindingError("ACTOR", f"unknown actor {by!r}")
    _need_reason(reason)
    if ((room.get("approval") or {}).get("state")) != "approved":
        raise BindingError("NOT_APPROVED", "a draft room changes directly; only an approved room takes a pending version")
    if room.get("pendingVersion"):
        raise BindingError("PENDING_EXISTS", f"version {room['pendingVersion']} is already waiting for the owner")
    pending = {**copy.deepcopy(version), "version": next_version, "basedOn": room.get("currentVersion"),
               "approval": dict(_DRAFT), "approvedBy": None, "approvedAt": None, "impact": impact,
               "createdBy": by, "createdAt": at}
    after = {**room, "pendingVersion": next_version}
    return _result("propose_change", room, after, room_bindings, [], by, at, reason, versions=[pending],
                   extra={"version": next_version})


def approve_change(room: dict[str, Any], version: dict[str, Any], room_bindings: list[dict[str, Any]], by: str,
                   owner_id: str | None, at: str, reason: str) -> dict[str, Any]:
    """The owner approves the pending version of an approved room; it becomes current."""
    bindings.require_owner(by, owner_id)
    _need_reason(reason)
    number = int(version.get("version") or 0)
    if not room.get("pendingVersion") or int(room["pendingVersion"]) != number:
        raise BindingError("NO_PENDING", f"version {number} is not the room's pending version")
    stamp = {"state": "approved", "by": by, "at": at}
    approved_version = {**version, "approval": stamp, "approvedBy": by, "approvedAt": at}
    after = {**room, "currentVersion": number, "pendingVersion": None,
             "approval": {**(room.get("approval") or {}), **stamp, "version": number, "reason": reason}}
    return _result("approve_change", room, after, room_bindings, [], by, at, reason, versions=[approved_version],
                   extra={"version": number})


# --- revert ----------------------------------------------------------------------------------------


def revert(room: dict[str, Any], env: dict[str, Any] | None, decisions: list[dict[str, Any]],
           room_bindings: list[dict[str, Any]], to_n: int, by: str, owner_id: str | None, at: str,
           reason: str) -> dict[str, Any]:
    """The owner restores the room and its bindings to how they stood after decision ``to_n`` (0: before the
    first decision), as a new decision. Layout versions are kept; nothing is deleted."""
    bindings.require_owner(by, owner_id)
    _need_reason(reason)
    ordered = sorted(decisions, key=lambda d: int(d["n"]))
    if not ordered:
        raise BindingError("NO_DECISIONS", "this room has no decisions to revert")
    if int(to_n) == 0:
        target = ordered[0]["before"]
    else:
        found = next((d for d in ordered if int(d["n"]) == int(to_n)), None)
        if found is None:
            raise BindingError("DECISION", f"no decision {to_n}")
        target = found["after"]
    after = {**room, **copy.deepcopy(target["room"])}
    changes = []
    for b in sorted(room_bindings, key=lambda x: x["bindingId"]):
        wanted = target["bindings"].get(b["bindingId"])
        if wanted is None:
            continue  # created after that decision: left as it is
        updated, entry = bindings.restore(b, wanted, by, at, reason, owner_id)
        if entry is not None:
            changes.append({"binding": updated, "entry": entry})
    env_after = None
    if env is not None:
        room_state = ((after.get("approval") or {}).get("state")) or "draft"
        env_state = ((env.get("approval") or {}).get("state")) or "draft"
        if room_state != env_state:
            env_after = {**env, "approval": {"state": room_state, "by": by if room_state == "approved" else None,
                                             "at": at if room_state == "approved" else None}}
    return _result("revert", room, after, room_bindings, changes, by, at, reason, env=env_after,
                   extra={"toDecision": int(to_n)})
