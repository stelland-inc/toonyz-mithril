"""Starting a storyboard's keyframes: which shots can be drawn now, what that costs, and drawing exactly those.

A storyboard (05) is text. It never draws a keyframe by itself, and reviewing one never does either: a person asks which
shots are ready (``readiness``, which reads and pays for nothing), sees how many and for how much, and starts the ones
they confirmed (``start``).

- **ready**: no picture yet, nobody is drawing it, and everything the keyframe needs is approved;
- **held**: the fact gate, or a rule about this one shot, stops it, with the reasons and where each is fixed;
- **drawn**: it has a picture. Starting never replaces a picture: a redraw is asked for on the shot itself;
- **drawing**: a live job is drawing it, or it waits its turn behind one that is.

The fact check here is the keyframe worker's own (``rc4_fact_gate_service``): the shot's facts against 05's current
words, the record versions 05 was written from, the planned camera, and the pictures that may be sent. It fails closed:
when it cannot run, every shot is held. The worker's gate is unchanged and still runs last, before anything is paid.

With sequential keyframes on, the confirmed shots of one scene are drawn one after another: the first is queued and the
others wait for it (``waitingFor: previous_shot``). A held shot is marked ``waitingFor: facts`` and never queued; the
chain passes over it (``_start_next_frame`` in the frame handler). A confirmed shot whose chain was lost is ready again.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from app.config import get_settings
from app.core import rc3_shot_spec, rc3_storyboard, rc3_world_model
from app.core import rc4_fact_gate as gate
from app.models.job import Rc3FrameJobSubmitRequest
from app.services import picture_price
from app.services import rc4_cast_gate as cast_gate_service
from app.services import rc4_fact_gate as gate_service
from app.services.firestore import (
    JobQueueService,
    Rc3StoryboardRefused,
    live_asset_sources,
    shot_refusal,
    storyboard_to_draw,
)

logger = logging.getLogger(__name__)

READY, HELD, DRAWN, DRAWING = "ready", "held", "drawn", "drawing"
FACTS, PREVIOUS_SHOT = "facts", "previous_shot"  # a frame's ``waitingFor``
READINESS_CHANGED = "readiness_changed"
# A refusal that is about one shot: that shot alone is not drawn, the others of its scene still are.
SHOT_REASONS = frozenset({"shot_held", "shot_input_changed", "background_binding", "frame_drawn"})


class ReadinessChanged(Exception):  # noqa: N818 - named for what happened, as Rc3StoryboardRefused
    """The storyboard, or a shot the person confirmed, is no longer what they were shown: nothing was started.
    ``readiness`` is how it is now, for them to confirm again."""

    def __init__(self, message: str, readiness: dict[str, Any]):
        self.readiness = readiness
        super().__init__(message)


# --- the facts ----------------------------------------------------------------------------------------------------------


async def fact_shots(runs: Any, project_id: str, run_id: str, direction: dict[str, Any], storyboard: dict[str, Any],
                     pictures_of: set[str]) -> dict[str, dict[str, Any]]:
    """``{shot_id: the gate's record now}`` for every shot of the storyboard, as the keyframe worker would find it.
    ``pictures_of``: the shots whose pictures are checked too (store reads; the ones that may be drawn). Never raises:
    a check that cannot run holds every shot."""
    settings = get_settings()
    frames = [f for f in (storyboard.get("storyboard") or {}).get("frames") or [] if isinstance(f, dict)]
    ids = [f["shot_id"] for f in frames if f.get("shot_id")]
    if cast_gate_service.enabled():  # G1a: only the people
        try:
            sources = await live_asset_sources(runs, project_id, direction)
        except Exception:  # noqa: BLE001 - fail closed, as below
            logger.warning(f"[RC3-KEYFRAMES] the sheets of run {run_id} could not be read", exc_info=True)
            return {shot_id: _unchecked(shot_id) for shot_id in ids}
        return await cast_gate_service.shots(runs, project_id, run_id, direction, sources,
                                             {f["shot_id"]: f for f in frames if f.get("shot_id")}, ids)
    try:
        built, refused = await gate_service.package(runs, project_id, run_id)
        sources = await live_asset_sources(runs, project_id, direction)
        rooms = await gate_service.approved_places(project_id, strict=True)
        record = gate_service.storyboard_shots(
            direction, built=built, refused=refused, sources=sources, frames=frames,
            keyframe_fixes=settings.rc3_keyframe_fixes_enabled, rooms=rooms,
            aspect_ratio=(storyboard.get("imageSettings") or {}).get("aspectRatio") or rc3_storyboard.DEFAULT_ASPECT,
            earlier=(storyboard.get("factGate") or {}).get("shots") or {})
        shots = {shot_id: {**record["shots"][shot_id], "shotId": shot_id} for shot_id in ids if shot_id in record["shots"]}
        for frame in frames:
            shot_id = frame.get("shot_id")
            if shot_id in pictures_of and shots.get(shot_id, {}).get("status") == gate.PASS:
                shots[shot_id] = await _with_pictures(runs, project_id, direction, frame, shots[shot_id], built=built,
                                                      sources=sources, rooms=rooms)
    except Exception:  # noqa: BLE001 - fail closed: what cannot be checked is not drawn
        logger.warning(f"[RC3-KEYFRAMES] the facts of run {run_id} could not be checked; every shot is held",
                       exc_info=True)
        shots = {}
    return {shot_id: shots.get(shot_id) or _unchecked(shot_id) for shot_id in ids}


def _unchecked(shot_id: str) -> dict[str, Any]:
    found = gate._finding(gate.SOURCE_UNAVAILABLE, "step4", gate.GATE_FAILED,
                          "The fact check could not run on this storyboard, so nothing in it is shown approved.")
    return {"shotId": shot_id, "status": gate.HELD, "findings": [found], "versions": {}}


async def _with_pictures(runs: Any, project_id: str, direction: dict[str, Any], frame: dict[str, Any],
                         record: dict[str, Any], *, built: Any, sources: dict[str, Any],
                         rooms: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The worker's picture check (``process_rc3_frame``, "The pictures that may be sent"): every sheet, state sheet and
    effect the draw would send must be an approved one. Store reads only."""
    from app.workers.handlers.rc3_calls import ability_parts, state_sources

    settings = get_settings()
    shot_id, asset_ids = frame["shot_id"], list(frame.get("asset_ids") or [])
    outside: set[str] = set()
    if settings.rc4_cast_integrity_enabled and settings.rc3_shot_spec_enabled:
        outside = set(rc3_shot_spec.validate(rc3_shot_spec.build(direction, shot_id), asset_ids, sources,
                                             strict=True).get("outsideScene") or [])
    sent, _states = await state_sources(runs, project_id, direction, shot_id, settings.rc3_state_refs_enabled,
                                        base=sources)
    sent = gate.with_approved_places(sent, rooms)
    effects = gate_service.effect_candidates(
        *await ability_parts(runs, project_id, direction, shot_id, settings.rc3_abilities_enabled))
    needed = [*(a for a in asset_ids if a not in outside), *((record.get("versions") or {}).get("pictures") or {})]
    candidates = gate_service.candidates(needed, sent, sources, effects)
    sheets = await gate_service.state_sheets_for(runs, project_id, candidates)
    pins = await gate_service.pins_for(project_id, built, candidates) if settings.rc4_picture_pins_enabled else None
    checked, _approved = gate_service.pictures(direction, record, candidates, built=built, sources=sources,
                                               state_sheets=sheets, rooms=rooms,
                                               **({"pins": pins} if pins is not None else {}))
    return checked


async def refuse_held(runs: Any, project_id: str, run_id: str, direction_id: str, storyboard_id: str, shot_id: str) -> None:
    """A storyboard can be ready while the fact gate holds some of its shots. Such a shot is never queued, whoever asks
    (a person's draw, a chain): it is checked again against the facts as they are now, and ``Rc3StoryboardRefused``
    (``shot_held``) while it still holds. A shot the storyboard did not hold is left to the worker's own gate."""
    if not (get_settings().rc4_fact_gate_enabled or cast_gate_service.enabled()):
        return
    storyboard = await runs.get_storyboard(project_id, run_id, direction_id, storyboard_id) or {}
    stored = ((storyboard.get("factGate") or {}).get("shots") or {}).get(shot_id) or {}
    # A place or an object can stop being approved after the storyboard was written: asked again for every draw.
    asks = cast_gate_service.enabled() and get_settings().rc4_source_approvals_enabled
    if not storyboard.get("storyboard") or (stored.get("status") != gate.HELD and not asks):
        return
    direction = await runs.get_direction(project_id, run_id, direction_id) or {}
    record = (await fact_shots(runs, project_id, run_id, direction, storyboard, {shot_id})).get(shot_id)
    if record is None or record["status"] != gate.PASS:
        raise Rc3StoryboardRefused("shot_held", gate.hold_message(record or _unchecked(shot_id)))


# --- who follows whom -----------------------------------------------------------------------------------------------------


def after(direction: dict[str, Any] | None, shot_id: str) -> str | None:
    """The shot drawn after ``shot_id`` when keyframes are drawn one after another."""
    if get_settings().rc3_world_model_enabled:
        # World model: a scene that goes on in the same place follows the last frame of the scene before.
        return rc3_world_model.chain_next(direction, shot_id)
    return rc3_storyboard.scene_neighbours(direction, shot_id)[1]


def chains(direction: dict[str, Any] | None, shot_ids: list[str]) -> list[list[str]]:
    """The storyboard's shots in the order they are drawn, one list per chain (a scene, or scenes that go on in one
    place). With sequential keyframes off, every shot is its own chain."""
    if not get_settings().rc3_sequential_keyframes_enabled:
        return [[s] for s in shot_ids]
    known, placed, out = set(shot_ids), set(), []
    followed = {after(direction, s) for s in shot_ids}
    for start in [*(s for s in shot_ids if s not in followed), *shot_ids]:
        chain, shot_id = [], start
        while shot_id and shot_id in known and shot_id not in placed:
            placed.add(shot_id)
            chain.append(shot_id)
            shot_id = after(direction, shot_id)
        if chain:
            out.append(chain)
    return out


def follower(direction: dict[str, Any] | None, shot_id: str, redraw: bool) -> str | None:
    """The shot a chain goes on to. "Redraw from here" stays in its scene: the button names that scene's last shot."""
    return rc3_storyboard.scene_neighbours(direction, shot_id)[1] if redraw else after(direction, shot_id)


def takes(frame: dict[str, Any] | None, redraw: bool) -> bool:
    """Whether a chain that reaches this frame draws it: a shot a person started that waits its turn, and for a redraw
    chain one that has a picture. Nobody asked for any other: an undrawn shot, or one its facts hold."""
    frame = frame or {}
    if frame.get("status") == "queued" and frame.get("waitingFor") == PREVIOUS_SHOT:
        return True
    return redraw and bool(frame.get("imageKey")) and frame.get("waitingFor") != FACTS


def pictures_ahead(direction: dict[str, Any] | None, frames: dict[str, dict[str, Any]], shot_id: str, redraw: bool
                   ) -> list[str]:
    """The shots a chain at ``shot_id`` will still draw after it, as the frames are now."""
    return [s for s in path(direction, shot_id, redraw) if takes(frames.get(s), redraw)]


def path(direction: dict[str, Any] | None, shot_id: str, redraw: bool) -> list[str]:
    """Every shot a chain at ``shot_id`` will come to, drawn by it or not."""
    out, seen = [], {shot_id}
    while (shot_id := follower(direction, shot_id, redraw)) and shot_id not in seen:
        seen.add(shot_id)
        out.append(shot_id)
    return out


async def redraw_count(runs: Any, project_id: str, run_id: str, direction_id: str, storyboard_id: str, shot_id: str) -> int:
    """How many pictures "redraw from here" asks for: this shot and every later one its chain will draw."""
    direction = (await runs.get_direction(project_id, run_id, direction_id) or {}).get("direction")
    frames = {f["shotId"]: f for f in await runs.list_frames(project_id, run_id, direction_id, storyboard_id)}
    return 1 + len(pictures_ahead(direction, frames, shot_id, redraw=True))


async def live_job(queue: Any, frame: dict[str, Any]) -> Any:
    """The job at work on this frame now, or None (its job is missing, finished or lost). A drawn frame counts too while
    its job still checks the picture: the check may redraw it, and the chain goes on from there only after it."""
    if not frame.get("jobId") or frame.get("status") not in (*JobQueueService.LIVE_FRAME, "done"):
        return None
    job = await queue.get_job(frame["jobId"])
    return job if job is not None and JobQueueService.job_is_live(_job_dict(job)) else None


def _job_dict(job: Any) -> dict[str, Any]:
    status = getattr(job, "status", None)
    return {"status": getattr(status, "value", status), "created_at": getattr(job, "created_at", None),
            "updated_at": getattr(job, "updated_at", None)}


async def _busy(queue: Any, direction: dict[str, Any], shot_ids: list[str], frames: dict[str, dict[str, Any]]
                ) -> tuple[set[str], set[str]]:
    """``(shots being drawn or waiting their turn, shots a chain at work now is at or will come to)``. A shot drawn on its
    own (a single redraw) leads a chain nowhere; the chain before it passes over it."""
    held = [s for s in shot_ids if (frames.get(s) or {}).get("jobId")]
    jobs = dict(zip(held, await asyncio.gather(*(live_job(queue, frames[s]) for s in held)), strict=True))
    busy, reached = set(), set()
    for shot_id, job in jobs.items():
        if job is None:
            continue
        if frames[shot_id].get("status") in JobQueueService.LIVE_FRAME:
            busy.add(shot_id)
        if getattr(job, "rc3_chain", False):
            reached |= {shot_id, *path(direction, shot_id, bool(getattr(job, "rc3_chain_redraw", False)))}
    busy |= {s for s in reached if (frames.get(s) or {}).get("status") == "queued"
             and frames[s].get("waitingFor") == PREVIOUS_SHOT}
    return busy, reached


async def enqueue_or_end(queue: Any, runs: Any, ids: tuple[str, str, str, str], shot_id: str, job_id: str,
                         enqueue: Callable[[str], Awaitable[None]]) -> Exception | None:
    """Hand a created job to the workers. When that fails nobody will ever run it, so it is ended and the shot is free
    again: a shot with a picture goes back to showing it, another is failed with the reason. Returns the error. A queue
    can take a message and still answer with an error; a job a worker has taken is at work, so it is left alone."""
    try:
        await enqueue(job_id)
        return None
    except Exception as exc:  # noqa: BLE001 - reported on the shot and to the caller
        logger.exception(f"[RC3-KEYFRAMES] could not queue the job of {shot_id}")
        reason = str(exc)
        if not await queue.end_unstarted_job(job_id, f"Could not be queued: {reason}"):
            logger.info(f"[RC3-KEYFRAMES] the job of {shot_id} was taken although the queue answered with an error")
            return None

        def ended(frame: dict[str, Any] | None) -> dict[str, Any] | None:
            if (frame or {}).get("jobId") != job_id:
                return None
            return ({"status": "done", "error": None} if (frame or {}).get("imageKey") else
                    {"status": "failed", "error": f"Could not queue the frame job: {reason}"})

        await runs.transact_frame(*ids, shot_id, ended)
        return exc


# --- readiness --------------------------------------------------------------------------------------------------------------


def max_auto_redraws() -> int:
    """The most automatic redraws one draw can lead to with the checks that are on (each is one more picture)."""
    from app.workers.handlers import rc4_visual_facts_check

    settings = get_settings()
    if rc4_visual_facts_check.enabled():
        return max(0, int(settings.rc4_visual_facts_max_redraws))
    checks = settings.rc3_visual_qa_enabled and settings.rc3_scene_graph_enabled
    return 1 if checks and (settings.rc3_visual_qa_redraw_kinds or "").strip() else 0


def _reasons(record: dict[str, Any] | None, refusal: Rc3StoryboardRefused | None) -> list[dict[str, Any]]:
    """Why a shot is held: the fact tasks (what to fix, and in which step), and a rule about the shot itself."""
    out: list[dict[str, Any]] = []
    if record is not None and record["status"] != gate.PASS:
        shot_id = record["shotId"]
        out += [t for t in gate.tasks({shot_id: record["findings"]}) if t["level"] == gate.HOLD]
    if refusal is not None:
        out.append({"code": refusal.reason, "message": str(refusal)})
    return out


async def _load(queue: Any, runs: Any, ids: tuple[str, str, str, str]) -> dict[str, Any]:
    """Everything the readiness of a storyboard is decided from, as it is now."""
    project_id, run_id, direction_id, storyboard_id = ids
    run, direction, storyboard = await storyboard_to_draw(runs, *ids)
    boards = storyboard["storyboard"].get("frames") or []
    order = {s.get("shot_id"): i for i, s in enumerate((direction.get("direction") or {}).get("shots") or [])}
    shot_ids = [f["shot_id"] for f in boards if f.get("shot_id") in order]
    frames = {f["shotId"]: f for f in await runs.list_frames(project_id, run_id, direction_id, storyboard_id)}
    busy, reached = await _busy(queue, direction.get("direction"), shot_ids, frames)
    open_ids = {s for s in shot_ids if s not in busy and not (frames.get(s) or {}).get("imageKey")}
    facts = (await fact_shots(runs, project_id, run_id, direction, storyboard, open_ids)
             if open_ids and (get_settings().rc4_fact_gate_enabled or cast_gate_service.enabled()) else {})
    made_from = await cast_gate_service.prompt_sources(runs, project_id, run_id, direction, storyboard,
                                                       {f["shot_id"]: f for f in boards if f.get("shot_id") in order})
    shots = []
    for shot_id in shot_ids:
        reasons: list[dict[str, Any]] = []
        if shot_id in busy:
            state = DRAWING
        elif shot_id not in open_ids:
            state = DRAWN
        else:
            reasons = _reasons(facts.get(shot_id), shot_refusal(run, direction, storyboard, shot_id))
            state = HELD if reasons else READY
        frame = frames.get(shot_id) or {}
        # The frame still says it is being drawn, for a job that is gone: the page must not wait for it.
        lost = state != DRAWING and frame.get("status") in JobQueueService.LIVE_FRAME and frame.get("jobId")
        shots.append({"shotId": shot_id, "order": order[shot_id], "state": state, "reasons": reasons,
                      **({"lostJobId": frame["jobId"]} if lost else {}),
                      **({"sources": made_from[shot_id]["items"]} if shot_id in made_from else {})})
    return {"direction": direction.get("direction"), "shot_ids": shot_ids, "frames": frames, "facts": facts,
            "reached": reached, "readiness": _summary(storyboard, shots)}


def _summary(storyboard: dict[str, Any], shots: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {state: sum(1 for s in shots if s["state"] == state) for state in (READY, HELD, DRAWN, DRAWING)}
    redraws, frame_usd = max_auto_redraws(), picture_price.frame_usd()
    return {
        "storyboardDigest": storyboard.get("storyboardDigest"),
        "shots": shots,
        "counts": counts,
        "frameUsd": frame_usd,
        "estimateUsd": round(frame_usd * counts[READY], 4),
        "maxAutoRedraws": redraws,
        "autoRedrawsUsd": round(frame_usd * counts[READY] * redraws, 4),
    }


async def readiness(queue: Any, runs: Any, project_id: str, run_id: str, direction_id: str,
                    storyboard_id: str) -> dict[str, Any]:
    """Each shot's state now, and the price of drawing the ready ones. Reads only; raises ``Rc3StoryboardRefused`` when
    the storyboard itself cannot be drawn from (stale, or not ready)."""
    return (await _load(queue, runs, (project_id, run_id, direction_id, storyboard_id)))["readiness"]


# --- starting ----------------------------------------------------------------------------------------------------------------


async def start(queue: Any, runs: Any, user_id: str, project_id: str, run_id: str, direction_id: str, storyboard_id: str,
                digest: str | None, confirmed: list[str], *, pay: Callable[[int], Awaitable[None]],
                enqueue: Callable[[str], Awaitable[None]]) -> dict[str, Any]:
    """Draw the confirmed shots. Raises ``ReadinessChanged`` when the storyboard's text changed, or a confirmed shot is
    now held or gone; ``pay`` (the spend gate, for the number of pictures asked for) runs after that and before anything
    is written. A confirmed shot that is drawn or being drawn already is left alone (``skipped``), so starting twice
    draws once. Returns the shots started (``queued``, and ``waiting`` for their turn), ``skipped`` and ``failed``."""
    ids = (project_id, run_id, direction_id, storyboard_id)
    now = await _load(queue, runs, ids)
    states = {s["shotId"]: s["state"] for s in now["readiness"]["shots"]}
    asked = set(confirmed)
    if now["readiness"]["storyboardDigest"] != digest:
        raise ReadinessChanged("The storyboard changed since you looked. Check the shots and confirm again.",
                               now["readiness"])
    lost = sorted(s for s in asked if states.get(s) not in (READY, DRAWN, DRAWING))
    if lost:
        raise ReadinessChanged(f"Not ready any more: {', '.join(lost)}. Check the shots and confirm again.",
                               now["readiness"])
    to_draw = [s for s in now["shot_ids"] if s in asked and states[s] == READY]
    result = {"queued": [], "waiting": [], "skipped": [s for s in now["shot_ids"] if s in asked and s not in to_draw],
              "failed": []}
    if not to_draw:
        return result
    await pay(len(to_draw))

    for shot_id, record in now["facts"].items():
        if states.get(shot_id) == HELD and record["status"] != gate.PASS:
            await hold(runs, ids, shot_id, _order(now, shot_id), record, _ended(now, shot_id))
    draw = _Draw(queue, runs, user_id, ids, now, enqueue, result)
    for chain in chains(now["direction"], now["shot_ids"]):
        await draw.chain(chain, [s for s in chain if s in to_draw])
    return result


def _order(now: dict[str, Any], shot_id: str) -> int:
    return next(s["order"] for s in now["readiness"]["shots"] if s["shotId"] == shot_id)


def _ended(now: dict[str, Any], shot_id: str) -> str | None:
    """The job on a shot that may be drawn: it is missing or finished (else the shot would be ``drawing``)."""
    return (now["frames"].get(shot_id) or {}).get("jobId")


def _free(frame: dict[str, Any] | None, ended: str | None = None) -> bool:
    """Nothing to lose by marking this frame: no picture, and no job on it. ``ended``: the job it was seen on, known to
    be missing or finished; any other job is a new one."""
    frame = frame or {}
    job_id = frame.get("jobId")
    live = frame.get("status") in JobQueueService.LIVE_FRAME and job_id and job_id != ended
    return not frame.get("imageKey") and not live


async def hold(runs: Any, ids: tuple[str, str, str, str], shot_id: str, order: int, record: dict[str, Any] | None,
               ended: str | None = None) -> None:
    """Mark a shot held by its facts: it waits for them, on no job. A shot with a picture or a job is left as it is."""
    fields = {"order": order, "status": "queued", "waitingFor": FACTS, "jobId": None, "error": None,
              **({"factGate": {k: v for k, v in record.items() if k != "shotId"}} if record else {})}
    await runs.transact_frame(*ids, shot_id, lambda frame: fields if _free(frame, ended) else None)


async def refuse_waiting(runs: Any, ids: tuple[str, str, str, str], shot_id: str, error: str, ended: str | None) -> None:
    """A waiting shot that cannot be drawn says why. One with a picture, or a job of its own, is left as it is."""
    fields = {"status": "failed", "waitingFor": None, "error": error}
    await runs.transact_frame(*ids, shot_id, lambda frame: fields if _free(frame, ended) else None)


class _Draw:
    """One start's drawing of its confirmed shots, chain by chain."""

    def __init__(self, queue: Any, runs: Any, user_id: str, ids: tuple[str, str, str, str], now: dict[str, Any],
                 enqueue: Callable[[str], Awaitable[None]], result: dict[str, list[str]]):
        self.queue, self.runs, self.user_id, self.ids, self.now = queue, runs, user_id, ids, now
        self.enqueue, self.result = enqueue, result
        self.sequential = bool(get_settings().rc3_sequential_keyframes_enabled)

    async def chain(self, chain: list[str], mine: list[str]) -> None:
        """The first confirmed shot is queued and the ones after it wait for their turn, or all wait behind a shot of
        the chain that is being drawn. The waiting ones are marked first, so a quick first draw finds them."""
        if not mine:
            return
        carried = mine[0] in self.now["reached"]
        for shot_id in mine if carried else mine[1:]:
            await self._wait(shot_id)
        for shot_id in mine:
            # Carried: somebody's chain reaches them, unless it ended before they were marked. Else the first is queued,
            # and the next one when the first could not be: a shot that fails, or was drawn meanwhile, stalls nobody.
            if carried and await self._carried(shot_id):
                continue
            carried = True
            if await self._queue(shot_id) == "queued":
                return

    async def _wait(self, shot_id: str) -> None:
        fields = {"order": _order(self.now, shot_id), "status": "queued", "waitingFor": PREVIOUS_SHOT, "jobId": None,
                  "error": None}
        marked = await self.runs.transact_frame(*self.ids, shot_id, self._mark(shot_id, fields))
        self._record(shot_id, "waiting" if marked else "skipped")

    def _record(self, shot_id: str, outcome: str) -> None:
        for shots in self.result.values():
            if shot_id in shots:
                shots.remove(shot_id)
        self.result[outcome].append(shot_id)

    def _mark(self, shot_id: str, fields: dict[str, Any]) -> Callable[[dict[str, Any] | None], dict[str, Any] | None]:
        ended = _ended(self.now, shot_id)
        return lambda frame: fields if _free(frame, ended) else None

    async def _carried(self, shot_id: str) -> bool:
        frames = {f["shotId"]: f for f in await self.runs.list_frames(*self.ids)}
        _busy_now, reached = await _busy(self.queue, self.now["direction"], self.now["shot_ids"], frames)
        return shot_id in reached

    async def _queue(self, shot_id: str) -> str:
        """``queued``, ``skipped`` (somebody else drew or is drawing it) or ``failed`` (shown on the shot)."""
        outcome = "queued"
        try:
            job = await self.queue.create_rc3_frame_job(
                Rc3FrameJobSubmitRequest(
                    project_id=self.ids[0], run_id=self.ids[1], direction_id=self.ids[2], storyboard_id=self.ids[3],
                    shot_id=shot_id, chain=self.sequential, only_undrawn=True),
                self.user_id)
        except Rc3StoryboardRefused as refused:
            if refused.reason in ("frame_drawing", "frame_drawn"):
                outcome = "skipped"
            else:
                outcome = await self._failed(shot_id, refused)
        except Exception as exc:  # noqa: BLE001 - shown on the shot; the others are still drawn
            logger.exception(f"[RC3-KEYFRAMES] could not create the job of {shot_id}")
            outcome = await self._failed(shot_id, exc)
        else:
            if await enqueue_or_end(self.queue, self.runs, self.ids, shot_id, job.id, self.enqueue) is not None:
                outcome = "failed"
        self._record(shot_id, outcome)
        return outcome

    async def _failed(self, shot_id: str, error: Exception) -> str:
        fields = {"order": _order(self.now, shot_id), "status": "failed", "waitingFor": None, "jobId": None,
                  "error": f"Could not queue the frame job: {error}"}
        await self.runs.transact_frame(*self.ids, shot_id, self._mark(shot_id, fields))
        return "failed"
