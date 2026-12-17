"""CC-6 (character consistency audit 2026-12-11, G-04; ``rc4_video_plan_look_enabled``): the video plan (06) describes
each character by its approved Step 3 look (C-12's words), not by the Korean sheet description.

- the pure step (``app/core/rc4_video_plan_look.py``): only character assets with a usable approved look change, and
  only their ``description``; IDs, order, other assets and the input are untouched; a refused answer changes nothing;
- the words are C-12's, built from a real Step 3 package (``tests/rc4_e04_support.py``) through the real builder;
- ``rc3_video.video_payload``: no ``assets`` argument is byte-identical;
- the 06 handler, driven with its own test harness: off, nothing is read and the request is as before; on, 06 is sent
  the record look and the plan records which versions it came from; a refused read leaves the request as before.

Offline and $0: the provider and every store are faked.
"""

from __future__ import annotations

import copy
import json

import pytest

from app.config import get_settings
from app.core import rc3_video
from app.core import rc4_sheet_from_record as sheet_core
from app.core import rc4_video_plan_look as L  # noqa: N812 - the module under test
from app.services import rc4_render_pins
from app.services import rc4_video_plan_look as plan_service
from tests.test_rc3_video_request_handler import (  # noqa: F401 - env: fixture
    PREFIX,
    _process,
    env,
    generation_reply,
)
from tests.test_rc4_e04_planning import package

SWITCH = "rc4_video_plan_look_enabled"

NARIN = {"asset_id": "CHAR:C_NARIN", "entity_ref": "C_NARIN", "state_ref": "C_NARIN", "kind": "character",
         "description": "긴 검은 머리, 흰 셔츠", "design_origin": "sheet", "source_refs": []}
EUNHO = {**NARIN, "asset_id": "CHAR:C_EUNHO", "entity_ref": "C_EUNHO", "state_ref": "C_EUNHO", "description": "키 큼"}
ROOM = {"asset_id": "BG:L_ROOM", "entity_ref": "L_ROOM", "kind": "background", "description": "작은 원룸"}
PHONE = {"asset_id": "ITEM:I_PHONE", "entity_ref": "I_PHONE", "kind": "item", "description": "휴대폰"}
ASSETS = [ROOM, NARIN, PHONE, EUNHO]


def answer(looks=None, refused=None):
    return sheet_core.answer(refused=refused, found=looks or {})


def look(text, key="chr_narin", state="age_adult", version=3):
    return {"text": text, "source": {"id": "x", "recordKey": key, "stateKey": state, "version": version,
                                     "digest": "d", "faceHiddenBy": []}}


# --- the pure step ------------------------------------------------------------------------------------------------------


def test_the_switch_is_off_by_default_and_in_no_profile():
    from app.config import Settings
    from app.core import rc3_profiles

    assert Settings.model_fields[SWITCH].default is False
    assert all(SWITCH not in p for p in rc3_profiles.PROFILES.values())


def test_only_a_character_with_an_approved_look_changes_and_only_its_description():
    before = copy.deepcopy(ASSETS)
    out, record = L.with_record_looks(ASSETS, answer({"C_NARIN": look("female; age early 20s; hair black, long.")}))
    record["sent"][0].pop("sceneVaries")
    assert ASSETS == before  # the Direction's assets are never changed
    assert [a["asset_id"] for a in out] == [a["asset_id"] for a in ASSETS]
    assert out[1] == {**NARIN, "description": "female; age early 20s; hair black, long."}
    assert out[0] is ROOM and out[2] is PHONE and out[3] is EUNHO
    assert record == {"schema": L.SCHEMA, "refused": None, "language": "en",
                      "sent": [{"assetId": "CHAR:C_NARIN", "id": "C_NARIN", "recordKey": "chr_narin",
                                "stateKey": "age_adult", "version": 3}],
                      "kept": [{"assetId": "CHAR:C_EUNHO", "id": "C_EUNHO", "reason": "no_record"}]}


