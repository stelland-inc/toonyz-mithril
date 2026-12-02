"""Stream C, review L-1: with every Stream C switch off, the keyframe and clip requests equal the **base's**.

``fixtures/rc4_render_off_baseline.json`` holds, per scenario, the SHA-256 of every Gemini request and every Seedance
submit (and the submit JSON stored beside the clip) the handlers sent on the base commit ``c4f2d27a``, before
Stream C. It was written by running this same file there with ``RC4_RENDER_BASELINE_WRITE=<path>``. On the head the
four switches are forced off and the requests must hash the same. 32 keyframe and 16 clip scenarios (after the
reviewer's harness, V-1): consistency, neighbour redraw, in-order keyframes, scene graph with a face-hidden P1, and
keyframe fixes; scene graph, identity crops, room rules and first-frame mode. Documents are left out on purpose: the
frame's and clip's ``runConfig`` now records the four switches (review M-4). Offline, $0.

The keyframe scenarios download their images as ``FIXTURE_PNG``, fixed bytes written into this file, not as the frame
fixture's ``_png()``: ``_png()`` encodes with whatever zlib the interpreter's Pillow links (zlib-ng in the 3.12 venv,
stock zlib in the Python 3.11 image), so the same 16×9 picture came out as 83 or 80 bytes and every keyframe digest
differed on 3.11 (phase gate 20261129T170755-9e7b6c). The comparison is still over the exact bytes sent.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import os
from pathlib import Path

import pytest

from app.core import rc3_identity

GOLDEN = Path(__file__).parent / "fixtures" / "rc4_render_off_baseline.json"
WRITE = os.environ.get("RC4_RENDER_BASELINE_WRITE")
# Re-recorded on 2026-12-02 for intent/1080-rc3-switches-are-too-many-to-set: one framing and native audio are always on, so
# every clip submit gained their lines. The keyframe requests are still the base's, byte for byte.
BASE = "c4f2d27a+rc3-switches-are-too-many-to-set"
STREAM_C = ("rc4_hidden_face_rules_enabled", "rc4_rc3_reference_roles_enabled", "rc4_clip_keyframe_refs_enabled",
            "rc4_request_record_enabled")
FRAMES = list(itertools.product([False, True], repeat=5))
CLIPS = list(itertools.product([False, True], repeat=4))
OUT: dict[str, str] = {}
# A 16×9 RGB PNG, colour (10, 20, 30): the bytes ``_png()`` produced with Pillow 13.0.0 on zlib-ng, kept literally.
FIXTURE_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000010000000090802000000b4483b650000001a49444154789c63e412916320053091a49a"
    "6154037180e4600500780a004e4790ee740000000049454e44ae426082")


def _norm(x):
    if isinstance(x, (bytes, bytearray)):
        return "bytes:" + hashlib.sha256(bytes(x)).hexdigest()
    if isinstance(x, dict):
        # ``prompt_version`` (#1071, after the base) only labels the AI call log and is never sent; left out while
        # unset, so a request the base sent still hashes the same. A set value is kept and would differ.
        return {str(k): _norm(v) for k, v in sorted(x.items(), key=lambda kv: str(kv[0]))
                if not (k == "prompt_version" and v is None)}
    if isinstance(x, (list, tuple)):
        return [_norm(v) for v in x]
    if isinstance(x, (str, int, float, bool)) or x is None:
        return x
    return repr(type(x))


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(_norm(value), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _perf(eid, nuance, **kw):
    return {"entity_id": eid, "role": "actor", "intent": "", "nuance": nuance, "start_nuance": nuance,
            "end_nuance": nuance, "intensity": 3, "gaze": "", "reacts_to": None, **kw}


def _graph():
    from tests.test_rc3_staging import staging_reply

    graph = staging_reply("SC1", ("SH1", "SH2", "SH3"))
    for x in graph["scene"]["shots"]:
        x["performances"] = [_perf("P1", "smile.joyful", intent="keep calm")]
    return graph


def _off(monkeypatch, settings):
    for name in STREAM_C:
        if name in type(settings).model_fields:  # absent on the base
            monkeypatch.setattr(settings, name, False)


async def _face_hidden(project_id):
    return {"P1": {"constraints": [{"kind": rc3_identity.FACE_HIDDEN}]}}


def _check(key: str, value) -> None:
    digest = _hash(value)
    if WRITE:
        OUT[key] = digest
        return
    assert digest == json.loads(GOLDEN.read_text())["requests"][key], key


@pytest.mark.asyncio
@pytest.mark.parametrize("consistency,neighbours,sequential,graph,keyfix", FRAMES)
async def test_keyframe_requests_equal_the_base(monkeypatch, consistency, neighbours, sequential, graph, keyfix):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests import test_rc3_frame_handler as ft
    from tests.test_rc3_neighbour_redraw import NeighbourRuns

    state = ft.env.__wrapped__(monkeypatch)

    async def download(url):
        state.downloads.append(url)
        return FIXTURE_PNG
    monkeypatch.setattr(handler, "download_image", download)  # every image the keyframe sends, version-independent
    card_reads = []

    async def card_for(*args, **kwargs):
        # Keyframe consistency reads each sheet's card with a vision call (rc3_sheet_cards.card_for). Offline it fails
        # and returns None, which is what the base recorded; stubbed here so no test reaches the network (X-B1).
        card_reads.append(args[3])
        return None
    monkeypatch.setattr(handler.rc3_sheet_cards_service, "card_for", card_for)
    state.runs = NeighbourRuns(redraw=True)
    state.provider.model_name = "m-test"
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: state.runs)
    if graph:
        state.runs.direction.update({"directionDigest": "dd", "sceneGraphDigest": "dd",
                                     "sceneGraphs": {"SC1": {"graph": _graph(), "violations": [], "error": None}}})
    state.runs.list_identity_records = _face_hidden
    for k, v in {"rc3_keyframe_consistency_enabled": consistency, "rc3_neighbour_redraw_enabled": neighbours,
                 "rc3_sequential_keyframes_enabled": sequential, "rc3_scene_graph_enabled": graph,
                 "rc3_performance_enabled": graph, "rc3_keyframe_fixes_enabled": keyfix}.items():
        monkeypatch.setattr(handler.settings, k, v)
    _off(monkeypatch, handler.settings)
    result = await handler.process_rc3_frame("frame-1")
    assert result["status"] == "completed"
    key = f"frame c{consistency:d} n{neighbours:d} s{sequential:d} g{graph:d} k{keyfix:d}"
    requests = [r.model_dump() for r, _ in state.provider.requests]
    assert requests and all(img == FIXTURE_PNG for r in requests for img in r["reference_images"]), key
    assert bool(card_reads) == consistency, key  # the card read happens, and only with consistency on
    _check(key, requests)


@pytest.mark.asyncio
@pytest.mark.parametrize("graph,identity,room,first", CLIPS)
async def test_clip_submits_equal_the_base(monkeypatch, graph, identity, room, first):
    from app.workers.handlers import rc3_clip_generation as handler
    from tests import test_rc3_clip_handler as ct

    state = ct.env.__wrapped__(monkeypatch)
    if graph:
        state.runs.direction.update({"directionDigest": "dd", "sceneGraphDigest": "dd", "sceneGraphs": {
            "SC1": {"graph": _graph(), "violations": [], "error": None}}})
    state.runs.list_identity_records = _face_hidden
    for k, v in {"rc3_scene_graph_enabled": graph, "rc3_performance_enabled": graph,
                 "rc3_identity_assets_enabled": identity, "rc3_room_rules_enabled": room,
                 "rc3_first_frame_mode_enabled": first}.items():
        monkeypatch.setattr(handler.settings, k, v)
    _off(monkeypatch, handler.settings)
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed"
    key = f"clip g{graph:d} i{identity:d} r{room:d} f{first:d}"
    _check(key, {"submits": [s.model_dump() for inst in ct.FakeSeedance.instances for s, _ in inst.submits],
                 "json": state.json})


def test_the_fixture_png_is_the_frame_fixtures_picture():
    import io

    from PIL import Image

    from tests.test_rc3_frame_handler import _png

    fixed, fresh = Image.open(io.BytesIO(FIXTURE_PNG)), Image.open(io.BytesIO(_png()))
    assert (fixed.format, fixed.mode, fixed.size) == ("PNG", "RGB", (16, 9))
    assert fixed.tobytes() == fresh.tobytes()  # the same pixels, whatever zlib encoded ``_png()``


def test_zz_the_baseline_covers_every_scenario():
    keys = {f"frame c{a:d} n{b:d} s{c:d} g{d:d} k{e:d}" for a, b, c, d, e in FRAMES} | {
        f"clip g{a:d} i{b:d} r{c:d} f{d:d}" for a, b, c, d in CLIPS}
    if WRITE:
        assert set(OUT) == keys
        Path(WRITE).write_text(json.dumps({"base": BASE, "requests": OUT}, indent=1, sort_keys=True) + "\n")
        return
    golden = json.loads(GOLDEN.read_text())
    assert golden["base"] == BASE and set(golden["requests"]) == keys and len(keys) == 48
