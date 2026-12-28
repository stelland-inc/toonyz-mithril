"""The words of a few shots of Direction written again: what stage 4C does in its own way of an attempt of stage 4B
(``app/services/rc4_scene_restage.py``: the price, the one call, the claim, the approval and the undo; ``app/core/rc4_direction_rewrite.py``
has the rules).

What an approval writes is worked out twice from the same reply, once before a person is shown it and once in the transaction that writes
it, and must be the same both times. An undo writes back what each field was, and the Direction it gives must have the digest it had."""

from __future__ import annotations

import copy
import logging
from dataclasses import dataclass, replace
from typing import Any

from app.core import rc3_direction, rc3_script, rc3_state_review, rc4_shot_agreement
from app.core import rc4_direction_positions as pos
from app.core import rc4_direction_rewrite as core
from app.core import rc4_position_review as positions
from app.core import rc4_staging_versions as versions
from app.core.rc4_scene_restage import SceneRestageError
from app.prompts import rc4_direction_rewrite as prompt

logger = logging.getLogger(__name__)

STAGE = "rc3_direction"  # it runs where Direction runs
FACT_CONFLICT = "fact_conflict"


@dataclass
class Reads:
    """What the checks of a whole Direction need, read once outside the transaction. None: that check is off here."""

    facts: dict[str, Any] | None
    outfits: dict[str, dict[str, str]] | None


async def reads_for(runs: Any, ids: tuple[str, str, str], doc: dict[str, Any]) -> Reads:
    from app.config import get_settings
    from app.services import rc4_fact_gate
    from app.services import rc4_shot_agreement as agreement

    settings = get_settings()
    return Reads(await rc4_fact_gate.check_reads(runs, ids[0], ids[1]) if settings.rc4_fact_gate_enabled else None,
                 await agreement.outfits_of(runs, ids[0], ids[1], doc) if rc4_shot_agreement.enabled(settings) else None)


def model_now() -> str:
    from app.workers.handlers import rc3_calls

    route = rc3_calls.stage_route(STAGE, "gemini", "")
    if route.provider != "gemini" or not route.model:
        raise SceneRestageError("no_price", "Direction is written by another model now. Make the Direction again.")
    return route.model


def plan(doc: dict[str, Any], run: dict[str, Any], scene_id: str) -> dict[str, Any]:
    """What is to be corrected, the request and its price."""
    wanted = core.corrections(doc, run, scene_id)
    if not wanted:
        raise SceneRestageError("nothing_to_correct", "No decision of this scene waits for the words to be corrected.")
    model, payload = model_now(), core.request(doc, run, scene_id, wanted)
    return {"wanted": wanted, "shots": payload[prompt.REWRITE], "payload": payload, "price": core.price(model, payload, pos.with_camera(doc)), "model": model}


def _facts(doc: dict[str, Any], reads: Reads) -> dict[str, Any] | None:
    from app.config import get_settings
    from app.services import rc4_fact_gate

    if reads.facts is None:
        return None
    record = rc4_fact_gate.direction_facts(doc, **reads.facts, keyframe_fixes=get_settings().rc3_keyframe_fixes_enabled)
    if record.get("failed"):
        raise SceneRestageError("facts_unreadable", "The approved facts could not be read. Try again later.", 503)
    return record


def readable(doc: dict[str, Any], reads: Reads) -> None:
    """Refused while it is free: a Direction whose facts cannot be checked now could never be approved after the call."""
    _facts(doc, reads)


