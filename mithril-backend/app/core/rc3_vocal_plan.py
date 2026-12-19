"""Audio V7 (intent rc3-voices-have-no-body-or-room): vocal cues and the room a line is in.

Pure. Code writes both from the scene graph; nothing is a model call.

**Vocal cues** (one per character per shot):
- events: ``injure`` (the hurt character, pain), ``fall`` (the faller, pain), ``push`` (the shoved
  character, grunt);
- reactions: a listener, reactor or witness reacting to an event in the same shot at intensity
  3+, by the family of their nuance (fear and surprise gasp, cry sobs, laugh laughs);
- conditions: someone out of breath in the shot's state who does not speak in it breathes.

A cue tied to an event is laid at the event's time from the clip check (batch 17), a reaction
``REACTION_DELAY`` after it; a breath is laid ``BREATH_AT`` into the shot.

**Space**: the room of a clip's dialogue from the zone its speaker is in (a reverb preset), and
its pan from the speaker's screen side.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_scene_graph as sg
from app.core import speech_language

REACTION_DELAY = 0.15
BREATH_AT = 0.4
MIN_REACTION_INTENSITY = 3

# kind -> (eleven_v3 audio tag, interjection by language)
VOCALS: dict[str, tuple[str, dict[str, str]]] = {
    "gasp": ("gasps", {"ko": "헉!", "en": "Ah!"}),
    "pain": ("in pain", {"ko": "윽…!", "en": "Agh…!"}),
    "grunt": ("grunts", {"ko": "읏!", "en": "Hngh!"}),
    "sob": ("sobbing", {"ko": "흑… 흐윽…", "en": "Hh… hhh…"}),
    "laugh": ("laughs", {"ko": "하하…", "en": "Haha…"}),
    "breath": ("breathing heavily", {"ko": "하아… 하아…", "en": "Hah… hah…"}),
}
_EVENTS = {"injure": ("target", "pain"), "fall": ("actor", "pain"), "push": ("target", "grunt")}
_REACTIONS = {"fear": "gasp", "surprise": "gasp", "cry": "sob", "laugh": "laugh"}
_BREATHLESS = ("out of breath", "breathless", "panting", "gasping", "exhausted")
SIDE_PAN = {"left": -0.35, "center": 0.0, "right": 0.35}

# zone words -> reverb preset; ``outdoors`` is dry. First match wins, so the specific comes first.
_ZONES = (
    ("small", ("car", "closet", "cupboard", "elevator", "lift", "booth", "phone box", "tent")),
    ("large", ("hall", "church", "cathedral", "temple", "cave", "tunnel", "gym", "warehouse", "stairwell",
               "auditorium", "palace", "throne", "station", "lobby", "atrium")),
    ("outdoors", ("street", "road", "alley", "park", "forest", "field", "garden", "yard", "rooftop", "beach",
                  "mountain", "river", "outside", "outdoor", "square", "courtyard", "market")),
    ("room", ("room", "bedroom", "kitchen", "office", "classroom", "corridor", "hallway", "bathroom", "apartment",
              "house", "home", "cafe", "café", "restaurant", "shop", "store", "library", "clinic", "hospital")),
)
REVERB = {
    "large": "aecho=0.8:0.7:70|140:0.25|0.15",
    "room": "aecho=0.8:0.85:18|32:0.12|0.08",
    "small": "aecho=0.8:0.9:8:0.1",
}


def interjection(kind: str, language: str | None) -> str:
    """The text a vocal cue is voiced from: ``[tag] interjection`` in the character's language."""
    tag, words = VOCALS[kind]
    return f"[{tag}] {words.get(language or 'ko') or words['ko']}"


def spoken_in_english(script: dict[str, Any] | None) -> frozenset[str]:
    """Who speaks only English lines in this script. A voice's profile starts as Korean whatever the novel's language, so a
    character of an English novel gasped in Korean; whoever has one Korean line keeps the profile's language."""
    said: dict[str, list[str | None]] = {}
    for scene in (script or {}).get("scenes") or []:
        for beat in scene.get("beats") or []:
            if beat.get("kind") == "dialogue" and beat.get("actor_refs"):
                said.setdefault(str(beat["actor_refs"][0]), []).append(speech_language.segment_language(str(beat.get("text") or "")))
    known = {who: {lang for lang in langs if lang} for who, langs in said.items()}
    return frozenset(who for who, langs in known.items() if langs == {"en"})


def _side(shot: dict[str, Any], entity_id: str) -> float:
    item = next((i for i in shot.get("in_frame") or [] if i.get("entity_id") == entity_id), None)
    return SIDE_PAN.get(str((item or {}).get("screen") or "center"), 0.0)


