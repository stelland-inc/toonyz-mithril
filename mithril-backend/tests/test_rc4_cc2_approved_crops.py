"""CC-2 (character consistency audit 2026-12-11, G-02; ``rc4_approved_crops_enabled``): the identity crops of a person's
pinned picture are cut on the owner's request, approved or rejected by the owner (each crop's bytes recorded), and are
the only crops a keyframe or a clip sends. Nothing is cut while drawing, an automatic or rejected crop is never sent, and
a person without approved crops holds the shot instead of sending the whole sheet.

Fakes only: no network, no Store, no paid call.
"""

from __future__ import annotations

import hashlib
import inspect
import io
import textwrap
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.config import get_settings
from app.core import rc4_fact_gate as g
from app.core import rc4_picture_pins as P  # noqa: N812 - the module under test
from app.services import rc3_identity_assets as assets
from app.workers.handlers import rc3_clip_generation, rc3_frame_generation

SWITCH = "rc4_approved_crops_enabled"
IMAGE = "https://cdn/narin-v3.png"
BYTES = b"narin picture"
SHA = hashlib.sha256(BYTES).hexdigest()
FACE, BODY, TORSO = "https://cdn/c1/face.png", "https://cdn/c1/body.png", "https://cdn/c1/torso.png"
CROP_BYTES = {FACE: b"face", BODY: b"body", TORSO: b"torso"}
CROP_SHA = {k: hashlib.sha256(v).hexdigest() for k, v in CROP_BYTES.items()}
USER = SimpleNamespace(uid="owner-1")
SESSION = "k1:" + "b" * 64


def pin(**over):
    base = {"schema": P.SCHEMA, "recordKey": "chr_narin", "stateKey": "adult", "version": 3, "digest": "dg3",
            "cardId": "prop_narin", "imageRef": IMAGE, "sha256": SHA, "by": "owner:owner-1", "at": "t",
            "decidedIn": "k1:" + "a" * 64}
    base.update(over)
    return base


def crop_doc(**over):
    base = {"key": "k", "imageRef": IMAGE, "sheetSha256": SHA, "cutId": "c1", "status": "auto",
            "crops": {"face": FACE, "body": BODY, "torso": TORSO}, "boxes": {"face": [1, 2, 3, 4]}, "errors": [],
            "hairColour": "black", "eyeColour": "brown",
            "cropSha256": {"face": CROP_SHA[FACE], "body": CROP_SHA[BODY], "torso": CROP_SHA[TORSO]}}
    base.update(over)
    return base


def cut(**over):
    out = P.cut_of(pin(), crop_doc(), "c1", "t1")
    out.update(over)
    return out


def decided(status="approved", **over):
    p = pin(cut=cut())
    shas = {"face": CROP_SHA[FACE], "body": CROP_SHA[BODY], "torso": CROP_SHA[TORSO]}
    out, why = P.decide_crops(p, "c1", status, shas, by="owner:owner-1", at="t2", decided_in=SESSION)
    assert why is None
    out.update(over)
    return out


def pinned_with_crops(**over):
    return pin(cut=cut(), crops=decided(), **over)


# --- the switch ------------------------------------------------------------------------------------------------------------


def test_the_switch_is_off_by_default_and_in_no_profile():
    from app.config import Settings
    from app.core import rc3_profiles

    assert Settings.model_fields[SWITCH].default is False
    assert all(SWITCH not in profile for profile in rc3_profiles.PROFILES.values())


# --- the pure rules --------------------------------------------------------------------------------------------------------


def test_a_cut_is_taken_only_from_the_pinned_pictures_bytes():
    out = P.cut_of(pin(), crop_doc(), "c1", "t1")
    assert out["cutId"] == "c1" and out["imageRef"] == IMAGE and out["sheetSha256"] == SHA
    assert out["refs"] == {"face": FACE, "body": BODY, "torso": TORSO}
    assert P.cut_of(pin(), crop_doc(imageRef="https://cdn/other.png"), "c1", "t") is None
    assert P.cut_of(pin(), crop_doc(sheetSha256="f" * 64), "c1", "t") is None
    assert P.cut_of(pin(), crop_doc(sheetSha256=None), "c1", "t") is None  # cut before CC-2: bytes not known
    assert P.cut_of(pin(), crop_doc(crops={"face": FACE}), "c1", "t") is None
    assert P.cut_of(pin(), crop_doc(crops={"body": BODY}), "c1", "t") is None
    assert P.cut_of(None, crop_doc(), "c1", "t") is None
    assert P.cut_of(pin(), None, "c1", "t") is None
    assert P.cut_of(pin(), crop_doc(), "", "t") is None
    assert P.cut_of(pin(), crop_doc(crops={"face": FACE, "body": BODY, "back": "x"}), "c1", "t")["refs"] == {
        "face": FACE, "body": BODY}
    # review L-2: a cut records each crop's bytes as cut; a crop without them is no cut
    assert out["sha256"] == {"face": CROP_SHA[FACE], "body": CROP_SHA[BODY], "torso": CROP_SHA[TORSO]}
    assert P.cut_of(pin(), crop_doc(cropSha256={"face": CROP_SHA[FACE]}), "c1", "t") is None
    assert P.cut_of(pin(), crop_doc(cropSha256=None), "c1", "t") is None
    assert P.cut_of(pin(), crop_doc(cropSha256={"face": "x", "body": "y", "torso": "z"}), "c1", "t") is None


def test_approving_records_each_crops_bytes():
    out = decided()
    assert out["status"] == "approved" and out["cutId"] == "c1" and out["schema"] == P.CROPS_SCHEMA
    assert out["sha256"] == {"face": CROP_SHA[FACE], "body": CROP_SHA[BODY], "torso": CROP_SHA[TORSO]}
    assert out["imageRef"] == IMAGE and out["sheetSha256"] == SHA and out["decidedIn"] == SESSION


def test_rejecting_needs_no_bytes():
    out, why = P.decide_crops(pin(cut=cut()), "c1", "rejected", None, by="b", at="t", decided_in=SESSION)
    assert why is None and out["status"] == "rejected" and "sha256" not in out


@pytest.mark.parametrize("p,cut_id,decision,shas,code", [
    (None, "c1", "approved", CROP_SHA, P.NO_PIN),
    (pin(schema="other", cut=cut()), "c1", "approved", CROP_SHA, P.NO_PIN),
    (pin(), "c1", "approved", CROP_SHA, P.CUT_CHANGED),  # no cut
    (pin(cut=cut()), "c2", "approved", CROP_SHA, P.CUT_CHANGED),  # another cut than the owner saw
    (pin(cut=cut(), sha256="e" * 64), "c1", "approved", CROP_SHA, P.CROPS_OTHER_PICTURE),
    (pin(cut=cut(), imageRef="https://cdn/new.png"), "c1", "approved", CROP_SHA, P.CROPS_OTHER_PICTURE),
    (pin(cut=cut(refs={"face": FACE})), "c1", "approved", CROP_SHA, P.CROPS_INCOMPLETE),
    (pin(cut=cut()), "c1", "approved", {"face": CROP_SHA[FACE]}, P.CROPS_UNREADABLE),  # a crop not read
    (pin(cut=cut()), "c1", "approved", {"face": "x", "body": "y", "torso": "z"}, P.CROPS_UNREADABLE),
    (pin(cut=cut()), "c1", "maybe", CROP_SHA, "bad_decision"),
    # review L-2: other bytes at a crop's address than the ones cut and shown
    (pin(cut=cut()), "c1", "approved", {"face": "1" * 64, "body": CROP_SHA[BODY], "torso": CROP_SHA[TORSO]},
     P.CROPS_CHANGED),
])
def test_what_cannot_be_decided(p, cut_id, decision, shas, code):
    if shas is CROP_SHA:
        shas = {"face": CROP_SHA[FACE], "body": CROP_SHA[BODY], "torso": CROP_SHA[TORSO]}
    out, why = P.decide_crops(p, cut_id, decision, shas, by="b", at="t", decided_in=SESSION)
    assert out is None and why == code


