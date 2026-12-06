"""PV12b-F1 / F2 / F3 on the v4 staging chain: ``V4Staging.boundary`` (set by the direction job with ``refine``, i.e.
``rc3_step3_planning_enabled``, the v4 path and Step 3 planning that sends something) and ``V4Staging.items`` (the
run's StoryPack entity IDs).

With it, each scene with an inherited state inherits ``rc3_state_v2.boundary_state(previous, mark, people)`` (``mark``:
the place the chain's verified state describes, this scene's place, its cast, the items), for its request and both its
evaluations; a scene where that changes the state stores ``stateBoundary`` (the mark and what was done). A scene where
it changes nothing, and every scene without ``boundary`` (the default), is built, evaluated and stored as before.

PV-12b's shape (hand-written replies; the chain, the calibration wrapper and the engine are real): S01 at home, A holds
a cloth (acting colour) and the ring (a script item), a table with a bowl on it, C holds the sword; S02 in the forest
(another place, continuous time: release ``positions``); S03 at home again, the same person staged as B. Offline, $0."""

from __future__ import annotations

import copy
import json

import pytest

from app.core import rc3_continuity_calibration as cal
from app.core import rc3_scene_graph as sg
from app.core import rc3_staging
from tests import rc4_e1_support as s
from tests.rc4_e1_support import char, graph, shot

ROOMS = s.load("bible_rooms.json")
HOME, FOREST = "L_HOST_STUDIO_APARTMENT", "L_FOREST_CLEARING"
A, B, C = "C_HOST_SIGHTED", "C_HOST_BLIND", "C_GUEST_PRESENT"
PEOPLE = {A: "chr_host#age:adult", B: "chr_host#age:adult"}
RING, SWORD, CLOTH, TABLE, BOWL = "I_RING", "I_SWORD", "cloth", "table", "bowl"
ITEMS = frozenset({A, B, C, RING, SWORD})
ON = {"boundary": True, "items": ITEMS}


def scene(scene_id, place, time_context, actors, ref):
    return {"scene_id": scene_id, "location_ref": place, "time_context": time_context,
            "beats": [{"beat_id": f"{scene_id}_B1", "kind": "action", "actor_refs": list(actors), "text": "x",
                       "source_refs": [ref]}]}


S01 = scene("S01", HOME, "아침", [A, C], "P0001")
S02 = scene("S02", FOREST, "오후", [A, C], "P0010")  # continuous time, another place: release "positions"
S03 = scene("S03", HOME, "그날 밤", [B, C], "P0020")  # a time skip back home: release "positions"


def p(pid, holder=None, carry=None, zone=None, contained_in=None, description=""):
    return {"prop_id": pid, "description": description or f"the {pid}", "holder": holder, "carry": carry,
            "zone": zone, "condition": "", "contained_in": contained_in}


def reply_s01():
    return graph("S01", [char(A, "z_door"), char(C, "z_bed")], [shot("S01_SH1", kind="scene_change")],
                 props=[p(CLOTH, A, "hand"), p(RING, A, "worn"), p(SWORD, C, "hand"), p(TABLE, zone="z_bed"),
                        p(BOWL, contained_in=TABLE)])


def reply_s02():
    return graph("S02", [char(A, "clearing"), char(C, "clearing")], [shot("S02_SH1", kind="scene_change")],
                 props=[p(RING, A, "worn"), p(SWORD, C, "hand")], zones={"clearing": "a clearing by a stream"})


def reply_s03(props=None):
    return graph("S03", [char(B, "z_door"), char(A, None, present=False), char(C, "z_bed")],
                 [shot("S03_SH1", kind="scene_change")],
                 props=[p(RING, B, "worn"), p(SWORD, C, "hand"), p(TABLE, zone="z_bed"), p(CLOTH, zone="z_desk")]
                 if props is None else props)


class Calls:
    def __init__(self, replies, fail=()):
        self.replies, self.made, self.fail = replies, [], set(fail)

    async def __call__(self, payload, scene_id, attempt):
        self.made.append((scene_id, attempt, copy.deepcopy(payload)))
        if scene_id in self.fail:
            raise RuntimeError("the provider failed")
        return copy.deepcopy(self.replies[scene_id][min(attempt, len(self.replies[scene_id])) - 1])


