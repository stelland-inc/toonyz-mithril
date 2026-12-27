"""Staging says which of its zones and openings the names in Direction's positions are (``rc4_position_names_enabled``): what is
asked, what is taken of the answer, and the comparison that reads it. Invented stories. Offline and $0."""

from __future__ import annotations

import copy
import json

import jsonschema
import pytest

from app.config import Settings
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2
from app.core import rc4_direction_positions as pos
from app.core import rc4_intent_mismatch as im
from app.core import rc4_position_names as names
from app.prompts import rc3_staging as sp
from app.prompts import rc4_position_names as prompts
from tests.rc4_e1_support import ev
from tests.test_rc3_direction_handler import env  # noqa: F401 - env is a fixture
from tests.test_rc3_sc2_staging_off_baseline import GRAPHS, requests_of
from tests.test_rc4_direction_positions import PLAN, SCRIPT_OF, person, said
from tests.test_rc4_intent_mismatch import ENTRY, HALL, STREET, WHERE, scene
from tests.test_rc4_shot_agreement import BOTH, JUN, MINA, named

SORA = "C_SORA"

SWITCH = "rc4_position_names_enabled"
POSITIONS = "rc4_direction_positions_enabled"
READING = "pair_performance_reading_faces"  # the case of the off baseline whose Direction has the reading, and with it positions


def door(name, *ids):
    return {"name": name, "kind": "door", "ids": list(ids)}


def room(name, *ids):
    return {"name": name, "kind": "room", "ids": list(ids)}


def linked(*answers, positions, **staged):
    """The comparison of one shot, with what staging said the names are."""
    doc = scene(timed=True, **staged)
    shot = {**doc["direction"]["shots"][0], "scene_id": "S1"}
    doc["direction"]["shots"][0] = shot
    doc[pos.KEY] = pos.record({"shots": [shot]}, [positions], SCRIPT_OF)
    asked = names.asked(doc[pos.KEY], doc["direction"])["S1"]
    doc["sceneGraphs"]["S1"][names.KEY] = names.links(list(answers), asked, doc["sceneGraphs"]["S1"]["graph"])
    return {(f["what"], f["when"], f["who"]): (f["status"], f.get("why")) for f in im.of_shot(doc, "SH1")}


@pytest.fixture
def readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    rc3_state_v2.register_readers()


# --- what is asked ----------------------------------------------------------------------------------------------------------------


def test_each_name_is_asked_once_and_nobodys_position_with_it():
    direction = {"shots": [{"shot_id": "SH1", "scene_id": "S1"}, {"shot_id": "SH2", "scene_id": "S1"}, {"shot_id": "SH3", "scene_id": "S2"}]}
    told = said([person(MINA, place="다락", doorway="다락문", posture="lying")], [person(MINA, first=False, place="지하실")], doors=[("뒷문", "open")])
    kept = pos.record(direction, [told, told, said([person(MINA)])], SCRIPT_OF)
    assert names.asked(kept, direction) == {"S1": {"rooms": ["다락", "지하실"], "doors": ["다락문", "뒷문"]}}
    assert names.asked(None, direction) == names.asked({}, {}) == {}


def test_a_scene_with_a_place_plan_is_not_asked():
    direction = {"shots": [{"shot_id": "SH1", "scene_id": "S1"}]}
    assert names.asked(pos.record(direction, [said([person(MINA, place="flat")])], SCRIPT_OF, PLAN), direction) == {}


# --- what is taken of the answer ----------------------------------------------------------------------------------------------------


ASKED = {"rooms": ["다락", "거실"], "doors": ["뒷문", "욕실 문", "창"]}


