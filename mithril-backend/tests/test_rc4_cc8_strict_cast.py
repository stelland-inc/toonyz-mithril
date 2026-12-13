"""CC-8 slice 2 (``rc4_cast_integrity_enabled``; character consistency audit G-11): with the shot spec, a keyframe sends
no character sheet of someone staging does not place in the shot (neither in its visible cast nor a partner at the
frame edge), even someone the scene's graph does not know; the dropped sheets are recorded as
``specCheck.outsideScene``.

Invented data only. Offline and $0.
"""

from __future__ import annotations

import pytest

from app.core import rc3_shot_spec as spec_core
from tests import test_rc4_fact_gate_step6 as _step6

registered = _step6.registered  # the shared fixture (offline handlers), bound by name
SWITCH = "rc4_cast_integrity_enabled"

SOURCES = {f"CHAR:{e}": {"imageRef": f"https://cdn/{e.lower()}.png"} for e in ("C_A", "C_B", "C_GONE", "C_EDGE", "C_X")}
SPEC = {"visibleCast": [{"entityId": "C_A", "name": "A"}], "props": [],
        "knownCharacters": ["C_A", "C_B", "C_EDGE"], "knownProps": ["P_CUP"]}


def test_strict_drops_whoever_staging_does_not_place_in_the_shot():
    ids = ["CHAR:C_A", "CHAR:C_B", "CHAR:C_X", "ITEM:I_NEW", "BG:L1"]
    before = spec_core.validate(SPEC, ids, SOURCES)
    assert before["assetIds"] == ["CHAR:C_A", "CHAR:C_X", "ITEM:I_NEW", "BG:L1"]  # unknown to the graph: kept, as before
    assert "outsideScene" not in before
    strict = spec_core.validate(SPEC, ids, SOURCES, strict=True)
    assert strict["assetIds"] == ["CHAR:C_A", "ITEM:I_NEW", "BG:L1"]  # an unknown item is not a person: kept
    assert strict["dropped"] == ["CHAR:C_B", "CHAR:C_X"] and strict["outsideScene"] == ["CHAR:C_X"]
    assert strict["missing"] == [] and strict["added"] == []


def test_strict_keeps_the_visible_cast_and_a_partner_at_the_frame_edge():
    ids = ["CHAR:C_EDGE", "CHAR:C_X"]
    out = spec_core.validate(SPEC, ids, SOURCES, partners=["C_EDGE", "C_X"], strict=True)
    assert out["assetIds"][:2] == ["CHAR:C_EDGE", "CHAR:C_X"]  # partners, kept for hair and outfit only
    assert out["outsideScene"] == [] and "CHAR:C_A" in out["added"]
    undrawn = spec_core.validate(SPEC, ["CHAR:C_NEW"], SOURCES, partners=["C_NEW"], strict=True)
    assert "CHAR:C_NEW" not in undrawn["outsideScene"]  # a partner without a drawn sheet is never "outside the scene"
    assert "outsideScene" in spec_core.validate(SPEC, ["CHAR:C_X"], SOURCES, partners=[], strict=True)


def test_without_a_spec_strict_changes_nothing():
    assert spec_core.validate(None, ["CHAR:C_X"], SOURCES, strict=True) == {
        "assetIds": ["CHAR:C_X"], "missing": [], "added": [], "dropped": []}


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [False, True])
async def test_a_keyframe_sends_no_sheet_of_someone_outside_the_shot(monkeypatch, registered, on):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_cd105_handoff_off_baseline import DEMO_ON, keyframe_env

    state, _asked = keyframe_env(monkeypatch, "S02_SH01")
    for name in DEMO_ON:
        monkeypatch.setattr(handler.settings, name, True)
    monkeypatch.setattr(handler.settings, SWITCH, on)
    stranger = "CHAR:C_STRANGER"  # a Direction person no shot of this scene places
    state.runs.direction["assetSources"][stranger] = {"imageRef": "https://cdn/stranger.png", "name": "Stranger"}
    board = state.runs.storyboard["storyboard"]["frames"][0]
    board["asset_ids"] = [*board.get("asset_ids", []), stranger]
    result = await handler.process_rc3_frame("frame-1")
    assert result["status"] == "completed", state.queue.failures
    frame = state.runs.frame
    sent = [r.get("assetId") for r in frame["references"]]
    spec = frame["shotSpec"]
    placed = {c["entityId"] for c in spec["visibleCast"]}
    if on:
        assert stranger not in sent and stranger in frame["specCheck"]["outsideScene"]
        assert set(frame["specCheck"]["outsideScene"]) <= set(frame["specCheck"]["dropped"])
        # Every person whose sheet went out is one staging places in this shot.
        assert {a[len("CHAR:"):] for a in sent if a and a.startswith("CHAR:")} <= placed
    else:
        assert stranger in sent and "outsideScene" not in frame["specCheck"]
    request = state.provider.requests[-1][0]
    assert ("Stranger" in request.reference_labels) is (not on)  # what the image model was sent
    assert len(request.reference_images) == len(request.reference_labels)


