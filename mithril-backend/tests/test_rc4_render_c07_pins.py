"""C-07 (S3-407A): keyframes and clips pin the views, crops, sheets and Step 3 record versions they used; a clip
detects and reports what changed since its keyframe was drawn, and never redraws or changes its request.

The package is the real one (A-19, ``rc3_step3_package``), built through its entry point from the Step 3 store of the
A-19 tests (QA-S1 episode 1, records made and approved through the store). Off-identity against the base is
``tests/test_rc4_render_c07_pins_off.py``. Offline and $0.
"""

from __future__ import annotations

import ast
import asyncio
import concurrent.futures
import copy
import hashlib
import json
from pathlib import Path

import pytest

from app.core import rc3_identity
from app.core import rc3_step3_package as K
from app.core import rc4_render_pins as P
from app.services import rc4_render_pins as svc

APP = Path(__file__).resolve().parents[1] / "app"
FROZEN = "IvPqLgt2BOLTYtxQHMAu"
TEXT = "하윤이 교복을 입고 학교에 갔다.\n\n하윤은 비옷을 입었다."

# --- a package, as K-3 shapes it ------------------------------------------------------------------------------------

PACKAGE = {
    "schema": K.SCHEMA, "digest": "pkg-1",
    "lookup": {"C_HAYUN": {"recordKey": "chr_h", "stateKey": "st_teen", "approved": True},
               "C_MIRA": {"recordKey": "chr_m", "stateKey": "st_mid", "approved": False},
               "I_NECK": {"recordKey": "itm_n", "stateKey": None, "approved": True}},
    "pins": {"records": {"chr_h": {"version": 2, "digest": "dh"}, "itm_n": {"version": 1, "digest": "dn"}},
             "sheets": {"chr_h": {"st_teen": {"cardId": "d1"}}, "itm_n": {"record": {"cardId": "d9"}}},
             "rooms": None},
}
SHEET = "https://cdn/h.png"
REFS = [
    {"assetId": "CHAR:C_HAYUN", "role": "sheet", "name": "Hayun's face", "imageRef": " https://cdn/h-face.png?t=5 ",
     "crop": "face", "sheetImageRef": SHEET},
    {"assetId": "CHAR:C_HAYUN", "role": "sheet", "name": "Hayun", "imageRef": "https://cdn/h-body.png", "crop": "body",
     "sheetImageRef": SHEET},
    {"assetId": "ITEM:I_NECK", "role": "sheet", "name": "necklace", "imageRef": "https://cdn/n.png"},
    {"assetId": "BG:L1", "role": "background", "name": "Alley", "imageRef": "https://cdn/a-door.png",
     "view": "view:doorway"},
    {"assetId": "ABILITY:fire", "role": "effect", "name": "fire", "imageRef": "https://cdn/fx.png"},
    {"assetId": "CHAR:C_MIRA", "role": "sheet", "name": "Mira", "imageRef": ""},
]
SOURCES = {"CHAR:C_HAYUN": {"sheetType": "prop", "docId": "d1", "imageRef": SHEET},
           "ITEM:I_NECK": {"sheetType": "prop", "docId": "d8", "imageRef": "https://cdn/n.png"},
           "BG:L1": {"sheetType": "background", "docId": "b1", "imageRef": "https://cdn/a.png"}}
PROPS = [{"id": "d1", "name": "C_HAYUN", "designSheetImageRef": SHEET},
         {"id": "d8", "name": "I_NECK", "designSheetImageRef": "https://cdn/n.png"}]
BACKGROUNDS = [{"id": "b1", "angles": [{"angle": "front", "imageRef": "https://cdn/a.png"},
                                       {"angle": "view:doorway", "rc3View": True, "imageRef": "https://cdn/a-door.png"},
                                       {"angle": "view:left-wall", "rc3View": True, "imageRef": "https://cdn/a-left.png"}]}]


def crop_doc(sheet=SHEET, **crops):
    return {"key": rc3_identity.crop_key(sheet), "status": "ok",
            "crops": {"face": "https://cdn/h-face.png", "body": "https://cdn/h-body.png", **crops}}


def pinned():
    return P.pins_of(PACKAGE, entities=P.entities_of(REFS, ["C_MIRA"]), references=REFS, sources=SOURCES)


def now(pins=None, package=PACKAGE, props=PROPS, backgrounds=BACKGROUNDS, state_sheets=(), crop=None):
    pins = pins or pinned()
    docs = {rc3_identity.crop_key(SHEET): crop_doc() if crop is None else crop}
    return P.now_of(pins, package, props=props, backgrounds=backgrounds, state_sheets=list(state_sheets),
                    crop_docs=docs)


# --- what is pinned --------------------------------------------------------------------------------------------------


def test_the_entities_are_those_of_the_pictures_and_the_cast_once_each():
    assert P.entity_of("CHAR:C_HAYUN") == "C_HAYUN" and P.entity_of("ITEM:I") == "I" and P.entity_of("BG:L1") == "L1"
    assert [P.entity_of(x) for x in ("CHAR:", "ABILITY:fire", None, 3, "C_HAYUN")] == [None] * 5
    assert P.entities_of(REFS, ["C_MIRA", "C_HAYUN", "", None]) == ["C_HAYUN", "C_MIRA", "I_NECK", "L1"]
    assert P.entities_of(None) == [] and P.entities_of(["x", {"assetId": 1}], None) == []


def test_each_entity_is_pinned_with_its_record_version_digest_and_sheet_card():
    records = {r["id"]: r for r in pinned()["records"]}
    assert records["C_HAYUN"] == {"id": "C_HAYUN", "recordKey": "chr_h", "stateKey": "st_teen", "approved": True,
                                  "version": 2, "digest": "dh", "cardId": "d1"}
    assert records["I_NECK"] == {"id": "I_NECK", "recordKey": "itm_n", "stateKey": None, "approved": True,
                                 "version": 1, "digest": "dn", "cardId": "d9"}
    # Not approved: the record that stands for it, nothing of a version.
    assert records["C_MIRA"] == {"id": "C_MIRA", "recordKey": "chr_m", "stateKey": "st_mid", "approved": False,
                                 "version": None, "digest": None, "cardId": None}
    # No record at all (rooms are not in the package yet).
    assert records["L1"] == {"id": "L1", "recordKey": None, "stateKey": None, "approved": False, "version": None,
                             "digest": None, "cardId": None}
    assert list(records) == ["C_HAYUN", "C_MIRA", "I_NECK", "L1"]
    assert pinned()["package"] == {"schema": K.SCHEMA, "digest": "pkg-1"}


def test_an_approved_lookup_with_no_pinned_version_or_card_pins_none():
    package = {**PACKAGE, "pins": {"records": {}, "sheets": {"chr_h": {}}}}
    [hayun] = P.records_of(package, ["C_HAYUN"])
    assert hayun["approved"] is True and hayun["version"] is hayun["digest"] is hayun["cardId"] is None
    assert P.records_of({}, ["X"])[0]["recordKey"] is None
    truthy = {**PACKAGE, "lookup": {"C_HAYUN": {**PACKAGE["lookup"]["C_HAYUN"], "approved": 1}}}
    assert P.records_of(truthy, ["C_HAYUN"])[0]["approved"] is False  # only True is approved


def test_views_crops_and_sheets_are_the_pictures_sent_with_their_sheet_documents():
    found = pinned()
    assert found["views"] == [{"assetId": "BG:L1", "sheetType": "background", "docId": "b1", "sheetState": None,
                               "recordKey": None, "approved": False, "image": "https://cdn/a-door.png",
                               "view": "view:doorway"}]
    face, body = found["crops"]
    # Addresses as the sheet pin compares them: trimmed, the cache-busting ?t= dropped.
    assert face == {"assetId": "CHAR:C_HAYUN", "sheetType": "prop", "docId": "d1", "sheetState": None,
                    "recordKey": "chr_h", "approved": True, "image": "https://cdn/h-face.png", "crop": "face",
                    "sheetImage": SHEET, "cropKey": rc3_identity.crop_key(SHEET)}
    assert body["crop"] == "body" and body["image"] == "https://cdn/h-body.png"
    # The necklace's picture is not from the card its approved record pins (d8, not d9): not the approved one.
    assert found["sheets"] == [{"assetId": "ITEM:I_NECK", "sheetType": "prop", "docId": "d8", "sheetState": None,
                                "recordKey": "itm_n", "approved": False, "image": "https://cdn/n.png"}]


