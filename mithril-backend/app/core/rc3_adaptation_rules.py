"""CEO Feature 1, part 1b (F1-02): the deterministic layer of the adaptation validator.

Two kinds of rule, run inside the source checks (``rc3_source_checks.check``) and only when its caller asks
(``rc4_adaptation_rules_enabled``):

- **coverage per target length**: how many of the story's events the target length has room for, against how many
  the script shows;
- **knowledge timeline**: what the script says before the source has said it, where the paragraphs' own words and
  tags show it.

Deterministic and warn-only, like the source checks:
- nothing here calls a model, reads settings, touches ``checkErrors``, or blocks approval or Direction;
- every finding names its source evidence by paragraph ID (``paragraphs``, never empty);
- precision is measured per finding code later, on authorized material only (owner decision D12).

**Coverage per target length.**
- An event is the StoryPack's (R1's), with its paragraphs read as ``rc3_source_checks`` reads them. It is ``shown``,
  ``left_out`` (an ``omit`` or ``defer`` change covers it) or ``dropped``, by the same rule as ``EVENT_DROPPED``.
- The length has room for ``capacity = floor((target + tolerance) / EVENT_MIN_SEC)`` events. ``EVENT_MIN_SEC`` is two
  of the shortest clips (an action and its reaction). It is an assumption, not a measurement.
- In a series episode the script must show ``min(events, capacity)`` events. Showing fewer is
  ``LENGTH_COVERAGE_SHORT``: a warning when an undeclared drop is among the missing ones, a note when every missing
  event is declared left out. In a trailer leaving events out is the point, so no event is required by the length.
- The PD's required moments (the fidelity contract, when one applies) are required at every length. When they need
  more time than the target has, ``LENGTH_REQUIRED_OVER_TARGET`` (a note: the criteria and the length disagree). A
  missing moment is already the contract's ``REQUIRED_MOMENT_MISSING`` and is not repeated here.

**Knowledge timeline.** A beat is early when every paragraph it cites lies more than one paragraph before the point
(``NEAR``), and no earlier beat of the script has reached that point (so a cold open does not make the rest early). A
declared reorder, deferral, merge, compression or visualisation on the beat's paragraphs or on the point makes it a
note.
- ``KNOWLEDGE_NAME_EARLY``: a line said in the scene (a dialogue beat or a ``spoken`` delivery, never a voice-over)
  says a character's name before the source reveals it. The reveal is the first paragraph that says the name inside
  quotation marks, when that line is about a name ("내 이름은 태오다"). A character first named in speech without such
  a line has no reveal: the people around them knew the name. The reveal is what the people in the story know, so it binds only them.
- ``KNOWLEDGE_MENTION_EARLY``: a beat names a character, place or item before the source first mentions it at all (an
  ID tag or a name form). A warning in a spoken beat (a voice-over included), a note in a visual one: a stage
  direction may legitimately stage something before the text names it. A voice-over is read as the narrator's voice
  and a visual beat as a stage direction: like the source's narration, both may name a character from the first
  mention, so for them a character with a name reveal is held to the first mention too.
- In every case the point is a paragraph at or before every mention of its kind, so a beat that cites a paragraph
  naming the key is never early: for a voice-over or a visual beat any mention there; for a line in the scene, the
  name said inside quotation marks there (the narration naming a character does not tell the others the name).
- ``KNOWLEDGE_LINE_EARLY``: a line the dialogue check found word for word in a paragraph the beat does not cite
  (``DIALOGUE_FROM_OTHER_PARAGRAPH``), when that paragraph comes later: a character says it before the story gets
  there.

What this cannot judge, left to the model judge (F1-05) and the PD: who knows what when the text never names it; a
character acting on a fact (rather than naming it); whether an event's importance makes its omission acceptable; the
per-work criteria and the answer key (F1-03, E9).
"""
from __future__ import annotations

import math
import re
from typing import Any

from app.core import rc3_duration
from app.core import rc3_source_checks as sc

RULES = "f1-02.2"

