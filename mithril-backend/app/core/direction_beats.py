"""Direction Analysis timed beats and the beat-format video prompt (#923, epic #916).

File B's "cut" is a timed beat inside ONE continuous clip, not a shot change. Direction
Analysis emits `beats: [{t, action}]`; this module validates them against the clip's
length and renders PD's target prompt shape:

    <setting>, one continuous shot.
    [0s] ...            (or a plain sentence per beat while timestamps are off)
    Camera: ...
    Light: ...
    Style: ...
    Avoid: cuts, ...

Pure functions only — no I/O, no LLM. The TS twin is `assembleSeedancePrompt.ts`; both render
this shape, and a clip without usable beats falls back to the legacy prompt in
`direction_analysis._build_video_prompt`.
"""

import re

from app.services.datasets.direction_type import DIRECTION_TYPES

MAX_BEATS = 6
MIN_BEATS = 2

# Banned in every direction type (File B v1.1 notes + the 2026-10-15 decision): jitter and
# flicker hurt Seedance regardless of genre, so the prompt always carries them.
ALWAYS_AVOID: tuple[str, ...] = ("cuts", "camera shake", "flickering light")

# File B avoid rules already covered by ALWAYS_AVOID (every type repeats them).
_ALWAYS_AVOID_RULE_MARKERS: tuple[str, ...] = ("흔들리는 카메라", "깜빡이는 조명")
# File B avoid rules about filling in storyboard fields or tags, not about the video.
_NON_VIDEO_RULE_MARKERS: tuple[str, ...] = ("shotType", "cinematicApproach", "장면 태그")

_LENGTH_SECONDS = re.compile(r"(\d+(?:\.\d+)?)")


def clip_seconds(clip: dict) -> float | None:
    """Clip runtime in seconds from `estimatedDurationSeconds`, else the `length` string ("8s")."""
    for raw in (clip.get("estimatedDurationSeconds"), clip.get("length")):
        if isinstance(raw, (int, float)) and not isinstance(raw, bool) and raw > 0:
            return float(raw)
        if isinstance(raw, str):
            match = _LENGTH_SECONDS.search(raw)
            if match and float(match.group(1)) > 0:
                return float(match.group(1))
    return None


def _round_half(value: float) -> float:
    return round(value * 2) / 2


def normalize_beats(raw: object, duration_s: float | None) -> list[dict]:
    """Clean model-emitted beats: sorted, half-second grid, inside the clip, starting at 0.

    Returns [] (use the legacy prompt) unless at least MIN_BEATS valid beats survive. Beats
    that land on the same second are kept in order — a beat is a moment, not a slot — but each
    is nudged half a second later so timestamps stay strictly increasing.
    """
    if not isinstance(raw, list):
        return []
    parsed: list[tuple[float, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        action = str(item.get("action") or "").strip()
        try:
            t = float(item.get("t"))
        except (TypeError, ValueError):
            continue
        if action:
            parsed.append((max(t, 0.0), action))
    if len(parsed) < MIN_BEATS:
        return []
    parsed.sort(key=lambda p: p[0])  # stable: equal t keeps the model's order
    parsed = parsed[:MAX_BEATS]

    beats: list[dict] = []
    prev = -0.5
    last_allowed = (duration_s - 0.5) if duration_s else None
    for i, (t, action) in enumerate(parsed):
        t = 0.0 if i == 0 else _round_half(t)
        if t <= prev:
            t = prev + 0.5
        if last_allowed is not None and t > last_allowed:
            break
        beats.append({"t": t, "action": action})
        prev = t
    return beats if len(beats) >= MIN_BEATS else []


def format_seconds(t: float) -> str:
    return f"{t:g}"


def render_beat_lines(beats: list[dict], timestamps: bool) -> list[str]:
    """`[2s] action` per beat with timestamps on; plain ordered sentences when off."""
    lines = []
    for beat in beats:
        action = beat["action"].strip()
        lines.append(f"[{format_seconds(beat['t'])}s] {action}" if timestamps else action)
    return lines


def clip_avoid_rules(scene_type: str | None, work_type: str | None) -> list[str]:
    """File B avoid rules for one clip: the scene type's plus the work type's, in that order.

    Decided in code so the combination never depends on the model; the model only translates
    each rule into the English `avoid` entry. Rules ALWAYS_AVOID already covers and rules about
    storyboard fields rather than the video are left out.
    """
    rules: list[str] = []
    for type_name in (scene_type, work_type):
        spec = DIRECTION_TYPES.get(type_name or "")
        if not spec:
            continue
        for rule in spec["avoid_rules"]:
            if rule in rules:
                continue
            if any(m in rule for m in _ALWAYS_AVOID_RULE_MARKERS + _NON_VIDEO_RULE_MARKERS):
                continue
            rules.append(rule)
    return rules


def check_avoid_translated(expected_rules: list[str], model_items: object) -> str | None:
    """Warn-only: the model must translate every `avoid_rules` entry one for one. Returns a
    warning string when the counts differ, else None."""
    got = len(model_items) if isinstance(model_items, list) else 0
    if got != len(expected_rules):
        return f"avoid has {got} item(s) for {len(expected_rules)} avoid rule(s)"
    return None


def build_avoid(model_items: object) -> list[str]:
    """`ALWAYS_AVOID` first, then the model's clip-relevant items, deduplicated."""
    items = list(ALWAYS_AVOID)
    if isinstance(model_items, str):
        model_items = [p for p in re.split(r"[;,\n]", model_items)]
    if isinstance(model_items, list):
        items += [str(x).strip().rstrip(".") for x in model_items if str(x).strip()]
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        key = item.lower()
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def build_beat_prompt(
    *,
    setting: str,
    beats: list[dict],
    camera: str,
    light: str,
    style: str,
    avoid: list[str],
    timestamps: bool,
    audio: str = "",
) -> str:
    """The beat-format prompt. Empty Camera/Light/Style/Audio lines are dropped, not left blank.

    `audio` is passed only for dialogue clips, matching the TS assembler's `Audio:` line.
    """
    setting = (setting or "").strip().rstrip(".,")
    lines = [f"{setting}, one continuous shot." if setting else "One continuous shot."]
    lines += render_beat_lines(beats, timestamps)
    for label, value in (("Camera", camera), ("Light", light), ("Style", style), ("Audio", audio)):
        value = (value or "").strip()
        if value:
            lines.append(f"{label}: {value}")
    if avoid:
        lines.append(f"Avoid: {', '.join(avoid)}")
    return "\n".join(lines)
