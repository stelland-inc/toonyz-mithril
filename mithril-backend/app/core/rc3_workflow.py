"""The workflow contract: approval, repair paths and edits (audit P0.3; STY-06/07, UX-04/05/06).

On 2026-11-13 and 11-14 the PD could approve a script and a direction that failed their own checks
(Approve stayed enabled; approval was a browser write), and two check errors were dead ends: a
voice-over beat (`VOICEOVER_DISABLED`) could not be edited away, and an acting note for a listener
(`ACTING_SCOPE`) could be neither edited nor overridden, because every edit re-ran every check and
was refused while any old error remained. This module holds one rule set:

- ``REPAIRS``: for every code ``check_script`` and ``check_direction`` can return, how the PD gets
  past it: ``auto`` (a deterministic repair runs before the check), ``edit`` (the editor can fix
  it), ``override`` (the PD may approve anyway with a written reason) or ``rerun`` (structural: the
  stage must run again). A test fails when the package grows a code this table does not decide.
- ``approve_script`` / ``approve_direction``: the approval the server writes, or a refusal.
- ``edit_check``: an edit is refused only when it adds an error, never because an old one remains.
- ``repair_voiceover`` / ``repair_acting_scope``: the two automatic repairs.

Pure logic: no Firestore, no settings.
"""

from __future__ import annotations

import copy
from datetime import UTC, datetime
from typing import Any

AUTO, EDIT, OVERRIDE, RERUN = "auto", "edit", "override", "rerun"

