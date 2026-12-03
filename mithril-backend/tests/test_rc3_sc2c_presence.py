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
import json
from pathlib import Path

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


def _pairs(checked):
    return [(f["shot"], f["entity"], f["reason"], tuple(f["missing"])) for f in checked["findings"]]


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
    found = pr.check(TRIO, [_dir("SH1", "B1"), _dir("SH2", "B4")], _reply(_shot("SH1", [A]), _shot("SH2", [C])),
                     _result(EVERYONE, EVERYONE))
    assert found["findings"] == []


def test_where_two_people_act_everyone_else_there_witnesses():
    found = pr.check(TRIO, [_dir("SH1", "B2")], _reply(_shot("SH1", [A, B])), _result(EVERYONE))
    assert [(f["shot"], f["entity"], f["reason"], f["actors"]) for f in found["findings"]] == [("SH1", C, "witness", [A, B])]
    two_beats = pr.check(TRIO, [_dir("SH1", "B3", "B4")], _reply(_shot("SH1", [A, C])), _result(EVERYONE))
    assert _pairs(two_beats) == [("SH1", B, "witness", ("in_frame", "performance"))]


@pytest.mark.parametrize("start,end,required", [
    (True, True, True), (False, True, True), (True, False, True), (False, False, False)])
def test_a_witness_is_required_only_when_the_walk_has_them_there_at_the_shot_s_start_or_end(start, end, required):
    """Arriving in the shot or leaving in it counts as there; away the whole shot does not (the engine never asks for
    someone the story has away)."""
    def state(present):
        return _state(A, B, *([C] if present else []), absent=() if present else (C,))

    shots = [_dir("SH1", "B2"), _dir("SH2", "B1")]
    reply = _reply(_shot("SH1", [A, B]), _shot("SH2", [A]))
    found = pr.check(TRIO, shots, reply, _result(state(start), state(end)))
    assert [(f["shot"], f["entity"]) for f in found["findings"]] == ([("SH1", C)] if required else [])
    last = pr.check(TRIO, [_dir("SH1", "B2")], _reply(_shot("SH1", [A, B])), _result(state(start), exit_state=state(end)))
    assert bool(last["findings"]) is required  # the last shot's end is the scene's exit


def test_only_character_ids_of_the_beats_are_the_cast():
    scene = _scene(_beat("B1", "action", A, "I_PHONE", "L_ROOM", 7, "C_" + "X" * 70), _beat("B2", "action", B))
    assert pr.cast_of(scene) == [A, B]
    found = pr.check(scene, [_dir("SH1", "B1")], _reply(_shot("SH1", [])), _result(_state(A, B)))
    assert [f["entity"] for f in found["findings"]] == [A]


def test_the_reply_s_own_cast_salience_and_text_are_never_read():
    """Only in_frame and performances of the reply are read: who is there for a witness comes from the walk, never
    from the reply's events, salience or words."""
    reply = _reply(_shot("SH1", [A, B]))
    reply["scene"]["shots"][0].update({"events": [{"verb": "injure", "actor": A, "salience": "low"}],
                                       "composition": "close on A and B alone"})
    loud = copy.deepcopy(reply)
    loud["scene"]["shots"][0]["events"][0]["salience"] = "high"
    assert pr.check(TRIO, [_dir("SH1", "B2")], reply, _result(EVERYONE)) == \
        pr.check(TRIO, [_dir("SH1", "B2")], loud, _result(EVERYONE))


def test_a_reply_without_performances_is_held_to_in_frame_only():
    reply = _reply({"shot_id": "SH1", "in_frame": [{"entity_id": A}]})
    assert pr.check(TRIO, [_dir("SH1", "B2")], reply, _result(EVERYONE))["findings"] == [
        {"shot": "SH1", "entity": B, "reason": "acts", "missing": ["in_frame"], "actors": []},
        {"shot": "SH1", "entity": C, "reason": "witness", "missing": ["in_frame"], "actors": [A, B]}]
    assert pr.kept_pairs(reply) == {("SH1", A)}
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


def test_findings_are_ordered_by_shot_then_actors_then_witnesses_in_cast_order():
    shots = [_dir("SH2", "B2"), _dir("SH1", "B3", "B4")]
    reply = _reply(_shot("SH1", []), _shot("SH2", []))
    found = pr.check(TRIO, shots, reply, _result(EVERYONE, EVERYONE))
    assert [(f["shot"], f["entity"], f["reason"]) for f in found["findings"]] == [
        ("SH2", A, "acts"), ("SH2", B, "acts"), ("SH2", C, "witness"),
        ("SH1", A, "acts"), ("SH1", C, "acts"), ("SH1", B, "witness")]


def test_violations_are_ids_and_fixed_words_only_and_capped():
    found = pr.check(TRIO, [_dir("SH1", "B2")], _reply(_shot("SH1", [A], [])), _result(EVERYONE))
    sent = pr.violations(found)
    assert [(v["level"], v["code"], v["shot_id"]) for v in sent] == [("error", pr.CODE, "SH1")] * 3
    assert sent[0]["message"] == (
        "C_A acts in an action or reaction beat of this shot, but the reply leaves C_A out of performances of SH1. Put "
        "C_A in in_frame of SH1 with a performance (seen from behind, at the side or in part when the face is not in "
        "faces_seen); change nothing else.")
    assert sent[2]["message"].startswith("C_C is present and witnesses what C_A and C_B do in this shot, but the reply "
                                         "leaves C_C out of in_frame and performances of SH1.")
    assert not any("TEXT-" in v["message"] for v in sent)
    big = {"findings": [{"shot": f"SH{i}", "entity": A, "reason": "acts", "missing": ["in_frame"], "actors": []}
                        for i in range(20)]}
    assert len(pr.violations(big)) == pr.MAX_SENT and pr.violations(None) == []
    assert max(len(v["message"]) for v in pr.violations({"findings": [
        {"shot": "S" * 64, "entity": "C_" + "Y" * 62, "reason": "witness", "missing": ["in_frame", "performance"],
         "actors": ["C_" + "Z" * 62] * 5}]})) < 800


