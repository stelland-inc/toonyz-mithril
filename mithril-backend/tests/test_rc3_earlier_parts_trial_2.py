"""#1143: the second trial's script, with a fake model and made-up text. No network, no sandbox."""

import asyncio
import csv
import json
from dataclasses import replace

import pytest

from scripts import rc3_earlier_parts_trial as base
from scripts import rc3_earlier_parts_trial_2 as trial
from tests.test_rc3_earlier_parts_trial import DATA, SCRIPT, TEXTS, FakeProvider

RUN = {"brief": {"target_duration_sec": 60, "allow_voiceover": True, "genre": "other"}, "model": {"model": "gemini-2.5-pro"},
       "envConfig": DATA["env_config"]}
# As the real ones: one story is adapted from its third part, the other from its second and has no revision.
INPUTS = {"contract": {**DATA, "part_index": 2, "part_texts": TEXTS[:3]},
          "danang": {**DATA, "part_index": 1, "part_texts": TEXTS[:2], "revision": None}}


def go(out, provider, stage=1, max_usd=99.0, repeats=5):
    return asyncio.run(trial.run_stage(INPUTS, out, stage, max_usd=max_usd, repeats=repeats, provider=provider, api_key="k",
                                       say=lambda _: None))


def mark(out, name, stage, fails=None):
    """Fill in the sheet: ``fails`` is how many scripts of each arm fail the second item."""
    folder = trial.stage_dir(out, name, stage)
    key, left = json.loads((folder / "key.json").read_text("utf-8")), dict(fails or {})
    with (folder / "for_pd" / "scoring.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, ["script", *trial.ITEMS, "note"])
        writer.writeheader()
        for number, run in key.items():
            row = {"script": number, **dict.fromkeys(trial.ITEMS, "pass")}
            if left.get(run[0], 0):
                left[run[0]] -= 1
                row["the_moment_makes_sense"] = "fail"
            writer.writerow(row)


def stage_1(out, contract, danang):
    assert go(out, FakeProvider(script=SCRIPT)) is True
    mark(out, "contract", 1, {"A": contract})
    mark(out, "danang", 1, {"A": danang})


def test_the_calls_are_those_of_the_plan(tmp_path):
    assert trial.plan(INPUTS) == {"stage_1": {"scripts": 10, "calls": 20}, "stage_2": {"scripts": 20, "calls": 55}}
    first, second = FakeProvider(script=SCRIPT), FakeProvider(script=SCRIPT)
    assert go(tmp_path, first) is True and len(first.payloads) == 20
    assert not any("earlier_parts" in p for p in first.payloads)
    for name in trial.STORIES:
        mark(tmp_path, name, 1, {"A": 5})
    assert go(tmp_path, second, stage=2) is True and len(second.payloads) == 55
    for name in trial.STORIES:
        folder = trial.stage_dir(tmp_path, name, 2)
        assert len(json.loads((folder / "key.json").read_text("utf-8"))) == 15
        assert len(list((folder / "for_pd").glob("[0-9]*.md"))) == 15


def test_the_memory_arm_uses_the_earlier_records_of_a_story_without_a_revision(tmp_path):
    stage_1(tmp_path, 0, 5)
    provider = FakeProvider(script=SCRIPT)
    go(tmp_path, provider, stage=2)
    blocks = [p["earlier_parts"] for p in provider.payloads if "StoryPack" in p and p.get("earlier_parts")]
    memory = [b for b in blocks if b["mode"] == "memory"]
    assert len(memory) == 5 and all([p["basis"] for p in b["parts"]] == ["run"] for b in memory)


def test_only_a_story_with_two_failed_scripts_goes_on(tmp_path):
    stage_1(tmp_path, 1, 2)
    result = trial.score(tmp_path, 1)
    assert [(result[n]["failed"], result[n]["goes_on"]) for n in ("contract", "danang")] == [(1, False), (2, True)]
    provider = FakeProvider(script=SCRIPT)
    assert go(tmp_path, provider, stage=2) is True
    assert len(provider.payloads) == 25  # 10 scripts, and one earlier part for each of C's five
    assert not trial.stage_dir(tmp_path, "contract", 2).exists()


def test_nothing_is_paid_when_no_story_goes_on(tmp_path):
    stage_1(tmp_path, 1, 0)
    provider = FakeProvider(script=SCRIPT)
    assert go(tmp_path, provider, stage=2) is True and provider.payloads == []
    assert trial.score(tmp_path, 2)["decision"] == "stop"


def test_stage_2_needs_the_marks_of_stage_1(tmp_path):
    provider = FakeProvider(script=SCRIPT)
    with pytest.raises(SystemExit, match="finish that stage"):
        go(tmp_path, provider, stage=2)
    go(tmp_path, provider)
    with pytest.raises(SystemExit, match="write pass or fail"):
        go(tmp_path, provider, stage=2)
    assert len(provider.payloads) == 20


def test_a_blocked_run_counts_as_failed(tmp_path):
    assert go(tmp_path, FakeProvider()) is True  # 02 is blocked in every run, so there is no script to mark
    result = trial.score(tmp_path, 1)
    assert all(result[name]["failed"] == 5 and result[name]["goes_on"] for name in trial.STORIES)


def test_the_limit_counts_both_stories_and_both_stages(tmp_path):
    stage_1(tmp_path, 5, 5)
    cost = trial.spent(tmp_path)
    assert cost > 0
    provider = FakeProvider(script=SCRIPT)
    assert go(tmp_path, provider, stage=2, max_usd=cost) is False and provider.payloads == []
    # Enough for the first story's first calls only: the second story then starts none.
    assert go(tmp_path, provider, stage=2, max_usd=cost + 0.002) is False
    assert 0 < len(provider.payloads) <= 2 * base.CONCURRENCY
    assert base._spent(trial.stage_dir(tmp_path, "danang", 2) / "spent.jsonl") == 0


@pytest.mark.parametrize("contract, danang, decision", [
    ({"A": 5}, {"A": 5}, "build text"),
    ({"A": 5, "B": 5}, {"A": 5, "B": 5}, "build memory"),
    ({"A": 5, "B": 5}, {"A": 5}, "rafiisakh-io decides"),
    ({"A": 5, "B": 5, "C": 5}, {"A": 5}, "rafiisakh-io decides"),
    ({"A": 5, "B": 5, "C": 5}, {"A": 5, "B": 4, "C": 4}, "stop"),
])
def test_the_decision(tmp_path, contract, danang, decision):
    stage_1(tmp_path, 5, 5)
    go(tmp_path, FakeProvider(script=SCRIPT), stage=2)
    mark(tmp_path, "contract", 2, contract)
    mark(tmp_path, "danang", 2, danang)
    assert trial.score(tmp_path, 2)["decision"] == decision


def test_the_readers_folder_has_the_story_and_does_not_name_the_arms(tmp_path):
    stage_1(tmp_path, 5, 5)
    go(tmp_path, FakeProvider(script=SCRIPT), stage=2)
    folder = trial.stage_dir(tmp_path, "danang", 2) / "for_pd"
    story = (folder / "story.md").read_text("utf-8")
    assert TEXTS[0] in story and TEXTS[1] in story
    for path in folder.iterdir():
        text = path.read_text("utf-8-sig")
        assert not any(word in text for word in ("A-1", "B-1", "C-1", "memory", "earlier_parts", "arm "))


def test_the_input_is_refused_when_the_text_or_the_settings_changed():
    story = replace(trial.STORIES["danang"], texts_digest=trial.texts_digest(TEXTS[:2]))
    made = trial.make_input(story, texts=TEXTS[:2], converter={"glossary": []}, settings_run=RUN, genre="romance")
    assert made["brief"]["genre"] == "romance" and made["revision"] is None and made["model"] == "gemini-2.5-pro"
    with pytest.raises(SystemExit, match="have changed"):
        trial.make_input(story, texts=TEXTS[:1], converter={}, settings_run=RUN, genre="romance")
    with pytest.raises(SystemExit, match="no genre"):
        trial.make_input(story, texts=TEXTS[:2], converter={}, settings_run=RUN, genre=None)
    quiet = {**RUN, "brief": {**RUN["brief"], "allow_voiceover": False}}
    with pytest.raises(SystemExit, match="voice-over"):
        trial.make_input(story, texts=TEXTS[:2], converter={}, settings_run=quiet, genre="romance")
