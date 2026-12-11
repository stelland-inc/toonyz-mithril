"""CD-109 keyframe request fixes (``rc3_step45_consistency_enabled`` with ``rc3_handoff_carry_enabled``), one or more
tests per fix of the 2026-12-09 demo's Step 5 findings, on CD-106's synthetic scene (``fixtures/cd105_handoff_scene.json``
with Mina's phone; names and free text are not the client's):

- A: a close-up's partner at the frame edge keeps hair and outfit (sheet kept as optional, no face crop, a LOOK line
  of hair and outfit only, a hidden face stays a source constraint); the partner's sheet is recorded in
  ``specCheck.partners``, never ``added`` (review B1); a face-hidden person, in frame or at the edge, is sent its
  neck-down torso crop or no image at all, never the body crop, the whole sheet or the face crop (review B2; in frame
  with no usable crops at all, since spot-check note 1: before it, ``choose``'s ``no_crops`` sent the whole sheet);
  with the identity crops off (``rc3_identity_crops_enabled``) an in-frame hidden face's sheet is still sent whole, as
  before CD-109 (only the edge partner's is left out); a redraw never keeps an earlier ``partnersError`` (review M2);
- B: with no Bible room, the place record's walls are placed for the camera by the shot's words (or given absolutely);
- C: a shot whose camera or zone is beyond the place demotes (or leaves out) the interior picture and gets the outside
  rule instead of SET_RULE;
- D: a split shot with nobody in the foreground gets a threshold SET and camera line;
- E: an approved room's door prints its hinge and swing; ``DOOR_SWING_UNKNOWN`` when a staged door has none of its own
  (review L4: per door);
- F: FRAMING also wins over the prose's shot size;
- G: the first frame's PERFORMANCE looks where the start faces and labels the intent as the whole shot's.

The switch off is pinned by ``tests/test_cd109_off_baseline.py``. Offline and $0.
"""

from __future__ import annotations

import copy
from types import SimpleNamespace
from unittest.mock import ANY

import pytest

from app.core import rc3_approved_room_text as room_text
from app.core import rc3_handoff_carry as carry
from app.core import rc3_identity, rc3_places, rc3_reference_budget, rc3_shot_spec
from app.core import rc3_scene_graph as sg
from tests.test_cd105_handoff_off_baseline import FIX, SHADOWS
from tests.test_cd106_shot_facts_off_baseline import scene_doc
from tests.test_cd109_off_baseline import _hash, approved_room, run_keyframe

RECORD = FIX["placeRecord"]


@pytest.fixture
def registered(monkeypatch):
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()


def _facts(shot_id: str, **kw):
    return carry.facts_for_shot(scene_doc(), shot_id, first_frame=True, partners=True, consistency=True, **kw)


async def _on(monkeypatch, shot_id: str, case: str = "demo", prepare=None):
    state, asked = await run_keyframe(monkeypatch, shot_id, case, on=True, prepare=prepare)
    frame = state.runs.frame
    request = state.provider.requests[0][0]
    return frame, request, asked


def _questions(asked) -> list[str]:
    return [i["question"] for items in asked for i in items]


# --- A: the edge partner and the hidden face -------------------------------------------------------------------------


def test_a_validate_keeps_an_edge_partners_drawn_sheet_out_of_the_visible_cast(registered):
    doc = scene_doc()
    spec = rc3_shot_spec.build(doc, "S03_SH02", set())
    assert [c["entityId"] for c in spec["visibleCast"]] == ["C_JUN"]
    before = rc3_shot_spec.validate(spec, ["CHAR:C_MINA", "BG:L1"], doc["assetSources"])
    assert "CHAR:C_MINA" in before["dropped"] and "partners" not in before
    kept = rc3_shot_spec.validate(spec, ["CHAR:C_MINA", "BG:L1"], doc["assetSources"], partners=["C_MINA"])
    assert "CHAR:C_MINA" in kept["assetIds"] and kept["dropped"] == [] and kept["partners"] == ["CHAR:C_MINA"]
    added = rc3_shot_spec.validate(spec, ["BG:L1"], doc["assetSources"], partners=["C_MINA"])
    assert added["assetIds"][-1] == "CHAR:C_MINA" and added["missing"] == []
    # review B1: a partner's sheet is the partners', never ``added`` (a person the storyboard did not name)
    assert "CHAR:C_MINA" not in added["added"] and added["partners"] == ["CHAR:C_MINA"]
    # a partner without a drawn sheet never blocks the draw and is not kept
    sources = {k: v for k, v in doc["assetSources"].items() if k != "CHAR:C_MINA"}
    none = rc3_shot_spec.validate(spec, ["CHAR:C_MINA", "BG:L1"], sources, partners=["C_MINA"])
    assert none["missing"] == [] and "CHAR:C_MINA" not in none["assetIds"] and none["partners"] == []
    # optional in the budget: a sheet of someone not in the visible cast
    kinds = rc3_reference_budget.classify([{"assetId": "CHAR:C_MINA", "role": "sheet", "crop": "body"}], spec)
    assert (kinds[0]["kind"], kinds[0]["tier"]) == (rc3_reference_budget.SHEET_NOT_IN_FRAME, "optional")