@pytest.mark.parametrize("answer,taken", [
    ([room("다락", HALL)], {"rooms": {"다락": [HALL]}, "doors": {}}), ([room("거실", ENTRY, ENTRY)], {"rooms": {"거실": [ENTRY]}, "doors": {}}),
    ([door("뒷문", "front_door")], {"rooms": {}, "doors": {"뒷문": "front_door"}}),
    ([room("다락", "Z_NOWHERE")], None), ([room("다락", HALL, "Z_NOWHERE")], None), ([room("다락")], None), ([room("부엌", HALL)], None),
    ([room("다락", HALL), room("다락", ENTRY)], None), ([door("다락", "front_door")], None), ([door("뒷문", "no_door")], None),
    ([door("뒷문", "front_door", "x")], None), ([door("욕실 문", "front_door")], None), ([{"name": "다락"}, "x", None], None), (None, None)])
def test_a_link_is_taken_only_as_far_as_the_kept_scene_bears_it_out(answer, taken):
    graph = scene()["sceneGraphs"]["S1"]["graph"]
    assert names.links(answer, ASKED, graph) == (taken or {"rooms": {}, "doors": {}})


def test_a_link_against_what_both_names_say_is_not_taken_and_the_wrong_room_is_still_found(readers):
    """Found in review: such a link made somebody in the corridor agree with being inside the flat."""
    told = said([person(MINA, place="복도")])
    alone = linked(positions=told)[(im.PLACE, im.START, MINA)]
    assert alone == (im.DIFFER, None) == linked(room("복도", ENTRY), positions=told)[(im.PLACE, im.START, MINA)]


def test_links_that_make_every_name_every_zone_tell_nothing_apart():
    graph = scene()["sceneGraphs"]["S1"]["graph"]
    asked, every = {"rooms": ["다락", "창고"], "doors": []}, [room("다락", ENTRY, HALL, STREET), room("창고", HALL, STREET, ENTRY)]
    assert names.links(every, asked, graph)["rooms"] == {}
    assert set(names.links(every[:1], asked, graph)["rooms"]) == {"다락"}, "one name for the whole place is one"
    assert set(names.links([every[0], room("창고", ENTRY)], asked, graph)["rooms"]) == {"다락", "창고"}, "a room of it, and all of it"


def test_a_window_is_no_door():
    graph = copy.deepcopy(scene()["sceneGraphs"]["S1"]["graph"])
    sg._scene(graph)["geography"]["openings"].append({"opening_id": "w1", "description": "창문", "between": [ENTRY, HALL]})
    assert names.links([door("창", "w1")], ASKED, graph)["doors"] == {}


def test_the_reply_goes_on_without_the_links():
    reply = {"status": "ready", "scene": {"scene_id": "S1", names.ANSWER: [room("다락", HALL)]}}
    before = copy.deepcopy(reply)
    rest, answer = names.taken_off(reply)
    assert rest == {"status": "ready", "scene": {"scene_id": "S1"}} and answer == [room("다락", HALL)] and reply == before
    assert names.taken_off({"scene": {}}) == ({"scene": {}}, None) and names.taken_off(None) == (None, None)


# --- the comparison ------------------------------------------------------------------------------------------------------------------


def test_with_the_link_a_wrong_room_is_found_and_the_right_one_agrees(readers):
    """The audit's blind spot: 0 of 404 people put in the basement were noticed, for no list of words knows which zone it is."""
    told = said([person(MINA, place="다락")])
    assert linked(positions=told)[(im.PLACE, im.START, MINA)] == (im.UNKNOWN, im.NAME)
    assert linked(room("다락", HALL), positions=told)[(im.PLACE, im.START, MINA)] == (im.DIFFER, None)
    assert linked(room("다락", ENTRY), positions=told)[(im.PLACE, im.START, MINA)] == (im.AGREE, None)
    assert linked(room("다락", "Z_NOWHERE"), positions=told)[(im.PLACE, im.START, MINA)] == (im.UNKNOWN, im.NAME)


