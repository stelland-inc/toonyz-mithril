"""Fact authority Slice 6: the reads, the route, and the refusals wired into the steps (``app.services.rc4_fact_sync``,
``GET /rc4-fact-sync``, the storyboard's ``reset=resync``, the cut job, the cut's acceptance, a clip's history entry and
the page's config flag).

Invented data only (P6). The readers the service calls (the gate's, the contract's, CC-3's, the stores) are replaced by
fakes that record what they were asked; the pure judgement is ``app.core.rc4_fact_sync``'s, tested on its own.
"""

from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.core import rc4_fact_sync as fs
from app.services import rc4_fact_sync as service

IDS = ("p", "r", "d", "s")
PIN1, PIN2 = {"version": 1, "digest": "a"}, {"version": 2, "digest": "b"}
V1 = {"base": "B1", "direction": "D1", "records": {"rec-mina": PIN1}, "pictures": {}, "places": {}}
V2 = {"base": "B2", "direction": "D1", "records": {"rec-mina": PIN2}, "pictures": {}, "places": {}}
FACTS = {"objects": [{"objectId": "bed", "label": "bed", "rotation": 0}]}


def _switches(monkeypatch, *, sync=True, gate=True, contract=True):
    from app.config import get_settings

    s = get_settings()
    monkeypatch.setattr(s, "rc4_fact_sync_enabled", sync)
    monkeypatch.setattr(s, "rc4_fact_gate_enabled", gate)
    monkeypatch.setattr(s, "rc4_render_contract_enabled", contract)


def _keyframe(image="img1", base="B1"):
    return {"shotId": "S1", "imageKey": image, "aspectRatio": "16:9",
            "factGate": {"status": "pass", "imageKey": image, "snapshot": {}, "versions": {**V1, "base": base}},
            "renderContract": {"imageKey": image, "factsDigest": "F1", "sourcesDigest": "SRC", "facts": FACTS}}


def _clip(video="v1", history=None, voice_version=3):
    return {"shotId": "S1", "videoKey": video, "history": history or [],
            "factGate": {"status": "pass", "videoKey": video, "versions": V1},
            "renderContract": {"factsDigest": "F1", "sourcesDigest": "SRC", "keyframeImageKey": "img1"},
            "lipsyncVoice": {"speaker": "Mina", "profile": {"key": "mina", "docId": "v-mina",
                                                            "version": voice_version}}}


class _Runs:
    def __init__(self):
        self.frames = [_keyframe()]
        self.clips = [_clip()]
        self.cuts = [{"cutId": "c1", "status": "completed", "videoUrl": "https://cdn/cut.mp4"},
                     {"cutId": "c0", "status": "failed"}]
        self.voices = [{"docId": "v-mina", "characterKey": "mina", "version": 3}]
        self.project = {"finalVideoUrl": "https://cdn/cut.mp4"}
        self.sheets = []
        self.direction = {"direction": {"shots": []}}
        self.storyboard = {"storyboard": {"frames": [{"shot_id": "S1"}]},
                           "factGate": {"shots": {"S1": {"status": "pass", "versions": V1}}}}
        self.asked = []

    async def list_frames(self, *ids):
        self.asked.append(("frames", ids))
        return copy.deepcopy(self.frames)

    async def list_clips(self, *ids):
        self.asked.append(("clips", ids))
        return copy.deepcopy(self.clips)

    async def list_cuts(self, *ids):
        self.asked.append(("cuts", ids))
        return copy.deepcopy(self.cuts)

    async def list_voice_profiles(self, project_id):
        if self.voices is None:
            raise RuntimeError("bible down")
        return copy.deepcopy(self.voices)

    async def list_state_sheets(self, project_id):
        if self.sheets is None:
            raise RuntimeError("sheets down")
        return copy.deepcopy(self.sheets)

    async def get_project(self, project_id):
        return self.project

    async def get_direction(self, *ids):
        return self.direction

    async def get_storyboard(self, *ids):
        return self.storyboard


@pytest.fixture
def readers(monkeypatch):
    """The readers the service calls, faked; ``state`` steers them."""
    from app.services import firestore as fstore
    from app.services import rc3_direction_step3
    from app.services import rc4_fact_gate as gate_service
    from app.services import rc4_render_contract as contract_service
    from app.services import rc4_step3_staleness

    state = SimpleNamespace(now=V1, findings=[], built={"entries": {}}, refused=None, cc3={"status": "current"},
                            compiled={"facts": FACTS, "factsDigest": "F1", "sources": "SRC"}, compile_error=None,
                            stored=None, takes={"c1": [{"shot_id": "S1", "video_key": "v1"}]}, job_error=None,
                            shots=["S1"], gate_kwargs=None, package_calls=0, changed=[],
                            places_error=None, places_strict=None)

    async def package(runs, project_id, run_id):
        state.package_calls += 1
        return state.built, state.refused

    async def approved_places(project_id, strict=False):
        state.places_strict = strict
        if state.places_error:
            raise state.places_error
        return {}

    async def state_sheets_for(runs, project_id, candidates, always=False):
        return []

    def step6_shots(direction_doc, storyboard_doc, frames, **kwargs):
        state.gate_kwargs = kwargs
        return {"shots": {s: {"status": "pass", "findings": list(state.findings), "versions": state.now}
                          for s in state.shots}}

    def compile_now(direction_doc, storyboard_doc, frame, shot_id, **kwargs):
        if state.compile_error:
            raise state.compile_error
        return {**state.compiled, "world": "W", "extras": None, "record": {}, "plan": {}, "rooms": {}}

    async def live_asset_sources(runs, project_id, direction):
        return {}

    async def direction_status(runs, project_id, run_id, direction_id, direction_doc, *, fresh=False):
        assert fresh is True  # the page asks with a fresh build, like the job's own check
        return state.cc3

    async def get_package(project_id, run_id, direction_id):
        return state.stored

    async def get_job(job_id):
        if state.job_error:
            raise state.job_error
        return SimpleNamespace(rc3_cut_clips=state.takes.get(job_id))

    monkeypatch.setattr(gate_service, "package", package)
    monkeypatch.setattr(gate_service, "approved_places", approved_places)
    monkeypatch.setattr(gate_service, "state_sheets_for", state_sheets_for)
    monkeypatch.setattr(gate_service, "step6_shots", step6_shots)
    monkeypatch.setattr(contract_service, "compile_now", compile_now)
    monkeypatch.setattr(fstore, "live_asset_sources", live_asset_sources)
    monkeypatch.setattr(rc4_step3_staleness, "direction_status", direction_status)
    monkeypatch.setattr(rc3_direction_step3, "get_package", get_package)
    monkeypatch.setattr(fstore, "get_job_queue_service", lambda: SimpleNamespace(get_job=get_job))
    from app.core import rc3_storyboard

    monkeypatch.setattr(rc3_storyboard, "direction_changed_shots", lambda d, s: list(state.changed))
    return state