def test_a_edge_look_lines_say_hair_and_outfit_never_the_face():
    partners = [{"entityId": "C_A", "name": "Ann"}, {"entityId": "C_B", "name": "Bo"}, {"entityId": "C_C", "name": "Cy"},
                {"entityId": "C_D", "name": "Di"}]
    looks = {"C_A": {"parts": {"hairColour": "silver", "hairStyle": "short", "eyes": "red", "face": "round",
                               "outfit": "white shirt"}}}
    cards = {"C_B": {"hair": "long black hair", "eyes": "brown", "face": "oval", "costume": "blue coat"}}
    hairs = {"C_C": sg.identity_text("tall, curly red hair, green eyes, a scar", only=sg.HAIR),
             "C_D": sg.identity_text("a quiet man", only=sg.HAIR)}
    lines = carry.edge_look_lines(partners, looks=looks, cards=cards, hairs=hairs, outfits={"C_B": "raincoat"})
    assert lines == [
        "Ann (only at the frame edge, never the face; hair and outfit only): hair silver, short; wearing white shirt.",
        "Bo (only at the frame edge, never the face; hair and outfit only): hair long black hair; wearing raincoat.",
        "Cy (only at the frame edge, never the face; hair and outfit only): hair curly red hair.",
    ]
    assert not any(w in " ".join(lines) for w in ("eyes", "face round", "oval", "scar"))
    assert carry.with_edge_looks(None, lines[:1]).startswith("LOOK (keep exactly")
    assert carry.with_edge_looks("LOOK (x):\nJun: y.", lines[:1]) == f"LOOK (x):\nJun: y.\n{lines[0]}"
    assert carry.with_edge_looks("LOOK", []) == "LOOK"


def test_a_edge_references_drop_the_face_crop_and_label_hair_and_outfit():
    refs = [{"assetId": "CHAR:C_MINA", "role": "sheet", "crop": "face", "imageRef": "f", "name": "Mina's face"},
            {"assetId": "CHAR:C_MINA", "role": "sheet", "crop": "body", "imageRef": "b", "name": "Mina, head to toe"},
            {"assetId": "CHAR:C_JUN", "role": "sheet", "crop": "face", "imageRef": "jf", "name": "Jun's face"},
            {"assetId": "BG:L1", "role": "background", "imageRef": "a"}]
    out = rc3_identity.edge_references(refs, {"C_MINA": "Mina"})
    assert [r["imageRef"] for r in out] == ["b", "jf", "a"]
    assert out[0]["edge"] is True and out[0]["name"].startswith("Mina's hair and outfit only (at the frame edge")
    assert out[1] == refs[2] and refs[1]["name"] == "Mina, head to toe"  # a copy


def test_a_a_hidden_face_is_never_sent_a_body_crop_or_a_whole_sheet():
    """Review B2: the body crop is head to toe (the face is in it) and the whole sheet shows the face; ``choose`` sends a
    hidden face its torso crop or nothing (VIS-14), and nothing in CD-109 sends more."""
    doc = {"status": "auto", "crops": {"face": "https://cdn/jun-face.png", "body": "https://cdn/jun-body.png"}}
    assert rc3_identity.choose(doc, face_hidden=True) == {"use": [], "reason": rc3_identity.FACE_HIDDEN}
    assert not hasattr(rc3_identity, "hair_outfit_reference")



@pytest.mark.asyncio
@pytest.mark.parametrize("strict", [False, True])
async def test_a_note1_a_hidden_face_with_no_usable_crops_is_sent_no_whole_sheet(monkeypatch, strict):
    """Spot-check note 1: ``choose`` answers ``no_crops`` (send the whole sheet) for a character whose crops are
    missing or rejected, hidden face or not. With ``hidden_needs_crops`` (the switch on) a face-hidden character is then
    sent no image; one whose face shows still gets its whole sheet; off, both go whole, as before."""
    from app.services import rc3_identity_assets as assets

    async def no_crops(*_a, **_k):
        return None

    monkeypatch.setattr(assets, "crops_for", no_crops)
    refs = [{"assetId": "CHAR:C_JUN", "role": "sheet", "imageRef": "jun", "name": "Jun"},
            {"assetId": "CHAR:C_MINA", "role": "sheet", "imageRef": "mina", "name": "Mina"},
            {"assetId": "BG:L1", "role": "background", "imageRef": "a"}]
    out, chosen = await assets.identity_references(None, None, "p", copy.deepcopy(refs), names={}, face_hidden={"C_JUN"},
                                                   outfit_changed=set(), hidden_needs_crops=strict)
    if strict:
        assert [r["imageRef"] for r in out] == ["mina", "a"]
        assert chosen["C_JUN"] == {"crops": [], "reason": assets.HIDDEN_NO_CROPS}
    else:
        assert out == refs
        assert chosen["C_JUN"] == {"crops": None, "reason": "no_crops", "legacyReference": True}
    assert chosen["C_MINA"] == {"crops": None, "reason": "no_crops", "legacyReference": True}
    assert assets.HIDDEN_NO_CROPS == "face_hidden_no_crops"


@pytest.mark.asyncio
async def test_a_note1_the_keyframe_sends_no_sheet_of_an_in_frame_hidden_face_without_crops(monkeypatch, registered):
    from app.services import rc3_identity_assets as assets

    async def records(project_id):
        return {"C_JUN": {"constraints": [{"kind": "face_hidden"}]}}

    async def no_crops(*_a, **_k):
        return None

    def prepare(state, _handler):
        state.runs.list_identity_records = records
        monkeypatch.setattr(assets, "crops_for", no_crops)

    frame, _request, _asked = await _on(monkeypatch, "S03_SH02", "identity", prepare=prepare)
    assert "CHAR:C_JUN" not in [r.get("assetId") for r in frame["references"]]
    assert frame["identityRefs"]["C_JUN"] == {"crops": [], "reason": assets.HIDDEN_NO_CROPS}
    assert "Jun's face is never shown" in frame["sentPrompt"].split("SET (")[0]

