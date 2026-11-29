"""F1-02 (CEO Feature 1, 1b deterministic): coverage per target length and the knowledge timeline.

Material: QA-S1 episode 1 only (``tests/fixtures/qa_s1/e1.txt``), with a glossary, StoryPack and script written by
hand for these tests (``tests/fixtures/rc3_adaptation_rules/qa_s1_e1.py``). Each test breaks one thing.
"""
from __future__ import annotations

import copy
import json
import math
import sys
from pathlib import Path

import pytest

from app.core import rc3_adaptation_rules as ar
from app.core import rc3_source_checks as sc
from tests.fixtures.rc3_adaptation_rules import qa_s1_e1 as fx

SNAPSHOT = Path(__file__).resolve().parent / "fixtures" / "rc3_adaptation_rules" / "switch_off_snapshot.json"


def _run(story_pack, script, paragraphs, glossary, brief, contract=None):
    return sc.check(story_pack, script, paragraphs, glossary, brief, adaptation_rules=True, contract=contract)


def _f1(result, code=None):
    return [f for f in result["findings"] if f["code"] in ar.CODES and (code is None or f["code"] == code)]


def _case(name, **kw):
    return fx.case(name, **kw)


@pytest.fixture
def base():
    return fx.fresh()


# --- the switch: off is exactly the code before F1-02 ---------------------------------------------------------------


def test_switch_off_output_equals_the_base_commit_snapshot_case_for_case():
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert set(snapshot["cases"]) == {f"{n}{t}" for n in fx.CASES for t in ("", "/tagged")}
    for key, expected in snapshot["cases"].items():
        name, _, tagged = key.partition("/")
        story_pack, script, paragraphs, glossary, brief = _case(name, tagged=bool(tagged))
        got = sc.stamp(sc.check(story_pack, script, paragraphs, glossary, brief), "digest", glossary)
        assert json.loads(json.dumps(got, ensure_ascii=False)) == expected, key


def test_switch_off_explicit_false_is_the_same_as_no_keyword(base):
    story_pack, script, paragraphs, glossary, brief = _case("line_early")
    plain = sc.check(story_pack, script, paragraphs, glossary, brief)
    off = sc.check(story_pack, script, paragraphs, glossary, brief, adaptation_rules=False,
                   contract={"requiredMoments": [{"momentId": "M", "sourceRefs": ["P0018"]}]})
    assert off == plain and "adaptation" not in off


def test_switch_off_never_imports_the_rules_module(monkeypatch):
    monkeypatch.delitem(sys.modules, "app.core.rc3_adaptation_rules", raising=False)
    sc.check(*_case("name_early"))
    assert "app.core.rc3_adaptation_rules" not in sys.modules


def test_switch_on_adds_only_new_codes_and_the_adaptation_record():
    for name in fx.CASES:
        args = _case(name)
        off, on = sc.check(*args), _run(*args)
        assert [f for f in on["findings"] if f["code"] not in ar.CODES] == off["findings"], name
        assert {k: v for k, v in on.items() if k not in ("findings", "counts", "adaptation")} == {
            k: v for k, v in off.items() if k not in ("findings", "counts")}, name
        extra = _f1(on)
        assert on["counts"]["warn"] == off["counts"]["warn"] + sum(f["severity"] == "warn" for f in extra), name
        assert on["counts"]["info"] == off["counts"]["info"] + sum(f["severity"] == "info" for f in extra), name


def test_a_blocked_run_gets_no_adaptation_record_but_the_key():
    result = _run(*_case("blocked"))
    assert result["adaptation"] is None and _f1(result) == [] and result["failed"] == []


def test_a_crashing_rule_is_named_in_failed_and_the_other_checks_still_run(monkeypatch):
    def boom(**kwargs):
        raise RuntimeError("rule crashed")

    monkeypatch.setattr(ar, "check", boom)
    args = _case("line_early")
    result = _run(*args)
    assert result["failed"] == ["adaptation"] and result["adaptation"] is None
    assert result["findings"] == sc.check(*args)["findings"]


def test_the_rules_never_change_their_inputs_and_are_deterministic():
    for name in fx.CASES:
        args = _case(name, tagged=True)
        before = copy.deepcopy(args)
        first, second = _run(*args), _run(*copy.deepcopy(args))
        assert args == before and first == second, name


def test_every_finding_cites_existing_paragraphs_and_is_never_a_check_error():
    for name in fx.CASES:
        for tagged in (False, True):
            story_pack, script, paragraphs, glossary, brief = _case(name, tagged=tagged)
            ids = {p["id"] for p in paragraphs}
            for f in _f1(_run(story_pack, script, paragraphs, glossary, brief)):
                assert f["paragraphs"] and set(f["paragraphs"]) <= ids, (name, f)
                assert f["severity"] in ("warn", "info") and f["layer"] == "evidence" and f["stage"] == "script"


def test_the_faithful_script_has_no_f1_finding_plain_or_tagged():
    for tagged in (False, True):
        result = _run(*_case("faithful", tagged=tagged))
        assert _f1(result) == []
        assert result["adaptation"]["rules"] == ar.RULES == "f1-02.2"


# --- coverage per target length -------------------------------------------------------------------------------------


def test_event_status_agrees_with_the_source_checks_event_findings():
    for name in ("faithful", "event_dropped", "event_declared", "trailer"):
        story_pack, script, paragraphs, glossary, brief = _case(name)
        result = _run(story_pack, script, paragraphs, glossary, brief)
        status = {e["eventId"]: e["status"] for e in result["adaptation"]["coverage"]["events"]}
        assert {f["subject"] for f in result["findings"] if f["code"] == "EVENT_DROPPED"} == {
            e for e, s in status.items() if s == ar.DROPPED}, name
        assert {f["subject"] for f in result["findings"] if f["code"] == "EVENT_LEFT_OUT"} == {
            e for e, s in status.items() if s == ar.LEFT_OUT}, name


