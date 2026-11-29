"""Stream C, C-03 (S3-409, owner decision D3): clip references equal to the keyframe's actual references.

Behind ``RC4_CLIP_KEYFRAME_REFS_ENABLED`` (new, off by default; ``rc3_frame_refs_in_clip_enabled`` stays declined and
off and is never read here). With it on, the clip reads the keyframe's ``references`` from its frame document: the
shot's own assets (the direction shot's ``asset_ids``) first and never trimmed, then every asset the keyframe was drawn
with that the shot lacks, each with the picture the keyframe used. The shot's own face crops are never dropped to make
room. The old R-5 source (the storyboard text's ``asset_ids``) is never used. Off sends byte-identical requests.
Acceptance: 0 mismatches between the clip's and the keyframe's references (``rc3_video.reference_mismatches``),
recorded on the clip as ``keyframeRefs.mismatches``. Offline, $0.
"""

from __future__ import annotations

import copy
import pathlib

import pytest

from app.core import rc3_identity
from app.core import rc3_video as v
from app.workers.handlers import rc3_clip_generation as handler
from tests import test_rc3_clip_handler as clip_tests

SWITCH = "rc4_clip_keyframe_refs_enabled"


def _crop(asset_id, kind, sheet, name="x"):
    return {"assetId": asset_id, "name": name, "role": "sheet", "crop": kind, "imageRef": f"{sheet}#{kind}",
            "sheetImageRef": sheet}


SOURCES = {
    "CHAR:P1": {"name": "P1", "imageRef": "https://cdn/p1.png"},
    "CHAR:P2": {"name": "P2", "imageRef": "https://cdn/p2.png"},
    "CHAR:P3": {"name": "P3", "imageRef": "https://cdn/p3.png"},
    "BG:L1": {"name": "Alley", "imageRef": "https://cdn/l1.png"},
    "PROP:K": {"name": "Key", "imageRef": "https://cdn/k.png"},
}
KEYFRAME = {"references": [
    _crop("CHAR:P1", "face", "https://cdn/p1-state.png"), _crop("CHAR:P1", "body", "https://cdn/p1-state.png"),
    {"assetId": "CHAR:P2", "name": "P2", "role": "sheet", "imageRef": "https://cdn/p2.png"},
    {"assetId": "BG:L1", "name": "Alley", "role": "background", "imageRef": "https://cdn/l1-plate-n.png", "view": "n"},
    {"assetId": "FX:fire", "name": "fire effect", "role": "sheet", "imageRef": "https://cdn/fx.png"},
]}


# --- the pure parts ---------------------------------------------------------------------------------------------

def test_own_first_then_the_keyframes_extras_with_the_keyframes_pictures():
    out = v.keyframe_references(KEYFRAME, ["CHAR:P1", "BG:L1"], SOURCES)
    assert out["ids"] == ["CHAR:P1", "BG:L1", "CHAR:P2"]
    assert out["images"] == {"CHAR:P1": {"imageRef": "https://cdn/p1-state.png", "stateKey": None},
                             "BG:L1": {"imageRef": "https://cdn/l1-plate-n.png", "stateKey": None},
                             "CHAR:P2": {"imageRef": "https://cdn/p2.png", "stateKey": None}}
    r = out["record"]
    assert (r["source"], r["added"], r["dropped"], r["unavailable"]) == ("keyframe", ["CHAR:P2"], [], [])
    assert r["keyframeIds"] == ["CHAR:P1", "CHAR:P2", "BG:L1"] and r["version"] == v.KEYFRAME_REFS_VERSION
    assert v.KEYFRAME_REFS_VERSION == "rc4.s3-409.v1" and r["own"] == ["CHAR:P1", "BG:L1"]
    assert set(r) == {"version", "source", "own", "added", "dropped", "unavailable", "keyframeIds"}


def test_the_shots_own_assets_are_never_trimmed_and_extras_that_do_not_fit_are_recorded():
    own = ["CHAR:P1", "CHAR:P3", "BG:L1", "PROP:K"]  # 2 + 2 + 1 + 1 = 6 of 8
    frame = {"references": [{"assetId": a, "imageRef": f"https://cdn/{a}.png"} for a in ("CHAR:P2", "BG:L2")]}
    sources = {**SOURCES, "BG:L2": {"name": "L2", "imageRef": "u"}}
    out = v.keyframe_references(frame, own, sources)
    assert out["ids"] == own + ["CHAR:P2"] and out["record"]["dropped"] == ["BG:L2"]
    out = v.keyframe_references(frame, own + ["PROP:Z", "PROP:Y", "PROP:X"], {**sources, **{
        p: {"imageRef": "u"} for p in ("PROP:Z", "PROP:Y", "PROP:X")}})
    assert out["ids"] == own + ["PROP:Z", "PROP:Y", "PROP:X"]  # own over the limit is kept, as today
    assert out["record"]["added"] == [] and out["record"]["dropped"] == ["CHAR:P2", "BG:L2"]


