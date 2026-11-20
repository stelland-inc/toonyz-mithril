"""Audit P2 (folding in RC3-06 / RC3-13): integrity checks and evidence map for R1's StoryPack and R2's script (warn-only).

Regression cases come from real runs (tests/fixtures/rc3_source_checks/):
- ``sabangsin_runtime_444b36b9``: the local sandbox run of 2026-11-20. R2 drops the closing joke (P0087, "omit").
  R1 files the faceless boy under 백은호's child ID. 백은호 is named only in his own last line.
- ``sabangsin_paid_check``: the owner-approved paid check of 2026-11-20. R1 cites a malformed ``P0_072`` and lists a
  brother who is only talked about.
- ``rain_station_trailer_paid_check``: 비가 오면 열리는 역, trailer. Scene S01 is set on Platform 0 but opens in the
  station office.

The ``test_blind_spot_*`` tests pin down what these checks do NOT see, so nobody mistakes silence for a pass.
"""

import copy
import json
from pathlib import Path

import pytest

from app.core import rc3_script
from app.core import rc3_source_checks as sc

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "rc3_source_checks"


def _load(name):
    data = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    data["paragraphs"] = rc3_script.split_paragraphs(data["text"], rc3_script.PARAGRAPH_SPLIT_LINE)
    return data


def _check(fx, *, purpose=None, story_pack=None, script="keep"):
    return sc.check(
        story_pack if story_pack is not None else fx["storyPack"],
        fx["script"] if script == "keep" else script,
        fx["paragraphs"],
        fx["glossary"],
        {"purpose": purpose or fx["purpose"]},
    )


def _by_code(result, code, subject=None):
    return [f for f in result["findings"] if f["code"] == code and (subject is None or f["subject"] == subject)]


@pytest.fixture(scope="module")
def runtime():
    return _load("sabangsin_runtime_444b36b9")


@pytest.fixture(scope="module")
def paid():
    return _load("sabangsin_paid_check")


@pytest.fixture(scope="module")
def rain():
    return _load("rain_station_trailer_paid_check")


# --- regression: the runtime run of 2026-11-20 -----------------------------------------------------------------------


def test_runtime_missing_closing_joke_is_reported_as_the_ending_left_out(runtime):
    result = _check(runtime)
    [ending] = _by_code(result, "ENDING_LEFT_OUT")
    assert ending["severity"] == "warn"
    assert ending["paragraphs"] == ["P0087"]  # the "(계속)" marker after it is not story content
    assert ending["subject"] == "E01_010"
    assert ending["detail"]["declared"][0]["operation"] == "omit"
    assert "지각" in ending["detail"]["eventResult"]


def test_runtime_faceless_boy_under_baek_eunhos_child_id_is_reported_as_an_inference(runtime):
    result = _check(runtime)
    [boy] = _by_code(result, "CHARACTER_IDENTITY_INFERRED")
    assert boy["subject"] == "C_BAEK_EUNHO_PRETEEN"
    assert boy["severity"] == "warn"  # the script shows him
    assert boy["detail"]["name"] == "꿈속의 남자아이"
    assert boy["detail"]["glossaryName"] == "백은호"
    assert boy["detail"]["namedInNarration"] == []
    assert boy["detail"]["namedInDialogue"] == ["P0082"]  # "내 이름은 은호다, 백은호."
    assert boy["beats"] == ["S01_B01", "S01_B02", "S01_B03", "S01_B04", "S01_B05"]


def test_runtime_baek_eunho_named_only_in_his_own_line(runtime):
    result = _check(runtime)
    [eunho] = _by_code(result, "CHARACTER_NAMED_ONLY_IN_DIALOGUE")
    assert eunho["subject"] == "C_BAEK_EUNHO_PRESENT"
    assert eunho["paragraphs"] == ["P0082"]


def test_runtime_has_no_reference_or_place_findings(runtime):
    result = _check(runtime)
    codes = {f["code"] for f in result["findings"]}
    assert not codes & {"STORY_UNKNOWN_SOURCE", "STORY_DUPLICATE_ID", "STORY_ID_WRONG_KIND", "STORY_ID_DRIFT"}
    assert not codes & {"SCRIPT_UNKNOWN_SOURCE", "SCRIPT_UNKNOWN_ID", "CHANGE_UNKNOWN_SOURCE"}
    assert not codes & {"SCENE_PLACE_UNSUPPORTED", "SCENE_OPENS_UNPLACED", "SCENE_PLACE_MISMATCH"}
    # The warnings are exactly the problems the 2026-11-20 run has: the visualised narration that no beat shows,
    # 백은호 named only in his own line, the faceless boy, the dropped ending, and the dream recognised before he is
    # pushed away. The deferred prologue is a note (rules 2.2): it may be kept for a later episode.
    assert sorted(f["code"] for f in result["findings"] if f["severity"] == "warn") == [
        "CHANGE_NOT_APPLIED", "CHARACTER_IDENTITY_INFERRED",
        "CHARACTER_NAMED_ONLY_IN_DIALOGUE", "ENDING_LEFT_OUT", "ORDER_CHANGED",
    ]


def test_runtime_narin_is_not_flagged(runtime):
    # Her one note is the glossary's missing gender for the eight-year-old (an A1 gap), not the story reading.
    result = _check(runtime)
    assert [(f["code"], f["subject"]) for f in result["findings"] if f["subject"].startswith("C_NARIN")] == [
        ("GENDER_UNKNOWN", "C_NARIN_PRETEEN")
    ]


def test_runtime_ending_without_the_omit_entry_is_still_reported_and_shows_nothing_declared(runtime):
    script = copy.deepcopy(runtime["script"])
    script["adaptation_changes"] = [c for c in script["adaptation_changes"] if "P0087" not in c["source_refs"]]
    [ending] = _by_code(_check(runtime, script=script), "ENDING_LEFT_OUT")
    assert ending["severity"] == "warn" and ending["detail"]["declared"] == []


def test_runtime_dropping_the_prologue_entry_turns_a_declared_omission_into_an_undeclared_one(runtime):
    # The audit's RC3-13 contract test: a source event with no beat must appear in adaptation_changes.
    assert _by_code(_check(runtime), "EVENT_LEFT_OUT", "E01_001")[0]["severity"] == "info"
    script = copy.deepcopy(runtime["script"])
    script["adaptation_changes"] = [c for c in script["adaptation_changes"] if "P0003" not in c["source_refs"]]
    [dropped] = _by_code(_check(runtime, script=script), "EVENT_DROPPED", "E01_001")
    assert dropped["severity"] == "warn"
    assert dropped["paragraphs"] == ["P0003", "P0004", "P0005"]


def test_runtime_as_a_trailer_does_not_ask_for_the_ending(runtime):
    result = _check(runtime, purpose="trailer")
    assert not _by_code(result, "ENDING_LEFT_OUT")
    assert not _by_code(result, "TRAILER_SHOWS_ENDING")
    assert result["purpose"] == "trailer"


# --- regression: the paid check of 2026-11-20 ------------------------------------------------------------------------


def test_paid_malformed_paragraph_reference_is_reported(paid):
    [bad] = _by_code(_check(paid), "STORY_UNKNOWN_SOURCE")
    assert bad["subject"] == "E01_10_NARIN_DENIAL"
    assert bad["paragraphs"] == ["P0_072"]
    assert bad["detail"]["kind"] == "event"


def test_paid_brother_only_talked_about_is_reported_and_warns_once_the_script_shows_him(paid):
    [brother] = _by_code(_check(paid), "CHARACTER_NOT_NAMED", "C_BOYS_BROTHER_CHILD")
    assert brother["severity"] == "info" and brother["beats"] == []
    script = copy.deepcopy(paid["script"])
    script["scenes"][0]["beats"][0]["actor_refs"].append("C_BOYS_BROTHER_CHILD")
    [shown] = _by_code(_check(paid, script=script), "CHARACTER_NOT_NAMED", "C_BOYS_BROTHER_CHILD")
    assert shown["severity"] == "warn" and shown["beats"] == ["S01_B01"]


def test_paid_faceless_boy_is_reported_there_too(paid):
    [boy] = _by_code(_check(paid), "CHARACTER_IDENTITY_INFERRED")
    assert boy["subject"] == "C_EUNHO_CHILD" and boy["detail"]["glossaryName"] == "백은호"


# --- regression: 비가 오면 열리는 역 (trailer) -------------------------------------------------------------------------


def test_rain_station_office_beat_under_platform_zero_is_reported(rain):
    result = _check(rain)
    [opening] = _by_code(result, "SCENE_OPENS_UNPLACED")
    assert opening["subject"] == "S01"
    assert opening["beats"] == ["S01_B01"]
    assert opening["paragraphs"] == ["P0005"]  # "역 안에는 청소 기계 소리만"
    assert opening["detail"]["place"] == "0번 승강장"


def test_rain_new_crosswalk_scene_passes_and_the_trailer_may_leave_the_ending_out(rain):
    result = _check(rain)
    assert not [f for f in result["findings"] if f["subject"] == "S03"]
    assert not _by_code(result, "ENDING_LEFT_OUT")
    # Besides the station office: P0033 declared left out but used, and two undeclared reorders.
    assert sorted(f["code"] for f in result["findings"] if f["severity"] == "warn") == [
        "CHANGE_CONTRADICTED", "ORDER_CHANGED", "ORDER_CHANGED", "SCENE_OPENS_UNPLACED",
    ]