@pytest.mark.parametrize("text", ["", "   ", None, 7])
def test_a_look_with_no_words_keeps_the_description(text):
    out, record = L.with_record_looks([NARIN], answer({"C_NARIN": {"text": text, "source": {}}}))
    assert out == [NARIN] and record["sent"] == []
    assert record["kept"] == [{"assetId": "CHAR:C_NARIN", "id": "C_NARIN", "reason": L.NO_IDENTITY_WORDS}]


def test_a_refused_answer_changes_nothing_even_with_looks():
    refused = {**answer({"C_NARIN": look("x.")}), "refused": "NOT_OPTED_IN"}
    out, record = L.with_record_looks(ASSETS, refused)
    assert out == ASSETS and record["refused"] == "NOT_OPTED_IN" and record["sent"] == []


def test_a_look_for_an_id_that_is_not_a_character_asset_is_never_used():
    out, record = L.with_record_looks([ROOM, PHONE], answer({"L_ROOM": look("x."), "I_PHONE": look("y.")}))
    assert out == [ROOM, PHONE] and record["sent"] == [] and record["kept"] == []


def test_assets_that_are_not_maps_pass_through():
    out, _ = L.with_record_looks(["odd", NARIN], answer({"C_NARIN": look("x.")}))
    assert out[0] == "odd" and out[1]["description"] == "x."


def test_the_words_are_c12s_from_a_real_package():
    built = package()
    found, _fallback = sheet_core.looks_of(built)
    assert found, "the QA-S1 episode has approved looks"
    script_id = sorted(found)[0]
    asset = {**NARIN, "asset_id": f"CHAR:{script_id}", "entity_ref": script_id}
    out, record = L.with_record_looks([asset], sheet_core.answer(found=found))
    assert out[0]["description"] == found[script_id]["text"]
    assert record["sent"][0]["recordKey"] == found[script_id]["source"]["recordKey"]
    assert record["sent"][0]["version"] == found[script_id]["source"]["version"]


# --- the payload --------------------------------------------------------------------------------------------------------


def _payload_args():
    from tests.test_rc3_video_request_handler import BRIEF, DIRECTION, SCRIPT, STORYBOARD

    run = {"script": SCRIPT}
    direction_doc = {"direction": DIRECTION, "assets": ASSETS}
    plan = {"jobs": [{"job_id": "VJ-SH1", "shot_ids": [DIRECTION["shots"][0]["shot_id"]]}]}
    return run, direction_doc, STORYBOARD, BRIEF, plan


def test_no_assets_argument_is_byte_identical():
    args = _payload_args()
    before = rc3_video.video_payload(*args)
    assert before["assets"] is ASSETS
    assert json.dumps(rc3_video.video_payload(*args, assets=None), ensure_ascii=False) == json.dumps(before,
                                                                                                     ensure_ascii=False)
    replaced = [{**NARIN, "description": "x."}]
    got = rc3_video.video_payload(*args, assets=replaced)
    assert got["assets"] is replaced and list(got) == list(before)


# --- the 06 handler -----------------------------------------------------------------------------------------------------


def _wire(monkeypatch, env, *, on, reply):  # noqa: F811 - env is the harness fixture
    env.runs.direction["assets"] = copy.deepcopy(ASSETS)
    calls = []

    async def plan_looks_for(runs, project_id, run_id, scene_ids):
        calls.append((project_id, run_id, list(scene_ids)))
        return reply

    monkeypatch.setattr(get_settings(), SWITCH, on)
    monkeypatch.setattr(plan_service, "plan_looks_for", plan_looks_for)
    return calls


@pytest.mark.asyncio
async def test_off_06_is_sent_the_sheet_descriptions_and_nothing_is_read(env, monkeypatch):  # noqa: F811
    calls = _wire(monkeypatch, env, on=False, reply=answer({"C_NARIN": look("x.")}))
    await _process(env, [generation_reply()])
    sent = env.uploads[PREFIX]["request"]["user"]
    assert sent["assets"] == ASSETS and calls == []
    assert not any("videoPlanLook" in w for w in env.runs.writes)


