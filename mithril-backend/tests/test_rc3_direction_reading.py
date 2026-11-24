"""Step 4 direction reading (STEP4_DIRECTION_TARGET_ARCHITECTURE.md): prompt, schema, split, reading checks, shot rules,
approval, settings, worker, edit route and the forward-only mark. Deterministic: no provider call."""

from __future__ import annotations

import copy
import json

import pytest
from fastapi import HTTPException
from jsonschema import Draft202012Validator

from app.config import Settings, get_settings
from app.core import rc3_direction, rc3_direction_reading as reading_core, rc3_script, rc3_workflow
from app.prompts import rc3_templates as templates
from app.prompts.rc3 import contracts
from app.prompts.rc3_direction_reading import (
    FRAMING_ANGLES,
    FRAMING_SIZES,
    RC3_DIRECTION_READING_RULES,
    READING_VERSION,
    STORY_ROLES,
    extend_direction_schema,
)
from app.prompts.rc3_language import language_lines
from app.prompts.rc3_shot_budget import RC3_SHOT_BUDGET_RULES
from app.prompts.rc3_shot_rules import RC3_ONE_FRAMING_RULES
from app.prompts.registry import ALL_PROMPT_TEMPLATES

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


def _plan(shows="인물의 얼굴.", camera="고정.", size="close_up", angle="eye_level"):
    return {"framing": {"size": size, "angle": angle}, "camera": camera, "shows": shows}


def _moment(beat_id, treatment="멈춘다", plan=None):
    return {"beat_id": beat_id, "why": "공개", "treatment": treatment, "shots": plan or [_plan()]}


def _scene(scene_id, role, reveals, tension, *, moments=(), shifts=()):
    return {
        "scene_id": scene_id, "story_role": role, "dramatic_purpose": "왜", "audience": {"knows": "a", "learns": "b"},
        "reveals": list(reveals), "feeling": {"start": "평온", "end": "불안"},
        "character_shifts": [{"actor_ref": a, "start": "평온", "end": "공포"} for a in shifts],
        "tension": {"start": tension[0], "end": tension[1]},
        "key_moments": [_moment(b) for b in moments],
        "visual_approach": "고정된 카메라와 침묵",
    }


def _reading():
    return {
        "story": {"premise": "평범한 밤에 낯선 방문자가 경고를 남긴다.", "emotional_arc": "평온에서 불안으로"},
        "scenes": [
            _scene("SC1", "opening", ["E1", "E2"], (1, 2), moments=["B1"], shifts=["P1"]),
            _scene("SC2", "inciting_incident", ["E3"], (2, 4), moments=["B4"], shifts=["P1"]),
            _scene("SC3", "turning_point", ["E4"], (5, 3), moments=["B5"], shifts=["P2"]),
        ],
        "script_notes": [{"ref": "B3", "note": "방문자의 얼굴이 먼저 보이면 공개가 약해진다."}],
    }


def _note(shot_id, size="medium", angle="eye_level", reactions=()):
    return {
        "framing": {"size": size, "angle": angle},
        "camera_reason": "관계를 보여준다.",
        "reactions": [{"actor_ref": a, "instruction": "숨죽여 본다"} for a in reactions],
    }


def _extended_reply(direction=None, reading=None, notes=None, status="ready"):
    direction = copy.deepcopy(direction or _direction())
    notes = notes or {}
    shots = []
    for shot in direction["shots"]:
        note = notes.get(shot["shot_id"], _note(shot["shot_id"]))
        extended = {}
        for key, value in shot.items():
            extended[key] = value
            if key == "primary_beat_ids":
                extended["framing"] = note["framing"]
                extended["camera_reason"] = note["camera_reason"]
            if key == "acting":
                extended["reactions"] = note["reactions"]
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
    assert rendered == (
        package + "\n\n" + language_lines("direction") + "\n\n" + RC3_ONE_FRAMING_RULES + "\n\n"
        + RC3_SHOT_BUDGET_RULES + "\n\n" + RC3_DIRECTION_READING_RULES
    )
    assert rendered.startswith(package)  # the package text stays a byte-identical prefix


