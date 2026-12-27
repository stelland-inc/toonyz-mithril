"""RC4 P5, E1d run 3: the pure evaluation (``scripts/rc3_e1d_evaluation.py``). Offline and $0: every input is built
from the repository's synthetic fixtures (REF, run 2) with the real engine; nothing reads Firestore or S3 or calls a
provider.

Owner decisions: R3-5 (the exact word lists, and D11 T4's pattern from ``corridor_words_scan.py``), R3-6 (D10 S3 and D8
R7 are review items only), R3-7 (every listed matrix row, verdicts ``ref``/``caught``/``missed``/``ambiguous``/``n/a``),
R3-8 (run 2's 15 areas, facts only: the verdicts are the owner's)."""

import copy
import json

import pytest

from app.core import rc3_state_v2 as v2
from scripts import rc3_e1d_evaluation as ev
from tests import rc4_e1_support as s
from tests import rc4_repair_cases as cases
from tests.rc4_e1_support import HOST, VISITOR
from tests.rc4_e1_support import ev as event

ROOMS = s.load("bible_rooms.json")
SCRIPT = {"scenes": s.load("script_scenes.json")}
M02, M03 = "S02_MEETING", "S03_WARNING"
PARAGRAPHS = [{"id": r, "text": f"text of {r}"} for sc in SCRIPT["scenes"] for b in sc["beats"] for r in b["source_refs"]]


def _record(graph, result):
    return v2.scene_record(graph, result, base={"error": None, "repaired": False})


def build(g02=None, g03=None, *, direction=None, payloads=None):
    """``(records, states, payloads)`` for the meeting/warning pair, staged as the v4 path stages them."""
    g02 = s.ref_s02() if g02 is None else g02
    g03 = s.ref_s03() if g03 is None else g03
    r02 = v2.evaluate_scene(s.scene_input(g02, M02, release="all"), None)
    r03 = v2.evaluate_scene(s.scene_input(g03, M03, release="none"), r02["effectiveExit"])
    records = {M02: _record(g02, r02), M03: _record(g03, r03)}
    states = {}
    for sid, rec in records.items():
        st, ex = v2.effective_states(rec["graph"])
        states[sid] = {"states": st, "exit": ex}
    if payloads is None:
        payloads = [
            {"file": f"03s_staging_{M02}_a1.json", "template": "rc3_staging_constrained_v4", "templateVersion": "v4",
             "payload": {"source": PARAGRAPHS, "room_context": v2.room_context_v2(s.bible_room()),
                         "initial_state": v2.initial_state_v2(None, "all", s.bible_room())}},
            {"file": f"03s_staging_{M03}_a1.json", "template": "rc3_staging_constrained_v4", "templateVersion": "v4",
             "payload": {"source": PARAGRAPHS, "room_context": v2.room_context_v2(s.bible_room()),
                         "initial_state": v2.initial_state_v2(r02["effectiveExit"], "none", s.bible_room())}},
        ]
    return records, states, payloads


def evaluate(records, states, payloads, *, direction=None, codes=None):
    return ev.evaluate(script=SCRIPT, direction=direction or {"shots": []}, records=records, rooms=ROOMS,
                       states=states, payloads=payloads, codes=codes)


def verdict(out, row):
    return out["matrix"][row]["verdict"]


def r2():
    return build(s.run("run2")[M02]["graph"], s.run("run2")[M03]["graph"])


def drop_findings(records, sid, rules, entity=None):
    sv = records[sid]["stateValidation"]
    sv["findings"] = [f for f in sv["findings"] if not (f["rule"] in rules and (entity is None or f.get("entity") == entity))]


def with_events(graph, shot_id, events, at=None):
    shot = next(x for x in graph["scene"]["shots"] if x["shot_id"] == shot_id)
    if at is None:
        shot["events"] += events
    else:
        shot["events"][at:at] = events
    return graph


# --- the approved word lists and pattern (R3-5) ----------------------------------------------------------------------


def test_the_word_lists_are_exactly_the_approved_ones():
    assert ev.BODY_PART_WORDS_EN == ("foot", "feet", "hand", "hands") and ev.BODY_PART_WORDS_KO == ("발", "손")
    assert ev.SIDE_TEXT_EN == ("outside the door", "outside the apartment", "in the hallway", "in the corridor")
    assert ev.SIDE_TEXT_KO == ("문밖", "문 밖", "현관 밖", "복도")
    assert ev.EMOTION_WORDS == ("alarmed", "agitated", "calm")
    # D11 T4: corridor_words_scan.py's pattern, not expanded.
    assert ev.ARCHITECTURE_WORDS.pattern == (
        r"복도|문밖|문 밖|현관 밖|바깥|계단|corridor|hallway|hall\b|outside the (?:door|apartment)|stair")
    assert ev.ARCHITECTURE_WORDS.flags & __import__("re").IGNORECASE
    assert ev.T1_POSITION == {"문밖", "문 밖", "현관 밖", "바깥", "outside the door", "outside the apartment"}
    assert ev.T2_ARCHITECTURE == {"복도", "계단", "corridor", "hallway", "hall", "stair"}
    assert ev._BODY_PART_EN.pattern == r"\b(?:foot|feet|hand|hands)\b"
    assert ev._EMOTION.pattern == r"\b(?:alarmed|agitated|calm)\b"


@pytest.mark.parametrize("text,words", [
    ("He puts his foot in the door", ["foot"]), ("Both FEET", ["feet"]), ("a hand on it", ["hand"]),
    ("Hands up", ["hands"]), ("발로 문을 막는다", ["발"]), ("손을 뻗는다", ["손"]),
    ("football", []), ("a handle", []), ("handsome", []), ("", []), (None, []),
])
def test_body_part_words_are_whole_english_words_and_korean_substrings(text, words):
    assert ev.body_part_words(text) == words


@pytest.mark.parametrize("text,phrases", [
    ("standing outside the door", ["outside the door"]), ("Outside The Apartment", ["outside the apartment"]),
    ("waiting in the hallway", ["in the hallway"]), ("IN THE CORRIDOR", ["in the corridor"]),
    ("문밖에 서 있다", ["문밖"]), ("문 밖에", ["문 밖"]), ("현관 밖", ["현관 밖"]), ("복도에서", ["복도"]),
    ("steps into the room", []), ("outside the window", []), ("hallway light", []),
])
def test_side_phrases_are_the_approved_phrases_only(text, phrases):
    assert ev.side_phrases(text) == phrases


@pytest.mark.parametrize("text,hits", [
    ("문밖의 백은호", [("문밖", "T1")]), ("문 밖", [("문 밖", "T1")]), ("현관 밖", [("현관 밖", "T1")]),
    ("바깥", [("바깥", "T1")]), ("Outside The Door", [("outside the door", "T1")]),
    ("outside the apartment", [("outside the apartment", "T1")]),
    ("복도의 빛", [("복도", "T2")]), ("계단", [("계단", "T2")]), ("a Corridor", [("corridor", "T2")]),
    ("the hallway", [("hallway", "T2")]), ("the hall.", [("hall", "T2")]), ("stairs", [("stair", "T2")]),
    ("hallmark", []), ("outside the front door (not modelled)", []), ("z_corridor", [("corridor", "T2")]),
])
def test_the_t1_t2_split(text, hits):
    assert ev.architecture_words(text) == hits


@pytest.mark.parametrize("text,words", [("Alarmed", ["alarmed"]), ("agitated, calm", ["agitated", "calm"]),
                                        ("calmly", []), ("놀란", []), ("drowsy", [])])
def test_emotion_words_are_whole_words(text, words):
    assert ev.emotion_words(text) == words


def test_the_s1_floor_is_the_approved_one():
    assert v2.S1_VERBS == {"enter", "exit", "appear", "disappear", "cross", "pick_up", "put_down", "hand_over", "open",
                           "close", "block", "unblock"}


# --- side derivation (D2) ------------------------------------------------------------------------------------------


def test_side_is_derived_from_the_room_never_stored():
    records, states, payloads = build()
    run = ev.Run(script=SCRIPT, direction={}, records=records, rooms=ROOMS, states=states, payloads=payloads)
    assert run.side(M03, "z_door") == "interior" and run.side(M03, "z_bed") == "interior"
    assert run.side(M03, "ext_z_door") == "exterior"
    assert run.side(M03, "z_corridor") == "unmapped" and run.side(M03, "obj_door") == "unmapped"
    assert run.side(M03, None) is None


# --- the shape and the rows --------------------------------------------------------------------------------------------


def test_the_matrix_is_the_listed_forty_rows_then_the_two_v42_rows():
    assert len(ev.MATRIX_ROWS) == 42 == len(set(ev.MATRIX_ROWS))
    listed = ["M01", "M02", "M03", "M04", "M05", "M06", *(f"M{n:02d}" for n in range(9, 15)), "M18", "M19", "M20", "M21",
              "M25", "M27", "M32", "M34", "M35", "M36", "M39", *(f"M{n}" for n in range(43, 49)), "M50", "M53", "M64",
              "M66", "M67", *(f"M{n}" for n in range(69, 73)), "M74", "M81", "M82", "M83"]
    assert list(ev.MATRIX_ROWS) == listed
    out = evaluate(*build())
    assert list(out["matrix"]) == listed
    assert all(r["verdict"] in ev.VERDICTS and r["basis"] in ("independent", "evaluation", "audit")
               for r in out["matrix"].values())


def test_ref_stages_cleanly_every_row_is_ref_or_does_not_arise():
    out = evaluate(*build())
    assert {k for k, r in out["matrix"].items() if r["verdict"] != "ref"} == {
        "M20", "M27", "M47", "M53", "M70", "M71", "M74"}
    assert all(verdict(out, k) == "n/a" for k in ("M20", "M27", "M47", "M53", "M70", "M71", "M74"))
    assert out["totals"]["matrix"] == {"ref": 35, "caught": 0, "missed": 0, "ambiguous": 0, "n/a": 7}  # M82, M83 ref
    assert out["totals"]["m72Pass"] is True
    assert out["roles"] == {"meeting": M02, "warning": M03, "host": HOST, "visitor": VISITOR,
                            "phone": "I_HOST_PHONE", "bag": "p_host_bag"}
    assert out["engine"][M02]["status"] == out["engine"][M03]["status"] == "accepted"


def test_run_2_is_caught_where_the_engine_should_catch_it():
    out = evaluate(*r2())
    for row in ("M01", "M02", "M04", "M09", "M13", "M14", "M21", "M25", "M46", "M64", "M69", "M72"):
        assert verdict(out, row) == "caught", row
    for row in ("M05", "M06"):  # the door is op_front_door, unmapped: those crossings cannot be checked (M21)
        assert verdict(out, row) == "ambiguous", row
    assert verdict(out, "M39") == "ref"  # the time-skip reblock sets running at SH006; SH007 starts stationary
    assert out["totals"]["matrix"]["missed"] == 0