def test_rain_as_a_regular_episode_reports_the_missing_resolution(rain):
    [ending] = _by_code(_check(rain, purpose="series_regular"), "ENDING_LEFT_OUT")
    assert ending["severity"] == "warn"
    assert ending["paragraphs"][0] == "P0034" and ending["paragraphs"][-1] == "P0038"
    assert ending["detail"]["declared"][0]["operation"] == "omit"


# --- blind spots: what the checks cannot see -------------------------------------------------------------------------


def test_blind_spot_a_changed_tone_inside_a_kept_paragraph_is_not_seen(runtime):
    # R2 keeps P0087 but turns the joke into fear. The paragraph is covered, so nothing is reported.
    script = copy.deepcopy(runtime["script"])
    script["scenes"][-1]["beats"][-1]["source_refs"] = ["P0087"]
    script["scenes"][-1]["beats"][-1]["text"] = "나린이 공포에 질린 얼굴로 주저앉는다."
    result = _check(runtime, script=script)
    assert not _by_code(result, "ENDING_LEFT_OUT")


def test_blind_spot_an_identity_the_tagger_wrote_into_the_text_is_taken_as_evidence(runtime):
    # In legacy (rewritten) text, A2 itself wrote the boy's ID into the narration. The check trusts tags.
    tagged = copy.deepcopy(runtime)
    for p in tagged["paragraphs"]:
        if p["id"] in ("P0010", "P0014"):
            p["text"] = p["text"].replace("남자아이는", "C_BAEK_EUNHO_PRETEEN는", 1)
    assert not _by_code(_check(tagged), "CHARACTER_IDENTITY_INFERRED")


def test_blind_spot_a_place_named_to_say_it_is_not_there_still_counts(rain):
    # P0008 "역에는 L_PLATFORM_ZERO이 없었다" (and the CCTV screen): S01_B03 counts as placed.
    result = _check(rain)
    assert "S01_B03" not in [b for f in result["findings"] for b in f["beats"]]


def test_blind_spot_an_invented_detail_inside_an_event_is_not_seen(runtime):
    pack = copy.deepcopy(runtime["storyPack"])
    pack["events"][2]["result"] += " 남자아이는 문을 닫아주고 사라진다."
    assert _check(runtime, story_pack=pack)["findings"] == _check(runtime)["findings"]


# --- rules on small inputs -------------------------------------------------------------------------------------------

GLOSSARY = [
    {"name": "나린", "type": "CHARACTER", "variants": [{"id": "C_NARIN_PRESENT"}, {"id": "C_NARIN_CHILD"}]},
    {"name": "수아", "type": "CHARACTER", "variants": [{"id": "C_SUA_PRESENT"}]},
    {"name": "한겨울", "type": "CHARACTER", "variants": [{"id": "C_HANGYEOUL_PRESENT"}]},
    {"name": "나린의 자취방", "type": "LOCATION", "variants": [{"id": "L_STUDIO"}]},
    {"name": "학교 운동장", "type": "LOCATION", "variants": [{"id": "L_SCHOOLYARD"}]},
]


def _paragraphs(*texts):
    return [{"id": f"P{i:04d}", "text": t} for i, t in enumerate(texts, start=1)]


def _pack(entities=(), locations=(), events=()):
    return {"entities": list(entities), "locations": list(locations), "events": list(events), "unknowns": []}


def _entity(eid, refs, name="이름"):
    return {"entity_id": eid, "source_refs": list(refs), "facts": "f", "display_name": name}


def _location(lid, refs, facts="장소."):
    return {"location_id": lid, "source_refs": list(refs), "facts": facts}


def _event(eid, refs):
    return {"event_id": eid, "source_refs": list(refs), "cause": "c", "result": "r", "knowledge_state": "k"}


def _beat(bid, refs, actors=(), kind="action", events=()):
    return {"beat_id": bid, "kind": kind, "actor_refs": list(actors), "text": "t",
            "delivery": "spoken" if kind == "dialogue" else "visual", "source_refs": list(refs),
            "event_refs": list(events)}


def _scene(sid, place, beats):
    return {"scene_id": sid, "location_ref": place, "time_context": "t", "purpose": "p",
            "estimated_duration_sec": 5.0, "beats": beats}


def _script(scenes, changes=()):
    return {"scenes": scenes, "adaptation_changes": list(changes)}


def test_a_name_inside_quotes_and_a_dash_led_line_are_dialogue():
    paragraphs = _paragraphs("“한겨울은 죽었어요.”", "-수아, 넌 어디야?", "그녀가 웃었다.")
    pack = _pack(entities=[_entity("C_HANGYEOUL_PRESENT", ["P0001"], "한겨울"),
                           _entity("C_SUA_PRESENT", ["P0002"], "수아")])
    result = sc.check(pack, None, paragraphs, GLOSSARY)
    assert {f["subject"]: f["code"] for f in result["findings"]} == {
        "C_HANGYEOUL_PRESENT": "CHARACTER_NAMED_ONLY_IN_DIALOGUE",
        "C_SUA_PRESENT": "CHARACTER_NAMED_ONLY_IN_DIALOGUE",
    }
    assert result["coverage"] is None  # no script: R1 checks only


def test_a_name_or_its_id_in_narration_is_enough():
    paragraphs = _paragraphs("나린은 웃었다.", "C_SUA_PRESENT가 들어왔다.", "“수아야!”")
    pack = _pack(entities=[_entity("C_NARIN_PRESENT", ["P0001"]), _entity("C_SUA_PRESENT", ["P0003"])])
    assert sc.check(pack, None, paragraphs, GLOSSARY)["findings"] == []


def test_inference_is_reported_only_for_someone_never_named_in_the_narration():
    paragraphs = _paragraphs("수아가 들어왔다.", "소녀가 웃었다.", "“한겨울이에요.”", "여자가 고개를 숙였다.")
    pack = _pack(entities=[_entity("C_SUA_PRESENT", ["P0002"]), _entity("C_HANGYEOUL_PRESENT", ["P0004"])])
    result = sc.check(pack, None, paragraphs, GLOSSARY)
    # 수아 is named in narration elsewhere: linking "소녀" to her is ordinary reading.
    assert [(f["subject"], f["code"]) for f in result["findings"]] == [
        ("C_HANGYEOUL_PRESENT", "CHARACTER_IDENTITY_INFERRED")
    ]


def test_references_ids_and_kinds():
    paragraphs = _paragraphs("나린은 웃었다.")
    pack = _pack(
        entities=[_entity("C_NARIN_PRESENT", ["P0001", "P9999"]), _entity("C_NARIN_PRESENT", ["P0001"]),
                  _entity("L_STUDIO", ["P0001"])],
        locations=[_location("C_SUA_PRESENT", ["P0001"]), _location("L_NEW_ALLEY", ["P0001"]),
                   _location("L_MARKET", ["P0001"], "시장.")],
    )
    result = sc.check(pack, None, paragraphs, GLOSSARY)
    found = sorted((f["code"], f["subject"]) for f in result["findings"])
    assert found == [
        ("STORY_DUPLICATE_ID", "C_NARIN_PRESENT"),
        ("STORY_ID_NOT_IN_GLOSSARY", "L_MARKET"),  # L_NEW_ALLEY is declared new: no finding
        ("STORY_ID_WRONG_KIND", "C_SUA_PRESENT"),
        ("STORY_ID_WRONG_KIND", "L_STUDIO"),
        ("STORY_UNKNOWN_SOURCE", "C_NARIN_PRESENT"),
    ]


def test_a_known_person_under_a_new_id_is_drift_but_a_relative_is_not():
    paragraphs = _paragraphs("어린 나린이 웃었다. 수아 엄마가 왔다.")
    pack = _pack(entities=[_entity("C_NARIN_YOUNG", ["P0001"], "어린 나린"),
                           _entity("C_SUA_MOTHER", ["P0001"], "수아 엄마")])
    result = sc.check(pack, None, paragraphs, GLOSSARY)
    [drift] = _by_code(result, "STORY_ID_DRIFT")
    assert drift["subject"] == "C_NARIN_YOUNG" and drift["detail"]["glossaryIds"] == ["C_NARIN_PRESENT", "C_NARIN_CHILD"]
    [new] = _by_code(result, "STORY_ID_NOT_IN_GLOSSARY")
    assert new["subject"] == "C_SUA_MOTHER" and new["severity"] == "info"


def test_place_named_with_a_particle_counts_and_a_longer_word_does_not():
    # Four lines apart, so the lead-in window around the second scene does not reach the first line.
    paragraphs = _paragraphs("나린은 자취방에서 일어났다.", "하나.", "둘.", "셋.", "넷.", "자취방촌 골목이 조용했다.")
    pack = _pack(locations=[_location("L_STUDIO", [])])
    named = sc.check(pack, _script([_scene("S1", "L_STUDIO", [_beat("B1", ["P0001"])])]), paragraphs, GLOSSARY)
    assert not [f for f in named["findings"] if f["code"].startswith("SCENE")]
    longer = sc.check(pack, _script([_scene("S1", "L_STUDIO", [_beat("B1", ["P0006"])])]), paragraphs, GLOSSARY)
    assert _by_code(longer, "SCENE_PLACE_UNSUPPORTED")[0]["paragraphs"] == ["P0006"]


