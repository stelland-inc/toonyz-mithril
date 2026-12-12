"""CC-2 (``rc4_approved_crops_enabled``), review M-2: the keyframe and clip handlers, driven end to end with the fact
gate's offline harness (``tests/test_rc4_fact_gate.py::_keyframe``, ``tests/test_rc4_fact_gate_step6.py::_clip``).
A person's pinned picture reaches the image or video model only as the crops the owner approved; nothing is cut while
drawing; a person without approved crops, or an approved crop whose bytes changed, holds before anything is paid; an
approved state sheet is sent whole (review H-1).

Invented data only. Offline and $0.
"""

from __future__ import annotations

import copy
import hashlib

import pytest

from app.core import rc4_fact_gate as g
from app.core import rc4_picture_pins as P  # noqa: N812
from app.services import rc3_identity_assets as assets
from tests import test_rc4_fact_gate_step6 as _step6
from tests.test_cd105_handoff_off_baseline import FIXTURE_PNG
from tests.test_rc4_fact_gate import SCENE_PACKAGE

registered = _step6.registered  # the shared fixture (bound by name, so pytest finds it here)
SWITCH = "rc4_approved_crops_enabled"
FIXED = hashlib.sha256(FIXTURE_PNG).hexdigest()  # every download in the harness returns this picture
FACE, BODY = "https://cdn/mina/c1/face.png", "https://cdn/mina/c1/body.png"


def a_pin(image_ref, *, crops="approved", crop_sha=FIXED):
    pin = {"schema": P.SCHEMA, "recordKey": "chr_mina", "stateKey": "now", "version": 1, "digest": "d",
           "cardId": "card", "imageRef": image_ref, "sha256": FIXED}
    if crops is None:
        return pin
    pin["cut"] = {"cutId": "c1", "imageRef": image_ref, "sheetSha256": FIXED, "refs": {"face": FACE, "body": BODY},
                  "sha256": {"face": crop_sha, "body": crop_sha}}
    if crops in ("approved", "rejected"):
        pin["crops"] = {"schema": P.CROPS_SCHEMA, "status": crops, "cutId": "c1", "imageRef": image_ref,
                        "sheetSha256": FIXED, "refs": {"face": FACE, "body": BODY},
                        **({"sha256": {"face": crop_sha, "body": crop_sha}} if crops == "approved" else {})}
    return pin


def turn_on(monkeypatch, handler, state, cut_calls, pin_of, *, crops_on=True):
    """CC-1's pins and CC-2 on, with the identity crops; the pin counts for the person's approved record (the gate's
    own judge is CC-1's, tested there)."""
    from app.services import rc4_fact_gate as service

    for name in ("rc3_identity_assets_enabled", "rc4_picture_pins_enabled"):
        monkeypatch.setattr(handler.settings, name, True)
    monkeypatch.setattr(handler.settings, SWITCH, crops_on)
    sources = state.runs.direction["assetSources"]
    mina = sources["CHAR:C_MINA"]["imageRef"]

    async def pins_for(project_id, built, candidates):
        # Everyone in the scene is pinned the same way (each with its own picture).
        return {a: pin_of(s["imageRef"]) for a, s in sources.items() if a.startswith("CHAR:") and s.get("imageRef")}

    async def crops_for(*a, **k):
        cut_calls.append(a[3] if len(a) > 3 else k)  # a paid vision call while drawing: never with the switch on
        return None

    monkeypatch.setattr(service, "pins_for", pins_for)
    monkeypatch.setattr(P, "judge", lambda *a, **k: None)
    monkeypatch.setattr(assets, "crops_for", crops_for)
    return mina


# --- the keyframe ----------------------------------------------------------------------------------------------------------


async def keyframe(monkeypatch, pin_of, extra=None, crops_on=True):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_rc4_fact_gate import _keyframe

    cut_calls: list = []
    box: dict = {}

    def prepare(state):
        box["mina"] = turn_on(monkeypatch, handler, state, cut_calls, pin_of, crops_on=crops_on)
        if extra:
            extra(state, box)

    state, _asked, result, _reads, paid = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), prepare)
    return state, result, paid, cut_calls, box


def sent(state):
    return [r.get("imageRef") for r in state.runs.frame.get("references") or []]


