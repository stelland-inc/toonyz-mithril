"""W1 (intent rc3-episodes-have-no-order-or-timeline): episode order and scene timelines, by code.

Story world audit §5.3. Pure: callers pass the projects, the PD's stored order, the script and the
scene graphs. Nothing here guesses: an order the predecessor links do not settle is reported as a
problem for the PD, and a scene's timeline comes from the PD, the script's own words or a
transition, else it is the main timeline.
"""

from __future__ import annotations

import re
from typing import Any

TIMELINES = ("main", "flashback", "dream", "imagined", "alternate")
MAIN = "main"

# --- episode order ---------------------------------------------------------------------------


def _problem(code: str, project_ids: list[str], message: str) -> dict[str, Any]:
    return {"code": code, "projectIds": project_ids, "message": message}


def _is_number(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def episode_order(projects: dict[str, dict[str, Any]], stored: dict[str, Any] | None = None) -> dict[str, Any]:
    """``{order: {projectId: n}, source: {projectId: "pd"|"chain"}, problems: [...]}`` for one series.

    ``projects`` holds each project's ``predecessorId``; ``stored`` the PD's numbers. Without PD
    numbers the one project whose predecessor is outside the series is episode 1; from the highest
    number, a project's only unordered successor gets the next one. Forks, several starts, cycles
    and duplicate PD numbers are problems, never guesses.
    """
    ids = sorted(projects)
    known = set(ids)
    predecessor = {p: (projects[p] or {}).get("predecessorId") for p in ids}
    successors: dict[str, list[str]] = {p: [] for p in ids}
    for p in ids:
        q = predecessor[p]
        if q in known and q != p:
            successors[q].append(p)

    order: dict[str, int] = {}
    source: dict[str, str] = {}
    problems: list[dict[str, Any]] = []
    pd = {p: v for p, v in (stored or {}).items() if p in known and _is_number(v)}
    by_number: dict[int, list[str]] = {}
    for p, v in pd.items():
        by_number.setdefault(v, []).append(p)
    for number, shared in sorted(by_number.items()):
        if len(shared) > 1:
            problems.append(_problem("DUPLICATE_ORDER", sorted(shared), f"{len(shared)} episodes share number {number}"))
        else:
            order[shared[0]], source[shared[0]] = number, "pd"

    if not pd:
        starts = [p for p in ids if predecessor[p] not in known or predecessor[p] == p]
        if len(starts) == 1:
            order[starts[0]], source[starts[0]] = 1, "chain"
        elif len(starts) > 1:
            problems.append(_problem("SEVERAL_STARTS", starts, f"{len(starts)} episodes continue no episode of the series"))
        elif ids:
            problems.append(_problem("CYCLE", ids, "every episode continues another, in a loop"))

    while order:
        last = max(order, key=lambda p: order[p])
        following = [s for s in successors[last] if s not in order]
        if len(following) > 1:
            problems.append(_problem("FORK", [last, *following], f"{len(following)} episodes continue the same episode"))
            break
        if not following:
            break
        order[following[0]], source[following[0]] = order[last] + 1, "chain"

    mentioned = {p for problem in problems for p in problem["projectIds"]}
    left = [p for p in ids if p not in order and p not in mentioned]
    if left:
        problems.append(_problem("NOT_ORDERED", left, "the predecessor links do not place these episodes"))
    return {"order": order, "source": source, "problems": problems}


def earlier_in_order(order: dict[str, int], project_id: str) -> list[str] | None:
    """The projects numbered before this one, nearest first; None when it has no number."""
    if project_id not in order:
        return None
    mine = order[project_id]
    return sorted((p for p, n in order.items() if n < mine), key=lambda p: -order[p])


def previous_in_order(order: dict[str, int], project_id: str) -> str | None:
    earlier = earlier_in_order(order, project_id)
    return earlier[0] if earlier else None


# --- scene timelines --------------------------------------------------------------------------

_IMAGINED = re.compile(r"상상|공상|망상|백일몽|imagin|fantas|daydream", re.IGNORECASE)
_DREAM = re.compile(r"꿈|악몽|\bdream|nightmare", re.IGNORECASE)
_PRESENT = re.compile(r"현재|\bpresent\b", re.IGNORECASE)
_FLASHBACK = re.compile(
    r"과거|회상|플래시백|\d+\s*년\s*전|몇\s*년\s*전|flash\s*back|\byears?\s+(?:ago|earlier|before)\b|\bin the past\b",
    re.IGNORECASE,
)


def timeline_from_text(time_context: Any) -> tuple[str, str] | None:
    """``(timeline, the words that decided it)`` from a script's ``time_context``, or None.

    A dream or an imagined scene wins over past words ("과거, 나린의 꿈 속" is a dream); an
    explicit present wins over past words ("현재, 과거를 떠올리며" stays main).
    """
    text = str(time_context or "")
    for timeline, pattern in (("imagined", _IMAGINED), ("dream", _DREAM)):
        found = pattern.search(text)
        if found:
            return timeline, found.group(0)
    found = _PRESENT.search(text)
    if found:
        return MAIN, found.group(0)
    found = _FLASHBACK.search(text)
    if found:
        return "flashback", found.group(0)
    return None


def _opens_with(entry: dict[str, Any] | None, kind: str) -> bool:
    graph = (entry or {}).get("graph") if not (entry or {}).get("error") else None
    shots = ((graph or {}).get("scene") or {}).get("shots") or []
    return bool(shots) and ((shots[0] or {}).get("transition_in") or {}).get("kind") == kind


def _opens_with_dream_exit(entry: dict[str, Any] | None) -> bool:
    return _opens_with(entry, "dream_exit")


def scene_timelines(
    script: dict[str, Any] | None,
    scene_graphs: dict[str, Any] | None = None,
    overrides: dict[str, Any] | None = None,
    anchors: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """``{sceneId: {timeline, source, cue}}`` for every script scene.

    Source order: the PD's override (``pd``), the script's words (``text``), a following scene
    that opens by waking up (``transition``), else ``main`` (``default``).
    """
    scenes = [s for s in (script or {}).get("scenes") or [] if s.get("scene_id")]
    graphs = scene_graphs or {}
    out: dict[str, dict[str, Any]] = {}
    for i, scene in enumerate(scenes):
        scene_id = scene["scene_id"]
        chosen = (overrides or {}).get(scene_id)
        if chosen in TIMELINES:
            out[scene_id] = {"timeline": chosen, "source": "pd", "cue": None}
            continue
        found = timeline_from_text(scene.get("time_context"))
        if found:
            out[scene_id] = {"timeline": found[0], "source": "text", "cue": found[1]}
        elif i + 1 < len(scenes) and _opens_with_dream_exit(graphs.get(scenes[i + 1]["scene_id"])):
            out[scene_id] = {"timeline": "dream", "source": "transition", "cue": "dream_exit"}
        elif _opens_with(graphs.get(scene_id), "dream_enter"):
            # W6: a scene that opens by falling asleep or into a dream.
            out[scene_id] = {"timeline": "dream", "source": "transition", "cue": "dream_enter"}
        else:
            out[scene_id] = {"timeline": MAIN, "source": "default", "cue": None}
    for scene_id, anchor in (anchors or {}).items():
        # W6: the PD's "as of" for a flashback.
        if (out.get(scene_id) or {}).get("timeline") == "flashback" and isinstance(anchor, dict):
            out[scene_id] = {**out[scene_id], "asOf": anchor}
    return out


# --- W6 (intent rc3-flashbacks-carry-the-present): timeline checks -----------------------------------

_YOUNGER = frozenset({"CHILD", "PRETEEN", "TEEN", "YOUNG", "PAST", "BEFORE"})


def _name_and_age(entity_id: Any) -> tuple[str, str]:
    """``("NARIN", "PRESENT")`` from ``C_NARIN_PRESENT``: the #984 name part and its last suffix."""
    from app.core.character_registry import SUFFIX_TOKENS

    tokens = [t for t in str(entity_id or "").upper().removeprefix("C_").split("_") if t]
    suffix = tokens[-1] if tokens and tokens[-1] in SUFFIX_TOKENS else ""
    return "_".join(tokens[:-1] if suffix else tokens), suffix


def anchor_text(anchor: dict[str, Any] | None) -> str:
    if not anchor:
        return "unknown"
    if anchor.get("start"):
        return "before the series"
    return " ".join(x for x in (f"episode {anchor.get('projectId')}", anchor.get("sceneId")) if x and x != "episode None")


def timeline_checks(
    script: dict[str, Any] | None, timelines: dict[str, dict[str, Any]] | None, assets: list[dict[str, Any]] | None
) -> list[dict[str, Any]]:
    """W6 findings (warnings): a flashback with no anchor, and a flashback that uses a character's
    present-day variant while an earlier one has a sheet."""
    younger: dict[str, list[str]] = {}
    for asset in assets or []:
        if asset.get("kind") == "character":
            name, age = _name_and_age(asset.get("entity_ref"))
            if age in _YOUNGER:
                younger.setdefault(name, []).append(str(asset.get("entity_ref")))
    out = []
    for scene in (script or {}).get("scenes") or []:
        scene_id = scene.get("scene_id")
        info = (timelines or {}).get(scene_id) or {}
        if info.get("timeline") != "flashback":
            continue
        if not info.get("asOf"):
            out.append({"level": "warning", "code": "FLASHBACK_UNANCHORED", "sceneId": scene_id, "entityId": None,
                        "message": f"{scene_id} is a flashback with no 'as of'; no lasting state is applied to it"})
        flagged = set()
        for beat in scene.get("beats") or []:
            for actor in beat.get("actor_refs") or []:
                name, age = _name_and_age(actor)
                if age == "PRESENT" and younger.get(name) and actor not in flagged:
                    flagged.add(actor)
                    out.append({"level": "warning", "code": "FLASHBACK_PRESENT_VARIANT", "sceneId": scene_id,
                                "entityId": actor,
                                "message": f"{scene_id} is a flashback but uses {actor}; "
                                           f"{', '.join(sorted(younger[name]))} also exists"})
    return out


def non_main(timelines: dict[str, dict[str, Any]] | None) -> frozenset[str]:
    """The scene ids off the main timeline: their events change no lasting state."""
    return frozenset(s for s, t in (timelines or {}).items() if (t or {}).get("timeline", MAIN) != MAIN)
