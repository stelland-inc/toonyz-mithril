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
@pytest.mark.parametrize("switch", [SWITCH, "rc4_video_plan_look_enabled", "rc4_record_voices_enabled",
                                    "rc4_record_names_enabled"])
async def test_the_job_scope_opens_the_memo_with_any_phase_b_reader(monkeypatch, switch):
    """Phase B review M-3: CC-6, CC-7 and CC-11 read the package in the same job as CC-4, and read one build with any of
    them on; all four off, nothing is opened (every build as before)."""
    for name in (SWITCH, "rc4_video_plan_look_enabled", "rc4_record_voices_enabled", "rc4_record_names_enabled"):
        monkeypatch.setattr(get_settings(), name, False)
    with svc.job_scope():
        assert C.memo() is None
    monkeypatch.setattr(get_settings(), switch, True)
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
        for entry in box["package"]["entries"].values():  # Phase B review M-1: a height the draw does not send
            entry["facts"]["shared.height"] = {"ko": "158 cm", "en": "158 cm"}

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
                         sent=svc.sent_of(state.runs.frame["references"]),
                         labels=svc.labels_sent(state.runs.frame["references"],
                                                state.provider.requests[-1][0].reference_labels),
                         looked=set(), heights=set())  # Phase B review M-1: C-06 is off; SCALE stated no height
    assert stored["digest"] == expected["digest"]  # the hidden face, the pins' bytes and the scene all counted
    assert expected["people"][box["first"]]["faceHidden"] is True
    assert all(p["sha256"] == fixed for i in sent for p in expected["people"][i]["pictures"])
    # Phase B review M-1: each label is the one the image model was sent; no look words or height were sent, none claimed.
    request = state.provider.requests[-1][0]
    for i in sent:
        person = expected["people"][i]
        first = next(n for n, r in enumerate(state.runs.frame["references"]) if r.get("assetId") == f"CHAR:{i}")
        assert person["label"] == request.reference_labels[first]
        assert person["anchorLine"] is None and person["costumeLine"] is None and person["height"] is None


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


SENT = [{"scene": s, "id": i} for s, i in (("SC1", "C_A"), ("SC1", "C_B"), ("SC2", "C_A"))]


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


# --- slice 3: the visual check's record questions and the native voices -----------------------------------------------------


QUESTION = {"id": "q1", "kind": "record_hair", "about": "C_HAYUN", "question": "Does Hayun's hair look like this: black?", "expect": "yes",
            "severity": "soft", "correction": "redraw"}


def test_the_check_record_carries_the_cast_context_only_when_given():
    from app.core import rc4_record_check_questions
    from app.workers.handlers import rc3_visual_qa_check as qa

    found = {"refused": None, "looks": ["C_HAYUN"], "fallback": []}
    plain = qa.record_fields(found, [QUESTION])
    assert plain == {"record_questions": rc4_record_check_questions.record(found, [QUESTION])}
    assert "castContext" not in plain["record_questions"]
    cast = {"schema": C.SCHEMA, "profile": "qa", "digest": "d"}
    assert qa.record_fields(found, [QUESTION], cast=cast)["record_questions"]["castContext"] == cast
    assert qa.record_fields(None, [QUESTION], cast=cast) == {}


@pytest.mark.asyncio
async def test_the_record_questions_cast_context(monkeypatch, approved_package):
    from app.workers.handlers import rc3_visual_qa_check as qa

    async def package_for(runs, project_id, run_id):
        return approved_package, None

    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    found = {"refused": None}
    other = {"kind": "door", "about": "C_HAYUN", "question": "Is the door shut?"}
    monkeypatch.setattr(qa.settings, SWITCH, False)
    assert await qa.record_cast(lambda: None, "p", "r", found, [QUESTION]) is None  # off: nothing is read
    monkeypatch.setattr(qa.settings, SWITCH, True)
    assert await qa.record_cast(lambda: None, "p", "r", None, [QUESTION]) is None  # no record questions read
    assert await qa.record_cast(lambda: None, "p", "r", found, [other, {"kind": "record_hair"}]) is None  # none asked
    out = await qa.record_cast(lambda: None, "p", "r", found, [other, QUESTION])
    assert out == C.of_sent(approved_package, "qa", ["C_HAYUN"],
                            [{"kind": "record_hair", "about": "C_HAYUN", "question": QUESTION["question"]}])
    changed = await qa.record_cast(lambda: None, "p", "r", found, [{**QUESTION, "question": "Other words?"}])
    assert changed["digest"] != out["digest"]  # the questions asked count


