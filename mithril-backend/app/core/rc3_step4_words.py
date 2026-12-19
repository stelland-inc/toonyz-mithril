"""The approved Direction's own words for a shot's first picture (owner, 2026-12-19: "the Step 5 prompt comes from the Step 4
direction, and every character, background and prop from Step 3").

The keyframe was asked for in the storyboard model's retelling of the Direction, and the retelling changed it: the hug two
children are in became "do not depict any hug yet", a woman in the foreground of a two-shot was left out, a phone nobody
mentions stayed in a hand for six shots. So the picture is now asked for in the words a person approved, as they stand, and
what they name is found in the approved place plan: the camera is chosen so that it shows, and what this camera cannot see
is said to be left out.

Read from a shot of the Direction: ``entry_state`` (what the first picture shows), ``composition`` and ``focus``. Only
places with a Step 3 plan. Pure: no I/O, no settings, no model call.
"""

from __future__ import annotations

import re
from typing import Any

FIRST = ("entry_state", "composition")  # the fields that say what the picture shows
ITEM = "ITEM:"
_OTHER_NAMES = {"번호판": ("호수판",), "그루터기": ("나무 밑동",)}  # one thing, two everyday words
_TOUCH = re.compile(r"끌어안|껴안|안고 있|안겨|안긴|품에|업고|업혀|\b(?:hug(?:s|ging|ged)?|embrac\w+|in (?:his|her|their) arms)\b", re.I)
_EYES_SHUT = re.compile(r"눈을\s*(?:꼭\s*|지그시\s*)?감|\beyes?\s+(?:are\s+)?(?:closed|shut)\b|\bclosed eyes\b", re.I)
_HAND = re.compile(r"손|\b(?:hands?|fingers?|fists?)\b", re.I)
_OPENS = re.compile(r"문(?:을|짝을|이|짝이)?\s*(?:[가-힣]+\s+){0,3}?(?:밀어|당겨|벌컥|활짝|살짝)?\s*열(?:며|고|면서|어|린|려|리[는며고])|열린\s*(?:현관)?문|"
                    r"\b(?:open(?:s|ing)|pushes|pulls)\b[^.]{0,30}\bdoor\b|\bdoor\b[^.]{0,20}\b(?:is |stands |swings )?open\b", re.I)
_SHUT = re.compile(r"닫(?:힌|혀\s*있)|\b(?:closed|shut)\b", re.I)


def shot_of(direction_doc: dict[str, Any] | None, shot_id: Any) -> dict[str, Any]:
    shots = ((direction_doc or {}).get("direction") or {}).get("shots") or []
    return next((s for s in shots if isinstance(s, dict) and s.get("shot_id") == shot_id), {})


def _text(shot: dict[str, Any], fields: tuple[str, ...] = FIRST) -> str:
    return "\n".join(str(shot.get(f) or "") for f in fields)


def has_words(shot: dict[str, Any] | None) -> bool:
    return bool(str((shot or {}).get("entry_state") or "").strip())


def as_directed(direction_doc: dict[str, Any] | None, frame: dict[str, Any]) -> dict[str, Any]:
    """The storyboard frame with everybody and everything the Direction puts in the shot: the storyboard model dropped one
    of two people, and her picture and her place went with her. Who staging does not show is still left out later."""
    directed = [a for a in shot_of(direction_doc, frame.get("shot_id")).get("asset_ids") or [] if isinstance(a, str)]
    own = list(frame.get("asset_ids") or [])
    return {**frame, "asset_ids": [*own, *(a for a in directed if a not in own)]} if set(directed) - set(own) else frame


# --- what Step 3 made, as the words name it ------------------------------------------------------------------------


def _pattern(name: str) -> str:
    body = r"\s*".join(re.escape(w) for w in name.split())
    return body if re.search(r"[가-힣]", name) else rf"(?<![A-Za-z]){body}s?(?![A-Za-z])"


def _names(record: dict[str, Any]) -> list[tuple[str, str]]:
    """``[(pattern, id)]``, the longest name first: each thing's Korean and English name, and its last word alone where only
    one thing has it ("침대" for "싱글 침대"; "창문" names neither of two windows)."""
    things = [*((o.get("objectId"), o) for o in record.get("objects") or []),
              *((o.get("openingId"), o) for o in record.get("openings") or [])]
    whole: list[tuple[str, str]] = []
    last: dict[str, set[str]] = {}
    for key, thing in things:
        for name in (str(thing.get("labelKo") or "").strip(), str(thing.get("label") or "").strip()):
            if not key or not name:
                continue
            whole.append((name, str(key)))
            tail = name.split()[-1]
            for word in (tail, *_OTHER_NAMES.get(tail, ())):
                last.setdefault(word.lower(), set()).add(str(key))
    short = [(w, next(iter(ids))) for w, ids in last.items() if len(ids) == 1 and len(w) > 1]
    return [(_pattern(n), key) for n, key in sorted([*whole, *short], key=lambda x: -len(x[0]))]


_SCREEN = re.compile(r"(?:화면|프레임)(?:의)?\s*(왼쪽|오른쪽)|\b(?:on|at) the (left|right)(?: side)? of the (?:frame|screen|picture)\b", re.I)


