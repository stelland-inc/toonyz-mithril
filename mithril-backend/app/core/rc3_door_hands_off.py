"""Hands off the door (2026-12-14; audit ``docs/audit/hand-on-door-2026-12-14/``), behind ``rc3_door_hands_off_enabled``
(off, in no profile; it acts only with S2-A's switch and S2-A's own: ``enabled``).

S03_SH08 of the SC002-SC003 test project kept drawing Eunho's hand on the door's lever or edge (12-09, 12-10 and the
12-10 redraw), although the scene has him stopping the door with his foot in the gap. Why the requests left room for a
hand: staging's ``block`` event names no instrument (``rc3_state_v2._block`` keeps only ``blockedBy``), so STAGING said
"blocked by Eunho" and nothing more, the keyframe check asked only whether he blocks it, and the 05 prose above STAGING
("held ajar", "keeping the door from closing") reads as holding. The instrument is in the stored graph all the same: the
blocker's own performance in the shot of the block ("wedge his shoe into the door gap to halt the door").

With the switch on, a door that someone blocks with a foot or their body, by that evidence, is worded so:
- STAGING's door line (keyframe and clip, at the start of the shot): ", blocked by {name}: foot in the gap, hands off the
  door ({name}'s hands touch neither the door, its edge nor its handle)" (``clause``), and the "STAGING wins" line also
  covers how a door is blocked (``wins_line``);
- the 05 and 06 facts: the door's ``blocked_with`` (``foot`` or ``body``), with a KO rule that says the same as the EN
  line (``app/prompts/rc3_shot_facts.py``, ``RC3_FACTS_HANDS_OFF_RULES``);
- the keyframe check: one more soft question, "Are {name}'s hands off {door}, with only a foot in the gap?"
  (``hands_off_item``).

The evidence (``instrument``): the latest ``block`` of that door by that person before the shot (the one the state at
the start of the shot comes from), its ``detail`` and the blocker's own performance intent and cues in that block's
shot. A hand word anywhere in it (a hand, the handle, a grip) means a hand is part of the block: nothing is added. No
evidence: nothing is added (a hand is not ruled out). Never an assumption written as a fact: the line follows what
staging itself wrote.

Activation rides on S2-A's context (``rc3_step5_request_fixes.applied(on, hands_off=...)``), so the same jobs that word
blocking without hands (keyframe, clip, 05, 06, the fact gate's reads) carry it, and nothing else. Off: not one character
of any request changes. Pure: no I/O.
"""

from __future__ import annotations

import re
from typing import Any

SWITCH = "rc3_door_hands_off_enabled"
FOOT, BODY = "foot", "body"
INSTRUMENTS = (FOOT, BODY)
FACTS_KEY = "blocked_with"  # the 05/06 facts' door key, beside ``blocked_by``

# What a door line says, by instrument. The task's own words lead ("foot in the gap, hands off the door").
_IN_GAP = {FOOT: "foot in the gap", BODY: "body in the gap"}
MARKER = "hands off the door"  # in every clause; ``wins_line`` looks for it

STAGING_WINS_DOOR = ("Where any other text in this request disagrees with STAGING about who stands where, whether a door "
                     "is open or how a door is blocked, STAGING wins.")

# English evidence words, whole words only.
_FOOT_EN = re.compile(r"\b(?:foot|feet|toes?|shoes?|boots?|heels?|soles?|sneakers?|loafers?)\b", re.IGNORECASE)
_BODY_EN = re.compile(r"\b(?:body|shoulders?|hips?|torso|knees?|legs?)\b", re.IGNORECASE)
_HAND_EN = re.compile(r"\b(?:hands?|palms?|fingers?|fists?|arms?|grips?|gripping|gripped|grabs?|grabbing|grabbed|"
                      r"grasps?|grasping|grasped|handles?|knobs?|levers?|doorknobs?)\b", re.IGNORECASE)
# Korean: the noun on its own (a particle may follow), so 발견, 출발, 발소리, 손님 or 몸짓 never match.
_KO_TAIL = r"(?:을|를|로|으로|이|가|은|는|만|도|끝|끝을|끝으로)?(?![가-힣])"
_FOOT_KO = re.compile(r"(?<![가-힣])(?:발|구두|신발|운동화|발끝|앞코)" + _KO_TAIL)
_BODY_KO = re.compile(r"(?<![가-힣])(?:몸|어깨|무릎|다리)" + _KO_TAIL)
_HAND_KO = re.compile(r"(?<![가-힣])(?:손|팔|손잡이|문고리|손끝|손바닥)" + _KO_TAIL)


