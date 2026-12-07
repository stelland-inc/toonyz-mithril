"""CD-104: who watches a dream, a memory or a vision from outside it (cd104-2026-12-08/01-design.md).

In a dream watched as a spectator the watcher is off-frame (the camera is where they look from; their thoughts and
reactions are heard) unless the script places them in the shot. Three code rules put such a watcher into frames the
script never placed them in (the SC-2c presence check, the take rule's ``REACTION_UNSEEN`` and the faces sent to v4
staging); they ask here who is exempt. The decision itself stays with Direction and staging (prompt rules); this module
only says, from the script's structure, who watches and where they are placed.

A **watcher** of a scene is a cast member (a ``C_`` ID in its beats' ``actor_refs``) when the scene's timeline
(``story_position.scene_timelines``) is a dream, an imagined scene or a flashback, they have no ``action`` beat in it,
and the scene also holds a younger form of the same person (#984: the same name part, a suffix in
``story_position._YOUNGER``) while theirs is not one: the present self watching their younger self. Nothing else is
guessed: a dreamer with no younger self in the dream is left to the prompt rules.

A watcher is **placed** in a shot when one of its ``primary_beat_ids`` is their ``dialogue`` beat said aloud: delivery
not ``voiceover``, and not a voice-over line the script step made spoken (``thought_beats``). A thought never places.

Pure: no I/O, no settings, no provider.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from app.core import story_position

WATCHED_TIMELINES = frozenset({"dream", "imagined", "flashback"})
VOICEOVER = "voiceover"

# The staging payload's sentence for a scene with watchers (after the timeline's own note). ``{ids}``: their IDs.
WATCHER_NOTE = (
    "{ids} watch this scene from outside it, as a spectator. Keep them out of in_frame: the camera is at their point of "
    "view. Put one of them in in_frame only in a shot where the script has them speak aloud to someone here, or reach "
    "for, touch or run to someone or something here. Their thoughts and reactions alone never put them in the frame."
)


@dataclass(frozen=True)
class Watchers:
    """``by_scene``: each scene's watchers, in script order (scenes with none are left out). ``thoughts``: the beat IDs
    of voice-over lines the script step made spoken; they never place anyone."""

    by_scene: Mapping[str, tuple[str, ...]]
    thoughts: frozenset[str] = field(default_factory=frozenset)

    def __bool__(self) -> bool:
        return bool(self.by_scene)

    def of(self, scene_id: Any) -> tuple[str, ...]:
        return tuple(self.by_scene.get(scene_id) or ())

    def away(self, scene_id: Any, beats: Mapping[Any, Any], shot: Mapping[str, Any]) -> frozenset[str]:
        """The scene's watchers the shot does not place (``beats``: the script's beats by ID)."""
        return frozenset(w for w in self.of(scene_id) if not _placed(w, beats, shot, self.thoughts))


def _placed(who: str, beats: Mapping[Any, Any], shot: Mapping[str, Any], thoughts: frozenset[str]) -> bool:
    return any(isinstance(beat, dict) and beat.get("kind") == "dialogue" and who in (beat.get("actor_refs") or [])
               and beat.get("delivery") != VOICEOVER and beat_id not in thoughts
               for beat_id in shot.get("primary_beat_ids") or [] for beat in [beats.get(beat_id)])


def _cast(scene: Mapping[str, Any]) -> list[str]:
    """The scene's characters (``C_`` IDs with a #984 name part), in script order, once each."""
    return list(dict.fromkeys(ref for beat in scene.get("beats") or [] for ref in beat.get("actor_refs") or []
                              if isinstance(ref, str) and ref.startswith("C_") and story_position._name_and_age(ref)[0]))


def _scene_watchers(scene: Mapping[str, Any]) -> tuple[str, ...]:
    cast = _cast(scene)
    acting = {ref for beat in scene.get("beats") or [] if beat.get("kind") == "action"
              for ref in beat.get("actor_refs") or []}
    younger = {name for name, age in map(story_position._name_and_age, cast) if age in story_position._YOUNGER}
    out = []
    for who in cast:
        name, age = story_position._name_and_age(who)
        if who not in acting and age not in story_position._YOUNGER and name in younger:
            out.append(who)
    return tuple(out)


def find(script: Mapping[str, Any] | None, timelines: Mapping[str, Any] | None,
         thoughts: frozenset[str] = frozenset()) -> Watchers:
    """The watchers of every watched scene of ``script`` (``timelines``: ``{sceneId: {timeline, ...}}``)."""
    by_scene: dict[str, tuple[str, ...]] = {}
    for scene in (script or {}).get("scenes") or []:
        scene_id = scene.get("scene_id")
        if not scene_id or ((timelines or {}).get(scene_id) or {}).get("timeline") not in WATCHED_TIMELINES:
            continue
        found = _scene_watchers(scene)
        if found:
            by_scene[scene_id] = found
    return Watchers(by_scene, frozenset(thoughts))


def thought_beats(run: Mapping[str, Any] | None) -> frozenset[str]:
    """The beats the script step turned from voice-over into spoken lines (``run.voiceoverRepairs``)."""
    repairs = (run or {}).get("voiceoverRepairs") or []
    return frozenset(r["beatId"] for r in repairs if isinstance(r, dict) and r.get("to") == "spoken" and r.get("beatId"))


def beats_of(script: Mapping[str, Any] | None) -> dict[Any, Any]:
    return {b.get("beat_id"): b for scene in (script or {}).get("scenes") or [] for b in scene.get("beats") or []}


def seen(notes: list[dict[str, Any]], direction: Mapping[str, Any] | None, script: Mapping[str, Any] | None,
         watchers: Watchers | None) -> list[tuple[str, str]]:
    """``(shot_id, watcher)`` for each watcher a shot's take names in ``faces_seen`` where the shot does not place them,
    in shot order, then the take's order."""
    if not watchers:
        return []
    beats = beats_of(script)
    faces = {n.get("shot_id"): (n.get("take") or {}).get("faces_seen") or [] for n in notes}
    out = []
    for shot in (direction or {}).get("shots") or []:
        away = watchers.away(shot.get("scene_id"), beats, shot)
        out += [(str(shot.get("shot_id")), who) for who in dict.fromkeys(faces.get(shot.get("shot_id")) or [])
                if who in away]
    return out


def staging_timeline(info: dict[str, Any], ids: tuple[str, ...]) -> dict[str, Any]:
    """The staging payload's ``timeline`` for a scene with watchers ``ids``: ``info`` with ``watchers`` and the note's
    watcher sentence; ``info`` itself when there are none."""
    if not ids:
        return info
    line = WATCHER_NOTE.format(ids=", ".join(ids))
    note = f"{info['note']} {line}" if info.get("note") else line
    return {**info, "note": note, "watchers": list(ids)}


def faces_without(faces: dict[str, list[str]] | None, scene_id: Any, shots: list[dict[str, Any]],
                  beats: Mapping[Any, Any], watchers: Watchers | None) -> dict[str, list[str]] | None:
    """``faces`` with each of the scene's shots' unplaced watchers left out (the shots of other scenes as they are)."""
    if not faces or not watchers or not watchers.of(scene_id):
        return faces
    out = dict(faces)
    for shot in shots:
        shot_id = shot.get("shot_id")
        if shot_id in out:
            away = watchers.away(scene_id, beats, shot)
            out[shot_id] = [f for f in out[shot_id] if f not in away]
    return out