def test_with_the_link_somebody_stepping_through_is_already_in_the_next_room(readers):
    crossing = {"door": "open", "events": [ev("cross", MINA, target="front_door", to=HALL, timing="under_way")]}
    told = said([person(MINA, place="복도")])
    assert linked(room("복도", HALL), positions=told, **crossing)[(im.PLACE, im.START, MINA)] == (im.AGREE, im.UNDER_WAY)
    assert linked(room("복도", HALL), positions=told)[(im.PLACE, im.START, MINA)] == (im.DIFFER, None)


def test_who_is_told_at_the_end_in_the_room_staging_has_them_leave_has_not_left(readers):
    leaves = {"door": "open", "events": [ev("exit", MINA, target="front_door", to=HALL)]}
    for told, status in (({"place": "거실"}, im.DIFFER), ({"place": "거실", "doorway": "현관문"}, im.UNKNOWN)):
        got = linked(room("거실", ENTRY), positions=said([person(MINA)], [person(MINA, first=False, posture="standing", **told)]), **leaves)
        assert got[(im.PRESENT, im.END, MINA)][0] == status, told


def test_a_door_is_the_one_staging_says_and_no_other_where_it_was_asked(readers):
    told = said(doors=[("뒷문", "open")])
    assert linked(door("뒷문", "front_door"), positions=told)[(im.DOOR, im.START, "front_door")] == (im.DIFFER, None)
    none = linked(door("뒷문"), positions=told)
    assert none[(im.DOOR, im.START, "뒷문")] == (im.UNKNOWN, im.NAME) and (im.DOOR, im.START, "front_door") not in none
    same_kind = linked(door("현관문"), positions=said(doors=[("현관문", "open")]))
    assert same_kind[(im.DOOR, im.START, "front_door")] == (im.DIFFER, None), "both are called a front door"


# --- the app does not ask for what Direction says is not so ----------------------------------------------------------------------------


def test_only_who_is_told_unseen_all_through_the_shot_is_unseen():
    direction = {"shots": [{"shot_id": "SH1", "scene_id": "S1"}, {"shot_id": "SH2", "scene_id": "S1"}]}
    kept = pos.record(direction, [said([person(MINA, seen="no"), person(JUN, seen="later")]), said([person(MINA, seen=None), person(JUN)])], SCRIPT_OF, PLAN)
    assert names.unseen(kept, direction) == {"SH1": frozenset({MINA})} and names.unseen(None, direction) == {}


@pytest.mark.parametrize("unseen,asked", [(None, {(JUN, "SH1"), (JUN, "SH2")}), ({"SH1": frozenset({JUN})}, {(JUN, "SH2")}),
                                          ({"SH1": frozenset({JUN}), "SH2": frozenset({JUN})}, set())])
def test_the_presence_check_asks_for_nobody_direction_leaves_out_of_the_picture(readers, unseen, asked):
    """Found on the fresh scenes of 2026-12-24: 20 of 22 questions were of people this check had put into the picture."""
    from app.core import rc3_presence
    from tests.rc4_e1_support import graph, scene_input, shot
    g = graph("S1", [named(MINA, ENTRY), named(JUN, HALL)], [shot("SH1", [], in_frame=BOTH[:1]), shot("SH2", [], in_frame=BOTH[:1])],
              zones=WHERE, openings=[{"opening_id": "front_door", "state": "open"}])
    result = rc3_state_v2.evaluate_episode([scene_input(g, "S1", release="all", with_room=False, with_beats=False)])["scenes"][0]
    script = {"scene_id": "S1", "beats": [{"beat_id": "B1", "kind": "action", "actor_refs": [MINA, JUN], "text": "x"}]}
    shots = [{"shot_id": s, "primary_beat_ids": ["B1"]} for s in ("SH1", "SH2")]
    found = rc3_presence.check(script, shots, g, result, unseen=unseen)
    assert unseen is None or found["findings"] == [f for f in rc3_presence.check(script, shots, g, result)["findings"] if f["shot"] not in unseen]
    assert found.get("unseen", []) == [{"shot": s, "entity": JUN} for s in unseen or ()]
    assert rc3_presence.record(found, found, 0, None).get("unseen", []) == found.get("unseen", [])
    assert found["skipped"] is None and {(f["entity"], f["shot"]) for f in found["findings"] if "in_frame" in f["missing"]} == asked


