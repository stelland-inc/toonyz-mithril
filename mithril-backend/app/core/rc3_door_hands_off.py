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
  door (while {name} blocks it, {name}'s hands touch neither the door, its edge nor its handle)" (``clause``), and the
  "STAGING wins" line also covers how a door is blocked and what touches it (``wins_line``);
- the 05 and 06 facts: the door's ``blocked_with`` (``foot`` or ``body``), with a KO rule that says the same as the EN
  line (``app/prompts/rc3_shot_facts.py``, ``RC3_FACTS_HANDS_OFF_RULES``);
- the keyframe check: one more soft question, "Are {name}'s hands off {door}, its edge and its handle?"
  (``hands_off_item``).

The evidence (``instrument``): the run of that person's applied ``block`` events on that door before the shot (the ones
the state at the start of the shot comes from), their ``detail`` and the blocker's own performance intent and cues in
each block's shot. A hand word anywhere in it (a hand, the handle, a grip, holding or pushing) means a hand may be part
of the block: nothing is added. A foot or body counts only in a clause that also names the gap, the doorway or wedging
it in. No evidence: nothing is added (a hand is not ruled out). Never an assumption written as a fact: the line follows what
staging itself wrote.

Activation rides on S2-A's context (``rc3_step5_request_fixes.applied(on, hands_off=...)``), so the same jobs that word
blocking without hands (keyframe, clip, 05, 06, the fact gate's reads) carry it, and nothing else. Off: not one character
of any request changes. Pure: no I/O.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

SWITCH = "rc3_door_hands_off_enabled"
FOOT, BODY = "foot", "body"
INSTRUMENTS = (FOOT, BODY)
FACTS_KEY = "blocked_with"  # the 05/06 facts' door key, beside ``blocked_by``

# What a door line says, by instrument. The task's own words lead ("foot in the gap, hands off the door").
_IN_GAP = {FOOT: "foot in the gap", BODY: "body in the gap"}
MARKER = "hands off the door"  # in every clause

STAGING_WINS_DOOR = ("Where any other text in this request disagrees with STAGING about who stands where, whether a door "
                     "is open, how a door is blocked or what touches it, STAGING wins.")

# Review 2026-12-14 (H-1, H-2): the hand veto is greedy (a false veto only drops the line), and a foot or body counts
# only in a clause that also names the gap, the doorway or wedging it in (a tapped foot or "shoulders down" is no block).
_FOOT_EN = re.compile(r"\b(?:foot|feet|toes?|shoes?|boots?|heels?|soles?|sneakers?|loafers?)\b", re.IGNORECASE)
_BODY_EN = re.compile(r"\b(?:body|shoulders?|hips?|torso|knees?|legs?)\b", re.IGNORECASE)
_TIE_EN = re.compile(r"\b(?:gap|crack|doorway|threshold|jamb|wedg\w*|jam(?:s|med|ming)?)\b", re.IGNORECASE)
_HAND_EN = re.compile(r"\b(?:hand(?!some|rail)\w*|two-handed|palms?|fingers?|fingertips?|fists?|arms?|thumbs?|"
                      r"knuckles?|wrists?|forearms?|elbows?|grip\w*|grab\w*|grasp\w*|hold\w*|held|catch\w*|caught|"
                      r"push\w*|pull\w*|press\w*|clutch\w*|seiz\w*|latch\w*|knobs?|levers?|doorknobs?)",
                      re.IGNORECASE)
# Korean. A foot or body noun stands on its own (a side word such as 오른/왼 may lead, a particle may follow), so 발견,
# 출발, 발소리 or 몸짓 never match (다리 is left out: a bridge as often as a leg); the hand veto matches 손 and 팔 anywhere but in a few unrelated words, and the
# hand verbs (잡, 쥐, 밀, 당기, 누르, 짚) as well.
_KO_LEAD = r"(?<![가-힣])(?:오른|왼|한|양|두|맨)?"
_KO_TAIL = r"(?:을|를|로|으로|이|가|은|는|만|도|과|와|에|의|끝|끝을|끝으로|까지)?(?![가-힣])"
_FOOT_KO = re.compile(_KO_LEAD + r"(?:발|구두|신발|운동화|발끝|앞코)" + _KO_TAIL)
_BODY_KO = re.compile(_KO_LEAD + r"(?:몸|어깨|무릎|엉덩이)" + _KO_TAIL)
_TIE_KO = re.compile(r"(?:문틈|틈|사이|문턱|문지방|끼우|끼워|끼운|끼어|넣)")
_HAND_KO = re.compile(r"(?:손(?!님|해|질|실|상|자|녀)|팔(?!십|월|백|천|자|아|고|다|았|린|리)|문고리|"
                      r"잡|쥐|당기|당겨|누르|눌러|짚|밀(?!어\s*넣))")
_CLAUSES = re.compile(r"[.;!?,\n]+")
# ``clause``'s own words, for ``wins_line`` (review L-3: never any "hands off the door" elsewhere in the request).
_CLAUSE_MARK = re.compile(rf": (?:{"|".join(map(re.escape, _IN_GAP.values()))}), {re.escape(MARKER)} \(while ")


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
    """``FOOT`` or ``BODY`` from ``texts`` (the evidence), or None: a hand word in any of them, or no foot or body word
    in a clause that also names the gap, the doorway or wedging it in."""
    joined = " \n ".join(str(t) for t in texts if isinstance(t, str) and t.strip())
    if _HAND_EN.search(joined) or _HAND_KO.search(joined):
        return None
    tied = [c for c in _CLAUSES.split(joined) if _TIE_EN.search(c) or _TIE_KO.search(c)]
    if any(_FOOT_EN.search(c) or _FOOT_KO.search(c) for c in tied):
        return FOOT
    if any(_BODY_EN.search(c) or _BODY_KO.search(c) for c in tied):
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


def instrument(scene: dict[str, Any] | None, index: int, opening_id: Any, actor_id: Any, *,
               applied: Callable[[dict[str, Any]], list[Any]] | None = None,
               resolve: Callable[[Any], Any] | None = None) -> str | None:
    """How ``actor_id`` blocks ``opening_id`` at the start of shot ``index`` of ``scene``: ``FOOT``, ``BODY`` or None.

    The run of that person's ``block`` events on that door, in the shots before it, that the state at the start of the
    shot comes from: since their last ``unblock`` of it or any other verb of theirs on it (an open or a close: then the
    state is not simply the block's). Their evidence together is classified by ``classify`` (a hand in any block of the
    run: None). ``applied(shot)``, when given, is the shot's events the walk applied (review M-1: a rejected or pending
    event is no fact); ``resolve(target)`` the opening a target names (an ID or the door's name). A block the scene
    inherits from its entry has no event here: None."""
    if not actor_id or not opening_id or not isinstance(scene, dict):
        return None
    run: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for shot in (scene.get("shots") or [])[:max(index, 0)]:
        if not isinstance(shot, dict):
            continue
        for event in (applied(shot) if applied is not None else shot.get("events") or []):
            if not isinstance(event, dict) or event.get("actor") != actor_id:
                continue
            target = resolve(event.get("target")) if resolve is not None else event.get("target")
            if target != opening_id:
                continue
            if event.get("verb") == "block":
                run.append((shot, event))
            else:
                run = []
    if not run:
        return None
    return classify([text for shot, event in run for text in _evidence(shot, event, actor_id)])


def clause(name: str, how: str) -> str:
    """STAGING's door-line ending for a door ``name`` blocks with ``how`` (in place of S2-A's ", blocked by {name}").
    Scoped to the block (review M-2: a clip in which they stop blocking and close the door keeps its events)."""
    return (f", blocked by {name}: {_IN_GAP[how]}, {MARKER} (while {name} blocks it, {name}'s hands touch neither the "
            f"door, its edge nor its handle)")


def wins_line(staging: str | None, base: str) -> str:
    """The "STAGING wins" line: ``STAGING_WINS_DOOR`` while this switch is active and ``staging`` has a hands-off door
    line (``clause``'s own words), else ``base`` (off, always ``base``, whatever the text says)."""
    return STAGING_WINS_DOOR if active() and staging and _CLAUSE_MARK.search(staging) else base


def hands_off_item(name: str, door: str, how: str) -> tuple[str, str]:
    """The keyframe check's question and correction for a door ``name`` blocks with ``how`` (soft, as S2-A's). The
    question asks about the hands only (review L-2: in a medium shot the feet may be out of frame)."""
    return (f"Are {name}'s hands off {door}, its edge and its handle?",
            f"redraw with {name}'s {_IN_GAP[how]} and both hands off {door}, its edge and its handle")


def in_facts(facts: list[dict[str, Any]] | None) -> bool:
    """Whether any shot's facts (``rc3_handoff_carry.shot_facts``) name a door's ``blocked_with``: the 05 or 06 request
    then takes the hands-off template (``rc3_shot_facts.hands_off``)."""
    for f in facts or []:
        doors = [*((f.get("start_frame") or {}).get("doors") or []), *(f.get("doors_at_end_of_shot") or [])]
        if any(isinstance(d, dict) and d.get(FACTS_KEY) for d in doors):
            return True
    return False