def test_a_a_face_hidden_edge_partner_keeps_its_torso_crop_alone():
    sheet = {"assetId": "CHAR:C_MINA", "role": "sheet", "imageRef": "s", "name": "Mina"}
    body = {"assetId": "CHAR:C_MINA", "role": "sheet", "crop": "body", "imageRef": "b", "name": "Mina, head to toe"}
    face = {"assetId": "CHAR:C_MINA", "role": "sheet", "crop": "face", "imageRef": "f", "name": "Mina's face"}
    torso = {"assetId": "CHAR:C_MINA", "role": "sheet", "crop": "torso", "imageRef": "t", "name": "Mina's outfit"}
    background = {"assetId": "BG:L1", "role": "background", "imageRef": "a"}
    # a body crop and a whole sheet of a face-hidden partner: neither is sent
    assert rc3_identity.edge_references([face, body, sheet, background], {"C_MINA": "Mina"}, {"C_MINA"}) == [background]
    out = rc3_identity.edge_references([face, body, torso, background], {"C_MINA": "Mina"}, {"C_MINA"})
    assert [r["imageRef"] for r in out] == ["t", "a"] and out[0]["edge"] is True
    assert out[0]["name"].startswith("Mina's hair and outfit only (at the frame edge")
    # a partner whose face is not hidden keeps its body crop or sheet, as before
    assert [r["imageRef"] for r in rc3_identity.edge_references([face, body, sheet], {"C_MINA": "Mina"}, {"C_X"})] == [
        "b", "s"]


def test_a_an_edge_partners_hidden_face_stays_a_source_constraint():
    partners = [{"entityId": "C_MINA", "name": "Mina"}, {"entityId": "C_X", "name": "Xu"}]
    assert carry.edge_hidden_names(partners, {"C_MINA"}, ["Jun"]) == ["Jun", "Mina"]
    assert carry.edge_hidden_names(partners, {"C_MINA"}, ["Mina"]) == ["Mina"]
    assert carry.edge_hidden_names(None, {"C_MINA"}, []) == []


@pytest.mark.asyncio
async def test_a_the_keyframe_keeps_the_edge_partners_hair_and_outfit(monkeypatch, registered):
    frame, request, asked = await _on(monkeypatch, "S03_SH02", "cards")
    prompt = frame["sentPrompt"]
    assert ("Mina (only at the frame edge, never the face; hair and outfit only): hair short black hair; wearing grey "
            "hoodie, jeans, canvas shoes and a backpack.") in prompt  # the first frame's changed outfit wins
    mina = [r for r in frame["references"] if r["assetId"] == "CHAR:C_MINA"]
    assert len(mina) == 1 and mina[0]["edge"] is True
    label = request.reference_labels[[r["assetId"] for r in frame["references"]].index("CHAR:C_MINA")]
    assert label.startswith("Mina's hair and outfit only (at the frame edge")
    sent = {e["assetId"]: (e["kind"], e["tier"]) for e in frame["envTrace"]["references"]["sent"]}
    assert sent["CHAR:C_MINA"] == ("sheet_not_in_frame", "optional")
    assert frame["envTrace"]["cd109"]["edge"] == ["Mina"]
    assert "Is Mina shown only as a blurred shoulder at the frame edge, with no face?" in _questions(asked)


@pytest.mark.asyncio
async def test_a_the_keyframe_sends_crops_without_any_face_of_a_hidden_or_edge_person(monkeypatch, registered):
    async def records(project_id):
        return {"C_JUN": {"constraints": [{"kind": "face_hidden"}]}, "C_MINA": {"constraints": [{"kind": "face_hidden"}]}}

    frame, request, _asked = await _on(monkeypatch, "S03_SH02", "identity",
                                       prepare=lambda state, h: setattr(state.runs, "list_identity_records", records))
    refs = [r["imageRef"] for r in frame["references"]]
    # review B2: neither hidden face (Jun in frame, Mina at the edge; no torso crop) is sent any image of them
    assert not [r for r in refs if "/jun" in r or "/mina" in r], refs
    assert not [r for r in frame["references"] if str(r.get("assetId")).startswith("CHAR:")]
    assert frame["identityRefs"]["C_JUN"] == {"crops": [], "reason": rc3_identity.FACE_HIDDEN, "cropKey": ANY}
    assert not any("hair and outfit only" in label for label in request.reference_labels)
    head = frame["sentPrompt"].split("SET (")[0]
    assert "Jun's face is never shown" in head and "Mina's face is never shown" in head
    assert "hairOutfit" not in frame["envTrace"]["cd109"]
    sent = {e["assetId"] for e in frame["envTrace"]["references"]["sent"]}
    assert not {"CHAR:C_JUN", "CHAR:C_MINA"} & sent


@pytest.mark.asyncio
async def test_a_b1_the_partner_close_up_is_not_failed_for_a_person_added(monkeypatch, registered):
    """Review B1, both halves joined: the stored ``specCheck`` holds the edge partner in ``partners``, not ``added``,
    and the acceptance gate does not fail the keyframe for ``SPEC_PERSON_ADDED``."""
    from app.core import rc3_keyframe_acceptance as acceptance

    frame, _request, _asked = await _on(monkeypatch, "S03_SH02", "cards")
    assert frame["specCheck"]["partners"] == ["CHAR:C_MINA"]
    assert "CHAR:C_MINA" not in frame["specCheck"]["added"]
    assert "CHAR:C_MINA" in [r["assetId"] for r in frame["references"]]
    verdict = acceptance.evaluate(frame)
    assert acceptance.SPEC_PERSON_ADDED not in {r["code"] for r in verdict["reasons"]}, verdict


