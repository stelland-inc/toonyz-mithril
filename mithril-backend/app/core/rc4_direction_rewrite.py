"""Spatial ownership, stage 4C: the words of a few shots of Direction written again as a person decided (``rc4_direction_rewrite_enabled``,
off everywhere and in no profile).

Where a person decided that Direction's own words are wrong (stage 4A, target ``direction``), stage 4B has nothing to do: the staging is
right, or is to follow words that are not written yet. Here those decisions of one scene go to the model together, in one call. The
price, the one call, the approval and the undo are stage 4B's (``app/services/rc4_scene_restage.py``).

**What may change.** Of the shots a decision is about, the words that tell where people and doors are (``prompt.TEXTS`` and what the
acting has each person do) and the positions beside them. The reply has no field for anything else, and code copies nothing else out of it
(``rewritten``): the shot's ID, its script lines, its purpose, its length, who acts in it, and every other shot are the ones that
were there. A shot whose correction needs a cut, another shot or other script lines is said to be so (``NEEDS_SPLIT``) and left as it is.

**What is checked** (``judge``), by code alone, before a person is shown the result and again when they approve it:
- the chosen value is what Direction's data has now, and a sentence of that very moment was changed for it. Where the sentence plainly says
  another thing it is refused. That it tells the choice is never said by code (``rc4_words_read``): the person is given the sentence of
  each of its moments to read (``READ``, ``sentences``);
- nobody else and no other door is told to be elsewhere or otherwise, or newly told of. Data about them that says more or less than before
  while no new sentence names them is put back as it was (``rewritten``);
- a new sentence that says another thing of somebody or a door nobody decided about than the data has is refused, and every other sentence
  that came or went and is not surely about what was decided alone is named (``alsoSaid``), for the person to look at;
- what is said aloud is still there, word for word (``taken``);
- the whole Direction passes the checks an edit by hand passes (``checks``): what the new words break is a refusal;
- every changed sentence is shown beside the one before, with what is newly asked.

**The staging is kept.** It was made from the earlier words, and the person looked at both: ``sceneGraphDigest`` follows the new words, and
the answers given about that staging go on counting (``rc3_state_review.EARLIER_DIGESTS``). Where the staging is still to follow, because
neither side had the chosen value, the decision goes on to wait for the staging (``carried``), so nobody is asked twice. A decision
about something the new words did not touch stays as well.

Pure but for ``on`` (settings) and ``checks`` (its switches): no store, no clock, no model call.
"""

from __future__ import annotations

import copy
import json
import math
import re
from collections import Counter
from typing import Any

from app.core import (
    rc3_direction,
    rc3_direction_editor,
    rc3_scene_entry,
    rc3_script,
    rc3_state_review,
    rc3_workflow,
)
from app.core import rc4_direction_positions as pos
from app.core import rc4_intent_mismatch as mismatch
from app.core import rc4_position_names as names
from app.core import rc4_position_review as positions
from app.core import rc4_scene_restage as restage
from app.core import rc4_words_read as reading
from app.core.rc4_scene_restage import (
    MET,
    NOT_MET,
    OWN_WORDS,
    READ,
    UNSURE,
    SceneRestageError,
    canon,
)
from app.prompts import rc4_direction_rewrite as prompt
from app.prompts.rc3 import contracts

PART = positions.DIRECTION
NEEDS_SPLIT, CHECK_FAILED = "needs_split", "check_failed"

_TOKENS_FOR_ALL, _TOKENS_FOR_A_SHOT = 24576, 2048  # the most a reply may take, thinking included
_LEAST_OUT, _MOST_OUT = 32768, 65536
_USUAL, _USUAL_FOR_A_SHOT = 6000, 1500
_KINDS = (positions.IN_PICTURE, positions.SIDE, positions.DEPTH, positions.PRESENT, positions.PLACE, positions.POSTURE)


def on(settings: Any = None) -> bool:
    """With all that stage 4B stands on, itself included: the staging often has to follow the new words."""
    if settings is None:
        from app.config import get_settings

        settings = get_settings()
    return getattr(settings, "rc4_direction_rewrite_enabled", False) is True and restage.on(settings)


def corrections(doc: dict[str, Any], run: dict[str, Any] | None, scene_id: str | None = None) -> list[dict[str, Any]]:
    return restage.corrections(doc, run, scene_id, PART)


def shots_of(wanted: list[dict[str, Any]], direction: dict[str, Any]) -> list[str]:
    """The shots that may be written again, in the Direction's order."""
    asked = {m["shotId"] for c in wanted for m in c["moments"]}
    return [str(s.get("shot_id")) for s in direction.get("shots") or [] if str(s.get("shot_id")) in asked]