def worked_out(at: Any, fresh: Any, reads: Reads, attempt: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(the Direction's fields with the shots written again, what a person is shown of it)``."""
    from app.core import rc4_direction_facts as dfacts
    from app.services import rc4_scene_restage as service
    from app.services import rc4_shot_agreement as agreement

    doc, run, scene_id = at.doc, at.run, attempt["sceneId"]
    wanted = core.corrections(doc, run, scene_id)
    after = core.rewritten(doc, run, attempt["rewrite"], wanted)
    fields = core.checks(doc, after, run)
    derived, left_out = service._derived(fresh, replace(at, doc=after)).recompute(after["sceneGraphs"])
    if left_out or not all(name in doc for name in derived):
        raise SceneRestageError("derived_unavailable", "What follows from the words could not be worked out again.")
    fields.update(derived)
    errors, new = fields["checkErrors"], []
    if (facts := _facts(after, reads)) is not None:
        if dfacts.added(_facts(doc, reads), facts):
            raise SceneRestageError(FACT_CONFLICT, "The new words contradict an approved fact.")
        errors = [*(e for e in errors if not str(e).startswith("FACT:")), *dfacts.codes(facts)]
        fields["factCheck"] = facts
    if reads.outfits is not None:
        said = rc3_script.entity_names(run.get("storyPack") or {})
        was, now = (rc4_shot_agreement.summary(d, said, reads.outfits) for d in (doc, after))
        errors = agreement.with_codes(errors, now)
        had = set(rc4_shot_agreement.codes(was["open"]))
        new = [{"rules": [code]} for code in rc4_shot_agreement.codes(now["open"]) if code not in had]
        fields["shotAgreement"] = now
    fields["checkErrors"] = rc3_state_review.check_errors(errors, after["sceneGraphs"])
    result = {**core.judge(doc, after, run, scene_id, wanted), "newItems": new, "scenes": [scene_id]}
    fields.update({k: after[k] for k in ("direction", "directionDigest", "sceneGraphDigest", pos.KEY, rc3_state_review.EARLIER_DIGESTS)})
    fields[positions.FIELD] = core.carried(doc, after, run, wanted, result)
    service._evaluated(replace(at, doc={**doc, **fields}), fresh, {})  # what comes after it, an answer or stage 4B, finds a Direction that stands
    return fields, result


def written(at: Any, fields: dict[str, Any], attempt: dict[str, Any], more: dict[str, Any]) -> dict[str, Any]:
    """An approval, with all that an undo needs to put back."""
    doc = at.doc
    old = {str(s.get("shot_id")): s for s in doc["direction"]["shots"]}
    before = {"fields": {k: copy.deepcopy(doc[k]) for k in fields if k in doc and k != "direction"}, "absent": sorted(k for k in fields if k not in doc),
              "whole": rc3_direction.direction_digest(doc["direction"]),
              "shots": {i: copy.deepcopy(old[i]) for i in attempt["rewrite"]}}
    return {"attempt": {**attempt, **more, "before": before, "after": _names({**doc, **fields}, versions.digest_now(doc), fields)}, "fields": fields}


def _names(doc: dict[str, Any], staging: str, fields: Any) -> dict[str, Any]:
    """What an undo stands on: what the Direction is, and every field it would put back (a check may have been made again since: the same
    errors in another order are the same)."""
    doc = {**doc, "checkErrors": sorted(map(str, doc.get("checkErrors") or []))}
    return {"directionDigest": doc.get("directionDigest"), "stagingDigest": staging, "decisions": positions._digest(doc.get(positions.FIELD)),
            "viewpointsDigest": doc.get("viewpointsDigest"), "fields": {k: positions._digest(doc.get(k)) for k in sorted(fields)}}


def may_undo(doc: dict[str, Any], attempt: dict[str, Any]) -> bool:
    """Whether nothing of what was approved, and no decision, is otherwise since."""
    after = attempt.get("after") or {}
    return attempt.get("status") == "approved" and bool(attempt.get("before")) and after == _names(doc, versions.digest_now(doc), after.get("fields") or {})


def undone(at: Any, fresh: Any, attempt: dict[str, Any], more: dict[str, Any]) -> dict[str, Any]:
    from app.services import rc4_scene_restage as service

    if not may_undo(at.doc, attempt):
        raise SceneRestageError("changed", service.MESSAGES["undo"])
    before = attempt["before"]
    direction = copy.deepcopy(at.doc["direction"])
    direction["shots"] = [copy.deepcopy(before["shots"].get(str(s.get("shot_id")), s)) for s in direction["shots"]]
    if rc3_direction.direction_digest(direction) != before["whole"]:
        raise SceneRestageError("changed", service.MESSAGES["undo"])
    fields = {**copy.deepcopy(before["fields"]), "direction": direction}
    doc = {k: v for k, v in {**at.doc, **fields}.items() if k not in before["absent"]}
    service._evaluated(replace(at, doc=doc), fresh, {})
    return {"attempt": {**attempt, **more}, "fields": fields, "absent": before["absent"]}


async def called(ids: tuple[str, str, str], attempt: dict[str, Any], doc: dict[str, Any], plan_: dict[str, Any], spent: dict[str, Any]) -> dict[str, Any]:
    """The one paid call, and what of it may be used."""
    from app.prompts import rc3_step3_planning
    from app.services import rc4_scene_restage as service

    if plan_["model"] != attempt["model"]:
        raise SceneRestageError("no_price", "Direction is written by another model now. Look at the price again.")
    camera = pos.with_camera(doc)
    schema = prompt.schema(camera)
    reply = await service._paid(ids, attempt, plan_, spent, template=prompt.Template(camera), stage=STAGE, schema_name="direction_rewrite", schema=schema,
                                file_name=f"03_direction_{attempt['sceneId']}_rewrite.json", check=rc3_step3_planning.schema_validator(schema))
    return core.taken(doc["direction"], reply, plan_["shots"])


async def afterwards(runs: Any, ids: tuple[str, str, str]) -> None:
    """The shadow record of the shots made again from the words as they are now (never raises)."""
    from app.services import rc4_shot_record

    async def update(fields: dict[str, Any]) -> None:
        await runs.update_direction(*ids, fields)
    await rc4_shot_record.after_direction(runs, *ids, update)
