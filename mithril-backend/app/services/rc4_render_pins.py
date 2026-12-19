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

**The storyboard against its direction (E-04c, E04B-D1 option b, AC-R4).** The storyboard (05) builds its package here
(``package_for``) when it plans; ``direction_package`` then reads the package its direction stored (E-03,
``rc3_direction_step3``) and says whether the two were built from the same approved records: ``current``, ``changed``
(the record keys, and the script IDs that stand for them), or ``unknown`` with why. Only a direction that planned from
the package compares at all (E04C-R-M1): its own ``step3Planning`` record must say nothing was refused and name the
digest of the package it planned from; otherwise (made while the planning switch was off, or its planning reads were
refused) it is ``unknown`` / ``NOT_PLANNED`` and nothing is read. The stored package must then be that very package
(else ``OTHER_PACKAGE``). ``current`` is said only on proof: the same digest, or ``changed_records`` finding nothing between the stored package (whole, its digest checked) and the
one built now from the same script, text and split. A package too large to store whole, or one built from other inputs
(a beat edit, a text read again, or the direction worker planning on a script other than the one the direction was
made on: E04B-S-I2), is compared by its pinned versions only: a version that differs is ``changed``, none is
``unknown``. A missing, unbuilt or unreadable stored package is ``unknown``. Nothing here blocks or changes a request;
the storyboard records it (``step3Planning.directionPackage``) and the page marks a ``changed`` one. Cost: one document
read per storyboard, only when a package was built.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from app.config import get_settings
from app.core import rc3_scene_graph, rc3_script
from app.core import rc3_step3_access as access
from app.core import rc3_step3_package as package_module
from app.core import rc4_render_pins as pins
from app.services import rc3_direction_step3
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
    """``(package, None)``, or ``(None, why)`` when there is none to pin from. The gate is asked before anything is read.

    CC-4 (``rc4_cast_context.one_package``, opened by a job with ``rc4_cast_context_enabled``): inside a job's memo the
    first answer for a project and run is the answer to every later call of that job (one build per job, and every reader
    of the job sees the same approved records). Outside one, every call builds as before."""
    from app.core import rc4_cast_context

    memo = rc4_cast_context.memo()
    if memo is None:
        return await _package_for(runs, project_id, run_id)
    key = (project_id, run_id)
    if key not in memo:
        memo[key] = await _package_for(runs, project_id, run_id)
    return memo[key]


async def _package_for(runs: Any, project_id: str, run_id: str) -> tuple[dict[str, Any] | None, str | None]:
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


# E-04c: the storyboard's ``step3Planning.directionPackage``.
DIRECTION_PACKAGE_FIELD = "directionPackage"
CURRENT, CHANGED, UNKNOWN = "current", "changed", "unknown"
# Why it is ``unknown``.
NO_PACKAGE = "NO_PACKAGE"  # no package was built now: nothing was compared, the stored one was not read
NOT_PLANNED = "NOT_PLANNED"  # the direction did not plan from a package (switch off then, or refused): not read
MISSING = "MISSING"  # the direction planned from a package, but none is stored (its write failed)
OTHER_PACKAGE = "OTHER_PACKAGE"  # the stored package is not the one the direction says it planned from
NOT_BUILT = "NOT_BUILT"  # the direction stored why it built none (its source was unavailable, or the build failed)
UNREADABLE = "UNREADABLE"  # the stored document is not as E-03 writes it
TOO_LARGE = "TOO_LARGE"  # stored without its body, and every pinned version is the same: what else changed is not known
INPUTS_CHANGED = "INPUTS_CHANGED"  # built from another script, text or split, and every pinned version is the same
STORED_READ_FAILED = "READ_FAILED"  # the stored document's read raised
# As E-03 writes them (``rc3_direction_generation.STEP3_STORED`` / ``STEP3_TOO_LARGE``).
_STORED, _TOO_LARGE = "STORED", "TOO_LARGE"
_SCHEMAS = (package_module.SCHEMA, package_module.SCHEMA_V1)
# At most this many record keys and script IDs are written; ``more`` counts what was left out.
MOST_CHANGED = 100


def _direction_record(status: str, *, changed: list[str] | None = None, ids: list[str] | None = None,
                      reason: str | None = None) -> dict[str, Any]:
    changed, ids = sorted(set(changed or [])), sorted(set(ids or []))
    more = max(0, len(changed) - MOST_CHANGED) + max(0, len(ids) - MOST_CHANGED)
    return {"status": status, "changed": changed[:MOST_CHANGED], "ids": ids[:MOST_CHANGED], "reason": reason,
            "more": more}


def no_direction_package() -> dict[str, Any]:
    """What a storyboard that built no package records: nothing compared, nothing read."""
    return _direction_record(UNKNOWN, reason=NO_PACKAGE)


def _versions(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict) or not all(isinstance(k, str) for k in value):
        return None
    return value


def _ids_of(packages: list[dict[str, Any]], keys: list[str]) -> list[str]:
    wanted = set(keys)
    return [script_id for package in packages for script_id, item in (package.get("lookup") or {}).items()
            if isinstance(item, dict) and item.get("recordKey") in wanted]


def _planned_digest(direction_doc: Any) -> str | None:
    """E04C-R-M1: the digest of the package the direction planned from, by its own ``step3Planning`` record (E-04a:
    written only while the planning switch is on), or None when it planned from none: no record (made with the switch
    off), a refusal (``refused`` set: nothing was sent), or no digest."""
    planning = direction_doc.get("step3Planning") if isinstance(direction_doc, dict) else None
    if not isinstance(planning, dict) or planning.get("refused") is not None:
        return None
    digest = planning.get("packageDigest")
    return digest if isinstance(digest, str) and digest else None


