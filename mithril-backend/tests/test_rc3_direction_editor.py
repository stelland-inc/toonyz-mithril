"""Step 4 editor pass (STEP4_FINAL_QUALITY_REPORT.md): prompt, schema, facts, the keep-or-draft rule, the worker, the
switch and the forward-only mark. Deterministic: no provider call."""

from __future__ import annotations

import asyncio
import copy
import json

import pytest
from jsonschema import Draft202012Validator

from app.core import rc3_direction, rc3_direction_editor as editor, rc3_direction_reading as reading_core, rc3_script
from app.prompts import rc3_templates as templates
from app.prompts.rc3 import contracts
from app.prompts.rc3_direction_craft import RC3_DIRECTION_CRAFT_RULES
from app.prompts.rc3_direction_editor import EDITOR_VERSION, PROBLEMS, RC3_DIRECTION_EDITOR_RULES, extend_editor_schema
from app.prompts.rc3_direction_reading import READING_VERSION, RC3_TAKE_RULES, add_takes
from app.prompts.rc4_start_state import RC4_START_STATE_RULES
from app.prompts.registry import ALL_PROMPT_TEMPLATES
from app.workers.handlers import rc3_direction_generation as handler
from tests.test_rc3_direction_handler import DIRECTION, _process, direction_reply, env  # noqa: F401 - env is the fixture
from tests.test_rc3_direction_reading import SCRIPT, _direction, _fixture_extended, _must, _shot, _take
from tests.test_rc3_direction_route import (  # noqa: F401 - edit_env is the fixture
    REQUEST,
    USER,
    _approved_run,
    _edit_request,
    _service,
    edit_env,
    route,
)

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")

BRIEF = {"target_duration_sec": 20, "text_policy": {"overlays": [], "scene_text": []}}


def _review(shot_id="SH1", problem="unseen_acting", fix="보이는 손으로 쓴다."):
    return {"shot_id": shot_id, "problem": problem, "fix": fix}


def _edited(composition="편집된 구도. 인물의 손과 위험이 한 화면에 있다.", review=None, status="ready", takes=False):
    reply = direction_reply(status)
    reply["review"] = [_review()] if review is None else review
    if reply["payload"]:
        reply["payload"]["shots"][0]["composition"] = composition
        if takes:
            reply["payload"]["shots"][0]["take"] = _take(("P1", "P2"), "push_in")
    return reply


# --------------------------------------------------------------------------- prompt, schema, registry


def test_the_editor_is_told_what_03_is_told_then_the_craft_then_the_edit():
    base = templates.ACTIVE_RC3_DIRECTION_ONE_FRAMING_BUDGET_PROMPT.render()
    assert templates.ACTIVE_RC3_DIRECTION_EDITOR_PROMPT.render() == "\n\n".join(
        (base, RC3_DIRECTION_CRAFT_RULES, RC3_DIRECTION_EDITOR_RULES)
    )
    takes = templates.direction_editor_template(True)
    assert takes.render() == templates.ACTIVE_RC3_DIRECTION_EDITOR_PROMPT.render() + "\n" + RC3_TAKE_RULES
    assert templates.direction_editor_template(False) is templates.ACTIVE_RC3_DIRECTION_EDITOR_PROMPT
    ids = {t.id for t in ALL_PROMPT_TEMPLATES}
    assert {"rc3_direction_editor", "rc3_direction_editor_takes"} <= ids
    for needle in ("draft_direction", "code_found", "`review`를 맨 먼저", "좋은 샷은 그대로 둔다", "원래 순서대로"):
        assert needle in RC3_DIRECTION_EDITOR_RULES, needle


@pytest.mark.parametrize("base", ["full", "gemini"])
def test_the_editor_schema_puts_the_review_first_and_leaves_the_package_alone(base):
    package = rc3_script.full_schema("direction") if base == "full" else rc3_script.gemini_schema("direction")
    before = json.dumps(package, sort_keys=True)
    schema = extend_editor_schema(package)
    assert json.dumps(package, sort_keys=True) == before
    assert list(schema["properties"])[0] == "review" and schema["required"][0] == "review"
    assert schema["properties"]["review"]["items"]["properties"]["problem"]["enum"] == list(PROBLEMS)


