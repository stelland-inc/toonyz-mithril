"""Fact authority, Slice 5, carry-over L5-13 (2026-12-15): tests for what the post-gate mutation left alive.

- every synonym of the hair-length, overhead and wall-finish lists, one by one (the earlier tests used
  representative words);
- the display and labelling keys of a finding, an unverified entry (the judge's and the escalation's) and a
  calibration row: ``seen``, ``expected``, ``got``, ``question``, ``subject``, ``id``, ``media``;
- ``basis``: a person with an approved hair style and no hair colour is asked about the length;
- the keyframe worker's Slice 5 wiring, through the real job: the basis call's ``sent``, ``sources`` (the approved
  look's ``looks``) and ``names`` arguments, the room-label fallback to the room's ID, and the contract's ``imageKey``
  as the check receives it.

Tests only: no production code changes, no paid call (the vision model is a fake), invented data only (P6).
"""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_visual_qa as vq
from app.core import rc4_visual_facts as vf
from tests.test_rc4_fact_gate import registered  # noqa: F401
from tests.test_rc4_slice5_visual_facts import _contract, _door, _reply

# --- every synonym, one by one ----------------------------------------------------------------------------------------

LENGTH_WORDS = [
    ("long", "long"), ("waist", "long"), ("긴", "long"), ("장발", "long"),
    ("shoulder", "medium"), ("medium", "medium"), ("어깨", "medium"), ("중간", "medium"),
    ("short", "short"), ("cropped", "short"), ("pixie", "short"), ("buzz", "short"), ("bob", "short"),
    ("chin", "short"), ("짧은", "short"), ("단발", "short"),
]


@pytest.mark.parametrize("word, family", LENGTH_WORDS)
def test_each_hair_length_word_names_its_family(word, family):
    assert vf.hair_lengths(word) == [family]
    assert vf.hair_lengths(f"neat {word} hair") == [family]  # inside a description too


def test_the_hair_length_table_is_exactly_the_tested_words():
    assert {(w, k) for k, words in vf._LENGTHS.items() for w in words} == set(LENGTH_WORDS)


FINISH_WORDS = [
    ("tile", "tiles"), ("tiles", "tiles"), ("tiled", "tiles"), ("타일", "tiles"),
    ("wood", "wood_panels"), ("wooden", "wood_panels"), ("panel", "wood_panels"), ("panels", "wood_panels"),
    ("panelled", "wood_panels"), ("paneled", "wood_panels"), ("timber", "wood_panels"), ("나무", "wood_panels"),
    ("목재", "wood_panels"),
    ("brick", "brick"), ("bricks", "brick"), ("벽돌", "brick"),
    ("stone", "stone"), ("marble", "stone"), ("concrete", "stone"), ("granite", "stone"), ("돌", "stone"),
    ("석재", "stone"), ("대리석", "stone"), ("콘크리트", "stone"),
]


@pytest.mark.parametrize("word, family", FINISH_WORDS)
def test_each_wall_finish_word_names_its_structural_family(word, family):
    assert vf.finish_families(f"{word} walls") == [family]


def test_the_finish_table_is_exactly_the_tested_words():
    assert {(w, k) for k, words in vf._FINISH_WORDS.items() for w in words} == set(FINISH_WORDS)
    assert sorted(vf._FINISH_WORDS) == sorted(vf.STRUCTURAL)


# --- Korean marks: a shorter mark inside a longer one never matches on its own (coordinator, 2026-12-15) ------------


@pytest.mark.parametrize("words, families", [
    ("벽돌", ["brick"]),  # 벽돌 (brick) holds 돌 (stone): an approved brick wall never allows a stone answer
    ("붉은 벽돌 벽", ["brick"]),
    ("벽돌로 쌓은 벽", ["brick"]),  # a particle attached
    ("돌", ["stone"]),
    ("돌벽", ["stone"]),  # a compound: 돌 is still found
    ("석재 마감", ["stone"]),
    ("벽돌과 돌", ["brick", "stone"]),  # both named: both allowed
    ("벽돌 위에 대리석", ["brick", "stone"]),
    ("나무 패널과 벽돌", ["brick", "wood_panels"]),
])
def test_korean_finish_words_match_longest_first(words, families):
    assert vf.finish_families(words) == families


