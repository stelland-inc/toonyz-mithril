"""Which side of a door the camera stands on, as the approved Direction says it (owner, 2026-12-19: the storyboard is made
from Step 3 and Step 4, and the request must be what was approved there).

The Direction writes it in plain words ("복도 쪽 눈높이에 카메라를 고정하여", "현관 안쪽에서 문밖을 비스듬히 바라보는 근접 투샷",
"좁은 문틈 너머 복도에 서 있는 ..."), and nobody read them: staging holds a side only when someone stands in the foreground, so
the solver took whichever side scored better. Three of seven doorway shots of one episode were planned from the other side.

Read only where it decides something: a door that is open or ajar at the first frame, with people on both sides. A sentence
counts only when it is the camera's ("...에서 ... 바라본 화면", or the camera's own field), never a person's ("현관문 안쪽에서
... 바라보는 나린"). Two sentences that disagree say nothing. The owner's own choice (``viewpoints``) always wins.

Pure: no I/O, no settings, no model call.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_handoff_carry as carry

IN, OUT = "in", "out"
TWO_SHOTS = "directionTwoShots"  # on the loaded Direction, never stored: the shots its words call a two-shot
_TWO = re.compile(r"투\s*샷|\btwo[- ]?shot\b", re.I)
STANDS = "directionStands"  # on the loaded Direction, never stored: {shot_id: {"stand": zone ID, "side", "said"}}

_KO_OUT = r"(?:(?:원룸|건물|아파트|집|방|현관문?|문)\s*)?(?:바깥\s*)?(?:복도|바깥|(?<!창)(?<!창문 )밖)"
_KO_IN = r"(?:(?:원룸|집|방|현관문?|문|실내)\s*(?:안쪽|안|내부)|실내)"
_EN_OUT = r"(?:corridor|hallway|landing|outside)"
_EN_IN = r"(?:inside|interior|room|apartment|flat|house|studio|entrance|entryway)"
_SIDE = rf"(?:(?P<out>{_KO_OUT})|(?P<in>{_KO_IN}))"
_EN_SIDE = rf"(?:(?P<out>{_EN_OUT})|(?P<in>{_EN_IN}))"
_MOVES = r"(?!\s*(?:걸어|나오|나와|들어|뛰|달려|다가오|서\s*있|선\s|있는|온\s))"
# The camera's own field: "복도 쪽에서 …", "복도 쪽 눈높이에 카메라를 …"
_OWN = [re.compile(rf"{_SIDE}\s*쪽?\s*(?:[가-힣]+\s+)?(?:눈높이|높이|각도|앵글|시점|시선|자리|지점|구석|위치)?(?:에서{_MOVES}|에\s*카메라)"),
        # over somebody's shoulder, and they are said to be outside (or inside): "문밖 백은호의 오른쪽 어깨 너머로"
        re.compile(rf"{_SIDE}\s*(?:에\s*선\s*)?[^\s,.。]+의\s+(?:왼쪽\s*|오른쪽\s*)?어깨\s*너머"),
        re.compile(rf"\b(?:from|in|on)\s+(?:the\s+)?(?:[\w']+\s+){{0,3}}?{_EN_SIDE}\b", re.I),
        re.compile(r"\bover\b[^.!?;]{0,24}?\bshoulder\b(?:\s+of)?[^.!?;]{0,30}?[\s,]+(?:who\s+(?:is|stands|waits)\s+)?(?:standing\s+|waiting\s+)?"
                   r"(?:(?P<out>outside|(?:out )?in the (?:corridor|hallway|landing))|(?P<in>inside))\b", re.I),
        re.compile(r"\bcamera\b[^.!?;]{0,40}?\b(?:(?P<out>outside)|(?P<in>inside))\s+the\b", re.I)]
# A sentence about the picture: "복도 쪽에서 … 나린을 바라본 화면"
_VIEW = [re.compile(rf"{_SIDE}\s*쪽?\s*(?:(?:낮은\s*)?(?:바닥|눈)\s*높이|바닥)\s*에서\s*(?:바라본|올려다본|내다본|들여다본|바라보는|올려다보는)"),
         re.compile(rf"{_SIDE}\s*쪽?\s*에서[^.。!?]{{0,60}}?(?:바라본|바라보는|내다본|내다보는|들여다본|들여다보는|올려다본|올려다보는|"
                    r"내려다본|내려다보는|비춘|비추는|잡은|담은)\s*(?:[가-힣]+\s*){0,3}?(?:화면|구도|샷|투샷|쇼트|앵글|클로즈업)"),
         re.compile(rf"\b(?:camera|seen|viewed|filmed|framed)\b[^.!?]{{0,50}}?\b(?:from|in)\s+(?:the\s+)?(?:[\w']+\s+){{0,3}}?{_EN_SIDE}\b",
                    re.I)]
# What is seen through the gap is on the other side of it: "좁은 문틈 너머 복도에 서 있는 백은호", "문 틈 너머로 안쪽의 나린"
_THROUGH = [re.compile(rf"(?:문\s*틈|문짝|문)\s*(?:사이\s*)?너머(?:로|의|에)?\s*(?:(?P<out>{_KO_OUT})|(?P<in>{_KO_IN}|안쪽))"),
            re.compile(rf"\bthrough the (?:[\w']+\s+){{0,3}}?(?:gap|doorway|door)\b[^.!?]{{0,12}}?\b(?:into|at|to) the (?:[\w']+\s+){{0,3}}?{_EN_SIDE}\b",
                       re.I),
            # "beyond the half-open door, Jun stands in the corridor"; "through the gap, Mina inside"
            re.compile(r"\b(?:beyond|through) the (?:[\w'-]+\s+){0,4}?(?:gap|doorway|door)\b[^.!?;]{0,90}?\b(?:(?:in|on|from) the (?:[\w']+\s+){0,2}?"
                       r"(?:(?P<out>corridor|hallway|landing)|(?P<in>room|apartment|flat|studio|entrance|entryway))|(?:(?P<out2>outside)|(?P<in2>inside)))\b", re.I)]

# What comes into the picture from one side of the door is filmed from the other: "오른쪽 복도에서 쑥 들어와 문틈을 막아서는 검은 구두"
_COMES_IN = [re.compile(rf"(?:(?P<out>{_KO_OUT})|(?P<in>{_KO_IN}))\s*쪽?에서\s*(?:쑥|불쑥|재빨리|갑자기)\s*(?:들어와|들어오|밀고\s*들어|튀어나)"),
             re.compile(rf"\b(?:comes?|slides?|pushes|thrusts?|shoots?) in(?:to the (?:gap|frame|picture))? from (?:the\s+)?(?:[\w']+\s+){{0,2}}?{_EN_SIDE}\b",
                        re.I)]


def said_side(shot: dict[str, Any]) -> dict[str, str] | None:
    """``{"side": in | out, "said": the words}`` from one Direction shot, or None when it says nothing or two things."""
    found = _said(shot)
    return {"side": found[0][0], "said": found[0][1]} if len({side for side, _ in found}) == 1 else None


def said_both(shot: dict[str, Any]) -> bool:
    """Whether the shot's words put its camera on both sides of a door."""
    return len({side for side, _ in _said(shot)}) > 1


