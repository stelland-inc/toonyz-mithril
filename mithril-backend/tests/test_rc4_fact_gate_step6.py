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
    _package,
    _scene,
    _spec,
    registered,
)

# --- pictures ------------------------------------------------------------------------------------------------------------


def test_approved_pictures():
    doc = _direction()
    found, approved = g.approved_pictures(doc, [
        {"assetId": "CHAR:C_MINA", "imageRef": "https://cdn/mina.png", "kind": "sheet"},
        {"assetId": "BG:L1", "imageRef": "https://cdn/flat.png", "kind": "view"},
        {"assetId": "CHAR:C_JUN", "imageRef": "https://cdn/jun-hurt.png", "kind": "state"},
        {"assetId": "BG:L1", "imageRef": "https://cdn/flat-desk-view.png", "kind": "view"},
        {"assetId": "FX:F1", "imageRef": "https://cdn/glow.png", "kind": "effect"},
        {"assetId": "CHAR:C_MINA", "imageRef": "https://cdn/mina-redrawn.png", "kind": "sheet"},
        {"assetId": "X", "imageRef": "https://cdn/x.png", "kind": "other"},
        {"assetId": "CHAR:C_MINA", "imageRef": "", "kind": "sheet"},
        {"assetId": "CHAR:C_MINA", "imageRef": None, "kind": "sheet"},
    ], "S1")
    assert approved == {"https://cdn/mina.png": g.DIRECTION_COMPAT, "https://cdn/flat.png": g.DIRECTION_COMPAT,
                        "https://cdn/jun-hurt.png": g.STATE_SHEET}
    assert [(f["code"], f["subject"], f["kind"]) for f in found] == [
        (g.REFERENCE_NOT_APPROVED, "BG:L1", "view"), (g.REFERENCE_NOT_APPROVED, "FX:F1", "effect"),
        (g.REFERENCE_NOT_APPROVED, "CHAR:C_MINA", "sheet"), (g.REFERENCE_NOT_APPROVED, "X", "other")]
    assert "a view of the place that has no approval yet" in found[0]["message"]
    assert "effect picture, whose approval covers its words" in found[1]["message"]
    assert "a picture with no approval" in found[2]["message"] and found[2]["step"] == "step3"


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
        "BG:L1": {"facts": g.DIRECTION_COMPAT, "card": None, "picture": g.DIRECTION_COMPAT},
        "CHAR:C_MINA": {"facts": g.STEP3, "card": "card-mina", "picture": g.DIRECTION_COMPAT},
        "ITEM:I_MINA_PHONE": {"facts": g.STEP3, "card": None, "picture": g.DIRECTION_COMPAT}}


def test_frame_and_clip_passed():
    done = {"imageKey": "k1", "factGate": {"status": g.PASS, "imageKey": "k1"}}
    assert g.frame_passed(done)
    assert not g.frame_passed({**done, "imageKey": "k2"})  # an older picture restored
    assert not g.frame_passed({**done, "factGate": {"status": g.HELD, "imageKey": "k1"}})
    assert not g.frame_passed({"imageKey": "k1"}) and not g.frame_passed({"factGate": done["factGate"]})
    assert not g.frame_passed({**done, "factGate": "pass"}) and not g.frame_passed(None)
    assert g.clip_passed({"factGate": {"status": g.PASS}})
    assert not g.clip_passed({"factGate": {"status": g.HELD}}) and not g.clip_passed({}) and not g.clip_passed("x")
    assert not g.clip_passed({"factGate": "pass"})


def test_keyframe_findings():
    now = {"fingerprint": "f1"}
    passed = {"imageKey": "k1", "factGate": {"status": g.PASS, "imageKey": "k1", "versions": {"fingerprint": "f1"}}}
    assert g.keyframe_findings(passed, now, "S1") == []
    unchecked = g.keyframe_findings({"imageKey": "k1"}, now, "S1")
    assert [(f["code"], f["step"], f["level"]) for f in unchecked] == [(g.KEYFRAME_UNCHECKED, "step5", g.HOLD)]
    assert unchecked[0]["message"].startswith("The keyframe of S1 was not drawn through the fact check")
    stale = g.keyframe_findings(passed, {"fingerprint": "f2"}, "S1")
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


class _Places:
    def __init__(self, views, fail=False):
        self.views, self.fail = views, fail

    async def get_place_record(self, project_id, background_id):
        if self.fail:
            raise RuntimeError("store")
        return {"walls": {}}

    async def get_background(self, project_id, background_id):
        return {"angles": self.views}


@pytest.mark.asyncio
async def test_plate_candidates_follow_the_place_step_s_own_choice(monkeypatch):
    from app.core import rc3_places
    from app.services import rc4_fact_gate as service

    sources = {"BG:L1": {"sheetType": "background", "docId": "bg1", "imageRef": "https://cdn/flat.png"},
               "BG:L2": {"sheetType": "background", "docId": "bg2", "imageRef": "https://cdn/park.png"},
               "CHAR:C_MINA": {"imageRef": "https://cdn/mina.png"}}
    plate = {"angle": "view:desk", "rc3View": True, "imageRef": "https://cdn/desk.png", "faces": "W",
             "status": "completed"}
    medium = {"angle": "medium", "imageRef": "https://cdn/flat-master.png"}
    monkeypatch.setattr(rc3_places, "faced_wall", lambda spec, record: "W")
    found = await service.plate_candidates(_Places([medium, plate]), "p", sources, {}, ["BG:L1"], integrity=True)
    assert found == [{"assetId": "BG:L1", "imageRef": "https://cdn/desk.png", "kind": "view"},
                     {"assetId": "BG:L1", "imageRef": "https://cdn/flat-master.png", "kind": "view"}]
    assert await service.plate_candidates(_Places([medium, plate]), "p", sources, {}, ["BG:L1"], integrity=False) == [
        {"assetId": "BG:L1", "imageRef": "https://cdn/desk.png", "kind": "view"}]
    locked = await service.plate_candidates(_Places([medium, plate]), "p", sources, {}, ["BG:L1"], integrity=True,
                                            locked={"BG:L1"})
    assert locked == []  # a state sheet is never replaced by a plate
    assert await service.plate_candidates(_Places([medium, plate], fail=True), "p", sources, {}, ["BG:L1"],
                                          integrity=True) == []
    same = {"angle": "medium", "imageRef": "https://cdn/flat.png"}
    assert await service.plate_candidates(_Places([same]), "p", sources, {}, ["BG:L1"], integrity=True) == []


