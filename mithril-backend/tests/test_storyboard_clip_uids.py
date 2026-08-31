"""Stage-05 uid attachment onto storyboard result clips (#807)."""

from app.workers.handlers.storyboard_generation import _attach_stage_05_uids


def _result(*clip_counts: int) -> dict:
    return {
        "scenes": [
            {"clips": [{"story": f"s{i}c{j}"} for j in range(n)]}
            for i, n in enumerate(clip_counts)
        ]
    }


def _adapted(*scenes: int) -> list[dict]:
    return [
        {
            "sceneUid": f"scene-{i}",
            "clips": [{"clipUid": f"clip-{i}-{j}"} for j in range(n)],
        }
        for i, n in enumerate(scenes)
    ]


def test_attaches_by_position():
    result = _result(2, 1)
    assert _attach_stage_05_uids(result, _adapted(2, 1)) == 3

    scenes = result["scenes"]
    assert [c["clipUid"] for c in scenes[0]["clips"]] == ["clip-0-0", "clip-0-1"]
    assert [c["sceneUid"] for c in scenes[0]["clips"]] == ["scene-0", "scene-0"]
    assert scenes[1]["clips"][0]["clipUid"] == "clip-1-0"
    assert scenes[1]["clips"][0]["sceneUid"] == "scene-1"


def test_stamps_the_scene_as_well_as_its_clips():
    result = _result(2, 1)
    _attach_stage_05_uids(result, _adapted(2, 1))

    assert [s["sceneUid"] for s in result["scenes"]] == ["scene-0", "scene-1"]


def test_clip_count_mismatch_skips_that_scene_only():
    result = _result(3, 1)
    # Scene 0 diverges (3 result clips vs 2 adapted); scene 1 still lines up.
    assert _attach_stage_05_uids(result, _adapted(2, 1)) == 1

    scenes = result["scenes"]
    assert all("clipUid" not in c for c in scenes[0]["clips"])
    assert all("sceneUid" not in c for c in scenes[0]["clips"])
    # The scene is skipped whole — a uid on it would claim a join the clips do not have.
    assert "sceneUid" not in scenes[0]
    assert scenes[1]["clips"][0]["clipUid"] == "clip-1-0"
    assert scenes[1]["sceneUid"] == "scene-1"


def test_extra_adapted_scene_is_ignored():
    result = _result(1)
    assert _attach_stage_05_uids(result, _adapted(1, 1)) == 1
    assert result["scenes"][0]["clips"][0]["clipUid"] == "clip-0-0"


def test_no_adapted_scenes_is_a_noop():
    result = _result(2)
    assert _attach_stage_05_uids(result, None) == 0
    assert _attach_stage_05_uids(result, []) == 0
    assert all("clipUid" not in c for c in result["scenes"][0]["clips"])


def test_legacy_adapted_clips_without_uids_attach_nothing():
    """#806 landed after some adaptations were written; those carry no uids."""
    result = _result(2)
    adapted = [{"clips": [{}, {}]}]
    assert _attach_stage_05_uids(result, adapted) == 0
    assert all("clipUid" not in c for c in result["scenes"][0]["clips"])


def test_sceneuid_attaches_even_when_a_clip_uid_is_missing():
    result = _result(2)
    adapted = [{"sceneUid": "scene-0", "clips": [{"clipUid": "clip-0-0"}, {}]}]
    assert _attach_stage_05_uids(result, adapted) == 1

    clips = result["scenes"][0]["clips"]
    assert clips[0]["clipUid"] == "clip-0-0"
    assert "clipUid" not in clips[1]
    assert clips[1]["sceneUid"] == "scene-0"


def test_tolerates_malformed_members():
    result = {"scenes": [{"clips": ["not a dict"]}, None]}
    adapted = [{"sceneUid": "s", "clips": [{"clipUid": "c"}]}, "not a scene"]
    assert _attach_stage_05_uids(result, adapted) == 0
