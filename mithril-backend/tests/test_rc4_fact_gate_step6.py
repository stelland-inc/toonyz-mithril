"""Fact authority, the gaps closed after Slice 1: every picture that may be sent is checked before anything is paid for
(state sheets, zone views, plates, effects, crops, continuity pictures), and Step 6 (the 06 plan job and each clip)
requires keyframes that passed the gate for their current picture, from facts still current.

Invented data only (P6). Offline and $0: the handler tests assert that a held shot reaches no image, video, voice or
text provider and books no credit.
"""

from __future__ import annotations

import copy

import pytest

from app.core import rc4_fact_gate as g
from tests.test_rc4_fact_gate import (  # noqa: F401 - shared fixtures and data
    APPROVERS,
    OWNER,
    SCENE_PACKAGE,
    SOURCES,
    _check,
    _codes,
    _direction,
    _facts,
    _fake_places,
    _package,
    _scene,
    _spec,
    room_read,
    use_places,
)


@pytest.fixture
def registered(monkeypatch):
    """As ``tests/test_rc4_fact_gate.py``'s: the stamped readers, isolated, and the approver allowlist."""
    from app.config import get_settings
    from app.core import rc3_scene_graph as sg
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()
    monkeypatch.setattr(get_settings(), "rc3_step3_approver_uids", "owner-1")
    _fake_places(monkeypatch)

# --- pictures ------------------------------------------------------------------------------------------------------------


STATE = {"assetId": "CHAR:C_JUN", "stateKey": "hurt", "status": "approved", "imageRef": "https://cdn/jun-hurt.png",
         "baseImageRef": "https://cdn/jun.png", "decidedBy": "Owner", "decidedById": "owner-1",
         "decidedImageRef": "https://cdn/jun-hurt.png"}


def test_approved_pictures():
    doc = _direction()
    found, approved = g.approved_pictures(doc, [
        {"assetId": "CHAR:C_MINA", "imageRef": "https://cdn/mina.png", "kind": "sheet"},
        {"assetId": "BG:L1", "imageRef": "https://cdn/flat.png", "kind": "view"},
        {"assetId": "CHAR:C_JUN", "imageRef": "https://cdn/jun-hurt.png", "kind": "state", "stateKey": "hurt"},
        {"assetId": "BG:L1", "imageRef": "https://cdn/flat-desk-view.png", "kind": "view"},
        {"assetId": "FX:F1", "imageRef": "https://cdn/glow.png", "kind": "effect"},
        {"assetId": "CHAR:C_MINA", "imageRef": "https://cdn/mina-redrawn.png", "kind": "sheet"},
        {"assetId": "X", "imageRef": "https://cdn/x.png", "kind": "other"},
        {"assetId": "CHAR:C_MINA", "imageRef": "", "kind": "sheet"},
        {"assetId": "CHAR:C_MINA", "imageRef": None, "kind": "sheet"},
    ], "S1", state_sheets=[STATE], approvers=APPROVERS, rooms=room_read("https://cdn/flat.png"))
    assert approved == {"https://cdn/mina.png": g.DIRECTION_COMPAT, "https://cdn/flat.png": g.STEP3,
                        "https://cdn/jun-hurt.png": g.STATE_SHEET}
    assert [(f["code"], f["subject"], f["kind"]) for f in found] == [
        (g.REFERENCE_NOT_APPROVED, "BG:L1", "view"), (g.REFERENCE_NOT_APPROVED, "FX:F1", "effect"),
        (g.REFERENCE_NOT_APPROVED, "CHAR:C_MINA", "sheet"), (g.REFERENCE_NOT_APPROVED, "X", "other")]
    assert "not an approved view of its Step 3 place record" in found[0]["message"]
    assert "effect picture, whose approval covers its words" in found[1]["message"]
    assert "a picture with no approval" in found[2]["message"] and found[2]["step"] == "step3"


@pytest.mark.parametrize("change, why", [
    ({"status": "draft"}, "it has no approved state sheet record"),
    ({"stateKey": "soaked"}, "it has no approved state sheet record"),
    ({"assetId": "CHAR:C_MINA"}, "it has no approved state sheet record"),
    ({"imageRef": "https://cdn/jun-hurt-2.png"}, "it is not the approved state sheet's picture"),
    ({"baseImageRef": "https://cdn/jun-old.png"}, "it was not drawn from the approved picture"),
    ({"decidedById": "member-2"}, "its approval is not recorded for a person on the approver list"),
    ({"decidedImageRef": "https://cdn/jun-hurt-0.png"}, "its approval was given to another picture"),  # spot-check L-a
    ({"decidedImageRef": None}, "its approval was given to another picture"),
    ({"decidedById": None, "decidedBy": "owner-1"}, "its approval is not recorded for a person"),  # a typed name
])
def test_a_state_sheet_counts_only_through_its_own_owner_approved_record(change, why):
    candidate = {"assetId": "CHAR:C_JUN", "imageRef": "https://cdn/jun-hurt.png", "kind": "state", "stateKey": "hurt"}
    found, approved = g.approved_pictures(_direction(), [candidate], "S1", state_sheets=[{**STATE, **change}],
                                          approvers=APPROVERS)
    assert approved == {} and found[0]["code"] == g.REFERENCE_NOT_APPROVED and why in found[0]["message"]
    assert "a state sheet of CHAR:C_JUN (hurt)" in found[0]["message"]
    found, approved = g.approved_pictures(_direction(), [candidate], "S1", state_sheets=[STATE], approvers=APPROVERS)
    assert found == [] and approved == {"https://cdn/jun-hurt.png": g.STATE_SHEET}
    assert g.approved_pictures(_direction(), [candidate], "S1", state_sheets=["junk", STATE])[0]  # no approvers


