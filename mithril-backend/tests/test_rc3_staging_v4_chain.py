"""RC4 SA-P4 P4-C-7a: the opt-in v4 path of ``rc3_staging.stage_scenes`` (``v4=V4Staging(...)``).

Owner decisions: Q17 B (repair only open integrity findings a reply could fix; never ROOM_UNAVAILABLE, ENGINE_ERROR,
SIDE_CHANGE or PERMANENT_WITHOUT_EVIDENCE), Q9 A (a failed staging call carries the inherited verified state through),
C7a-3 (stored violations are the engine's; the v1 non-walk checks wait for a v2 ``check`` reader), C7a-4 (a keyword
option, off by default, never combined with the v1 constrained option), C7a-5 (the engine loads only inside the v4
branch), C7a-6 (no opening before P4-C-7c), C7a-7 (room-unavailability and facts inputs, safe by default) and option A
for a rejected repair: the first reply's evaluation stands and ``REPAIR_UNSUPPORTED_CHANGE`` is appended to its
findings and violations with no review item (a deviation from the P4 plan's review item; the engine cannot attach one
from outside its evaluation). Offline and $0: every staging call is a fake."""

import copy
import json
import os
import subprocess
import sys
import textwrap

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_staging
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests import rc4_repair_cases as cases
from tests.rc4_e1_support import HOST, ev, graph, shot
from tests.test_rc3_staging_v4 import _dry_run
from tests.test_rc3_state_v2_initial_state import _echo

ROOMS = s.load("bible_rooms.json")
SCENES = {x["scene_id"]: x for x in s.load("script_scenes.json")}
PLACE = "L_HOST_STUDIO_APARTMENT"
ALL = {"release": "all", "characters": [], "objects": []}
NOT_TRIED = {"model": {"attempted": False, "accepted": None, "rejectedFor": None}}


def _after(scene_id: str, time_context: str = "직후") -> dict:
    """A script scene in the host's flat after S03: continuous (``직후``, release none) or the next morning
    (positions)."""
    return {"scene_id": scene_id, "location_ref": PLACE, "time_context": time_context, "beats": []}


def _script(*scenes) -> dict:
    return {"scenes": [SCENES[x] if isinstance(x, str) else x for x in scenes]}


def _direction(**graphs) -> dict:
    return {"shots": [{**x, "scene_id": sid} for sid, g in graphs.items() for x in sg._scene(g)["shots"]]}


class Calls:
    """A fake staging call: ``replies[scene_id][attempt - 1]`` is a reply, an exception to raise, or a function of the
    payload. Records every call and its payload."""

    def __init__(self, replies):
        self.replies = replies
        self.made = []

    async def __call__(self, payload, scene_id, attempt):
        self.made.append((scene_id, attempt, copy.deepcopy(payload)))
        value = self.replies[scene_id][attempt - 1]
        if isinstance(value, Exception):
            raise value
        return copy.deepcopy(value(payload) if callable(value) else value)

    def attempts(self):
        return [(scene_id, attempt) for scene_id, attempt, _ in self.made]

    def payload(self, scene_id, attempt=1):
        return next(p for sid, a, p in self.made if (sid, a) == (scene_id, attempt))


async def _stage(script, direction, calls, timelines=None, **v4):
    return await rc3_staging.stage_scenes(script=script, direction=direction, assets=[], paragraphs=[], call_pass=calls,
                                          with_time=True, timelines=timelines,
                                          v4=rc3_staging.V4Staging(rooms=ROOMS, **v4))


def _ref():
    return s.ref_episode()["scenes"]


def _s02_camera():
    return s.ref_s02()["scene"]["shots"][-1]["camera"]


def _bad_s03():
    """REF S03 with one unmapped move in SH010: an open integrity finding a reply can fix (ZONE_UNMAPPED)."""
    bad = s.ref_s03()
    bad["scene"]["shots"][0]["events"].append(ev("move", HOST, to="z_nowhere", refs=["P0074"]))
    return bad


def _first(reply):
    """What the v4 path evaluates for S03 after the REF S02: its own scene input, inheriting the verified S02 exit."""
    return v2.evaluate_scene({"sceneId": "S03_WARNING", "room": s.room(), "beats": SCENES["S03_WARNING"]["beats"],
                              "release": "none", "decisionContinuous": True, "graph": reply},
                             _ref()[0]["effectiveExit"], previous_camera=_s02_camera())


