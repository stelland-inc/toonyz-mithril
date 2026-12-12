"""CC-4 (``rc4_cast_context_enabled``): the cast context per consumer profile, its digest, the job's one package, and
the keyframe's and clip's ``castContext``.

Invented data only (the C-06 tests' QA-S1 records, built through the Step 3 store). Offline and $0.
"""

from __future__ import annotations

import inspect
import json

import pytest

from app.config import get_settings
from app.core import rc4_cast_context as C  # noqa: N812 - the module under test
from app.services import rc4_cast_context as svc
from app.services import rc4_render_pins
from tests import test_rc4_cc2_approved_crops as cc2
from tests import test_rc4_fact_gate_step6 as _step6
from tests import test_rc4_render_c06_approved_look as c06

SWITCH = "rc4_cast_context_enabled"
registered = _step6.registered  # the shared fixture (offline handlers), bound by name


def built(name="approved"):
    return c06.package(name)


@pytest.fixture
def approved_package():
    """Built outside the test's event loop (the Step 3 store's test double runs its own)."""
    return built()


def age(package):
    return package["lookup"]["C_HAYUN"]["stateKey"]


# --- the switch ------------------------------------------------------------------------------------------------------------


def test_the_switch_is_off_by_default_and_in_no_profile():
    from app.config import Settings
    from app.core import rc3_profiles

    assert Settings.model_fields[SWITCH].default is False
    assert all(SWITCH not in profile for profile in rc3_profiles.PROFILES.values())


# --- the profiles ----------------------------------------------------------------------------------------------------------


def test_each_profile_is_a_fixed_field_list_and_planning_is_not_offered():
    assert {name: (list(fields), pictures) for name, (fields, pictures) in C.PROFILES.items()} == {
        "naming": (["scriptId", "recordKey", "stateKey", "name", "stateLabel"], False),
        "storyboard": (["scriptId", "recordKey", "stateKey", "name", "stateLabel", "anchorLine", "costumeLine",
                        "faceHidden"], False),
        "draw": (["scriptId", "recordKey", "stateKey", "name", "stateLabel", "anchorLine", "costumeLine", "faceHidden",
                  "height", "label"], True),
        "clip": (["scriptId", "recordKey", "stateKey", "name", "stateLabel", "anchorLine", "costumeLine", "faceHidden",
                  "label"], True),
        "video_plan": (["scriptId", "recordKey", "stateKey", "name", "stateLabel", "anchorLine", "costumeLine"], False),
        "qa": (["scriptId", "recordKey", "stateKey", "name", "anchors", "costume", "faceHidden"], True),
        "voice": (["scriptId", "recordKey", "stateKey", "gender", "ageCategory"], False),
    }
    assert C.NOT_OFFERED == "planning" and "planning" not in C.PROFILES  # CD-61: Direction keeps behaviour only
    for bad in ("planning", "everything", ""):
        with pytest.raises(C.UnknownProfileError):
            C.project(built(), ["C_HAYUN"], "SC1", bad)
        with pytest.raises(C.UnknownProfileError):
            C.person(built(), "C_HAYUN", "SC1", bad)


@pytest.mark.parametrize("profile", sorted(C.PROFILES))
def test_a_projection_carries_only_its_profiles_fields(profile):
    context = C.project(built(), ["C_HAYUN", "C_MIRA"], "SC1", profile)
    fields, pictures = C.PROFILES[profile]
    person = context["people"]["C_HAYUN"]
    assert set(person) == set(fields) | ({"pictures"} if pictures else set())
    assert [x["id"] for x in context["left"]] == ["C_MIRA"]  # not approved: no context
    if not pictures:
        assert "pictures" not in json.dumps(context)


def test_the_text_of_a_look_split_into_anchors_and_costume():
    package = built()
    person, source = C.person(package, "C_HAYUN", "SC1", "draw")
    assert person["anchorLine"] == "hair black, long, tied back; eyes dark brown; build slim; a thin scar on the chin"
    assert person["costumeLine"] == "wearing school uniform"
    assert person["faceHidden"] is False and person["name"] == package["entries"][source["recordKey"]]["display"]
    assert person["label"] == (person["name"].get("en") or "C_HAYUN") and person["height"] is None
    assert source == {"id": "C_HAYUN", "recordKey": package["lookup"]["C_HAYUN"]["recordKey"], "stateKey": age(package),
                      "version": package["entries"][source["recordKey"]]["version"],
                      "digest": package["entries"][source["recordKey"]]["digest"]}
    qa, _ = C.person(package, "C_HAYUN", "SC1", "qa")
    assert qa["anchors"] == {"hairColour": "black", "eyes": "dark brown", "marks": "a thin scar on the chin",
                             "build": "slim"}
    assert qa["costume"] == {"outfit": "school uniform"}