def vocal_cues(graph: dict[str, Any] | None, speakers: dict[str, set[str]] | None = None) -> list[dict[str, Any]]:
    """The scene's vocal cues, in shot order. ``speakers``: who speaks in each shot (a speaking
    character does not also breathe over their line).

    SA-P4 P4-F.d-2: a stamped scene is read through the registered ``audio_events`` reader. An event cue comes only
    from an event the clip check times (QFD-4), and a breath reads the shot's own verified end state (QFD-5); the
    wording, the mapping and the keys are unchanged. With no reader, or a scene the engine did not walk, it fails
    closed (QFD-6). Reactions and who is in frame or speaking are read from the shot as staged (QFD-8)."""
    scene = (graph or {}).get("scene") or {}
    audio = sg._v2("audio_events", graph) if sg._stamped(graph) else None
    states, _ = sg.walk(graph) if audio is None else ([], [])
    characters = set(sg.initial_state(graph)["characters"])
    out: list[dict[str, Any]] = []
    for index, shot in enumerate(scene.get("shots") or []):
        shot_id = shot.get("shot_id")
        seen: set[str] = set()

        def add(entity: Any, kind: str, event: str | None, delay: float, shot: dict = shot, sid: Any = shot_id) -> None:
            if entity in characters and entity not in seen:
                seen.add(entity)
                out.append({"shot_id": sid, "entity_id": entity, "kind": kind, "event": event, "delay": delay,
                            "pan": _side(shot, entity)})

        for i, event in enumerate(shot.get("events") or []):
            if audio is not None and i not in audio["timed"][index]:
                continue  # not applied by the verified walk, or never timed: no cue
            found = _EVENTS.get(event.get("verb"))
            if found:
                add(event.get(found[0]), found[1], f"{shot_id}#{i}", 0.0)
        for p in shot.get("performances") or []:
            reacts = str(p.get("reacts_to") or "")
            kind = _REACTIONS.get(str(p.get("end_nuance") or p.get("nuance") or "").split(".", 1)[0])
            if (
                kind
                and reacts.startswith(f"{shot_id}#")
                and p.get("role") in ("listener", "reactor", "witness")
                and (p.get("intensity") or 0) >= MIN_REACTION_INTENSITY
            ):
                add(p.get("entity_id"), kind, reacts, REACTION_DELAY)
        if audio is not None:
            after = audio["ends"][index]["characters"]  # the shot's own end, never the next shot's first frame
        else:
            after = states[index + 1]["characters"] if index + 1 < len(states) else {}
        visible = {i.get("entity_id") for i in shot.get("in_frame") or []}
        talking = (speakers or {}).get(shot_id, set()) | {
            p.get("entity_id") for p in shot.get("performances") or [] if p.get("role") == "speaker"
        }
        for entity, state in after.items():
            condition = str(state.get("condition") or "").lower()
            if entity in visible and entity not in talking and any(
                w in condition for w in _BREATHLESS
            ):
                add(entity, "breath", None, BREATH_AT)
    return out


def zone_preset(description: str | None) -> str | None:
    """The reverb preset of a zone's description (None: dry, outdoors or unknown)."""
    text = (description or "").lower()
    for preset, words in _ZONES:
        # Whole words: a hallway is not a hall, a warehouse is not a house.
        if any(re.search(rf"\b{re.escape(w)}\b", text) for w in words):
            return None if preset == "outdoors" else preset
    return None


def space(direction_doc: dict[str, Any] | None, shot_id: str, speaker: str | None) -> dict[str, Any]:
    """``{"reverb": preset | None, "pan": float}`` for a clip whose line ``speaker`` speaks."""
    graph = sg._current_graph_with(direction_doc, shot_id)
    scene = (graph or {}).get("scene") or {}
    shot = next((s for s in scene.get("shots") or [] if s.get("shot_id") == shot_id), None)
    if not graph or not shot:
        return {"reverb": None, "pan": 0.0}
    entity = speaker or next((i.get("entity_id") for i in shot.get("in_frame") or []), None)
    shots = scene.get("shots") or []
    index = shots.index(shot)
    states, _ = sg.walk(graph)
    zone = ((states[index]["characters"].get(entity) or {}).get("zone")) if entity else None
    zones = {z.get("zone_id"): z.get("description") for z in (scene.get("geography") or {}).get("zones") or []}
    return {"reverb": zone_preset(zones.get(zone)), "pan": _side(shot, entity) if speaker else 0.0}
