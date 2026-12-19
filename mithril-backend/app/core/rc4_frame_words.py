"""What the storyboard page shows is what the picture is asked for (story check of 2026-12-19, cause 2;
``rc4_shot_agreement_enabled`` with the place plan).

The page showed the storyboard step's English retelling of each shot, while the picture's request carried the approved
Direction's own words: nothing a person read there was sent, and the two told different shots. And an edit of the shown text
was added to the request beside the Direction's words it had just changed, so the request said both.

``as_approved`` puts the approved words on the frames themselves (the retelling is kept aside, ``retold``). ``with_edits``
puts a person's edit of them back onto the loaded Direction's shot (never stored), so the camera, the doors, who is in the
picture, the request, its check and the clip all read the words on the page, once. Pure.
"""

from __future__ import annotations

from typing import Any

from app.core import rc3_step4_words

MARK = "frameWords"  # on a storyboard whose frames carry the approved words
DIRECTION = "direction"
FIELDS = ("start_state", "visual_instruction")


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
            changed = changed or new != shot
            shot = new
        shots.append(shot)
    return {**direction_doc, "direction": {**direction, "shots": shots}} if changed else direction_doc