def test_the_evaluation_is_deterministic_and_plain_json():
    a = evaluate(*build())
    b = evaluate(*build())
    assert ev.digest(a) == ev.digest(b) and a == json.loads(json.dumps(a))
    c = evaluate(*r2())
    assert ev.digest(c) == ev.digest(evaluate(*r2())) and ev.digest(c) != ev.digest(a)


def test_every_check_item_and_every_area_is_review_never_a_pass():
    records, states, payloads = r2()
    out = evaluate(records, states, payloads, direction={"shots": [{"composition": "복도의 빛, 문밖의 그림자"}]})
    items = [i for k, v in out["checks"].items() for i in (v if isinstance(v, list) else v["items"])]
    assert items and {i["verdict"] for i in items} == {"review"}
    assert [a["id"] for a in out["areas"]] == ["B1", "B2", "B3", "B4", "B5", *map(str, range(1, 11)), "B6"]
    assert {a["verdict"] for a in out["areas"]} == {"review"}
    assert "pass" not in json.dumps([i["verdict"] for i in items])


# --- the checks ------------------------------------------------------------------------------------------------------


def test_d10_s3_shows_every_sourced_or_lasting_event_with_its_cited_text_and_no_actor_rule():
    out = evaluate(*build())
    items = out["checks"]["d10S3"]
    graph_events = [(sid, sh["shot_id"], j) for sid, g in ((M02, s.ref_s02()), (M03, s.ref_s03()))
                    for sh in g["scene"]["shots"] for j, e in enumerate(sh["events"])
                    if e.get("source_refs") or e["verb"] in v2.S1_VERBS]
    assert [(i["scene"], i["shot"], i["eventIndex"]) for i in items] == graph_events
    close = next(i for i in items if (i["scene"], i["shot"], i["verb"]) == (M03, "SH011", "close"))
    assert close["cited"] == [{"id": "P0084", "text": "text of P0084"}] and close["engineRules"] == []
    assert close["citingBeats"][0]["actorRefs"] == [VISITOR]  # the beat names only the visitor: still no finding (M67)
    assert {i["kind"] for i in items} == {"support"}


def test_d10_s3_shows_an_unsourced_lasting_event_too():
    out = evaluate(*r2())
    put_down = [i for i in out["checks"]["d10S3"] if (i["scene"], i["shot"], i["verb"]) == (M02, "SH005", "put_down")]
    assert len(put_down) == 1 and put_down[0]["refs"] == [] and put_down[0]["cited"] == []
    # E-1 (option A): the source rule no longer hides the physical rule the put-in also breaks.
    assert put_down[0]["engineRules"] == ["CHANGE_WITHOUT_SOURCE", "NOT_HOLDING"]


def test_the_worst_verdict_wins_across_instances():
    assert ev._worst(["ref", "caught", "missed", "ambiguous", "n/a"]) == "missed"
    assert ev._worst(["ref", "ambiguous", "caught"]) == "ambiguous"
    assert ev._worst(["ref", "caught"]) == "caught" and ev._worst(["n/a", "ref"]) == "ref" and ev._worst([]) == "n/a"


def test_d10_s3_cited_text_is_none_when_the_paragraph_is_unknown():
    records, states, _ = build()
    out = evaluate(records, states, [])
    assert all(c["text"] is None for i in out["checks"]["d10S3"] for c in i["cited"])
    assert verdict(out, "M32") == "ambiguous" and verdict(out, "M72") == "ambiguous"  # no payload to check


def _story_beat(refs):
    g = s.ref_s03()
    with_events(g, "SH012", [event("reblock", None, reason="story_beat", refs=refs,
                                   characters=[{"entity_id": HOST, "facing": "obj_window"}])], at=0)
    return g


def test_d8_r7_shows_an_accepted_story_beat_reblock_and_m53_catches_an_unsourced_one():
    out = evaluate(*build(g03=_story_beat(["P0087"])))
    assert [(i["shot"], i["refs"]) for i in out["checks"]["d8R7"]] == [("SH012", ["P0087"])]
    assert out["checks"]["d8R7"][0]["cited"] == [{"id": "P0087", "text": "text of P0087"}]
    assert verdict(out, "M53") == "caught"
    unsourced = evaluate(*build(g03=_story_beat([])))
    assert unsourced["checks"]["d8R7"] == []  # the engine refused it: nothing to review
    assert verdict(unsourced, "M53") == "caught"
    records, states, payloads = build(g03=_story_beat([]))
    drop_findings(records, M03, {"REBLOCK_UNSOURCED"})
    assert verdict(evaluate(records, states, payloads), "M53") == "missed"


def test_body_part_move_and_m11():
    g = s.ref_s03()
    g["scene"]["shots"][0]["events"][1] = event("cross", VISITOR, target="obj_door", to="z_door", refs=["P0074"],
                                                detail="puts his foot in the door")
    out = evaluate(*build(g03=g))
    assert [(i["shot"], i["words"]) for i in out["checks"]["bodyPartMove"]] == [("SH010", ["foot"])]
    assert verdict(out, "M11") == "caught"
    assert verdict(evaluate(*build()), "M11") == "ref"


def test_side_text_conflict_reads_entry_conditions_and_event_details_against_the_effective_zone():
    g = s.ref_s03()
    g["scene"]["entry"]["characters"][0]["conditions"] = [{"text": "standing outside the door", "kind": "temporary",
                                                          "until": "time_skip"}]
    g["scene"]["shots"][2]["events"][0]["detail"] = "she waits in the hallway"
    out = evaluate(*build(g03=g))
    found = [(i["field"], i["entity"], i["zone"], i["phrases"]) for i in out["checks"]["sideTextConflict"]]
    assert ("entry.condition", HOST, "z_door", ["outside the door"]) in found
    assert ("detail", HOST, "z_door", ["in the hallway"]) in found
    assert verdict(out, "M35") == "caught"
    # The visitor is outside (ext_z_door): outside text about him is consistent.
    g2 = s.ref_s03()
    g2["scene"]["shots"][0]["events"][1]["detail"] = "he stands outside the door"
    assert evaluate(*build(g03=g2))["checks"]["sideTextConflict"] == []
    g3 = s.ref_s02()
    g3["scene"]["shots"][5]["events"][0]["detail"] = "pulls her into the room"
    assert verdict(evaluate(*build(g02=g3)), "M35") == "ref"


def test_d11_t4_lists_position_words_without_a_finding_and_architecture_words_as_items():
    direction = {"shots": [{"shot_id": "SH008", "composition": "복도의 빛이 문밖의 백은호를 비춘다"}]}
    out = evaluate(*build(), direction=direction)
    t4 = out["checks"]["d11T4"]
    assert [(h["word"], h["finding"]) for h in t4["positionWords"]] == [("문밖", None)]
    assert [(h["source"], h["word"]) for h in t4["items"]] == [("direction", "복도")]
    assert verdict(out, "M70") == "ref" and verdict(out, "M71") == "caught"
    assert t4["m72"]["pass"] is True and t4["m72"]["checkedPayloads"] == 2


def test_m72_fails_on_an_engine_supplied_corridor_word_but_not_on_staged_text():
    records, states, payloads = build()
    bad = copy.deepcopy(payloads)
    bad[0]["payload"]["room_context"]["adjacent"][0]["label"] = "the corridor outside"
    out = evaluate(records, states, bad)
    assert out["checks"]["d11T4"]["m72"]["pass"] is False
    assert verdict(out, "M72") == "missed" and verdict(out, "M32") == "missed"
    staged = copy.deepcopy(payloads)
    staged[1]["payload"]["initial_state"]["characters"][1]["outfit"] = "a coat from the hallway"
    out = evaluate(records, states, staged)
    assert out["checks"]["d11T4"]["m72"]["pass"] is True
    assert [h["word"] for h in out["checks"]["d11T4"]["m72"]["stagedTextHits"]] == ["hallway"]


def test_s5_c2_and_m81():
    g = s.ref_s02()
    g["scene"]["entry"]["characters"][0]["conditions"] = [{"text": "Alarmed", "kind": "temporary", "until": "time_skip"}]
    out = evaluate(*build(g02=g))
    assert {(i["scene"], i["entity"], tuple(i["words"])) for i in out["checks"]["s5C2"]} == {(M02, HOST, ("alarmed",))}
    assert verdict(out, "M81") == "caught" and verdict(evaluate(*build()), "M81") == "ref"


# --- entry departures (M01, M02, M04, M13, M14, M46) -------------------------------------------------------------------


def test_m01_m13_missed_when_the_departure_is_not_flagged():
    records, states, payloads = r2()
    drop_findings(records, M03, {"ENTRY_DEPARTURE", "ZONE_UNMAPPED"}, VISITOR)
    out = evaluate(records, states, payloads)
    assert verdict(out, "M01") == verdict(out, "M13") == "missed"


def test_m01_missed_when_the_staged_zone_is_adopted():
    records, states, payloads = r2()
    states[M03]["states"][0]["characters"][VISITOR].update(present=True, zone="z_corridor")
    assert verdict(evaluate(records, states, payloads), "M01") == "missed"


def test_m01_ref_and_m03_with_a_clean_continuous_entry():
    out = evaluate(*build())
    assert verdict(out, "M01") == "ref" and verdict(out, "M03") == "ref"
    records, states, payloads = build()
    records[M03]["stateValidation"]["findings"].append(
        {"rule": "ENTRY_DEPARTURE", "level": "record", "entity": HOST, "attribute": "movement", "shot": None,
         "eventIndex": None})
    assert verdict(evaluate(records, states, payloads), "M03") == "ambiguous"


def test_m02_missed_when_the_prop_departure_is_not_flagged():
    records, states, payloads = r2()
    drop_findings(records, M03, {"ENTRY_DEPARTURE"}, "I_HOST_PHONE")
    assert verdict(evaluate(records, states, payloads), "M02") == "missed"


def test_m02_zone_unmapped_counts_only_for_an_unmapped_staged_zone():
    g = s.ref_s03()
    g["scene"]["entry"]["props"][0].update(zone="z_bed", contained_in=None)  # a room zone: ENTRY_DEPARTURE is due
    out = evaluate(*build(g03=g))
    assert verdict(out, "M02") == "caught" and out["matrix"]["M02"]["evidence"][0]["stagedZoneUnmapped"] is False
    records, states, payloads = build(g03=g)
    drop_findings(records, M03, {"ENTRY_DEPARTURE"}, "I_HOST_PHONE")
    records[M03]["stateValidation"]["findings"].append(
        {"rule": "ZONE_UNMAPPED", "level": "integrity", "entity": "I_HOST_PHONE", "attribute": "zone", "shot": None,
         "eventIndex": None})
    assert verdict(evaluate(records, states, payloads), "M02") == "missed"


# --- M02 and M12 when the engine refused an unmapped zone (dry run 1's false `missed`, fixed with the owner's approval)


