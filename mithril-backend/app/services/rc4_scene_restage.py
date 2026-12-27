"""One scene staged again, from the price to the approval (stage 4B; ``app/core/rc4_scene_restage.py`` has the rules).

Stage 4C goes the same way: an attempt's ``part`` is what it corrects, the staging (as every attempt before 4C, which has none) or
Direction's words (``app/services/rc4_direction_rewrite.py``). They are one row of attempts, one at a time for a Direction: each
changes what the other stands on.

Each attempt is a document of its own under the Direction (``sceneRestagings/{id}``): what it was asked for, what it stood on, what it
cost, what came back. The Direction names the latest one (``sceneRestaging``), so the page hears of every change of it. Not a
job: like the first viewer, its document says how it stands.

- ``preview`` is free and refuses everything that can be refused before a call is paid for.
- ``start`` keeps the attempt with the price the person agreed to; one at a time for a Direction.
- ``run`` (the worker's task) marks it as taken before the call, so a task delivered twice pays once, makes one call that is
  never made again by itself, and keeps what came back as a result to look at. Whatever it stood on has changed meanwhile:
  ``outdated``, never used.
- ``settle`` approves, rejects or undoes. An approval works the whole Direction out again in the transaction that writes it; an undo puts
  the versions back that were there before and must give exactly those.

Nothing here ever starts a second call by itself.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from app.core import rc3_script, rc3_state_review, rc3_workflow
from app.core import rc4_direction_rewrite as rewrite_core
from app.core import rc4_scene_restage as core
from app.core import rc4_staging_versions as versions
from app.core.rc4_position_review import STAGING
from app.core.rc4_scene_restage import SceneRestageError
from app.services import rc4_direction_rewrite as rewrite

WORDS = rewrite_core.PART

logger = logging.getLogger(__name__)

STUCK_AFTER_S = 900
MOST_CALL_S = 780  # the call ends before another attempt is let in
APPROVE, REJECT, UNDO = "approve", "reject", "undo"
MESSAGES = {
    "changed": "The Direction changed since this scene was staged again. It cannot be used any more.",
    "running": "A scene of this Direction is being staged again already.",
    "undecided": "Look at the scene that was staged again first: approve it or put it away.",
    "price": "The price is higher than the one you agreed to. Look at it again.",
    "nothing": "No decision of this scene waits for the staging to be corrected.",
    "not_v4": "This Direction was staged in a way a single scene cannot be staged again. Make the Direction again.",
    "undo": "The staging changed again after this was approved. It cannot be put back in one step.",
}


@dataclass
class Moment:
    """The Direction as one transaction reads it."""

    doc: dict[str, Any]
    run: dict[str, Any]
    answers: list[dict[str, Any]]
    replaced: bool
    attempt: dict[str, Any] | None  # the document asked for
    latest: dict[str, Any] | None  # the one the Direction names


Ids = tuple[str, str, str]


def _now() -> str:
    return datetime.now(UTC).isoformat()


def is_running(attempt: dict[str, Any] | None, now: datetime | None = None) -> bool:
    if (attempt or {}).get("status") != core.RUNNING:
        return False
    try:
        started = datetime.fromisoformat(attempt["startedAt"])
    except (KeyError, TypeError, ValueError):
        return False
    return (now or datetime.now(UTC)) - started < timedelta(seconds=STUCK_AFTER_S)


def basis(doc: dict[str, Any], wanted: list[dict[str, Any]]) -> dict[str, Any]:
    """What an attempt stands on: the Direction, all its staging, and the decisions it answers."""
    return {"directionDigest": doc.get("directionDigest"), "stagingDigest": versions.digest_now(doc),
            "decisions": {c["questionId"]: c["decisionId"] for c in wanted}}


def part_of(attempt: dict[str, Any]) -> str:
    return attempt.get("part") or STAGING


def _named(part: str) -> dict[str, str]:
    """A staging has none, as before stage 4C."""
    return {} if part == STAGING else {"part": part}


def current(doc: dict[str, Any], run: dict[str, Any] | None, attempt: dict[str, Any]) -> bool:
    return attempt.get("basis") == basis(doc, core.corrections(doc, run, attempt["sceneId"], part_of(attempt)))


def _usable(at: Moment) -> None:
    """What every step needs of the Direction."""
    if at.doc.get("status") != "ready" or not rc3_workflow.is_v4(at.doc) or not at.doc.get("stateChain"):
        raise SceneRestageError("not_v4", MESSAGES["not_v4"])
    if at.replaced:
        raise SceneRestageError("direction_replaced", "A newer Direction of this episode exists. Work on that one.")
    if any(str(c).startswith(rc3_state_review.RERUN_ONLY_PREFIXES) for c in at.doc.get("checkErrors") or []):
        raise SceneRestageError("rerun_required", "A scene of this Direction has no staging. Make the Direction again.")
    if not rc3_script.direction_is_current(at.run, at.doc):
        raise SceneRestageError("script_changed", "The script changed after this Direction was made. Make the Direction again.")


async def _inputs(ids: Ids) -> tuple[Any, dict[str, Any]]:
    """The inputs of the derived fields, read once outside the transaction (as for a review answer)."""
    from app.config import get_settings
    from app.core import rc3_derived
    from app.services import rc3_derived_inputs
    from app.services.firestore import get_id_converter_service, get_rc3_run_service

    flags = rc3_derived.flags_from(get_settings())
    return await rc3_derived_inputs.read_for_answer(get_rc3_run_service, lambda: get_id_converter_service(), ids[0], ids[1], flags), flags


def _derived(fresh: tuple[Any, dict[str, Any]], at: Moment) -> rc3_state_review.Derivation:
    from app.services import rc3_derived_inputs

    return rc3_state_review.Derivation(*rc3_derived_inputs.derivation_for(fresh[0], run=at.run, doc=at.doc, flags=fresh[1]))


def _evaluated(at: Moment, fresh: Any, scenes: dict[str, Any], exact: bool = False) -> dict[str, Any]:
    try:
        return rc3_state_review.with_scenes(at.doc, scenes, beats=rc3_state_review.script_beats(at.run.get("script")),
                                            stored_answers=at.answers, derived=_derived(fresh, at), exact=exact)
    except rc3_state_review.StateReviewRefusedError as refused:
        raise SceneRestageError(refused.code, str(refused), refused.status) from refused
    except rc3_state_review.StateMismatchError as mismatch:
        logger.error("[RC4-RESTAGE] refused: %s", mismatch)
        raise SceneRestageError("state_mismatch", "The stored staging could not be worked out again. Make the Direction again.") from mismatch


# --- before anything is paid --------------------------------------------------------------------------------------------------


def _stored_call(doc: dict[str, Any], scene_id: str) -> dict[str, Any]:
    name = f"/03s_staging_{scene_id}_a1.json"
    call = next((c for c in doc.get("calls") or [] if str(c.get("s3Key") or "").endswith(name)), None)
    if call is None:
        raise SceneRestageError("no_request", "What this scene was staged from is not kept. Make the Direction again.")
    return call


async def _record_of(call: dict[str, Any]) -> dict[str, Any]:
    from app.services import s3

    try:
        return core.stored_request(await s3.download_json_object(call["s3Key"]))
    except SceneRestageError:
        raise
    except Exception as err:  # noqa: BLE001 - gone, or the store does not answer: nothing is started without it
        logger.warning("[RC4-RESTAGE] %s could not be read", call["s3Key"], exc_info=True)
        raise SceneRestageError("no_request", "What this scene was staged from cannot be read now. Try again later.", 503) from err


def _plan(doc: dict[str, Any], run: dict[str, Any], scene_id: str, asked: dict[str, Any], usage: dict[str, Any] | None) -> dict[str, Any]:
    """What is to be corrected, what may change, the request and its price."""
    wanted = core.corrections(doc, run, scene_id)
    if not wanted:
        raise SceneRestageError("nothing_to_correct", MESSAGES["nothing"])
    record = doc["sceneGraphs"][scene_id]
    asked, timed = rewrite_core.current_words(asked, doc), core.timed(asked["schema"])
    may = core.scope(wanted, record["graph"], timed)
    try:
        state = rc3_state_review.initial_state(doc["sceneGraphs"], doc.get("stateChain"), scene_id)
    except rc3_state_review.StateReviewRefusedError as refused:
        raise SceneRestageError(refused.code, str(refused), refused.status) from refused
    payload = core.request(asked, record, state, wanted, may)
    return {"wanted": wanted, "may": may, "timed": timed, "payload": payload, "price": core.price(asked, payload, usage)}


async def _prepared(runs: Any, ids: Ids, scene_id: str, part: str = STAGING) -> tuple[Moment, dict[str, Any] | None, dict[str, Any], Any]:
    """``(the Direction now, the stored request, the plan, the derived inputs)`` once everything that can be refused for free is
    checked: the stored staging is worked out again too, so that nobody pays for a result that could never be approved. For the words
    there is no stored request, and the plan has what their checks read (``reads``)."""
    if part == WORDS and not rewrite_core.on():
        raise SceneRestageError("switched_off", "Writing the words of a shot again is not enabled here.", 404)
    seen: list[Moment] = []
    await runs.scene_restaging(*ids, None, lambda at: seen.append(at))
    at = seen[-1]
    _usable(at)
    if scene_id not in (at.doc.get("sceneGraphs") or {}) or not (at.doc["sceneGraphs"][scene_id] or {}).get("graph"):
        raise SceneRestageError("no_such_scene", "This scene has no staging.", 404)
    if part == WORDS:
        plan = rewrite.plan(at.doc, at.run, scene_id)
        fresh, reads = await asyncio.gather(_inputs(ids), rewrite.reads_for(runs, ids, at.doc))
        rewrite.readable(at.doc, reads)
        _evaluated(at, fresh, {})
        return at, None, {**plan, "reads": reads}, fresh
    call = _stored_call(at.doc, scene_id)
    asked, fresh = await asyncio.gather(_record_of(call), _inputs(ids))
    plan = _plan(at.doc, at.run, scene_id, asked, call.get("usage"))
    _evaluated(at, fresh, {})
    return at, asked, plan, fresh


async def preview(runs: Any, ids: Ids, scene_id: str, part: str = STAGING) -> dict[str, Any]:
    """What pressing the button would do and cost. Free; changes nothing."""
    at, _, plan, _ = await _prepared(runs, ids, scene_id, part)
    words = part == WORDS  # the staging, and with it every scene after this one, stays
    return {"sceneId": scene_id, **_named(part), "basis": basis(at.doc, plan["wanted"]), "shots": plan["shots"] if words else list(plan["may"].shots),
            "decisions": len(plan["wanted"]), "scenesAfter": [] if words else sorted(rc3_state_review.downstream(at.doc["stateChain"], scene_id)),
            **{k: plan["price"][k] for k in ("estimateUsd", "maxUsd")}}


async def start(runs: Any, ids: Ids, scene_id: str, uid: str, agreed: dict[str, Any], max_usd: float, part: str = STAGING) -> dict[str, Any]:
    """Keep the attempt a person agreed to: this scene, these decisions on this staging (``agreed``: ``basis`` as shown), for no more
    than ``max_usd``. Nothing is called yet."""
    at, asked, plan, _ = await _prepared(runs, ids, scene_id, part)
    if agreed != basis(at.doc, plan["wanted"]):
        raise SceneRestageError("changed", "Something changed since you saw the price. Look at it again.")
    if plan["price"]["maxUsd"] > max_usd + 1e-9:
        raise SceneRestageError("price_changed", MESSAGES["price"])
    attempt = {"schema": core.SCHEMA, "id": uuid.uuid4().hex, "sceneId": scene_id, **_named(part), "status": core.RUNNING, "startedAt": _now(), "by": uid,
               "basis": agreed, "price": {**plan["price"], "agreedMaxUsd": max_usd}, "takenAt": None,
               **({"model": asked["model"], "timed": plan["timed"]} if asked else {"model": plan["model"]})}

    def keep(now: Moment) -> dict[str, Any]:
        _usable(now)
        if is_running(now.latest):
            raise SceneRestageError("already_running", MESSAGES["running"])
        if (now.latest or {}).get("status") == core.READY and current(now.doc, now.run, now.latest):
            raise SceneRestageError("undecided", MESSAGES["undecided"])
        if not current(now.doc, now.run, attempt):
            raise SceneRestageError("changed", "Something changed since you saw the price. Look at it again.")
        return {"attempt": attempt}

    await runs.scene_restaging(*ids, attempt["id"], keep)
    return attempt


# --- the one call ------------------------------------------------------------------------------------------------------------------


class _Once:
    """The provider for exactly one request, whatever comes back, and no longer reply than was agreed to."""

    def __init__(self, provider: Any, most: int, spent: dict[str, Any]):
        self._provider, self._most, self._spent, self._asked = provider, most, spent, False

    async def generate_structured(self, *args: Any, **kwargs: Any) -> Any:
        if self._asked:
            raise RuntimeError("this call was made already")
        self._asked = self._spent["called"] = True
        return await self._provider.generate_structured(*args, **{**kwargs, "max_output_tokens": self._most, "max_retries": 1, "once": True})


async def take(runs: Any, ids: Ids, attempt_id: str, uid: str) -> dict[str, Any] | None:
    """The attempt, marked as taken before its call; None when it was taken before, is not running any more, or the task came so
    late that the page has told the person it was lost. Its time counts from here: it may have waited in the queue."""
    def mark(at: Moment) -> dict[str, Any] | None:
        a = at.attempt or {}
        if a.get("by") != uid or a.get("takenAt") or not is_running(a) or (at.latest or {}).get("id") != attempt_id:
            return None
        now = _now()
        return {"attempt": {**a, "takenAt": now, "startedAt": now}}

    done = await runs.scene_restaging(*ids, attempt_id, mark)
    return done["attempt"] if done else None


async def finish(runs: Any, ids: Ids, attempt_id: str, status: str, error: str | None = None, untaken: bool = False,
                 **more: Any) -> dict[str, Any] | None:
    """How the attempt ended, unless it is over already. ``untaken``: only while no worker has it, so that it can cost nothing."""
    def end(at: Moment) -> dict[str, Any] | None:
        if (at.attempt or {}).get("status") != core.RUNNING or (untaken and at.attempt.get("takenAt")):
            return None
        return {"attempt": {**at.attempt, **more, "status": status, "why": error, "finishedAt": _now()}}

    return await runs.scene_restaging(*ids, attempt_id, end)


async def run(runs: Any, ids: Ids, attempt_id: str, uid: str) -> dict[str, Any]:
    """One attempt, from its claim to its end. Never raises: how it ended is on its document."""
    attempt = await take(runs, ids, attempt_id, uid)
    if attempt is None:
        return {"status": "skipped"}
    spent: dict[str, Any] = {"called": False}
    try:
        status, why = await _attempt(runs, ids, attempt, spent)
    except SceneRestageError as err:
        logger.warning("[RC4-RESTAGE] %s: %s", attempt_id, err)
        status, why = (core.OUTDATED if err.code == "changed" else core.FAILED), err.code
    except TimeoutError:
        status, why = core.FAILED, "too_slow"
    except Exception:  # noqa: BLE001 - the page is told it failed; the Direction stands as it is
        logger.exception("[RC4-RESTAGE] %s failed", attempt_id)
        status, why = core.FAILED, "failed"
    await finish(runs, ids, attempt_id, status, why, **spent)  # nothing when the result was kept
    return {"status": status, "error": why}


async def _attempt(runs: Any, ids: Ids, attempt: dict[str, Any], spent: dict[str, Any]) -> tuple[str, str | None]:
    scene_id, words = attempt["sceneId"], part_of(attempt) == WORDS
    at, asked, plan, fresh = await _prepared(runs, ids, scene_id, part_of(attempt))
    if not current(at.doc, at.run, attempt):
        raise SceneRestageError("changed", MESSAGES["changed"])
    if plan["price"]["maxUsd"] > attempt["price"]["agreedMaxUsd"] + 1e-9:
        raise SceneRestageError("price_changed", MESSAGES["price"])
    if words:
        came = {"rewrite": await asyncio.wait_for(rewrite.called(ids, attempt, at.doc, plan, spent), timeout=MOST_CALL_S)}
    else:
        reply = await asyncio.wait_for(_call(ids, attempt, asked, plan, spent), timeout=MOST_CALL_S)
        came = {"graph": core.merged(core.body(at.doc["sceneGraphs"][scene_id]), reply, plan["may"], plan["timed"])}

    def keep(now: Moment) -> dict[str, Any] | None:
        if (now.attempt or {}).get("status") != core.RUNNING or (now.latest or {}).get("id") != attempt["id"]:
            return None  # another attempt took its place: this one is late
        out = {**now.attempt, **spent, **came, "finishedAt": _now()}
        if now.replaced or not current(now.doc, now.run, attempt):
            return {"attempt": {**out, "status": core.OUTDATED, "why": "changed"}}
        try:
            _, result = rewrite.worked_out(now, fresh, plan["reads"], out) if words else _result(now, fresh, out, plan)
        except SceneRestageError as refused:
            return {"attempt": {**out, "status": core.FAILED, "why": refused.code, "detail": str(refused)}}
        return {"attempt": {**out, "status": result["status"], "why": result["why"], "result": result}}

    done = await runs.scene_restaging(*ids, attempt["id"], keep)
    return (done["attempt"]["status"], done["attempt"]["why"]) if done else (core.OUTDATED, "changed")


def _result(at: Moment, fresh: Any, attempt: dict[str, Any], plan: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(the Direction's fields with the scene staged again, what a person is shown of it)``."""
    scene_id = attempt["sceneId"]
    record = core.as_record(at.doc["sceneGraphs"][scene_id], attempt["graph"], attempt["model"])
    fields = _evaluated(at, fresh, {scene_id: record})
    result = core.judge(at.doc, fields, at.run, scene_id, plan["wanted"], plan["may"])
    report = rc3_state_review.answer_report(at.doc, fields)
    return fields, {**result, "newItems": report["newItems"], "scenes": report["changedScenes"]}


