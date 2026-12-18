"""Batch 7 (intent rc3-episodes-are-silent-between-lines): the sound under the picture.

Code writes the plan from the scene graphs (design §9.5):
- one ambience bed per place and time of day, shared by consecutive scenes in the same place
  and time, so it runs under every cut inside them;
- one instrumental music cue per scene, from the main character's performance arc;
- Foley cues from events. With the Foley gate (batch 17) the clip check times each event and
  the cut lays the cue at that moment; without it they are listed for the PD only.

``segments`` lays the plan on a cut's clips; the cut handler renders and mixes them.
"""

from __future__ import annotations

from typing import Any

from app.core import rc3_scene_graph as sg
from app.core import rc3_vocal_plan

_MOODS = {
    "neutral": "calm and understated",
    "laugh": "light and playful",
    "smile": "warm and gentle",
    "cry": "sorrowful",
    "anger": "tense and aggressive",
    "fear": "ominous and tense",
    "surprise": "suspenseful",
    "cognition": "mysterious and searching",
    "social": "emotional and intimate",
}
_DARK = {"laugh.sinister", "smile.sinister", "smile.manipulative", "anger.cold", "social.contempt"}

_FOLEY = {
    "open": "{target} opening",
    "close": "{target} closing",
    "fall": "a body falling to the ground",
    "push": "a hard shove and a stumble",
    "hug": "clothes rustling in an embrace",
    "pick_up": "{target} being picked up",
    "put_down": "{target} being set down",
    "hand_over": "{target} being handed over",
    "enter": "footsteps coming in",
    "exit": "footsteps going away",
    "sit": "someone sitting down",
    "stand": "someone getting up",
    "injure": "a sharp impact",
}


# How far one scene's bed runs under the other where two meet (``rc4_scene_joins_enabled``).
BED_LEAD_SEC = 0.5

FOLEY_VERBS = frozenset(_FOLEY)


def mood(nuance: str | None) -> str | None:
    if not nuance:
        return None
    if nuance in _DARK:
        return "dark and sinister"
    return _MOODS.get(nuance.split(".", 1)[0])


def _place(scene: dict[str, Any], state: dict[str, Any]) -> str:
    zones = {z.get("zone_id"): z.get("description") for z in (scene.get("geography") or {}).get("zones") or []}
    present = [c["zone"] for c in state["characters"].values() if c["present"] and c["zone"]]
    zone = present[0] if present else next(iter(zones), None)
    return (zones.get(zone) or "an unnamed place").strip().rstrip(".")


def _music(scene: dict[str, Any]) -> dict[str, Any] | None:
    """The main character's arc: the one with the most performances, first nuance to last."""
    performances = [p for s in scene.get("shots") or [] for p in s.get("performances") or []]
    if not performances:
        return None
    counts: dict[str, int] = {}
    for p in performances:
        counts[p.get("entity_id")] = counts.get(p.get("entity_id"), 0) + 1
    main = max(counts, key=lambda entity_id: counts[entity_id])
    arc = [p for p in performances if p.get("entity_id") == main]
    start = arc[0].get("start_nuance") or arc[0].get("nuance")
    end = arc[-1].get("end_nuance") or arc[-1].get("nuance")
    first, last = mood(start), mood(end)
    if not first and not last:
        return None
    first = first or last
    line = first if not last or last == first else f"{first}, building to {last}"
    return {
        "from": start,
        "to": end,
        "mood": line,
        "prompt": f"Instrumental underscore for a scene in an animated drama: {line}. "
        "Subtle, sits under dialogue, no vocals.",
    }


def _foley(scene: dict[str, Any], names: dict[str, str], timed: list[list[int]] | None = None) -> list[dict[str, Any]]:
    """``timed`` (SA-P4 P4-F.d-2, QFD-4): for a stamped scene, each shot's indices of the events the clip check times;
    only those are cued, with the same wording and keys. None (an unstamped scene): every staged event, as before."""
    out = []
    for index, shot in enumerate(scene.get("shots") or []):
        for i, event in enumerate(shot.get("events") or []):
            if timed is not None and i not in timed[index]:
                continue  # not applied by the verified walk, or never timed: no cue
            text = _FOLEY.get(event.get("verb"))
            if not text:
                continue
            target = (names.get(event.get("target")) or "something").strip().rstrip(".")
            out.append(
                {
                    "shot_id": shot.get("shot_id"),
                    "verb": event.get("verb"),
                    "prompt": text.format(target=target),
                    # Batch 17: the event's place in its shot, as the clip check times it.
                    "event": f"{shot.get('shot_id')}#{i}",
                }
            )
    return out


def plan_from_graphs(direction: dict[str, Any] | None, scene_graphs: dict[str, Any] | None) -> dict[str, Any] | None:
    """The sound plan, in the direction's scene order; None when no scene has a usable graph."""
    order: list[str] = []
    for shot in (direction or {}).get("shots") or []:
        if shot.get("scene_id") not in order:
            order.append(shot.get("scene_id"))
    scenes = []
    for scene_id in order:
        entry = (scene_graphs or {}).get(scene_id) or {}
        graph = entry.get("graph")
        if not graph or entry.get("error"):
            continue
        scene = graph.get("scene") or {}
        state = sg.initial_state(graph)
        geography = scene.get("geography") or {}
        names = {
            **{o.get("opening_id"): o.get("description") for o in geography.get("openings") or [] if o.get("description")},
            **{p: v["description"] for p, v in state["props"].items() if v.get("description")},
        }
        place = _place(scene, state)
        # SA-P4 P4-F.d-2 (QFD-4, QFD-6): a stamped scene is cued from the registered v2 reader's timed events; a scene
        # the engine did not walk, or no reader, fails the whole plan closed. Unstamped scenes are read as before.
        timed = sg._v2("audio_events", graph)["timed"] if sg._stamped(graph) else None
        time = ((scene.get("look") or {}).get("time_of_day") or "").strip()
        where = f"{place}, {time}" if time else place
        scenes.append(
            {
                "scene_id": scene_id,
                "shot_ids": [s.get("shot_id") for s in scene.get("shots") or []],
                "ambience": {
                    "key": f"{place}|{time}",
                    "place": place,
                    "time": time,
                    "prompt": f"Ambient background sound of {where}: steady room tone and distant "
                    "surroundings. No music, no voices, no footsteps.",
                },
                "music": _music(scene),
                "foley": _foley(scene, names, timed),
                # Audio V7: laid only with the vocal layer gate.
                "vocal": rc3_vocal_plan.vocal_cues(graph),
            }
        )
    return {"version": 1, "scenes": scenes} if scenes else None


