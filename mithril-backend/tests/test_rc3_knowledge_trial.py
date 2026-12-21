"""#1174: the trial script, with a fake model and made-up text. No network, no sandbox."""

import asyncio
import csv
import json

import pytest

from scripts import rc3_knowledge_trial as trial
from tests.test_rc3_must_have_trial import DATA as BASE
from tests.test_rc3_must_have_trial import FakeProvider, script

TEXTS = [f"{n}화의 첫 문단.\n\n{n}화의 둘째 문단.\n\n엘리사가 {n}번 웃었다.\n" for n in range(1, 21)]
GLOSSARY = [{"type": "CHARACTER", "name": "엘리사", "variants": [{"id": "C_ELISA", "description": "28세, 회귀 후"}]},
            {"type": "CHARACTER", "name": "마리", "variants": [{"id": "C_MARI", "description": "시녀장"}]}]
BRIEF = {"target_duration_sec": 60, "allow_voiceover": True}
DATA = {"part_texts": TEXTS, "clean_texts": TEXTS, "glossary": GLOSSARY, "brief": BRIEF, "model": BASE["model"],
        "env_config": BASE["env_config"]}
RUN = {"brief": BRIEF, "model": {"model": "gemini-2.5-pro"}, "envConfig": BASE["env_config"]}


def novel(count=20):
    return "\n".join(
        f"### FILE: thislife_{n:03d}.epub ###\n\n제목: 폐하!\n작가: 자하\n줄거리: 배후는 황제다.\n=====\n\n폐하!\n자하\n\n#{n:03d}\n\n"
        f"제{n}장\n\n본문 {n}\n\n\n\n=====\n" for n in range(1, count + 1))


def go(out, stage=1, **kwargs):
    provider = FakeProvider(script("그렇군."))
    done = asyncio.run(trial.run_stage(DATA, out, stage, provider=provider, api_key="k", say=lambda _: None,
                                       **{"max_usd": 99.0, "seed": 1, **kwargs}))
    return done, provider


