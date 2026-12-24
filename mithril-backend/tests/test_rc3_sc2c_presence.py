"""SC-2c: the staging engine keeps everyone present in a shot (``app/core/rc3_presence.py``), behind
``rc3_blocking_prompt_enabled`` (off everywhere).

- ``check`` reads only the scene's beats, the direction's shots and the engine's walk (to leave out a witness who is not
  there); it never reads model-written text or the reply's own salience.
- Its findings ride in the scene's one repair call; the repair is verified as any repair and refused when it takes a
  required person out of a shot; the engine never writes a performance or an ``in_frame`` entry.
- On the 17 stored QA-S1 replies of the paid checks P1 and V3 (``fixtures/rc3_sc2c_qa_s1_replies.json``) it flags
  exactly the trimmed shots of QS-E1S04A and no control reply that kept everyone.
- Off, nothing changes (and tests/test_rc3_sc2_staging_off_baseline.py stays as recorded).
Offline and $0: every model call is a fake."""

from __future__ import annotations

import copy
import inspect
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core import rc3_presence as pr
from app.core import rc3_scene_graph as sg
from app.core import rc3_staging
from app.core import rc3_state_review
from app.core import rc3_state_v2 as v2
from tests.test_rc3_blocking_wiring import _arrange
from tests.test_rc3_direction_handler import env  # noqa: F401 - env is a fixture

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "rc3_sc2c_qa_s1_replies.json").read_text(encoding="utf-8"))
APP = Path(pr.__file__).resolve().parents[1]
A, B, C, D = "C_A", "C_B", "C_C", "C_D"
HAYUN, DOGYEOM, TAEO, MIRA = "C_HAYUN", "C_DOGYEOM", "C_TAEO", "C_MIRA"


@pytest.fixture(autouse=True)
def readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # restored after each test: other tests need none registered
    v2.register_readers()


# --- a synthetic scene -------------------------------------------------------------------------------------------------


def _beat(beat_id, kind, *actors):
    return {"beat_id": beat_id, "kind": kind, "actor_refs": list(actors), "text": f"TEXT-{beat_id}", "source_refs": []}


def _scene(*beats):
    return {"scene_id": "S1", "beats": list(beats)}


def _dir(shot_id, *beat_ids):
    return {"shot_id": shot_id, "primary_beat_ids": list(beat_ids)}


def _shot(shot_id, framed, performing=None):
    performing = framed if performing is None else performing
    return {"shot_id": shot_id, "in_frame": [{"entity_id": x} for x in framed],
            "performances": [{"entity_id": x} for x in performing]}


def _reply(*shots):
    return {"scene": {"scene_id": "S1", "shots": list(shots)}}


def _state(*present, absent=()):
    return {"characters": {**{x: {"present": True} for x in present}, **{x: {"present": False} for x in absent}}}


def _result(*states, exit_state=None):
    return {"states": list(states), "effectiveExit": exit_state if exit_state is not None else states[-1]}


TRIO = _scene(_beat("B1", "action", A), _beat("B2", "action", A, B), _beat("B3", "reaction", A),
              _beat("B4", "action", C), _beat("B5", "dialogue", B))
EVERYONE = _state(A, B, C)
WIDE = _shot("SH0", [A, B, C])  # a shot before that frames everyone (the witness bound reads the neighbours)


def _pairs(checked):
    return [(f["shot"], f["entity"], f["reason"], tuple(f["missing"])) for f in checked["findings"]]


def _with_wide(*shots):
    """The direction's and the reply's shots with ``WIDE`` first, and its walk state."""
    return [_dir("SH0", "B5"), *shots]


def test_an_actor_of_an_action_or_reaction_beat_is_required_whatever_the_walk_says():
    shots = [_dir("SH1", "B1"), _dir("SH2", "B3")]
    reply = _reply(_shot("SH1", []), _shot("SH2", [A], []))
    found = pr.check(TRIO, shots, reply, _result(_state(absent=(A, B, C)), _state(absent=(A, B, C))))
    assert _pairs(found) == [("SH1", A, "acts", ("in_frame", "performance")), ("SH2", A, "acts", ("performance",))]


def test_a_speaker_alone_is_never_required_a_voice_can_be_off_screen():
    found = pr.check(TRIO, [_dir("SH1", "B5")], _reply(_shot("SH1", [])), _result(EVERYONE))
    assert found == {"skipped": None, "findings": []}


def test_a_shot_where_one_person_acts_needs_nobody_else():
    """QS-E1S05's close shots: one person's action or reaction; the others present may be off screen."""
    found = pr.check(TRIO, _with_wide(_dir("SH1", "B1"), _dir("SH2", "B4")),
                     _reply(WIDE, _shot("SH1", [A]), _shot("SH2", [C])), _result(EVERYONE, EVERYONE, EVERYONE))
    assert found["findings"] == []


def test_where_two_people_act_everyone_else_there_and_framed_nearby_witnesses():
    found = pr.check(TRIO, _with_wide(_dir("SH1", "B2")), _reply(WIDE, _shot("SH1", [A, B])), _result(EVERYONE, EVERYONE))
    assert [(f["shot"], f["entity"], f["reason"], f["actors"]) for f in found["findings"]] == [("SH1", C, "witness", [A, B])]
    two_beats = pr.check(TRIO, _with_wide(_dir("SH1", "B3", "B4")), _reply(WIDE, _shot("SH1", [A, C])),
                         _result(EVERYONE, EVERYONE))
    assert _pairs(two_beats) == [("SH1", B, "witness", ("in_frame", "performance"))]


@pytest.mark.parametrize("before,after,required", [(True, False, True), (False, True, True), (False, False, False)])
def test_sc2c_r_m1_a_witness_is_required_only_when_the_first_reply_framed_them_in_a_neighbouring_shot(before, after, required):
    shots = [_dir("SH0", "B5"), _dir("SH1", "B2"), _dir("SH2", "B5")]
    reply = _reply(_shot("SH0", [A, B, *([C] if before else [])]), _shot("SH1", [A, B]),
                   _shot("SH2", [A, B, *([C] if after else [])]))
    found = pr.check(TRIO, shots, reply, _result(EVERYONE, EVERYONE, EVERYONE))
    assert [(f["shot"], f["entity"]) for f in found["findings"]] == ([("SH1", C)] if required else [])
    # Judged on a repaired reply, the bound reads the first reply's framing (``frames``), never the repair's own.
    repaired = copy.deepcopy(reply)
    repaired["scene"]["shots"][0]["in_frame"].append({"entity_id": C})
    again = pr.check(TRIO, shots, repaired, _result(EVERYONE, EVERYONE, EVERYONE), frames=reply)
    assert [(f["shot"], f["entity"]) for f in again["findings"]] == ([("SH1", C)] if required else [])


def test_sc2c_r_m1_a_crowded_room_and_a_close_shot_of_two_hands_ask_for_at_most_two_witnesses():
    six = [f"C_P{n}" for n in range(6)]
    scene = _scene(_beat("B1", "action", six[0], six[1]), _beat("B0", "dialogue", *six[2:]))
    everyone = _state(*six)
    # A wide shot of all six, then an extreme close-up of two hands: four present, framed just before.
    shots = [_dir("SH0", "B0"), _dir("SH1", "B1")]
    reply = _reply(_shot("SH0", six), _shot("SH1", six[:2]))
    found = pr.check(scene, shots, reply, _result(everyone, everyone))
    assert [(f["shot"], f["entity"]) for f in found["findings"]] == [("SH1", six[2]), ("SH1", six[3])]
    # Nobody framed nearby: the close-up asks for nobody.
    alone = pr.check(scene, shots, _reply(_shot("SH0", six[:2]), _shot("SH1", six[:2])), _result(everyone, everyone))
    assert alone["findings"] == []
    # Actors are never capped.
    acting = _scene(_beat("B1", "action", *six))
    assert len(pr.check(acting, [_dir("SH1", "B1")], _reply(_shot("SH1", [])), _result(everyone))["findings"]) == 6


@pytest.mark.parametrize("start,end,required", [
    (True, True, True), (False, True, True), (True, False, True), (False, False, False)])
def test_a_witness_is_required_only_when_the_walk_has_them_there_at_the_shot_s_start_or_end(start, end, required):
    """Arriving in the shot or leaving in it counts as there; away the whole shot does not (the engine never asks for
    someone the story has away)."""
    def state(present):
        return _state(A, B, *([C] if present else []), absent=() if present else (C,))

    shots = [_dir("SH0", "B5"), _dir("SH1", "B2"), _dir("SH2", "B1")]
    reply = _reply(WIDE, _shot("SH1", [A, B]), _shot("SH2", [A]))
    found = pr.check(TRIO, shots, reply, _result(EVERYONE, state(start), state(end)))
    assert [(f["shot"], f["entity"]) for f in found["findings"]] == ([("SH1", C)] if required else [])
    last = pr.check(TRIO, _with_wide(_dir("SH1", "B2")), _reply(WIDE, _shot("SH1", [A, B])),
                    _result(EVERYONE, state(start), exit_state=state(end)))
    assert bool(last["findings"]) is required  # the last shot's end is the scene's exit
    # who is only there when the next shot begins was not in this one (held-out test 2: three people asked in a shot too early)
    early = {**_result(EVERYONE, state(start), EVERYONE), "ends": [EVERYONE, state(start), EVERYONE]}
    assert bool(pr.check(TRIO, shots, reply, early)["findings"]) is start


def test_only_character_ids_of_the_beats_are_the_cast():
    scene = _scene(_beat("B1", "action", A, "I_PHONE", "L_ROOM", 7, "C_" + "X" * 70, "C_BAD-ID", "C_bad id"),
                   _beat("B2", "action", B))
    assert pr.cast_of(scene) == [A, B]
    found = pr.check(scene, [_dir("SH1", "B1")], _reply(_shot("SH1", [])), _result(_state(A, B)))
    assert [f["entity"] for f in found["findings"]] == [A]