def test_a_character_or_object_sent_off_stage_still_needs_step3():
    package = _package(C_JUN=False)
    candidates = [{"assetId": "CHAR:C_JUN", "imageRef": "https://cdn/jun.png", "kind": "sheet"},
                  {"assetId": "ITEM:I_KNIFE", "imageRef": "https://cdn/knife.png", "kind": "sheet"},
                  {"assetId": "CHAR:C_MINA", "imageRef": "https://cdn/mina.png", "kind": "sheet"},
                  {"assetId": "BG:L1", "imageRef": "https://cdn/flat.png", "kind": "view"},
                  {"assetId": "FX:F", "imageRef": "u", "kind": "effect"}]
    found, approvals = g.extra_findings(package, SOURCES, candidates, {"CHAR:C_MINA"}, "S1")
    assert [(f["code"], f["subject"]) for f in found] == [(g.CAST_NOT_APPROVED, "C_JUN"),
                                                          (g.PROP_NOT_APPROVED, "ITEM:I_KNIFE")]
    assert found[0]["message"] == "S1 would send the sheet of CHAR:C_JUN, which has no approved Step 3 version."
    assert approvals == {}
    carded = _carded()
    carded["lookup"]["C_JUN"] = {"approved": True, "recordKey": "chr_j"}
    carded["pins"]["sheets"]["chr_j"] = {"record": {"cardId": "card-jun"}}
    found, approvals = g.extra_findings(carded, SOURCES, candidates[:1], set(), "S1")
    assert [f["code"] for f in found] == [g.SHEET_NOT_STEP3_CARD]
    assert approvals == {"CHAR:C_JUN": {"facts": g.STEP3, "card": "card-jun", "picture": g.DIRECTION_COMPAT}}
    assert g.extra_findings(carded, SOURCES, [{"assetId": "CHAR:"}, {"assetId": None}], set(), "S1") == ([], {})


def test_states_enter_the_fingerprint_and_base_stays():
    now = _check()["versions"]
    assert now["base"] == now["fingerprint"]
    assert g.with_states(now, {}) is now
    entry = {"imageRef": "https://cdn/jun-hurt.png", "stateKey": "hurt"}
    with_state = g.with_states(now, {"CHAR:C_JUN": entry})
    assert with_state["base"] == now["base"] and with_state["fingerprint"] != now["fingerprint"]
    assert with_state["states"] == {"CHAR:C_JUN": entry}
    other = g.with_states(now, {"CHAR:C_JUN": {**entry, "imageRef": "https://cdn/jun-hurt-2.png"}})
    assert other["fingerprint"] != with_state["fingerprint"]


def test_a_keyframe_drawn_from_a_state_sheet_is_fresh_while_that_sheet_stays_approved():
    """Follow-up review N1: compared by ``base`` and by the state sheets it recorded, never the whole fingerprint."""
    now = _check()["versions"]
    entry = {"imageRef": "https://cdn/jun-hurt.png", "stateKey": "hurt"}
    frame = {"imageKey": "k", "factGate": {"status": g.PASS, "imageKey": "k", "snapshot": {},
                                           "versions": g.with_states(now, {"CHAR:C_JUN": entry})}}
    still = g.state_checker(_direction(), [STATE], APPROVERS)
    assert g.keyframe_findings(frame, now, "S1", still) == []
    replaced = g.state_checker(_direction(), [{**STATE, "imageRef": "https://cdn/jun-hurt-2.png"}], APPROVERS)
    assert [f["code"] for f in g.keyframe_findings(frame, now, "S1", replaced)] == [g.KEYFRAME_STALE]
    assert [f["code"] for f in g.keyframe_findings(frame, now, "S1")] == [g.KEYFRAME_STALE]  # no checker: not fresh
    assert g.fresh(frame, now["base"], still) and not g.fresh(frame, now["base"], replaced)
    plain = {"imageKey": "k", "factGate": {"status": g.PASS, "imageKey": "k", "versions": now, "snapshot": {}}}
    assert g.keyframe_findings(plain, now, "S1") == [] and g.fresh(plain, now["base"])
    assert g.state_checker(_direction(), [STATE], APPROVERS)("CHAR:C_JUN", "junk") is False


def test_fresh():
    record = {"factGate": {"versions": {"base": "b1"}}}
    assert g.fresh(record, "b1") and not g.fresh(record, "b2") and not g.fresh(record, None)
    assert not g.fresh({}, "b1") and not g.fresh(None, "b1") and not g.fresh({"factGate": {"versions": "x"}}, "b1")


def test_final_findings_trace_every_sent_picture():
    approved = {"https://cdn/mina.png": g.DIRECTION_COMPAT}
    sent = [{"assetId": "CHAR:C_MINA", "imageRef": "https://cdn/mina.png"},
            {"assetId": "CHAR:C_MINA", "imageRef": "https://cdn/mina-face.png", "crop": "face",
             "sheetImageRef": "https://cdn/mina.png"},
            {"assetId": "CHAR:C_MINA", "imageRef": "https://cdn/mina-body.png", "crop": "body",
             "sheetImageRef": "https://cdn/other.png"},
            {"assetId": "BG:L1", "imageRef": "https://cdn/flat-2.png"},
            {"name": "a card", "imageRef": "https://cdn/c.png"},
            "junk", {"assetId": "CHAR:C_JUN", "imageRef": ""}]
    found = g.final_findings(sent, approved, "S1")
    assert [(f["code"], f["subject"], f["step"]) for f in found] == [
        (g.REFERENCE_UNTRACED, "CHAR:C_MINA", "step5"), (g.REFERENCE_UNTRACED, "BG:L1", "step5"),
        (g.REFERENCE_UNTRACED, "a card", "step5")]
    assert found[0]["imageRef"] == "https://cdn/mina-body.png"
    assert found[0]["message"] == ("S1 was about to send a picture (CHAR:C_MINA) that was not checked as approved; "
                                   "nothing was sent.")


def _carded(card="card-mina", state=None):
    package = _package()
    if state:
        package["lookup"]["C_MINA"]["stateKey"] = state
    package["pins"]["sheets"] = {"chr_m": {state or "record": {"cardId": card}}}
    return package


