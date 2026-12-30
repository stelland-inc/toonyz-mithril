"""C-06 (S3-205), off-identity: keyframe and clip requests that carry the LOOK block, and what the handlers read and
write, equal the **base's**.

``fixtures/rc4_c06_look_off_baseline.json`` holds, per scenario, as the handlers ran on the base ``b42811b8e`` (without
C-06), the SHA-256 of
- every Gemini keyframe request with the references the frame stores as sent, or every Seedance clip submit with the
  submit JSON stored beside it (``requests``);
- the names of the run-store methods the handler called, in order (``reads``);
- the field names of every frame or clip document write, in order (``writes``).
It was written by running this same file there with ``RC4_C06_BASELINE_WRITE=<path>``.

The scenarios are the ones whose request carries a LOOK block today, or could: one scene graph (current, staged) with two
characters in frame, Mira (``P1``, a sheet, a card when the keyframe reads cards) and Jun (``P2``, no sheet, the source
hides his face), each with a sheet description that has identity phrases, and the run's script naming both:
- keyframes: sheet look x keyframe consistency (cards, LOOK at the head) x keyframe fixes (first-frame cast) x identity
  parts x C-01's hidden-face rules, on or off = 32;
- clips: sheet look x identity parts x C-01's hidden-face rules x first-frame mode, on or off = 16.

On the head each scenario runs in four modes. ``requests`` must hash as the base in every mode (no character of these
shots has an approved record); ``reads`` and ``writes`` only in ``off``:
- ``off``: ``rc4_approved_look_text_enabled`` off: the same requests, reads and written fields as the base;
- ``closed``: the switch on and the Step 3 records switch off (the package's gate refuses before anything is read);
- ``wired``: the switch on, the Step 3 gate open, the project opted in, and the package built through its entry point
  from a store holding an approved record of another character (QA-S1's 하윤): Mira and Jun have none;
- ``broken``: the switch on, the gate open, and the package read raising.

Offline and $0: no provider is called. Images are ``FIXTURE_PNG`` (``test_rc4_render_off_baseline``); the card read is
a fixed stub.
"""

from __future__ import annotations

import copy
import hashlib
import itertools
import json
import os
from pathlib import Path

import pytest

from tests.test_rc4_render_off_baseline import FIXTURE_PNG, _norm

GOLDEN = Path(__file__).parent / "fixtures" / "rc4_c06_look_off_baseline.json"
WRITE = os.environ.get("RC4_C06_BASELINE_WRITE")
BASE = "b42811b8e"
SWITCH = "rc4_approved_look_text_enabled"
FRAMES = list(itertools.product([False, True], repeat=5))
CLIPS = list(itertools.product([False, True], repeat=4))
MODES = ("off", "closed", "wired", "broken")
OUT: dict[str, dict[str, str]] = {}

P1_SHEET = "https://cdn/p1.png"
CARD = {"hair": "long black hair", "eyes": "brown eyes", "face": "oval face", "build": "tall",
        "costume": "grey hoodie", "accessories": "a silver ring"}
ASSETS = [
    {"asset_id": "CHAR:P1", "kind": "character", "entity_ref": "P1", "description": "long black hair, brown eyes, tall"},
    {"asset_id": "CHAR:P2", "kind": "character", "entity_ref": "P2",
     "description": "short grey hair, a scar on the left cheek, slim"},
    {"asset_id": "BG:L1", "kind": "background", "entity_ref": "L1", "description": "alley"},
]
SCRIPT = {"scenes": [{"scene_id": "SC1", "location_ref": "L1", "source_refs": ["P0001"],
                      "beats": [{"beat_id": "B1", "kind": "action", "actor_refs": ["P1", "P2"], "text": "t1",
                                 "source_refs": ["P0001"]}]}]}
