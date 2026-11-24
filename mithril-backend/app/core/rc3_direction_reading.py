"""Step 4 direction reading: pure logic (STEP4_DIRECTION_TARGET_ARCHITECTURE.md §3-§5).

Behind ``rc3_direction_reading_enabled`` and, per direction, the forward-only mark ``directionReading``:

- ``split_reply``: takes the model's reading and each shot's notes (framing, camera reason, reactions) off the 03
  reply, so what remains is exactly the package reply (``check_direction`` and every later stage see the package
  shot, as before).
- ``build_reading``: validates the reading and the shot notes, keeps what is valid, and lists what code can verify
  as advice (``directionAdvice``): scene coverage and order, beats, events and reveal timing, actors, note refs, and
  craft advice (flat or all-high tension, crowded key moments, key-moment plans that would put two framings in one
  clip, repeated framing, scenes with more shots than time, shot texts that look cut off). Advice never blocks: the
  reading explains, the approved object is the shot list.
- ``framing_breaks``, ``text_policy_breaks`` and ``shot_rule_codes``: the one-framing rule, the brief's text policy and
  the shot budget as check errors (``SHOT_MULTI_FRAMING:<shot_id>``, ``SHOT_TEXT_POLICY:<shot_id>``,
  ``SHOT_BUDGET``), computed by ``run_check_direction`` so an edit recomputes them.

No provider, Firestore, S3 or settings. The cut and text detectors are heuristics: every code is overridable with a
reason. Known limits: STEP4_POST_OPTION_A_FIX_REPORT.md §8.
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


def _check_key_moment_plans(reading: dict[str, Any], direction: dict[str, Any] | None) -> list[dict[str, Any]]:
    """F1: a key moment's treatment and shot plan against one framing per shot.

    - ``READING_TREATMENT_SEQUENCE``: the treatment narrates a sequence of framings ("…을 클로즈업으로 담고, 이어서
      반응 샷을 붙인다"); a shot list that copies it gets two framings in one clip.
    - ``KEY_MOMENT_PLAN_MULTI_FRAMING``: one planned shot (``shows`` + ``camera``) itself describes two framings.
    - ``KEY_MOMENT_NOT_SPLIT``: the plan has two or more shots but the shot that carries the beat describes more than
      one framing: the plan was copied into one clip instead of being split (the Option A S03_B05 case).
    Advice only; the shot itself also gets ``SHOT_MULTI_FRAMING`` from the shot rules."""
    shot_of_beat = {
        beat: shot for shot in (direction or {}).get("shots") or [] for beat in shot.get("primary_beat_ids") or []
    }
    advice: list[dict[str, Any]] = []
    for entry in reading.get("scenes") or []:
        scene_id = entry.get("scene_id")
        for moment in entry.get("key_moments") or []:
            beat_id = moment.get("beat_id")
            ref = f"{scene_id}/{beat_id}"
            if describes_two_framings(str(moment.get("treatment") or "")):
                advice.append(_advice("READING_TREATMENT_SEQUENCE", ref))
            plan = [p for p in moment.get("shots") or [] if isinstance(p, dict)]
            if any(describes_two_framings(str(p.get("shows") or ""), str(p.get("camera") or "")) for p in plan):
                advice.append(_advice("KEY_MOMENT_PLAN_MULTI_FRAMING", ref))
            shot = shot_of_beat.get(beat_id)
            if len(plan) >= 2 and shot is not None and framing_break(shot):
                advice.append(_advice("KEY_MOMENT_NOT_SPLIT", f"{shot.get('shot_id')}/{beat_id}", {"planned": len(plan)}))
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
        advice += _check_key_moment_plans(reading_part, direction)
    if direction is not None:
        advice += _check_shot_notes(shots, direction, script, invalid)
        advice += scene_time_advice(direction, script)
        advice += cut_off_advice(direction)
    if reading_part is None and not shots:
        return None, advice
    reading: dict[str, Any] = {"version": READING_VERSION}
    if reading_part is not None:
        reading.update({key: reading_part[key] for key in ("story", "scenes", "script_notes")})
    reading["shots"] = shots
    return reading, advice


# --------------------------------------------------------------------------- the shot rules (check errors)

# Phrases that name no framing change although they contain an editing or size word: crossing glances ("시선이
# 교차한다"), an intersection ("교차로"), a feeling or the light changing ("감정이 분노로 전환된다"), two people talking in
# turn, a next cut only announced, and a size the sentence denies ("클로즈업이 아닌"). Removed before anything is read.
_EXEMPT = re.compile(
    r"시선\s*(이|을|이\s*서로|을\s*서로)?\s*교차\w*|교차로|"
    r"(감정|분위기|표정|조명|색|빛|음악|톤|상황|기분|태도|말투)[^.。!?]{0,14}?전환\w*|"
    r"(대화|시선|대사|말|눈길|고개)[^.。!?]{0,10}?번갈아|번갈아\s*(가며\s*)?(바라보|쳐다보|말하|말한|가리키|향하|향한|오가)\w*|"
    r"다음\s*(컷|샷)\s*(을|를)?\s*(예고|암시|준비)\w*|"
    r"(클로즈\s*업|와이드|미디엄|풀\s*샷|롱\s*샷)[^.。!?]{0,14}?(않고|않는|아닌|아니라)",
    re.IGNORECASE,
)
# Words that say the picture changes inside one shot: a cut, an alternation, a montage, a split screen, an inserted
# reaction shot (Korean and English). A match is a second framing whatever the camera does.
_CUT_WORDS = re.compile(
    r"다음\s*(컷|샷)|"
    r"컷\s*(이|을|으로)?\s*(바뀌|바뀐|바뀔|바꾸|바꾼|바꿔|전환|넘어|이어|연결)|컷(한다|하여|해서|하며)|컷\s*(인|아웃)(?![가-힣])|"
    r"짧은\s*컷|컷들|여러\s*컷|컷\s*분할|컷\s*백|플래시\s*컷|점프\s*컷|인서트(?!로\s*쓰)|"
    r"몽타주|교차\s*편집|교차하며|교차\s*(시키|시킨|시켜)|번갈아|"
    r"(빠른|짧은|속도감\s*있는)\s*편집|편집(으로|하여|한다|되어|된)|이어\s*붙|"
    r"(짧은|여러)\s*장면들?(을|이)\s*[^.。!?]{0,12}?(나열|연달아|이어|빠르게|스쳐)|"
    r"화면\s*분할|분할\s*화면|리버스\s*(샷|앵글)|플래시\s*백|"
    r"(반응|리액션)\s*(샷|컷)\s*(을|를)?\s*(붙|이어\s*붙|넣|삽입)|(후|뒤|다음|이어서)[^.。!?]{0,20}?(반응|리액션)\s*(샷|컷)|"
    r"(샷|컷)\s*(을|를)\s*(붙인|붙여|붙이|이어\s*붙)|"
    r"화면\s*(이|을)?\s*전환|화면이\s*[^.。!?]{0,20}?(바뀌|바뀐|넘어\s*(가|간|갈)|옮겨\s*(가|간|갈))|"
    r"(으로|로)\s*전환(한다|된다|하며|해)|"
    r"\bcuts?\s+to\b|\bthen\s+cut\b|\bnext\s+(shot|cut)\b|\bmontage\b|\bintercut|\bcutaway\b|\binsert\s+shot\b|"
    r"\balternat(e|es|ing)\s+between\b|\bsmash\s+cut\b|\bjump\s+cut\b|\bsplit\s+screen\b|\breverse\s+shot\b|\bflashback\b",
    re.IGNORECASE,
)
# Verbs that present something to the viewer. "잡는다" only with a camera object (a face, an expression, a figure), so a
# character grabbing a wrist is not a framing; "비춘다" not when light is the subject.
_LIGHT = r"(햇살|햇빛|달빛|불빛|조명|빛|등불|네온|라이트|가로등)[^.。!?]{0,20}?비[춘추]"
_PRESENT = (
    r"클로즈\s*업|보여\s*준|보여준|보여\s*주|비춘다|비추|담는다|담아|담고|"
    r"(얼굴|표정|모습|반응|눈빛|눈|뒷모습|상반신|전신)\s*(을|를)?\s*[^.。!?]{0,10}?잡(는다|아|고)|"
    r"(화면|카메라|앵글|프레임)[^.。!?]{0,10}?잡(는다|아|고)|\bshow(s)?\b|\bframe(s)?\b"
)
# "Then … shows/frames …", "after X, Y fills the screen": a second presentation inside the same shot.
_THEN_SHOWS = re.compile(
    rf"(이어서|에\s*이어(서)?|이후|그\s*다음|그다음|다음으로|그리고\s*나서|\bthen\b)[^.。!?]{{0,40}}?({_PRESENT})|"
    r"에\s*이어(서)?,?[^.。!?]{0,40}?(화면을\s*채우|화면\s*가득)",
    re.IGNORECASE,
)
# "After showing X, (show) Y", "first shows X and …", "shows A and B in turn": no cut word at all.
_SEQUENCE = re.compile(
    rf"(보여\s*준|보여준|비춘|클로즈\s*업\s*한|클로즈업한|담은|끝난|끝나면|끝나자)\s*(뒤|후|다음)[^.。!?]{{0,40}}?({_PRESENT})|"
    r"먼저[^.。!?]{0,40}?(보여주고|비추고|담고|보여준\s*(뒤|후|다음))|"
    r"(차례로|차례차례|하나씩|순서대로)\s*(보여|비추|비춘|담)",
    re.IGNORECASE,
)
# Shot sizes, longest first so "익스트림 클로즈업" is one size, not also "클로즈업". A two-shot counts as a framing of
# its own: "2인 샷 … 나린의 얼굴을 클로즈업한다" under a fixed camera is two framings.
_SIZE_WORDS: tuple[tuple[str, str], ...] = (
    ("extreme_wide", r"익스트림\s*(롱|와이드)\s*샷|extreme\s+(wide|long)\s+shot"),
    ("extreme_close_up", r"익스트림\s*클로즈\s*업|extreme\s+close[- ]?up"),
    ("medium_close", r"미디엄\s*클로즈\s*업|바스트\s*샷|medium\s+close[- ]?up|bust\s+shot"),
    ("close_up", r"클로즈\s*업|close[- ]?up"),
    ("two_shot", r"2\s*인\s*샷|투\s*샷|two[- ]shot"),
    ("medium", r"미디엄\s*(샷|으로|사이즈)|웨이스트\s*샷|medium\s+shot|waist\s+shot"),
    ("full", r"풀\s*샷|전신\s*샷|full\s+shot"),
    ("wide", r"와이드\s*(샷|으로)|롱\s*샷|wide\s+shot|long\s+shot"),
)
_SIZE_RE = re.compile("|".join(f"(?P<{name}>{pattern})" for name, pattern in _SIZE_WORDS), re.IGNORECASE)
_STATIC = re.compile(r"정적|고정|움직임\s*없|움직이지\s*않|\bstatic\b|\blocked\b|\bfixed\b", re.IGNORECASE)
# One continuous camera move: a size change during it is still one shot.
_CONTINUOUS = re.compile(
    r"푸시\s*인|푸쉬\s*인|줌\s*(인|아웃)|틸트|패닝|팬\s*(한다|하며|해|하여)|트래킹|따라가|따라\s*간|따라\s*움직|"
    r"돌리\s*(인|아웃)|다가가|다가간|다가오|물러나|물러난|빠져\s*나|"
    r"\bpush(es)?[- ]?in\b|\bzoom|\btilt|\bpan(s|ning)?\b|\btrack(s|ing)?\b|\bdolly\b|\bfollow",
    re.IGNORECASE,
)


def _sizes(text: str) -> set[str]:
    return {match.lastgroup for match in _SIZE_RE.finditer(text) if match.lastgroup}


def describes_two_framings(text: str, camera: str = "", extra: str = "") -> bool:
    """True when a description asks for more than one framing in one continuous clip.

    ``text`` is the picture (a shot's composition, a key moment's treatment or planned shot), ``camera`` the camera
    move, ``extra`` other text read for cut words only (a shot's focus). Heuristic, in this order:

    1. a cut, alternation, montage or inserted-shot word anywhere (``_CUT_WORDS``);
    2. "then … shows", "after showing X … shows Y" in ``text`` (``_THEN_SHOWS``, ``_SEQUENCE``), unless the camera
       makes one continuous move and is not described as static (a push-in that ends on a close-up is one shot);
    3. two different shot sizes in ``text`` and ``extra`` while the camera is described as static.

    A size change with a continuous camera move is one shot and is not flagged.
    """
    text = _EXEMPT.sub(" ", str(text or ""))
    camera = _EXEMPT.sub(" ", str(camera or ""))
    extra = _EXEMPT.sub(" ", str(extra or ""))
    if _CUT_WORDS.search(" ".join((text, camera, extra))):
        return True
    static = bool(_STATIC.search(camera))
    continuous = not static and bool(_CONTINUOUS.search(camera or text))
    if not continuous:
        lit = re.sub(_LIGHT, " ", text)
        if _THEN_SHOWS.search(lit) or _SEQUENCE.search(lit) or (static and _SEQUENCE.search(camera + ". " + extra)):
            return True
    return static and len(_sizes(text + " " + extra)) >= 2


def framing_break(shot: dict[str, Any]) -> bool:
    """True when a shot's text describes more than one framing (``describes_two_framings`` on its composition, camera
    movement and focus)."""
    return describes_two_framings(
        str(shot.get("composition") or ""), str(shot.get("camera_movement") or ""), str(shot.get("focus") or "")
    )


def framing_breaks(direction: dict[str, Any] | None) -> list[str]:
    """Shot ids whose text describes more than one framing, in shot order."""
    return [str(shot.get("shot_id")) for shot in (direction or {}).get("shots") or [] if framing_break(shot)]


# --------------------------------------------------------------------------- the text policy (F3)

TEXT_POLICY = "SHOT_TEXT_POLICY"
# The shot fields that reach the storyboard and the clip; acting is checked too.
SHOT_TEXT_FIELDS = ("purpose", "entry_state", "exit_state", "camera_movement", "focus", "composition", "audio_intent")
# A mention that says no text is shown ("자막 없이", "텍스트나 자막은 사용하지 않는다") is not a request for text.
_NO_TEXT = re.compile(
    r"(자막|텍스트|글자|글씨|문구|캡션|레터링|말풍선|타이틀|제목)[^.。!?]{0,24}?"
    r"(없이|없는|없다|없음|않는다|않고|않으며|않도록|금지|빼고|제외|말\s*것|말고)|"
    r"\b(no|without)\s+(on[- ]?screen\s+)?(text|captions?|subtitles?|lettering|titles?)\b",
    re.IGNORECASE,
)
_APPEARS = r"(나타|떠오|뜨|뜬|띄|표시|박히|새겨|흐르|흐른|쓰여|써진)"
# A screen that belongs to the story: words on it are written words, not text over the picture.
_DEVICE = r"(휴대폰|핸드폰|스마트폰|폰|모니터|텔레비전|TV|노트북|컴퓨터|태블릿|전광판|시계|단말|CCTV|스크린도어)"
# Text laid over the picture: subtitles, captions, on-screen phrases, title cards, speech bubbles, sound-effect
# lettering, "a sentence appears at the bottom of the screen".
_OVERLAY = re.compile(
    r"자막|캡션|화면\s*문구|레터링|말풍선|타이틀\s*(카드|자막|문구|로고)|타이틀\s*(이|가)?\s*(뜬|뜨|띄|나타|떠오)|"
    r"제목\s*(카드|자막)|제목\s*(이|을)\s*(뜬|뜨|띄|나타|떠오)|"
    r"텍스트(?!\s*메시지)|(효과음|의성어|의태어)\s*(글자|글씨|문자)|"
    rf"(글자|글씨|문장|문구|표기)\s*(가|이|를|을|로)\s*[^.。!?]{{0,6}}?{_APPEARS}|"
    rf"(글자|글씨|문장|문구|내레이션|나레이션|해설)[^.。!?]{{0,14}}?화면[^.。!?]{{0,10}}?{_APPEARS}|"
    r"(흰|하얀|붉은|검은|금빛|금색)\s*(글씨|글자)|"
    r"\bon[- ]?screen\s+(text|captions?|titles?)\b|\bsubtitles?\b|\bcaptions?\b|\blettering\b|\btitle\s+cards?\b|"
    r"\bspeech\s+bubbles?\b|\btext\s+(appears|overlay|on\s+screen)\b",
    re.IGNORECASE,
)
# A quoted text that appears on the screen itself ("화면 중앙에 “…”가 나타난다"), not on a device in the story.
_SCREEN_QUOTE = re.compile(
    rf"화면\s*(중앙|하단|상단|아래|위|가운데|전체|한가운데)?(에|으로|위로|위에)?\s*[“‘\"'「『][^”’\"'」』]+[”’\"'」』][^.。!?]{{0,14}}?{_APPEARS}"
)
_QUOTED = re.compile(r"“([^”]+)”|‘([^’]+)’|\"([^\"]+)\"|'([^']+)'|「([^」]+)」|『([^』]+)』")
# A quoted text written on something in the picture: "'…'라고 적힌 간판".
_WRITTEN_AFTER = re.compile(r"^\s*(이?라고|이?라는)?.{0,6}?(적힌|적혀|쓰인|쓰여|새겨|새긴|메시지|문자|간판|팻말|글귀)")
_DROP = re.compile(r"[\s\W_]+", re.UNICODE)


def _norm(text: str) -> str:
    return _DROP.sub("", text or "").casefold()


def _policy_texts(entries: Any) -> set[str]:
    """The allowed words of a ``text_policy`` list: strings, or objects with ``text``."""
    texts: set[str] = set()
    for entry in entries or []:
        value = entry.get("text") if isinstance(entry, dict) else entry
        if isinstance(value, str) and _norm(value):
            texts.add(_norm(value))
    return texts


def _script_text(script: dict[str, Any] | None) -> str:
    return _norm(" ".join(str(beat.get("text") or "") for scene in _scene_index(script or {})
                          for beat in scene.get("beats") or []))


def _shot_texts(shot: dict[str, Any]) -> list[str]:
    texts = [str(shot.get(name) or "") for name in SHOT_TEXT_FIELDS]
    texts += [str(a.get("instruction") or "") for a in shot.get("acting") or [] if isinstance(a, dict)]
    return texts


def text_policy_break(shot: dict[str, Any], policy: dict[str, Any], script_text: str) -> bool:
    """True when a shot asks for text in the picture that ``policy`` does not allow.

    - Text over the picture (subtitles, captions, on-screen phrases, title cards, speech bubbles, sound-effect
      lettering): refused when ``overlays`` is empty. With overlays allowed, a quoted text next to the mention must be
      one of them; a mention without a quoted text is allowed.
    - Text written on something in the picture ("'…'라고 적힌 간판"): allowed when the words are in the approved
      script (the script's own on-screen text) or in ``scene_text``; otherwise refused.
    A sentence that says no text is shown ("자막 없이") is not a request for text."""
    overlays = _policy_texts(policy.get("overlays"))
    scene_text = _policy_texts(policy.get("scene_text"))
    for raw in _shot_texts(shot):
        text = _NO_TEXT.sub(" ", raw)
        quoted = [(m, next(g for g in m.groups() if g is not None)) for m in _QUOTED.finditer(text)]
        written = [words for m, words in quoted if _WRITTEN_AFTER.match(text[m.end():])]
        for words in written:
            if _norm(words) not in scene_text and _norm(words) not in script_text:
                return True
        on_screen = any(not re.search(_DEVICE + r"[^.。!?]{0,6}$", text[: m.start()]) for m in _SCREEN_QUOTE.finditer(text))
        if _OVERLAY.search(text) or on_screen:
            if not overlays:
                return True
            others = [words for _, words in quoted if words not in written]
            if any(_norm(words) not in overlays for words in others):
                return True
    return False


def text_policy_breaks(direction: dict[str, Any] | None, brief: dict[str, Any] | None,
                       script: dict[str, Any] | None) -> list[str]:
    """Shot ids that ask for text the brief's ``text_policy`` does not allow, in shot order. No policy, no check."""
    policy = (brief or {}).get("text_policy")
    if not isinstance(policy, dict):
        return []
    script_text = _script_text(script)
    return [
        str(shot.get("shot_id"))
        for shot in (direction or {}).get("shots") or []
        if isinstance(shot, dict) and text_policy_break(shot, policy, script_text)
    ]


def shot_rule_codes(direction: dict[str, Any] | None, brief: dict[str, Any] | None,
                    script: dict[str, Any] | None = None) -> list[str]:
    """``SHOT_MULTI_FRAMING:<shot_id>`` per shot that breaks one framing, ``SHOT_TEXT_POLICY:<shot_id>`` per shot that
    asks for text the brief does not allow, then ``SHOT_BUDGET`` when the shot count is outside ``target / 5`` within
    15 % (no code without a usable target)."""
    codes = [f"{MULTI_FRAMING}:{shot_id}" for shot_id in framing_breaks(direction)]
    codes += [f"{TEXT_POLICY}:{shot_id}" for shot_id in text_policy_breaks(direction, brief, script)]
    budget = shot_budget((brief or {}).get("target_duration_sec"))
    if budget is not None:
        low, high = budget
        count = len((direction or {}).get("shots") or [])
        if not low <= count <= high:
            codes.append(BUDGET)
    return codes


# --------------------------------------------------------------------------- cut-off text (F4, advice only)

# Sentence ends a model writes; every one of the 565 distinct shot texts on record (Option A, E2E, production) ends
# with one of these, the cut-off one does not.
_FINAL = ".!?。…)」』”’\"'~"
# A final word that cannot end a description: a genitive or object particle, a connective. Only read when the text
# has no final punctuation, so "살의." or "음향 효과." never count.
_DANGLING = re.compile(r"(의|를|에서|에게|으로|와|며|하고|면서|및|그리고|또는|거나|지만|는데|하여|해서)$"
                       r"|\b(and|or|of|the|a|an|to|with|for)$", re.IGNORECASE)
_PAIRS = (("“", "”"), ("(", ")"), ("「", "」"), ("『", "』"), ("[", "]"))


def looks_cut_off(text: Any) -> bool:
    """True when a model-written text looks cut off mid-sentence. Bounded on purpose (advice only, never at edit time):

    - it has no final punctuation and ends with whitespace, a comma or a dash, or with a dangling particle or
      connective (``_DANGLING``);
    - or a typographic quote or bracket is opened and never closed.
    A short text that ends like a sentence or a noun ("고정.", "고정된 카메라") is not cut off."""
    if not isinstance(text, str) or not text.strip():
        return False
    if any(text.count(o) > text.count(c) for o, c in _PAIRS):
        return True
    stripped = text.rstrip()
    if stripped[-1] in _FINAL:
        return False
    if stripped != text or stripped[-1] in ",、·-—:":
        return True
    return bool(_DANGLING.search(stripped))


def cut_off_advice(direction: dict[str, Any] | None) -> list[dict[str, Any]]:
    """``TEXT_CUT_OFF`` per shot with a cut-off text field (detail: the field names; ``acting`` for an instruction)."""
    advice = []
    for shot in (direction or {}).get("shots") or []:
        fields = [name for name in SHOT_TEXT_FIELDS if looks_cut_off(shot.get(name))]
        if any(looks_cut_off(a.get("instruction")) for a in shot.get("acting") or [] if isinstance(a, dict)):
            fields.append("acting")
        if fields:
            advice.append(_advice("TEXT_CUT_OFF", shot.get("shot_id"), fields))
    return advice