async def _report(runs, plan_id="v"):
    return await service.episode_report(runs, IDS, runs.direction, runs.storyboard, plan_id=plan_id)


# --- the switch -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("sync, gate, on", [(True, True, True), (True, False, False), (False, True, False)])
def test_it_acts_only_with_the_fact_gate(monkeypatch, sync, gate, on):
    _switches(monkeypatch, sync=sync, gate=gate)
    assert service.enabled() is on
    assert service.enabled(SimpleNamespace(rc4_fact_sync_enabled=sync, rc4_fact_gate_enabled=gate)) is on
    assert service.enabled(SimpleNamespace()) is False


# --- the report ---------------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_everything_current_reads_each_store_once_and_says_current(monkeypatch, readers):
    _switches(monkeypatch)
    runs = _Runs()
    report = await _report(runs)
    assert report["status"] == fs.CURRENT, report
    assert [i["status"] for i in (*report["frames"], *report["keyframes"], *report["clips"], *report["cuts"])] == [
        fs.CURRENT] * 4
    assert [c["id"] for c in report["cuts"]] == ["c1"] and report["cuts"][0]["finalVideo"] is True  # finished only
    assert readers.package_calls == 1 and readers.gate_kwargs["rooms"] == {}
    assert [a for a, _ in runs.asked] == ["frames", "clips", "cuts"]
    assert report["notes"] == []


@pytest.mark.asyncio
async def test_a_changed_record_marks_05_the_keyframe_the_clip_and_the_cut(monkeypatch, readers):
    _switches(monkeypatch)
    readers.now = V2
    readers.cc3 = {"status": "changed", "changed": ["rec-mina"]}
    readers.built = {"entries": {"rec-mina": {"kind": "person", "version": 2, "facts": {"shared.gender": "male"},
                                              "states": {}}}}
    readers.stored = {"status": "STORED", "packageJson": json.dumps({"entries": {"rec-mina": {
        "kind": "person", "version": 1, "facts": {"shared.gender": "female"}, "states": {}}}})}
    report = await _report(_Runs())
    assert report["direction"]["status"] == fs.STALE
    assert [(c["kind"], c["subject"]) for c in report["direction"]["causes"]] == [(fs.GENDER, "rec-mina")]
    frame = report["frames"][0]
    assert {c["kind"] for c in frame["causes"]} == {fs.GENDER, fs.UPSTREAM}
    assert {c["kind"] for c in report["keyframes"][0]["causes"]} == {fs.GENDER, fs.UPSTREAM}
    clip = report["clips"][0]
    assert clip["status"] == fs.STALE and {c["kind"] for c in clip["causes"]} >= {fs.UPSTREAM, fs.GENDER}
    cut = report["cuts"][0]
    assert cut["status"] == fs.STALE and cut["finalVideo"] is True
    assert report["summary"]["byLayer"] == {"direction": 1, "frame": 1, "keyframe": 1, "clip": 1, "cut": 1}


@pytest.mark.asyncio
async def test_a_new_voice_version_marks_only_the_clip_and_its_cut(monkeypatch, readers):
    _switches(monkeypatch)
    runs = _Runs()
    runs.voices = [{"docId": "v-mina", "characterKey": "mina", "version": 4}]
    report = await _report(runs)
    assert [i["status"] for i in (*report["frames"], *report["keyframes"])] == [fs.CURRENT, fs.CURRENT]
    assert report["clips"][0]["offers"] == [{"action": fs.REVOICE_CLIP, "paid": True}]
    assert report["cuts"][0]["status"] == fs.STALE


@pytest.mark.asyncio
async def test_a_turned_object_marks_the_keyframe_by_its_facing(monkeypatch, readers):
    _switches(monkeypatch)
    readers.compiled = {"facts": {"objects": [{"objectId": "bed", "label": "bed", "rotation": 90}]},
                        "factsDigest": "F2", "sources": "SRC"}
    report = await _report(_Runs())
    assert [(c["kind"], c["subject"]) for c in report["keyframes"][0]["causes"]] == [(fs.FACING, "bed")]
    assert report["clips"][0]["status"] == fs.STALE


@pytest.mark.asyncio
async def test_what_cannot_be_read_is_unknown_never_current(monkeypatch, readers):
    _switches(monkeypatch)
    readers.compile_error = ValueError("no layout")
    readers.cc3 = None  # CC-3 off: the Direction is not checked here
    readers.built, readers.refused = None, "READ_FAILED"
    runs = _Runs()
    runs.voices = None
    readers.job_error = RuntimeError("job store down")
    report = await _report(runs)
    assert report["keyframes"][0]["status"] == fs.UNKNOWN and report["clips"][0]["status"] == fs.UNKNOWN
    assert report["direction"]["status"] == fs.UNKNOWN and report["cuts"][0]["status"] == fs.UNKNOWN
    assert report["notes"] == ["step3_package:READ_FAILED", "direction:not_checked", "voices:not_read"]


@pytest.mark.asyncio
@pytest.mark.parametrize("break_it, note", [("places", "places:not_read"), ("sheets", "state_sheets:not_read"),
                                            ("package", "step3_package:READ_FAILED")])
async def test_a_failed_read_is_never_judged_as_a_change(monkeypatch, readers, break_it, note):
    """Review R-4: with the facts unreadable, nothing made from them is stale with an invented reason: every frame,
    keyframe and clip is unknown (and still refused in a cut). The places are read strictly."""
    _switches(monkeypatch)
    readers.now = V2  # what an empty read would compare as a change
    runs = _Runs()
    if break_it == "places":
        readers.places_error = RuntimeError("down")
    elif break_it == "sheets":
        runs.sheets = None
    else:
        readers.built, readers.refused = None, "READ_FAILED"
    report = await _report(runs)
    assert readers.places_strict is True
    for item in (*report["frames"], *report["keyframes"], *report["clips"]):
        assert item["status"] == fs.UNKNOWN, item
        assert ("unchecked", "reads") in {(c["kind"], c["subject"]) for c in item["causes"]}
    assert report["cuts"][0]["status"] == fs.UNKNOWN and note in report["notes"]
    assert report["summary"]["stale"] == 0