@pytest.mark.asyncio
async def test_a_b2_a_face_hidden_partner_is_sent_no_sheet_with_the_identity_switches_off(monkeypatch, registered):
    """Review B2: with the identity parts and C-01 off, the partner's sheet would go whole; its face constraint is read
    for the edge alone and the sheet is left out (the LOOK line still carries the hair and outfit)."""
    async def records(project_id):
        return {"C_MINA": {"constraints": [{"kind": "face_hidden"}]}}

    frame, _request, _asked = await _on(monkeypatch, "S03_SH02", "cards",
                                        prepare=lambda state, h: setattr(state.runs, "list_identity_records", records))
    assert "CHAR:C_MINA" not in [r["assetId"] for r in frame["references"]]
    assert "Mina (only at the frame edge, never the face; hair and outfit only)" in frame["sentPrompt"]
    frame, _request, _asked = await _on(monkeypatch, "S03_SH02", "cards")  # not hidden: the sheet goes, marked edge
    assert [r.get("edge") for r in frame["references"] if r["assetId"] == "CHAR:C_MINA"] == [True]


@pytest.mark.asyncio
async def test_a_m2_a_redraw_never_keeps_an_earlier_partner_error(monkeypatch, registered):
    from app.core import rc3_state_v2 as v2

    def stale(state, handler):
        state.runs.frame["partnersError"] = "RuntimeError: an earlier draw's read failed"

    frame, _request, _asked = await _on(monkeypatch, "S03_SH02", prepare=stale)
    assert "partnersError" in frame and frame["partnersError"] is None
    frame, _request, _asked = await _on(monkeypatch, "S03_SH01", prepare=stale)  # no close-up: written None too
    assert frame["partnersError"] is None

    def broken(*_a, **_k):
        raise RuntimeError("partner read failed")

    monkeypatch.setattr(v2, "_carry_partner_entries", broken)
    frame, _request, _asked = await _on(monkeypatch, "S03_SH02", prepare=stale)
    assert frame["partnersError"] == "RuntimeError: partner read failed"


@pytest.mark.asyncio
async def test_a_consistency_read_failure_fails_the_keyframe_closed_with_its_code(monkeypatch, registered):
    """Review: a failure in the consistency (or first-frame PERFORMANCE) part of the hand-off facts fails the keyframe
    before anything is paid, as every state reader does, with ``HANDOFF_CONSISTENCY_UNREADABLE`` in the frame's error
    (``STATE_UNAVAILABLE``), never a bare internal error; the partner read alone fails soft."""
    from app.core import rc3_state_v2 as v2
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_cd105_handoff_off_baseline import keyframe_env
    from tests.test_cd109_off_baseline import DEMO_ON, _off

    def broken(*_a, **_k):
        raise KeyError("zone_x")

    monkeypatch.setattr(v2, "_carry_consistency", broken)
    with pytest.raises(sg.StampedGraphError, match=r"^HANDOFF_CONSISTENCY_UNREADABLE: shot 'S03_SH02': KeyError"):
        _facts("S03_SH02")
    state, _asked = keyframe_env(monkeypatch, "S03_SH02")
    for name in DEMO_ON:
        monkeypatch.setattr(handler.settings, name, True)
    _off(monkeypatch, handler.settings, on=True)
    result = await handler.process_rc3_frame("frame-1")
    assert result["status"] == "failed" and state.provider.requests == []
    assert state.runs.frame["status"] == "failed"
    assert "HANDOFF_CONSISTENCY_UNREADABLE: shot 'S03_SH02': KeyError" in state.runs.frame["error"]
    assert state.runs.frame["error"].startswith(handler.STATE_UNAVAILABLE_MESSAGE)
    assert [f[0] for f in state.queue.failures] == [handler.STATE_UNAVAILABLE]


# --- B: the room's walls with no Bible room --------------------------------------------------------------------------


def test_b_words_place_the_set_for_the_camera_and_every_shot_of_the_zone_alike(registered):
    doc = scene_doc()
    spec = rc3_shot_spec.build(doc, "S02_SH01", set())
    assert rc3_places.room_set(RECORD, SHADOWS["no_room"], spec) == (None, None)  # as before
    block, how = rc3_places.room_set(RECORD, SHADOWS["no_room"], spec, words=True)
    assert how == {"faced": "N", "source": "words", "outside": False}
    assert block == rc3_places.placed_set_block(RECORD, "N")
    assert "- On the side wall to the right: kitchenette" in block and "door (pale wooden panel door" in block
    other = {**spec, "framing": {**spec["framing"], "size": "WS"}, "shotId": "other"}
    assert rc3_places.room_set(RECORD, SHADOWS["no_room"], other, words=True) == (block, how)
    # the solver's wall and the outside SET still come first
    assert rc3_places.room_set(RECORD, SHADOWS["solved"], spec, words=True)[1]["source"] == "solver"
    beyond = {"camera": True, "door": "front door"}
    assert rc3_places.room_set(RECORD, SHADOWS["no_room"], spec, beyond=beyond, words=True)[1]["source"] == \
        "roomless:camera"