async def stage(scenes=(S01, S02, S03), replies=None, fail=(), timelines=None, **v4):
    replies = replies or {"S01": [reply_s01()], "S02": [reply_s02()], "S03": [reply_s03()]}
    direction = {"shots": [{**x, "scene_id": sc["scene_id"]} for sc in scenes
                           for x in sg._scene(replies[sc["scene_id"]][0])["shots"]]}
    calls = Calls(replies, fail)
    out = await rc3_staging.stage_scenes(
        script={"scenes": list(scenes)}, direction=direction, assets=[], paragraphs=[], call_pass=calls,
        with_time=True, timelines=timelines, v4=rc3_staging.V4Staging(rooms=ROOMS, **v4))
    return out, calls


def first(calls, scene_id):
    return next(pl for sid, attempt, pl in calls.made if sid == scene_id and attempt == 1)


def codes(out, scene_id):
    return [(v["code"], v["level"]) for v in out[scene_id]["violations"]]


def props(initial_state):
    """The prop objects of a request's ``initial_state`` (an opening is an object with a ``state``)."""
    return [o for o in initial_state["objects"] if "state" not in o]


def attempts(calls):
    return [m[:2] for m in calls.made]


# --- off: exactly today ------------------------------------------------------------------------------------------------


def test_v4_staging_has_no_boundary_by_default():
    v4 = rc3_staging.V4Staging()
    assert v4.boundary is False and v4.items == frozenset()


@pytest.mark.asyncio
async def test_without_boundary_the_kitchen_is_expected_in_the_forest():
    out, calls = await stage(people=dict(PEOPLE))
    s02 = first(calls, "S02")["initial_state"]
    assert sorted(o["object_id"] for o in props(s02)) == sorted([BOWL, CLOTH, RING, SWORD, TABLE])
    assert sorted(set(c for c, _ in codes(out, "S02"))) == ["CT25", "ENTRY_DEPARTURE"]
    assert ("S02", 2) in attempts(calls) and ("S03", 2) in attempts(calls)
    assert not any("stateBoundary" in r for r in out.values())


# --- on ---------------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_with_boundary_the_forest_gets_only_what_travels_and_wants_no_repair():
    out, calls = await stage(people=dict(PEOPLE), **ON)
    assert attempts(calls) == [("S01", 1), ("S02", 1), ("S03", 1)]
    s02 = first(calls, "S02")["initial_state"]
    assert s02["release"] == "positions"
    assert [o["object_id"] for o in props(s02)] == [RING, SWORD]
    host = next(c for c in s02["characters"] if c["entity_id"] == A)
    assert [x["prop_id"] for x in host["carrying"]] == [RING]  # the cloth was put down at home
    assert out["S02"]["violations"] == []
    assert out["S02"]["stateBoundary"] == {
        "from": HOME, "to": FOREST, "cast": [A, C], "items": sorted(ITEMS),
        "left": [BOWL, CLOTH, TABLE], "released": [CLOTH], "renamed": {}, "known": []}
    exit2 = out["S02"]["stateValidation"]["effectiveExit"]
    assert sorted(exit2["props"]) == [RING, SWORD] and sorted(exit2["elsewhere"][HOME]) == [BOWL, CLOTH, TABLE]


@pytest.mark.asyncio
async def test_with_boundary_the_return_knows_home_and_the_person_follows_her_new_id():
    out, calls = await stage(people=dict(PEOPLE), **ON)
    s03 = first(calls, "S03")["initial_state"]
    assert [c["entity_id"] for c in s03["characters"]] == sorted([B, C])  # A is no longer present
    blind = next(c for c in s03["characters"] if c["entity_id"] == B)
    assert [x["prop_id"] for x in blind["carrying"]] == [RING]
    assert [o["object_id"] for o in props(s03) if "holder" in o] == [RING, SWORD]
    assert [o for o in props(s03) if "holder" not in o] == [
        {"object_id": BOWL, "description": "the bowl"}, {"object_id": CLOTH, "description": "the cloth"},
        {"object_id": TABLE, "description": "the table"}]
    assert out["S03"]["violations"] == []
    assert out["S03"]["stateBoundary"] == {
        "from": FOREST, "to": HOME, "cast": [B, C], "items": sorted(ITEMS),
        "left": [], "released": [], "renamed": {A: B}, "known": [BOWL, CLOTH, TABLE]}
    exit3 = out["S03"]["stateValidation"]["effectiveExit"]
    assert exit3["characters"][A]["present"] is False and exit3["characters"][B]["present"] is True
    assert exit3["props"][RING]["holder"] == B
    assert sorted(exit3["knownHere"]) == [BOWL]  # the bowl was not staged: still known at home, never demanded
    assert "elsewhere" not in exit3