SHOTS = ("SH1", "SH2", "SH3")


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(_norm(value), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _check(key: str, part: str, value) -> None:
    digest = _hash(value)
    if WRITE:
        OUT.setdefault(key, {})[part] = digest
        return
    assert digest == json.loads(GOLDEN.read_text())["scenarios"][key][part], (key, part)


def graph() -> dict:
    """SC1: Mira and Jun in the alley, both in frame and performing in every shot."""
    from tests.test_rc3_staging import staging_reply

    g = staging_reply("SC1", SHOTS, in_frame=[{"entity_id": "P1", "screen": "left", "depth": "mid"},
                                              {"entity_id": "P2", "screen": "right", "depth": "mid"}])
    g["scene"]["entry"]["characters"].append(
        {"entity_id": "P2", "name": "Jun", "present": True, "zone": "alley", "posture": "standing",
         "facing": "back_door", "holding": [], "outfit": "navy coat", "condition": ""})
    for shot in g["scene"]["shots"]:
        shot["performances"] = [
            {"entity_id": e, "role": "actor", "intent": "keep calm", "nuance": "smile.joyful",
             "start_nuance": "smile.joyful", "end_nuance": "smile.joyful", "intensity": 3, "gaze": "", "reacts_to": None}
            for e in ("P1", "P2")]
    return g


def direction_fields() -> dict:
    return {"directionDigest": "dd", "sceneGraphDigest": "dd",
            "sceneGraphs": {"SC1": {"graph": graph(), "violations": [], "error": None}},
            "assets": copy.deepcopy(ASSETS),
            "direction": {"shots": [{"shot_id": s, "scene_id": "SC1", "primary_beat_ids": ["B1"], "composition": "c",
                                     "asset_ids": ["CHAR:P1", "BG:L1"]} for s in SHOTS]}}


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


def common_runs(runs) -> None:
    """Crop cache, style profile, no state sheets, and Jun's face hidden by the source (the identity records)."""
    from app.core import rc3_identity
    from tests.test_rc4_render_c07_pins_off import _common_runs

    _common_runs(runs, state=False)

    async def list_identity_records(project_id):
        return {"P2": {"constraints": [{"kind": rc3_identity.FACE_HIDDEN}]}}

    runs.list_identity_records = list_identity_records


def stub_cards(monkeypatch, handler) -> None:
    from app.core import rc3_sheet_cards

    async def card_for(runs, job, project_id, kind, name, notes, image_ref, image):
        return dict(CARD) if kind == rc3_sheet_cards.CHARACTER else None

    monkeypatch.setattr(handler.rc3_sheet_cards_service, "card_for", card_for)


def _mode(monkeypatch, settings, mode: str, runs=None) -> dict:
    """Sets C-06 for ``mode``. Returns what was asked of the package: ``{"built": [...], "texts": [...]}``."""
    seen: dict = {"built": [], "texts": []}
    if SWITCH not in type(settings).model_fields:  # the base: only ``off`` exists
        if mode != "off":
            pytest.skip("C-06 is not on the base")
        return seen
    monkeypatch.setattr(settings, SWITCH, mode != "off")
    if mode in ("off", "closed"):
        return seen
    from tests.test_rc4_render_c07_pins import open_gate

    open_gate(monkeypatch, settings, seen, runs=runs, broken=mode == "broken")
    return seen


# --- keyframes -----------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("look,consistency,fixes,identity,hidden", FRAMES)
async def test_keyframe_requests_reads_and_writes_equal_the_base(monkeypatch, look, consistency, fixes, identity,
                                                                   hidden, mode):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests import test_rc3_frame_handler as ft

    state = ft.env.__wrapped__(monkeypatch)

    async def download(url):
        state.downloads.append(url)
        return FIXTURE_PNG

    monkeypatch.setattr(handler, "download_image", download)
    runs = state.runs
    runs.direction.update(direction_fields())
    runs.run = {**runs.run, "script": copy.deepcopy(SCRIPT)}
    common_runs(runs)
    stub_cards(monkeypatch, handler)
    for name, value in (("rc3_scene_graph_enabled", True), ("rc3_performance_enabled", True),
                        ("rc3_sheet_look_enabled", look), ("rc3_keyframe_consistency_enabled", consistency),
                        ("rc3_keyframe_fixes_enabled", fixes), ("rc3_identity_assets_enabled", identity),
                        ("rc4_hidden_face_rules_enabled", hidden)):
        monkeypatch.setattr(handler.settings, name, value)
    spy = Spy(runs)
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: spy)
    seen = _mode(monkeypatch, handler.settings, mode, runs)

    result = await handler.process_rc3_frame("frame-1")
    assert result["status"] == "completed"
    key = f"frame s{look:d} c{consistency:d} f{fixes:d} i{identity:d} h{hidden:d}"
    requests = [r.model_dump() for r, _ in state.provider.requests]
    assert requests and all(img == FIXTURE_PNG for r in requests for img in r["reference_images"]), key
    if look:
        assert "LOOK (keep exactly" in requests[0]["prompt"], key  # the block these scenarios are about is there
    _check(key, "requests", {"requests": requests, "references": runs.frame.get("references"),
                             "identityRefs": runs.frame.get("identityRefs")})
    if mode == "off":
        _check(key, "reads", list(spy.calls))
        _check(key, "writes", [sorted(w) for w in runs.writes])
        assert all("approvedLook" not in w for w in runs.writes), key
        assert seen == {"built": [], "texts": []}, key
        return
    if not look:
        assert seen == {"built": [], "texts": []}, key  # no LOOK block: nothing is asked
        assert all("approvedLook" not in w for w in runs.writes), key
        return
    record = runs.frame["approvedLook"]
    assert record["imageKey"] == runs.frame["imageKey"] and record["looks"] == record["sent"] == [], key
    if mode == "closed":
        assert record["refused"] == "OFF" and seen == {"built": [], "texts": []}, key
    elif mode == "broken":
        assert record["refused"] == "read_failed", key
    else:
        assert record["refused"] is None and len(seen["built"]) == 1, key
        assert {f["id"]: f["reason"] for f in record["fallback"]} == {"P1": "no_record", "P2": "no_record"}, key


