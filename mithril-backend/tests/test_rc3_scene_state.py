"""RC4 E1 (design §5–§8): the Scene State engine at S0. Episode-wide walk, the transition decision,
inheritance across scenes, snapshots by layer, findings with evidence (recorded only)."""

from app.core import rc3_scene_state as ss

NARIN = "C_NARIN_PRESENT"
EUNHO = "C_BAEK_EUNHO"
ROOMS = {"L_NARIN_STUDIO_APARTMENT": {"envId": "env_narin", "roomId": "room_narin", "layoutVersion": 2,
                                      "approval": "approved", "zones": []}}


def char(entity_id, zone="z_desk", posture="sitting", holding=(), present=True):
    return {"entity_id": entity_id, "name": entity_id, "present": present, "zone": zone, "posture": posture,
            "facing": "north", "holding": list(holding), "outfit": "t-shirt", "condition": "normal"}


def graph(scene_id, characters, shots, door="closed", props=(), tod="evening", kind=None):
    first = dict(shots[0])
    if kind:
        first["transition_in"] = {"kind": kind, "reason": "test"}
    return {"status": "ready", "issues": [], "scene": {
        "scene_id": scene_id, "look": {"time_of_day": tod, "light": "lamp"},
        "geography": {"zones": [{"zone_id": z, "description": z} for z in ("z_desk", "z_bed", "z_door")],
                      "openings": [{"opening_id": "o_door", "between": ["z_door", "outside"], "description": "door"}]},
        "entry": {"characters": characters, "props": [{"prop_id": p, "description": p, "holder": h, "zone": z, "condition": ""}
                                                      for p, h, z in props],
                  "openings": [{"opening_id": "o_door", "state": door}]},
        "shots": [first, *shots[1:]]}}


def shot(shot_id, *events, in_frame=(NARIN,)):
    return {"shot_id": shot_id, "camera": {"size": "MS", "angle": "eye", "move": "static", "toward": NARIN},
            "in_frame": [{"entity_id": e, "screen": "center", "depth": "mid"} for e in in_frame], "events": list(events)}


def episode(*scenes, timelines=None):
    """``scenes``: (scene_id, location_ref, time_context, graph)."""
    script = {"scenes": [{"scene_id": s, "location_ref": loc, "time_context": tc} for s, loc, tc, _ in scenes]}
    doc = {"direction": {"shots": [{"shot_id": sh["shot_id"], "scene_id": s} for s, _, _, g in scenes for sh in g["scene"]["shots"]]},
           "sceneGraphs": {s: {"graph": g} for s, _, _, g in scenes}}
    timelines = timelines or {s: {"timeline": "main"} for s, *_ in scenes}
    return ss.episode_state(script, doc, ROOMS, timelines)


def rules(result):
    return sorted(f["rule"] for f in result["findings"])


S1 = graph("S01", [char(NARIN, holding=["p_phone"])], [shot("SH001"), shot("SH002")],
           props=[("p_phone", NARIN, None)])


def test_a_continuous_scene_that_restages_everyone_is_reported_with_evidence():
    s2 = graph("S02", [char(NARIN, zone="z_bed", posture="standing")], [shot("SH003")], door="open",
               props=[("p_phone", None, "z_desk")], tod="morning")
    result = episode(("S01", "L_NARIN_STUDIO_APARTMENT", "evening", S1), ("S02", "L_NARIN_STUDIO_APARTMENT", "", s2))
    assert rules(result) == ["CT07", "CT10", "CT12", "CT23", "CT25"]
    move = next(f for f in result["findings"] if f["rule"] == "CT23")
    assert (move["evidence"]["from"], move["evidence"]["to"], move["stage"], move["target"]) == ("z_desk", "z_bed", "S0", "warn")
    assert move["evidence"]["transition"] == "continuous"
    scene_t = [t for t in result["transitions"] if t["boundary"] == "scene"]
    assert [t["decision"] for t in scene_t] == ["episode_start", "continuous"]
    assert result["snapshots"]["S02"][0]["characters"][NARIN]["provenance"] == "staged"


def test_a_time_skip_releases_positions_but_not_what_is_held():
    s2 = graph("S02", [char(NARIN, zone="z_bed", posture="lying")], [shot("SH003")], tod="morning", kind="time_skip")
    result = episode(("S01", "L_NARIN_STUDIO_APARTMENT", "", S1), ("S02", "L_NARIN_STUDIO_APARTMENT", "다음 날 아침", s2))
    t = [t for t in result["transitions"] if t["boundary"] == "scene"][1]
    assert (t["decision"], t["release"]) == ("ellipsis", "positions")
    assert "staging: time_skip" in t["evidence"] and any("다음 날" in e for e in t["evidence"])
    assert rules(result) == ["CT25"]  # zone, posture and the clock are released; the phone is not
    kept = episode(("S01", "L_NARIN_STUDIO_APARTMENT", "", S1),
                   ("S02", "L_NARIN_STUDIO_APARTMENT", "다음 날 아침",
                    graph("S02", [char(NARIN, zone="z_bed", posture="lying", holding=["p_phone"])], [shot("SH003")],
                          props=[("p_phone", NARIN, None)], tod="morning", kind="time_skip")))
    assert rules(kept) == [] and kept["snapshots"]["S02"][0]["characters"][NARIN]["provenance"] == "transition_release"


