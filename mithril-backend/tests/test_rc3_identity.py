"""Audit P1.3 (VIS-04/06/08/12/14, SER-04; intent rc3-a-character-is-one-busy-image): identity assets.

The whole character sheet was the identity reference of every keyframe and clip, so its printed
labels and many figures leaked into frames (VIS-04). A source-changed outfit still got the sheet's
costume (VIS-12), and a face the source hides was drawn in full (VIS-14). No provider is called here:
the crop call is replaced by stored crop docs.
"""

import io

import pytest
from PIL import Image

from app.core import rc3_identity as identity
from app.core import rc3_profiles, rc3_shot_spec, rc3_state_refs
from app.core import rc3_visual_qa as qa
from app.services import rc3_identity_assets as assets
from app.workers.handlers import rc3_frame_generation as frame_handler
from tests.test_rc3_frame_handler import env  # noqa: F401
from tests.test_rc3_visual_qa import doc, graph

W, H = 2000, 1000  # a 2:1 page


def page() -> bytes:
    """White page with a red square (the "face") at x 100–300, y 100–300 px."""
    im = Image.new("RGB", (W, H), (255, 255, 255))
    for x in range(100, 300):
        for y in range(100, 300):
            im.putpixel((x, y), (255, 0, 0))
    out = io.BytesIO()
    im.save(out, format="PNG")
    return out.getvalue()


def crops(status=identity.AUTO, torso=True, hair="black", eyes="brown"):
    return {
        "key": "k1", "status": status, "hairColour": hair, "eyeColour": eyes,
        "crops": {"face": "https://cdn/face.png", "body": "https://cdn/body.png",
                  **({"torso": "https://cdn/torso.png"} if torso else {})},
    }


# --- boxes and cutting ---------------------------------------------------------------------------

def test_a_box_must_be_the_panel_it_names():
    # face 200x200 px on a 2000x1000 page: [ymin, xmin, ymax, xmax] = [100, 50, 300, 150] of 1000
    assert identity.box_errors("face", [100, 50, 300, 150], W, H) == []
    assert identity.box_errors("face", [100, 50, 300, 450], W, H) == ["FACE_BOX_NOT_A_FACE"]
    assert identity.box_errors("face", [0, 0, 1001, 10], W, H) == ["FACE_BOX_OUT_OF_PAGE"]
    assert identity.box_errors("face", [100, 100, 110, 110], W, H) == ["FACE_BOX_TOO_SMALL"]
    assert identity.box_errors("body", [100, 100, 900, 150], W, H) == []  # 100 x 800 px: standing
    assert identity.box_errors("body", [100, 100, 300, 300], W, H) == ["BODY_BOX_NOT_STANDING"]
    assert identity.box_errors("body", "nope", W, H) == ["BODY_BOX_MISSING"]


