"""#1143: the trial script, with a fake model and made-up text. No network, no sandbox."""

import asyncio
import copy
import json
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.core.rc3_switches import SETTING_OF
from scripts import rc3_earlier_parts_trial as trial

TEXTS = ["L_HARBOR에 배가 닿았다.", "L_CAMP에 불을 피웠다.", "배신자가 있다는 사실이었다.", "그것을 어떻게 알았지?"]
DATA = {
    "part_index": 3, "part_texts": TEXTS, "glossary": [], "revision": "r", "brief": {"target_duration_sec": 60},
    "model": "gemini-2.5-pro", "env_config": {"switches": {n: Settings.model_fields[n].default for n in SETTING_OF.values()}},
}
STORY = {"status": "ready", "issues": [], "payload": {
    "entities": [{"entity_id": "C_MIRA", "display_name": "미라", "facts": "묻는다", "source_refs": ["P0001"]}],
    "locations": [{"location_id": "L_CAMP", "facts": "야영지", "source_refs": ["P0001"]}],
    "events": [{"event_id": "EV0001", "source_refs": ["P0001"], "cause": "편지", "result": "의심", "knowledge_state": "미라만"}],
    "unknowns": []}}
SCRIPT = {"status": "ready", "issues": [], "payload": {"adaptation_changes": [], "scenes": [{
    "scene_id": "S001", "location_ref": "L_CAMP", "time_context": "밤", "purpose": "추궁", "estimated_duration_sec": 10,
    "beats": [{"beat_id": "B001", "kind": "dialogue", "actor_refs": ["C_MIRA"], "text": "그것을 어떻게 알았지?",
               "delivery": "spoken", "source_refs": ["P0001"], "event_refs": ["EV0001"]}]}]}}
BLOCKED = {"status": "blocked", "payload": None,
           "issues": [{"code": "C", "path": "p", "message": "m", "repair_owner": "o"}]}


class FakeProvider:
    """01 gets ``STORY``; 02 is blocked unless ``script`` is given."""

    def __init__(self, script=None, fail_after=None):
        self.script, self.fail_after, self.payloads = script or BLOCKED, fail_after, []

    async def generate_structured(self, model, user_text, schema, **kwargs):
        payload = json.loads(user_text)
        if self.fail_after is not None and len(self.payloads) >= self.fail_after:
            raise ValueError("refused")
        self.payloads.append(payload)
        reply = self.script if "StoryPack" in payload else STORY
        usage = SimpleNamespace(input_tokens=1000, output_tokens=100, thinking_tokens=50, total_tokens=1150)
        return copy.deepcopy(reply), usage


def go(out, provider, max_usd=99.0, repeats=5):
    return asyncio.run(trial.run_all(DATA, out, provider=provider, api_key="k", max_usd=max_usd, repeats=repeats,
                                     say=lambda _: None))


def test_the_plan_and_the_runs_make_45_calls(tmp_path):
    provider = FakeProvider()
    assert trial.plan(DATA)["total_calls"] == 45
    assert go(tmp_path, provider) is True
    assert len(provider.payloads) == 45


def test_a_full_run_writes_every_file(tmp_path):
    assert go(tmp_path, FakeProvider(script=SCRIPT)) is True
    assert len(list((tmp_path / "raw").iterdir())) == 15
    scripts = sorted((tmp_path / "for_pd").glob("*.md"))
    assert [p.stem for p in scripts] == [f"{n:02d}" for n in range(1, 16)]
    assert all("그것을 어떻게 알았지?" in p.read_text("utf-8") for p in scripts)
    key = json.loads((tmp_path / "key.json").read_text("utf-8"))
    assert sorted(key.values()) == sorted(f"{arm}-{n}" for arm in trial.ARMS for n in range(1, 6))
    counts = json.loads((tmp_path / "counts.json").read_text("utf-8"))
    assert [counts["C-1"][k] for k in ("calls", "input_tokens", "output_tokens", "thinking_tokens")] == [5, 5000, 500, 250]


def test_each_arm_sends_its_own_form(tmp_path):
    provider = FakeProvider()
    go(tmp_path, provider, repeats=1)
    finals = [p.get("earlier_parts") for p in provider.payloads if "StoryPack" in p]
    assert sorted((f or {}).get("mode", "none") for f in finals) == ["memory", "none", "text"]
    memory = next(f for f in finals if f and f["mode"] == "memory")
    assert [p["basis"] for p in memory["parts"]] == ["run"] * 3 and memory["last_place"]["id"] == "L_CAMP"


def test_finished_runs_are_not_paid_for_again(tmp_path):
    assert go(tmp_path, FakeProvider(fail_after=20)) is False
    assert not (tmp_path / "key.json").exists()
    before = len(list((tmp_path / "raw").iterdir()))
    assert 0 < before < 15
    again = FakeProvider()
    assert go(tmp_path, again) is True
    assert len(again.payloads) < 45
    last = FakeProvider()
    go(tmp_path, last)
    assert last.payloads == []