def test_a_dropped_event_the_length_had_room_for_is_a_warning_with_its_paragraphs():
    result = _run(*_case("event_dropped"))
    [short] = _f1(result, ar.LENGTH_COVERAGE_SHORT)
    assert short["severity"] == "warn" and short["subject"] == "length" and short["paragraphs"] == ["P0018"]
    assert short["detail"] == {"targetSec": 60.0, "capacity": 8, "events": 8, "shown": 7, "requiredShown": 8,
                               "dropped": ["E03"], "leftOut": []}
    cov = result["adaptation"]["coverage"]
    assert cov["capacity"] == math.floor((60 + 6) / 8) == 8 and cov["requiredShown"] == 8
    assert cov["eventMinSec"] == ar.EVENT_MIN_SEC == 8 and "skipped" not in cov


def test_a_declared_omission_short_of_the_length_is_only_a_note():
    [short] = _f1(_run(*_case("event_declared")), ar.LENGTH_COVERAGE_SHORT)
    assert short["severity"] == "info" and short["detail"]["dropped"] == [] and short["detail"]["leftOut"] == ["E03"]


def test_a_deferral_also_counts_as_declared():
    story_pack, script, paragraphs, glossary, brief = _case("event_dropped")
    script["adaptation_changes"] = [{"source_refs": ["E03"], "operation": "defer", "reason": "다음 화"}]
    [short] = _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.LENGTH_COVERAGE_SHORT)
    assert short["severity"] == "info" and short["detail"]["leftOut"] == ["E03"]


def test_a_merge_on_the_same_paragraphs_does_not_declare_the_event_left_out():
    story_pack, script, paragraphs, glossary, brief = _case("event_dropped")
    script["adaptation_changes"] = [{"source_refs": ["P0018"], "operation": "merge", "reason": "합침"}]
    [short] = _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.LENGTH_COVERAGE_SHORT)
    assert short["severity"] == "warn" and short["detail"]["dropped"] == ["E03"]


def test_mixed_dropped_and_declared_is_a_warning_listing_both_in_source_order():
    story_pack, script, paragraphs, glossary, brief = _case("event_declared")
    script["scenes"][2]["beats"] = []  # E08 (P0038–P0043) now dropped too
    [short] = _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.LENGTH_COVERAGE_SHORT)
    assert short["severity"] == "warn"
    assert short["detail"]["dropped"] == ["E08"] and short["detail"]["leftOut"] == ["E03"]
    assert short["paragraphs"] == ["P0018"] + [f"P{i:04d}" for i in range(38, 44)]
    assert short["detail"]["shown"] == 6


@pytest.mark.parametrize(("target", "capacity", "short"), [
    (60, 8, True),   # (60 + 6) / 8 = 8.25: room for all 8 events
    (58, 7, False),  # (58 + 5.8) / 8 = 7.975: room for 7, so one drop is allowed
    (61.5, 8, True),
    (21, 3, False),  # max(3, 2.1) = 3: (21 + 3) / 8 = 3 exactly
    (20, 2, False),
])
def test_capacity_is_the_target_plus_tolerance_over_the_event_minimum(target, capacity, short):
    story_pack, script, paragraphs, glossary, brief = _case("event_dropped")
    brief["target_duration_sec"] = target
    result = _run(story_pack, script, paragraphs, glossary, brief)
    assert result["adaptation"]["coverage"]["capacity"] == capacity
    assert result["adaptation"]["coverage"]["requiredShown"] == min(8, capacity)
    assert bool(_f1(result, ar.LENGTH_COVERAGE_SHORT)) is short


def test_a_short_target_allows_exactly_events_minus_capacity_drops():
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    brief["target_duration_sec"] = 40  # (40 + 4) / 8 = 5.5: room for 5 of 8, three may go
    for bid in ("B08", "B13"):  # E03 and E05 dropped: shown 6 >= 5
        for scene in script["scenes"]:
            scene["beats"] = [b for b in scene["beats"] if b["beat_id"] != bid]
    assert _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.LENGTH_COVERAGE_SHORT) == []
    script["scenes"][2]["beats"] = []  # and E08: shown 5 >= 5
    assert _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.LENGTH_COVERAGE_SHORT) == []
    script["scenes"][0]["beats"] = [b for b in script["scenes"][0]["beats"] if b["beat_id"] not in ("B06", "B07")]
    [short] = _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.LENGTH_COVERAGE_SHORT)  # E02: 4 < 5
    assert short["detail"]["shown"] == 4 and short["detail"]["requiredShown"] == 5
    assert short["detail"]["dropped"] == ["E02", "E03", "E05", "E08"]


def test_a_trailer_requires_no_event_by_length():
    result = _run(*_case("trailer"))
    assert _f1(result, ar.LENGTH_COVERAGE_SHORT) == [] and result["adaptation"]["coverage"]["requiredShown"] == 0


