"""RC3 auto-start: pure logic (#1023).

No Firestore, provider or credit calls. Builds the per-version lock key, the ``autoStart``
record copied onto an auto-started doc, picks the frame approval that completed a storyboard,
and finds an existing doc that already covers an upstream version.
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any, Literal

AutoStage = Literal["direction", "storyboard", "plan"]

# A doc in either state already covers its upstream version; a failed one does not (S4).
BLOCKING_STATUSES = ("running", "ready")


def lock_key(stage: AutoStage, upstream_id: str, digest: str) -> str:
    """Stable lock-doc id for one stage on one upstream version (S3).

    Direction: (run id, scriptDigest). Storyboard: (direction id, directionDigest).
    Plan: (storyboard id, storyboardDigest). The parts are NUL-joined so no two
    different triples can build the same string.
    """
    raw = "\0".join((stage, upstream_id, digest))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def auto_start_record(trigger: str, approval: dict[str, Any] | None) -> dict[str, Any]:
    """The ``autoStart`` field for the new doc, copied from the upstream approval (S5)."""
    approval = approval or {}
    return {
        "trigger": trigger,
        "approvedBy": approval.get("approvedBy"),
        "approvedAt": approval.get("approvedAt"),
    }


def latest_frame_approval(frames: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The frame approval with the latest ``approvedAt`` (the one that completed the set).

    Frames without an approval, or an approval without a time, are ignored; a frame set
    where no approval has a time falls back to the first approved frame.
    """
    approvals = [f["approval"] for f in frames if isinstance(f.get("approval"), dict) and f["approval"]]
    if not approvals:
        return None
    timed = [a for a in approvals if isinstance(a.get("approvedAt"), datetime)]
    if timed:
        return max(timed, key=lambda a: a["approvedAt"])
    return approvals[0]


def blocking_doc(
    docs: list[dict[str, Any]], digest_field: str, digest: str
) -> dict[str, Any] | None:
    """First doc built from this upstream version that is running or ready (S4)."""
    for doc in docs:
        if doc.get(digest_field) == digest and doc.get("status") in BLOCKING_STATUSES:
            return doc
    return None


AUTO_START_CODES = ("already_started", "already_exists")


def refusal_detail(reason: str, message: str, job_id: str | None) -> dict[str, Any]:
    """HTTP ``detail`` for a refused submit: always ``{code, message}`` (audit P0.3, UX-08), so the
    page can say why ("sheets_missing" read "Could not start Direction (submit_failed)"). The two
    auto-start codes also carry the existing job."""
    if reason in AUTO_START_CODES:
        return {"code": reason, "message": message, "jobId": job_id}
    return {"code": reason, "message": message}
