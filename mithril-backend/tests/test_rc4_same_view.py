"""Step 6 story audit (2026-12-19), part 2, after the paid test: when the film comes back to the same people, what was
behind them is still behind them and they still look as they did. Invented places and stories only. Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.config import get_settings
from app.core import rc3_handoff_carry, rc3_place_plan
from app.core import rc3_scene_graph as sg
from app.core import rc3_world_model as wm
from app.services import rc3_neighbours as nb
from app.services import rc3_world_model as service
from app.workers.handlers import rc3_frame_generation as frame_handler
from app.workers.handlers import rc3_visual_qa_check as check
from tests import test_rc3_neighbour_redraw as redraw
from tests.test_rc3_frame_handler import env  # noqa: F401 - a fixture
from tests.test_rc3_place_plan import door, room, thing

WARD, HALL = "L_WARD", "X_HALL"


def place(wall="S", hinge="left", into=HALL, *, wide=4.0):
    """A hospital ward with a bed, a sink and a window, and the hall before its door; or any room like it."""
    plan = rc3_place_plan.read_reply({"rooms": [
        room(WARD, "ward", wide, 5.0, [thing("bed", "E", 2.5, 2.0, 1.0, 0.6), thing("sink", "W", 1.2, 0.8, 0.5, 0.9),
                                       thing("window", "N", 2.0, 1.2, 0.1, 1.2, 1.0, category="window")],
             [{"id": "by_the_door", "label": {"ko": "", "en": "by the door"}, "at": {"x": 2.0, "y": 1.0}, "match": ["by the door"]}]),
        room(HALL, "hall", 6.0, 2.0, [thing("notice board", "S", 1.5, 0.8, 0.05, 0.6, 1.2)],
             [{"id": "outside", "label": {"ko": "", "en": "outside"}, "at": {"x": 3.0, "y": 1.0}, "match": ["outside"]}]),
    ], "openings": [door("ward", WARD, HALL, wall, 1.6, hinge, into)], "notes": []},
        [{"id": WARD, "name": "ward", "notes": [], "refs": ["P0001"]}], [{"id": "P0001", "text": "The nurse waits."}], "ep1")
    record, _ = rc3_place_plan.to_world(plan, cast={"NURSE": {"height": 1.6, "name": "Ida"}, "MAN": {"height": 1.8, "name": "Otto"}})
    return {**record, "status": "approved", "placeKey": f"BG:{WARD}", "version": 1, "madeBy": wm.PLANNED}


def seen(shot_id, who="NURSE", *, size="MCU", state="open", zone="by_the_door", more=(), **extra):
    return {"shotId": shot_id, "camera": {"size": size, "angle": "eye", "toward": who},
            "inFrame": [{"entity_id": e, "screen": "center", "depth": "mid"} for e in (who, *more)],
            "people": [{"entityId": "NURSE", "name": "Ida", "zone": zone, "posture": "standing", "gaze": "MAN"},
                       {"entityId": "MAN", "name": "Otto", "zone": "outside", "posture": "standing", "gaze": "NURSE"}],
            "doors": {"ward": state}, "cameraZone": None, "fromBehind": False, **extra}


def story(*shots, scenes=None, places=None):
    return {"direction": {"shots": [
        {"shot_id": s["shotId"], "scene_id": (scenes or {}).get(s["shotId"], "SC1"),
         "asset_ids": [(places or {}).get(s["shotId"], "BG:L_WARD")]} for s in shots]}}, {s["shotId"]: s for s in shots}


# --- which shot it comes back to ----------------------------------------------------------------------------------------


def back(shots, shot_id, **kw):
    doc, by_id = story(*shots, **kw)
    return wm.comes_back_to(doc["direction"], shot_id, by_id.get)


def test_the_first_shot_of_the_same_people_at_the_same_spot_with_another_between():
    shots = [seen("A"), seen("B", "MAN"), seen("C", size="CU"), seen("D", "MAN"), seen("E")]
    assert [back(shots, s) for s in "ABCDE"] == [None, None, "A", "B", "A"]


@pytest.mark.parametrize("last", [
    seen("C", zone="bed_spot"), seen("C", more=("MAN",)), seen("C", fromBehind=True), seen("C", cameraZone="outside")])
def test_another_spot_other_people_or_another_side_is_another_view(last):
    assert back([seen("A"), seen("B", "MAN"), last], "C") is None


def test_a_cut_within_one_view_is_no_coming_back():
    assert back([seen("A"), seen("B", size="CU")], "B") is None
    assert back([seen("A"), seen("B", size="CU"), seen("C", size="ECU")], "C") is None


def test_it_holds_over_a_scene_number_at_the_same_place_and_not_over_another_place():
    shots, scenes = [seen("A"), seen("B", "MAN"), seen("C")], {"C": "SC2"}
    assert back(shots, "C", scenes=scenes) == "A"
    assert back(shots, "C", scenes=scenes, places={"C": "BG:L_ROOF"}) is None


def test_a_shot_of_nobody_or_of_somebody_nowhere_comes_back_to_nothing():
    empty = {**seen("C"), "inFrame": []}
    assert back([{**empty, "shotId": "A"}, seen("B"), empty], "C") is None
    assert wm.comes_back_to({"shots": [{"shot_id": "A", "scene_id": "S"}]}, "A", lambda s: None) is None


# --- the camera -----------------------------------------------------------------------------------------------------------


def planned(monkeypatch, record, shots, shot_id, on=True):
    doc, by_id = story(*shots)
    monkeypatch.setattr(get_settings(), "rc4_clip_joins_enabled", on)
    monkeypatch.setattr(rc3_handoff_carry, "facts_for_shot", lambda *a, **k: None)
    monkeypatch.setattr(wm, "shot_inputs", lambda d, s, h=None: copy.deepcopy(by_id.get(s)))
    monkeypatch.setattr(sg, "graph_is_current", lambda d: True)
    monkeypatch.setattr(service.rc3_step4_words, "shot_of", lambda d, s: {})
    made = service.plan_only(doc, shot_id, record, None, "16:9")
    assert made["ok"], made
    return made["plan"]


def kept(plan):
    return len(plan["camera"]["notes"]) + len(plan["findings"]), plan.get("unnamed") or 0.0


@pytest.mark.parametrize("hinge", ["left", "right"])
@pytest.mark.parametrize("into", [HALL, WARD])
def test_whatever_door_it_is_coming_back_keeps_the_way_the_camera_looks_and_costs_nothing(monkeypatch, hinge, into):
    record = place(hinge=hinge, into=into)
    shots = [seen("A"), seen("B", "MAN"), seen("C", state="ajar")]
    first, plain = planned(monkeypatch, record, shots, "A"), planned(monkeypatch, record, shots, "C", on=False)
    again = planned(monkeypatch, record, shots, "C")

    def turned(plan):
        return wm._yaw_diff(plan["camera"]["yaw"], first["camera"]["yaw"])

    assert "sameViewAs" not in plain and "sameViewAs" not in first
    assert turned(again) <= turned(plain) and all(a <= b for a, b in zip(kept(again), kept(plain), strict=True))
    if again["camera"]["room"] == first["camera"]["room"] and turned(again) < wm.SAME_WAY_DEG:
        assert again["sameViewAs"] == {"shotId": "A", "turned": round(turned(again), 1)}


@pytest.mark.parametrize("then", [20.0, 110.0, 200.0, 290.0])
def test_the_camera_looks_the_way_it_did_and_still_shows_what_the_words_name(then):
    record, alone = place(), {**seen("C", "NURSE"), "people": seen("C")["people"][:1]}
    alone["people"][0]["gaze"] = None
    alone["people"][0]["zone"] = "ward_middle"
    record["zones"].append({"zoneId": "ward_middle", "label": "middle", "room": WARD, "at": [2.0, 2.6], "match": []})

    def look(shot):
        plain = wm.shot_plan(copy.deepcopy(record), shot)
        seen_then = {**plain, "shotId": "A", "camera": {**plain["camera"], "yaw": then}}
        return plain, wm.same_view(plain, seen_then, lambda c: wm.shot_plan(copy.deepcopy(record), shot, back_to=c))

    plain, again = look(alone)
    assert wm._yaw_diff(plain["camera"]["yaw"], then) > 5 and wm._yaw_diff(again["camera"]["yaw"], then) < 5
    for thing_named in ("bed", "sink", "window"):
        named = {**alone, "named": {thing_named: {"side": None, "first": True}}}
        plain, again = look(named)
        assert plain["unnamed"] == again["unnamed"] == 0
        assert thing_named in {it["id"] for it in again["view"]["items"]}
        assert wm._yaw_diff(again["camera"]["yaw"], then) <= wm._yaw_diff(plain["camera"]["yaw"], then)


def fake(yaw, room=HALL, notes=(), unnamed=0.0, shot_id="C"):
    return {"ok": True, "shotId": shot_id, "camera": {"yaw": yaw, "room": room, "notes": list(notes)}, "findings": [], "unnamed": unnamed}


@pytest.mark.parametrize("second,yaw", [
    (fake(32.0), 32.0),  # nearer to what it was, and nothing lost
    (fake(32.0, unnamed=0.45), 10.0),  # something the words name would be out of the picture
    (fake(32.0, notes=["NURSE:blocked"]), 10.0), (fake(32.0, room=WARD), 10.0), (fake(5.0), 10.0), ({"ok": False}, 10.0)])
def test_the_old_view_is_kept_only_where_nothing_asked_for_is_lost(second, yaw):
    plan = wm.same_view(fake(10.0), fake(30.0, shot_id="A"), lambda camera: second)
    assert plan["camera"]["yaw"] == yaw and plan["sameViewAs"]["shotId"] == "A"


def test_a_camera_that_must_look_another_way_claims_no_same_view():
    assert "sameViewAs" not in wm.same_view(fake(120.0), fake(30.0, shot_id="A"), lambda camera: fake(119.0))
    here = fake(30.0, room=WARD)  # the same compass direction from the other side of the door is not the same view
    assert "sameViewAs" not in wm.same_view(here, fake(30.0, shot_id="A"), lambda camera: here)
    assert wm.same_view(here, fake(30.0, shot_id="A"), lambda camera: fake(31.0))["camera"]["room"] == HALL


# --- the picture of then --------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_earlier_picture_goes_along_only_when_it_is_good():
    async def download(url):
        return url.encode()

    runs = redraw.Runs({"SH0": redraw._done("SH0"), "SH2": {**redraw._done("SH2"), "status": "failed"}})
    board = redraw.NeighbourRuns().storyboard
    found = await nb.same_view(runs, redraw.IDS, board, "SH0", download=download, behind=True)
    assert found["role"] == "continuity" and "stands behind them" in found["label"] and "shoulder" in found["label"]
    assert found["record"] == {"shotId": "SH0", "imageKey": "k-SH0", "behind": True}
    other = await nb.same_view(runs, redraw.IDS, board, "SH0", download=download, behind=False)
    assert "stands behind them" not in other["label"]
    for earlier, accept in ((None, None), ("SH2", None), ("nobody", None), ("SH0", lambda f, s: False)):
        assert await nb.same_view(runs, redraw.IDS, board, earlier, download=download, behind=True, accept=accept) is None


@pytest.mark.asyncio
async def test_a_keyframe_is_sent_it_once_and_only_with_the_switch(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(frame_handler.rc3_world_model_service.wm, "comes_back_to", lambda *a: "SH0")
    monkeypatch.setattr(sg, "graph_is_current", lambda d: True)

    async def drawn(on, neighbours):
        monkeypatch.setattr(frame_handler.settings, "rc4_clip_joins_enabled", on)
        monkeypatch.setattr(frame_handler.settings, "rc3_scene_graph_enabled", True)
        return await redraw._draw(env, monkeypatch, on=neighbours, redraw=True)

    plain, frame = await drawn(False, False)
    assert "seenBefore" not in frame
    request, frame = await drawn(True, False)
    assert request["reference_labels"] == [*plain["reference_labels"], nb.LABEL_SAME_PEOPLE]
    assert frame["seenBefore"] == {"shotId": "SH0", "imageKey": "k-SH0", "behind": False}
    request, frame = await drawn(True, True)  # already there as the shot before
    assert nb.LABEL_SAME_PEOPLE not in request["reference_labels"] and frame["seenBefore"] is None


# --- what a first look at a clip gets wrong -------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("confirm,second,left,calls", [
    (False, "no", ["text", "cut"], 1), (True, "no", [], 2), (True, "yes", ["text", "cut"], 2), (True, "unsure", ["text", "cut"], 2)])
async def test_a_soft_finding_stands_only_when_the_second_look_does_not_clear_it(monkeypatch, confirm, second, left, calls):
    asked = []

    async def call_stage(recorder, **kwargs):
        asked.append(kwargs["model"])
        return {"answers": [{"id": q["id"], "answer": "yes" if len(asked) == 1 else second, "seen": "letters"}
                            for q in kwargs["payload"]["questions"]]}

    monkeypatch.setattr(check, "call_stage", call_stage)
    monkeypatch.setattr(check, "get_llm_provider", lambda p: None)
    monkeypatch.setattr(check.settings, "gemini_api_key", "k")
    items = [{"id": f"q{i}", "kind": k, "severity": "soft", "question": "?", "expect": "no", "correction": "c"} for i, k in enumerate(("text", "cut"))]
    out = await check.run_check(job=None, media="clip", items=items, target=(b"mp4", "video/mp4"), sheets=[], s3_prefix="p",
                                file_name="clip.json", **({"confirm": True} if confirm else {}))
    assert [f["kind"] for f in out["findings"]] == left and len(asked) == calls
    assert ("escalation" in out) is confirm
    if confirm and not left:
        assert [f["kind"] for f in out["escalation"]["dropped"]] == ["text", "cut"] and out["level"] == "ok"