def test_a_character_extra_counts_two_and_a_prop_one():
    own = ["CHAR:P1", "CHAR:P3", "BG:L1"]  # 5
    frame = {"references": [{"assetId": "CHAR:P2", "imageRef": "a"}, {"assetId": "PROP:K", "imageRef": "b"},
                            {"assetId": "BG:L2", "imageRef": "c"}]}
    sources = {**SOURCES, "BG:L2": {"imageRef": "c"}}
    assert v.keyframe_references(frame, own, sources, limit=8)["ids"] == own + ["CHAR:P2", "PROP:K"]
    assert v.keyframe_references(frame, own, sources, limit=7)["ids"] == own + ["CHAR:P2"]
    assert v.keyframe_references(frame, own, sources, limit=6)["ids"] == own + ["PROP:K"]


def test_effects_unavailable_and_unrecorded_keyframes():
    frame = {"references": [{"assetId": "FX:a", "imageRef": "x"}, {"assetId": "CHAR:GONE", "imageRef": "y"},
                            {"assetId": "PROP:K", "imageRef": ""}, "junk", {"assetId": None}]}
    out = v.keyframe_references(frame, ["CHAR:P1"], SOURCES)
    assert out["ids"] == ["CHAR:P1"] and out["record"]["unavailable"] == ["CHAR:GONE", "PROP:K"]
    assert out["record"]["keyframeIds"] == ["CHAR:GONE", "PROP:K"]
    for frame in ({}, {"references": None}, {"references": []}, None):
        out = v.keyframe_references(frame, ["CHAR:P1", "CHAR:P1", ""], SOURCES)
        assert out["ids"] == ["CHAR:P1"] and out["images"] == {} and out["record"]["source"] == "own_only"


def test_the_shots_own_list_is_the_direction_shot_never_the_storyboard_text():
    direction = {"shots": [{"shot_id": "SH1", "asset_ids": ["CHAR:P1", "BG:L1", "CHAR:P1"]}]}
    assert v.own_reference_ids(direction, "SH1") == ["CHAR:P1", "BG:L1"]
    assert v.own_reference_ids(direction, "SH9") is None and v.own_reference_ids(None, "SH1") is None


def test_pictures_replace_only_the_keyframes_assets_and_keep_the_state_key():
    images = {"CHAR:P1": {"imageRef": "s", "stateKey": "k1"}, "BG:L1": {"imageRef": "p", "stateKey": None},
              "CHAR:NOPE": {"imageRef": "z", "stateKey": None}, "PROP:K": {"imageRef": "", "stateKey": None}}
    before = copy.deepcopy(SOURCES)
    out = v.with_keyframe_images(SOURCES, images)
    assert SOURCES == before
    assert out["CHAR:P1"] == {"name": "P1", "imageRef": "s", "stateKey": "k1"}
    assert out["BG:L1"] == {"name": "Alley", "imageRef": "p"} and "CHAR:NOPE" not in out
    assert out["PROP:K"] is SOURCES["PROP:K"] and out["CHAR:P2"] is SOURCES["CHAR:P2"]


