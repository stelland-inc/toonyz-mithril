"""RC3 staging pass (batch 3, intent rc3-shots-have-no-scene-state; spec S1).

A Mithril-owned prompt, not part of the RC3 package: one structured call per scene after
direction (03) writes the scene's geography, look, entry state and, per shot, the camera, who is in
frame and the events that change state. Code applies the events (``app/core/rc3_scene_graph.py``),
so states are computed, not written. English, because the STAGING block it feeds is English.

Pure: no I/O beyond reading the schema file next to this module.
"""

from __future__ import annotations

import copy
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from app.prompts.base import PromptTemplate
from app.prompts.rc3_performance_lexicon import NUANCES, lexicon_text
from app.prompts.story_adaptation import MODEL_NAME

SCHEMA_PATH = Path(__file__).resolve().parent / "rc3_staging.schema.json"

RC3_STAGING_TEXT = """You are the continuity supervisor of an animated episode. For ONE scene you get the approved script beats, the director's shots in order, the character, item and background sheets, the scene's source paragraphs, and the state the previous scene ended in (previous_state, or null).

Write the scene's staging as data. It is the single record of where everyone is, what they wear and hold, and which doors are open, shot by shot. Later steps draw every frame and clip from it.

1. geography: the zones the scene uses (for example the room, the corridor outside its door, the street), each with a short visual description in English, and the openings between zones (doors, windows, gates) with the two zones each connects. A character on the other side of a door is in a different zone.
2. look: time of day and light, consistent with the source.
3. entry: every character and prop of the scene when it starts: the character's name as the prompts write it in English (for example "Narin", never an id), present or not, zone, posture, facing (a character, opening or zone id, or a direction), what they hold, their outfit and visible condition. Start from previous_state for anyone who was in the previous scene. Outfits are concrete English (garments and colours), never "casual clothes". What someone wears follows the story: asleep at home means sleepwear unless the source says otherwise.
4. shots: every director shot, in the same order, with the same shot_id:
   - camera: size, angle, one move, and what it faces (toward);
   - in_frame: every character visible in the frame, including listeners and people seen from behind or in part, with screen side and depth. Keep two people's screen sides between consecutive shots unless the camera moves around them;
   - events: only what changes during this shot, using the listed verbs. Never restart an action an earlier shot finished: a door opened in one shot is already open in the next. Someone who exits or disappears is gone until an enter or appear event brings them back. Change an outfit only with change_outfit and the source paragraph id in source_refs, when the source says or clearly implies it (for example a time skip from bed to leaving for class); never show dressing that the source does not describe.

Use only the entity ids of the script and sheets, the prop ids you define in entry.props, and the zone and opening ids you define. Write no acting or emotion; another step writes the performance.

If the input has "violations", it also has "previous_reply": return the corrected staging, fixing every listed violation and keeping everything else.

Set status "review" with an issue when the shots cannot be staged consistently (for example a shot needs someone who is not in the scene)."""


def _render() -> str:
    return RC3_STAGING_TEXT


ACTIVE_RC3_STAGING_PROMPT = PromptTemplate(
    id="rc3_staging",
    version="v1",
    model=MODEL_NAME,
    _render=_render,
    _hash_extra=(RC3_STAGING_TEXT, SCHEMA_PATH.read_text(encoding="utf-8")),
)


@lru_cache(maxsize=1)
def staging_schema() -> dict[str, Any]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def staging_schema_errors(reply: Any) -> list[str]:
    """``SCHEMA:<json path>`` errors, the same shape as the package's validator."""
    return [
        "SCHEMA:" + str(e.json_path)
        for e in Draft202012Validator(staging_schema()).iter_errors(reply)
    ]


# --- Batch 4: the same pass also writes performances (intent rc3-performances-are-generic) ----

RC3_PERFORMANCE_TEXT = """PERFORMANCE
For every shot also write performances: one for every character in in_frame, listeners and witnesses included. Nobody on screen is blank.
- role: actor, speaker, listener, reactor, witness or background.
- intent: what the character wants or hides in this moment, a short English phrase grounded in the source and their relationships (for example "hide how scared she is by acting tough").
- nuance, start_nuance, end_nuance: from the nuance list. Start and end show how the expression develops inside the shot (they may be equal). A character's start_nuance follows their end_nuance in their previous shot unless something they saw changes it.
- intensity: 1 (barely) to 5 (overwhelming).
- gaze: the id of whom or what they look at, or a direction.
- reacts_to: "SHOT_ID#N" for the N-th event (0-based) of that shot when the performance reacts to it, else null.
Give every event a salience: low, mid or high. A high-salience event (someone vanishes, gets hurt, a confession, a threat, a shocking line) needs a reaction from every present character in the same zone, in that shot or the next; if the next shot would not show them, put them in frame.
Pick the nuance that matches the character's actual intention: a smile is not happiness when they hide something (smile.masking), and laughter at someone's fall can be laugh.sinister rather than laugh.genuine. Different characters react differently to the same event, according to their personality, relationship and what they know.
Nuances: """ + ", ".join(NUANCES)


def _render_performance() -> str:
    return RC3_STAGING_TEXT + "\n\n" + RC3_PERFORMANCE_TEXT


ACTIVE_RC3_STAGING_PERFORMANCE_PROMPT = PromptTemplate(
    id="rc3_staging_performance",
    version="v1",
    model=MODEL_NAME,
    _render=_render_performance,
    _hash_extra=(
        RC3_STAGING_TEXT,
        RC3_PERFORMANCE_TEXT,
        SCHEMA_PATH.read_text(encoding="utf-8"),
        lexicon_text(),
    ),
)

_ROLES = ["actor", "speaker", "listener", "reactor", "witness", "background"]