def _said(shot: dict[str, Any]) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []

    def read(text: Any, patterns: list[re.Pattern[str]], other: bool = False) -> None:
        for sentence in re.split(r"(?<=[.!?。])\s+|\n+", str(text or "")):
            for pattern in patterns:
                m = pattern.search(sentence)
                if m:
                    side = OUT if any(v for k, v in m.groupdict().items() if k.startswith("out")) else IN
                    found.append(((IN if side == OUT else OUT) if other else side, sentence.strip()))
                    break

    read(shot.get("camera_movement"), _OWN)
    for field in ("entry_state", "composition"):
        read(shot.get(field), _VIEW)
        read(shot.get(field), _THROUGH, other=True)
        read(shot.get(field), _COMES_IN, other=True)
    return found


def _outside(text: Any) -> bool:
    return carry.places_outside(text) or carry.hints_outside(text)


def stand_zone(side: str, inputs: dict[str, Any]) -> str | None:
    """The staging zone on that side of the one door that decides it (``rc3_world_model.shot_inputs``), or None."""
    present = {str(p.get("zone")) for p in inputs.get("people") or []}
    zones = set()
    for opening_id, door in (inputs.get("doorZones") or {}).items():
        between, labels = door.get("between") or [], door.get("labels") or []
        if len(between) != 2 or (inputs.get("doors") or {}).get(opening_id) not in ("open", "ajar") \
                or not set(between) <= present:
            continue
        out = [_outside(label) for label in labels]
        if out[0] != out[1]:
            zones.add(between[out.index(side == OUT)])
    return zones.pop() if len(zones) == 1 else None


def with_stands(direction_doc: dict[str, Any] | None) -> dict[str, Any] | None:
    """The loaded Direction with ``directionStands``: every reader of the scene (STAGING, FRAMING, the solver, the clip)
    then sees the one side the Direction wrote; and ``directionTwoShots``, so a close two-shot keeps both its people. The
    document itself when no shot says either."""
    from app.core import (
        rc3_world_model as wm,  # noqa: PLC0415 - it reads the scene graph, which reads this module
    )

    if not isinstance(direction_doc, dict) or STANDS in direction_doc or TWO_SHOTS in direction_doc:
        return direction_doc
    chosen = direction_doc.get("viewpoints") or {}
    stands: dict[str, dict[str, str]] = {}
    for shot in (direction_doc.get("direction") or {}).get("shots") or []:
        shot_id = shot.get("shot_id") if isinstance(shot, dict) else None
        picture = (direction_doc.get("approvedPictures") or {}).get(shot_id)  # ``rc4_approved_picture``: Direction gives the room itself
        if picture and picture["cameraTold"]:
            if picture["camera"] and shot_id not in chosen:
                stands[str(shot_id)] = {"stand": picture["camera"]}
            continue
        said = said_side(shot) if shot_id and shot_id not in chosen else None
        inputs = wm.shot_inputs(direction_doc, shot_id) if said else None
        zone = stand_zone(said["side"], inputs) if said and inputs else None
        if said and zone:
            stands[str(shot_id)] = {"stand": zone, **said}
    both = [str(s["shot_id"]) for s in (direction_doc.get("direction") or {}).get("shots") or []
            if isinstance(s, dict) and s.get("shot_id") and _TWO.search(f"{s.get('composition')} {s.get('entry_state')}")]
    if not stands and not both:
        return direction_doc
    return {**direction_doc, **({STANDS: stands} if stands else {}), **({TWO_SHOTS: both} if both else {})}