@pytest.mark.asyncio
async def test_no_contract_is_compiled_from_failed_reads(monkeypatch, readers):
    """Re-review N-1: with the facts unreadable, the contract is not compiled (it would miss every height and name a
    size change); the keyframe and the clip are unknown, with no invented reason."""
    _switches(monkeypatch)
    from app.services import rc4_render_contract as contract_service

    compiled = []

    def compile_now(direction_doc, storyboard_doc, frame, shot_id, **kwargs):
        compiled.append(shot_id)
        return {"facts": {"people": []}, "factsDigest": "F-missing-heights", "sources": "SRC"}

    monkeypatch.setattr(contract_service, "compile_now", compile_now)
    readers.built, readers.refused = None, "READ_FAILED"
    report = await _report(_Runs())
    assert compiled == []
    for item in (*report["keyframes"], *report["clips"]):
        assert item["status"] == fs.UNKNOWN
        assert {c["kind"] for c in item["causes"]} == {fs.UNCHECKED}, item


@pytest.mark.asyncio
async def test_a_shot_whose_facts_cannot_be_read_is_unknown_alone(monkeypatch, readers):
    from app.services import rc4_fact_gate as gate_service

    _switches(monkeypatch)
    readers.now = V2
    readers.shots = ["S1", "S2"]
    real = gate_service.step6_shots

    def step6(*a, **k):
        out = real(*a, **k)
        out["shots"]["S2"]["findings"] = [{"code": "FACT_SOURCE_UNAVAILABLE", "level": "hold"}]
        return out

    monkeypatch.setattr(gate_service, "step6_shots", step6)
    runs = _Runs()
    runs.storyboard = {**runs.storyboard, "factGate": {"shots": {s: {"status": "pass", "versions": V1}
                                                                 for s in ("S1", "S2")}}}
    report = await _report(runs, plan_id=None)
    assert {f["id"]: f["status"] for f in report["frames"]} == {"S1": fs.STALE, "S2": fs.UNKNOWN}


@pytest.mark.asyncio
async def test_the_newest_cuts_are_read_and_the_final_video_always(monkeypatch, readers):
    """Review R-8: newest first by when they were made, the project's final video first of all, the rest noted."""
    from datetime import datetime, timezone

    _switches(monkeypatch)
    monkeypatch.setattr(service, "MOST_CUTS", 2)
    at = lambda day: datetime(2026, 12, day, tzinfo=timezone.utc)  # noqa: E731
    runs = _Runs()
    runs.cuts = [{"cutId": "a-old-final", "status": "completed", "videoUrl": "https://cdn/cut.mp4", "createdAt": at(1)},
                 {"cutId": "b", "status": "completed", "videoUrl": "u-b", "createdAt": at(3)},
                 {"cutId": "c", "status": "completed", "videoUrl": "u-c", "createdAt": at(5)},
                 {"cutId": "d-no-time", "status": "completed", "videoUrl": "u-d"},
                 {"cutId": "e", "status": "failed", "createdAt": at(9)}]
    report = await _report(runs)
    assert [c["id"] for c in report["cuts"]] == ["a-old-final", "c"]
    assert report["cuts"][0]["finalVideo"] is True
    assert "cuts:2_older_not_read" in report["notes"]
    assert [c["cutId"] for c in service._newest_cuts(runs.cuts[:4], None)] == ["c", "b", "a-old-final", "d-no-time"]


@pytest.mark.asyncio
async def test_without_a_plan_no_clip_cut_or_voice_is_read(monkeypatch, readers):
    _switches(monkeypatch)
    runs = _Runs()
    report = await _report(runs, plan_id=None)
    assert report["clips"] == [] and report["cuts"] == [] and [a for a, _ in runs.asked] == ["frames"]


@pytest.mark.asyncio
async def test_the_contract_off_reads_no_compile_and_a_failed_report_is_unknown(monkeypatch, readers):
    _switches(monkeypatch, contract=False)
    readers.compile_error = AssertionError("not read with the contract off")
    report = await _report(_Runs())
    assert report["status"] == fs.CURRENT
    readers.shots = None  # the gate's answer cannot be walked
    failed = await _report(_Runs())
    assert failed["status"] == fs.UNKNOWN and failed["notes"] == ["report:failed"]


@pytest.mark.asyncio
async def test_a_keyframe_not_drawn_yet_is_not_listed_and_the_1027_mark_names_the_frame(monkeypatch, readers):
    _switches(monkeypatch)
    runs = _Runs()
    runs.frames = [{"shotId": "S1"}]
    readers.changed = ["S1"]
    report = await _report(runs, plan_id=None)
    assert report["keyframes"] == []
    assert [(c["kind"], c["subject"]) for c in report["frames"][0]["causes"]] == [(fs.INSTRUCTIONS, "S1")]


# --- the cut and its acceptance ----------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_cut_refuses_a_stale_or_unchecked_take_and_lets_a_current_one_through(monkeypatch, readers):
    _switches(monkeypatch)
    runs = _Runs()
    clips = {"S1": _clip(history=[{"videoKey": "v0"}])}
    assert await service.cut_refusal(runs, IDS, "v", [{"shot_id": "S1", "video_key": "v1"}], clips) is None
    text = await service.cut_refusal(runs, IDS, "v", [{"shot_id": "S1", "video_key": "v0"}], clips)
    assert text.startswith(fs.CUT_REFUSED) and "nothing shows what the clip of S1" in text
    readers.now = V2
    text = await service.cut_refusal(runs, IDS, "v", [{"shot_id": "S1", "video_key": "v1"}], clips)
    assert "made before an approved fact changed" in text


@pytest.mark.asyncio
async def test_a_failed_read_refuses_the_cut(monkeypatch, readers):
    _switches(monkeypatch)
    runs = _Runs()

    async def broken(*ids):
        raise RuntimeError("down")

    runs.get_direction = broken
    text = await service.cut_refusal(runs, IDS, "v", [{"shot_id": "S1", "video_key": "v1"}], {"S1": _clip()})
    assert text.startswith(fs.CUT_REFUSED)


@pytest.mark.asyncio
async def test_acceptance_is_refused_for_a_stale_or_unknown_cut_and_when_it_cannot_be_checked(monkeypatch, readers):
    _switches(monkeypatch)
    runs = _Runs()
    assert await service.accept_refusal(runs, IDS, "v", "c1", runs.cuts[0]) is None
    readers.now = V2
    assert "made before an approved fact changed" in await service.accept_refusal(runs, IDS, "v", "c1", runs.cuts[0])
    readers.now = V1
    readers.takes = {"c1": [{"shot_id": "S1", "video_key": "v-old"}]}  # a take with no record: unknown
    assert "Nothing shows what" in await service.accept_refusal(runs, IDS, "v", "c1", runs.cuts[0])
    readers.takes = {}  # the job keeps no takes: the check cannot run (review R-5)
    assert await service.accept_refusal(runs, IDS, "v", "c1", runs.cuts[0]) == service.CHECK_FAILED

    async def broken(*ids):
        raise RuntimeError("down")

    runs.get_direction = broken
    readers.takes = {"c1": [{"shot_id": "S1", "video_key": "v1"}]}
    assert await service.accept_refusal(runs, IDS, "v", "c1", runs.cuts[0]) == service.CHECK_FAILED