def test_a_beat_whose_text_names_another_place_is_a_mismatch():
    paragraphs = _paragraphs("나린은 자취방에서 일어났다.", "나린은 학교 운동장으로 뛰어나갔다.")
    pack = _pack(locations=[_location("L_STUDIO", []), _location("L_SCHOOLYARD", [])])
    script = _script([_scene("S1", "L_STUDIO", [_beat("B1", ["P0001"]), _beat("B2", ["P0002"])])])
    [mismatch] = _by_code(sc.check(pack, script, paragraphs, GLOSSARY), "SCENE_PLACE_MISMATCH")
    assert mismatch["beats"] == ["B2"] and mismatch["detail"]["otherPlaces"] == ["학교 운동장"]


def test_a_place_mentioned_only_in_dialogue_is_not_where_the_beat_is():
    paragraphs = _paragraphs("나린은 자취방에서 일어났다.", "“학교 운동장으로 와.”")
    pack = _pack(locations=[_location("L_STUDIO", [])])
    script = _script([_scene("S1", "L_STUDIO", [_beat("B1", ["P0001"]), _beat("B2", ["P0002"], kind="dialogue",
                                                                              actors=["C_NARIN_PRESENT"])])])
    assert not [f for f in sc.check(pack, script, paragraphs, GLOSSARY)["findings"] if f["code"].startswith("SCENE")]


def test_scene_place_window_and_continuation():
    paragraphs = _paragraphs("나린의 자취방.", "아침이었다.", "알람이 울렸다.", "나린이 일어났다.", "물을 마셨다.",
                             "창밖을 보았다.", "옷을 입었다.")
    pack = _pack(locations=[_location("L_STUDIO", [])])
    near = _script([_scene("S1", "L_STUDIO", [_beat("B1", ["P0003"])])])  # named 2 paragraphs before
    assert not _by_code(sc.check(pack, near, paragraphs, GLOSSARY), "SCENE_PLACE_UNSUPPORTED")
    far = _script([_scene("S1", "L_STUDIO", [_beat("B1", ["P0006"])])])  # named 5 paragraphs before
    assert _by_code(sc.check(pack, far, paragraphs, GLOSSARY), "SCENE_PLACE_UNSUPPORTED")
    continued = _script([_scene("S1", "L_STUDIO", [_beat("B1", ["P0001"])]),
                         _scene("S2", "L_STUDIO", [_beat("B2", ["P0007"])])])
    assert not _by_code(sc.check(pack, continued, paragraphs, GLOSSARY), "SCENE_PLACE_UNSUPPORTED")


def test_an_opening_beat_of_pure_dialogue_is_not_unplaced():
    paragraphs = _paragraphs("“일어나!”", "나린은 자취방에서 일어났다.", "알람이 울렸다.")
    pack = _pack(locations=[_location("L_STUDIO", [])])
    speech_first = _script([_scene("S1", "L_STUDIO", [_beat("B1", ["P0001"]), _beat("B2", ["P0002"])])])
    assert not _by_code(sc.check(pack, speech_first, paragraphs, GLOSSARY), "SCENE_OPENS_UNPLACED")
    silent_first = _script([_scene("S1", "L_STUDIO", [_beat("B1", ["P0003"]), _beat("B2", ["P0002"])])])
    assert _by_code(sc.check(pack, silent_first, paragraphs, GLOSSARY), "SCENE_OPENS_UNPLACED")[0]["beats"] == ["B1"]


def test_r1_citation_supports_a_new_place():
    paragraphs = _paragraphs("두 사람은 횡단보도 앞에 섰다.", "비가 내렸다.")
    pack = _pack(locations=[_location("L_NEW_CROSSWALK", ["P0001"], "작은 횡단보도 앞.")])
    cited = _script([_scene("S1", "L_NEW_CROSSWALK", [_beat("B1", ["P0001"])])])
    assert not [f for f in sc.check(pack, cited, paragraphs, GLOSSARY)["findings"] if f["code"].startswith("SCENE")]
    pack["locations"][0]["source_refs"] = []
    [unsupported] = _by_code(sc.check(pack, cited, paragraphs, GLOSSARY), "SCENE_PLACE_UNSUPPORTED")
    assert unsupported["detail"]["place"] == "작은 횡단보도 앞"


def test_events_covered_left_out_or_dropped_and_event_ids_in_change_refs():
    paragraphs = _paragraphs("하나.", "둘.", "셋.", "넷.", "(계속)")
    pack = _pack(events=[_event("E1", ["P0001"]), _event("E2", ["P0002"]), _event("E3", ["P0003"]),
                         _event("E4", ["P0004"])], locations=[_location("L_NEW_X", ["P0001"])])
    script = _script([_scene("S1", "L_NEW_X", [_beat("B1", ["P0001"]), _beat("B4", ["P0004"])])],
                     changes=[{"source_refs": ["E2"], "operation": "omit", "reason": "짧게"}])
    result = sc.check(pack, script, paragraphs, GLOSSARY)
    assert [(f["code"], f["subject"]) for f in result["findings"] if f["stage"] == "script"] == [
        ("EVENT_DROPPED", "E3"),
        ("EVENT_LEFT_OUT", "E2"),
    ]
    # The change names E2, which stands for its paragraph: P0002 is declared, not unaccounted for.
    assert result["coverage"] == {"contentParagraphs": 4, "citedByBeats": 2, "declaredOnly": 1, "neither": 1}


def test_a_short_tail_no_one_marked_as_story_is_only_info():
    paragraphs = _paragraphs("하나.", "그렇게 밤이 깊어갔다.")
    pack = _pack(events=[_event("E1", ["P0001"])])
    script = _script([_scene("S1", "L_X", [_beat("B1", ["P0001"])])])
    [ending] = _by_code(sc.check(pack, script, paragraphs, GLOSSARY), "ENDING_LEFT_OUT")
    assert ending["severity"] == "info" and ending["paragraphs"] == ["P0002"]


def test_a_trailer_that_reaches_the_last_paragraph_is_noted():
    paragraphs = _paragraphs("하나.", "끝났다.", "- 끝 -")
    pack = _pack(events=[_event("E1", ["P0001", "P0002"])], locations=[_location("L_NEW_X", ["P0001"])])
    script = _script([_scene("S1", "L_NEW_X", [_beat("B1", ["P0001", "P0002"])])])
    result = sc.check(pack, script, paragraphs, GLOSSARY, {"purpose": "trailer"})
    assert [(f["code"], f["severity"]) for f in result["findings"]] == [("TRAILER_SHOWS_ENDING", "info")]
    assert sc.check(pack, script, paragraphs, GLOSSARY, {"purpose": "series_final"})["findings"] == []


def test_findings_list_warnings_first_and_count_them():
    paragraphs = _paragraphs("하나.", "둘.")
    pack = _pack(events=[_event("E1", ["P0001"]), _event("E2", ["P0002"], )],
                 locations=[_location("L_MARKET", ["P0001"])])
    script = _script([_scene("S1", "L_MARKET", [_beat("B1", ["P0001"])])],
                     changes=[{"source_refs": ["P0002"], "operation": "omit", "reason": "r"}])
    result = sc.check(pack, script, paragraphs, GLOSSARY)
    severities = [f["severity"] for f in result["findings"]]
    assert severities == sorted(severities, key=lambda s: s != "warn")
    assert result["counts"] == {"warn": severities.count("warn"), "info": severities.count("info"),
                                "candidate": len(result["candidates"])}
    assert result["version"] == sc.VERSION


def test_text_tagged_with_an_older_id_still_names_the_person():
    # Runs whose text carries an ID the glossary no longer has: the token itself is evidence for that entity.
    glossary = [{"name": "엘리사", "type": "CHARACTER", "variants": [{"id": "C_ELISA_2_PRESENT"}]}]
    paragraphs = _paragraphs("C_ELISA_PRESENT는 부유하고 있었다.")
    pack = _pack(entities=[_entity("C_ELISA_PRESENT", ["P0001"], "엘리사")])
    result = sc.check(pack, None, paragraphs, glossary)
    assert [f["code"] for f in result["findings"]] == ["STORY_ID_DRIFT"]


# --- P2 integrity: references, IDs and the declared-changes ledger ----------------------------------------------------


def test_runtime_declared_deferral_and_visualisation_that_no_beat_shows(runtime):
    found = {f["detail"]["operation"]: f for f in _by_code(_check(runtime), "CHANGE_NOT_APPLIED")}
    defer, visualize = found["defer"], found["visualize"]
    assert defer["paragraphs"] == ["P0003", "P0004", "P0005"]
    assert visualize["severity"] == "warn" and "P0023" in visualize["paragraphs"]
    # Deferred to a later episode is as likely as later in this one: a note, worded as a deferral.
    assert defer["severity"] == "info" and defer["detail"]["variant"] == "defer"
    assert defer["layer"] == visualize["layer"] == "integrity"


def test_rain_paragraph_declared_left_out_but_used_by_two_beats(rain):
    [used] = _by_code(_check(rain), "CHANGE_CONTRADICTED")
    assert used["subject"] == "change:3"
    assert used["beats"] == ["S03_B02", "S03_B04"] and used["paragraphs"] == ["P0033"]