@pytest.mark.parametrize("target", [None, 0, -5, "60", True, float("nan"), float("inf")])
def test_no_usable_target_skips_the_length_rules(target):
    story_pack, script, paragraphs, glossary, brief = _case("event_dropped")
    brief["target_duration_sec"] = target
    result = _run(story_pack, script, paragraphs, glossary, brief,
                  {"requiredMoments": [{"momentId": "M", "sourceRefs": ["P0012"]}] * 5})
    cov = result["adaptation"]["coverage"]
    assert cov["skipped"] == "no_target" and cov["capacity"] is None and cov["targetSec"] is None
    assert "requiredShown" not in cov and _f1(result, ar.LENGTH_COVERAGE_SHORT) == []
    assert _f1(result, ar.LENGTH_REQUIRED_OVER_TARGET) == []
    assert [e["status"] for e in cov["events"]].count(ar.DROPPED) == 1  # the statuses are still recorded


def test_a_brief_that_is_not_a_dict_counts_as_no_target():
    story_pack, script, paragraphs, glossary, _ = _case("event_dropped")
    assert _run(story_pack, script, paragraphs, glossary, None)["adaptation"]["coverage"]["skipped"] == "no_target"


def test_an_event_named_by_a_beat_citing_the_next_paragraph_is_shown():
    story_pack, script, paragraphs, glossary, brief = _case("event_dropped")
    fx.beat(script, "B09")["event_refs"] = ["E03"]  # B09 cites P0020, two after P0018: not next to it
    assert _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.LENGTH_COVERAGE_SHORT)
    fx.beat(script, "B09")["source_refs"] = ["P0019"]  # next to P0018
    result = _run(story_pack, script, paragraphs, glossary, brief)
    assert _f1(result, ar.LENGTH_COVERAGE_SHORT) == []
    assert {e["eventId"]: e["status"] for e in result["adaptation"]["coverage"]["events"]}["E03"] == ar.SHOWN
    fx.beat(script, "B09")["source_refs"] = ["P0017"]  # next to it on the other side
    assert _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.LENGTH_COVERAGE_SHORT) == []


def test_a_beat_citing_a_neighbour_without_naming_the_event_does_not_show_it():
    story_pack, script, paragraphs, glossary, brief = _case("event_dropped")
    fx.beat(script, "B09")["source_refs"] = ["P0019"]
    assert _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.LENGTH_COVERAGE_SHORT)


def test_events_are_counted_once_and_unknown_paragraphs_are_not_counted():
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    story_pack["events"].append(copy.deepcopy(story_pack["events"][0]))  # a duplicate ID
    story_pack["events"].append({"event_id": "E99", "source_refs": ["P9999"], "result": "x"})
    story_pack["events"].append("not a record")
    events = _run(story_pack, script, paragraphs, glossary, brief)["adaptation"]["coverage"]["events"]
    assert [e["eventId"] for e in events] == [f"E0{i}" for i in range(1, 9)]
    assert events[1] == {"eventId": "E02", "status": "shown", "paragraphs": ["P0012", "P0013", "P0014", "P0015"]}


def test_event_paragraphs_are_sorted_and_deduplicated():
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    story_pack["events"][2]["source_refs"] = ["P0019", "P0018", "P0019"]
    events = _run(story_pack, script, paragraphs, glossary, brief)["adaptation"]["coverage"]["events"]
    assert events[2]["paragraphs"] == ["P0018", "P0019"]


def test_the_pd_moments_are_recorded_with_the_contract_rule():
    story_pack, script, paragraphs, glossary, brief = _case("event_dropped")
    contract = {"requiredMoments": [
        {"momentId": "M1", "sourceRefs": ["P0018", "P0016"]},
        {"momentId": "M2", "sourceRefs": ["P0018", "P0020"]},
        {"momentId": "M3", "sourceRefs": ["P9999"]},  # no known paragraph: not counted
        {"momentId": "M4", "sourceRefs": "P0018"},  # not a list
    ]}
    moments = _run(story_pack, script, paragraphs, glossary, brief, contract)["adaptation"]["coverage"]["moments"]
    assert moments == [
        {"momentId": "M1", "shown": False, "paragraphs": ["P0016", "P0018"]},
        {"momentId": "M2", "shown": True, "paragraphs": ["P0018", "P0020"]},
    ]


@pytest.mark.parametrize("contract", [None, "x", {"requiredMoments": None}, {}])
def test_no_contract_means_no_moments(contract):
    result = _run(*_case("faithful"), contract)
    assert result["adaptation"]["coverage"]["moments"] == [] and _f1(result, ar.LENGTH_REQUIRED_OVER_TARGET) == []


def test_pd_moments_needing_more_than_the_target_are_a_note_with_their_paragraphs():
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    brief["target_duration_sec"] = 10  # 10 + 3 = 13 s
    contract = {"requiredMoments": [{"momentId": "M1", "sourceRefs": ["P0034"]},
                                    {"momentId": "M2", "sourceRefs": ["P0012", "P0034"]}]}
    [over] = _f1(_run(story_pack, script, paragraphs, glossary, brief, contract), ar.LENGTH_REQUIRED_OVER_TARGET)
    assert over["severity"] == "info" and over["subject"] == "length" and over["paragraphs"] == ["P0012", "P0034"]
    assert over["detail"] == {"targetSec": 10.0, "moments": ["M1", "M2"], "neededSec": 16}


@pytest.mark.parametrize(("target", "over"), [(13, False), (12.9, True), (12, True), (14, False), (40, False)])
def test_pd_moments_over_target_boundary(target, over):
    # two moments need 16 s; the target plus its tolerance (max(3 s, 10 %)) must hold them
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    brief["target_duration_sec"] = target
    contract = {"requiredMoments": [{"momentId": "M1", "sourceRefs": ["P0034"]},
                                    {"momentId": "M2", "sourceRefs": ["P0012"]}]}
    found = _f1(_run(story_pack, script, paragraphs, glossary, brief, contract), ar.LENGTH_REQUIRED_OVER_TARGET)
    assert bool(found) is over