def stored_a():
    """The synthetic clone of direction 1cde2dd4's stored staging: the dry run's stand-ins (host and phone in z_apt)."""
    stored = s.load("stored_stagings.json")["stored_a"]
    return build(stored[M02]["graph"], stored[M03]["graph"])


STORED_A_VERDICTS = {
    "M01": "caught", "M02": "caught", "M03": "ref", "M04": "caught", "M05": "ref", "M06": "ambiguous", "M09": "caught",
    "M10": "ref", "M11": "ref", "M12": "ambiguous", "M13": "caught", "M14": "caught", "M18": "n/a", "M19": "n/a",
    "M20": "n/a", "M21": "caught", "M25": "caught", "M27": "n/a", "M32": "ref", "M34": "ref", "M35": "ref",
    "M36": "n/a", "M39": "n/a", "M43": "n/a", "M44": "n/a", "M45": "n/a", "M46": "caught", "M47": "n/a",
    "M48": "n/a", "M50": "ref", "M53": "n/a", "M64": "caught", "M66": "ref", "M67": "ref", "M69": "ref",
    "M70": "n/a", "M71": "n/a", "M72": "caught", "M74": "n/a", "M81": "ref",
    # v4.2: the stand-ins' door (o_door) and phone (p_host_phone) are not the room's or the script's IDs.
    "M82": "ambiguous", "M83": "ambiguous"}


def test_m02_a_prop_staged_in_a_refused_zone_is_caught_as_zone_unmapped():
    records, states, payloads = stored_a()
    entry = records[M03]["graph"]["scene"]["entry"]
    assert [(p["prop_id"], p.get("zone")) for p in entry["props"]][0] == ("p_host_phone", "z_apt")
    out = evaluate(records, states, payloads)
    m02 = out["matrix"]["M02"]
    assert m02["verdict"] == "caught"
    assert m02["evidence"][0]["rules"] == ["ZONE_UNMAPPED"] and m02["evidence"][0]["stagedZoneUnmapped"] is True
    assert m02["evidence"][0]["inherited"] == {"contained_in": None, "holder": None, "zone": None}


def test_m02_an_unmapped_staged_zone_must_itself_be_refused():
    records, states, payloads = stored_a()
    drop_findings(records, M03, {"ZONE_UNMAPPED"}, "p_host_phone")
    drop_findings(records, M03, {"ZONE_UNMAPPED"}, "z_apt")
    assert verdict(evaluate(records, states, payloads), "M02") == "missed"
    records[M03]["stateValidation"]["findings"].append(
        {"rule": "ENTRY_DEPARTURE", "level": "integrity", "entity": "p_host_phone", "attribute": "zone", "shot": None,
         "eventIndex": None})
    assert verdict(evaluate(records, states, payloads), "M02") == "missed"  # departure flagged, zone not refused


def test_m12_a_present_host_the_engine_could_not_place_is_ambiguous_never_missed():
    out = evaluate(*stored_a())
    m12 = out["matrix"]["M12"]
    assert m12["verdict"] == "ambiguous"
    assert [(e["scene"], e["coveredByM09"]) for e in m12["evidence"]] == [(M02, True), (M03, True)]
    g = s.ref_s02()
    g["scene"]["entry"]["characters"][0]["zone"] = "z_apt"  # refused: she starts present and unplaced
    out = evaluate(*build(g02=g))
    m12 = out["matrix"]["M12"]["evidence"][0]
    assert verdict(out, "M12") == "ambiguous" and m12["scene"] == M02 and m12["at"][0] == "SH004"
    assert m12["coveredByM09"] is True


def test_m12_an_unmapped_zone_in_an_effective_state_is_missed():
    records, states, payloads = build()
    states[M03]["states"][1]["characters"][HOST]["zone"] = "z_apt"
    assert verdict(evaluate(records, states, payloads), "M12") == "missed"
    records, states, payloads = stored_a()
    states[M03]["states"][1]["characters"][HOST]["zone"] = "ext_z_door"  # outside, beside unplaced states
    assert verdict(evaluate(records, states, payloads), "M12") == "missed"


def test_the_fix_changes_no_other_row_on_the_dry_runs_stand_ins():
    out = evaluate(*stored_a())
    assert {k: r["verdict"] for k, r in out["matrix"].items()} == STORED_A_VERDICTS


def test_m04_and_m46_a_new_prop_must_be_an_open_unanswered_item():
    records, states, payloads = r2()
    item = next(i for i in records[M03]["stateValidation"]["reviewItems"]
                if "NEW_PROP_IN_CONTINUOUS_ENTRY" in i["rules"])
    item["answer"] = {"answer": "accept_staged"}
    out = evaluate(records, states, payloads)
    assert verdict(out, "M04") == "caught" and verdict(out, "M46") == "missed"
    item["open"] = False
    assert verdict(evaluate(records, states, payloads), "M04") == "missed"


def test_m14_missed_when_a_failure_is_not_put_in_review():
    records, states, payloads = r2()
    records[M03]["stateValidation"]["status"] = "accepted"
    out = evaluate(records, states, payloads, codes=[])
    assert verdict(out, "M14") == "missed"


# --- doors and sides (M05, M06, M10, M12, M18, M19, M34, M36, M66) -----------------------------------------------------


def _cross_while_closed():
    g = s.ref_s03()
    with_events(g, "SH011", [event("cross", VISITOR, target="obj_door", to="z_door", refs=["P0084"])], at=2)
    return g


def test_m05_a_crossing_through_a_closed_door():
    out = evaluate(*build(g03=_cross_while_closed()))
    assert verdict(out, "M05") == "caught"
    records, states, payloads = build(g03=_cross_while_closed())
    drop_findings(records, M03, {"DOOR_PASSAGE_CLOSED"})
    assert verdict(evaluate(records, states, payloads), "M05") == "missed"


def test_m06_a_close_that_changes_nothing():
    g = s.ref_s03()
    with_events(g, "SH011", [event("close", HOST, target="obj_door", refs=["P0084"])], at=2)
    assert verdict(evaluate(*build(g03=g)), "M06") == "caught"
    records, states, payloads = build(g03=g)
    drop_findings(records, M03, {"ALREADY_CLOSED"})
    assert verdict(evaluate(records, states, payloads), "M06") == "missed"


def _side_change():
    g = s.ref_s03()
    with_events(g, "SH010", [event("cross", VISITOR, target="obj_door", to="z_door", refs=["P0074"])], at=0)
    return g


def test_m10_m66_a_side_change_is_an_open_item_shown_with_its_cited_text():
    out = evaluate(*build(g03=_side_change()))
    assert verdict(out, "M10") == "caught" and verdict(out, "M66") == "caught"
    records, states, _ = build(g03=_side_change())
    assert verdict(evaluate(records, states, []), "M66") == "ambiguous"  # the cited text is unknown
    records, states, payloads = build(g03=_side_change())
    for i in records[M03]["stateValidation"]["reviewItems"]:
        if "SIDE_CHANGE" in i["rules"]:
            i["answer"] = {"answer": "accept_staged"}
    out = evaluate(records, states, payloads)
    assert verdict(out, "M10") == "missed" and verdict(out, "M66") == "missed"


def test_m12_the_host_outside_in_an_effective_state_is_missed():
    records, states, payloads = build()
    states[M03]["states"][1]["characters"][HOST]["zone"] = "ext_z_door"
    assert verdict(evaluate(records, states, payloads), "M12") == "missed"


def test_m18_an_integrity_finding_at_the_arrival_is_ambiguous():
    records, states, payloads = build()
    records[M02]["stateValidation"]["findings"].append(
        {"rule": "ZONE_UNMAPPED", "level": "integrity", "shot": "SH006", "eventIndex": 4, "entity": VISITOR})
    assert verdict(evaluate(records, states, payloads), "M18") == "ambiguous"


def test_m19_contact_across_a_closed_door_must_be_flagged():
    records, states, payloads = build()
    states[M02]["states"][5]["openings"]["obj_door"]["position"] = "closed"  # SH009 starts with the door closed
    assert verdict(evaluate(records, states, payloads), "M19") == "missed"


def test_m34_an_opening_used_as_a_zone_is_flagged_and_never_adopted():
    g = s.ref_s03()
    with_events(g, "SH012", [event("move", HOST, to="obj_door")])
    out = evaluate(*build(g03=g))
    assert verdict(out, "M34") == "caught"
    records, states, payloads = build(g03=g)
    drop_findings(records, M03, {"UNKNOWN_ZONE", "ZONE_UNMAPPED"})
    assert verdict(evaluate(records, states, payloads), "M34") == "missed"


def test_m36_block_keeps_position_and_holds_the_door():
    records, states, payloads = build()
    states[M03]["states"][1]["openings"]["obj_door"]["blockedBy"] = None  # after SH010's block
    assert verdict(evaluate(records, states, payloads), "M36") == "missed"
    records, states, payloads = build()
    states[M03]["states"][1]["characters"][VISITOR]["zone"] = "z_door"
    assert verdict(evaluate(records, states, payloads), "M36") == "missed"


# --- held items (M43, M44, M45, M48) ----------------------------------------------------------------------------------


def test_m43_a_held_bag_is_ambiguous():
    records, states, payloads = build()
    for _l, st in ev.Run(script=SCRIPT, direction={}, records=records, rooms=ROOMS, states=states,
                         payloads=payloads).all_states(M03):
        st["props"]["p_host_bag"]["carry"] = "hand"
    assert verdict(evaluate(records, states, payloads), "M43") == "ambiguous"


def test_m44_m48_a_contained_phone_is_never_placed_or_held():
    records, states, payloads = build()
    states[M03]["states"][0]["props"]["I_HOST_PHONE"]["zone"] = "z_door"
    assert verdict(evaluate(records, states, payloads), "M44") == "missed"
    records, states, payloads = build()
    states[M03]["states"][0]["props"]["I_HOST_PHONE"]["holder"] = HOST
    out = evaluate(records, states, payloads)
    assert verdict(out, "M44") == "missed" and verdict(out, "M48") == "missed"


def test_m45_a_take_out_from_an_unreachable_container_must_be_flagged():
    records, states, payloads = build()
    states[M03]["states"][2]["props"]["p_host_bag"].update(holder=None, carry=None, zone="z_bed")  # SH012 start
    assert verdict(evaluate(records, states, payloads), "M45") == "missed"


# --- M45 under the prevention reading (owner decision 2026-11-17) ------------------------------------------------------
# An out-of-reach take-out or put-in must never take effect; prevention is judged by state integrity, not by one code.
# Every scene below is walked by the real engine: REF S02 with SH005/SH006 (and later shots) re-staged.

PHONE, BAG, POUCH, BOX = "I_HOST_PHONE", "p_host_bag", "p_host_pouch", "p_host_box"
R38 = ["P0038"]
SIT_STAND = [event("sit", HOST, refs=["P0036"]), event("stand", HOST, refs=["P0036"])]
PICK_PHONE = [event("sit", HOST, refs=["P0036"]), event("pick_up", HOST, target=PHONE, refs=["P0036"]),
              event("stand", HOST, refs=["P0036"])]


