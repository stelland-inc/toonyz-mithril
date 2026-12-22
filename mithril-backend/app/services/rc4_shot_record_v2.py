"""Shot record v2, in shadow (``rc4_shot_record_v2_enabled``): read what the keyframe and clip workers read from the store,
build the record (``app.core.rc4_shot_record_v2``) and keep it apart from version 1, at
``directions/{d}/shotRecords/{storyboard ID}`` (``_direction`` before any storyboard).

It is made again after a Direction is written or approved, after a storyboard is made, and after a person edits a card.
Whatever else changes (a place approved again, a switch, a new keyframe or clip), ``read`` compares the stored record's
sources with the store as it is now and says it is stale, and why; nothing treats a stale record as current.

Shadow only: no prompt, check or picture reads it; no model call. Never raises, never holds or fails what called it. With
the switch off nothing is read, built or stored.

The build is minutes of CPU for a long Direction, so it runs in a process of its own (``rc4_shot_record_v2_build``), never
on a thread beside the requests and jobs of this one.
"""

from __future__ import annotations

import asyncio
import contextvars
import dataclasses
import logging
import os
import pickle
import sys
import weakref
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.core import rc3_identity, rc3_script, rc3_storyboard
from app.core import rc3_scene_graph as sg
from app.core import rc4_shot_record_v2 as core

logger = logging.getLogger(__name__)

NO_STORYBOARD = "_direction"
# One refresh at a time per Direction (its records share the newest storyboard, which an ask without a storyboard
# resolves to), kept until done; the asks that came in meanwhile, by storyboard (None: the newest), each with the
# reason and settings of its latest ask.
_RUNNING: dict[tuple[Any, ...], asyncio.Task[Any]] = {}
_AGAIN: dict[tuple[Any, ...], dict[str | None, tuple[str, Any]]] = {}
# One build at a time per event loop (a process has one): two edited Directions never take two processors.
_TURN: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = weakref.WeakKeyDictionary()
BUILD_LIMIT_S = 1800  # a build that hangs is killed: the next one is waiting for it
_BUILD_MODULE = "app.services.rc4_shot_record_v2_build"
_ROOT = str(Path(__file__).resolve().parents[2])
# The place plans the last build solved, as that process packed them: never read here, only handed to the next build, so an
# edit of one card does not solve every other shot again.
_SOLVED: dict[str, bytes] = {}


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
        plan_for=planner(aspect), aspect=str(aspect), v2_readers=bool(sg._V2_READERS), observed=observed)


def planner(aspect: str | None) -> core.PlanFor:
    """The place plan's solver for one picture shape, as the keyframe worker solves it."""
    from app.services import rc3_world_model as world  # noqa: PLC0415

    return lambda record, direction, shot, carry: world.plan_for(record, direction, shot, carry, aspect)


def _switches() -> dict[str, bool]:
    """This process's RC3 and RC4 switches as they are now, for the build: the place plan reads them itself."""
    settings = get_settings()
    return {k: v for k in type(settings).model_fields if k.startswith(("rc3_", "rc4_"))
            and isinstance(v := getattr(settings, k), bool)}


async def _build(inputs: core.Inputs) -> dict[str, Any] | None:
    """``core.build`` in a process of its own, at low priority; one at a time. Cancelled or too long: the process is killed,
    so stopping never waits for a build. That process registers the v2 readers by the same start-up hook as this one."""
    loop = asyncio.get_running_loop()
    async with _TURN.setdefault(loop, asyncio.Lock()):
        # what cannot be sent is made again there (``planner``)
        sent = pickle.dumps((_switches(), dataclasses.replace(inputs, plan_for=None), _SOLVED.get("plans")))
        path = os.pathsep.join(p for p in (_ROOT, os.environ.get("PYTHONPATH")) if p)
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", _BUILD_MODULE, str(os.getpid()), stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, env={**os.environ, "PYTHONPATH": path})
        try:
            answer, _ = await asyncio.wait_for(process.communicate(sent), BUILD_LIMIT_S)
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
    if process.returncode != 0:
        raise RuntimeError(f"the build process ended with {process.returncode}")
    record, _SOLVED["plans"] = pickle.loads(answer)  # noqa: S301 - written by our own process, over its own pipe
    return record


async def refresh(runs: Any, project_id: str, run_id: str, direction_id: str, *, reason: str,
                  storyboard_id: str | None = None, doc: dict[str, Any] | None = None, run: dict[str, Any] | None = None,
                  settings: Any = None) -> dict[str, Any] | None:
    """Builds and stores the record (``reason``: what changed). The stored record, or None: off, nothing to build, or a
    failure (logged), or a newer record already stored. A record whose content and sources are both unchanged is not
    written again. ``readAt``: when its inputs began to be read. A build can outlast a later one of another process (the
    API's after an edit, the worker's after a job), so the store keeps the record that was read last."""
    settings = settings or get_settings()
    if not enabled(settings):
        return None
    try:
        read_at = datetime.now(UTC).isoformat(timespec="microseconds")
        inputs = await gather(runs, project_id, run_id, direction_id, storyboard_id=storyboard_id, doc=doc, run=run,
                              settings=settings)
        if inputs is None:
            return None
        key = key_of(inputs.storyboard_id)
        stored = await runs.get_shot_record_v2(project_id, run_id, direction_id, key)
        if stored and stored.get("complete") and core.current(stored, core.sources_of(inputs)):
            return stored  # every input is as it was built from: nothing to plan again
        record = await _build(inputs)
        if record is None:
            return None
        record = {**record, "reason": reason, "readAt": read_at, "builtAt": datetime.now(UTC).isoformat(),
                  "storyboardId": inputs.storyboard_id}
        if not await runs.put_shot_record_v2(project_id, run_id, direction_id, key, record):
            logger.info(f"[SHOT-RECORD-V2] {direction_id}: not stored, a newer record is there ({reason})")
            return None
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