def _brief(result):
    return [v for v in result["violations"] if v["level"] == "error" and v["code"] in v2.INTEGRITY
            and v["code"] not in rc3_staging.V4_NOT_REPAIRED]


# --- the chain: verified evaluation, stamping, chaining on the verified exit ------------------------------------------


@pytest.mark.asyncio
async def test_the_ref_episode_through_the_v4_path_is_the_engine_s_own_chain():
    calls = Calls({"S02_MEETING": [s.ref_s02()], "S03_WARNING": [s.ref_s03()]})
    graphs = await _stage(_script("S02_MEETING", "S03_WARNING"),
                          _direction(S02_MEETING=s.ref_s02(), S03_WARNING=s.ref_s03()), calls)
    # AC-12 / G-2: the engine accepts both replies, so no repair call, although the v1 check would have asked for one.
    assert calls.attempts() == [("S02_MEETING", 1), ("S03_WARNING", 1)]
    assert sg.errors(sg.check(s.ref_s03(), [x["shot_id"] for x in s.ref_s03()["scene"]["shots"]], []))
    for (sid, reply), expected in zip((("S02_MEETING", s.ref_s02()), ("S03_WARNING", s.ref_s03())), _ref()):
        record = graphs[sid]
        assert record["graph"] == v2.stamp(reply, expected["reader"]) and sg._stamped(record["graph"])
        assert (record["stateModel"], record["doorModel"]) == ("rc4.1", "v2")
        assert record["stateValidation"] == {**{k: expected[k] for k in ("status", "findings", "departures",
                                                                          "reviewItems", "effectiveExit", "answers")},
                                             "repairs": NOT_TRIED}
        assert record["violations"] == expected["violations"]  # the engine's only (C7a-3)
        assert record["repaired"] is False and record["error"] is None and "repairError" not in record
    payload = calls.payload("S03_WARNING")
    assert payload["initial_state"] == v2.initial_state_v2(_ref()[0]["effectiveExit"], "none", s.bible_room())
    assert payload["room_context"] == v2.room_context_v2(s.bible_room()) and "previous_state" not in payload
    assert calls.payload("S02_MEETING")["initial_state"] == ALL
    assert graphs["S03_WARNING"]["graph"]["stamp"]["reader"]["previousCamera"] == _s02_camera()


@pytest.mark.asyncio
async def test_no_v1_state_function_runs_on_the_v4_path(monkeypatch):
    called = []
    for name in ("walk", "apply_event", "check", "end_state", "initial_state", "errors", "compile_staging"):
        real = getattr(sg, name)
        monkeypatch.setattr(sg, name, lambda *a, _n=name, _r=real, **k: called.append(_n) or _r(*a, **k))
    calls = Calls({"S02_MEETING": [s.ref_s02()], "S03_WARNING": [_bad_s03(), s.ref_s03()]})
    await _stage(_script("S02_MEETING", "S03_WARNING"), _direction(S02_MEETING=s.ref_s02(), S03_WARNING=s.ref_s03()),
                 calls)
    assert calls.attempts() == [("S02_MEETING", 1), ("S03_WARNING", 1), ("S03_WARNING", 2)]
    assert called == []


@pytest.mark.asyncio
async def test_the_stored_stagings_chain_exactly_as_the_offline_dry_run():
    """Every payload equals the P4-A dry run's, which chains on the verified exit (``KNOWN_INITIAL_STATE_LEAKS`` is
    empty there); a repair, when asked, returns the same reply."""
    expected = {(label, sid): payload for label, sid, payload in _dry_run(s.FIX)}
    checked = 0
    for label, staging in s.load("stored_stagings.json").items():
        replies = {sid: e["graph"] for sid, e in staging.items() if (e or {}).get("graph")}
        if not replies:
            continue
        calls = Calls({sid: [g, g] for sid, g in replies.items()})
        graphs = await _stage(_script(*SCENES), _direction(**replies), calls)
        for sid in replies:
            assert calls.payload(sid) == expected[(label, sid)], (label, sid)
            assert sg._stamped(graphs[sid]["graph"])
            checked += 1
    assert checked == 12


