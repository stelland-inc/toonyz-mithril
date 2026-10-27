"""#977: fixed render inputs for the templates the common rules touch.

Each entry is a zero-argument callable returning the rendered prompt, so the golden test
and any later render test build the same text. Inputs are literals; nothing here reads
settings, the clock or the network.
"""

from collections.abc import Callable
from types import SimpleNamespace

from app.prompts.direction_analysis import (
    ACTIVE_DIRECTION_ANALYSIS_STORY_PROMPT,
    ACTIVE_DIRECTION_ANALYSIS_VIDEO_PROMPT,
    build_clip_narrative_lookup,
    build_roster_lookup,
)
from app.prompts.story_adaptation import (
    _build_action_script_prompt,
    _build_prompt,
    _build_reasoning_prompt,
)
from app.prompts.storyboard import (
    ACTIVE_STORYBOARD_FREE_FORM_PROMPT,
    ACTIVE_STORYBOARD_SLOT_PROMPT,
    ACTIVE_STORYBOARD_TRAILER_PROMPT,
)
from app.prompts.storyboard_derive import ACTIVE_STORYBOARD_DERIVE_PROMPT

SOURCE = (
    "C_SUWAN_PRESENT가 L_HOSPITAL에 갔다. C_SUWAN_PAST는 웃었다. "
    "“신경 쓰지 마. 집 근처에 다른 일당 없는지 확인 부탁했으니까.”"
)
DIALOGUE_LINES = ["“신경 쓰지 마. 집 근처에 다른 일당 없는지 확인 부탁했으니까.”"]

_ADAPTED_SCENES = [
    {
        "sceneTitle": "병원 복도",
        "narrativeBeat": "수완이 도착한다",
        "clips": [
            {
                "action": "수완이 병원 문을 연다",
                "charactersFeatured": ["C_SUWAN_PRESENT"],
                "focusCharacter": "C_SUWAN_PRESENT",
                "clipNarrative": "수완이 문을 밀자 복도 불빛이 흔들린다.",
            },
            {
                "action": "수완이 복도를 걷는다",
                "charactersFeatured": ["C_SUWAN_PRESENT", "C_SUWAN_PAST"],
                "focusCharacter": "C_SUWAN_PRESENT",
                "clipNarrative": "과거의 수완이 뒤에서 따라온다.",
            },
        ],
    }
]

_STORY_CLIPS = [
    {
        "__scene_index": 0,
        "__clip_index": 0,
        "imagePrompt": "C_SUWAN_PRESENT stands in the hospital corridor",
        "imagePromptA": "a door handle, extreme close-up",
        "imagePromptB": "Eye-level Full Shot (47°), C_SUWAN_PRESENT pushes the door",
        "imagePromptC": "C_SUWAN_PRESENT's eyes, solid black background",
        "imagePromptD": "flickering corridor light",
    },
    {
        "__scene_index": 0,
        "__clip_index": 1,
        "imagePrompt": "C_SUWAN_PRESENT and C_SUWAN_PAST walk, left and right",
    },
]

_STORY_RESULTS = [
    {"scene_index": 0, "clip_index": 0, "story_analysis": {"mood": "tense"}},
    {"scene_index": 0, "clip_index": 1, "story_analysis": {"mood": "uneasy"}},
]


def _job() -> SimpleNamespace:
    return SimpleNamespace(
        story_condition="", image_condition="", video_condition="", sound_condition="",
        image_guide="", video_guide="", custom_instruction="", background_instruction="",
        negative_instruction="", video_instruction="", image_instruction="",
        image_prompt_qa="", adapted_scenes=None,
    )


def _free_form(**overrides) -> str:
    kwargs = dict(
        job=_job(), source_text=SOURCE, exact_clip_count=3, adapted_mode=False,
        attention_guidance="", detected_locations_block="", continuation_block="",
        rag_storyboard_block="", adapted_scenes_block="",
        original_dialogue_lines=DIALOGUE_LINES,
    )
    kwargs.update(overrides)
    return ACTIVE_STORYBOARD_FREE_FORM_PROMPT.render(**kwargs)