REPAIRS: dict[str, tuple[str, ...]] = {
    # --- check_script ---
    "VOICEOVER_DISABLED": (AUTO, EDIT),
    "DIALOGUE_SPEAKER_COUNT": (AUTO, EDIT),  # repair_unnamed_speakers, or set the speaker
    "DIALOGUE_DELIVERY": (EDIT, OVERRIDE),
    "VISUAL_DELIVERY": (EDIT, OVERRIDE),
    "UNKNOWN_ACTOR": (EDIT, OVERRIDE),
    "DUPLICATE_ACTOR": (EDIT,),  # the speaker editor sets one actor
    "UNKNOWN_SOURCE": (OVERRIDE, RERUN),
    "UNKNOWN_EVENT": (OVERRIDE, RERUN),
    "UNKNOWN_LOCATION": (OVERRIDE, RERUN),
    "UNKNOWN_CHANGE_SOURCE": (OVERRIDE, RERUN),
    "REQUIRED_EVENT_MISSING": (EDIT, OVERRIDE),
    "LOCKED_DIALOGUE_CHANGED": (EDIT, OVERRIDE),
    "DUPLICATE_BEAT": (RERUN,),
    "DUPLICATE_SCENE": (RERUN,),
    "SCHEMA": (RERUN,),
    # --- the fidelity contract (Mithril, rc3_fidelity) ---
    "LOCKED_LINE_MISSING": (EDIT, OVERRIDE),
    "LOCKED_LINE_CHANGED": (AUTO, EDIT, OVERRIDE),  # rc3_fidelity.restore_locked_lines
    "REQUIRED_MOMENT_MISSING": (OVERRIDE, RERUN),
    "DIALOGUE_INVENTED": (EDIT, OVERRIDE),
    # --- check_direction ---
    "ACTING_SCOPE": (AUTO, EDIT),
    "DUPLICATE_ACTING": (AUTO, EDIT),
    "UNKNOWN_ASSET": (EDIT, OVERRIDE),
    "PRESETS_DISABLED": (EDIT, OVERRIDE),
    "PRESET_ACTOR_SCOPE": (EDIT, OVERRIDE),
    "PRESET_FIELD_CONFLICT": (EDIT, OVERRIDE),
    "PRESET_MODE": (EDIT, OVERRIDE),
    "PRESET_NOT_ALLOWLISTED": (EDIT, OVERRIDE),
    "PRESET_REF": (EDIT, OVERRIDE),
    "PRESET_UNVERIFIED": (EDIT, OVERRIDE),
    "INVALID_ESTIMATE": (EDIT, OVERRIDE),
    "SHOT_SCENE_MISMATCH": (RERUN,),
    "BEAT_COVERAGE_OR_ORDER": (RERUN,),
    "DUPLICATE_SHOT": (RERUN,),
    "UNKNOWN_SCENE": (RERUN,),
    "INVALID_JOB_SHOTS": (RERUN,),
    "NONCONTIGUOUS_JOB": (RERUN,),
    # Review codes the direction check can raise.
    "PD_NOT_APPROVED": (OVERRIDE,),
    "PD_REVIEW_MISSING": (OVERRIDE,),
    "REVIEW_CHECKS_INCOMPLETE": (OVERRIDE,),
    "REVIEW_EVIDENCE_MISSING": (OVERRIDE,),
    "STALE_REVIEW": (RERUN,),
    "UNRESOLVED_ISSUES": (OVERRIDE,),
    # RC4 SA-P4 P4-D-2 (owner decisions K-2, D-6): a v4 direction's state codes. An open review item of a stamped scene
    # (STATE_REVIEW:<scene>:<rule>) clears when the owner answers it, or the direction is approved "as is" with a reason
    # (D3, F-a). A scene the engine did not walk (STATE_UNVERIFIED) or never staged (STAGING_FAILED) has no verified
    # state: only a re-run clears it, never an override.
    "STATE_REVIEW": (OVERRIDE, RERUN),
    "STATE_UNVERIFIED": (RERUN,),
    "STAGING_FAILED": (RERUN,),
    # R0.2 (owner decision D1, ``rc3_staging_status``): the direction was edited after it was staged, so frames and clips would go without
    # STAGING. Re-planning the shots clears it; approving anyway needs a reason.
    "STAGING_STALE": (OVERRIDE, RERUN),
    # One truth per shot (``rc4_shot_agreement``): the words and the staged scene still differ, or a thing carried through the
    # shots, or clothes, has no Step 3 card. Cleared by planning the shots again or at Step 3, or by a written reason.
    "AGREE": (OVERRIDE, RERUN),
    # R0.3: a PD edit that drops a shot's own background or puts another place's in its stead is refused (it adds
    # these codes); a direction that has them can only be edited back.
    "SHOT_BACKGROUND_MISSING": (EDIT,),
    "SHOT_BACKGROUND_FOREIGN": (EDIT,),
    # Step 4 direction reading (a marked direction only; rc3_direction_reading). One shot, one framing
    # (SHOT_MULTI_FRAMING:<shot_id>): the PD rewrites the shot's text, approves anyway with a reason (the detector is a
    # heuristic), or runs Direction again. The shot count outside target / 5 within 15 % (SHOT_BUDGET): an edit cannot
    # add or remove shots, so approve anyway with a reason, or run again.
    "SHOT_MULTI_FRAMING": (EDIT, OVERRIDE, RERUN),
    "SHOT_BUDGET": (OVERRIDE, RERUN),
    # Text the brief's text_policy does not allow (SHOT_TEXT_POLICY:<shot_id>: subtitles, captions, on-screen phrases,
    # or written words not in the script): the PD rewrites the shot, approves anyway with a reason, or runs again.
    "SHOT_TEXT_POLICY": (EDIT, OVERRIDE, RERUN),
}

MIN_REASON = 10


def repairs_for(code: str) -> tuple[str, ...]:
    """The repair kinds of a check code (``SCHEMA:…`` codes share one entry)."""
    return REPAIRS.get(code.split(":", 1)[0], (RERUN,))


def overridable(code: str) -> bool:
    return OVERRIDE in repairs_for(code)


