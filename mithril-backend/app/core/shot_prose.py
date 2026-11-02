"""Parse the shot grammar a clip was actually rendered with out of its prose.

#875 (WP3) needs ground-truth labels for the VLM accuracy probe. The obvious source —
`shot_camera.select_shot_and_camera`'s `shotType`/`cameraMovement` — is the wrong one, and
measurably so: on the part_1 corpus those enums disagree with the rendered prose on 9/9
clips for shot size and 6/9 for camera movement. They lose because they are only an
*instruction*. `storyboard_generation.py:500` writes them into the storyboard prompt as a
`Shot: close_up / static` line; the model answers with `ECU (12mm) ... slow push-in`, and it
is that answer — `dynamicDescription` — that becomes the video prompt. The render follows
the prose, so the prose is the only honest label.

Two things the enum schema cannot represent and this module therefore does:

  * Clips are usually TWO-STAGE: "ECU (14mm) fixed ... then performs a very slow pull-out to
    a CU (28mm)". No single `shot_type` is correct for that clip, so `opening_shot` and
    `closing_shot` are returned separately. `closing_shot` is None for a clip that holds.
  * A clip can carry several moves ("orbit ... then tilts up"). `camera_moves` keeps them in
    order of appearance; `primary_move` picks the first non-static one, because that is the
    move an evaluator watching the frames would name.

The framing is read from the ANGLE OF VIEW first, token second. `direction_analysis.py:339`
requires the model to write the angle alongside the shot name -- "ECU (12deg)" -- against a
fixed ladder (ECU 8-18 / CU 18-29 / MS 29-47 / LS 47-84 / WS 84-107). The number is the more
reliable of the two: it is mandated, it is unambiguous, and when a clip writes "CU (15deg)"
the angle says the framing is really an ECU. The token is the fallback for prose that omits
the angle.

Pure functions only — no I/O, no LLM calls. Mirrors shot_camera.py's style, and deliberately
reuses its two enums so a parsed label is directly comparable to a computed one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.core.shot_camera import VALID_CAMERA_MOVEMENTS, VALID_SHOT_TYPES

# Ordered longest-token-first: "MCU" must be tried before "CU", and "extreme close-up"
# before "close-up", or the shorter alternative swallows the prefix and mislabels the shot.
_SHOT_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\bECU\b|\bextreme[\s-]+close[\s-]?ups?\b", "extreme_close_up"),
    (r"\bMCU\b|\bmedium[\s-]+close[\s-]?ups?\b", "medium_close_up"),
    (r"\bEWS\b|\bextreme[\s-]+wides?\b|\bestablishing\s+shots?\b", "extreme_wide"),
    (r"\bMWS\b|\bmedium[\s-]+wides?\b", "medium_wide"),
    (r"\bOTS\b|\bover[\s-]the[\s-]?shoulders?\b", "over_shoulder"),
    (r"\bPOV\b|\bpoint[\s-]of[\s-]view\b", "pov"),
    (r"\bCU\b|\bclose[\s-]?ups?\b", "close_up"),
    (r"\bMS\b|\bmedium\s+shots?\b", "medium"),
    (r"\bWS\b|\bwide\s+shots?\b", "wide"),
)

# `static` is deliberately absent from the move patterns and handled separately below.
# Matching a bare "static" here is a real false positive on this corpus: clip 9 reads
# "dissolves into swirling static", which is television noise, not a locked-off camera.
_MOVE_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"push(?:es|ed|ing)?[\s-]?ins?\b|dolly\s+ins?\b|pull(?:s|ed|ing)?[\s-]?outs?\b"
     r"|dolly\s+outs?\b|\bdolly(?:s|ing)?\b", "dolly"),
    (r"\borbit(?:s|ing)?\b|\btrack(?:s|ed|ing)?\b|\bfollow(?:s|ing)?\s+", "tracking"),
    (r"\bpan(?:s|ned|ning)?\b", "pan"),
    (r"\btilt(?:s|ed|ing)?\b", "tilt"),
    (r"zoom(?:s|ed|ing)?[\s-]?ins?\b", "zoom_in"),
    (r"zoom(?:s|ed|ing)?[\s-]?outs?\b", "zoom_out"),
    (r"\bhandheld\b|\bshaky\b", "handheld"),
)

# Camera-anchored stillness only, for the reason given above.
_STATIC_PATTERN = (
    r"\bfixed\b|\bholds?\b|\bheld\b|\blocked[\s-]?off\b|\bstatic\s+(?:camera|shot|frame)\b"
)


# Angle-of-view ladder from `app/prompts/direction_analysis.py:339`, as (max_deg, shot).
# Upper bounds are exclusive so a boundary value lands in the tighter bucket, matching how
# the ranges are written in the prompt ("ECU 8-18 / CU 18-29" -- 18 is a CU there, but the
# prompt's own examples use the lower bound of each band, so the tie goes to the tighter
# shot and is recorded either way).
#
# The prompt's "LS" and "WS" do not map onto the enum one-for-one: `VALID_SHOT_TYPES` has
# `wide` and `extreme_wide`, so LS (47-84) becomes `wide` and WS (84-107) `extreme_wide`.
_ANGLE_LADDER: tuple[tuple[float, str], ...] = (
    (18.0, "extreme_close_up"),
    (29.0, "close_up"),
    (47.0, "medium"),
    (84.0, "wide"),
    (float("inf"), "extreme_wide"),
)

# "(12deg)", "(12 deg)", "12°" -- the degree sign is what the prompt actually emits.
_ANGLE_PATTERN = r"(\d{1,3}(?:\.\d+)?)\s*(?:°|deg|degrees?)"


def shot_from_angle(degrees: float) -> str:
    """Map an angle of view onto `VALID_SHOT_TYPES` using the prompt's own ladder."""
    for upper, shot in _ANGLE_LADDER:
        if degrees < upper:
            return shot
    return "extreme_wide"


