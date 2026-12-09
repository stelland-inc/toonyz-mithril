"""CD-109 off-identity: with ``rc3_step45_consistency_enabled`` off, every keyframe request, and every text, reference
list and record it is built from, equals the **base's**, with ``rc3_handoff_carry_enabled`` on (CD-105/CD-106 as they
are) and off.

``fixtures/cd109_off_baseline.json`` holds the SHA-256 of each output below as the base ``541bb508b`` (CD-108) produced
it. It was written by running this same file on a ``git archive`` of the base, with only this test added, with
``CD109_OFF_BASELINE_WRITE=<path>``. On the head the switch is forced off and every output must hash the same.

The scene is CD-106's (``fixtures/cd105_handoff_scene.json`` with Mina's phone, ``ITEM:I_MINA_PHONE``): a close-up
with a partner at the frame edge (S03_SH02, S03_SH05), split shots with nobody in the foreground (S03_SH03,
S03_SH04), shots beyond the place (S03_SH06, S03_SH07), a start facing that is not the gaze (S02_SH01) and a door that
opens and closes. Every request the CD-109 keyframe fixes (A-G) touch is covered:

- keyframe, per shot and per case: ``demo`` (the demo's render switches, CD-105's); ``identity`` (identity crops cut
  and cached, Jun's face hidden with no torso crop); ``cards`` (keyframe consistency: sheet and place cards, the LOOK
  block); ``approved`` (an approved room whose door has a hinge and a swing); each with the hand-off switch on, and
  ``demo`` with it off too: every image request, the stored STAGING, sent prompt, references, identity choice, spec
  check, SET placement, env trace and the questions the check asked;
- pure, per shot: the hand-off facts (CD-105, partners, CD-106), FRAMING with its camera and partners, the spec's
  ``validate`` and ``classify``, ``room_set`` and ``clip_room_set`` with the facts' outside SET, PERFORMANCE, LOOK and
  the CD-105 checklist; and, once, ``rc3_identity.choose`` and the approved room's texts with a hinged door.

Offline and $0: no provider is called.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path

import pytest

from app.core import rc3_scene_graph as sg
from tests.test_cd105_handoff_off_baseline import DEMO_ON, FIX, SHADOWS, SHOTS, keyframe_env
from tests.test_cd106_shot_facts_off_baseline import ASSETS, ITEM, ITEM_SOURCE, scene_doc
from tests.test_rc4_render_off_baseline import _norm

GOLDEN = Path(__file__).parent / "fixtures" / "cd109_off_baseline.json"
WRITE = os.environ.get("CD109_OFF_BASELINE_WRITE")
BASE = "541bb508b"
SWITCH = "rc3_step45_consistency_enabled"
CARRY = "rc3_handoff_carry_enabled"
OUT: dict[str, str] = {}
# An approved room (K-4 read shape) whose door states its hinge and swing (E).
_V = lambda v: {"value": v}  # noqa: E731


def approved_room() -> dict:
    def obj(oid, name, colour, kind=None, hinge=None, opens=None, slot=None):
        out = {"objectId": oid, "kindKey": oid, "name": _V({"en": name}), "colour": _V({"en": colour}),
               "look": _V(None), "slot": _V(slot), "mount": _V(None)}
        if kind:
            out.update(kind=_V(kind), hinge=_V(hinge), opens=_V(opens))
        return out

    walls = {w: {"label": _V(None), "finish": _V(None), "objects": []} for w in ("N", "E", "S", "W")}
    walls["N"]["objects"] = [obj("bed", "bed", "pale wood"), obj("window", "window", "green curtains")]
    walls["E"]["objects"] = [obj("door", "front door", "pale wood", kind="door", hinge="left", opens="inward",
                                 slot="right")]
    walls["W"]["objects"] = [obj("desk", "desk", "light wood")]
    return {"schema": "rc4.room_record.read.v1", "state": "approved", "wallConvention": "bible_faced",
            "roomKey": "room-1", "version": 3, "walls": walls, "unplaced": [], "constraints": []}


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(_norm(value), sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _check(key: str, value) -> None:
    digest = _hash(value)
    if WRITE:
        OUT[key] = digest
        return
    assert digest == json.loads(GOLDEN.read_text())["outputs"][key], key


def _off(monkeypatch, settings, carry: bool = True, on: bool = False) -> None:
    """The switch off (``on``: on, for ``tests/test_cd109_step5_request.py``) and the hand-off switch ``carry``."""
    if SWITCH in type(settings).model_fields:  # absent on the base
        monkeypatch.setattr(settings, SWITCH, on)
    monkeypatch.setattr(settings, CARRY, carry)


@pytest.fixture
def registered(monkeypatch):
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()


# --- pure ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("shot_id", SHOTS)
def test_the_pure_outputs_equal_the_base(registered, shot_id):
    from app.core import rc3_handoff_carry as carry
    from app.core import rc3_places, rc3_reference_budget, rc3_shot_spec, rc3_visual_qa

    doc = scene_doc()
    out: dict = {}
    spec = rc3_shot_spec.build(doc, shot_id, set())
    hidden = rc3_shot_spec.build(doc, shot_id, {"C_JUN"})
    out["spec"], out["spec:hidden"] = spec, hidden
    facts = carry.facts_for_shot(doc, shot_id, first_frame=True, partners=True)
    out["facts:partners"] = facts
    out["facts:plain"] = carry.facts_for_shot(doc, shot_id)
    out["facts:shot"] = carry.facts_for_shot(doc, shot_id, first_frame=True, shot_facts=True)
    for ids in (["CHAR:C_MINA", "CHAR:C_JUN", "BG:L1"], ["CHAR:C_MINA", "BG:L1"], ["CHAR:C_JUN", ITEM, "BG:L1"]):
        out["validate:" + ",".join(ids)] = rc3_shot_spec.validate(spec, list(ids), copy.deepcopy(doc["assetSources"]))
    refs = [{"assetId": a, "role": "background" if a.startswith("BG:") else "sheet", "imageRef": s["imageRef"]}
            for a, s in doc["assetSources"].items()]
    refs += [{"assetId": "CHAR:C_JUN", "role": "sheet", "imageRef": "https://cdn/jun-face.png", "crop": "face"},
             {"assetId": "CHAR:C_JUN", "role": "sheet", "imageRef": "https://cdn/jun-body.png", "crop": "body"}]
    out["classify"] = rc3_reference_budget.classify(refs, spec)
    camera = (facts["camera"] or {}).get("line") if facts else None
    for named in (False, True):
        out[f"framing:{int(named)}"] = rc3_shot_spec.framing_line(spec, named=named)
        out[f"framing:carry:{int(named)}"] = rc3_shot_spec.framing_line(
            spec, named=named, **({"camera": camera} if camera else {}),
            **({"partners": facts["partners"]} if facts and facts.get("partners") else {}))
    record = FIX["placeRecord"]
    beyond = facts["set"] if facts else None
    for name, shadow in SHADOWS.items():
        placed = rc3_places.room_set(record, shadow, spec, **({"beyond": beyond} if beyond else {}))
        out[f"room_set:{name}"] = placed
        out[f"room_set:plain:{name}"] = rc3_places.room_set(record, shadow, spec)
        frame = {"placeSet": {"BG:L1": {"wall": None, "view": "medium", "reason": "words"}}, "cameraShadow": shadow,
                 "shotSpec": spec, **({"roomSet": placed[1]} if placed[1] else {})}
        out[f"clip_room_set:{name}"] = rc3_places.clip_room_set(record, frame, **({"beyond": beyond} if beyond else {}))
    out["faced_wall"] = rc3_places.faced_wall(spec, record)
    for first_frame in (False, True):
        out[f"performance:{int(first_frame)}"] = sg.performance_for_shot(doc, shot_id, {}, first_frame=first_frame)
        out[f"performance:hidden:{int(first_frame)}"] = sg.performance_for_shot(
            doc, shot_id, {}, first_frame=first_frame, face_hidden={"C_JUN"})
        out[f"look:{int(first_frame)}"] = sg.look_for_shot(doc, shot_id, first_frame=first_frame)
        out[f"look:cards:{int(first_frame)}"] = sg.look_for_shot(
            doc, shot_id, first_frame=first_frame,
            cards={"C_MINA": {"hair": "short black hair", "costume": "grey hoodie"},
                   "C_JUN": {"hair": "silver hair", "eyes": "dark eyes", "costume": "dark suit"}})
        out[f"staging:carry:{int(first_frame)}"] = sg.staging_for_shot(
            doc, shot_id, {}, continuity=True, sheet_look=True, first_frame=first_frame, split_place=True,
            handoff=True, **({"partners": True} if facts and facts.get("partners") else {}))
    items = rc3_visual_qa.keyframe_checklist(doc, shot_id, conditions=True, sheet_look=True, keyframe_fixes=True,
                                             place_record=record, structured=True)
    out["checklist"] = carry.checklist(items, facts)
    _check(f"pure {shot_id}", out)


def test_the_shared_pure_outputs_equal_the_base():
    from app.core import rc3_approved_room_text as room_text
    from app.core import rc3_identity, rc3_places

    out: dict = {}
    room = approved_room()
    for faced in ("N", "E", "S", "W", None):
        out[f"approved_set:{faced}"] = room_text.approved_set_block(room, faced)
    out["approved_walls"] = room_text.approved_walls_block(room)
    out["approved_outside"] = room_text.approved_outside_block(room, "E")
    out["object_text"] = [room_text.object_text(o) for w in ("N", "E", "W") for o in room["walls"][w]["objects"]]
    for shadow in SHADOWS.values():
        out.setdefault("approved_room_set", []).append(room_text.approved_room_set(room, shadow, None, None))
    crops = {"status": "auto", "crops": {"face": "f", "body": "b"}}
    torso = {"status": "auto", "crops": {"face": "f", "body": "b", "torso": "t"}}
    for name, doc in (("crops", crops), ("torso", torso), ("none", None)):
        for hidden in (False, True):
            for outfit in (False, True):
                out[f"choose:{name}:{int(hidden)}{int(outfit)}"] = rc3_identity.choose(
                    doc, face_hidden=hidden, outfit_without_image=outfit)
    out["labels"] = [rc3_identity.label(k, "Jun") for k in rc3_identity.KINDS]
    out["constraints"] = rc3_identity.constraint_block(["Jun"])
    record = FIX["placeRecord"]
    out["set_block"] = rc3_places.set_block(record)
    out["placed"] = [rc3_places.placed_set_block(record, f) for f in ("N", "E", "S", "W")]
    out["rules"] = [rc3_places.SET_RULE, rc3_places.CLIP_SET_RULE]
    _check("pure shared", out)


# --- keyframe ----------------------------------------------------------------------------------------------------------


CASES = ("demo", "demo_carry_off", "identity", "cards", "approved")
CARD = {"C_MINA": {"hair": "short black hair", "eyes": "brown eyes", "costume": "grey hoodie, jeans"},
        "C_JUN": {"hair": "silver hair", "eyes": "dark eyes", "costume": "dark suit, white shirt"}}
PLACE_CARD = {"door": "pale wooden door", "furniture": "bed, desk"}


def _identity(monkeypatch, state) -> None:
    """Identity crops cut and cached for both sheets (Jun's without a torso crop) and Jun's face hidden."""
    from app.core import rc3_identity

    crops = {}
    for entity in ("mina", "jun"):
        ref = f"https://cdn/{entity}.png"
        crops[rc3_identity.crop_key(ref)] = {
            "key": rc3_identity.crop_key(ref), "imageRef": ref, "status": "auto",
            "crops": {"face": f"https://cdn/{entity}-face.png", "body": f"https://cdn/{entity}-body.png"}}

    async def get_identity_crop(project_id, key):
        return copy.deepcopy(crops.get(key))

    async def list_identity_records(project_id):
        return {"C_JUN": {"constraints": [{"kind": "face_hidden"}]}}

    async def get_style_profile(project_id):
        return None

    state.runs.get_identity_crop = get_identity_crop
    state.runs.list_identity_records = list_identity_records
    state.runs.get_style_profile = get_style_profile


def _cards(monkeypatch, handler) -> None:
    from app.core import rc3_sheet_cards

    async def card_for(runs, job, project_id, kind, name, description, image_ref, image):
        if kind == rc3_sheet_cards.BACKGROUND:
            return dict(PLACE_CARD)
        return dict(CARD.get({"Mina": "C_MINA", "Jun": "C_JUN"}.get(name), {}))

    monkeypatch.setattr(handler.rc3_sheet_cards_service, "card_for", card_for)


def _approved(monkeypatch, handler) -> None:
    from app.core import rc3_approved_room_text as room_text

    async def keyframe_room_text(project_id, place_records, sources, asset_ids, camera_shadow, spec):
        block, how = room_text.approved_room_set(approved_room(), camera_shadow, spec, next(iter(place_records.values()),
                                                                                            None))
        return block, {"assetId": "BG:L1", "roomKey": "room-1", "version": 3, **how}

    monkeypatch.setattr(handler.rc3_approved_rooms, "keyframe_room_text", keyframe_room_text)


async def run_keyframe(monkeypatch, shot_id: str, case: str, on: bool = False, prepare=None):
    """One keyframe of the scene under ``case``; returns ``(state, asked)``. ``on`` turns the switch on and
    ``prepare(state, handler)`` changes the fakes before the draw (both for the switched-on tests)."""
    from app.workers.handlers import rc3_frame_generation as handler

    state, asked = keyframe_env(monkeypatch, shot_id)
    state.runs.direction["assets"] = copy.deepcopy(ASSETS)
    state.runs.direction["assetSources"][ITEM] = dict(ITEM_SOURCE)
    for name in DEMO_ON:
        monkeypatch.setattr(handler.settings, name, True)
    _off(monkeypatch, handler.settings, carry=case != "demo_carry_off", on=on)
    if case == "identity":
        monkeypatch.setattr(handler.settings, "rc3_identity_assets_enabled", True)
        monkeypatch.setattr(handler.settings, "rc4_hidden_face_rules_enabled", True)
        _identity(monkeypatch, state)
    if case == "cards":
        monkeypatch.setattr(handler.settings, "rc3_keyframe_consistency_enabled", True)
        _cards(monkeypatch, handler)
    if case == "approved":
        monkeypatch.setattr(handler.settings, "rc4_approved_room_text_enabled", True)
        _approved(monkeypatch, handler)
    if prepare is not None:
        prepare(state, handler)
    result = await handler.process_rc3_frame("frame-1")
    assert result["status"] == "completed", state.queue.failures
    return state, asked


def _frame_record(state, asked) -> dict:
    frame = state.runs.frame
    trace = frame.get("envTrace") or {}
    return {"requests": [r.model_dump() for r, _ in state.provider.requests], "stagingBlock": frame.get("stagingBlock"),
            "sentPrompt": frame.get("sentPrompt"), "references": frame.get("references"),
            "identityRefs": frame.get("identityRefs"), "specCheck": frame.get("specCheck"),
            "roomSet": frame.get("roomSet"), "placeSet": frame.get("placeSet"),
            "approvedRoom": {k: v for k, v in (frame.get("approvedRoom") or {}).items() if k != "imageKey"},
            "trace": {k: v for k, v in trace.items() if k != "error"}, "questions": asked}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("shot_id", SHOTS)
async def test_the_keyframe_requests_equal_the_base(monkeypatch, registered, shot_id, case):
    state, asked = await run_keyframe(monkeypatch, shot_id, case)
    _check(f"keyframe {shot_id} {case}", _frame_record(state, asked))


def test_zz_the_baseline_covers_every_scenario():
    keys = ({f"pure {s}" for s in SHOTS} | {"pure shared"} | {f"keyframe {s} {c}" for s in SHOTS for c in CASES})
    if WRITE:
        assert set(OUT) == keys, sorted(keys ^ set(OUT))
        Path(WRITE).write_text(json.dumps({"base": BASE, "outputs": OUT}, indent=1, sort_keys=True) + "\n")
        return
    golden = json.loads(GOLDEN.read_text())
    assert golden["base"] == BASE and set(golden["outputs"]) == keys and len(keys) == 61
