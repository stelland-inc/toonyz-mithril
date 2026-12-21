"""C-06 (S3-205): the reads behind a keyframe's or clip's approved look text (``app.core.rc4_approved_look``), behind
``rc4_approved_look_text_enabled`` (the handlers ask only with it on, and only where a LOOK block is built: the scene
graph's staging with the sheet look).

**The package (K-3, A-19).** Read through the render's one way to it, C-07's ``rc4_render_pins.package_for``: the shared
Step 3 gate first (``rc3_step3_access``: the Step 3 records switch with the foundation switch, the server's opt-in list,
never the frozen evidence project), before anything is read; then the package's entry point with no settings argument
(A19-D7, RR1-I1, RR1-I2). This module makes no store and names no store read of its own.

**The hidden-face constraints** are read here, once per draw, from the identity records (the same source C-01 reads).
They cannot be read: no approved look is used (``identity_unreadable``), so a hidden face never gets face words.

**Fail open.** Nothing here raises to a handler. A refusal, a read or a build that fails: every character keeps today's
line, and the record says why (``refused``). Logged once per draw, with no record content.

**CC-5 (``rc4_trait_classes_enabled``).** With it on, every look found is marked ``classed``: its LOOK line says the
person's identity (anchors, then this age's state anchors) on one line and what they wear on the next. Off, the looks
and every line are byte-identical.

**What it costs once switched on.** Per keyframe and per clip with a LOOK block: the run, its stored text, one read-only
store transaction (the package) and the identity records. With C-07 on too, the package is built once for each. Part of
the activation check.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from app.config import get_settings
from app.core import rc3_frame_prompt, rc3_identity, rc3_scene_graph
from app.core import rc4_approved_look as looks_core
from app.services import rc4_identity_records, rc4_render_pins

logger = logging.getLogger(__name__)


async def looks_for_shot(runs: Any, project_id: str, run_id: str, direction_doc: Any, shot_id: str, *,
                         job_id: str) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """``(looks by entity ID, record)`` for the characters of the shot's scene: the usable approved looks (empty when
    there are none) and the ``approvedLook`` record (without its ``sent``). Never raises."""
    built, refused = await rc4_render_pins.package_for(runs, project_id, run_id)
    if built is None:
        return {}, looks_core.record(job_id=job_id, refused=refused)
    try:
        hidden = rc3_identity.face_hidden_ids(await rc4_identity_records.read(runs, project_id))
    except Exception:  # noqa: BLE001 - who hides a face is not known: no approved look is used
        logger.warning(f"[RC4-LOOK] the identity records of shot {shot_id} could not be read", exc_info=True)
        return {}, looks_core.record(job_id=job_id, refused=looks_core.IDENTITY_UNREADABLE)
    try:
        names = rc3_scene_graph.names_for_shot(direction_doc, shot_id)
        found, sources, fallback = looks_core.looks_of(built, list(names), looks_core.scene_of(direction_doc, shot_id),
                                                       hidden)
    except Exception:  # noqa: BLE001 - looks that cannot be made leave the draw as today
        logger.warning(f"[RC4-LOOK] the approved looks of shot {shot_id} could not be made", exc_info=True)
        return {}, looks_core.record(job_id=job_id, refused=looks_core.BUILD_FAILED)
    if get_settings().rc4_trait_classes_enabled is True:
        # CC-5: each look is said in two lines, identity and what it wears (``rc4_approved_look.body``); off, as before.
        found = {entity: looks_core.classed(look) for entity, look in found.items()}
    return found, looks_core.record(job_id=job_id, sources=sources, fallback=fallback)


async def outfit_changes(runs: Any, project_id: str, run_id: str, direction_doc: Any, shot_id: str,
                         visible: list[dict[str, Any]], *, job_id: str) -> set[str]:
    """The people in frame whose picture does not show their outfit: staging dressed them in another one. With the place
    plan on, an outfit said in the words of their approved card is the one their picture wears ("she got dressed" had
    hidden Narin's picture, and her jeans were drawn brown). Otherwise, as before."""
    changed = {c["entityId"] for c in visible if (c.get("outfit") or {}).get("source") == "event"}
    if not changed or not get_settings().rc3_place_plan_enabled:
        return changed
    looks, _ = await looks_for_shot(runs, project_id, run_id, direction_doc, shot_id, job_id=job_id)
    same = {c["entityId"] for c in visible if c["entityId"] in changed and c["entityId"] in looks
            and rc3_frame_prompt.outfit_shown((c.get("outfit") or {}).get("label"),
                                              looks_core.worn(looks[c["entityId"]]))}
    return changed - same


def block(looks: dict[str, dict[str, Any]], with_looks: Callable[[], str | None],
          today: Callable[[], str | None]) -> tuple[str | None, list[str]]:
    """``(the LOOK block, the IDs whose approved words it carries)``. ``with_looks`` builds it with the approved looks,
    ``today`` as today. Without looks, or when ``with_looks`` raises, it is today's block (which raises as today does)."""
    if not looks:
        return today(), []
    try:
        built = with_looks()
    except Exception:  # noqa: BLE001 - the block as today
        logger.warning("[RC4-LOOK] the LOOK block with the approved looks could not be built", exc_info=True)
        return today(), []
    return built, looks_core.sent_ids(built, looks)


def for_draw(found: dict[str, Any], sent: list[str]) -> dict[str, Any]:
    """The ``approvedLook`` record of one draw, with the IDs whose approved words it was sent (a keyframe adds the
    picture it drew, ``imageKey``, once it has one)."""
    return {**found, "sent": list(sent)}
