"""CD-109 (3): the keyframe acceptance gate. Pure: reads one frame doc, never a store, a provider or the settings.

A keyframe doc is written ``status: "done"`` before its visual check runs, and the check only warns (no kind is
calibrated to act), so "done" and even "approved" never meant "checked and fit to film". ``evaluate`` reads what the
draw and its check recorded on the frame and says whether Step 6 (video plan, video request, clips) may start from it:

- ``failed``: the picture is known to be wrong, or was drawn without what it needed. No approval admits it; the
  director redraws the frame.
- ``review``: the picture may be wrong in a way the checks cannot settle. While ``REVIEW_BLOCKS_STEP6`` is False (now:
  nothing writes ``acknowledgedReasons`` yet) review reasons are reported, never blocking; with it True a review frame
  is admitted only by an approval whose ``acknowledgedReasons`` lists every review code (``unacknowledged``).
- ``passed``: nothing above.

Acknowledgement is per code, not per reason: acknowledging ``VISUAL_QA_SOFT_FINDING`` admits every soft finding of
that picture, whatever it says. A redraw gets a new approval, so an acknowledgement never outlives its picture.

With ``warn`` (#1120, ``rc3_keyframe_gate_warn_enabled``) only the facts in ``FACT_CODES`` are ``failed``; every
judgement in ``JUDGEMENT_CODES`` is a review reason, and review reasons block until acknowledged.

Reasons are ``{code, detail, source}`` (visual-check reasons also carry ``kind``), failed codes first, then review codes, each group in the order of the tables
below, and inside one code by detail; the same frame always gives the same list.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

SCHEMA = "rc4.keyframe_acceptance.v1"
PASSED = "passed"
REVIEW = "review"
FAILED = "failed"

# --- failed: no approval admits the frame --------------------------------------------------------------------------
# The frame has no finished picture: its status is not "done" or it has no imageKey.
NOT_DRAWN = "KEYFRAME_NOT_DRAWN"
# The draw recorded an error (a failed draw that left an older image behind, or a write that kept one).
DRAW_ERROR = "KEYFRAME_DRAW_ERROR"
# The visual check found a hard problem (a wrong head count, lettering, a wrong identity...) that no escalation
# overruled, or recorded level "hard". Hard is the check's own word for "this picture contradicts the plan".
QA_HARD = "VISUAL_QA_HARD_FINDING"
# The check ran but some questions came back with no answer at all: the questions that went unanswered may be the
# ones the picture fails.
QA_UNANSWERED = "VISUAL_QA_UNANSWERED"
# Audit P1.2 ``specCheck.added``: the storyboard did not name a person STAGING puts in the frame, so the shot spec
# added their sheet. The storyboard's text the picture was drawn from does not describe that person: Step 4 and the
# frame disagree about who is in the shot. Only character sheets count; an ``ITEM:`` sheet added for a held prop is
# CD-106 F-7 working as designed, and a close-up's edge partner (``specCheck.partners``, CD-109 A: their sheet is sent
# for the blurred shoulder at the frame edge) is never a failure, even if also listed in ``added``.
SPEC_PERSON_ADDED = "SPEC_PERSON_ADDED"
# ``specCheck.dropped`` holds the sheets the spec took out because STAGING puts that character or item off screen,
# which is the spec doing its job, and also how a close-up's over-the-shoulder partner (a blurred shoulder at the
# frame edge, never in ``visibleCast``) loses its sheet. A dropped sheet fails the frame only when its character is in
# the frame's own ``shotSpec.visibleCast`` (the record contradicts itself: a person in frame drawn with no sheet).
SPEC_PERSON_DROPPED = "SPEC_PERSON_DROPPED"
# ``missing`` (written when the frame is queued, ``rc3_storyboard.missing_for_shot``: the shot's beat actors and the
# scene's place with no direction sheet): fails the frame only for a character in the frame's own
# ``shotSpec.visibleCast`` (a person in the picture drawn with no sheet). An actor of the beat who is not in the frame,
# and the place (its picture comes from the Background Bible, not a direction sheet), say nothing about this picture
# and are ignored.
SHEETS_MISSING = "REFERENCE_SHEETS_MISSING"
# ``envTrace.warnings``: the people check on the background picture sent failed, so people painted into the set may
# be drawn as extra people in the shot.
BACKGROUND_PEOPLE_CHECK_FAILED = "BACKGROUND_PEOPLE_CHECK_FAILED"

# --- review: admitted only with an explicit acknowledgement of each code -----------------------------------------
# A soft finding: the check saw something off that it does not hold as certain (expression, holding, edge...).
QA_SOFT = "VISUAL_QA_SOFT_FINDING"
# A hard question the model could not answer (structured checks turn it into a soft finding marked ``unsure``).
QA_UNSURE = "VISUAL_QA_UNSURE"
# A hard finding the escalation model did not confirm (``overruledBy``): two models disagree; a person decides.
QA_OVERRULED = "VISUAL_QA_OVERRULED"
# A check was asked for but none is recorded for this picture: still running, no questions to ask, a crash the check
# swallowed (fail-open), or a check made on an earlier draw (``checkedAt`` before ``drawnAt``).
QA_NOT_RECORDED = "VISUAL_QA_NOT_RECORDED"
# The visual check ran and failed (no key, too large, the model call failed): nothing about this picture is known.
# Review, not failed: the failure is usually transient (the check model's call), not a fact about the picture.
QA_ERROR = "VISUAL_QA_ERROR"
# The text sent to the image model was flagged as mostly Korean (#1010 D5): the model tends to draw it as lettering
# and reads it less reliably. Review, not failed: #1010 D5 made it warn-only, and a Korean project trips it by design.
PROVIDER_TEXT_FLAGGED = "PROVIDER_TEXT_FLAGGED"
# CD-105 F-5a: the shot shows, or looks through a door into, a space with no picture of its own; the model invents it.
FAR_SIDE_HAS_NO_PICTURE = "FAR_SIDE_HAS_NO_PICTURE"
# The door's swing (which way it opens) is not known, so an open door may be drawn opening the wrong way.
DOOR_SWING_UNKNOWN = "DOOR_SWING_UNKNOWN"
# The staging guard dropped STAGING from the request: who stands where was not sent.
STAGING_NOT_SENT = "STAGING_NOT_SENT"
# CD-106 N-5: the close-up partner read failed and the close-up was drawn without its partner.
PARTNER_NOT_READ = "CLOSE_UP_PARTNER_NOT_READ"
# ``envTrace`` could not be built, so its warnings (including the failing ones above) are unknown.
ENV_TRACE_ERROR = "ENV_TRACE_ERROR"
# An ``envTrace`` warning this table does not know yet. A person sees it rather than the gate passing it unread.
ENV_TRACE_WARNING = "ENV_TRACE_WARNING"

FAILED_CODES = (
    NOT_DRAWN, DRAW_ERROR, QA_HARD, QA_UNANSWERED, SPEC_PERSON_ADDED, SPEC_PERSON_DROPPED, SHEETS_MISSING,
    BACKGROUND_PEOPLE_CHECK_FAILED,
)
REVIEW_CODES = (
    QA_SOFT, QA_UNSURE, QA_OVERRULED, QA_NOT_RECORDED, QA_ERROR, PROVIDER_TEXT_FLAGGED, FAR_SIDE_HAS_NO_PICTURE,
    DOOR_SWING_UNKNOWN, STAGING_NOT_SENT, PARTNER_NOT_READ, ENV_TRACE_ERROR, ENV_TRACE_WARNING,
)
# Whether a review reason keeps a frame out of Step 6 until its approval acknowledges the code. False until the page
# (or an API) writes ``approval.acknowledgedReasons``: with nothing writing it, every review frame would be blocked for
# good (DOOR_SWING_UNKNOWN alone is on every door scene). Turn it on only in the same change that ships that writer.
# Failed reasons block either way.
REVIEW_BLOCKS_STEP6 = False
# #1120, with ``warn``: only a fact about the frame blocks it for good. The other failed codes are a model's or a
# record's judgement, which a director may accept by approving.
FACT_CODES = (NOT_DRAWN, DRAW_ERROR)
JUDGEMENT_CODES = tuple(code for code in FAILED_CODES if code not in FACT_CODES)
_ORDER = {code: i for i, code in enumerate(FAILED_CODES + REVIEW_CODES)}

# ``envTrace.warnings`` by what they do to the frame. Warnings named in neither table are ``ENV_TRACE_WARNING``.
FAILING_WARNINGS = (BACKGROUND_PEOPLE_CHECK_FAILED,)
REVIEW_WARNINGS = (FAR_SIDE_HAS_NO_PICTURE, DOOR_SWING_UNKNOWN, STAGING_NOT_SENT)
# Records, not risks: the place record was read from an older picture of the place (the record itself is reviewed on
# the Background Bible page), and a state sheet replaced a picture (the state sheet is the approved look for that
# moment). Neither says anything about this picture that a person must look at.
INFORMATIONAL_WARNINGS = ("PLACE_RECORD_FROM_OLD_PICTURE", "STATE_SHEET_REPLACED")

HARD = "hard"
SOFT = "soft"


def _reason(code: str, detail: str, source: str, kind: str | None = None) -> dict[str, str]:
    reason = {"code": code, "detail": detail, "source": source}
    if kind is not None:
        reason["kind"] = kind
    return reason


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _finding_detail(finding: dict[str, Any]) -> str:
    head = " ".join(p for p in (_text(finding.get("id")), _text(finding.get("kind"))) if p)
    parts = [f"{head}: seen {_text(finding.get('seen'))!r}, expected {_text(finding.get('expected'))!r}"]
    if finding.get("overruledBy"):
        parts.append(f"overruled by {_text(finding['overruledBy'])}")
    if _text(finding.get("correction")):
        parts.append(f"correction: {_text(finding['correction'])}")
    return "; ".join(parts)


def _when(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _stale(frame: dict[str, Any], qa: dict[str, Any]) -> bool:
    """The check was made before this picture was drawn (a redraw with the evidence fixes off keeps the old check)."""
    checked, drawn = _when(qa.get("checkedAt")), _when(frame.get("drawnAt"))
    if checked is None or drawn is None or (checked.tzinfo is None) != (drawn.tzinfo is None):
        return False
    return checked < drawn


def _visual_qa(frame: dict[str, Any], qa_expected: bool) -> list[dict[str, str]]:
    qa = frame.get("visualQa")
    if not isinstance(qa, dict) or _stale(frame, qa):
        if qa_expected:
            detail = "the check recorded is for an earlier draw" if isinstance(qa, dict) else "no check is recorded"
            return [_reason(QA_NOT_RECORDED, detail, "visualQa", "")]
        return []
    if qa.get("error"):
        return [_reason(QA_ERROR, _text(qa["error"])[:300], "visualQa", "")]
    out: list[dict[str, str]] = []
    hard_seen = False
    for finding in qa.get("findings") or []:
        if not isinstance(finding, dict):
            continue
        kind = _text(finding.get("kind"))
        if finding.get("overruledBy"):
            out.append(_reason(QA_OVERRULED, _finding_detail(finding), "visualQa", kind))
        elif finding.get("severity") == HARD:
            hard_seen = True
            out.append(_reason(QA_HARD, _finding_detail(finding), "visualQa", kind))
        elif finding.get("unsure"):
            out.append(_reason(QA_UNSURE, _finding_detail(finding), "visualQa", kind))
        else:
            out.append(_reason(QA_SOFT, _finding_detail(finding), "visualQa", kind))
    if qa.get("level") == HARD and not hard_seen:
        out.append(_reason(QA_HARD, "the check's level is hard", "visualQa", ""))
    unanswered = qa.get("unanswered")
    if isinstance(unanswered, int) and not isinstance(unanswered, bool) and unanswered > 0:
        out.append(_reason(QA_UNANSWERED, f"{unanswered} of {qa.get('asked')} questions had no answer", "visualQa", ""))
    return out


def _entity(asset_id: Any) -> str:
    """``CHAR:P1`` and ``P1`` are the same character."""
    text = str(asset_id)
    return text[len("CHAR:"):] if text.startswith("CHAR:") else text


def _visible_cast(frame: dict[str, Any]) -> set[str]:
    spec = frame.get("shotSpec")
    cast = spec.get("visibleCast") if isinstance(spec, dict) else None
    return {str(c.get("entityId")) for c in cast or [] if isinstance(c, dict) and c.get("entityId")}


def _missing(frame: dict[str, Any]) -> list[dict[str, str]]:
    """``missing`` entries (bare entity IDs from ``missing_for_shot``, or ``CHAR:`` IDs) whose character is in the
    frame's ``visibleCast``. Other entries (``LOC:``/``ITEM:`` IDs, a place, an actor not in the frame) are ignored."""
    missing = frame.get("missing")
    if not isinstance(missing, list):
        return []
    visible = _visible_cast(frame)
    in_frame = [str(m) for m in missing
                if (str(m).startswith("CHAR:") or ":" not in str(m)) and _entity(m) in visible]
    if not in_frame:
        return []
    return [_reason(SHEETS_MISSING, ", ".join(in_frame), "frame")]


