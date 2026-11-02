"""#969: one honest "final shot" per clip, read from the text that reaches the models.

Pass A stores `shotType: "medium"` / `cameraMovement: "static"` on every clip as a placeholder,
and nothing replaces it, so those fields say nothing about what gets rendered. What does reach
the models:

  * Beat clips (#923): the video prompt is beats + `Camera:` / `Style:` / `Avoid:` lines and
    names no shot size. The framing comes from the start frame, drawn from `imagePrompt` (and
    `imagePromptEnd` for the closing frame). The DA `dynamicDescriptionA-D` text is kept for
    archive only and never reaches the video model, so it is never a framing source here.
  * Multi-shot clips: the video prompt reads `Shot 1: ..., camera X. Shot 2: ..., camera Y.`
  * Legacy clips: the video prompt is built from `dynamicDescriptionA`.

Pure function, no I/O, no LLM call. Parsing is `shot_prose.parse_shot_prose`, shared with the
#875 evaluator so there is one parser. A field the text never names is `None`, never a guess.
"""

from __future__ import annotations

import re

from app.core.shot_prose import parse_shot_prose

# Beat-format `cameraTechnique` -> `VALID_CAMERA_MOVEMENTS`. `dutch_angle` tilts the horizon and
# moves nothing, so it has no entry and the `Camera:` line decides.
_TECHNIQUE_MOVE: dict[str, str] = {
    "push_in": "dolly",
    "pull_out": "dolly",
    "tracking": "tracking",
    "slow_orbit": "tracking",
    "fixed": "static",
    "slow_pan": "pan",
    "crane_up": "tilt",
    "handheld": "handheld",
}

_AVOID_LINE = re.compile(r"\bAvoid:.*", re.IGNORECASE | re.DOTALL)
_SHOT_CAMERA = re.compile(r"\bShot\s+\d+:.*?,\s*camera\s+(.*?)\.(?=\s*Shot\s+\d+:|\s*$)", re.DOTALL)


# #666: start frame already encodes setting/style/mood — restating them in the prompt wastes
# conditioning. Lighting is the one dimension that can legitimately change mid-clip, so it's
# kept only when the notes describe a shift away from the start frame.
_LIGHTING_TRANSITION_MARKERS = (
    "shift", "transition", "fade", "melt", "turn to", "turns to", "turning to",
    "cross-fade", "crossfade", "warms to", "cools to", "brightens", "dims to",
    "flickers on", "kicks in", "cuts to",
)


def _lighting_departs_start_frame(lighting_notes: str) -> bool:
    lowered = lighting_notes.lower()
    return any(marker in lowered for marker in _LIGHTING_TRANSITION_MARKERS)


def _legacy_shot_text(doc: dict, shots_a: list[dict] | None) -> str:
    """Parser input for a non-beat clip: the `videoPromptA` text the backend wrote before #987
    (`Shot N:` blocks, or `Action:` + `Camera:`, then conditional `Lighting:` and `Avoid:`).

    Not a prompt and never sent: `assemble_video_prompts` makes the sent text. It stays here so
    `finalShot` reads the same words as before.
    """
    if shots_a:
        parts = [
            f"Shot {i}: {(s.get('action') or '').strip()}, camera {(s.get('camera') or '').strip()}."
            for i, s in enumerate(shots_a, start=1)
        ]
    elif doc.get("narrativeAction"):
        parts = [f"Action: {doc['narrativeAction']}", f"Camera: {doc.get('dynamicDescriptionA', '')}"]
    else:
        parts = [f"Dynamic Description: {doc.get('dynamicDescriptionA', '')}"]
    lighting_notes = doc.get("lightingNotes", "")
    if lighting_notes and _lighting_departs_start_frame(lighting_notes):
        parts.append(f"Lighting: {lighting_notes}")
    if doc.get("negativeConstraints"):
        parts.append(f"Avoid: {doc['negativeConstraints']}")
    return " ".join(parts).strip()


def _empty() -> dict:
    return {
        "openingShot": None,
        "closingShot": None,
        "primaryMove": None,
        "framingSource": None,
        "moveSource": None,
    }


def _strip_avoid(text: str | None) -> str:
    """The `Avoid:` list names things the clip must not do ("camera shake"), not what it does."""
    return _AVOID_LINE.sub("", text or "").strip()


def attach_final_shot(built: dict, storyboard_clip: dict | None) -> None:
    """Set `built["doc"]["finalShot"]` from a `build_direction_analysis_result` return value.

    A beat clip reads its start frame and `cameraMove` and never the prompt text; every other
    clip reads `_legacy_shot_text`.

    Always the full object: the per-part write is a deep `set(merge=True)`, so explicit `None`s
    keep an earlier run's values from surviving. The caller owns the gate.
    """
    clip = storyboard_clip or {}
    doc = built["doc"]
    video_text = None if doc.get("beats") else _legacy_shot_text(doc, built.get("shots_a"))
    doc["finalShot"] = resolve_final_shot(doc, video_text, clip.get("imagePrompt"), clip.get("imagePromptEnd"))


def resolve_final_shot(
    doc: dict,
    video_prompt: str | None,
    image_prompt: str | None,
    image_prompt_end: str | None,
) -> dict:
    """`{openingShot, closingShot, primaryMove, framingSource, moveSource}`; `None` where silent.

    `doc` is the built Direction Analysis doc. `video_prompt` is `videoPromptA`, the default
    variant. Always returns the full object so a merge write overwrites an earlier run's keys.
    """
    result = _empty()
    video_text = _strip_avoid(video_prompt)

    if doc.get("beats"):
        start = parse_shot_prose(image_prompt)
        if start.opening_shot:
            result["openingShot"] = start.opening_shot
            result["framingSource"] = "start_frame"
            end = parse_shot_prose(image_prompt_end).opening_shot or start.closing_shot
            result["closingShot"] = end if end and end != start.opening_shot else None

        technique = (doc.get("cameraTechnique") or "").strip()
        move = _TECHNIQUE_MOVE.get(technique)
        if move is None:
            move = parse_shot_prose(doc.get("cameraMove")).primary_move
        if move:
            result["primaryMove"] = move
            result["moveSource"] = "camera_line"
        return result

    cameras = _SHOT_CAMERA.findall(video_text)
    if len(cameras) >= 2:
        first, second = parse_shot_prose(cameras[0]), parse_shot_prose(cameras[1])
        opening = first.opening_shot
        closing = second.opening_shot
        move = first.primary_move
        if move in (None, "static"):
            move = second.primary_move or move
    else:
        grammar = parse_shot_prose(video_text)
        opening, closing, move = grammar.opening_shot, grammar.closing_shot, grammar.primary_move

    if opening:
        result["openingShot"] = opening
        result["closingShot"] = closing if closing and closing != opening else None
        result["framingSource"] = "video_prompt"
    if move:
        result["primaryMove"] = move
        result["moveSource"] = "video_prompt"
    return result