@pytest.mark.parametrize("package, expected", [
    (_carded(), "card-mina"), (_carded(state="st1"), "card-mina"), (_carded(card=""), None),
    (_package(), None),
])
def test_card_of(package, expected):
    assert g.card_of(package, "C_MINA") == expected


def test_the_card_step3_names_is_the_only_sheet_allowed():
    sources = copy.deepcopy(SOURCES)
    sources["CHAR:C_MINA"]["docId"] = "card-other"
    result = _check(package=_carded(), sources=sources)
    assert _codes(result) == [(g.SHEET_NOT_STEP3_CARD, "CHAR:C_MINA")] and result["status"] == g.HELD
    assert "names the sheet card-mina" in result["findings"][0]["message"]
    sources["CHAR:C_MINA"]["docId"] = "card-mina"
    assert _check(package=_carded(), sources=sources)["status"] == g.PASS
    unapproved = _carded()
    unapproved["lookup"]["C_MINA"]["approved"] = False
    assert g.card_of(unapproved, "C_MINA") is None


def test_approvals_say_where_each_approval_comes_from():
    prop = {"entityId": "p", "description": "a smartphone"}
    result = _check(package=_carded(), spec=_spec(props=[prop]),
                    sources={**copy.deepcopy(SOURCES), "CHAR:C_MINA": {**SOURCES["CHAR:C_MINA"], "docId": "card-mina"}})
    assert result["approvals"] == {
        "BG:L1": {"facts": g.STEP3, "record": "room_flat", "version": 1, "picture": g.STEP3},
        "CHAR:C_MINA": {"facts": g.STEP3, "card": "card-mina", "picture": g.DIRECTION_COMPAT},
        "ITEM:I_MINA_PHONE": {"facts": g.STEP3, "card": None, "picture": g.DIRECTION_COMPAT}}


def test_frame_and_clip_passed():
    done = {"imageKey": "k1", "factGate": {"status": g.PASS, "imageKey": "k1", "snapshot": {}}}
    assert g.frame_passed(done)
    assert not g.frame_passed({**done, "imageKey": "k2"})  # an older picture restored
    assert not g.frame_passed({**done, "factGate": {"status": g.HELD, "imageKey": "k1"}})
    assert not g.frame_passed({"imageKey": "k1"}) and not g.frame_passed({"factGate": done["factGate"]})
    assert not g.frame_passed({**done, "factGate": "pass"}) and not g.frame_passed(None)
    assert not g.frame_passed({**done, "factGate": {"status": g.PASS, "imageKey": "k1"}})  # no frozen pictures
    rendered = {"videoKey": "v1", "factGate": {"status": g.PASS, "videoKey": "v1"}}
    assert g.clip_passed(rendered)
    assert not g.clip_passed({**rendered, "videoKey": "v2"})  # redone since without the gate
    assert not g.clip_passed({"factGate": {"status": g.PASS}})  # passed, never rendered
    assert not g.clip_passed({**rendered, "factGate": {"status": g.HELD, "videoKey": "v1"}})
    assert not g.clip_passed({}) and not g.clip_passed("x") and not g.clip_passed({**rendered, "factGate": "pass"})


def test_keyframe_findings():
    now = {"base": "f1", "fingerprint": "f1"}
    passed = {"imageKey": "k1", "factGate": {"status": g.PASS, "imageKey": "k1", "versions": {"base": "f1"},
                                             "snapshot": {}}}
    assert g.keyframe_findings(passed, now, "S1") == []
    unchecked = g.keyframe_findings({"imageKey": "k1"}, now, "S1")
    assert [(f["code"], f["step"], f["level"]) for f in unchecked] == [(g.KEYFRAME_UNCHECKED, "step5", g.HOLD)]
    assert unchecked[0]["message"].startswith("The keyframe of S1 was not drawn through the fact check")
    stale = g.keyframe_findings(passed, {"base": "f2", "fingerprint": "f1"}, "S1")
    assert [(f["code"], f["was"], f["now"]) for f in stale] == [(g.KEYFRAME_STALE, "f1", "f2")]


def test_left_out_is_a_note_and_with_findings_recomputes():
    note = g.left_out("the previous shot S0", "S1", "its picture did not pass the fact check")
    assert (note["code"], note["level"], note["subject"]) == (g.ANCHOR_LEFT_OUT, g.NOTE, "the previous shot S0")
    assert note["message"] == "S1: the previous shot S0 was left out: its picture did not pass the fact check"
    passed = _check()
    assert g.with_findings(passed, [note])["status"] == g.PASS
    held = g.with_findings(passed, [g.keyframe_findings({}, {}, "S1")[0]])
    assert held["status"] == g.HELD and held["tasks"][0]["code"] == g.KEYFRAME_UNCHECKED and held["shotId"] == "S1"


# --- service: candidates ---------------------------------------------------------------------------------------------------


def test_candidates_mark_state_sheets_and_places():
    from app.services import rc4_fact_gate as service

    live = copy.deepcopy(SOURCES)
    swapped = copy.deepcopy(SOURCES)
    swapped["CHAR:C_JUN"] = {**swapped["CHAR:C_JUN"], "imageRef": "https://cdn/jun-hurt.png", "stateKey": "hurt"}
    swapped["CHAR:C_MINA"]["stateKey"] = "st"  # a state key with the base picture: the sheet itself
    out = service.candidates(["CHAR:C_MINA", "CHAR:C_JUN", "BG:L1", "CHAR:C_MINA", "ITEM:X"], swapped, live,
                             [{"assetId": "FX:F", "imageRef": "u", "kind": "effect"}])
    assert [(c["assetId"], c["kind"]) for c in out] == [
        ("CHAR:C_MINA", "sheet"), ("CHAR:C_JUN", "state"), ("BG:L1", "view"), ("ITEM:X", "sheet"), ("FX:F", "effect")]


