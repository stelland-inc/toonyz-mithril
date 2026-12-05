"""Stream C, C-08 (D9, the 06 part): the video-instruction step (06) is shown each shot's approved keyframe.

Behind ``RC4_VIDEO_REQUEST_KEYFRAMES_ENABLED`` (new, off by default). With it on and a Gemini run, each planned shot's
approved keyframe (``rc3_video.approved_keyframes``: the frame doc's image that the approval pins, ``frame_approved``)
is downloaded, scaled down and attached to the 06 call, and the payload's ``approved_keyframes`` input names which
image is which shot, with its version (``imageKey``). A shot without an approved keyframe gets nothing. With C-04 on,
the 06 request is recorded (kind ``video_request``) with its keyframes. With another provider, 06 runs unchanged.

**Not first-frame mode** (declined 2026-11-18): only the 06 text model sees the keyframe; the clip handler never reads
this switch, and clips are rendered from their references exactly as before. Off: every 06 request is byte-identical
(``test_off_06_requests_equal_the_base``, hashes taken on ``c4f2d27a``). The blocks half of D9 waits for SC-2.
Offline, $0.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import io
import json
import os
import pathlib

import pytest

from app.core import rc3_video as v
from tests import test_rc3_video_request_handler as vt

try:
    from app.core import rc3_request_record as core
    from app.services import rc3_request_record as rr_svc
    from app.services import rc3_video_keyframes as kf
except ImportError:  # the base commit, where only the off snapshot (written there) runs
    core = rr_svc = kf = None

SWITCH = "rc4_video_request_keyframes_enabled"
GOLDEN = pathlib.Path(__file__).parent / "fixtures" / "rc4_c08_video_request_off_baseline.json"
WRITE = os.environ.get("RC4_C08_BASELINE_WRITE")
# Re-recorded on 2026-12-02 for intent/1080-rc3-switches-are-too-many-to-set: the shot budget is always on, so 06 gets the
# budget's request durations.
C08_BASE = "c4f2d27a+rc3-switches-are-too-many-to-set+pd-prompts-a20735f0f"  # 2026-12-05 sandbox sync: PD prompt text only
SCENARIOS = [(n, r) for n in (False, True) for r in (False, True)]
OUT: dict[str, str] = {}


def _png(size=(32, 18), colour=(10, 20, 30)):
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, format="PNG")
    return out.getvalue()


def _sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _frame(shot="SH1", key="k1", url="https://cdn/SH1.png", approved=True):
    return {"shotId": shot, "status": "done", "imageKey": key, "imageUrl": url, "prompt": "S\n\nV",
            "approval": {"imageKey": key if approved else "other", "storyboardDigest": "sd"}}


SB = {"storyboard": {"frames": [{"shot_id": s, "start_state": "S", "visual_instruction": "V"}
                                for s in ("SH1", "SH2", "SH3")]}}
PLAN = {"jobs": [{"job_id": f"VJ-{s}", "shot_ids": [s]} for s in ("SH1", "SH2", "SH3")]}


# --- the pure parts -------------------------------------------------------------------------------------------------

def test_approved_keyframes_in_plan_order_and_only_approved_ones():
    frames = [_frame("SH3", "k3", "u3"), _frame("SH1", "k1", "u1"), _frame("SH2", "k2", "u2", approved=False)]
    assert v.approved_keyframes(PLAN, frames, SB) == [
        {"shotId": "SH1", "imageKey": "k1", "imageUrl": "u1"}, {"shotId": "SH3", "imageKey": "k3", "imageUrl": "u3"}]
    no_url = [_frame("SH1", "k1", None)]
    assert v.approved_keyframes(PLAN, no_url, SB) == []
    stale = [{**_frame("SH1"), "prompt": "old text"}]  # not drawn from the current text: not approved
    assert v.approved_keyframes(PLAN, stale, SB) == []
    twice = {"jobs": [{"shot_ids": ["SH1", "SH1"]}, {"shot_ids": ["SH1"]}]}
    assert len(v.approved_keyframes(twice, [_frame()], SB)) == 1
    assert v.approved_keyframes({}, [_frame()], SB) == [] and v.approved_keyframes(PLAN, [], SB) == []
    assert v.approved_keyframes(PLAN, ["junk", None, _frame()], SB)[0]["shotId"] == "SH1"


def test_keyframe_input_names_each_attached_image():
    assert v.keyframe_input([]) is None
    out = v.keyframe_input([{"shotId": "SH2", "imageKey": "k2"}, {"shotId": "SH5", "imageKey": "k5"}])
    assert out == {"version": "rc4.c08.v1", "note": v.KEYFRAME_NOTE, "shots": [
        {"shot_id": "SH2", "image": 1, "keyframe_version": "k2"}, {"shot_id": "SH5", "image": 2, "keyframe_version": "k5"}]}
    assert v.KEYFRAME_INPUT_VERSION == "rc4.c08.v1"
    assert "reference" in v.KEYFRAME_NOTE and "never ask for the image to be copied as a still" in v.KEYFRAME_NOTE


def test_video_payload_is_unchanged_without_keyframes():
    shot = vt.DIRECTION["shots"][0]["shot_id"]
    plan = {"jobs": [{"job_id": f"VJ-{shot}", "shot_ids": [shot], "request_duration_sec": 5, "reference_ids": []}]}
    args = ({"script": vt.SCRIPT}, {"direction": vt.DIRECTION, "assets": []}, vt.STORYBOARD, vt.BRIEF, plan)
    base = v.video_payload(*args)
    assert v.video_payload(*args, keyframes=None) == base and v.video_payload(*args, keyframes={}) == base
    assert "approved_keyframes" not in base
    assert v.video_payload(*args, keyframes={"shots": [1]})["approved_keyframes"] == {"shots": [1]}


# --- the service ----------------------------------------------------------------------------------------------------

def test_scaled_is_a_jpeg_no_larger_than_max_side():
    from PIL import Image

    big = Image.open(io.BytesIO(kf.scaled(_png((2000, 1000)))))
    assert big.format == "JPEG" and big.size == (768, 384) and big.mode == "RGB"
    small = Image.open(io.BytesIO(kf.scaled(_png((40, 20)))))
    assert small.size == (40, 20)
    with pytest.raises(Exception):
        kf.scaled(b"not an image")
    assert (kf.MAX_SIDE, kf.JPEG_QUALITY, kf.MIME, kf.BUDGET_BYTES) == (768, 85, "image/jpeg", 12 * 1024 * 1024)


def _gather(frames, *, budget=None, fail=()):
    budget = kf.BUDGET_BYTES if budget is None else budget

    async def download(url):
        if url in fail:
            raise RuntimeError("404")
        return _png(colour=(len(url), 0, 0))
    return asyncio.run(kf.gather(PLAN, frames, SB, None, download=download, budget=budget))


def test_gather_attaches_in_plan_order_and_records_what_was_left_out():
    frames = [_frame("SH1", "k1", "u1"), _frame("SH2", "k2", "u22"), _frame("SH3", "k3", "u333")]
    out = _gather(frames, fail=("u22",))
    assert [k["shotId"] for k in out["sent"]] == ["SH1", "SH3"] and [m for _, m in out["media"]] == [kf.MIME] * 2
    assert [d for d, _ in out["media"]] == [k["bytes"] for k in out["sent"]]
    assert out["input"] == v.keyframe_input(out["sent"])
    r = out["record"]
    assert r["sent"] == [{"shotId": "SH1", "image": 1, "imageKey": "k1"}, {"shotId": "SH3", "image": 2, "imageKey": "k3"}]
    assert (r["unavailable"], r["overBudget"], r["noApprovedKeyframe"]) == (["SH2"], [], [])
    assert r["bytes"] == sum(len(d) for d, _ in out["media"]) and r["version"] == "rc4.c08.v1"


def test_gather_stops_at_the_budget_and_lists_shots_without_a_keyframe():
    frames = [_frame("SH1", "k1", "u1"), _frame("SH2", "k2", "u2", approved=False), _frame("SH3", "k3", "u3")]
    one = len(kf.scaled(_png(colour=(2, 0, 0))))
    out = _gather(frames, budget=one)
    assert [k["shotId"] for k in out["sent"]] == ["SH1"]
    assert out["record"]["overBudget"] == ["SH3"] and out["record"]["noApprovedKeyframe"] == ["SH2"]
    assert _gather(frames, budget=one - 1)["input"] is None  # nothing fits: no input, no media
    empty = _gather([])
    assert empty["input"] is None and empty["media"] == [] and empty["record"]["noApprovedKeyframe"] == [
        "SH1", "SH2", "SH3"]


# --- the 06 job -----------------------------------------------------------------------------------------------------

@pytest.fixture
def env(monkeypatch):
    state = vt.env.__wrapped__(monkeypatch)
    state.runs.frames[0]["imageUrl"] = "https://cdn/SH1.png"
    state.downloads = []

    async def download(url):
        state.downloads.append(url)
        return _png()
    monkeypatch.setattr(vt.handler, "download_image", download, raising=False)  # absent on the base
    return state


async def _run(env, monkeypatch, *, on, neighbours=False, record=False):
    monkeypatch.setattr(vt.handler.settings, SWITCH, on)
    monkeypatch.setattr(vt.handler.settings, "rc3_neighbour_context_enabled", neighbours)
    monkeypatch.setattr(vt.handler.settings, "rc4_request_record_enabled", record)
    env.runs.writes.clear()
    result = await vt._process(env, [vt.generation_reply()])
    assert result["status"] == "completed"
    (call,) = env.provider.calls
    return call


def _norm_call(call):
    return {k: call[k] for k in ("model", "prompt", "schema", "system_instruction")}


@pytest.mark.asyncio
@pytest.mark.parametrize("neighbours,room", SCENARIOS)
async def test_off_06_requests_equal_the_base(env, monkeypatch, neighbours, room):
    if room:
        async def room_sets_for(runs, project_id, direction_doc):
            return {"L1": {"elements": ["a bed"]}}
        monkeypatch.setattr(vt.handler.rc3_places_service, "room_sets_for", room_sets_for)
    monkeypatch.setattr(vt.handler.settings, "rc3_room_rules_enabled", room)
    if SWITCH in type(vt.handler.settings).model_fields:  # absent on the base
        monkeypatch.setattr(vt.handler.settings, SWITCH, False)
    monkeypatch.setattr(vt.handler.settings, "rc3_neighbour_context_enabled", neighbours)
    await vt._process(env, [vt.generation_reply()])
    (call,) = env.provider.calls
    digest = hashlib.sha256(json.dumps(_norm_call(call), sort_keys=True, default=str).encode()).hexdigest()
    key = f"06 n{neighbours:d} r{room:d}"
    if WRITE:
        OUT[key] = digest
        return
    assert digest == json.loads(GOLDEN.read_text())["requests"][key], key
    assert "keyframeInput" not in env.runs.doc and env.downloads == []


def test_zz_the_off_baseline_covers_every_scenario():
    keys = {f"06 n{n:d} r{r:d}" for n, r in SCENARIOS}
    if WRITE:
        assert set(OUT) == keys
        pathlib.Path(WRITE).write_text(json.dumps({"base": C08_BASE, "requests": OUT}, indent=1, sort_keys=True) + "\n")
        return
    golden = json.loads(GOLDEN.read_text())
    assert golden["base"] == C08_BASE and set(golden["requests"]) == keys


@pytest.mark.asyncio
async def test_on_06_sees_the_approved_keyframe_as_a_reference_with_its_version(env, monkeypatch):
    off = await _run(env, monkeypatch, on=False)
    env.provider.calls.clear()
    on = await _run(env, monkeypatch, on=True)
    assert env.downloads == ["https://cdn/SH1.png"]
    # The text part carries the payload with the new input; the keyframe follows as an inline image.
    (content,) = on["prompt"]
    text, image = content["parts"]
    payload = json.loads(text["text"])
    assert payload["approved_keyframes"]["shots"] == [{"shot_id": "SH1", "image": 1, "keyframe_version": "k1"}]
    assert image["inline_data"]["mime_type"] == "image/jpeg"
    assert image["inline_data"]["data"] == kf.scaled(_png())
    # Everything else is as off: the same system text, schema and model, and the payload minus the new input.
    assert on["system_instruction"] == off["system_instruction"] and on["schema"] == off["schema"]
    assert {k: v_ for k, v_ in payload.items() if k != "approved_keyframes"} == json.loads(off["prompt"])
    assert env.runs.doc["keyframeInput"]["sent"] == [{"shotId": "SH1", "image": 1, "imageKey": "k1"}]
    recorded = env.uploads[vt.PREFIX]["request"]
    assert recorded["media"] == [{"mimeType": "image/jpeg", "bytes": len(kf.scaled(_png()))}]


@pytest.mark.asyncio
async def test_a_shot_without_an_approved_keyframe_is_unchanged(env, monkeypatch):
    off = await _run(env, monkeypatch, on=False)
    env.provider.calls.clear()
    del env.runs.frames[0]["imageUrl"]  # approved, but no picture to show: nothing is attached
    on = await _run(env, monkeypatch, on=True)
    assert _norm_call(on) == _norm_call(off) and env.downloads == []
    assert env.runs.doc["keyframeInput"]["noApprovedKeyframe"] == ["SH1"]


@pytest.mark.asyncio
async def test_a_keyframe_that_cannot_be_read_leaves_06_as_it_was(env, monkeypatch):
    off = await _run(env, monkeypatch, on=False)
    env.provider.calls.clear()

    async def broken(url):
        raise RuntimeError("404")
    monkeypatch.setattr(vt.handler, "download_image", broken)
    on = await _run(env, monkeypatch, on=True)
    assert _norm_call(on) == _norm_call(off) and env.runs.doc["keyframeInput"]["unavailable"] == ["SH1"]


@pytest.mark.asyncio
async def test_another_provider_runs_06_unchanged(env, monkeypatch):
    env.runs.run["model"] = {"provider": "anthropic", "model": "claude-test"}
    monkeypatch.setattr(vt.handler.settings, "anthropic_api_key", "key", raising=False)
    off = await _run(env, monkeypatch, on=False)
    env.provider.calls.clear()
    on = await _run(env, monkeypatch, on=True)
    assert _norm_call(on) == _norm_call(off) and env.downloads == []
    assert env.runs.doc["keyframeInput"] == {"version": "rc4.c08.v1", "sent": [], "notSent": "provider",
                                             "provider": "anthropic"}


@pytest.mark.asyncio
async def test_the_request_record_holds_the_06_text_and_the_keyframe(env, monkeypatch):
    stored = []

    async def store(record, db=None):
        stored.append(copy.deepcopy(record))
        return {"id": record["id"], "written": True}
    monkeypatch.setattr(rr_svc, "store", store)
    on = await _run(env, monkeypatch, on=True, record=True)
    (rec,) = stored
    (content,) = on["prompt"]
    sent_text = on["system_instruction"] + core.TEXT_SEPARATOR + content["parts"][0]["text"]
    assert rec["kind"] == "video_request" and rec["jobId"] == "plan-1" and rec["planId"] == "plan-1"
    assert (rec["projectId"], rec["runId"], rec["directionId"], rec["storyboardId"], rec["shotId"]) == (
        "proj-1", "run-1", "dir-1", "sb-1", None)
    assert rec["instructionDigest"] == _sha(sent_text.encode()) and core.matches(rec, sent_text)
    assert rec["model"] == "gemini-test-pro" and rec["id"].startswith("video_request-")
    (ref,) = rec["references"]
    assert ref == {"role": "keyframe", "assetId": "FRAME:SH1", "label": "SH1", "sourceVersion": "k1",
                   "version": _sha(kf.scaled(_png())), "versionOf": "bytes",
                   "pictureKey": _sha(b"https://cdn/SH1.png")}
    assert env.runs.doc["requestRecord"] == {"id": rec["id"], "written": True}
    # C-04 on alone (C-08 off) records no 06 request: C-04's own scope is unchanged.
    stored.clear()
    await _run(env, monkeypatch, on=False, record=True)
    assert stored == []


def test_the_switch_is_off_by_default_and_not_first_frame_mode():
    from app.config import Settings

    assert Settings.model_fields[SWITCH].default is False
    root = pathlib.Path(__file__).resolve().parents[1] / "app"
    readers = sorted(str(p.relative_to(root)) for p in root.rglob("*.py") if SWITCH in p.read_text())
    # Only the 06 job acts on it; rc3_env_config only records it. The clip handler (first-frame mode lives there,
    # rc3_first_frame_mode_enabled) never reads it.
    assert readers == ["config.py", "core/rc3_env_config.py", "workers/handlers/rc3_video_request_generation.py"]
    src = (root / "workers/handlers/rc3_video_request_generation.py").read_text()
    assert "first_frame" not in src and "bind_frames" not in src



# --- cases the first mutation pass left alive -------------------------------------------------------------------------

def test_a_reference_without_a_role_names_the_problem():
    with pytest.raises(core.RequestRecordError, match="^every reference needs a role$"):
        core.reference(b"b", role="")


def test_an_unreadable_keyframe_is_logged_with_its_shot(caplog):
    import logging

    with caplog.at_level(logging.WARNING, logger=kf.logger.name):
        out = _gather([_frame("SH1", "k1", "u1")], fail=("u1",))
    assert out["record"]["unavailable"] == ["SH1"]
    (log,) = [r for r in caplog.records if r.name == kf.logger.name]
    assert log.getMessage() == "[RC3-06-KEYFRAME] could not read the keyframe of SH1" and log.exc_info


def test_approved_keyframes_without_sources_does_not_compare_the_sheets():
    """Without ``asset_sources`` the sheets a frame was drawn from are not compared (as ``frame_approved``)."""
    with_refs = {**_frame(), "inputReferences": [{"assetId": "CHAR:P1", "imageRef": "https://cdn/old.png"}]}
    assert [k["shotId"] for k in v.approved_keyframes(PLAN, [with_refs], SB)] == ["SH1"]
    live = {"CHAR:P1": {"name": "P1", "imageRef": "https://cdn/new.png"}}
    assert v.approved_keyframes(PLAN, [with_refs], SB, live) == []  # a redrawn sheet since: no longer approved