async def _call(ids: Ids, attempt: dict[str, Any], asked: dict[str, Any], plan: dict[str, Any], spent: dict[str, Any]) -> dict[str, Any]:
    """The one paid call. What it took is put in ``spent`` however it ends."""
    from app.config import get_settings
    from app.core import rc3_staging, rc4_position_names
    from app.prompts import rc3_step3_planning
    from app.prompts.rc4_scene_restage import StoredTemplate
    from app.workers.handlers import rc3_calls

    if (route := rc3_calls.stage_route("rc3_staging", "gemini", attempt["model"])).provider != "gemini" or route.model != attempt["model"]:
        raise SceneRestageError("no_price", "Scenes are staged by another model now. Make the Direction again.")
    ordinary = rc3_step3_planning.schema_validator(asked["schema"])

    def check(reply: Any) -> list[str]:
        scene = reply.get("scene") if isinstance(reply, dict) else None
        if core.asks_names(asked["schema"]) and isinstance(scene, dict):  # a fault in the names costs nothing: the scene keeps its own
            reply = {**reply, "scene": {**scene, rc4_position_names.ANSWER: []}}
        return ordinary(reply)

    reply = await _paid(ids, attempt, plan, spent, template=StoredTemplate(asked["system"], plan["timed"]), stage="rc3_staging", schema_name="staging",
                        file_name=f"03s_staging_{attempt['sceneId']}_restage.json", schema=asked["schema"], check=check)
    # as a staging of the whole Direction does with what it gets
    return rc3_staging.speaking_two_shots(reply) if get_settings().rc3_step45_consistency_enabled else reply


