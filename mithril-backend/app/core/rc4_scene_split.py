"""Spatial ownership, stage 4D: one scene divided into shots again as a person decided (``rc4_scene_split_enabled``, off everywhere and in
no profile).

Where a decision about Direction's words cannot be told inside a shot (stage 4C says so: ``needs_split``), how the scene is cut has to
change. The price, the one call, the claim, the approval and the undo are stage 4B's (``app/services/rc4_scene_restage.py``).

**Two steps, one paid call each, and nothing is used before the second is approved.**
1. ``PART``: Direction divides the scene again. The person sees the new shots beside the old ones.
2. ``STAGE``: the new shots are staged from the start, as the scene was the first time. Asking for it is the approval of the first
   step; the scene never stands in the Direction with shots nobody staged.

**What may change.** The shots of this one scene. Every other scene's shots, their numbers, words, staging and pictures are the ones that
were there (``divided`` puts only this scene's place in the list). The new shots are named by code with numbers the scene never had
(``new_ids``), also not in a division that was undone: a picture or a clip is found by its shot's name, so one made for an earlier
shot can never be taken for one of the new.

**What is checked**, by code alone, before a person is shown the result and again when it is approved:
- every script beat of the scene is in one shot, in order, and what an edit by hand is refused for is refused here (``checks``);
- what is said aloud is still said, by the same person and word for word, and nothing else is (``taken``);
- a shot that comes back word for word is the earlier one, with its data, purpose and camera (``divided``): nothing in it is changed unseen;
- where in the story a decision was made is found by code: the new shots that took the place of its shot, between the ones that stayed
  (``_place``). A value has to be told right there, whatever the model points at (``told_in`` counts for own words only). At best a person is
  asked to read it (``READ``); where the place is not certain, to look for themselves (``UNSURE``);
- the new staging is evaluated with the whole chain of scenes (``rc3_state_review.with_scenes``). Where it differs from the new words, that
  is a question like any other, and holds the approval of the Direction.

What was answered about the scene's earlier shots does not count for the new ones (``rc3_state_review.SPLITS``); it is kept, and a person is
told which answers those are before anything is paid and before the approval (``left_behind``).

Pure but for ``on`` (settings) and ``checks`` (its switches): no store, no clock, no model call.
"""

from __future__ import annotations

import copy
import json
import math
import re
from collections import Counter
from difflib import SequenceMatcher
from typing import Any

from app.core import (
    rc3_direction,
    rc3_direction_editor,
    rc3_direction_reading,
    rc3_scene_graph,
    rc3_script,
    rc3_staging,
    rc3_state_review,
    rc3_watchers,
    rc3_workflow,
)
from app.core import rc4_direction_positions as pos
from app.core import rc4_direction_rewrite as rewrite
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
from app.prompts import rc4_scene_split as prompt
from app.prompts.rc3 import contracts
from app.prompts.rc3_shot_budget import budget_report
from app.prompts.rc3_staging import RC3_BLOCKING_TEXT

PART, STAGE = "split", "split_staging"
NEEDS_SCRIPT = "needs_script"

_TOKENS_FOR_A_SHOT = 2048  # the most one shot may take, thinking included
_LEAST_OUT, _MOST_OUT = 32768, 65536
_USUAL, _USUAL_FOR_A_SHOT = 7000, 1100
_NUMBERED = re.compile(r"_SH(?:OT)?(\d+)$", re.IGNORECASE)


def on(settings: Any = None) -> bool:
    if settings is None:
        from app.config import get_settings

        settings = get_settings()
    return getattr(settings, "rc4_scene_split_enabled", False) is True and rewrite.on(settings)


def scene_of(run: dict[str, Any] | None, scene_id: str) -> dict[str, Any]:
    return next((s for s in ((run or {}).get("script") or {}).get("scenes") or [] if str(s.get("scene_id")) == scene_id), {})


def shots_in(direction: dict[str, Any], scene_id: str) -> list[dict[str, Any]]:
    return [s for s in direction.get("shots") or [] if str(s.get("scene_id")) == scene_id]


def _used(doc: dict[str, Any], scene_id: str) -> int:
    """The highest number a shot of the scene has or ever had."""
    has = [int(m.group(1)) for s in shots_in(doc["direction"], scene_id) if (m := _NUMBERED.search(str(s.get("shot_id"))))]
    return max([*has, len(shots_in(doc["direction"], scene_id)), int(((doc.get(rc3_state_review.SPLITS) or {}).get(scene_id) or {}).get("last") or 0)])


def new_ids(doc: dict[str, Any], run: dict[str, Any] | None, scene_id: str, count: int) -> list[str]:
    """Names in the page's own form, after every number the scene ever had."""
    order = next((i for i, s in enumerate(((run or {}).get("script") or {}).get("scenes") or [], start=1) if str(s.get("scene_id")) == scene_id), 0)
    first = _used(doc, scene_id) + 1
    return [f"S{order:02d}_SH{n:02d}" for n in range(first, first + count)]