def test_b_with_no_wall_found_the_walls_are_given_as_the_record_names_them(registered):
    spec = rc3_shot_spec.build(scene_doc(), "S03_SH03", set())  # two zones: no single wall
    assert rc3_places.faced_wall(spec, RECORD) is None
    block, how = rc3_places.room_set(RECORD, SHADOWS["no_room"], spec, words=True)
    assert how == {"faced": None, "source": "words:walls", "outside": False}
    assert block.splitlines()[1:4] == [
        "- On the far wall (the wall the background picture faces): bed (pale wooden bed frame with white bedding); "
        "window (sliding window with pale green curtains).",
        "- On the left wall (as the background picture sees it): desk (small wooden desk with a shelf); wardrobe "
        "(white wardrobe with wooden handles).",
        "- On the right wall (as the background picture sees it): kitchenette (narrow kitchen nook with a sink and a "
        "stove); door (pale wooden panel door with a steel lever handle).",
    ]
    assert rc3_places.walls_set_block({"elements": []}) is None
    assert rc3_places.room_set({"elements": []}, SHADOWS["no_room"], spec, words=True) == (None, None)


def test_b_a_clip_rebuilds_the_words_placement_of_its_keyframe(registered):
    spec = rc3_shot_spec.build(scene_doc(), "S02_SH01", set())
    block, how = rc3_places.room_set(RECORD, SHADOWS["no_room"], spec, words=True)
    frame = {"placeSet": {"BG:L1": {}}, "cameraShadow": SHADOWS["no_room"], "shotSpec": spec, "roomSet": how}
    assert rc3_places.clip_room_set(RECORD, frame) == (block, {**how, "set": "placed"})


@pytest.mark.asyncio
async def test_b_the_keyframe_states_the_walls(monkeypatch, registered):
    frame, _request, _asked = await _on(monkeypatch, "S02_SH01")
    assert frame["roomSet"] == {"faced": "N", "source": "words", "outside": False}
    assert rc3_places.placed_set_block(RECORD, "N") in frame["sentPrompt"]
    assert frame["envTrace"]["set"]["kind"] == "placed"


# --- C: the camera outside the door ------------------------------------------------------------------------------------


def test_c_outside_picture_demotes_or_omits_by_what_the_frame_sees():
    base = {"set": {"camera": True, "door": "D"}, "shown": ["out"], "beyond": ["out"]}
    assert carry.outside_picture({**base, "doors": [{"door": "D", "position": "closed", "moves": False}]}) == \
        carry.OMITTED
    assert carry.outside_picture({**base, "doors": [{"door": "D", "position": "open", "moves": False}]}) == \
        carry.DEMOTED
    assert carry.outside_picture({**base, "doors": [{"door": "D", "position": "closed", "moves": True}]}) == \
        carry.DEMOTED
    assert carry.outside_picture({**base, "shown": ["out", "in"], "doors": []}) == carry.DEMOTED
    assert carry.outside_picture({**base, "set": {"camera": False, "doorway": True, "door": "D"}}) is None
    assert carry.outside_picture({"set": None}) is None and carry.outside_picture(None) is None


def test_c_the_workers_picture_step_omits_demotes_or_keeps_a_zone_view():
    from app.core import rc3_env_trace
    from app.workers.handlers import rc3_frame_generation as handler

    refs = [{"assetId": "CHAR:C_JUN", "role": "sheet"}, {"assetId": "BG:L1", "role": "background", "name": "Flat"}]
    trail = SimpleNamespace(picture=lambda asset_id, *a: {"source": "direction_pin"})
    closed = {"set": {"camera": True, "door": "D"}, "shown": ["o"], "beyond": ["o"],
              "doors": [{"door": "D", "position": "closed", "moves": False}]}
    out, record = handler._outside_picture(refs, closed, None, trail)
    assert [r["assetId"] for r in out] == ["CHAR:C_JUN"] and record == {
        "action": "omitted", "assetId": "BG:L1", "reason": "camera_outside"}
    opened = {**closed, "doors": [{"door": "D", "position": "open", "moves": False}]}
    out, record = handler._outside_picture(refs, opened, None, trail)
    assert out[1] == {**refs[1], "behindDoor": True, "name": carry.BEHIND_DOOR} and record["action"] == "demoted"
    zone_view = SimpleNamespace(picture=lambda asset_id, *a: {"source": rc3_env_trace.ZONE_VIEW})
    assert handler._outside_picture(refs, opened, None, zone_view) == (
        refs, {"action": "kept", "assetId": "BG:L1", "reason": "zone_view"})
    assert handler._outside_picture(refs, {"set": None}, None, trail) == (refs, None)


def test_c_a_behind_door_picture_is_optional_and_not_the_shots_background():
    refs = [{"assetId": "BG:L1", "role": "background", "behindDoor": True},
            {"assetId": "BG:L2", "role": "background"}]
    kinds = [(e["kind"], e["tier"]) for e in rc3_reference_budget.classify(refs, None)]
    assert kinds == [("background_behind_door", "optional"), ("background", "mandatory")]
    fitted = rc3_reference_budget.fit(rc3_reference_budget.classify(refs[:1] + [
        {"assetId": "CHAR:C_JUN", "role": "sheet", "imageRef": "j"}], None), 1)
    assert [e["ref"]["assetId"] for e in fitted["keep"]] == ["CHAR:C_JUN"] and not fitted["exceeded"]


