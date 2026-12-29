"""RC3 video core (#983): lengths, brief overlay, plan, plan check, payload, approval, clips."""

import copy
import json
from pathlib import Path

import pytest

from app.core import rc3_direction
from app.core import rc3_video as core
from app.prompts.rc3 import contracts

TESTS = contracts.ROOT / "tests"
SCRIPT = json.loads((TESTS / "script_fixture.json").read_text(encoding="utf-8"))
DIRECTION = json.loads((TESTS / "direction_fixture.json").read_text(encoding="utf-8"))
BRIEF = json.loads((contracts.ROOT / "data" / "brief.example.json").read_text(encoding="utf-8"))


def lengths():
    return core.shot_lengths(SCRIPT, DIRECTION)


def plan():
    return core.build_plan(SCRIPT, DIRECTION, lengths())


def overlay(budget=20.0):
    return core.brief_overlay(BRIEF, budget)


def with_estimate(seconds, shot_count):
    script = copy.deepcopy(SCRIPT)
    script["scenes"] = script["scenes"][:1]
    script["scenes"][0]["estimated_duration_sec"] = seconds
    direction = {"shots": [dict(DIRECTION["shots"][0], shot_id=f"S{i}") for i in range(shot_count)]}
    for shot in direction["shots"]:
        shot["scene_id"] = script["scenes"][0]["scene_id"]
    return script, direction


def test_one_shot_scene_takes_the_whole_estimate_snapped():
    script, direction = with_estimate(9, 1)
    assert core.shot_lengths(script, direction) == {"S0": 8}


def test_scene_estimate_is_split_equally_then_snapped():
    script, direction = with_estimate(20, 2)
    assert core.shot_lengths(script, direction) == {"S0": 10, "S1": 10}
    script, direction = with_estimate(12, 3)
    assert set(core.shot_lengths(script, direction).values()) == {5}


def test_tie_breaks_toward_the_shorter_length():
    script, direction = with_estimate(13, 2)  # 6.5 is as near 5 as 8
    assert set(core.shot_lengths(script, direction).values()) == {5}
    script, direction = with_estimate(9, 2)  # 4.5
    assert set(core.shot_lengths(script, direction).values()) == {5}
    script, direction = with_estimate(13, 1)
    assert core.shot_lengths(script, direction) == {"S0": 10}


def test_fill_leaves_a_plan_that_already_reaches_the_target():
    assert core.fill_to_target({"S0": 8, "S1": 5}, {"S0": 8, "S1": 5}, 13) == ({"S0": 8, "S1": 5}, {})


def test_fill_lengthens_the_shot_furthest_below_its_share_first():
    # S1 asked for 7 s and got 5; S0 asked for 9 s and got 8.
    lengths, filled = core.fill_to_target({"S0": 8, "S1": 5}, {"S0": 9, "S1": 7}, 16)
    assert lengths == {"S0": 8, "S1": 8}
    assert filled == {"S1": 5}


def test_fill_steps_along_the_grid_and_ties_go_to_the_earlier_shot():
    lengths, filled = core.fill_to_target({"S0": 5, "S1": 5}, {"S0": 5, "S1": 5}, 18)
    assert lengths == {"S0": 10, "S1": 8}
    assert filled == {"S0": 5, "S1": 5}


def test_fill_fixes_the_10s_cap_shortfall():
    script, direction = with_estimate(30, 2)  # 15 s per shot, capped at 10
    lengths = core.shot_lengths(script, direction)
    assert sum(lengths.values()) == 20
    filled, _ = core.fill_to_target(lengths, core.shot_shares(script, direction), 20)
    assert filled == lengths


def test_fill_stops_when_every_shot_is_at_the_longest_length():
    lengths, filled = core.fill_to_target({"S0": 8, "S1": 10}, {"S0": 15, "S1": 15}, 60)
    assert lengths == {"S0": 10, "S1": 10}
    assert filled == {"S0": 8}


def test_fill_ignores_a_missing_or_bad_target():
    for target in (None, "60", 0, -5, float("nan")):
        assert core.fill_to_target({"S0": 5}, {"S0": 5}, target) == ({"S0": 5}, {})


def test_filled_plan_passes_the_duration_check():
    script, direction = with_estimate(12, 3)  # 4 s each, snapped to 5 -> 15 s
    brief = {**overlay(), "target_duration_sec": 30}
    short = core.build_plan(script, direction, core.shot_lengths(script, direction))
    assert "GENERATED_DURATION_INSUFFICIENT" in contracts.check_plan(short, brief, script, direction, {})
    lengths, _ = core.fill_to_target(
        core.shot_lengths(script, direction), core.shot_shares(script, direction), 30
    )
    assert sum(lengths.values()) >= 30
    full = core.build_plan(script, direction, lengths)
    assert "GENERATED_DURATION_INSUFFICIENT" not in contracts.check_plan(full, brief, script, direction, {})


def test_overlay_adds_profile_and_cap_and_leaves_stored_brief_alone():
    before = copy.deepcopy(BRIEF)
    result = overlay(12.5)
    assert BRIEF == before
    assert result["limits"]["budget"] == 12.5
    assert result["limits"]["max_retries"] == BRIEF["limits"]["max_retries"]
    assert result["provider_profile"]["verified"] is True
    assert result["provider_profile"]["request_durations_sec"] == [5, 8, 10]
    assert result["provider_profile"]["reference_limit"] == 8