def test_the_mismatch_measure():
    sent = [_crop("CHAR:P1", "face", "https://cdn/p1-state.png"), {"assetId": "CHAR:P2", "imageRef": "https://cdn/p2.png"},
            {"assetId": "BG:L1", "imageRef": "https://cdn/l1-plate-n.png"}]
    assert v.reference_mismatches(KEYFRAME, sent) == []
    assert v.reference_mismatches(KEYFRAME, sent[:2]) == [{"assetId": "BG:L1", "kind": "missing"}]
    wrong = [*sent[:2], {"assetId": "BG:L1", "imageRef": "https://cdn/l1.png"}]
    assert v.reference_mismatches(KEYFRAME, wrong) == [{"assetId": "BG:L1", "kind": "picture",
                                                       "keyframe": "https://cdn/l1-plate-n.png",
                                                       "clip": ["https://cdn/l1.png"]}]
    assert v.reference_mismatches(None, []) == []
    # Both ways (review M-3): with nothing drawn, every asset sent is an extra; the caller says it was not measured.
    assert v.reference_mismatches({}, sent) == [{"assetId": a, "kind": "extra"} for a in ("CHAR:P1", "CHAR:P2", "BG:L1")]
    assert v.reference_mismatches(KEYFRAME, [*sent, {"assetId": "CHAR:P9", "imageRef": "x"},
                                             {"assetId": "FX:g", "imageRef": "y"}]) == [{"assetId": "CHAR:P9",
                                                                                         "kind": "extra"}]
    assert v.reference_mismatches(KEYFRAME, [*sent, {"assetId": "CHAR:P9", "imageRef": "x"}],
                                  allowed_extra=["CHAR:P9"]) == []
    assert v.own_not_drawn(KEYFRAME, [*sent, {"assetId": "CHAR:P9", "imageRef": "x"},
                                      {"assetId": "CHAR:P9", "imageRef": "z"}, "junk"], ["CHAR:P9", "CHAR:P1"]) == [
        "CHAR:P9"]
    assert v.own_not_drawn(None, [{"assetId": "CHAR:P1"}], ["CHAR:P1"]) == ["CHAR:P1"]
    assert v.own_not_drawn(KEYFRAME, sent, []) == []


def test_the_mismatch_measure_skips_junk_and_counts_an_asset_once():
    frame = {"references": ["junk", None, {"assetId": ""}, {"imageRef": "x"},
                           _crop("CHAR:P9", "face", "s9"), _crop("CHAR:P9", "body", "s9"),
                           {"assetId": "FX:f", "imageRef": "fx"}, {"assetId": "BG:L1", "imageRef": "bg"}]}
    assert v.reference_mismatches(frame, []) == [{"assetId": "CHAR:P9", "kind": "missing"},
                                                 {"assetId": "BG:L1", "kind": "missing"}]
    sent = ["junk", {"imageRef": "bg"}, {"assetId": "", "imageRef": "bg"},
            {"assetId": "CHAR:P9", "imageRef": "s9#face", "crop": "face", "sheetImageRef": "s9"},
            {"assetId": "BG:L1", "imageRef": "bg"}]
    assert v.reference_mismatches(frame, sent) == []
    # A non-dict clip reference before a real one must not hide it, nor one with no asset ID count for it.
    assert v.reference_mismatches({"references": [{"assetId": "BG:L1", "imageRef": "bg"}]},
                                  [{"imageRef": "bg"}]) == [{"assetId": "BG:L1", "kind": "missing"}]
    # An uncropped reference is compared by its own picture even when it names a sheet.
    assert v.reference_mismatches({"references": [{"assetId": "BG:L1", "imageRef": "bg", "sheetImageRef": "z"}]},
                                  [{"assetId": "BG:L1", "imageRef": "bg"}]) == []


def test_the_switch_is_new_off_by_default_and_the_declined_one_stays_off():
    from app.config import Settings

    assert Settings.model_fields[SWITCH].default is False
    assert Settings.model_fields["rc3_frame_refs_in_clip_enabled"].default is False
    root = pathlib.Path(__file__).resolve().parents[1] / "app"
    readers = sorted(str(p.relative_to(root)) for p in root.rglob("*.py") if SWITCH in p.read_text())
    # core/rc3_env_config.py only records the value in runConfig (review M-4); it changes no request.
    assert readers == ["config.py", "core/rc3_env_config.py", "workers/handlers/rc3_clip_generation.py"]
    src = (root / "workers/handlers/rc3_clip_generation.py").read_text()
    assert "rc3_frame_refs_in_clip_enabled" not in src and "frame_reference_extras" not in src


# --- the clip job (the clip-handler fakes) ---------------------------------------------------------------------

@pytest.fixture
def env(monkeypatch):
    state = clip_tests.env.__wrapped__(monkeypatch)
    state.runs.direction["assetSources"] = copy.deepcopy(SOURCES)
    state.runs.direction["direction"] = {"shots": [{"shot_id": s, "asset_ids": ["CHAR:P1", "BG:L1"]}
                                                   for s in clip_tests.SHOTS]}
    # The old R-5 source: the storyboard text names another character. S3-409 must never read it.
    for frame in state.runs.storyboard["storyboard"]["frames"]:
        frame["asset_ids"] = ["CHAR:P1", "BG:L1", "CHAR:P3"]
    state.runs.frames[0]["references"] = copy.deepcopy(KEYFRAME["references"])

    async def run(on: bool):
        monkeypatch.setattr(handler.settings, SWITCH, on)
        clip_tests.FakeSeedance.instances = []
        await handler.process_rc3_clip("clip-SH1")
        return clip_tests.FakeSeedance.instances[-1].submits[0][0], copy.deepcopy(state.runs.clips["SH1"])

    state.run = run
    return state


