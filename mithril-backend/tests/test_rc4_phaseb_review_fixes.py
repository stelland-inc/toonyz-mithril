"""Phase B (character identity CC-3, CC-4, CC-6, CC-7, CC-11) review fixes: M-1 (a keyframe's and a clip's cast context
records what was sent), M-2 (a render sent without its voice references claims no approved voice), L-1 (06 records an
alias by the person whose words it got). M-3 (the one-package memo with any Phase B reader) is in
tests/test_rc4_cc4_cast_context.py beside the memo's other tests.

Invented data only. Offline and $0.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.config import get_settings
from app.core import rc3_dialogue_record as dialogue
from app.core import rc4_cast_context as C  # noqa: N812 - the module under test
from app.services import rc4_cast_context as svc
from app.services import rc4_render_pins
from tests import test_rc4_cc4_cast_context as cc4
from tests import test_rc4_fact_gate_step6 as _step6

registered = _step6.registered  # the shared fixture (offline handlers), bound by name
SWITCH = "rc4_cast_context_enabled"


# --- M-1: the projection says only what was sent ---------------------------------------------------------------------------


def test_m1_the_label_is_the_one_sent_and_unsent_look_words_and_height_are_not_claimed():
    package = cc4.built()
    own, _ = C.person(package, "C_HAYUN", "SC1", "draw")
    assert own["anchorLine"] and own["costumeLine"] and own["label"]  # by default: as before
    sent, _ = C.person(package, "C_HAYUN", "SC1", "draw", label="하윤's character sheet", looked=False, height=False)
    assert sent["label"] == "하윤's character sheet"
    assert sent["anchorLine"] is None and sent["costumeLine"] is None and sent["height"] is None
    assert sent["name"] == own["name"] and sent["faceHidden"] == own["faceHidden"]  # what it is, as before
    qa, _ = C.person(package, "C_HAYUN", "SC1", "qa", looked=False)
    assert qa["anchors"] == {} and qa["costume"] == {}
    only_look, _ = C.person(package, "C_HAYUN", "SC1", "draw", looked=True, height=False)
    assert only_look["anchorLine"] == own["anchorLine"] and only_look["height"] is None


def test_m1_project_passes_each_persons_label_and_whom_c06_sent():
    package = cc4.built()
    base = C.project(package, ["C_HAYUN"], "SC1", "draw")
    assert C.project(package, ["C_HAYUN"], "SC1", "draw", labels=None, looked=None, heights=None) == base
    looked = C.project(package, ["C_HAYUN"], "SC1", "draw", labels={"C_HAYUN": "X"}, looked={"C_HAYUN"})
    assert looked["people"]["C_HAYUN"]["label"] == "X" and looked["people"]["C_HAYUN"]["anchorLine"]
    assert looked["digest"] != base["digest"]  # the digest is of what was sent
    none = C.project(package, ["C_HAYUN"], "SC1", "draw", labels={}, looked=set())
    assert none["people"]["C_HAYUN"]["anchorLine"] is None
    assert none["people"]["C_HAYUN"]["label"] is None  # no name sent: none claimed


def tall():
    """The approved package with a shared height for C_HAYUN (the World Builder's W6 fact)."""
    package = cc4.built()
    key = package["lookup"]["C_HAYUN"]["recordKey"]
    package["entries"][key]["facts"]["shared.height"] = {"ko": "158 cm", "en": "158 cm"}
    return package


def test_m1_a_height_is_recorded_only_when_it_was_sent():
    package = tall()
    own, _ = C.person(package, "C_HAYUN", "SC1", "draw")
    assert own["height"] == "158 cm"  # the fixture carries a height
    assert C.person(package, "C_HAYUN", "SC1", "draw", height=False)[0]["height"] is None
    assert C.project(package, ["C_HAYUN"], "SC1", "draw")["people"]["C_HAYUN"]["height"] == "158 cm"
    without = C.project(package, ["C_HAYUN"], "SC1", "draw", heights=set())
    assert C.project(package, ["C_HAYUN"], "SC1", "draw", heights={"C_HAYUN"})["people"]["C_HAYUN"]["height"] == "158 cm"
    assert without["people"]["C_HAYUN"]["height"] is None
    assert without["digest"] != C.project(package, ["C_HAYUN"], "SC1", "draw")["digest"]


@pytest.fixture
def tall_package():
    """Built outside the test's event loop (the Step 3 store's test double runs its own)."""
    return tall()


@pytest.mark.asyncio
async def test_m1_the_service_passes_whether_a_height_was_sent(monkeypatch, tall_package):
    package = tall_package

    async def package_for(runs, project_id, run_id):
        return package, None

    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    direction = {"direction": {"scenes": [{"scene_id": "SC1", "shots": [{"shot_id": "SH1"}]}]}}
    monkeypatch.setattr(svc.looks, "scene_of", lambda doc, shot_id: "SC1")
    refs = [{"assetId": "CHAR:C_HAYUN", "imageRef": "https://cdn/h.png"}]
    sent = await svc.for_references(None, "p", "r", direction, "SH1", refs, "draw", heights=set())
    kept = await svc.for_references(None, "p", "r", direction, "SH1", refs, "draw")
    assert sent["digest"] == C.project(package, ["C_HAYUN"], "SC1", "draw", heights=set(),
                                       sent=svc.sent_of(refs))["digest"]
    assert kept["digest"] == C.project(package, ["C_HAYUN"], "SC1", "draw", sent=svc.sent_of(refs))["digest"]
    assert sent["digest"] != kept["digest"]


def test_m1_the_heights_sent_are_the_ones_scale_states():
    from app.core import rc3_world_model as wm

    placed = {"a": {"entityId": "C_A", "name": "Ara", "height": 1.8, "lying": False},
              "b": {"entityId": "C_B", "name": "Bo", "height": 1.5, "lying": False, "heightKnown": False},
              "c": {"entityId": "C_C", "name": "Cy", "height": 1.6, "lying": True},
              "d": {"entityId": "C_D", "name": "Di", "height": 1.7, "lying": False}}  # out of view
    view = {"items": [{"kind": "person", "id": "C_A"}, {"kind": "person", "id": "C_B"}, {"kind": "person", "id": "C_C"}]}
    assert [p["entityId"] for p in wm.heights_shown(placed, view)] == ["C_A", "C_C"]  # in view, known; tallest first
    assert wm.heights_sent({"placed": placed, "view": view, "scale": ["x"]}) == {"C_A", "C_C"}
    assert wm.heights_sent({"placed": placed, "view": view, "scale": []}) == set()  # no SCALE block: none sent
    assert wm.heights_sent(None) == set() == wm.heights_sent({"scale": ["x"]})
    assert wm.scale_lines({}, placed, view)[0] == "Ara is about 1.80 m tall; Cy is about 1.60 m tall."


def test_m1_without_a_c06_answer_every_persons_look_is_recorded_as_before():
    package = cc4.built()
    own, _ = C.person(package, "C_HAYUN", "SC1", "draw")
    assert C.project(package, ["C_HAYUN"], "SC1", "draw", looked=None)["people"]["C_HAYUN"]["anchorLine"] == own[
        "anchorLine"]


def test_m1_a_keyframes_labels_as_sent_a_sheet_before_a_crop():
    refs = [{"assetId": "CHAR:C_A", "crop": "face"}, {"assetId": "BG:L1"}, {"assetId": "CHAR:C_A"},
            {"assetId": "CHAR:C_B", "crop": "body"}, "not a reference", {"assetId": "CHAR:C_C"}]
    labels = ["A face", "the room", "A's character sheet", "B body", "junk", None]
    assert svc.labels_sent(refs, labels) == {"C_A": "A's character sheet", "C_B": "B body"}
    assert svc.labels_sent(refs[:3], ["A face", "the room", "A sheet", "a text card"]) == {"C_A": "A sheet"}
    assert svc.labels_sent(None, None) == {}


def test_m1_a_clips_names_as_its_roster_sent_them():
    roster = [{"n": 1, "role": "start", "assetId": None, "name": None, "kind": None},
              {"n": 2, "assetId": "CHAR:C_A", "name": "나린 (child)", "kind": "character"},
              {"n": 3, "assetId": "CHAR:C_A", "name": "other", "kind": "character"},
              {"n": 4, "assetId": "BG:L1", "name": "the room", "kind": "place"},
              {"n": 5, "assetId": "CHAR:C_B", "name": None, "kind": "character"}, None, "junk"]
    assert svc.roster_names(roster) == {"C_A": "나린 (child)"}
    assert svc.roster_names(None) == {}


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_m1_a_clip_records_the_roster_names_and_no_unsent_look_words(monkeypatch, registered):
    from app.core import rc3_binding
    from app.workers.handlers import rc3_clip_generation as handler
    from tests.test_rc4_fact_gate import SCENE_PACKAGE
    from tests.test_rc4_fact_gate_step6 import _clip

    state = _clip(monkeypatch, "S02_SH02", (SCENE_PACKAGE, None), passed=True)
    people = sorted(a[len("CHAR:"):] for a in state.runs.direction["assetSources"] if a.startswith("CHAR:"))
    package, _scene = cc4.person_package(state.runs.direction, "S02_SH02", people)
    rosters = []
    real_bind = rc3_binding.bind_clip_prompt

    def bind(*a, **k):
        out = real_bind(*a, **k)
        for item in out["roster"]:  # the offline glossary names nobody: name each person as a roster would
            if item.get("kind") == "character":
                item["name"] = f"name of {item['assetId']}"
        rosters.append(out["roster"])
        return out

    async def package_for(runs, project_id, run_id):
        return package, None

    monkeypatch.setattr(handler.settings, SWITCH, True)
    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    monkeypatch.setattr(rc3_binding, "bind_clip_prompt", bind)
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed", state.queue.failures
    stored = state.runs.clips["S02_SH02"]["castContext"]
    sent = svc.ids_of(state.runs.clips["S02_SH02"]["references"])
    names = svc.roster_names(rosters[-1])
    assert sent and set(names) == set(sent)
    expected = C.project(package, sent, stored["sceneId"], "clip", sent=svc.sent_of(
        state.runs.clips["S02_SH02"]["references"]), labels=names, looked=set())
    assert stored["digest"] == expected["digest"]  # C-06 off: no look words were sent, none claimed
    assert all(expected["people"][i]["label"] == names[i] and expected["people"][i]["anchorLine"] is None for i in sent)


# --- M-2: a render without its voice references claims no approved voice ----------------------------------------------------


def test_m2_a_dropped_reference_claims_neither_the_bible_voice_nor_the_record():
    from app.workers.handlers.rc3_clip_generation import _voice_trace

    ref = SimpleNamespace(profile={"voiceId": "v"}, record={"recordKey": "chr_a"})
    assert _voice_trace(ref) == {"profile": {"voiceId": "v"}, "record": {"recordKey": "chr_a"}}
    assert _voice_trace(ref, True) == {"referencesDropped": True}
    bare = SimpleNamespace(profile=None, record=None)
    assert _voice_trace(bare, True) == {} == _voice_trace(bare)  # nothing claimed: the entry as before
    assert _voice_trace(SimpleNamespace(profile=None, record={"recordKey": "k"}), True) == {"referencesDropped": True}


def test_m2_the_attribution_flags_a_line_whose_voice_references_were_dropped():
    record = {"lines": [{"lineId": "L1", "role": dialogue.LIPSYNC, "speaker": "C_A", "clipShotId": "SH1"}]}
    dropped = [{"shotId": "SH1", "status": "done",
                "lipsyncVoice": [{"speaker": "C_A", "voiceId": "v", "referencesDropped": True}]}]
    found = dialogue.attribution(record, dropped, bible=True)
    assert [f["code"] for f in found] == [dialogue.NO_BIBLE_VOICE]
    assert found[0]["message"] == "L1 has no Voice Bible voice (the voice references were dropped)"
    plain = [{"shotId": "SH1", "status": "done", "lipsyncVoice": [{"speaker": "C_A", "voiceId": "v"}]}]
    assert dialogue.attribution(record, plain, bible=True)[0]["message"] == "L1 has no Voice Bible voice"
    spoke = [{"shotId": "SH1", "status": "done", "lipsyncVoice": [{"speaker": "C_A", "voiceId": "v", "profile": {}}]}]
    assert dialogue.attribution(record, spoke, bible=True)[0]["code"] == dialogue.NO_BIBLE_VOICE  # an empty profile
    assert dialogue.attribution(record, dropped, bible=False) == []


def test_m2_the_clip_passes_the_retry_to_both_voice_fields():
    import inspect

    from app.workers.handlers import rc3_clip_generation as handler

    source = inspect.getsource(handler)
    assert source.count("**_voice_trace(r, voice_refs_dropped)") == 2
    assert "**_voice_trace(r)}" not in source


# --- L-1: 06 records an alias by the person whose words it got ---------------------------------------------------------------


from tests.test_rc3_video_request_handler import env  # noqa: E402,F401 - the 06 harness fixture


@pytest.mark.asyncio
async def test_l1_06_records_an_alias_by_the_person_whose_words_it_got(env, monkeypatch):  # noqa: F811
    from tests import test_rc4_cc6_video_plan_look as cc6
    from tests.test_rc3_video_request_handler import _process, generation_reply

    alias = {**cc6.NARIN, "asset_id": "CHAR:C_NARIN_OLD", "entity_ref": "C_NARIN_OLD", "description": "옛 이름"}
    cc6._wire(monkeypatch, env, on=True, reply=cc6.answer({"C_NARIN": cc6.look("x.")}))
    env.runs.direction["assets"] = [cc6.NARIN, alias]
    env.runs.direction["assetSources"] = {"CHAR:C_NARIN": {"docId": "p1"}, "CHAR:C_NARIN_OLD": {"docId": "p1"}}
    monkeypatch.setattr(get_settings(), SWITCH, True)
    asked = []

    async def for_sent(runs, project_id, run_id, profile, ids, sent, scenes=None):
        asked.append((profile, ids, sent))
        return {"schema": C.SCHEMA, "profile": profile, "digest": "d"}

    monkeypatch.setattr(svc, "for_sent", for_sent)
    await _process(env, [generation_reply()])
    assert asked == [("video_plan", ["C_NARIN", "C_NARIN"], {"CHAR:C_NARIN": "x.", "CHAR:C_NARIN_OLD": "x."})]