def test_what_is_no_picture_of_a_record_is_not_pinned():
    refs = [{"assetId": "CHAR:A", "role": "continuity", "imageRef": "https://x"}, "x", None,
            {"assetId": "CHAR:A", "imageRef": "https://cdn/a.png"},  # no role: a sheet
            {"assetId": "BG:B", "role": "sheet", "imageRef": "https://cdn/b.png", "stateKey": "night"},  # a place: view
            {"assetId": "CHAR:C", "role": "sheet", "imageRef": "https://cdn/c.png", "crop": "face"}]  # no sheet named
    found = P.pins_of({}, entities=[], references=refs, sources={"CHAR:A": "not a map"})
    assert [s["assetId"] for s in found["sheets"]] == ["CHAR:A"] and found["sheets"][0]["docId"] is None
    assert found["views"][0]["view"] is None and found["views"][0]["sheetState"] == "night"
    assert found["crops"][0]["cropKey"] is None and found["crops"][0]["sheetImage"] == ""
    assert found["records"] == [] and found["package"] == {"schema": None, "digest": None}
    # A W4 state sheet is named on the source for a keyframe, on the reference for a clip.
    state = P.pins_of({}, entities=[], references=[REFS[2]], sources={"ITEM:I_NECK": {"stateKey": "broken"}})
    assert state["sheets"][0]["sheetState"] == "broken"


def test_the_record_writes_every_key_and_a_refusal_pins_nothing():
    found = pinned()
    full = P.record(found, image_key="k1", job_id="j1")
    assert list(full) == list(P.RECORD_KEYS) and full["schema"] == P.SCHEMA == "rc4.render_pins.v1"
    assert (full["imageKey"], full["jobId"], full["refused"], full["keyframe"]) == ("k1", "j1", None, None)
    assert all(full[k] == found[k] for k in ("package", "records", "views", "crops", "sheets"))
    refused = P.record(found, job_id="j1", refused="OFF")
    assert list(refused) == list(P.RECORD_KEYS)
    assert refused["package"] is None and refused["records"] == refused["views"] == refused["crops"] == [] == \
        refused["sheets"] and refused["refused"] == "OFF"
    assert P.record(keyframe={"x": 1})["keyframe"] == {"x": 1} and P.record()["records"] == []


def test_a_frame_s_pins_are_checked_only_for_the_picture_it_holds_now():
    good = P.record(pinned(), image_key="k1")
    assert P.unchecked(good, "k1") is None
    assert P.unchecked(None, "k1") == P.unchecked({"schema": "other"}, "k1") == P.NO_PINS
    assert P.unchecked(P.record(refused="OFF", image_key="k1"), "k1") == P.PINS_REFUSED
    assert P.unchecked(good, "k2") == P.unchecked(good, None) == P.unchecked(P.record(pinned()), None) == P.OTHER_DRAW


# --- what changed ----------------------------------------------------------------------------------------------------


def test_nothing_changed_reads_as_no_change():
    assert P.changes(pinned(), now()) == []
    # A cache-busting ?t= or spaces are no change; a picture added since is not this draw's.
    backgrounds = copy.deepcopy(BACKGROUNDS)
    backgrounds[0]["angles"][1]["imageRef"] = " https://cdn/a-door.png?t=99"
    backgrounds[0]["angles"].append({"angle": "view:new", "imageRef": "https://cdn/new.png"})
    assert P.changes(pinned(), now(backgrounds=backgrounds)) == []


def test_a_changed_or_gone_view_is_detected():
    backgrounds = copy.deepcopy(BACKGROUNDS)
    backgrounds[0]["angles"][1]["imageRef"] = "https://cdn/a-door-v2.png"
    assert P.changes(pinned(), now(backgrounds=backgrounds)) == [
        {"kind": P.VIEW_CHANGED, "assetId": "BG:L1", "view": "view:doorway"}]
    backgrounds[0]["angles"].pop(1)
    assert P.changes(pinned(), now(backgrounds=backgrounds)) == [
        {"kind": P.VIEW_GONE, "assetId": "BG:L1", "view": "view:doorway"}]
    assert P.changes(pinned(), now(backgrounds=[])) == [
        {"kind": P.VIEW_GONE, "assetId": "BG:L1", "view": "view:doorway"}]


def test_a_view_is_found_by_its_name_with_or_without_the_view_prefix_and_with_none_by_the_master():
    assert P.view_image(BACKGROUNDS[0], "left-wall", "") == "https://cdn/a-left.png"  # a place plate's name
    assert P.view_image(BACKGROUNDS[0], "view:doorway", "") == "https://cdn/a-door.png"  # a zone view's name
    assert P.view_image(BACKGROUNDS[0], "front", "") == "https://cdn/a.png"
    assert P.view_image(BACKGROUNDS[0], None, " https://cdn/a.png?t=1") == "https://cdn/a.png"
    assert P.view_image(BACKGROUNDS[0], "attic", "x") == "" and P.view_image(None, "front", "x") == ""
    assert P.view_image({"angles": "x"}, "front", "") == "" and P.view_image({"angles": ["x"]}, "front", "") == ""
    # A background picture sent with no view name is the direction's: the first angle with a picture, read now.
    refs = [{"assetId": "BG:L1", "role": "background", "imageRef": "https://cdn/a.png"}]
    pins = P.pins_of({}, entities=[], references=refs, sources=SOURCES)
    redrawn = [{"id": "b1", "angles": [{"angle": "front", "imageRef": " "}, {"angle": "x", "imageRef": "https://cdn/b.png"}]}]
    assert P.changes(pins, now(pins, backgrounds=BACKGROUNDS)) == []
    assert P.changes(pins, now(pins, backgrounds=redrawn)) == [{"kind": P.VIEW_CHANGED, "assetId": "BG:L1", "view": None}]


def test_a_changed_or_gone_crop_is_detected():
    assert P.changes(pinned(), now(crop=crop_doc(face="https://cdn/h-face-v2.png"))) == [
        {"kind": P.CROP_CHANGED, "assetId": "CHAR:C_HAYUN", "crop": "face"}]
    gone = P.changes(pinned(), now(crop={**crop_doc(), "status": rc3_identity.REJECTED}))
    assert gone == [{"kind": P.CROP_GONE, "assetId": "CHAR:C_HAYUN", "crop": c} for c in ("face", "body")]
    assert P.changes(pinned(), now(crop={})) == gone  # the crop cache entry was deleted


def test_a_redrawn_sheet_changes_its_crops_and_whole_sheets_are_checked_too():
    props = [{"id": "d1", "designSheetImageRef": "https://cdn/h-v2.png"},
             {"id": "d8", "designSheetImageRef": "https://cdn/n-v2.png"}]
    assert P.changes(pinned(), now(props=props)) == [
        {"kind": P.CROP_SHEET_CHANGED, "assetId": "CHAR:C_HAYUN", "crop": "face"},
        {"kind": P.CROP_SHEET_CHANGED, "assetId": "CHAR:C_HAYUN", "crop": "body"},
        {"kind": P.SHEET_CHANGED, "assetId": "ITEM:I_NECK"}]
    assert P.changes(pinned(), now(props=[PROPS[0], {"id": "d8", "designSheetImageRef": " "}])) == [
        {"kind": P.SHEET_GONE, "assetId": "ITEM:I_NECK"}]
    assert P.changes(pinned(), now(props=[PROPS[0]])) == [{"kind": P.SHEET_GONE, "assetId": "ITEM:I_NECK"}]


def test_a_state_sheet_is_read_while_it_is_still_drawn_from_its_sheet():
    refs = [{"assetId": "CHAR:C_HAYUN", "role": "sheet", "imageRef": "https://cdn/h-wet.png", "stateKey": "wet"}]
    pins = P.pins_of({}, entities=[], references=refs, sources=SOURCES)
    wet = {"assetId": "CHAR:C_HAYUN", "stateKey": "wet", "status": "approved", "imageRef": "https://cdn/h-wet.png",
           "baseImageRef": SHEET}
    assert P.changes(pins, now(pins, state_sheets=[wet])) == []
    redrawn = {**wet, "imageRef": "https://cdn/h-wet-v2.png"}
    assert P.changes(pins, now(pins, state_sheets=[redrawn])) == [{"kind": P.SHEET_CHANGED, "assetId": "CHAR:C_HAYUN"}]
    # Its sheet redrawn under it, or the state sheet no longer approved: the sheet itself would be sent.
    for sheets in ([{**wet, "baseImageRef": "https://cdn/h-old.png"}], [{**wet, "status": "draft"}],
                   [{**wet, "stateKey": "dry"}], [{**wet, "assetId": "CHAR:X"}], [{**wet, "imageRef": ""}], ["x"], []):
        assert P.changes(pins, now(pins, state_sheets=sheets)) == [
            {"kind": P.SHEET_CHANGED, "assetId": "CHAR:C_HAYUN"}], sheets