@pytest.mark.asyncio
async def test_staging_s_own_claim_never_reaches_the_next_payload_m01_m13():
    """The fifth stored staging's S02 claims a corridor zone; the next payload carries the verified exit instead."""
    staging = s.load("stored_stagings.json")["stored_e"]
    replies = {sid: e["graph"] for sid, e in staging.items()}
    assert "corridor" in json.dumps(sg.end_state(replies["S02_MEETING"])).lower()  # what the v1 chain handed on
    calls = Calls({sid: [g, g] for sid, g in replies.items()})
    await _stage(_script(*SCENES), _direction(**replies), calls)
    assert "corridor" not in json.dumps(calls.payload("S03_WARNING")["initial_state"], ensure_ascii=False).lower()


# --- repair: Q17 B, verified, rejected (option A) and failed ----------------------------------------------------------


@pytest.mark.asyncio
async def test_a_verified_repair_is_evaluated_kept_and_stamped():
    bad = _bad_s03()
    calls = Calls({"S02_MEETING": [s.ref_s02()], "S03_WARNING": [bad, s.ref_s03()]})
    graphs = await _stage(_script("S02_MEETING", "S03_WARNING"),
                          _direction(S02_MEETING=s.ref_s02(), S03_WARNING=s.ref_s03()), calls)
    assert calls.attempts() == [("S02_MEETING", 1), ("S03_WARNING", 1), ("S03_WARNING", 2)]
    retry, first = calls.payload("S03_WARNING", 2), calls.payload("S03_WARNING", 1)
    assert retry["previous_reply"] == bad and retry["violations"] == _brief(_first(bad))
    assert {v["code"] for v in retry["violations"]} == {"ZONE_UNMAPPED"}
    assert {k: v for k, v in retry.items() if k not in ("previous_reply", "violations")} == first
    record, expected = graphs["S03_WARNING"], _ref()[1]
    assert record["graph"] == v2.stamp(s.ref_s03(), expected["reader"])  # the repaired reply, evaluated and stamped
    assert record["stateValidation"]["status"] == "accepted"
    assert record["stateValidation"]["effectiveExit"] == expected["effectiveExit"]
    assert record["stateValidation"]["repairs"] == {"model": {"attempted": True, "accepted": True, "rejectedFor": None}}
    assert record["repaired"] is True and "repairError" not in record


def _unasked():
    """A repair that fixes the unmapped move but also puts the host's bag down in SH011: a sourced change the engine
    would apply, but no violation named the bag, so the verifier rejects it."""
    out = s.ref_s03()
    out["scene"]["shots"][1]["events"].insert(0, ev("put_down", HOST, target="p_host_bag", refs=["P0084"]))
    return out


def _s04():
    return graph("S04_AFTER", [], [shot("SH040")])


@pytest.mark.asyncio
async def test_a_rejected_repair_is_discarded_and_recorded_as_a_finding_only():
    bad, unasked = _bad_s03(), _unasked()
    calls = Calls({"S02_MEETING": [s.ref_s02()], "S03_WARNING": [bad, unasked], "S04_AFTER": [_s04(), _s04()]})
    graphs = await _stage(_script("S02_MEETING", "S03_WARNING", _after("S04_AFTER")),
                          _direction(S02_MEETING=s.ref_s02(), S03_WARNING=s.ref_s03(),
                                     S04_AFTER=graph("S04_AFTER", [], [shot("SH040")])), calls)
    first = _first(bad)
    verdict = v2.verify_repair(bad, unasked, _brief(first), s.room(), SCENES["S03_WARNING"]["beats"])
    assert not verdict["ok"] and verdict["findings"] and verdict["reasons"]
    assert calls.attempts()[:3] == [("S02_MEETING", 1), ("S03_WARNING", 1), ("S03_WARNING", 2)]
    record = graphs["S03_WARNING"]
    assert record["graph"] == v2.stamp(bad, first["reader"])  # the first reply is kept; the rejected one discarded
    validation = record["stateValidation"]
    assert validation["status"] == "review" and validation["reviewItems"] == first["reviewItems"]
    assert validation["departures"] == first["departures"] and validation["effectiveExit"] == first["effectiveExit"]
    assert validation["findings"] == [*first["findings"], *verdict["findings"]]
    assert {f["rule"] for f in verdict["findings"]} == {"REPAIR_UNSUPPORTED_CHANGE"}
    # Option A: no review item of its own (a deviation from the P4 plan's review item, recorded in stage_scenes).
    assert not any("REPAIR_UNSUPPORTED_CHANGE" in item["rules"] for item in validation["reviewItems"])
    appended = [{"level": "error", "code": "REPAIR_UNSUPPORTED_CHANGE", "shot_id": None, "message": r}
                for r in verdict["reasons"]]
    assert record["violations"] == [*first["violations"], *appended]
    assert validation["repairs"] == {"model": {"attempted": True, "accepted": False, "rejectedFor": verdict["reasons"]}}
    assert "state" not in validation["repairs"]
    # The rejected reply never reaches the verified state or the next payload.
    after = calls.payload("S04_AFTER")["initial_state"]
    assert after == v2.initial_state_v2(first["effectiveExit"], "none", s.bible_room())
    if_kept = v2.initial_state_v2(_first(unasked)["effectiveExit"], "none", s.bible_room())
    assert if_kept != after


