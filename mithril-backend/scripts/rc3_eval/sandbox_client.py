"""Talk to the sandbox for the RC3 eval: projects, glossary, contract priming, jobs and runs (#1073 S3, S8, N3, N4).

Import this module only after ``scripts._sandbox.prepare()`` has run: it loads ``app`` modules, and the guard has to
come first.

Writes go to the sandbox Firestore with the backend's own client (the guard has checked the project), and jobs go
through the sandbox backend's API as the eval admin, as the Next.js proxies do.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core import rc3_fidelity
from app.core.rc3_source_version import glossary_digest
from scripts._sandbox import BACKEND_ROOT, Sandbox
from scripts.rc3_eval.case import Case

logger = logging.getLogger(__name__)

STATE_DIR = BACKEND_ROOT / ".rc3_eval"
PROJECTS_FILE = STATE_DIR / "projects.json"
PROJECT_TYPE = "text-to-video-rc3"
EDITOR_NAME = "rc3-eval"

POLL_SECONDS = 10
TIMEOUT_SECONDS = 15 * 60
TERMINAL = {"ready": "ready", "failed": "failed", "blocked": "blocked"}

API = "/api/v1"


class RunFailedError(RuntimeError):
    """The run ended without a script (``failed`` or ``blocked``), with the reason it recorded."""

    def __init__(self, status: str, reason: str):
        super().__init__(f"{status}: {reason}")
        self.status = status
        self.reason = reason


class RunTimeoutError(RuntimeError):
    """The run did not finish within the time limit (N4)."""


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


def _load_state() -> dict[str, Any]:
    if PROJECTS_FILE.exists():
        return json.loads(PROJECTS_FILE.read_text(encoding="utf-8"))
    return {}


def _save_state(state: dict[str, Any]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    PROJECTS_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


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
        self.state = _load_state()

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

    async def ensure_project(self, case: Case) -> str:
        """The case's sandbox project, created once with the fields ``createProject`` writes (S3, S8)."""
        entry = self.state.get(case.case_id) or {}
        project_id = entry.get("project_id")
        if project_id:
            if (await self.db.collection("projects").document(project_id).get()).exists:
                return project_id
            logger.warning("project %s of %s is gone; creating a new one", project_id, case.case_id)
            entry = {}  # a new project has no priming
        ref = self.db.collection("projects").document()
        now = datetime.now(UTC)
        await ref.set(
            {
                "name": f"eval-{case.case_id}",
                "projectType": PROJECT_TYPE,
                "ownerId": self.sandbox.user_id,
                "createdAt": now,
                "updatedAt": now,
                "currentStage": 1,
            }
        )
        self.state[case.case_id] = {"project_id": ref.id}
        _save_state(self.state)
        return ref.id

    async def set_candidate(self, project_id: str, name: str | None) -> None:
        """Set (or, with ``None``, clear) the project's ``rc3Candidate`` (#1077 P5, S5).

        Only projects this runner created (the ones in its state file, named ``eval-*``) are touched: a PD's project
        never gets the field. The backend reads it only on the Sandbox with the switch on.
        """
        if project_id not in {entry.get("project_id") for entry in self.state.values()}:
            raise RuntimeError(f"project {project_id} was not created by the eval runner; refusing to set a candidate")
        from google.api_core.exceptions import NotFound
        from google.cloud.firestore_v1 import DELETE_FIELD

        try:
            await self.db.collection("projects").document(project_id).update(
                {"rc3Candidate": DELETE_FIELD if name is None else name}
            )
        except NotFound:
            if name is not None:  # clearing a project that is gone is nothing to clear; ensure_project makes a new one
                raise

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

    async def prime(self, case: Case) -> dict[str, Any]:
        """Make the case's project ready for scored runs (S3). Returns what was done.

        1. The glossary goes in first, so the handler finds it as in production.
        2. One unscored run is made, unless one already exists for this ``(text, glossary)`` pair. A contract is
           stamped only by a run of its exact text (Fact 4), so this run is what the contract is saved against.
        3. The contract is saved with that run's ID, unless the project already has this contract.
        """
        project_id = await self.ensure_project(case)
        entry = self.state[case.case_id]
        did: dict[str, Any] = {"project_id": project_id}
        did["glossary_written"] = await self.write_glossary(project_id, case)

        text_digest = rc3_fidelity.text_digest(case.source_text)
        priming = entry.get("priming") or {}
        if priming.get("text_digest") != text_digest or priming.get("glossary_digest") != case.glossary_digest:
            run_id = await self.submit(project_id, case)
            run = await self.wait(project_id, run_id)
            # A contract saved against a run cut into other paragraphs would point its refs at the wrong text, and
            # the backend would stamp it all the same. Stop here, before anything is recorded as primed.
            differs = input_mismatch(case, run)
            if differs:
                raise InputMismatchError(run_id, differs)
            priming ={"text_digest": text_digest, "glossary_digest": case.glossary_digest, "run_id": run_id}
            entry["priming"] = priming
            entry.pop("contract_digest", None)  # a new text is a new story for the contract
            _save_state(self.state)
            did["primed_with"] = run_id

        payload = contract_payload(case)
        ids = {p["id"] for p in case.paragraphs}
        digest = rc3_fidelity.clean_contract(payload, ids)["digest"]
        if entry.get("contract_digest") != digest:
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
            entry["contract_digest"] = digest
            _save_state(self.state)
            did["contract_saved"] = digest
        return did
