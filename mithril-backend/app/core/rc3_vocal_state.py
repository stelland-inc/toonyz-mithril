"""Audit P3.1 (VOX-10, architecture L2): voice-only states. Pure: no I/O.

A speaker's vocal condition came only from the *visible* condition of the scene state, so a voice
never stayed hoarse after a scream, or caught after crying, unless the picture showed it. These
states are read by code from what happened earlier in the same scene to the speaker:

- they shouted a line → **hoarse**;
- they cried at intensity 3 or more → **sniffling**;
- they fell or were pushed → **out of breath**.

A state lasts to the end of the scene. Each one names its source, so the PD can see why.
"""

from __future__ import annotations

from typing import Any

from app.core import rc3_scene_graph as sg

HOARSE, SNIFFLING, BREATHLESS = "hoarse", "sniffling", "out of breath"
_BREATH_VERBS = ("fall", "push")
_CRY_INTENSITY = 3


def _locate(direction_doc: dict[str, Any] | None,
            shot_id: str) -> tuple[dict[str, Any], list[dict[str, Any]], int] | None:
    if not sg.graph_is_current(direction_doc):
        return None
    for entry in (direction_doc or {}).get("sceneGraphs", {}).values():
        graph = (entry or {}).get("graph")
        if not graph or (entry or {}).get("error"):
            continue
        shots = ((graph or {}).get("scene") or {}).get("shots") or []
        index = next((i for i, s in enumerate(shots) if s.get("shot_id") == shot_id), None)
        if index is not None:
            return graph, shots, index
    return None


def _cried(performance: dict[str, Any]) -> bool:
    nuances = {performance.get(k) for k in ("nuance", "start_nuance", "end_nuance")}
    return any(str(n or "").startswith("cry.") for n in nuances) and (performance.get("intensity") or 0) >= _CRY_INTENSITY


def vocal_states(direction_doc: dict[str, Any] | None, shot_id: str, speaker: str) -> list[dict[str, Any]]:
    """``[{kind, source}]``: the speaker's voice-only states at the start of ``shot_id``.

    SA-P4 P4-F.d-3 (QFD-7): a stamped scene is read through the registered ``vocal_events`` reader, so a fall or a push
    winds the speaker only when the verified walk applied it; with no reader, or a scene the engine did not walk, it fails
    closed. Shouts and cries are read from the performances as staged (QFD-8), as before."""
    found = _locate(direction_doc, shot_id)
    if not found or not speaker:
        return []
    graph, shots, index = found
    applied = sg._v2("vocal_events", graph) if sg._stamped(graph) else None
    states: dict[str, str] = {}
    for k, shot in enumerate(shots[:index]):
        earlier = shot.get("shot_id")
        for j, event in enumerate(shot.get("events") or []):
            if applied is not None and j not in applied[k]:
                continue  # rejected, unanswered or never applied: it never reaches the voice
            if event.get("verb") in _BREATH_VERBS and speaker in (event.get("actor"), event.get("target")):
                states[BREATHLESS] = f"event:{earlier}:{event.get('verb')}"
        for performance in shot.get("performances") or []:
            if performance.get("entity_id") != speaker:
                continue
            if (performance.get("line") or {}).get("loudness") == "shout":
                states[HOARSE] = f"performance:{earlier}:shout"
            if _cried(performance):
                states[SNIFFLING] = f"performance:{earlier}:cry"
    return [{"kind": kind, "source": source} for kind, source in states.items()]