@pytest.mark.asyncio
async def test_with_boundary_every_evaluation_inherits_the_crossed_state(monkeypatch):
    got = []
    real = cal.enforce

    def spy(evaluate, scene_input, inherited, **kw):
        got.append((scene_input["sceneId"], copy.deepcopy(inherited)))
        return real(evaluate, scene_input, inherited, **kw)

    monkeypatch.setattr(cal, "enforce", spy)
    bad = reply_s03([p(SWORD, C, "hand"), p(TABLE, zone="z_bed")])  # the ring vanishes from B: still found
    out, calls = await stage(people=dict(PEOPLE), replies={"S01": [reply_s01()], "S02": [reply_s02()],
                                                           "S03": [bad, bad]}, **ON)
    assert attempts(calls) == [("S01", 1), ("S02", 1), ("S03", 1), ("S03", 2)]
    assert [sid for sid, _ in got] == ["S01", "S02", "S03", "S03"]
    s03_first, s03_repair = got[2][1], got[3][1]
    assert s03_first == s03_repair
    assert s03_first["characters"][B]["present"] is True and s03_first["props"][RING]["holder"] == B
    assert sorted(s03_first["knownHere"]) == [BOWL, CLOTH, TABLE]
    assert ("CT25", "error") in codes(out, "S03")
    repair = next(pl for sid, attempt, pl in calls.made if sid == "S03" and attempt == 2)
    assert repair["initial_state"] == first(calls, "S03")["initial_state"]


# --- nothing applies: byte for byte -------------------------------------------------------------------------------------


def _same_place(sc):
    return {**sc, "location_ref": HOME}


@pytest.mark.asyncio
@pytest.mark.parametrize("people", [None, dict(PEOPLE)], ids=["no_map", "map"])
async def test_same_place_with_no_change_of_id_is_byte_for_byte_today(people):
    scenes = (S01, _same_place(S02), _same_place({**S03, "beats": S02["beats"]}))
    replies = {"S01": [reply_s01()], "S02": [reply_s02()], "S03": [reply_s03()]}
    off_out, off_calls = await stage(scenes, copy.deepcopy(replies), people=people)
    on_out, on_calls = await stage(scenes, copy.deepcopy(replies), people=people, **ON)
    assert json.dumps(on_calls.made, sort_keys=True) == json.dumps(off_calls.made, sort_keys=True)
    assert json.dumps(on_out, sort_keys=True) == json.dumps(off_out, sort_keys=True)


@pytest.mark.asyncio
async def test_a_place_change_with_nothing_to_leave_is_byte_for_byte_today():
    bare = graph("S01", [char(A, "z_door"), char(C, "z_bed")], [shot("S01_SH1", kind="scene_change")],
                 props=[p(RING, A, "worn"), p(SWORD, C, "hand")])
    replies = {"S01": [bare], "S02": [reply_s02()]}
    off_out, off_calls = await stage((S01, S02), copy.deepcopy(replies), people=dict(PEOPLE))
    on_out, on_calls = await stage((S01, S02), copy.deepcopy(replies), people=dict(PEOPLE), **ON)
    assert json.dumps(on_calls.made, sort_keys=True) == json.dumps(off_calls.made, sort_keys=True)
    assert json.dumps(on_out, sort_keys=True) == json.dumps(off_out, sort_keys=True)


# --- the place the chain's state describes ------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_failed_call_does_not_move_the_chains_place():
    out, calls = await stage(people=dict(PEOPLE), fail={"S02"}, **ON)
    assert out["S02"]["error"] and "stateBoundary" not in out["S02"]
    # S03 inherits S01's verified exit (Q9), which is at home: no place change, only the person's new ID.
    assert out["S03"]["stateBoundary"]["from"] == HOME and out["S03"]["stateBoundary"]["to"] == HOME
    assert out["S03"]["stateBoundary"]["renamed"] == {A: B} and out["S03"]["stateBoundary"]["left"] == []
    s03 = first(calls, "S03")["initial_state"]
    assert {TABLE, BOWL, CLOTH} <= {o["object_id"] for o in props(s03)}  # still at home, as today


