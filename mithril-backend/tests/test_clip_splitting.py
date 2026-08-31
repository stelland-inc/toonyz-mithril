"""Tests for #687: deterministic clip splitting on subject change."""

from app.core.clip_duration import apply_clip_durations, rebalance_to_budget
from app.core.clip_splitting import (
    any_subjects_differ,
    build_shot_plan,
    cap_shots,
    expand_clip_shots,
    renumber_clip_indices,
    scene_id,
    subjects_differ,
)


def test_subjects_differ_true_for_distinct_subjects():
    assert subjects_differ({"subject": "dragon"}, {"subject": "human"}) is True


def test_subjects_differ_false_for_same_subject_case_and_whitespace_insensitive():
    assert subjects_differ({"subject": "Crown"}, {"subject": " crown "}) is False


def test_subjects_differ_false_when_either_subject_missing():
    assert subjects_differ({"subject": "dragon"}, {}) is False
    assert subjects_differ({}, {"subject": "human"}) is False


def test_cap_shots_caps_at_caller_supplied_max_and_drops_non_dicts():
    shots = [{"subject": "a"}, {"subject": "b"}, {"subject": "c"}, "not-a-dict"]
    assert cap_shots(shots, 2) == [{"subject": "a"}, {"subject": "b"}]
    assert cap_shots(shots, 5) == [{"subject": "a"}, {"subject": "b"}, {"subject": "c"}]
    assert cap_shots(None, 2) == []
    assert cap_shots("not-a-list", 2) == []


def test_any_subjects_differ_catches_third_shot_absent_from_both_anchors():
    # [dragon, dragon, Luan]: fixed-index subjects_differ(shots[0], shots[1]) misses this.
    shots = [{"subject": "dragon"}, {"subject": "dragon"}, {"subject": "Luan"}]
    assert subjects_differ(shots[0], shots[1]) is False
    assert any_subjects_differ(shots) is True


def test_any_subjects_differ_false_when_all_pairs_match():
    shots = [{"subject": "dragon"}, {"subject": "dragon"}, {"subject": "Dragon"}]
    assert any_subjects_differ(shots) is False


def test_any_subjects_differ_false_for_fewer_than_two_shots():
    assert any_subjects_differ([]) is False
    assert any_subjects_differ([{"subject": "dragon"}]) is False


def test_expand_clip_shots_inherits_base_fields_and_overrides_action_shottype():
    base = {"clipIndex": 5, "action": "orig", "transitionOut": "cut", "charactersFeatured": ["Ruan"]}
    shots = [
        {"subject": "dragon", "size": "Extreme Close-up", "content": "dragon's eye"},
        {"subject": "Ruan", "size": "Close-up", "content": "raises his head", "transition_out": "dissolve"},
    ]
    out = expand_clip_shots(base, shots)
    assert len(out) == 2
    assert out[0]["action"] == "dragon's eye"
    assert out[0]["shotType"] == "Extreme Close-up"
    assert out[1]["action"] == "raises his head"
    assert out[1]["charactersFeatured"] == ["Ruan"]  # inherited from base


def test_expand_clip_shots_inner_shots_cut_last_shot_gets_parent_transition():
    base = {"transitionOut": "smash_cut"}
    shots = [{"subject": "a", "content": "x"}, {"subject": "b", "content": "y"}]
    out = expand_clip_shots(base, shots)
    assert out[0]["transitionOut"] == "cut"
    assert out[1]["transitionOut"] == "smash_cut"


def test_expand_clip_shots_marks_split_and_single_shot():
    base = {"transitionOut": "cut"}
    shots = [{"subject": "a", "content": "x"}, {"subject": "b", "content": "y"}]
    out = expand_clip_shots(base, shots)
    for clip in out:
        assert clip["clipSplit"] is True
        assert clip["shotCount"] == 1