@pytest.mark.asyncio
async def test_c_the_keyframe_outside_the_door_demotes_the_interior_picture(monkeypatch, registered):
    frame, request, asked = await _on(monkeypatch, "S03_SH06")
    background = next(r for r in frame["references"] if r["role"] == "background")
    assert background["behindDoor"] is True and background["name"] == carry.BEHIND_DOOR
    assert carry.BEHIND_DOOR in request.reference_labels
    assert rc3_places.SET_RULE not in frame["sentPrompt"] and rc3_places.OUTSIDE_SET_RULE in frame["sentPrompt"]
    sent = {e["assetId"]: (e["kind"], e["tier"]) for e in frame["envTrace"]["references"]["sent"]}
    assert sent["BG:L1"] == ("background_behind_door", "optional")
    assert frame["envTrace"]["cd109"]["picture"] == {"action": "demoted", "assetId": "BG:L1",
                                                     "reason": "camera_outside"}
    assert not any(q.startswith("This place has these fixed elements:") for q in _questions(asked))


# --- D: the threshold of a split shot ----------------------------------------------------------------------------------


def test_d_a_split_shot_with_nobody_in_the_foreground_gets_a_threshold(registered):
    facts = _facts("S03_SH03")
    assert facts["camera"] is None and facts["set"] is None
    threshold = facts["threshold"]
    assert threshold["line"] == (
        "Camera: beside the open front door, looking along the threshold; on the left: the tiled entryway inside "
        "Mina's flat, just inside the front door; on the right: the building corridor outside Mina's front door.")
    assert [(s["screen"], s["outside"]) for s in threshold["sides"]] == [("left", False), ("right", True)]
    assert "_" not in threshold["line"]  # never an ID
    assert _facts("S03_SH04")["threshold"]["position"] == "open"
    assert _facts("S03_SH01")["threshold"] is None  # the foreground gives the camera's side
    assert _facts("S03_SH07")["threshold"] is None  # one side only
    assert "threshold" not in carry.facts_for_shot(scene_doc(), "S03_SH03", partners=True)  # only when asked
    block = rc3_places.threshold_set_block(RECORD, threshold)
    assert block.splitlines() == [
        "SET (this shot is at the doorway, the door open: the door and its frame and the space on each side of it, "
        "nothing else; keep how the door looks):",
        "- The door and its frame: door (pale wooden panel door with a steel lever handle).",
        "- On the left of the door (inside this place): Tiled entryway inside Mina's flat, just inside the front door.",
        "- On the right of the door (outside this place): Building corridor outside Mina's front door.",
        "- Of the room's interior, nothing beyond the space just inside the doorway may appear.",
    ]


@pytest.mark.asyncio
async def test_d_the_threshold_keyframe(monkeypatch, registered):
    frame, _request, asked = await _on(monkeypatch, "S03_SH03")
    prompt = frame["sentPrompt"]
    framing = prompt.split("\n\n", 1)[0]
    assert framing.endswith(_facts("S03_SH03")["threshold"]["line"])
    assert "SET (this shot is at the doorway" in prompt and "- bed:" not in prompt
    assert rc3_places.THRESHOLD_SET_RULE in prompt and rc3_places.SET_RULE not in prompt
    assert frame["roomSet"] == {"faced": None, "source": "threshold", "outside": False}
    assert frame["envTrace"]["cd109"]["threshold"]["position"] == "open"
    assert frame["envTrace"]["cd109"]["picture"]["reason"] == "threshold"
    assert not any(q.startswith("This place has these fixed elements:") for q in _questions(asked))
    assert carry.checklist([{"kind": "place", "question": "This place has these fixed elements: x"}],
                           {"threshold": {"line": "c"}}) == []


# --- E: the door's hinge and swing -------------------------------------------------------------------------------------


def test_e_an_approved_door_prints_its_hinge_and_swing_only_with_the_switch():
    door = approved_room()["walls"]["E"]["objects"][0]
    assert room_text.object_text(door) == "front door (pale wood; at the right)"  # as before
    seen: dict = {}
    token = room_text.DOOR_SWING.set(seen)
    try:
        assert room_text.object_text(door) == ("front door (pale wood; at the right; hinged on the left as seen from "
                                               "inside the room, swings into the room)")
        bed = approved_room()["walls"]["N"]["objects"][0]
        assert room_text.object_text(bed) == "bed (pale wood)"
        nothing = {**door, "hinge": {"value": None}, "opens": {"value": None}}
        assert room_text.object_text(nothing) == "front door (pale wood; at the right)"
    finally:
        room_text.DOOR_SWING.reset(token)
    assert seen == {"doors": 2, "withSwing": 1}
    assert room_text.object_text(door) == "front door (pale wood; at the right)"


SWUNG = ("- On the side wall to the right: front door (pale wood; at the right; hinged on the left as seen from inside "
         "the room, swings into the room)")


def test_e_door_swing_unknown_only_for_a_staged_open_or_moving_door():
    door = "pale wooden front door with a steel lever handle"
    assert carry.door_swing_unknown({"doors": [{"door": door, "position": "ajar", "moves": False}]}, None)
    assert carry.door_swing_unknown({"doors": [{"door": door, "position": "closed", "moves": True}]}, None)
    assert not carry.door_swing_unknown({"doors": [{"door": door, "position": "closed", "moves": False}]}, None)
    assert not carry.door_swing_unknown({"doors": [{"door": door, "position": "open", "moves": False}]}, SWUNG)
    assert not carry.door_swing_unknown(None, None)