def test_plan_has_one_job_per_shot_in_order_with_asset_ids_as_references():
    built = plan()
    shots = DIRECTION["shots"]
    assert [j["shot_ids"] for j in built["jobs"]] == [[s["shot_id"]] for s in shots]
    assert [j["reference_ids"] for j in built["jobs"]] == [s["asset_ids"] for s in shots]
    assert built["script_hash"] == contracts.digest(SCRIPT)
    assert built["direction_hash"] == contracts.digest(DIRECTION)
    assert len({j["job_id"] for j in built["jobs"]}) == len(built["jobs"])


def test_frame_extras_follow_the_shot_assets_up_to_the_limit():
    direction = {
        "shots": [
            {"shot_id": "SH1", "asset_ids": ["CHAR:A", "BG:L"]},
            {"shot_id": "SH2", "asset_ids": [f"CHAR:X{i}" for i in range(core.REFERENCE_LIMIT - 1)]},
            {"shot_id": "SH3", "asset_ids": ["CHAR:A"]},
        ]
    }
    frames = {"SH1": ["CHAR:A", "CHAR:B", "BG:L"], "SH2": ["CHAR:Y", "CHAR:Z"], "SH3": ["CHAR:A"]}
    added, dropped = core.frame_reference_extras(direction, frames)
    assert added == {"SH1": ["CHAR:B"], "SH2": ["CHAR:Y"]}  # SH3 adds nothing and is left out
    assert dropped == {"SH2": ["CHAR:Z"]}  # over the limit: listed, the shot's own kept


def test_plan_appends_frame_extras_after_the_shot_assets_and_still_passes():
    shot = DIRECTION["shots"][0]
    built = core.build_plan(SCRIPT, DIRECTION, lengths(), {shot["shot_id"]: ["CHAR:LISTENER"]})
    assert built["jobs"][0]["reference_ids"] == list(shot["asset_ids"]) + ["CHAR:LISTENER"]
    assert built["direction_hash"] == contracts.digest(DIRECTION)
    errors, _ = core.plan_errors(built, overlay(), SCRIPT, DIRECTION, "16:9", None)
    assert not {"REQUIRED_REFERENCE_MISSING", "DUPLICATE_REFERENCE", "REFERENCE_LIMIT"} & set(errors)


def test_plan_check_removes_only_the_audio_measurement_code():
    errors, waived = core.plan_errors(plan(), overlay(), SCRIPT, DIRECTION, "16:9", "16:9")
    raw = contracts.check_plan(plan(), overlay(), SCRIPT, DIRECTION, {})
    assert "AUDIO_MEASUREMENT_MISSING" not in errors
    assert errors == [c for c in raw if c != "AUDIO_MEASUREMENT_MISSING"]
    assert waived == (["AUDIO_MEASUREMENT_MISSING"] if "AUDIO_MEASUREMENT_MISSING" in raw else [])


def test_unset_cap_is_still_an_error():
    errors, _ = core.plan_errors(plan(), overlay(0), SCRIPT, DIRECTION, "16:9", None)
    assert "BUDGET_UNSET" in errors


def test_aspect_mismatch_for_unsupported_or_different_frame_aspect():
    errors, _ = core.plan_errors(plan(), overlay(), SCRIPT, DIRECTION, "1:1", "1:1")
    assert "ASPECT_MISMATCH" in errors
    errors, _ = core.plan_errors(plan(), overlay(), SCRIPT, DIRECTION, "16:9", "9:16")
    assert "ASPECT_MISMATCH" in errors
    errors, _ = core.plan_errors(plan(), overlay(), SCRIPT, DIRECTION, "9:16", "9:16")
    assert "ASPECT_MISMATCH" not in errors


def test_aspect_comes_from_video_doc_then_project_then_default():
    assert core.resolve_aspect({"aspectRatio": "9:16"}, {"aspectRatio": "16:9"}) == "9:16"
    assert core.resolve_aspect({}, {"aspectRatio": "9:16"}) == "9:16"
    assert core.resolve_aspect(None, None) == "16:9"


def test_payload_has_exactly_the_seven_inputs():
    built = plan()
    run = {"script": SCRIPT, "brief": BRIEF}
    doc = {"direction": DIRECTION, "assets": []}
    payload = core.video_payload(run, doc, {"frames": []}, overlay(), built)
    assert sorted(payload) == sorted(
        ["script", "direction", "storyboard", "assets", "brief", "job_context", "generation_plan"]
    )
    assert payload["generation_plan"] is built
    assert payload["brief"]["limits"]["budget"] == 20.0
    assert payload["job_context"]["script_hash"] == contracts.digest(SCRIPT)


def test_payload_adds_neighbour_states_only_when_asked():
    built = plan()
    run = {"script": SCRIPT, "brief": BRIEF}
    doc = {"direction": DIRECTION, "assets": []}
    payload = core.video_payload(run, doc, {"frames": []}, overlay(), built, neighbours=True)
    assert len(payload) == 8
    assert [s["job_id"] for s in payload["neighbour_states"]] == [
        j["job_id"] for j in built["jobs"]
    ]


def frame(shot, key="k1", digest="d1", status="done", prompt=None):
    return {
        "shotId": shot,
        "status": status,
        "imageKey": key,
        "prompt": prompt or f"S-{shot}\n\nV-{shot}",
        "imageUrl": f"https://cdn/{key}.png",
        "approval": {"imageKey": key, "storyboardDigest": digest},
    }


def storyboard(shots=("A", "B"), digest="d1"):
    return {"storyboardDigest": digest, "storyboard": {"frames": [{"shot_id": s, "start_state": f"S-{s}", "visual_instruction": f"V-{s}"} for s in shots]}}


