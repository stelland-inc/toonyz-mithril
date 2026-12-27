"""What is already so in a shot's first picture (``rc3_staging_first_picture_enabled``; spatial ownership, stage 2):
somebody standing in a doorway, and what has happened before the picture is taken. Invented scenes. The off side is
``tests/test_rc3_sc2_staging_off_baseline.py``. Offline and $0."""

from __future__ import annotations

import copy
import json

import pytest

from app.config import Settings
from app.core import rc3_first_picture as fp
from app.core import rc3_presence
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from app.core import rc4_intent_mismatch as im
from app.prompts import rc3_first_picture_blocks as blocks
from app.prompts import rc3_staging as sp
from app.prompts import rc3_step3_planning as planning
from app.workers.handlers import rc3_direction_generation as handler
from tests import test_rc3_sc2_staging_off_baseline as baseline
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, scene_input, shot
from tests.test_rc3_direction_handler import env  # noqa: F401 - env is a fixture
from tests.test_rc3_sc2_staging_off_baseline import requests_of
from tests.test_rc4_intent_mismatch import scene as told_scene
from tests.test_rc4_shot_agreement import JUN, KO, MINA

SWITCH = "rc3_staging_first_picture_enabled"
IN, OUT, BED, DOOR = "z_in", "z_out", "z_bed", "door"
ZONES = {IN: "By the door, inside", OUT: "The corridor outside", BED: "The bed"}


@pytest.fixture(autouse=True)
def readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()


def staged(shots, *, door="open", people=None):
    g = graph("S1", people or [char(HOST, IN), char(VISITOR, OUT)], shots, zones=ZONES,
              openings=[{"opening_id": DOOR, "state": door}])
    g["scene"]["geography"]["openings"] = [{"opening_id": DOOR, "description": "Front door", "between": [IN, OUT]}]
    return g


def walked(g, inherited=None, release="all", settle=True):
    g = fp.settled(g) if settle else g
    return v2.evaluate_scene(scene_input(g, "S1", release=release, with_room=False, with_beats=False), inherited), g


def stands(state, who=HOST):
    c = state["characters"][who]
    return c["zone"], c.get("doorway")


def rules(result):
    return [(f["rule"], f["level"], f["shot"]) for f in result["findings"]]


def in_the_doorway(**kw):
    return {**char(HOST, IN, **kw), "doorway": DOOR}


# --- the engine: a doorway -------------------------------------------------------------------------------------------------


def test_somebody_in_a_doorway_keeps_their_side_until_they_go():
    result, _ = walked(staged([shot("A"), shot("B", [ev("turn", HOST, target=VISITOR)]), shot("C", [ev("move", HOST, to=BED)]), shot("D")],
                              people=[in_the_doorway(), char(VISITOR, OUT)]))
    assert [stands(s) for s in result["states"]] == [(IN, DOOR), (IN, DOOR), (IN, DOOR), (BED, None)]
    assert result["status"] == "accepted" and not rules(result)


@pytest.mark.parametrize("event", [ev("move", HOST, to=IN), ev("cross", HOST, target=DOOR, to=OUT), ev("exit", HOST), ev("close", VISITOR, target=DOOR)])
def test_what_ends_a_doorway(event):
    result, _ = walked(staged([shot("A", [event]), shot("B")], people=[in_the_doorway(), char(VISITOR, OUT)]))
    assert stands(result["states"][0]) == (IN, DOOR) and stands(result["states"][1])[1] is None


def test_a_move_to_the_opening_is_a_step_onto_its_threshold():
    result, _ = walked(staged([shot("A", [ev("move", HOST, target=DOOR, to=IN)]), shot("B")]))
    assert [stands(s) for s in result["states"]] == [(IN, None), (IN, DOOR)] and not rules(result)
    after = walked(staged([shot("A"), shot("B", [ev("move", HOST, target=DOOR, to=IN, timing="before")])]))[0]
    assert stands(after["states"][1]) == (IN, DOOR)


@pytest.mark.parametrize("door,person", [("closed", in_the_doorway()), ("open", {**char(HOST, BED), "doorway": DOOR}),
                                         ("open", {**char(HOST, IN), "doorway": "no_such_door"})])
def test_a_doorway_nobody_can_stand_in_is_left_out_and_recorded_but_holds_nothing_back(door, person):
    result, _ = walked(staged([shot("A")], door=door, people=[person, char(VISITOR, OUT)]))
    assert stands(result["states"][0]) == (person["zone"], None)
    assert rules(result) == [("DOORWAY_NOT_POSSIBLE", "record", "A")] and result["status"] == "accepted"


def test_a_move_onto_a_closed_doors_threshold_is_still_the_move():
    result, _ = walked(staged([shot("A", [ev("move", HOST, target=DOOR, to=IN)])], door="closed", people=[char(HOST, BED), char(VISITOR, OUT)]))
    assert stands(result["effectiveExit"]) == (IN, None) and rules(result) == [("DOORWAY_NOT_POSSIBLE", "record", "A")]


def test_a_door_opened_before_the_first_picture_can_be_stood_in():
    g = staged([shot("A", [ev("open", HOST, target=DOOR, timing="before")])], door="closed", people=[in_the_doorway(), char(VISITOR, OUT)])
    result, _ = walked(g)
    assert stands(result["states"][0]) == (IN, DOOR) and result["states"][0]["openings"][DOOR]["position"] == "open"


def test_a_scene_that_runs_on_keeps_the_doorway_and_is_told_of_it():
    first, _ = walked(staged([shot("A")], people=[in_the_doorway(), char(VISITOR, OUT)]))
    told = v2.initial_state_v2(first["effectiveExit"], "none", None)
    assert {c["entity_id"]: c.get("doorway") for c in told["characters"]} == {HOST: DOOR, VISITOR: None}
    assert all("doorway" not in c for c in v2.initial_state_v2(first["effectiveExit"], "positions", None)["characters"])
    kept, _ = walked(staged([shot("B")]), first["effectiveExit"], "none")
    assert stands(kept["states"][0]) == (IN, DOOR) and not rules(kept)
    gained, _ = walked(staged([shot("B")], people=[in_the_doorway(), char(VISITOR, OUT)]), walked(staged([shot("A")]))[0]["effectiveExit"], "none")
    assert stands(gained["states"][0]) == (IN, DOOR) and rules(gained) == [("ENTRY_DEPARTURE", "record", None)]


# --- the engine: what has already happened ---------------------------------------------------------------------------------


def coming_in(**kw):
    return staged([shot("A"), shot("B", [ev("enter", VISITOR, to=IN, **kw), ev("move", VISITOR, to=BED)], in_frame=[{"entity_id": VISITOR}])],
                  people=[char(HOST, BED), char(VISITOR, None, present=False)])


def test_somebody_already_in_is_in_the_first_picture_and_is_not_told_to_come_in():
    before, g = walked(coming_in())
    after, h = walked(coming_in(timing="before"))
    assert not before["states"][1]["characters"][VISITOR]["present"] and stands(after["states"][1], VISITOR) == (IN, None)
    assert before["effectiveExit"]["characters"][VISITOR]["zone"] == after["effectiveExit"]["characters"][VISITOR]["zone"] == BED
    text = {k: sg.compile_staging(v2.scene_record(x, r)["graph"], "B", {HOST: "Host", VISITOR: "Visitor"}) for k, r, x in (("b", before, g), ("a", after, h))}
    assert "comes in" in text["b"] and "comes in" not in text["a"] and "moves to" in text["a"]


def events_of(reply):
    return [[e.get("at_cut") for e in s["events"]] for s in reply["scene"]["shots"]]


def test_only_the_leading_events_of_a_shot_that_does_not_run_on_can_have_happened():
    cut = {"timing": "before"}
    g = staged([shot("A", [ev("enter", VISITOR, to=IN, **cut)], kind="continuous"),
                shot("B", [ev("reblock"), ev("sit", HOST, **cut), ev("turn", HOST), ev("stand", HOST, **cut)]),
                shot("C", [ev("stand", HOST, **cut)], kind="continuous"),
                shot("D", [ev("use_ability", HOST, **cut), ev("sit", HOST, **cut)])])
    assert events_of(fp.settled(g)) == [[True], [None, True, None, None], [None], [None, None]]


def verbs_offered():
    schema = sp.staging_bundle(True, True, voice=True, world=True, expression=True, constrained_v4=True)[1]
    return schema["properties"]["scene"]["properties"]["shots"]["items"]["properties"]["events"]["items"]["properties"]["verb"]["enum"]


def test_no_list_says_which_actions_can_be_over():
    """Every verb staging has, and one it does not have yet; only what is read elsewhere is held back, and then said."""
    for verb in [*verbs_offered(), "some_new_verb"]:
        g = fp.settled(staged([shot("A", [ev(verb, HOST, timing="before")])]))
        over, open_ = events_of(g) == [[True]], [p[0] for p in fp.open_points(g["scene"]["shots"][0])]
        assert over != (verb in fp.NEVER_BEFORE) and ("TIMING_NOT_TAKEN" in open_) == (not over)


KNIFE = {"prop_id": "P", "description": "a kitchen knife", "zone": None, "holder": HOST, "condition": "", "carry": "hand", "contained_in": None}
BOTH = [{"entity_id": HOST, "screen": "left", "depth": "mid"}, {"entity_id": VISITOR, "screen": "right", "depth": "mid"}]


def two_shots(events=(), *, holding=False, people=None, **fields):
    """Shot A, then shot B with these events and fields."""
    g = staged([shot("A", in_frame=BOTH), {**shot("B", list(events), in_frame=BOTH), **fields}],
               people=people or [char(HOST, IN), char(VISITOR, IN)])
    if holding:
        g["scene"]["entry"]["props"] = [dict(KNIFE)]
        g["scene"]["entry"]["characters"][0]["holding"] = ["P"]
    return g


def b_of(g):
    """``(state at B's first picture, state at its end, findings, picture text, clip text)``."""
    result, kept = walked(g)
    graph_ = v2.scene_record(kept, result)["graph"]
    text = [sg.compile_staging(graph_, "B", {}, first_frame=first, continuity=True) for first in (True, False)]
    assert result["status"] == "accepted"
    return result["states"][1], result["effectiveExit"], result["findings"], *text


@pytest.mark.parametrize("timing,first,open_", [("before", "fallen", []), ("under_way", "standing", []), ("during", "standing", []),
                                                ("unclear", "standing", ["TIMING_UNCLEAR"]), ("perhaps", "standing", ["TIMING_UNCLEAR"])])
def test_only_what_is_over_is_in_the_first_picture_and_doubt_is_kept(timing, first, open_):
    at, out, findings, _picture, clip = b_of(two_shots([ev("fall", HOST, timing=timing)]))
    assert (at["characters"][HOST]["posture"], out["characters"][HOST]["posture"]) == (first, "fallen")
    assert [f["rule"] for f in findings] == open_ and (f"{HOST} falls" in clip) == (timing != "before")


@pytest.mark.parametrize("events,contacts,seen,told", [
    ([ev("hug", HOST, target=VISITOR, timing="before")], True, True, False),      # he had put his arms round her
    ([ev("hug", HOST, target=VISITOR, timing="under_way")], True, True, True),    # he is hugging her
    ([ev("hug", HOST, target=VISITOR, timing="during")], False, False, True),     # he begins to hug her
    ([ev("hug", HOST, target=VISITOR, timing="before")], False, False, False),    # he hugged her and let go
    ([], True, True, False),                                                      # still in each other's arms
    ([], False, False, False)])                                                   # he will hug her
def test_a_contact_is_a_state_and_the_event_that_makes_it_is_not(events, contacts, seen, told):
    g = two_shots(events, contacts=[{"entity_id": HOST, "with": VISITOR, "how": "hugging"}] if contacts else [], not_staged=[])
    at, out, findings, picture, clip = b_of(g)
    assert bool(at.get("contacts")) == seen == (f"hugging {VISITOR}" in picture) and "contacts" not in out and not findings
    assert (f"{HOST} hugs" in clip) == told and f"{HOST} hugs" not in picture


def test_any_contact_can_be_said_of_people_things_and_doors_and_one_that_cannot_be_is_recorded():
    how = [(HOST, VISITOR, "gripping the sleeve of"), (VISITOR, HOST, "leaning on"), (HOST, DOOR, "one palm against"), (HOST, "P", "a foot on"),
           (HOST, "nobody", "touching"), (HOST, HOST, "touching")]
    g = two_shots(contacts=[{"entity_id": a, "with": b, "how": h} for a, b, h in how])
    g["scene"]["entry"]["props"] = [{**KNIFE, "holder": None, "carry": None, "zone": IN}]
    at, _out, findings, picture, _clip = b_of(g)
    assert [(c["entity_id"], c["with"], c["how"]) for c in at["contacts"]] == how[:4]
    assert [f["rule"] for f in findings] == ["CONTACT_NOT_POSSIBLE"] * 2
    assert all(x in picture for x in (f"gripping the sleeve of {VISITOR}", f"leaning on {HOST}", "a foot on a kitchen knife"))
    apart = two_shots(contacts=[{"entity_id": HOST, "with": VISITOR, "how": "holding"}], people=[char(HOST, IN), char(VISITOR, OUT)])
    apart["scene"]["entry"]["openings"][0]["state"] = "closed"
    assert [f["rule"] for f in b_of(apart)[2]] == ["CONTACT_NOT_POSSIBLE"]


def test_an_action_no_verb_names_keeps_its_own_words_and_makes_its_change():
    threw = ev("put_down", HOST, target="P", timing="during", action="Ana flings the knife out of the window.")
    at, out, _findings, _picture, clip = b_of(two_shots([threw], holding=True))
    assert at["props"]["P"]["holder"] == HOST and out["props"]["P"]["holder"] is None
    assert "Ana flings the knife out of the window." in clip and "puts down" not in clip
    with_id = b_of(two_shots([{**threw, "action": "C_HOST flings obj_knife away"}], holding=True))[4]
    assert "obj_knife" not in with_id and "puts down" in with_id


@pytest.mark.parametrize("timing", ["before", "during"])
def test_where_a_dropped_thing_ends_up_is_not_made_up(timing):
    at, out, findings, _picture, _clip = b_of(two_shots([ev("put_down", HOST, target="P", timing=timing)], holding=True))
    assert (out["props"]["P"]["holder"], out["props"]["P"]["zone"]) == (None, None)
    assert at["props"]["P"]["holder"] == (HOST if timing == "during" else None) and [f["rule"] for f in findings] == ["PLACE_NOT_STATED"]
    assert b_of(two_shots([ev("put_down", HOST, target="P", to=BED, timing=timing)], holding=True))[1]["props"]["P"]["zone"] == BED
    first, _ = walked(two_shots([ev("put_down", HOST, target="P", timing=timing)], holding=True))
    then = two_shots()
    then["scene"]["entry"]["props"] = [{**KNIFE, "holder": None, "carry": None, "zone": BED}]
    next_, _ = walked(then, first["effectiveExit"], "none")
    assert next_["states"][0]["props"]["P"]["zone"] == BED and "ENTRY_DEPARTURE" not in [f["rule"] for f in next_["findings"]]


def test_what_no_field_can_hold_is_said_and_changes_nothing():
    left = [{"entity_id": HOST, "what": "hangs by one hand from the ledge", "timing": "under_way", "why": "no_field"}, {"what": " "}]
    at, out, findings, picture, clip = b_of(two_shots(not_staged=left))
    plain = b_of(two_shots())
    assert (at, out, picture, clip) == (plain[0], plain[1], plain[3], plain[4])
    assert [(f["rule"], f["level"], f["entity"]) for f in findings] == [("NOT_STAGED", "record", HOST)] and "ledge" in findings[0]["message"]


