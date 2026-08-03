"""#704 — Episode Video Script projection (spec Part B)."""

from app.core.episode_video_script import build_episode_video_script
from app.core.story_reasoning import _apply_action_script


def _scene(**overrides):
    base = {
        "sceneTitle": "Scene",
        "cinematicApproach": "wide then push-in",
        "actionScript": ["beat one", "beat two"],
        "clips": [],
    }
    base.update(overrides)
    return base


class TestActionScriptMerge:
    def test_array_response_stored_as_beats(self):
        scenes = [_scene(actionScript=None)]
        _apply_action_script(scenes, [{"scene_index": 0, "action_script": ["a", "b", ""], "clips": []}])
        assert scenes[0]["actionScript"] == ["a", "b"]

    def test_bare_string_response_wrapped_as_single_beat(self):
        scenes = [_scene(actionScript=None)]
        _apply_action_script(scenes, [{"scene_index": 0, "action_script": "one line", "clips": []}])
        assert scenes[0]["actionScript"] == ["one line"]

    def test_empty_response_leaves_scene_untouched(self):
        scenes = [_scene(actionScript=["kept"])]
        _apply_action_script(scenes, [{"scene_index": 0, "action_script": [], "clips": []}])
        assert scenes[0]["actionScript"] == ["kept"]


class TestCameraStrategyAlias:
    def test_projects_cinematic_approach_under_camera_strategy(self):
        evs = build_episode_video_script([_scene()], part_index=0)
        assert evs["scenes"][0]["cameraStrategy"] == "wide then push-in"


class TestActionScriptNormalization:
    def test_array_passes_through(self):
        evs = build_episode_video_script([_scene(actionScript=["a", "b"])], part_index=0)
        assert evs["scenes"][0]["actionScript"] == ["a", "b"]

    def test_legacy_string_wrapped_as_single_element_array(self):
        evs = build_episode_video_script([_scene(actionScript="legacy prose")], part_index=0)
        assert evs["scenes"][0]["actionScript"] == ["legacy prose"]

    def test_missing_field_yields_empty_array(self):
        evs = build_episode_video_script([_scene(actionScript=None)], part_index=0)
        assert evs["scenes"][0]["actionScript"] == []


class TestDialogueProjection:
    def test_line_and_focus_character(self):
        scene = _scene(clips=[
            {"dialogue": "Hello", "focusCharacter": "Bob", "estimatedDurationSeconds": 3},
        ])
        evs = build_episode_video_script([scene], part_index=0)
        assert evs["scenes"][0]["dialogue"] == [{"character": "Bob", "line": "Hello", "timing": 0.0}]

    def test_falls_back_to_first_featured_character(self):
        scene = _scene(clips=[
            {"dialogue": "Hi", "charactersFeatured": ["Alice", "Zed"], "estimatedDurationSeconds": 2},
        ])
        evs = build_episode_video_script([scene], part_index=0)
        assert evs["scenes"][0]["dialogue"][0]["character"] == "Alice"

    def test_timing_is_cumulative_offset_from_scene_start(self):
        scene = _scene(clips=[
            {"dialogue": None, "estimatedDurationSeconds": 4},
            {"dialogue": "Second clip line", "estimatedDurationSeconds": 3},
        ])
        evs = build_episode_video_script([scene], part_index=0)
        assert evs["scenes"][0]["dialogue"][0]["timing"] == 4.0

    def test_clips_without_dialogue_produce_no_line(self):
        scene = _scene(clips=[{"dialogue": None, "estimatedDurationSeconds": 5}])
        evs = build_episode_video_script([scene], part_index=0)
        assert evs["scenes"][0]["dialogue"] == []


class TestSceneIdAndPurpose:
    def test_scene_id_is_positional_and_one_based(self):
        evs = build_episode_video_script([_scene(), _scene()], part_index=0)
        assert [s["sceneId"] for s in evs["scenes"]] == ["S01", "S02"]

    def test_scene_id_matches_shot_plan_key(self):
        from app.core.clip_splitting import build_shot_plan

        scenes = [_scene(clips=[{"clipSplit": True, "shotType": "Wide"}])]
        evs = build_episode_video_script(scenes, part_index=0)
        assert evs["scenes"][0]["sceneId"] == build_shot_plan(scenes)[0]["sceneId"]

    def test_purpose_promoted_from_scene_purpose(self):
        evs = build_episode_video_script([_scene(scenePurpose="betrayal")], part_index=0)
        assert evs["scenes"][0]["purpose"] == "betrayal"

    def test_purpose_is_none_when_pass_a_omitted_it(self):
        evs = build_episode_video_script([_scene()], part_index=0)
        assert evs["scenes"][0]["purpose"] is None


class TestEpisodeId:
    def test_keyed_on_part_index_when_no_episode_number(self):
        evs = build_episode_video_script([], part_index=2)
        assert evs["episodeId"] == "part_2"

    def test_keyed_on_episode_number_when_present(self):
        evs = build_episode_video_script([], part_index=2, episode_number=5)
        assert evs["episodeId"] == "episode_5"

    def test_top_level_goal_and_curve_pass_through(self):
        evs = build_episode_video_script([], part_index=0, episode_goal="reach the cliff", emotion_curve="calm -> dread")
        assert evs["episodeGoal"] == "reach the cliff"
        assert evs["emotionCurve"] == "calm -> dread"
