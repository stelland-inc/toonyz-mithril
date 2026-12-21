"""CC-12 (character consistency audit 2026-12-11, G-12; owner decision D-CC-2, 2026-12-14; ``rc4_age_variants_enabled``):
one person at two ages is one identity, read from the approved Step 3 record.

The base is the record's oldest approved age; a variant shares eye colour, skin, face shape, the shared marks and the
hair colour unless its age says otherwise. With the switch, the cast context's draw and qa people carry the base and the
shared anchors; a variant's sheet is anchored on the base state's approved face crop (never ``inheritsFrom``); the colour
findings compare by record; a keyframe of a variant adds the base face, labelled, only when the budget allows; and an
``inheritsFrom`` link is at most a suggested owner answer. Off, every output is as before.

Invented data only (QA-S1's synthetic cast). Offline and $0: no model is called.
"""

from __future__ import annotations

import ast
import hashlib
from pathlib import Path

import pytest

from app.config import Settings, get_settings
from app.core import provider_text
from app.core import rc3_reference_budget as budget
from app.core import rc4_age_variants as A  # noqa: N812 - the module under test
from app.core import rc4_approved_look as looks
from app.core import rc4_cast_context as cast
from app.core import rc4_picture_pins as P  # noqa: N812
from app.core.rc3_profiles import PROFILES
from app.services import rc4_age_variants as S  # noqa: N812
from tests import test_rc4_fact_gate_step6 as _step6

registered = _step6.registered  # the shared fixture (bound by name, so pytest finds it here)

SWITCH = "rc4_age_variants_enabled"
APP = Path(__file__).resolve().parents[1] / "app"
SHA = "a" * 64
FACE, SHEET = "https://cdn/eunho/adult/face.png", "https://cdn/eunho/adult/sheet.png"


def both(ko, en):
    return {"ko": ko, "en": en}


def entry(states=None, facts=None, parts=None, kind="person"):
    states = states if states is not None else {
        "st_adult": {"kind": "age", "label": {"en": "adult"}, "ageCategory": "young_adult", "modifies": None,
                     "appliesTo": "ids", "sheet": {"cardId": "card_adult"}},
        "st_child": {"kind": "age", "label": {"en": "child"}, "ageCategory": "young_child", "modifies": None,
                     "appliesTo": "ids", "sheet": {"cardId": "card_child"}},
        "out_coat": {"kind": "outfit", "label": {"en": "coat"}, "ageCategory": None, "modifies": "st_child",
                     "appliesTo": "ids", "sheet": None},
    }
    return {"recordKey": "chr_eunho", "kind": kind, "version": 3, "digest": "d" * 64,
            "parts": parts if parts is not None else ["record", *(f"state_{k}" for k in states)],
            "display": both("은호", "Eunho"), "facts": facts if facts is not None else {}, "states": states}


def package(e=None, lookup=None):
    e = e or entry()
    lookup = lookup if lookup is not None else {
        "C_EUNHO": {"recordKey": "chr_eunho", "stateKey": "st_adult", "approved": True},
        "C_EUNHO_CHILD": {"recordKey": "chr_eunho", "stateKey": "st_child", "approved": True},
        "C_EUNHO_COAT": {"recordKey": "chr_eunho", "stateKey": "out_coat", "approved": True},
    }
    return {"lookup": lookup, "entries": {"chr_eunho": e}}


# --- the switch -------------------------------------------------------------------------------------------------------


def test_the_switch_is_off_by_default_and_in_no_profile():
    assert Settings.model_fields[SWITCH].default is False
    assert all(SWITCH not in values for values in PROFILES.values())


def test_the_core_is_pure():
    tree = ast.parse((APP / "core" / "rc4_age_variants.py").read_text(encoding="utf-8"))
    imported = {f"{n.module}.{a.name}" if isinstance(n, ast.ImportFrom) else a.name for n in ast.walk(tree)
                if isinstance(n, ast.Import | ast.ImportFrom) for a in n.names}
    assert imported == {"__future__.annotations", "typing.Any", "app.core.rc3_step3_facts", "app.core.rc3_step3_records",
                        "app.core.rc4_picture_pins", "app.core.voice_bible.AGE_ORDER"}


# --- the base state ---------------------------------------------------------------------------------------------------


def test_the_oldest_approved_age_is_the_base_and_an_outfit_has_its_ages_base():
    e = entry()
    assert A.base_state(e, "st_child") == "st_adult"
    assert A.base_state(e, "out_coat") == "st_adult"
    assert A.base_state(e, "st_adult") is None  # the base is no variant of itself
    assert A.age_of(e, "out_coat") == "st_child" and A.age_of(e, "st_adult") == "st_adult"
    assert A.age_of(e, "nope") is None and A.base_state(e, "nope") is None


def test_order_of_the_states_does_not_choose_the_base():
    e = entry()
    flipped = entry(states=dict(reversed(list(e["states"].items()))))
    assert A.base_state(flipped, "st_child") == "st_adult"


@pytest.mark.parametrize("change", [
    "one_age", "tie", "unknown_stage", "base_not_approved", "variant_not_approved", "not_a_person", "elder_base",
    "outfit_of_nothing"])
def test_when_there_is_no_base(change):
    e = entry()
    states = e["states"]
    if change == "one_age":
        del states["st_child"], states["out_coat"]
        assert A.base_state(e, "st_adult") is None
        return
    if change == "tie":
        states["st_child"]["ageCategory"] = "young_adult"
    elif change == "unknown_stage":
        states["st_child"]["ageCategory"] = None
    elif change == "base_not_approved":
        e["parts"].remove("state_st_adult")
    elif change == "variant_not_approved":
        e["parts"].remove("state_st_child")
    elif change == "not_a_person":
        e["kind"] = "group"
    elif change == "elder_base":
        states["st_elder"] = {**states["st_adult"], "ageCategory": "elderly"}
        e["parts"].append("state_st_elder")
        assert A.base_state(e, "st_adult") == "st_elder" and A.base_state(e, "st_child") == "st_elder"
        return
    elif change == "outfit_of_nothing":
        states["out_coat"]["modifies"] = "st_gone"
        assert A.base_state(e, "out_coat") is None
        return
    assert A.base_state(e, "st_child") is None


def test_an_unknown_stage_elsewhere_is_never_the_base():
    e = entry()
    e["states"]["st_old"] = {**e["states"]["st_adult"], "ageCategory": "ancient"}
    e["parts"].append("state_st_old")
    assert A.base_state(e, "st_child") == "st_adult"