def test_a_background_sent_as_a_state_sheet_is_read_as_that_state_sheet():
    refs = [{"assetId": "BG:L1", "role": "background", "imageRef": "https://cdn/a-night.png"}]
    pins = P.pins_of({}, entities=[], references=refs, sources={"BG:L1": {**SOURCES["BG:L1"], "stateKey": "night"}})
    night = {"assetId": "BG:L1", "stateKey": "night", "status": "approved", "imageRef": "https://cdn/a-night.png",
             "baseImageRef": "https://cdn/a.png"}
    assert pins["views"][0]["sheetState"] == "night"
    assert P.changes(pins, now(pins, state_sheets=[night])) == []
    assert P.changes(pins, now(pins, state_sheets=[{**night, "imageRef": "https://cdn/a-night-v2.png"}])) == [
        {"kind": P.VIEW_CHANGED, "assetId": "BG:L1", "view": None}]
    # The master redrawn under it: the state sheet no longer applies, the master would be sent.
    redrawn = [{"id": "b1", "angles": [{"angle": "front", "imageRef": "https://cdn/a-v2.png"}]}]
    assert P.changes(pins, now(pins, backgrounds=redrawn, state_sheets=[night])) == [
        {"kind": P.VIEW_CHANGED, "assetId": "BG:L1", "view": None}]


def test_a_record_s_new_version_relink_or_lost_approval_is_detected():
    def with_lookup(script_id, **item):
        return {**PACKAGE, "lookup": {**PACKAGE["lookup"], script_id: {**PACKAGE["lookup"][script_id], **item}}}

    newer = {**PACKAGE, "pins": {**PACKAGE["pins"], "records": {**PACKAGE["pins"]["records"],
                                                                 "chr_h": {"version": 3, "digest": "dh3"}}}}
    assert P.changes(pinned(), now(package=newer)) == [{"kind": P.RECORD_CHANGED, "id": "C_HAYUN", "recordKey": "chr_h"}]
    same_version = {**PACKAGE, "pins": {**PACKAGE["pins"], "records": {**PACKAGE["pins"]["records"],
                                                                        "chr_h": {"version": 2, "digest": "other"}}}}
    assert P.changes(pinned(), now(package=same_version))[0]["kind"] == P.RECORD_CHANGED
    assert P.changes(pinned(), now(package=with_lookup("C_HAYUN", approved=False))) == [
        {"kind": P.RECORD_NOT_APPROVED, "id": "C_HAYUN", "recordKey": "chr_h"}]
    assert P.changes(pinned(), now(package=with_lookup("C_HAYUN", stateKey="st_adult"))) == [
        {"kind": P.RECORD_CHANGED, "id": "C_HAYUN", "recordKey": "chr_h"}]
    # Mira was not approved and now is: a change too (another version would now be used).
    newly = {**with_lookup("C_MIRA", approved=True),
             "pins": {**PACKAGE["pins"], "records": {**PACKAGE["pins"]["records"], "chr_m": {"version": 1, "digest": "dm"}}}}
    assert P.changes(pinned(), now(package=newly)) == [{"kind": P.RECORD_CHANGED, "id": "C_MIRA", "recordKey": "chr_m"}]
    # A place linked to a record since.
    linked = {**PACKAGE, "lookup": {**PACKAGE["lookup"], "L1": {"recordKey": "plc_1", "stateKey": None, "approved": False}}}
    assert P.changes(pinned(), now(package=linked)) == [{"kind": P.RECORD_CHANGED, "id": "L1", "recordKey": None}]
    gone = {**PACKAGE, "lookup": {k: v for k, v in PACKAGE["lookup"].items() if k != "I_NECK"}}
    assert P.changes(pinned(), now(package=gone)) == [{"kind": P.RECORD_NOT_APPROVED, "id": "I_NECK",
                                                       "recordKey": "itm_n"}]
    card = {**PACKAGE, "pins": {**PACKAGE["pins"], "sheets": {**PACKAGE["pins"]["sheets"], "itm_n": {"record": {"cardId": "d8"}}}}}
    assert P.changes(pinned(), now(package=card)) == [{"kind": P.RECORD_CHANGED, "id": "I_NECK", "recordKey": "itm_n"}]


def test_every_kind_of_change_is_reported_in_one_fixed_order():
    props = [{"id": "d1", "designSheetImageRef": "https://cdn/h-v2.png"}, {"id": "d8", "designSheetImageRef": "x"}]
    newer = {**PACKAGE, "pins": {**PACKAGE["pins"], "records": {"chr_h": {"version": 3, "digest": "d3"},
                                                                 "itm_n": PACKAGE["pins"]["records"]["itm_n"]}}}
    kinds = [c["kind"] for c in P.changes(pinned(), now(package=newer, props=props, backgrounds=[]))]
    assert kinds == [P.RECORD_CHANGED, P.VIEW_GONE, P.CROP_SHEET_CHANGED, P.CROP_SHEET_CHANGED, P.SHEET_CHANGED]
    assert P.changes({}, {}) == [] and P.changes(pinned(), {}) != []


def test_the_sheet_image_is_the_one_a_direction_takes():
    from app.core import rc3_direction

    docs = [("prop", {"designSheetImageRef": " https://cdn/p.png "}), ("prop", {"designSheetImageRef": 3}), ("prop", {}),
            ("background", {"angles": [{"imageRef": " "}, "x", {"imageRef": "https://cdn/b.png"}]}),
            ("background", {"angles": []}), ("background", {"angles": "x"}), ("background", {})]
    for sheet_type, doc in docs:
        if not (sheet_type == "prop" and not isinstance(doc.get("designSheetImageRef", ""), str)) and doc.get("angles") != "x":
            assert P.sheet_image(sheet_type, doc) == rc3_direction._sheet_image(sheet_type, doc), doc
    assert P.sheet_image("prop", {"designSheetImageRef": 3}) == "" and P.sheet_image("background", {"angles": "x"}) == ""
    assert P.sheet_image("prop", None) == ""


# --- the reads: the package's gate first, its entry point only -------------------------------------------------------


class Runs:
    """The run service as the pins read it; every call is logged by name."""

    def __init__(self, run=None, props=PROPS, backgrounds=BACKGROUNDS, state_sheets=(), crops=None):
        self.calls: list[str] = []
        self.run = {"script": {"scenes": []}, "source": {"s3Key": "texts/run-1.txt"}} if run is None else run
        self.props, self.backgrounds, self.state_sheets = props, backgrounds, list(state_sheets)
        self.crops = {rc3_identity.crop_key(SHEET): crop_doc()} if crops is None else crops

    async def get_run(self, *ids):
        self.calls.append("get_run")
        return self.run

    async def list_character_props(self, project_id):
        self.calls.append("list_character_props")
        return self.props

    async def list_object_props(self, project_id):
        self.calls.append("list_object_props")
        return []

    async def list_backgrounds(self, project_id):
        self.calls.append("list_backgrounds")
        return self.backgrounds

    async def list_state_sheets(self, project_id):
        self.calls.append("list_state_sheets")
        return self.state_sheets

    async def get_identity_crop(self, project_id, key):
        self.calls.append("get_identity_crop")
        return self.crops.get(key)


_EPISODE: list = []


def shared_episode():
    """One QA-S1 episode with 하윤 approved, made once (its store runs its own event loop, so in a thread)."""
    if not _EPISODE:
        from tests.test_rc3_step3_package import Episode, design

        def make():
            e = Episode()
            e.change("C_HAYUN", design("shared.build", "큰 키"))
            e.approve("C_HAYUN")
            return e

        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            _EPISODE.append(pool.submit(make).result())
    return _EPISODE[0]


