"""Stream C: story continuity from the narrative plan (rc4_continuity_checks_enabled). Warnings only, never a gate.

Invented stories only; every provider is a fake; $0.
"""

from __future__ import annotations

import json

import pytest

from app.prompts import rc4_beat_plan
from app.services.rc4_continuity import continuity
from tests.rc4_continuity_plans import lighthouse, make_plan, orchard, script_for

PACK = {"entities": [{"entity_id": "CHAR_REN", "display_name": "Ren", "facts": "f", "source_refs": ["P1"]},
                     {"entity_id": "MIRA", "display_name": "Mira", "facts": "f", "source_refs": ["P1"]}],
        "locations": [], "events": [], "unknowns": []}
LIGHTHOUSE_SCENES = {"B001": ["SC1"], "B002": ["SC1"], "B003": ["SC2"], "B004": ["SC3"], "B005": ["SC3"],
                     "B006": ["SC3"], "B007": ["SC4"]}


def _lighthouse_script(lines: dict[int, str]) -> dict:
    return script_for([6, 8, 10, 6], speaker="CHAR_REN", lines=lines)


def _codes(warnings):
    return [w["code"] for w in warnings]


def _known_too_early(reader):
    return [w for w in reader.check_script() if w["code"] == continuity.KNOWLEDGE_BEFORE_LEARNED]


# --- knowledge timeline -------------------------------------------------------------------------------------------


def test_timeline_lists_every_fact_in_story_order():
    reader = continuity.Reader(lighthouse(), _lighthouse_script({}), PACK, LIGHTHOUSE_SCENES)
    assert [(k["characterId"], k["beatId"]) for k in reader.timeline] == [
        ("ren", "B001"), ("ren", "B002"), ("ren", "B004"), ("ren", "B005")]
    assert reader.timeline[2]["sceneIds"] == ["SC3"] and reader.timeline[2]["onScreen"]


def test_a_line_that_knows_a_fact_before_it_is_learnt_is_caught():
    script = _lighthouse_script({2: "You bought it because Ama proposed the sale to clear the debts!"})
    warnings = continuity.Reader(lighthouse(), script, PACK, LIGHTHOUSE_SCENES).check_script()
    found = [w for w in warnings if w["code"] == continuity.KNOWLEDGE_BEFORE_LEARNED]
    assert len(found) == 1
    w = found[0]
    assert w["level"] == "warning" and w["ref"] == "S02_B02"
    assert w["detail"]["learnedIn"] == "B004" and w["detail"]["sceneId"] == "SC2" and w["detail"]["source"] == "script"
    assert set(w["detail"]["words"]) == {"debt", "propos", "sale"}
    # The page words the sentence itself from these (Step 4 story flow panel).
    assert w["detail"]["name"] == "Ren" and w["detail"]["learnedInSceneIds"] == ["SC3"]
    assert "Ren" in w["message"]["en"] and "장면 2" in w["message"]["ko"]


def test_the_same_line_after_the_learning_beat_passes():
    script = _lighthouse_script({3: "Ama proposed the sale to clear the debts?", 4: "You came home."})
    assert continuity.KNOWLEDGE_BEFORE_LEARNED not in _codes(
        continuity.Reader(lighthouse(), script, PACK, LIGHTHOUSE_SCENES).check_script())


def test_words_already_known_do_not_count():
    # "father" and "island" are known from B002 by the time of SC2; only one new word ("sale") is used.
    script = _lighthouse_script({2: "Father sold the island, and you bought the sale."})
    assert continuity.KNOWLEDGE_BEFORE_LEARNED not in _codes(
        continuity.Reader(lighthouse(), script, PACK, LIGHTHOUSE_SCENES).check_script())


def test_a_line_by_someone_else_or_an_unknown_speaker_is_not_checked():
    script = script_for([6, 8, 10, 6], speaker="CHAR_TESS",
                        lines={2: "Ama proposed the sale to clear the debts."})
    assert continuity.Reader(lighthouse(), script, PACK, LIGHTHOUSE_SCENES).check_script() == []