def test_storyboard_approved_needs_every_shot_approved():
    assert core.storyboard_approved(storyboard(), [frame("A"), frame("B")])
    assert not core.storyboard_approved(storyboard(), [frame("A")])
    assert not core.storyboard_approved(storyboard(), [frame("A"), dict(frame("B"), imageKey="k9")])
    assert not core.storyboard_approved(storyboard(), [frame("A"), frame("B", status="drawing")])
    # D3: the approval's recorded storyboard digest is no longer compared
    assert core.storyboard_approved(storyboard(), [frame("A"), frame("B", digest="old")])
    assert not core.storyboard_approved(storyboard(shots=()), [])


def test_clip_request_orders_references_and_lists_skipped_sheets():
    job = {"request_duration_sec": 8, "reference_ids": ["CHAR:P1", "BG:L1", "CHAR:P2"]}
    sources = {
        "CHAR:P1": {"name": "P1", "imageRef": "https://cdn/p1.png"},
        "CHAR:P2": {"name": "P2", "imageRef": ""},
        "BG:L1": {"imageRef": "https://cdn/l1.png"},
    }
    request = core.clip_request(job, frame("A"), sources, "Prompt.")
    assert request["providerPrompt"] == "Prompt."
    assert request["durationSec"] == 8
    assert request["startImage"] == {"imageKey": "k1", "imageUrl": "https://cdn/k1.png"}
    assert [r["assetId"] for r in request["references"]] == ["CHAR:P1", "BG:L1"]
    assert request["references"][1]["name"] == "BG:L1"
    assert request["skipped"] == ["CHAR:P2"]


def test_clip_is_stale_after_its_own_frame_changes():
    clip = a_clip("A")
    board = storyboard()
    pd = plan_doc()
    assert core.clip_is_current(clip, frame("A"), board, pd)
    assert not core.clip_is_current(clip, frame("A", key="k2"), board, pd)
    # #1026 S6: the storyboard digest is recorded on the clip but no longer compared
    assert core.clip_is_current(clip, frame("A"), storyboard(digest="d2"), pd)
    assert not core.clip_is_current(clip, dict(frame("A"), approval=None), board, pd)


def test_next_queued_shot_follows_plan_order_and_skips_other_states():
    built = {"jobs": [{"shot_ids": [s]} for s in ("A", "B", "C")]}
    clips = [
        {"shotId": "A", "status": "done"},
        {"shotId": "B", "status": "failed"},
        {"shotId": "C", "status": "queued"},
    ]
    assert core.next_queued_shot(built, clips) == "C"
    assert core.next_queued_shot(built, clips[:2]) is None
    clips[1]["status"] = "queued"
    assert core.next_queued_shot(built, clips) == "B"


def test_spent_counts_history():
    clips = [
        {"costUsd": 0.6, "history": [{"costUsd": 0.5}, {}]},
        {"costUsd": None},
        {"costUsd": 1.0},
    ]
    assert core.spent_usd(clips) == 2.1
    assert core.spent_usd([]) == 0


def test_cost_unknown_for_a_done_clip_or_history_entry_without_cost():
    assert core.cost_unknown([{"status": "done", "costUsd": None}])
    assert core.cost_unknown([{"status": "done", "costUsd": 1.0, "history": [{"videoKey": "k", "costUsd": None}]}])
    assert not core.cost_unknown([{"status": "done", "costUsd": 0.0}])
    assert not core.cost_unknown([{"status": "failed", "costUsd": None}, {"status": "queued"}])
    assert not core.cost_unknown([])


# --------------------------------------------------------------------------- #997 approval rule


def _edit_text(board, shot, **fields):
    board = copy.deepcopy(board)
    next(f for f in board["storyboard"]["frames"] if f["shot_id"] == shot).update(fields)
    return board


def test_edit_clears_only_the_edited_frame_and_editing_back_restores_it():
    board = storyboard()
    frames = [frame("A"), frame("B")]
    assert core.frame_approved(frames[0], board) and core.frame_approved(frames[1], board)

    edited = _edit_text(board, "A", start_state="changed")
    edited["storyboardDigest"] = "d2"  # the digest moves; approvals do not pin it any more
    assert not core.frame_approved(frames[0], edited)
    assert core.frame_approved(frames[1], edited)
    assert not core.storyboard_approved(edited, frames)

    restored = _edit_text(edited, "A", start_state="S-A")
    assert core.frame_approved(frames[0], restored)
    assert core.storyboard_approved(restored, frames)


def test_stale_prompt_means_not_current_and_not_approved():
    board = storyboard()
    stale = frame("A", prompt="old text")
    assert not core.frame_image_current(stale, board)
    assert not core.frame_approved(stale, board)
    assert core.frame_image_current(frame("A"), board)


def test_done_frame_without_prompt_is_not_approved_fail_closed():
    board = storyboard()
    bare = frame("A")
    del bare["prompt"]
    assert not core.frame_image_current(bare, board)
    assert not core.frame_approved(bare, board)
    assert not core.frame_image_current(frame("A", status="drawing"), board)
    assert not core.frame_image_current(frame("Z"), board)  # shot not in the storyboard


def test_redraw_with_new_image_key_does_not_inherit_the_old_approval():
    board = storyboard()
    redrawn = frame("A")
    redrawn["imageKey"] = "k2"  # approval still names k1
    assert core.frame_image_current(redrawn, board)
    assert not core.frame_approved(redrawn, board)


def test_clip_is_current_follows_the_new_rule():
    clip = a_clip("A")
    board = storyboard()
    pd = plan_doc()
    assert core.clip_is_current(clip, frame("A"), board, pd)
    edited = _edit_text(board, "A", visual_instruction="changed")
    assert not core.clip_is_current(clip, frame("A"), edited, pd)
    other = _edit_text(board, "B", visual_instruction="changed")
    other["storyboardDigest"] = "d2"
    # #1026 S6: an edit to another frame moves the digest but does not stale clip A
    assert core.frame_approved(frame("A"), other)
    assert core.clip_is_current(clip, frame("A"), other, pd)