def _spec_check(frame: dict[str, Any]) -> list[dict[str, str]]:
    check = frame.get("specCheck")
    if not isinstance(check, dict):
        return []
    visible = _visible_cast(frame)
    partners = {_entity(p) for p in check.get("partners") or []}
    out = []
    for asset_id in check.get("added") or []:
        if str(asset_id).startswith("CHAR:") and _entity(asset_id) not in partners:
            out.append(_reason(SPEC_PERSON_ADDED, f"{asset_id} is in the frame but the storyboard did not name them",
                               "specCheck"))
    for asset_id in check.get("dropped") or []:
        if str(asset_id).startswith("CHAR:") and _entity(asset_id) in visible and _entity(asset_id) not in partners:
            out.append(_reason(SPEC_PERSON_DROPPED, f"{asset_id} is in the frame but their sheet was not sent",
                               "specCheck"))
    return out


def _only_doubles(trace: dict[str, Any], doubles_only: frozenset[str]) -> bool:
    """#1120 D16: every background sent with a failed people check is one whose checks found no people, only doubled
    items. False when no background records a failed check: missing evidence keeps the reason."""
    failing = []
    for background in trace.get("backgrounds") or []:
        picture = background.get("picture") if isinstance(background, dict) else None
        if isinstance(picture, dict) and picture.get("peopleCheck") == "fail":
            failing.append(picture.get("imageRef"))
    return bool(failing) and all(ref in doubles_only for ref in failing)