def _same_inputs(stored: dict[str, Any], run: dict[str, Any], direction_doc: Any) -> bool:
    """Whether the stored package was built from the script, text and split the storyboard's package is built from now,
    and on the script the direction was made on (E04B-S-I2: the direction worker reads the run again)."""
    inputs = stored.get("inputs")
    if not isinstance(inputs, dict):
        return False
    script_digest = (run.get("views") or {}).get("scriptDigest")
    made_on = direction_doc.get("scriptDigest")  # a map: only a direction that planned is compared (_planned_digest)
    return (inputs.get("scriptDigest") == script_digest
            and (made_on is None or made_on == inputs.get("scriptDigest"))
            and inputs.get("sourceKey") == (run.get("source") or {}).get("s3Key")
            and inputs.get("paragraphSplit") == rc3_script.paragraph_split_mode(run))


def _same_sheet(built: dict[str, Any], direction_doc: Any, key: str) -> bool:
    """The approved record's sheet is the one the direction was made with (one with no sheet has nothing to differ in)."""
    card = (built["entries"][key].get("sheet") or {}).get("cardId")
    sources = (direction_doc or {}).get("assetSources") or {}
    ids = [i for i, v in built["lookup"].items() if v["recordKey"] == key]
    used = {s.get("docId") for a, s in sources.items() if isinstance(s, dict) and str(a).split(":", 1)[-1] in ids}
    return card is None or used <= {card}


def compare_direction_package(stored: Any, built: dict[str, Any], run: dict[str, Any],
                              direction_doc: Any, *, any_stored: bool = False) -> dict[str, Any]:
    """The storyboard's ``directionPackage`` for the document its direction stored (``stored``, None when there is none)
    and the package built now. Pure; never raises (anything it cannot read is ``unknown``).

    CC-3 (``any_stored``): a direction that did not plan from the package (planning switch off) is compared too, against
    the package it stored when it was made, whose own digest then stands for the one it planned from."""
    try:
        planned = _planned_digest(direction_doc)
        if planned is None and any_stored and isinstance(stored, dict) and isinstance(stored.get("digest"), str):
            planned = stored["digest"]
        if planned is None:
            return _direction_record(UNKNOWN, reason=NOT_PLANNED)
        if stored is None:
            return _direction_record(UNKNOWN, reason=MISSING)
        if not isinstance(stored, dict) or stored.get("schema") not in _SCHEMAS:
            return _direction_record(UNKNOWN, reason=UNREADABLE)
        if stored.get("status") not in (_STORED, _TOO_LARGE):
            return _direction_record(UNKNOWN, reason=NOT_BUILT)
        versions = _versions(stored.get("versions"))
        if not isinstance(stored.get("digest"), str) or versions is None:
            return _direction_record(UNKNOWN, reason=UNREADABLE)
        if stored["digest"] != planned:
            return _direction_record(UNKNOWN, reason=OTHER_PACKAGE)
        if stored["digest"] == built["digest"]:
            return _direction_record(CURRENT)
        same_inputs = _same_inputs(stored, run, direction_doc)
        if stored["status"] == _STORED and same_inputs:
            earlier = json.loads(stored["packageJson"])
            if not isinstance(earlier, dict) or earlier.get("digest") != stored["digest"] or (
                    package_module.digest(earlier) != stored["digest"]):
                return _direction_record(UNKNOWN, reason=UNREADABLE)
            changed = [key for key in package_module.changed_records(earlier, built)
                       if not (package_module.only_approved(earlier, built, key) and _same_sheet(built, direction_doc, key))]
            if not changed:
                return _direction_record(CURRENT)
            return _direction_record(CHANGED, changed=changed, ids=_ids_of([built, earlier], changed))
        now = {key: pin["version"] for key, pin in built["pins"]["records"].items()}
        changed = sorted(key for key in {*versions, *now} if versions.get(key) != now.get(key))
        if changed:
            return _direction_record(CHANGED, changed=changed, ids=_ids_of([built], changed))
        return _direction_record(UNKNOWN, reason=INPUTS_CHANGED if not same_inputs else TOO_LARGE)
    except Exception:  # noqa: BLE001 - a stored document that cannot be compared is not known to be current
        logger.warning("[RC4-PINS] the direction's stored Step 3 package could not be compared", exc_info=True)
        return _direction_record(UNKNOWN, reason=UNREADABLE)


async def direction_package(project_id: str, run_id: str, direction_id: str, built: dict[str, Any],
                            run: dict[str, Any], direction_doc: Any) -> dict[str, Any]:
    """E-04c: whether the direction the storyboard draws from was planned from the records of ``built`` (the package
    the storyboard built now). Reads the direction's stored package once, and only when the direction planned from a
    package (E04C-R-M1). Never raises."""
    if _planned_digest(direction_doc) is None:
        return _direction_record(UNKNOWN, reason=NOT_PLANNED)
    try:
        stored = await rc3_direction_step3.get_package(project_id, run_id, direction_id)
    except Exception:  # noqa: BLE001 - not known: never current, never a failed storyboard
        logger.warning(f"[RC4-PINS] the stored Step 3 package of direction {direction_id} could not be read",
                       exc_info=True)
        return _direction_record(UNKNOWN, reason=STORED_READ_FAILED)
    return compare_direction_package(stored, built, run, direction_doc)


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