@pytest.mark.asyncio
async def test_a_plate_the_place_step_picks_is_always_a_candidate(monkeypatch):
    """The dry run and ``place_sources`` agree: whatever the place step sends is among the candidates."""
    from app.core import rc3_places
    from app.services import rc3_places as places_service
    from app.services import rc4_fact_gate as service

    sources = {"BG:L1": {"sheetType": "background", "docId": "bg1", "imageRef": "https://cdn/flat.png"}}
    plate = {"angle": "view:desk", "rc3View": True, "imageRef": "https://cdn/desk.png", "faces": "W",
             "status": "completed"}
    monkeypatch.setattr(rc3_places, "faced_wall", lambda spec, record: "W")

    async def people(*_a, **_k):
        return {"status": "pass"}

    monkeypatch.setattr(places_service, "people_check", people)
    runs = _Places([{"angle": "medium", "imageRef": "https://cdn/flat.png"}, plate])
    sent, choice, _records = await places_service.place_sources(runs, None, "p", sources, {}, asset_ids=["BG:L1"])
    found = await service.plate_candidates(runs, "p", sources, {}, ["BG:L1"], integrity=False)
    assert choice["BG:L1"]["reason"] == "faces_wall" and sent["BG:L1"]["imageRef"] == "https://cdn/desk.png"
    assert sent["BG:L1"]["imageRef"] in {c["imageRef"] for c in found}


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

    def prepare(state):
        monkeypatch.setattr(handler, "state_sources", states)

    state, _asked, result, _reads, _paid = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), prepare)
    assert result["status"] == "completed", state.queue.failures
    assert any(r.get("imageRef") == "https://cdn/mina-soaked.png" for r in state.runs.frame["references"])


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
    assert frame["factGate"]["approvals"]["BG:L1"]["facts"] == g.DIRECTION_COMPAT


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
    prior["factGate"] = {"status": g.PASS, "imageKey": "prior-key"}  # passed: sent

    state, _asked, result, _reads, _paid = await _keyframe(monkeypatch, "S02_SH02", (SCENE_PACKAGE, None), prepare)
    assert "https://cdn/prior.png" in state.downloads


@pytest.mark.asyncio
async def test_neighbours_honour_the_accept_filter():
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
    original = rc3_neighbours.usable
    try:
        rc3_neighbours.usable = lambda frame, shot_id, storyboard: True
        rc3_neighbours.current_clip = _no_clip
        everything = await rc3_neighbours.gather(Runs(), ("p", "r", "d", "s"), doc, board, "B", download=download,
                                                 room=4)
        only_c = await rc3_neighbours.gather(Runs(), ("p", "r", "d", "s"), doc, board, "B", download=download, room=4,
                                             accept=lambda f: f["imageKey"] == "c")
    finally:
        rc3_neighbours.usable = original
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
    for name in (*DEMO_ON, "rc3_handoff_carry_enabled", "rc3_step45_consistency_enabled", "rc4_fact_gate_enabled"):
        monkeypatch.setattr(handler.settings, name, True)
    monkeypatch.setattr(handler.settings, "rc3_visual_qa_enabled", False)
    monkeypatch.setattr(get_settings(), "rc3_step3_approver_uids", "owner-1")
    doc = state.runs.direction
    doc["assets"] = copy.deepcopy(ASSETS)
    doc["assetSources"][ITEM] = dict(ITEM_SOURCE)
    doc["approval"] = {**OWNER, "directionDigest": doc["directionDigest"]}
    _bind(doc)
    state.package_reads = []

    async def package_read(runs, project_id, run_id):
        state.package_reads.append(run_id)
        return package

    monkeypatch.setattr(service, "package", package_read)
    frame = state.runs.frames[0]
    if passed:
        built, refused = package
        now = service.shot(doc, shot_id, built=built, refused=refused, sources=doc["assetSources"],
                           frame=state.runs.storyboard["storyboard"]["frames"][0], keyframe_fixes=True)
        versions = {**now["versions"], "fingerprint": "older" if stale else now["versions"]["fingerprint"]}
        frame["factGate"] = {"status": g.PASS, "imageKey": frame.get("imageKey"), "versions": versions}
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
    assert state.runs.clips["S02_SH02"]["factGate"]["status"] == g.PASS and len(state.package_reads) == 1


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

    async def package_read(runs, project_id, run_id):
        return package

    monkeypatch.setattr(service, "package", package_read)
    if passed:
        built, refused = package
        for frame in state.runs.frames:
            board = next(f for f in state.runs.storyboard["storyboard"]["frames"] if f["shot_id"] == frame["shotId"])
            now = service.shot(doc, frame["shotId"], built=built, refused=refused, sources=doc["assetSources"],
                               frame=board, keyframe_fixes=True)
            frame["factGate"] = {"status": g.PASS, "imageKey": frame.get("imageKey"), "versions": now["versions"]}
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
