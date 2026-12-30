"""C-07 (S3-407A), off-identity: keyframe and clip requests, and what the handlers read and write, equal the **base's**.

``fixtures/rc4_c07_pins_off_baseline.json`` holds, per scenario, as the handlers ran on a base without C-07, the
SHA-256 of
- every Gemini keyframe request with the references (addresses, views, crops) the frame stores as sent, or every
  Seedance clip submit with the submit JSON stored beside it (``requests``);
- the names of the run-store methods the handler called, in order (``reads``): what it read and wrote;
- the field names of every frame or clip document write, in order (``writes``): which fields it wrote.
It was written by running this same file there with ``RC4_C07_BASELINE_WRITE=<path>``. First on ``2bb20bd6``
(integration before C-07); re-recorded for #1080 (SYNC-1080, 2026-12-02) on the tree ``git merge-tree --write-tree
7142579e 2ab10ffd5`` (``8c15cb3f``: Rafi's sandbox merge with #1080, plus E-03, without C-07). The only differences
from the first recording are #1080's always-on parts: native audio (``generate_audio`` true, the sound line and the
``.native.json`` report), the one-framing line, and scene text (``get_run`` read, ``sceneText*`` fields written).
Evidence: ``docs/audit/sync-1080-2026-12-02/03-evidence.md``.

The scenarios are the ones whose pictures C-07 pins: views (zone views, place plates), identity crops, whole sheets
and state sheets:
- keyframes: identity crops x zone views x place sets x state sheets x reference integrity, on or off = 32;
- clips: identity crops x the keyframe's own references (C-03) x room rules x state sheets, on or off = 16.

On the head each scenario runs in four modes. ``requests`` must hash as the base in every mode (C-07 records, it never
changes a request); ``reads`` and ``writes`` only in ``off``:
- ``off``: ``rc4_render_pins_enabled`` off: the same requests, the same reads and the same written fields as the base;
- ``closed``: the switch on and the Step 3 records switch off (the package's gate refuses): nothing is read for the
  pins, and the document records only the refusal;
- ``wired``: the switch on, the Step 3 gate open, the project opted in, the package built through
  ``rc3_step3_package.build_for_episode`` from a store holding approved records, and the run's text read;
- ``broken``: the switch on, the gate open, and the package read raising: the draw goes on as today.

Offline and $0: no provider is called. Images are ``FIXTURE_PNG`` (``test_rc4_render_off_baseline``).
"""

from __future__ import annotations

import hashlib
import itertools
import json
import os
from pathlib import Path

import pytest

from tests.test_rc4_render_off_baseline import FIXTURE_PNG, _norm

GOLDEN = Path(__file__).parent / "fixtures" / "rc4_c07_pins_off_baseline.json"
WRITE = os.environ.get("RC4_C07_BASELINE_WRITE")
BASE = "7142579e+2ab10ffd5"  # merge-tree of the two, without C-07 (first recording: 2bb20bd6)
SWITCH = "rc4_render_pins_enabled"
FRAMES = list(itertools.product([False, True], repeat=5))
CLIPS = list(itertools.product([False, True], repeat=4))
MODES = ("off", "closed", "wired", "broken")
OUT: dict[str, dict[str, str]] = {}