def _env_trace(frame: dict[str, Any], doubles_only: frozenset[str] = frozenset()) -> list[dict[str, str]]:
    trace = frame.get("envTrace")
    if not isinstance(trace, dict):
        return []
    out = []
    if trace.get("error"):
        out.append(_reason(ENV_TRACE_ERROR, _text(trace["error"])[:300], "envTrace"))
    for warning in dict.fromkeys(str(w) for w in trace.get("warnings") or []):
        if warning == BACKGROUND_PEOPLE_CHECK_FAILED and _only_doubles(trace, doubles_only):
            continue
        if warning in FAILING_WARNINGS or warning in REVIEW_WARNINGS:
            detail = warning
            if warning == FAR_SIDE_HAS_NO_PICTURE and trace.get("farSide"):
                detail = "; ".join(
                    f"{_text(s.get('door'))} ({_text(s.get('zone'))})" for s in trace["farSide"] if isinstance(s, dict)
                ) or warning
            out.append(_reason(warning, detail, "envTrace"))
        elif warning not in INFORMATIONAL_WARNINGS:
            out.append(_reason(ENV_TRACE_WARNING, warning, "envTrace"))
    return out


def evaluate(frame: dict[str, Any] | None, *, qa_expected: bool = False, warn: bool = False,
             doubles_only: frozenset[str] = frozenset()) -> dict[str, Any]:
    """``{"schema", "status", "reasons"}`` for one keyframe doc. ``qa_expected``: a visual check runs for keyframes now
    (its switches are on), so a frame with none recorded is a review reason. ``warn``: only ``FACT_CODES`` make the
    status failed. ``doubles_only`` (read only with ``warn``): background images whose people checks found no people,
    so a frame sent only those carries no people reason."""
    frame = frame if isinstance(frame, dict) else {}
    reasons: list[dict[str, str]] = []
    if frame.get("status") != "done" or not frame.get("imageKey"):
        reasons.append(_reason(NOT_DRAWN, f"status {frame.get('status')!r}, image {'set' if frame.get('imageKey') else 'none'}",
                               "frame"))
    if frame.get("error"):
        reasons.append(_reason(DRAW_ERROR, _text(frame["error"])[:300], "frame"))
    reasons += _visual_qa(frame, qa_expected)
    if (frame.get("providerTextCheck") or {}).get("flagged"):
        share = (frame.get("providerTextCheck") or {}).get("hangulShare")
        reasons.append(_reason(PROVIDER_TEXT_FLAGGED, f"Hangul share {share}", "providerTextCheck"))
    reasons += _spec_check(frame)
    reasons += _missing(frame)
    if frame.get("partnersError"):
        reasons.append(_reason(PARTNER_NOT_READ, _text(frame["partnersError"])[:300], "frame"))
    reasons += _env_trace(frame, doubles_only if warn else frozenset())
    reasons.sort(key=lambda r: (_ORDER[r["code"]], r["detail"], r["source"]))
    failed_codes = FACT_CODES if warn else FAILED_CODES
    if any(r["code"] in failed_codes for r in reasons):
        status = FAILED
    elif reasons:
        status = REVIEW
    else:
        status = PASSED
    return {"schema": SCHEMA, "status": status, "reasons": reasons}