def test_a_scene_with_no_plan_beat_is_never_flagged():
    script = script_for([6, 8, 10, 6, 4], speaker="CHAR_REN", lines={5: "Ama proposed the sale to clear the debts."})
    scenes = {**LIGHTHOUSE_SCENES, "B007": ["SC4"]}
    assert continuity.Reader(lighthouse(), script, PACK, scenes).check_script() == []


def test_korean_lines_are_matched_by_stem():
    plan = make_plan([
        {"id": "B001", "role": "setup", "importance": "major", "sec": 10, "scene": "SC1", "event": "미라가 과수원을 돌본다."},
        {"id": "B002", "role": "rising_action", "importance": "major", "sec": 10, "scene": "SC2", "deps": ["B001"],
         "event": "미라가 측량사를 만난다."},
        {"id": "B003", "role": "climax", "importance": "critical", "sec": 20, "scene": "SC3", "deps": ["B002"],
         "event": "측량사가 사실을 말한다.", "learns": [("mira", "댐 공사로 과수원이 봄에 물에 잠긴다.")]},
        {"id": "B004", "role": "resolution", "importance": "critical", "sec": 10, "scene": "SC4", "deps": ["B003"],
         "event": "미라가 나무를 옮긴다."},
    ], 50)
    early = script_for([10, 10, 20, 10], speaker="MIRA", lines={2: "공사 때문에 다 잠긴다고요?"})
    warnings = continuity.Reader(plan, early, PACK).check_script()
    assert _codes(warnings) == [continuity.KNOWLEDGE_BEFORE_LEARNED]
    assert warnings[0]["detail"]["words"] == ["공사", "잠긴다"]  # 과수원 is known from her own first scene
    known = script_for([10, 10, 20, 10], speaker="MIRA", lines={2: "공사 때문에 과수원이 걱정이에요."})
    assert continuity.Reader(plan, known, PACK).check_script() == []  # one new word is not enough
    late = script_for([10, 10, 20, 10], speaker="MIRA", lines={4: "공사 때문에 다 잠긴다고요?"})
    assert continuity.Reader(plan, late, PACK).check_script() == []


def test_acting_notes_in_the_direction_are_checked_too():
    reader = continuity.Reader(lighthouse(), _lighthouse_script({}), PACK, LIGHTHOUSE_SCENES)
    direction = {"shots": [
        {"shot_id": "S02_SH01", "scene_id": "SC2", "acting": [
            {"actor_ref": "CHAR_REN", "beat_id": "S02_B01", "instruction": "He knows Ama proposed the sale for the debts."}]},
        {"shot_id": "S03_SH01", "scene_id": "SC3", "acting": [
            {"actor_ref": "CHAR_REN", "beat_id": "S03_B01", "instruction": "He takes in that Ama proposed the sale."}]},
    ]}
    found = reader.check_direction(direction)
    assert [(w["ref"], w["detail"]["source"]) for w in found] == [("S02_SH01", "direction")]


def test_ordinary_korean_words_are_not_a_fact():
    # Review repro: "우리 ... 있다" shares only a pronoun and 있다 with the fact.
    plan = make_plan([
        {"id": "B001", "role": "setup", "importance": "major", "sec": 10, "event": "미라가 과수원을 돌본다."},
        {"id": "B002", "role": "climax", "importance": "critical", "sec": 10, "event": "편지가 도착한다.",
         "learns": [("mira", "우리 아버지가 아직 살아 있다")]},
        {"id": "B003", "role": "resolution", "importance": "critical", "sec": 10, "event": "미라가 떠난다."},
    ], 30)
    for line in ("우리 이제 여기 있다.", "우리 아직 여기 있어요.", "그래, 우리는 없다.", "정말 같이 있었어?"):
        script = script_for([10, 10, 10], speaker="mira", lines={1: line})
        assert _known_too_early(continuity.Reader(plan, script, None, None, 30)) == [], line
    assert continuity.keywords("우리 이제 여기 있다.") == set()
    assert continuity.weighted_keywords("우리 아버지가 아직 살아 있다") == {"아버지": True, "살아": False}
    # The father himself is still caught: a strong noun plus another fact word.
    script = script_for([10, 10, 10], speaker="mira", lines={1: "아버지는 살아 계세요."})
    assert len(_known_too_early(continuity.Reader(plan, script, None, None, 30))) == 1


