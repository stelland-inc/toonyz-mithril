"""C-05 (S3-309 / S3-305), off-identity: keyframe and clip requests that carry room text equal the **base's**.

``fixtures/rc4_c05_room_off_baseline.json`` holds, per scenario, the SHA-256 of every Gemini keyframe request and every
Seedance clip submit (with the room fields the handlers store beside them: ``placeSet``, ``roomSet``, ``sentPrompt``)
as the handlers sent them on a base without C-05. It was written by running this same file there with
``RC4_C05_BASELINE_WRITE=<path>``: first on ``4f84b747``, before C-05; re-recorded for #1080 (SYNC-1080, 2026-12-02)
on ``7142579e`` (Rafi's sandbox merge with #1080) with C-05's merge ``aac9b4d4`` reverted (``git merge-tree
--write-tree --merge-base aac9b4d4 7142579e aac9b4d4^1``, tree ``aec0c5f7``). The only differences from the first
recording are #1080's always-on parts in every clip submit: ``generate_audio`` true and the one-framing and sound lines
at the end of the prompt. Keyframe requests are unchanged. Evidence: ``docs/audit/sync-1080-2026-12-02/03-evidence.md``.

The scenarios are the ones whose request carries room text today (W-1 to W-3):
- keyframes: place sets on or off x room rules on or off x six cameras (solved facing N, solved facing W, unknown
  ``walls_disagree``, no camera record, doorway inside, doorway outside) = 24;
- clips: room rules on or off x five keyframes (placed by the solver, doorway inside, doorway outside, plain, no place
  set) = 10.

On the head each scenario runs in four modes, and every one must hash as the base did:
- ``off``: ``rc4_approved_room_text_enabled`` off;
- ``seam``: the switch on, with the resolver seam ``room_key_for`` as shipped and nothing else set (no project opted
  in: the seam answers None before reading anything);
- ``wired``: the switch on, the seam wired to K-4b for real (``app.services.rc4_room_background``), the project opted
  in, the room-records switch on, and the store holding an approved room, verified, bound to the scene's background
  (``L1``). K-4b reads it and answers None, because no record states the Bible-faced convention yet (K4B-Q1); the
  diagnosis is checked to be ``WALL_CONVENTION``;
- ``unusable``: the switch on, with the seam returning reads that must be refused (not approved, no wall convention,
  another convention, broken). These record why on the frame doc (``approvedRoom``), which is not hashed here and is
  asserted in ``test_rc4_render_c05_approved_room.py``.

Offline and $0: no provider is called. Images are ``FIXTURE_PNG`` (``test_rc4_render_off_baseline``), not ``_png()``,
so the digests do not depend on the interpreter's zlib.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import os
from pathlib import Path

import pytest

from tests.test_rc4_render_off_baseline import FIXTURE_PNG, _norm

GOLDEN = Path(__file__).parent / "fixtures" / "rc4_c05_room_off_baseline.json"
WRITE = os.environ.get("RC4_C05_BASELINE_WRITE")
BASE = "7142579e-aac9b4d4"  # 7142579e with C-05 reverted (first recording: 4f84b747)
SWITCH = "rc4_approved_room_text_enabled"
CAMERAS = ("solved_n", "solved_w", "unknown", "none", "doorway_in", "doorway_out")
FRAMES = [(p, r, c) for p, r in itertools.product([False, True], repeat=2) for c in CAMERAS]
KEYFRAMES = ("placed", "doorway_in", "doorway_out", "plain", "no_place_set")
CLIPS = list(itertools.product([False, True], KEYFRAMES))
MODES = ("off", "seam", "wired", "unusable")
OUT: dict[str, str] = {}

# Reads the seam may return that must never be used (CD-36: fail closed).
UNUSABLE = (
    {"schema": "rc4.room_record.read.v1", "state": "not_approved", "roomKey": "room_l1"},
    {"schema": "rc4.room_record.read.v1", "state": "gate_closed"},
    {"schema": "rc4.room_record.read.v1", "state": "broken"},
    {"schema": "rc4.room_record.read.v1", "state": "approved", "roomKey": "room_l1", "version": 1,
     "walls": {w: {"objects": []} for w in "NESW"}, "unplaced": []},  # no wall convention
    {"schema": "rc4.room_record.read.v1", "state": "approved", "roomKey": "room_l1", "version": 1,
     "wallConvention": "room_own", "walls": {w: {"objects": []} for w in "NESW"}, "unplaced": []},
    "not a read",
    RuntimeError("the room store is down"),  # the seam raises
)


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(_norm(value), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _check(key: str, value) -> None:
    digest = _hash(value)
    if WRITE:
        OUT[key] = digest
        return
    assert digest == json.loads(GOLDEN.read_text())["requests"][key], key


def _mode(monkeypatch, settings, mode: str, pick: int = 0) -> list:
    """Sets the C-05 switch for ``mode``; returns the list the seam appends its calls to (empty for ``off``). In
    ``unusable`` the seam answers ``UNUSABLE[pick]`` (raising it when it is an exception)."""
    calls: list = []
    if SWITCH not in type(settings).model_fields:  # the base: only ``off`` exists
        if mode != "off":
            pytest.skip("C-05 is not on the base")
        return calls
    monkeypatch.setattr(settings, SWITCH, mode != "off")
    if mode == "off":
        return calls
    from app.services import rc3_approved_rooms

    shipped = rc3_approved_rooms.room_key_for
    read = UNUSABLE[pick % len(UNUSABLE)]
    if mode == "wired":
        from app.core import rc3_step3_approvers as guard
        from app.services import firestore
        from app.services import rc4_room_background as k4b
        from tests.rc3_bible_fake_firestore import FakeFirestore
        from tests.test_rc4_room_background import APPROVERS, stored

        db, seeded = FakeFirestore(), []
        monkeypatch.setattr(guard, "configured", lambda: guard.allowlist(",".join(sorted(APPROVERS))))
        monkeypatch.setattr(firestore, "get_db", lambda: db)
        monkeypatch.setattr(settings, "rc4_room_records_enabled", True)
        monkeypatch.setattr(settings, "rc4_room_records_projects", "proj-1")

    async def seam(project_id, background):
        calls.append((project_id, dict(background)))
        if mode == "seam":
            return await shipped(project_id, background)
        if mode == "wired":
            if not seeded:
                seeded.append(await stored(db, place_ids=("L1",), verified=True, root=f"projects/{project_id}"))
            answer = await shipped(project_id, background)
            found = await k4b.lookup_room_for_background(db, f"projects/{project_id}", background["assetId"],
                                                         production=True)
            assert answer is None and found["why"] == k4b.lookup.WALL_CONVENTION, found
            return answer
        if isinstance(read, Exception):
            raise read
        return read

    monkeypatch.setattr(rc3_approved_rooms, "room_key_for", seam)
    return calls


def _doorway(code):
    return {"status": "unknown", "shotState": {"unknown": {"code": code, "detail": "d"}, "walls": {}}}


SHADOWS = {
    "solved_n": {"status": "solved", "shotState": {"walls": {"faced": "N"}}},
    "solved_w": {"status": "solved", "shotState": {"walls": {"faced": "W"}}},
    "unknown": _doorway("walls_disagree"),
    "none": None,
    "doorway_in": _doorway("target_outside_room"),
    "doorway_out": _doorway("target_outside_room"),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("place,room,camera", FRAMES)
async def test_keyframe_room_text_equals_the_base(monkeypatch, place, room, camera, mode):
    from app.services import rc3_places as places_service
    from app.workers.handlers import rc3_frame_generation as handler
    from tests import test_rc3_frame_handler as ft
    from tests.test_rc3_places import RECORD
    from tests.test_rc3_visual_qa import doc

    state = ft.env.__wrapped__(monkeypatch)

    async def download(url):
        state.downloads.append(url)
        return FIXTURE_PNG

    async def people(runs, job, project_id, image_ref, image=None, *, check_now=True, record=None):
        return {"status": "pass"}

    monkeypatch.setattr(handler, "download_image", download)
    monkeypatch.setattr(places_service, "people_check", people)
    state.runs.direction.update(doc())
    for name, value in (("rc3_place_sets_enabled", place), ("rc3_keyframe_fixes_enabled", True),
                        ("rc3_scene_graph_enabled", True), ("rc3_camera_solver_enabled", True),
                        ("rc3_room_rules_enabled", room), ("rc3_shot_spec_enabled", True)):
        monkeypatch.setattr(handler.settings, name, value)
    record = {**RECORD, "zones": {}}  # unlinked, so the doorway rule decides the doorway cameras (W-2)

    async def get_record(project_id, background_id):
        return record

    async def background(project_id, background_id):
        return {"id": background_id, "angles": [{"angle": "medium", "imageRef": "https://cdn/a.png"}]}

    async def shadow_for_frame(runs, project_id, run_id, direction_doc, shot_id):
        return SHADOWS[camera]

    state.runs.get_place_record, state.runs.get_background = get_record, background
    monkeypatch.setattr(handler.rc3_camera_shadow, "shadow_for_frame", shadow_for_frame)
    depth = "fore" if camera == "doorway_out" else "mid"
    shot = {"framing": {"toward": "Mira", "size": "MS"}, "zones": {"z_door": "front-door area"},
            "visibleCast": [{"entityId": "P1", "name": "Mira", "zone": "ext_z_door", "depth": depth}]}
    monkeypatch.setattr(handler.rc3_shot_spec, "build", lambda direction_doc, shot_id, face_hidden=None: shot)
    monkeypatch.setattr(handler.rc3_shot_spec, "validate",
                        lambda spec, asset_ids, sources: {"assetIds": list(asset_ids), "missing": [], "added": [],
                                                          "dropped": []})
    calls = _mode(monkeypatch, handler.settings, mode, FRAMES.index((place, room, camera)))

    result = await handler.process_rc3_frame("frame-1")
    assert result["status"] == "completed"
    key = f"frame p{place:d} r{room:d} {camera}"
    requests = [r.model_dump() for r, _ in state.provider.requests]
    assert requests and all(img == FIXTURE_PNG for r in requests for img in r["reference_images"]), key
    frame = state.runs.frame
    _check(key, {"requests": requests, "placeSet": frame.get("placeSet"), "roomSet": frame.get("roomSet")})
    # The seam is asked only where the switch can act: place sets and room rules both on.
    assert bool(calls) == (mode != "off" and place and room), key
    if mode in ("seam", "wired"):
        assert "approvedRoom" not in frame, key  # the seam's None leaves no trace
        assert calls == [] or calls == [("proj-1", {**state.runs.direction["assetSources"]["BG:L1"], "assetId": "BG:L1"})]
    if mode == "unusable" and calls:
        assert frame["approvedRoom"]["assetId"] == "BG:L1" and frame["approvedRoom"]["refused"], key
        assert frame["approvedRoom"]["roomKey"] is None, key  # a refusal names no room (C05-R-M1)


def _keyframe(kind: str) -> dict:
    refs = [{"assetId": "CHAR:P1", "role": "sheet", "imageRef": "https://cdn/p1-face.png"},
            {"assetId": "BG:L1", "role": "background", "view": "bed-wall", "imageRef": "https://cdn/l1-bed-wall.png"}]
    place_set = {"placeSet": {"BG:L1": {"wall": "left", "view": "bed-wall", "reason": "faces_wall", "people": "pass"}}}
    zones = {"z_door": "front-door area (room boundary)", "z_bed": "bed area", "z_open_floor": "open floor"}
    narin_in = {"entityId": "C_NARIN_PRESENT", "name": "Narin", "zone": "z_door"}
    eunho_out = {"entityId": "C_BAEK_EUNHO_PRESENT", "name": "Baek Eunho", "zone": "ext_z_door"}
    if kind == "placed":
        return {"references": refs, **place_set, "roomSet": {"faced": "W", "source": "solver", "outside": False},
                "cameraShadow": SHADOWS["solved_w"]}
    if kind == "doorway_in":
        spec = {"framing": {"toward": "Baek Eunho", "size": "MS"}, "zones": zones,
                "visibleCast": [{**eunho_out, "depth": "mid"}, {**narin_in, "depth": "fore"}]}
        return {"references": refs, **place_set, "cameraShadow": _doorway("target_outside_room"), "shotSpec": spec,
                "roomSet": {"faced": "N", "source": "doorway:target_outside_room", "outside": False}}
    if kind == "doorway_out":
        spec = {"framing": {"toward": "Narin", "size": "MS"}, "zones": zones,
                "visibleCast": [{**eunho_out, "depth": "fore"}, {**narin_in, "depth": "mid"}]}
        return {"references": refs, **place_set, "cameraShadow": _doorway("angle_pov"), "shotSpec": spec,
                "roomSet": {"faced": "N", "source": "doorway:angle_pov", "outside": True}}
    if kind == "plain":
        return {"references": refs, **place_set, "cameraShadow": SHADOWS["solved_w"]}
    return {"references": refs}


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("room,kind", CLIPS)
async def test_clip_room_text_equals_the_base(monkeypatch, room, kind, mode):
    from app.workers.handlers import rc3_clip_generation as handler
    from tests import test_rc3_clip_handler as ct
    from tests.test_rc3_room_rules_w1 import NARIN

    state = ct.env.__wrapped__(monkeypatch)
    monkeypatch.setattr(handler.settings, "rc3_room_rules_enabled", room)
    monkeypatch.setattr(handler.settings, "rc3_place_sets_enabled", True)
    state.runs.frames[0].update({"inputReferences": None, **_keyframe(kind)})
    state.runs.direction["assetSources"]["BG:L1"].update(sheetType="background", docId="bg-l1")

    async def get_place_record(project_id, background_id):
        return NARIN

    state.runs.get_place_record = get_place_record
    calls = _mode(monkeypatch, handler.settings, mode)
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed"
    key = f"clip r{room:d} {kind}"
    clip = state.runs.clips["SH1"]
    _check(key, {"submits": [s.model_dump() for inst in ct.FakeSeedance.instances for s, _ in inst.submits],
                 "roomSet": clip.get("roomSet"), "sentPrompt": clip.get("sentPrompt")})
    # A clip asks the seam only for a keyframe drawn with an approved room (none here), so never.
    assert calls == [], key


def test_zz_the_baseline_covers_every_scenario():
    keys = {f"frame p{p:d} r{r:d} {c}" for p, r, c in FRAMES} | {f"clip r{r:d} {k}" for r, k in CLIPS}
    if WRITE:
        assert set(OUT) == keys
        Path(WRITE).write_text(json.dumps({"base": BASE, "requests": OUT}, indent=1, sort_keys=True) + "\n")
        return
    golden = json.loads(GOLDEN.read_text())
    assert golden["base"] == BASE and set(golden["requests"]) == keys and len(keys) == 34
