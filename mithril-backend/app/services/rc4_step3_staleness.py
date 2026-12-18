"""CC-3 (character consistency audit 2026-12-11, gaps G-03 and G-15): a Direction whose approved Step 3 records changed
feeds nothing, behind ``rc4_step3_staleness_enabled`` (off by default, in no profile).

**Why.** A character re-approved after Direction left everything made from the old version "current": the Direction
could still be approved, and its storyboard, frames, video plan, clips and cut went on, while keyframes and clips read
the newest approved look (C-06). Old staging and new looks were mixed with no signal (the 9 Dec audit's S3-G2), and the
package's ``records_changed_since`` had no caller.

**What it compares.** The package the Direction stored when it was made (E-03, ``rc3_direction_step3``) against one built
now through C-07's gated reader (``rc4_render_pins.package_for``), with E-04c's comparison
(``rc4_render_pins.compare_direction_package``), which also covers a Direction made while the planning switch was off
(``any_stored``). Only the records of this episode count (the package's ``changed_records``): a record no shot of
the episode links to never makes it stale.

**Fail open on "unknown", closed on "changed".** ``changed`` refuses (``STEP3_CHANGED``). ``current`` and ``unknown``
(no stored package, the records switch off or the project not opted in, a text or store read that fails) refuse
nothing, as before: this switch adds a refusal, never a new way to fail.

**Where it applies** (callers): Direction approval (``api/routes/rc3_approvals.py``), the storyboard, frame (draw,
auto-redraw, restore), video-plan and clip (render, chain and re-voice) creators and the cut creator
(``services/firestore.py``), and the carry-over of frames and clips across Directions (``workers/handlers/rc3_calls.py``,
``same_records``).

**In the worker too** (Phase B review M-4, ``worker_refusal``): a storyboard, frame, video-plan or clip job (render, chain
and re-voice) asks again when it runs, before anything is paid for, so a job queued before a re-approval no longer sends
the new looks, voices and labels under the old staging. It asks with a fresh build (no kept verdict), which is the job's
own build: with this switch on the job's one-package memo is open (``rc4_cast_context.job_scope``), so every later reader
of the job sees the records it was checked against. The refusal fails the job with ``STEP3_CHANGED`` before any paid
call.

Off: no read, no write, no change in any response. Pure but for the reads named above.
"""

from __future__ import annotations

import copy
import logging
import time
from typing import Any

from app.config import get_settings
from app.services import rc3_direction_step3, rc4_render_pins

logger = logging.getLogger(__name__)

# The refusal's reason (route: 409).
STEP3_CHANGED = "step3_changed"
# At most this many script IDs are named in a message.
MOST_NAMED = 12


def enabled(settings: Any = None) -> bool:
    """Whether the switch is on (the server's settings unless given)."""
    return bool(getattr(settings if settings is not None else get_settings(), "rc4_step3_staleness_enabled", False))


# Review M-1: one storyboard queues one frame job per shot, and each creator asks. A verdict is kept this long for the same
# Direction and the same stored package, so a storyboard pays for one package build, not one per shot. A record approved
# inside the window is seen by the next ask after it (an accepted window of seconds; the Direction's own approval and
# every later job ask again).
VERDICT_SECONDS = 20.0
_VERDICTS: dict[tuple[str, str, str, str], tuple[float, dict[str, Any]]] = {}
_STORED = ("STORED", "TOO_LARGE")  # as E-03 writes a built package (``rc3_direction_generation.STEP3_STORED``...)


def _unknown(reason: Any) -> dict[str, Any]:
    return {"status": rc4_render_pins.UNKNOWN, "changed": [], "ids": [], "reason": reason, "more": 0}


async def direction_status(runs: Any, project_id: str, run_id: str, direction_id: str,
                           direction_doc: dict[str, Any] | None, *, fresh: bool = False) -> dict[str, Any] | None:
    """E-04c's record (``status`` current / changed / unknown, ``changed`` record keys, ``ids`` script IDs) for the
    Direction ``direction_id`` against the approved records as they are now; None with the switch off (nothing read).
    Never raises: anything that cannot be read or compared is ``unknown``.

    The cheap read first (review M-1): a Direction that stored no built package (made with the records switch off, or its
    build failed) is ``unknown`` without building one now. ``fresh`` (the worker, Phase B review M-4): no kept verdict is
    used; the comparison is with the package built now (inside a job, the job's own build)."""
    if not enabled():
        return None
    try:
        stored = await rc3_direction_step3.get_package(project_id, run_id, direction_id)
        if not isinstance(stored, dict) or stored.get("status") not in _STORED or not isinstance(stored.get("digest"), str):
            return _unknown(rc4_render_pins.NOT_BUILT if isinstance(stored, dict) else rc4_render_pins.MISSING)
        key = (project_id, run_id, direction_id, stored["digest"])
        now = time.monotonic()
        kept = _VERDICTS.get(key)
        if kept is not None and now - kept[0] < VERDICT_SECONDS and not fresh:
            return copy.deepcopy(kept[1])
        built, why = await rc4_render_pins.package_for(runs, project_id, run_id)
        if built is None:
            return _unknown(why)
        run = await runs.get_run(project_id, run_id) or {}
        record = rc4_render_pins.compare_direction_package(stored, built, run, direction_doc or {}, any_stored=True)
        # Phase review L-d: verdicts past their window are dropped, so the cache stays as small as the live window.
        for old in [k for k, (at, _r) in _VERDICTS.items() if now - at >= VERDICT_SECONDS]:
            _VERDICTS.pop(old, None)
        _VERDICTS[key] = (now, copy.deepcopy(record))
        return record
    except Exception:  # noqa: BLE001 - not known to be stale: refuse nothing (the comparison itself never raises)
        logger.warning(f"[RC4-STALE] the Step 3 records of direction {direction_id} could not be compared",
                       exc_info=True)
        return _unknown(rc4_render_pins.STORED_READ_FAILED)


