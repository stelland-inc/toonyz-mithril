"""#1147: the trial script, with a fake model and made-up text. No network, no sandbox."""

import asyncio
import copy
import json
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.core.rc3_switches import SETTING_OF
from app.prompts.rc3_must_have import MUST_HAVE_RULE
from scripts import rc3_must_have_trial as trial

POINTS = [("배신자가 있다", "중의 하나", "고위직에 배신자가 있다"), ("병사를 잃었다", "도주했다", "병사를 잃고 도주했다"),
          ("몇 시간만", "방도가 없다", "몇 시간을 벌 방도가 없다")]
TEXT = ("불이 꺼졌다.\n\n배신자가 있다.\n\n왕국 고위직에 있는 자들 중의 하나.\n\n병사를 잃었다.\n\n그래서 도주했다.\n\n"
        "몇 시간만 벌면 된다.\n\n그러나 방도가 없다.\n\n“그렇군.”\n\n“요청은 했습니다. 알 수 없습니다.”")
DATA = {"part_index": 0, "part_texts": [TEXT], "glossary": [], "revision": "r", "brief": {"target_duration_sec": 60},
        "model": "gemini-2.5-pro", "points": POINTS,
        "env_config": {"switches": {n: Settings.model_fields[n].default for n in SETTING_OF.values()}}}
STORY = {"status": "ready", "issues": [], "payload": {
    "entities": [], "locations": [], "events": [
        {"event_id": "EV0001", "source_refs": ["P0001"], "cause": "c", "result": "r", "knowledge_state": "k"}],
    "unknowns": []}}


def script(text):
    return {"status": "ready", "issues": [], "payload": {"adaptation_changes": [], "scenes": [{
        "scene_id": "S001", "location_ref": "L_CAMP", "time_context": "밤", "purpose": "p", "estimated_duration_sec": 10,
        "beats": [{"beat_id": "B001", "kind": "dialogue", "actor_refs": [], "text": text, "delivery": "spoken",
                   "source_refs": ["P0001"], "event_refs": ["EV0001"]}]}]}}


class FakeProvider:
    def __init__(self, reply):
        self.reply, self.payloads = reply, []

    async def generate_structured(self, model, user_text, schema, **kwargs):
        payload = json.loads(user_text)
        self.payloads.append(payload)
        usage = SimpleNamespace(input_tokens=1000, output_tokens=100, thinking_tokens=50, total_tokens=1150)
        return copy.deepcopy(self.reply if "StoryPack" in payload else STORY), usage


def made(source, repeats=5):
    """The V and K runs #1143 saved: only their shape matters here."""
    run = {"status": "ready", "views": {"screenplay": "x"}, "paragraphs": [], "script": None,
           "calls": [{"costUsd": 0.1, "latencyMs": 1, "usage": None}]}
    for arm in trial.MADE:
        for n in range(1, repeats + 1):
            trial._write(source / "key_point" / "raw" / f"{arm}-{n}.json", {**run, "arm": arm})


@pytest.fixture
def source(tmp_path):
    made(tmp_path / "src")
    return tmp_path / "src"


def go(source, out, provider, second=True, max_usd=99.0):
    datas = {"first": DATA, **({"second": DATA} if second else {})}
    return asyncio.run(trial.run_all(datas, source, out, provider=provider, api_key="k", max_usd=max_usd,
                                     say=lambda _: None))


def test_the_dry_run_makes_50_calls_and_writes_every_file(source, tmp_path):
    provider = FakeProvider(script("그렇군."))
    assert trial.plan(source, second=True)["total_calls"] == 50
    assert go(source, tmp_path / "out", provider) is True
    assert len(provider.payloads) == 50
    out = tmp_path / "out"
    assert len(list((out / "raw").iterdir())) == 35  # 25 new, 10 copied
    assert [p.stem for p in sorted((out / "for_pd").glob("*.md"))] == [f"{n:02d}" for n in range(1, 36)]
    key = json.loads((out / "key.json").read_text("utf-8"))
    assert sorted(key.values()) == sorted(f"{a}-{n}" for a in (*trial.MADE, *trial.NEW, *trial.SECOND) for n in range(1, 6))
    counts = json.loads((out / "counts.json").read_text("utf-8"))
    assert counts["N1-1"]["calls"] == 2 and counts["N1-1"]["new_spoken_lines"] == 0