@lru_cache(maxsize=1)
def performance_schema() -> dict[str, Any]:
    """The staging schema plus event salience and per-shot performances."""
    schema = copy.deepcopy(staging_schema())
    shot = schema["properties"]["scene"]["properties"]["shots"]["items"]
    event = shot["properties"]["events"]["items"]
    event["properties"]["salience"] = {"enum": ["low", "mid", "high"]}
    event["required"] = [*event["required"], "salience"]
    nuance = {"enum": list(NUANCES)}
    shot["properties"]["performances"] = {
        "type": "array",
        "items": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "entity_id", "role", "intent", "nuance", "start_nuance", "end_nuance",
                "intensity", "gaze", "reacts_to",
            ],
            "properties": {
                "entity_id": {"type": "string"},
                "role": {"enum": _ROLES},
                "intent": {"type": "string"},
                "nuance": nuance,
                "start_nuance": nuance,
                "end_nuance": nuance,
                "intensity": {"type": "integer", "minimum": 1, "maximum": 5},
                "gaze": {"type": "string"},
                "reacts_to": {"anyOf": [{"type": "string"}, {"type": "null"}]},
            },
        },
    }
    shot["required"] = [*shot["required"], "performances"]
    return schema


def performance_schema_errors(reply: Any) -> list[str]:
    return [
        "SCHEMA:" + str(e.json_path)
        for e in Draft202012Validator(performance_schema()).iter_errors(reply)
    ]


# --- Batch 5: the same pass also writes each shot's transition (intent rc3-cuts-have-no-transition-kind)

TRANSITION_KINDS = (
    "continuous", "match_on_action", "cut_in", "cut_out", "shot_reverse_shot", "insert",
    "reaction", "establishing", "time_skip", "scene_change", "dream_exit",
)

RC3_TRANSITIONS_TEXT = """TRANSITIONS
For every shot also write transition_in: how it follows the shot before it (for a scene's first shot, how the scene opens), with a short reason.
- continuous: the same camera setup and the action simply goes on (the door keeps opening). Only when nothing is cut.
- match_on_action: a new angle at the same instant of the same action.
- cut_in / cut_out: tighter or wider on the same subject.
- shot_reverse_shot: across a conversation, keeping each person's screen side.
- insert: a detail (a hand, a shoe in a door gap).
- reaction: a witness's reaction to what just happened.
- establishing: a new place, or re-orienting in it.
- time_skip: time passes in the same place (for example from bed to dressed for class).
- scene_change: a new scene. dream_exit: waking from or leaving a dream.
An outfit change needs a time_skip or scene_change into its shot; never show dressing that the source does not describe."""


def _render_transitions() -> str:
    return RC3_STAGING_TEXT + "\n\n" + RC3_TRANSITIONS_TEXT


def _render_performance_transitions() -> str:
    return RC3_STAGING_TEXT + "\n\n" + RC3_PERFORMANCE_TEXT + "\n\n" + RC3_TRANSITIONS_TEXT


ACTIVE_RC3_STAGING_TRANSITIONS_PROMPT = PromptTemplate(
    id="rc3_staging_transitions",
    version="v1",
    model=MODEL_NAME,
    _render=_render_transitions,
    _hash_extra=(RC3_STAGING_TEXT, RC3_TRANSITIONS_TEXT, SCHEMA_PATH.read_text(encoding="utf-8")),
)
ACTIVE_RC3_STAGING_PERFORMANCE_TRANSITIONS_PROMPT = PromptTemplate(
    id="rc3_staging_performance_transitions",
    version="v1",
    model=MODEL_NAME,
    _render=_render_performance_transitions,
    _hash_extra=(
        RC3_STAGING_TEXT,
        RC3_PERFORMANCE_TEXT,
        RC3_TRANSITIONS_TEXT,
        SCHEMA_PATH.read_text(encoding="utf-8"),
        lexicon_text(),
    ),
)


def _with_transitions(schema: dict[str, Any], extra_kinds: tuple[str, ...] = ()) -> dict[str, Any]:
    schema = copy.deepcopy(schema)
    shot = schema["properties"]["scene"]["properties"]["shots"]["items"]
    shot["properties"]["transition_in"] = {
        "type": "object",
        "additionalProperties": False,
        "required": ["kind", "reason"],
        "properties": {"kind": {"enum": [*TRANSITION_KINDS, *extra_kinds]}, "reason": {"type": "string"}},
    }
    shot["required"] = [*shot["required"], "transition_in"]
    return schema


# --- Audio V2: the same pass also writes how each speaker says the line (intent rc3-lines-are-voiced-with-one-word)

PACES = ("slow", "normal", "fast")
LOUDNESS = ("whisper", "soft", "normal", "loud", "shout")

RC3_VOICE_TEXT = """VOICE
For the performance of a character who speaks a line in the shot, also write line; for everyone else line is null.
- addressee: the id of whom they speak to, "self" when thinking aloud, or "all".
- conceal: the nuance they feel but hide (from the nuance list), or null. Use it when the shown nuance masks another, for example smile.masking over fear.dread, or anger.cold over cry.suppressed.
- pace: slow, normal or fast. loudness: whisper, soft, normal, loud or shout. Ground both in the source and the situation: someone hiding whispers, someone calling across a hall is loud, someone stalling for time is slow.
A speaker's start_nuance and end_nuance are also how the line is said: start_nuance is how it begins, end_nuance how it ends."""


def _render_performance_voice() -> str:
    return RC3_STAGING_TEXT + "\n\n" + RC3_PERFORMANCE_TEXT + "\n\n" + RC3_VOICE_TEXT