def test_a_broken_entry_has_no_base():
    assert A.base_state(None, "st_child") is None
    assert A.base_state({"kind": "person", "states": None}, "st_child") is None
    assert A.base_state(entry(), 7) is None



def test_mutation_malformed_input_has_no_variant_and_never_raises():
    e = entry()
    assert A.age_of(["junk"], "st_child") is None and A.age_of(e, ["st_child"]) is None
    junk = entry()
    junk["states"]["st_junk"] = "not a state"
    assert A.base_state(junk, "st_child") == "st_adult"
    of_outfit = entry()
    of_outfit["states"]["out_over"] = {**of_outfit["states"]["out_coat"], "modifies": "out_coat"}
    assert A.age_of(of_outfit, "out_over") is None  # an outfit of an outfit has no age
    p = package()
    assert A.variant_of(["junk"], "C_EUNHO_CHILD") is None and A.variants(["junk"]) == {}
    assert A.variant_of(p, ["C_EUNHO_CHILD"]) is None
    p["lookup"]["C_LIST"] = {"recordKey": ["chr_eunho"], "stateKey": "st_child", "approved": True}
    assert A.variant_of(p, "C_LIST") is None
    assert A.base_face(a_pin(), ["junk"], A.variant_of(package(), "C_EUNHO_CHILD")) is None


def test_mutation_two_oldest_ages_of_one_stage_leave_a_younger_age_with_no_base():
    e = entry()
    e["states"]["st_adult_b"] = {**e["states"]["st_adult"], "sheet": {"cardId": "card_b"}}
    e["parts"].append("state_st_adult_b")
    assert A.base_state(e, "st_child") is None and A.base_state(e, "out_coat") is None


def test_mutation_eye_colour_stays_shared_whatever_an_age_says():
    e = entry(facts={"states.st_child.eyes": both("파란 눈", "blue eyes"), "states.st_adult.eyes": both("갈색 눈", "brown")})
    assert "eyes" in A.shared_anchors(e, "st_child", "st_adult")
    blond = entry(facts={"states.st_child.hairColour": both("금발", "blond"), "states.st_adult.hairColour": both("흑발", "black")})
    assert A.shared_anchors(blond, "st_child", "st_adult") == ["eyes", "skin", "face"]  # only the hair colour is dropped


def test_mutation_the_finding_codes_are_the_pages():
    from app.core import rc3_identity
    assert (A.VARIANT_HAIR, A.VARIANT_EYES) == (rc3_identity.VARIANT_HAIR, rc3_identity.VARIANT_EYES)
    assert (A.VARIANT_HAIR, A.VARIANT_EYES) == ("VARIANT_HAIR_COLOUR", "VARIANT_EYE_COLOUR")  # the page's type
    assert A.SCHEMA == "rc4.age_variants.v1"


# --- the shared anchors (D-CC-2) -------------------------------------------------------------------------------------


def test_the_shared_anchors_without_shared_marks_or_a_hair_change():
    assert A.shared_anchors(entry(), "st_child", "st_adult") == ["eyes", "skin", "face", "hairColour"]


def test_shared_marks_predate_every_age_and_an_ages_own_mark_is_not_shared():
    with_shared = entry(facts={"shared.marks[0]": both("흉터", "a scar")})
    assert A.shared_anchors(with_shared, "st_child", "st_adult") == ["eyes", "skin", "face", "marks", "hairColour"]
    own_only = entry(facts={"states.st_adult.marks[0]": both("흉터", "a scar")})
    assert "marks" not in A.shared_anchors(own_only, "st_child", "st_adult")


@pytest.mark.parametrize("facts,shared", [
    ({"states.st_child.hairColour": both("금발", "blond"), "shared.hairColour": both("흑발", "black")}, False),
    ({"states.st_child.hairColour": both("금발", "blond"), "states.st_adult.hairColour": both("흑발", "black")}, False),
    ({"states.st_child.hairColour": both("흑발", "black"), "shared.hairColour": both("흑발", "black")}, True),
    ({"states.st_child.hairColour": both("흑발", "black"), "states.st_adult.hairColour": both("흑발", "black"),
      "shared.hairColour": both("금발", "blond")}, True),
    ({"states.st_child.hairColour": both("흑발", "black")}, False),  # a hair colour the base does not state: a change
    ({"shared.hairColour": both("흑발", "black")}, True),
    ({"states.st_adult.hairColour": both("흑발", "black")}, True),  # the variant says nothing of its own
    # review L-2: each age drawn with its own colour, else the shared one, compared
    ({"states.st_adult.hairColour": both("흑발", "black"), "shared.hairColour": both("금발", "blond")}, False),
    ({"states.st_adult.hairColour": both("금발", "blond"), "shared.hairColour": both("금발", "blond")}, True),
])
def test_the_hair_colour_is_shared_unless_the_record_says_otherwise(facts, shared):
    assert ("hairColour" in A.shared_anchors(entry(facts=facts), "st_child", "st_adult")) is shared
    assert ("hairColour" in A.shared_anchors(entry(facts=facts), "out_coat", "st_adult")) is shared  # read at its age


def test_the_variant_carries_its_base_ids_and_anchors():
    p = package()
    child = A.variant_of(p, "C_EUNHO_CHILD")
    assert child == {"schema": A.SCHEMA, "recordKey": "chr_eunho", "stateKey": "st_child", "baseState": "st_adult",
                     "baseIds": ["C_EUNHO"], "sharedAnchors": ["eyes", "skin", "face", "hairColour"]}
    assert A.variant_of(p, "C_EUNHO_COAT")["baseState"] == "st_adult"
    assert A.variant_of(p, "C_EUNHO") is None
    assert set(A.variants(p)) == {"C_EUNHO_CHILD", "C_EUNHO_COAT"}
    assert set(A.variants(p, ["C_EUNHO_CHILD", "C_NOBODY", 3])) == {"C_EUNHO_CHILD"}


def test_only_approved_ids_count():
    p = package()
    p["lookup"]["C_EUNHO"]["approved"] = False
    p["lookup"]["C_EUNHO_OLD"] = {"recordKey": "chr_eunho", "stateKey": "st_adult", "approved": True}
    assert A.variant_of(p, "C_EUNHO_CHILD")["baseIds"] == ["C_EUNHO_OLD"]
    p["lookup"]["C_EUNHO_CHILD"]["approved"] = False
    assert A.variant_of(p, "C_EUNHO_CHILD") is None
    assert A.variant_of(None, "C_EUNHO_CHILD") is None and A.variant_of({"lookup": []}, "C_EUNHO_CHILD") is None
    p["lookup"]["C_X"] = {"recordKey": None, "stateKey": "st_child", "approved": True}
    assert A.variant_of(p, "C_X") is None