def test_reading_template_is_registered_and_chosen_only_for_a_marked_direction():
    ids = {t.id: t for t in ALL_PROMPT_TEMPLATES}
    assert ids["rc3_direction_reading"] is templates.ACTIVE_RC3_DIRECTION_READING_PROMPT
    assert templates.ACTIVE_RC3_DIRECTION_READING_PROMPT.version == "v2"
    for one_framing in (False, True):
        for budget in (False, True):
            assert templates.direction_template(one_framing, budget, True) is templates.ACTIVE_RC3_DIRECTION_READING_PROMPT
            assert templates.direction_template(one_framing, budget) is not templates.ACTIVE_RC3_DIRECTION_READING_PROMPT
    assert templates.direction_template(False, False) is templates.ACTIVE_RC3_DIRECTION_PROMPT


def test_reading_block_asks_for_the_whole_story_first_and_forbids_inventing():
    block = RC3_DIRECTION_READING_RULES
    assert block.startswith("## 연출 해석")
    for needle in ("`reading`을 맨 먼저", "대본 전체", "새로 만들지 않고", "script_notes", "대본보다 먼저 드러내지 않는다",
                   "모든 장면을 높게 두지 않는다", "`reactions`", "샷 수는 목표가 아니라 결과"):
        assert needle in block, needle
    for value in STORY_ROLES:
        assert value in block


# --------------------------------------------------------------------------- the schema


@pytest.mark.parametrize("base", ["full", "gemini"])
def test_extended_schema_puts_the_reading_first_and_the_notes_inside_each_shot(base):
    package = rc3_script.full_schema("direction") if base == "full" else rc3_script.gemini_schema("direction")
    before = json.dumps(package, sort_keys=True)
    schema = extend_direction_schema(package)

    assert json.dumps(package, sort_keys=True) == before  # the package schema is never changed
    assert list(schema["properties"])[0] == "reading" and schema["required"][0] == "reading"
    shot = schema["$defs"]["payload"]["properties"]["shots"]["items"]
    order = list(shot["properties"])
    assert order[order.index("primary_beat_ids") + 1: order.index("primary_beat_ids") + 3] == ["framing", "camera_reason"]
    assert order[order.index("acting") + 1] == "reactions"
    assert {"framing", "camera_reason", "reactions"} <= set(shot["required"])
    assert shot["properties"]["framing"]["properties"]["size"]["enum"] == list(FRAMING_SIZES)
    assert shot["properties"]["framing"]["properties"]["angle"]["enum"] == list(FRAMING_ANGLES)


def test_a_full_extended_reply_validates_against_the_extended_full_schema():
    schema = extend_direction_schema(rc3_script.full_schema("direction"))
    errors = list(Draft202012Validator(schema).iter_errors(_extended_reply()))
    assert errors == []
    broken = _extended_reply()
    broken["reading"]["scenes"][0]["tension"]["start"] = 9
    assert list(Draft202012Validator(schema).iter_errors(broken))


# --------------------------------------------------------------------------- splitting the reply


def test_split_leaves_exactly_the_package_reply_and_keeps_the_notes():
    reply = _extended_reply(notes={"SH3": _note("SH3", "close_up", "high", reactions=["P2"])})
    frozen = copy.deepcopy(reply)
    split = reading_core.split_reply(reply)

    assert reply == frozen  # the input is not changed
    assert "reading" not in split.reply
    assert contracts.schema_errors("direction", split.reply) == []
    assert contracts.check_direction(split.reply["payload"], SCRIPT, []) == []
    assert split.reply["payload"] == _direction()
    assert split.reading == _reading()
    assert [n["shot_id"] for n in split.notes] == ["SH1", "SH2", "SH3", "SH4"]
    assert split.notes[2]["framing"] == {"size": "close_up", "angle": "high"}
    assert split.notes[2]["reactions"][0]["actor_ref"] == "P2"


