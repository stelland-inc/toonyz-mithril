"""RC4 E1 (owner decisions C1, C2, U-1 to U-8, 2026-11-18): the verified repair's structural scope
(``rc3_state_v2.verify_repair`` and ``repair_scope``). Offline and $0: synthetic replies of the REF scenes
(``tests/rc4_repair_cases``), the run 2 S03 repair fixture, and, only when ``RC4_E1_EVIDENCE`` points at the local
evidence folder, the stored E1d run 3-5 replies (never committed)."""

import copy
import json
import os
from pathlib import Path

import pytest

from app.core import rc3_state_v2 as v2
from app.core.rc3_staging import V4_NOT_REPAIRED
from tests import rc4_e1_support as s
from tests import rc4_repair_cases as cases
from tests.rc4_repair_cases import BAG, DOOR, M02, PHONE

EVIDENCE = os.environ.get("RC4_E1_EVIDENCE")


def verify(first, second, sid=M02, room=True, paragraphs=cases.PARAS, *, findings=True):
    brief, structure = cases.brief_of(first, sid, room)
    return v2.verify_repair(first, second, brief, s.room() if room else v2.derive_room(None), s.beats(sid),
                            findings=structure if findings else None, paragraphs=paragraphs)


@pytest.mark.parametrize("case", cases.CASES, ids=cases.ids())
def test_the_repair_scope_corpus(case):
    _id, sid, room, first, second, paragraphs, ok, _m27 = case
    verdict = verify(first(), second(), sid, room, paragraphs)
    assert verdict["ok"] is ok, verdict["reasons"]
    assert all(f["rule"] == "REPAIR_UNSUPPORTED_CHANGE" for f in verdict["findings"])
    assert bool(verdict["findings"]) is (not ok)


def test_the_brief_findings_are_the_calibrated_ones():
    for first, expected in ((cases.f_phone_nightstand, [("NOT_REACHABLE", "SH005", 1), ("NOT_HOLDING", "SH006", 3)]),
                            (cases.f_put_in_far, [("NOT_REACHABLE", "SH006", 2)]),
                            (cases.f_unmapped, [("ZONE_UNMAPPED", None, None), ("ZONE_UNMAPPED", None, None)]),
                            (cases.f_close_twice, [("ALREADY_CLOSED", "SH009", 3)]),
                            (cases.f_absent_actor, [("ACTOR_ABSENT", "SH005", 3)])):
        _brief, findings = cases.brief_of(first())
        assert [(f["rule"], f["shot"], f["eventIndex"]) for f in findings] == expected
    brief, findings = cases.brief_of(cases.f_phone_nightstand())
    assert [(v["code"], v["shot_id"], v["message"]) for v in brief] == \
        [(f["rule"], f["shot"], f["message"]) for f in findings]  # aligned, as stage_scenes requires


def test_repair_scope_is_structural_never_the_message_text():
    first = cases.f_phone_nightstand()
    _brief, findings = cases.brief_of(first)
    scope = v2.repair_scope(first, findings, roomless=False)
    assert scope["entry"] == {PHONE: {"zone", "contained_in"}}  # the object, never the actor (U-2)
    assert scope["entities"] == {s.HOST, PHONE, BAG}  # finding entity, event actor, target, a prop ``to`` (U-1 b)
    for f in findings:
        f["message"] = f"{s.HOST} {BAG} {DOOR} {s.VISITOR}"  # text names everything: it authorizes nothing more
    assert v2.repair_scope(first, findings, roomless=False) == scope
    assert v2.repair_scope(first, None, roomless=False) == {"entities": set(), "entry": {}, "zones": set(),
                                                            "openings": set()}


def test_reach_on_a_container_authorizes_its_outermost_container():
    first = cases.f_put_in_far()
    pouch = {"prop_id": "p_pouch", "description": "a pouch", "zone": None, "holder": None, "contained_in": BAG,
             "condition": ""}
    first["scene"]["entry"]["props"].append(pouch)
    cases.shot(first, "SH006")["events"][2]["to"] = "p_pouch"
    findings = [{"rule": "NOT_REACHABLE", "shot": "SH006", "eventIndex": 2, "entity": s.HOST}]
    assert v2.repair_scope(first, findings, roomless=False)["entry"] == {BAG: {"zone", "contained_in"}}


def test_the_attribute_vocabulary():
    first = cases.f_unmapped()
    for attribute, fields in (("zone", {"zone", "doorway"}), ("posture", {"posture"}), ("presence", {"present"}),
                              ("condition", {"condition", "conditions"}), ("opening", {"state", "blocked_by"}),
                              ("contained_in,holder,zone", {"contained_in", "holder", "carry", "zone", "doorway"}),
                              ("prop", {"*"}), ("reference", set()), (None, set())):
        f = {"rule": "ENTRY_DEPARTURE", "shot": None, "eventIndex": None, "entity": PHONE, "attribute": attribute}
        assert v2.repair_scope(first, [f], roomless=False)["entry"].get(PHONE, set()) == fields, attribute
    door = {"rule": "ALREADY_CLOSED", "shot": "SH009", "eventIndex": 3, "entity": s.HOST}
    assert v2.repair_scope(cases.f_close_twice(), [door], roomless=False)["entry"] == {}  # door rules: shots only


