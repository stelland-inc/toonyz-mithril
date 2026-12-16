"""Step 4 direction reading v3 (STEP4_FINAL_QUALITY_REPORT.md): prompt, schema, split, reading checks, shot rules,
approval, settings, worker, edit route and the forward-only mark. Deterministic: no provider call."""

from __future__ import annotations

import copy
import dataclasses
import json

import pytest
from fastapi import HTTPException
from jsonschema import Draft202012Validator

from app.core import rc3_direction, rc3_direction_reading as reading_core, rc3_script, rc3_workflow
from app.prompts import rc3_templates as templates
from app.prompts.rc3 import contracts
from app.prompts.rc3_direction_craft import RC3_DIRECTION_CRAFT_RULES
from app.prompts.rc3_direction_reading import (
    RC3_DIRECTION_READING_RULES,
    READING_VERSION,
    TAKE_PATHS,
    extend_direction_schema,
)
from app.prompts.rc3_language import language_lines
from app.prompts.rc3_shot_budget import RC3_SHOT_BUDGET_RULES
from app.prompts.rc3_shot_rules import RC3_ONE_FRAMING_RULES
from app.prompts.registry import ALL_PROMPT_TEMPLATES

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")

PROMPTS = contracts.ROOT / "prompts"

# --------------------------------------------------------------------------- fixtures: a 3-scene episode

SCRIPT = {
    "adaptation_changes": [],
    "scenes": [
        {
            "scene_id": "SC1", "location_ref": "L1", "time_context": "밤", "purpose": "평온한 일상", "estimated_duration_sec": 10,
            "beats": [
                {"beat_id": "B1", "kind": "action", "actor_refs": ["P1"], "text": "인물이 집에 돌아온다.", "delivery": "visual", "source_refs": ["S1"], "event_refs": ["E1"]},
                {"beat_id": "B2", "kind": "dialogue", "actor_refs": ["P1"], "text": "다녀왔어.", "delivery": "spoken", "source_refs": ["S1"], "event_refs": ["E2"]},
            ],
        },
        {
            "scene_id": "SC2", "location_ref": "L1", "time_context": "밤", "purpose": "낯선 방문자", "estimated_duration_sec": 10,
            "beats": [
                {"beat_id": "B3", "kind": "action", "actor_refs": ["P1", "P2"], "text": "문을 열자 낯선 사람이 서 있다.", "delivery": "visual", "source_refs": ["S2"], "event_refs": ["E3"]},
                {"beat_id": "B4", "kind": "reaction", "actor_refs": ["P1"], "text": "인물이 얼어붙는다.", "delivery": "visual", "source_refs": ["S2"], "event_refs": ["E3"]},
            ],
        },
        {
            "scene_id": "SC3", "location_ref": "L2", "time_context": "밤", "purpose": "경고", "estimated_duration_sec": 10,
            "beats": [
                {"beat_id": "B5", "kind": "dialogue", "actor_refs": ["P2"], "text": "위험이 다가온다.", "delivery": "spoken", "source_refs": ["S3"], "event_refs": ["E4"]},
                {"beat_id": "B6", "kind": "reaction", "actor_refs": ["P1"], "text": "인물이 문을 닫는다.", "delivery": "visual", "source_refs": ["S3"], "event_refs": []},
            ],
        },
    ],
}
STORY_PACK = {
    "entities": [],
    "locations": [],
    "unknowns": [],
    "events": [{"event_id": e, "cause": "c", "result": "r", "source_refs": ["S1"], "knowledge_state": "k"} for e in ("E1", "E2", "E3", "E4", "E9")],
}


def _shot(shot_id, scene_id, beats, *, composition="미디엄 샷. 인물이 서 있다.", camera="고정된 카메라.", acting=None):
    return {
        "shot_id": shot_id, "scene_id": scene_id, "primary_beat_ids": beats, "purpose": "목적", "entry_state": "전",
        "exit_state": "후", "camera_movement": camera, "focus": "인물", "composition": composition,
        "acting": acting or [], "audio_intent": "정적", "asset_ids": [],
    }