@pytest.mark.asyncio
async def test_on_06_is_sent_the_approved_look_and_the_plan_records_it(env, monkeypatch):  # noqa: F811
    calls = _wire(monkeypatch, env, on=True, reply=answer({"C_NARIN": look("female; hair black, long.")}))
    await _process(env, [generation_reply()])
    sent = env.uploads[PREFIX]["request"]["user"]
    assert [a["asset_id"] for a in sent["assets"]] == [a["asset_id"] for a in ASSETS]
    assert sent["assets"][1]["description"] == "female; hair black, long."
    assert sent["assets"][3]["description"] == "키 큼"
    assert env.runs.direction["assets"] == ASSETS  # the stored Direction is untouched
    assert [c[:2] for c in calls] == [("proj-1", "run-1")]
    assert calls[0][2] and all(isinstance(s, str) for s in calls[0][2])  # the plan's scenes, each once
    assert len(calls[0][2]) == len(set(calls[0][2]))
    record = next(w["videoPlanLook"] for w in env.runs.writes if "videoPlanLook" in w)
    assert record["sent"][0]["id"] == "C_NARIN"
    assert record["kept"] == [{"assetId": "CHAR:C_EUNHO", "id": "C_EUNHO", "reason": "no_record"}]


@pytest.mark.asyncio
async def test_on_a_refused_read_sends_the_request_as_before_and_says_why(env, monkeypatch):  # noqa: F811
    _wire(monkeypatch, env, on=True, reply=answer(refused="NOT_OPTED_IN"))
    await _process(env, [generation_reply()])
    assert env.uploads[PREFIX]["request"]["user"]["assets"] == ASSETS
    record = next(w["videoPlanLook"] for w in env.runs.writes if "videoPlanLook" in w)
    assert record["refused"] == "NOT_OPTED_IN" and record["sent"] == []


# --- review fixes (M-1, M-2, L-2, L-3) ----------------------------------------------------------------------------------


def test_m1_a_character_whose_look_changes_in_a_planned_scene_is_sent_its_identity_only():
    built = package()
    base = L.plan_looks(built, set(), [])["looks"]
    assert "navy school uniform" in base["C_HAYUN"]["text"] and base["C_HAYUN"]["sceneVaries"] is False
    every = L.plan_looks(built, set(), sorted(built["scenes"]))["looks"]
    hayun = every["C_HAYUN"]
    assert hayun["sceneVaries"] is True  # the raincoat is applied by paragraph in one scene
    assert "uniform" not in hayun["text"] and "raincoat" not in hayun["text"] and "black" in hayun["text"]
    assert every["C_MIRA"]["sceneVaries"] is False and "green apron" in every["C_MIRA"]["text"]


def test_m1_a_scene_outside_the_plan_changes_nothing():
    built = package()
    scenes = sorted(built["scenes"])
    rain = [s for s in scenes if L.plan_looks(built, set(), [s])["looks"]["C_HAYUN"]["sceneVaries"]]
    assert rain and len(rain) < len(scenes)
    others = [s for s in scenes if s not in rain]
    assert L.plan_looks(built, set(), others)["looks"]["C_HAYUN"]["sceneVaries"] is False


def test_m1_identity_only_hides_the_face_where_it_is_hidden():
    built = package()
    found = L.plan_looks(built, {"C_HAYUN"}, sorted(built["scenes"]))["looks"]["C_HAYUN"]
    assert found["sceneVaries"] is True and "eyes" not in found["text"] and "face" not in found["text"]


def test_m1_the_record_says_which_characters_vary():
    built = package()
    assets = [{**NARIN, "asset_id": "CHAR:C_HAYUN", "entity_ref": "C_HAYUN"},
              {**NARIN, "asset_id": "CHAR:C_MIRA", "entity_ref": "C_MIRA"}]
    _out, record = L.with_record_looks(assets, L.plan_looks(built, set(), sorted(built["scenes"])))
    assert {s["id"]: s["sceneVaries"] for s in record["sent"]} == {"C_HAYUN": True, "C_MIRA": False}


