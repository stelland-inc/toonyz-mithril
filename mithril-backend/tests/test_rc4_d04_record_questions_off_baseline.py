"""D-04 (S3-316), off-baseline: the keyframe and clip checks (warn-only visual QA), recorded on the **base** before any
code of D-04 exists.

D-04 adds, behind ``rc4_record_check_questions_enabled`` (off, in no profile), check questions built from each
character's approved Step 3 record (hair, outfit, marks; a hidden face). With the switch off every check must be exactly
as on the base. ``fixtures/rc4_d04_record_questions_off_baseline.json`` holds, per scenario, the SHA-256 of:

- ``vision``: every vision call the check makes (model, the whole prompt with its attachments, the reply schema and
  every other argument: the system instruction, the media);
- ``visualQa``: the stored check (``visualQa`` of the frame or clip document) without its clock time (``checkedAt``);
- ``requests``: the image request(s) of the keyframe, or the Seedance submit(s) and the stored submit JSON of the clip,
  so the draw itself is shown unchanged;
- ``reads``: the names of the run-store methods the handler called, in order;
- ``writes``: the field names of every frame or clip document write, in order;
- ``v2``: the stamped-graph checklists (``keyframe_checklist_v2``, ``clip_checklist_v2``) of the SA-P4 reference episode,
  every shot, across their flags.

The scenarios: one scene graph (current, staged) with Mira (``P1``, a sheet, a card when the keyframe reads cards) and
Jun (``P2``, no sheet, the source hides his face), both in frame and performing in every shot (C-06's off-baseline
scene); the visual check on, with the scene graph and the performance block:
- keyframes: sheet look x keyframe consistency (cards) x keyframe fixes x the structured check (calibration switch) x
  identity parts x C-01's hidden-face rules, on or off = 64;
- clips: sheet look x the structured check x identity parts x C-01's hidden-face rules = 16.

Every case first sets every setting to its own default (the shell and env files left out; E-04c's ``_defaults``), so a
setting another test file left changed cannot move a hash. The vision model is a fake that answers "yes" to every
question; the image and clip providers, the stores and the uploads are fakes. Offline and $0.

On the head each scenario runs in four modes. ``vision`` and ``requests`` must hash as the base in every mode, and
``visualQa`` too once its ``recordQuestions`` record is taken out (no character of these shots has an approved record);
``reads`` and ``writes`` only in ``off``:
- ``off``: the switch off;
- ``closed``: the switch on and the Step 3 records switch off (the package's gate refuses before anything is read);
- ``wired``: the switch on, the Step 3 gate open, the project opted in, the package built through its entry point from a
  store holding an approved record of another character (QA-S1's 하윤): Mira and Jun have none;
- ``broken``: the switch on, the gate open, and the package read raising.

Written with ``RC4_D04_BASELINE_WRITE=<path>`` on a ``git archive`` of the base (only this file added).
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

GOLDEN = Path(__file__).parent / "fixtures" / "rc4_d04_record_questions_off_baseline.json"
WRITE = os.environ.get("RC4_D04_BASELINE_WRITE")
BASE = "6222fadb8"
# 12-18 (Gemini 4 Neon, 2b6443b9d): re-recorded on 2b6443b9d, where the critical visual check is fixed
# on gemini-4-neon whatever the run's model; only the model of those requests moved (and the hashes holding it).
BASE = f"{BASE}+neon-2b6443b9d"
SWITCH = "rc4_record_check_questions_enabled"
FRAMES = list(itertools.product([False, True], repeat=6))
CLIPS = list(itertools.product([False, True], repeat=4))
MODES = ("off", "closed", "wired", "broken")
OUT: dict[str, dict[str, str]] = {}
ANSWERS = [{"id": f"q{i}", "answer": "yes", "seen": "seen"} for i in range(1, 80)]


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _pixels(value):
    """A PNG by its decoded pixels (mode, size, pixel bytes), not its encoded bytes.

    The keyframe is re-encoded before it is sent, and two zlib/Pillow builds (the Python 3.12 venv, the gate's 3.11
    image) compress the same pixels to different bytes (batch gate 7, 2026-12-05). PNG is lossless, so the pixels are
    what was sent; any change of the picture still changes the hash. Other bytes are left to ``_norm``.
    """
    if isinstance(value, (bytes, bytearray)) and bytes(value[:8]) == PNG_SIGNATURE:
        import io

        from PIL import Image

        with Image.open(io.BytesIO(bytes(value))) as image:
            image.load()
            return "png:" + hashlib.sha256(
                f"{image.mode}|{image.size[0]}x{image.size[1]}|".encode() + image.tobytes()).hexdigest()
    if isinstance(value, dict):
        return {k: _pixels(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_pixels(v) for v in value]
    return value


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(_norm(_pixels(value)), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _check(key: str, part: str, value) -> None:
    digest = _hash(value)
    if WRITE:
        OUT.setdefault(key, {})[part] = digest
        return
    assert digest == json.loads(GOLDEN.read_text())["scenarios"][key][part], (key, part)


class Vision:
    """The vision model: answers "yes" to every question and logs every call."""

    def __init__(self):
        self.calls: list = []

    async def generate_structured(self, model, prompt, schema, **kwargs):
        from app.providers.llm.base import Usage

        self.calls.append({"model": model, "prompt": prompt, "schema": schema, "kwargs": kwargs})
        return {"answers": copy.deepcopy(ANSWERS)}, Usage(2000, 300, 2300)


def _vision(monkeypatch) -> Vision:
    from app.workers.handlers import rc3_calls
    from app.workers.handlers import rc3_visual_qa_check as check

    vision = Vision()

    async def upload(key, payload, **_):
        return None

    monkeypatch.setattr(rc3_calls, "upload_json_object", upload)
    monkeypatch.setattr(check, "get_llm_provider", lambda provider_id: vision)
    return vision


def _stored(check: dict | None, mode: str, key: str) -> dict | None:
    """The stored check as the base stores it: no clock time; on the head, without D-04's own record."""
    if check is None:
        return None
    out = {k: v for k, v in check.items() if k != "checkedAt"}
    record = out.pop("recordQuestions", None)
    if mode == "off" or SWITCH not in _settings_fields():
        assert record is None, key
    return out


