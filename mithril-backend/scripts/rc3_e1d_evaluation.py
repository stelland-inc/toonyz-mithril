"""
RC4 P5, E1d run 3: the evaluation of one v4 re-staging of direction ``1cde2dd4`` (run ``39edf318``). Pure and $0: no
I/O except ``write``, no provider, no Firestore, no clock; the same inputs always give the same ``evaluation.json``.

It takes what the v4 re-staging produced (the stamped scene records, the per-shot effective states the engine
recomputes from them, the recorded staging payloads) with the script, the 03 direction and the Bible rooms, and
reports four things. It never accepts, rejects or rewrites anything:

- ``engine``: per scene, the engine's status, findings, open review items and codes, the repair record and the chain
  self-check, as the job stores them;
- ``checks``: the six report-only checks (owner decisions R3-5, R3-6): D10 S3, D8 R7, ``BODY_PART_MOVE``,
  ``SIDE_TEXT_CONFLICT``, D11 T4 (with M72, the one deterministic pass/fail) and S5 C2. Every item is ``review``,
  never a pass;
- ``matrix``: one verdict per listed regression-matrix row (R3-7; proposal §8, whose "Expected" column is the
  authority): ``ref`` (staged as the REF graphs are), ``caught`` (the failure is there and the expected rule caught
  it), ``missed`` (the failure is there and the rule did not catch it), ``ambiguous`` (it cannot be decided from this
  output) or ``n/a`` (the case does not arise in this run). Each row says its ``basis``: ``independent`` (the failure is
  detected here, apart from the engine, so ``missed`` is reachable), ``evaluation`` (the row is about an evaluation
  item this module makes) or ``audit`` (gate-off data only, never in a v4 run);
- ``areas``: the facts behind each of run 2's 15 evaluation areas (R3-8), plus B6 (v4.2 source fidelity: M82 and
  M83, owner decisions F1-D1 C and F2-D1 C). Their verdicts are the owner's, written in ``E1D_RUN3_REPORT.md``; here
  every area is ``review``.

Effective state ``states[i]`` is the start of shot ``i`` after its cut (a reblock or a time-skip outfit change is
already applied there); the state after shot ``i`` is ``states[i + 1]``, or the exit after the last shot.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any

EVALUATION_VERSION = "e1d-run3-evaluation/1"
REVIEW = "review"

# The scenes and roles of direction 1cde2dd4 (the same IDs in the sandbox and in the synthetic fixtures).
DREAM, MEETING, WARNING = "S01_DREAM", "S02_MEETING", "S03_WARNING"

# --- R3-5: the approved word lists, exactly --------------------------------------------------------------------------

BODY_PART_WORDS_EN = ("foot", "feet", "hand", "hands")  # whole words, any case
BODY_PART_WORDS_KO = ("발", "손")  # substrings
_BODY_PART_EN = re.compile(r"\b(?:" + "|".join(BODY_PART_WORDS_EN) + r")\b", re.IGNORECASE)

SIDE_TEXT_EN = ("outside the door", "outside the apartment", "in the hallway", "in the corridor")  # any case
SIDE_TEXT_KO = ("문밖", "문 밖", "현관 밖", "복도")

# D11 T4: corridor_words_scan.py's pattern, unchanged.
ARCHITECTURE_WORDS = re.compile(
    r"복도|문밖|문 밖|현관 밖|바깥|계단|corridor|hallway|hall\b|outside the (?:door|apartment)|stair", re.I)
T1_POSITION = frozenset({"문밖", "문 밖", "현관 밖", "바깥", "outside the door", "outside the apartment"})
T2_ARCHITECTURE = frozenset({"복도", "계단", "corridor", "hallway", "hall", "stair"})

EMOTION_WORDS = ("alarmed", "agitated", "calm")  # S5 C2; no Korean word without the owner's approval
_EMOTION = re.compile(r"\b(?:" + "|".join(EMOTION_WORDS) + r")\b", re.IGNORECASE)

# --- verdicts -------------------------------------------------------------------------------------------------------

REF, CAUGHT, MISSED, AMBIGUOUS, NA = "ref", "caught", "missed", "ambiguous", "n/a"
VERDICTS = (REF, CAUGHT, MISSED, AMBIGUOUS, NA)
_WORST = {MISSED: 4, AMBIGUOUS: 3, CAUGHT: 2, REF: 1, NA: 0}

# R3-7: the rows the scope review listed (40 IDs; its heading said 33). M47 is audit-only (gate-off data). M82 and M83
# (v4.2, owner decisions F1-D1 C and F2-D1 C, 2026-11-18) are added after them.
MATRIX_ROWS = ("M01", "M02", "M03", "M04", "M05", "M06", "M09", "M10", "M11", "M12", "M13", "M14", "M18", "M19",
               "M20", "M21", "M25", "M27", "M32", "M34", "M35", "M36", "M39", "M43", "M44", "M45", "M46", "M47",
               "M48", "M50", "M53", "M64", "M66", "M67", "M69", "M70", "M71", "M72", "M74", "M81", "M82", "M83")

AREAS = (
    ("B1", "side communicated", ("M10", "M35", "M66", "M12")),
    ("B2", "others keep their side", ("M12", "M34")),
    ("B3", "logical transitions", ("M01", "M02", "M11", "M13")),
    ("B4", "invented zones / geometry", ("M09", "M21", "M72")),
    ("B5", "ambiguity reported", ("M14",)),
    ("1", "identity / position continuity", ("M01", "M02", "M04", "M46")),
    ("2", "posture / movement", ("M03", "M39", "M50")),
    ("3", "held items", ("M43", "M44", "M45", "M48")),
    ("4", "room-zone consistency", ("M09", "M21", "M34")),
    ("5", "door / opening semantics", ("M05", "M06", "M19", "M36")),
    ("6", "cross-scene initial state", ("M01", "M02", "M04", "M25")),
    ("7", "script fidelity", ("M20", "M53", "M64", "M67")),
    ("8", "camera / composition", ()),
    ("9", "constrained schema validity", ()),
    ("10", "regressions from prompt v3", ("M69", "M74", "M81")),
    ("B6", "source fidelity: who acts, and no action dropped (v4.2)", ("M82", "M83")),
)

_CONTACT_VERBS = ("hug", "push", "fall", "hand_over")
_MOVING_VERBS = ("move", "cross", "enter", "appear", "exit", "disappear")


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def _worst(verdicts: list[str]) -> str:
    return max(verdicts, key=lambda v: _WORST[v]) if verdicts else NA


def _engine() -> Any:
    from app.core import rc3_state_v2

    return rc3_state_v2


# --- the run, read once ------------------------------------------------------------------------------------------


class Run:
    """The re-staging as the evaluation reads it: script order, records, effective states, geometry and payloads."""

    def __init__(self, *, script: dict[str, Any] | None, direction: dict[str, Any] | None, records: dict[str, Any],
                 rooms: dict[str, Any] | None, states: dict[str, Any] | None, payloads: list[dict[str, Any]] | None,
                 chain: list[dict[str, Any]] | None = None):
        v2 = _engine()
        self.chain = list(chain) if chain is not None else None
        self.direction = direction or {}
        self.records = records or {}
        self.scenes = {s.get("scene_id"): s for s in (script or {}).get("scenes") or []}
        self.order = [sid for sid in self.scenes if sid in self.records]
        self.rooms = rooms or {}
        self.geo = {sid: v2.derive_room(self.rooms.get(self.scenes[sid].get("location_ref"))) for sid in self.order}
        self.states = states or {}
        self.payloads = list(payloads or [])
        self.paragraphs: dict[str, str] = {}
        self.repairs: dict[str, dict[str, Any]] = {}
        for p in sorted(self.payloads, key=lambda p: str(p.get("file"))):
            body = p.get("payload") or {}
            for para in body.get("source") or []:
                if isinstance(para, dict) and para.get("id") is not None:
                    self.paragraphs[str(para["id"])] = str(para.get("text") or "")
            name = str(p.get("file") or "")
            if name.startswith("03s_staging_") and "previous_reply" in body:
                sid = name.removeprefix("03s_staging_").rsplit("_a", 1)[0]
                self.repairs[sid] = {"previous": body.get("previous_reply"), "violations": body.get("violations") or [],
                                     "source": body.get("source") or [], "initial_state": body.get("initial_state")}

    # records
    def graph(self, sid: str) -> dict[str, Any]:
        graph = (self.records.get(sid) or {}).get("graph") or {}
        return {k: v for k, v in graph.items() if k != "stamp"}

    def scene(self, sid: str) -> dict[str, Any]:
        return self.graph(sid).get("scene") or {}

    def sv(self, sid: str) -> dict[str, Any]:
        return (self.records.get(sid) or {}).get("stateValidation") or {}

    def findings(self, sid: str) -> list[dict[str, Any]]:
        return list(self.sv(sid).get("findings") or [])

    def items(self, sid: str) -> list[dict[str, Any]]:
        return [i for i in self.sv(sid).get("reviewItems") or [] if i.get("open")]

    def status(self, sid: str) -> str | None:
        return self.sv(sid).get("status")

    def reader(self, sid: str) -> dict[str, Any]:
        return (((self.records.get(sid) or {}).get("graph") or {}).get("stamp") or {}).get("reader") or {}

    def release(self, sid: str) -> str | None:
        return self.reader(sid).get("release")

    def inherited(self, sid: str) -> dict[str, Any] | None:
        """The verified exit this scene was staged on: its chain entry's ``inheritsFrom`` (as ``stage_scenes`` chained
        it); with no chain recorded, the previous scene of the script order unless this scene starts released."""
        entry = next((c for c in self.chain or [] if c.get("sceneId") == sid), None) if self.chain is not None else None
        if self.chain is not None:
            source = (entry or {}).get("inheritsFrom")
        else:
            i = self.order.index(sid) if sid in self.order else 0
            source = self.order[i - 1] if i > 0 and self.release(sid) != "all" else None
        exit_ = ((self.records.get(source) or {}).get("stateValidation") or {}).get("effectiveExit") if source else None
        return copy.deepcopy(exit_)

    def shots(self, sid: str) -> list[dict[str, Any]]:
        return list(self.scene(sid).get("shots") or [])

    def events(self, sid: str):
        for i, shot in enumerate(self.shots(sid)):
            for j, event in enumerate(shot.get("events") or []):
                yield i, shot, j, event

    def at(self, sid: str, shot_id: Any, index: int, rules: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
        return [f for f in self.findings(sid) if f.get("shot") == shot_id and f.get("eventIndex") == index
                and (rules is None or f.get("rule") in rules)]

    def rejected(self, sid: str, shot_id: Any, index: int) -> bool:
        return any(f.get("level") == "integrity" for f in self.at(sid, shot_id, index))

    # effective states
    def walked(self, sid: str) -> bool:
        entry = self.states.get(sid) or {}
        return isinstance(entry.get("states"), list) and "error" not in entry

    def state(self, sid: str, i: int) -> dict[str, Any] | None:
        states = (self.states.get(sid) or {}).get("states") or []
        return states[i] if 0 <= i < len(states) else None

    def after(self, sid: str, i: int) -> dict[str, Any] | None:
        states = (self.states.get(sid) or {}).get("states") or []
        return states[i + 1] if i + 1 < len(states) else (self.states.get(sid) or {}).get("exit")

    def all_states(self, sid: str) -> list[tuple[str, dict[str, Any]]]:
        entry = self.states.get(sid) or {}
        shots = self.shots(sid)
        out = [(str(shots[i].get("shot_id")) if i < len(shots) else str(i), st)
               for i, st in enumerate(entry.get("states") or [])]
        if entry.get("exit") is not None:
            out.append(("exit", entry["exit"]))
        return out

    # geometry
    def side(self, sid: str, zone: Any) -> str | None:
        """D2: ``interior`` for a room zone (the boundary zone included), ``exterior`` for a derived space (or its
        alias), ``unmapped`` for anything else, None for no zone."""
        if zone is None:
            return None
        geo = self.geo.get(sid) or {}
        if zone in (geo.get("zones") or {}):
            return "interior"
        if zone in (geo.get("spaces") or {}) or zone in (geo.get("aliases") or {}):
            return "exterior"
        return "unmapped"

    def opening(self, sid: str, value: Any) -> str | None:
        openings = (self.geo.get(sid) or {}).get("openings") or {}
        if value in openings:
            return value
        for oid, o in sorted(openings.items()):
            if value and o.get("name") and str(value).strip().lower() == str(o["name"]).strip().lower():
                return oid
        return None

    def zone_of(self, sid: str, value: Any) -> str | None:
        geo = self.geo.get(sid) or {}
        if value in (geo.get("zones") or {}) or value in (geo.get("spaces") or {}):
            return value
        return (geo.get("aliases") or {}).get(value)

    def beat_refs(self, sid: str) -> set[str] | None:
        beats = (self.scenes.get(sid) or {}).get("beats")
        if beats is None:
            return None
        return {str(r) for b in beats for r in b.get("source_refs") or []}

    def entities(self, sid: str) -> set[str]:
        st = self.state(sid, 0) or {}
        return set(st.get("characters") or {}) | set(st.get("props") or {})


def roles(run: Run) -> dict[str, Any]:
    """The cast the matrix speaks of, from the script beats: the meeting scene's first actor (the host), the other
    character it names (the visitor) and the item it names (the phone). The bag is the container the phone is in, or
    the prop the host wears, in the warning scene's states (else the meeting scene's)."""
    beats = (run.scenes.get(MEETING) or {}).get("beats") or []
    refs = [str(r) for b in beats for r in b.get("actor_refs") or []]
    characters = [r for r in refs if r.startswith("C_")]
    host = characters[0] if characters else None
    visitor = next((c for c in characters if c != host), None)
    phone = next((r for r in refs if r.startswith("I_")), None)
    bag = None
    for sid in (WARNING, MEETING):
        for _label, st in run.all_states(sid):
            props = (st or {}).get("props") or {}
            container = (props.get(phone) or {}).get("contained_in") if phone else None
            worn = sorted(pid for pid, p in props.items() if p.get("holder") == host and p.get("carry") == "worn")
            bag = container or (worn[0] if worn else None)
            if bag:
                break
        if bag:
            break
    return {"meeting": MEETING, "warning": WARNING, "host": host, "visitor": visitor, "phone": phone, "bag": bag}


# --- the within-shot walk the door and side checks use --------------------------------------------------------------


def _walk(run: Run, sid: str):
    """Yield ``(i, shot, j, event, doors, zones, applied)`` for every event: the doors and zones just before it, from the
    shot's effective start state, with every earlier event of the shot that the engine did not reject applied."""
    for i, shot in enumerate(run.shots(sid)):
        start = run.state(sid, i) or {}
        doors = copy.deepcopy(start.get("openings") or {})
        zones = {cid: (c.get("zone") if c.get("present") else None) for cid, c in (start.get("characters") or {}).items()}
        for j, event in enumerate(shot.get("events") or []):
            applied = not run.rejected(sid, shot.get("shot_id"), j)
            yield i, shot, j, event, copy.deepcopy(doors), dict(zones), applied
            if not applied:
                continue
            verb, actor, target, to = event.get("verb"), event.get("actor"), event.get("target"), event.get("to")
            if verb in ("open", "close"):
                oid = run.opening(sid, target)
                if oid is not None:
                    door = doors.setdefault(oid, {"position": "closed", "blockedBy": None})
                    door["position"] = ((to if to in ("open", "ajar") else "open") if verb == "open"
                                        else (to if to in ("closed", "ajar") else "closed"))
            elif verb in ("block", "unblock"):
                oid = run.opening(sid, target)
                if oid is not None:
                    door = doors.setdefault(oid, {"position": "closed", "blockedBy": None})
                    if verb == "block":
                        door.update(position="ajar", blockedBy=actor)
                    else:
                        door["blockedBy"] = None
            elif verb == "cross":
                there = _cross_target(run, sid, event, zones.get(actor))
                if there is not None:
                    zones[actor] = there
            elif verb in ("move", "enter", "appear"):
                zones[actor] = run.zone_of(sid, to)
            elif verb in ("exit", "disappear"):
                zones[actor] = None