# --------------------------------------------------------------------------- #998 prompt edits


def plan_doc(shots=("A", "B")):
    jobs = [{"job_id": f"J-{s}", "shot_ids": [s]} for s in shots]
    gen = [{"job_id": f"J-{s}", "shot_ids": [s], "provider_prompt": f"P-{s}"} for s in shots]
    return {"plan": {"jobs": jobs}, "generation": {"jobs": gen}}


def a_clip(shot):
    return {
        "shotId": shot,
        "frameImageKey": "k1",
        "storyboardDigest": "d1",
        "providerPrompt": f"P-{shot}",
    }


def _prompts(generation):
    return {j["shot_ids"][0]: j["provider_prompt"] for j in generation["jobs"]}


def test_current_prompt_reads_the_shots_generation_job():
    pd = plan_doc()
    assert core.current_prompt(pd, "B") == "P-B"
    assert core.current_prompt(pd, "Z") is None
    assert core.current_prompt({"plan": pd["plan"], "generation": None}, "A") is None


def test_prompt_edit_changes_only_that_shots_prompt():
    pd = plan_doc()
    before = copy.deepcopy(pd["generation"])
    new, records = core.apply_prompt_edit(pd["generation"], pd["plan"], "B", "new B")
    assert pd["generation"] == before  # input untouched
    assert _prompts(new) == {"A": "P-A", "B": "new B"}
    assert [(j["job_id"], j["shot_ids"]) for j in new["jobs"]] == [("J-A", ["A"]), ("J-B", ["B"])]
    assert records == [
        {"kind": "edit", "shotId": "B", "jobId": "J-B", "before": "P-B", "after": "new B"}
    ]


def test_prompt_edit_refusals():
    pd = plan_doc()
    for bad in ("", "   \n", None):
        with pytest.raises(core.Rc3PromptEditError) as exc:
            core.apply_prompt_edit(pd["generation"], pd["plan"], "A", bad)
        assert exc.value.code == "empty_text"
    with pytest.raises(core.Rc3PromptEditError) as exc:
        core.apply_prompt_edit(pd["generation"], pd["plan"], "Z", "x")
    assert exc.value.code == "shot_not_found"
    with pytest.raises(core.Rc3PromptEditError) as exc:
        core.apply_prompt_edit(pd["generation"], pd["plan"], "A", "P-A")
    assert exc.value.code == "nothing_to_change"


def test_resets_restore_the_model_copy():
    pd = plan_doc()
    model = copy.deepcopy(pd["generation"])
    edited, _ = core.apply_prompt_edit(pd["generation"], pd["plan"], "A", "a2")
    edited, _ = core.apply_prompt_edit(edited, pd["plan"], "B", "b2")

    one, records = core.reset_prompt(edited, model, pd["plan"], "A")
    assert _prompts(one) == {"A": "P-A", "B": "b2"}
    assert records[0]["kind"] == "reset_shot" and records[0]["shotId"] == "A"

    everything, records = core.reset_prompts(edited, model)
    assert everything == model
    assert sorted(r["shotId"] for r in records) == ["A", "B"]
    assert {r["kind"] for r in records} == {"reset_all"}

    with pytest.raises(core.Rc3PromptEditError) as exc:
        core.reset_prompts(model, model)
    assert exc.value.code == "nothing_to_change"
    for call in (
        lambda: core.reset_prompt(edited, None, pd["plan"], "A"),
        lambda: core.reset_prompts(edited, None),
    ):
        with pytest.raises(core.Rc3PromptEditError) as exc:
            call()
        assert exc.value.code == "no_model_generation"


def test_editing_a_prompt_stales_only_that_shots_clip_and_editing_back_restores_it():
    board = storyboard()
    pd = plan_doc()
    a, b = a_clip("A"), a_clip("B")
    assert core.clip_is_current(a, frame("A"), board, pd)

    gen, _ = core.apply_prompt_edit(pd["generation"], pd["plan"], "A", "A2")
    edited = dict(pd, generation=gen)
    assert not core.clip_is_current(a, frame("A"), board, edited)
    assert core.clip_is_current(b, frame("B"), board, edited)

    gen, _ = core.apply_prompt_edit(gen, pd["plan"], "A", "P-A")
    assert core.clip_is_current(a, frame("A"), board, dict(pd, generation=gen))


def test_clip_without_a_recorded_prompt_is_not_current():
    clip = a_clip("A")
    del clip["providerPrompt"]
    assert not core.clip_is_current(clip, frame("A"), storyboard(), plan_doc())


# --------------------------------------------------------------------------- E2E checklist gaps (Tier 2)


def test_scene_with_no_estimate_gets_the_shortest_length_and_a_zero_share():
    # Checklist 6.4: a scene with a zero or missing estimate must not crash and asks for 0 s.
    for estimate in (0, None):
        script, direction = with_estimate(estimate, 2)
        assert core.shot_shares(script, direction) == {"S0": 0, "S1": 0}
        assert core.shot_lengths(script, direction) == {"S0": 5, "S1": 5}


def test_scene_missing_from_the_script_asks_for_zero_seconds():
    script, direction = with_estimate(10, 1)
    direction["shots"][0]["scene_id"] = "NO_SUCH_SCENE"
    assert core.shot_shares(script, direction) == {"S0": 0}
    assert core.shot_lengths(script, direction) == {"S0": 5}