def test_two_weak_words_are_not_enough():
    plan = make_plan([
        {"id": "B001", "role": "setup", "importance": "major", "sec": 10, "event": "Mira waits."},
        {"id": "B002", "role": "climax", "importance": "critical", "sec": 10, "event": "A letter comes.",
         "learns": [("mira", "Dad sold the boat.")]},
        {"id": "B003", "role": "resolution", "importance": "critical", "sec": 10, "event": "Mira leaves."},
    ], 30)
    # "sold" and "boat" are four letters: weak; with no strong word the line is not flagged.
    script = script_for([10, 10, 10], speaker="mira", lines={1: "I sold the boat myself."})
    assert _known_too_early(continuity.Reader(plan, script, None, None, 30)) == []
    assert {"something", "nothing", "always", "thought"}.isdisjoint(
        continuity.keywords("Something, nothing, always: I thought so."))


def test_a_fact_learnt_in_the_scene_itself_is_known_there():
    # Review repro (off by one): Mira learns the dam will flood the valley in SC2; her line there names it, and the
    # later fact "Oren also knew the valley would flood" adds nothing new she says.
    plan = make_plan([
        {"id": "B001", "role": "setup", "importance": "major", "sec": 10, "event": "Mira waits."},
        {"id": "B002", "role": "inciting_incident", "importance": "critical", "sec": 10, "event": "A surveyor visits.",
         "learns": [("mira", "The valley dam will flood the orchard.")]},
        {"id": "B003", "role": "climax", "importance": "critical", "sec": 10, "event": "Oren arrives.",
         "chars": ["oren"]},
        {"id": "B004", "role": "resolution", "importance": "critical", "sec": 10, "event": "Oren confesses.",
         "chars": ["mira", "oren"], "learns": [("mira", "Oren also knew the valley would flood.")]},
    ], 40)
    script = script_for([10, 10, 10, 10], speaker="mira", lines={2: "So the valley will flood!"})
    assert _known_too_early(continuity.Reader(plan, script, None, None, 40)) == []
    # One scene earlier she does not know it yet.
    early = script_for([10, 10, 10, 10], speaker="mira", lines={1: "So the valley will flood!"})
    early_hits = _known_too_early(continuity.Reader(plan, early, None, None, 40))
    # Both facts (B002's and B004's) are ahead of SC1.
    assert sorted(w["detail"]["fact"] for w in early_hits) == [
        "Oren also knew the valley would flood.", "The valley dam will flood the orchard."]


def test_a_plan_with_no_beat_on_screen_is_not_usable():
    reader = continuity.Reader({"beats": []}, script_for([10, 10, 10]), None, None, 30)
    assert not reader.usable
    assert continuity.Reader(lighthouse(), _lighthouse_script({}), PACK, LIGHTHOUSE_SCENES).usable


# --- setups, emotions, transitions --------------------------------------------------------------------------------


def test_setups_and_payoffs_in_order_pass():
    reader = continuity.Reader(orchard(), script_for([8] * 6), PACK)
    assert reader.check_payoffs() == []
    assert {(s["setup"], s["payoff"]) for s in reader.setups()} == {("B001", "B005"), ("B004", "B006")}


def test_a_payoff_before_its_setup_or_without_it_is_flagged():
    beats = [
        {"id": "B001", "role": "setup", "importance": "major", "sec": 8, "pays": ["B003"]},
        {"id": "B002", "role": "rising_action", "importance": "minor", "sec": 8},
        {"id": "B003", "role": "climax", "importance": "critical", "sec": 10, "pays": ["B002"]},
        {"id": "B004", "role": "resolution", "importance": "critical", "sec": 8},
    ]
    plan = make_plan(beats, 26, dropped=[{"beat_id": "B002", "reason": "time", "function_carried_by": None}])
    found = continuity.Reader(plan, script_for([8, 10, 8]), PACK).check_payoffs()
    assert _codes(found) == [continuity.PAYOFF_BEFORE_SETUP, continuity.PAYOFF_SETUP_MISSING]
    detail = found[0]["detail"]
    assert detail["setup"] == "B003" and detail["payoff"] == "B001" and detail["sceneIds"]
    assert detail["setupEvent"] and detail["payoffEvent"] and detail["setupEvent"] != detail["payoffEvent"]
    carried = make_plan(beats, 26, dropped=[{"beat_id": "B002", "reason": "time", "function_carried_by": "B001"}])
    assert _codes(continuity.Reader(carried, script_for([8, 10, 8]), PACK).check_payoffs()) == [
        continuity.PAYOFF_BEFORE_SETUP]


