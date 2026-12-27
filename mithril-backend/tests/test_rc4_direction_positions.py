"""Where Direction wants people and doors, as data beside its words (spatial ownership, stage 3): what is asked, what is kept of
the answer, and the comparison with staging that reads it. Invented stories. Offline and $0."""

from __future__ import annotations

import copy
import json

import pytest

from app.core import rc3_direction_editor as editor
from app.core import rc3_direction_reading as reading_core
from app.core import rc3_place_names, rc3_state_v2
from app.core import rc3_scene_graph as sg
from app.core import rc4_direction_positions as pos
from app.core import rc4_intent_mismatch as im
from app.prompts import rc4_direction_positions as prompts
from app.prompts.rc3 import contracts
from app.prompts.rc3_direction_editor import EDITOR_VERSION
from app.prompts.rc3_direction_reading import READING_VERSION
from app.workers.handlers import rc3_direction_generation as handler
from tests.rc4_e1_support import ev
from tests.test_rc3_direction_editor import _edited
from tests.test_rc3_direction_handler import _process, env  # noqa: F401 - env is the fixture
from tests.test_rc3_direction_reading import _fixture_extended
from tests.test_rc4_intent_mismatch import ENTRY, HALL, scene
from tests.test_rc4_shot_agreement import BOTH, JUN, KO, MINA

SWITCH = "rc4_direction_positions_enabled"


@pytest.fixture(autouse=True)
def readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    rc3_state_v2.register_readers()


def person(who, *, first=True, **told):
    base = {"here": True, **({"seen": "yes", "side": None, "depth": None} if first else {}), "place": None, "doorway": None, "posture": None}
    return {"who": who, **base, **told}


def said(start=(), end=(), doors=(), end_doors=()):
    """As the model writes it: every value a string, an empty one where the words do not say."""
    def raw(people):
        return [{k: {None: "", True: "yes", False: "no"}.get(v, v) for k, v in p.items()} for p in people]

    return {"start": {"people": raw(start), "doors": [{"door": d, "state": s} for d, s in doors]},
            "end": {"people": raw(end), "doors": [{"door": d, "state": s} for d, s in end_doors]}}


def with_said(reply, positions):
    reply = copy.deepcopy(reply)
    for shot in reply["payload"]["shots"]:
        shot["positions"] = copy.deepcopy(positions)
    return reply


# --- the reply -----------------------------------------------------------------------------------------------------------------


def test_the_schema_only_grows_by_one_field_at_the_end_of_each_shot():
    base = contracts.schema("direction") if hasattr(contracts, "schema") else None
    base = base or handler.rc3_script.request_schema("direction", "gemini")
    before = copy.deepcopy(base)
    grown = prompts.with_field(base)
    assert base == before
    shot = grown["$defs"]["payload"]["properties"]["shots"]["items"]
    assert list(shot["properties"])[-1] == shot["required"][-1] == "positions"
    del shot["properties"]["positions"], shot["required"][-1]
    assert grown == before


def test_the_schema_has_no_choices_the_provider_could_refuse():
    text = json.dumps(prompts.POSITIONS_SCHEMA)
    assert "anyOf" not in text and "enum" not in text and "null" not in text


def test_the_data_is_taken_off_and_the_package_shot_stays_as_it_was():
    plain = _fixture_extended()
    reply = with_said(plain, said([person("P1")]))
    split = reading_core.split_reply(reply, True)
    before = reading_core.split_reply(plain)
    assert split.reply == before.reply and split.notes == before.notes and before.positions is None
    assert split.positions == [said([person("P1")])] * len(plain["payload"]["shots"])
    assert reading_core.package_schema_errors(reply, True) == []
    assert reading_core.package_schema_errors(reply), "not asked for: a field too many, as ever"
    broken = with_said(plain, "nonsense")
    assert reading_core.package_schema_errors(broken, True) == [], "a broken note never fails the paid call"
    assert editor.package_schema_errors(with_said(_edited(takes=True), said()), True) == []