@pytest.mark.asyncio
@pytest.mark.parametrize(("paragraphs", "accepted"), [(cases.PARAS, True), (cases.PARAS_NONE, False)])
async def test_a_run_5_shaped_repair_is_verified_on_its_brief_s_structure_and_the_request_is_unchanged_c2(paragraphs,
                                                                                                          accepted):
    """C2, U-8 (2026-11-18): the phone moved to the bed at the start, as run 5's S02 repair did. ``stage_scenes`` gives
    the verifier the brief's findings and the payload's paragraphs; the model still receives exactly the first payload,
    the previous reply and the brief, each violation with only its four keys."""
    first = cases.f_phone_nightstand()
    second = cases.fixed(cases.f_phone_nightstand, cases.phone_to_bed)
    calls = Calls({"S02_MEETING": [first, second]})
    graphs = await rc3_staging.stage_scenes(script=_script("S02_MEETING"), direction=_direction(S02_MEETING=s.ref_s02()),
                                            assets=[], paragraphs=paragraphs, call_pass=calls, with_time=True,
                                            v4=rc3_staging.V4Staging(rooms=ROOMS))
    assert calls.attempts() == [("S02_MEETING", 1), ("S02_MEETING", 2)]
    brief, _findings = cases.brief_of(first)
    assert calls.payload("S02_MEETING", 2) == {**calls.payload("S02_MEETING", 1), "previous_reply": first,
                                               "violations": brief}
    assert all(set(v) == {"level", "code", "shot_id", "message"} for v in brief)
    record = graphs["S02_MEETING"]
    repair = record["stateValidation"]["repairs"]["model"]
    if accepted:
        assert repair == {"attempted": True, "accepted": True, "rejectedFor": None}
        assert sg._scene(record["graph"])["entry"]["props"] == second["scene"]["entry"]["props"]
    else:
        assert repair["accepted"] is False and repair["rejectedFor"] == [
            f"entry {cases.PHONE} changed but no paragraph of this scene names it: stage it in a shot"]
        assert sg._scene(record["graph"])["entry"]["props"] == first["scene"]["entry"]["props"]


