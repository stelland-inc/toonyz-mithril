"""Step 6 story audit (2026-12-19), part 2: two clips that follow each other at the same place and time belong together,
whatever the scene number. ``rc4_clip_joins``, what 06 and the clip are told, and the comparison at the cut. Invented data
only. Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.core import rc4_clip_joins as cj
from app.core import rc4_clip_story as cs
from app.core.model_routing import Route
from app.prompts.rc3_neighbour_rules import neighbour_states
from app.workers.handlers import rc3_clip_generation as clip_handler
from app.workers.handlers import rc3_visual_qa_check as check
from tests import test_rc3_clip_handler as clip_tests
from tests.test_rc3_staging import staging_reply
from tests.test_rc3_transitions import SHOTS, _chain_env, with_kinds


def film(kinds=("scene_change", "cut_in"), times=("morning", "morning"), refs=("L1", "L1"), screens=("left", "left")):
    """Scene SC1 (A1, A2) and scene SC2 (B1, B2); ``kinds``: how SC2's two shots come in."""
    graphs, shots = {}, []
    for scene, ids, into, when, side in (("SC1", ("A1", "A2"), ("establishing", "cut_in"), times[0], screens[0]),
                                         ("SC2", ("B1", "B2"), kinds, times[1], screens[1])):
        graph = with_kinds(staging_reply(scene, ids, in_frame=[
            {"entity_id": "P1", "screen": side, "depth": "mid"},
            {"entity_id": "P2", "screen": "right" if side == "left" else "left", "depth": "mid"}]), *into)
        graph["scene"]["look"]["time_of_day"] = when
        entry = graph["scene"]["entry"]["characters"]
        entry.append({**entry[0], "entity_id": "P2", "name": "Doyun"})
        graphs[scene] = {"graph": graph, "violations": [], "error": None}
        shots += [{"shot_id": s, "scene_id": scene, "entry_state": f"{s} opens.", "exit_state": f"{s} ends.", "composition": ""} for s in ids]
    doc = {"directionDigest": "dd", "sceneGraphDigest": "dd", "sceneGraphs": graphs, "direction": {"shots": shots}}
    return doc, {"scenes": [{"scene_id": "SC1", "location_ref": refs[0]}, {"scene_id": "SC2", "location_ref": refs[1]}]}


def test_a_new_scene_number_at_the_same_place_and_time_goes_on():
    assert cj.going_on(*film()) == {"A2": "A1", "B1": "A2", "B2": "B1"}


@pytest.mark.parametrize("change", [
    {"refs": ("L1", "L2")}, {"times": ("morning", "night")}, {"kinds": ("time_skip", "cut_in")}, {"kinds": ("dream_exit", "cut_in")},
    {"times": ("morning", "")},  # a time nobody wrote down is not taken as the same one
])
def test_another_place_or_time_does_not(change):
    assert cj.going_on(*film(**change)) == {"A2": "A1", "B2": "B1"}


@pytest.mark.parametrize("second,goes", [
    ("사흘 뒤 밤", False), ("다음 날 밤", False), ("세 시간 뒤, 같은 방", False), ("며칠 후", False), ("Three weeks later, night", False),
    ("next morning", False), ("아침, 원룸 현관문 앞", True), ("잠시 후, 골목", True), ("직후", True), ("moments later", True), ("", True),
    ("밤, 뒤편 골목", True)])
def test_time_the_script_says_has_passed_breaks_it(second, goes):
    doc, script = film()
    script["scenes"][0]["time_context"], script["scenes"][1]["time_context"] = "밤, 골목", second
    assert ("B1" in cj.going_on(doc, script)) is goes


def test_a_jump_in_time_inside_a_scene_does_not_go_on():
    assert "B2" not in cj.going_on(*film(kinds=("scene_change", "time_skip")))


def test_staging_that_is_missing_or_old_says_nothing():
    doc, script = film()
    assert cj.going_on({**doc, "sceneGraphDigest": "old"}, script) == {} and cj.going_on(None, None) == {}
    broken = copy.deepcopy(doc)
    broken["sceneGraphs"]["SC2"] = {"graph": None, "error": "x"}
    assert cj.going_on(broken, script) == {"A2": "A1"}


def test_the_clip_is_told_how_the_one_before_ended():
    doc, _ = film()
    line = cj.just_before(doc, "A2")
    assert "“A2 ends.”" in line and "never show it again" in line
    assert cj.just_before(doc, None) is None and cj.just_before(doc, "nobody") is None
    assert line in cs.block(doc, "B1", {}, {}, line)


def test_06_reads_the_neighbour_over_a_scene_number_as_the_same_moment():
    doc, script = film()
    plan = {"jobs": [{"job_id": f"J-{s}", "shot_ids": [s]} for s in ("A1", "A2", "B1", "B2")]}
    old = neighbour_states(plan, doc["direction"])
    assert old[2]["previous"]["same_scene"] is False and old[1]["next"]["same_scene"] is False
    new = neighbour_states(plan, doc["direction"], cj.going_on(doc, script))
    assert new[2]["previous"]["same_scene"] is True and new[1]["next"]["same_scene"] is True
    other, script = film(refs=("L1", "L2"))
    assert neighbour_states(plan, other["direction"], cj.going_on(other, script)) == old