# --- knowledge timeline: name reveals ---------------------------------------------------------------------------------


def test_the_name_reveal_and_first_mentions_are_read_from_the_text():
    for tagged in (False, True):
        known = _run(*_case("faithful", tagged=tagged))["adaptation"]["knowledge"]
        assert known["nameReveals"] == {"태오": "P0027"}
        assert known["firstMentions"]["은검"] == "P0024" and known["firstMentions"]["목걸이"] == "P0008"
        assert known["firstMentions"]["하윤"] == "P0001" and known["firstMentions"]["도겸"] == "P0004"
        assert known["firstMentions"]["태오"] == "P0027"  # P0024 calls him only "사내"


def test_a_character_named_before_the_reveal_by_someone_else_is_a_warning():
    for tagged in (False, True):
        result = _run(*_case("name_early", tagged=tagged))
        [early] = _f1(result, ar.KNOWLEDGE_NAME_EARLY)
        assert early["severity"] == "warn" and early["subject"] == "B11" and early["beats"] == ["B11"]
        assert early["paragraphs"] == ["P0027"]
        assert early["detail"] == {"name": "태오", "cited": ["P0024"], "spoken": True, "bySelf": False, "declared": []}
        assert _f1(result, ar.KNOWLEDGE_MENTION_EARLY) == []  # the reveal rule owns a revealed name


def test_the_character_saying_their_own_name_early_is_marked_by_self():
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    b = fx.beat(script, "B12")
    b["source_refs"] = ["P0024"]
    [early] = _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.KNOWLEDGE_NAME_EARLY)
    assert early["detail"]["bySelf"] is True and early["severity"] == "warn"


@pytest.mark.parametrize(("ref", "early"), [("P0024", True), ("P0025", True), ("P0026", False), ("P0027", False),
                                             ("P0030", False)])
def test_a_beat_one_paragraph_before_the_reveal_carries_it(ref, early):
    story_pack, script, paragraphs, glossary, brief = _case("name_early")
    fx.beat(script, "B11")["source_refs"] = [ref]
    assert bool(_f1(_run(story_pack, script, paragraphs, glossary, brief), ar.KNOWLEDGE_NAME_EARLY)) is early


def test_the_latest_cited_paragraph_decides():
    story_pack, script, paragraphs, glossary, brief = _case("name_early")
    fx.beat(script, "B11")["source_refs"] = ["P0024", "P0026"]
    assert _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.KNOWLEDGE_NAME_EARLY) == []


def test_a_visual_beat_naming_a_revealed_character_before_any_mention_is_a_mention_note():
    # review L-4: a stage direction is held to the first mention, as a note (in QA-S1 태오's first mention is P0027)
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    fx.beat(script, "B10")["text"] = "태오가 나무 사이에서 걸어 나온다."
    result = _run(story_pack, script, paragraphs, glossary, brief)
    assert _f1(result, ar.KNOWLEDGE_NAME_EARLY) == []
    [early] = _f1(result, ar.KNOWLEDGE_MENTION_EARLY)
    assert early["severity"] == "info" and early["subject"] == "B10" and early["paragraphs"] == ["P0027"]
    assert early["detail"] == {"name": "태오", "cited": ["P0024"], "spoken": False, "bySelf": True, "declared": []}


def test_a_voiceover_is_the_narrators_voice_held_to_the_first_mention():
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    b = fx.beat(script, "B10")
    b["text"], b["delivery"] = "그 사내의 이름은 태오였다.", "voiceover"
    result = _run(story_pack, script, paragraphs, glossary, brief)
    assert _f1(result, ar.KNOWLEDGE_NAME_EARLY) == []
    [early] = _f1(result, ar.KNOWLEDGE_MENTION_EARLY)  # before any mention at all: still a warning, it is heard
    assert early["subject"] == "B10" and early["severity"] == "warn" and early["paragraphs"] == ["P0027"]
    assert early["detail"]["spoken"] is True
    b["delivery"] = "spoken"
    result = _run(story_pack, script, paragraphs, glossary, brief)
    assert [f["code"] for f in _f1(result)] == [ar.KNOWLEDGE_NAME_EARLY]


# Review M-1: a doorway story written for these tests. 태오 is named by the narration at P0003 and says his name at
# P0006, so his first mention and his name reveal are three paragraphs apart.
_DOOR = ["하윤은 부엌에서 불을 지폈다.", "문밖에서 발소리가 들렸다.", "태오가 문을 열고 들어왔다.",
         "하윤은 낯선 사내를 바라보았다.", "사내는 한참 말이 없었다.", "“내 이름은 태오다.” 사내가 말했다."]
_DOOR_GLOSSARY = [{"name": "태오", "type": "CHARACTER", "variants": [{"id": "C_TAEO", "gender": "male"}]},
                  {"name": "하윤", "type": "CHARACTER", "variants": [{"id": "C_HAYUN", "gender": "female"}]}]
_DOOR_PACK = {"entities": [{"entity_id": "C_TAEO", "source_refs": ["P0003"]},
                           {"entity_id": "C_HAYUN", "source_refs": ["P0001"]}],
              "events": [{"event_id": "E1", "source_refs": ["P0003"]}, {"event_id": "E2", "source_refs": ["P0006"]}]}
