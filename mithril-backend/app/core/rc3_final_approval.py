"""The RC3 final approval of one story part (#1105): pins, the "out of date" rule, reason and project-video rules.

An approval pins one finished cut and what it was made from. Whether the pins still hold is worked out on read:
``final_approval_changes(record, now)`` compares them with ``now``, plain data each side builds with its own readers
(the server in ``services/rc3_final_approval_inputs.py``, the page in ``Rc3Script/utils/finalApproval.ts``). The
page mirrors this rule; both read ``tests/fixtures/rc3_final_approval_cases.json``.

Pure logic: no Firestore, no settings, no reads.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from app.core.rc3_workflow import MIN_REASON, ApprovalRefusedError

SHOTS_LEFT_OUT = "shots_left_out"
CLIPS_STALE = "clips_stale"
# The accept override code that covers left-out shots (D9). Nothing covers stale clips.
ACCEPT_COVERS_LEFT_OUT = "DIALOGUE_LEFT_OUT"

_KIND_ORDER = {"script": 0, "direction": 1, "storyboard": 2, "frame": 3, "draw": 4}


def to_ms(value: Any) -> int | None:
    """A time as UTC milliseconds: datetime (naive = UTC), Firestore Timestamp, ISO string or number."""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
        value = parsed
    if isinstance(value, datetime):
        if value.tzinfo is None:
            from datetime import UTC

            value = value.replace(tzinfo=UTC)
        return int(round(value.timestamp() * 1000))
    return None


# --------------------------------------------------------------------------- pins


def pins_of(
    *,
    script: str,
    direction: str,
    storyboard: str,
    frames: dict[str, str],
    draws: dict[str, str],
    script_id: str = "script",
    direction_id: str = "direction",
    storyboard_id: str = "storyboard",
) -> list[dict[str, str]]:
    """D4: script, direction and storyboard digests, one approved image key per used shot, one draw key per used shot."""
    pins = [
        {"kind": "script", "id": script_id, "pin": script},
        {"kind": "direction", "id": direction_id, "pin": direction},
        {"kind": "storyboard", "id": storyboard_id, "pin": storyboard},
    ]
    pins += [{"kind": "frame", "id": shot, "pin": key} for shot, key in frames.items()]
    pins += [{"kind": "draw", "id": shot, "pin": key} for shot, key in draws.items()]
    return sort_pins(pins)


def sort_pins(pins: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    return sorted(pins, key=lambda p: (_KIND_ORDER.get(p["kind"], 99), p["id"]))


def pins_hash(pins: Iterable[dict[str, str]]) -> str:
    """SHA-256 of the canonical JSON of the pins sorted by ``(kind, id)``; input order does not matter."""
    ordered = [{"kind": p["kind"], "id": p["id"], "pin": p["pin"]} for p in sort_pins(pins)]
    blob = json.dumps(ordered, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- out of date


def _pin(record: dict[str, Any], kind: str) -> str | None:
    for p in record.get("pins") or []:
        if p.get("kind") == kind:
            return p.get("pin")
    return None


def _pins(record: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    return [p for p in record.get("pins") or [] if p.get("kind") == kind]


def final_approval_changes(record: dict[str, Any], now: dict[str, Any]) -> list[dict[str, str]]:
    """What no longer matches the approval: ``[{kind, id?}]`` in spec §5 order. Empty = the approval is final.

    ``now``: ``{cut: {exists, status, videoKey}, sourceCurrent, script: {digest, approved},
    direction: {digest, approved, current}, storyboard: {digest, current},
    frames: {shotId: {imageKey, approved}}, clips: {shotId: {drawKeys, drawnAt}}}``.
    A missing entry counts as changed.
    """
    changes: list[dict[str, str]] = []

    cut = now.get("cut") or {}
    pinned_key = (record.get("cut") or {}).get("videoKey")
    if not cut.get("exists") or cut.get("status") != "completed" or cut.get("videoKey") != pinned_key:
        changes.append({"kind": "cut"})

    if not now.get("sourceCurrent"):
        changes.append({"kind": "source"})

    script = now.get("script") or {}
    if _pin(record, "script") != script.get("digest") or not script.get("approved"):
        changes.append({"kind": "script"})

    direction = now.get("direction") or {}
    if (
        _pin(record, "direction") != direction.get("digest")
        or not direction.get("approved")
        or not direction.get("current")
    ):
        changes.append({"kind": "direction"})

    storyboard = now.get("storyboard") or {}
    if _pin(record, "storyboard") != storyboard.get("digest") or not storyboard.get("current"):
        changes.append({"kind": "storyboard"})

    frames = now.get("frames") or {}
    for pin in _pins(record, "frame"):
        frame = frames.get(pin["id"])
        if not frame or frame.get("imageKey") != pin["pin"] or not frame.get("approved"):
            changes.append({"kind": "frame", "id": pin["id"]})

    clips = now.get("clips") or {}
    cut_made_ms = to_ms(record.get("cutMadeAt"))
    for pin in _pins(record, "draw"):
        clip = clips.get(pin["id"])
        if not clip or pin["pin"] not in (clip.get("drawKeys") or []):
            changes.append({"kind": "shot", "id": pin["id"]})
            continue
        drawn_ms = to_ms(clip.get("drawnAt"))
        if drawn_ms is not None and cut_made_ms is not None and drawn_ms > cut_made_ms:
            changes.append({"kind": "shot", "id": pin["id"]})
    return changes


# --------------------------------------------------------------------------- codes and reason


def approval_codes(*, left_out: Iterable[str], stale_shots: Iterable[str]) -> list[str]:
    """D8: the codes that need a reason, from the server's own reading of the cut and its clips."""
    codes: list[str] = []
    if list(left_out):
        codes.append(SHOTS_LEFT_OUT)
    if list(stale_shots):
        codes.append(CLIPS_STALE)
    return codes


def resolve_reason(
    codes: list[str], accept_override: dict[str, Any] | None, request_reason: str | None
) -> tuple[str | None, str | None]:
    """D9: ``(reason, reasonFrom)``. A request reason of ``MIN_REASON``+ characters always wins; else the accept reason
    when it covers every code; else refuse ``reason_required``. No codes = no reason needed (a given one is kept)."""
    given = (request_reason or "").strip()
    if given and len(given) >= MIN_REASON:
        return given, "approval"
    if given and codes:
        raise ApprovalRefusedError(
            "reason_required", f"A reason needs at least {MIN_REASON} characters", list(codes)
        )
    if not codes:
        return (given or None), ("approval" if given else None)
    override = accept_override or {}
    accept_reason = (override.get("reason") or "").strip()
    covered = {SHOTS_LEFT_OUT} if ACCEPT_COVERS_LEFT_OUT in (override.get("codes") or []) else set()
    if accept_reason and len(accept_reason) >= MIN_REASON and set(codes) <= covered:
        return accept_reason, "accept"
    raise ApprovalRefusedError(
        "reason_required", f"Approving with {', '.join(codes)} needs a reason of {MIN_REASON}+ characters", list(codes)
    )


# --------------------------------------------------------------------------- the project video


def set_complete(
    part_count: int,
    heads: dict[int, dict[str, Any] | None],
    source_current: dict[int, bool],
) -> bool:
    """D12/D13: every part ``0 … n-1`` has a head with a current approve record whose run's source still matches.
    Heads with ``partIndex >= n`` are ignored."""
    if part_count <= 0:
        return False
    for index in range(part_count):
        head = heads.get(index)
        if not head or not head.get("current"):
            return False
        if not source_current.get(index, False):
            return False
    return True