def test_without_the_findings_nothing_at_the_start_and_no_unnamed_shot_entity_is_authorized():
    rejected = verify(cases.f_phone_nightstand(), cases.fixed(cases.f_phone_nightstand, cases.phone_to_bed),
                      findings=False)
    assert not rejected["ok"] and any("no violation authorizes" in r for r in rejected["reasons"])
    named_only = verify(cases.f_phone_nightstand(), cases.fixed(cases.f_phone_nightstand, cases.in_shot_reach),
                        paragraphs=cases.PARAS_NONE, findings=False)
    assert named_only["ok"], named_only["reasons"]


def test_the_rejection_says_why():
    reasons = verify(cases.f_phone_nightstand(), cases.fixed(cases.f_phone_nightstand, cases.phone_to_bed),
                     paragraphs=cases.PARAS_NONE)["reasons"]
    assert reasons == [f"entry {PHONE} changed but no paragraph of this scene names it: stage it in a shot"]
    reasons = verify(cases.f_phone_nightstand(), cases.fixed(cases.f_phone_nightstand, cases.host_to_nightstand))["reasons"]
    assert reasons == [f"entry {s.HOST} zone changed but no violation authorizes it"]
    reasons = verify(cases.f_phone_nightstand(), cases.fixed(cases.f_phone_nightstand, cases.phone_to_bed,
                                                             cases.look))["reasons"]
    assert reasons == ["the repair changed the look, which is never repaired"]


# --- U-1 b: run 2's S03 repair (the M27 reference, a reorder of an unnamed shot) -----------------------------------


PAIR = s.load("e1d_runs.json")["run2_S03_repair"]


def _run2_findings():
    """The structure of run 2's two (v1) violations, as the engine would identify it: the closing actor and the door
    (SH011's close), and the visitor who does not react to it."""
    sh011 = cases.shot(PAIR["first"], "SH011")["events"]
    close = next(i for i, e in enumerate(sh011) if e["verb"] == "close")
    return [{"rule": "ALREADY_CLOSED", "shot": "SH011", "eventIndex": close, "entity": s.HOST},
            {"rule": "MISSING_REACTION", "shot": "SH011", "eventIndex": close, "entity": s.VISITOR}]


def test_run2_s03_reference_repair_is_accepted_with_structural_actors_and_targets_u1():
    verdict = v2.verify_repair(PAIR["first"], PAIR["second"], PAIR["violations_sent"], s.room(),
                               s.beats("S03_WARNING"), findings=_run2_findings(), paragraphs=[])
    assert verdict["ok"], verdict["reasons"]
    second = copy.deepcopy(PAIR["second"])
    cases.char(second, s.HOST)["zone"] = "z_bed"  # the actor authorizes shots, never a start change (U-1 b)
    paragraphs = [{"id": "P0074", "text": f"{s.HOST} at the door."}]
    verdict = v2.verify_repair(PAIR["first"], second, PAIR["violations_sent"], s.room(), s.beats("S03_WARNING"),
                               findings=_run2_findings(), paragraphs=paragraphs)
    assert not verdict["ok"] and verdict["reasons"] == [f"entry {s.HOST} zone changed but no violation authorizes it"]
    # The v1 violations alone carry no structure: the unnamed shot's reorder is then not authorized (fail closed).
    assert not v2.verify_repair(PAIR["first"], PAIR["second"], PAIR["violations_sent"], s.room(),
                                s.beats("S03_WARNING"))["ok"]


# --- the stored E1d runs (local only: client content never committed) ------------------------------------------------


def _stored(run: str, out: str, sid: str):
    root = Path(EVIDENCE)
    calls = root / run / out / "calls"
    a2 = json.loads((calls / f"03s_staging_{sid}_a2.json").read_text(encoding="utf-8"))
    a1 = json.loads((calls / f"03s_staging_{sid}_a1.json").read_text(encoding="utf-8"))["response"]
    result = json.loads((root / run / out / "e1d_result.json").read_text(encoding="utf-8"))
    rooms = json.loads((root / "p1_fixtures_original" / "bible_rooms.json").read_text(encoding="utf-8"))
    return a1, a2, result, rooms


def _recomputed(a1, a2, result, rooms, sid):
    payload = a2["request"]["user"]
    release = payload["initial_state"]["release"]
    room = v2.derive_room(rooms.get(payload["scene"]["location_ref"]))
    inherited, camera = None, None
    if sid == "S03_WARNING":
        s02 = result["newGraphs"]["S02_MEETING"]
        inherited = s02["stateValidation"]["effectiveExit"]
        camera = s02["graph"]["scene"]["shots"][-1].get("camera")
    res = v2.evaluate_scene({"sceneId": sid, "graph": a1, "room": room, "beats": payload["scene"]["beats"],
                             "release": release, "decisionContinuous": release in ("none", "episode_none")},
                            inherited, facts=(result["newGraphs"].get(sid) or {}).get("stateFacts"),
                            previous_camera=camera)
    brief = [v for v in res["violations"]
             if v["level"] == "error" and v["code"] in v2.INTEGRITY and v["code"] not in V4_NOT_REPAIRED]
    findings = [f for f in res["findings"]
                if f["level"] == "integrity" and f["rule"] in v2.INTEGRITY and f["rule"] not in V4_NOT_REPAIRED]
    return brief, findings, room, payload


