"""C-04: the request-record store and its two call sites (keyframe and clip). Offline, $0: no Firestore, no provider.

Off (``RC4_REQUEST_RECORD_ENABLED`` false, the default): nothing is built or stored and every request and document is
byte-identical. On: one ``rc3.request_record.v1`` per distinct request, stored before the provider call, whose digest is
the digest of the exact text sent; a store failure never stops or changes the request.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
from types import SimpleNamespace

import pytest
from google.api_core import exceptions as gexc

from app.core import rc3_request_record as core
from app.services import rc3_request_record as svc
from app.workers.handlers import rc3_clip_generation as clip_handler
from app.workers.handlers import rc3_frame_generation as frame_handler
from tests import test_rc3_clip_handler as clip_tests
from tests import test_rc3_frame_handler as frame_tests

SWITCH = "rc4_request_record_enabled"


def _sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


# --- the store ----------------------------------------------------------------------------------------------------

class _Doc:
    def __init__(self, db, path):
        self.db, self.path = db, path

    def collection(self, name):
        return _Coll(self.db, f"{self.path}/{name}")

    async def create(self, data):
        if self.db.raises:
            raise self.db.raises
        if self.path in self.db.docs:
            raise gexc.AlreadyExists("exists")
        self.db.docs[self.path] = data


class _Coll:
    def __init__(self, db, path):
        self.db, self.path = db, path

    def document(self, doc_id):
        return _Doc(self.db, f"{self.path}/{doc_id}")


class FakeDb:
    def __init__(self):
        self.docs, self.raises = {}, None

    def collection(self, name):
        return _Coll(self, name)


def _record(**kw):
    base = dict(kind=core.CLIP, job_id="j", model="seedance", instruction="go",
                references=[core.reference("u", role="start")], ids={"projectId": "p1"},
                switch_state={"on": [], "count": 0, "digest": "d"})
    return core.build(**{**base, **kw})


def test_store_creates_once_under_the_project_and_never_overwrites():
    db, rec = FakeDb(), _record()
    out = asyncio.run(svc.store(rec, db))
    assert out == {"id": rec["id"], "written": True}
    (path, data), = db.docs.items()
    assert path == f"projects/p1/rc3RequestRecords/{rec['id']}"
    assert {k: v for k, v in data.items() if k != "createdAt"} == rec and "createdAt" in data
    assert asyncio.run(svc.store(rec, db)) == {"id": rec["id"], "written": False, "existing": True}
    assert len(db.docs) == 1


def test_store_is_fail_open():
    db, rec = FakeDb(), _record()
    db.raises = RuntimeError("down")
    assert asyncio.run(svc.store(rec, db)) == {"id": rec["id"], "written": False, "error": "RuntimeError"}


def test_record_builds_and_stores_and_reports_an_invalid_record():
    db = FakeDb()
    out = asyncio.run(svc.record(db, kind=core.KEYFRAME, job_id="j", model="m", instruction="x",
                                 references=[], ids={"projectId": "p"}, switch_state={}))
    assert out["written"] is True and out["id"].startswith("keyframe-")
    bad = asyncio.run(svc.record(db, kind="sheet", job_id="j", model="m", instruction="x", references=[],
                                 ids={"projectId": "p"}, switch_state={}))
    assert bad == {"id": None, "written": False, "error": "invalid"} and len(db.docs) == 1


def test_clip_roles_and_references_in_the_order_sent():
    assert svc.clip_role({"role": "sheet", "assetId": "BG:x"}) == "sheet"
    assert [svc.clip_role({"assetId": a}) for a in ("BG:L1", "FX:f", "CHAR:P1", None)] == \
        ["background", "effect", "sheet", "sheet"]
    submit = SimpleNamespace(image_url="https://f.png", reference_image_urls=["https://c.png", "https://p.png",
                                                                             "https://bg.png", "https://x.png"])
    refs = [{"assetId": "CHAR:P1", "imageRef": "https://p.png", "crop": "face"},
            {"assetId": "BG:L1", "imageRef": "https://bg.png"}]
    out = svc.clip_references(submit, refs, [{"imageRef": "https://c.png"}])
    assert [(r["role"], r["assetId"], r.get("crop")) for r in out] == [
        ("start", None, None), ("text_card", None, None), ("sheet", "CHAR:P1", "face"),
        ("background", "BG:L1", None), ("unknown", None, None)]
    assert [r["version"] for r in out] == [_sha(u.encode()) for u in ("https://f.png", *submit.reference_image_urls)]
    assert svc.clip_references(SimpleNamespace(image_url=None, reference_image_urls=None), [], []) == []


def test_the_recording_provider_records_then_sends_and_delegates_the_rest():
    order = []

    class Inner:
        name = "inner"

        async def submit_job(self, request, key):
            order.append(("send", request.prompt))
            return "task"

    async def fake_record(db=None, **fields):
        order.append(("record", fields["instruction"]))
        return {"id": "r1", "written": True}

    ctx = {"references": [], "card_refs": [], "job_id": "j", "ids": {"projectId": "p"}, "switches": {}}
    wrapped = svc.RecordingVideoProvider(Inner(), lambda: ctx, model="seedance")
    import app.services.rc3_request_record as module
    saved, module.record = module.record, fake_record
    try:
        req = SimpleNamespace(prompt="P", image_url="u", reference_image_urls=[], model_override=None)
        assert asyncio.run(wrapped.submit_job(req, "k")) == "task"
    finally:
        module.record = saved
    assert order == [("record", "P"), ("send", "P")] and wrapped.records == [{"id": "r1", "written": True}]
    assert wrapped.name == "inner"


def test_the_recording_provider_sends_even_when_a_reference_cannot_be_versioned():
    class Inner:
        async def submit_job(self, request, key):
            return "task"

    ctx = {"references": [], "card_refs": [], "job_id": "j", "ids": {"projectId": "p"}, "switches": {}}
    wrapped = svc.RecordingVideoProvider(Inner(), lambda: ctx, model="seedance")
    req = SimpleNamespace(prompt="P", image_url="", reference_image_urls=[""], model_override=None)
    assert asyncio.run(wrapped.submit_job(req, "k")) == "task"
    assert wrapped.records == [{"id": None, "written": False, "error": "invalid_reference"}]


def test_store_and_record_use_the_workers_client_by_default(monkeypatch):
    import app.services.firestore as firestore_module

    db = FakeDb()
    monkeypatch.setattr(firestore_module, "get_db", lambda: db)
    rec = _record()
    assert asyncio.run(svc.store(rec)) == {"id": rec["id"], "written": True}
    out = asyncio.run(svc.record(kind=core.CLIP, job_id="j2", model="m", instruction="x", references=[],
                                 ids={"projectId": "p1"}, switch_state={}))
    assert out["written"] is True and len(db.docs) == 2


def test_failures_are_logged(caplog):
    import logging

    db, rec = FakeDb(), _record()
    db.raises = RuntimeError("down")
    with caplog.at_level(logging.WARNING, logger=svc.logger.name):
        asyncio.run(svc.store(rec, db))
        asyncio.run(svc.record(db, kind="sheet", job_id="j", model="m", instruction="x", references=[],
                               ids={"projectId": "p"}, switch_state={}))
    stored, built = caplog.records
    assert stored.getMessage() == f"[RC3-REQUEST-RECORD] could not store {rec['id']}" and stored.exc_info
    assert built.getMessage() == "[RC3-REQUEST-RECORD] not recorded: unknown request kind 'sheet'"


def test_clip_references_skip_junk_and_references_without_a_picture():
    submit = SimpleNamespace(image_url=None, reference_image_urls=["https://p.png", "https://c.png"])
    refs = ["junk", {"assetId": "CHAR:X"}, {"assetId": "CHAR:P1", "imageRef": "https://p.png"}]
    cards = [None, {"name": "no picture"}, {"imageRef": "https://c.png"}]
    out = svc.clip_references(submit, refs, cards)
    assert [(r["role"], r["assetId"]) for r in out] == [("sheet", "CHAR:P1"), ("text_card", None)]


def test_the_recording_provider_stores_through_the_default_client_and_keeps_a_model_override(monkeypatch):
    import app.services.firestore as firestore_module

    db = FakeDb()
    monkeypatch.setattr(firestore_module, "get_db", lambda: db)

    class Inner:
        async def submit_job(self, request, key):
            return "task"

    ctx = {"references": [], "card_refs": [], "job_id": "j", "ids": {"projectId": "p"}, "switches": {}}
    wrapped = svc.RecordingVideoProvider(Inner(), lambda: ctx, model="seedance")
    for override in (None, "seedance-pro"):
        req = SimpleNamespace(prompt=f"P{override}", image_url="u", reference_image_urls=[], model_override=override)
        asyncio.run(wrapped.submit_job(req, "k"))
    assert [r["written"] for r in wrapped.records] == [True, True]
    assert sorted(d["model"] for d in db.docs.values()) == ["seedance", "seedance-pro"]


def test_the_switch_is_off_by_default():
    from app.config import Settings

    assert Settings.model_fields[SWITCH].default is False


# --- the keyframe call site -----------------------------------------------------------------------------------------

@pytest.fixture
def stored(monkeypatch):
    out = []

    async def store(record, db=None):
        out.append(copy.deepcopy(record))
        return {"id": record["id"], "written": True}
    monkeypatch.setattr(svc, "store", store)
    return out


@pytest.fixture
def frame_env(monkeypatch):
    state = frame_tests.env.__wrapped__(monkeypatch)
    state.provider.model_name = "gemini-image-test"  # the real provider has one; the fake does not
    return state


@pytest.mark.asyncio
async def test_keyframe_off_records_nothing_and_changes_nothing(frame_env, monkeypatch, stored):
    monkeypatch.setattr(frame_handler.settings, SWITCH, False)
    await frame_handler.process_rc3_frame("frame-1")
    (req_a, _), = frame_env.provider.requests
    assert stored == [] and "requestRecord" not in frame_env.runs.frame
    frame_env.provider.requests.clear()
    frame_env.runs.frame = {"order": 0, "status": "queued", "missing": [], "approval": {"imageKey": "x"}}
    monkeypatch.setattr(frame_handler.settings, SWITCH, True)
    await frame_handler.process_rc3_frame("frame-1")
    (req_b, _), = frame_env.provider.requests
    assert req_a.model_dump() == req_b.model_dump()  # on records; it never changes what is sent


@pytest.mark.asyncio
async def test_keyframe_on_one_record_whose_digest_is_the_sent_text(frame_env, monkeypatch, stored):
    monkeypatch.setattr(frame_handler.settings, SWITCH, True)
    seen_before_call = []
    original = frame_env.provider.generate_image

    async def generate_image(request, key):
        seen_before_call.append(len(stored))
        return await original(request, key)
    frame_env.provider.generate_image = generate_image
    await frame_handler.process_rc3_frame("frame-1")
    (req, _), = frame_env.provider.requests
    (rec,), frame = stored, frame_env.runs.frame
    assert seen_before_call == [1]  # stored before the image call
    assert rec["schema"] == core.SCHEMA and rec["kind"] == "keyframe" and rec["jobId"] == "frame-1"
    assert rec["instructionDigest"] == _sha(req.prompt.encode()) == _sha(frame["sentPrompt"].encode())
    assert core.matches(rec, frame["sentPrompt"])
    assert [r["role"] for r in rec["references"]] == req.reference_roles
    assert [r["assetId"] for r in rec["references"]] == ["CHAR:P1", "BG:L1"]
    assert [r["version"] for r in rec["references"]] == [_sha(b) for b in req.reference_images]
    assert {r["versionOf"] for r in rec["references"]} == {"bytes"}
    assert (rec["projectId"], rec["runId"], rec["directionId"], rec["storyboardId"], rec["shotId"]) == \
        ("proj-1", "run-1", "dir-1", "sb-1", "SH1")
    assert rec["model"] and rec["clientId"] == "internal" and rec["clientIdSource"] == core.CLIENT_ID_SOURCE
    assert SWITCH in rec["switches"]["on"]
    assert frame["requestRecord"] == {"id": rec["id"], "written": True}


@pytest.mark.asyncio
async def test_keyframe_style_anchor_is_recorded_first(frame_env, monkeypatch, stored):
    monkeypatch.setattr(frame_handler.settings, SWITCH, True)
    monkeypatch.setattr(frame_handler.settings, "rc3_identity_assets_enabled", True)

    async def identity_references(runs, job, project_id, references, **kw):
        return references, {}

    async def style_anchor(runs, project_id):
        return b"ANCHOR", {"styleKeyword": "ink", "styleRules": ""}
    monkeypatch.setattr(frame_handler.rc3_identity_assets, "identity_references", identity_references)
    monkeypatch.setattr(frame_handler.rc3_identity_assets, "style_anchor", style_anchor)
    await frame_handler.process_rc3_frame("frame-1")
    (rec,) = stored
    assert rec["references"][0] == {"role": "style_anchor", "assetId": None, "version": _sha(b"ANCHOR"),
                                     "versionOf": "bytes"}


@pytest.mark.asyncio
async def test_keyframe_a_record_that_cannot_be_built_is_reported_and_the_draw_goes_on(frame_env, monkeypatch, stored):
    monkeypatch.setattr(frame_handler.settings, SWITCH, True)
    del frame_env.provider.model_name  # no model name: the record is refused, never written in part
    result = await frame_handler.process_rc3_frame("frame-1")
    assert result["status"] == "completed" and stored == []
    assert frame_env.runs.frame["requestRecord"] == {"id": None, "written": False, "error": "invalid"}


@pytest.mark.asyncio
async def test_keyframe_a_store_failure_never_stops_the_draw(frame_env, monkeypatch):
    monkeypatch.setattr(frame_handler.settings, SWITCH, True)

    async def store(record, db=None):
        return {"id": record["id"], "written": False, "error": "RuntimeError"}
    monkeypatch.setattr(svc, "store", store)
    result = await frame_handler.process_rc3_frame("frame-1")
    assert result["status"] == "completed" and frame_env.runs.frame["requestRecord"]["written"] is False


# --- the clip call site ---------------------------------------------------------------------------------------------

@pytest.fixture
def clip_env(monkeypatch):
    return clip_tests.env.__wrapped__(monkeypatch)


@pytest.mark.asyncio
async def test_clip_off_records_nothing_and_on_sends_the_same_submit(clip_env, monkeypatch, stored):
    monkeypatch.setattr(clip_handler.settings, SWITCH, False)
    await clip_handler.process_rc3_clip("clip-SH1")
    off = clip_tests.FakeSeedance.instances[-1].submits[0][0]
    assert stored == [] and "requestRecords" not in clip_env.runs.clips["SH1"]
    clip_env.runs.clips["SH1"] = {"shotId": "SH1", "order": 0, "status": "queued"}
    monkeypatch.setattr(clip_handler.settings, SWITCH, True)
    await clip_handler.process_rc3_clip("clip-SH1")
    on = clip_tests.FakeSeedance.instances[-1].submits[0][0]
    assert on.model_dump() == off.model_dump()


@pytest.mark.asyncio
async def test_clip_on_one_record_per_submit_with_the_sent_text(clip_env, monkeypatch, stored):
    monkeypatch.setattr(clip_handler.settings, SWITCH, True)
    await clip_handler.process_rc3_clip("clip-SH1")
    submits = clip_tests.FakeSeedance.instances[-1].submits
    clip = clip_env.runs.clips["SH1"]
    assert len(stored) == len(submits) == 1
    (rec,), (submit, _key) = stored, submits[0]
    assert rec["kind"] == "clip" and rec["jobId"] == "clip-SH1" and rec["planId"] == "plan-1"
    assert rec["instructionDigest"] == _sha(submit.prompt.encode()) and core.matches(rec, clip["sentPrompt"])
    assert [(r["role"], r["assetId"]) for r in rec["references"]] == [
        ("start", None), ("sheet", "CHAR:P1"), ("background", "BG:L1")]
    assert [r["version"] for r in rec["references"]] == [
        _sha(u.encode()) for u in (submit.image_url, *submit.reference_image_urls)]
    assert rec["model"] == clip_handler.SEEDANCE_MODEL and rec["clientId"] == "internal"
    assert clip["requestRecords"] == [{"id": rec["id"], "written": True}]


@pytest.mark.asyncio
async def test_s3_409_measured_through_the_request_record(monkeypatch, stored):
    """D3 condition 6: with C-03 and C-04 on, every asset the keyframe was drawn with is in the clip's request record,
    and the clip records 0 mismatches."""
    from tests.test_rc4_render_c03_clip_keyframe_refs import env as c03_env

    state = c03_env.__wrapped__(monkeypatch)
    monkeypatch.setattr(clip_handler.settings, SWITCH, True)
    _submit, clip = await state.run(True)
    (rec,) = stored
    sent = {r["assetId"] for r in rec["references"] if r["assetId"]}
    drawn = {r["assetId"] for r in state.runs.frames[0]["references"] if not r["assetId"].startswith("FX:")}
    assert drawn <= sent and clip["keyframeRefs"]["mismatches"] == []
    monkeypatch.setattr(clip_handler.settings, "rc4_clip_keyframe_refs_enabled", False)
    stored.clear()
    state.runs.clips["SH1"] = {"shotId": "SH1", "order": 0, "status": "queued"}
    await clip_handler.process_rc3_clip("clip-SH1")
    (rec_off,) = stored
    assert not drawn <= {r["assetId"] for r in rec_off["references"] if r["assetId"]}  # the gap, seen in the record