def test_whom_direction_has_in_a_shot_is_who_it_lists_or_tells_to_act():
    direction = {"shots": [{"shot_id": "SH1", "scene_id": "S1", "acting": [{"actor_ref": JUN, "instruction": "x"}]}, {"shot_id": "SH2", "scene_id": "S1"},
                           {"shot_id": "SH3", "scene_id": "S1"}]}
    kept = pos.record(direction, [said([person(MINA, seen="no")]), said([person(MINA)]), said([])], SCRIPT_OF, PLAN)
    assert names.told_of(kept, direction) == {"SH1": frozenset({MINA, JUN}), "SH2": frozenset({MINA})}, "a shot that lists nobody tells nothing"
    assert names.told_of(None, direction) == {}


@pytest.mark.parametrize("start,end,shot,told", [
    ([person(MINA)], [person(MINA), person(JUN)], {}, {MINA, JUN}),                                  # only at the end
    ([person(MINA)], [], {"asset_ids": [f"CHAR:{JUN}", "ITEM:I_X"]}, {MINA, JUN}),                   # forgotten, yet its picture is given
    ([person(MINA), person(JUN, here="no", seen="no")], [person(MINA), person(JUN, here="no")], {"asset_ids": [f"CHAR:{JUN}"]}, {MINA}),
    ([person(MINA), person(JUN, here="no", seen="later")], [person(MINA), person(JUN)], {}, {MINA, JUN}),  # comes in
    ([person(MINA), person("소라")], [person(MINA)], {}, None), ([person(MINA)], [person("c_jun")], {}, None),  # a list with a name nobody has
])
def test_a_list_direction_did_not_write_whole_takes_nobody_out(start, end, shot, told):
    direction = {"shots": [{"shot_id": "SH1", "scene_id": "S1", **shot}]}
    kept = pos.record(direction, [said(start, end)], SCRIPT_OF, PLAN)
    assert names.told_of(kept, direction) == ({} if told is None else {"SH1": frozenset(told)})


@pytest.mark.parametrize("told_of,actors,asked", [
    (None, 2, True), ({}, 2, True), ({"SH1": frozenset({MINA})}, 2, True),                      # nothing told of that shot: as before
    ({"SH2": frozenset({MINA, JUN})}, 2, False), ({"SH2": frozenset({MINA, JUN, SORA})}, 2, True),
    ({"SH2": frozenset({MINA, JUN})}, 3, True),                                                 # the beat has her act: asked for whatever is listed
])
def test_a_witness_is_only_somebody_direction_has_in_the_shot(readers, told_of, actors, asked):
    """Found on the paid smoke test of 2026-12-25: the vicar at his desk, two rooms away, was asked into the picture of the nave."""
    from app.core import rc3_presence
    from tests.rc4_e1_support import graph, scene_input, shot
    g = graph("S1", [named(MINA, ENTRY), named(JUN, ENTRY), named(SORA, HALL)],
              [shot("SH1", [], in_frame=[*BOTH, {**BOTH[0], "entity_id": SORA}]), shot("SH2", [], in_frame=BOTH)],
              zones=WHERE, openings=[{"opening_id": "front_door", "state": "open"}])
    result = rc3_state_v2.evaluate_episode([scene_input(g, "S1", release="all", with_room=False, with_beats=False)])["scenes"][0]
    script = {"scene_id": "S1", "beats": [{"beat_id": "B1", "kind": "action", "actor_refs": [MINA, JUN, SORA][:actors], "text": "x"},
                                          {"beat_id": "B2", "kind": "action", "actor_refs": [SORA], "text": "y"}]}
    shots = [{"shot_id": s, "primary_beat_ids": ["B1"]} for s in ("SH1", "SH2")]
    found = rc3_presence.check(script, shots, g, result, told_of=told_of)
    assert found["skipped"] is None and ((SORA, "SH2") in {(f["entity"], f["shot"]) for f in found["findings"] if "in_frame" in f["missing"]}) is asked
    assert found.get("unlisted", []) == ([] if asked else [{"shot": "SH2", "entity": SORA}]), "and that is not kept quiet"
    assert rc3_presence.record(found, found, 0, None).get("unlisted", []) == found.get("unlisted", [])