def test_the_data_stays_with_its_shot_when_the_shots_are_renamed():
    from tests.test_rc3_direction_reading import SCRIPT, _extended_reply

    reply = _extended_reply()
    for n, shot in enumerate(reply["payload"]["shots"]):
        shot["positions"] = said([person("P1", place=f"room {n}")])
    split, renamed = reading_core.canonical_split(reading_core.split_reply(reply, True), SCRIPT)
    assert renamed
    kept = pos.record(split.reply["payload"], split.positions, SCRIPT)["shots"]
    assert [kept[s["shot_id"]]["start"]["people"][0]["place"] for s in split.reply["payload"]["shots"]] == [f"room {n}" for n in range(len(kept))]


# --- what is kept ---------------------------------------------------------------------------------------------------------------

SCRIPT_OF = {"scenes": [{"scene_id": "S1", "location_ref": "L1", "beats": [{"beat_id": "B1", "actor_refs": [MINA, JUN]}]}]}
PLAN = {"L1": {"rooms": [{"roomId": "flat"}, {"roomId": "hall"}], "zones": [{"zoneId": ENTRY, "room": "flat"}, {"zoneId": HALL, "room": "hall"}],
               "openings": [{"openingId": "front_door", "label": "Front door"}]}}


def kept(positions, plan=None):
    doc = scene()
    direction = {"shots": [{**doc["direction"]["shots"][0], "scene_id": "S1"}]}
    out = pos.record(direction, [positions], SCRIPT_OF, plan)
    return out["shots"].get("SH1"), [(d["why"], d.get("of")) for d in out["dropped"]]


def test_what_can_be_meant_is_kept_as_it_was_written():
    start = [person(MINA, side="left", depth="fore", place="flat", posture="sitting"), person(JUN, doorway="front_door", place="hall")]
    shot, dropped = kept(said(start, [person(MINA, first=False, posture="벽에 기댐")], doors=[("front_door", "open")]), PLAN)
    assert dropped == [] and shot["start"]["people"] == start
    assert shot["start"]["doors"] == [{"door": "front_door", "state": "open"}] and shot["end"]["people"][0]["posture"] == "벽에 기댐"


@pytest.mark.parametrize("start,doors,plan,why,left", [
    ([person("C_NOBODY")], (), None, (pos.NOBODY, "C_NOBODY"), []),
    ([person(MINA, here=False)], (), None, (pos.NOT_THERE, MINA), [person(MINA, here=None, seen=None)]),
    ([person(MINA, seen="later", side="left")], (), None, (pos.NOT_SEEN, MINA), [person(MINA, seen="later")]),
    ([person(MINA, doorway="front door")], [("front door", "closed")], None, (pos.SHUT_DOOR, MINA), [person(MINA)]),
    ([person(MINA, place="kitchen")], (), PLAN, (pos.UNKNOWN_ROOM, MINA), [person(MINA)]),
    ([person(MINA, doorway="back_door")], (), PLAN, (pos.UNKNOWN_DOOR, MINA), [person(MINA)]),
    ([person(MINA, side="left", posture="sitting"), person(MINA, side="right", posture="sitting")], (), None, (pos.TWICE, MINA),
     [person(MINA, posture="sitting")]),
])
def test_what_cannot_be_meant_is_emptied_and_said(start, doors, plan, why, left):
    shot, dropped = kept(said(start, doors=doors), plan)
    assert why in dropped and shot["start"]["people"] == left


def test_a_doorway_of_a_closed_door_empties_both_and_for_everybody_in_it():
    shot, dropped = kept(said([person(MINA, doorway="door"), person(JUN, doorway="door")], doors=[("door", "closed"), ("other", "open")]))
    assert shot["start"] == {"people": [person(MINA), person(JUN)], "doors": [{"door": "other", "state": "open"}]}
    assert [d[0] for d in dropped] == [pos.SHUT_DOOR] * 2


