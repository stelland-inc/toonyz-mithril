"""S2-A (output-first step 2, slice A; audit ``docs/audit/s2a-request-fixes-2026-12-09/00-spec.md``): three keyframe
request fixes the 2026-12-09 $0 replay still showed with CD-109 on, behind ``rc3_step5_request_fixes_enabled`` (off; it
acts only with CD-109's switches on: ``enabled``).

- A1: a shot whose camera stands inside the place at its open or ajar door, looking out at people who all stand beyond
  it (the hand-off facts' ``set.doorway``), no longer sends the room's interior picture as the setting: it is demoted to
  the door and its frame as seen from inside (``LOOKING_OUT_PICTURE``), or left out when the picture is known not to
  show the door (``looking_out_picture``); ``LOOKING_OUT_SET_RULE`` replaces SET_RULE. The keyframe worker applies it
  (``rc3_frame_generation._outside_picture``), recorded as CD-109 C's ``envTrace.cd109.picture`` with the reason
  ``camera_inside_looking_out``.
- A2: a door someone blocks is worded as blocking, never as holding (which invents hands): "{actor} keeps {door} from
  closing" (``block_sentence``), "blocked by {name}" for the door's state, and the keyframe check asks about blocking
  (``blocking_item``). No instrument field; the staging prompt is unchanged.
- A3: a prop description carried over a scene boundary keeps the item and drops its momentary state ("vibrating and
  displaying an alarm", "알람이 울리는"): ``settle`` with the one lexicon below, applied by ``settle_entry`` to a copy of
  a stamped scene's entry before every re-walk (``rc3_state_v2._rewalk``), so stored graphs are read the same way as
  new ones. What was dropped is recorded (``dropped``), never an error.

A2 and A3 change texts the stamped readers build deep inside ``rc3_state_v2``. As CD-109 E does with
``rc3_approved_room_text.DOOR_SWING``, they are switched by a context variable (``ACTIVE``) that only the keyframe
worker (around its whole job), the storyboard (05) job and the video-instruction (06) job (around their one
``shot_facts`` read) set, through ``applied``; nothing else sets it, so with the switch off, and in every other job,
every text is exactly as before. Pure otherwise: no I/O.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from app.core.rc3_zone_views import MEDIUM, _words

SWITCH = "rc3_step5_request_fixes_enabled"
# The record of the fixes while they apply (None: off). ``applied`` sets it; ``settle_entry`` writes into it.
ACTIVE: ContextVar[dict[str, Any] | None] = ContextVar("rc3_step5_request_fixes", default=None)


def enabled(settings: Any) -> bool:
    """The switch, acting only with CD-109's: ``rc3_step45_consistency_enabled``, ``rc3_handoff_carry_enabled`` and
    ``rc3_scene_graph_enabled`` (a missing setting counts as off)."""
    return all(bool(getattr(settings, name, False)) for name in (
        SWITCH, "rc3_step45_consistency_enabled", "rc3_handoff_carry_enabled", "rc3_scene_graph_enabled"))


@contextmanager
def applied(on: bool, *, hands_off: bool = False) -> Iterator[dict[str, Any] | None]:
    """The fixes for the block's duration when ``on`` (the record dict, reset after), else nothing (None).
    ``hands_off`` (``rc3_door_hands_off.enabled``) also words a door blocked by a foot or body as hands off
    (``rc3_door_hands_off``); it acts only with ``on``."""
    if not on:
        yield None
        return
    record: dict[str, Any] = {_HANDS_OFF: True} if hands_off else {}
    token = ACTIVE.set(record)
    try:
        yield record
    finally:
        ACTIVE.reset(token)


def active() -> bool:
    return ACTIVE.get() is not None


def hands_off_active() -> bool:
    """Whether the active fixes carry ``rc3_door_hands_off`` (``applied(on, hands_off=True)``)."""
    return bool((ACTIVE.get() or {}).get(_HANDS_OFF))


def hands_off_cache() -> dict[str, Any] | None:
    """D-7 (owner 2026-12-15): the active hands-off record's cache, which ``rc3_state_v2._hands_off_how`` uses so a
    scene is walked once per job, not once per blocked door and call site. None unless ``hands_off_active``. It lives
    and dies with the record (``applied``), and ``prime`` empties it."""
    record = ACTIVE.get()
    if not record or not record.get(_HANDS_OFF):
        return None
    return record.setdefault(_HANDS_OFF_CACHE, {})


def dropped(record: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """A3's record: ``[{sceneId, prop, from, to, dropped}]``, one per scene and prop, by scene and prop (``record``:
    a record ``applied`` gave; None: the active one)."""
    record = ACTIVE.get() if record is None else record
    return [record[k] for k in sorted(record or {}) if not k.startswith("_")]


def prime(direction_doc: dict[str, Any] | None) -> None:
    """A3 (fix pass H-1): the direction whose scenes the active record settles; a job calls it once it has the
    direction. Which props each scene carries over its boundary is read from it on the first stamped read
    (``carry_map``). Off: nothing."""
    record = ACTIVE.get()
    if record is None:
        return
    record[_DIRECTION] = direction_doc
    record.pop(_CARRY, None)
    record.pop(_HANDS_OFF_CACHE, None)  # D-7: a walk read before priming is not reused after it


def carry_map(record: dict[str, Any], reader: Any) -> dict[str, dict[str, str]]:
    """``{sceneId: {propId: the previous exit's condition}}`` for the primed direction, read once with ``reader`` (the
    engine passes ``rc3_state_v2.transient_carry_v2``, so this module never imports the engine) and kept in the record;
    read with the fixes suspended, so the previous scene's own exit is read as stored. Not primed: ``{}``."""
    if _CARRY not in record:
        if reader is None or _DIRECTION not in record:
            return {}
        token = ACTIVE.set(None)
        try:
            record[_CARRY] = reader(record[_DIRECTION])
        finally:
            ACTIVE.reset(token)
    return record[_CARRY]


# --- A1: the interior picture of a looking-out shot ----------------------------------------------------------------------

LOOKING_OUT = "camera_inside_looking_out"
LOOKING_OUT_PICTURE = "the door and its frame, seen from inside: only for how they look"
# Replaces SET_RULE for a shot whose camera stands inside at the door looking out (the doorway SET is kept as it is).
LOOKING_OUT_SET_RULE = (
    "The camera stands inside this place at its door, looking out through it: draw the space beyond the door as the "
    "SET and STAGING give it. Any picture of the room is only for how its door and frame look from inside; never "
    "draw the room's interior in the frame. Where the camera stands and what is in frame come from FRAMING."
)
DEMOTED, OMITTED = "demoted", "omitted"  # CD-109 C's actions (``rc3_handoff_carry``)
# An element of a place record that is the place's way in or out (a door, a gate, a doorway).
# Fix pass L-2: 문 only as a word of its own (창문, a window, is no door).
_OPENING = re.compile(r"\b(?:doors?|doorway|gates?|gateway|entrance|hatch)\b|대문|현관|(?<![가-힣])문(?![가-힣])",
                      re.IGNORECASE)
_SEEN = ("far", "left", "right")  # what the master picture shows (``rc3_places.SEEN``)


def _shown_walls(choice: dict[str, Any] | None) -> set[str]:
    """The walls the sent picture shows: a plate picked for the wall the camera faces shows that wall; the master (or
    anything else) shows ``far``, ``left`` and ``right``."""
    choice = choice or {}
    if choice.get("reason") == "faces_wall" and choice.get("view") not in (None, MEDIUM) and choice.get("wall"):
        return {str(choice["wall"])}
    return set(_SEEN)


def door_in_picture(record: dict[str, Any] | None, door: Any, choice: dict[str, Any] | None) -> bool:
    """Whether the sent picture may show the set's ``door`` (staging's name): True with no place record or no
    elements (nothing is known); False when the record lists no door, gate or doorway, or when every one that best
    matches ``door`` by words (as ``rc3_places.beyond_set_block`` picks it) stands on a wall the picture does not
    show (``choice``: the place set's entry for this background)."""
    elements = [e for e in (record or {}).get("elements") or [] if isinstance(e, dict)]
    if not elements:
        return True
    doors = [e for e in elements if _OPENING.search(str(e.get("element") or ""))]
    if not doors:
        return False
    words = _words(door)
    scored = [(len(words & _words(f"{e.get('element')} {e.get('identity')}")), e) for e in doors]
    top = max(score for score, _e in scored)
    shown = _shown_walls(choice)
    # Fix pass L-2: a door on a wall the record does not name may be in the picture (demoted, never left out).
    return any(e.get("wall") in shown or e.get("wall") not in (*_SEEN, "behind") for score, e in scored if score == top)


def looking_out_picture(facts: dict[str, Any] | None, record: dict[str, Any] | None,
                        choice: dict[str, Any] | None) -> str | None:
    """A1: for a shot whose hand-off facts say the camera stands inside at the door looking out (``set.doorway``):
    ``DEMOTED`` (the picture kept, optional, for the door's look from inside) or ``OMITTED`` (it is known not to show
    the door: ``door_in_picture``); None for any other shot."""
    outside = (facts or {}).get("set")
    if not outside or not outside.get("doorway"):
        return None
    return DEMOTED if door_in_picture(record, outside.get("door"), choice) else OMITTED


# --- A2: blocking, not holding ------------------------------------------------------------------------------------------

BLOCKED_BY = "blocked_by"  # the facts' door key (was ``held_by``)


def block_sentence(actor: str, door: str) -> str:
    return f"{actor} keeps {door} from closing"


def blocked_clause(name: str) -> str:
    return f", blocked by {name}"


def blocking_item(holder: str, door: str) -> tuple[str, str]:
    """The keyframe check's question and correction for a door ``holder`` blocks."""
    return f"Is {holder} blocking {door} from closing?", f"redraw with {holder} blocking {door} from closing"


def unblock_sentence(actor: str, door: str) -> str:
    """Fix pass L-1: the end of a block, without hands ("lets go of" invented them)."""
    return f"{actor} stops blocking {door}"


def clip_blocking_items(door: str, now: str | None, then: str | None) -> list[tuple[str, str, str]]:
    """Fix pass M-3: the clip check's ``(question, answer, correction)`` for a door whose blocker changes in the shot:
    ``now`` blocks it at the end, ``then`` blocked it at the start."""
    out = []
    if now:
        out.append((f"At the end of the clip, is {now} blocking {door} from closing?", "yes",
                    f"regenerate; {now} keeps {door} from closing at the end of the shot"))
    if then:
        out.append((f"At the end of the clip, is {then} blocking {door} from closing?", "no",
                    f"regenerate; {then} stops blocking {door} during the shot"))
    return out


# --- A3: momentary prop states ------------------------------------------------------------------------------------------
#
# The one lexicon. Momentary signal states only (a sound, a vibration, a light, what a screen shows now). A body's state
# (``character_facts_lint``: blood, sweat, tears) lasts until it heals and is not here.
#
# Fix pass H-2 / M-2: a state is cut only where the item's own words stay whole; where that is not certain, the text is
# kept as it is and reported as unsettled (``settle_report``), never cut into a broken phrase.

_CARRY = "_carry"  # the active record's key for the carry map (``carry_map``)
_HANDS_OFF = "_hands_off"  # the active record's key: ``rc3_door_hands_off`` applies too (``applied``)
_HANDS_OFF_CACHE = "_hands_off_cache"  # D-7: the walks ``_hands_off_how`` read in this record (``hands_off_cache``)
_DIRECTION = "_direction"  # the active record's key for the primed direction (``prime``)

# English. A state word on its own; one that is a state only right after a part of the thing (a screen glowing); two-word
# states; what a screen shows; the parts of a thing that can be in a state.
STATE_WORDS = frozenset({"ringing", "vibrating", "buzzing", "beeping", "chiming", "blaring", "flashing", "blinking",
                         "flickering"})
# The same states as a sentence says them ("a phone that rings", "The phone screen flashes as the alarm rings"), as Korean
# "울리고" and "번쩍이며" are read: only right after the thing, a part of it or "that"/"which" ("two gold rings" is none).
FINITE_STATES = frozenset({"rings", "vibrates", "buzzes", "beeps", "chimes", "blares", "flashes", "blinks", "flickers"})
SOUNDERS = frozenset({"phone", "smartphone", "cellphone", "telephone", "tablet", "pager", "intercom", "clock", "doorbell", "bell",
                      "lamp", "it"})
PART_STATE_WORDS = frozenset({"lit", "glowing", "sounding"})
STATE_PAIRS = frozenset({("going", "off"), ("lit", "up"), ("lighting", "up"), ("lights", "up")})
SHOW_WORDS = frozenset({"displaying", "showing"})
SHOWN = frozenset({"alarm", "call", "notification", "notifications", "message", "messages"})
PARTS = frozenset({"screen", "screens", "display", "displays", "alarm", "alarms", "ringer", "ringers", "light", "lights",
                   "led", "leds"})
# Words that belong to a state after it ("ringing loudly", "flashing red", "an alarm on screen").
_COMPLEMENTS = frozenset({"again", "now", "nonstop", "red", "green", "blue", "white", "orange", "yellow", "amber"})
# A state whose object is part of it ("blaring a football match").
_OBJECT_STATES = frozenset({"blaring"})
# Words that start a lasting attribute after a state ("vibrating in a cracked red case"): the cut stops before them.
_STOPS = frozenset({"in", "inside", "on", "at", "with", "under", "beside", "near", "next", "by", "from", "behind", "of",
                    "against", "atop", "above", "below", "into", "while", "for", "beneath", "underneath"})
_DETERMINERS = frozenset({"a", "an", "the", "its", "his", "her", "their", "my", "your", "our", "this", "that"})
_LINKS = frozenset({"and", "with", "while", "whose", "as", "now", "that", "which", "who", "is", "are", "that's"})
# Fix pass 2 (N-2): the clause's own verb words before a state go with it ("that keeps ringing", "won't stop buzzing");
# a repeat after it too ("again and again", "on and off").
_AUX = frozenset({"keeps", "keep", "kept", "won't", "wont", "stop", "stops", "never", "still", "was", "were", "been",
                  "be", "has", "have", "had", "not", "just", "constantly", "repeatedly", "starts", "started", "begins",
                  "began", "continues", "continued"})
_REPEATS = frozenset({"again", "over", "on", "off"})
# N-3: after a shown thing or an object these start that thing's own phrase ("a call from Mom"), not the item's; after a
# plain state "for" with a time word is the state's ("ringing for the third time"). The other stops stay the item's.
_OBJECT_PREPS = frozenset({"from", "by", "for", "of", "about", "at"})
_TIME_WORDS = frozenset({"time", "times", "minute", "minutes", "second", "seconds", "hour", "hours", "ages", "long"})

# Korean (verb forms, so a noun or a longer verb never matches). A part of the thing as the subject goes with the verb
# ("화면이 깜빡이는"); a shown thing as the object goes with its verb ("알람을 표시하는"); a verb with no subject or object
# before it goes alone ("계속 울리는"). The thing itself as the subject (fix pass 2, N-1: "휴대폰이 울리는") keeps its noun
# and loses only the verb, and only when the verb ends the clause (else it is about another noun: unsettled). A trailing
# aspect (중, 있다) goes with the verb (N-4). A locative before the state ("…에서", N-4) or any other word with a particle
# before a bare verb ("종이", "마음을"): unsettled.
KO_PARTS: tuple[str, ...] = ("전화벨", "경보음", "알람", "알림", "경보", "화면", "액정", "불빛", "조명", "벨")
KO_ITEMS: tuple[str, ...] = ("스마트폰", "휴대폰", "핸드폰", "전화기", "램프", "전화", "폰")
KO_SIGNALS: tuple[str, ...] = KO_PARTS + KO_ITEMS
KO_VERB = r"(?:울리(?:는|고\s*있는|며|고|던)|진동(?:하는|하며|하고\s*있는|하고|\s*중인|\s*중)|(?:깜빡|깜박)(?:이는|거리는|이며|이고)|번쩍(?:이는|거리는|이며))"
KO_ASPECT = r"(?:\s*중(?:이다|인)?(?![가-힣])|(?<=고)\s*있(?:다|는|음)(?![가-힣]))?"
_KO_STATE = r"\s*(?:계속\s*)?" + KO_VERB + KO_ASPECT
TRANSIENT_KO: tuple[str, ...] = (
    r"(?<![가-힣])(?:" + "|".join(KO_PARTS) + r")(?:이|가)" + _KO_STATE,
    r"(?<![가-힣])(?:알람|전화|알림|메시지|부재중\s*전화)(?:을|를)\s*(?:표시하는|표시하며|띄운|띄우고\s*있는|보여\s*주는)"
    + KO_ASPECT,
    r"(?:(?<![가-힣])계속\s*)?(?<![가-힣])" + KO_VERB + KO_ASPECT,
    r"(?<![가-힣])(?P<noun>" + "|".join(KO_ITEMS) + r")(?:이|가)(?P<pred>" + _KO_STATE + ")",
)
_KO_PART, _KO_SHOWN, _KO_BARE, _KO_ITEM = (re.compile(p) for p in TRANSIENT_KO)
_KO_ARG = [_KO_PART, _KO_SHOWN, _KO_ITEM]
_KO_PARTICLE = re.compile(r"[가-힣](?:이|가|을|를|은|는|에|의|도|로|과|와|서)$")
_KO_CLAUSE_END = re.compile(r"\s*(?:[.,;:!?)\]]|$)")
_TOKEN = re.compile(r"[A-Za-z][A-Za-z'’-]*|[,;()\[\]]|[^\sA-Za-z]")
_SEPARATORS = ",;()[]"
_CLOSING = {"(": ")", "[": "]"}
_HANGUL = re.compile(r"[가-힣]")
_KO_QUOTE = re.compile(r"'(?=[가-힣])|(?<=[가-힣])'(?!s\b)")  # "나린's phone": an English possessive
# Fix pass 2 (N-1, both languages): the last word of a clause the cut changed must not be a modifier, a possessive, a
# locative or a link ("그녀의", "낡은", "Mina's", "a phone on"); otherwise the item's head noun went and the text is kept.
_KO_LOOSE = re.compile(r"(?:의|에서|에|와|과|을|를|은|는|던|이|가|중|있다|있는)$")
_LOOSE_EN = _DETERMINERS | _STOPS | _LINKS | _AUX
# Follow-up pass (R3-1): a clause with its own verb is found by shape: a relative word after the item's words, or a
# second noun phrase (a determiner or a pronoun after the item's words) before the verb. The English guard also refuses
# a changed text that ends in (or puts before "and"/"or") a modal, a pronoun, an adverb or a relative, or leaves
# "and"/"or" followed by a verb with no subject.
_RELATIVES = frozenset({"that", "which", "who"})
_PRONOUNS = frozenset({"i", "you", "he", "she", "it", "we", "they", "him", "them", "me", "us", "someone", "somebody",
                       "everyone", "nobody"})
_MODALS = frozenset({"can", "could", "will", "would", "shall", "should", "may", "might", "must"})
_VERBS = _AUX | _MODALS | {"is", "are"}
# R3-4: "a"/"an" is decided by the letters' names only for these; another capitalised word keeps its article.
_INITIALISMS = frozenset({"LED", "LCD", "USB", "SOS", "FM", "AM", "TV", "HD", "SMS", "NFC", "GPS", "CD", "DVD", "PC",
                          "SD", "MP3", "UV", "RF", "LTE", "HDMI"})
_CONDITION_SPLIT = re.compile(r"(\s*[,;]\s*|\s+and\s+)")
_CLAUSE_SPLIT = re.compile(r"[,;.:!?()\[\]—–]|\s-\s")


def _quoted(text: str, start: int) -> bool:
    """Inside a pair of quotes (a name or a sign's wording): an odd number of quote marks before ``start``."""
    before = text[:start]
    if sum(before.count(q) for q in ('"', "“", "”")) % 2 == 1 or before.count("‘") > before.count("’"):
        return True
    # fix pass 2 (N-8): an ASCII single quote next to Hangul is a quote mark, not an apostrophe
    return len(_KO_QUOTE.findall(text, 0, start + 1)) % 2 == 1


def _tokens(text: str) -> list[tuple[str, int, int]]:
    return [(m.group(0), m.start(), m.end()) for m in _TOKEN.finditer(text)]


def _word(tok: tuple[str, int, int] | None) -> str:
    return tok[0].lower() if tok and tok[0][:1].isalpha() else ""


def _protected(text: str, toks: list[tuple[str, int, int]], i: int) -> bool:
    """A trigger that is part of a name: inside quotes, or capitalised and either not the text's first word or
    followed by another capitalised word ("Ringing Bell Inn", "the Flashing Star bar")."""
    word, start, _end = toks[i]
    if _quoted(text, start):
        return True
    if not word[:1].isupper():
        return False
    after = toks[i + 1][0] if i + 1 < len(toks) else ""
    return start > 0 or after[:1].isupper()


def _state_at(toks: list[tuple[str, int, int]], i: int) -> int | None:
    """The index of the last token of a state that starts at token ``i``, or None."""
    w, nxt = _word(toks[i]), _word(toks[i + 1] if i + 1 < len(toks) else None)
    if (w, nxt) in STATE_PAIRS:
        return i + 1
    if w in STATE_WORDS:
        return i
    if w in FINITE_STATES:
        j = i - 1
        while j >= 0 and (_word(toks[j]) in _AUX or _word(toks[j]).endswith("ly")):
            j -= 1
        return i if j >= 0 and _word(toks[j]) in PARTS | SOUNDERS | {"that", "which"} else None
    if w in PART_STATE_WORDS:
        j = i - 1
        while j >= 0 and _word(toks[j]) in ("is", "are"):
            j -= 1
        return i if j >= 0 and _word(toks[j]) in PARTS else None
    if w in SHOW_WORDS:
        j = i + 1
        while j < len(toks) and _word(toks[j]) in ("a", "an", "the", "its", "new", "incoming", "missed", "text"):
            j += 1
        return j if j < len(toks) and _word(toks[j]) in SHOWN else None
    if w == "incoming" and nxt == "call":
        return i + 1
    return None


def _triggers(text: str, toks: list[tuple[str, int, int]]) -> list[tuple[int, int]]:
    out, i = [], 0
    while i < len(toks):
        end = _state_at(toks, i) if _word(toks[i]) else None
        if end is not None and not _protected(text, toks, i):
            out.append((i, end))
            i = end + 1
        else:
            i += 1
    return out


def _clause(toks: list[tuple[str, int, int]], i: int) -> tuple[int, int]:
    """Token bounds ``[lo, hi)`` of the clause holding token ``i`` (between separators)."""
    lo = i
    while lo > 0 and toks[lo - 1][0] not in _SEPARATORS:
        lo -= 1
    hi = i
    while hi < len(toks) and toks[hi][0] not in _SEPARATORS:
        hi += 1
    return lo, hi


def _content(toks: list[tuple[str, int, int]]) -> bool:
    """A word that names something: not an article, a possessive or a linking word."""
    return any(_word(t) and _word(t) not in _DETERMINERS | _LINKS for t in toks)


def _end_of_state(toks: list[tuple[str, int, int]], i: int, end: int, hi: int) -> int | None:
    """The last token of the state that starts at ``i`` (``end`` its own last token) with what belongs to it: its
    complements, its object, a further state joined by "and"; None when a word follows that is none of these and does
    not start a lasting attribute (unsure)."""
    k = end + 1
    while k < hi:
        w = _word(toks[k])
        if w in _REPEATS and k + 2 < hi and _word(toks[k + 1]) == "and" and _word(toks[k + 2]) in _REPEATS:
            end, k = k + 2, k + 3  # fix pass 2 (N-2): "again and again", "on and off"
            continue
        if w in _COMPLEMENTS or (w.endswith("ly") and len(w) > 3):
            end, k = k, k + 1
            continue
        if w == "on" and k + 1 < hi and (_word(toks[k + 1]) in ("screen", "display")
                                         or (_word(toks[k + 1]) in ("its", "the") and k + 2 < hi
                                             and _word(toks[k + 2]) in ("screen", "display"))):
            end = k + 1 if _word(toks[k + 1]) in ("screen", "display") else k + 2
            k = end + 1
            continue
        nxt = _state_at(toks, k) if w else None
        if nxt is None and w == "and" and k + 1 < hi:
            nxt2 = _state_at(toks, k + 1)
            if nxt2 is not None:
                end, k = nxt2, nxt2 + 1
                continue
        if nxt is not None:
            end, k = nxt, nxt + 1
            continue
        if _word(toks[i]) in _OBJECT_STATES and w and w not in _STOPS | {"and"}:
            while k < hi and _word(toks[k]) and _word(toks[k]) not in _STOPS | {"and"}:
                end, k = k, k + 1
            continue
        if w in _OBJECT_PREPS and (_word(toks[i]) in SHOW_WORDS | _OBJECT_STATES or w == "for" and _timed(toks, k, hi)):
            # fix pass 2 (N-3): the shown thing's or the object's own phrase, or a plain state's time, goes with it
            end, k = k, k + 1
            while k < hi and toks[k][0][:1].isalnum() and _word(toks[k]) not in _STOPS - _OBJECT_PREPS | {"and"}:
                end, k = k, k + 1
            continue
        break
    if k < hi and not (_word(toks[k]) in _STOPS or _word(toks[k]) == "and" or not _word(toks[k])):
        return None
    return end


def _timed(toks: list[tuple[str, int, int]], k: int, hi: int) -> bool:
    """A time word in the phrase that starts at token ``k`` (up to the next stop or the clause's end)."""
    k += 1
    while k < hi and _word(toks[k]) not in _STOPS | {"and"}:
        if _word(toks[k]) in _TIME_WORDS:
            return True
        k += 1
    return False


def _an(word: str) -> bool | None:
    """"an" before ``word``: a vowel; for a known initialism, a first letter whose name starts with one ("an LED");
    another capitalised word: None (the article stays as it was, follow-up pass R3-4)."""
    if word[:2].isupper():
        match = re.match(r"[A-Z0-9]+", word)
        if match is None:
            return None
        letters = match.group(0)
        if letters in _INITIALISMS:
            return letters[0] in "AEFHILMNORSX"
        return None
    return word[:1].lower() in "aeiou"


def _own_clause(toks: list[tuple[str, int, int]], lo: int, start: int, i: int, last: int, hi: int) -> bool:
    """Follow-up pass (R3-1): the state at ``i`` sits in a clause with its own verb that the cut from ``start`` to
    ``last`` would not take whole. A relative clause ("that keeps ringing") goes whole only when nothing but auxiliaries
    or modals stand between its relative word and the state, and nothing follows the state in it; a clause with
    another subject ("the phone she keeps ringing") is never cut."""
    rel = next((m for m in range(i - 1, lo - 1, -1) if _word(toks[m]) in _RELATIVES and _content(toks[lo:m])), None)
    if rel is not None:
        between = [_word(t) for t in toks[rel + 1:i]]
        return not (start <= rel and last + 1 >= hi and all(w in _VERBS for w in between))
    if not any(_word(t) in _VERBS for t in toks[start:i]):
        return False
    return any(_word(toks[m]) in _DETERMINERS | _PRONOUNS and _content(toks[lo:m]) for m in range(lo + 1, start))


def _settle_en(text: str) -> tuple[str, str | None, str | None]:
    """``(text, dropped, unsettled)``: the text without its first unprotected English state, and what went; or the
    text unchanged with the state it could not cut safely; or ``(text, None, None)``: no state."""
    toks = _tokens(text)
    found = _triggers(text, toks)
    if not found:
        return text, None, None
    i, end = found[0]
    lo, hi = _clause(toks, i)
    phrase = text[toks[i][1]:toks[end][2]]
    before = toks[i - 1] if i > lo else None
    after = toks[end + 1] if end + 1 < hi else None
    single = end == i or (_word(toks[i]), _word(toks[end])) in {("lit", "up"), ("lighting", "up")}
    if (single and _word(toks[i]) not in SHOW_WORDS | PART_STATE_WORDS - {"lit"} and after is not None
            and _word(after) and _word(after) not in _COMPLEMENTS | _STOPS | {"and"} and not _word(after).endswith("ly")
            and _word(toks[i]) != "incoming"
            and (before is None or _word(before) in _DETERMINERS or _word(before).endswith(("'s", "’s")))):
        # before its noun ("a ringing phone", "a lit up neon sign"): only the state goes; an article fits the next word
        head = text[:toks[i][1]].rstrip()
        tail = text[toks[end][2]:].lstrip()
        article = re.search(r"\b([Aa])n?$", head)
        if article:
            an = _an(tail)
            head = head[:article.start()] + (article.group(0) if an is None else article.group(1) + ("n" if an else ""))
        out = f"{head} {tail}".strip()
        return out, phrase, None
    if _word(toks[i]) in FINITE_STATES:
        told = i - 1
        while told > lo and (_word(toks[told]) in _AUX or _word(toks[told]).endswith("ly")):
            told -= 1
        if _word(toks[told]) not in ("that", "which"):  # a sentence of its own ("her phone rings"): cut, it would be broken
            return text, None, text[toks[told][1]:toks[i][2]]
    last = _end_of_state(toks, i, end, hi)
    if last is None:
        return text, None, text[toks[i][1]:toks[min(end + 1, hi - 1)][2]]
    start = i
    j = i - 1
    while j >= lo and _word(toks[j]) in _VERBS:
        j -= 1
    if j >= lo and _word(toks[j]) in PARTS:
        # a part of the thing: an attribute when "with", "whose", a possessive or the clause's start comes before it
        # ("with its screen lit"), else the thing's own noun ("the fire alarm going off"), which stays
        k = j - 1
        while k >= lo and _word(toks[k]) in ("its", "his", "her", "their", "the", "a", "an"):
            k -= 1
        possessive = _word(toks[j - 1] if j > lo else None) in ("its", "his", "her", "their")
        if (k < lo and lo > 0) or (k >= lo and _word(toks[k]) in ("with", "whose")) or possessive:
            start = k if k >= lo and _word(toks[k]) in ("with", "whose") else k + 1
        else:
            start = j + 1
    else:
        k = i - 1
        while k >= lo and _word(toks[k]) in _LINKS | _VERBS | {"a", "an"}:
            k -= 1
        start = k + 1
    if _own_clause(toks, lo, start, i, last, hi):
        return text, None, phrase
    removed_to = toks[last][2]
    if not _content(toks[lo:start]):
        # nothing of the item before the state in its clause: never in the first clause (the item's own words would go);
        # a later clause that is all state goes with its separator ("a phone, ringing"), one that goes on keeps the rest
        # ("a phone, ringing on the table"); either needs the item's words elsewhere
        if lo == 0:
            return text, None, phrase
        if last + 1 >= hi:
            if not (_content(toks[:lo]) or _content(toks[hi:])):
                return text, None, phrase
            # the clause's separator goes too, and a bracket it opened is closed with it
            cut_from = toks[lo - 1][1]
            if hi < len(toks) and toks[hi][0] == _CLOSING.get(toks[lo - 1][0]):
                removed_to = toks[hi][2]
            elif (toks[lo - 1][0] == "," and hi < len(toks) and toks[hi][0] == ","
                  and _word(toks[start]) in ("which", "that", "who")):
                removed_to = toks[hi][2]  # fix pass 2 (N-7): a relative clause between commas goes with both
            out = (text[:cut_from].rstrip() + text[removed_to:]).strip()
            return out, text[toks[start][1]:toks[last][2]], None
        if not _content(toks[:lo]):
            return text, None, phrase
    cut_from = toks[start][1]
    out = (text[:cut_from].rstrip() + " " + text[removed_to:].lstrip()).strip()
    return out, text[cut_from:toks[last][2]], None


def _tidy(text: str) -> str:
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\.\s+\.", ".", text)  # fix pass 2 (N-4): a sentence the cut emptied
    text = re.sub(r"([—–-])\s*\1", r"\1", text)  # fix pass 2 (N-7): the dash pair around a cut
    text = re.sub(r"\s+([,;.)\]])", r"\1", text)
    text = re.sub(r"\(\s*\)|\[\s*\]", "", text)
    text = re.sub(r"([(\[])\s+", r"\1", text)
    text = re.sub(r"(?:,\s*)+(?=[;.)]|$)", "", text)
    text = re.sub(r"\s*\b(?:and|with)\s*$", "", text, flags=re.IGNORECASE)
    return text.strip(" ,;")


def transient_terms(text: Any) -> list[str]:
    """Each momentary-state phrase of ``text`` (English and Korean), in order; a protected one is left out."""
    text = str(text or "")
    toks = _tokens(text)
    found = [(toks[i][1], text[toks[i][1]:toks[e][2]]) for i, e in _triggers(text, toks)]
    seen: list[tuple[int, int]] = []
    for pattern in (*_KO_ARG, _KO_BARE):
        for m in pattern.finditer(text):
            if not _quoted(text, m.start()) and not any(a <= m.start() < b for a, b in seen):
                found.append((m.start(), m.group(0)))
                seen.append(m.span())
    return [phrase.strip() for _start, phrase in sorted(found)]


def _word_before(text: str, start: int) -> str:
    return text[:start].rstrip().rsplit(maxsplit=1)[-1] if text[:start].strip() else ""


def _settle_ko(text: str) -> tuple[str, list[str], list[str]]:
    gone: list[str] = []
    unsure: list[str] = []
    out = text
    for pattern in (_KO_PART, _KO_SHOWN):
        hits = [m for m in pattern.finditer(out) if not _quoted(out, m.start())]
        unsure += [m.group(0).strip() for m in hits if _word_before(out, m.start()).endswith("에서")]
        gone += [m.group(0).strip() for m in hits]
        for m in reversed(hits):
            out = out[:m.start()] + " " + out[m.end():]
    # the thing itself as the subject (N-1): the verb goes, the noun stays, when the verb ends the clause
    hits = []
    for m in _KO_ITEM.finditer(out):
        if _quoted(out, m.start()):
            continue
        if _word_before(out, m.start()).endswith("에서") or not _KO_CLAUSE_END.match(out, m.end()):
            unsure.append(m.group(0).strip())
        else:
            hits.append(m)
    gone += [m.group("pred").strip() for m in hits]
    for m in reversed(hits):
        out = out[:m.start()] + m.group("noun") + out[m.end():]
    hits = []
    for m in _KO_BARE.finditer(out):
        if _quoted(out, m.start()):
            continue
        word_before = _word_before(out, m.start())
        if _KO_PARTICLE.search(word_before):
            unsure.append(f"{word_before} {m.group(0).strip()}")
        else:
            hits.append(m)
    if unsure:
        return text, [], list(dict.fromkeys(unsure))
    gone += [m.group(0).strip() for m in hits]
    for m in reversed(hits):
        out = out[:m.start()] + " " + out[m.end():]
    return out, gone, []


def settle_report(text: Any) -> tuple[str, list[str], list[str]]:
    """``(text, dropped, unsettled)``: the text without its momentary states and the phrases dropped, English first (a
    state after the item's noun goes with what belongs to it, up to a lasting attribute; one before the noun goes
    alone; a part of the thing in a state goes with the state only when it is an attribute, never when it is the
    thing's own noun), then Korean. When any state cannot be cut safely, or nothing would be left, the text comes back
    unchanged with nothing dropped and the unsure phrases in ``unsettled``."""
    original = str(text or "")
    out, gone = original, []
    for _ in range(8):  # each pass drops one English phrase; a description has a handful at most
        out, phrase, unsure = _settle_en(out)
        if unsure is not None:
            return original, [], [unsure.strip()]
        if phrase is None:
            break
        gone.append(phrase)
    out, ko, unsure_ko = _settle_ko(out)
    if unsure_ko:
        return original, [], unsure_ko
    gone += ko
    if not gone:
        return original, [], []
    out = _tidy(out)
    if not re.search(r"\w", out) or not _content(_tokens(out)) and not re.search(r"[가-힣]", out):
        return original, [], [original]
    if _head_lost(original, out):
        return original, [], [original]
    return out, gone, []


def _function_word(words: list[str], n: int) -> bool:
    """English: word ``n`` of ``words`` is a function word, an auxiliary, a modal, a pronoun, a relative, a possessive or
    an adverb ("-ly" not after an article: "the family" is a noun)."""
    w = words[n].lower()
    return (w in _LOOSE_EN | _MODALS | _PRONOUNS | _RELATIVES | {"or"} or w.endswith(("n't", "'s", "’s"))
            or len(w) > 3 and w.endswith("ly") and not (n > 0 and words[n - 1].lower() in _DETERMINERS))


def _loose(clause: str) -> bool:
    words = [w.strip("\"'“”‘’") for w in clause.split()]
    last = words[-1]
    if _HANGUL.search(last[-1:]):
        return bool(_KO_LOOSE.search(last))
    if _function_word(words, len(words) - 1):
        return True
    # follow-up pass (R3-1): around "and"/"or" in a changed clause
    return any(w.lower() in ("and", "or") and n > 0 and (_function_word(words, n - 1) or words[n + 1].lower() in _VERBS)
               for n, w in enumerate(words[:-1]))


def _head_lost(original: str, out: str) -> bool:
    """Fix pass 2 (N-1): a clause the cut changed ends in a modifier, a possessive, a locative or a link."""
    kept = {" ".join(c.split()) for c in _CLAUSE_SPLIT.split(original)}
    return any(_loose(c) for c in _CLAUSE_SPLIT.split(out) if c.strip() and " ".join(c.split()) not in kept)


def settle(text: Any) -> tuple[str, list[str]]:
    """``settle_report`` without what it left unsettled."""
    out, gone, _unsettled = settle_report(text)
    return out, gone


def _momentary(item: str) -> bool | None:
    """Follow-up pass (R3-2): True when ``item`` (one item of a condition) is wholly a momentary state: a state, after
    at most an article and a part of the thing, with only its own words after it and no stop ("ringing twice",
    "ringing off the hook", "screen lit up"; in Korean, one state phrase and nothing else). False: it names no state.
    None: it mixes a state with lasting words."""
    if not transient_terms(item):
        return False
    if _HANGUL.search(item):
        return True if any(p.fullmatch(item.strip()) for p in (_KO_PART, _KO_SHOWN, _KO_BARE, _KO_ITEM)) else None
    toks = _tokens(item)
    k = 0
    while k < len(toks) and _word(toks[k]) in _DETERMINERS:
        k += 1
    if k < len(toks) and _word(toks[k]) in PARTS:
        k += 1
        while k < len(toks) and _word(toks[k]) in ("is", "are"):
            k += 1
    if k >= len(toks) or _state_at(toks, k) is None or {_word(t) for t in toks[k:]} & _STOPS:
        return None
    return True


def _settle_condition(condition: str) -> tuple[str, list[str]]:
    """Fix pass 2 (N-5), follow-up pass (R3-2): ``(condition, unsettled)``. A condition is no description: it is split
    into items (commas, semicolons, "and"); an item that is wholly a momentary state goes with the separator before it
    (or after it, for the first); every other item stays as it is written. When an item mixes a lasting and a
    momentary part, the whole condition stays and that item is reported."""
    if not transient_terms(condition):
        return condition, []
    pieces = _CONDITION_SPLIT.split(condition)
    items, seps = pieces[0::2], ["", *pieces[1::2]]
    kinds = [_momentary(item) for item in items]
    mixed = [item.strip() for item, kind in zip(items, kinds) if kind is None]
    if mixed:
        return condition, mixed
    out = ""
    for item, sep, kind in zip(items, seps, kinds):
        if not kind and item.strip():
            out += (sep if out else "") + item
    return out, []


def settle_entry(entry: dict[str, Any], scene_id: Any, reader: Any = None) -> dict[str, Any]:
    """A3: ``entry`` (a stamped entry, never changed) with each prop the active carry map says the scene carried over
    its boundary (``carry_map``, with ``reader``) read without its momentary state: its description settled (``settle_report``) and an
    inherited momentary condition (the previous exit's, unchanged) dropped (fix pass M-1), only its momentary
    parts (fix pass 2, N-5: ``_settle_condition``). A condition the scene states
    itself (another than the previous exit's) that names a momentary state keeps the prop as it is. Each prop is
    recorded once per scene in the active record: what was dropped, or what could not be cut safely (``unsettled``).
    Off, or with no carry map: ``entry`` itself."""
    record = ACTIVE.get()
    carried = (carry_map(record, reader) if record is not None else {}).get(scene_id) or {}
    if not carried or not isinstance(entry.get("props"), dict):
        return entry
    out: dict[str, Any] | None = None
    for pid in sorted(carried, key=str):
        prop = entry["props"].get(pid)
        if not isinstance(prop, dict):
            continue
        condition = str(prop.get("condition") or "")
        if transient_terms(condition) and condition != carried[pid]:
            continue  # the scene states the state again itself
        text = prop.get("description")
        settled, gone, unsettled = settle_report(text) if isinstance(text, str) and text.strip() else (text, [], [])
        lasting, condition_unsure = _settle_condition(condition)
        drop_condition = lasting != condition
        if not gone and not unsettled and not drop_condition and not condition_unsure:
            continue
        entry_record: dict[str, Any] = {"sceneId": scene_id, "prop": pid, "from": text, "to": settled, "dropped": gone}
        if drop_condition:
            entry_record["condition"] = condition
            if lasting:
                entry_record["conditionTo"] = lasting
        if unsettled:
            entry_record["unsettled"] = unsettled
        if condition_unsure:
            entry_record["conditionUnsettled"] = condition_unsure
        record.setdefault(f"{scene_id}:{pid}", entry_record)
        if gone or drop_condition:
            if out is None:
                out = {**entry, "props": dict(entry["props"])}
            out["props"][pid] = {**prop, "description": settled, **({"condition": lasting} if drop_condition else {})}
    return entry if out is None else out
