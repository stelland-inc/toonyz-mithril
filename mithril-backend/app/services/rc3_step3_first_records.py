"""Step 3 first records (finding M1V-D1, coordinator decision CD-79): a project's first Step 3 records, made from what it
already has, through the M1 Store. The design is ``docs/audit/m1-first-records-2026-12-05/01-design.md``.

Called by the K-2 route ``POST /rc3-step3-records/start`` once the route has checked the switch, the opt-in list, the
owner, the writers list and the Store's approver allowlist. What runs here:

1. **Read**, by the server only: the project's glossary and the one before it, its character and object cards, its
   identity records, and what Step 3 holds (``Rc3Step3Store.read_for_import``). Backgrounds are not read: places are
   decision D-2's (M1V-D2). Read and planned twice; the two plans must have read the same (C4), else again, at most
   ``READINGS`` readings in all, then ``busy``.
2. **Plan** with M1-5 (``rc3_step3_import.plan``), unchanged.
3. **Preflight** (C1): every record the plan makes is planned by the Store planner exactly as it will be carried out, and
   every planned link is held to the Store's limits, before anything is written. A partial import is never started.
4. **Write** through the Store, in the name of ``script:import`` (M1-5's ``IMPORTER``; M1-3 lets only a ``script:`` writer
   create a record that holds a role): first one ``resolve`` of the glossary's run, which creates each new record with
   its link in one transaction (the same ``record_from_entry`` M1-5 uses, so the same keys and contents less the sheets);
   then, for each record the plan made, one ``change`` that adds the plan's sheet pointers and its age suggestions.

Why not the plan's ``create`` requests and then a resolve: the resolver knows records only through links, a ``create``
writes none, so the resolve would make every person a second time under the next key. The Store has no request that
writes a link its caller planned, so the plan's link IDs that only such a write could add (sheet links to older cards'
IDs, phase 2's attachments) and phase 2's questions are not written; they are counted in ``notWritten`` (FR-D1).

Every fact is a suggestion of ``script:import``; nothing is approved, discarded or confirmed, so nothing here needs a
session reference (the Store asks one only of decisions). Nothing outside Step 3's own documents is written (A7): the
glossary, the cards and the identity records are only read. Nothing calls a model or builds a picture request.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
from typing import Any

from app.core import rc3_step3_import as imp
from app.core import rc3_step3_resolver as resolver
from app.core import rc3_step3_store_plan as planner
from app.core import rc3_step3_versions as versions
from app.services import rc3_step3_store as store_module

logger = logging.getLogger(__name__)

IMPORTER = imp.IMPORTER
READINGS = 3  # C4: the inputs are read at most this many times before the start is answered busy
RESOLVE_REASON = imp.CREATE_REASON
FILL_REASON = "Linked to the sheets and age notes this project already had. Nothing is approved."
EMPTY = {"head": None, "versions": [], "decisions": []}

NOT_IMPORTABLE, BUSY = "not_importable", "busy"


class StartRefused(Exception):
    """Nothing was written. ``code`` is the route's refusal code; ``detail`` is for the server's log only."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


# --- reading ---------------------------------------------------------------------------------------------------------


async def read_sources(project_id: str) -> dict[str, Any]:
    """What the project already has, as stored, by read methods only: the glossary and the one before it
    (``idConverter/data``), its character and object cards with their document IDs (``propDesigner/settings/props``) and
    its identity records (``rc3Identity``)."""
    from app.services.firestore import get_id_converter_service, get_rc3_run_service

    data = (await get_id_converter_service().get_data(project_id)) or {}
    runs = get_rc3_run_service()
    cards = [*(await runs.list_character_props(project_id)), *(await runs.list_object_props(project_id))]
    return {"glossary": data.get("glossary"), "previous": data.get("glossaryPrevious"),
            "cards": sorted(cards, key=lambda card: str(card.get("id"))),
            "identity": await runs.list_identity_records(project_id)}


async def read_inputs(store: store_module.Rc3Step3Store, root: str, project_id: str) -> dict[str, Any]:
    """Everything the plan reads, Step 3's part first: the Store's read refuses a project whose scope it may not read (a
    series, the closed gate) before anything of the project's own data is read."""
    step3 = await store.read_for_import(root)
    return {**await read_sources(project_id), **step3}


def plan_of(project_id: str, inputs: dict[str, Any]) -> dict[str, Any]:
    """M1-5's plan of what was read. Backgrounds are not given (D-2). Refused: ``not_importable``."""
    try:
        return imp.plan(project_id, glossary=inputs["glossary"], previous=inputs["previous"], cards=inputs["cards"],
                        backgrounds=None, identity=inputs["identity"], known=inputs["known"],
                        answers=inputs["answers"], taken=inputs["taken"])
    except imp.ImportRefused as err:
        raise StartRefused(NOT_IMPORTABLE, f"import {err.code}") from err