@pytest.mark.parametrize("table", [
    {"a_much_longer_key": ("돌",), "b": ("벽돌",)},  # the shorter mark's family first, and with the longer key
    {"b": ("벽돌",), "a_much_longer_key": ("돌",)},
])
def test_longest_first_does_not_depend_on_the_table_s_order_or_key_names(table):
    assert vf._marks("벽돌", table) == {"b"}
    assert vf._marks("돌벽", table) == {"a_much_longer_key"}
    assert vf._marks("벽돌과 돌", table) == {"a_much_longer_key", "b"}


def _korean_tables():
    return [("colours", vq._HAIR_COLOURS), ("lengths", vf._LENGTHS), ("finishes", vf._FINISH_WORDS)]


@pytest.mark.parametrize("name, table", _korean_tables())
def test_each_korean_mark_alone_names_only_its_own_family(name, table):
    for key, marks in table.items():
        for mark in marks:
            if not mark.isascii():
                assert vf._marks(mark, table) == {key}, (name, mark)


def test_the_only_korean_mark_inside_another_is_stone_in_brick():
    # the audit of every Korean list this module reads (hair colours, hair lengths, finishes; the overhead words are
    # ASCII): one mark held inside another, 돌 in 벽돌, which longest-first matching resolves
    marks = [(m, name) for name, table in _korean_tables() for ms in table.values() for m in ms if not m.isascii()]
    inside = sorted((a, b) for (a, _), (b, _) in ((x, y) for x in marks for y in marks) if a != b and a in b)
    assert inside == [("돌", "벽돌")]
    assert all(w.isascii() for w in vf.OVERHEAD)


@pytest.mark.parametrize("angle", ["overhead", "birds_eye", "Birds eye", "birds-eye", "bird's_eye", "Bird's-eye",
                                   "top", "TOP", "top_down", "top down", "top-down"])
def test_each_overhead_word_lifts_the_limit(angle):
    assert vf.max_down(angle) is None and vf.angle_line(-50.0, 2.0, angle) is None
    item = next(it for it in vf.checklist(_contract(pitch=-30.0, angle=angle)) if it["kind"] == vf.ANGLE)
    assert item["expect"] == ["looking_down", "top_down"]


@pytest.mark.parametrize("angle", ["high", "eye", "topless", "bird", "", None])
def test_other_words_keep_the_limit(angle):
    assert vf.max_down(angle) == vf.MAX_DOWN


def test_the_overhead_words_are_exactly_the_tested_ones():
    assert set(vf.OVERHEAD) == {"overhead", "birds_eye", "bird's_eye", "top", "top_down"}


# --- the basis: hair style without a hair colour ----------------------------------------------------------------------


def test_a_person_with_an_approved_hair_style_and_no_colour_is_asked_about_its_length():
    facts = {"inView": [{"kind": "person", "id": "C_MINA", "label": "Mina"}]}
    looks = {"C_MINA": {"parts": {"hairStyle": "long waves"}}}
    qa = vf.basis(facts=facts, looks=looks, sent=["C_MINA"], sources=[{"id": "C_MINA", "version": 2}], names=None,
                  finishes="", rooms=None, angle="eye")
    assert qa["people"] == [{"entityId": "C_MINA", "name": "Mina", "hair": "long waves", "colours": [],
                             "lengths": ["long"], "source": {"version": 2}}]
    items = vf.checklist({"facts": {"camera": {"pitch": 0.0}, **facts}, "qa": qa})
    assert [it["kind"] for it in items if it["subject"] == "C_MINA"] == [vf.HAIR_LENGTH]


# --- the display and labelling keys -----------------------------------------------------------------------------------


def _items():
    return vf.checklist(_contract(openings=[_door(swingInto="hall")]))


def test_a_choice_finding_carries_every_display_key():
    items = _items()
    swing = next(it for it in items if it["kind"] == vf.DOOR_SWING)
    reply = _reply(items, fact_door_swing="toward_camera")
    verdict = vf.judge(items, reply)
    (finding,) = verdict["findings"]
    assert finding == {"id": swing["id"], "kind": vf.DOOR_SWING, "subject": "door_front",
                       "question": swing["question"], "severity": vq.HARD, "expected": ["away_from_camera"],
                       "got": "toward_camera", "seen": "x", "correction": swing["correction"]}