_IN_SCENE = {"kind": "dialogue", "delivery": "spoken", "actor_refs": ["C_HAYUN"], "text": "“태오, 왔구나.”"}
_VOICES = {
    "in_scene": _IN_SCENE,
    "in_scene_visual_delivery": {**_IN_SCENE, "delivery": "visual"},
    "dialogue_voiceover": {"kind": "dialogue", "delivery": "voiceover", "actor_refs": ["C_HAYUN"],
                           "text": "그날 태오가 문을 열고 들어왔다."},
    "narration_voiceover": {"kind": "narration", "delivery": "voiceover", "actor_refs": ["C_TAEO"],
                            "text": "태오가 문을 열고 들어온다."},
    "visual": {"kind": "action", "delivery": "visual", "actor_refs": ["C_TAEO"], "text": "태오가 문을 열고 들어온다."},
}


def _door(voice, ref, tagged=False):
    paragraphs = [{"id": f"P{i:04d}", "text": t.replace("태오가", "C_TAEO가") if tagged and i == 3 else t}
                  for i, t in enumerate(_DOOR, 1)]
    beat = {"beat_id": "B1", "source_refs": [ref], **copy.deepcopy(_VOICES[voice])}
    script = {"scenes": [{"scene_id": "S1", "location_ref": "L_X", "beats": [beat]}]}
    result = _run(copy.deepcopy(_DOOR_PACK), script, paragraphs, copy.deepcopy(_DOOR_GLOSSARY),
                  {"purpose": "series_regular", "target_duration_sec": 30})
    assert result["failed"] == []
    return [(f["code"], f["severity"], f["paragraphs"]) for f in _f1(result) if f["code"].startswith("KNOWLEDGE")]


@pytest.mark.parametrize("tagged", [False, True])
@pytest.mark.parametrize("voice", ["dialogue_voiceover", "narration_voiceover"])
def test_m1_a_voiceover_naming_a_character_where_the_narration_names_him_is_not_early(voice, tagged):
    # the reviewer's repro: the narrator knows the name from the narration's first mention, not from the name line
    assert _door(voice, "P0003", tagged) == []
    assert _door(voice, "P0002", tagged) == []  # one paragraph before the first mention carries it (NEAR)
    assert _door(voice, "P0001", tagged) == [(ar.KNOWLEDGE_MENTION_EARLY, "warn", ["P0003"])]


@pytest.mark.parametrize("tagged", [False, True])
def test_m1_a_visual_beat_is_held_to_the_first_mention_as_a_note(tagged):
    assert _door("visual", "P0003", tagged) == [] and _door("visual", "P0002", tagged) == []
    assert _door("visual", "P0001", tagged) == [(ar.KNOWLEDGE_MENTION_EARLY, "info", ["P0003"])]


@pytest.mark.parametrize("tagged", [False, True])
@pytest.mark.parametrize("voice", ["in_scene", "in_scene_visual_delivery"])
def test_m1_a_line_in_the_scene_is_still_held_to_the_name_reveal(voice, tagged):
    # 하윤 hearing the narration's name is not 하윤 knowing it: a spoken "태오" before his name line stays a warning,
    # even on the paragraph where the narration names him
    early = [(ar.KNOWLEDGE_NAME_EARLY, "warn", ["P0006"])]
    for ref in ("P0001", "P0002", "P0003", "P0004"):
        assert _door(voice, ref, tagged) == early, ref
    assert _door(voice, "P0005", tagged) == [] and _door(voice, "P0006", tagged) == []


@pytest.mark.parametrize("voice", sorted(_VOICES))
def test_m1_no_beat_is_early_for_a_name_its_own_cited_paragraph_says_in_its_voice(voice):
    # a narrator or a stage direction: any mention in the cited paragraph; a line in the scene: the name spoken there
    in_scene = voice.startswith("in_scene")
    for tagged in (False, True):
        for i, text in enumerate(_DOOR, 1):
            says = "“" in text if in_scene else "태오" in text
            if says:
                assert _door(voice, f"P{i:04d}", tagged) == [], (voice, i, tagged)


def test_a_cold_open_that_already_showed_the_reveal_makes_nothing_early():
    story_pack, script, paragraphs, glossary, brief = _case("name_early")
    opening = copy.deepcopy(fx.beat(script, "B12"))
    opening["beat_id"] = "B00"
    script["scenes"][0]["beats"].insert(0, opening)
    assert _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.KNOWLEDGE_NAME_EARLY) == []


def test_reached_counts_only_earlier_beats_and_their_latest_paragraph():
    story_pack, script, paragraphs, glossary, brief = _case("name_early")
    opening = copy.deepcopy(fx.beat(script, "B10"))
    opening["beat_id"], opening["source_refs"] = "B00", ["P0001", "P0026"]  # reached P0026, still before P0027
    script["scenes"][0]["beats"].insert(0, opening)
    assert _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.KNOWLEDGE_NAME_EARLY)
    opening["source_refs"] = ["P0001", "P0027"]
    assert _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.KNOWLEDGE_NAME_EARLY) == []


def test_a_beat_without_known_paragraphs_neither_fires_nor_moves_the_story_on():
    story_pack, script, paragraphs, glossary, brief = _case("name_early")
    ghost = copy.deepcopy(fx.beat(script, "B12"))
    ghost["beat_id"], ghost["source_refs"] = "B00", ["P9999"]
    script["scenes"][0]["beats"].insert(0, ghost)
    found = _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.KNOWLEDGE_NAME_EARLY)
    assert [f["subject"] for f in found] == ["B11"]


