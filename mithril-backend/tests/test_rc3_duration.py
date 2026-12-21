"""Audit P1.5 (DUR-T01..T08, T11, T14, VOX-T14, STY-T28 in code): the speech-first duration planner.

The 2026-11-13 ep.1 targeted 60 s and planned 80 s; long lines were cut off by a 10 s cap. Lines here
are synthetic Korean, not source quotes. No provider is called.
"""

import pytest

from app.core import lipsync_warp, rc3_duration, rc3_profiles
from app.workers.handlers import rc3_video_request_generation as handler
from tests.test_rc3_video_request_handler import _process, env, generation_reply  # noqa: F401

LINE_10 = "가나다라마바사아자차"  # 10 syllables: about 1.8 s


def shot(shot_id, scene="S1", beats=()):
    return {"shot_id": shot_id, "scene_id": scene, "primary_beat_ids": list(beats), "asset_ids": []}


def script(beats, scenes=None):
    return {"scenes": scenes or [{"scene_id": "S1", "estimated_duration_sec": 60, "beats": beats}]}


def say(beat_id, syllables):
    return {"beat_id": beat_id, "kind": "dialogue", "text": "가" * syllables}


# --- speech --------------------------------------------------------------------------------------

def test_speech_is_counted_in_syllables_and_words():
    assert rc3_duration.speech_sec(LINE_10) == pytest.approx(1.82, abs=0.01)
    assert rc3_duration.speech_sec("I will come back tomorrow") == pytest.approx(5 / 2.6, abs=0.01)
    assert rc3_duration.speech_sec("") == 0


def test_the_script_warns_when_speech_fills_most_of_the_target():
    """DUR-T01 (in code): the speech load is known at script time."""
    heavy = script([say("B1", 220)])  # 40 s of speech
    load = rc3_duration.speech_load(heavy, 60)
    assert load["speechSec"] == 40.0 and load["share"] == 0.67 and load["warnings"] == ["SPEECH_LOAD_HIGH"]
    assert rc3_duration.speech_load(script([say("B1", 55)]), 60)["warnings"] == []
    assert rc3_duration.speech_load(heavy, None) is None


def test_a_measured_line_wins_over_the_estimate():
    direction = {"shots": [shot("SH1", beats=["B1"]), shot("SH2")]}
    found = rc3_duration.needs(direction, script([say("B1", 55)]), {"SH1": {"lineSec": 8.2}})
    assert [(n["shotId"], n["kind"], n["speechSource"], n["needSec"]) for n in found] == [
        ("SH1", "dialogue", "measured", 10), ("SH2", "action", None, 4)]
    estimated = rc3_duration.needs(direction, script([say("B1", 55)]))[0]
    assert (estimated["speechSource"], estimated["speechSec"], estimated["needSec"]) == ("estimate", 10.0, 12)


# --- the solver ----------------------------------------------------------------------------------

def plan(n_dialogue, n_action, syllables, share, target):
    shots, beats = [], []
    for i in range(n_dialogue):
        beats.append(say(f"B{i}", syllables))
        shots.append(shot(f"D{i}", beats=[f"B{i}"]))
    shots += [shot(f"A{i}") for i in range(n_action)]
    shares = {s["shot_id"]: share for s in shots}
    return rc3_duration.solve(rc3_duration.needs({"shots": shots}, script(beats), shares=shares), target)


def test_a_plan_lands_within_tolerance_and_never_shortens_a_line():
    """DUR-T02/T03 (in code): 12 shots asking for 80 s are solved to 60 s ± 6 s, every line kept."""
    duration = plan(6, 6, 20, 80 / 12, 60)
    assert duration["verdict"] == "fits" and abs(duration["plannedTotalSec"] - 60) <= 6
    assert all(s["renderSec"] >= s["needSec"] and s["truncation"] is False for s in duration["shots"])
    assert all(4 <= s["renderSec"] <= 15 for s in duration["shots"]) and duration["remedies"] == []


def test_shares_over_the_target_still_plan_the_target_not_the_tolerance_edge():
    """Sandbox QA 2026-11-15: ep.1's shares summed to about 80 s and the plan landed on 66 s."""
    duration = plan(2, 10, 20, 80 / 12, 60)
    assert duration["verdict"] == "fits" and abs(duration["plannedTotalSec"] - 60) <= 1
    assert duration["shots"][0]["desiredSec"] == pytest.approx(5.0, abs=0.01)