def test_a_count_finding_carries_every_display_key():
    items = _items()
    count = next(it for it in items if it["kind"] == vf.OPENINGS)
    got = {"doors": 2, "windows": 0, "archways": 0}
    (finding,) = vf.judge(items, _reply(items, counts=got))["findings"]
    assert finding == {"id": count["id"], "kind": vf.OPENINGS, "subject": "room", "question": count["question"],
                       "severity": vq.HARD, "expected": count["counts"], "got": got, "seen": "x", "over": ["doors"],
                       "correction": count["correction"]}


def test_an_unverified_entry_carries_every_display_key():
    items = _items()
    angle = next(it for it in items if it["kind"] == vf.ANGLE)
    count = next(it for it in items if it["kind"] == vf.OPENINGS)
    reply = _reply(items)
    for a in reply["answers"]:
        if a["id"] == angle["id"]:
            a.update(choice="unsure", seen="too dark to tell")
        if a["id"] == count["id"]:
            a["doors"] = "two"
    verdict = vf.judge(items, reply)
    assert verdict["findings"] == []
    assert verdict["unverified"] == [
        {"id": angle["id"], "kind": vf.ANGLE, "subject": "camera", "question": angle["question"],
         "seen": "too dark to tell"},
        {"id": count["id"], "kind": vf.OPENINGS, "subject": "room", "question": count["question"], "seen": "x"}]


def test_a_calibration_row_carries_every_labelling_key():
    items = _items()
    reply = _reply(items, fact_door_swing="toward_camera")
    for a in reply["answers"]:
        a["seen"] = f"seen {a['id']}"
    verdict = vf.judge(items, reply)
    check = vf.record(contract={"contractId": "c"}, image_key="i", job_id="j", attempt=0, items=items,
                      answers=reply["answers"], verdict=verdict, status=vf.OWNER_REVIEW, error=None, acting=set(),
                      max_redraws=2, stamp={"model": "m", "promptId": "p", "promptVersion": "1"})
    rows = vf.calibration_rows("SH", check)
    assert len(rows) == len(items)
    swing = next(it for it in items if it["kind"] == vf.DOOR_SWING)
    row = next(r for r in rows if r["kind"] == vf.DOOR_SWING)
    assert row == {"media": "keyframe", "shot_id": "SH", "id": str(swing["id"]), "kind": vf.DOOR_SWING,
                   "question": swing["question"], "expected": "away_from_camera", "answer": "toward_camera",
                   "seen": f"seen {swing['id']}", "model": "fail", "pd": "", "check_model": "m", "prompt_id": "p",
                   "prompt_version": "1"}
    assert [r["id"] for r in rows] == [str(it["id"]) for it in items]


@pytest.mark.asyncio
async def test_an_overruled_finding_becomes_an_unverified_entry_with_every_display_key(monkeypatch):
    from tests.test_rc4_slice5_visual_facts_mut import _check

    _out, record, asked = await _check(monkeypatch, answers={"fact_door_swing": "toward_camera"},
                                       escalated={"fact_door_swing": "away_from_camera"})
    items = _items()
    swing = next(it for it in items if it["kind"] == vf.DOOR_SWING)
    assert asked[1]["ids"] == [swing["id"]]
    (overruled,) = (u for u in record["unverified"] if u.get("overruledBy"))
    assert overruled == {"id": swing["id"], "kind": vf.DOOR_SWING, "subject": "door_front",
                         "question": swing["question"], "seen": "x", "overruledBy": "m-esc"}


# --- the keyframe worker's wiring, through the real job ---------------------------------------------------------------

MINA_SOURCE = {"id": "C_MINA", "recordKey": "char/C_MINA", "stateKey": "default", "version": 3, "digest": "dg-3"}


