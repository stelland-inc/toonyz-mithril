"""Slice 6 review R-7 (carry-over C6-5): fact synchronisation judges a keyframe with the per-shot picture pins and the
approved crops, as the clip gate does (``rc3_clip_generation._fact_gate``). Before the fix the fact sync's Step 6 read
(``rc4_fact_gate.step6_shots``) passed neither, so a crop the owner approved again (which moves no ``base``) left the
keyframe, its clips and its cut "current" while the clip gate held the keyframe as stale.

The real Step 6 gate, the real keyframe check and the clip gate's own function run here; only the stores are faked
(invented data, P6). Nothing is paid for.
"""

from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

from app.config import get_settings
from app.core import rc4_fact_gate as g
from app.core import rc4_fact_sync as fs
from app.services import rc4_fact_gate as gate_service
from app.services import rc4_fact_sync as service
from tests import test_rc4_cc2_approved_crops as cc2

IDS = ("p", "r", "d", "s")
NARIN = "CHAR:narin"
PIN1 = {"version": 1, "digest": "a"}
NOW = {"base": "B1", "fingerprint": "B1", "direction": "D1", "records": {"rec-narin": PIN1},
       "pictures": {NARIN: "https://cdn/narin.png"}, "places": {}}
APPROVED = "c1"  # ``drawn_as`` of ``cc2.pinned_with_crops()``: the cut the owner approves now


def _keyframe(crops=APPROVED, *, states=None):
    versions = g.with_crops(dict(NOW), {NARIN: crops}) if crops is not None else dict(NOW)
    if states:
        versions = g.with_states(versions, states)
    return {"shotId": "S1", "imageKey": "img1",
            "factGate": {"status": "pass", "imageKey": "img1", "snapshot": {}, "versions": versions}}


def _switches(monkeypatch, *, pins=True, crops=True, identity=True):
    s = get_settings()
    for name, on in (("rc4_fact_sync_enabled", True), ("rc4_fact_gate_enabled", True),
                     ("rc4_render_contract_enabled", False), ("rc4_picture_pins_enabled", pins),
                     ("rc4_approved_crops_enabled", crops), ("rc3_identity_assets_enabled", identity),
                     ("rc3_first_frame_mode_enabled", False)):
        monkeypatch.setattr(s, name, on)


class _Runs:
    def __init__(self, keyframe):
        self.frames = [keyframe]
        self.direction = {"direction": {"shots": [{"shot_id": "S1"}]}}
        self.storyboard = {"storyboard": {"frames": [{"shot_id": "S1", "asset_ids": [NARIN]}]},
                           "factGate": {"shots": {"S1": {"status": "pass", "versions": NOW}}}}

    async def list_frames(self, *ids):
        return copy.deepcopy(self.frames)

    async def list_state_sheets(self, project_id):
        return []


@pytest.fixture
def stores(monkeypatch):
    """The stores faked; ``state.pin`` is the person's pin as the owner left it, ``state.asked`` every pin read."""
    from app.core import rc3_storyboard
    from app.services import firestore as fstore
    from app.services import rc3_direction_step3, rc4_step3_staleness

    state = SimpleNamespace(pin=cc2.pinned_with_crops(), asked=[], pin_error=None)

    async def package(runs, project_id, run_id):
        return {"entries": {}, "lookup": {}}, None

    async def approved_places(project_id, strict=False):
        return {}

    def shot(direction_doc, shot_id, **kwargs):
        return {"schema": g.SCHEMA, "shotId": shot_id, "status": g.PASS, "findings": [], "tasks": [],
                "versions": dict(NOW), "approvals": {}}

    async def pins_for(project_id, built, candidates, *, failed=None):
        people = sorted({c["assetId"] for c in candidates if str(c.get("assetId", "")).startswith("CHAR:")})
        state.asked.append(people)
        if state.pin_error is not None and failed is not None:
            failed.update(people)
            return {a: None for a in people}
        return {a: copy.deepcopy(state.pin) for a in people}

    async def live_asset_sources(runs, project_id, direction):
        return {}

    async def direction_status(*args, **kwargs):
        return {"status": "current"}

    async def get_package(*args):
        return None

    monkeypatch.setattr(gate_service, "package", package)
    monkeypatch.setattr(gate_service, "approved_places", approved_places)
    monkeypatch.setattr(gate_service, "shot", shot)
    monkeypatch.setattr(gate_service, "pins_for", pins_for)
    monkeypatch.setattr(fstore, "live_asset_sources", live_asset_sources)
    monkeypatch.setattr(rc4_step3_staleness, "direction_status", direction_status)
    monkeypatch.setattr(rc3_direction_step3, "get_package", get_package)
    monkeypatch.setattr(rc3_storyboard, "direction_changed_shots", lambda d, s: [])
    return state