def _direction():
    return {
        "shots": [
            _shot("SH1", "SC1", ["B1", "B2"]),
            _shot("SH2", "SC2", ["B3"]),
            _shot("SH3", "SC2", ["B4"], acting=[{"actor_ref": "P1", "beat_id": "B4", "instruction": "숨을 멈춘다"}]),
            _shot("SH4", "SC3", ["B5", "B6"]),
        ]
    }


def _must(beat_id):
    return {"beat_id": beat_id, "effect": "숨이 멎는다", "withhold": "음악", "one_take": "문 안쪽 낮은 자리에서 얼굴에 머문다"}


def _reading():
    return {
        "viewer_question": "이 방문자는 누구인가?",
        "last_image": "닫힌 문에 기댄 얼굴. 경고는 남아 있다.",
        "must_land": [_must("B3"), _must("B5")],
        "scenes": [
            {"scene_id": "SC1", "turn": "일상에서 기다림으로", "contrast": "첫 장면", "tension": 1},
            {"scene_id": "SC2", "turn": "기다림에서 낯섦으로", "contrast": "밝음에서 어둠", "tension": 3},
            {"scene_id": "SC3", "turn": "낯섦에서 공포로", "contrast": "정적", "tension": 5},
        ],
    }


# The faces each default shot's take sees; every reaction beat of SCRIPT is on a seen face.
FACES = {"SH1": ["P1"], "SH2": ["P1", "P2"], "SH3": ["P1"], "SH4": ["P1", "P2"]}


def _take(faces=("P1",), path="static", reason="머문다"):
    return {"path": path, "reason": reason, "faces_seen": list(faces)}


def _extended_reply(direction=None, reading=None, takes=None, status="ready"):
    direction = copy.deepcopy(direction or _direction())
    takes = takes or {}
    shots = []
    for shot in direction["shots"]:
        extended = {}
        for key, value in shot.items():
            extended[key] = value
            if key == "primary_beat_ids":
                extended["take"] = takes.get(shot["shot_id"], _take(FACES.get(shot["shot_id"], ["P1"])))
        shots.append(extended)
    return {"reading": reading if reading is not None else _reading(), "status": status, "payload": {"shots": shots}, "issues": []}


def _codes(advice):
    return [item["code"] for item in advice]


# --------------------------------------------------------------------------- the prompt


def _text(name):
    return (PROMPTS / name).read_bytes().decode("utf-8")


def test_reading_template_is_package_text_then_every_block_in_order():
    rendered = templates.ACTIVE_RC3_DIRECTION_READING_PROMPT.render()
    package = _text("00_common.txt") + "\n\n" + _text("03_direction.txt")
    assert rendered == "\n\n".join((
        package, language_lines("direction"), RC3_ONE_FRAMING_RULES, RC3_SHOT_BUDGET_RULES, RC3_DIRECTION_CRAFT_RULES,
        RC3_DIRECTION_READING_RULES,
    ))
    assert rendered.startswith(package)  # the package text stays a byte-identical prefix


def same_template(a, b) -> bool:
    """The registry's entry and the active template are one prompt: the same ID, version, model, content hash, hashed
    constants and render function (by its module and name). Not ``is``: the registry keeps the objects of the first
    import, and ``test_rc3_templates`` reloads ``rc3_templates``, which makes new, equal ones, so identity would depend
    on the order the files run in (L5-14)."""
    def key(x):
        return x.id, x.version, x.model, x.content_hash, x._hash_extra, x._render.__module__, x._render.__qualname__
    return key(a) == key(b)


def test_same_template_tells_templates_apart():
    reading = templates.ACTIVE_RC3_DIRECTION_READING_PROMPT
    assert same_template(reading, reading)
    assert same_template(reading, dataclasses.replace(reading))  # a new, equal object (what a reload makes)
    assert not same_template(reading, templates.ACTIVE_RC3_DIRECTION_PROMPT)
    for change in ({"id": "other"}, {"version": "v9"}, {"model": "other"}, {"_hash_extra": ("x",)},
                   {"_render": lambda **_: ""}):
        assert not same_template(reading, dataclasses.replace(reading, **change)), change