def _scene(doc: dict[str, Any], scene_id: str) -> positions._Scene:
    graph = doc["sceneGraphs"][scene_id]["graph"]
    return positions._Scene(graph, names.of_graph(doc, graph))


# --- the request ------------------------------------------------------------------------------------------------------------


def _called(value: Any, scene: positions._Scene, plan: dict[str, Any] | None) -> str:
    """A place of the staging as Direction can name it: the plan's ID, the name Direction has for it, else how the staging describes it."""
    linked = scene.said_names or {}
    if value.get("doorway"):
        way = value["doorway"]
        own = way if way in ((plan or {}).get("doors") or {}) else next((n for n, i in (linked.get(names.DOORS) or {}).items() if i == way), None)
        return f"in the doorway {own or value.get('label')}" + (f" ({value['label']})" if own and value.get("label") else "")
    zone, spot = value.get("zone"), str(value.get("label") or "")
    room = ((plan or {}).get("rooms") or {}).get(str(zone)) or \
        min((n for n, ids in (linked.get(names.ROOMS) or {}).items() if zone in ids), key=lambda n: len(linked[names.ROOMS][n]), default=None)  # the closest name
    if room is None:
        return f"at this spot: {spot}"
    return f"in the room {room}" + (f", at this spot: {spot}" if spot and spot != room else "")


def _told(what: str, value: Any, scene: positions._Scene, plan: dict[str, Any] | None) -> str:
    if what == positions.PLACE and value is not None:
        return _called(value, scene, plan) if value.get("zone") or value.get("doorway") else f"in {value.get('label')}"
    return restage.told(what, value)


def _shot_told(shot: dict[str, Any], data: dict[str, Any] | None) -> dict[str, Any]:
    kept = {k: shot.get(k) for k in ("shot_id", "primary_beat_ids", "purpose", *prompt.TEXTS)}
    kept[prompt.ACTING] = [{k: a.get(k) for k in ("actor_ref", "instruction")} for a in shot.get("acting") or []]
    return {**kept, **({prompt.POSITIONS: pos.as_told(data)} if data else {})}