LENGTH_COVERAGE_SHORT = "LENGTH_COVERAGE_SHORT"
LENGTH_REQUIRED_OVER_TARGET = "LENGTH_REQUIRED_OVER_TARGET"
KNOWLEDGE_NAME_EARLY = "KNOWLEDGE_NAME_EARLY"
KNOWLEDGE_MENTION_EARLY = "KNOWLEDGE_MENTION_EARLY"
KNOWLEDGE_LINE_EARLY = "KNOWLEDGE_LINE_EARLY"
CODES = (
    LENGTH_COVERAGE_SHORT, LENGTH_REQUIRED_OVER_TARGET, KNOWLEDGE_NAME_EARLY, KNOWLEDGE_MENTION_EARLY,
    KNOWLEDGE_LINE_EARLY,
)

SHOWN, LEFT_OUT, DROPPED = "shown", "left_out", "dropped"
EVENT_MIN_SEC = 2 * rc3_duration.RENDER_MIN  # an action and its reaction, each the shortest clip
NEAR = 1  # a beat citing the paragraph right before a point may carry it: a line and its narration travel together
_NAME_WORDS = re.compile(r"이름|성함|\bnam(?:e|es|ed)\b|\bcalled\b", re.I)
_KNOWN_KINDS = frozenset({"CHARACTER", "LOCATION", "ITEM"})
_VOICEOVER = "voiceover"
_SPOKEN_DELIVERY = frozenset({"spoken", _VOICEOVER})


def _target(brief: Any) -> float | None:
    value = brief.get("target_duration_sec") if isinstance(brief, dict) else None
    return float(value) if rc3_duration._valid_target(value) else None


def _sorted(refs: Any, position: dict[str, int]) -> list[str]:
    return sorted(dict.fromkeys(p for p in refs if p in position), key=position.__getitem__)


# --- coverage per target length --------------------------------------------------------------------------------------


def event_status(
    script: dict[str, Any], story_pack: dict[str, Any], position: dict[str, int], events_at: dict[str, list[str]]
) -> list[dict[str, Any]]:
    """Each R1 event once, in StoryPack order: ``{eventId, status, paragraphs}``.

    The rule is ``rc3_source_checks._coverage``'s: shown when a beat cites one of its paragraphs, or a beat that names
    it in ``event_refs`` cites one next to them; else left out when an ``omit`` or ``defer`` change covers it; else
    dropped. Events at the ending count too (the source checks report those as ``ENDING_LEFT_OUT``). An event without
    a known paragraph is not counted (``STORY_UNKNOWN_SOURCE``).
    """
    beats = [b for _, b in sc._beats(script)]
    cited = {p for b in beats for p in sc._strs(b.get("source_refs")) if p in position}
    changes = sc._changes(script, events_at)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for event in sc._records(story_pack.get("events")):
        eid = str(event.get("event_id"))
        refs = _sorted(events_at.get(eid, []), position)
        if eid in seen or not refs:
            continue
        seen.add(eid)
        lo, hi = position[refs[0]], position[refs[-1]]
        linked = [b for b in beats if eid in sc._strs(b.get("event_refs"))]
        if set(refs) & cited or any(
            lo - 1 <= position[p] <= hi + 1 for b in linked for p in sc._strs(b.get("source_refs")) if p in position
        ):
            status = SHOWN
        elif any(ch.op in sc._NOT_HERE_OPS and set(refs) & set(ch.refs) for ch in changes):
            status = LEFT_OUT
        else:
            status = DROPPED
        out.append({"eventId": eid, "status": status, "paragraphs": refs})
    return out


def _moments(contract: Any, position: dict[str, int], cited: set[str]) -> list[dict[str, Any]]:
    """The PD's required moments with known paragraphs: ``{momentId, shown, paragraphs}`` (the contract's own rule)."""
    if not isinstance(contract, dict):
        return []
    out = []
    for moment in sc._records(contract.get("requiredMoments")):
        refs = _sorted(sc._strs(moment.get("sourceRefs")), position)
        if refs:
            out.append({"momentId": str(moment.get("momentId")), "shown": bool(cited & set(refs)), "paragraphs": refs})
    return out


