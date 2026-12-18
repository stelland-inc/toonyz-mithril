"""Step 3 cards carried between the episodes of a series (owner decision 2026-12-19): the reads and the writes. The rules are
``app/core/rc3_step3_carry.py``'s.

**Whose cards.** A project's series is written by the browser, so it is never taken as proof of anything: an episode is
read only when its ``ownerId`` is the very person who asks, and they own this project too (the route checked that).
Nothing of an earlier episode is ever written.

**When.** The page asks right after an episode's first cards are made, and the person can ask again later ("Bring in the
cards from episode 2"). Asking twice changes nothing: a field that holds a decision is left alone, and a version that came
over once keeps its key.

``projects/{id}/rc3Step3/carry`` notes which episode each card came from, for the page to say.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime
from typing import Any

from app.core import rc3_step3_access as access
from app.core import rc3_step3_carry as core
from app.core import rc3_step3_versions as versions
from app.services import rc3_step3_store as store_module

logger = logging.getLogger(__name__)

MOST_EPISODES = 12  # earlier episodes read for one request, the nearest first


def note_path(project_id: str) -> str:
    return f"projects/{project_id}/rc3Step3/carry"


def _order(project: dict[str, Any], project_id: str) -> tuple[float, str]:
    made = project.get("createdAt")
    if isinstance(made, datetime):
        at = made.timestamp()
    elif isinstance(made, (int, float)) and not isinstance(made, bool):
        at = made / 1000 if made > 1e11 else float(made)
    else:
        at = 0.0
    return at, project_id


def earlier_of(project_id: str, episodes: dict[str, dict[str, Any]], uid: str) -> list[str]:
    """The episodes before this one, the nearest first: by their numbers when this one and they have one, else by when
    they were made. Only those ``uid`` owns."""
    this = episodes[project_id]
    number = this.get("episodeNumber")

    def before(other_id: str, other: dict[str, Any]) -> bool:
        if isinstance(number, int) and isinstance(other.get("episodeNumber"), int):
            return other["episodeNumber"] < number
        return _order(other, other_id) < _order(this, project_id)

    found = [(i, p) for i, p in episodes.items() if i != project_id and p.get("ownerId") == uid and before(i, p)
             and i not in access.FROZEN_PROJECTS and not p.get("archivedAt") and p.get("copyStatus") in (None, "ready")]
    found.sort(key=lambda item: (item[1].get("episodeNumber") if isinstance(item[1].get("episodeNumber"), int) and
                                 isinstance(number, int) else -1, *_order(item[1], item[0])), reverse=True)
    return [i for i, _ in found]


async def episodes(client: Any, project_id: str, uid: str) -> dict[str, dict[str, Any]]:
    """The projects of this project's series (itself among them), by ID; {} when it is in none, or is not ``uid``'s."""
    snapshot = await client.document(f"projects/{project_id}").get()
    project = (snapshot.to_dict() or {}) if snapshot.exists else {}
    series = project.get("seriesId")
    if project.get("ownerId") != uid or not isinstance(series, str) or not series:
        return {}
    found = {project_id: project}
    async for doc in client.collection("projects").where("seriesId", "==", series).stream():
        data = doc.to_dict() or {}
        if doc.id != project_id and data.get("seriesId") == series:
            found[doc.id] = data
    return found


async def plan(client: Any, store: store_module.Rc3Step3Store, project_id: str, uid: str,
               only: list[str] | None = None) -> list[dict[str, Any]]:
    """For each person of this episode: the nearest earlier episode that knows them and has something to bring, with the
    operations that bring it. Read only."""
    around = await episodes(client, project_id, uid)
    order = earlier_of(project_id, around, uid) if around else []
    if not order:
        return []
    mine = await store.read_for_package(f"projects/{project_id}")
    waiting = {key: versions.current(history) for key, history in mine.histories.items()
               if history is not None and (only is None or key in only)}
    out: list[dict[str, Any]] = []
    for from_project in order[:MOST_EPISODES]:
        if not waiting:
            break
        try:
            read = await store.read_for_package(f"projects/{from_project}")
        except Exception:  # noqa: BLE001 - one episode that cannot be read never hides the others
            logger.warning("[STEP3-CARRY] %s: episode %s could not be read", project_id, from_project, exc_info=True)
            continue
        people = {key: core.content_of(history) for key, history in read.histories.items() if history is not None}
        known = [content for content in people.values() if content is not None]
        for key in sorted(waiting):
            earlier = core.same_person(waiting[key], known)
            if earlier is None:
                continue
            ops, use = core.plan(project_id, waiting[key], from_project, earlier,
                                 core.states_used(read.links[earlier["recordKey"]]))
            if ops:
                use = [s for s in use if any(o.get("stateKey") == s for o in ops)]
                out.append({"recordKey": key, "fromProjectId": from_project, "ops": ops, "use": use,
                            "title": str(around[from_project].get("name") or "")[:200],
                            "episodeNumber": around[from_project].get("episodeNumber")})
            # The nearest episode that knows them decides, also when it has nothing more to bring.
            del waiting[key]
    return out


def offer(found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What the page is told of a plan: who can be brought in, and from where."""
    return [{"recordKey": f["recordKey"], "fromProjectId": f["fromProjectId"], "title": f["title"],
             "episodeNumber": f["episodeNumber"], "fields": sum(o["op"] not in ("addState", "sheet") for o in f["ops"]),
             "versions": sum(o["op"] == "addState" for o in f["ops"])} for f in found]