def test_a_full_editor_reply_validates_with_and_without_takes():
    full = rc3_script.full_schema("direction")
    assert list(Draft202012Validator(extend_editor_schema(full)).iter_errors(_edited())) == []
    assert list(Draft202012Validator(extend_editor_schema(add_takes(full))).iter_errors(_edited(takes=True))) == []
    assert editor.package_schema_errors(_edited(takes=True)) == []
    broken = _edited()
    broken["payload"]["shots"][0].pop("purpose")
    assert editor.package_schema_errors(broken)


# --------------------------------------------------------------------------- facts


def _facts(direction, script=SCRIPT, reading=None, notes=None, brief=BRIEF):
    return [(f["shot_id"], f["code"]) for f in editor.code_facts(direction, script, brief, reading, notes)]


def test_a_split_asked_for_at_the_most_shots_says_the_number():
    """Paid test 2026-12-19: the editor split a long line, made one shot too many, and the paid edit was thrown away."""
    script = copy.deepcopy(SCRIPT)
    script["scenes"][2]["beats"][0]["text"] = "가" * 60

    def detail(seconds):
        return editor.code_facts(_direction(), script, {**BRIEF, "target_duration_sec": seconds}, None, None)[0]["detail"]

    shots = len(_direction()["shots"])
    full = next(sec for sec in range(5, 60) if editor.budget_report(_direction(), sec)["high"] == shots)
    assert f"지금 샷은 {shots}개이고 최대 {shots}개다" in detail(full)
    roomy = next(sec for sec in range(5, 60) if editor.budget_report(_direction(), sec)["high"] == shots + 1)
    assert "최대 " + str(shots) + "개다" not in detail(roomy)


def test_a_clean_draft_has_no_facts():
    assert _facts(_direction()) == []


def test_each_fact_is_measured():
    direction = _direction()
    direction["shots"][1]["composition"] = "화면 아래 자막이 뜬다."
    direction["shots"][2]["audio_intent"] = "꿈속 어린 은호의 "
    assert _facts(direction) == [("SH2", "ON_SCREEN_TEXT"), ("SH3", "TEXT_CUT_OFF")]
    script = copy.deepcopy(SCRIPT)
    script["scenes"][2]["beats"][0]["text"] = "가" * 60
    assert _facts(_direction(), script) == [("SH4", "LINES_TOO_LONG")]
    crowded = {"shots": [_shot("SH1", "SC1", ["B1", "B2", "B3"]), _shot("SH2", "SC2", ["B4"]), _shot("SH3", "SC3", ["B5"]), _shot("SH4", "SC3", ["B6"])]}
    assert _facts(crowded, reading={"must_land": [_must("B3")]}) == [("SH1", "KEY_CROWDED")]
    assert _facts(_direction(), notes=[{"shot_id": "SH3", "take": _take(["P2"])}]) == [("SH3", "REACTION_UNSEEN")]
    assert _facts(_direction(), brief={**BRIEF, "target_duration_sec": 60}) == [(None, "SHOT_BUDGET")]


def test_facts_never_come_from_the_two_pictures_detector():
    direction = _direction()
    direction["shots"][0]["composition"] = "다음 컷은 놀란 얼굴의 클로즈업."
    assert _facts(direction) == []