def rows(doc: dict[str, Any], scene_id: str, wanted: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The corrections as the model is told them."""
    scene, plan, out = _scene(doc, scene_id), ((doc.get(pos.KEY) or {}).get("plans") or {}).get(scene_id), []
    for c in wanted:
        about = f"{c['who']} ({c['name']})" if c["name"] and c["what"] != positions.DOOR else c["who"]
        if c["what"] == positions.DOOR and c["who"] not in ((plan or {}).get("doors") or {}):  # the staging's ID means nothing here
            about = next((n for n, i in ((scene.said_names or {}).get(names.DOORS) or {}).items() if i == c["who"]), None) or c["name"] or c["who"]
        row = {"about": about, "at": [f"{'at the start' if m['when'] == mismatch.START else 'at the end'} of {m['shotId']}" for m in c["moments"]],
               "kind": c["what"], "now": _told(c["what"], c["now"], scene, plan)}
        if c["choice"] == positions.VALUE:
            row["must_be"] = _told(c["what"], c["value"], scene, plan)
        out.append({**row, **({"words": c["words"]} if c["words"] else {})})
    return out


def request(doc: dict[str, Any], run: dict[str, Any] | None, scene_id: str, wanted: list[dict[str, Any]]) -> dict[str, Any]:
    """The payload: the shots to write again and the ones right before and after them, their script lines, the names in use, and the
    corrections."""
    direction = doc["direction"]
    shots = [s for s in direction.get("shots") or [] if str(s.get("scene_id")) == scene_id]
    ids, asked = [str(s.get("shot_id")) for s in shots], shots_of(wanted, direction)
    near = {k + d for k, i in enumerate(ids) if i in asked for d in (-1, 0, 1)}
    sent = [s for k, s in enumerate(shots) if k in near]
    data = {i: pos.of_shot(doc, i) for i in ids}
    plan = ((doc.get(pos.KEY) or {}).get("plans") or {}).get(scene_id)
    beats = {b for s in sent for b in s.get("primary_beat_ids") or []}
    script = next((s for s in ((run or {}).get("script") or {}).get("scenes") or [] if str(s.get("scene_id")) == scene_id), {})
    called = positions.said_names(run)
    people = dict.fromkeys(str(w) for s in sent for w in (*(a.get("actor_ref") for a in s.get("acting") or []),
                                                          *(p["who"] for when in (pos.START, pos.END) for p in (data[str(s["shot_id"])] or {}).get(when, {}).get("people") or [])))
    people.update(dict.fromkeys(c["who"] for c in wanted if c["what"] != positions.DOOR))
    if plan:
        rooms, doors = [{"room_id": k, "name": v} for k, v in plan["names"].items()], [{"opening_id": k, "name": v} for k, v in plan["doors"].items()]
    else:
        used = names.asked({"shots": {i: d for i, d in ((i, _bare(x)) for i, x in data.items()) if d}}, {"shots": shots}).get(scene_id) or {}
        rooms, doors = used.get(names.ROOMS) or [], used.get(names.DOORS) or []
    return {"scene": {"scene_id": scene_id, "location_ref": script.get("location_ref"), "script": [
                {k: b.get(k) for k in ("beat_id", "type", "text", "actor_refs") if b.get(k)} for b in script.get("beats") or [] if b.get("beat_id") in beats]},
            "names": {"people": {w: called.get(w, "") for w in people if w and w != "None"}, "rooms": rooms, "doors": doors},
            prompt.SHOTS: [_shot_told(s, data[str(s["shot_id"])]) for s in sent], prompt.CORRECTIONS: rows(doc, scene_id, wanted), prompt.REWRITE: asked}


def _bare(data: dict[str, Any] | None) -> dict[str, Any] | None:
    return {when: data[when] for when in (pos.START, pos.END)} if data else None


def price(model: str, payload: dict[str, Any], camera: bool = False) -> dict[str, Any]:
    """``{estimateUsd, maxUsd, mostOutput}`` of the one call. At most: a token for every character that is sent, and the largest reply
    the call may write, thinking included."""
    from app.services import credits

    if model not in credits.TOKEN_PRICING:
        raise SceneRestageError("no_price", "The price of this cannot be worked out. Make the Direction again.")
    sent = len(prompt.text(camera)) + len(json.dumps(payload, ensure_ascii=False)) + len(json.dumps(prompt.schema(camera)))
    shots = len(payload[prompt.REWRITE])
    most = min(max(_LEAST_OUT, _TOKENS_FOR_ALL + _TOKENS_FOR_A_SHOT * shots), _MOST_OUT)
    return {"estimateUsd": round(credits.get_text_cost(model, sent // 2, _USUAL + _USUAL_FOR_A_SHOT * shots), 4),
            "maxUsd": math.ceil(credits.get_text_cost(model, sent, most) * 100) / 100, "mostOutput": most}


# --- what is kept of the reply ----------------------------------------------------------------------------------------------

_ALOUD = re.compile(r"""\"([^"]+)\"|“([^”]+)”|「([^」]+)」|『([^』]+)』|«([^»]+)»|(?<!\w)‘([^‘]+?)’(?!\w)|(?<!\w)'([^\n]+?)'(?!\w)""")


def aloud(*said: Any) -> list[str]:
    """What stands between quotation marks, in order. A full stop or comma may stand inside or outside of them."""
    return [" ".join(next(g for g in m.groups() if g).split()).rstrip(".,。") for text in said for m in _ALOUD.finditer(str(text or ""))]


def taken(direction: dict[str, Any], reply: dict[str, Any], asked: list[str]) -> dict[str, Any]:
    """``{shot_id: {the texts, acting: [instruction], positions}}``: of the reply, what may be written again. Other shots than those asked
    for, other people acting, or an emptied text make it no answer to this; a shot that cannot tell it is said to be so."""
    was = {str(s.get("shot_id")): s for s in direction.get("shots") or []}
    said = [s for s in reply.get(prompt.SHOTS) or [] if isinstance(s, dict)]
    if sorted(str(s.get("shot_id")) for s in said) != sorted(asked):
        raise SceneRestageError("not_usable", "The reply does not have the shots that were asked for.")
    told = {str(s["shot_id"]): str(s.get(prompt.TELLABLE) or "").strip().lower() for s in said}
    if any(t.startswith("no") for t in told.values()):
        raise SceneRestageError(NEEDS_SPLIT, "This cannot be told within the shot. The scene has to be divided into shots again.")
    if any(not t.startswith("yes") for t in told.values()):
        raise SceneRestageError("not_usable", "The reply does not say whether it could be told.")
    out = {}
    for shot in said:
        shot_id = str(shot["shot_id"])
        old, acting = was[shot_id], shot.get(prompt.ACTING) or []
        if [a.get("actor_ref") for a in acting] != [a.get("actor_ref") for a in old.get("acting") or []]:
            raise SceneRestageError("not_usable", "The reply has other people act in the shot.")
        texts = {k: str(shot.get(k) or "") for k in prompt.TEXTS}
        pairs = [(old.get(k), v) for k, v in texts.items()] + [(a.get("instruction"), b.get("instruction")) for a, b in zip(old.get("acting") or [], acting, strict=True)]
        if any(str(a or "").strip() and not str(b or "").strip() for a, b in pairs):
            raise SceneRestageError("not_usable", "The reply leaves a text of the shot empty.")
        fewer = any(0 < Counter(aloud(b))[line] < times for a, b in pairs[:len(texts)] for line, times in Counter(aloud(a)).items())
        if fewer or any(aloud(a) != aloud(b) for a, b in pairs[len(texts):]) or set(aloud(*(a for a, _ in pairs))) != set(aloud(*(b for _, b in pairs))):
            raise SceneRestageError("not_usable", "The reply changes what is said aloud.")
        out[shot_id] = {**texts, prompt.ACTING: [str(a.get("instruction") or "") for a in acting], prompt.POSITIONS: shot.get(prompt.POSITIONS)}
    return {i: out[i] for i in asked}


