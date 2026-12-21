"""The check behind ``app.core.rc4_shot_agreement`` and ``rc4_card_needed``: what still keeps a Direction from being one truth,
read from the stored Direction and the approved outfits, and kept on it (``shotAgreement`` with ``AGREE:`` check errors).
Reads only, no model call. ``rc4_shot_agreement_enabled`` (with the place plan).
"""

from __future__ import annotations

import logging
from typing import Any

from app.config import get_settings
from app.core import rc3_script, rc4_shot_agreement
from app.core import rc4_approved_look as looks_core
from app.services import rc4_render_pins

logger = logging.getLogger(__name__)

UNCHECKED = "shots_unchecked"  # the approval's refusal when the check could not be made


async def outfits_of(runs: Any, project_id: str, run_id: str, doc: dict[str, Any]) -> dict[str, dict[str, str]]:
    """``{scene ID: {entity ID: what their approved Step 3 record has them wear and carry there}}``; {} when it cannot be
    read: the people are then known by their cards alone."""
    built, _refused = await rc4_render_pins.package_for(runs, project_id, run_id)
    if built is None:
        return {}
    people = [str(a.get("entity_ref")) for a in doc.get("assets") or [] if isinstance(a, dict) and a.get("kind") == "character"]
    out: dict[str, dict[str, str]] = {}
    try:
        for scene in dict.fromkeys(str(s.get("scene_id")) for s in (doc.get("direction") or {}).get("shots") or []):
            found, _, _ = looks_core.looks_of(built, people, scene, set())
            out[scene] = {who: "; ".join(str((look.get("parts") or {}).get(k) or "") for k in ("outfit", "accessories")).strip("; ")
                          for who, look in found.items()}
    except Exception:  # noqa: BLE001 - as no approved outfit at all
        logger.warning(f"[RC4-AGREE] the approved outfits of run {run_id} could not be read", exc_info=True)
        return {}
    return out


async def check(runs: Any, project_id: str, run_id: str, doc: dict[str, Any], run: dict[str, Any] | None = None) -> dict[str, Any]:
    """The ``shotAgreement`` record of a Direction as it is now."""
    run = run or await runs.get_run(project_id, run_id) or {}
    return rc4_shot_agreement.summary(doc, rc3_script.entity_names(run.get("storyPack") or {}),
                                      await outfits_of(runs, project_id, run_id, doc))


def with_codes(errors: list[str] | None, record: dict[str, Any]) -> list[str]:
    """The check errors with this check's codes as they are now."""
    return [*(e for e in errors or [] if not str(e).startswith(rc4_shot_agreement.PREFIX)), *rc4_shot_agreement.codes(record["open"])]


async def after_direction(runs: Any, project_id: str, run_id: str, direction_id: str, errors: list[str], update: Any) -> list[str]:
    """Once a Direction is written: its record and codes stored on it. The paid Direction is kept whatever happens here; the
    approval runs the check again."""
    if not rc4_shot_agreement.enabled(get_settings()):
        return errors
    try:
        record = await check(runs, project_id, run_id, await runs.get_direction(project_id, run_id, direction_id) or {})
        errors = with_codes(errors, record)
        await update({"shotAgreement": record, "checkErrors": errors})
    except Exception:  # noqa: BLE001
        logger.warning(f"[RC4-AGREE] direction {direction_id} could not be checked", exc_info=True)
    return errors


async def before_approval(service: Any, project_id: str, run_id: str, direction_id: str, doc: dict[str, Any] | None,
                          run: dict[str, Any]) -> None:
    """The check made again on the Direction about to be approved, stored where it differs, so the approval decides on it as
    it is now (an outfit or a card added at Step 3 clears its finding). Raises when it cannot be made or stored: an approval
    is not given unchecked."""
    if not doc or not rc4_shot_agreement.enabled(get_settings()):
        return
    record = await check(service, project_id, run_id, doc, run)
    digest = doc.get("directionDigest")

    def decide(current: dict | None) -> dict | None:
        if not current or current.get("directionDigest") != digest:
            return None  # another Direction now: the approval refuses it by its digest
        errors = with_codes(current.get("checkErrors"), record)
        if errors == list(current.get("checkErrors") or []) and (current.get("shotAgreement") or {}).get("open") == record["open"]:
            return None
        return {"shotAgreement": record, "checkErrors": errors}

    await service.transact_direction(project_id, run_id, direction_id, decide)