def test_plan_on_an_edited_script_or_direction_is_stale():
    # Checklist 6.8: the plan pins both hashes; changing either input refuses it.
    built = plan()
    errors, _ = core.plan_errors(built, overlay(), SCRIPT, DIRECTION, "16:9", "16:9")
    assert "STALE_PLAN" not in errors

    edited_script = copy.deepcopy(SCRIPT)
    edited_script["scenes"][0]["estimated_duration_sec"] = 999
    errors, _ = core.plan_errors(built, overlay(), edited_script, DIRECTION, "16:9", "16:9")
    assert "STALE_PLAN" in errors

    edited_direction = copy.deepcopy(DIRECTION)
    edited_direction["shots"][0]["shot_id"] = "RENAMED"
    errors, _ = core.plan_errors(built, overlay(), SCRIPT, edited_direction, "16:9", "16:9")
    assert "STALE_PLAN" in errors


def test_target_that_every_shot_at_max_cannot_reach_fails_the_duration_check():
    # Checklist 6.3: fill_to_target runs out of grid steps, the check still reports it.
    script, direction = with_estimate(30, 2)
    brief = {**overlay(), "target_duration_sec": 60}
    lengths, _ = core.fill_to_target(
        core.shot_lengths(script, direction), core.shot_shares(script, direction), 60
    )
    assert lengths == {"S0": 10, "S1": 10}
    errors, _ = core.plan_errors(
        core.build_plan(script, direction, lengths), brief, script, direction, "16:9", "16:9"
    )
    assert "GENERATED_DURATION_INSUFFICIENT" in errors


def _same(board, frames, pd):
    return board, frames, pd


def _edit_frame_text(board, frames, pd):
    return _edit_text(board, "A", start_state="changed"), frames, pd


def _edit_other_frame_text(board, frames, pd):
    return _edit_text(board, "B", start_state="changed"), frames, pd


def _redraw_frame(board, frames, pd):
    frames = copy.deepcopy(frames)
    frames[0]["imageKey"] = "k2"  # the approval still names k1
    return board, frames, pd


def _edit_clip_prompt(board, frames, pd):
    gen, _ = core.apply_prompt_edit(pd["generation"], pd["plan"], "A", "A2")
    return board, frames, dict(pd, generation=gen)


def _move_storyboard_digest(board, frames, pd):
    return dict(board, storyboardDigest="d2"), frames, pd


# Checklist 7.1-7.5 (the part the core owns): one change at a time, who goes stale?
# Columns: clip A current, clip B current, storyboard approved.
CASCADE = [
    pytest.param(_same, (True, True, True), id="no-change"),
    pytest.param(_edit_frame_text, (False, True, False), id="frame-A-text-edited"),
    pytest.param(_edit_other_frame_text, (True, False, False), id="frame-B-text-edited"),
    pytest.param(_redraw_frame, (False, True, False), id="frame-A-redrawn-unapproved"),
    pytest.param(_edit_clip_prompt, (False, True, True), id="clip-A-prompt-edited"),
    pytest.param(_move_storyboard_digest, (True, True, True), id="storyboard-digest-moved"),  # #1026 S6
]


@pytest.mark.parametrize("change,expected", CASCADE)
def test_stale_and_approval_cascade_for_one_change(change, expected):
    board, frames, pd = change(storyboard(), [frame("A"), frame("B")], plan_doc())
    clips = [a_clip("A"), a_clip("B")]
    got = (
        core.clip_is_current(clips[0], frames[0], board, pd),
        core.clip_is_current(clips[1], frames[1], board, pd),
        core.storyboard_approved(board, frames),
    )
    assert got == expected


# --------------------------------------------------------------------------- #1026 per-shot plan and clip currency

CASES = json.loads(
    (Path(__file__).parent / "fixtures" / "rc3_plan_current_cases.json").read_text(encoding="utf-8")
)["cases"]


def _text(shot, start=None):
    return f"{start or 'S-' + shot}\n\nV-{shot}"


def _case_docs(case):
    board = {
        "storyboardDigest": case["storyboard"]["storyboardDigest"],
        "storyboard": {"frames": case["storyboard"]["frames"]},
    }
    frames = {
        f["shotId"]: {
            "shotId": f["shotId"],
            "status": f["status"],
            "imageKey": f["imageKey"],
            "prompt": f["prompt"],
            "approval": {"imageKey": f["approvedImageKey"]},
        }
        for f in case["frames"]
    }
    jobs = [{"job_id": f"J-{s}", "shot_ids": [s]} for s in case["prompts"]]
    gen = [
        {"job_id": f"J-{s}", "shot_ids": [s], "provider_prompt": p} for s, p in case["prompts"].items()
    ]
    pd = {"plan": {"jobs": jobs}, "generation": {"jobs": gen}, **case["plan"]}
    return board, frames, pd


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_shared_plan_and_clip_current_cases(case):
    board, frames, pd = _case_docs(case)
    assert core.plan_is_current(pd, board) is case["expect"]["planCurrent"]
    assert core.frame_text_changed(pd, board) == case["expect"]["note"]
    for clip in case["clips"]:
        got = core.clip_is_current(clip, frames[clip["shotId"]], board, pd)
        assert got is case["expect"]["clips"][clip["shotId"]], clip["shotId"]


def test_plan_frame_prompts_is_the_frame_text_per_shot():
    assert core.plan_frame_prompts(storyboard(shots=("A", "B"))) == {
        "A": _text("A"),
        "B": _text("B"),
    }