def named(shot: dict[str, Any] | None, record: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """``{id: {"side": the side of the picture it is on, or None, "first": bool}}`` of every thing of the place plan the
    shot's words name. ``first``: named by ``entry_state``, not only by a composition that tells the whole shot."""
    out: dict[str, dict[str, Any]] = {}
    names = _names(record)
    parts = [(p, field == "entry_state") for field in FIRST
             for p in re.split(r"(?<=[.!?。,;])\s+|\n+", str((shot or {}).get(field) or ""))]
    for part, first in parts:
        rest = part
        for pattern, key in names:
            m = re.search(pattern, rest, re.I)
            if not m:
                continue
            rest = rest[:m.start()] + " " * (m.end() - m.start()) + rest[m.end():]
            sides = [x for x in _SCREEN.finditer(part) if x.start() < m.start()] or (
                list(_SCREEN.finditer(part)) if not re.search(r"[가-힣]", part) else [])
            side = None
            if sides and not re.match(r"[^\s]*\s*(?:틈\s*)?너머", part[m.end():]):  # "beyond the door": not where the door is
                word = (sides[-1].group(1) or sides[-1].group(2) or "").lower()
                side = {"왼쪽": "left", "오른쪽": "right"}.get(word, word)
            known = out.setdefault(key, {"side": None, "first": first})
            known["side"] = known["side"] or side
    return out


def doors(shot: dict[str, Any] | None, record: dict[str, Any], staged: dict[str, Any]) -> dict[str, Any]:
    """The doors as the first picture shows them: staging had the place's one door closed while the Direction's first words
    are "pushes the door open, and beyond the gap ...". Only a door staging calls closed, only the one door there is."""
    closed = [k for k, v in staged.items() if str(v or "") == "closed"]
    only = [o for o in record.get("openings") or [] if o.get("kind") == "door"]
    entry = str((shot or {}).get("entry_state") or "")
    if len(staged) == 1 and closed and len(only) == 1 and _OPENS.search(entry) and not _SHUT.search(entry):
        return {closed[0]: "open"}
    return staged


# --- people and what they hold --------------------------------------------------------------------------------------


def touching(shot: dict[str, Any] | None) -> bool:
    """Whether two people are in each other's arms in the first picture: no line may stand them a metre apart then."""
    return bool(_TOUCH.search(str((shot or {}).get("entry_state") or "")))


def eyes_shut(shot: dict[str, Any] | None) -> bool:
    return bool(_EYES_SHUT.search(str((shot or {}).get("entry_state") or "")))


def hands_shown(shot: dict[str, Any] | None) -> bool:
    return bool(_HAND.search(str((shot or {}).get("composition") or "")))


def _mentions(shot: dict[str, Any], name: str) -> bool:
    said = _text(shot, (*FIRST, "focus", "exit_state")) + "\n" + "\n".join(
        str(a.get("instruction") or "") for a in shot.get("acting") or [] if isinstance(a, dict))
    tail = (name.split() or [""])[-1].strip(".,")
    return len(tail) > 1 and bool(re.search(_pattern(tail), said, re.I))


def unnamed_items(direction_doc: dict[str, Any] | None, shot_id: str, spec: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The Step 3 objects staging leaves in a hand in a shot whose Direction neither lists nor names them: the alarm phone
    stayed in her hand for six shots while the Direction has her take it out of her bag in the seventh."""
    shot = shot_of(direction_doc, shot_id)
    if not has_words(shot):
        return []
    listed = {str(a) for a in shot.get("asset_ids") or []}
    items = {str(a.get("asset_id")): str(a.get("description") or "") for a in (direction_doc or {}).get("assets") or []
             if isinstance(a, dict) and str(a.get("asset_id") or "").startswith(ITEM)}
    out = []
    for prop in (spec or {}).get("props") or []:
        asset_id = f"{ITEM}{prop.get('entityId')}"
        if asset_id in items and asset_id not in listed and not any(
                _mentions(shot, name) for name in (items[asset_id], str(prop.get("description") or ""))):
            out.append(prop)
    return out


def directed_spec(direction_doc: dict[str, Any] | None, shot_id: str, spec: dict[str, Any] | None) -> dict[str, Any] | None:
    gone = unnamed_items(direction_doc, shot_id, spec)
    return {**spec, "props": [p for p in spec.get("props") or [] if p not in gone]} if spec and gone else spec


# --- the request ----------------------------------------------------------------------------------------------------


def lines(shot: dict[str, Any], left_out: list[str]) -> list[str]:
    """The Direction's words for the request. ``left_out``: what they name that this camera does not see."""
    def quoted(field: str) -> str:
        return " ".join(str(shot.get(field) or "").split())

    out = [f"“{quoted('entry_state')}”"]
    framed = " ".join(x for x in (quoted("composition"), quoted("focus")) if x)
    if framed:
        out.append("How it is framed and what is in focus. Whatever moves or changes in these words comes later in the shot "
                   f"and is not in this picture yet: “{framed}”")
    if left_out:
        out.append(f"Named there, but out of this camera's view, so leave it out: {', '.join(left_out)}.")
    return out