def test_a_crop_is_the_panel_alone_on_grey():
    data = identity.cut(page(), [100, 50, 300, 150])  # the red square
    with Image.open(io.BytesIO(data)) as im:
        assert im.format == "PNG"
        width, height = im.size
        assert width == height and width > 200  # the panel plus a grey border on every side
        assert im.getpixel((1, 1)) == identity.GREY
        assert im.getpixel((width // 2, height // 2)) == (255, 0, 0)


def test_the_reply_keeps_good_boxes_and_records_bad_ones():
    record = identity.checked(
        {"face": [100, 50, 300, 150], "body": [100, 100, 300, 300], "torso": [],
         "hair_colour": "black", "eye_colour": "teal", "printed_text": True}, W, H)
    assert record["boxes"] == {"face": [100, 50, 300, 150]}
    assert record["errors"] == ["BODY_BOX_NOT_STANDING"]
    assert (record["hairColour"], record["eyeColour"], record["printedText"]) == ("black", None, True)
    assert identity.reply_errors({"face": [1, 2, 3], "body": [1, 2, 3, 4], "torso": []}) == ["SCHEMA:$.face"]


# --- which crops stand in for a sheet -------------------------------------------------------------

def test_crops_replace_the_sheet_unless_there_are_none_or_the_pd_rejected_them():
    """VIS-T07 (in code): a keyframe receives the face and body crops, never the sheet."""
    assert identity.choose(crops()) == {"use": ["face", "body"], "reason": "crops"}
    assert identity.choose(None)["use"] is None
    assert identity.choose(crops(status=identity.REJECTED))["use"] is None
    assert identity.choose({"status": "auto", "crops": {"face": "f"}})["use"] is None  # no body: unusable
    assert identity.choose(crops(), clip=True)["use"] == ["face", "body"]


def test_a_hidden_face_is_never_sent():
    """VIS-T21 (in code): the source constraint outranks the sheet."""
    assert identity.choose(crops(), face_hidden=True) == {"use": ["torso"], "reason": "face_hidden"}
    assert identity.choose(crops(torso=False), face_hidden=True)["use"] == []
    block = identity.constraint_block(["Boy"])
    assert block.startswith("SOURCE CONSTRAINTS") and "Boy's face is never shown" in block
    assert identity.constraint_block([]) is None


def test_an_outfit_with_no_image_of_its_own_sends_the_face_only():
    """VIS-T18 (in code): the body crop would pin the sheet's costume."""
    assert identity.choose(crops(), outfit_without_image=True) == {"use": ["face"], "reason": "outfit_not_drawn"}


def test_crops_take_the_sheet_reference_place_with_their_own_labels():
    ref = {"assetId": "CHAR:P1", "name": "C_P1", "role": "sheet", "imageRef": "https://cdn/sheet.png"}
    out = identity.replace(ref, crops(), ["face", "body"], "Mira")
    assert [(r["imageRef"], r["name"], r["crop"]) for r in out] == [
        ("https://cdn/face.png", "Mira's face", "face"), ("https://cdn/body.png", "Mira, head to toe", "body")]
    assert all(r["assetId"] == "CHAR:P1" and r["sheetImageRef"] == "https://cdn/sheet.png" for r in out)


# --- records and variants -------------------------------------------------------------------------

def test_a_record_names_a_known_variant_base_and_known_constraints():
    record, errors = identity.clean_record(
        {"inheritsFrom": "C_NARIN", "ageNote": " 8 years old ", "constraints": [{"kind": "face_hidden", "note": "P003"}]},
        "C_NARIN_CHILD", {"C_NARIN", "C_NARIN_CHILD"})
    assert errors == [] and record == {
        "inheritsFrom": "C_NARIN", "ageNote": "8 years old", "constraints": [{"kind": "face_hidden", "note": "P003"}]}
    _, errors = identity.clean_record({"inheritsFrom": "C_NARIN_CHILD", "constraints": [{"kind": "hat"}]},
                                      "C_NARIN_CHILD", {"C_NARIN_CHILD"})
    assert errors == ["INHERITS_FROM_UNKNOWN", "CONSTRAINT_UNKNOWN"]
    assert identity.face_hidden_ids({"B": record, "C": {"constraints": []}}) == {"B"}


def test_a_variant_link_that_would_make_a_loop_is_refused_however_long_the_chain():
    """Step 3 M0 (S3-005): the server refuses a loop even when the page is bypassed or out of date."""
    known = {"C_A", "C_B", "C_C", "C_D"}
    records = {"C_A": {"inheritsFrom": "C_B"}, "C_B": {"inheritsFrom": "C_C"}}
    before = {k: dict(v) for k, v in records.items()}
    # Direct: C_B → C_A while C_A → C_B.
    assert identity.clean_record({"inheritsFrom": "C_A"}, "C_B", known, records)[1] == ["INHERITS_FROM_LOOP"]
    # Indirect: C_C → C_A while C_A → C_B → C_C.
    record, errors = identity.clean_record({"inheritsFrom": "C_A"}, "C_C", known, records)
    assert errors == ["INHERITS_FROM_LOOP"] and record["inheritsFrom"] is None
    # No loop: C_D → C_A. The saved records are read, never changed.
    record, errors = identity.clean_record({"inheritsFrom": "C_A"}, "C_D", known, records)
    assert errors == [] and record["inheritsFrom"] == "C_A" and records == before
    # Links already looping elsewhere never hang the check, nor block an unrelated link; the record that breaks the
    # loop is accepted, the one that keeps it is refused.
    looped = {"C_A": {"inheritsFrom": "C_B"}, "C_B": {"inheritsFrom": "C_A"}}
    assert identity.clean_record({"inheritsFrom": "C_A"}, "C_D", known, looped)[1] == []
    assert identity.clean_record({"inheritsFrom": None}, "C_A", known, looped)[1] == []
    assert identity.clean_record({"inheritsFrom": "C_B"}, "C_A", known, looped)[1] == ["INHERITS_FROM_LOOP"]
    # Without records (every caller before M0), only the earlier checks run.
    assert identity.clean_record({"inheritsFrom": "C_A"}, "C_C", known)[1] == []
    assert identity.leads_to("C_A", "C_C", records) and not identity.leads_to("C_C", "C_A", records)


@pytest.mark.asyncio
async def test_the_record_route_refuses_a_loop_and_writes_nothing(monkeypatch):
    """Step 3 M0 (S3-005, fix pass 5): PUT /record goes through the real transactional save on the in-memory Firestore:
    a loop is refused with 422 and nothing is written, a form older than the stored record with 409, a valid link is
    stored. (The overlapping-save cases are in test_rc3_identity_links.py.)"""
    from types import SimpleNamespace

    from fastapi import HTTPException

    from app.api.routes import rc3_identity as route
    from tests.test_rc3_identity_links import links, make

    db, service = make(monkeypatch)
    db.put("projects/p/rc3Identity/C_A", {"inheritsFrom": "C_B", "version": 1})
    db.put("projects/p/rc3Identity/C_B", {"inheritsFrom": "C_C", "version": 1})

    async def sheets(project_id):
        return {"C_A": {}, "C_B": {}, "C_C": {}, "C_D": {}}

    async def decider(project_id, user):
        return None

    monkeypatch.setattr(route, "_enabled", lambda: None)
    monkeypatch.setattr(route, "require_project_decider", decider)
    monkeypatch.setattr(route, "_sheets", sheets)
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    user = SimpleNamespace(uid="u1", name="PD", email=None)
    before = dict(db.docs)
    with pytest.raises(HTTPException) as refused:
        await route.put_rc3_identity_record(
            route.Rc3IdentityRecordRequest(project_id="p", entity_id="C_C", inherits_from="C_A"), user)
    assert refused.value.status_code == 422
    assert refused.value.detail == {"code": "invalid_record", "message": "INHERITS_FROM_LOOP"}
    assert db.docs == before
    with pytest.raises(HTTPException) as stale:
        await route.put_rc3_identity_record(
            route.Rc3IdentityRecordRequest(project_id="p", entity_id="C_A", inherits_from="C_B", base_version=0), user)
    assert stale.value.status_code == 409
    assert stale.value.detail == {"code": "record_changed", "message": "RECORD_CHANGED"}
    assert db.docs == before
    reply = await route.put_rc3_identity_record(
        route.Rc3IdentityRecordRequest(project_id="p", entity_id="C_D", inherits_from="C_A", base_version=0), user)
    assert reply["record"]["inheritsFrom"] == "C_A" and reply["record"]["version"] == 1
    assert links(db) == {"C_A": "C_B", "C_B": "C_C", "C_D": "C_A"}
    # O-14: a save whose every attempt collided with other saves is 503, and nothing is written.
    from google.api_core.exceptions import Aborted

    before, first = dict(db.docs), db.attempts
    db.commit_errors = {n: Aborted("lock timeout") for n in range(first, first + 50)}
    with pytest.raises(HTTPException) as busy:
        await route.put_rc3_identity_record(
            route.Rc3IdentityRecordRequest(project_id="p", entity_id="C_D", inherits_from="C_B", base_version=1), user)
    assert busy.value.status_code == 503
    assert busy.value.detail == {"code": "record_busy", "message": "RECORD_BUSY"}
    assert db.docs == before


def test_a_child_and_adult_must_share_hair_and_eye_colour():
    """VIS-T12 / SER-T04 (in code): brown pigtails became long black hair between variants."""
    records = {"C_NARIN_CHILD": {"inheritsFrom": "C_NARIN"}, "C_EUNHO_CHILD": {"inheritsFrom": "C_EUNHO"}}
    found = identity.variant_findings(records, {
        "C_NARIN": crops(hair="black"), "C_NARIN_CHILD": crops(hair="brown"),
        "C_EUNHO": crops(hair="other"), "C_EUNHO_CHILD": crops(hair="light"),
    })
    assert found == [{"entityId": "C_NARIN_CHILD", "inheritsFrom": "C_NARIN", "code": identity.VARIANT_HAIR,
                      "detail": "black → brown"}]
    assert identity.variant_findings(records, {"C_NARIN_CHILD": crops()}) == []  # base not cut yet


# --- the reference swap ---------------------------------------------------------------------------

class CropRuns:
    def __init__(self, docs):
        self.docs = docs

    async def get_identity_crop(self, project_id, key):
        return self.docs.get(key)


@pytest.mark.asyncio
async def test_identity_references_swap_only_character_sheets():
    sheet = "https://cdn/sheet.png"
    runs = CropRuns({identity.crop_key(sheet): crops()})
    refs = [
        {"assetId": "CHAR:P1", "name": "C_P1", "role": "sheet", "imageRef": sheet},
        {"assetId": "ITEM:bag", "name": "bag", "role": "sheet", "imageRef": "https://cdn/bag.png"},
        {"assetId": "BG:L1", "name": "alley", "role": "background", "imageRef": "https://cdn/bg.png"},
        {"assetId": "CHAR:P2", "name": "C_P2", "role": "sheet", "imageRef": "https://cdn/other.png"},
    ]
    out, chosen = await assets.identity_references(
        runs, None, "proj", refs, names={"P1": "Mira", "P2": "Eunho"}, face_hidden=set(), outfit_changed=set(),
        cut_now=False)
    assert [r["imageRef"] for r in out] == [
        "https://cdn/face.png", "https://cdn/body.png", "https://cdn/bag.png", "https://cdn/bg.png",
        "https://cdn/other.png"]
    assert chosen == {"P1": {"crops": ["face", "body"], "reason": "crops", "cropKey": "k1"},
                      "P2": {"crops": None, "reason": "no_crops", "legacyReference": True}}


@pytest.mark.asyncio
async def test_an_approved_outfit_sheet_keeps_its_body_crop():
    """A W4 state sheet that shows the new outfit replaced the reference (``stateKey``)."""
    sheet = "https://cdn/pyjamas.png"
    runs = CropRuns({identity.crop_key(sheet): crops()})
    ref = {"assetId": "CHAR:P1", "role": "sheet", "imageRef": sheet}
    _, chosen = await assets.identity_references(
        runs, None, "proj", [{**ref, "stateKey": "s1"}], names={}, face_hidden=set(), outfit_changed={"P1"},
        cut_now=False)
    assert chosen["P1"]["crops"] == ["face", "body"]
    _, chosen = await assets.identity_references(
        runs, None, "proj", [ref], names={}, face_hidden=set(), outfit_changed={"P1"}, cut_now=False)
    assert chosen["P1"]["crops"] == ["face"]


@pytest.mark.asyncio
async def test_a_malformed_crop_reply_is_asked_once_more(monkeypatch):
    """Sandbox QA 2026-11-15: one reply in five had a malformed body box; the retry was clean."""
    from app.config import get_settings
    from app.workers.handlers import rc3_calls

    monkeypatch.setattr(get_settings(), "gemini_api_key", "key")
    calls = []

    async def call_stage(recorder, **kw):
        calls.append(kw["stage"])
        if len(calls) == 1:
            raise ValueError("Reply does not match the schema: SCHEMA:$.body")
        return {"face": [100, 50, 300, 150], "body": [100, 100, 900, 150], "torso": [],
                "hair_colour": "black", "eye_colour": "brown", "printed_text": False}

    async def upload(data, key, content_type="image/png"):
        return f"https://cdn/{key}"

    class Store:
        saved = None

        async def get_identity_crop(self, project_id, key):
            return None

        async def set_identity_crop(self, project_id, key, doc):
            Store.saved = doc

    from app.services import s3

    monkeypatch.setattr(rc3_calls, "call_stage", call_stage)
    monkeypatch.setattr(s3, "upload_image", upload)
    doc = await assets.crops_for(Store(), None, "p", "Mira", "https://cdn/sheet.png", page())
    assert calls == ["rc3_identity_crop", "rc3_identity_crop"] and identity.usable(doc) and Store.saved is doc


# --- spec, states and checks ----------------------------------------------------------------------

def test_a_clip_drops_the_last_faces_only_when_the_limit_is_reached():
    """Sandbox QA 2026-11-15: Eunho's body crop was the neck-down view, so a clip gets the face too."""
    picks = [["face", "body"], ["face", "body"], None, []]
    assert identity.fit_limit(picks, fixed=2, limit=8) == picks  # 2 + 2 + 2 + 1 + 0 = 7
    assert identity.fit_limit(picks, fixed=3, limit=7) == [["face", "body"], ["body"], None, []]
    assert identity.fit_limit(picks, fixed=6, limit=7) == [["body"], ["body"], None, []]  # as far as it goes


@pytest.mark.asyncio
async def test_clip_references_keep_faces_within_the_limit():
    sheets = {f"https://cdn/{e}.png": crops() for e in ("a", "b")}
    runs = CropRuns({identity.crop_key(k): v for k, v in sheets.items()})
    refs = [{"assetId": f"CHAR:{e}", "imageRef": f"https://cdn/{e}.png"} for e in ("a", "b")]
    refs.append({"assetId": "BG:L1", "role": "background", "imageRef": "https://cdn/bg.png"})
    out, chosen = await assets.identity_references(
        runs, None, "p", refs, names={}, face_hidden=set(), outfit_changed=set(), clip=True, cut_now=False, limit=4)
    assert [r.get("crop") for r in out] == ["face", "body", "body", None]
    assert chosen["b"] == {"crops": ["body"], "reason": "clip_limit", "cropKey": "k1"}
    assert chosen["a"]["crops"] == ["face", "body"]


def test_the_spec_carries_each_character_outfit_and_hidden_face():
    g = graph()
    g["scene"]["shots"][0]["events"].append(
        {"verb": "change_outfit", "actor": "P1", "outfit": "pyjamas", "source_refs": ["P2"]})
    spec = rc3_shot_spec.build(doc(), "SH2", face_hidden={"P1"})
    assert spec["visibleCast"][0]["outfit"] == {"source": "sheet"} and spec["visibleCast"][0]["faceHidden"] is True
    changed = rc3_shot_spec.build(doc(g), "SH2")
    assert changed["visibleCast"][0]["outfit"] == {"source": "event", "label": "pyjamas"}
    assert "faceHidden" not in changed["visibleCast"][0]


def test_the_check_asks_that_a_hidden_face_stays_hidden():
    items = qa.keyframe_checklist(doc(), "SH1", face_hidden={"P1"})
    hidden = [i for i in items if "face hidden" in i["question"]]
    assert [(i["kind"], i["severity"], i["expect"]) for i in hidden] == [("identity", "soft", "yes")]
    assert not [i for i in qa.keyframe_checklist(doc(), "SH1") if "face hidden" in i["question"]]


def test_an_outfit_state_has_its_own_edit_and_text():
    state = rc3_state_refs._state("CHAR:P1", [{"attribute": "outfit", "value": "pyjamas"}])
    assert state["stateText"] == "wearing pyjamas" and state["outfit"] is True
    prompt = rc3_state_refs.edit_prompt(rc3_state_refs.OUTFIT, state["stateText"])
    assert "wearing pyjamas" in prompt and "Change only the clothes" in prompt
    assert "outfit" not in rc3_state_refs._state("CHAR:P1", [{"attribute": "condition", "value": "wet"}])
    character = {"kind": "character", "entity_ref": "P1"}
    fact = {"attribute": "outfit", "ids": ["P1"]}
    assert not rc3_state_refs._matches(character, fact) and rc3_state_refs._matches(character, fact, outfits=True)


def test_identity_assets_are_in_rc3_v2_only():
    assert rc3_profiles.PROFILES["rc3.v2"]["rc3_identity_assets_enabled"] is True
    assert "rc3_identity_assets_enabled" not in rc3_profiles.PROFILES["rc3.v1"]


# --- the keyframe handler -------------------------------------------------------------------------

@pytest.fixture
def identity_on(env, monkeypatch):  # noqa: F811
    env.runs.direction.update(doc())
    monkeypatch.setattr(frame_handler.settings, "rc3_identity_assets_enabled", True)
    monkeypatch.setattr(frame_handler.settings, "rc3_scene_graph_enabled", True)
    env.records = {}

    async def records(project_id):
        return env.records

    async def style(project_id):
        return {"version": 2, "styleKeyword": "cel", "styleRules": "flat fills", "anchors": ["https://cdn/style.png"]}

    async def cut(runs, job, project_id, name, image_ref, image=None, *, cut_now=True, force=False):
        return crops()

    env.runs.list_identity_records = records
    env.runs.get_style_profile = style
    monkeypatch.setattr(assets, "crops_for", cut)
    return env


def env_download(state):
    async def download(url):
        state.downloads.append(url)
        return page()
    return download


@pytest.mark.asyncio
async def test_a_keyframe_gets_crops_the_style_anchor_and_a_record(identity_on, monkeypatch):
    from app.services import s3

    monkeypatch.setattr(s3, "download_image", env_download(identity_on))
    await frame_handler.process_rc3_frame("frame-1")
    request = identity_on.provider.requests[-1][0]
    assert "https://cdn/face.png" in identity_on.downloads and "https://cdn/body.png" in identity_on.downloads
    assert len(request.anchor_images) == 1
    frame = identity_on.runs.frame
    assert frame["identityRefs"]["P1"]["crops"] == ["face", "body"] and frame["legacyReference"] is False
    assert frame["styleProfile"]["anchor"] == "https://cdn/style.png"
    assert [r.get("crop") for r in frame["references"] if r["assetId"] == "CHAR:P1"] == ["face", "body"]


@pytest.mark.asyncio
async def test_a_hidden_face_leads_the_keyframe_prompt(identity_on, monkeypatch):
    from app.services import s3

    monkeypatch.setattr(s3, "download_image", env_download(identity_on))
    identity_on.records = {"P1": {"constraints": [{"kind": "face_hidden"}]}}
    await frame_handler.process_rc3_frame("frame-1")
    request = identity_on.provider.requests[-1][0]
    assert request.prompt.startswith("SOURCE CONSTRAINTS (these win over every reference image):\nMira's face is never shown")
    assert identity_on.runs.frame["identityRefs"]["P1"]["crops"] == ["torso"]
