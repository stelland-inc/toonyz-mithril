"""RC4 E2-1 (design §4.10, §14.3, T2; owner decisions E2-D1, E2-D3, E2-D4, E2-D8, E2-D9, E2-1 Q1-Q3): the rules of
the Environment Owner's layout review. Pure: no I/O, no clock, no settings.

- **Checks.** Each approval check of design §14.3 reports ``clear``, ``open`` or ``not_computable``. A
  ``not_computable`` result names the missing data, is always shown, and never blocks; no code path treats a check
  it could not run as clear (E2-D3). Rooms have no coordinates or connections (E5), so ``CONN_MISALIGNED`` and
  ``ROOM_OVERLAP`` stay ``not_computable``. RC4 E2-6 (V-5, V-6): once a view is approved, ``ENV_VIEW_CONFLICT`` is
  computed from the approved views' checks and ``ENV_OBJECT_UNSEEN`` from the walls they show (``rc3_bible_views``);
  before that both keep E2-1's reasons (Q1).
- **Checklist.** The five review items, each ``ok`` or ``issue`` (an issue carries a note), for one layout
  version. Approval needs it on every path, the sandbox CLI included (Q2).
- **Gate.** An ``open`` check refuses approval unless an override gives a reason; the override records the codes it
  covered. It never covers a ``not_computable`` check, which does not block.
- **Change kinds.** A change to an approved room is a ``correction`` or a ``renovation``. Story changes go through
  the ledger (E6) and are refused here (E2-D9).
- **Freeze.** A frozen room refuses every decision that would change its approval or its current layout version
  (E2-D1). The list of frozen rooms is the caller's.
- **"Approved before the checklist"** (E2-D4), the **recurrence threshold** (T2, E2-D8) and the **impact
  assessment** of a change (design §4.10) are read-only views of the data they are given.
"""

from __future__ import annotations

import copy
from collections.abc import Iterable
from typing import Any

from app.core import rc3_bible_views as bible_views
from app.core import rc3_environments as env
from app.core.rc3_bible_bindings import BindingError

CLEAR, OPEN, NOT_COMPUTABLE = "clear", "open", "not_computable"
STATUSES = (CLEAR, OPEN, NOT_COMPUTABLE)

# Design §14.3: approval is refused while any of these is open (unless overridden with a reason).
APPROVAL_CHECKS = ("CONN_MISALIGNED", "ROOM_OVERLAP", "ENV_VIEW_CONFLICT", "ENV_OBJECT_UNSEEN")

# Design §4.10, the five items of ``reviewChecklist``.
CHECKLIST_ITEMS = ("structure", "connectivity", "objects", "spatialConsistency", "views")
CHECKLIST_VALUES = ("ok", "issue")

# E2-D9: the kinds of change an approved room takes in E2, and the story-driven kinds that belong to the ledger (E6).
CHANGE_KINDS = ("correction", "renovation")
STORY_CHANGE_KINDS = ("persistent_change", "destruction", "seasonal")

# E2-D1: the decisions a frozen room refuses: each changes its approval or its current layout version.
DECISION_ACTIONS = ("recommend", "reject_recommendation", "select_master", "approve", "propose_change",
                    "approve_change", "revert", "propose_objects", "edit_draft_objects", "withdraw_change")
# RC4 E2-4: ``edit_draft_objects`` moves a draft room's current version, so a frozen room refuses it; proposing objects
# (a pending version) and withdrawing a pending change touch neither the approval nor the current version.
FROZEN_ACTIONS = ("select_master", "approve", "approve_change", "revert", "edit_draft_objects")
# RC4 E2-2 Q4: the owner's actions the API exposes. ``recommend`` is a script action and stays CLI-only.
# RC4 E2-4 Q2: the wall-order edit (``propose_objects`` on an approved room, ``edit_draft_objects`` on a draft one) and
# ``withdraw_change``.
API_ACTIONS = ("select_master", "approve", "reject_recommendation", "propose_change", "approve_change", "revert",
               "propose_objects", "edit_draft_objects", "withdraw_change")

