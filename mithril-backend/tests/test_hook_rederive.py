import random

from app.core.clip_duration import apply_clip_durations
from app.core.hook_rederive import rederive_hook_dependents
from app.core.scene_tier import derive_scene_tier


def _scene(hook, clips, tier="standard", **extra):
    return {"hookType": hook, "sceneTier": tier, "clips": [dict(c) for c in clips], **extra}


def test_one_clip_opening_hook_is_pinned_at_five_seconds():
    scenes = [_scene("escalation", [{"estimatedDurationSeconds": 8}])]
    scenes[0]["hookType"] = "opening_hook"
    out = rederive_hook_dependents(scenes, None, [0])
    assert out["sceneTiers"] == ["core"]
    assert out["clipDurations"] == [[5]]


def test_removing_the_hook_returns_clips_to_the_tier_floor():
    scenes = [_scene("escalation", [{"estimatedDurationSeconds": 5}], tier="core")]
    out = rederive_hook_dependents(scenes, None, [0])
    assert out["sceneTiers"] == ["standard"]
    assert out["clipDurations"] == [[8]]


def test_moving_the_hook_label_swaps_the_pin():
    scenes = [
        _scene("escalation", [{"estimatedDurationSeconds": 8}]),
        _scene("opening_hook", [{"estimatedDurationSeconds": 5}], tier="core"),
    ]
    scenes[0]["hookType"], scenes[1]["hookType"] = "opening_hook", "escalation"
    out = rederive_hook_dependents(scenes, None, [0, 1])
    assert out["clipDurations"] == [[5], [8]]


def test_multi_shot_hook_keeps_its_slot():
    scenes = [_scene("opening_hook", [{"estimatedDurationSeconds": 12, "shotCount": 2}], tier="core")]
    assert rederive_hook_dependents(scenes, None, [0])["clipDurations"] == [[12]]


def test_filler_scene_keeps_its_tier_and_input_is_not_mutated():
    scenes = [_scene("escalation", [{"estimatedDurationSeconds": 5}], tier="filler")]
    out = rederive_hook_dependents(scenes, None, [0])
    assert out["sceneTiers"] == ["filler"]
    assert scenes[0]["clips"][0]["estimatedDurationSeconds"] == 5


def test_scene_purpose_keeps_a_scene_core():
    scenes = [_scene("escalation", [{"estimatedDurationSeconds": 5}], scenePurpose="danger")]
    assert rederive_hook_dependents(scenes, None, [0])["sceneTiers"] == ["core"]


def test_an_edited_core_clip_keeps_its_length_rather_than_re_reading_it_as_raw():
    # 8s core is "raw >= 8" to assign_clip_duration, which would make it 10s.
    scenes = [_scene("cliffhanger", [{"estimatedDurationSeconds": 8}], tier="core")]
    scenes[0]["hookType"] = "climax"
    assert rederive_hook_dependents(scenes, None, [0])["clipDurations"] == [[8]]


def test_untouched_scenes_keep_their_lengths_and_freed_time_stays_unspent():
    scenes = [
        _scene("escalation", [{"estimatedDurationSeconds": 8}]),
        _scene("cliffhanger", [{"estimatedDurationSeconds": 8}, {"estimatedDurationSeconds": 5}], tier="core"),
        _scene("resolution", [{"estimatedDurationSeconds": 5}], tier="filler"),
    ]
    scenes[0]["hookType"] = "opening_hook"
    out = rederive_hook_dependents(scenes, 30, [0])
    assert out["clipDurations"] == [[5], [8, 5], [5]]
    assert out["budget"]["totalDurationSeconds"] == 23 and out["budget"]["budgetOvershoot"] == 0


def test_an_edit_that_goes_over_target_steps_other_clips_down():
    scenes = [
        _scene("opening_hook", [{"estimatedDurationSeconds": 5}], tier="core"),
        _scene("escalation", [{"estimatedDurationSeconds": 10}, {"estimatedDurationSeconds": 10}]),
    ]
    scenes[0]["hookType"] = "escalation"  # 5s pin lifted: 8 + 20 = 28 > 25
    out = rederive_hook_dependents(scenes, 25, [0])
    assert out["clipDurations"][0] == [8]
    assert sum(sum(d) for d in out["clipDurations"]) <= 25
    assert out["budget"]["converged"] is True


def test_no_label_change_never_moves_a_clip():
    # The #945 review bug: re-running the generation pass over stored lengths moved 28% of parts.
    rng = random.Random(1)
    hooks = ["escalation", "cliffhanger", "reveal", "climax", "resolution"]
    for _ in range(500):
        target = rng.choice([30, 45, 60, 90])
        scenes = []
        for i in range(rng.randint(3, 6)):
            hook = "opening_hook" if i == 0 else rng.choice(hooks)
            count = 1 if i == 0 else rng.randint(1, 4)
            tier = derive_scene_tier(hook, None, rng.choice(["standard", "filler"]))
            scenes.append(_scene(hook, [{"estimatedDurationSeconds": rng.choice([4, 6, 8, 9, 10, 11])}
                                        for _ in range(count)], tier=tier))
        apply_clip_durations(scenes, str(target))
        before = [[c["estimatedDurationSeconds"] for c in s["clips"]] for s in scenes]
        assert rederive_hook_dependents(scenes, target, [])["clipDurations"] == before
        edited = rng.randrange(len(scenes))
        out = rederive_hook_dependents(scenes, target, [edited])
        # Others only move when the edited scene grew past the target (overshoot step-down).
        if sum(out["clipDurations"][edited]) <= sum(before[edited]):
            for si, durations in enumerate(out["clipDurations"]):
                if si != edited:
                    assert durations == before[si]
