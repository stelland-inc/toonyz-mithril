"""#1105 step 4: the ``now`` reader of the final approval (R3, R5).

Proved: a stale clip gives ``clips_stale``; a shot in the cut doc's ``leftOut`` gives ``shots_left_out``; a draw that is
not the chosen one stays current (it is in ``drawKeys``); the pins carry what the cut used; the rule accepts the ``now``
built for an unchanged chain and names a redo; a failed sheet read fails closed (``sheets_unreadable``); part count D11.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.core import rc3_final_approval as rule
from app.core import rc3_video
from app.core.rc3_workflow import ApprovalRefusedError
from app.services import firestore as firestore_service
from app.services import rc3_final_approval_inputs as inputs
from app.workers.handlers import rc3_lipsync


class FakeRuns:
    def __init__(self, *, clips: list[dict], cut: dict | None = None):
        self._clips, self._cut = clips, cut

    async def get_run(self, *a):
        return {
            "views": {"scriptDigest": "S1"},
            "approval": {"scriptDigest": "S1"},
            "script": {},
            "source": {},
        }

    async def get_direction(self, *a):
        return {"directionDigest": "D1", "approval": {"directionDigest": "D1"}, "direction": {"shots": []}}

    async def get_storyboard(self, *a):
        return {"storyboardDigest": "B1", "storyboard": {"frames": [{"shot_id": "a"}, {"shot_id": "b"}]}}

    async def get_video_plan(self, *a):
        return {"framePrompts": {"a": "x", "b": "y"}, "plan": {"jobs": []}}

    async def get_cut(self, *a):
        return self._cut

    async def list_frames(self, *a):
        return [{"shotId": "a", "imageKey": "img-a"}, {"shotId": "b", "imageKey": "img-b"}]

    async def list_clips(self, *a):
        return self._clips


def clip(shot: str, key: str, history: list[str] | None = None, drawn: str | None = None) -> dict:
    return {
        "shotId": shot,
        "videoKey": key,
        "history": [{"videoKey": k} for k in history or []],
        "drawnAt": drawn,
    }


@pytest.fixture(autouse=True)
def readers(monkeypatch):
    async def source_match(project_id, run):
        return "current", "part_matches"

    async def changed(runs, project_id, direction):
        return []

    async def sources(runs, project_id, direction):
        return {}

    async def voice_context(project_id):
        return {}, {}, {}

    monkeypatch.setattr(firestore_service, "_script_source_match", source_match)
    monkeypatch.setattr(firestore_service, "changed_sheets", changed)
    monkeypatch.setattr(firestore_service, "live_asset_sources", sources)
    monkeypatch.setattr(rc3_lipsync, "read_voice_context", voice_context)
    monkeypatch.setattr(rc3_video, "frame_approved", lambda *a, **k: True)
    monkeypatch.setattr(rc3_video, "clip_is_current", lambda *a, **k: True)
    monkeypatch.setattr(rc3_video, "plan_is_current", lambda *a, **k: True)


def read(runs: FakeRuns, used: dict[str, str] | None = None) -> inputs.ChainReading | None:
    return asyncio.run(
        inputs.read_chain(
            runs, "p1", run_id="r", direction_id="d", storyboard_id="s", plan_id="pl", cut_id="c",
            used_draws=used or {"a": "va", "b": "vb"},
        )
    )


def done_cut(**extra: Any) -> dict:
    return {"status": "completed", "videoKey": "cut-key", "leftOut": [], **extra}


def test_unchanged_chain_has_no_changes_and_no_codes():
    reading = read(FakeRuns(clips=[clip("a", "va"), clip("b", "vb")], cut=done_cut()))
    assert reading is not None
    record = {"cut": {"videoKey": "cut-key"}, "cutMadeAt": "2026-12-11T00:00:00Z", "pins": reading.pins}
    assert rule.final_approval_changes(record, reading.now) == []
    assert reading.codes == []
    assert reading.plan_current and reading.storyboard_approved_all


def test_pins_carry_what_the_cut_used():
    reading = read(FakeRuns(clips=[clip("a", "va"), clip("b", "vb")], cut=done_cut()))
    pins = {(p["kind"], p["id"]): p["pin"] for p in reading.pins}
    assert pins[("script", "r")] == "S1"
    assert pins[("direction", "d")] == "D1"
    assert pins[("storyboard", "s")] == "B1"
    assert pins[("frame", "a")] == "img-a"
    assert pins[("draw", "b")] == "vb"


def test_stale_clip_gives_clips_stale(monkeypatch):
    monkeypatch.setattr(rc3_video, "clip_is_current", lambda c, *a, **k: c["shotId"] != "b")
    reading = read(FakeRuns(clips=[clip("a", "va"), clip("b", "vb")], cut=done_cut()))
    assert reading.stale_shots == ["b"]
    assert reading.codes == ["clips_stale"]


def test_left_out_shot_gives_shots_left_out():
    reading = read(FakeRuns(clips=[clip("a", "va")], cut=done_cut(leftOut=["b"])), used={"a": "va"})
    assert reading.left_out == ["b"]
    assert reading.codes == ["shots_left_out"]


def test_both_codes_in_order(monkeypatch):
    monkeypatch.setattr(rc3_video, "clip_is_current", lambda *a, **k: False)
    reading = read(FakeRuns(clips=[clip("a", "va")], cut=done_cut(leftOut=["b"])), used={"a": "va"})
    assert reading.codes == ["shots_left_out", "clips_stale"]


def test_a_draw_that_is_not_the_chosen_one_stays_current():
    # The cut used "va-old"; the clip now shows "va-new" with "va-old" in its history and no redo after the cut.
    reading = read(
        FakeRuns(clips=[clip("a", "va-new", history=["va-old"], drawn="2026-12-10T00:00:00Z")], cut=done_cut()),
        used={"a": "va-old"},
    )
    record = {"cut": {"videoKey": "cut-key"}, "cutMadeAt": "2026-12-11T00:00:00Z", "pins": reading.pins}
    assert rule.final_approval_changes(record, reading.now) == []


def test_a_redo_after_the_cut_is_a_shot_change():
    reading = read(
        FakeRuns(clips=[clip("a", "va", drawn="2026-12-12T00:00:00Z")], cut=done_cut()), used={"a": "va"}
    )
    record = {"cut": {"videoKey": "cut-key"}, "cutMadeAt": "2026-12-11T00:00:00Z", "pins": reading.pins}
    assert rule.final_approval_changes(record, reading.now) == [{"kind": "shot", "id": "a"}]


def test_gone_cut_and_outdated_source(monkeypatch):
    async def outdated(project_id, run):
        return "outdated", "story_changed"

    monkeypatch.setattr(firestore_service, "_script_source_match", outdated)
    reading = read(FakeRuns(clips=[clip("a", "va")], cut=None), used={"a": "va"})
    assert reading.now["cut"]["exists"] is False
    assert reading.now["sourceCurrent"] is False


def test_unknown_source_counts_as_current(monkeypatch):
    async def unknown(project_id, run):
        return "unknown", "unreadable"

    monkeypatch.setattr(firestore_service, "_script_source_match", unknown)
    reading = read(FakeRuns(clips=[clip("a", "va")], cut=done_cut()), used={"a": "va"})
    assert reading.now["sourceCurrent"] is True


def test_changed_sheets_make_the_direction_not_current(monkeypatch):
    async def changed(runs, project_id, direction):
        return ["hero"]

    monkeypatch.setattr(firestore_service, "changed_sheets", changed)
    reading = read(FakeRuns(clips=[clip("a", "va")], cut=done_cut()), used={"a": "va"})
    assert reading.now["direction"]["current"] is False
    assert reading.changed_sheets == ["hero"]


def test_unreadable_sheets_fail_closed(monkeypatch):
    async def boom(runs, project_id, direction):
        raise RuntimeError("firestore down")

    monkeypatch.setattr(firestore_service, "changed_sheets", boom)
    with pytest.raises(ApprovalRefusedError) as raised:
        read(FakeRuns(clips=[clip("a", "va")], cut=done_cut()), used={"a": "va"})
    assert raised.value.code == "sheets_unreadable"


def test_missing_doc_returns_none():
    runs = FakeRuns(clips=[], cut=None)

    async def gone(*a):
        return None

    runs.get_storyboard = gone  # type: ignore[method-assign]
    assert read(runs) is None


@pytest.mark.parametrize(
    ("splits", "chapter", "expected"),
    [(["a", "b", "c"], None, 3), ([], "text", 1), ([], None, 0), (["a"], "text", 1)],
)
def test_part_count(monkeypatch, splits, chapter, expected):
    async def texts(project_id):
        return splits

    async def chapter_text(project_id):
        return chapter

    monkeypatch.setattr(firestore_service, "_rc3_split_texts", texts)
    monkeypatch.setattr(firestore_service, "_rc3_chapter_text", chapter_text)
    assert asyncio.run(inputs.part_count("p1")) == expected


def test_stage_2f_an_earlier_take_made_from_other_positions_is_stale(monkeypatch):
    """Review of 2026-12-23, finding 3: the clip's last take is right, the cut uses the one from its history."""
    from app.config import get_settings
    from app.core import rc4_staging_versions as staging

    def stamp(digest, key):
        return {staging.STAMP: {"schema": staging.SCHEMA, "digest": digest, "videoKey": key}}

    first = {**clip("a", "new"), **stamp("now", "new"), "history": [{"videoKey": "old", **stamp("then", "old")}]}

    class Runs(FakeRuns):
        async def get_direction(self, *a):
            return {**await super().get_direction(*a), staging.FIELD: {
                "schema": staging.SCHEMA, "digest": "s", "scenes": {}, "shots": {"a": "now", "b": "now"}}}

    runs = Runs(clips=[first, {**clip("b", "vb"), **stamp("now", "vb")}])
    for on, used, stale in ((True, "old", ["a"]), (True, "new", []), (False, "old", [])):
        monkeypatch.setattr(get_settings(), "rc4_staging_versions_enabled", on)
        assert read(runs, {"a": used, "b": "vb"}).stale_shots == stale
