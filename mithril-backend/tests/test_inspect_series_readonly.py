"""The read-only series inspection: its measures, and that it cannot write."""

import pytest

from scripts import inspect_series_readonly as inspect

EP1 = "나린은 창가에 앉아 바람을 맞았다. 은호가 문을 열고 들어왔다. " * 20
EP2 = "삿된 것이 숲에서 깨어났다. 사방신의 수호자들이 모였다. " * 20


def test_a_project_holding_two_episodes_covers_both_and_one_holding_episode_2_covers_only_2():
    refs = {"1화": inspect.shingles(EP1), "2화": inspect.shingles(EP2)}
    both = inspect.coverage("제작 조건: 2화\n" + EP1 + EP2, refs)
    assert set(both) == {"1화", "2화"} and all(v > 0.95 for v in both.values())
    only2 = inspect.coverage(EP2, refs)
    assert list(only2) == ["2화"]


def test_near_copies_are_equal_both_ways_and_a_superset_is_not_a_copy():
    texts = {"a": EP1, "b": EP1 + " 끝.", "c": EP1 + EP2}
    pairs = inspect.near_copies(texts)
    assert [(p["a"], p["b"]) for p in pairs] == [("a", "b")]


def test_the_header_names_the_episode():
    assert inspect.header_episode("사방신의 수호자 2화\n2. 삿된 것") == 2
    assert inspect.header_episode("no header") is None


def test_the_bible_counts():
    masters = [
        {"fixedAttributes": [{"evidenceStatus": "source"}, {"evidenceStatus": "ai_proposed"}], "items": [{}],
         "relationships": [{}, {}], "identitySheetRef": "s3://a", "variantIdentitySheets": {"CHILD": {}}, "voiceId": "v"},
        {"fixed_attributes": [{}], "relationships": []},
    ]
    counts = inspect.bible_counts(masters, overrides=3)
    assert counts == {"masters": 2, "bibleEntries": 4, "facts": 3, "items": 1, "relationships": 2, "identitySheets": 1,
                      "variantSheets": 1, "mastersWithVoice": 1, "episodeOverrides": 3,
                      "factEvidence": {"source": 1, "ai_proposed": 1, "unknown": 1}}


def test_writes_raise():
    with pytest.raises(RuntimeError, match="read-only"):
        inspect._refuse({"x": 1})