def test_reading_template_is_registered_and_chosen_only_for_a_marked_direction():
    ids = {t.id: t for t in ALL_PROMPT_TEMPLATES}
    assert same_template(ids["rc3_direction_reading"], templates.ACTIVE_RC3_DIRECTION_READING_PROMPT)
    assert templates.ACTIVE_RC3_DIRECTION_READING_PROMPT.version == "v5" and READING_VERSION == 3
    for one_framing in (False, True):
        for budget in (False, True):
            assert templates.direction_template(one_framing, budget, True) is templates.ACTIVE_RC3_DIRECTION_READING_PROMPT
            assert templates.direction_template(one_framing, budget) is not templates.ACTIVE_RC3_DIRECTION_READING_PROMPT
    assert templates.direction_template(False, False) is templates.ACTIVE_RC3_DIRECTION_PROMPT


def test_reading_block_is_short_and_asks_for_what_must_land():
    block = RC3_DIRECTION_READING_RULES
    assert block.startswith("## 연출 해석")
    for needle in ("`reading`을 맨 먼저", "대본 전체", "대본을 고치지 않는다", "must_land", "withhold", "faces_seen", "reaction"):
        assert needle in block, needle
    assert len(block) < 900  # v2 was five times longer and cost twice as much for little


def test_the_craft_rules_hold_the_text_policy_and_the_first_frame():
    for needle in ("text_policy", "첫 프레임", "entry_state", "allow_voiceover", "보이지 않는 연기", "대본에 없는 대사"):
        assert needle in RC3_DIRECTION_CRAFT_RULES, needle


# --------------------------------------------------------------------------- the schema


@pytest.mark.parametrize("base", ["full", "gemini"])
def test_extended_schema_puts_the_reading_first_and_the_take_before_the_prose(base):
    package = rc3_script.full_schema("direction") if base == "full" else rc3_script.gemini_schema("direction")
    before = json.dumps(package, sort_keys=True)
    schema = extend_direction_schema(package)

    assert json.dumps(package, sort_keys=True) == before  # the package schema is never changed
    assert list(schema["properties"])[0] == "reading" and schema["required"][0] == "reading"
    shot = schema["$defs"]["payload"]["properties"]["shots"]["items"]
    order = list(shot["properties"])
    assert order[order.index("primary_beat_ids") + 1] == "take" and "take" in shot["required"]
    assert order.index("take") < order.index("composition")
    assert shot["properties"]["take"]["properties"]["path"]["enum"] == list(TAKE_PATHS)


def test_a_full_extended_reply_validates_against_the_extended_full_schema():
    schema = extend_direction_schema(rc3_script.full_schema("direction"))
    assert list(Draft202012Validator(schema).iter_errors(_extended_reply())) == []
    broken = _extended_reply()
    broken["reading"]["scenes"][0]["tension"] = 9
    assert list(Draft202012Validator(schema).iter_errors(broken))


# --------------------------------------------------------------------------- splitting the reply


def test_split_leaves_exactly_the_package_reply_and_keeps_the_takes():
    reply = _extended_reply(takes={"SH3": _take(["P1", "P2"], "push_in")})
    frozen = copy.deepcopy(reply)
    split = reading_core.split_reply(reply)

    assert reply == frozen  # the input is not changed
    assert "reading" not in split.reply
    assert contracts.schema_errors("direction", split.reply) == []
    assert contracts.check_direction(split.reply["payload"], SCRIPT, []) == []
    assert split.reply["payload"] == _direction()
    assert split.reading == _reading()
    assert [n["shot_id"] for n in split.notes] == ["SH1", "SH2", "SH3", "SH4"]
    assert split.notes[2]["take"] == _take(["P1", "P2"], "push_in")


def test_split_handles_a_blocked_reply_and_a_reply_that_is_not_an_object():
    blocked = {"reading": _reading(), "status": "blocked", "payload": None, "issues": [{"code": "C", "path": "p", "message": "m", "repair_owner": "02"}]}
    split = reading_core.split_reply(blocked)
    assert split.reply["payload"] is None and split.notes == [] and split.reading == _reading()
    assert reading_core.split_reply("nonsense").reply == "nonsense"


def test_the_call_validator_checks_only_the_package_part():
    reply = _extended_reply()
    reply["reading"] = {"anything": "broken"}
    reply["payload"]["shots"][0]["take"] = {"path": "teleport"}
    assert reading_core.package_schema_errors(reply) == []  # a broken reading never fails the paid call
    reply["payload"]["shots"][0].pop("purpose")
    assert reading_core.package_schema_errors(reply)  # a broken package shot still does