def test_long_lines_are_paid_for_by_the_other_shots_not_by_the_target():
    """Sandbox QA 2026-11-15, ep.1's stored direction: needs sum to 60 s, shares are 5 s each, and
    three long lines need 6, 7 and 9 s; the plan must still be 60 s, not 66 s."""
    needs = [4, 5, 6, 4, 4, 4, 4, 5, 7, 4, 9, 4]
    shots = [{"shotId": f"SH{i}", "sceneId": "S", "kind": "dialogue" if n > 4 else "action", "lines": [],
              "speechSec": 0.0, "speechSource": None, "needSec": n, "desiredSec": 5.0} for i, n in enumerate(needs)]
    duration = rc3_duration.solve(shots, 60)
    assert duration["plannedTotalSec"] == 60 and [s["renderSec"] for s in duration["shots"]] == needs


def test_the_80_second_case_is_over_target_with_remedies_before_any_render():
    """DUR-T04 / STY-T28 (in code): speech alone needs more than the target allows."""
    duration = plan(8, 4, 45, 8.0, 60)  # 8 lines of about 8 s each, plus 4 action shots
    assert duration["verdict"] == "over_infeasible" and duration["plannedTotalSec"] > 66
    kinds = [r["kind"] for r in duration["remedies"]]
    assert kinds[-1] == "raise_target" and "drop_shot" in kinds and "shorten_line" in kinds and "merge_shots" in kinds
    saves = [r["savesSec"] for r in duration["remedies"][:-1]]
    assert saves == sorted(saves, reverse=True)
    assert rc3_duration.plan_codes(duration) == ([], ["DURATION_OVER_TARGET"])


def test_a_line_longer_than_any_clip_blocks_and_asks_for_a_split():
    """DUR-T05 (in code): never truncate. Fifteen seconds is the longest clip."""
    duration = plan(1, 0, 90, 10, 15)  # about 16 s of speech
    first = duration["shots"][0]
    assert first["needSec"] > 15 and first["renderSec"] == 15 and first["truncation"] is False
    assert duration["lineTooLong"] == ["D0"] and duration["remedies"][0] == {"kind": "split_shot", "shots": ["D0"], "savesSec": None}
    assert rc3_duration.plan_codes(duration)[0] == ["LINE_LONGER_THAN_CLIP"]


def test_a_plan_that_cannot_reach_the_target_says_so():
    duration = plan(0, 2, 0, 5, 60)
    assert duration["verdict"] == "under" and duration["plannedTotalSec"] == 20
    assert duration["remedies"] == [{"kind": "add_shots", "missingSec": 34.0}]
    assert rc3_duration.plan_codes(duration) == ([], ["DURATION_UNDER_TARGET"])


def test_shots_are_not_all_the_same_length():
    """DUR-T11 (in code): lengths follow each shot's speech, not a flat split."""
    shots = [shot("D0", beats=["B0"]), shot("A0"), shot("D1", beats=["B1"])]
    beats = [say("B0", 50), say("B1", 10)]
    duration = rc3_duration.solve(rc3_duration.needs({"shots": shots}, script(beats)), 24)
    lengths = [s["renderSec"] for s in duration["shots"]]
    assert len(set(lengths)) > 1 and lengths[0] >= 11


# --- the reference gate --------------------------------------------------------------------------

def test_a_korean_line_is_matched_by_syllables_not_words():
    """VOX-T14 (in code): STT split the line into other words, and the clip was rejected."""
    heard = [{"text": "안녕하"}, {"text": "세요"}, {"text": "반가워"}, {"text": "요"}]
    assert not lipsync_warp.same_length("안녕하세요 반가워요", heard)
    assert lipsync_warp.same_length("안녕하세요 반가워요", heard, syllables=True)
    assert not lipsync_warp.same_length("안녕하세요 반가워요", heard[:2], syllables=True)
    ok, _ = lipsync_warp.word_check("안녕하세요 반가워요", heard, syllables=True)
    assert ok and not lipsync_warp.word_check("안녕하세요 반가워요", heard)[0]