def test_refresh_frame_prompts_sets_only_the_named_shots_and_skips_old_plans():
    board = _edit_text(storyboard(shots=("A", "B")), "B", start_state="new")
    pd = {"framePrompts": core.plan_frame_prompts(storyboard(shots=("A", "B")))}
    refreshed = core.refresh_frame_prompts(pd, board, ["B", "Z"])
    assert refreshed == {"A": _text("A"), "B": _text("B", "new")}
    assert pd["framePrompts"]["B"] == _text("B")  # input untouched
    assert core.frame_text_changed(dict(pd, framePrompts=refreshed), board) == []
    assert core.refresh_frame_prompts({"storyboardDigest": "d1"}, board, ["B"]) is None


def test_keep_prompt_changes_nothing_and_writes_one_keep_record():
    pd = plan_doc()
    new, records = core.keep_prompt(pd["generation"], pd["plan"], "B")
    assert new == pd["generation"] and new is not pd["generation"]
    assert records == [
        {"kind": "keep", "shotId": "B", "jobId": "J-B", "before": "P-B", "after": "P-B"}
    ]
    with pytest.raises(core.Rc3PromptEditError) as exc:
        core.keep_prompt(pd["generation"], pd["plan"], "Z")
    assert exc.value.code == "shot_not_found"


# ---------------------------------------------------------------------------
# #1030 D2: dialogue minimums before fill_to_target
# ---------------------------------------------------------------------------


def test_dialogue_minimums_raise_never_shorten():
    lengths, lengthened = core.apply_dialogue_minimums(
        {"S0": 5, "S1": 8, "S2": 5}, {"S0": 8, "S1": 5, "S9": 10}
    )
    assert lengths == {"S0": 8, "S1": 8, "S2": 5}
    assert lengthened == {"S0": 5}


def test_dialogue_minimums_reduce_fill_padding():
    shares = {"S0": 5, "S1": 5, "S2": 5}
    _, padded_without = core.fill_to_target({"S0": 5, "S1": 5, "S2": 5}, shares, 18)
    raised, _ = core.apply_dialogue_minimums({"S0": 5, "S1": 5, "S2": 5}, {"S0": 8})
    lengths, padded_with = core.fill_to_target(raised, shares, 18)
    assert sum(lengths.values()) >= 18
    assert len(padded_with) < len(padded_without)
    assert lengths["S0"] == 8


def test_dialogue_minimums_overrun_only_from_dialogue():
    # Snapped lengths already reach the target; the dialogue shot pushes the total over it.
    raised, _ = core.apply_dialogue_minimums({"S0": 5, "S1": 5}, {"S1": 10})
    lengths, filled = core.fill_to_target(raised, {"S0": 5, "S1": 5}, 10)
    assert lengths == {"S0": 5, "S1": 10}
    assert filled == {}


def test_dialogue_grid_matches_request_durations():
    from app.core import rc3_dialogue

    assert list(rc3_dialogue.LENGTH_GRID) == core.REQUEST_DURATIONS_SEC
    assert core.DIALOGUE_TOO_LONG == "DIALOGUE_TOO_LONG"


def test_shot_contexts_one_pin_per_shot_without_hashes():
    pins = core.shot_contexts(SCRIPT, DIRECTION, plan(), overlay())
    assert list(pins) == [s["shot_id"] for s in DIRECTION["shots"]]
    for text in pins.values():
        parsed = json.loads(text)
        assert not {"script_hash", "direction_hash", "story_view"} & parsed.keys()


def _three_shots():
    direction = copy.deepcopy(DIRECTION)
    first = direction["shots"][0]
    direction["shots"] = [dict(copy.deepcopy(first), shot_id=f"X{i}") for i in range(3)]
    return direction, core.build_plan(SCRIPT, direction, {f"X{i}": 5 for i in range(3)})


def test_shot_contexts_follow_the_shots_own_inputs_and_its_neighbours_state():
    direction, built = _three_shots()
    before = core.shot_contexts(SCRIPT, direction, built, overlay())
    assert before == core.shot_contexts(SCRIPT, direction, built, overlay())
    edited = copy.deepcopy(direction)
    edited["shots"][1]["exit_state"] = "a changed exit state"
    after = core.shot_contexts(SCRIPT, edited, built, overlay())
    assert after["X1"] != before["X1"]
    assert after["X0"] == before["X0"]
    assert after["X2"] != before["X2"]  # the next shot reads this exit state as its previous state


def test_shot_contexts_beat_edit_changes_only_shots_that_read_the_beat():
    direction, built = _three_shots()
    # X0 reads the fixture's first shot beats; give X1 and X2 no beats of their own.
    direction["shots"][1]["primary_beat_ids"] = []
    direction["shots"][2]["primary_beat_ids"] = []
    before = core.shot_contexts(SCRIPT, direction, built, overlay())
    edited = copy.deepcopy(SCRIPT)
    beat_id = direction["shots"][0]["primary_beat_ids"][0]
    for scene in edited["scenes"]:
        for beat in scene["beats"]:
            if beat["beat_id"] == beat_id:
                beat["text"] = beat["text"] + " (edited)"
    after = core.shot_contexts(edited, direction, built, overlay())
    assert after["X0"] != before["X0"]
    assert after["X1"] == before["X1"] and after["X2"] == before["X2"]


# --- #1027 S6: the plan note's causes, the context refresh and the reference rebuild ---------


def _plan_with_pins():
    direction, built = _three_shots()
    brief = overlay()
    frames = [
        {"shot_id": s["shot_id"], "start_state": f"S-{s['shot_id']}", "visual_instruction": f"V-{s['shot_id']}"}
        for s in direction["shots"]
    ]
    storyboard = {"storyboard": {"frames": frames}}
    plan_doc = {
        "plan": built,
        "brief": brief,
        "framePrompts": core.plan_frame_prompts(storyboard),
        "shotContexts": core.shot_contexts(SCRIPT, direction, built, brief),
    }
    return plan_doc, storyboard, {"direction": direction}


