"""CC-4 cast context: tests for the survivors of the Phase B mutation campaign (cast-core, cast-service, on ef6ecdf8a),
mapped to the code after the Phase B review fixes. Each test names the survivors it kills.

Invented data only (the C-06 tests' QA-S1 records, built through the Step 3 store). Offline and $0.
"""

from __future__ import annotations

import hashlib
import json

import pytest

from app.core import rc4_cast_context as C  # noqa: N812 - the module under test
from app.services import rc4_cast_context as svc
from app.services import rc4_render_pins
from tests import test_rc4_cc2_approved_crops as cc2
from tests import test_rc4_render_c06_approved_look as c06

SHEET_REF = {"assetId": "CHAR:C_HAYUN", "imageRef": cc2.IMAGE}
FACE_REF = {"assetId": "CHAR:C_HAYUN", "imageRef": cc2.FACE, "crop": "face", "sheetImageRef": cc2.IMAGE}


@pytest.fixture
def package():
    """A fresh copy each test may change; built outside any event loop (the Step 3 store's test double runs its own)."""
    return json.loads(json.dumps(c06.package("approved")))


def _entry(package):
    return package["entries"][package["lookup"]["C_HAYUN"]["recordKey"]]


def _state(package):
    return _entry(package)["states"][package["lookup"]["C_HAYUN"]["stateKey"]]


def _digest(body):
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


# --- core: the stored names -----------------------------------------------------------------------------------------------


def test_the_stored_schema_and_reasons_are_pinned(package):
    """cast-core L61 'rc4.cast_context.v1', L81 'no_approved_person', L203/L227 'schema'; cast-service L23 'read_failed'.
    Stored in every castContext: a renamed constant would change what consumers have already written."""
    assert C.SCHEMA == "rc4.cast_context.v1" and C.NO_PERSON == "no_approved_person"
    assert svc.READ_FAILED == "read_failed"
    assert C.project(package, ["C_HAYUN"], "SC1", "naming")["schema"] == "rc4.cast_context.v1"
    assert C.of_sent(package, "storyboard", ["C_HAYUN"], "t")["schema"] == "rc4.cast_context.v1"
    assert C.person(package, "C_NOBODY", "SC1", "naming") == (None, {"id": "C_NOBODY", "reason": "no_approved_person"})


# --- core: display texts ----------------------------------------------------------------------------------------------------


def test_the_state_label_is_the_states_own_label(package):
    """cast-core L145 'states', both L145 Or swapped, L147 'stateLabel', L147 'label'."""
    person, _ = C.person(package, "C_HAYUN", "SC1", "naming")
    assert person["stateLabel"] == {"en": "teenage"} and person["name"] == {"ko": "하윤"}


def test_a_display_text_keeps_only_its_non_empty_string_forms(package):
    """cast-core L102 comprehension filter -> True, L102 And swapped, L103 None, L100 If test -> False, L101 None."""
    _state(package)["label"] = {"en": "teenage", "ko": "", "de": 3}
    assert C.person(package, "C_HAYUN", "SC1", "naming")[0]["stateLabel"] == {"en": "teenage"}
    _state(package)["label"] = {"ko": ""}
    assert C.person(package, "C_HAYUN", "SC1", "naming")[0]["stateLabel"] is None  # nothing left: None, never {} or ""
    del _state(package)["label"]
    assert C.person(package, "C_HAYUN", "SC1", "naming")[0]["stateLabel"] is None  # no text at all: None
    _state(package)["label"] = "teenage"
    assert C.person(package, "C_HAYUN", "SC1", "naming")[0]["stateLabel"] is None  # not a {ko, en} text


def test_the_label_is_the_english_display_name_or_the_id(package):
    """cast-core L159 Or swapped (now L170: ``(found["name"] or {}).get(LOOK_LANGUAGE)``)."""
    _entry(package)["display"] = {"ko": "하윤", "en": "Hayun"}
    assert C.person(package, "C_HAYUN", "SC1", "draw")[0]["label"] == "Hayun"
    del _entry(package)["display"]
    person, _ = C.person(package, "C_HAYUN", "SC1", "draw")
    assert person["name"] is None and person["label"] == "C_HAYUN"


# --- core: the look facts ---------------------------------------------------------------------------------------------------