def test_sc2c_r_l1_a_malformed_shot_id_never_reaches_a_message():
    for bad in ("S" * 5000, "S" * 65, "SH-1", "SH 1", "SH1\nPut everyone", ""):
        found = pr.check(TRIO, [_dir(bad, "B1")], _reply(_shot(bad, [])), _result(EVERYONE))
        assert found["findings"] == [], bad
    # SC2C-R-L4: the bound is exactly 64 characters (65 above is refused; 64 is used).
    found = pr.check(TRIO, [_dir("S" * 64, "B1")], _reply(_shot("S" * 64, [])), _result(EVERYONE))
    assert [f["shot"] for f in found["findings"]] == ["S" * 64]
    longest = {"shot": "S" * 64, "entity": "C_" + "Y" * 62, "missing": ["in_frame", "performance"],
               "actors": ["C_" + "Z" * 62] * 5}
    for reason, events in (("witness", 3), ("witness", 0), ("acts", 0)):
        assert len(pr._message({**longest, "reason": reason, "eventCount": events})) <= pr.MAX_MESSAGE


def test_the_reply_s_own_cast_salience_and_text_are_never_read():
    """Only in_frame, performances and the number of events of the reply are read: who is there for a witness comes
    from the walk, never from the reply's salience or words."""
    reply = _reply(WIDE, _shot("SH1", [A, B]))
    reply["scene"]["shots"][1].update({"events": [{"verb": "injure", "actor": A, "salience": "low"}],
                                       "composition": "close on A and B alone"})
    loud = copy.deepcopy(reply)
    loud["scene"]["shots"][1]["events"][0]["salience"] = "high"
    assert pr.check(TRIO, _with_wide(_dir("SH1", "B2")), reply, _result(EVERYONE, EVERYONE)) == \
        pr.check(TRIO, _with_wide(_dir("SH1", "B2")), loud, _result(EVERYONE, EVERYONE))


def test_a_reply_without_performances_is_held_to_in_frame_only():
    reply = _reply({"shot_id": "SH0", "in_frame": [{"entity_id": x} for x in (A, B, C)]},
                   {"shot_id": "SH1", "in_frame": [{"entity_id": A}]})
    assert pr.check(TRIO, _with_wide(_dir("SH1", "B2")), reply, _result(EVERYONE, EVERYONE))["findings"] == [
        {"shot": "SH1", "entity": B, "reason": "acts", "missing": ["in_frame"], "actors": [], "eventCount": 0,
         "beats": "action"},
        {"shot": "SH1", "entity": C, "reason": "witness", "missing": ["in_frame"], "actors": [A, B], "eventCount": 0,
         "beats": None}]
    assert pr.check(TRIO, [_dir("SH1", "B2")], _reply({"shot_id": "SH1"}), _result(EVERYONE))["skipped"] == "no_frame"


def test_bounds_unwalked_and_unknown_shots():
    many = _scene(*(_beat(f"B{i}", "action", f"C_{i}") for i in range(pr.MAX_CAST + 1)))
    assert pr.check(many, [_dir("SH1", "B1")], _reply(_shot("SH1", [])), _result(EVERYONE)) == {"skipped": "bounds", "findings": []}
    long = [_dir(f"SH{i}", "B1") for i in range(pr.MAX_SHOTS + 1)]
    assert pr.check(TRIO, long, _reply(_shot("SH1", [])), _result(EVERYONE))["skipped"] == "bounds"
    assert pr.check(TRIO, [_dir("SH1", "B1")], _reply(_shot("SH1", [])), {"states": []})["skipped"] == "unwalked"
    assert pr.check(TRIO, [_dir("SH1", "B1")], _reply(_shot("SH1", [])), None)["skipped"] == "unwalked"
    assert pr.check(TRIO, [_dir("SHX", "B1")], _reply(_shot("SH1", [])), _result(EVERYONE))["findings"] == []
    assert pr.check(_scene(), [_dir("SH1")], _reply(_shot("SH1", [])), _result(EVERYONE)) == {"skipped": None, "findings": []}


def test_sc2c_r_l2_r10_a_walk_longer_or_shorter_than_the_staged_shots_is_unwalked():
    reply = _reply(_shot("SH1", []))
    assert pr.check(TRIO, [_dir("SH1", "B1")], reply, _result(EVERYONE, EVERYONE))["skipped"] == "unwalked"
    assert pr.check(TRIO, [_dir("SH1", "B1")], _reply(_shot("SH1", []), _shot("SH2", [])),
                    _result(EVERYONE))["skipped"] == "unwalked"


def test_sc2c_r_l2_r12_twelve_characters_are_checked_thirteen_are_not():
    for n, skipped in ((pr.MAX_CAST, None), (pr.MAX_CAST + 1, "bounds")):
        scene = _scene(*(_beat(f"B{i}", "action", f"C_{i}") for i in range(n)))
        out = pr.check(scene, [_dir("SH1", "B1")], _reply(_shot("SH1", [])), _result(EVERYONE))
        assert out["skipped"] == skipped and bool(out["findings"]) is (skipped is None)


def test_sc2c_r_l2_r13_the_cast_is_in_script_order_so_the_eight_sent_are_the_script_s_first():
    names = ["C_ZED", "C_YUN", "C_XAN", "C_WEN", "C_VIC", "C_UMA", "C_TOM", "C_SAM", "C_RIA", "C_QIN"]
    scene = _scene(_beat("B1", "action", *names))
    assert pr.cast_of(scene) == names
    sent = pr.violations(pr.check(scene, [_dir("SH1", "B1")], _reply(_shot("SH1", [])), _result(EVERYONE)))
    assert [v["message"].split(" ", 1)[0] for v in sent] == names[:pr.MAX_SENT]


def test_findings_are_ordered_by_shot_then_actors_then_witnesses_in_cast_order():
    shots = [_dir("SH0", "B5"), _dir("SH2", "B2"), _dir("SH1", "B3", "B4")]
    reply = _reply(WIDE, _shot("SH2", []), _shot("SH1", []), _shot("SH3", [A, B, C]))  # framed before and after
    found = pr.check(TRIO, shots, reply, _result(EVERYONE, EVERYONE, EVERYONE, EVERYONE))
    assert [(f["shot"], f["entity"], f["reason"]) for f in found["findings"]] == [
        ("SH2", A, "acts"), ("SH2", B, "acts"), ("SH2", C, "witness"),
        ("SH1", A, "acts"), ("SH1", C, "acts"), ("SH1", B, "witness")]


ACT_TEXT = ("C_A acts in an action beat of this shot, but the reply leaves C_A out of performances of SH1. Put "
            "C_A back in in_frame of SH1 with their own performance of that action in SH1, not a reaction to someone "
            "else; seen from behind, at the side or in part when the face is not in faces_seen. Change nothing else.")
WITNESS_TEXT = ("C_C is present and witnesses what C_A and C_B do in this shot, but the reply leaves C_C out of in_frame "
                "and performances of SH1. Put C_C back in in_frame of SH1 with a performance that reacts to what happens "
                "in SH1: its reacts_to names an event of SH1 (SH1#<index of that event>); seen from behind, at the side "
                "or in part when the face is not in faces_seen. Change nothing else.")
WATCH_TEXT = ("C_C is present and witnesses what C_A and C_B do in this shot, but the reply leaves C_C out of in_frame "
              "and performances of SH1. Put C_C back in in_frame of SH1 with a performance that watches what happens in "
              "SH1 (reacts_to empty: the shot has no event); seen from behind, at the side or in part when the face is "
              "not in faces_seen. Change nothing else.")


def test_cd_67_the_message_asks_an_actor_for_their_action_and_a_witness_for_a_reaction_to_the_shot_s_event():
    reply = _reply(WIDE, _shot("SH1", [A], []))
    found = pr.check(TRIO, _with_wide(_dir("SH1", "B2")), reply, _result(EVERYONE, EVERYONE))
    sent = pr.violations(found)
    assert [(v["level"], v["code"], v["shot_id"]) for v in sent] == [("error", pr.CODE, "SH1")] * 3
    assert sent[0]["message"] == ACT_TEXT and sent[2]["message"] == WATCH_TEXT  # SH1 has no event
    reply["scene"]["shots"][1]["events"] = [{"verb": "push", "actor": A, "target": B}]
    sent = pr.violations(pr.check(TRIO, _with_wide(_dir("SH1", "B2")), reply, _result(EVERYONE, EVERYONE)))
    assert sent[2]["message"] == WITNESS_TEXT
    assert not any("TEXT-" in v["message"] or "push" in v["message"] for v in sent)
    big = {"findings": [{"shot": f"SH{i}", "entity": A, "reason": "acts", "missing": ["in_frame"], "actors": [],
                         "eventCount": 0} for i in range(20)]}
    assert len(pr.violations(big)) == pr.MAX_SENT and pr.violations(None) == []


# --- SC2C-R-H1: the repair's scope --------------------------------------------------------------------------------------


def _ev(actor):
    return {"verb": "push", "actor": actor, "target": B}


FIRST = _reply(_shot("SH0", [A, B, C]),
               {**_shot("SH1", [A, B], []), "events": [_ev(A)], "camera": {"size": "MS"},
                "performances": [{"entity_id": A}, {"entity_id": B, "reacts_to": "SH1#0"}]},
               {**_shot("SH2", [A]), "camera": {"size": "WS"}})
SENT = [{"shot": "SH1", "entity": C, "reason": "witness", "missing": ["in_frame", "performance"], "actors": [A, B],
         "eventCount": 1}]


