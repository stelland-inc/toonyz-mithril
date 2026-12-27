"""What staging is told of a shot's first picture (spatial ownership, stage 2; ``rc3_staging_first_picture_enabled``, off).

On the v4 staging path only. The template of a request gets the block below last, and v4's one sentence that calls a door
"never a place to stand" is replaced, not contradicted; the reply schema gets plain fields and two short lists, no enum. Off:
neither is touched, byte for byte. ``kneel`` joins the verbs: the postures always had kneeling, and no event could bring it. What the reply may say is settled in code (``app.core.rc3_first_picture``)."""

from __future__ import annotations

import copy
from typing import Any

from app.core.rc3_first_picture import (
    ACTION,
    BURNING,
    CONTACTS,
    DOORWAY,
    KNEEL,
    NOT_STAGED,
    REPLACES,
    TIMING,
    TOLD_IN,
)
from app.prompts.base import PromptTemplate

VERSION = "first-v6"

NEVER_A_PLACE = "is the boundary, never a place to stand."
STILL_NOT_A_ZONE = "is the boundary, never a zone: someone who stands right in it keeps the zone of their own side and has doorway (see FIRST PICTURE)."

RC3_FIRST_PICTURE_TEXT = """FIRST PICTURE
A shot's first picture is the moment its entry_state tells. Whoever and whatever entry_state shows is so in that picture, not a moment later.
- Keep two things apart. A state is how things are at one moment: where someone is, how they hold themselves, whom or what they touch, what they hold, where a thing is. An event is something that takes place and changes a state. An event that is over does not undo its result, and a result that is there does not say which event brought it, or that an event told in this shot is over.
- timing, on every event, whatever the action: judge it by what the text means, in any language and any words, never by one word in it.
  - "before": it is over when the first picture is taken, and what it changed is there.
  - "under_way": it has begun and is not over in the first picture; the shot shows the rest of it.
  - "during": it has not begun in the first picture; it begins and ends in the shot.
  - "unclear": the text can be read in more than one of these ways. Say so; never choose one to be done with it.
- An event is written once, in the shot in which it ends (or, when it ends between two shots, "before" in the later one). What an earlier shot, or entry, already did is still so: do not write it again. What this shot is there to show happening is never "before". What the text only announces, wants, fears or remembers is no event.
- "before" events come first in their shot, right after a reblock. They need source_refs as always. reblock, change_outfit, an ability and a change of identity are never "before".
- The verbs name changes the scene can keep, not every action there is. When the action is exactly the verb, action is null. When it is another action that makes that same change, use the verb for the change, and write in action, as one short English sentence with the people's names and never an id, what is really done. When only a part of what the action does is told, write only that part.
- actor is whoever the text says does it. When the text tells of the change but not of who did it, or leaves it open, actor is "unknown". When no person does it (fire spreads or dies down, something breaks, falls or rolls by itself, wind, a machine, an animal that has no id here), actor is "nobody". Never write someone only because an actor is needed or because they are there, whatever is said of the actor above. These two words go with pick_up, put_down, hand_over, open, close, injure (target: who is hurt), damage, destroy, repair, burn, extinguish and flood, and with no other verb.
- A thing that is gone, taken by nobody knows whom: pick_up by "unknown", to null. It is then held by no one and its place is not known. Moved by nobody knows whom to a place the text gives: put_down by "unknown", to that place.
- open and close under_way: the door has begun to move and is ajar in the first picture. When it has not moved yet, or the shot is continuous, the timing is "during".
- A thing that has left the hand and has not landed in the first picture of a shot that is not continuous, thrown, dropped or knocked away: put_down with timing "before" and to null, then put_down by "nobody", "during", to where it comes to rest. As long as it is still in the hand it is one put_down, "under_way".
- kneel: the actor goes down on one or both knees; stand ends it.
- Someone who comes in by a door they open themselves: open, then enter, by the same actor and in that order, though they are not in the scene yet when they open it. enter's to is the zone beside that door.
- A thing's place changes only by an event. When the text has a thing somewhere else than it was, write the events that bring it there, by someone who is where it is, or by "unknown" or "nobody" as said above: pick_up, put_down, or hand_over, with the timing the text gives them. Several people moving it together: one of them does it.
- put_down: to is the zone or the container the text gives. When the text does not tell where the thing ends up, to is null; never supply a place. The same when it ends up somewhere that is none of the zones.
- Fire. burning, in entry: the id of each thing (prop_id) and each part of the place (zone_id) that is on fire as the scene starts, and "place" when all of it burns; an empty list when nothing does. burn and extinguish may have a prop_id as their target too, whatever is said of them above: it is the very thing or part whose fire begins or goes out. Each burns, and goes out, by itself: write one event for each of them the text says or clearly shows, and none for what is only near it. The target of the whole place is null. condition and place_condition never tell of a fire: it is told from burning and the events, so they hold only what else there is to tell.
- Injuries. told_in, on every condition in entry, is a list of paragraph ids. For an injury or impairment (kind physical) that someone already has as the scene starts, name the paragraphs of this scene's beats that tell of it, whatever is said above of where a physical one comes from. The list is empty for every other condition, and for an injury that initial_state already has or that the beats do not tell of. An injury this scene tells happening is an injure event in its shot, and not in entry. When release is "none" and someone who is there as the scene starts has one that initial_state does not give them, it is an injure event too, "before" in the first shot; someone who only comes in later has theirs in entry, with told_in. Never write the same injury in both.
- contacts, on every shot: each bodily contact there is in the first picture, between two people or between a person and a thing or an opening: entity_id who touches, with whom or what (its id), how in two to five English words that read on into the name of the other. A thing simply held in the hand is holder, not a contact. It is so in this picture only: write it again in every shot whose first picture has it. An empty list when there is none, or when the text does not tell. That a contact is there does not mean the event that made it is told again; that such an event is over does not mean the contact is still there.
- not_staged, on every shot: a bodily action, a position or a state of a thing the text tells and that no verb and no field here can hold without changing what it means, or that the text leaves open: entity_id (or null), what in a few English words, timing as above, why: "no_field" or "unclear", and replaces: which fact the scene records for that entity after your own events this makes untrue, in one word: "place", "posture", "holder", "condition" or "presence"; null when it makes none of them untrue, as leaning, bending or a movement of the hands does not. entity_id is the thing's own id whenever it has one. A note changes nothing in the scene: when a verb or a field can hold it, write that instead. Never put it into a similar verb or a nearby place instead. Faces, looks, small gestures, speech and moods do not belong here. An empty list when nothing is left over.
- Someone who left and comes back is on their feet. When the text has them otherwise as they come back, write that event too (sit, lie, kneel).
- facing stays as it was until a turn or a reblock, also when the person walks or kneels down somewhere else. When what they now do or look at is not where they faced, write turn, with the timing it has.
- Someone who is not yet in the scene and whom entry_state shows already coming in: enter with timing "before", and to is the zone where the first picture has them. Where they go on to during the shot is a move of its own, "during".
- Never use "before" in a continuous shot: its first picture is the last moment of the shot before it. Only the scene's first shot may have it whatever its transition.
- At the scene's first shot: when initial_state.release is "none", keep entry as initial_state has it and write what is different in the first picture as "before" events. Otherwise put people, things and doors in entry as the first picture shows them; "before" is then not needed.
- When release is "none", compare each person's place in entry_state with initial_state before anything else. The scene before may have ended with someone inside while this first picture has them on the threshold: when entry_state has them on it and initial_state gives them no doorway, the first shot begins with move, timing "before", target the opening_id and to the zone of their own side. Never leave the difference out because initial_state says otherwise.
- doorway: the opening_id of the door or gate someone stands right in, on its threshold, with a place on each side of them; null for everyone else. Beside the door, in front of it, or holding it from inside is not in it: null.
- Someone in a doorway keeps the zone of the side they belong to, one of the two places that opening is between. The door is open or ajar. Stepping onto the threshold is not cross: cross is for someone who has gone through to the other side.
- To go and stand in a doorway in a later shot: move with target the opening_id and to the zone of their own side (timing "before" when entry_state already has them there). On every other move target is null. They are in it until they move, cross, exit or the door is closed.
- A step back, a flinch or a recoil on the threshold does not take them out of it. Before you write a move away from a doorway, read the next shot's entry_state: when it still has them on the threshold, write no move. The move belongs to the shot in which they go in, or, "before", to the first shot whose entry_state has them inside.
- When initial_state gives someone a doorway, or has burning, keep it in entry."""