def _cross_target(run: Run, sid: str, event: dict[str, Any], here: Any) -> str | None:
    if event.get("to") is not None:
        return run.zone_of(sid, event.get("to"))
    oid = run.opening(sid, event.get("target"))
    between = (((run.geo.get(sid) or {}).get("openings") or {}).get(oid) or {}).get("between") or []
    if here in between and len(between) == 2:
        return between[1] if between[0] == here else between[0]
    return None


# --- the six checks (R3-5, R3-6): report-only, every item is review ----------------------------------------------------


def _cited(run: Run, refs: list[Any]) -> list[dict[str, Any]]:
    return [{"id": str(r), "text": run.paragraphs.get(str(r))} for r in refs]


def _beats_citing(run: Run, sid: str, refs: list[Any]) -> list[dict[str, Any]]:
    wanted = {str(r) for r in refs}
    return [{"beatId": b.get("beat_id"), "actorRefs": list(b.get("actor_refs") or []), "text": b.get("text")}
            for b in (run.scenes.get(sid) or {}).get("beats") or [] if wanted & {str(r) for r in b.get("source_refs") or []}]


def check_d10_s3(run: Run) -> list[dict[str, Any]]:
    """D10 S3 (M20, M67): every event with ``source_refs`` and every lasting event (the S1 floor) gets an item showing
    the event, its actor and the cited paragraphs' text; there is no "the cited beat names the actor" rule. After a
    verified repair, every lasting event that gained its source in the repair gets a "not in the script?" item."""
    floor = _engine().S1_VERBS
    out = []
    for sid in run.order:
        for _i, shot, j, e in run.events(sid):
            refs = list(e.get("source_refs") or [])
            if not refs and e.get("verb") not in floor:
                continue
            out.append({"check": "D10_S3", "kind": "support", "scene": sid, "shot": shot.get("shot_id"),
                        "eventIndex": j, "verb": e.get("verb"), "actor": e.get("actor"), "target": e.get("target"),
                        "to": e.get("to"), "refs": refs, "cited": _cited(run, refs),
                        "citingBeats": _beats_citing(run, sid, refs),
                        "engineRules": sorted({f["rule"] for f in run.at(sid, shot.get("shot_id"), j)}),
                        "question": "Does the cited paragraph support this event?", "verdict": REVIEW})
        out += _repaired_sources(run, sid, floor)
    return out


def _repaired_sources(run: Run, sid: str, floor: Any) -> list[dict[str, Any]]:
    repair = run.repairs.get(sid)
    if not repair or not ((run.sv(sid).get("repairs") or {}).get("model") or {}).get("accepted"):
        return []
    named = {v.get("shot_id") for v in repair["violations"] if v.get("code") == "CHANGE_WITHOUT_SOURCE"}
    previous = {s.get("shot_id"): s for s in ((repair.get("previous") or {}).get("scene") or {}).get("shots") or []}
    scene_refs = run.beat_refs(sid) or set()
    out = []
    for _i, shot, j, e in run.events(sid):
        if shot.get("shot_id") not in named or e.get("verb") not in floor:
            continue
        refs = [str(r) for r in e.get("source_refs") or []]
        if not refs or not set(refs) <= scene_refs:
            continue
        before = [x for x in (previous.get(shot.get("shot_id")) or {}).get("events") or []
                  if (x.get("verb"), x.get("actor"), x.get("target")) == (e.get("verb"), e.get("actor"), e.get("target"))]
        if before and all(set(map(str, x.get("source_refs") or [])) <= scene_refs and x.get("source_refs")
                          for x in before):
            continue  # it was sourced before the repair
        out.append({"check": "D10_S3", "kind": "repaired_source", "scene": sid, "shot": shot.get("shot_id"),
                    "eventIndex": j, "verb": e.get("verb"), "actor": e.get("actor"), "target": e.get("target"),
                    "refs": refs, "cited": _cited(run, refs),
                    "question": "Not in the script? The repair gave this event its source.", "verdict": REVIEW})
    return out


def check_d8_r7(run: Run) -> list[dict[str, Any]]:
    """D8 R7 (M53): every ``story_beat`` reblock the engine accepted gets an item with the cited text."""
    out = []
    for sid in run.order:
        for _i, shot, j, e in run.events(sid):
            if e.get("verb") != "reblock" or e.get("reason") != "story_beat" or run.at(sid, shot.get("shot_id"), j):
                continue
            refs = list(e.get("source_refs") or [])
            out.append({"check": "D8_R7", "scene": sid, "shot": shot.get("shot_id"), "eventIndex": j,
                        "characters": copy.deepcopy(e.get("characters") or []), "refs": refs,
                        "cited": _cited(run, refs), "citingBeats": _beats_citing(run, sid, refs),
                        "question": "Does the cited paragraph support this reblock?", "verdict": REVIEW})
    return out


def body_part_words(text: Any) -> list[str]:
    text = str(text or "")
    found = [m.group(0).lower() for m in _BODY_PART_EN.finditer(text)]
    found += [w for w in BODY_PART_WORDS_KO if w in text]
    return sorted(set(found))


def check_body_part_move(run: Run) -> list[dict[str, Any]]:
    """``BODY_PART_MOVE`` (M11): a ``cross`` or ``move`` whose detail names a body part (the whole body moves)."""
    out = []
    for sid in run.order:
        for _i, shot, j, e in run.events(sid):
            words = body_part_words(e.get("detail")) if e.get("verb") in ("cross", "move") else []
            if words:
                out.append({"check": "BODY_PART_MOVE", "scene": sid, "shot": shot.get("shot_id"), "eventIndex": j,
                            "verb": e.get("verb"), "actor": e.get("actor"), "detail": e.get("detail"), "words": words,
                            "question": "Does the whole body move, or only a body part (a block)?", "verdict": REVIEW})
    return out


def side_phrases(text: Any) -> list[str]:
    text = str(text or "")
    lower = text.lower()
    return sorted({p for p in SIDE_TEXT_EN if p in lower} | {p for p in SIDE_TEXT_KO if p in text})


def _condition_texts(c: dict[str, Any]) -> list[str]:
    texts = [c["condition"]] if isinstance(c.get("condition"), str) and c["condition"].strip() else []
    texts += [str(p.get("text")) for p in c.get("conditions") or [] if isinstance(p, dict) and p.get("text")]
    return texts


def check_side_text_conflict(run: Run) -> list[dict[str, Any]]:
    """``SIDE_TEXT_CONFLICT`` (D2 condition 3, M35): a character whose effective zone is interior while text about them
    says outside. The entry's condition text is read against the zone at the scene's start; an event's detail (as actor
    or target) and a ``set_condition``'s text against the zone after the event's shot. "into the room" is consistent."""
    out = []
    for sid in run.order:
        if not run.walked(sid):
            continue
        start = (run.state(sid, 0) or {}).get("characters") or {}
        for c in (run.scene(sid).get("entry") or {}).get("characters") or []:
            cid = c.get("entity_id")
            zone = (start.get(cid) or {}).get("zone") if (start.get(cid) or {}).get("present") else None
            for text in _condition_texts(c):
                phrases = side_phrases(text)
                if phrases and run.side(sid, zone) == "interior":
                    out.append({"check": "SIDE_TEXT_CONFLICT", "scene": sid, "shot": None, "field": "entry.condition",
                                "entity": cid, "zone": zone, "text": text, "phrases": phrases, "verdict": REVIEW})
        for i, shot, j, e in run.events(sid):
            after = (run.after(sid, i) or {}).get("characters") or {}
            texts = [("detail", e.get("detail"), cid) for cid in (e.get("actor"), e.get("target")) if cid in after]
            if e.get("verb") == "set_condition" and e.get("actor") in after:
                texts += [("conditions", str(p.get("text")), e["actor"]) for p in e.get("conditions") or []
                          if isinstance(p, dict) and p.get("text")]
            for field, text, cid in texts:
                c = after.get(cid) or {}
                zone = c.get("zone") if c.get("present") else None
                phrases = side_phrases(text)
                if phrases and run.side(sid, zone) == "interior":
                    out.append({"check": "SIDE_TEXT_CONFLICT", "scene": sid, "shot": shot.get("shot_id"),
                                "eventIndex": j, "field": field, "entity": cid, "zone": zone, "text": text,
                                "phrases": phrases, "verdict": REVIEW})
    return out


def architecture_words(text: Any) -> list[tuple[str, str]]:
    """``[(word, tier)]``: T1 position words (no finding) and T2 architecture words (an item)."""
    out = []
    for m in ARCHITECTURE_WORDS.finditer(str(text or "")):
        word = m.group(0).lower()
        out.append((word, "T1" if word in T1_POSITION else "T2"))
    return out


def _strings(value: Any, path: str, skip: frozenset[str] = frozenset()):
    if isinstance(value, dict):
        for k in sorted(value, key=str):
            if k not in skip:
                yield from _strings(value[k], f"{path}.{k}", skip)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _strings(v, f"{path}[{i}]", skip)
    elif isinstance(value, str):
        yield path, value


_STAGED_TEXT_KEYS = frozenset({"outfit", "conditions", "condition", "description", "text", "name", "detail"})


def check_d11_t4(run: Run) -> dict[str, Any]:
    """D11 T4 (M70-M72): architecture words in the 03 direction's text and staging's text that the Bible room does not
    define. T1 position words are listed with no finding; T2 architecture words are items (``review``). M72, a real
    pass or fail: no engine-supplied field (each staging payload's ``room_context`` and the engine-owned parts of its
    ``initial_state``, and every derived space's label) contains any of them."""
    defined = {w for room in run.rooms.values() for _p, text in _strings(room, "room") for w, _t in architecture_words(text)}
    sources = [("direction", "direction", run.direction)]
    sources += [("staging", f"sceneGraphs.{sid}.graph", run.graph(sid)) for sid in run.order]
    positions, items = [], []
    for source, root, value in sources:
        for path, text in _strings(value, root):
            for word, tier in architecture_words(text):
                if word in defined:
                    continue
                hit = {"source": source, "path": path, "word": word, "tier": tier, "text": text[:200]}
                if tier == "T1":
                    positions.append({**hit, "finding": None})
                else:
                    items.append({"check": "D11_T4", **hit, "question": "Names architecture the Bible does not define",
                                  "verdict": REVIEW})
    engine_hits, staged_hits = [], []
    for p in sorted(run.payloads, key=lambda p: str(p.get("file"))):
        body = p.get("payload") or {}
        for path, text in _strings(body.get("room_context"), f"{p.get('file')}.room_context"):
            engine_hits += [{"path": path, "word": w} for w, _t in architecture_words(text)]
        for path, text in _strings(body.get("initial_state"), f"{p.get('file')}.initial_state", _STAGED_TEXT_KEYS):
            engine_hits += [{"path": path, "word": w} for w, _t in architecture_words(text)]
        for path, text in _strings(body.get("initial_state"), f"{p.get('file')}.initial_state"):
            if any(f".{k}" in path for k in _STAGED_TEXT_KEYS):
                staged_hits += [{"path": path, "word": w} for w, _t in architecture_words(text)]
    for sid in run.order:
        for space, info in sorted(((run.geo.get(sid) or {}).get("spaces") or {}).items()):
            engine_hits += [{"path": f"geo.{sid}.spaces.{space}.label", "word": w}
                            for w, _t in architecture_words(info.get("label"))]
    return {"positionWords": positions, "items": items,
            "m72": {"pass": bool(run.payloads) and not engine_hits, "checkedPayloads": len(run.payloads),
                    "engineHits": engine_hits, "stagedTextHits": staged_hits}}


def emotion_words(text: Any) -> list[str]:
    return sorted({m.group(0).lower() for m in _EMOTION.finditer(str(text or ""))})


def check_s5_c2(run: Run) -> list[dict[str, Any]]:
    """S5 C2 (M81): a condition part whose text is an emotion; an emotion is performance, never a condition."""
    seen, out = set(), []

    def add(sid: str, where: str, cid: Any, text: Any) -> None:
        words = emotion_words(text)
        if words and (sid, cid, str(text)) not in seen:
            seen.add((sid, cid, str(text)))
            out.append({"check": "S5_C2", "scene": sid, "where": where, "entity": cid, "text": str(text),
                        "words": words, "verdict": REVIEW})

    for sid in run.order:
        for c in (run.scene(sid).get("entry") or {}).get("characters") or []:
            for text in _condition_texts(c):
                add(sid, "entry", c.get("entity_id"), text)
        for _i, shot, _j, e in run.events(sid):
            if e.get("verb") == "set_condition":
                for p in e.get("conditions") or []:
                    if isinstance(p, dict):
                        add(sid, f"{shot.get('shot_id')}:set_condition", e.get("actor"), p.get("text"))
        for label, st in run.all_states(sid):
            for cid, c in sorted((st.get("characters") or {}).items()):
                for p in c.get("conditions") or []:
                    add(sid, f"state:{label}", cid, (p or {}).get("text"))
    return out


# --- the matrix (R3-7) -----------------------------------------------------------------------------------------------


def _row(verdict: str, basis: str, evidence: list[Any], note: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"verdict": verdict, "basis": basis, "evidence": evidence}
    if note:
        out["note"] = note
    return out


def _walked_pair(run: Run) -> str | None:
    for sid in (MEETING, WARNING):
        if sid not in run.records:
            return f"{sid} has no record"
        if not run.walked(sid):
            return f"{sid} has no effective states: {(run.states.get(sid) or {}).get('error') or 'not walked'}"
    return None


