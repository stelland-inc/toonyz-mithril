"""RC3 auto-start: pure logic (#1023).

No Firestore, provider or credit calls. Builds the per-version lock key, the ``autoStart``
record copied onto an auto-started doc, picks the frame approval that completed a storyboard,
and finds an existing doc that already covers an upstream version.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import datetime
from typing import Any, Literal

AutoStage = Literal["direction", "storyboard", "plan", "semantic_review"]

# A doc in either state already covers its upstream version; a failed one does not (S4).
BLOCKING_STATUSES = ("running", "ready")


def lock_key(stage: AutoStage, upstream_id: str, digest: str) -> str:
    """Stable lock-doc id for one stage on one upstream version (S3).

    Direction: (run id, scriptDigest). Storyboard: (direction id, directionDigest).
    Plan: (storyboard id, storyboardDigest). Semantic review (#1059): (run id, scriptDigest). The parts are NUL-joined so no two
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
    docs: list[dict[str, Any]],
    digest_field: str,
    digest: str,
    covers: Callable[[dict[str, Any]], bool] | None = None,
) -> dict[str, Any] | None:
    """First doc built from this upstream version that is running or ready (S4).

    ``covers`` (#1026 S10) replaces the digest equality: the video plan stage passes
    ``plan_is_current`` so a plan that still fits the storyboard after a frame edit blocks a
    second auto-start. Direction and storyboard stages keep digest equality.
    """
    for doc in docs:
        if doc.get("status") not in BLOCKING_STATUSES:
            continue
        if (covers(doc) if covers else doc.get(digest_field) == digest):
            return doc
    return None


AUTO_START_CODES = ("already_started", "already_exists")

# Direction-only refusal (#1025): an automatic start waits for the script's characters and
# places to have sheets. Kept out of AUTO_START_CODES, which the storyboard and plan routes use.
WAITING_CODES = ("sheets_missing",)


def refusal_detail(
    reason: str,
    message: str,
    job_id: str | None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """HTTP ``detail`` for a refused submit: always ``{code, message}`` (audit P0.3, UX-08), so the
    page can say why ("sheets_missing" read "Could not start Direction (submit_failed)").

    The auto-start codes and the waiting codes (#1025) also carry the existing job, and ``extra``
    (e.g. the ``missing`` lists of ``sheets_missing``) is merged in under its own keys and never
    overrides ``code``, ``message`` or ``jobId``.

    ``storyboard_not_approved`` carries ``extra`` too when the route passes it (#1120: ``notReady`` and ``review``).
    """
    if reason in AUTO_START_CODES or reason in WAITING_CODES:
        detail: dict[str, Any] = {"code": reason, "message": message, "jobId": job_id}
        for key, value in (extra or {}).items():
            detail.setdefault(key, value)
        return detail
    if reason == "storyboard_not_approved" and extra:
        return {**extra, "code": reason, "message": message}
    return {"code": reason, "message": message}