def _without_volatile(clip):
    return {k: val for k, val in clip.items() if k not in ("latencyMs", "startedAt", "finishedAt", "drawnAt",
                                                           "submittedAt", "doneAt", "updatedAt")}


@pytest.mark.asyncio
async def test_off_the_request_is_byte_identical_and_nothing_new_is_written(env):
    submit_a, clip_a = await env.run(False)
    env.runs.clips["SH1"] = {"shotId": "SH1", "order": 0, "status": "queued"}
    submit_b, clip_b = await env.run(False)
    assert submit_a.model_dump() == submit_b.model_dump()
    assert submit_a.reference_image_urls == ["https://cdn/p1.png", "https://cdn/l1.png"]
    assert "keyframeRefs" not in clip_a
    assert v.reference_mismatches(env.runs.frames[0], clip_a["references"])  # the gap S3-409 closes


@pytest.mark.asyncio
async def test_on_the_clip_is_sent_the_keyframes_references_with_0_mismatches(env):
    submit, clip = await env.run(True)
    assert [r["assetId"] for r in clip["references"]] == ["CHAR:P1", "BG:L1", "CHAR:P2"]
    assert submit.reference_image_urls == ["https://cdn/p1-state.png", "https://cdn/l1-plate-n.png",
                                           "https://cdn/p2.png"]
    assert "CHAR:P3" not in [r["assetId"] for r in clip["references"]]  # never the storyboard text (R-5)
    record = clip["keyframeRefs"]
    assert record["mismatches"] == [] and record["added"] == ["CHAR:P2"] and record["ownSource"] == "direction"
    assert record["measured"] is True and record["ownNotDrawn"] == []
    assert v.reference_mismatches(env.runs.frames[0], clip["references"]) == []


@pytest.mark.asyncio
async def test_without_a_direction_shot_the_plan_ids_are_the_shots_own(env):
    env.runs.direction["direction"] = {"shots": []}
    _submit, clip = await env.run(True)
    assert clip["keyframeRefs"]["ownSource"] == "plan"
    assert [r["assetId"] for r in clip["references"]] == ["CHAR:P1", "BG:L1", "CHAR:P2"]


@pytest.mark.asyncio
async def test_with_identity_crops_the_shots_own_face_crops_are_never_dropped(env, monkeypatch):
    """Six keyframe-only characters, crops for everyone: the own character keeps face and body; extras that do not
    fit are recorded as dropped; ``fit_limit`` drops no face to make room."""
    monkeypatch.setattr(handler.settings, "rc3_identity_assets_enabled", True)
    extras = [f"CHAR:E{i}" for i in range(6)]
    for e in extras:
        env.runs.direction["assetSources"][e] = {"name": e, "imageRef": f"https://cdn/{e}.png"}
    env.runs.frames[0]["references"] = [
        _crop("CHAR:P1", "face", "https://cdn/p1.png"), _crop("CHAR:P1", "body", "https://cdn/p1.png"),
        {"assetId": "BG:L1", "role": "background", "imageRef": "https://cdn/l1.png"},
        *[{"assetId": e, "role": "sheet", "imageRef": f"https://cdn/{e}.png"} for e in extras]]

    async def crops_for(runs, job, project_id, name, image_ref, cut_now=True):
        return {"key": image_ref, "crops": {rc3_identity.FACE: f"{image_ref}#face", rc3_identity.BODY: f"{image_ref}#body"}}
    monkeypatch.setattr(handler.rc3_identity_assets, "crops_for", crops_for)

    async def records(project_id):
        return {}
    env.runs.list_identity_records = records
    _submit, clip = await env.run(True)
    refs = clip["references"]
    assert [r.get("crop") for r in refs if r["assetId"] == "CHAR:P1"] == ["face", "body"]
    assert all(e.get("reason") != "clip_limit" for e in clip["identityRefs"].values())
    record = clip["keyframeRefs"]
    assert record["added"] == extras[:2] and record["dropped"] == extras[2:]
    assert len(refs) <= v.REFERENCE_LIMIT
    assert [m["assetId"] for m in record["mismatches"]] == extras[2:]  # only the recorded drops


