"""RC4 E2-6 (design §4.7, §4.10; owner decisions V-1 to V-10 and V-12, 2026-11-18): the Bible room's registered
views. Pure: no I/O, no clock, no settings; the caller gives every value.

- **Coverage (V-3, V-4).** Per compass wall, derived from the room's views and their approval, never stored and never
  written onto a layout version (an approved version is immutable): ``approved`` when an approved view faces the
  wall, ``drafted`` when only a draft view does, ``uncovered`` when none does. A rejected view covers nothing.
- **Proposals (V-7).** One per uncovered wall: the conventional pose, the objects the layout puts against that wall
  in their order, and the wall's finish. There is no camera solver before E3, so nothing else is predicted. A wall
  with no object and no finish needs the owner's note before it can be drawn.
- **Drawing.** The prompt names the wall, its objects in order, the owner's note and what the layout puts on the
  two side walls, which may show at the picture's edges (left and right as the camera sees them). The reference is
  the room's selected master view. 16:9 at the model's default 1K size (V-12). A drawing is a new draft view with its own id; it
  never replaces a view, and a wall that a live view already faces is not drawn again (reject that view first).
- **The view check (V-5).** One vision read of a view against the layout: how many of each object the wall should
  show it shows, and any large object the room's layout does not have. Its findings are per view:
  ``ENV_VIEW_CONFLICT`` (an expected object shown fewer times than the layout has it), ``ENV_OBJECT_DUPLICATED``
  (more times) and ``ENV_VIEW_EXTRA`` (a large object the layout lacks; one the model names that stands against
  another wall is dropped, as it may show at the picture's edge). Check results are kept in their own
  documents, never on the view, so a migration re-run of a draft view cannot erase them.
- **View decisions (V-10).** The owner approves a checked draft view (findings need an override reason) or rejects a
  draft. An approved or rejected view is never changed again. A frozen room (E2-D1) refuses ``approve_view``;
  drawing, checking and rejecting stay allowed there, because they leave only pending data.
- **Room checks (V-5, V-6).** ``ENV_VIEW_CONFLICT`` becomes computable from the approved views' checks, and
  ``ENV_OBJECT_UNSEEN`` from the walls the approved views cover. Without an approved view both keep E2-1's
  ``not_computable`` reasons, word for word.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from typing import Any

from app.core import rc3_environments as env
from app.core.rc3_bible_bindings import BindingError, require_owner

WALLS = env.COMPASS  # N, E, S, W
APPROVED, DRAFTED, UNCOVERED = "approved", "drafted", "uncovered"
DRAFT, REJECTED = "draft", "rejected"
VIEW_SCHEMA = "rc4.view.v1"  # the E0b view schema (``rc3_bible_drafts.VIEW_SCHEMA``)
VIEW_KIND = "coverage"  # a view E2-6 drew for an uncovered wall
ASPECT_RATIO = "16:9"  # V-12: like today's views, at the model's default 1K size
IMAGE_SIZE = "1K"

VIEW_ACTIONS = ("draw_view", "check_view", "approve_view", "reject_view", "read_view")  # read_view: RC4 E2-4b
# V-10 / E2-D1: approving a view is not pending data, so a frozen room refuses it; the rest only adds pending data
# (an E2-4b read stores a read record and changes no layout).
VIEW_FROZEN_ACTIONS = ("approve_view",)

CONFLICT, DUPLICATED, EXTRA = "ENV_VIEW_CONFLICT", "ENV_OBJECT_DUPLICATED", "ENV_VIEW_EXTRA"
FINDING_CODES = (CONFLICT, DUPLICATED, EXTRA)
EXTRA_KINDS = ("door", "window", "furniture", "fixture")

NOTE_MAX = 600
REASON_MAX = 2000

# The estimate shown before a paid call (the cap is what the provider bills; these only size the estimate).
# A drawing: one reference image in, the prompt, one image out, and some thinking (gemini-3-pro-image always thinks).
DRAW_ESTIMATE_INPUT_TOKENS = 1_120 + 800
DRAW_ESTIMATE_THINKING_TOKENS = 1_500
# A check: the view (1,120 tokens at the default media resolution), the prompt and layout text, and the reply.
CHECK_ESTIMATE_INPUT_TOKENS = 1_120 + 2_000
CHECK_ESTIMATE_OUTPUT_TOKENS = 1_000


# --- views, walls and coverage ----------------------------------------------------------------------------------


def state_of(view: dict[str, Any] | None) -> str:
    return str(((view or {}).get("approval") or {}).get("state") or DRAFT)


def faces(view: dict[str, Any] | None) -> str | None:
    wall = (view or {}).get("faces")
    return wall if wall in WALLS else None


def _live(view: dict[str, Any]) -> bool:
    return state_of(view) != REJECTED


def coverage(views: Iterable[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    """``{wall: {state, viewIds}}`` for N, E, S, W (V-3, V-4): derived, never stored. ``viewIds`` are the live views
    that face the wall (approved ones when the wall is approved)."""
    views = [v for v in views or [] if isinstance(v, dict)]
    out: dict[str, dict[str, Any]] = {}
    for wall in WALLS:
        facing = sorted((v for v in views if faces(v) == wall and _live(v)), key=lambda v: str(v.get("viewId")))
        approved = [v["viewId"] for v in facing if state_of(v) == APPROVED]
        if approved:
            out[wall] = {"state": APPROVED, "viewIds": approved}
        elif facing:
            out[wall] = {"state": DRAFTED, "viewIds": [v["viewId"] for v in facing]}
        else:
            out[wall] = {"state": UNCOVERED, "viewIds": []}
    return out


def pose(wall: str) -> dict[str, Any]:
    """The conventional pose that sees ``wall``: standing at the opposite wall, looking at it."""
    stands, yaw = env.FACING_POSE[wall]
    return {"standsAt": stands, "yaw": yaw, "hfov": env.DEFAULT_HFOV, "confidence": "convention"}


def wall_objects(version: dict[str, Any] | None, wall: str) -> list[dict[str, Any]]:
    """The objects the layout puts against ``wall``, in their order along it."""
    objects = [o for o in (version or {}).get("objects") or [] if isinstance(o, dict) and o.get("against") == wall]
    objects.sort(key=lambda o: (o.get("order") or 0, str(o.get("objectId"))))
    return [{"objectId": o.get("objectId"), "name": str(o.get("name") or o.get("objectId") or "").strip(),
             "category": o.get("category"), "order": o.get("order"),
             "continuityEssential": bool(o.get("continuityEssential"))} for o in objects]


def side_walls(version: dict[str, Any] | None, wall: str) -> dict[str, dict[str, Any]]:
    """The two walls beside ``wall`` as its camera sees them, with the names of the objects the layout puts against
    each. The camera stands at the opposite wall looking at ``wall``; compass bearings run clockwise, so facing N the
    W wall is on the left and the E wall on the right (``env.WALL_TO_COMPASS``), and facing S it is the other way."""
    i = WALLS.index(wall)
    return {side: {"wall": w, "objects": [o["name"] for o in wall_objects(version, w) if o["name"]]}
            for side, w in (("left", WALLS[(i - 1) % len(WALLS)]), ("right", WALLS[(i + 1) % len(WALLS)]))}


def wall_finish(version: dict[str, Any] | None, wall: str) -> str | None:
    for w in (version or {}).get("walls") or []:
        if isinstance(w, dict) and w.get("wallId") == wall:
            finish = str(w.get("finish") or "").strip()
            return finish or None
    return None


def proposals(version: dict[str, Any] | None, views: Iterable[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """One proposal per uncovered wall (V-3, V-7), in compass order. ``needsNote``: the layout says nothing about the
    wall (no object, no finish), so the owner must describe it before it can be drawn."""
    cover = coverage(views)
    out = []
    for wall in WALLS:
        if cover[wall]["state"] != UNCOVERED:
            continue
        objects = wall_objects(version, wall)
        finish = wall_finish(version, wall)
        out.append({"wall": wall, "pose": pose(wall), "expectedObjects": objects, "finish": finish,
                    "needsNote": not objects and not finish})
    return out


def master_view(room: dict[str, Any] | None, views: Iterable[dict[str, Any]] | None) -> dict[str, Any] | None:
    """The reference a drawing uses: the owner's selected master view, when it still exists and has an image."""
    view_id = ((room or {}).get("masterSelection") or {}).get("viewId")
    if not view_id or ((room or {}).get("masterSelection") or {}).get("state") != "selected":
        return None
    return next((v for v in views or [] if isinstance(v, dict) and v.get("viewId") == view_id
                 and v.get("imageRef") and _live(v)), None)


