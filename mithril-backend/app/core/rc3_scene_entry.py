"""Audit G8 (2026-12-19): how a scene opens, Direction's words against the staged start.

The first shot of each scene has no shot before it to carry from, so its ``entry_state`` is the only prose that says who
is there, how they are and what they hold; the keyframe is drawn from staging. ``check`` finds where the two differ.
Warnings only, until seen on real output; they join CD-109's record (``rc3_step45_consistency``). Conservative like that
gate: a clause that names two people, or none while two are there, or says two postures, is never compared. Pure.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_step45_consistency as gate

POSTURE = "STEP45_SCENE_ENTRY_POSTURE"
HOLDING = "STEP45_SCENE_ENTRY_HOLDING"
ABSENT = "STEP45_SCENE_ENTRY_ABSENT"

_UPRIGHT, _SITTING, _KNEELING, _LYING = "upright", "sitting", "kneeling", "lying"
_STAGED = {"standing": _UPRIGHT, "walking": _UPRIGHT, "running": _UPRIGHT, "sitting": _SITTING,
           "kneeling": _KNEELING, "lying": _LYING, "fallen": _LYING}
_SAID = (
    (_UPRIGHT, re.compile(r"(?<![가-힣])(?:서\s*있|서서|선\s*채|멈춰\s*서|일어서|일어선|걷고|걸어|걷는|달려|달리|뛰어)"
                          r"|\b(?:stands?|standing|stood|walks?|walking|runs?|running|on\s+(?:his|her|their)\s+feet)\b", re.IGNORECASE)),
    (_SITTING, re.compile(r"(?<![가-힣])(?:주저)?앉(?:아|은|고|았)|\b(?:sits?|sitting|sat|seated|perched)\b", re.IGNORECASE)),
    (_KNEELING, re.compile(r"무릎(?:을)?\s*꿇|\b(?:kneels?|kneeling|knelt|on\s+(?:his|her|their|one|both)\s+knees?)\b", re.IGNORECASE)),
    (_LYING, re.compile(r"(?<![가-힣])(?:누워|누운|누웠|엎드려|엎드린|쓰러져|쓰러진)|\b(?:lies|lying|lay|sprawled|collapsed|curled\s+up)\b", re.IGNORECASE)),
)
# An object in hand: "<thing>을 (words) 들고 / 쥔 채", never a raised head or a fist.
_HOLDS = re.compile(r"(?P<thing>[가-힣]+)[을를]\s+(?:[가-힣]+\s+){0,2}?(?:움켜)?(?:들고|든\s*채|들어\s*쥔|쥐고|쥔\s*채)"
                    r"|\b(?:holding|holds|clutching|clutches|gripping|grips|carrying|carries)\s+(?:onto\s+)?(?:an?|the|his|her|their)\s+"
                    r"(?:[a-z-]+\s+){0,2}?(?P<word>[a-z-]+)(?=\s*(?:$|\b(?:in|with|at|by|to|and|against|under|over|on|while|as|from|tightly|up|close)\b))", re.IGNORECASE)
_NO_THING = re.compile(r"(?:고개|머리|얼굴|턱|눈|시선|손|손목|팔|어깨|주먹|몸|발|숨)$|^(?:hands?|breath|heads?|gaze|arms?|wrists?)$", re.IGNORECASE)
_EMPTY = re.compile(r"빈손|\bempty[\s-]handed\b|\b(?:hands?\s+(?:is|are)\s+empty|empty\s+hands?|nothing\s+in\s+(?:his|her|their)\s+hands?)\b", re.IGNORECASE)
_CLAUSE = re.compile(r"[.,;!?\n]+")


def _people(entry: dict[str, Any]) -> dict[str, tuple[str, int, dict[str, Any]]]:
    start = entry.get("start_frame") or {}
    return {p["ref"]: (group, k, p) for group in ("in_frame", "partly_in_frame", "not_in_frame")
            for k, p in enumerate(start.get(group) or []) if isinstance(p, dict) and p.get("ref")}


def _who(clause: str, names: dict[str, set[str]], present: dict[str, Any]) -> str | None:
    """The one person a clause is about: the one it names, or the only one there when it names nobody."""
    hits = {ref for ref, words in names.items() if any(re.search(r"(?<![가-힣\w])" + re.escape(w), clause) for w in words)}
    if len(hits) == 1:
        return next(iter(hits))
    return next(iter(present)) if not hits and len(present) == 1 else None


def check(direction_doc: dict[str, Any] | None, facts: list[dict[str, Any]] | None,
          names: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """Each scene's first shot against its staged start. ``names``: the story's name of each person (``{ref: name}``),
    so a person staging does not have in the scene can be told from one it has."""
    doc = direction_doc or {}
    by_shot = {f.get("shot_id"): (j, f) for j, f in enumerate(facts or []) if isinstance(f, dict)}
    versions = gate._versions(doc)
    out: list[dict[str, Any]] = []
    seen: set[Any] = set()
    for n, shot in enumerate(gate._shots(doc)):
        if shot.get("scene_id") in seen:
            continue
        seen.add(shot.get("scene_id"))
        if shot.get("shot_id") not in by_shot:
            continue
        j, entry = by_shot[shot["shot_id"]]
        present = _people(entry)
        known: dict[str, set[str]] = {ref: {name} for ref, name in (names or {}).items() if isinstance(name, str) and name}
        for ref, (_group, _k, person) in present.items():
            if isinstance(person.get("name"), str) and person["name"]:
                known.setdefault(ref, set()).add(person["name"])
        found: dict[tuple[str, str], dict[str, Any]] = {}

        def note(code: str, ref: str, clause: str, field: str, staged: Any, words: str) -> None:
            group, k, _person = present.get(ref, (None, None, None))
            path = f"shot_facts[{j}].start_frame" + (f".{group}[{k}].{field}" if group else "")
            found.setdefault((code, ref), {
                "code": code, "level": gate.WARNING, "shot_id": shot["shot_id"], "versions": dict(versions),
                "fields": [gate._field("direction", f"direction.shots[{n}].entry_state", clause),
                           gate._field("shot_facts", path, staged)],
                "explanation": f"The scene opens with {shot['shot_id']}: {words} The keyframe is drawn from STAGING."})

        for clause in filter(None, (c.strip() for c in _CLAUSE.split(gate._text(shot.get("entry_state"))))):
            ref = _who(clause, known, present)
            if ref is None:
                continue
            name = next(iter(sorted(known.get(ref) or {ref})))
            said = [cls for cls, pattern in _SAID for m in [pattern.search(clause)]
                    if m and not gate._negated_after_ko(clause, m.end()) and not gate._negated_before(clause, m.start())]
            if ref not in present:
                if said:
                    note(ABSENT, ref, clause, "", "not in the scene",
                         f"Direction's entry state has {name} there ({said[0]}), but STAGING has them nowhere in the scene.")
                continue
            person = present[ref][2]
            staged = _STAGED.get(person.get("posture"))
            if len(said) == 1 and staged and said[0] != staged:
                note(POSTURE, ref, clause, "posture", person["posture"],
                     f"Direction's entry state has {name} {said[0]}, but STAGING starts them {person['posture']}.")
            held = [str(h) for h in person.get("holding") or []]
            things = [m.group("thing") or m.group("word") for m in _HOLDS.finditer(clause)]
            things = [t for t in things if not _NO_THING.search(t)]
            if things and not held:
                note(HOLDING, ref, clause, "holding", "nothing",
                     f"Direction's entry state has {name} holding something ({things[0]}), but STAGING starts them with "
                     "nothing in hand.")
            elif held and _EMPTY.search(clause):
                note(HOLDING, ref, clause, "holding", ", ".join(held),
                     f"Direction's entry state has {name} empty-handed, but STAGING starts them holding {', '.join(held)}.")
        out += found.values()
    return out