# --- the 05 update ------------------------------------------------------------------------------------------------------


@pytest.fixture
def resync_reads(monkeypatch, readers):
    from app.services import rc4_fact_gate as gate_service

    seen = {}

    def shot(direction_doc, shot_id, **kwargs):
        seen.update(kwargs, shot_id=shot_id)
        return {"findings": list(seen.get("findings_out", [])), "versions": seen.get("versions_out", V2)}

    monkeypatch.setattr(gate_service, "shot", shot)
    return seen


@pytest.mark.asyncio
async def test_the_05_update_checks_the_new_words_against_the_records_now(monkeypatch, resync_reads, readers):
    _switches(monkeypatch)
    runs = _Runs()
    # The record moved from version 1 to 2 by its redrawn sheet alone, which no words describe.
    readers.stored = {"status": "STORED", "packageJson": json.dumps({"entries": {"rec-mina": {
        "kind": "person", "version": 1, "facts": {}, "states": {}, "sheet": "s1"}}})}
    readers.built = {"entries": {"rec-mina": {"kind": "person", "version": 2, "facts": {}, "states": {},
                                              "sheet": "s2"}}}
    checked = await service.resync_check(runs, "p", "r", runs.direction, runs.storyboard, "S1",
                                         {"shot_id": "S1", "start_state": "new words"}, direction_id="d")
    assert checked["holds"] == [] and checked["stamp"]["versions"]["records"] == {"rec-mina": PIN2}
    assert resync_reads["frame"]["start_state"] == "new words" and resync_reads["shot_id"] == "S1"
    resync_reads["findings_out"] = [{"level": "hold", "code": "FACT_OUTFIT_CONFLICT"}]
    checked = await service.resync_check(runs, "p", "r", runs.direction, runs.storyboard, "S1", {"shot_id": "S1"},
                                         direction_id="d")
    assert checked["holds"] == ["FACT_OUTFIT_CONFLICT"]


@pytest.mark.asyncio
async def test_the_05_update_refuses_a_change_no_text_check_covers(monkeypatch, resync_reads, readers):
    """Review R-1, R-2: a gender change (or one not known finer, or no earlier stamp, or a changed Direction shot
    without the contract) is never cleared for free, whatever the text checks say."""
    _switches(monkeypatch, contract=False)
    runs = _Runs()
    readers.stored = {"status": "STORED", "packageJson": json.dumps({"entries": {"rec-mina": {
        "kind": "person", "version": 1, "facts": {"shared.gender": "female"}, "states": {}}}})}
    readers.built = {"entries": {"rec-mina": {"kind": "person", "version": 2, "facts": {"shared.gender": "male"},
                                              "states": {}}}}
    check = lambda board: service.resync_check(runs, "p", "r", runs.direction, board, "S1", {"shot_id": "S1"},  # noqa
                                               direction_id="d")
    assert (await check(runs.storyboard))["holds"] == ["FACT_SYNC_REWRITE_NEEDED:gender"]
    # re-review: an outfit change and a prop change are not fully checked against the words either
    outfit = {"kind": "outfit"}
    readers.stored = {"status": "STORED", "packageJson": json.dumps({"entries": {"rec-mina": {
        "kind": "person", "version": 1, "facts": {"states.s1.outfit": "red hoodie"}, "states": {"s1": outfit}}}})}
    readers.built = {"entries": {"rec-mina": {"kind": "person", "version": 2, "facts": {
        "states.s1.outfit": "blue hoodie"}, "states": {"s1": outfit}}}}
    assert (await check(runs.storyboard))["holds"] == ["FACT_SYNC_REWRITE_NEEDED:outfit"]
    readers.stored = {"status": "STORED", "packageJson": json.dumps({"entries": {"rec-mina": {
        "kind": "prop", "version": 1, "facts": {"shared.colour": "silver"}, "states": {}}}})}
    readers.built = {"entries": {"rec-mina": {"kind": "prop", "version": 2, "facts": {"shared.colour": "gold"},
                                              "states": {}}}}
    assert (await check(runs.storyboard))["holds"] == ["FACT_SYNC_REWRITE_NEEDED:object"]
    # spot-check S-1 / T-1: a redrawn sheet does not hide a renamed person
    readers.stored = {"status": "STORED", "packageJson": json.dumps({"entries": {"rec-mina": {
        "kind": "person", "version": 1, "facts": {}, "states": {}, "sheet": "s1", "display": {"ko": "미나"}}}})}
    readers.built = {"entries": {"rec-mina": {"kind": "person", "version": 2, "facts": {}, "states": {},
                                              "sheet": "s2", "display": {"ko": "민아"}}}}
    assert (await check(runs.storyboard))["holds"] == ["FACT_SYNC_REWRITE_NEEDED:character"]
    readers.stored = {"status": "STORED", "packageJson": json.dumps({"entries": {"rec-mina": {
        "kind": "person", "version": 1, "facts": {"shared.gender": "female"}, "states": {}}}})}
    readers.built = {"entries": {"rec-mina": {"kind": "person", "version": 2, "facts": {"shared.gender": "male"},
                                              "states": {}}}}
    readers.stored = None  # the finer reason is not known: the record's own kind
    assert (await check(runs.storyboard))["holds"] == ["FACT_SYNC_REWRITE_NEEDED:character"]
    no_stamp = {**runs.storyboard, "factGate": {"shots": {}}}
    assert (await check(no_stamp))["holds"] == ["FACT_SYNC_REWRITE_NEEDED:character"]
    readers.built = {"entries": {}}
    readers.now = V1
    resync_reads["versions_out"] = V1
    readers.changed = ["S1"]
    assert (await check(runs.storyboard))["holds"] == ["FACT_SYNC_REWRITE_NEEDED:instructions"]
    _switches(monkeypatch, contract=True)
    assert (await check(runs.storyboard))["holds"] == []


@pytest.mark.asyncio
async def test_the_05_update_never_stamps_on_a_failed_read(monkeypatch, resync_reads, readers):
    _switches(monkeypatch)
    runs = _Runs()
    readers.built = None
    with pytest.raises(service.ResyncUnavailableError):
        await service.resync_check(runs, "p", "r", runs.direction, runs.storyboard, "S1", {"shot_id": "S1"},
                                   direction_id="d")
    readers.built = {"entries": {}}
    resync_reads["findings_out"] = [{"level": "hold", "code": "FACT_SOURCE_UNAVAILABLE", "message": "not approved"}]
    with pytest.raises(service.ResyncUnavailableError, match="not approved"):
        await service.resync_check(runs, "p", "r", runs.direction, runs.storyboard, "S1", {"shot_id": "S1"},
                                   direction_id="d")
    from app.services import rc4_fact_gate as gate_service

    async def down(project_id, strict=False):
        raise RuntimeError("down")

    monkeypatch.setattr(gate_service, "approved_places", down)
    with pytest.raises(service.ResyncUnavailableError):
        await service.resync_check(runs, "p", "r", runs.direction, runs.storyboard, "S1", {"shot_id": "S1"},
                                   direction_id="d")