# --- the drawing ---------------------------------------------------------------------------------------------------


def clean_note(note: Any) -> str:
    text = " ".join(str(note or "").split())
    if len(text) > NOTE_MAX:
        raise BindingError("NOTE_TOO_LONG", f"the note is longer than {NOTE_MAX} characters")
    return text


def draw_prompt(room: dict[str, Any] | None, wall: str, objects: list[dict[str, Any]], finish: str | None,
                note: str, *, sides: dict[str, dict[str, Any]]) -> str:
    """The text of one drawing: the wall, its objects in order, its finish, the owner's note (V-7) and what the
    layout puts on the two side walls (``side_walls``), which may show at the picture's edges. The reference image
    (the master view) carries the room's look and style."""
    name = (room or {}).get("name") or {}
    place = str(name.get("en") or name.get("ko") or "the room") if isinstance(name, dict) else str(name or "the room")
    stands = env.FACING_POSE[wall][0]
    lines = [
        f"The same room as the reference image ({place}), seen from another direction: show its {wall} wall, "
        f"with the camera standing by the {stands} wall at eye level and looking straight at the {wall} wall.",
        "Keep the room's architecture, materials, colours, light and art style exactly as in the reference image.",
    ]
    if objects:
        listed = "; ".join(f"{i}. {o['name']}" for i, o in enumerate(objects, 1))
        lines.append(f"Against this wall, in this order along it: {listed}. Show each of them once.")
    else:
        lines.append("Nothing in the room's layout stands against this wall.")
    if finish:
        lines.append(f"The wall's finish: {finish}.")
    if note:
        lines.append(f"The owner's description of this wall: {note}.")
    beside = "; ".join(f"on the {side}, the {sides[side]['wall']} wall, with "
                       f"{', '.join(sides[side]['objects']) or 'nothing'} against it" for side in ("left", "right"))
    lines.append(f"Where the side walls show at the picture's edges, they hold only what the layout puts there: "
                 f"{beside}.")
    lines.append("Do not add any other door, window, piece of furniture or fixture. Background only: no people, no "
                 "characters, no animals, no text or lettering.")
    return " ".join(lines)


