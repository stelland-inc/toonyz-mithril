"""Talk to the sandbox for the RC3 eval: projects, glossary, contract priming, jobs and runs (#1073 S3, S8, N3, N4).

Import this module only after ``scripts._sandbox.prepare()`` has run: it loads ``app`` modules, and the guard has to
come first.

Writes go to the sandbox Firestore with the backend's own client (the guard has checked the project), and jobs go
through the sandbox backend's API as the eval admin, as the Next.js proxies do.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app.core import rc3_fidelity
from app.core.rc3_source_version import glossary_digest
from scripts._sandbox import BACKEND_ROOT, Sandbox
from scripts.rc3_eval.case import Case

logger = logging.getLogger(__name__)

STATE_DIR = BACKEND_ROOT / ".rc3_eval"  # run folders and caches; no project state since #1086 S4
PROJECT_TYPE = "text-to-video-rc3"
EDITOR_NAME = "rc3-eval"

POLL_SECONDS = 10
TIMEOUT_SECONDS = 15 * 60
TERMINAL = {"ready": "ready", "failed": "failed", "blocked": "blocked"}

API = "/api/v1"

# #1086 S4: a case's project carries its case ID, and its priming and contract state, on the doc itself.
CASE_FIELD = "rc3EvalCase"
EVAL_FIELD = "rc3Eval"  # {priming: {text_digest, glossary_digest, run_id}, contract_digest, lease}
LEASE_PATH = f"{EVAL_FIELD}.lease"  # #1086 S5: {by, run_id, until}


class RunFailedError(RuntimeError):
    """The run ended without a script (``failed`` or ``blocked``), with the reason it recorded."""

    def __init__(self, status: str, reason: str):
        super().__init__(f"{status}: {reason}")
        self.status = status
        self.reason = reason


class RunTimeoutError(RuntimeError):
    """The run did not finish within the time limit (N4)."""


class AmbiguousProjectError(RuntimeError):
    """More than one eval project matches a case (#1086 S4). A person picks one; the runner never does."""

    def __init__(self, case_id: str, ids: list[str], by: str):
        super().__init__(f"{case_id}: {len(ids)} eval projects match by {by} ({', '.join(ids)}); keep one and remove "
                         f"{CASE_FIELD} or rename the others")
        self.case_id = case_id
        self.ids = ids


class LeasedError(RuntimeError):
    """Another run holds the case's live lease (#1086 S5). The case is skipped, not failed."""

    def __init__(self, by: str, run_id: str, until: datetime):
        super().__init__(f"leased by {by} ({run_id}) until {until.astimezone(UTC):%Y-%m-%d %H:%M:%S}Z")
        self.by = by
        self.run_id = run_id
        self.until = until


def lease_until(repeats: int, now: datetime | None = None) -> datetime:
    """When a lease taken now ends (#1086 S5): the run's timeout for the priming run and for each repeat."""
    return (now or datetime.now(UTC)) + timedelta(seconds=TIMEOUT_SECONDS * (repeats + 1))


def _live_lease(lease: Any, now: datetime) -> bool:
    return isinstance(lease, dict) and isinstance(lease.get("until"), datetime) and lease["until"] > now


class InputMismatchError(RuntimeError):
    """The run was made from other inputs than the case's (N7): ``differs`` names which."""

    def __init__(self, run_id: str, differs: list[str]):
        super().__init__(f"run {run_id} input mismatch: {', '.join(differs)}")
        self.run_id = run_id
        self.differs = differs


def input_mismatch(case: Case, run: dict[str, Any], candidate: str | None = None) -> list[str]:
    """What differs between the run's inputs and the case's (N7): ``paragraph_split``, ``glossary`` and/or
    ``candidate`` (#1077 P5).

    The backend picks the split from its own setting, not from the request, so a case can only check it afterwards.
    ``candidate`` is the candidate 02 text asked for (None: the deployed one). A run records the candidate it used, so a
    run on a deployment with the switch off, or one made before the field was set or cleared, shows up here.
    """
    source = run.get("source") or {}
    differs = []
    ran = (run.get("candidate") or {}).get("name")
    if ran != candidate:
        differs.append(f"candidate (run {ran!r}, asked {candidate!r})")
    if source.get("paragraphSplit") != case.paragraph_split:
        differs.append(f"paragraph_split (run {source.get('paragraphSplit')!r}, case {case.paragraph_split!r})")
    if source.get("glossaryDigest") != case.glossary_digest:
        differs.append("glossary (run's glossaryDigest differs from the case's)")
    return differs


async def _owned_ids(db: Any, field: str, value: str, user_id: str) -> list[str]:
    """IDs of the projects with ``field == value`` owned by ``user_id``, sorted."""
    from google.cloud.firestore_v1.base_query import FieldFilter

    query = (
        db.collection("projects")
        .where(filter=FieldFilter(field, "==", value))
        .where(filter=FieldFilter("ownerId", "==", user_id))
    )
    return sorted(snapshot.id for snapshot in await query.get())


async def find_project(db: Any, user_id: str, case_id: str) -> str | None:
    """The case's eval project (``rc3EvalCase == case_id``, owned by the eval user), or None. Read-only: no adoption
    (#1086 P4). Raises ``AmbiguousProjectError`` when more than one matches."""
    ids = await _owned_ids(db, CASE_FIELD, case_id, user_id)
    if len(ids) > 1:
        raise AmbiguousProjectError(case_id, ids, CASE_FIELD)
    return ids[0] if ids else None


def is_eval_project(data: dict[str, Any] | None, user_id: str) -> bool:
    """#1077 P5 on the doc (#1086 P3): marked with a case and owned by the eval user."""
    return bool(data and data.get(CASE_FIELD) and user_id and data.get("ownerId") == user_id)


def _reason(run: dict[str, Any]) -> str:
    error = run.get("error")
    if isinstance(error, dict):
        return str(error.get("message") or error)
    if run.get("storyIssues"):
        return f"story issues: {run['storyIssues']}"
    return str(error or run.get("status"))


def contract_payload(case: Case) -> dict[str, Any]:
    """The case contract in the shapes ``rc3_fidelity.clean_contract`` takes.

    ``speakerName`` is left out (K4a): the backend's check then matches on the text alone, so how a run's StoryPack
    names a speaker cannot fail a line. The speaker is checked by scoring (K4) from ``speaker_id``.
    """
    return {
        "lockedLines": [
            {"lineId": f"L{i + 1:03d}", "text": line.text, "sourceRef": line.source_ref}
            for i, line in enumerate(case.contract.locked_lines)
        ],
        "requiredMoments": [
            {"momentId": m.id, "sourceRefs": m.source_refs, "description": m.description}
            for m in case.contract.required_moments
        ],
        "dialoguePolicy": case.contract.dialogue_policy or "light_edit",
    }


class SandboxClient:
    def __init__(self, sandbox: Sandbox):
        from app.services.firestore import get_db

        self.sandbox = sandbox
        self.db = get_db()
        self.http = httpx.AsyncClient(
            base_url=sandbox.backend_url,
            headers={"X-Internal-Secret": sandbox.internal_secret, "X-User-Id": sandbox.user_id},
            timeout=httpx.Timeout(60.0),
        )

    async def aclose(self) -> None:
        await self.http.aclose()

    # -- plain reads -------------------------------------------------------------------------------------------

    async def _call(self, method: str, path: str, **kwargs: Any) -> Any:
        response = await self.http.request(method, f"{API}{path}", **kwargs)
        if response.status_code >= 400:
            raise RuntimeError(f"{method} {path} -> {response.status_code}: {response.text[:400]}")
        return response.json()

    async def script_models(self) -> dict[str, Any]:
        """``GET /rc3-script-jobs/models``: what a script job runs on."""
        return await self._call("GET", "/rc3-script-jobs/models")

    async def config(self) -> dict[str, Any]:
        """``GET /rc3-approvals/config``: the deployment's RC3 switches, recorded with every run (N5)."""
        return await self._call("GET", "/rc3-approvals/config")

    async def get_run(self, project_id: str, run_id: str) -> dict[str, Any] | None:
        snapshot = await (
            self.db.collection("projects").document(project_id).collection("rc3Runs").document(run_id).get()
        )
        return snapshot.to_dict() if snapshot.exists else None

    # -- project -----------------------------------------------------------------------------------------------

    async def find_project(self, case_id: str) -> str | None:
        """The case's eval project, or None (read-only; #1086 P4)."""
        return await find_project(self.db, self.sandbox.user_id, case_id)

    async def ensure_project(self, case: Case) -> str:
        """The case's sandbox project (#1086 S4, P1): found by ``rc3EvalCase``; else today's ``eval-<case_id>`` project
        of the eval user, adopted by marking it; else a new one with the fields ``createProject`` writes (S3, S8).

        More than one match either way raises ``AmbiguousProjectError``."""
        user_id = self.sandbox.user_id
        found = await self.find_project(case.case_id)
        if found:
            return found
        name = f"eval-{case.case_id}"
        named = await _owned_ids(self.db, "name", name, user_id)
        if len(named) > 1:
            raise AmbiguousProjectError(case.case_id, named, "name")
        if named:
            await self.db.collection("projects").document(named[0]).update({CASE_FIELD: case.case_id})
            logger.warning("adopted project %s (%s) for %s", named[0], name, case.case_id)
            return named[0]
        ref = self.db.collection("projects").document()
        now = datetime.now(UTC)
        await ref.set(
            {
                "name": name,
                "projectType": PROJECT_TYPE,
                "ownerId": user_id,
                "createdAt": now,
                "updatedAt": now,
                "currentStage": 1,
                CASE_FIELD: case.case_id,
            }
        )
        # A teammate with another eval user gets new projects; say whose projects were searched (#1086 risks).
        logger.warning("no eval project of %s owned by %s; created %s", case.case_id, user_id, ref.id)
        return ref.id

    async def set_candidate(self, project_id: str, name: str | None) -> None:
        """Set (or, with ``None``, clear) the project's ``rc3Candidate`` (#1077 P5, S5).

        Only the runner's own projects are touched (#1086 P3: ``rc3EvalCase`` set and owned by the eval user, read from
        the doc): a PD's project never gets the field. The backend reads it only on the Sandbox with the switch on.
        """
        from google.api_core.exceptions import NotFound
        from google.cloud.firestore_v1 import DELETE_FIELD

        ref = self.db.collection("projects").document(project_id)
        snapshot = await ref.get()
        if not snapshot.exists:
            if name is None:  # clearing a project that is gone is nothing to clear
                return
            raise NotFound(f"project {project_id} not found")
        if not is_eval_project(snapshot.to_dict(), self.sandbox.user_id):
            raise RuntimeError(f"project {project_id} is not an eval runner's project; refusing to set a candidate")
        try:
            await ref.update({"rc3Candidate": DELETE_FIELD if name is None else name})
        except NotFound:
            if name is not None:
                raise

    # -- lease (#1086 S5, P6) ----------------------------------------------------------------------------------

    async def take_lease(
        self, project_id: str, run_id: str, until: datetime, *, by: str, steal: bool = False
    ) -> dict[str, Any] | None:
        """Take ``rc3Eval.lease = {by, run_id, until}`` on the case's project in a transaction.

        A live lease of another run raises ``LeasedError``, unless ``steal``: then it is taken over and returned, so the
        caller can name the holder. An expired lease, or this run's own, is simply replaced. Returns None otherwise.
        """
        from google.api_core.exceptions import NotFound
        from google.cloud import firestore

        ref = self.db.collection("projects").document(project_id)

        async def body(transaction: Any) -> dict[str, Any] | None:
            snapshot = await ref.get(transaction=transaction)
            if not snapshot.exists:
                raise NotFound(f"project {project_id} not found")
            lease = ((snapshot.to_dict() or {}).get(EVAL_FIELD) or {}).get("lease")
            held = lease if _live_lease(lease, datetime.now(UTC)) and lease.get("run_id") != run_id else None
            if held and not steal:
                raise LeasedError(str(held.get("by")), str(held.get("run_id")), held["until"])
            transaction.update(ref, {LEASE_PATH: {"by": by, "run_id": run_id, "until": until}})
            return held

        return await firestore.async_transactional(body)(self.db.transaction())

    async def release_lease(self, project_id: str, run_id: str) -> bool:
        """Remove the lease if this run still holds it (one stolen from it is left alone). Returns whether it did."""
        from google.cloud import firestore
        from google.cloud.firestore_v1 import DELETE_FIELD

        ref = self.db.collection("projects").document(project_id)

        async def body(transaction: Any) -> bool:
            snapshot = await ref.get(transaction=transaction)
            lease = (((snapshot.to_dict() if snapshot.exists else None) or {}).get(EVAL_FIELD) or {}).get("lease")
            if not isinstance(lease, dict) or lease.get("run_id") != run_id:
                return False
            transaction.update(ref, {LEASE_PATH: DELETE_FIELD})
            return True

        return await firestore.async_transactional(body)(self.db.transaction())

    async def write_glossary(self, project_id: str, case: Case) -> bool:
        """Put the case's glossary where the handler reads it. Only ``glossary`` is written, merged (N3).

        Skipped when the stored glossary already has the case's digest. Returns whether it wrote.
        """
        ref = self.db.collection("projects").document(project_id).collection("idConverter").document("data")
        snapshot = await ref.get()
        stored = ((snapshot.to_dict() if snapshot.exists else None) or {}).get("glossary") or []
        if stored and glossary_digest(stored) == case.glossary_digest:
            return False
        await ref.set({"glossary": case.glossary}, merge=True)
        return True

    # -- jobs --------------------------------------------------------------------------------------------------

    async def submit(self, project_id: str, case: Case) -> str:
        """Submit a script job for the case. ``part_index`` and ``source_revision`` stay unset (N3).

        Returns the job ID, which is also the run ID.
        """
        body = await self._call(
            "POST",
            "/rc3-script-jobs/submit",
            json={
                "project_id": project_id,
                "text": case.source_text,
                "brief": case.full_brief(),
                "llm_provider": case.provider,
            },
        )
        return body["job_id"]

    async def wait(
        self, project_id: str, run_id: str, *, poll: float = POLL_SECONDS, timeout: float = TIMEOUT_SECONDS
    ) -> dict[str, Any]:
        """Poll the run doc until it is ``ready`` (N4). Raises ``RunFailedError`` or ``RunTimeoutError``.

        The run doc's ``status`` is what the page reads, so that is what is waited on. Before the worker writes the
        doc, the job's own status is checked, so a job that failed to start does not look like a slow one.
        """
        deadline = time.monotonic() + timeout
        while True:
            run = await self.get_run(project_id, run_id)
            if run:
                status = run.get("status")
                if status == "ready":
                    return run
                if status in TERMINAL:
                    raise RunFailedError(status, _reason(run))
            else:
                job = await self._call("GET", f"/rc3-script-jobs/{run_id}/status")
                if job.get("status") in ("failed", "cancelled"):
                    error = job.get("error") or {}
                    raise RunFailedError(
                        job["status"], str(error.get("message") or error or f"job {job['status']} before a run began")
                    )
            if time.monotonic() >= deadline:
                raise RunTimeoutError(f"run {run_id} not ready after {timeout:.0f}s")
            await asyncio.sleep(poll)

    # -- priming -----------------------------------------------------------------------------------------------

    async def prime(self, case: Case, project_id: str) -> dict[str, Any]:
        """Make the case's project (from ``ensure_project``) ready for scored runs (S3). Returns what was done.

        1. The glossary goes in first, so the handler finds it as in production.
        2. One unscored run is made, unless one already exists for this ``(text, glossary)`` pair. A contract is
           stamped only by a run of its exact text (Fact 4), so this run is what the contract is saved against.
        3. The contract is saved with that run's ID, unless the project already has this contract.

        What was primed is read from and written to the project's ``rc3Eval`` map (#1086 P2), by field path, so the
        other keys of the map (the lease) are left alone.
        """
        from google.cloud.firestore_v1 import DELETE_FIELD

        ref = self.db.collection("projects").document(project_id)
        snapshot = await ref.get()
        state = ((snapshot.to_dict() if snapshot.exists else None) or {}).get(EVAL_FIELD) or {}
        contract_digest = state.get("contract_digest")
        did: dict[str, Any] = {"project_id": project_id}
        did["glossary_written"] = await self.write_glossary(project_id, case)

        text_digest = rc3_fidelity.text_digest(case.source_text)
        priming = state.get("priming") or {}
        if priming.get("text_digest") != text_digest or priming.get("glossary_digest") != case.glossary_digest:
            run_id = await self.submit(project_id, case)
            run = await self.wait(project_id, run_id)
            # A contract saved against a run cut into other paragraphs would point its refs at the wrong text, and
            # the backend would stamp it all the same. Stop here, before anything is recorded as primed.
            differs = input_mismatch(case, run)
            if differs:
                raise InputMismatchError(run_id, differs)
            priming = {"text_digest": text_digest, "glossary_digest": case.glossary_digest, "run_id": run_id}
            # A new text is a new story for the contract.
            await ref.update({f"{EVAL_FIELD}.priming": priming, f"{EVAL_FIELD}.contract_digest": DELETE_FIELD})
            contract_digest = None
            did["primed_with"] = run_id

        payload = contract_payload(case)
        ids = {p["id"] for p in case.paragraphs}
        digest = rc3_fidelity.clean_contract(payload, ids)["digest"]
        if contract_digest != digest:
            body = await self._call(
                "PUT",
                "/rc3-fidelity",
                json={
                    "project_id": project_id,
                    "part_index": 0,
                    "run_id": priming["run_id"],
                    "locked_lines": payload["lockedLines"],
                    "required_moments": payload["requiredMoments"],
                    "dialogue_policy": payload["dialoguePolicy"],
                    "editor_name": EDITOR_NAME,
                },
            )
            # The backend cleans the contract against the priming run's paragraphs and drops refs it doesn't have.
            # A different digest means it stored something other than the case's contract; don't record it as saved.
            stored = (body or {}).get("contract") or {}
            if stored.get("digest") != digest:
                raise RuntimeError(
                    f"contract for {case.case_id} stored with digest {stored.get('digest')!r}, expected {digest!r}: "
                    "the backend dropped part of it (refs not in the priming run's paragraphs?)"
                )
            await ref.update({f"{EVAL_FIELD}.contract_digest": digest})
            did["contract_saved"] = digest
        return did
