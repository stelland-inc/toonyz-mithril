"""CD-110: 05 is told STAGING's camera size and angle per shot (``shot_facts[].framing``), behind CD-109's switch.

The 12-09 demo's 05 named another shot size or angle than STAGING in 3 of 12 frames. With CD-109 on, the gate after 05
stops such a storyboard, but 05 never saw the camera's size or angle, so a new 05 call could only guess again. Now the
framing goes into 05's facts with a prompt block that says to use it. Off (the switch, or no facts), nothing changes.
"""
from __future__ import annotations

import copy

import pytest

from app.core import rc3_step45_consistency as gate
from app.prompts import rc3_shot_facts as facts_prompts
from tests.test_cd109_step4_gate import _cam, _doc, _facts, _job, _run


@pytest.fixture
def registered(monkeypatch):
    from app.core import rc3_scene_graph as sg
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()


# --- framing(): pure ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("size", "said"), [
    ("ECU", "ECU (extreme close-up)"), ("CU", "CU (close-up)"), ("MCU", "MCU (medium close-up)"),
    ("MS", "MS (medium shot)"), ("MLS", "MLS (medium long (medium full) shot)"), ("WS", "WS (wide shot)"),
    ("EWS", "EWS (wide shot)")])
def test_each_staging_size_is_said_with_its_name(size, said):
    doc = _doc(("S1", _cam(size=size), {}))
    (out,) = gate.framing(doc, [_facts("S1")])
    assert out["framing"] == {"size": said, "angle": "eye level"}


@pytest.mark.parametrize(("angle", "said"), [
    ("top", "bird's-eye (top-down)"), ("high", "high angle"), ("eye", "eye level"), ("low", "low angle"),
    ("pov", "point of view (POV)")])
def test_each_staging_angle_is_said_by_name(angle, said):
    doc = _doc(("S1", _cam(angle=angle), {}))
    (out,) = gate.framing(doc, [_facts("S1")])
    assert out["framing"] == {"size": "MS (medium shot)", "angle": said}


def test_an_unknown_size_or_angle_is_left_out_and_neither_gives_no_framing():
    doc = _doc(("S1", _cam(size="XYZ"), {}), ("S2", _cam(angle="dutch"), {}), ("S3", _cam(size=None, angle=None), {}))
    a, b, c = gate.framing(doc, [_facts("S1"), _facts("S2"), _facts("S3")])
    assert a["framing"] == {"angle": "eye level"}
    assert b["framing"] == {"size": "MS (medium shot)"}
    assert "framing" not in c


def test_a_shot_with_no_staged_shot_or_no_camera_is_copied_unchanged():
    doc = _doc(("S1", None, {}))
    facts = [_facts("S1"), _facts("S9")]
    assert gate.framing(doc, facts) == facts
    assert gate.framing(None, facts) == facts and gate.framing({}, facts) == facts


def test_the_input_is_never_changed_and_each_entry_is_a_copy():
    doc = _doc(("S1", _cam(), {}))
    facts = [_facts("S1"), "not a dict"]
    before = copy.deepcopy(facts)
    out = gate.framing(doc, facts)
    assert facts == before
    assert out[0] is not facts[0] and out[0]["start_frame"] is not facts[0]["start_frame"]
    assert out[1] == "not a dict"
    assert gate.framing(doc, None) == [] and gate.framing(doc, []) == []


def test_each_shot_reads_its_own_staged_camera():
    doc = _doc(("S1", _cam(size="CU", angle="low"), {}), ("S2", _cam(size="WS", angle="high"), {}))
    a, b = gate.framing(doc, [_facts("S1"), _facts("S2")])
    assert a["framing"] == {"size": "CU (close-up)", "angle": "low angle"}
    assert b["framing"] == {"size": "WS (wide shot)", "angle": "high angle"}


# --- the prompt variants --------------------------------------------------------------------------------------------