def test_one_value_that_is_none_costs_only_itself():
    odd = said([person(MINA, side="left", posture="sitting")])
    odd["start"]["people"][0].update({"depth": "far away", "here": True, "place": "  ", "seen": " Yes "})
    odd["start"]["people"] += ["Jun", {"side": "left"}, {"who": " "}, {**odd["start"]["people"][0], "who": JUN, "posture": 7, "place": "x" * 200}]
    odd["start"]["doors"] = [{"door": "", "state": "open"}, {"door": "door", "state": "broken"}, {"door": "gate\ud800", "state": "open"}]
    shot, dropped = kept(odd)
    assert shot["start"] == {"people": [person(MINA, here=None, side="left", posture="sitting"), person(JUN, here=None, side="left")], "doors": []}
    assert (pos.NO_VALUE, MINA) in dropped and (pos.NO_VALUE, JUN) in dropped and (pos.NO_VALUE, "door") in dropped


def test_endless_data_is_cut_short():
    crowd = said([person(f"C_{n}") for n in range(6000)], [person(f"C_{n}", first=False) for n in range(6000)])
    direction = {"shots": [{**scene()["direction"]["shots"][0], "scene_id": "S1", "shot_id": f"SH{n}"} for n in range(20)]}
    out = pos.record(direction, [crowd] * 20, SCRIPT_OF)
    assert len(json.dumps(out)) < 40_000


def test_somebody_of_the_story_who_never_acts_is_kept():
    direction = {"shots": [{**scene()["direction"]["shots"][0], "scene_id": "S1"}]}
    baby = said([person("C_BABY")])
    assert pos.record(direction, [baby], SCRIPT_OF)["dropped"]
    assert not pos.record(direction, [baby], SCRIPT_OF, None, {"entities": [{"entity_id": "C_BABY"}]})["dropped"]


def test_a_door_said_open_and_closed_is_neither():
    shot, dropped = kept(said(doors=[("door", "open"), ("door", "closed"), ("door", "open")]))
    assert shot["start"]["doors"] == [] and (pos.TWICE, "door") in dropped


def test_missing_and_broken_data_is_said_and_costs_nothing():
    assert kept(None) == (None, [(pos.MISSING, None)])
    assert kept({"start": 1}) == (None, [(pos.INVALID, None)])
    direction = {"shots": [{**scene()["direction"]["shots"][0], "scene_id": "S1"}]}
    assert pos.record(direction, [], SCRIPT_OF)["shots"] == {}, "not one per shot: whose is whose is not known"


def test_the_data_is_of_the_words_it_was_written_with():
    doc = scene()
    shot = doc["direction"]["shots"][0]
    doc[pos.KEY] = pos.record({"shots": [shot]}, [said([person(MINA)])], SCRIPT_OF)
    assert pos.of_shot(doc, "SH1")["start"]["people"] == [person(MINA)] and pos.of_shot(doc, "SH2") is None
    other = copy.deepcopy(doc)
    other["direction"]["shots"][0]["purpose"] = "다른 목적"
    assert pos.of_shot(other, "SH1"), "what the shot is for places nobody"
    for field in ("entry_state", "exit_state", "composition", "focus", "camera_movement", "audio_intent"):
        other = copy.deepcopy(doc)
        other["direction"]["shots"][0][field] = "고친 글."
        assert pos.of_shot(other, "SH1") is None, field
    doc["direction"]["shots"][0]["acting"] = [{"actor_ref": MINA, "instruction": "앉는다."}]
    assert pos.of_shot(doc, "SH1") is None and pos.of_shot({}, "SH1") is None


# --- compared with staging --------------------------------------------------------------------------------------------------------


def compared(positions, plan=None, **staged):
    doc = scene(entry="미나가 화면 오른쪽 거리에 누워 있다. 현관문은 활짝 열려 있다.", **staged)  # the words are not asked where there is data
    shot = {**doc["direction"]["shots"][0], "scene_id": "S1"}
    doc["direction"]["shots"][0] = shot
    doc[pos.KEY] = pos.record({"shots": [shot]}, [positions], SCRIPT_OF, plan)
    return {(f["what"], f["when"], f["who"]): f["status"] for f in im.of_shot(doc, "SH1", KO)}