async def _sync_keyframe(runs):
    report = await service.episode_report(runs, IDS, runs.direction, runs.storyboard)
    (keyframe,) = report["keyframes"]
    return keyframe


async def _clip_gate_stale(monkeypatch, runs, sheets=()) -> bool:
    """The clip gate's own judgement of the same keyframe (``rc3_clip_generation._fact_gate``)."""
    from app.workers.handlers import rc3_clip_generation as clip

    async def ability_parts(*args, **kwargs):
        return None, None

    async def state_sheets_for(runs, project_id, candidates, always=False):
        return [dict(s) for s in sheets]

    monkeypatch.setattr(clip, "ability_parts", ability_parts)
    monkeypatch.setattr(gate_service, "effect_candidates", lambda uses, profiles: [])
    monkeypatch.setattr(gate_service, "state_sheets_for", state_sheets_for)
    result, _approved = await clip._fact_gate(runs, IDS, "r", runs.direction, runs.storyboard, "S1", runs.frames[0],
                                              {}, {}, [NARIN], {})
    return any(f["code"] == g.KEYFRAME_STALE for f in result["findings"])


@pytest.mark.asyncio
async def test_a_crop_approved_again_makes_the_keyframe_stale_as_the_clip_gate_says(monkeypatch, stores):
    """R-7 itself: the keyframe was drawn with the crops ``c0``; the owner has since approved the cut ``c1``. Nothing in
    ``base`` moved. The clip gate holds the keyframe; fact sync must say it is out of date (a picture), not current."""
    _switches(monkeypatch)
    runs = _Runs(_keyframe(crops="c0"))
    assert await _clip_gate_stale(monkeypatch, runs) is True
    keyframe = await _sync_keyframe(runs)
    assert keyframe["status"] == fs.STALE and [(c["kind"], c["subject"]) for c in keyframe["causes"]] == [
        (fs.PICTURE, "S1")]
    assert stores.asked == [[NARIN]] or stores.asked[-1] == [NARIN]


@pytest.mark.asyncio
async def test_the_same_crops_approved_now_leave_the_keyframe_current_as_the_clip_gate_does(monkeypatch, stores):
    _switches(monkeypatch)
    runs = _Runs(_keyframe(crops=APPROVED))
    assert await _clip_gate_stale(monkeypatch, runs) is False
    assert (await _sync_keyframe(runs))["status"] == fs.CURRENT


@pytest.mark.asyncio
async def test_a_keyframe_drawn_before_the_approved_crops_is_stale_with_them_on(monkeypatch, stores):
    """``fresh_crops``: a picture drawn before the approved crops recorded none; with them on it is not fresh."""
    _switches(monkeypatch)
    runs = _Runs(_keyframe(crops=None))
    assert await _clip_gate_stale(monkeypatch, runs) is True
    assert (await _sync_keyframe(runs))["status"] == fs.STALE