@pytest.mark.asyncio
async def test_the_voices_cast_context_is_the_facts_that_chose_them(monkeypatch, approved_package):
    from app.core import rc4_record_voice

    async def package_for(runs, project_id, run_id):
        return approved_package, None

    from app.workers.handlers import rc3_voices

    async def no_glossary(project_id):
        return None

    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    monkeypatch.setattr(rc3_voices, "_glossary", no_glossary)
    facts = rc4_record_voice.facts_of(approved_package)
    lines = [{"speaker": "C_HAYUN", "text": "a"}, {"speaker": "C_HAYUN"}, {"speaker": "C_NOBODY"}, {"speaker": None},
             "not a line"]
    with rc4_record_voice.use(facts):
        out = await svc.for_voices(None, "p", "r", lines)
    # Phase B review L-5: the stage whose profile speaks is recorded beside the record's (no glossary: the one profile).
    used = {"C_HAYUN": {"gender": facts["C_HAYUN"]["gender"], "ageCategory": facts["C_HAYUN"]["ageCategory"],
                        "voiceStage": None}}
    assert out == {**C.of_sent(approved_package, "voice", ["C_HAYUN", "C_NOBODY"], used),
                   "stages": {"C_HAYUN": {"ageCategory": facts["C_HAYUN"]["ageCategory"], "voiceStage": None}}}
    assert out["left"] == ["C_NOBODY"]  # review L-2: a speaker with no approved record is named as left
    with rc4_record_voice.use(None):
        none_used = await svc.for_voices(None, "p", "r", lines)
    assert none_used == {**C.of_sent(approved_package, "voice", ["C_HAYUN", "C_NOBODY"], {}), "stages": {}}
    assert none_used["digest"] != out["digest"]  # which facts chose the voices counts


@pytest.mark.asyncio
async def test_review_h1_m1_m2_the_voice_record_is_of_the_speakers_the_native_path_considers(
        monkeypatch, approved_package):
    from app.core import rc3_native_audio, rc4_record_voice

    async def package_for(runs, project_id, run_id):
        return approved_package, None

    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    many = [{"speaker": f"C_S{n}"} for n in range(rc3_native_audio.MAX_REFERENCES + 2)]
    with rc4_record_voice.use({}):
        out = await svc.for_voices(None, "p", "r", many)
    assert out["left"] == [f"C_S{n}" for n in range(rc3_native_audio.MAX_REFERENCES)]  # only the first three
    assert await svc.for_voices(None, "p", "r", [{"text": "narration"}, {"speaker": None}]) is None  # M-1: no speaker
    assert await svc.for_voices(None, "p", "r", []) is None

    def broken(speaker):
        raise RuntimeError("down")

    monkeypatch.setattr(rc4_record_voice, "of", broken)
    assert await svc.for_voices(None, "p", "r", [{"speaker": "C_HAYUN"}]) == {
        "schema": C.SCHEMA, "profile": "voice", "refused": svc.READ_FAILED}  # M-2: never raises


@pytest.mark.asyncio
async def test_review_l3_a_record_questions_context_that_cannot_be_made_never_costs_the_check(monkeypatch):
    from app.workers.handlers import rc3_visual_qa_check as qa

    monkeypatch.setattr(qa.settings, SWITCH, True)

    def broken_runs():
        raise RuntimeError("down")

    assert await qa.record_cast(broken_runs, "p", "r", {"refused": None}, [QUESTION]) is None


def test_the_clip_reads_both_contexts_before_its_paid_calls():
    from app.workers.handlers import rc3_clip_generation as handler

    source = inspect.getsource(handler)
    voice = source.index("voice_cast = await rc4_cast_context_service.for_voices(")
    assert source.index("native_refs = [] if first_frame else await rc3_native.prepare_references(") > voice  # before any voice is made
    assert "if settings.rc4_cast_context_enabled and record_voices and native_found.get(\"lines\"):" in source[voice - 600:voice]
    qa_cast = source.index("qa_cast = await rc3_visual_qa_check.record_cast(")
    assert source.index('media="clip",', qa_cast) > qa_cast  # before the clip's check is called


