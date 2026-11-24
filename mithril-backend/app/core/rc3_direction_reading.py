"""Step 4 direction reading: pure logic (STEP4_DIRECTION_TARGET_ARCHITECTURE.md §3-§5).

Behind ``rc3_direction_reading_enabled`` and, per direction, the forward-only mark ``directionReading``:

- ``split_reply``: takes the model's reading and each shot's notes (framing, camera reason, reactions) off the 03
  reply, so what remains is exactly the package reply (``check_direction`` and every later stage see the package
  shot, as before).
- ``build_reading``: validates the reading and the shot notes, keeps what is valid, and lists what code can verify
  as advice (``directionAdvice``): scene coverage and order, beats, events and reveal timing, actors, note refs, and
  craft advice (flat or all-high tension, crowded key moments, repeated framing, scenes with more shots than time).
  Advice never blocks: the reading explains, the approved object is the shot list.
- ``framing_breaks`` and ``shot_rule_codes``: the one-framing and shot-budget rules as check errors
  (``SHOT_MULTI_FRAMING:<shot_id>``, ``SHOT_BUDGET``), computed by ``run_check_direction`` so an edit recomputes them.

No provider, Firestore, S3 or settings. The cut detector is a heuristic: both codes are overridable with a reason.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any

from app.prompts.rc3 import contracts
from app.prompts.rc3_direction_reading import (
    READING_VERSION,
    SHOT_NOTE_FIELDS,
    reading_schema_errors,
    shot_note_schema_errors,
)
from app.prompts.rc3_shot_budget import TOLERANCE, shot_budget

# The forward-only mark a direction gets when it is created with the switch on; its value is the reading version.
MARK = "directionReading"

MULTI_FRAMING = "SHOT_MULTI_FRAMING"
BUDGET = "SHOT_BUDGET"

# The shortest clip a shot can become (rc3_shot_budget.BUDGET_REQUEST_DURATIONS_SEC starts at 4 s).
MIN_CLIP_SEC = 4
# Consecutive shots of one scene with the same size and angle before the framing is called repetitive.
REPEATED_FRAMING_RUN = 4
# A key moment that shares its shot with this many beats or more cannot be given emphasis.
CROWDED_BEATS = 3
# Detail lists in advice are cut to this length (Firestore docs stay small).
_DETAIL_MAX = 5


def is_marked(doc: dict[str, Any] | None) -> bool:
    """True for a direction created with the reading on (forward only)."""
    value = (doc or {}).get(MARK)
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


# --------------------------------------------------------------------------- splitting the reply


@dataclass
class SplitReply:
    """The package reply, and what the extension added to it, untouched."""

    reply: Any
    reading: Any = None
    notes: list[dict[str, Any]] = field(default_factory=list)


def split_reply(reply: Any) -> SplitReply:
    """Take ``reading`` and the shots' ``framing``/``camera_reason``/``reactions`` off a 03 reply.

    The returned ``reply`` is a new object; the input is not changed. A reply that is not an object is returned as
    is (the package check then rejects it as before)."""
    if not isinstance(reply, dict):
        return SplitReply(reply)
    package = {key: value for key, value in reply.items() if key != "reading"}
    notes: list[dict[str, Any]] = []
    payload = package.get("payload")
    if isinstance(payload, dict) and isinstance(payload.get("shots"), list):
        shots: list[Any] = []
        for shot in payload["shots"]:
            if isinstance(shot, dict):
                note = {name: copy.deepcopy(shot[name]) for name in SHOT_NOTE_FIELDS if name in shot}
                if note:
                    notes.append({"shot_id": shot.get("shot_id"), **note})
                shot = {key: value for key, value in shot.items() if key not in SHOT_NOTE_FIELDS}
            shots.append(shot)
        package["payload"] = {**payload, "shots": shots}
    return SplitReply(package, copy.deepcopy(reply.get("reading")), notes)


def package_schema_errors(reply: Any) -> list[str]:
    """The ``call_stage`` validator for an extended reply: the package schema on what ``split_reply`` leaves.

    The reading and the notes are checked after the call (``build_reading``), never here, so a broken reading never
    discards the paid shots."""
    return contracts.schema_errors("direction", split_reply(reply).reply)


# --------------------------------------------------------------------------- the reading and its advice


def _advice(code: str, ref: str | None = None, detail: Any = None) -> dict[str, Any]:
    item: dict[str, Any] = {"code": code, "ref": ref}
    if detail is not None:
        item["detail"] = detail[:_DETAIL_MAX] if isinstance(detail, list) else detail
    return item


def _scene_index(script: dict[str, Any]) -> list[dict[str, Any]]:
    return [scene for scene in (script or {}).get("scenes") or [] if isinstance(scene, dict)]


def _scene_actors(scene: dict[str, Any]) -> set[str]:
    return {ref for beat in scene.get("beats") or [] for ref in beat.get("actor_refs") or []}


def _first_scene_of_events(scenes: list[dict[str, Any]]) -> dict[str, str]:
    first: dict[str, str] = {}
    for scene in scenes:
        for beat in scene.get("beats") or []:
            for event in beat.get("event_refs") or []:
                first.setdefault(event, scene.get("scene_id"))
    return first


def _check_scenes(reading: dict[str, Any], script: dict[str, Any], story_pack: dict[str, Any]) -> list[dict]:
    advice: list[dict[str, Any]] = []
    scenes = _scene_index(script)
    by_id = {scene.get("scene_id"): scene for scene in scenes}
    expected = [scene.get("scene_id") for scene in scenes]
    got = [entry.get("scene_id") for entry in reading.get("scenes") or []]
    if got != expected:
        advice.append(_advice("READING_SCENES", None, {"expected": expected, "got": got}))
    first_scene = _first_scene_of_events(scenes)
    known_events = set(first_scene) | {
        event.get("event_id") for event in (story_pack or {}).get("events") or [] if isinstance(event, dict)
    }
    for entry in reading.get("scenes") or []:
        scene_id = entry.get("scene_id")
        scene = by_id.get(scene_id)
        if scene is None:
            continue  # already in READING_SCENES
        beat_ids = {beat.get("beat_id") for beat in scene.get("beats") or []}
        actors = _scene_actors(scene)
        for moment in entry.get("key_moments") or []:
            if moment.get("beat_id") not in beat_ids:
                advice.append(_advice("READING_BEAT", f"{scene_id}/{moment.get('beat_id')}"))
        for event in entry.get("reveals") or []:
            if event not in known_events:
                advice.append(_advice("READING_EVENT", f"{scene_id}/{event}"))
            elif first_scene.get(event) != scene_id:
                advice.append(_advice("READING_REVEAL", f"{scene_id}/{event}", {"firstShownIn": first_scene.get(event)}))
        for shift in entry.get("character_shifts") or []:
            if shift.get("actor_ref") not in actors:
                advice.append(_advice("READING_ACTOR", f"{scene_id}/{shift.get('actor_ref')}"))
    return advice


def _check_tension(reading: dict[str, Any]) -> list[dict[str, Any]]:
    entries = reading.get("scenes") or []
    if len(entries) < 3:
        return []
    values = [value for entry in entries for value in ((entry.get("tension") or {}).get("start"), (entry.get("tension") or {}).get("end"))]
    if any(not isinstance(value, int) for value in values):
        return []
    if max(values) == min(values):
        return [_advice("TENSION_FLAT", None, {"value": values[0]})]
    if min(values) >= 4:
        return [_advice("TENSION_ALL_HIGH", None, {"lowest": min(values)})]
    return []


def _check_script_notes(reading: dict[str, Any], script: dict[str, Any]) -> list[dict[str, Any]]:
    scenes = _scene_index(script)
    refs = {scene.get("scene_id") for scene in scenes} | {
        beat.get("beat_id") for scene in scenes for beat in scene.get("beats") or []
    }
    return [
        _advice("READING_NOTE_REF", note.get("ref"))
        for note in reading.get("script_notes") or []
        if note.get("ref") not in refs
    ]


def _check_key_moment_shots(reading: dict[str, Any], direction: dict[str, Any] | None) -> list[dict[str, Any]]:
    shot_of_beat = {
        beat: shot for shot in (direction or {}).get("shots") or [] for beat in shot.get("primary_beat_ids") or []
    }
    advice = []
    for entry in reading.get("scenes") or []:
        for moment in entry.get("key_moments") or []:
            shot = shot_of_beat.get(moment.get("beat_id"))
            if shot and len(shot.get("primary_beat_ids") or []) >= CROWDED_BEATS:
                advice.append(
                    _advice(
                        "KEY_MOMENT_CROWDED",
                        f"{shot.get('shot_id')}/{moment.get('beat_id')}",
                        {"beats": len(shot.get("primary_beat_ids") or [])},
                    )
                )
    return advice


def _check_shot_notes(
    notes: list[dict[str, Any]],
    direction: dict[str, Any] | None,
    script: dict[str, Any],
    invalid: set[Any] = frozenset(),
) -> list[dict[str, Any]]:
    advice: list[dict[str, Any]] = []
    shots = (direction or {}).get("shots") or []
    by_shot = {note.get("shot_id"): note for note in notes}
    scenes = {scene.get("scene_id"): scene for scene in _scene_index(script)}
    for shot in shots:
        note = by_shot.get(shot.get("shot_id"))
        if note is None:
            if shot.get("shot_id") not in invalid:  # an invalid note is already named once
                advice.append(_advice("SHOT_NOTE_MISSING", shot.get("shot_id")))
            continue
        actors = _scene_actors(scenes.get(shot.get("scene_id")) or {})
        for reaction in note.get("reactions") or []:
            if reaction.get("actor_ref") not in actors:
                advice.append(_advice("READING_ACTOR", f"{shot.get('shot_id')}/{reaction.get('actor_ref')}"))
    # Repeated framing: a run of consecutive shots in one scene with the same size and angle.
    run_start, run_len, previous = None, 0, None
    for shot in shots:
        note = by_shot.get(shot.get("shot_id")) or {}
        framing = note.get("framing") or {}
        key = (shot.get("scene_id"), framing.get("size"), framing.get("angle")) if framing else None
        if key is not None and key == previous:
            run_len += 1
        else:
            if run_len >= REPEATED_FRAMING_RUN:
                advice.append(_advice("FRAMING_REPEATED", run_start, {"shots": run_len}))
            run_start, run_len = shot.get("shot_id"), 1 if key is not None else 0
        previous = key
    if run_len >= REPEATED_FRAMING_RUN:
        advice.append(_advice("FRAMING_REPEATED", run_start, {"shots": run_len}))
    return advice


def scene_time_advice(direction: dict[str, Any] | None, script: dict[str, Any]) -> list[dict[str, Any]]:
    """Scenes whose shots cannot fit their estimated length: shots x 4 s above the estimate + 15 %."""
    count: dict[str, int] = {}
    for shot in (direction or {}).get("shots") or []:
        count[shot.get("scene_id")] = count.get(shot.get("scene_id"), 0) + 1
    advice = []
    for scene in _scene_index(script):
        estimate = scene.get("estimated_duration_sec")
        shots = count.get(scene.get("scene_id"), 0)
        if type(estimate) not in (int, float) or estimate <= 0 or shots == 0:
            continue
        if shots * MIN_CLIP_SEC > estimate * (1 + TOLERANCE):
            advice.append(_advice("SCENE_SHOTS_OVER_TIME", scene.get("scene_id"), {"shots": shots, "estimatedSec": estimate}))
    return advice


def build_reading(
    split: SplitReply,
    direction: dict[str, Any] | None,
    script: dict[str, Any],
    story_pack: dict[str, Any] | None,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """``(reading, advice)`` for the direction document.

    ``reading`` keeps the valid parts as the model wrote them: ``story``, ``scenes`` and ``script_notes`` when the
    reading passes its schema, and ``shots`` (one entry per valid shot note, in shot order). It is ``None`` when
    nothing valid is left. ``direction`` is the linked package direction (``None`` for a blocked reply).
    """
    advice: list[dict[str, Any]] = []
    raw = split.reading
    reading_part: dict[str, Any] | None = None
    if raw is None:
        advice.append(_advice("READING_MISSING"))
    else:
        errors = reading_schema_errors(raw)
        if errors:
            advice.append(_advice("READING_INVALID", None, errors))
        else:
            reading_part = raw
    shots: list[dict[str, Any]] = []
    invalid: set[Any] = set()
    for note in split.notes:
        errors = shot_note_schema_errors(note)
        if errors:
            advice.append(_advice("SHOT_NOTE_INVALID", note.get("shot_id"), errors))
            invalid.add(note.get("shot_id"))
            continue
        shots.append(note)
    if reading_part is not None:
        advice += _check_scenes(reading_part, script, story_pack or {})
        advice += _check_tension(reading_part)
        advice += _check_script_notes(reading_part, script)
        advice += _check_key_moment_shots(reading_part, direction)
    if direction is not None:
        advice += _check_shot_notes(shots, direction, script, invalid)
        advice += scene_time_advice(direction, script)
    if reading_part is None and not shots:
        return None, advice
    reading: dict[str, Any] = {"version": READING_VERSION}
    if reading_part is not None:
        reading.update({key: reading_part[key] for key in ("story", "scenes", "script_notes")})
    reading["shots"] = shots
    return reading, advice


# --------------------------------------------------------------------------- the shot rules (check errors)

# Words that say the picture changes inside one shot: a cut, an alternation, a montage (Korean and English).
_CUT_WORDS = re.compile(
    r"다음\s*(컷|샷)|"
    r"컷\s*(이|을|으로)?\s*(바뀌|바꾸|전환)|"
    r"짧은\s*컷|컷들|여러\s*컷|컷\s*분할|컷\s*백|플래시\s*컷|점프\s*컷|"
    r"몽타주|교차\s*편집|교차하며|번갈아|"
    r"화면\s*(이|을)?\s*전환|(으로|로)\s*전환(한다|된다|하며|해)|"
    r"\bcuts?\s+to\b|\bthen\s+cut\b|\bnext\s+(shot|cut)\b|\bmontage\b|\bintercut|\bcutaway\b|"
    r"\balternat(e|es|ing)\s+between\b|\bsmash\s+cut\b|\bjump\s+cut\b",
    re.IGNORECASE,
)
# "Then … shows/frames …": a second presentation inside the same shot.
_THEN_SHOWS = re.compile(
    r"(이어서|이후|그\s*다음|그다음|다음으로|그리고\s*나서|\bthen\b)[^.。!?]{0,40}?"
    r"(클로즈\s*업|보여\s*준다|보여준다|비춘다|잡는다|담는다|\bshow(s)?\b|\bframe(s)?\b)",
    re.IGNORECASE,
)
# Shot sizes, longest first so "익스트림 클로즈업" is one size, not also "클로즈업".
_SIZE_WORDS: tuple[tuple[str, str], ...] = (
    ("extreme_wide", r"익스트림\s*(롱|와이드)\s*샷|extreme\s+(wide|long)\s+shot"),
    ("extreme_close_up", r"익스트림\s*클로즈\s*업|extreme\s+close[- ]?up"),
    ("medium_close", r"미디엄\s*클로즈\s*업|바스트\s*샷|medium\s+close[- ]?up|bust\s+shot"),
    ("close_up", r"클로즈\s*업|close[- ]?up"),
    ("medium", r"미디엄\s*샷|웨이스트\s*샷|medium\s+shot|waist\s+shot"),
    ("full", r"풀\s*샷|전신\s*샷|full\s+shot"),
    ("wide", r"와이드\s*샷|롱\s*샷|wide\s+shot|long\s+shot"),
)
_SIZE_RE = re.compile("|".join(f"(?P<{name}>{pattern})" for name, pattern in _SIZE_WORDS), re.IGNORECASE)
_STATIC = re.compile(r"정적|고정|움직임\s*없|움직이지\s*않|\bstatic\b|\blocked\b|\bfixed\b", re.IGNORECASE)


def _sizes(text: str) -> set[str]:
    return {match.lastgroup for match in _SIZE_RE.finditer(text) if match.lastgroup}


def framing_break(shot: dict[str, Any]) -> bool:
    """True when a shot's text describes more than one framing.

    A cut, alternation or montage word in its composition, camera movement or focus; "then … shows" in its
    composition; or two different shot sizes in its composition while its camera is described as static. A size
    change with a continuous camera move (a push-in) is one shot and is not flagged."""
    composition = str(shot.get("composition") or "")
    camera = str(shot.get("camera_movement") or "")
    text = " ".join((composition, camera, str(shot.get("focus") or "")))
    if _CUT_WORDS.search(text) or _THEN_SHOWS.search(composition):
        return True
    return len(_sizes(composition)) >= 2 and bool(_STATIC.search(camera))


def framing_breaks(direction: dict[str, Any] | None) -> list[str]:
    """Shot ids whose text describes more than one framing, in shot order."""
    return [str(shot.get("shot_id")) for shot in (direction or {}).get("shots") or [] if framing_break(shot)]


def shot_rule_codes(direction: dict[str, Any] | None, brief: dict[str, Any] | None) -> list[str]:
    """``SHOT_MULTI_FRAMING:<shot_id>`` per shot that breaks one framing, then ``SHOT_BUDGET`` when the shot count is
    outside ``target / 5`` within 15 % (no code without a usable target)."""
    codes = [f"{MULTI_FRAMING}:{shot_id}" for shot_id in framing_breaks(direction)]
    budget = shot_budget((brief or {}).get("target_duration_sec"))
    if budget is not None:
        low, high = budget
        count = len((direction or {}).get("shots") or [])
        if not low <= count <= high:
            codes.append(BUDGET)
    return codes