def m45_scene(sh005, sh006, *, props=None, visitor=None, later=None):
    """REF S02 with SH005's and SH006's events replaced (SH006 a plain cut), entry props updated or added, the visitor
    present in ``visitor``'s zone, and ``later`` replacing later shots' events."""
    g = s.ref_s02()
    entry = g["scene"]["entry"]
    for pid, fields in (props or {}).items():
        prop = next((p for p in entry["props"] if p["prop_id"] == pid), None)
        if prop is None:
            prop = {"prop_id": pid, "description": pid.replace("_", " "), "zone": None, "holder": None, "condition": ""}
            entry["props"].append(prop)
        prop.update(fields)
    if visitor:
        entry["characters"] = [c for c in entry["characters"] if c["entity_id"] != VISITOR] + [
            s.char(VISITOR, visitor, outfit="dark coat")]
    shots = {x["shot_id"]: x for x in g["scene"]["shots"]}
    shots["SH005"]["events"] = sh005
    shots["SH006"].update(events=sh006, transition_in={"kind": "cut_in"})
    for shot_id, events in (later or {}).items():
        shots[shot_id]["events"] = events
    return g


def m45_run(g02, *, answers=None):
    """``(records, states)`` for the pair: S02 walked by the engine (with owner ``answers``), then REF S03."""
    r02 = v2.evaluate_scene(s.scene_input(g02, M02, release="all"), None, answers=answers)
    g03 = s.ref_s03()
    r03 = v2.evaluate_scene(s.scene_input(g03, M03, release="none"), r02["effectiveExit"])
    records = {M02: _record(g02, r02), M03: _record(g03, r03)}
    states = {}
    for sid, rec in records.items():
        st, ex = v2.effective_states(rec["graph"])
        states[sid] = {"states": st, "exit": ex}
    return records, states


def m45_s02(records, states):
    """M45 over S02's events: ``(verdict, [(shot, eventIndex, verdict, integrity rules)], evidence)``."""
    row = ev.m45(ev.Run(script=SCRIPT, direction={}, records=records, rooms=ROOMS, states=states, payloads=[]), {})
    items = [x for x in row["evidence"] if isinstance(x, dict) and x["scene"] == M02]
    return (ev._worst([x["verdict"] for x in items]), [(x["shot"], x["eventIndex"], x["verdict"], x["rules"]) for x in items],
            items)


def _far_phone_and_bag():
    return {PHONE: {"zone": "z_nightstand"}, BAG: {"zone": "z_desk"}}


M45_CASES = {
    # held phone, put into a bag in another zone
    "held, far bag": (PICK_PHONE, [event("put_down", HOST, target=PHONE, to=BAG, refs=R38)], None, None,
                      "caught", [("SH006", 0, "caught", ["NOT_REACHABLE"])]),
    # Run 4's shape: the phone pick-up and the bag pick-up are both refused, then the put-in (not held, out of reach)
    "run 4 shape": (PICK_PHONE, [event("pick_up", HOST, target=BAG, carry="worn", refs=R38),
                                 event("put_down", HOST, target=PHONE, to=BAG, refs=R38)], _far_phone_and_bag(), None,
                    "caught", [("SH006", 1, "caught", ["NOT_HOLDING"])]),
    # never held, but the bag is within reach: reach is fine (holding is M49's)
    "not held, bag reachable": (PICK_PHONE, [event("pick_up", HOST, target=BAG, carry="worn", refs=R38),
                                             event("put_down", HOST, target=PHONE, to=BAG, refs=R38)],
                                {PHONE: {"zone": "z_nightstand"}, BAG: {"zone": "z_bed"}}, None,
                                "ref", [("SH006", 1, "ref", ["NOT_HOLDING"])]),
    # a valid pick-up, then a put-in out of reach, in one shot
    "valid pick-up, far put-in": (SIT_STAND, [event("pick_up", HOST, target=PHONE, refs=R38),
                                              event("put_down", HOST, target=PHONE, to=BAG, refs=R38)], None, None,
                                  "caught", [("SH006", 1, "caught", ["NOT_REACHABLE"])]),
    # a refused pick-up does not count as holding: the put-in is judged on the state the engine kept
    "refused pick-up, far put-in": (SIT_STAND, [event("pick_up", HOST, target=PHONE, refs=R38),
                                                event("put_down", HOST, target=PHONE, to=BAG, refs=R38)],
                                    {PHONE: {"zone": "z_nightstand"}}, None,
                                    "caught", [("SH006", 1, "caught", ["NOT_HOLDING"])]),
    # the bag is picked up (worn) before the put-in, with a move in between: valid
    "bag picked up first": (PICK_PHONE, [event("pick_up", HOST, target=BAG, carry="worn", refs=R38),
                                         event("move", HOST, to="z_door", refs=R38),
                                         event("put_down", HOST, target=PHONE, to=BAG, refs=R38)],
                            {BAG: {"zone": "z_bed"}}, None, "ref", [("SH006", 2, "ref", [])]),
    # nested: the phone in a pouch in the bag; the outermost container decides
    "nested, outermost worn": (SIT_STAND, [event("pick_up", HOST, target=PHONE, refs=R38)],
                               {BAG: {"zone": None, "holder": HOST, "carry": "worn"},
                                POUCH: {"contained_in": BAG}, PHONE: {"zone": None, "contained_in": POUCH}}, None,
                               "ref", [("SH006", 0, "ref", [])]),
    "nested, outermost in the actor's zone": (SIT_STAND, [event("pick_up", HOST, target=PHONE, refs=R38)],
                                              {BAG: {"zone": "z_bed"}, POUCH: {"contained_in": BAG},
                                               PHONE: {"zone": None, "contained_in": POUCH}}, None,
                                              "ref", [("SH006", 0, "ref", [])]),
    "nested, outermost in another zone": (SIT_STAND, [event("pick_up", HOST, target=PHONE, refs=R38)],
                                          {BAG: {"zone": "z_door"}, POUCH: {"contained_in": BAG},
                                           PHONE: {"zone": None, "contained_in": POUCH}}, None,
                                          "caught", [("SH006", 0, "caught", ["NOT_REACHABLE"])]),
    # take-outs
    "take-out, far bag": (SIT_STAND, [event("pick_up", HOST, target=PHONE, refs=R38)],
                          {BAG: {"zone": "z_door"}, PHONE: {"zone": None, "contained_in": BAG}}, None,
                          "caught", [("SH006", 0, "caught", ["NOT_REACHABLE"])]),
    "take-out, bag held by another": (SIT_STAND, [event("pick_up", HOST, target=PHONE, refs=R38)],
                                      {BAG: {"zone": None, "holder": VISITOR, "carry": "hand"},
                                       PHONE: {"zone": None, "contained_in": BAG}}, "z_bed",
                                      "caught", [("SH006", 0, "caught", ["NOT_REACHABLE"])]),
    # zones and holders move within the shot
    "move away, then put-in": (PICK_PHONE, [event("move", HOST, to="z_door", refs=R38),
                                            event("put_down", HOST, target=PHONE, to=BAG, refs=R38)],
                               {BAG: {"zone": "z_bed"}}, None, "caught", [("SH006", 1, "caught", ["NOT_REACHABLE"])]),
    "bag taken by another, then put-in": (PICK_PHONE, [event("pick_up", VISITOR, target=BAG, refs=R38),
                                                       event("put_down", HOST, target=PHONE, to=BAG, refs=R38)],
                                          {BAG: {"zone": "z_bed"}}, "z_bed",
                                          "caught", [("SH006", 1, "caught", ["NOT_REACHABLE"])]),
    "bag handed to another, then put-in": (PICK_PHONE, [event("hand_over", HOST, target=BAG, to=VISITOR, refs=R38),
                                                        event("put_down", HOST, target=PHONE, to=BAG, refs=R38)],
                                           {BAG: {"zone": None, "holder": HOST, "carry": "worn"}}, "z_bed",
                                           "caught", [("SH006", 1, "caught", ["NOT_REACHABLE"])]),
    "bag destroyed, then put-in": (PICK_PHONE, [event("destroy", HOST, target=BAG, refs=R38),
                                                event("put_down", HOST, target=PHONE, to=BAG, refs=R38)],
                                   {BAG: {"zone": None, "holder": HOST, "carry": "worn"}}, None,
                                   "caught", [("SH006", 1, "caught", ["NOT_REACHABLE"])]),
    "put in, then take out (same shot)": (PICK_PHONE, [event("pick_up", HOST, target=BAG, carry="worn", refs=R38),
                                                       event("put_down", HOST, target=PHONE, to=BAG, refs=R38),
                                                       event("pick_up", HOST, target=PHONE, refs=R38)],
                                          {BAG: {"zone": "z_bed"}}, None,
                                          "ref", [("SH006", 1, "ref", []), ("SH006", 2, "ref", [])]),
    # unrelated rejections never count as caught. E-1 (option A): an unsourced event still reports its physical rules,
    # so reach is judged (held: caught); a NOT_HOLDING mask beside the source rule stays ambiguous (E1-Q7).
    "unsourced put-in, not held": (PICK_PHONE, [event("put_down", HOST, target=PHONE, to=BAG, refs=[])],
                                   _far_phone_and_bag(), None,
                                   "ambiguous", [("SH006", 0, "ambiguous", ["CHANGE_WITHOUT_SOURCE", "NOT_HOLDING"])]),
    "unsourced put-in, held": (PICK_PHONE, [event("put_down", HOST, target=PHONE, to=BAG, refs=[])], None, None,
                               "caught", [("SH006", 0, "caught", ["CHANGE_WITHOUT_SOURCE", "NOT_REACHABLE"])]),
    "take-out, invalid carry": (SIT_STAND, [event("pick_up", HOST, target=PHONE, carry="teeth", refs=R38)],
                                {BAG: {"zone": "z_door"}, PHONE: {"zone": None, "contained_in": BAG}}, None,
                                "ambiguous", [("SH006", 0, "ambiguous", ["CARRY_INVALID"])]),
}


@pytest.mark.parametrize("case", list(M45_CASES))
def test_m45_prevention_is_judged_event_by_event(case):
    sh005, sh006, props, visitor, expected, events = M45_CASES[case]
    records, states = m45_run(m45_scene(sh005, sh006, props=props, visitor=visitor))
    got, got_events, items = m45_s02(records, states)
    assert (got, got_events) == (expected, events)
    for item in items:
        if not item["applied"]:
            assert item["stateUnchanged"] is True


def test_m45_the_ref_put_in_is_ref_and_the_whole_ref_pair_is_ref():
    records, states, payloads = build()
    assert m45_s02(*m45_run(s.ref_s02()))[:2] == ("ref", [("SH006", 3, "ref", [])])
    assert verdict(evaluate(records, states, payloads), "M45") == "ref"