@pytest.mark.asyncio
async def test_findings_that_do_not_line_up_with_the_brief_are_never_passed_c2(monkeypatch):
    """C2: the verifier gets the brief's findings only when they are exactly the brief's (code, shot, message); any
    mismatch passes none, so no starting-state change can be authorized (fail closed)."""
    first = cases.f_phone_nightstand()
    second = cases.fixed(cases.f_phone_nightstand, cases.phone_to_bed)
    seen = []
    real_verify, real_evaluate = v2.verify_repair, v2.evaluate_scene

    def spy(*args, **kwargs):
        seen.append(kwargs.get("findings"))
        return real_verify(*args, **kwargs)

    def misaligned(scene, *args, **kwargs):
        result = real_evaluate(scene, *args, **kwargs)
        if sg._scene(scene["graph"])["entry"]["props"][0]["zone"] == "z_nightstand":
            result = copy.deepcopy(result)
            next(f for f in result["findings"] if f["level"] == "integrity")["message"] = "other words"
        return result

    monkeypatch.setattr(v2, "verify_repair", spy)
    monkeypatch.setattr(v2, "evaluate_scene", misaligned)
    graphs = await rc3_staging.stage_scenes(script=_script("S02_MEETING"), direction=_direction(S02_MEETING=s.ref_s02()),
                                            assets=[], paragraphs=cases.PARAS, call_pass=Calls({"S02_MEETING": [first, second]}),
                                            with_time=True, v4=rc3_staging.V4Staging(rooms=ROOMS))
    assert seen == [None]
    repair = graphs["S02_MEETING"]["stateValidation"]["repairs"]["model"]
    assert repair["accepted"] is False and repair["rejectedFor"] == [
        f"entry {cases.PHONE} zone changed but no violation authorizes it"]


@pytest.mark.asyncio
async def test_a_failed_repair_call_keeps_the_first_reply_s_evaluation():
    bad = _bad_s03()
    calls = Calls({"S02_MEETING": [s.ref_s02()], "S03_WARNING": [bad, RuntimeError("provider down")],
                   "S04_AFTER": [_s04(), _s04()]})
    graphs = await _stage(_script("S02_MEETING", "S03_WARNING", _after("S04_AFTER")),
                          _direction(S02_MEETING=s.ref_s02(), S03_WARNING=s.ref_s03(), S04_AFTER=_s04()), calls)
    first, record = _first(bad), graphs["S03_WARNING"]
    assert calls.attempts()[:3] == [("S02_MEETING", 1), ("S03_WARNING", 1), ("S03_WARNING", 2)]
    assert record["graph"] == v2.stamp(bad, first["reader"]) and record["repaired"] is True
    assert record["repairError"] == "RuntimeError: provider down"
    assert record["stateValidation"]["findings"] == first["findings"]  # nothing appended: nothing was verified
    assert record["stateValidation"]["status"] == "review" and record["violations"] == first["violations"]
    assert record["stateValidation"]["repairs"] == {"model": {"attempted": True, "accepted": False,
                                                              "rejectedFor": None}}
    assert calls.payload("S04_AFTER")["initial_state"] == v2.initial_state_v2(first["effectiveExit"], "none",
                                                                              s.bible_room())


@pytest.mark.parametrize(("violations", "sent"), [
    ([("ROOM_UNAVAILABLE", "error")], []),
    ([("ENGINE_ERROR", "error")], []),
    ([("SIDE_CHANGE", "error")], []),
    ([("PERMANENT_WITHOUT_EVIDENCE", "error")], []),
    ([("PHYSICAL_WITHOUT_EVIDENCE", "error")], ["PHYSICAL_WITHOUT_EVIDENCE"]),
    ([("ENTRY_DEPARTURE", "error")], ["ENTRY_DEPARTURE"]),
    ([("ZONE_UNMAPPED", "error")], ["ZONE_UNMAPPED"]),
    ([("CHANGE_WITHOUT_SOURCE", "error")], ["CHANGE_WITHOUT_SOURCE"]),
    ([("ENTRY_DEPARTURE", "warning")], []),
    ([("NOT_AN_INTEGRITY_RULE", "error")], []),
    ([("SIDE_CHANGE", "error"), ("ENTRY_DEPARTURE", "error"), ("PERMANENT_WITHOUT_EVIDENCE", "error")],
     ["ENTRY_DEPARTURE"]),
], ids=lambda x: "+".join(c if isinstance(c, str) else f"{c[0]}/{c[1]}" for c in x) or "none")
@pytest.mark.asyncio
async def test_the_repair_trigger_is_q17_option_b(monkeypatch, violations, sent):
    real = v2.evaluate_scene

    def evaluated(scene, inherited, **kwargs):
        out = real(scene, inherited, **kwargs)
        return {**out, "violations": [{"level": lvl, "code": c, "shot_id": None, "message": "m"}
                                      for c, lvl in violations]}

    monkeypatch.setattr(v2, "evaluate_scene", evaluated)
    calls = Calls({"S02_MEETING": [s.ref_s02(), s.ref_s02()]})
    graphs = await _stage(_script("S02_MEETING"), _direction(S02_MEETING=s.ref_s02()), calls)
    if not sent:
        assert calls.attempts() == [("S02_MEETING", 1)] and graphs["S02_MEETING"]["repaired"] is False
        return
    assert calls.attempts() == [("S02_MEETING", 1), ("S02_MEETING", 2)]
    assert [v["code"] for v in calls.payload("S02_MEETING", 2)["violations"]] == sent


