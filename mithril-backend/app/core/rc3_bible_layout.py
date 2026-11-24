"""RC4 E2-4 (design §4.5, §4.6, §12.3; E2-D6; E2-4 Q2, Q5-Q8, Q10, Q12): the owner's wall-order edit of a room's
object inventory. Pure: no I/O, no clock.

An edit replaces **only** a layout version's ``objects``. ``compose_version`` builds the new version from the room's
current one: everything else (zones, walls, shape, look, coverage, other evidence) is copied unchanged, and the
decision that stores it (``propose_change`` for an approved room, ``edit_layout`` for a draft) numbers it.

Positions stay qualitative (E2-D6): an object stands ``against`` a wall (N, E, S, W) at an ``order`` along it, or
against no wall. Rules:

- existing objects keep their ``objectId``, ``name``, ``category`` and ``description`` (Q7); the owner may change
  their wall, order, permanence and essential flag, or remove them;
- a new object gets a server-made id that no version of the room has used (Q6), and its permanence and essential
  flag default from its category, as migration does;
- an object a zone anchors cannot be removed or moved to another wall (Q5): zones are not edited here, and E1 derives
  the space beyond a boundary door from its anchor;
- the orders on each wall are exactly 1..k;
- what the owner changed or added becomes ``confidence: measured`` with the owner as its source (Q8). An object the
  owner changed is one whose wall, essential flag or permanence changed, or whose order changed **and** that the
  editor marks ``moved`` (the owner moved it). An object whose order shifted only because another object moved,
  arrived or left (renumbered) keeps its confidence and source, as does every untouched object. Without ``moved``, an
  order change alone never makes an object ``measured``.
- RC4 E2-4b (S-1): an object the owner takes from a view read carries a ``fromRead`` hint (never stored), checked by
  the caller's ``read_hint`` (``rc3_bible_read.hint_confidence``). Taken as suggested, it becomes ``confidence: read``
  with the read as its source; changed further, it is ``measured`` like any owner edit. A hint that names no
  suggestion it takes is refused (``READ_HINT``), and so is any hint when no ``read_hint`` is given.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable, Iterable
from typing import Any

from app.core import rc3_environments as env
from app.core.rc3_bible_bindings import BindingError

WALLS = env.COMPASS  # N, E, S, W
CATEGORIES = (*sorted(env.PERMANENCE), )  # the categories migration produces, ``unclassified`` included
PERMANENCES = ("fixed", "movable", "temporary")
MAX_OBJECTS = 100  # Q12
NAME_MAX = 80
DESCRIPTION_MAX = 300

EDITABLE = ("against", "order", "permanence", "continuityEssential")  # Q7: what changes on an existing object
NEW_ONLY = ("name", "category", "description")  # Q7: set once, on a new object
# Q8: the editor's statement that the owner moved this object (a hint about who changed an order, never stored).
MOVED = "moved"
# RC4 E2-4b (S-1): the editor's statement that this object was taken from a view read (checked, never stored).
FROM_READ = "fromRead"
_ALLOWED_KEYS = frozenset(("objectId", *EDITABLE, *NEW_ONLY, MOVED, FROM_READ))
# ``(hint, edited object, current object or None) -> {confidence, source} | None``; raises ``READ_HINT``.
ReadHint = Callable[[Any, dict[str, Any], dict[str, Any] | None], dict[str, str] | None]
# What a layout version keeps of its own lifecycle; a composed edit starts without them.
_VERSION_LIFECYCLE = ("version", "basedOn", "approval", "approvedBy", "approvedAt", "impact", "createdBy",
                      "createdAt", "reviewChecklist", "reviewChecks", "reviewOverride", "changes", "reason")
_OBJECT_ID = re.compile(r"^obj_[a-z0-9_]{1,80}$")


def _wall_index(wall: str | None) -> int:
    return WALLS.index(wall) if wall in WALLS else len(WALLS)


def _sorted(objects: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(objects, key=lambda o: (_wall_index(o.get("against")), o.get("order") or 0, str(o.get("objectId"))))


def anchored_ids(version: dict[str, Any] | None) -> set[str]:
    """The objects a zone of the version anchors (``zones[].anchors``)."""
    return {a for z in (version or {}).get("zones") or [] if isinstance(z, dict) for a in z.get("anchors") or []}


def used_ids(versions: Iterable[dict[str, Any]]) -> set[str]:
    """Every object id any version of the room has used, other evidence included: a new id never reuses one."""
    used: set[str] = set()
    for version in versions:
        for obj in (version or {}).get("objects") or []:
            if isinstance(obj, dict) and obj.get("objectId"):
                used.add(obj["objectId"])
        for group in ((version or {}).get("otherEvidence") or {}).values():
            for obj in (group or {}).get("objects") or []:
                if isinstance(obj, dict) and obj.get("objectId"):
                    used.add(obj["objectId"])
    return used


def new_object_id(name: str, used: set[str]) -> str:
    """``obj_<slug>`` of the name (the migration's rule), suffixed ``_2``, ``_3``… until it is unused."""
    base = env.stable_id("obj", name)
    candidate, n = base, 1
    while candidate in used:
        n += 1
        candidate = f"{base}_{n}"
    return candidate


def _refuse(code: str, message: str) -> BindingError:
    return BindingError(code, message)


def _check_place(label: str, against: Any, order: Any) -> None:
    if against is not None and against not in WALLS:
        raise _refuse("OBJECT_ORDER", f"{label}: against must be one of {', '.join(WALLS)} or none, not {against!r}")
    if against is None:
        if order is not None:
            raise _refuse("OBJECT_ORDER", f"{label}: an object against no wall has no order")
    elif not (isinstance(order, int) and not isinstance(order, bool) and order >= 1):
        raise _refuse("OBJECT_ORDER", f"{label}: an object on a wall needs an order of 1 or more")


def _check_flags(label: str, entry: dict[str, Any]) -> None:
    if "permanence" in entry and entry["permanence"] not in PERMANENCES:
        raise _refuse("OBJECT_FIELD", f"{label}: permanence must be one of {', '.join(PERMANENCES)}")
    if "continuityEssential" in entry and not isinstance(entry["continuityEssential"], bool):
        raise _refuse("OBJECT_FIELD", f"{label}: continuityEssential must be true or false")
    if MOVED in entry and not isinstance(entry[MOVED], bool):
        raise _refuse("OBJECT_FIELD", f"{label}: moved must be true or false")


def owner_changed(before: dict[str, Any], after: dict[str, Any], moved: bool) -> bool:
    """Q8: whether the owner changed this existing object: its wall, essential flag or permanence changed, or its
    order changed and the editor says the owner moved it. A renumbered object (its order shifted because another
    object moved, arrived or left) is not owner-changed."""
    if after.get("against") != before.get("against"):
        return True
    if bool(after.get("continuityEssential")) != bool(before.get("continuityEssential")):
        return True
    if after.get("permanence") != before.get("permanence"):
        return True
    return bool(moved) and after.get("order") != before.get("order")


def _from_read(read_hint: ReadHint | None, entry: dict[str, Any],
               current: dict[str, Any] | None) -> dict[str, str] | None:
    """S-1: what a ``fromRead`` hint makes of the object (``None`` without a hint, or when it was changed further)."""
    if FROM_READ not in entry:
        return None
    if read_hint is None:
        raise _refuse("READ_HINT", "fromRead is accepted only where the room's reads are checked")
    return read_hint(entry[FROM_READ], entry, current)


def validate_objects(base: dict[str, Any], edited: Any, versions: Iterable[dict[str, Any]], *,
                     source: str, read_hint: ReadHint | None = None) -> list[dict[str, Any]]:
    """The edited inventory, validated and completed into full objects (sorted by wall and order). ``edited`` lists
    every object of the new layout: an existing one by its ``objectId`` with any of ``EDITABLE`` (and ``moved`` when
    the owner moved it, Q8), a new one without an id and with ``name`` and ``category``. ``moved`` is never stored.
    Refusals: ``OBJECT_LIMIT``, ``OBJECT_ID``, ``OBJECT_FIELD``, ``OBJECT_ORDER``, ``OBJECT_ANCHORS_ZONE``,
    ``NO_CHANGE``."""
    if not isinstance(edited, list) or not all(isinstance(e, dict) for e in edited):
        raise _refuse("OBJECT_FIELD", "objects must be a list of objects")
    if len(edited) > MAX_OBJECTS:
        raise _refuse("OBJECT_LIMIT", f"a layout holds at most {MAX_OBJECTS} objects")
    base_objects = {o["objectId"]: o for o in base.get("objects") or [] if isinstance(o, dict) and o.get("objectId")}
    used = used_ids(versions) | set(base_objects)
    anchors = anchored_ids(base)
    seen: set[str] = set()
    out: list[dict[str, Any]] = []

    for i, entry in enumerate(edited):
        extra = sorted(set(entry) - _ALLOWED_KEYS)
        if extra:
            raise _refuse("OBJECT_FIELD", f"object {i + 1}: unknown field(s) {extra}")
        oid = entry.get("objectId")
        if oid is not None:  # an existing object
            if not isinstance(oid, str) or oid not in base_objects:
                raise _refuse("OBJECT_ID", f"{oid!r} is not an object of the current layout")
            if oid in seen:
                raise _refuse("OBJECT_ID", f"{oid} is listed twice")
            seen.add(oid)
            current = base_objects[oid]
            for key in NEW_ONLY:  # Q7: never renamed, recategorised or redescribed here
                if key in entry and entry[key] != current.get(key):
                    raise _refuse("OBJECT_FIELD", f"{oid}: {key} cannot change on an existing object")
            _check_flags(oid, entry)
            updated = {**copy.deepcopy(current), **{k: entry[k] for k in EDITABLE if k in entry}}
            _check_place(oid, updated.get("against"), updated.get("order"))
            if oid in anchors and updated.get("against") != current.get("against"):
                raise _refuse("OBJECT_ANCHORS_ZONE", f"{oid} anchors a zone: it stays on its wall")
            taken = _from_read(read_hint, entry, current)
            if taken:  # E2-4b S-1: moved as a read suggested
                updated["confidence"], updated["source"] = taken["confidence"], taken["source"]
            elif owner_changed(current, updated, entry.get(MOVED, False)):
                updated["confidence"], updated["source"] = "measured", source
            out.append(updated)
        else:  # a new object
            name = str(entry.get("name") or "").strip()
            if not name or len(name) > NAME_MAX:
                raise _refuse("OBJECT_FIELD", f"object {i + 1}: a new object needs a name of 1 to {NAME_MAX} characters")
            category = entry.get("category")
            if category not in CATEGORIES:
                raise _refuse("OBJECT_FIELD", f"{name}: category must be one of {', '.join(CATEGORIES)}")
            description = str(entry.get("description") or "").strip()
            if len(description) > DESCRIPTION_MAX:
                raise _refuse("OBJECT_FIELD", f"{name}: the description is longer than {DESCRIPTION_MAX} characters")
            _check_flags(name, entry)
            _check_place(name, entry.get("against"), entry.get("order"))
            taken = _from_read(read_hint, entry, None) or {"confidence": "measured", "source": source}
            new_id = new_object_id(name, used)
            used.add(new_id)
            out.append({
                "objectId": new_id, "name": name, "category": category,
                "permanence": entry.get("permanence") or env.PERMANENCE[category],
                "description": description, "against": entry.get("against"), "order": entry.get("order"),
                "position": None, "size": None, "yaw": None,
                "continuityEssential": entry.get("continuityEssential", category in env.ESSENTIAL),
                "confidence": taken["confidence"], "source": taken["source"], "evidenceGroup": None,
            })

    removed = set(base_objects) - seen
    blocked = sorted(removed & anchors)
    if blocked:
        raise _refuse("OBJECT_ANCHORS_ZONE", f"{', '.join(blocked)} anchor a zone and cannot be removed")
    for wall in WALLS:
        orders = sorted(o["order"] for o in out if o.get("against") == wall)
        if orders != list(range(1, len(orders) + 1)):
            raise _refuse("OBJECT_ORDER", f"the orders on wall {wall} must be 1 to {len(orders)}, not {orders}")
    result = _sorted(out)
    if not object_changes(list(base_objects.values()), result):
        raise _refuse("NO_CHANGE", "the edit changes no object")
    return result


def object_changes(before: list[dict[str, Any]], after: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What the edit changed, object by object: ``added``, ``removed``, ``moved`` (wall), ``reordered``,
    ``essential`` and ``permanence``, each with ``from`` and ``to``. Sorted by object id, then change."""
    old = {o["objectId"]: o for o in before if isinstance(o, dict) and o.get("objectId")}
    new = {o["objectId"]: o for o in after if isinstance(o, dict) and o.get("objectId")}
    out: list[dict[str, Any]] = []
    for oid in sorted(set(old) | set(new)):
        a, b = old.get(oid), new.get(oid)
        if a is None:
            out.append({"objectId": oid, "change": "added", "from": None, "to": {"against": b.get("against"), "order": b.get("order")}})
            continue
        if b is None:
            out.append({"objectId": oid, "change": "removed", "from": {"against": a.get("against"), "order": a.get("order")}, "to": None})
            continue
        if a.get("against") != b.get("against"):
            out.append({"objectId": oid, "change": "moved", "from": a.get("against"), "to": b.get("against")})
        elif a.get("order") != b.get("order"):
            out.append({"objectId": oid, "change": "reordered", "from": a.get("order"), "to": b.get("order")})
        if bool(a.get("continuityEssential")) != bool(b.get("continuityEssential")):
            out.append({"objectId": oid, "change": "essential", "from": bool(a.get("continuityEssential")),
                        "to": bool(b.get("continuityEssential"))})
        if a.get("permanence") != b.get("permanence"):
            out.append({"objectId": oid, "change": "permanence", "from": a.get("permanence"), "to": b.get("permanence")})
    return out


def compose_version(base: dict[str, Any], edited: Any, versions: Iterable[dict[str, Any]], *, kind: str,
                    reason: str, by: str, number: int, read_hint: ReadHint | None = None) -> dict[str, Any]:
    """The new layout version an object edit makes, before a decision numbers and stores it: the base copied, with
    its lifecycle fields dropped, the validated ``objects``, the owner's change ``kind`` and ``reason``, and the
    ``changes`` list. Nothing but ``objects``, ``kind``, ``reason`` and ``changes`` differs from the base.
    ``read_hint`` checks E2-4b ``fromRead`` hints (S-1)."""
    versions = list(versions)
    objects = validate_objects(base, edited, versions, source=f"{by} v{number}", read_hint=read_hint)
    composed = {k: copy.deepcopy(v) for k, v in base.items() if k not in _VERSION_LIFECYCLE}
    composed.update(objects=objects, kind=kind, reason=str(reason or "").strip(),
                    changes=object_changes(base.get("objects") or [], objects))
    return composed
