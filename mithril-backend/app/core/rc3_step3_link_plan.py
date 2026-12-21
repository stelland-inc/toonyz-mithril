"""Step 3 M1-6 (S3-101, S3-102 a), phase 3 (A-06): an episode's links, their history, the link guard and the answer log,
planned. Pure: no I/O. The record planner (``rc3_step3_store_plan``) is unchanged by it; the store adds these writes to a
record's when one transaction carries both.

**Where** (preflight §6.2; an episode is a project, U-2):
- a link ``projects/{p}/rc3Links/{key}``: set, as the record planner's confirmation already writes it;
- the guard ``projects/{p}/rc3LinkGuard/ids``: created with the episode's first link, then set by every write that changes
  a link. It holds which record each ID of the episode stands for, and the counts of the two logs below. Every such write
  reads it in its transaction and finds it unchanged, so two writes that would give one ID to two records meet there and
  one of them is planned again (A6 under simultaneous saves); and it is the next number of each log;
- the link history ``projects/{p}/rc3LinkHistory/{nnnnnn}``: created, never written again. One entry for every link a
  write changes: what it held before and after, who, when, why and from what (``resolve`` or ``answer``). The master plan's
  A-06 row; proposal §9.3 ("every … link: what, who, when, why");
- the answer log ``projects/{p}/rc3LinkAnswers/{nnnnnn}``: created, never written again. One document for each answer of
  the owner, holding exactly the entries ``rc3_step3_resolver.answer`` gave (the next ``resolve`` reads them); the answer's
  marks (identity, session reference) in its ``meta``.

**A6** (M1 criterion): two records never hold one ID in one episode. Every planned set of links is checked as a whole
(``rc3_step3_records.id_conflicts``) before anything is written, and each link against its record
(``rc3_step3_records.link_errors``). Nothing here decides who an ID is: the resolver's ``resolve`` and ``answer`` do.

**Places** (owner decision D-2, CD-81): a place's link is ``projects/{p}/rc3Links/{placeKey}`` (``plc_…``; the A-09 rules
refuse every client there already), shaped as ``rc3_step3_records.place_link_errors`` says. ``Episode.links`` holds the
records' links only, as every reader before took it (the package, ``known_of``); ``Episode.places`` holds the places'.
The guard's ``ids`` holds both, and A6 is checked over both: one ID never stands for a record and a place. A history
entry's ``recordKey`` is the key of the link it is about, a record's or a place's.

**Planned links** (``plan_planned``, FR-D1): IDs a server-side caller planned, added to the links of records this episode
uses, each checked against the run that names it (it is there once, as a thing of the record's kind and from where the
caller says), the record (``link_errors``) and the episode (A6), in one commit (``source: "plan"``). An ID is only ever
added: one held for the same record and state is no change, one held otherwise is refused.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_records as records
from app.core import rc3_step3_resolver as resolver
from app.core import rc3_step3_store_plan as planner

GUARD_SCHEMA, HISTORY_SCHEMA, ANSWERS_SCHEMA = "rc3LinkGuard/1", "rc3LinkHistory/1", "rc3LinkAnswers/1"
SOURCES = ("resolve", "answer", "plan", "use")

EPISODE_STORED = "EPISODE_STORED"  # links, guard or logs that are not as the store writes them
USE_STATE = "USE_STATE"  # a version this record does not have, or one no ID of this episode could stand for
LINK = "LINK"  # a link that does not fit its record
ID_CONFLICT = "ID_CONFLICT"  # A6: two records would hold one ID in this episode

_GUARD_FIELDS = frozenset({"schema", "ids", "answers", "history"})


def guard_path(episode_root: str) -> str:
    return f"{planner._episode_root(episode_root)}/rc3LinkGuard/ids"


def links_collection(episode_root: str) -> str:
    return f"{planner._episode_root(episode_root)}/rc3Links"


def history_path(episode_root: str, number: int) -> str:
    return f"{planner._episode_root(episode_root)}/rc3LinkHistory/{planner._numbered(number)}"


def answers_path(episode_root: str, number: int) -> str:
    return f"{planner._episode_root(episode_root)}/rc3LinkAnswers/{planner._numbered(number)}"


@dataclass(frozen=True)
class Episode:
    """An episode's links as read: each record's link (M1-2's document) by record key, and every link document as it is
    stored (``stored``, the places' too); the guard as stored (None: none yet); and what it holds: ``ids`` (ID -> the key
    of the record or the place it stands for), the number of answers and of history entries so far; ``places``: each
    place's link by its key (D-2)."""

    links: dict[str, dict[str, Any]]
    stored: dict[str, dict[str, Any]]
    guard: dict[str, Any] | None
    ids: dict[str, str]
    answers: int
    history: int
    places: dict[str, dict[str, Any]] = field(default_factory=dict)


def _claims(links: dict[str, dict[str, Any]], places: dict[str, dict[str, Any]]) -> dict[str, str]:
    return {entry["id"]: key for key, link in (*links.items(), *places.items()) for entry in link["ids"]}


def _conflicts(links: dict[str, dict[str, Any]], places: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """A6 over the records' links and the places' together."""
    return records.id_conflicts([*links.values(), *({"recordKey": key, "ids": link["ids"]} for key, link in places.items())])


def is_place(doc_id: Any) -> bool:
    """Whether a document of ``rc3Links`` is a place's link (its key's prefix; ``episode_of`` holds it to its shape)."""
    return isinstance(doc_id, str) and doc_id.startswith(records.PLACE_PREFIX)


def episode_of(episode_root: str, links_read: list[tuple[str, Any]], guard: Any) -> Episode:
    """What an episode's links are, from the documents read: ``links_read`` (document ID, data) of its ``rc3Links``, and its
    guard. Refused when any is not as the store writes it, a link stands under another key, an ID is held twice, or the
    guard is not what the links make (a link written around the store)."""
    planner._episode_root(episode_root)
    links: dict[str, dict[str, Any]] = {}
    places: dict[str, dict[str, Any]] = {}
    for doc_id, data in sorted(links_read, key=lambda item: item[0]):
        try:
            link = planner.unwrap(data)
        except planner.PlanError as err:
            raise planner.PlanError(EPISODE_STORED, "a link is not as the store writes it", key=doc_id) from err
        if is_place(doc_id):
            if records.place_link_errors(link) or link["placeKey"] != doc_id:
                raise planner.PlanError(EPISODE_STORED, "a place's link is not one, or stands under another key", key=doc_id)
            places[doc_id] = link
            continue
        if not isinstance(link, dict) or link.get("recordKey") != doc_id or not isinstance(link.get("ids"), list) or any(
                not isinstance(e, dict) or not isinstance(e.get("id"), str) for e in link["ids"]):
            raise planner.PlanError(EPISODE_STORED, "a link stands under another record's key, or holds no IDs", key=doc_id)
        links[doc_id] = link
    stored = {doc_id: data for doc_id, data in links_read}
    if conflicts := _conflicts(links, places):
        raise planner.PlanError(ID_CONFLICT, "two records hold one ID in this episode", ids=[c["id"] for c in conflicts])
    claims = _claims(links, places)
    if guard is None:
        if links or places:
            raise planner.PlanError(EPISODE_STORED, "the episode has links and no guard")
        return Episode({}, {}, None, {}, 0, 0)
    held = guard.get("doc") if isinstance(guard, dict) and set(guard) == {"doc", "meta"} else None
    if not isinstance(held, dict) or set(held) != _GUARD_FIELDS or held["schema"] != GUARD_SCHEMA or not all(
            type(held[n]) is int and held[n] >= 0 for n in ("answers", "history")) or held["ids"] != claims:
        raise planner.PlanError(EPISODE_STORED, "the guard is not what the episode's links make")
    return Episode(links, stored, guard, claims, held["answers"], held["history"], places)


def known_of(episode: Episode, current: dict[str, dict[str, Any]]) -> list[resolver.Known]:
    """The records this episode uses, as the resolver takes them: each link with its record as it stands now."""
    missing = sorted(set(episode.links) - set(current))
    if missing:
        raise planner.PlanError(EPISODE_STORED, "a link names a record that is not there", keys=missing)
    return [{"record": copy.deepcopy(current[key]), "link": copy.deepcopy(link)} for key, link in sorted(episode.links.items())]


def plan_links(episode_root: str, episode: Episode, changed: list[dict[str, Any]], current: dict[str, dict[str, Any]], *,
               by: str, at: str, reason: str, source: str, answers: list[dict[str, Any]] | None = None,
               marks: dict[str, str] | None = None, limits: planner.Limits = planner.LIMITS,
               places: list[Any] = ()) -> list[dict[str, Any]]:
    """The writes that set ``changed`` (whole links) in the episode: each link that differs from what is stored, one history
    entry for each, the guard, and with ``answers`` one document of the answer log. ``current``: every record a link names,
    as it stands now (with the records this write creates or changes, as they will be). ``places``: whole place links
    (D-2), written the same way. Nothing is written for a link that is already as given; refused when a link does not fit
    its record (a place's: its shape) or its limits, or the links as a whole would give one ID to two records, or to a
    record and a place."""
    root = planner._episode_root(episode_root)
    if facts.writer_kind(by) == facts.UNKNOWN_WRITER or not facts.is_time(at) or not facts.filled(reason):
        raise planner.PlanError("WRITER", "a link write records who, when and why")
    if source not in SOURCES:
        raise planner.PlanError("SOURCE", "a link is written from a resolve or an answer", source=source)
    after = dict(episode.links)
    moved: list[tuple[str, dict[str, Any] | None, dict[str, Any]]] = []
    for link in changed:
        key = link.get("recordKey") if isinstance(link, dict) else None
        record = current.get(key) if isinstance(key, str) else None
        if record is None:
            raise planner.PlanError(LINK, "a link names a record that is not there", key=key)
        broken = records.link_errors(link, record, from_series=False) + planner.link_errors(link, limits)
        if broken:
            raise planner.PlanError(LINK, "a link does not fit its record", key=key, errors=broken)
        if after.get(key) != link:
            moved.append((key, after.get(key), link))
            after[key] = copy.deepcopy(link)
    after_places = dict(episode.places)
    for link in places:
        key = link.get("placeKey") if isinstance(link, dict) else None
        broken = records.place_link_errors(link)
        if not broken:
            broken = planner.link_errors(link, limits) + [
                f"ids[{i}].name: {planner.length(e['name'])} of {limits.word}" for i, e in enumerate(link["ids"])
                if planner.length(e["name"]) > limits.word]
        if broken:
            raise planner.PlanError(LINK, "a place's link is not one", key=key, errors=broken)
        if after_places.get(key) != link:
            moved.append((key, after_places.get(key), link))
            after_places[key] = copy.deepcopy(link)
    if conflicts := _conflicts(after, after_places):
        raise planner.PlanError(ID_CONFLICT, "two records would hold one ID in this episode",
                                ids=[c["id"] for c in conflicts])
    if answers is not None and (not answers or [c for e in answers for c in resolver.answer_errors(e)]):
        raise planner.PlanError("ANSWERS", "an answer is logged as the resolver gave it")
    if not moved and answers is None:
        return []
    writes: list[dict[str, Any]] = []
    for n, (key, before, link) in enumerate(moved, start=episode.history + 1):
        writes.append({"op": "create" if before is None else "set", "path": planner.link_path(root, key),
                       "data": planner.wrap(link)})
        writes.append({"op": "create", "path": history_path(root, n), "data": planner.wrap(
            {"schema": HISTORY_SCHEMA, "n": n, "recordKey": key, "before": copy.deepcopy(before["ids"]) if before else None,
             "after": copy.deepcopy(link["ids"]), "by": by, "at": at, "reason": reason, "source": source})})
    answered = episode.answers + (1 if answers is not None else 0)
    if answers is not None:
        writes.append({"op": "create", "path": answers_path(root, answered), "data": planner.wrap(
            {"schema": ANSWERS_SCHEMA, "n": answered, "entries": copy.deepcopy(answers), "by": by, "at": at},
            **(marks or {}))})
    guard = planner.wrap({"schema": GUARD_SCHEMA, "ids": _claims(after, after_places), "answers": answered,
                          "history": episode.history + len(moved)})
    writes.append({"op": "create" if episode.guard is None else "set", "path": guard_path(root), "data": guard})
    return writes


def answer_log(answer_docs: list[tuple[str, Any]], count: int) -> list[dict[str, Any]]:
    """The episode's answer log, oldest first, from its documents: exactly ``count`` of them (the guard's), numbered 1 to
    ``count``. Refused when one is missing, out of place, or not as the store writes it."""
    numbered = sorted(answer_docs, key=lambda item: item[0])
    if [doc_id for doc_id, _ in numbered] != [planner._numbered(n) for n in range(1, count + 1)]:
        raise planner.PlanError(EPISODE_STORED, "the answer log is not the guard's", count=count)
    out: list[dict[str, Any]] = []
    for n, (_, data) in enumerate(numbered, start=1):
        doc = planner.read_doc(data)
        if set(doc) != {"schema", "n", "entries", "by", "at"} or doc["schema"] != ANSWERS_SCHEMA or doc["n"] != n or (
                not isinstance(doc["entries"], list)):
            raise planner.PlanError(EPISODE_STORED, "an answer is not as the store writes it", n=n)
        out += copy.deepcopy(doc["entries"])
    return out


def written_over(episode_root: str, episode: Episode) -> dict[str, Any]:
    """What each episode document a link write may set was when it was read: every link and the guard."""
    root = planner._episode_root(episode_root)
    out = {planner.link_path(root, key): data for key, data in episode.stored.items()}
    if episode.guard is not None:
        out[guard_path(root)] = episode.guard
    return out


# --- what a resolve and an answer write ---------------------------------------------------------------------------


def states_ever(history: Any) -> set[str]:
    """Every state key a record has held in any of its versions: a new state is never given one of them again."""
    out: set[str] = set()
    for version in (history or {}).get("versions") or []:
        for state in (version.get("content") or {}).get("states") or []:
            if isinstance(state, dict) and isinstance(state.get("stateKey"), str):
                out.add(state["stateKey"])
    return out


@dataclass(frozen=True)
class Planned:
    """What a resolve or an answer writes: the record requests for the record planner, each ``{"request", "by"}`` (a
    ``create`` of each new record, or a ``change`` adding states, each planned by the store like any other request, with
    the writer M1-3 wants for it), the link writes, and the answer."""

    records: list[dict[str, Any]]
    links: list[dict[str, Any]]
    answer: dict[str, Any]
    report: dict[str, Any]


def _request_id(request_id: str, n: int) -> str:
    """The ID of the ``n``th record request a link request makes: its own, numbered, so a repeat makes the same."""
    return f"{request_id}_{n:03d}"


def plan_resolve(episode_root: str, episode: Episode, current: dict[str, dict[str, Any]], answers: list[dict[str, Any]],
                 *, run: list[dict[str, Any]], taken: set[str], request_id: str, by: str, at: str,
                 reason: str) -> Planned:
    """A run read against the episode (``rc3_step3_resolver.resolve``): the IDs it attaches are added to their links; each
    entry that is new gets its record and link (``record_from_entry``); a question writes nothing. Places (D-2) the same
    way, with a place's link and no record. ``current``: every linked record as it stands now; ``taken``: every record
    key ever used under the root."""
    project_id = planner.episode_of(episode_root)
    known = known_of(episode, current)
    report = resolver.resolve(copy.deepcopy(run), known, answers=answers, places=copy.deepcopy(list(episode.places.values())))
    changed = []
    for item in known:
        link = resolver.attach(item["link"], report["attached"], by=by)
        if link != item["link"]:
            changed.append(link)
    made, used, will = [], set(taken), dict(current)
    for n, entry in enumerate(report["new"], start=1):
        record, link = resolver.record_from_entry(entry, project_id=project_id, taken=used, by=by)
        used.add(record["recordKey"])
        will[record["recordKey"]] = record
        made.append({"by": by, "request": {"requestId": _request_id(request_id, n), "kind": planner.CREATE,
                                           "recordKey": record["recordKey"], "reason": reason, "content": record}})
        changed.append(link)
    grown = []
    for link in episode.places.values():
        attached = resolver.attach_place(link, report["places"]["attached"], by=by)
        if attached != link:
            grown.append(attached)
    for entry in report["places"]["new"]:
        link = resolver.place_from_entry(entry, project_id=project_id, taken={*used, *episode.places}, by=by)
        used.add(link["placeKey"])
        grown.append(link)
    writes = plan_links(episode_root, episode, changed, will, by=by, at=at, reason=reason, source="resolve", places=grown)
    answer = {"held": len(report["held"]), "attached": len(report["attached"]), "new": len(report["new"]),
              "questions": len(report["questions"]), "links": sum(w["path"].startswith(links_collection(episode_root))
                                                                  for w in writes),
              "places": {part: len(report["places"][part]) for part in ("held", "attached", "new", "questions")}}
    return Planned(made, writes, answer, report)


def question_of(report: dict[str, Any], ids: Any) -> dict[str, Any]:
    """The question of a resolve that is about exactly ``ids``. Refused when the run asks no such question now (it was
    answered, or the episode changed since the page read it)."""
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
        raise planner.PlanError("QUESTION", "an answer names its question's IDs")
    for question in report["questions"]:
        if sorted(v["id"] for v in question["ids"]) == sorted(ids):
            return question
    raise planner.PlanError("QUESTION_GONE", "the run asks no such question now", ids=ids)


def plan_answer(episode_root: str, episode: Episode, current: dict[str, dict[str, Any]], answers: list[dict[str, Any]],
                *, run: list[dict[str, Any]], question_ids: list[str], reply: dict[str, Any], taken: set[str],
                states_used: dict[str, set[str]], heads: dict[str, int], request_id: str, by: str, at: str, reason: str,
                marks: dict[str, str] | None) -> Planned:
    """The owner's answer to one question of a run, the run resolved again first (two answers from one reading must be
    resolved again in between: the resolver's rule). ``states_used``: every state key each linked record ever held;
    ``heads``: each linked record's number of decisions, for the change that adds states."""
    project_id = planner.episode_of(episode_root)
    known = known_of(episode, current)
    report = resolver.resolve(copy.deepcopy(run), known, answers=answers, places=copy.deepcopy(list(episode.places.values())))
    question = question_of(report, question_ids)
    target = reply.get("recordKey") if isinstance(reply, dict) else None
    try:
        out = resolver.answer(question, copy.deepcopy(reply), known, by=by, at=at, project_id=project_id,
                              taken=set(taken), used_states=states_used.get(target, set()) if isinstance(target, str) else ())
    except records.RecordError as err:
        raise planner.PlanError(err.code, str(err)) from err
    made, will = [], dict(current)
    for record in out["records"]:
        will[record["recordKey"]] = record
        # M1-3: a record made from the glossary is created by the code that made it, also for the owner's "new"; the
        # link and the answer log name the owner
        made.append({"by": resolver.RESOLVER, "request": {
            "requestId": _request_id(request_id, len(made) + 1), "kind": planner.CREATE, "recordKey": record["recordKey"],
            "reason": reason, "content": record}})
    added: dict[str, list[dict[str, Any]]] = {}
    for item in out["states"]:
        added.setdefault(item["recordKey"], []).append(item["state"])
    for key, states in sorted(added.items()):
        grown = copy.deepcopy(will[key])
        grown["states"] = [*grown.get("states", []), *copy.deepcopy(states)]
        will[key] = grown
        made.append({"by": by, "request": {"requestId": _request_id(request_id, len(made) + 1), "kind": planner.CHANGE,
                                           "recordKey": key, "reason": reason, "decisions": heads[key],
                                           "ops": [{"op": "addState", **s} for s in states]}})
    writes = plan_links(episode_root, episode, out["links"], will, by=by, at=at, reason=reason, source="answer",
                        answers=out["answers"], marks=marks)
    answer = {"answered": len(out["answers"]), "records": len(out["records"]), "states": len(out["states"]),
              "links": sum(w["path"].startswith(links_collection(episode_root)) for w in writes)}
    return Planned(made, writes, answer, report)


# --- planned links (FR-D1) -----------------------------------------------------------------------------------------


def plan_planned(episode_root: str, episode: Episode, current: dict[str, dict[str, Any]], *, run: list[dict[str, Any]],
                 links: list[dict[str, Any]], by: str, at: str, reason: str) -> Planned:
    """IDs a server-side caller planned (``links``: ``[{recordKey, ids: [{id, stateKey, from}]}]``), added to the links
    of records this episode uses, by ``by``. ``run``: entries (``rc3_step3_resolver.entries``) that name every planned
    ID. Refused, with nothing planned: an ID no entry of ``run`` lists (``PLAN_ID_UNKNOWN``); an ID planned twice, or
    listed by two entries (``PLAN_ID_TWICE``); an entry of another kind than the record, or from elsewhere than the plan
    says (``PLAN_TYPE``); a record no link of the episode names (``RECORD_UNKNOWN``); an ID the episode holds for another
    record, another state or a place (A6, ``ID_CONFLICT``); and whatever ``plan_links`` refuses. An ID held for the same
    record and state is no change (``held``)."""
    if facts.writer_kind(by) == facts.UNKNOWN_WRITER or not facts.is_time(at) or not facts.filled(reason):
        raise planner.PlanError("WRITER", "a link write records who, when and why")
    listed: dict[str, list[dict[str, Any]]] = {}
    for entry in run:
        for variant in entry["ids"]:
            listed.setdefault(variant["id"], []).append(entry)
    seen: set[str] = set()
    changed, held, added = [], 0, 0
    keys = [planned["recordKey"] for planned in links]
    if len(set(keys)) != len(keys):
        raise planner.PlanError("PLAN_RECORD_TWICE", "a record's planned link is given twice")
    for planned in links:
        key = planned["recordKey"]
        if key not in episode.links:
            raise planner.PlanError("RECORD_UNKNOWN", "a planned link names a record this episode does not use", key=key)
        link = copy.deepcopy(episode.links[key])
        stands = {entry["id"]: entry["stateKey"] for entry in link["ids"]}
        for item in planned["ids"]:
            script_id = item["id"]
            if script_id in seen or len(listed.get(script_id, [])) > 1:
                raise planner.PlanError("PLAN_ID_TWICE", "a planned ID is planned or listed twice", id=script_id)
            seen.add(script_id)
            if script_id not in listed:
                raise planner.PlanError("PLAN_ID_UNKNOWN", "a planned ID is not in the run", id=script_id)
            entry = listed[script_id][0]
            if current[key]["kind"] not in resolver.KINDS_OF.get(entry["type"], ()) or entry["from"] != item["from"]:
                raise planner.PlanError("PLAN_TYPE", "the run names a planned ID as another kind of thing", id=script_id)
            holder = episode.ids.get(script_id)  # A6 here names the ID; plan_links checks it again, as a whole (PLR-8)
            if holder == key and stands.get(script_id) == item["stateKey"]:
                held += 1
            elif holder is not None:
                raise planner.PlanError(ID_CONFLICT, "a planned ID stands for something else in this episode", id=script_id)
            else:
                link["ids"].append({"id": script_id, "stateKey": item["stateKey"], "from": item["from"], "by": by})
                added += 1
        if link != episode.links[key]:
            changed.append(link)
    writes = plan_links(episode_root, episode, changed, current, by=by, at=at, reason=reason, source="plan")
    answer = {"planned": len(seen), "added": added, "held": held, "links": len(changed)}
    return Planned([], writes, answer, {})


# --- which version an episode uses (owner decision 2026-12-19) -----------------------------------------------------


def age_of(record: dict[str, Any], state_key: Any) -> str | None:
    """The age a version belongs to: itself for an age, else the age it modifies. None: the record has no such version."""
    state = next((s for s in record.get("states") or [] if s["stateKey"] == state_key), None)
    if state is None:
        return None
    return state["stateKey"] if state["kind"] == records.AGE else state["modifies"]


def plan_use(episode_root: str, episode: Episode, current: dict[str, dict[str, Any]], *, record_key: str,
             state_key: str, by: str, at: str, reason: str) -> Planned:
    """The owner says which version of a person this episode uses (a bandaged leg, cut hair, or the original again): every
    ID of the episode that stands for the same age of the same record now stands for ``state_key``. Nothing else of the
    link changes, no record changes, and no other episode is touched. Refused: a record this episode does not use
    (``RECORD_UNKNOWN``); a version that is not there, that its paragraphs place (not an ID), or of an age no ID of the
    episode stands for (``USE_STATE``). The version already in use is no change."""
    if record_key not in episode.links:
        raise planner.PlanError("RECORD_UNKNOWN", "this episode does not use that record", key=record_key)
    record = current[record_key]
    age = age_of(record, state_key)
    target = next((s for s in record.get("states") or [] if s["stateKey"] == state_key), None)
    if age is None or target["appliesTo"] != records.BY_IDS:
        raise planner.PlanError(USE_STATE, "the record has no such version an ID can stand for", key=record_key)
    link = copy.deepcopy(episode.links[record_key])
    meant = [entry for entry in link["ids"] if age_of(record, entry["stateKey"]) == age]
    if not meant:
        raise planner.PlanError(USE_STATE, "no ID of this episode stands for that age", key=record_key)
    moved = [entry for entry in meant if entry["stateKey"] != state_key]
    for entry in moved:
        entry.update(stateKey=state_key, by=by)
    writes = plan_links(episode_root, episode, [link], current, by=by, at=at, reason=reason, source="use")
    return Planned([], writes, {"moved": len(moved), "links": 1 if moved else 0}, {})
