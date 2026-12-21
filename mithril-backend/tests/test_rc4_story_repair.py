"""Audit G6 (2026-12-19, ``rc3_story_repair_enabled``): the story review runs before staging, and what Direction itself got
wrong goes to the editor once. At most one extra call; the editor's own rule decides whether the edit is kept."""

from __future__ import annotations

import json

import pytest

from app.core import rc4_story_reasoning_review as review
from app.workers.handlers import rc3_direction_generation as handler
from tests.test_rc4_story_reasoning_review import (  # noqa: F401 - env is a fixture
    SHOTS,
    _process,
    direction_reply,
    env,
    review_reply,
)

EDIT = "She has seen the light and only then speaks."


def _issue(**kw):
    return {"code": "KNOWLEDGE_LEAK", "severity": "critical", "refs": ["B2"], "introducedAt": "direction",
            "why": "She asks before she sees.", "fix": "Show B1 first.", "factRefs": [], **kw}


def _edited(**change):
    reply = direction_reply()
    reply["payload"]["shots"][0].update(change or {"purpose": EDIT})
    return {**reply, "review": []}


def _stages(state):
    return [c["stage"] for c in state.runs.doc["calls"]]


@pytest.fixture
def on(env, monkeypatch):  # noqa: F811
    env.runs.doc["directionEditor"] = 1
    monkeypatch.setattr(handler.settings, "rc3_story_repair_enabled", True)
    return env


@pytest.mark.parametrize(("change", "expected"), [
    ({}, "S"), ({"severity": "major"}, "S"), ({"severity": "minor"}, None), ({"introducedAt": "adaptation"}, None),
    ({"introducedAt": "unknown"}, None), ({"refs": ["B9"]}, "T"), ({"refs": ["E1"]}, "none"),
])
def test_only_what_direction_itself_got_wrong_is_repaired(change, expected):
    direction = {"shots": [{"shot_id": SHOTS[0], "primary_beat_ids": ["B1"]}, {"shot_id": "T", "primary_beat_ids": ["B9"]}]}
    found = review.repairable({"issues": [_issue(**{"refs": [SHOTS[0]], **change})]}, direction)
    shot = {"S": SHOTS[0], "T": "T", "none": None}
    assert [f["shot_id"] for f in found] == ([] if expected is None else [shot[expected]])
    assert all("She asks before she sees." in f["detail"] and "Show B1 first." in f["detail"] for f in found)


@pytest.mark.asyncio
async def test_the_issue_goes_to_the_editor_once_and_the_edit_is_kept(on):
    result = await _process(on, [direction_reply(), _edited(purpose="first edit"), review_reply([_issue()]), _edited()])
    assert result["direction_status"] == "ready"
    assert _stages(on) == ["rc3_direction", "rc3_direction_editor", review.STAGE, "rc3_direction_editor"]
    told = json.loads(on.provider.calls[3]["prompt"])
    (shot,) = on.runs.doc["direction"]["shots"]
    assert (told["code_found"][-1]["code"], told["code_found"][-1]["shot_id"]) == ("KNOWLEDGE_LEAK", shot["shot_id"])
    assert told["draft_direction"]["shots"][0]["purpose"] == "first edit"  # the edited shots, not the first draft
    doc = on.runs.doc
    assert doc["direction"]["shots"][0]["purpose"] == EDIT
    assert doc["storyRepair"]["outcome"] == "edited" and [f["code"] for f in doc["storyRepair"]["found"]] == ["KNOWLEDGE_LEAK"]
    assert doc["editorPass"]["outcome"] == "edited" and "found" not in doc["editorPass"]
    # the review is of the shots it read, so the page shows it as an older one
    assert doc[review.FIELD]["status"] == "ok" and doc[review.FIELD]["directionDigest"] != doc["directionDigest"]
    assert {k.rsplit("/", 1)[-1] for k in on.uploads} >= {"03_direction_editor.json", "03_direction_repair.json"}


@pytest.mark.asyncio
async def test_a_repair_that_breaks_a_check_or_fails_keeps_the_shots(on):
    for last in (_edited(primary_beat_ids=["NOPE"]), RuntimeError("down")):
        on.runs.doc["directionEditor"] = 1
        await _process(on, [direction_reply(), _edited(purpose="first edit"), review_reply([_issue()]), last, last, last])
        assert on.runs.doc["direction"]["shots"][0]["purpose"] == "first edit"
        assert on.runs.doc["storyRepair"]["outcome"] != "edited" and on.runs.doc["status"] == "ready"


@pytest.mark.asyncio
@pytest.mark.parametrize("issues", [[], [_issue(introducedAt="adaptation")], [_issue(severity="minor")]])
async def test_nothing_to_repair_costs_no_extra_call(on, issues):
    await _process(on, [direction_reply(), _edited(), review_reply(issues)])
    assert _stages(on) == ["rc3_direction", "rc3_direction_editor", review.STAGE]
    assert "storyRepair" not in on.runs.doc
    assert on.runs.doc[review.FIELD]["directionDigest"] == on.runs.doc["directionDigest"]


@pytest.mark.asyncio
@pytest.mark.parametrize("off", ["switch", "no_editor", "no_review"])
async def test_off_the_review_stays_at_the_end_or_is_not_made(on, monkeypatch, off):
    replies = [direction_reply(), _edited(), review_reply([_issue()])]
    if off == "switch":
        monkeypatch.setattr(handler.settings, "rc3_story_repair_enabled", False)
    elif off == "no_editor":
        on.runs.doc.pop("directionEditor")
        replies.pop(1)
    else:
        monkeypatch.setattr(handler.settings, "rc3_story_reasoning_enabled", False)
        replies.pop()
    await _process(on, replies)
    assert on.provider.replies == [] and "storyRepair" not in on.runs.doc
    assert _stages(on).count("rc3_direction_editor") == (0 if off == "no_editor" else 1)


@pytest.mark.asyncio
async def test_a_review_that_fails_repairs_nothing(on):
    await _process(on, [direction_reply(), _edited(), {"verdict": "pass"}, {"verdict": "pass"}, {"verdict": "pass"}])
    assert on.runs.doc[review.FIELD]["status"] == "failed" and "storyRepair" not in on.runs.doc
    assert on.runs.doc["status"] == "ready"