def test_shots_are_named_as_the_page_reads_them():
    payload, mapping = reading_core.canonical_shot_ids(_direction(), SCRIPT)
    assert [x["shot_id"] for x in payload["shots"]] == ["S01_SH01", "S02_SH01", "S02_SH02", "S03_SH01"]
    assert mapping == {"SH1": "S01_SH01", "SH2": "S02_SH01", "SH3": "S02_SH02", "SH4": "S03_SH01"}
    again, _ = reading_core.canonical_shot_ids(payload, SCRIPT)
    assert again == payload
    split, _ = reading_core.canonical_split(reading_core.split_reply(_extended_reply()), SCRIPT)
    assert [n["shot_id"] for n in split.notes] == [x["shot_id"] for x in payload["shots"]]
    assert {k: v for k, v in payload["shots"][0].items() if k != "shot_id"} == {k: v for k, v in _direction()["shots"][0].items() if k != "shot_id"}


@pytest.mark.parametrize("breakage", [
    lambda shots: shots[1].update(shot_id="SH1"), lambda shots: shots[1].update(shot_id=""),
    lambda shots: shots[1].update(scene_id="SC9"), lambda shots: shots.append("not a shot"),
], ids=["used twice", "missing", "another scene", "not a shot"])
def test_shot_names_are_left_alone_when_they_cannot_be_told_apart(breakage):
    direction = _direction()
    breakage(direction["shots"])
    assert reading_core.canonical_shot_ids(direction, SCRIPT) == (direction, {})
    assert reading_core.canonical_shot_ids(None, SCRIPT) == (None, {})


# --------------------------------------------------------------------------- the reading and its advice


def _build(reply=None, direction=None):
    split = reading_core.split_reply(reply or _extended_reply())
    linked = direction if direction is not None else split.reply["payload"]
    return reading_core.build_reading(split, linked, SCRIPT, STORY_PACK)


def test_a_consistent_reading_is_kept_whole_with_no_advice():
    reading, advice = _build()
    assert advice == []
    assert reading["version"] == READING_VERSION
    assert {k: reading[k] for k in _reading()} == _reading()
    assert [s["take"]["path"] for s in reading["shots"]] == ["static"] * 4


def test_a_missing_reading_keeps_the_takes_and_says_so():
    reply = _extended_reply()
    reply.pop("reading")
    reading, advice = _build(reply)
    assert _codes(advice) == ["READING_MISSING"]
    assert "must_land" not in reading and len(reading["shots"]) == 4


@pytest.mark.parametrize("breakage", [lambda r: r.pop("viewer_question"), lambda r: r.update(must_land=[]), lambda r: r.update(extra=1)])
def test_an_invalid_reading_is_dropped_never_the_direction(breakage):
    raw = _reading()
    breakage(raw)
    reading, advice = _build(_extended_reply(reading=raw))
    assert _codes(advice) == ["READING_INVALID"] and "must_land" not in reading and len(reading["shots"]) == 4


def test_nothing_valid_gives_no_reading():
    split = reading_core.SplitReply({}, None, [])
    reading, advice = reading_core.build_reading(split, None, SCRIPT, STORY_PACK)
    assert reading is None and _codes(advice) == ["READING_MISSING"]


def test_scenes_out_of_order_or_missing_are_named():
    reading = _reading()
    reading["scenes"] = [reading["scenes"][1], reading["scenes"][0]]
    _, advice = _build(_extended_reply(reading=reading))
    assert advice[0] == {"code": "READING_SCENES", "ref": None, "detail": {"expected": ["SC1", "SC2", "SC3"], "got": ["SC2", "SC1"]}}


def test_a_moment_that_is_not_in_the_script_is_named():
    reading = _reading()
    reading["must_land"].append(_must("B99"))
    _, advice = _build(_extended_reply(reading=reading))
    assert {"code": "READING_BEAT", "ref": "B99"} in advice