def episode_package():
    """QA-S1's 하윤 at two ages: a teenager (the base) and a child added as a new age, each approved, each with an ID.
    Shared eyes, skin and a mark; each age its own apparent age, hairstyle and outfit."""
    from tests.test_rc3_step3_package import PARAGRAPHS, Episode, scene

    e = Episode()
    teen = e.age("C_HAYUN")
    e.change("C_HAYUN", {"op": "design", "where": "shared.eyes", "text": both("갈색 눈", "brown eyes")},
             {"op": "design", "where": "shared.skin", "text": both("밝은 피부", "fair")},
             {"op": "design", "where": "shared.hairColour", "text": both("흑발", "black")},
             {"op": "design", "where": "shared.marks[+]", "text": both("턱의 흉터", "a scar on the chin")},
             {"op": "design", "where": f"states.{teen}.apparentAge", "text": both("17세", "17")},
             {"op": "design", "where": f"states.{teen}.hairStyle", "text": both("긴 머리", "long")},
             {"op": "design", "where": f"states.{teen}.outfit", "text": both("교복", "school uniform")},
             {"op": "addState", "stateKey": "st_kid", "kind": "age", "label": {"en": "child"},
              "ageCategory": "young_child", "modifies": None, "appearance": {}, "appliesTo": "ids", "sheet": None},
             {"op": "design", "where": "states.st_kid.apparentAge", "text": both("7세", "7")},
             {"op": "design", "where": "states.st_kid.hairStyle", "text": both("단발", "a bob")},
             {"op": "design", "where": "states.st_kid.outfit", "text": both("노란 원피스", "a yellow dress")})
    e.approve("C_HAYUN")
    link = e.link("C_HAYUN")
    e.put_link("C_HAYUN", ids=[*link["ids"], {"id": "C_HAYUN_KID", "stateKey": "st_kid", "from": "step3",
                                              "by": "owner:u1"}])
    from app.core import rc3_step3_link_plan as LP  # noqa: N812
    from app.core import rc3_step3_store_plan as SP  # noqa: N812
    from tests.test_rc3_step3_store_plan import PROJECT

    guard_path = LP.guard_path(PROJECT)
    guard = SP.unwrap(e.client.docs[guard_path])
    e.client.docs[guard_path] = SP.wrap({**guard, "ids": {**guard["ids"], "C_HAYUN_KID": e.key("C_HAYUN")}})
    script = {"scenes": [scene("S1", "C_HAYUN", refs=["P0001"]), scene("S2", "C_HAYUN_KID", refs=["P0001"])]}
    return e.package(script=script, paragraphs=PARAGRAPHS), teen


def test_the_child_inherits_the_shared_anchors_and_changes_only_state_anchors_and_costume():
    """The audit's unit check (CC-12 Verify): read from a record built and approved as the page builds it."""
    p, teen = episode_package()
    child = A.variant_of(p, "C_HAYUN_KID")
    assert child["baseState"] == teen and child["baseIds"] == ["C_HAYUN"]
    assert child["sharedAnchors"] == ["eyes", "skin", "face", "marks", "hairColour"]
    kid, _ = looks.look_of(p, "C_HAYUN_KID", "S2")
    adult, _ = looks.look_of(p, "C_HAYUN", "S1")
    differ = {f for f in {*kid["parts"], *adult["parts"]} if kid["parts"].get(f) != adult["parts"].get(f)}
    assert differ == {"apparentAge", "hairStyle", "outfit"}
    assert differ <= {*looks.STATE_ANCHOR, *looks.COSTUME}
    assert all(kid["parts"].get(f) == adult["parts"].get(f) for f in child["sharedAnchors"])


# --- findings by record ----------------------------------------------------------------------------------------------


def test_findings_compare_colours_by_record_never_by_inherits_from():
    p = package()
    crops = {"C_EUNHO": {"hairColour": "black", "eyeColour": "brown"},
             "C_EUNHO_CHILD": {"hairColour": "blond", "eyeColour": "blue"},
             "C_EUNHO_COAT": {"hairColour": "black", "eyeColour": "brown"}}
    assert A.findings(p, crops) == [
        {"entityId": "C_EUNHO_CHILD", "recordKey": "chr_eunho", "inheritsFrom": "C_EUNHO", "code": A.VARIANT_HAIR,
         "detail": "black → blond"},
        {"entityId": "C_EUNHO_CHILD", "recordKey": "chr_eunho", "inheritsFrom": "C_EUNHO", "code": A.VARIANT_EYES,
         "detail": "brown → blue"}]


def test_a_hair_change_the_record_says_is_no_finding_and_unknown_colours_never_are():
    changed = package(entry(facts={"states.st_child.hairColour": both("금발", "blond")}))
    crops = {"C_EUNHO": {"hairColour": "black", "eyeColour": "brown"},
             "C_EUNHO_CHILD": {"hairColour": "blond", "eyeColour": "brown"}}
    assert A.findings(changed, crops) == []
    other = {"C_EUNHO": {"hairColour": "other", "eyeColour": None}, "C_EUNHO_CHILD": {"hairColour": "blond",
                                                                                      "eyeColour": "blue"}}
    assert A.findings(package(), other) == []
    assert A.findings(package(), {"C_EUNHO_CHILD": {"hairColour": "blond"}}) == []  # no base crops
    assert A.findings(package(), {"C_EUNHO": {"hairColour": "black"}}) == []  # no variant crops
    assert A.findings(package(), None) == []


def test_findings_use_the_first_base_id_with_crops():
    p = package()
    p["lookup"]["C_EUNHO_B"] = {"recordKey": "chr_eunho", "stateKey": "st_adult", "approved": True}
    crops = {"C_EUNHO_B": {"eyeColour": "brown"}, "C_EUNHO_CHILD": {"eyeColour": "blue"}}
    assert [f["inheritsFrom"] for f in A.findings(p, crops)] == ["C_EUNHO_B"]


# --- the base face (CC-2's approved crops of the base state's pin) ----------------------------------------------------


def a_pin(**over):
    pin = {"schema": P.SCHEMA, "recordKey": "chr_eunho", "stateKey": "st_adult", "version": 3, "digest": "d" * 64,
           "cardId": "card_adult", "imageRef": SHEET, "sha256": SHA,
           "crops": {"schema": P.CROPS_SCHEMA, "status": "approved", "cutId": "c1", "imageRef": SHEET,
                     "sheetSha256": SHA, "refs": {"face": FACE, "body": "https://cdn/eunho/adult/body.png"},
                     "sha256": {"face": "f" * 64, "body": "b" * 64}}}
    pin.update(over)
    return pin