def test_a_reply_that_says_neither_is_the_reply_written_without_them():
    plain = staged([shot("A", [ev("open", HOST, target=DOOR), ev("move", HOST, target=VISITOR, to=IN)]), shot("B")])
    said = copy.deepcopy(plain)
    for c in said["scene"]["entry"]["characters"]:
        c["doorway"] = None
    for s in said["scene"]["shots"]:
        s.update(contacts=[], not_staged=[])
        for e in s["events"]:
            e.update(timing="during", action=None)
    before = copy.deepcopy(said)
    assert fp.settled(said) == plain and said == before
    assert v2._canon(walked(said)[0]) == v2._canon(walked(plain, settle=False)[0])
    assert fp.settled(None) is None and fp.settled({"scene": {}}) == {"scene": {}}


def test_a_repair_may_not_change_either_where_nothing_was_named():
    first = fp.settled(staged([shot("A", [ev("open", HOST, target=DOOR)])], door="closed"))
    for change in ("at_cut", "timing", "action", "contacts", "not_staged", "doorway"):
        second = copy.deepcopy(first)
        if change in ("contacts", "not_staged"):
            second["scene"]["shots"][0][change] = [{"entity_id": HOST, "with": DOOR, "how": "leaning on", "what": "x"}]
        elif change != "doorway":
            second["scene"]["shots"][0]["events"][0][change] = True if change == "at_cut" else "under_way"
        else:
            second["scene"]["entry"]["characters"][0]["doorway"] = DOOR
        assert not v2.verify_repair(first, second, [], v2.derive_room(None))["ok"]
    assert v2.verify_repair(first, copy.deepcopy(first), [], v2.derive_room(None))["ok"]


PEOPLE_AWAY = [{"rule": "NOT_REACHABLE", "shot": "B", "eventIndex": 0, "entity": HOST, "level": "integrity"}]


def asked(timing, **event):
    """A reply as the model writes it, every field of the schema there: B's one event has this timing."""
    g = two_shots([{**ev("fall", HOST, timing=timing), "action": None, **event}])
    for c in g["scene"]["entry"]["characters"]:
        c["doorway"] = None
    g["scene"]["entry"]["burning"] = []
    for s in g["scene"]["shots"]:
        s.setdefault("contacts", [])
        s.setdefault("not_staged", [])
    return g


@pytest.mark.parametrize("event", [{}, {"action": "slips on the ice"}, {"verb": "put_down", "target": "P", "to": None}, {"verb": "move", "target": DOOR, "to": IN},
                                   {"verb": "open", "target": DOOR, "to": "open"}])
@pytest.mark.parametrize("timing", ["before", "under_way", "during", "unclear"])
def test_a_repair_is_shown_its_reply_as_it_wrote_it(timing, event):
    raw = asked(timing, **event)
    raw["scene"]["shots"][1]["events"].append({**ev("enter", HOST, to=IN), "timing": "during", "action": None})
    raw["scene"]["shots"][1]["not_staged"] = [{"entity_id": HOST, "what": "limps", "timing": "during", "why": "no_field", "replaces": None},
                                              {"entity_id": "P", "what": "lies in the hall", "timing": "before", "why": "no_field", "replaces": "place"}]
    raw["scene"]["entry"]["burning"] = ["P", BED]
    shown = fp.as_asked(fp.settled(raw))
    assert shown == raw and fp.settled(shown) == fp.settled(raw)
    assert not [k for k in ("at_cut", "unplaced", "arrives") if k in json.dumps(shown)]
    assert not [k for k in shown["scene"]["shots"][1]["events"][0] if k not in raw["scene"]["shots"][1]["events"][0]]
    assert fp.as_asked(None) is None and fp.as_asked({"scene": []}) == {"scene": []}


@pytest.mark.parametrize("timing", ["before", "under_way", "during", "unclear"])
def test_a_repair_that_keeps_the_timing_is_taken_and_one_that_changes_it_unasked_is_not(timing):
    first = fp.settled(asked(timing))

    def verdict(change, brief=()):
        second = fp.as_asked(first)  # what the model is shown, and gives back with one thing changed
        change(second["scene"]["shots"][1]["events"][0])
        return v2.verify_repair(first, fp.settled(second), list(brief), v2.derive_room(None), findings=[*brief] and PEOPLE_AWAY)["ok"]

    assert verdict(lambda e: None)
    for other in {"before", "under_way", "during", "unclear"} - {timing}:
        assert not verdict(lambda e, other=other: e.update(timing=other))
    assert not verdict(lambda e: e.update(verb="sit"))
    named = [{"code": "NOT_REACHABLE", "rule": "NOT_REACHABLE", "shot_id": "B", "message": HOST}]
    assert verdict(lambda e: e.update(verb="sit"), named)  # the brief names it: the change is taken, the timing with it


def absent(*events, framed=(VISITOR,), not_staged=(), before=()):
    """HOST acts in B's beat; is he asked back into its frame?"""
    people = [char(HOST, IN), char(VISITOR, IN)]
    g = staged([shot("A", list(before), in_frame=BOTH), {**shot("B", list(events), in_frame=[{"entity_id": c, "screen": "left", "depth": "mid"} for c in framed]),
                                                         "contacts": [], "not_staged": list(not_staged)}], people=people)
    result, kept = walked(g)
    assert result["status"] == "accepted", result["findings"]
    beats = [{"beat_id": b, "kind": "action", "actor_refs": [HOST], "text": "x", "source_refs": ["P1"]} for b in ("BA", "BB")]
    asks = [rc3_presence.check({"scene_id": "S1", "beats": beats}, [{"shot_id": i, "primary_beat_ids": [f"B{i}"]} for i in "AB"], kept, result,
                               **({"first_picture": True} if on else {}))["findings"] for on in (False, True)]
    assert (HOST, "B") in {(f["entity"], f["shot"]) for f in asks[0]}  # as before: an actor is required whatever the walk says
    return (HOST, "B") in {(f["entity"], f["shot"]) for f in asks[1]}


def test_nobody_whose_act_is_over_is_asked_back_into_the_picture():
    leaves = ev("exit", HOST, target=DOOR, refs=["P1"])
    assert not absent({**leaves, "timing": "before"})                       # he has gone when the picture is taken
    assert not absent(before=[leaves])                                      # he went in the shot before


def test_nobody_who_is_there_is_excused_and_nobody_who_was_forgotten():
    """The independent review's three: a note alone, an act over but the person still there, a return the reply forgot."""
    assert absent(not_staged=[{"entity_id": HOST, "what": "has a sleeve rolled up", "timing": "before", "why": "no_field"}])
    assert absent(ev("sit", HOST, timing="before"))
    leaves = [ev("exit", HOST, target=DOOR, refs=["P1"])]
    g = staged([shot("A", leaves, in_frame=BOTH), shot("B", in_frame=framed(VISITOR)), shot("C", in_frame=framed(VISITOR))],
               people=[char(HOST, IN), char(VISITOR, IN)])
    result, kept = walked(g)
    beats = [{"beat_id": f"B{i}", "kind": "action", "actor_refs": [HOST], "text": "x", "source_refs": ["P1"]} for i in "ABC"]
    found = rc3_presence.check({"scene_id": "S1", "beats": beats}, [{"shot_id": i, "primary_beat_ids": [f"B{i}"]} for i in "ABC"], kept, result, first_picture=True)
    assert [(f["entity"], f["shot"]) for f in found["findings"]] == [(HOST, "C")]


def test_who_opens_from_outside_is_not_asked_into_that_shot():
    beats = [[VISITOR], [VISITOR]]
    outside = [char(HOST, BED), char(VISITOR, None, present=False)]
    asks, result = asked_for([shot("A", [ev("open", VISITOR, target=DOOR)], in_frame=framed(HOST)),
                              shot("B", [ev("enter", VISITOR, to=IN)], in_frame=framed(HOST))], outside, beats)
    assert asks == {(VISITOR, "B")} and not rules(result)


def test_whoever_acts_in_the_shot_or_was_only_forgotten_is_still_asked_for():
    assert absent()                                                          # there, and left out without a word
    assert absent(ev("sit", HOST, timing="during")) and absent(ev("sit", HOST, timing="under_way")) and absent(ev("sit", HOST, timing="unclear"))
    assert absent(ev("sit", HOST, timing="before"), ev("stand", HOST, timing="during"))
    assert absent(not_staged=[{"entity_id": HOST, "what": "waves", "timing": "during", "why": "no_field"}])


# --- the report of stage 1 reads it -----------------------------------------------------------------------------------------


def test_the_words_and_staging_agree_on_a_threshold_once_staging_can_say_it():
    def place(doc):
        return {(f["who"], f["status"]) for f in im.of_shot(doc, "SH1", KO) if f["what"] == im.PLACE and f["when"] == im.START and f["direction"]}

    doc = told_scene("현관문 문턱에 미나가 서 있다.", door="open")
    assert place(doc) == {(MINA, im.DIFFER)}
    graphs = doc["sceneGraphs"]["S1"]["graph"]
    graphs["stamp"]["reader"]["entry"]["characters"][MINA]["doorway"] = "front_door"
    assert place(doc) == {(MINA, im.AGREE)} and JUN


# --- the request ------------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["pair_repair", "pair_performance_reading_faces"])
async def test_on_every_staging_request_says_it_last_and_nothing_else_of_it_changes(env, monkeypatch, name):  # noqa: F811
    off, plain = await requests_of(env, monkeypatch, name)
    _on, job = await requests_of(env, monkeypatch, name, on=(SWITCH,))
    assert len(job.sent) == len(off)
    for sent, was in zip(job.sent, plain.sent, strict=True):
        assert sent["system"] == was["system"].replace(blocks.NEVER_A_PLACE, blocks.STILL_NOT_A_ZONE) + "\n\n" + blocks.RC3_FIRST_PICTURE_TEXT
        assert {k for k, v in sent["options"].items() if v != was["options"][k]} <= {"meta"}  # the template's name, for the call record
        assert "never a place to stand" not in sent["system"] and sent["schema"] != was["schema"]
        user, plain_user = json.loads(sent["user"]), json.loads(was["user"])
        shown, plain_shown = user.pop("previous_reply", None), plain_user.pop("previous_reply", None)
        assert user == plain_user and shown == fp.as_asked(fp.settled(plain_shown))  # a repair is shown its reply as it was asked for


@pytest.mark.asyncio
async def test_the_job_stores_what_was_said_and_nothing_where_nothing_was(env, monkeypatch):  # noqa: F811
    def said(**first_event):
        g = baseline.GRAPHS["S02_MEETING"]()
        for c in sg._scene(g)["entry"]["characters"]:
            c["doorway"] = None
        for s in sg._scene(g)["shots"]:
            s["events"] = [{**e, "timing": "during", "action": None} for e in s["events"]]
            s.update(contacts=[], not_staged=[])
        shot_ = next(s for s in sg._scene(g)["shots"] if s["events"] and s["events"][0]["verb"] == "sit")
        shot_["events"][0].update(first_event)
        return g

    async def stored(on=(), **first_event):
        case = {"scenes": ["S02_MEETING"], "replies": {"S02_MEETING": [lambda: said(**first_event)] * 2}}
        job = baseline.Arranged(env, monkeypatch, case, on=on)
        assert (await job.run())["status"] == "completed"
        return json.dumps(sg._scene(env.runs.doc["sceneGraphs"]["S02_MEETING"]["graph"]))

    assert "timing" not in (text := await stored((SWITCH,))) and not [k for k in ("at_cut", "doorway", "contacts", "not_staged", '"action"') if k in text]
    assert (await stored((SWITCH,), timing="before")).count('"at_cut": true') == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["v1_plain_reading_faces", "v1_constrained_reading_faces"])
async def test_off_the_v4_path_it_does_nothing(env, monkeypatch, name):  # noqa: F811
    assert (await requests_of(env, monkeypatch, name, on=(SWITCH,)))[0] == (await requests_of(env, monkeypatch, name))[0]


def test_every_v4_template_takes_the_block_and_no_other_does():
    bases = [*sp.CONSTRAINED_V4_STAGING_PROMPTS.values(), *sp.BLOCKING_STAGING_PROMPTS.values(),
             *planning.STAGING_PLANNING_PROMPTS.values(), *planning.STAGING_CONDITIONS_PROMPTS.values()]
    for base in bases:
        assert blocks.staging(base).render().endswith(blocks.RC3_FIRST_PICTURE_TEXT)
    assert len({blocks.staging(b).content_hash for b in bases}) == len(bases)
    with pytest.raises(ValueError):
        blocks.staging(sp.ACTIVE_RC3_STAGING_PROMPT).render()


def test_the_schema_grows_by_plain_fields_and_one_verb():
    _t, schema, _v = sp.staging_bundle(True, True, voice=True, world=True, expression=True, constrained_v4=True)
    before = json.dumps(schema)
    more = blocks.with_fields(schema)
    assert json.dumps(schema) == before and more != schema
    assert json.dumps(more).count('"enum"') == before.count('"enum"') and len(json.dumps(more)) - len(before) < 1200
    from tests.test_rc3_staging_schema_budget import size
    assert size(more) == (size(schema)[0] + 1, size(schema)[1])  # kneel: a posture staging always had and no event could bring


def test_off_everywhere_and_said_once_where_it_cannot_act(caplog):
    assert Settings(_env_file=None).rc3_staging_first_picture_enabled is False
    Settings(_env_file=None, rc3_staging_first_picture_enabled=True)
    assert "acts on the v4" in caplog.text and handler.first_picture_blocks is blocks


# --- the four findings of held-out test 2 (2026-12-23), on scenes of their own ----------------------------------------------

WORKER, GUARD, CLERK = "C_WORKER", "C_GUARD", "C_CLERK"


def asked_for(shots, people, beats, door="closed"):
    """Who the presence check asks into which shot, with the engine's own walk."""
    g = staged(shots, door=door, people=people)
    for s in g["scene"]["shots"]:
        s["performances"] = [{"entity_id": x["entity_id"]} for x in s["in_frame"]]
    result, kept = walked(g)
    rows = [{"beat_id": f"B{i}", "kind": "action", "actor_refs": refs, "text": "x", "source_refs": ["P1"]} for i, refs in enumerate(beats)]
    direction = [{"shot_id": s["shot_id"], "primary_beat_ids": [f"B{i}"]} for i, s in enumerate(shots)]
    return {(f["entity"], f["shot"]) for f in rc3_presence.check({"scene_id": "S1", "beats": rows}, direction, kept, result, first_picture=True)["findings"]}, result


def framed(*who):
    return [{"entity_id": w, "screen": "left", "depth": "mid"} for w in who]


THREE = [char(WORKER, IN), char(GUARD, BED), char(CLERK, None, present=False)]


@pytest.mark.parametrize("arrives", ["enter", "appear"])
@pytest.mark.parametrize("shot_of,timing,wanted", [
    ("next", "before", set()),              # there when the next picture is taken: not in this shot
    ("next", "during", set()),              # comes in during the next one
    ("this", "during", {(CLERK, "A")}),     # comes in while the two act: there at this shot's own end
    ("this", "before", {(CLERK, "A")}),     # already in this shot's first picture
])
def test_an_arrival_belongs_to_the_shot_it_happens_in(arrives, shot_of, timing, wanted):
    comes = [ev(arrives, CLERK, to=IN, timing=timing)]
    asked_, result = asked_for([shot("A", comes if shot_of == "this" else [], in_frame=framed(WORKER, GUARD)),
                                shot("B", comes if shot_of == "next" else [], in_frame=framed(WORKER, GUARD, CLERK))],
                               THREE, [[WORKER, GUARD], [WORKER, GUARD, CLERK]])
    assert asked_ == wanted and result["states"][1]["characters"][CLERK]["present"] is not (shot_of == "next" and timing == "during")


def test_who_leaves_was_there_and_who_left_at_the_cut_was_there_until_it():
    people = [char(WORKER, IN), char(GUARD, BED), char(CLERK, IN)]
    def asks(first, second):
        return asked_for([shot("0", in_frame=framed(WORKER, GUARD, CLERK)), shot("A", first, in_frame=framed(WORKER, GUARD)), shot("B", second, in_frame=framed(WORKER, GUARD))],
                         people, [[WORKER, GUARD, CLERK], [WORKER, GUARD], [WORKER, GUARD]])[0]
    assert (CLERK, "A") in asks([ev("exit", CLERK, timing="during")], [])
    assert (CLERK, "A") in asks([], [ev("exit", CLERK, timing="before")])
    assert (CLERK, "A") not in asks([ev("exit", CLERK, timing="before")], [])