@pytest.mark.asyncio
async def test_a_keyframe_check_records_its_questions_cast_context(monkeypatch, registered):
    from app.workers.handlers import rc3_frame_generation as handler
    from app.workers.handlers import rc3_visual_qa_check as qa
    from tests.test_rc4_fact_gate import SCENE_PACKAGE, _keyframe

    captured = []
    box = {}

    def prepare(state):
        sources = state.runs.direction["assetSources"]
        people = sorted(a[len("CHAR:"):] for a in sources if a.startswith("CHAR:") and sources[a].get("imageRef"))
        box["first"] = people[0]
        box["package"], _scene = person_package(state.runs.direction, "S02_SH01", people)

        async def package_for(runs, project_id, run_id):
            return box["package"], None

        async def record_looks(*a, **k):
            return {}, {"refused": None, "looks": [box["first"]], "fallback": []}

        def checklist(*a, **k):
            return [{**QUESTION, "about": box["first"]}]

        async def run_check(**kwargs):
            captured.append(kwargs)
            raise RuntimeError("offline")

        monkeypatch.setattr(handler.settings, SWITCH, True)
        monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
        monkeypatch.setattr(qa, "record_looks", record_looks)
        monkeypatch.setattr(handler.rc3_visual_qa, "keyframe_checklist", checklist)
        monkeypatch.setattr(qa, "run_check", run_check)

    state, _a, result, _r, _p = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), prepare)
    assert result["status"] == "completed", state.queue.failures
    assert captured, "the check was called"
    cast = captured[0]["record_questions"]["castContext"]
    assert cast["profile"] == "qa" and cast["people"] == [box["first"]]
    assert cast["digest"] == C.of_sent(box["package"], "qa", [box["first"]], [
        {"kind": "record_hair", "about": box["first"], "question": QUESTION["question"]}])["digest"]


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("on,dropped", [(False, False), (True, False), (True, True)])
async def test_review_m3_a_clip_records_its_voices_and_its_record_questions(monkeypatch, registered, on, dropped):
    from app.core import rc4_record_voice
    from app.workers.handlers import rc3_clip_generation as handler
    from app.workers.handlers import rc3_visual_qa_check as qa
    from app.workers.handlers import rc3_voices as voices_handler
    from tests.test_rc4_fact_gate import SCENE_PACKAGE
    from tests.test_rc4_fact_gate_step6 import _clip

    state = _clip(monkeypatch, "S02_SH02", (SCENE_PACKAGE, None), passed=True)
    people = sorted(a[len("CHAR:"):] for a in state.runs.direction["assetSources"] if a.startswith("CHAR:"))
    package, _scene = person_package(state.runs.direction, "S02_SH02", people)
    speaker = people[0]

    async def package_for(runs, project_id, run_id):
        return package, None

    async def facts_for(runs, project_id, run_id):
        return rc4_record_voice.facts_of(package)

    async def prepare_references(**kwargs):
        return [handler.rc3_native.SpeakerReference(speaker=speaker, voice_id="v1", name="Mina", url="https://cdn/v.mp3")]

    async def record_looks(*a, **k):
        return {}, {"refused": None, "looks": [speaker], "fallback": []}

    async def no_glossary(project_id):
        return None

    checked = []

    async def run_check(**kwargs):
        checked.append(kwargs)
        return {"items": []}

    for name, value in ((SWITCH, on), ("rc4_record_voices_enabled", True), ("rc3_visual_qa_enabled", True),
                        ("rc3_scene_graph_enabled", True)):
        monkeypatch.setattr(handler.settings, name, value)
    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    monkeypatch.setattr(voices_handler, "_glossary", no_glossary)  # Phase B review L-5: the voice stage's read
    monkeypatch.setattr(handler.rc4_record_voice_service, "facts_for", facts_for)
    monkeypatch.setattr(handler.rc3_dialogue, "shot_lines",
                        lambda *a, **k: {"lines": [{"speaker": speaker, "text": "hello"}]})
    monkeypatch.setattr(handler.rc3_native, "prepare_references", prepare_references)
    monkeypatch.setattr(qa, "record_looks", record_looks)
    monkeypatch.setattr(handler.rc3_visual_qa, "clip_checklist",
                        lambda *a, **k: [{**QUESTION, "about": speaker}])
    monkeypatch.setattr(qa, "run_check", run_check)

    async def download_image(url):
        return b"picture"

    monkeypatch.setattr(handler, "download_image", download_image)
    if dropped:
        real_run = handler.rc3_native.run_seedance_only

        async def run_seedance_only(**kwargs):
            await kwargs["no_ref_render_fn"](2)  # Seedance refused the voice references once: rendered without them
            return await real_run(**kwargs)

        monkeypatch.setattr(handler.rc3_native, "run_seedance_only", run_seedance_only)
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed", state.queue.failures
    clip = state.runs.clips["S02_SH02"]
    assert checked, "the clip's check was called"
    if not on:
        assert "voiceContext" not in clip and "castContext" not in checked[0]["record_questions"]
        return
    voice = clip["voiceContext"]
    assert voice["profile"] == "voice" and voice["videoKey"] == clip["videoKey"] and voice["voiced"] == [speaker]
    assert voice["people"] == [speaker] and voice.get("referencesDropped", False) is dropped
    assert set(voice["stages"]) == {speaker} and voice["stages"][speaker]["voiceStage"] is None  # Phase B review L-5
    cast = checked[0]["record_questions"]["castContext"]
    assert cast["profile"] == "qa" and cast["people"] == [speaker]