class StoreAt:
    """The episode's store read for any project root (the handlers' fixtures use their own project ID)."""

    def __init__(self, store, seen, broken=False):
        self.store, self.seen, self.broken = store, seen, broken

    async def read_for_package(self, root):
        self.seen.setdefault("roots", []).append(root)
        if self.broken:
            raise RuntimeError("the store is down")
        from tests.test_rc3_step3_store_plan import PROJECT

        return await self.store.read_for_package(PROJECT)


def open_gate(monkeypatch, settings, seen, *, runs=None, broken=False, project="proj-1", store=None):
    """The Step 3 gate open for ``project``, the run's text readable, the package built from ``store`` (the shared
    episode's by default). ``seen["built"]`` logs each entry-point call's keyword names, ``seen["texts"]`` each text
    read."""
    monkeypatch.setattr(settings, "rc3_step3_foundation_enabled", True)
    monkeypatch.setattr(settings, "rc3_step3_records_enabled", True)
    monkeypatch.setattr(settings, "rc3_step3_records_projects_csv", project)
    if runs is not None:
        runs.run = {"script": {"scenes": []}, **(runs.run or {}), "source": {"s3Key": "texts/run-1.txt"}}
    real = K.build_for_episode

    async def build_for_episode(*args, **kwargs):
        seen["built"].append(sorted(kwargs))
        return await real(*args, **kwargs)

    async def download(key):
        seen["texts"].append(key)
        return TEXT

    monkeypatch.setattr(K, "build_for_episode", build_for_episode)
    monkeypatch.setattr(svc, "download_text_object", download)
    chosen = store if store is not None else shared_episode().store
    monkeypatch.setattr(svc, "_store", lambda: StoreAt(chosen, seen, broken))
    return seen


@pytest.fixture
def gate(monkeypatch):
    from app.config import get_settings

    seen = {"built": [], "texts": []}
    open_gate(monkeypatch, get_settings(), seen, project="p1")
    return seen


@pytest.mark.asyncio
@pytest.mark.parametrize("foundation,records_on,projects", [
    (False, True, "p1"), (True, False, "p1"), (True, True, ""), (True, True, "p2"), (True, True, f"p1,{FROZEN}")])
async def test_the_gate_refuses_before_anything_is_read(monkeypatch, gate, foundation, records_on, projects):
    from app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "rc3_step3_foundation_enabled", foundation)
    monkeypatch.setattr(settings, "rc3_step3_records_enabled", records_on)
    monkeypatch.setattr(settings, "rc3_step3_records_projects_csv", projects)
    runs = Runs()
    project = FROZEN if projects.endswith(FROZEN) else "p1"
    built, refused = await svc.package_for(runs, project, "run-1")
    assert built is None and refused == (K.OFF if not (foundation and records_on) else K.NOT_OPTED_IN)
    assert runs.calls == [] and gate == {"built": [], "texts": []}  # not the run, not its text, not the store


@pytest.mark.asyncio
async def test_the_package_is_built_through_its_entry_point_with_the_server_settings(gate):
    runs = Runs(run={"script": {"scenes": [{"scene_id": "S1", "source_refs": ["P0001"],
                                            "beats": [{"actor_refs": ["C_HAYUN"], "source_refs": []}]}]},
                     "source": {"s3Key": "texts/run-1.txt"}, "paragraphSplit": "blank"})
    built, refused = await svc.package_for(runs, "p1", "run-1")
    assert refused is None and built["schema"] == K.SCHEMA and built["lookup"]["C_HAYUN"]["approved"] is True
    assert gate["built"] == [["paragraphs", "script"]]  # no settings of its own (RR1-I2)
    assert gate["texts"] == ["texts/run-1.txt"] and gate["roots"] == ["projects/p1"] and runs.calls == ["get_run"]
    assert built["scenes"]["S1"]["cited"] == ["P0001"]
    assert not [m for m in built["notApproved"] if m["reason"] == K.MOMENT_NOT_FOUND]  # the run's own paragraphs


@pytest.mark.asyncio
@pytest.mark.parametrize("case,code", [
    ("no_source", P.SOURCE_UNAVAILABLE), ("text_fails", P.SOURCE_UNAVAILABLE), ("run_fails", P.SOURCE_UNAVAILABLE),
    ("no_run", P.SOURCE_UNAVAILABLE), ("bad_script", K.SCRIPT), ("store_fails", P.READ_FAILED)])
async def test_every_failure_to_read_is_a_refusal_never_a_raise(monkeypatch, gate, case, code):
    runs = Runs()
    if case == "no_source":
        runs.run = {"script": {"scenes": []}}
    if case == "no_run":
        runs.run = None
    if case == "run_fails":
        async def broken(*ids):
            raise RuntimeError("down")
        runs.get_run = broken
    if case == "text_fails":
        async def download(key):
            raise RuntimeError("S3 down")
        monkeypatch.setattr(svc, "download_text_object", download)
    if case == "bad_script":
        runs.run = {"script": "not a script", "source": {"s3Key": "k"}}
    if case == "store_fails":
        monkeypatch.setattr(svc, "_store", lambda: StoreAt(None, gate, broken=True))
    assert await svc.package_for(runs, "p1", "run-1") == (None, code)
    assert gate["built"] == ([] if code == P.SOURCE_UNAVAILABLE else [["paragraphs", "script"]])


def test_the_service_reads_the_package_only_through_its_entry_points_and_passes_no_settings():
    source = (APP / "services" / "rc4_render_pins.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} | {
        n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    assert "read_for_package" not in names  # A19-D7 / RR1-I1: never the store's read
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr in ("build_for_episode", "records_changed_since", "build")]
    assert [c.func.attr for c in calls] == ["build_for_episode"]
    assert sorted(k.arg for k in calls[0].keywords) == ["paragraphs", "script"]  # RR1-I2
    # The gate the service asks first is the package's own shared rule, not a copy of it.
    assert "access.enabled(settings)" in source and "access.opted_in(project_id, settings)" in source
    assert "FROZEN" not in source and "rc3_step3_records_projects" not in source


def test_the_store_the_service_makes_is_the_server_s(monkeypatch):
    from app.services import firestore
    from app.services import rc3_step3_store as S

    client = object()
    monkeypatch.setattr(firestore, "get_db", lambda: client)
    store = svc._store()
    assert isinstance(store, S.Rc3Step3Store) and store._client is client


# --- the handlers' helpers -------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_keyframe_pins_never_raise(monkeypatch, gate):
    runs = Runs()
    found = await svc.keyframe_pins(runs, "p1", "run-1", {}, "SH1", REFS, SOURCES, job_id="j1")
    assert found["refused"] is None and found["imageKey"] is None and found["jobId"] == "j1"
    assert {r["id"]: r["approved"] for r in found["records"]}["C_HAYUN"] is True
    assert svc.for_draw(found, "k1") == {**found, "imageKey": "k1"}

    def boom(*args, **kwargs):
        raise ValueError("bad")
    monkeypatch.setattr(P, "pins_of", boom)
    assert (await svc.keyframe_pins(runs, "p1", "run-1", {}, "SH1", REFS, SOURCES, job_id="j1"))["refused"] == \
        P.BUILD_FAILED
    assert (await svc.clip_pins(runs, "p1", "run-1", {}, "SH1", {}, REFS, SOURCES, job_id="j1"))["refused"] == \
        P.BUILD_FAILED
    monkeypatch.setattr(svc.rc3_scene_graph, "names_for_shot", boom)  # a stamped graph that cannot be read
    assert (await svc.keyframe_pins(runs, "p1", "run-1", {}, "SH1", REFS, SOURCES, job_id="j1"))["refused"] == \
        P.BUILD_FAILED


@pytest.mark.asyncio
async def test_a_refused_package_pins_nothing_on_a_keyframe_or_a_clip(monkeypatch):
    runs = Runs()
    for made in (await svc.keyframe_pins(runs, "p1", "run-1", {}, "SH1", REFS, SOURCES, job_id="j1"),
                 await svc.clip_pins(runs, "p1", "run-1", {}, "SH1", {}, REFS, SOURCES, job_id="j1")):
        assert made == P.record(job_id="j1", refused=K.OFF)
    assert runs.calls == []