def test_only_approved_crops_of_the_pins_own_picture_are_usable():
    assert P.approved_crops(pinned_with_crops()) == {"key": "c1", "status": "approved",
                                                     "crops": {"face": FACE, "body": BODY, "torso": TORSO}}
    assert P.approved_crops(pin(cut=cut())) is None  # cut, not decided (auto)
    assert P.approved_crops(pin(crops=decided("rejected"))) is None
    # mutation follow-up: a rejected decision is never usable, even one carrying every crop's bytes
    assert P.approved_crops(pin(crops={**decided(), "status": "rejected"})) is None
    assert P.approved_crops(pinned_with_crops(imageRef="https://cdn/redrawn.png")) is None
    assert P.approved_crops(pinned_with_crops(sha256="d" * 64)) is None
    assert P.approved_crops(pin(crops=decided(schema="other"))) is None
    assert P.approved_crops(pin(crops=decided(refs={"face": FACE}))) is None
    assert P.approved_crops(pin(crops=decided(sha256={"face": CROP_SHA[FACE], "body": "nope", "torso": "x"}))) is None
    assert P.approved_crops(pin(crops=decided(sha256={"face": CROP_SHA[FACE], "body": CROP_SHA[BODY]}))) is None
    assert P.approved_crops(None) is None


def test_why_a_pinned_picture_has_no_usable_crops():
    assert P.crops_refusal(None, IMAGE) == P.NOT_PINNED
    assert P.crops_refusal(pin(), "https://cdn/other.png") == P.NOT_PINNED
    assert P.crops_refusal(pin(), IMAGE) == P.CROPS_NONE
    assert P.crops_refusal(pin(cut=cut()), IMAGE) == P.CROPS_WAITING
    assert P.crops_refusal(pin(cut=cut(), crops=decided("rejected")), IMAGE) == P.CROPS_REJECTED
    # a new cut after a rejection waits for the owner
    assert P.crops_refusal(pin(cut=cut(cutId="c2"), crops=decided("rejected")), IMAGE) == P.CROPS_WAITING
    assert P.crops_refusal(pin(cut=cut(), crops=decided(sheetSha256="9" * 64)), IMAGE) == P.CROPS_OTHER_PICTURE
    assert P.crops_refusal(pin(cut=cut(), crops=decided(imageRef="https://cdn/x.png")), IMAGE) == P.CROPS_OTHER_PICTURE
    for reason in (P.CROPS_NONE, P.CROPS_WAITING, P.CROPS_REJECTED, P.CROPS_OTHER_PICTURE, P.NOT_PINNED):
        text = P.crops_message(reason, "CHAR:C_NARIN", "SH01")
        assert text.startswith("SH01: CHAR:C_NARIN ") and "Step 3" in text and P._REASONS[reason] in text


def test_a_pin_made_again_for_the_same_picture_keeps_its_crops_and_another_picture_starts_with_none():
    earlier = pinned_with_crops()
    same = P.with_history(earlier, pin(version=4, digest="dg4"))
    assert same["crops"] == earlier["crops"] and same["cut"] == earlier["cut"] and same["version"] == 4
    assert same["history"][0]["crops"] == earlier["crops"]
    other = P.with_history(earlier, pin(imageRef="https://cdn/new.png"))
    assert "crops" not in other and "cut" not in other
    rebytes = P.with_history(earlier, pin(sha256="c" * 64))  # same address, other bytes
    assert "crops" not in rebytes and "cut" not in rebytes
    assert "crops" not in P.with_history({"schema": "other", **{k: v for k, v in earlier.items() if k != "schema"}},
                                         pin())
    assert "crops" not in P.with_history(None, pin())


def test_off_a_pin_with_no_crops_is_stored_as_before():
    """CC-1's pins never carry crops: the document is byte for byte the pin with its history."""
    earlier = pin(imageRef="https://cdn/old.png")
    assert P.with_history(earlier, pin()) == {**pin(), "history": [earlier]}


def test_the_crop_bytes_and_the_pages_summary():
    pins = {"CHAR:C_NARIN": pinned_with_crops(), "CHAR:C_EUNHO": pin(cut=cut()), "ITEM:x": None}
    assert P.crop_shas(pins) == {FACE: ("CHAR:C_NARIN", CROP_SHA[FACE]), BODY: ("CHAR:C_NARIN", CROP_SHA[BODY]),
                                 TORSO: ("CHAR:C_NARIN", CROP_SHA[TORSO])}
    # mutation follow-up: approved crops of another picture (bytes recorded) are no crops to check
    assert P.crop_shas({"CHAR:C_NARIN": pinned_with_crops(sha256="d" * 64)}) == {}
    summary = P.crops_summary(pinned_with_crops())
    assert summary["usable"] is True and summary["cut"]["cutId"] == "c1" and summary["decision"]["status"] == "approved"
    assert "by" not in summary["decision"] and "decidedIn" not in summary["decision"] and "sha256" not in summary[
        "decision"]
    assert P.crops_summary(pin()) is None and P.crops_summary(None) is None
    assert P.crops_summary(pin(cut=cut()))["usable"] is False


# --- the fact gate ---------------------------------------------------------------------------------------------------------


def crop_ref(url, kind):
    return {"assetId": "CHAR:C_NARIN", "imageRef": url, "crop": kind, "sheetImageRef": IMAGE, "role": "sheet"}


def test_a_changed_approved_crop_holds_only_with_the_switch():
    pins = {"CHAR:C_NARIN": pinned_with_crops()}
    refs = [crop_ref(FACE, "face"), crop_ref(BODY, "body")]
    assert g.pin_byte_findings(refs, [b"face", b"body"], pins, "SH01", crops=True) == []
    found = g.pin_byte_findings(refs, [b"face", b"redrawn"], pins, "SH01", crops=True)
    assert [(f["code"], f["subject"], f["pin"], f["kind"], f["imageRef"]) for f in found] == [
        (g.REFERENCE_NOT_APPROVED, "CHAR:C_NARIN", "crop_bytes_changed", "crop", BODY)]
    assert g.LEVEL[found[0]["code"]] == g.HOLD
    assert g.pin_byte_findings(refs, [b"face", b"redrawn"], pins, "SH01") == []  # CC-1 alone: sheets only
    # a reference at a crop's address that is not sent as a crop is not checked as one
    assert g.pin_byte_findings([{"assetId": "X", "imageRef": BODY}], [b"other"], pins, "SH01", crops=True) == []
    # rejected or unapproved crops have no bytes to hold to
    assert g.pin_byte_findings(refs, [b"x", b"y"], {"CHAR:C_NARIN": pin(cut=cut())}, "SH01", crops=True) == []