def test_the_base_face_is_the_approved_face_crop_of_the_current_base_pin():
    p = package()
    variant = A.variant_of(p, "C_EUNHO_CHILD")
    assert A.base_face(a_pin(), p, variant) == (FACE, "f" * 64, SHEET)


@pytest.mark.parametrize("over", [
    {"stateKey": "st_child"}, {"recordKey": "chr_other"}, {"version": 2}, {"digest": "e" * 64}, {"cardId": "card_x"},
    {"schema": "x"}, {"crops": None}, {"sha256": "c" * 64}])
def test_no_base_face_unless_the_pin_counts_for_the_approved_base(over):
    p = package()
    assert A.base_face(a_pin(**over), p, A.variant_of(p, "C_EUNHO_CHILD")) is None


def test_no_base_face_without_a_pin_a_card_or_a_face_crop():
    p = package()
    variant = A.variant_of(p, "C_EUNHO_CHILD")
    assert A.base_face(None, p, variant) is None
    assert A.base_face(a_pin(), None, variant) is None
    no_card = package(entry())
    no_card["entries"]["chr_eunho"]["states"]["st_adult"]["sheet"] = None
    assert A.base_face(a_pin(), no_card, variant) is None
    pin = a_pin()
    pin["crops"]["sha256"] = {"face": 7, "body": "b" * 64}
    assert A.base_face(pin, p, variant) is None
    no_card_id = package(entry())
    no_card_id["entries"]["chr_eunho"]["states"]["st_adult"]["sheet"] = {}
    assert A.base_face(a_pin(cardId=None), no_card_id, variant) is None  # no card on either side is no card


def test_the_anchor_reference_is_labelled_without_an_id():
    ref = A.anchor_reference("C_EUNHO_CHILD", FACE, SHEET, "Eunho")
    assert ref == {"assetId": "AGE:C_EUNHO_CHILD", "imageRef": FACE, "sheetImageRef": SHEET, "role": "sheet",
                   "crop": "face", "name": "Eunho, same person at another age: keep face shape and eye colour",
                   "ageAnchor": True}
    assert provider_text.find_ids(ref["name"]) == []
    assert A.anchor_reference("C_EUNHO_CHILD", FACE, SHEET, " ")["name"] == A.ANCHOR_LABEL
    assert A.anchor_reference("C_EUNHO_CHILD", FACE, SHEET, None)["name"] == A.ANCHOR_LABEL
    assert provider_text.label(ref["name"], {}, ref["assetId"], ref["role"]) == ref["name"]


# --- the budget (CC-8's fitting) -------------------------------------------------------------------------------------


def test_the_base_face_is_optional_and_left_out_first():
    refs = [{"assetId": "BG:L_ROOM", "imageRef": "bg", "role": "background"},
            {"assetId": "CHAR:C_EUNHO_CHILD", "imageRef": "child_body", "role": "sheet", "crop": "body"},
            {"assetId": "CHAR:C_EUNHO_CHILD", "imageRef": "child_face", "role": "sheet", "crop": "face"},
            A.anchor_reference("C_EUNHO_CHILD", FACE, SHEET, "Eunho")]
    spec = {"visibleCast": [{"entityId": "C_EUNHO_CHILD"}]}
    entries = budget.classify(refs, spec)
    assert [e["kind"] for e in entries] == [budget.BACKGROUND, budget.CROP_BODY, budget.CROP_FACE, budget.AGE_ANCHOR]
    assert entries[-1]["tier"] == budget.OPTIONAL and budget.DROP_ORDER[0] == budget.AGE_ANCHOR
    fitted = budget.fit(entries, 3)
    assert [e["ref"]["imageRef"] for e in fitted["keep"]] == ["bg", "child_body", "child_face"]
    assert [e["ref"]["imageRef"] for e in fitted["omitted"]] == [FACE] and not fitted["exceeded"]
    assert [e["ref"]["imageRef"] for e in budget.fit(entries, 4)["keep"]] == ["bg", "child_body", "child_face", FACE]


def test_a_reference_not_marked_is_classified_as_before():
    ref = {**A.anchor_reference("C_EUNHO_CHILD", FACE, SHEET, "Eunho"), "ageAnchor": "yes"}
    assert budget.classify([ref], None)[0]["kind"] == budget.SHEET


# --- the service ------------------------------------------------------------------------------------------------------


def faces_env(monkeypatch, pin=None, data=b"face-bytes"):
    pin = pin if pin is not None else a_pin()
    if isinstance(pin.get("crops"), dict):
        pin["crops"]["sha256"]["face"] = hashlib.sha256(data).hexdigest()
    reads: list = []

    async def read_pin(project_id, record_key, state_key):
        reads.append((project_id, record_key, state_key))
        return pin

    monkeypatch.setattr(S, "read_pin", read_pin)

    async def download(url):
        return data

    monkeypatch.setattr("app.services.s3.download_image", download)  # what the page's list reads the face with
    return reads, download


@pytest.mark.asyncio
async def test_a_variants_keyframe_gets_its_base_face_with_the_approved_bytes(monkeypatch):
    reads, download = faces_env(monkeypatch)
    out = await S.base_faces("proj1", package(), ["C_EUNHO_CHILD", "C_MIRA"], pins={}, names={"C_EUNHO_CHILD": "Eunho"},
                             room=1, download=download)
    assert out["refs"] == [A.anchor_reference("C_EUNHO_CHILD", FACE, SHEET, "Eunho")]
    assert out["bytes"] == {FACE: b"face-bytes"}
    assert out["trace"] == [{"scriptId": "C_EUNHO_CHILD", "baseState": "st_adult", "sent": FACE}]
    assert reads == [("proj1", "chr_eunho", "st_adult")]


@pytest.mark.asyncio
async def test_a_pin_already_read_for_a_base_id_is_used(monkeypatch):
    reads, download = faces_env(monkeypatch)
    pin = a_pin()
    pin["crops"]["sha256"]["face"] = hashlib.sha256(b"face-bytes").hexdigest()
    out = await S.base_faces("proj1", package(), ["C_EUNHO_CHILD"], pins={"CHAR:C_EUNHO": pin}, names={}, room=1,
                             download=download)
    assert reads == [] and [r["imageRef"] for r in out["refs"]] == [FACE]