@pytest.mark.asyncio
async def test_a_clip_checks_its_keyframe_s_pins_against_the_documents_now(gate):
    runs = Runs()
    built, _ = await svc.package_for(runs, "p1", "run-1")
    frame = {"imageKey": "k1", "renderPins": svc.for_draw(P.record(P.pins_of(
        built, entities=P.entities_of(REFS), references=REFS, sources=SOURCES)), "k1")}
    runs.calls.clear()
    assert await svc.check(runs, "p1", frame, built) == {"imageKey": "k1", "checked": True, "reason": None, "changed": []}
    # One read of each list and of each crop cache entry; no state sheets when none was pinned.
    assert runs.calls == ["list_character_props", "list_object_props", "list_backgrounds", "get_identity_crop"]
    runs.backgrounds = [{"id": "b1", "angles": [{"angle": "view:doorway", "imageRef": "https://cdn/door-v2.png"}]}]
    runs.crops = {rc3_identity.crop_key(SHEET): crop_doc(body="https://cdn/h-body-v2.png")}
    assert (await svc.check(runs, "p1", frame, built))["changed"] == [
        {"kind": P.VIEW_CHANGED, "assetId": "BG:L1", "view": "view:doorway"},
        {"kind": P.CROP_CHANGED, "assetId": "CHAR:C_HAYUN", "crop": "body"}]


@pytest.mark.asyncio
async def test_a_check_that_cannot_read_or_has_no_pins_of_this_picture_says_so(gate):
    runs = Runs()
    built, _ = await svc.package_for(runs, "p1", "run-1")
    pins = P.record(P.pins_of(built, entities=[], references=REFS, sources=SOURCES), image_key="k1")
    assert await svc.check(runs, "p1", {"imageKey": "k2", "renderPins": pins}, built) == {
        "imageKey": "k2", "checked": False, "reason": P.OTHER_DRAW, "changed": []}
    assert (await svc.check(runs, "p1", {"imageKey": "k1"}, built))["reason"] == P.NO_PINS
    assert (await svc.check(runs, "p1", {"imageKey": "k1", "renderPins": {**pins, "refused": "OFF"}}, built))[
        "reason"] == P.PINS_REFUSED

    async def broken(project_id):
        raise RuntimeError("down")
    runs.list_backgrounds = broken
    assert await svc.check(runs, "p1", {"imageKey": "k1", "renderPins": pins}, built) == {
        "imageKey": "k1", "checked": False, "reason": P.READ_FAILED, "changed": []}


@pytest.mark.asyncio
async def test_state_sheets_are_read_only_when_one_was_pinned(gate):
    runs = Runs(state_sheets=[{"assetId": "CHAR:C_HAYUN", "stateKey": "wet", "status": "approved",
                               "imageRef": "https://cdn/h-wet.png", "baseImageRef": SHEET}])
    built, _ = await svc.package_for(runs, "p1", "run-1")
    refs = [{"assetId": "CHAR:C_HAYUN", "role": "sheet", "imageRef": "https://cdn/h-wet.png", "stateKey": "wet"}]
    frame = {"imageKey": "k1", "renderPins": P.record(P.pins_of(built, entities=[], references=refs, sources=SOURCES),
                                                     image_key="k1")}
    runs.calls.clear()
    assert (await svc.check(runs, "p1", frame, built))["changed"] == []
    assert "list_state_sheets" in runs.calls and "get_identity_crop" not in runs.calls
    # A background sent as a state sheet asks for them too.
    bg = [{"assetId": "BG:L1", "role": "background", "imageRef": "https://cdn/a-night.png"}]
    frame = {"imageKey": "k1", "renderPins": P.record(P.pins_of(built, entities=[], references=bg, sources={
        "BG:L1": {**SOURCES["BG:L1"], "stateKey": "night"}}), image_key="k1")}
    runs.calls.clear()
    assert (await svc.check(runs, "p1", frame, built))["changed"] == [
        {"kind": P.VIEW_CHANGED, "assetId": "BG:L1", "view": None}]  # no approved night sheet now: the master is sent
    assert "list_state_sheets" in runs.calls


# --- the handlers ----------------------------------------------------------------------------------------------------

HAYUN_SOURCES = {"CHAR:C_HAYUN": {"sheetType": "prop", "docId": "d1", "name": "C_HAYUN", "imageRef": SHEET},
                 "BG:L1": {"sheetType": "background", "docId": "b1", "name": "Alley", "imageRef": "https://cdn/a.png"}}