@pytest.mark.asyncio
async def test_an_unreadable_room_is_room_unavailable_never_repaired_and_passed_through():
    calls = Calls({"S02_MEETING": [s.ref_s02()], "S03_WARNING": [s.ref_s03()]})
    graphs = await _stage(_script("S02_MEETING", "S03_WARNING"),
                          _direction(S02_MEETING=s.ref_s02(), S03_WARNING=s.ref_s03()), calls,
                          unavailable=frozenset({PLACE}))
    assert calls.attempts() == [("S02_MEETING", 1), ("S03_WARNING", 1)]
    for sid in ("S02_MEETING", "S03_WARNING"):
        validation = graphs[sid]["stateValidation"]
        assert validation["status"] == "review"
        assert [i["rules"] for i in validation["reviewItems"]] == [["ROOM_UNAVAILABLE"]]
        assert graphs[sid]["graph"]["stamp"]["reader"]["passthrough"] == "ROOM_UNAVAILABLE"
        assert validation["repairs"] == NOT_TRIED
    assert calls.payload("S03_WARNING")["initial_state"] == ALL  # nothing verified was inherited


@pytest.mark.asyncio
async def test_an_engine_error_is_never_repaired_and_passes_the_inherited_state_on():
    broken = s.ref_s03()
    broken["scene"]["entry"]["characters"] = "x"
    calls = Calls({"S02_MEETING": [s.ref_s02()], "S03_WARNING": [broken], "S04_AFTER": [_s04(), _s04()]})
    graphs = await _stage(_script("S02_MEETING", "S03_WARNING", _after("S04_AFTER")),
                          _direction(S02_MEETING=s.ref_s02(), S03_WARNING=s.ref_s03(), S04_AFTER=_s04()), calls)
    assert calls.attempts()[:3] == [("S02_MEETING", 1), ("S03_WARNING", 1), ("S04_AFTER", 1)]  # S03: no repair
    assert [f["rule"] for f in graphs["S03_WARNING"]["stateValidation"]["findings"]] == ["ENGINE_ERROR"]
    assert graphs["S03_WARNING"]["stateValidation"]["effectiveExit"] == _ref()[0]["effectiveExit"]
    assert calls.payload("S04_AFTER")["initial_state"] == v2.initial_state_v2(_ref()[0]["effectiveExit"], "none",
                                                                              s.bible_room())


def _scarred():
    out = s.ref_s02()
    for c in out["scene"]["entry"]["characters"]:
        if c["entity_id"] == HOST:
            c["conditions"] = [{"text": "a scar on the cheek", "kind": "permanent"}]
    return out


@pytest.mark.asyncio
async def test_a_permanent_condition_without_evidence_is_never_repaired_and_facts_reach_the_engine():
    calls = Calls({"S02_MEETING": [_scarred(), _scarred()]})
    graphs = await _stage(_script("S02_MEETING"), _direction(S02_MEETING=_scarred()), calls)
    assert calls.attempts() == [("S02_MEETING", 1)]  # Q17: only the owner or the ledger settles it
    assert [f["rule"] for f in graphs["S02_MEETING"]["stateValidation"]["findings"]] == ["PERMANENT_WITHOUT_EVIDENCE"]
    calls = Calls({"S02_MEETING": [_scarred()]})
    graphs = await _stage(_script("S02_MEETING"), _direction(S02_MEETING=_scarred()), calls,
                          facts={HOST: [{"text": "a scar on the cheek", "kind": "permanent"}]})
    assert graphs["S02_MEETING"]["stateValidation"]["findings"] == []
    assert graphs["S02_MEETING"]["stateValidation"]["status"] == "accepted"