def test_shot_input_changed_is_empty_when_nothing_moved():
    plan_doc, storyboard, direction_doc = _plan_with_pins()
    assert core.shot_input_changed(plan_doc, storyboard, direction_doc, SCRIPT) == {}


def test_shot_input_changed_names_the_cause_per_shot():
    plan_doc, storyboard, direction_doc = _plan_with_pins()
    storyboard["storyboard"]["frames"][0]["start_state"] = "edited"
    direction_doc["direction"]["shots"][1]["exit_state"] = "changed exit"
    out = core.shot_input_changed(plan_doc, storyboard, direction_doc, SCRIPT)
    assert out["X0"] == ["frame"]
    assert out["X1"] == ["direction"]
    assert out["X2"] == ["direction"]  # reads X1's exit state as its previous state


def test_shot_input_changed_names_the_script_cause_for_a_beat_edit():
    plan_doc, storyboard, direction_doc = _plan_with_pins()
    edited_script = copy.deepcopy(SCRIPT)
    beat_id = direction_doc["direction"]["shots"][0]["primary_beat_ids"][0]
    for scene in edited_script["scenes"]:
        for beat in scene["beats"]:
            if beat["beat_id"] == beat_id:
                beat["text"] += " (edited)"
    out = core.shot_input_changed(plan_doc, storyboard, direction_doc, edited_script)
    assert out  # the fixture's three shots share one beat list
    assert all(causes == ["script"] for causes in out.values())


def test_shot_input_changed_on_older_plans():
    plan_doc, storyboard, direction_doc = _plan_with_pins()
    storyboard["storyboard"]["frames"][0]["start_state"] = "edited"
    direction_doc["direction"]["shots"][1]["exit_state"] = "changed exit"
    del plan_doc["shotContexts"]
    assert core.shot_input_changed(plan_doc, storyboard, direction_doc, SCRIPT) == {"X0": ["frame"]}
    del plan_doc["framePrompts"]
    assert core.shot_input_changed(plan_doc, storyboard, direction_doc, SCRIPT) == {}


def test_refresh_shot_contexts_clears_only_the_asked_shot_and_is_none_for_an_old_plan():
    plan_doc, _, direction_doc = _plan_with_pins()
    direction_doc["direction"]["shots"][1]["exit_state"] = "changed exit"
    out = core.refresh_shot_contexts(
        plan_doc, plan_doc["plan"], direction_doc["direction"], SCRIPT, ["X1"]
    )
    assert list(out) == ["X1"] and out["X1"] != plan_doc["shotContexts"]["X1"]
    del plan_doc["shotContexts"]
    assert core.refresh_shot_contexts(
        plan_doc, plan_doc["plan"], direction_doc["direction"], SCRIPT, ["X1"]
    ) is None


def test_rebuild_reference_ids_follows_the_direction_only_when_it_moved():
    direction, built = _three_shots()
    assert core.rebuild_reference_ids(built, direction, "X1") is None
    direction["shots"][1]["asset_ids"] = ["A9"]
    rebuilt = core.rebuild_reference_ids(built, direction, "X1")
    assert [j["reference_ids"] for j in rebuilt["jobs"]][1] == ["A9"]
    assert built["jobs"][1]["reference_ids"] != ["A9"]  # the input is not changed
    assert core.rebuild_reference_ids(built, direction, "NOPE") is None


def test_a_kept_shot_keeps_who_was_added_beside_its_own_list():
    """A listener in the picture, or somebody who comes in later: a keep dropped them, and their sheet with them."""
    direction, _ = _three_shots()
    extras = {"X1": ["CHAR:LATE"]}
    built = core.build_plan(SCRIPT, direction, {s["shot_id"]: 4 for s in direction["shots"]}, extras)
    assert core.rebuild_reference_ids(built, direction, "X1", extras["X1"]) is None  # nothing moved
    direction["shots"][1]["asset_ids"] = ["A9"]
    refs = lambda e: core.rebuild_reference_ids(built, direction, "X1", e)["jobs"][1]["reference_ids"]  # noqa: E731
    assert refs(extras["X1"]) == ["A9", "CHAR:LATE"] and refs(None) == ["A9"] and refs(["A9"]) == ["A9"]


# --- #1027 S11: frame currency with the sheets it was drawn from -----------------------------

_SHOT_CASES = json.loads(
    (Path(__file__).parent / "fixtures" / "rc3_shot_currency_cases.json").read_text(encoding="utf-8")
)


@pytest.mark.parametrize("case", _SHOT_CASES["frameReferences"], ids=lambda c: c["name"])
def test_frame_image_current_with_live_sheets_follows_shared_fixture(case):
    assert core.frame_image_current(case["frame"], case["storyboard"], case["sources"]) is case["expect"]


def test_frame_image_current_without_sources_ignores_references():
    case = _SHOT_CASES["frameReferences"][1]  # a used sheet was redrawn
    assert core.frame_image_current(case["frame"], case["storyboard"]) is True