def _render_performance_transitions_voice() -> str:
    return (
        RC3_STAGING_TEXT + "\n\n" + RC3_PERFORMANCE_TEXT + "\n\n" + RC3_TRANSITIONS_TEXT + "\n\n" + RC3_VOICE_TEXT
    )


ACTIVE_RC3_STAGING_PERFORMANCE_VOICE_PROMPT = PromptTemplate(
    id="rc3_staging_performance_voice",
    version="v1",
    model=MODEL_NAME,
    _render=_render_performance_voice,
    _hash_extra=(
        RC3_STAGING_TEXT,
        RC3_PERFORMANCE_TEXT,
        RC3_VOICE_TEXT,
        SCHEMA_PATH.read_text(encoding="utf-8"),
        lexicon_text(),
    ),
)
ACTIVE_RC3_STAGING_PERFORMANCE_TRANSITIONS_VOICE_PROMPT = PromptTemplate(
    id="rc3_staging_performance_transitions_voice",
    version="v1",
    model=MODEL_NAME,
    _render=_render_performance_transitions_voice,
    _hash_extra=(
        RC3_STAGING_TEXT,
        RC3_PERFORMANCE_TEXT,
        RC3_TRANSITIONS_TEXT,
        RC3_VOICE_TEXT,
        SCHEMA_PATH.read_text(encoding="utf-8"),
        lexicon_text(),
    ),
)


def _with_voice(schema: dict[str, Any]) -> dict[str, Any]:
    """Each performance also carries ``line``: how a speaker says it, or null."""
    schema = copy.deepcopy(schema)
    shot = schema["properties"]["scene"]["properties"]["shots"]["items"]
    item = shot["properties"]["performances"]["items"]
    item["properties"]["line"] = {
        "anyOf": [
            {"type": "null"},
            {
                "type": "object",
                "additionalProperties": False,
                "required": ["addressee", "conceal", "pace", "loudness"],
                "properties": {
                    "addressee": {"type": "string"},
                    "conceal": {"anyOf": [{"enum": list(NUANCES)}, {"type": "null"}]},
                    "pace": {"enum": list(PACES)},
                    "loudness": {"enum": list(LOUDNESS)},
                },
            },
        ]
    }
    item["required"] = [*item["required"], "line"]
    return schema


# --- W3: the same pass also records changes that outlast the scene (intent rc3-lasting-facts-cannot-change-or-end)

RC3_WORLD_TEXT = """WORLD STATE
Some changes outlast the scene. Record them as events only when the source says or clearly implies them, with the source paragraph id in source_refs and the specifics in detail (otherwise detail is null):
- injure: give detail when the source says how (for example "left eye burned").
- heal: a character's injury or illness ends (target: the character).
- change_hair: a character's hair changes for good (actor: the character; detail: the new hair).
- damage, destroy, repair: an object (target: its prop id) or the place (target: a zone id, or null for the whole place) is damaged, destroyed or repaired. A destroyed object is gone.
- burn, extinguish, flood: the place catches fire, its fire goes out (it stays burned), or it floods (target: a zone id, or null for the whole place). The actor is whoever causes it, else any character present.
entry.place_condition: the place's visible condition when the scene starts (for example "burned: charred trunks, ash on the ground"), or "" when it looks as it normally does.
The input may have world_state: what earlier episodes established and is still true, for this scene's characters, place and objects. Start from it: a blind character stays blind, a destroyed object does not come back, a burned place stays burned, unless this scene's source says otherwise."""

_WORLD_BASES = (
    ACTIVE_RC3_STAGING_PROMPT,
    ACTIVE_RC3_STAGING_PERFORMANCE_PROMPT,
    ACTIVE_RC3_STAGING_TRANSITIONS_PROMPT,
    ACTIVE_RC3_STAGING_PERFORMANCE_TRANSITIONS_PROMPT,
    ACTIVE_RC3_STAGING_PERFORMANCE_VOICE_PROMPT,
    ACTIVE_RC3_STAGING_PERFORMANCE_TRANSITIONS_VOICE_PROMPT,
)


def _world_variant(base: PromptTemplate) -> PromptTemplate:
    """``base`` with the WORLD STATE block appended: one registered template per base, so the
    lockfile records each prompt that can be sent."""

    def render() -> str:
        return base.render() + "\n\n" + RC3_WORLD_TEXT

    return PromptTemplate(
        id=f"{base.id}_world",
        version="v1",
        model=MODEL_NAME,
        _render=render,
        _hash_extra=(base.content_hash, RC3_WORLD_TEXT),
    )


WORLD_STAGING_PROMPTS = {base.id: _world_variant(base) for base in _WORLD_BASES}


def _with_ability_verbs(schema: dict[str, Any]) -> dict[str, Any]:
    """W7: ``use_ability``, ``lose_ability`` and ``gain_ability`` among the event verbs."""
    from app.core.rc3_scene_graph import ABILITY_VERBS

    schema = copy.deepcopy(schema)
    event = schema["properties"]["scene"]["properties"]["shots"]["items"]["properties"]["events"]["items"]
    event["properties"]["verb"] = {"enum": [*event["properties"]["verb"]["enum"], *ABILITY_VERBS]}
    return schema


def _with_identity_verbs(schema: dict[str, Any]) -> dict[str, Any]:
    """W8: ``switch_identity`` and ``transform`` among the event verbs."""
    from app.core.rc3_scene_graph import IDENTITY_VERBS

    schema = copy.deepcopy(schema)
    event = schema["properties"]["scene"]["properties"]["shots"]["items"]["properties"]["events"]["items"]
    event["properties"]["verb"] = {"enum": [*event["properties"]["verb"]["enum"], *IDENTITY_VERBS]}
    return schema