def test_snapshot_and_from_snapshot():
    from app.services import rc4_fact_gate as service

    candidates = [{"assetId": "CHAR:C_MINA", "imageRef": "https://cdn/mina.png", "kind": "sheet"},
                  {"assetId": "CHAR:C_JUN", "imageRef": "https://cdn/jun-hurt.png", "kind": "state", "stateKey": "hurt"},
                  {"assetId": "BG:L1", "imageRef": "https://cdn/flat.png", "kind": "view"},
                  {"assetId": "FX:F", "imageRef": "https://cdn/glow.png", "kind": "effect"},
                  {"assetId": "ITEM:X", "imageRef": "https://cdn/x.png", "kind": "sheet"},
                  {"imageRef": "https://cdn/mina.png", "kind": "sheet"}]
    approved = {"https://cdn/mina.png": g.DIRECTION_COMPAT, "https://cdn/jun-hurt.png": g.STATE_SHEET,
                "https://cdn/flat.png": g.DIRECTION_COMPAT, "https://cdn/glow.png": "x"}
    snap = service.snapshot(candidates, approved)
    assert snap == {"BG:L1": {"imageRef": "https://cdn/flat.png", "source": g.DIRECTION_COMPAT},
                    "CHAR:C_JUN": {"imageRef": "https://cdn/jun-hurt.png", "source": g.STATE_SHEET, "stateKey": "hurt"},
                    "CHAR:C_MINA": {"imageRef": "https://cdn/mina.png", "source": g.DIRECTION_COMPAT}}
    live = {"CHAR:C_MINA": {"imageRef": "https://cdn/mina-redrawn.png", "stateKey": "old", "docId": "d"},
            "BG:L1": {"imageRef": "https://cdn/flat.png"}, "ITEM:X": {"imageRef": "https://cdn/x.png"}}
    out = service.from_snapshot(live, snap)
    assert out["CHAR:C_MINA"] == {"imageRef": "https://cdn/mina.png", "docId": "d"}  # the frozen picture, no state
    assert out["CHAR:C_JUN"] == {"imageRef": "https://cdn/jun-hurt.png", "stateKey": "hurt"}
    assert out["ITEM:X"] == live["ITEM:X"] and live["CHAR:C_MINA"]["imageRef"] == "https://cdn/mina-redrawn.png"
    assert service.from_snapshot(live, None) == live and service.from_snapshot(live, None) is not live
    assert service.from_snapshot(live, {"A": "junk", "B": {"imageRef": ""}}) == live
    frozen = service.frozen(live)
    frozen["CHAR:C_MINA"]["imageRef"] = "changed"
    assert live["CHAR:C_MINA"]["imageRef"] == "https://cdn/mina-redrawn.png" and service.frozen(None) == {}


@pytest.mark.asyncio
async def test_with_the_gate_on_no_place_picture_is_chosen_by_words_or_by_wall(monkeypatch, registered):
    """Slice 2 (D6): zone views are asked for with their switch off and the place step never runs."""
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_rc4_fact_gate import _keyframe

    asked: list = []

    async def views(runs, project_id, direction_doc, shot_id, sources, enabled, **kw):
        asked.append(enabled)
        return sources

    def prepare(state):
        monkeypatch.setattr(handler.settings, "rc3_zone_views_enabled", True)
        monkeypatch.setattr(handler, "zone_view_sources", views)

    state, _a, result, _reads, paid = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), prepare)
    assert result["status"] == "completed" and asked == [False] and paid == []


def test_effect_candidates():
    from app.services import rc4_fact_gate as service

    profiles = [{"abilityId": "a1", "status": "approved", "look": "glow", "effectLook": "glow",
                 "effectImageRef": "https://cdn/glow.png", "name": "Glow"}]
    found = service.effect_candidates([{"abilityId": "a1"}], profiles)
    assert [c["kind"] for c in found] == ["effect"] * len(found)
    assert service.effect_candidates([], profiles) == []


# --- the keyframe job: every picture that may be sent --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_zone_view_with_no_approval_holds_before_the_people_check(monkeypatch, registered):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_rc4_fact_gate import _keyframe

    async def views(runs, project_id, direction_doc, shot_id, sources, enabled, **kw):
        return {**sources, "BG:L1": {**sources["BG:L1"], "imageRef": "https://cdn/flat-desk-view.png",
                                     "view": "view:desk"}}

    def prepare(state):
        monkeypatch.setattr(handler, "zone_view_sources", views)

    state, asked, result, _reads, paid = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), prepare)
    assert result["status"] == "failed" and g.REFERENCE_NOT_APPROVED in result["error"]
    assert paid == [] and state.provider.requests == [] and asked == []  # nothing paid: not even the people check
    held = [f for f in state.runs.frame["factGate"]["findings"] if f["level"] == g.HOLD]
    assert [(f["code"], f["subject"], f["kind"]) for f in held] == [(g.REFERENCE_NOT_APPROVED, "BG:L1", "view")]


@pytest.mark.asyncio
async def test_an_owner_approved_state_sheet_is_sent(monkeypatch, registered):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_rc4_fact_gate import _keyframe

    async def states(runs, project_id, direction_doc, shot_id, enabled, base=None):
        out = copy.deepcopy(base)
        out["CHAR:C_MINA"] = {**out["CHAR:C_MINA"], "imageRef": "https://cdn/mina-soaked.png", "stateKey": "soaked"}
        return out, []

    decided = {"by": "owner-1"}

    def prepare(state):
        monkeypatch.setattr(handler, "state_sources", states)

        async def list_state_sheets(project_id):
            return [{"assetId": "CHAR:C_MINA", "stateKey": "soaked", "status": "approved", "decidedById": decided["by"],
                     "decidedImageRef": "https://cdn/mina-soaked.png",
                     "imageRef": "https://cdn/mina-soaked.png", "baseImageRef": "https://cdn/mina.png"}]

        state.runs.list_state_sheets = list_state_sheets

    state, _asked, result, _reads, _paid = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), prepare)
    assert result["status"] == "completed", state.queue.failures
    assert any(r.get("imageRef") == "https://cdn/mina-soaked.png" for r in state.runs.frame["references"])
    gate = state.runs.frame["factGate"]
    assert gate["versions"]["states"] == {"CHAR:C_MINA": {"imageRef": "https://cdn/mina-soaked.png",
                                                          "stateKey": "soaked"}}
    assert gate["approvals"]["CHAR:C_MINA"]["picture"] == g.STATE_SHEET
    decided["by"] = "member-2"  # approved by someone not on the approver list: held, nothing paid
    state, _asked, result, _reads, paid = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), prepare)
    assert result["status"] == "failed" and g.REFERENCE_NOT_APPROVED in result["error"]
    assert paid == [] and state.provider.requests == []