def test_l2_an_alias_asset_of_the_same_sheet_gets_the_same_words():
    alias = {**NARIN, "asset_id": "CHAR:C_NARIN_OLD", "entity_ref": "C_NARIN_OLD", "description": "옛 이름"}
    other = {**NARIN, "asset_id": "CHAR:C_SOMEONE", "entity_ref": "C_SOMEONE", "description": "다른 사람"}
    sources = {"CHAR:C_NARIN": {"docId": "p1"}, "CHAR:C_NARIN_OLD": {"docId": "p1"}, "CHAR:C_SOMEONE": {"docId": "p2"}}
    out, record = L.with_record_looks([NARIN, alias, other], answer({"C_NARIN": look("x.")}), sources)
    assert [a["description"] for a in out] == ["x.", "x.", "다른 사람"]
    assert record["sent"][1]["aliasOf"] == "C_NARIN" and "aliasOf" not in record["sent"][0]
    assert record["kept"] == [{"assetId": "CHAR:C_SOMEONE", "id": "C_SOMEONE", "reason": "no_record"}]
    # Without sources, an alias keeps its description.
    out, _ = L.with_record_looks([NARIN, alias], answer({"C_NARIN": look("x.")}))
    assert out[1]["description"] == "옛 이름"


def test_l3_kept_says_why():
    fallback = [{"id": "C_EUNHO", "reason": "not_approved"}]
    _out, record = L.with_record_looks([EUNHO], sheet_core.answer(found={}, fallback=fallback))
    assert record["kept"] == [{"assetId": "CHAR:C_EUNHO", "id": "C_EUNHO", "reason": "not_approved"}]
    _out, record = L.with_record_looks([EUNHO], answer(refused="OFF"))
    assert record["kept"][0]["reason"] == "refused"


class _Runs:
    def __init__(self, identity=None, error=None):
        self.identity, self.error = identity or {}, error

    async def list_identity_records(self, project_id):
        if self.error:
            raise self.error
        return self.identity


@pytest.mark.asyncio
async def test_m2_the_service_never_raises(monkeypatch):
    async def raising(*a):
        raise RuntimeError("gate broke")

    monkeypatch.setattr(rc4_render_pins, "package_for", raising)
    assert (await plan_service.plan_looks_for(_Runs(), "p", "r", []))["refused"] == sheet_core.BUILD_FAILED

    async def refused(*a):
        return None, "NOT_OPTED_IN"

    monkeypatch.setattr(rc4_render_pins, "package_for", refused)
    assert (await plan_service.plan_looks_for(_Runs(), "p", "r", []))["refused"] == "NOT_OPTED_IN"

    async def built(*a):
        return package(), None

    monkeypatch.setattr(rc4_render_pins, "package_for", built)
    got = await plan_service.plan_looks_for(_Runs(error=RuntimeError("x")), "p", "r", [])
    assert got["refused"] == sheet_core.IDENTITY_UNREADABLE
    got = await plan_service.plan_looks_for(_Runs(), "p", "r", [])
    assert got["refused"] is None and "C_HAYUN" in got["looks"]

    def broken(*a):
        raise ValueError("bad package")

    monkeypatch.setattr(L, "plan_looks", broken)
    assert (await plan_service.plan_looks_for(_Runs(), "p", "r", []))["refused"] == sheet_core.BUILD_FAILED


@pytest.mark.asyncio
async def test_m2_the_handler_with_a_failed_read_sends_the_request_as_before(env, monkeypatch):  # noqa: F811
    async def raising(*a):
        raise RuntimeError("gate broke")

    env.runs.direction["assets"] = copy.deepcopy(ASSETS)
    monkeypatch.setattr(get_settings(), SWITCH, True)
    monkeypatch.setattr(rc4_render_pins, "package_for", raising)
    await _process(env, [generation_reply()])
    assert env.uploads[PREFIX]["request"]["user"]["assets"] == ASSETS
    record = next(w["videoPlanLook"] for w in env.runs.writes if "videoPlanLook" in w)
    assert record["refused"] == sheet_core.BUILD_FAILED