def test_split_handles_a_blocked_reply_and_a_reply_that_is_not_an_object():
    blocked = {"reading": _reading(), "status": "blocked", "payload": None, "issues": [{"code": "C", "path": "p", "message": "m", "repair_owner": "02"}]}
    split = reading_core.split_reply(blocked)
    assert split.reply["payload"] is None and split.notes == [] and split.reading == _reading()
    assert reading_core.split_reply("nonsense").reply == "nonsense"


def test_the_call_validator_checks_only_the_package_part():
    reply = _extended_reply()
    reply["reading"] = {"anything": "broken"}
    reply["payload"]["shots"][0]["framing"] = {"size": "huge"}
    assert reading_core.package_schema_errors(reply) == []  # a broken reading never fails the paid call
    reply["payload"]["shots"][0].pop("purpose")
    assert reading_core.package_schema_errors(reply)  # a broken package shot still does


# --------------------------------------------------------------------------- the reading: narrative, emotion, tension


def _build(reply=None, direction=None):
    split = reading_core.split_reply(reply or _extended_reply())
    linked = direction if direction is not None else split.reply["payload"]
    return reading_core.build_reading(split, linked, SCRIPT, STORY_PACK)


def test_a_consistent_reading_is_kept_whole_with_no_advice():
    reading, advice = _build()
    assert advice == []
    assert reading["version"] == READING_VERSION
    assert reading["story"]["premise"].startswith("평범한")
    assert [s["scene_id"] for s in reading["scenes"]] == ["SC1", "SC2", "SC3"]
    assert [s["story_role"] for s in reading["scenes"]] == ["opening", "inciting_incident", "turning_point"]
    assert [s["shot_id"] for s in reading["shots"]] == ["SH1", "SH2", "SH3", "SH4"]
    assert reading["script_notes"][0]["ref"] == "B3"


def test_a_missing_reading_keeps_the_shot_notes_and_says_so():
    reply = _extended_reply()
    reply.pop("reading")
    reading, advice = _build(reply)
    assert _codes(advice) == ["READING_MISSING"]
    assert "story" not in reading and len(reading["shots"]) == 4


@pytest.mark.parametrize(
    "breakage",
    [
        lambda r: r["scenes"][0]["tension"].update(start=0),
        lambda r: r["scenes"][1].update(story_role="act_two"),
        lambda r: r["story"].pop("premise"),
        lambda r: r["scenes"][2].update(extra="x"),
    ],
)
def test_an_invalid_reading_is_dropped_never_the_direction(breakage):
    reply = _extended_reply()
    breakage(reply["reading"])
    reading, advice = _build(reply)
    assert _codes(advice)[0] == "READING_INVALID"
    assert advice[0]["detail"] and all(d.startswith("READING:") for d in advice[0]["detail"])
    assert "scenes" not in reading and len(reading["shots"]) == 4


def test_nothing_valid_gives_no_reading():
    reply = _extended_reply()
    reply.pop("reading")
    for shot in reply["payload"]["shots"]:
        shot.pop("framing"), shot.pop("camera_reason"), shot.pop("reactions")
    reading, advice = _build(reply)
    assert reading is None
    assert _codes(advice) == ["READING_MISSING", *["SHOT_NOTE_MISSING"] * 4]


def test_scenes_out_of_order_or_missing_are_named():
    reading = _reading()
    reading["scenes"] = [reading["scenes"][1], reading["scenes"][0]]
    _, advice = _build(_extended_reply(reading=reading))
    assert advice[0] == {"code": "READING_SCENES", "ref": None, "detail": {"expected": ["SC1", "SC2", "SC3"], "got": ["SC2", "SC1"]}}