# RC4 E2-2 Q9 (boundary 7): the fields that would put coordinates into a layout. Layouts stay qualitative (E2-D6).
_OBJECT_COORDINATES = ("position", "size", "yaw", "mountHeight")
_SHAPE_DIMENSIONS = ("width", "depth", "height", "polygon")
_WALL_COORDINATES = ("from", "to")

IMPACT_NOTE = ("nothing in production reads the Background Bible until M5, so no frame or clip goes stale today; "
               "the counts are what would be affected once the room drives them")


# --- checks -------------------------------------------------------------------------------------------------------


# RC4 E2-4.2 (F4, D1 = B): every check reason has a stable id, and the values its sentence names, so the review UI can
# say it in the owner's language. Additive to the review read only: ``reason`` stays the English sentence, and
# ``approval_review`` still records ``{code, status, reason}``. A new reason (E2-5, E2-6) adds its id here.
CHECK_REASON_KEYS = ("conn_none", "conn_unchecked", "overlap_unknown", "overlap_shape", "view_unchecked",
                     "object_unseen",
                     # RC4 E2-6 (V-5): ENV_VIEW_CONFLICT from the approved views' checks.
                     "view_conflict_open", "view_conflict_clear", "view_approved_unchecked",
                     # RC4 E2-6 (V-6): ENV_OBJECT_UNSEEN from the walls the approved views show.
                     "object_unseen_open", "object_unseen_clear", "object_unseen_no_wall")


def _check(code: str, status: str, reason: str, items: list[dict[str, Any]] | None = None, *, reason_key: str,
           params: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"code": code, "status": status, "reason": reason, "items": items or [], "reasonKey": reason_key,
            "params": dict(params or {})}


def _wall(obj: dict[str, Any]) -> str | None:
    wall = obj.get("against")
    return wall if wall in env.COMPASS else None