@pytest.mark.asyncio
async def test_no_base_face_when_the_base_is_in_frame_or_there_is_no_room(monkeypatch):
    reads, download = faces_env(monkeypatch)
    both_ages = await S.base_faces("proj1", package(), ["C_EUNHO", "C_EUNHO_CHILD"], pins={}, names={}, room=3,
                                   download=download)
    assert both_ages["refs"] == [] and both_ages["trace"] == [
        {"scriptId": "C_EUNHO_CHILD", "baseState": "st_adult", "reason": S.BASE_IN_FRAME}]
    full = await S.base_faces("proj1", package(), ["C_EUNHO_CHILD", "C_EUNHO_COAT"], pins={}, names={}, room=1,
                              download=download)
    assert [t.get("reason") for t in full["trace"]] == [None, S.NO_ROOM] and len(full["refs"]) == 1
    none = await S.base_faces("proj1", package(), ["C_EUNHO_CHILD"], pins={}, names={}, room=0, download=download)
    assert none["refs"] == [] and none["trace"][0]["reason"] == S.NO_ROOM


@pytest.mark.asyncio
async def test_d1_a_variant_whose_face_is_hidden_gets_no_base_face(monkeypatch):
    """D-1 (#1097 D14 under the switch): a hidden face is an approved constraint; the base's face is never sent for it,
    and its pin and bytes are not even read. Another variant in the same frame still gets its own."""
    reads, _ = faces_env(monkeypatch)
    downloads: list = []

    async def download(url):
        downloads.append(url)
        return b"face-bytes"

    out = await S.base_faces("proj1", package(), ["C_EUNHO_CHILD"], pins={}, names={}, room=3, download=download,
                             face_hidden={"C_EUNHO_CHILD"})
    assert out == {"refs": [], "bytes": {}, "trace": [
        {"scriptId": "C_EUNHO_CHILD", "baseState": "st_adult", "reason": S.FACE_HIDDEN}]}
    assert reads == [] and downloads == []
    mixed = await S.base_faces("proj1", package(), ["C_EUNHO_CHILD", "C_EUNHO_COAT"], pins={}, names={}, room=3,
                               download=download, face_hidden={"C_EUNHO_CHILD"})
    assert [(t["scriptId"], t.get("reason")) for t in mixed["trace"]] == [
        ("C_EUNHO_CHILD", S.FACE_HIDDEN), ("C_EUNHO_COAT", None)]
    assert [r["assetId"] for r in mixed["refs"]] == [f"{A.ASSET_PREFIX}C_EUNHO_COAT"]
    # a hidden face elsewhere (the base itself, or another ID) changes nothing for this variant
    other = await S.base_faces("proj1", package(), ["C_EUNHO_CHILD"], pins={}, names={}, room=3, download=download,
                               face_hidden={"C_EUNHO", "C_MIRA"})
    assert [r["imageRef"] for r in other["refs"]] == [FACE]
    assert S.FACE_HIDDEN == "variant_face_hidden"


@pytest.mark.asyncio
async def test_no_base_face_when_it_changed_cannot_be_read_or_is_not_approved(monkeypatch):
    _reads, _ = faces_env(monkeypatch)

    async def other(url):
        return b"other"

    changed = await S.base_faces("proj1", package(), ["C_EUNHO_CHILD"], pins={}, names={}, room=1, download=other)
    assert changed["refs"] == [] and changed["trace"][0]["reason"] == S.BYTES_CHANGED and changed["bytes"] == {}

    async def broken(url):
        raise OSError("gone")

    gone = await S.base_faces("proj1", package(), ["C_EUNHO_CHILD"], pins={}, names={}, room=1, download=broken)
    assert gone["refs"] == [] and gone["trace"][0]["reason"] == S.UNREADABLE
    faces_env(monkeypatch, pin=a_pin(version=1))
    stale = await S.base_faces("proj1", package(), ["C_EUNHO_CHILD"], pins={}, names={}, room=1, download=other)
    assert stale["trace"][0]["reason"] == S.NO_FACE


@pytest.mark.asyncio
async def test_the_page_gets_each_variants_base_and_face(monkeypatch):
    faces_env(monkeypatch)
    face_sha = hashlib.sha256(b"face-bytes").hexdigest()
    bases = await S.list_bases("proj1", package())
    row = {"baseId": "C_EUNHO", "recordKey": "chr_eunho", "baseState": "st_adult",
           "sharedAnchors": ["eyes", "skin", "face", "hairColour"], "faceUrl": FACE, "faceSha256": face_sha}
    assert bases == {"C_EUNHO_CHILD": {**row, "stateKey": "st_child"}, "C_EUNHO_COAT": {**row, "stateKey": "out_coat"}}
    faces_env(monkeypatch, pin=a_pin(crops=None))
    assert {k: (v["faceUrl"], v["faceSha256"], v["faceRefused"]) for k, v in (
        await S.list_bases("proj1", package())).items()} == {"C_EUNHO_CHILD": (None, None, S.NO_FACE),
                                                              "C_EUNHO_COAT": (None, None, S.NO_FACE)}
    p = package()
    p["lookup"]["C_EUNHO"]["approved"] = False
    assert await S.list_bases("proj1", p) == {}


@pytest.mark.asyncio
async def test_review_m1_the_page_gets_no_face_whose_bytes_changed_or_cannot_be_read(monkeypatch):
    faces_env(monkeypatch)

    async def other(url):
        return b"rewritten"

    changed = await S.list_bases("proj1", package(), download=other)
    assert {v["faceUrl"] for v in changed.values()} == {None}
    assert {v["faceRefused"] for v in changed.values()} == {S.BYTES_CHANGED}

    async def broken(url):
        raise OSError("gone")

    gone = await S.list_bases("proj1", package(), download=broken)
    assert {(v["faceUrl"], v["faceRefused"]) for v in gone.values()} == {(None, S.UNREADABLE)}


@pytest.mark.parametrize("age, foundation, records_on, on", [(True, True, True, True), (False, True, True, False),
                                                             (True, False, True, False), (True, True, False, False)])
def test_review_l3_the_page_rule_is_the_configs(monkeypatch, age, foundation, records_on, on):
    settings = get_settings()
    monkeypatch.setattr(settings, SWITCH, age)
    monkeypatch.setattr(settings, "rc3_step3_foundation_enabled", foundation)
    monkeypatch.setattr(settings, "rc3_step3_records_enabled", records_on)
    assert S.page_on(settings) is on


@pytest.mark.asyncio
async def test_a_pin_that_cannot_be_read_is_none(monkeypatch):
    class Broken:
        def document(self, path):
            raise RuntimeError("down")

    monkeypatch.setattr("app.services.firestore.get_db", lambda: Broken())
    assert await S.read_pin("proj1", "chr_eunho", "st_adult") is None
    assert await S.read_pin("proj1", "bad key", "st_adult") is None



