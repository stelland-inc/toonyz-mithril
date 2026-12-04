"""C-04: the request record core (``app/core/rc3_request_record.py``, ``rc3.request_record.v1``). Pure; offline, $0."""

from __future__ import annotations

import hashlib
import json

import pytest

from app.core import rc3_request_record as rr

IDS = {"projectId": "p1", "runId": "r1", "directionId": "d1", "storyboardId": "s1", "planId": None, "shotId": "SH1"}


def _h(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _refs():
    return [rr.reference(b"\x89PNG-a", role="sheet", asset_id="CHAR:P1", crop="face", label="Mira's face"),
            rr.reference("https://cdn/bg.png", role="background", asset_id="BG:L1")]


def _build(**kw):
    base = dict(kind=rr.KEYFRAME, job_id="job-1", model="gemini-3-pro-image", instruction="Draw it.\n\nSTAGING",
                references=_refs(), ids=IDS, switch_state={"on": ["rc4_x"], "count": 2, "digest": "sha256:0"})
    return rr.build(**{**base, **kw})


def test_constants():
    assert rr.SCHEMA == "rc3.request_record.v1" and rr.KINDS == ("keyframe", "clip", "video_request")
    assert (rr.KEYFRAME, rr.CLIP, rr.VIDEO_REQUEST) == ("keyframe", "clip", "video_request")
    assert rr.TEXT_SEPARATOR == "\x1e"
    assert rr.INTERNAL_CLIENT_ID == "internal" and rr.CLIENT_ID_SOURCE == "server_internal_default"
    assert rr.COLLECTION == "rc3RequestRecords" and rr.NO_PACKAGE == "none_k3_not_built"
    assert (rr.VERSION_OF_BYTES, rr.VERSION_OF_ADDRESS) == ("bytes", "address")


def test_the_digest_is_sha256_of_the_exact_utf8_text():
    for text in ("", "Draw it.", " lead and trail \n", "나린이 웃는다", "a\r\nb"):
        assert rr.instruction_digest(text) == _h(text.encode("utf-8"))
    assert rr.instruction_digest("a") != rr.instruction_digest("a ")
    for bad in (None, b"bytes", 3):
        with pytest.raises(rr.RequestRecordError):
            rr.instruction_digest(bad)


def test_image_versions_of_bytes_and_of_addresses():
    assert rr.image_version(b"abc") == {"version": _h(b"abc"), "versionOf": "bytes"}
    assert rr.image_version(bytearray(b"abc")) == {"version": _h(b"abc"), "versionOf": "bytes"}
    assert rr.image_version("https://x/y.png") == {"version": _h(b"https://x/y.png"), "versionOf": "address"}
    assert rr.image_version(b"") == {"version": _h(b""), "versionOf": "bytes"}
    for bad in ("", None, 5):
        with pytest.raises(rr.RequestRecordError):
            rr.image_version(bad)


def test_a_reference_keeps_role_asset_crop_label_and_never_the_address():
    a, b = _refs()
    assert a == {"role": "sheet", "assetId": "CHAR:P1", "version": _h(b"\x89PNG-a"), "versionOf": "bytes",
                 "crop": "face", "label": "Mira's face"}  # bytes with no address: no picture key
    assert b == {"role": "background", "assetId": "BG:L1", "version": _h(b"https://cdn/bg.png"), "versionOf": "address",
                 "pictureKey": _h(b"https://cdn/bg.png")}
    assert "https://cdn/bg.png" not in json.dumps(b)
    assert rr.reference("u", role="start") == {"role": "start", "assetId": None, **rr.image_version("u"),
                                               "pictureKey": _h(b"u")}
    assert rr.reference("u", role="start", asset_id="")["assetId"] is None
    assert rr.reference(b"b", role="keyframe", source_version="k1")["sourceVersion"] == "k1"
    assert "sourceVersion" not in rr.reference(b"b", role="keyframe", source_version="")
    assert rr.reference(b"b", role="keyframe", source_version=7)["sourceVersion"] == "7"
    assert rr.reference("u", role="start", asset_id=7)["assetId"] is None
    for bad in ("", None):
        with pytest.raises(rr.RequestRecordError):
            rr.reference("u", role=bad)


def test_a_record_has_every_field():
    rec = _build()
    refs = _refs()
    digest = _h(b"Draw it.\n\nSTAGING")
    blob = json.dumps(["keyframe", "job-1", "gemini-3-pro-image", digest, [r["version"] for r in refs]],
                      separators=(",", ":")).encode()
    assert rec == {
        "schema": "rc3.request_record.v1", "id": "keyframe-" + hashlib.sha256(blob).hexdigest()[:32],
        "kind": "keyframe", "jobId": "job-1",
        "projectId": "p1", "runId": "r1", "directionId": "d1", "storyboardId": "s1", "planId": None, "shotId": "SH1",
        "model": "gemini-3-pro-image", "instructionDigest": digest, "instructionChars": len("Draw it.\n\nSTAGING"),
        "promptDigest": None, "templates": None,
        "references": refs, "packageVersion": None, "packageSource": "none_k3_not_built",
        "switches": {"on": ["rc4_x"], "count": 2, "digest": "sha256:0"},
        "clientId": "internal", "clientIdSource": "server_internal_default",
    }
    assert rr.matches(rec, "Draw it.\n\nSTAGING") and not rr.matches(rec, "Draw it.\n\nSTAGING ")
    assert not rr.matches(None, "x") and not rr.matches({}, "x")


def test_a_package_version_is_kept_with_its_source():
    rec = _build(package_version="rc3.step3.package.v1:abc")
    assert (rec["packageVersion"], rec["packageSource"]) == ("rc3.step3.package.v1:abc", "k3")
    for bad in ("", 3):
        with pytest.raises(rr.RequestRecordError):
            _build(package_version=bad)


def test_the_id_changes_with_anything_sent_and_not_otherwise():
    base = _build()["id"]
    assert _build()["id"] == base
    assert _build(ids={**IDS, "runId": "other"})["id"] == base  # where it is stored, not what was sent
    assert _build(switch_state={})["id"] == base
    for change in (dict(kind=rr.CLIP), dict(job_id="job-2"), dict(model="m2"), dict(instruction="x"),
                   dict(references=_refs()[:1]), dict(references=list(reversed(_refs())))):
        rec = _build(**change)
        assert rec["id"] != base, change
    assert _build(kind=rr.CLIP)["id"].startswith("clip-")


def test_ids_that_are_not_strings_are_none_and_extra_ids_are_ignored():
    rec = _build(ids={"projectId": "p1", "runId": 5, "shotId": "SH1", "other": "x"})
    assert (rec["runId"], rec["shotId"], rec["planId"]) == (None, "SH1", None) and "other" not in rec


@pytest.mark.parametrize("change", [
    dict(kind="sheet"), dict(kind=None), dict(job_id=""), dict(job_id=None), dict(model=""), dict(model=None),
    dict(instruction=None), dict(references=None), dict(references=[{"role": "sheet"}]),
    dict(references=[{"version": "v"}]), dict(references=["x"]), dict(ids={}), dict(ids={"projectId": ""}),
    dict(ids=None), dict(ids={"projectId": 3}),
])
def test_an_incomplete_record_is_refused(change):
    with pytest.raises(rr.RequestRecordError):
        _build(**change)


def test_the_record_copies_what_it_is_given():
    refs, state = _refs(), {"on": [], "count": 0, "digest": "d"}
    rec = _build(references=refs, switch_state=state)
    rec["references"][0]["role"] = "changed"
    rec["switches"]["count"] = 9
    assert refs[0]["role"] == "sheet" and state["count"] == 0


def test_switches_lists_the_render_switches_that_are_on():
    from pydantic import BaseModel

    class S(BaseModel):
        rc3_a_enabled: bool = True
        rc3_b_enabled: bool = False
        rc4_c_enabled: bool = True
        image_reference_roles_enabled: bool = True
        rc3_model: str = "m"
        other_enabled: bool = True

    out = rr.switches(S())
    values = {"image_reference_roles_enabled": True, "rc3_a_enabled": True, "rc3_b_enabled": False,
              "rc4_c_enabled": True}
    blob = json.dumps(values, sort_keys=True, separators=(",", ":")).encode()
    assert out == {"on": ["image_reference_roles_enabled", "rc3_a_enabled", "rc4_c_enabled"], "count": 4,
                   "digest": _h(blob)}
    assert rr.switches(S(rc3_b_enabled=True))["digest"] != out["digest"]
    assert rr.switches(object()) == {"on": [], "count": 0, "digest": _h(b"{}")}


def test_switches_of_the_real_settings_include_the_stream_c_ones():
    from app.config import Settings

    s = Settings()
    out = rr.switches(s)
    expected = [n for n in Settings.model_fields if n.startswith(("rc3_", "rc4_", "image_reference_roles_enabled"))
                and isinstance(getattr(s, n), bool)]
    assert out["count"] == len(expected) > 50
    assert out["on"] == sorted(n for n in expected if getattr(s, n))
    for name in ("rc4_hidden_face_rules_enabled", "rc4_rc3_reference_roles_enabled", "rc4_clip_keyframe_refs_enabled",
                 "rc4_request_record_enabled"):
        assert name in expected



def test_picture_keys_compare_across_kinds():
    sheet, crop_url = "https://cdn/p1.png", "https://cdn/p1.png#face"
    kf = rr.reference(b"bytes", role="sheet", asset_id="CHAR:P1", crop="face", address=crop_url, sheet=sheet)
    clip = rr.reference(crop_url, role="sheet", asset_id="CHAR:P1", crop="face", sheet=sheet)
    assert kf["pictureKey"] == clip["pictureKey"] == _h(sheet.encode()) and kf["version"] != clip["version"]
    whole = rr.reference(b"bytes", role="background", asset_id="BG:L1", address="https://cdn/bg.png")
    assert whole["pictureKey"] == rr.reference("https://cdn/bg.png", role="background")["pictureKey"]
    assert rr.reference(b"b", role="sheet", crop="face", address="a")["pictureKey"] == _h(b"a")  # crop, no sheet
    assert rr.reference(b"b", role="sheet", sheet="s", address="a")["pictureKey"] == _h(b"a")  # sheet only for crops
    assert "pictureKey" not in rr.reference(b"b", role="sheet", address="")


def test_prompt_digest_and_templates_are_kept():
    rec = _build(prompt="Draw it.", templates={"imagePrompt": "image_generation:v1", "referenceHeader": "roles"})
    assert rec["promptDigest"] == _h(b"Draw it.") and rec["templates"] == {
        "imagePrompt": "image_generation:v1", "referenceHeader": "roles"}
    assert rec["id"] == _build()["id"]  # the ID follows what is sent: the instruction already holds it
    with pytest.raises(rr.RequestRecordError):
        _build(templates=["x"])
    t = {"a": 1}
    _build(templates=t)["templates"]["a"] = 2
    assert t == {"a": 1}


def _rec(*refs):
    return {"references": list(refs)}


def _r(asset, key, role="sheet"):
    return {"assetId": asset, "pictureKey": key, "role": role}


def test_compare_both_ways_and_never_a_pass_when_nothing_was_compared():
    kf = _rec(_r("CHAR:P1", "k1"), _r("BG:L1", "b1", "background"), _r(None, "s", "style_anchor"),
              _r("FX:f", "fx"), _r("CHAR:P1", "k1"))
    same = _rec(_r(None, "f", "start"), _r("CHAR:P1", "k1"), _r("BG:L1", "b1", "background"), _r("FX:f", "zz"))
    assert rr.compare(kf, same) == {"measured": True, "mismatches": [], "ownNotDrawn": []}
    diff = _rec(_r("CHAR:P1", "other"), _r("CHAR:P2", "p2"), _r("CHAR:P3", "p3"), _r("X:t", "t", "text_card"))
    assert rr.compare(kf, diff, allowed_extra=["CHAR:P3"]) == {"measured": True, "mismatches": [
        {"assetId": "CHAR:P1", "kind": "picture"}, {"assetId": "BG:L1", "kind": "missing"},
        {"assetId": "CHAR:P2", "kind": "extra"}], "ownNotDrawn": ["CHAR:P3"]}
    assert rr.compare(kf, diff)["mismatches"][-1] == {"assetId": "CHAR:P3", "kind": "extra"}
    unknown = _rec(_r("CHAR:P1", None))
    assert rr.compare(unknown, _rec(_r("CHAR:P1", None)))["mismatches"] == [
        {"assetId": "CHAR:P1", "kind": "picture_unknown"}]
    assert rr.compare(_rec(_r("CHAR:P1", None), _r("CHAR:P1", "k")), _rec(_r("CHAR:P1", "k")))["mismatches"] == []
    for a, b in ((None, same), (kf, None), ({}, same), (_rec(_r(None, "s", "style_anchor")), same),
                 (_rec("junk", {"assetId": ""}), same)):
        assert rr.compare(a, b) == {"measured": False, "mismatches": None, "ownNotDrawn": []}
    assert rr.compare(kf, {"references": None})["mismatches"] == [{"assetId": "CHAR:P1", "kind": "missing"},
                                                                   {"assetId": "BG:L1", "kind": "missing"}]
    assert rr.NOT_COMPARED_ROLES == {"style_anchor", "start", "end", "text_card", "audio", "continuity",
                                     "previous_shot", "next_shot", "unknown"}


def test_compare_ignores_an_unknown_key_beside_a_known_one():
    """A keyframe asset with one known and one unknown picture key matches only on the known key."""
    kf = _rec(_r("CHAR:P1", None), _r("CHAR:P1", "k"))
    assert rr.compare(kf, _rec(_r("CHAR:P1", None)))["mismatches"] == [{"assetId": "CHAR:P1", "kind": "picture"}]
    assert rr.compare(kf, _rec(_r("CHAR:P1", "k")))["mismatches"] == []