@pytest.mark.parametrize("op", ["reorder", "defer", "merge", "compress", "visualize"])
def test_a_declared_move_on_the_beat_or_the_reveal_makes_it_a_note(op):
    for refs in (["P0024"], ["P0027"]):
        story_pack, script, paragraphs, glossary, brief = _case("name_early")
        script["adaptation_changes"] = [{"source_refs": refs, "operation": op, "reason": "도입"}]
        [early] = _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.KNOWLEDGE_NAME_EARLY)
        assert early["severity"] == "info" and early["detail"]["declared"] == [{"operation": op, "reason": "도입"}]


@pytest.mark.parametrize("op", ["keep", "omit"])
def test_other_declared_changes_do_not_excuse_it(op):
    story_pack, script, paragraphs, glossary, brief = _case("name_early")
    script["adaptation_changes"] = [{"source_refs": ["P0024", "P0027"], "operation": op, "reason": "x"}]
    [early] = _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.KNOWLEDGE_NAME_EARLY)
    assert early["severity"] == "warn" and early["detail"]["declared"] == []


def test_a_change_on_other_paragraphs_does_not_excuse_it():
    story_pack, script, paragraphs, glossary, brief = _case("name_early")
    script["adaptation_changes"] = [{"source_refs": ["P0025"], "operation": "reorder", "reason": "x"}]
    [early] = _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.KNOWLEDGE_NAME_EARLY)
    assert early["severity"] == "warn"


def _with_line(paragraphs, pid, text):
    return [{"id": p["id"], "text": text if p["id"] == pid else p["text"]} for p in paragraphs]


@pytest.mark.parametrize("line", ["“제 성함은 태오입니다.”", "“그래, 이름이 태오라고 했지.”"])
def test_other_name_lines_are_reveals(line):
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    paragraphs = _with_line(paragraphs, "P0027", line)
    assert _run(story_pack, script, paragraphs, glossary, brief)["adaptation"]["knowledge"]["nameReveals"] == {
        "태오": "P0027"}


def test_a_first_spoken_name_without_a_name_line_is_no_reveal():
    story_pack, script, paragraphs, glossary, brief = _case("name_early")
    paragraphs = _with_line(paragraphs, "P0027", "“태오다. 기억해 둬라.”")
    result = _run(story_pack, script, paragraphs, glossary, brief)
    assert result["adaptation"]["knowledge"]["nameReveals"] == {}
    [early] = _f1(result, ar.KNOWLEDGE_MENTION_EARLY)  # still mentioned before the text mentions him at all
    assert early["paragraphs"] == ["P0027"] and early["detail"]["name"] == "태오"


def test_a_name_line_that_names_someone_else_is_not_this_characters_reveal():
    # the sentence about a name must name the character: here it reveals 하윤 (first named in speech here), not 태오
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    paragraphs = _with_line(paragraphs, "P0027", "“태오다. 그 아이 이름은 하윤이지.”")
    assert _run(story_pack, script, paragraphs, glossary, brief)["adaptation"]["knowledge"]["nameReveals"] == {
        "하윤": "P0027"}


def test_a_name_said_in_narration_is_not_a_reveal():
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    paragraphs = _with_line(paragraphs, "P0027", "사내의 이름은 태오였다.")
    assert _run(story_pack, script, paragraphs, glossary, brief)["adaptation"]["knowledge"]["nameReveals"] == {}


def test_only_the_first_spoken_name_can_be_the_reveal():
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    paragraphs = _with_line(paragraphs, "P0025", "“태오가 왔다. 그 불, 나에게 넘겨라.”")
    assert _run(story_pack, script, paragraphs, glossary, brief)["adaptation"]["knowledge"]["nameReveals"] == {}


# --- knowledge timeline: first mentions -------------------------------------------------------------------------------


def test_an_item_spoken_of_before_the_text_mentions_it_is_a_warning():
    for tagged in (False, True):
        [early] = _f1(_run(*_case("mention_early", tagged=tagged)), ar.KNOWLEDGE_MENTION_EARLY)
        assert early["severity"] == "warn" and early["subject"] == "B09" and early["paragraphs"] == ["P0024"]
        assert early["detail"] == {"name": "은검", "cited": ["P0020"], "spoken": True, "bySelf": False,
                                   "declared": []}


def test_an_item_staged_in_a_visual_beat_before_the_text_mentions_it_is_a_note():
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    fx.beat(script, "B08")["text"] = "하윤이 은검을 쥐고 불꽃을 피운다."
    [early] = _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.KNOWLEDGE_MENTION_EARLY)
    assert early["severity"] == "info" and early["detail"]["spoken"] is False
    assert early["detail"]["cited"] == ["P0017", "P0018"]


def test_a_place_and_a_character_count_too():
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    fx.beat(script, "B02")["text"] = "윤아, 도겸이도 숲에 가니?"  # 도겸 first mentioned at P0004, B02 cites P0003
    assert _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.KNOWLEDGE_MENTION_EARLY) == []
    fx.beat(script, "B01")["text"] = "미라가 은검을 닦는다."  # P0001–P0002, 은검 at P0024
    fx.beat(script, "B02")["source_refs"] = ["P0002"]
    fx.beat(script, "B02")["text"] = "윤아, 도겸이는 오늘 안 오니?"  # 도겸 at P0004: P0002 is two before
    found = {(f["subject"], f["detail"]["name"]): f["severity"]
             for f in _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.KNOWLEDGE_MENTION_EARLY)}
    assert found == {("B01", "은검"): "info", ("B02", "도겸"): "warn"}


def test_a_name_nobody_in_the_glossary_has_is_ignored():
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    fx.beat(script, "B02")["text"] = "윤아, 엘리엇도 오니?"
    assert _f1(_run(story_pack, script, paragraphs, glossary, brief)) == []


