"""Phase B mutation survivors, CC-6 video plan look (campaigns plan-look-core and plan-look-service on ef6ecdf8a).

Each test closes one or more surviving mutants of ``app/core/rc4_video_plan_look.py`` or
``app/services/rc4_video_plan_look.py``; the classification is in
``docs/audit/character-identity-2026-12-11/phaseB/survivors/plan-look.md``.

Invented data only; offline and $0.
"""

from __future__ import annotations

import copy
import logging

import pytest

from app.core import rc4_sheet_from_record as sheet_core
from app.core import rc4_video_plan_look as L  # noqa: N812 - the module under test
from app.services import rc4_render_pins
from app.services import rc4_video_plan_look as plan_service
from tests.test_rc4_cc6_video_plan_look import EUNHO, NARIN, _Runs, _synthetic, answer, look
from tests.test_rc4_e04_planning import package

SERVICE_LOGGER = "app.services.rc4_video_plan_look"


def _rainy(*, facts=None, visibility=None):
    """One person, C_A: grey eyes on the person, red hair and a uniform on the age state; a raincoat applied by
    paragraph in SC_RAIN (an outfit state over the age state). SC_DRY has the person with no state of its own."""
    entry = {"recordKey": "chr_a", "kind": "person", "version": 4, "digest": "d", "omitted": [],
             "facts": facts if facts is not None else {
                 "shared.eyes": {"en": "grey"}, "states.age.hairColour": {"en": "red"},
                 "states.age.outfit": {"en": "a uniform"}, "states.rain.outfit": {"en": "a raincoat"}},
             "states": {"age": {"kind": "age", "ageCategory": "young_adult", "modifies": None, "appliesTo": None},
                        "rain": {"kind": "outfit", "ageCategory": None, "modifies": "age", "appliesTo": "moments"}},
             "visibility": visibility or {}}
    return {"entries": {"chr_a": entry},
            "lookup": {"C_A": {"recordKey": "chr_a", "stateKey": "age", "approved": True}},
            "notApproved": [],
            "scenes": {"SC_DRY": {"cast": [{"recordKey": "chr_a"}]},
                       "SC_RAIN": {"cast": [{"recordKey": "chr_a", "states": ["rain"]}]}}}


# --- constants a stored record carries ------------------------------------------------------------------------------


def test_the_stored_record_names_its_schema_and_the_no_identity_reason_literally():
    # L38, L41: the plan stores these strings; a reader of an old plan matches them as written.
    assert L.SCHEMA == "rc4.video_plan_look.v1"
    assert L.NO_IDENTITY_WORDS == "no_identity_words"
    _out, record = L.with_record_looks([NARIN], answer({"C_NARIN": {"text": "", "source": {}}}))
    assert record["schema"] == "rc4.video_plan_look.v1"
    assert record["kept"] == [{"assetId": "CHAR:C_NARIN", "id": "C_NARIN", "reason": "no_identity_words"}]


# --- _identity_text -------------------------------------------------------------------------------------------------


def test_identity_text_of_an_unknown_id_is_none_and_never_raises():
    # L50 (test -> False: None.get raises), L51 (return '' instead of None).
    pkg = _synthetic()
    assert L._identity_text(pkg, "C_NOBODY", face_hidden=False) is None
    pkg["entries"]["chr_a"]["states"]["cape"] = None  # a state that is not a map
    assert L._identity_text(pkg, "C_A", face_hidden=False) is None


def test_identity_text_with_a_fact_in_no_look_language_is_none():
    # L56 (return '' instead of None): parts_of gives no parts when a fact has neither an English nor a Korean form.
    pkg = _synthetic()
    pkg["entries"]["chr_a"]["facts"]["shared.eyes"] = {"ja": "灰色"}
    assert L._identity_text(pkg, "C_A", face_hidden=False) is None
    # Owner decision 2026-12-19: a value typed in Korean only is sent as typed, never the whole look dropped.
    pkg["entries"]["chr_a"]["facts"]["shared.eyes"] = {"ko": "회색"}
    assert "회색" in L._identity_text(pkg, "C_A", face_hidden=False)