@pytest.mark.parametrize("tensions, expected", [((3, 3, 3), "TENSION_FLAT"), ((4, 5, 4), "TENSION_ALL_HIGH"), ((1, 3, 5), None)])
def test_tension_needs_contrast(tensions, expected):
    reading = _reading()
    for scene, value in zip(reading["scenes"], tensions):
        scene["tension"] = value
    _, advice = _build(_extended_reply(reading=reading))
    assert _codes(advice) == ([expected] if expected else [])


def test_a_moment_packed_with_other_beats_is_flagged():
    direction = {"shots": [_shot("SH1", "SC1", ["B1", "B2"]), _shot("SH2", "SC2", ["B3", "B4"]), _shot("SH4", "SC3", ["B5", "B6"])]}
    direction["shots"][1]["primary_beat_ids"] = ["B3", "B4", "B4b"]
    _, advice = _build(_extended_reply(direction=direction), direction=direction)
    assert {"code": "KEY_MOMENT_CROWDED", "ref": "SH2/B3", "detail": {"beats": 3}} in advice


def test_a_reaction_on_a_face_the_camera_does_not_see_is_named():
    reply = _extended_reply(takes={"SH3": _take(["P2"])})  # B4 is P1's reaction
    _, advice = _build(reply)
    assert {"code": "REACTION_UNSEEN", "ref": "SH3/B4", "detail": {"actor": "P1"}} in advice
    assert reading_core.reactions_unseen([], _direction(), SCRIPT) == []  # no take, not judged


def test_lines_that_do_not_fit_a_clip_are_measured():
    script = copy.deepcopy(SCRIPT)
    script["scenes"][2]["beats"][0]["text"] = "가" * 60
    direction = _direction()
    split = reading_core.split_reply(_extended_reply())
    _, advice = reading_core.build_reading(split, direction, script, STORY_PACK)
    item = next(a for a in advice if a["code"] == "SHOT_LINES_TOO_LONG")
    assert item["ref"] == "SH4" and item["detail"]["lines"] == 1 and item["detail"]["seconds"] > item["detail"]["limit"] == 10
    assert reading_core.lines_too_long(_direction(), SCRIPT) == {}


def test_text_that_may_hold_two_pictures_is_advice_only():
    direction = _direction()
    direction["shots"][1]["composition"] = "다음 컷은 문 앞의 발."
    _, advice = _build(_extended_reply(direction=direction), direction=direction)
    assert {"code": "FRAMING_MAY_BREAK", "ref": "SH2"} in advice
    assert reading_core.shot_rule_codes(direction, {"target_duration_sec": 20}, SCRIPT) == []


def test_invalid_takes_are_dropped_per_shot():
    reading, advice = _build(_extended_reply(takes={"SH2": {"path": "teleport", "reason": "r", "faces_seen": []}}))
    assert [a["code"] for a in advice if a["ref"] == "SH2"] == ["SHOT_NOTE_INVALID"]  # named once
    assert [s["shot_id"] for s in reading["shots"]] == ["SH1", "SH3", "SH4"]


def test_scenes_with_more_shots_than_their_time_are_named():
    direction = {"shots": [
        _shot("SH1", "SC1", ["B1"]), _shot("SH1b", "SC1", ["B2"]),
        _shot("SH2", "SC2", ["B3"]), _shot("SH3", "SC2", ["B4"]),
        _shot("SH4", "SC3", ["B5"]), _shot("SH5", "SC3", ["B6"]),
    ]}
    script = copy.deepcopy(SCRIPT)
    script["scenes"][2]["estimated_duration_sec"] = 6  # 2 shots x 4 s = 8 s > 6.9 s
    assert reading_core.scene_time_advice(direction, script) == [
        {"code": "SCENE_SHOTS_OVER_TIME", "ref": "SC3", "detail": {"shots": 2, "estimatedSec": 6}}
    ]


# --------------------------------------------------------------------------- the shot rules