def require_drawable(room: dict[str, Any] | None, version: dict[str, Any] | None,
                     views: Iterable[dict[str, Any]] | None, wall: str, note: str) -> dict[str, Any]:
    """The proposal ``wall`` is drawn from, refused when the wall is not uncovered, the room has no master view, or
    the wall needs a note it does not have. Returns ``{proposal, master}``."""
    if wall not in WALLS:
        raise BindingError("WALL", f"wall must be one of {', '.join(WALLS)}, not {wall!r}")
    views = [v for v in views or [] if isinstance(v, dict)]
    state = coverage(views)[wall]["state"]
    if state != UNCOVERED:
        raise BindingError("WALL_COVERED", f"the {wall} wall is {state}: reject its view before drawing another")
    master = master_view(room, views)
    if master is None:
        raise BindingError("NO_MASTER_VIEW", "the room has no selected master view to draw from")
    proposal = next(p for p in proposals(version, views) if p["wall"] == wall)
    if proposal["needsNote"] and not note:
        raise BindingError("WALL_NEEDS_NOTE", f"the layout says nothing about the {wall} wall: describe it first")
    return {"proposal": proposal, "master": master}


def view_id(room_id: str, request_id: str) -> str:
    """A drawing's view id: new for every request, the same for a repeat of one request (idempotent)."""
    return "view_" + hashlib.sha1(f"{room_id}|e2-6|{request_id}".encode()).hexdigest()[:12]


def image_key(root: str, env_id: str, new_view_id: str) -> str:
    """Where a drawn view's image is stored: under the Bible root, never under a project's backgrounds."""
    return f"rc3-bible/{root}/environments/{env_id}/views/{new_view_id}.png"


def new_view(*, env_id: str, room_id: str, wall: str, view: str, image_ref: str, key: str, by: str, at: str,
             model: str, prompt: str, reference_view_id: str, note: str, cost_usd: float,
             request_id: str) -> dict[str, Any]:
    """The draft view a drawing registers (the E0b view schema, kind ``coverage``)."""
    return {
        "viewId": view, "schema": VIEW_SCHEMA, "envId": env_id, "roomId": room_id, "kind": VIEW_KIND,
        "imageRef": image_ref, "imageKey": key, "evidenceGroup": None, "faces": wall, "cameraPose": pose(wall),
        "checkStatus": "unchecked", "sources": [], "approval": {"state": DRAFT},
        "drawn": {"by": by, "at": at, "model": model, "prompt": prompt, "referenceViewId": reference_view_id,
                  "note": note or None, "aspectRatio": ASPECT_RATIO, "imageSize": IMAGE_SIZE,
                  "costUsd": cost_usd, "requestId": request_id},
    }