def enabled(settings: Any) -> bool:
    """The switch, acting only with S2-A's (``rc3_step5_request_fixes.enabled``: S2-A's switch, CD-109's, the hand-off
    carry and the scene graph); a missing setting counts as off."""
    from app.core import rc3_step5_request_fixes as fixes

    return bool(getattr(settings, SWITCH, False)) and fixes.enabled(settings)


def active() -> bool:
    """Whether the active S2-A context carries this switch (``rc3_step5_request_fixes.applied(..., hands_off=True)``)."""
    from app.core import rc3_step5_request_fixes as fixes

    return fixes.hands_off_active()


def classify(texts: list[Any]) -> str | None:
    """``FOOT`` or ``BODY`` from ``texts`` (the evidence), or None: a hand word in any of them, or neither word."""
    joined = " \n ".join(str(t) for t in texts if isinstance(t, str) and t.strip())
    if not joined:
        return None
    if _HAND_EN.search(joined) or _HAND_KO.search(joined):
        return None
    if _FOOT_EN.search(joined) or _FOOT_KO.search(joined):
        return FOOT
    if _BODY_EN.search(joined) or _BODY_KO.search(joined):
        return BODY
    return None


def _evidence(shot: dict[str, Any], event: dict[str, Any], actor_id: Any) -> list[Any]:
    """The block event's ``detail`` and the blocker's own performance intent and cues in that shot."""
    texts: list[Any] = [event.get("detail")]
    for p in shot.get("performances") or []:
        if isinstance(p, dict) and p.get("entity_id") == actor_id:
            texts.append(p.get("intent"))
            texts.extend(step.get("cue") for step in p.get("nuance_path") or [] if isinstance(step, dict))
    return texts


def instrument(scene: dict[str, Any] | None, index: int, opening_id: Any, actor_id: Any) -> str | None:
    """How ``actor_id`` blocks ``opening_id`` at the start of shot ``index`` of ``scene``: ``FOOT``, ``BODY`` or None.
    The latest ``block`` of that door by that person in the shots before it (an ``unblock`` of it by them after that
    block, also before the shot, means the state did not come from it: None), classified by ``classify``. A block the
    scene inherits from its entry has no event here: None."""
    if not actor_id or not opening_id or not isinstance(scene, dict):
        return None
    found: tuple[dict[str, Any], dict[str, Any]] | None = None
    for shot in (scene.get("shots") or [])[:max(index, 0)]:
        for event in shot.get("events") or [] if isinstance(shot, dict) else []:
            if not isinstance(event, dict) or event.get("target") != opening_id or event.get("actor") != actor_id:
                continue
            if event.get("verb") == "block":
                found = (shot, event)
            elif event.get("verb") == "unblock":
                found = None
    if found is None:
        return None
    return classify(_evidence(found[0], found[1], actor_id))


def clause(name: str, how: str) -> str:
    """STAGING's door-line ending for a door ``name`` blocks with ``how`` (in place of S2-A's ", blocked by {name}")."""
    return f", blocked by {name}: {_IN_GAP[how]}, {MARKER} ({name}'s hands touch neither the door, its edge nor its handle)"


def wins_line(staging: str | None, base: str) -> str:
    """The "STAGING wins" line: ``STAGING_WINS_DOOR`` while this switch is active and ``staging`` has a hands-off door
    line, else ``base`` (off, always ``base``, whatever the text says)."""
    return STAGING_WINS_DOOR if active() and staging and MARKER in staging else base


def hands_off_item(name: str, door: str, how: str) -> tuple[str, str]:
    """The keyframe check's question and correction for a door ``name`` blocks with ``how`` (soft, as S2-A's)."""
    gap = "only a foot in the gap" if how == FOOT else "only their body in the gap"
    return (f"Are {name}'s hands off {door}, its edge and its handle, with {gap}?",
            f"redraw with {name}'s {_IN_GAP[how]} and both hands off {door}, its edge and its handle")


def in_facts(facts: list[dict[str, Any]] | None) -> bool:
    """Whether any shot's facts (``rc3_handoff_carry.shot_facts``) name a door's ``blocked_with``: the 05 or 06 request
    then takes the hands-off template (``rc3_shot_facts.hands_off``)."""
    for f in facts or []:
        doors = [*((f.get("start_frame") or {}).get("doors") or []), *(f.get("doors_at_end_of_shot") or [])]
        if any(isinstance(d, dict) and d.get(FACTS_KEY) for d in doors):
            return True
    return False