@pytest.mark.asyncio
async def test_a_rejected_pin_makes_the_keyframe_stale(monkeypatch, stores):
    """The owner rejected the crops since: nothing is approved to draw with, so the keyframe is not fresh."""
    _switches(monkeypatch)
    stores.pin = cc2.pin(cut=cc2.cut(), crops=cc2.decided("rejected"))
    runs = _Runs(_keyframe(crops=APPROVED))
    assert await _clip_gate_stale(monkeypatch, runs) is True
    assert (await _sync_keyframe(runs))["status"] == fs.STALE


@pytest.mark.asyncio
@pytest.mark.parametrize("crops, identity", [(False, True), (True, False)])
async def test_without_the_approved_crops_acting_no_crop_is_compared(monkeypatch, stores, crops, identity):
    """As the clip gate: the crops are compared only with the approved crops and the identity pictures both on."""
    _switches(monkeypatch, crops=crops, identity=identity)
    runs = _Runs(_keyframe(crops="c0"))
    assert await _clip_gate_stale(monkeypatch, runs) is False
    assert (await _sync_keyframe(runs))["status"] == fs.CURRENT


@pytest.mark.asyncio
async def test_with_the_pins_off_nothing_is_read_and_nothing_changes(monkeypatch, stores):
    _switches(monkeypatch, pins=False)
    runs = _Runs(_keyframe(crops="c0"))
    assert (await _sync_keyframe(runs))["status"] == fs.CURRENT
    assert stores.asked == []


@pytest.mark.asyncio
async def test_a_state_sheet_is_judged_against_the_pinned_picture(monkeypatch, stores):
    """With the pins, a state sheet counts only when it was drawn from the person's pinned picture (``_state_base``),
    as the clip gate's ``state_checker(..., pins, package)``; the Direction's older picture is never the base."""
    _switches(monkeypatch, crops=False)
    monkeypatch.setattr(get_settings(), "rc3_step3_approver_uids", "owner-1")
    sheet = {"assetId": NARIN, "stateKey": "adult", "status": "approved", "imageRef": "https://cdn/narin-hurt.png",
             "baseImageRef": "https://cdn/narin-old.png", "decidedById": "owner-1",
             "decidedImageRef": "https://cdn/narin-hurt.png"}
    runs = _Runs(_keyframe(crops=None, states={NARIN: {"imageRef": sheet["imageRef"], "stateKey": "adult"}}))
    runs.direction["assetSources"] = {NARIN: {"imageRef": "https://cdn/narin-old.png"}}

    async def list_state_sheets(project_id):
        return [dict(sheet)]

    runs.list_state_sheets = list_state_sheets

    from app.core import rc4_picture_pins as pins_core

    monkeypatch.setattr(pins_core, "judge", lambda *a, **k: None)  # the pin counts for the approved record
    # The sheet was drawn from the Direction's older picture, not from the pinned one: not fresh, in both.
    assert await _clip_gate_stale(monkeypatch, runs, [sheet]) is True
    assert (await _sync_keyframe(runs))["status"] == fs.STALE
    # Drawn from the pinned picture: fresh, in both.
    sheet["baseImageRef"] = cc2.IMAGE
    assert await _clip_gate_stale(monkeypatch, runs, [sheet]) is False
    assert (await _sync_keyframe(runs))["status"] == fs.CURRENT


@pytest.mark.asyncio
async def test_a_pin_that_cannot_be_read_leaves_the_keyframe_unknown_never_current(monkeypatch, stores):
    """Review R-4's rule for the new read: a failed pin read is not judged as a change; nothing is shown current."""
    _switches(monkeypatch)
    stores.pin_error = RuntimeError("store down")
    runs = _Runs(_keyframe(crops=APPROVED))
    report = await service.episode_report(runs, IDS, runs.direction, runs.storyboard)
    (keyframe,) = report["keyframes"]
    assert keyframe["status"] == fs.UNKNOWN and "picture_pins:not_read" in report["notes"]
    assert [(c["kind"], c["subject"]) for c in keyframe["causes"]] == [(fs.UNCHECKED, fs.READS)]