def test_a_key_moment_from_another_scene_is_named():
    reading = _reading()
    reading["scenes"][0]["key_moments"].append(_moment("B5"))
    _, advice = _build(_extended_reply(reading=reading))
    assert {"code": "READING_BEAT", "ref": "SC1/B5"} in advice


def test_a_reveal_before_the_script_shows_it_or_an_unknown_event_is_named():
    reading = _reading()
    reading["scenes"][0]["reveals"].append("E4")  # the script first shows E4 in SC3
    reading["scenes"][1]["reveals"].append("E_NOPE")
    reading["scenes"][2]["reveals"].append("E9")  # in the story pack, but no beat shows it
    _, advice = _build(_extended_reply(reading=reading))
    assert {"code": "READING_REVEAL", "ref": "SC1/E4", "detail": {"firstShownIn": "SC3"}} in advice
    assert {"code": "READING_EVENT", "ref": "SC2/E_NOPE"} in advice
    assert {"code": "READING_REVEAL", "ref": "SC3/E9", "detail": {"firstShownIn": None}} in advice


def test_character_shifts_and_reactions_must_name_someone_in_the_scene():
    reading = _reading()
    reading["scenes"][0]["character_shifts"].append({"actor_ref": "P2", "start": "a", "end": "b"})  # P2 is not in SC1
    reply = _extended_reply(reading=reading, notes={"SH1": _note("SH1", reactions=["P2"]), "SH2": _note("SH2", reactions=["P2"])})
    _, advice = _build(reply)
    assert {"code": "READING_ACTOR", "ref": "SC1/P2"} in advice
    assert {"code": "READING_ACTOR", "ref": "SH1/P2"} in advice
    assert {"code": "READING_ACTOR", "ref": "SH2/P2"} not in advice  # P2 is in SC2


@pytest.mark.parametrize(
    "tensions, expected",
    [
        (((3, 3), (3, 3), (3, 3)), "TENSION_FLAT"),
        (((4, 5), (5, 4), (4, 4)), "TENSION_ALL_HIGH"),
        (((1, 2), (2, 4), (5, 3)), None),
    ],
)
def test_tension_needs_contrast(tensions, expected):
    reading = _reading()
    for scene, (start, end) in zip(reading["scenes"], tensions):
        scene["tension"] = {"start": start, "end": end}
    _, advice = _build(_extended_reply(reading=reading))
    codes = [c for c in _codes(advice) if c.startswith("TENSION")]
    assert codes == ([expected] if expected else [])


def test_tension_advice_needs_three_scenes():
    split = reading_core.split_reply(_extended_reply())
    split.reading["scenes"] = split.reading["scenes"][:2]
    for scene in split.reading["scenes"]:
        scene["tension"] = {"start": 5, "end": 5}
    _, advice = reading_core.build_reading(split, split.reply["payload"], SCRIPT, STORY_PACK)
    assert not [c for c in _codes(advice) if c.startswith("TENSION")]


def test_a_key_moment_packed_with_other_beats_is_flagged():
    direction = {"shots": [_shot("SH1", "SC1", ["B1", "B2"]), _shot("SH2", "SC2", ["B3", "B4"]), _shot("SH4", "SC3", ["B5", "B6"])]}
    script = copy.deepcopy(SCRIPT)
    script["scenes"][2]["beats"].append({"beat_id": "B7", "kind": "action", "actor_refs": ["P1"], "text": "t", "delivery": "visual", "source_refs": ["S3"], "event_refs": []})
    direction["shots"][2]["primary_beat_ids"] = ["B5", "B6", "B7"]
    split = reading_core.split_reply(_extended_reply(direction=direction))
    _, advice = reading_core.build_reading(split, split.reply["payload"], script, STORY_PACK)
    assert {"code": "KEY_MOMENT_CROWDED", "ref": "SH4/B5", "detail": {"beats": 3}} in advice
    assert not any(a["code"] == "KEY_MOMENT_CROWDED" and a["ref"].startswith("SH2") for a in advice)