def _with_world(schema: dict[str, Any]) -> dict[str, Any]:
    """The world verbs, an event ``detail`` and ``entry.place_condition``."""
    from app.core.rc3_scene_graph import WORLD_VERBS

    schema = copy.deepcopy(schema)
    scene = schema["properties"]["scene"]["properties"]
    event = scene["shots"]["items"]["properties"]["events"]["items"]
    event["properties"]["verb"] = {"enum": [*event["properties"]["verb"]["enum"], *WORLD_VERBS]}
    event["properties"]["detail"] = {"anyOf": [{"type": "string"}, {"type": "null"}]}
    event["required"] = [*event["required"], "detail"]
    entry = scene["entry"]
    entry["properties"]["place_condition"] = {"type": "string"}
    entry["required"] = [*entry["required"], "place_condition"]
    return schema


# --- W5: an expression may change more than once inside a shot (intent rc3-continuity-is-checked-only-at-the-edges)

RC3_EXPRESSION_TEXT = """EXPRESSION PATH
When a character's expression changes more than once inside the shot (for example neutral, then surprised as the other speaks, then afraid), also write nuance_path for their performance: two or three steps in order, each with a nuance from the list, at (0 is the shot's start, 1 its end) and cue (what causes the change, or ""). The first step is start_nuance at 0 and the last is end_nuance. When the expression changes at most once, nuance_path is []."""


def _expression_variant(base: PromptTemplate) -> PromptTemplate:
    """``base`` with the EXPRESSION PATH block appended (performance templates only)."""

    def render_expression() -> str:
        return base.render() + "\n\n" + RC3_EXPRESSION_TEXT

    return PromptTemplate(
        id=f"{base.id}_expression",
        version="v1",
        model=MODEL_NAME,
        _render=render_expression,
        _hash_extra=(base.content_hash, RC3_EXPRESSION_TEXT),
    )


_EXPRESSION_BASES = (
    ACTIVE_RC3_STAGING_PERFORMANCE_PROMPT,
    ACTIVE_RC3_STAGING_PERFORMANCE_TRANSITIONS_PROMPT,
    ACTIVE_RC3_STAGING_PERFORMANCE_VOICE_PROMPT,
    ACTIVE_RC3_STAGING_PERFORMANCE_TRANSITIONS_VOICE_PROMPT,
)
EXPRESSION_STAGING_PROMPTS = {
    base.id: _expression_variant(base)
    for base in (*_EXPRESSION_BASES, *(WORLD_STAGING_PROMPTS[b.id] for b in _EXPRESSION_BASES))
}


def _with_expression(schema: dict[str, Any]) -> dict[str, Any]:
    """Each performance also carries ``nuance_path``: up to three timed steps, or [].

    A step's ``nuance`` is a plain string and ``at`` has no bounds. With the lexicon enum and
    0..1 bounds here, the full-gate staging schema (with the V2 line fields) was refused by Gemini
    as "too many states for serving" on every scene (QA Q1, 2026-11-14). The prompt still asks for
    a nuance from the list; ``rc3_performance_lexicon.known_path`` and ``check_performance``
    enforce it in code.
    """
    schema = copy.deepcopy(schema)
    shot = schema["properties"]["scene"]["properties"]["shots"]["items"]
    item = shot["properties"]["performances"]["items"]
    item["properties"]["nuance_path"] = {
        "type": "array",
        "maxItems": 3,
        "items": {
            "type": "object",
            "additionalProperties": False,
            "required": ["nuance", "at", "cue"],
            "properties": {
                "nuance": {"type": "string"},
                "at": {"type": "number"},
                "cue": {"type": "string"},
            },
        },
    }
    item["required"] = [*item["required"], "nuance_path"]
    return schema


# --- RC4 D6: spatially constrained staging (intent rc3-scenes-have-no-physical-world, design §6.5)

INTERACTION_KINDS = ("sitting_on", "lying_on", "leaning_on", "holding_hands", "hugging", "talking_to", "talking_on",
                     "using", "blocked_by")

RC3_CONSTRAINED_TEXT = """SPACE AND CONTINUITY
The input has room_context (the room this scene happens in, from the series' Background Bible) and initial_state (where everyone and everything is when this scene starts) instead of previous_state.
- When room_context.zones lists zones, use only those zone ids: in entry, move, cross and reblock. For a place the source names that is not a zone, use the nearest zone. When it lists no zones, name zones as usual.
- A zone marked "boundary": true in room_context.zones represents a spatial boundary or transition between the room interior and an adjacent outside area. Treat it as a spatial constraint, not as an additional physical object. Preserve which side of the boundary each character occupies. Do not infer additional walls, doors, or architectural elements unless explicitly defined in the Background Bible (room_context).
- room_context.essential_objects are in the room. Do not move or remove them without an event.
- Start entry from initial_state and keep it, unless something in this scene changes it.
- Keep every id initial_state and room_context use: the same prop_id for a held or placed object, the same opening_id for a door, the same entity_id. Never give an object a new id in this scene; if it is now in a bag or a pocket, keep its id and say so in its condition.
- Change a position only with an event: move (to a zone); exit, enter or cross (cross goes through an opening: target is the opening id, to is the zone on the other side; open a closed door first); sit, stand, lie.
- At a cut you may reposition characters for the story or the camera with reblock: characters lists who goes where (entity_id, zone, posture, facing) and reason is one of cut_new_setup, time_passes, story_beat, owner_instruction. Never reblock someone into another room.
- Keep what characters hold, how they sit or stand, and what they are doing with someone or something (entry interaction: with, and kind one of sitting_on, lying_on, leaning_on, holding_hands, hugging, talking_to, talking_on, using, blocked_by), unless an event changes it.
- When initial_state.release is "positions", time has passed: place characters anywhere sensible in this room; they keep what they hold. When it is "all", start from the source alone.
- For every event that is not a reblock, characters and reason are null. interaction is null when a character is doing nothing with anyone or anything."""


