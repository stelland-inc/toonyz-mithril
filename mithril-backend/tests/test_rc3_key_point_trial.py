"""#1143 follow-up: the key-point trial, with a fake model and made-up text. No network, no sandbox."""

import asyncio

import pytest

from scripts import rc3_earlier_parts_trial as base
from scripts import rc3_key_point_trial as trial
from tests.test_rc3_earlier_parts_trial import DATA as BASE_DATA
from tests.test_rc3_earlier_parts_trial import SCRIPT, TEXTS, FakeProvider, ready

PART = "불이 꺼졌다.\n\n이 지역은 아직 남군단의 영역이다.\n\n배신자가 있다.\n\n고위직에 있는 자들 중의 하나.\n\n그는 일어섰다."
DATA = {**BASE_DATA, "part_texts": [*TEXTS[:3], PART]}


@pytest.fixture
def source(tmp_path):
    for n in range(1, 6):
        base._write(tmp_path / "source" / "raw" / f"A-{n}.json", {**ready("A"), "calls": [{"costUsd": 0.1, "latencyMs": 1, "usage": None}]})
    return tmp_path / "source"


def go(source, out, provider):
    return asyncio.run(trial.run_all(DATA, source, out, provider=provider, api_key="k", max_usd=99.0, say=lambda _: None))


def test_the_baseline_is_copied_and_only_the_new_arms_are_paid_for(source, tmp_path):
    provider = FakeProvider(script=SCRIPT)
    assert go(source, tmp_path / "out", provider) is True
    assert len(provider.payloads) == trial.plan(source)["total_calls"] == 30
    assert len(list((tmp_path / "out" / "for_pd").glob("*.md"))) == 20
    assert sorted(base._read(tmp_path / "out" / "key.json").values()) == sorted(f"{a}-{n}" for a in trial.ARMS for n in range(1, 6))


def test_no_baseline_means_no_calls(tmp_path):
    provider = FakeProvider()
    with pytest.raises(SystemExit, match="A-1"):
        go(tmp_path / "none", tmp_path / "out", provider)
    assert provider.payloads == []


def test_each_arm_changes_one_thing(source, tmp_path):
    provider = FakeProvider(script=SCRIPT)
    go(source, tmp_path / "out", provider)
    finals = [p for p in provider.payloads if "StoryPack" in p]
    changed = [(
        bool(p["editorial_contract"].get("must_keep_source_refs")), p["brief"].get("allow_voiceover", False),
        p["brief"]["target_duration_sec"]) for p in finals]
    assert sorted(changed) == sorted([(True, False, 60), (False, True, 60), (False, False, 90)] * 5)
    assert not any("earlier_parts" in p for p in finals)
    kept = next(p for p in finals if p["editorial_contract"].get("must_keep_source_refs"))
    assert kept["editorial_contract"]["must_keep_source_refs"][0]["moment"] == trial.MOMENT


def test_the_moment_covers_its_paragraphs_only():
    from app.core import rc3_script_step as step

    paragraphs = step.prepare(base.script_inputs(DATA, 3, None)).paragraphs
    refs = trial.keep_contract([{**p, "text": p["text"].replace("고위직에", "고 위직에")} for p in paragraphs])
    assert len(refs["requiredMoments"][0]["sourceRefs"]) == 3


def test_the_rule():
    rows, key = [], {}

    def add(arm, traitor, place=5):
        for n in range(5):
            number = f"{len(rows) + 1:02d}"
            key[number] = f"{arm}-{n + 1}"
            rows.append({"script": number, **dict.fromkeys(base.ITEMS, "pass"),
                         trial.TRAITOR: "pass" if n < traitor else "fail",
                         "place_is_forest_camp": "pass" if n < place else "fail"})

    add("A", 1, place=4)
    add("K", 2)
    add("V", 3)
    add("L", 5, place=3)  # worse than A on the place
    assert trial.decide(rows, key)["helps"] == {"K": False, "V": True, "L": False}