def test_script_references_ids_and_change_sources():
    paragraphs = _paragraphs("하나.", "둘.")
    pack = _pack(entities=[_entity("C_SUA_PRESENT", ["P0001"], "수아")], locations=[_location("L_NEW_X", ["P0001"])],
                 events=[_event("E1", ["P0001"])])
    beat = _beat("B1", ["P0001", "P0009"], actors=["C_SUA_PRESENT", "C_GHOST"], events=["E1", "E9"])
    script = _script([_scene("S1", "L_NOPE", [beat])],
                     changes=[{"source_refs": ["E1", "P0077"], "operation": "omit", "reason": "r"}])
    found = {(f["code"], f["subject"], tuple(f["detail"].get("ids") or f["paragraphs"]))
             for f in sc.check(pack, script, paragraphs, GLOSSARY)["findings"] if f["layer"] == "integrity"}
    assert found == {
        ("SCRIPT_UNKNOWN_ID", "S1", ("L_NOPE",)),
        ("SCRIPT_UNKNOWN_SOURCE", "B1", ("P0009",)),
        ("SCRIPT_UNKNOWN_ID", "B1", ("C_GHOST",)),
        ("SCRIPT_UNKNOWN_ID", "B1", ("E9",)),
        ("CHANGE_UNKNOWN_SOURCE", "change:0", ("P0077",)),  # an event ID in a change is allowed
        # ... and stands for its paragraphs: E1 is P0001, which B1 still uses.
        ("CHANGE_CONTRADICTED", "change:0", ("P0001",)),
    }


def test_ledger_accepts_changes_that_were_made():
    paragraphs = _paragraphs("하나.", "둘.", "셋.")
    pack = _pack(locations=[_location("L_NEW_X", ["P0001"])])
    script = _script([_scene("S1", "L_NEW_X", [_beat("B1", ["P0001", "P0002"])])],
                     changes=[{"source_refs": ["P0001", "P0002"], "operation": "merge", "reason": "r"},
                              {"source_refs": ["P0003"], "operation": "omit", "reason": "r"}])
    assert not [f for f in sc.check(pack, script, paragraphs, GLOSSARY)["findings"] if f["code"].startswith("CHANGE_")]


# --- P2 evidence: order -------------------------------------------------------------------------------------------------


def test_runtime_recognising_the_dream_before_pushing_him_away_is_an_undeclared_reorder(runtime):
    [moved] = _by_code(_check(runtime), "ORDER_CHANGED")
    assert moved["subject"] == "S03_B09" and moved["beats"] == ["S03_B08", "S03_B09"]
    assert moved["detail"]["afterParagraph"] == "P0066" and moved["paragraphs"] == ["P0061"]


def test_order_tolerates_one_paragraph_back_and_declared_moves():
    paragraphs = _paragraphs(*[f"문단 {i}." for i in range(1, 7)])
    pack = _pack(locations=[_location("L_NEW_X", ["P0001"])])
    beats = [_beat("B1", ["P0004"]), _beat("B2", ["P0003"]), _beat("B3", ["P0001"])]
    result = sc.check(pack, _script([_scene("S1", "L_NEW_X", beats)]), paragraphs, GLOSSARY)
    assert [(f["subject"], f["detail"]["after"]) for f in _by_code(result, "ORDER_CHANGED")] == [("B3", "B2")]
    assert result["evidence"]["B3"]["orderBack"] and not result["evidence"]["B2"]["orderBack"]
    declared = _script([_scene("S1", "L_NEW_X", beats)],
                       changes=[{"source_refs": ["P0001"], "operation": "reorder", "reason": "r"}])
    assert not _by_code(sc.check(pack, declared, paragraphs, GLOSSARY), "ORDER_CHANGED")


# --- P2 evidence: dialogue ----------------------------------------------------------------------------------------------

TALK = _paragraphs("“나는 내일 학교에 꼭 갈 거야.”", "수아가 말했다.", "“절대 혼자 가지 마.”", "하나.", "둘.",
                   "“비밀은 지하실에 있어.”")
TALK_PACK = _pack(entities=[_entity("C_SUA_PRESENT", ["P0002"], "수아")], locations=[_location("L_NEW_X", ["P0001"])])


def _say(text, refs, changes=()):
    beat = _beat("B1", refs, actors=["C_SUA_PRESENT"], kind="dialogue")
    beat["text"] = text
    return sc.check(TALK_PACK, _script([_scene("S1", "L_NEW_X", [beat])], changes), TALK, GLOSSARY)


def _dialogue_codes(result):
    return [(f["code"], f["severity"]) for f in result["findings"] if f["code"].startswith("DIALOGUE")]


def test_dialogue_kept_when_contained_near_identical_or_only_trimmed():
    for text in ("나는 내일 학교에 꼭 갈 거야.", "학교에 꼭 갈 거야.", "나는 내일 학교에 갈 거야."):
        result = _say(text, ["P0001"])
        assert _dialogue_codes(result) == [] and result["evidence"]["B1"]["dialogue"] == "kept", text


def test_a_line_keeping_only_a_few_words_of_a_long_one_is_changed_not_trimmed():
    paragraphs = _paragraphs("“오늘 밤 우리 모두 함께 시장에 가서 맛있는 저녁을 먹자.”")
    assert _dialogue_codes(_say_in(paragraphs, "오늘 시장 가.", ["P0001"])) == [("DIALOGUE_CHANGED", "warn")]


def test_dialogue_changed_warns_unless_a_merge_or_compression_was_declared():
    assert _dialogue_codes(_say("나는 모레 학교에 꼭 갈 거야.", ["P0001"])) == [("DIALOGUE_CHANGED", "warn")]
    compressed = [{"source_refs": ["P0001"], "operation": "compress", "reason": "r"}]
    assert _dialogue_codes(_say("나는 모레 학교에 꼭 갈 거야.", ["P0001"], compressed)) == [("DIALOGUE_CHANGED", "info")]
    kept = [{"source_refs": ["P0001"], "operation": "keep", "reason": "r"}]
    assert _dialogue_codes(_say("나는 모레 학교에 꼭 갈 거야.", ["P0001"], kept)) == [("DIALOGUE_CHANGED", "warn")]


def test_dialogue_new_flipped_and_from_another_paragraph():
    assert _dialogue_codes(_say("우리 내일 바다에 가자.", ["P0001"])) == [("DIALOGUE_NOT_IN_SOURCE", "warn")]
    assert _dialogue_codes(_say("혼자 가도 돼.", ["P0003"])) == [("DIALOGUE_MEANING_FLIPPED", "warn")]
    # Taking words out is a trim only when no "no" goes with them: dropping 절대 … 지 마 flips the line.
    flip = _paragraphs("“절대 혼자서 그 길로 가지 마.”")
    beat = _beat("B1", ["P0001"], actors=["C_SUA_PRESENT"], kind="dialogue")
    beat["text"] = "혼자서 그 길로 가."
    trimmed = sc.check(TALK_PACK, _script([_scene("S1", "L_NEW_X", [beat])]), flip, GLOSSARY)
    assert _dialogue_codes(trimmed) == [("DIALOGUE_MEANING_FLIPPED", "warn")]
    [other] = _by_code(_say("비밀은 지하실에 있어.", ["P0001"]), "DIALOGUE_FROM_OTHER_PARAGRAPH")
    assert other["paragraphs"] == ["P0006"] and other["detail"]["cited"] == ["P0001"]


def test_dialogue_not_in_source_warns_even_under_a_declared_merge():
    merged = [{"source_refs": ["P0001"], "operation": "merge", "reason": "r"}]
    assert _dialogue_codes(_say("우리 내일 바다에 가자.", ["P0001"], merged)) == [("DIALOGUE_NOT_IN_SOURCE", "warn")]


def test_a_quoted_line_inside_double_quotes_keeps_its_single_quotes():
    paragraphs = _paragraphs("“보고 싶었어. ‘자격’을 만드느라 늦었어.”")
    beat = _beat("B1", ["P0001"], actors=["C_SUA_PRESENT"], kind="dialogue")
    beat["text"] = "‘자격’을 만드느라 늦었어."
    result = sc.check(TALK_PACK, _script([_scene("S1", "L_NEW_X", [beat])]), paragraphs, GLOSSARY)
    assert _dialogue_codes(result) == []


# --- P2 evidence: key lines -----------------------------------------------------------------------------------------


def test_a_line_r1_quotes_or_a_name_given_must_reach_a_dialogue_beat():
    paragraphs = _paragraphs("“약속대로 돌아왔어.”", "그가 웃었다.", "“내 이름은 수아야.”", "끝.")
    event = dict(_event("E1", ["P0002"]), result='그는 "약속대로 돌아왔어."라고 말한다.')
    pack = _pack(entities=[_entity("C_SUA_PRESENT", ["P0003"], "수아")], locations=[_location("L_NEW_X", ["P0002"])],
                 events=[event])
    silent = _script([_scene("S1", "L_NEW_X", [_beat("B1", ["P0002"]), _beat("B2", ["P0004"])])])
    dropped = _by_code(sc.check(pack, silent, paragraphs, GLOSSARY), "LINE_DROPPED")
    assert [(f["subject"], f["detail"]["why"]) for f in dropped] == [("P0001", "story"), ("P0003", "name")]

    said = copy.deepcopy(silent)
    for bid, text, ref in (("B3", "약속대로 돌아왔어.", "P0001"), ("B4", "내 이름은 수아.", "P0003")):
        line = _beat(bid, [ref], actors=["C_SUA_PRESENT"], kind="dialogue")
        line["text"] = text
        said["scenes"][0]["beats"].append(line)
    assert not _by_code(sc.check(pack, said, paragraphs, GLOSSARY), "LINE_DROPPED")

    declared = copy.deepcopy(silent)
    declared["adaptation_changes"] = [{"source_refs": ["P0001"], "operation": "omit", "reason": "r"}]
    assert [f["subject"] for f in _by_code(sc.check(pack, declared, paragraphs, GLOSSARY), "LINE_DROPPED")] == ["P0003"]
    assert not _by_code(sc.check(pack, silent, paragraphs, GLOSSARY, {"purpose": "trailer"}), "LINE_DROPPED")