def _about(wanted: list[dict[str, Any]]) -> tuple[dict[str, set[str]], set[str]]:
    """``({shot: whom or which door a decision there is about}, the shots somebody told of in their own words)``. Own words may mean anybody."""
    who: dict[str, set[str]] = {}
    for c in wanted:
        for m in c["moments"]:
            who.setdefault(m["shotId"], set()).add(c["who"])
    return who, {m["shotId"] for c in wanted if c["choice"] == positions.WORDS for m in c["moments"]}


def _put_back(doc: dict[str, Any], after: dict[str, Any], run: dict[str, Any], scene: positions._Scene, shot_id: str, asked: set[str]) -> None:
    """The data about everybody and every door the decisions are not about, as it was, where it only says more or less than before and no new
    sentence names them. What is otherwise stays, for ``judge`` to refuse."""
    old, new = pos.of_shot(doc, shot_id), pos.of_shot(after, shot_id)
    if old is None or new is None:
        return
    shots = [next(s for s in d["direction"]["shots"] if str(s.get("shot_id")) == shot_id) for d in (doc, after)]
    fresh = reading.newly_said(*shots, prompt.TEXTS)
    people = reading.people_in(after, shot_id, positions.said_names(run), scene.names, [p["who"] for d in (old, new) for w in (pos.START, pos.END) for p in d[w]["people"]])
    was, now = _told_all(doc, scene, [shot_id]), _told_all(after, scene, [shot_id])
    kept = after[pos.KEY]["shots"][shot_id]
    for when in (pos.START, pos.END):
        before = {p["who"]: p for p in old[when]["people"]}
        there = {p["who"]: p for p in new[when]["people"]}
        for who in {*before, *there} - asked:
            keys = [(shot_id, when, what, who) for what in _KINDS]
            if before.get(who) == there.get(who) or reading.names(fresh, people, who) or any(
                    _contradicts(doc, after, scene, k, was.get(k), now.get(k)) for k in keys):
                continue
            there = {k: p for k, p in there.items() if k != who} | ({who: before[who]} if who in before else {})
        order = {w: k for k, w in enumerate([*before, *there])}
        kept[when]["people"] = [copy.deepcopy(p) for _, p in sorted(there.items(), key=lambda x: order[x[0]])]
        if not any(reading.words.said_doors(t) for t in fresh):
            doors = {w: mismatch._told_doors(d[when]["doors"], scene.openings, d["plan"], scene.said_names) for w, d in (("was", old), ("now", new))}
            if not asked & {*doors["was"], *doors["now"]} and not any(doors["now"].get(k, v) != v for k, v in doors["was"].items()):
                kept[when]["doors"] = copy.deepcopy(old[when]["doors"])