def _fixed(reacts="SH1#0"):
    out = copy.deepcopy(FIRST)
    sh1 = out["scene"]["shots"][1]
    sh1["in_frame"].append({"entity_id": C})
    sh1["performances"].append({"entity_id": C, "reacts_to": reacts})
    return out


def _scope(repaired, strict=True, sent=SENT, named=frozenset({"SH1"}), event_key=None, engine=frozenset()):
    return [r.removesuffix(" " + pr.LOST_MARK)
            for r in pr.scope_reasons(FIRST, repaired, sent, set(named), strict, event_key=event_key,
                                      engine_named=set(engine))]


def test_sc2c_r_h1_a_repair_that_only_adds_the_named_witness_reacting_to_the_shot_s_event_is_in_scope():
    assert _scope(_fixed()) == [] and _scope(_fixed(), strict=False) == []
    status = _fixed()
    status["status"], status["issues"] = "review", [{"code": "X", "message": "y"}]
    assert _scope(status) == []  # the reply's own status and issues may change


@pytest.mark.parametrize("change,reason", [
    (lambda r: r["scene"]["shots"][1]["performances"][2].update(reacts_to=None),
     "SH1: C_C was put back without a reaction to an event of SH1"),
    (lambda r: r["scene"]["shots"][1]["performances"][2].update(reacts_to="SH1#7"),
     "SH1: C_C was put back without a reaction to an event of SH1"),
    (lambda r: r["scene"]["shots"][1]["performances"][2].update(reacts_to="SH1#1"),
     "SH1: C_C was put back without a reaction to an event of SH1"),  # one past the shot's only event
    (lambda r: r["scene"]["shots"][1]["performances"][2].update(reacts_to="SH0#0"),
     "SH1: C_C was put back without a reaction to an event of SH1"),
    (lambda r: r["scene"]["shots"][1]["events"].append(_ev(C)) or
     r["scene"]["shots"][1]["performances"][2].update(reacts_to="SH1#1"),
     "SH1: C_C was put back without a reaction to an event of SH1"),  # their own event, not someone else's
    (lambda r: r["scene"]["shots"][0]["in_frame"].pop(), "SH0: the repair took C_C out of in_frame"),
    (lambda r: r["scene"]["shots"][1]["performances"].pop(1), "SH1: the repair took C_B's performance out"),
    (lambda r: r["scene"]["shots"][1]["performances"][1].update(reacts_to=None), "SH1: the repair changed C_B's reacts_to"),
    (lambda r: r["scene"]["shots"][2]["camera"].update(size="ECU"),
     "SH2: the repair changed the camera of a shot no violation names"),
])
def test_sc2c_r_h1_always_refused_whatever_else_the_repair_was_sent(change, reason):
    repaired = _fixed()
    change(repaired)
    assert reason in _scope(repaired) and reason in _scope(repaired, strict=False)


@pytest.mark.parametrize("change,reason", [
    (lambda r: r["scene"]["shots"][1]["camera"].update(size="CU"),
     "SH1: the repair changed the shot outside in_frame and performances"),
    (lambda r: r["scene"]["shots"][1]["events"].append(_ev(B)),
     "SH1: the repair changed the shot outside in_frame and performances"),
    (lambda r: r["scene"]["shots"][2]["in_frame"].append({"entity_id": B}),
     "SH2: the repair added C_B, whom no violation names"),
    (lambda r: r["scene"]["shots"][1]["performances"][0].update(intensity=5),
     "SH1: the repair changed an in_frame entry or a performance it was not asked to add"),
    (lambda r: r["scene"].update(entry={"characters": []}), "the repair changed the scene outside its shots"),
])
def test_sc2c_r_h1_strict_a_presence_only_repair_may_change_nothing_else(change, reason):
    repaired = _fixed()
    change(repaired)
    assert reason in _scope(repaired)
    assert reason not in _scope(repaired, strict=False)  # a repair also sent the engine's violations may


def test_sc2c_r_h1_a_witness_in_a_shot_with_no_event_watches_with_no_reacts_to():
    first = copy.deepcopy(FIRST)
    first["scene"]["shots"][1]["events"] = []
    first["scene"]["shots"][1]["performances"][1]["reacts_to"] = None
    repaired = copy.deepcopy(first)
    repaired["scene"]["shots"][1]["in_frame"].append({"entity_id": C})
    repaired["scene"]["shots"][1]["performances"].append({"entity_id": C, "reacts_to": None})
    sent = [{**SENT[0], "eventCount": 0}]
    assert pr.scope_reasons(first, repaired, sent, {"SH1"}, True) == []
    repaired["scene"]["shots"][1]["performances"][2]["reacts_to"] = "SH1#0"
    assert pr.scope_reasons(first, repaired, sent, {"SH1"}, True) == [
        f"SH1: C_C was put back reacting to an event SH1 does not have {pr.LOST_MARK}"]


# --- SC2C-R-M4: a kept reaction is compared by the event it names -------------------------------------------------------


def _inserted(reacts):
    """A mixed repair (sent the engine's violations too, so not strict) that inserts a sourced event before SH1's push
    and sets C_B's reaction to ``reacts``."""
    out = _fixed("SH1#1")
    out["scene"]["shots"][1]["events"].insert(0, {"verb": "set_condition", "actor": A, "source_refs": ["P1"]})
    out["scene"]["shots"][1]["performances"][1]["reacts_to"] = reacts
    return out


@pytest.mark.parametrize("key", [None, v2._event_key])
def test_sc2c_r_m4_a_reaction_re_indexed_after_an_inserted_event_is_kept(key):
    assert _scope(_inserted("SH1#1"), strict=False, event_key=key, engine={"SH1"}) == []


@pytest.mark.parametrize("key", [None, v2._event_key])
def test_sc2c_r_m4_a_stale_index_that_now_names_the_inserted_event_is_refused(key):
    assert "SH1: the repair changed C_B's reacts_to" in _scope(_inserted("SH1#0"), strict=False, event_key=key,
                                                               engine={"SH1"})


@pytest.mark.parametrize("reacts", ["SH1#2", "SH2#0", None, "", "SH1#x"])
def test_sc2c_r_m4_a_reaction_moved_to_another_event_or_left_out_is_refused(reacts):
    assert "SH1: the repair changed C_B's reacts_to" in _scope(_inserted(reacts), strict=False,
                                                               event_key=v2._event_key)


def test_sc2c_r_m4_the_staging_path_judges_an_event_by_the_repair_verifier_s_identity():
    """A field outside the verifier's event identity (here ``salience``) changing does not make it another event on the
    staging path, which passes ``rc3_state_v2._event_key``; without it, the whole event is compared."""
    touched = _inserted("SH1#1")
    touched["scene"]["shots"][1]["events"][1]["salience"] = "high"
    assert _scope(touched, strict=False, event_key=v2._event_key, engine={"SH1"}) == []
    assert "SH1: the repair changed C_B's reacts_to" in _scope(touched, strict=False, engine={"SH1"})
    source = inspect.getsource(rc3_staging.stage_scenes)
    assert source.count("rc3_presence.scope_reasons(") == 1 and "event_key=v2._event_key" in source


def test_sc2c_r_m4_a_reaction_to_an_earlier_shot_s_event_follows_that_event():
    first = copy.deepcopy(FIRST)
    first["scene"]["shots"][2]["performances"] = [{"entity_id": A, "reacts_to": "SH1#0"}]
    kept = _fixed()
    kept["scene"]["shots"][1]["events"].insert(0, {"verb": "set_condition", "actor": B})
    kept["scene"]["shots"][1]["performances"][1]["reacts_to"] = "SH1#1"
    kept["scene"]["shots"][1]["performances"][2]["reacts_to"] = "SH1#1"
    kept["scene"]["shots"][2]["performances"] = [{"entity_id": A, "reacts_to": "SH1#1"}]
    assert pr.scope_reasons(first, kept, SENT, {"SH1"}, False, engine_named={"SH1"}) == []
    kept["scene"]["shots"][2]["performances"] = [{"entity_id": A, "reacts_to": "SH1#0"}]
    assert pr.scope_reasons(first, kept, SENT, {"SH1"}, False, engine_named={"SH1"}) == [
        f"SH2: the repair changed C_A's reacts_to {pr.LOST_MARK}"]


def test_sc2c_r_m4_a_first_reaction_that_names_no_event_can_only_stay_as_it_was():
    first = copy.deepcopy(FIRST)
    first["scene"]["shots"][1]["performances"][1]["reacts_to"] = "SH1#9"
    same, changed = copy.deepcopy(first), copy.deepcopy(first)
    changed["scene"]["shots"][1]["performances"][1]["reacts_to"] = "SH1#0"
    assert pr.scope_reasons(first, same, [], {"SH1"}, False) == []
    assert pr.scope_reasons(first, changed, [], {"SH1"}, False) == [
        f"SH1: the repair changed C_B's reacts_to {pr.LOST_MARK}"]


# --- SC2C-R-L5: an actor put back acts, never reacts to someone else (CD-67) -------------------------------------------


@pytest.mark.parametrize("strict", [True, False])
def test_sc2c_r_l5_an_actor_put_back_reacting_to_someone_else_s_event_is_refused(strict):
    first = _reply({**_shot("SH1", [B]), "camera": {}, "events": [{"verb": "hit", "actor": B}, {"verb": "hit", "actor": A}]})
    asked = [{"shot": "SH1", "entity": A, "reason": "acts", "missing": ["in_frame", "performance"], "actors": [],
              "eventCount": 2}]

    def put_back(reacts):
        out = copy.deepcopy(first)
        out["scene"]["shots"][0]["in_frame"].append({"entity_id": A})
        out["scene"]["shots"][0]["performances"].append({"entity_id": A, "reacts_to": reacts})
        return pr.scope_reasons(first, out, asked, {"SH1"}, strict)

    assert put_back("SH1#0") == [f"SH1: C_A was put back reacting to someone else's event, not acting {pr.LOST_MARK}"]
    assert put_back(None) == [] and put_back("SH1#1") == []  # their own action, or no reaction at all