def test_the_sheet_byte_check_is_unchanged():
    pins = {"CHAR:C_NARIN": pinned_with_crops()}
    sheet = [{"assetId": "CHAR:C_NARIN", "imageRef": IMAGE}]
    assert g.pin_byte_findings(sheet, [BYTES], pins, "SH01", crops=True) == []
    assert [f["pin"] for f in g.pin_byte_findings(sheet, [b"x"], pins, "SH01", crops=True)] == ["bytes_changed"]


def test_crop_findings_hold_each_held_person_once():
    chosen = {"C_NARIN": {"crops": None, "reason": P.CROPS_WAITING, "held": True},
              "C_EUNHO": {"crops": ["face", "body"], "reason": "crops"}, "C_X": None}
    found = g.crop_findings(chosen, "SH01")
    assert [(f["code"], f["subject"], f["pin"], f["kind"], f["step"]) for f in found] == [
        (g.CAST_NO_REFERENCE, "CHAR:C_NARIN", P.CROPS_WAITING, "crops", "step3")]
    assert g.LEVEL[g.CAST_NO_REFERENCE] == g.HOLD and "approval" in found[0]["message"]
    assert g.crop_findings({}, "SH01") == [] and g.crop_findings(None, "SH01") == []


# --- the references a keyframe or clip sends -------------------------------------------------------------------------------


def sheet(asset="CHAR:C_NARIN", url=IMAGE, **over):
    return {"assetId": asset, "imageRef": url, "name": "Narin", "role": "sheet", **over}


@pytest.fixture
def no_cutting(monkeypatch):
    calls = []

    async def crops_for(*a, **k):
        calls.append((a, k))
        return crop_doc(status="auto")

    monkeypatch.setattr(assets, "crops_for", crops_for)
    return calls


async def refs(references, pins, face_hidden=frozenset(), **kw):
    return await assets.identity_references(None, None, "p", references, names={"C_NARIN": "Narin"},
                                            face_hidden=set(face_hidden), outfit_changed=set(), pins=pins, **kw)


@pytest.mark.asyncio
async def test_on_the_approved_crops_replace_the_pinned_picture_and_nothing_is_cut(no_cutting):
    out, chosen = await refs([sheet(), {"assetId": "ITEM:sword", "imageRef": "s", "role": "sheet"}],
                             {"CHAR:C_NARIN": pinned_with_crops()})
    assert [r["imageRef"] for r in out] == [FACE, BODY, "s"]
    assert all(r["sheetImageRef"] == IMAGE for r in out[:2])
    assert chosen == {"C_NARIN": {"crops": ["face", "body"], "reason": "crops", "cropKey": "c1"}}
    assert no_cutting == []  # replay: 0 crop calls while drawing


@pytest.mark.asyncio
@pytest.mark.parametrize("p,reason", [
    (pin(), P.CROPS_NONE),
    (pin(cut=cut()), P.CROPS_WAITING),  # an automatic crop is never sent
    (pin(cut=cut(), crops=decided("rejected")), P.CROPS_REJECTED),  # a rejected crop holds, not the whole sheet
    (pin(imageRef="https://cdn/other.png"), P.NOT_PINNED),
    (None, P.NOT_PINNED),
])
async def test_on_a_person_without_approved_crops_is_sent_nothing_and_held(no_cutting, p, reason):
    out, chosen = await refs([sheet()], {"CHAR:C_NARIN": p})
    assert out == [] and chosen == {"C_NARIN": {"crops": None, "reason": reason, "held": True}}
    assert no_cutting == []


HURT = "https://cdn/hurt.png"


@pytest.mark.asyncio
async def test_on_an_approved_state_sheet_is_sent_whole_and_never_cut(no_cutting):
    """Review H-1/M-1: an approved state sheet is known from the gate's result (``state_sheets``), not from the
    reference: a keyframe's references carry no ``stateKey``."""
    state = sheet(url=HURT)
    out, chosen = await refs([state], {"CHAR:C_NARIN": pinned_with_crops()}, state_sheets=frozenset({HURT}))
    assert out == [state] and chosen["C_NARIN"]["reason"] == assets.STATE_SHEET_WHOLE
    assert chosen["C_NARIN"]["legacyReference"] is True and no_cutting == []
    out, chosen = await refs([state], {"CHAR:C_NARIN": pinned_with_crops()}, face_hidden={"C_NARIN"},
                             state_sheets=frozenset({HURT}))
    assert out == [] and chosen["C_NARIN"]["reason"] == assets.HIDDEN_NO_CROPS  # a hidden face: no whole picture


@pytest.mark.asyncio
async def test_the_pinned_picture_is_sent_as_its_approved_crops_even_when_the_gate_lists_it_as_a_state_sheet(no_cutting):
    out, chosen = await refs([sheet()], {"CHAR:C_NARIN": pinned_with_crops()}, state_sheets=frozenset({IMAGE}))
    assert [r["imageRef"] for r in out] == [FACE, BODY] and chosen["C_NARIN"]["reason"] == "crops"


@pytest.mark.asyncio
async def test_review_m1_a_state_key_on_the_reference_never_makes_a_picture_an_approved_state_sheet(no_cutting):
    marked = sheet(url=HURT, stateKey="hurt")  # the clip copies the source's state key per asset, not per picture
    out, chosen = await refs([marked], {"CHAR:C_NARIN": pinned_with_crops()})
    assert out == [] and chosen["C_NARIN"] == {"crops": None, "reason": P.NOT_PINNED, "held": True}


def test_the_gates_approved_state_sheets():
    assert g.state_sheet_pictures({HURT: g.STATE_SHEET, IMAGE: g.STEP3_PIN, "v": g.STEP3}) == frozenset({HURT})
    assert g.state_sheet_pictures(None) == frozenset()


@pytest.mark.asyncio
async def test_on_a_hidden_face_gets_the_approved_torso_or_nothing(no_cutting):
    out, chosen = await refs([sheet()], {"CHAR:C_NARIN": pinned_with_crops()}, face_hidden={"C_NARIN"})
    assert [r["imageRef"] for r in out] == [TORSO] and chosen["C_NARIN"]["reason"] == "face_hidden"
    no_torso = pin(cut=cut(), crops=decided(refs={"face": FACE, "body": BODY},
                                            sha256={"face": CROP_SHA[FACE], "body": CROP_SHA[BODY]}))
    out, chosen = await refs([sheet()], {"CHAR:C_NARIN": no_torso}, face_hidden={"C_NARIN"})
    assert out == [] and chosen["C_NARIN"]["crops"] == []


@pytest.mark.asyncio
async def test_on_a_held_person_stays_held_whatever_its_other_pictures(no_cutting):
    state = sheet(url=HURT)
    for order in ([state, sheet()], [sheet(), state]):
        out, chosen = await refs(order, {"CHAR:C_NARIN": pin(cut=cut())}, state_sheets=frozenset({HURT}))
        assert chosen["C_NARIN"]["held"] is True