def rewritten(doc: dict[str, Any], run: dict[str, Any] | None, new: dict[str, Any], wanted: list[dict[str, Any]]) -> dict[str, Any]:
    """The Direction document with the shots of ``new`` (``taken``) written again, and what names its words following them. Whoever a
    decision is about and comes into the picture has their approved picture sent with the shot, as a new Direction would."""
    about, free = _about(wanted)
    who = set().union(*about.values())
    direction, run = copy.deepcopy(doc["direction"]), run or {}
    cards = rc3_direction._asset_index(doc.get("assets") or [], "character")
    for shot in direction["shots"]:
        if (told := new.get(str(shot.get("shot_id")))) is None:
            continue
        # A text that was not there and still says nothing stays as it was: absent is not empty.
        shot.update({k: told[k] for k in prompt.TEXTS if told[k] or shot.get(k)})
        for entry, instruction in zip(shot.get("acting") or [], told[prompt.ACTING], strict=True):
            if instruction or entry.get("instruction"):
                entry["instruction"] = instruction
    kept = copy.deepcopy(pos.rewritten(doc[pos.KEY], direction, {i: n[prompt.POSITIONS] for i, n in new.items()}, run.get("script") or {}, run.get("storyPack")))
    for shot_id in new:
        if shot_id not in free:
            scene_id = str(next(s for s in direction["shots"] if str(s.get("shot_id")) == shot_id).get("scene_id"))
            _put_back(doc, {**doc, "direction": direction, pos.KEY: kept}, run, _scene(doc, scene_id), shot_id, about.get(shot_id) or set())
    for shot in direction["shots"]:
        if (shot_id := str(shot.get("shot_id"))) not in new or shot_id not in kept["shots"]:
            continue
        shown = [p["who"] for p in kept["shots"][shot_id][pos.START]["people"] if p["who"] in who and p.get("seen") in ("yes", "partly", "later")]
        have = list(shot.get("asset_ids") or [])
        more = [cards[w] for w in shown if w in cards and cards[w] not in have]
        if more:
            first = next((k for k, a in enumerate(have) if not str(a).startswith("CHAR:")), len(have))
            shot["asset_ids"] = [*have[:first], *more, *have[first:]]
    digest = rc3_direction.direction_digest(direction)
    earlier = [d for d in [*(doc.get(rc3_state_review.EARLIER_DIGESTS) or []), doc["directionDigest"]] if d != digest]
    return {**doc, "direction": direction, "directionDigest": digest, "sceneGraphDigest": digest, pos.KEY: kept,
            rc3_state_review.EARLIER_DIGESTS: earlier}


def checks(doc: dict[str, Any], after: dict[str, Any], run: dict[str, Any]) -> dict[str, Any]:
    """The fields of the checks an edit by hand is given, or a refusal for what the new words add to them."""
    script, assets = run.get("script") or {}, doc.get("assets") or []
    rules = {"shot_rules": True, "brief": run.get("brief")} if rc3_direction_editor.shot_rules(doc) else {}
    was, now = (rc3_direction.run_check_direction(d["direction"], script, assets, **rules) for d in (doc, after))
    valid, still = (rc3_script.validate("direction", contracts.wrap(d["direction"])) for d in (doc, after))
    added = [*rc3_workflow.edit_check(valid, still), *rc3_workflow.edit_check([*was, *(doc.get("checkErrors") or [])], now)]
    if added:
        raise SceneRestageError(CHECK_FAILED, f"The new words fail the checks of a Direction: {', '.join(added[:5])}")
    cleared = set(was) - set(now)
    out: dict[str, Any] = {"checkErrors": [e for e in doc.get("checkErrors") or [] if e not in cleared]}
    if "bindingDetails" in doc:
        from app.core import rc3_background_binding

        out["bindingDetails"] = rc3_background_binding.direction_check(after["direction"], script, assets)[1]
    return out


# --- what came back ---------------------------------------------------------------------------------------------------------


def _held_at(c: dict[str, Any], data: dict[str, Any] | None, scene: positions._Scene, when: str) -> str:
    """Whether Direction's data tells the chosen value at one moment. The data is all that code can check, so what it leaves out or tells in
    another word is not told; ``UNSURE`` is only a name of a room or door that code cannot tie to the staging."""
    if data is None:
        return UNSURE
    what, who, value = c["what"], c["who"], c["value"]
    if what == positions.DOOR:
        told = mismatch._told_doors(data[when]["doors"], scene.openings, data["plan"], scene.said_names).get(who)
        return MET if told == value else UNSURE if told is None and data[when]["doors"] else NOT_MET
    p = next((p for p in data[when]["people"] if p["who"] == who), None)
    if p is None:
        return UNSURE if (what, value) in ((positions.IN_PICTURE, "no"), (positions.PRESENT, "no")) else NOT_MET
    if what == positions.PLACE:
        if value.get("doorway"):
            way = mismatch._way(p["doorway"], scene.openings, data["plan"], scene.said_names) if p["doorway"] else None
            return MET if way and way.id == value["doorway"] else UNSURE if p["doorway"] and way is None else NOT_MET
        if p["doorway"] or not p["place"]:
            return NOT_MET
        status = mismatch._room(p, value["zone"], scene.zones, scene.openings, data["plan"], scene.said_names)[0] if value.get("zone") else mismatch.UNKNOWN
        return {mismatch.AGREE: MET, mismatch.DIFFER: NOT_MET}.get(status, UNSURE)
    if what == positions.POSTURE:
        read = rc3_scene_entry._STAGED
        told = str(p["posture"] or "").lower()
        return MET if told and (told == str(value).lower() or read.get(told) is not None and read.get(told) == read.get(value)) else NOT_MET
    told = {positions.IN_PICTURE: {"partly": "yes"}.get(p.get("seen"), p.get("seen")), positions.PRESENT: {True: "yes", False: "no"}.get(p["here"]),
            positions.SIDE: p.get("side"), positions.DEPTH: p.get("depth")}[what]
    return MET if told == value else NOT_MET


