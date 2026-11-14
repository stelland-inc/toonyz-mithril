"""RC4 E0b (design §4.12, D8): the Background Bible store. It writes **only** under a Bible root's own
collections (``environments``, ``backgroundBindings``, ``bibleRuns``) of ``series/{s}`` or, for a project with
no series, ``projects/{p}``. Existing background sheets, place records, runs, storyboards and every other
record are read by ID and never written.

- ``plan`` compares a draft with what is stored. It creates what is missing, updates a **draft** that changed,
  and skips anything approved or deprecated. A re-run that changes nothing plans nothing.
- ``apply`` writes a plan in batches. A new doc uses ``create``, which fails rather than overwriting.
- ``install_bible_guard`` makes every other Firestore write in the process raise.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable
from typing import Any

from app.core import rc3_bible_bindings as bindings
from app.core import rc3_bible_drafts as drafts

BIBLE_COLLECTIONS = ("environments", "backgroundBindings", "bibleRuns")
BATCH_LIMIT = 400
_MISSING = object()


class BibleWriteRefusedError(RuntimeError):
    """A write outside the Bible, or a delete, attempted while the guard is installed."""


def is_bible_path(path: str, roots: Iterable[str]) -> bool:
    """True when ``path`` is inside one of the roots' Bible collections."""
    path = str(path or "").strip("/")
    return any(path == f"{root}/{c}" or path.startswith(f"{root}/{c}/") for root in roots for c in BIBLE_COLLECTIONS)


def install_bible_guard(roots: Iterable[str]) -> Callable[[], None]:
    """Make every Firestore write outside ``roots``' Bible collections raise, and every delete, collection
    ``add``, bulk writer and transaction. Returns the function that removes the guard."""
    from google.cloud.firestore_v1 import (
        async_batch,
        async_client,
        async_collection,
        async_document,
        batch,
        collection,
        document,
    )

    allowed = tuple(roots)
    saved: list[tuple[Any, str, Any]] = []

    def patch(cls: Any, name: str, new: Any) -> None:
        saved.append((cls, name, cls.__dict__.get(name, _MISSING)))
        setattr(cls, name, new)

    def doc_write(original: Any, name: str) -> Any:
        def wrapped(self: Any, *a: Any, **k: Any) -> Any:
            if name == "delete" or not is_bible_path(self.path, allowed):
                raise BibleWriteRefusedError(f"E0b writes only to the Bible: refused {name} {self.path}")
            return original(self, *a, **k)
        return wrapped

    def batch_write(original: Any, name: str) -> Any:
        def wrapped(self: Any, reference: Any, *a: Any, **k: Any) -> Any:
            if name == "delete" or not is_bible_path(reference.path, allowed):
                raise BibleWriteRefusedError(f"E0b writes only to the Bible: refused batch {name} {reference.path}")
            return original(self, reference, *a, **k)
        return wrapped

    def refuse(name: str) -> Any:
        def wrapped(*_a: Any, **_k: Any) -> Any:
            raise BibleWriteRefusedError(f"E0b never uses {name}")
        return wrapped

    for cls in (document.DocumentReference, async_document.AsyncDocumentReference):
        for name in ("set", "update", "create", "delete"):
            patch(cls, name, doc_write(getattr(cls, name), name))
    for cls in (batch.WriteBatch, async_batch.AsyncWriteBatch):
        for name in ("set", "update", "create", "delete"):
            patch(cls, name, batch_write(getattr(cls, name), name))
    for cls in (collection.CollectionReference, async_collection.AsyncCollectionReference):
        patch(cls, "add", refuse("collection add"))
    for name in ("bulk_writer", "transaction"):
        patch(async_client.AsyncClient, name, refuse(name))

    def remove() -> None:
        for cls, name, previous in reversed(saved):
            if previous is _MISSING:
                delattr(cls, name)
            else:
                setattr(cls, name, previous)

    return remove


def digest(data: dict[str, Any] | None) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str, ensure_ascii=False).encode("utf-8")).hexdigest()