@pytest.mark.asyncio
async def test_on_a_clip_fits_the_limit_with_the_approved_crops(no_cutting):
    others = [{"assetId": f"ITEM:{i}", "imageRef": f"i{i}", "role": "sheet"} for i in range(8)]
    out, chosen = await refs([sheet(), *others], {"CHAR:C_NARIN": pinned_with_crops()}, clip=True, limit=9)
    assert [r["imageRef"] for r in out][:1] == [BODY] and len(out) == 9
    assert chosen["C_NARIN"]["reason"] == "clip_limit"


@pytest.mark.asyncio
async def test_off_the_crops_are_cut_and_used_as_before(no_cutting):
    out, chosen = await assets.identity_references(None, None, "p", [sheet()], names={"C_NARIN": "Narin"},
                                                   face_hidden=set(), outfit_changed=set())
    assert [r["imageRef"] for r in out] == [FACE, BODY] and len(no_cutting) == 1
    assert "held" not in chosen["C_NARIN"]


# --- crops_for with a cut ID: new files, the sheet's bytes recorded, the shared cache untouched ----------------------------


def _png() -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (1000, 1000), (200, 10, 10)).save(out, format="PNG")
    return out.getvalue()


@pytest.mark.asyncio
@pytest.mark.parametrize("cut_id", ["c9", None])
async def test_a_cut_goes_to_new_files_and_records_the_sheets_bytes(monkeypatch, cut_id):
    from app.services import s3
    from app.workers.handlers import rc3_calls

    page = _png()
    uploads, cached = [], []

    async def call_stage(*a, **k):
        return {"face": [100, 100, 300, 300], "body": [100, 400, 900, 700], "torso": [],
                "hair_colour": "black", "eye_colour": "brown", "printed_text": False}

    async def upload_image(data, path, mime):
        uploads.append(path)
        return f"https://cdn/{path}"

    class Runs:
        async def get_identity_crop(self, p, k):
            raise AssertionError("a forced cut reads no cache")

        async def set_identity_crop(self, p, k, doc):
            cached.append(doc)

    monkeypatch.setattr(get_settings(), "gemini_api_key", "test-key")
    monkeypatch.setattr(rc3_calls, "call_stage", call_stage)
    monkeypatch.setattr(s3, "upload_image", upload_image)
    doc = await assets.crops_for(Runs(), SimpleNamespace(id="j", user_id="u", project_id="p",
                                                         type=SimpleNamespace(value="x")),
                                 "p", "Narin", IMAGE, page, force=True, **({"cut_id": cut_id} if cut_id else {}))
    key = assets.identity.crop_key(IMAGE)
    if cut_id:
        assert uploads == [f"mithril/rc3/p/identity/{key}/c9/face.png", f"mithril/rc3/p/identity/{key}/c9/body.png"]
        assert doc["cutId"] == "c9" and doc["sheetSha256"] == hashlib.sha256(page).hexdigest()
        # review L-2: each crop's bytes as cut (here: the face crop of the box, cut by the same code)
        expected = hashlib.sha256(assets.identity.cut(page, [100, 100, 300, 300])).hexdigest()
        assert doc["cropSha256"]["face"] == expected and set(doc["cropSha256"]) == {"face", "body"}
        assert cached == []  # the shared cache (and any approval on it) is never overwritten
    else:
        assert uploads == [f"mithril/rc3/p/identity/{key}/face.png", f"mithril/rc3/p/identity/{key}/body.png"]
        assert "cutId" not in doc and "sheetSha256" not in doc and cached == [doc]


# --- the routes ------------------------------------------------------------------------------------------------------------


@pytest.fixture
def world(monkeypatch):
    from app.api.routes import rc3_step3_records as step3_routes
    from app.api.routes import rc4_picture_pins as route
    from app.core import rc3_step3_approvers

    s = get_settings()
    for name in ("rc4_picture_pins_enabled", SWITCH, "rc3_identity_assets_enabled", "rc4_fact_gate_enabled"):
        monkeypatch.setattr(s, name, True)
    state = SimpleNamespace(pin=pin(), approver=True, written=[], cut_calls=[], crops_doc=crop_doc(cutId=None),
                            downloads={IMAGE: BYTES, **CROP_BYTES}, unreadable=set(), meanwhile=None)

    async def allowed(project_id, user, *, write):
        return f"projects/{project_id}"

    async def read_pin(path):
        state.read_path = path
        return state.pin

    async def bytes_sha(url):
        if url in state.unreadable or url not in state.downloads:
            return None, None
        data = state.downloads[url]
        return data, hashlib.sha256(data).hexdigest()

    async def update(path, change):
        now = state.meanwhile(state.pin) if state.meanwhile else state.pin
        doc, why = change(now)
        if doc is not None:
            state.written.append((path, doc))
            state.pin = doc
        return doc, why

    async def sheet_card(project_id, card_id):
        return {"id": card_id, "name": "C_NARIN"}

    async def crops_for(runs, job, project_id, name, image_ref, image=None, *, cut_now=True, force=False, cut_id=None):
        state.cut_calls.append({"name": name, "image_ref": image_ref, "image": image, "force": force,
                                "cut_id": cut_id, "job": job.id})
        if state.crops_doc is None:
            return None
        return {**state.crops_doc, "cutId": cut_id, "sheetSha256": hashlib.sha256(image).hexdigest()}

    monkeypatch.setattr(step3_routes, "_allowed", allowed)
    monkeypatch.setattr(rc3_step3_approvers, "configured", lambda: frozenset({"owner-1"} if state.approver else set()))
    monkeypatch.setattr(route, "_read_pin", read_pin)
    monkeypatch.setattr(route, "_bytes_sha", bytes_sha)
    monkeypatch.setattr(route, "_update", update)
    monkeypatch.setattr(route, "_sheet_card", sheet_card)
    monkeypatch.setattr(assets, "crops_for", crops_for)
    from app.services import firestore

    monkeypatch.setattr(firestore, "get_rc3_run_service", lambda: object())
    return route, state


def cut_body(route, **over):
    kw = {"project_id": "p", "record_key": "chr_narin", "state_key": "adult", "image_ref": IMAGE}
    kw.update(over)
    return route.CropCutRequest(**kw)


def decision_body(route, **over):
    kw = {"project_id": "p", "record_key": "chr_narin", "state_key": "adult", "cut_id": "c1", "decision": "approved"}
    kw.update(over)
    return route.CropDecisionRequest(**kw)


@pytest.mark.asyncio
async def test_the_route_cuts_the_pinned_pictures_crops_into_the_pin(world):
    route, state = world
    out = await route.cut_crops(cut_body(route), USER, SESSION)
    call = state.cut_calls[0]
    assert call["image"] == BYTES and call["force"] is True and call["image_ref"] == IMAGE and call["name"] == "C_NARIN"
    assert call["cut_id"] and call["job"].endswith(call["cut_id"])
    assert state.read_path == "projects/p/rc3StatePictures/chr_narin__adult"
    path, doc = state.written[0]
    assert path == state.read_path and doc["cut"]["cutId"] == call["cut_id"] and doc["cut"]["sheetSha256"] == SHA
    assert out["crops"]["cut"]["cutId"] == call["cut_id"] and out["crops"]["usable"] is False
    assert doc["imageRef"] == IMAGE and doc["sha256"] == SHA  # the pin itself unchanged