def same_reading(a: tuple[dict[str, Any], dict[str, Any]], b: tuple[dict[str, Any], dict[str, Any]]) -> bool:
    """Whether two readings read the same (C4): every digest of the plan, and every record key used (not digested)."""
    return a[0]["read"] == b[0]["read"] and list(a[1]["taken"]) == list(b[1]["taken"])


async def settled_plan(store: store_module.Rc3Step3Store, root: str, project_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """A plan whose inputs did not move between two readings (C4); ``busy`` when they kept moving."""
    last: tuple[dict[str, Any], dict[str, Any]] | None = None
    for _ in range(READINGS):
        inputs = await read_inputs(store, root, project_id)
        now = (plan_of(project_id, inputs), inputs)
        if last is not None and same_reading(last, now):
            return now
        last = now
    raise StartRefused(BUSY, "the project's data kept changing while it was read")


# --- what is carried out ---------------------------------------------------------------------------------------------


def request_id(plan: dict[str, Any], taken: list[str], *parts: str) -> str:
    """C3: a request's ID made from what was read (the plan's digests and every key used) and what it is, so the same
    start sent again, or at the same moment, is one request to the Store."""
    seen = json.dumps({"read": plan["read"], "taken": list(taken), "parts": list(parts)}, sort_keys=True,
                      ensure_ascii=False, separators=(",", ":"))
    return f"imp_{hashlib.sha256(seen.encode('utf-8')).hexdigest()[:32]}"


def bare(content: dict[str, Any]) -> dict[str, Any]:
    """A record as the resolve creates it: the plan's content without its sheet pointers."""
    out = copy.deepcopy(content)
    if "sheet" in out:
        out["sheet"] = None
    for state in out.get("states") or []:
        state["sheet"] = None
    return out


def sheet_ops(content: dict[str, Any]) -> list[dict[str, Any]]:
    """The plan's sheet pointers of a record, as ``sheet`` operations (M1-3 lets a ``script:`` writer set one)."""
    ops = [{"op": "sheet", "cardId": content["sheet"]["cardId"]}] if content.get("sheet") else []
    ops += [{"op": "sheet", "cardId": s["sheet"]["cardId"], "stateKey": s["stateKey"]}
            for s in content.get("states") or [] if s.get("sheet")]
    return ops


def carried_out(plan: dict[str, Any], taken: list[str]) -> list[dict[str, Any]]:
    """For each record the plan makes: its key, its content as planned, the ``create`` as the resolve will send it
    (``bare``, under the resolve's own numbering), and the ``change`` that adds its sheets and suggestions (None when
    there is nothing to add)."""
    resolve_id = request_id(plan, taken, "resolve")
    suggestions = {r["recordKey"]: r["ops"] for r in plan["requests"] if r["kind"] == "change"}
    out = []
    for n, request in enumerate((r for r in plan["requests"] if r["kind"] == "create"), start=1):
        key, content = request["recordKey"], request["content"]
        create = {"requestId": f"{resolve_id}_{n:03d}", "kind": planner.CREATE, "recordKey": key,
                  "reason": RESOLVE_REASON, "content": bare(content)}
        ops = [*sheet_ops(content), *copy.deepcopy(suggestions.get(key, []))]
        change = None if not ops else {"requestId": request_id(plan, taken, "change", key), "kind": planner.CHANGE,
                                       "recordKey": key, "reason": FILL_REASON, "decisions": 1, "ops": ops}
        out.append({"recordKey": key, "content": copy.deepcopy(content), "create": create, "change": change})
    return out


def raw(request: dict[str, Any]) -> bytes:
    return json.dumps(request, ensure_ascii=False).encode("utf-8")


def stored_after(writes: list[dict[str, Any]], root: str, key: str) -> dict[str, Any]:
    """A record's documents as a planned create leaves them: the planner's ``stored`` for the next request."""
    head = planner.record_path(root, key)
    held = {w["path"]: w["data"] for w in writes}

    def under(name: str) -> list[Any]:
        return [held[p] for p in sorted(held) if p.startswith(f"{head}/{name}/")]

    return {"head": held.get(head), "versions": under("versions"), "decisions": under("decisions")}


def preflight(plan: dict[str, Any], carried: list[dict[str, Any]], root: str, body: dict[str, Any]) -> None:
    """C1: the whole start, checked by the Store's own rules before anything is written. The resolve's request; each
    record's ``create`` planned on an empty record, as the resolve plans it; its ``change`` received as bytes and planned
    on what that create leaves; every planned link held to the Store's limits. Any refusal refuses the whole start."""
    at = store_module.server_time()
    carried_ids = {v["id"] for entry in body.get("run") or [] for v in entry["ids"]}
    links = {link["recordKey"]: link for link in plan["links"]}
    try:
        store_module.link_request_of(body)
        for item in carried:
            made = store_module.plan_request(item["create"], root=root, by=IMPORTER, at=at, stored=EMPTY, repeat=None)
            if item["change"] is None:
                continue
            change = store_module.intake(raw(item["change"]))
            # the link the resolve writes beside the record: the plan's, with only the IDs the glossary's run carries
            link = copy.deepcopy(links[item["recordKey"]])
            link["ids"] = [e for e in link["ids"] if e["id"] in carried_ids]
            store_module.plan_request(change, root=root, by=IMPORTER, at=at, links=[planner.wrap(link)],
                                      stored=stored_after(made["writes"], root, item["recordKey"]), repeat=None)
        for link in plan["links"]:
            if errors := planner.link_errors(link):
                raise planner.PlanError("LINK_LIMITS", "a planned link is beyond the Store's limits", errors=errors)
    except (planner.PlanError, store_module.StoreDefect) as err:
        raise StartRefused(NOT_IMPORTABLE, f"preflight {err.code}") from err


def not_written(plan: dict[str, Any], run: list[dict[str, Any]]) -> dict[str, int]:
    """What of the plan no Store request writes (FR-D1): link IDs the glossary's run does not carry, and the questions
    about older cards (phase 2), which ``/answer`` cannot answer."""
    carried = {v["id"] for entry in run for v in entry["ids"]}
    planned = {e["id"] for link in plan["links"] for e in link["ids"]}
    return {"linkIds": len(planned - carried), "questions": sum(q["source"] != "glossary" for q in plan["questions"])}


def as_planned(read: store_module.RecordRead, item: dict[str, Any]) -> bool:
    """Whether a record is still as the resolve made it for this plan: one decision, and the plan's content less its
    sheets. A record that has moved on is not checked here: the Store answers a repeat of this change, or refuses it."""
    if not read.exists or read.history is None or read.stored_errors or read.seal_errors:
        return False
    if read.history["head"]["decisions"] != 1:
        return True
    try:
        return versions.current(read.history) == bare(item["content"])
    except versions.VersionError:  # a history that cannot be replayed is not this plan's record: never repaired
        return False


# --- the start -------------------------------------------------------------------------------------------------------


async def start(store: store_module.Rc3Step3Store, root: str, project_id: str) -> tuple[store_module.StoreResult, dict[str, Any]]:
    """The start, carried out: the Store's result of the resolve (the route words one that is not ``written`` or
    ``repeat``) and what was done, in counts only. Refused with ``StartRefused`` before anything is written; a refusal of
    the Store's scope (``PlanError``) is passed on."""
    plan, inputs = await settled_plan(store, root, project_id)
    taken = list(inputs["taken"])
    carried = carried_out(plan, taken)
    run = resolver.entries(copy.deepcopy(inputs["glossary"]))
    body = {"requestId": request_id(plan, taken, "resolve"), "kind": store_module.RESOLVE, "reason": RESOLVE_REASON,
            "run": run}
    preflight(plan, carried, root, body)
    result = await store.submit_links(body, root=root, by=IMPORTER)
    summary = {"made": 0, "attached": 0, "questions": 0, "filled": 0, "notWritten": {**not_written(plan, run), "records": 0}}
    if result.outcome not in (store_module.WRITTEN, store_module.REPEAT):
        return result, summary
    answer = result.answer or {}
    summary["made"], summary["attached"] = answer.get("new", 0), answer.get("attached", 0)
    summary["questions"] = answer.get("questions", 0)
    for item in carried:
        if item["change"] is None:
            continue
        if not as_planned(await store.read_record(root, item["recordKey"]), item):
            summary["notWritten"]["records"] += 1
            continue
        done = await store.submit(raw(item["change"]), root=root, by=IMPORTER)
        if done.outcome in (store_module.WRITTEN, store_module.REPEAT):
            summary["filled"] += 1
        else:
            logger.warning("[STEP3-START] %s/%s: sheets and suggestions not added: %s %s", root, item["recordKey"],
                           done.outcome, done.code)
            summary["notWritten"]["records"] += 1
    return result, summary