@pytest.mark.parametrize(
    "composition, camera",
    [
        ("미디엄 샷. 인물이 문을 연다. 다음 컷은 놀란 얼굴의 클로즈업.", "고정"),
        ("손을 클로즈업한다. 이어서 잠이 덜 깬 인물의 얼굴을 보여준다.", "정적"),
        ("두 사람의 얼굴을 번갈아 비춘다.", "정적"),
        ("짧은 컷들로 준비하는 모습을 빠르게 보여준다(몽타주).", "핸드헬드"),
        ("방문자의 바스트 샷. 그가 말한다. 그 말을 들은 인물의 눈을 익스트림 클로즈업으로 담는다.", "정적. 카메라 움직임 없음."),
        ("Wide shot of the street, then cut to her face.", "locked"),
        ("문틈 로우 앵글. 화면이 전환되며 복도가 보인다.", "고정"),
    ],
)
def test_text_that_changes_the_picture_inside_one_shot_breaks_one_framing(composition, camera):
    assert reading_core.framing_break({"composition": composition, "camera_movement": camera, "focus": "인물"})


@pytest.mark.parametrize(
    "composition, camera, focus",
    [
        ("미디엄 샷. 인물이 문을 열고 들어온다. 이어서 가방을 내려놓는다.", "고정", "인물"),
        ("미디엄 샷에서 시작해 인물의 얼굴 클로즈업까지 다가간다.", "천천히 푸시 인", "인물"),
        ("다시 두 사람을 비추는 미디엄 샷. 은호의 모습이 서서히 사라진다.", "정적", "은호"),
        ("어깨 너머로 두 사람을 잡는 미디엄 샷.", "정적", "은호에서 나린으로 초점이 이동한다"),
        ("인물의 손을 클로즈업한다. 손가락이 떨린다.", "정적", "손"),
    ],
)
def test_one_continuous_framing_is_not_flagged(composition, camera, focus):
    assert not reading_core.framing_break({"composition": composition, "camera_movement": camera, "focus": focus})


TEXT_BRIEF = {"target_duration_sec": 60, "text_policy": {"overlays": [], "scene_text": []}}


def test_shot_rule_codes_name_each_text_break_then_the_budget():
    direction = _direction()
    direction["shots"][1]["composition"] = "화면 하단에 자막이 뜬다. 다음 컷은 문 앞의 발."
    assert reading_core.shot_rule_codes(direction, {**TEXT_BRIEF, "target_duration_sec": 20}, SCRIPT) == ["SHOT_TEXT_POLICY:SH2"]  # 4 shots: 3-5
    assert reading_core.shot_rule_codes(direction, TEXT_BRIEF, SCRIPT) == ["SHOT_TEXT_POLICY:SH2", "SHOT_BUDGET"]
    assert reading_core.shot_rule_codes(direction, {}, SCRIPT) == []  # no policy, no target
    sixteen = {"shots": [_shot(f"S{i}", "SC1", []) for i in range(16)]}
    assert reading_core.shot_rule_codes(sixteen, {"target_duration_sec": 60}, SCRIPT) == ["SHOT_BUDGET"]  # 10-14 for 60 s


def test_run_check_direction_adds_shot_rules_only_when_asked():
    direction = _direction()
    direction["shots"][0]["composition"] = "자막이 뜬다."
    assert rc3_direction.run_check_direction(direction, SCRIPT, []) == []  # unmarked: exactly as before
    assert rc3_direction.run_check_direction(direction, SCRIPT, [], shot_rules=True, brief=TEXT_BRIEF) == ["SHOT_TEXT_POLICY:SH1", "SHOT_BUDGET"]
    broken = copy.deepcopy(direction)
    broken["shots"][0].pop("purpose")
    errors = rc3_direction.run_check_direction(broken, SCRIPT, [], shot_rules=True, brief=TEXT_BRIEF)
    assert errors and all(e.startswith("SCHEMA") for e in errors)  # a schema failure is reported alone


# --------------------------------------------------------------------------- approval


def test_shot_rule_codes_have_decided_repairs():
    assert rc3_workflow.repairs_for("SHOT_MULTI_FRAMING:S03_SH05") == (rc3_workflow.EDIT, rc3_workflow.OVERRIDE, rc3_workflow.RERUN)
    assert rc3_workflow.repairs_for("SHOT_TEXT_POLICY:S03_SH05") == (rc3_workflow.EDIT, rc3_workflow.OVERRIDE, rc3_workflow.RERUN)
    assert rc3_workflow.repairs_for("SHOT_BUDGET") == (rc3_workflow.OVERRIDE, rc3_workflow.RERUN)