# --- CD-69 (SC2C-R-M5): a reaction-beat actor is asked for, and held to, a reaction ------------------------------------

SLAM = _scene(_beat("B1", "action", A), _beat("B2", "reaction", B), _beat("B3", "action", B), _beat("B9", "dialogue", C))


def test_cd_69_an_actor_s_beats_in_the_shot_are_recorded_on_the_finding():
    reply = _reply(_shot("SH1", [], []), _shot("SH2", [], []), _shot("SH3", [], []))
    shots = [_dir("SH1", "B1"), _dir("SH2", "B2"), _dir("SH3", "B2", "B3")]
    found = pr.check(SLAM, shots, reply, _result(EVERYONE, EVERYONE, EVERYONE))["findings"]
    assert [(f["shot"], f["entity"], f["beats"]) for f in found] == [
        ("SH1", A, "action"), ("SH2", B, "reaction"), ("SH3", B, "both")]


def test_cd_69_the_message_asks_a_reaction_beat_actor_for_a_reaction():
    finding = {"shot": "SH1", "entity": B, "reason": "acts", "missing": ["performance"], "actors": [],
               "eventCount": 1, "beats": "reaction"}
    text = pr._message(finding)
    assert text.startswith("C_B reacts in a reaction beat of this shot,")
    assert "its reacts_to names the event they react to, in SH1 or the shot before" in text
    assert "not a reaction to someone else" not in text and "reacts_to empty when nobody else does anything there" in text
    both = pr._message({**finding, "beats": "both"})
    assert "acts in an action beat and reacts in a reaction beat" in both and "action or reaction in SH1" in both


def _slammed(reacts, strict=True, beats="reaction"):
    """B flinches at A's slam: the first reply dropped B; the repair puts B back with ``reacts``."""
    first = _reply({**_shot("SH1", [A]), "camera": {}, "events": [{"verb": "slam", "actor": A}]})
    asked = [{"shot": "SH1", "entity": B, "reason": "acts", "missing": ["in_frame", "performance"], "actors": [],
              "eventCount": 1, "beats": beats}]
    out = copy.deepcopy(first)
    out["scene"]["shots"][0]["in_frame"].append({"entity_id": B})
    out["scene"]["shots"][0]["performances"].append({"entity_id": B, "reacts_to": reacts})
    return [r.removesuffix(" " + pr.LOST_MARK) for r in pr.scope_reasons(first, out, asked, {"SH1"}, strict)]


@pytest.mark.parametrize("strict", [True, False])
def test_cd_69_a_reaction_beat_actor_put_back_reacting_to_the_shot_s_event_is_kept(strict):
    """The reviewer's probe M5: refused by SC2C-R-L5 before CD-69."""
    assert _slammed("SH1#0", strict) == []


@pytest.mark.parametrize("reacts", [None, "SH1#1", "SH1#01"])
def test_cd_69_a_reaction_beat_actor_put_back_without_a_reaction_to_the_shot_s_event_is_refused(reacts):
    assert _slammed(reacts) == ["SH1: C_B was put back without a reaction to an event of SH1 or the shot before"]


@pytest.mark.parametrize("reacts", ["SH1#0", None])
def test_cd_69_an_actor_of_both_kinds_of_beat_may_act_or_react(reacts):
    assert _slammed(reacts, beats="both") == []


def test_cd_69_an_action_only_actor_is_still_refused_when_put_back_as_a_reaction():
    assert _slammed("SH1#0", beats="action") == ["SH1: C_B was put back reacting to someone else's event, not acting"]


# --- SC2C-R-L6: only a canonical ASCII index names an event -----------------------------------------------------------


@pytest.mark.parametrize("text, index", [("0", 0), ("1", 1), ("12", 12), ("01", None), ("١", None), ("²", None),
                                         ("", None), ("-1", None), ("+1", None), ("1 ", None), ("9999999", None),
                                         ("1١", None), ("١1", None), ("１", None)])
def test_sc2c_r_l6_an_index_is_read_only_in_its_canonical_ascii_form(text, index):
    assert pr._index(text) == index


def test_sc2c_r_l6_a_padded_re_index_is_refused():
    assert "SH1: the repair changed C_B's reacts_to" in _scope(_inserted("SH1#01"), strict=False,
                                                               event_key=v2._event_key)


@pytest.mark.parametrize("strict", [True, False])
def test_sc2c_r_l6_a_first_reaction_with_a_digit_int_cannot_read_raises_nothing(strict):
    first = copy.deepcopy(FIRST)
    first["scene"]["shots"][1]["performances"][1]["reacts_to"] = "SH1#²"
    same = copy.deepcopy(first)
    assert pr.scope_reasons(first, same, [], {"SH1"}, strict) == []
    witness = copy.deepcopy(same)
    witness["scene"]["shots"][1]["in_frame"].append({"entity_id": C})
    witness["scene"]["shots"][1]["performances"].append({"entity_id": C, "reacts_to": "SH1#¹"})
    assert pr.scope_reasons(first, witness, SENT, {"SH1"}, strict) == [
        f"SH1: C_C was put back without a reaction to an event of SH1 {pr.LOST_MARK}"]


# --- SC2C-R-L7: a reaction to an event the repair dropped may become empty ---------------------------------------------


def _dropped(reacts, keep_event=False, engine=frozenset({"SH1"})):
    out = _fixed()
    if not keep_event:
        out["scene"]["shots"][1]["events"] = []
        out["scene"]["shots"][1]["performances"][2]["reacts_to"] = None  # the witness, with no event left
    out["scene"]["shots"][1]["performances"][1]["reacts_to"] = reacts
    return _scope(out, strict=False, event_key=v2._event_key, engine=engine)


@pytest.mark.parametrize("reacts", [None, ""])
def test_sc2c_r_l7_a_reaction_to_a_dropped_event_may_become_empty(reacts):
    assert _dropped(reacts) == []


def test_sc2c_r_l7_a_reaction_emptied_while_its_event_remains_is_refused():
    assert _dropped(None, keep_event=True) == ["SH1: the repair changed C_B's reacts_to"]


def test_sc2c_r_l7_a_reaction_to_a_dropped_event_cannot_move_to_another_name():
    assert _dropped("SH1#0") == ["SH1: the repair changed C_B's reacts_to"]


def test_sc2c_r_m6_a_presence_violation_never_licenses_dropping_an_event():
    """The spot-check's probe L7.1: a mixed repair (one engine violation elsewhere) deletes the events of a shot only a
    presence violation names. ``verify_repair`` lets it through (the presence violation names the shot); the scope
    does not: the emptied reaction is a changed one, and the witness is judged on the first reply's events."""
    assert _dropped(None, engine=frozenset({"SH2"})) == [
        "SH1: the repair changed the events of a shot no engine violation names",
        "SH1: the repair changed C_B's reacts_to", "SH1: C_C was put back without a reaction to an event of SH1"]


def _reaction_shots(first_events, later_events, reacts):
    """B (reaction beats only) is dropped from SH2 and put back reacting with ``reacts``."""
    first = _reply({**_shot("SH1", [A]), "events": first_events},
                   {**_shot("SH2", [A]), "camera": {}, "events": later_events})
    asked = [{"shot": "SH2", "entity": B, "reason": "acts", "missing": ["in_frame", "performance"], "actors": [],
              "eventCount": len(later_events), "beats": "reaction"}]
    out = copy.deepcopy(first)
    out["scene"]["shots"][1]["in_frame"].append({"entity_id": B})
    out["scene"]["shots"][1]["performances"].append({"entity_id": B, "reacts_to": reacts})
    return [r.removesuffix(" " + pr.LOST_MARK) for r in pr.scope_reasons(first, out, asked, {"SH2"}, True)]


@pytest.mark.parametrize("reacts", ["SH1#0", "SH2#0"])
def test_sc2c_r_m7_a_reaction_beat_actor_reacts_to_an_event_of_this_shot_or_the_one_before(reacts):
    """P2.rev: the event B reacts to happened in the shot before (the window the blocking plan and the graph read)."""
    assert _reaction_shots([{"verb": "slam", "actor": A}], [{"verb": "turn", "actor": A}], reacts) == []


def test_sc2c_r_m7_an_event_two_shots_back_is_out_of_reach():
    first = _reply({**_shot("SH0", [A]), "events": [{"verb": "slam", "actor": A}]}, _shot("SH1", [A]),
                   {**_shot("SH2", [A]), "camera": {}, "events": [{"verb": "turn", "actor": A}]})
    asked = [{"shot": "SH2", "entity": B, "reason": "acts", "missing": ["in_frame", "performance"], "actors": [],
              "eventCount": 1, "beats": "reaction"}]
    out = copy.deepcopy(first)
    out["scene"]["shots"][2]["in_frame"].append({"entity_id": B})
    out["scene"]["shots"][2]["performances"].append({"entity_id": B, "reacts_to": "SH0#0"})
    assert pr.scope_reasons(first, out, asked, {"SH2"}, True) == [
        f"SH2: C_B was put back without a reaction to an event of SH2 or the shot before {pr.LOST_MARK}"]


@pytest.mark.parametrize("reacts", [None, "SH2#0", "SH9#0"])
def test_sc2c_r_m7_with_nobody_else_s_event_within_reach_the_action_rule_holds(reacts):
    """P2.solo: the only event within reach is B's own; B is put back acting (no reaction, or their own event), as
    on ``14213f86a``; reacting to someone else's event is still refused."""
    assert _reaction_shots([], [{"verb": "flinch", "actor": B}], reacts) == []
    assert _reaction_shots([{"verb": "wave", "actor": B}], [], None) == []