def test_four_identical_framings_in_a_row_in_one_scene_are_flagged():
    script = {"adaptation_changes": [], "scenes": [dict(SCRIPT["scenes"][1], estimated_duration_sec=60, beats=[
        dict(SCRIPT["scenes"][1]["beats"][0], beat_id=f"B{i}") for i in range(1, 6)])]}
    direction = {"shots": [_shot(f"SH{i}", "SC2", [f"B{i}"]) for i in range(1, 6)]}
    split = reading_core.split_reply(_extended_reply(direction=direction, reading={"anything": 1}, notes={"SH5": _note("SH5", "close_up")}))
    _, advice = reading_core.build_reading(split, split.reply["payload"], script, STORY_PACK)
    assert {"code": "FRAMING_REPEATED", "ref": "SH1", "detail": {"shots": 4}} in advice


def test_invalid_shot_notes_are_dropped_per_shot():
    reply = _extended_reply(notes={"SH2": {"framing": {"size": "giant", "angle": "eye_level"}, "camera_reason": "r", "reactions": []}})
    reading, advice = _build(reply)
    assert [a["code"] for a in advice if a["ref"] == "SH2"] == ["SHOT_NOTE_INVALID"]  # named once
    assert [s["shot_id"] for s in reading["shots"]] == ["SH1", "SH3", "SH4"]


def test_script_notes_must_point_at_the_script():
    reading = _reading()
    reading["script_notes"].append({"ref": "B99", "note": "n"})
    _, advice = _build(_extended_reply(reading=reading))
    assert {"code": "READING_NOTE_REF", "ref": "B99"} in advice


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


def test_shot_rule_codes_name_each_shot_then_the_budget():
    direction = _direction()
    direction["shots"][1]["composition"] = "다음 컷은 문 앞의 발."
    assert reading_core.shot_rule_codes(direction, {"target_duration_sec": 20}) == ["SHOT_MULTI_FRAMING:SH2"]  # 4 shots: budget 3-5
    assert reading_core.shot_rule_codes(direction, {"target_duration_sec": 60}) == ["SHOT_MULTI_FRAMING:SH2", "SHOT_BUDGET"]
    assert reading_core.shot_rule_codes(direction, {}) == ["SHOT_MULTI_FRAMING:SH2"]  # no target, no budget
    sixteen = {"shots": [_shot(f"S{i}", "SC1", []) for i in range(16)]}
    assert reading_core.shot_rule_codes(sixteen, {"target_duration_sec": 60}) == ["SHOT_BUDGET"]  # 10-14 for 60 s


def test_run_check_direction_adds_shot_rules_only_when_asked():
    direction = _direction()
    direction["shots"][0]["composition"] = "다음 컷은 얼굴."
    assert rc3_direction.run_check_direction(direction, SCRIPT, []) == []  # unmarked: exactly as before
    assert rc3_direction.run_check_direction(direction, SCRIPT, [], shot_rules=True, brief={"target_duration_sec": 60}) == [
        "SHOT_MULTI_FRAMING:SH1", "SHOT_BUDGET",
    ]
    broken = copy.deepcopy(direction)
    broken["shots"][0].pop("purpose")
    errors = rc3_direction.run_check_direction(broken, SCRIPT, [], shot_rules=True, brief={"target_duration_sec": 60})
    assert errors and all(e.startswith("SCHEMA") for e in errors)  # a schema failure is reported alone


# --------------------------------------------------------------------------- approval


def test_shot_rule_codes_have_decided_repairs():
    assert rc3_workflow.repairs_for("SHOT_MULTI_FRAMING:S03_SH05") == (rc3_workflow.EDIT, rc3_workflow.OVERRIDE, rc3_workflow.RERUN)
    assert rc3_workflow.repairs_for("SHOT_BUDGET") == (rc3_workflow.OVERRIDE, rc3_workflow.RERUN)