def _sentences(after: dict[str, Any], c: dict[str, Any]) -> list[dict[str, Any]]:
    """What a person reads to see whether a choice is told: everything the shot says of its moments as it is now, changed or not. What
    anybody does leads to the end, and can move somebody else."""
    if c["choice"] == positions.WORDS:
        return []  # what they mean may stand anywhere; the texts beside it show all that changed
    shots = {str(s.get("shot_id")): s for s in after["direction"]["shots"]}
    out = []
    for m in c["moments"]:
        shot, start = shots[m["shotId"]], m["when"] == mismatch.START
        said = [("entry_state" if start else "exit_state", None, shot.get("entry_state" if start else "exit_state"))]
        said += [("composition", None, shot.get("composition"))] if start else [(prompt.ACTING, a.get("actor_ref"), a.get("instruction")) for a in shot.get("acting") or []]
        out += [{"shotId": m["shotId"], "field": f, "who": w, "text": str(text or "")} for k, (f, w, text) in enumerate(said) if text or not k]
    return out


def _worst(found: list[str]) -> str:
    return next((k for k in (NOT_MET, UNSURE, READ) if k in found), MET)


def _held(c: dict[str, Any], doc: dict[str, Any], after: dict[str, Any], scene: positions._Scene, different: list[dict[str, Any]],
          names_: dict[str, str]) -> tuple[str, str]:
    """``(whether the decision is told now, whether the data beside the words says so)``, at every moment it is about. ``different``:
    ``texts``. The data is the model's own word for what it wrote, so it is never called done: ``READ`` at best."""
    if c["choice"] == positions.WORDS:
        done = OWN_WORDS if {t["shotId"] for t in different} & {m["shotId"] for m in c["moments"]} else NOT_MET
        return done, done
    by_data, found, touched = [], [], False
    for m in c["moments"]:
        shot_id, when = m["shotId"], m["when"]
        data = pos.of_shot(after, shot_id)
        now = _held_at(c, data, scene, when)
        # What the person does brings them to where they end.
        changed = any(t["shotId"] == shot_id and t["before"].split() != t["after"].split() and (t["field"] in reading.OF[when] or when == mismatch.END and t["who"] == c["who"]) for t in different)
        touched |= changed
        by_data.append(now)
        if now == MET:
            people = reading.people_in(after, shot_id, names_, scene.names, [c["who"]])
            now = NOT_MET if reading.says_other(after, shot_id, when, c["what"], c["who"], c["value"], scene.openings, people) else READ
        found.append(now)
    if not touched:  # the words of its moments are what they were, whatever the data beside them says now
        return NOT_MET, NOT_MET
    result = _worst(found)
    return result, NOT_MET if result == NOT_MET else _worst(by_data)


def _told_all(doc: dict[str, Any], scene: positions._Scene, shots: list[str]) -> dict[tuple[str, str, str, str], Any]:
    """Everything Direction's data says of ``shots``, as a person reads it."""
    out: dict[tuple[str, str, str, str], Any] = {}
    for shot_id in shots:
        if (data := pos.of_shot(doc, shot_id)) is None:
            continue
        for when in (pos.START, pos.END):
            for p in data[when]["people"]:
                for what in _KINDS:
                    if when == pos.END and what in positions._OF_ONE_PICTURE:
                        continue
                    empty = {positions.PRESENT: p["here"], positions.POSTURE: p["posture"]}.get(what, "") is None
                    value = None if empty else positions._directed(data, scene, when, what, p["who"])
                    out[shot_id, when, what, p["who"]] = None if isinstance(value, dict) and not value["label"] else value
            for door, state in mismatch._told_doors(data[when]["doors"], scene.openings, data["plan"], scene.said_names).items():
                out[shot_id, when, positions.DOOR, door] = state
    return out


def _contradicts(doc: dict[str, Any], after: dict[str, Any], scene: positions._Scene, key: tuple[str, str, str, str], was: Any, now: Any) -> bool:
    """Both say something, and not the same. Another name for one room is no other place."""
    shot_id, when, what, who = key
    if was is None or now is None or canon(was) == canon(now):
        return False
    if what != positions.PLACE or was["doorway"] or now["doorway"]:
        return True

    def spots(d: dict[str, Any]) -> set[str]:
        data = pos.of_shot(d, shot_id) or {}
        p = next(p for p in data[when]["people"] if p["who"] == who)
        return {z for z in scene.zones if mismatch._room(p, z, scene.zones, scene.openings, data["plan"], scene.said_names)[0] == mismatch.AGREE}
    a, b = spots(doc), spots(after)
    return a != b or not a  # two names nobody can tie to the staging are two places


