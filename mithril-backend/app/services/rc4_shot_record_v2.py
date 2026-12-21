"""Shot record v2, in shadow (``rc4_shot_record_v2_enabled``): read what the keyframe and clip workers read from the store,
build the record (``app.core.rc4_shot_record_v2``) and keep it apart from version 1, at
``directions/{d}/shotRecords/{storyboard ID}`` (``_direction`` before any storyboard).

It is made again after a Direction is written or approved, after a storyboard is made, and after a person edits a card.
Whatever else changes (a place approved again, a switch, a new keyframe or clip), ``read`` compares the stored record's
sources with the store as it is now and says it is stale, and why; nothing treats a stale record as current.

Shadow only: no prompt, check or picture reads it; no model call. Never raises, never holds or fails what called it. With
the switch off nothing is read, built or stored.
"""

from __future__ import annotations

import asyncio
import contextvars
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from app.config import get_settings
from app.core import rc3_identity, rc3_script, rc3_storyboard
from app.core import rc4_shot_record_v2 as core

logger = logging.getLogger(__name__)

NO_STORYBOARD = "_direction"
# One refresh at a time per Direction (its records share the newest storyboard, which an ask without a storyboard
# resolves to), kept until done; the asks that came in meanwhile, by storyboard (None: the newest), each with the
# reason and settings of its latest ask.
_RUNNING: dict[tuple[Any, ...], asyncio.Task[Any]] = {}
_AGAIN: dict[tuple[Any, ...], dict[str | None, tuple[str, Any]]] = {}
# One build at a time in the process, on its own thread: a place plan takes seconds a shot, and the shared default
# executor and the event loop are never held by more than one record.
_BUILDER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="shot-record-v2")


def enabled(settings: Any = None) -> bool:
    return bool(getattr(settings or get_settings(), "rc4_shot_record_v2_enabled", False))


def key_of(storyboard_id: str | None) -> str:
    return storyboard_id or NO_STORYBOARD


async def _newest_storyboard(runs: Any, project_id: str, run_id: str, direction_id: str) -> str | None:
    boards = await runs.list_storyboards(project_id, run_id, direction_id)
    boards = [b for b in boards if b.get("status") != "failed"]
    if not boards:
        return None
    return str(max(boards, key=lambda b: str(b.get("createdAt") or ""))["id"])


async def _observed(runs: Any, ids: tuple[str, str, str, str]) -> dict[str, dict[str, Any]]:
    """What was generated for each shot: its keyframe and, of the newest video plan, its clip."""
    out: dict[str, dict[str, Any]] = {}
    for frame in await runs.list_frames(*ids):
        out.setdefault(str(frame.get("shotId")), {})["frame"] = frame
    plans = await runs.list_video_plans(*ids)
    if plans:
        newest = max(plans, key=lambda p: str(p.get("createdAt") or ""))
        for clip in await runs.list_clips(*ids, str(newest["id"])):
            out.setdefault(str(clip.get("shotId")), {})["clip"] = clip
    return out


async def gather(runs: Any, project_id: str, run_id: str, direction_id: str, *, storyboard_id: str | None = None,
                 doc: dict[str, Any] | None = None, run: dict[str, Any] | None = None, settings: Any = None,
                 newest: bool = True) -> core.Inputs | None:
    """The record's inputs as the workers would read them now; None without the Direction. ``storyboard_id`` None: the
    Direction's newest storyboard (``newest``), or none."""
    from app.services import rc3_world_model as world  # noqa: PLC0415 - reads the store
    from app.services import rc4_identity_records  # noqa: PLC0415

    settings = settings or get_settings()
    doc = doc if doc is not None else await runs.get_direction(project_id, run_id, direction_id)
    if not isinstance(doc, dict):
        return None
    run = run if run is not None else (await runs.get_run(project_id, run_id) or {})
    if storyboard_id is None and newest:
        storyboard_id = await _newest_storyboard(runs, project_id, run_id, direction_id)
    board = await runs.get_storyboard(project_id, run_id, direction_id, storyboard_id) if storyboard_id else None
    readers = core.Readers.of(settings)
    hidden = (rc3_identity.face_hidden_ids(await rc4_identity_records.read(runs, project_id))
              if readers.identity or readers.hidden_face_rules else set())
    # Each place a keyframe can be drawn in: the Direction's shots' and the storyboard's frames' (a frame or a binding
    # repair can name a background its shot does not), each as ``record_for`` reads it for that place alone.
    frames = ((board or {}).get("storyboard") or {}).get("frames") or []
    places: dict[str, Any] = {}
    for item in [*((doc.get("direction") or {}).get("shots") or []), *frames]:
        for asset_id in (item or {}).get("asset_ids") or [] if isinstance(item, dict) else []:
            if str(asset_id).startswith("BG:") and str(asset_id) not in places:
                places[str(asset_id)] = await world.record_for(runs, project_id, [asset_id])
    aspect = ((board or {}).get("imageSettings") or {}).get("aspectRatio") or rc3_storyboard.DEFAULT_ASPECT
    observed = await _observed(runs, (project_id, run_id, direction_id, storyboard_id)) if storyboard_id else {}
    return core.Inputs(
        direction=doc, readers=readers, storyboard=board, storyboard_id=storyboard_id,
        said_names=rc3_script.entity_names(run.get("storyPack") or {}), script=run.get("script"),
        face_hidden=frozenset(hidden), places=places,
        plan_for=lambda record, direction, shot, carry: world.plan_for(record, direction, shot, carry, aspect),
        observed=observed)