@pytest.mark.asyncio
async def test_a_picture_that_was_not_checked_never_reaches_the_image_call(monkeypatch, registered):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_rc4_fact_gate import _keyframe

    def prepare(state):
        real = handler.rc3_storyboard.frame_request

        def frame_request(frame, sources, *a):
            out = real(frame, sources, *a)
            out["references"].append({"assetId": "CHAR:C_X", "name": "X", "role": "sheet",
                                      "imageRef": "https://cdn/stray.png"})
            return out

        monkeypatch.setattr(handler.rc3_storyboard, "frame_request", frame_request)

    state, _asked, result, _reads, _paid = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), prepare)
    assert result["status"] == "failed" and g.REFERENCE_UNTRACED in result["error"]
    assert state.provider.requests == []


@pytest.mark.asyncio
async def test_a_drawn_keyframe_records_the_picture_its_gate_passed(monkeypatch, registered):
    from tests.test_rc4_fact_gate import _keyframe

    state, _asked, result, _reads, _paid = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None))
    assert result["status"] == "completed"
    frame = state.runs.frame
    assert frame["factGate"]["imageKey"] == frame["imageKey"] and g.frame_passed(frame)
    assert frame["factGate"]["approvals"]["BG:L1"]["facts"] == g.STEP3


@pytest.mark.asyncio
async def test_a_previous_shot_that_did_not_pass_is_left_out_with_a_note(monkeypatch, registered):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_rc4_fact_gate import _keyframe

    prior = {"status": "done", "imageUrl": "https://cdn/prior.png", "imageKey": "prior-key"}

    def prepare(state):
        monkeypatch.setattr(handler.settings, "rc3_sequential_keyframes_enabled", True)
        monkeypatch.setattr(handler.settings, "rc3_neighbour_redraw_enabled", False)
        own = state.runs.get_frame

        async def get_frame(*ids):
            return dict(prior) if ids[-1] != "S02_SH02" else await own(*ids)

        state.runs.get_frame = get_frame

    state, _asked, result, _reads, _paid = await _keyframe(monkeypatch, "S02_SH02", (SCENE_PACKAGE, None), prepare)
    assert result["status"] == "completed", state.queue.failures
    assert "https://cdn/prior.png" not in state.downloads and state.runs.frame.get("previousShot") is None
    notes = [f for f in state.runs.frame["factGate"]["findings"] if f["code"] == g.ANCHOR_LEFT_OUT]
    assert notes and notes[0]["level"] == g.NOTE
    prior["factGate"] = {"status": g.PASS, "imageKey": "prior-key", "versions": {"base": "older facts"},
                         "snapshot": {}}
    state, _asked, result, _reads, _paid = await _keyframe(monkeypatch, "S02_SH02", (SCENE_PACKAGE, None), prepare)
    assert "https://cdn/prior.png" not in state.downloads  # passed, but its facts changed since: left out

    from app.services import rc4_fact_gate as service

    doc = state.runs.direction
    prior["factGate"]["versions"]["base"] = service.shot(
        doc, "S02_SH01", built=SCENE_PACKAGE, refused=None, sources=doc["assetSources"], frame=None,
        keyframe_fixes=True)["versions"]["base"]
    state, _asked, result, _reads, _paid = await _keyframe(monkeypatch, "S02_SH02", (SCENE_PACKAGE, None), prepare)
    assert "https://cdn/prior.png" in state.downloads  # passed and current: sent


@pytest.mark.asyncio
async def test_neighbours_honour_the_accept_filter(monkeypatch):
    from app.services import rc3_neighbours

    frames = {"A": {"status": "done", "imageUrl": "https://cdn/a.png", "imageKey": "a"},
              "C": {"status": "done", "imageUrl": "https://cdn/c.png", "imageKey": "c"}}

    class Runs:
        async def get_frame(self, *ids):
            return frames.get(ids[-1])

    async def download(url):
        return url.encode()

    doc = {"direction": {"shots": [{"shot_id": s, "scene_id": "S"} for s in ("A", "B", "C")]}}
    board = {"storyboard": {"frames": []}}
    # monkeypatch restores both after the test: a plain assignment of current_clip leaked into later tests in the same
    # process (the phase gate of 2026-12-11 saw test_rc3_neighbour_redraw lose its clip end in seeds 0 and 12345)
    monkeypatch.setattr(rc3_neighbours, "usable", lambda frame, shot_id, storyboard: True)
    monkeypatch.setattr(rc3_neighbours, "current_clip", _no_clip)
    everything = await rc3_neighbours.gather(Runs(), ("p", "r", "d", "s"), doc, board, "B", download=download, room=4)
    only_c = await rc3_neighbours.gather(Runs(), ("p", "r", "d", "s"), doc, board, "B", download=download, room=4,
                                         accept=lambda f, shot: shot == "C" and f["imageKey"] == "c")
    assert everything["labels"] == [rc3_neighbours.LABEL_PREVIOUS, rc3_neighbours.LABEL_NEXT]
    assert only_c["labels"] == [rc3_neighbours.LABEL_NEXT]


async def _no_clip(*_a, **_k):
    return None


# --- Step 6: the clip job ------------------------------------------------------------------------------------------------