@pytest.fixture
def edit(monkeypatch, rc3_project_access_allowed):
    from tests import test_rc3_storyboard_route as sr

    edit_service = sr._EditService()
    monkeypatch.setattr(sr.route, "get_rc3_run_service", lambda: edit_service)
    return sr, edit_service


def _resync(monkeypatch, *, holds=(), error=None, fields=None):
    from app.services import rc4_render_contract as contract_service

    calls = []

    async def resync_check(runs, project_id, run_id, direction, doc, shot_id, frame05, *, direction_id):
        calls.append((shot_id, copy.deepcopy(frame05), direction_id))
        if error:
            raise service.ResyncUnavailableError(error)
        return {"holds": list(holds), "stamp": {"versions": {"records": {"rec-mina": PIN2}, "pictures": {}}}}

    async def recompile_plan(runs, project_id, run_id, direction, frame, shot_id, *, keyframe_fixes):
        return {"fields": dict(fields or {}), "removed": [{"field": "start_state"}] if fields else []}

    monkeypatch.setattr(service, "resync_check", resync_check)
    monkeypatch.setattr(contract_service, "recompile_plan", recompile_plan)
    return calls


@pytest.mark.asyncio
async def test_the_route_s_resync_writes_the_words_and_the_stamp_in_one_edit(monkeypatch, edit):
    sr, edit_service = edit
    _switches(monkeypatch)
    calls = _resync(monkeypatch, fields={"start_state": "Mina is asleep."})
    response = await sr.route.edit_rc3_storyboard(sr._edit_request(edit_service, reset="resync", fields=None), sr.USER)
    (args,) = edit_service.calls
    assert response.edits_appended == 1 and calls[0][1]["start_state"] == "Mina is asleep."
    assert [(r["kind"], r["field"]) for r in args[7]] == [("resync", "start_state")]
    assert edit_service.kwargs["fact_stamps"] == {sr.FIRST: {"versions": {"records": {"rec-mina": PIN2},
                                                                          "pictures": {}}}}
    assert edit_service.kwargs["source_ko_change"]["fields"] == {"start_state": None}
    assert edit_service.kwargs["source_ko_change"]["reset"] is None


@pytest.mark.asyncio
async def test_a_resync_with_nothing_to_rewrite_records_the_check_only_and_without_the_contract_rewrites_nothing(
        monkeypatch, edit):
    sr, edit_service = edit
    _switches(monkeypatch, contract=False)
    _resync(monkeypatch, fields={"start_state": "must not be read with the contract off"})
    await sr.route.edit_rc3_storyboard(sr._edit_request(edit_service, reset="resync", fields=None), sr.USER)
    (args,) = edit_service.calls
    assert [r["kind"] for r in args[7]] == ["resync"] and args[5] == edit_service.doc["storyboard"]
    assert args[7][0]["removed"] == [] and "fact_stamps" in edit_service.kwargs


@pytest.mark.asyncio
@pytest.mark.parametrize("sync, holds, error, code, status", [
    (False, (), None, "resync_off", 409),
    (True, ("FACT_OUTFIT_CONFLICT",), None, "resync_needs_rewrite", 409),
    (True, (), "down", "resync_unavailable", 503),
])
async def test_the_route_s_resync_refusals_write_nothing(monkeypatch, edit, sync, holds, error, code, status):
    sr, edit_service = edit
    _switches(monkeypatch, sync=sync)
    _resync(monkeypatch, holds=holds, error=error)
    with pytest.raises(HTTPException) as err:
        await sr.route.edit_rc3_storyboard(sr._edit_request(edit_service, reset="resync", fields=None), sr.USER)
    assert err.value.status_code == status and err.value.detail["code"] == code and edit_service.calls == []
    if holds:
        assert err.value.detail["errors"] == list(holds)


@pytest.mark.asyncio
async def test_a_resync_needs_a_shot_and_other_resets_pass_no_stamp(monkeypatch, edit):
    sr, edit_service = edit
    _switches(monkeypatch)
    _resync(monkeypatch)
    with pytest.raises(HTTPException) as err:
        await sr.route.edit_rc3_storyboard(sr._edit_request(edit_service, reset="resync", fields=None, shot_id=None),
                                           sr.USER)
    assert err.value.detail["code"] == "shot_not_found"
    await sr.route.edit_rc3_storyboard(sr._edit_request(edit_service), sr.USER)
    assert "fact_stamps" not in edit_service.kwargs


# --- the read route ------------------------------------------------------------------------------------------------------


@pytest.fixture
def route_env(monkeypatch):
    from app.api.routes import rc4_fact_sync as route

    asked = []

    async def allowed(project_id, user):
        asked.append(("project", project_id))

    async def series(project_id, user):
        asked.append(("series", project_id))

    runs = _Runs()
    monkeypatch.setattr(route, "require_project_access", allowed)
    monkeypatch.setattr(route, "require_series_of_project_access", series)
    from app.services import firestore as fstore

    monkeypatch.setattr(fstore, "get_rc3_run_service", lambda: runs)
    reports = []

    async def episode_report(runs_, ids, direction, storyboard, *, plan_id=None):
        reports.append((ids, plan_id))
        return {"status": "current"}

    monkeypatch.setattr(service, "episode_report", episode_report)
    return route, runs, asked, reports


@pytest.mark.asyncio
async def test_the_route_is_404_while_off_and_reads_nothing(monkeypatch, route_env):
    route, runs, asked, reports = route_env
    _switches(monkeypatch, sync=False)
    with pytest.raises(HTTPException) as err:
        await route.fact_sync(SimpleNamespace(uid="u"), "p", "r", "d", "s", None)
    assert err.value.status_code == 404 and err.value.detail["code"] == "fact_sync_disabled"
    assert asked == [] and reports == []


@pytest.mark.asyncio
async def test_the_route_checks_access_then_answers_the_report(monkeypatch, route_env):
    route, runs, asked, reports = route_env
    _switches(monkeypatch)
    assert await route.fact_sync(SimpleNamespace(uid="u"), "p", "r", "d", "s", "v") == {"status": "current"}
    assert asked == [("project", "p"), ("series", "p")] and reports == [(("p", "r", "d", "s"), "v")]
    runs.storyboard = None
    with pytest.raises(HTTPException) as err:
        await route.fact_sync(SimpleNamespace(uid="u"), "p", "r", "d", "s", None)
    assert err.value.status_code == 404 and err.value.detail["code"] == "not_found"
    runs.direction = None
    with pytest.raises(HTTPException):
        await route.fact_sync(SimpleNamespace(uid="u"), "p", "r", "d", "s", None)