async def note(client: Any, project_id: str) -> dict[str, Any]:
    """Which episode each card came from: ``{recordKey: {fromProjectId, title, episodeNumber, at}}``."""
    snapshot = await client.document(note_path(project_id)).get()
    cards = ((snapshot.to_dict() or {}) if snapshot.exists else {}).get("cards")
    return cards if isinstance(cards, dict) else {}


async def carry(client: Any, store: store_module.Rc3Step3Store, project_id: str, uid: str, session_ref: str | None,
                only: list[str] | None = None) -> dict[str, Any]:
    """Bring in what earlier episodes decided, in the owner's name. ``carried``: the cards, as ``offer`` tells them;
    ``notWritten``: cards that changed meanwhile or that the Store refused, which stay as they were."""
    root, by = f"projects/{project_id}", f"owner:{uid}"
    carried, missed = [], 0
    for item in await plan(client, store, project_id, uid, only):
        key = item["recordKey"]
        read = await store.read_record(root, key)
        decisions = read.history["head"]["decisions"] if read.history else 0
        what = hashlib.sha256(json.dumps([key, decisions, item["fromProjectId"], item["ops"]], sort_keys=True,
                                         ensure_ascii=False).encode()).hexdigest()[:32]
        reason = f"Carried over from the earlier episode {item['title'] or item['fromProjectId']}"[:900]
        result = await store.submit(json.dumps(
            {"requestId": f"carry_{what}", "kind": "change", "recordKey": key, "reason": reason, "decisions": decisions,
             "ops": item["ops"]}, ensure_ascii=False).encode("utf-8"), root=root, by=by)
        if result.outcome not in (store_module.WRITTEN, store_module.REPEAT):
            logger.warning("[STEP3-CARRY] %s/%s from %s: not written: %s", root, key, item["fromProjectId"], result.code)
            missed += 1
            continue
        carried.append(item)
        for state_key in item["use"] if session_ref else []:
            now = await store.read_for_package(root)
            record = versions.current(now.histories[key])
            if not core.still_original(record, now.links[key], state_key):
                continue
            used = await store.submit_links({"requestId": f"use_{what[:24]}_{state_key[-12:]}", "kind": store_module.USE,
                                             "reason": reason, "recordKey": key, "stateKey": state_key},
                                            root=root, by=by, session_ref=session_ref)
            if used.outcome not in (store_module.WRITTEN, store_module.REPEAT):
                logger.warning("[STEP3-CARRY] %s/%s: version %s not used: %s", root, key, state_key, used.code)
    if carried:
        at = datetime.now(UTC).isoformat()
        cards = {**await note(client, project_id), **{i["recordKey"]: {
            "fromProjectId": i["fromProjectId"], "title": i["title"], "episodeNumber": i["episodeNumber"], "at": at}
            for i in carried}}
        await client.document(note_path(project_id)).set({"cards": cards})
    return {"carried": offer(carried), "notWritten": missed}