def _clip(monkeypatch, shot_id: str, package, *, passed: bool, stale: bool = False):
    from app.config import get_settings
    from app.services import rc4_fact_gate as service
    from app.workers.handlers import rc3_clip_generation as handler
    from tests.test_cd105_handoff_off_baseline import DEMO_ON, clip_env
    from tests.test_cd106_shot_facts_off_baseline import ASSETS, ITEM, ITEM_SOURCE, SOURCES
    from tests.test_rc4_fact_gate import _bind

    state = clip_env(monkeypatch, shot_id)
    state.runs.direction["assetSources"].update(copy.deepcopy({k: v for k, v in SOURCES.items() if k.startswith("CHAR:")}))
    # The scene's own assets (the clip fixture's plan names a character of another test, CHAR:P1, with no record).
    state.runs.plan["plan"]["jobs"][0]["reference_ids"] = ["CHAR:C_MINA", "BG:L1"]
    for name in (*DEMO_ON, "rc3_handoff_carry_enabled", "rc3_step45_consistency_enabled", "rc4_fact_gate_enabled"):
        monkeypatch.setattr(handler.settings, name, True)
    monkeypatch.setattr(handler.settings, "rc3_visual_qa_enabled", False)
    monkeypatch.setattr(get_settings(), "rc3_step3_approver_uids", "owner-1")
    doc = state.runs.direction
    doc["assets"] = copy.deepcopy(ASSETS)
    doc["assetSources"][ITEM] = dict(ITEM_SOURCE)
    doc["approval"] = {**OWNER, "directionDigest": doc["directionDigest"]}
    _bind(doc)
    use_places(doc)
    state.package_reads = []

    async def package_read(runs, project_id, run_id):
        state.package_reads.append(run_id)
        return package

    monkeypatch.setattr(service, "package", package_read)
    frame = state.runs.frames[0]
    if passed:
        built, refused = package
        now = service.shot(doc, shot_id, built=built, refused=refused, sources=doc["assetSources"],
                           frame=state.runs.storyboard["storyboard"]["frames"][0], keyframe_fixes=True,
                           rooms=use_places(doc))
        versions = {**now["versions"], "base": "older" if stale else now["versions"]["base"]}
        frame["factGate"] = {"status": g.PASS, "imageKey": frame.get("imageKey"), "versions": versions,
                             "snapshot": {a: {"imageRef": doc["assetSources"][a]["imageRef"]}
                                          for a in ("CHAR:C_MINA", "BG:L1")}}
    state.crops = []
    real = handler.rc3_identity_assets.identity_references

    async def crops(*a, **k):
        state.crops.append(1)  # a paid vision call when not cached
        return await real(*a, **k)

    monkeypatch.setattr(handler.rc3_identity_assets, "identity_references", crops)
    return state


def _nothing_paid(state):
    from tests import test_rc3_clip_handler as ct

    assert [x for inst in ct.FakeSeedance.instances for x in inst.submits] == []
    assert state.credits.rows == [] and state.crops == []


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_clip_from_a_keyframe_that_never_passed_the_gate_is_held(monkeypatch, registered):
    from app.workers.handlers import rc3_clip_generation as handler

    state = _clip(monkeypatch, "S03_SH04", (SCENE_PACKAGE, None), passed=False)
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "failed" and g.KEYFRAME_UNCHECKED in result["error"]
    _nothing_paid(state)
    clip = state.runs.clips["S03_SH04"]
    assert clip["factGate"]["status"] == g.HELD and clip["status"] == "failed"
    assert clip["error"]["code"] == g.ERROR and state.queue.failures[0][0] == "invalid_request"


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_clip_whose_facts_changed_since_its_keyframe_is_held(monkeypatch, registered):
    from app.workers.handlers import rc3_clip_generation as handler

    state = _clip(monkeypatch, "S02_SH02", (SCENE_PACKAGE, None), passed=True, stale=True)
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "failed" and g.KEYFRAME_STALE in result["error"]
    _nothing_paid(state)


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_clip_without_the_step3_package_is_held(monkeypatch, registered):
    from app.workers.handlers import rc3_clip_generation as handler

    state = _clip(monkeypatch, "S02_SH02", (None, "OFF"), passed=True)
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "failed" and g.SOURCE_UNAVAILABLE in result["error"]
    _nothing_paid(state)


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_clip_of_a_checked_keyframe_renders(monkeypatch, registered):
    from app.workers.handlers import rc3_clip_generation as handler
    from tests import test_rc3_clip_handler as ct

    state = _clip(monkeypatch, "S02_SH02", (SCENE_PACKAGE, None), passed=True)
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed", state.queue.failures
    assert len([x for inst in ct.FakeSeedance.instances for x in inst.submits]) == 1
    clip = state.runs.clips["S02_SH02"]
    assert clip["factGate"]["status"] == g.PASS and len(state.package_reads) == 1
    assert clip["factGate"]["videoKey"] == clip["videoKey"] and g.clip_passed(clip)  # tied to the video it passed


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_clip_never_sends_a_picture_it_did_not_check(monkeypatch, registered):
    from app.workers.handlers import rc3_clip_generation as handler

    state = _clip(monkeypatch, "S02_SH02", (SCENE_PACKAGE, None), passed=True)
    real = handler.rc3_video.clip_request

    def clip_request(*a, **k):
        out = real(*a, **k)
        out["references"].append({"assetId": "CHAR:C_X", "name": "X", "imageRef": "https://cdn/stray.png"})
        return out

    monkeypatch.setattr(handler.rc3_video, "clip_request", clip_request)
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "failed" and g.REFERENCE_UNTRACED in result["error"]
    from tests import test_rc3_clip_handler as ct

    assert [x for inst in ct.FakeSeedance.instances for x in inst.submits] == [] and state.credits.rows == []


# --- Step 6: the plan (06) job -------------------------------------------------------------------------------------------