def _acknowledged(approval: dict[str, Any] | None) -> set[str]:
    raw = (approval or {}).get("acknowledgedReasons") if isinstance(approval, dict) else None
    return {str(c) for c in raw} if isinstance(raw, list) else set()


def _review_codes(warn: bool) -> tuple[str, ...]:
    return JUDGEMENT_CODES + REVIEW_CODES if warn else REVIEW_CODES


def unacknowledged(acceptance: dict[str, Any], approval: dict[str, Any] | None, *,
                   warn: bool = False) -> list[dict[str, str]]:
    """The reasons that keep an approved frame out of Step 6: every failed reason (no approval admits one), then, with
    ``warn`` or while ``REVIEW_BLOCKS_STEP6`` is True, each review reason whose code the approval's
    ``acknowledgedReasons`` does not list. None of a passed frame. With ``warn`` only ``FACT_CODES`` are failed."""
    failed_codes = FACT_CODES if warn else FAILED_CODES
    blocking = [r for r in acceptance["reasons"] if r["code"] in failed_codes]
    if warn or REVIEW_BLOCKS_STEP6:
        blocking += to_review(acceptance, approval, warn=warn)
    return blocking


def to_review(acceptance: dict[str, Any], approval: dict[str, Any] | None, *,
              warn: bool = False) -> list[dict[str, str]]:
    """The review reasons a person should look at: those whose code the approval does not acknowledge. Reported
    whether or not they block. With ``warn`` the judgement codes are review reasons too."""
    acknowledged = _acknowledged(approval)
    codes = _review_codes(warn)
    return [r for r in acceptance["reasons"] if r["code"] in codes and r["code"] not in acknowledged]
