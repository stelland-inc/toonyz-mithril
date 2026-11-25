"""RC3 semantic review (07): pure logic (#1059).

No Firestore, provider or credit calls. Builds the request 07 reads (spec section 4), picks the previous findings,
turns a reply into the fields of ``rc3Runs/{runId}/semanticReviews/{id}`` and decides whether a review may be started
by hand. The review is advisory: nothing here reads or writes the run's status, check errors or approval.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from jsonschema import Draft202012Validator

from app.core import rc3_fidelity, rc3_script

RUNNING, DONE, FAILED = "running", "done", "failed"
NOT_RUN, SUPERSEDED = "not_run", "superseded"
TERMINAL = (DONE, FAILED, NOT_RUN, SUPERSEDED)

AUTO, MANUAL = "auto", "manual"

# The reply's own status when it reviewed nothing (null payload).
REPLY_BLOCKED = "blocked"

# A review "running" for longer than this lost its worker, so it no longer refuses another one. Same age at which
# rc3_inflight stops holding a job's money.
STUCK_AFTER = timedelta(hours=2)

GATE_OFF = "semantic_review_disabled"
RUN_NOT_FOUND = "run_not_found"
RUN_NOT_READY = "run_not_ready"
SCRIPT_CHANGED = "script_changed"
REVIEW_RUNNING = "review_running"

MESSAGES = {
    GATE_OFF: "The meaning review is not enabled",
    RUN_NOT_FOUND: "The RC3 run was not found",
    RUN_NOT_READY: "Only a ready script can be reviewed",
    SCRIPT_CHANGED: "The script changed since it was loaded",
    REVIEW_RUNNING: "A review of this script is already running",
}


def script_digest(run: dict[str, Any] | None) -> str | None:
    """The digest of the script the run holds now."""
    return ((run or {}).get("views") or {}).get("scriptDigest")


def build_payload(
    run: dict[str, Any],
    paragraphs: list[dict[str, str]],
    contract: dict[str, Any] | None,
    previous: dict[str, Any] | None,
) -> dict[str, Any]:
    """07's input. ``contract`` is the one ``select_contract`` chose; ``previous`` is ``previous_review``'s answer.

    Direction and the assembled request do not exist yet. They are left out, not sent as null, so 07 lists them as
    unverified; ``previous_findings`` is left out the same way when there are none.
    """
    story_pack = run.get("storyPack") or {}
    payload: dict[str, Any] = {
        "brief": run.get("brief") or {},
        "source": paragraphs,
        "StoryPack": story_pack,
        "editorial_contract": {
            **rc3_script.build_editorial_contract(paragraphs, story_pack),
            **rc3_fidelity.editorial_inputs(contract),
        },
        "script": run.get("script"),
        "story_view": (run.get("views") or {}).get("story"),
    }
    if previous:
        payload["previous_findings"] = previous["findings"]
    return payload


def _created(doc: dict[str, Any]) -> datetime:
    value = doc.get("createdAt")
    if not isinstance(value, datetime):
        return datetime.min.replace(tzinfo=UTC)
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def previous_review(reviews: list[dict[str, Any]], digest: str | None) -> dict[str, Any] | None:
    """The newest finished review of another version of this run's script, when it has findings; else None.

    A reply that was ``blocked`` reviewed nothing, so it is not a finished review here.
    """
    finished = [
        r
        for r in reviews
        if r.get("status") == DONE
        and r.get("replyStatus") != REPLY_BLOCKED
        and r.get("scriptDigest") != digest
    ]
    newest = max(finished, key=_created, default=None)
    return newest if newest and newest.get("findings") else None


def new_document(digest: str, trigger: str, user_id: str) -> dict[str, Any]:
    """A review document as it starts; ``createdAt`` is the store's."""
    return {
        "status": RUNNING,
        "scriptDigest": digest,
        "trigger": trigger,
        "requestedBy": user_id,
        "provider": None,
        "model": None,
        "promptVersion": None,
        "replyStatus": None,
        "findings": [],
        "unverifiedItems": [],
        "issues": [],
        "contractDigest": None,
        "contractSkipped": None,
        "previousReviewId": None,
        "calls": [],
        "error": None,
        "refusalCode": None,
        "finishedAt": None,
    }


def reply_errors(reply: Any) -> list[str]:
    """D15: why a reply cannot be used; empty when it can.

    The package schema ties ``issues`` to ``status`` (``review`` needs one, ``ready`` allows none) in an ``allOf`` block
    that Gemini is never sent, while 07 puts problems in ``payload.findings``. A probe reply with findings and no issues
    failed on that alone, so those counts are not checked. The rest of the package schema is.
    """
    validator = Draft202012Validator(rc3_script.gemini_schema("review"))
    errors = [f"SCHEMA:{error.json_path}" for error in validator.iter_errors(reply)]
    if errors:
        return errors
    blocked = reply["status"] == REPLY_BLOCKED
    if blocked != (reply["payload"] is None):
        errors.append("SCHEMA:$.payload")
    if blocked and not reply["issues"]:
        errors.append("SCHEMA:$.issues")
    return errors


def reply_fields(reply: dict[str, Any]) -> dict[str, Any]:
    """The document fields of a reply ``reply_errors`` accepts. ``replyStatus`` describes the reply; it is never the run's."""
    payload = reply.get("payload") or {}
    return {
        "status": DONE,
        "replyStatus": reply["status"],
        "findings": payload.get("findings") or [],
        "unverifiedItems": payload.get("unverified_items") or [],
        "issues": reply.get("issues") or [],
        "error": None,
    }


def _live(review: dict[str, Any], digest: str, now: datetime) -> bool:
    if review.get("status") != RUNNING or review.get("scriptDigest") != digest:
        return False
    # A server time that has not landed yet means it was created just now.
    return not isinstance(review.get("createdAt"), datetime) or _created(review) >= now - STUCK_AFTER


def start_refusal(
    run: dict[str, Any] | None, digest: str, reviews: list[dict[str, Any]], now: datetime
) -> str | None:
    """Why a review of ``digest`` may not be started now, or None. A finished one may always be run again."""
    if run is None:
        return RUN_NOT_FOUND
    if run.get("status") != "ready":
        return RUN_NOT_READY
    if script_digest(run) != digest:
        return SCRIPT_CHANGED
    if any(_live(review, digest, now) for review in reviews):
        return REVIEW_RUNNING
    return None
