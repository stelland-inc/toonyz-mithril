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


# --- Korean marks respect word boundaries (L5 rule, coordinator, 2026-12-16) -----------------------------------------
# A one-syllable mark counts at a word's start, alone or before a head noun, with particles after it (돌 also at a
# word's end: 조약돌); a mark that starts with 은 (an adjective's ending) counts only at a word's start; longer marks
# count inside compounds. A missed finish forbids that finish, so compounds that are stone must stay stone.


@pytest.mark.parametrize("fn, words, families", [
    # a one-syllable mark inside an ordinary word
    (vf.finish_families, "돌출된 벽", []),  # 돌출, protruding
    (vf.finish_families, "돌아서 보이는 벽", []),  # 돌다, to turn
    (vf.finish_families, "돌이켜 본 벽", []),  # 돌이키다: 돌이 then more syllables
    (vf.finish_families, "돌고래 벽화", []),
    (vf.finish_families, "소용돌이 무늬 벽지", []),  # 소용돌이, a whirl (a not-mark)
    (vf.finish_families, "돌돌 말린 벽지", []),  # 돌돌, rolled (a not-mark)
    (vf.finish_families, "향이 감돌던 벽", []),  # 감돌다: 돌 ends the stem, a verb ending follows
    (vf.hair_lengths, "숨긴 얼굴", []),  # 긴 never ends a word as the mark: after a syllable it is a verb's
    (vf.hair_lengths, "잘생긴 얼굴", []),  # 생긴
    (vf.hair_lengths, "긴장한 표정", []),  # 긴장, tension
    (vf.hair_colours, "흰자", []),
    (vf.hair_colours, "새하얀", ["light"]),  # 하얀 (two syllables) inside an intensifier still counts
    # 은색 and 은발 after an adjective's 은
    (vf.hair_colours, "짙은색 머리", []),
    (vf.hair_colours, "같은색", []),
    (vf.hair_colours, "붉은색 머리", ["red"]),  # red, never silver
    (vf.hair_colours, "작은발", []),  # 은발 after 작
    # an ordinary word that holds a longer mark
    (vf.finish_families, "모던 스타일 벽지", []),  # 스타일 holds 타일
    (vf.finish_families, "스타일리시한 타일", ["tiles"]),
])
def test_korean_marks_do_not_match_inside_ordinary_words(fn, words, families):
    assert fn(words) == families


@pytest.mark.parametrize("fn, words, families", [
    # a one-syllable mark with particles, or before a head noun
    *((vf.finish_families, f"돌{p} 쌓은 벽", ["stone"]) for p in ("", "이", "을", "로", "은", "의", "과", "도", "만", "으로")),
    (vf.finish_families, "돌이다", ["stone"]),
    (vf.finish_families, "벽은 돌입니다", ["stone"]),
    (vf.finish_families, "돌벽", ["stone"]),
    (vf.finish_families, "돌벽으로 된 방", ["stone"]),
    (vf.finish_families, "돌담", ["stone"]),
    (vf.finish_families, "돌바닥과 나무 벽", ["stone", "wood_panels"]),
    # 돌 ends compounds that are stone
    (vf.finish_families, "조약돌 벽", ["stone"]),
    (vf.finish_families, "주춧돌로 쌓은 벽", ["stone"]),
    (vf.finish_families, "모퉁이돌", ["stone"]),
    (vf.finish_families, "조약돌벽으로 된 방", ["stone"]),  # and before a head noun
    (vf.finish_families, "적벽돌과 맷돌", ["brick", "stone"]),
    (vf.finish_families, "(돌)", ["stone"]),  # punctuation is a word boundary
    (vf.finish_families, "stone/돌", ["stone"]),
    (vf.hair_lengths, "긴 머리", ["long"]),
    (vf.hair_lengths, "긴머리", ["long"]),
    (vf.hair_lengths, "긴머리카락", ["long"]),
    (vf.hair_colours, "흰머리", ["light"]),
    (vf.hair_colours, "흰색", ["light"]),
    (vf.hair_colours, "흰빛 머리", ["light"]),
    (vf.hair_colours, "은색 머리", ["light"]),
    (vf.hair_colours, "은발이", ["light"]),
    # longer marks still count inside compounds and after intensifiers
    (vf.finish_families, "적벽돌", ["brick"]),
    (vf.finish_families, "노출콘크리트 벽", ["stone"]),
    (vf.finish_families, "인조대리석", ["stone"]),
    (vf.finish_families, "모자이크타일", ["tiles"]),
    (vf.finish_families, "통나무 벽", ["wood_panels"]),
    (vf.hair_colours, "진갈색", ["brown"]),
    (vf.hair_colours, "새까만 머리", ["black"]),
    (vf.hair_colours, "검은색", ["black"]),
    (vf.hair_lengths, "단발머리", ["short"]),
])
def test_korean_marks_still_match_with_particles_heads_and_compounds(fn, words, families):
    assert fn(words) == families