def test_keyframe_people_are_the_shot_s_listed_people_and_those_its_keyframe_showed():
    board = {"storyboard": {"frames": [
        {"shot_id": "S1", "asset_ids": ["CHAR:a", "BG:room", "ITEM:cup", "CHAR:a"]},
        {"shot_id": "S2", "asset_ids": []},
        {"shot_id": "S3"},
        "not a frame", {"asset_ids": ["CHAR:x"]}]}}
    frames = [{"shotId": "S1", "factGate": {"versions": {"pictures": {"CHAR:b": "u", "ITEM:cup": "v"},
                                                         "crops": {"CHAR:z": "c"}}}},
              {"shotId": "S2", "factGate": "not a record"}, "not a doc"]
    assert gate_service.keyframe_people(board, frames) == {"S1": ["CHAR:a", "CHAR:b"], "S2": [], "S3": []}
    assert gate_service.keyframe_people({}, None) == {}


@pytest.mark.asyncio
async def test_keyframe_pins_reads_each_person_once_and_gives_each_shot_its_own(monkeypatch):
    asked = []

    async def pins_for(project_id, built, candidates, *, failed=None):
        asked.append((project_id, built, [(c["assetId"], c["kind"]) for c in candidates], failed))
        return {"CHAR:a": {"imageRef": "a"}, "CHAR:b": None}

    monkeypatch.setattr(gate_service, "pins_for", pins_for)
    board = {"storyboard": {"frames": [{"shot_id": "S1", "asset_ids": ["CHAR:a", "CHAR:b"]},
                                       {"shot_id": "S2", "asset_ids": ["CHAR:a"]}]}}
    failed: set[str] = set()
    out = await gate_service.keyframe_pins("p", {"entries": {}}, board, [], failed=failed)
    assert out == {"S1": {"CHAR:a": {"imageRef": "a"}, "CHAR:b": None}, "S2": {"CHAR:a": {"imageRef": "a"}}}
    assert asked == [("p", {"entries": {}}, [("CHAR:a", "sheet"), ("CHAR:b", "sheet")], failed)]


@pytest.mark.asyncio
async def test_pins_for_collects_the_people_whose_pin_could_not_be_read(monkeypatch):
    from app.core import rc4_picture_pins as pins_core
    from app.services import firestore as fstore

    monkeypatch.setattr(pins_core, "entry_of", lambda built, script_id: (None, f"rec_{script_id}", "adult"))

    class _Doc:
        def __init__(self, path):
            self.path = path

        async def get(self):
            if "rec_b" in self.path:
                raise RuntimeError("down")
            return SimpleNamespace(exists=True, to_dict=lambda: {"pinned": self.path})

    monkeypatch.setattr(fstore, "get_db", lambda: SimpleNamespace(document=_Doc))
    candidates = [{"assetId": "CHAR:a", "kind": "sheet"}, {"assetId": "CHAR:b", "kind": "sheet"}]
    failed: set[str] = set()
    out = await gate_service.pins_for("p", {}, candidates, failed=failed)
    assert out["CHAR:a"] == {"pinned": "projects/p/rc3StatePictures/rec_a__adult"} and out["CHAR:b"] is None
    assert failed == {"CHAR:b"}
    assert await gate_service.pins_for("p", {}, candidates) == out  # without ``failed``: as before


# --- mutation follow-up (step end, 2026-12-16): the survivors on changed lines that were gaps ----------------------------


def test_keyframe_people_never_unpack_a_pictures_record_that_is_not_a_map():
    board = {"storyboard": {"frames": [{"shot_id": "S1", "asset_ids": ["CHAR:a"]}]}}
    frames = [{"shotId": "S1", "factGate": {"versions": {"pictures": ["CHAR:q"]}}}]
    assert gate_service.keyframe_people(board, frames) == {"S1": ["CHAR:a"]}