# --- clips ---------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("look,identity,hidden,first", CLIPS)
async def test_clip_submits_reads_and_writes_equal_the_base(monkeypatch, look, identity, hidden, first, mode):
    from app.workers.handlers import rc3_clip_generation as handler
    from tests import test_rc3_clip_handler as ct

    state = ct.env.__wrapped__(monkeypatch)
    runs = state.runs
    runs.direction.update(direction_fields())
    runs.direction["assetSources"]["CHAR:P1"].update(sheetType="prop", docId="d1", imageRef=P1_SHEET)
    runs.run = {**runs.run, "script": copy.deepcopy(SCRIPT)}
    common_runs(runs)
    for name, value in (("rc3_scene_graph_enabled", True), ("rc3_performance_enabled", True),
                        ("rc3_sheet_look_enabled", look), ("rc3_identity_assets_enabled", identity),
                        ("rc4_hidden_face_rules_enabled", hidden), ("rc3_first_frame_mode_enabled", first)):
        monkeypatch.setattr(handler.settings, name, value)
    spy = Spy(runs)
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: spy)
    seen = _mode(monkeypatch, handler.settings, mode, runs)

    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed"
    key = f"clip s{look:d} i{identity:d} h{hidden:d} m{first:d}"
    submits = [s.model_dump() for inst in ct.FakeSeedance.instances for s, _ in inst.submits]
    assert submits and "LOOK (keep exactly" not in submits[0]["prompt"], key  # no clip carries a LOOK block today
    _check(key, "requests", {"submits": submits, "json": state.json})
    writes = [sorted(set(fields) - ct.MODEL_FIELDS) for _, fields in runs.writes]
    if mode == "off":
        _check(key, "reads", list(spy.calls))
        _check(key, "writes", writes)
        assert all("approvedLook" not in fields for _, fields in runs.writes), key
        assert seen == {"built": [], "texts": []}, key
        return
    if not look:
        assert seen == {"built": [], "texts": []}, key
        assert all("approvedLook" not in fields for _, fields in runs.writes), key
        return
    record = runs.clips["SH1"]["approvedLook"]
    assert record["jobId"] == "clip-SH1" and record["looks"] == record["sent"] == [], key
    if mode == "closed":
        assert record["refused"] == "OFF" and seen == {"built": [], "texts": []}, key
    elif mode == "broken":
        assert record["refused"] == "read_failed", key
    else:
        assert record["refused"] is None and len(seen["built"]) == 1, key