def test_each_shot_ends_after_its_own_last_event_and_before_the_next_cut():
    result, _ = walked(staged([shot("A", [ev("sit", HOST, timing="during")]), shot("B", [ev("stand", HOST, timing="before")]), shot("C")]))
    assert [s["characters"][HOST]["posture"] for s in result["ends"]] == ["sitting", "standing", "standing"]
    assert [s["characters"][HOST]["posture"] for s in result["states"]] == ["standing", "standing", "standing"]
    assert result["ends"][-1] == result["effectiveExit"]
    plain, _ = walked(staged([shot("A", [ev("sit", HOST, timing="during")]), shot("B")]))
    assert "ends" not in plain  # nothing is over at a cut: the next shot's start is the end, and the result is as it always was


# --- behind a shut door (held-out test 4, 2026-12-23), on scenes of their own -----------------------------------------------

CROSS, CLOSE = (ev("cross", HOST, target=DOOR, to=OUT, timing="before"), ev("close", HOST, target=DOOR, to="closed", timing="before"))
OPEN, BACK = ev("open", HOST, target=DOOR, to="open", timing="before"), ev("cross", HOST, target=DOOR, to=IN, timing="before")
DOOR_2, HALL, THIRD = "door_2", "z_hall", "C_THIRD"


def now(*events):
    return [{**e, "timing": "during"} for e in events]


def shut_in(b=(), *, a=(), seen=(VISITOR,), beats=((HOST, VISITOR), (HOST,)), goes=(CROSS, CLOSE), more=(), start=IN, walks=True, others=None,
            second=None, door="open", on=True, **fields):
    """HOST walks out to the corridor and shuts the door behind him at B's cut; VISITOR has walked about the room. Who is asked into which
    shot? ``second``: another opening, ``(its two ends, how it stands)``; ``fields``: of shot B."""
    others = others or [char(VISITOR, BED)]
    about = [ev("move", VISITOR, to=IN), ev("move", VISITOR, to=BED)] if walks else []
    everybody = [c["entity_id"] for c in others]
    shots = [shot("A", [*about, *a], in_frame=framed(HOST, *everybody)), {**shot("B", [*goes, *b], in_frame=framed(*seen)), **fields}, *more]
    g = staged(shots, people=[char(HOST, start, present=bool(start)), *others], door=door)
    for s in g["scene"]["shots"]:
        s["performances"] = s.get("performances") or [{"entity_id": x["entity_id"]} for x in s["in_frame"]]
        s["camera"] = {**s["camera"], "toward": fields.get("toward", VISITOR)}
    g["scene"]["geography"]["zones"].append({"zone_id": HALL, "description": "The hall"})
    if second:
        g["scene"]["geography"]["openings"].append({"opening_id": DOOR_2, "description": "The other one", "between": list(second[0])})
        g["scene"]["entry"]["openings"].append({"opening_id": DOOR_2, "state": second[1]})
    result, kept = walked(g)
    rows = [{"beat_id": f"B{i}", "kind": "action", "actor_refs": list(refs), "text": "x", "source_refs": ["P1"]} for i, refs in enumerate(beats)]
    direction = [{"shot_id": s["shot_id"], "primary_beat_ids": [f"B{i}"]} for i, s in enumerate(g["scene"]["shots"])]
    found = rc3_presence.check({"scene_id": "S1", "beats": rows}, direction, kept, result, first_picture=on)
    assert found["skipped"] is None
    return {(f["entity"], f["shot"]) for f in found["findings"]}


@pytest.mark.parametrize("why,given", [
    ("he shuts it on them", {}),
    ("they go on without him", {"b": [ev("sit", VISITOR)]}),
    ("he went in the shot before", {"a": now(CROSS, CLOSE), "goes": ()}),
    ("he comes along the corridor and shuts it on them", {"start": None, "goes": (ev("enter", HOST, to=OUT, timing="before"), CLOSE)}),
    ("he appears there", {"start": None, "goes": (ev("appear", HOST, to=OUT, timing="before"), CLOSE)}),
    ("he had come back and went again", {"a": now(CROSS, BACK)}),
    ("she comes from elsewhere during the shot", {"others": [char(VISITOR, None, present=False)], "walks": False, "a": now(ev("move", HOST, to=BED), ev("move", HOST, to=IN)),
                                                  "b": [ev("enter", VISITOR, to=BED)]}),
])
def test_nobody_behind_a_shut_door_is_asked_into_the_picture_of_the_other_side(why, given):
    assert (HOST, "B") not in shut_in(**given), why
    assert (HOST, "B") in shut_in(**given, on=False)  # the switch off: as it always was


@pytest.mark.parametrize("why,given", [
    ("the door stands open", {"goes": (CROSS,)}),
    ("the door is ajar", {"goes": (CROSS, ev("close", HOST, target=DOOR, to="ajar", timing="before"))}),
    ("he does something in the shot", {"b": [ev("sit", HOST)]}),
    ("he comes back in it", {"b": now(OPEN, BACK)}),
    ("she opens it in the shot", {"b": [ev("open", VISITOR, target=DOOR, to="open")]}),
    ("she opens and shuts it", {"b": [ev("open", VISITOR, target=DOOR, to="open"), ev("close", VISITOR, target=DOOR, to="closed")]}),
    ("she does, and the reply calls it by its name", {"b": [ev("open", VISITOR, target="Front door", to="open"), ev("close", VISITOR, target="front door", to="closed")]}),
    ("nobody is framed", {"seen": ()}),
    ("he goes out during the shot", {"goes": (), "b": now(CROSS, CLOSE)}),
    ("he only shut it and stayed", {"goes": (CLOSE,)}),
    ("a window looks out there", {"second": ((BED, OUT), "open")}),
    ("a shut window can be seen through", {"second": ((BED, OUT), "closed")}),
    ("nobody walked to the window", {"second": ((BED, OUT), "open"), "walks": False, "others": [char(VISITOR, IN)]}),
    ("there is a way round", {"second": ((HALL, OUT), "open")}),
    ("nothing says the bed is in the room he left", {"walks": False}),
    ("he was out there all along, and may have come in", {"goes": (), "start": OUT, "door": "closed"}),
    ("he is back in, with the door shut behind him", {"a": now(CROSS, CLOSE), "goes": (OPEN, BACK, CLOSE)}),
    ("he comes back through the shut door, which the engine refuses", {"a": now(CROSS, CLOSE), "goes": (BACK,)}),
    ("he did in the shot before", {"start": OUT, "door": "closed", "a": now(BACK), "goes": ()}),
    ("he comes in again though he never left", {"a": now(CROSS, CLOSE), "goes": (ev("enter", HOST, to=IN, timing="before"),)}),
    ("he is moved back in, past the door", {"a": now(CROSS, CLOSE), "goes": (ev("move", HOST, to=BED, timing="before"),)}),
    ("the camera is on him", {"toward": HOST}),
    ("he has a performance", {"performances": [{"entity_id": VISITOR}, {"entity_id": HOST}]}),
    ("he touches her", {"contacts": [{"entity_id": VISITOR, "with": HOST, "how": "holds the hand of"}]}),
    ("the door is smashed", {"goes": (CROSS, CLOSE, ev("destroy", VISITOR, target=DOOR, timing="before"))}),
    ("one of the two framed is out there with him", {"others": [char(VISITOR, BED), char(THIRD, OUT)], "seen": (VISITOR, THIRD)}),
    ("one of the two framed is on no known side", {"others": [char(VISITOR, BED), char(THIRD, HALL)], "seen": (VISITOR, THIRD), "second": ((HALL, BED), "open")}),
    ("only somebody else came out there lately", {"goes": (), "start": OUT, "others": [char(VISITOR, BED), char(THIRD, IN)],
                                                 "a": [ev("cross", THIRD, target=DOOR, to=OUT), ev("close", THIRD, target=DOOR, to="closed")]}),
    ("he only stepped about out there", {"start": HALL, "door": "closed", "goes": (ev("move", HOST, to=OUT, timing="before"),)}),
    ("he is placed in the room as time passes in the shot", {"b": [{**ev("reblock", VISITOR), "reason": "time_passes", "characters": [
        {"entity_id": HOST, "zone": BED, "posture": "standing", "facing": ""}]}]}),
    ("he is framed, and has no performance", {"seen": (VISITOR, HOST), "performances": [{"entity_id": VISITOR}]}),
    ("she goes out to him through the shut door, which the engine refuses", {"start": None, "a": now(ev("move", VISITOR, to=IN), ev("cross", VISITOR, target=DOOR, to=OUT)),
                                                                            "goes": (ev("enter", HOST, to=OUT, timing="before"),), "door": "closed"}),
    ("she turns to him", {"b": [ev("turn", VISITOR, target=HOST)]}),
    ("she hands him the thing", {"b": [ev("hand_over", VISITOR, target="P", to=HOST)]}),
    ("a window looks out where he walked", {"a": now(CROSS, ev("move", HOST, to=HALL), ev("move", HOST, to=OUT), CLOSE), "goes": (), "second": ((BED, HALL), "open")}),
    ("the door is burned, by its name", {"goes": (CROSS, CLOSE, ev("burn", VISITOR, target="Front door", timing="before"))}),
    ("the door is damaged", {"goes": (CROSS, CLOSE, ev("damage", VISITOR, target=DOOR, timing="before"))}),
    ("who is framed is nowhere in the walk", {"others": [char(VISITOR, None, present=False)], "walks": False}),
    ("he goes out in the next shot", {"goes": (), "start": OUT, "door": "closed", "more": [shot("C", [OPEN, BACK, CROSS, CLOSE], in_frame=framed(VISITOR))],
                                     "beats": ((HOST, VISITOR), (HOST,), (VISITOR,))}),
])
def test_whoever_could_be_seen_or_acts_is_still_asked_for(why, given):
    assert (HOST, "B") in shut_in(**given), why


def test_a_move_past_the_door_makes_both_ends_one_room():
    """The engine lets a reply move somebody through a door where no room is mapped: then nothing says which side anybody is on."""
    assert (HOST, "B") in shut_in([], a=[ev("move", VISITOR, to=OUT), ev("move", VISITOR, to=BED)])


COMES_IN = ev("cross", THIRD, target=DOOR, to=IN)  # through a door still shut: the engine refuses it and leaves her out there


@pytest.mark.parametrize("given", [{"a": [COMES_IN], "b": [ev("move", THIRD, to=BED)]}, {"more": [shot("C", [COMES_IN], in_frame=framed(VISITOR)), shot("D", [ev("move", THIRD, to=BED)], in_frame=framed(VISITOR))]}])
def test_a_third_person_whose_coming_in_was_refused_joins_no_two_sides(given):
    """He stands inside by the door, and the framed are on the bed: her walk from the corridor to the bed must not make those one side."""
    others = [char(VISITOR, BED), char(THIRD, OUT), char("C_FOURTH", BED)]
    two = (VISITOR, "C_FOURTH")
    assert (HOST, "B") in shut_in(goes=(), start=IN, walks=False, door="closed", others=others, seen=two, beats=((HOST, VISITOR), two, two, two), **given)


def test_a_placing_is_no_walk():
    def placed(zone):
        return {**ev("reblock", VISITOR), "reason": "time_passes", "characters": [{"entity_id": VISITOR, "zone": zone, "posture": "standing", "facing": ""}]}
    assert (HOST, "B") in shut_in(a=[placed(BED)], walks=False, others=[char(VISITOR, IN)])
    assert (HOST, "B") not in shut_in(a=[placed(IN), ev("move", VISITOR, to=BED)], walks=False, others=[char(VISITOR, OUT)])


def test_a_return_the_reply_may_have_forgotten_is_asked_for():
    later = [shot(x, in_frame=framed(VISITOR)) for x in "CD"]
    assert shut_in(beats=((HOST, VISITOR), (HOST,), (HOST,), (HOST,)), more=later) == {(HOST, "D")}


@pytest.mark.parametrize("given,wanted", [({}, False), ({"goes": (CROSS,)}, True), ({"goes": (), "start": OUT, "door": "closed"}, False), ({"on": False}, True)])
def test_a_witness_behind_the_shut_door_is_none(given, wanted):
    """Two act in the room; he does not, so he need not have come out there lately. With the switch off he is asked for as before."""
    assert ((HOST, "B") in shut_in(others=[char(VISITOR, BED), char(THIRD, BED)], seen=(VISITOR, THIRD), beats=((HOST, VISITOR), (VISITOR, THIRD)), **given)) is wanted


@pytest.mark.parametrize("between", [None, 5, True, "z_in", {}, [], [IN], [OUT, OUT], [{"zone_id": IN}, OUT], [[IN], [OUT]], [IN, OUT, BED]])
def test_an_opening_of_no_known_ends_changes_nothing(between):
    g = fp.settled(staged([shot("A", in_frame=framed(HOST, VISITOR)), {**shot("B", [CROSS, CLOSE], in_frame=framed(VISITOR)), "camera": {}}],
                          people=[char(HOST, IN), char(VISITOR, IN)]))
    result, _ = walked(g, settle=False)
    def holds():
        return fp.shut_away(g["scene"], g["scene"]["shots"], result["states"], fp.ends(result), 1, HOST, True)
    assert holds()
    g["scene"]["geography"]["openings"][0]["between"] = between
    assert not holds()
    for geography in (None, [], "x", {"openings": 5}):
        g["scene"]["geography"] = geography
        assert not holds()


AWAY = [char(HOST, BED), char(VISITOR, None, present=False)]


def by_the_door(*events, door="closed", people=None, more=(), beats=False, kind="cut_in"):
    g = fp.settled(staged([shot("A", list(events)), *([shot("B", list(more), kind=kind)] if more else [])], door=door, people=people or AWAY))
    told = {"beats": [{"beat_id": "B1", "text": "x", "source_refs": ["P1"]}]} if beats else {}
    return v2.evaluate_scene({**scene_input(g, "S1", release="all", with_room=False, with_beats=False), **told}, None)


OPENS, COMES = ev("open", VISITOR, target=DOOR, refs=["P1"]), ev("enter", VISITOR, to=IN, refs=["P1"])


@pytest.mark.parametrize("timing", ["before", "during"])
def test_somebody_opens_the_door_they_come_in_by(timing):
    result = by_the_door({**OPENS, "timing": timing}, {**COMES, "timing": timing}, beats=True)
    first, end = result["states"][0], result["effectiveExit"]
    assert not rules(result) and result["status"] == "accepted"
    assert end["openings"][DOOR]["position"] == "open" and stands(end, VISITOR) == (IN, None) and end["characters"][VISITOR]["present"]
    assert (first["openings"][DOOR]["position"], first["characters"][VISITOR]["present"]) == (("open", True) if timing == "before" else ("closed", False))


def test_the_door_may_open_in_one_shot_and_they_come_in_in_the_next_but_not_after_time_has_passed():
    assert not rules(by_the_door(OPENS, more=[COMES]))
    assert ("ACTOR_ABSENT", "integrity", "A") in rules(by_the_door(OPENS, more=[COMES], kind="time_skip"))