def mark(out, name, stage, fails):
    """Fill in the sheet. ``fails``: arm -> {item: how many scripts fail it}."""
    folder = trial.stage_dir(out, name, stage)
    left = {arm: dict(items) for arm, items in fails.items()}
    with (folder / "for_pd" / "scoring.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, ["script", *trial.ITEMS, "note"])
        writer.writeheader()
        for number, run in json.loads((folder / "key.json").read_text("utf-8")).items():
            row = {"script": number, **dict.fromkeys(trial.ITEMS, "pass")}
            for item, count in left.get(run[0], {}).items():
                if count:
                    left[run[0]][item] -= 1
                    row[item] = "fail"
            writer.writerow(row)


def test_split_keeps_the_story_and_drops_the_synopsis():
    episodes = trial.split_novel(novel())
    assert len(episodes) == 20 and episodes[19] == "제20장\n\n본문 20\n"
    with pytest.raises(SystemExit, match="19 episodes"):
        trial.split_novel(novel(19))


def test_freeze_refuses_a_project_that_is_not_the_20_episodes():
    tagged = [text.replace("엘리사", "C_ELISA") for text in TEXTS]
    ok = {"parts": tagged, "glossary": GLOSSARY, "settings_run": RUN, "genre": "romance_fantasy"}
    assert trial.make_input("p", TEXTS, **ok)["brief"]["genre"] == "romance_fantasy"
    swapped = [*tagged[:18], tagged[19], tagged[18]]
    for change, message in (({"parts": tagged[:19]}, "19 parts"), ({"parts": swapped}, r"\[19, 20\]"),
                            ({"glossary": []}, "no glossary"), ({"genre": None}, "no genre"),
                            ({"parts": [*tagged[:19], tagged[19] + "줄거리: x"]}, "synopsis")):
        with pytest.raises(SystemExit, match=message):
            trial.make_input("p", TEXTS, **{**ok, **change})


def test_freeze_cuts_the_header_above_the_story():
    header = "### FILE: x ###\n\n제목: 폐하!\n줄거리: 배후는 황제다.\n\n#020\n\n"
    assert trial.without_header(header + "본문\n", 20) == "본문\n"
    assert trial.without_header("본문\n", 19) == "본문\n"
    with pytest.raises(SystemExit, match="more than one"):
        trial.without_header("#020\n가\n#020\n나", 20)


def test_the_glossary_check_lists_only_rows_with_a_secret():
    assert [row["id"] for row in trial.secret_rows(GLOSSARY)] == ["C_ELISA"]


def test_only_arm_b_gets_the_note_and_the_rule_in_both_calls(tmp_path):
    done, first = go(tmp_path)
    assert done and len(first.payloads) == trial.plan()["stage_1"]["calls"] == 20
    assert not any("knowledge_note" in p for p in first.payloads)
    for name in trial.EPISODES:
        mark(tmp_path, name, 1, {"A": {"nobody_knows_too_much": 5}})
    done, second = go(tmp_path, 2)
    assert done and len(second.payloads) == trial.plan()["stage_2"]["calls"] == 20  # A is copied, not paid for again
    notes = [p["knowledge_note"] for p in second.payloads]
    assert all(notes.count(e.note) == 10 for e in trial.EPISODES.values())
    plain, ruled = (trial.script_inputs(DATA, trial.EPISODES["ep19"], arm) for arm in "AB")
    for field in ("story_template", "script_template"):
        before, after = getattr(plain, field).render(), getattr(ruled, field).render()
        assert after == before + "\n\n" + trial.NOTE_RULE


def test_each_episode_adapts_its_own_text(tmp_path):
    _, provider = go(tmp_path)
    sources = [p["source"][0]["text"] for p in provider.payloads if "StoryPack" in p]
    assert sorted(sources) == ["19화의 첫 문단."] * 5 + ["20화의 첫 문단."] * 5


def test_the_readers_folder_does_not_name_the_arms(tmp_path):
    go(tmp_path)
    for name in trial.EPISODES:
        mark(tmp_path, name, 1, {"A": {"no_early_reveal": 2}})
    go(tmp_path, 2)
    reader = trial.stage_dir(tmp_path, "ep19", 2) / "for_pd"
    assert len(list(reader.glob("[0-9]*.md"))) == 10
    text = "".join(p.read_text("utf-8-sig") for p in reader.iterdir())
    assert "knowledge_note" not in text and "A-1" not in text and "B-1" not in text
    assert "1화의 첫 문단." in (reader / "story.md").read_text("utf-8")


def test_an_episode_goes_on_from_two_failures(tmp_path):
    go(tmp_path)
    mark(tmp_path, "ep19", 1, {"A": {"no_early_reveal": 1, "nothing_lost": 5}})
    mark(tmp_path, "ep20", 1, {"A": {"nobody_knows_too_much": 2}})
    result = trial.score(tmp_path, 1)
    assert result["ep19"]["goes_on"] is False and result["ep20"]["goes_on"] is True
    _, provider = go(tmp_path, 2)
    assert len(provider.payloads) == 10
    assert not trial.stage_dir(tmp_path, "ep19", 2).exists()


@pytest.mark.parametrize(("a", "b", "helps"), [
    ({"nobody_knows_too_much": 3}, {"nobody_knows_too_much": 1}, True),
    ({"nobody_knows_too_much": 3}, {"nobody_knows_too_much": 2}, False),
    ({"nobody_knows_too_much": 5}, {"nothing_lost": 1}, False),  # more scripts pass, but something is lost
])
def test_the_rule_for_the_note(tmp_path, a, b, helps):
    go(tmp_path, episodes=("ep20",))
    mark(tmp_path, "ep20", 1, {"A": a})
    go(tmp_path, 2)
    mark(tmp_path, "ep20", 2, {"A": a, "B": b})
    result = trial.score(tmp_path, 2)
    assert result["ep20"]["note_helps"] is helps
    assert result["decision"] == ("write the spec" if helps else "do not build it")


def test_no_episode_goes_on(tmp_path):
    go(tmp_path)
    for name in trial.EPISODES:
        mark(tmp_path, name, 1, {})
    done, provider = go(tmp_path, 2)
    assert done and provider.payloads == []
    assert trial.score(tmp_path, 2)["decision"].startswith("no mistake")


def test_the_budget_stops_new_calls_and_counts_every_attempt(tmp_path):
    done, provider = go(tmp_path, max_usd=0.0)
    assert done is False and provider.payloads == []
    done, provider = go(tmp_path, max_usd=0.004)
    paid = trial.spent(tmp_path)
    assert done is False and 0 < len(provider.payloads) < 20 and paid >= 0.004
    assert go(tmp_path, max_usd=0.004)[1].payloads == []  # what was spent before still counts
    assert go(tmp_path)[0] is True and trial.spent(tmp_path) > paid


def test_marks_are_kept_and_an_unfinished_sheet_is_refused(tmp_path):
    go(tmp_path, episodes=("ep20",))
    with pytest.raises(SystemExit, match="write pass or fail"):
        trial.score(tmp_path, 1)
    mark(tmp_path, "ep20", 1, {})
    go(tmp_path, episodes=("ep20",))
    assert trial.score(tmp_path, 1)["ep20"]["failed"] == 0
