"""Structural-reference lint over clip `action` (#927, epic #925)."""

import pytest

from app.core.action_lint import (
    MAX_SAMPLES,
    find_structural_reference,
    lint_structural_references,
)
from app.workers.handlers import story_adaptation_generation as handler

# Every real leak found on sandbox before and after v10 (#925, #927).
LEAKS = [
    "오프닝 훅의 클립 3(수아의 “누구예요, 당신?”)이 반복된다. 이번에는 앞선 모든 행복했던 순간들이 빠르게 플래시백으로 지나간다.",
    "The shot from the opening hook is repeated: C_ROSALYN_PRESENT bites her hand.",
    "장면이 오프닝 훅과 연결된다. C_ROSALYN_PRESENT이 C_SIONNE_REGRESSED_PRESENT의 손에 검을 쥐여준다.",
    "C_SUA_PRESENT가 일어서는 순간, 그녀의 몸 위로 긴 그림자가 드리워진다. (오프닝 훅 장면과 연결)",
    "C_TAESEOP_PRESENT_CASUAL이 C_SUWAN_PRESENT의 손을 붙잡는다. (오프닝 훅 장면의 반복 및 완성)",
    "잠에서 깬 수아가 팩스를 낚아챈다. (오프닝 장면 반복) 그녀는 파랗게 질린 얼굴로 그를 노려본다.",
    "Rosalyn's cold smile returns. She slowly draws the neon dagger from the opening hook.",
    "유리창에 비친 그의 얼굴 위로, 첫 장면의 수술 자국 이미지가 순간적으로 겹쳐 보인다.",
    # Found only once the audit script's wider patterns ran (sandbox + prod).
    "C_YOONJAE_PRESENT가 그녀의 손을 잡아끈다. (이 클립의 마지막 프레임이 씬 1의 첫 프레임과 직접 연결됨)",
    "첫 클립과 같은 구도로 수아의 얼굴이 클로즈업된다. 평온했던 미소는 사라졌다.",
]

# On-screen readings of words the patterns must not catch.
CLEAN = [
    "Lucius charges through the opening, his axe a silver blur, deflecting tentacles and slime.",
    "(과거 회상) 비 내리는 창문 빛이 비치는 방, 젊은 C_TAESEOP이 벽을 손으로 세게 친다.",
    "따뜻한 햇살이 내리쬐는 과거 회상. 어린 수완이 태섭의 어깨를 잡는다.",
    "A montage of quick cuts: Cania parries a goblin's dagger and counters with a thrust.",
    "바람이 훅 불어와 그녀의 머리카락이 흩날린다.",
    "He fires the first shot, and the bottle on the fence shatters.",
    "Rosalyn holds a glowing neon dagger to Sionne's throat.",
    "",
]


@pytest.mark.parametrize("action", LEAKS)
def test_known_leaks_are_flagged(action):
    assert find_structural_reference(action) is not None


@pytest.mark.parametrize("action", CLEAN)
def test_on_screen_readings_are_not_flagged(action):
    assert find_structural_reference(action) is None


def test_report_counts_positions_and_samples():
    scenes = [
        {"clips": [{"action": CLEAN[0]}, {"action": LEAKS[6]}]},
        {"clips": [{"action": LEAKS[7]}, {}]},
    ]

    report = lint_structural_references(scenes).to_dict()

    assert report["clipCount"] == 4
    assert report["flaggedCount"] == 2
    assert [(s["sceneIndex"], s["clipIndex"]) for s in report["samples"]] == [(0, 1), (1, 0)]
    assert report["samples"][0]["match"] == "opening hook"


def test_samples_are_capped_and_truncated():
    long_leak = "오프닝 " + "가" * 500
    scenes = [{"clips": [{"action": long_leak}] * (MAX_SAMPLES + 3)}]

    report = lint_structural_references(scenes)

    assert report.flagged_count == MAX_SAMPLES + 3
    assert len(report.samples) == MAX_SAMPLES
    assert len(report.samples[0].action) == 160


def test_callback_change_is_not_linted():
    scenes = [{"clips": [{"action": CLEAN[6], "callback": {"kind": "echo", "change": "오프닝의 충격적 과거"}}]}]

    assert lint_structural_references(scenes).flagged_count == 0


def test_malformed_input_does_not_raise():
    assert lint_structural_references(None).clip_count == 0
    assert lint_structural_references(["x", {"clips": "y"}, {"clips": [None, {"action": 3}]}]).to_dict() == {
        "flaggedCount": 0,
        "clipCount": 1,
        "samples": [],
    }


def test_handler_wrapper_fails_open(monkeypatch):
    def boom(_):
        raise RuntimeError("lint exploded")

    monkeypatch.setattr(handler, "lint_structural_references", boom)

    assert handler._lint_actions("job-1", [{"clips": [{"action": LEAKS[0]}]}]) is None


def test_handler_wrapper_returns_persistable_dict():
    out = handler._lint_actions("job-1", [{"clips": [{"action": LEAKS[0]}, {"action": CLEAN[0]}]}])

    assert out == {
        "flaggedCount": 1,
        "clipCount": 2,
        "samples": [{"sceneIndex": 0, "clipIndex": 0, "match": "오프닝", "action": LEAKS[0][:160]}],
    }
