"""Which of the pictures sent with a keyframe's request shows whom or what, said where the request speaks of them.

The Images API takes one text and an ordered list of pictures, and OpenAI's guide for it asks to name each picture by its number and
its purpose. The number stood only in the list at the request's end, so "Haskett" had to be matched with "Mr. Haskett" there, and "whatever
the room's picture shows" with one of two rooms.

Every number is only ever put in, between brackets, and never replaces a word: ``uncited`` gives back the request word for word. What reads
a stored request again (the clip repeats its PLACE, with pictures of its own) reads it through ``uncited``.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_world_model as wm

_CITED = re.compile(r" \(input images? \d+(?:(?:, \d+)* and \d+)?\)")


def _said(numbers: list[int]) -> str:
    """`` (input image 2)``, `` (input images 1, 2 and 4)``; nothing for no picture."""
    n = [str(x) for x in sorted(set(numbers))]
    return f" (input image{'s' if len(n) > 1 else ''} {' and '.join(x for x in (', '.join(n[:-1]), n[-1]) if x)})" if n else ""


def uncited(text: str) -> str:
    """The request without the numbers of its pictures."""
    return _CITED.sub("", text)


def _ends_with(asset: str, ids: Any) -> str | None:
    """Which of ``ids`` an asset ID ends with: "FLAT:in" of "WORLD:BG:HOME:FLAT:in" (a drawn room picture's own ID has a colon in it)."""
    return max((x for x in ids if asset.endswith(f":{x}")), key=len, default=None)


def numbers(references: list[dict[str, Any]], record: dict[str, Any], links: dict[str, str] | None = None, first: int = 1) -> dict[str, Any]:
    """``{"assets": {asset id: [n]}, "rooms": {room id: [n]}, "things": {thing id: [n]}, "guide": [n]}`` of the pictures in the order they
    are sent; ``first``: the number of the first of them (a style picture goes before). ``links``: ``{prop id: item asset id}``."""
    out: dict[str, Any] = {"assets": {}, "rooms": {}, "things": {}, "guide": [], "links": dict(links or {})}
    rooms = [str(r["roomId"]) for r in record.get("rooms") or [] if r.get("roomId")]
    fixed = [str(x) for x in [*(o.get("objectId") for o in record.get("objects") or []), *(o.get("openingId") for o in record.get("openings") or [])] if x]
    pictures = record.get("pictures") or []
    shown_in = {str(p["pictureId"]): str(p.get("room")) for p in pictures if p.get("pictureId")}
    place = str(record.get("placeKey") or "")
    for n, r in enumerate(references, first):
        asset = str(r.get("assetId") or "")
        if r.get("world") == "guide":
            out["guide"].append(n)
        elif r.get("world") == "crop":
            if thing := _ends_with(asset, fixed):
                out["things"].setdefault(thing, []).append(n)
        elif r.get("role") == "background":
            of = {str(p.get("room")) for p in pictures if p.get("assetId") and str(p["assetId"]) == asset}
            if not of:
                of = {shown_in.get(_ends_with(asset, shown_in) or "") or _ends_with(asset, rooms)
                      or (rooms[0] if len(rooms) == 1 and place and asset in (place, f"BG:{place}") else "")}
            if len(of) == 1 and (room := of.pop()):
                out["rooms"].setdefault(room, []).append(n)
        elif asset:
            out["assets"].setdefault(asset, []).append(n)
    return out


def _told_apart(names: list[tuple[str, str]]) -> set[tuple[str, str]]:
    """The ``(id, name)`` whose name can only mean one: not what two are called, nor "hat" beside a "long coat, hat"."""
    whose: dict[str, set[str]] = {}
    for key, name in names:
        whose.setdefault(name.casefold(), set()).add(key)
    part = {a for a in whose for b in whose if a and a != b and re.search(r"[,.:]", b) and re.search(rf"(?<!\w){re.escape(a)}(?!\w)", b)}
    return {(key, name) for key, name in names if name and len(whose[name.casefold()]) == 1 and name.casefold() not in part}


def cite(text: str, found: dict[str, Any], *, spec: dict[str, Any], record: dict[str, Any], plan: dict[str, Any]) -> str:
    """``text`` (``rc3_frame_prompt.compile_frame``'s) with the number of its picture beside each person, thing and room and the layout guide.
    Only in the lines the program writes itself: the approved words, in their quotation marks, are left as they are. What two people, things
    or rooms are both called is given no number."""
    from app.core.rc3_frame_prompt import FIXED_PLACE  # noqa: PLC0415 - it reads this module

    parts = re.split(r"(“.*”|“[^”]*”)", text)  # to the last mark of its line: somebody may be quoted within the words

    def put(pattern: str, numbers_of: list[int]) -> None:
        """The numbers after the words ``pattern`` finds."""
        if said := _said(numbers_of):
            parts[::2] = [re.sub(pattern, lambda m: m[0] + said, part, flags=re.M) for part in parts[::2]]

    people = [(str(c.get("entityId")), str(c.get("name") or "")) for c in spec.get("visibleCast") or []]
    props = [(str(p.get("entityId")), str(p.get("description") or "").strip().rstrip(".")) for p in spec.get("props") or []]
    things = [*((str(o.get("objectId")), str(o.get("label") or "")) for o in record.get("objects") or []),
              *((str(o.get("openingId")), str(o.get("label") or "")) for o in record.get("openings") or [])]
    apart = _told_apart([*people, *props, *things])  # somebody, an item and a thing of the place may be called the same
    for who, name in people:
        if (who, name) in apart:
            put(rf"^- {re.escape(name)}(?=, (?:on the|in the centre|close to|far back)|\. )", found["assets"].get(f"CHAR:{who}", []))
    own: dict[str, list[int]] = {}
    for key, name in props:
        if (key, name) in apart and (n := found["assets"].get(found["links"].get(key) or f"ITEM:{key}")):
            put(rf"^- .*?(?: In hand: | Also on [^:\n]*: )(?:[^.\n]*?, )?{re.escape(name)}(?=, |\.(?: |$))", n)
            own[name] = n
    for key, name in things:
        if (key, name) in apart and (n := found["things"].get(key)):
            put(rf"^- {re.escape(name)}(?=, |: )", n)
            own[name] = n
    for name, n in own.items():  # what has become of it: "whatever its picture or the room's shows"
        line = rf"^(?:- |The |An? )?{re.escape(name)}(?: \(input[^)]*\))?, .*$"
        parts[::2] = [re.sub(line, lambda m, said=_said(n): m[0].replace("whatever its picture", f"whatever its picture{said}"), part, flags=re.M | re.I)
                      for part in parts[::2]]

    here = str(wm.in_doorway(record, plan) or plan["camera"]["room"])
    put(rf"^PLACE: [^\n]*?(?=\. {re.escape(FIXED_PLACE)})", found["rooms"].get(here, []))
    for room, label in _told_apart([(str(r.get("roomId")), str(r.get("label") or "")) for r in record.get("rooms") or []]):
        if room != here:
            put(rf"^- Through the [^\n]*?, and only there, (?:a narrow strip|part) of {re.escape(wm._the(label))}(?= shows)", found["rooms"].get(room, []))
    put(r"\bthe room's(?: picture)?(?= but out of sight| shows)", [x for n in found["rooms"].values() for x in n])
    put(r"\band the layout guide(?=\.)", found["guide"])
    return "".join(parts)
