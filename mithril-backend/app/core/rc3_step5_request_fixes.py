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
def applied(on: bool) -> Iterator[dict[str, Any] | None]:
    """The fixes for the block's duration when ``on`` (the record dict, reset after), else nothing (None)."""
    if not on:
        yield None
        return
    record: dict[str, Any] = {}
    token = ACTIVE.set(record)
    try:
        yield record
    finally:
        ACTIVE.reset(token)


def active() -> bool:
    return ACTIVE.get() is not None


def dropped(record: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """A3's record: ``[{sceneId, prop, from, to, dropped}]``, one per scene and prop, by scene and prop (``record``:
    a record ``applied`` gave; None: the active one)."""
    record = ACTIVE.get() if record is None else record
    return [record[k] for k in sorted(record or {})]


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
_OPENING = re.compile(r"\b(?:doors?|doorway|gates?|gateway|entrance|hatch)\b|대문|현관|문(?![가-힣])", re.IGNORECASE)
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
    return any(e.get("wall") in shown for score, e in scored if score == top)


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


# --- A3: momentary prop states ------------------------------------------------------------------------------------------
#
# The one lexicon. Momentary signal states only (a sound, a vibration, a light, what a screen shows now). A body's state
# (``character_facts_lint``: blood, sweat, tears) lasts until it heals and is not here. English triggers are matched in
# lower case or as a sentence's first word; Korean ones by verb form, so a noun (울림, "resonance") or a longer verb
# (어울리는, "that suits") never matches.

TRANSIENT_EN: tuple[str, ...] = (
    # a part of the thing in a momentary state, with or without an article ("its screen lit up", "screen flashing",
    # "the alarm going off"): the part goes with its state
    r"(?:(?:its|the|an?|his|her|their)\s+)?(?:screens?|displays?|alarms?|ringers?|lights?|LEDs?)\s+(?:is\s+|are\s+)?"
    r"(?:lit(?:\s+up)?|lighting\s+up|going\s+off|ringing|sounding|blaring|beeping|buzzing|vibrating|flashing|blinking|"
    r"flickering|glowing)",
    r"(?:displaying|showing)\s+(?:an?\s+|the\s+|its\s+|new\s+|a\s+new\s+)?(?:alarm|incoming\s+call|missed\s+call|call|"
    r"notifications?|messages?|text\s+messages?)",
    r"(?:an?\s+)?incoming\s+call",
    r"going\s+off",
    r"(?:lit|lighting|lights)\s+up",
    r"ringing|vibrating|buzzing|beeping|chiming|blaring|flashing|blinking|flickering",
)
TRANSIENT_KO: tuple[str, ...] = (
    r"(?:(?:알람|전화|알림|벨|경보|휴대폰|핸드폰|폰)(?:이|가)\s*)?(?:계속\s*)?(?<![가-힣])울리(?:는|고\s*있는|며|고|던)",
    r"(?<![가-힣])진동(?:하는|하며|하고\s*있는|하고|\s*중인|\s*중)",
    r"(?<![가-힣])(?:깜빡|깜박)(?:이는|거리는|이며|이고)",
    r"(?<![가-힣])번쩍(?:이는|거리는|이며)",
    r"(?<![가-힣])(?:알람|전화|알림|메시지|부재중\s*전화)(?:을|를)\s*(?:표시하는|표시하며|띄운|띄우고\s*있는|보여\s*주는)",
)
_EN = re.compile(r"\b(?:" + "|".join(TRANSIENT_EN) + r")\b", re.IGNORECASE)
_KO = re.compile("|".join(f"(?:{p})" for p in TRANSIENT_KO))
_SINGLE = re.compile(r"[a-z]+", re.IGNORECASE)
# What may stand before a trigger and goes with it ("…, and vibrating", "with its alarm going off", "that is ringing").
_CONNECTOR = re.compile(r"(?:\s*,)?\s*(?:\b(?:and|with|while|whose|as|that\s+is|which\s+is|that\s+are|which\s+are|"
                        r"that's|now)\b\s*)*$", re.IGNORECASE)
# A word before a one-word trigger that makes it an adjective ("a ringing phone").
_DETERMINER = re.compile(r"(?:^|\s)(?:a|an|the|its|his|her|their|my|your|our|this|that|[\w-]+'s)\s*$", re.IGNORECASE)
_SEPARATORS = ",;()"


def _quoted(text: str, start: int) -> bool:
    """Inside a pair of quotes (a name or a sign's wording): an odd number of quote marks before ``start``."""
    before = text[:start]
    return sum(before.count(q) for q in ('"', "“", "”")) % 2 == 1 or before.count("‘") > before.count("’")


def _protected(text: str, match: re.Match[str]) -> bool:
    """A trigger that is part of a name: inside quotes, or capitalised and either not the text's first word or
    followed by another capitalised word ("Ringing Bell Inn", "the Flashing Star bar")."""
    if _quoted(text, match.start()):
        return True
    if not match.group(0)[:1].isupper():
        return False
    after = text[match.end():].lstrip()
    return match.start() > 0 or after[:1].isupper()


def _first_en(text: str) -> re.Match[str] | None:
    return next((m for m in _EN.finditer(text) if not _protected(text, m)), None)


def transient_terms(text: Any) -> list[str]:
    """Each momentary-state phrase of ``text`` (English and Korean), in order; a protected one is left out."""
    text = str(text or "")
    found = [(m.start(), m.group(0)) for m in _EN.finditer(text) if not _protected(text, m)]
    found += [(m.start(), m.group(0)) for m in _KO.finditer(text) if not _quoted(text, m.start())]
    return [phrase.strip() for _start, phrase in sorted(found)]


def _clause(text: str, start: int, end: int) -> tuple[int, int]:
    """The bounds of the clause holding ``text[start:end]``: from after the separator before it to the next one."""
    left = max(text.rfind(c, 0, start) for c in _SEPARATORS) + 1
    right = min((i for i in (text.find(c, end) for c in _SEPARATORS) if i >= 0), default=len(text))
    return left, right


_NOT_A_NOUN = frozenset({"and", "with", "on", "in", "at", "by", "while", "loudly", "softly", "again", "now"})


def _settle_en(text: str) -> tuple[str, str | None]:
    """The text without its first unprotected English trigger, and what went (None: none)."""
    match = _first_en(text)
    if match is None:
        return text, None
    start, end = match.span()
    left, right = _clause(text, start, end)
    word_after = re.match(r"\s*([^\s,;().]+)", text[end:])
    adjective = (_SINGLE.fullmatch(match.group(0)) is not None and word_after is not None
                 and word_after.group(1).lower() not in _NOT_A_NOUN
                 and (not text[left:start].strip() or _DETERMINER.search(text[:start]) is not None))
    if adjective:
        # "a ringing phone" → "a phone": the one word goes, and an article before it is made to fit the next word
        before, after = text[:start].rstrip(), text[end:].lstrip()
        article = re.search(r"\b([Aa])n?$", before)
        if article:
            before = before[:article.start()] + article.group(1) + ("n" if after[:1].lower() in "aeiou" else "")
        return f"{before} {after}".strip(), match.group(0)
    connector = _CONNECTOR.search(text[left:start])
    cut = left + connector.start() if connector else start
    if not text[left:cut].strip() and left > 0:
        cut = left - 1  # the whole clause is the state: its separator goes too
        if text[cut] == "(" and text[right:right + 1] == ")":
            right += 1  # and a bracket it opened is closed with it
    out = (text[:cut].rstrip() + text[right:]).strip()
    return out, text[cut:right].strip(" ,;()")


def _tidy(text: str) -> str:
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s+([,;.)])", r"\1", text)
    text = re.sub(r"\(\s*\)", "", text)
    text = re.sub(r"\(\s+", "(", text)
    text = re.sub(r"(?:,\s*)+(?=[;.)]|$)", "", text)
    text = re.sub(r"\s*\b(?:and|with)\s*$", "", text, flags=re.IGNORECASE)
    return text.strip(" ,;")


