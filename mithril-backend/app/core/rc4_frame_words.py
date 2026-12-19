"""What the storyboard page shows is what the picture is asked for (story check of 2026-12-19, cause 2;
``rc4_shot_agreement_enabled`` with the place plan).

The page showed the storyboard step's English retelling of each shot, while the picture's request carried the approved
Direction's own words: nothing a person read there was sent, and the two told different shots. And an edit of the shown text
was added to the request beside the Direction's words it had just changed, so the request said both.

``as_approved`` puts the approved words on the frames themselves (the retelling is kept aside, ``retold``). ``with_edits``
puts a person's edit of them back onto the loaded Direction's shot (never stored), so the camera, the doors, who is in the
picture, the request, its check and the clip all read the words on the page, once.

What happens after the first picture (each person's acting, how the shot ends, the camera's move) is edited on the same card
(owner, 2026-12-20: a picture put right still had a clip that told the old movement). It is kept beside the digested frames, in
``MOVEMENT``, with the Direction's words it replaces, so it is never put over other words than those a person saw. Pure.
"""

from __future__ import annotations

import copy
from typing import Any

from app.core import rc3_step4_words, rc3_storyboard

MARK = "frameWords"  # on a storyboard whose frames carry the approved words
DIRECTION = "direction"
FIELDS = ("start_state", "visual_instruction")
MOVEMENT = "frameMovement"  # on the storyboard: {shot_id: {field: {"of": the Direction's words, "now": a person's}}}
ACTING = "acting"  # one text per acting entry of the shot, in the Direction's order
MOVES = (ACTING, "exit_state", "camera_movement")


def _one_line(text: Any) -> str:
    return " ".join(str(text or "").split())


def of_shot(shot: dict[str, Any] | None) -> dict[str, str] | None:
    """The approved words of a shot in the two fields of a frame: how it opens, and how it is framed. None without both."""
    if not rc3_step4_words.has_words(shot):
        return None
    framed = "\n\n".join(x for x in (_one_line(shot.get("composition")), _one_line(shot.get("focus"))) if x)
    opens = _one_line(shot.get("entry_state"))
    return {"start_state": opens, "visual_instruction": framed} if opens and framed else None


def as_approved(storyboard: dict[str, Any], direction_doc: dict[str, Any] | None) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(the storyboard with the approved words on every frame, {shot_id: the retelling they replace})``."""
    frames, retold = [], {}
    for frame in storyboard.get("frames") or []:
        words = of_shot(rc3_step4_words.shot_of(direction_doc, str(frame.get("shot_id"))))
        if words:
            retold[str(frame.get("shot_id"))] = {f: frame.get(f) for f in FIELDS}
            frame = {**frame, **words}
        frames.append(frame)
    return {**storyboard, "frames": frames}, retold


def shown(storyboard_doc: dict[str, Any] | None) -> bool:
    """Whether this storyboard's frames carry the approved words (a storyboard made before carries a retelling)."""
    return (storyboard_doc or {}).get(MARK) == DIRECTION


def with_edits(direction_doc: dict[str, Any] | None, storyboard_doc: dict[str, Any] | None) -> dict[str, Any] | None:
    """The loaded Direction with the words a person changed on the storyboard page in place of those they changed. The
    document itself when nothing was changed."""
    if not isinstance(direction_doc, dict) or not shown(storyboard_doc):
        return direction_doc
    frames = {str(f.get("shot_id")): f for f in ((storyboard_doc or {}).get("storyboard") or {}).get("frames") or []}
    direction = direction_doc.get("direction") or {}
    shots, changed = [], False
    for shot in direction.get("shots") or []:
        frame, words = frames.get(str(shot.get("shot_id"))), of_shot(shot)
        if frame and words:
            new = dict(shot)
            if _one_line(frame.get("start_state")) not in ("", words["start_state"]):
                new["entry_state"] = _one_line(frame["start_state"])
            if _one_line(frame.get("visual_instruction")) not in ("", _one_line(words["visual_instruction"])):
                new["composition"], new["focus"] = _one_line(frame["visual_instruction"]), ""
            new = _moved(new, ((storyboard_doc or {}).get(MOVEMENT) or {}).get(str(shot.get("shot_id"))))
            changed = changed or new != shot
            shot = new
        shots.append(shot)
    return {**direction_doc, "direction": {**direction, "shots": shots}} if changed else direction_doc


# --- what happens during the shot ------------------------------------------------------------------------------------------


def movement_of(shot: dict[str, Any] | None) -> dict[str, Any]:
    """The Direction's own words for what happens during the shot, by field; a field it leaves empty is not there."""
    shot = shot or {}
    acts = [_one_line(a.get("instruction")) for a in shot.get(ACTING) or [] if isinstance(a, dict)]
    said = {ACTING: acts if acts and all(acts) and len(acts) == len(shot.get(ACTING) or []) else None,
            **{f: _one_line(shot.get(f)) for f in MOVES if f != ACTING}}
    return {k: v for k, v in said.items() if v}


def _moved(shot: dict[str, Any], edits: Any) -> dict[str, Any]:
    """The shot with a person's movement in place of the very words it was written over; after a new Direction, untouched."""
    if not isinstance(edits, dict):
        return shot
    own, new = movement_of(shot), dict(shot)
    for field in MOVES:
        edit = edits.get(field)
        if not isinstance(edit, dict) or field not in own or edit.get("of") != own[field]:
            continue
        if field == ACTING:
            new[ACTING] = [{**a, "instruction": t} for a, t in zip(shot[ACTING], edit["now"], strict=True)]
        else:
            new[field] = edit["now"]
    return new


def edit_movement(storyboard_doc: dict[str, Any], direction_doc: dict[str, Any] | None, shot_id: str,
                  fields: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """``(the storyboard's movement edits, one record per changed field)``. Words put back as the Direction has them are no
    edit any more. Raises ``Rc3StoryboardEditError``: ``unknown_field`` (also where the page does not show the Direction's own
    words, or the Direction has none), ``shot_not_found``, ``empty_text``."""
    refused = rc3_storyboard.Rc3StoryboardEditError
    rc3_storyboard._find_frame(storyboard_doc.get("storyboard") or {}, shot_id)
    own = movement_of(rc3_step4_words.shot_of(direction_doc, shot_id)) if shown(storyboard_doc) else {}
    unknown = sorted(set(fields) - set(own))
    if unknown:
        raise refused("unknown_field", ", ".join(unknown))
    every = copy.deepcopy(storyboard_doc.get(MOVEMENT) or {})
    mine, records = dict(every.get(shot_id) or {}), []
    for field in MOVES:
        if field not in fields:
            continue
        texts = fields[field] if field == ACTING else [fields[field]]
        if (not isinstance(texts, list) or not all(isinstance(t, str) and t.strip() for t in texts)
                or (field == ACTING and len(texts) != len(own[ACTING]))):
            raise refused("empty_text", field)
        now = [_one_line(t) for t in texts] if field == ACTING else _one_line(texts[0])
        stored = mine.get(field) or {}
        was = stored["now"] if stored.get("of") == own[field] else own[field]
        if now == was:
            continue
        records.append({"kind": "edit", "shotId": shot_id, "field": field, "before": _told(was), "after": _told(now)})
        mine.pop(field, None)
        if now != own[field]:
            mine[field] = {"of": own[field], "now": now}
    every.pop(shot_id, None)
    return {**every, **({shot_id: mine} if mine else {})}, records


def _told(value: Any) -> str:
    return "\n".join(value) if isinstance(value, list) else str(value)