def test_every_storyboard_facts_template_has_one_framing_variant_with_the_block_last():
    assert set(facts_prompts.STORYBOARD_FRAMING_PROMPTS) == set(
        t.id for t in facts_prompts.STORYBOARD_FACTS_PROMPTS.values())
    for facts in facts_prompts.STORYBOARD_FACTS_PROMPTS.values():
        framed = facts_prompts.storyboard_framing(facts)
        assert framed.id == f"{facts.id}_framing"
        assert framed.version == f"{facts.version}.{facts_prompts.FRAMING_VERSION}"
        assert framed.render() == facts.render() + "\n\n" + facts_prompts.RC3_STORYBOARD_FRAMING_RULES
        assert framed.content_hash != facts.content_hash
    assert facts_prompts.FRAMING_VERSION == "framing-v1"
    block = facts_prompts.RC3_STORYBOARD_FRAMING_RULES
    assert block.split("\n")[1].startswith("- shot_facts의 framing은 STAGING이 정한") and len(block.split("\n")) == 4
    assert block.startswith("## 샷의 프레이밍 (shot_facts의 framing)")
    assert "size는 샷 크기, angle은 카메라 각도" in block and "Dutch angle" in block
    assert "framing이 없는 샷은 지금처럼 쓴다" in block


def test_a_template_that_is_not_a_storyboard_facts_template_has_no_framing_variant():
    base = next(iter(facts_prompts.VIDEO_FACTS_PROMPTS.values()))
    with pytest.raises(KeyError):
        facts_prompts.storyboard_framing(base)


def test_the_framing_variants_are_registered_and_locked():
    import json
    from pathlib import Path

    from app.prompts.registry import ALL_PROMPT_TEMPLATES

    ids = {t.id for t in ALL_PROMPT_TEMPLATES}
    lock = json.loads((Path(__file__).resolve().parents[1] / "prompts.lock.json").read_text())
    for framed in facts_prompts.STORYBOARD_FRAMING_PROMPTS.values():
        assert framed.id in ids
        assert lock[framed.id] == {"hash": framed.content_hash, "version": framed.version}


# --- the storyboard job ---------------------------------------------------------------------------------------------


def _templates(monkeypatch):
    from app.workers.handlers import rc3_storyboard_generation as handler

    seen: list[str] = []
    inner = handler.call_stage

    async def spy(recorder, **kwargs):
        seen.append(kwargs["template"].id)
        return await inner(recorder, **kwargs)

    monkeypatch.setattr(handler, "call_stage", spy)
    return seen


@pytest.mark.asyncio
async def test_switch_on_05_gets_the_framing_variant_and_each_shot_s_staged_camera(monkeypatch, registered):
    state = _job(monkeypatch, True)
    templates = _templates(monkeypatch)
    await _run()
    (template,) = templates
    assert template.endswith("_facts_framing")
    (sent,) = state.sent
    doc = state.runs.direction
    framed = sent["payload"]["shot_facts"]
    assert [f["shot_id"] for f in framed] == state.shot_ids
    for entry in framed:
        staged = gate._staging_shot(doc, entry["shot_id"])
        camera = staged[1]["camera"]
        assert entry["framing"]["size"].startswith(camera["size"] + " (")
        assert entry["framing"]["angle"] == gate.ANGLE_NAMES[gate.STAGING_ANGLE[camera["angle"]]]


@pytest.mark.asyncio
async def test_switch_off_05_gets_the_plain_facts_variant_and_no_framing(monkeypatch, registered):
    state = _job(monkeypatch, False)
    templates = _templates(monkeypatch)
    await _run()
    (template,) = templates
    assert template.endswith("_facts") and not template.endswith("_framing")
    (sent,) = state.sent
    assert sent["payload"]["shot_facts"] and all("framing" not in f for f in sent["payload"]["shot_facts"])


@pytest.mark.asyncio
async def test_the_gate_before_05_reads_the_facts_without_framing(monkeypatch, registered):
    from app.workers.handlers import rc3_storyboard_generation as handler

    seen: list[list[dict]] = []
    real = gate.before_storyboard

    def spy(direction_doc, facts):
        seen.append(copy.deepcopy(facts))
        return real(direction_doc, facts)

    state = _job(monkeypatch, True)
    monkeypatch.setattr(handler.rc3_step45_consistency, "before_storyboard", spy)
    await _run()
    (facts,) = seen
    assert facts and all("framing" not in f for f in facts)
    assert all("framing" in f for f in state.sent[0]["payload"]["shot_facts"])


@pytest.mark.asyncio
async def test_a_gate_stop_before_05_sends_nothing_framed(monkeypatch, registered):
    state = _job(monkeypatch, True, entry_states={"S03_SH07": "The front door is shut tight."})
    templates = _templates(monkeypatch)
    result = await _run()
    assert state.sent == [] and templates == []
    assert result["check_errors"] == [gate.DIRECTION_DOOR_STATE]