@pytest.mark.parametrize("events,rule", [
    ([OPENS], "ACTOR_ABSENT"),                                                             # never comes in
    ([OPENS, ev("enter", HOST, to=IN, refs=["P1"])], "ACTOR_ABSENT"),                      # somebody else does
    ([OPENS, {**COMES, "to": BED}], "ACTOR_ABSENT"),                                       # by some other way: the bed is not at this door
    ([OPENS, {**COMES, "to": None}], "ACTOR_ABSENT"),                                      # nobody said where
    ([OPENS, {**COMES, "source_refs": ["P9"]}], "ACTOR_ABSENT"),                           # the text does not have them come in
    ([ev("open", VISITOR, target="no_door", refs=["P1"]), COMES], "ACTOR_ABSENT"),
    ([ev("pick_up", VISITOR, target="P", refs=["P1"]), COMES], "ACTOR_ABSENT"),            # nothing else is done from outside
    ([ev("close", VISITOR, target=DOOR, refs=["P1"]), COMES], "ACTOR_ABSENT"),
    ([ev("sit", VISITOR, refs=["P1"]), COMES], "ACTOR_ABSENT"),
    ([{**OPENS, "source_refs": ["P9"]}, COMES], "CHANGE_WITHOUT_SOURCE"),
    ([COMES, OPENS, COMES], "ENTER_WHILE_PRESENT"),
    ([OPENS, ev("close", HOST, target=DOOR, refs=["P1"]), COMES], "ACTOR_ABSENT"),         # shut again before they are through
])
def test_what_somebody_who_is_not_there_does_is_still_refused(events, rule):
    result = by_the_door(*events, beats=True)
    assert rule in [f["rule"] for f in result["findings"] if f["level"] == "integrity"] and result["status"] == "review"
    if rule != "ENTER_WHILE_PRESENT":
        assert result["effectiveExit"]["openings"][DOOR]["position"] == "closed"


def test_an_open_door_is_not_opened_again_from_outside():
    assert ("ALREADY_OPEN", "integrity", "A") in rules(by_the_door(OPENS, COMES, door="open"))


def test_without_the_mark_the_engine_is_as_it_was():
    """A reply that never went through ``settled`` (the switch off): somebody absent opens nothing."""
    result, _ = walked(staged([shot("A", [OPENS, COMES])], door="closed", people=AWAY), settle=False)
    assert ("ACTOR_ABSENT", "integrity", "A") in rules(result)


# fire

STOVE, CURTAIN = "I_STOVE", "I_CURTAIN"


def thing(pid, zone=IN, condition="", **kw):
    return {"prop_id": pid, "description": pid, "zone": zone, "holder": None, "condition": condition, "carry": None, "contained_in": None, **kw}


def burns(*events, burning=(), shots=None, place="", things=None, inherited=None, release="all"):
    g = staged(shots or [shot("A", list(events))])
    g["scene"]["entry"].update(props=things or [thing(STOVE, condition="flames leap from it"), thing(CURTAIN, condition="alight at the hem")],
                               place_condition=place, burning=list(burning))
    return walked(g, inherited, release)[0]


PLAIN = [thing(STOVE, condition="flames leap from it"), thing(CURTAIN)]


def fires(state):
    return fp.alight(state, {IN: {}, OUT: {}, BED: {}})


def fire_ev(verb, target, **kw):
    return ev(verb, HOST, target=target, refs=["P1"], **kw)


def test_a_thing_that_is_put_out_no_longer_burns_and_what_else_burns_still_does():
    result = burns(fire_ev("extinguish", STOVE), burning=[STOVE, CURTAIN, BED], place="the bed is in flames")
    first, end = result["states"][0], result["effectiveExit"]
    assert first["props"][STOVE]["condition"] == "burning: flames leap from it" and first["place"]["condition"] == "burning at The bed: the bed is in flames"
    assert not rules(result) and fires(result["states"][0]) == sorted([STOVE, CURTAIN, BED]) and fires(end) == sorted([CURTAIN, BED])
    assert end["props"][STOVE]["condition"] == "burned, the fire is out"
    assert end["props"][CURTAIN]["condition"] == "burning: alight at the hem" and end["place"]["condition"] == "burning at The bed: the bed is in flames"


def test_no_words_go_on_telling_of_a_fire_that_is_out():
    """The review's H3: the place's own words told of the stove's fire, and nothing took them back."""
    result = burns(fire_ev("extinguish", STOVE), burning=[STOVE], place="flames rise from the stove, soot on the ceiling", things=[thing(STOVE)])
    first, end = result["states"][0], result["effectiveExit"]
    assert first["props"][STOVE]["condition"] == "burning: flames rise from the stove" and first["place"]["condition"] == "soot on the ceiling"
    assert end["props"][STOVE]["condition"] == "burned, the fire is out" and end["place"]["condition"] == "soot on the ceiling" and not fires(end)


def test_a_listed_fire_is_told_though_no_condition_says_it_and_what_else_a_condition_says_is_kept():
    result = burns(fire_ev("extinguish", BED), burning=[STOVE, CURTAIN, BED], things=[thing(STOVE, condition="one leg broken off"), thing(CURTAIN, condition="ablaze, a ring missing")],
                   place="the bed is on fire and all the windows are smashed")
    first, end = result["states"][0], result["effectiveExit"]
    assert first["props"][STOVE]["condition"] == "one leg broken off; burning" and first["props"][CURTAIN]["condition"] == "a ring missing; burning: ablaze"
    assert end["place"]["condition"] == "all the windows are smashed; burned at The bed, the fire there is out"
    assert rules(result) == [("FIRE_WORDS_GONE", "record", "A")] and fires(end) == [CURTAIN, STOVE]


@pytest.mark.parametrize("words", ["candles burning on the table", "flames dance in the fireplace", "sunlight blazing through the windows", "불타는 노을",
                                   "불길한 분위기", "불꽃놀이 포스터", "a burning smell in the air", "the hall is ablaze"])
def test_words_alone_never_make_a_fire(words):
    """The second review's N1: they are kept as they are, and what looks like a fire the list lacks is recorded."""
    result = burns(burning=[], place=words, things=[thing(STOVE, condition=words)])
    state = result["states"][0]
    assert not fires(state) and state["place"]["condition"] == words == state["props"][STOVE]["condition"] and result["status"] == "accepted"
    assert set(rules(result)) == {("FIRE_NOT_LISTED", "record", None)}
    beside = burns(fire_ev("extinguish", BED), burning=[BED], place=words, things=[thing(STOVE)])
    assert words in beside["effectiveExit"]["place"]["condition"] and ("FIRE_WORDS_LEFT", "record", "A") in rules(beside)
    on = burns(burning=[], place=words, things=[thing(STOVE, condition=words)], inherited=result["effectiveExit"], release="none")
    assert on["status"] == "accepted" and on["states"][0]["place"]["condition"] == words


@pytest.mark.parametrize("place,left", [
    ("a fire burns in the stove", ""), ("flames shoot out of the stove", ""), ("the stove fire rages out of control, wet floor", "wet floor"),
    ("난로에서 불이 활활 탄다", ""), ("the stove is not burning", "the stove is not burning"), ("the fire in the stove is out", "the fire in the stove is out"),
])
def test_what_the_place_s_words_say_of_a_listed_fire_goes_with_it(place, left):
    result = burns(fire_ev("extinguish", STOVE), burning=[STOVE], place=place, things=[thing(STOVE, description="낡은 난로" if "난로" in place else STOVE)])
    assert result["effectiveExit"]["place"]["condition"] == left
    assert rules(result) == ([] if left == place else [("FIRE_WORDS_GONE", "record", "A")])
    assert (place.split(",")[0] in result["states"][0]["props"][STOVE]["condition"]) is (left != place)


def test_the_whole_place_may_be_named_by_its_word():
    result = burns(fire_ev("extinguish", "place"), burning=["place"], things=[thing(STOVE)])
    assert not rules(result) and not fires(result["effectiveExit"])


def test_a_part_of_the_place_that_is_put_out_says_nothing_of_a_thing_in_it_or_of_another_part():
    result = burns(fire_ev("extinguish", IN), burning=[STOVE, IN, BED], things=PLAIN)
    end = result["effectiveExit"]
    assert rules(result) == [("FIRE_STILL_BURNING", "record", "A")] and STOVE in result["findings"][0]["message"]
    assert fires(end) == sorted([STOVE, BED]) and end["props"][STOVE]["condition"] == "burning: flames leap from it"
    assert end["place"]["condition"] == "burned at By the door, inside, the fire there is out; burning at The bed"


def test_the_whole_place_is_one_more_fire_and_not_every_fire():
    result = burns(fire_ev("extinguish", None), burning=["place", CURTAIN], things=[thing(CURTAIN)])
    assert fires(result["effectiveExit"]) == [CURTAIN] and rules(result) == [("FIRE_STILL_BURNING", "record", "A")]
    assert result["effectiveExit"]["place"]["condition"] == "burned, the fire is out"


@pytest.mark.parametrize("target,burning,named", [(IN, [STOVE], STOVE), (CURTAIN, [STOVE], STOVE), (None, [BED], BED), (STOVE, [], "entry.burning")])
def test_a_fire_nobody_said_is_there_cannot_go_out_and_the_repair_is_told_what_burns(target, burning, named):
    result = burns(fire_ev("extinguish", target), burning=burning, things=[thing(STOVE), thing(CURTAIN)])
    [found] = result["findings"]
    assert (found["rule"], found["level"]) == ("NOT_BURNING", "integrity") and named in found["message"] and result["status"] == "review"
    assert fires(result["effectiveExit"]) == burning and result["effectiveExit"]["props"] == result["states"][0]["props"]
    assert result["reviewItems"][0]["answers"] == ["keep_inherited", "restage"]


def test_what_catches_fire_burns_alone_and_keeps_what_was_said_of_it():
    result = burns(fire_ev("burn", CURTAIN, detail="along the hem"), fire_ev("burn", BED), things=[thing(STOVE), thing(CURTAIN, condition="torn")], place="smoky")
    end = result["effectiveExit"]
    assert fires(end) == sorted([CURTAIN, BED]) and not rules(result) and end["props"][STOVE]["condition"] == ""
    assert end["props"][CURTAIN]["condition"] == "torn; burning: along the hem" and end["place"]["condition"] == "smoky; burning at The bed"


def test_other_damage_does_not_put_a_fire_out():
    end = burns(fire_ev("damage", STOVE, detail="a leg gone"), fire_ev("flood", IN), burning=[STOVE, BED], things=[thing(STOVE)])["effectiveExit"]
    assert fires(end) == sorted([STOVE, BED])
    assert end["props"][STOVE]["condition"] == "damaged: a leg gone; burning" and end["place"]["condition"] == "flooded; burning at The bed"


def test_a_fire_goes_on_into_a_scene_that_runs_on_and_is_told_to_it():
    left = burns(burning=[STOVE, BED], things=PLAIN)["effectiveExit"]
    told = v2.initial_state_v2(left, "none", None)
    assert told["burning"] == sorted([STOVE, BED]) and "burning" not in v2.initial_state_v2(left, "positions", None)
    kept = burns(burning=[STOVE], inherited=left, release="none", things=PLAIN)
    assert fires(kept["states"][0]) == sorted([STOVE, BED]) and rules(kept) == [("ENTRY_DEPARTURE", "record", None)] and kept["status"] == "accepted"
    assert "burning at The bed" in kept["states"][0]["place"]["condition"]
    out = burns(fire_ev("extinguish", BED), burning=[STOVE, BED], things=PLAIN)["effectiveExit"]
    assert v2.initial_state_v2(out, "none", None)["burning"] == [STOVE]
    after = burns(burning=[STOVE], inherited=out, release="none", things=PLAIN)
    assert not rules(after) and after["states"][0]["place"]["condition"] == "burned at The bed, the fire there is out"  # still told there


@pytest.mark.parametrize("words", ["", "ablaze"])
def test_a_fire_that_went_out_is_not_lit_again_by_the_next_entry(words):
    out = burns(fire_ev("extinguish", STOVE), burning=[STOVE], things=[thing(STOVE)])["effectiveExit"]
    again = burns(burning=[STOVE], inherited=out, release="none", things=[thing(STOVE, condition=words)])
    assert ("ENTRY_DEPARTURE", "integrity", None) in rules(again) and again["status"] == "review" and not fires(again["states"][0])
    assert again["states"][0]["props"][STOVE]["condition"] == "burned, the fire is out"
    new = burns(burning=[STOVE], inherited=burns(burning=[], things=[thing(STOVE)])["effectiveExit"], release="none", things=[thing(STOVE, condition=words)])
    assert not fires(new["states"][0]) and new["states"][0]["props"][STOVE]["condition"] == "" and new["status"] == "review"
    assert not rules(burns(fire_ev("burn", STOVE), burning=[], inherited=out, release="none", things=[thing(STOVE)]))


def test_an_unknown_fire_is_recorded_and_a_reply_with_no_such_list_is_as_it_was():
    assert rules(burns(burning=["I_GHOST"], things=[thing(STOVE)])) == [("FIRE_UNKNOWN", "record", None)]
    g = staged([shot("A", [fire_ev("burn", IN), fire_ev("extinguish", IN), fire_ev("burn", STOVE)])])
    g["scene"]["entry"]["props"] = [thing(STOVE)]
    result, _ = walked(g, settle=False)
    assert "fires" not in result["effectiveExit"] and result["effectiveExit"]["place"]["condition"] == "burned"
    assert rules(result) == [("UNKNOWN_ENTITY", "integrity", "A")]


@pytest.mark.parametrize("words", ["the desk and chairs near the stove are on fire", "flames climb the far wall", "a stovepipe burning red"])
def test_words_about_something_else_do_not_go_with_a_listed_fire(words):
    result = burns(fire_ev("extinguish", STOVE), burning=[STOVE], place=words, things=[thing(STOVE, description="iron stove by the wall")])
    assert result["effectiveExit"]["place"]["condition"] == words and "FIRE_WORDS_LEFT" in [r[0] for r in rules(result)]


def test_words_about_two_fires_do_not_outlive_the_first_that_goes_out():
    result = burns(fire_ev("extinguish", STOVE), burning=[STOVE, CURTAIN], place="the curtain and the stove are burning, wet floor", things=[thing(STOVE), thing(CURTAIN)])
    end = result["effectiveExit"]
    assert end["place"]["condition"] == "wet floor" and end["props"][CURTAIN]["condition"] == "burning" and fires(end) == [CURTAIN]
    assert end["props"][STOVE]["condition"] == "burned, the fire is out" and rules(result) == [("FIRE_WORDS_GONE", "record", "A")]


def test_a_fire_no_event_lit_may_be_repaired_by_taking_it_off_or_by_lighting_it():
    out = burns(burning=[], things=[thing(STOVE)])["effectiveExit"]

    def reply(lit, *events):
        g = staged([shot("A", list(events)), shot("B")])
        g["scene"]["entry"].update(props=[thing(STOVE)], burning=lit)
        return fp.settled(g)
    first = reply([STOVE])
    result = v2.evaluate_scene(scene_input(first, "S1", release="none", with_room=False, with_beats=False), out)
    found = [f for f in result["findings"] if f["level"] == "integrity" and f["entity"] == STOVE]
    sent = [{"code": f["rule"], "shot_id": f["shot"], "message": f["message"]} for f in found]
    lights = fire_ev("burn", STOVE, timing="before")

    def ok(second):
        return v2.verify_repair(first, second, sent, v2.derive_room(None), findings=found)["ok"]
    assert found and ok(reply([])) and ok(reply([], lights))
    assert not ok(reply([STOVE, BED])) and not ok(reply([], fire_ev("burn", BED, timing="before"))) and not ok(reply([], lights, ev("sit", VISITOR)))


@pytest.mark.parametrize("target,burning,ok", [(STOVE, [STOVE], True), (STOVE, [STOVE, BED], False), (IN, [STOVE], False), (IN, [], False), ((STOVE, BED), [STOVE, BED], False)])
def test_a_repair_may_add_to_what_burns_only_the_fire_it_puts_out(target, burning, ok):
    def reply(at, lit):
        g = staged([shot("A", [fire_ev("extinguish", x) for x in (at if isinstance(at, tuple) else (at,))])])
        g["scene"]["entry"].update(props=[thing(STOVE)], burning=lit)
        return fp.settled(g)
    first, second = reply(IN, []), reply(target, burning)
    result = v2.evaluate_scene(scene_input(first, "S1", release="all", with_room=False, with_beats=False), None)
    sent = [{"code": v["code"], "shot_id": v["shot_id"], "message": v["message"]} for v in result["violations"]]
    assert v2.verify_repair(first, second, sent, v2.derive_room(None), findings=result["findings"])["ok"] is (ok or second == first)
    assert not v2.verify_repair(reply(STOVE, [STOVE]), reply(STOVE, []), sent, v2.derive_room(None), findings=result["findings"])["ok"]