def _constrained_variant(base: PromptTemplate) -> PromptTemplate:
    """``base`` with the SPACE AND CONTINUITY block appended (RC4 D6)."""

    def render_constrained() -> str:
        return base.render() + "\n\n" + RC3_CONSTRAINED_TEXT

    return PromptTemplate(
        id=f"{base.id}_constrained",
        version="v3",  # v2 (E1d): keep the ids of initial_state and room_context; v3: boundary zones (owner semantics)
        model=MODEL_NAME,
        _render=render_constrained,
        _hash_extra=(base.content_hash, RC3_CONSTRAINED_TEXT),
    )


_STAGING_BASES = (
    ACTIVE_RC3_STAGING_PROMPT,
    ACTIVE_RC3_STAGING_PERFORMANCE_PROMPT,
    ACTIVE_RC3_STAGING_TRANSITIONS_PROMPT,
    ACTIVE_RC3_STAGING_PERFORMANCE_TRANSITIONS_PROMPT,
    ACTIVE_RC3_STAGING_PERFORMANCE_VOICE_PROMPT,
    ACTIVE_RC3_STAGING_PERFORMANCE_TRANSITIONS_VOICE_PROMPT,
)
CONSTRAINED_STAGING_PROMPTS = {
    base.id: _constrained_variant(base)
    for base in (*_STAGING_BASES, *WORLD_STAGING_PROMPTS.values(), *EXPRESSION_STAGING_PROMPTS.values())
}


def _with_constrained(schema: dict[str, Any]) -> dict[str, Any]:
    """The ``cross`` and ``reblock`` verbs, a reblock's ``characters`` and ``reason``, and ``entry.characters[].
    interaction``. Plain strings, not enums: an enum-heavy staging schema was refused by Gemini as "too many
    states for serving" (see ``_with_expression``); ``rc3_scene_graph`` checks the values in code."""
    from app.core.rc3_scene_graph import CONSTRAINED_VERBS

    nullable = {"anyOf": [{"type": "string"}, {"type": "null"}]}
    schema = copy.deepcopy(schema)
    scene = schema["properties"]["scene"]["properties"]
    event = scene["shots"]["items"]["properties"]["events"]["items"]
    event["properties"]["verb"] = {"enum": [*event["properties"]["verb"]["enum"], *CONSTRAINED_VERBS]}
    event["properties"]["characters"] = {"anyOf": [{"type": "null"}, {
        "type": "array",
        "items": {"type": "object", "additionalProperties": False, "required": ["entity_id", "zone", "posture", "facing"],
                  "properties": {"entity_id": {"type": "string"}, "zone": dict(nullable), "posture": dict(nullable),
                                 "facing": dict(nullable)}},
    }]}
    event["properties"]["reason"] = dict(nullable)
    event["required"] = [*event["required"], "characters", "reason"]
    character = scene["entry"]["properties"]["characters"]["items"]
    character["properties"]["interaction"] = {"anyOf": [{"type": "null"}, {
        "type": "object", "additionalProperties": False, "required": ["with", "kind"],
        "properties": {"with": {"type": "string"}, "kind": {"type": "string"}},
    }]}
    character["required"] = [*character["required"], "interaction"]
    return schema


# --- SA-P3: constrained staging v4 (state architecture; design §6.5.3 and §6.5.4, AM-3) ---------------------------
# Opt-in only (``staging_bundle(..., constrained_v4=True)``): the direction job keeps v3 until SA-P4 stamps graphs and
# reads them with the v2 engine. The v4 vocabulary below is plain strings in the schema (Gemini's enum limit) except
# the verbs; the engine checks the values, and a test keeps these constants equal to the engine's.
V4_VERBS = ("block", "unblock", "set_condition")
V4_POSTURES = ("standing", "sitting", "lying", "kneeling", "fallen")
V4_MOVEMENTS = ("stationary", "walking", "running")
V4_CARRY = ("hand", "worn", "pocket")
V4_CONDITION_KINDS = ("temporary", "physical", "permanent")
V4_UNTIL = ("action", "time_skip")
V4_DOOR_POSITIONS = ("open", "ajar", "closed")
V4_REBLOCK_REASONS = ("cut_new_setup", "story_beat", "time_passes")  # owner_instruction is the engine's own (SA-D8 R5)
V4_SOURCED_VERBS = ("enter", "exit", "appear", "disappear", "cross", "pick_up", "put_down", "hand_over", "open",
                    "close", "block", "unblock")
V4_INTERACTION_KINDS = (*INTERACTION_KINDS, "blocking")

# F17: the v4 variant replaces base rule 1 (its geography example names a corridor) instead of contradicting it.
RC3_RULE1_GEOGRAPHY = (
    "1. geography: the zones the scene uses (for example the room, the corridor outside its door, the street), each "
    "with a short visual description in English, and the openings between zones (doors, windows, gates) with the two "
    "zones each connects. A character on the other side of a door is in a different zone."
)
RC3_RULE1_GEOGRAPHY_V4 = (
    "1. geography: the zones the scene uses, each with a short visual description in English, and the openings between "
    "them (doors, windows, gates) with the two places each connects. When room_context lists zones, use exactly its "
    "zones and its openings (room_context.openings); for an adjacent space you use (room_context.adjacent), give its "
    "label as the description and nothing more. A character on the other side of the room's door is in that adjacent "
    "space, never in one of the room's zones. When room_context lists no zones, name zones and openings as the source "
    "implies."
)

