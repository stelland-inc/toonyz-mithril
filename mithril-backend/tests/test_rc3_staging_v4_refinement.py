"""PV12-F2b on the v4 staging chain: ``V4Staging.refine`` (set by the direction job only with
``rc3_step3_planning_enabled``, the v4 path and Step 3 planning that sends something).

With it, a scene whose cast holds an inherited physical or permanent condition is sent ``inherited_conditions`` (each
person's IDs and those conditions with their exact text, PV12-F2's map grouping a person's IDs), both its evaluations
get ``refinements=`` the paragraphs of the scene the StoryPack records for each listed ID (``V4Staging.mentions``), and
its record carries ``stateRefinements: {"mentions": ...}``. A scene with nothing to show is built,
evaluated and stored exactly as without it. Without ``refine`` (the default) nothing changes anywhere.

PV-12's shape: A is hurt by a detail-less ``injure`` in S02 (``"injured"``); in S03 the same person is staged as B, with
the bandages S03's own paragraph gives. Every staging reply here is hand-written; the chain, the calibration wrapper and
the engine are real. Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_continuity_calibration as cal
from app.core import rc3_scene_graph as sg
from app.core import rc3_staging
from app.core import rc3_state_review as rs
from tests import rc4_e1_support as s
from tests.rc4_e1_support import VISITOR, char, ev, graph, shot

ROOMS = s.load("bible_rooms.json")
PLACE = "L_HOST_STUDIO_APARTMENT"
A, B = "C_HOST_SIGHTED", "C_HOST_BLIND"
PEOPLE = {A: "chr_host#age:adult", B: "chr_host#age:adult"}
BANDAGES = "white bandages wrapped around both eyes"
INJURED = "injured"
FIELD = "inherited_conditions"


def part(text, refines=None, refs=()):
    return {"text": text, "kind": "physical", "until": None, "refines": refines, "source_refs": list(refs)}


def scene(scene_id, time_context, ref, actors):
    return {"scene_id": scene_id, "location_ref": PLACE, "time_context": time_context,
            "beats": [{"beat_id": f"{scene_id}_B1", "kind": "action", "actor_refs": list(actors), "text": "x",
                       "source_refs": [ref]}]}


S02 = scene("S02", "아침", "P0010", [A])
S03 = scene("S03", "그날 밤", "P0020", [B])  # a time skip: release "positions", as PV-12's S03_AFTERMATH
S03_ONE = scene("S03", "그날 밤", "P0020", [A])
# The StoryPack's record of which paragraphs mention each ID (F2bR-2); P0099 is in no scene here.
MENTIONS = {A: ["P0010", "P0020", "P0099"], B: ["P0020"], VISITOR: ["P0010"]}
ON = {"refine": True, "mentions": MENTIONS}
SHOWN_MENTIONS = {A: ["P0020"], B: ["P0020"]}  # restricted to this scene's beats, for the listed IDs


def reply_s02():
    return graph("S02", [char(A, "z_door"), char(VISITOR, "z_door")],
                 [shot("S02_SH1", kind="scene_change"), shot("S02_SH2", [ev("injure", A, target=A, refs=["P0010"])])])


def reply_s03(b_parts=None):
    """The contract reply (hand-written): B keeps the inherited part and refines it with the bandages, cited from P0020."""
    b_parts = [part(INJURED), part(BANDAGES, INJURED, ["P0020"])] if b_parts is None else b_parts
    return graph("S03", [char(B, "z_door", conditions=b_parts), char(A, None, present=False, conditions=[part(INJURED)]),
                         char(VISITOR, "z_door")], [shot("S03_SH1", kind="scene_change")])


def invented_s03():
    """Hand-written: a condition S03's source does not give, cited from another scene's paragraph."""
    return reply_s03([part(INJURED), part("a broken left arm", INJURED, ["P0010"])])


def reply_s03_one():
    return graph("S03", [char(A, "z_door", conditions=[part(INJURED), part(BANDAGES, INJURED, ["P0020"])]),
                         char(VISITOR, "z_door")], [shot("S03_SH1", kind="scene_change")])


class Calls:
    def __init__(self, replies):
        self.replies, self.made = replies, []

    async def __call__(self, payload, scene_id, attempt):
        self.made.append((scene_id, attempt, copy.deepcopy(payload)))
        return copy.deepcopy(self.replies[scene_id][min(attempt, len(self.replies[scene_id])) - 1])


async def stage(s03=reply_s03, script_s03=S03, **v4):
    pairs = [(S02, reply_s02()), (script_s03, s03())]
    direction = {"shots": [{**x, "scene_id": sc["scene_id"]} for sc, g in pairs for x in sg._scene(g)["shots"]]}
    calls = Calls({"S02": [reply_s02()], "S03": [s03(), s03()]})
    out = await rc3_staging.stage_scenes(
        script={"scenes": [S02, script_s03]}, direction=direction, assets=[], paragraphs=[], call_pass=calls,
        with_time=True, v4=rc3_staging.V4Staging(rooms=ROOMS, **v4))
    return out, calls


@pytest.fixture
def seen(monkeypatch):
    """The keywords of every evaluation the chain makes."""
    got = []
    real = cal.enforce

    def spy(evaluate, scene_input, inherited, **kw):
        got.append((scene_input["sceneId"], kw.get("refinements", "absent")))
        return real(evaluate, scene_input, inherited, **kw)

    monkeypatch.setattr(cal, "enforce", spy)
    return got


def payloads(calls, scene_id):
    return [p for sid, _, p in calls.made if sid == scene_id]


# --- off: exactly today -----------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_without_refine_nothing_is_sent_or_stored_and_s03_is_repaired(seen):
    out, calls = await stage(people=dict(PEOPLE))
    assert [m[:2] for m in calls.made] == [("S02", 1), ("S03", 1), ("S03", 2)]
    assert not any(FIELD in p for _, _, p in calls.made)
    assert not any("stateRefinements" in r for r in out.values())
    assert all(kw == "absent" for _, kw in seen)
    assert [v["code"] for v in calls.made[2][2]["violations"]] == ["PHYSICAL_WITHOUT_EVIDENCE"]


def test_v4_staging_does_not_refine_by_default():
    assert rc3_staging.V4Staging().refine is False


# --- on -----------------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_with_refine_s03_is_shown_the_persons_inherited_condition_and_needs_no_repair(seen):
    out, calls = await stage(people=dict(PEOPLE), **ON)
    assert [m[:2] for m in calls.made] == [("S02", 1), ("S03", 1)]
    [s02], [s03] = payloads(calls, "S02"), payloads(calls, "S03")
    assert FIELD not in s02  # S02 opens the chain: nothing inherited, nothing shown
    assert s03[FIELD] == [{"ids": sorted([A, B]), "conditions": [{"text": INJURED, "kind": "physical", "until": None}]}]
    assert list(s03)[-1] == FIELD  # the last field
    assert seen == [("S02", "absent"), ("S03", SHOWN_MENTIONS)]
    record = out["S03"]
    assert [(v["level"], v["code"]) for v in record["violations"]] == [("warning", "CONDITION_REFINED")]
    assert record["stateValidation"]["status"] == "accepted"
    assert record["stateValidation"]["repairs"]["model"]["attempted"] is False
    assert record["stateRefinements"] == {"mentions": SHOWN_MENTIONS} and "stateRefinements" not in out["S02"]
    texts = [p["text"] for p in record["stateValidation"]["effectiveExit"]["characters"][B]["conditions"]]
    assert texts == [INJURED, BANDAGES]


@pytest.mark.asyncio
async def test_with_refine_one_id_is_shown_its_own_condition():
    out, calls = await stage(s03=reply_s03_one, script_s03=S03_ONE, **ON)
    [s03] = payloads(calls, "S03")
    assert s03[FIELD] == [{"ids": [A], "conditions": [{"text": INJURED, "kind": "physical", "until": None}]}]
    assert [v["code"] for v in out["S03"]["violations"]] == ["CONDITION_REFINED"] and len(calls.made) == 2
    assert out["S03"]["stateRefinements"] == {"mentions": {A: ["P0020"]}}


@pytest.mark.asyncio
async def test_with_refine_an_invented_condition_is_repaired_and_the_repair_is_shown_the_field_too(seen):
    out, calls = await stage(s03=invented_s03, people=dict(PEOPLE), **ON)
    assert [m[:2] for m in calls.made] == [("S02", 1), ("S03", 1), ("S03", 2)]
    first, repair = payloads(calls, "S03")
    assert repair[FIELD] == first[FIELD]
    assert repair["violations"] == [{"level": "error", "code": "PHYSICAL_WITHOUT_EVIDENCE", "shot_id": None,
                                     "message": f"{B} is staged 'a broken left arm' (physical) with no evidence"}]
    assert seen == [("S02", "absent"), ("S03", SHOWN_MENTIONS), ("S03", SHOWN_MENTIONS)]  # the verified repair is evaluated with it too


@pytest.mark.asyncio
async def test_with_refine_but_no_map_the_other_ids_condition_is_not_shown_and_s03_is_as_today(seen):
    """B's own state holds nothing and nothing links it to A: nothing to show, so S03 is exactly what it is without
    ``refine``."""
    out, calls = await stage(**ON)
    today, today_calls = await stage()
    assert out == today and calls.made == today_calls.made
    assert all(kw == "absent" for _, kw in seen)


@pytest.mark.asyncio
async def test_with_refine_but_no_storypack_mention_the_refinement_is_repaired():
    """F2bR-2: the StoryPack does not record B in S03's paragraph: the refinement is refused (fail closed)."""
    out, calls = await stage(people=dict(PEOPLE), refine=True, mentions={A: ["P0010"]})
    assert [m[:2] for m in calls.made] == [("S02", 1), ("S03", 1), ("S03", 2)]
    assert [v["code"] for v in calls.made[2][2]["violations"]] == ["PHYSICAL_WITHOUT_EVIDENCE"]
    assert out["S03"]["stateRefinements"] == {"mentions": {A: [], B: []}}