def test_identity_text_with_only_a_gender_or_only_costume_is_none():
    # L58 (test -> False gives "female." or "."), L59 (return '' instead of None).
    pkg = _synthetic()
    pkg["entries"]["chr_a"]["facts"] = {"shared.gender": {"en": "female"}}
    assert L._identity_text(pkg, "C_A", face_hidden=False) is None
    pkg["entries"]["chr_a"]["facts"] = {"shared.gender": {"en": "female"}, "shared.eyes": {"en": "grey"}}
    assert L._identity_text(pkg, "C_A", face_hidden=True) is None  # the eyes go with the face
    pkg["entries"]["chr_a"]["facts"] = {"states.age.outfit": {"en": "a uniform"},
                                        "states.cape.accessories[0]": {"en": "a cape"}}
    assert L._identity_text(pkg, "C_A", face_hidden=False) is None
    # A gender with one more word is identity words.
    pkg["entries"]["chr_a"]["facts"] = {"shared.gender": {"en": "female"}, "shared.eyes": {"en": "grey"}}
    assert L._identity_text(pkg, "C_A", face_hidden=False) == "female; eyes grey."


def test_phaseb_pl1_a_varying_look_of_a_gender_and_costume_keeps_the_sheet_description():
    """PHASEB-PL-1 (found by the Phase B mutation follow-up, fixed): the gender-only check (GEN-R-M2) was made on the parts
    with the costume still in, so a gender with a scene-varying costume sent 'female.' in place of the sheet's words."""
    pkg = _rainy(facts={"shared.gender": {"en": "female"}, "states.age.outfit": {"en": "a uniform"},
                        "states.rain.outfit": {"en": "a raincoat"}})
    answered = L.plan_looks(pkg, set(), ["SC_RAIN"])
    assert answered["looks"]["C_A"]["sceneVaries"] is True
    asset = {**NARIN, "asset_id": "CHAR:C_A", "entity_ref": "C_A"}
    out, record = L.with_record_looks([asset], answered)
    assert out == [asset] and record["sent"] == []  # the sheet description is kept; nothing claimed as sent
    assert L._identity_text(pkg, "C_A", face_hidden=False) is None


def test_phaseb_pl1_a_gender_with_only_a_costume_has_no_identity_words():
    # ``held`` is never in a record's composed look (only C-06's shot hand-over adds it), so its exclusion in
    # _identity_text, kept for parity with looks.body(costume=False), is equivalent on this path.
    for field in ("accessories", "outfit"):
        pkg = _synthetic()
        pkg["entries"]["chr_a"]["facts"] = {"shared.gender": {"en": "female"}, f"shared.{field}": {"en": "a lantern"}}
        assert L._identity_text(pkg, "C_A", face_hidden=False) is None, field
    pkg = _synthetic()
    pkg["entries"]["chr_a"]["facts"] = {"shared.gender": {"en": "female"}, "shared.outfit": {"en": "a coat"},
                                        "shared.eyes": {"en": "grey"}}
    assert L._identity_text(pkg, "C_A", face_hidden=False) == "female; eyes grey."  # more than a gender: said


def test_identity_text_reads_the_ids_own_state_over_its_base():
    # L53 constant 'states.' of the ID's own layer: a by-ID transformation changes the hair, which is identity.
    pkg = _synthetic()
    pkg["entries"]["chr_a"]["facts"]["states.cape.hairColour"] = {"en": "silver"}
    assert L._identity_text(pkg, "C_A", face_hidden=False) == "hair silver; eyes grey."


def test_identity_text_of_a_state_that_modifies_nothing_has_no_base_layer():
    # L53 (IfExp test -> True, and 'is not None' -> "is not ''"): with no base, no 'states.None' layer is read.
    pkg = _synthetic()
    pkg["lookup"]["C_A"]["stateKey"] = "age"
    pkg["entries"]["chr_a"]["facts"]["states.None.build"] = {"en": "slim"}
    assert L._identity_text(pkg, "C_A", face_hidden=False) == "hair red; eyes grey."


# --- plan_looks -----------------------------------------------------------------------------------------------------


def test_plan_looks_a_face_shown_in_the_scene_does_not_make_the_look_vary():
    # L72 (in -> not in): the scene look is asked with the face hidden only for an ID whose face is hidden.
    pkg = _rainy()
    got = L.plan_looks(pkg, set(), ["SC_DRY"])["looks"]["C_A"]
    assert got["sceneVaries"] is False and got["text"] == "hair red; eyes grey; wearing a uniform."
    got = L.plan_looks(pkg, {"C_A"}, ["SC_DRY"])["looks"]["C_A"]
    assert got["sceneVaries"] is False and got["text"] == "hair red; wearing a uniform."


def test_plan_looks_identity_only_when_the_raincoat_scene_is_planned():
    pkg = _rainy()
    got = L.plan_looks(pkg, set(), ["SC_DRY", "SC_RAIN"])["looks"]["C_A"]
    assert got["sceneVaries"] is True and got["text"] == "hair red; eyes grey."