# --- the view check ------------------------------------------------------------------------------------------------


def expected_counts(version: dict[str, Any] | None, wall: str) -> list[dict[str, Any]]:
    """What the wall should show: each object name with how many the layout puts against the wall."""
    counts: dict[str, int] = {}
    for o in wall_objects(version, wall):
        if o["name"]:
            counts[o["name"]] = counts.get(o["name"], 0) + 1
    return [{"element": name, "count": n} for name, n in counts.items()]


def check_payload(version: dict[str, Any] | None, wall: str) -> dict[str, Any]:
    """The check's user payload: the wall, what it should show, and what stands against the other walls (which may
    appear at the picture's edges and is no extra object)."""
    elsewhere = sorted({o["name"] for w in WALLS if w != wall for o in wall_objects(version, w) if o["name"]})
    return {"wall": wall, "expected": expected_counts(version, wall), "otherWalls": elsewhere}


def check_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "counts": {"type": "array", "items": {
                "type": "object",
                "properties": {"element": {"type": "string"}, "count": {"type": "integer", "minimum": 0}},
                "required": ["element", "count"]}},
            "extra": {"type": "array", "items": {
                "type": "object",
                "properties": {"element": {"type": "string"}, "kind": {"type": "string", "enum": list(EXTRA_KINDS)}},
                "required": ["element", "kind"]}},
            "people": {"type": "integer", "minimum": 0},
        },
        "required": ["counts", "extra", "people"],
    }


def check_errors(reply: Any) -> list[str]:
    """What is wrong with a check reply (empty when it is usable)."""
    if not isinstance(reply, dict):
        return ["the reply is not an object"]
    errors = []
    for key in ("counts", "extra"):
        if not isinstance(reply.get(key), list):
            errors.append(f"{key} must be a list")
    people = reply.get("people")
    if not isinstance(people, int) or isinstance(people, bool) or people < 0:
        errors.append("people must be a whole number")
    for item in reply.get("counts") or [] if isinstance(reply.get("counts"), list) else []:
        count = item.get("count") if isinstance(item, dict) else None
        if not isinstance(item, dict) or not str(item.get("element") or "").strip() or not isinstance(count, int) \
                or isinstance(count, bool) or count < 0:
            errors.append(f"bad count {item!r}")
    for item in reply.get("extra") or [] if isinstance(reply.get("extra"), list) else []:
        if not isinstance(item, dict) or not str(item.get("element") or "").strip() or item.get("kind") not in EXTRA_KINDS:
            errors.append(f"bad extra {item!r}")
    return errors


def _object_key(name: Any) -> str:
    return " ".join(str(name or "").split()).casefold()


def check_findings(reply: dict[str, Any], expected: list[dict[str, Any]],
                   other_walls: Iterable[str] | None) -> list[dict[str, Any]]:
    """The view's findings against the layout (V-5). An expected object the reply does not count is shown 0 times.
    An extra the reply names that is one of the other walls' objects (``other_walls``, matched by name, ignoring case
    and spacing) is no finding: the check's own rule leaves those out, since they may show at the picture's edges."""
    elsewhere = {_object_key(name) for name in other_walls or ()}
    seen = {str(c.get("element") or "").strip(): int(c.get("count") or 0) for c in reply.get("counts") or []}
    findings = []
    for item in expected:
        shown = seen.get(item["element"], 0)
        if shown < item["count"]:
            findings.append({"code": CONFLICT, "element": item["element"], "expected": item["count"], "shown": shown})
        elif shown > item["count"]:
            findings.append({"code": DUPLICATED, "element": item["element"], "expected": item["count"], "shown": shown})
    for item in reply.get("extra") or []:
        if _object_key(item.get("element")) in elsewhere:
            continue
        findings.append({"code": EXTRA, "element": str(item.get("element") or "").strip(), "kind": item.get("kind")})
    return findings


