"""Slice 1 (fact status and the pre-generation gate, ``app.core.rc4_fact_gate``): the reads behind it, behind
``rc4_fact_gate_enabled`` (the handlers call it only with the switch on).

Every read here is a store read or a pure walk; nothing is paid for. The Step 3 package comes through C-07's one way to
it (``rc4_render_pins.package_for``: the Step 3 access gate first), once per job. The shot spec and the hand-off facts
are the stamped graph's own readers; one that cannot be read leaves the shot unreadable, which holds it (fail closed:
what cannot be shown approved is not drawn).
"""

from __future__ import annotations

import logging
from typing import Any

from app.core import rc3_handoff_carry, rc3_shot_spec, rc3_step3_approvers
from app.core import rc4_fact_gate as gate
from app.services import rc4_render_pins

logger = logging.getLogger(__name__)


async def package(runs: Any, project_id: str, run_id: str) -> tuple[dict[str, Any] | None, Any]:
    """``(the Step 3 package, why there is none)``. Never raises."""
    try:
        return await rc4_render_pins.package_for(runs, project_id, run_id)
    except Exception:  # noqa: BLE001 - no package: every shot is held as unreadable
        logger.warning(f"[RC4-FACT-GATE] the Step 3 package of run {run_id} could not be read", exc_info=True)
        return None, "READ_FAILED"


def shot(direction_doc: dict[str, Any], shot_id: str, *, built: dict[str, Any] | None, refused: Any,
         sources: dict[str, Any] | None, frame: dict[str, Any] | None, keyframe_fixes: bool,
         earlier: dict[str, Any] | None = None) -> dict[str, Any]:
    """The gate's record for one shot (``rc4_fact_gate.check_shot``), from the stamped graph's readers."""
    try:
        spec = rc3_shot_spec.build(direction_doc, shot_id, set())
        facts = rc3_handoff_carry.facts_for_shot(direction_doc, shot_id, first_frame=keyframe_fixes, partners=True)
    except Exception:  # noqa: BLE001 - an unreadable scene: held as unreadable
        logger.warning(f"[RC4-FACT-GATE] the staged scene of {shot_id} could not be read", exc_info=True)
        spec, facts = None, None
    try:
        door = gate.door_conflicts(direction_doc, shot_id, frame, keyframe_fixes) if spec and facts is not None else []
    except Exception:  # noqa: BLE001 - the door check is CD-109's; a failure is recorded, never a pass
        logger.warning(f"[RC4-FACT-GATE] the door check of {shot_id} failed", exc_info=True)
        spec, facts, door = None, None, []
    return gate.check_shot(direction_doc, shot_id, spec=spec, facts=facts, package=built, package_refused=refused,
                           sources=sources, approvers=rc3_step3_approvers.configured(), frame=frame, door=door,
                           earlier=earlier)


def storyboard_shots(direction_doc: dict[str, Any], *, built: dict[str, Any] | None, refused: Any,
                     sources: dict[str, Any] | None, frames: list[dict[str, Any]] | None,
                     keyframe_fixes: bool) -> dict[str, Any]:
    """The storyboard's ``factGate`` record: every shot of the Direction, against 05's frame when ``frames`` is given
    (after 05), else against the Direction alone (before 05). Never raises: a failure is a hold of every shot."""
    by_frame = {f.get("shot_id"): f for f in frames or [] if isinstance(f, dict)}
    # Review L9: the facts read as the keyframe reads them (inside S2-A's context, as ``process_rc3_frame`` sets it).
    from app.config import get_settings
    from app.core import rc3_step5_request_fixes as fixes

    try:
        with fixes.applied(fixes.enabled(get_settings())):
            fixes.prime(direction_doc)
            return _storyboard_shots(direction_doc, by_frame, built=built, refused=refused, sources=sources,
                                     keyframe_fixes=keyframe_fixes)
    except Exception:  # noqa: BLE001 - review L9: a failed gate holds every shot; it never discards 05's paid reply
        logger.warning("[RC4-FACT-GATE] the storyboard gate failed; every shot is held", exc_info=True)
        ids = [s.get("shot_id") for s in ((direction_doc or {}).get("direction") or {}).get("shots") or []
               if isinstance(s, dict) and s.get("shot_id")] or ["*"]
        failed = gate._finding(gate.SOURCE_UNAVAILABLE, "step4", gate.GATE_FAILED,
                               "The fact check could not run on this storyboard, so nothing in it is shown approved.")
        return gate.episode({shot_id: {"status": gate.HELD, "findings": [failed], "versions": {}} for shot_id in ids})


def _storyboard_shots(direction_doc: dict[str, Any], by_frame: dict[Any, dict[str, Any]], *, built: Any, refused: Any,
                      sources: dict[str, Any] | None, keyframe_fixes: bool) -> dict[str, Any]:
    ids = [s.get("shot_id") for s in (direction_doc.get("direction") or {}).get("shots") or []
           if isinstance(s, dict) and s.get("shot_id")]
    return gate.episode({shot_id: shot(direction_doc, shot_id, built=built, refused=refused, sources=sources,
                                       frame=by_frame.get(shot_id), keyframe_fixes=keyframe_fixes)
                         for shot_id in ids})