def test_the_same_positions_agree_and_what_is_left_empty_is_unknown():
    got = compared(said([person(MINA, side="left", place="flat", posture="standing"), person(JUN)], [person(MINA, first=False)],
                        doors=[("front_door", "closed")]), PLAN)
    assert {k for k, v in got.items() if v == im.DIFFER} == set()
    assert {got[(w, im.START, MINA)] for w in (im.IN_PICTURE, im.SIDE, im.PLACE, im.POSTURE, im.PRESENT)} == {im.AGREE}
    assert got[(im.DOOR, im.START, "front_door")] == im.AGREE
    assert {got[(w, im.START, JUN)] for w in (im.SIDE, im.DEPTH, im.PLACE, im.POSTURE)} == {im.UNKNOWN}


@pytest.mark.parametrize("told,what", [
    ({"side": "right"}, im.SIDE), ({"place": "hall"}, im.PLACE), ({"doorway": "front_door"}, im.PLACE), ({"posture": "sitting"}, im.POSTURE),
    ({"seen": "no"}, im.IN_PICTURE), ({"here": False, "seen": "no"}, im.PRESENT)])
def test_each_other_position_is_a_difference(told, what):
    got = compared(said([person(MINA, **told)]), PLAN, timed=True)
    assert got[(what, im.START, MINA)] == im.DIFFER


def test_who_comes_in_later_and_who_is_not_staged():
    enters = {"absent": (JUN,), "events": [ev("enter", JUN, to=HALL)]}
    later = compared(said([person(JUN, here=False, seen="later")], [person(JUN, first=False)]), **enters)
    assert im.DIFFER not in later.values() and later[(im.PRESENT, im.END, JUN)] == im.AGREE
    waiting = compared(said([person(JUN, here=False, seen="later")], [person(JUN, first=False)]))
    assert im.DIFFER not in waiting.values(), "staging has him wait out in the corridor"
    assert waiting[(im.IN_PICTURE, im.START, JUN)] == im.UNKNOWN, "from when on he is seen, staging does not say"
    now = compared(said([person(JUN)]), **enters)
    assert [k for k, v in now.items() if v == im.DIFFER] == [(im.IN_PICTURE, im.START, JUN)], "told once, not twice"
    coming = compared(said([person(JUN, seen=None)]), **enters)
    assert im.DIFFER not in coming.values(), "already coming in by the words, and coming in during the shot by staging"
    going = compared(said([], [person(JUN, first=False)]), events=[ev("exit", JUN)])
    assert going[(im.PRESENT, im.END, JUN)] == im.UNKNOWN, "still seen as he walks away"
    out = compared(said([person(JUN)]), in_frame=BOTH[:1])
    assert out[(im.IN_PICTURE, im.START, JUN)] == im.DIFFER


def test_a_step_apart_is_no_two_places_and_an_unstaged_posture_is_unknown():
    near = compared(said([person(MINA, side="center", depth="fore", posture="벽에 기댐")]))
    assert near[(im.SIDE, im.START, MINA)] == im.UNKNOWN and near[(im.DEPTH, im.START, MINA)] == im.UNKNOWN and near[(im.POSTURE, im.START, MINA)] == im.UNKNOWN


@pytest.mark.parametrize("state,staged,status", [("open", "closed", im.DIFFER), ("closed", "open", im.DIFFER), ("ajar", "open", im.UNKNOWN),
                                                 ("ajar", "closed", im.DIFFER), ("open", "open", im.AGREE),
                                                 ("moving", "closed", im.UNKNOWN), ("moving", "open", im.UNKNOWN)])
@pytest.mark.parametrize("name", ["front_door", "현관문"])
def test_a_door_by_its_id_or_the_only_one_its_name_can_mean(state, staged, status, name):
    assert compared(said(doors=[(name, state)]), door=staged)[(im.DOOR, im.START, "front_door")] == status


