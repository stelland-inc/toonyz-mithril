"""What code can tell from the sentences of a shot that were written again (spatial ownership, stages 4C and 4D). Pure: no I/O, no model.

Direction writes where people and doors are twice, in its sentences and as data beside them. When a model has written a shot again, its data
alone is its own word for it. Code does not say that a sentence tells the chosen value: "is no longer standing", "in the photograph she is
standing" and "stands. Junho pulls her down" all have the words for it, and three rounds of longer word lists let ordinary sentences
through. So there is no yes here at all. Code only says where a sentence plainly tells another thing (``says_other``, ``against``), which
refuses it, and which sentences are not surely about what was decided alone (``told_of_others``). The rest a person reads
(``rc4_scene_restage.READ``)."""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_scene_entry, rc3_step4_words, rc4_shot_agreement
from app.core import rc4_doorway_words as words
from app.core import rc4_intent_mismatch as mismatch
from app.core import rc4_position_review as positions
from app.prompts.rc4_direction_positions import DEPTHS, SIDES

#: the texts of a shot that speak of a moment; what somebody does (their acting) leads to its end
OF = {mismatch.START: ("entry_state", "composition"), mismatch.END: ("exit_state",)}
_PIECE = re.compile(r"(?<=[.!?。;])\s+|\n+")


def pieces(text: Any) -> list[str]:
    return [p.strip() for p in _PIECE.split(str(text or "")) if p.strip()]


def newly_said(was: dict[str, Any], now: dict[str, Any], fields: tuple[str, ...]) -> list[str]:
    """The sentences of ``now`` that ``was`` did not have, of these texts and of what everybody does."""
    out = [p for f in fields for p in pieces(now.get(f)) if p not in pieces(was.get(f))]
    for a, b in zip(was.get("acting") or [], now.get("acting") or [], strict=False):
        out += [p for p in pieces(b.get("instruction")) if p not in pieces(a.get("instruction"))]
    return out


def people_in(doc: dict[str, Any], shot_id: str, said_names: dict[str, str] | None, staged: dict[str, str], also: Any = ()) -> dict[str, dict[str, Any]]:
    """Everybody the shot's sentences may name: who is staged in the scene (``staged``: their names there), who acts in the shot, and ``also``."""
    shot = rc3_step4_words.shot_of(doc, shot_id) or {}
    english = {str(k): str((said_names or {}).get(k) or k) for k in (*(a.get("actor_ref") for a in shot.get("acting") or []), *also) if k}
    english.update({k: n or k for k, n in staged.items()})
    people = rc4_shot_agreement.people_of(doc, shot_id, said_names, english)
    return rc4_shot_agreement._settled(rc4_shot_agreement._all_words(shot), people)


def names(texts: list[str], people: dict[str, dict[str, Any]], who: str) -> bool:
    return any(who in mismatch._names(t, people) for t in texts)


# --- about whom or what somebody decided ------------------------------------------------------------------------------------


def says_other(doc: dict[str, Any], shot_id: str, when: str, what: str, who: str, value: Any, openings: dict[str, Any], people: dict[str, dict[str, Any]]) -> bool:
    """Whether the sentence of ``when`` surely tells another thing than ``value``. False is no yes. Never of a place: which names are one
    place is not known here."""
    shot = rc3_step4_words.shot_of(doc, shot_id) or {}
    text = str(shot.get("entry_state" if when == mismatch.START else "exit_state") or "")
    if what == positions.POSTURE:
        state = {"characters": {who: {"present": True, "zone": "here", "posture": value}}}
        return rc3_scene_entry._STAGED.get(str(value)) is not None and \
            next((f["status"] for f in mismatch._postures(text, state, people, "") if f["who"] == who), "") == mismatch.DIFFER
    if what == positions.DOOR:
        return _door_other(text, openings, who, value)
    return what in positions._OF_ONE_PICTURE and _picture_other(shot, people, who, what, value)


def _door_other(text: str, openings: dict[str, Any], who: str, value: Any) -> bool:
    return any(f["who"] == who and f["status"] == mismatch.DIFFER for f in mismatch._doors(text, {"openings": {who: value}}, openings, ""))


def _picture_other(shot: dict[str, Any], people: dict[str, dict[str, Any]], who: str, what: str, value: Any) -> bool:
    placed = rc4_shot_agreement.placed({"composition": str(shot.get("composition") or "")}, people).get(who) or {}
    if not placed or placed.get("group"):
        return False
    if what == positions.IN_PICTURE:
        return value == "no"
    order = SIDES if what == positions.SIDE else DEPTHS
    a, b = _same_word(placed.get("screen" if what == positions.SIDE else "depth")), _same_word(value)
    return a in order and b in order and abs(order.index(a) - order.index(b)) == 2


def _same_word(value: Any) -> str:
    text = str(value or "").lower()
    return {"foreground": "fore", "midground": "mid", "background": "back", "centre": "center"}.get(text, text)


# --- about anybody else -----------------------------------------------------------------------------------------------------