@pytest.mark.asyncio
async def test_each_timeline_keeps_its_own_place():
    timelines = {"S01": {"timeline": "main"}, "S02": {"timeline": "dream"}, "S03": {"timeline": "main"}}
    out, calls = await stage(people=dict(PEOPLE), timelines=timelines, **ON)
    assert "stateBoundary" not in out["S02"]  # a dream block starts on nothing
    mark = out["S03"]["stateBoundary"]
    assert (mark["from"], mark["to"], mark["left"], mark["renamed"]) == (HOME, HOME, [], {A: B})


@pytest.mark.asyncio
async def test_the_first_scene_has_no_mark():
    out, _ = await stage(people=dict(PEOPLE), **ON)
    assert "stateBoundary" not in out["S01"]


# --- the StoryPack's items ---------------------------------------------------------------------------------------------


def test_story_entities_are_every_entity_id_of_the_story_pack():
    pack = {"entities": [{"entity_id": "I_SWORD", "source_refs": ["P1"]}, {"entity_id": "C_A"}, {"entity_id": 3},
                         "x", {"display_name": "no id"}]}
    assert rc3_staging.story_entities(pack) == frozenset({"I_SWORD", "C_A"})
    assert rc3_staging.story_entities(None) == frozenset() == rc3_staging.story_entities({"entities": None})


# --- CD-99 M-2: the script's known IDs in the mark --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_marks_items_add_every_id_the_beats_shots_and_assets_name():
    s01 = {**S01, "beats": [{**S01["beats"][0], "actor_refs": [A, C, "I_LAMP"]}]}
    replies = {"S01": [reply_s01()], "S02": [reply_s02()]}
    direction_extra = {"S02": ["ITEM:I_KEY", "CHAR:" + C]}

    async def staged():
        direction = {"shots": [{**x, "scene_id": sc["scene_id"],
                                "asset_ids": direction_extra.get(sc["scene_id"], [])} for sc in (s01, S02)
                               for x in sg._scene(replies[sc["scene_id"]][0])["shots"]]}
        return await rc3_staging.stage_scenes(
            script={"scenes": [s01, S02]}, direction=direction,
            assets=[{"asset_id": "ITEM:I_MAP", "kind": "item", "entity_ref": "I_MAP", "state_ref": "I_MAP_TORN"},
                    {"asset_id": "ITEM:I_CUP", "kind": "item", "entity_ref": "I_CUP"}],  # no state_ref: not an ID
            paragraphs=[], call_pass=Calls(copy.deepcopy(replies)), with_time=True,
            v4=rc3_staging.V4Staging(rooms=ROOMS, people=dict(PEOPLE), **ON))

    out = await staged()
    assert out["S02"]["stateBoundary"]["items"] == sorted(
        {*ITEMS, "I_LAMP", "I_KEY", "I_MAP", "I_MAP_TORN", "I_CUP"})


@pytest.mark.asyncio
@pytest.mark.parametrize("v4", [None, {}, {"boundary": True, "items": frozenset()}, ON])
async def test_a_non_text_state_ref_in_the_assets_never_breaks_staging(v4):
    """CD-99 N-1 (spot-check probe): the script-ID set is built only on the boundary path with items, and skips a
    non-text entry: an asset whose state_ref is a list (malformed data), with a scene that has no shots, neither raises
    on any path (base did not raise) nor reaches the mark's items."""
    s01 = S01
    replies = {"S01": [reply_s01()], "S02": [reply_s02()]}
    direction = {"shots": [{**x, "scene_id": sc["scene_id"]} for sc in (s01, S02)
                           for x in sg._scene(replies[sc["scene_id"]][0])["shots"]]}
    out = await rc3_staging.stage_scenes(
        script={"scenes": [s01, S02, {"scene_id": "S09", "beats": []}]}, direction=direction,
        assets=[{"asset_id": "ITEM:I_MAP", "kind": "item", "entity_ref": "I_MAP", "state_ref": ["odd"]}],
        paragraphs=[], call_pass=Calls(copy.deepcopy(replies)), with_time=True,
        v4=None if v4 is None else rc3_staging.V4Staging(rooms=ROOMS, people=dict(PEOPLE), **v4))
    assert set(out) == {"S01", "S02"}
    mark = out["S02"].get("stateBoundary")
    if v4 == ON:
        assert mark["items"] == sorted({*ITEMS, "I_MAP"})
    else:
        assert mark is None or mark["items"] == []