def test_shot_rules_block_strict_approval_until_a_reason_is_given():
    doc = {"status": "ready", "direction": _direction(), "directionDigest": "d1",
           "checkErrors": ["SHOT_TEXT_POLICY:SH1", "SHOT_BUDGET"]}
    pd = {"id": "u1", "name": "PD"}
    with pytest.raises(rc3_workflow.ApprovalRefusedError) as exc:
        rc3_workflow.approve_direction(doc, "d1", pd, strict=True, script_current=True)
    assert exc.value.code == "override_reason_required"
    approval = rc3_workflow.approve_direction(doc, "d1", pd, strict=True, script_current=True,
                                              reason="The sign is part of the set.")
    assert approval["override"]["codes"] == ["SHOT_TEXT_POLICY:SH1", "SHOT_BUDGET"]
    assert rc3_workflow.approval_is_clean({**doc, "approval": approval})


# --------------------------------------------------------------------------- settings


def test_the_mark_is_a_positive_reading_version():
    assert reading_core.is_marked({"directionReading": 1})
    for doc in (None, {}, {"directionReading": 0}, {"directionReading": True}, {"directionReading": "1"}):
        assert not reading_core.is_marked(doc)


# --------------------------------------------------------------------------- the worker (fakes from the handler tests)

from tests.test_rc3_direction_handler import (  # noqa: E402
    DIRECTION as FIXTURE_DIRECTION,
    _process,
    direction_reply,
    env,  # noqa: F401 - the fixture
)


def _fixture_reading():
    return {"viewer_question": "누가 구하는가?", "last_image": "구조", "must_land": [_must("B3")],
            "scenes": [{"scene_id": "SC1", "turn": "위험에서 구조로", "contrast": "첫 장면", "tension": 4}]}


def _fixture_extended(composition=None, faces=("P1", "P2")):
    reply = _extended_reply(direction=copy.deepcopy(FIXTURE_DIRECTION), reading=_fixture_reading(), takes={"SH1": _take(faces)})
    if composition:
        reply["payload"]["shots"][0]["composition"] = composition
    return reply


@pytest.mark.asyncio
async def test_a_marked_direction_is_directed_with_the_reading_and_stores_it(env):  # noqa: F811
    env.runs.doc["directionReading"] = READING_VERSION
    result = await _process(env, [_fixture_extended("위험과 인물. 다음 컷은 인물의 얼굴.")])

    assert len(env.provider.calls) == 1  # no editor without its own mark
    call = env.provider.calls[0]
    assert "## 연출 해석" in call["system_instruction"]
    assert list(call["schema"]["properties"])[0] == "reading"
    assert "allOf" not in call["schema"]  # the Gemini copy
    doc = env.runs.doc
    assert result["status"] == "completed" and doc["status"] == "ready"
    assert "take" not in doc["direction"]["shots"][0]  # the stored shot is the package shot
    assert doc["directionDigest"] == contracts.digest(doc["direction"])
    assert doc["reading"]["viewer_question"] == "누가 구하는가?"
    assert doc["reading"]["shots"][0]["take"]["path"] == "static"
    # The package fixture packs all three beats into one shot, so the moment that must land is crowded.
    assert {"code": "KEY_MOMENT_CROWDED", "ref": "S01_SH01/B3", "detail": {"beats": 3}} in doc["directionAdvice"]
    assert {"code": "FRAMING_MAY_BREAK", "ref": "S01_SH01"} in doc["directionAdvice"]
    assert doc["direction"]["shots"][0]["shot_id"] == "S01_SH01"
    assert doc["checkErrors"] == [] and "framingWarnings" not in doc and "editorPass" not in doc


@pytest.mark.asyncio
async def test_a_marked_direction_keeps_its_shots_when_the_reading_is_broken(env):  # noqa: F811
    env.runs.doc["directionReading"] = READING_VERSION
    reply = _fixture_extended()
    reply["reading"] = {"viewer_question": 3}
    await _process(env, [reply])

    doc = env.runs.doc
    assert doc["status"] == "ready" and doc["checkErrors"] == []
    assert "READING_INVALID" in _codes(doc["directionAdvice"])
    assert "must_land" not in doc["reading"] and len(doc["reading"]["shots"]) == 1
    assert env.queue.failures == []