def test_without_a_second_story_it_is_15_runs(source, tmp_path):
    provider = FakeProvider(script("그렇군."))
    assert trial.plan(source)["total_calls"] == 30
    assert go(source, tmp_path / "out", provider, second=False) is True
    assert len(provider.payloads) == 30


def test_each_arm_sends_its_own_form(source, tmp_path):
    provider = FakeProvider(script("그렇군."))
    go(source, tmp_path / "out", provider)
    got = {}
    for p in provider.payloads:
        if "StoryPack" in p:
            got.setdefault((len(p["editorial_contract"].get("must_keep_source_refs") or []),
                            p["brief"].get("allow_voiceover", False)), 0)
            got[(len(p["editorial_contract"].get("must_keep_source_refs") or []), p["brief"].get("allow_voiceover", False))] += 1
    assert got == {(1, False): 5, (1, True): 10, (3, True): 5, (0, True): 5}


def test_the_rule_is_sent_only_with_points(source, tmp_path):
    runs = {}
    provider = FakeProvider(script("그렇군."))
    go(source, tmp_path / "out", provider)
    for path in (tmp_path / "out" / "raw").glob("*-1.json"):
        run = json.loads(path.read_text("utf-8"))
        runs[run["arm"]] = run.get("template")
    assert runs["N1"] == runs["W1"] == runs["W3"] == runs["S1"] == "rc3_adaptation_script_must_have"
    assert runs["S0"] == "rc3_adaptation_script"
    assert MUST_HAVE_RULE  # the rule text itself is tested in test_rc3_must_have_rule


def test_finished_runs_are_not_paid_for_again(source, tmp_path):
    out = tmp_path / "out"
    assert go(source, out, FakeProvider(script("그렇군.")), max_usd=0.005) is False
    again = FakeProvider(script("그렇군."))
    go(source, out, again)
    last = FakeProvider(script("그렇군."))
    go(source, out, last)
    assert last.payloads == []


def test_new_lines_are_those_not_in_the_sources_quotes():
    paragraphs = [{"id": "P1", "text": "그는 말했다. “요청은 했습니다. 알"}, {"id": "P2", "text": "수 없습니다.”"}]
    run = script("요청은 했습니다. 알 수 없습니다.")["payload"]
    assert trial.new_spoken_lines(run, paragraphs) == []  # a quote that runs over two paragraphs
    run = script("배신자가 있다. 그것도 왕국 고위직에.")["payload"]
    assert [x["beat_id"] for x in trial.new_spoken_lines(run, paragraphs)] == ["B001"]


def test_the_decision(source, tmp_path):
    rows, key, counts = [], {}, {}

    def add(arm, clear, new=0, voiceover=True):
        for n in range(5):
            number = f"{len(rows) + 1:02d}"
            key[number] = f"{arm}-{n + 1}"
            counts[f"{arm}-{n + 1}"] = {"new_spoken_lines": new if n == 0 else 0}
            rows.append({"script": number, "point_is_clear": "pass" if n < clear else "fail",
                         "no_voiceover_the_source_lacks": "pass" if voiceover else "fail", "no_other_problem": "pass"})

    add("N1", 5)
    add("W1", 4)
    add("S1", 4)
    assert trial.decide(rows, key, counts)["passes"] is True
    counts["W1-1"]["new_spoken_lines"] = 1
    assert trial.decide(rows, key, counts)["checks"]["no_new_dialogue"] is False