def test_another_door_of_the_plan_is_not_the_one_staged():
    plan = {"L1": {**PLAN["L1"], "openings": [*PLAN["L1"]["openings"], {"openingId": "storage_door", "label": "창고 문"}]}}
    for state in ("open", "closed"):
        got = compared(said([person(MINA, doorway="storage_door")] if state == "open" else [], doors=[("storage_door", state)]), plan)
        assert got[(im.DOOR, im.START, "storage_door")] == im.UNKNOWN and im.DIFFER not in got.values()


def test_a_doorway_is_of_both_its_rooms_and_a_moving_door_may_still_be_shut():
    moving = compared(said([person(MINA, doorway="front_door", place="hall")], doors=[("front_door", "moving")]), PLAN)
    assert im.DIFFER not in moving.values()
    c = {"zone": ENTRY, "doorway": "front_door"}
    doc = scene()
    s = sg._scene(sg._current_graph_with(doc, "SH1"))
    plan = {"rooms": {ENTRY: "flat", HALL: "hall"}, "doors": {"front_door": "Front door"}}
    fact = im._where(person(MINA, doorway="front_door", place="hall"), c, sg._zones(s), sg._openings(s), plan, im.START, set(), {}, None, True)
    assert fact["status"] == im.AGREE


@pytest.mark.parametrize("words", ["일어서려 함", "about to stand", "서 있지 않음", "바닥에 쓰러져 앉음"])
def test_a_posture_in_other_words_is_not_read(words):
    assert compared(said([person(MINA, posture=words)]), postures={MINA: "kneeling"})[(im.POSTURE, im.START, MINA)] == im.UNKNOWN


def test_a_place_in_words_is_compared_by_its_kind():
    assert compared(said([person(MINA, place="복도")]))[(im.PLACE, im.START, MINA)] == im.DIFFER
    for outside in ("복도", "길거리", "계단"):  # both outside: the same place or not, the words do not tell
        assert compared(said([person(JUN, place=outside)]))[(im.PLACE, im.START, JUN)] == im.UNKNOWN
    assert compared(said([person(MINA, place="부엌")]))[(im.PLACE, im.START, MINA)] == im.UNKNOWN, "it may be a part of it"
    assert compared(said([person(JUN, place="부엌")]))[(im.PLACE, im.START, JUN)] == im.DIFFER, "not out in the corridor"
    assert compared(said([person(JUN, place="어딘가")]))[(im.PLACE, im.START, JUN)] == im.UNKNOWN


def test_the_report_says_what_it_read():
    doc = scene()
    doc["direction"]["shots"][1] = {**doc["direction"]["shots"][0], "shot_id": "SH2"}
    assert im.report(doc, KO)["readFrom"] == {"SH1": im.WORDS, "SH2": im.WORDS}
    doc[pos.KEY] = pos.record({"shots": doc["direction"]["shots"][:1]}, [said([person(MINA)])], SCRIPT_OF)
    assert im.report(doc, KO)["readFrom"] == {"SH1": im.DATA, "SH2": im.WORDS}


# --- the worker --------------------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_off_nothing_is_asked_and_nothing_is_stored(env):  # noqa: F811
    env.runs.doc.update({"directionEditor": EDITOR_VERSION, "directionReading": READING_VERSION})
    await _process(env, [_fixture_extended(), _edited(takes=True)])
    for call in env.provider.calls:
        assert prompts.RC4_DIRECTION_POSITIONS_RULES not in call["system_instruction"] and "positions" not in json.dumps(call["schema"])
    assert pos.KEY not in env.runs.doc