# E-1 (option A) and E-2: the first S02 replies of Runs 3 and 4 also break physical rules that the source rule used to
# hide, so the brief code now sends them as well (and the CHANGE_WITHOUT_SOURCE messages carry the physical reason).
# Every brief that was sent is still reproduced, entry for entry (code and shot), plus exactly these additions.
E2_ADDED = {("e1d_run3", "S02_MEETING"): [("NOT_HOLDING", "SH006")],
            ("e1d_run4", "S02_MEETING"): [("NOT_HOLDING", "SH006"), ("NOT_REACHABLE", "SH005"),
                                          ("NOT_REACHABLE", "SH006")]}


@pytest.mark.skipif(not EVIDENCE, reason="local evidence only (RC4_E1_EVIDENCE)")
@pytest.mark.parametrize("run,out", [("e1d_run3", "run3_out"), ("e1d_run4", "run4_out"), ("e1d_run5", "run5_out"),
                                     ("e1d_run6", "run6_out")])
def test_the_stored_repair_briefs_are_what_the_brief_code_sends(run, out):
    sids = [sid for sid in ("S02_MEETING", "S03_WARNING")
            if (Path(EVIDENCE) / run / out / "calls" / f"03s_staging_{sid}_a2.json").exists()]
    assert sids  # every run asked for at least one repair
    for sid in sids:
        a1, a2, result, rooms = _stored(run, out, sid)
        brief, _findings, _room, payload = _recomputed(a1, a2, result, rooms, sid)
        added = E2_ADDED.get((run, sid))
        if added is None:
            assert json.dumps(brief, sort_keys=True) == json.dumps(payload["violations"], sort_keys=True), (run, sid)
        else:
            sent = sorted((v["code"], v["shot_id"]) for v in payload["violations"])
            assert sorted((v["code"], v["shot_id"]) for v in brief) == sorted(sent + added), (run, sid)
        assert all(set(v) == {"level", "code", "shot_id", "message"} for v in payload["violations"])


@pytest.mark.skipif(not EVIDENCE, reason="local evidence only (RC4_E1_EVIDENCE)")
def test_run5_s02_repair_is_accepted_under_c2_and_u8():
    a1, a2, result, rooms = _stored("e1d_run5", "run5_out", "S02_MEETING")
    brief, findings, room, payload = _recomputed(a1, a2, result, rooms, "S02_MEETING")
    verdict = v2.verify_repair(a1, a2["response"], brief, room, payload["scene"]["beats"], findings=findings,
                               paragraphs=payload["source"])
    assert verdict["ok"], verdict["reasons"]
    assert v2.repair_scope(a1, findings, roomless=False)["entry"] == {"I_NARIN_PHONE": {"zone", "contained_in"},
                                                                       "I_NARIN_BAG": {"zone", "contained_in"}}
    no_source = v2.verify_repair(a1, a2["response"], brief, room, payload["scene"]["beats"], findings=findings,
                                 paragraphs=[p for p in payload["source"] if p["id"] != "P0035"])
    assert not no_source["ok"]  # P0035 is the one paragraph naming the phone (U-8)


@pytest.mark.skipif(not EVIDENCE, reason="local evidence only (RC4_E1_EVIDENCE)")
def test_run7_s02_repair_is_accepted_under_u2_option_d():
    """U-2 option D (owner decision 2026-11-18): Run 7's S02 repair moved the phone (authorized) and redescribed it.
    It is refused without the payload's inherited list, and accepted with it: S02 starts released, so nothing is
    inherited."""
    a1, a2, result, rooms = _stored("e1d_run7", "run7_out", "S02_MEETING")
    brief, findings, room, payload = _recomputed(a1, a2, result, rooms, "S02_MEETING")
    assert json.dumps(brief, sort_keys=True) == json.dumps(payload["violations"], sort_keys=True)

    def verdict(**extra):
        return v2.verify_repair(a1, a2["response"], brief, room, payload["scene"]["beats"], findings=findings,
                                paragraphs=payload["source"], **extra)

    strict = verdict()
    assert strict["reasons"] == ["entry I_NARIN_PHONE description changed but no violation authorizes it"]
    inherited = v2.initial_state_prop_ids(payload["initial_state"])
    assert inherited == set()
    accepted = verdict(inherited=inherited)
    assert accepted["ok"], accepted["reasons"]
    assert accepted["tolerated"] == [{"entity": "I_NARIN_PHONE", "field": "description"}]
    assert not verdict(inherited={"I_NARIN_PHONE"})["ok"]