def test_a_hidden_face_says_no_face_anchor():
    person, _ = C.person(built("veiled"), "C_HAYUN", "SC1", "qa")
    assert person["faceHidden"] is True and "eyes" not in person["anchors"] and "marks" not in person["anchors"]
    draw, _ = C.person(built(), "C_HAYUN", "SC1", "draw", face_hidden=True)
    assert "eyes" not in draw["anchorLine"] and draw["faceHidden"] is True


def test_who_has_no_context_says_why():
    package = built()
    assert C.person(package, "C_NOBODY", "SC1", "naming") == (None, {"id": "C_NOBODY", "reason": C.NO_PERSON})
    assert C.person(package, "C_MIRA", "SC1", "naming")[1]["reason"] == C.NO_PERSON
    assert C.person(package, "C_HAYUN", "SC9", "draw")[1]["reason"] == "no_scene"  # C-06's reason, for a look profile
    assert C.person(package, "C_HAYUN", "SC9", "naming")[0]["scriptId"] == "C_HAYUN"  # naming needs no scene
    assert C.person(None, "C_HAYUN", "SC1", "naming")[1]["reason"] == C.NO_PERSON


def test_the_voice_profile_is_cc7s_facts():
    from app.core import rc4_record_voice as voice

    package = built()
    person, _ = C.person(package, "C_HAYUN", None, "voice")
    facts = voice.speaker_facts(package, "C_HAYUN")
    assert person == {"scriptId": "C_HAYUN", "recordKey": facts["recordKey"], "stateKey": facts["stateKey"],
                      "gender": facts["gender"], "ageCategory": facts["ageCategory"]}


def test_the_label_says_the_age_only_when_the_record_stands_at_two_ages(monkeypatch):
    from app.core import rc4_record_names

    package = built()
    monkeypatch.setattr(rc4_record_names, "age_words", lambda p: {"C_HAYUN": "child"})
    person, _ = C.person(package, "C_HAYUN", "SC1", "draw")
    assert person["label"].endswith(" (child)")


# --- pictures: what the request sent (review M-2) ---------------------------------------------------------------------------


SHEET_REF = {"assetId": "CHAR:C_HAYUN", "imageRef": cc2.IMAGE}
FACE_REF = {"assetId": "CHAR:C_HAYUN", "imageRef": cc2.FACE, "crop": "face", "sheetImageRef": cc2.IMAGE}
BODY_REF = {"assetId": "CHAR:C_HAYUN", "imageRef": cc2.BODY, "crop": "body", "sheetImageRef": cc2.IMAGE}


def test_picture_profiles_carry_what_was_sent_with_the_pins_bytes(approved_package):
    pins = {"CHAR:C_HAYUN": cc2.pinned_with_crops()}
    draw = C.project(approved_package, ["C_HAYUN"], "SC1", "draw", pins=pins,
                     sent={"C_HAYUN": [FACE_REF, BODY_REF]})["people"]["C_HAYUN"]
    assert draw["pictures"] == [{"kind": "body", "imageRef": cc2.BODY, "sha256": cc2.CROP_SHA[cc2.BODY]},
                                {"kind": "face", "imageRef": cc2.FACE, "sha256": cc2.CROP_SHA[cc2.FACE]}]
    # the approved torso crop was not sent: it is not recorded (a hidden face would get only the torso)
    sheet = C.project(approved_package, ["C_HAYUN"], "SC1", "clip", pins=pins, sent={"C_HAYUN": [SHEET_REF]})
    assert sheet["people"]["C_HAYUN"]["pictures"] == [{"kind": "sheet", "imageRef": cc2.IMAGE, "sha256": cc2.SHA}]
    qa = C.project(approved_package, ["C_HAYUN"], "SC1", "qa", pins=pins, sent={"C_HAYUN": [SHEET_REF, FACE_REF]})
    assert [p["kind"] for p in qa["people"]["C_HAYUN"]["pictures"]] == ["face"]  # qa: crops only


def test_a_picture_no_pin_records_has_no_bytes(approved_package):
    state_sheet = {"assetId": "CHAR:C_HAYUN", "imageRef": "https://cdn/hurt.png"}
    unapproved_face = {**FACE_REF, "imageRef": "https://cdn/auto/face.png"}
    out = C.project(approved_package, ["C_HAYUN"], "SC1", "draw", pins={"CHAR:C_HAYUN": cc2.pinned_with_crops()},
                    sent={"C_HAYUN": [state_sheet, unapproved_face, "not a reference", {"assetId": "CHAR:C_HAYUN"}]})
    assert out["people"]["C_HAYUN"]["pictures"] == [
        {"kind": "face", "imageRef": "https://cdn/auto/face.png", "sha256": None},
        {"kind": "sheet", "imageRef": "https://cdn/hurt.png", "sha256": None}]
    no_pin = C.project(approved_package, ["C_HAYUN"], "SC1", "draw", sent={"C_HAYUN": [SHEET_REF]})
    assert no_pin["people"]["C_HAYUN"]["pictures"] == [{"kind": "sheet", "imageRef": cc2.IMAGE, "sha256": None}]
    nothing = C.project(approved_package, ["C_HAYUN"], "SC1", "draw")
    assert nothing["people"]["C_HAYUN"]["pictures"] == []