@pytest.mark.asyncio
async def test_without_story_pack_entities_nothing_is_released_whatever_the_script_names():
    out, calls = await stage(people=dict(PEOPLE), boundary=True, items=frozenset())
    mark = out["S02"]["stateBoundary"]
    assert mark["items"] == [] and mark["released"] == []
    host = next(c for c in first(calls, "S02")["initial_state"]["characters"] if c["entity_id"] == A)
    assert [x["prop_id"] for x in host["carrying"]] == sorted([CLOTH, RING])  # the cloth is still carried


# --- CD-99 L-3: the place is the last evaluated scene's, the release the last staged scene's --------------------------


@pytest.mark.asyncio
async def test_a_continuous_scene_after_a_failed_one_at_a_new_place_leaves_the_old_places_props():
    """Home, then the forest (the call fails: the state is still home's, Q9), then the forest again in continuous time.
    The third scene's release is ``none`` (from the failed scene, as today), and its state crosses home -> forest: the
    home props are left. An intended exception to "a release-none scene is byte for byte today's" (design note)."""
    s04 = scene("S04", FOREST, "직후", [A, C], "P0030")
    s04_reply = graph("S04", [char(A, "clearing"), char(C, "clearing")], [shot("S04_SH1", kind="continuous")],
                      props=[p(RING, A, "worn"), p(SWORD, C, "hand")], zones={"clearing": "a clearing by a stream"})
    replies = {"S01": [reply_s01()], "S02": [reply_s02()], "S04": [s04_reply]}
    on_out, on_calls = await stage((S01, S02, s04), copy.deepcopy(replies), fail={"S02"}, people=dict(PEOPLE), **ON)
    off_out, off_calls = await stage((S01, S02, s04), copy.deepcopy(replies), fail={"S02"}, people=dict(PEOPLE))
    on_s04, off_s04 = first(on_calls, "S04")["initial_state"], first(off_calls, "S04")["initial_state"]
    assert on_s04["release"] == off_s04["release"] == "none"
    assert [o["object_id"] for o in props(on_s04)] == [RING, SWORD]
    assert {BOWL, CLOTH, TABLE} <= {o["object_id"] for o in props(off_s04)}
    mark = on_out["S04"]["stateBoundary"]
    assert (mark["from"], mark["to"], mark["released"]) == (HOME, FOREST, [CLOTH])
    assert len([v for v in on_out["S04"]["violations"] if v["level"] == "error"]) < \
        len([v for v in off_out["S04"]["violations"] if v["level"] == "error"])


# --- CD-99 L-4: a scene with no place leaves the chain's place unknown (fail closed) ----------------------------------


@pytest.mark.asyncio
async def test_after_a_scene_with_no_place_the_next_place_change_is_not_known_and_nothing_is_left():
    nowhere = {**S02, "location_ref": None, "time_context": "아침"}
    s04 = scene("S04", FOREST, "오후", [A, C], "P0030")
    s04_reply = graph("S04", [char(A, "clearing"), char(C, "clearing")], [shot("S04_SH1", kind="scene_change")],
                      props=[p(RING, A, "worn"), p(SWORD, C, "hand")], zones={"clearing": "a clearing by a stream"})
    same = graph("S02", [char(A, "z_door"), char(C, "z_bed")], [shot("S02_SH1", kind="scene_change")],
                 props=[p(CLOTH, A, "hand"), p(RING, A, "worn"), p(SWORD, C, "hand"), p(TABLE, zone="z_bed"),
                        p(BOWL, contained_in=TABLE)])
    replies = {"S01": [reply_s01()], "S02": [same], "S04": [s04_reply, s04_reply]}
    out, calls = await stage((S01, nowhere, s04), replies, people=dict(PEOPLE), **ON)
    assert "stateBoundary" not in out["S02"] and "stateBoundary" not in out["S04"]
    assert {BOWL, CLOTH, TABLE} <= {o["object_id"] for o in props(first(calls, "S04")["initial_state"])}