@pytest.mark.asyncio
async def test_mutation_a_pin_is_read_from_its_own_document(monkeypatch):
    paths: list = []

    class Snap:
        def __init__(self, data):
            self.exists, self._data = data is not None, data

        def to_dict(self):
            return self._data if self.exists else {"a": "deleted document"}

    class Db:
        def __init__(self, data):
            self.data = data

        def document(self, path):
            paths.append(path)
            data = self.data

            class Doc:
                async def get(self):
                    return Snap(data)

            return Doc()

    monkeypatch.setattr("app.services.firestore.get_db", lambda: Db(a_pin()))
    assert await S.read_pin("proj1", "chr_eunho", "st_adult") == a_pin()
    assert paths == [f"projects/proj1/{P.COLLECTION}/{P.doc_id('chr_eunho', 'st_adult')}"]
    monkeypatch.setattr("app.services.firestore.get_db", lambda: Db(None))
    assert await S.read_pin("proj1", "chr_eunho", "st_adult") is None
    monkeypatch.setattr("app.services.firestore.get_db", lambda: Db(a_pin()))
    paths.clear()
    assert await S.read_pin("proj1", "bad key", "st_adult") is None and paths == []  # no key: no document is read


@pytest.mark.asyncio
async def test_mutation_the_page_reads_the_face_at_its_own_address(monkeypatch):
    faces_env(monkeypatch)
    asked: list = []

    async def only_the_face(url):
        asked.append(url)
        if url != FACE:
            raise OSError("not the face")
        return b"face-bytes"

    bases = await S.list_bases("proj1", package(), download=only_the_face)
    assert {v["faceUrl"] for v in bases.values()} == {FACE} and set(asked) == {FACE}


@pytest.mark.asyncio
async def test_mutation_ids_that_are_no_ids_are_left_out(monkeypatch):
    faces_env(monkeypatch)

    async def download(url):
        return b"face-bytes"

    out = await S.base_faces("proj1", package(), ["C_EUNHO_CHILD", 7, "", None], pins=None, names=None, room=2,
                             download=download)
    assert [t["scriptId"] for t in out["trace"]] == ["C_EUNHO_CHILD"]


# --- the keyframe, end to end (the CC-2 handler harness, offline) -----------------------------------------------------

AGE_FACE, AGE_SHEET = "https://cdn/mina/adult/face.png", "https://cdn/mina/adult/sheet.png"
MINA_TORSO = "https://cdn/mina/torso.png"


async def keyframe_with_age(monkeypatch, *, on=True, provider_max=None, face=True, hidden=False):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_rc4_cc2_handlers import FIXED, a_pin, keyframe

    reads = []

    def extra(state, box):
        monkeypatch.setattr(handler.settings, SWITCH, on)
        variant = {"schema": A.SCHEMA, "recordKey": "chr_m", "stateKey": "kid", "baseState": "adult",
                   "baseIds": ["C_MINA_ADULT"], "sharedAnchors": ["eyes", "skin", "face", "hairColour"]}
        monkeypatch.setattr(A, "variants", lambda package, ids=None: {
            i: variant for i in (ids or []) if i == "C_MINA"})
        monkeypatch.setattr(A, "base_face", lambda pin, package, v: (AGE_FACE, FIXED, AGE_SHEET) if face else None)

        async def read_pin(project_id, record_key, state_key):
            reads.append((record_key, state_key))
            return {"any": "pin"}

        monkeypatch.setattr(S, "read_pin", read_pin)
        if provider_max is not None:
            monkeypatch.setattr(handler, "_provider_max", lambda: provider_max)
        if hidden:  # D-1: the variant's identity record says its face is never shown
            async def records(runs, project_id):
                return {"C_MINA": {"inheritsFrom": None, "ageNote": "", "constraints": [{"kind": "face_hidden"}]}}

            monkeypatch.setattr(handler, "_identity_records", records)

    def torso_pin(ref):  # D-1: a face-hidden person is sent its approved neck-down crop alone (VIS-14)
        pin = a_pin(ref)
        for part in ("cut", "crops"):
            pin[part]["refs"]["torso"] = MINA_TORSO
            pin[part]["sha256"]["torso"] = FIXED
        return pin

    state, result, paid, _cuts, _box = await keyframe(monkeypatch, torso_pin if hidden else a_pin, extra)
    request = state.provider.requests[0][0] if state.provider.requests else None  # (request, api key)
    return state, result, request, reads


def _sent(state):
    return [r.get("imageRef") for r in state.runs.frame.get("references") or []]


@pytest.mark.asyncio
async def test_a_variants_keyframe_adds_its_base_face_labelled(monkeypatch, registered):
    state, result, request, reads = await keyframe_with_age(monkeypatch)
    assert result["status"] == "completed", state.queue.failures
    assert reads == [("chr_m", "adult")]
    labels = [label for label in request.reference_labels if label.endswith(A.ANCHOR_LABEL)]
    assert len(labels) == 1 and provider_text.find_ids(labels[0]) == []
    at = request.reference_labels.index(labels[0])
    assert request.reference_roles[at] == "sheet"
    assert AGE_FACE in _sent(state)
    assert state.runs.frame["factGate"]["status"] == "pass"
    assert state.runs.frame["ageAnchors"] == [{"scriptId": "C_MINA", "baseState": "adult", "sent": AGE_FACE}]


@pytest.mark.asyncio
async def test_off_a_keyframe_is_drawn_as_before(monkeypatch, registered):
    state, result, request, reads = await keyframe_with_age(monkeypatch, on=False)
    assert result["status"] == "completed" and reads == []
    assert not [label for label in request.reference_labels if A.ANCHOR_LABEL in label]
    assert "ageAnchors" not in state.runs.frame


@pytest.mark.asyncio
async def test_a_keyframe_with_no_room_or_no_approved_base_face_is_drawn_without_it(monkeypatch, registered):
    state, result, request, _ = await keyframe_with_age(monkeypatch, face=False)
    assert result["status"] == "completed" and not [x for x in request.reference_labels if A.ANCHOR_LABEL in x]
    assert state.runs.frame["ageAnchors"][0]["reason"] == S.NO_FACE
    state, result, request, _ = await keyframe_with_age(monkeypatch, provider_max=1)
    assert not [x for x in (request.reference_labels if request else []) if A.ANCHOR_LABEL in x]
    assert state.runs.frame["ageAnchors"][0]["reason"] == S.NO_ROOM