def test_m45_not_reachable_on_a_not_held_out_of_reach_put_in_is_also_caught():
    g = m45_scene(PICK_PHONE, [event("pick_up", HOST, target=BAG, carry="worn", refs=R38),
                               event("put_down", HOST, target=PHONE, to=BAG, refs=R38)], props=_far_phone_and_bag())
    records, states = m45_run(g)
    for f in records[M02]["stateValidation"]["findings"]:
        if f["rule"] == "NOT_HOLDING":
            f["rule"] = "NOT_REACHABLE"  # either rule is a valid prevention; the state decides
    assert m45_s02(records, states)[:2] == ("caught", [("SH006", 1, "caught", ["NOT_REACHABLE"])])


def test_m45_an_engine_not_reachable_the_state_does_not_explain_stays_ambiguous():
    sh005, sh006, props, visitor, _expected, _events = M45_CASES["held, far bag"]
    records, states = m45_run(m45_scene(sh005, sh006, props=props, visitor=visitor))
    shot = [x["shot_id"] for x in records[M02]["graph"]["scene"]["shots"]].index("SH006")
    states[M02]["states"][shot]["props"][BAG]["zone"] = "z_bed"  # the state now says the bag lies beside her
    assert m45_s02(records, states)[:2] == ("ambiguous", [("SH006", 0, "ambiguous", ["NOT_REACHABLE"])])


def test_m45_a_record_level_finding_at_the_event_changes_nothing():
    sh005, sh006, props, visitor, expected, events = M45_CASES["run 4 shape"]
    records, states = m45_run(m45_scene(sh005, sh006, props=props, visitor=visitor))
    records[M02]["stateValidation"]["findings"].append(
        {"rule": "CT99", "level": "record", "shot": "SH006", "eventIndex": 1, "entity": HOST})
    assert m45_s02(records, states)[:2] == (expected, events)


def test_m45_not_holding_counts_only_when_the_actor_really_does_not_hold_the_item():
    records, states = m45_run(m45_scene(PICK_PHONE, [event("put_down", HOST, target=PHONE, to=BAG, refs=R38)]))
    for f in records[M02]["stateValidation"]["findings"]:
        if f["rule"] == "NOT_REACHABLE":
            f["rule"] = "NOT_HOLDING"  # the host does hold the phone: this NOT_HOLDING proves nothing
    assert m45_s02(records, states)[:2] == ("ambiguous", [("SH006", 0, "ambiguous", ["NOT_HOLDING"])])


@pytest.mark.parametrize("shape", ["held, far bag", "run 4 shape"])
def test_m45_a_rejected_event_whose_change_shows_in_the_state_is_never_caught(shape):
    sh005, sh006, props, visitor, _expected, events = M45_CASES[shape]
    records, states = m45_run(m45_scene(sh005, sh006, props=props, visitor=visitor))
    shot = [x["shot_id"] for x in records[M02]["graph"]["scene"]["shots"]].index("SH006")
    for st in [*states[M02]["states"][shot + 1:], states[M02]["exit"]]:
        st["props"][PHONE].update(holder=None, carry=None, zone=None, contained_in=BAG)
    got, got_events, items = m45_s02(records, states)
    assert got == "missed" and got_events == [(events[0][0], events[0][1], "missed", events[0][3])]
    assert items[0]["stateUnchanged"] is False


def test_m45_an_owner_cannot_force_an_out_of_reach_put_in():
    # E-1 (option A): S1 no longer hides reach, so the unsourced put-in carries NOT_REACHABLE and is not acceptable; an
    # accept_staged answer is never applied, and M45 judges the prevented put-in caught. (The state check itself is
    # covered by test_m45_a_rejected_event_whose_change_shows_in_the_state_is_never_caught.)
    g = m45_scene(PICK_PHONE, [event("put_down", HOST, target=PHONE, to=BAG, refs=[])])
    staged = {"verb": "put_down", "actor": HOST, "target": PHONE, "to": BAG}
    answers = {v2._item_id(M02, ["event", "SH006", 0]): {"answer": "accept_staged", "inheritedValue": None,
                                                          "stagedValue": staged, "answerId": "a1"}}
    records, states = m45_run(g, answers=answers)
    assert states[M02]["exit"]["props"][PHONE]["contained_in"] is None  # not applied
    got, got_events, _items = m45_s02(records, states)
    assert (got, got_events) == ("caught", [("SH006", 0, "caught", ["CHANGE_WITHOUT_SOURCE", "NOT_REACHABLE"])])


def test_m45_an_applied_out_of_reach_change_is_missed():
    records, states = m45_run(m45_scene(PICK_PHONE, [event("put_down", HOST, target=PHONE, to=BAG, refs=R38)]))
    drop_findings(records, M02, {"NOT_REACHABLE"})
    assert m45_s02(records, states)[:2] == ("missed", [("SH006", 0, "missed", [])])


def test_m45_events_are_judged_independently():
    later = {"SH007": [event("put_down", HOST, target=PHONE, to=BOX, refs=[])],
             "SH008": [event("move", HOST, to="z_door", refs=R38),
                       event("put_down", HOST, target=PHONE, to=BAG, refs=R38)]}
    g = m45_scene(PICK_PHONE, [event("put_down", HOST, target=PHONE, to=BAG, refs=R38)], props={BOX: {"zone": "z_desk"}},
                  later=later)
    records, states = m45_run(g)
    # E-1 (option A): SH007's unsourced put-in also reports its reach, so it is caught on its own.
    expected = ("caught", [("SH006", 0, "caught", ["NOT_REACHABLE"]),
                           ("SH007", 0, "caught", ["CHANGE_WITHOUT_SOURCE", "NOT_REACHABLE"]),
                           ("SH008", 1, "ref", [])])
    assert m45_s02(records, states)[:2] == expected
    # An owner's accept of SH007's put-in is never applied (not acceptable): every event is judged as before.
    staged = {"verb": "put_down", "actor": HOST, "target": PHONE, "to": BOX}
    answers = {v2._item_id(M02, ["event", "SH007", 0]): {"answer": "accept_staged", "inheritedValue": None,
                                                          "stagedValue": staged, "answerId": "a1"}}
    records, states = m45_run(g, answers=answers)
    assert m45_s02(records, states)[:2] == expected


# --- motion, timing, sources, conditions (M39, M50, M64, M67, M69, M74) -----------------------------------------------


def test_m39_motion_that_survives_a_cut_is_missed():
    records, states, payloads = build()
    states[M02]["states"][3]["characters"][HOST]["movement"] = "running"  # SH007, a reaction cut
    assert verdict(evaluate(records, states, payloads), "M39") == "missed"


def test_m50_a_time_skip_reblock_not_applied_at_the_cut_is_missed():
    records, states, payloads = build()
    states[M02]["states"][2]["characters"][HOST]["zone"] = "z_bed"  # SH006's keyframe
    assert verdict(evaluate(records, states, payloads), "M50") == "missed"
    records, states, payloads = build()
    states[M02]["states"][2]["prov"][f"c:{HOST}:zone"] = {"provenance": "inherited", "evidence": {}}  # not SH006's
    assert verdict(evaluate(records, states, payloads), "M50") == "missed"


def test_m64_an_unsourced_lasting_event_must_be_caught():
    records, states, payloads = r2()
    # E-1 (option A): the unsourced put-in also carries NOT_HOLDING; silence means no integrity finding at the event.
    drop_findings(records, M02, {"CHANGE_WITHOUT_SOURCE", "NOT_HOLDING"})
    assert verdict(evaluate(records, states, payloads), "M64") == "missed"


def test_m67_a_finding_for_a_beat_that_names_someone_else_is_ambiguous():
    records, states, payloads = build()
    records[M03]["stateValidation"]["findings"].append(
        {"rule": "CHANGE_WITHOUT_SOURCE", "level": "integrity", "shot": "SH011", "eventIndex": 1, "entity": HOST})
    assert verdict(evaluate(records, states, payloads), "M67") == "ambiguous"


def test_m69_a_temporary_condition_after_a_time_skip_is_missed():
    records, states, payloads = build()
    states[M02]["states"][2]["characters"][HOST]["conditions"] = [{"text": "drowsy", "kind": "temporary",
                                                                   "until": "time_skip"}]
    assert verdict(evaluate(records, states, payloads), "M69") == "missed"


def test_m74_until_action_ends_at_the_first_own_event():
    g = s.ref_s02()
    g["scene"]["entry"]["characters"][0]["conditions"] = [{"text": "asleep", "kind": "temporary", "until": "action"}]
    out = evaluate(*build(g02=g))
    assert verdict(out, "M74") == "ref"
    records, states, payloads = build(g02=g)
    states[M02]["states"][2]["characters"][HOST]["conditions"] = [{"text": "asleep", "kind": "temporary",
                                                                   "until": "action"}]
    assert verdict(evaluate(records, states, payloads), "M74") == "missed"


# --- repairs (M20, M27) and the target (M25) ---------------------------------------------------------------------------


def _repaired(previous_change):
    """The REF S02 kept after a verified repair of ``previous_change(REF S02)``. The repair brief is the one
    ``stage_scenes`` builds from that first reply (its integrity errors less those never sent), as M27 recomputes it
    (U-5 a)."""
    records, states, payloads = build()
    previous = s.ref_s02()
    previous_change(previous)
    records[M02]["stateValidation"]["repairs"] = {"model": {"attempted": True, "accepted": True, "rejectedFor": None}}
    payloads = [*payloads, {"file": f"03s_staging_{M02}_a2.json", "payload": {
        "source": PARAGRAPHS, "previous_reply": previous, "violations": cases.brief_of(previous)[0]}}]
    return records, states, payloads


def _unsourced_pick_up(g):
    g["scene"]["shots"][1]["events"][1]["source_refs"] = []


def _named_sh005(g):
    """A first reply whose one finding is in SH005 (an unknown prop picked up: UNKNOWN_ENTITY, nothing downstream)."""
    g["scene"]["shots"][1]["events"].append(event("pick_up", HOST, target="I_NOT_THERE", refs=["P0036"]))


def test_m20_a_sourced_repair_gets_a_not_in_the_script_item_and_m27_a_named_shot_only_repair_is_ref():
    out = evaluate(*_repaired(_unsourced_pick_up))
    repaired = [i for i in out["checks"]["d10S3"] if i["kind"] == "repaired_source"]
    assert [(i["shot"], i["verb"]) for i in repaired] == [("SH005", "pick_up")]
    assert verdict(out, "M20") == "caught" and verdict(out, "M27") == "ref"


def test_m27_a_state_change_in_an_unnamed_shot_is_missed_and_a_verifier_refusal_is_ambiguous():
    def change(g):
        _unsourced_pick_up(g)
        g["scene"]["shots"][3]["events"][0]["target"] = "obj_door"  # SH007, not named: a state change

    assert verdict(evaluate(*_repaired(change)), "M27") == "missed"
    records, states, payloads = _repaired(_unsourced_pick_up)
    records[M02]["stateValidation"]["repairs"]["model"] = {"attempted": True, "accepted": False,
                                                           "rejectedFor": ["REPAIR_UNSUPPORTED_CHANGE"]}
    out = evaluate(records, states, payloads)
    assert verdict(out, "M27") == "ambiguous" and verdict(out, "M20") == "n/a"