def texts(doc: dict[str, Any], after: dict[str, Any], shots: list[str]) -> list[dict[str, Any]]:
    """Every text that is written otherwise, beside the one before, in the order a shot is read."""
    was, now = ({str(s.get("shot_id")): s for s in d["direction"]["shots"]} for d in (doc, after))
    out = []
    for i in shots:
        a, b = was[i], now[i]
        rows = [(k, None, a.get(k), b.get(k)) for k in prompt.TEXTS if k != "exit_state"]
        rows += [(prompt.ACTING, x.get("actor_ref"), x.get("instruction"), y.get("instruction")) for x, y in zip(a.get("acting") or [], b.get("acting") or [], strict=True)]
        rows.append(("exit_state", None, a.get("exit_state"), b.get("exit_state")))
        out += [{"shotId": i, "field": k, "who": w, "before": str(x or ""), "after": str(y or "")} for k, w, x, y in rows if (x or "") != (y or "")]
    return out


def _also_said(doc: dict[str, Any], after: dict[str, Any], run: dict[str, Any] | None, scene: positions._Scene, different: list[dict[str, Any]],
               about: dict[str, set[str]], free: set[str]) -> tuple[list[dict[str, Any]], list[str]]:
    """``(the sentences that came or went and may be about somebody or a door no decision is about, the shots where one of them says another
    thing than the data has)``. A shot somebody told of in their own words may say anything of anybody."""
    rows, wrong = [], []
    for t in different:
        shot_id, field = t["shotId"], t["field"]
        if shot_id in free or field not in (*prompt.TEXTS, prompt.ACTING) or field == "audio_intent":
            continue
        decided, data = about.get(shot_id) or set(), pos.of_shot(after, shot_id)
        people = reading.people_in(after, shot_id, positions.said_names(run), scene.names, [p["who"] for w in (pos.START, pos.END) for p in data[w]["people"]])
        when = pos.END if field in (prompt.ACTING, "exit_state") else pos.START
        doors = mismatch._told_doors(data[when]["doors"], scene.openings, data["plan"], scene.said_names)
        was, now = reading.pieces(t["before"]), reading.pieces(t["after"])
        for gone, sentences in ((False, [p for p in now if p not in was]), (True, [p for p in was if p not in now])):
            for sentence in sentences:
                if t["who"] and t["who"] not in decided or reading.told_of_others(sentence, people, decided, any(w in scene.ways or w in doors for w in decided)):
                    rows.append({"shotId": shot_id, "field": field, "sentence": sentence, "gone": gone})
                if not gone and field != prompt.ACTING and shot_id not in wrong and reading.against(sentence, people, decided, data[when], doors, scene.openings):
                    wrong.append(shot_id)
    return rows, wrong


def _alike(a: dict[str, Any] | None, b: dict[str, Any] | None) -> bool:
    """One and the same question, whatever the sentences around it are now."""
    return bool(a and b) and canon([a["direction"]["value"], a["staging"]["value"], a["moments"]]) == canon([b["direction"]["value"], b["staging"]["value"], b["moments"]])


def _goes_on(c: dict[str, Any], by_data: str, q: dict[str, Any] | None) -> bool:
    """Whether the staging is still to follow this decision: the words have the chosen value now, and the staging another."""
    return q is not None and c["choice"] == positions.VALUE and by_data == MET and q["moments"] == c["moments"] and \
        not positions._same(c["what"], c["value"], q["staging"]["value"])