P1_SHEET = "https://cdn/p1.png"
P1_WET = "https://cdn/p1-wet.png"
STEMS = {P1_SHEET: "p1", P1_WET: "p1-wet"}  # every sheet a scenario sends has crops in the cache: no crop is cut


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(_norm(value), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _check(key: str, part: str, value) -> None:
    digest = _hash(value)
    if WRITE:
        OUT.setdefault(key, {})[part] = digest
        return
    assert digest == json.loads(GOLDEN.read_text())["scenarios"][key][part], (key, part)


class Spy:
    """The run store the handler is given, logging the name of every method it calls, in order."""

    def __init__(self, runs):
        object.__setattr__(self, "_runs", runs)
        object.__setattr__(self, "calls", [])

    def __getattr__(self, name):
        value = getattr(self._runs, name)
        if callable(value):
            calls = self.calls

            def call(*args, **kwargs):
                calls.append(name)
                return value(*args, **kwargs)
            return call
        return value

    def __setattr__(self, name, value):
        setattr(self._runs, name, value)


def _crop_doc(image_ref):
    from app.core import rc3_identity

    stem = STEMS[image_ref]
    return {"key": rc3_identity.crop_key(image_ref), "status": "ok",
            "crops": {kind: f"https://cdn/{stem}-{kind}.png" for kind in ("face", "body", "torso")}}


def _common_runs(runs, *, state: bool):
    """The reads the scenarios answer: crop cache, style profile, state sheets, identity records."""

    async def get_identity_crop(project_id, key):
        from app.core import rc3_identity

        return next((_crop_doc(sheet) for sheet in STEMS if rc3_identity.crop_key(sheet) == key), None)

    async def get_style_profile(project_id):
        return None

    async def list_state_sheets(project_id):
        return [{"assetId": "CHAR:P1", "stateKey": "wet", "status": "approved", "imageRef": P1_WET,
                 "baseImageRef": P1_SHEET}] if state else []

    async def list_identity_records(project_id):
        return {}

    runs.get_identity_crop, runs.get_style_profile = get_identity_crop, get_style_profile
    runs.list_state_sheets, runs.list_identity_records = list_state_sheets, list_identity_records


def _mode(monkeypatch, settings, mode: str, runs=None) -> dict:
    """Sets C-07 for ``mode``. Returns what the pins asked of the package and the text: ``{"built": [...],
    "texts": [...]}`` (empty for ``off`` and ``closed``)."""
    seen: dict = {"built": [], "texts": []}
    if SWITCH not in type(settings).model_fields:  # the base: only ``off`` exists
        if mode != "off":
            pytest.skip("C-07 is not on the base")
        return seen
    monkeypatch.setattr(settings, SWITCH, mode != "off")
    if mode in ("off", "closed"):
        return seen
    from tests.test_rc4_render_c07_pins import open_gate

    open_gate(monkeypatch, settings, seen, runs=runs, broken=mode == "broken")
    return seen


# --- keyframes -----------------------------------------------------------------------------------------------------


def _frame_scenario(monkeypatch, state, handler, *, identity, zones, place, states, integrity):
    from app.core import rc3_scene_graph
    from app.services import rc3_places as places_service
    from tests.test_rc3_places import RECORD

    async def download(url):
        state.downloads.append(url)
        return FIXTURE_PNG

    async def people(runs, job, project_id, image_ref, image=None, *, check_now=True, record=None):
        return {"status": "pass"}

    monkeypatch.setattr(handler, "download_image", download)
    monkeypatch.setattr(places_service, "people_check", people)
    runs = state.runs
    runs.direction["assetSources"]["BG:L1"].update(sheetType="background", docId="b1")
    background = {"id": "b1", "name": "Alley", "matchedLocationId": "L1", "description": "alley medium",
                  "angles": [{"angle": "front", "imageRef": "https://cdn/a.png"},
                             {"angle": "medium", "imageRef": "https://cdn/a-medium.png"},
                             {"angle": "view:doorway", "rc3View": True, "description": "doorway hallway",
                              "imageRef": "https://cdn/a-door.png"},
                             # A plate drawn from an earlier master (stale: integrity skips it), then a current one.
                             {"angle": "view:left-wall", "rc3View": True, "description": "left wall",
                              "imageRef": "https://cdn/a-left.png", "faces": "left",
                              "baseImageRef": "https://cdn/a-medium-old.png"},
                             {"angle": "view:left-wall-new", "rc3View": True, "description": "left wall again",
                              "imageRef": "https://cdn/a-left-new.png", "faces": "left",
                              "baseImageRef": "https://cdn/a-medium.png"}]}
    runs.backgrounds = [background]
    if states:
        runs.direction["shotStates"] = {"SH1": [{"assetId": "CHAR:P1", "stateKey": "wet", "stateText": "wet"}]}
    _common_runs(runs, state=states)

    async def get_place_record(project_id, background_id):
        return {**RECORD, "zones": {}}

    async def get_background(project_id, background_id):
        return background

    runs.get_place_record, runs.get_background = get_place_record, get_background
    monkeypatch.setattr(places_service.rc3_places, "faced_wall", lambda spec, record: "left")
    monkeypatch.setattr(rc3_scene_graph, "places_for_shot",
                        lambda direction_doc, shot_id, first_frame=False: ["doorway hallway"])
    for name, value in (("rc3_identity_assets_enabled", identity), ("rc3_zone_views_enabled", zones),
                        ("rc3_place_sets_enabled", place), ("rc3_state_refs_enabled", states),
                        ("rc3_reference_integrity_enabled", integrity)):
        monkeypatch.setattr(handler.settings, name, value)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("identity,zones,place,states,integrity", FRAMES)
async def test_keyframe_requests_reads_and_writes_equal_the_base(monkeypatch, identity, zones, place, states,
                                                                   integrity, mode):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests import test_rc3_frame_handler as ft

    state = ft.env.__wrapped__(monkeypatch)
    _frame_scenario(monkeypatch, state, handler, identity=identity, zones=zones, place=place, states=states,
                    integrity=integrity)
    spy = Spy(state.runs)
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: spy)
    seen = _mode(monkeypatch, handler.settings, mode, state.runs)

    result = await handler.process_rc3_frame("frame-1")
    assert result["status"] == "completed"
    key = f"frame i{identity:d} z{zones:d} p{place:d} s{states:d} g{integrity:d}"
    requests = [r.model_dump() for r, _ in state.provider.requests]
    assert requests and all(img == FIXTURE_PNG for r in requests for img in r["reference_images"]), key
    # The images go as bytes (all ``FIXTURE_PNG``), so the addresses the frame stores as sent are hashed with them.
    _check(key, "requests", {"requests": requests, "references": state.runs.frame.get("references"),
                             "identityRefs": state.runs.frame.get("identityRefs")})
    writes = [sorted(w) for w in state.runs.writes]
    if mode == "off":
        _check(key, "reads", [c for c in spy.calls])
        _check(key, "writes", writes)
        assert all("renderPins" not in w for w in state.runs.writes), key
        assert seen == {"built": [], "texts": []}, key
        return
    pins = state.runs.frame["renderPins"]
    assert pins["imageKey"] == state.runs.frame["imageKey"], key
    if mode == "closed":
        assert pins["refused"] == "OFF" and pins["records"] == pins["views"] == pins["crops"] == [], key
        assert seen == {"built": [], "texts": []}, key  # refused before anything is read
    elif mode == "broken":
        assert pins["refused"] == "read_failed" and pins["views"] == [], key
    else:
        assert pins["refused"] is None and len(seen["built"]) == 1 and seen["texts"], key
        assert {r["id"] for r in pins["records"]} >= {"P1"}, key
        crops = {(c["assetId"], c["crop"]) for c in pins["crops"]}
        assert crops == ({("CHAR:P1", "face"), ("CHAR:P1", "body")} if identity else set()), key
        assert [v["assetId"] for v in pins["views"]] == ["BG:L1"], key