def _plan(monkeypatch, package, *, passed: bool, shot: str | None = None):
    from app.config import get_settings
    from app.services import rc4_fact_gate as service
    from app.workers.handlers import rc3_video_request_generation as handler
    from tests.test_cd106_shot_facts_off_baseline import ASSETS, ITEM, ITEM_SOURCE, video_job
    from tests.test_rc4_fact_gate import _bind

    state = video_job(monkeypatch, True, False)
    if shot:  # a shot of the flat only (the fixture's own shot sees the hallway, which no approved place describes)
        state.runs.storyboard["storyboard"]["frames"][0]["shot_id"] = shot
        state.runs.frames[0]["shotId"] = shot
        state.runs.direction["direction"]["shots"][0]["shot_id"] = shot
    monkeypatch.setattr(handler.settings, "rc4_fact_gate_enabled", True)
    monkeypatch.setattr(get_settings(), "rc3_step3_approver_uids", "owner-1")
    doc = state.runs.direction
    doc["assets"] = copy.deepcopy(ASSETS)
    doc["assetSources"][ITEM] = dict(ITEM_SOURCE)
    doc["approval"] = {**OWNER, "directionDigest": doc["directionDigest"]}
    _bind(doc)
    use_places(doc)

    async def package_read(runs, project_id, run_id):
        return package

    monkeypatch.setattr(service, "package", package_read)
    if passed:
        built, refused = package
        for frame in state.runs.frames:
            board = next(f for f in state.runs.storyboard["storyboard"]["frames"] if f["shot_id"] == frame["shotId"])
            now = service.shot(doc, frame["shotId"], built=built, refused=refused, sources=doc["assetSources"],
                               frame=board, keyframe_fixes=True, rooms=use_places(doc))
            frame["factGate"] = {"status": g.PASS, "imageKey": frame.get("imageKey"), "versions": now["versions"],
                                 "snapshot": {}}
    return state


@pytest.mark.asyncio
async def test_the_plan_job_holds_keyframes_that_never_passed_before_any_paid_call(monkeypatch, registered):
    from app.workers.handlers import rc3_video_request_generation as handler

    state = _plan(monkeypatch, (SCENE_PACKAGE, None), passed=False)
    result = await handler.process_rc3_video_request("plan-1")
    assert result["status"] == "failed" and result["error"].startswith(g.ERROR)
    assert state.sent == []  # 06 never called; nothing measured or voiced
    plan = {}
    for write in state.runs.writes:
        plan.update(write)
    assert plan["status"] == "failed" and g.KEYFRAME_UNCHECKED in {t["code"] for t in plan["factGate"]["tasks"]}


@pytest.mark.asyncio
async def test_the_plan_job_goes_on_with_checked_keyframes(monkeypatch, registered):
    from app.workers.handlers import rc3_video_request_generation as handler

    state = _plan(monkeypatch, (SCENE_PACKAGE, None), passed=True, shot="S02_SH02")
    result = await handler.process_rc3_video_request("plan-1")
    assert result["status"] == "completed", state.queue.failures
    assert len(state.sent) == 1
    assert any((w.get("factGate") or {}).get("status") == g.PASS for w in state.runs.writes)


@pytest.mark.asyncio
async def test_the_plan_is_sent_the_approved_places_names(monkeypatch, registered):
    """06's shot facts name staging's zones as the approved place records do, like 05's, the keyframe's and the clip's."""
    from app.services import rc4_fact_gate as service
    from app.workers.handlers import rc3_video_request_generation as handler

    async def sent(label):
        state = _plan(monkeypatch, (SCENE_PACKAGE, None), passed=True, shot="S02_SH02")
        real = service.approved_places

        async def places(*a, **k):
            rooms = copy.deepcopy(await real(*a, **k))
            for room in rooms.values():
                for zone in room["pack"]["zones"]:
                    zone["label"] = f"{label} {zone['zoneId']}" if label else zone["label"]
            return rooms

        seen = []
        read = handler.rc3_handoff_carry.shot_facts
        with monkeypatch.context() as patch:
            patch.setattr(service, "approved_places", places)
            patch.setattr(handler.settings, "rc3_handoff_carry_enabled", True)
            patch.setattr(handler.settings, "rc3_scene_graph_enabled", True)
            patch.setattr(handler.rc3_handoff_carry, "shot_facts", lambda doc, *a, **k: seen.append(doc) or read(doc, *a, **k))
            await handler.process_rc3_video_request("plan-1")
        assert "placeZoneNames" not in state.runs.direction  # never on the stored Direction
        return [z for names in seen[-1].get("placeZoneNames", {}).values() for z in names.values()]

    named = await sent("RECORD-NAME")
    assert named and all(n.startswith("RECORD-NAME ") for n in named)


def test_a_failing_step6_gate_holds_every_shot(monkeypatch, registered):
    from app.services import rc4_fact_gate as service

    def broken(*_a, **_k):
        raise RuntimeError("gate")

    monkeypatch.setattr(service, "shot", broken)
    doc = _scene()
    board = {"storyboard": {"frames": [{"shot_id": "S02_SH01"}, {"shot_id": "S02_SH02"}]}}
    record = service.step6_shots(doc, board, [], built=SCENE_PACKAGE, refused=None, sources=SOURCES,
                                 keyframe_fixes=True)
    assert record["status"] == g.HELD and record["held"] == ["S02_SH01", "S02_SH02"]



@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_clip_sending_an_unapproved_character_off_stage_is_held(monkeypatch, registered):
    from app.workers.handlers import rc3_clip_generation as handler

    package = copy.deepcopy(SCENE_PACKAGE)
    package["lookup"]["C_JUN"]["approved"] = False  # Jun is in the plan's references; S02_SH02 does not show him
    state = _clip(monkeypatch, "S02_SH02", (package, None), passed=False)
    state.runs.plan["plan"]["jobs"][0]["reference_ids"] = ["CHAR:C_MINA", "CHAR:C_JUN", "BG:L1"]
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "failed" and g.CAST_NOT_APPROVED in result["error"]
    _nothing_paid(state)


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_clip_that_did_not_pass_is_not_voiced_again(monkeypatch, registered):
    from app.workers.handlers import rc3_clip_generation as handler

    state = _clip(monkeypatch, "S02_SH02", (SCENE_PACKAGE, None), passed=True)
    state.runs.clips["S02_SH02"].update(status="done", videoKey="v1", rawVideoKey="raw1",
                                        factGate={"status": g.HELD, "videoKey": "v1"})
    state.job.rc3_revoice = True
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "failed" and g.ERROR in str(result["error"])
    assert state.credits.rows == []