@pytest.mark.asyncio
async def test_the_keyframe_sends_the_approved_crops_and_cuts_nothing(monkeypatch, registered):
    state, result, paid, cut_calls, box = await keyframe(monkeypatch, a_pin)
    assert result["status"] == "completed", state.queue.failures
    assert FACE in sent(state) and BODY in sent(state) and box["mina"] not in sent(state)
    assert cut_calls == [] and len(state.provider.requests) == 1
    assert state.runs.frame["factGate"]["status"] == g.PASS


@pytest.mark.asyncio
@pytest.mark.parametrize("crops,reason", [(None, P.CROPS_NONE), ("cut", P.CROPS_WAITING),
                                          ("rejected", P.CROPS_REJECTED)])
async def test_the_keyframe_holds_a_person_without_approved_crops_before_anything_is_paid(
        monkeypatch, registered, crops, reason):
    state, result, paid, cut_calls, _box = await keyframe(monkeypatch, lambda ref: a_pin(ref, crops=crops))
    assert result["status"] == "failed" and g.CAST_NO_REFERENCE in result["error"]
    assert state.provider.requests == [] and paid == [] and cut_calls == []
    held = [f for f in state.runs.frame["factGate"]["findings"] if f["level"] == g.HOLD]
    assert {(f["code"], f["pin"]) for f in held} == {(g.CAST_NO_REFERENCE, reason)}
    assert "CHAR:C_MINA" in {f["subject"] for f in held}
    assert not state.downloads or all(not u.startswith("https://cdn/mina/") for u in state.downloads)


@pytest.mark.asyncio
async def test_the_keyframe_holds_an_approved_crop_whose_bytes_changed(monkeypatch, registered):
    state, result, _paid, cut_calls, _box = await keyframe(monkeypatch, lambda ref: a_pin(ref, crop_sha="0" * 64))
    assert result["status"] == "failed" and g.REFERENCE_NOT_APPROVED in result["error"]
    assert state.provider.requests == [] and cut_calls == []
    pins = [f.get("pin") for f in state.runs.frame["factGate"]["findings"] if f["level"] == g.HOLD]
    assert pins and set(pins) == {"crop_bytes_changed"}


@pytest.mark.asyncio
async def test_review_h1_the_keyframe_sends_an_approved_state_sheet_whole(monkeypatch, registered):
    from app.workers.handlers import rc3_frame_generation as handler

    soaked = "https://cdn/mina-soaked.png"

    def extra(state, box):
        async def states(runs, project_id, direction_doc, shot_id, enabled, base=None):
            out = copy.deepcopy(base)
            out["CHAR:C_MINA"] = {**out["CHAR:C_MINA"], "imageRef": soaked, "stateKey": "soaked"}
            return out, []

        async def list_state_sheets(project_id):
            return [{"assetId": "CHAR:C_MINA", "stateKey": "soaked", "status": "approved", "decidedById": "owner-1",
                     "decidedImageRef": soaked, "imageRef": soaked, "baseImageRef": box["mina"]}]

        monkeypatch.setattr(handler, "state_sources", states)
        state.runs.list_state_sheets = list_state_sheets

    state, result, _paid, cut_calls, _box = await keyframe(monkeypatch, a_pin, extra)
    assert result["status"] == "completed", state.queue.failures
    assert soaked in sent(state) and cut_calls == []


@pytest.mark.asyncio
async def test_off_the_keyframe_cuts_and_sends_as_before(monkeypatch, registered):
    """CC-1 alone: the crops are asked for while drawing, as before CC-2 (here the cut fails, so the sheet is sent)."""
    state, result, _paid, cut_calls, box = await keyframe(monkeypatch, a_pin, crops_on=False)
    assert result["status"] == "completed", state.queue.failures
    assert cut_calls and box["mina"] in sent(state) and FACE not in sent(state)


# --- the clip --------------------------------------------------------------------------------------------------------------


