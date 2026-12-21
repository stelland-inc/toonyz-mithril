"""The first viewer's work (``app/core/rc4_first_viewer.py`` has the rules; Step 6 story audit, 2026-12-19, part 4).

Started only by a person, on one finished cut, after their yes to the cost. How it stands is kept in the cut's own
document (``firstViewer``), like Step 3's fills, not in a job:

- ``begin`` claims it in a transaction, so two presses, or two tabs, never pay twice. One left running by a process that
  stopped no longer counts after ``STUCK_AFTER_S``.
- What was paid for is kept: an earlier result stays on the cut until a new one takes its place, and when only the
  comparison failed, the next press compares the account it already has and does not buy the film's call again.
- ``run`` (the worker's task): makes a small copy of the film (ffmpeg), asks the viewer, who is sent the film alone, then
  has the account compared with the approved story. Both calls run on Gemini 4 Neon and are booked in the name of the
  person who asked. A failed look is kept as failed, with what the page says about it; nothing else changes.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import os
import shutil
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from app.core import rc4_first_viewer as core

logger = logging.getLogger(__name__)

FIELD = "firstViewer"
RUNNING, DONE, FAILED = "running", "done", "failed"
STUCK_AFTER_S = 900
MOST_LOOK_S = 780  # the work itself ends before a second press is let in

NOT_FINISHED, NO_STORY, NO_TIMELINE, TOO_LONG, ALREADY_RUNNING, NO_KEY = (
    "not_finished", "no_story", "no_timeline", "too_long", "already_running", "no_api_key")
MESSAGES = {
    NOT_FINISHED: "This video is not finished",
    NO_STORY: "The approved story of this video cannot be read",
    NO_TIMELINE: "This video was made before its shots were timed. Export it again",
    TOO_LONG: "This video is too long to be watched in one go",
    ALREADY_RUNNING: "The first viewer is watching already",
    NO_KEY: "The first viewer is not set up on this server",
}


class ViewerRefused(Exception):  # noqa: N818
    """The viewer was not started, or could not finish. ``code`` is the page's."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or MESSAGES.get(code, code))
        self.code = code


def ids_of(job: Any) -> tuple[str, ...]:
    """A cut's place: its project, run, direction, storyboard and plan, and its own id."""
    return (job.project_id, job.rc3_run_id or "", job.rc3_direction_id or "", job.rc3_storyboard_id or "",
            job.rc3_plan_id or "", job.id)


def is_running(look: Any, now: datetime | None = None) -> bool:
    if not isinstance(look, dict) or look.get("status") != RUNNING:
        return False
    try:
        started = datetime.fromisoformat(look["startedAt"])
    except (KeyError, TypeError, ValueError):
        return False
    return (now or datetime.now(UTC)) - started < timedelta(seconds=STUCK_AFTER_S)


async def read_for(runs: Any, job: Any) -> dict[str, Any]:
    """The cut, its film's timeline and the approved story it should tell. Raises ``ViewerRefused`` before anything is paid."""
    ids = ids_of(job)
    cut = await runs.get_cut(*ids) or {}
    if cut.get("status") != "completed" or not cut.get("videoKey"):
        raise ViewerRefused(NOT_FINISHED)
    film = core.timeline(cut, job.rc3_cut_clips)
    if not film:
        raise ViewerRefused(NO_TIMELINE)
    length = float(cut.get("durationSec") or film[-1]["end"])
    if core.copy_args("", "", length) is None:
        raise ViewerRefused(TOO_LONG)
    run, direction = await asyncio.gather(runs.get_run(*ids[:2]), runs.get_direction(*ids[:3]))
    approved = core.story(direction, (run or {}).get("script"), film)
    if not approved["scenes"]:
        raise ViewerRefused(NO_STORY)
    return {"cut": cut, "film": film, "length": length, "story": approved}


# --- one at a time ----------------------------------------------------------------------------------------------------


async def _change(runs: Any, ids: tuple[str, ...], make: Any) -> Any:
    """One transaction over the cut's ``firstViewer``: ``make(now)`` gives what it becomes, or None to leave it."""
    from google.cloud.firestore_v1.async_transaction import async_transactional

    ref = runs._cut_ref(*ids)

    @async_transactional
    async def change(transaction: Any) -> Any:
        snapshot = await ref.get(transaction=transaction)
        look = make((snapshot.to_dict() or {}).get(FIELD) if snapshot.exists else None)
        if look is not None:
            transaction.update(ref, {FIELD: look})  # the whole field: nothing of an earlier look stays in it
        return look

    return await change(runs.db.transaction())


async def begin(runs: Any, ids: tuple[str, ...], uid: str) -> dict[str, Any]:
    """Claim the cut's one look."""
    def claim(now: Any) -> dict[str, Any]:
        if is_running(now):
            raise ViewerRefused(ALREADY_RUNNING)
        before = now or {}
        return {"id": uuid.uuid4().hex, "status": RUNNING, "startedAt": datetime.now(UTC).isoformat(), "by": uid, "error": None,
                **{k: before[k] for k in ("result", "account") if before.get(k)}}

    return await _change(runs, ids, claim)


async def take(runs: Any, ids: tuple[str, ...], look_id: str, uid: str) -> dict[str, Any] | None:
    """The claimed look, marked as taken by the one task that does it; None when the task was delivered twice, or so late
    that the page has told the person it failed. Its time counts from here: it may have waited in the queue."""
    def mark(now: Any) -> dict[str, Any] | None:
        now = now or {}
        if (now.get("id"), now.get("status"), now.get("by")) != (look_id, RUNNING, uid) or now.get("takenAt") or not is_running(now):
            return None
        at = datetime.now(UTC).isoformat()
        return {**now, "takenAt": at, "startedAt": at}

    return await _change(runs, ids, mark)