async def worker_refusal(runs: Any, project_id: str, run_id: str, direction_id: str,
                         direction_doc: dict[str, Any] | None) -> str | None:
    """Phase B review M-4: a job's own check when it runs, before anything is paid for: the refusal's message when the
    Direction's approved records changed (compared with a fresh build, the job's own), else None (and None with the
    switch off: nothing read)."""
    from app.core import rc3_step3_access as access

    settings = get_settings()
    if not enabled(settings):
        return None
    if not access.enabled(settings) or not access.opted_in(project_id, settings):
        # The Step 3 package's gate is closed: no package can be built, so the answer is ``unknown`` (refuse nothing)
        # without reading the stored one; the job's reads are as with the switch off.
        return None
    names = changed_names(await direction_status(runs, project_id, run_id, direction_id, direction_doc, fresh=True))
    return None if names is None else message(names)


def changed_names(record: dict[str, Any] | None) -> list[str] | None:
    """The script IDs (else the record keys) a ``changed`` record names; None when it is not ``changed``."""
    if not isinstance(record, dict) or record.get("status") != rc4_render_pins.CHANGED:
        return None
    return list(record.get("ids") or record.get("changed") or [])


def http_detail(reason: str, text: str) -> Any:
    """A job route's refusal ``detail``: ``{code, message}`` for CC-3's refusal, so the page can say it in its own words
    in either language (Phase A review M-3); any other refusal's text, unchanged."""
    return {"code": STEP3_CHANGED, "message": text} if reason == STEP3_CHANGED else text


def message(names: list[str]) -> str:
    """The refusal's text."""
    shown = ", ".join(names[:MOST_NAMED]) + (f" and {len(names) - MOST_NAMED} more" if len(names) > MOST_NAMED else "")
    return ("An approved character or item in Step 3 changed after this direction was made"
            + (f": {shown}" if shown else "") + ". Make a new direction from the approved records.")


async def refusal(runs: Any, project_id: str, run_id: str, direction_id: str,
                  direction_doc: dict[str, Any] | None) -> str | None:
    """The refusal's message when the Direction's approved records changed, else None (and None with the switch off)."""
    names = changed_names(await direction_status(runs, project_id, run_id, direction_id, direction_doc))
    return None if names is None else message(names)


# ``stored_digest`` when the read itself failed (review M-2): never equal to a digest or to "stored none".
READ_FAILED = object()


async def stored_digest(project_id: str, run_id: str, direction_id: str) -> Any:
    """The digest of the package a Direction stored (E-03); None when it stored no built package; ``READ_FAILED`` when it
    cannot be read."""
    try:
        stored = await rc3_direction_step3.get_package(project_id, run_id, direction_id)
    except Exception:  # noqa: BLE001 - not readable
        logger.warning(f"[RC4-STALE] the stored package of direction {direction_id} could not be read", exc_info=True)
        return READ_FAILED
    if not isinstance(stored, dict) or stored.get("status") not in _STORED:
        return None
    digest = stored.get("digest")
    return digest if isinstance(digest, str) and digest else None


async def same_records(project_id: str, run_id: str, direction_id: str) -> Any:
    """The carry-over filter: an async predicate ``(other_direction_id) -> bool``, True when frames and clips of that
    Direction may be copied into ``direction_id``'s. With the switch off, every Direction may (as before).

    With it on, the Direction itself always may; another only when both stored a built package with the same digest, or
    neither stored one (records not in use for either, as before). A carry is a saving, never a need: when it is not
    known that both were built from the same approved records (a read that fails, one side with no package), nothing is
    copied and the shot is drawn (review M-2: the safe side here costs a draw; the unsafe side brings an old look back
    under a new Direction). The digest is strict: a Direction remade after only a script edit, with the same approved
    records, may also carry nothing (accepted: a redraw, never a wrong look)."""
    if not enabled():
        async def any_direction(_other: str) -> bool:
            return True
        return any_direction
    mine = await stored_digest(project_id, run_id, direction_id)
    seen: dict[str, Any] = {}

    async def same(other: str) -> bool:
        if other == direction_id:
            return True
        if mine is READ_FAILED:
            return False
        if other not in seen:
            seen[other] = await stored_digest(project_id, run_id, other)
        return seen[other] == mine  # READ_FAILED equals nothing but itself, and ``mine`` is not it here
    return same