@pytest.mark.asyncio
async def test_an_early_hold_makes_no_crop_card_or_people_check_call(monkeypatch, registered):
    """Review M1 (gaps): with identity crops and the sheet/place cards on, a picture held before anything is paid
    stops the frame before the people check, the crop cutting and the cards."""
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_rc4_fact_gate import _keyframe

    calls: list[str] = []

    async def views(runs, project_id, direction_doc, shot_id, sources, enabled, **kw):
        return {**sources, "BG:L1": {**sources["BG:L1"], "imageRef": "https://cdn/flat-desk-view.png"}}

    async def crops(*_a, **_k):
        calls.append("crops")
        raise AssertionError("no crop may be cut")

    async def cards(*_a, **_k):
        calls.append("cards")
        raise AssertionError("no card may be read")

    def prepare(state):
        for name in ("rc3_identity_assets_enabled", "rc3_keyframe_consistency_enabled"):
            monkeypatch.setattr(handler.settings, name, True)
        monkeypatch.setattr(handler, "zone_view_sources", views)
        monkeypatch.setattr(handler.rc3_identity_assets, "identity_references", crops)
        monkeypatch.setattr(handler, "_cards", cards)

    state, _asked, result, _reads, paid = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), prepare)
    assert result["status"] == "failed" and g.REFERENCE_NOT_APPROVED in result["error"]
    assert calls == [] and paid == [] and state.provider.requests == []



def test_a_revoiced_clip_keeps_its_pass():
    """Follow-up review N2: the revoice write carries the gate record to the new video (source inspected: the field is
    written only with the switch on and only when the voiced clip passed)."""
    import inspect

    from app.workers.handlers import rc3_clip_generation as handler

    source = inspect.getsource(handler._revoice_in)
    assert '{"factGate": {**previous["factGate"], "videoKey": video_key}}' in source
    assert "settings.rc4_fact_gate_enabled and rc4_fact_gate.clip_passed(previous)" in source


@pytest.mark.asyncio
@pytest.mark.parametrize("gate_on", [False, True])
async def test_the_state_sheet_route_records_the_decider_s_user_id_only_with_the_switch(monkeypatch, gate_on):
    from types import SimpleNamespace

    from app.api.routes import rc3_world

    written: list = []

    class Runs:
        async def get_state_sheet(self, project_id, sheet_id):
            return {"sheetId": sheet_id, "imageRef": "https://cdn/s1.png"}

        async def set_state_sheet(self, project_id, sheet_id, fields):
            written.append(fields)

    async def access(*_a, **_k):
        return None

    monkeypatch.setattr(rc3_world, "_require_state_refs", lambda: None)
    monkeypatch.setattr(rc3_world, "require_project_access", access)
    monkeypatch.setattr(rc3_world, "get_rc3_run_service", lambda: Runs())
    monkeypatch.setattr(rc3_world.get_settings(), "rc4_fact_gate_enabled", gate_on)
    request = SimpleNamespace(project_id="p", action="approve", sheet_id="s1", editor_name="owner-1")
    user = SimpleNamespace(uid="member-2", name="A member", email=None)
    await rc3_world.state_sheets(request, user)
    expected = {"status": "approved", "decidedBy": "owner-1",
                **({"decidedById": "member-2", "decidedImageRef": "https://cdn/s1.png"} if gate_on else {})}
    assert written == [expected]  # the typed name is kept as before; the gate reads only the server's user ID


def test_a_clip_after_a_keyframe_drawn_in_its_layout_sends_no_place_picture():
    """Review M4: the keyframe sent the views its camera needed (``WORLD:`` entries), never the place's sheet; the clip
    then sends no separate place picture (the keyframe, its first frame, shows the place), never the sheet facing
    another way."""
    from app.core import rc3_video
    from app.services import rc4_fact_gate as service

    sources = {"BG:L1": {"imageRef": "https://cdn/flat-master.png", "name": "flat"},
               "CHAR:C_MINA": {"imageRef": "https://cdn/mina.png", "name": "Mina"}}
    snapshot = {"BG:L1": {"imageRef": "https://cdn/flat-master.png", "source": "step3"},
                "CHAR:C_MINA": {"imageRef": "https://cdn/mina.png", "source": "direction_compat"},
                "WORLD:BG:L1:view_180": {"imageRef": "https://cdn/flat-view-180.png", "source": "step3"},
                "WORLD:BG:L1:obj_bed": {"imageRef": "world://BG:L1/master/obj_bed.png", "source": "step3"}}
    out = service.from_snapshot(sources, snapshot)
    assert out["BG:L1"]["imageRef"] is None and out["CHAR:C_MINA"]["imageRef"] == "https://cdn/mina.png"
    assert not any(k.startswith("WORLD:") for k in out)
    job = {"reference_ids": ["CHAR:C_MINA", "BG:L1"], "request_duration_sec": 5}
    request = rc3_video.clip_request(job, {"imageKey": "k", "imageUrl": "u"}, out, "p")
    assert [r["assetId"] for r in request["references"]] == ["CHAR:C_MINA"] and request["skipped"] == ["BG:L1"]
    no_world = service.from_snapshot(sources, {"BG:L1": {"imageRef": "https://cdn/flat-master.png"}})
    assert no_world["BG:L1"]["imageRef"] == "https://cdn/flat-master.png"  # drawn without a layout: as before