def _hash(value):
    from tests.test_rc4_render_off_baseline import _norm

    return hashlib.sha256(json.dumps(_norm(value), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def merge(doc, fields):
    """``set(fields, merge=True)`` as Firestore applies it: maps merged key by key, any other value replaced."""
    for key, value in fields.items():
        if isinstance(value, dict) and isinstance(doc.get(key), dict):
            merge(doc[key], value)
        else:
            doc[key] = copy.deepcopy(value)


def _keyframe_env(monkeypatch, *, pins_on=True, identity=True):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests import test_rc3_frame_handler as ft
    from tests.test_rc4_render_c07_pins_off import _common_runs

    state = ft.env.__wrapped__(monkeypatch)
    state.job.project_id = "p1"
    runs = state.runs
    runs.direction["assetSources"] = copy.deepcopy(HAYUN_SOURCES)
    runs.run = {**runs.run, "script": {"scenes": []}, "source": {"s3Key": "texts/run-1.txt"}}
    runs.storyboard["storyboard"]["frames"][0]["asset_ids"] = ["CHAR:C_HAYUN", "BG:L1"]
    runs.props, runs.backgrounds = copy.deepcopy(PROPS), copy.deepcopy(BACKGROUNDS)
    _common_runs(runs, state=False)

    async def get_identity_crop(project_id, key):
        return crop_doc() if key == rc3_identity.crop_key(SHEET) else None
    runs.get_identity_crop = get_identity_crop

    def upsert(project_id, run_id, direction_id, storyboard_id, shot_id, fields):
        runs.writes.append(fields)
        merge(runs.frame, fields)

    async def upsert_frame(*args):
        upsert(*args)
    runs.upsert_frame = upsert_frame
    monkeypatch.setattr(handler.settings, "rc3_identity_assets_enabled", identity)
    monkeypatch.setattr(handler.settings, "rc4_render_pins_enabled", pins_on)
    return state, handler


@pytest.mark.asyncio
async def test_a_keyframe_pins_what_it_was_sent_and_its_request_is_unchanged(monkeypatch, gate):
    off, handler = _keyframe_env(monkeypatch, pins_on=False)
    assert (await handler.process_rc3_frame("frame-1"))["status"] == "completed"
    state, handler = _keyframe_env(monkeypatch)
    assert (await handler.process_rc3_frame("frame-1"))["status"] == "completed"
    assert _hash([r.model_dump() for r, _ in state.provider.requests]) == \
        _hash([r.model_dump() for r, _ in off.provider.requests])
    frame = state.runs.frame
    pins = frame["renderPins"]
    assert list(pins) == list(P.RECORD_KEYS) and pins["imageKey"] == frame["imageKey"] and pins["jobId"] == "frame-1"
    assert pins["refused"] is None and pins["package"]["schema"] == K.SCHEMA
    hayun = {r["id"]: r for r in pins["records"]}["C_HAYUN"]
    assert hayun["approved"] is True and hayun["version"] == 1 and len(hayun["digest"]) == 64
    assert [(c["assetId"], c["crop"]) for c in pins["crops"]] == [("CHAR:C_HAYUN", "face"), ("CHAR:C_HAYUN", "body")]
    assert [(v["assetId"], v["image"]) for v in pins["views"]] == [("BG:L1", "https://cdn/a.png")]
    assert "renderPins" not in off.runs.frame and all("renderPins" not in w for w in off.runs.writes)
    # Pinned before the picture is paid for; written once, with the picture.
    assert [w for w in state.runs.writes if "renderPins" in w] == [w for w in state.runs.writes if "imageKey" in w]


@pytest.mark.asyncio
async def test_a_redraw_replaces_every_pin_even_through_a_merge_write(monkeypatch, gate):
    from app.config import get_settings

    state, handler = _keyframe_env(monkeypatch)
    await handler.process_rc3_frame("frame-1")
    first = copy.deepcopy(state.runs.frame["renderPins"])
    assert first["crops"] and first["records"]
    # The second draw's package is refused (the project left the opt-in list): every pin goes, none is kept.
    monkeypatch.setattr(get_settings(), "rc3_step3_records_projects_csv", "")
    state.job.id = "frame-2"
    await handler.process_rc3_frame("frame-2")
    second = state.runs.frame["renderPins"]
    assert second == {**P.record(job_id="frame-2", refused=K.NOT_OPTED_IN), "imageKey": state.runs.frame["imageKey"]}
    assert second["imageKey"] != first["imageKey"]


@pytest.mark.asyncio
async def test_a_keyframe_draw_survives_any_fault_in_the_pins(monkeypatch, gate):
    state, handler = _keyframe_env(monkeypatch)

    def bad(*args, **kwargs):
        raise ValueError("bad")
    monkeypatch.setattr(P, "entities_of", bad)
    assert (await handler.process_rc3_frame("frame-1"))["status"] == "completed"
    assert state.runs.frame["renderPins"]["refused"] == P.BUILD_FAILED


@pytest.mark.asyncio
async def test_with_the_switch_off_nothing_of_the_pins_is_asked(monkeypatch, gate):
    state, handler = _keyframe_env(monkeypatch, pins_on=False)

    async def asked(*args, **kwargs):
        raise AssertionError("asked with the switch off")
    for name in ("keyframe_pins", "clip_pins", "package_for", "check"):
        monkeypatch.setattr(svc, name, asked)
    assert (await handler.process_rc3_frame("frame-1"))["status"] == "completed"
    assert gate == {"built": [], "texts": []}


def _clip_env(monkeypatch, keyframe_pins):
    from app.workers.handlers import rc3_clip_generation as handler
    from tests import test_rc3_clip_handler as ct
    from tests.test_rc4_render_c07_pins_off import _common_runs

    state = ct.env.__wrapped__(monkeypatch)
    state.job.project_id = "p1"
    runs = state.runs
    runs.direction["assetSources"] = copy.deepcopy(HAYUN_SOURCES)
    runs.run = {**runs.run, "script": {"scenes": []}, "source": {"s3Key": "texts/run-1.txt"}}
    runs.props, runs.backgrounds = copy.deepcopy(PROPS), copy.deepcopy(BACKGROUNDS)
    _common_runs(runs, state=False)

    async def get_identity_crop(project_id, key):
        return crop_doc() if key == rc3_identity.crop_key(SHEET) else None
    runs.get_identity_crop = get_identity_crop
    runs.frames[0].update({"inputReferences": None, "renderPins": keyframe_pins})
    runs.plan = copy.deepcopy(runs.plan)  # the clip tests' PLAN is shared: never changed in place
    for plan_job in runs.plan["plan"]["jobs"]:
        plan_job["reference_ids"] = ["CHAR:C_HAYUN", "BG:L1"]
    monkeypatch.setattr(handler.settings, "rc3_identity_assets_enabled", True)
    monkeypatch.setattr(handler.settings, "rc4_render_pins_enabled", True)
    return state, handler, ct


async def _drawn_keyframe_pins(runs):
    built, _ = await svc.package_for(runs, "p1", "run-1")
    return svc.for_draw(P.record(P.pins_of(built, entities=P.entities_of(REFS), references=REFS, sources=SOURCES)),
                        "k-SH1")


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["none", "view", "crop", "sheet", "record"])
async def test_a_clip_detects_and_reports_what_changed_since_its_keyframe_and_sends_what_it_sends_today(
        monkeypatch, gate, change):
    keyframe = await _drawn_keyframe_pins(Runs())
    newer_store = None
    if change == "record":
        from tests.test_rc3_step3_package import Episode, design

        def newer():
            e = Episode()
            e.change("C_HAYUN", design("shared.build", "큰 키"))
            e.approve("C_HAYUN")
            e.change("C_HAYUN", design("shared.build", "아주 큰 키"))
            e.approve("C_HAYUN")
            return e
        newer_store = (await asyncio.to_thread(newer)).store

    def changed(runs):
        """The change, made after the keyframe was drawn (the same for the clip with the switch off)."""
        if change == "view":
            runs.backgrounds[0]["angles"][1]["imageRef"] = "https://cdn/a-door-v2.png"
        if change == "crop":
            async def get_identity_crop(project_id, key):
                return crop_doc(face="https://cdn/h-face-v2.png")
            runs.get_identity_crop = get_identity_crop
        if change == "sheet":
            runs.props[1]["designSheetImageRef"] = "https://cdn/n-v2.png"
        if newer_store is not None:
            monkeypatch.setattr(svc, "_store", lambda: StoreAt(newer_store, gate))

    state, handler, ct = _clip_env(monkeypatch, keyframe)
    runs = state.runs
    changed(runs)
    assert (await handler.process_rc3_clip("clip-SH1"))["status"] == "completed"
    clip = runs.clips["SH1"]
    pins = clip["renderPins"]
    assert list(pins) == list(P.RECORD_KEYS) and pins["refused"] is None and pins["jobId"] == "clip-SH1"
    assert pins["imageKey"] is None and pins["crops"]  # the clip's own pictures, as sent
    expected = {"none": [], "view": [{"kind": P.VIEW_CHANGED, "assetId": "BG:L1", "view": "view:doorway"}],
                "crop": [{"kind": P.CROP_CHANGED, "assetId": "CHAR:C_HAYUN", "crop": "face"}],
                "sheet": [{"kind": P.SHEET_CHANGED, "assetId": "ITEM:I_NECK"}],
                "record": [{"kind": P.RECORD_CHANGED, "id": "C_HAYUN",
                            "recordKey": shared_episode().key("C_HAYUN")}]}[change]
    assert pins["keyframe"] == {"imageKey": "k-SH1", "checked": True, "reason": None, "changed": expected}
    # Reported, never redrawn: the clip is sent exactly what it is sent with the switch off.
    monkeypatch.setattr(handler.settings, "rc4_render_pins_enabled", False)
    sent = [s.model_dump() for inst in ct.FakeSeedance.instances for s, _ in inst.submits]
    off_state, off_handler, off_ct = _clip_env(monkeypatch, keyframe)
    changed(off_state.runs)
    monkeypatch.setattr(off_handler.settings, "rc4_render_pins_enabled", False)
    await off_handler.process_rc3_clip("clip-SH1")
    assert _hash([s.model_dump() for inst in off_ct.FakeSeedance.instances for s, _ in inst.submits]) == _hash(sent)
    assert "renderPins" not in off_state.runs.clips["SH1"]


@pytest.mark.asyncio
async def test_a_clip_does_not_check_pins_of_another_draw(monkeypatch, gate):
    keyframe = {**await _drawn_keyframe_pins(Runs()), "imageKey": "k-older"}
    state, handler, _ = _clip_env(monkeypatch, keyframe)
    state.runs.backgrounds[0]["angles"][1]["imageRef"] = "https://cdn/a-door-v2.png"
    await handler.process_rc3_clip("clip-SH1")
    assert state.runs.clips["SH1"]["renderPins"]["keyframe"] == {
        "imageKey": "k-SH1", "checked": False, "reason": P.OTHER_DRAW, "changed": []}


# --- registration ----------------------------------------------------------------------------------------------------


def test_the_switch_is_off_registered_and_in_no_profile():
    from app.config import Settings
    from app.core import rc3_env_config
    from tests.contracts.switch_matrix import registry

    assert Settings(_env_file=None).rc4_render_pins_enabled is False
    assert "rc4_render_pins_enabled" in rc3_env_config.EXTRA_KEYS
    line = next(s for s in registry.SWITCHES if s.name == "rc4_render_pins_enabled")
    assert line.stream == "C" and "rc4_render_pins_enabled" in registry.NOT_REACHED
    assert "rc4_render_pins_enabled" not in (APP / "core" / "rc3_profiles.py").read_text(encoding="utf-8")
    register = APP.parents[1] / "intent" / "rc3-step3-foundation" / "render-register.md"
    if register.parent.parent.exists():  # a ``git archive`` of mithril-backend alone (mutation copies) has no intent/
        assert "`rc4_render_pins_enabled`" in register.read_text(encoding="utf-8")


# --- the step-end mutation pass (diff-scoped, f0a541ca7): the edges its survivors showed ------------------------------


def test_the_words_a_record_writes_are_fixed():
    """What a frame or clip stores, and what a reader of ``renderPins`` matches on, never changes under it."""
    assert (P.SOURCE_UNAVAILABLE, P.READ_FAILED, P.BUILD_FAILED) == ("source_unavailable", "read_failed", "build_failed")
    assert (P.NO_PINS, P.PINS_REFUSED, P.OTHER_DRAW) == ("no_pins", "pins_refused", "other_draw")
    assert (P.RECORD_CHANGED, P.RECORD_NOT_APPROVED, P.VIEW_CHANGED, P.VIEW_GONE, P.CROP_CHANGED, P.CROP_SHEET_CHANGED,
            P.CROP_GONE, P.SHEET_CHANGED, P.SHEET_GONE) == (
        "record_changed", "record_not_approved", "view_changed", "view_gone", "crop_changed", "crop_sheet_changed",
        "crop_gone", "sheet_changed", "sheet_gone")
    assert P.record() == {"schema": P.SCHEMA, "imageKey": None, "jobId": None, "refused": None, "package": None,
                          "records": [], "views": [], "crops": [], "sheets": [], "keyframe": None}


@pytest.mark.parametrize("field,value,kind", [
    ("recordKey", "chr_x", "record_changed"), ("stateKey", "st_adult", "record_changed"),
    ("version", 4, "record_changed"), ("digest", "other", "record_changed"), ("cardId", "d2", "record_changed"),
    ("approved", False, "record_not_approved")])
def test_any_one_field_of_a_pinned_record_changed_alone_is_detected(field, value, kind):
    was = {"id": "C_A", "recordKey": "chr_a", "stateKey": "st", "approved": True, "version": 3, "digest": "d",
           "cardId": "d1"}
    assert P.changes({"records": [was]}, {"records": [was]}) == []
    assert P.changes({"records": [was]}, {"records": [{**was, field: value}]}) == [
        {"kind": kind, "id": "C_A", "recordKey": "chr_a"}]


def test_a_record_not_approved_pins_no_version_or_card_even_when_the_package_holds_them():
    package = {"lookup": {"C_A": {"recordKey": "chr_a", "stateKey": None, "approved": False}},
               "pins": {"records": {"chr_a": {"version": 3, "digest": "d"}}, "sheets": {"chr_a": {"record": {"cardId": "c"}}}}}
    assert P.records_of(package, ["C_A"]) == [{"id": "C_A", "recordKey": "chr_a", "stateKey": None, "approved": False,
                                               "version": None, "digest": None, "cardId": None}]


def test_cast_names_that_are_not_ids_are_dropped():
    assert P.entities_of([], ["C_A", 5, None, "", ("C_B",)]) == ["C_A"]


def test_only_pictures_of_characters_items_and_places_are_pinned_and_the_background_role_is_a_view():
    refs = [{"assetId": "TEXT:card", "role": "sheet", "imageRef": "https://cdn/t.png"},  # no entity: never a picture
            {"assetId": "CARD", "imageRef": "https://cdn/c.png"},
            {"assetId": "CHAR:C_A", "role": "background", "imageRef": "https://cdn/a-bg.png"}]
    found = P.pins_of({}, entities=[], references=refs, sources=None)
    assert found["sheets"] == [] and found["crops"] == []
    # Sent in the background role: a view, whatever the asset. With no source, no sheet type and no document.
    assert found["views"] == [{"assetId": "CHAR:C_A", "sheetType": None, "docId": None, "sheetState": None,
                               "recordKey": None, "approved": False, "image": "https://cdn/a-bg.png", "view": None}]


def test_a_picture_sent_with_no_state_reads_its_sheet_even_beside_an_unnamed_state_sheet():
    unnamed = {"assetId": "CHAR:C_HAYUN", "status": "approved", "imageRef": "https://cdn/h-other.png",
               "baseImageRef": SHEET}  # a state sheet with no state named
    assert P.changes(pinned(), now(state_sheets=[unnamed])) == []


def test_entries_that_are_not_documents_are_skipped_when_read_again():
    assert P.changes(pinned(), now(props=[None, "x", *PROPS], backgrounds=[3, *BACKGROUNDS])) == []
    view = {"assetId": "BG:L1", "view": None, "image": "https://cdn/a.png"}
    assert P.changes({"views": [view]}, {"views": ["x", None, view]}) == []


@pytest.mark.asyncio
async def test_a_check_reads_lists_that_come_back_empty_and_pins_stored_as_null(gate):
    runs = Runs(props=None)
    built, _ = await svc.package_for(runs, "p1", "run-1")

    async def none(project_id):
        return None
    runs.list_object_props = none
    pins = P.record(P.pins_of(built, entities=[], references=REFS[2:4], sources=SOURCES), image_key="k1")
    result = await svc.check(runs, "p1", {"imageKey": "k1", "renderPins": pins}, built)
    assert result == {"imageKey": "k1", "checked": True, "reason": None,
                      "changed": [{"kind": P.SHEET_GONE, "assetId": "ITEM:I_NECK"}]}  # no prop lists: its sheet is gone
    runs = Runs()
    for empty in ("views", "crops", "sheets"):
        stored = {**pins, empty: None}
        assert (await svc.check(runs, "p1", {"imageKey": "k1", "renderPins": stored}, built))["checked"] is True, empty


@pytest.mark.asyncio
async def test_a_crop_cut_from_a_state_sheet_asks_for_the_state_sheets(gate):
    runs = Runs(state_sheets=[{"assetId": "CHAR:C_HAYUN", "stateKey": "wet", "status": "approved",
                               "imageRef": SHEET, "baseImageRef": SHEET}])
    built, _ = await svc.package_for(runs, "p1", "run-1")
    crop = {**REFS[0], "stateKey": "wet"}
    pins = P.record(P.pins_of(built, entities=[], references=[crop], sources=SOURCES), image_key="k1")
    assert pins["crops"][0]["sheetState"] == "wet" and not pins["views"] and not pins["sheets"]
    runs.calls.clear()
    assert (await svc.check(runs, "p1", {"imageKey": "k1", "renderPins": pins}, built))["changed"] == []
    assert "list_state_sheets" in runs.calls


def _warnings(caplog):
    return [(r.getMessage(), bool(r.exc_info) and r.exc_info[0] is not None) for r in caplog.records
            if r.name == svc.logger.name and r.levelname == "WARNING"]


@pytest.mark.asyncio
async def test_what_changed_is_logged_and_nothing_is_when_nothing_did(caplog, gate):
    import logging

    caplog.set_level(logging.WARNING, logger=svc.logger.name)
    runs = Runs()
    built, _ = await svc.package_for(runs, "p1", "run-1")
    frame = {"imageKey": "k1", "renderPins": svc.for_draw(P.record(P.pins_of(
        built, entities=[], references=REFS, sources=SOURCES)), "k1")}
    await svc.check(runs, "p1", frame, built)
    assert _warnings(caplog) == []
    runs.backgrounds = [{"id": "b1", "angles": [{"angle": "view:doorway", "imageRef": "https://cdn/door-v2.png"}]}]
    runs.crops = {rc3_identity.crop_key(SHEET): crop_doc(body="https://cdn/h-body-v2.png")}
    await svc.check(runs, "p1", frame, built)
    assert _warnings(caplog) == [(
        "[RC4-PINS] the keyframe k1 was drawn from pictures or records that changed since: "
        "['crop_changed', 'view_changed']; reported, not redrawn", False)]


@pytest.mark.asyncio
@pytest.mark.parametrize("case,message", [
    ("text_fails", "[RC4-PINS] the run's text could not be read at texts/run-1.txt"),
    ("run_fails", "[RC4-PINS] the run run-1 could not be read"),
    ("store_fails", "[RC4-PINS] the Step 3 package of p1 could not be read"),
    ("keyframe_fails", "[RC4-PINS] the pins of keyframe SH1 could not be made"),
    ("clip_fails", "[RC4-PINS] the pins of clip SH1 could not be made"),
    ("check_fails", "[RC4-PINS] the pins of frame k1 could not be checked")])
async def test_every_fault_is_logged_with_its_trace(monkeypatch, caplog, gate, case, message):
    import logging

    caplog.set_level(logging.WARNING, logger=svc.logger.name)
    runs = Runs()

    async def broken(*args, **kwargs):
        raise RuntimeError("down")

    def bad(*args, **kwargs):
        raise ValueError("bad")
    if case == "text_fails":
        monkeypatch.setattr(svc, "download_text_object", broken)
    if case == "run_fails":
        runs.get_run = broken
    if case == "store_fails":
        monkeypatch.setattr(svc, "_store", lambda: StoreAt(None, gate, broken=True))
    if case in ("keyframe_fails", "clip_fails"):
        monkeypatch.setattr(P, "pins_of", bad)
    if case == "check_fails":
        built, _ = await svc.package_for(runs, "p1", "run-1")
        pins = P.record(P.pins_of(built, entities=[], references=REFS, sources=SOURCES), image_key="k1")
        runs.list_backgrounds = broken
        await svc.check(runs, "p1", {"imageKey": "k1", "renderPins": pins}, built)
    elif case == "clip_fails":
        await svc.clip_pins(runs, "p1", "run-1", {}, "SH1", {}, REFS, SOURCES, job_id="j1")
    else:
        await svc.keyframe_pins(runs, "p1", "run-1", {}, "SH1", REFS, SOURCES, job_id="j1")
    assert _warnings(caplog) == [(message, True)]


def test_a_crop_whose_sheet_is_not_named_has_no_cache_key():
    """A crop's cache key comes only from the sheet address it was cut from; an empty or non-text one names none."""
    refs = [{"assetId": "CHAR:C_A", "role": "sheet", "imageRef": "https://cdn/a-face.png", "crop": "face",
             "sheetImageRef": sheet} for sheet in ("", 5, None, SHEET)]
    crops = P.pins_of({}, entities=[], references=refs, sources=None)["crops"]
    assert [c["cropKey"] for c in crops] == [None, None, None, rc3_identity.crop_key(SHEET)]


# --- review C07-R-M1: a picture read back by how it was obtained -----------------------------------------------------

WIDE, MEDIUM_PIC, DOOR, LEFT, NIGHT = ("https://cdn/a-wide.png", "https://cdn/a-medium.png", "https://cdn/a-door.png",
                                       "https://cdn/a-left.png", "https://cdn/a-night.png")
# The first angle is not the medium one (review C07-R-M1 b): the live sheet is the first angle with a picture.
ROOM = {"id": "b1", "description": "an alley", "angles": [
    {"angle": "wide", "imageRef": WIDE},
    {"angle": "medium", "imageRef": MEDIUM_PIC},
    {"angle": "view:doorway", "rc3View": True, "description": "the doorway with the door", "imageRef": DOOR,
     "baseImageRef": MEDIUM_PIC},
    {"angle": "view:left-wall", "rc3View": True, "description": "the left wall", "imageRef": LEFT,
     "baseImageRef": MEDIUM_PIC, "faces": "left", "peopleCheck": "pass"}]}
NIGHT_SHEET = {"assetId": "BG:L1", "stateKey": "night", "status": "approved", "imageRef": NIGHT, "baseImageRef": WIDE}
DOORWAY_WORDS, NO_WORDS = "the doorway with the door", "a quiet moment"

# How a background picture can be obtained: (state sheet on, zone words or None, plate wall or None, integrity,
# people check of the plate), and the picture that must be sent.
OBTAINED = {
    "master": (False, None, None, False, "pass", WIDE),
    "state_sheet": (True, None, None, False, "pass", NIGHT),
    "zone_view": (False, DOORWAY_WORDS, None, False, "pass", DOOR),
    "medium_label_keeps_the_first_angle": (False, NO_WORDS, None, False, "pass", WIDE),  # C07-R-M1 (b)
    "state_sheet_then_zone_view": (True, DOORWAY_WORDS, None, False, "pass", DOOR),  # C07-R-M1 (a)
    "state_sheet_then_medium_label": (True, NO_WORDS, None, False, "pass", NIGHT),
    "state_sheet_locked": (True, DOORWAY_WORDS, "left", True, "pass", NIGHT),
    "plate": (False, None, "left", False, "pass", LEFT),
    "state_sheet_then_plate": (True, None, "left", False, "pass", LEFT),  # C07-R-M1 (a), a plate
    "zone_view_then_plate": (False, DOORWAY_WORDS, "left", False, "pass", LEFT),
    "people_fallback_to_the_medium_angle": (False, None, "left", True, "fail", MEDIUM_PIC),
    "far_wall_keeps_the_zone_view": (False, DOORWAY_WORDS, "far", False, "pass", DOOR),
}


async def _obtain(monkeypatch, how, room=ROOM, sheets=(NIGHT_SHEET,)):
    """The background's final source and the frame's references, made by the real W4, zone-view and plate steps in
    the keyframe handler's order."""
    from app.core import rc3_env_trace, rc3_state_refs, rc3_storyboard, rc3_zone_views
    from app.services import rc3_places as places_service

    state_on, words, wall, integrity, people, _ = OBTAINED[how]
    sources = {"BG:L1": {"sheetType": "background", "docId": "b1", "name": "Alley",
                         "imageRef": P.sheet_image("background", room)}}
    if state_on:
        sources = rc3_state_refs.sources_for_shot(
            sources, [{"assetId": "BG:L1", "stateKey": "night", "stateText": "at night"}], list(sheets))
    locked = rc3_env_trace.state_locked(sources) if integrity else frozenset()
    if words is not None:
        sources = rc3_zone_views.sources_for_shot(sources, [room], [words], skip_stale=integrity, locked=locked)
    if wall is not None:
        class PlaceRuns:
            async def get_place_record(self, project_id, doc_id):
                return {"id": doc_id}

            async def get_background(self, project_id, doc_id):
                return room

        async def check(runs, job, project_id, image_ref, image=None, *, check_now=True, record=None):
            return {"status": people if image_ref == LEFT else "pass"}
        monkeypatch.setattr(places_service, "people_check", check)
        monkeypatch.setattr(places_service.rc3_places, "faced_wall", lambda spec, record: wall)
        sources, _, _ = await places_service.place_sources(PlaceRuns(), None, "p1", sources, None, ["BG:L1"],
                                                            integrity=integrity, locked=locked)
    frame = {"asset_ids": ["BG:L1"], "start_state": "s", "visual_instruction": "v"}
    return sources, rc3_storyboard.frame_request(frame, sources)["references"]


def _read_back(pins, room=ROOM, sheets=(NIGHT_SHEET,)):
    return P.changes(pins, P.now_of(pins, {}, props=[], backgrounds=[room], state_sheets=list(sheets), crop_docs={}))


@pytest.mark.asyncio
@pytest.mark.parametrize("how", list(OBTAINED))
async def test_a_picture_obtained_any_way_reads_back_unchanged_and_its_own_redraw_is_seen(monkeypatch, how):
    sources, refs = await _obtain(monkeypatch, how)
    assert [r["imageRef"] for r in refs] == [OBTAINED[how][-1]], how  # the steps did what the case says
    pins = P.pins_of({}, entities=[], references=refs, sources=sources)
    assert _read_back(pins) == [], how
    # The picture that was sent, redrawn (a new address) where it lives: reported.
    sent = OBTAINED[how][-1]
    room = copy.deepcopy(ROOM)
    for angle in room["angles"]:
        if angle["imageRef"] == sent:
            angle["imageRef"] = sent.replace(".png", "-v2.png")
    sheets = [{**NIGHT_SHEET, "imageRef": NIGHT.replace(".png", "-v2.png")}] if sent == NIGHT else [NIGHT_SHEET]
    changed = _read_back(pins, room, sheets)
    assert [c["kind"] for c in changed] == [P.VIEW_CHANGED], how
    # The room's document deleted, and no state sheet left: nothing holds a picture for it any more.
    gone = P.changes(pins, P.now_of(pins, {}, props=[], backgrounds=[], state_sheets=[], crop_docs={}))
    assert [c["kind"] for c in gone] == [P.VIEW_GONE], how


def test_an_unlabelled_picture_that_was_the_medium_angle_changes_when_another_first_angle_is_drawn():
    """No view name: the live sheet (the first angle with a picture) was sent. The medium angle stands only for a
    ``medium``-labelled picture (the people fallback), so a new first angle is a change here."""
    before = {"id": "b1", "angles": [{"angle": "medium", "imageRef": MEDIUM_PIC}]}
    pins = P.pins_of({}, entities=[], references=[{"assetId": "BG:L1", "role": "background", "imageRef": MEDIUM_PIC}],
                     sources={"BG:L1": {"sheetType": "background", "docId": "b1"}})
    assert _read_back(pins, before, ()) == []
    after = {**before, "angles": [{"angle": "wide", "imageRef": WIDE}, *before["angles"]]}
    assert _read_back(pins, after, ()) == [{"kind": P.VIEW_CHANGED, "assetId": "BG:L1", "view": None}]
    labelled = {**pins, "views": [{**pins["views"][0], "view": "medium"}]}  # the fallback: still the medium angle
    assert _read_back(labelled, after, ()) == []