@pytest.mark.asyncio
async def test_the_route_returns_the_pins_cut_without_cutting_again_unless_asked(world):
    route, state = world
    state.pin = pin(cut=cut())
    out = await route.cut_crops(cut_body(route), USER, SESSION)
    assert state.cut_calls == [] and state.written == [] and out["crops"]["cut"]["cutId"] == "c1"
    await route.cut_crops(cut_body(route, force=True), USER, SESSION)
    assert len(state.cut_calls) == 1 and state.pin["cut"]["cutId"] != "c1"


@pytest.mark.asyncio
async def test_a_new_cut_never_touches_the_approved_crops(world):
    route, state = world
    state.pin = pinned_with_crops()
    await route.cut_crops(cut_body(route, force=True), USER, SESSION)
    assert state.pin["crops"] == decided() and state.pin["cut"]["cutId"] != "c1"
    assert P.approved_crops(state.pin) is not None  # the approved crops are still the ones a draw sends
    assert P.crops_refusal(pin(cut=state.pin["cut"], crops=decided("rejected")), IMAGE) == P.CROPS_WAITING


@pytest.mark.asyncio
@pytest.mark.parametrize("case,code,http", [
    ("no_pin", P.NO_PIN, 409),
    ("other_picture", P.SHEET_CHANGED, 409),
    ("bytes_changed", P.SHEET_CHANGED, 409),
    ("unreadable", P.SHEET_CHANGED, 409),
    ("cut_failed", "crop_failed", 502),
    ("pinned_again_meanwhile", P.SHEET_CHANGED, 409),
    ("not_approver", "not_an_approver", 403),
    ("no_session", "session_ref", 409),
])
async def test_the_cut_route_refuses(world, case, code, http):
    route, state = world
    body, session = cut_body(route), SESSION
    if case == "no_pin":
        state.pin = None
    elif case == "other_picture":
        body = cut_body(route, image_ref="https://cdn/what-the-page-showed.png")
    elif case == "bytes_changed":
        state.downloads[IMAGE] = b"redrawn at the same address"
    elif case == "unreadable":
        state.unreadable.add(IMAGE)
    elif case == "cut_failed":
        state.crops_doc = None
    elif case == "pinned_again_meanwhile":
        state.meanwhile = lambda p: {**p, "sha256": "a" * 64}
    elif case == "not_approver":
        state.approver = False
    else:
        session = None
    with pytest.raises(HTTPException) as err:
        await route.cut_crops(body, USER, session)
    assert err.value.status_code == http and err.value.detail["code"] == code and state.written == []
    if case in ("no_pin", "other_picture", "bytes_changed", "unreadable", "not_approver", "no_session"):
        assert state.cut_calls == []  # refused before anything is paid


@pytest.mark.asyncio
async def test_the_route_approves_the_cut_the_owner_saw_with_each_crops_bytes(world):
    route, state = world
    state.pin = pin(cut=cut())
    out = await route.decide_crops(decision_body(route), USER, SESSION)
    stored = state.pin["crops"]
    assert stored["status"] == "approved" and stored["cutId"] == "c1" and stored["decidedIn"] == SESSION
    assert stored["sha256"] == {"face": CROP_SHA[FACE], "body": CROP_SHA[BODY], "torso": CROP_SHA[TORSO]}
    assert stored["by"] == "owner:owner-1" and out["crops"]["usable"] is True
    assert P.approved_crops(state.pin)["crops"]["face"] == FACE


@pytest.mark.asyncio
async def test_the_route_rejects_without_reading_the_crops(world):
    route, state = world
    state.pin = pin(cut=cut())
    state.unreadable |= {FACE, BODY, TORSO}
    out = await route.decide_crops(decision_body(route, decision="rejected"), USER, SESSION)
    assert state.pin["crops"]["status"] == "rejected" and out["crops"]["usable"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("case,code", [
    ("no_pin", P.NO_PIN),
    ("other_cut", P.CUT_CHANGED),
    ("unreadable", P.CROPS_UNREADABLE),
    ("cut_again_meanwhile", P.CUT_CHANGED),
    ("pinned_again_meanwhile", P.CUT_CHANGED),
])
async def test_the_decision_route_refuses(world, case, code):
    route, state = world
    state.pin = pin(cut=cut())
    body = decision_body(route)
    if case == "no_pin":
        state.pin = None
    elif case == "other_cut":
        body = decision_body(route, cut_id="c0")
    elif case == "unreadable":
        state.unreadable.add(BODY)
    elif case == "cut_again_meanwhile":
        state.meanwhile = lambda p: {**p, "cut": cut(cutId="c2")}
    else:
        state.meanwhile = lambda p: {**p, "imageRef": "https://cdn/new.png"}
    with pytest.raises(HTTPException) as err:
        await route.decide_crops(body, USER, SESSION)
    assert err.value.status_code == 409 and err.value.detail["code"] == code and state.written == []


@pytest.mark.asyncio
async def test_off_the_crop_routes_are_not_there(world, monkeypatch):
    route, state = world
    monkeypatch.setattr(get_settings(), SWITCH, False)
    for call in (route.cut_crops(cut_body(route), USER, SESSION),
                 route.decide_crops(decision_body(route), USER, SESSION)):
        with pytest.raises(HTTPException) as err:
            await call
        assert err.value.status_code == 404 and err.value.detail["code"] == "approved_crops_disabled"
    monkeypatch.setattr(get_settings(), SWITCH, True)
    monkeypatch.setattr(get_settings(), "rc4_picture_pins_enabled", False)
    with pytest.raises(HTTPException) as err:
        await route.cut_crops(cut_body(route), USER, SESSION)
    assert err.value.detail["code"] == "picture_pins_disabled"
    assert state.written == [] and state.cut_calls == []


@pytest.mark.asyncio
async def test_the_crop_routes_use_step3s_own_decision_rule(monkeypatch):
    """The real ``_allowed``: with the Step 3 records switch off both are refused (404) before anything is read."""
    from app.api.routes import rc4_picture_pins as route

    s = get_settings()
    for name in ("rc4_picture_pins_enabled", SWITCH, "rc3_identity_assets_enabled", "rc4_fact_gate_enabled"):
        monkeypatch.setattr(s, name, True)
    monkeypatch.setattr(s, "rc3_step3_records_enabled", False)
    for call in (route.cut_crops(cut_body(route), USER, SESSION),
                 route.decide_crops(decision_body(route), USER, SESSION)):
        with pytest.raises(HTTPException) as err:
            await call
        assert err.value.status_code == 404 and err.value.detail["code"] == "step3_records_disabled"


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [False, True])
async def test_the_list_shows_crops_only_while_on(monkeypatch, on):
    from app.api.routes import rc3_step3_records as step3_routes
    from app.api.routes import rc4_picture_pins as route
    from app.services import firestore

    s = get_settings()
    monkeypatch.setattr(s, "rc4_picture_pins_enabled", True)
    monkeypatch.setattr(s, SWITCH, on)

    async def allowed(project_id, user, *, write):
        return "projects/p"

    class Coll:
        def limit(self, n):
            return self

        async def stream(self):
            yield SimpleNamespace(to_dict=lambda: pinned_with_crops())

    monkeypatch.setattr(step3_routes, "_allowed", allowed)
    monkeypatch.setattr(firestore, "get_db", lambda: SimpleNamespace(collection=lambda path: Coll()))
    out = (await route.list_pins("p", USER))["pins"][0]
    assert ("crops" in out) is on
    if on:
        assert out["crops"] == P.crops_summary(pinned_with_crops())


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", [None, SWITCH, "rc3_identity_assets_enabled", "rc4_picture_pins_enabled",
                                     "rc4_fact_gate_enabled"])