# an injury somebody has as the scene starts

HURT = {"text": "left leg broken", "kind": "physical", "until": None}
TIRED = {"text": "out of breath", "kind": "temporary", "until": "action"}


def hurt(*parts, events=(), inherited=None, release="all"):
    """The host has ``parts`` as the scene starts; the text of the scene is P1 and P2."""
    g = fp.settled(staged([shot("A"), shot("B", list(events))], people=[{**char(HOST, IN), "conditions": list(parts)}, char(VISITOR, OUT)]))
    return v2.evaluate_scene({**scene_input(g, "S1", release=release, with_room=False, with_beats=False), "beats": WOUND_BEATS}, inherited), g


WOUND_BEATS = [{"beat_id": "B1", "source_refs": ["P1", "P2"], "actor_refs": [HOST]}]
BREAKS = ev("injure", HOST, detail="left leg broken", refs=["P2"])


CUT = ev("injure", HOST, detail="cut lip", refs=["P2"])
BY_ANOTHER = {**BREAKS, "actor": VISITOR, "target": HOST}


def looks(state, who=HOST):
    return [p["text"] for p in state["characters"][who]["conditions"]]


def lit(g):
    g["scene"]["entry"]["burning"] = []  # as every reply to the schema has it
    return g


def held_injuries(result):
    return [f for f in result["findings"] if f["rule"] == "PHYSICAL_WITHOUT_EVIDENCE"]


@pytest.mark.parametrize("told,events,there", [
    (["P1"], [], True), (["P1", "P2"], [], True), (["P1"], [CUT], True), (["P2"], [{**BREAKS, "target": VISITOR}], True),
    ([], [], False), (["P9"], [], False), (["P1", "P9"], [], False), ("P1", [], False), (None, [], False),
    # it happens in shot B: not there from the start, whatever the entry says
    (["P1"], [BREAKS], False), (["P2"], [CUT], False), (["P1"], [{**BREAKS, "actor": VISITOR, "target": HOST, "detail": "Left leg  broken."}], False),
])
def test_an_injury_there_from_the_start_is_shown_when_the_scene_s_own_text_tells_of_it(told, events, there):
    result, g = hurt({**HURT, "told_in": told}, events=events)
    assert looks(result["states"][0]) == (["left leg broken"] if there else [])
    assert [(f["level"], f["evidence"]["source_refs"]) for f in result["findings"] if f["rule"] == "INJURY_TOLD"] == ([("record", told)] if there else [])
    assert (not held_injuries(result)) is there and result["status"] == ("accepted" if there else "review")
    if there:
        assert result["states"][0]["characters"][HOST]["conditions"] == [{"text": "left leg broken", "kind": "physical", "source": {"source_refs": told}}]
    assert "told_in" not in json.dumps([result["states"], result["effectiveExit"], result["reader"]["entry"]])


def test_it_goes_on_into_the_next_scene_and_no_other_kind_is_proved_by_it():
    out = hurt({**HURT, "told_in": ["P1"]})[0]["effectiveExit"]
    assert looks(hurt(HURT, inherited=out, release="none")[0]["effectiveExit"]) == ["left leg broken"]
    # and one the scene before did not leave is taken, and a person can see it
    calm = hurt()[0]["effectiveExit"]
    assert [f["rule"] for f in hurt({**HURT, "told_in": ["P1"]}, inherited=calm, release="none")[0]["findings"]] == ["INJURY_TOLD"]
    old = {**HURT, "kind": "permanent", "told_in": ["P1"]}
    result, _ = hurt(old)
    assert looks(result["states"][0]) == [] and [f["rule"] for f in result["findings"]] == ["PERMANENT_WITHOUT_EVIDENCE"]


def test_told_in_is_kept_only_where_it_says_something_and_is_shown_back_everywhere():
    written = [{**HURT, "told_in": ["P1"]}, {**TIRED, "told_in": []}]
    _, g = hurt(*written)
    kept = g["scene"]["entry"]["characters"][0]["conditions"]
    assert kept == [written[0], TIRED] and fp.as_asked(g)["scene"]["entry"]["characters"][0]["conditions"] == written


@pytest.mark.parametrize("told,parts,events,ok", [
    ([], [{**HURT, "told_in": ["P1"]}, TIRED], [], True),
    ([], [{**HURT, "text": "broken left leg", "told_in": ["P1"]}, TIRED], [], True),
    ([], [TIRED], [BREAKS], True), ([], [TIRED], [BY_ANOTHER], True),
    ([], [HURT, TIRED], [BREAKS], True),
    ([], [TIRED], [], False),  # only gone
    ([], [], [BREAKS], False), ([], [HURT], [BREAKS], False),  # and with it what nobody asked about
    ([], [TIRED], [{**BREAKS, "target": VISITOR}], False),
    ([], [{**HURT, "kind": "temporary", "told_in": ["P1"]}, TIRED], [], False),
    ([], [{**HURT, "text": "leg hurts"}, TIRED], [], False),
    ([], [{**HURT, "told_in": ["P1"]}], [], False),  # nobody asked about the other condition
    ([], [{**HURT, "told_in": ["P1"]}, {**HURT, "text": "cut lip", "told_in": ["P1"]}, TIRED], [], False),
    ([], [{**HURT, "told_in": ["P1"]}, TIRED], [ev("sit", VISITOR)], False),
])
def test_a_repair_may_say_where_an_injury_is_told_or_stage_it_and_nothing_else(told, parts, events, ok):
    def reply(parts, events=()):
        return lit(hurt(*parts, events=events)[1])
    first = reply([{**HURT, "told_in": told}, TIRED])
    result = v2.evaluate_scene({**scene_input(first, "S1", release="all", with_room=False, with_beats=False), "beats": WOUND_BEATS}, None)
    found = held_injuries(result)
    assert len(found) == 1 and "told_in" in found[0]["message"]
    sent = [{"code": f["rule"], "shot_id": f["shot"], "message": f["message"]} for f in found]
    second = reply(parts, events)
    assert v2.verify_repair(first, second, sent, v2.derive_room(None), WOUND_BEATS, findings=found)["ok"] is ok
    assert v2.verify_repair(first, second, sent, v2.derive_room(None), WOUND_BEATS,
                            findings=[{**f, "entity": VISITOR} for f in found])["ok"] is False


def test_an_injury_told_twice_may_be_left_to_its_event():
    first, second = (lit(hurt(*p, events=[BREAKS])[1]) for p in ([{**HURT, "told_in": ["P2"]}], []))
    result = v2.evaluate_scene({**scene_input(first, "S1", release="all", with_room=False, with_beats=False), "beats": WOUND_BEATS}, None)
    found = held_injuries(result)
    assert "tell it once" in found[0]["message"]
    assert v2.verify_repair(first, second, [{"code": found[0]["rule"]}], v2.derive_room(None), WOUND_BEATS, findings=found)["ok"]
    # or the event, whoever did it, to the entry
    first, second = (lit(hurt({**HURT, "told_in": ["P2"]}, events=e)[1]) for e in ([BY_ANOTHER], []))
    result = v2.evaluate_scene({**scene_input(first, "S1", release="all", with_room=False, with_beats=False), "beats": WOUND_BEATS}, None)
    assert v2.verify_repair(first, second, [{"code": found[0]["rule"]}], v2.derive_room(None), WOUND_BEATS, findings=held_injuries(result))["ok"]


@pytest.mark.parametrize("was,now,ok", [
    ([CUT], [CUT], False), ([CUT], [{**CUT, "detail": "split lip"}], False), ([CUT], [], False),
    ([CUT], [CUT, BREAKS], True), ([BREAKS], [BREAKS], True), ([BY_ANOTHER], [BY_ANOTHER], True),
])
def test_an_injury_is_taken_out_only_for_an_event_that_tells_of_it(was, now, ok):
    first, second = lit(hurt({**HURT, "told_in": []}, events=was)[1]), lit(hurt(events=now)[1])
    result = v2.evaluate_scene({**scene_input(first, "S1", release="all", with_room=False, with_beats=False), "beats": WOUND_BEATS}, None)
    assert v2.verify_repair(first, second, [{"code": "PHYSICAL_WITHOUT_EVIDENCE"}], v2.derive_room(None), WOUND_BEATS,
                            findings=held_injuries(result))["ok"] is ok


def verified(first, second):
    result = v2.evaluate_scene({**scene_input(first, "S1", release="all", with_room=False, with_beats=False), "beats": WOUND_BEATS}, None)
    return v2.verify_repair(first, second, [{"code": "PHYSICAL_WITHOUT_EVIDENCE"}], v2.derive_room(None), WOUND_BEATS, findings=held_injuries(result))["ok"]


def test_two_events_that_tell_of_one_injury_do_not_pay_for_another():
    lip = {**HURT, "text": "cut lip", "told_in": ["P2"]}
    events = [CUT, {**CUT, "detail": "black eye"}]
    first = lit(hurt({**HURT, "told_in": []}, lip, events=events)[1])
    assert not verified(first, lit(hurt(events=events)[1])) and verified(first, lit(hurt({**HURT, "told_in": ["P1"]}, events=events)[1]))
    both = lit(hurt({**HURT, "told_in": ["P2"]}, lip, events=[CUT])[1])  # nor one event for two
    assert not verified(both, lit(hurt(events=[CUT])[1])) and verified(both, lit(hurt(events=[CUT, BREAKS])[1]))


def test_what_somebody_else_does_is_not_touched_in_the_name_of_an_injury():
    """Shot B is not named: only the event that tells of the injury at the start may come or go there with an actor nobody named."""
    lip = {**CUT, "actor": VISITOR, "target": HOST}
    told = lit(hurt({**HURT, "told_in": ["P1"]})[1])
    assert not verified(lit(hurt({**HURT, "told_in": []}, events=[lip])[1]), told)  # another injury
    first = lit(hurt({**HURT, "told_in": []})[1])
    assert verified(first, told)
    assert not verified(first, lit(hurt({**HURT, "told_in": ["P1"]}, events=[{**CUT, "actor": VISITOR, "target": VISITOR}])[1]))


def test_the_same_injury_under_a_person_s_other_id_or_with_a_full_stop_is_told_by_its_event():
    result, _ = hurt({**HURT, "text": "left leg broken.", "told_in": ["P1"]}, events=[{**BREAKS, "detail": "left leg broken."}])
    assert held_injuries(result) and looks(result["states"][0]) == []
    g = hurt({**HURT, "told_in": ["P1"]}, events=[{**BREAKS, "target": VISITOR}])[1]
    scene = {**scene_input(g, "S1", release="all", with_room=False, with_beats=False), "beats": WOUND_BEATS}
    assert held_injuries(v2.evaluate_scene(scene, None, people={HOST: "one", VISITOR: "one"}))
    assert not held_injuries(v2.evaluate_scene(scene, None, people={HOST: "one", VISITOR: "two"}))


def test_somebody_who_comes_in_hurt_brings_it_from_the_entry():
    out = hurt()[0]["effectiveExit"]
    out["characters"][HOST]["present"] = False
    g = hurt({**HURT, "told_in": ["P1"]}, events=[ev("enter", HOST, to=IN, refs=["P2"])])[1]
    g["scene"]["entry"]["characters"][0]["present"] = False
    result = v2.evaluate_scene({**scene_input(g, "S1", release="none", with_room=False, with_beats=False), "beats": WOUND_BEATS}, out)
    assert looks(result["effectiveExit"]) == ["left leg broken"] and result["effectiveExit"]["characters"][HOST]["present"]
    assert result["status"] == "accepted" and "INJURY_TOLD" in [f["rule"] for f in result["findings"]]


def test_a_person_s_other_finding_is_repaired_with_the_injury():
    out = hurt()[0]["effectiveExit"]
    def reply(zone, told):
        g = lit(hurt({**HURT, "told_in": told})[1])
        g["scene"]["entry"]["characters"][0]["zone"] = zone
        return g
    first = reply(BED, [])
    result = v2.evaluate_scene({**scene_input(first, "S1", release="none", with_room=False, with_beats=False), "beats": WOUND_BEATS}, out)
    found = [f for f in result["findings"] if f["level"] == "integrity"]
    assert {f["rule"] for f in found} >= {"ENTRY_DEPARTURE", "PHYSICAL_WITHOUT_EVIDENCE"}
    sent, paragraphs = [{"code": f["rule"]} for f in found], [{"id": "P1", "text": HOST}]

    def ok(second, findings=found):
        return v2.verify_repair(first, second, sent, v2.derive_room(None), WOUND_BEATS, findings=findings, paragraphs=paragraphs)["ok"]
    assert ok(reply(IN, ["P1"])) and not ok(reply(IN, ["P1"]), held_injuries(result))


def test_a_refused_refinement_is_not_let_in_by_the_other_way():
    out = hurt({**HURT, "told_in": ["P1"]})[0]["effectiveExit"]
    g = hurt({**HURT, "text": "leg in a splint", "refines": "left leg broken", "source_refs": ["P1"], "told_in": ["P1"]})[1]
    scene = {**scene_input(g, "S1", release="none", with_room=False, with_beats=False), "beats": WOUND_BEATS}
    assert held_injuries(v2.evaluate_scene(scene, out, refinements={})) and not held_injuries(v2.evaluate_scene(scene, out))


def test_without_the_new_fields_an_unproven_injury_is_as_it_was():
    result, g = hurt(HURT)
    (found,) = held_injuries(result)
    assert not [f for f in result["findings"] if f["rule"] == "INJURY_TOLD"]
    assert found["message"] == f"{HOST} is staged 'left leg broken' (physical) with no evidence" and list(found["evidence"]) == ["item"]
    second = hurt(events=[BREAKS])[1]
    assert not v2.verify_repair(g, second, [{"code": found["rule"]}], v2.derive_room(None), WOUND_BEATS, findings=[found])["ok"]


# a note against the state

CHEST = "I_WARDROBE"  # any thing


def noted(*notes, events=(), people=None, things=None):
    rows = [{"entity_id": None, "why": "no_field", "timing": "before", "replaces": None, **n} for n in notes]
    g = staged([shot("A"), {**shot("B", list(events)), "not_staged": rows}], people=people or [char(HOST, IN), char(VISITOR, BED)])
    g["scene"]["entry"]["props"] = things or [thing(CHEST, zone=OUT)]
    return walked(g)[0]


def notes_of(result):
    return [(f["rule"], f["level"], f["entity"], f["attribute"]) for f in result["findings"] if f["rule"].startswith("NOTE_")]


@pytest.mark.parametrize("note", [
    {"entity_id": CHEST, "what": "loaded onto the van outside", "replaces": "place"},
    {"entity_id": CHEST, "what": "loaded onto the van outside", "replaces": "place", "timing": "unclear"},
])
def test_a_thing_a_note_has_elsewhere_stays_where_it_is_recorded_and_is_held_for_review(note):
    result = noted(note)
    assert notes_of(result) == [("NOTE_AGAINST_STATE", "integrity", CHEST, "place")] and result["status"] == "review"
    assert result["states"][1]["props"][CHEST]["zone"] == OUT == result["effectiveExit"]["props"][CHEST]["zone"]
    [item] = [i for i in result["reviewItems"] if i["rules"] == ["NOTE_AGAINST_STATE"]]
    assert item["staged"] == note["what"] and item["answers"] == ["keep_inherited", "restage"]
    [found] = [f for f in result["findings"] if f["rule"] == "NOTE_AGAINST_STATE"]
    assert found["evidence"]["recorded"]["zone"] == OUT and found["evidence"]["staged"] == note["what"]


