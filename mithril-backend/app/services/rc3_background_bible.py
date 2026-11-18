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
        stored_room = await self._get(room_path)
        if drafts.owner_decided(stored_room):
            plan["skipped"].append({"path": room_path, "reason": "the owner has decided on this room: migration leaves it"})
            return plan
        room = drafts.carry_decisions(stored_room, room)  # decision fields are the owner's, never migration's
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
                # Migration refreshes only what it derives; the owner's role or multi-room note on a draft stays.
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

    async def _list(self, collection_path: str) -> list[dict[str, Any]]:
        return [d.to_dict() async for d in self.db.collection(collection_path).stream()]

    async def rooms_by_place(self, root: str) -> dict[str, dict[str, Any]]:
        """Read only. ``{placeId: {envId, roomId, layoutVersion, approval, zones, version, connections}}`` for every
        room of a Bible root (any approval state), by the environment's ``placeIds``. For the Scene State
        engine (E1) and constrained staging's ``room_context``."""
        out: dict[str, dict[str, Any]] = {}
        for env in await self._list(f"{root}/environments"):
            env_id = env.get("envId")
            if not env_id:
                continue
            for room in await self._list(f"{root}/environments/{env_id}/rooms"):
                room_id = room.get("roomId")
                current = int(room.get("currentVersion") or 1)
                version = await self._get(f"{root}/environments/{env_id}/rooms/{room_id}/versions/{current}") or {}
                entry = {"envId": env_id, "roomId": room_id, "layoutVersion": current,
                         "approval": (room.get("approval") or {}).get("state"),
                         "zones": [z.get("zoneId") for z in version.get("zones") or [] if z.get("zoneId")],
                         "version": version, "connections": []}
                for place_id in env.get("placeIds") or []:
                    out.setdefault(place_id, entry)
        return out

    async def camera_room(self, root: str, env_id: str, room_id: str) -> dict[str, Any]:
        """RC4 E3-3 (T-3): read only. ``{room, views}``: the room doc (its ``masterSelection``) and the room's views
        (each with its own approval), for the camera's covering-view choice. No checks, decisions or bindings."""
        env_path = f"{root}/environments/{env_id}"
        return {"room": await self._get(f"{env_path}/rooms/{room_id}") or {},
                "views": await self._where(f"{env_path}/views", "roomId", room_id)}

    async def owner_of(self, root: str) -> str | None:
        """T1: the Environment Owner is the ``ownerId`` of the series doc, or of the project doc without a series."""
        return ((await self._get(root)) or {}).get("ownerId")

    async def room_context(self, root: str, env_id: str, room_id: str) -> dict[str, Any]:
        """Everything a decision reads: the room, environment, layout versions, views, bindings, decision log,
        the owner, and the per-group evidence. The reads are here; ``assemble_context`` shapes them (RC4 E2-2: the
        transactional path reads the same documents inside a transaction and shapes them the same way)."""
        from app.core import rc3_bible_views as bible_views

        env_path = f"{root}/environments/{env_id}"
        room_path = f"{env_path}/rooms/{room_id}"
        room = await self._get(room_path)
        versions = await self._list(f"{room_path}/versions")
        # RC4 E2-6: each view carries its newest check (``…/views/{viewId}/checks``), read, never stored on the view.
        views = [{**v, "latestCheck": bible_views.latest_check(
                     await self._list(f"{env_path}/views/{v['viewId']}/checks") if v.get("viewId") else [])}
                 for v in await self._where(f"{env_path}/views", "roomId", room_id)]
        env = await self._get(env_path)
        room_bindings = await self.bindings_in(root, "roomId", room_id)
        decision_log = await self._list(f"{room_path}/decisions")
        return assemble_context(root, env_id, room_id, room=room, env=env, versions=versions, views=views,
                                room_bindings=room_bindings, decisions=decision_log,
                                owner_id=await self.owner_of(root))

    async def decide(self, root: str, env_id: str, room_id: str, action: str, by: str, at: str,
                     **args: Any) -> dict[str, Any]:
        """A plan for one decision (design §4.12): the room, environment, layout versions, binding versions and
        the decision-log entry it writes. Refusals raise ``BindingError``; a no-op plans nothing.

        RC4 E2-1: ``approve`` and ``approve_change`` take the owner's ``checklist`` (and an ``override_reason`` for
        an open check); the approval checks are computed here from the version and the room's views.
        ``propose_change`` without an ``impact`` gets the review module's assessment. The planning itself is
        ``plan_decision`` (pure), shared with the transactional path (RC4 E2-2). It stays a method of this class:
        it touches a binding version's ``entry``, a Bible key the P4-F closure guard classifies through
        ``BibleStore`` as another namespace, not scene-graph state."""
        return self.plan_decision(await self.room_context(root, env_id, room_id), root, action, by, at, **args)

    @staticmethod
    def plan_decision(ctx: dict[str, Any], root: str, action: str, by: str, at: str, **args: Any) -> dict[str, Any]:
        """The plan of one decision from its context (``room_context`` or the transactional reads): the room,
        environment, layout versions, binding versions and the decision-log entry it writes. Refusals raise
        ``BindingError``; a no-op plans nothing. Pure."""
        from app.core import rc3_bible_decisions as decisions
        from app.core import rc3_bible_review as review

        room, env, versions, rb = ctx["room"], ctx["env"], ctx["versions"], ctx["bindings"]
        plan: dict[str, Any] = {"root": root, "placeKey": (env or {}).get("placeKey"), "ops": [], "unchanged": [],
                                "skipped": [], "conflicts": [], "decision": None, "evidence": ctx["evidence"]}
        if room is None or env is None:
            plan["skipped"].append({"path": ctx["roomPath"], "reason": "no such room"})
            return plan
        owner, nxt = ctx["ownerId"], max(versions or {0: None}) + 1
        if action == "recommend":
            result = decisions.recommend(room, rb, args["group"], args["reasons"], ctx["evidence"], args["source"], by, at)
        elif action == "reject_recommendation":
            result = decisions.reject_recommendation(room, rb, by, owner, at, args["reason"])
        elif action == "select_master":
            base = versions.get(int(room.get("evidenceVersion") or 1)) or {}
            result = decisions.select_master(room, base, ctx["views"], rb, args["group"], by, owner, at, args["reason"],
                                             nxt, view_id=args.get("view_id"))
        elif action == "approve":
            current = versions.get(int(room.get("currentVersion") or 1)) or {}
            result = decisions.approve(room, env, current, rb, by, owner, at, args["reason"],
                                       checklist=args.get("checklist"),
                                       checks=review.approval_checks(current, ctx["views"]),
                                       override_reason=args.get("override_reason"))
        elif action == "propose_change":
            result = decisions.propose_change(room, rb, args["version"], args.get("impact") or review.impact(room, rb),
                                              by, at, args["reason"], nxt)
        elif action == "approve_change":
            pending = versions.get(int(args["version"])) or {"version": args["version"]}
            result = decisions.approve_change(room, pending, rb, by, owner, at, args["reason"],
                                              checklist=args.get("checklist"),
                                              checks=review.approval_checks(pending, ctx["views"]),
                                              override_reason=args.get("override_reason"))
        elif action == "revert":
            result = decisions.revert(room, env, ctx["decisions"], rb, int(args["to"]), by, owner, at, args["reason"])
        elif action in ("propose_objects", "edit_draft_objects"):
            # RC4 E2-4 (Q2, Q3): the owner's wall-order edit, composed here from the room's current version. An approved
            # room gets a pending version (the existing approval lifecycle); a draft room a new current version.
            from app.core import rc3_bible_layout as layout
            from app.core import rc3_bible_read as bible_read

            bindings.require_owner(by, owner)
            approved = (room.get("approval") or {}).get("state") == "approved"
            if action == "propose_objects" and not approved:
                raise bindings.BindingError("NOT_APPROVED", "a draft room is edited directly: edit_draft_objects")
            if action == "edit_draft_objects" and approved:
                raise bindings.BindingError("APPROVED", "an approved room takes a pending change: propose_objects")
            if room.get("pendingVersion"):
                raise bindings.BindingError("PENDING_EXISTS", f"version {room['pendingVersion']} is waiting for the owner")
            base = versions.get(int(room.get("currentVersion") or 1)) or {}
            # RC4 E2-4b (S-1): ``reads`` holds the read records the edit's ``fromRead`` hints name (the transaction
            # loads them); a hint is checked against the suggestions of its read for this base version.
            known_reads, room_id = args.get("reads") or {}, room.get("roomId")

            def read_hint(hint: Any, edited: dict[str, Any], current: dict[str, Any] | None) -> dict[str, str] | None:
                return bible_read.hint_confidence(hint, edited, current, reads=known_reads, base=base,
                                                  room_id=room_id)

            composed = layout.compose_version(base, args["objects"], versions.values(),
                                              kind=args.get("kind") or "correction", reason=args["reason"], by=by,
                                              number=nxt, read_hint=read_hint)
            # The edit's per-object ``changes`` live on the new layout version itself; the decision log needs nothing more.
            if action == "propose_objects":
                result = decisions.propose_change(room, rb, composed, review.impact(room, rb), by, at, args["reason"],
                                                  nxt)
            else:
                result = decisions.edit_layout(room, rb, composed, by, owner, at, args["reason"], nxt)
        elif action == "withdraw_change":
            result = decisions.withdraw_change(room, rb, by, owner, at, args["reason"])  # RC4 E2-4 (Q4)
        else:
            raise ValueError(f"unknown action {action!r}")
        if result is None:
            plan["unchanged"].append(ctx["roomPath"])
            return plan
        plan["ops"].append({"op": "update", "path": ctx["roomPath"], "data": result["room"], "what": "room"})
        if result["env"] is not None and drafts.comparable(result["env"]) != drafts.comparable(env):
            plan["ops"].append({"op": "update", "path": ctx["envPath"], "data": result["env"], "what": "environment"})
        for version in result["versions"]:
            n = int(version["version"])
            plan["ops"].append({"op": "update" if n in versions else "create",
                                "path": f"{ctx['roomPath']}/versions/{n}", "data": version, "what": "layout version"})
        for change in result["bindings"]:
            path = f"{root}/backgroundBindings/{change['binding']['bindingId']}"
            plan["ops"].append({"op": "update", "path": path, "data": change["binding"], "what": "binding"})
            plan["ops"].append({"op": "create", "path": f"{path}/versions/{change['entry']['version']}",
                                "data": change["entry"], "what": "binding version"})
        decision = result["decision"]
        plan["ops"].append({"op": "create", "path": f"{ctx['roomPath']}/decisions/{int(decision['n']):04d}",
                            "data": decision, "what": "decision"})
        plan["decision"] = {k: decision[k] for k in ("n", "kind", "by", "at", "reason")}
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