class ApprovalRefusedError(Exception):
    """Why an approval was refused: ``code``, a message, and the check errors in the way. ``sheets`` (S3-007 R-M1):
    the asset ids of the sheets that changed, for a ``sheets_changed`` refusal only."""

    def __init__(self, code: str, message: str, errors: list[str] | None = None, sheets: list[str] | None = None,
                 facts: list[dict[str, Any]] | None = None):
        self.code = code
        self.errors = list(errors or [])
        self.sheets = list(sheets or [])
        self.facts = list(facts or [])  # Slice 3: the blocking fact findings, for a ``direction_contradicts_facts``
        super().__init__(message)

    def detail(self) -> dict[str, Any]:
        detail = {"code": self.code, "message": str(self), "errors": self.errors,
                  "repairs": {e: list(repairs_for(e)) for e in self.errors}}
        if self.sheets:
            detail["sheets"] = self.sheets
        if self.facts:
            detail["facts"] = self.facts
        return detail


def _override(errors: list[str], reason: str | None) -> dict[str, Any] | None:
    """The override record when every error may be overridden and a reason is given; else refuse."""
    if not errors:
        return None
    blocking = [e for e in errors if not overridable(e)]
    if blocking:
        raise ApprovalRefusedError(
            "check_errors", f"Fix {len(blocking)} check error(s) first: {', '.join(blocking)}", errors
        )
    if not reason or len(reason.strip()) < MIN_REASON:
        raise ApprovalRefusedError(
            "override_reason_required",
            f"{len(errors)} check error(s) remain ({', '.join(errors)}); approve anyway only with a reason",
            errors,
        )
    return {"codes": list(errors), "reason": reason.strip()}


def _record(digest_field: str, digest: str, approver: dict[str, Any], errors: list[str],
            override: dict[str, Any] | None) -> dict[str, Any]:
    return {
        digest_field: digest,
        "approvedBy": {"id": approver["id"], "name": approver.get("name") or ""},
        "approvedAt": datetime.now(UTC),
        "via": "server",
        "checkErrorsAtApproval": list(errors),
        "override": override,
    }


def approve_script(run: dict[str, Any], digest: str, approver: dict[str, Any], *,
                   strict: bool, reason: str | None = None) -> dict[str, Any]:
    """The ``approval`` the server writes on a run, or ``ApprovalRefusedError``."""
    if run.get("status") != "ready" or not run.get("views"):
        raise ApprovalRefusedError("run_not_ready", "Only a ready script can be approved")
    if (run.get("views") or {}).get("scriptDigest") != digest:
        raise ApprovalRefusedError("script_changed", "The script changed since it was loaded")
    errors = list(run.get("checkErrors") or []) if strict else []
    return _record("scriptDigest", digest, approver, errors, _override(errors, reason) if strict else None)


def is_v4(doc: dict[str, Any] | None) -> bool:
    """RC4 SA-P4: a direction staged on the verified v4 path, identified by its ``stateValidationSummary`` (as the edit
    protection identifies it, P4-C-7b B8)."""
    return (doc or {}).get("stateValidationSummary") is not None


SHEETS_UNREADABLE = "sheets_unreadable"


FACTS_UNREADABLE = "facts_unreadable"  # Slice 3: the Direction's fact check could not run (the route answers 503)


def sheets_unreadable_refusal() -> ApprovalRefusedError:
    """S3-007 R-M1: the refusal when a direction's sheets could not be read (the route answers it with 503)."""
    return ApprovalRefusedError(
        SHEETS_UNREADABLE, "The design sheets could not be checked, so the direction was not approved. Try again."
    )


