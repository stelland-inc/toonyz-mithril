"""CD-104: who watches a dream, a memory or a vision from outside it (cd104-2026-12-08/01-design.md, 04-fix-report.md).

In a dream watched as a spectator the watcher is off-frame (the camera is where they look from; their thoughts and
reactions are heard) unless the script places them in the shot. Three code rules put such a watcher into frames the
script never placed them in (the SC-2c presence check, the take rule's ``REACTION_UNSEEN`` and the faces sent to v4
staging); they ask here who is exempt. The decision itself stays with Direction and staging (prompt rules); this module
only says, from the script's structure, who watches and where they are placed.

A **watcher** of a scene is a cast member (a ``C_`` ID in its beats' ``actor_refs``) when the scene's timeline
(``story_position.scene_timelines``) is a dream, an imagined scene or a flashback and the scene also holds a younger form
of the same person while theirs is not one: the present self watching their younger self. The pair is the #984 ID
convention only: the same base ID, the younger one ``<base>_<suffix>`` with a suffix of ``story_position._YOUNGER``
(``C_HAN`` and ``C_HAN_CHILD`` pair; ``C_HAN`` and ``C_HANA_CHILD`` never do). Nothing else is guessed: a dreamer with no
younger self in the dream is left to the prompt rules.

A watcher is **placed** in a shot, and only in that shot (CD104R-Medium-1, the owner's per-shot rule), when one of its
``primary_beat_ids`` is their own ``action`` beat, or their ``dialogue`` beat said aloud: delivery not ``voiceover``, and
not a voice-over line the script step made spoken (``thought_beats``). A thought never places.

**Their eyes** (owner, 2026-12-20; ``find(..., eyes=True)``, with one truth per shot): a watcher whom nobody in the dream
touches or answers is nowhere drawn in it, not even where they call out or reach for it. The camera is their eyes: the call is
heard from where it stands, and of the reach only their own hand and forearm come in from the lower edge. A grown woman who
stood in the meadow beside her own younger self was read as a third person, and the child seemed to have vanished. A watcher who
does take part (an ``action`` beat shared with somebody else of the scene, or a line said aloud that somebody else's line
answers at once) is placed per shot as above.

Pure: no I/O, no settings, no provider.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from app.core import story_position

WATCHED_TIMELINES = frozenset({"dream", "imagined", "flashback"})
VOICEOVER = "voiceover"


def watcher_note(who: str, placed: tuple[str, ...]) -> str:
    """The staging payload's sentences for one watcher (after the timeline's own note), naming the staging rules it
    overrides for them (CD104R-Medium-2) and the shots ``placed`` where the script places them."""
    shots = ", ".join(placed)
    where = f"in every shot except {shots}" if placed else "in every shot of this scene"
    text = (f"{who} watches this scene from outside it, as a spectator; the camera is at {who}'s point of view. For {who} "
            "this note overrides every staging rule that keeps a present character who acts, reacts or witnesses in the "
            "frame (In the frame, Faces, Witnesses, and never leaving a reaction out): keep "
            f"{who} out of in_frame and performances {where}, in no zone the camera can see; {who}'s reactions there are "
            f"only heard (breath, a sound, music), never shown in that shot, nor in the next one unless this note places "
            f"{who} there.")
    if placed:
        text += f" In {shots} the script has {who} act or speak aloud there: stage {who} there as any other character."
    return text


def eyes_note(who: str, acts: tuple[str, ...]) -> str:
    """``watcher_note`` for a watcher who is only the eyes of the scene; ``acts``: the shots where they call out or reach."""
    text = watcher_note(who, ())
    if acts:
        text += (f" In {', '.join(acts)} {who} calls out or reaches for what they see: their voice is heard from where the camera "
                 f"stands, and of {who} at most their own hand and forearm come in from the lower edge of the picture, as they see "
                 f"them. {who} is still not in in_frame there, and no one in the scene sees or touches them.")
    return text


@dataclass(frozen=True)
class Watchers:
    """``by_scene``: each scene's watchers, in script order (scenes with none are left out). ``thoughts``: the beat IDs
    of voice-over lines the script step made spoken; they never place anyone. Read-only all the way down (CD104R-Low-5):
    the mapping is a copy behind ``MappingProxyType``, each value a tuple, ``thoughts`` a frozenset."""

    by_scene: Mapping[str, tuple[str, ...]]
    thoughts: frozenset[str] = field(default_factory=frozenset)
    eyes: frozenset[tuple[str, str]] = field(default_factory=frozenset)  # ``(scene, watcher)`` who is only the eyes of it

    def __post_init__(self) -> None:
        object.__setattr__(self, "eyes", frozenset(self.eyes))
        object.__setattr__(self, "by_scene", MappingProxyType({k: tuple(v) for k, v in dict(self.by_scene).items()}))
        object.__setattr__(self, "thoughts", frozenset(self.thoughts))

    def __bool__(self) -> bool:
        return bool(self.by_scene)

    def of(self, scene_id: Any) -> tuple[str, ...]:
        return self.by_scene.get(scene_id) or ()

    def away(self, scene_id: Any, beats: Mapping[Any, Any], shot: Mapping[str, Any]) -> frozenset[str]:
        """The scene's watchers the shot does not place (``beats``: the script's beats by ID)."""
        return frozenset(w for w in self.of(scene_id) if (str(scene_id), w) in self.eyes or not _placed(w, beats, shot, self.thoughts))

    def acts_in(self, scene_id: Any, beats: Mapping[Any, Any], shots: Iterable[Mapping[str, Any]], who: str) -> tuple[str, ...]:
        """The shots in which a watcher who is only the eyes of the scene calls out or reaches, in shot order."""
        return tuple(str(s.get("shot_id")) for s in shots if (str(scene_id), who) in self.eyes and _placed(who, beats, s, self.thoughts))

    def placed_in(self, scene_id: Any, beats: Mapping[Any, Any],
                  shots: Iterable[Mapping[str, Any]]) -> tuple[tuple[str, tuple[str, ...]], ...]:
        """``((watcher, (shot ids that place them, in shot order)), ...)`` for the scene's watchers, in script order."""
        shots = list(shots)
        return tuple((w, tuple(str(s.get("shot_id")) for s in shots
                               if (str(scene_id), w) not in self.eyes and _placed(w, beats, s, self.thoughts)))
                     for w in self.of(scene_id))