def test_an_emotion_jump_needs_a_cause():
    beats = [
        {"id": "B001", "role": "setup", "importance": "major", "sec": 8, "impact": "low"},
        {"id": "B002", "role": "climax", "importance": "critical", "sec": 10, "impact": "high"},
        {"id": "B003", "role": "resolution", "importance": "critical", "sec": 8, "impact": "medium", "deps": ["B002"]},
    ]
    reader = continuity.Reader(make_plan(beats, 26), script_for([8, 10, 8]), PACK)
    assert _codes(reader.check_emotions()) == [continuity.EMOTION_WITHOUT_CAUSE]
    detail = reader.check_emotions()[0]["detail"]
    assert detail["beatId"] == "B002" and detail["event"] and detail["sceneIds"]
    beats[1]["deps"] = ["B001"]
    assert continuity.Reader(make_plan(beats, 26), script_for([8, 10, 8]), PACK).check_emotions() == []
    shifts = [e["shift"] for e in reader.emotions()]
    assert shifts == ["starts", "rises", "falls"]


def test_every_scene_change_has_a_reason():
    reader = continuity.Reader(orchard(), script_for([8, 8, 4, 10, 20, 10]), PACK)
    transitions = reader.transitions()
    assert len(transitions) == 5
    assert all(t["reason"] for t in transitions)
    assert transitions[0]["kind"] == "cause"
    assert transitions[0]["reason"] == ("A surveyor marks the orchard for flooding. follows from: "
                                        "Mira tends the last orchard on the hill.")
    assert transitions[2]["kind"] == "thread"  # B004 depends on B002, two scenes back
    assert reader.check_script() == []


def test_a_scene_linked_to_nothing_earlier_is_flagged():
    beats = [
        {"id": "B001", "role": "setup", "importance": "major", "sec": 8},
        {"id": "B002", "role": "rising_action", "importance": "major", "sec": 8},  # no link at all
        {"id": "B003", "role": "climax", "importance": "critical", "sec": 10, "deps": ["B001"]},
        {"id": "B004", "role": "resolution", "importance": "critical", "sec": 8, "deps": ["B003"]},
    ]
    reader = continuity.Reader(make_plan(beats, 34), script_for([8, 8, 10, 8]), PACK)
    warnings = reader.check_script()
    assert _codes(warnings) == [continuity.TRANSITION_WITHOUT_REASON]
    assert warnings[0]["ref"] == "SC2" and "Scene 2" in warnings[0]["message"]["en"]


def test_context_and_record_shapes():
    reader = continuity.Reader(lighthouse(), _lighthouse_script({}), PACK, LIGHTHOUSE_SCENES)
    ctx = reader.context()
    assert set(ctx) == {"knowledge", "emotions", "transitions", "setups"}
    assert ctx["knowledge"][0] == {"character": "Ren", "character_id": "ren",
                                   "learns": "Ama left a letter in the lamp room.", "beat_id": "B001",
                                   "scene_ids": ["SC1"], "on_screen": True}
    assert all(t["reason"] for t in ctx["transitions"])
    json.dumps(ctx)  # plain data
    record = reader.record([])
    assert record["version"] == continuity.VERSION and record["mappedBy"] == "beat_scenes"
    assert not any(k.startswith("_") for e in record["emotions"] for k in e)
    json.dumps(record)


def test_keywords_are_conservative():
    assert continuity.keywords("Ama proposed the sale to pay their father's debts.") == {
        "propos", "sale", "father", "debt"}
    assert continuity.keywords("댐 공사로 과수원이 봄에 물에 잠긴다.") == {"공사", "과수원", "잠긴다"}


# --- the direction handler ----------------------------------------------------------------------------------------

from tests.test_rc3_direction_handler import _process, direction_reply, env  # noqa: E402,F401