def settle(text: Any) -> tuple[str, list[str]]:
    """``(the text without its momentary states, the phrases dropped)``: English first (a trigger after the noun cuts
    its clause; one right after an article or possessive is an adjective and only that word goes), then Korean (the
    modifier phrase before the noun goes). A text with nothing to drop, or that would be left with no word, is
    returned as it is with ``[]``."""
    original = str(text or "")
    out, gone = original, []
    for _ in range(8):  # each pass drops one English phrase; a description has a handful at most
        out, phrase = _settle_en(out)
        if phrase is None:
            break
        gone.append(phrase)
    ko = [m.group(0).strip() for m in _KO.finditer(out) if not _quoted(out, m.start())]
    if ko:
        out = _KO.sub(lambda m: m.group(0) if _quoted(out, m.start()) else " ", out)
        gone += ko
    out = _tidy(out) if gone else out
    if not gone or not re.search(r"\w", out):
        return original, []
    return out, gone


def carried(entry: dict[str, Any] | None, release: Any) -> list[str]:
    """The props of a stamped entry that were carried over a scene boundary: every prop of a scene whose release is
    not ``all`` (it inherits the previous verified exit or an episode opening), except one the owner accepted as new at
    a continuous entry (its ``p:{id}:presence`` provenance is the owner's or a demotion's)."""
    if release == "all" or not isinstance(entry, dict):
        return []
    prov = entry.get("prov") or {}
    return [pid for pid in entry.get("props") or {}
            if ((prov.get(f"p:{pid}:presence") or {}).get("provenance")) not in ("owner", "demoted")]


def settle_entry(entry: dict[str, Any], release: Any, scene_id: Any) -> dict[str, Any]:
    """A3: ``entry`` (a stamped entry, never changed) with each carried prop's description settled (``settle``),
    unless the prop's own condition at the entry names a momentary state (staging states it again for this scene);
    each settled description is recorded once per scene and prop in the active record. Off: ``entry`` itself."""
    record = ACTIVE.get()
    if record is None:
        return entry
    out: dict[str, Any] | None = None
    for pid in carried(entry, release):
        prop = entry["props"][pid]
        text = prop.get("description") if isinstance(prop, dict) else None
        if not isinstance(text, str) or not text.strip() or transient_terms(prop.get("condition")):
            continue
        settled, gone = settle(text)
        if not gone:
            continue
        if out is None:
            out = {**entry, "props": dict(entry["props"])}
        out["props"][pid] = {**prop, "description": settled}
        record.setdefault(f"{scene_id}:{pid}", {"sceneId": scene_id, "prop": pid, "from": text, "to": settled,
                                                "dropped": gone})
    return entry if out is None else out