def _settings_fields():
    from app.config import Settings

    return Settings.model_fields


def _mode(monkeypatch, settings, mode: str, runs) -> dict:
    """Sets D-04 for ``mode``. Returns what was asked of the package: ``{"built": [...], "texts": [...]}``."""
    seen: dict = {"built": [], "texts": []}
    if SWITCH not in type(settings).model_fields:  # the base: only ``off`` exists
        if mode != "off":
            pytest.skip("D-04 is not on the base")
        return seen
    monkeypatch.setattr(settings, SWITCH, mode != "off")
    if mode in ("off", "closed"):
        return seen
    from tests.test_rc4_render_c07_pins import open_gate

    open_gate(monkeypatch, settings, seen, runs=runs, broken=mode == "broken")
    return seen


def _record_checks(record: dict | None, mode: str, look: bool, key: str) -> None:
    """On the head, what D-04 records with the switch on and no approved look for these characters."""
    if mode == "off":
        return
    if not look:  # no sheet look: nothing is asked or recorded
        assert record is None, key
        return
    assert record is not None and record["asked"] == [] and record["looks"] == [], key
    if mode == "closed":
        assert record["refused"] == "OFF", key
    elif mode == "broken":
        assert record["refused"] == "read_failed", key
    else:
        assert record["refused"] is None, key
        assert {f["id"]: f["reason"] for f in record["fallback"]} == {"P1": "no_record", "P2": "no_record"}, key


# --- keyframes -----------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("look,consistency,fixes,structured,identity,hidden", FRAMES)
async def test_keyframe_checks_equal_the_base(monkeypatch, look, consistency, fixes, structured, identity, hidden,
                                              mode):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests import test_rc3_frame_handler as ft
    from tests import test_rc4_render_c06_look_off as c06
    from tests.test_rc4_e04c_off_baseline import _defaults

    _defaults(monkeypatch)
    state = ft.env.__wrapped__(monkeypatch)

    async def download(url):
        return FIXTURE_PNG

    monkeypatch.setattr(handler, "download_image", download)
    vision = _vision(monkeypatch)
    runs = state.runs
    runs.direction.update(c06.direction_fields())
    runs.run = {**runs.run, "script": copy.deepcopy(c06.SCRIPT)}
    c06.common_runs(runs)
    c06.stub_cards(monkeypatch, handler)
    for name, value in (("rc3_visual_qa_enabled", True), ("rc3_scene_graph_enabled", True),
                        ("rc3_performance_enabled", True), ("rc3_sheet_look_enabled", look),
                        ("rc3_keyframe_consistency_enabled", consistency), ("rc3_keyframe_fixes_enabled", fixes),
                        ("rc3_qa_calibration_enabled", structured), ("rc3_identity_assets_enabled", identity),
                        ("rc4_hidden_face_rules_enabled", hidden)):
        monkeypatch.setattr(handler.settings, name, value)
    spy = c06.Spy(runs)
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: spy)
    seen = _mode(monkeypatch, handler.settings, mode, runs)

    result = await handler.process_rc3_frame("frame-1")
    assert result["status"] == "completed"
    key = f"frame s{look:d} c{consistency:d} f{fixes:d} q{structured:d} i{identity:d} h{hidden:d}"
    assert vision.calls, key  # the check ran (with the structured check, a hard finding is asked again)
    check = runs.frame.get("visualQa")
    assert check and check["error"] is None and check["items"], key
    _check(key, "vision", vision.calls)
    _check(key, "visualQa", _stored(check, mode, key))
    _check(key, "requests", {"requests": [r.model_dump() for r, _ in state.provider.requests],
                             "references": runs.frame.get("references")})
    if mode == "off":
        _check(key, "reads", list(spy.calls))
        _check(key, "writes", [sorted(w) for w in runs.writes])
        assert seen == {"built": [], "texts": []}, key
        return
    _record_checks(check.get("recordQuestions"), mode, look, key)