def judge(doc: dict[str, Any], after: dict[str, Any], run: dict[str, Any] | None, scene_id: str, wanted: list[dict[str, Any]]) -> dict[str, Any]:
    """What a person is shown of ``after`` beside ``doc``, and whether it may be approved."""
    scene, shots = _scene(doc, scene_id), shots_of(wanted, doc["direction"])
    lost = [i for i in shots if pos.of_shot(after, i) is None]
    if lost:
        raise SceneRestageError("not_usable", "The reply does not say where people and doors are.")
    different = texts(doc, after, shots)
    changed = {t["shotId"] for t in different}
    judged = {c["questionId"]: _held(c, doc, after, scene, different, positions.said_names(run)) for c in wanted}
    held, by_data = ({i: r[k] for i, r in judged.items()} for k in (0, 1))
    was, now = _told_all(doc, scene, shots), _told_all(after, scene, shots)
    asked = {(m["shotId"], m["when"], c["what"], c["who"]) for c in wanted for m in c["moments"]}
    about, free = _about(wanted)
    ways = {**(((doc.get(pos.KEY) or {}).get("plans") or {}).get(scene_id) or {}).get("doors", {}), **{i: w.name for i, w in scene.ways.items()}}
    also, others = [], []
    for key in dict.fromkeys([*was, *now]):
        a, b = was.get(key), now.get(key)
        if key in asked or canon(a) == canon(b):
            continue
        also.append({"shotId": key[0], "when": key[1], "what": key[2], "who": key[3], "before": a, "after": b,
                     "label": ways.get(key[3]) or key[3] if key[2] == positions.DOOR else ""})
        # What only says more or less was put back unless a new sentence names them (``_put_back``), so what is left was told anew.
        if key[0] not in free and key[3] not in about.get(key[0], set()) and not (a is not None and b is not None and not _contradicts(doc, after, scene, key, a, b)):
            others += [key[0]] if key[0] not in others else []
    said, wrong = _also_said(doc, after, run, scene, different, about, free)
    others += [i for i in wrong if i not in others]
    before, found = ({q["id"]: q for q in positions.questions(d, run)["questions"]} for d in (doc, after))
    follows = {c["questionId"] for c in wanted if _goes_on(c, by_data[c["questionId"]], found.get(c["questionId"]))}
    for c in wanted:  # another spot of the very room the staging has: Direction names rooms, so nothing differs any more, and it is not done
        spot = c["value"].get("zone") if c["what"] == positions.PLACE and c["choice"] == positions.VALUE else None
        if spot and by_data[c["questionId"]] == MET and held[c["questionId"]] == READ and c["questionId"] not in follows and any(
                (scene.staged(scene.ids.index(m["shotId"]), m["when"], c["what"], c["who"]) or {}).get("zone") != spot for m in c["moments"]):
            held[c["questionId"]] = UNSURE
    kept = [{"questionId": c["questionId"], "decisionId": c["decisionId"], "result": held[c["questionId"]], "underWay": False,
             "now": now.get((c["shotId"], c["when"], c["what"], c["who"])), "stagingNext": c["questionId"] in follows, "sentences": _sentences(after, c),
             **{k: c[k] for k in ("shotId", "when", "what", "who", "label", "words", "value", "moments")}, "before": c["now"]} for c in wanted]
    new = [restage._brief(q) for i, q in found.items() if i not in follows and not _alike(before.get(i), q)]
    why = restage.NOT_AS_CHOSEN if NOT_MET in held.values() else restage.OTHERS_CHANGED if others else None
    return {"status": restage.UNMET if why else restage.READY, "why": why, "corrections": kept, "texts": different, "othersIn": others, "alsoChanged": also, "alsoSaid": said,
            "things": [], "rewritten": [], "newQuestions": new, "shots": [i for i in shots if i in changed]}


def carried(doc: dict[str, Any], after: dict[str, Any], run: dict[str, Any] | None, wanted: list[dict[str, Any]], result: dict[str, Any]) -> dict[str, Any]:
    """The decisions (``positionReview``) as they count for the new words. Whoever decided something the new words did not touch decided it
    still; a decision that is told now and that the staging does not have yet waits for the staging."""
    tips = positions._tips(doc)
    before, found = ({q["id"]: q for q in positions.questions(d, run)["questions"]} for d in (doc, after))
    follows = {c["questionId"] for c in result["corrections"] if c["stagingNext"]}
    asked = {c["questionId"] for c in wanted}
    for i, tip in tips.items():
        q = found.get(i)
        if i in follows:
            tips[i] = {**tip, "basis": q["basis"], "target": positions.STAGING}
        elif q and i not in asked and i in before and tip["basis"] == before[i]["basis"] and _alike(before[i], q):
            tips[i] = {**tip, "basis": q["basis"]}
    return {**(doc.get(positions.FIELD) or {}), "schema": positions.SCHEMA, "decisions": tips, "digest": positions.digest_of(tips)}


def current_words(asked: dict[str, Any], doc: dict[str, Any]) -> dict[str, Any]:
    """A scene's first staging request (``rc4_scene_restage.stored_request``) with the words its shots have now, where any were written again."""
    if not doc.get(rc3_state_review.EARLIER_DIGESTS):
        return asked
    now = {str(s.get("shot_id")): s for s in (doc.get("direction") or {}).get("shots") or []}
    shots = [{**s, **{k: copy.deepcopy(now[str(s.get("shot_id"))].get(k)) for k in (*prompt.TEXTS, prompt.ACTING, "asset_ids") if k in s and str(s.get("shot_id")) in now}}
             for s in asked["user"]["shots"]]
    return {**asked, "user": {**asked["user"], "shots": shots}}