def test_the_route_is_mounted_behind_the_rc3_gate():
    from app.api import rc3_gate
    from app.api.routes import rc4_fact_sync as route

    assert route.router in rc3_gate.RC3_ROUTERS


@pytest.mark.asyncio
@pytest.mark.parametrize("gate, sync, sent", [(True, True, True), (True, False, False), (False, True, False)])
async def test_the_page_is_told_fact_sync_runs_only_with_the_gate(monkeypatch, gate, sync, sent):
    from app.api.routes import rc3_approvals

    _switches(monkeypatch, gate=gate, sync=sync)
    config = await rc3_approvals.rc3_config(None)
    assert ("factSync" in config) is sent and config.get("factSync", True) is True


# --- the cut job, its acceptance and the history entry ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_accept_route_refuses_a_stale_cut_and_writes_nothing(monkeypatch):
    from tests import test_rc3_export_check as ec

    accept = ec.accept.__wrapped__(monkeypatch)  # the export check's own fixture body, as its neighbours use it
    runs = accept({"status": "completed", "videoUrl": "u", "manifest": {"verdict": "blocked", "blocking": ["X"]}})
    _switches(monkeypatch)
    calls = []

    async def accept_refusal(runs_, ids, plan_id, cut_id, cut):
        calls.append((ids, plan_id, cut_id))
        return "stale"

    monkeypatch.setattr(service, "accept_refusal", accept_refusal)
    from app.api.routes import rc3_cut_jobs as cut_route

    with pytest.raises(HTTPException) as err:
        await cut_route.accept_rc3_cut("cut-1", ec.REASON, ec.USER)
    assert err.value.status_code == 409 and err.value.detail == {"code": fs.ACCEPT_REFUSED, "message": "stale"}
    assert calls == [(("p", "r", "d", "s"), "v", "cut-1")] and runs.final == [] and runs.writes == []


def test_a_history_entry_keeps_what_the_draw_was_made_from_only_while_on(monkeypatch):
    from app.workers.handlers import rc3_clip_generation as clip

    laid = {"placed": [{"lineId": "l1", "profile": {"docId": "v-mina", "version": 2}}]}
    refs = [{"speaker": "Mina", "profile": {"docId": "v-mina", "version": 2}}]
    previous = {"videoKey": "v1", "factGate": {"status": "pass"}, "renderContract": {"factsDigest": "F1"},
                "dialogueLayers": laid, "referenceAudio": refs}
    _switches(monkeypatch, sync=False)
    off = clip._draw_entry(previous)
    assert not {"factGate", "renderContract", "dialogueLayers", "referenceAudio"} & set(off)
    _switches(monkeypatch)
    on = clip._draw_entry(previous)
    assert on["factGate"] == {"status": "pass"} and on["renderContract"] == {"factsDigest": "F1"}
    # re-review N-2: the voices an older draw spoke stay with it
    assert on["dialogueLayers"] == laid and on["referenceAudio"] == refs
    added = ("factGate", "renderContract", "dialogueLayers", "referenceAudio")
    assert {k: v for k, v in on.items() if k not in added} == off
    assert "factGate" not in clip._draw_entry({"videoKey": "v1"})
    _switches(monkeypatch, gate=False)
    assert "factGate" not in clip._draw_entry(previous)


@pytest.mark.asyncio
async def test_the_accept_route_off_asks_nothing_and_a_current_cut_is_accepted(monkeypatch):
    from tests import test_rc3_export_check as ec

    runs = ec.accept.__wrapped__(monkeypatch)({"status": "completed", "videoUrl": "u",
                                               "manifest": {"verdict": "blocked", "blocking": ["X"]}})
    calls = []

    async def accept_refusal(*args):
        calls.append(args)
        return None

    monkeypatch.setattr(service, "accept_refusal", accept_refusal)
    from app.api.routes import rc3_cut_jobs as cut_route

    _switches(monkeypatch, sync=False)
    assert (await cut_route.accept_rc3_cut("cut-1", ec.REASON, ec.USER))["accepted"] and calls == []
    _switches(monkeypatch)
    assert (await cut_route.accept_rc3_cut("cut-1", ec.REASON, ec.USER))["accepted"] and len(calls) == 1
    # Sandbox #1105 R2 (merged 2026-12-16): accepting a cut no longer makes it the project's final video, with the
    # switch on or off; only a final approval writes finalVideoUrl (tests/test_rc3_export_check.py).
    assert runs.final == []


@pytest.mark.asyncio
@pytest.mark.parametrize("sync", [True, False])
async def test_the_cut_job_refuses_before_any_file_is_read(monkeypatch, sync):
    from tests import test_rc3_cut_handler as cut_tests
    from app.workers.handlers import rc3_cut_generation as cut_handler

    env = cut_tests.env.__wrapped__(monkeypatch)
    _switches(monkeypatch, sync=sync)
    asked = []

    async def cut_refusal(runs, ids, plan_id, requested, clips_by_shot):
        asked.append((ids, plan_id, [r["shot_id"] for r in requested], sorted(clips_by_shot)))
        return f"{fs.CUT_REFUSED}: the clip of SH1 was made before an approved fact changed; the cut was not made"

    monkeypatch.setattr(service, "cut_refusal", cut_refusal)
    env.install(cut_tests.make_job([cut_tests.item("SH1"), cut_tests.item("SH2")]))
    result = await cut_handler.process_rc3_cut("cut-1234567890")
    if sync:
        assert result["status"] == "failed" and env.uploads == [] and env.downloads == []
        code, message = env.queue.failures[0]
        assert code == "invalid_request" and message.startswith(fs.CUT_REFUSED)
        assert asked and asked[0][2] == ["SH1", "SH2"]
    else:
        assert asked == []


# --- the edit's transaction writes the stamp ------------------------------------------------------------------------------


class _Snap:
    def __init__(self, data):
        self._data, self.exists = data, data is not None

    def to_dict(self):
        return copy.deepcopy(self._data)


class _Ref:
    def __init__(self, data):
        self.data = data

    async def get(self, transaction=None):
        return _Snap(self.data)


class _Txn:
    def __init__(self):
        self.updates = []

    def update(self, ref, fields):
        self.updates.append(fields)