# --- clips ---------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("look,structured,identity,hidden", CLIPS)
async def test_clip_checks_equal_the_base(monkeypatch, look, structured, identity, hidden, mode):
    from app.workers.handlers import rc3_clip_generation as handler
    from tests import test_rc3_clip_handler as ct
    from tests import test_rc4_render_c06_look_off as c06
    from tests.test_rc4_e04c_off_baseline import _defaults

    _defaults(monkeypatch)
    state = ct.env.__wrapped__(monkeypatch)

    async def download(url):
        return FIXTURE_PNG

    monkeypatch.setattr(handler, "download_image", download)
    monkeypatch.setattr(handler.settings, "gemini_api_key", "key")
    vision = _vision(monkeypatch)
    runs = state.runs
    runs.direction.update(c06.direction_fields())
    runs.direction["assetSources"]["CHAR:P1"].update(sheetType="prop", docId="d1", imageRef=c06.P1_SHEET)
    runs.run = {**runs.run, "script": copy.deepcopy(c06.SCRIPT)}
    c06.common_runs(runs)
    for name, value in (("rc3_visual_qa_enabled", True), ("rc3_scene_graph_enabled", True),
                        ("rc3_performance_enabled", True), ("rc3_sheet_look_enabled", look),
                        ("rc3_qa_calibration_enabled", structured), ("rc3_identity_assets_enabled", identity),
                        ("rc4_hidden_face_rules_enabled", hidden)):
        monkeypatch.setattr(handler.settings, name, value)
    spy = c06.Spy(runs)
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: spy)
    seen = _mode(monkeypatch, handler.settings, mode, runs)

    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed"
    key = f"clip s{look:d} q{structured:d} i{identity:d} h{hidden:d}"
    assert vision.calls, key
    check = runs.clips["SH1"].get("visualQa")
    assert check and check["error"] is None and check["items"], key
    _check(key, "vision", vision.calls)
    _check(key, "visualQa", _stored(check, mode, key))
    _check(key, "requests", {"submits": [s.model_dump() for inst in ct.FakeSeedance.instances for s, _ in inst.submits],
                             "json": state.json})
    if mode == "off":
        _check(key, "reads", list(spy.calls))
        _check(key, "writes", [sorted(set(fields) - ct.MODEL_FIELDS) for _, fields in runs.writes])
        assert seen == {"built": [], "texts": []}, key
        return
    _record_checks(check.get("recordQuestions"), mode, look, key)


# --- the stamped-graph checklists (v2), called as the dispatch calls them -------------------------------------------------


def test_v2_checklists_equal_the_base():
    from app.core import rc3_state_v2 as v2
    from tests.test_rc3_state_v2_visual_qa import STRICT, _ref, _ref_doc

    doc = _ref_doc()
    s02, s03 = _ref()
    out = []
    for g in (s02, s03):
        for x in g["scene"]["shots"]:
            for conditions, sheet_look, fixes, structured in itertools.product((False, True), repeat=4):
                for extra in ({}, STRICT):
                    out.append(v2.keyframe_checklist_v2(doc, x["shot_id"], conditions=conditions, sheet_look=sheet_look,
                                                        keyframe_fixes=fixes, structured=structured, **extra))
            for timing, conditions, sheet_look in itertools.product((False, True), repeat=3):
                out.append(v2.clip_checklist_v2(doc, x["shot_id"], None, timing=timing, conditions=conditions,
                                                sheet_look=sheet_look, lasting=True, abilities=True))
    assert len(out) > 100 and all(out)
    _check("v2", "items", out)


def test_zz_the_baseline_covers_every_scenario():
    keys = {f"frame s{a:d} c{b:d} f{c:d} q{d:d} i{e:d} h{f:d}" for a, b, c, d, e, f in FRAMES} | {
        f"clip s{a:d} q{b:d} i{c:d} h{d:d}" for a, b, c, d in CLIPS} | {"v2"}
    if WRITE:
        assert set(OUT) == keys
        assert all(set(v) == {"vision", "visualQa", "requests", "reads", "writes"} for k, v in OUT.items() if k != "v2")
        Path(WRITE).write_text(json.dumps({"base": BASE, "scenarios": OUT}, indent=1, sort_keys=True) + "\n")
        return
    golden = json.loads(GOLDEN.read_text())
    assert golden["base"] == BASE and set(golden["scenarios"]) == keys and len(keys) == 64 + 16 + 1