async def _paid(ids: Ids, attempt: dict[str, Any], plan: dict[str, Any], spent: dict[str, Any], *, template: Any, stage: str, schema_name: str,
                file_name: str, schema: dict[str, Any], check: Any) -> dict[str, Any]:
    """One request to Gemini for the attempt, booked and recorded under it."""
    from app.config import get_settings
    from app.providers.llm import get_llm_provider
    from app.services import credits
    from app.services.rc3_identity_assets import ledger_job
    from app.workers.handlers import rc3_calls

    key = get_settings().gemini_api_key or ""
    if not key:
        raise SceneRestageError("no_api_key", "Staging is not set up on this server.")

    async def note(update: dict[str, Any]) -> None:
        if calls := update.get("calls"):
            usage = calls[-1].get("usage") or {}
            took = [int(usage.get(k) or 0) for k in ("inputTokens", "outputTokens", "thinkingTokens")]
            spent.update(call=calls[-1], costUsd=round(credits.get_text_cost(attempt["model"], *took), 4) if any(took) else None)

    recorder = rc3_calls.CallRecorder(f"rc3/{ids[0]}/{ids[1]}/direction/{ids[2]}/restaging/{attempt['id']}", note,
                                      job=ledger_job(attempt["id"], attempt["by"], ids[0], kind=core.SPEND))
    try:
        return await rc3_calls.call_stage(
            recorder, provider=_Once(get_llm_provider("gemini"), plan["price"]["mostOutput"], spent), provider_id="gemini", model=attempt["model"],
            api_key=key, template=template, stage=stage, schema_name=schema_name, file_name=file_name, payload=plan["payload"], schema=schema,
            validator=check)
    except rc3_calls.RunStoppedError as err:
        raise SceneRestageError("no_reply", str(err)) from err