def test_the_questions_are_about_what_both_pictures_show():
    doc, _ = film()
    asked = cj.questions(doc, "A2", "B1", {"P1": "Mira", "P2": "Doyun"})
    assert [q["kind"] for q in asked] == ["join_person", "join_hands", "join_person", "join_hands", "join_side", "join_door", "join_things", "join_light"]
    assert all(q["severity"] == "soft" and q["expect"] == "yes" for q in asked) and len({q["id"] for q in asked}) == 8
    turned, _ = film(screens=("left", "right"))  # the camera is on the other side: left and right may change
    assert "join_side" not in [q["kind"] for q in cj.questions(turned, "A2", "B1", {"P1": "Mira", "P2": "Doyun"})]
    assert [q["kind"] for q in cj.questions(doc, "A2", "B1", {})] == ["join_door", "join_things", "join_light"]


# --- the clip ----------------------------------------------------------------------------------------------------------


def _clip_env(monkeypatch, on=True):
    state = _chain_env(monkeypatch, kinds=("establishing", "cut_in", "cut_out"))
    state.runs.direction["direction"] = {"shots": [
        {"shot_id": s, "scene_id": "SC1", "entry_state": f"{s} opens.", "exit_state": f"{s} ends.", "acting": []} for s in SHOTS]}
    state.runs.clips["SH1"]["lastFrameKey"] = "f1"
    monkeypatch.setattr(clip_handler.settings, "rc4_clip_joins_enabled", on)
    monkeypatch.setattr(clip_handler.settings, "rc4_story_in_clips_enabled", on)
    state.checks = []

    async def picture(url):
        return b"\x89PNGlast"

    async def run_check(**kwargs):
        state.checks.append(kwargs)
        return {"findings": [{"kind": "join_hands", "seen": "no"}], "error": None, "model": "m", "costUsd": 0.01, "checkedAt": "t"}

    monkeypatch.setattr(clip_handler, "download_image", picture)
    monkeypatch.setattr(clip_handler.video_frames, "extract_frames", lambda path, at: [b"\x89PNGfirst"])
    monkeypatch.setattr(clip_handler.rc3_visual_qa_check, "run_check", run_check)
    return state


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_the_finished_clip_is_compared_with_the_one_before(monkeypatch):
    state = _clip_env(monkeypatch)
    await clip_handler.process_rc3_clip("clip-SH2")
    assert "“SH1 ends.”" in clip_tests.FakeSeedance.instances[-1].submits[0][0].prompt
    (call,) = state.checks
    assert call["critical"] is True and call["target"][0] == b"\x89PNGfirst" and call["sheets"][0][1] == b"\x89PNGlast"
    clip = state.runs.clips["SH2"]
    assert clip["status"] == "done" and clip["goesOnFrom"] == "SH1"
    assert {k: clip["joinCheck"][k] for k in ("previousShot", "previousFrameKey", "changed")} == {
        "previousShot": "SH1", "previousFrameKey": "f1", "changed": ["hands"]}


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_comparison_that_fails_leaves_the_clip_done_and_says_so(monkeypatch):
    state = _clip_env(monkeypatch)

    def broken(path, at):
        raise RuntimeError("no ffmpeg")

    monkeypatch.setattr(clip_handler.video_frames, "extract_frames", broken)
    await clip_handler.process_rc3_clip("clip-SH2")
    clip = state.runs.clips["SH2"]
    assert clip["status"] == "done" and clip["joinCheck"]["error"] == "no ffmpeg" and clip["joinCheck"]["changed"] == []


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("on,before", [(False, {}), (True, {"lastFrameUrl": None}), (True, {"status": "failed"})])
async def test_no_call_without_the_switch_or_without_a_clip_before(monkeypatch, on, before):
    state = _clip_env(monkeypatch, on)
    state.runs.clips["SH1"].update(before)
    await clip_handler.process_rc3_clip("clip-SH2")
    clip = state.runs.clips["SH2"]
    assert state.checks == [] and clip["status"] == "done" and clip.get("joinCheck") is None
    assert ("goesOnFrom" in clip) is on


@pytest.mark.asyncio
async def test_the_comparison_asks_the_critical_model_once(monkeypatch):
    asked = []

    async def call_stage(recorder, **kwargs):
        asked.append((kwargs["model"], kwargs["task"]))
        return {"answers": [{"id": "q1", "answer": "no", "seen": "another coat"}]}

    monkeypatch.setattr(check, "call_stage", call_stage)
    monkeypatch.setattr(check, "get_llm_provider", lambda p: None)
    monkeypatch.setattr(check.settings, "gemini_api_key", "k")
    doc, _ = film()
    out = await check.run_check(job=None, media="image", items=cj.questions(doc, "A2", "B1", {})[:1], target=(b"\x89PNG", "image/png"),
                                sheets=[("last", b"\x89PNG")], s3_prefix="p", file_name="join.json", critical=True)
    route: Route = check.route_for_call("visual_qa_critical", "gemini", "")
    assert asked == [(route.model, "visual_qa_critical")] and "neon" in route.model
    assert cj.result({"shotId": "A2", "videoKey": "v"}, out)["changed"] == ["door"]