def test_a_glossary_entity_the_text_never_mentions_is_ignored():
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    glossary.append({"name": "장터", "type": "LOCATION", "variants": [{"id": "L_MARKET"}]})
    fx.beat(script, "B02")["text"] = "윤아, 장터에 가니?"
    result = _run(story_pack, script, paragraphs, glossary, brief)
    assert "장터" not in result["adaptation"]["knowledge"]["firstMentions"] and _f1(result) == []


def test_first_mentions_skip_entities_of_other_kinds():
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    glossary.append({"name": "아침 햇살", "type": "TIME", "variants": [{"id": "T_MORNING"}]})
    known = _run(story_pack, script, paragraphs, glossary, brief)["adaptation"]["knowledge"]
    assert "아침 햇살" not in known["firstMentions"]


def test_a_declared_visualisation_makes_a_spoken_mention_a_note():
    story_pack, script, paragraphs, glossary, brief = _case("mention_early")
    script["adaptation_changes"] = [{"source_refs": ["P0020"], "operation": "visualize", "reason": "미리 보여 줌"}]
    [early] = _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.KNOWLEDGE_MENTION_EARLY)
    assert early["severity"] == "info" and early["detail"]["declared"][0]["operation"] == "visualize"


def test_a_beat_naming_two_early_things_reports_each_in_name_order():
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    fx.beat(script, "B09")["text"] = "태오가 은검을 들고 온대!"
    found = _f1(_run(story_pack, script, paragraphs, glossary, brief))
    assert [(f["code"], f["detail"]["name"]) for f in found] == [
        (ar.KNOWLEDGE_MENTION_EARLY, "은검"), (ar.KNOWLEDGE_NAME_EARLY, "태오")]


# --- knowledge timeline: lines said before their point ---------------------------------------------------------------


def test_a_line_from_a_later_paragraph_said_early_is_a_warning():
    for tagged in (False, True):
        result = _run(*_case("line_early", tagged=tagged))
        [early] = _f1(result, ar.KNOWLEDGE_LINE_EARLY)
        assert early["severity"] == "warn" and early["subject"] == "B02" and early["paragraphs"] == ["P0012"]
        assert early["detail"] == {"cited": ["P0003"], "lines": [{"line": "윤아, 네 아버지는 살아 있어.",
                                                                 "paragraph": "P0012"}], "declared": []}


def test_a_line_from_an_earlier_paragraph_is_not_early():
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    fx.beat(script, "B17")["text"] = "윤아, 오늘도 숲에 갈 거니?"  # P0003's line, said at P0039
    result = _run(story_pack, script, paragraphs, glossary, brief)
    assert [f["subject"] for f in result["findings"] if f["code"] == "DIALOGUE_FROM_OTHER_PARAGRAPH"] == ["B17"]
    assert _f1(result, ar.KNOWLEDGE_LINE_EARLY) == []


def test_a_line_from_a_later_paragraph_the_story_already_reached_is_not_early():
    story_pack, script, paragraphs, glossary, brief = _case("line_early")
    opening = copy.deepcopy(fx.beat(script, "B06"))
    opening["beat_id"] = "B00"
    script["scenes"][0]["beats"].insert(0, opening)
    assert _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.KNOWLEDGE_LINE_EARLY) == []
    opening["source_refs"] = ["P0011"]  # reached only P0011
    assert _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.KNOWLEDGE_LINE_EARLY)


def test_a_line_from_further_on_is_early_and_the_latest_cited_paragraph_decides():
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    b = fx.beat(script, "B03")
    b["text"] = "엄마가 아끼던 거잖아."  # P0010
    b["source_refs"] = ["P0004"]  # the dialogue check's window is P0003–P0005: P0010 is another paragraph
    [early] = _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.KNOWLEDGE_LINE_EARLY)
    assert early["paragraphs"] == ["P0010"] and early["detail"]["cited"] == ["P0004"]
    b["source_refs"] = ["P0004", "P0001"]  # the latest cited paragraph is still P0004
    assert _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.KNOWLEDGE_LINE_EARLY)


def test_a_line_one_paragraph_past_the_window_is_carried_with_it():
    findings = [{"code": "DIALOGUE_FROM_OTHER_PARAGRAPH", "subject": "B03",
                 "detail": {"cited": ["P0004"], "lines": [{"line": "x", "paragraph": "P0005"}]}}]
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    by_id, named = sc._glossary(glossary)
    index = {p["id"]: sc._mentions(p["text"], named, by_id) for p in paragraphs}
    found, _ = ar.knowledge(script, paragraphs, index, named, by_id, {}, findings)
    assert found == []
    findings[0]["detail"]["lines"][0]["paragraph"] = "P0006"
    found, _ = ar.knowledge(script, paragraphs, index, named, by_id, {}, findings)
    assert [f["code"] for f in found] == [ar.KNOWLEDGE_LINE_EARLY]


def test_malformed_dialogue_findings_are_skipped():
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    by_id, named = sc._glossary(glossary)
    index = {p["id"]: [] for p in paragraphs}
    findings = [
        {"code": "DIALOGUE_FROM_OTHER_PARAGRAPH", "subject": "B03", "detail": {"cited": [], "lines": []}},
        {"code": "DIALOGUE_FROM_OTHER_PARAGRAPH", "subject": "B99",
         "detail": {"cited": ["P0004"], "lines": [{"line": "x", "paragraph": "P0030"}]}},
        {"code": "DIALOGUE_FROM_OTHER_PARAGRAPH", "subject": "B03",
         "detail": {"cited": ["P0004"], "lines": ["x", {"line": "x", "paragraph": "P9999"}, {"line": "x"}]}},
        {"code": "DIALOGUE_CHANGED", "subject": "B03",
         "detail": {"cited": ["P0004"], "lines": [{"line": "x", "paragraph": "P0030"}]}},
    ]
    found, _ = ar.knowledge(script, paragraphs, index, named, by_id, {}, findings)
    assert found == []


