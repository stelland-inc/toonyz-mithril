import json
from pathlib import Path

import pytest

from app.core.video_prompt import assemble_video_prompts

_FIXTURE = Path(__file__).parent / "fixtures" / "video_prompt_parity.json"
_CASES = json.loads(_FIXTURE.read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", _CASES, ids=[c["name"] for c in _CASES])
def test_matches_ts_assembler_byte_for_byte(case):
    """Golden strings come from `assembleSeedanceVariantPrompt` (see the TS parity test)."""
    assert assemble_video_prompts(case["doc"]) == case["expected"]


def test_fixture_covers_both_formats():
    assert {c["expected"]["format"] for c in _CASES} == {"beat", "legacy"}


def test_beat_shares_one_prompt_across_variants():
    out = assemble_video_prompts(
        {"beats": [{"t": 0, "action": "a"}, {"t": 1, "action": "b"}], "staticDescription": "Hall"}
    )
    assert out["format"] == "beat"
    assert out["A"] == out["B"] == out["C"] == out["D"]
    assert out["A"].startswith("Hall, one continuous shot.\na\nb\n")
    assert out["A"].endswith("Avoid: cuts, camera shake, flickering light")


def test_empty_beats_is_legacy():
    assert assemble_video_prompts({"beats": [], "styleMood": "s"})["format"] == "legacy"


def test_legacy_variant_falls_back_to_untrimmed_merge():
    out = assemble_video_prompts(
        {
            "styleMood": "s",
            "staticDescription": "st",
            "dynamicDescriptionA": "a ",
            "dynamicDescriptionB": "  ",
        }
    )
    assert out["A"] == "Style & Mood: s Dynamic Description: a Static Description: st"
    assert out["B"] == "Style & Mood: s Dynamic Description: a     Static Description: st"


def test_stamp_writes_prompts_version_and_job_id_on_the_doc():
    from app.core.video_prompt import stamp_video_prompts

    doc = {"styleMood": "s", "staticDescription": "st", "dynamicDescriptionA": "a"}
    prompts = stamp_video_prompts(doc, version="v7", job_id="job-1")
    assert doc["videoPrompts"] is prompts
    assert doc["videoPrompts"] == assemble_video_prompts(doc)
    assert (doc["videoPromptVersion"], doc["jobId"]) == ("v7", "job-1")


def test_handler_stamps_through_the_assembler_and_writes_the_same_text():
    src = (Path(__file__).parent.parent / "app/workers/handlers/direction_analysis_generation.py").read_text(
        encoding="utf-8"
    )
    for v in "ABCD":
        assert f'video_prompt_{v.lower()}=prompts["{v}"]' in src
    assert "ACTIVE_DIRECTION_ANALYSIS_VIDEO_PROMPT.version, job_id=job_id" in src