def _approved_hair(monkeypatch, state):
    """Mina's approved look (C-06) with a hair style and no colour, sent to this draw; the basis call spied on."""
    from app.config import get_settings
    from app.core import rc4_approved_look as looks_core
    from app.workers.handlers import rc3_frame_generation as handler

    monkeypatch.setattr(get_settings(), "rc4_approved_look_text_enabled", True)
    looks = {"C_MINA": {"parts": {"hairStyle": "long waves"}}}

    async def looks_for_shot(*a, job_id, **k):
        return copy.deepcopy(looks), looks_core.record(job_id=job_id, sources=[dict(MINA_SOURCE)])

    monkeypatch.setattr(handler.rc4_approved_look, "looks_for_shot", looks_for_shot)
    monkeypatch.setattr(handler.rc4_approved_look, "block",
                        lambda found, with_looks, today: ("LOOK (keep exactly):\nMina: long waves.", ["C_MINA"]))
    calls = []
    real = handler.rc4_visual_facts.basis

    def basis(**kwargs):
        calls.append(copy.deepcopy(kwargs))
        return real(**kwargs)

    monkeypatch.setattr(handler.rc4_visual_facts, "basis", basis)
    return calls


@pytest.mark.asyncio
async def test_the_basis_is_called_with_the_approved_look_as_sent(monkeypatch, registered):  # noqa: F811
    from tests.test_rc4_slice5_visual_facts import Vision, _keyframe

    vision = Vision(monkeypatch)
    spied: dict[str, list[dict]] = {}

    def prepare(state):
        spied["calls"] = _approved_hair(monkeypatch, state)

    state, _a, result, _r, paid = await _keyframe(monkeypatch, vision, prepare)
    assert result["status"] == "completed", state.queue.failures
    (kwargs,) = spied["calls"]
    assert kwargs["sent"] == ["C_MINA"] and kwargs["sources"] == [MINA_SOURCE] and kwargs["names"] is None
    assert kwargs["looks"] == {"C_MINA": {"parts": {"hairStyle": "long waves"}}}
    qa = state.runs.frame["renderContract"]["qa"]
    assert qa["people"] == [{"entityId": "C_MINA", "name": "Mina", "hair": "long waves", "colours": [],
                             "lengths": ["long"], "source": {k: v for k, v in MINA_SOURCE.items() if k != "id"}}]
    assert state.runs.frame["approvedLook"]["sent"] == ["C_MINA"]
    # the check asked Mina's hair length, from the approved style alone
    assert [it["kind"] for it in vision.calls[0]["items"] if it["subject"] == "C_MINA"] == [vf.HAIR_LENGTH]
    assert paid == []


@pytest.mark.asyncio
async def test_a_room_without_a_label_is_named_by_its_id(monkeypatch, registered):  # noqa: F811
    from tests.test_rc4_slice5_visual_facts import Vision, _keyframe

    vision = Vision(monkeypatch)

    def prepare(state):
        from app.workers.handlers import rc3_frame_generation as handler

        real = handler.rc4_fact_gate_service.place_world

        def place_world(*a, **k):
            record = real(*a, **k)
            for room in (record or {}).get("rooms") or []:
                room.pop("label", None)
            return record

        monkeypatch.setattr(handler.rc4_fact_gate_service, "place_world", place_world)

    state, _a, result, _r, _p = await _keyframe(monkeypatch, vision, prepare)
    assert result["status"] == "completed", state.queue.failures
    assert state.runs.frame["renderContract"]["qa"]["rooms"] == {"room_flat": "room_flat"}


@pytest.mark.asyncio
async def test_the_check_gets_the_contract_with_the_picture_it_checks(monkeypatch, registered):  # noqa: F811
    from tests.test_rc4_slice5_visual_facts import Vision, _keyframe

    vision = Vision(monkeypatch)
    seen = []

    def prepare(state):
        from app.workers.handlers import rc3_frame_generation as handler

        real = handler.rc4_visual_facts_check.check_frame

        async def check_frame(**kwargs):
            seen.append(copy.deepcopy({k: kwargs[k] for k in ("contract", "image_key")}))
            return await real(**kwargs)

        monkeypatch.setattr(handler.rc4_visual_facts_check, "check_frame", check_frame)

    state, _a, result, _r, _p = await _keyframe(monkeypatch, vision, prepare)
    assert result["status"] == "completed", state.queue.failures
    (sent,) = seen
    frame = state.runs.frame
    assert sent["image_key"] == frame["imageKey"]
    assert sent["contract"]["imageKey"] == frame["imageKey"] == frame["renderContract"]["imageKey"]
    assert {k: v for k, v in sent["contract"].items() if k != "imageKey"} == \
        {k: v for k, v in frame["renderContract"].items() if k != "imageKey"}