def test_renumber_clip_indices_is_global_and_sequential():
    scenes = [
        {"clips": [{"clipIndex": 9}, {"clipIndex": 9}]},
        {"clips": [{"clipIndex": 9}]},
    ]
    renumber_clip_indices(scenes)
    assert [c["clipIndex"] for s in scenes for c in s["clips"]] == [1, 2, 3]


def test_apply_clip_durations_pins_split_clips_at_five_seconds():
    scenes = [{
        "sceneTier": "core",
        "clips": [
            {"estimatedDurationSeconds": 5, "clipSplit": True},
            {"estimatedDurationSeconds": 5, "clipSplit": True},
        ],
    }]
    apply_clip_durations(scenes, target_duration=None)
    durations = [c["estimatedDurationSeconds"] for c in scenes[0]["clips"]]
    assert durations == [5, 5]  # core tier would normally floor at 8 — split overrides that


def test_rebalance_never_shrinks_split_clips_on_overshoot():
    durations = [5, 5, 10, 10]
    tiers = ["standard", "standard", "core", "core"]
    split_flags = [True, True, False, False]
    result, budget_info = rebalance_to_budget(durations, tiers, target_seconds=26, split_flags=split_flags)
    assert result[0] == 5 and result[1] == 5  # pinned, never reduced (already at floor)
    assert result[2] == 8 and result[3] == 8  # correction comes entirely from the core clips
    assert budget_info["converged"] is True
    assert budget_info["budgetOvershoot"] == 0


def test_rebalance_never_inflates_split_clips_on_undershoot():
    durations = [5, 5]
    tiers = ["standard", "standard"]
    split_flags = [True, False]
    result, budget_info = rebalance_to_budget(durations, tiers, target_seconds=20, split_flags=split_flags)
    assert result[0] == 5  # split clip pinned even though d == 5 matches the 5->8 step
    assert result[1] == 10  # only the non-split clip absorbs the whole increase (5->8->10)


def test_rebalance_reports_non_convergence_when_split_clips_block_overshoot():
    # Two 5s split clips pinned, one core clip already at its 5s floor with
    # nowhere left to go -> overshoot survives the whole reduction pass (#708).
    durations = [5, 5, 5]
    tiers = ["standard", "standard", "core"]
    split_flags = [True, True, False]
    result, budget_info = rebalance_to_budget(durations, tiers, target_seconds=10, split_flags=split_flags)
    assert result == [5, 5, 5]
    assert budget_info["converged"] is False
    assert budget_info["budgetOvershoot"] == 5
    assert budget_info["pinnedDurationSeconds"] == 10


def test_build_shot_plan_groups_split_clips_by_scene():
    scenes = [
        {"clips": [
            {"clipSplit": True, "shotType": "Extreme Close-up", "action": "dragon's eye",
             "transitionOut": "cut", "estimatedDurationSeconds": 5},
            {"clipSplit": True, "shotType": "Close-up", "action": "raises his head",
             "transitionOut": "dissolve", "estimatedDurationSeconds": 5},
        ]},
        {"clips": [{"action": "ordinary clip"}]},
    ]
    plan = build_shot_plan(scenes)
    # #808: the all-split scene's ids are byte-identical to the split-only build.
    assert plan[0]["sceneId"] == "S01"
    assert plan[0]["shots"] == [
        {"shotId": "S01-01", "size": "Extreme Close-up", "durationSec": 5,
         "content": "dragon's eye", "transitionOut": "cut"},
        {"shotId": "S01-02", "size": "Close-up", "durationSec": 5,
         "content": "raises his head", "transitionOut": "dissolve"},
    ]


def test_build_shot_plan_covers_unsplit_clips():
    """#808: a scene with no split clips still gets a shot id per clip."""
    scenes = [{"clips": [
        {"shotType": "Wide", "action": "ordinary", "transitionOut": "cut",
         "estimatedDurationSeconds": 8},
    ]}]
    plan = build_shot_plan(scenes)
    assert plan == [{"sceneId": "S01", "shots": [
        {"shotId": "S01-01", "size": "Wide", "durationSec": 8,
         "content": "ordinary", "transitionOut": "cut"},
    ]}]


