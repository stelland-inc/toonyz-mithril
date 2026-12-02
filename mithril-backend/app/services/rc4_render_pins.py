"""C-07 (S3-407A): the reads behind a keyframe's or clip's pins (``app.core.rc4_render_pins``), behind
``rc4_render_pins_enabled`` (the handlers ask only with it on).

**The package (K-3, A-19).** Read only through its entry point ``rc3_step3_package.build_for_episode``, never through the
store's ``read_for_package`` (A19-D7, RR1-I1), and with no ``settings`` argument, so the package reads the server's own
switch and opt-in list (RR1-I2). Its gate is asked first through the one shared rule (``rc3_step3_access``, the
package's and the K-2 routes'): the Step 3 records switch with the foundation switch (else ``OFF``), then the server's
opt-in list, never the frozen evidence project (else ``NOT_OPTED_IN``). A refusal reads nothing at all: not the run,
not its text, not the store. The package is then built for the run's script and the paragraphs of the run's stored
text, split by the run's own rule, as Direction cuts them.

**Fail open.** Nothing here raises to a handler and nothing changes a request. A refusal (the gate's, the package's
``SCRIPT`` / ``PARAGRAPHS``), a text that cannot be read, a read or a build that fails: the draw goes on as today and its
record says why it pinned nothing (``refused``). A clip that cannot check its keyframe's pins says so (``keyframe``).

**Reported, never acted on.** A clip checks the pins of the picture its keyframe holds now against the documents as they
are (``check``): what changed is recorded on the clip (``renderPins.keyframe.changed``) and logged. Nothing is redrawn,
refused or swapped: the clip is sent what it is sent today.

**What it costs once switched on.** Per keyframe and per clip: the run, its stored text, one read-only store transaction
of the episode's Step 3 records (the package); per clip also the sheet lists, the state sheets (when a state sheet was
pinned) and one crop cache document per pinned crop. Part of the activation check.
"""

from __future__ import annotations

import logging
from typing import Any

from app.config import get_settings
from app.core import rc3_scene_graph, rc3_script
from app.core import rc3_step3_access as access
from app.core import rc3_step3_package as package_module
from app.core import rc4_render_pins as pins
from app.services.s3 import download_text_object

logger = logging.getLogger(__name__)


def _store() -> Any:
    """The Step 3 store on the server's Firestore client, made when first asked (as the K-2 routes make theirs)."""
    from app.services import rc3_step3_store
    from app.services.firestore import get_db

    return rc3_step3_store.Rc3Step3Store(get_db())


async def _paragraphs(run: dict[str, Any]) -> list[dict[str, str]] | None:
    """The run's stored text, split by the run's own rule (Direction's cut), or None when it has none or it cannot be
    read."""
    key = (run.get("source") or {}).get("s3Key")
    if not key:
        return None
    try:
        text = await download_text_object(key)
    except Exception:  # noqa: BLE001 - no text: no package, the draw goes on
        logger.warning(f"[RC4-PINS] the run's text could not be read at {key}", exc_info=True)
        return None
    return rc3_script.split_paragraphs(text, rc3_script.paragraph_split_mode(run))


async def package_for(runs: Any, project_id: str, run_id: str) -> tuple[dict[str, Any] | None, str | None]:
    """``(package, None)``, or ``(None, why)`` when there is none to pin from. The gate is asked before anything is read."""
    settings = get_settings()
    if not access.enabled(settings):
        return None, package_module.OFF
    if not access.opted_in(project_id, settings):
        return None, package_module.NOT_OPTED_IN
    try:
        run = await runs.get_run(project_id, run_id) or {}
        paragraphs = await _paragraphs(run)
    except Exception:  # noqa: BLE001 - the run cannot be read: no package
        logger.warning(f"[RC4-PINS] the run {run_id} could not be read", exc_info=True)
        return None, pins.SOURCE_UNAVAILABLE
    if paragraphs is None:
        return None, pins.SOURCE_UNAVAILABLE
    try:
        built = await package_module.build_for_episode(
            _store(), f"projects/{project_id}", script=run.get("script"), paragraphs=paragraphs)
    except package_module.PackageError as refused:
        return None, refused.code
    except Exception:  # noqa: BLE001 - a store read that fails: no package
        logger.warning(f"[RC4-PINS] the Step 3 package of {project_id} could not be read", exc_info=True)
        return None, pins.READ_FAILED
    return built, None