def test_shot_rules_block_strict_approval_until_a_reason_is_given():
    doc = {"status": "ready", "direction": _direction(), "directionDigest": "d1",
           "checkErrors": ["SHOT_MULTI_FRAMING:SH1", "SHOT_BUDGET"]}
    pd = {"id": "u1", "name": "PD"}
    with pytest.raises(rc3_workflow.ApprovalRefusedError) as exc:
        rc3_workflow.approve_direction(doc, "d1", pd, strict=True, script_current=True)
    assert exc.value.code == "override_reason_required"
    approval = rc3_workflow.approve_direction(doc, "d1", pd, strict=True, script_current=True,
                                              reason="The zoom is one continuous move.")
    assert approval["override"]["codes"] == ["SHOT_MULTI_FRAMING:SH1", "SHOT_BUDGET"]
    assert rc3_workflow.approval_is_clean({**doc, "approval": approval})


# --------------------------------------------------------------------------- settings


def test_the_switch_is_off_by_default_and_refused_without_its_prerequisites():
    assert Settings.model_fields["rc3_direction_reading_enabled"].default is False
    with pytest.raises(ValueError, match="rc3_direction_reading_enabled needs"):
        Settings(rc3_direction_reading_enabled=True, rc3_one_framing_enabled=True)
    settings = Settings(
        rc3_direction_reading_enabled=True,
        rc3_one_framing_enabled=True,
        rc3_shot_budget_enabled=True,
        rc3_workflow_contract_enabled=True,
    )
    assert settings.rc3_direction_reading_enabled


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
    scene = _scene("SC1", "opening", ["E1", "E2", "E3"], (2, 4), moments=["B3"], shifts=["P1"])
    return {"story": {"premise": "위험에서 구조로", "emotional_arc": "공포에서 안도로"}, "scenes": [scene], "script_notes": []}


def _fixture_extended(composition=None):
    reply = _extended_reply(direction=copy.deepcopy(FIXTURE_DIRECTION), reading=_fixture_reading())
    if composition:
        reply["payload"]["shots"][0]["composition"] = composition
    return reply


@pytest.mark.asyncio
async def test_a_marked_direction_is_directed_with_the_reading_and_stores_it(env):  # noqa: F811
    env.runs.doc["directionReading"] = 1
    result = await _process(env, [_fixture_extended("위험과 인물. 다음 컷은 인물의 얼굴.")])

    call = env.provider.calls[0]
    assert "## 연출 해석" in call["system_instruction"]
    assert list(call["schema"]["properties"])[0] == "reading"
    assert "allOf" not in call["schema"]  # the Gemini copy
    doc = env.runs.doc
    assert result["status"] == "completed" and doc["status"] == "ready"
    assert "framing" not in doc["direction"]["shots"][0]  # the stored shot is the package shot
    assert doc["directionDigest"] == contracts.digest(doc["direction"])
    assert doc["reading"]["story"]["premise"] == "위험에서 구조로"
    assert doc["reading"]["shots"][0]["framing"] == {"size": "medium", "angle": "eye_level"}
    # The package fixture packs all three beats into one shot, so the key moment cannot be emphasized.
    assert doc["directionAdvice"] == [{"code": "KEY_MOMENT_CROWDED", "ref": "SH1/B3", "detail": {"beats": 3}}]
    assert doc["checkErrors"] == ["SHOT_MULTI_FRAMING:SH1"]
    assert "framingWarnings" not in doc


@pytest.mark.asyncio
async def test_a_marked_direction_keeps_its_shots_when_the_reading_is_broken(env):  # noqa: F811
    env.runs.doc["directionReading"] = 1
    reply = _fixture_extended()
    reply["reading"] = {"story": "not an object"}
    await _process(env, [reply])

    doc = env.runs.doc
    assert doc["status"] == "ready" and doc["checkErrors"] == []
    assert _codes(doc["directionAdvice"]) == ["READING_INVALID"]
    assert "story" not in doc["reading"] and len(doc["reading"]["shots"]) == 1
    assert env.queue.failures == []