def test_e_l4_the_swing_counts_only_for_the_door_that_is_open_or_moves():
    """Review L4: another door's printed swing never answers for the staged one."""
    closet = ("- On the far wall: closet door (white; hinged on the right as seen from inside the room, swings out of "
              "the room)\n- On the side wall to the right: front door (pale wood; at the right)")
    facts = {"doors": [{"door": "front door", "position": "closed", "moves": True},
                       {"door": "closet door", "position": "closed", "moves": False}]}
    assert carry.doors_swing_unknown(facts, closet) == ["front door"]
    assert carry.door_swing_unknown(facts, closet)
    assert carry.doors_swing_unknown(facts, SWUNG) == []
    two = {"doors": [{"door": "front door", "position": "open", "moves": False},
                     {"door": "closet door", "position": "ajar", "moves": False}]}
    assert carry.doors_swing_unknown(two, SWUNG) == ["closet door"]
    assert carry.doors_swing_unknown(two, None) == ["front door", "closet door"]


@pytest.mark.asyncio
async def test_e_the_keyframe_warns_of_an_unknown_swing_and_prints_a_known_one(monkeypatch, registered):
    frame, _r, _a = await _on(monkeypatch, "S02_SH02")  # the door opens in the shot; no approved room
    assert "DOOR_SWING_UNKNOWN" in frame["envTrace"]["warnings"]
    assert frame["envTrace"]["cd109"]["swingUnknown"] == ["pale wooden front door with a steel lever handle"]
    frame, _r, _a = await _on(monkeypatch, "S02_SH01")  # the door stays closed
    assert "DOOR_SWING_UNKNOWN" not in frame["envTrace"]["warnings"]
    frame, _r, _a = await _on(monkeypatch, "S02_SH02", "approved")
    assert "hinged on the left as seen from inside the room, swings into the room" in frame["sentPrompt"]
    assert "DOOR_SWING_UNKNOWN" not in frame["envTrace"]["warnings"]
    assert frame["envTrace"]["cd109"]["swing"] == {"doors": 1, "withSwing": 1}
    assert "swingUnknown" not in frame["envTrace"]["cd109"]
    assert room_text.DOOR_SWING.get() is None  # reset after the call


# --- F: FRAMING over the prose ------------------------------------------------------------------------------------------


def test_f_framing_wins_over_the_proses_shot_size(registered):
    spec = rc3_shot_spec.build(scene_doc(), "S02_SH01", set())
    plain = rc3_shot_spec.framing_line(spec, named=True)
    prose = rc3_shot_spec.framing_line(spec, named=True, prose=True)
    assert prose == plain.replace(
        "it wins over how the background picture is framed)",
        "it wins over how the background picture is framed and over any shot size or angle named in the text below)")
    assert prose != plain


@pytest.mark.asyncio
async def test_f_the_keyframe_framing_says_so(monkeypatch, registered):
    frame, _r, _a = await _on(monkeypatch, "S03_SH05")
    assert frame["sentPrompt"].startswith(rc3_shot_spec.FRAMING_HEAD_PROSE + ": close-up")


# --- G: the first frame's gaze and intent -------------------------------------------------------------------------------


def _start(doc, shot_id, face_hidden=None):
    return carry.facts_for_shot(doc, shot_id, first_frame=True, consistency=True, performance=True,
                                face_hidden=face_hidden)["performance"]


def test_g_the_start_looks_where_it_faces_and_the_intent_is_the_whole_shots(registered):
    doc = scene_doc()
    before = sg.performance_for_shot(doc, "S02_SH01", {}, first_frame=True)
    assert "looking at phone with its screen lit. Intent: intent note 1." in before
    after = _start(doc, "S02_SH01")
    assert "looking at ceiling. Over the shot: intent note 1; this frame is its start." in after
    # two people facing the door between them keep looking at each other
    split = _start(doc, "S03_SH03")
    assert "Jun: " in split and "looking at Mina. Over the shot: intent note 7; this frame is its start." in split
    assert "looking at Jun. Over the shot: intent note 8" in split
    # a hidden face keeps its own sentence (C-01's)
    hidden = _start(doc, "S03_SH03", {"C_JUN"})
    jun = next(line for line in sg.performance_for_shot(doc, "S03_SH03", {}, first_frame=True,
                                                         face_hidden={"C_JUN"}).split("\n") if line.startswith("Jun:"))
    assert jun in hidden.split("\n") and "face not shown" in jun
    # only in first-frame mode, and only when asked
    assert carry.facts_for_shot(doc, "S02_SH01", first_frame=False, consistency=True, performance=True)[
        "performance"] is None
    assert "performance" not in _facts("S02_SH01")


@pytest.mark.asyncio
async def test_g_the_keyframe_performance(monkeypatch, registered):
    frame, _r, _a = await _on(monkeypatch, "S02_SH01")
    assert "Over the shot: intent note 1; this frame is its start." in frame["sentPrompt"]
    assert "Intent: intent note 1." not in frame["sentPrompt"]


# --- the hand-off switch off: nothing changes ------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("shot_id", ["S02_SH01", "S03_SH02", "S03_SH03", "S03_SH06"])
async def test_the_switch_needs_the_handoff_switch(monkeypatch, registered, shot_id):
    from tests.test_cd109_off_baseline import _check, _frame_record

    state, asked = await run_keyframe(monkeypatch, shot_id, "demo_carry_off", on=True)
    _check(f"keyframe {shot_id} demo_carry_off", _frame_record(state, asked))