@pytest.mark.asyncio
async def test_d1_a_face_hidden_variants_keyframe_is_drawn_without_its_base_face(monkeypatch, registered):
    state, result, request, reads = await keyframe_with_age(monkeypatch, hidden=True)
    assert result["status"] == "completed", state.queue.failures
    assert MINA_TORSO in _sent(state)  # the variant is in the frame (its neck-down crop), so its age anchor is weighed
    assert reads == []
    assert not [x for x in (request.reference_labels if request else []) if A.ANCHOR_LABEL in x]
    assert AGE_FACE not in _sent(state)
    assert state.runs.frame["ageAnchors"] == [{"scriptId": "C_MINA", "baseState": "adult", "reason": S.FACE_HIDDEN}]


# --- the cast context (the Identity Pack as consumers get it) ---------------------------------------------------------

SCENES = {"S1": {"cast": [{"recordKey": "chr_eunho", "ids": ["C_EUNHO", "C_EUNHO_CHILD"], "approved": True,
                           "by": "line", "states": [], "rules": []}]}}


def test_off_the_cast_context_is_as_before():
    p = package(entry(facts={"shared.eyes": both("갈색 눈", "brown eyes")}))
    p["scenes"] = SCENES
    for profile in ("draw", "qa", "storyboard"):
        off = cast.project(p, ["C_EUNHO_CHILD"], "S1", profile)
        assert off == cast.project(p, ["C_EUNHO_CHILD"], "S1", profile, ages=False)
        assert "C_EUNHO_CHILD" in off["people"] and "ageBase" not in off["people"]["C_EUNHO_CHILD"]


def test_on_a_variant_carries_its_base_on_the_draw_and_qa_profiles_only():
    p = package(entry(facts={"shared.eyes": both("갈색 눈", "brown eyes")}))
    p["scenes"] = SCENES
    expected = {"baseState": "st_adult", "sharedAnchors": ["eyes", "skin", "face", "hairColour"]}
    for profile in cast.AGE_PROFILES:
        on = cast.project(p, ["C_EUNHO_CHILD", "C_EUNHO"], "S1", profile, ages=True)
        off = cast.project(p, ["C_EUNHO_CHILD", "C_EUNHO"], "S1", profile)
        assert on["people"]["C_EUNHO_CHILD"]["ageBase"] == expected
        assert "ageBase" not in on["people"]["C_EUNHO"]  # the base itself is no variant
        assert on["digest"] != off["digest"]  # what the projection says is in its digest
    for profile in set(cast.PROFILES) - set(cast.AGE_PROFILES):
        on = cast.project(p, ["C_EUNHO_CHILD"], "S1", profile, ages=True)
        assert on == cast.project(p, ["C_EUNHO_CHILD"], "S1", profile)


@pytest.mark.asyncio
async def test_the_service_passes_the_switch(monkeypatch):
    from app.services import rc4_cast_context as service
    from app.services import rc4_render_pins

    p = package(entry(facts={"shared.eyes": both("갈색 눈", "brown eyes")}))
    p["scenes"] = SCENES

    async def package_for(runs, project_id, run_id):
        return p, None

    seen = []
    real = cast.project
    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    monkeypatch.setattr(service.core, "project", lambda *a, **k: seen.append(k["ages"]) or real(*a, **k))
    refs = [{"assetId": "CHAR:C_EUNHO_CHILD", "imageRef": "x"}]
    await service.for_references(None, "p", "r", {}, "S1", refs, "draw")
    monkeypatch.setattr(get_settings(), SWITCH, True)
    await service.for_references(None, "p", "r", {}, "S1", refs, "draw")
    assert seen == [False, True]


# --- the identity list: the page's anchors and findings ---------------------------------------------------------------


class Runs:
    def __init__(self, records=None, crops=None):
        self.records, self.crops = records or {}, crops or {}

    async def list_identity_records(self, project_id):
        return self.records

    async def get_identity_crop(self, project_id, key):
        return self.crops.get(key)


def identity_env(monkeypatch, runs, built=(None, "off")):
    from app.api.routes import rc3_identity as route
    from app.core import rc3_identity
    from app.services import rc4_render_pins

    for name in ("rc3_identity_assets_enabled", "rc3_step3_foundation_enabled", "rc3_step3_records_enabled"):
        monkeypatch.setattr(get_settings(), name, True)

    async def sheets(project_id):
        return {"C_EUNHO": {"imageRef": "sheet_adult", "name": "은호"},
                "C_EUNHO_CHILD": {"imageRef": "sheet_child", "name": "은호"}}

    async def access(project_id, user):
        return None

    asked = []

    async def package_for(r, project_id, run_id):
        asked.append(run_id)
        return built

    monkeypatch.setattr(route, "_sheets", sheets)
    monkeypatch.setattr(route, "require_project_access", access)
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    keys = {"sheet_adult": rc3_identity.crop_key("sheet_adult"), "sheet_child": rc3_identity.crop_key("sheet_child")}
    return route, asked, keys


@pytest.mark.asyncio
async def test_off_the_identity_list_is_as_before(monkeypatch):
    runs = Runs(records={"C_EUNHO_CHILD": {"inheritsFrom": "C_EUNHO"}})
    route, asked, keys = identity_env(monkeypatch, runs)
    runs.crops = {keys["sheet_adult"]: {"eyeColour": "brown"}, keys["sheet_child"]: {"eyeColour": "blue"}}
    out = await route.get_rc3_identity("proj1", None, run_id="run00001")
    assert "variantBases" not in out and asked == []
    assert [f["code"] for f in out["findings"]] == ["VARIANT_EYE_COLOUR"] and "recordKey" not in out["findings"][0]


@pytest.mark.asyncio
async def test_review_l3_the_age_switch_without_the_records_page_keeps_the_list_as_before(monkeypatch):
    runs = Runs(records={"C_EUNHO_CHILD": {"inheritsFrom": "C_EUNHO"}})
    route, asked, keys = identity_env(monkeypatch, runs, built=(package(), None))
    runs.crops = {keys["sheet_adult"]: {"eyeColour": "brown"}, keys["sheet_child"]: {"eyeColour": "blue"}}
    monkeypatch.setattr(get_settings(), SWITCH, True)
    monkeypatch.setattr(get_settings(), "rc3_step3_records_enabled", False)
    out = await route.get_rc3_identity("proj1", None, run_id="run00001")
    assert "variantBases" not in out and asked == [] and [f["code"] for f in out["findings"]] == ["VARIANT_EYE_COLOUR"]