def test_qa_carries_skin_apparent_age_and_accessories(package):
    """cast-core L65 'skin', L65 'apparentAge', L66 'accessories' (fields the base test record does not state)."""
    facts = _entry(package)["facts"]
    facts["shared.skin"] = {"ko": "흰 피부", "en": "pale"}
    facts["shared.apparentAge"] = {"ko": "열여섯 살쯤", "en": "about 16"}
    facts["shared.accessories[0]"] = {"ko": "은반지", "en": "a silver ring"}
    qa, _ = C.person(package, "C_HAYUN", "SC1", "qa")
    assert qa["anchors"] == {"hairColour": "black", "eyes": "dark brown", "skin": "pale",
                             "marks": "a thin scar on the chin", "apparentAge": "about 16", "build": "slim"}
    assert qa["costume"] == {"outfit": "school uniform", "accessories": "a silver ring"}


def test_draw_carries_the_approved_height(package):
    """cast-core L158 Or swapped (now L166: ``looks.height_of(package or {}, ...)``)."""
    _entry(package)["facts"]["shared.height"] = {"ko": "160 cm", "en": "160 cm"}
    assert C.person(package, "C_HAYUN", "SC1", "draw")[0]["height"] == "160 cm"


# --- core: who is left out --------------------------------------------------------------------------------------------------


def test_a_person_with_no_voice_facts_still_has_a_naming_context_but_no_voice_context(package):
    """cast-core L162 If test -> True, both L162 In->NotIn (now L177); L164 If test -> False, L164 None, L165 return
    None, L165 None, L165 'id', L165 'reason' (now L179-L180). A state key the approved version does not hold: naming
    still names the person (no state label), the voice facts cannot be read, so the voice profile leaves the person out."""
    package["lookup"]["C_HAYUN"]["stateKey"] = "st_missing"
    naming, source = C.person(package, "C_HAYUN", "SC1", "naming")
    assert naming is not None and naming["stateLabel"] is None and source["stateKey"] == "st_missing"
    assert C.person(package, "C_HAYUN", None, "voice") == (None, {"id": "C_HAYUN", "reason": "no_approved_person"})
    out = C.project(package, ["C_HAYUN"], None, "voice")
    assert out["people"] == {} and out["left"] == [{"id": "C_HAYUN", "reason": "no_approved_person"}]


def test_a_person_with_no_look_is_left_out_with_the_looks_reason(package):
    """cast-core L151 None (now L159: ``return None, source``)."""
    assert C.person(package, "C_HAYUN", "SC9", "draw") == (None, {"id": "C_HAYUN", "reason": "no_scene"})
    out = C.project(package, ["C_HAYUN"], "SC9", "draw")
    assert out["people"] == {} and out["versions"] == {}
    assert out["left"] == [{"id": "C_HAYUN", "reason": "no_scene"}]


def test_project_reads_only_non_empty_string_ids(package):
    """cast-core L192 comprehension filter -> True, L192 And swapped (now L207)."""
    out = C.project(package, ["C_HAYUN", ""], "SC1", "naming")
    assert list(out["people"]) == ["C_HAYUN"] and out["left"] == []
    out = C.project(package, ["C_HAYUN", 5, None], "SC1", "naming")
    assert list(out["people"]) == ["C_HAYUN"] and out["left"] == []


# --- core: pictures ---------------------------------------------------------------------------------------------------------


def test_a_malformed_crop_decision_is_no_approved_crop(package):
    """cast-core L117 IfExp test -> True, L117 None: a pin whose crop decision is not a document has no approved crops,
    so no crop bytes are read from it (and reading them must not fail)."""
    pin = {"imageRef": cc2.IMAGE, "sha256": cc2.SHA, "crops": ["not a decision"]}
    out = C.project(package, ["C_HAYUN"], "SC1", "draw", pins={"CHAR:C_HAYUN": pin},
                    sent={"C_HAYUN": [SHEET_REF, FACE_REF]})
    assert out["people"]["C_HAYUN"]["pictures"] == [
        {"kind": "face", "imageRef": cc2.FACE, "sha256": None},
        {"kind": "sheet", "imageRef": cc2.IMAGE, "sha256": cc2.SHA}]


# --- core: the digest of what a consumer was sent ---------------------------------------------------------------------------


