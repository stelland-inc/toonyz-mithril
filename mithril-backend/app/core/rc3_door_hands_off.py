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
of the block, and a denied, failed or tried act or a slip through means no block: nothing is added. A foot or body
counts only where it goes in the gap ("wedge his shoe into the gap", "foot in the gap", "발을 문틈에 끼운다"). No
evidence: nothing is added (a hand is not ruled out). Never an assumption written as a fact: the line follows what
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

# Review 2026-12-14 (H-1, H-2; re-review H-a, H-b). The hand veto is greedy: a hand word, a holding or pushing verb or
# the door's handle anywhere in the evidence drops the line (a false veto costs only the line). A foot or body counts
# only where it is what goes in the gap: wedged or jammed in, or "in the gap" itself (``_FOOT_IN`` / ``_BODY_IN``), never
# for being named near a gap ("taps his foot while watching the gap", "몸을 떨며 문틈을 막는다").
_EN = r"(?<![A-Za-z])"  # not \b: Python counts Hangul as word characters (re-review L-a)
_DET = r"(?:(?:the|a|an|his|her|their|its|one|both|whole|own|left|right|door's|door)\s+){0,3}"
_WEDGE = r"(?:wedg\w*|jam(?:s|med|ming)?|lodg\w*)"  # third review H-2: not plant or stick (a stance, a stumble)
_INTO = r"(?:in|into|inside)"  # not against or at: leaning on the jamb is no block
_GAP = r"(?:gap)"
_PLACE = r"(?:gap|crack|doorway|opening)"


def _en_in(noun: str) -> re.Pattern[str]:
    """``noun`` wedged into the gap or the doorway, or in the gap itself (English)."""
    return re.compile(
        rf"{_EN}{_WEDGE}\s+{_DET}{noun}\s+{_INTO}\s+{_DET}{_PLACE}(?![A-Za-z])"
        rf"|{_EN}{noun}\s+{_WEDGE}\s+{_INTO}\s+{_DET}{_PLACE}(?![A-Za-z])"
        rf"|{_EN}{noun}\s+{_INTO}\s+{_DET}{_GAP}(?![A-Za-z])", re.IGNORECASE)


_FOOT_N_EN = r"(?:foot|feet|toes?|shoes?|boots?|heels?|soles?|sneakers?|loafers?)"
_BODY_N_EN = r"(?:body|shoulders?|hips?|torso|knees?)"
# Third review M-2: no leading ``\w*`` (it rescanned every run of letters: quadratic); a bounded letter prefix before
# "hand" (backhands, barehanded) and "door" before a knob, lever, handle or pull.
_HAND_EN = re.compile(r"(?:[A-Za-z]{0,8}hand(?!some|rail)\w*|" + _EN + r"(?:two-handed|palms?|fingers?|fingertips?|fists?|"
                      r"arms?|thumbs?|knuckles?|wrists?|forearms?|elbows?|paws?|glov\w*|grip\w*|grab\w*|grasp\w*|"
                      r"hold\w*|held|catch\w*|caught|push\w*|(?:door)?pull\w*|press\w*|shov\w*|yank\w*|tug\w*|"
                      r"touch\w*|knock\w*|rap(?:s|ped|ping)?|rattl\w*|wrench\w*|jerk\w*|haul\w*|slap\w*|pr(?:y|ies|ied|ying)|"
                      r"cling\w*|clung|stead(?:y|ies|ied|ying)|clasp\w*|clamp\w*|clutch\w*|brac\w*|prop\w*|seiz\w*|"
                      r"latch\w*|(?:door)?(?:knobs?|levers?|handles?)))", re.IGNORECASE)
# Third review M-1, L-1: a denied, failed or tried act, or slipping through the gap, is no block: nothing is added.
_NOT_EN = re.compile(_EN + r"(?:not|n't|never|no longer|fail\w*|tr(?:y|ies|ied|ying)|attempt\w*|without|almost|nearly|"
                     r"slip\w*|squeez\w*)(?![A-Za-z])|n't(?![A-Za-z])", re.IGNORECASE)
