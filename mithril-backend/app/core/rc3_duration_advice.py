"""Production overhaul 12-18: an optional, non-blocking suggestion for the video length. Pure: no I/O.

**Why.** The producer picks a length in Story setup (``brief.target_duration_sec``) before any script exists, and no
step changes it later. In the M-7 trial the approved script needed about 52 s (38 beats, 12 lines) for a 30 s target:
every later step then squeezes the key moments into too little time. The Direction model noticed it on its own (in its
free ``issues`` list), but the app had nothing to show the producer.

**What it does.** ``advise`` estimates the time the script needs:

- each spoken line: its reading time from ``rc3_duration.speech_sec`` (Korean syllables at
  ``rc3_duration.SYLLABLES_PER_SEC``, English words at ``rc3_duration.WORDS_PER_SEC``, the planner's own rates), plus a
  short breath between lines (``LINE_GAP_SEC``);
- each action and each reaction beat: the least time a viewer needs to see it (``ACTION_SEC``, ``REACTION_SEC``);
- each scene: one establishing moment for the place (``ESTABLISH_SEC``);
- with a Direction: every shot is at least one clip of ``rc3_duration.RENDER_MIN`` seconds and its own lines and moments
  (``direction_floor``); the larger of the two counts is the need.

It advises only when that **minimum** is more than the planner's own tolerance over the target
(``rc3_duration.tolerance``: max(3 s, 10 %)). Past that the duration planner itself reports the plan as unable to fit
(``over_infeasible``), so the essential beats would be compressed or dropped, not just tightened. Within it the target
is already enough and nothing is said.

The suggested range runs from the minimum to the minimum plus the shot budget's 15 % (``rc3_shot_budget.TOLERANCE``),
the room the shot budget gives a plan. A range the Direction model wrote in its issues is used instead only when it
agrees with the count within ``AGREE_MARGIN_SEC`` / ``AGREE_MARGIN_SHARE``; the record names the source either way.

``visible`` decides whether a suggestion is shown again after a stored decision: a dismissed suggestion stays hidden
while the target is the same and the new suggestion is close to the dismissed one (``SAME_ADVICE_SEC`` /
``SAME_ADVICE_SHARE``); a materially different one shows once more.
"""

from __future__ import annotations

import math
import re
from typing import Any

from app.core import rc3_duration
from app.core.rc3_target_duration import MAX_TARGET_DURATION_SEC, target_duration_problem
from app.prompts.rc3_shot_budget import TOLERANCE as SHOT_BUDGET_TOLERANCE

# Seconds a viewer needs, at the least, to read each kind of beat on screen.
ACTION_SEC = 1.2  # a gesture or a movement: about two thirds of a 2 s insert
REACTION_SEC = 0.8  # a look or a face that changes
LINE_GAP_SEC = 0.4  # the breath between one line and the next (rc3_duration.LEAD_SEC is the clip's own onset)
ESTABLISH_SEC = 1.5  # showing a new place once per scene

# A Direction model's own range is used when it is this close to the count (at both ends).
AGREE_MARGIN_SEC = 5.0
AGREE_MARGIN_SHARE = 0.15

# A new suggestion is "the same advice" as a dismissed one when its recommended length is this close.
SAME_ADVICE_SEC = 5.0
SAME_ADVICE_SHARE = 0.10

BASIS_ESTIMATE = "estimate"
BASIS_DIRECTION = "direction"
CONFIDENCE_HIGH, CONFIDENCE_MEDIUM, CONFIDENCE_LOW = "high", "medium", "low"

# A range in a model's issue message: "45–52 s", "45-52초", "45~52 seconds", "45 to 52 sec".
_RANGE = re.compile(
    r"(?<!\d)(\d{1,3})(?:\s*(?:s|sec|seconds|초))?\s*(?:–|—|-|~|to|에서)\s*(\d{1,3})\s*(?:s\b|sec|seconds|초)",
    re.IGNORECASE,
)
_BETWEEN = re.compile(r"\bbetween\s+(\d{1,3})(?:\s*(?:s|sec|seconds))?\s+and\s+(\d{1,3})\s*(?:s\b|sec)", re.IGNORECASE)
_DURATION_CODE = re.compile(r"DURATION|LENGTH|RUNTIME|TIME", re.IGNORECASE)


def _valid_target(value: Any) -> bool:
    return target_duration_problem({"target_duration_sec": value}) is None


def _beats(script: dict[str, Any] | None) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """``(scene, beat)`` for every beat of the script, in order."""
    out = []
    for scene in (script or {}).get("scenes") or []:
        if isinstance(scene, dict):
            out.extend((scene, beat) for beat in scene.get("beats") or [] if isinstance(beat, dict))
    return out