def approve_direction(doc: dict[str, Any], digest: str, approver: dict[str, Any], *,
                      strict: bool, script_current: bool, reason: str | None = None,
                      changed_sheets: list[str] | None = None, sheets_unreadable: bool = False,
                      fact_check: dict[str, Any] | None = None, staging_seen: str | None = None) -> dict[str, Any]:
    """The ``approval`` the server writes on a direction, or ``ApprovalRefusedError``. A v4 direction is always approved
    strictly, whatever the workflow-contract setting is now (RC4 SA-P4 P4-D-2, owner decision K-7).

    ``changed_sheets`` (S3-007 R-M1, owner decision of 2026-11-24): the asset ids whose sheet changed since the
    direction read it, as every later step checks them (``changed_sheets`` in the Firestore service). Any refuses the
    approval (``sheets_changed``), whatever the switches. ``sheets_unreadable``: they could not be read, which refuses
    it too (fail closed). Both are checked after the direction itself and its script, so those keep their refusal.

    Stage 2F (``rc4_staging_versions_enabled``): the approval names the Staging it is of. ``staging_seen``: the digest of the one
    the page showed; another one now refuses (``staging_changed``), and so does a page that does not say once the Staging changed.

    Stage 4A (``rc4_position_review_enabled``): a question about where people and doors are that nobody settled refuses it
    (``positions_open``), and so do positions that can no longer be compared (``positions_not_compared``), whatever the reason; and the approval names what was decided."""
    from app.core import rc4_position_review, rc4_staging_versions

    strict = strict or is_v4(doc)
    if doc.get("status") != "ready" or not doc.get("direction"):
        raise ApprovalRefusedError("direction_not_ready", "Only a ready direction can be approved")
    if doc.get("directionDigest") != digest:
        raise ApprovalRefusedError("direction_changed", "The direction changed since it was loaded")
    if not script_current:
        raise ApprovalRefusedError("script_changed", "The script changed after this direction was made")
    staged = rc4_staging_versions.staged(doc)
    if staged is not None and staging_seen != staged.get("digest") and (staging_seen is not None or staged.get("changedAt")):
        raise ApprovalRefusedError(rc4_staging_versions.CHANGED, rc4_staging_versions.CHANGED_MESSAGE)
    if rc4_position_review.on() and (open_positions := rc4_position_review.refusal(doc)):
        raise ApprovalRefusedError(*open_positions)  # stage 4A: no written reason lifts it
    if sheets_unreadable:
        raise sheets_unreadable_refusal()
    if changed_sheets:
        raise ApprovalRefusedError(
            "sheets_changed",
            f"A sheet changed after this direction was made: {', '.join(changed_sheets)}",
            sheets=list(changed_sheets),
        )
    errors = list(doc.get("checkErrors") or []) if strict else []
    if fact_check is not None:
        # Slice 3 (``rc4_fact_gate_enabled``): the check made just now, never the stored one, decides. A contradiction
        # of an approved fact, or a camera side the shot needs and nobody chose, refuses the approval; no override
        # reason lifts it (the Direction is corrected, or made again with the facts). A check that could not run, or
        # one made for another version of the Direction, refuses too (fail closed).
        from app.core import rc4_direction_facts as dfacts
        from app.core import rc4_fact_gate as gate

        if fact_check.get("failed"):
            raise ApprovalRefusedError(FACTS_UNREADABLE, "The Direction could not be checked against the approved "
                                       "facts, so it was not approved. Try again.")
        if fact_check.get("directionDigest") != doc.get("directionDigest") or \
                fact_check.get("viewpointsDigest") != gate.viewpoints_digest(doc):
            # review L2: a viewpoint set or cleared after the check was made is not approved unchecked
            raise ApprovalRefusedError("direction_changed", "The direction changed while it was being checked")
        blocking = list(fact_check.get("blocking") or [])
        if blocking:
            raise ApprovalRefusedError(
                dfacts.REFUSED, f"{len(blocking)} shot(s) of the Direction contradict approved facts or need a camera "
                "side; correct them first", dfacts.codes(fact_check), facts=blocking)
    # The fact check made now decides; stored ``FACT:`` codes never stand in for it (switch on), and with the switch off
    # they are no check of this server's (review M8).
    errors = [e for e in errors if not str(e).startswith("FACT:")]
    record = _record("directionDigest", digest, approver, errors, _override(errors, reason) if strict else None)
    from app.core import rc4_fact_gate as gate

    viewpoints = gate.viewpoints_digest(doc)
    if viewpoints is not None:
        record["viewpointsDigest"] = viewpoints  # Slice 3: the camera sides the owner declared are approved with it
    if staged is not None:
        record[rc4_staging_versions.APPROVED] = staged.get("digest")
    if (decided := rc4_position_review.approved_digest(doc)) is not None:
        record[rc4_position_review.APPROVED] = decided
    return record


