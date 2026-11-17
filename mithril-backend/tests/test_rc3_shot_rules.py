"""One framing per RC3 shot (batch 1, intent rc3-shots-cut-inside-a-clip)."""

import pytest

from app.prompts import rc3_templates
from app.prompts.rc3_shot_rules import (
    ONE_CONTINUOUS_SHOT,
    RC3_ONE_FRAMING_RULES,
    multi_framing_shots,
)
from app.workers.handlers import rc3_direction_generation as direction_handler
from tests.test_rc3_direction_handler import _process, direction_reply, env  # noqa: F401


def _direction(*compositions, camera=""):
    return {
        "shots": [
            {"shot_id": f"SH{i + 1}", "composition": text, "camera_movement": camera}
            for i, text in enumerate(compositions)
        ]
    }


def test_flags_shots_that_describe_a_cut_or_a_second_framing():
    direction = _direction(
        # From the 2026-11-13 run (S04_SH01): two framings in one shot.
        "문틈을 보여주는 로우 앵글 클로즈업. 백은호의 신발이 문이 닫히는 것을 막는다. 이후 공포에 질린 나린의 얼굴을 클로즈업한다.",
        "나린의 얼굴을 클로즈업하여 표정을 보여준다. 이후 두 아이가 함께 웃는 미디엄 샷으로 전환한다.",
        "Close-up of the phone. Cut to her face.",
        "넓은 들판에서 두 아이가 마주 보고 서 있는 미디엄 투 샷.",
        "Medium shot of the door; she pushes the edge near the handle with both palms.",
    )
    assert multi_framing_shots(direction) == ["SH1", "SH2", "SH3"]


def test_flags_a_montage_written_in_the_camera_field():
    assert multi_framing_shots(_direction("방 전체 와이드 샷", camera="빠른 컷 전환 (몽타주)")) == ["SH1"]


def test_no_direction_no_warnings():
    assert multi_framing_shots(None) == []
    assert multi_framing_shots({"shots": []}) == []


def test_one_framing_template_appends_the_block_after_the_language_block():
    plain = rc3_templates.ACTIVE_RC3_DIRECTION_PROMPT.render()
    framed = rc3_templates.ACTIVE_RC3_DIRECTION_ONE_FRAMING_PROMPT.render()
    assert framed == plain + "\n\n" + RC3_ONE_FRAMING_RULES
    assert RC3_ONE_FRAMING_RULES not in plain


@pytest.mark.asyncio
async def test_direction_uses_the_one_framing_prompt_and_records_warnings_with_the_gate(
    env, monkeypatch  # noqa: F811
):
    monkeypatch.setattr(direction_handler.settings, "rc3_one_framing_enabled", True)
    await _process(env, [direction_reply()])
    call = env.provider.calls[0]
    assert RC3_ONE_FRAMING_RULES in call["system_instruction"]
    assert call["meta"]["prompt_version"] == "v1"
    assert isinstance(env.runs.doc["framingWarnings"], list)


@pytest.mark.asyncio
async def test_direction_is_unchanged_with_the_gate_off(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(direction_handler.settings, "rc3_one_framing_enabled", False)
    await _process(env, [direction_reply()])
    call = env.provider.calls[0]
    assert RC3_ONE_FRAMING_RULES not in call["system_instruction"]
    assert "framingWarnings" not in env.runs.doc


def test_suffix_names_one_continuous_shot():
    assert "continuous" in ONE_CONTINUOUS_SHOT and "no cuts" in ONE_CONTINUOUS_SHOT


@pytest.mark.asyncio
async def test_clip_prompt_asks_for_one_continuous_shot_with_the_gate(monkeypatch):
    from app.workers.handlers import rc3_clip_generation as clip_handler
    from tests import test_rc3_clip_handler as clip_tests

    # Reuse the clip handler test environment as a context manager-free fixture call.
    env = clip_tests.env.__wrapped__(monkeypatch)
    monkeypatch.setattr(clip_handler.settings, "rc3_one_framing_enabled", True)
    await clip_handler.process_rc3_clip("clip-SH1")
    request, _ = clip_tests.FakeSeedance.instances[-1].submits[0]
    assert request.prompt.endswith("\n" + ONE_CONTINUOUS_SHOT)
    assert env.runs.clips["SH1"]["sentPrompt"] == request.prompt
