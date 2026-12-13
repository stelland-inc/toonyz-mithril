"""CC-8 (``rc4_cast_integrity_enabled``; character consistency audit G-09): a keyframe's references, identity crops and
cast context travel with its picture into history, and a restore brings back the restored draw's own (or none), never the
outgoing draw's.

Invented data only. Offline and $0.
"""

from __future__ import annotations

import copy
import inspect

import pytest

from app.core import rc3_storyboard as core
from tests import test_rc4_fact_gate_step6 as _step6

registered = _step6.registered  # the shared fixture (offline handlers), bound by name
SWITCH = "rc4_cast_integrity_enabled"

OLD = {"imageKey": "old", "imageUrl": "u-old", "drawnAt": 1, "prompt": "T", "imagePrompt": "T", "costUsd": 0.1,
       "references": [{"assetId": "CHAR:C_A", "imageRef": "https://cdn/a-old.png"}],
       "identityRefs": {"C_A": {"crops": ["face"], "cropKey": "k-old"}},
       "castContext": {"profile": "draw", "digest": "d-old"}, "castImageKey": "old"}
NOW = {"imageKey": "now", "imageUrl": "u-now", "drawnAt": 2, "prompt": "T", "imagePrompt": "T",
       "references": [{"assetId": "CHAR:C_A", "imageRef": "https://cdn/a-now.png"}],
       "identityRefs": {"C_A": {"crops": ["face", "body"], "cropKey": "k-now"}},
       "castContext": {"profile": "draw", "digest": "d-now"}, "castImageKey": "now"}


def test_the_switch_is_off_by_default_in_no_profile_and_needs_the_reference_budget():
    from app.config import Settings
    from app.core import rc3_profiles
    from tests.contracts.switch_matrix.registry import SWITCHES

    assert Settings.model_fields[SWITCH].default is False
    assert all(SWITCH not in profile for profile in rc3_profiles.PROFILES.values())
    line = next(s for s in SWITCHES if s.name == SWITCH)
    assert line.needs == ("rc3_reference_integrity_enabled", "rc3_shot_spec_enabled")  # slice 2: the strict cast
    assert core.CAST_EVIDENCE == ("references", "identityRefs", "legacyReference", "styleProfile", "inputReferences",
                                  "castContext")


def test_a_history_entry_keeps_the_draws_people_only_with_the_switch():
    entry = core.history_entry(NOW)
    assert not any(f in entry for f in core.CAST_EVIDENCE)  # off: as before
    with_cast = core.history_entry(NOW, cast=True)
    assert {f: with_cast.get(f) for f in core.CAST_EVIDENCE} == {f: NOW.get(f) for f in core.CAST_EVIDENCE}
    assert "castContext" not in core.history_entry({**NOW, "castContext": None}, cast=True)  # nothing to keep


def test_a_restore_brings_back_the_restored_draws_people_and_keeps_the_outgoing_draws_in_history():
    frame = {**NOW, "history": [core.history_entry(OLD, cast=True)]}
    fields = core.restore_frame(copy.deepcopy(frame), "old", "T", cast=True)
    assert {f: fields[f] for f in core.CAST_EVIDENCE} == {f: OLD.get(f) for f in core.CAST_EVIDENCE}
    assert fields["castImageKey"] == "old"  # the restored people are the restored picture's
    kept = fields["history"][-1]
    assert kept["imageKey"] == "now" and {f: kept.get(f) for f in core.CAST_EVIDENCE} == {
        f: NOW.get(f) for f in core.CAST_EVIDENCE}


def test_a_restore_of_a_draw_stored_before_cc8_clears_the_outgoing_draws_people():
    before = core.history_entry(OLD)  # stored with the switch off: no people
    fields = core.restore_frame({**NOW, "history": [before]}, "old", "T", cast=True)
    assert all(fields[f] is None for f in core.CAST_EVIDENCE)  # never the outgoing draw's


def test_off_a_restore_is_as_before():
    frame = {**NOW, "history": [core.history_entry(OLD, cast=True)]}
    fields = core.restore_frame(copy.deepcopy(frame), "old", "T")
    assert not any(f in fields for f in core.CAST_EVIDENCE)
    assert "references" not in fields["history"][-1]