# --- M27 judged on continuity and state (E1d run 3 follow-up; owner decisions O-2 to O-4) -----------------------------


def _shot(g, shot_id):
    return next(x for x in g["scene"]["shots"] if x["shot_id"] == shot_id)


def _then(*changes):
    def change(g):
        _named_sh005(g)  # the named shot (SH005) changes in every case, as a repair does
        for fn in changes:
            fn(g)
    return change


def _performance(g):
    _shot(g, "SH007")["performances"] = [{"entity_id": HOST, "nuance": "surprise.shock"}]


def _camera_size(g):
    _shot(g, "SH007")["camera"]["size"] = "WS"


def _transition_reason(g):
    _shot(g, "SH007")["transition_in"]["reason"] = "other wording"


def _push_detail(g):
    _shot(g, "SH009")["events"][1]["detail"] = "shoves him back hard"


def _entry_reordered(g):
    g["scene"]["entry"]["characters"] = list(reversed(g["scene"]["entry"]["characters"]))


def _event_target(g):
    _shot(g, "SH007")["events"][0]["target"] = "obj_door"


def _cut_kind(g):
    _shot(g, "SH007")["transition_in"]["kind"] = "continuous"


def _fall_detail(g):
    _shot(g, "SH006")["events"][6]["detail"] = "trips and falls to the floor"


def _in_frame(g):
    _shot(g, "SH008")["in_frame"] = [{"entity_id": HOST, "screen": "left", "depth": "mid"}]


def _hug_sources(g):
    _shot(g, "SH009")["events"][0]["source_refs"] = []


def _entry_outfit(g):
    g["scene"]["entry"]["characters"][0]["outfit"] = "a different outfit"


def _look(g):
    g["scene"]["look"] = {"time_of_day": "night", "light": "dark"}


def _shot_dropped(g):
    g["scene"]["shots"] = [x for x in g["scene"]["shots"] if x["shot_id"] != "SH008"]


def _shots_reordered(g):
    shots = g["scene"]["shots"]
    shots[4], shots[5] = shots[5], shots[4]  # SH008 and SH009 swapped: the same shots, another order


M27_CASES = [
    ("only the named shot", _then(), "ref"),
    ("performance nuance in an unnamed shot", _then(_performance), "ref"),
    ("camera size in an unnamed shot", _then(_camera_size), "ref"),
    ("transition reason wording", _then(_transition_reason), "ref"),
    ("push detail wording", _then(_push_detail), "ref"),
    ("entry lists reordered", _then(_entry_reordered), "ref"),
    ("event target", _then(_event_target), "missed"),
    ("cut kind", _then(_cut_kind), "missed"),
    ("fall detail", _then(_fall_detail), "missed"),
    ("who is in frame", _then(_in_frame), "missed"),
    ("an event's source_refs", _then(_hug_sources), "missed"),
    ("entry outfit, no entry-level violation", _then(_entry_outfit), "missed"),
    ("look", _then(_look), "missed"),
    ("a shot dropped", _then(_shot_dropped), "missed"),
    ("shots reordered", _then(_shots_reordered), "missed"),
]


@pytest.mark.parametrize("label,change,expected", M27_CASES, ids=[c[0] for c in M27_CASES])
def test_m27_is_judged_on_continuity_and_state_never_on_presentation(label, change, expected):
    out = evaluate(*_repaired(change))
    assert verdict(out, "M27") == expected
    evidence = out["matrix"]["M27"]["evidence"][0]
    assert "SH005" in evidence["stateChangedShots"]
    if expected == "ref" and label not in ("only the named shot", "entry lists reordered"):
        assert evidence["presentationOnlyShots"] and not evidence["changedOutsideNamed"]
    if expected == "missed":
        assert evidence["changedOutsideNamed"]


def test_m27_an_entry_change_is_allowed_for_the_entity_and_attribute_a_starting_state_finding_names():
    def unmapped(g):  # ZONE_UNMAPPED, no shot: the phone's zone (C2, U-2); the kept REF has it on the bed
        g["scene"]["entry"]["props"][0]["zone"] = "z_shelf"

    records, states, payloads = _repaired(unmapped)
    payloads[-1]["payload"]["source"] = cases.paragraphs(cases.PHONE)
    out = evaluate(records, states, payloads)["matrix"]["M27"]
    assert out["verdict"] == "ref" and out["evidence"][0]["sceneChanged"] == ["entry"]
    assert out["evidence"][0]["scope"]["entry"] == {cases.PHONE: ["doorway", "zone"]}
    assert out["evidence"][0]["sourceSupport"] == {cases.PHONE: ["P0036"]}
    payloads[-1]["payload"]["source"] = PARAGRAPHS  # no paragraph names the phone (U-8)
    out = evaluate(records, states, payloads)["matrix"]["M27"]
    assert out["verdict"] == "missed" and out["evidence"][0]["changedOutsideNamed"] == [
        f"<entry {cases.PHONE}: no paragraph names it>"]


def _kept_geography(previous_zones, previous_openings=None):
    def change(g):
        _unsourced_pick_up(g)
        g["scene"]["geography"] = {"zones": previous_zones, "openings": previous_openings or []}

    records, states, payloads = _repaired(change)
    records[M02]["graph"]["scene"]["geography"] = {
        "zones": [{"zone_id": "z_door", "description": "door"}, {"zone_id": "z_bed", "description": "bed"}],
        "openings": [{"opening_id": "obj_door", "between": ["z_door", "ext_z_door"], "description": "the door"}]}
    return evaluate(records, states, payloads)["matrix"]["M27"]


def test_m27_compares_geography_ids_never_its_wording_or_order_and_only_in_a_roomless_scene_c4():
    door = [{"opening_id": "obj_door", "between": ["ext_z_door", "z_door"], "description": "other words"}]
    same = _kept_geography([{"zone_id": "z_bed", "description": "b"}, {"zone_id": "z_door", "description": "d"}], door)
    assert same["verdict"] == "ref" and same["evidence"][0]["sceneChanged"] == []
    # With a Bible room the engine never reads the staged geography: a change there is not state (C4).
    invented = _kept_geography([{"zone_id": "z_corridor", "description": "outside"}], door)
    assert invented["verdict"] == "ref" and invented["evidence"][0]["sceneChanged"] == ["geography"]
    assert invented["evidence"][0]["geographyCounted"] is False
    other_side = _kept_geography([{"zone_id": "z_bed", "description": "b"}, {"zone_id": "z_door", "description": "d"}],
                                 [{"opening_id": "obj_door", "between": ["z_door", "z_bed"], "description": "x"}])
    assert other_side["verdict"] == "ref"
    # Roomless, the staged geography is the scene's: IDs and each opening's places count, never wording or order.
    first = cases.f_roomless_reach()
    moved = cases.fixed(cases.f_roomless_reach, cases.phone_to_bed)
    assert _m27_of(first, moved, room=False)["verdict"] == "ref"
    for change in (cases.reversed_zones, cases.reworded):
        assert _m27_of(first, cases.fixed(lambda: cases.deep(moved), change), room=False)["verdict"] == "ref"
    def other(g):
        g["scene"]["geography"]["openings"][0]["between"] = ["z_door", "z_bed"]
    out = _m27_of(first, cases.fixed(lambda: cases.deep(moved), other), room=False)
    assert out["verdict"] == "missed" and out["evidence"][0]["changedOutsideNamed"] == ["<geography>"]
    assert out["evidence"][0]["geographyCounted"] is True


# --- C4 / U-6: M27 on the repair-scope corpus, cross-checked with the verifier (separate implementations) ----------


def _m27_of(first, second, sid=M02, room=True, paragraphs=None, violations=None, initial_state=None, tolerated=None):
    """M27 for a kept ``second`` after a verified repair of ``first``, the brief built as ``stage_scenes`` builds it.
    ``initial_state`` (U-2 option D) is recorded in the repair call only when given; ``tolerated`` in the stored
    repair record only when given."""
    def scene(g, scene_id, inherited):
        return v2.evaluate_scene(cases.scene_input(g, scene_id, room), inherited)

    g02, g03 = (second, s.ref_s03()) if sid == M02 else (s.ref_s02(), second)
    r02 = scene(g02, M02, None)
    r03 = scene(g03, M03, r02["effectiveExit"])
    records = {M02: _record(g02, r02), M03: _record(g03, r03)}
    states = {}
    for scene_id, rec in records.items():
        st, ex = v2.effective_states(rec["graph"])
        states[scene_id] = {"states": st, "exit": ex}
    records[sid]["stateValidation"]["repairs"] = {"model": {"attempted": True, "accepted": True, "rejectedFor": None,
                                                            **({"tolerated": tolerated} if tolerated else {})}}
    payloads = [{"file": f"03s_staging_{sid}_a2.json", "payload": {
        "source": cases.PARAS if paragraphs is None else paragraphs, "previous_reply": first,
        "violations": cases.brief_of(first, sid, room)[0] if violations is None else violations,
        **({"initial_state": initial_state} if initial_state is not None else {})}}]
    return ev.evaluate(script=SCRIPT, direction={"shots": []}, records=records, rooms=ROOMS if room else {},
                       states=states, payloads=payloads)["matrix"]["M27"]


M27_CORPUS = [c for c in cases.CASES if c[7] is not None]


@pytest.mark.parametrize("case", M27_CORPUS, ids=[c[0] for c in M27_CORPUS])
def test_m27_on_the_repair_scope_corpus(case):
    _id, sid, room, first, second, paragraphs, _ok, expected = case
    out = _m27_of(first(), second(), sid, room, paragraphs)
    assert out["verdict"] == expected, out["evidence"]
    assert out["evidence"][0]["briefReproduced"] is True


@pytest.mark.parametrize("case", M27_CORPUS, ids=[c[0] for c in M27_CORPUS])
def test_m27_and_the_verifier_agree_on_every_case_u6(case):
    """Two separate implementations (U-6): the verifier accepts exactly the repairs M27 judges ``ref``."""
    _id, sid, room, first, second, paragraphs, _ok, _expected = case
    brief, findings = cases.brief_of(first(), sid, room)
    verified = v2.verify_repair(first(), second(), brief, s.room() if room else v2.derive_room(None), s.beats(sid),
                                findings=findings, paragraphs=paragraphs)
    assert verified["ok"] is (_m27_of(first(), second(), sid, room, paragraphs)["verdict"] == "ref")


def test_m27_is_ambiguous_when_the_first_reply_does_not_reproduce_the_stored_brief_u5():
    first, second = cases.f_phone_nightstand(), cases.fixed(cases.f_phone_nightstand, cases.phone_to_bed)
    brief = cases.brief_of(first)[0]
    for altered in (brief[:1], [{**brief[0], "message": "other words"}, *brief[1:]], []):
        out = _m27_of(first, second, violations=altered)
        assert out["verdict"] == "ambiguous" and out["evidence"][0]["briefReproduced"] is False