class BibleStore:
    def __init__(self, db: Any):
        self.db = db

    async def _get(self, path: str) -> dict[str, Any] | None:
        snapshot = await self.db.document(path).get()
        return snapshot.to_dict() if snapshot.exists else None

    async def bindings_in(self, root: str, field: str, value: str) -> list[dict[str, Any]]:
        from google.cloud.firestore_v1.base_query import FieldFilter

        query = self.db.collection(f"{root}/backgroundBindings").where(filter=FieldFilter(field, "==", value))
        return [d.to_dict() async for d in query.stream()]

    async def _spatial(self, path: str, new: dict[str, Any], what: str, plan: dict[str, Any]) -> None:
        current = await self._get(path)
        if current is None:
            plan["ops"].append({"op": "create", "path": path, "data": new, "what": what})
        elif drafts.comparable(current) == drafts.comparable(new):
            plan["unchanged"].append(path)
        elif ((current.get("approval") or {}).get("state") or "draft") == "draft":
            kept = {k: current[k] for k in ("createdAt", "createdBy") if k in current}
            plan["ops"].append({"op": "update", "path": path, "data": {**new, **kept}, "what": what})
        else:
            plan["skipped"].append({"path": path, "reason": f"{what} is {(current.get('approval') or {}).get('state')}"})

    async def plan(self, draft: dict[str, Any], by: str, at: str) -> dict[str, Any]:
        """What writing ``draft`` would change: ``{root, placeKey, ops, unchanged, skipped, conflicts}``."""
        root, environment, room = draft["root"], draft["environment"], draft["room"]
        plan: dict[str, Any] = {"root": root, "placeKey": draft["placeKey"], "ops": [], "unchanged": [],
                                "skipped": [], "conflicts": []}
        env_path = f"{root}/environments/{environment['envId']}"
        stored_env = await self._get(env_path)
        if stored_env and ((stored_env.get("approval") or {}).get("state") or "draft") != "draft":
            plan["skipped"].append({"path": env_path, "reason": "the environment is no longer a draft: E0b leaves it"})
            return plan
        room_path = f"{env_path}/rooms/{room['roomId']}"
        room = drafts.carry_master_selection(await self._get(room_path), room)  # the PD's, never migration's
        await self._spatial(env_path, environment, "environment", plan)
        await self._spatial(room_path, room, "room", plan)
        await self._spatial(f"{room_path}/versions/1", draft["version"], "layout version", plan)
        for view in draft["views"]:
            await self._spatial(f"{env_path}/views/{view['viewId']}", view, "view", plan)

        for item in draft["bindings"]:
            new, entry = item["binding"], item["entry"]
            path = f"{root}/backgroundBindings/{new['bindingId']}"
            current = await self._get(path)
            if current is None:
                clash = bindings.multi_room_refusal(new, await self.bindings_in(root, "backgroundId", new["backgroundId"]))
                if clash:
                    plan["conflicts"].append(clash)
                    continue
                plan["ops"].append({"op": "create", "path": path, "data": new, "what": "binding"})
                plan["ops"].append({"op": "create", "path": f"{path}/versions/1", "data": entry, "what": "binding version"})
            elif current.get("state") != "draft":
                plan["skipped"].append({"path": path, "reason": f"the binding is {current.get('state')}: E0b leaves it"})
            else:
                # Migration refreshes only what it derives; a PD's role or multi-room note on a draft stays.
                updated, change = bindings.update_draft(
                    current, {"evidenceGroup": new["evidenceGroup"], "basis": new["basis"]}, by, at,
                    "E0b re-run: evidence refreshed from the existing sheets")
                if change is None:
                    plan["unchanged"].append(path)
                else:
                    plan["ops"].append({"op": "update", "path": path, "data": updated, "what": "binding"})
                    plan["ops"].append({"op": "create", "path": f"{path}/versions/{change['version']}", "data": change,
                                        "what": "binding version"})
        stored_room_bindings = await self.bindings_in(root, "roomId", room["roomId"])
        planned = {i["binding"]["bindingId"]: i["binding"] for i in draft["bindings"]}
        merged = {b["bindingId"]: b for b in stored_room_bindings}
        for bid, b in planned.items():
            merged.setdefault(bid, b)
        plan["conflicts"] += [c for c in bindings.conflicts(list(merged.values())) if c["code"] == "ROOM_MULTIPLE_MASTERS"]
        return plan

    async def _where(self, collection_path: str, field: str, value: str) -> list[dict[str, Any]]:
        from google.cloud.firestore_v1.base_query import FieldFilter

        query = self.db.collection(collection_path).where(filter=FieldFilter(field, "==", value))
        return [d.to_dict() async for d in query.stream()]

    async def recommend(self, root: str, env_id: str, room_id: str, group: str, reasons: list[str], source: str,
                        by: str, at: str) -> dict[str, Any]:
        """A plan that records ``group`` as the room's provisional master candidate (design §4.12). Touches
        only the room doc; empty when the same recommendation is already recorded."""
        env_path = f"{root}/environments/{env_id}"
        room_path = f"{env_path}/rooms/{room_id}"
        room = await self._get(room_path)
        plan: dict[str, Any] = {"root": root, "placeKey": None, "ops": [], "unchanged": [], "skipped": [],
                                "conflicts": [], "evidence": None}
        if room is None:
            plan["skipped"].append({"path": room_path, "reason": "no such room"})
            return plan
        plan["placeKey"] = ((await self._get(env_path)) or {}).get("placeKey")
        version = await self._get(f"{room_path}/versions/{room.get('currentVersion') or 1}") or {}
        evidence = drafts.group_evidence(room, version, await self._where(f"{env_path}/views", "roomId", room_id))
        plan["evidence"] = evidence
        current = (room.get("masterSelection") or {}).get("recommendation") or {}
        if (current.get("group"), current.get("reasons")) == (group, list(reasons)):
            plan["unchanged"].append(room_path)
            return plan
        updated = drafts.recommend_master(room, group, reasons, evidence, source, by, at)
        plan["ops"].append({"op": "update", "path": room_path, "data": updated, "what": "room master recommendation",
                            "before": room.get("masterSelection"), "after": updated["masterSelection"]})
        return plan

    async def apply(self, plans: list[dict[str, Any]], run: dict[str, Any]) -> list[str]:
        """Write the plans' ops, then one run record per root that changed. Returns the written paths."""
        from google.cloud.firestore_v1 import SERVER_TIMESTAMP

        ops = [op for p in plans for op in p["ops"]]
        written = []
        for i in range(0, len(ops), BATCH_LIMIT):
            batch = self.db.batch()
            for op in ops[i:i + BATCH_LIMIT]:
                ref = self.db.document(op["path"])
                if op["op"] == "create":
                    batch.create(ref, op["data"])
                else:
                    batch.set(ref, op["data"])
                written.append(op["path"])
            await batch.commit()
        for root in sorted({p["root"] for p in plans if p["ops"]}):
            mine = [p for p in plans if p["root"] == root]
            record = {
                **run, "root": root, "places": [p["placeKey"] for p in mine],
                "created": [o["path"] for p in mine for o in p["ops"] if o["op"] == "create"],
                "updated": [o["path"] for p in mine for o in p["ops"] if o["op"] == "update"],
                "changes": [{"path": o["path"], "what": o["what"], "before": o["before"], "after": o["after"]}
                            for p in mine for o in p["ops"] if "before" in o],
                "unchanged": sum(len(p["unchanged"]) for p in mine),
                "skipped": [s for p in mine for s in p["skipped"]],
                "conflicts": [c for p in mine for c in p["conflicts"]],
                "recordedAt": SERVER_TIMESTAMP,
            }
            path = f"{root}/bibleRuns/{run['runId']}"
            await self.db.document(path).create(record)
            written.append(path)
        return written
