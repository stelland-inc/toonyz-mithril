"""RC3 carry-over (#1027 S14, S15): reuse paid work whose inputs are byte-identical.

Pure: no Firestore, no clock. The handlers read the candidates, call these, and write the copies.

- ``frame_carry``: a new storyboard's frame equals an approved, current frame of an earlier
  storyboard in the run (same prompt, live references, style prompt and aspect) -> copy it.
- ``clip_carry``: a new plan's shot equals a current clip of an earlier plan (same prompt,
  duration, references, spoken line, aspect and start frame) -> copy it.

A carried doc keeps its image or video, its history and (frames) its approval, and gains
``carriedFrom``. No job is queued and nothing is booked for it.
"""

import copy
from typing import Any

from app.core.rc3_video import input_references

# Doc fields that belong to the source doc's own job, not to the shot's content.
_FRAME_DROP = ("shotId", "id", "jobId", "costUsd", "latencyMs", "order", "carriedFrom")
_CLIP_DROP = ("shotId", "id", "jobId", "costUsd", "latencyMs", "order", "carriedFrom", "approval")


def _pairs(references: Any) -> list[tuple[Any, Any]]:
    return [(r.get("assetId"), r.get("imageRef")) for r in references or [] if isinstance(r, dict)]


def frame_carry(
    new_frames: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """``shot_id -> frame doc to write`` for every new frame that carries over (S14).

    ``new_frames``: one dict per new frame, in storyboard order:
    ``{"shotId", "prompt", "references", "stylePrompt", "aspectRatio"}`` (what a draw would send), and with stage 2F on
    ``"staging"``, the digest of the positions the shot has in the new storyboard's Direction.

    ``candidates``: earlier storyboards of the run, **newest first**:
    ``{"storyboardId", "shotOrder": [shot_id...], "frames": [frame docs]}``. The caller passes only
    approved, current frames; this function still requires a recorded ``references`` list, ``done``
    status, an image and an approval pinning that image.

    A candidate whose shot order or shot set differs from the new storyboard's carries nothing.
    The first (newest) candidate with an equal frame wins.
    """
    order = [f["shotId"] for f in new_frames]
    carried: dict[str, dict[str, Any]] = {}
    for candidate in candidates:
        if list(candidate.get("shotOrder") or []) != order:
            continue
        by_shot = {f.get("shotId"): f for f in candidate.get("frames") or []}
        for position, new in enumerate(new_frames):
            shot_id = new["shotId"]
            if shot_id in carried:
                continue
            old = by_shot.get(shot_id)
            if not old or not _frame_matches(old, new):
                continue
            doc = {k: copy.deepcopy(v) for k, v in old.items() if k not in _FRAME_DROP}
            doc["order"] = position
            doc["carriedFrom"] = {"storyboardId": candidate.get("storyboardId")}
            carried[shot_id] = doc
    return carried


def _frame_matches(old: dict[str, Any], new: dict[str, Any]) -> bool:
    approval = old.get("approval")
    return bool(
        old.get("status") == "done"
        and old.get("imageKey")
        and isinstance(approval, dict)
        and approval.get("imageKey") == old.get("imageKey")
        and isinstance(input_references(old), list)
        and old.get("prompt") == new["prompt"]
        and _pairs(input_references(old)) == _pairs(new["references"])
        and (old.get("stylePrompt") or "") == (new.get("stylePrompt") or "")
        and old.get("aspectRatio") == new.get("aspectRatio")
        and _scene_text_equal(old, new)
        and _staging_equal(old, new, "imageKey")
    )


def _staging_equal(old: dict[str, Any], new: dict[str, Any], key: str) -> bool:
    """Stage 2F: compared only when the new side passes ``staging`` and the picture or video (``key``) recorded its own;
    one that recorded none is carried as before."""
    made = old.get("stagingShot")
    if "staging" not in new or not isinstance(made, dict) or made.get(key) != old.get(key):
        return True
    return made.get("digest") == new["staging"]


def _scene_text_equal(old: dict[str, Any], new: dict[str, Any]) -> bool:
    """#1037 D9: compared only when the new side passes ``sceneText`` (gate on)."""
    return "sceneText" not in new or (old.get("sceneText") or {}) == (new["sceneText"] or {})


def clip_carry(
    new_shots: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """``shot_id -> clip doc to write`` for every new plan shot that carries over (S15).

    ``new_shots``: one dict per plan shot, in plan order: ``{"shotId", "jobKey", "providerPrompt",
    "durationSec", "references", "spokenLine", "aspectRatio", "frameImageKey"}``, and with stage 2F on ``"staging"``
    (``frame_carry``).

    ``candidates``: earlier plans of the run, **newest first**: ``{"planId", "clips": [clip docs]}``,
    only current clips (the caller applies ``clip_is_current``). A clip must be ``done`` with a
    video, and must have recorded ``references`` and ``spokenLine`` (a clip from before #1027
    cannot be compared, so it does not carry).
    """
    carried: dict[str, dict[str, Any]] = {}
    for candidate in candidates:
        by_shot = {c.get("shotId"): c for c in candidate.get("clips") or []}
        for position, new in enumerate(new_shots):
            shot_id = new["shotId"]
            if shot_id in carried:
                continue
            old = by_shot.get(shot_id)
            if not old or not _clip_matches(old, new):
                continue
            doc = {k: copy.deepcopy(v) for k, v in old.items() if k not in _CLIP_DROP}
            doc["order"] = position
            doc["jobKey"] = new.get("jobKey")
            doc["carriedFrom"] = {"planId": candidate.get("planId")}
            carried[shot_id] = doc
    return carried


def _clip_matches(old: dict[str, Any], new: dict[str, Any]) -> bool:
    return bool(
        old.get("status") == "done"
        and old.get("videoKey")
        and isinstance(input_references(old), list)
        and "spokenLine" in old
        and old.get("providerPrompt") == new["providerPrompt"]
        and old.get("durationSec") == new["durationSec"]
        and _pairs(input_references(old)) == _pairs(new["references"])
        and old["spokenLine"] == new["spokenLine"]
        and old.get("aspectRatio") == new["aspectRatio"]
        and old.get("frameImageKey") == new["frameImageKey"]
        and _scene_text_equal(old, new)
        and _staging_equal(old, new, "videoKey")
    )
