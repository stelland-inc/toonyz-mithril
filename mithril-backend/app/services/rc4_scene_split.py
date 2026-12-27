"""One scene of a Direction divided into shots again: what stage 4D does in its own way of an attempt of stage 4B
(``app/services/rc4_scene_restage.py``: the price, the one call, the claim, the approval and the undo; ``app/core/rc4_scene_split.py`` has
the rules and why there are two steps).

What the approval writes is worked out twice from the same replies, once before a person is shown it and once in the transaction that writes
it, and must be the same both times. An undo puts back the earlier shots, their staging as it was kept, and what each field was; the
Direction it gives must have the digest it had."""

from __future__ import annotations

import copy
from dataclasses import replace
from typing import Any

from app.core import (
    rc3_direction,
    rc3_script,
    rc3_state_review,
    rc4_fact_gate,
    rc4_position_names,
    rc4_shot_agreement,
)
from app.core import rc4_position_review as positions
from app.core import rc4_scene_restage as restage
from app.core import rc4_scene_split as core
from app.core import rc4_staging_versions as versions
from app.core.rc4_scene_restage import SceneRestageError
from app.prompts import rc4_scene_split as prompt
from app.services import rc4_direction_rewrite as rewrite

_VERSIONED = ("direction", "sceneGraphs", versions.FIELD, versions.VERSIONS)  # put back from what is kept beside the fields
_THEIRS = {rc4_fact_gate.VIEWPOINT_MISSING, rc4_fact_gate.VIEWPOINT_CONFLICT, rc4_fact_gate.VIEWPOINT_UNKNOWN}  # a person says those, once there is a shot


class StoredTemplate:
    """The stored system text as it is, for ``call_stage``."""

    id = "rc4_scene_split_staging"
    version = prompt.VERSION

    def __init__(self, system: str):
        self._text = system

    def render(self) -> str:
        return self._text


def seeing(run: dict[str, Any]) -> Any:
    """Who watches a dream, a memory or a vision from outside it, as the Direction's own job finds them."""
    from app.workers.handlers.rc3_direction_generation import _find_watchers

    return _find_watchers("rc4_scene_split", run)


# --- step 1 -------------------------------------------------------------------------------------------------------------------


def _wanted(doc: dict[str, Any], run: dict[str, Any], scene_id: str) -> list[dict[str, Any]]:
    wanted = restage.corrections(doc, run, scene_id, positions.DIRECTION)
    if not wanted:
        raise SceneRestageError("nothing_to_correct", "No decision of this scene waits for the words to be corrected.")
    return wanted


def plan(doc: dict[str, Any], run: dict[str, Any], scene_id: str, asked: dict[str, Any]) -> dict[str, Any]:
    """What is to be corrected, the request and its price."""
    if (model := rewrite.model_now()) != asked["model"]:
        raise SceneRestageError("no_price", "Direction is written by another model now. Make the Direction again.")
    wanted = _wanted(doc, run, scene_id)
    payload = core.request(doc, run, scene_id, wanted, asked)
    return {"wanted": wanted, "shots": [s["shot_id"] for s in payload[prompt.NOW]], "payload": payload, "price": core.price(asked, payload), "model": model}


async def called(ids: tuple[str, str, str], attempt: dict[str, Any], at: Any, asked: dict[str, Any], plan_: dict[str, Any], spent: dict[str, Any]) -> dict[str, Any]:
    from app.prompts import rc3_step3_planning
    from app.services import rc4_scene_restage as service

    schema = prompt.schema(prompt.shot_schema(asked["schema"]))
    reply = await service._paid(ids, attempt, plan_, spent, template=prompt.StoredTemplate(asked["system"]), stage=rewrite.STAGE, schema_name="scene_split",
                                file_name=f"03_direction_{attempt['sceneId']}_split.json", schema=schema, check=rc3_step3_planning.schema_validator(schema))
    return core.taken(at.doc, at.run, attempt["sceneId"], reply, plan_["wanted"])


