"""Audit P3.2: the series canon in RC3, and the cross-episode evaluation."""

from types import SimpleNamespace

import pytest

from app.core import rc3_canon, rc3_profiles, rc3_series_eval
from app.prompts.rc3_templates import (
    ACTIVE_RC3_ADAPTATION_SCRIPT_CANON_PROMPT,
    ACTIVE_RC3_STORY_UNDERSTANDING_CANON_PROMPT,
)
from app.services import rc3_series_assets as series_service
from app.workers.handlers import rc3_script_generation as script_handler

ENTRIES = [
    {"id": "C_NARIN_PRESENT", "type": "CHARACTER", "name": "나린", "description": ""},
    {"id": "C_EUNHO", "type": "CHARACTER", "name": "백은호", "description": ""},
    {"id": "C_EXTRA", "type": "CHARACTER", "name": "행인", "description": ""},
    {"id": "L_HOME", "type": "LOCATION", "name": "집", "description": ""},
]
MASTERS = [
    {"id": "m-narin", "name": "나린", "aliases": [], "role": "lead", "identitySheetRef": "https://cdn/narin.png",
     "fixedAttributes": [
         {"category": "appearance", "attributeName": "hair", "value": "long straight black hair", "evidenceStatus": "source"},
         {"category": "age", "value": "17", "evidenceStatus": "ai_proposed"},
         {"category": "appearance", "attributeName": "eyes", "value": ""},
     ],
     "relationships": [{"targetCharacterId": "m-eunho", "relationshipType": "childhood friend", "evidenceStatus": "source"},
                       {"targetCharacterId": "m-gone", "relationshipType": "sister"}]},
    {"id": "m-eunho", "name": "Baek Eunho", "aliases": ["백 은호"], "canonicalIds": ["C_EUNHO"], "role": "lead"},
    {"id": "m-other", "name": "Someone else", "identitySheetRef": "https://cdn/other.png"},
]


# --- canon rows and offers -----------------------------------------------------------------


def test_masters_match_this_episodes_ids_and_keep_the_evidence():
    rows = rc3_canon.rows(MASTERS, ENTRIES)
    assert [(r["id"], r["masterId"]) for r in rows] == [("C_NARIN_PRESENT", "m-narin"), ("C_EUNHO", "m-eunho")]
    narin = rows[0]
    assert narin["facts"] == [
        {"kind": "appearance / hair", "value": "long straight black hair", "evidence": "source"},
        {"kind": "age", "value": "17", "evidence": "ai_proposed"},
    ]
    assert narin["relationships"] == [{"to": "C_EUNHO", "type": "childhood friend", "evidence": "source"}]
    assert "ai_proposed" in rc3_canon.CANON_RULE and "series_canon" in rc3_canon.CANON_RULE


def test_a_masters_identity_sheet_is_offered_only_for_an_undrawn_id():
    offers = rc3_canon.sheet_offers(MASTERS, ENTRIES, drawn=set())
    assert [(o["entityId"], o["source"], o["docId"]) for o in offers] == [("C_NARIN_PRESENT", "canon", "m-narin")]
    assert rc3_canon.sheet_offers(MASTERS, ENTRIES, drawn={"C_NARIN_PRESENT"}) == []


def test_the_canon_prompts_add_the_rule_to_01_and_02():
    assert ACTIVE_RC3_STORY_UNDERSTANDING_CANON_PROMPT.render().endswith(rc3_canon.CANON_RULE)
    assert ACTIVE_RC3_ADAPTATION_SCRIPT_CANON_PROMPT.render().endswith(rc3_canon.CANON_RULE)


@pytest.mark.asyncio
async def test_the_script_handler_reads_the_canon_and_fails_open(monkeypatch):
    from app.workers.handlers import rc3_voices

    class Runs:
        async def get_project(self, project_id):
            return {"seriesId": "s1"}

    async def masters(series_id):
        return MASTERS if series_id == "s1" else []

    glossary = [{"variants": [{"id": e["id"], "type": e["type"], "name": e["name"]}]} for e in ENTRIES]
    monkeypatch.setattr(script_handler, "get_rc3_run_service", lambda: Runs())
    monkeypatch.setattr(rc3_voices, "load_masters", masters)
    monkeypatch.setattr(script_handler.rc3_script, "glossary_entries", lambda g: ENTRIES)
    rows = await script_handler._series_canon(SimpleNamespace(id="j", project_id="p"), glossary)
    assert [r["id"] for r in rows] == ["C_NARIN_PRESENT", "C_EUNHO"]

    class Broken:
        async def get_project(self, project_id):
            raise RuntimeError("down")

    monkeypatch.setattr(script_handler, "get_rc3_run_service", lambda: Broken())
    assert await script_handler._series_canon(SimpleNamespace(id="j", project_id="p"), glossary) == []