async def test_the_page_config_says_approved_crops_only_while_everything_is_on(monkeypatch, missing):
    from app.api.routes import rc3_approvals

    s = get_settings()
    for name in ("rc3_step3_foundation_enabled", "rc3_step3_records_enabled", "rc4_fact_gate_enabled",
                 "rc4_picture_pins_enabled", "rc3_identity_assets_enabled", SWITCH):
        monkeypatch.setattr(s, name, name != missing)
    config = await rc3_approvals.rc3_config(USER)
    assert ("approvedCrops" in config) is (missing is None)


@pytest.mark.asyncio
async def test_the_pin_is_changed_in_one_transaction(monkeypatch):
    from google.cloud import firestore as gcf

    from app.api.routes import rc4_picture_pins as route
    from app.services import firestore

    calls = []

    class Tx:
        def set(self, ref, doc):
            calls.append(("set", ref.path, doc))

    class Ref:
        def __init__(self, path):
            self.path = path

        async def get(self, transaction=None):
            calls.append(("get", self.path, transaction is not None))
            return SimpleNamespace(exists=True, to_dict=lambda: pin())

    def transactional(fn):
        async def run(tx):
            return await fn(tx)
        return run

    monkeypatch.setattr(gcf, "async_transactional", transactional)
    monkeypatch.setattr(firestore, "get_db", lambda: SimpleNamespace(document=Ref, transaction=Tx))
    doc, why = await route._update("projects/p/x", lambda now: ({**now, "cut": cut()}, None))
    assert why is None and [c[0] for c in calls] == ["get", "set"] and calls[0][2] is True and calls[1][2] == doc
    calls.clear()
    doc, why = await route._update("projects/p/x", lambda now: (None, P.CUT_CHANGED))
    assert doc is None and why == P.CUT_CHANGED and [c[0] for c in calls] == ["get"]


# --- the handlers ----------------------------------------------------------------------------------------------------------


def test_the_keyframe_uses_approved_crops_only_with_the_switch_and_holds_before_any_paid_call():
    frame = textwrap.dedent(inspect.getsource(rc3_frame_generation.process_rc3_frame))
    assert "if settings.rc4_approved_crops_enabled and settings.rc4_picture_pins_enabled\n" in frame
    assert '**({"pins": crop_pins, "state_sheets": rc4_fact_gate.state_sheet_pictures(fact_gate_approved)}' in frame
    held = frame.index("held_crops = rc4_fact_gate.crop_findings(identity_refs, shot_id)")
    assert "return await fail(" in frame[held:held + 400] and 'await write_frame({"factGate": fact_gate})' in frame[
        held:held + 400]
    assert frame.index("cards, place_card = await _cards(") > held
    assert '**({"crops": True} if settings.rc4_approved_crops_enabled and identity_on else {})' in frame


def test_the_clip_uses_approved_crops_only_with_the_switch_and_holds_before_the_voice_and_render():
    gate = textwrap.dedent(inspect.getsource(rc3_clip_generation._fact_gate))
    assert 'if keep is not None:\n        keep["pins"] = pins' in gate
    source = inspect.getsource(rc3_clip_generation)
    # CC-4 also asks for the pins; CC-2's crop step checks its own switch.
    assert '({} if settings.rc4_approved_crops_enabled or settings.rc4_cast_context_enabled' in source
    assert 'and settings.rc4_picture_pins_enabled and settings.rc4_approved_crops_enabled else None)' in source
    assert '**({"keep": gate_kept} if gate_kept is not None else {})' in source
    held = source.index('held_crops = rc4_fact_gate.crop_findings(request["identityRefs"], shot_id)')
    assert "raise ClipStopped(rc4_fact_gate.ERROR" in source[held:held + 400]
    assert source.index("rc4_fact_gate.final_findings(request[\"references\"]") > held


@pytest.mark.asyncio
async def test_the_clip_gate_hands_back_its_pins(monkeypatch):
    from app.services import rc4_fact_gate as gate_service

    s = get_settings()
    monkeypatch.setattr(s, "rc4_picture_pins_enabled", True)
    pins = {"CHAR:C_NARIN": pinned_with_crops()}

    async def package(*a):
        return {"lookup": {}}, None

    async def nothing(*a, **k):
        return None

    async def none_list(*a, **k):
        return []

    async def pins_for(*a):
        return pins

    async def abilities(*a):
        return [], {}

    monkeypatch.setattr(gate_service, "package", package)
    monkeypatch.setattr(gate_service, "approved_places", nothing)
    monkeypatch.setattr(gate_service, "shot", lambda *a, **k: {"shotId": "SH01", "findings": [], "status": "pass",
                                                                "versions": {}})
    monkeypatch.setattr(gate_service, "effect_candidates", lambda *a: [])
    monkeypatch.setattr(gate_service, "candidates", lambda *a: [])
    monkeypatch.setattr(gate_service, "state_sheets_for", none_list)
    monkeypatch.setattr(gate_service, "pins_for", pins_for)
    monkeypatch.setattr(gate_service, "pictures", lambda *a, **k: (a[1], {}))
    monkeypatch.setattr(rc3_clip_generation, "ability_parts", abilities)
    monkeypatch.setattr(g, "keyframe_findings", lambda *a, **k: [])
    monkeypatch.setattr(g, "with_findings", lambda result, found: result)
    kept: dict = {}
    await rc3_clip_generation._fact_gate(None, ("p", "u"), "r", {}, {}, "SH01", {}, {}, {}, [], {}, keep=kept)
    assert kept == {"pins": pins}


# --- review L-1, L-4, L-5, L-6 ----------------------------------------------------------------------------------------------


def test_review_l1_rejecting_a_newer_cut_keeps_the_approved_crops():
    earlier = pin(cut=cut(cutId="c2"), crops=decided())  # c1 approved, c2 cut since
    rejected, _ = P.decide_crops(earlier, "c2", "rejected", None, by="b", at="t", decided_in=SESSION)
    after = P.after_decision(earlier, rejected)
    assert after["crops"] == decided() and "cut" not in after and P.approved_crops(after) is not None
    # the cut that was approved, rejected later, is rejected: nothing approved remains
    own, _ = P.decide_crops(pin(cut=cut(), crops=decided()), "c1", "rejected", None, by="b", at="t", decided_in=SESSION)
    assert P.after_decision(pin(cut=cut(), crops=decided()), own)["crops"]["status"] == "rejected"
    # approving a newer cut replaces the approved crops
    newer = pin(cut=cut(cutId="c2"), crops=decided())
    approved, _ = P.decide_crops(newer, "c2", "approved", {"face": CROP_SHA[FACE], "body": CROP_SHA[BODY],
                                                            "torso": CROP_SHA[TORSO]}, by="b", at="t", decided_in=SESSION)
    assert P.after_decision(newer, approved)["crops"]["cutId"] == "c2"
    # a first rejection with nothing approved is recorded
    first, _ = P.decide_crops(pin(cut=cut()), "c1", "rejected", None, by="b", at="t", decided_in=SESSION)
    assert P.after_decision(pin(cut=cut()), first)["crops"]["status"] == "rejected"


