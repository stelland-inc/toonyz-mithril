"""Step 3 M4 (S3-302, B-03): what the room page shows of one room record, and the operations its buttons send. Pure.

The page replaces the three room panels with one reading of a room record (``rc3_bible_room_records``): the room wall by
wall, its constraints and count questions, and the schematic plan. Everything here is read from the record; nothing is
guessed and nothing is decided here:

- the version shown is the pending one when there is one, else the approved one. Every value carries its origin, so a
  suggestion is always shown as one;
- **accepting a wall** is one change with an ``accept`` for every suggested value on that wall (the wall's own label and
  finish, and each object placed on it), except the objects an open count question asks about: those are decided by the
  question, never in bulk (so a second air conditioner cannot slip in with a wall);
- **answering a count question** is ``answer_count`` and a ``reject`` for every object the owner does not keep; the
  count constraint the answer makes still has to hold before the version can be approved;
- **the plan** is drawn by the page from ``walls``: each wall with what stands against it, in its slot (left, centre,
  right or a span of them) when one is known, and in order otherwise. No coordinate is made up (S3-310).

The page never writes: its buttons send these operations to the room-record route, which checks who asks.
"""

from __future__ import annotations

from typing import Any

from app.core import rc3_bible_room_records as rooms
from app.core import rc3_step3_facts as facts

PAGE_SCHEMA = "rc4.room_page.v1"
RoomError = rooms.RoomError


def _view(fact: dict[str, Any], coded: bool) -> dict[str, Any]:
    """A value as the page shows it: what it says, what is used, and its origin (the record's own K-4 reading)."""
    return rooms._shown(fact, coded)


def _fields(obj: dict[str, Any]) -> tuple[str, ...]:
    return rooms.OBJECT_FACTS + (rooms.STRUCTURAL_FIELDS if obj["category"] == "structural" else ())


def _asked(content: dict[str, Any]) -> set[str]:
    """The objects an open count question asks about."""
    return {o for q in content["questions"] if q["state"] == "open" for o in q["objects"]}


def _object_view(obj: dict[str, Any], asked: set[str]) -> dict[str, Any]:
    out = {"objectId": obj["objectId"], "kindKey": obj["kindKey"], "category": obj["category"],
           "inQuestion": obj["objectId"] in asked,
           "decided": all(obj[f]["origin"] != facts.SUGGESTED for f in _fields(obj))}
    for field in _fields(obj):
        out[field] = _view(obj[field], field not in rooms.WORD_FIELDS)
    return out


def _wall_of(obj: dict[str, Any]) -> str | None:
    """The wall an object is shown against: the one it is placed on, decided or suggested; None when unplaced. A wall's
    code is always one of ``WALLS`` (the record's shape check refuses any other)."""
    return rooms.code_of(obj["wall"])


def _order_key(view: dict[str, Any]) -> tuple[bool, int, str]:
    order = view["order"]["stated"]
    return order is None, int(order) if order is not None else 0, view["objectId"]


def wall_accept_ops(content: dict[str, Any], wall: str) -> list[dict[str, Any]]:
    """The ``accept`` operations that decide every suggested value on ``wall``, the objects of an open count question
    left out. [] when nothing on the wall is suggested."""
    if wall not in rooms.WALLS:
        raise RoomError("WALL", f"{wall!r} is not a wall")
    asked = _asked(content)
    holder = content["walls"][rooms.WALLS.index(wall)]
    ops = [{"op": "accept", "wall": wall, "field": f} for f in rooms.WALL_FACTS if holder[f]["origin"] == facts.SUGGESTED]
    for obj in content["objects"]:
        if _wall_of(obj) != wall or obj["objectId"] in asked:
            continue
        ops += [{"op": "accept", "object": obj["objectId"], "field": f} for f in _fields(obj)
                if obj[f]["origin"] == facts.SUGGESTED]
    return ops


def count_answer_ops(content: dict[str, Any], question_id: str, keep: Any) -> list[dict[str, Any]]:
    """The owner's answer to a count question: how many there are (the objects kept), and a ``reject`` of the name of
    every other object it asked about. The objects kept are not accepted here: each is then decided with its wall."""
    question = next((q for q in content["questions"] if q["questionId"] == question_id), None)
    if question is None or question["state"] != "open":
        raise RoomError("QUESTION", f"{question_id!r} is not an open question")
    if not isinstance(keep, list) or len(set(keep)) != len(keep) or not set(keep) <= set(question["objects"]):
        raise RoomError("KEEP", "the objects kept are some of the objects the question asks about, once each")
    ops: list[dict[str, Any]] = [{"op": "answer_count", "question": question_id, "count": len(keep)}]
    ops += [{"op": "reject", "object": o, "field": "name", "reason": "the owner's answer to how many there are"}
            for o in question["objects"] if o not in keep]
    return ops