def test_lost_names_only_a_required_person_the_first_reply_had_in_the_shot():
    first = _reply(_shot("SH1", [A, B, C]), _shot("SH2", [A], []))
    after = {"findings": [{"shot": "SH1", "entity": C, "reason": "witness", "missing": ["in_frame"], "actors": [A, B]},
                          {"shot": "SH2", "entity": A, "reason": "acts", "missing": ["performance"], "actors": []}]}
    assert pr.lost(first, after) == ["SH1: the repair took C_C out of in_frame or performances (presence check, SC-2c)"]
    assert pr.lost(first, None) == []


def test_record_statuses():
    one = {"skipped": None, "findings": [{"shot": "SH1", "entity": A, "reason": "acts", "missing": ["in_frame"],
                                          "actors": []}]}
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


# --- the stored QA-S1 replies of P1 and V3, through the real v4 staging pass ----------------------------------------------


def _reply_of(cell):
    return copy.deepcopy(next(r["reply"] for r in FIXTURE["replies"] if r["cell"] == cell))


async def _stage(cell, *, presence, repairs=None, kwarg=True):
    name = cell.split(":")[0]
    data = FIXTURE["inputs"][name]
    made = []

    async def call_pass(payload, scene_id, attempt):
        made.append((attempt, copy.deepcopy(payload)))
        if attempt == 1:
            return _reply_of(cell)
        value = (repairs or {}).get(attempt) or RuntimeError("no repair reply")
        if isinstance(value, Exception):
            raise value
        return copy.deepcopy(value)

    extra = {"presence": presence} if kwarg else {}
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
    """A repair as a model would write it: the first reply with each (shot, person) put back, their in_frame entry and
    performance as another stored reply of the same input wrote them (control rep 1, which kept everyone)."""
    out = copy.deepcopy(first)
    shots = {x["shot_id"]: x for x in out["scene"]["shots"]}
    given = {x["shot_id"]: x for x in donor["scene"]["shots"]}
    for shot_id, who in pairs:
        shots[shot_id]["in_frame"].append(next(x for x in given[shot_id]["in_frame"] if x["entity_id"] == who))
        shots[shot_id]["performances"].append(copy.deepcopy(next(
            {**p, "reacts_to": None} for p in given[shot_id]["performances"] if p["entity_id"] == who)))
    return out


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
    reason = "S01_SH03: the repair took C_HAYUN out of in_frame or performances (presence check, SC-2c)"
    model, presence = record["stateValidation"]["repairs"]["model"], record["stateValidation"]["repairs"]["presence"]
    assert (model["accepted"], model["rejectedFor"]) == (False, [reason])
    assert (presence["status"], presence["openTotal"]) == ("review", 3)  # the first reply is kept
    assert [x["entity_id"] for x in next(s_ for s_ in sg._scene(record["graph"])["shots"]
                                          if s_["shot_id"] == "S01_SH03")["in_frame"]] == [TAEO, HAYUN]
    rejected = [f for f in record["stateValidation"]["findings"] if f["rule"] == rc3_state_review.REPAIR_RULE]
    assert [(f["message"], f["level"], f["scene"], f["shot"]) for f in rejected] == [(reason, "integrity", "E1_S04", None)]
    # D-5: the stored rejected repair is what replay re-appends (its findings and violations match rejectedFor).
    fresh = copy.deepcopy(record)
    fresh["stateValidation"]["findings"] = [f for f in fresh["stateValidation"]["findings"]
                                            if f["rule"] != rc3_state_review.REPAIR_RULE]
    fresh["violations"] = [v for v in fresh["violations"] if v["code"] != rc3_state_review.REPAIR_RULE]
    rc3_state_review._carry_rejected_repair(fresh, record, "E1_S04")
    assert fresh["stateValidation"]["findings"] == record["stateValidation"]["findings"]
    assert fresh["stateValidation"]["repairs"] == record["stateValidation"]["repairs"]


@pytest.mark.asyncio
async def test_the_presence_violations_name_their_shots_for_the_verifier():
    """A witness put back may also turn to what happens (a sourced event in the named shot): ``verify_repair`` is given
    the presence violations with the engine's, so their shots are named; an unnamed shot still may not change."""
    cell = "QS-E1S04A:b2:1"
    repaired = _restore(_reply_of(cell), _reply_of("QS-E1S04A:control:1"), FLAGGED[cell])
    sh3 = next(x for x in repaired["scene"]["shots"] if x["shot_id"] == "S01_SH03")
    sh3["events"].append({**copy.deepcopy(sh3["events"][0]), "verb": "turn", "actor": DOGYEOM, "target": TAEO,
                          "salience": "mid"})
    record, _made = await _stage(cell, presence=True, repairs={2: repaired})
    assert record["stateValidation"]["repairs"]["model"]["accepted"] is True
    unnamed = copy.deepcopy(repaired)
    sh1 = next(x for x in unnamed["scene"]["shots"] if x["shot_id"] == "S01_SH01")
    sh1["events"].append({**copy.deepcopy(sh3["events"][-1]), "actor": HAYUN, "target": TAEO})
    record, _made = await _stage(cell, presence=True, repairs={2: unnamed})
    assert record["stateValidation"]["repairs"]["model"]["rejectedFor"] == [
        "S01_SH01 changed but neither it nor its entities were named"]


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