RC3_CONSTRAINED_TEXT_V4 = f"""SPACE AND CONTINUITY
The input has room_context (the room this scene happens in, from the series' Background Bible) and initial_state (where everyone and everything is when this scene starts) instead of previous_state.
- When room_context.zones lists zones, use only those zone ids, or a space id from room_context.adjacent: in entry, move, cross and reblock. For a place the source names that is not a zone, use the nearest zone. When it lists no zones, name zones as usual.
- A zone marked "boundary": true in room_context.zones represents a spatial boundary or transition between the room interior and an adjacent outside area. Treat it as a spatial constraint, not as an additional physical object. Preserve which side of the boundary each character occupies. Do not infer additional walls, doors, or architectural elements unless explicitly defined in the Background Bible (room_context).
- A character in a boundary zone is inside the room, by its door. The door itself (room_context.openings: opening_id, and the two places it is between) is the boundary, never a place to stand. Just beyond it is the adjacent space (room_context.adjacent: space_id and label). A character outside is in that space, never in the boundary zone. Describe nothing there beyond what the source says.
- room_context.essential_objects are in the room. Do not move or remove them without an event.
- Start entry from initial_state and keep it, unless something in this scene changes it.
- initial_state gives each object it lists its description: copy it into entry exactly. Never re-describe an object initial_state gives.
- Keep every id initial_state and room_context use: the same prop_id for a held or placed object, the same opening_id for a door, the same entity_id. Never give an object a new id in this scene.
- Change a position only with an event: move (to a zone in the same space); exit, enter or cross. cross goes through an opening: target is the opening id, to is the place on the other side (a zone, or an adjacent space id); the door must be open, so open it first. sit, stand, lie.
- Doors are {", ".join(V4_DOOR_POSITIONS[:-1])} or {V4_DOOR_POSITIONS[-1]}. open and close take to: the position they leave the door in (close with to "ajar" leaves it ajar). A foot or hand holding a door is block (actor by the door, target: the opening id; the door must not be closed): the door is held ajar and nobody moves. unblock ends it. Nobody passes a door that is not open.
- A door stopped by a foot or hand is never closed first. When the source says someone shuts, or tries to shut, a door and a foot or hand stops it (even when it first says the door was shut and then corrects itself), stage it in this order: close with to "ajar", then block by the one holding it. When they let go and the door shuts: unblock, then close with to "closed" (by whoever the source says shuts it). Never stage close with to "closed" before the block, and never block a closed door.
  For example: shot 1: close (actor: the one inside, target: the door's opening id, to: "ajar"), then block (actor: the one in the adjacent space, target: the same opening id). Shot 2: unblock (the same actor), then close (actor: whoever the source says shuts the door, often the one inside; to: "closed"), then exit (the one outside, if the source has them leave).
- posture is {", ".join(V4_POSTURES[:-1])} or {V4_POSTURES[-1]}. Walking or running is movement ({", ".join(V4_MOVEMENTS[:-1])} or {V4_MOVEMENTS[-1]}), not posture: set it in entry or a reblock; it lasts only within its shot.
- A prop is in a zone, or held (holder, and carry: hand; worn, for a bag or glasses on the body; pocket, out of sight), or inside another prop (contained_in), never two of these. pick_up takes carry; pick_up of a prop the actor already carries, with a new carry, changes how it is carried. put_down with to a container prop puts it inside; pick_up of a contained prop takes it out, when the container is carried by the actor or in the actor's zone.
- When the source has someone take, use or hand over an object they cannot reach, stage a move to it first, then the action. Never leave the action out.
- A character's visible conditions are typed parts in entry conditions: text, kind and until. kind is temporary (drowsy, out of breath; until is {V4_UNTIL[0]} or {V4_UNTIL[1]}), physical (an injury or impairment from an injure event, the character sheets or world_state) or permanent (only from the character sheets or world_state). Never put an emotion in conditions: emotion belongs to the performance. Leave condition empty. Change a temporary condition only with set_condition (actor; conditions: text and until; source_refs); it never sets a physical or permanent one.
- At a cut you may reposition characters for the story or the camera with reblock, first in its shot and never in a continuous shot: characters lists who goes where (entity_id, zone, posture, facing, movement) and reason is one of cut_new_setup (facing only, and the camera setup must change), story_beat (source_refs: paragraph ids of this scene's beats) or time_passes (only at a time skip, or at a scene start whose initial_state.release is not "none"). A reblock never moves anyone to another room or to the other side of a door, and never changes what anyone holds, wears or carries, a condition or a door.
- Every {", ".join(V4_SOURCED_VERBS[:-1])} and {V4_SOURCED_VERBS[-1]} needs source_refs: paragraph ids of this scene's beats that tell it.
- Keep what characters hold, how they sit or stand, and what they are doing with someone or something (entry interaction: with, and kind one of {", ".join(V4_INTERACTION_KINDS)}), unless an event changes it.
- When initial_state.release is "positions", time has passed: place characters anywhere sensible in this room; they keep what they hold. When it is "all", start from the source alone.
- An event leaves null what it does not use: characters and reason (reblock only), carry (pick_up only), conditions (set_condition only). interaction is null when a character is doing nothing with anyone or anything.
- When the input has violations (a repair), change only what they name. Copy every description, name and other text from previous_reply exactly, unless a violation is about it."""