# --- a person decides ------------------------------------------------------------------------------------------------------------


async def settle(runs: Any, ids: Ids, attempt_id: str, action: str, uid: str) -> dict[str, Any]:
    """Approve, reject or undo; the attempt as it then stands."""
    by = {"at": _now(), "by": uid}
    if action == REJECT:
        def put_away(at: Moment) -> dict[str, Any]:
            if (at.attempt or {}).get("status") not in (core.READY, core.UNMET, core.FAILED, core.OUTDATED, core.RUNNING) or is_running(at.attempt):
                raise SceneRestageError("changed", MESSAGES["changed"])
            return {"attempt": {**at.attempt, "status": core.REJECTED, "decided": by}}

        return (await runs.scene_restaging(*ids, attempt_id, put_away))["attempt"]
    fresh = await _inputs(ids)
    seen: list[Moment] = []
    await runs.scene_restaging(*ids, attempt_id, lambda at: seen.append(at))
    if part_of(seen[-1].attempt or {}) == WORDS:
        return await _settle_words(runs, ids, seen[-1], fresh, action, by)
    earlier: dict[str, dict[str, Any]] = {}
    if action == UNDO:
        for scene_id, version_id in ((seen[-1].attempt or {}).get("before") or {}).items():
            version = await runs.get_scene_version(*ids, version_id)
            if version is None:
                raise SceneRestageError("changed", MESSAGES["undo"])
            earlier[scene_id] = version["content"]

    def approve(at: Moment) -> dict[str, Any]:
        a = at.attempt or {}
        if a.get("status") != core.READY or (at.latest or {}).get("id") != attempt_id or not current(at.doc, at.run, a):
            raise SceneRestageError("changed", MESSAGES["changed"])
        _usable(at)
        wanted = core.corrections(at.doc, at.run, a["sceneId"])
        graph = at.doc["sceneGraphs"][a["sceneId"]]["graph"]
        may = core.scope(wanted, graph, a["timed"])
        fields, result = _result(at, fresh, a, {"wanted": wanted, "may": may})
        if core.canon(result) != core.canon(a["result"]):  # a release in between reads it otherwise: nobody saw this
            raise SceneRestageError("changed", MESSAGES["changed"])
        return _written(at, fields, a, "scene_restaged", {"status": core.APPROVED, "decided": by})

    def undo(at: Moment) -> dict[str, Any]:
        a = at.attempt or {}
        if a.get("status") != core.APPROVED or a.get("stagingDigest") != versions.digest_now(at.doc) or not earlier or \
                (a.get("basis") or {}).get("directionDigest") != at.doc.get("directionDigest"):
            raise SceneRestageError("changed", MESSAGES["undo"])
        _usable(at)
        return _written(at, _evaluated(at, fresh, earlier, exact=True), a, "scene_restage_undone", {"status": core.UNDONE, "undone": by})

    return (await runs.scene_restaging(*ids, attempt_id, undo if action == UNDO else approve))["attempt"]