@pytest.mark.asyncio
async def test_using_a_canon_offer_creates_a_linked_character_sheet(monkeypatch):
    copies = []

    class Runs:
        async def entity_index(self, project_id):
            return {"seriesId": "s1", "projects": ["ep1"], "keys": {"ep1": {}}}

        async def list_character_props(self, project_id):
            return []

        async def list_object_props(self, project_id):
            return []

        async def list_backgrounds(self, project_id):
            return []

        async def create_sheet_copy(self, project_id, kind, data, doc_id=None):
            copies.append((project_id, kind, data, doc_id))
            return "new"

    class Glossary:
        async def get_data(self, project_id):
            return {"glossary": []}

    from app.services import firestore
    from app.workers.handlers import rc3_voices

    async def masters(series_id):
        return MASTERS

    monkeypatch.setattr(series_service, "get_rc3_run_service", lambda: Runs())
    monkeypatch.setattr(firestore, "get_id_converter_service", lambda: Glossary())
    monkeypatch.setattr(rc3_voices, "load_masters", masters)
    monkeypatch.setattr(series_service.get_settings(), "rc3_series_canon_enabled", True)
    import app.core.rc3_script as rc3_script

    monkeypatch.setattr(rc3_script, "glossary_entries", lambda g: ENTRIES)
    view, _ = await series_service.view("ep1")
    assert [(o["entityId"], o.get("source")) for o in view["offers"]] == [("C_NARIN_PRESENT", "canon")]
    used = await series_service.use("ep1", "C_NARIN_PRESENT", None, "m-narin", "uid")
    _, kind, data, _ = copies[0]
    assert used["newDocId"] == "new" and kind == "character"
    assert (data["name"], data["designSheetImageRef"], data["masterCharacterId"], data["identitySheetSource"]) == (
        "C_NARIN_PRESENT", "https://cdn/narin.png", "m-narin", "series"
    )


# --- cross-episode evaluation --------------------------------------------------------------


INDEX = {
    "projects": ["ep1", "ep2", "ep3"],
    "keys": {
        "ep1": {"C_NARIN": "C:narin", "L_HOME": "L:home", "C_ONCE": "C:once"},
        "ep2": {"C_NARIN_ADULT": "C:narin", "L_HOUSE": "L:home"},
        "ep3": {"C_NARIN": "C:narin", "L_HOME": "L:home"},
    },
}


def sheets():
    def char(i, image):
        return {"id": i, "name": i, "designSheetImageRef": image}

    def place(i, image, source=None):
        return {"id": i, "matchedLocationId": i, "angles": [{"imageRef": image}], **({"seriesSource": source} if source else {})}

    return {
        "ep1": {"characters": [char("C_NARIN", "n1")], "items": [], "places": [place("L_HOME", "h1")]},
        "ep2": {"characters": [char("C_NARIN_ADULT", "n2")], "items": [],
                "places": [place("L_HOUSE", "h1", {"imageRef": "h1"})]},
        "ep3": {"characters": [char("C_NARIN", "n2")], "items": [], "places": [place("L_HOME", "h3")]},
    }


def test_the_series_report_measures_identity_places_and_voices():
    profiles = [{"docId": "v-narin", "variantIds": ["C_NARIN", "C_NARIN_ADULT"]}]
    report = rc3_series_eval.evaluate(INDEX, sheets(), profiles, {"n1": [1.0, 0.0], "n2": [0.8, 0.6]})
    by_key = {r["entityKey"]: r for r in report["entities"]}
    narin = by_key["C:narin"]
    assert narin["episodes"] == [1, 2, 3] and narin["withSheet"] == 3
    assert narin["identitySimilarity"] == pytest.approx((0.8 + 1.0) / 2)  # n1→n2 by face, n2→n2 the same image
    assert narin["voiceContinuous"] is True
    home = by_key["L:home"]
    assert (home["reused"], home["pairs"]) == (1, 2)
    assert "C:once" not in by_key
    assert report["summary"] == {
        "episodes": 3, "recurring": 2, "identitySimilarityMean": pytest.approx(0.9), "identityMeasured": 1,
        "placeReuseRate": 0.5, "placePairs": 2, "voiceContinuity": 1.0, "voiceCharacters": 1,
    }


def test_unmeasured_faces_and_split_voices_are_reported_as_such():
    profiles = [{"docId": "v1", "variantIds": ["C_NARIN"]}, {"docId": "v2", "variantIds": ["C_NARIN_ADULT"]}]
    report = rc3_series_eval.evaluate(INDEX, sheets(), profiles)
    narin = next(r for r in report["entities"] if r["entityKey"] == "C:narin")
    assert narin["identitySimilarity"] == 1.0  # only the identical pair counts without embeddings
    assert narin["voices"] == ["v1", "v2", "v1"] and narin["voiceContinuous"] is False
    assert rc3_series_eval.cosine([1, 0], [0, 1]) == 0.0 and rc3_series_eval.cosine(None, [1]) is None


def test_rc3_v4_turns_on_the_series_canon():
    assert rc3_profiles.PROFILES["rc3.v4"]["rc3_series_canon_enabled"] is True