def test_a_room_change_needs_a_path_or_an_ellipsis():
    elsewhere = graph("S02", [char(NARIN, holding=["p_phone"])], [shot("SH003")], props=[("p_phone", NARIN, None)])
    jump = episode(("S01", "L_NARIN_STUDIO_APARTMENT", "", S1), ("S02", "L_SCHOOL_HALLWAY", "", elsewhere))
    assert rules(jump) == ["CT01"]
    f = jump["findings"][0]
    assert (f["evidence"]["from"], f["evidence"]["to"], f["target"]) == ("room_narin", "L_SCHOOL_HALLWAY", "block")
    cut = episode(("S01", "L_NARIN_STUDIO_APARTMENT", "", S1),
                  ("S02", "L_SCHOOL_HALLWAY", "", graph("S02", [char(NARIN, holding=["p_phone"])], [shot("SH003")],
                                                       props=[("p_phone", NARIN, None)], kind="scene_change")))
    assert rules(cut) == [] and [t for t in cut["transitions"] if t["boundary"] == "scene"][1]["decision"] == "ellipsis"


def test_leaving_then_being_inside_again_and_doors_and_props_within_a_scene():
    leave = graph("S01", [char(NARIN, zone="z_door", posture="standing")],
                  [shot("SH001", {"verb": "exit", "actor": NARIN, "target": "o_door"})])
    back = graph("S02", [char(NARIN, zone="z_door", posture="standing")], [shot("SH002")])
    result = episode(("S01", "L_NARIN_STUDIO_APARTMENT", "", leave), ("S02", "L_NARIN_STUDIO_APARTMENT", "", back))
    assert rules(result) == ["CT02", "CT04"]  # the door was closed when she left, and she is back with no entrance
    opened = graph("S01", [char(NARIN, zone="z_door", posture="standing")],
                   [shot("SH001", {"verb": "open", "actor": NARIN, "target": "o_door"},
                         {"verb": "exit", "actor": NARIN, "target": "o_door"},
                         {"verb": "pick_up", "actor": NARIN, "target": "p_ghost"})])
    assert rules(episode(("S01", "L_NARIN_STUDIO_APARTMENT", "", opened))) == ["CT14"]


def test_a_dream_is_its_own_state_and_the_main_line_resumes_where_it_was():
    main1 = graph("S01", [char(NARIN, holding=["p_phone"])], [shot("SH001")], props=[("p_phone", NARIN, None)])
    dream = graph("S02", [char(NARIN, zone="z_bed", posture="standing")], [shot("SH002")], kind="dream_enter")
    main2 = graph("S03", [char(NARIN, zone="z_bed", posture="lying")], [shot("SH003")], kind="dream_exit")
    result = episode(("S01", "L_NARIN_STUDIO_APARTMENT", "", main1), ("S02", "L_DREAM_FIELD", "", dream),
                     ("S03", "L_NARIN_STUDIO_APARTMENT", "", main2),
                     timelines={"S01": {"timeline": "main"}, "S02": {"timeline": "dream"}, "S03": {"timeline": "main"}})
    t = {x["to"].split("/")[0]: x for x in result["transitions"] if x["boundary"] == "scene"}
    assert (t["S02"]["decision"], t["S02"]["release"]) == ("timeline", "all")  # into the dream: nothing compared
    assert (t["S03"]["decision"], t["S03"]["release"], t["S03"]["inheritsFrom"]) == ("timeline", "positions", "S01")
    assert rules(result) == ["CT25"]  # back from the dream, the phone she held in S01 is gone


