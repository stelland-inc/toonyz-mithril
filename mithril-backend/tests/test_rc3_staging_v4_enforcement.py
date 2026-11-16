"""RC4 SA-P4 P4-E E3c: the v4 staging loop under the direction's enforcement stages (owner decisions C-9, C-10, PE-2;
acceptance C-AC6 and C-AC9 at the staging level).

``V4Staging.enforcement`` holds the stages of the job's snapshot. Each reply and each verified repair is evaluated through
``rc3_continuity_calibration.enforce``: with no rule at S1 the engine runs once per evaluation and every output is what
it was; with one, a demoted value is the next scene's verified input, and the repair brief is the enforced result's.
Offline and $0: every staging call is a fake."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import os
import subprocess
import sys

import pytest

from app.core import rc3_continuity_calibration as cal
from app.core import rc3_staging
from app.core import rc3_state_review as rs
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, char, ev, graph, shot
from tests.test_rc3_continuity_calibration import BACKEND
from tests.test_rc3_staging_v4_chain import ROOMS, Calls, _after, _direction, _script

S1, S2 = cal.S1, cal.S2
NO_S1 = (None, {}, {"CT07": S2}, {"CT23": S1})  # the REF scenes have no CT23 item: nothing to demote


def canon(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


@pytest.fixture
def evaluations(monkeypatch):
    """Every call of the engine's evaluate_scene (one engine pass each)."""
    calls = []
    real = v2.evaluate_scene

    def counted(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(v2, "evaluate_scene", counted)
    return calls


def sitting_s03():
    """REF S03 with the host staged sitting: a posture departure (ENTRY_DEPARTURE, CT07) counting toward CT07."""
    g = s.ref_s03()
    for c in g["scene"]["entry"]["characters"]:
        if c["entity_id"] == HOST:
            c["posture"] = "sitting"
    return g


def s04():
    return graph("S04_X", [], [shot("SH040")])


async def _stage(replies, graphs, *scenes, enforcement=None):
    calls = Calls(copy.deepcopy(replies))
    v4 = rc3_staging.V4Staging(rooms=copy.deepcopy(ROOMS), **({} if enforcement is None else {"enforcement": enforcement}))
    out = await rc3_staging.stage_scenes(script=_script(*scenes), direction=_direction(**graphs), assets=[], paragraphs=[],
                                         call_pass=calls, with_time=True, timelines=None, v4=v4)
    return out, calls


def ref(enforcement=None):
    replies = {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [s.ref_s03()]}
    return asyncio.run(_stage(replies, {"S02_MEETING": s.ref_s02(), "S03_WARNING": s.ref_s03()}, "S02_MEETING",
                              "S03_WARNING", enforcement=enforcement))


def sitting(enforcement=None):
    replies = {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [sitting_s03(), sitting_s03()], "S04_X": [s04(), s04()]}
    graphs = {"S02_MEETING": s.ref_s02(), "S03_WARNING": sitting_s03(), "S04_X": s04()}
    return asyncio.run(_stage(replies, graphs, "S02_MEETING", "S03_WARNING", _after("S04_X"), enforcement=enforcement))


def _host(payload):
    return next(c for c in payload["initial_state"]["characters"] if c["entity_id"] == HOST)


# --- C-AC9: no rule at S1, nothing changes and the engine runs once per evaluation ------------------------------------


def test_the_default_carries_no_stages():
    assert rc3_staging.V4Staging().enforcement == {}


def test_with_no_rule_at_s1_staging_is_byte_identical_and_makes_no_extra_engine_pass(evaluations):
    outputs = []
    for enforcement in NO_S1:
        evaluations.clear()
        graphs, calls = ref(enforcement)
        outputs.append((canon(graphs), canon(calls.made)))
        assert len(evaluations) == 2  # one pass per scene: S02, S03; no repair is asked
    assert len(set(outputs)) == 1


# --- C-AC6 (PE-2): a demoted value is the next scene's verified input --------------------------------------------------


def test_a_rule_at_s1_is_demoted_in_the_loop_and_the_next_scene_is_staged_on_the_demoted_exit(evaluations):
    plain, plain_calls = sitting()
    passes = len(evaluations)
    evaluations.clear()
    demoted, calls = sitting({"CT07": S1})
    # S03 alone has something to demote, at both of its evaluations (the reply and the verified repair the departure
    # still asks for, C-10): exactly one more pass at each.
    assert len(evaluations) == passes + 2 and plain_calls.attempts() == calls.attempts()
    item = next(i for i in demoted["S03_WARNING"]["stateValidation"]["reviewItems"] if i["attribute"] == "posture")
    assert item["demoted"]["rules"] == ["CT07"] and not item["open"]
    entry = demoted["S03_WARNING"]["graph"]["stamp"]["reader"]["entry"]
    assert entry["characters"][HOST]["posture"] == "sitting"
    assert entry["prov"][f"c:{HOST}:posture"]["provenance"] == "demoted"
    assert _host(calls.payload("S04_X"))["posture"] == "sitting"  # staging's value, verified, carried on
    assert _host(plain_calls.payload("S04_X"))["posture"] != "sitting"  # without the rule: the inherited one
    assert calls.payload("S03_WARNING") == plain_calls.payload("S03_WARNING")  # nothing before the demotion changes


def test_the_records_staged_under_the_stages_are_what_replay_gives_under_them():
    graphs, _calls = sitting({"CT07": S1})
    script = _script("S02_MEETING", "S03_WARNING", _after("S04_X"))
    chain = rs.state_chain(script, graphs)
    beats = rs.script_beats(script)
    assert rs.self_check(graphs, chain, beats, {"CT07": S1}) == []
    assert rs.self_check(graphs, chain, beats) == ["S03_WARNING", "S04_X"]  # staged under a snapshot: replay needs it


# --- C-10: the repair brief is the enforced result's ----------------------------------------------------------------


def _door_scenes():
    """S02 leaves the door open; S03 is staged with it closed at entry (an opening departure) and closes it again (a
    sourced close). Demoting the departure closes the door at entry, so the close finds it closed: ALREADY_CLOSED."""
    first = graph("S02_MEETING", [char(HOST, "z_door")], [shot("S1_SH1")],
                  openings=[{"opening_id": "obj_door", "state": "open"}])
    second = graph("S03_WARNING", [char(HOST, "z_door")],
                   [shot("S2_SH1", [ev("close", HOST, target="obj_door", refs=["P0074"])])],
                   openings=[{"opening_id": "obj_door", "state": "closed"}])
    return first, second


def _repair_codes(enforcement):
    first, second = _door_scenes()
    replies = {"S02_MEETING": [first], "S03_WARNING": [second, copy.deepcopy(second)]}
    _graphs, calls = asyncio.run(_stage(replies, {"S02_MEETING": first, "S03_WARNING": second}, "S02_MEETING",
                                        "S03_WARNING", enforcement=enforcement))
    return sorted({v["code"] for v in calls.payload("S03_WARNING", 2)["violations"]})


def test_the_repair_brief_is_the_enforced_result_s():
    assert "ENTRY_DEPARTURE" in _repair_codes(None) and "ALREADY_CLOSED" not in _repair_codes(None)
    assert "ALREADY_CLOSED" in _repair_codes({"ENTRY_DEPARTURE": S1})  # what the stored, demoted record shows
    assert _repair_codes({"ENTRY_DEPARTURE": S2}) == _repair_codes(None)


# --- independence from the hash seed -----------------------------------------------------------------------------------


def _digest():
    graphs, calls = sitting({"CT07": S1})
    return hashlib.sha256(canon([graphs, calls.made]).encode()).hexdigest()


def test_enforced_staging_does_not_depend_on_the_hash_seed():
    here = _digest()
    code = "from tests.test_rc3_staging_v4_enforcement import _digest; print(_digest())"
    for seed in ("0", "1", "4242"):
        done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True,
                              env={**os.environ, "PYTHONHASHSEED": seed}, timeout=300)
        assert done.returncode == 0, done.stderr[-2000:]
        assert done.stdout.strip().splitlines()[-1] == here, seed
