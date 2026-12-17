"""PD continues an RC3 document the model marked for review (batch 1, intent rc3-review-is-a-dead-end).

Stages 03, 05 and 06 store the model's own ``status`` (ready / review / blocked). ``review`` is
the model's opinion, and it varies between runs on identical input (2026-11-13: storyboard
review, then ready; video plans failed, review, review). Today it is a hard gate with no
override (#982). The RC3 package says ``review`` should lead to an editing step, not a dead end.

Here the PD may continue a ``review`` document with a reason: its status becomes ``ready`` and
the decision is recorded on it (``reviewOverride``: who, when, why, and the issues accepted), so
every downstream gate works unchanged. Deterministic check errors are never overridable.
"""

from __future__ import annotations

from typing import Any

KIND_DIRECTION = "direction"
KIND_STORYBOARD = "storyboard"
KIND_VIDEO = "video"
KINDS = (KIND_DIRECTION, KIND_STORYBOARD, KIND_VIDEO)

MIN_REASON_CHARS = 5
MAX_REASON_CHARS = 1000

NOT_IN_REVIEW = "not_in_review"
HAS_CHECK_ERRORS = "has_check_errors"
NO_RESULT = "no_result"
BAD_REASON = "bad_reason"


def clean_reason(reason: Any) -> str | None:
    """The trimmed reason, or ``None`` when it is missing, too short or too long."""
    text = reason.strip() if isinstance(reason, str) else ""
    if len(text) < MIN_REASON_CHARS or len(text) > MAX_REASON_CHARS:
        return None
    return text


def refusal(kind: str, doc: dict[str, Any] | None) -> str | None:
    """Why ``doc`` can't be continued, or ``None`` when it can.

    Only a ``review`` document with a result and no deterministic check errors qualifies:
    - direction: ``direction`` present, ``checkErrors`` empty or all approvable with a reason (12-17);
    - storyboard: ``storyboard`` present, ``checkErrors`` empty;
    - video plan: ``plan`` and ``generation`` present, ``planChecks`` empty.
    """
    doc = doc or {}
    if doc.get("status") != "review":
        return NOT_IN_REVIEW
    if kind == KIND_DIRECTION:
        result, errors = doc.get("direction"), doc.get("checkErrors")
    elif kind == KIND_STORYBOARD:
        result, errors = doc.get("storyboard"), doc.get("checkErrors")
    else:
        result, errors = doc.get("plan") and doc.get("generation"), doc.get("planChecks")
    if not result:
        return NO_RESULT
    if errors and not (kind == KIND_DIRECTION and _all_overridable(errors)):
        return HAS_CHECK_ERRORS
    return None


def _all_overridable(errors: Any) -> bool:
    """12-17 (real-output proof): a direction the model sent to review whose check errors can all be approved with a
    written reason (``rc3_workflow.REPAIRS``, e.g. ``SHOT_BUDGET``) may go on past the review: the approval still
    asks for that reason. Before this it could not be continued nor approved, and a re-run of the same script gives
    the same review. A code only a re-run or an edit clears still refuses."""
    from app.core.rc3_workflow import overridable

    return isinstance(errors, list) and all(isinstance(code, str) and overridable(code) for code in errors)


def override_fields(
    doc: dict[str, Any], editor: dict[str, Any], reason: str, at: str
) -> dict[str, Any]:
    """The write that continues ``doc``: status ``ready`` plus the recorded decision."""
    # Audit P0.3 (UX-07): the override names the exact document it continued.
    digest = doc.get("directionDigest") or doc.get("storyboardDigest") or doc.get("planDigest")
    return {
        "status": "ready",
        "reviewOverride": {
            "by": {"id": editor.get("id"), "name": editor.get("name")},
            "at": at,
            "reason": reason,
            "issues": list(doc.get("issues") or []),
            "digest": digest,
        },
    }