# --- the digest (review M-3) -----------------------------------------------------------------------------------------------


def test_the_digest_is_of_everything_the_projection_says(approved_package):
    package = approved_package
    one = C.project(package, ["C_HAYUN", "C_MIRA"], "SC1", "draw")
    assert C.project(package, ["C_MIRA", "C_HAYUN", "C_HAYUN"], "SC1", "draw")["digest"] == one["digest"]
    changes = [
        C.project(package, ["C_HAYUN", "C_MIRA"], "SC1", "clip"),  # another profile
        C.project(package, ["C_HAYUN"], "SC1", "draw"),  # nobody left out
        C.project(package, ["C_HAYUN", "C_MIRA"], "SC1", "draw", face_hidden={"C_HAYUN"}),  # a hidden face
        C.project(package, ["C_HAYUN", "C_MIRA"], "SC1", "draw", sent={"C_HAYUN": [SHEET_REF]}),  # pictures sent
        C.project(package, ["C_HAYUN", "C_MIRA"], "SC1", "draw", pins={"CHAR:C_HAYUN": cc2.pinned_with_crops()},
                  sent={"C_HAYUN": [SHEET_REF]}),  # their bytes
    ]
    assert len({one["digest"], *(c["digest"] for c in changes)}) == 1 + len(changes)
    key = package["lookup"]["C_HAYUN"]["recordKey"]
    reapproved = json.loads(json.dumps(package))
    reapproved["entries"][key]["version"] += 1
    reapproved["entries"][key]["digest"] = "another"
    assert C.project(reapproved, ["C_HAYUN", "C_MIRA"], "SC1", "draw")["digest"] != one["digest"]
    other_scene = json.loads(json.dumps(package))
    other_scene["scenes"]["SC2"] = other_scene["scenes"]["SC1"]
    assert C.project(other_scene, ["C_HAYUN", "C_MIRA"], "SC2", "draw")["digest"] != one["digest"]  # the scene
    assert one["versions"] == {key: {"version": package["entries"][key]["version"],
                                     "digest": package["entries"][key]["digest"]}}
    assert one["sceneId"] == "SC1"


def test_the_digest_can_be_made_again_from_what_is_stored(approved_package):
    out = C.project(approved_package, ["C_HAYUN", "C_MIRA"], "SC1", "draw")
    body = {k: out[k] for k in ("profile", "sceneId", "people", "left", "versions")}
    import hashlib

    assert out["digest"] == hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def test_a_consumer_stores_the_profile_scene_digest_and_versions_never_the_texts(approved_package):
    context = C.project(approved_package, ["C_HAYUN"], "SC1", "draw")
    stored = C.record(context)
    assert stored == {"schema": C.SCHEMA, "profile": "draw", "sceneId": "SC1", "digest": context["digest"],
                      "versions": context["versions"], "people": ["C_HAYUN"]}
    assert "anchorLine" not in json.dumps(stored)


# --- one package per job ---------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_inside_a_job_the_package_is_built_once_per_project_and_run(monkeypatch):
    builds = []

    async def build(runs, project_id, run_id):
        builds.append((project_id, run_id))
        return ({"n": len(builds)}, None) if run_id != "bad" else (None, "NOT_OPTED_IN")

    monkeypatch.setattr(rc4_render_pins, "_package_for", build)
    assert C.memo() is None
    await rc4_render_pins.package_for(None, "p", "r")
    await rc4_render_pins.package_for(None, "p", "r")
    assert len(builds) == 2  # outside a job: every call builds, as before
    builds.clear()
    with C.one_package():
        a = await rc4_render_pins.package_for(None, "p", "r")
        b = await rc4_render_pins.package_for(None, "p", "r")
        c = await rc4_render_pins.package_for(None, "p", "other")
        d = await rc4_render_pins.package_for(None, "p", "bad")
        e = await rc4_render_pins.package_for(None, "p", "bad")
    assert a == b == ({"n": 1}, None) and c == ({"n": 2}, None) and d == e == (None, "NOT_OPTED_IN")
    assert builds == [("p", "r"), ("p", "other"), ("p", "bad")]  # a refusal is the job's answer too
    assert C.memo() is None  # the memo ends with the job


@pytest.mark.asyncio
async def test_the_job_scope_opens_the_memo_only_with_the_switch(monkeypatch):
    monkeypatch.setattr(get_settings(), SWITCH, False)
    with svc.job_scope():
        assert C.memo() is None
    monkeypatch.setattr(get_settings(), SWITCH, True)
    with svc.job_scope():
        assert C.memo() == {}
    assert C.memo() is None