def sound_plan(direction_doc: dict[str, Any] | None) -> dict[str, Any] | None:
    """The plan from a current direction doc, or None (no graphs, stale, or all failed)."""
    if not sg.graph_is_current(direction_doc):
        return None
    doc = direction_doc or {}
    return plan_from_graphs(doc.get("direction"), doc.get("sceneGraphs"))


def segments(
    plan: dict[str, Any] | None,
    shot_ids: list[str],
    durations: list[float],
    event_times: dict[str, float] | None = None,
    trims_in: list[float] | None = None,
    rates: list[float] | None = None,
    own_effects: frozenset[str] = frozenset(),
    own_voices: frozenset[str] = frozenset(),
    bed_lead: float = 0.0,
) -> dict[str, list[dict[str, Any]]]:
    """Lay the plan on a cut: ``{beds, music, foley, vocal}`` in seconds.

    ``shot_ids`` and ``durations`` are the cut's clips in order. Consecutive clips under the same
    bed (or the same scene's cue) form one segment; a clip outside the plan breaks both.
    Batch 17: a Foley cue whose event the clip check timed (``event_times``, seconds in the clip
    as rendered) is laid at that moment, after the clip's trim and speed; others are left out.

    ``own_effects``: shots whose clip was made with its own effects, so no Foley cue is laid over them (it would play
    twice). ``own_voices``: those of them where someone speaks, so no gasp or breath is laid either.
    ``bed_lead``: where one bed follows another, the next one starts this much before its picture and the one before ends
    this much after the cut, so they cross over each other.
    """
    scene_of = {}
    for scene in (plan or {}).get("scenes") or []:
        for shot_id in scene["shot_ids"]:
            scene_of[shot_id] = scene
    beds: list[dict[str, Any]] = []
    music: list[dict[str, Any]] = []
    foley: list[dict[str, Any]] = []
    vocal: list[dict[str, Any]] = []
    bed_key = music_key = None
    t = 0.0
    for index, (shot_id, length) in enumerate(zip(shot_ids, durations, strict=True)):
        scene = scene_of.get(shot_id)
        trim = (trims_in or [])[index] if index < len(trims_in or []) else 0.0
        rate = (rates or [])[index] if index < len(rates or []) else 1.0
        for cue in (scene or {}).get("foley") or []:
            at = (event_times or {}).get(cue.get("event"))
            if cue.get("shot_id") != shot_id or at is None or shot_id in own_effects:
                continue
            offset = (at - (trim or 0.0)) / (rate or 1.0)
            if 0 <= offset < length:
                foley.append({"event": cue["event"], "prompt": cue["prompt"], "start": round(t + offset, 3)})
        # A shot can be in the cut more than once (a split clip, a copy): an entry that goes on
        # from the one before it of the same shot is not the start of the shot.
        continues = index > 0 and shot_ids[index - 1] == shot_id
        for cue in (scene or {}).get("vocal") or []:
            # Audio V7: at the timed event (a reaction just after it), or early in the shot for a
            # breath; an untimed event's cue is left out, as Foley is.
            if cue.get("shot_id") != shot_id or (continues and not cue.get("event")) or shot_id in own_voices:
                continue
            at = (event_times or {}).get(cue["event"]) if cue.get("event") else (trim or 0.0)
            if at is None:
                continue
            offset = (at + cue.get("delay", 0.0) - (trim or 0.0)) / (rate or 1.0)
            if 0 <= offset < length:
                vocal.append({"entity_id": cue["entity_id"], "kind": cue["kind"], "event": cue.get("event"),
                              "pan": cue.get("pan", 0.0), "start": round(t + offset, 3)})
        key = scene["ambience"]["key"] if scene else None
        if key and key == bed_key:
            beds[-1]["length"] += length
        elif key:
            beds.append({"key": key, "prompt": scene["ambience"]["prompt"], "start": t, "length": length})
        bed_key = key
        cue = scene.get("music") if scene else None
        mkey = scene["scene_id"] if cue else None
        if mkey and mkey == music_key:
            music[-1]["length"] += length
        elif mkey:
            music.append({"scene_id": mkey, "prompt": cue["prompt"], "start": t, "length": length})
        music_key = mkey
        t += length
    if bed_lead > 0:
        cuts = [(a, b, min(bed_lead, a["length"] / 2, b["length"] / 2)) for a, b in zip(beds, beds[1:], strict=False)
                if abs(a["start"] + a["length"] - b["start"]) < 1e-6]
        for a, b, lead in cuts:
            a["length"] += lead
            b["start"] -= lead
            b["length"] += lead
    for segment in (*beds, *music):
        segment["start"] = round(segment["start"], 3)
        segment["length"] = round(segment["length"], 3)
    return {"beds": beds, "music": music, "foley": foley, "vocal": vocal}
