"""RC4 E3-3 (shadow only; owner decisions T-1..T-7, 2026-11-18): what the camera core would do for one keyframe.

``shadow_for_frame`` finds the shot's Bible room the way E1 does (T-3: the project's series, or the project, then
``BibleStore.rooms_by_place`` by the scene's ``location_ref``), reads the room doc and its views, solves the shot
(``rc3_camera.first_frame`` and ``solve``), and returns the ``cameraShadow`` record for the frame doc (T-2):

- ``status``: ``solved``, ``unknown`` (the solver's own unknown, its code in ``shotState.unknown``), ``no_room`` (the
  scene's place has no Bible room) or ``error``;
- ``inputs``: the place, environment, room, layout version, room approval and view IDs that were read;
- ``shotState`` and its ``digest`` (SHA-256 of its canonical JSON; N-2);
- ``wouldSend``: the ``VISIBLE SET`` text, the covering view and the check questions active mode would use.

Nothing the image model or the keyframe check receives changes, and no code path reads the record back, except one:
with ``rc3_room_rules_enabled`` (W-1, 2026-11-19) the keyframe's SET block reads the solved wall
(``rc3_places.solved_faced_wall``) to group the place's fixed elements by wall. T-4: every
failure (a read, the walk, the solver, the digest) is contained here: the record says ``error`` and the frame goes on.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime
from typing import Any

from app.core import rc3_camera
from app.core.series_link import match_checked_series

logger = logging.getLogger(__name__)

SOLVED, UNKNOWN, NO_ROOM, ERROR = "solved", "unknown", "no_room", "error"
ERROR_MAX = 300


def digest(state: dict[str, Any]) -> str:
    """The canonical JSON digest of a shot state. Anything that is not plain JSON raises (never hidden)."""
    text = json.dumps(state, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _scene_place(script: dict[str, Any] | None, direction_doc: dict[str, Any], shot_id: str) -> tuple[Any, Any]:
    """The shot's scene and that scene's place (``location_ref``), or ``None`` for either."""
    shots = (direction_doc.get("direction") or {}).get("shots") or []
    scene_id = next((s.get("scene_id") for s in shots if isinstance(s, dict) and s.get("shot_id") == shot_id), None)
    scenes = (script or {}).get("scenes") or []
    place_id = next((s.get("location_ref") for s in scenes if isinstance(s, dict) and s.get("scene_id") == scene_id),
                    None)
    return scene_id, place_id


async def shadow_for_frame(runs: Any, project_id: str, run_id: str, direction_doc: dict[str, Any], shot_id: str,
                           *, db: Any = None) -> dict[str, Any]:
    """The ``cameraShadow`` record for one keyframe (see the module docstring). Never raises."""
    record: dict[str, Any] = {"status": ERROR, "at": datetime.now(UTC).isoformat(), "inputs": {}, "shotState": None,
                              "digest": None, "wouldSend": None, "error": None}
    try:
        from app.services.rc3_background_bible import BibleStore

        if db is None:
            from app.services.firestore import get_db

            db = get_db()
        store = BibleStore(db)
        project = await runs.get_project(project_id) or {}
        run = await runs.get_run(project_id, run_id) or {}
        scene_id, place_id = _scene_place(run.get("script"), direction_doc, shot_id)
        series_id = project.get("seriesId")
        # Phase 0 P0C-SW-2: the series the job's check recorded (``rc3_job_access.may_run``); a link changed since is
        # refused before any room is read, and the record says so (``error``), like any other failed read.
        match_checked_series(project_id, series_id)
        root = f"series/{series_id}" if series_id else f"projects/{project_id}"
        record["inputs"] = {"sceneId": scene_id, "placeId": place_id}
        entry = (await store.rooms_by_place(root)).get(place_id) if place_id else None
        if not entry:
            record["status"] = NO_ROOM
            return record
        read = await store.camera_room(root, entry["envId"], entry["roomId"])
        views = list(read.get("views") or [])
        record["inputs"].update(envId=entry["envId"], roomId=entry["roomId"], layoutVersion=entry.get("layoutVersion"),
                                roomApproval=entry.get("approval"),
                                viewIds=sorted(str(v.get("viewId")) for v in views if isinstance(v, dict)))
        room = {**entry, "masterSelection": (read.get("room") or {}).get("masterSelection")}
        state = rc3_camera.solve(rc3_camera.first_frame(direction_doc, shot_id), room, views)
        fingerprint = digest(state)
        record.update(
            status=SOLVED if state.get("status") == rc3_camera.SOLVED else UNKNOWN,
            shotState=state, digest=fingerprint,
            wouldSend={"visibleSet": rc3_camera.visible_set_block(state), "reference": state.get("reference"),
                       "questions": rc3_camera.camera_questions(state)},
        )
    except Exception as exc:  # noqa: BLE001 - T-4: the shadow never fails, delays past its reads, or changes a frame
        logger.warning(f"[RC3-CAMERA] shadow for {project_id}/{run_id}/{shot_id} failed", exc_info=True)
        record.update(status=ERROR, shotState=None, digest=None, wouldSend=None,
                      error=f"{type(exc).__name__}: {exc}"[:ERROR_MAX])
    return record