@dataclass
class ProseShotGrammar:
    """What the prose says the camera did. Every field is None/empty when the prose is
    silent — a silent clip is unlabelled, not `static`, and must not be scored as if a
    model guessing "static" got it right."""

    opening_shot: str | None = None
    closing_shot: str | None = None
    camera_moves: list[str] = field(default_factory=list)
    angles_deg: list[float] = field(default_factory=list)
    # True when the framing came from the mandated angle and the written token disagreed
    # with it, e.g. "CU (15deg)" -- 15 is inside the ECU band. Worth carrying: it is a
    # prompt-compliance signal in its own right, independent of what the VLM answers.
    angle_token_mismatch: bool = False

    @property
    def primary_move(self) -> str | None:
        """First non-static move, else "static" if the prose anchors the camera, else None."""
        for move in self.camera_moves:
            if move != "static":
                return move
        return "static" if self.camera_moves else None

    @property
    def is_multi_stage(self) -> bool:
        return self.closing_shot is not None and self.closing_shot != self.opening_shot

    @property
    def has_label(self) -> bool:
        return self.opening_shot is not None or bool(self.camera_moves)


def _ordered_matches(text: str, patterns: tuple[tuple[str, str], ...]) -> list[tuple[int, str]]:
    """(position, label) for every pattern hit, in order of appearance in the text.

    Overlaps are dropped: "medium close-up" matches both the MCU pattern and the CU one, and
    keeping both would invent a shot change that the prose never describes.
    """
    spans: list[tuple[int, int, str]] = []
    for pattern, label in patterns:
        for match in re.finditer(pattern, text, re.IGNORECASE):
            start, end = match.span()
            if any(start < s_end and s_start < end for s_start, s_end, _ in spans):
                continue
            spans.append((start, end, label))
    spans.sort(key=lambda s: s[0])
    return [(start, label) for start, _, label in spans]


def all_shots(text: str | None) -> set[str]:
    """Every framing the text names by token, not just the first and last distinct one.

    For checking whether a description *mentions* a shot (#969 approach agreement). Not a
    label for a rendered clip: use `parse_shot_prose` for that.
    """
    return {label for _, label in _ordered_matches(text or "", _SHOT_PATTERNS)}


def parse_shot_prose(text: str | None) -> ProseShotGrammar:
    """Extract the shot grammar from one clip's `dynamicDescription` / `narrativeAction`.

    Returns an empty grammar for prose that never names a framing or a move — which is the
    normal case for `narrativeAction`, whose #633 sanitization strips camera language on
    purpose. Feed this `dynamicDescription`: that is the field the video prompt is built
    from, so it is the field the render reflects.
    """
    grammar = ProseShotGrammar()
    if not text or not text.strip():
        return grammar

    # Angles first: mandated by the prompt, numeric, and not subject to the model calling a
    # 15-degree framing a "CU". Falls back to the written token when no angle is given.
    angles = [
        (match.start(), float(match.group(1)))
        for match in re.finditer(_ANGLE_PATTERN, text)
    ]
    grammar.angles_deg = [deg for _, deg in angles]

    shots = _ordered_matches(text, _SHOT_PATTERNS)

    if angles:
        framings = [(pos, shot_from_angle(deg)) for pos, deg in angles]
        if shots:
            grammar.angle_token_mismatch = shots[0][1] != framings[0][1]
    else:
        framings = shots

    if framings:
        grammar.opening_shot = framings[0][1]
        # Last *distinct* framing, so "ECU ... ECU ... CU" closes on CU rather than on a
        # restatement of the opening.
        for _, label in reversed(framings):
            if label != grammar.opening_shot:
                grammar.closing_shot = label
                break

    moves = _ordered_matches(text, _MOVE_PATTERNS)
    grammar.camera_moves = [label for _, label in moves]
    if not grammar.camera_moves and re.search(_STATIC_PATTERN, text, re.IGNORECASE):
        grammar.camera_moves = ["static"]

    assert grammar.opening_shot is None or grammar.opening_shot in VALID_SHOT_TYPES
    assert all(m in VALID_CAMERA_MOVEMENTS for m in grammar.camera_moves)
    return grammar