# --- the request ------------------------------------------------------------------------------------------------------------------------


def test_the_schema_grows_by_one_plain_list_at_the_end():
    _t, schema, _v = sp.staging_bundle(True, True, voice=True, world=True, expression=True, constrained_v4=True)
    before = json.dumps(schema)
    more = prompts.with_names(schema)
    assert json.dumps(schema) == before and json.dumps(more).count('"enum"') == before.count('"enum"')
    listed = more["properties"]["scene"]
    assert list(listed["properties"])[-1] == listed["required"][-1] == names.ANSWER
    jsonschema.Draft202012Validator.check_schema(more)
    jsonschema.validate([room("다락", HALL)], listed["properties"][names.ANSWER])


def test_off_everywhere():
    assert getattr(Settings(_env_file=None), SWITCH) is False


async def job(env, monkeypatch, on, *, replies=None, seen="yes"):  # noqa: F811
    """The whole 03 job, with positions in Direction's reply for every shot."""
    from tests import test_rc3_sc2_staging_off_baseline as baseline
    case = {**baseline.CASES[READING], **({"replies": replies} if replies else {})}
    made = baseline.Arranged(env, monkeypatch, case, on=on)
    for shot in made.direction_reply["payload"]["shots"]:
        shot["positions"] = said([person("C_HOST_PRESENT", place="다락", seen=seen)], doors=[("뒷문", "open")])
    result = await made.run()
    assert result["status"] == "completed", result
    return made


@pytest.mark.asyncio
@pytest.mark.parametrize("repair,taken,zone", [("_unasked", False, "Z_FIRST"), ("_right", True, "Z_SECOND")])
async def test_the_links_are_those_of_the_reply_that_was_kept(env, monkeypatch, repair, taken, zone):  # noqa: F811
    from tests import test_rc3_sc2_staging_off_baseline as baseline

    def of(make, z):
        def reply():
            g = make()
            sg._scene(g)["geography"].setdefault("zones", []).extend({"zone_id": k, "description": d} for k, d in (("Z_FIRST", "다락"), ("Z_SECOND", "창고")))
            return {**g, "scene": {**sg._scene(g), names.ANSWER: [room("다락", z)]}}
        return reply
    second = baseline._unasked if repair == "_unasked" else GRAPHS["S03_WARNING"]
    await job(env, monkeypatch, (POSITIONS, SWITCH), replies={"S03_WARNING": [of(baseline._bad_s03, "Z_FIRST"), of(second, "Z_SECOND")]})
    entry = env.runs.doc["sceneGraphs"]["S03_WARNING"]
    assert entry["stateValidation"]["repairs"]["model"]["accepted"] is taken
    assert entry[names.KEY]["rooms"] == {"다락": [zone]}


@pytest.mark.asyncio
async def test_a_fault_in_the_names_never_costs_the_staging(env, monkeypatch):  # noqa: F811
    from app.workers.handlers import rc3_direction_generation as handler
    from tests import test_rc3_sc2_staging_off_baseline as baseline
    checks, arranged = [], baseline.Arranged.run

    async def run(self):
        inner = handler.call_stage

        async def call(recorder, **kwargs):
            if kwargs["stage"] == "rc3_staging":
                checks.append(kwargs["validator"])
            return await inner(recorder, **kwargs)
        monkeypatch.setattr(handler, "call_stage", call)
        return await arranged(self)
    monkeypatch.setattr(baseline.Arranged, "run", run)
    await job(env, monkeypatch, (POSITIONS, SWITCH))
    plain = {"scene": {"scene_id": "S1"}}
    assert checks and checks[0](plain), "the staging itself is checked as before"
    for broken in ([{"name": "다락"}], "x", None, []):
        assert checks[0]({"scene": {"scene_id": "S1", names.ANSWER: broken}}) == checks[0](plain)