@pytest.mark.asyncio
@pytest.mark.parametrize("stamps, gate_record, expected", [
    (None, {"status": "pass", "shots": {"S1": {"versions": V1}}}, None),
    ({"S1": {"versions": V2}}, {"status": "pass", "held": [], "shots": {"S1": {"versions": V1}, "S2": {"x": 1}}},
     {"status": "pass", "held": [], "shots": {"S1": {"versions": V2}, "S2": {"x": 1}}}),
    ({"S1": {"versions": V2}}, None, {"shots": {"S1": {"versions": V2}}}),
    ({"S1": {"versions": V2}}, {"shots": "junk"}, {"shots": {"S1": {"versions": V2}}}),
])
async def test_apply_storyboard_edit_merges_the_stamp_into_the_gate_record_in_the_same_write(
        monkeypatch, stamps, gate_record, expected):
    from google.cloud import firestore as gfs

    from app.core import rc3_direction, rc3_script
    from app.services import firestore as fstore

    doc = {"status": "ready", "storyboard": {"frames": []}, "storyboardDigest": "d0", "checkErrors": [],
           **({"factGate": gate_record} if gate_record is not None else {})}
    runs = fstore.Rc3RunService.__new__(fstore.Rc3RunService)
    txn = _Txn()
    runs.db = SimpleNamespace(transaction=lambda: txn)
    monkeypatch.setattr(runs, "_doc_ref", lambda *a: _Ref({}), raising=False)
    monkeypatch.setattr(runs, "_direction_ref", lambda *a: _Ref({}), raising=False)
    monkeypatch.setattr(runs, "_storyboard_ref", lambda *a: _Ref(doc), raising=False)

    def transactional(fn):
        async def run(transaction):
            return await fn(transaction)
        return run

    monkeypatch.setattr(gfs, "async_transactional", transactional)

    async def no_sheets(*a):
        return []

    monkeypatch.setattr(fstore, "changed_sheets", no_sheets)
    monkeypatch.setattr(rc3_script, "direction_is_current", lambda run, direction: True)
    monkeypatch.setattr(rc3_direction, "storyboard_is_current", lambda direction, sb: True)
    record = {"kind": "resync", "shotId": "S1", "field": None, "before": None, "after": None}
    await runs.apply_storyboard_edit("p", "r", "d", "s", "d0", {"frames": []}, "d0", [record],
                                     {"id": "u", "name": "U"}, None,
                                     **({"fact_stamps": stamps} if stamps is not None else {}))
    (fields,) = txn.updates
    assert fields.get("factGate") == expected


@pytest.mark.asyncio
async def test_list_cuts_reads_the_plan_s_cuts_each_with_its_id(monkeypatch):
    from app.services import firestore as fstore

    class _Snap:
        def __init__(self, doc_id, data):
            self.id, self._data = doc_id, data

        def to_dict(self):
            return self._data

    class _Cuts:
        async def _gen(self):
            for snap in (_Snap("job1", {"status": "completed", "cutId": "ignored"}), _Snap("job2", None)):
                yield snap

        def stream(self):
            return self._gen()

    asked = []

    class _Plan:
        def collection(self, name):
            asked.append(name)
            return _Cuts()

    runs = fstore.Rc3RunService.__new__(fstore.Rc3RunService)
    monkeypatch.setattr(runs, "_video_plan_ref", lambda *ids: asked.append(ids) or _Plan(), raising=False)
    assert await runs.list_cuts("p", "r", "d", "s", "plan") == [
        {"status": "completed", "cutId": "job1"}, {"cutId": "job2"}]
    assert asked == [("p", "r", "d", "s", "plan"), "cuts"]


# --- Slice 6 review R-9 and re-review N-4 (2026-12-16) -------------------------------------------------------------------

_HELD = "FACT_SOURCE_UNAVAILABLE"


def _held(*subjects):
    return [{"code": _HELD, "level": "hold", "subject": s} for s in subjects]