# --- P2 evidence: identity, kinship, gender -------------------------------------------------------------------------


def test_an_inferred_identity_named_on_screen_is_an_early_reveal():
    paragraphs = _paragraphs("수아가 들어왔다.", "소녀가 웃었다.", "“한겨울이에요.”")
    pack = _pack(entities=[_entity("C_HANGYEOUL_PRESENT", ["P0002"], "한겨울")], locations=[_location("L_NEW_X", ["P0001"])])
    shown = _beat("B1", ["P0002"], actors=["C_HANGYEOUL_PRESENT"])
    shown["text"] = "한겨울이 웃는다."
    [early] = _by_code(sc.check(pack, _script([_scene("S1", "L_NEW_X", [shown])]), paragraphs, GLOSSARY), "REVEAL_IN_TEXT")
    assert early["subject"] == "C_HANGYEOUL_PRESENT" and early["beats"] == ["B1"]
    shown["text"] = "소녀가 웃는다."
    assert not _by_code(sc.check(pack, _script([_scene("S1", "L_NEW_X", [shown])]), paragraphs, GLOSSARY),
                        "REVEAL_IN_TEXT")


def test_a_kinship_word_needs_that_relation_somewhere_in_the_source():
    paragraphs = _paragraphs("수아의 아빠가 왔다.", "나린은 웃었다.")
    pack = _pack(entities=[dict(_entity("C_SUA_PRESENT", ["P0001"], "수아"), facts="수아의 아버지가 온다."),
                           dict(_entity("C_NARIN_PRESENT", ["P0002"], "나린"), facts="나린의 오빠가 있다.")])
    found = [(f["subject"], f["detail"]["relation"]) for f in _by_code(sc.check(pack, None, paragraphs, GLOSSARY),
                                                                      "RELATION_UNSUPPORTED")]
    assert found == [("C_NARIN_PRESENT", "오빠")]


GENDERED = [
    {"name": "수아", "type": "CHARACTER", "variants": [{"id": "C_SUA_PRESENT", "gender": "female"}]},
    {"name": "민재", "type": "CHARACTER", "variants": [{"id": "C_MINJAE_PRESENT", "gender": "unknown"}]},
]


def test_gender_word_heading_an_entitys_facts_must_agree():
    paragraphs = _paragraphs("수아가 왔다.")
    wrong = _pack(entities=[dict(_entity("C_SUA_PRESENT", ["P0001"], "수아"), facts="역의 야간 근무자인 남자. 성실하다.")])
    [conflict] = _by_code(sc.check(wrong, None, paragraphs, GENDERED), "GENDER_CONFLICT")
    assert conflict["detail"]["word"] == "남자" and conflict["detail"]["glossaryGender"] == "female"
    fine = _pack(entities=[dict(_entity("C_SUA_PRESENT", ["P0001"], "수아"), facts="역의 야간 근무자.")])
    assert not _by_code(sc.check(fine, None, paragraphs, GENDERED), "GENDER_CONFLICT")


def test_a_pronoun_continues_the_subject_of_the_sentence_before():
    paragraphs = _paragraphs("수아가 왔다.", "민재가 왔다.")

    def conflicts(result_text, facts="f"):
        pack = _pack(entities=[dict(_entity("C_MINJAE_PRESENT", ["P0002"], "민재"), facts=facts)],
                     events=[dict(_event("E1", ["P0001"]), result=result_text)])
        return _by_code(sc.check(pack, None, paragraphs, GENDERED), "GENDER_CONFLICT")

    assert conflicts("수아는 웃는다. 그는 문을 연다.")[0]["detail"]["name"] == "수아"
    assert not conflicts("수아는 웃는다. 그녀는 문을 연다.")
    assert not conflicts("수아는 그를 밀어낸다.")  # an object pronoun mid-sentence is someone else
    # In 민재's own facts, 그의 means 민재 (gender unknown), not 서윤/수아 named as an object just before.
    assert not conflicts("r", facts="역을 나갈 수 없어 수아에게 도움을 청한다. 그의 후회는 크다.")


def test_in_a_characters_own_facts_an_opening_pronoun_means_that_character():
    paragraphs = _paragraphs("수아가 왔다.")
    pack = _pack(entities=[dict(_entity("C_SUA_PRESENT", ["P0001"], "수아"), facts="역의 야간 근무자. 그는 늘 웃는다.")])
    [conflict] = _by_code(sc.check(pack, None, paragraphs, GENDERED), "GENDER_CONFLICT")
    assert conflict["subject"] == "C_SUA_PRESENT" and conflict["detail"]["word"] == "그는"
    named = _pack(entities=[dict(_entity("C_SUA_PRESENT", ["P0001"], "수아"), facts="역의 야간 근무자. 그는 민재를 본다.")])
    assert not _by_code(sc.check(named, None, paragraphs, GENDERED), "GENDER_CONFLICT")  # 민재 is named: unclear who


def test_people_on_screen_without_a_gender_are_noted():
    paragraphs = _paragraphs("민재가 왔다.")
    pack = _pack(entities=[_entity("C_MINJAE_PRESENT", ["P0001"], "민재")], locations=[_location("L_NEW_X", ["P0001"])])
    script = _script([_scene("S1", "L_NEW_X", [_beat("B1", ["P0001"], actors=["C_MINJAE_PRESENT"])])])
    [note] = _by_code(sc.check(pack, script, paragraphs, GENDERED), "GENDER_UNKNOWN")
    assert note["severity"] == "info" and note["subject"] == "C_MINJAE_PRESENT" and note["beats"] == ["B1"]


# --- P2 candidates and the evidence map -----------------------------------------------------------------------------


def test_candidates_are_kept_apart_from_the_findings():
    paragraphs = _paragraphs("수아가 학교 운동장 한가운데에서 빨간 우산을 펼쳤다.", "하나.", "둘.", "셋.", "넷.",
                             "아무도 없었다.")
    pack = _pack(entities=[_entity("C_NARIN_PRESENT", ["P0006"], "나린"), _entity("C_SUA_PRESENT", ["P0001"], "수아")],
                 locations=[_location("L_NEW_X", ["P0001", "P0006"])])
    beat = _beat("B1", ["P0006"], actors=["C_NARIN_PRESENT"])
    beat["text"] = "수아가 학교 운동장 한가운데에서 빨간 우산을 펼친다."
    result = sc.check(pack, _script([_scene("S1", "L_NEW_X", [beat])]), paragraphs, GLOSSARY)
    codes = {c["code"] for c in result["candidates"]}
    assert codes == {"ACTOR_UNEVIDENCED", "CITATION_WEAK"}
    assert not codes & {f["code"] for f in result["findings"]}
    assert result["counts"]["candidate"] == 2
    assert result["evidence"]["B1"] == {"refs": ["P0006"], "place": "named", "dialogue": None, "orderBack": False,
                                        "actorsUnevidenced": ["C_NARIN_PRESENT"]}


# --- P2 blind spots: what the integrity checks and evidence map still cannot see --------------------------------------


def _warnings(result):
    return sorted((f["code"], f["subject"]) for f in result["findings"] if f["severity"] == "warn")


def test_blind_spot_a_line_given_to_the_wrong_speaker_is_not_seen(runtime):
    script = copy.deepcopy(runtime["script"])
    script["scenes"][2]["beats"][11]["actor_refs"] = ["C_NARIN_PRESENT"]  # S03_B12, his warning, now hers
    assert _warnings(_check(runtime, script=script)) == _warnings(_check(runtime))


def test_blind_spot_a_relationship_word_without_a_name_is_not_seen(runtime):
    pack = copy.deepcopy(runtime["storyPack"])
    pack["events"][1]["result"] = pack["events"][1]["result"].replace("한 남자아이와", "오빠와")
    assert _warnings(_check(runtime, story_pack=pack)) == _warnings(_check(runtime))


def test_blind_spot_a_line_shorter_than_four_characters_is_not_compared():
    # "혼자 가." from "절대 혼자 가지 마." says the opposite, but lines this short are skipped with the fillers.
    assert _dialogue_codes(_say("혼자 가.", ["P0003"])) == []


def test_blind_spot_a_changed_tense_under_a_declared_compression_is_only_a_note():
    compressed = [{"source_refs": ["P0001"], "operation": "compress", "reason": "r"}]
    assert _dialogue_codes(_say("나는 내일 학교에 꼭 갔어.", ["P0001"], compressed)) == [("DIALOGUE_CHANGED", "info")]


# --- P2 v2.1: fixes from reading the findings on 45 real sandbox runs ----------------------------------------------------


def test_order_reports_one_beat_out_of_place_once():
    paragraphs = _paragraphs(*[f"문단 {i}." for i in range(1, 12)])
    pack = _pack(locations=[_location("L_NEW_X", ["P0001"])])
    beats = [_beat("B1", ["P0001"]), _beat("B2", ["P0010"]), _beat("B3", ["P0002"]), _beat("B4", ["P0003"]),
             _beat("B5", ["P0004"])]
    found = _by_code(sc.check(pack, _script([_scene("S1", "L_NEW_X", beats)]), paragraphs, GLOSSARY), "ORDER_CHANGED")
    assert [(f["subject"], f["detail"]["after"]) for f in found] == [("B3", "B2")]  # not B4 and B5 as well