def clip(monkeypatch, pin_of, *, keep_pins=True, drawn="as_approved"):
    """``drawn``: what the keyframe records it was drawn with (phase review M-1): the crops approved now, ``None`` for
    a keyframe drawn before the approved crops were on (nothing recorded), or a mapping."""
    from app.workers.handlers import rc3_clip_generation as handler
    from tests.test_rc4_fact_gate_step6 import _clip

    state = _clip(monkeypatch, "S02_SH02", (SCENE_PACKAGE, None), passed=True)
    state.cut_calls = []
    turn_on(monkeypatch, handler, state, state.cut_calls, pin_of)
    gate = state.runs.frames[0].get("factGate")
    if gate is not None and drawn is not None:
        sources = state.runs.direction["assetSources"]
        record = drawn if isinstance(drawn, dict) else {
            a: P.drawn_as(pin_of(s["imageRef"])) for a, s in sources.items() if a.startswith("CHAR:")
            and s.get("imageRef") and P.drawn_as(pin_of(s["imageRef"]))}
        gate["versions"] = g.with_crops(gate["versions"], record)
    if not keep_pins:
        real = handler._fact_gate

        async def no_keep(*a, keep=None, **k):
            return await real(*a, **k)  # the pins are never handed back

        monkeypatch.setattr(handler, "_fact_gate", no_keep)
    return handler, state


def submitted():
    from tests import test_rc3_clip_handler as ct

    return [x for inst in ct.FakeSeedance.instances for x in inst.submits]


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_the_clip_sends_the_approved_crops_and_cuts_nothing(monkeypatch, registered):
    handler, state = clip(monkeypatch, a_pin)
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed", state.queue.failures
    assert len(submitted()) == 1 and state.cut_calls == []
    done = state.runs.clips["S02_SH02"]
    refs = [r.get("imageRef") for r in done["references"]]
    # The scene's outfit came from the story, so only the face crop goes (``choose``): the approved one, never the sheet.
    assert FACE in refs and "https://cdn/mina.png" not in refs
    assert done["identityRefs"]["C_MINA"]["cropKey"] == "c1" and done["factGate"]["status"] == g.PASS


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_the_clip_holds_a_person_without_approved_crops_before_voice_and_render(monkeypatch, registered):
    handler, state = clip(monkeypatch, lambda ref: a_pin(ref, crops="cut"))
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "failed" and g.CAST_NO_REFERENCE in result["error"]
    assert submitted() == [] and state.credits.rows == [] and state.cut_calls == []
    gate = state.runs.clips["S02_SH02"]["factGate"]
    assert gate["status"] == g.HELD and {f["pin"] for f in gate["findings"] if f["level"] == g.HOLD} == {
        P.CROPS_WAITING}


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_review_m2_the_clip_fails_closed_when_the_pins_are_not_handed_back(monkeypatch, registered):
    handler, state = clip(monkeypatch, a_pin, keep_pins=False)
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "failed" and g.CAST_NO_REFERENCE in result["error"]
    assert submitted() == [] and state.cut_calls == []


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("drawn", [None, {"CHAR:C_MINA": "c0"}, {"CHAR:C_MINA": P.WHOLE}])
async def test_phase_review_m1_a_keyframe_drawn_with_other_crops_is_stale(monkeypatch, registered, drawn):
    """Drawn before the approved crops were on (nothing recorded), with an older cut, or with the whole picture: the
    owner approves cut c1 now, so the clip holds before anything is paid and asks for the keyframe again."""
    handler, state = clip(monkeypatch, a_pin, drawn=drawn)
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "failed" and g.KEYFRAME_STALE in result["error"]
    assert submitted() == [] and state.cut_calls == []


@pytest.mark.asyncio
async def test_phase_review_m1_the_keyframe_records_what_each_person_was_drawn_with(monkeypatch, registered):
    state, result, _paid, _cuts, _box = await keyframe(monkeypatch, a_pin)
    assert result["status"] == "completed", state.queue.failures
    recorded = state.runs.frame["factGate"]["versions"]["crops"]
    assert recorded and set(recorded.values()) == {"c1"} and "CHAR:C_MINA" in recorded


@pytest.mark.asyncio
async def test_phase_review_m2_the_owner_may_send_the_whole_picture(monkeypatch, registered):
    def whole(ref):
        pin = a_pin(ref, crops=None)
        pin["crops"] = {"schema": P.CROPS_SCHEMA, "status": P.WHOLE, "cutId": None, "imageRef": ref,
                        "sheetSha256": pin["sha256"], "refs": {}}
        return pin

    state, result, _paid, cut_calls, box = await keyframe(monkeypatch, whole)
    assert result["status"] == "completed", state.queue.failures
    assert box["mina"] in sent(state) and FACE not in sent(state) and cut_calls == []
    assert state.runs.frame["factGate"]["versions"]["crops"]["CHAR:C_MINA"] == P.WHOLE