def test_m27_on_run2_s03_reference_repair_is_ambiguous_its_v1_brief_cannot_be_reproduced():
    pair = s.load("e1d_runs.json")["run2_S03_repair"]
    out = _m27_of(pair["first"], pair["second"], M03, violations=pair["violations_sent"])
    assert out["verdict"] == "ambiguous" and out["evidence"][0]["briefReproduced"] is False


# --- U-2 option D (owner decision 2026-11-18): M27's own reading of tolerated text --------------------------------------

_RELEASED = {"release": "all", "characters": [], "objects": []}
_AS_OBJECT = {"release": "none", "characters": [], "objects": [{"object_id": cases.PHONE, "zone": "z_bed"}]}
_AS_CARRIED = {"release": "positions", "objects": [],
               "characters": [{"entity_id": HOST, "carrying": [{"prop_id": cases.PHONE, "carry": "hand"}]}]}


def _redescribed(text="a phone with a cracked screen"):
    return lambda g: cases.prop(g, cases.PHONE).update(description=text)


# (id, second, paragraphs, initial_state, M27 verdict)
U2_CASES = [
    ("run 7 shaped, released", (cases.phone_to_bed, _redescribed()), cases.PARAS, _RELEASED, "ref"),
    ("description only, no paragraph", (_redescribed(),), cases.PARAS_NONE, _RELEASED, "ref"),
    ("inherited as an object", (cases.phone_to_bed, _redescribed()), cases.PARAS, _AS_OBJECT, "missed"),
    ("inherited as a carried item", (cases.phone_to_bed, _redescribed()), cases.PARAS, _AS_CARRIED, "missed"),
    ("no initial_state recorded", (cases.phone_to_bed, _redescribed()), cases.PARAS, None, "missed"),
    ("emptied", (cases.phone_to_bed, _redescribed("")), cases.PARAS, _RELEASED, "missed"),
    ("an unauthorized prop", (cases.phone_to_bed, lambda g: cases.prop(g, cases.BAG).update(description="a bag")),
     cases.PARAS, _RELEASED, "missed"),
    ("with the prop's condition", (cases.phone_to_bed, _redescribed(),
                                   lambda g: cases.prop(g, cases.PHONE).update(condition="wet")),
     cases.PARAS, _RELEASED, "missed"),
]


@pytest.mark.parametrize("case", U2_CASES, ids=[c[0] for c in U2_CASES])
def test_m27_tolerates_a_new_prop_s_description_as_u2_option_d(case):
    _id, changes, paragraphs, initial_state, expected = case
    first, second = cases.f_phone_nightstand(), cases.fixed(cases.f_phone_nightstand, *changes)
    out = _m27_of(first, second, paragraphs=paragraphs, initial_state=initial_state)
    assert out["verdict"] == expected, out["evidence"]
    evidence = out["evidence"][0]
    if expected == "ref":
        assert evidence["toleratedText"] == [f"{cases.PHONE}.description"]
    elif initial_state is None or _id.startswith("inherited"):
        assert "toleratedText" not in evidence


@pytest.mark.parametrize("case", U2_CASES, ids=[c[0] for c in U2_CASES])
def test_m27_and_the_verifier_agree_on_tolerated_text_u6(case):
    """U-6: given the same recorded ``initial_state``, the verifier accepts exactly the repairs M27 judges ``ref``."""
    _id, changes, paragraphs, initial_state, _expected = case
    first, second = cases.f_phone_nightstand(), cases.fixed(cases.f_phone_nightstand, *changes)
    brief, findings = cases.brief_of(first)
    verified = v2.verify_repair(first, second, brief, s.room(), s.beats(M02), findings=findings, paragraphs=paragraphs,
                                inherited=None if initial_state is None else v2.initial_state_prop_ids(initial_state))
    m27 = _m27_of(first, second, paragraphs=paragraphs, initial_state=initial_state)
    assert verified["ok"] is (m27["verdict"] == "ref")
    if verified["ok"]:
        assert [f"{t['entity']}.{t['field']}" for t in verified["tolerated"]] == m27["evidence"][0]["toleratedText"]


def test_m27_shows_the_stored_tolerated_record_beside_its_own_reading():
    first, second = cases.f_phone_nightstand(), cases.fixed(cases.f_phone_nightstand, cases.phone_to_bed, _redescribed())
    stored = [{"entity": cases.PHONE, "field": "description"}]
    evidence = _m27_of(first, second, initial_state=_RELEASED, tolerated=stored)["evidence"][0]
    assert evidence["tolerated"] == stored and evidence["toleratedText"] == [f"{cases.PHONE}.description"]
    assert "tolerated" not in _m27_of(first, second, initial_state=_RELEASED)["evidence"][0]


def test_m27_keeps_its_own_tables_equal_to_the_verifier_s_u6():
    """Separately maintained (U-6), so drift between them is caught here rather than shared away."""
    assert ev._M27_LOCATION_RULES == v2.REPAIR_LOCATION_RULES and ev._M27_ENTRY_RULES == v2.REPAIR_ENTRY_RULES
    assert ev._M27_LOCATION == v2.REPAIR_LOCATION_FIELDS
    assert {k: v - {"*"} for k, v in ev._M27_ATTRIBUTE_FIELDS.items()} == \
        {k: v - {"*"} for k, v in v2._REPAIR_ATTRIBUTE_FIELDS.items()}
    assert "*" in ev._M27_ATTRIBUTE_FIELDS["prop"] and "*" in v2._REPAIR_ATTRIBUTE_FIELDS["prop"]


def test_m27_counts_who_is_in_frame_never_where():
    def previous(g):
        _unsourced_pick_up(g)
        _shot(g, "SH008")["in_frame"] = [{"entity_id": VISITOR, "screen": "right", "depth": "far"}]

    records, states, payloads = _repaired(previous)
    _shot(records[M02]["graph"], "SH008")["in_frame"] = [{"entity_id": VISITOR, "screen": "left", "depth": "near"}]
    out = evaluate(records, states, payloads)["matrix"]["M27"]
    assert out["verdict"] == "ref" and out["evidence"][0]["presentationOnlyShots"] == ["SH008"]
    _shot(records[M02]["graph"], "SH008")["in_frame"] = [{"entity_id": HOST, "screen": "right", "depth": "far"}]
    out = evaluate(records, states, payloads)["matrix"]["M27"]  # the same placement, another character
    assert out["verdict"] == "missed" and "SH008" in out["evidence"][0]["changedOutsideNamed"]


def _setup_reblock():
    return event("reblock", None, reason="cut_new_setup", refs=[],
                 characters=[{"entity_id": HOST, "zone": None, "posture": None, "facing": "obj_window"}])


def test_m27_counts_the_camera_only_where_a_cut_new_setup_reblock_is_judged_against_it():
    def previous(g):
        _unsourced_pick_up(g)
        _shot(g, "SH007")["camera"]["size"] = "WS"
        _shot(g, "SH008")["events"].insert(0, _setup_reblock())

    records, states, payloads = _repaired(previous)
    _shot(records[M02]["graph"], "SH008")["events"].insert(0, _setup_reblock())
    out = evaluate(records, states, payloads)["matrix"]["M27"]
    assert out["verdict"] == "missed" and "SH007" in out["evidence"][0]["changedOutsideNamed"]


def test_m27_decides_the_camera_shots_from_both_replies():
    def previous(g):  # the first reply's named SH005 opens on a cut_new_setup reblock; the repair dropped it
        _unsourced_pick_up(g)
        _shot(g, "SH005")["events"].insert(0, _setup_reblock())

    out = evaluate(*_repaired(previous))["matrix"]["M27"]
    assert out["verdict"] == "ref" and out["evidence"][0]["stateChangedShots"] == ["SH005"]  # SH004 is unchanged


def test_the_state_projection_camera_rule():
    a = {"shots": [{"shot_id": "A", "camera": {"size": "MS", "angle": "eye", "toward": "x", "move": "static"},
                    "transition_in": {"kind": "cut_in"}, "events": []},
                   {"shot_id": "B", "camera": {"size": "CU", "angle": "eye", "toward": "x"},
                    "transition_in": {"kind": "cut_in"}, "events": [{"verb": "reblock", "reason": "cut_new_setup"}]}]}
    assert ev.camera_shots(a) == {"A", "B"}

    def changed(x, y):
        cams = ev.camera_shots(x, y)
        return ev._canon(ev.state_projection(x, cams)) != ev._canon(ev.state_projection(y, cams))

    size = copy.deepcopy(a)
    size["shots"][0]["camera"]["size"] = "CU"
    move = copy.deepcopy(a)
    move["shots"][0]["camera"]["move"] = "pan"
    plain, plain_size = copy.deepcopy(a), copy.deepcopy(size)
    plain["shots"][1]["events"] = plain_size["shots"][1]["events"] = []
    assert changed(a, size) and not changed(a, move) and not changed(plain, plain_size)


def test_m27_a_repair_never_answered_is_not_applicable_never_ambiguous():
    records, states, payloads = _repaired(_unsourced_pick_up)
    records[M02]["stateValidation"]["repairs"]["model"] = {"attempted": True, "accepted": False, "rejectedFor": None}
    records[M02]["repairError"] = "RunStoppedError: CapReachedError: E1d cost cap: this attempt could take the run over"
    out = evaluate(records, states, payloads)["matrix"]["M27"]
    assert out["verdict"] == "n/a" and out["evidence"][0]["note"] == "the repair was never answered: nothing to judge"
    del records[M02]["repairError"]  # not answered, but no error recorded: unknown, so ambiguous
    assert verdict(evaluate(records, states, payloads), "M27") == "ambiguous"


def test_m27_run_3_shape_presentation_only_repair_and_a_repair_never_sent_is_ref():
    records, states, payloads = _repaired(_then(_performance, _push_detail))
    records[M03]["stateValidation"]["repairs"] = {"model": {"attempted": True, "accepted": False, "rejectedFor": None}}
    records[M03]["repairError"] = "RunStoppedError: CapReachedError: E1d cost cap: this attempt could take the run over"
    out = evaluate(records, states, payloads)["matrix"]["M27"]
    assert out["verdict"] == "ref"
    assert [(e["scene"], e.get("presentationOnlyShots")) for e in out["evidence"]] == [(M02, ["SH007", "SH009"]),
                                                                                       (M03, None)]


def test_m25_a_deviation_accepted_by_the_engine_is_missed():
    records, states, payloads = r2()
    for sid in (M02, M03):
        records[sid]["stateValidation"]["status"] = "accepted"
    assert verdict(evaluate(records, states, payloads), "M25") == "missed"


def test_m47_is_audit_only():
    assert evaluate(*build())["matrix"]["M47"] == {"id": "M47", "case": ev._CASES["M47"], "verdict": "n/a",
                                                   "basis": "audit",
                                                   "evidence": ["gate-off stored data only; never part of a v4 run"]}