def test_the_worker_runs_each_planning_and_drawing_job_in_its_scope():
    from app.workers import tasks

    for name, handler in (("process_rc3_storyboard_job", "process_rc3_storyboard"),
                          ("process_rc3_frame_job", "process_rc3_frame"),
                          ("process_rc3_video_request_job", "process_rc3_video_request"),
                          ("process_rc3_clip_job", "process_rc3_clip")):
        source = inspect.getsource(getattr(tasks, name).original_func if hasattr(getattr(tasks, name), "original_func")
                                   else getattr(tasks, name))
        at = source.index("with rc4_cast_context.job_scope():")
        assert source.index(f"result = await {handler}(job_id)") > at, name


# --- the service -----------------------------------------------------------------------------------------------------------


def test_the_people_a_request_sends_are_its_char_references():
    refs = [{"assetId": "CHAR:C_HAYUN", "crop": "face"}, {"assetId": "CHAR:C_HAYUN", "crop": "body"},
            {"assetId": "BG:L1"}, {"assetId": "CHAR:"}, "not a reference", {"assetId": "CHAR:C_MIRA"}]
    assert svc.ids_of(refs) == ["C_HAYUN", "C_MIRA"] and svc.ids_of(None) == []


DIRECTION = {"direction": {"shots": [{"shot_id": "SH1", "scene_id": "SC1"}]}}


@pytest.mark.asyncio
async def test_the_record_of_what_a_request_sent(monkeypatch, approved_package):
    package = approved_package

    async def package_for(runs, project_id, run_id):
        return package, None

    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    out = await svc.for_references(None, "p", "r", DIRECTION, "SH1",
                                   [{"assetId": "CHAR:C_HAYUN"}, {"assetId": "CHAR:C_MIRA"}], "draw")
    context = C.project(package, ["C_HAYUN", "C_MIRA"], "SC1", "draw")
    assert out == {**C.record(context), "left": ["C_MIRA"]}


@pytest.mark.asyncio
async def test_a_record_that_cannot_be_made_says_why_and_never_stops_the_draw(monkeypatch, approved_package):
    async def refused(runs, project_id, run_id):
        return None, "NOT_OPTED_IN"

    monkeypatch.setattr(rc4_render_pins, "package_for", refused)
    assert await svc.for_references(None, "p", "r", DIRECTION, "SH1", [], "draw") == {
        "schema": C.SCHEMA, "profile": "draw", "refused": "NOT_OPTED_IN"}

    async def broken(runs, project_id, run_id):
        raise RuntimeError("down")

    monkeypatch.setattr(rc4_render_pins, "package_for", broken)
    assert await svc.for_references(None, "p", "r", DIRECTION, "SH1", [], "draw") == {
        "schema": C.SCHEMA, "profile": "draw", "refused": svc.READ_FAILED}
    with pytest.raises(C.UnknownProfileError):  # a wrong profile is the caller's error, never a record
        async def fine(runs, project_id, run_id):
            return approved_package, None

        monkeypatch.setattr(rc4_render_pins, "package_for", fine)
        await svc.for_references(None, "p", "r", DIRECTION, "SH1", [], "planning")


# --- the keyframe and the clip ---------------------------------------------------------------------------------------------




@pytest.mark.asyncio
@pytest.mark.parametrize("on", [False, True])
async def test_a_keyframe_stores_its_cast_context_only_with_the_switch(monkeypatch, registered, on, approved_package):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_rc4_fact_gate import SCENE_PACKAGE, _keyframe

    async def package_for(runs, project_id, run_id):
        return approved_package, None

    def prepare(state):
        monkeypatch.setattr(handler.settings, SWITCH, on)
        monkeypatch.setattr(rc4_render_pins, "package_for", package_for)

    state, _a, result, _r, _p = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), prepare)
    assert result["status"] == "completed", state.queue.failures
    frame = state.runs.frame
    if not on:
        assert "castContext" not in frame
        return
    stored = frame["castContext"]
    sent = svc.ids_of(frame["references"])
    assert sent and stored["profile"] == "draw" and stored["imageKey"] == frame["imageKey"]
    # The scene's people have no record in this package: each is named as left, none as given; the digest is of nothing.
    assert stored["people"] == [] and stored["left"] == sent and stored["versions"] == {}
    assert stored["digest"] == C.project(approved_package, sent, stored["sceneId"], "draw")["digest"]


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("on", [False, True])
async def test_a_clip_stores_its_cast_context_only_with_the_switch(monkeypatch, registered, on, approved_package):
    from app.workers.handlers import rc3_clip_generation as handler
    from tests.test_rc4_fact_gate import SCENE_PACKAGE
    from tests.test_rc4_fact_gate_step6 import _clip

    async def package_for(runs, project_id, run_id):
        return approved_package, None

    state = _clip(monkeypatch, "S02_SH02", (SCENE_PACKAGE, None), passed=True)
    monkeypatch.setattr(handler.settings, SWITCH, on)
    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed", state.queue.failures
    clip = state.runs.clips["S02_SH02"]
    if not on:
        assert "castContext" not in clip
        return
    stored = clip["castContext"]
    assert stored["profile"] == "clip" and stored["videoKey"] == clip["videoKey"]
    assert stored["left"] == svc.ids_of(clip["references"]) and stored["left"] and stored["people"] == []


