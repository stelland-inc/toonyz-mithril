from datetime import UTC, datetime

from app.core import rc3_auto_start as core


def _t(minute):
    return datetime(2026, 11, 13, 10, minute, tzinfo=UTC)


def test_lock_key_is_stable_and_distinct_per_stage_id_and_digest():
    key = core.lock_key("direction", "run1", "d1")
    assert key == core.lock_key("direction", "run1", "d1")
    assert len(key) == 64
    others = {
        core.lock_key("storyboard", "run1", "d1"),
        core.lock_key("direction", "run2", "d1"),
        core.lock_key("direction", "run1", "d2"),
    }
    assert key not in others and len(others) == 3


def test_lock_key_parts_cannot_run_together():
    assert core.lock_key("plan", "ab", "c") != core.lock_key("plan", "a", "bc")


def test_auto_start_record_copies_the_approval():
    approval = {"approvedBy": {"id": "u", "name": "Kim"}, "approvedAt": _t(1), "scriptDigest": "x"}
    assert core.auto_start_record("script_approval", approval) == {
        "trigger": "script_approval",
        "approvedBy": {"id": "u", "name": "Kim"},
        "approvedAt": _t(1),
    }


def test_auto_start_record_without_an_approval_has_empty_who():
    assert core.auto_start_record("direction_approval", None) == {
        "trigger": "direction_approval",
        "approvedBy": None,
        "approvedAt": None,
    }


def test_latest_frame_approval_picks_the_latest_time():
    frames = [
        {"approval": {"approvedAt": _t(5), "approvedBy": {"id": "a"}}},
        {"approval": {"approvedAt": _t(9), "approvedBy": {"id": "b"}}},
        {"approval": {"approvedAt": _t(2), "approvedBy": {"id": "c"}}},
    ]
    assert core.latest_frame_approval(frames)["approvedBy"] == {"id": "b"}


def test_latest_frame_approval_skips_frames_without_one():
    frames = [{"approval": None}, {}, {"approval": {"approvedAt": _t(1), "approvedBy": {"id": "a"}}}]
    assert core.latest_frame_approval(frames)["approvedBy"] == {"id": "a"}
    assert core.latest_frame_approval([{"approval": None}, {}]) is None
    assert core.latest_frame_approval([]) is None


def test_latest_frame_approval_without_times_falls_back_to_the_first():
    frames = [{"approval": {"approvedBy": {"id": "a"}}}, {"approval": {"approvedBy": {"id": "b"}}}]
    assert core.latest_frame_approval(frames)["approvedBy"] == {"id": "a"}


def _doc(status, digest="d", job="j"):
    return {"status": status, "scriptDigest": digest, "jobId": job}


def test_blocking_doc_running_and_ready_block():
    assert core.blocking_doc([_doc("running", job="a")], "scriptDigest", "d")["jobId"] == "a"
    assert core.blocking_doc([_doc("ready", job="b")], "scriptDigest", "d")["jobId"] == "b"


def test_blocking_doc_failed_or_other_digest_do_not_block():
    assert core.blocking_doc([_doc("failed")], "scriptDigest", "d") is None
    assert core.blocking_doc([_doc("running", digest="other")], "scriptDigest", "d") is None
    assert core.blocking_doc([], "scriptDigest", "d") is None


def test_blocking_doc_skips_a_failed_doc_to_find_a_later_ready_one():
    docs = [_doc("failed", job="x"), _doc("ready", job="y")]
    assert core.blocking_doc(docs, "scriptDigest", "d")["jobId"] == "y"


def test_auto_start_codes_are_unchanged_and_sheets_missing_is_a_separate_waiting_code():
    assert core.AUTO_START_CODES == ("already_started", "already_exists")
    assert core.WAITING_CODES == ("sheets_missing",)


def test_refusal_detail_carries_the_job_and_extra_for_auto_start_and_waiting_codes_only():
    assert core.refusal_detail("already_started", "m", "j") == {
        "code": "already_started",
        "message": "m",
        "jobId": "j",
    }
    assert core.refusal_detail("sheets_missing", "m", None, {"missing": {"characters": ["A"]}}) == {
        "code": "sheets_missing",
        "message": "m",
        "jobId": None,
        "missing": {"characters": ["A"]},
    }
    # Merge of origin/sandbox (#1025) into integration: every other refusal stays {code, message} (audit P0.3,
    # UX-08), with no job and no extra keys.
    assert core.refusal_detail("script_not_approved", "m", None, {"missing": {}}) == {
        "code": "script_not_approved",
        "message": "m",
    }


def test_refusal_detail_extra_never_overrides_the_fixed_keys():
    detail = core.refusal_detail("sheets_missing", "m", None, {"code": "x", "jobId": "y"})
    assert detail["code"] == "sheets_missing" and detail["jobId"] is None


def test_blocking_doc_covers_replaces_the_digest_equality():
    docs = [_doc("ready", job="a", digest="moved")]
    assert core.blocking_doc(docs, "scriptDigest", "d") is None
    assert core.blocking_doc(docs, "scriptDigest", "d", lambda doc: True)["jobId"] == "a"
    assert core.blocking_doc(docs, "scriptDigest", "d", lambda doc: False) is None
    # status still gates: a failed doc never blocks, even when it covers the version
    assert core.blocking_doc([_doc("failed")], "scriptDigest", "d", lambda doc: True) is None