@pytest.mark.asyncio
async def test_review_l1_the_route_keeps_the_approved_crops_when_a_newer_cut_is_rejected(world):
    route, state = world
    state.pin = pin(cut=cut(cutId="c2"), crops=decided())
    out = await route.decide_crops(decision_body(route, cut_id="c2", decision="rejected"), USER, SESSION)
    assert state.pin["crops"] == decided() and "cut" not in state.pin and out["crops"]["usable"] is True


@pytest.mark.asyncio
async def test_review_l2_the_route_refuses_crops_whose_bytes_changed_since_the_cut(world):
    route, state = world
    state.pin = pin(cut=cut())
    state.downloads[BODY] = b"another body at the same address"
    with pytest.raises(HTTPException) as err:
        await route.decide_crops(decision_body(route), USER, SESSION)
    assert err.value.detail["code"] == P.CROPS_CHANGED and state.written == []


@pytest.mark.asyncio
async def test_review_l4_a_held_or_hidden_person_takes_no_place_in_a_clips_limit(no_cutting):
    """Eight items and two people: one with approved crops, one held. The held one sends nothing, so the first keeps its
    face and its body (10 images would be over the limit of 10 only if the held one were counted)."""
    others = [{"assetId": f"ITEM:{i}", "imageRef": f"i{i}", "role": "sheet"} for i in range(8)]
    eunho = sheet(asset="CHAR:C_EUNHO", url="https://cdn/eunho.png")
    out, chosen = await refs([sheet(), eunho, *others], {"CHAR:C_NARIN": pinned_with_crops(), "CHAR:C_EUNHO": pin(
        imageRef="https://cdn/eunho.png")}, clip=True, limit=10)
    assert [r["imageRef"] for r in out][:2] == [FACE, BODY] and len(out) == 10
    assert chosen["C_NARIN"]["reason"] == "clip" and chosen["C_EUNHO"]["held"] is True
    assert chosen["C_EUNHO"]["reason"] == P.CROPS_NONE  # a held reason is never rewritten by the limit


@pytest.mark.asyncio
@pytest.mark.parametrize("off", ["rc3_identity_assets_enabled", "rc4_fact_gate_enabled"])
async def test_review_l5_no_paid_cut_while_no_draw_would_use_the_crops(world, monkeypatch, off):
    route, state = world
    monkeypatch.setattr(get_settings(), off, False)
    with pytest.raises(HTTPException) as err:
        await route.cut_crops(cut_body(route), USER, SESSION)
    assert err.value.status_code == 404 and state.cut_calls == []


@pytest.mark.asyncio
async def test_review_l6_the_pin_answer_carries_no_crops_with_who_or_session(monkeypatch):
    from app.api.routes import rc3_step3_records as step3_routes
    from app.api.routes import rc4_picture_pins as route
    from app.core import rc3_step3_approvers, rc3_step3_versions

    monkeypatch.setattr(get_settings(), "rc4_picture_pins_enabled", True)

    async def allowed(project_id, user, *, write):
        return "projects/p"

    async def read_for_page(root, key):
        return SimpleNamespace(exists=True, history={"head": {"approvedVersion": 3}}, stored_errors=[], seal_errors=[])

    async def sheet_card(project_id, card_id):
        return {"id": "prop_narin", "designSheetImageRef": IMAGE}

    async def image_sha(url):
        return SHA

    async def store(path, new):
        return P.with_history(pinned_with_crops(), new)

    monkeypatch.setattr(step3_routes, "_allowed", allowed)
    monkeypatch.setattr(step3_routes, "read_for_page", read_for_page)
    monkeypatch.setattr(rc3_step3_versions, "approved", lambda history, n: {
        "content": {"states": [{"stateKey": "adult", "sheet": {"cardId": "prop_narin"}}]},
        "parts": ["state_adult"], "digest": "dg3"})
    monkeypatch.setattr(rc3_step3_approvers, "configured", lambda: frozenset({"owner-1"}))
    monkeypatch.setattr(route, "_sheet_card", sheet_card)
    monkeypatch.setattr(route, "_image_sha", image_sha)
    monkeypatch.setattr(route, "_store", store)
    out = await route.pin_picture(route.PicturePinRequest(project_id="p", record_key="chr_narin", state_key="adult",
                                                          image_ref=IMAGE, version=3), USER, SESSION)
    assert "crops" not in out["pin"] and "cut" not in out["pin"] and out["pin"]["imageRef"] == IMAGE


# --- phase A review: M-1 (crop freshness), M-2 (the whole picture), M-3 (words) ---------------------------------------------


def whole_pin(**over):
    decision, why = P.decide_whole(pin(), by="owner:owner-1", at="t", decided_in=SESSION)
    assert why is None
    return pin(crops=decision, **over)


def test_phase_review_m2_the_whole_picture_is_a_decision_on_the_pins_own_picture():
    decision, why = P.decide_whole(pin(), by="b", at="t", decided_in=SESSION)
    assert why is None and decision["status"] == P.WHOLE and decision["imageRef"] == IMAGE
    assert decision["sheetSha256"] == SHA and decision["refs"] == {} and decision["decidedIn"] == SESSION
    assert P.decide_whole(None, by="b", at="t", decided_in=SESSION) == (None, P.NO_PIN)
    assert P.decide_whole(pin(schema="x"), by="b", at="t", decided_in=SESSION) == (None, P.NO_PIN)
    assert P.decide_whole(pin(sha256=None), by="b", at="t", decided_in=SESSION) == (None, P.NO_PIN)
    assert P.whole_approved(whole_pin()) and P.approved_crops(whole_pin()) is None
    assert not P.whole_approved(whole_pin(imageRef="https://cdn/redrawn.png"))  # another picture: not covered
    assert not P.whole_approved(whole_pin(sha256="d" * 64))  # other bytes: not covered
    assert not P.whole_approved(pin(crops={**whole_pin()["crops"], "schema": "x"}))
    assert not P.whole_approved(pin()) and not P.whole_approved(None)


def test_phase_review_m1_what_a_draw_sends_for_a_pin():
    assert P.drawn_as(pinned_with_crops()) == "c1"
    assert P.drawn_as(whole_pin()) == P.WHOLE
    assert P.drawn_as(pin(cut=cut())) is None and P.drawn_as(None) is None
    assert P.crops_summary(whole_pin())["usable"] is True


def test_phase_review_m2_rejecting_a_newer_cut_keeps_the_whole_picture_choice():
    earlier = whole_pin(cut=cut(cutId="c2"))
    rejected, _ = P.decide_crops(earlier, "c2", "rejected", None, by="b", at="t", decided_in=SESSION)
    after = P.after_decision(earlier, rejected)
    assert P.whole_approved(after) and "cut" not in after