def approval_is_clean(doc: dict[str, Any]) -> bool:
    """For the stage that consumes an approval: no check errors, or every one overridden."""
    errors = set(doc.get("checkErrors") or [])
    if not errors:
        return True
    override = (doc.get("approval") or {}).get("override") or {}
    return bool(override.get("reason")) and errors <= set(override.get("codes") or [])


def edit_check(before: list[str], after: list[str]) -> list[str]:
    """The errors an edit adds. An edit is refused only for these, never for errors it found."""
    return sorted(set(after) - set(before))


# --- automatic repairs -----------------------------------------------------------------------

_QUOTES = ("“", '"', "「", "『", "'")


def repair_voiceover(script: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Voice-over is not allowed: a voice-over line with a speaker is spoken; one without becomes
    a quoted ``action`` beat (its words stay in the script, shown, not voiced). Returns a copy and
    ``[{beatId, from, to}]``."""
    fixed = copy.deepcopy(script)
    repairs: list[dict[str, Any]] = []
    for scene in fixed.get("scenes") or [] if isinstance(fixed, dict) else []:
        for beat in scene.get("beats") or []:
            if not isinstance(beat, dict) or beat.get("delivery") != "voiceover":
                continue
            speakers = [a for a in beat.get("actor_refs") or [] if isinstance(a, str) and a.strip()]
            if beat.get("kind") == "dialogue" and speakers:
                beat["delivery"] = "spoken"
                repairs.append({"beatId": beat.get("beat_id"), "from": "voiceover", "to": "spoken"})
                continue
            text = beat.get("text") if isinstance(beat.get("text"), str) else ""
            beat.update({"kind": "action", "delivery": "visual", "actor_refs": []})
            if text and not text.lstrip().startswith(_QUOTES):
                beat["text"] = f"“{text}”"
            repairs.append({"beatId": beat.get("beat_id"), "from": "voiceover", "to": "action"})
    return fixed, repairs


def repair_acting_scope(direction: dict[str, Any], script: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Drop acting notes ``check_direction`` would reject (ACTING_SCOPE, DUPLICATE_ACTING): a note
    for a beat that is not the shot's, or for an actor who is not in the beat (a listener: being
    seen is staging's business, not acting). Returns a copy and the dropped notes."""
    beats = {b.get("beat_id"): b for sc in script.get("scenes") or [] for b in sc.get("beats") or []}
    fixed = copy.deepcopy(direction)
    dropped: list[dict[str, Any]] = []
    for shot in fixed.get("shots") or []:
        kept, seen = [], set()
        for note in shot.get("acting") or []:
            beat = beats.get(note.get("beat_id"))
            key = (note.get("actor_ref"), note.get("beat_id"))
            in_scope = (
                beat is not None
                and note.get("beat_id") in (shot.get("primary_beat_ids") or [])
                and note.get("actor_ref") in (beat.get("actor_refs") or [])
            )
            if in_scope and key not in seen:
                kept.append(note)
                seen.add(key)
            else:
                dropped.append({"shotId": shot.get("shot_id"), "actorRef": note.get("actor_ref"),
                                "beatId": note.get("beat_id"), "why": "duplicate" if in_scope else "scope"})
        if "acting" in shot:
            shot["acting"] = kept
    return fixed, dropped