def _plan_on(env, monkeypatch, plan, beat_scenes=None):  # noqa: F811
    from app.workers.handlers import rc3_direction_generation as handler

    async def load(project_id, run_id):
        return plan, beat_scenes

    monkeypatch.setattr(handler.narrative_source, "load", load)
    monkeypatch.setattr(handler.settings, "rc4_continuity_checks_enabled", True)
    monkeypatch.setattr(handler.settings, "rc4_beat_shot_allocation_enabled", False)
    return handler


@pytest.mark.asyncio
async def test_continuity_on_sends_its_context_and_records_warnings(env, monkeypatch):  # noqa: F811
    plan = make_plan([
        {"id": "B001", "role": "setup", "importance": "major", "sec": 4, "scene": "SC1",
         "learns": [("p1", "The rope bridge is cut.")], "chars": ["p1"]},
        {"id": "B002", "role": "climax", "importance": "critical", "sec": 2, "scene": "SC1", "deps": ["B001"],
         "chars": ["p1"]},
        {"id": "B003", "role": "resolution", "importance": "critical", "sec": 2, "scene": "SC1", "deps": ["B002"],
         "chars": ["p1"]},
    ], 8, characters=[("p1", "P1")])
    _plan_on(env, monkeypatch, plan)
    result = await _process(env, [direction_reply()])
    assert result["status"] == "completed"
    uploaded = [v for k, v in env.uploads.items() if k.endswith("03_direction.json")][0]
    assert uploaded["request"]["system"].endswith("\n\n" + rc4_beat_plan.RC4_STORY_CONTINUITY_RULES)
    assert uploaded["request"]["user"]["story_continuity"]["knowledge"][0]["learns"] == "The rope bridge is cut."
    assert "beat_plan" not in uploaded["request"]["user"]
    record = env.runs.doc["continuity"]
    assert record["version"] == continuity.VERSION and record["warnings"] == []
    # Warnings never become check errors.
    assert env.runs.doc["checkErrors"] == [] and env.runs.doc["status"] == "ready"


@pytest.mark.asyncio
async def test_continuity_and_allocation_reach_the_editor_pass(env, monkeypatch):  # noqa: F811
    from app.prompts.rc3_direction_editor import RC3_DIRECTION_EDITOR_RULES
    from tests.test_rc3_direction_editor import EDITOR_VERSION, _edited

    handler = _plan_on(env, monkeypatch, orchard(8))
    monkeypatch.setattr(handler.settings, "rc4_beat_shot_allocation_enabled", True)
    env.runs.run["brief"] = {**env.runs.run["brief"], "target_duration_sec": 8}
    env.runs.doc["directionEditor"] = EDITOR_VERSION
    await _process(env, [direction_reply(), _edited()])
    first, second = env.provider.calls
    assert RC3_DIRECTION_EDITOR_RULES in second["system_instruction"]
    for call in (first, second):
        assert call["system_instruction"].endswith(
            rc4_beat_plan.RC4_BEAT_PLAN_RULES + "\n\n" + rc4_beat_plan.RC4_STORY_CONTINUITY_RULES)
        sent = json.loads(call["prompt"])
        assert {"beat_plan", "story_continuity"} <= set(sent)
    assert "draft_direction" in json.loads(second["prompt"])
    assert env.runs.doc["editorPass"]["outcome"] == "edited"