def test_a_thing_that_leaves_the_scene_can_be_written_and_then_nothing_speaks_against_it():
    carried = [ev("pick_up", HOST, target=CHEST, timing="before"), ev("put_down", HOST, target=CHEST, timing="before")]
    result = noted({"entity_id": CHEST, "what": "rides on the van outside", "replaces": "place"}, events=carried, things=[thing(CHEST, zone=IN)])
    chest = result["states"][1]["props"][CHEST]
    assert (chest["zone"], chest["holder"], chest["unplaced"]) == (None, None, True) and not notes_of(result) and result["status"] == "accepted"


def test_kneeling_is_an_event_and_a_note_that_says_it_alone_is_held_for_review():
    told = noted(events=[ev("kneel", HOST, timing="before")])
    assert told["states"][1]["characters"][HOST]["posture"] == "kneeling" and not rules(told)
    result = noted({"entity_id": HOST, "what": "kneels at the visitor's side"})
    assert notes_of(result) == [("NOTE_AGAINST_STATE", "integrity", HOST, "posture")]
    assert result["states"][1]["characters"][HOST]["posture"] == "standing"
    after = noted({"entity_id": HOST, "what": "kneels at the visitor's side"}, events=[ev("kneel", HOST, timing="before")])
    assert not notes_of(after)


def test_kneeling_is_told_as_an_action_and_shown_in_the_first_picture():
    people = [char(HOST, IN), char(VISITOR, BED)]
    g = fp.settled(staged([shot("A", [ev("kneel", HOST)], in_frame=framed(HOST)), shot("B", in_frame=framed(HOST))], people=people))
    kept = v2.scene_record(g, v2.evaluate_scene(scene_input(g, "S1", release="all", with_room=False, with_beats=False), None))["graph"]
    names = {HOST: "Host", VISITOR: "Visitor"}
    assert "C_HOST_PRESENT kneels down" in sg.compile_staging(kept, "A", names) and "kneeling" in sg.compile_staging(kept, "B", names)


@pytest.mark.parametrize("what,timing,events,found", [
    ("무릎을 꿇고 있다", "before", (), True), ("sits on the crate", "under_way", (), True), ("lies on the floor", "during", (), True),
    ("sits on the crate", "during", [ev("sit", HOST)], False),                 # the end of the shot has it
    ("sits on the crate", "before", [ev("sit", HOST)], True),                  # its first picture has not
    ("stands with folded arms", "before", (), False), ("leaning on the wall", "before", (), False),
    ("not sitting any more", "before", (), False), ("tries to sit", "during", (), False), ("sits", "unclear", (), False),
    ("helps C_VISITOR_PRESENT who sits", "during", (), False), ("lifts the sitting C_VISITOR_PRESENT", "during", (), False),
    ("lies to the guard about the key", "before", (), False), ("a cat sits on their lap", "before", (), False), ("watches the seated crowd", "before", (), False),
    ("was sitting until now", "before", (), False), ("the letter lies under one foot", "before", (), False), ("앉은 고양이를 안고 있다", "before", (), False),
    ("lying about the money", "before", (), False), ("sat on by the cat", "before", (), False), ("stands accused", "before", (), False), ("running water over the hands", "before", (), False), ("seated figure in the arms", "before", (), False),
    ("무릎을 꿇은 남자를 붙잡다", "before", (), False), ("고양이가 앉아 있다", "before", (), False), ("의자에 앉아 있다", "before", (), True),
])
def test_a_posture_is_read_only_when_it_is_the_persons_own_and_said_for_sure(what, timing, events, found):
    assert ("NOTE_AGAINST_STATE" in [n[0] for n in notes_of(noted({"entity_id": HOST, "what": what, "timing": timing}, events=events))]) is found


@pytest.mark.parametrize("what", ["helps her stand up", "runs a hand through the hair", "folds the umbrella stand", "서서히 다가간다"])
def test_of_somebody_who_sits_neither(what):
    assert "NOTE_AGAINST_STATE" not in [n[0] for n in notes_of(noted({"entity_id": HOST, "what": what}, people=[char(HOST, IN, posture="sitting"), char(VISITOR, BED)]))]


def test_what_cannot_be_checked_is_recorded_and_holds_nothing_back():
    gone = [char(HOST, IN), char(VISITOR, None, present=False)]
    result = noted({"entity_id": CHEST, "what": "tipped onto one corner"}, {"entity_id": VISITOR, "what": "sits on the wall"}, {"what": "steam in the air"},
                   {"entity_id": HOST, "what": "a cat sits on their lap"}, people=gone)
    assert notes_of(result) == [("NOTE_UNVERIFIED", "record", CHEST, "state"), ("NOTE_UNVERIFIED", "record", VISITOR, "posture"),
                                ("NOTE_UNVERIFIED", "record", HOST, "posture")] and result["status"] == "accepted"


@pytest.mark.parametrize("note", [
    {"entity_id": DOOR, "what": "wide open", "replaces": "condition"}, {"entity_id": IN, "what": "under water", "replaces": "condition"},
    {"entity_id": None, "what": "somebody has already left", "replaces": "presence"}, {"entity_id": "I_NOTHING", "what": "pulled away", "replaces": "place"},
    {"entity_id": VISITOR, "what": "has left", "replaces": "presence", "timing": "unclear"},
    *[{"entity_id": HOST, "what": w, "replaces": "posture"} for w in ("has fallen to the floor", "바닥에 넘어져 있다", "dropped to one knee", "stretched out on the bed", "is upright again", "in an odd heap", "기어이 일어났다",
                                                                          "leaves the chair, bag slung over a shoulder", "carried on, then got up")],
])
def test_whatever_the_reply_itself_calls_untrue_is_held(note):
    """The review's H2: a door, a part of the place, somebody or something unnamed, and a note whose timing is unclear."""
    result = noted(note)
    assert [n[:2] for n in notes_of(result)] == [("NOTE_AGAINST_STATE", "integrity")] and result["status"] == "review"


@pytest.mark.parametrize("change,asked", [
    ({}, False), ({"timing": "during"}, False), ({"entity_id": VISITOR, "what": "어느 방에 있는지 글에 없다"}, False),
    ({"what": "has already gone out of the room, the text does not say when"}, False),   # it may be a real contradiction: still held
    ({"why": "no_field"}, True),                                                  # it tells where, and the scene has it otherwise
    ({"entity_id": CHEST, "what": "gone, nobody knows where to"}, True),          # that can be written: taken by "unknown"
    ({"entity_id": None}, True), ({"replaces": "presence"}, True), ({"replaces": "posture", "what": "sits on the crate"}, True),
])
def test_where_a_person_is_when_the_text_leaves_it_open_is_for_a_person_to_say(change, asked):
    """Found on the paid smoke test of 2026-12-25: somebody only heard "from the next room", where two rooms are next to it."""
    result = noted({"entity_id": HOST, "what": "which of the two rooms the voice comes from", "why": "unclear", "replaces": "place", **change})
    assert [n[:2] for n in notes_of(result)] == [("NOTE_AGAINST_STATE" if asked else "NOTE_WITHOUT_FIELD", "integrity")]
    assert result["status"] == "review" and [i["answers"] for i in result["reviewItems"]] == [["keep_inherited", "restage"]]
    [found] = [f for f in result["findings"] if f["rule"].startswith("NOTE_")]
    assert ("leaves the place open" in found["message"]) is (not asked)


@pytest.mark.asyncio
async def test_a_place_left_open_costs_no_second_call_and_stays_held():
    open_ = {"entity_id": HOST, "what": "which room this is", "timing": "before", "why": "unclear", "replaces": "place"}
    for note, calls in ((open_, 1), ({**open_, "why": "no_field"}, 2)):
        record, _sent = await repaired(([], [note]), ([], [note]), calls=calls)
        assert record["repaired"] is (calls == 2) and record["stateValidation"]["status"] == "review"


@pytest.mark.asyncio
async def test_a_repair_does_not_get_away_by_calling_the_place_unclear():
    """The review's M1 of 2026-12-25: moved somewhere else, and the note kept as one the text leaves open."""
    note = {"entity_id": HOST, "what": "by the bed", "timing": "before", "why": "no_field", "replaces": "place"}
    record, _sent = await repaired(([], [note]), ([ev("move", HOST, to=BED, **P1)], [{**note, "why": "unclear"}]))
    assert record["stateValidation"]["status"] == "review"


def test_two_notes_against_one_person_are_two_questions():
    result = noted({"entity_id": HOST, "what": "sits on the crate"}, {"entity_id": HOST, "what": "lies on the rug", "timing": "under_way"})
    assert len(notes_of(result)) == 2 and sorted(i["staged"] for i in result["reviewItems"]) == ["lies on the rug", "sits on the crate"]


def test_the_condition_of_the_place_can_be_spoken_against():
    assert notes_of(noted({"what": "the dust has settled", "replaces": "condition"})) == [("NOTE_AGAINST_STATE", "integrity", None, "condition")]


NOTE = {"entity_id": HOST, "what": "kneels", "timing": "before", "why": "no_field"}
P1 = {"timing": "before", "refs": ["P1"]}


@pytest.mark.parametrize("events,notes,ok", [
    ([ev("kneel", HOST, **P1)], [], True), ([ev("kneel", HOST, **P1)], [NOTE], True),
    ([], [], False), ([], [{**NOTE, "timing": "unclear"}], False), ([], [{**NOTE, "entity_id": None}], False), ([], [{**NOTE, "what": "is close to the floor"}], False),
    ([ev("kneel", VISITOR, **P1)], [], False), ([ev("sit", HOST, **P1)], [], False), ([ev("kneel", HOST, timing="during", refs=["P1"])], [], False),
    ([ev("kneel", HOST, timing="before", refs=["P9"])], [], False),
])
@pytest.mark.asyncio
async def test_only_a_repair_that_writes_the_change_answers_the_note(events, notes, ok):
    """The review's H1, through the staging step itself: a note that is only gone, reworded, or answered for somebody else leaves the
    first reply standing and held."""
    record, sent = await repaired(([], [NOTE]), (events, notes))
    assert [v["code"] for v in sent[1]["violations"]] == ["NOTE_AGAINST_STATE"]
    assert_answered(record, ok)
    if ok:
        assert record["stateValidation"]["repairs"]["model"]["answeredNotes"] == [
            {"shot": "B", "entity": HOST, "attribute": "posture", "note": "kneels", "now": {HOST: {"posture": "kneeling"}}}]
    assert v2.effective_states(record["graph"])[0][1]["characters"][HOST]["posture"] == ("kneeling" if ok else "standing")


def assert_answered(record, ok):
    held = "NOTE_AGAINST_STATE" in [f["rule"] for f in record["stateValidation"]["findings"]]
    assert record["stateValidation"]["repairs"]["model"]["accepted"] is ok and held is (not ok)
    assert record["stateValidation"]["status"] == ("accepted" if ok else "review")


PICKS = ev("pick_up", HOST, target="P", refs=["P1"])
HELD = {"entity_id": "P", "what": "in the host's hand", "timing": "during", "why": "no_field", "replaces": "holder"}
LEFT = {"entity_id": None, "what": "the visitor has left", "timing": "during", "why": "no_field", "replaces": "presence"}
LEAVES = ev("exit", VISITOR, target=DOOR, refs=["P1"])


@pytest.mark.parametrize("first,second,ok", [
    (([PICKS], [HELD]), ([PICKS], []), False),                         # perhaps its own event says it; that is a person's to see
    (([ev("move", HOST, to=BED, refs=["P1"])], [{**HELD, "entity_id": HOST, "what": "stays in the corridor", "replaces": "place"}]),
     ([ev("move", HOST, to=BED, refs=["P1"])], []), False),            # the third review's A1: gone, and nothing changed
    (([], [HELD]), ([], []), False), (([], [HELD]), ([PICKS], []), True),
    (([], [LEFT]), ([LEAVES], []), True), (([], [LEFT]), ([], []), False),  # nobody named: anybody's change is an answer
    (([PICKS], [{**HELD, "replaces": "place", "entity_id": "C_NOBODY"}]), ([PICKS], []), False),
])
@pytest.mark.asyncio
async def test_a_note_an_event_of_its_shot_answers(first, second, ok):
    record, _sent = await repaired(first, second)
    assert_answered(record, ok)
    if ok and first[1] == [LEFT]:
        [told] = record["stateValidation"]["repairs"]["model"]["answeredNotes"]
        assert told["entity"] is None and set(told["now"]) == {VISITOR}  # who did change is told


async def repaired(first, second, burning=None, calls=2):
    from app.core import rc3_staging

    def reply(ev_, notes_):
        g = staged([shot("A", in_frame=BOTH), {**shot("B", ev_, in_frame=BOTH), "not_staged": notes_}], people=[char(HOST, IN), char(VISITOR, IN)])
        g["scene"]["entry"]["props"] = [thing("P")]
        return g if burning is None else lit(g)
    sent = []

    async def call_pass(payload, _scene, attempt):
        sent.append(payload)
        return fp.settled(reply(*(first if attempt == 1 else second)))
    beats = [{"beat_id": f"B{i}", "kind": "action", "actor_refs": [HOST], "text": "x", "source_refs": ["P1"]} for i in "AB"]
    got = await rc3_staging.stage_scenes(
        script={"scenes": [{"scene_id": "S1", "location_ref": "L", "beats": beats}]},
        direction={"shots": [{"scene_id": "S1", "shot_id": i, "primary_beat_ids": [f"B{i}"]} for i in "AB"]},
        assets=[], paragraphs=[{"id": "P1", "text": "x"}], call_pass=call_pass, model={"provider": "none", "model": "none"},
        v4=rc3_staging.V4Staging(rooms={}, unavailable=frozenset(), enforcement=None), first_picture=True)
    assert len(sent) == calls
    return got["S1"], sent


def test_an_unnamed_shot_may_not_change_for_a_note():
    first = fp.settled(staged([shot("A"), {**shot("B"), "not_staged": [NOTE]}]))
    second = fp.settled(staged([shot("A", [ev("kneel", HOST, refs=["P1"])]), shot("B")]))
    sent = [{"code": "NOTE_AGAINST_STATE", "shot_id": "B", "message": "x"}]
    assert not v2.verify_repair(first, second, sent, v2.derive_room(None), None, findings=[])["ok"]


def test_the_new_rules_are_not_in_the_lists_the_app_serves():
    assert not fp.GATES & (v2.INTEGRITY | v2.NOT_ACCEPTABLE) and fp.GATES <= v2._GATING and fp.GATES <= v2._NEVER_ACCEPTED


@pytest.mark.parametrize("told,ok", [(["P1"], True), (["P9"], False), ([], False)])
@pytest.mark.asyncio
async def test_the_staging_step_shows_the_injury_once_its_paragraph_is_named(told, ok, monkeypatch):
    make = globals()["staged"]

    def once(refs):
        def reply(shots, people=None):
            return lit(make(shots, people=[{**people[0], "conditions": [{**HURT, "told_in": refs}]}, people[1]]))
        return reply
    turns = iter(([], told))
    monkeypatch.setitem(globals(), "staged", lambda *a, **k: once(next(turns))(*a, **k))
    record, sent = await repaired(([], []), ([], []))
    assert [v["code"] for v in sent[1]["violations"]] == ["PHYSICAL_WITHOUT_EVIDENCE"]
    assert sent[1]["previous_reply"]["scene"]["entry"]["characters"][0]["conditions"] == [{**HURT, "told_in": []}]
    states, _ = v2.effective_states(record["graph"])
    assert [looks(s) for s in states] == [["left leg broken"] if ok else []] * 2
    assert [v["code"] for v in record["violations"]] == (["INJURY_TOLD"] if ok else ["PHYSICAL_WITHOUT_EVIDENCE"])


# --- a change nobody in the cast is told to do -------------------------------------------------------------------------------


BOX, NOW = "I_BOX", {"timing": "before", "refs": ["P1"]}