def shown_content(history: dict[str, Any]) -> dict[str, Any] | None:
    """The content the page shows: the pending version's, else the approved one's; None when there is neither."""
    head = history["head"]
    number = head["pending"] if head["pending"] is not None else head["approved"]
    return None if number is None else rooms._version_of(history, number)["content"]


def page(history: Any, *, root: str) -> dict[str, Any]:
    """The room page's reading of one record. ``state``: ``none`` (no record), ``broken`` (a history whose seal fails;
    nothing is shown from it), ``gate_closed`` (a series root, Q13-b) or ``ready``."""
    base = {"schema": PAGE_SCHEMA}
    if not isinstance(root, str) or not root.startswith("projects/"):
        return {**base, "state": "gate_closed"}
    if history is None:
        return {**base, "state": "none"}
    if rooms.history_errors(history):
        return {**base, "state": "broken"}
    head = history["head"]
    out = {**base, "state": "ready", "roomKey": head["roomKey"], "approved": head["approved"],
           "pending": head["pending"], "decisions": head["decisions"]}
    content = shown_content(history)
    if content is None:  # every version discarded: nothing to show until a change opens the next one
        return {**out, "shown": None}
    asked = _asked(content)
    views = [(_wall_of(o), _object_view(o, asked)) for o in content["objects"]]
    walls = []
    for i, wall in enumerate(rooms.WALLS):
        holder = content["walls"][i]
        walls.append({"wallId": wall, "label": _view(holder["label"], False), "finish": _view(holder["finish"], False),
                      "objects": sorted((v for w, v in views if w == wall), key=_order_key),
                      "accept": wall_accept_ops(content, wall)})
    listed = rooms.counts(content)
    constraints = [{"constraintId": c["constraintId"], "type": c["type"], "stated": _view(c["stated"], False),
                    **({"kindKey": c["kindKey"], "equals": c["equals"], "listed": listed.get(c["kindKey"], 0)}
                       if c["type"] == rooms.COUNT else {"a": c["a"], "is": c["is"], "b": c["b"]})}
                   for c in content["constraints"]]
    questions = [{"questionId": q["questionId"], "kindKey": q["kindKey"], "objects": list(q["objects"]),
                  "note": q["note"]} for q in content["questions"] if q["state"] == "open"]
    pending = head["pending"] is not None
    blocking = rooms.approval_errors(content)  # [] for an approved version: the seal re-runs the gate on it (L-1)
    return {**out, "shown": head["pending"] if pending else head["approved"],
            "name": _view(content["name"], False), "roomType": content["roomType"], "setting": content["setting"],
            "walls": walls, "unplaced": [v for w, v in views if w is None],
            "constraints": constraints, "questions": questions, "counts": listed,
            "blocking": blocking, "approvable": pending and not blocking,
            **({"pack": pack_view(content["pack"])} if content.get("schema") == rooms.SCHEMA_V2 else {})}


def pack_view(pack: dict[str, Any]) -> dict[str, Any]:
    """Slice 2 (D8): the place pack as the page shows it: every entry with its origin (``design`` or ``suggested``) and
    when it was written, never who (a writer is an account ID), and what each section still needs."""
    def entry(e: Any) -> Any:
        return {k: v for k, v in e.items() if k != "by"} if isinstance(e, dict) else None

    from app.core import rc4_place_pack as place_pack

    kinds = ("openings", "objects", "zones", "bindings", "views", "items", "designs")
    read = place_pack.read(pack)
    return {"frameId": pack.get("frameId"), "room": entry(pack.get("room")),
            **{kind: [entry(e) for e in pack.get(kind) or []] for kind in kinds},
            "suggested": sum(1 for kind in kinds
                             for e in pack.get(kind) or [] if isinstance(e, dict) and e.get("origin") == "suggested")
            + (1 if isinstance(pack.get("room"), dict) and pack["room"].get("origin") == "suggested" else 0),
            # World builder (W7): pictures stamped against an earlier layout than the one decided now
            # re-review N1: read whole (a pending version's suggestions too), the reading a confirmation stamps with
            "staleViews": place_pack.stale_views(place_pack.whole(pack)) if read else []}