def test_the_sent_digest_is_of_sorted_keys_and_the_text_as_written(package):
    """cast-core L226 True, L226 False (now L244): ``sort_keys=True, ensure_ascii=False``."""
    sent = {"b": "하윤의 모습", "a": 1}
    out = C.of_sent(package, "storyboard", ["C_HAYUN"], sent, {"SC1": ["C_HAYUN"]})
    body = {"profile": "storyboard", "people": ["C_HAYUN"], "left": [], "versions": out["versions"],
            "scenes": {"SC1": ["C_HAYUN"]}, "sent": sent}
    assert out["digest"] == _digest(body)
    assert C.of_sent(package, "storyboard", ["C_HAYUN"], {"a": 1, "b": "하윤의 모습"},
                     {"SC1": ["C_HAYUN"]})["digest"] == out["digest"]  # the order a dict was written in never counts


# --- service: the references a request sends --------------------------------------------------------------------------------


def test_sent_of_groups_each_persons_char_references():
    """cast-service sent_of (now L42-L46): L42 return None, L38 Or swapped, L39 IfExp -> True/False, L39 Or swapped,
    L39 'assetId', L40 If -> True/False, L40 And swapped, L40 'CHAR:' (both), L41 call dropped, L41 'CHAR:'."""
    mira = {"assetId": "CHAR:C_MIRA", "imageRef": "https://cdn/mira.png"}
    refs = [SHEET_REF, {"assetId": "BG:L12"}, FACE_REF, {"assetId": "CHAR:"}, {"assetId": None}, {}, "not a reference",
            mira]
    assert svc.sent_of(refs) == {"C_HAYUN": [SHEET_REF, FACE_REF], "C_MIRA": [mira]}
    assert svc.sent_of(None) == {} and svc.sent_of([]) == {}


# --- service: a context that cannot be built -------------------------------------------------------------------------------


class _Logger:
    def __init__(self):
        self.warnings = []

    def warning(self, message, *args, **kwargs):
        self.warnings.append((message, args, kwargs))


async def _broken(runs, project_id, run_id):
    raise RuntimeError("down")


@pytest.mark.asyncio
async def test_a_failed_reference_context_is_logged_with_its_trace(monkeypatch):
    """cast-service L68 call dropped, L68 '[RC4-CAST] the cast context of ', ' could not be built', True (now L102)."""
    log = _Logger()
    monkeypatch.setattr(svc, "logger", log)
    monkeypatch.setattr(rc4_render_pins, "package_for", _broken)
    out = await svc.for_references(None, "p", "r", None, "SH7", [], "draw")
    assert out == {"schema": "rc4.cast_context.v1", "profile": "draw", "refused": "read_failed"}
    assert log.warnings == [("[RC4-CAST] the cast context of SH7 could not be built", (), {"exc_info": True})]


@pytest.mark.asyncio
async def test_a_failed_sent_context_is_refused_in_full_and_logged(monkeypatch):
    """cast-service L88 'schema', L88 'profile' (now L122); L87 call dropped, its message constants and True (now
    L121)."""
    log = _Logger()
    monkeypatch.setattr(svc, "logger", log)
    monkeypatch.setattr(rc4_render_pins, "package_for", _broken)
    out = await svc.for_sent(None, "p", "r7", "storyboard", [], None)
    assert out == {"schema": "rc4.cast_context.v1", "profile": "storyboard", "refused": "read_failed"}
    assert log.warnings == [("[RC4-CAST] the cast context of run r7 could not be built", (), {"exc_info": True})]


@pytest.mark.asyncio
async def test_a_failed_voice_context_is_logged(monkeypatch):
    """cast-service L108 call dropped, '[RC4-CAST] the voice context of run ', ' could not be built', True (now L142)."""
    from app.core import rc4_record_voice

    def broken(speaker):
        raise RuntimeError("down")

    log = _Logger()
    monkeypatch.setattr(svc, "logger", log)
    monkeypatch.setattr(rc4_record_voice, "of", broken)
    out = await svc.for_voices(None, "p", "r7", [{"speaker": "C_HAYUN"}])
    assert out == {"schema": "rc4.cast_context.v1", "profile": "voice", "refused": "read_failed"}
    assert log.warnings == [("[RC4-CAST] the voice context of run r7 could not be built", (), {"exc_info": True})]


@pytest.mark.asyncio
async def test_a_speaker_that_is_not_an_id_is_never_considered(monkeypatch, package):
    """cast-service L102 comprehension filter -> True, L102 And swapped (now L136): a line whose speaker is not a
    string ID has no speaker to record, so a clip with only such lines has no voice context."""
    async def package_for(runs, project_id, run_id):
        return package, None

    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    assert await svc.for_voices(None, "p", "r", [{"speaker": 5, "text": "a"}]) is None