# --- review L-1: a keyframe and a clip with an approved, pinned, face-hidden person ----------------------------------------


def person_package(direction, shot_id, people):
    """A package in which each of ``people`` (script IDs) is an approved person with a look in the shot's scene."""
    from app.core import rc4_approved_look as looks

    scene = looks.scene_of(direction, shot_id)
    lookup, entries, cast = {}, {}, []
    for n, script_id in enumerate(people):
        key = f"chr_{n}"
        lookup[script_id] = {"recordKey": key, "stateKey": "st_adult", "approved": True}
        entries[key] = {"recordKey": key, "kind": "person", "version": 2, "digest": f"dg{n}",
                        "display": {"en": script_id.title()},
                        "facts": {"shared.hairColour": {"en": "black"}, "shared.eyes": {"en": "brown"},
                                  "states.st_adult.outfit": {"en": "a grey coat"}},
                        "omitted": [], "visibility": {},
                        "states": {"st_adult": {"kind": "age", "label": {"en": "adult"}, "ageCategory": "young_adult",
                                                "modifies": None, "appliesTo": "ids", "sheet": {"cardId": f"c{n}"}}}}
        cast.append({"recordKey": key, "ids": [script_id], "approved": True, "states": [], "visibility": []})
    return {"lookup": lookup, "entries": entries, "scenes": {scene: {"cast": cast}}}, scene


@pytest.mark.asyncio
async def test_review_l1_a_keyframe_records_an_approved_pinned_hidden_face_as_drawn(monkeypatch, registered):
    import hashlib

    from app.core import rc4_picture_pins as pins_core
    from app.services import rc4_fact_gate as gate_service
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_cd105_handoff_off_baseline import FIXTURE_PNG
    from tests.test_rc4_fact_gate import SCENE_PACKAGE, _keyframe

    fixed = hashlib.sha256(FIXTURE_PNG).hexdigest()
    box = {}

    def prepare(state):
        for name in (SWITCH, "rc4_picture_pins_enabled", "rc4_hidden_face_rules_enabled"):
            monkeypatch.setattr(handler.settings, name, True)
        sources = state.runs.direction["assetSources"]
        people = sorted(a[len("CHAR:"):] for a in sources if a.startswith("CHAR:") and sources[a].get("imageRef"))
        box["first"] = people[0]
        box["package"], box["scene"] = person_package(state.runs.direction, "S02_SH01", people)

        async def package_for(runs, project_id, run_id):
            return box["package"], None

        async def pins_for(project_id, built, candidates):
            return {a: {"schema": pins_core.SCHEMA, "imageRef": s["imageRef"], "sha256": fixed}
                    for a, s in sources.items() if a.startswith("CHAR:") and s.get("imageRef")}

        async def identity_records(runs, project_id):
            return {box["first"]: {"constraints": [{"kind": "face_hidden"}]}}

        monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
        monkeypatch.setattr(gate_service, "pins_for", pins_for)
        monkeypatch.setattr(pins_core, "judge", lambda *a, **k: None)
        monkeypatch.setattr(handler, "_identity_records", identity_records)

    state, _a, result, _r, _p = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), prepare)
    assert result["status"] == "completed", state.queue.failures
    stored = state.runs.frame["castContext"]
    sent = svc.ids_of(state.runs.frame["references"])
    assert stored["people"] == sent and stored["left"] == [] and stored["sceneId"] == box["scene"]
    expected = C.project(box["package"], sent, box["scene"], "draw", face_hidden={box["first"]},
                         pins={f"CHAR:{i}": {"schema": "rc4.picture_pin.v1",
                                             "imageRef": state.runs.direction["assetSources"][f"CHAR:{i}"]["imageRef"],
                                             "sha256": fixed} for i in sent},
                         sent=svc.sent_of(state.runs.frame["references"]))
    assert stored["digest"] == expected["digest"]  # the hidden face, the pins' bytes and the scene all counted
    assert expected["people"][box["first"]]["faceHidden"] is True and "eyes" not in expected["people"][box["first"]][
        "anchorLine"]
    assert all(p["sha256"] == fixed for i in sent for p in expected["people"][i]["pictures"])


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("first_frame", [False, True])
async def test_review_m1_l1_a_clip_records_the_pictures_it_sends_and_none_in_first_frame_mode(
        monkeypatch, registered, first_frame):
    from app.workers.handlers import rc3_clip_generation as handler
    from tests.test_rc4_fact_gate import SCENE_PACKAGE
    from tests.test_rc4_fact_gate_step6 import _clip

    state = _clip(monkeypatch, "S02_SH02", (SCENE_PACKAGE, None), passed=True)
    people = sorted(a[len("CHAR:"):] for a in state.runs.direction["assetSources"] if a.startswith("CHAR:"))
    package, scene = person_package(state.runs.direction, "S02_SH02", people)

    async def package_for(runs, project_id, run_id):
        return package, None

    monkeypatch.setattr(handler.settings, SWITCH, True)
    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    if first_frame:
        monkeypatch.setattr(handler.settings, "rc3_first_frame_mode_enabled", True)
        monkeypatch.setattr(handler.rc3_video, "frame_mode", lambda *a, **k: (handler.rc3_video.FIRST_FRAME, "test"))
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed", state.queue.failures
    stored = state.runs.clips["S02_SH02"]["castContext"]
    if first_frame:
        assert stored["mode"] == "first_frame" and stored["people"] == [] and stored["left"] == []
    else:
        sent = svc.ids_of(state.runs.clips["S02_SH02"]["references"])
        assert stored["mode"] == "references" and sent and stored["people"] == sent and stored["sceneId"] == scene