# --- Q9, timelines, the echo property --------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_failed_staging_call_carries_the_inherited_verified_state_through_q9():
    calls = Calls({"S02_MEETING": [s.ref_s02()], "S03_WARNING": [RuntimeError("timeout")],
                   "S04_AFTER": [_s04(), _s04()]})
    graphs = await _stage(_script("S02_MEETING", "S03_WARNING", _after("S04_AFTER")),
                          _direction(S02_MEETING=s.ref_s02(), S03_WARNING=s.ref_s03(), S04_AFTER=_s04()), calls)
    assert calls.attempts()[:3] == [("S02_MEETING", 1), ("S03_WARNING", 1), ("S04_AFTER", 1)]  # S03: one call
    assert graphs["S03_WARNING"] == {"graph": None, "violations": [], "repaired": False,
                                     "error": "RuntimeError: timeout", "model": None}
    after = calls.payload("S04_AFTER")["initial_state"]
    # The chain is not cleared (v1 would start S04 released): S04 inherits S02's verified exit, released from S03.
    assert after == v2.initial_state_v2(_ref()[0]["effectiveExit"], "none", s.bible_room())
    assert after["release"] == "none" and after["characters"]
    assert graphs["S04_AFTER"]["graph"]["stamp"]["reader"]["previousCamera"] == _s02_camera()


@pytest.mark.asyncio
async def test_timeline_blocks_chain_as_today_and_main_resumes_on_its_verified_exit():
    dream = s.load("stored_stagings.json")["stored_a"]["S01_DREAM"]["graph"]
    timelines = {"S02_MEETING": {"timeline": "main"}, "S01_DREAM": {"timeline": "dream"},
                 "S03_WARNING": {"timeline": "main"}}
    calls = Calls({"S02_MEETING": [s.ref_s02()], "S01_DREAM": [dream, dream], "S03_WARNING": [s.ref_s03()]})
    graphs = await _stage(_script("S02_MEETING", "S01_DREAM", "S03_WARNING"),
                          _direction(S02_MEETING=s.ref_s02(), S01_DREAM=dream, S03_WARNING=s.ref_s03()), calls,
                          timelines=timelines)
    assert calls.payload("S01_DREAM")["initial_state"] == ALL  # a block starts on its own
    assert calls.payload("S03_WARNING")["initial_state"] == v2.initial_state_v2(_ref()[0]["effectiveExit"], "none",
                                                                                s.bible_room())
    record = graphs["S03_WARNING"]
    assert record["graph"]["stamp"]["reader"]["previousCamera"] == _s02_camera()  # main's camera, not the dream's
    assert record["stateValidation"]["effectiveExit"] == _ref()[1]["effectiveExit"]


@pytest.mark.parametrize(("time_context", "release"), [("직후", "none"), ("다음 날 아침", "positions")])
@pytest.mark.asyncio
async def test_a_reply_that_echoes_the_payload_is_accepted_in_one_call(time_context, release):
    echo = _after("S04_ECHO", time_context)
    calls = Calls({"S02_MEETING": [s.ref_s02()],
                   "S04_ECHO": [lambda payload: _echo(payload["initial_state"], _ref()[0]["effectiveExit"])]})
    graphs = await _stage(_script("S02_MEETING", echo),
                          _direction(S02_MEETING=s.ref_s02(), S04_ECHO=graph("S04_ECHO", [], [shot("SH1")])), calls)
    assert calls.payload("S04_ECHO")["initial_state"]["release"] == release
    assert calls.attempts() == [("S02_MEETING", 1), ("S04_ECHO", 1)]
    validation = graphs["S04_ECHO"]["stateValidation"]
    assert validation["status"] == "accepted" and validation["reviewItems"] == [] and validation["departures"] == []