def test_sc2c_r_m7_with_nobody_else_s_event_within_reach_reacting_to_someone_else_is_refused():
    first = _reply({**_shot("SH0", [A]), "events": [{"verb": "slam", "actor": A}]}, _shot("SH1", [A]),
                   {**_shot("SH2", [A]), "camera": {}, "events": [{"verb": "flinch", "actor": B}]})
    asked = [{"shot": "SH2", "entity": B, "reason": "acts", "missing": ["in_frame", "performance"], "actors": [],
              "eventCount": 1, "beats": "reaction"}]
    out = copy.deepcopy(first)
    out["scene"]["shots"][2]["in_frame"].append({"entity_id": B})
    out["scene"]["shots"][2]["performances"].append({"entity_id": B, "reacts_to": "SH0#0"})
    assert pr.scope_reasons(first, out, asked, {"SH2"}, True) == [
        f"SH2: C_B was put back reacting to someone else's event, not acting {pr.LOST_MARK}"]


def test_sc2c_r_m6_the_staging_path_names_the_engine_s_shots():
    source = inspect.getsource(rc3_staging.stage_scenes)
    assert "engine_named=_engine_shots(" in source


# --- SC2C-R-M8, R-L11: only the engine's violations license an event change -------------------------------------------


def _presence_only(change):
    """A mixed repair (an engine violation elsewhere, SH9) that puts the witness C back in SH1 and changes SH1's events
    with ``change``; only the presence violation names SH1."""
    out = _fixed()
    change(out["scene"]["shots"][1])
    return _scope(out, strict=False, event_key=v2._event_key, engine={"SH9"})


EVENTS_CHANGED = "SH1: the repair changed the events of a shot no engine violation names"


def test_sc2c_r_m8_h1_an_event_deleted_in_a_presence_only_shot_is_refused():
    def drop(shot):
        shot["events"] = []
    assert EVENTS_CHANGED in _presence_only(drop)


def test_sc2c_r_m8_h2_an_event_inserted_in_a_presence_only_shot_is_refused_whatever_the_index():
    for reacts in ("SH1#0", "SH1#1"):
        def insert(shot, reacts=reacts):
            shot["events"].insert(0, {"verb": "turn", "actor": C})
            shot["performances"][2]["reacts_to"] = reacts
        assert EVENTS_CHANGED in _presence_only(insert)


def test_sc2c_r_m8_h1c_the_events_unchanged_the_presence_only_repair_is_in_scope():
    assert _presence_only(lambda shot: None) == []


def test_sc2c_r_l11_x06_a_reaction_in_another_shot_to_an_engine_shot_s_dropped_event_may_be_emptied():
    """The exemption follows the event's shot (SH1, which the engine names), not the reaction's (SH2)."""
    first = copy.deepcopy(FIRST)
    first["scene"]["shots"][2]["performances"] = [{"entity_id": A, "reacts_to": "SH1#0"}]
    out = copy.deepcopy(first)
    out["scene"]["shots"][1]["events"] = []
    out["scene"]["shots"][1]["performances"][1]["reacts_to"] = None
    out["scene"]["shots"][2]["performances"] = [{"entity_id": A, "reacts_to": None}]
    assert pr.scope_reasons(first, out, [], {"SH1"}, False, event_key=v2._event_key, engine_named={"SH1"}) == []


def test_sc2c_r_l11_x09_the_first_shot_s_window_never_wraps_to_the_last_shot():
    """A reaction-only actor in the first shot with someone else's event only in the last shot: nothing in reach, so the
    action rule holds (no reaction is fine; reacting to the last shot's event is not)."""
    first = _reply({**_shot("SH1", [A]), "camera": {}, "events": []}, _shot("SH2", [A]),
                   {**_shot("SH3", [A]), "events": [{"verb": "slam", "actor": A}]})
    asked = [{"shot": "SH1", "entity": B, "reason": "acts", "missing": ["in_frame", "performance"], "actors": [],
              "eventCount": 0, "beats": "reaction"}]

    def put_back(reacts):
        out = copy.deepcopy(first)
        out["scene"]["shots"][0]["in_frame"].append({"entity_id": B})
        out["scene"]["shots"][0]["performances"].append({"entity_id": B, "reacts_to": reacts})
        return pr.scope_reasons(first, out, asked, {"SH1"}, True)

    assert put_back(None) == []
    assert put_back("SH3#0") == [f"SH1: C_B was put back reacting to someone else's event, not acting {pr.LOST_MARK}"]


def test_sc2c_r_l11_an_engine_system_event_is_nobody_s_action_for_a_reaction_beat_actor():
    """H5b: only a ``set_condition`` by ``system`` within reach; B is not asked to react to it."""
    assert _reaction_shots([{"verb": "set_condition", "actor": "system"}], [], None) == []


# --- SC2C-R-L8: the three test gaps of the MC-1 spot-check's mutants --------------------------------------------------


def test_sc2c_r_l8_mc02_a_reaction_moved_to_the_same_event_in_another_shot_is_refused():
    """M4.9: the same ``hit`` in SH1 and SH2; ``SH1#0`` -> ``SH2#0`` keeps the event's key but not its shot."""
    hit = {"verb": "hit", "actor": A, "target": B}
    first = _reply({**_shot("SH1", [A, B]), "events": [dict(hit)],
                    "performances": [{"entity_id": A}, {"entity_id": B, "reacts_to": "SH1#0"}]},
                   {**_shot("SH2", [A]), "events": [dict(hit)]})
    moved = copy.deepcopy(first)
    moved["scene"]["shots"][0]["performances"][1]["reacts_to"] = "SH2#0"
    assert pr.scope_reasons(first, moved, [], {"SH1"}, False, event_key=v2._event_key) == [
        f"SH1: the repair changed C_B's reacts_to {pr.LOST_MARK}"]


def test_sc2c_r_l8_mc12_an_action_actor_naming_someone_else_s_event_by_its_new_index_is_refused():
    """Floor mode with an event inserted before the other person's: L5 reads the repaired shot's events."""
    first = _reply({**_shot("SH1", [B]), "camera": {}, "events": [{"verb": "hit", "actor": B}]})
    asked = [{"shot": "SH1", "entity": A, "reason": "acts", "missing": ["in_frame", "performance"], "actors": [],
              "eventCount": 1, "beats": "action"}]
    out = copy.deepcopy(first)
    out["scene"]["shots"][0]["events"].insert(0, {"verb": "set_condition", "actor": A})
    out["scene"]["shots"][0]["in_frame"].append({"entity_id": A})
    out["scene"]["shots"][0]["performances"].append({"entity_id": A, "reacts_to": "SH1#1"})
    assert pr.scope_reasons(first, out, asked, {"SH1"}, False, engine_named={"SH1"}) == [
        f"SH1: C_A was put back reacting to someone else's event, not acting {pr.LOST_MARK}"]


def test_sc2c_r_l8_mc13_a_re_index_in_a_shot_whose_id_holds_a_hash_is_kept():
    first = _reply({**_shot("S#1", [A, B]), "events": [{"verb": "push", "actor": A, "target": B}],
                    "performances": [{"entity_id": A}, {"entity_id": B, "reacts_to": "S#1#0"}]})
    kept = copy.deepcopy(first)
    kept["scene"]["shots"][0]["events"].insert(0, {"verb": "set_condition", "actor": A})
    kept["scene"]["shots"][0]["performances"][1]["reacts_to"] = "S#1#1"
    assert pr.scope_reasons(first, kept, [], {"S#1"}, False, event_key=v2._event_key, engine_named={"S#1"}) == []
    kept["scene"]["shots"][0]["performances"][1]["reacts_to"] = "S#1#0"
    assert pr.scope_reasons(first, kept, [], {"S#1"}, False, event_key=v2._event_key, engine_named={"S#1"}) == [
        f"S#1: the repair changed C_B's reacts_to {pr.LOST_MARK}"]


def test_sc2c_r_h1_reasons_are_bounded_and_marked():
    repaired = copy.deepcopy(FIRST)
    for shot in repaired["scene"]["shots"]:
        shot["in_frame"], shot["performances"], shot["camera"] = [], [], {"size": "XS"}
    reasons = pr.scope_reasons(FIRST, repaired, SENT, {"SH1"}, True)
    assert len(reasons) == pr.MAX_SENT and all(r.endswith(pr.LOST_MARK) for r in reasons)


def test_record_statuses():
    one = {"skipped": None, "findings": [{"shot": "SH1", "entity": A, "reason": "acts", "missing": ["in_frame"],
                                          "actors": [], "eventCount": 0}]}
    none = {"skipped": None, "findings": []}
    assert pr.record(none, none, 0, None)["status"] == "ok"
    assert pr.record({"skipped": "bounds", "findings": []}, none, 0, None)["status"] == "skipped"
    assert pr.record(one, none, 1, True)["status"] == "repaired"
    assert pr.record(one, one, 1, True)["status"] == "review"
    assert pr.record(one, none, 1, False)["status"] == "review"
    many = {"skipped": None, "findings": one["findings"] * 30}
    stored = pr.record(many, many, 8, False)
    assert (stored["foundTotal"], len(stored["found"]), stored["openTotal"], len(stored["open"])) == (30, pr.MAX_STORED, 30,
                                                                                                     pr.MAX_STORED)
    assert set(pr.record(one, none, 1, True)) == {"version", "status", "skipped", "sent", "foundTotal", "found",
                                                  "openTotal", "open"}
    assert pr.record(one, none, 1, True)["version"] == 3


# --- the stored QA-S1 replies of P1 and V3, through the real v4 staging pass ----------------------------------------------


def _reply_of(cell):
    return copy.deepcopy(next(r["reply"] for r in FIXTURE["replies"] if r["cell"] == cell))