@pytest.mark.asyncio
async def test_a_reading_check_that_crashes_never_costs_the_direction(env, monkeypatch):  # noqa: F811
    env.runs.doc["directionReading"] = READING_VERSION

    def boom(*_args, **_kwargs):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(reading_core, "build_reading", boom)
    result = await _process(env, [_fixture_extended()])

    doc = env.runs.doc
    assert result["status"] == "completed" and doc["status"] == "ready"
    assert doc["reading"] is None and _codes(doc["directionAdvice"]) == ["READING_INVALID"]
    assert "take" not in doc["direction"]["shots"][0]


@pytest.mark.asyncio
async def test_a_marked_blocked_direction_stores_its_reading(env):  # noqa: F811
    env.runs.doc["directionReading"] = READING_VERSION
    blocked = direction_reply("blocked")
    blocked["reading"] = _fixture_reading()
    result = await _process(env, [blocked])

    assert result["direction_status"] == "blocked"
    assert env.runs.doc["reading"]["viewer_question"] == "누가 구하는가?"
    assert env.runs.doc["reading"]["shots"] == []


@pytest.mark.asyncio
async def test_an_unmarked_direction_is_directed_exactly_as_before(env):  # noqa: F811
    await _process(env, [direction_reply()])

    call = env.provider.calls[0]
    assert "## 연출 해석" not in call["system_instruction"]
    assert "reading" not in call["schema"]["properties"]
    doc = env.runs.doc
    assert "reading" not in doc and "directionAdvice" not in doc and "editorPass" not in doc
    assert len(env.provider.calls) == 1
    assert doc["direction"]["shots"][0]["shot_id"] == FIXTURE_DIRECTION["shots"][0]["shot_id"]  # its own name is kept
    assert doc["checkErrors"] == []


# --------------------------------------------------------------------------- the edit route and the submit mark

from tests.test_rc3_direction_route import (  # noqa: E402
    REQUEST,
    USER,
    _approved_run,
    _edit_request,
    _service,
    edit_env,  # noqa: F401 - the fixture
    route,
)


@pytest.mark.asyncio
async def test_an_edit_that_adds_text_to_a_marked_direction_is_refused(edit_env, monkeypatch):  # noqa: F811
    edit_env.doc["directionReading"] = 1
    edit_env.run["brief"] = {"text_policy": {"overlays": [], "scene_text": []}}
    with pytest.raises(HTTPException) as exc:
        await route.edit_rc3_direction(_edit_request(edit_env, fields={"composition": "화면 아래 자막이 뜬다."}), USER)
    assert exc.value.status_code == 422 and exc.value.detail["errors"] == ["SHOT_TEXT_POLICY:SH1"]
    assert edit_env.calls == []


@pytest.mark.asyncio
async def test_an_edit_that_removes_the_text_clears_the_code(edit_env, monkeypatch):  # noqa: F811
    edit_env.doc["directionReading"] = 1
    edit_env.run["brief"] = {"text_policy": {"overlays": [], "scene_text": []}}
    edit_env.doc["direction"]["shots"][0]["composition"] = "화면 아래 자막이 뜬다."
    edit_env.doc["directionDigest"] = rc3_direction.direction_digest(edit_env.doc["direction"])
    edit_env.doc["checkErrors"] = ["SHOT_TEXT_POLICY:SH1"]

    await route.edit_rc3_direction(_edit_request(edit_env, fields={"composition": "인물과 위험이 한 화면에."}), USER)
    assert edit_env.kwargs["check_errors"] == []


@pytest.mark.asyncio
async def test_an_unmarked_direction_never_gets_the_shot_rules_on_edit(edit_env, monkeypatch):  # noqa: F811
    await route.edit_rc3_direction(_edit_request(edit_env, fields={"composition": "화면 아래 자막이 뜬다."}), USER)
    assert edit_env.kwargs["check_errors"] == []


@pytest.mark.asyncio
async def test_every_new_direction_is_marked_with_the_reading_version(monkeypatch):
    """Always on since intent/1080-rc3-switches-are-too-many-to-set."""
    service, runs, _ = _service(monkeypatch, _approved_run())
    await service.create_rc3_direction_job(REQUEST, "u1")
    assert runs.created[0][3]["directionReading"] == READING_VERSION