@pytest.mark.asyncio
async def test_on_both_are_asked_the_edit_is_kept_and_the_shot_is_as_ever(env, monkeypatch):  # noqa: F811
    env.runs.doc.update({"directionEditor": EDITOR_VERSION, "directionReading": READING_VERSION})
    plain, edit = _fixture_extended(), _edited(takes=True)
    await _process(env, [plain, edit])
    off, off_calls = copy.deepcopy(env.runs.doc), list(env.provider.calls)
    monkeypatch.setattr(handler.settings, SWITCH, True)
    env.provider.calls.clear()
    await _process(env, [with_said(plain, said([person("P1", side="left")])), with_said(edit, said([person("P1", side="right")]))])
    for call, before in zip(env.provider.calls, off_calls, strict=True):
        assert call["system_instruction"] == before["system_instruction"] + "\n\n" + prompts.RC4_DIRECTION_POSITIONS_RULES
        assert json.loads(call["prompt"]) == json.loads(before["prompt"]), "the draft's own data is not shown to the editor"
        assert "positions" in call["schema"]["$defs"]["payload"]["properties"]["shots"]["items"]["required"]
    doc = env.runs.doc
    assert doc["direction"] == off["direction"] and doc["directionDigest"] == off["directionDigest"] and doc["reading"] == off["reading"]
    first = doc["direction"]["shots"][0]["shot_id"]
    assert pos.of_shot(doc, first)["start"]["people"][0]["side"] == "right" and doc[pos.KEY]["dropped"] == []


@pytest.mark.asyncio
async def test_a_failed_edit_keeps_the_drafts_data(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(handler.settings, SWITCH, True)
    env.runs.doc.update({"directionEditor": EDITOR_VERSION, "directionReading": READING_VERSION})
    await _process(env, [with_said(_fixture_extended(), said([person("P1", side="left")])), RuntimeError("provider down")])
    doc = env.runs.doc
    assert doc["editorPass"]["outcome"] == "failed"
    assert pos.of_shot(doc, doc["direction"]["shots"][0]["shot_id"])["start"]["people"][0]["side"] == "left"


@pytest.mark.asyncio
async def test_without_the_reading_the_switch_changes_nothing(env, monkeypatch):  # noqa: F811
    from tests.test_rc3_direction_handler import direction_reply

    monkeypatch.setattr(handler.settings, SWITCH, True)
    await _process(env, [direction_reply()])
    assert prompts.RC4_DIRECTION_POSITIONS_RULES not in env.provider.calls[0]["system_instruction"] and pos.KEY not in env.runs.doc


@pytest.mark.asyncio
async def test_unreadable_data_never_costs_the_direction(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(handler.settings, SWITCH, True)
    env.runs.doc["directionReading"] = READING_VERSION

    def boom(*_a, **_k):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(handler.rc4_direction_positions, "record", boom)
    result = await _process(env, [with_said(_fixture_extended(), said())])
    assert result["status"] == "completed" and pos.KEY not in env.runs.doc


@pytest.mark.asyncio
async def test_the_editor_names_rooms_by_the_plan_only_for_the_data(env, monkeypatch):  # noqa: F811
    """03 is sent the place plan; the editor was not. Its data names rooms and doors by the plan's IDs, so then it is told those,
    without the things in the rooms and without the rules for planning shots by them."""
    view = [{"rooms": [{"room_id": "flat", "name": "Flat", "things": [{"id": "sofa"}]}],
             "openings": [{"opening_id": "front_door", "name": "Front door", "kind": "door", "joins": ["flat", "hall"], "opens_into": "flat"}]}]
    seen = []
    real = handler._editor_pass

    async def watched(*args, **kwargs):
        seen.append("place_view" in kwargs)
        return await real(*args, **{**kwargs, "place_view": view})

    monkeypatch.setattr(handler, "_editor_pass", watched)
    env.runs.doc.update({"directionEditor": EDITOR_VERSION, "directionReading": READING_VERSION})
    await _process(env, [_fixture_extended(), _edited(takes=True)])
    assert rc3_place_names.FIELD not in json.loads(env.provider.calls[1]["prompt"]), "no data asked for: as before"
    env.provider.calls.clear()
    monkeypatch.setattr(handler.settings, SWITCH, True)
    await _process(env, [with_said(_fixture_extended(), said()), with_said(_edited(takes=True), said())])
    assert json.loads(env.provider.calls[1]["prompt"])[rc3_place_names.FIELD] == [
        {"rooms": [{"room_id": "flat", "name": "Flat"}], "openings": [{"opening_id": "front_door", "name": "Front door", "joins": ["flat", "hall"]}]}]
    assert "## The places (place_plan)" not in env.provider.calls[1]["system_instruction"]
    assert seen == [False, False], "no plan was sent to 03 here"