def changed_by(*events, lit_=True, people=None, things=None, door="closed"):
    g = staged([shot("A"), shot("B", list(events)), shot("C")], door=door, people=people or [char(HOST, IN), char(VISITOR, BED)])
    g["scene"]["entry"]["props"] = things or [thing(CHEST, zone=IN), thing(BOX, zone=IN)]
    return walked(lit(g) if lit_ else g)[0]


def where(state, pid=CHEST):
    p = state["props"][pid]
    return p["zone"], p["holder"], p["contained_in"], bool(p.get("unplaced"))


@pytest.mark.parametrize("by", ["unknown", "nobody"])
@pytest.mark.parametrize("event,now", [
    ({"verb": "pick_up"}, (None, None, None, True)), ({"verb": "put_down"}, (None, None, None, True)), ({"verb": "put_down", "to": BED}, (BED, None, None, False)),
    ({"verb": "put_down", "to": BOX}, (None, None, BOX, False)), ({"verb": "hand_over", "to": VISITOR}, (None, VISITOR, None, False)),
])
@pytest.mark.parametrize("held", [None, HOST])
def test_a_thing_is_moved_and_nobody_is_named_for_it(by, event, now, held):
    things = [thing(CHEST, **({"holder": held} if held else {"zone": OUT})), thing(BOX, zone=OUT)]  # nobody inside could reach it
    result = changed_by(ev(event["verb"], by, target=CHEST, to=event.get("to"), **NOW), things=things)
    assert where(result["states"][1]) == now and result["status"] == "accepted"
    assert ("DOER_NOT_TOLD", "record", "B") in rules(result) and (("PLACE_NOT_STATED", "record", "B") in rules(result)) is now[3]
    assert all(c["present"] for c in result["states"][1]["characters"].values())


@pytest.mark.parametrize("event,rule", [
    (ev("pick_up", "unknown", target="I_NOTHING", **NOW), "UNKNOWN_ENTITY"), (ev("put_down", "nobody", target=CHEST, to="z_nowhere", **NOW), "UNKNOWN_ZONE"),
    (ev("put_down", "nobody", target=CHEST, to=CHEST, **NOW), "CONTAINER_CYCLE"), (ev("hand_over", "unknown", target=CHEST, to="C_X", **NOW), "UNKNOWN_ENTITY"),
    (ev("injure", "unknown", target=CHEST, **NOW), "UNKNOWN_ENTITY"), (ev("close", "nobody", target=DOOR, **NOW), "ALREADY_CLOSED"),
    (ev("open", "unknown", target="no_door", **NOW), "UNKNOWN_OPENING"),
    *[(ev(v, "unknown", target=VISITOR, to=IN, **NOW), "UNKNOWN_ENTITY") for v in ("enter", "exit", "move", "sit", "kneel", "push", "hug", "turn", "block", "fall")],
])
def test_what_nobody_does_is_checked_as_ever_and_is_no_way_round_a_rule(event, rule):
    result = changed_by(event)
    assert (rule, "integrity", "B") in rules(result) and result["status"] == "review" and result["states"][1]["props"] == result["states"][0]["props"]
    assert "DOER_NOT_TOLD" not in [r[0] for r in rules(result)]


@pytest.mark.parametrize("refs,ok", [(["P1"], True), (["P9"], False), ([], False)])
def test_what_nobody_named_did_needs_its_paragraph_too(refs, ok):
    g = staged([shot("A"), shot("B", [ev("pick_up", "unknown", target=CHEST, timing="before", refs=refs)])])
    g["scene"]["entry"]["props"] = [thing(CHEST)]
    result = v2.evaluate_scene({**scene_input(fp.settled(lit(g)), "S1", release="all", with_room=False, with_beats=False), "beats": WOUND_BEATS}, None)
    assert where(result["states"][1])[3] is ok and ("CHANGE_WITHOUT_SOURCE" in [r[0] for r in rules(result)]) is (not ok)


def test_a_thing_is_given_only_to_somebody_who_is_there():
    away = [char(HOST, IN), char(VISITOR, None, present=False)]
    assert ("ACTOR_ABSENT", "integrity", "B") in rules(changed_by(ev("hand_over", "unknown", target=CHEST, to=VISITOR, **NOW), people=away))


def test_a_door_and_a_body_without_a_doer():
    result = changed_by(ev("open", "unknown", target=DOOR, **NOW), ev("injure", "nobody", target=VISITOR, detail="hand grazed", **NOW))
    assert result["states"][1]["openings"][DOOR]["position"] == "open" and result["status"] == "accepted"
    assert [c["text"] for c in result["states"][1]["characters"][VISITOR]["conditions"]] == ["hand grazed"]
    assert not result["states"][1]["characters"][HOST]["conditions"]


@pytest.mark.parametrize("verb", ["burn", "damage", "destroy", "repair", "flood"])
def test_what_happens_to_a_thing_or_the_place_by_itself(verb):
    result = changed_by(ev(verb, "nobody", target=None if verb == "flood" else CHEST, **NOW))
    state = result["states"][1]
    assert result["status"] == "accepted" and bool(state["place"]["condition"] if verb == "flood" else state["props"][CHEST]["condition"]) is (verb != "repair")


def test_without_the_new_fields_the_two_words_name_nobody():
    g = staged([shot("A"), shot("B", [ev("pick_up", "unknown", target=CHEST, refs=["P1"])])])
    g["scene"]["entry"]["props"] = [thing(CHEST)]
    assert ("UNKNOWN_ENTITY", "integrity", "B") in rules(walked(g, settle=False)[0])


def test_a_thing_in_the_air_is_in_nobodys_hand_and_lands_by_itself():
    result = changed_by(ev("put_down", HOST, target=CHEST, **NOW), ev("put_down", "nobody", target=CHEST, to=BED, refs=["P1"]), things=[thing(CHEST, holder=HOST)])
    assert where(result["states"][1]) == (None, None, None, True) and where(result["effectiveExit"]) == (BED, None, None, False) and result["status"] == "accepted"


def test_what_somebody_unknown_took_can_be_taken_up_again():
    result = changed_by(ev("pick_up", "unknown", target=CHEST, **NOW), ev("pick_up", HOST, target=CHEST, refs=["P1"]))
    assert where(result["effectiveExit"]) == (None, HOST, None, False) and result["status"] == "accepted"


def test_the_two_words_are_taken_however_they_are_written_and_shown_again_in_a_repair():
    reply = fp.settled(staged([shot("A", [ev("pick_up", " Unknown ", target=CHEST), ev("sit", HOST)])]))
    assert [e["actor"] for e in reply["scene"]["shots"][0]["events"]] == ["unknown", HOST]
    assert [e["actor"] for e in fp.as_asked(reply)["scene"]["shots"][0]["events"]] == ["unknown", HOST]


@pytest.mark.parametrize("event,said", [
    (ev("pick_up", "unknown", target=CHEST), "someone out of frame takes a trunk away"), (ev("pick_up", "nobody", target=CHEST), "a trunk is carried off"),
    (ev("put_down", "nobody", target=CHEST, to=BED), "a trunk comes to rest at The bed"), (ev("put_down", "unknown", target=CHEST), "someone out of frame puts down a trunk"),
    (ev("open", "nobody", target=DOOR), "opens with nobody in the scene touching it"), (ev("close", "unknown", target=DOOR), "someone out of frame closes"),
    (ev("hand_over", "unknown", target=CHEST, to=VISITOR), "someone out of frame gives a trunk to "), (ev("hand_over", "nobody", target=CHEST, to=VISITOR), "a trunk comes into the hands of "),
])
def test_what_nobody_does_during_a_shot_is_told_without_naming_anybody(event, said):
    g = staged([shot("A", [{**event, "source_refs": ["P1"]}], in_frame=framed(HOST, VISITOR))], door="open" if event["verb"] == "close" else "closed",
               people=[char(HOST, IN), char(VISITOR, IN)])
    g["scene"]["entry"]["props"] = [{**thing(CHEST, zone=IN), "description": "a trunk"}]
    g = fp.settled(lit(g))
    kept = v2.scene_record(g, v2.evaluate_scene(scene_input(g, "S1", release="all", with_room=False, with_beats=False), None))["graph"]
    text = sg.compile_staging(kept, "A", {HOST: "Host", VISITOR: "Visitor"})
    assert said in text and "unknown" not in text and "nobody" not in text.replace("nobody in the scene", "")


RIFLE = {"entity_id": CHEST, "what": "gone overnight, taker unknown", "timing": "before", "why": "unclear", "replaces": "place"}


@pytest.mark.asyncio
async def test_a_repair_can_say_that_a_thing_is_gone_and_name_nobody():
    """Held-out test 3, ko_04: the check asked for an event, an event had to have an actor, and the repair named somebody the text did not."""
    gone = ev("pick_up", "unknown", target="P", **NOW)
    record, sent = await repaired(([], [{**RIFLE, "entity_id": "P"}]), ([gone], []), burning=[])
    [asked] = sent[1]["violations"]
    assert '"unknown"' in asked["message"] and '"nobody"' in asked["message"]
    assert_answered(record, True)
    assert where(v2.effective_states(record["graph"])[0][1], "P") == (None, None, None, True)


CARRIED = {"entity_id": HOST, "what": "carried asleep in the visitor's arms", "timing": "during", "why": "no_field", "replaces": "posture"}


@pytest.mark.parametrize("what", [CARRIED["what"], "crouches", "아버지 품에 안겨 있다", "carried on his back", "바닥을 기어간다", "hanging from the ledge"])
def test_a_posture_no_event_could_say_is_held_and_named_as_such(what):
    result = noted({**CARRIED, "what": what})
    assert notes_of(result) == [("NOTE_WITHOUT_FIELD", "integrity", HOST, "posture")] and result["status"] == "review"
    assert "a person decides" in [f["message"] for f in result["findings"] if f["rule"] == "NOTE_WITHOUT_FIELD"][0]
    assert result["effectiveExit"]["characters"][HOST]["posture"] == "standing"


LIES, GOES = ev("lie", HOST, refs=["P1"]), ev("exit", HOST, refs=["P1"])
UPSIDE = {**CARRIED, "what": "held upside down by the ankles"}


@pytest.mark.parametrize("first,events,second,ok", [
    ([CARRIED], [], [CARRIED], True), ([CARRIED], [], [], False), ([CARRIED], [], [{**CARRIED, "replaces": None}], False),
    ([CARRIED], [LIES], [], False), ([CARRIED], [GOES], [], False),                                      # the posture changed, the note is unread
    ([CARRIED, UPSIDE], [], [CARRIED], False), ([CARRIED, UPSIDE], [], [UPSIDE, CARRIED], True), ([CARRIED], [], [UPSIDE], False),
])
@pytest.mark.asyncio
async def test_a_posture_no_event_could_say_is_not_asked_of_a_repair_and_not_lost_in_one(first, events, second, ok):
    """Alone it asks for no repair; beside something else it is still there after it, or the repair is not taken."""
    with pytest.raises(AssertionError, match="1 == 2"):
        await repaired(([], [CARRIED]), ([], []))
    record, sent = await repaired(([], [*first, HELD]), ([PICKS, *events], second))
    assert [v["code"] for v in sent[1]["violations"]] == ["NOTE_AGAINST_STATE"]
    assert record["stateValidation"]["repairs"]["model"]["accepted"] is ok and record["stateValidation"]["status"] == "review"
    assert "NOTE_WITHOUT_FIELD" in [f["rule"] for f in record["stateValidation"]["findings"]]


def test_what_nobody_does_is_no_persons_act_to_react_to():
    assert [rc3_presence._reacts("B", "B#0", [{"actor": a, **m}], HOST, people_only=True)
            for a, m in (("unknown", {"untold": True}), ("nobody", {"untold": True}), ("nobody", {}), ("system", {}), (VISITOR, {}))] == [True, False, True, False, True]


# --- a door on the move, and coming back -------------------------------------------------------------------------------------


@pytest.mark.parametrize("door,events,seen,end", [
    ("closed", [ev("open", HOST, target=DOOR, timing="under_way")], "ajar", "open"), ("open", [ev("close", HOST, target=DOOR, timing="under_way")], "ajar", "closed"),
    ("closed", [ev("open", HOST, target=DOOR)], "closed", "open"), ("closed", [ev("open", HOST, target=DOOR, timing="unclear")], "closed", "open"),
    ("closed", [ev("open", HOST, target=DOOR, timing="before"), ev("close", HOST, target=DOOR, timing="under_way")], "ajar", "closed"),
    ("closed", [ev("open", HOST, target=DOOR), ev("close", HOST, target=DOOR, timing="under_way")], "closed", "closed"),  # a second act has not begun
    ("open", [ev("open", HOST, target=DOOR, timing="under_way")], "open", "open"),                                        # refused: it is open
    ("closed", [ev("open", "nobody", target=DOOR, timing="under_way")], "ajar", "open"),
])
def test_a_door_on_the_move_is_ajar_in_the_first_picture_only(door, events, seen, end):
    result = changed_by(*[{**e, "source_refs": ["P1"]} for e in events], door=door)
    assert (result["states"][1]["openings"][DOOR]["position"], result["effectiveExit"]["openings"][DOOR]["position"]) == (seen, end)
    assert result["states"][0]["openings"][DOOR]["position"] == door and result["states"][2]["openings"][DOOR]["position"] == end


def test_a_door_on_the_move_is_as_it_was_without_the_new_fields():
    assert changed_by(ev("open", HOST, target=DOOR, timing="under_way", refs=["P1"]), lit_=False)["states"][1]["openings"][DOOR]["position"] == "closed"


@pytest.mark.parametrize("leave,back,lit_,posture", [
    ("exit", "enter", True, "standing"), ("disappear", "appear", True, "sitting"), ("exit", "enter", False, "sitting")])
def test_who_went_out_comes_back_on_their_feet(leave, back, lit_, posture):
    people = [char(HOST, IN, posture="sitting"), char(VISITOR, BED)]
    result = changed_by(ev(leave, HOST, refs=["P1"]), ev(back, HOST, to=IN, refs=["P1"]), people=people, lit_=lit_)
    assert result["effectiveExit"]["characters"][HOST]["posture"] == posture
    again = changed_by(ev(leave, HOST, refs=["P1"]), ev(back, HOST, to=IN, refs=["P1"]), ev("lie", HOST), people=people, lit_=lit_)
    assert again["effectiveExit"]["characters"][HOST]["posture"] == "lying"


def test_the_prompt_says_who_does_a_change_nobody_is_named_for():
    for words in ('actor is "unknown"', 'actor is "nobody"', "is ajar in the first picture", 'put_down by "nobody"', "is on their feet", "facing stays as it was"):
        assert words in blocks.RC3_FIRST_PICTURE_TEXT
    assert all(v in blocks.RC3_FIRST_PICTURE_TEXT.split("These two words go with")[1].split(", and with no other verb")[0] for v in fp.DONE_TO)


# the review of these fields


def judged(first, second):
    """What ``verify_repair`` says of a repair whose shot B is the one named."""
    a, b = (fp.settled(lit(staged([shot("A", x), shot("B", y)]))) for x, y in (first, second))
    for g in (a, b):
        g["scene"]["entry"]["props"] = [thing(CHEST)]
    found = v2.evaluate_scene(scene_input(a, "S1", release="all", with_room=False, with_beats=False), None)["findings"]
    return v2.verify_repair(a, b, [{"code": "NOT_HOLDING", "shot_id": "B"}], v2.derive_room(None), WOUND_BEATS, findings=found)


DROPS, TAKES = ev("put_down", HOST, target=CHEST, to=IN, refs=["P1"]), ev("pick_up", HOST, target=CHEST, refs=["P1"])
SHUTS = ev("close", HOST, target=DOOR, refs=["P1"])