def _spoken(beat: dict[str, Any]) -> bool:
    return beat.get("kind") == "dialogue" or beat.get("delivery") in ("spoken", "voiceover")


def beat_sec(beat: dict[str, Any]) -> float:
    """The least time one beat needs on screen."""
    if _spoken(beat):
        return rc3_duration.speech_sec(str(beat.get("text") or "")) + LINE_GAP_SEC
    return REACTION_SEC if beat.get("kind") == "reaction" else ACTION_SEC


def script_need(script: dict[str, Any] | None) -> dict[str, Any]:
    """The script's minimum: seconds per kind of beat and in all."""
    beats = _beats(script)
    lines = [b for _, b in beats if _spoken(b)]
    actions = [b for _, b in beats if not _spoken(b) and b.get("kind") != "reaction"]
    reactions = [b for _, b in beats if not _spoken(b) and b.get("kind") == "reaction"]
    scenes = [s for s in (script or {}).get("scenes") or [] if isinstance(s, dict) and s.get("beats")]
    lines_sec = sum(beat_sec(b) for b in lines)
    moments_sec = len(actions) * ACTION_SEC + len(reactions) * REACTION_SEC
    scenes_sec = len(scenes) * ESTABLISH_SEC
    return {
        "lines": len(lines),
        "linesSec": round(lines_sec, 1),
        "actions": len(actions),
        "reactions": len(reactions),
        "momentsSec": round(moments_sec, 1),
        "scenes": len(scenes),
        "scenesSec": round(scenes_sec, 1),
        "totalSec": round(lines_sec + moments_sec + scenes_sec, 1),
    }


def direction_floor(direction: dict[str, Any] | None, script: dict[str, Any] | None) -> dict[str, Any] | None:
    """The Direction's minimum: each shot is at least one ``RENDER_MIN`` clip, and long enough for its own beats."""
    shots = [s for s in (direction or {}).get("shots") or [] if isinstance(s, dict)]
    if not shots:
        return None
    by_id = {b.get("beat_id"): b for _, b in _beats(script)}
    total = 0.0
    for shot in shots:
        own = sum(beat_sec(by_id[b]) for b in shot.get("primary_beat_ids") or [] if b in by_id)
        total += max(float(rc3_duration.RENDER_MIN), own)
    return {"shots": len(shots), "totalSec": round(total, 1)}


def model_range(issues: Any) -> dict[str, Any] | None:
    """A length range the Direction model suggested in its free ``issues`` list, if any: ``{lowSec, highSec, code}``.

    Read from an issue whose code is about the length, or whose message names seconds; never a code the app
    defines."""
    for issue in issues or []:
        if not isinstance(issue, dict):
            continue
        code = str(issue.get("code") or "")
        message = str(issue.get("message") or "")
        if not (_DURATION_CODE.search(code) or re.search(r"초|second", message, re.IGNORECASE)):
            continue
        for match in (*_RANGE.finditer(message), *_BETWEEN.finditer(message)):
            low, high = int(match.group(1)), int(match.group(2))
            if 0 < low <= high:
                return {"lowSec": low, "highSec": high, "code": code}
    return None


def _agrees(model: dict[str, Any], low: int, high: int) -> bool:
    margin = max(AGREE_MARGIN_SEC, AGREE_MARGIN_SHARE * low)
    return abs(model["lowSec"] - low) <= margin and abs(model["highSec"] - high) <= margin


def _reason(key: str, text: str, **values: Any) -> dict[str, Any]:
    return {"key": key, "text": text, "values": values}


def recommended(low: int, high: int) -> int:
    """The one length the "Use" button offers: the middle of the range, rounded down."""
    return (low + high) // 2


