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

Whose words (D-6, owner 2026-12-15): each text is read clause by clause (``attribute``), with the scene's character
names (the verified entry's, as ``names_for_shot_v2`` gives them). A clause belongs to the person named as its subject
("Mina wedges her foot into the gap while Eunho watches": the foot is Mina's), or to the subject before it, or else to
the text's own person: the performer for a performance, the block's actor for its detail. One exception: a detail that
names someone else anywhere gives its subjectless clauses no owner. A clause that also names another person's body part
("Eunho wedges Mina's foot into the gap") belongs to no one we can tell. Only the blocker's own clauses can show a foot or
body; theirs and the unknown ones can still veto (a hand, a denied or tried act); another person's clauses do neither
(Mina's hand on the handle is Mina's, not the blocker's).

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
_DET = r"(?:(?:the|a|an|his|her|their|its|one|both|whole|own|left|right|door['’]s|door)\s+){0,3}"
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


def classify(texts: list[Any], unknown: list[Any] | None = None) -> str | None:
    """``FOOT`` or ``BODY`` from ``texts`` (the blocker's own evidence), or None: a hand word, a denied, failed or tried
    act or a slip through in any of them or of ``unknown`` (clauses whose owner cannot be told: D-6), or no foot or body
    that goes in the gap (``_FOOT_IN``, ``_BODY_IN``) in ``texts``."""
    joined = " \n ".join(str(t) for t in texts if isinstance(t, str) and t.strip())
    vetoed = " \n ".join([joined, *(str(t) for t in unknown or [] if isinstance(t, str) and t.strip())])
    if _HAND_EN.search(vetoed) or _HAND_KO.search(vetoed) or _NOT_EN.search(vetoed) or _NOT_KO.search(vetoed):
        return None
    if any(p.search(joined) for p in _FOOT_IN):
        return FOOT
    if any(p.search(joined) for p in _BODY_IN):
        return BODY
    return None


# D-6: whose words. Clauses end at sentence marks, commas, an English joining word or a Korean clause ending.
UNKNOWN = "\x00unknown"  # the owner of a clause that cannot be told (never an entity ID)
_JOIN_EN = r"(?:and|but|while|as|whereas|then|when|so|until|before|after|because|meanwhile|though|although)"
_BOUNDARY = re.compile(r"[.;!?…。\n]+|,|\s(?=" + _JOIN_EN + r"\s)|(?<=[고며])\s|(?<=면서)\s|(?<=지만)\s|(?<=는데)\s"
                       r"|(?<=동안)\s")
_LEAD = re.compile(r"^[\s,.;:!?…。]*(?:" + _JOIN_EN + r"\s+)*")
_NOT_A_LETTER = r"(?![A-Za-z가-힣])"
_KO_SUBJECT = r"(?:께서|이가|이는|이|가|은|는|도|의)?"
_KO_ANY = r"(?:께서|에게|한테|이가|이는|이|가|은|는|도|의|를|을|와|과|랑|하고)?"
_POSSESSIVE = r"(?:'s|’s|의)"


def _aliases(name: str) -> list[str]:
    """How a text may name a character: the full name, each part of a spaced name ("Kang Eunho": "Eunho"), and a
    three-syllable Korean name without its family name ("강은호": "은호"). Longest first."""
    name = name.strip()
    out = {name}
    parts = name.split()
    if len(parts) > 1:
        out.update(part for part in parts if len(part) >= 2)
    if re.fullmatch(r"[가-힣]{3}", name):
        out.add(name[1:])
    return sorted((a for a in out if a), key=len, reverse=True)


def people(names: dict[Any, Any] | None) -> list[tuple[Any, re.Pattern[str], re.Pattern[str], re.Pattern[str]]]:
    """``(entity_id, mention, subject, possessive)`` for each named character in ``names`` (entity ID to name: the
    verified entry's). ``subject`` matches at the start of a clause; names match case-sensitively, whole. A short form
    that two characters share (a family name: "Kang Eunho", "Kang Mina") names neither: only their own forms do."""
    aliases = {e: _aliases(n) for e, n in (names or {}).items() if isinstance(n, str) and n.strip()}
    count: dict[str, int] = {}
    for forms in aliases.values():
        for form in forms:
            count[form] = count.get(form, 0) + 1
    out = []
    for entity_id, forms in aliases.items():
        own = [f for f in forms if count[f] == 1]
        if not own:
            continue
        alt = "(?:" + "|".join(map(re.escape, own)) + ")"
        out.append((entity_id,
                    re.compile(r"(?<![A-Za-z가-힣])" + alt + r"(?:'s|’s)?" + _KO_ANY + _NOT_A_LETTER),
                    re.compile(alt + r"(?:'s|’s)?" + _KO_SUBJECT + _NOT_A_LETTER),
                    re.compile(r"(?<![A-Za-z가-힣])" + alt + _POSSESSIVE + _NOT_A_LETTER)))
    return out


def names_another(text: Any, who: Any, cast: list[tuple[Any, Any, Any, Any]]) -> bool:
    """Whether ``text`` names anyone in ``cast`` other than ``who``."""
    return isinstance(text, str) and any(e != who and mention.search(text) for e, mention, _s, _p in cast)


def attribute(text: Any, default: Any, cast: list[tuple[Any, Any, Any, Any]]) -> list[tuple[Any, str]]:
    """``text`` as ``(owner, clause)`` runs, in order (consecutive clauses of one owner joined as written). A clause's
    owner is the person ``cast`` names as its subject, else the owner before it, else ``default``. A clause that names
    another person's body part (``"Mina's"``, ``"미나의"``) is ``UNKNOWN``."""
    if not isinstance(text, str) or not text.strip():
        return []
    cuts = sorted({0, len(text), *(m.start() for m in _BOUNDARY.finditer(text))})
    runs: list[tuple[Any, str]] = []
    owner = default
    for a, b in zip(cuts, cuts[1:]):
        segment = text[a:b]
        body = segment[_LEAD.match(segment).end():]
        subject = next((e for e, _m, at_start, _p in cast if at_start.match(body)), None)
        if subject is not None:
            owner = subject
        whose = UNKNOWN if any(e != owner and poss.search(segment) for e, _m, _s, poss in cast) else owner
        if runs and runs[-1][0] == whose:
            runs[-1] = (whose, runs[-1][1] + segment)
        else:
            runs.append((whose, segment))
    return runs


def _evidence(shot: dict[str, Any], event: dict[str, Any], actor_id: Any,
              cast: list[tuple[Any, Any, Any, Any]]) -> list[tuple[Any, Any]]:
    """``(text, default owner)``: the block event's ``detail`` (its actor's, unless it names someone else: then a
    clause without a subject is no one's we can tell) and the blocker's own performance intent and cues in that shot."""
    detail = event.get("detail")
    texts: list[tuple[Any, Any]] = [(detail, UNKNOWN if names_another(detail, actor_id, cast) else actor_id)]
    for p in shot.get("performances") or []:
        if isinstance(p, dict) and p.get("entity_id") == actor_id:
            texts.append((p.get("intent"), actor_id))
            texts.extend((step.get("cue"), actor_id) for step in p.get("nuance_path") or [] if isinstance(step, dict))
    return texts


def instrument(scene: dict[str, Any] | None, index: int, opening_id: Any, actor_id: Any, *,
               applied: Callable[[dict[str, Any]], list[Any]],
               resolve: Callable[[Any], Any] | None = None,
               names: dict[Any, Any] | None = None) -> str | None:
    """How ``actor_id`` blocks ``opening_id`` at the start of shot ``index`` of ``scene``: ``FOOT``, ``BODY`` or None.

    The run of that person's ``block`` events on that door, in the shots before it, that the state at the start of the
    shot comes from: since the last other event on that door (their own ``unblock``, open or close, or anyone else's
    event on it: then the state is not simply their block's). Their evidence together is classified by ``classify`` (a
    hand in any block of the run: None). ``applied(shot)`` is the shot's events the verified walk applied (review M-1: a
    rejected or pending event is no fact; never the raw events, P4-F closure); ``resolve(target)`` the opening a target
    names (an ID or the door's name). A block the scene inherits from its entry has no event here: None. ``names``
    (entity ID to name, the verified entry's) tells whose words each clause is (D-6, ``attribute``); without it every
    clause is its text's own person's."""
    if not actor_id or not opening_id or not isinstance(scene, dict):
        return None
    run: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for shot in (scene.get("shots") or [])[:max(index, 0)]:
        if not isinstance(shot, dict):
            continue
        for event in applied(shot):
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
    cast = people(names)
    own: list[str] = []
    unknown: list[str] = []
    for shot, event in run:
        for text, default in _evidence(shot, event, actor_id, cast):
            for owner, words in attribute(text, default, cast):
                if owner == actor_id:
                    own.append(words)
                elif owner == UNKNOWN:
                    unknown.append(words)
    return classify(own, unknown)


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