# --- the option, isolation, size -------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_v4_option_refuses_the_v1_constrained_option_and_any_opening():
    calls = Calls({"S02_MEETING": [s.ref_s02()]})
    common = dict(script=_script("S02_MEETING"), direction=_direction(S02_MEETING=s.ref_s02()), assets=[],
                  paragraphs=[], call_pass=calls, v4=rc3_staging.V4Staging(rooms=ROOMS))
    with pytest.raises(ValueError, match="constrained_for"):
        await rc3_staging.stage_scenes(**common, constrained_for=lambda *a: {})
    for opening in ({"version": 1, "characters": [{"entityId": HOST}], "props": []},
                    {"exit": {}, "release": {}, "idMap": {}}):
        with pytest.raises(ValueError, match="opening"):
            await rc3_staging.stage_scenes(**common, opening_state=opening)
    assert calls.made == []
    assert rc3_staging.V4Staging() == rc3_staging.V4Staging(rooms={}, unavailable=frozenset(), facts=None)


def test_the_default_path_never_loads_the_engine():
    code = textwrap.dedent("""
        import asyncio, sys
        from app.core import rc3_staging
        reply = {"scene": {"scene_id": "S1", "entry": {"characters": [], "props": [], "openings": []},
                           "shots": [{"shot_id": "SH1", "events": [], "in_frame": []}]}}
        async def call_pass(payload, scene_id, attempt):
            return reply
        graphs = asyncio.run(rc3_staging.stage_scenes(
            script={"scenes": [{"scene_id": "S1", "beats": []}]},
            direction={"shots": [{"shot_id": "SH1", "scene_id": "S1"}]},
            assets=[], paragraphs=[], call_pass=call_pass))
        assert graphs["S1"]["graph"] == reply and "stateModel" not in graphs["S1"]
        assert "app.core.rc3_state_v2" not in sys.modules, "the default path loaded the engine"
        print("isolated")
    """)
    backend = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    done = subprocess.run([sys.executable, "-c", code], cwd=backend, capture_output=True, text=True, check=False,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert done.returncode == 0 and done.stdout.strip() == "isolated", done.stderr


def _size(value) -> int:
    return len(json.dumps(value, ensure_ascii=False, default=str).encode("utf-8"))


@pytest.mark.asyncio
async def test_every_stamp_stays_within_its_16_kb_budget_and_a_direction_within_half_a_mib():
    """F14: the per-scene budget is the stamp's (``graph["stamp"]``, as P4-A measures it); the whole scene record also
    carries ``stateValidation`` and is larger. Every fixture direction's records stay under half of Firestore's 1 MiB
    document limit (the plan's AC-15)."""
    directions = []
    calls = Calls({"S02_MEETING": [s.ref_s02()], "S03_WARNING": [s.ref_s03()]})
    directions.append(await _stage(_script("S02_MEETING", "S03_WARNING"),
                                   _direction(S02_MEETING=s.ref_s02(), S03_WARNING=s.ref_s03()), calls))
    for staging in s.load("stored_stagings.json").values():
        replies = {sid: e["graph"] for sid, e in staging.items() if (e or {}).get("graph")}
        if replies:
            directions.append(await _stage(_script(*SCENES), _direction(**replies),
                                           Calls({sid: [g, g] for sid, g in replies.items()})))
    records = [r for graphs in directions for r in graphs.values()]
    assert len(records) == 14
    assert max(_size(r["graph"]["stamp"]) for r in records) <= 16 * 1024
    assert max(_size(graphs) for graphs in directions) < 512 * 1024


@pytest.mark.asyncio
async def test_the_v1_non_walk_checks_are_deferred_c7a_3():
    """The specification's v1 non-walk warnings (here ``NO_SHEET``) are not on v4 records until a v2 ``check`` reader
    exists; the stored violations are exactly the engine's."""
    reply = s.ref_s03()
    for x in reply["scene"]["shots"]:
        x["in_frame"] = [{"entity_id": HOST, "screen": "center", "depth": "mid"}]  # in frame, with no sheet
    v1 = {v["code"] for v in sg.check(reply, [x["shot_id"] for x in reply["scene"]["shots"]], [])}
    assert "NO_SHEET" in v1
    calls = Calls({"S02_MEETING": [s.ref_s02()], "S03_WARNING": [reply]})
    graphs = await _stage(_script("S02_MEETING", "S03_WARNING"),
                          _direction(S02_MEETING=s.ref_s02(), S03_WARNING=reply), calls)
    assert graphs["S03_WARNING"]["violations"] == _first(reply)["violations"]
    assert "NO_SHEET" not in {v["code"] for v in graphs["S03_WARNING"]["violations"]}
