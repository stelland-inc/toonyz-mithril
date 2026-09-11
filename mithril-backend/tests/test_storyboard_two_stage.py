"""Tests for the Storyboard two-stage split (#613 / #618).

Stage 1 (creative) emits every clip field EXCEPT the four attention-cut variants
(imagePromptA-D) and their angle picks (backgroundIdA-D); Stage 2 (derive) fills
those in from Stage-1 output. Covered here:

- Schema stripping: STORYBOARD_CREATIVE_SCHEMA / SLOT_CLIP_CREATIVE_SCHEMA drop
  exactly the 8 derived fields and leave everything else intact; the source
  schemas are not mutated (deep copy).
- CLIP_DERIVE_SCHEMA shape: top-level ARRAY with the 10 required keys.
- _derive_clip_variants merge-by-index, blank-value fallback, per-clip degrade
  on a missing entry, full degrade when the derive call keeps failing, and the
  empty-clips short circuit.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.prompts.storyboard_derive import CLIP_DERIVE_SCHEMA, build_derive_prompt
from app.providers.llm import Usage
from app.workers.handlers import storyboard_generation as sg
from app.workers.handlers.storyboard_generation import (
    _DERIVED_CLIP_FIELDS,
    SLOT_CLIP_CREATIVE_SCHEMA,
    SLOT_CLIP_SCHEMA,
    STORYBOARD_CREATIVE_SCHEMA,
    STORYBOARD_RESPONSE_SCHEMA,
    _derive_clip_variants,
)

DERIVED = (
    "imagePromptA", "imagePromptB", "imagePromptC", "imagePromptD",
    "backgroundIdA", "backgroundIdB", "backgroundIdC", "backgroundIdD",
)


# ---------------------------------------------------------------------------
# Schema stripping
# ---------------------------------------------------------------------------

def test_derived_fields_constant_is_the_eight_cut_fields():
    assert set(_DERIVED_CLIP_FIELDS) == set(DERIVED)
    assert len(_DERIVED_CLIP_FIELDS) == 8


def _clip_schema(schema):
    return schema["properties"]["scenes"]["items"]["properties"]["clips"]["items"]


def test_creative_schema_drops_exactly_the_eight_derived_fields():
    orig = _clip_schema(STORYBOARD_RESPONSE_SCHEMA)
    creative = _clip_schema(STORYBOARD_CREATIVE_SCHEMA)

    # Derived fields gone from both properties and required.
    for field in DERIVED:
        assert field not in creative["properties"]
        assert field not in creative["required"]

    # Everything else is preserved verbatim.
    assert set(creative["properties"]) == set(orig["properties"]) - set(DERIVED)
    assert set(creative["required"]) == set(orig["required"]) - set(DERIVED)


def test_creative_schema_keeps_the_primary_field():
    creative = _clip_schema(STORYBOARD_CREATIVE_SCHEMA)
    assert "imagePrompt" in creative["properties"]
    assert "imagePrompt" in creative["required"]


def test_strip_does_not_mutate_the_source_schema():
    orig = _clip_schema(STORYBOARD_RESPONSE_SCHEMA)
    # Source still has all four derived fields — deep copy, not in-place.
    for field in DERIVED:
        assert field in orig["properties"]
        assert field in orig["required"]


def test_slot_creative_schema_drops_exactly_the_eight_derived_fields():
    for field in DERIVED:
        assert field not in SLOT_CLIP_CREATIVE_SCHEMA["properties"]
        assert field not in SLOT_CLIP_CREATIVE_SCHEMA["required"]
    # Source slot schema untouched.
    for field in DERIVED:
        assert field in SLOT_CLIP_SCHEMA["properties"]
        assert field in SLOT_CLIP_SCHEMA["required"]
    # Non-derived fields preserved.
    assert set(SLOT_CLIP_CREATIVE_SCHEMA["properties"]) == (
        set(SLOT_CLIP_SCHEMA["properties"]) - set(DERIVED)
    )


# ---------------------------------------------------------------------------
# CLIP_DERIVE_SCHEMA shape
# ---------------------------------------------------------------------------

def test_clip_derive_schema_is_top_level_array_with_ten_required_keys():
    assert CLIP_DERIVE_SCHEMA["type"] == "ARRAY"
    item = CLIP_DERIVE_SCHEMA["items"]
    assert item["type"] == "OBJECT"
    expected = {"sceneIndex", "clipIndex", *DERIVED}
    assert set(item["required"]) == expected
    assert set(item["properties"]) == expected


def test_build_derive_prompt_includes_each_clip_position():
    digest = [
        {"sceneIndex": 0, "clipIndex": 0, "imagePrompt": "a knife on a table"},
        {"sceneIndex": 1, "clipIndex": 2, "imagePrompt": "a face in shadow"},
    ]
    prompt = build_derive_prompt(digest)
    assert "scene 0, clip 0" in prompt
    assert "scene 1, clip 2" in prompt
    assert "a knife on a table" in prompt


# ---------------------------------------------------------------------------
# _derive_clip_variants — merge / degrade
# ---------------------------------------------------------------------------

def _result_two_clips():
    return {
        "scenes": [
            {
                "sceneTitle": "s0",
                "clips": [
                    {"imagePrompt": "IP-0", "backgroundId": "1-1"},
                    {"imagePrompt": "IP-1", "backgroundId": "2-1"},
                ],
            }
        ]
    }


def _fake_job():
    job = MagicMock()
    job.id = "job-test"
    job.character_appearances = None
    job.llm_provider = None
    return job


def _patch_provider(derived_list, *, raises=False):
    """Return a MagicMock provider whose generate_structured yields derived_list
    (or always raises when raises=True)."""
    provider = MagicMock()
    if raises:
        provider.generate_structured = AsyncMock(side_effect=RuntimeError("boom"))
    else:
        provider.generate_structured = AsyncMock(
            return_value=(derived_list, Usage(10, 20, 30))
        )
    return provider


@pytest.mark.asyncio
async def test_merge_maps_derived_values_by_index():
    result = _result_two_clips()
    derived = [
        {
            "sceneIndex": 0, "clipIndex": 0,
            "imagePromptA": "A0", "imagePromptB": "B0",
            "imagePromptC": "C0", "imagePromptD": "D0",
            "backgroundIdA": "1-3", "backgroundIdB": "1-2",
            "backgroundIdC": "1-1", "backgroundIdD": "1-6",
        },
        {
            "sceneIndex": 0, "clipIndex": 1,
            "imagePromptA": "A1", "imagePromptB": "B1",
            "imagePromptC": "C1", "imagePromptD": "D1",
            "backgroundIdA": "2-3", "backgroundIdB": "2-2",
            "backgroundIdC": "2-1", "backgroundIdD": "2-6",
        },
    ]
    provider = _patch_provider(derived)
    with patch.object(sg, "get_llm_provider", return_value=provider), \
         patch.object(sg, "format_character_appearances_block", return_value=""):
        usage = await _derive_clip_variants(result, _fake_job(), "key")

    clip0 = result["scenes"][0]["clips"][0]
    clip1 = result["scenes"][0]["clips"][1]
    assert clip0["imagePromptA"] == "A0" and clip0["backgroundIdD"] == "1-6"
    assert clip1["imagePromptC"] == "C1" and clip1["backgroundIdA"] == "2-3"
    assert usage.output_tokens == 20


@pytest.mark.asyncio
async def test_blank_derived_value_falls_back_to_primary():
    result = _result_two_clips()
    derived = [
        {
            "sceneIndex": 0, "clipIndex": 0,
            "imagePromptA": "", "imagePromptB": "B0",
            "imagePromptC": "C0", "imagePromptD": "D0",
            "backgroundIdA": "", "backgroundIdB": "1-2",
            "backgroundIdC": "1-1", "backgroundIdD": "1-6",
        },
        {
            "sceneIndex": 0, "clipIndex": 1,
            "imagePromptA": "A1", "imagePromptB": "B1",
            "imagePromptC": "C1", "imagePromptD": "D1",
            "backgroundIdA": "2-3", "backgroundIdB": "2-2",
            "backgroundIdC": "2-1", "backgroundIdD": "2-6",
        },
    ]
    provider = _patch_provider(derived)
    with patch.object(sg, "get_llm_provider", return_value=provider), \
         patch.object(sg, "format_character_appearances_block", return_value=""):
        await _derive_clip_variants(result, _fake_job(), "key")

    clip0 = result["scenes"][0]["clips"][0]
    # Blank A fields fall back to the primary imagePrompt / backgroundId.
    assert clip0["imagePromptA"] == "IP-0"
    assert clip0["backgroundIdA"] == "1-1"
    # Non-blank fields keep the derived value.
    assert clip0["imagePromptB"] == "B0"


@pytest.mark.asyncio
async def test_missing_entry_degrades_only_that_clip():
    result = _result_two_clips()
    # Derive returns an entry for clip 0 only.
    derived = [
        {
            "sceneIndex": 0, "clipIndex": 0,
            "imagePromptA": "A0", "imagePromptB": "B0",
            "imagePromptC": "C0", "imagePromptD": "D0",
            "backgroundIdA": "1-3", "backgroundIdB": "1-2",
            "backgroundIdC": "1-1", "backgroundIdD": "1-6",
        },
    ]
    provider = _patch_provider(derived)
    with patch.object(sg, "get_llm_provider", return_value=provider), \
         patch.object(sg, "format_character_appearances_block", return_value=""):
        await _derive_clip_variants(result, _fake_job(), "key")

    clip0 = result["scenes"][0]["clips"][0]
    clip1 = result["scenes"][0]["clips"][1]
    assert clip0["imagePromptA"] == "A0"
    # clip1 had no derived entry -> degrade to primary for all four.
    for letter in ("A", "B", "C", "D"):
        assert clip1[f"imagePrompt{letter}"] == "IP-1"
        assert clip1[f"backgroundId{letter}"] == "2-1"


@pytest.mark.asyncio
async def test_persistent_failure_degrades_all_clips_and_returns_zero_usage():
    result = _result_two_clips()
    provider = _patch_provider(None, raises=True)
    with patch.object(sg, "get_llm_provider", return_value=provider), \
         patch.object(sg, "format_character_appearances_block", return_value=""):
        usage = await _derive_clip_variants(result, _fake_job(), "key")

    # Retried twice, then gave up.
    assert provider.generate_structured.await_count == 2
    assert usage == Usage(0, 0, 0)
    for clip in result["scenes"][0]["clips"]:
        primary_ip = clip["imagePrompt"]
        primary_bg = clip["backgroundId"]
        for letter in ("A", "B", "C", "D"):
            assert clip[f"imagePrompt{letter}"] == primary_ip
            assert clip[f"backgroundId{letter}"] == primary_bg


@pytest.mark.asyncio
async def test_no_clips_short_circuits_without_calling_provider():
    result = {"scenes": []}
    provider = _patch_provider([])
    with patch.object(sg, "get_llm_provider", return_value=provider), \
         patch.object(sg, "format_character_appearances_block", return_value=""):
        usage = await _derive_clip_variants(result, _fake_job(), "key")

    assert usage == Usage(0, 0, 0)
    provider.generate_structured.assert_not_awaited()