def test_phase_review_m1_crop_freshness():
    now = {"base": "b1", "fingerprint": "b1", "records": {}}
    drawn = g.with_crops(now, {"CHAR:C_NARIN": "c1"})
    assert drawn["base"] == "b1" and drawn["crops"] == {"CHAR:C_NARIN": "c1"} and drawn["fingerprint"] != "b1"
    assert g.with_crops(now, {})["crops"] == {}  # recorded even empty: drawn with the approved crops on
    pins = {"CHAR:C_NARIN": pinned_with_crops()}
    assert g.fresh_crops(drawn, pins) is True
    assert g.fresh_crops(drawn, None) is True  # the switch off: not checked
    assert g.fresh_crops(now, pins) is False  # drawn before the approved crops were on
    assert g.fresh_crops(None, pins) is False
    assert g.fresh_crops(drawn, {"CHAR:C_NARIN": pin(cut=cut(cutId="c2"), crops=decided(cutId="c2"))}) is False
    assert g.fresh_crops(drawn, {"CHAR:C_NARIN": whole_pin()}) is False
    assert g.fresh_crops(drawn, {}) is False  # the pin not read: not shown to be current
    assert g.fresh_crops(g.with_crops(now, {"CHAR:C_NARIN": P.WHOLE}), {"CHAR:C_NARIN": whole_pin()}) is True
    frame = {"imageKey": "k", "factGate": {"status": g.PASS, "imageKey": "k", "snapshot": {}, "versions": drawn}}
    assert g.fresh(frame, "b1", None, crops=pins) and not g.fresh(frame, "b1", None, crops={})
    assert g.keyframe_findings(frame, {"base": "b1"}, "SH01", crops=pins) == []
    assert [f["code"] for f in g.keyframe_findings(frame, {"base": "b1"}, "SH01", crops={})] == [g.KEYFRAME_STALE]
    assert g.keyframe_findings(frame, {"base": "b1"}, "SH01") == []  # the switch off: as before


def test_phase_review_m1_what_each_person_was_sent_as():
    chosen = {"C_NARIN": {"crops": ["face", "body"], "reason": "crops", "cropKey": "c1"},
              "C_EUNHO": {"crops": None, "reason": assets.OWNER_WHOLE, "legacyReference": True, "drawnAs": P.WHOLE},
              "C_JUN": {"crops": None, "reason": P.CROPS_WAITING, "held": True},
              "C_MIRA": {"crops": None, "reason": assets.STATE_SHEET_WHOLE, "legacyReference": True}}
    assert assets.pinned_drawn(chosen) == {"CHAR:C_EUNHO": P.WHOLE, "CHAR:C_NARIN": "c1"}
    assert assets.pinned_drawn(None) == {}


@pytest.mark.asyncio
async def test_phase_review_m2_the_whole_picture_is_sent_and_a_hidden_face_still_gets_none(no_cutting):
    out, chosen = await refs([sheet()], {"CHAR:C_NARIN": whole_pin()})
    assert [r["imageRef"] for r in out] == [IMAGE] and chosen["C_NARIN"]["drawnAs"] == P.WHOLE
    assert chosen["C_NARIN"]["reason"] == assets.OWNER_WHOLE and no_cutting == []
    out, chosen = await refs([sheet()], {"CHAR:C_NARIN": whole_pin()}, face_hidden={"C_NARIN"})
    assert out == [] and chosen["C_NARIN"]["reason"] == assets.HIDDEN_NO_CROPS
    out, chosen = await refs([sheet()], {"CHAR:C_NARIN": whole_pin(imageRef="https://cdn/other.png")})
    assert out == [] and chosen["C_NARIN"]["held"] is True  # the choice was for another picture
    # mutation follow-up: a pin of another picture with its own whole-picture choice never sends this sheet
    other = "https://cdn/other.png"
    elsewhere = pin(imageRef=other, crops={**whole_pin()["crops"], "imageRef": other})
    assert P.whole_approved(elsewhere)
    out, chosen = await refs([sheet()], {"CHAR:C_NARIN": elsewhere})
    assert out == [] and chosen["C_NARIN"] == {"crops": None, "reason": P.NOT_PINNED, "held": True}


@pytest.mark.asyncio
async def test_phase_review_m2_the_route_records_the_whole_picture(world):
    route, state = world
    out = await route.decide_crops(decision_body(route, cut_id=None, decision="whole", image_ref=IMAGE), USER, SESSION)
    assert P.whole_approved(state.pin) and out["crops"]["usable"] is True and state.pin["crops"]["by"] == "owner:owner-1"


@pytest.mark.asyncio
@pytest.mark.parametrize("case,code", [("no_pin", P.NO_PIN), ("other_picture", P.SHEET_CHANGED),
                                       ("no_picture_named", P.SHEET_CHANGED), ("bytes_changed", P.SHEET_CHANGED),
                                       ("pinned_again_meanwhile", P.SHEET_CHANGED), ("no_cut_named", P.CUT_CHANGED)])
async def test_phase_review_m2_the_whole_picture_route_refuses(world, case, code):
    route, state = world
    body = decision_body(route, cut_id=None, decision="whole", image_ref=IMAGE)
    if case == "no_pin":
        state.pin = None
    elif case == "other_picture":
        body = decision_body(route, cut_id=None, decision="whole", image_ref="https://cdn/shown.png")
    elif case == "no_picture_named":
        body = decision_body(route, cut_id=None, decision="whole")
    elif case == "bytes_changed":
        state.downloads[IMAGE] = b"redrawn"
    elif case == "pinned_again_meanwhile":
        state.meanwhile = lambda p: {**p, "sha256": "a" * 64}
    else:
        body = decision_body(route, cut_id=None, decision="approved")
    with pytest.raises(HTTPException) as err:
        await route.decide_crops(body, USER, SESSION)
    assert err.value.detail["code"] == code and state.written == []


def test_phase_review_m3_a_stale_pin_says_to_make_a_new_direction_too():
    assert "make a new direction" in P.message(P.PIN_STALE, "CHAR:C_NARIN", "SH01")


@pytest.mark.asyncio
async def test_a_paid_cut_checks_the_balance_first_and_reading_the_existing_cut_does_not(world, monkeypatch):
    """Handoff P0 (paid actions): the cut is a paid vision read, so the #1053 spend gate runs before it."""
    from app.api import rc3_spend

    route, state = world
    checked = []

    async def enforce_spend(uid, job_type, ctx=None):
        checked.append(job_type)

    monkeypatch.setattr(rc3_spend, "enforce_spend", enforce_spend)
    await route.cut_crops(cut_body(route), USER, SESSION)
    assert checked == ["rc4_picture_crops"] and len(state.cut_calls) == 1
    state.pin = state.written[-1][1]  # the pin with its cut, as written
    await route.cut_crops(cut_body(route), USER, SESSION)  # the cut is there: nothing paid, nothing checked
    assert checked == ["rc4_picture_crops"]

    async def refused(uid, job_type, ctx=None):
        from fastapi import HTTPException

        raise HTTPException(status_code=402, detail={"code": "balance_too_low", "message": "low"})

    monkeypatch.setattr(rc3_spend, "enforce_spend", refused)
    calls = len(state.cut_calls)
    with pytest.raises(Exception) as err:
        await route.cut_crops(cut_body(route, force=True), USER, SESSION)
    assert getattr(err.value, "status_code", None) == 402 and len(state.cut_calls) == calls