PARTICLES = ["입니다", "으로", "에서", "처럼", "이나", "이랑", "까지", "이고", "이며", "이다", "이", "가", "을", "를", "은", "는",
             "의", "도", "만", "로", "과", "와", "에", "나", "랑", "뿐", "인"]
HEADS = ["머리카락", "머릿결", "머리", "바닥", "색", "빛", "벽", "담"]


@pytest.mark.parametrize("particle", PARTICLES)
def test_each_particle_lets_a_one_syllable_mark_count(particle):
    assert vf.finish_families(f"돌{particle}") == ["stone"]
    assert vf.finish_families(f"조약돌{particle}") == ["stone"]
    assert vf.finish_families(f"돌벽{particle}") == ["stone"]
    assert vf.hair_lengths(f"긴머리{particle}") == ["long"]


@pytest.mark.parametrize("head", HEADS)
def test_each_head_noun_lets_a_one_syllable_mark_count(head):
    assert vf.finish_families(f"돌{head}") == ["stone"]
    assert vf.finish_families(f"조약돌{head}") == ["stone"]
    assert vf.hair_colours(f"흰{head}") == ["light"]
    assert vf.hair_lengths(f"긴{head}이") == ["long"]


def test_the_particles_and_heads_are_exactly_the_tested_ones():
    assert list(vf._PARTICLES) == PARTICLES and list(vf._HEADS) == HEADS


def test_a_syllable_that_is_neither_head_nor_particle_stops_the_match():
    for word in ("돌출", "돌고래", "조약돌출", "긴장", "흰자", "돌벽돌출"):
        assert vf._marks(word, {"k": ("돌", "긴", "흰")}) == set(), word


def test_a_masked_word_is_a_word_boundary():
    # a mark found, or a not-mark, is masked with a space: the syllable after it starts a word
    assert vf._marks("웨이브단발긴머리", vf._LENGTHS) == {"short", "long"}
    assert vf._marks("웨이브스타일긴머리", vf._LENGTHS) == {"long"}
    # without the mask, 긴 would follow 브 inside one word and not count
    assert vf._marks("웨이브긴머리", vf._LENGTHS) == set()


def test_an_ascii_mark_counts_only_as_a_whole_word():
    assert vf.hair_lengths("an oblong face") == [] and vf.hair_lengths("long hair") == ["long"]
    assert vf.finish_families("milestone markers") == [] and vf.finish_families("stone walls") == ["stone"]


def test_no_not_mark_holds_another():
    assert not [(a, b) for a in vf._NOT_MARKS for b in vf._NOT_MARKS if a != b and a in b]


def test_the_one_syllable_and_eun_marks_are_the_bound_ones():
    # the marks the word-boundary rule binds: every one-syllable Korean mark and every mark that starts with 은; a new
    # one must be placed (a noun that ends compounds, or an adjective form that only starts a word)
    marks = {m for _, table in _korean_tables() for ms in table.values() for m in ms if not m.isascii()}
    assert {m for m in marks if len(m) == 1} == {"돌", "긴", "흰"}
    assert vf._ENDS_COMPOUNDS == ("돌",)
    assert {m for m in marks if m.startswith("은")} == {"은발", "은색"}
    assert vf._NOT_MARKS == ("소용돌이", "스타일", "돌돌")


def test_a_not_mark_is_masked_first_and_names_no_family():
    table = {"t": ("타일",), "x": ("스타",), "y": ("스타일리",)}
    assert vf._marks("스타일", table) == set()  # masked whole, before any mark
    assert vf._marks("스타일리시", table) == set()  # even before a longer mark
    assert vf._marks("스타일 타일", table) == {"t"}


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
