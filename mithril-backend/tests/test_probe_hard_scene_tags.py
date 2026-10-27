"""Tests for the pure half of #971's Phase 0 probe.

The LLM call is paid and cannot run in CI. What decides the GO/NO-GO is how a failure is
recorded (never as level 0) and how texts are deduped, so those are pinned here with a fake provider.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from app.core.errors import ContentPolicyBlockedError
from app.core.hard_scene import BLOCKED, CALL_FAILED, INVALID_RESPONSE, text_hash
from app.providers.llm.base import Usage
from scripts import probe_hard_scene_tags as probe
from scripts.probe_hard_scene_tags import ClipRef

SETTING = "A rooftop at night, one continuous shot."
BEAT_DA = {
    "staticDescription": "A rooftop at night.",
    "beats": [{"t": 0, "action": "Mina grabs Joon's wrist hard."}],
    "cameraMove": "static",
}
LEGACY_DA = {
    "narrativeAction": "Mina slaps Joon.",
    "dynamicDescriptionA": "Fast pan left.",
    "dynamicDescriptionB": "Slow push in.",
    "staticDescription": "A rooftop.",
    "styleMood": "noir",
}


class FakeProvider:
    def __init__(self, result=None, error: Exception | None = None):
        self.result, self.error, self.prompts = result, error, []

    async def generate_structured(self, model, prompt, schema, **kwargs):
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return self.result, Usage(100, 20, 120)


def _use(monkeypatch, provider: FakeProvider) -> None:
    monkeypatch.setattr("app.providers.llm.registry.get_llm_provider", lambda _id: provider)


def _ref(n: int = 0) -> ClipRef:
    return ClipRef("p1", 0, n, 0)


def test_parse_clips_file_skips_comments_and_blanks(tmp_path):
    path = tmp_path / "clips.txt"
    path.write_text("# header\n\np1, 0, 2, 3\np2,1,0,0\n", encoding="utf-8")
    assert probe.parse_clips_file(str(path)) == [ClipRef("p1", 0, 2, 3), ClipRef("p2", 1, 0, 0)]


def test_parse_clips_file_rejects_a_short_line(tmp_path):
    path = tmp_path / "clips.txt"
    path.write_text("p1,0,2\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        probe.parse_clips_file(str(path))


def test_build_items_gives_a_beat_clip_one_text():
    items = probe.build_items([(_ref(), {"directionAnalysis": BEAT_DA})])
    assert len(items) == 1
    assert items[0].refs[0][1] == ["A", "B", "C", "D"]


def test_build_items_dedupes_identical_text_across_clips():
    items = probe.build_items([(_ref(0), {"directionAnalysis": BEAT_DA}), (_ref(1), {"directionAnalysis": BEAT_DA})])
    assert len(items) == 1
    assert [ref.scene for ref, _ in items[0].refs] == [0, 1]


def test_build_items_legacy_clip_has_at_most_four_texts_and_keys_are_unique():
    items = probe.build_items([(_ref(), {"directionAnalysis": LEGACY_DA}), (_ref(1), {"directionAnalysis": BEAT_DA})])
    assert 2 <= len(items) <= 5
    assert len({i.key for i in items}) == len(items)


def test_is_nsfw():
    assert probe.is_nsfw("text-to-video-nsfw")
    assert not probe.is_nsfw("webnovel-trailer")


@pytest.mark.parametrize(
    ("exc", "reason"),
    [
        (ContentPolicyBlockedError("no"), BLOCKED),
        (RuntimeError("Response blocked by SAFETY filter"), BLOCKED),
        (RuntimeError("503 unavailable"), CALL_FAILED),
    ],
)
def test_tag_batch_failure_is_withheld_never_level_zero(monkeypatch, exc, reason):
    _use(monkeypatch, FakeProvider(error=exc))
    items = probe.build_items([(_ref(), {"directionAnalysis": BEAT_DA})])
    results, stat = asyncio.run(probe.tag_batch(items, "m", "k"))
    assessed = results[items[0].key]
    assert (assessed.status, assessed.level, assessed.withheld_reason) == ("withheld", None, reason)
    assert stat.input_tokens == 0


def test_tag_batch_valid_response_is_graded(monkeypatch):
    items = probe.build_items([(_ref(), {"directionAnalysis": BEAT_DA})])
    quote = "Mina grabs Joon's wrist hard."
    raw = {"results": [{"clip_key": items[0].key, "codes": ["A2"], "needs_review": False, "review_reasons": [],
                        "evidence": [{"code": "A2", "quote": quote}]}]}
    provider = FakeProvider(result=raw)
    _use(monkeypatch, provider)
    results, stat = asyncio.run(probe.tag_batch(items, "m", "k"))
    assert (results[items[0].key].level, results[items[0].key].codes) == (2, ["A2"])
    assert (stat.input_tokens, stat.output_tokens) == (100, 20)
    assert items[0].text.split("\n")[1] in provider.prompts[0] or quote in provider.prompts[0]


def test_tag_batch_quote_outside_the_text_is_withheld(monkeypatch):
    items = probe.build_items([(_ref(), {"directionAnalysis": BEAT_DA})])
    raw = {"results": [{"clip_key": items[0].key, "codes": ["A2"], "needs_review": False, "review_reasons": [],
                        "evidence": [{"code": "A2", "quote": "a quote the model invented"}]}]}
    _use(monkeypatch, FakeProvider(result=raw))
    results, _ = asyncio.run(probe.tag_batch(items, "m", "k"))
    assert results[items[0].key].status == "withheld"


def test_tag_batch_skipped_clip_key_is_invalid_response(monkeypatch):
    items = probe.build_items([(_ref(), {"directionAnalysis": BEAT_DA})])
    _use(monkeypatch, FakeProvider(result={"results": []}))
    results, _ = asyncio.run(probe.tag_batch(items, "m", "k"))
    assert results[items[0].key].withheld_reason == INVALID_RESPONSE


def test_export_da_carries_python_hashes_for_every_variant(tmp_path):
    path = tmp_path / "da.json"
    probe.write_export(str(path), [(_ref(), {"directionAnalysis": LEGACY_DA})])
    row = json.loads(path.read_text(encoding="utf-8"))[0]
    assert set(row["python"]) == {"A", "B", "C", "D"}
    assert row["python"]["A"] == text_hash(probe.effective_da_text(LEGACY_DA, "A"))