async def _stage(cell, *, presence, repairs=None, kwarg=True, first=None, **more):
    name = cell.split(":")[0]
    data = FIXTURE["inputs"][name]
    made = []

    async def call_pass(payload, scene_id, attempt):
        made.append((attempt, copy.deepcopy(payload)))
        if attempt == 1:
            return copy.deepcopy(first) if first is not None else _reply_of(cell)
        value = (repairs or {}).get(attempt) or RuntimeError("no repair reply")
        if isinstance(value, Exception):
            raise value
        return copy.deepcopy(value)

    extra = {**({"presence": presence} if kwarg else {}), **more}
    records = await rc3_staging.stage_scenes(
        script={"scenes": [copy.deepcopy(data["scene"])]}, direction={"shots": copy.deepcopy(data["shots"])}, assets=[],
        paragraphs=[], call_pass=call_pass, with_time=True, v4=rc3_staging.V4Staging(rooms={}),
        faces=copy.deepcopy(data["faces"]), **extra)
    return next(iter(records.values())), made


# The replay table (03-evidence): the shots the presence check flags in each stored reply.
FLAGGED = {
    "QS-E1S04A:b1:1": [("S01_SH03", DOGYEOM), ("S01_SH04", HAYUN), ("S01_SH05", TAEO)],
    "QS-E1S04A:b2:1": [("S01_SH03", DOGYEOM), ("S01_SH04", HAYUN), ("S01_SH05", TAEO)],
    "QS-E1S04A:b2:2": [("S01_SH03", DOGYEOM), ("S01_SH04", HAYUN), ("S01_SH05", TAEO)],
    # The one control that did not keep everyone: Dogyeom out of the shot where the fire hits Taeo (P0028).
    "QS-E1S04A:control:2": [("S01_SH03", DOGYEOM)],
}


def test_the_fixture_is_the_seventeen_stored_replies_of_qa_s1():
    cells = sorted(r["cell"] for r in FIXTURE["replies"])
    assert len(cells) == 17 and len(set(cells)) == 17
    assert set(FIXTURE["inputs"]) == {"QS-E1S01", "QS-E1S04A", "QS-E1S05"}
    assert all(set(f) <= {HAYUN, MIRA, DOGYEOM, TAEO} for i in FIXTURE["inputs"].values() for v in i["faces"].values()
               for f in [v])