def _trailer() -> str:
    return ACTIVE_STORYBOARD_TRAILER_PROMPT.render(
        job=_job(), source_text=SOURCE, exact_clip_count=3, num_trailer_lines=1,
        clips_per_scene=3, trailer_script_text="1. 수완이 병원에 도착한다",
        cinematic_palette_block="", adapted_scenes_block="", rag_storyboard_block_trailer="",
        original_dialogue_lines=DIALOGUE_LINES,
    )


def _slot() -> str:
    return ACTIVE_STORYBOARD_SLOT_PROMPT.render(
        job=_job(), slot=SimpleNamespace(structure_slot="hook"), template_block="",
        rag_block="", prior_context_block="", slot_index=0, total_slots=1,
        source_text=SOURCE, original_dialogue_lines=DIALOGUE_LINES,
    )


def _derive() -> str:
    digest = [{
        "sceneIndex": 0, "clipIndex": 0, "imagePrompt": "C_SUWAN_PRESENT opens the door",
        "attentionDevice": "door handle", "attentionAction": "pushes the door",
        "attentionExpression": "tense eyes", "attentionMood": "dread",
        "backgroundId": "1", "backgroundPrompt": "hospital corridor",
    }]
    return ACTIVE_STORYBOARD_DERIVE_PROMPT.render(clips_digest=digest)


def _da_story(common_rules: bool = False) -> str:
    return ACTIVE_DIRECTION_ANALYSIS_STORY_PROMPT.render(
        clips=_STORY_CLIPS,
        adapted_scenes_by_index={0: _ADAPTED_SCENES[0]},
        clip_narrative_lookup=build_clip_narrative_lookup({0: _ADAPTED_SCENES[0]}),
        common_rules=common_rules,
    )


def _da_video(roster: bool, common_rules: bool = False) -> str:
    scenes = {0: _ADAPTED_SCENES[0]}
    return ACTIVE_DIRECTION_ANALYSIS_VIDEO_PROMPT.render(
        story_results=_STORY_RESULTS,
        clips=_STORY_CLIPS,
        adapted_scenes_by_index=scenes,
        clip_narrative_lookup=build_clip_narrative_lookup(scenes),
        roster_lookup=build_roster_lookup(scenes) if roster else None,
        common_rules=common_rules,
    )


RENDERS: dict[str, Callable[[], str]] = {
    "story_adaptation_animation": lambda: _build_prompt(
        SOURCE, "romance", "30초", "", adaptation_mode="animation",
        original_dialogue_lines=DIALOGUE_LINES,
    ),
    "story_adaptation_trailer": lambda: _build_prompt(
        SOURCE, "romance", "30초", "", adaptation_mode="trailer",
        original_dialogue_lines=DIALOGUE_LINES,
    ),
    "story_adaptation_action_script": lambda: _build_action_script_prompt(
        _ADAPTED_SCENES, cliffhanger_sentence="문이 닫혔다."
    ),
    "story_adaptation_reasoning": lambda: _build_reasoning_prompt(_ADAPTED_SCENES),
    "storyboard_free_form_v1": _free_form,
    "storyboard_free_form_v2": lambda: _free_form(
        exact_clip_count=2, adapted_mode=True,
        clip_spec_block="CLIP SPECIFICATIONS (follow exactly — do not invent content):",
        translation_mode_instructions="Do not merge or split clips.",
    ),
    "storyboard_trailer": _trailer,
    "storyboard_slot": _slot,
    "storyboard_derive": _derive,
    "direction_analysis_story": _da_story,
    "direction_analysis_video_no_roster": lambda: _da_video(roster=False),
    "direction_analysis_video_roster": lambda: _da_video(roster=True),
}