def test_a_frame_drawn_before_the_merge_is_not_compared_on_what_it_sent():
    """Merge of integration/rc4-redesign with sandbox: a frame with no ``inputReferences`` (drawn before the merge)
    recorded in ``references`` what it sent, e.g. an identity crop in place of the sheet. That is never the plain
    sheet pairs, so it is not compared: the approved frame stays current and approved."""
    case = _SHOT_CASES["frameReferences"][0]  # references match the live sheets
    sent = [{**r, "imageRef": r["imageRef"] + "#identity-crop"} for r in case["frame"]["inputReferences"]]
    frame = {k: v for k, v in case["frame"].items() if k != "inputReferences"}
    frame.update(references=sent, imageKey="k", approval={"imageKey": "k"})
    assert core.input_references(frame) is None
    assert core.frame_image_current(frame, case["storyboard"], case["sources"]) is True
    assert core.storyboard_approved(case["storyboard"], [frame], case["sources"]) is True
    # The same record as ``inputReferences`` (drawn after the merge) is compared and is stale.
    assert core.frame_image_current({**frame, "inputReferences": sent}, case["storyboard"], case["sources"]) is False


def test_storyboard_approved_is_false_when_one_frame_used_a_redrawn_sheet():
    case = _SHOT_CASES["frameReferences"][1]
    frame = {**case["frame"], "imageKey": "k", "approval": {"imageKey": "k"}}
    assert core.storyboard_approved(case["storyboard"], [frame]) is True
    assert core.storyboard_approved(case["storyboard"], [frame], case["sources"]) is False


# --- #1027 S12: clip currency with the sheets and the line it rendered with ------------------


@pytest.mark.parametrize("case", _SHOT_CASES["clips"], ids=lambda c: c["name"])
def test_clip_is_current_with_live_sheets_and_line_follows_shared_fixture(case):
    got = core.clip_is_current(
        case["clip"], case["frame"], case["storyboard"], case["plan_doc"],
        case["sources"], case["direction"], case["script"],
        voices=case.get("voices"), picks=case.get("picks"), clips=case.get("clips"),
    )
    assert got is case["expect"]


def test_clip_is_current_without_voices_ignores_the_recorded_voices():
    case = [c for c in _SHOT_CASES["clips"] if c["name"] == "new clip, one speaker's voice changed: stale"][0]
    args = (case["clip"], case["frame"], case["storyboard"], case["plan_doc"], case["sources"],
            case["direction"], case["script"])
    assert core.clip_is_current(*args) is True
    assert core.clip_is_current(*args, voices=case["voices"], picks={}) is False


def test_clip_is_current_without_the_new_inputs_ignores_references_and_line():
    stale = [c for c in _SHOT_CASES["clips"] if c["name"] == "a used sheet was redrawn: stale"][0]
    assert core.clip_is_current(stale["clip"], stale["frame"], stale["storyboard"], stale["plan_doc"]) is True
    edited = [c for c in _SHOT_CASES["clips"] if c["name"] == "the line text was edited: stale"][0]
    assert core.clip_is_current(
        edited["clip"], edited["frame"], edited["storyboard"], edited["plan_doc"], edited["sources"]
    ) is True


# --- #1027 S6: what a plan pins, and the causes of a note (shared with the frontend) ---------

_CONTEXTS = _SHOT_CASES["contexts"]


def test_shot_contexts_pins_match_shared_fixture():
    got = core.shot_contexts(
        _CONTEXTS["script"], _CONTEXTS["direction"], _CONTEXTS["plan"], _CONTEXTS["brief"]
    )
    assert got == _CONTEXTS["pins"]


@pytest.mark.parametrize("case", _CONTEXTS["cases"], ids=lambda c: c["name"])
def test_shot_input_changed_follows_shared_fixture(case):
    got = core.shot_input_changed(
        case["planDoc"], case["storyboard"], {"direction": case["direction"]}, case["script"]
    )
    assert got == case["expected"]


# --- #1037 D9: on-screen text currency for frames and clips ---------------------------------


def _current_clip_case():
    return [c for c in _SHOT_CASES["clips"] if c["name"] == "references and line match: current"][0]


def _clip_args(case):
    return (case["clip"], case["frame"], case["storyboard"], case["plan_doc"], case["sources"],
            case["direction"], case["script"])


def test_scene_text_none_changes_nothing_for_frames_and_clips():
    case = _current_clip_case()
    assert core.clip_is_current(*_clip_args(case)) is True
    assert core.frame_image_current(case["frame"], case["storyboard"], case["sources"], None) is True


def test_old_clip_and_frame_without_scene_text_stale_when_the_shot_now_has_text():
    case = _current_clip_case()
    now = {case["clip"]["shotId"]: {"I_NOTE": "가자"}}
    assert core.clip_is_current(*_clip_args(case), scene_texts=now) is False
    assert core.frame_image_current(case["frame"], case["storyboard"], case["sources"], now) is False


def test_old_clip_without_scene_text_stays_current_when_the_shot_has_no_text():
    case = _current_clip_case()
    assert core.clip_is_current(*_clip_args(case), scene_texts={}) is True
    assert core.clip_is_current(*_clip_args(case), scene_texts={case["clip"]["shotId"]: {}}) is True


def test_text_edit_stales_only_the_shot_that_shows_it():
    case = _current_clip_case()
    shot = case["clip"]["shotId"]
    clip = {**case["clip"], "sceneText": {"I_NOTE": "가자"}}
    frame = {**case["frame"], "sceneText": {"I_NOTE": "가자"}}
    args = (clip, frame, case["storyboard"], case["plan_doc"], case["sources"], case["direction"], case["script"])
    assert core.clip_is_current(*args, scene_texts={shot: {"I_NOTE": "가자"}}) is True
    assert core.clip_is_current(*args, scene_texts={shot: {"I_NOTE": "가자!"}}) is False
    # an edit that only touches another shot leaves this clip alone
    assert core.clip_is_current(*args, scene_texts={shot: {"I_NOTE": "가자"}, "OTHER": {"I_NOTE": "x"}}) is True