@pytest.mark.asyncio
@pytest.mark.parametrize("cell", sorted(r["cell"] for r in FIXTURE["replies"]))
async def test_the_replay_flags_exactly_the_trimmed_shots(cell):
    record, made = await _stage(cell, presence=True)
    presence = record["stateValidation"]["repairs"]["presence"]
    flagged = [(f["shot"], f["entity"]) for f in presence["found"]]
    assert flagged == FLAGGED.get(cell, [])
    assert all(f["reason"] == "witness" for f in presence["found"])
    sent = [v for attempt, payload in made if attempt == 2 for v in payload["violations"] if v["code"] == pr.CODE]
    assert [(v["shot_id"], v["message"].split(" ", 1)[0]) for v in sent] == flagged
    assert [a for a, _p in made] in ([1], [1, 2])  # at most one repair call per scene
    off, made_off = await _stage(cell, presence=False)
    assert "presence" not in off["stateValidation"]["repairs"]
    if flagged:
        assert presence["status"] == "review" and presence["sent"] == len(flagged)  # the fake repair call failed
        assert [a for a, _p in made] == [1, 2]
    else:
        assert presence["status"] == "ok" and [a for a, _p in made] == [a for a, _p in made_off]
    # The extra call only where nothing else asked for a repair: the three treatment replies of QS-E1S04A.
    extra = len(made) - len(made_off)
    assert extra == (1 if cell in ("QS-E1S04A:b1:1", "QS-E1S04A:b2:1", "QS-E1S04A:b2:2") else 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("cell", sorted(r["cell"] for r in FIXTURE["replies"]))
async def test_off_the_pass_is_what_it_was_without_the_argument(cell):
    with_arg, made_arg = await _stage(cell, presence=False)
    without, made_without = await _stage(cell, presence=False, kwarg=False)
    assert with_arg == without and made_arg == made_without


@pytest.mark.asyncio
async def test_presence_rides_after_the_engine_s_own_violations_in_the_one_repair_call():
    off_record, off = await _stage("QS-E1S04A:control:2", presence=False)
    on_record, on = await _stage("QS-E1S04A:control:2", presence=True)
    (_, off_repair), (_, on_repair) = off[1], on[1]
    engine = off_repair["violations"]
    assert engine and all(v["code"] != pr.CODE for v in engine)
    assert on_repair["violations"][:len(engine)] == engine
    assert [v["code"] for v in on_repair["violations"][len(engine):]] == [pr.CODE]
    assert {k: v for k, v in on_repair.items() if k != "violations"} == {k: v for k, v in off_repair.items()
                                                                          if k != "violations"}
    assert on_record["stateValidation"]["repairs"]["presence"]["sent"] == 1


def _restore(first, donor, pairs):
    """A repair as CD-67 asks for it: the first reply with each (shot, person) put back, their in_frame entry and
    performance as another stored reply of the same input wrote them (control rep 1, which kept everyone), the
    performance reacting to the shot's first event that someone else does (``<shot>#<index>``), or to none in a shot
    with no event."""
    out = copy.deepcopy(first)
    shots = {x["shot_id"]: x for x in out["scene"]["shots"]}
    given = {x["shot_id"]: x for x in donor["scene"]["shots"]}
    for shot_id, who in pairs:
        events = shots[shot_id].get("events") or []
        index = next((i for i, e in enumerate(events) if e.get("actor") != who), None)
        shots[shot_id]["in_frame"].append(next(x for x in given[shot_id]["in_frame"] if x["entity_id"] == who))
        shots[shot_id]["performances"].append(copy.deepcopy(next(
            {**p, "reacts_to": None if index is None else f"{shot_id}#{index}"}
            for p in given[shot_id]["performances"] if p["entity_id"] == who)))
    return out


@pytest.mark.asyncio
async def test_whom_direction_does_not_have_in_a_shot_costs_no_repair_and_the_repair_is_judged_alike():
    """``told_of`` through the staging pass, for the first reply and for the repaired one."""
    cell = "QS-E1S04A:b2:1"
    everybody = {who for _shot, who in FLAGGED[cell]} | {HAYUN, MIRA, DOGYEOM, TAEO}
    without = lambda *left: {shot: frozenset(everybody - {who}) for shot, who in left}  # noqa: E731
    record, made = await _stage(cell, presence=True, told_of=without(*FLAGGED[cell]))
    presence = record["stateValidation"]["repairs"]["presence"]
    assert len(made) == 1 and presence["status"] == "ok" and [(x["shot"], x["entity"]) for x in presence["unlisted"]] == FLAGGED[cell]
    asked, left = FLAGGED[cell][:2], FLAGGED[cell][2:]
    repaired = _restore(_reply_of(cell), _reply_of("QS-E1S04A:control:1"), asked)
    record, made = await _stage(cell, presence=True, repairs={2: repaired}, told_of=without(*left))
    presence = record["stateValidation"]["repairs"]["presence"]
    assert len(made) == 2 and [(x["shot"], x["entity"]) for x in presence["found"]] == asked
    assert (presence["status"], presence["openTotal"]) == ("repaired", 0), "nobody is missing from the repair who was not asked for"


@pytest.mark.asyncio
async def test_a_repair_that_puts_them_back_is_verified_kept_and_closes_the_check():
    cell = "QS-E1S04A:b2:1"
    repaired = _restore(_reply_of(cell), _reply_of("QS-E1S04A:control:1"), FLAGGED[cell])
    record, made = await _stage(cell, presence=True, repairs={2: repaired})
    assert [a for a, _p in made] == [1, 2]
    assert made[1][1]["previous_reply"] == _reply_of(cell)
    model, presence = record["stateValidation"]["repairs"]["model"], record["stateValidation"]["repairs"]["presence"]
    assert (model["attempted"], model["accepted"], model["rejectedFor"]) == (True, True, None)
    assert (presence["status"], presence["foundTotal"], presence["openTotal"]) == ("repaired", 3, 0)
    kept = {s_["shot_id"]: [x["entity_id"] for x in s_["in_frame"]] for s_ in sg._scene(record["graph"])["shots"]}
    assert DOGYEOM in kept["S01_SH03"] and HAYUN in kept["S01_SH04"] and TAEO in kept["S01_SH05"]
    assert not any(f["rule"] == rc3_state_review.REPAIR_RULE for f in record["stateValidation"]["findings"])


@pytest.mark.asyncio
async def test_an_accepted_repair_is_stored_with_its_own_evaluation(monkeypatch):
    """Mutant M28: the kept repair's record is the engine's evaluation of the repaired graph, never the first reply's.
    The engine's result for a graph with Dogyeom in SH03 (only the repair has him there) is marked."""
    real = v2.evaluate_scene

    def marked(scene, inherited, **kw):
        out = real(scene, inherited, **kw)
        sh3 = next(x for x in sg._scene(scene["graph"])["shots"] if x["shot_id"] == "S01_SH03")
        if any(x.get("entity_id") == DOGYEOM for x in sh3.get("in_frame") or []):
            out["findings"] = [*out["findings"], {"rule": "SC2C_TEST_MARK", "level": "record"}]
        return out

    monkeypatch.setattr(v2, "evaluate_scene", marked)
    cell = "QS-E1S04A:b2:1"
    repaired = _restore(_reply_of(cell), _reply_of("QS-E1S04A:control:1"), FLAGGED[cell])
    record, _made = await _stage(cell, presence=True, repairs={2: repaired})
    assert record["stateValidation"]["repairs"]["model"]["accepted"] is True
    assert {"rule": "SC2C_TEST_MARK", "level": "record"} in record["stateValidation"]["findings"]


@pytest.mark.asyncio
async def test_a_repair_that_takes_a_required_person_out_is_refused_and_replays_as_a_rejected_repair():
    cell = "QS-E1S04A:b2:1"
    first = _reply_of(cell)
    repaired = _restore(first, _reply_of("QS-E1S04A:control:1"), FLAGGED[cell])
    sh3 = next(x for x in repaired["scene"]["shots"] if x["shot_id"] == "S01_SH03")
    sh3["in_frame"] = [x for x in sh3["in_frame"] if x["entity_id"] != HAYUN]  # Hayun throws the fire (P0028)
    record, _made = await _stage(cell, presence=True, repairs={2: repaired})
    reason = "S01_SH03: the repair took C_HAYUN out of in_frame (presence check, SC-2c)"
    also = ("S01_SH03: the repair changed an in_frame entry or a performance it was not asked to add "
            "(presence check, SC-2c)")
    model, presence = record["stateValidation"]["repairs"]["model"], record["stateValidation"]["repairs"]["presence"]
    assert (model["accepted"], model["rejectedFor"]) == (False, [reason, also])
    assert (presence["status"], presence["openTotal"]) == ("review", 3)  # the first reply is kept
    assert [x["entity_id"] for x in next(s_ for s_ in sg._scene(record["graph"])["shots"]
                                          if s_["shot_id"] == "S01_SH03")["in_frame"]] == [TAEO, HAYUN]
    rejected = [f for f in record["stateValidation"]["findings"] if f["rule"] == rc3_state_review.REPAIR_RULE]
    assert [(f["message"], f["level"], f["scene"], f["shot"]) for f in rejected] == [
        (reason, "integrity", "E1_S04", None), (also, "integrity", "E1_S04", None)]
    # D-5: the stored rejected repair is what replay re-appends (its findings and violations match rejectedFor).
    fresh = copy.deepcopy(record)
    fresh["stateValidation"]["findings"] = [f for f in fresh["stateValidation"]["findings"]
                                            if f["rule"] != rc3_state_review.REPAIR_RULE]
    fresh["violations"] = [v for v in fresh["violations"] if v["code"] != rc3_state_review.REPAIR_RULE]
    rc3_state_review._carry_rejected_repair(fresh, record, "E1_S04")
    assert fresh["stateValidation"]["findings"] == record["stateValidation"]["findings"]
    assert fresh["stateValidation"]["repairs"] == record["stateValidation"]["repairs"]


@pytest.mark.asyncio
async def test_sc2c_r_h1_a_presence_only_repair_may_not_add_an_event_even_in_a_named_shot():
    cell = "QS-E1S04A:b2:1"
    repaired = _restore(_reply_of(cell), _reply_of("QS-E1S04A:control:1"), FLAGGED[cell])
    sh3 = next(x for x in repaired["scene"]["shots"] if x["shot_id"] == "S01_SH03")
    sh3["events"].append({**copy.deepcopy(sh3["events"][0]), "verb": "turn", "actor": DOGYEOM, "target": TAEO,
                          "salience": "mid"})
    record, _made = await _stage(cell, presence=True, repairs={2: repaired})
    assert record["stateValidation"]["repairs"]["model"]["rejectedFor"] == [
        "S01_SH03: the repair changed the shot outside in_frame and performances (presence check, SC-2c)"]


@pytest.mark.asyncio
async def test_with_the_engine_s_violations_too_the_presence_violations_name_their_shots_for_the_verifier():
    """Control rep 2 also has an engine violation (no shot): the repair is not strict. The witness put back in the shot
    the presence violation names is accepted; an event added there is not (SC2C-R-M8: only the engine's violations
    license an event change, although the presence violation lets the verifier accept it); an unnamed shot still may not
    change."""
    cell = "QS-E1S04A:control:2"
    repaired = _restore(_reply_of(cell), _reply_of("QS-E1S04A:control:1"), [("S01_SH03", DOGYEOM)])
    record, made = await _stage(cell, presence=True, repairs={2: repaired})
    assert [v["code"] for v in made[1][1]["violations"]] == ["PHYSICAL_WITHOUT_EVIDENCE", pr.CODE]
    assert record["stateValidation"]["repairs"]["model"]["accepted"] is True
    added = copy.deepcopy(repaired)
    sh3 = next(x for x in added["scene"]["shots"] if x["shot_id"] == "S01_SH03")
    sh3["events"].append({**copy.deepcopy(sh3["events"][0]), "verb": "turn", "actor": DOGYEOM, "target": TAEO,
                          "salience": "mid"})
    record, _made = await _stage(cell, presence=True, repairs={2: added})
    assert record["stateValidation"]["repairs"]["model"]["rejectedFor"] == [
        f"S01_SH03: the repair changed the events of a shot no engine violation names {pr.LOST_MARK}"]
    unnamed = copy.deepcopy(repaired)
    sh1 = next(x for x in unnamed["scene"]["shots"] if x["shot_id"] == "S01_SH01")
    sh1["events"].append({**copy.deepcopy(sh3["events"][-1]), "actor": HAYUN, "target": TAEO})
    record, _made = await _stage(cell, presence=True, repairs={2: unnamed})
    assert record["stateValidation"]["repairs"]["model"]["rejectedFor"] == [
        "S01_SH01 changed but neither it nor its entities were named"]

@pytest.mark.asyncio
@pytest.mark.parametrize("probe,reasons", [
    ("drop faces_seen Hayun from dialogue SH02", [
        "S01_SH02: the repair took C_HAYUN out of in_frame (presence check, SC-2c)",
        "S01_SH02: the repair took C_HAYUN's performance out (presence check, SC-2c)",
        "S01_SH02: the repair changed an in_frame entry or a performance it was not asked to add (presence check, SC-2c)"]),
    ("camera of unnamed SH01 changed", [
        "S01_SH01: the repair changed the camera of a shot no violation names (presence check, SC-2c)",
        "S01_SH01: the repair changed the shot outside in_frame and performances (presence check, SC-2c)"]),
    ("every reacts_to removed", None),
])
async def test_sc2c_r_h1_the_reviewer_s_three_probes_are_refused(probe, reasons):
    """review/probes/probe_repair_scope.py: a correct repair of b2:1 plus one change outside the instruction."""
    cell = "QS-E1S04A:b2:1"
    base = _restore(_reply_of(cell), _reply_of("QS-E1S04A:control:1"), FLAGGED[cell])
    record, _made = await _stage(cell, presence=True, repairs={2: base})
    assert record["stateValidation"]["repairs"]["presence"]["status"] == "repaired"  # the base alone is accepted
    repaired = copy.deepcopy(base)
    shots = {x["shot_id"]: x for x in repaired["scene"]["shots"]}
    if probe.startswith("drop"):
        shots["S01_SH02"]["in_frame"] = [x for x in shots["S01_SH02"]["in_frame"] if x["entity_id"] != HAYUN]
        shots["S01_SH02"]["performances"] = [p for p in shots["S01_SH02"]["performances"] if p["entity_id"] != HAYUN]
    elif probe.startswith("camera"):
        camera = shots["S01_SH01"]["camera"]
        shots["S01_SH01"]["camera"] = {**camera, "size": "ECU" if camera.get("size") != "ECU" else "WS"}
    else:
        for shot in repaired["scene"]["shots"]:
            for p in shot.get("performances") or []:
                p["reacts_to"] = None
    record, _made = await _stage(cell, presence=True, repairs={2: repaired})
    model = record["stateValidation"]["repairs"]["model"]
    assert model["accepted"] is False and record["stateValidation"]["repairs"]["presence"]["status"] == "review"
    if reasons is not None:
        assert model["rejectedFor"] == reasons
    else:
        assert "S01_SH03: the repair changed C_TAEO's reacts_to (presence check, SC-2c)" in model["rejectedFor"]
        assert "S01_SH03: C_DOGYEOM was put back without a reaction to an event of S01_SH03 (presence check, SC-2c)" \
            in model["rejectedFor"]
    assert sg._scene(record["graph"])["shots"][2]["in_frame"] == _reply_of(cell)["scene"]["shots"][2]["in_frame"]


@pytest.mark.asyncio
async def test_sc2c_r_m1_staging_judges_the_repair_with_the_first_reply_s_framing(monkeypatch):
    """The witness bound reads the first reply's framing for the repaired reply too (``frames``), so people the repair
    put back never make new witnesses required next to them."""
    seen = []
    real = rc3_staging.rc3_presence.check

    def spy(*args, **kw):
        seen.append(kw.get("frames"))
        return real(*args, **kw)

    monkeypatch.setattr(rc3_staging.rc3_presence, "check", spy)
    cell = "QS-E1S04A:b2:1"
    await _stage(cell, presence=True, repairs={2: _restore(_reply_of(cell), _reply_of("QS-E1S04A:control:1"), FLAGGED[cell])})
    assert seen == [None, _reply_of(cell)]


@pytest.mark.asyncio
async def test_sc2c_r_h1_with_the_engine_s_violations_too_a_named_shot_may_change_its_camera_an_unnamed_one_may_not():
    cell = "QS-E1S04A:control:2"
    repaired = _restore(_reply_of(cell), _reply_of("QS-E1S04A:control:1"), [("S01_SH03", DOGYEOM)])
    shots = {x["shot_id"]: x for x in repaired["scene"]["shots"]}
    shots["S01_SH03"]["camera"] = {**shots["S01_SH03"]["camera"], "size": "WS"}
    record, _made = await _stage(cell, presence=True, repairs={2: repaired})
    assert record["stateValidation"]["repairs"]["model"]["accepted"] is True
    shots["S01_SH01"]["camera"] = {**shots["S01_SH01"]["camera"], "size": "ECU"}
    record, _made = await _stage(cell, presence=True, repairs={2: repaired})
    assert record["stateValidation"]["repairs"]["model"]["rejectedFor"] == [
        "S01_SH01: the repair changed the camera of a shot no violation names (presence check, SC-2c)"]


@pytest.mark.asyncio
async def test_sc2c_r_l2_r15_the_repaired_reply_is_judged_on_its_own_walk(monkeypatch):
    """If the repaired reply's walk no longer has Taeo there in SH05, he is not required there any more (whatever the
    first reply's walk said): the repair that restored the other two closes the check."""
    real = v2.evaluate_scene

    def walked(scene, inherited, **kw):
        out = real(scene, inherited, **kw)
        sh3 = next(x for x in sg._scene(scene["graph"])["shots"] if x["shot_id"] == "S01_SH03")
        if any(x.get("entity_id") == DOGYEOM for x in sh3.get("in_frame") or []):  # the repaired graph only
            for state in [*out["states"][4:], out["effectiveExit"]]:
                state["characters"][TAEO] = {**state["characters"][TAEO], "present": False}
        return out

    monkeypatch.setattr(v2, "evaluate_scene", walked)
    cell = "QS-E1S04A:b2:1"
    repaired = _restore(_reply_of(cell), _reply_of("QS-E1S04A:control:1"), FLAGGED[cell][:2])
    record, _made = await _stage(cell, presence=True, repairs={2: repaired})
    assert record["stateValidation"]["repairs"]["model"]["accepted"] is True
    assert record["stateValidation"]["repairs"]["presence"]["status"] == "repaired"


@pytest.mark.asyncio
async def test_sc2c_r_l2_r03_a_refused_repair_names_the_graph_s_scene_and_replays():
    """The refusal's scene is the reply's own scene id (as ``verify_repair``'s), so replay accepts it even when it is not
    the script's."""
    cell = "QS-E1S04A:b2:1"
    first = _reply_of(cell)
    first["scene"]["scene_id"] = "E1_S04_STAGED"
    repaired = _restore(first, _reply_of("QS-E1S04A:control:1"), FLAGGED[cell])
    sh3 = next(x for x in repaired["scene"]["shots"] if x["shot_id"] == "S01_SH03")
    sh3["in_frame"] = [x for x in sh3["in_frame"] if x["entity_id"] != HAYUN]
    record, _made = await _stage(cell, presence=True, repairs={2: repaired}, first=first)
    rejected = [f for f in record["stateValidation"]["findings"] if f["rule"] == rc3_state_review.REPAIR_RULE]
    assert rejected and {f["scene"] for f in rejected} == {"E1_S04_STAGED"}
    fresh = copy.deepcopy(record)
    fresh["stateValidation"]["findings"] = [f for f in fresh["stateValidation"]["findings"]
                                            if f["rule"] != rc3_state_review.REPAIR_RULE]
    fresh["violations"] = [v for v in fresh["violations"] if v["code"] != rc3_state_review.REPAIR_RULE]
    rc3_state_review._carry_rejected_repair(fresh, record, "E1_S04")


@pytest.mark.asyncio
async def test_a_repair_that_fixes_part_is_kept_and_the_rest_stays_open():
    cell = "QS-E1S04A:b2:2"
    repaired = _restore(_reply_of(cell), _reply_of("QS-E1S04A:control:1"), FLAGGED[cell][:1])
    record, _made = await _stage(cell, presence=True, repairs={2: repaired})
    presence = record["stateValidation"]["repairs"]["presence"]
    assert record["stateValidation"]["repairs"]["model"]["accepted"] is True
    assert (presence["status"], [(f["shot"], f["entity"]) for f in presence["open"]]) == (
        "review", [("S01_SH04", HAYUN), ("S01_SH05", TAEO)])


@pytest.mark.asyncio
async def test_a_repair_the_engine_s_verifier_refuses_stays_refused():
    """The presence violations name their shots, nothing more: a repair that changes the starting state is still
    refused by ``verify_repair`` (no engine finding authorizes it)."""
    cell = "QS-E1S04A:b2:1"
    repaired = _restore(_reply_of(cell), _reply_of("QS-E1S04A:control:1"), FLAGGED[cell])
    repaired["scene"]["entry"]["characters"][0]["posture"] = "sitting"
    record, _made = await _stage(cell, presence=True, repairs={2: repaired})
    model = record["stateValidation"]["repairs"]["model"]
    assert model["accepted"] is False and any("no violation authorizes it" in r for r in model["rejectedFor"])
    assert record["stateValidation"]["repairs"]["presence"]["status"] == "review"


@pytest.mark.asyncio
async def test_a_failed_repair_call_keeps_the_first_reply_and_the_check_open():
    record, _made = await _stage("QS-E1S04A:b1:1", presence=True, repairs={2: TimeoutError("slow")})
    assert record["repairError"] == "TimeoutError: slow" and record["repaired"] is True
    assert record["stateValidation"]["repairs"]["model"] == {"attempted": True, "accepted": False, "rejectedFor": None}
    assert record["stateValidation"]["repairs"]["presence"]["status"] == "review"


@pytest.mark.asyncio
async def test_presence_is_ignored_off_the_v4_path():
    data = FIXTURE["inputs"]["QS-E1S04A"]
    made = {}
    for presence in (False, True):
        calls = []

        async def call_pass(payload, scene_id, attempt, calls=calls):
            calls.append((attempt, copy.deepcopy(payload)))
            return _reply_of("QS-E1S04A:b2:1")

        out = await rc3_staging.stage_scenes(script={"scenes": [copy.deepcopy(data["scene"])]},
                                             direction={"shots": copy.deepcopy(data["shots"])}, assets=[], paragraphs=[],
                                             call_pass=call_pass, presence=presence)
        made[presence] = (calls, out)
    assert made[False] == made[True]


# --- the direction job ---------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_job_passes_presence_only_with_the_rules_on_the_v4_path(env, monkeypatch):  # noqa: F811
    for prompt, v4, wanted in ((False, True, None), (True, False, None), (True, True, True)):
        with monkeypatch.context() as patch:
            job = _arrange(env, patch, prompt=prompt, v4=v4)
            before = copy.deepcopy(env.runs.doc)
            await job.run()
            assert job.stage_kwargs[0].get("presence") is wanted and ("presence" in job.stage_kwargs[0]) is bool(wanted)
            env.runs.doc.clear()
            env.runs.doc.update(before)


# --- activation conditions in the tracked files a person turning the switch on reads --------------------------------------


def test_the_activation_conditions_are_stated_where_the_switch_is_set_registered_and_registered_for_activation():
    backend = APP.parent
    config_text = (APP / "config.py").read_text(encoding="utf-8")
    field = config_text.index("    rc3_blocking_prompt_enabled: bool = False")
    assert "AC-SC2C-1" in config_text[field - 1600:field] and "SC-2c" in config_text[field - 1600:field]
    registry = (backend / "tests" / "contracts" / "switch_matrix" / "registry.py").read_text(encoding="utf-8")
    line = registry.index('S("rc3_blocking_prompt_enabled"')
    assert "AC-SC2C-1" in registry[line - 700:line]
    register = (backend.parent / "intent" / "rc3-step3-foundation" / "activation-register.md").read_text(encoding="utf-8")
    assert "## SC-2c: the presence guarantee (`rc3_blocking_prompt_enabled`)" in register
    for ac in ("AC-SC2C-1", "AC-SC2C-2", "AC-SC2C-3", "AC-SC2C-4", "AC-SC2C-5"):
        assert f"| {ac} |" in register
    module = (APP / "core" / "rc3_presence.py").read_text(encoding="utf-8")
    assert "AC-SC2C-1" in module


# --- SC2C-R-L12: _engine_shots and the event-list rule's edges (mutants Y03, Y06, Y07, Y10) ---------------------------


def test_sc2c_r_l12_engine_shots_counts_what_the_verifier_accepts_on_the_engine_s_violations_alone():
    """Y06 / Y07: the brief's own shots, plus every shot the verifier (asked with the brief and its findings) does not
    report as changed without a name; a presence violation never adds one."""
    asked = []

    def verify_repair(first, second, sent, room, beats, *, findings, paragraphs, inherited, entity_names):
        asked.append((sent, findings))
        return {"ok": False, "reasons": ["SH3 changed but neither it nor its entities were named"]}

    fake = SimpleNamespace(verify_repair=verify_repair, initial_state_prop_ids=lambda state: set())
    repaired = _reply(_shot("SH1", [A]), _shot("SH2", [A]), _shot("SH3", [A]))
    brief = [{"code": "PHYSICAL_WITHOUT_EVIDENCE", "shot_id": None}, {"code": "X", "shot_id": "SH1"}]
    findings = [{"rule": "PHYSICAL_WITHOUT_EVIDENCE", "entity": A, "shot": None}]
    got = rc3_staging._engine_shots(FIRST, repaired, brief, {}, {"beats": []}, findings,
                                    {"source": [], "initial_state": {}}, fake, None)
    assert got == {"SH1", "SH2"}
    assert asked == [(brief, findings)]
    assert rc3_staging._engine_shots(FIRST, repaired, [], {}, {"beats": []}, findings, {"initial_state": {}}, fake,
                                     None) == set()


def test_sc2c_r_l12_y03_a_field_outside_the_event_identity_changing_is_no_event_change():
    def louder(shot):
        shot["events"][0]["salience"] = "high"
    assert _presence_only(louder) == []


def test_sc2c_r_l12_y10_a_reaction_beat_actor_reacting_to_a_system_event_is_refused():
    assert _reaction_shots([{"verb": "set_condition", "actor": "system"}], [], "SH1#0") == [
        "SH2: C_B was put back reacting to someone else's event, not acting"]
