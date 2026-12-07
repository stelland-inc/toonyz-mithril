"""D-04 (S3-316, M10; CD-72): check questions built from each character's approved Step 3 record, warn-only.

The Step 3 proposal §7.7 and M10 ("Builders that turn records into check questions"; "No question is built about an
unknown value"; "No kind of question can do more than warn while its calibration record is empty"); the master plan's
D-04 row ("Hair, outfit and marks questions built from records (warn-only) | Questions only for approved values").

**From the approved look only.** A character's look is C-06's (``rc4_approved_look.look_of``, through its reader
``app.services.rc4_approved_look.looks_for_shot``): the package's approved version for the character's state in the
shot's scene, shared traits then states as CD-71 layers them, every fact counted as the package counts it (the owner's
correction wins), English only (Question B, proposed). This module composes nothing: it asks about the words that look
already holds, in C-06's form (``body``'s hair words: colour, then style). A field the look does not state is not
asked about; a character with no usable approved look gets no question.

**What is asked** (``items``), for one character in the frame:
- hair (``record_hair``), when the look states a hair colour or style, held against what the model writes it saw
  (``hair``; the structured ``hair`` report);
- outfit (``record_outfit``), when the look states one and the caller says LOOK prints the costume there (``costume``:
  the scene does not change the outfit), with the structured ``garments`` report;
- marks (``record_marks``), when the look states some and the face is not hidden (C-06 says no marks for a hidden face:
  the record does not say where a mark is); "unsure" when that part is not in view is no finding (``unsure_ok``);
- a hidden face (``record_face_hidden``), when the look hides the face and the checklist does not already ask it.
No eyes, face, skin, build, age or accessories question: S3-316 is hair, outfit and the hidden face; D-04 hair, outfit
and marks. A face the look hides gets no face question at all (``hidden_ids``: the checklists leave its expression
question out too, as C-01 does for the source's constraint).

**Warn-only.** Every question is soft, so ``blocking_findings`` never returns it and the check never escalates it,
whatever ``rc3_visual_qa_redraw_kinds`` and the calibration say: a record question can only report. Its own kinds let
the D-03 calibration export stamp and score each one; a kind acts only once D-07 (S3-408) gates it on calibration.

Pure: no I/O, no clock, no settings. The reads are the check's (``rc3_visual_qa_check.record_looks``).
"""

from __future__ import annotations

from typing import Any

from app.core import rc3_visual_qa as vq
from app.core import rc4_approved_look as looks

SCHEMA = "rc4.record_questions.v1"

HAIR = "record_hair"
OUTFIT = "record_outfit"
MARKS = "record_marks"
FACE_HIDDEN = "record_face_hidden"
KINDS = (HAIR, OUTFIT, MARKS, FACE_HIDDEN)

RECORD_KEYS = ("schema", "refused", "language", "looks", "fallback", "asked")

_HIDDEN = "(seen from behind, in shadow, or out of frame)"


def hidden_ids(record_looks: dict[str, dict[str, Any]] | None) -> set[str]:
    """The IDs whose approved look hides the face: no face question of any kind is asked about them."""
    return {i for i, look in (record_looks or {}).items() if (look or {}).get("faceHidden")}


def follow(record_looks: dict[str, dict[str, Any]], *states: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """PV12-F1: the looks to ask about where the shot's walked ``states`` are (a keyframe: its start; a clip: its start
    and end), as C-06's LOOK line says them there: a carried thing someone else holds, or nobody does, is not asked for
    (``rc4_approved_look.follow_staging``; for a clip, only what is held throughout)."""
    return looks.follow_staging(record_looks, *states)


def _text(value: Any) -> str:
    return str(value or "").strip().rstrip(".")


def hair_of(look: dict[str, Any]) -> str:
    """The approved hair words, as C-06's line says them: colour, then style; "" when the look states neither."""
    parts = look.get("parts") or {}
    return _text(", ".join(parts[f] for f in ("hairColour", "hairStyle") if parts.get(f)))


def _item(kind: str, question: str, correction: str, about: str) -> dict[str, Any]:
    return {"kind": kind, "severity": vq.SOFT, "question": question, "expect": "yes", "correction": correction,
            "about": about}


def items(entity_id: str, who: str, look: dict[str, Any], *, clip: bool, costume: bool, face_asked: bool,
          structured: bool = False) -> list[dict[str, Any]]:
    """The record's questions about one character in the frame (``who`` is the name the checklist prints), unnumbered,
    in the order hair, outfit, marks, hidden face. ``costume``: LOOK prints the costume for this character here.
    ``face_asked``: the checklist already asks whether the face is hidden."""
    parts = look.get("parts") or {}
    hidden = bool(look.get("faceHidden"))
    out: list[dict[str, Any]] = []
    hair = hair_of(look)
    if hair:
        if clip:
            question = _item(HAIR, f"Does {who}'s hair look like this throughout the clip: {hair}?",
                             f"regenerate from a keyframe with {who}'s approved hair: {hair}", entity_id)
        else:
            question = _item(HAIR, f"Does {who}'s hair look like this: {hair}?",
                             f"redraw with {who}'s hair as approved: {hair}", entity_id)
        question["hair"] = hair  # held against what the model writes it saw (``judge``)
        if structured:
            question["report"] = "hair"
        out.append(question)
    outfit = _text(parts.get("outfit"))
    if outfit and costume:
        if clip:
            question = _item(OUTFIT, f"Does {who} wear this throughout the clip: {outfit}?",
                             f"regenerate from a keyframe with {who} in the approved outfit: {outfit}", entity_id)
        else:
            question = _item(OUTFIT, f"Is {who} wearing this: {outfit}?",
                             f"redraw with {who} in the approved outfit: {outfit}", entity_id)
        if structured:
            question.update({"report": "garments", "costume": outfit})
        out.append(question)
    marks = _text(parts.get("marks"))
    if marks and not hidden:
        if clip:
            question = _item(MARKS, f"Does {who} show these marks in the clip: {marks}? (unsure if that part of {who} "
                             "is never in view)", f"regenerate from a keyframe with {who}'s marks as approved: {marks}",
                             entity_id)
        else:
            question = _item(MARKS, f"Does {who} show these marks: {marks}? (unsure if that part of {who} is not in "
                             "view)", f"redraw with {who}'s marks as approved: {marks}", entity_id)
        question["unsure_ok"] = True
        out.append(question)
    if hidden and not face_asked:
        if clip:
            out.append(_item(FACE_HIDDEN, f"Does {who}'s face stay hidden throughout the clip {_HIDDEN}?",
                             f"regenerate with {who}'s face hidden throughout: from behind, in shadow, or out of frame",
                             entity_id))
        else:
            out.append(_item(FACE_HIDDEN, f"Is {who}'s face hidden {_HIDDEN}?",
                             f"redraw with {who}'s face hidden: from behind, in shadow, or out of frame", entity_id))
    return out


def record(found: dict[str, Any] | None, asked: list[dict[str, Any]] | None) -> dict[str, Any]:
    """What a check records of its record questions (``visualQa.recordQuestions``): every key of ``RECORD_KEYS``. From
    C-06's ``approvedLook`` record of the read (``found``): why nothing was read (``refused``), the looks used and why
    each other character had none; and the IDs of the questions built from the record (``asked``)."""
    found = found or {}
    return {"schema": SCHEMA, "refused": found.get("refused"), "language": looks.LOOK_LANGUAGE,
            "looks": list(found.get("looks") or []), "fallback": list(found.get("fallback") or []),
            "asked": [i["id"] for i in asked or () if i.get("kind") in KINDS]}