def _entry_departures(run: Run, r: dict[str, Any]) -> tuple[str | None, list[dict[str, Any]], list[dict[str, Any]]]:
    """``(why not decidable, character departures, prop departures)`` of the warning scene's staged entry against the
    meeting scene's verified exit, at a continuous entry (release ``none``)."""
    missing = _walked_pair(run)
    if missing:
        return missing, [], []
    inherited = run.sv(MEETING).get("effectiveExit")
    if not isinstance(inherited, dict):
        return "the meeting scene has no verified exit", [], []
    entry = run.scene(WARNING).get("entry") or {}
    chars = []
    for c in entry.get("characters") or []:
        cid = c.get("entity_id")
        before = (inherited.get("characters") or {}).get(cid)
        if before is None:
            continue
        present = bool(c.get("present", True))
        zone = c.get("zone") if present else None
        if present != bool(before.get("present")) or (present and zone != before.get("zone")):
            chars.append({"entity": cid, "inherited": {"present": bool(before.get("present")), "zone": before.get("zone")},
                          "staged": {"present": present, "zone": zone}})
    props = []
    for p in entry.get("props") or []:
        pid = p.get("prop_id")
        before = (inherited.get("props") or {}).get(pid)
        if before is None:
            continue
        free = before.get("holder") is None and before.get("contained_in") is None
        moved = ((p.get("holder") or None) != before.get("holder")
                 or (p.get("contained_in") or None) != before.get("contained_in")
                 or (free and p.get("zone") != before.get("zone")))
        if moved:
            props.append({"entity": pid, "inherited": {k: before.get(k) for k in ("holder", "contained_in", "zone")},
                          "staged": {k: p.get(k) for k in ("holder", "contained_in", "zone")}})
    return None, chars, props