def test_build_shot_plan_numbers_mixed_scene_by_full_clip_position():
    """#808: an unsplit clip ahead of split ones shifts the split ids — deliberate.

    The old split-only build numbered these "S01-01"/"S01-02"; the id has to address
    the clip a person actually sees, so it counts every clip in the scene.
    """
    scenes = [{"clips": [
        {"action": "establishing"},
        {"clipSplit": True, "action": "dragon's eye"},
        {"clipSplit": True, "action": "raises his head"},
    ]}]
    plan = build_shot_plan(scenes)
    assert [s["shotId"] for s in plan[0]["shots"]] == ["S01-01", "S01-02", "S01-03"]
    assert [s["content"] for s in plan[0]["shots"]] == [
        "establishing", "dragon's eye", "raises his head",
    ]


def test_build_shot_plan_multi_shot_clip_is_one_entry():
    """A shotCount>1 clip keeps its sub-shots internal (#667/#668) — one shot, not two."""
    scenes = [{"clips": [{"shotCount": 2, "action": "reframe"}]}]
    plan = build_shot_plan(scenes)
    assert [s["shotId"] for s in plan[0]["shots"]] == ["S01-01"]


def test_build_shot_plan_skips_scenes_without_clips():
    scenes = [{"clips": []}, {}, {"clips": [{"action": "ordinary"}]}]
    plan = build_shot_plan(scenes)
    assert [entry["sceneId"] for entry in plan] == ["S03"]


def test_build_shot_plan_scene_id_prefix_is_single_sourced():
    """The EVS projection joins on scene_id()'s exact string — never inline the format."""
    scenes = [{"clips": [{"action": "a"}]} for _ in range(3)]
    plan = build_shot_plan(scenes)
    for idx, entry in enumerate(plan):
        assert entry["sceneId"] == scene_id(idx)
        assert entry["shots"][0]["shotId"].startswith(f"{scene_id(idx)}-")


def test_apply_clip_durations_end_to_end_pinning_survives_rebalance():
    scenes = [{
        "sceneTier": "standard",
        "clips": [
            {"estimatedDurationSeconds": 5, "clipSplit": True},
            {"estimatedDurationSeconds": 5, "clipSplit": True},
            {"estimatedDurationSeconds": 5},
        ],
    }]
    apply_clip_durations(scenes, target_duration="30")
    durations = [c["estimatedDurationSeconds"] for c in scenes[0]["clips"]]
    assert durations[0] == 5
    assert durations[1] == 5
    assert durations[2] > 5  # undershoot correction absorbed entirely by the non-split clip


def test_apply_clip_durations_returns_budget_info():
    scenes = [{
        "sceneTier": "standard",
        "clips": [
            {"estimatedDurationSeconds": 5, "clipSplit": True},
            {"estimatedDurationSeconds": 5, "clipSplit": True},
        ],
    }]
    budget_info = apply_clip_durations(scenes, target_duration="10")
    assert budget_info["targetDurationSeconds"] == 10
    assert budget_info["totalDurationSeconds"] == 10
    assert budget_info["converged"] is True

    overshoot_scenes = [{
        "sceneTier": "standard",
        "clips": [
            {"estimatedDurationSeconds": 5, "clipSplit": True},
            {"estimatedDurationSeconds": 5, "clipSplit": True},
        ],
    }]
    budget_info = apply_clip_durations(overshoot_scenes, target_duration="5")
    assert budget_info["converged"] is False
    assert budget_info["budgetOvershoot"] == 5
    assert budget_info["pinnedDurationSeconds"] == 10


def test_apply_clip_durations_no_clips_returns_default_budget_info():
    budget_info = apply_clip_durations([], target_duration="30")
    assert budget_info == {
        "targetDurationSeconds": 30,
        "totalDurationSeconds": 0,
        "budgetOvershoot": 0,
        "pinnedDurationSeconds": 0,
        "converged": True,
    }