def test_snapshots_carry_four_layers_and_provenance_follows_actions():
    s1 = graph("S01", [char(NARIN, posture="sitting")],
               [shot("SH001", {"verb": "stand", "actor": NARIN}), shot("SH002", {"verb": "move", "actor": NARIN, "to": "z_bed"}),
                shot("SH003")])
    result = episode(("S01", "L_NARIN_STUDIO_APARTMENT", "", s1))
    snaps = result["snapshots"]["S01"]
    assert [s["shotId"] for s in snaps] == ["SH001", "SH002", "SH003"]
    first, second, third = (s["characters"][NARIN] for s in snaps)
    assert (first["posture"], first["provenance"]) == ("sitting", "episode_start")
    assert (second["posture"], second["provenance"], second["since"]) == ("standing", "action", "SH001")
    assert (third["zone"], third["provenance"], third["since"]) == ("z_bed", "action", "SH002")
    assert snaps[0]["environment"] == {"envId": "env_narin", "roomId": "room_narin", "layoutVersion": 2,
                                       "approval": "approved", "locationRef": "L_NARIN_STUDIO_APARTMENT"}
    assert snaps[0]["scene"]["clock"]["timeOfDay"] == "evening" and snaps[0]["shot"]["camera"]["size"] == "MS"
    assert [t["boundary"] for t in result["transitions"]] == ["scene", "shot", "shot"]
    assert result["exit"]["state"]["characters"][NARIN]["zone"] == "z_bed"
    assert {"rule": "CT17", "reason": "room room_narin has no zones to map staging zones to"} in result["notEvaluable"]
    assert all(f["stage"] == "S0" for f in result["findings"])


def test_the_decision_reads_staging_text_and_the_clock():
    base = {"timeline": "main", "timeOfDay": "evening", "place": {"roomId": "r1", "locationRef": "L1"}}
    assert ss.decide(None, base)["decision"] == "episode_start"
    assert ss.decide(base, {**base, "firstKind": "continuous", "timeContext": "직후"})["decision"] == "continuous"
    assert ss.decide(base, {**base, "timeContext": "three hours later"})["decision"] == "ellipsis"
    assert ss.decide(base, {**base, "firstKind": "scene_change", "timeOfDay": "night"})["decision"] == "ellipsis"
    assert ss.decide(base, {**base, "firstKind": "scene_change"})["decision"] == "continuous"  # no time, same place
    assert ss.decide(base, {**base, "timeline": "flashback"})["decision"] == "timeline"
    # The clock is compared case-blind, and the script's "continues" wins over staging's kind.
    assert ss.decide(base, {**base, "firstKind": "scene_change", "timeOfDay": "Evening"})["decision"] == "continuous"
    said = ss.decide(base, {**base, "firstKind": "scene_change", "timeOfDay": "night", "timeContext": "직전 장면과 이어짐, 현관문 앞"})
    assert said["decision"] == "continuous" and "staging's scene_change disagrees with the script" in said["evidence"]


def held(s1_holding, s2_holding, s1_props, s2_props, mode):
    s1 = graph("S01", [char(NARIN, holding=s1_holding)], [shot("SH001")], props=s1_props)
    s2 = graph("S02", [char(NARIN, holding=s2_holding)], [shot("SH002")], props=s2_props)
    script = {"scenes": [{"scene_id": "S01", "location_ref": "L_NARIN_STUDIO_APARTMENT", "time_context": ""},
                         {"scene_id": "S02", "location_ref": "L_NARIN_STUDIO_APARTMENT", "time_context": "직후"}]}
    doc = {"direction": {"shots": [{"shot_id": "SH001", "scene_id": "S01"}, {"shot_id": "SH002", "scene_id": "S02"}]},
           "sceneGraphs": {"S01": {"graph": s1}, "S02": {"graph": s2}}}
    result = ss.episode_state(script, doc, ROOMS, {"S01": {"timeline": "main"}, "S02": {"timeline": "main"}}, held_items=mode)
    return [f for f in result["findings"] if f["rule"] == "CT25"]


def test_the_adopted_ct25_reports_only_what_was_lost_and_is_unchanged():
    phone = [("p_phone", NARIN, None)]
    [lost] = held(["p_phone"], [], phone, [], "lost")
    assert lost["message"] == f"{NARIN} no longer holds p_phone, with no put_down or hand_over"
    assert lost["evidence"]["dropped"] == ["p_phone"]
    assert held([], ["p_phone"], [], phone, "lost") == []  # gaining is not covered by the adopted rule


def test_the_ct25_proposal_classifies_every_unexplained_change():
    phone, bag = [("p_phone", NARIN, None)], [("p_bag", NARIN, None)]
    [dropped] = held(["p_phone"], [], phone, [], "all")
    [gained] = held([], ["p_phone"], [], phone, "all")
    [swapped] = held(["p_phone"], ["p_bag"], phone, bag, "all")
    assert [f["evidence"]["change"] for f in (dropped, gained, swapped)] == ["dropped", "gained", "swapped"]
    assert gained["message"].endswith("now holds p_phone, with no pick_up or hand_over")
    assert swapped["evidence"]["lost"] == ["p_phone"] and swapped["evidence"]["gained"] == ["p_bag"]
    assert held(["p_phone"], ["p_phone"], phone, phone, "all") == []