def _say_in(paragraphs, text, refs, glossary=GLOSSARY, pack=TALK_PACK):
    beat = _beat("B1", refs, actors=["C_SUA_PRESENT"], kind="dialogue")
    beat["text"] = text
    return sc.check(pack, _script([_scene("S1", "L_NEW_X", [beat])]), paragraphs, glossary)


def test_a_quoted_line_tagged_with_ids_is_read_with_names():
    assert _dialogue_codes(_say_in(_paragraphs("“너 C_HANGYEOUL_PRESENT 아니지.”"), "너 한겨울 아니지.", ["P0001"])) == []
    # An older ID the glossary no longer has is read by its stem.
    assert _dialogue_codes(_say_in(_paragraphs("“너 C_HANGYEOUL_BEFORE_ACCIDENT 아니지.”"), "너 한겨울 아니지.",
                                   ["P0001"])) == []


def test_unclosed_quotes_and_thoughts_closed_with_either_mark_are_source_lines():
    assert _dialogue_codes(_say_in(_paragraphs("“사람으로 잊는 거죠.", "그녀가 웃었다."), "사람으로 잊는 거죠.",
                                   ["P0001"])) == []
    assert _dialogue_codes(_say_in(_paragraphs("‘아! 또 그 꿈이구나!‘"), "아, 또 그 꿈이구나!", ["P0001"])) == []


def test_narration_turned_into_speech_is_a_note():
    result = _say_in(_paragraphs("눈 뜨면 수아가 곁에 있을 테니까 괜찮았다."), "눈 뜨면 수아가 곁에 있을 테니까.", ["P0001"])
    assert _dialogue_codes(result) == [("DIALOGUE_FROM_NARRATION", "info")]
    assert result["evidence"]["B1"]["dialogue"] == "narration"


def test_short_fragments_are_not_compared_or_found_elsewhere():
    paragraphs = _paragraphs("“나는 간다.”", "하나.", "둘.", "셋.", "“그래서 이번엔 또 어디로 가라는 건지!”")
    assert _dialogue_codes(_say_in(paragraphs, "그래서... 나는 간다.", ["P0001"])) == []


def test_a_short_piece_found_inside_a_far_line_is_not_from_there():
    paragraphs = _paragraphs("“나는 간다.”", "하나.", "둘.", "셋.", "“그래서 이번엔 또 어디로 가라는 건지!”")
    assert not _by_code(_say_in(paragraphs, "이번엔 또.", ["P0001"]), "DIALOGUE_FROM_OTHER_PARAGRAPH")


def test_a_no_in_another_clause_or_sentence_is_not_cut_off():
    long_line = _paragraphs("“할 줄 아는 것도 없는데 오줌까지 지리는 바보라고 말했다.”")
    assert _dialogue_codes(_say_in(long_line, "오줌까지 지리는 바보라고 말했다.", ["P0001"])) == []
    split = _paragraphs("“적어도 지금 내 상황에선 그 사람만큼 완벽한 사람도 없거든.”")
    assert not _by_code(_say_in(split, "적어도 지금 내 처지에선... 그 사람만큼 완벽한 사람도 없어.", ["P0001"]),
                        "DIALOGUE_MEANING_FLIPPED")


def test_a_no_carried_over_from_a_neighbouring_line_is_not_a_flip():
    paragraphs = _paragraphs("“모두 와 주셔서 감사합니다.”", "“그 자리에 빠질 수 없다고 하셨어요.”")
    result = _say_in(paragraphs, "그 자리에 빠질 수 없다며 와 주셔서 감사합니다.", ["P0001", "P0002"])
    assert not _by_code(result, "DIALOGUE_MEANING_FLIPPED")


def test_an_object_or_possessive_pronoun_at_the_start_is_someone_else():
    paragraphs = _paragraphs("수아가 왔다.")
    for text in ("수아는 망설인다. 그의 위험한 매력에 이끌린다.", "수아는 돌아선다. 그를 밀어낸다."):
        pack = _pack(events=[dict(_event("E1", ["P0001"]), result=text)])
        assert not _by_code(sc.check(pack, None, paragraphs, GENDERED), "GENDER_CONFLICT"), text


def test_only_the_subject_of_the_sentence_before_is_the_referent():
    paragraphs = _paragraphs("수아가 왔다.")
    pack = _pack(events=[dict(_event("E1", ["P0001"]), result="수아에게 편지가 왔다. 그는 웃는다.")])
    assert not _by_code(sc.check(pack, None, paragraphs, GENDERED), "GENDER_CONFLICT")  # 수아 is not the subject


def test_royal_and_honorific_words_count_for_the_same_relation():
    paragraphs = _paragraphs("어마마마께서 편찮으시다.")
    pack = _pack(entities=[dict(_entity("C_SUA_PRESENT", ["P0001"], "수아"), facts="수아의 어머니가 아프다.")])
    assert not _by_code(sc.check(pack, None, paragraphs, GLOSSARY), "RELATION_UNSUPPORTED")


# --- P2 rules 2.2: the review of PR #1047 ---------------------------------------------------------------------------------

STRETCH = _paragraphs(*[f"문단 {i}." for i in range(1, 13)])
STRETCH_PACK = _pack(locations=[_location("L_NEW_X", ["P0001"])],
                     events=[_event("E1", ["P0001"]), _event("E2", ["P0002", "P0003"]), _event("E9", ["P0009"])])


def _run_beats(beats, changes=(), purpose=None, pack=STRETCH_PACK, paragraphs=STRETCH):
    brief = {"purpose": purpose} if purpose else None
    return sc.check(pack, _script([_scene("S1", "L_NEW_X", beats)], changes), paragraphs, GLOSSARY, brief)


def test_a_partial_omission_is_a_note_and_a_whole_one_a_warning():
    partial = [{"source_refs": ["P0002", "P0003"], "operation": "omit", "reason": "줄임"}]
    beats = [_beat("B1", ["P0001"]), _beat("B2", ["P0002"]), _beat("B3", ["P0004"])]
    [note] = _by_code(_run_beats(beats, partial), "CHANGE_CONTRADICTED")
    assert note["severity"] == "info" and note["detail"]["variant"] == "partial"
    assert note["paragraphs"] == ["P0002"] and note["detail"]["declaredCount"] == 2
    whole = [{"source_refs": ["P0002"], "operation": "omit", "reason": "줄임"}]
    [warning] = _by_code(_run_beats(beats, whole), "CHANGE_CONTRADICTED")
    assert warning["severity"] == "warn" and "variant" not in warning["detail"]
    # In a trailer "left out" is what keeps the ending hidden: any use is a warning.
    [trailer] = _by_code(_run_beats(beats, partial, purpose="trailer"), "CHANGE_CONTRADICTED")
    assert trailer["severity"] == "warn"


def test_a_declared_cold_open_does_not_make_the_story_after_it_look_moved():
    cold_open = [{"source_refs": ["P0010"], "operation": "reorder", "reason": "결말 장면을 먼저"}]
    beats = [_beat("B1", ["P0010"]), _beat("B2", ["P0001"]), _beat("B3", ["P0002"]), _beat("B4", ["P0003"])]
    assert not _by_code(_run_beats(beats, cold_open), "ORDER_CHANGED")
    # Without the declaration it is still reported, once.
    assert [f["subject"] for f in _by_code(_run_beats(beats), "ORDER_CHANGED")] == ["B2"]
    # And an undeclared step back later on is still seen after a cold open.
    later = beats + [_beat("B5", ["P0008"]), _beat("B6", ["P0004"])]
    assert [f["subject"] for f in _by_code(_run_beats(later, cold_open), "ORDER_CHANGED")] == ["B6"]


def test_a_declared_compression_that_runs_ahead_still_sets_where_the_story_is():
    # Only a declared reorder or deferral may jump ahead without moving the story on: a compression of P0010 is
    # excused itself, but the undeclared step back to P0004 after it is still reported.
    compressed = [{"source_refs": ["P0010"], "operation": "compress", "reason": "줄임"}]
    beats = [_beat("B1", ["P0001"]), _beat("B2", ["P0010"]), _beat("B3", ["P0004"])]
    assert [f["subject"] for f in _by_code(_run_beats(beats, compressed), "ORDER_CHANGED")] == ["B3"]


def test_a_change_may_name_an_event_instead_of_paragraphs():
    beats = [_beat("B1", ["P0001"]), _beat("B2", ["P0009"]), _beat("B3", ["P0002"])]
    # E2 is P0002-P0003: a declared reorder of E2 excuses the step back to P0002.
    reorder = [{"source_refs": ["E2"], "operation": "reorder", "reason": "회상"}]
    assert not _by_code(_run_beats(beats, reorder), "ORDER_CHANGED")
    # A visualisation of E9 is shown by B2, which cites its paragraph.
    shown = [{"source_refs": ["E9"], "operation": "visualize", "reason": "표정으로"}]
    assert not _by_code(_run_beats(beats, shown), "CHANGE_NOT_APPLIED")
    unshown = [{"source_refs": ["E9"], "operation": "visualize", "reason": "표정으로"}]
    [missing] = _by_code(_run_beats([_beat("B1", ["P0001"])], unshown), "CHANGE_NOT_APPLIED")
    assert missing["paragraphs"] == ["P0009"]
    # An omission of E1 that B1 still shows is contradicted, and it is not an unknown source.
    omitted = _run_beats(beats, [{"source_refs": ["E1"], "operation": "omit", "reason": "r"}])
    assert _by_code(omitted, "CHANGE_CONTRADICTED") and not _by_code(omitted, "CHANGE_UNKNOWN_SOURCE")


