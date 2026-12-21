"""Two clips that follow each other belong together (Step 6 story audit, 2026-12-19, part 2; ``rc4_clip_joins_enabled``).

Every clip was asked for as if nothing came before it: the shot before was looked at only inside one scene, and only a
shot staging calls "continuous" was ever compared with it. A film's scenes often change number while the moment goes on
(the door opens in one scene, the man behind it is met in the next). ``goes_on`` says which shot goes straight on from
the one before, by where and when both play (the final cut's own rule, ``rc4_cut_joins.scene_dips``), whatever the scene
number. Its clip is then told what has just happened and is over, and after it is rendered its first picture is compared
with the last picture of the clip before (``questions``). The comparison only tells the person; it never holds or redoes
a clip.

Pure: no I/O, no settings, no model call.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_scene_graph as sg
from app.core import rc3_step4_words, rc4_cut_joins

VERSION = "rc4.joins.v1"


# When the script says time passed between two scenes ("사흘 뒤 밤", "next morning"), and the words that only sound like it.
_TIME_PASSED = re.compile(
    r"다음\s*(?:날|해|주|달)|이튿날|며칠|몇\s*(?:시간|일|주|달|년|개월)|(?:\d+|한|두|세|네|다섯|여섯|사흘|나흘|이틀|하루|열흘|보름|일주일|반나절|한참)\s*"
    r"(?:시간|일|주|달|년|개월|날|밤|계절)?\s*(?:뒤|후|지나|전)|(?:뒤|후|훗날|나중)(?![가-힣])|"
    r"\b(?:later|next|after|earlier|previous|before|following|pass(?:es|ed)?)\b", re.I)
_AT_ONCE = re.compile(
    r"(?:직|잠시|조금|바로)\s*(?:뒤|후)|\b(?:(?:a )?(?:moments?|seconds?)|(?:a )?minute|right|immediately|just|directly|straight|shortly|soon|"
    r"a (?:little|short|brief) (?:while|time|bit)|a (?:little|bit)) (?:later|after)\b|"
    r"\b(?:following|follows|continu\w+)(?: (?:directly|straight|immediately|right))?(?: (?:on|from|after))* (?:the )?(?=(?:previous|preceding|last) )|"
    r"\b(?:the )?(?:previous|preceding|last|next) (?:scene|shot|moment|second|instant|beat)\b", re.I)


def _shot_ids(direction_doc: dict[str, Any] | None) -> list[str]:
    return [str(s["shot_id"]) for s in ((direction_doc or {}).get("direction") or {}).get("shots") or []
            if isinstance(s, dict) and s.get("shot_id")]


def _staged_scene(direction_doc: dict[str, Any], scene_id: Any) -> dict[str, Any]:
    entry = (direction_doc.get("sceneGraphs") or {}).get(scene_id) or {}
    return {} if entry.get("error") else (entry.get("graph") or {}).get("scene") or {}


def going_on(direction_doc: dict[str, Any] | None, script: dict[str, Any] | None,
             overrides: dict[str, Any] | None = None) -> dict[str, str]:
    """``{shot: the shot before it}`` for every shot that goes straight on from the one before: the same place and time,
    no time skip, no dream between them. Two scenes count only where the place and the time of both are known."""
    doc = direction_doc or {}
    ids = _shot_ids(doc)
    if not sg.graph_is_current(doc):
        return {}
    scene_of = {s.get("shot_id"): s.get("scene_id") for s in doc["direction"]["shots"] if isinstance(s, dict)}
    scenes = {s.get("scene_id"): s for s in (script or {}).get("scenes") or []}
    places = {k: s.get("location_ref") for k, s in scenes.items()}
    dips = rc4_cut_joins.scene_dips(ids, doc, script, overrides)

    def known(scene_id: Any) -> bool:
        staged = _staged_scene(doc, scene_id)
        zones = (staged.get("geography") or {}).get("zones")
        return bool(places.get(scene_id) or zones) and bool(str((staged.get("look") or {}).get("time_of_day") or "").strip())

    def time_passed(a: Any, b: Any) -> bool:
        when = [" ".join(str((scenes.get(x) or {}).get("time_context") or "").split()) for x in (a, b)]
        return when[0] != when[1] and bool(_TIME_PASSED.search(_AT_ONCE.sub(" ", when[1])))

    out = {}
    for i in range(1, len(ids)):
        a, b = scene_of.get(ids[i - 1]), scene_of.get(ids[i])
        if i in dips or not _staged_scene(doc, b) or (
                a != b and (not (known(a) and known(b)) or time_passed(a, b))):
            continue
        out[ids[i]] = ids[i - 1]
    return out


def just_before(direction_doc: dict[str, Any] | None, previous: str | None) -> str | None:
    """The story line that says how the clip before ended, in the approved words."""
    end = " ".join(str(rc3_step4_words.shot_of(direction_doc, previous).get("exit_state") or "").split()) if previous else ""
    if not end:
        return None
    end = end.replace("“", "'").replace("”", "'")
    return ("- Just before, in the clip that cuts to this one (it is over: never show it again, carry on from it; a movement it "
            f"left unfinished is still going on): “{end}”")


def _item(kind: str, question: str, correction: str) -> dict[str, Any]:
    return {"kind": f"join_{kind}", "severity": "soft", "question": question, "expect": "yes", "correction": correction}


def questions(direction_doc: dict[str, Any] | None, previous: str, shot_id: str,
              names: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """What must not change over the cut, for the last picture of ``previous``'s clip (the reference) and the first picture
    of ``shot_id``'s. The camera may stand anywhere else, so each question is about what both pictures show."""
    names = names or {}
    before, after = (_in_frame(direction_doc, s) for s in (previous, shot_id))
    both = [who for who in after if who in before and names.get(who)]
    lead = "The reference is the last picture of the clip before; the checked picture is the first one after the cut, often from another side. "
    free = " Answer yes when one of the pictures does not show it."
    out = []
    for who in both:
        name = names[who]
        out.append(_item("person", f"{lead}Is {name} the same person in both, with the same hair and the same clothes?{free}",
                         f"keep {name}'s face, hair and clothes as at the end of the clip before"))
        out.append(_item("hands", f"{lead}Do {name}'s hands hold the same things in both (or nothing in both)?{free}",
                         f"let {name} hold what they held at the end of the clip before"))
    if len(both) > 1:
        sides = [[str(x.get(w) or "") for w in both] for x in (before, after)]
        if sides[0] == sides[1] and all(sides[0]) and len(set(sides[0])) > 1:
            who = " and ".join(names[w] for w in both)
            out.append(_item("side", f"{lead}Are {who} on the same sides of the picture in both?{free}",
                             f"keep {who} on the sides they had at the end of the clip before"))
    out.append(_item("door", f"{lead}Is every door that both pictures show open by about the same amount in both?{free}",
                     "leave the door as it was at the end of the clip before"))
    out.append(_item("things", f"{lead}Are the larger things that both pictures show (furniture, objects on the floor) still there and the same?{free}",
                     "keep the room as it was at the end of the clip before"))
    out.append(_item("light", f"{lead}Is it the same time of day in both, with light of about the same colour and strength?{free}",
                     "keep the light of the clip before"))
    return [{"id": f"q{i + 1}", **item} for i, item in enumerate(out)]


def _in_frame(direction_doc: dict[str, Any] | None, shot_id: str) -> dict[str, Any]:
    """``{entity ID: its side of the picture}`` of a shot."""
    graph = sg._current_graph_with(direction_doc, shot_id)
    shot = next((s for s in sg._scene(graph).get("shots") or [] if s.get("shot_id") == shot_id), None) if graph else None
    return {str(i["entity_id"]): i.get("screen") for i in (shot or {}).get("in_frame") or [] if i.get("entity_id")}


def result(previous: dict[str, Any], checked: dict[str, Any]) -> dict[str, Any]:
    """What the clip records: which clip it was compared with, what changed over the cut, or that it was not checked."""
    return {"version": VERSION, "previousShot": previous.get("shotId"), "previousFrameKey": previous.get("lastFrameKey"),
            "changed": [str(f.get("kind")).removeprefix("join_") for f in checked.get("findings") or []],
            "findings": checked.get("findings") or [], "error": checked.get("error"), "model": checked.get("model"),
            "costUsd": checked.get("costUsd"), "checkedAt": checked.get("checkedAt")}