def test_zz_the_baseline_covers_every_scenario():
    keys = {f"frame s{a:d} c{b:d} f{c:d} i{d:d} h{e:d}" for a, b, c, d, e in FRAMES} | {
        f"clip s{a:d} i{b:d} h{c:d} m{d:d}" for a, b, c, d in CLIPS}
    if WRITE:
        assert set(OUT) == keys and all(set(v) == {"requests", "reads", "writes"} for v in OUT.values())
        Path(WRITE).write_text(json.dumps({"base": BASE, "scenarios": OUT}, indent=1, sort_keys=True) + "\n")
        return
    golden = json.loads(GOLDEN.read_text())
    assert golden["base"] == BASE and set(golden["scenarios"]) == keys and len(keys) == 48


# --- the first-frame cast (review C06-R-L4, MC-2) --------------------------------------------------------------------
# The 48 scenarios above show both characters at the start of every shot, so keyframe fixes on and off give the same
# LOOK block there. Here SH1 is a close-up of Mira: with keyframe fixes the keyframe's first frame shows only her, and
# its LOOK block names only her; without them, both. Asserted directly (no digest), so the recorded fixture is unchanged
# and this runs on the base too (where only ``off`` exists).


def close_up_fields() -> dict:
    fields = direction_fields()
    graph = fields["sceneGraphs"]["SC1"]["graph"]
    graph["scene"]["shots"][0]["camera"] = {"size": "CU", "angle": "eye", "move": "static", "toward": "P1"}
    return fields


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("fixes", [False, True])
async def test_keyframe_look_names_the_first_frame_cast_with_keyframe_fixes(monkeypatch, fixes, mode):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests import test_rc3_frame_handler as ft

    state = ft.env.__wrapped__(monkeypatch)

    async def download(url):
        return FIXTURE_PNG

    monkeypatch.setattr(handler, "download_image", download)
    runs = state.runs
    runs.direction.update(close_up_fields())
    runs.run = {**runs.run, "script": copy.deepcopy(SCRIPT)}
    common_runs(runs)
    for name, value in (("rc3_scene_graph_enabled", True), ("rc3_performance_enabled", True),
                        ("rc3_sheet_look_enabled", True), ("rc3_keyframe_consistency_enabled", False),
                        ("rc3_keyframe_fixes_enabled", fixes), ("rc3_identity_assets_enabled", False)):
        monkeypatch.setattr(handler.settings, name, value)
    _mode(monkeypatch, handler.settings, mode, runs)

    assert (await handler.process_rc3_frame("frame-1"))["status"] == "completed"
    prompt = state.provider.requests[-1][0].prompt
    block = prompt[prompt.index("LOOK (keep exactly"):].split("\n\n")[0].splitlines()
    mira, jun = "Mira: long black hair; brown eyes.", "Jun: short grey hair; a scar on the left cheek."
    named = [line for line in block[1:] if line.startswith(("Mira: ", "Jun: "))]  # the lines after it are not LOOK's
    assert named == ([mira] if fixes else [mira, jun]), (mode, fixes, block)
