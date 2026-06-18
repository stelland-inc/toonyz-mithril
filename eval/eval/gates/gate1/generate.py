"""Gate 1 generation harness: drive held-out titles through the StoryAdaptation backend.

Submits each held-out project in two A/B configs (rag_on / control), polls until
completed or failed, persists ModelRun JSON per project, and writes a manifest.

Uses urllib.request (stdlib) only — no httpx dependency required.
"""
from __future__ import annotations

import json
import logging
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from eval.gates.gate1.schema import StoryAdaptationDocument, make_model_run

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Episode loader
# ---------------------------------------------------------------------------


def load_episode_text(project_id: str, episodes_dir: Path) -> tuple[str, str]:
    """Return ``(source_text, genre_hint)`` for *project_id*.

    Looks for ``{episodes_dir}/{project_id}.json``.  Prefers ``source_text_en``;
    falls back to ``source_text_ko``.  Returns ``("", "")`` when the file is
    missing or has no source text fields.
    """
    path = episodes_dir / f"{project_id}.json"
    if not path.exists():
        logger.warning("Episode file not found: %s", path)
        return ("", "")

    raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    text = raw.get("source_text_en") or raw.get("source_text_ko") or ""
    genre_hint: str = raw.get("genre", "")
    return (str(text), str(genre_hint))


# ---------------------------------------------------------------------------
# HTTP helpers (stdlib urllib)
# ---------------------------------------------------------------------------


def _http_post(url: str, payload: dict[str, Any], secret: str) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Internal-Secret": secret,
        },
    )
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))  # type: ignore[no-any-return]


def _http_get(url: str, secret: str) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={"X-Internal-Secret": secret},
    )
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))  # type: ignore[no-any-return]


# ---------------------------------------------------------------------------
# Submit + poll
# ---------------------------------------------------------------------------


def _submit_job(
    *,
    backend_url: str,
    secret: str,
    project_id: str,
    text: str,
    genre_hint: str,
    skip_rag: bool,
) -> str:
    """Submit a StoryAdaptation job; return job_id."""
    url = f"{backend_url.rstrip('/')}/api/v1/story-adaptation-jobs/submit"
    payload: dict[str, Any] = {
        "project_id": project_id,
        "text": text,
        "part_index": None,
        "genre_hint": genre_hint,
        "target_duration": "5분",
        "custom_instruction": "",
        "adaptation_mode": "animation",
        "location_entities": [],
        "skip_rag": skip_rag,
        "persist_result": False,
        "api_key": None,
    }
    resp = _http_post(url, payload, secret)
    job_id: str = resp["job_id"]
    return job_id


def _poll_until_done(
    *,
    backend_url: str,
    secret: str,
    job_id: str,
    poll_interval: float,
    timeout_seconds: float,
) -> dict[str, Any]:
    """Poll status until completed/failed/cancelled or timeout. Returns status dict."""
    url = f"{backend_url.rstrip('/')}/api/v1/story-adaptation-jobs/{job_id}/status"
    deadline = time.monotonic() + timeout_seconds
    terminal = {"completed", "failed", "cancelled"}

    while True:
        resp = _http_get(url, secret)
        status: str = resp.get("status", "")
        if status in terminal:
            return resp

        if time.monotonic() >= deadline:
            logger.warning("Job %s timed out after %.0f s", job_id, timeout_seconds)
            return {"status": "failed", "error": "timeout", "job_id": job_id}

        time.sleep(poll_interval)


# ---------------------------------------------------------------------------
# run_id builder
# ---------------------------------------------------------------------------


def _build_run_id(config: str, git_sha: str) -> str:
    ts = datetime.now(tz=timezone.utc).strftime("%Y%m%d_%H%M%S")
    short_sha = git_sha[:8] if len(git_sha) >= 8 else git_sha
    return f"{config}_{short_sha}_{ts}"


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def run_generation(
    *,
    config: Literal["rag_on", "control"],
    backend_url: str,
    internal_secret: str,
    model: str,
    git_sha: str,
    runs_dir: Path | str = "data/runs",
    episodes_dir: Path | str = "data/episodes",
    heldout_split_path: Path | str | None = None,
    poll_interval: float = 2.0,
    timeout_seconds: float = 300.0,
) -> dict[str, Any]:
    """Run the Gate 1 generation harness.

    Returns the manifest dict that was written to disk.
    """
    runs_dir = Path(runs_dir)
    episodes_dir = Path(episodes_dir)

    # --- determine target project IDs ---
    split_path: Path
    if heldout_split_path is not None:
        split_path = Path(heldout_split_path)
    else:
        # canonical path relative to the eval package root
        split_path = Path(__file__).parent.parent.parent.parent / "data" / "gate0" / "heldout_split.json"

    split_raw = json.loads(split_path.read_text(encoding="utf-8"))
    heldout_ids: list[str] = split_raw.get("heldout_project_ids", [])
    if not heldout_ids:
        # empty heldout list → fall back to train ids for smoke-testing
        heldout_ids = split_raw.get("train_project_ids", [])
        logger.info(
            "heldout_project_ids is empty; using train_project_ids for smoke test (%d titles)",
            len(heldout_ids),
        )

    run_id = _build_run_id(config, git_sha)
    run_dir = runs_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    skip_rag = config == "control"
    captured_at = datetime.now(tz=timezone.utc)

    success_count = 0
    fail_count = 0
    processed_ids: list[str] = []

    for project_id in heldout_ids:
        logger.info("[%s] processing %s", config, project_id)
        processed_ids.append(project_id)

        text, genre_hint = load_episode_text(project_id, episodes_dir)

        try:
            job_id = _submit_job(
                backend_url=backend_url,
                secret=internal_secret,
                project_id=project_id,
                text=text,
                genre_hint=genre_hint,
                skip_rag=skip_rag,
            )
            logger.info("[%s] submitted job %s for %s", config, job_id, project_id)
        except (urllib.error.URLError, Exception) as exc:
            logger.error("[%s] submit failed for %s: %s", config, project_id, exc)
            fail_count += 1
            continue

        status_resp = _poll_until_done(
            backend_url=backend_url,
            secret=internal_secret,
            job_id=job_id,
            poll_interval=poll_interval,
            timeout_seconds=timeout_seconds,
        )

        if status_resp.get("status") != "completed":
            logger.warning(
                "[%s] job %s finished with status %s",
                config,
                job_id,
                status_resp.get("status"),
            )
            fail_count += 1
            continue

        # --- build and persist ModelRun ---
        try:
            result_payload = status_resp.get("result") or status_resp
            doc = StoryAdaptationDocument.model_validate(result_payload)
            model_run = make_model_run(
                doc,
                run_id=run_id,
                config=config,
                model=model,
                git_sha=git_sha,
                captured_at=captured_at,
            )
            out_path = run_dir / f"{project_id}.json"
            out_path.write_text(
                model_run.model_dump_json(indent=2), encoding="utf-8"
            )
            success_count += 1
            logger.info("[%s] wrote %s", config, out_path)
        except Exception as exc:
            logger.error("[%s] failed to build ModelRun for %s: %s", config, project_id, exc)
            fail_count += 1

    manifest: dict[str, Any] = {
        "run_id": run_id,
        "config": config,
        "model": model,
        "git_sha": git_sha,
        "captured_at": captured_at.isoformat(),
        "project_ids": processed_ids,
        "success_count": success_count,
        "fail_count": fail_count,
    }
    manifest_path = run_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info("Manifest written to %s", manifest_path)

    return manifest
