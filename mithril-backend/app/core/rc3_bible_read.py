"""RC4 E2-4b (owner decisions D-1 to D-12 and S-1 to S-5, 2026-11-18): reading an approved Bible view into
suggestions for its room's layout. Pure: no I/O, no clock, no settings; the caller gives every value.

- **What may be read (D-2, D-12).** An approved view that faces a compass wall and has an image. A view that faces
  no wall (a hallway plate) cannot be put on the room's walls and is refused.
- **The read (D-1, S-4).** The place-record prompt (``rc3_place_record``) and parser (``rc3_places.clean_record``),
  both unchanged, on the view's image, with the room's name and empty notes. It lists the fixed elements the picture
  shows on its far, left and right walls, with no positions and no order.
- **Walls (D-9).** Far is the wall the view faces; left and right are the walls beside it as its camera sees them
  (``rc3_bible_views.side_walls``). The record never says behind.
- **Suggestions (D-10, D-11).** Derived from a stored read against the room's current layout version when shown,
  never stored, so they never go stale. Per element, in record order, counting each object once:
  ``confirmed`` (an object of that name stands on that wall), ``new`` (no unmatched object of that name in the room:
  added at the end of the wall), ``conflict`` (the one unmatched object of that name, or the one whose description
  fits best, stands on another wall: moved only if the owner accepts, and never when a zone anchors it) and
  ``ambiguous`` (several equally good objects of that name elsewhere: the owner decides in the editor).
- **Applying (D-4, S-1).** A read never changes the layout. The owner takes suggestions into the wall-order editor
  and saves them through ``propose_objects`` / ``edit_draft_objects``; ``hint_confidence`` checks the ``fromRead``
  hint that makes an object taken as suggested ``confidence: read``.
- **No paid repeat (S-2).** ``cached_read`` finds an earlier read of the same image with the same prompt version and
  model, which is returned instead of a new paid call.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from app.core import rc3_bible_layout as layout
from app.core import rc3_bible_views as views
from app.core import rc3_environments as env
from app.core.rc3_bible_bindings import BindingError

CONFIRMED, NEW, CONFLICT, AMBIGUOUS = "confirmed", "new", "conflict", "ambiguous"
SUGGESTION_KINDS = (CONFIRMED, NEW, CONFLICT, AMBIGUOUS)
SIDES = ("far", "left", "right")  # what the place record can say (``rc3_places.SEEN``)
READ_ACTION = "read_view"

# The estimate shown before a read: the view (1,120 tokens at the default media resolution), the prompt and the
# payload, and a reply of up to 30 elements with their looks.
READ_ESTIMATE_INPUT_TOKENS = 1_120 + 800
READ_ESTIMATE_OUTPUT_TOKENS = 1_500


def require_readable(view: dict[str, Any] | None) -> None:
    """D-2, D-12: only an approved view that faces a wall and has an image is read."""
    if view is None:
        raise BindingError("NO_VIEW", "no such view in this room")
    if views.state_of(view) != views.APPROVED:
        raise BindingError("VIEW_NOT_APPROVED", f"the view is {views.state_of(view)}: only an approved view is read")
    if views.faces(view) is None:
        raise BindingError("VIEW_NO_WALL", "the view faces no known wall, so what it shows cannot be put on a wall")
    if not view.get("imageRef"):
        raise BindingError("VIEW_NO_IMAGE", "the view has no image")


def read_payload(room: dict[str, Any] | None) -> dict[str, str]:
    """S-4: the place-record prompt's payload: the room's name and empty notes (the Bible room has no description)."""
    name = (room or {}).get("name") or ""
    if isinstance(name, dict):
        name = name.get("en") or name.get("ko") or ""
    return {"name": str(name), "notes": ""}


def map_record(record: dict[str, Any] | None, wall: str) -> list[dict[str, Any]]:
    """D-9: each element of a cleaned place record with the compass wall it stands against. ``index`` is its place in
    the record (what a ``fromRead`` hint names)."""
    sides = views.side_walls(None, wall)
    compass = {"far": wall, "left": sides["left"]["wall"], "right": sides["right"]["wall"]}
    out = []
    for i, element in enumerate((record or {}).get("elements") or []):
        if not isinstance(element, dict) or element.get("wall") not in compass:
            continue
        name = str(element.get("element") or "").strip()
        if name:
            out.append({"index": i, "element": name, "identity": str(element.get("identity") or "").strip(),
                        "side": element["wall"], "against": compass[element["wall"]]})
    return out


def read_record(*, view: dict[str, Any], request_id: str, version_number: int | None, model: str,
                prompt_version: str, payload: dict[str, Any], record: dict[str, Any], by: str, at: str,
                cost_usd: float) -> dict[str, Any]:
    """One stored read of a view (``…/views/{viewId}/reads/{requestId}``). The view itself is never written."""
    wall = views.faces(view)
    return {"readId": request_id, "viewId": view["viewId"], "roomId": view.get("roomId"), "faces": wall,
            "imageRef": view.get("imageRef"), "layoutVersion": version_number, "model": model,
            "promptVersion": prompt_version, "payload": payload, "record": record,
            "mapped": map_record(record, wall) if wall else [], "by": by, "at": at, "costUsd": cost_usd}


def latest_read(reads: Iterable[dict[str, Any]] | None) -> dict[str, Any] | None:
    rows = [r for r in reads or [] if isinstance(r, dict)]
    return max(rows, key=lambda r: (str(r.get("at") or ""), str(r.get("readId") or ""))) if rows else None


def cached_read(reads: Iterable[dict[str, Any]] | None, view: dict[str, Any], model: str,
                prompt_version: str) -> dict[str, Any] | None:
    """S-2: the newest earlier read of this view's image with the same prompt version and model, if any."""
    return latest_read(r for r in reads or [] if isinstance(r, dict) and r.get("imageRef") == view.get("imageRef")
                       and r.get("model") == model and r.get("promptVersion") == prompt_version)


