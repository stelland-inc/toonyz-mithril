"""Spatial ownership, stage 4B: one scene staged again with a person's decisions (``rc4_scene_restage_enabled``, off everywhere
and in no profile).

Stage 4A keeps what a person decided and corrects nothing. Here every decision of one scene that is to be corrected in the staging
goes to the model together, in one call. The person sees the price first, sees what came back beside what was there, and approves
it or not. Nothing the model writes is used before that.

**What is sent** (``request``): the scene's first request as it was stored, with what the scene inherits now, the scene as it is
staged now, and the corrections. Its system text and reply schema are the stored ones.

**What is kept of the reply** (``merged``). The model is asked to change nothing else and code makes sure of it: only the shots a
correction is about are taken (``scope``), in them only the rows of whom it is about and the events, and of the start of the scene only
those people and doors. The look, the places and every other shot are the ones that were there. Where a person wrote their own words,
that whole shot is taken: code cannot know whom they mean.

**What is checked** (``judge``), by code alone, once before a person is shown the result and again when they approve it:
- a chosen value is there (``met``), is not (``unmet``: never offered), or cannot be told (``unsure``: said so). Own words are
  always ``own_words``: the person looks;
- nobody else is somewhere else in a shot that was not to change, in this scene or a later one; what follows for the corrected person
  is shown. With own words among the decisions code cannot know who else was meant: those shots are named, and the person looks;
- the whole chain of scenes is evaluated again (``rc3_state_review.with_scenes``), so the scenes after it are never left standing
  on a state that is gone;
- what else changed and what is newly asked is shown, never hidden.

**One decision, one paid call at most.** The maximum price is worked out before (``price``) from the stored call's own size, holds
for a call that is made once (``once`` of the Gemini adapter), and is what the person agreed to.

Pure but for ``on`` (settings): no store, no clock, no model call.
"""

from __future__ import annotations

import copy
import json
import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from app.core import rc3_first_picture as first
from app.core import rc3_scene_graph as sg
from app.core import rc4_intent_mismatch as mismatch
from app.core import rc4_position_names as names
from app.core import rc4_position_review as positions
from app.core import rc4_staging_versions as versions
from app.prompts import rc4_scene_restage as prompt

SCHEMA = "rc4.scene_restage.v1"
FIELD = "sceneRestaging"  # on a Direction: the latest one, ``{id, sceneId, status, startedAt}``
COLLECTION = "sceneRestagings"  # under it
SPEND = "rc4_scene_restage"  # its name on the ledger and in the spend gate

RUNNING, READY, UNMET, FAILED, OUTDATED, APPROVED, REJECTED, UNDONE = (
    "running", "ready", "unmet", "failed", "outdated", "approved", "rejected", "undone")
MET, NOT_MET, UNSURE, OWN_WORDS = "met", "unmet", "unsure", "own_words"
READ = "read"  # stages 4C and 4D: the data beside the new words has it; whether the sentences tell it, a person reads
NOT_AS_CHOSEN, OTHERS_CHANGED = "not_as_chosen", "others_changed"

_STATE = frozenset({positions.PRESENT, positions.PLACE, positions.POSTURE, positions.DOOR})  # carried from shot to shot
_MOST_OUT, _LEAST_OUT = 65536, 32768
_IN_MARGIN = 1.3


class SceneRestageError(Exception):
    """Why nothing is started or written. ``code`` is the page's."""

    def __init__(self, code: str, message: str, status: int = 409):
        self.code, self.status = code, status
        super().__init__(message)

    def detail(self) -> dict[str, Any]:
        return {"code": self.code, "message": str(self), "errors": []}


def on(settings: Any = None) -> bool:
    """With everything it stands on: the questions (4A), the versions (2F), and the verified staging with its readers."""
    if settings is None:
        from app.config import get_settings

        settings = get_settings()
    return all(getattr(settings, s, False) is True for s in (
        "rc4_scene_restage_enabled", "rc4_position_review_enabled", "rc4_staging_versions_enabled",
        "rc3_constrained_staging_v4_enabled", "rc3_state_v2_readers_enabled"))


