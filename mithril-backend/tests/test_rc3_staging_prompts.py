"""Batch 3, spec S3: the STAGING block reaches the frame and clip prompts, never the stored prompt."""

import pytest

from app.workers.handlers import rc3_clip_generation as clip_handler
from app.workers.handlers import rc3_frame_generation as frame_handler
from tests import test_rc3_clip_handler as clip_tests
from tests.test_rc3_frame_handler import env  # noqa: F401
from tests.test_rc3_staging import staging_reply


def _with_graph(doc, shot_ids=("SH1",), digest="dd"):
    doc.update(
        {
            "directionDigest": digest,
            "sceneGraphDigest": "dd",
            "sceneGraphs": {"SC1": {"graph": staging_reply("SC1", shot_ids), "violations": [], "error": None}},
        }
    )


@pytest.mark.asyncio
async def test_frame_gets_the_block_but_keeps_the_storyboard_text_as_its_prompt(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(frame_handler.settings, "rc3_scene_graph_enabled", True)
    _with_graph(env.runs.direction)

    await frame_handler.process_rc3_frame("frame-1")

    request, _ = env.provider.requests[0]
    assert request.prompt.startswith("Start.\n\nDraw it.\n\nSTAGING (keep exactly):")
    assert "In frame: Mira in the center, in the middle ground, standing" in request.prompt
    frame = env.runs.frame
    assert frame["prompt"] == "Start.\n\nDraw it."  # frame currency compares this to the storyboard
    assert frame["stagingBlock"].startswith("STAGING")


@pytest.mark.asyncio
async def test_frame_has_no_block_when_the_graph_is_stale_or_the_gate_is_off(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(frame_handler.settings, "rc3_scene_graph_enabled", True)
    _with_graph(env.runs.direction, digest="edited-since")
    await frame_handler.process_rc3_frame("frame-1")
    assert env.provider.requests[-1][0].prompt == "Start.\n\nDraw it."
    assert env.runs.frame["stagingBlock"] is None

    monkeypatch.setattr(frame_handler.settings, "rc3_scene_graph_enabled", False)
    _with_graph(env.runs.direction)
    await frame_handler.process_rc3_frame("frame-1")
    assert env.provider.requests[-1][0].prompt == "Start.\n\nDraw it."


@pytest.mark.asyncio
async def test_clip_prompt_carries_the_block_before_the_one_shot_line(monkeypatch):
    state = clip_tests.env.__wrapped__(monkeypatch)
    monkeypatch.setattr(clip_handler.settings, "rc3_scene_graph_enabled", True)
    monkeypatch.setattr(clip_handler.settings, "rc3_one_framing_enabled", True)
    _with_graph(state.runs.direction, shot_ids=("SH1", "SH2", "SH3"))

    await clip_handler.process_rc3_clip("clip-SH1")

    request, _ = clip_tests.FakeSeedance.instances[-1].submits[0]
    body, _, tail = request.prompt.rpartition("\n")
    assert "\n\nSTAGING (keep exactly):\nPlace: a narrow wet alley; night, a flickering street lamp." in body
    assert tail.startswith("One continuous shot")
    clip = state.runs.clips["SH1"]
    assert clip["stagingBlock"].startswith("STAGING") and clip["sentPrompt"] == request.prompt


@pytest.mark.asyncio
async def test_clip_prompt_has_no_block_without_the_gate(monkeypatch):
    state = clip_tests.env.__wrapped__(monkeypatch)
    monkeypatch.setattr(clip_handler.settings, "rc3_scene_graph_enabled", False)
    _with_graph(state.runs.direction, shot_ids=("SH1", "SH2", "SH3"))

    await clip_handler.process_rc3_clip("clip-SH1")

    request, _ = clip_tests.FakeSeedance.instances[-1].submits[0]
    assert "STAGING" not in request.prompt and state.runs.clips["SH1"]["stagingBlock"] is None
