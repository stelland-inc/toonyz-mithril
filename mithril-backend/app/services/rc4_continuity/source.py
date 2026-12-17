"""Where the narrative plan comes from: Stream B's store (``app/services/rc4_narrative/store.py``).

Read only when one of Stream C's switches is on. The read is fail-open: a missing store, a missing plan, an unreadable
one or a failed read all give ``None``, and the caller keeps today's behaviour. A plan never costs a paid direction.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


STORE_MODULE = "app.services.rc4_narrative.store"


async def _store_call(name: str, project_id: str, run_id: str) -> Any:
    """Call Stream B's ``name`` loader; None, with a warning, when the store module or the loader does not exist.

    Contract (Stream B): ``async load_narrative_plan(project_id, script_run_id) -> NarrativePlan | None`` and
    ``async load_beat_scenes(project_id, script_run_id) -> dict[str, list[str]] | None``. Only a missing store module
    itself is tolerated; any other import error (a module the store needs) is raised to ``load``, which logs it.
    """
    try:
        from app.services.rc4_narrative import store
    except ModuleNotFoundError as exc:
        if exc.name != STORE_MODULE:
            raise
        logger.warning(f"[RC4-CONTINUITY] {STORE_MODULE} is missing; no narrative plan for {project_id}/{run_id}")
        return None
    loader = getattr(store, name, None)
    if loader is None:
        logger.warning(f"[RC4-CONTINUITY] {STORE_MODULE}.{name} is missing; nothing read for {project_id}/{run_id}")
        return None
    return await loader(project_id, run_id)


async def load(project_id: str, run_id: str) -> tuple[Any, dict[str, list[str]] | None] | None:
    """``(plan, beat_scenes)`` for the run, or None without a usable plan.

    ``plan`` is a ``NarrativePlan``; ``beat_scenes`` is B's ``{plan beat id: [script scene id, ...]}`` mapping, or None
    when B has not stored one (the allocation then maps beats itself, see ``story.beat_scenes``).
    """
    try:
        plan = await _store_call("load_narrative_plan", project_id, run_id)
    except Exception:  # noqa: BLE001 - the plan is advice for Direction; a failed read keeps today's behaviour
        logger.warning(f"[RC4-CONTINUITY] narrative plan not read for {project_id}/{run_id}", exc_info=True)
        return None
    if plan is None:
        return None
    try:
        beat_scenes = await _store_call("load_beat_scenes", project_id, run_id)
    except Exception:  # noqa: BLE001 - the mapping is optional; the allocation maps by itself without it
        logger.warning(f"[RC4-CONTINUITY] beat scenes not read for {project_id}/{run_id}", exc_info=True)
        beat_scenes = None
    return plan, beat_scenes if isinstance(beat_scenes, dict) else None
