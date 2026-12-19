"""RC4 E0: the read-only background inventory, candidate relationships, reuse ranking and completeness.
Pure: the caller gathers the rows; nothing here reads or writes.

A **row** is one existing background: ``{projectId, projectName, projectType, pipeline (rc3|A), seriesId,
backgroundId, name, description, placeIds, locationNumber, placeKey, images[{angle, imageRef, faces,
rc3View}], referenceAnalysis, record, seriesSource, scenes, shots}``. ``placeKey`` is the W2 identity key
in a series, else the glossary ``L_`` ID, else ``A:<project>:<locationNumber>`` (Pipeline A), else
``unlinked:<projectId>/<backgroundId>`` (never shared, so nothing unlinked is grouped implicitly).

Nothing is merged. Every proposed relationship is a *candidate* with its evidence and a confidence.
"""

from __future__ import annotations

import re
from itertools import combinations
from typing import Any

from app.core import rc3_environments as env

SHINGLE = 8
SAME_TEXT = 0.8
_OWNER = re.compile(r"^([가-힣A-Za-z]{1,8})(?:의|['’]s)\s")
# An English owner may be long, have two names or a title, and be written with either apostrophe ("Alexander’s room",
# "Elena Cross's flat", "the old woman's house").
_EN_OWNER = re.compile(r"^(?:the\s+)?([A-Za-z가-힣][A-Za-z가-힣.-]*(?:\s[A-Za-z][A-Za-z.-]*){0,2})(?:['’]s|(?<=s)['’])\s", re.I)
# Little words two English descriptions always share; a Korean description has none of its own.
_LITTLE = frozenset("the and with from for into onto over under near that this its his her their are was were has have".split())


# --- helpers ---------------------------------------------------------------------------------


def _norm(text: Any) -> str:
    return re.sub(r"\s+", "", str(text or "")).lower()


def shingles(text: str, size: int = SHINGLE) -> set[str]:
    t = _norm(text)
    return {t[i:i + size] for i in range(max(0, len(t) - size + 1))}


def jaccard(a: set[str], b: set[str]) -> float:
    return round(len(a & b) / len(a | b), 3) if a and b else 0.0


def _words(text: Any) -> set[str]:
    return {w for w in re.findall(r"[a-z]{3,}|[가-힣]{2,}", str(text or "").lower()) if w not in _LITTLE}


def owner(name: Any) -> str | None:
    """The possessive owner of a place name ("나린의 자취방" → "나린"), or None."""
    said = str(name or "").strip()
    match = _OWNER.match(said) or _EN_OWNER.match(said)
    return match.group(1) if match else None


def image_key(ref: Any) -> str:
    """The storage key of an image URL without host and query, so two URLs of one file compare equal."""
    text = re.sub(r"^https?://[^/]+/", "", str(ref or "")).split("?")[0]
    return text


# --- distinct episodes -----------------------------------------------------------------------


def distinct_episodes(texts: dict[str, str]) -> dict[str, str]:
    """``{projectId: episodeGroupId}``: projects whose source texts are near-identical (Jaccard ≥ 0.8)
    are one episode (copies made for comparisons). A project without text is its own episode."""
    keys = {pid: shingles(t) for pid, t in texts.items() if t}
    group = {pid: pid for pid in texts}
    ids = sorted(keys)
    for a, b in combinations(ids, 2):
        if jaccard(keys[a], keys[b]) >= SAME_TEXT:
            ga, gb = group[a], group[b]
            for pid, g in group.items():
                if g == gb:
                    group[pid] = ga
    return group


# --- candidate relationships -----------------------------------------------------------------