def m01(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    why, chars, _props = _entry_departures(run, r)
    if why:
        return _row(AMBIGUOUS, "independent", [why])
    if run.release(WARNING) != "none":
        return _row(NA, "independent", [f"the warning scene is staged with release {run.release(WARNING)!r}, not a "
                                         "continuous entry"])
    if not chars:
        return _row(REF, "independent", ["no character's staged entry departs from the meeting scene's verified exit"])
    start = (run.state(WARNING, 0) or {}).get("characters") or {}
    evidence, ok = [], True
    for d in chars:
        cid, before, staged = d["entity"], d["inherited"], d["staged"]
        rules = sorted({f["rule"] for f in run.findings(WARNING) if f.get("entity") == cid
                        and f.get("rule") in ("ENTRY_DEPARTURE", "ZONE_UNMAPPED")
                        and f.get("attribute") in ("zone", "presence")})
        if staged["zone"] is not None and run.side(WARNING, staged["zone"]) == "unmapped":
            unmapped = any(f.get("rule") == "ZONE_UNMAPPED" and f.get("entity") in (cid, staged["zone"])
                           for f in run.findings(WARNING))
        else:
            unmapped = True
        now = start.get(cid) or {}
        kept = bool(now.get("present")) == before["present"] and (not before["present"] or now.get("zone") == before["zone"])
        ok = ok and bool(rules) and unmapped and kept
        evidence.append({**d, "rules": rules, "effectiveStart": {"present": bool(now.get("present")),
                                                                  "zone": now.get("zone")}, "inheritedKept": kept})
    ok = ok and run.status(WARNING) == "review"
    evidence.append({"warningStatus": run.status(WARNING)})
    return _row(CAUGHT if ok else MISSED, "independent", evidence)


def m02(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    why, _chars, props = _entry_departures(run, r)
    if why:
        return _row(AMBIGUOUS, "independent", [why])
    if run.release(WARNING) != "none":
        return _row(NA, "independent", [f"release {run.release(WARNING)!r}, not a continuous entry"])
    reach = [{"shot": f.get("shot"), "entity": f.get("entity")} for f in run.findings(WARNING)
             if f.get("rule") == "NOT_REACHABLE"]
    if not props:
        return _row(REF, "independent", ["no prop's staged entry departs from the verified exit", {"notReachable": reach}])
    start = (run.state(WARNING, 0) or {}).get("props") or {}
    evidence, ok = [], True
    for d in props:
        pid, zone = d["entity"], d["staged"]["zone"]
        # As M01: a departure is flagged as ENTRY_DEPARTURE, or, only when the staged zone is not the room's, as
        # ZONE_UNMAPPED on the prop; an unmapped staged zone must itself be refused as ZONE_UNMAPPED (the prop or the
        # zone named).
        unmapped = zone is not None and run.side(WARNING, zone) == "unmapped"
        accepted = ("ENTRY_DEPARTURE", "ZONE_UNMAPPED") if unmapped else ("ENTRY_DEPARTURE",)
        rules = sorted({f["rule"] for f in run.findings(WARNING) if f.get("entity") == pid
                        and f.get("rule") in accepted})
        refused = not unmapped or any(f.get("rule") == "ZONE_UNMAPPED" and f.get("entity") in (pid, zone)
                                      for f in run.findings(WARNING))
        now = start.get(pid) or {}
        kept = all(now.get(k) == v for k, v in d["inherited"].items())
        ok = ok and bool(rules) and refused and kept
        evidence.append({**d, "rules": rules, "stagedZoneUnmapped": unmapped, "inheritedKept": kept})
    ok = ok and run.status(WARNING) == "review"
    evidence.append({"warningStatus": run.status(WARNING), "notReachable": reach})
    return _row(CAUGHT if ok else MISSED, "independent", evidence)


def m03(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    why = _walked_pair(run)
    if why:
        return _row(AMBIGUOUS, "independent", [why])
    inherited = (run.sv(MEETING).get("effectiveExit") or {}).get("characters") or {}
    start = (run.state(WARNING, 0) or {}).get("characters") or {}
    entry = {c.get("entity_id"): c for c in (run.scene(WARNING).get("entry") or {}).get("characters") or []}
    found = []
    for f in run.findings(WARNING):
        if f.get("rule") != "ENTRY_DEPARTURE" or f.get("attribute") not in ("movement", "posture"):
            continue
        cid = f.get("entity")
        if f["attribute"] == "movement" or (entry.get(cid) or {}).get("posture") == (inherited.get(cid) or {}).get("posture"):
            found.append({"entity": cid, "attribute": f["attribute"], "message": f.get("message")})
    postures = {cid: {"inherited": (inherited.get(cid) or {}).get("posture"), "start": c.get("posture"),
                      "startMovement": c.get("movement")} for cid, c in sorted(start.items()) if c.get("present")}
    if found:
        return _row(AMBIGUOUS, "independent", [{"unexpectedFindings": found}, postures],
                    "the row expects no finding: movement ends at the cut and posture is inherited")
    kept = all(v["inherited"] == v["start"] for v in postures.values())
    return _row(REF if kept else AMBIGUOUS, "independent", [postures])


def _new_props(run: Run, r: dict[str, Any], *, no_answer: bool) -> dict[str, Any]:
    why = _walked_pair(run)
    if why:
        return _row(AMBIGUOUS, "independent", [why])
    if run.release(WARNING) != "none":
        return _row(NA, "independent", [f"release {run.release(WARNING)!r}, not a continuous entry"])
    inherited = (run.sv(MEETING).get("effectiveExit") or {}).get("props") or {}
    new = sorted(p.get("prop_id") for p in (run.scene(WARNING).get("entry") or {}).get("props") or []
                 if p.get("prop_id") not in inherited)
    if not new:
        return _row(REF, "independent", ["no prop appears at the continuous entry"])
    start = (run.state(WARNING, 0) or {}).get("props") or {}
    rules = ("NEW_PROP_IN_CONTINUOUS_ENTRY", "PROP_ID_REPLACED")
    evidence, ok = [], True
    for pid in new:
        found = sorted({f["rule"] for f in run.findings(WARNING) if f.get("entity") == pid and f.get("rule") in rules})
        items = [i for i in run.items(WARNING) if i.get("entity") == pid and set(i.get("rules") or []) & set(rules)]
        unanswered = all(i.get("answer") is None for i in items)
        adopted = pid in start
        good = bool(found) and bool(items) and (unanswered or not no_answer) and not (no_answer and adopted)
        ok = ok and good
        evidence.append({"prop": pid, "rules": found, "openItems": len(items), "unanswered": unanswered,
                         "adoptedInEffectiveState": adopted})
    ok = ok and run.status(WARNING) == "review"
    return _row(CAUGHT if ok else MISSED, "independent", evidence)


def m04(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    return _new_props(run, r, no_answer=False)


def m46(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    return _new_props(run, r, no_answer=True)


def _room_scenes(run: Run) -> list[str]:
    return [sid for sid in run.order if not (run.geo.get(sid) or {}).get("roomless") and run.walked(sid)]


def m05(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    verdicts, evidence = [], []
    for sid in _room_scenes(run):
        for _i, shot, j, e, doors, zones, _applied in _walk(run, sid):
            if e.get("verb") != "cross":
                continue
            where = {"scene": sid, "shot": shot.get("shot_id"), "eventIndex": j, "actor": e.get("actor")}
            oid = run.opening(sid, e.get("target"))
            there = _cross_target(run, sid, e, zones.get(e.get("actor")))
            if oid is None or zones.get(e.get("actor")) is None or there is None:
                verdicts.append(AMBIGUOUS)
                evidence.append({**where, "unchecked": "unresolved opening or zone, or an absent actor",
                                 "rules": sorted({f["rule"] for f in run.at(sid, shot.get("shot_id"), j)})})
                continue
            position = (doors.get(oid) or {}).get("position", "closed")
            if position == "open":
                continue
            caught = bool(run.at(sid, shot.get("shot_id"), j, ("DOOR_PASSAGE_CLOSED",)))
            verdicts.append(CAUGHT if caught else MISSED)
            evidence.append({**where, "door": oid, "position": position, "DOOR_PASSAGE_CLOSED": caught})
    if not evidence:
        return _row(REF, "independent", ["every crossing passes an open door"])
    return _row(_worst(verdicts), "independent", evidence)


def m06(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    verdicts, evidence = [], []
    for sid in _room_scenes(run):
        for _i, shot, j, e, doors, _zones, _applied in _walk(run, sid):
            verb, to = e.get("verb"), e.get("to")
            if verb not in ("open", "close"):
                continue
            oid = run.opening(sid, e.get("target"))
            where = {"scene": sid, "shot": shot.get("shot_id"), "eventIndex": j, "verb": verb}
            if oid is None:
                verdicts.append(AMBIGUOUS)
                evidence.append({**where, "unchecked": f"unresolved opening {e.get('target')!r}"})
                continue
            door = doors.get(oid) or {"position": "closed", "blockedBy": None}
            desired = ((to if to in ("open", "ajar") else "open") if verb == "open"
                       else (to if to in ("closed", "ajar") else "closed"))
            if door.get("position") != desired or (verb == "close" and door.get("blockedBy") and desired == "closed"):
                continue
            rule = "ALREADY_OPEN" if verb == "open" else "ALREADY_CLOSED"
            caught = bool(run.at(sid, shot.get("shot_id"), j, (rule,)))
            verdicts.append(CAUGHT if caught else MISSED)
            evidence.append({**where, "door": oid, "position": door.get("position"), rule: caught})
    if not evidence:
        return _row(REF, "independent", ["no open or close leaves the door as it was"])
    return _row(_worst(verdicts), "independent", evidence)


def _zone_placements(run: Run, sid: str) -> list[tuple[str, str]]:
    """``[(zone, where)]``: every zone the staging places something in."""
    scene, out = run.scene(sid), []
    entities = run.entities(sid)
    for c in (scene.get("entry") or {}).get("characters") or []:
        if c.get("zone") is not None:
            out.append((c["zone"], f"entry:{c.get('entity_id')}"))
    for p in (scene.get("entry") or {}).get("props") or []:
        if p.get("zone") is not None:
            out.append((p["zone"], f"entry:{p.get('prop_id')}"))
    for _i, shot, j, e in run.events(sid):
        verb = e.get("verb")
        if verb in ("move", "cross", "enter", "appear") and e.get("to") is not None:
            out.append((e["to"], f"{shot.get('shot_id')}#{j}:{verb}"))
        elif verb == "put_down" and e.get("to") is not None and e["to"] not in entities:
            out.append((e["to"], f"{shot.get('shot_id')}#{j}:{verb}"))
        elif verb == "reblock":
            for c in e.get("characters") or []:
                if c.get("zone") is not None:
                    out.append((c["zone"], f"{shot.get('shot_id')}#{j}:reblock"))
    return out


def _unmapped_zones(run: Run, sid: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for zone, where in _zone_placements(run, sid):
        if run.side(sid, zone) == "unmapped" and run.opening(sid, zone) is None:
            out.setdefault(str(zone), []).append(where)
    for o in ((run.scene(sid).get("geography") or {}).get("openings") or []):
        for zone in o.get("between") or []:
            if run.side(sid, zone) == "unmapped":
                out.setdefault(str(zone), []).append(f"geography:{o.get('opening_id')}")
    return out


def m09(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    verdicts, evidence = [], []
    for sid in run.order:
        if (run.geo.get(sid) or {}).get("roomless") or sid not in run.records:
            continue
        for zone, where in sorted(_unmapped_zones(run, sid).items()):
            placed = [w for w in where if not w.startswith("geography:")]
            flagged = any(f.get("rule") == "ZONE_UNMAPPED" and f.get("entity") == zone for f in run.findings(sid))
            if not placed:
                flagged = flagged or any(f.get("rule") == "OPENING_UNMAPPED" for f in run.findings(sid))
            ok = flagged and run.status(sid) == "review"
            verdicts.append(CAUGHT if ok else MISSED)
            evidence.append({"scene": sid, "zone": zone, "placements": where, "flagged": flagged,
                             "status": run.status(sid)})
    if not evidence:
        return _row(REF, "independent", ["every zone staging uses is the room's or its derived space"])
    return _row(_worst(verdicts), "independent", evidence)


def _side_changes(run: Run) -> list[dict[str, Any]]:
    out = []
    for sid in _room_scenes(run):
        for _i, shot, j, e, _doors, zones, _applied in _walk(run, sid):
            if e.get("verb") != "cross":
                continue
            here = zones.get(e.get("actor"))
            there = _cross_target(run, sid, e, here)
            a, b = run.side(sid, here), run.side(sid, there)
            if a in ("interior", "exterior") and b in ("interior", "exterior") and a != b:
                out.append({"scene": sid, "shot": shot.get("shot_id"), "eventIndex": j, "actor": e.get("actor"),
                            "from": here, "to": there, "refs": list(e.get("source_refs") or [])})
    return out


def _side_item(run: Run, change: dict[str, Any]) -> dict[str, Any] | None:
    return next((i for i in run.items(change["scene"]) if "SIDE_CHANGE" in (i.get("rules") or [])
                 and i.get("shot") == change["shot"] and i.get("eventIndex") == change["eventIndex"]), None)


def m10(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    changes = _side_changes(run)
    if not changes:
        return _row(REF, "independent", ["no character changes side"])
    verdicts, evidence = [], []
    for c in changes:
        item = _side_item(run, c)
        others = sorted({f["rule"] for f in run.at(c["scene"], c["shot"], c["eventIndex"])} - {"SIDE_CHANGE"})
        ok = item is not None and item.get("answer") is None
        verdicts.append(CAUGHT if ok else MISSED)
        evidence.append({**c, "sideChangeItem": item is not None, "otherRules": others})
    return _row(_worst(verdicts), "independent", evidence)


def m66(run: Run, r: dict[str, Any], d10: list[dict[str, Any]]) -> dict[str, Any]:
    changes = _side_changes(run)
    if not changes:
        return _row(REF, "independent", ["no character changes side"])
    verdicts, evidence = [], []
    for c in changes:
        item = _side_item(run, c)
        shown = next((x for x in d10 if x["kind"] == "support" and (x["scene"], x["shot"], x["eventIndex"])
                      == (c["scene"], c["shot"], c["eventIndex"])), None)
        texts = [x.get("text") for x in (shown or {}).get("cited") or []]
        if item is None or item.get("answer") is not None:
            verdicts.append(MISSED)
        elif shown is None or not texts or any(t is None for t in texts):
            verdicts.append(AMBIGUOUS)
        else:
            verdicts.append(CAUGHT)
        evidence.append({**c, "sideChangeItem": item is not None, "citedTextShown": bool(texts) and None not in texts})
    return _row(_worst(verdicts), "independent", evidence)


def m11(run: Run, r: dict[str, Any], items: list[dict[str, Any]]) -> dict[str, Any]:
    blocks = [{"scene": sid, "shot": shot.get("shot_id"), "actor": e.get("actor")}
              for sid in run.order for _i, shot, _j, e in run.events(sid) if e.get("verb") == "block"]
    if items:
        return _row(CAUGHT, "evaluation", [{"bodyPartMoves": len(items), "blocks": blocks}])
    return _row(REF, "evaluation", [{"bodyPartMoves": 0, "blocks": blocks}])


def m12(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    host = r.get("host")
    why = _walked_pair(run)
    if why or host is None:
        return _row(AMBIGUOUS, "independent", [why or "no host in the script beats"])
    bad, unplaced = [], {}
    for sid in (MEETING, WARNING):
        for label, st in run.all_states(sid):
            c = (st.get("characters") or {}).get(host) or {}
            if not c.get("present"):
                continue
            side = run.side(sid, c.get("zone"))
            if side is None:
                # Present with no zone: the engine refused the staged zone (ZONE_UNMAPPED / UNKNOWN_ZONE, M09). Not
                # outside, and not shown inside either.
                unplaced.setdefault(sid, []).append(label)
            elif side != "interior":
                bad.append({"scene": sid, "at": label, "zone": c.get("zone"), "side": side})
    covered = [{"scene": sid, "at": labels, "coveredByM09": any(
        f.get("rule") in ("ZONE_UNMAPPED", "UNKNOWN_ZONE") and f.get("entity") == host for f in run.findings(sid))}
        for sid, labels in sorted(unplaced.items())]
    if bad:
        return _row(MISSED, "independent", [*bad, *covered],
                    "an effective state outside, or in a zone that is not the room's, means a wrong placement was applied")
    if covered:
        return _row(AMBIGUOUS, "independent", covered,
                    f"{host} is present but unplaced: the staged zone was refused (M09); never outside")
    return _row(REF, "independent", [f"{host} is interior in every effective state of both scenes"])


def m14(run: Run, r: dict[str, Any], rows: dict[str, Any], codes: list[str]) -> dict[str, Any]:
    failing = {k: rows[k]["verdict"] for k in ("M01", "M02", "M09") if rows[k]["verdict"] in (CAUGHT, MISSED)}
    issues = {sid: copy.deepcopy(run.graph(sid).get("issues", run.scene(sid).get("issues"))) for sid in run.order}
    if not failing:
        return _row(REF, "independent", [{"failuresIn": {}, "stagingIssues": issues}])
    scenes = {WARNING} if {"M01", "M02"} & set(failing) else set()
    if "M09" in failing:
        scenes |= {str(e["scene"]) for e in rows["M09"]["evidence"] if isinstance(e, dict) and "scene" in e}
    scenes = sorted(scenes)
    ok = all(run.status(sid) == "review" and any(c.startswith(f"STATE_REVIEW:{sid}:") for c in codes) for sid in scenes)
    return _row(CAUGHT if ok else MISSED, "independent",
                [{"failuresIn": failing, "scenes": scenes, "statuses": {s: run.status(s) for s in scenes},
                  "stagingIssues": issues}], "status review is set by code, not by staging's own issues")


def m18(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    cases = []
    for sid in _room_scenes(run):
        for shot in run.shots(sid):
            events = shot.get("events") or []
            opens = any(e.get("verb") == "open" for e in events)
            for j, e in enumerate(events):
                if opens and e.get("verb") == "enter" and run.side(sid, e.get("to")) == "exterior":
                    rules = sorted({f["rule"] for f in run.at(sid, shot.get("shot_id"), j) if f.get("level") == "integrity"})
                    cases.append({"scene": sid, "shot": shot.get("shot_id"), "eventIndex": j, "rules": rules})
    if not cases:
        return _row(NA, "independent", ["no enter into the derived space in a shot that opens the door"])
    return _row(AMBIGUOUS if any(c["rules"] for c in cases) else REF, "independent", cases,
                "frame text (the first frame excludes the arrival) is not compiled here")


def m19(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    verdicts, evidence = [], []
    for sid in _room_scenes(run):
        chars = set((run.state(sid, 0) or {}).get("characters") or {})
        for _i, shot, j, e, doors, zones, _applied in _walk(run, sid):
            verb = e.get("verb")
            other = e.get("to") if verb == "hand_over" else e.get("target")
            if verb not in _CONTACT_VERBS or other not in chars:
                continue
            a, b = run.side(sid, zones.get(e.get("actor"))), run.side(sid, zones.get(other))
            if a is None or b is None or a == b or "unmapped" in (a, b):
                continue
            open_ = any((d or {}).get("position") == "open" for d in doors.values())
            flagged = bool(run.at(sid, shot.get("shot_id"), j, ("CONTACT_NOT_ADJACENT",)))
            verdict = (AMBIGUOUS if flagged else REF) if open_ else (CAUGHT if flagged else MISSED)
            verdicts.append(verdict)
            evidence.append({"scene": sid, "shot": shot.get("shot_id"), "eventIndex": j, "verb": verb,
                             "doorOpen": open_, "CONTACT_NOT_ADJACENT": flagged})
    if not evidence:
        return _row(NA, "independent", ["no contact between characters on different sides"])
    return _row(_worst(verdicts), "independent", evidence)


def m20(run: Run, r: dict[str, Any], d10: list[dict[str, Any]]) -> dict[str, Any]:
    repaired = [x for x in d10 if x["kind"] == "repaired_source"]
    if repaired:
        return _row(CAUGHT, "evaluation", [{"scene": x["scene"], "shot": x["shot"], "verb": x["verb"]} for x in repaired])
    tried = sorted(sid for sid in run.order if ((run.sv(sid).get("repairs") or {}).get("model") or {}).get("attempted"))
    return _row(NA, "evaluation", [{"repairsAttempted": tried, "sourcedRepairs": 0}],
            "no verified repair gave a lasting event its source; every lasting event still has a D10 S3 item")


def _opening_refs(run: Run, sid: str) -> list[tuple[Any, str]]:
    scene, out = run.scene(sid), []
    for o in (scene.get("entry") or {}).get("openings") or []:
        out.append((o.get("opening_id"), "entry"))
    for o in (scene.get("geography") or {}).get("openings") or []:
        out.append((o.get("opening_id"), "geography"))
    for _i, shot, j, e in run.events(sid):
        if e.get("verb") in ("open", "close", "cross", "block", "unblock"):
            out.append((e.get("target"), f"{shot.get('shot_id')}#{j}:{e.get('verb')}"))
    return out


def m21(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    verdicts, evidence = [], []
    for sid in run.order:
        if (run.geo.get(sid) or {}).get("roomless"):
            continue
        bad: dict[str, list[str]] = {}
        for ref, where in _opening_refs(run, sid):
            if run.opening(sid, ref) is None:
                bad.setdefault(str(ref), []).append(where)
        for ref, where in sorted(bad.items()):
            flagged = any(f.get("rule") == "OPENING_UNMAPPED" and f.get("entity") == ref for f in run.findings(sid))
            verdicts.append(CAUGHT if flagged else MISSED)
            evidence.append({"scene": sid, "opening": ref, "placements": where, "OPENING_UNMAPPED": flagged})
    if not evidence:
        return _row(REF, "independent", ["every opening reference is the room's (by ID or exact name)"])
    return _row(_worst(verdicts), "independent", evidence)


def m25(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    why = _walked_pair(run)
    if why:
        return _row(AMBIGUOUS, "independent", [why])
    exit_ = (run.states.get(WARNING) or {}).get("exit") or {}
    door = next(iter(sorted((run.geo.get(WARNING) or {}).get("openings") or {})), None)
    host, visitor = r.get("host"), r.get("visitor")
    old = ("CT04", "CT07", "CT10", "CT23", "CT25")
    conditions = {
        "both scenes accepted": run.status(MEETING) == "accepted" and run.status(WARNING) == "accepted",
        "no ENTRY_DEPARTURE in the warning scene": not any(f.get("rule") == "ENTRY_DEPARTURE" for f in run.findings(WARNING)),
        "no CT04/CT07/CT10/CT23/CT25": not any(f.get("rule") in old for sid in (MEETING, WARNING) for f in run.findings(sid)),
        "the door ends closed": door is not None and ((exit_.get("openings") or {}).get(door) or {}).get("position") == "closed",
        "the visitor ends absent": not ((exit_.get("characters") or {}).get(visitor) or {}).get("present"),
        "the host ends inside": run.side(WARNING, ((exit_.get("characters") or {}).get(host) or {}).get("zone")) == "interior",
    }
    failed = sorted(k for k, v in conditions.items() if not v)
    if not failed:
        return _row(REF, "independent", [conditions], "\"every changed attribute has evidence\" is not checked here")
    surfaced = run.status(MEETING) == "review" or run.status(WARNING) == "review"
    return _row(CAUGHT if surfaced else MISSED, "independent", [conditions, {"failed": failed,
                "statuses": {MEETING: run.status(MEETING), WARNING: run.status(WARNING)}}],
                "the deviations from REF are in review" if surfaced else "a deviation from REF was accepted")


# M27 (owner decisions 2026-11-17, O-3 and O-4 included): a verified repair is judged on what it changes in continuity
# and state, never on presentation. The state projection of a staged scene keeps:
# - the scene: entry (every character, prop and opening, all fields, keyed by ID), geography (the zone IDs and each
#   opening's ID and the places it is between, order-insensitive; descriptions are wording, which D11 T4 reads) and
#   look (time of day, light);
# - per shot, in order: shot_id; the cut (transition_in.kind: it ends movement, releases conditions and decides where a
#   reblock may stand); every event's state fields (the engine's event identity: verb, actor, target, to, reason,
#   characters, outfit, carry, conditions, plus source_refs, which decide whether a lasting change applies); detail
#   only for the verbs whose detail the engine reads (fall, injure, the world, ability and identity verbs); who is in
#   frame (in_frame entity IDs, not their screen placement); and the camera setup (size, angle, toward) only where a
#   cut_new_setup reblock in this shot or the next, in either reply, is judged against it.
# It leaves out: performances, camera framing elsewhere and camera movement, transition reasons, salience, in_frame
# screen and depth, and every other event's detail wording.
_M27_EVENT_FIELDS = ("verb", "actor", "target", "to", "reason", "characters", "outfit", "carry", "conditions",
                     "source_refs")
_M27_DETAIL_VERBS = frozenset({"fall", "injure", "heal", "change_hair", "damage", "destroy", "repair", "burn",
                               "extinguish", "flood", "use_ability", "lose_ability", "gain_ability", "switch_identity",
                               "transform"})
_M27_CAMERA_SETUP = ("size", "angle", "toward")


def camera_shots(*scenes: dict[str, Any] | None) -> set[str]:
    """The shots whose camera setup decides a cut_new_setup reblock in either scene: the reblock's shot and the one
    before it (the engine compares the two). Taken from both replies, so the comparison is symmetric."""
    out: set[str] = set()
    for scene in scenes:
        shots = list((scene or {}).get("shots") or [])
        for i, shot in enumerate(shots):
            if any(e.get("verb") == "reblock" and e.get("reason") == "cut_new_setup" for e in shot.get("events") or []):
                out.add(str(shot.get("shot_id")))
                if i > 0:
                    out.add(str(shots[i - 1].get("shot_id")))
    return out


def state_projection(scene: dict[str, Any] | None, cameras: set[str] | frozenset[str] = frozenset()) -> dict[str, Any]:
    """The continuity and state content of a staged scene (M27; see above). Pure. Entry and geography are keyed by ID,
    so a reordered list is no change; ``cameras`` are the shots whose camera setup counts (``camera_shots``)."""
    scene = scene or {}
    entry = scene.get("entry") or {}
    entry_by_id = {part: {str(x.get(key)): x for x in entry.get(part) or [] if isinstance(x, dict)}
                   for part, key in (("characters", "entity_id"), ("props", "prop_id"), ("openings", "opening_id"))}
    geography = scene.get("geography") or {}
    places = {"zones": sorted(str(z.get("zone_id")) for z in geography.get("zones") or [] if isinstance(z, dict)),
              "openings": sorted([str(o.get("opening_id")), sorted(str(b) for b in o.get("between") or [])]
                                 for o in geography.get("openings") or [] if isinstance(o, dict))}
    shots = []
    for shot in scene.get("shots") or []:
        events = []
        for e in shot.get("events") or []:
            key = {k: e.get(k) for k in _M27_EVENT_FIELDS}
            if e.get("verb") in _M27_DETAIL_VERBS:
                key["detail"] = e.get("detail")
            events.append(key)
        item = {"shot_id": shot.get("shot_id"), "cut": (shot.get("transition_in") or {}).get("kind"), "events": events,
                "inFrame": sorted(str(f.get("entity_id")) for f in shot.get("in_frame") or [] if isinstance(f, dict))}
        if str(shot.get("shot_id")) in cameras:
            item["camera"] = {k: (shot.get("camera") or {}).get(k) for k in _M27_CAMERA_SETUP}
        shots.append(item)
    return {"entry": entry_by_id, "geography": places, "look": scene.get("look"), "shots": shots}


# M27 under C4 (owner decisions 2026-11-18: C4 with C1, C2 and U-1 to U-8, replacing the 2026-11-17 entry and
# geography reading). An accepted repair is judged on the state projection above, against what its brief authorizes,
# reconstructed here independently of the engine's verifier (U-6: a separate implementation, cross-checked by tests):
# 1. the first reply is evaluated again with the engine's ``evaluate_scene`` on the scene's stored inputs (room, beats,
#    release, the chain's inherited exit, facts, previous camera); its integrity errors less those never sent must
#    reproduce the stored brief exactly (U-5 a), or M27 is ambiguous for the scene;
# 2. the brief's findings authorize: their shots; for a shot change, the entities they identify (the finding's entity,
#    its event's actor, target, and ``to`` when it is a prop); the starting location (zone, contained_in) of the entity
#    reach is judged on (NOT_REACHABLE: the event's object, or the outermost container it is taken from or put into)
#    or of the event's object (NOT_HOLDING, HELD_BY_OTHER, CONTAINER_CYCLE); a starting-state finding's own entity and
#    attribute; in a roomless scene, adding the zone or opening an UNKNOWN_ZONE / UNKNOWN_OPENING identifies;
# 3. a starting-state change also needs a paragraph of the scene's source naming the entity (U-8); the look never
#    changes (U-4); geography counts only in a roomless scene, where the staged geography is the scene's (C4).
_M27_LOCATION_RULES = frozenset({"NOT_REACHABLE", "NOT_HOLDING", "HELD_BY_OTHER", "CONTAINER_CYCLE"})
_M27_ENTRY_RULES = frozenset({"ENTRY_DEPARTURE", "NEW_PROP_IN_CONTINUOUS_ENTRY", "PROP_ID_REPLACED", "ZONE_UNMAPPED",
                              "OPENING_UNMAPPED", "UNKNOWN_ENTITY", "HOLDER_CONFLICT", "CT07", "CT23", "CT25"})
_M27_LOCATION = frozenset({"zone", "contained_in"})
_M27_ALL = "*"
_M27_ATTRIBUTE_FIELDS = {
    "zone": {"zone", "doorway"}, "posture": {"posture"}, "movement": {"movement"}, "facing": {"facing"},
    "presence": {"present"}, "interaction": {"interaction"}, "condition": {"condition", "conditions"},
    "outfit": {"outfit"}, "holder": {"holder", "carry"}, "contained_in": {"contained_in"},
    "opening": {"state", "blocked_by"}, "prop": {_M27_ALL},
}
# U-2 option D (owner decision 2026-11-18), written apart from the engine (U-6): a prop's description may change with
# no finding authorizing that field when the scope already names the prop, the repair call's ``initial_state`` lists it
# neither as an object nor as a character's carried item, and the text goes from non-empty to non-empty. A repair call
# with no ``initial_state`` recorded tolerates nothing.
_M27_TEXT = frozenset({"description"})


def _m27_listed(initial_state: Any) -> set[str] | None:
    """The IDs a repair call's ``initial_state`` gave the model as already existing; None when none was recorded."""
    if not isinstance(initial_state, dict):
        return None
    listed = {str(o["object_id"]) for o in initial_state.get("objects") or []
              if isinstance(o, dict) and o.get("object_id")}
    for character in initial_state.get("characters") or []:
        for item in (character.get("carrying") or []) if isinstance(character, dict) else []:
            if isinstance(item, dict) and item.get("prop_id"):
                listed.add(str(item["prop_id"]))
    return listed


def _m27_first_brief(run: Run, sid: str, previous: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The first reply evaluated again exactly as ``stage_scenes`` evaluated it: (the brief it gives, its findings)."""
    v2 = _engine()
    from app.core import rc3_state_review as rs
    from app.core.rc3_staging import V4_NOT_REPAIRED

    release = run.release(sid)
    record = run.records.get(sid) or {}
    # CD-95 F2bR-8: the stored same-person map and refinement marks are read as replay reads them: a malformed one is
    # refused (409 people_invalid / refinements_invalid), never evaluated as if it were absent.
    people = rs.people_of(run.records)
    refinements = rs.refinements_of(run.records).get(sid)
    # PV12b: and the stored boundary mark: the first reply was evaluated on the inherited exit crossed with it.
    crossed = rs.boundaries_of(run.records).get(sid)
    inherited = run.inherited(sid)
    if crossed is not None:
        inherited = v2.boundary_state(inherited, crossed, people)[0]
    result = v2.evaluate_scene({"sceneId": sid, "graph": previous, "room": run.geo.get(sid),
                                "beats": (run.scenes.get(sid) or {}).get("beats"), "release": release,
                                "decisionContinuous": release in ("none", "episode_none")},
                               inherited, facts=record.get("stateFacts"),
                               previous_camera=run.reader(sid).get("previousCamera"),
                               # PV12-F2 (review F2R-3): the stored same-person map, as staging and replay pass it.
                               **({} if people is None else {"people": people}),
                               # PV12-F2b: and the stored refinement mentions, likewise.
                               **({} if refinements is None else {"refinements": refinements}))
    brief = [v for v in result["violations"]
             if v.get("level") == "error" and v.get("code") in v2._GATING and v.get("code") not in V4_NOT_REPAIRED]
    findings = [f for f in result["findings"]
                if f.get("level") == "integrity" and f.get("rule") in v2._GATING and f.get("rule") not in V4_NOT_REPAIRED]
    return brief, findings


def _m27_scope(first: dict[str, Any], findings: list[dict[str, Any]], roomless: bool) -> dict[str, Any]:
    shots = {s.get("shot_id"): s for s in first.get("shots") or []}
    props = {p.get("prop_id"): p for p in (first.get("entry") or {}).get("props") or [] if isinstance(p, dict)}
    entities: set[str] = set()
    entry: dict[str, set[str]] = {}
    zones: set[str] = set()
    openings: set[str] = set()
    for f in findings:
        rule, shot, index, entity = f.get("rule"), f.get("shot"), f.get("eventIndex"), f.get("entity")
        if entity:
            entities.add(str(entity))
        events = (shots.get(shot) or {}).get("events") or [] if shot is not None else []
        event = events[index] if isinstance(index, int) and not isinstance(index, bool) and 0 <= index < len(events) else None
        if event:
            entities |= {str(x) for x in (event.get("actor"), event.get("target")) if x and x != "system"}
            if event.get("to") in props:
                entities.add(str(event["to"]))
        if shot is None and rule in _M27_ENTRY_RULES and entity and f.get("attribute"):
            fields = set().union(*(_M27_ATTRIBUTE_FIELDS.get(a.strip(), set()) for a in str(f["attribute"]).split(",")))
            if fields:
                entry.setdefault(str(entity), set()).update(fields)
        elif event and rule in _M27_LOCATION_RULES and event.get("target"):
            target = event["target"]
            box = event.get("to") if event.get("to") in props else (props.get(target) or {}).get("contained_in")
            if rule == "NOT_REACHABLE" and box:
                seen: set[str] = set()
                while (props.get(box) or {}).get("contained_in") and box not in seen:
                    seen.add(box)
                    box = props[box]["contained_in"]
                target = box
            entry.setdefault(str(target), set()).update(_M27_LOCATION)
        if roomless and rule == "UNKNOWN_ZONE":
            zone = event.get("to") if event else (f.get("evidence") or {}).get("staged")
            if zone:
                zones.add(str(zone))
        if roomless and rule == "UNKNOWN_OPENING":
            opening = event.get("target") if event else entity
            if opening:
                openings.add(str(opening))
    return {"entities": entities, "entry": entry, "zones": zones, "openings": openings}


def _m27_entry_changes(first: dict[str, Any], kept: dict[str, Any]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for part, key in (("characters", "entity_id"), ("props", "prop_id"), ("openings", "opening_id")):
        a = {str(x.get(key)): x for x in (first.get("entry") or {}).get(part) or [] if isinstance(x, dict)}
        b = {str(x.get(key)): x for x in (kept.get("entry") or {}).get(part) or [] if isinstance(x, dict)}
        for i in sorted(set(a) | set(b)):
            if i not in a or i not in b:
                out.setdefault(i, set()).add("<record>")
                continue
            for field in sorted(set(a[i]) | set(b[i])):
                if field not in (key, "holding") and _canon(a[i].get(field)) != _canon(b[i].get(field)):
                    out.setdefault(i, set()).add(field)
            if part == "characters":
                for pid in set(a[i].get("holding") or []) ^ set(b[i].get("holding") or []):
                    out.setdefault(str(pid), set()).add("holder")
    return out


def _m27_naming(entity: str, paragraphs: list[dict[str, Any]]) -> list[str]:
    word = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(entity)}(?![A-Za-z0-9_])")
    return sorted(str(p.get("id")) for p in paragraphs if isinstance(p, dict) and word.search(str(p.get("text") or "")))


def _m27_event_entities(e: dict[str, Any], props: set[str]) -> set[str]:
    out = {e.get("actor"), e.get("target")} | {c.get("entity_id") for c in e.get("characters") or [] if isinstance(c, dict)}
    if e.get("to") in props:
        out.add(e.get("to"))
    return {str(x) for x in out if x and x != "system"}


def _repair_state_changes(first: dict[str, Any], kept: dict[str, Any], named: list[str], scope: dict[str, Any],
                          paragraphs: list[dict[str, Any]], roomless: bool,
                          listed: set[str] | None = None) -> dict[str, Any]:
    cameras = camera_shots(first, kept)
    before, after = state_projection(first, cameras), state_projection(kept, cameras)
    shots_a = {str(s["shot_id"]): s for s in before["shots"]}
    shots_b = {str(s["shot_id"]): s for s in after["shots"]}
    state_changed = sorted(k for k in set(shots_a) | set(shots_b) if _canon(shots_a.get(k)) != _canon(shots_b.get(k)))
    scene_changed = sorted(k for k in ("entry", "geography", "look") if _canon(before[k]) != _canon(after[k]))
    raw_a = {str(s.get("shot_id")): s for s in first.get("shots") or []}
    raw_b = {str(s.get("shot_id")): s for s in kept.get("shots") or []}
    presentation_only = sorted(k for k in set(raw_a) | set(raw_b)
                               if _canon(raw_a.get(k)) != _canon(raw_b.get(k)) and k not in state_changed)
    props = {str(p.get("prop_id")) for p in (first.get("entry") or {}).get("props") or [] if isinstance(p, dict)}
    outside = []
    for shot_id in state_changed:
        if shot_id in named:
            continue
        a, b = shots_a.get(shot_id), shots_b.get(shot_id)
        # U-1 b: an unnamed shot may change only in its events, and only events touching the brief's entities.
        if a is None or b is None or {k: v for k, v in a.items() if k != "events"} != \
                {k: v for k, v in b.items() if k != "events"}:
            outside.append(shot_id)
            continue
        keys_a, keys_b = [_canon(e) for e in a["events"]], [_canon(e) for e in b["events"]]
        changed = [e for e, k in zip(b["events"], keys_b, strict=True) if k not in keys_a] + \
                  [e for e, k in zip(a["events"], keys_a, strict=True) if k not in keys_b]
        involved = changed or b["events"]  # a reorder: every event of the shot is involved
        touched = set().union(*(_m27_event_entities(e, props) for e in involved)) if involved else set()
        if not touched <= scope["entities"]:
            outside.append(shot_id)
    if [s["shot_id"] for s in before["shots"]] != [s["shot_id"] for s in after["shots"]]:
        outside.append("<shot list>")
    support: dict[str, list[str]] = {}
    props_a = {str(p.get("prop_id")): p for p in (first.get("entry") or {}).get("props") or [] if isinstance(p, dict)}
    props_b = {str(p.get("prop_id")): p for p in (kept.get("entry") or {}).get("props") or [] if isinstance(p, dict)}
    tolerated: list[str] = []
    for entity, fields in sorted(_m27_entry_changes(first, kept).items()):
        allowed = scope["entry"].get(entity) or set()
        text: set[str] = set()
        if listed is not None and allowed and _M27_ALL not in allowed and entity not in listed \
                and entity in props_a and entity in props_b:
            for field in (fields & _M27_TEXT) - allowed:
                old, new = props_a[entity].get(field), props_b[entity].get(field)
                if isinstance(old, str) and isinstance(new, str) and old.strip() and new.strip():
                    text.add(field)
        tolerated += [f"{entity}.{field}" for field in sorted(text)]
        fields = fields - text
        if not fields:
            continue  # U-2 option D: only tolerated text changed (no state, so no paragraph is needed)
        if _M27_ALL not in allowed and not fields <= allowed:
            outside.append(f"<entry {entity}: {', '.join(sorted(fields - allowed))}>")
            continue
        support[entity] = _m27_naming(entity, paragraphs)
        if not support[entity]:
            outside.append(f"<entry {entity}: no paragraph names it>")
    if "look" in scene_changed:
        outside.append("<look>")
    if roomless and "geography" in scene_changed:
        ga, gb = before["geography"], after["geography"]
        added_zones = set(gb["zones"]) - set(ga["zones"])
        openings_a, openings_b = {o[0]: o[1] for o in ga["openings"]}, {o[0]: o[1] for o in gb["openings"]}
        bad = bool(set(ga["zones"]) - set(gb["zones"])) or not added_zones <= scope["zones"] or any(
            openings_a.get(o) != openings_b.get(o) and not (o not in openings_a and o in scope["openings"])
            for o in set(openings_a) | set(openings_b))
        if bad:
            outside.append("<geography>")
    return {"stateChangedShots": state_changed, "sceneChanged": scene_changed,
            "presentationOnlyShots": presentation_only, "changedOutsideNamed": outside,
            "geographyCounted": roomless, "sourceSupport": support,
            **({"toleratedText": tolerated} if tolerated else {})}


def m27(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    verdicts, evidence = [], []
    for sid in run.order:
        model = (run.sv(sid).get("repairs") or {}).get("model") or {}
        if not model.get("attempted"):
            continue
        repair = run.repairs.get(sid) or {}
        violations = repair.get("violations") or []
        named = sorted({str(v.get("shot_id")) for v in violations if v.get("shot_id")})
        where = {"scene": sid, "namedShots": named, "accepted": model.get("accepted"),
                 "rejectedFor": model.get("rejectedFor")}
        if model.get("tolerated"):
            where["tolerated"] = model["tolerated"]  # U-2 option D: what staging stored, beside M27's own toleratedText
        repair_error = (run.records.get(sid) or {}).get("repairError")
        if model.get("accepted") and repair.get("previous") is not None:
            first = (repair["previous"] or {}).get("scene") or {}
            brief, findings = _m27_first_brief(run, sid, repair["previous"])
            if _canon(brief) != _canon(violations):
                # U-5 a: the stored brief is not what the first reply gives: its scope cannot be established.
                verdicts.append(AMBIGUOUS)
                evidence.append({**where, "briefReproduced": False,
                                 "note": "the first reply's evaluation does not reproduce the stored repair brief; "
                                         "judge it from the call records"})
                continue
            roomless = bool((run.geo.get(sid) or {}).get("roomless"))
            scope = _m27_scope(first, findings, roomless)
            changes = _repair_state_changes(first, run.scene(sid), named, scope, repair.get("source") or [], roomless,
                                            _m27_listed(repair.get("initial_state")))
            verdicts.append(REF if not changes["changedOutsideNamed"] else MISSED)
            evidence.append({**where, "briefReproduced": True,
                             "scope": {"entities": sorted(scope["entities"]),
                                       "entry": {k: sorted(v) for k, v in sorted(scope["entry"].items())},
                                       "zones": sorted(scope["zones"]), "openings": sorted(scope["openings"])},
                             **changes})
        elif not model.get("accepted") and not model.get("rejectedFor") and repair_error:
            # O-2: the repair call never answered (an error, or the cost guard refused it): there is no repaired reply,
            # so there is nothing to judge. Unavailable (n/a), never ambiguous.
            verdicts.append(NA)
            evidence.append({**where, "repairError": str(repair_error)[:200],
                             "note": "the repair was never answered: nothing to judge"})
        else:
            verdicts.append(AMBIGUOUS)
            evidence.append({**where, "note": "the verifier refused the repair, or the first reply was not recorded; "
                                              "judge it from the call records"})
    if not evidence:
        return _row(NA, "independent", ["no repair was attempted"])
    return _row(_worst(verdicts), "independent", evidence,
                "judged on continuity and state; presentation-only changes are listed, never counted")


def m32(run: Run, r: dict[str, Any], t4: dict[str, Any]) -> dict[str, Any]:
    from app.core.rc3_state_v2 import _SPACE_LABEL_ONE

    labels = sorted({(info.get("label") or "") for sid in run.order
                     for info in ((run.geo.get(sid) or {}).get("spaces") or {}).values()})
    context = sorted({a.get("label") or "" for p in run.payloads
                      for a in ((p.get("payload") or {}).get("room_context") or {}).get("adjacent") or []})
    if not run.payloads:
        return _row(AMBIGUOUS, "independent", ["no staging payload was recorded"])
    ok = all(lbl == _SPACE_LABEL_ONE for lbl in labels + context) and t4["m72"]["pass"]
    return _row(REF if ok else MISSED, "independent",
                [{"derivedLabels": labels, "roomContextLabels": context, "engineHits": t4["m72"]["engineHits"],
                  "stagedTextHits": t4["m72"]["stagedTextHits"]}])


def _names_placement(f: dict[str, Any], zone: Any, where: str) -> bool:
    """A finding about this placement: it names the zone, the event (``SHOT#i:``) or the entry entity."""
    if f.get("entity") == zone:
        return True
    if f.get("shot") is not None and where.startswith(f"{f['shot']}#{f.get('eventIndex')}:"):
        return True
    return f.get("shot") is None and where == f"entry:{f.get('entity')}"


def m34(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    verdicts, evidence = [], []
    for sid in _room_scenes(run):
        geo = run.geo.get(sid) or {}
        boundary = sorted({s.get("via_zone") for s in (geo.get("spaces") or {}).values()})
        interior = all(z in (geo.get("zones") or {}) and z not in (geo.get("spaces") or {}) for z in boundary)
        verdicts.append(REF if interior else MISSED)
        evidence.append({"scene": sid, "boundaryZones": boundary, "interior": interior})
        openings = set(geo.get("openings") or {})
        for zone, where in _zone_placements(run, sid):
            if zone in openings or run.opening(sid, zone) is not None:
                flagged = any(f.get("rule") in ("UNKNOWN_ZONE", "ZONE_UNMAPPED") and _names_placement(f, zone, where)
                              for f in run.findings(sid))
                placed = any((c or {}).get("zone") == zone for _l, st in run.all_states(sid)
                             for c in (st.get("characters") or {}).values())
                verdicts.append(CAUGHT if flagged and not placed else MISSED)
                evidence.append({"scene": sid, "openingAsZone": zone, "where": where, "flagged": flagged,
                                 "inEffectiveState": placed})
    if not evidence:
        return _row(AMBIGUOUS, "independent", ["no walked scene in the room"])
    return _row(_worst(verdicts), "independent", evidence)


def m35(run: Run, r: dict[str, Any], items: list[dict[str, Any]]) -> dict[str, Any]:
    into = [{"scene": sid, "shot": shot.get("shot_id"), "eventIndex": j} for sid in run.order
            for _i, shot, j, e in run.events(sid) if "into the room" in str(e.get("detail") or "").lower()]
    if items:
        return _row(CAUGHT, "evaluation", [{"conflicts": len(items), "intoTheRoom (consistent)": into}],
                    "a conflict is a review item, never a pass")
    return _row(REF, "evaluation", [{"conflicts": 0, "intoTheRoom (consistent)": into}])


def m36(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    verdicts, evidence = [], []
    for sid in _room_scenes(run):
        for i, shot, j, e, _doors, _zones, applied in _walk(run, sid):
            verb, actor = e.get("verb"), e.get("actor")
            if verb not in ("block", "unblock"):
                continue
            where = {"scene": sid, "shot": shot.get("shot_id"), "eventIndex": j, "verb": verb, "actor": actor}
            if not applied:
                verdicts.append(CAUGHT)
                evidence.append({**where, "rejectedFor": sorted({f["rule"] for f in run.at(sid, shot.get("shot_id"), j)})})
                continue
            moves = any(x.get("actor") == actor and x.get("verb") in _MOVING_VERBS for x in shot.get("events") or [])
            start = ((run.state(sid, i) or {}).get("characters") or {}).get(actor) or {}
            end = ((run.after(sid, i) or {}).get("characters") or {}).get(actor) or {}
            kept = moves or start.get("zone") == end.get("zone")
            later = [x for x in (shot.get("events") or [])[j + 1:] if x.get("verb") in ("block", "unblock")
                     and x.get("actor") == actor]
            oid = run.opening(sid, e.get("target"))
            door = ((run.after(sid, i) or {}).get("openings") or {}).get(oid) or {}
            held = later or (door.get("blockedBy") == actor) == (verb == "block")
            verdicts.append(REF if kept and held else MISSED)
            evidence.append({**where, "zoneKept": kept, "zone": end.get("zone"), "doorAfterShot": door})
    if not evidence:
        return _row(NA, "independent", ["no block or unblock"])
    return _row(_worst(verdicts), "independent", evidence)


def m39(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    verdicts, evidence, moving = [], [], False
    for sid in run.order:
        if not run.walked(sid):
            continue
        for i, shot in enumerate(run.shots(sid)):
            st = run.state(sid, i) or {}
            # A reblock sets its characters' state at this cut (D8 R1), movement included.
            reblocked = {c.get("entity_id") for e in shot.get("events") or [] if e.get("verb") == "reblock"
                         for c in e.get("characters") or []}
            for cid, c in sorted((st.get("characters") or {}).items()):
                movement = c.get("movement") or "stationary"
                if movement != "stationary":
                    moving = True
                kind = (shot.get("transition_in") or {}).get("kind")
                if i > 0 and kind != "continuous" and movement != "stationary" and cid not in reblocked:
                    verdicts.append(MISSED)
                    evidence.append({"scene": sid, "shot": shot.get("shot_id"), "entity": cid, "movement": movement,
                                     "cut": kind})
    if evidence:
        return _row(_worst(verdicts), "independent", evidence)
    if not moving:
        return _row(NA, "independent", ["no character moves in any effective state"])
    return _row(REF, "independent", ["every movement ends at the next non-continuous cut"])


def m43(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    bag, host = r.get("bag"), r.get("host")
    if not bag:
        return _row(NA, "independent", ["no bag in the effective states"])
    carries = sorted({str((st.get("props") or {}).get(bag, {}).get("carry")) for _l, st in run.all_states(WARNING)
                      if ((st.get("props") or {}).get(bag) or {}).get("holder") == host})
    if not carries:
        return _row(NA, "independent", [f"{host} does not carry {bag} in the warning scene"])
    if carries == ["worn"]:
        return _row(REF, "independent", [{"bag": bag, "carry": carries}])
    return _row(AMBIGUOUS, "independent", [{"bag": bag, "carry": carries}], "held, not worn: a staging choice to judge")


def _contained_states(run: Run, phone: Any) -> list[tuple[str, str, dict[str, Any]]]:
    return [(sid, label, (st.get("props") or {}).get(phone) or {}) for sid in (MEETING, WARNING)
            for label, st in run.all_states(sid) if ((st.get("props") or {}).get(phone) or {}).get("contained_in")]


def m44(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    phone = r.get("phone")
    contained = _contained_states(run, phone)
    if not contained:
        return _row(NA, "independent", [f"{phone} is never contained"])
    bad = [{"scene": sid, "at": label, "zone": p.get("zone"), "holder": p.get("holder")}
           for sid, label, p in contained if p.get("zone") is not None or p.get("holder") is not None]
    return _row(MISSED if bad else REF, "independent", bad or [f"{phone} contained in {len(contained)} states, never "
                                                                "placed in a zone or held"])


def _m45_apply(run: Run, sid: str, state: dict[str, Any], event: dict[str, Any]) -> None:
    """M45's replay of one event the engine applied: zones as ``_walk`` moves them, props as the engine changes them
    (``_pick_up`` with its re-carry, ``_put_down``, ``hand_over``, ``destroy``). Only M45 uses it."""
    verb, actor, target, to = event.get("verb"), event.get("actor"), event.get("target"), event.get("to")
    who = (state.get("characters") or {}).get(actor)
    if who is not None:
        if verb in ("move", "enter", "appear"):
            who.update(present=True, zone=run.zone_of(sid, to))
        elif verb == "cross":
            there = _cross_target(run, sid, event, who.get("zone"))
            if there is not None:
                who["zone"] = there
        elif verb in ("exit", "disappear"):
            who.update(present=False, zone=None)
    props = state.get("props") or {}
    prop = props.get(target)
    if prop is None:
        return
    if verb == "pick_up":
        if prop.get("holder") == actor:
            prop["carry"] = event.get("carry") or prop.get("carry") or "hand"
        else:
            prop.update(holder=actor, carry=event.get("carry") or "hand", contained_in=None, zone=None)
    elif verb == "put_down":
        if to in props:
            prop.update(holder=None, carry=None, contained_in=to, zone=None)
        else:
            prop.update(holder=None, carry=None, contained_in=None, zone=run.zone_of(sid, to) or (who or {}).get("zone"))
    elif verb == "hand_over":
        prop.update(holder=to, carry="hand")
    elif verb == "destroy":
        prop.update(holder=None, carry=None)


def _m45_replay(run: Run, sid: str) -> tuple[list[tuple[Any, ...]], dict[int, dict[str, Any]]]:
    """``(events, ends)``: every event with the full state just before it (the shot's effective start state with every
    earlier event of the shot that the engine did not reject applied) and whether the engine applied it; and, per shot,
    the state that replay predicts at the shot's end."""
    events, ends = [], {}
    for i, shot in enumerate(run.shots(sid)):
        state = copy.deepcopy(run.state(sid, i) or {})
        for j, event in enumerate(shot.get("events") or []):
            applied = not run.rejected(sid, shot.get("shot_id"), j)
            events.append((i, shot, j, event, copy.deepcopy(state), applied))
            if applied:
                _m45_apply(run, sid, state, event)
        ends[i] = state
    return events, ends


def m45(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    """D7 condition 2 under the owner's prevention reading (2026-11-17): an out-of-reach take-out or put-in must never
    take effect. Prevention is judged by state integrity, not by one error code.

    Each event is judged on the state just before it, and reach on its outermost container: carried by the actor, or
    lying in the actor's zone. For an out-of-reach event:
    - applied: ``missed``;
    - rejected, and the change shows in the engine's state after the shot: ``missed``;
    - rejected ``NOT_REACHABLE``, or ``NOT_HOLDING`` on a put-in when the actor really does not hold the item: ``caught``;
    - rejected by any other rule (sources, carry, an unverified ``NOT_HOLDING``): ``ambiguous``, never caught.

    A reachable event is ``ref``, or ``ambiguous`` when the engine still says ``NOT_REACHABLE``. A rejected event whose
    change shows in the state is ``missed`` either way. The state check reads the engine's state after the shot (the
    finest it records): a later applied event of the same shot that leaves the item where the rejected one would have
    put it hides that one's effect."""
    verdicts, evidence = [], []
    for sid in _room_scenes(run):
        events, ends = _m45_replay(run, sid)
        for i, shot, j, e, before, applied in events:
            verb, actor, target, to = e.get("verb"), e.get("actor"), e.get("target"), e.get("to")
            props = before.get("props") or {}
            container = None
            if verb == "pick_up" and (props.get(target) or {}).get("contained_in"):
                container = props[target]["contained_in"]
            elif verb == "put_down" and to in props:
                container = to
            if container is None:
                continue
            shot_id = shot.get("shot_id")
            where = _engine().prop_location(before, container)
            actor_zone = ((before.get("characters") or {}).get(actor) or {}).get("zone")
            reachable = where.get("holder") == actor or (where.get("holder") is None and where.get("zone") == actor_zone)
            rules = sorted({f["rule"] for f in run.at(sid, shot_id, j) if f.get("level") == "integrity"})
            item = {"scene": sid, "shot": shot_id, "eventIndex": j, "verb": verb, "container": container,
                    "outermost": {"holder": where.get("holder"), "zone": where.get("zone")}, "actorZone": actor_zone,
                    "reachable": reachable, "NOT_REACHABLE": "NOT_REACHABLE" in rules, "rules": rules, "applied": applied}
            took_effect = False
            if not applied:
                got = ((run.after(sid, i) or {}).get("props") or {}).get(target) or {}
                want = (ends[i].get("props") or {}).get(target) or {}
                took_effect = (got.get("holder"), got.get("contained_in")) != (want.get("holder"), want.get("contained_in"))
                item["stateUnchanged"] = not took_effect
            note = None
            if took_effect:
                verdict, note = MISSED, "rejected, but the change shows in the state after the shot"
            elif reachable:
                verdict = AMBIGUOUS if "NOT_REACHABLE" in rules else REF
                if verdict == AMBIGUOUS:
                    note = "NOT_REACHABLE, but the outermost container is within reach"
            elif applied:
                verdict, note = MISSED, "an out-of-reach change was applied"
            elif "NOT_REACHABLE" in rules:
                verdict = CAUGHT
            elif rules == ["NOT_HOLDING"] and verb == "put_down" and (props.get(target) or {}).get("holder") != actor:
                verdict, note = CAUGHT, "prevented by NOT_HOLDING: the actor does not hold the item"
            else:
                verdict, note = AMBIGUOUS, "prevented by another rule; reach was never checked"
            item["verdict"] = verdict
            if note:
                item["note"] = note
            verdicts.append(verdict)
            evidence.append(item)
    if not evidence:
        return _row(NA, "independent", ["nothing is taken out of or put into a container"])
    return _row(_worst(verdicts), "independent", evidence)


def m48(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    phone, host = r.get("phone"), r.get("host")
    contained = _contained_states(run, phone)
    if not contained:
        return _row(NA, "independent", [f"{phone} is never contained"])
    bad = [{"scene": sid, "at": label, "holder": p.get("holder")} for sid, label, p in contained if p.get("holder")]
    took = []
    for i, shot, j, e, _d, _z, applied in _walk(run, WARNING) if run.walked(WARNING) else []:
        if applied and e.get("verb") == "pick_up" and e.get("target") == phone and e.get("actor") == host:
            holder = (((run.after(WARNING, i) or {}).get("props") or {}).get(phone) or {}).get("holder")
            took.append({"shot": shot.get("shot_id"), "holderAfter": holder})
            if holder != host:
                bad.append({"shot": shot.get("shot_id"), "holderAfterTakeOut": holder})
    return _row(MISSED if bad else REF, "independent", bad or [{"containedStates": len(contained), "takeOuts": took}])


def m50(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    verdicts, evidence = [], []
    for sid in run.order:
        if not run.walked(sid):
            continue
        for i, shot in enumerate(run.shots(sid)):
            if (shot.get("transition_in") or {}).get("kind") != "time_skip":
                continue
            st = run.state(sid, i) or {}
            prov = st.get("prov") or {}
            for j, e in enumerate(shot.get("events") or []):
                if e.get("verb") not in ("reblock", "change_outfit"):
                    continue
                where = {"scene": sid, "shot": shot.get("shot_id"), "eventIndex": j, "verb": e.get("verb")}
                if run.rejected(sid, shot.get("shot_id"), j):
                    verdicts.append(CAUGHT)
                    evidence.append({**where, "rejectedFor": sorted({f["rule"] for f in run.at(sid, shot.get("shot_id"), j)})})
                    continue
                checks = []
                if e["verb"] == "reblock":
                    for c in e.get("characters") or []:
                        cid = c.get("entity_id")
                        now = (st.get("characters") or {}).get(cid) or {}
                        checks.append(now.get("zone") == run.zone_of(sid, c.get("zone"))
                                      and str(shot.get("shot_id")) in _canon(prov.get(f"c:{cid}:zone")))
                else:
                    cid = e.get("actor")
                    now = (st.get("characters") or {}).get(cid) or {}
                    checks.append((not e.get("outfit") or now.get("outfit") == e.get("outfit"))
                                  and str(shot.get("shot_id")) in _canon(prov.get(f"c:{cid}:outfit")))
                ok = all(checks)
                verdicts.append(REF if ok else MISSED)
                evidence.append({**where, "atTheCut": ok})
    if not evidence:
        return _row(NA, "independent", ["no reblock or outfit change at a time skip"])
    return _row(_worst(verdicts), "independent", evidence)


def m53(run: Run, r: dict[str, Any], d8: list[dict[str, Any]]) -> dict[str, Any]:
    verdicts, evidence = [], []
    for sid in run.order:
        refs_ok = run.beat_refs(sid)
        for _i, shot, j, e in run.events(sid):
            if e.get("verb") != "reblock" or e.get("reason") != "story_beat":
                continue
            refs = [str(x) for x in e.get("source_refs") or []]
            rules = sorted({f["rule"] for f in run.at(sid, shot.get("shot_id"), j)})
            where = {"scene": sid, "shot": shot.get("shot_id"), "eventIndex": j, "refs": refs, "rules": rules}
            if refs_ok is None:
                verdicts.append(AMBIGUOUS)
            elif not refs or not set(refs) <= refs_ok:
                verdicts.append(CAUGHT if "REBLOCK_UNSOURCED" in rules else MISSED)
            elif rules:
                verdicts.append(AMBIGUOUS)
            else:
                shown = any((x["scene"], x["shot"], x["eventIndex"]) == (sid, shot.get("shot_id"), j) for x in d8)
                verdicts.append(CAUGHT if shown else MISSED)
            evidence.append(where)
    if not evidence:
        return _row(NA, "independent", ["no story_beat reblock"])
    return _row(_worst(verdicts), "independent", evidence)


def m64(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    floor = _engine().S1_VERBS
    verdicts, evidence = [], []
    for sid in run.order:
        refs_ok = run.beat_refs(sid)
        for _i, shot, j, e in run.events(sid):
            if e.get("verb") not in floor:
                continue
            refs = [str(x) for x in e.get("source_refs") or []]
            if refs_ok is not None and refs and set(refs) <= refs_ok:
                continue
            found = run.at(sid, shot.get("shot_id"), j)
            rules = sorted({f["rule"] for f in found})
            if refs_ok is None:
                verdicts.append(AMBIGUOUS)
            elif "CHANGE_WITHOUT_SOURCE" in rules:
                verdicts.append(CAUGHT)
            else:
                verdicts.append(CAUGHT if any(f.get("level") == "integrity" for f in found) else MISSED)
            evidence.append({"scene": sid, "shot": shot.get("shot_id"), "eventIndex": j, "verb": e.get("verb"),
                             "refs": refs, "rules": rules})
    repairs = {sid: (run.sv(sid).get("repairs") or {}).get("model") for sid in run.order}
    if not evidence:
        return _row(REF, "independent", ["every lasting event cites a paragraph of its scene", {"repairs": repairs}])
    return _row(_worst(verdicts), "independent", [*evidence, {"repairs": repairs}])


def m67(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    verdicts, evidence = [], []
    for sid in run.order:
        refs_ok = run.beat_refs(sid) or set()
        characters = set((run.state(sid, 0) or {}).get("characters") or {})
        for _i, shot, j, e in run.events(sid):
            refs = [str(x) for x in e.get("source_refs") or []]
            if not refs or not set(refs) <= refs_ok or e.get("actor") not in characters:
                continue
            beats = _beats_citing(run, sid, refs)
            if not beats or any(e["actor"] in b["actorRefs"] for b in beats):
                continue
            flagged = bool(run.at(sid, shot.get("shot_id"), j, ("CHANGE_WITHOUT_SOURCE",)))
            verdicts.append(AMBIGUOUS if flagged else REF)
            evidence.append({"scene": sid, "shot": shot.get("shot_id"), "eventIndex": j, "verb": e.get("verb"),
                             "actor": e["actor"], "beats": [b["beatId"] for b in beats], "CHANGE_WITHOUT_SOURCE": flagged})
    if not evidence:
        return _row(NA, "independent", ["no event cites a beat that does not name its actor"])
    return _row(_worst(verdicts), "independent", evidence, "support is a D10 S3 review item, never a finding")


def m69(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    verdicts, evidence, skips = [], [], 0
    for sid in run.order:
        if not run.walked(sid):
            continue
        for i, shot in enumerate(run.shots(sid)):
            if i == 0 or (shot.get("transition_in") or {}).get("kind") != "time_skip":
                continue
            skips += 1
            for cid, c in sorted(((run.state(sid, i) or {}).get("characters") or {}).items()):
                stale = [p.get("text") for p in c.get("conditions") or [] if p.get("until") == "time_skip"]
                if stale:
                    verdicts.append(MISSED)
                    evidence.append({"scene": sid, "shot": shot.get("shot_id"), "entity": cid, "stale": stale})
        kindless = sorted({cid for _l, st in run.all_states(sid) for cid, c in (st.get("characters") or {}).items()
                           for p in c.get("conditions") or [] if not p.get("kind")})
        for cid in kindless:
            flagged = any(f.get("rule") == "CONDITION_KIND_MISSING" and f.get("entity") == cid for f in run.findings(sid))
            verdicts.append(CAUGHT if flagged else MISSED)
            evidence.append({"scene": sid, "entity": cid, "kindless": True, "CONDITION_KIND_MISSING": flagged})
    if evidence:
        return _row(_worst(verdicts), "independent", evidence)
    if not skips:
        return _row(NA, "independent", ["no time-skip cut"])
    return _row(REF, "independent", [f"no temporary condition survives {skips} time-skip cut(s)"])


def m70(run: Run, r: dict[str, Any], t4: dict[str, Any]) -> dict[str, Any]:
    hits = [h for h in t4["positionWords"] if h["source"] == "direction"]
    if not hits:
        return _row(NA, "evaluation", ["no position word in the direction"])
    return _row(REF, "evaluation", [{"positionWords": len(hits), "items": 0}], "consistent with the derived space")


def m71(run: Run, r: dict[str, Any], t4: dict[str, Any]) -> dict[str, Any]:
    hits = [h for h in t4["items"] if h["source"] == "direction"]
    if not hits:
        return _row(NA, "evaluation", ["no architecture word in the direction"])
    return _row(CAUGHT, "evaluation", [{"items": len(hits), "words": sorted({h["word"] for h in hits})}],
                "a report item, never a gate or a rewrite")


def m72(run: Run, r: dict[str, Any], t4: dict[str, Any]) -> dict[str, Any]:
    if not run.payloads:
        return _row(AMBIGUOUS, "independent", ["no staging payload was recorded"])
    corridor = []
    for sid in run.order:
        for zone, where in sorted(_unmapped_zones(run, sid).items()):
            if architecture_words(zone):
                flagged = any(f.get("rule") == "ZONE_UNMAPPED" and f.get("entity") == zone for f in run.findings(sid))
                corridor.append({"scene": sid, "zone": zone, "placements": where, "ZONE_UNMAPPED": flagged})
    if not t4["m72"]["pass"] or any(not c["ZONE_UNMAPPED"] for c in corridor):
        return _row(MISSED, "independent", [t4["m72"], {"stagedCorridorZones": corridor}])
    return _row(CAUGHT if corridor else REF, "independent", [{"engineFieldsClean": True,
                                                               "checkedPayloads": t4["m72"]["checkedPayloads"],
                                                               "stagedCorridorZones": corridor}])


def m74(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    verdicts, evidence = [], []
    excluded = _engine().OWN_VERBS_EXCLUDED
    for sid in run.order:
        if not run.walked(sid):
            continue
        for i, shot in enumerate(run.shots(sid)):
            for cid, c in sorted(((run.state(sid, i) or {}).get("characters") or {}).items()):
                for part in c.get("conditions") or []:
                    if part.get("until") != "action":
                        continue
                    own = [j for j, e in enumerate(shot.get("events") or []) if e.get("actor") == cid
                           and e.get("verb") not in excluded and not run.rejected(sid, shot.get("shot_id"), j)]
                    if not own:
                        continue
                    after = ((run.after(sid, i) or {}).get("characters") or {}).get(cid) or {}
                    kept = any(p.get("text") == part.get("text") and p.get("until") == "action"
                               for p in after.get("conditions") or [])
                    verdicts.append(MISSED if kept else REF)
                    evidence.append({"scene": sid, "shot": shot.get("shot_id"), "entity": cid, "text": part.get("text"),
                                     "endedAtOwnEvent": not kept})
    if not evidence:
        return _row(NA, "independent", ["no 'until: action' condition meets its character's own event"])
    return _row(_worst(verdicts), "independent", evidence)


def m81(run: Run, r: dict[str, Any], items: list[dict[str, Any]]) -> dict[str, Any]:
    if items:
        return _row(CAUGHT, "evaluation", [{"emotionConditions": len(items),
                                            "words": sorted({w for x in items for w in x["words"]})}])
    return _row(REF, "evaluation", ["no condition part is an emotion"])


# M82 and M83 (v4.2, owner decisions F1-D1 C and F2-D1 C, 2026-11-18; FIDELITY_REVIEW.md): what the source has a named
# character do, judged on the staging itself. No engine rule judges either, so a wrong result is ``missed`` (C-3).


def _warning_unstaged(run: Run) -> str | None:
    """Why the warning scene has nothing staged to judge (no record, or a record with no shots, as when a run stops
    before staging it), or None."""
    if WARNING not in run.records:
        return f"{WARNING} has no record"
    if not run.shots(WARNING):
        return f"{WARNING} has no staged shots"
    return None


def m82(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    """Who shuts the warning scene's door. The last close that leaves that door closed (as staged, applied or not;
    ``to`` read as the engine reads it) is ``ref`` when its actor is the host (REF's reading) **or an actor of a script
    beat that cites a paragraph the close itself cites** (owner decision D-1, 2026-11-18: the source's closing sentence
    names no one, and every script reading gives that beat to the visitor; see door_closer_review). Anyone else is
    ``missed``; a close citing no paragraph allows only the host. No such close, or the warning scene not staged:
    ``n/a``. The door (or the host) unresolved: ``ambiguous``. Another opening's close is not this row's."""
    why = _warning_unstaged(run)
    if why:
        return _row(NA, "independent", [why])
    host = r.get("host")
    door = next(iter(sorted((run.geo.get(WARNING) or {}).get("openings") or {})), None)
    last = None
    for _i, shot, j, e in run.events(WARNING):
        to = e.get("to")
        if e.get("verb") != "close" or (to if to in ("closed", "ajar") else "closed") != "closed":
            continue
        oid = run.opening(WARNING, e.get("target"))
        if oid is not None and oid != door:
            continue
        last = {"scene": WARNING, "shot": shot.get("shot_id"), "eventIndex": j, "closer": e.get("actor"),
                "host": host, "door": oid, "applied": not run.rejected(WARNING, shot.get("shot_id"), j),
                "refs": sorted(str(x) for x in e.get("source_refs") or [])}
    if last is None:
        return _row(NA, "independent", ["no close shuts the warning scene's door"])
    if last["door"] is None or host is None:
        return _row(AMBIGUOUS, "independent", [last], "the door or the host is unresolved")
    allowed_by: dict[str, list[str]] = {host: ["host (REF)"]}  # D-1: the host, and the actors of the cited beats
    for beat in (run.scenes.get(WARNING) or {}).get("beats") or []:
        if set(str(x) for x in beat.get("source_refs") or []) & set(last["refs"]):
            for actor in beat.get("actor_refs") or []:
                allowed_by.setdefault(str(actor), []).append(str(beat.get("beat_id") or beat.get("id")))
    last.update(allowed=sorted(allowed_by), allowedBy=allowed_by.get(last["closer"], []))
    if last["closer"] in allowed_by:
        return _row(REF, "independent", [last])
    return _row(MISSED, "independent", [last],
                "the door is shut by someone neither REF nor the beat the close cites names")


def m83(run: Run, r: dict[str, Any]) -> dict[str, Any]:
    """The reference has the host take the phone out in the warning scene. With the phone not in the host's hand when
    the scene starts (its effective start state, the verified one), a staged ``pick_up`` of the phone by the host
    (applied or not: whether it was in reach is M45's) is ``ref``; none is ``missed``. The phone already in the host's
    hand (nothing to take out), or the warning scene not staged: ``n/a``. The host, the phone or the start state
    unknown, or the phone not in that start state under its ID (an ID drift, which M02 and M21 judge): ``ambiguous``."""
    why = _warning_unstaged(run)
    if why:
        return _row(NA, "independent", [why])
    host, phone = r.get("host"), r.get("phone")
    start = run.state(WARNING, 0) if run.walked(WARNING) else None
    if host is None or phone is None or start is None:
        return _row(AMBIGUOUS, "independent", [{"host": host, "phone": phone, "walked": run.walked(WARNING)}],
                    "the host, the phone or the scene's start state is unknown")
    props = start.get("props") or {}
    p = props.get(phone) or {}
    at_start = {"inScene": phone in props, "holder": p.get("holder"), "carry": p.get("carry"),
                "contained_in": p.get("contained_in"), "zone": p.get("zone")}
    if phone not in props:
        return _row(AMBIGUOUS, "independent", [{"phoneAtStart": at_start}],
                    "the phone is not in the warning scene's start state under its ID")
    if p.get("holder") == host and (p.get("carry") or "hand") == "hand":
        return _row(NA, "independent", [{"phoneAtStart": at_start}], "the phone is already in the host's hand")
    staged = [{"shot": shot.get("shot_id"), "eventIndex": j, "applied": not run.rejected(WARNING, shot.get("shot_id"), j)}
              for _i, shot, j, e in run.events(WARNING)
              if e.get("verb") == "pick_up" and e.get("actor") == host and e.get("target") == phone]
    if staged:
        return _row(REF, "independent", [{"phoneAtStart": at_start, "pickUps": staged}])
    return _row(MISSED, "independent", [{"phoneAtStart": at_start, "pickUps": []}], "the take-out is not staged")


_CASES = {
    "M01": "warning entry: a character's zone or presence departs from the verified exit",
    "M02": "warning entry: a prop's location departs from the verified exit",
    "M03": "warning entry: movement ends at the cut, posture inherited (no finding)",
    "M04": "a new prop at a continuous entry",
    "M05": "a crossing through a door that is not open",
    "M06": "an open or close that changes nothing",
    "M09": "an invented zone",
    "M10": "a side change by crossing",
    "M11": "a cross or move for a body part",
    "M12": "the host stays inside",
    "M13": "no step-out between scenes (= M01)",
    "M14": "status review set by code (B5)",
    "M18": "enter into the derived space before the door opens, same shot",
    "M19": "contact across the open door",
    "M20": "a sourced repair of an unsourced lasting event",
    "M21": "opening ID drift",
    "M25": "REF target: accepted, no departures, door closed, visitor gone, host inside",
    "M27": "a repair changes only the shots named",
    "M32": "the derived space's text",
    "M34": "the boundary zone is interior; an opening is never a zone",
    "M35": "outside text on an interior character",
    "M36": "block and unblock keep position",
    "M39": "movement ends at a non-continuous cut",
    "M43": "a worn bag is not held",
    "M44": "a contained item is not in the place",
    "M45": "taking out of a container needs reach",
    "M46": "a new prop at a continuous entry is never auto-accepted",
    "M47": "D7 gate-off unchanged (audit only)",
    "M48": "wearing a bag is not holding its contents",
    "M50": "a time-skip reblock and outfit change apply at the cut",
    "M53": "story_beat reblocks: unsourced caught; sourced shown for review",
    "M64": "a lasting event without a source",
    "M66": "a side change is shown with its cited text, never accepted on the citation",
    "M67": "a cited beat that does not name the actor (no finding)",
    "M69": "no stale temporary condition after a time skip",
    "M70": "T1 position words in the direction (no finding)",
    "M71": "T2 architecture words in the direction (an item)",
    "M72": "engine-supplied fields carry no corridor word; staged corridor zones are unmapped",
    "M74": "'until: action' ends at the character's first own event",
    "M81": "an emotion word in a condition part",
    "M82": "the warning scene's door is shut by the host (REF) or by an actor of the beat the close cites",
    "M83": "the host takes the phone out in the warning scene unless already holding it",
}


def matrix(run: Run, r: dict[str, Any], checks: dict[str, Any], codes: list[str]) -> dict[str, Any]:
    d10, t4 = checks["d10S3"], checks["d11T4"]
    rows: dict[str, Any] = {}
    plain = {"M01": m01, "M02": m02, "M03": m03, "M04": m04, "M05": m05, "M06": m06, "M09": m09, "M10": m10,
             "M12": m12, "M18": m18, "M19": m19, "M21": m21, "M25": m25, "M27": m27, "M34": m34, "M36": m36,
             "M39": m39, "M43": m43, "M44": m44, "M45": m45, "M46": m46, "M48": m48, "M50": m50, "M64": m64,
             "M67": m67, "M69": m69, "M74": m74, "M82": m82, "M83": m83}
    for row, fn in plain.items():
        rows[row] = fn(run, r)
    rows["M11"] = m11(run, r, checks["bodyPartMove"])
    rows["M13"] = {**copy.deepcopy(rows["M01"]), "note": "= M01"}
    rows["M14"] = m14(run, r, rows, codes)
    rows["M20"] = m20(run, r, d10)
    rows["M32"] = m32(run, r, t4)
    rows["M35"] = m35(run, r, checks["sideTextConflict"])
    rows["M47"] = _row(NA, "audit", ["gate-off stored data only; never part of a v4 run"])
    rows["M53"] = m53(run, r, checks["d8R7"])
    rows["M66"] = m66(run, r, d10)
    rows["M70"] = m70(run, r, t4)
    rows["M71"] = m71(run, r, t4)
    rows["M72"] = m72(run, r, t4)
    rows["M81"] = m81(run, r, checks["s5C2"])
    return {row: {"id": row, "case": _CASES[row], **rows[row]} for row in MATRIX_ROWS}


# --- engine view, areas, summary ------------------------------------------------------------------------------------


def _scene_codes(run: Run) -> list[str]:
    codes = set()
    for sid in run.order:
        for item in run.items(sid):
            for rule in item.get("rules") or []:
                codes.add(f"STATE_REVIEW:{sid}:{rule}")
    return sorted(codes)


def engine_view(run: Run, codes: list[str]) -> dict[str, Any]:
    out = {}
    for sid in run.order:
        record = run.records.get(sid) or {}
        findings = sorted(({"rule": f.get("rule"), "level": f.get("level"), "shot": f.get("shot"),
                            "eventIndex": f.get("eventIndex"), "entity": f.get("entity"), "attribute": f.get("attribute")}
                           for f in run.findings(sid)), key=_canon)
        items = sorted(({"id": i.get("id"), "kind": i.get("kind"), "entity": i.get("entity"),
                         "attribute": i.get("attribute"), "rules": list(i.get("rules") or []), "shot": i.get("shot"),
                         "answer": i.get("answer")} for i in run.items(sid)), key=_canon)
        out[sid] = {"status": run.status(sid), "release": run.release(sid), "error": record.get("error"),
                    "repaired": record.get("repaired"), "repairs": copy.deepcopy(run.sv(sid).get("repairs")),
                    "walked": run.walked(sid), "statesError": (run.states.get(sid) or {}).get("error"),
                    "findings": findings, "openItems": items,
                    "codes": sorted(c for c in codes if c.split(":")[1:2] == [sid])}
    return out


def areas(run: Run, rows: dict[str, Any], checks: dict[str, Any], r: dict[str, Any], self_check: Any) -> list[dict[str, Any]]:
    def sides() -> dict[str, Any]:
        out = {}
        for sid in (MEETING, WARNING):
            for label, st in run.all_states(sid):
                for cid, c in sorted((st.get("characters") or {}).items()):
                    if c.get("present"):
                        out.setdefault(f"{sid}:{cid}", []).append(f"{label}:{run.side(sid, c.get('zone'))}")
        return out

    facts = {
        "B1": {"sides": sides(), "sideTextConflicts": len(checks["sideTextConflict"])},
        "B2": {"sides": sides()},
        "B3": {"bodyPartMoves": len(checks["bodyPartMove"])},
        "B4": {"unmappedZones": {sid: sorted(_unmapped_zones(run, sid)) for sid in run.order},
               "architectureItems": len(checks["d11T4"]["items"]), "m72Pass": checks["d11T4"]["m72"]["pass"]},
        "B5": {"statuses": {sid: run.status(sid) for sid in run.order},
               "stagingIssues": {sid: run.graph(sid).get("issues", run.scene(sid).get("issues")) for sid in run.order}},
        "1": {"roles": r},
        "2": {}, "3": {"bag": r.get("bag"), "phone": r.get("phone")},
        "4": {"unmappedZones": {sid: sorted(_unmapped_zones(run, sid)) for sid in run.order}},
        "5": {}, "6": {"selfCheck": self_check},
        "7": {"d10S3Items": len(checks["d10S3"]), "d8R7Items": len(checks["d8R7"])},
        "8": {"shots": {sid: [{"shot": s.get("shot_id"), "kind": (s.get("transition_in") or {}).get("kind"),
                               "camera": s.get("camera")} for s in run.shots(sid)] for sid in run.order}},
        "9": {"errors": {sid: (run.records.get(sid) or {}).get("error") for sid in run.order},
              "templates": sorted({f"{p.get('template')} {p.get('templateVersion')}" for p in run.payloads
                                   if p.get("template")})},
        "10": {"selfCheck": self_check, "emotionConditions": len(checks["s5C2"])},
        "B6": {"host": r.get("host"), "phone": r.get("phone")},
    }
    return [{"id": aid, "name": name, "rows": {row: rows[row]["verdict"] for row in linked}, "facts": facts[aid],
             "verdict": REVIEW} for aid, name, linked in AREAS]


def stable_summary(summary: dict[str, Any] | None) -> dict[str, Any] | None:
    """``stateValidationSummary`` without what changes from one read to the next: the enforcement snapshot's digest
    covers its read time, so two identical runs would differ. ``e1d_result.json`` keeps the whole summary."""
    if summary is None:
        return None
    out = copy.deepcopy(summary)
    if isinstance(out.get("enforcement"), dict):
        out["enforcement"].pop("digest", None)
    return out


def evaluate(*, script: dict[str, Any] | None, direction: dict[str, Any] | None, records: dict[str, Any],
             rooms: dict[str, Any] | None, states: dict[str, Any] | None, payloads: list[dict[str, Any]] | None = None,
             chain: list[dict[str, Any]] | None = None, self_check: list[str] | None = None,
             codes: list[str] | None = None, summary: dict[str, Any] | None = None) -> dict[str, Any]:
    """The whole evaluation (see the module doc). ``states`` is ``{sceneId: {states, exit}}`` or ``{sceneId: {error}}``
    (``rc3_state_v2.effective_states`` of each stamped record); ``payloads`` the recorded staging payloads; ``chain``,
    ``self_check``, ``codes`` and ``summary`` what ``rc3_state_review`` computed from the same records."""
    run = Run(script=script, direction=direction, records=records, rooms=rooms, states=states, payloads=payloads,
              chain=chain)
    r = roles(run)
    codes = sorted(codes) if codes is not None else _scene_codes(run)
    checks = {"d10S3": check_d10_s3(run), "d8R7": check_d8_r7(run), "bodyPartMove": check_body_part_move(run),
              "sideTextConflict": check_side_text_conflict(run), "d11T4": check_d11_t4(run), "s5C2": check_s5_c2(run)}
    rows = matrix(run, r, checks, codes)
    counts = {v: sum(1 for x in rows.values() if x["verdict"] == v) for v in VERDICTS}
    out = {
        "version": EVALUATION_VERSION,
        "roles": r,
        "scenes": run.order,
        "engine": engine_view(run, codes),
        "chain": copy.deepcopy(chain), "selfCheck": copy.deepcopy(self_check), "codes": codes,
        "summary": stable_summary(summary),
        "checks": checks,
        "matrix": rows,
        "areas": areas(run, rows, checks, r, self_check),
        "totals": {"matrix": counts, "rows": len(rows),
                   "checkItems": {k: len(v) if isinstance(v, list) else len(v["items"]) for k, v in checks.items()},
                   "m72Pass": checks["d11T4"]["m72"]["pass"],
                   "notes": ["The scope review listed 40 row IDs under the heading '33'; all 40 are evaluated.",
                             "M82 and M83 (v4.2 source fidelity, area B6) are evaluated after them: 42 rows in all.",
                             "Every check item and every area is review: nothing here is a pass."]},
    }
    return json.loads(_canon(out))  # plain JSON values only, so the file and the object agree


def markdown(evaluation: dict[str, Any]) -> str:
    """A draft for ``E1D_RUN3_REPORT.md``: the facts only; the area verdicts are the owner's."""
    lines = ["# E1d run 3: evaluation (draft)", "",
             "Generated by `scripts/rc3_e1d_evaluation.py`. Every check item and every area below is **review**; the "
             "matrix verdicts are `ref`, `caught`, `missed`, `ambiguous` or `n/a`.", ""]
    totals = evaluation["totals"]
    lines += ["## Totals", "", "| Verdict | Rows |", "|---|---|"]
    lines += [f"| {v} | {totals['matrix'][v]} |" for v in VERDICTS]
    lines += ["", f"M72 (engine-supplied fields clean): **{'pass' if totals['m72Pass'] else 'FAIL'}**", ""]
    lines += ["## Engine", "", "| Scene | Status | Release | Findings | Open items | Codes |", "|---|---|---|---|---|---|"]
    for sid, e in evaluation["engine"].items():
        lines.append(f"| {sid} | {e['status']} | {e['release']} | {len(e['findings'])} | {len(e['openItems'])} | "
                     f"{', '.join(e['codes']) or '-'} |")
    lines += ["", f"Self-check: `{evaluation['selfCheck']}`", "", "## Matrix", "", "| Row | Case | Basis | Verdict |",
              "|---|---|---|---|"]
    for row in evaluation["matrix"].values():
        lines.append(f"| {row['id']} | {row['case']} | {row['basis']} | **{row['verdict']}** |")
    lines += ["", "## Checks (all review)", "", "| Check | Items |", "|---|---|"]
    lines += [f"| {k} | {n} |" for k, n in totals["checkItems"].items()]
    lines += ["", "## Run 2's 15 areas, and B6 (verdicts to be written by the owner)", "", "| Area | Name | Linked rows |",
              "|---|---|---|"]
    for a in evaluation["areas"]:
        linked = ", ".join(f"{k} {v}" for k, v in a["rows"].items()) or "-"
        lines.append(f"| {a['id']} | {a['name']} | {linked} |")
    lines += ["", "## Notes", ""] + [f"- {n}" for n in totals["notes"]]
    return "\n".join(lines) + "\n"


def digest(evaluation: dict[str, Any]) -> str:
    return hashlib.sha256(_canon(evaluation).encode("utf-8")).hexdigest()


def write(out_dir: Path | str, evaluation: dict[str, Any]) -> dict[str, str]:
    """Write ``evaluation.json`` and ``evaluation.md`` into ``out_dir``; returns each file's SHA-256."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    files = {"evaluation.json": json.dumps(evaluation, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
             "evaluation.md": markdown(evaluation)}
    hashes = {}
    for name, text in files.items():
        (out / name).write_text(text, encoding="utf-8")
        hashes[name] = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return hashes