def coverage(
    script: dict[str, Any],
    story_pack: dict[str, Any],
    position: dict[str, int],
    events_at: dict[str, list[str]],
    purpose: str,
    brief: Any,
    contract: Any,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The length findings and the coverage record (``targetSec``, ``capacity``, the events and moments)."""
    target = _target(brief)
    events = event_status(script, story_pack, position, events_at)
    cited = {p for _, b in sc._beats(script) for p in sc._strs(b.get("source_refs")) if p in position}
    moments = _moments(contract, position, cited)
    record: dict[str, Any] = {"targetSec": target, "eventMinSec": EVENT_MIN_SEC, "events": events, "moments": moments}
    if target is None:
        return [], {**record, "capacity": None, "skipped": "no_target"}
    capacity = math.floor((target + rc3_duration.tolerance(target)) / EVENT_MIN_SEC)
    record["capacity"] = capacity
    out: list[dict[str, Any]] = []
    missing = [e for e in events if e["status"] != SHOWN]
    required = 0 if purpose == sc.TRAILER else min(len(events), capacity)
    record["requiredShown"] = required
    if len(events) - len(missing) < required:
        dropped = [e for e in missing if e["status"] == DROPPED]
        left_out = [e for e in missing if e["status"] == LEFT_OUT]
        out.append(sc._finding(
            LENGTH_COVERAGE_SHORT, sc.WARN if dropped else sc.INFO, sc.SCRIPT, "length",
            paragraphs=_sorted([p for e in missing for p in e["paragraphs"]], position),
            targetSec=target, capacity=capacity, events=len(events), shown=len(events) - len(missing),
            requiredShown=required, dropped=[e["eventId"] for e in dropped], leftOut=[e["eventId"] for e in left_out],
        ))
    if moments and len(moments) * EVENT_MIN_SEC > target + rc3_duration.tolerance(target):
        out.append(sc._finding(
            LENGTH_REQUIRED_OVER_TARGET, sc.INFO, sc.SCRIPT, "length",
            paragraphs=_sorted([p for m in moments for p in m["paragraphs"]], position),
            targetSec=target, moments=[m["momentId"] for m in moments], neededSec=len(moments) * EVENT_MIN_SEC,
        ))
    return out, record


# --- knowledge timeline ----------------------------------------------------------------------------------------------


def knowledge_points(
    paragraphs: list[dict[str, str]],
    index: dict[str, list[Any]],
    named: list[Any],
    by_id: dict[str, Any],
) -> tuple[dict[str, str], dict[str, str]]:
    """``(name reveals, first mentions)``, each ``{name: paragraph}``.

    - First mention: the first paragraph with any mention of a character, place or item (an ID tag or a name form).
    - Name reveal: a character's first paragraph that says the name inside quotation marks, when a spoken part of it
      that names them is about a name ("이름", "성함"). Text inside quotation marks is never tagged, so the name form is
      there to be read.
    """
    kinds = {item.key: sc._type_of(item) for item in named}
    first: dict[str, str] = {}
    spoken: dict[str, str] = {}
    for paragraph in paragraphs:
        pid = paragraph["id"]
        for m in index.get(pid, []):
            if kinds.get(m.key) in _KNOWN_KINDS:
                first.setdefault(m.key, pid)
                if m.quoted and m.vid is None and kinds[m.key] == "CHARACTER":
                    spoken.setdefault(m.key, pid)
    text_of = {p["id"]: p.get("text") or "" for p in paragraphs}
    reveals = {
        key: pid for key, pid in spoken.items()
        if any(
            _NAME_WORDS.search(sentence) and any(m.key == key for m in sc._mentions(sentence, named, by_id))
            for part in sc._speech(text_of[pid])
            for sentence in sc._sentences(part)
        )
    }
    return reveals, first


def _is_spoken(beat: dict[str, Any]) -> bool:
    return beat.get("kind") == "dialogue" or beat.get("delivery") in _SPOKEN_DELIVERY


def knowledge(
    script: dict[str, Any],
    paragraphs: list[dict[str, str]],
    index: dict[str, list[Any]],
    named: list[Any],
    by_id: dict[str, Any],
    events_at: dict[str, list[str]],
    findings: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The knowledge findings and their record (the name reveals and first mentions used)."""
    order = [p["id"] for p in paragraphs]
    position = {pid: i for i, pid in enumerate(order)}
    reveals, first = knowledge_points(paragraphs, index, named, by_id)
    moving = [ch for ch in sc._changes(script, events_at) if ch.op in sc._MOVING_OPS]
    ids_of = {item.key: set(item.ids) for item in named}
    out: list[dict[str, Any]] = []
    reached_before: dict[str, int] = {}
    reached = -1  # the furthest paragraph an earlier beat cites

    def declared(refs: list[str], point: str) -> list[dict[str, str]]:
        return [{"operation": ch.op, "reason": sc._clip(ch.reason)} for ch in moving
                if point in ch.refs or set(refs) & set(ch.refs)]

    for _, beat in sc._beats(script):
        bid = str(beat.get("beat_id"))
        refs = _sorted(sc._strs(beat.get("source_refs")), position)
        reached_before.setdefault(bid, reached)
        if not refs:
            continue
        top = position[refs[-1]]
        spoken = _is_spoken(beat)
        in_scene = spoken and beat.get("delivery") != _VOICEOVER  # said by someone in the story, not the narrator
        actors = sc._strs(beat.get("actor_refs"))
        keys = sorted({m.key for m in sc._mentions(str(beat.get("text") or ""), named, by_id)})
        for key in keys:
            if key in reveals and in_scene:
                code, point = KNOWLEDGE_NAME_EARLY, reveals[key]
            elif key in first:
                code, point = KNOWLEDGE_MENTION_EARLY, first[key]
            else:
                continue
            at = position[point]
            if top >= at - NEAR or reached >= at:
                continue
            excuse = declared(refs, point)
            out.append(sc._finding(
                code, sc.WARN if spoken and not excuse else sc.INFO, sc.SCRIPT, bid, beats=[bid], paragraphs=[point], name=key,
                cited=refs, spoken=spoken, bySelf=bool(set(actors) & ids_of.get(key, set())), declared=excuse,
            ))
        reached = max(reached, top)

    for f in findings:
        if f.get("code") != "DIALOGUE_FROM_OTHER_PARAGRAPH":
            continue
        bid = str(f.get("subject"))
        cited = _sorted(sc._strs(f["detail"].get("cited")), position)
        if not cited or bid not in reached_before:
            continue
        top = position[cited[-1]]
        lines = [x for x in f["detail"].get("lines") or []
                 if isinstance(x, dict) and x.get("paragraph") in position
                 and position[x["paragraph"]] > top + NEAR and reached_before[bid] < position[x["paragraph"]]]
        if not lines:
            continue
        points = _sorted([x["paragraph"] for x in lines], position)
        excuse = [d for p in points for d in declared(cited, p)]
        out.append(sc._finding(
            KNOWLEDGE_LINE_EARLY, sc.INFO if excuse else sc.WARN, sc.SCRIPT, bid, beats=[bid], paragraphs=points,
            cited=cited, lines=[{"line": x.get("line"), "paragraph": x["paragraph"]} for x in lines],
            declared=list({(d["operation"], d["reason"]): d for d in excuse}.values()),
        ))
    return out, {"nameReveals": reveals, "firstMentions": first}


# --- entry point (called by rc3_source_checks.check) -------------------------------------------------------------------


def check(
    *,
    script: dict[str, Any],
    story_pack: dict[str, Any],
    paragraphs: list[dict[str, str]],
    index: dict[str, list[Any]],
    named: list[Any],
    by_id: dict[str, Any],
    events_at: dict[str, list[str]],
    purpose: str,
    brief: Any,
    contract: Any,
    findings: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The F1-02 findings and the run's ``adaptation`` record. ``findings`` are the source checks' own, read only."""
    position = {p["id"]: i for i, p in enumerate(paragraphs)}
    found, covered = coverage(script, story_pack, position, events_at, purpose, brief, contract)
    more, known = knowledge(script, paragraphs, index, named, by_id, events_at, findings)
    return found + more, {"rules": RULES, "coverage": covered, "knowledge": known}