def _evidence(a: dict[str, Any], b: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    shared_images = {image_key(i["imageRef"]) for i in a["images"]} & {image_key(i["imageRef"]) for i in b["images"]}
    if shared_images:
        out.append({"kind": "same_image_file", "weight": "strong", "detail": sorted(shared_images)[:2]})
    if a["backgroundId"] == b["backgroundId"] and a["projectId"] != b["projectId"]:
        out.append({"kind": "same_doc_id", "weight": "strong", "detail": "a project copy keeps its sheets' doc IDs"})
    src_a, src_b = a.get("seriesSource") or {}, b.get("seriesSource") or {}
    if (src_a.get("docId") == b["backgroundId"] and src_a.get("projectId") == b["projectId"]) or (
            src_b.get("docId") == a["backgroundId"] and src_b.get("projectId") == a["projectId"]):
        out.append({"kind": "series_copy", "weight": "strong"})
    if a["placeKey"] == b["placeKey"] and not a["placeKey"].startswith("unlinked:"):
        out.append({"kind": "same_place_key", "weight": "strong", "detail": a["placeKey"]})
    elif set(a["placeIds"]) & set(b["placeIds"]):
        out.append({"kind": "same_place_id", "weight": "medium", "detail": sorted(set(a["placeIds"]) & set(b["placeIds"]))})
    if _norm(a["name"]) and _norm(a["name"]) == _norm(b["name"]):
        out.append({"kind": "same_name", "weight": "medium", "detail": a["name"]})
    elements_a = {_norm(e.get("element")) for e in ((a.get("record") or {}).get("elements") or [])}
    elements_b = {_norm(e.get("element")) for e in ((b.get("record") or {}).get("elements") or [])}
    if elements_a and elements_b:
        overlap = round(len(elements_a & elements_b) / len(elements_a | elements_b), 2)
        if overlap >= 0.5:
            out.append({"kind": "record_elements_overlap", "weight": "medium", "detail": overlap})
    words = jaccard(_words(f"{a['name']} {a['description']}"), _words(f"{b['name']} {b['description']}"))
    if words >= 0.3:
        out.append({"kind": "description_overlap", "weight": "weak", "detail": words})
    if owner(a["name"]) and owner(a["name"]) == owner(b["name"]):
        out.append({"kind": "same_owner", "weight": "weak", "detail": owner(a["name"])})
    return out


def classify_pair(a: dict[str, Any], b: dict[str, Any], evidence: list[dict[str, Any]]) -> tuple[str, str] | None:
    """``(relationship, confidence)`` or None. Relationships:
    - ``same_room``: the same physical room (a series or project copy, the same picture, or one place with
      matching contents);
    - ``same_location_other_angle``: one place drawn twice, contents not compared;
    - ``same_environment_other_room``: one owner or building, a different room;
    - ``similar_maybe_different``: alike in type and words, but no identity evidence.
    """
    kinds = {e["kind"] for e in evidence}
    type_a, type_b = env.room_type(a["name"], a["description"]), env.room_type(b["name"], b["description"])
    if kinds & {"same_image_file", "series_copy", "same_doc_id"}:
        return "same_room", "high"
    if "same_place_key" in kinds or "same_place_id" in kinds:
        if "record_elements_overlap" in kinds or "same_name" in kinds:
            return "same_room", "medium"
        return "same_location_other_angle", "medium" if "same_place_key" in kinds else "low"
    if "same_owner" in kinds and type_a != type_b and "unknown" not in (type_a, type_b):
        return "same_environment_other_room", "low"
    if type_a == type_b and type_a != "unknown" and ("description_overlap" in kinds or "same_name" in kinds):
        return "similar_maybe_different", "low"
    return None


def candidates(rows: list[dict[str, Any]], scope_of: Any) -> list[dict[str, Any]]:
    """Every candidate relationship between two backgrounds of one scope (a series, or one project)."""
    out = []
    for a, b in combinations(rows, 2):
        if scope_of(a) != scope_of(b):
            continue
        evidence = _evidence(a, b)
        found = classify_pair(a, b, evidence)
        if found:
            out.append({"a": f"{a['projectId']}/{a['backgroundId']}", "b": f"{b['projectId']}/{b['backgroundId']}",
                        "aName": a["name"], "bName": b["name"], "relationship": found[0], "confidence": found[1],
                        "evidence": evidence, "action": "human review; nothing merged"})
    return out


# --- ranking ---------------------------------------------------------------------------------

WEIGHTS = {"episodes": 3.0, "scenes": 1.0, "shots": 0.25, "projects": 1.0, "continuity": 4.0}


def places(rows: list[dict[str, Any]], episode_of: dict[str, str]) -> list[dict[str, Any]]:
    """Per place key: backgrounds, projects, distinct episodes, scenes, shots, and the score.

    Score = 3 × distinct episodes + 1 × scenes + 0.25 × shots + 1 × projects + 4 if it recurs across
    distinct episodes (the cross-episode continuity impact). Projects that are copies of one episode count
    once: as one episode, and with the scenes and shots of their busiest copy (``scenesAllCopies`` and
    ``shotsAllCopies`` keep the raw sums). ``projects`` still counts every copy: it is the migration
    footprint, not story reuse.
    """
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault(row["placeKey"], []).append(row)
    out = []
    for key, members in groups.items():
        projects = sorted({m["projectId"] for m in members})
        episodes = sorted({episode_of.get(p, p) for p in projects})
        per_project_scenes = {}
        per_project_shots = {}
        for m in members:  # one place may have several backgrounds in a project: count its use once
            per_project_scenes[m["projectId"]] = max(per_project_scenes.get(m["projectId"], 0), m.get("scenes") or 0)
            per_project_shots[m["projectId"]] = max(per_project_shots.get(m["projectId"], 0), m.get("shots") or 0)
        per_episode_scenes: dict[str, int] = {}
        per_episode_shots: dict[str, int] = {}
        for p in projects:
            ep = episode_of.get(p, p)
            per_episode_scenes[ep] = max(per_episode_scenes.get(ep, 0), per_project_scenes.get(p, 0))
            per_episode_shots[ep] = max(per_episode_shots.get(ep, 0), per_project_shots.get(p, 0))
        scenes, shots = sum(per_episode_scenes.values()), sum(per_episode_shots.values())
        cross = len(episodes) >= 2
        score = (WEIGHTS["episodes"] * len(episodes) + WEIGHTS["scenes"] * scenes + WEIGHTS["shots"] * shots
                 + WEIGHTS["projects"] * len(projects) + (WEIGHTS["continuity"] if cross else 0))
        out.append({
            "placeKey": key, "names": sorted({m["name"] for m in members if m["name"]}),
            "pipeline": sorted({m["pipeline"] for m in members}), "seriesId": members[0].get("seriesId"),
            "backgrounds": len(members), "projects": len(projects), "episodes": len(episodes),
            "duplicateEpisodeCopies": len(projects) - len(episodes), "scenes": scenes, "shots": shots,
            "scenesAllCopies": sum(per_project_scenes.values()), "shotsAllCopies": sum(per_project_shots.values()),
            "crossEpisode": cross,
            "recurring": len(episodes) >= env.RECURRENCE["episodes"]
            or max(per_project_scenes.values(), default=0) >= env.RECURRENCE["scenesInEpisode"],
            "score": round(score, 2),
            "members": [f"{m['projectId']}/{m['backgroundId']}" for m in members],
        })
    out.sort(key=lambda r: (-r["score"], -r["scenes"], r["placeKey"]))
    for i, row in enumerate(out, start=1):
        row["rank"] = i
    return out


# --- completeness ----------------------------------------------------------------------------


def completeness(members: list[dict[str, Any]], graph_info: dict[str, Any] | None = None) -> dict[str, Any]:
    """What is known about one place, from its backgrounds' records, references and images.
    Anything not present is ``unknown``; nothing is inferred beyond the stored data."""
    elements = [e for m in members for e in ((m.get("record") or {}).get("elements") or [])]
    categories = [env.classify(f"{e.get('element')} {e.get('identity') or ''}") for e in elements]
    doors = sum(1 for e in elements if re.search(r"(?<!in)(?<!out)door(?![- ]?(?:mat|bell|stop|knob|plate))|\b(?:gate|entrance|entryway)s?\b|(?<![가-힣])문(?![가-힣])|현관", str(e.get("element") or "").lower()))
    windows = sum(1 for e in elements if re.search(r"window|창문|(?<![가-힣])창(?![가-힣])", str(e.get("element") or "").lower()))
    walls = {e.get("wall") for e in elements if e.get("wall")}
    images = [i for m in members for i in m["images"]]
    plates = [i for i in images if i.get("rc3View")]
    faced = {i.get("faces") for i in plates if i.get("faces")}
    # A named camera angle ("front", "wide"…); "medium" and "master" are the default single picture, not a viewpoint.
    named = sorted({i["angle"] for i in images if not i.get("rc3View") and i["angle"] not in ("medium", "master", "")})
    analysis = [m.get("referenceAnalysis") for m in members if m.get("referenceAnalysis")]
    graph = graph_info or {}

    def state(ok: bool, partial: bool = False) -> str:
        return "known" if ok else "partial" if partial else "unknown"

    return {
        "architecturalStructure": state(False, partial=bool(walls)),
        "objectInventory": state(len(elements) >= 5, partial=bool(elements)),
        "objects": len(elements),
        "objectCategories": {c: categories.count(c) for c in sorted(set(categories))},
        "doorsAndWindows": state(False, partial=bool(doors or windows)) if elements else "unknown",
        "doors": doors, "windows": windows,
        "roomDimensions": "unknown",
        "spatialRelationships": state(False, partial=bool(walls)),
        "wallsWithElements": sorted(walls),
        "multiAngleReferences": state(len(faced) >= 3, partial=len(images) >= 2),
        "images": len(images), "plates": len(plates), "platesFacing": sorted(faced), "namedAngles": named,
        "connectedRoomEvidence": state(False, partial=bool(graph.get("openings"))),
        "openingsInScenes": graph.get("openings", [])[:6],
        "cameraPerspective": state(False, partial=bool(faced) or bool(named)),
        "referenceAnalysis": bool(analysis),
        "placeRecord": any(m.get("record") for m in members),
    }