def test_the_restore_service_and_the_keyframe_pass_the_switch():
    from app.services import firestore
    from app.workers.handlers import rc3_frame_generation

    service = inspect.getsource(firestore.Rc3RunService.restore_frame)
    assert '**({"cast": True} if get_settings().rc4_cast_integrity_enabled else {})' in service
    frame = inspect.getsource(rc3_frame_generation.process_rc3_frame)
    read = frame.index("earlier_cast = rc3_storyboard.cast_evidence_of(before) if settings.rc4_cast_integrity_enabled")
    drawing = frame.index('"references": references,', read)
    assert drawing > read  # read before this draw writes its references
    assert "**({rc3_storyboard.CAST_IMAGE_KEY: None} if settings.rc4_cast_integrity_enabled else {})" in frame[
        drawing:drawing + 300]  # the drawing write clears the marker
    assert "**({rc3_storyboard.CAST_IMAGE_KEY: image_key} if settings.rc4_cast_integrity_enabled else {})" in frame


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [False, True])
async def test_a_redraw_keeps_the_earlier_draws_people_in_its_history_entry(monkeypatch, registered, on):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_rc4_fact_gate import SCENE_PACKAGE, _keyframe

    def prepare(state):
        monkeypatch.setattr(handler.settings, SWITCH, on)
        state.runs.frame.update(copy.deepcopy(OLD))

    state, _a, result, _r, _p = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), prepare)
    assert result["status"] == "completed", state.queue.failures
    entry = next(e for e in state.runs.frame["history"] if e.get("imageKey") == "old")
    if on:
        assert {f: entry.get(f) for f in core.CAST_EVIDENCE} == {f: OLD.get(f) for f in core.CAST_EVIDENCE}
    else:
        assert not any(f in entry for f in core.CAST_EVIDENCE)


def test_the_earlier_people_count_only_for_the_picture_they_were_read_with():
    earlier = core.cast_evidence_of(OLD)
    assert earlier == {"imageKey": "old", **{f: OLD.get(f) for f in core.CAST_EVIDENCE}}
    previous = {**OLD, "references": NOW["references"], "castImageKey": None}  # this draw's own references by now
    assert core.with_cast_evidence(previous, earlier)["references"] == OLD["references"]
    other = core.with_cast_evidence({**previous, "imageKey": "another"}, earlier)
    assert all(other[f] is None for f in core.CAST_EVIDENCE)  # read with another picture: nothing claimed
    assert all(core.with_cast_evidence(previous, None)[f] is None for f in core.CAST_EVIDENCE)
    assert core.cast_evidence_of(None) == {"imageKey": None, **{f: None for f in core.CAST_EVIDENCE}}


# --- review H-1: a failed draw's references are no picture's --------------------------------------------------------------


FAILED = {**OLD, "references": NOW["references"], "identityRefs": NOW["identityRefs"], "castImageKey": None,
          "status": "failed"}  # draw N failed after its "drawing" write: picture "old" with N's references


def test_review_h1_people_count_only_with_their_pictures_marker():
    assert core.own_cast(OLD)["references"] == OLD["references"]
    assert all(v is None for v in core.own_cast(FAILED).values())  # the drawing write cleared the marker
    assert all(v is None for v in core.own_cast({**OLD, "castImageKey": "another"}).values())
    assert all(v is None for v in core.own_cast({k: v for k, v in OLD.items() if k != "castImageKey"}).values())
    assert all(v is None for v in core.own_cast({**OLD, "imageKey": None, "castImageKey": None}).values())


def test_review_h1_a_redraw_after_a_failed_draw_never_stores_the_failed_draws_people():
    earlier = core.cast_evidence_of(FAILED)
    previous = {**FAILED, "references": [{"assetId": "CHAR:C_A", "imageRef": "https://cdn/a-third.png"}]}
    entry = core.history_entry(core.with_cast_evidence(previous, earlier), cast=True)
    assert entry["imageKey"] == "old" and not any(f in entry for f in core.CAST_EVIDENCE)


def test_review_h1_a_restore_after_a_failed_draw_never_stores_the_failed_draws_people():
    frame = {**FAILED, "history": [core.history_entry(NOW, cast=True)]}
    fields = core.restore_frame(frame, "now", "T", cast=True)
    outgoing = next(e for e in fields["history"] if e["imageKey"] == "old")
    assert not any(f in outgoing for f in core.CAST_EVIDENCE)
    assert fields["references"] == NOW["references"] and fields["castImageKey"] == "now"


@pytest.mark.asyncio
async def test_rereview_n1_a_draw_never_stamps_an_older_draws_people_as_its_own(monkeypatch, registered):
    """With the identity crops off, a draw writes no identityRefs: the older picture's are cleared, never kept beside the
    new picture under its marker."""
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_rc4_fact_gate import SCENE_PACKAGE, _keyframe

    def prepare(state):
        monkeypatch.setattr(handler.settings, SWITCH, True)
        monkeypatch.setattr(handler.settings, "rc3_identity_assets_enabled", False)
        monkeypatch.setattr(handler.settings, "rc4_cast_context_enabled", False)
        state.runs.frame.update(copy.deepcopy(OLD))

    state, _a, result, _r, _p = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), prepare)
    assert result["status"] == "completed", state.queue.failures
    frame = state.runs.frame
    assert frame["castImageKey"] == frame["imageKey"] != "old"
    assert frame["identityRefs"] is None and frame["castContext"] is None  # not this draw's: cleared
    assert frame["references"]  # this draw's own
    assert core.own_cast(frame)["identityRefs"] is None
    old = next(e for e in frame["history"] if e.get("imageKey") == "old")
    assert old["identityRefs"] == OLD["identityRefs"]  # the older picture keeps its own in history
