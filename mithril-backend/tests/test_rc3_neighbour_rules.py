"""Batch 2, intent rc3-clips-ignore-the-shot-before: neighbour states for prompt 06."""

from app.prompts import rc3_templates
from app.prompts.rc3_neighbour_rules import RC3_NEIGHBOUR_RULES, neighbour_states


def shot(sid, scene, entry, exit_, composition=""):
    return {
        "shot_id": sid,
        "scene_id": scene,
        "entry_state": entry,
        "exit_state": exit_,
        "composition": composition,
    }


# The batch 1 run's door sequence (direction 95196698), shortened.
DIRECTION = {
    "shots": [
        shot("S02_SH040", "S02_WAKE_UP", "지각 위기를 깨닫고 경악했다.", "등교 준비를 마치고 현관문으로 달려간다."),
        shot(
            "S03_SH010",
            "S03_ENCOUNTER",
            "등교 준비를 마치고 급하게 집을 나서려 한다.",
            "문을 열고 무언가와 부딪힌다.",
            "나린이 현관문을 향해 달려가 손잡이를 잡고 거칠게 확 연다.",
        ),
        shot("S03_SH020", "S03_ENCOUNTER", "문을 활짝 열었다.", "충돌의 고통과 짜증으로 고개를 들 준비를 한다."),
    ]
}


def plan(*groups):
    return {"jobs": [{"job_id": f"VJ-{g[0]}", "shot_ids": list(g)} for g in groups]}


def test_each_job_gets_the_shot_before_and_after_in_direction_order():
    states = neighbour_states(plan(["S02_SH040"], ["S03_SH010"], ["S03_SH020"]), DIRECTION)

    middle = states[1]
    assert middle["job_id"] == "VJ-S03_SH010"
    assert middle["entry_state"] == "등교 준비를 마치고 급하게 집을 나서려 한다."
    assert middle["exit_state"] == "문을 열고 무언가와 부딪힌다."
    assert middle["previous"] == {
        "shot_id": "S02_SH040",
        "exit_state": "등교 준비를 마치고 현관문으로 달려간다.",
        "composition": "",
        "same_scene": False,
    }
    assert middle["next"] == {"shot_id": "S03_SH020", "entry_state": "문을 활짝 열었다.", "same_scene": True}

    # The shot after the door opened is told the door is already open (the repeated action).
    last = states[2]
    assert last["previous"]["exit_state"] == "문을 열고 무언가와 부딪힌다."
    assert last["previous"]["composition"].endswith("손잡이를 잡고 거칠게 확 연다.")
    assert last["previous"]["same_scene"] is True and last["next"] is None
    assert states[0]["previous"] is None


def test_a_multi_shot_job_looks_back_from_its_first_shot_and_ahead_from_its_last():
    states = neighbour_states(plan(["S02_SH040"], ["S03_SH010", "S03_SH020"]), DIRECTION)

    job = states[1]
    assert job["shot_ids"] == ["S03_SH010", "S03_SH020"]
    assert job["entry_state"] == "등교 준비를 마치고 급하게 집을 나서려 한다."
    assert job["exit_state"] == "충돌의 고통과 짜증으로 고개를 들 준비를 한다."
    assert job["previous"]["shot_id"] == "S02_SH040" and job["next"] is None


def test_unknown_shots_are_skipped_and_an_empty_plan_gives_nothing():
    assert neighbour_states(plan(["NOPE"]), DIRECTION) == []
    assert neighbour_states({}, DIRECTION) == []
    assert neighbour_states(plan(["S03_SH010"]), {}) == []


def test_neighbour_template_appends_the_block_after_the_language_block():
    plain = rc3_templates.ACTIVE_RC3_VIDEO_REQUEST_PROMPT.render()
    with_block = rc3_templates.ACTIVE_RC3_VIDEO_REQUEST_NEIGHBOURS_PROMPT.render()
    assert with_block == plain + "\n\n" + RC3_NEIGHBOUR_RULES
    assert RC3_NEIGHBOUR_RULES not in plain
    assert "neighbour_states" in RC3_NEIGHBOUR_RULES