def test_the_switch_is_off_by_default_in_no_profile_and_needs_the_shot_spec():
    from app.config import Settings
    from app.core import rc3_profiles
    from tests.contracts.switch_matrix.registry import SWITCHES

    assert Settings.model_fields[SWITCH].default is False
    assert all(SWITCH not in profile for profile in rc3_profiles.PROFILES.values())
    line = next(s for s in SWITCHES if s.name == SWITCH)
    assert set(line.needs) == {"rc3_reference_integrity_enabled", "rc3_shot_spec_enabled"}


# --- review: a partner through the handler, the fact gate, an alias -------------------------------------------------------


@pytest.mark.asyncio
async def test_review_a_cd109_partner_at_the_frame_edge_is_still_sent_with_strict_on(monkeypatch, registered):
    from tests.test_cd109_step5_request import _on

    def prepare(state, handler):
        monkeypatch.setattr(handler.settings, SWITCH, True)

    frame, request, _asked = await _on(monkeypatch, "S03_SH02", "cards", prepare=prepare)
    assert frame["specCheck"]["partners"] == ["CHAR:C_MINA"] and frame["specCheck"]["outsideScene"] == []
    assert "CHAR:C_MINA" in [r["assetId"] for r in frame["references"]]


@pytest.mark.asyncio
@pytest.mark.parametrize("on,spec", [(False, True), (True, True), (True, False)])
async def test_review_m1_the_fact_gate_never_checks_or_freezes_a_sheet_strict_will_drop(monkeypatch, registered, on,
                                                                                        spec):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_rc4_fact_gate import SCENE_PACKAGE, _keyframe

    stranger = "CHAR:C_STRANGER"

    def prepare(state):
        monkeypatch.setattr(handler.settings, SWITCH, on)
        monkeypatch.setattr(handler.settings, "rc3_shot_spec_enabled", spec)
        state.runs.direction["assetSources"][stranger] = {"imageRef": "https://cdn/stranger.png", "name": "Stranger"}
        board = state.runs.storyboard["storyboard"]["frames"][0]
        board["asset_ids"] = [*board.get("asset_ids", []), stranger]

    state, _a, result, _r, _p = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), prepare)
    gate = state.runs.frame.get("factGate") or {}
    about = str({k: gate.get(k) for k in ("tasks", "snapshot", "versions")})
    if on and spec:  # not held for, checked, pinned or frozen: the stranger is not in this shot
        assert result["status"] == "completed", state.queue.failures
        assert "C_STRANGER" not in about and "stranger.png" not in about
    else:  # as before (without the shot spec nothing is dropped later, so the gate must see everyone up front)
        codes = {(x.get("code"), x.get("subject")) for x in gate.get("tasks") or []}
        assert "stranger.png" in str(gate.get("snapshot"))  # checked with the pictures before anything is paid
        assert ("FACT_REFERENCE_UNTRACED", stranger) not in codes  # never left to the last-moment check


def test_review_l1_an_alias_of_a_person_kept_is_not_outside_the_scene():
    sources = {"CHAR:C_A": {"imageRef": "https://cdn/a.png", "docId": "p1"},
               "CHAR:C_A_OLD": {"imageRef": "https://cdn/a.png", "docId": "p1"},
               "CHAR:C_X": {"imageRef": "https://cdn/x.png", "docId": "p2"}}
    out = spec_core.validate(SPEC, ["CHAR:C_A_OLD", "CHAR:C_X"], sources, strict=True)
    assert out["assetIds"] == ["CHAR:C_A"]  # the placed person's own sheet, once
    assert out["dropped"] == ["CHAR:C_A_OLD", "CHAR:C_X"] and out["outsideScene"] == ["CHAR:C_X"]
    assert spec_core.validate(SPEC, ["CHAR:C_A_OLD"], {**sources, "CHAR:C_A": {}}, strict=True)["outsideScene"] == [
        "CHAR:C_A_OLD"]  # nobody of that doc kept: outside the scene