def test_the_planner_is_in_rc3_v2_only():
    assert rc3_profiles.PROFILES["rc3.v2"]["rc3_duration_planner_enabled"] is True
    assert "rc3_duration_planner_enabled" not in rc3_profiles.PROFILES["rc3.v1"]


# --- the plan handler ----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_the_plan_stage_records_the_solve_and_allows_fifteen_seconds(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(handler.settings, "rc3_duration_planner_enabled", True)
    result = await _process(env, [generation_reply()])
    doc = env.runs.doc
    assert result["plan_status"] == "ready" and doc["planChecks"] == []
    assert doc["brief"]["provider_profile"]["request_durations_sec"] == list(range(4, 16))
    assert doc["duration"]["solver"] == "dp-v1" and doc["duration"]["verdict"] in ("fits", "over_infeasible", "under")
    assert doc["plan"]["jobs"][0]["request_duration_sec"] == doc["duration"]["shots"][0]["renderSec"]
    assert doc["lengthsFilled"] == {}


# --- Steps 6-7 audit, gap 6: a glance is on screen about 2.5 s (rc4_on_screen_length_enabled) -------------------------


def _glance_doc(**kinds):
    shots = [shot("SH1", beats=["B1"]), shot("SH2"), shot("SH3"), shot("SH4", beats=["B2"])]
    direction = {"shots": shots}
    graph = {"scene": {"scene_id": "S1", "shots": [
        {"shot_id": s["shot_id"], "transition_in": {"kind": kinds.get(s["shot_id"], "cut_out"), "reason": "t"}} for s in shots]}}
    return {"direction": direction, "sceneGraphs": {"S1": {"graph": graph, "error": None}},
            "directionDigest": "d1", "sceneGraphDigest": "d1"}


def test_only_a_silent_detail_look_or_step_closer_is_a_glance():
    lines = script([say("B1", 10), say("B2", 10)])
    assert rc3_duration.glances(_glance_doc(SH2="insert", SH3="reaction", SH4="cut_in"), lines) == {"SH2", "SH3"}
    assert rc3_duration.glances(_glance_doc(SH2="insert", SH3="continuous"), lines) == set()  # SH3 goes on from SH2
    assert rc3_duration.glances({"direction": _glance_doc()["direction"]}, lines) == set()    # nothing staged


def test_the_planner_counts_a_glance_for_its_time_on_screen():
    doc = _glance_doc(SH2="insert", SH3="reaction")
    lines, shares = script([say("B1", 20), say("B2", 20)]), {s: 5.0 for s in ("SH1", "SH2", "SH3", "SH4")}
    plain = rc3_duration.solve(rc3_duration.needs(doc["direction"], lines, None, shares), 20)
    assert [s["onScreenSec"] for s in plain["shots"]] == [5, 5, 5, 5]
    glance = rc3_duration.glances(doc, lines)
    plan = rc3_duration.solve(rc3_duration.needs(doc["direction"], lines, None, shares, glance=glance), 20)
    on_screen = {s["shotId"]: s["onScreenSec"] for s in plan["shots"]}
    assert on_screen["SH2"] in (2, 3) and on_screen["SH3"] in (2, 3)
    assert on_screen["SH1"] >= 7 and on_screen["SH4"] >= 7                  # the time goes to the ones who speak
    assert plan["plannedTotalSec"] == sum(on_screen.values()) == 20
    assert rc3_duration.lengths(plan) == {**on_screen, "SH2": 4, "SH3": 4}  # rendered at the shortest clip there is
    # A short target the 4 s clips alone could not meet.
    needs = rc3_duration.needs(doc["direction"], lines, None, shares, glance=glance)
    assert rc3_duration.solve(needs, 11)["verdict"] == "fits"
    assert rc3_duration.solve([{**n, "glance": False, "needSec": max(4, n["needSec"])} for n in needs], 11)["verdict"] != "fits"


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [False, True])
async def test_the_plan_stage_marks_glances_only_with_the_switch(env, monkeypatch, on):  # noqa: F811
    seen = []
    monkeypatch.setattr(handler.settings, "rc3_duration_planner_enabled", True)
    monkeypatch.setattr(handler.settings, "rc4_on_screen_length_enabled", on)
    monkeypatch.setattr(handler.rc3_duration, "glances", lambda doc, text: seen.append(doc) or frozenset())
    await _process(env, [generation_reply()])
    assert len(seen) == int(on)