# --- the pure context of a decision, shared by the store and the transactional path (RC4 E2-2) --------------------


def assemble_context(root: str, env_id: str, room_id: str, *, room: dict[str, Any] | None, env: dict[str, Any] | None,
                     versions: Iterable[dict[str, Any]], views: list[dict[str, Any]],
                     room_bindings: list[dict[str, Any]], decisions: Iterable[dict[str, Any]],
                     owner_id: str | None) -> dict[str, Any]:
    """Shape the documents a decision reads into its context: paths, the room, environment, layout versions by
    number, views, bindings, the decision log in order, the owner, and the per-group evidence. Pure."""
    env_path = f"{root}/environments/{env_id}"
    room_path = f"{env_path}/rooms/{room_id}"
    by_number = {int(v["version"]): v for v in versions if v.get("version")}
    context = {
        "envPath": env_path, "roomPath": room_path, "room": room, "env": env,
        "versions": by_number, "views": views, "bindings": room_bindings,
        "decisions": sorted(decisions, key=lambda d: int(d.get("n") or 0)),
        "ownerId": owner_id,
    }
    evidence_version = by_number.get(int((room or {}).get("evidenceVersion") or 1)) or {}
    context["evidence"] = drafts.group_evidence(room, evidence_version, views) if room else {}
    return context