def test_paragraph_mentions_reads_the_storypack_entities_only():
    pack = {"entities": [{"entity_id": A, "source_refs": ["P0001", 7, "P0002"]}, {"entity_id": B},
                         {"entity_id": 3, "source_refs": ["P0003"]}, "x", {"entity_id": VISITOR, "source_refs": "P1"}],
            "events": [{"event_id": "E1", "source_refs": ["P0009"]}]}
    assert rc3_staging.paragraph_mentions(pack) == {A: ["P0001", "P0002"]}
    assert rc3_staging.paragraph_mentions(None) == {} == rc3_staging.paragraph_mentions({})


def test_v4_staging_has_no_mentions_by_default():
    assert rc3_staging.V4Staging().mentions is None


@pytest.mark.asyncio
async def test_a_scene_with_nothing_to_show_is_exactly_as_without_refine():
    out, calls = await stage(people=dict(PEOPLE), **ON)
    today, today_calls = await stage(people=dict(PEOPLE))
    assert out["S02"] == today["S02"] and payloads(calls, "S02") == payloads(today_calls, "S02")


@pytest.mark.asyncio
async def test_a_chain_staged_with_refinements_replays_clean_and_without_the_key_it_is_a_mismatch():
    out, _ = await stage(people=dict(PEOPLE), **ON)
    script = {"scenes": [S02, S03]}
    assert rs.self_check(out, rs.state_chain(script, out), rs.script_beats(script)) == []
    out["S03"].pop("stateRefinements")
    assert rs.self_check(out, rs.state_chain(script, out), rs.script_beats(script)) == ["S03"]
