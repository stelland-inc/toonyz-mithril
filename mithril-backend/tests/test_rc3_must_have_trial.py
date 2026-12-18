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
    run = {"status": "ready", "views": {"screenplay": "x"}, "paragraphs": [], "script": None, "scriptIssues": [],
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


def test_the_reader_sees_the_points_the_voice_over_and_the_reported_problems():
    beats = [{"beat_id": "B1", "kind": "dialogue", "delivery": "spoken"},
             {"beat_id": "B2", "kind": "dialogue", "delivery": "voiceover"}]
    run = {"views": {"screenplay": "S1 | L\nB1 dialogue 백작: 가.\nB2 dialogue 백작: 나."}, "script": {"scenes": [{"beats": beats}]},
           "scriptIssues": [{"code": "C", "path": "p", "message": "못 담았다", "repair_owner": "o"}]}
    text = trial.reader_text(run, POINTS)
    assert "B1 dialogue 백작: 가." in text and "B2 VOICE-OVER 백작: 나." in text and "- 못 담았다" in text
    assert all(f"{n}. {moment}" in text for n, (_, _, moment) in enumerate(POINTS, 1))


def test_a_second_story_added_later_is_scored_and_keeps_the_marks(source, tmp_path):
    out = tmp_path / "out"
    go(source, out, FakeProvider(script("그렇군.")), second=False)
    key, sheet = json.loads((out / "key.json").read_text("utf-8")), out / "for_pd" / "scoring.csv"
    text = sheet.read_text("utf-8-sig").replace("01,,,,,,", "01,pass,fail,pass,pass,pass,메모", 1)
    sheet.write_text(text, "utf-8-sig")
    provider = FakeProvider(script("그렇군."))
    datas = {"first": DATA, "second": {**DATA, "points": POINTS[:1]}}
    assert asyncio.run(trial.run_all(datas, source, out, provider=provider, api_key="k", max_usd=99, say=lambda _: None))
    assert len(provider.payloads) == 20
    later = json.loads((out / "key.json").read_text("utf-8"))
    assert {n: later[n] for n in key} == key
    assert sorted(later[n] for n in later if n not in key) == sorted(f"{a}-{n}" for a in trial.SECOND for n in range(1, 6))
    lines = sheet.read_text("utf-8-sig").splitlines()
    assert len(lines) == 36 and lines[1] == "01,pass,fail,pass,pass,pass,메모" and lines[26] == "26,,-,-,,,"
    assert (out / "for_pd" / "35.md").exists()


@pytest.mark.parametrize("points", [None, [["없는 말", "중의 하나", "m"]]])
def test_a_second_story_that_cannot_be_used_is_refused_before_any_call(source, tmp_path, points):
    provider = FakeProvider(script("그렇군."))
    datas = {"first": DATA, "second": {**DATA, "points": points}}
    with pytest.raises(SystemExit, match="second story"):
        asyncio.run(trial.run_all(datas, source, tmp_path / "out", provider=provider, api_key="k", max_usd=99))
    assert provider.payloads == []


def marked(**arms):
    """Sheet, key and counts for ``arm=(clear, named)``; the rest of the five are ``fail``."""
    rows, key, counts = [], {}, {}
    for arm, (clear, named) in arms.items():
        for n in range(5):
            number = f"{len(rows) + 1:02d}"
            key[number] = f"{arm}-{n + 1}"
            counts[key[number]] = {"new_spoken_lines": 0, "new_spoken": []}
            mark = "pass" if n < clear else "named" if n < clear + named else "fail"
            rows.append({"script": number, **dict.fromkeys(trial.ITEMS, "pass"), "point_1_is_clear": mark})
    return rows, key, counts


def test_the_decision():
    rows, key, counts = marked(N1=(2, 3), W1=(4, 0), S1=(4, 0))
    result = trial.decide(rows, key, counts)
    assert result["passes"] is True and result["not_run"] == ["W3", "S0"]
    line = {"beat_id": "B1", "text": "새 대사"}
    counts["W1-1"] = {"new_spoken_lines": 1, "new_spoken": [line]}
    result = trial.decide(rows, key, counts)
    assert result["checks"]["no_new_dialogue"] is False and result["passes"] is False
    assert result["new_lines_to_check"] == {"W1-1": [line]}


def test_the_trial_does_not_pass_without_the_second_story():
    result = trial.decide(*marked(N1=(5, 0), W1=(5, 0)))
    assert result["passes"] is False and "S1" in result["not_run"]
    assert result["checks"] == {"no_new_dialogue": None, "w1_clear": True, "s1_clear": None, "voiceover_faithful": None,
                                "n1_clear_or_named": True}


def test_an_n1_run_without_a_script_fails_its_check():
    rows, key, counts = marked(N1=(5, 0), W1=(4, 0), S1=(4, 0))
    key.pop("01")
    assert trial.decide(rows[1:], key, counts)["checks"]["n1_clear_or_named"] is False


def test_w3_marks_each_point_on_its_own():
    rows, key, counts = marked(W3=(5, 0))
    rows[0]["point_3_is_clear"] = "fail"
    assert trial.decide(rows, key, counts)["per_arm"]["W3"]["clear"] == {
        "point_1_is_clear": 5, "point_2_is_clear": 5, "point_3_is_clear": 4}
    rows[0]["point_2_is_clear"] = ""
    with pytest.raises(SystemExit, match="point_2_is_clear"):
        trial.decide(rows, key, counts)