@pytest.mark.asyncio
async def test_on_with_room_rules_the_background_is_the_keyframes_picture_once(env, monkeypatch):
    monkeypatch.setattr(handler.settings, "rc3_room_rules_enabled", True)

    async def get_place_record(project_id, doc_id):
        return None
    env.runs.get_place_record = get_place_record
    submit, clip = await env.run(True)
    assert submit.reference_image_urls.count("https://cdn/l1-plate-n.png") == 1
    assert clip["keyframeRefs"]["mismatches"] == []


def test_keyframe_references_edges():
    frame = {"references": [
        {"assetId": "CHAR:P2", "crop": "face", "imageRef": "p2#face", "sheetImageRef": "p2-sheet", "stateKey": "s1"},
        {"assetId": "CHAR:P2", "imageRef": "other"},  # the same asset again: the first entry wins
        {"assetId": 7, "imageRef": "x"}, {"assetId": "PROP:K", "crop": "body", "imageRef": "k#body"},
    ]}
    out = v.keyframe_references(frame, ["BG:L1", None, 3, "BG:L1"], SOURCES)
    assert out["ids"] == ["BG:L1", "CHAR:P2"]
    assert out["images"] == {"CHAR:P2": {"imageRef": "p2-sheet", "stateKey": "s1"}}
    assert out["record"]["unavailable"] == ["PROP:K"]  # a crop with no sheet picture recorded
    assert out["record"]["own"] == ["BG:L1"] and out["record"]["keyframeIds"] == ["CHAR:P2", "PROP:K"]
    assert v.keyframe_references(frame, [], SOURCES, limit=1)["record"]["dropped"] == ["CHAR:P2"]
    assert v.keyframe_references(frame, [], SOURCES, limit=2)["ids"] == ["CHAR:P2"]


def test_own_reference_ids_edges():
    direction = {"shots": ["junk", {"shot_id": "SH1", "asset_ids": ["CHAR:P1", None, 5, ""]}]}
    assert v.own_reference_ids(direction, "SH1") == ["CHAR:P1"]
    assert v.own_reference_ids({"shots": [{"shot_id": "SH1"}]}, "SH1") == []
    assert v.own_reference_ids({}, "SH1") is None


def test_with_keyframe_images_without_a_state_key_keeps_the_sources_own():
    sources = {"CHAR:P1": {"name": "P1", "imageRef": "a", "stateKey": "old"}}
    out = v.with_keyframe_images(sources, {"CHAR:P1": {"imageRef": "b", "stateKey": None}})
    assert out["CHAR:P1"] == {"name": "P1", "imageRef": "b", "stateKey": "old"}
    assert v.with_keyframe_images(sources, {}) == sources



@pytest.mark.asyncio
async def test_nothing_to_compare_is_not_measured_never_0_mismatches(env):
    """Review M-3: a keyframe with no recorded references (``own_only``) is not measured."""
    env.runs.frames[0].pop("references")
    _submit, clip = await env.run(True)
    record = clip["keyframeRefs"]
    assert record["source"] == "own_only" and record["measured"] is False and record["mismatches"] is None
    assert record["ownNotDrawn"] == []


@pytest.mark.asyncio
async def test_first_frame_mode_is_not_measured(env, monkeypatch):
    monkeypatch.setattr(handler.settings, "rc3_first_frame_mode_enabled", True)
    env.runs.frames[0]["references"] = [r for r in KEYFRAME["references"] if r["assetId"] != "CHAR:P2"]
    submit, clip = await env.run(True)
    assert clip.get("frameMode") == v.FIRST_FRAME and submit.reference_image_urls == []
    assert clip["keyframeRefs"]["measured"] is False and clip["keyframeRefs"]["mismatches"] is None


@pytest.mark.asyncio
async def test_an_own_asset_the_keyframe_lacks_is_listed_not_counted(env):
    env.runs.frames[0]["references"] = [r for r in KEYFRAME["references"] if r["assetId"] != "BG:L1"]
    _submit, clip = await env.run(True)
    record = clip["keyframeRefs"]
    assert record["measured"] is True and record["mismatches"] == [] and record["ownNotDrawn"] == ["BG:L1"]


def test_own_not_drawn_skips_junk_in_the_keyframe():
    frame = {"references": ["junk", None, {"assetId": "CHAR:P1", "imageRef": "a"}]}
    assert v.own_not_drawn(frame, [{"assetId": "CHAR:P1"}, {"assetId": "BG:L1"}], ["CHAR:P1", "BG:L1"]) == ["BG:L1"]