# --- owner review of 3-1 2026-12-20 (rc4_action_time_enabled): what is done before the line ----------------------------

def act(beat_id):
    return {"beat_id": beat_id, "kind": "action", "text": "나린이 문을 열고 나가다가 남자와 부딪친다."}


# 3-1: an action, then a 2.16 s line; the 4 s clip ran out in the middle of the line.
BUMP = script([act("A1"), {"beat_id": "B1", "kind": "dialogue", "text": "아니, 왜 남의 집 문 앞에 서 있-"}, act("A2")])


@pytest.mark.parametrize("on", [True, False])
def test_a_line_after_an_action_gets_the_time_of_the_action(on):
    direction = {"shots": [shot("SH1", beats=["A1", "B1"]), shot("SH2", beats=["A2"])]}
    found = rc3_duration.needs(direction, BUMP, {"SH1": {"lineSec": 2.16}}, action_time=on)
    assert found[0]["needSec"] == (6 if on else 4)
    assert found[0].get("actionSec") == (2.0 if on else None)
    assert found[1]["needSec"] == 4 and "actionSec" not in found[1]  # no line: an action shot as before


def test_only_actions_before_the_last_line_count():
    beats = [act("A1"), say("B1", 10), act("A2"), say("B2", 10), act("A3")]
    direction = {"shots": [shot("SH1", beats=["A1", "B1", "A2", "B2", "A3"]), shot("SH2", beats=["B1", "A3"]),
                           shot("SH3", beats=["A2", "B2"])]}
    assert rc3_duration.action_before_lines(direction, script(beats)) == {"SH1": 4.0, "SH3": 2.0}


def test_the_action_time_never_passes_the_longest_clip():
    direction = {"shots": [shot("SH1", beats=["A1", "B1"])]}
    found = rc3_duration.needs(direction, BUMP, {"SH1": {"lineSec": 13.0}}, action_time=True)
    assert found[0]["needSec"] == rc3_duration.RENDER_MAX
    longer = rc3_duration.needs(direction, BUMP, {"SH1": {"lineSec": 15.0}}, action_time=True)
    assert longer[0]["needSec"] == rc3_duration.needs(direction, BUMP, {"SH1": {"lineSec": 15.0}})[0]["needSec"]


@pytest.mark.parametrize("on", [True, False])
def test_the_floors_hold_the_action_time_too(on):
    from app.services.rc4_continuity import step6

    direction = {"shots": [shot("SH1", beats=["A1", "B1"])]}
    floors = step6.speech_floors({}, [4, 5, 6, 8, 10], None, direction=direction, script=BUMP, action_time=on)
    assert floors == {"SH1": 6 if on else 4}


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [False, True])
async def test_the_plan_stage_passes_the_action_time_switch(env, monkeypatch, on):  # noqa: F811
    seen = []
    real = rc3_duration.needs
    monkeypatch.setattr(handler.settings, "rc3_duration_planner_enabled", True)
    monkeypatch.setattr(handler.settings, "rc4_action_time_enabled", on)
    monkeypatch.setattr(handler.rc3_duration, "needs", lambda *a, **k: seen.append(k.get("action_time")) or real(*a, **k))
    await _process(env, [generation_reply()])
    assert seen == [on]


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [False, True])
async def test_the_allocated_plan_floors_pass_the_action_time_switch(env, monkeypatch, on):  # noqa: F811
    from tests.test_rc4_beat_allocation_step6 import RECORD

    seen = []
    real = handler.beat_step6.speech_floors
    env.runs.run["brief"] = {**env.runs.run["brief"], "target_duration_sec": 9}
    env.runs.direction["beatAllocation"] = {"scenes": [{**RECORD["scenes"][0], "seconds": 5}]}
    monkeypatch.setattr(handler.settings, "rc4_beat_shot_allocation_enabled", True)
    monkeypatch.setattr(handler.settings, "rc4_action_time_enabled", on)
    monkeypatch.setattr(handler.beat_step6, "speech_floors",
                        lambda *a, **k: seen.append(k.get("action_time")) or real(*a, **k))
    await _process(env, [generation_reply()])
    assert seen == [on]