def test_a_changed_line_under_a_merge_named_by_event_is_a_note():
    pack = _pack(entities=[_entity("C_SUA_PRESENT", ["P0002"], "수아")], locations=[_location("L_NEW_X", ["P0001"])],
                 events=[_event("E1", ["P0001"])])
    beat = _beat("B1", ["P0001"], actors=["C_SUA_PRESENT"], kind="dialogue")
    beat["text"] = "나는 내일 학교에 꼭 갔어."
    merged = [{"source_refs": ["E1"], "operation": "merge", "reason": "r"}]
    result = sc.check(pack, _script([_scene("S1", "L_NEW_X", [beat])], merged), TALK, GLOSSARY)
    assert _dialogue_codes(result) == [("DIALOGUE_CHANGED", "info")]


def test_naming_an_event_without_showing_it_does_not_cover_it():
    # B2 names E9 but shows P0005: E9 (P0009) is still dropped, and the page can say which shot named it.
    beats = [_beat("B1", ["P0001"]), _beat("B2", ["P0005"], events=["E9"]), _beat("B3", ["P0012"])]
    [dropped] = _by_code(_run_beats(beats), "EVENT_DROPPED", "E9")
    assert dropped["severity"] == "warn" and dropped["detail"]["linkedBeats"] == ["B2"]
    # A beat that names the event and shows the paragraph next to it covers it.
    beats[1] = _beat("B2", ["P0010"], events=["E9"])
    assert not _by_code(_run_beats(beats), "EVENT_DROPPED", "E9")


def test_an_event_cited_as_its_first_and_last_paragraph_covers_the_stretch():
    pack = _pack(locations=[_location("L_NEW_X", ["P0001"])],
                 events=[_event("E1", ["P0001"]), _event("E5", ["P0003", "P0007"]), _event("EX", ["P0002", "P0011"])])
    beats = [_beat("B1", ["P0001"]), _beat("B2", ["P0005"]), _beat("B3", ["P0012"])]
    found = {f["subject"] for f in _by_code(_run_beats(beats, pack=pack), "EVENT_DROPPED")}
    assert "E5" not in found  # P0005 lies between its two refs
    assert "EX" in found  # nine paragraphs apart: two separate mentions, not a stretch


def test_a_dropped_event_in_a_trailer_is_a_note():
    beats = [_beat("B1", ["P0001"]), _beat("B3", ["P0012"])]
    [dropped] = _by_code(_run_beats(beats, purpose="trailer"), "EVENT_DROPPED", "E9")
    assert dropped["severity"] == "info"


def test_a_no_said_on_its_own_or_meaning_instead_of_is_not_a_flip():
    for source, line in (
        ("“아니, 그건 내가 할게.”", "그건 내가 할게."),
        ("“아뇨! 저는 정말 괜찮아요.”", "저는 정말 괜찮아요."),
        ("“커피 말고 차를 마실래.”", "차를 마실래."),
        ("“가지 말고 여기 그냥 있어.”", "여기 그냥 있어."),
    ):
        assert not _by_code(_say_in(_paragraphs(source), line, ["P0001"]), "DIALOGUE_MEANING_FLIPPED"), source
    # Reworded, not cut: the interjection and "instead of" still do not make the line the opposite.
    for source, line in (("“아니, 그건 내가 할게.”", "그건 제가 할게요."), ("“커피 말고 차를 마실래.”", "차 마실래요.")):
        assert not _by_code(_say_in(_paragraphs(source), line, ["P0001"]), "DIALOGUE_MEANING_FLIPPED"), source
    # A "no" that negated the piece is still caught, before or after it.
    assert _by_code(_say_in(_paragraphs("“절대 혼자서 그 길로 가지 마.”"), "혼자서 그 길로 가.", ["P0001"]),
                    "DIALOGUE_MEANING_FLIPPED")
    assert _by_code(_say_in(_paragraphs("“그건 내가 한 일이 아니야.”"), "그건 내가 한 일이야.", ["P0001"]),
                    "DIALOGUE_MEANING_FLIPPED")


def test_a_pronoun_may_mean_the_object_of_the_sentence_before():
    glossary = GENDERED + [{"name": "은호", "type": "CHARACTER", "variants": [{"id": "C_EUNHO", "gender": "male"}]}]
    paragraphs = _paragraphs("수아가 왔다.")
    for text, flagged in (("수아는 은호를 밀어낸다. 그는 놀란다.", False), ("수아는 문을 닫는다. 그는 놀란다.", True)):
        pack = _pack(events=[dict(_event("E1", ["P0001"]), result=text)])
        found = _by_code(sc.check(pack, None, paragraphs, glossary), "GENDER_CONFLICT")
        assert bool(found) is flagged, text
    # In a person's own facts the person can always be meant.
    own = _pack(entities=[dict(_entity("C_EUNHO", ["P0001"], "은호"), facts="수아의 이웃. 그는 친절하다.")])
    assert not _by_code(sc.check(own, None, paragraphs, glossary), "GENDER_CONFLICT")


def test_a_kinship_word_of_the_reverse_relation_supports_it():
    pack = _pack(entities=[dict(_entity("C_SUA_PRESENT", ["P0001"], "수아"), facts="나린의 동생.")])
    assert not _by_code(sc.check(pack, None, _paragraphs("“누나, 같이 가!” 수아가 외쳤다."), GLOSSARY),
                        "RELATION_UNSUPPORTED")


def test_a_kinship_word_must_be_a_word_of_its_own_in_the_source():
    pack = _pack(entities=[dict(_entity("C_SUA_PRESENT", ["P0001"], "수아"), facts="나린의 형이다.")])
    [found] = _by_code(sc.check(pack, None, _paragraphs("수아는 형사였다. 딸기를 먹었다."), GLOSSARY),
                       "RELATION_UNSUPPORTED")
    assert found["detail"]["relationKey"] == "older_brother" and found["detail"]["about"] == "수아"
    for source in ("큰형이 왔다.", "형님들이 왔다.", "“형!” 수아가 불렀다."):
        assert not _by_code(sc.check(pack, None, _paragraphs(source), GLOSSARY), "RELATION_UNSUPPORTED"), source


def test_a_name_of_several_words_is_named_whole_or_by_its_head_noun_not_by_the_other_words():
    glossary = GLOSSARY + [{"name": "나린 엄마", "type": "CHARACTER", "variants": [{"id": "C_NARIN_MOM"}]}]
    pack = _pack(entities=[_entity("C_NARIN_MOM", ["P0001"], "나린 엄마")])
    alone = sc.check(pack, None, _paragraphs("나린은 혼자 웃었다."), glossary)
    assert [f["code"] for f in alone["findings"]] == ["CHARACTER_NOT_NAMED"]  # "나린" is 나린, not her mother
    for text in ("나린 엄마가 들어왔다.", "나린엄마는 웃었다.", "나린의 엄마가 왔다.", "엄마가 할 말이 있대."):
        assert sc.check(pack, None, _paragraphs(text), glossary)["findings"] == [], text
    # An R1 person the glossary lacks, named by a plural head noun: "기사들" and "기사가" both name them.
    guards = _pack(entities=[_entity("C_GUARDS", ["P0001"], "마법 통신부 기사들")])
    for text in ("입구를 지키는 기사들은 지루했다.", "가장 나이 많은 기사가 웃었다."):
        found = sc.check(guards, None, _paragraphs(text), GLOSSARY)["findings"]
        assert not [f for f in found if f["code"].startswith("CHARACTER")], text


def test_a_short_line_is_never_a_key_line():
    # "응." sits inside the line R1 quotes, but a one-syllable answer is not a key line of its own.
    pack = _pack(locations=[_location("L_NEW_X", ["P0001"])],
                 events=[dict(_event("E1", ["P0001"]), result="수아가 “응, 꼭 데리러 갈게”라고 답한다.")])
    paragraphs = _paragraphs("“응.”", "“응, 꼭 데리러 갈게.”", "수아가 웃었다.")
    script = _script([_scene("S1", "L_NEW_X", [_beat("B1", ["P0003"])])])
    dropped = _by_code(sc.check(pack, script, paragraphs, GLOSSARY), "LINE_DROPPED")
    assert [f["detail"]["line"] for f in dropped] == ["응, 꼭 데리러 갈게."]


def test_a_deferred_key_line_is_not_dropped():
    pack = _pack(locations=[_location("L_NEW_X", ["P0001"])],
                 events=[dict(_event("E1", ["P0001"]), result="수아가 “비밀은 지하실에 있어”라고 말한다.")])
    paragraphs = _paragraphs("“비밀은 지하실에 있어.”", "수아가 웃었다.")
    beats = [_beat("B1", ["P0002"])]
    assert _by_code(sc.check(pack, _script([_scene("S1", "L_NEW_X", beats)]), paragraphs, GLOSSARY), "LINE_DROPPED")
    deferred = [{"source_refs": ["E1"], "operation": "defer", "reason": "다음 화"}]
    assert not _by_code(sc.check(pack, _script([_scene("S1", "L_NEW_X", beats)], deferred), paragraphs, GLOSSARY),
                        "LINE_DROPPED")