_CACHE: dict[tuple[str, str], PromptTemplate] = {}


def staging(base: PromptTemplate) -> PromptTemplate:
    """A v4 staging template (any of its variants) with the block; ValueError for one without v4's sentence."""
    key = (base.id, base.version)
    if key not in _CACHE:
        def render() -> str:
            text = base.render()
            if text.count(NEVER_A_PLACE) != 1:
                raise ValueError(f"{base.id}: v4's sentence about the door must occur exactly once")
            return text.replace(NEVER_A_PLACE, STILL_NOT_A_ZONE) + "\n\n" + RC3_FIRST_PICTURE_TEXT

        _CACHE[key] = PromptTemplate(
            id=f"{base.id}_first", version=f"{base.version}.{VERSION}", model=base.model, _render=render,
            _hash_extra=(base.content_hash, NEVER_A_PLACE, STILL_NOT_A_ZONE, RC3_FIRST_PICTURE_TEXT))
    return _CACHE[key]


def with_fields(schema: dict[str, Any]) -> dict[str, Any]:
    """The v4 staging schema with ``doorway`` on each person, ``told_in`` on each of their conditions and ``burning`` at the start, ``timing`` and ``action`` on each event and
    ``kneel`` among its verbs, ``contacts`` and ``not_staged`` on each shot. A copy. Plain strings, no enum (Gemini's limit): code settles the values."""
    text, nullable = {"type": "string"}, {"anyOf": [{"type": "string"}, {"type": "null"}]}

    def add(node: dict[str, Any], fields: dict[str, Any]) -> None:
        node["properties"].update(copy.deepcopy(fields))
        node["required"] = [*node["required"], *fields]

    def rows(fields: dict[str, Any]) -> dict[str, Any]:
        return {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": list(fields),
                                           "properties": copy.deepcopy(fields)}}

    schema = copy.deepcopy(schema)
    scene = schema["properties"]["scene"]["properties"]
    shot = scene["shots"]["items"]
    add(scene["entry"]["properties"]["characters"]["items"], {DOORWAY: nullable})
    add(scene["entry"]["properties"]["characters"]["items"]["properties"]["conditions"]["items"], {TOLD_IN: {"type": "array", "items": text}})
    add(scene["entry"], {BURNING: {"type": "array", "items": text}})
    event = shot["properties"]["events"]["items"]
    add(event, {TIMING: text, ACTION: nullable})
    event["properties"]["verb"] = {"enum": [*event["properties"]["verb"]["enum"], KNEEL]}
    add(shot, {CONTACTS: rows({"entity_id": text, "with": text, "how": text}),
               NOT_STAGED: rows({"entity_id": nullable, "what": text, TIMING: text, "why": text, REPLACES: nullable})})
    return schema
