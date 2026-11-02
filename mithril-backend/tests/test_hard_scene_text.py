"""#971 R5: the backend hashes the same text the browser submits.

The fixture is shared with `hardSceneLookup.test.ts`; both sides must agree on text and hash.
"""

import json
from pathlib import Path

import pytest

from app.core.hard_scene import effective_da_text, effective_texts, evidence_segments, normalize, text_hash

FIXTURE = Path(__file__).parent / "fixtures" / "hard_scene_effective_prompt.json"
CASES = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_effective_text_matches_fixture(case):
    text = effective_da_text(case["da"], case["variant"])
    assert text == case["text"]
    assert normalize(text) == case["normalized"]
    assert text_hash(text) == case["hash"]
    assert [list(s) for s in evidence_segments(case["normalized"])] == case["segments"]


def test_normalize_is_nfc_lf_and_trimmed():
    assert normalize("  a\r\nb\rc \n") == "a\nb\nc"
    assert normalize("한") == "한"


def test_hash_ignores_line_endings_and_surrounding_space():
    assert text_hash("a\r\nb ") == text_hash("a\nb")
    assert text_hash("a") != text_hash("b")


def test_beat_clip_gives_one_text_and_legacy_up_to_four():
    beats = {"staticDescription": "A hall", "beats": [{"t": 0, "action": "a b"}, {"t": 2, "action": "c d"}]}
    assert len(effective_texts(beats)) == 1
    legacy = {k: v for k, v in zip(
        ("dynamicDescriptionA", "dynamicDescriptionB", "dynamicDescriptionC", "dynamicDescriptionD"),
        ("pan", "tilt", "zoom", "hold"))}
    legacy.update(styleMood="x", staticDescription="y")
    assert len(effective_texts(legacy)) == 4
    # No per-variant fields: all four variants fall back to the same merged text.
    assert len(effective_texts({"styleMood": "x", "staticDescription": "y"})) == 1


def test_unknown_variant_is_rejected():
    with pytest.raises(ValueError):
        effective_da_text({}, "E")


def test_segments_exclude_camera_light_style_audio_avoid_in_beat_format():
    text = effective_da_text(CASES[0]["da"], "A")
    body = normalize(text)
    (start, end), = evidence_segments(body)
    assert "Joon catches her wrist." in body[start:end]
    for tail in ("Camera:", "Light:", "Style:", "Audio:", "Avoid:"):
        assert tail not in body[start:end]


def test_segments_for_unrecognised_text_are_empty():
    assert evidence_segments("just some free text") == []