async def _settle_words(runs: Any, ids: Ids, seen: Moment, fresh: Any, action: str, by: dict[str, Any]) -> dict[str, Any]:
    """The same two for the words of Direction. With the switch off nothing new is used; an undo stays."""
    if action == APPROVE and not rewrite_core.on():
        raise SceneRestageError("switched_off", "Writing the words of a shot again is not enabled here.", 404)
    attempt_id = seen.attempt["id"]
    reads = await rewrite.reads_for(runs, ids, seen.doc) if action == APPROVE else None

    def approve(at: Moment) -> dict[str, Any]:
        a = at.attempt or {}
        if a.get("status") != core.READY or (at.latest or {}).get("id") != attempt_id or not current(at.doc, at.run, a):
            raise SceneRestageError("changed", MESSAGES["changed"])
        _usable(at)
        fields, result = rewrite.worked_out(at, fresh, reads, a)
        if core.canon(result) != core.canon(a["result"]):
            raise SceneRestageError("changed", MESSAGES["changed"])
        return rewrite.written(at, fields, a, {"status": core.APPROVED, "decided": by})

    def undo(at: Moment) -> dict[str, Any]:
        _usable(at)
        return rewrite.undone(at, fresh, at.attempt or {}, {"status": core.UNDONE, "undone": by})

    done = (await runs.scene_restaging(*ids, attempt_id, undo if action == UNDO else approve))["attempt"]
    await rewrite.afterwards(runs, ids)
    return done