def check_record(*, view: dict[str, Any], request_id: str, version_number: int | None, model: str,
                 payload: dict[str, Any], reply: dict[str, Any], by: str, at: str, cost_usd: float) -> dict[str, Any]:
    """One stored check of a view (``…/views/{viewId}/checks/{requestId}``)."""
    return {"checkId": request_id, "viewId": view["viewId"], "wall": faces(view), "layoutVersion": version_number,
            "model": model, "at": at, "by": by, "payload": payload, "reply": reply,
            "findings": check_findings(reply, payload["expected"], payload.get("otherWalls")),
            "people": int(reply.get("people") or 0), "costUsd": cost_usd}


def latest_check(checks: Iterable[dict[str, Any]] | None) -> dict[str, Any] | None:
    """The newest of a view's checks (by time, then id)."""
    rows = [c for c in checks or [] if isinstance(c, dict)]
    return max(rows, key=lambda c: (str(c.get("at") or ""), str(c.get("checkId") or ""))) if rows else None


def require_checkable(view: dict[str, Any] | None) -> None:
    """A check reads a live draft view that faces a wall and has an image; an approved view is never changed."""
    if view is None:
        raise BindingError("NO_VIEW", "no such view in this room")
    if state_of(view) != DRAFT:
        raise BindingError("VIEW_NOT_DRAFT", f"the view is {state_of(view)}: only a draft view is checked")
    if faces(view) is None:
        raise BindingError("VIEW_NO_WALL", "the view faces no known wall, so it cannot be checked against one")
    if not view.get("imageRef"):
        raise BindingError("VIEW_NO_IMAGE", "the view has no image")


# --- view decisions ------------------------------------------------------------------------------------------------


def frozen_refusal(action: str, ref: str, frozen: Iterable[str] | None) -> dict[str, str] | None:
    """V-10 / E2-D1: ``{code: ROOM_FROZEN, message}`` when ``action`` is frozen on ``ref``, else ``None``."""
    if action not in VIEW_ACTIONS:
        raise ValueError(f"unknown view action {action!r}")
    if action in VIEW_FROZEN_ACTIONS and ref in set(frozen or ()):
        return {"code": "ROOM_FROZEN", "message": f"{ref} is frozen: {action} is not pending data"}
    return None


def _reason(reason: Any) -> str:
    text = str(reason or "").strip()
    if not text:
        raise BindingError("REASON", "a view decision needs a reason")
    if len(text) > REASON_MAX:
        raise BindingError("REASON", f"the reason is longer than {REASON_MAX} characters")
    return text


def approve_view(view: dict[str, Any] | None, check: dict[str, Any] | None, *, by: str, owner_id: str | None,
                 at: str, reason: str, current_version: int | None, override_reason: str | None = None) -> dict[str, Any]:
    """The owner approves a draft view checked against the room's current layout version. Findings need an override
    reason, and an override needs findings."""
    require_owner(by, owner_id)
    reason = _reason(reason)
    if view is None:
        raise BindingError("NO_VIEW", "no such view in this room")
    if state_of(view) != DRAFT:
        raise BindingError("VIEW_NOT_DRAFT", f"the view is {state_of(view)}: an approved or rejected view never changes")
    if check is None:
        raise BindingError("VIEW_UNCHECKED", "check the view against the layout before approving it")
    if check.get("layoutVersion") != current_version:
        raise BindingError("VIEW_CHECK_STALE", f"the view was checked against layout version "
                                               f"{check.get('layoutVersion')}, not the current {current_version}: "
                                               "check it again")
    codes = sorted({f["code"] for f in check.get("findings") or []})
    override = str(override_reason or "").strip()
    if override_reason is not None and not override:
        raise BindingError("OVERRIDE_REASON", "an override needs a reason")
    if codes and not override:
        raise BindingError("VIEW_FINDINGS_OPEN", f"the check found {', '.join(codes)}: approve with an override reason")
    if override and not codes:
        raise BindingError("OVERRIDE_UNUSED", "the check found nothing: an override covers findings only")
    approval = {"state": APPROVED, "by": by, "at": at, "reason": reason, "checkId": check.get("checkId"),
                "override": {"reason": override, "codes": codes} if override else None}
    return {**view, "checkStatus": "checked", "approval": approval}