def canon(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


# --- what is to be corrected ----------------------------------------------------------------------------------------------


def corrections(doc: dict[str, Any], run: dict[str, Any] | None, scene_id: str | None = None, part: str = positions.STAGING) -> list[dict[str, Any]]:
    """The decisions that wait for the staging (or, ``part``, for Direction's words) to be corrected, of ``scene_id`` or of every scene,
    in the Direction's order. ``now``: what that part has."""
    out, called = [], positions.said_names(run)
    for q in positions.review(doc, run)["questions"]:
        d = q["decision"]
        if q["state"] == positions.WAITING and d["target"] == part and scene_id in (None, q["sceneId"]):
            out.append({"questionId": q["id"], "decisionId": d["decisionId"], "choice": d["choice"], "words": d["words"],
                        "value": d["value"], **{k: q[k] for k in ("sceneId", "shotId", "when", "what", "who", "label", "moments")},
                        "now": q[part]["value"], "name": q["label"] or called.get(q["who"], "")})
    return out


@dataclass
class Scope:
    """What may change. ``shots``: ``{shot: who}``, None for the whole shot; ``events`` the shots whose events may; ``entry`` whom of
    the start of the scene."""

    shots: dict[str, set[str] | None] = field(default_factory=dict)
    events: set[str] = field(default_factory=set)
    entry: set[str] = field(default_factory=set)


def scope(asked: list[dict[str, Any]], graph: dict[str, Any], timed: bool) -> Scope:
    """``graph``: the scene as it is staged. ``timed``: an event can be over in a shot's first picture; without that, what is so there
    is brought by the shot before."""
    shots = sg._scene(graph)["shots"]
    ids, out = [str(s.get("shot_id")) for s in shots], Scope()
    starts = mismatch.walked(graph) if any(c["what"] == positions.IN_PICTURE for c in asked) else []

    def carried(c: dict[str, Any], i: int) -> bool:
        """Whether it needs another state, not only another picture: somebody can be seen from the start only when they are there."""
        if c["what"] != positions.IN_PICTURE:
            return c["what"] in _STATE
        if c["choice"] == positions.WORDS:
            return True  # whether they mean somebody who is not there yet is not known
        return c["value"] in ("yes", "later") and (c["who"] in mismatch._present(starts[i])) != (c["value"] == "yes")

    def may(shot_id: str, c: dict[str, Any], events: bool) -> None:
        if c["choice"] == positions.WORDS:
            out.shots[shot_id] = None
        elif out.shots.setdefault(shot_id, set()) is not None:
            out.shots[shot_id].add(c["who"])
        if events or c["choice"] == positions.WORDS:
            out.events.add(shot_id)
    for c in asked:
        for k, moment in enumerate(c["moments"]):
            i = ids.index(moment["shotId"])
            state = carried(c, i)
            may(ids[i], c, state)
            if moment["when"] == mismatch.START and k == 0 and state:
                if i == 0:
                    out.entry.add(c["who"])
                elif not timed or (shots[i].get("transition_in") or {}).get("kind") == "continuous":
                    may(ids[i - 1], c, True)
    out.shots = {s: out.shots[s] for s in ids if s in out.shots}
    return out


# --- the request ------------------------------------------------------------------------------------------------------------

_PICTURE = {"yes": "is in the picture from its first moment", "later": "is not yet seen in the first picture and comes into view in the shot",
            "no": "is not in the picture"}
_DEPTH = {"fore": "in the foreground", "mid": "in the middle ground", "back": "in the background"}


def told(what: str, value: Any) -> str:
    """A value in words the reply's own fields use."""
    if value is None:
        return "nothing"
    if what == positions.PLACE:
        named = f" ({value['label']})" if value.get("label") else ""
        return f"in the doorway {value['doorway']}{named}" if value.get("doorway") else f"in zone {value['zone']}{named}" if value.get("zone") \
            else f'in the place the direction calls "{value.get("label")}"'
    if what == positions.IN_PICTURE:
        return _PICTURE.get(value, str(value))
    if what == positions.PRESENT:
        return "is there" if value == "yes" else "is not there"
    if what == positions.SIDE:
        return f"at the {value} of the picture" if value != "center" else "at the center of the picture"
    return _DEPTH.get(value, str(value)) if what == positions.DEPTH else str(value)


def stored_request(call: Any) -> dict[str, Any]:
    """The scene's first request as it was recorded, or a refusal: without it only the whole Direction can be made again."""
    asked = (call or {}).get("request") if isinstance(call, dict) else None
    ok = isinstance(asked, dict) and asked.get("provider") == "gemini" and isinstance(asked.get("user"), dict) and \
        isinstance(asked.get("schema"), dict) and isinstance(asked.get("system"), str) and asked.get("model")
    if not ok or not {"scene", "shots", "initial_state"} <= set(asked["user"]):
        raise SceneRestageError("no_request", "What this scene was staged from is not kept. Make the Direction again.")
    return asked


def timed(schema: dict[str, Any]) -> bool:
    """Whether the scene was asked for with what is so in a shot's first picture (``rc3_first_picture``)."""
    return f'"{first.TIMING}"' in json.dumps(schema["properties"]["scene"]["properties"]["shots"])


def asks_names(schema: dict[str, Any]) -> bool:
    return names.ANSWER in schema["properties"]["scene"]["properties"]


def body(record: dict[str, Any]) -> dict[str, Any]:
    """The stored scene without the engine's stamp."""
    return {k: v for k, v in record["graph"].items() if k != "stamp"}


def request(asked: dict[str, Any], record: dict[str, Any], initial_state: dict[str, Any] | None, wanted: list[dict[str, Any]],
            may: Scope) -> dict[str, Any]:
    """The payload. ``asked``: ``stored_request``; ``record``: the scene's stored record; ``initial_state``: what it inherits now,
    None when that is what it was sent."""
    staged, payload = body(record), {k: v for k, v in asked["user"].items() if k not in (prompt.PREVIOUS, "violations")}
    scene = sg._scene(staged)
    ids = [str(s.get("shot_id")) for s in scene.get("shots") or []]
    if [str(s.get("shot_id")) for s in payload["shots"]] != ids:
        raise SceneRestageError("no_request", "The scene has other shots than it was staged from. Make the Direction again.")
    if initial_state is not None and canon(initial_state) != canon(payload["initial_state"]):
        if "inherited_conditions" in payload:  # it goes with the state that was inherited, and with how the scene is evaluated
            raise SceneRestageError("inherits_other", "The scene before this one changed. Make the Direction again.")
        payload["initial_state"] = initial_state
    previous = first.as_asked(staged) if timed(asked["schema"]) else staged
    if asks_names(asked["schema"]):
        said = [{"name": name, "kind": "door" if part == names.DOORS else "room", "ids": sorted([ids] if isinstance(ids, str) else ids or [])}
                for part in (names.ROOMS, names.DOORS) for name, ids in ((record.get(names.KEY) or {}).get(part) or {}).items()]
        previous = {**previous, "scene": {**previous["scene"], names.ANSWER: said}}
    rows = []
    for c in wanted:
        row = {"about": f"{c['who']} ({c['name']})" if c["name"] else c["who"],
               "at": [f"{'at the start' if m['when'] == mismatch.START else 'at the end'} of {m['shotId']}" for m in c["moments"]],
               "kind": c["what"], "now": told(c["what"], c["now"])}
        if c["choice"] == positions.VALUE:
            row["must_be"] = told(c["what"], c["value"])
        rows.append({**row, **({"words": c["words"]} if c["words"] else {})})
    return {**payload, prompt.PREVIOUS: previous, prompt.CORRECTIONS: rows, prompt.SHOTS: list(may.shots), prompt.ENTRY: sorted(may.entry)}


def price(asked: dict[str, Any], payload: dict[str, Any], usage: dict[str, Any] | None, more: int | None = None) -> dict[str, Any]:
    """``{estimateUsd, maxUsd, mostOutput}`` of the one call. ``usage``: what the stored first request took. The maximum is of the
    largest reply the call may write, thinking included, and of an input a third larger than its own size makes it. ``more``: how much
    longer than the stored one its system text is, by itself this stage's block."""
    from app.services import credits

    model = asked["model"]
    if model not in credits.TOKEN_PRICING:
        raise SceneRestageError("no_price", "The price of this scene cannot be worked out. Make the Direction again.")

    def size(user: dict[str, Any], more: int = 0) -> int:
        return len(asked["system"]) + more + len(json.dumps(user, ensure_ascii=False)) + len(json.dumps(asked["schema"]))
    was, now = size(asked["user"]), size(payload, len(prompt.text(True)) + 2 if more is None else more)
    took = {k: int((usage or {}).get(k) or 0) for k in ("inputTokens", "outputTokens", "thinkingTokens")}
    known = took["inputTokens"] > 0 and took["outputTokens"] > 0
    tokens = math.ceil(took["inputTokens"] * now / was) if known else now  # unknown: a token for every character
    wrote = took["outputTokens"] + took["thinkingTokens"] if known else _LEAST_OUT // 2
    most = min(max(_LEAST_OUT, 2 * wrote), _MOST_OUT)
    shots = [len(user.get("shots") or []) for user in (asked["user"], payload)]
    if shots[0] and shots[1] > shots[0]:  # a scene divided into more shots is a longer reply (stage 4D); the maximum holds as it is
        wrote = math.ceil(wrote * shots[1] / shots[0])
    wrote = min(wrote, most)
    return {"estimateUsd": round(credits.get_text_cost(model, tokens, wrote), 4),
            "maxUsd": math.ceil(credits.get_text_cost(model, math.ceil(tokens * _IN_MARGIN), most) * 100) / 100, "mostOutput": most}


# --- what is kept of the reply ----------------------------------------------------------------------------------------------


def _rows(was: Iterable[Any], now: Iterable[Any], who: set[str], key: str = "entity_id") -> list[Any]:
    """``was`` with the rows of ``who`` as ``now`` has them; a new one goes last."""
    new = {r.get(key): r for r in now if isinstance(r, dict) and r.get(key) in who}
    out = [new.pop(r.get(key), None) if r.get(key) in who else r for r in was]
    return [r for r in out if r is not None] + list(new.values())


def _with(was: Iterable[Any], now: Iterable[Any], who: set[str]) -> list[Any]:
    """The same for rows that name one person and what they are with; one person can have several, each keeps its turn."""
    def theirs(row: dict[str, Any]) -> bool:
        return row.get("entity_id") in who or row.get("with") in who
    new = iter([r for r in now if theirs(r)])
    out = [next(new, None) if theirs(r) else r for r in was]
    return [r for r in out if r is not None] + list(new)


def _about(event: dict[str, Any], who: set[str]) -> bool:
    return bool(who & {event.get("actor"), event.get("target"), *(c.get("entity_id") for c in event.get("characters") or [])})


def _carried_by(props: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Who has each thing: in the hand, worn, or inside another thing they have."""
    def holder(prop_id: str) -> Any:
        been: set[str] = set()
        while (inside := (props.get(prop_id) or {}).get("contained_in")) and prop_id not in been:
            been.add(prop_id)
            prop_id = str(inside)
        return (props.get(prop_id) or {}).get("holder")
    return {i: holder(i) for i in props}


def merged(staged: dict[str, Any], reply: dict[str, Any], may: Scope, asks_timing: bool) -> dict[str, Any]:
    """The scene ``staged`` (``body``) with what ``may`` change taken from ``reply``. A reply that is not this scene is refused."""
    reply = names.taken_off(reply)[0]
    old, new = sg._scene(staged), sg._scene(first.as_asked(first.settled(reply)) if asks_timing else reply)
    old = sg._scene(first.as_asked(staged)) if asks_timing else old
    ids = [str(s.get("shot_id")) for s in old["shots"]]
    if [str(s.get("shot_id")) for s in new.get("shots") or [] if isinstance(s, dict)] != ids:
        raise SceneRestageError("not_usable", "The reply does not have the scene's shots.")
    shots = []
    for was, now in zip(old["shots"], new["shots"], strict=True):
        shot_id = str(was["shot_id"])
        if shot_id not in may.shots:
            shots.append(was)
            continue
        who = may.shots[shot_id]
        if who is None:  # a person's own words: whom they mean is not known, how the shot is cut to is not theirs
            shots.append({**now, "transition_in": was["transition_in"]} if "transition_in" in was else now)
            continue
        kept = {**was, "in_frame": _rows(was.get("in_frame") or [], now.get("in_frame") or [], who),
                "performances": _rows(was.get("performances") or [], now.get("performances") or [], who)}
        if (was.get("camera") or {}).get("toward") in who and not any(i.get("entity_id") == was["camera"]["toward"] for i in kept["in_frame"]):
            kept["camera"] = now.get("camera")  # it looked at somebody who is not in the picture any more
        if shot_id in may.events:
            kept["events"] = now.get("events") or []
            for part in (first.CONTACTS, first.NOT_STAGED):
                if part in was:
                    kept[part] = _with(was[part], now.get(part) or [], who)
        shots.append(kept)
    entry = {**old["entry"]}
    if may.entry:
        now = new.get("entry") or {}
        entry["characters"] = _rows(entry.get("characters") or [], now.get("characters") or [], may.entry)
        entry["openings"] = _rows(entry.get("openings") or [], now.get("openings") or [], may.entry, "opening_id")
        # what they hold goes with them; what anybody else holds stays
        mine, theirs = set(), set()
        for part in (entry, now):
            carried = _carried_by({str(p.get("prop_id")): p for p in part.get("props") or []})
            mine |= {i for i, holder in carried.items() if holder in may.entry}
            theirs |= {i for i, holder in carried.items() if part is entry and holder and holder not in may.entry}
        entry["props"] = _rows(entry.get("props") or [], now.get("props") or [], mine - theirs, "prop_id")
    out = {**staged, "scene": {**old, "entry": entry, "shots": shots}}
    out = first.settled(out) if asks_timing else out
    # As the model writes them: what the engine notes at one event from what comes after it is no change of that shot.
    was = {str(s["shot_id"]): s for s in old["shots"]}
    for shot in sg._scene(first.as_asked(out) if asks_timing else out)["shots"]:
        if str(shot["shot_id"]) not in may.shots and canon(shot) != canon(was[str(shot["shot_id"])]):
            raise SceneRestageError(OTHERS_CHANGED, "The result would change a shot nobody asked to change.")
    return out


def as_record(stored: dict[str, Any], graph: dict[str, Any], model: str) -> dict[str, Any]:
    """The scene's record to evaluate: the stored one with ``graph`` in its place. The engine writes what it finds in it; no repair
    was made of this one, so the refused repair of the earlier scene goes with that scene."""
    stamp = stored["graph"].get("stamp")
    validation = {**(stored.get("stateValidation") or {}), "findings": [],
                  "repairs": {"model": {"attempted": False, "accepted": None, "rejectedFor": None}}}
    return {**{k: v for k, v in stored.items() if k != "repairError"}, "graph": {**copy.deepcopy(graph), "stamp": copy.deepcopy(stamp)},
            "violations": [], "repaired": False, "error": None, "model": {"provider": "gemini", "model": model}, "stateValidation": validation}


# --- what came back ---------------------------------------------------------------------------------------------------------


def _held(doc: dict[str, Any], c: dict[str, Any], scene: positions._Scene) -> tuple[str, bool]:
    """Whether the decision is so in ``scene`` (staged again; ``doc`` with it), and whether it is only on its way there. A chosen value
    is Direction's own (``positions.targets``; since stage 4C also one it was given), so its comparison answers it; the place of somebody
    who is only out of the picture is no value of Direction's, and is looked up in the staging. Where that says nothing at all, there is nothing left
    to compare, as of somebody who is gone: done only if that is what was chosen, never "cannot be told"."""
    if c["choice"] == positions.WORDS:
        return OWN_WORDS, False
    found, on_its_way = [], False
    for m in c["moments"]:
        facts = [f for f in mismatch.of_shot(doc, m["shotId"]) or []
                 if (f["when"], f["what"], str(f["who"])) == (m["when"], c["what"], c["who"])]
        on_its_way |= any(f.get("why") == mismatch.UNDER_WAY for f in facts)
        staged = scene.staged(scene.ids.index(m["shotId"]), m["when"], c["what"], c["who"])
        gone = mismatch.AGREE if positions._same(c["what"], staged, c["value"]) else mismatch.DIFFER
        if any(f.get("why") == mismatch.OUT_OF_SIGHT for f in facts):  # Direction tells no place to compare with, only the choice does
            facts = []
        found += [f["status"] for f in facts] or [gone]
        spot = c["value"].get("zone") if c["what"] == positions.PLACE else None
        if spot and found[-1] == mismatch.AGREE and (scene.staged(scene.ids.index(m["shotId"]), m["when"], c["what"], c["who"]) or {}).get("zone") != spot:
            found.append(mismatch.UNKNOWN)  # the right room, and not the spot that was picked in it (stage 4C)
    result = NOT_MET if mismatch.DIFFER in found else UNSURE if mismatch.UNKNOWN in found else MET
    return result, on_its_way and result == MET


def _state_of_others(state: dict[str, Any], who: set[str]) -> str:
    """A state without ``who`` and what is theirs, with what is inside it."""
    carried = _carried_by(state.get("props") or {})
    props = {k: v for k, v in (state.get("props") or {}).items() if carried[k] not in who}
    return canon({**state, "characters": {k: v for k, v in (state.get("characters") or {}).items() if k not in who}, "props": props,
                   **{part: {k: v for k, v in (state.get(part) or {}).items() if k not in who} for part in ("openings", "openingsV2")}})


def _others_in(was: positions._Scene, now: positions._Scene, who: set[str], but: Iterable[str] = ()) -> list[str]:
    """The shots, ``but`` those that may change, where anybody else is somewhere else or otherwise."""
    return [s for i, s in enumerate(was.ids) if s not in but and any(
        _state_of_others(was.states[when][i], who) != _state_of_others(now.states[when][i], who) for when in (mismatch.START, mismatch.END))]


def _things(pairs: Iterable[tuple[positions._Scene, positions._Scene]], who: set[str]) -> list[dict[str, Any]]:
    """What ``who`` have, or had, that is otherwise after it: gained, gone, or carried in another way. ``{who, thing, shots}``. Never a
    reason to refuse (somebody who leaves takes their things along), but always said."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for was, now in pairs:
        for i, shot_id in enumerate(was.ids):
            for when in (mismatch.START, mismatch.END):
                had, has = (s.states[when][i].get("props") or {} for s in (was, now))
                by, to = _carried_by(had), _carried_by(has)
                for thing in dict.fromkeys([*had, *has]):
                    whose = by.get(thing) if by.get(thing) in who else to.get(thing) if to.get(thing) in who else None
                    a, b = had.get(thing), has.get(thing)
                    if whose and (a is None or b is None or any(a.get(k) != b.get(k) for k in ("holder", "carry", "contained_in"))):
                        said = out.setdefault((whose, thing), {"who": whose, "thing": str((b or a or {}).get("description") or ""), "shots": []})
                        said["shots"] += [shot_id] if shot_id not in said["shots"] else []
    return list(out.values())


def _seen(scene: positions._Scene) -> dict[tuple[str, str, str, str], Any]:
    """Everything of a scene a person can be shown: who is where and how, and every door, in the first picture and at the end."""
    out = {}
    for i, shot_id in enumerate(scene.ids):
        for when in (mismatch.START, mismatch.END):
            for what in (positions.IN_PICTURE, positions.SIDE, positions.DEPTH, positions.PRESENT, positions.PLACE, positions.POSTURE):
                if when == mismatch.END and what in positions._OF_ONE_PICTURE:
                    continue
                for who in scene.names:
                    out[shot_id, when, what, who] = scene.staged(i, when, what, who)
            for door in scene.ways:
                out[shot_id, when, positions.DOOR, door] = scene.staged(i, when, positions.DOOR, door)
    return out


def _rewritten(was: list[dict[str, Any]], now: list[dict[str, Any]], who: set[str]) -> list[str]:
    """The shots where an action that is not about ``who`` is written otherwise: read, not understood, so it is only said."""
    def others(shot: dict[str, Any]) -> list[dict[str, Any]]:
        return [e for e in shot.get("events") or [] if not _about(e, who)]
    return [str(a["shot_id"]) for a, b in zip(was, now, strict=True) if others(a) != others(b)]


def _brief(q: dict[str, Any]) -> dict[str, Any]:
    return {**{k: q[k] for k in ("sceneId", "shotId", "when", "what", "who", "label")},
            "direction": q["direction"]["value"], "staging": q["staging"]["value"]}


def judge(doc: dict[str, Any], fields: dict[str, Any], run: dict[str, Any] | None, scene_id: str, asked: list[dict[str, Any]],
          may: Scope) -> dict[str, Any]:
    """What a person is shown of ``fields`` (``rc3_state_review.with_scenes``) beside ``doc``, and whether it may be approved."""
    after = {**doc, **fields}

    def scene(d: dict[str, Any], sid: str) -> positions._Scene:
        return positions._Scene(d["sceneGraphs"][sid]["graph"], names.of_graph(d, d["sceneGraphs"][sid]["graph"]))
    was, now = scene(doc, scene_id), scene(after, scene_id)
    held = {c["questionId"]: _held(after, c, now) for c in asked}
    kept = [{"questionId": c["questionId"], "decisionId": c["decisionId"], "result": held[c["questionId"]][0], "underWay": held[c["questionId"]][1],
             "now": now.staged(now.ids.index(c["shotId"]), c["when"], c["what"], c["who"]),
             **{k: c[k] for k in ("shotId", "when", "what", "who", "label", "words", "value", "moments")}, "before": c["now"]} for c in asked]
    who, own_words = {c["who"] for c in asked}, any(c["choice"] == positions.WORDS for c in asked)
    # the scenes after it too: they begin as it ends
    later = [(scene(doc, sid), scene(after, sid)) for sid, record in after["sceneGraphs"].items()
             if sid != scene_id and (record or {}).get("graph") and canon(record) != canon(doc["sceneGraphs"].get(sid))]
    others = _others_in(was, now, who, may.shots) + [s for a, b in later for s in _others_in(a, b, who)]
    wanted = {(m["shotId"], m["when"], c["what"], c["who"]) for c in asked for m in c["moments"]}
    before, seen = _seen(was), _seen(now)
    also = [{"shotId": k[0], "when": k[1], "what": k[2], "who": k[3], "before": before.get(k), "after": seen.get(k),
             "label": now.ways[k[3]].name if k[3] in now.ways else ""}
            for k in dict.fromkeys([*before, *seen]) if k not in wanted and canon(before.get(k)) != canon(seen.get(k))]
    had = {q["id"]: q["basis"] for q in positions.questions(doc, run)["questions"]}
    done = {c["questionId"] for c in asked}
    new = [_brief(q) for q in positions.questions(after, run)["questions"] if q["id"] not in done and had.get(q["id"]) != q["basis"]]
    record = versions.record_for(after["sceneGraphs"], after.get("direction"), doc)["shots"]
    stored = (versions.known(doc) or versions.record_for(doc["sceneGraphs"], doc.get("direction")))["shots"]
    why = NOT_AS_CHOSEN if any(k["result"] == NOT_MET for k in kept) else OTHERS_CHANGED if others and not own_words else None
    return {"status": UNMET if why else READY, "why": why, "corrections": kept, "othersIn": others, "alsoChanged": also, "things": _things([(was, now), *later], who), "rewritten": _rewritten(was.shots, now.shots, who),
            "newQuestions": new, "shots": [s for s, d in record.items() if stored.get(s) != d]}