@pytest.mark.asyncio
@pytest.mark.parametrize("edit", [None, "fixes", "leaves"])
async def test_a_direction_acting_note_that_knows_too_early_is_a_warning(env, monkeypatch, edit):  # noqa: F811
    """With the editor pass (audit G6, 2026-12-19) the editor is told it, and what it fixed is no longer a warning."""
    from tests.test_rc3_direction_editor import EDITOR_VERSION, _edited

    plan = make_plan([
        {"id": "B001", "role": "setup", "importance": "major", "sec": 4, "scene": "SC1", "chars": ["p1"]},
        {"id": "B002", "role": "climax", "importance": "critical", "sec": 4, "scene": "SC2", "deps": ["B001"],
         "learns": [("p1", "The helper betrayed the hero.")], "chars": ["p1"]},
        {"id": "B003", "role": "resolution", "importance": "critical", "sec": 2, "scene": "SC2", "deps": ["B002"],
         "chars": ["p1"]},
    ], 10, characters=[("p1", "P1")])
    _plan_on(env, monkeypatch, plan)
    script = json.loads(json.dumps(env.runs.run["script"]))
    later = json.loads(json.dumps(script["scenes"][0]))
    later["scene_id"] = "SC2"
    for beat in later["beats"]:
        beat["beat_id"] = "SC2_" + beat["beat_id"]
    script["scenes"].append(later)
    env.runs.run["script"] = script
    reply = direction_reply()
    too_early = "안도하지만, the helper betrayed the hero and he knows."
    reply["payload"]["shots"][0]["acting"][0]["instruction"] = too_early
    if edit is None:
        await _process(env, [reply])
    else:
        env.runs.doc["directionEditor"] = EDITOR_VERSION
        second = _edited()
        if edit == "leaves":
            second["payload"]["shots"][0]["acting"][0]["instruction"] = too_early
        await _process(env, [reply, second])
        told = json.loads(env.provider.calls[1]["prompt"])["code_found"]
        assert [f["shot_id"] for f in told if f["code"] == continuity.KNOWLEDGE_BEFORE_LEARNED] == [
            env.runs.doc["direction"]["shots"][0]["shot_id"]]
        assert env.runs.doc["editorPass"]["outcome"] == "edited"
    warnings = env.runs.doc["continuity"]["warnings"]
    if edit == "fixes":
        assert warnings == []
        return
    assert [(w["code"], w["detail"]["source"]) for w in warnings] == [
        (continuity.KNOWLEDGE_BEFORE_LEARNED, "direction")]
    assert not any("KNOWLEDGE" in code for code in env.runs.doc["checkErrors"])  # advice, never a check error


@pytest.mark.asyncio
async def test_an_unusable_plan_leaves_the_request_unchanged(env, monkeypatch):  # noqa: F811
    handler = _plan_on(env, monkeypatch, None)
    await _process(env, [direction_reply()])
    base = env.provider.calls[0]
    env.runs.doc = {"assets": env.runs.doc["assets"], "status": "running"}

    async def empty(project_id, run_id):
        return {"beats": [], "adaptation": {"kept_beat_ids": []}}, None

    monkeypatch.setattr(handler.narrative_source, "load", empty)
    await _process(env, [direction_reply()])
    assert env.provider.calls[0] == base
    assert "continuity" not in env.runs.doc


@pytest.mark.asyncio
async def test_a_continuity_error_keeps_a_good_allocation(env, monkeypatch):  # noqa: F811
    handler = _plan_on(env, monkeypatch, orchard(8))
    monkeypatch.setattr(handler.settings, "rc4_beat_shot_allocation_enabled", True)
    env.runs.run["brief"] = {**env.runs.run["brief"], "target_duration_sec": 8}

    def boom(*args, **kwargs):
        raise ValueError("bad continuity")

    monkeypatch.setattr(handler.story_continuity, "Reader", boom)
    result = await _process(env, [direction_reply()])
    assert result["status"] == "completed"
    sent = json.loads(env.provider.calls[0]["prompt"])
    assert "beat_plan" in sent and "story_continuity" not in sent
    assert env.runs.doc["beatAllocation"]["totalSec"] == 8 and "continuity" not in env.runs.doc


@pytest.mark.asyncio
async def test_a_skipped_allocation_is_recorded_and_sends_nothing(env, monkeypatch):  # noqa: F811
    handler = _plan_on(env, monkeypatch, orchard(5))
    monkeypatch.setattr(handler.settings, "rc4_continuity_checks_enabled", False)
    monkeypatch.setattr(handler.settings, "rc4_beat_shot_allocation_enabled", True)
    env.runs.run["brief"] = {**env.runs.run["brief"], "target_duration_sec": 3}  # one scene needs 4 s
    await _process(env, [direction_reply()])
    assert "beat_plan" not in json.loads(env.provider.calls[0]["prompt"])
    assert env.runs.doc["beatAllocation"]["skipped"] == "TOO_MANY_SCENES_FOR_TARGET"
    assert "allocatedShots" not in env.runs.doc["shotBudget"]