def _constrained_variant_v4(base: PromptTemplate) -> PromptTemplate:
    """``base`` with rule 1's geography sentence replaced (it must occur exactly once) and the v4 SPACE AND CONTINUITY
    block appended. The base template is not changed."""

    def render_constrained_v4() -> str:
        text = base.render()
        if text.count(RC3_RULE1_GEOGRAPHY) != 1:
            raise ValueError(f"{base.id}: rule 1's geography sentence must occur exactly once")
        return text.replace(RC3_RULE1_GEOGRAPHY, RC3_RULE1_GEOGRAPHY_V4) + "\n\n" + RC3_CONSTRAINED_TEXT_V4

    return PromptTemplate(
        id=f"{base.id}_constrained_v4",
        # v4.1: E1d run 3 follow-up (owner O-1), the stopped-close door rule. v4.2 (owner decisions U2-D7, U2-O1 C,
        # F1-D1, F2-D1, V42-D1, 2026-11-18): descriptions copied from initial_state, a repair keeps every text, the
        # door example names the closer, and an out-of-reach object is moved to before it is used.
        version="v4.2",
        model=MODEL_NAME,
        _render=render_constrained_v4,
        _hash_extra=(base.content_hash, RC3_RULE1_GEOGRAPHY, RC3_RULE1_GEOGRAPHY_V4, RC3_CONSTRAINED_TEXT_V4),
    )


CONSTRAINED_V4_STAGING_PROMPTS = {
    base.id: _constrained_variant_v4(base)
    for base in (*_STAGING_BASES, *WORLD_STAGING_PROMPTS.values(), *EXPRESSION_STAGING_PROMPTS.values())
}


def _with_constrained_v4(schema: dict[str, Any]) -> dict[str, Any]:
    """v3's additions (``_with_constrained``), then the v4 fields (spec §3.4): the ``block``, ``unblock`` and
    ``set_condition`` verbs; an event's ``carry`` and ``conditions``; a reblock's ``movement``; an entry character's
    ``movement`` and typed ``conditions``; a prop's ``carry`` and ``contained_in``; an opening's ``blocked_by``. Plain
    strings, as in v3; the engine (``rc3_state_v2``) checks the values."""
    nullable = {"anyOf": [{"type": "string"}, {"type": "null"}]}
    schema = _with_constrained(schema)
    scene = schema["properties"]["scene"]["properties"]
    event = scene["shots"]["items"]["properties"]["events"]["items"]
    event["properties"]["verb"] = {"enum": [*event["properties"]["verb"]["enum"], *V4_VERBS]}
    event["properties"]["carry"] = dict(nullable)
    event["properties"]["conditions"] = {"anyOf": [{"type": "null"}, {
        "type": "array",
        "items": {"type": "object", "additionalProperties": False, "required": ["text", "until"],
                  "properties": {"text": {"type": "string"}, "until": dict(nullable)}},
    }]}
    event["required"] = [*event["required"], "carry", "conditions"]
    mover = event["properties"]["characters"]["anyOf"][1]["items"]
    mover["properties"]["movement"] = dict(nullable)
    mover["required"] = [*mover["required"], "movement"]
    entry = scene["entry"]["properties"]
    character = entry["characters"]["items"]
    character["properties"]["movement"] = dict(nullable)
    character["properties"]["conditions"] = {
        "type": "array",
        "items": {"type": "object", "additionalProperties": False, "required": ["text", "kind", "until"],
                  "properties": {"text": {"type": "string"}, "kind": {"type": "string"}, "until": dict(nullable)}},
    }
    character["required"] = [*character["required"], "movement", "conditions"]
    prop = entry["props"]["items"]
    prop["properties"]["carry"] = dict(nullable)
    prop["properties"]["contained_in"] = dict(nullable)
    prop["required"] = [*prop["required"], "carry", "contained_in"]
    opening = entry["openings"]["items"]
    opening["properties"]["blocked_by"] = dict(nullable)
    opening["required"] = [*opening["required"], "blocked_by"]
    return schema


# --- SC-2 / E-01 (owner decision E12, 2026-12-03; ported from 3153c3bf): bodies in a room -------------------------------
# ``rc3_blocking_prompt_enabled``, off everywhere. Rules only, with the reply fields v4 already has: no schema change, so
# no schema the provider could refuse as too large (see ``_with_expression``). Each rule answers a finding of
# ``app/core/rc3_blocking.py`` (ACTOR_STAGING_BLOCKING_AUDIT.md). The text is 3153c3bf's, except two lines (SC-2b,
# v4.2-b2, docs/audit/sc2b-2026-12-03): "In the frame" and "Faces", so faces_seen is the faces a shot must show, never
# the list of who is in it (paid check P1 on QA-S1: the b1 lines trimmed in_frame to faces_seen and lost witnesses).
# The Faces line names reacts_to, as b1 did (coordinator decision on SC2B-D1).
RC3_BLOCKING_TEXT = """BLOCKING
Stage every character as a body that is somewhere, faces somewhere and can be seen or not.
- Place and facing: every present character has a zone and a facing. Give facing as an id (a character, an opening, a zone or an object of room_context) whenever one fits. When a body turns to someone or something else, write turn, or the new facing in a reblock at the cut: facing is drawn, so it must not be left pointing away from the person they look at.
- Walking: nobody walks while sitting or lying. Write stand, then move. When someone sits or lies down, target is what they sit or lie on.
- Coming in: someone who is not yet in the scene comes in with enter, and to is the zone just inside the opening they come through, or the adjacent space when they only come up to it from outside. Someone already in the adjacent space comes in with cross, never with enter. Where they walk on to is a move of its own.
- Leaving: they first move to the zone of the opening, then exit.
- The opening they come or go through is open. When it is not, write open first, and cite the paragraph that tells the entrance or the exit.
- Touching: hug, push and hand_over need both people in the same zone, or on the two sides of one open opening. Write the move that brings them together first.
- In the frame: everyone present whom the camera can see, also from behind, at the side or in part, and whoever arrives in this shot; nobody behind a closed door. The character the camera faces (toward) is always in in_frame.
- Sides: the first shot that shows two people together decides who is on the left and who is on the right. Keep it for the whole scene, also after shots of one of them, and keep a person alone in the frame on their own side or in the center. Sides change only when one of them walks past the other, when the camera moves around them (track or pan), or in a shot that shows the whole place again.
- Faces: faces_seen names the faces this shot must show; it is not the list of who is in the shot. Each of those characters who is in the scene is in in_frame with their face visible, so never put one of them in the foreground facing what the camera faces (that is a back view). Everyone else present who acts in the shot or witnesses its high-salience event stays in in_frame with a performance, seen from behind, at the side or in part; never take someone out of in_frame or performances to meet faces_seen. A reaction (reacts_to) to a high-salience event is written in that event's shot; when the face cannot be seen there, the next shot also shows that face. Never leave a reaction out because it cannot be seen.
- Witnesses: a high-salience event is seen by everyone in the same room, not only in the same zone.
- continuous: size, angle and toward stay as they were, and nobody changes side without moving.
- Keep initial_state. For someone neither it nor the source places, use the nearest zone. Never invent a distance, a piece of furniture or a way out. When the shots cannot be staged this way, set status "review" with an issue.
- When the input has violations (a repair), none of these rules asks for a change the violations do not name."""


