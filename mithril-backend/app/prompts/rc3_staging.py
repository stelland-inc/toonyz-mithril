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