async def note(runs: Any, ids: tuple[str, ...], look_id: str, fields: dict[str, Any]) -> None:
    """Write how a look stands, unless another one took its place meanwhile."""
    await _change(runs, ids, lambda now: {**now, **fields} if (now or {}).get("id") == look_id else None)


async def finish(runs: Any, ids: tuple[str, ...], look_id: str, fields: dict[str, Any]) -> None:
    await note(runs, ids, look_id, {**fields, "finishedAt": datetime.now(UTC).isoformat()})


# --- watching ---------------------------------------------------------------------------------------------------------


async def copy_of(video_key: str, length_sec: float) -> bytes:
    """The film as the viewer is sent it."""
    from app.core import rc3_visual_qa
    from app.services import s3
    from app.workers.handlers.rc3_cut_generation import (
        _ignore_progress,
        _read_file,
        _run_ffmpeg,
        _write_file,
    )

    folder = tempfile.mkdtemp(prefix="first-viewer-")
    try:
        source, target = os.path.join(folder, "film"), os.path.join(folder, "copy.mp4")
        await asyncio.to_thread(_write_file, source, await s3.download_binary_object(video_key))
        args = core.copy_args(source, target, length_sec)
        if args is None:
            raise ViewerRefused(TOO_LONG)
        await _run_ffmpeg(args, length_sec, _ignore_progress)
        if await asyncio.to_thread(os.path.getsize, target) > rc3_visual_qa.MAX_INLINE_BYTES:
            raise ViewerRefused(TOO_LONG)
        return await asyncio.to_thread(_read_file, target)
    finally:
        await asyncio.to_thread(shutil.rmtree, folder, True)


async def _look(runs: Any, ids: tuple[str, ...], look_id: str, uid: str, read: dict[str, Any],
                account: dict[str, Any] | None) -> dict[str, Any]:
    """The two paid calls. The first is sent the film and its length, and nothing of the story; it is not made when the
    cut still has the ``account`` of a look whose comparison failed."""
    from app.config import get_settings
    from app.core.model_routing import fixed_route
    from app.prompts import rc4_first_viewer as prompts
    from app.providers.llm import get_llm_provider
    from app.services.rc3_identity_assets import ledger_job
    from app.workers.handlers.rc3_calls import (
        CallRecorder,
        RunStoppedError,
        call_stage,
        output_language,
    )

    key = get_settings().gemini_api_key or ""
    if not key:
        raise ViewerRefused(NO_KEY)

    async def keep(_: dict[str, Any]) -> None:
        return None

    recorder = CallRecorder(f"rc3/{ids[0]}/{ids[1]}/first-viewer/{ids[5]}/{look_id}", keep,
                            job=ledger_job(look_id, uid, ids[0], kind=core.SPEND))
    language = await output_language(recorder)

    async def ask(template: Any, stage: str, task: str, payload: dict[str, Any], schema: dict[str, Any], validator: Any,
                  media: list[tuple[bytes, str]] | None = None, name: str | None = None) -> dict[str, Any]:
        route = fixed_route(task)
        return await call_stage(
            recorder, provider=get_llm_provider(route.provider), provider_id=route.provider, model=route.model, api_key=key,
            template=template, stage=stage, schema_name=stage, file_name=f"{name or stage}.json", payload=payload,
            schema=prompts.schema(schema), validator=validator, media=media, task=task)

    if not account or core.watch_errors(account, read["length"]):
        film = await copy_of(read["cut"]["videoKey"], read["length"])
        account = await ask(
            prompts.ACTIVE_RC4_FIRST_VIEWER_WATCH_PROMPT, core.WATCH_STAGE, "visual_qa_critical",
            core.watch_payload(read["length"], language), prompts.WATCH_SCHEMA,
            functools.partial(core.watch_errors, length_sec=read["length"]), [(film, "video/mp4")])
        await note(runs, ids, look_id, {"account": account})
    compare = functools.partial(
        ask, prompts.ACTIVE_RC4_FIRST_VIEWER_COMPARE_PROMPT, core.COMPARE_STAGE, "story_reasoning",
        core.compare_payload(read["story"], account, language), prompts.COMPARE_SCHEMA,
        functools.partial(core.compare_errors, approved=read["story"], length_sec=read["length"]))
    try:
        compared = await compare()
    except RunStoppedError:  # the film is watched and paid for: the small text call is asked once more
        compared = await compare(name=f"{core.COMPARE_STAGE}_2")
    return core.result(read["story"], read["film"], account, compared, read["length"])


async def run(runs: Any, job: Any, look_id: str, uid: str) -> dict[str, Any]:
    """One look, from its claim to its end. Never raises: how it ended is on the cut."""
    ids = ids_of(job)
    taken = await take(runs, ids, look_id, uid)
    if taken is None:
        return {"status": "skipped"}
    try:
        read = await read_for(runs, job)
        result = await asyncio.wait_for(_look(runs, ids, look_id, uid, read, taken.get("account")), timeout=MOST_LOOK_S)
        ended = {"status": DONE, "error": None, "result": result, "account": None}
    except ViewerRefused as err:
        logger.warning("[FIRST-VIEWER] %s: %s", job.id, err)
        ended = {"status": FAILED, "error": err.code}
    except Exception:  # noqa: BLE001 - the page is told it failed; the cut stands as it is
        logger.exception("[FIRST-VIEWER] %s: the look failed", job.id)
        ended = {"status": FAILED, "error": "failed"}
    await finish(runs, ids, look_id, ended)
    return {"status": ended["status"], "error": ended["error"]}