def approval_checks(version: dict[str, Any] | None, views: Iterable[dict[str, Any]],
                    connections: Iterable[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """The four approval checks of design §14.3 for one layout version, in ``APPROVAL_CHECKS`` order.

    E2-1 runs none of them: their data does not exist yet. Each reports ``not_computable`` with the reason, and
    ``ENV_OBJECT_UNSEEN`` lists the essential objects with whether an unchecked ("drafted") view faces their wall,
    as information only (Q1: an unchecked picture is not evidence). RC4 E2-6 (V-5): with an approved view among
    ``views`` (each carrying its ``latestCheck``), ``ENV_VIEW_CONFLICT`` is computed from their checks."""
    version = version or {}
    views = [v for v in views or [] if isinstance(v, dict)]
    connections = [c for c in connections or [] if isinstance(c, dict)]
    shape = (version.get("shape") or {}).get("type") or "unknown"

    if connections:
        conn = _check("CONN_MISALIGNED", NOT_COMPUTABLE,
                      f"{len(connections)} room connection(s) are recorded, but their geometry is not checked before E5",
                      reason_key="conn_unchecked", params={"n": len(connections)})
    else:
        conn = _check("CONN_MISALIGNED", NOT_COMPUTABLE,
                      "no room connections are recorded for this environment (connected rooms arrive in E5)",
                      reason_key="conn_none")
    if shape == "unknown":
        overlap = _check("ROOM_OVERLAP", NOT_COMPUTABLE,
                         "the room's shape and position are unknown: layouts carry no coordinates (E2-D6)",
                         reason_key="overlap_unknown")
    else:
        overlap = _check("ROOM_OVERLAP", NOT_COMPUTABLE,
                         f"the room has a {shape} shape, but room footprints are not compared before E5",
                         reason_key="overlap_shape", params={"shape": str(shape)})
    conflict = _view_conflict(views)
    unseen = _object_unseen(version, views)
    return [conn, overlap, conflict, unseen]


def _object_unseen(version: dict[str, Any], views: list[dict[str, Any]]) -> dict[str, Any]:
    """ENV_OBJECT_UNSEEN. RC4 E2-6 (V-6): once a view is approved, an essential object is seen when an approved view
    faces its wall. Before that, E2-1's reason and items stand word for word (Q1)."""
    result = bible_views.object_unseen(version, views)
    if result is None:
        faced = {v.get("faces") for v in views if v.get("faces") in env.COMPASS}
        essential = [o for o in version.get("objects") or [] if isinstance(o, dict) and o.get("continuityEssential")]
        items = [{"objectId": o.get("objectId"), "wall": _wall(o), "draftedViewFacesWall": _wall(o) in faced}
                 for o in sorted(essential, key=lambda o: str(o.get("objectId")))]
        return _check("ENV_OBJECT_UNSEEN", NOT_COMPUTABLE,
                      f"no view can be approved before E2-6, so whether an approved view shows each of the "
                      f"{len(items)} essential object(s) is not known", items,
                      reason_key="object_unseen", params={"n": len(items)})
    n = result["n"]
    if result["status"] == OPEN:
        return _check("ENV_OBJECT_UNSEEN", OPEN,
                      f"{n} essential object(s) stand against a wall no approved view shows", result["items"],
                      reason_key="object_unseen_open", params={"n": n})
    if result["status"] == NOT_COMPUTABLE:
        return _check("ENV_OBJECT_UNSEEN", NOT_COMPUTABLE,
                      f"every essential object against a wall is shown by an approved view, but {n} essential "
                      "object(s) stand against no wall, so no view can be said to show them", result["items"],
                      reason_key="object_unseen_no_wall", params={"n": n})
    return _check("ENV_OBJECT_UNSEEN", CLEAR,
                  f"an approved view shows the wall of each of the {n} essential object(s)", result["items"],
                  reason_key="object_unseen_clear", params={"n": n})


def _view_conflict(views: list[dict[str, Any]]) -> dict[str, Any]:
    """RC4 E2-6 (V-5): ENV_VIEW_CONFLICT from the approved views' latest checks (``latestCheck`` on each view). With
    no approved view, E2-1's reason stands word for word."""
    result = bible_views.view_conflict(views)
    if result is None:
        return _check("ENV_VIEW_CONFLICT", NOT_COMPUTABLE,
                      "no view has been checked against the layout yet: view checks arrive in E2-6",
                      reason_key="view_unchecked")
    n = result["n"]
    if result["status"] == OPEN:
        return _check("ENV_VIEW_CONFLICT", OPEN,
                      f"{n} approved view(s) show an object of the layout fewer times than the layout has it",
                      result["items"], reason_key="view_conflict_open", params={"n": n})
    if result["status"] == NOT_COMPUTABLE:
        return _check("ENV_VIEW_CONFLICT", NOT_COMPUTABLE,
                      f"{n} approved view(s) have no check against the layout", result["items"],
                      reason_key="view_approved_unchecked", params={"n": n})
    return _check("ENV_VIEW_CONFLICT", CLEAR,
                  f"every approved view ({n}) was checked against the layout and none disagrees with it",
                  reason_key="view_conflict_clear", params={"n": n})


def _valid_checks(checks: Iterable[dict[str, Any]] | None) -> list[dict[str, Any]]:
    checks = list(checks or [])
    codes = [c.get("code") for c in checks]
    if sorted(codes) != sorted(APPROVAL_CHECKS):
        raise BindingError("CHECKS", f"the approval checks must be exactly {', '.join(APPROVAL_CHECKS)}; got {codes}")
    for c in checks:
        if c.get("status") not in STATUSES:
            raise BindingError("CHECKS", f"{c.get('code')} has an unknown status {c.get('status')!r}")
        if c.get("status") == NOT_COMPUTABLE and not str(c.get("reason") or "").strip():
            raise BindingError("CHECKS", f"{c.get('code')} is not computable but gives no reason (E2-D3)")
    return checks


# --- checklist and gate -------------------------------------------------------------------------------------------


def checklist(raw: dict[str, Any] | None, *, version: int, by: str, at: str) -> dict[str, Any]:
    """The owner's review checklist for layout ``version``, validated. ``raw`` is the five items, either flat
    (``{"structure": "ok", "views": {"status": "issue", "note": "…"}, …}``) or ``{"version": n, "items": {…}}``.
    A missing, extra or invalid item, an issue without a note, or a different version is refused."""
    if not isinstance(raw, dict) or not raw:
        raise BindingError("CHECKLIST_INCOMPLETE", "approval needs the review checklist: " + ", ".join(CHECKLIST_ITEMS))
    wrapped = "items" in raw
    items = raw.get("items") if wrapped else raw
    declared = raw.get("version") if wrapped else None
    extra_top = sorted(set(raw) - {"items", "version"}) if wrapped else []
    if declared is not None and declared != version:
        raise BindingError("CHECKLIST_VERSION", f"the checklist is for version {declared!r}, not {version}")
    if not isinstance(items, dict):
        raise BindingError("CHECKLIST_INCOMPLETE", "the checklist items must be an object")
    missing = [k for k in CHECKLIST_ITEMS if k not in items]
    extra = sorted(set(items) - set(CHECKLIST_ITEMS)) + extra_top
    if missing or extra:
        raise BindingError("CHECKLIST_INCOMPLETE", f"missing {missing or '-'}; unknown {extra or '-'}")
    out = {}
    for key in CHECKLIST_ITEMS:
        value = items[key]
        status, note = (value.get("status"), value.get("note")) if isinstance(value, dict) else (value, None)
        if status not in CHECKLIST_VALUES:
            raise BindingError("CHECKLIST_INCOMPLETE", f"{key} must be ok or issue, not {status!r}")
        note = str(note).strip() if note is not None else ""
        if status == "issue" and not note:
            raise BindingError("CHECKLIST_INCOMPLETE", f"{key} is an issue and needs a note")
        out[key] = {"status": status, "note": note or None}
    return {"version": int(version), "items": out, "by": by, "at": at}


def approval_review(checks: Iterable[dict[str, Any]] | None, raw_checklist: dict[str, Any] | None, *, version: int,
                    by: str, at: str, override_reason: str | None = None) -> dict[str, Any]:
    """The review an approval records: ``{checklist, checks, override}``. Refuses while a check is open unless
    ``override_reason`` is given, and refuses an override when nothing is open (it covers open checks only)."""
    checks = _valid_checks(checks)
    record_checklist = checklist(raw_checklist, version=version, by=by, at=at)
    opened = [c["code"] for c in checks if c["status"] == OPEN]
    reason = str(override_reason or "").strip()
    if override_reason is not None and not reason:
        raise BindingError("OVERRIDE_REASON", "an override needs a reason")
    if opened and not reason:
        raise BindingError("CHECKS_OPEN", f"open checks block approval: {', '.join(opened)} (override with a reason)")
    if reason and not opened:
        raise BindingError("OVERRIDE_UNUSED", "no check is open: an override covers open checks only, and a "
                                              "not_computable check never blocks")
    return {
        "checklist": record_checklist,
        "checks": [{"code": c["code"], "status": c["status"], "reason": c.get("reason")} for c in checks],
        "override": {"reason": reason, "codes": opened, "by": by, "at": at} if reason else None,
    }


# --- change kinds and the freeze ----------------------------------------------------------------------------------


def require_change_kind(version: dict[str, Any] | None) -> None:
    """E2-D9: only ``correction`` and ``renovation`` change an approved room in E2."""
    kind = (version or {}).get("kind")
    if kind in STORY_CHANGE_KINDS:
        raise BindingError("STORY_CHANGE_NEEDS_LEDGER",
                           f"a {kind} is a story change: it is approved through the ledger (E6), not here")
    if kind not in CHANGE_KINDS:
        raise BindingError("CHANGE_KIND", f"a change must be one of {', '.join(CHANGE_KINDS)}, not {kind!r}")


def coordinate_fields(version: dict[str, Any] | None) -> list[str]:
    """Where a layout version carries coordinates (RC4 E2-2 Q9): a known shape or its dimensions, a walkable
    area, wall end points, object positions, sizes, yaws or mount heights, or zone polygons. Empty when the layout
    is qualitative, as every stored layout is (unknown shape, objects against walls in order)."""
    version = version or {}
    found = []
    shape = version.get("shape") or {}
    if isinstance(shape, dict):
        if shape.get("type") not in (None, "unknown"):
            found.append(f"shape.type={shape.get('type')}")
        found += [f"shape.{k}" for k in _SHAPE_DIMENSIONS if shape.get(k) is not None]
    if version.get("walkable") is not None:
        found.append("walkable")
    for wall in version.get("walls") or []:
        if isinstance(wall, dict):
            found += [f"walls[{wall.get('wallId')}].{k}" for k in _WALL_COORDINATES if wall.get(k) is not None]
    for obj in version.get("objects") or []:
        if isinstance(obj, dict):
            found += [f"objects[{obj.get('objectId')}].{k}" for k in _OBJECT_COORDINATES if obj.get(k) is not None]
    for zone in version.get("zones") or []:
        if isinstance(zone, dict) and zone.get("polygon") is not None:
            found.append(f"zones[{zone.get('zoneId')}].polygon")
    return found


def require_no_coordinates(version: dict[str, Any] | None) -> None:
    """RC4 E2-2 Q9 (boundary 7): a proposed layout carries no coordinates (``NO_COORDINATES``)."""
    found = coordinate_fields(version)
    if found:
        raise BindingError("NO_COORDINATES", "layouts stay qualitative (no coordinates): " + ", ".join(found[:10]))


def allowed_actions(room: dict[str, Any] | None, frozen: bool) -> list[str]:
    """The API actions the room's state admits now, for the review screen (RC4 E2-2). A hint only: every action
    is still checked in full when it is taken. A frozen room (E2-D1) never offers ``FROZEN_ACTIONS``."""
    room = room or {}
    selection = room.get("masterSelection") or {}
    approved = (room.get("approval") or {}).get("state") == "approved"
    offered = []
    if (selection.get("recommendation") or {}).get("status") == "provisional":
        offered.append("reject_recommendation")
    if not approved and selection.get("candidates"):
        offered.append("select_master")
    if not approved and selection.get("state") == "selected":
        offered.append("approve")
    if approved and not room.get("pendingVersion"):
        offered += ["propose_change", "propose_objects"]
    if not approved and selection.get("state") == "selected" and not room.get("pendingVersion"):
        offered.append("edit_draft_objects")
    if room.get("pendingVersion"):
        offered += ["approve_change", "withdraw_change"]
    if int(room.get("decisionVersion") or 0) > 0:
        offered.append("revert")
    return [a for a in API_ACTIONS if a in offered and not (frozen and a in FROZEN_ACTIONS)]


def room_ref(root: str, env_id: str, room_id: str) -> str:
    """The room's path, the form a frozen-room list names it by."""
    return f"{root}/environments/{env_id}/rooms/{room_id}"


def frozen_refusal(action: str, ref: str, frozen: Iterable[str] | None) -> dict[str, str] | None:
    """E2-D1: ``{code: ROOM_FROZEN, message}`` when ``action`` would change a frozen room's approval or current
    layout version, else ``None``. Recommending, rejecting a recommendation and proposing a (pending) change stay
    allowed."""
    if action not in DECISION_ACTIONS:
        raise ValueError(f"unknown action {action!r}")
    if action in FROZEN_ACTIONS and ref in set(frozen or ()):
        return {"code": "ROOM_FROZEN",
                "message": f"{ref} is frozen: {action} would change its approval or current layout version"}
    return None


# --- read-only views ----------------------------------------------------------------------------------------------


def approved_without_checklist(room: dict[str, Any] | None) -> bool:
    """E2-D4: the room is approved and has no review checklist for its approved version (it was approved before
    the checklist existed). Nothing is rewritten; the UI shows it."""
    room = room or {}
    approval = room.get("approval") or {}
    if approval.get("state") != "approved":
        return False
    record = room.get("reviewChecklist") or {}
    return not record or record.get("version") != approval.get("version")


def _positive(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def recurrence_threshold(series_doc: dict[str, Any] | None) -> dict[str, Any]:
    """T2 / E2-D8: ``series/{s}.settings.recurrence{episodes, scenesInEpisode}``, each falling back to the
    configured default when missing or not a positive integer. ``source`` says where each value came from."""
    settings = (series_doc or {}).get("settings")
    stored = settings.get("recurrence") if isinstance(settings, dict) else None
    stored = stored if isinstance(stored, dict) else {}
    out: dict[str, Any] = {"source": {}}
    for key, default in env.RECURRENCE.items():
        value = _positive(stored.get(key))
        out[key] = value if value is not None else default
        out["source"][key] = "series" if value is not None else "default"
    return out


def is_recurring(episodes: int, most_scenes_in_one_episode: int, threshold: dict[str, Any] | None = None) -> bool:
    """T2: used in at least ``episodes`` distinct episodes, or in at least ``scenesInEpisode`` scenes of one."""
    threshold = threshold or recurrence_threshold(None)
    return episodes >= threshold["episodes"] or most_scenes_in_one_episode >= threshold["scenesInEpisode"]


def impact(room: dict[str, Any] | None, bindings: Iterable[dict[str, Any]],
           usage: Iterable[dict[str, Any]] | None = None) -> dict[str, Any]:
    """The impact assessment shown before the owner approves a change (design §4.10): what uses the room.

    ``usage`` is plain rows per project: ``{projectId, scenes: [{sceneId, locationRef}], shots: [{shotId, sceneId}],
    frames: [{shotId}], clips: [{shotId}]}``. Only projects with an approved binding to the room count, and only
    scenes whose ``locationRef`` is one of the room's ``placeIds``. Without ``usage`` the scenes and shots come from
    the selected evidence group and frames and clips are not measured (``None``), as the CLI has always shown it."""
    room = room or {}
    bound = sorted((b for b in bindings or [] if b.get("state") == "approved"),
                   key=lambda b: (b["projectId"], b["backgroundId"]))
    projects = sorted({b["projectId"] for b in bound})
    out: dict[str, Any] = {"projects": projects, "sheets": [f"{b['projectId']}/{b['backgroundId']}" for b in bound],
                           "resolvesThroughRoom": False, "note": IMPACT_NOTE}
    if usage is None:
        groups = room.get("evidenceGroups") or {}
        used = groups.get((room.get("masterSelection") or {}).get("group")) or {}
        return {**out, "scenes": used.get("scenes"), "shots": used.get("shots"), "staleFrames": None,
                "staleClips": None, "byProject": None,
                "note": IMPACT_NOTE + "; frames and clips are not measured without usage rows"}
    places = set(room.get("placeIds") or [])
    by_project: dict[str, dict[str, int]] = {}
    for row in usage:
        project = row.get("projectId")
        if project not in projects:
            continue
        scenes = {s.get("sceneId") for s in row.get("scenes") or [] if s.get("locationRef") in places}
        shots = {s.get("shotId") for s in row.get("shots") or [] if s.get("sceneId") in scenes}
        frames = [f for f in row.get("frames") or [] if f.get("shotId") in shots]
        clips = [c for c in row.get("clips") or [] if c.get("shotId") in shots]
        totals = by_project.setdefault(project, {"scenes": 0, "shots": 0, "frames": 0, "clips": 0})
        totals["scenes"] += len(scenes)
        totals["shots"] += len(shots)
        totals["frames"] += len(frames)
        totals["clips"] += len(clips)
    total = {k: sum(p[k] for p in by_project.values()) for k in ("scenes", "shots", "frames", "clips")}
    return {**out, "scenes": total["scenes"], "shots": total["shots"], "staleFrames": total["frames"],
            "staleClips": total["clips"], "byProject": copy.deepcopy(by_project)}
