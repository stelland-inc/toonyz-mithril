"""Camera codebook: scene_purpose-driven camera selection rules.

Maps each recognised scene_purpose value to a set of candidate cameraTechnique
values and the matching prompt instruction string that must appear in videoPrompt.
Referenced by the storyboard prompt engine and the QA harness.
"""

from typing import TypedDict


class CameraCodebookEntry(TypedDict):
    shot_size: str
    camera_angle: str
    candidate_techniques: list[str]   # from 'movement' column, split into list
    transition: str
    pacing: str
    prompt_instruction_en: str
    reaction_cut_instruction: str | None


CAMERA_CODEBOOK: dict[str, CameraCodebookEntry] = {
    "betrayal": {
        "shot_size": "closeup / over_shoulder",
        "camera_angle": "over_shoulder / low_angle",
        "candidate_techniques": ["slow_push_in", "reaction_cut"],
        "transition": "reaction_cut",
        "pacing": "medium",
        "prompt_instruction_en": "camera slow push-in, reaction cut required",
        "reaction_cut_instruction": (
            "Cut to a tight reaction shot as the character absorbs the betrayal, "
            "camera slow push-in into their face."
        ),
    },
    "danger": {
        "shot_size": "closeup / wide",
        "camera_angle": "eye_level / high_angle",
        "candidate_techniques": ["push_in", "handheld"],
        "transition": "cut / speed_ramp",
        "pacing": "fast",
        "prompt_instruction_en": "camera slow push-in or handheld",
        "reaction_cut_instruction": None,
    },
    "reveal": {
        "shot_size": "closeup → wide",
        "camera_angle": "eye_level",
        "candidate_techniques": ["pull_out", "push_in"],
        "transition": "flash / reveal_cut",
        "pacing": "medium",
        "prompt_instruction_en": "camera pull-out or slow push-in into reveal",
        "reaction_cut_instruction": None,
    },
    "regression": {
        "shot_size": "extreme_closeup / wide",
        "camera_angle": "pov / eye_level",
        "candidate_techniques": ["flash", "time_reverse"],
        "transition": "match_cut / flash",
        "pacing": "fast→slow",
        "prompt_instruction_en": "flash cuts, time-reverse camera effect",
        "reaction_cut_instruction": None,
    },
    "confession": {
        "shot_size": "closeup / medium",
        "camera_angle": "eye_level",
        "candidate_techniques": ["static", "slow_push_in"],
        "transition": "cut / silence",
        "pacing": "slow",
        "prompt_instruction_en": "camera static or gentle slow push-in",
        "reaction_cut_instruction": None,
    },
    "awakening": {
        "shot_size": "low_angle / closeup",
        "camera_angle": "low_angle",
        "candidate_techniques": ["push_in", "impact_cut"],
        "transition": "flash / impact_cut",
        "pacing": "medium→fast",
        "prompt_instruction_en": "camera low-angle push-in building to impact cut",
        "reaction_cut_instruction": None,
    },
    "battle": {
        "shot_size": "wide / closeup",
        "camera_angle": "low_angle / dutch",
        "candidate_techniques": ["tracking", "whip_pan"],
        "transition": "fast_cut",
        "pacing": "fast",
        "prompt_instruction_en": "camera tracking or whip pan",
        "reaction_cut_instruction": None,
    },
    "romance_tension": {
        "shot_size": "hand_closeup / eye_closeup",
        "camera_angle": "eye_level",
        "candidate_techniques": ["static", "slow_push_in"],
        "transition": "cut / pause",
        "pacing": "slow",
        "prompt_instruction_en": "camera static or very slow push-in on details",
        "reaction_cut_instruction": None,
    },
    "grief": {
        "shot_size": "closeup / wide",
        "camera_angle": "high_angle / eye_level",
        "candidate_techniques": ["static", "pull_out"],
        "transition": "fade",
        "pacing": "slow",
        "prompt_instruction_en": "camera static or slow pull-out to isolate figure",
        "reaction_cut_instruction": None,
    },
    "revenge": {
        "shot_size": "closeup / low_angle",
        "camera_angle": "low_angle",
        "candidate_techniques": ["push_in", "static_pause"],
        "transition": "cut / sound_drop",
        "pacing": "medium",
        "prompt_instruction_en": "camera low-angle push-in or static pause",
        "reaction_cut_instruction": None,
    },
    "cliffhanger": {
        "shot_size": "closeup / reveal_wide",
        "camera_angle": "pov / eye_level",
        "candidate_techniques": ["slow_push_in"],
        "transition": "reveal_cut / fade_out",
        "pacing": "medium",
        "prompt_instruction_en": "camera slow push-in to freeze",
        "reaction_cut_instruction": None,
    },
}


def get_codebook_entry(scene_purpose: str | None) -> CameraCodebookEntry | None:
    if not scene_purpose:
        return None
    return CAMERA_CODEBOOK.get(scene_purpose)
