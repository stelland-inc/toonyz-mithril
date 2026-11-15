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
) -> tuple[PromptTemplate, dict[str, Any], Any]:
    """``(template, schema, validator)`` for the staging call with the batch gates that are on.

    ``voice`` (audio V2) only applies with ``performance``: the line fields live on performances.
    ``world`` (W3) adds the WORLD STATE block and its schema to whichever template is chosen.
    ``expression`` (W5) adds the EXPRESSION PATH block and ``nuance_path``, with ``performance`` only.
    ``dream_enter`` (W6) offers that transition kind, the pair of ``dream_exit``, with ``transitions``.
    ``abilities`` (W7) offers the ability verbs, with ``world`` (they name the ability in ``detail``);
    the payload's ``abilities`` says how to use them.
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
    if constrained:
        # RC4 D6: room_context and initial_state in the payload, the SPACE AND CONTINUITY rules, cross and reblock.
        template = CONSTRAINED_STAGING_PROMPTS[template.id]
        schema = _with_constrained(schema)

    def validator(reply: Any) -> list[str]:
        return ["SCHEMA:" + str(e.json_path) for e in Draft202012Validator(schema).iter_errors(reply)]

    return template, schema, validator