# --- step 1, the request ------------------------------------------------------------------------------------------------------


def stored_request(call: Any) -> dict[str, Any]:
    """The Direction's own first request as it was recorded, or a refusal: its system text holds the rules its shots are written by."""
    asked = (call or {}).get("request") if isinstance(call, dict) else None
    ok = isinstance(asked, dict) and asked.get("provider") == "gemini" and isinstance(asked.get("user"), dict) and \
        isinstance(asked.get("schema"), dict) and isinstance(asked.get("system"), str) and asked.get("model")
    if not ok or "script" not in asked["user"] or prompt.shot_schema(asked["schema"]) is None:
        raise SceneRestageError("no_request", "What this Direction was made from is not kept. Make the Direction again.")
    return asked


def _only(user: dict[str, Any], scene: dict[str, Any]) -> dict[str, Any]:
    """The Direction's inputs with the one scene. What names people, places and facts stays whole."""
    scene_id = str(scene.get("scene_id"))
    script = {**user["script"], "scenes": [s for s in user["script"].get("scenes") or [] if str(s.get("scene_id")) == scene_id]}
    out = {**user, "script": script, "story_view": contracts.render_story(script)}
    source = user.get("source_paragraphs")
    if isinstance(source, dict):
        refs = {r for b in scene.get("beats") or [] for r in b.get("source_refs") or []} | set(scene.get("source_refs") or [])
        mine = (source.get("scenes") or {}).get(scene_id) or []
        refs |= set(mine)
        out["source_paragraphs"] = {**source, "paragraphs": {k: v for k, v in (source.get("paragraphs") or {}).items() if k in refs}, "scenes": {scene_id: mine}}
    return out


def _told(doc: dict[str, Any], shot: dict[str, Any]) -> dict[str, Any]:
    data = pos.of_shot(doc, str(shot.get("shot_id")))
    kept = {k: v for k, v in shot.items() if k not in ("scene_id", "asset_ids")}
    return {**kept, **({prompt.POSITIONS: pos.as_told(data)} if data else {})}


def request(doc: dict[str, Any], run: dict[str, Any] | None, scene_id: str, wanted: list[dict[str, Any]], asked: dict[str, Any]) -> dict[str, Any]:
    direction = doc["direction"]
    shots, at = direction.get("shots") or [], [i for i, s in enumerate(direction.get("shots") or []) if str(s.get("scene_id")) == scene_id]
    if not at or at != list(range(at[0], at[-1] + 1)) or not scene_of(run, scene_id):
        raise SceneRestageError("no_such_scene", "This scene has no shots of its own.", 404)

    def beside(i: int, said: str) -> dict[str, Any] | None:
        return {k: shots[i].get(k) for k in ("shot_id", "composition", said)} if 0 <= i < len(shots) else None
    rows = [{prompt.NUMBER: n, **row} for n, row in enumerate(rewrite.rows(doc, scene_id, wanted), start=1)]
    return {**_only(asked["user"], scene_of(run, scene_id)), prompt.BEFORE: beside(at[0] - 1, "exit_state"), prompt.AFTER: beside(at[-1] + 1, "entry_state"),
            prompt.NOW: [_told(doc, shots[i]) for i in at], prompt.CORRECTIONS: rows}