def test_the_new_reader_keys_come_only_when_asked(registered):
    plain = carry.facts_for_shot(scene_doc(), "S03_SH02", partners=True)
    asked = _facts("S03_SH02")
    assert set(asked) - set(plain) == {"threshold", "doors", "outfits"}
    assert {k: v for k, v in asked.items() if k in plain} == plain
    assert asked["doors"] == [{"door": "Pale wooden front door of Mina's flat with a steel lever handle",
                               "position": "open", "moves": False}]
    assert copy.deepcopy(asked["outfits"])["C_MINA"] == "grey hoodie, jeans, canvas shoes and a backpack"
    assert _hash(plain) == _hash(carry.facts_for_shot(scene_doc(), "S03_SH02", partners=True))


# --- review L2: the stamp's room geometry and answers in one order --------------------------------------------------


def _roomed_doc() -> dict:
    """QA Q2's stored staging (``rc4_e1/stored_stagings.json``, ``stored_a``) stamped with the Bible room plus a second
    boundary door (a balcony door by the window), so the stamp's ``geo`` holds two outside spaces and two openings."""
    from app.core import rc3_state_v2 as v2
    from tests import rc4_e1_support as s

    room = copy.deepcopy(s.bible_room())
    room["version"]["objects"].append({"objectId": "obj_balcony_door", "category": "structural",
                                       "name": "balcony door", "description": "glass sliding balcony door"})
    for zone in room["version"]["zones"]:
        if zone["zoneId"] == "z_window":
            zone.update(boundary=True, anchors=["obj_window", "obj_balcony_door"])
    graph = copy.deepcopy(s.load("stored_stagings.json")["stored_a"]["S03_WARNING"]["graph"])
    inp = s.scene_input(graph, "S03_WARNING", release="all", with_room=True)
    inp["room"] = v2.derive_room(room)
    stamped = v2.scene_record(graph, v2.evaluate_scene(inp, None))["graph"]
    return {"directionDigest": "dd", "sceneGraphDigest": "dd",
            "sceneGraphs": {"S03_WARNING": {"graph": stamped, "violations": [], "error": None}}}


def _roomed_outputs(doc: dict) -> dict[str, str]:
    import json

    shots = [s["shot_id"] for s in doc["sceneGraphs"]["S03_WARNING"]["graph"]["scene"]["shots"]]
    out = {f"facts:{f['shot_id']}": json.dumps(f, sort_keys=False, ensure_ascii=False)
           for f in carry.shot_facts(doc, shots)}
    for shot_id in shots:
        for handoff in (False, True):
            out[f"staging:{shot_id}:{handoff}"] = sg.staging_for_shot(
                doc, shot_id, {}, continuity=True, sheet_look=True, first_frame=True, split_place=True, handoff=handoff)
        out[f"keyframe:{shot_id}"] = json.dumps(carry.facts_for_shot(
            doc, shot_id, first_frame=True, partners=True, consistency=True, performance=True), sort_keys=False,
            ensure_ascii=False, default=sorted)
    return out


def test_l2_reader_context_orders_the_geo_and_answers_maps_by_key_and_leaves_the_stamp_untouched(registered):
    from app.core import rc3_state_v2 as v2

    graph = _roomed_doc()["sceneGraphs"]["S03_WARNING"]["graph"]
    stored = graph["stamp"]["reader"]
    geo = stored["geo"]
    geo["spaces"] = {k: geo["spaces"][k] for k in ("ext_z_window", "ext_z_door")}  # as a Firestore read might return
    geo["openings"] = {k: geo["openings"][k] for k in ("obj_door", "obj_balcony_door")}
    geo["zones"] = dict(reversed(list(geo["zones"].items())))
    stored["answers"] = {"b": {"answer": "x"}, "a": {"answer": "y"}}
    reader = v2.reader_context(graph)
    assert list(reader["geo"]["spaces"]) == ["ext_z_door", "ext_z_window"]
    assert list(reader["geo"]["openings"]) == ["obj_balcony_door", "obj_door"]
    assert list(reader["geo"]["zones"]) == sorted(geo["zones"]) != list(geo["zones"])
    assert list(reader["geo"]["openings"]["obj_door"]) == sorted(geo["openings"]["obj_door"])
    assert reader["geo"]["openings"]["obj_door"]["between"] == ["z_door", "ext_z_door"]  # lists keep their order
    assert list(reader["answers"]) == ["a", "b"]
    assert list(geo["spaces"]) == ["ext_z_window", "ext_z_door"] and list(stored["answers"]) == ["b", "a"]  # stored
    assert v2.canonical_map([{"b": 1, "a": [{"d": 1, "c": 2}]}]) == [{"a": [{"c": 2, "d": 1}], "b": 1}]
    assert list(v2.canonical_map({"b": 1, "a": 2})) == ["a", "b"]


def test_l2_shot_facts_and_staging_are_the_same_under_any_key_order_of_a_roomed_stamp(registered):
    """A pin (review L2): a stamp with room geometry (two outside spaces, two openings), every mapping of the stored
    direction shuffled, gives the same shot_facts, STAGING (with and without the hand-off) and keyframe facts."""
    import random

    from tests.test_cd108_canonical_order import _shuffled

    doc = _roomed_doc()
    geo = doc["sceneGraphs"]["S03_WARNING"]["graph"]["stamp"]["reader"]["geo"]
    assert len(geo["spaces"]) == 2 and len(geo["openings"]) == 2 and not geo["roomless"]
    want = _roomed_outputs(doc)
    assert want and all(want.values())
    for seed in range(12):
        assert _roomed_outputs(_shuffled(copy.deepcopy(doc), random.Random(seed))) == want, f"shuffle seed {seed}"
