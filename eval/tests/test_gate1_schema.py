"""Gate 1 schema + alignment tests.

Covers:
- flatten_adaptation output shape and field inclusion
- flatten_adaptation omits None optional fields
- make_model_run scene count and field values
- compute_coverage coverage_ratio invariants
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from eval.gates.gate1.schema import (
    AdaptedClip,
    AdaptedScene,
    ModelRun,
    RagReference,
    StoryAdaptationDocument,
    flatten_adaptation,
    make_model_run,
)
from eval.gates.gate1.align import align_scene_to_source, compute_coverage


# ---------------------------------------------------------------------------
# Fixture
# ---------------------------------------------------------------------------


def make_fixture_doc() -> StoryAdaptationDocument:
    clip_a1 = AdaptedClip(
        clipIndex=0,
        action="The hero sprints through the burning corridor",
        dialogue="We have to keep moving!",
        internalThought="If I stop now, everyone dies",
        emotionalBeat="desperate urgency",
        charactersFeatured=["Kai"],
        characterEmotions={"Kai": "fear"},
        focusCharacter="Kai",
        shotType="tracking shot",
        cameraMovement="follow",
        transitionOut="cut",
        colorPalette=["amber", "charcoal"],
        lightingMood="harsh backlight",
        atmosphere="chaotic",
        estimatedDurationSeconds=3.5,
    )
    clip_a2 = AdaptedClip(
        clipIndex=1,
        action="Kai dives behind a collapsed pillar",
        emotionalBeat="brief relief",
        charactersFeatured=["Kai"],
        characterEmotions={"Kai": "relief"},
        shotType="low angle",
        cameraMovement="static",
        transitionOut="smash cut",
        colorPalette=["amber", "grey"],
        lightingMood="flickering",
        atmosphere="tense",
        estimatedDurationSeconds=2.0,
    )
    scene_a = AdaptedScene(
        sceneTitle="Escape Through the Burning Tower",
        narrativeBeat="Kai discovers the exit is blocked — the only way is up",
        hookType="escalation",
        adaptationAction="keep",
        scenePurpose="danger",
        clips=[clip_a1, clip_a2],
        charactersFeatured=["Kai"],
    )

    clip_b1 = AdaptedClip(
        clipIndex=0,
        action="Elder Mara steps forward from the shadows",
        dialogue="You were never meant to survive this.",
        emotionalBeat="chilling revelation",
        charactersFeatured=["Mara", "Kai"],
        characterEmotions={"Mara": "cold", "Kai": "shock"},
        shotType="close-up",
        cameraMovement="slow push",
        transitionOut="cut",
        colorPalette=["indigo", "black"],
        lightingMood="single candle",
        atmosphere="ominous",
        estimatedDurationSeconds=4.0,
    )
    clip_b2 = AdaptedClip(
        clipIndex=1,
        action="Kai stumbles backwards, eyes wide",
        internalThought="She knew all along",
        emotionalBeat="shattering disbelief",
        charactersFeatured=["Kai"],
        characterEmotions={"Kai": "betrayed"},
        shotType="over-the-shoulder",
        cameraMovement="static",
        transitionOut="fade to black",
        colorPalette=["indigo", "silver"],
        lightingMood="dim",
        atmosphere="devastated",
        estimatedDurationSeconds=3.0,
    )
    scene_b = AdaptedScene(
        sceneTitle="Mara's Betrayal Revealed",
        narrativeBeat="The mentor is exposed as the architect of the trap",
        hookType="reveal",
        adaptationAction="visualize",
        scenePurpose="betrayal",
        clips=[clip_b1, clip_b2],
        charactersFeatured=["Mara", "Kai"],
    )

    return StoryAdaptationDocument(
        projectId="IP_TEST_001",
        partIndex=0,
        adaptedScenes=[scene_a, scene_b],
        genre="action",
        adaptationNotes="Compressed two source chapters into a single escalation-reveal pair.",
        estimatedTotalDuration="25s",
        characterSummary=["Kai — protagonist", "Mara — elder mentor turned antagonist"],
        ragSkipped=False,
    )


# ---------------------------------------------------------------------------
# flatten_adaptation — shape
# ---------------------------------------------------------------------------


def test_flatten_returns_one_per_scene() -> None:
    doc = make_fixture_doc()
    result = flatten_adaptation(doc)
    assert len(result) == 2


def test_flatten_is_list_of_strings() -> None:
    doc = make_fixture_doc()
    result = flatten_adaptation(doc)
    assert all(isinstance(s, str) for s in result)


# ---------------------------------------------------------------------------
# flatten_adaptation — field inclusion
# ---------------------------------------------------------------------------


def test_flatten_includes_all_fields() -> None:
    doc = make_fixture_doc()
    flat = flatten_adaptation(doc)
    scene0 = flat[0]

    clip = doc.adaptedScenes[0].clips[0]
    assert clip.action in scene0
    assert clip.dialogue in scene0
    assert clip.internalThought in scene0
    assert clip.emotionalBeat in scene0
    assert doc.adaptedScenes[0].narrativeBeat in scene0


# ---------------------------------------------------------------------------
# flatten_adaptation — optional fields omitted when None
# ---------------------------------------------------------------------------


def test_flatten_omits_missing_optional() -> None:
    doc = make_fixture_doc()
    flat = flatten_adaptation(doc)
    # clip_a2 has no dialogue or internalThought
    scene0 = flat[0]
    # "None" must not appear as a literal token
    assert "None" not in scene0
    assert "| None" not in scene0


def test_flatten_no_empty_pipe_segments() -> None:
    doc = make_fixture_doc()
    for text in flatten_adaptation(doc):
        assert " |  |" not in text
        assert "| |" not in text


# ---------------------------------------------------------------------------
# make_model_run — scene count + field values
# ---------------------------------------------------------------------------


def test_make_model_run_scene_count() -> None:
    doc = make_fixture_doc()
    run = make_model_run(
        doc,
        run_id="rag_on_abc123",
        config="rag_on",
        model="gemini-2.5-pro",
        git_sha="deadbeef",
    )
    assert len(run.scenes) == 2


def test_model_run_fields() -> None:
    doc = make_fixture_doc()
    ts = datetime(2026, 6, 18, 12, 0, 0, tzinfo=timezone.utc)
    run = make_model_run(
        doc,
        run_id="rag_on_abc123",
        config="rag_on",
        model="gemini-2.5-pro",
        git_sha="deadbeef",
        captured_at=ts,
    )
    assert run.config == "rag_on"
    assert run.genre == doc.genre
    assert run.project_id == doc.projectId
    assert run.part_index == doc.partIndex
    assert run.rag_skipped == doc.ragSkipped
    assert run.captured_at == ts
    assert run.model == "gemini-2.5-pro"
    assert run.git_sha == "deadbeef"


def test_model_run_scene_titles_preserved() -> None:
    doc = make_fixture_doc()
    run = make_model_run(
        doc,
        run_id="control_xyz",
        config="control",
        model="gemini-2.5-pro",
        git_sha="cafebabe",
    )
    titles = [s.sceneTitle for s in run.scenes]
    assert titles[0] == "Escape Through the Burning Tower"
    assert titles[1] == "Mara's Betrayal Revealed"


def test_model_run_scene_clip_count() -> None:
    doc = make_fixture_doc()
    run = make_model_run(
        doc,
        run_id="rag_on_abc123",
        config="rag_on",
        model="gemini-2.5-pro",
        git_sha="deadbeef",
    )
    assert run.scenes[0].clipCount == 2
    assert run.scenes[1].clipCount == 2


# ---------------------------------------------------------------------------
# compute_coverage — coverage invariants
# ---------------------------------------------------------------------------


def test_align_coverage_all_covered() -> None:
    doc = make_fixture_doc()
    run = make_model_run(
        doc,
        run_id="rag_on_abc123",
        config="rag_on",
        model="gemini-2.5-pro",
        git_sha="deadbeef",
    )
    gold_beats = [
        "Kai escapes through a burning building with urgency",
        "Mara reveals she is the betrayer and Kai is shocked",
    ]
    result = compute_coverage(run.scenes, gold_beats)
    assert result["coverage_ratio"] <= 1.0
    assert result["total_gold_beats"] == 2
    assert result["covered"] + result["omitted"] == result["total_gold_beats"]


def test_align_coverage_empty_gold_beats() -> None:
    doc = make_fixture_doc()
    run = make_model_run(
        doc,
        run_id="rag_on_abc123",
        config="rag_on",
        model="gemini-2.5-pro",
        git_sha="deadbeef",
    )
    result = compute_coverage(run.scenes, [])
    assert result["coverage_ratio"] == 0.0
    assert result["total_gold_beats"] == 0
    assert result["covered"] == 0


def test_align_coverage_alignment_map_length() -> None:
    doc = make_fixture_doc()
    run = make_model_run(
        doc,
        run_id="rag_on_abc123",
        config="rag_on",
        model="gemini-2.5-pro",
        git_sha="deadbeef",
    )
    gold_beats = ["A hero runs", "A villain speaks"]
    result = compute_coverage(run.scenes, gold_beats)
    # one entry per scene
    assert len(result["alignment_map"]) == len(run.scenes)


# ---------------------------------------------------------------------------
# align_scene_to_source — faithfulness direction
# ---------------------------------------------------------------------------


def test_align_scene_to_source_returns_correct_index() -> None:
    source_chunks = [
        "The prince studies ancient maps in the royal library",
        "Kai sprints through a burning corridor desperate to escape",
        "Mara stands in the shadows and reveals her betrayal",
    ]
    # Scene title shares tokens with chunk at index 1
    idx = align_scene_to_source("Burning Corridor Escape", source_chunks)
    assert idx == 1


def test_align_scene_to_source_returns_none_when_no_overlap() -> None:
    source_chunks = [
        "The merchant counts gold coins by candlelight",
        "A crow lands on the windowsill and watches silently",
    ]
    # Title shares no tokens with either chunk
    idx = align_scene_to_source("xkzqjw frobulate zyzyx", source_chunks)
    assert idx is None