def price(asked: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    """``{estimateUsd, maxUsd, mostOutput}`` of the one call. At most: a token for every character that is sent, and the largest reply the
    call may write, thinking included."""
    from app.services import credits

    model = asked["model"]
    if model not in credits.TOKEN_PRICING:
        raise SceneRestageError("no_price", "The price of this cannot be worked out. Make the Direction again.")
    sent = len(asked["system"]) + len(prompt.RC4_SCENE_SPLIT_TEXT) + len(json.dumps(payload, ensure_ascii=False)) + \
        len(json.dumps(prompt.schema(prompt.shot_schema(asked["schema"]))))
    shots = len(payload[prompt.NOW]) + 1
    most = min(max(_LEAST_OUT, _LEAST_OUT // 2 + _TOKENS_FOR_A_SHOT * shots), _MOST_OUT)
    return {"estimateUsd": round(credits.get_text_cost(model, sent // 2, _USUAL + _USUAL_FOR_A_SHOT * shots), 4),
            "maxUsd": math.ceil(credits.get_text_cost(model, sent, most) * 100) / 100, "mostOutput": most}


# --- step 1, what is kept of the reply ----------------------------------------------------------------------------------------


def taken(doc: dict[str, Any], run: dict[str, Any], scene_id: str, reply: dict[str, Any], wanted: list[dict[str, Any]]) -> dict[str, Any]:
    """``{shots, notes, positions: {shot_id}, toldIn: {questionId: [{shotId, when}]}}`` with the new shots' own names, or a refusal of a reply
    that is no division of this scene."""
    told = str(reply.get(prompt.TELLABLE) or "").strip().lower()
    if told.startswith("no"):
        raise SceneRestageError(NEEDS_SCRIPT, "This cannot be told in this scene without another event or line. The script has to change.")
    said = [s for s in reply.get(prompt.SHOTS) or [] if isinstance(s, dict)]
    called = [str(s.get("shot_id")) for s in said]
    if not told.startswith("yes") or not said or len(set(called)) != len(called):
        raise SceneRestageError("not_usable", "The reply is no division of this scene.")
    given = dict(zip(called, new_ids(doc, run, scene_id, len(called)), strict=True))
    package = {"payload": {"shots": [{**s, "scene_id": scene_id, "shot_id": given[str(s["shot_id"])]} for s in said]}}
    split = rc3_direction_reading.split_reply(package, positions=True)
    linked = rc3_direction.link_asset_ids(split.reply["payload"], run["script"], doc.get("assets") or [], run.get("sourceItemRefs"))
    linked, _ = rc3_workflow.repair_acting_scope(linked, run["script"])
    by_number: dict[str, list[dict[str, str]]] = {}
    for row in reply.get(prompt.TOLD_IN) or []:
        n, shot_id, when = row.get(prompt.NUMBER), given.get(str(row.get(prompt.SHOT))), row.get(prompt.WHEN)
        if isinstance(n, int) and 1 <= n <= len(wanted) and shot_id and when in (pos.START, pos.END):
            c = wanted[n - 1]
            moment = {"shotId": shot_id, "when": pos.START if c["what"] in positions._OF_ONE_PICTURE else when}
            kept = by_number.setdefault(c["questionId"], [])
            kept += [moment] if moment not in kept else []
    was = shots_in(doc["direction"], scene_id)
    if _aloud(linked["shots"]) != _aloud(was) or _quoted_otherwise(was, linked["shots"]):
        raise SceneRestageError("not_usable", "The reply changes what is said aloud.")
    order = {i: k for k, i in enumerate(given.values())}
    for moments in by_number.values():
        moments.sort(key=lambda m: (order[m["shotId"]], m["when"] == pos.END))
    said_at = split.positions or []
    return {"shots": linked["shots"], "notes": split.notes, "toldIn": by_number,
            "positions": {i: said_at[k] for k, i in enumerate(given.values()) if k < len(said_at) and said_at[k] is not None}}


def _aloud(shots: list[dict[str, Any]]) -> dict[str, str]:
    """What each person says in the scene, in order; a line may be cut in two, so only its letters count."""
    out: dict[str, str] = {}
    for shot in shots:
        for a in shot.get("acting") or []:
            if line := re.sub(r"\W", "", "".join(rewrite.aloud(a.get("instruction")))):
                out[str(a.get("actor_ref"))] = out.get(str(a.get("actor_ref")), "") + line
    return out


def _quoted_otherwise(was: list[dict[str, Any]], now: list[dict[str, Any]]) -> bool:
    """Whether the texts beside the acting quote otherwise than before. What is heard and nobody acts (a narrator, a voice nobody sees) is
    the same, in the same order and as often. Any quote is one that was there or that somebody acts, whole or as the pieces of a line that
    was cut; and none is gone from the scene."""
    def quotes(shots: list[dict[str, Any]], *fields: str) -> list[str]:
        return [q for s in shots for f in fields for line in rewrite.aloud(s.get(f)) if (q := re.sub(r"\W", "", line))]

    def acted(shots: list[dict[str, Any]]) -> set[str]:
        """What people act: each line, and lines of one person that follow each other, as one."""
        of: dict[str, list[str]] = {}
        for a in (a for s in shots for a in s.get("acting") or []):
            of.setdefault(str(a.get("actor_ref")), []).extend(q for line in rewrite.aloud(a.get("instruction")) if (q := re.sub(r"\W", "", line)))
        return {"".join(said[i:j]) for said in of.values() for i in range(len(said)) for j in range(i + 1, len(said) + 1)}
    old, new, by = quotes(was, *rewrite.prompt.TEXTS), quotes(now, *rewrite.prompt.TEXTS), acted(was) | acted(now)
    unseen = ["".join(q for q in quotes(shots, "audio_intent") if q not in by) for shots in (was, now)]
    whole = {*old, *by}
    pieces = [q for q in new if q not in whole]
    cut = {h for h in whole if (parts := [q for q in pieces if q in h]) and "".join(parts) == h}
    return unseen[0] != unseen[1] or any(not any(q in h for h in cut) for q in pieces) or any(h not in new and h not in by and h not in cut for h in old)


def _words(shot: dict[str, Any]) -> str:
    return canon({k: shot.get(k) for k in ("primary_beat_ids", *rewrite.prompt.TEXTS)} | {"acting": [(a.get("actor_ref"), a.get("instruction")) for a in shot.get("acting") or []]})


def _alike(was: list[dict[str, Any]], now: list[dict[str, Any]]) -> dict[str, str]:
    """``{new shot: the earlier one it is word for word}``, with the same script lines, each once and in order. Of shots that read alike among
    themselves, not when there are more or fewer of them now: which one is gone cannot be known."""
    old, new = [_words(x) for x in was], [_words(x) for x in now]
    many, left = Counter(old), Counter(new)
    found = SequenceMatcher(None, old, new, autojunk=False).get_matching_blocks()
    return {str(now[f.b + k]["shot_id"]): str(was[f.a + k]["shot_id"]) for f in found for k in range(f.size)
            if many[old[f.a + k]] == left[old[f.a + k]]}


def left_behind(doc: dict[str, Any], scene_id: str, wanted: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What a person answered about the scene's shots that is not among the corrections, and so ends with those shots: whatever the new
    staging has otherwise than the new words is asked again, and what they wrote themselves has to be written again."""
    done, ways = {c["questionId"] for c in wanted}, rewrite._scene(doc, scene_id).ways
    return [{"questionId": i, **{k: t.get(k) for k in ("sceneId", "shotId", "when", "what", "who", "choice", "value", "words", "target")},
             "label": ways[t["who"]].name if t["who"] in ways else ""}
            for i, t in positions._tips(doc).items() if t.get("sceneId") == scene_id and i not in done and t["choice"] != positions.LATER]


def divided(doc: dict[str, Any], run: dict[str, Any] | None, scene_id: str, kept: dict[str, Any], seeing: Any = None) -> dict[str, Any]:
    """The Direction document with the scene's shots replaced (``taken``) and what is kept by a shot's name following them. The scene's staging
    is still the earlier one: only step 2 gives it another. ``seeing``: who watches a scene from outside it (``rc3_watchers``), or None."""
    direction, run = copy.deepcopy(doc["direction"]), run or {}
    at = [i for i, s in enumerate(direction["shots"]) if str(s.get("scene_id")) == scene_id]
    old, notes = [direction["shots"][i] for i in at], {str(n.get("shot_id")): n for n in (doc.get("reading") or {}).get("shots") or []}
    same = _alike(old, kept["shots"])
    gone = {str(s.get("shot_id")) for s in old}
    new = [{**copy.deepcopy(next(o for o in old if str(o["shot_id"]) == same[i])), "shot_id": i} if (i := str(s["shot_id"])) in same else copy.deepcopy(s) for s in kept["shots"]]
    taken_over = [{**copy.deepcopy(notes[same[i]]), "shot_id": i} for i in same if same[i] in notes]
    kept = {**kept, "notes": [*(n for n in kept["notes"] if n.get("shot_id") not in same), *taken_over]}
    direction["shots"][at[0]:at[-1] + 1] = new
    digest = rc3_direction.direction_digest(direction)
    data = pos.rewritten({**doc[pos.KEY], "shots": {k: v for k, v in (doc[pos.KEY].get("shots") or {}).items() if k not in gone},
                          "dropped": [d for d in doc[pos.KEY].get("dropped") or [] if d.get("shot") not in gone]},
                         direction, kept["positions"], run.get("script") or {}, run.get("storyPack"))
    data["shots"].update({i: copy.deepcopy(doc[pos.KEY]["shots"][o]) for i, o in same.items() if o in (doc[pos.KEY].get("shots") or {})})
    earlier = [d for d in [*(doc.get(rc3_state_review.EARLIER_DIGESTS) or []), doc["directionDigest"]] if d != digest]
    last = max(int(_NUMBERED.search(s["shot_id"]).group(1)) for s in new)
    splits = {**(doc.get(rc3_state_review.SPLITS) or {}), scene_id: {"since": digest, "last": last}}
    out = {**doc, "direction": direction, "directionDigest": digest, "sceneGraphDigest": digest, pos.KEY: data,
           rc3_state_review.EARLIER_DIGESTS: earlier, rc3_state_review.SPLITS: splits}
    out.update(_by_name(doc, out, run, scene_id, gone, kept["notes"], seeing))
    tips = {i: t for i, t in positions._tips(doc).items() if t.get("sceneId") != scene_id}
    out[positions.FIELD] = {**(doc.get(positions.FIELD) or {}), "schema": positions.SCHEMA, "decisions": tips, "digest": positions.digest_of(tips)}
    return out


def _about(ref: Any, shots: set[str]) -> bool:
    return str(ref or "").split("/")[0] in shots


def _by_name(doc: dict[str, Any], after: dict[str, Any], run: dict[str, Any], scene_id: str, gone: set[str], notes: list[dict[str, Any]],
             seeing: Any) -> dict[str, Any]:
    """What a Direction keeps by its shots' names, of the fields it has."""
    direction, script, new = after["direction"], run.get("script") or {}, {str(s["shot_id"]) for s in shots_in(after["direction"], scene_id)}
    out: dict[str, Any] = {}
    if doc.get("reading"):
        order = {str(s.get("shot_id")): k for k, s in enumerate(direction["shots"])}
        kept = [n for n in doc["reading"].get("shots") or [] if n.get("shot_id") not in gone]
        whole = {k: v for k, v in doc["reading"].items() if k not in ("shots", "version")}
        reading, advice = rc3_direction_reading.build_reading(
            rc3_direction_reading.SplitReply(None, whole or None, sorted([*kept, *notes], key=lambda n: order.get(str(n.get("shot_id")), len(order)))),
            direction, script, run.get("storyPack"), watchers=seeing)
        out["reading"] = reading
        out["directionAdvice"] = [a for a in doc.get("directionAdvice") or [] if not _about(a.get("ref"), gone)] + [a for a in advice if _about(a.get("ref"), new)]
    if doc.get("shotBudget"):
        out["shotBudget"] = {**doc["shotBudget"], **(budget_report(direction, (run.get("brief") or {}).get("target_duration_sec")) or {})}
    if "shotBeats" in doc:
        told = rc3_direction.shot_beats(direction, script)
        out["shotBeats"] = {**{k: v for k, v in (doc["shotBeats"] or {}).items() if k not in gone}, **{i: told[i] for i in told if i in new}}
    if doc.get("actingRepairs"):
        out["actingRepairs"] = [r for r in doc["actingRepairs"] if str(r.get("shotId")) not in gone]
    if isinstance(doc.get("viewpoints"), dict):  # the side a camera stands on was chosen for a shot that is gone
        out["viewpoints"] = {k: v for k, v in doc["viewpoints"].items() if k not in gone}
    return out


def _kinds(codes: list[str], shots: set[str]) -> Counter[str]:
    """The errors with this scene's shots nameless: the same fault under another number is the same one."""
    def nameless(code: str) -> str:
        return ":".join("*" if part.split("/")[0] in shots else part for part in str(code).split(":"))
    return Counter(nameless(c) for c in codes)


def checks(doc: dict[str, Any], after: dict[str, Any], run: dict[str, Any], scene_id: str) -> list[str]:
    """The errors of the Direction's own checks as they are now, or a refusal for what the new shots add. Only how many shots the whole
    episode has is no reason to refuse: how this scene is cut was decided by a person. It is still an error of the Direction."""
    script, assets = run.get("script") or {}, doc.get("assets") or []
    rules = {"shot_rules": True, "brief": run.get("brief")} if rc3_direction_editor.shot_rules(doc) else {}
    was, now = (rc3_direction.run_check_direction(d["direction"], script, assets, **rules) for d in (doc, after))
    valid, still = (rc3_script.validate("direction", contracts.wrap(d["direction"])) for d in (doc, after))
    shots = {str(s.get("shot_id")) for d in (doc, after) for s in shots_in(d["direction"], scene_id)}
    added = [*(_kinds(still, shots) - _kinds(valid, shots)), *(k for k in _kinds(now, shots) - _kinds(was, shots) if k != rc3_direction_reading.BUDGET)]
    if added:
        raise SceneRestageError(rewrite.CHECK_FAILED, f"The new shots fail the checks of a Direction: {', '.join(added[:5])}")
    return [*(e for e in doc.get("checkErrors") or [] if e not in set(was) and not str(e).startswith("SHOT_")), *now]


def _place(m: dict[str, str], was: list[dict[str, Any]], now: list[dict[str, Any]], one_picture: bool) -> tuple[dict[str, str] | None, list[dict[str, str]]]:
    """``(the moment of the new shots that is the moment m of the earlier ones, others it may be told at)``, the nearest first.

    The place is at the shot's first script line, or its last. A new shot without a line right beside it, on the outside, is a part of the shot
    where the earlier shot on that side stayed as it was; the moment is then the outermost one's. A shot that had no line itself is what
    stands between its two neighbours, when both stayed. There is **no certain moment** as soon as any of it can be read in two ways: a shot that stayed was
    moved, a new shot without a line stands beyond one that stayed or may be another earlier one, the neighbour had no line and is gone, or
    a new shot runs over the place. A shot that is another earlier one word for word is never the place."""
    ids, start = [str(x["shot_id"]) for x in was], m["when"] == pos.START
    way = [str(x["shot_id"]) for x in (now if start else now[::-1])]  # from the outside, across the moment, inwards
    lines = {str(x["shot_id"]): [str(b) for b in x.get("primary_beat_ids") or []] for x in [*was, *now]}
    stayed, earlier = {o: n for n, o in _alike(was, now).items()}, {_words(x) for x in was}
    copies = {str(x["shot_id"]) for x in now if _words(x) in earlier}
    moved = bool(copies - set(stayed.values()))
    lost = any(not lines[i] and i not in stayed for i in ids if i != m["shotId"])  # a new shot without a line may be that one, rewritten

    def at(*shots: str) -> list[dict[str, str]]:
        return [{"shotId": i, "when": m["when"]} for i in shots]

    def outside(k: int) -> tuple[list[str], list[str]]:
        """The new shots without a line right beyond ``way[k]``, and those that come after one that stayed."""
        near: list[str] = []
        beyond: list[str] = []
        passed = False
        for i in way[:k][::-1]:
            if lines[i]:
                break
            if i in copies:
                passed = True
            else:
                (beyond if passed else near).append(i)
        return near, beyond

    def inside(k: int) -> list[str]:
        """The other new shots that may be a picture of the decided one: with a line of it, or without any before another shot's line."""
        rest = way[k + 1:]
        other = next((n for n, i in enumerate(rest) if lines[i] and not set(lines[i]) & set(mine)), len(rest))
        return [i for n, i in enumerate(rest) if i not in copies and (set(lines[i]) & set(mine) or not lines[i] and n < other)] if one_picture else []
    d, mine, edge = ids.index(m["shotId"]), lines[m["shotId"]], 0 if start else -1
    if m["shotId"] in stayed:
        k = way.index(stayed[m["shotId"]])
        near = outside(k)[0]  # it may go on in a new shot, as the shot it was did not tell the decision
        return (None, at(*near, way[k], *inside(k))) if near else (at(way[k])[0], at(*inside(k)))
    if mine:
        k = next((k for k, i in enumerate(way) if mine[edge] in lines[i]), None)
        if k is None:
            return None, []
        if lines[way[k]][edge] != mine[edge]:
            return None, [{"shotId": way[k], "when": w} for w in ((pos.START,) if one_picture else (pos.START, pos.END))]
        near, beyond = outside(k)
        side = d - 1 if start else d + 1
        beside = ids[side] if 0 <= side < len(ids) else None
        inner = inside(k)
        if near:
            certain = not lost and (beside is None or beside in stayed and way.index(stayed[beside]) < k)
        else:
            certain = beside is None or beside in stayed or bool(lines[beside])
        if moved or beyond or not certain:
            return None, at(way[k], *near, *beyond, *inner)
        found = [*near[::-1], way[k], *inner]
        return at(found[0])[0], at(*found[1:])
    bounds = [next((stayed[ids[k]] for k in side if ids[k] in stayed), None) for side in (range(d - 1, -1, -1), range(d + 1, len(ids)))]
    outer, inmost = bounds if start else bounds[::-1]
    here = [i for i in way[way.index(outer) + 1 if outer else 0:way.index(inmost) if inmost else len(way)] if i not in copies]
    if not here:
        return None, at(*(i for i in way if i not in copies and not lines[i]))
    whole = all(ids[k] in stayed for k in (d - 1, d + 1) if 0 <= k < len(ids))
    if moved or lost or not whole or any(lines[i] for i in here) or outside(way.index(here[0]))[1]:
        return None, at(*here)
    return at(here[0])[0], at(*here[1:])


def _silent(c: dict[str, Any], data: dict[str, Any], scene: positions._Scene, when: str) -> bool:
    """Whether the data says nothing at all of what was decided."""
    if c["what"] == positions.DOOR:
        return c["who"] not in rewrite.mismatch._told_doors(data[when]["doors"], scene.openings, data["plan"], scene.said_names)
    p = next((p for p in data[when]["people"] if p["who"] == c["who"]), None)
    said = {positions.IN_PICTURE: ("seen",), positions.SIDE: ("side",), positions.DEPTH: ("depth",), positions.PRESENT: ("here",),
            positions.PLACE: ("place", "doorway"), positions.POSTURE: ("posture",)}[c["what"]]
    return p is None or all(p.get(k) in (None, "") for k in said)


def told_otherwise(c: dict[str, Any], doc: dict[str, Any], scene: positions._Scene, m: dict[str, str]) -> bool:
    """Whether the data of the moment ``m`` says something else than the value that was chosen."""
    data = pos.of_shot(doc, m["shotId"])
    return not _silent(c, data, scene, m["when"]) and rewrite._held_at(c, data, scene, m["when"]) == NOT_MET


def _told_value(c: dict[str, Any], doc: dict[str, Any], after: dict[str, Any], scene: positions._Scene, scene_id: str, said: dict[str, str]) -> tuple[str, list[dict[str, str]], list[dict[str, str]]]:
    """``(whether a chosen value is told where it was decided, where it is told, the moments a person has to read)``."""
    was, now = shots_in(doc["direction"], scene_id), shots_in(after["direction"], scene_id)
    one_picture = c["what"] in positions._OF_ONE_PICTURE

    def other(m: dict[str, str]) -> bool:
        people = reading.people_in(after, m["shotId"], said, scene.names, [c["who"]])
        return reading.says_other(after, m["shotId"], m["when"], c["what"], c["who"], c["value"], scene.openings, people)

    def held(m: dict[str, str]) -> str:
        found = rewrite._held_at(c, pos.of_shot(after, m["shotId"]), scene, m["when"])
        return found if found != MET else NOT_MET if other(m) else READ

    def silent(m: dict[str, str]) -> bool:
        return _silent(c, pos.of_shot(after, m["shotId"]), scene, m["when"])

    def one(m: dict[str, str]) -> tuple[str, dict[str, str] | None, list[dict[str, str]]]:
        exact, others = _place(m, was, now, one_picture)
        if exact is None:  # it may be told at any of them, and a person has to say whether that is the moment
            at = next((o for o in others if held(o) == READ), None) or next((o for o in others if held(o) == UNSURE), None)
            return UNSURE if at else NOT_MET, at or next(iter(others), None), others
        found = held(exact)
        if found != NOT_MET:
            return found, exact, [exact, *(others if one_picture else [])]
        if one_picture:  # another picture of the shot may show it, where this one does not show the person at all
            hidden = c["value"] == "yes" if c["what"] == positions.IN_PICTURE else silent(exact)
            at = next((o for o in others if held(o) == READ), None) if hidden else None
        else:  # a shot that says nothing of it goes on from the one before
            at = next((o for o in others if not silent(o)), None) if silent(exact) and not other(exact) else None
            at = at if at and held(at) != NOT_MET else None
        return (UNSURE, at, [at, exact]) if at else (NOT_MET, exact, [exact])
    found = [one(m) for m in c["moments"]]
    told, read = [f[1] for f in found if f[1]], [m for f in found for m in f[2]]
    return rewrite._worst([f[0] for f in found]), [m for k, m in enumerate(told) if m not in told[:k]], [m for k, m in enumerate(read) if m not in read[:k]]


def _told_words(moments: list[dict[str, str]], same: set[str]) -> str:
    """Own words: a person reads them. Where no shot they are said to be told in has other words, nothing was done."""
    return OWN_WORDS if any(m["shotId"] not in same for m in moments) else NOT_MET


def _shown(doc: dict[str, Any], run: dict[str, Any] | None, scene_id: str, same: dict[str, str]) -> list[dict[str, Any]]:
    """The scene's shots as a person reads them, with their script lines. ``same``: ``{shot: the shot of the other division it is}``."""
    lines = {str(b.get("beat_id")): str(b.get("text") or "") for b in scene_of(run, scene_id).get("beats") or []}
    return [{"shotId": (i := str(s.get("shot_id"))), "lines": [lines.get(str(b), "") for b in s.get("primary_beat_ids") or []],
             "sameAs": same.get(i), "purpose": s.get("purpose") or "", **{k: s.get(k) or "" for k in rewrite.prompt.TEXTS},
             "acting": [{"who": a.get("actor_ref"), "instruction": a.get("instruction") or ""} for a in s.get("acting") or []]} for s in shots_in(doc["direction"], scene_id)]


def _corrected(c: dict[str, Any], after: dict[str, Any], scene: positions._Scene, moments: list[dict[str, str]], result: str,
               read: list[dict[str, str]]) -> dict[str, Any]:
    at = moments[0] if moments else None
    data = pos.of_shot(after, at["shotId"]) if at else None
    return {"questionId": c["questionId"], "decisionId": c["decisionId"], "result": result, "underWay": False, "stagingNext": False,
            "now": positions._directed(data, scene, at["when"], c["what"], c["who"]) if data else None, "before": c["now"], "toldIn": moments, "readAt": read,
            "sentences": rewrite._sentences(after, {**c, "moments": read}),
            **{k: c[k] for k in ("shotId", "when", "what", "who", "label", "words", "value", "moments")}}


def judge(doc: dict[str, Any], after: dict[str, Any], run: dict[str, Any] | None, scene_id: str, wanted: list[dict[str, Any]], told_in: dict[str, list[dict[str, str]]]) -> dict[str, Any]:
    """Step 1: what a person is shown of the new shots, and whether they may be staged."""
    scene = rewrite._scene(doc, scene_id)
    was, now = shots_in(doc["direction"], scene_id), shots_in(after["direction"], scene_id)
    if any(pos.of_shot(after, str(s["shot_id"])) is None for s in now):
        raise SceneRestageError("not_usable", "The reply does not say where people and doors are.")
    same, said = _alike(was, now), positions.said_names(run)
    if len(was) == len(now) == len(same):
        raise SceneRestageError("not_usable", "The reply divides the scene as it was.")
    kept = []
    for c in wanted:
        if c["choice"] == positions.WORDS:
            moments = told_in.get(c["questionId"]) or []
            kept.append(_corrected(c, after, scene, moments, _told_words(moments, set(same)), moments))
        else:
            result, moments, read = _told_value(c, doc, after, scene, scene_id, said)
            kept.append(_corrected(c, after, scene, moments, result, read))
    why = restage.NOT_AS_CHOSEN if any(k["result"] == NOT_MET for k in kept) else None
    return {"status": restage.UNMET if why else restage.READY, "why": why, "corrections": kept, "shotsBefore": _shown(doc, run, scene_id, {o: n for n, o in same.items()}),
            "shotsNow": _shown(after, run, scene_id, same), "shots": [i for s in now if (i := str(s["shot_id"])) not in same], "leftBehind": left_behind(doc, scene_id, wanted), "othersIn": [], "drawnAfter": [],
            "alsoChanged": [], "things": [], "rewritten": [], "newQuestions": [], "newItems": [], "scenes": [scene_id]}


# --- step 2, the staging of the new shots -------------------------------------------------------------------------------------


def staging_request(asked: dict[str, Any], after: dict[str, Any], run: dict[str, Any], scene_id: str, initial_state: dict[str, Any] | None,
                    notes: list[dict[str, Any]], seeing: Any = None) -> dict[str, Any]:
    """The scene's first staging request (``rc4_scene_restage.stored_request``) with the new shots in it, and what in it is about its shots. Its
    system text and its reply schema are the stored ones: nothing is told that a first staging is not told. The faces a shot is to show go
    with the stored text that has rules about them, whatever is switched on by now."""
    user = {k: v for k, v in asked["user"].items() if k not in (restage.prompt.PREVIOUS, "violations")}
    scene, shots = scene_of(run, scene_id), shots_in(after["direction"], scene_id)
    if initial_state is not None and canon(initial_state) != canon(user["initial_state"]):
        if rc3_staging.INHERITED_CONDITIONS_FIELD in user:
            raise SceneRestageError("inherits_other", "The scene before this one changed. Make the Direction again.")
        user["initial_state"] = initial_state
    seeing = seeing if seeing and seeing.of(scene_id) else None
    beats = rc3_watchers.beats_of({"scenes": [scene]})
    told = user["scene"].get("timeline")
    if seeing and isinstance(told, dict):
        note = rc3_staging._TIMELINE_NOTES.get(told.get("timeline"))  # without what was said of the earlier shots
        info = {k: told.get(k) for k in ("timeline", "asOf")} | {"note": note.format(as_of=told.get("asOf")) if note else None}
        user["scene"] = {**user["scene"], "timeline": rc3_watchers.staging_timeline(
            info, seeing.placed_in(scene_id, beats, shots),
            {w: seeing.acts_in(scene_id, beats, shots, w) for w in seeing.of(scene_id) if (str(scene_id), w) in seeing.eyes})}
    faces = rc3_watchers.faces_without(rc3_direction_reading.faces_by_shot(notes), scene_id, shots, beats, seeing) if RC3_BLOCKING_TEXT in asked["system"] else None
    cast = rc3_staging._scene_cast(scene, shots) if faces else []
    user["shots"] = [rc3_staging._staged_shot(s, faces, cast) for s in shots]
    have = {a.get("asset_id") for a in user.get("assets") or []}
    more = {a for s in shots for a in s.get("asset_ids") or []} - have
    user["assets"] = [*(user.get("assets") or []), *({k: a.get(k) for k in ("asset_id", "kind", "entity_ref", "description")}
                                                    for a in after.get("assets") or [] if a.get("asset_id") in more)]
    if restage.asks_names(asked["schema"]):
        user[names.FIELD] = names.asked(after[pos.KEY], after["direction"]).get(scene_id) or {names.ROOMS: [], names.DOORS: []}
    return user


def staged(stored: dict[str, Any], reply: dict[str, Any], payload: dict[str, Any], model: str, timed: bool) -> dict[str, Any]:
    """The scene's record with what came back, to evaluate. A reply that is not these shots is refused."""
    from app.core import rc3_first_picture as first
    from app.core import rc3_place_names

    reply, said = names.taken_off(reply)
    graph = first.settled(reply) if timed else reply
    scene = rc3_scene_graph._scene(graph)
    if [str(s.get("shot_id")) for s in scene.get("shots") or []] != [str(s["shot_id"]) for s in payload["shots"]] or \
            str(scene.get("scene_id")) != str(payload["scene"]["scene_id"]):
        raise SceneRestageError("not_usable", "The reply does not have the scene's shots.")
    record = restage.as_record(stored, graph, model)
    record.pop("placeNames", None)
    planned = payload.get(rc3_place_names.FIELD)
    if names.KEY in stored:
        record[names.KEY] = names.links(said, payload.get(names.FIELD) or {names.ROOMS: [], names.DOORS: []}, graph)
    if planned and (strange := _strange(planned, graph)):  # as a first staging whose names were not repaired
        record["placeNames"] = {"unknown": strange, "renamed": {}}
    return record


def _strange(planned: dict[str, Any], graph: dict[str, Any]) -> int:
    """How many spots and openings of the scene its place plan (as staging is sent it) does not have."""
    rooms = planned.get("rooms") or []
    spots, doors = {z.get("zone_id") for r in rooms for z in r.get("spots") or []}, {o.get("opening_id") for o in planned.get("openings") or []}
    there = rc3_scene_graph._scene(graph).get("geography") or {}
    return sum(z.get("zone_id") not in spots for z in there.get("zones") or []) + sum(o.get("opening_id") not in doors for o in there.get("openings") or [])