def _blocking_variant(base: PromptTemplate) -> PromptTemplate:
    """A v4 constrained template with the BLOCKING rules appended. The v4 template is not changed."""

    def render_blocking() -> str:
        return base.render() + "\n\n" + RC3_BLOCKING_TEXT

    return PromptTemplate(
        id=f"{base.id}_blocking",
        # The base's version and the rules' own (review SC2-R-L4): a call record names its arm without the template id.
        # b2 (SC-2b): the In the frame and Faces lines of v4.2-b1 replaced.
        version=f"{base.version}-b2",
        model=MODEL_NAME,
        _render=render_blocking,
        _hash_extra=(base.content_hash, RC3_BLOCKING_TEXT),
    )


BLOCKING_STAGING_PROMPTS = {base.id: _blocking_variant(base) for base in CONSTRAINED_V4_STAGING_PROMPTS.values()}


def staging_bundle(
    performance: bool,
    transitions: bool,
    voice: bool = False,
    world: bool = False,
    expression: bool = False,
    dream_enter: bool = False,
    abilities: bool = False,
    identities: bool = False,
    constrained: bool = False,
    constrained_v4: bool = False,
    blocking: bool = False,
) -> tuple[PromptTemplate, dict[str, Any], Any]:
    """``(template, schema, validator)`` for the staging call with the batch gates that are on.

    ``voice`` (audio V2) only applies with ``performance``: the line fields live on performances.
    ``world`` (W3) adds the WORLD STATE block and its schema to whichever template is chosen.
    ``expression`` (W5) adds the EXPRESSION PATH block and ``nuance_path``, with ``performance`` only.
    ``dream_enter`` (W6) offers that transition kind, the pair of ``dream_exit``, with ``transitions``.
    ``abilities`` (W7) offers the ability verbs, with ``world`` (they name the ability in ``detail``);
    the payload's ``abilities`` says how to use them.
    ``constrained_v4`` (SA-P3, opt-in only) gives the v4 constrained template and schema instead of v3's; its payload
    comes from ``rc3_state_v2.constrained_for_v4``. Nothing in the direction job asks for it before SA-P4.
    ``blocking`` (SC-2, E12) adds the BLOCKING rules, with ``constrained_v4`` only; the schema is v4's, unchanged.
    """
    base = performance_schema() if performance else staging_schema()
    schema = _with_transitions(base, ("dream_enter",) if dream_enter else ()) if transitions else base
    voice = voice and performance
    if voice:
        schema = _with_voice(schema)
    if voice and transitions:
        template = ACTIVE_RC3_STAGING_PERFORMANCE_TRANSITIONS_VOICE_PROMPT
    elif voice:
        template = ACTIVE_RC3_STAGING_PERFORMANCE_VOICE_PROMPT
    elif performance and transitions:
        template = ACTIVE_RC3_STAGING_PERFORMANCE_TRANSITIONS_PROMPT
    elif transitions:
        template = ACTIVE_RC3_STAGING_TRANSITIONS_PROMPT
    elif performance:
        template = ACTIVE_RC3_STAGING_PERFORMANCE_PROMPT
    else:
        template = ACTIVE_RC3_STAGING_PROMPT
    if world:
        template = WORLD_STAGING_PROMPTS[template.id]
        schema = _with_world(schema)
        if abilities:
            schema = _with_ability_verbs(schema)
        if identities:
            schema = _with_identity_verbs(schema)
    if expression and performance:
        template = EXPRESSION_STAGING_PROMPTS[template.id]
        schema = _with_expression(schema)
    if constrained_v4:
        # SA-P3: the v4 SPACE AND CONTINUITY rules (rule 1 replaced), and the v4 schema. Opt-in only.
        template = CONSTRAINED_V4_STAGING_PROMPTS[template.id]
        schema = _with_constrained_v4(schema)
        if blocking:
            template = BLOCKING_STAGING_PROMPTS[template.id]
    elif constrained:
        # RC4 D6: room_context and initial_state in the payload, the SPACE AND CONTINUITY rules, cross and reblock.
        template = CONSTRAINED_STAGING_PROMPTS[template.id]
        schema = _with_constrained(schema)

    def validator(reply: Any) -> list[str]:
        return ["SCHEMA:" + str(e.json_path) for e in Draft202012Validator(schema).iter_errors(reply)]

    return template, schema, validator