@pytest.mark.asyncio
@pytest.mark.parametrize("subjects, reason", [
    (("direction_not_owner_approved",), fs.HELD_DIRECTION),
    (("no_scene_graph",), fs.HELD_SCENE),
    (("no_step3_package",), fs.HELD_RECORDS),
    (("no_scene_graph", "direction_not_owner_approved"), fs.HELD_DIRECTION),  # the Direction is named first
    (("direction_not_owner_approved", "gate_failed"), fs.READS),  # a failed check is a failed read
    (("something_new",), fs.READS),
])
async def test_a_shot_the_gate_holds_names_why_instead_of_could_not_be_read(monkeypatch, readers, subjects, reason):
    """Re-review N-4: a shot held for a reason a retry cannot fix is named for it, on the frame, the keyframe and the
    clip; it stays unknown (never current, never stale) and its cut is still refused."""
    _switches(monkeypatch)
    readers.findings = _held(*subjects)
    report = await _report(_Runs())
    for item in (*report["frames"], *report["keyframes"], *report["clips"]):
        assert item["status"] == fs.UNKNOWN, item
        assert (fs.UNCHECKED, reason) in {(c["kind"], c["subject"]) for c in item["causes"]}, item
    assert report["cuts"][0]["status"] == fs.UNKNOWN and report["summary"]["stale"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("refused, reason, note", [
    ("records_off", fs.HELD_RECORDS, "step3_package:records_off"),
    ("NOT_OPTED_IN", fs.HELD_RECORDS, "step3_package:NOT_OPTED_IN"),
    ("READ_FAILED", fs.READS, "step3_package:READ_FAILED"),
    ("read_failed", fs.READS, "step3_package:read_failed"),
    ("source_unavailable", fs.READS, "step3_package:source_unavailable"),
])
async def test_a_refused_package_is_named_apart_from_a_failed_read(monkeypatch, readers, refused, reason, note):
    """Re-review N-4: the Step 3 package refused (switch off, not opted in, a package error) is "the records are not
    ready"; only a failed read is "could not be read". Either way nothing is judged and no contract is compiled."""
    _switches(monkeypatch)
    from app.services import rc4_render_contract as contract_service

    compiled = []
    monkeypatch.setattr(contract_service, "compile_now", lambda *a, **k: compiled.append(1))
    readers.now = V2
    readers.built, readers.refused = None, refused
    report = await _report(_Runs())
    assert compiled == [] and note in report["notes"]
    for item in (*report["frames"], *report["keyframes"], *report["clips"]):
        assert item["status"] == fs.UNKNOWN
        assert (fs.UNCHECKED, reason) in {(c["kind"], c["subject"]) for c in item["causes"]}, item


@pytest.mark.asyncio
async def test_a_failed_read_wins_over_a_held_reason(monkeypatch, readers):
    """A retry can fix a failed read: with the places unreadable, a shot also held for its Direction is "reads"."""
    _switches(monkeypatch)
    readers.places_error = RuntimeError("down")
    readers.findings = _held("direction_not_owner_approved")
    report = await _report(_Runs())
    assert {(c["kind"], c["subject"]) for c in report["keyframes"][0]["causes"]} >= {(fs.UNCHECKED, fs.READS)}
    assert (fs.UNCHECKED, fs.HELD_DIRECTION) not in {(c["kind"], c["subject"]) for c in report["keyframes"][0]["causes"]}


@pytest.mark.asyncio
async def test_with_the_pins_off_the_step6_gate_is_asked_as_before(monkeypatch, readers):
    """Review R-7 off: no pin is read and ``step6_shots`` gets no pins and no crops (the call is as before)."""
    _switches(monkeypatch)
    from app.config import get_settings
    from app.services import rc4_fact_gate as gate_service

    monkeypatch.setattr(get_settings(), "rc4_picture_pins_enabled", False)

    async def pins(*a, **k):
        raise AssertionError("no pin is read with the pins off")

    monkeypatch.setattr(gate_service, "keyframe_pins", pins)
    await _report(_Runs())
    assert "pins" not in readers.gate_kwargs and "crops" not in readers.gate_kwargs


@pytest.mark.asyncio
@pytest.mark.parametrize("crops_on, identity_on, crops", [(True, True, True), (True, False, False),
                                                          (False, True, False)])
async def test_with_the_pins_on_each_shot_s_pins_reach_the_step6_gate(monkeypatch, readers, crops_on, identity_on,
                                                                     crops):
    """Review R-7: the per-shot pins reach ``step6_shots``; the crops are compared only as the clip gate compares them
    (the approved crops and the identity pictures both on). One pin read for the episode."""
    _switches(monkeypatch)
    from app.config import get_settings
    from app.services import rc4_fact_gate as gate_service

    s = get_settings()
    monkeypatch.setattr(s, "rc4_picture_pins_enabled", True)
    monkeypatch.setattr(s, "rc4_approved_crops_enabled", crops_on)
    monkeypatch.setattr(s, "rc3_identity_assets_enabled", identity_on)
    calls = []

    async def keyframe_pins(project_id, built, storyboard_doc, frames, *, failed=None):
        calls.append((project_id, built, [f.get("shotId") for f in frames]))
        return {"S1": {"CHAR:mina": {"imageRef": "u"}}}

    monkeypatch.setattr(gate_service, "keyframe_pins", keyframe_pins)
    await _report(_Runs())
    assert calls == [("p", readers.built, ["S1"])]
    assert readers.gate_kwargs["pins"] == {"S1": {"CHAR:mina": {"imageRef": "u"}}}
    assert readers.gate_kwargs["crops"] is crops


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["one", "all"])
async def test_a_pin_that_cannot_be_read_leaves_only_its_shots_unknown(monkeypatch, readers, how):
    """Review R-7 with R-4's rule: a failed pin read is noted and leaves the shots that read it unknown ("reads"), never
    a change; a reader that fails outright leaves every shot unknown."""
    _switches(monkeypatch)
    from app.config import get_settings
    from app.services import rc4_fact_gate as gate_service

    monkeypatch.setattr(get_settings(), "rc4_picture_pins_enabled", True)
    readers.shots = ["S1", "S2"]

    async def keyframe_pins(project_id, built, storyboard_doc, frames, *, failed=None):
        if how == "all":
            raise RuntimeError("down")
        failed.add("CHAR:jun")
        return {"S1": {"CHAR:mina": None}, "S2": {"CHAR:jun": None}}

    monkeypatch.setattr(gate_service, "keyframe_pins", keyframe_pins)
    runs = _Runs()
    runs.storyboard = {**runs.storyboard, "factGate": {"shots": {s: {"status": "pass", "versions": V1}
                                                                 for s in ("S1", "S2")}}}
    report = await _report(runs, plan_id=None)
    assert "picture_pins:not_read" in report["notes"]
    frames = {f["id"]: f for f in report["frames"]}
    assert frames["S2"]["status"] == fs.UNKNOWN
    assert [(c["kind"], c["subject"]) for c in frames["S2"]["causes"]] == [(fs.UNCHECKED, fs.READS)]
    assert frames["S1"]["status"] == (fs.CURRENT if how == "one" else fs.UNKNOWN)


@pytest.mark.asyncio
async def test_the_05_update_refuses_plainly_while_the_direction_is_not_approved(monkeypatch, resync_reads, readers):
    """Review R-9: an unapproved Direction is not a failed read: its own refusal, so the page says to approve it."""
    _switches(monkeypatch)
    runs = _Runs()
    resync_reads["findings_out"] = _held("no_scene_graph", "direction_not_owner_approved")
    with pytest.raises(service.ResyncDirectionNotApprovedError):
        await service.resync_check(runs, "p", "r", runs.direction, runs.storyboard, "S1", {"shot_id": "S1"},
                                   direction_id="d")
    resync_reads["findings_out"] = _held("no_scene_graph")
    with pytest.raises(service.ResyncUnavailableError):
        await service.resync_check(runs, "p", "r", runs.direction, runs.storyboard, "S1", {"shot_id": "S1"},
                                   direction_id="d")


@pytest.mark.asyncio
async def test_the_route_answers_409_approve_the_direction_first_and_writes_nothing(monkeypatch, edit):
    sr, edit_service = edit
    _switches(monkeypatch)
    _resync(monkeypatch)  # the contract's recompile faked as in the other route tests

    async def resync_check(*args, **kwargs):
        raise service.ResyncDirectionNotApprovedError("direction_not_owner_approved")

    monkeypatch.setattr(service, "resync_check", resync_check)
    with pytest.raises(HTTPException) as err:
        await sr.route.edit_rc3_storyboard(sr._edit_request(edit_service, reset="resync", fields=None), sr.USER)
    assert err.value.status_code == 409 and edit_service.calls == []
    assert err.value.detail["code"] == fs.RESYNC_DIRECTION_NOT_APPROVED == "resync_direction_not_approved"
    assert err.value.detail["message"] == "Approve the Direction first, then check this frame's words again"


@pytest.mark.asyncio
async def test_the_resync_stamp_written_is_fresh(monkeypatch, resync_reads, readers):
    """Review R-9: the stamp the route writes holds the versions checked now and nothing of the older entry."""
    _switches(monkeypatch)
    runs = _Runs()
    runs.storyboard = {**runs.storyboard, "factGate": {"shots": {"S1": {
        "status": "hold", "findings": [{"code": "FACT_OUTFIT_CONFLICT"}], "versions": {**V1, "fingerprint": "F1"}}}}}
    readers.built = {"entries": {}}
    resync_reads["versions_out"] = {**V2, "fingerprint": "F2"}
    checked = await service.resync_check(runs, "p", "r", runs.direction, runs.storyboard, "S1", {"shot_id": "S1"},
                                         direction_id="d")
    assert checked["stamp"] == {"versions": {"records": V2["records"], "pictures": V2["pictures"]}, "by": "resync"}