def advise(
    script: dict[str, Any] | None,
    target: Any,
    direction_doc: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """The suggestion for a run, or None when the target already gives the story enough time.

    ``direction_doc`` is the stored direction document (``direction``, ``issues``, ``shotBudget``), when one exists.
    Returns ``{suggestedLowSec, suggestedHighSec, recommendedSec, targetSec, needSec, reasons, basis, confidence}``.
    """
    if not _valid_target(target) or not _beats(script):
        return None
    target = float(target)
    need = script_need(script)
    direction = (direction_doc or {}).get("direction") if isinstance(direction_doc, dict) else None
    floor = direction_floor(direction, script)
    need_sec = max(need["totalSec"], floor["totalSec"] if floor else 0.0)
    if need_sec <= target + rc3_duration.tolerance(target):
        return None

    low = math.ceil(need_sec)
    high = math.ceil(need_sec * (1 + SHOT_BUDGET_TOLERANCE))
    reasons = []
    if need["lines"]:
        reasons.append(_reason(
            "lines", f"{need['lines']} spoken lines need about {round(need['linesSec'])} seconds to be said in full.",
            count=need["lines"], sec=round(need["linesSec"]),
        ))
    moments = need["actions"] + need["reactions"]
    if moments:
        reasons.append(_reason(
            "moments", f"{moments} actions and reactions need about {round(need['momentsSec'])} seconds to be seen.",
            count=moments, sec=round(need["momentsSec"]),
        ))
    if need["scenes"]:
        reasons.append(_reason(
            "scenes", f"{need['scenes']} places each need a moment to be shown: about {round(need['scenesSec'])} seconds.",
            count=need["scenes"], sec=round(need["scenesSec"]),
        ))
    if floor and floor["totalSec"] > need["totalSec"]:
        reasons.append(_reason(
            "shots",
            f"The Direction has {floor['shots']} shots, and each shot lasts at least {rc3_duration.RENDER_MIN} seconds "
            f"({round(floor['totalSec'])} seconds in all).",
            count=floor["shots"], min=rc3_duration.RENDER_MIN, sec=round(floor["totalSec"]),
        ))

    basis, confidence = BASIS_ESTIMATE, CONFIDENCE_MEDIUM
    model = model_range((direction_doc or {}).get("issues") if isinstance(direction_doc, dict) else None)
    if model and model["lowSec"] > target and _agrees(model, low, high):
        low, high = model["lowSec"], model["highSec"]
        basis, confidence = BASIS_DIRECTION, CONFIDENCE_HIGH
        reasons.append(_reason(
            "direction_agrees", f"The Direction step also found that the story needs {low}–{high} seconds.",
            low=low, high=high,
        ))
    elif model:
        reasons.append(_reason(
            "direction_differs",
            f"The Direction step suggested {model['lowSec']}–{model['highSec']} seconds; that does not match the "
            "count of lines and moments, so the count is used.",
            low=model["lowSec"], high=model["highSec"],
        ))

    if low > MAX_TARGET_DURATION_SEC:
        confidence = CONFIDENCE_LOW
        reasons.append(_reason(
            "over_max",
            f"Even the longest video ({MAX_TARGET_DURATION_SEC} seconds) is shorter than this story needs; "
            "some moments will have to be cut.",
            max=MAX_TARGET_DURATION_SEC,
        ))
    low = min(low, MAX_TARGET_DURATION_SEC)
    high = min(max(high, low), MAX_TARGET_DURATION_SEC)
    if recommended(low, high) <= target:
        # 12-18 review: capped at the longest video, the suggestion would be the target itself ("Use 180 seconds"
        # while 180 is set): nothing longer can be offered, so no advice.
        return None
    return {
        "suggestedLowSec": low,
        "suggestedHighSec": high,
        "recommendedSec": recommended(low, high),
        "targetSec": int(target) if target.is_integer() else target,
        "needSec": round(need_sec, 1),
        "reasons": reasons,
        "basis": basis,
        "confidence": confidence,
    }


def same_advice(stored: dict[str, Any] | None, advice: dict[str, Any] | None) -> bool:
    """True when ``advice`` is close enough to a stored suggestion to count as the same one."""
    if not isinstance(stored, dict) or not advice:
        return False
    before = stored.get("recommendedSec")
    if type(before) not in (int, float):
        return False
    now = advice["recommendedSec"]
    return abs(now - before) <= max(SAME_ADVICE_SEC, SAME_ADVICE_SHARE * before)


def visible(advice: dict[str, Any] | None, decision: dict[str, Any] | None) -> bool:
    """Whether to show ``advice`` given the run's stored ``durationAdvice`` decision.

    - nothing to advise: hidden;
    - dismissed, the same target, and the same advice: hidden (a materially different one shows once more);
    - accepted: the target changed, so a new suggestion for the new target is shown as any other.
    """
    if not advice:
        return False
    if not isinstance(decision, dict) or not decision.get("dismissedAt"):
        return True
    if decision.get("fromSec") != advice["targetSec"]:
        return True
    return not same_advice(decision.get("suggested"), advice)


def stored_suggestion(advice: dict[str, Any]) -> dict[str, Any]:
    """What the run doc keeps of a suggestion (no reasons: they are recomputed on every read)."""
    return {k: advice[k] for k in ("suggestedLowSec", "suggestedHighSec", "recommendedSec", "basis", "confidence")}


# What was made for the old length and is to be redone after the length changes, in pipeline order.
REDO_DIRECTION, REDO_STORYBOARD, REDO_VIDEO = "direction", "storyboard", "video"


def redo_steps(directions: int, storyboards: int, video_plans: int) -> list[str]:
    """The later steps made for the old length (nothing is re-run: the producer starts each one)."""
    return [step for step, count in ((REDO_DIRECTION, directions), (REDO_STORYBOARD, storyboards),
                                     (REDO_VIDEO, video_plans)) if count]
