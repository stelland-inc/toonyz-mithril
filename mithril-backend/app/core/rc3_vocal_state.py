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


def _locate(direction_doc: dict[str, Any] | None, shot_id: str) -> tuple[list[dict[str, Any]], int] | None:
    if not sg.graph_is_current(direction_doc):
        return None
    for entry in (direction_doc or {}).get("sceneGraphs", {}).values():
        graph = (entry or {}).get("graph")
        if not graph or (entry or {}).get("error"):
            continue
        shots = ((graph or {}).get("scene") or {}).get("shots") or []
        index = next((i for i, s in enumerate(shots) if s.get("shot_id") == shot_id), None)
        if index is not None:
            return shots, index
    return None


def _cried(performance: dict[str, Any]) -> bool:
    nuances = {performance.get(k) for k in ("nuance", "start_nuance", "end_nuance")}
    return any(str(n or "").startswith("cry.") for n in nuances) and (performance.get("intensity") or 0) >= _CRY_INTENSITY


def vocal_states(direction_doc: dict[str, Any] | None, shot_id: str, speaker: str) -> list[dict[str, Any]]:
    """``[{kind, source}]``: the speaker's voice-only states at the start of ``shot_id``."""
    found = _locate(direction_doc, shot_id)
    if not found or not speaker:
        return []
    shots, index = found
    states: dict[str, str] = {}
    for shot in shots[:index]:
        earlier = shot.get("shot_id")
        for event in shot.get("events") or []:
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