def _synthetic():
    """One person: eyes and hair on the person, a uniform on the age state, a by-ID cape state over it."""
    entry = {"recordKey": "chr_a", "kind": "person", "version": 2, "digest": "d", "omitted": [],
             "facts": {"shared.eyes": {"en": "grey"}, "states.age.hairColour": {"en": "red"},
                       "states.age.outfit": {"en": "a uniform"}, "states.cape.accessories[0]": {"en": "a cape"}},
             "states": {"age": {"kind": "age", "ageCategory": "young_adult", "modifies": None, "appliesTo": None},
                        "cape": {"kind": "outfit", "ageCategory": None, "modifies": "age", "appliesTo": "by_id"}},
             "visibility": {}}
    return {"entries": {"chr_a": entry},
            "lookup": {"C_A": {"recordKey": "chr_a", "stateKey": "cape", "approved": True}},
            "notApproved": [], "scenes": {}}


def test_m1_identity_words_keep_the_base_age_state_and_drop_the_face_only_where_hidden(monkeypatch):
    pkg = _synthetic()
    # The base age state's hair and the person's eyes; no uniform (costume) and no cape (the by-ID state's accessory).
    assert L._identity_text(pkg, "C_A", face_hidden=False) == "hair red; eyes grey."
    assert L._identity_text(pkg, "C_A", face_hidden=True) == "hair red."


def test_m1_a_face_hidden_in_one_planned_scene_hides_it_in_the_identity_words(monkeypatch):
    pkg = _synthetic()
    base = {"C_A": {"text": "base words.", "source": {"recordKey": "chr_a", "stateKey": "cape", "version": 2,
                                                       "faceHiddenBy": []}}}
    monkeypatch.setattr(L.sheet, "looks_of", lambda package, hidden: (copy.deepcopy(base), []))

    def look_of(package, script_id, scene_id, face_hidden=False):
        if scene_id == "SC_DARK":
            return {"parts": {"hairColour": "red", "eyes": "grey"}, "faceHidden": True}, {}
        return None, {"reason": "not_in_scene"}

    monkeypatch.setattr(L.looks, "look_of", look_of)
    got = L.plan_looks(pkg, set(), ["SC_DARK"])["looks"]["C_A"]
    assert got["sceneVaries"] is True and "grey" not in got["text"] and "red" in got["text"]
    assert L.plan_looks(pkg, set(), ["SC_OTHER"])["looks"]["C_A"]["text"] == "base words."


@pytest.mark.asyncio
async def test_the_service_passes_who_hides_a_face(monkeypatch):
    from app.core import rc3_identity

    async def built(*a):
        return package(), None

    monkeypatch.setattr(rc4_render_pins, "package_for", built)
    runs = _Runs(identity={"C_HAYUN": {"constraints": [{"kind": rc3_identity.FACE_HIDDEN}]}})
    got = await plan_service.plan_looks_for(runs, "p", "r", [])
    assert "source" in got["looks"]["C_HAYUN"]["source"]["faceHiddenBy"]


@pytest.mark.asyncio
async def test_l2_the_handler_gives_an_alias_the_words_of_its_sheet(env, monkeypatch):  # noqa: F811
    alias = {**NARIN, "asset_id": "CHAR:C_NARIN_OLD", "entity_ref": "C_NARIN_OLD", "description": "옛 이름"}
    _wire(monkeypatch, env, on=True, reply=answer({"C_NARIN": look("x.")}))
    env.runs.direction["assets"] = [NARIN, alias]
    env.runs.direction["assetSources"] = {"CHAR:C_NARIN": {"docId": "p1"}, "CHAR:C_NARIN_OLD": {"docId": "p1"}}
    await _process(env, [generation_reply()])
    assert [a["description"] for a in env.uploads[PREFIX]["request"]["user"]["assets"]] == ["x.", "x."]