def test_the_warning_clip_of_the_real_episode_is_measured_too_long():
    # 사방신 ep.1 S04_B05 + S04_B06: the shout and the warning, the pair 18 of 20 plans put in one clip.
    script = {"scenes": [{"scene_id": "S04", "beats": [
        {"beat_id": "S04_B05", "kind": "dialogue", "actor_refs": ["N"], "text": "이거 놔요! 경찰에 신고할 거예요!"},
        {"beat_id": "S04_B06", "kind": "dialogue", "actor_refs": ["E"],
         "text": "너, 조만간 엄청난 일에 휘말릴 거야. 위험한 일이 닥치면... 반드시 나를 불러. 내 이름은 은호다, 백은호."}]}]}
    together = {"shots": [_shot("S1", "S04", ["S04_B05", "S04_B06"])]}
    apart = {"shots": [_shot("S1", "S04", ["S04_B05"]), _shot("S2", "S04", ["S04_B06"])]}
    assert set(reading_core.lines_too_long(together, script)) == {"S1"}
    assert reading_core.lines_too_long(apart, script) == {}


# --------------------------------------------------------------------------- keep or draft


@pytest.mark.parametrize(
    "edited, draft_errors, edited_errors, draft_facts, edited_facts, expected",
    [
        ({"shots": []}, [], [], [], [], (editor.EDITED, None)),
        ({"shots": []}, ["SHOT_BUDGET"], ["SHOT_BUDGET"], [1, 2], [1], (editor.EDITED, None)),
        (None, [], None, [], [], (editor.KEPT_DRAFT, "blocked")),
        ({"shots": []}, [], ["BEAT_COVERAGE_OR_ORDER"], [], [], (editor.KEPT_DRAFT, "new_check_errors")),
        ({"shots": []}, ["SHOT_BUDGET"], ["SHOT_BUDGET", "UNKNOWN_ASSET"], [1], [], (editor.KEPT_DRAFT, "new_check_errors")),
        ({"shots": []}, [], [], [1], [1, 2], (editor.KEPT_DRAFT, "more_facts")),
    ],
)
def test_the_edit_is_kept_only_when_it_breaks_nothing(edited, draft_errors, edited_errors, draft_facts, edited_facts, expected):
    assert editor.choose(edited, draft_errors=draft_errors, edited_errors=edited_errors, draft_facts=draft_facts,
                         edited_facts=edited_facts) == expected


# --------------------------------------------------------------------------- settings and the mark


def test_the_mark_is_a_positive_version_and_turns_the_shot_rules_on():
    assert editor.mark() == {"directionEditor": EDITOR_VERSION} and editor.is_marked(editor.mark())
    for doc in (None, {}, {"directionEditor": 0}, {"directionEditor": True}, {"directionEditor": "1"}):
        assert not editor.is_marked(doc) and not editor.shot_rules(doc)
    assert editor.shot_rules(editor.mark()) and editor.shot_rules({"directionReading": READING_VERSION})


@pytest.mark.asyncio
async def test_every_new_direction_is_marked_for_the_editor_and_the_reading(monkeypatch):
    """Always on since intent/1080-rc3-switches-are-too-many-to-set."""
    service, runs, _ = _service(monkeypatch, _approved_run())
    await service.create_rc3_direction_job(REQUEST, "u1")
    data = runs.created[0][3]
    assert data["directionEditor"] == EDITOR_VERSION and data["directionReading"] == READING_VERSION


# --------------------------------------------------------------------------- the worker