def _placed(who: str, beats: Mapping[Any, Any], shot: Mapping[str, Any], thoughts: frozenset[str]) -> bool:
    return any(isinstance(beat, dict) and who in (beat.get("actor_refs") or [])
               and (beat.get("kind") == "action"
                    or (beat.get("kind") == "dialogue" and beat.get("delivery") != VOICEOVER and beat_id not in thoughts))
               for beat_id in shot.get("primary_beat_ids") or [] for beat in [beats.get(beat_id)])


def _cast(scene: Mapping[str, Any]) -> list[str]:
    """The scene's characters (``C_`` IDs with a #984 name part), in script order, once each."""
    return list(dict.fromkeys(ref for beat in scene.get("beats") or [] for ref in beat.get("actor_refs") or []
                              if isinstance(ref, str) and ref.startswith("C_") and story_position._name_and_age(ref)[0]))


def _scene_watchers(scene: Mapping[str, Any]) -> tuple[str, ...]:
    cast = _cast(scene)
    out = []
    for who in cast:
        name, age = story_position._name_and_age(who)
        if age not in story_position._YOUNGER and any(other.upper() == f"C_{name}_{suffix}"
                                                       for other in cast for suffix in story_position._YOUNGER):
            out.append(who)
    return tuple(out)


def _takes_part(who: str, scene: Mapping[str, Any], thoughts: frozenset[str]) -> bool:
    """Whether somebody else of the scene does something with ``who`` or answers them."""
    beats = [b for b in scene.get("beats") or [] if isinstance(b, dict)]

    def aloud(beat: Mapping[str, Any]) -> bool:
        return beat.get("kind") == "dialogue" and beat.get("delivery") != VOICEOVER and beat.get("beat_id") not in thoughts

    for beat, after in zip(beats, [*beats[1:], {}], strict=True):
        cast = [r for r in beat.get("actor_refs") or [] if isinstance(r, str) and r.startswith("C_")]
        if who not in cast:
            continue
        if beat.get("kind") == "action" and len(set(cast)) > 1:
            return True
        if aloud(beat) and aloud(after) and who not in (after.get("actor_refs") or []):
            return True
    return False


def find(script: Mapping[str, Any] | None, timelines: Mapping[str, Any] | None,
         thoughts: frozenset[str] = frozenset(), eyes: bool = False) -> Watchers:
    """The watchers of every watched scene of ``script`` (``timelines``: ``{sceneId: {timeline, ...}}``). ``eyes``: those who
    take no part in it are only its eyes (module text); False: the per-shot rule for everybody, as before."""
    by_scene: dict[str, tuple[str, ...]] = {}
    only: set[tuple[str, str]] = set()
    for scene in (script or {}).get("scenes") or []:
        scene_id = scene.get("scene_id")
        if not scene_id or ((timelines or {}).get(scene_id) or {}).get("timeline") not in WATCHED_TIMELINES:
            continue
        found = _scene_watchers(scene)
        if found:
            by_scene[scene_id] = found
            only |= {(str(scene_id), who) for who in found if eyes and not _takes_part(who, scene, thoughts)}
    return Watchers(by_scene, frozenset(thoughts), frozenset(only))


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


def for_review(direction: Mapping[str, Any] | None, script: Mapping[str, Any] | None,
               watchers: Watchers | None) -> list[dict[str, Any]]:
    """What the story review is told of them: ``[{scene_id, person, off_screen_in: [shots]}]``. Without it the review read a
    right point-of-view dream as a person the viewer never sees, and had her put back into it (demo of 2026-12-19)."""
    if not watchers:
        return []
    beats, shots = beats_of(script), (direction or {}).get("shots") or []
    out = []
    for scene_id, people in watchers.by_scene.items():
        here = [s for s in shots if s.get("scene_id") == scene_id]
        out += [{"scene_id": scene_id, "person": who, "off_screen_in": away} for who in people
                if (away := [str(s.get("shot_id")) for s in here if who in watchers.away(scene_id, beats, s)])]
    return out


def staging_timeline(info: dict[str, Any], placements: tuple[tuple[str, tuple[str, ...]], ...],
                     acts: Mapping[str, tuple[str, ...]] | None = None) -> dict[str, Any]:
    """The staging payload's ``timeline`` for a scene with watchers (``Watchers.placed_in``): ``info`` with ``watchers``
    (``[{entity_id, placed_in}]``) and one ``watcher_note`` per watcher after its note; ``info`` itself with none.
    ``acts``: for each watcher who is only the eyes of the scene, where they call out or reach (``eyes_note``)."""
    if not placements:
        return info
    lines = " ".join(eyes_note(who, acts[who]) if who in (acts or {}) else watcher_note(who, placed) for who, placed in placements)
    note = f"{info['note']} {lines}" if info.get("note") else lines
    return {**info, "note": note,
            "watchers": [{"entity_id": who, "placed_in": list(placed)} for who, placed in placements]}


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