@pytest.mark.asyncio
async def test_a_reading_check_that_crashes_never_costs_the_direction(env, monkeypatch):  # noqa: F811
    env.runs.doc["directionReading"] = 1

    def boom(*_args, **_kwargs):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(reading_core, "build_reading", boom)
    result = await _process(env, [_fixture_extended()])

    doc = env.runs.doc
    assert result["status"] == "completed" and doc["status"] == "ready"
    assert doc["reading"] is None and _codes(doc["directionAdvice"]) == ["READING_INVALID"]
    assert "framing" not in doc["direction"]["shots"][0]


@pytest.mark.asyncio
async def test_a_marked_blocked_direction_stores_its_reading(env):  # noqa: F811
    env.runs.doc["directionReading"] = 1
    blocked = direction_reply("blocked")
    blocked["reading"] = _fixture_reading()
    result = await _process(env, [blocked])

    assert result["direction_status"] == "blocked"
    assert env.runs.doc["reading"]["story"]["premise"] == "위험에서 구조로"
    assert env.runs.doc["reading"]["shots"] == []


@pytest.mark.asyncio
async def test_an_unmarked_direction_is_directed_exactly_as_before(env):  # noqa: F811
    await _process(env, [direction_reply()])

    call = env.provider.calls[0]
    assert "## 연출 해석" not in call["system_instruction"]
    assert "reading" not in call["schema"]["properties"]
    doc = env.runs.doc
    assert "reading" not in doc and "directionAdvice" not in doc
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
async def test_an_edit_that_adds_a_cut_to_a_marked_direction_is_refused(edit_env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "rc3_workflow_contract_enabled", True)
    edit_env.doc["directionReading"] = 1
    with pytest.raises(HTTPException) as exc:
        await route.edit_rc3_direction(_edit_request(edit_env, fields={"composition": "다음 컷은 인물의 얼굴."}), USER)
    assert exc.value.status_code == 422 and exc.value.detail["errors"] == ["SHOT_MULTI_FRAMING:SH1"]
    assert edit_env.calls == []


@pytest.mark.asyncio
async def test_an_edit_that_removes_the_cut_clears_the_code(edit_env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "rc3_workflow_contract_enabled", True)
    edit_env.doc["directionReading"] = 1
    edit_env.doc["direction"]["shots"][0]["composition"] = "다음 컷은 인물의 얼굴."
    edit_env.doc["directionDigest"] = rc3_direction.direction_digest(edit_env.doc["direction"])
    edit_env.doc["checkErrors"] = ["SHOT_MULTI_FRAMING:SH1"]

    await route.edit_rc3_direction(_edit_request(edit_env, fields={"composition": "인물과 위험이 한 화면에."}), USER)
    assert edit_env.kwargs["check_errors"] == []


@pytest.mark.asyncio
async def test_an_unmarked_direction_never_gets_the_shot_rules_on_edit(edit_env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "rc3_workflow_contract_enabled", True)
    await route.edit_rc3_direction(_edit_request(edit_env, fields={"composition": "다음 컷은 인물의 얼굴."}), USER)
    assert edit_env.kwargs["check_errors"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [False, True])
async def test_a_direction_is_marked_only_when_made_with_the_switch_on(monkeypatch, on):
    monkeypatch.setattr(get_settings(), "rc3_direction_reading_enabled", on)
    service, runs, _ = _service(monkeypatch, _approved_run())
    await service.create_rc3_direction_job(REQUEST, "u1")
    data = runs.created[0][3]
    assert (data.get("directionReading") == READING_VERSION) is on
    assert ("directionReading" in data) is on