# --- clips ---------------------------------------------------------------------------------------------------------


def _keyframe_doc(state_ref: bool) -> dict:
    sheet = {"assetId": "CHAR:P1", "role": "sheet", "name": "P1", "imageRef": P1_WET if state_ref else P1_SHEET}
    return {"references": [sheet, {"assetId": "BG:L1", "role": "background", "name": "Alley", "view": "left-wall",
                                   "imageRef": "https://cdn/a-left.png"}],
            "placeSet": {"BG:L1": {"wall": "left", "view": "left-wall", "reason": "faces_wall", "people": "pass"}},
            "roomSet": {"faced": "W", "source": "solver", "outside": False},
            "cameraShadow": {"status": "solved", "shotState": {"walls": {"faced": "W"}}}}


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("identity,keyrefs,room,states", CLIPS)
async def test_clip_submits_reads_and_writes_equal_the_base(monkeypatch, identity, keyrefs, room, states, mode):
    from app.workers.handlers import rc3_clip_generation as handler
    from tests import test_rc3_clip_handler as ct
    from tests.test_rc3_room_rules_w1 import NARIN

    state = ct.env.__wrapped__(monkeypatch)
    runs = state.runs
    runs.direction["assetSources"]["CHAR:P1"].update(sheetType="prop", docId="d1", imageRef=P1_SHEET)
    runs.direction["assetSources"]["BG:L1"].update(sheetType="background", docId="b1")
    runs.frames[0].update({"inputReferences": None, **_keyframe_doc(states)})
    if states:
        runs.direction["shotStates"] = {"SH1": [{"assetId": "CHAR:P1", "stateKey": "wet", "stateText": "wet"}]}
    _common_runs(runs, state=states)

    async def get_place_record(project_id, background_id):
        return NARIN

    runs.get_place_record = get_place_record
    for name, value in (("rc3_identity_assets_enabled", identity), ("rc4_clip_keyframe_refs_enabled", keyrefs),
                        ("rc3_room_rules_enabled", room), ("rc3_place_sets_enabled", True),
                        ("rc3_state_refs_enabled", states)):
        monkeypatch.setattr(handler.settings, name, value)
    spy = Spy(runs)
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: spy)
    seen = _mode(monkeypatch, handler.settings, mode, runs)

    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed"
    key = f"clip i{identity:d} k{keyrefs:d} r{room:d} s{states:d}"
    _check(key, "requests", {"submits": [s.model_dump() for inst in ct.FakeSeedance.instances for s, _ in inst.submits],
                             "json": state.json})
    writes = [sorted(set(fields) - ct.MODEL_FIELDS) for _, fields in runs.writes]
    if mode == "off":
        _check(key, "reads", list(spy.calls))
        _check(key, "writes", writes)
        assert all("renderPins" not in fields for _, fields in runs.writes), key
        assert seen == {"built": [], "texts": []}, key
        return
    pins = runs.clips["SH1"]["renderPins"]
    assert pins["jobId"] == "clip-SH1", key
    if mode == "closed":
        assert pins["refused"] == "OFF" and pins["keyframe"] is None and seen == {"built": [], "texts": []}, key
    elif mode == "broken":
        assert pins["refused"] == "read_failed" and pins["keyframe"] is None, key
    else:
        assert pins["refused"] is None and len(seen["built"]) == 1, key
        # The keyframe was drawn before C-07: it has no pins of its own to check.
        assert pins["keyframe"] == {"imageKey": "k-SH1", "checked": False, "reason": "no_pins", "changed": []}, key


def test_zz_the_baseline_covers_every_scenario():
    keys = {f"frame i{a:d} z{b:d} p{c:d} s{d:d} g{e:d}" for a, b, c, d, e in FRAMES} | {
        f"clip i{a:d} k{b:d} r{c:d} s{d:d}" for a, b, c, d in CLIPS}
    if WRITE:
        assert set(OUT) == keys and all(set(v) == {"requests", "reads", "writes"} for v in OUT.values())
        Path(WRITE).write_text(json.dumps({"base": BASE, "scenarios": OUT}, indent=1, sort_keys=True) + "\n")
        return
    golden = json.loads(GOLDEN.read_text())
    assert golden["base"] == BASE and set(golden["scenarios"]) == keys and len(keys) == 48