def test_a_declared_merge_makes_an_early_line_a_note_with_each_reason_once():
    story_pack, script, paragraphs, glossary, brief = _case("line_early")
    script["adaptation_changes"] = [
        {"source_refs": ["P0003", "P0012"], "operation": "merge", "reason": "합침"},
        {"source_refs": ["P0012"], "operation": "compress", "reason": "줄임"},
    ]
    [early] = _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.KNOWLEDGE_LINE_EARLY)
    assert early["severity"] == "info"
    assert early["detail"]["declared"] == [{"operation": "merge", "reason": "합침"},
                                           {"operation": "compress", "reason": "줄임"}]


def test_the_record_lists_what_the_rules_used():
    result = _run(*_case("faithful"))
    assert set(result["adaptation"]) == {"rules", "coverage", "knowledge"}
    assert set(result["adaptation"]["coverage"]) == {"targetSec", "eventMinSec", "events", "moments", "capacity",
                                                      "requiredShown"}
    assert set(result["adaptation"]["knowledge"]) == {"nameReveals", "firstMentions"}


# --- remediation of the run-1 mutation survivors (MUTATION.md) -------------------------------------------------------


def test_the_stored_code_and_status_names_are_fixed():
    # stored in sourceChecks and later read by the page: renaming one is a change of stored data
    assert ar.CODES == ("LENGTH_COVERAGE_SHORT", "LENGTH_REQUIRED_OVER_TARGET", "KNOWLEDGE_NAME_EARLY",
                        "KNOWLEDGE_MENTION_EARLY", "KNOWLEDGE_LINE_EARLY")
    assert (ar.SHOWN, ar.LEFT_OUT, ar.DROPPED) == ("shown", "left_out", "dropped")


def test_the_rules_module_imports_no_provider_settings_or_storage():
    import ast

    tree = ast.parse(Path(ar.__file__).read_text(encoding="utf-8"))
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {
        a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names = {f"{n.module}.{a.name}" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
    assert imported == {"__future__", "math", "re", "typing", "app.core"}
    assert names - {"__future__.annotations", "typing.Any"} == {"app.core.rc3_duration", "app.core.rc3_source_checks"}


def test_a_place_spoken_of_before_the_text_mentions_it_is_a_warning():
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    glossary.append({"name": "개울", "type": "LOCATION", "variants": [{"id": "L_STREAM"}]})  # first at P0017
    fx.beat(script, "B02")["text"] = "윤아, 오늘도 개울에 갈 거니?"  # cites P0003
    result = _run(story_pack, script, paragraphs, glossary, brief)
    assert result["adaptation"]["knowledge"]["firstMentions"]["개울"] == "P0017"
    [early] = _f1(result, ar.KNOWLEDGE_MENTION_EARLY)
    assert (early["subject"], early["severity"], early["paragraphs"]) == ("B02", "warn", ["P0017"])


def test_an_event_cited_by_a_beat_that_does_not_name_it_is_shown():
    story_pack, script, paragraphs, glossary, brief = _case("faithful")
    for scene in script["scenes"]:
        for b in scene["beats"]:
            b["event_refs"] = []
    result = _run(story_pack, script, paragraphs, glossary, brief)
    assert [e["status"] for e in result["adaptation"]["coverage"]["events"]] == [ar.SHOWN] * 8
    assert _f1(result) == []


@pytest.mark.parametrize(("refs", "shown"), [(["P0016"], False), (["P0017"], True), (["P0019"], True),
                                              (["P0020"], False), (["P9999", "P0020"], False),
                                              (["P9999", "P0019"], True)])
def test_a_beat_naming_the_event_shows_it_only_from_the_next_paragraph(refs, shown):
    story_pack, script, paragraphs, glossary, brief = _case("event_dropped")  # E03 is P0018 alone
    fx.beat(script, "B09")["event_refs"] = ["E03"]
    fx.beat(script, "B09")["source_refs"] = refs
    result = _run(story_pack, script, paragraphs, glossary, brief)
    assert result["failed"] == []  # an unknown paragraph in a linked beat is skipped, never a crash
    status = {e["eventId"]: e["status"] for e in result["adaptation"]["coverage"]["events"]}["E03"]
    assert status == (ar.SHOWN if shown else ar.DROPPED)


def test_a_dialogue_beat_is_spoken_whatever_its_delivery_and_an_action_beat_is_not():
    story_pack, script, paragraphs, glossary, brief = _case("name_early")
    b = fx.beat(script, "B11")
    b["delivery"] = "visual"
    [early] = _f1(_run(story_pack, script, paragraphs, glossary, brief), ar.KNOWLEDGE_NAME_EARLY)
    assert early["detail"]["spoken"] is True and early["severity"] == "warn"
    b["kind"] = "action"
    result = _run(story_pack, script, paragraphs, glossary, brief)
    assert _f1(result, ar.KNOWLEDGE_NAME_EARLY) == []
    [note] = _f1(result, ar.KNOWLEDGE_MENTION_EARLY)  # a stage direction: the first mention, as a note
    assert note["severity"] == "info" and note["detail"]["spoken"] is False