@pytest.mark.asyncio
async def test_the_editor_reads_the_draft_and_its_edit_is_stored(env):  # noqa: F811
    env.runs.doc["directionEditor"] = EDITOR_VERSION
    result = await _process(env, [direction_reply(), _edited()])

    assert len(env.provider.calls) == 2
    first, second = env.provider.calls
    assert "## 초안을 고쳐 완성한다" in second["system_instruction"] and "## 초안을 고쳐" not in first["system_instruction"]
    assert list(second["schema"]["properties"])[0] == "review" and "allOf" not in second["schema"]
    sent = json.loads(second["prompt"])
    named, _ = reading_core.canonical_shot_ids(direction_reply()["payload"], env.runs.run["script"])
    assert sent["draft_direction"] == named and sent["code_found"] == []  # the editor sees canonical shot names
    assert "reading" not in sent and {"brief", "script", "StoryPack"} <= set(sent)
    doc = env.runs.doc
    assert result["status"] == "completed" and doc["status"] == "ready"
    assert doc["direction"]["shots"][0]["composition"].startswith("편집된 구도")
    assert doc["directionDigest"] == contracts.digest(doc["direction"])
    assert doc["editorPass"] == {"version": EDITOR_VERSION, "outcome": "edited", "reason": None, "review": [_review("S01_SH01")],
                                 "facts": [], "factsAfter": []}
    assert [c["stage"] for c in doc["calls"]] == ["rc3_direction", "rc3_direction_editor"]
    assert "reading" not in doc


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "second, reason",
    [
        (RuntimeError("provider down"), "call_failed"),
        ({"review": [], "status": "ready", "payload": {"shots": [{"nonsense": 1}]}, "issues": []}, "call_failed"),
        (_edited(status="blocked", review=[]), "blocked"),
    ],
    ids=["call fails", "invalid reply", "blocked reply"],
)
async def test_the_draft_survives_whatever_the_editor_does(env, second, reason):  # noqa: F811
    env.runs.doc["directionEditor"] = EDITOR_VERSION
    result = await _process(env, [direction_reply(), second])

    doc = env.runs.doc
    assert result["status"] == "completed" and doc["status"] == "ready"
    assert doc["direction"]["shots"][0]["composition"] == DIRECTION["shots"][0]["composition"]
    assert doc["editorPass"]["outcome"] in ("failed", "kept_draft") and doc["editorPass"]["reason"] == reason
    assert doc["editorPass"]["review"] == [] and not doc.get("error")
    assert env.queue.failures == []


@pytest.mark.asyncio
async def test_an_edit_that_breaks_a_check_is_dropped(env):  # noqa: F811
    env.runs.doc["directionEditor"] = EDITOR_VERSION
    broken = _edited()
    broken["payload"]["shots"][0]["primary_beat_ids"] = broken["payload"]["shots"][0]["primary_beat_ids"][:-1]
    broken["payload"]["shots"][0]["acting"] = []
    await _process(env, [direction_reply(), broken])
    doc = env.runs.doc
    assert doc["editorPass"]["outcome"] == "kept_draft" and doc["editorPass"]["reason"] == "new_check_errors"
    assert doc["checkErrors"] == [] and doc["direction"]["shots"][0]["composition"] == DIRECTION["shots"][0]["composition"]


@pytest.mark.asyncio
async def test_a_stuck_editor_is_given_up_and_the_draft_is_kept(env, monkeypatch):  # noqa: F811
    env.runs.doc["directionEditor"] = EDITOR_VERSION
    monkeypatch.setattr(editor, "TIMEOUT_SEC", 0.05)
    real = handler.call_stage

    async def slow(recorder, **kwargs):
        if kwargs["stage"] == "rc3_direction_editor":
            await asyncio.sleep(30)
        return await real(recorder, **kwargs)

    monkeypatch.setattr(handler, "call_stage", slow)
    result = await _process(env, [direction_reply()])
    doc = env.runs.doc
    assert result["status"] == "completed" and doc["status"] == "ready" and not doc.get("error")
    assert doc["editorPass"]["outcome"] == "failed" and doc["editorPass"]["reason"] == "timed_out"


@pytest.mark.asyncio
async def test_the_edited_reply_brings_its_own_status_and_issues(env):  # noqa: F811
    env.runs.doc["directionEditor"] = EDITOR_VERSION
    edited = _edited(status="review")
    edited["issues"] = [{"code": "C", "path": "p", "message": "편집자가 남긴 문제", "repair_owner": "02"}]
    await _process(env, [direction_reply(), edited])
    doc = env.runs.doc
    assert doc["editorPass"]["outcome"] == "edited" and doc["status"] == "review"
    assert doc["issues"] == edited["issues"]