def reject_view(view: dict[str, Any] | None, *, by: str, owner_id: str | None, at: str, reason: str) -> dict[str, Any]:
    """The owner rejects a draft view: it stays, covers nothing, and its wall can be drawn again."""
    require_owner(by, owner_id)
    reason = _reason(reason)
    if view is None:
        raise BindingError("NO_VIEW", "no such view in this room")
    if state_of(view) != DRAFT:
        raise BindingError("VIEW_NOT_DRAFT", f"the view is {state_of(view)}: an approved or rejected view never changes")
    return {**view, "approval": {"state": REJECTED, "by": by, "at": at, "reason": reason}}


# --- room checks (V-5, V-6) ----------------------------------------------------------------------------------------


def approved_views(views: Iterable[dict[str, Any]] | None) -> list[dict[str, Any]]:
    return sorted((v for v in views or [] if isinstance(v, dict) and state_of(v) == APPROVED and faces(v)),
                  key=lambda v: str(v.get("viewId")))


def view_conflict(views: Iterable[dict[str, Any]] | None) -> dict[str, Any] | None:
    """ENV_VIEW_CONFLICT from the approved views' latest checks (each view carries it as ``latestCheck``), or ``None``
    when no view is approved (E2-1's reason then stands). ``{status, items, n}``: ``open`` when an approved view's
    check found an expected object missing, ``not_computable`` when an approved view has no check, else ``clear``."""
    approved = approved_views(views)
    if not approved:
        return None
    unchecked = [v["viewId"] for v in approved if not v.get("latestCheck")]
    conflicts = [{"viewId": v["viewId"], "wall": faces(v),
                  "findings": [f for f in v["latestCheck"].get("findings") or [] if f.get("code") == CONFLICT]}
                 for v in approved if v.get("latestCheck")]
    conflicts = [c for c in conflicts if c["findings"]]
    if conflicts:
        return {"status": "open", "items": conflicts, "n": len(conflicts), "unchecked": unchecked}
    if unchecked:
        return {"status": "not_computable", "items": [{"viewId": v} for v in unchecked], "n": len(unchecked),
                "unchecked": unchecked}
    return {"status": "clear", "items": [], "n": len(approved), "unchecked": []}


def object_unseen(version: dict[str, Any] | None, views: Iterable[dict[str, Any]] | None) -> dict[str, Any] | None:
    """ENV_OBJECT_UNSEEN once a view is approved (V-6), or ``None`` before (E2-1's reason then stands). An essential
    object is seen when an approved view faces its wall. ``open`` when one is unseen; ``not_computable`` when every
    walled object is seen but some essential object stands against no wall; else ``clear``."""
    approved = approved_views(views)
    if not approved:
        return None
    covered = {faces(v) for v in approved}
    essential = sorted((o for o in (version or {}).get("objects") or []
                        if isinstance(o, dict) and o.get("continuityEssential")), key=lambda o: str(o.get("objectId")))
    items = [{"objectId": o.get("objectId"), "wall": o.get("against") if o.get("against") in WALLS else None,
              "seen": o.get("against") in covered} for o in essential]
    unseen = [i for i in items if i["wall"] and not i["seen"]]
    unknown = [i for i in items if not i["wall"]]
    if unseen:
        return {"status": "open", "items": items, "n": len(unseen)}
    if unknown:
        return {"status": "not_computable", "items": items, "n": len(unknown)}
    return {"status": "clear", "items": items, "n": len(items)}


# --- estimates (shown before a paid call) -----------------------------------------------------------------------


def draw_estimate(image_pricing: tuple[float, float, float] | None, thinking_price: float | None) -> float | None:
    """One drawing's estimate in USD from the model's price row (``credits.IMAGE_MODEL_PRICING``), or ``None`` when
    the model has no price (and is then never called)."""
    if not image_pricing:
        return None
    input_price, _output_price, per_image = image_pricing
    return round(per_image + (DRAW_ESTIMATE_INPUT_TOKENS * input_price
                              + DRAW_ESTIMATE_THINKING_TOKENS * (thinking_price or 0.0)) / 1_000_000, 6)


def check_estimate(text_pricing: tuple[float, float] | None) -> float | None:
    """One check's estimate in USD from the model's price row (``credits.TOKEN_PRICING``), or ``None`` unpriced."""
    if not text_pricing:
        return None
    input_price, output_price = text_pricing
    return round((CHECK_ESTIMATE_INPUT_TOKENS * input_price + CHECK_ESTIMATE_OUTPUT_TOKENS * output_price) / 1_000_000, 6)