def _divided(at: Any, attempt: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """``(the Direction with the new shots, not staged yet, the decisions)``."""
    from app.core import rc3_background_binding

    doc, run, scene_id = at.doc, at.run, attempt["sceneId"]
    after = core.divided(doc, run, scene_id, attempt["split"], seeing(run))
    after["checkErrors"] = core.checks(doc, after, run, scene_id)
    if "bindingDetails" in doc:
        after["bindingDetails"] = rc3_background_binding.direction_check(after["direction"], run.get("script") or {}, doc.get("assets") or [])[1]
    return after, _wanted(doc, run, scene_id)


def shown(at: Any, attempt: dict[str, Any]) -> dict[str, Any]:
    """Step 1: what a person is shown of the new shots."""
    after, wanted = _divided(at, attempt)
    return core.judge(at.doc, after, at.run, attempt["sceneId"], wanted, attempt["split"]["toldIn"])


# --- step 2 -------------------------------------------------------------------------------------------------------------------


def plan_staging(at: Any, attempt: dict[str, Any], asked: dict[str, Any], usage: dict[str, Any] | None) -> dict[str, Any]:
    """The staging of the shots of ``attempt`` (step 1, looked at): the request and its price."""
    from app.config import get_settings

    doc, scene_id = at.doc, attempt["sceneId"]
    if shown(at, attempt)["status"] != restage.READY:
        raise SceneRestageError("changed", "These shots cannot be used any more.")
    after, wanted = _divided(at, attempt)
    try:
        state = rc3_state_review.initial_state(doc["sceneGraphs"], doc.get("stateChain"), scene_id)
    except rc3_state_review.StateReviewRefusedError as refused:
        raise SceneRestageError(refused.code, str(refused), refused.status) from refused
    payload = core.staging_request(asked, after, at.run, scene_id, state, attempt["split"]["notes"], get_settings().rc3_blocking_prompt_enabled, seeing(at.run))
    return {"wanted": wanted, "shots": [s["shot_id"] for s in payload["shots"]], "payload": payload, "price": restage.price(asked, payload, usage, more=0),
            "model": asked["model"], "timed": restage.timed(asked["schema"])}


def staging_price(at: Any, scene_id: str, asked: dict[str, Any], usage: dict[str, Any] | None) -> dict[str, Any]:
    """About what step 2 will cost, from the shots as they are now, for whoever decides on step 1; refused for whatever step 2 would be."""
    try:
        state = rc3_state_review.initial_state(at.doc["sceneGraphs"], at.doc.get("stateChain"), scene_id)
    except rc3_state_review.StateReviewRefusedError as refused:
        raise SceneRestageError(refused.code, str(refused), refused.status) from refused
    payload = core.staging_request(asked, at.doc, at.run, scene_id, state, [], False, seeing(at.run))
    return {k: v for k, v in restage.price(asked, payload, usage, more=0).items() if k != "mostOutput"}


def sent(payload: dict[str, Any]) -> dict[str, Any]:
    """Of the staging request, what its reply is read against (``core.staged``)."""
    from app.core import rc3_place_names

    return {"scene": {"scene_id": payload["scene"]["scene_id"]}, "shots": [{"shot_id": s["shot_id"]} for s in payload["shots"]],
            **{k: payload[k] for k in (rc4_position_names.FIELD, rc3_place_names.FIELD) if k in payload}}


def _facts_added(doc: dict[str, Any], before: dict[str, Any], after: dict[str, Any], scene_id: str, then: dict[str, Any]) -> bool:
    """Whether the new shots contradict an approved fact the earlier ones did not. Which side the camera of a new shot stands on is for a
    person to say, as in any new Direction: that holds the approval and is no reason to refuse."""
    shots = {str(s.get("shot_id")) for d in (doc, then) for s in core.shots_in(d["direction"], scene_id)}

    def named(record: dict[str, Any]) -> set[tuple[str, str, str]]:
        return {("*" if b["shotId"] in shots else b["shotId"], b["code"], b["subject"]) for b in record.get("blocking") or [] if b["code"] not in _THEIRS}
    return bool(named(after) - named(before))


def worked_out(at: Any, fresh: Any, reads: Any, attempt: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Step 2: ``(the Direction's fields with the scene divided and staged again, what a person is shown of it)``."""
    from app.core import rc4_direction_facts as dfacts
    from app.services import rc4_scene_restage as service
    from app.services import rc4_shot_agreement as agreement

    doc, run, scene_id = at.doc, at.run, attempt["sceneId"]
    then, wanted = _divided(at, attempt)
    record = core.staged(doc["sceneGraphs"][scene_id], attempt["graph"], attempt["sent"], attempt["model"], attempt["timed"])
    fields = service._evaluated(at, fresh, {scene_id: record}, then=then)
    then = {**then, **fields}
    errors, new = fields["checkErrors"], []
    if (facts := rewrite._facts(then, reads)) is not None:
        if _facts_added(doc, rewrite._facts(doc, reads), facts, scene_id, then):
            raise SceneRestageError(rewrite.FACT_CONFLICT, "The new shots contradict an approved fact.")
        errors = [*(e for e in errors if not str(e).startswith("FACT:")), *dfacts.codes(facts)]
        then["factCheck"] = facts
    if reads.outfits is not None:
        said = rc3_script.entity_names(run.get("storyPack") or {})
        now = rc4_shot_agreement.summary(then, said, reads.outfits)
        had = set(rc4_shot_agreement.codes(rc4_shot_agreement.summary(doc, said, reads.outfits)["open"]))
        errors = agreement.with_codes(errors, now)
        new = [{"rules": [code]} for code in rc4_shot_agreement.codes(now["open"]) if code not in had]
        then["shotAgreement"] = now
    then["checkErrors"] = rc3_state_review.check_errors(errors, then["sceneGraphs"])
    fields = {k: v for k, v in then.items() if k not in doc or v is not doc[k]}
    report = rc3_state_review.answer_report(doc, then)
    result = judge_staging(doc, then, run, scene_id, wanted, attempt["split"]["toldIn"])
    service._evaluated(replace(at, doc=then), fresh, {})  # what comes after it finds a Direction that stands
    return fields, {**result, "newItems": [*new, *report["newItems"]], "scenes": report["changedScenes"]}


def judge_staging(doc: dict[str, Any], after: dict[str, Any], run: dict[str, Any], scene_id: str, wanted: list[dict[str, Any]],
                  told_in: dict[str, list[dict[str, str]]]) -> dict[str, Any]:
    """The new shots again, now with where the staging has everybody: what it has otherwise than the words is asked as in any Direction."""
    result = core.judge(doc, after, run, scene_id, wanted, told_in)
    graph = after["sceneGraphs"][scene_id]["graph"]
    scene = positions._Scene(graph, rc4_position_names.of_graph(after, graph))
    for c, kept in zip(wanted, result["corrections"], strict=True):
        # Where the place is not certain, at any of the moments a person is to read: no question may come of a shot whose words say nothing.
        at = kept["readAt"] if kept["result"] == restage.UNSURE else kept["toldIn"]
        # There the staging is also otherwise where it follows words that are otherwise than what was chosen.
        kept["stagingNext"] = c["choice"] == positions.VALUE and any(
            restage._held(after, {**c, "moments": [m]}, scene)[0] == restage.NOT_MET
            or kept["result"] == restage.UNSURE and core.told_otherwise(c, after, scene, m) for m in at)
    before = {q["id"]: q["basis"] for q in positions.questions(doc, run)["questions"]}
    record = versions.record_for(after["sceneGraphs"], after["direction"], doc)["shots"]
    stored = (versions.known(doc) or versions.record_for(doc["sceneGraphs"], doc["direction"]))["shots"]
    mine = {str(s["shot_id"]) for s in core.shots_in(after["direction"], scene_id)}
    otherwise = [s for s, d in record.items() if s not in mine and stored.get(s) != d]
    held = [{s: h["digest"] for sid, r in d["sceneGraphs"].items() if sid != scene_id for s, h in versions.scene_shots(r).items()} for d in (doc, after)]
    differ = {s for s in held[1] if held[0].get(s) != held[1][s]}
    return {**result, "newQuestions": [restage._brief(q) for q in positions.questions(after, run)["questions"] if before.get(q["id"]) != q["basis"]],
            "othersIn": [s for s in record if s in differ],  # they start otherwise
            "drawnAfter": [s for s in otherwise if s not in differ]}  # the same, but their pictures are planned from the shots that are gone


# --- the approval, and back -----------------------------------------------------------------------------------------------------


def written(at: Any, fields: dict[str, Any], attempt: dict[str, Any], more: dict[str, Any]) -> dict[str, Any]:
    """An approval, with all that an undo needs to put back."""
    from app.services import rc4_scene_restage as service

    doc, scene_id = at.doc, attempt["sceneId"]
    done = service._written(at, fields, attempt, "scene_split", more)
    kept = [k for k in done["fields"] if k not in _VERSIONED]
    done["attempt"]["split"] = {k: attempt["split"][k] for k in ("toldIn",)}  # its shots are the Direction's now
    done["attempt"].update(graph=None, sent=None, beforeSplit={
        "fields": {k: copy.deepcopy(doc[k]) for k in kept if k in doc}, "absent": sorted(k for k in kept if k not in doc),
        "whole": rc3_direction.direction_digest(doc["direction"]), "shots": copy.deepcopy(core.shots_in(doc["direction"], scene_id))},
        after=rewrite._names({**doc, **done["fields"]}, done["attempt"]["stagingDigest"], kept))
    return done


def may_undo(doc: dict[str, Any], attempt: dict[str, Any]) -> bool:
    """Whether nothing of what was approved, and no decision, is otherwise since."""
    after = attempt.get("after") or {}
    return attempt.get("status") == restage.APPROVED and bool(attempt.get("beforeSplit")) and \
        after == rewrite._names(doc, versions.digest_now(doc), after.get("fields") or {})


def undone(at: Any, fresh: Any, attempt: dict[str, Any], earlier: dict[str, Any], more: dict[str, Any]) -> dict[str, Any]:
    """``earlier``: the scenes' records as they were (``sceneVersions``)."""
    from app.services import rc4_scene_restage as service

    doc, scene_id = at.doc, attempt["sceneId"]
    if not may_undo(doc, attempt) or set(earlier) != set(attempt.get("before") or {}) or scene_id not in earlier:
        raise SceneRestageError("changed", service.MESSAGES["undo"])
    before, direction = attempt["beforeSplit"], copy.deepcopy(doc["direction"])
    at_ = [i for i, s in enumerate(direction["shots"]) if str(s.get("scene_id")) == scene_id]
    direction["shots"][at_[0]:at_[-1] + 1] = copy.deepcopy(before["shots"])
    if rc3_direction.direction_digest(direction) != before["whole"]:
        raise SceneRestageError("changed", service.MESSAGES["undo"])
    # The numbers its shots had are never given again: pictures may have been made for them.
    had = (before["fields"].get(rc3_state_review.SPLITS) or {}).get(scene_id) or {}
    splits = {**(before["fields"].get(rc3_state_review.SPLITS) or {}), scene_id: {"since": had.get("since"), "last": core._used(doc, scene_id)}}
    absent = [k for k in before["absent"] if k != rc3_state_review.SPLITS]
    fields = {**copy.deepcopy(before["fields"]), rc3_state_review.SPLITS: splits, "direction": direction, "sceneGraphs": {**doc["sceneGraphs"], **copy.deepcopy(earlier)}}
    then = {k: v for k, v in {**doc, **fields}.items() if k not in absent}
    service._evaluated(replace(at, doc=then), fresh, {})
    done = service._written(at, fields, attempt, "scene_split_undone", more)
    return {**done, "absent": absent}