def test_plan_looks_a_face_hidden_on_the_sheet_by_a_rule_stays_hidden_in_the_identity_words():
    # L70 ('faceHiddenBy' -> 'x', 'source' -> 'x', 'or' -> 'and'): the sheet's own reason to hide the face counts even
    # when no planned scene hides it.
    pkg = _rainy(visibility={"mask": {"scope": "always"}})
    found = L.plan_looks(pkg, set(), ["SC_RAIN"])["looks"]["C_A"]
    assert found["source"]["faceHiddenBy"] == [sheet_core.BY_RULE]
    assert found["sceneVaries"] is True and found["text"] == "hair red."


def test_plan_looks_a_varying_look_with_only_costume_has_no_words_and_keeps_the_sheet_description():
    # L80 ('' -> 'x'), and L58 test -> False through the plan: nothing is left without the costume.
    pkg = _rainy(facts={"states.age.outfit": {"en": "a uniform"}, "states.rain.outfit": {"en": "a raincoat"}})
    answered = L.plan_looks(pkg, set(), ["SC_RAIN"])
    assert answered["looks"]["C_A"]["sceneVaries"] is True and answered["looks"]["C_A"]["text"] == ""
    asset = {**NARIN, "asset_id": "CHAR:C_A", "entity_ref": "C_A"}
    out, record = L.with_record_looks([asset], answered)
    assert out == [asset] and record["sent"] == []
    assert record["kept"] == [{"assetId": "CHAR:C_A", "id": "C_A", "reason": "no_identity_words"}]


# --- with_record_looks ----------------------------------------------------------------------------------------------


def test_a_fallback_item_that_is_not_a_map_is_skipped():
    # L92 (comprehension filter -> True: 'junk'.get raises).
    fallback = ["junk", {"id": "C_EUNHO", "reason": "not_approved"}]
    _out, record = L.with_record_looks([EUNHO], sheet_core.answer(found={}, fallback=fallback))
    assert record["kept"] == [{"assetId": "CHAR:C_EUNHO", "id": "C_EUNHO", "reason": "not_approved"}]


def test_a_script_id_that_is_not_a_string_is_never_given_a_look():
    # L95 (IfExp test -> True): only a string entity_ref is looked up.
    odd = {**NARIN, "asset_id": "CHAR:5", "entity_ref": 5}
    out, record = L.with_record_looks([odd], answer({5: look("x.")}))
    assert out == [odd] and out[0]["description"] == NARIN["description"] and record["sent"] == []


# --- the service's warnings -----------------------------------------------------------------------------------------


def _warnings(caplog):
    return [r for r in caplog.records if r.name == SERVICE_LOGGER]


@pytest.mark.asyncio
async def test_an_unreadable_identity_record_is_logged_with_its_traceback(monkeypatch, caplog):
    # L31 (call dropped; message constants; exc_info True -> False).
    async def built(*a):
        return copy.deepcopy(package()), None

    monkeypatch.setattr(rc4_render_pins, "package_for", built)
    with caplog.at_level(logging.WARNING, logger=SERVICE_LOGGER):
        got = await plan_service.plan_looks_for(_Runs(error=RuntimeError("store down")), "p", "run-7", [])
    assert got["refused"] == sheet_core.IDENTITY_UNREADABLE
    [record] = _warnings(caplog)
    assert record.levelno == logging.WARNING
    assert record.getMessage() == "[RC4-PLAN-LOOK] the identity records of run run-7 could not be read"
    assert record.exc_info and record.exc_info[0] is RuntimeError


@pytest.mark.asyncio
async def test_looks_that_cannot_be_made_are_logged_with_the_traceback(monkeypatch, caplog):
    # L35 (call dropped; message constants; exc_info True -> False).
    async def raising(*a):
        raise RuntimeError("gate broke")

    monkeypatch.setattr(rc4_render_pins, "package_for", raising)
    with caplog.at_level(logging.WARNING, logger=SERVICE_LOGGER):
        got = await plan_service.plan_looks_for(_Runs(), "p", "run-8", [])
    assert got["refused"] == sheet_core.BUILD_FAILED
    [record] = _warnings(caplog)
    assert record.levelno == logging.WARNING
    assert record.getMessage() == "[RC4-PLAN-LOOK] the plan looks of run run-8 could not be made"
    assert record.exc_info and record.exc_info[0] is RuntimeError