# --- suggestions (D-10, D-11) ----------------------------------------------------------------------------------------


def _key(name: Any) -> str:
    return " ".join(str(name or "").split()).casefold()


def _words(text: Any) -> set[str]:
    return set(re.findall(r"[0-9a-z가-힣]+", str(text or "").casefold()))


def _best(candidates: list[dict[str, Any]], identity: str) -> list[dict[str, Any]]:
    """The candidates whose description shares the most words with the read's ``identity`` (all of them on a tie)."""
    words = _words(identity)
    scored = [(len(words & _words(o.get("description"))), o) for o in candidates]
    top = max(score for score, _ in scored)
    return [o for score, o in scored if score == top]


def suggestions(read: dict[str, Any] | None, version: dict[str, Any] | None) -> list[dict[str, Any]]:
    """What a stored read suggests for the room's layout ``version`` (D-10, D-11), one entry per mapped element.

    Elements on the wall their object already stands on are matched first, so an element seen elsewhere never takes
    an object a later element confirms. Each object is matched once (two air conditioners, two objects)."""
    objects = [o for o in (version or {}).get("objects") or [] if isinstance(o, dict) and o.get("objectId")]
    by_name: dict[str, list[dict[str, Any]]] = {}
    for o in objects:
        by_name.setdefault(_key(o.get("name")), []).append(o)
    anchors = layout.anchored_ids(version)
    ends = {wall: sum(1 for o in objects if o.get("against") == wall) for wall in views.WALLS}
    used: set[str] = set()
    out: dict[int, dict[str, Any]] = {}
    mapped = [m for m in (read or {}).get("mapped") or [] if isinstance(m, dict)]

    def base(m: dict[str, Any], kind: str) -> dict[str, Any]:
        return {"index": m["index"], "element": m["element"], "identity": m.get("identity") or "", "side": m["side"],
                "against": m["against"], "kind": kind}

    later = []
    for m in mapped:  # first: an object of that name on that very wall
        same = [o for o in by_name.get(_key(m["element"]), [])
                if o["objectId"] not in used and o.get("against") == m["against"]]
        if same:
            pick = _best(same, m.get("identity") or "")[0]
            used.add(pick["objectId"])
            out[m["index"]] = {**base(m, CONFIRMED), "objectId": pick["objectId"]}
        else:
            later.append(m)
    for m in later:  # then: elsewhere, or new
        free = [o for o in by_name.get(_key(m["element"]), []) if o["objectId"] not in used]
        if not free:
            ends[m["against"]] += 1
            category = env.classify(f"{m['element']} {m.get('identity') or ''}")
            out[m["index"]] = {**base(m, NEW), "order": ends[m["against"]], "category": category,
                               "description": (m.get("identity") or "")[:layout.DESCRIPTION_MAX]}
            continue
        best = _best(free, m.get("identity") or "")
        if len(best) > 1:
            out[m["index"]] = {**base(m, AMBIGUOUS), "candidates": sorted(o["objectId"] for o in best)}
            continue
        pick = best[0]
        used.add(pick["objectId"])
        anchored = pick["objectId"] in anchors
        entry = {**base(m, CONFLICT), "objectId": pick["objectId"], "from": pick.get("against"), "anchored": anchored}
        if not anchored:
            ends[m["against"]] += 1
            entry["order"] = ends[m["against"]]
        out[m["index"]] = entry
    return [out[m["index"]] for m in mapped]


