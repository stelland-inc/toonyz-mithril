"""Fact authority, Slice 5: tests written after the step-end mutation campaigns (2026-12-14) found what the first tests
left open.

The questions, options, expected answers and corrections are a prompt contract. They are sent to the vision model,
and the calibration of each kind is stamped with the prompt's version. So they are pinned in a golden file
(``fixtures/rc4_visual_facts_questions.json``): a change of wording must bump ``ACTIVE_RC4_VISUAL_FACTS_PROMPT.version``
and regenerate the golden (``RC4_VF_QUESTIONS_WRITE=1``), which stops every earlier calibration from acting. The rest are the edge
cases of the pure module and of the check's call, cache and record.
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core import rc3_visual_qa as vq
from app.core import rc4_visual_facts as vf
from app.core.model_routing import Route
from tests.test_rc4_fact_gate import registered  # noqa: F401
from tests.test_rc4_slice5_visual_facts import _contract, _door, _frame, _reply

GOLDEN = Path(__file__).parent / "fixtures" / "rc4_visual_facts_questions.json"
ROOMS = {"flat": "studio flat", "hall": "building corridor"}


def _with(contract, **qa):
    contract["qa"].update(qa)
    return contract


def _cases() -> dict[str, list[dict]]:
    """Each kind of question and correction the checklist builds, on small contracts."""
    arch = {"openingId": "arch_k", "kind": "archway", "label": "kitchen arch", "rooms": ["flat", "kitchen"],
            "span": [[2.0, 3.0], [3.0, 3.0]]}
    win = {"openingId": "win_n", "kind": "window", "label": "north window", "rooms": ["flat"],
           "span": [[-2.0, 4.0], [-1.0, 4.0]]}
    nameless = {"openingId": "arch_x", "kind": "archway", "rooms": ["flat"], "span": [[1.0, 5.0], [2.0, 5.0]]}
    in_view = [{"kind": "opening", "id": "door_front", "label": "front door", "area": 0.4},
               {"kind": "opening", "id": "arch_k", "label": "kitchen arch", "area": 0.1},
               {"kind": "opening", "id": "win_n", "label": "north window", "area": 0.1},
               {"kind": "opening", "id": "arch_x", "area": 0.1},
               {"kind": "object", "id": "obj.1", "label": "Big Window Frame", "area": 0.05},
               {"kind": "object", "id": "window.bay", "area": 0.05},
               {"kind": "object", "id": "flat.bed", "label": "bed", "area": 0.2},
               {"kind": "person", "id": "C_MINA", "label": "Mina", "area": 0.2},
               {"kind": "person", "id": "C_JUN", "label": "Jun", "area": 0.2}]
    people = [{"entityId": "C_MINA", "name": "Mina", "hair": "black", "colours": ["black"], "lengths": []},
              {"entityId": "C_JUN", "name": "Jun", "hair": "short", "colours": [], "lengths": ["short"]},
              {"entityId": "C_LEE", "name": "Lee", "hair": "red", "colours": ["red"], "lengths": ["long"]}]
    contracts = {
        "door_toward_hinge_left": _with(_contract(), rooms=ROOMS),
        "door_away_named_rooms": _with(_contract(openings=[_door(swingInto="hall", label="studio entrance")],
                                                 in_view=[{"kind": "opening", "id": "door_front", "area": 0.4}]),
                                       rooms=ROOMS),
        "door_away_no_room_label": _with(_contract(openings=[_door(swingInto="hall")]), rooms={}),
        "hinge_on_the_second_jamb": _contract(openings=[_door(hinge=[0.5, 3.0])]),
        "hinge_behind_the_camera": _contract(openings=[_door(span=[[-0.5, -3.0], [0.5, 3.0]], hinge=[-0.5, -3.0])]),
        "unnamed_door": _contract(openings=[{k: v for k, v in _door().items() if k != "label"}]),
        "openings_overhead_tiles": _contract(openings=[_door(state="closed"), arch, win, nameless], in_view=in_view,
                                             people=people, finishes=["tiles"], angle="bird's eye"),
        "high_angle": _contract(pitch=-30.0, finishes=["tiles", "wood_panels"], people=[]),
        "low_angle": _contract(pitch=20.0, people=[]),
        "level_no_height": _contract(pitch=-5.0, people=[]),
        "nothing_in_view": _contract(openings=[], in_view=[], people=[]),
    }
    contracts["level_no_height"]["facts"]["camera"].pop("z")
    contracts["boundary_high"] = _contract(pitch=-float(vf.VERTICAL), people=[])
    contracts["boundary_low"] = _contract(pitch=float(vf.VERTICAL), people=[])
    contracts["top_down_planned"] = _contract(pitch=-float(vf.TOP_DOWN_PLANNED), people=[])
    return {name: vf.checklist(c) for name, c in contracts.items()}


def _current() -> dict:
    from app.prompts.rc4_visual_facts import ACTIVE_RC4_VISUAL_FACTS_PROMPT

    prompt = ACTIVE_RC4_VISUAL_FACTS_PROMPT
    cases = _cases()
    return {"prompt": {"id": prompt.id, "version": prompt.version},
            "cases": cases,
            "payload": vf.payload(cases["openings_overhead_tiles"], ["Mina", "Mina (face)"]),
            "replySchema": vf.reply_schema()}


def test_the_questions_are_the_prompt_version_s():
    now = json.loads(json.dumps(_current(), ensure_ascii=False, sort_keys=True))
    if os.environ.get("RC4_VF_QUESTIONS_WRITE"):
        GOLDEN.write_text(json.dumps(now, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert now["prompt"] == golden["prompt"], "the prompt changed: regenerate the golden with RC4_VF_QUESTIONS_WRITE=1"
    for name in golden["cases"]:
        assert now["cases"][name] == golden["cases"][name], (
            f"{name}: a question, option, expected answer or correction changed. Bump the rc4_visual_facts prompt "
            "version (its calibration measured the old words) and regenerate with RC4_VF_QUESTIONS_WRITE=1")
    assert now == golden


def test_the_golden_cases_hold_what_they_are_named_for():
    cases = _cases()
    hinge = {name: [it["expect"] for it in items if it["kind"] == vf.DOOR_HINGE] for name, items in cases.items()}
    assert hinge["door_toward_hinge_left"] == [["left"]] and hinge["hinge_on_the_second_jamb"] == [["right"]]
    assert hinge["hinge_behind_the_camera"] == [] and hinge["openings_overhead_tiles"] == []
    swing = {name: [it for it in items if it["kind"] == vf.DOOR_SWING] for name, items in cases.items()}
    assert "studio entrance" in swing["door_away_named_rooms"][0]["question"]
    assert "into the building corridor" in swing["door_away_named_rooms"][0]["correction"]
    assert "into the other side" in swing["door_away_no_room_label"][0]["correction"]
    assert "Look at the door." in swing["unnamed_door"][0]["question"]
    counts = next(it for it in cases["openings_overhead_tiles"] if it["kind"] == vf.OPENINGS)
    assert counts["counts"] == {"doors": 1, "windows": 3, "archways": 2}
    leaf = [it for it in cases["openings_overhead_tiles"] if it["kind"] == vf.LEAF]
    assert [it["subject"] for it in leaf] == ["arch_k", "arch_x"] and "the archway" in leaf[1]["question"]
    hair = [(it["kind"], it["subject"]) for it in cases["openings_overhead_tiles"] if it["kind"].startswith("fact_hair")]
    assert hair == [(vf.HAIR_COLOUR, "C_MINA"), (vf.HAIR_LENGTH, "C_JUN")]  # Lee is not in view
    angle = {name: next(it for it in items if it["kind"] == vf.ANGLE) for name, items in cases.items()}
    assert angle["openings_overhead_tiles"]["expect"] == ["looking_down", "top_down"]
    assert angle["high_angle"]["expect"] == ["level", "looking_down"] and angle["high_angle"]["pitch"] == -30.0
    assert angle["low_angle"]["expect"] == ["level", "looking_up"]
    assert angle["level_no_height"]["expect"] == ["level", "looking_down", "looking_up"]
    assert "from about" not in angle["level_no_height"]["correction"]
    assert angle["boundary_high"]["expect"] == ["level", "looking_down"]
    assert angle["boundary_low"]["expect"] == ["level", "looking_up"]
    assert angle["top_down_planned"]["expect"] == ["level", "looking_down", "top_down"]
    finish = {name: next(it for it in items if it["kind"] == vf.FINISH) for name, items in cases.items()}
    assert "finished in tiles, wood panels" in finish["high_angle"]["correction"]
    assert finish["nothing_in_view"]["correction"].startswith("the walls are plain")
    listed = next(it for it in cases["nothing_in_view"] if it["kind"] == vf.OPENINGS)
    assert "in view are only: no door, window or archway" in listed["correction"]


# --- the pure module's edges -------------------------------------------------------------------------------------------


def test_ascii_marks_are_whole_words_korean_ones_are_parts():
    assert vf.finish_families("textile wallpaper") == [] and vf.finish_families("tiled walls") == ["tiles"]
    assert vf.hair_lengths("longing looks") == [] and vf.finish_families("타일 벽") == ["tiles"]
    assert vf.hair_colours("light brown") == ["blonde", "brown"] and vf.hair_colours("brown") == ["brown"]
    assert vf.hair_colours("짙은 갈색") == vf.hair_colours("dark brown")


@pytest.mark.parametrize("pitch, z, angle, want", [
    (-30, 1.5, "eye", "CAMERA ANGLE: a high angle, looking down about 30° from about 1.5 m above the floor; the walls "
                      "and the room's layout stay in view: never seen from straight above."),
    (-30, None, "eye", "CAMERA ANGLE: a high angle, looking down about 30°; the walls and the room's layout stay in "
                       "view: never seen from straight above."),
    (20, 0.8, "low", "CAMERA ANGLE: a low angle, looking up about 20° from about 0.8 m above the floor."),
    (-float(vf.VERTICAL), 1.0, "eye",  # at the boundary: a high angle
     f"CAMERA ANGLE: a high angle, looking down about {round(vf.VERTICAL)}° from about 1.0 m above the floor; the "
     "walls and the room's layout stay in view: never seen from straight above."),
    (float(vf.VERTICAL), None, "eye", f"CAMERA ANGLE: a low angle, looking up about {round(vf.VERTICAL)}°."),
    (-5, 1.5, "eye", None), (-70, 3.0, "overhead", None), (True, 1.5, "eye", None), ("x", 1.5, "eye", None),
])
def test_the_angle_line(pitch, z, angle, want):
    assert vf.angle_line(pitch, z, angle) == want


def test_the_basis_reads_each_hair_field_for_its_own_family():
    facts = {"inView": [{"kind": "person", "id": "C_MINA", "label": "Mina"},
                        {"kind": "person", "id": "C_JUN", "label": "Jun"},
                        {"kind": "object", "id": "C_OBJ", "label": "statue"}]}
    looks = {"C_MINA": {"parts": {"hairColour": "long-time natural black", "hairStyle": "short, with blonde tips"}},
             "C_JUN": {"parts": {"hairColour": "silver"}},
             "C_OBJ": {"parts": {"hairColour": "gold"}}}  # an object in view is never asked about
    sources = ["not a dict", {"id": "C_MINA", "recordKey": "characters/C_MINA", "version": 2, "digest": None}]
    qa = vf.basis(facts=facts, looks=looks, sent=["C_MINA", "C_JUN", "C_OBJ"], sources=sources,
                  names={"C_JUN": "Jun-ho"}, finishes="", rooms=None, angle=None)
    mina, jun = qa["people"]
    assert mina["colours"] == ["black"] and mina["lengths"] == ["short"]  # each from its own field
    assert mina["hair"] == "long-time natural black, short, with blonde tips"
    assert mina["source"] == {"recordKey": "characters/C_MINA", "version": 2}  # an empty field is left out
    assert jun == {"entityId": "C_JUN", "name": "Jun-ho", "hair": "silver", "colours": ["light"], "lengths": [],
                   "source": {}}
    assert qa["angle"] is None and qa["rooms"] == {} and qa["finishes"] == []
    assert vf.basis(facts={}, looks=None, sent=None, sources=None, names=None, finishes="", rooms=None,
                    angle="")["angle"] is None


def test_hinge_side_needs_a_hinge_and_two_jambs():
    cam = _contract()["facts"]["camera"]
    assert vf.hinge_side(cam, _door(hinge=None)) is None
    assert vf.hinge_side(cam, _door(span=[[-0.5, 3.0], [0.5, 3.0], [0.0, 3.0]])) is None
    assert vf.hinge_side(cam, _door()) == "left" and vf.hinge_side(cam, _door(hinge=[0.5, 3.0])) == "right"


def test_judge_records_what_was_seen_for_each_unverified_answer():
    items = vf.checklist(_contract(openings=[_door(swingInto="hall")]))
    by_kind = {it["kind"]: it for it in items}
    reply = {"answers": ["junk", {"id": by_kind[vf.DOOR_SWING]["id"], "choice": "sideways", "seen": "  "},
                         {"id": by_kind[vf.DOOR_HINGE]["id"], "seen": "the hinge is hidden"},
                         {"id": by_kind[vf.ANGLE]["id"], "choice": "unsure"},
                         {"id": by_kind[vf.OPENINGS]["id"], "doors": "two", "seen": ""},
                         {"id": by_kind[vf.FINISH]["id"], "choice": "tiles", "seen": " grey tiles "}]}
    verdict = vf.judge(items, reply)
    seen = {u["kind"]: u["seen"] for u in verdict["unverified"]}
    assert seen == {vf.DOOR_SWING: "sideways", vf.DOOR_HINGE: "the hinge is hidden", vf.ANGLE: "unsure",
                    vf.OPENINGS: "no count", vf.HAIR_COLOUR: "no answer", vf.HAIR_LENGTH: "no answer"}
    (finding,) = verdict["findings"]
    assert finding["kind"] == vf.FINISH and finding["seen"] == "grey tiles" and finding["got"] == "tiles"
    assert verdict["passed"] == 0 and verdict["asked"] == len(items)


def test_the_clip_finding_names_what_failed_or_was_not_confirmed():
    failed = vf.clip_findings(_frame(vf.REDRAW), "SH1")[0]
    assert failed["message"] == ("The keyframe of SH1 contradicts its approved facts (fact_door_swing); it is being "
                                 "drawn again. Nothing was rendered.")
    owner = _frame(vf.OWNER_REVIEW, findings=[])
    owner["visualFacts"]["unverified"] = [{"kind": vf.HAIR_LENGTH}, {"kind": vf.DOOR_HINGE}]
    (open_,) = vf.clip_findings(owner, "SH1")
    assert open_["message"] == ("The keyframe of SH1 could not be confirmed against its approved facts "
                                "(fact_hair_length); it waits for your decision: redraw it, or accept it as it is. "
                                "Nothing was rendered.")
    nothing = vf.clip_findings(_frame(vf.OWNER_REVIEW, findings=[]), "SH1")[0]
    assert "(a hard check)" in nothing["message"]


def test_a_refusal_says_why():
    with pytest.raises(vf.AcceptRefused) as refused:
        vf.acceptance(None, image_key="k", reason="r", by="u", at="t")
    assert str(refused.value) == "This is no longer the shot's current picture"
    assert refused.value.code == "picture_changed"


def test_calibration_rows_read_counts_and_choices():
    items = vf.checklist(_contract(openings=[_door(swingInto="hall")]))
    reply = _reply(items, fact_door_swing="toward_camera", counts={"doors": 2, "windows": 0, "archways": 0})
    reply["answers"].append("junk")
    reply["answers"][0]["seen"] = None
    verdict = vf.judge(items, reply)
    check = vf.record(contract={"contractId": "c"}, image_key="i", job_id="j", attempt=0, items=items,
                      answers=reply["answers"], verdict=verdict, status=vf.OWNER_REVIEW, error=None, acting=set(),
                      max_redraws=2, stamp={"model": "m", "promptId": "p", "promptVersion": "1"})
    rows = {r["kind"]: r for r in vf.calibration_rows("SH", check)}
    assert rows[vf.DOOR_SWING]["model"] == "fail" and rows[vf.DOOR_SWING]["seen"] == ""
    assert rows[vf.OPENINGS]["answer"] == str({"doors": 2, "windows": 0, "archways": 0})
    assert rows[vf.OPENINGS]["model"] == "fail" and rows[vf.ANGLE]["model"] == "pass"
    assert rows[vf.ANGLE]["expected"] == "|".join(next(it for it in items if it["kind"] == vf.ANGLE)["expect"])


# --- the check: its call, its cache, its record ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_calibration_is_read_once_per_ttl(monkeypatch):
    from app.workers.handlers import rc4_visual_facts_check as check

    reads = []
    doc = {"stamp": check.stamp(), "kinds": {vf.ANGLE: {"ready": True, "n": 60, "kappa": 0.9}}}

    class Runs:
        async def get_visual_facts_calibration(self):
            reads.append(1)
            return copy.deepcopy(doc)

    clock = [1000.0]
    monkeypatch.setattr(check.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(check, "_calibration", {"at": None, "doc": None, "reason": None})
    assert await check.acting_kinds(Runs()) == {vf.ANGLE} and len(reads) == 1
    clock[0] += check.CALIBRATION_TTL_SEC  # at the limit: still the one read
    doc["kinds"] = {}
    assert await check.acting_kinds(Runs()) == {vf.ANGLE} and len(reads) == 1
    clock[0] += 1.0
    assert await check.acting_kinds(Runs()) == set() and len(reads) == 2

    class Broken:
        async def get_visual_facts_calibration(self):
            raise RuntimeError("down")

    clock[0] += 1000.0
    assert await check.acting_kinds(Broken()) == set() and check._calibration["reason"]


@pytest.mark.asyncio
async def test_the_call_is_the_registered_prompt_on_gemini(monkeypatch):
    from app.prompts.rc4_visual_facts import ACTIVE_RC4_VISUAL_FACTS_PROMPT
    from app.workers.handlers import rc4_visual_facts_check as check

    seen = {}

    async def call_stage(recorder, **kw):
        seen.update(kw, recorder=recorder)
        return {"answers": []}

    monkeypatch.setattr(check, "call_stage", call_stage)
    monkeypatch.setattr(check, "get_llm_provider", lambda name: f"provider:{name}")
    monkeypatch.setattr(check.settings, "gemini_api_key", None)
    items = vf.checklist(_contract())
    out = await check._ask("rec", "m1", items, ["Mina"], [(b"x", "image/png")], "f.json")
    assert out == {"answers": []}
    assert (seen["recorder"], seen["provider"], seen["provider_id"], seen["model"], seen["api_key"]) == (
        "rec", "provider:gemini", "gemini", "m1", "")
    assert seen["template"] is ACTIVE_RC4_VISUAL_FACTS_PROMPT and seen["stage"] == "rc4_visual_facts"
    assert seen["schema_name"] == "visual_facts" and seen["file_name"] == "f.json"
    assert seen["payload"] == vf.payload(items, ["Mina"]) and seen["schema"] == vf.reply_schema()
    assert seen["validator"] is vf.reply_errors and seen["media"] == [(b"x", "image/png")]


def _settings(monkeypatch, check, *, escalation="m-esc"):
    monkeypatch.setattr(check.settings, "gemini_api_key", "k")
    monkeypatch.setattr(check.settings, "rc3_visual_qa_model", "m-check")
    monkeypatch.setattr(check.settings, "rc3_visual_qa_escalation_model", escalation)
    # 12-18: the escalation's route is fixed (Gemini 4 Neon); these tests name its model themselves
    monkeypatch.setattr(check, "escalation_route", lambda video=False: Route(
        "visual_qa_critical", "gemini", escalation, None, None) if escalation else None)
    monkeypatch.setattr(check, "_calibration", {"at": None, "doc": None, "reason": None})


class _Store:
    """The frame, with a transaction (``tests.test_rc4_slice5_visual_facts._Frames``) and no calibration."""

    def __init__(self, key="img-1"):
        self.frame = {"imageKey": key}

    async def get_visual_facts_calibration(self):
        return None

    async def transact_frame(self, *args):
        *_ids, decide = args
        fields = decide(copy.deepcopy(self.frame))
        if fields:
            self.frame.update(copy.deepcopy(fields))
        return fields


async def _check(monkeypatch, *, answers, escalated=None, escalation_fails=False, escalation="m-esc", contract=None,
                 references=None, images=None, image=b"\x89PNG....", store=None):
    from app.workers.handlers import rc4_visual_facts_check as check

    _settings(monkeypatch, check, escalation=escalation)
    asked = []

    async def ask(recorder, model, items, labels, media, file_name):
        asked.append({"recorder": recorder.s3_prefix, "model": model, "ids": [it["id"] for it in items],
                      "labels": labels, "file": file_name, "media": len(media)})
        await recorder.update({"calls": [{"s3Key": f"key-{len(asked)}", "usage": {"inputTokens": 1000,
                                                                                  "outputTokens": 100}}]})
        if model == "m-esc":
            if escalation_fails:
                raise RuntimeError("")
            return _reply(items, **(escalated or {}))
        return _reply(items, **answers)

    monkeypatch.setattr(check, "_ask", ask)
    store = store or _Store()
    job = SimpleNamespace(id="job-7", user_id="u1", rc3_auto_redraw_of=None)
    out = await check.check_frame(runs=store, job=job, ids=("p", "r", "d", "s", "SH"),
                                  contract=contract or _contract(openings=[_door(swingInto="hall")]),
                                  image_key="img-1", image_bytes=image, references=references or [],
                                  images=images or [], write_frame=None, before=None)
    return out, store.frame.get("visualFacts"), asked


@pytest.mark.asyncio
async def test_the_record_names_its_call_its_cost_and_its_time(monkeypatch):
    out, record, asked = await _check(monkeypatch, answers={})
    assert out is False and record["status"] == vf.PASSED and len(asked) == 1
    assert asked[0]["recorder"] == "rc3/p/r/qa" and asked[0]["file"] == "visual_facts_SH_job-7.json"
    assert asked[0]["model"] == "m-check" and asked[0]["media"] == 1
    assert record["callKey"] == "key-1" and record["costUsd"] > 0 and record["checkedAt"]
    assert record["model"] == "m-check" and record["error"] is None and record["escalation"] is None


@pytest.mark.asyncio
async def test_the_escalation_asks_only_the_failed_questions(monkeypatch):
    out, record, asked = await _check(monkeypatch, answers={"fact_door_swing": "toward_camera"},
                                      escalated={"fact_door_swing": "away_from_camera"})
    assert [a["model"] for a in asked] == ["m-check", "m-esc"]
    assert asked[1]["file"] == "visual_facts_SH_job-7_escalated.json" and len(asked[1]["ids"]) == 1
    esc = record["escalation"]
    assert esc["model"] == "m-esc" and esc["asked"] == asked[1]["ids"] == esc["overruled"] and esc["confirmed"] == []
    assert esc["error"] is None and esc["answers"] and esc["callKey"] == "key-2"
    assert record["status"] == vf.PASSED and record["callKey"] == "key-1"  # the check's own call
    (overruled,) = (u for u in record["unverified"] if u.get("overruledBy"))
    assert overruled["overruledBy"] == "m-esc" and overruled["kind"] == vf.DOOR_SWING


@pytest.mark.asyncio
async def test_a_failed_escalation_keeps_the_findings(monkeypatch):
    out, record, asked = await _check(monkeypatch, answers={"fact_door_swing": "toward_camera"}, escalation_fails=True)
    esc = record["escalation"]
    assert esc == {"model": "m-esc", "asked": [asked[1]["ids"][0]], "confirmed": None, "overruled": [], "answers": [],
                   "error": "RuntimeError", "callKey": "key-2", "costUsd": esc["costUsd"]}
    assert record["status"] == vf.OWNER_REVIEW and [f["kind"] for f in record["findings"]] == [vf.DOOR_SWING]


@pytest.mark.asyncio
@pytest.mark.parametrize("escalation", ["", "m-check"])
async def test_no_escalation_without_a_second_model(monkeypatch, escalation):
    out, record, asked = await _check(monkeypatch, answers={"fact_door_swing": "toward_camera"},
                                      escalation=escalation)
    assert len(asked) == 1 and record["escalation"] is None and record["status"] == vf.OWNER_REVIEW


@pytest.mark.asyncio
async def test_one_verified_question_is_enough_to_be_answered(monkeypatch):
    # one passed and one failed, every other unsure: answered is 2 (not 0), so the owner decides, not "unchecked"
    contract = _contract(openings=[_door(swingInto="hall")], people=[])
    unsure = {it["kind"]: "unsure" for it in vf.checklist(contract) if it.get("report") != "counts"}
    out, record, _ = await _check(monkeypatch, contract=contract, escalation="",
                                  answers={**unsure, vf.DOOR_SWING: "toward_camera", vf.DOOR_HINGE: "left"})
    assert record["passed"] == 2 and len(record["findings"]) == 1 and record["status"] == vf.OWNER_REVIEW
    assert record["error"] is None


@pytest.mark.asyncio
async def test_a_check_that_verified_nothing_says_so(monkeypatch):
    contract = _contract(openings=[], people=[])
    answers = {it["kind"]: "unsure" for it in vf.checklist(contract)}
    out, record, _ = await _check(monkeypatch, contract=contract, answers={**answers, "counts": {}})
    assert record["status"] == vf.UNCHECKED
    assert record["error"] == "the check verified no question (every answer unsure or missing)"


@pytest.mark.asyncio
async def test_the_size_limit_counts_the_references_too(monkeypatch):
    from app.workers.handlers import rc4_visual_facts_check as check

    monkeypatch.setattr(vq, "MAX_INLINE_BYTES", 12)
    refs = [{"assetId": "CHAR:C_MINA"}]
    out, record, asked = await _check(monkeypatch, answers={}, references=refs, images=[b"0123456"],
                                      image=b"\x89PNG..")  # 7 + 7 = 14 > 12; 7 alone would fit
    assert asked == [] and record["status"] == vf.UNCHECKED and record["error"].startswith("too large")
    assert check.reference_pictures(_contract(), refs, [b"0123456"]) == [("Mina", b"0123456")]


@pytest.mark.asyncio
@pytest.mark.parametrize("why, error", [("no_basis", "the render contract has no basis to check against"),
                                        ("no_key", "no Gemini API key configured")])
async def test_the_unchecked_reasons(monkeypatch, why, error):
    from app.workers.handlers import rc4_visual_facts_check as check

    contract = _contract()
    if why == "no_basis":
        contract.pop("qa")
    _settings(monkeypatch, check)
    if why == "no_key":
        monkeypatch.setattr(check.settings, "gemini_api_key", "")
    store = _Store()
    out = await check.check_frame(runs=store, job=SimpleNamespace(id="j", rc3_auto_redraw_of=None),
                                  ids=("p", "r", "d", "s", "SH"), contract=contract, image_key="img-1",
                                  image_bytes=b"x", references=[], images=[], write_frame=None, before=None)
    assert out is False and store.frame["visualFacts"]["error"] == error


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [vf.PASSED, vf.REDRAW])
async def test_nothing_is_written_or_queued_over_a_changed_picture(monkeypatch, status):
    from app.workers.handlers import rc4_visual_facts_check as check

    queued = []

    async def queue(job, ids, corrections):
        queued.append(corrections)
        return "redraw"

    monkeypatch.setattr(check, "_queue_redraw", queue)
    store = _Store(key="img-2")
    if status == vf.REDRAW:
        async def calibration():
            return {"stamp": check.stamp(), "kinds": {k: {"ready": True, "n": 60, "kappa": 0.9} for k in vf.KINDS}}

        store.get_visual_facts_calibration = calibration
    out, record, _ = await _check(monkeypatch, store=store, escalation="",
                                  answers={} if status == vf.PASSED else {"fact_door_swing": "toward_camera"})
    assert out is False and record is None and queued == []


@pytest.mark.asyncio
async def test_a_crash_after_the_answers_is_recorded_unchecked(monkeypatch):
    def boom(*a, **k):
        raise KeyError("verdict")

    monkeypatch.setattr(vf, "decide", boom)
    out, record, _ = await _check(monkeypatch, answers={})
    assert out is False and record["status"] == vf.UNCHECKED and record["error"] == "KeyError: 'verdict'"


# --- door and hair gaps the phase-end campaign left (2026-12-14) -------------------------------------------------------


def test_an_ajar_door_is_asked_like_an_open_one_a_closed_one_is_not():
    for state, asked in (("ajar", True), ("open", True), ("closed", False), (None, False)):
        items = vf.checklist(_contract(openings=[_door(state=state, swingInto="hall")]))
        swing = [it for it in items if it["kind"] == vf.DOOR_SWING]
        hinge = [it for it in items if it["kind"] == vf.DOOR_HINGE]
        assert bool(swing) is asked and bool(hinge) is asked, state
        if asked:
            assert swing[0]["expect"] == ["away_from_camera"] and hinge[0]["expect"] == ["left"]
            assert "on the far side of the doorway" in swing[0]["correction"]


@pytest.mark.parametrize("span, hinge, side", [
    ([[-0.5, 3.0], [0.5, 3.0]], [-0.5, 3.0], "left"),   # the hinge is the first jamb
    ([[0.5, 3.0], [-0.5, 3.0]], [-0.5, 3.0], "left"),   # the span reversed: the hinge is the second jamb
    ([[-0.5, 3.0], [0.5, 3.0]], [0.5, 3.0], "right"),   # the hinge is the second jamb
    ([[0.5, 3.0], [-0.5, 3.0]], [0.5, 3.0], "right"),   # the span reversed: the hinge is the first jamb
])
def test_the_hinge_side_is_the_same_whichever_way_the_span_is_listed(span, hinge, side):
    cam = _contract()["facts"]["camera"]
    door = _door(span=span, hinge=hinge)
    assert vf.hinge_side(cam, door) == side
    (asked,) = (it for it in vf.checklist(_contract(openings=[door])) if it["kind"] == vf.DOOR_HINGE)
    assert asked["expect"] == [side]


@pytest.mark.parametrize("words, colours", [
    ("밝은 갈색", ["blonde", "brown"]),   # light brown, in Korean: also blonde, as in English
    ("light brown", ["blonde", "brown"]),
    ("짙은 갈색", ["black", "brown"]), ("어두운 갈색", ["black", "brown"]), ("dark brown", ["black", "brown"]),
    ("갈색", ["brown"]), ("밝은 금발", vf.hair_colours("금발")),  # 밝은 widens only brown
])
def test_light_and_dark_brown_in_korean_and_english(words, colours):
    assert vf.hair_colours(words) == colours


@pytest.mark.asyncio
async def test_one_pass_and_one_failure_are_two_answers(monkeypatch):
    # passed and findings are added: one of each is 2 answered (never 0, which would be "unchecked")
    contract = _contract(openings=[_door(swingInto="hall")], people=[])
    unsure = {it["kind"]: "unsure" for it in vf.checklist(contract) if it.get("report") != "counts"}
    out, record, _ = await _check(monkeypatch, contract=contract, escalation="",
                                  answers={**unsure, vf.DOOR_SWING: "toward_camera", "counts": {}})
    hinge_passed = {**unsure, vf.DOOR_SWING: "toward_camera", vf.DOOR_HINGE: "left", "counts": {}}
    assert record["passed"] == 0 and len(record["findings"]) == 1 and record["status"] == vf.OWNER_REVIEW
    out, record, _ = await _check(monkeypatch, contract=contract, escalation="", answers=hinge_passed)
    assert record["passed"] == 1 and len(record["findings"]) == 1
    assert record["status"] == vf.OWNER_REVIEW and record["error"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("message, error", [("the model is down", "the model is down"), ("", "RuntimeError")])
async def test_a_failed_call_returns_false_and_says_why(monkeypatch, message, error):
    from app.workers.handlers import rc4_visual_facts_check as check

    _settings(monkeypatch, check)

    async def ask(*a, **k):
        raise RuntimeError(message)

    monkeypatch.setattr(check, "_ask", ask)
    store = _Store()
    out = await check.check_frame(runs=store, job=SimpleNamespace(id="j", rc3_auto_redraw_of=None),
                                  ids=("p", "r", "d", "s", "SH"), contract=_contract(), image_key="img-1",
                                  image_bytes=b"x", references=[], images=[], write_frame=None, before=None)
    assert out is False
    assert store.frame["visualFacts"]["status"] == vf.UNCHECKED and store.frame["visualFacts"]["error"] == error


@pytest.mark.asyncio
async def test_a_redraw_that_cannot_be_queued_returns_false(monkeypatch):
    from app.workers.handlers import rc4_visual_facts_check as check

    async def queue(*a, **k):
        raise RuntimeError("queue down")

    monkeypatch.setattr(check, "_queue_redraw", queue)
    store = _Store()

    async def calibration():
        return {"stamp": check.stamp(), "kinds": {k: {"ready": True, "n": 60, "kappa": 0.9} for k in vf.KINDS}}

    store.get_visual_facts_calibration = calibration
    out, record, _ = await _check(monkeypatch, store=store, escalation="", answers={"fact_door_swing": "toward_camera"})
    assert out is False and record["status"] == vf.OWNER_REVIEW and record["redrawJob"] is None


@pytest.mark.asyncio
async def test_a_recorder_update_without_calls_is_ignored(monkeypatch):
    from app.workers.handlers import rc4_visual_facts_check as check

    _settings(monkeypatch, check, escalation="")

    async def ask(recorder, model, items, labels, media, file_name):
        await recorder.update({"status": "asking"})  # no "calls": nothing kept
        return _reply(items)

    monkeypatch.setattr(check, "_ask", ask)
    store = _Store()
    out = await check.check_frame(runs=store, job=SimpleNamespace(id="j", rc3_auto_redraw_of=None),
                                  ids=("p", "r", "d", "s", "SH"), contract=_contract(), image_key="img-1",
                                  image_bytes=b"x", references=[], images=[], write_frame=None, before=None)
    assert out is False and store.frame["visualFacts"]["status"] == vf.PASSED
    assert store.frame["visualFacts"]["callKey"] is None and store.frame["visualFacts"]["costUsd"] is None


# --- the keyframe worker's Slice 5 lines (phase-end diff campaign, 2026-12-14) -----------------------------------------


def _high(monkeypatch, pitch=-30.0, z=1.6):
    """The world model's plan, looking down ``pitch`` from ``z`` (the harness's shot is level)."""
    from app.services import rc3_world_model as service

    real = service.prepare

    async def prepare(*a, **k):
        world = await real(*a, **k)
        if world and world.get("plan"):
            world["plan"].setdefault("camera", {}).update(pitch=pitch, z=z)
        return world

    monkeypatch.setattr(service, "prepare", prepare)


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [True, False])
async def test_the_camera_angle_line_is_sent_only_with_the_switch(monkeypatch, registered, on):  # noqa: F811
    from app.config import get_settings
    from tests.test_rc4_slice5_visual_facts import Vision, _keyframe

    vision = Vision(monkeypatch)
    _high(monkeypatch)

    def prepare(state):
        if not on:
            monkeypatch.setattr(get_settings(), "rc4_visual_facts_enabled", False)

    state, _a, result, _r, _p = await _keyframe(monkeypatch, vision, prepare)
    assert result["status"] == "completed", state.queue.failures
    (request, _key), = state.provider.requests
    lines = [line for line in request.prompt.splitlines() if line.startswith("CAMERA ANGLE")]
    if on:
        assert lines == [vf.angle_line(-30.0, 1.6, "eye")]
        assert request.prompt.index("FRAMING (") < request.prompt.index(lines[0])
        assert state.runs.frame["renderContract"]["qa"]["angle"] == "eye"
    else:
        assert lines == [] and "qa" not in state.runs.frame["renderContract"]


@pytest.mark.asyncio
async def test_the_basis_names_the_rooms_by_their_approved_labels(monkeypatch, registered):  # noqa: F811
    from tests.test_rc4_slice5_visual_facts import Vision, _keyframe

    vision = Vision(monkeypatch)
    state, *_ = await _keyframe(monkeypatch, vision)
    contract = state.runs.frame["renderContract"]
    assert contract["qa"]["rooms"] == {"room_flat": "room"}  # the room record's label, by its ID
    assert contract["qa"]["people"] == [] and contract["qa"]["schema"] == vf.BASIS_SCHEMA


@pytest.mark.asyncio
@pytest.mark.parametrize("on, redrawn", [(True, True), (True, False), (False, False)])
async def test_batch6_runs_only_when_the_fact_check_did_not_redraw(monkeypatch, registered, on, redrawn):  # noqa: F811
    from app.config import get_settings
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_rc4_slice5_visual_facts import Vision, _keyframe

    vision = Vision(monkeypatch, wrong={"fact_angle": "top_down"} if redrawn else None,
                    calibrated=[vf.ANGLE] if redrawn else None)
    legacy = []

    async def check_frame(*a, **k):
        legacy.append(a[0].id)
        return False

    monkeypatch.setattr(handler, "_check_frame", check_frame)
    started = []

    async def start_next(job, *a):
        started.append(job.id)

    monkeypatch.setattr(handler, "_start_next_frame", start_next)

    def prepare(state):
        monkeypatch.setattr(get_settings(), "rc3_visual_qa_enabled", True)
        monkeypatch.setattr(get_settings(), "rc3_scene_graph_enabled", True)
        monkeypatch.setattr(get_settings(), "rc3_sequential_keyframes_enabled", True)
        state.job.rc3_chain = True
        if not on:  # the fact check off: Batch 6 runs as it did before Slice 5
            monkeypatch.setattr(get_settings(), "rc4_visual_facts_enabled", False)

    state, _a, result, _r, _p = await _keyframe(monkeypatch, vision, prepare)
    assert result["status"] == "completed", state.queue.failures
    if on:
        assert state.runs.frame["visualFacts"]["status"] == (vf.REDRAW if redrawn else vf.PASSED)
    else:
        assert "visualFacts" not in state.runs.frame
    assert legacy == ([] if redrawn else [state.job.id])
    # a frame the fact check sends back holds the chain: the next shot waits for the redrawn picture
    assert started == ([] if redrawn else [state.job.id])


@pytest.mark.asyncio
async def test_a_calibrated_automatic_redraw_keeps_its_count_of_one(monkeypatch, registered):  # noqa: F811
    # calibration on: the automatic job writes autoRedraws 1 (Batch 15 P2.3), the fact check's switch keeps it
    from app.config import get_settings
    from tests.test_rc4_slice5_visual_facts import Vision, _keyframe

    vision = Vision(monkeypatch)

    def prepare(state):
        monkeypatch.setattr(get_settings(), "rc3_qa_calibration_enabled", True)
        state.job.rc3_auto_redraw_of = "frame-0"
        state.job.rc3_qa_correction = ["fix it"]
        state.runs.frame["autoRedraws"] = 0

    state, *_ = await _keyframe(monkeypatch, vision, prepare)
    assert state.runs.frame["autoRedraws"] == 1


@pytest.mark.asyncio
async def test_batch6_alone_with_the_fact_check_off_is_unchanged(monkeypatch):
    from app.config import get_settings
    from app.workers.handlers import rc3_frame_generation as handler

    settings = get_settings()
    monkeypatch.setattr(settings, "rc4_visual_facts_enabled", False)
    monkeypatch.setattr(settings, "rc3_qa_calibration_enabled", False)
    monkeypatch.setattr(handler.rc3_visual_qa, "blocking_findings", lambda check, kinds, guard=False: [{"correction": "fix"}])

    async def kinds():
        return {"k"}

    monkeypatch.setattr(handler.rc3_visual_qa_check, "acting_kinds", kinds)
    reads = []

    async def get_frame(*ids):
        reads.append(ids)
        return {"autoRedraws": 0}

    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: SimpleNamespace(get_frame=get_frame))
    created, writes = [], []

    async def create(request, user_id, auto_redraw=None):
        created.append(auto_redraw)
        return SimpleNamespace(id="j2")

    async def enqueue(job_id):
        return None

    async def write(fields):
        writes.append(fields)

    monkeypatch.setattr(handler, "get_job_queue_service", lambda: SimpleNamespace(create_rc3_frame_job=create))
    monkeypatch.setattr(handler, "enqueue_frame", enqueue)
    out = await handler._auto_redraw(SimpleNamespace(id="j1", user_id="u1", rc3_auto_redraw_of=None),
                                     ("p", "r", "d", "s", "SH"), {}, write)
    assert out is True and created == [None] and writes == [{"qaCorrection": ["fix"], "autoRedraws": 1}]
    assert len(reads) == 1  # Batch 6's own read only


# --- the calibration script's --check option (phase-end hand mutation, 2026-12-14) ------------------------------------
# The tool cannot run this script's campaign (its ``if __name__`` mutant exits at import, D-W0-5), so these tests
# drive the option from the command line to the record it saves.


def _labels(tmp_path, kind):
    import csv

    from scripts import rc3_visual_qa_calibrate as script

    path = tmp_path / "labels.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=script.COLUMNS)
        writer.writeheader()
        for i in range(60):
            writer.writerow({"kind": kind, "model": "fail" if i % 2 else "pass", "pd": "fail" if i % 2 else "pass",
                             "check_model": "m", "prompt_id": "rc4_visual_facts", "prompt_version": "1"})
    return path


def _saved(monkeypatch):
    import app.services.firestore as fs

    saved = {}

    class Runs:
        async def set_visual_facts_calibration(self, doc):
            saved["facts"] = doc

        async def set_qa_calibration(self, doc):
            saved["qa"] = doc

    monkeypatch.setattr(fs, "get_rc3_run_service", lambda: Runs())
    return saved


@pytest.mark.parametrize("argv,record", [(["--check", "facts"], "facts"), (["--check", "qa"], "qa"), ([], "qa")])
def test_score_save_from_the_command_line_writes_the_record_its_check_names(tmp_path, monkeypatch, argv, record):
    import sys

    from scripts import rc3_visual_qa_calibrate as script

    saved = _saved(monkeypatch)
    path = _labels(tmp_path, vf.DOOR_SWING)
    monkeypatch.setattr(sys, "argv", ["calibrate", "score", str(path), "--save", *argv])
    assert script.main() == 0
    assert set(saved) == {record}  # the default is the visual QA record; facts only when asked


@pytest.mark.parametrize("argv,check", [(["--check", "facts"], "facts"), ([], "qa")])
def test_score_without_save_from_the_command_line_passes_its_check(tmp_path, monkeypatch, argv, check):
    import sys

    from scripts import rc3_visual_qa_calibrate as script

    seen = []
    monkeypatch.setattr(script, "score", lambda path, save=False, check="qa": seen.append((save, check)) or 0)
    monkeypatch.setattr(sys, "argv", ["calibrate", "score", str(tmp_path / "x.csv"), *argv])
    assert script.main() == 0 and seen == [(False, check)]


@pytest.mark.parametrize("argv,check", [(["--check", "facts"], "facts"), ([], "qa")])
def test_export_from_the_command_line_reads_the_check_it_names(tmp_path, monkeypatch, argv, check):
    import sys

    import app.services.firestore as fs
    from scripts import rc3_visual_qa_calibrate as script

    class Runs:
        async def list_frames(self, *ids):
            return [{"shotId": "SH1", "imageKey": "img-1", "imageUrl": "u",
                     "visualFacts": {"imageKey": "img-1"}}]

        async def list_clips(self, *ids):
            return []

    seen = []
    monkeypatch.setattr(fs, "get_rc3_run_service", lambda: Runs())
    monkeypatch.setattr(script, "rows_from", lambda frames, clips, check="qa": seen.append(check) or [])
    out = tmp_path / "labels.csv"
    monkeypatch.setattr(sys, "argv", ["calibrate", "export", "--project", "p", "--run", "r", "--direction", "d",
                                      "--storyboard", "s", "--out", str(out), *argv])
    assert script.main() == 0 and seen == [check] and out.exists()


def test_exported_fact_rows_carry_the_picture_s_address(monkeypatch):
    from scripts import rc3_visual_qa_calibrate as script

    monkeypatch.setattr(vf, "calibration_rows", lambda shot, record: [{"shot_id": shot, "kind": "k"}])
    frames = [{"shotId": "SH1", "imageKey": "a", "imageUrl": "https://cdn/a.png", "visualFacts": {"imageKey": "a"}},
              {"shotId": "SH2", "imageKey": "b", "visualFacts": {"imageKey": "b"}}]
    assert script.rows_from(frames, [], "facts") == [{"shot_id": "SH1", "kind": "k", "image": "https://cdn/a.png"},
                                                     {"shot_id": "SH2", "kind": "k", "image": ""}]


def test_the_shot_angle_is_none_when_the_stamped_read_fails(monkeypatch):
    from app.workers.handlers import rc3_frame_generation as handler

    def broken(*a, **k):
        raise KeyError("shot")

    monkeypatch.setattr(handler.rc3_world_model, "shot_inputs", broken)
    assert handler._shot_angle({}, "SH") is None
    monkeypatch.setattr(handler.rc3_world_model, "shot_inputs", lambda *a, **k: {"camera": {"angle": "high"}})
    assert handler._shot_angle({}, "SH") == "high"
    monkeypatch.setattr(handler.rc3_world_model, "shot_inputs", lambda *a, **k: None)
    assert handler._shot_angle({}, "SH") is None


# --- the plan (06) job: the fact checks hold it only with both switches (post-gate mutation, 2026-12-15) -------------


@pytest.mark.asyncio
@pytest.mark.parametrize("facts, contract, held", [(True, True, True), (True, False, False), (False, True, False),
                                                   (False, False, False)])
async def test_the_plan_job_holds_an_unchecked_keyframe_only_with_both_switches(monkeypatch, registered,  # noqa: F811
                                                                                facts, contract, held):
    from app.workers.handlers import rc3_video_request_generation as handler
    from tests.test_rc4_fact_gate import SCENE_PACKAGE
    from tests.test_rc4_fact_gate_step6 import _plan

    state = _plan(monkeypatch, (SCENE_PACKAGE, None), passed=True, shot="S02_SH02")  # its gate passed; no fact check
    monkeypatch.setattr(handler.settings, "rc4_visual_facts_enabled", facts)
    monkeypatch.setattr(handler.settings, "rc4_render_contract_enabled", contract)
    result = await handler.process_rc3_video_request("plan-1")
    if held:
        assert result["status"] == "failed" and vf.KEYFRAME_UNCHECKED in result["error"]
        assert state.sent == []  # 06 never called
    else:
        assert result["status"] == "completed", state.queue.failures
        assert len(state.sent) == 1


# --- the world model service: the camera's down limit (S5-2), only with the three switches (post-gate, 2026-12-15) ---


@pytest.mark.parametrize("facts, gate, contract, inputs, limit", [
    (True, True, True, {"camera": {"angle": "eye"}}, vf.MAX_DOWN),
    (True, True, True, {"camera": {"angle": "overhead"}}, None),  # the Direction asked for it: no limit
    (True, True, True, {}, vf.MAX_DOWN),  # no camera read: the default limit, never a crash
    (True, True, True, {"camera": None}, vf.MAX_DOWN),
    (False, True, True, {"camera": {"angle": "eye"}}, None),
    (True, False, True, {"camera": {"angle": "eye"}}, None),
    (True, True, False, {"camera": {"angle": "eye"}}, None),
])
def test_the_pitch_limit_comes_only_with_the_three_switches(monkeypatch, facts, gate, contract, inputs, limit):
    from app.config import get_settings
    from app.services import rc3_world_model as service

    settings = get_settings()
    monkeypatch.setattr(settings, "rc4_visual_facts_enabled", facts)
    monkeypatch.setattr(settings, "rc4_fact_gate_enabled", gate)
    monkeypatch.setattr(settings, "rc4_render_contract_enabled", contract)
    assert service.pitch_limit(inputs) == limit


@pytest.mark.parametrize("on", [True, False])
def test_every_shot_plan_is_solved_with_the_limit_only_when_it_applies(monkeypatch, on):
    from app.config import get_settings
    from app.services import rc3_world_model as service

    settings = get_settings()
    for name in ("rc4_visual_facts_enabled", "rc4_fact_gate_enabled", "rc4_render_contract_enabled"):
        monkeypatch.setattr(settings, name, on)
    monkeypatch.setattr(service.wm, "shot_inputs", lambda *a: {"camera": {"angle": "high"}})
    calls = []

    def shot_plan(record, inputs, aspect, previous, **kwargs):
        calls.append(kwargs)
        return {"ok": True}

    monkeypatch.setattr(service.wm, "shot_plan", shot_plan)
    assert service._plan_shot({}, {}, "SH", 16 / 9, None, None) == {"ok": True}
    assert calls == [{"max_down": vf.MAX_DOWN} if on else {}]
