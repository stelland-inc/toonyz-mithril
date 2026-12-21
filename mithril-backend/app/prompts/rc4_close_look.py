"""The close look at a drawn picture (Step 6 story audit, 2026-12-19; ``rc4_close_look_enabled``).

``FIND`` (one small call): where the hands are, and where two solid things meet. ``LOOK`` (one Gemini 4 Neon call): those
spots cut out and enlarged, each described before it is judged. The frame's own check sees the whole picture only, and
passed a hand of stumps and a shoe that had swallowed the corner of a door. Pure: no I/O.
"""

from __future__ import annotations

import copy
from typing import Any

from app.core.model_routing import NEON
from app.prompts.base import PromptTemplate

PROBLEMS = ("none", "hand", "side", "meet", "told")
# A left hand is the mirror image of a right one, whoever it belongs to and wherever they stand.
SIDE = ("with the back of a LEFT hand to the viewer, its thumb is on the right when the fingers point up, at the bottom when they point "
        "to the right, on the left when they point down, and at the top when they point to the left; a RIGHT hand is the mirror image "
        "(fingers to the right: thumb at the top); with the palm to the viewer it is the other way round")
MOST_SPOTS = 6

FIND_RULES = """You find the spots of a drawn picture that somebody must look at from close by. You judge nothing.

INPUT
- The picture is attached after the message.
- `also`: spots that must be among them when the picture shows them.

FIND (each as a box [ymin, xmin, ymax, xmax], whole numbers from 0 to 1000 across the picture)
- `hand`: every hand that shows, whole or in part, with its wrist and the part of the thing it touches or holds.
- `meet`: every spot where a person's foot, shoe, arm or body, or a thing, meets or stops another solid thing (a shoe in a door, a bag caught on a chair), with enough around it to see both. Not clothes on a body, not feet simply standing on a floor, not things simply lying on furniture.

ANSWER
- `spots[]`: at most 6, the largest first: `kind`, `what` (the spot in a few plain words, with where it is) and `box`. [] when there is none."""

LOOK_RULES = f"""You are the last person to look at a drawn picture before it is used in an animated film. You are given the whole picture and then enlarged parts of it. You look for drawing mistakes that a viewer would point at.

INPUT
- The first attachment is the whole picture, to see what is what. The attachments after it are `parts[]`, in order: part 1 is the second attachment. Judge the enlarged parts.
- `parts[].what`: what somebody else took the spot for. It may be wrong.
- `must`: what the approved story says about things in the picture. Judge it in the part that shows it.

FOR EVERY PART, in this order
1. `seen`: describe what is drawn, as if to somebody who has to draw it again. For a hand: which side of it faces you, how many fingers show, and for each finger where it goes, whether it bends where a finger bends, and how it ends (a tip, a nail, hidden behind the thing, or just a round stump); then whose arm it grows from, that person's left or right (the left arm of somebody who faces you is on the right of the picture), and where its thumb and its little finger are. For things that meet: follow the outline of each thing all the way through the spot and say where it runs straight, where it bends, and where it stops or is missing.
2. `problem`:
   - `hand`: the hand is not a hand a person has. Fingers too short, fused, doubled, missing or with no end where an end should show; a finger bent in a loop or against its joints; folded knuckles stuck to a thing where fingers should go round it and lie flat on it.
   - `side`: the hand is drawn as the other hand than the arm it grows from, or than `must` says. Only where its thumb shows: a hand whose thumb is hidden behind what it holds is no mistake here. How to tell: {SIDE}. Say in `what` where the thumb and the little finger have to be.
   - `meet`: two things run into each other. The outline of one is cut away, bent round or swallowed where the other is, so that they could not stand there as solid things.
   - `told`: a sentence of `must` is not so in this part.
   - `none`: it is drawn as it would be. A hand simply closed, fingers hidden behind the thing held, a hand in a bag or a key in a lock are no mistake. Style and simple drawing are no mistake.
3. `what`: when there is a problem, the thing it is about and what is wrong with it, in one short plain sentence; "" for `none`.

Do not be polite and do not guess a reason why it could be right: say what the lines show."""

_TEXT = {"type": "string"}


def _object(properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "additionalProperties": False, "required": list(properties), "properties": properties}


FIND_SCHEMA = _object({"spots": {"type": "array", "maxItems": MOST_SPOTS, "items": _object({
    "kind": {"type": "string", "enum": ["hand", "meet"]}, "what": _TEXT,
    "box": {"type": "array", "minItems": 4, "maxItems": 4, "items": {"type": "integer", "minimum": 0, "maximum": 1000}}})}})
LOOK_SCHEMA = _object({"parts": {"type": "array", "items": _object({
    "part": {"type": "integer", "minimum": 1}, "seen": _TEXT, "problem": {"type": "string", "enum": list(PROBLEMS)}, "what": _TEXT})}})


def schema(of: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(of)


def _find() -> str:
    return FIND_RULES


def _look() -> str:
    return LOOK_RULES


ACTIVE_RC4_CLOSE_LOOK_FIND_PROMPT = PromptTemplate(
    id="rc4_close_look_find", version="v1", model="gemini-3.5-flash-lite", _render=_find, _hash_extra=(FIND_RULES,))
ACTIVE_RC4_CLOSE_LOOK_PROMPT = PromptTemplate(
    id="rc4_close_look", version="v1", model=NEON, _render=_look, _hash_extra=(LOOK_RULES,))