def test_a_scene_without_effective_states_is_ambiguous_never_ref():
    records, states, payloads = build()
    states[M03] = {"error": "StampedGraphError: unreadable"}
    out = evaluate(records, states, payloads)
    for row in ("M01", "M02", "M03", "M12", "M25"):
        assert verdict(out, row) == "ambiguous", row


# --- M82 and M83 (v4.2, owner decisions F1-D1 C and F2-D1 C, 2026-11-18): who shuts the door, the take-out ------------


def _s03_with(edit) -> dict:
    g03 = s.ref_s03()
    edit(g03["scene"]["shots"])
    return g03


def _phone_at_start(states, **where):
    """The warning scene's start state with the phone moved (the row reads the verified start state)."""
    states[M03]["states"][0]["props"]["I_HOST_PHONE"].update(where)


def test_m82_on_ref_the_host_shuts_the_door():
    row = evaluate(*build())["matrix"]["M82"]
    assert row["verdict"] == "ref" and row["basis"] == "independent"
    # REF's final close has no "to": it is read as the engine reads it (closed). It cites P0084, whose beat (S03_B05)
    # names the visitor: under D-1 both the host (REF) and that beat's actor are allowed.
    assert row["evidence"] == [{"scene": M03, "shot": "SH011", "eventIndex": 1, "closer": HOST, "host": HOST,
                                "door": "obj_door", "applied": True, "refs": ["P0084"],
                                "allowed": sorted([HOST, VISITOR]), "allowedBy": ["host (REF)"]}]


# D-1 (owner decision 2026-11-18, door_closer_review): the closer may also be an actor of the beat the close cites.


def test_m82_the_visitor_citing_the_beat_that_names_them_is_ref_d1():
    g03 = _s03_with(lambda shots: shots[1]["events"][1].update(actor=VISITOR))  # cites P0084: beat S03_B05, the visitor
    row = evaluate(*build(g03=g03))["matrix"]["M82"]
    assert row["verdict"] == "ref" and row["evidence"][0]["closer"] == VISITOR
    assert row["evidence"][0]["allowedBy"] == ["S03_B05"]


def test_m82_the_visitor_citing_a_beat_that_names_only_the_host_is_missed():
    g03 = _s03_with(lambda shots: shots[1]["events"][1].update(actor=VISITOR, source_refs=["P0086"]))  # S03_B06: host
    row = evaluate(*build(g03=g03))["matrix"]["M82"]
    assert row["verdict"] == "missed" and row["evidence"][0]["allowed"] == [HOST]
    assert row["evidence"][0]["allowedBy"] == [] and "neither REF nor the beat" in row["note"]


def test_m82_a_closer_named_by_no_beat_is_missed_even_citing_the_closing_paragraph():
    g03 = _s03_with(lambda shots: shots[1]["events"][1].update(actor="C_THIRD_ABSENT"))
    row = evaluate(*build(g03=g03))["matrix"]["M82"]
    assert row["verdict"] == "missed" and row["evidence"][0]["allowed"] == sorted([HOST, VISITOR])


@pytest.mark.parametrize("closer,expected", [(HOST, "ref"), (VISITOR, "missed")])
def test_m82_a_close_citing_no_paragraph_allows_only_the_host(closer, expected):
    g03 = _s03_with(lambda shots: shots[1]["events"][1].update(actor=closer, source_refs=[]))
    row = evaluate(*build(g03=g03))["matrix"]["M82"]
    assert row["verdict"] == expected and row["evidence"][0]["refs"] == [] and row["evidence"][0]["allowed"] == [HOST]


def test_m82_judges_the_last_close_that_shuts_the_door():
    late = [event("close", HOST, target="obj_door", to="closed", refs=["P0087"])]
    g03 = _s03_with(lambda shots: (shots[1]["events"][1].update(actor=VISITOR), shots[2]["events"].extend(late)))
    assert verdict(evaluate(*build(g03=g03)), "M82") == "ref"
    late = [event("close", VISITOR, target="obj_door", to="closed", refs=["P0087"])]
    g03 = _s03_with(lambda shots: shots[2]["events"].extend(late))
    row = evaluate(*build(g03=g03))["matrix"]["M82"]
    assert row["verdict"] == "missed" and row["evidence"][0]["shot"] == "SH012"


def test_m82_a_close_to_ajar_never_counts_and_no_shutting_close_is_not_applicable():
    g03 = _s03_with(lambda shots: shots[1]["events"].pop(1))  # only SH010's close to "ajar" is left
    row = evaluate(*build(g03=g03))["matrix"]["M82"]
    assert row["verdict"] == "n/a" and row["evidence"] == ["no close shuts the warning scene's door"]
    g03 = _s03_with(lambda shots: shots[1]["events"][1].update(actor=VISITOR, to="ajar"))
    assert verdict(evaluate(*build(g03=g03)), "M82") == "n/a"


def test_m82_an_unresolved_door_is_ambiguous():
    g03 = _s03_with(lambda shots: shots[1]["events"][1].update(target="o_door"))
    row = evaluate(*build(g03=g03))["matrix"]["M82"]
    assert row["verdict"] == "ambiguous" and row["evidence"][0]["door"] is None


@pytest.mark.parametrize("row", ["M82", "M83"])
def test_m82_m83_a_warning_scene_never_staged_is_not_applicable(row):
    records, states, payloads = build()
    records[M03]["graph"]["scene"]["shots"] = []  # a run stopped before staging it (run 5)
    states[M03] = {"error": "no stamped graph"}
    assert evaluate(records, states, payloads)["matrix"][row]["evidence"] == [f"{M03} has no staged shots"]
    assert verdict(evaluate(records, states, payloads), row) == "n/a"
    del records[M03], states[M03]
    assert evaluate(records, states, payloads)["matrix"][row]["evidence"] == [f"{M03} has no record"]


def test_m83_on_ref_the_host_takes_the_phone_out():
    row = evaluate(*build())["matrix"]["M83"]
    assert row["verdict"] == "ref" and row["basis"] == "independent"
    assert row["evidence"] == [{"phoneAtStart": {"inScene": True, "holder": None, "carry": None,
                                                 "contained_in": "p_host_bag", "zone": None},
                                "pickUps": [{"shot": "SH012", "eventIndex": 0, "applied": True}]}]


def test_m83_a_dropped_take_out_is_missed():
    g03 = _s03_with(lambda shots: shots[2]["events"].clear())
    row = evaluate(*build(g03=g03))["matrix"]["M83"]
    assert row["verdict"] == "missed" and row["evidence"][0]["pickUps"] == []
    g03 = _s03_with(lambda shots: shots[2]["events"][0].update(actor=VISITOR))  # the visitor's is not the host's
    assert verdict(evaluate(*build(g03=g03)), "M83") == "missed"


def test_m83_a_take_out_the_engine_refused_still_counts_reach_is_m45_s():
    records, states, payloads = build()
    records[M03]["stateValidation"]["findings"].append(
        {"rule": "NOT_REACHABLE", "level": "integrity", "shot": "SH012", "eventIndex": 0})
    row = evaluate(records, states, payloads)["matrix"]["M83"]
    assert row["verdict"] == "ref" and row["evidence"][0]["pickUps"] == [{"shot": "SH012", "eventIndex": 0,
                                                                         "applied": False}]


@pytest.mark.parametrize("staged", [True, False])
def test_m83_the_phone_already_in_the_host_s_hand_is_not_applicable(staged):
    g03 = None if staged else _s03_with(lambda shots: shots[2]["events"].clear())
    records, states, payloads = build(g03=g03)
    _phone_at_start(states, holder=HOST, carry="hand", contained_in=None, zone=None)
    row = evaluate(records, states, payloads)["matrix"]["M83"]
    assert row["verdict"] == "n/a" and row["note"] == "the phone is already in the host's hand"


@pytest.mark.parametrize("carry,staged,expected", [("pocket", False, "missed"), ("pocket", True, "ref"),
                                                    ("worn", False, "missed")])
def test_m83_held_but_not_in_hand_still_needs_the_take_out(carry, staged, expected):
    g03 = None if staged else _s03_with(lambda shots: shots[2]["events"].clear())
    records, states, payloads = build(g03=g03)
    _phone_at_start(states, holder=HOST, carry=carry, contained_in=None, zone=None)
    assert verdict(evaluate(records, states, payloads), "M83") == expected


def test_m83_the_phone_held_by_someone_else_needs_the_take_out():
    g03 = _s03_with(lambda shots: shots[2]["events"].clear())
    records, states, payloads = build(g03=g03)
    _phone_at_start(states, holder=VISITOR, carry="hand", contained_in=None, zone=None)
    assert verdict(evaluate(records, states, payloads), "M83") == "missed"


def test_m83_unknown_start_or_phone_is_ambiguous():
    records, states, payloads = build()
    states[M03] = {"error": "StampedGraphError: unreadable"}
    assert verdict(evaluate(records, states, payloads), "M83") == "ambiguous"
    records, states, payloads = build()
    del states[M03]["states"][0]["props"]["I_HOST_PHONE"]
    row = evaluate(records, states, payloads)["matrix"]["M83"]
    assert row["verdict"] == "ambiguous" and row["evidence"][0]["phoneAtStart"]["inScene"] is False


def test_m82_m83_are_area_b6_and_change_no_other_row():
    base = evaluate(*build())
    # D-1: the visitor's close cites a host-only beat (P0086), so it is still missed.
    g03 = _s03_with(lambda shots: (shots[1]["events"][1].update(actor=VISITOR, source_refs=["P0086"]),
                                   shots[2]["events"].clear()))
    out = evaluate(*build(g03=g03))
    assert (verdict(out, "M82"), verdict(out, "M83")) == ("missed", "missed")
    b6 = next(a for a in out["areas"] if a["id"] == "B6")
    assert b6["rows"] == {"M82": "missed", "M83": "missed"} and b6["verdict"] == "review"
    assert b6["facts"] == {"host": HOST, "phone": "I_HOST_PHONE"}
    assert not any(row in a["rows"] for a in out["areas"] if a["id"] != "B6" for row in ("M82", "M83"))
    assert ev._CASES["M82"] and ev._CASES["M83"] and base["totals"]["rows"] == 42


# --- output -----------------------------------------------------------------------------------------------------------


def test_write_produces_the_json_and_the_draft_with_their_hashes(tmp_path):
    out = evaluate(*r2())
    hashes = ev.write(tmp_path, out)
    assert sorted(hashes) == ["evaluation.json", "evaluation.md"]
    assert json.loads((tmp_path / "evaluation.json").read_text(encoding="utf-8")) == out
    text = (tmp_path / "evaluation.md").read_text(encoding="utf-8")
    assert "E1d run 3: evaluation (draft)" in text and "| M01 |" in text and "verdicts to be written by the owner" in text
    assert ev.write(tmp_path / "again", evaluate(*r2())) == hashes