@pytest.mark.asyncio
async def test_keyframe_pins_without_failed_reads_as_before(monkeypatch):
    """``failed`` is optional: a pin that cannot be read is None, nothing is collected and nothing raises."""
    from app.core import rc4_picture_pins as pins_core
    from app.services import firestore as fstore

    monkeypatch.setattr(pins_core, "entry_of", lambda built, script_id: (None, f"rec_{script_id}", "adult"))

    class _Doc:
        def __init__(self, path):
            self.path = path

        async def get(self):
            raise RuntimeError("down")

    monkeypatch.setattr(fstore, "get_db", lambda: SimpleNamespace(document=_Doc))
    board = {"storyboard": {"frames": [{"shot_id": "S1", "asset_ids": ["CHAR:a"]}]}}
    assert await gate_service.keyframe_pins("p", {}, board, []) == {"S1": {"CHAR:a": None}}


def _step6(monkeypatch, keyframe, **kwargs):
    def shot(direction_doc, shot_id, **kw):
        return {"schema": g.SCHEMA, "shotId": shot_id, "status": g.PASS, "findings": [], "tasks": [],
                "versions": dict(NOW), "approvals": {}}

    monkeypatch.setattr(gate_service, "shot", shot)
    runs = _Runs(keyframe)
    out = gate_service.step6_shots(runs.direction, runs.storyboard, [keyframe], built={"entries": {}}, refused=None,
                                   sources={}, keyframe_fixes=False, rooms={}, **kwargs)
    return [f["code"] for f in out["shots"]["S1"]["findings"]]


def test_step6_compares_crops_only_when_asked(monkeypatch):
    """With the pins but without ``crops`` (its default), the crops are not compared, as the clip gate with the approved
    crops off; with ``crops`` they are."""
    pins = {"S1": {NARIN: cc2.pinned_with_crops()}}
    assert _step6(monkeypatch, _keyframe(crops="c0"), pins=pins) == []
    assert _step6(monkeypatch, _keyframe(crops="c0"), pins=pins, crops=True) == [g.KEYFRAME_STALE]
    assert _step6(monkeypatch, _keyframe(crops=APPROVED), pins=pins, crops=True) == []


def test_step6_without_pins_keeps_a_state_sheet_keyframe_fresh_as_before(monkeypatch):
    """Off: a keyframe drawn from an owner-approved state sheet based on the Direction's picture stays fresh (no pin is
    the base), exactly as before R-7."""
    monkeypatch.setattr(get_settings(), "rc3_step3_approver_uids", "owner-1")
    sheet = {"assetId": NARIN, "stateKey": "adult", "status": "approved", "imageRef": "https://cdn/narin-hurt.png",
             "baseImageRef": "https://cdn/narin-old.png", "decidedById": "owner-1",
             "decidedImageRef": "https://cdn/narin-hurt.png"}
    keyframe = _keyframe(crops=None, states={NARIN: {"imageRef": sheet["imageRef"], "stateKey": "adult"}})

    def shot(direction_doc, shot_id, **kw):
        return {"schema": g.SCHEMA, "shotId": shot_id, "status": g.PASS, "findings": [], "tasks": [],
                "versions": dict(NOW), "approvals": {}}

    monkeypatch.setattr(gate_service, "shot", shot)
    runs = _Runs(keyframe)
    runs.direction["assetSources"] = {NARIN: {"imageRef": "https://cdn/narin-old.png"}}
    out = gate_service.step6_shots(runs.direction, runs.storyboard, [keyframe], built={"entries": {}}, refused=None,
                                   sources={}, keyframe_fixes=False, state_sheets=[sheet], rooms={})
    assert out["shots"]["S1"]["findings"] == []


@pytest.mark.asyncio
async def test_no_pin_note_when_every_pin_was_read(monkeypatch, stores):
    _switches(monkeypatch)
    runs = _Runs(_keyframe(crops=APPROVED))
    report = await service.episode_report(runs, IDS, runs.direction, runs.storyboard)
    assert "picture_pins:not_read" not in report["notes"] and report["keyframes"][0]["status"] == fs.CURRENT