def test_no_call_starts_once_the_budget_is_spent(tmp_path):
    provider = FakeProvider()
    assert go(tmp_path, provider, max_usd=0.005) is False
    assert len(provider.payloads) <= 3 + trial.CONCURRENCY


def test_the_budget_counts_runs_that_did_not_finish(tmp_path):
    # Every 02 reply is billed and fails the schema, so no run is ever saved.
    first = FakeProvider(script={"status": "ready"})
    assert go(tmp_path, first, max_usd=0.005) is False
    assert first.payloads and not (tmp_path / "raw").exists()
    again = FakeProvider()
    assert go(tmp_path, again, max_usd=0.005) is False
    assert again.payloads == []


def test_an_unexpected_error_stops_only_its_own_run(tmp_path, monkeypatch):
    one_run = trial.one_run

    async def broken(data, arm, ask):
        if arm == "A":
            raise KeyError("x")
        return await one_run(data, arm, ask)

    monkeypatch.setattr(trial, "one_run", broken)
    assert go(tmp_path, FakeProvider()) is False
    assert sorted(p.stem[0] for p in (tmp_path / "raw").iterdir()) == ["B"] * 5 + ["C"] * 5


def ready(arm):
    beat = {"kind": "dialogue", "text": "배신자가 있다는 사실이었다", "source_refs": ["P0001", "P0099"]}
    return {"arm": arm, "status": "ready", "views": {"screenplay": "대본"}, "storyPack": STORY["payload"],
            "script": {"scenes": [{"location_ref": "L_CAMP", "beats": [beat]}]}, "paragraphs": [{"id": "P0001"}],
            "checkErrors": [], "calls": []}


def test_the_pds_folder_says_nothing_about_the_arms(tmp_path):
    runs = {f"{arm}-{n}": ready(arm) for arm in trial.ARMS for n in (1, 2)}
    runs["C-2"] = {"arm": "C", "status": "blocked", "calls": []}
    trial.write_results(tmp_path, DATA, runs, seed=1)
    files = sorted(p.name for p in (tmp_path / "for_pd").iterdir())
    assert files == ["01.md", "02.md", "03.md", "04.md", "05.md", "scoring.csv"]
    for path in (tmp_path / "for_pd").iterdir():
        assert not any(name in path.read_text("utf-8-sig") for name in (*runs, "memory", "earlier_parts"))
    (tmp_path / "for_pd" / "scoring.csv").write_text("filled in")
    trial.write_results(tmp_path, DATA, runs, seed=2)
    assert (tmp_path / "for_pd" / "scoring.csv").read_text() == "filled in"


def test_counts_find_repeated_dialogue_and_unknown_refs():
    got = trial.counts(DATA, ready("C"))
    assert got["dialogue_only_in_earlier_parts"] == 1
    assert got["unknown_source_refs"] == ["P0099"] and got["locations"] == ["L_CAMP"]


def sheet(passes, again=None):
    """``passes``: scripts per arm that pass everything; the others fail the place, or repeat an event (``again``)."""
    rows, key = [], {}
    for arm, good in passes.items():
        for n in range(5):
            number = f"{len(rows) + 1:02d}"
            key[number] = f"{arm}-{n + 1}"
            row = {"script": number, **dict.fromkeys(trial.ITEMS, "pass")}
            if n >= good:
                row["place_is_forest_camp"] = "fail"
            if n >= 5 - (again or {}).get(arm, 0):
                row[trial.NOT_AGAIN] = "fail"
            rows.append(row)
    return rows, key, list(key.values())


@pytest.mark.parametrize("passes, again, use", [
    ({"A": 1, "B": 2, "C": 2}, None, "neither"),
    ({"A": 1, "B": 3, "C": 1}, None, "text"),
    ({"A": 1, "B": 1, "C": 3}, None, "memory"),
    ({"A": 1, "B": 3, "C": 4}, None, "text"),
    ({"A": 1, "B": 3, "C": 5}, None, "memory"),
    ({"A": 1, "B": 3, "C": 1}, {"B": 1}, "neither"),
])
def test_the_decision_rule(passes, again, use):
    assert trial.decide(*sheet(passes, again))["use"] == use


def test_an_unfinished_sheet_is_refused():
    rows, key, names = sheet({"A": 1, "B": 2, "C": 3})
    rows[3]["count_stays_hidden"] = ""
    with pytest.raises(SystemExit, match="script 04"):
        trial.decide(rows, key, names)
    with pytest.raises(SystemExit):
        trial.decide(rows[:-1], key, names)