@pytest.mark.asyncio
async def test_a_crash_in_the_editor_never_costs_the_draft(env, monkeypatch):  # noqa: F811
    env.runs.doc["directionEditor"] = EDITOR_VERSION

    def boom(*_args, **_kwargs):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(editor, "editor_payload", boom)
    result = await _process(env, [direction_reply()])
    doc = env.runs.doc
    assert result["status"] == "completed" and doc["status"] == "ready" and doc["editorPass"]["reason"] == "error"
    assert len(env.provider.calls) == 1


@pytest.mark.asyncio
async def test_with_the_reading_the_editor_gets_it_and_its_takes_are_stored(env):  # noqa: F811
    env.runs.doc.update({"directionEditor": EDITOR_VERSION, "directionReading": READING_VERSION})
    edited = _edited(takes=True)
    await _process(env, [_fixture_extended(), edited])

    second = env.provider.calls[1]
    sent = json.loads(second["prompt"])
    assert sent["reading"]["viewer_question"] == "누가 구하는가?"
    assert "take" not in sent["draft_direction"]["shots"][0]  # the editor sees the package draft
    assert {f["code"] for f in sent["code_found"]} == {"KEY_CROWDED"}
    assert "take" in second["schema"]["$defs"]["payload"]["properties"]["shots"]["items"]["properties"]
    doc = env.runs.doc
    assert doc["editorPass"]["outcome"] == "edited"
    assert doc["reading"]["viewer_question"] == "누가 구하는가?"  # the reading is the draft's
    assert doc["reading"]["shots"][0]["take"]["path"] == "push_in"  # the takes are the edit's
    assert "take" not in doc["direction"]["shots"][0] and "review" not in doc["direction"]


@pytest.mark.parametrize("on", [True, False])
@pytest.mark.asyncio
async def test_how_a_shot_starts_is_told_and_measured_only_with_one_truth_per_shot(env, monkeypatch, on):  # noqa: F811
    for name in ("rc3_place_plan_enabled", "rc4_shot_agreement_enabled"):
        monkeypatch.setattr(handler.settings, name, on)
    draft = copy.deepcopy(direction_reply())
    shot = draft["payload"]["shots"][0]
    shot["acting"] = [{**shot["acting"][0], "instruction": "감고 있던 눈을 번쩍 뜬다."}]
    shot["entry_state"], shot["asset_ids"] = "침대에 누워 눈을 번쩍 뜨고 있다.", []
    env.runs.doc["directionEditor"] = EDITOR_VERSION
    await _process(env, [draft, _edited()])
    first, second = env.provider.calls
    assert all((RC4_START_STATE_RULES in call["system_instruction"]) is on for call in (first, second))
    told = [f for f in json.loads(second["prompt"])["code_found"] if f["code"] == "START_AFTER_CHANGE"]
    assert bool(told) is on


@pytest.mark.asyncio
async def test_a_blocked_draft_is_never_edited(env):  # noqa: F811
    env.runs.doc["directionEditor"] = EDITOR_VERSION
    result = await _process(env, [direction_reply("blocked")])
    assert len(env.provider.calls) == 1 and result["direction_status"] == "blocked"
    assert "editorPass" not in env.runs.doc


@pytest.mark.asyncio
async def test_an_edit_of_a_direction_the_editor_made_gets_the_shot_rules(edit_env, monkeypatch):  # noqa: F811
    from fastapi import HTTPException
    edit_env.doc["directionEditor"] = EDITOR_VERSION
    edit_env.run["brief"] = {"text_policy": {"overlays": [], "scene_text": []}}
    with pytest.raises(HTTPException) as exc:
        await route.edit_rc3_direction(_edit_request(edit_env, fields={"composition": "화면 아래 자막이 뜬다."}), USER)
    assert exc.value.detail["errors"] == ["SHOT_TEXT_POLICY:SH1"]
    assert rc3_direction.run_check_direction(edit_env.doc["direction"], edit_env.run["script"], edit_env.doc["assets"]) == []