_I = re.I
#: words for somebody a sentence does not name
_SOMEBODY = re.compile(r"\b(?:others?(?!\s+(?:hands?|side|end|foot|arm|way|room|door)\b)|else|every(?:body|one)|nobody|no\s+one|alone|both|all\s+of\s+them|he|she|they|him|her|them)\b"
                       r"|다른\s*(?:한\s*)?(?:사람|이|명|남자|여자|손님)|모두|모든\s*사람|혼자|홀로|아무도|두\s*사람|둘|(?<![가-힣])(?:그|그녀|그들)(?:는|은|가|이|를|을|도)?(?![가-힣])", _I)


def told_of_others(sentence: str, people: dict[str, dict[str, Any]], decided: set[str], doors_decided: bool) -> bool:
    """Whether a sentence is not surely about what was decided alone. Rather too often: the person is only asked to read it."""
    named = mismatch._names(sentence, people)
    door = bool(words.said_doors(sentence))
    return bool(named - decided) or _SOMEBODY.search(sentence) is not None or door and not doors_decided or not named and not door


_CUT = re.compile(r"[.!?。;,:—–()]+\s*|\s+(?=(?:and|but|while|then|as|who|whose|that|which|when|where|if|because)\b)|(?<=[가-힣][고며])\s+|(?<=지만)\s+|(?<=는데)\s+", _I)
_KO = re.compile(r"[가-힣]")
_DOUBT = re.compile(r"\b(?:not|never|no|longer|about\s+to|was|were|had|if|would|could|may|might|almost|as\s+though|like|seems?|pretend\w*|before|until)\b|n['’]t\b|않|못|없|아니|려고|려다|듯|처럼|거의|있었", _I)
_BEFORE_NAME = re.compile(r"\W*(?:(?:and|but|while|now|here|there|the|young|old|both)\s+)*", _I)
_SUBJECT_KO = re.compile(r"(?:은|는|이|가|도|께서)(?=\s|$)")
_OTHER_SUBJECT_KO = re.compile(r"[가-힣](?:이|가)\s")
_IS = r"\s*(?:(?:is|are)\s+(?:(?:now|still|already|also|just)\s+)*)"
_THERE = r"(?=\W*$|\s+(?:on|in|at|by|beside|near|next|against|behind|under|there|between|down)\b(?!\s+for\b))"
_HOLDS_EN = {k: re.compile(rf"(?:{_IS}(?:{ing})|\s*(?:{does})){_THERE}", _I) for k, ing, does in (
    ("standing", "standing", "stands?"), ("sitting", "sitting|seated", "sits?"), ("kneeling", "kneeling", "kneels?"), ("lying", "lying", "lies|lie"))}
_IS_KO = r"\s*있(?:다|고|으며|음)?\W*$"
_HOLDS_KO = {"standing": re.compile(rf"(?<![가-힣])서{_IS_KO}"), "sitting": re.compile(rf"(?<![가-힣])(?:주저)?(?:걸터)?앉아{_IS_KO}"),
             "kneeling": re.compile(rf"무릎을?\s*꿇고{_IS_KO}"), "lying": re.compile(rf"(?<![가-힣])누워{_IS_KO}")}
_GONE_EN = re.compile(r"\s*(?:has|have|is|are)\s+(?:already\s+|now\s+)?(?:left(?=\W*$|\s+(?:the|this)\s+(?:room|house|building|scene|place|hall)\W*$)|gone(?=\W*$|\s+(?:out|away|home)\b))", _I)
_GONE_KO = re.compile(r"(?:나갔|떠났)(?:다|고|으며|음)?\W*$|나가고\s*없다?\W*$")


def _said_of(sentence: str, people: dict[str, dict[str, Any]], who: str) -> list[str]:
    """What the parts of a sentence say of ``who`` where they are its subject; "the visitor's coat" and "she sees the visitor" are not."""
    out = []
    for part in (p for p in _CUT.split(sentence) if p and p.strip()):
        spans = rc4_shot_agreement.mentions(part, people)
        if not spans:
            continue
        if _KO.search(part):
            mine = next((s for s in spans if s[2] == who and _SUBJECT_KO.match(part, s[1])), None)
            if mine is None:
                continue
            rest = part[_SUBJECT_KO.match(part, mine[1]).end():]
            if not _OTHER_SUBJECT_KO.search(rest):
                out.append(rest)
        elif spans[0][2] == who and _BEFORE_NAME.fullmatch(part[:spans[0][0]]):
            out.append(part[spans[0][1]:])
    return out


def against(sentence: str, people: dict[str, dict[str, Any]], decided: set[str], at: dict[str, Any], doors: dict[str, Any], openings: dict[str, Any]) -> bool:
    """Whether a sentence says plainly another thing of somebody, or a door, no decision is about than the data has of that moment (``at``).
    What is less plain is named for the person to read (``told_of_others``)."""
    for p in at["people"]:
        if (who := p["who"]) in decided or who not in people:
            continue
        for rest in _said_of(sentence, people, who):
            korean = _KO.search(rest) is not None
            if p.get("here") is not False and (_GONE_KO.search(rest) if korean else _GONE_EN.match(rest)):
                return True
            told = next((k for k, form in (_HOLDS_KO if korean else _HOLDS_EN).items() if (form.search(rest) if korean else form.match(rest))), None)
            if told and p.get("posture") in _HOLDS_EN and told != p["posture"] and not _DOUBT.search(rest):
                return True
    return any(state in (words.OPEN, words.CLOSED) and door not in decided and _door_other(sentence, openings, door, state) for door, state in doors.items())