def _build(inputs: core.Inputs) -> dict[str, Any] | None:
    # The v2 readers are this process's (the worker-startup hook, ``rc3_state_v2_readers_enabled``): the record never
    # registers them, so a stamped graph this process cannot read is a shot the record could not build either.
    return core.build(inputs)


async def refresh(runs: Any, project_id: str, run_id: str, direction_id: str, *, reason: str,
                  storyboard_id: str | None = None, doc: dict[str, Any] | None = None, run: dict[str, Any] | None = None,
                  settings: Any = None) -> dict[str, Any] | None:
    """Builds and stores the record (``reason``: what changed). The stored record, or None: off, nothing to build, or a
    failure (logged). A record whose content and sources are both unchanged is not written again."""
    settings = settings or get_settings()
    if not enabled(settings):
        return None
    try:
        inputs = await gather(runs, project_id, run_id, direction_id, storyboard_id=storyboard_id, doc=doc, run=run,
                              settings=settings)
        if inputs is None:
            return None
        key = key_of(inputs.storyboard_id)
        stored = await runs.get_shot_record_v2(project_id, run_id, direction_id, key)
        if stored and stored.get("complete") and core.current(stored, core.sources_of(inputs)):
            return stored  # every input is as it was built from: nothing to plan again
        # CPU only, one build at a time; it runs in a copy of the context, as asyncio.to_thread would
        record = await asyncio.get_running_loop().run_in_executor(_BUILDER, contextvars.copy_context().run, _build,
                                                                  inputs)
        if record is None:
            return None
        record = {**record, "reason": reason, "builtAt": datetime.now(UTC).isoformat(), "storyboardId": inputs.storyboard_id}
        await runs.put_shot_record_v2(project_id, run_id, direction_id, key, record)
        return record
    except Exception:  # noqa: BLE001 - shadow: never fails or holds what called it
        logger.warning(f"[SHOT-RECORD-V2] {direction_id}: not built ({reason})", exc_info=True)
        return None


def refresh_later(runs: Any, project_id: str, run_id: str, direction_id: str, *, reason: str,
                  storyboard_id: str | None = None, settings: Any = None) -> None:
    """``refresh`` without waiting for it, for a route that answers a person (a place plan takes seconds a shot). Off:
    nothing is started."""
    try:
        settings = settings or get_settings()
        if not enabled(settings):
            return
        key = (project_id, run_id, direction_id)
        if key in _RUNNING:  # one refresh at a time per Direction: the one running is followed by one more for each
            _AGAIN.setdefault(key, {})[storyboard_id] = (reason, settings)  # storyboard asked for meanwhile, with the
            return  # newest inputs, however many edits came in (so an older build never lands last)

        def start(board: str | None, why: str, chosen: Any) -> None:
            # A fresh context: the refresh reads nothing of the job or request that started it (its memo, its scope).
            loop = asyncio.get_running_loop()
            work = refresh(runs, project_id, run_id, direction_id, reason=why, storyboard_id=board, settings=chosen)
            try:
                task = loop.create_task(work, context=contextvars.Context())
            except BaseException:
                work.close()  # a loop that is closing takes no task: the refresh is dropped, never left unawaited
                raise
            _RUNNING[key] = task
            task.add_done_callback(done)

        def done(task: asyncio.Task) -> None:
            _RUNNING.pop(key, None)
            waiting = _AGAIN.get(key) or {}
            if task.cancelled() or not waiting:  # cancelled: the loop is closing, nothing more is started
                _AGAIN.pop(key, None)
                return
            board = next(iter(waiting))
            why, chosen = waiting.pop(board)
            if not waiting:
                _AGAIN.pop(key, None)
            start(board, why, chosen)

        start(storyboard_id, reason, settings)
    except Exception:  # noqa: BLE001 - shadow: never fails what called it
        logger.warning(f"[SHOT-RECORD-V2] {direction_id}: no refresh started ({reason})", exc_info=True)


async def read(runs: Any, project_id: str, run_id: str, direction_id: str, storyboard_id: str | None = None,
               settings: Any = None) -> dict[str, Any]:
    """The stored record and whether it is current: ``{record, current, staleBecause}``. The sources are read again
    now; a record whose sources changed is never current. Works with the switch off (an inspection only)."""
    key = key_of(storyboard_id)
    record = await runs.get_shot_record_v2(project_id, run_id, direction_id, key)
    if record is None:
        return {"record": None, "current": False, "staleBecause": ["missing"]}
    inputs = await gather(runs, project_id, run_id, direction_id, storyboard_id=storyboard_id, settings=settings,
                          newest=False)
    if inputs is None:
        return {"record": record, "current": False, "staleBecause": ["direction"]}
    why = core.stale_reasons(record, core.sources_of(inputs))
    return {"record": record, "current": not why, "staleBecause": why}