_NOT_KO = re.compile(r"(?:않|못|안\s|없이|려다|려고|려\s?하|려\s?했|빠져|통과)")
# Korean: the noun stands on its own (a side word such as 오른/왼 may lead; 한 발 is a step, not a foot), takes 을/를 and
# goes into the gap (끼우다, 넣다), or the gap comes first; or "발로 문틈을 막는다".
_KO_GAP = r"(?:문\s?틈|틈|문\s?사이)"
_KO_AT = r"(?:\s?사이)?(?:에|으로|로|에다)"
_KO_PUT = r"(?:끼우|끼워|끼운|끼웠|끼어|넣)"


def _ko_in(noun: str) -> re.Pattern[str]:
    """``noun`` put into the gap, or blocking the gap with it (Korean)."""
    lead = r"(?<![가-힣])(?:(?:오른|왼|양|맨)\s?)?"
    return re.compile(rf"{lead}{noun}(?:을|를)\s*{_KO_GAP}{_KO_AT}\s*(?:\S+\s*)?{_KO_PUT}"
                      rf"|{_KO_GAP}{_KO_AT}?\s*{lead}{noun}(?:을|를)\s*(?:\S+\s*)?{_KO_PUT}"
                      rf"|{lead}{noun}(?:으로|로)\s*{_KO_GAP}(?:을|를)\s*막")


_FOOT_N_KO = r"(?:발끝|발|구두\s?앞코|구두|신발|운동화|앞코)"
_BODY_N_KO = r"(?:몸|어깨|무릎|엉덩이)"
_HAND_KO = re.compile(r"(?:손(?!님|해|질|실|상|자|녀)|팔(?!십|월|백|천|자|아|고|다|았|린|리)|문고리|핸들|레버|주먹|엄지|"
                      r"잡|쥐|쥔|움켜|당기|당긴|당겨|누르|누른|눌러|짚|붙들|붙든|받치|받쳐|받친|밀(?!어\s?넣)|민\s?채|"
                      r"만지|만져|만진|두드리|두드려|두드린|노크|노브|돌리|돌려|돌린|장갑|걸쇠|빗장|검지|중지|약지|끌어|비틀|흔들)")
_FOOT_IN = (_en_in(_FOOT_N_EN), _ko_in(_FOOT_N_KO))
_BODY_IN = (_en_in(_BODY_N_EN), _ko_in(_BODY_N_KO))
# ``clause``'s own words, for ``wins_line`` (review L-3: never any "hands off the door" elsewhere in the request). Built
# without a quote inside an f-string: production runs Python 3.11 (re-review B-1).
_CLAUSE_MARK = re.compile(": (?:" + "|".join(map(re.escape, _IN_GAP.values())) + "), " + re.escape(MARKER) + r" \(while ")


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
    """``FOOT`` or ``BODY`` from ``texts`` (the evidence), or None: a hand word, a denied, failed or tried act or a slip
    through in any of them, or no foot or body that goes in the gap (``_FOOT_IN``, ``_BODY_IN``)."""
    joined = " \n ".join(str(t) for t in texts if isinstance(t, str) and t.strip())
    if _HAND_EN.search(joined) or _HAND_KO.search(joined) or _NOT_EN.search(joined) or _NOT_KO.search(joined):
        return None
    if any(p.search(joined) for p in _FOOT_IN):
        return FOOT
    if any(p.search(joined) for p in _BODY_IN):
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
    shot comes from: since the last other event on that door (their own ``unblock``, open or close, or anyone else's
    event on it: then the state is not simply their block's). Their evidence together is classified by ``classify`` (a hand in any block of the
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
            if not isinstance(event, dict):
                continue
            target = resolve(event.get("target")) if resolve is not None else event.get("target")
            if target != opening_id:
                continue
            if event.get("verb") == "block" and event.get("actor") == actor_id:
                run.append((shot, event))
            else:
                run = []  # anyone else's event on the door (re-review M-a), or another verb of theirs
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
