"""#1027 S14/S15 — pure carry-over rules."""

from app.core import rc3_carry

REF = [{"assetId": "CHAR:A", "imageRef": "a.png"}]


def new_frame(shot, **kw):
    return {"shotId": shot, "prompt": f"p-{shot}", "references": REF, "stylePrompt": "ink", "aspectRatio": "16:9", **kw}


def old_frame(shot, **kw):
    doc = {
        "shotId": shot, "status": "done", "prompt": f"p-{shot}", "references": REF, "stylePrompt": "ink",
        "aspectRatio": "16:9", "imageKey": f"{shot}.png", "approval": {"imageKey": f"{shot}.png"},
        "costUsd": 0.04, "jobId": "j", "order": 9, **kw,
    }
    # Merge of integration/rc4-redesign: a #1027 frame records what carry compares in ``inputReferences``.
    doc.setdefault("inputReferences", doc["references"])
    return doc


def cand(sid, order, frames):
    return {"storyboardId": sid, "shotOrder": order, "frames": frames}


def test_identical_approved_frame_carries_with_new_order_and_source():
    out = rc3_carry.frame_carry([new_frame("S1"), new_frame("S2")], [cand("sb0", ["S1", "S2"], [old_frame("S2")])])
    assert list(out) == ["S2"]
    assert out["S2"]["order"] == 1 and out["S2"]["carriedFrom"] == {"storyboardId": "sb0"}
    assert out["S2"]["approval"] == {"imageKey": "S2.png"}
    assert not {"costUsd", "jobId", "shotId"} & set(out["S2"])


def test_one_byte_difference_does_not_carry():
    for change in (
        {"prompt": "p-S1 "}, {"stylePrompt": "ink2"}, {"aspectRatio": "9:16"},
        {"references": [{"assetId": "CHAR:A", "imageRef": "b.png"}]},
    ):
        assert rc3_carry.frame_carry([new_frame("S1")], [cand("sb0", ["S1"], [old_frame("S1", **change)])]) == {}


def test_unapproved_or_unrecorded_frames_do_not_carry():
    for bad in (
        {"approval": None}, {"approval": {"imageKey": "other.png"}}, {"status": "drawing"}, {"imageKey": None},
        {"references": None},
    ):
        assert rc3_carry.frame_carry([new_frame("S1")], [cand("sb0", ["S1"], [old_frame("S1", **bad)])]) == {}


def test_changed_shot_order_or_set_carries_nothing_from_that_storyboard():
    frames = [old_frame("S1"), old_frame("S2")]
    assert rc3_carry.frame_carry([new_frame("S2"), new_frame("S1")], [cand("sb0", ["S1", "S2"], frames)]) == {}
    assert rc3_carry.frame_carry([new_frame("S1")], [cand("sb0", ["S1", "S2"], frames)]) == {}


def test_newest_candidate_wins():
    out = rc3_carry.frame_carry(
        [new_frame("S1")],
        [cand("new", ["S1"], [old_frame("S1", imageKey="n.png", approval={"imageKey": "n.png"})]),
         cand("old", ["S1"], [old_frame("S1")])],
    )
    assert out["S1"]["imageKey"] == "n.png" and out["S1"]["carriedFrom"]["storyboardId"] == "new"


def new_shot(shot, **kw):
    return {
        "shotId": shot, "jobKey": f"VJ-{shot}", "providerPrompt": "pp", "durationSec": 6, "references": REF,
        "spokenLine": None, "aspectRatio": "16:9", "frameImageKey": "k", **kw,
    }


def old_clip(shot, **kw):
    doc = {
        "shotId": shot, "status": "done", "videoKey": "v.mp4", "providerPrompt": "pp", "durationSec": 6,
        "references": REF, "spokenLine": None, "aspectRatio": "16:9", "frameImageKey": "k",
        "jobId": "j", "costUsd": 1.0, "order": 5, "jobKey": "OLD", **kw,
    }
    # Merge of integration/rc4-redesign: a #1027 clip records what carry compares in ``inputReferences``.
    doc.setdefault("inputReferences", doc["references"])
    return doc


def test_identical_clip_carries_and_takes_the_new_job_key():
    out = rc3_carry.clip_carry([new_shot("S1")], [{"planId": "p0", "clips": [old_clip("S1")]}])
    assert out["S1"]["videoKey"] == "v.mp4" and out["S1"]["jobKey"] == "VJ-S1" and out["S1"]["order"] == 0
    assert out["S1"]["carriedFrom"] == {"planId": "p0"} and "costUsd" not in out["S1"]


def test_clip_differences_do_not_carry():
    for change in (
        {"providerPrompt": "x"}, {"durationSec": 8}, {"spokenLine": "\thi"}, {"aspectRatio": "9:16"},
        {"frameImageKey": "k2"}, {"references": []}, {"status": "failed"}, {"videoKey": None},
    ):
        assert rc3_carry.clip_carry([new_shot("S1")], [{"planId": "p0", "clips": [old_clip("S1", **change)]}]) == {}


def test_clip_from_before_1027_does_not_carry():
    clip = old_clip("S1")
    del clip["spokenLine"]
    assert rc3_carry.clip_carry([new_shot("S1")], [{"planId": "p0", "clips": [clip]}]) == {}


# --- #1037 D9: on-screen text is part of the carry key when the gate passes it ---------------


def test_frame_carry_ignores_scene_text_when_not_passed():
    out = rc3_carry.frame_carry([new_frame("S1")], [cand("sb0", ["S1"], [old_frame("S1", sceneText={"I": "a"})])])
    assert list(out) == ["S1"]


def test_frame_carry_needs_equal_scene_text_when_passed():
    kept = [old_frame("S1", sceneText={"I": "a"})]
    assert list(rc3_carry.frame_carry([new_frame("S1", sceneText={"I": "a"})], [cand("sb0", ["S1"], kept)])) == ["S1"]
    assert rc3_carry.frame_carry([new_frame("S1", sceneText={"I": "b"})], [cand("sb0", ["S1"], kept)]) == {}
    # an old frame with no record reads as {}
    assert rc3_carry.frame_carry([new_frame("S1", sceneText={"I": "a"})], [cand("sb0", ["S1"], [old_frame("S1")])]) == {}
    assert list(rc3_carry.frame_carry([new_frame("S1", sceneText={})], [cand("sb0", ["S1"], [old_frame("S1")])])) == ["S1"]


def test_clip_carry_needs_equal_scene_text_when_passed():
    def carry(new, old):
        return rc3_carry.clip_carry([new], [{"planId": "p0", "clips": [old]}])

    assert list(carry(new_shot("S1"), old_clip("S1", sceneText={"I": "a"}))) == ["S1"]  # not passed
    assert list(carry(new_shot("S1", sceneText={"I": "a"}), old_clip("S1", sceneText={"I": "a"}))) == ["S1"]
    assert carry(new_shot("S1", sceneText={"I": "b"}), old_clip("S1", sceneText={"I": "a"})) == {}
    assert carry(new_shot("S1", sceneText={"I": "a"}), old_clip("S1")) == {}
    assert list(carry(new_shot("S1", sceneText={}), old_clip("S1"))) == ["S1"]