@pytest.mark.parametrize("second,ok", [
    (([], [TAKES, DROPS]), True), (([], [{**DROPS, "actor": "nobody"}]), False), (([], [{**DROPS, "actor": "unknown"}]), False),
    (([], [ev("hand_over", "unknown", target=CHEST, to=HOST, refs=["P1"]), DROPS]), False),        # it makes their own act possible
    (([ev("pick_up", "nobody", target=CHEST, refs=["P1"])], []), False),                           # in another shot
    (([], [ev("open", "nobody", target=DOOR, refs=["P1"]), TAKES, DROPS]), False),
])
def test_a_repair_does_not_let_nobody_do_what_nothing_asked_about_says(second, ok):
    verdict = judged(([], [DROPS]), second)
    assert verdict["ok"] is ok and (ok or any("by somebody unnamed" in r for r in verdict["reasons"]))


def test_a_repair_may_say_that_somebody_outside_the_cast_is_unnamed():
    assert judged(([], [{**DROPS, "actor": "C_SOMEBODY"}]), ([], [{**DROPS, "actor": "unknown"}]))["ok"]


@pytest.mark.parametrize("note,moved,box", [
    ({"entity_id": CHEST, "attribute": "condition"}, CHEST, None),   # that it is torn does not say that somebody moved it
    ({"entity_id": HOST, "attribute": "holder"}, BOX, BOX),          # the box it is in, instead of the thing
])
def test_a_note_about_something_else_lets_nobody_bring_a_thing_near(note, moved, box):
    found = [{"rule": "NOT_REACHABLE", "shot": "B", "eventIndex": 0, "entity": HOST},
             {"rule": fp.AGAINST_STATE, "shot": "B", "eventIndex": None, "entity": note["entity_id"], "attribute": note["attribute"]}]
    inside = {CHEST: box, BOX: None}
    brings = {**ev("put_down", "nobody", target=moved, to=IN), fp.UNTOLD: True}
    first = [{"shot_id": "B", "events": [TAKES]}]
    assert fp.unasked(first, [{"shot_id": "B", "events": [brings, TAKES]}], found, {HOST, VISITOR}, inside) == [moved]
    late = [{"shot_id": "A", "events": [ev("put_down", HOST, target=CHEST, to=BOX)]}, *first]  # put into it only during the scene
    assert fp.unasked(late, [late[0], {"shot_id": "B", "events": [brings, TAKES]}], found, {HOST, VISITOR}, {CHEST: None, BOX: None}) == [moved]
    told = [{**found[1], "entity": moved, "attribute": "place"}]
    assert fp.unasked(first, [{"shot_id": "B", "events": [brings, TAKES]}], [found[0], *told], {HOST, VISITOR}, inside) == []


@pytest.mark.parametrize("note,event,ok", [
    ({"entity_id": "P", "what": "gone", "replaces": "place"}, ev("pick_up", "unknown", target="P", **NOW), True),
    ({"entity_id": None, "what": "somebody took it", "replaces": "place"}, ev("pick_up", "unknown", target="P", **NOW), True),
    ({"entity_id": HOST, "what": "slumped sideways over the wheel", "replaces": "posture"}, ev("pick_up", "unknown", target="P", **NOW), False),
    ({"entity_id": HOST, "what": "slumped sideways over the wheel", "replaces": "posture"}, ev("exit", HOST, **NOW), False),
])
@pytest.mark.asyncio
async def test_a_note_is_answered_by_what_it_is_about(note, event, ok, monkeypatch):
    sitting = lambda *a, **k: globals()["_staged"](*a, **{**k, "people": [char(HOST, IN, posture="sitting"), char(VISITOR, IN)]})  # noqa: E731
    monkeypatch.setitem(globals(), "_staged", staged)
    monkeypatch.setitem(globals(), "staged", sitting)
    record, _sent = await repaired(([], [{"timing": "before", "why": "no_field", **note}]), ([event], []), burning=[])
    assert_answered(record, ok)


@pytest.mark.parametrize("extra", [ev("flood", "nobody", refs=["P1"]), ev("pick_up", "unknown", target=VISITOR, refs=["P1"])])
def test_a_shot_nobody_asked_about_gets_no_change_without_a_doer(extra):
    drops = ev("put_down", HOST, target=CHEST, to=IN, refs=["P1"])
    assert not judged(([], [drops]), ([extra], [ev("pick_up", HOST, target=CHEST, refs=["P1"]), drops]))["ok"]


def test_a_name_that_is_one_of_the_two_words_is_still_that_persons():
    g = fp.settled(lit(staged([shot("A", [ev("sit", "Nobody"), ev("pick_up", "unknown", target=CHEST)])], people=[char("Nobody", IN), char("unknown", IN)])))
    assert [(e["actor"], fp.UNTOLD in e) for e in g["scene"]["shots"][0]["events"]] == [("Nobody", False), ("unknown", False)]


def test_a_thing_does_not_come_to_somebody_who_has_it():
    worn = [thing(CHEST, holder=VISITOR, carry="worn")]
    result = changed_by(ev("hand_over", "nobody", target=CHEST, to=VISITOR, **NOW), things=worn)
    assert ("HELD_BY_OTHER", "integrity", "B") in rules(result) and result["states"][1]["props"][CHEST]["carry"] == "worn"


def test_a_door_on_the_move_is_not_how_the_shot_before_ends():
    opens = ev("open", HOST, target=DOOR, timing="under_way", refs=["P1"])
    result = changed_by(opens)
    assert [s["openings"][DOOR]["position"] for s in fp.ends(result)] == ["closed", "open", "open"]
    g = staged([shot("A"), shot("B", [opens], kind="continuous")], door="closed")
    assert walked(lit(g))[0]["states"][1]["openings"][DOOR]["position"] == "closed"  # the same moment as the end of the shot before


def test_hands_that_touch_through_a_closing_door_still_do():
    g = staged([shot("A", [ev("close", HOST, target=DOOR, timing="under_way", refs=["P1"])])])
    g["scene"]["shots"][0]["contacts"] = [{"entity_id": VISITOR, "with": HOST, "how": "grips the wrist of"}]
    result = walked(lit(g))[0]
    assert result["states"][0]["contacts"] and result["states"][0]["openings"][DOOR]["position"] == "ajar" and "CONTACT_NOT_POSSIBLE" not in str(rules(result))


# who has it, or who opened it, is not told: the audit before the fourth held-out test


MISSING = {"entity_id": "P", "what": "missing, taken by somebody", "timing": "before", "why": "unclear", "replaces": "holder"}
TAKEN = ev("pick_up", "unknown", target="P", **NOW)


@pytest.mark.parametrize("what,entity,then,ok", [
    (MISSING["what"], "P", [TAKEN], True), (MISSING["what"], None, [TAKEN], True), ("사라졌다", "P", [{**TAKEN, "actor": "nobody"}], True),
    (f"given away by {HOST} or taken by {VISITOR}", "P", [TAKEN], True),
    (f"in the hand of {HOST}", "P", [TAKEN], False),                                                   # it says who has it
    (f"in the hand of {HOST}", "P", [ev("pick_up", HOST, target="P", **NOW)], True),
    (MISSING["what"], "P", [ev("put_down", "unknown", target="P", to=BED, **NOW)], False),             # moved, and nobody has it as before
    (MISSING["what"], "P", [ev("pick_up", HOST, target="P", **NOW), ev("put_down", HOST, target="P", **NOW)], False),
    (MISSING["what"], "P", [], False),
])
@pytest.mark.asyncio
async def test_a_repair_can_say_that_nobody_knows_who_has_a_thing(what, entity, then, ok):
    record, _sent = await repaired(([], [{**MISSING, "what": what, "entity_id": entity}]), (then, []))
    assert_answered(record, ok)


@pytest.mark.parametrize("what,entity,ok", [
    (f"no longer in {HOST}'s hand, somebody took it", "P", True), (f"{HOST}의 손에서 사라졌다, 누가 가져갔는지 모른다", "P", True),
    (f"no longer in {HOST}'s hand", None, True), (f"{VISITOR} has snatched it from {HOST}", "P", False),
])
@pytest.mark.asyncio
async def test_who_lost_a_thing_is_not_the_one_who_has_it(what, entity, ok, monkeypatch):
    monkeypatch.setitem(globals(), "thing", lambda pid, **kw: {**KNIFE, "prop_id": pid})
    record, _sent = await repaired(([], [{**MISSING, "what": what, "entity_id": entity}]), ([TAKEN], []))
    assert_answered(record, ok)


def answers(what, then, first=(), entity=CHEST, names=None, replaces="holder"):
    """Why the repair ``then`` is no answer to a note of that kind about a thing that lies free."""
    def walk(events, notes_):
        g = staged([shot("A"), {**shot("B", list(events)), "not_staged": notes_}])
        g["scene"]["entry"]["props"] = [thing(CHEST, zone=IN)]
        for c, name in zip(g["scene"]["entry"]["characters"], names or [HOST, VISITOR], strict=True):
            c["name"] = name
        return walked(lit(g))[0]
    return fp.unanswered(walk(first, [{**MISSING, "what": what, "entity_id": entity, "replaces": replaces}]), walk(then, []), ["A", "B"])[0]


GONE = {**TAKEN, "target": CHEST}


@pytest.mark.parametrize("what,then,more,ok", [
    (f"it is in the hand of {HOST}", [GONE], {"entity": None}, False),            # names who has it, but not the thing
    (f"in the hand of {HOST}", [], {"first": [GONE]}, False),                     # the taking only left out again
    (f"in the hand of {HOST}", [], {"first": [GONE], "entity": None}, False),
    ("in 민지's hand", [GONE], {"names": ["민", "민지"]}, False), ("with 민 or 하나", [GONE], {"names": ["민", "하나"]}, True),
    ("in Mina's hand", [GONE], {"names": ["", "Mina"]}, False), ("gone", [GONE], {"names": ["", "Mina"]}, True),
    ("no longer there", [GONE], {"replaces": "place"}, True),
])
def test_what_answers_a_note_about_a_thing_nobody_knows_the_holder_of(what, then, more, ok):
    assert (not answers(what, then, **more)) is ok


def test_a_thing_let_go_is_not_a_thing_taken():
    lets_go = ev("put_down", "unknown", target=CHEST, **NOW)
    assert answers("somebody has it", [lets_go]) and not answers("not there any more", [lets_go], replaces="place")


@pytest.mark.parametrize("what,by,held", [
    (MISSING["what"], "unknown", False), (f"given away by {HOST} or taken by {VISITOR}", "unknown", False), ("carried off by the river", "nobody", False),
    (f"in the hand of {HOST}", "unknown", True), (MISSING["what"], None, True),
])
def test_a_note_beside_a_taking_by_nobody_known_is_held_only_when_it_names_one_person(what, by, held):
    events = [ev("pick_up", by, target=CHEST, **NOW)] if by else [ev("pick_up", HOST, target=CHEST, **NOW), ev("put_down", HOST, target=CHEST, **NOW)]
    g = staged([shot("A"), {**shot("B", events), "not_staged": [{**MISSING, "entity_id": CHEST, "what": what}]}])
    g["scene"]["entry"]["props"] = [thing(CHEST, zone=IN)]
    assert [n[0] for n in notes_of(walked(lit(g))[0])] == (["NOTE_AGAINST_STATE"] if held else [])


CROSSES = ev("cross", HOST, target=DOOR, to=OUT, refs=["P1"])
FOUND_OPEN = ev("open", "unknown", target=DOOR, **NOW)


@pytest.mark.parametrize("shots,ok", [
    (([], [FOUND_OPEN, CROSSES]), True), (([], [{**FOUND_OPEN, "actor": "nobody"}, CROSSES]), True), (([], [{**FOUND_OPEN, "actor": HOST}, CROSSES]), True),
    (([], [{**FOUND_OPEN, "timing": "during"}, CROSSES]), False), (([], [{**FOUND_OPEN, "timing": "under_way"}, CROSSES]), False),
    (([], [FOUND_OPEN, CROSSES, {**SHUTS, "actor": "unknown"}]), False), (([FOUND_OPEN], [CROSSES]), False), (([], [FOUND_OPEN]), False),
    (([], [FOUND_OPEN, ev("put_down", "nobody", target=CHEST, to=OUT, **NOW), CROSSES]), False),
])
def test_a_shut_door_somebody_went_through_may_have_been_found_open(shots, ok):
    a, b = (fp.settled(lit(staged([shot("A", x), shot("B", y)], door="closed"))) for x, y in (([], [CROSSES]), shots))
    for g in (a, b):
        g["scene"]["entry"]["props"] = [thing(CHEST, zone=IN)]
    found = v2.evaluate_scene(scene_input(a, "S1", release="all", with_room=False, with_beats=False), None)["findings"]
    assert "DOOR_PASSAGE_CLOSED" in [f["rule"] for f in found]
    verdict = v2.verify_repair(a, b, [{"code": "DOOR_PASSAGE_CLOSED", "shot_id": "B"}], v2.derive_room(None), WOUND_BEATS, findings=found)
    assert verdict["ok"] is ok and (ok or any("by somebody unnamed" in r for r in verdict["reasons"]))


def test_another_door_than_the_shut_one_is_not_found_open():
    crossed = [{"rule": "DOOR_PASSAGE_CLOSED", "shot": "B", "eventIndex": 0, "entity": HOST}]
    first, other = [{"shot_id": "B", "events": [CROSSES]}], {**FOUND_OPEN, "target": "O_WINDOW", fp.UNTOLD: True, fp.AT_CUT: True}
    assert fp.unasked(first, [{"shot_id": "B", "events": [other, CROSSES]}], crossed, {HOST}, {}) == ["O_WINDOW"]


@pytest.mark.parametrize("rule,verb,ok", [("DOOR_PASSAGE_CLOSED", "open", True), ("DOOR_PASSAGE_CLOSED", "close", False), ("NOT_REACHABLE", "open", False)])
def test_only_a_door_not_open_is_found_open(rule, verb, ok):
    found = {**FOUND_OPEN, "verb": verb, fp.UNTOLD: True, fp.AT_CUT: True}
    odd = {**CROSSES, "target": ["not a name"]}  # nothing read it yet with the switch off
    said = fp.unasked([{"shot_id": "B", "events": [CROSSES]}], [{"shot_id": "B", "events": [found, CROSSES, odd]}],
                      [{"rule": rule, "shot": "B", "eventIndex": 0, "entity": HOST}], {HOST}, {})
    assert said == ([] if ok else [DOOR])


@pytest.mark.parametrize("replaces,held", [("place", False), ("holder", False), ("condition", True)])
def test_what_rests_beside_a_taking(replaces, held):
    g = staged([shot("A"), {**shot("B", [GONE]), "not_staged": [{**MISSING, "entity_id": CHEST, "what": "gone", "replaces": replaces}]}])
    g["scene"]["entry"]["props"] = [thing(CHEST, zone=IN)]
    assert [n[0] for n in notes_of(walked(lit(g))[0])] == (["NOTE_AGAINST_STATE"] if held else [])


@pytest.mark.asyncio
async def test_put_down_nowhere_answers_that_nobody_holds_it(monkeypatch):
    monkeypatch.setitem(globals(), "thing", lambda pid, **kw: {**KNIFE, "prop_id": pid})
    record, _sent = await repaired(([], [{**MISSING, "what": f"no longer in {HOST}'s hand"}]), ([ev("put_down", HOST, target="P", **NOW)], []))
    assert_answered(record, True)


def test_an_unnamed_act_of_the_first_reply_may_get_another_timing():
    a = {**FOUND_OPEN, fp.UNTOLD: True, fp.AT_CUT: True}
    b = {k: v for k, v in a.items() if k != fp.AT_CUT}
    assert fp.unasked([{"shot_id": "B", "events": [a]}], [{"shot_id": "B", "events": [b]}], [], {HOST}, {}) == []


@pytest.mark.parametrize("entity", ["P", None])
@pytest.mark.asyncio
async def test_that_somebody_lost_it_does_not_answer_who_has_it(entity, monkeypatch):
    monkeypatch.setitem(globals(), "thing", lambda pid, **kw: {**KNIFE, "prop_id": pid})
    record, _sent = await repaired(([], [{**MISSING, "what": f"{VISITOR} has it now", "entity_id": entity}]), ([TAKEN], []))
    assert_answered(record, False)