# --- mutation follow-up ----------------------------------------------------------------------------------------------------


def test_an_unapproved_or_non_person_record_has_no_context(approved_package):
    package = json.loads(json.dumps(approved_package))
    package["lookup"]["C_HAYUN"]["approved"] = False  # linked to a record, its state not approved
    assert C.person(package, "C_HAYUN", "SC1", "naming") == (None, {"id": "C_HAYUN", "reason": C.NO_PERSON})
    package = json.loads(json.dumps(approved_package))
    package["entries"][package["lookup"]["C_HAYUN"]["recordKey"]]["kind"] = "prop"  # an item's record
    assert C.person(package, "C_HAYUN", "SC1", "naming") == (None, {"id": "C_HAYUN", "reason": C.NO_PERSON})


def test_the_people_left_out_are_listed_in_id_order(approved_package):
    one = C.project(approved_package, ["C_NOBODY", "C_MIRA"], "SC1", "naming")
    other = C.project(approved_package, ["C_MIRA", "C_NOBODY"], "SC1", "naming")
    assert [x["id"] for x in one["left"]] == ["C_MIRA", "C_NOBODY"] and one["digest"] == other["digest"]


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_clip_records_the_bytes_its_pins_hold_for_the_pictures_it_sends(monkeypatch, registered):
    import hashlib

    from app.core import rc4_picture_pins as pins_core
    from app.services import rc4_fact_gate as gate_service
    from app.workers.handlers import rc3_clip_generation as handler
    from tests.test_cd105_handoff_off_baseline import FIXTURE_PNG
    from tests.test_rc4_fact_gate import SCENE_PACKAGE
    from tests.test_rc4_fact_gate_step6 import _clip

    fixed = hashlib.sha256(FIXTURE_PNG).hexdigest()
    state = _clip(monkeypatch, "S02_SH02", (SCENE_PACKAGE, None), passed=True)
    sources = state.runs.direction["assetSources"]
    people = sorted(a[len("CHAR:"):] for a in sources if a.startswith("CHAR:"))
    package, _scene = person_package(state.runs.direction, "S02_SH02", people)

    async def package_for(runs, project_id, run_id):
        return package, None

    async def pins_for(project_id, built, candidates):
        return {a: {"schema": pins_core.SCHEMA, "imageRef": s["imageRef"], "sha256": fixed}
                for a, s in sources.items() if a.startswith("CHAR:") and s.get("imageRef")}

    for name in (SWITCH, "rc4_picture_pins_enabled"):
        monkeypatch.setattr(handler.settings, name, True)
    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    monkeypatch.setattr(gate_service, "pins_for", pins_for)
    monkeypatch.setattr(pins_core, "judge", lambda *a, **k: None)
    seen = {}
    real = svc.for_references

    async def spy(*a, **k):
        seen.update(k)
        return await real(*a, **k)

    monkeypatch.setattr(svc, "for_references", spy)
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed", state.queue.failures
    assert seen["pins"] and all(p["sha256"] == fixed for p in seen["pins"].values())  # the gate's pins, handed back
    assert state.runs.clips["S02_SH02"]["castContext"]["people"]


# --- slice 2: 05 and 06 record exactly what they were sent (review H-1, H-2) ----------------------------------------------