@pytest.mark.asyncio
async def test_off_and_without_positions_every_request_is_as_before(env, monkeypatch):  # noqa: F811
    plain = (await requests_of(env, monkeypatch, READING))[0]
    assert (await requests_of(env, monkeypatch, READING, on=(SWITCH,)))[0] == plain, "no positions, no names"
    assert (await job(env, monkeypatch, (POSITIONS,))).hashes() == plain, "the positions alone ask staging nothing"
    assert not [s for s in env.runs.doc["sceneGraphs"].values() if names.KEY in s]


@pytest.mark.asyncio
async def test_on_the_names_are_asked_last_and_the_answer_is_kept_beside_the_scene(env, monkeypatch):  # noqa: F811
    from tests import test_rc3_sc2_staging_off_baseline as baseline
    scenes = baseline.CASES[READING]["scenes"]

    def replies(*answers):
        def of(sid):
            def reply():
                g = GRAPHS[sid]()
                sg._scene(g)["geography"].setdefault("zones", []).append({"zone_id": "Z_ATTIC", "description": "다락"})
                return {**g, "scene": {**sg._scene(g), names.ANSWER: list(answers)}} if answers else g
            return reply
        return {s: [of(s)] * 2 for s in scenes if s in GRAPHS}
    plain = await job(env, monkeypatch, (POSITIONS,), replies=replies())
    without = copy.deepcopy(env.runs.doc["sceneGraphs"])
    asked = await job(env, monkeypatch, (POSITIONS, SWITCH), replies=replies(room("다락", "Z_ATTIC"), room("부엌", "Z_ATTIC")))
    assert len(asked.sent) == len(plain.sent) > 0
    for sent, was in zip(asked.sent, plain.sent, strict=True):
        assert sent["system"] == was["system"] + "\n\n" + prompts.RC4_POSITION_NAMES_TEXT
        user, before = json.loads(sent["user"]), json.loads(was["user"])
        assert user.pop(names.FIELD) == {"rooms": ["다락"], "doors": ["뒷문"]}
        if "previous_reply" in user:
            assert user["previous_reply"]["scene"].pop(names.ANSWER)[0]["name"] == "다락", "a repair is shown its reply as it was asked for"
        assert user == before and sent["schema"] == prompts.with_names(was["schema"])
    kept = env.runs.doc["sceneGraphs"]
    for sid, entry in kept.items():
        assert set(entry.pop(names.KEY)["rooms"]) == {"다락"}, "and nothing that was not asked"
        assert names.ANSWER not in json.dumps(entry["graph"])
    assert kept == without, "the scene is the one it always was"


@pytest.mark.asyncio
@pytest.mark.parametrize("on,seen,told", [((POSITIONS,), "no", False), ((POSITIONS, SWITCH), "yes", False), ((POSITIONS, SWITCH), "no", True)])
async def test_staging_is_handed_who_is_unseen_only_with_the_switch(env, monkeypatch, on, seen, told):  # noqa: F811
    from app.workers.handlers import rc3_direction_generation as handler
    given, real = [], handler.rc3_staging.stage_scenes

    async def stage(*a, **k):
        given.append(k)
        return await real(*a, **k)
    monkeypatch.setattr(handler.rc3_staging, "stage_scenes", stage)
    await job(env, monkeypatch, on, seen=seen)
    assert len(given) == 1 and ("unseen" in given[0]) is told and ("told_of" in given[0]) is (SWITCH in on)
    if told:
        assert set().union(*given[0]["unseen"].values()) == {"C_HOST_PRESENT"}