def test_the_ct25_proposal_recognises_an_object_staged_under_a_new_id():
    # E1d: S03 staged "prop_phone_narin" (in her bag) for S02's "narin_phone".
    before = {"narin_phone": {"description": "Narin's smartphone", "holder": NARIN}}
    now = {"prop_phone_narin": {"description": "Narin's smartphone.", "holder": None, "condition": "Carried in Narin's bag."}}
    change = ss.held_change(["narin_phone"], [], before, now)
    assert change["change"] == "renamed" and change["renamedTo"] == {"narin_phone": "prop_phone_narin"}
    assert "Carried in Narin's bag." in change["message"]
    other = ss.held_change(["narin_phone"], [], before, {"p_key": {"description": "a brass key"}})
    assert other["change"] == "dropped"
    import pytest
    with pytest.raises(ValueError):
        ss.episode_state({"scenes": []}, {}, held_items="some")


def _legit_episode(mode):
    """S01: Narin picks up the bag, puts the phone down on the desk, and 백은호 hands her the key; S02 continues."""
    s1 = graph("S01", [char(NARIN, holding=["p_phone"]), char(EUNHO, posture="standing", holding=["p_key"])],
               [shot("SH001", {"verb": "pick_up", "actor": NARIN, "target": "p_bag"}),
                shot("SH002", {"verb": "put_down", "actor": NARIN, "target": "p_phone", "to": "z_desk"}),
                shot("SH003", {"verb": "hand_over", "actor": EUNHO, "target": "p_key", "to": NARIN})],
               props=[("p_phone", NARIN, None), ("p_bag", None, "z_desk"), ("p_key", EUNHO, None)])
    s2 = graph("S02", [char(NARIN, holding=["p_bag", "p_key"]), char(EUNHO, posture="standing")], [shot("SH004")],
               props=[("p_phone", None, "z_desk"), ("p_bag", NARIN, None), ("p_key", NARIN, None)])
    script = {"scenes": [{"scene_id": "S01", "location_ref": "L_NARIN_STUDIO_APARTMENT", "time_context": ""},
                         {"scene_id": "S02", "location_ref": "L_NARIN_STUDIO_APARTMENT", "time_context": "직후"}]}
    doc = {"direction": {"shots": [{"shot_id": f"SH00{i}", "scene_id": "S01" if i < 4 else "S02"} for i in range(1, 5)]},
           "sceneGraphs": {"S01": {"graph": s1}, "S02": {"graph": s2}}}
    return ss.episode_state(script, doc, ROOMS, {"S01": {"timeline": "main"}, "S02": {"timeline": "main"}}, held_items=mode)


def test_legitimate_pick_up_put_down_and_hand_over_are_listed_and_never_flagged():
    for mode in ("lost", "all"):
        assert [f for f in _legit_episode(mode)["findings"] if f["rule"] == "CT25"] == []
    s1 = _legit_episode("all")["scenes"][0]
    assert s1["heldItemEvents"] == [
        {"shot": "SH001", "verb": "pick_up", "actor": NARIN, "item": "p_bag", "to": None, "legitimate": True, "issues": []},
        {"shot": "SH002", "verb": "put_down", "actor": NARIN, "item": "p_phone", "to": "z_desk", "legitimate": True, "issues": []},
        {"shot": "SH003", "verb": "hand_over", "actor": EUNHO, "item": "p_key", "to": NARIN, "legitimate": True, "issues": []},
    ]
    # The adopted rule's output is what it was before the proposal: no event listing on the scene record.
    assert all("heldItemEvents" not in s for s in _legit_episode("lost")["scenes"])


def test_a_held_item_event_the_walk_rejects_is_listed_as_not_legitimate():
    s1 = graph("S01", [char(NARIN)], [shot("SH001", {"verb": "put_down", "actor": NARIN, "target": "p_phone", "to": "z_desk"},
                                           {"verb": "pick_up", "actor": NARIN, "target": "p_ghost"})],
               props=[("p_phone", None, "z_bed")])
    events = ss.held_item_events(s1)
    assert [(e["verb"], e["legitimate"], e["issues"]) for e in events] == [
        ("put_down", False, ["NOT_HOLDING"]), ("pick_up", False, ["UNKNOWN_ENTITY"])]


def test_scenes_without_a_stored_graph_are_listed_not_guessed():
    script = {"scenes": [{"scene_id": "S01", "location_ref": "L1"}, {"scene_id": "S02", "location_ref": "L1"}]}
    doc = {"direction": {"shots": [{"shot_id": "SH001", "scene_id": "S01"}]}, "sceneGraphs": {"S01": {"graph": S1}}}
    result = ss.episode_state(script, doc, {}, {"S01": {"timeline": "main"}, "S02": {"timeline": "main"}})
    assert result["skippedScenes"] == [{"sceneId": "S02", "reason": "no stored scene graph"}]