def test_a_consumer_sent_text_records_whom_the_versions_and_a_digest_of_the_text(approved_package):
    key = approved_package["lookup"]["C_HAYUN"]["recordKey"]
    out = C.of_sent(approved_package, "storyboard", ["C_HAYUN", "C_MIRA", "C_HAYUN", "", None], {"scenes": ["TEXT-SENT"]},
                    {"SC1": ["C_HAYUN", "C_MIRA"]})
    assert out["people"] == ["C_HAYUN"] and out["left"] == ["C_MIRA"]
    assert out["versions"] == {key: {"version": approved_package["entries"][key]["version"],
                                     "digest": approved_package["entries"][key]["digest"]}}
    assert out["scenes"] == {"SC1": ["C_HAYUN", "C_MIRA"]} and out["profile"] == "storyboard"
    assert "sent" not in out and "TEXT-SENT" not in json.dumps(out)  # the text itself is never stored
    base = out["digest"]
    for other in (C.of_sent(approved_package, "storyboard", ["C_HAYUN"], {"scenes": ["y"]}, {"SC1": ["C_HAYUN", "C_MIRA"]}),
                  C.of_sent(approved_package, "video_plan", ["C_HAYUN", "C_MIRA"], {"scenes": ["TEXT-SENT"]},
                            {"SC1": ["C_HAYUN", "C_MIRA"]}),
                  C.of_sent(approved_package, "storyboard", ["C_HAYUN", "C_MIRA"], {"scenes": ["TEXT-SENT"]},
                            {"SC2": ["C_HAYUN", "C_MIRA"]})):
        assert other["digest"] != base
    assert C.of_sent(approved_package, "storyboard", ["C_MIRA", "C_HAYUN"], {"scenes": ["TEXT-SENT"]},
                     {"SC1": ["C_MIRA", "C_HAYUN"]})["digest"] == base  # order never counts
    reapproved = json.loads(json.dumps(approved_package))
    reapproved["entries"][key]["version"] += 1
    assert C.of_sent(reapproved, "storyboard", ["C_HAYUN", "C_MIRA"], {"scenes": ["TEXT-SENT"]},
                     {"SC1": ["C_HAYUN", "C_MIRA"]})["digest"] != base
    with pytest.raises(C.UnknownProfileError):
        C.of_sent(approved_package, "planning", [], None)
    assert C.of_sent(None, "storyboard", ["C_HAYUN"], None)["left"] == ["C_HAYUN"]


@pytest.mark.asyncio
async def test_the_service_reads_the_versions_through_the_jobs_package(monkeypatch, approved_package):
    async def package_for(runs, project_id, run_id):
        return approved_package, None

    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    assert await svc.for_sent(None, "p", "r", "video_plan", ["C_HAYUN"], {"CHAR:C_HAYUN": "t"}) == C.of_sent(
        approved_package, "video_plan", ["C_HAYUN"], {"CHAR:C_HAYUN": "t"})

    async def refused(runs, project_id, run_id):
        return None, "NOT_OPTED_IN"

    monkeypatch.setattr(rc4_render_pins, "package_for", refused)
    assert await svc.for_sent(None, "p", "r", "storyboard", [], None) == {
        "schema": C.SCHEMA, "profile": "storyboard", "refused": "NOT_OPTED_IN"}

    async def broken(runs, project_id, run_id):
        raise RuntimeError("down")

    monkeypatch.setattr(rc4_render_pins, "package_for", broken)
    assert (await svc.for_sent(None, "p", "r", "storyboard", [], None))["refused"] == svc.READ_FAILED
    with pytest.raises(C.UnknownProfileError):
        await svc.for_sent(None, "p", "r", "planning", [], None)


SENT = [["SC1", "C_A"], ["SC1", "C_B"], ["SC2", "C_A"]]


@pytest.mark.asyncio
@pytest.mark.parametrize("on,step3", [(False, True), (True, False), (True, True)])
async def test_the_storyboard_records_whom_05_was_sent_before_05_is_called(monkeypatch, on, step3):
    from app.core import rc3_scene_graph as sg
    from app.core import rc3_state_v2 as v2
    from app.workers.handlers import rc3_storyboard_generation as handler
    from tests import test_cd106_shot_facts_off_baseline as cd106

    state = cd106.storyboard_job(monkeypatch, ("step3",) if step3 else ())
    monkeypatch.setattr(handler.settings, SWITCH, on)
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()
    order: list[str] = []
    real_call, real_write = handler.call_stage, state.runs.update_storyboard

    async def call_stage(recorder, **kwargs):
        order.append("05")
        return await real_call(recorder, **kwargs)

    async def update_storyboard(*a):
        order.extend(f"write:{k}" for k in a[-1] if k == "castContext")
        return await real_write(*a)

    looks_block = {"scenes": [{"scene_id": "SC1"}]}

    async def step3_looks(*_a, **_k):
        return looks_block, {"storyboard": {"sent": SENT}}

    asked = []

    async def for_sent(runs, project_id, run_id, profile, ids, sent, scenes=None):
        asked.append((project_id, run_id, profile, ids, sent, scenes))
        return {"schema": C.SCHEMA, "profile": profile, "digest": "d"}

    monkeypatch.setattr(handler, "call_stage", call_stage)
    monkeypatch.setattr(handler, "_step3_looks", step3_looks)
    monkeypatch.setattr(state.runs, "update_storyboard", update_storyboard)
    monkeypatch.setattr(svc, "for_sent", for_sent)
    result = await handler.process_rc3_storyboard("sb-1")
    assert result["status"] == "completed", state.queue.failures
    written = [w["castContext"] for w in state.runs.writes if "castContext" in w]
    if on and step3:
        assert asked == [("proj-1", "run-1", "storyboard", ["C_A", "C_B", "C_A"], looks_block,
                          {"SC1": ["C_A", "C_B"], "SC2": ["C_A"]})]
        assert written == [{"schema": C.SCHEMA, "profile": "storyboard", "digest": "d"}]
        assert order == ["write:castContext", "05"]  # written before 05 is called
    else:
        assert written == [] and asked == [] and order == ["05"]