# --- the fromRead hint (S-1) -----------------------------------------------------------------------------------------


def hint_confidence(hint: Any, entry: dict[str, Any], current: dict[str, Any] | None, *,
                    reads: dict[str, dict[str, Any]], base: dict[str, Any], room_id: str) -> dict[str, str] | None:
    """S-1: ``{confidence: read, source}`` when the saved ``entry`` takes the suggestion its ``fromRead`` hint names as
    it is; ``None`` when the owner changed it further (it is then ``measured``, as any owner edit). A hint that names
    no suggestion of a read of this room, or a suggestion the entry does not take (another object, name or wall, or
    one that suggests nothing), is refused (``READ_HINT``). The suggestions are those of the read against ``base``,
    the layout the edit starts from. ``current`` is the existing object the entry edits, ``None`` for a new one."""
    if not isinstance(hint, dict):
        raise BindingError("READ_HINT", "fromRead must name a read and one of its elements")
    read = reads.get(str(hint.get("readId") or ""))
    if read is None or read.get("viewId") != hint.get("viewId") or read.get("roomId") != room_id:
        raise BindingError("READ_HINT", "fromRead names no read of this room's views")
    index = hint.get("index")
    found = next((s for s in suggestions(read, base) if s["index"] == index), None) \
        if isinstance(index, int) and not isinstance(index, bool) else None
    if found is None:
        raise BindingError("READ_HINT", f"read {read['readId']} has no element {index!r}")
    source = f"read:{read['viewId']}/{read['readId']}"
    if current is None:  # a new object
        if found["kind"] != NEW or _key(entry.get("name")) != _key(found["element"]) \
                or entry.get("against") != found["against"]:
            raise BindingError("READ_HINT", f"element {index} of read {read['readId']} does not suggest this new object")
        as_suggested = (entry.get("category") == found["category"] and not entry.get(layout.MOVED)
                        and entry.get("permanence") in (None, env.PERMANENCE.get(found["category"]))
                        and entry.get("continuityEssential") in (None, found["category"] in env.ESSENTIAL))
        return {"confidence": "read", "source": source} if as_suggested else None
    if found["kind"] != CONFLICT or found.get("anchored") or found.get("objectId") != current.get("objectId") \
            or entry.get("against") != found["against"]:
        raise BindingError("READ_HINT", f"element {index} of read {read['readId']} does not suggest moving "
                                        f"{current.get('objectId')} there")
    as_suggested = (not entry.get(layout.MOVED)
                    and entry.get("permanence", current.get("permanence")) == current.get("permanence")
                    and bool(entry.get("continuityEssential", current.get("continuityEssential")))
                    == bool(current.get("continuityEssential")))
    return {"confidence": "read", "source": source} if as_suggested else None


def read_estimate(text_pricing: tuple[float, float] | None) -> float | None:
    """One read's estimate in USD from the model's price row (``credits.TOKEN_PRICING``), or ``None`` unpriced."""
    if not text_pricing:
        return None
    input_price, output_price = text_pricing
    return round((READ_ESTIMATE_INPUT_TOKENS * input_price + READ_ESTIMATE_OUTPUT_TOKENS * output_price) / 1_000_000, 6)