def test_a_line_from_one_other_paragraph_lists_it_once():
    paragraphs = _paragraphs("“비밀은 지하실에 있어. 비밀은 지하실에 있어.”", "하나.", "둘.", "셋.", "수아가 말했다.")
    pack = _pack(entities=[_entity("C_SUA_PRESENT", ["P0005"], "수아")], locations=[_location("L_NEW_X", ["P0005"])])
    beat = _beat("B1", ["P0005"], actors=["C_SUA_PRESENT"], kind="dialogue")
    beat["text"] = "비밀은 지하실에 있어. 비밀은 지하실에 있어."
    [other] = _by_code(sc.check(pack, _script([_scene("S1", "L_NEW_X", [beat])]), paragraphs, GLOSSARY),
                       "DIALOGUE_FROM_OTHER_PARAGRAPH")
    assert other["paragraphs"] == ["P0001"]


def test_one_malformed_field_costs_only_its_own_check(monkeypatch):
    paragraphs = _paragraphs("수아가 왔다.", "“비밀은 지하실에 있어.”")
    pack = _pack(entities=[dict(_entity("C_SUA_PRESENT", ["P0001"], "수아"), facts="..."), None, "x"],
                 locations=[_location("L_NEW_X", ["P0001"]), 7], events=[_event("E1", ["P0001"]), None])
    pack["events"][0]["source_refs"] = "P0001"  # a string, not a list
    odd = dict(_beat("B2", []), source_refs="P0002")  # a string where a list belongs: read as nothing, not as letters
    script = _script([_scene("S1", "L_NEW_X", [_beat("B1", ["P0001"]), None, "x", odd]), None],
                     changes=[None, {"source_refs": None, "operation": "omit", "reason": "r"}])
    result = sc.check(pack, script, paragraphs, GENDERED)
    assert result["failed"] == [] and result["evidence"]["B1"]["refs"] == ["P0001"]
    assert result["evidence"]["B2"]["refs"] == [] and not _by_code(result, "SCRIPT_UNKNOWN_SOURCE")

    def boom(*args, **kwargs):
        raise IndexError("bad facts")

    monkeypatch.setattr(sc, "_gender", boom)
    broken = sc.check(pack, script, paragraphs, GENDERED)
    assert broken["failed"] == ["gender"]
    assert {f["code"] for f in broken["findings"]} == {f["code"] for f in result["findings"]} - {"GENDER_CONFLICT",
                                                                                               "GENDER_UNKNOWN"}


def test_findings_carry_names_so_the_page_shows_no_ids():
    glossary = GLOSSARY + [{"name": "유령", "type": "CHARACTER", "variants": [{"id": "C_GHOST"}]}]
    pack = _pack(entities=[_entity("C_SUA_PRESENT", ["P0001"], "수아"), _entity("C_SUA_PRESENT", ["P0001"], "수아")],
                 locations=[_location("L_NEW_X", ["P0001"])])
    script = _script([_scene("S1", "L_NEW_X", [_beat("B1", ["P0001"], actors=["C_GHOST", "C_NOBODY"])])])
    result = sc.check(pack, script, _paragraphs("수아가 왔다."), glossary)
    [duplicate] = _by_code(result, "STORY_DUPLICATE_ID")
    assert duplicate["detail"]["name"] == "수아"
    [unknown] = _by_code(result, "SCRIPT_UNKNOWN_ID")
    assert unknown["detail"]["names"] == ["유령"] and unknown["detail"]["ids"] == ["C_GHOST", "C_NOBODY"]


def test_the_stamp_names_the_script_and_glossary_it_was_made_with():
    result = sc.check(_pack(), None, _paragraphs("하나."), GLOSSARY)
    stamped = sc.stamp(result, "digest-1", GLOSSARY)
    assert stamped["scriptDigest"] == "digest-1" and stamped["rules"] == sc.RULES
    assert stamped["glossaryDigest"] == sc.glossary_digest(copy.deepcopy(GLOSSARY))
    assert stamped["glossaryDigest"] != sc.glossary_digest(GLOSSARY[:-1])
    renamed = copy.deepcopy(GLOSSARY)
    renamed[0]["name"] = "다른 이름"  # same size, other content
    assert stamped["glossaryDigest"] != sc.glossary_digest(renamed)
    assert "scriptDigest" not in result  # stamping copies


# --- P2 rules 2.3: only an omit or defer declares an event left out ----------------------------------------------------
# The missing-moments re-score of 2026-11-21: four undeclared drops were reported as "left out on purpose" because a
# merge, compress or keep on the same paragraphs counted as the declaration. Two of the four scripts are the fixtures
# below; the other two (sandbox runs 8c29b61e and 1ed652f0, both "merge") are not fixtures here, so their pattern is
# covered by the small cases after them.


def _drop_middle_event(fx):
    """The set-B corruption "middle event, no note": the middle event the beats name loses its beats, nothing declared."""
    script = copy.deepcopy(fx["script"])
    beats = [b for s in script["scenes"] for b in s["beats"]]
    covered = [e for e in fx["storyPack"]["events"] if any(e["event_id"] in b["event_refs"] for b in beats)]
    event = covered[len(covered) // 2]
    refs = set(event["source_refs"])
    for scene in script["scenes"]:
        scene["beats"] = [b for b in scene["beats"] if event["event_id"] not in b["event_refs"]
                          and not refs & set(b["source_refs"])] or scene["beats"][:1]
    return script, str(event["event_id"]), refs


@pytest.mark.parametrize(("fixture", "operations"), [("paid", {"merge"}), ("rain", {"compress", "keep"})])
def test_a_dropped_event_under_a_merge_compress_or_keep_is_not_declared(fixture, operations, request):
    fx = request.getfixturevalue(fixture)
    script, eid, refs = _drop_middle_event(fx)
    # The script's own change log touches these paragraphs, but only to say how they are shown.
    assert {c["operation"] for c in fx["script"]["adaptation_changes"] if refs & set(c["source_refs"])} == operations
    result = _check(fx, script=script)
    assert not _by_code(result, "EVENT_LEFT_OUT", eid)
    [dropped] = _by_code(result, "EVENT_DROPPED", eid)
    assert dropped["detail"]["declared"] == []
    # A trailer may leave events out, so there it stays a note; elsewhere it is a warning.
    assert dropped["severity"] == ("info" if fx["purpose"] == "trailer" else "warn")


@pytest.mark.parametrize("operation", ["merge", "compress", "keep", "visualize", "reorder"])
def test_a_change_that_shows_material_does_not_declare_a_dropped_event(operation):
    beats = [_beat("B1", ["P0001"]), _beat("B4", ["P0004"]), _beat("B12", ["P0012"])]
    result = _run_beats(beats, [{"source_refs": ["P0002"], "operation": operation, "reason": "r"}])
    assert not _by_code(result, "EVENT_LEFT_OUT", "E2")
    [dropped] = _by_code(result, "EVENT_DROPPED", "E2")
    assert dropped["severity"] == "warn" and dropped["detail"]["declared"] == []


@pytest.mark.parametrize("operation", ["omit", "defer"])
def test_an_omit_or_a_defer_still_declares_the_event_left_out(operation):
    beats = [_beat("B1", ["P0001"]), _beat("B4", ["P0004"]), _beat("B12", ["P0012"])]
    result = _run_beats(beats, [{"source_refs": ["P0002", "P0003"], "operation": operation, "reason": "분량상 뺀다"}])
    assert not _by_code(result, "EVENT_DROPPED", "E2")
    [left] = _by_code(result, "EVENT_LEFT_OUT", "E2")
    assert left["severity"] == "info"
    assert left["detail"]["declared"] == [{"operation": operation, "reason": "분량상 뺀다"}]


def test_with_a_merge_and_an_omit_on_the_event_only_the_omit_is_the_declaration():
    beats = [_beat("B1", ["P0001"]), _beat("B4", ["P0004"]), _beat("B12", ["P0012"])]
    changes = [{"source_refs": ["P0002"], "operation": "merge", "reason": "합친다"},
               {"source_refs": ["P0003"], "operation": "omit", "reason": "뺀다"}]
    [left] = _by_code(_run_beats(beats, changes), "EVENT_LEFT_OUT", "E2")
    assert left["detail"]["declared"] == [{"operation": "omit", "reason": "뺀다"}]


def test_the_ending_lists_only_omissions_as_the_writers_declaration():
    # The page shows ``declared`` as the writer's own note on what was left out; a merge's reason is not one.
    beats = [_beat("B1", ["P0001"]), _beat("B4", ["P0004"])]
    changes = [{"source_refs": ["P0011"], "operation": "merge", "reason": "합친다"},
               {"source_refs": ["P0012"], "operation": "omit", "reason": "뺀다"}]
    [ending] = _by_code(_run_beats(beats, changes), "ENDING_LEFT_OUT")
    assert ending["detail"]["declared"] == [{"operation": "omit", "reason": "뺀다"}]


def test_the_runtime_prologue_deferral_is_still_declared(runtime):
    # 444b36b9: R2 defers the prologue (P0003-P0005) to a later episode; that stays a declared note.
    [left] = _by_code(_check(runtime), "EVENT_LEFT_OUT", "E01_001")
    assert left["severity"] == "info" and [d["operation"] for d in left["detail"]["declared"]] == ["defer"]