from tests.test_rc3_video_request_handler import env  # noqa: E402,F401 - the 06 harness fixture


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["sent", "cast_off", "refused", "all_kept"])
async def test_06_records_whom_cc6_sent_looks_before_06_is_called(env, monkeypatch, case):  # noqa: F811
    from app.workers.handlers import rc3_video_request_generation as handler
    from tests import test_rc4_cc6_video_plan_look as cc6
    from tests.test_rc3_video_request_handler import _process, generation_reply

    reply = {"sent": cc6.answer({"C_NARIN": cc6.look("female; hair black.")}),
             "cast_off": cc6.answer({"C_NARIN": cc6.look("female; hair black.")}),
             "refused": cc6.answer(refused="NOT_OPTED_IN"),
             "all_kept": cc6.answer({})}[case]
    cc6._wire(monkeypatch, env, on=True, reply=reply)
    monkeypatch.setattr(get_settings(), SWITCH, case != "cast_off")
    order: list[str] = []
    real_call = handler.call_stage

    async def call_stage(recorder, **kwargs):
        order.append("06")
        return await real_call(recorder, **kwargs)

    asked = []

    async def for_sent(runs, project_id, run_id, profile, ids, sent, scenes=None):
        asked.append((project_id, run_id, profile, ids, sent, scenes))
        order.append("cast")
        return {"schema": C.SCHEMA, "profile": profile, "digest": "d"}

    monkeypatch.setattr(handler, "call_stage", call_stage)
    monkeypatch.setattr(svc, "for_sent", for_sent)
    await _process(env, [generation_reply()])
    written = [w["castContext"] for w in env.runs.writes if "castContext" in w]
    if case != "sent":
        assert written == [] and asked == []
        return
    assert asked == [("proj-1", "run-1", "video_plan", ["C_NARIN"], {"CHAR:C_NARIN": "female; hair black."}, None)]
    assert written == [{"schema": C.SCHEMA, "profile": "video_plan", "digest": "d"}]
    assert order.index("cast") < order.index("06")


# --- slice 2 mutation follow-up ---------------------------------------------------------------------------------------------


def test_the_digest_follows_the_text_sent_alone(approved_package):
    one = C.of_sent(approved_package, "storyboard", ["C_HAYUN"], {"scenes": ["TEXT-A"]}, {"SC1": ["C_HAYUN"]})
    two = C.of_sent(approved_package, "storyboard", ["C_HAYUN"], {"scenes": ["TEXT-B"]}, {"SC1": ["C_HAYUN"]})
    assert one["digest"] != two["digest"] and {k: v for k, v in one.items() if k != "digest"} == {
        k: v for k, v in two.items() if k != "digest"}


@pytest.mark.asyncio
async def test_the_service_passes_the_consumers_scenes(monkeypatch, approved_package):
    async def package_for(runs, project_id, run_id):
        return approved_package, None

    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    out = await svc.for_sent(None, "p", "r", "storyboard", ["C_HAYUN"], "t", {"SC1": ["C_HAYUN"]})
    assert out["scenes"] == {"SC1": ["C_HAYUN"]}


@pytest.mark.asyncio
async def test_the_storyboard_records_nothing_when_05_was_sent_no_looks(monkeypatch):
    from app.core import rc3_scene_graph as sg
    from app.core import rc3_state_v2 as v2
    from app.workers.handlers import rc3_storyboard_generation as handler
    from tests import test_cd106_shot_facts_off_baseline as cd106

    state = cd106.storyboard_job(monkeypatch, ("step3",))
    monkeypatch.setattr(handler.settings, SWITCH, True)
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()

    async def step3_looks(*_a, **_k):
        return None, {"refused": "NOT_OPTED_IN"}

    asked = []

    async def for_sent(*a, **k):
        asked.append(a)
        return {}

    monkeypatch.setattr(handler, "_step3_looks", step3_looks)
    monkeypatch.setattr(svc, "for_sent", for_sent)
    result = await handler.process_rc3_storyboard("sb-1")
    assert result["status"] == "completed", state.queue.failures
    assert asked == [] and not any("castContext" in w for w in state.runs.writes)