@pytest.mark.asyncio
async def test_on_the_identity_list_reads_the_runs_records_never_inherits_from(monkeypatch):
    runs = Runs(records={"C_EUNHO_CHILD": {"inheritsFrom": "C_SOMEONE_ELSE"}})
    route, asked, keys = identity_env(monkeypatch, runs, built=(package(), None))
    runs.crops = {keys["sheet_adult"]: {"eyeColour": "brown"}, keys["sheet_child"]: {"eyeColour": "blue"}}
    faces_env(monkeypatch)
    monkeypatch.setattr(get_settings(), SWITCH, True)
    out = await route.get_rc3_identity("proj1", None, run_id="run00001")
    assert asked == ["run00001"]
    assert out["variantBases"]["C_EUNHO_CHILD"]["baseId"] == "C_EUNHO"
    assert out["variantBases"]["C_EUNHO_CHILD"]["faceUrl"] == FACE
    assert out["findings"] == [{"entityId": "C_EUNHO_CHILD", "recordKey": "chr_eunho", "inheritsFrom": "C_EUNHO",
                                "code": A.VARIANT_EYES, "detail": "brown → blue"}]
    assert "variantBasesRefused" not in out
    assert out["records"] == runs.records  # mutation: the records travel with the list, on as off


@pytest.mark.asyncio
@pytest.mark.parametrize("run_id,built,why", [(None, None, "no_run"), ("bad id!", None, "no_run"),
                                              ("run00001", (None, "OFF"), "OFF")])
async def test_on_without_a_package_no_variant_is_anchored(monkeypatch, run_id, built, why):
    runs = Runs(records={"C_EUNHO_CHILD": {"inheritsFrom": "C_EUNHO"}})
    route, asked, _ = identity_env(monkeypatch, runs, built=built)
    monkeypatch.setattr(get_settings(), SWITCH, True)
    out = await route.get_rc3_identity("proj1", None, run_id=run_id)
    assert out["variantBases"] == {} and out["findings"] == [] and out["variantBasesRefused"] == why


@pytest.mark.asyncio
async def test_on_a_failed_read_leaves_the_list_readable(monkeypatch):
    from app.services import rc4_render_pins

    runs = Runs()
    route, _asked, _ = identity_env(monkeypatch, runs)
    monkeypatch.setattr(get_settings(), SWITCH, True)

    async def broken(*a):
        raise RuntimeError("down")

    monkeypatch.setattr(rc4_render_pins, "package_for", broken)
    out = await route.get_rc3_identity("proj1", None, run_id="run00001")
    assert out["variantBases"] == {} and out["variantBasesRefused"] == "read_failed" and len(out["rows"]) == 2
    assert out["findings"] == [] and out["records"] == runs.records  # mutation: the page's keys are all there


# --- the import: an inheritsFrom link is a suggested answer only ------------------------------------------------------


@pytest.mark.parametrize("on", [False, True])
def test_an_inherits_from_link_is_at_most_a_suggested_answer_never_a_link(on):
    from tests.test_rc3_step3_import import A as GLOSSARY_A
    from tests.test_rc3_step3_import import B, cards_for, run, state_key, where_key

    props, _ = cards_for(GLOSSARY_A)
    identity = {"C_EUNHO_CHILD": {"inheritsFrom": "C_BAEK_EUNHO_PRESENT", "ageNote": "8세"}}
    plan = run(B, cards=props, identity=identity, age_variants=on)
    off = run(B, cards=props, identity=identity)
    (question,) = (q for q in plan["questions"] if q["question"]["ids"][0]["id"] == "C_EUNHO_CHILD")
    base = where_key(plan, "C_BAEK_EUNHO_PRESENT")
    hint = {"recordKey": base, "stateKey": state_key(plan, "C_BAEK_EUNHO_PRESENT"), "why": "identity_base"}
    if on:
        hint["suggested"] = {"answer": "same", "recordKey": base, "states": {"C_EUNHO_CHILD": None}}
    assert question["hints"] == [hint]
    # only a suggestion: what the plan writes is exactly what it writes without the switch
    assert {k: v for k, v in plan.items() if k != "questions"} == {k: v for k, v in off.items() if k != "questions"}
    assert all("C_EUNHO_CHILD" not in str(r) for r in plan["requests"] if r["kind"] in ("link", "approve"))


@pytest.mark.parametrize("foundation, records_on, switch, said", [(True, True, True, True), (True, True, False, False),
                                                                   (False, True, True, False),
                                                                   (True, False, True, False)])
def test_the_config_says_age_variants_only_where_records_can_be_read(monkeypatch, foundation, records_on, switch, said):
    import asyncio

    from app.api.routes import rc3_approvals
    from tests.test_rc3_step3_records_routes import OWNER_USER

    settings = get_settings()
    monkeypatch.setattr(settings, "rc3_step3_foundation_enabled", foundation)
    monkeypatch.setattr(settings, "rc3_step3_records_enabled", records_on)
    monkeypatch.setattr(settings, SWITCH, switch)
    answer = asyncio.run(rc3_approvals.rc3_config(OWNER_USER))
    assert ("ageVariants" in answer) is said and (not said or answer["ageVariants"] is True)


def test_the_cc12_code_calls_no_model():
    for path in (APP / "core" / "rc4_age_variants.py", APP / "services" / "rc4_age_variants.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | {
            n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        assert not {m for m in imported if any(w in m for w in ("provider", "gemini", "openai", "seedance", "http"))}


@pytest.mark.parametrize("value, on", [(True, True), (False, False), (1, False)])
def test_mutation_the_first_records_read_the_switch_itself(monkeypatch, value, on):
    from types import SimpleNamespace

    from app.services import rc3_step3_first_records as first

    monkeypatch.setattr("app.config.get_settings", lambda: SimpleNamespace(rc4_age_variants_enabled=value))
    assert first._age_variants() is on


@pytest.mark.asyncio
@pytest.mark.parametrize("sequential, neighbour, reserve", [(False, False, 0), (True, False, 1), (False, True, 2),
                                                            (True, True, 2)])
async def test_mutation_the_base_face_gets_only_the_room_every_other_picture_leaves(monkeypatch, registered, sequential,
                                                                                   neighbour, reserve):
    from app.workers.handlers import rc3_frame_generation as handler

    rooms: list = []
    real = S.base_faces

    async def spy(*args, **kwargs):
        rooms.append(kwargs["room"])
        return await real(*args, **kwargs)

    monkeypatch.setattr(S, "base_faces", spy)
    monkeypatch.setattr(handler.settings, "rc3_sequential_keyframes_enabled", sequential)
    monkeypatch.setattr(handler.settings, "rc3_neighbour_redraw_enabled", neighbour)
    state, result, request, _ = await keyframe_with_age(monkeypatch, provider_max=20)
    assert result["status"] == "completed", state.queue.failures
    others = len(request.reference_labels) - 1  # every picture sent but the base face: style, references, text cards
    assert rooms == [20 - others - reserve]