def _found(built: dict[str, Any], direction_doc: Any, shot_id: str, references: Any, sources: Any) -> dict[str, Any]:
    names = rc3_scene_graph.names_for_shot(direction_doc, shot_id)
    return pins.pins_of(built, entities=pins.entities_of(references, names), references=references, sources=sources)


async def keyframe_pins(runs: Any, project_id: str, run_id: str, direction_doc: Any, shot_id: str, references: Any,
                        sources: Any, *, job_id: str) -> dict[str, Any]:
    """A keyframe's ``renderPins`` before its picture exists (``for_draw`` adds its ``imageKey``). Never raises."""
    built, refused = await package_for(runs, project_id, run_id)
    if built is None:
        return pins.record(job_id=job_id, refused=refused)
    try:
        return pins.record(_found(built, direction_doc, shot_id, references, sources), job_id=job_id)
    except Exception:  # noqa: BLE001 - pins that cannot be made leave the draw as today
        logger.warning(f"[RC4-PINS] the pins of keyframe {shot_id} could not be made", exc_info=True)
        return pins.record(job_id=job_id, refused=pins.BUILD_FAILED)


def for_draw(found: dict[str, Any], image_key: str) -> dict[str, Any]:
    """The keyframe's ``renderPins`` tied to the picture it drew."""
    return {**found, "imageKey": image_key}


async def now_for(runs: Any, project_id: str, pinned: dict[str, Any], built: dict[str, Any]) -> dict[str, Any]:
    """``pinned`` read again from the documents as they are now (``rc4_render_pins.now_of``)."""
    props = [*(await runs.list_character_props(project_id) or []), *(await runs.list_object_props(project_id) or [])]
    backgrounds = await runs.list_backgrounds(project_id)
    pictures = [*(pinned.get("views") or []), *(pinned.get("crops") or []), *(pinned.get("sheets") or [])]
    state_sheets = await runs.list_state_sheets(project_id) if any(p.get("sheetState") for p in pictures) else []
    crop_docs: dict[str, Any] = {}
    for crop in pinned.get("crops") or []:
        key = crop.get("cropKey")
        if key and key not in crop_docs:
            crop_docs[key] = await runs.get_identity_crop(project_id, key)
    return pins.now_of(pinned, built, props=props, backgrounds=backgrounds, state_sheets=state_sheets,
                       crop_docs=crop_docs)


async def check(runs: Any, project_id: str, frame: dict[str, Any], built: dict[str, Any]) -> dict[str, Any]:
    """The pins of the picture ``frame`` holds now, checked against the documents now: ``{imageKey, checked, reason,
    changed}``. Never raises: a read that fails is ``checked: False`` with ``read_failed``."""
    image_key = frame.get("imageKey")
    stored = frame.get("renderPins")
    reason = pins.unchecked(stored, image_key)
    if reason is not None:
        return {"imageKey": image_key, "checked": False, "reason": reason, "changed": []}
    try:
        changed = pins.changes(stored, await now_for(runs, project_id, stored, built))
    except Exception:  # noqa: BLE001 - a check that cannot read says so; the clip goes on as today
        logger.warning(f"[RC4-PINS] the pins of frame {image_key} could not be checked", exc_info=True)
        return {"imageKey": image_key, "checked": False, "reason": pins.READ_FAILED, "changed": []}
    if changed:
        logger.warning(f"[RC4-PINS] the keyframe {image_key} was drawn from pictures or records that changed since: "
                       f"{sorted({c['kind'] for c in changed})}; reported, not redrawn")
    return {"imageKey": image_key, "checked": True, "reason": None, "changed": changed}


async def clip_pins(runs: Any, project_id: str, run_id: str, direction_doc: Any, shot_id: str, frame: dict[str, Any],
                    references: Any, sources: Any, *, job_id: str) -> dict[str, Any]:
    """A clip's ``renderPins``: what it used, and its keyframe's pins checked (``keyframe``). Never raises."""
    built, refused = await package_for(runs, project_id, run_id)
    if built is None:
        return pins.record(job_id=job_id, refused=refused)
    try:
        found = _found(built, direction_doc, shot_id, references, sources)
    except Exception:  # noqa: BLE001 - pins that cannot be made leave the clip as today
        logger.warning(f"[RC4-PINS] the pins of clip {shot_id} could not be made", exc_info=True)
        return pins.record(job_id=job_id, refused=pins.BUILD_FAILED)
    return pins.record(found, job_id=job_id, keyframe=await check(runs, project_id, frame or {}, built))