def _written(at: Moment, fields: dict[str, Any], attempt: dict[str, Any], reason: str, more: dict[str, Any]) -> dict[str, Any]:
    was = (versions.known(at.doc) or versions.record_for(at.doc["sceneGraphs"], at.doc.get("direction")))["scenes"]
    fields = versions.versioned(at.doc, fields, at=_now(), reason=reason, base=versions.digest_now(at.doc), restagingId=attempt["id"])
    now = fields[versions.FIELD]
    out = {**attempt, **more, "stagingDigest": now["digest"]}
    if more["status"] == core.APPROVED:
        out["before"] = {sid: was[sid] for sid, vid in now["scenes"].items() if was.get(sid) != vid}
    return {"attempt": out, "fields": fields}


# --- what the page reads ------------------------------------------------------------------------------------------------------------


_SHOWN = ("id", "sceneId", "status", "why", "startedAt", "finishedAt", "price", "costUsd", "result")


async def view(runs: Any, ids: Ids, doc: dict[str, Any], run: dict[str, Any]) -> dict[str, Any]:
    """``{waiting: {sceneId: decisions}, latest}`` for the review page, with stage 4C on also ``waitingWords``, those for Direction's
    words. One that was lost on the way, and one whose Direction changed
    since, is told as such, though its document has not been written again."""
    def counted(wanted: list[dict[str, Any]]) -> dict[str, int]:
        return dict(Counter(c["sceneId"] for c in wanted))
    waits = {"waiting": counted(core.corrections(doc, run)), **({"waitingWords": counted(rewrite_core.corrections(doc, run))} if rewrite_core.on() else {})}
    named = (doc.get(core.FIELD) or {}).get("id")
    kept = await runs.get_scene_restaging(*ids, named) if named else None
    if kept is None:
        return {**waits, "latest": None}
    out = {**{k: kept.get(k) for k in _SHOWN}, **_named(part_of(kept))}
    if kept["status"] == core.RUNNING and not is_running(kept):
        out.update(status=core.FAILED, why="lost")
    if kept["status"] == core.READY and not current(doc, run, kept):
        out.update(status=core.OUTDATED, why="changed")
    # Whether it cost nothing for certain: no worker had it, or the one that had it says it made no call.
    out["free"] = kept.get("costUsd") is None and (not kept.get("takenAt") or kept.get("called") is False)
    out["undo"] = rewrite.may_undo(doc, kept) if part_of(kept) == WORDS else \
        kept["status"] == core.APPROVED and kept.get("stagingDigest") == versions.digest_now(doc) and bool(kept.get("before")) and \
        (kept.get("basis") or {}).get("directionDigest") == doc.get("directionDigest")
    return {**waits, "latest": out}
