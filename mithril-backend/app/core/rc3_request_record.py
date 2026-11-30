"""The request record ``rc3.request_record.v1`` (Stream C, C-04; contract K-5; Feature 2 step 4 groundwork).

One record per distinct keyframe or clip request sent to an image or video model: which job sent it, what kind, to
which model, a digest of the exact instruction text sent, every reference image in the order sent with its role and
version, the package version, the switches the request ran with, and a ``clientId``.

- **The digest matches the sent text:** ``instruction_digest`` is the SHA-256 of the exact text the provider receives,
  UTF-8, nothing stripped. Keyframe: every text part of the Gemini request (``gemini.sent_text``: the rendered image
  prompt with the style prompt, and every header, label and closing line between the images; review M-1), with the
  frame's own ``sentPrompt`` digested apart as ``promptDigest`` and the template versions in ``templates``. Clip: the
  Seedance ``prompt``, the only text Seedance receives.
- **A reference's version** is the SHA-256 of the image bytes sent when the worker holds them (keyframes), otherwise of
  the image address sent (clips: Seedance fetches by URL). Addresses themselves are not stored: a presigned URL can carry
  a signature. **``pictureKey``** (review M-2) is comparable across kinds: the SHA-256 of the picture's address, or for a
  crop of the sheet it was cut from. ``compare`` reads it to measure S3-409 through the records.
- **One record per distinct request:** the record ID is a digest of (kind, job, model, instruction digest, reference
  versions in order), so the same request sent twice (a retry, a lip-sync re-render of the same submit) is the same
  record, and any difference in what is sent is a new one.
- **``clientId`` (P4):** server-assigned. No client records exist yet (master plan §13.1), so every record carries the
  platform's single internal client (E8b), with ``clientIdSource`` saying so. It is a label from day one, **not**
  client isolation: isolation is not claimed until the Phase 3 acceptance criteria pass (P4). Nothing a browser or a
  request payload sends can set it: ``build`` takes no client argument.
- **The package version** is the K-3 package (``rc3.step3.package.v1``) the request was built from; until K-3 exists it
  is ``None`` and ``packageSource`` says so.

Pure: no I/O. The store is ``app/services/rc3_request_record.py``. A critical module (master plan §7.2): every change
needs diff-scoped mutation coverage.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

SCHEMA = "rc3.request_record.v1"
KEYFRAME, CLIP = "keyframe", "clip"
# C-08: the video-instruction step (06), when it is shown the approved keyframes (its text: the system text, then the
# user payload, joined by ``TEXT_SEPARATOR``; its references: the keyframes attached).
VIDEO_REQUEST = "video_request"
KINDS = (KEYFRAME, CLIP, VIDEO_REQUEST)
TEXT_SEPARATOR = "\x1e"
INTERNAL_CLIENT_ID = "internal"
CLIENT_ID_SOURCE = "server_internal_default"  # E8b: one internal client until client records exist (§13.2)
NO_PACKAGE = "none_k3_not_built"
VERSION_OF_BYTES, VERSION_OF_ADDRESS = "bytes", "address"
COLLECTION = "rc3RequestRecords"
SWITCH_PREFIXES = ("rc3_", "rc4_", "image_reference_roles_enabled")
_ID_FIELDS = ("projectId", "runId", "directionId", "storyboardId", "planId", "shotId")


class RequestRecordError(ValueError):
    """A record that cannot be built: it is never written in part."""


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def instruction_digest(text: str) -> str:
    """``sha256:<hex>`` of the exact instruction text sent."""
    if not isinstance(text, str):
        raise RequestRecordError("the instruction must be the text that was sent")
    return f"sha256:{sha256_hex(text.encode('utf-8'))}"


def image_version(image: bytes | str) -> dict[str, str]:
    """The version of one reference image: of its bytes when held, else of its address."""
    if isinstance(image, (bytes, bytearray)):
        return {"version": f"sha256:{sha256_hex(bytes(image))}", "versionOf": VERSION_OF_BYTES}
    if isinstance(image, str) and image:
        return {"version": f"sha256:{sha256_hex(image.encode('utf-8'))}", "versionOf": VERSION_OF_ADDRESS}
    raise RequestRecordError("a reference image must be bytes or a non-empty address")


def reference(image: bytes | str, *, role: str, asset_id: str | None = None, crop: str | None = None,
              label: str | None = None, address: str | None = None, sheet: str | None = None,
              source_version: str | None = None) -> dict[str, Any]:
    """One reference entry: role, asset, crop, label, version and ``pictureKey``. The address or bytes are not kept.

    ``address``: where the picture was read from (a keyframe's ``imageRef``; a clip's URL when ``image`` is bytes).
    ``sheet``: for a crop, the sheet it was cut from. ``pictureKey`` is the digest of ``sheet`` for a crop that names
    one, else of ``address``, else of ``image`` when ``image`` is an address; absent when none is known.
    ``source_version`` (C-08): the version of the record the picture came from, such as an approved keyframe's
    ``imageKey``, when the bytes sent are a scaled copy of it."""
    if not isinstance(role, str) or not role:
        raise RequestRecordError("every reference needs a role")
    out: dict[str, Any] = {"role": role, "assetId": asset_id if isinstance(asset_id, str) and asset_id else None,
                           **image_version(image)}
    if crop:
        out["crop"] = str(crop)
    if label:
        out["label"] = str(label)
    if source_version:
        out["sourceVersion"] = str(source_version)
    picture = next((p for p in ((sheet if crop else None), address, image) if isinstance(p, str) and p), None)
    if picture is not None:
        out["pictureKey"] = f"sha256:{sha256_hex(picture.encode('utf-8'))}"
    return out


def switches(settings: Any) -> dict[str, Any]:
    """The render switches a request ran with: every boolean ``rc3_*`` / ``rc4_*`` setting (and the global reference
    roles gate), as the names that were on and a digest over every name and value."""
    fields = getattr(type(settings), "model_fields", None) or {}
    values = {name: getattr(settings, name) for name in sorted(fields)
              if name.startswith(SWITCH_PREFIXES) and isinstance(getattr(settings, name, None), bool)}
    blob = json.dumps(values, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {"on": sorted(n for n, v in values.items() if v), "count": len(values), "digest": f"sha256:{sha256_hex(blob)}"}


def record_id(kind: str, job_id: str, model: str, digest: str, references: list[dict[str, Any]]) -> str:
    blob = json.dumps([kind, job_id, model, digest, [r["version"] for r in references]],
                      separators=(",", ":")).encode("utf-8")
    return f"{kind}-{sha256_hex(blob)[:32]}"


def build(
    *,
    kind: str,
    job_id: str,
    model: str,
    instruction: str,
    references: list[dict[str, Any]],
    ids: dict[str, Any],
    switch_state: dict[str, Any],
    package_version: str | None = None,
    prompt: str | None = None,
    templates: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The record, or ``RequestRecordError``. ``references`` come from ``reference`` in the order they were sent.

    ``instruction`` is every text the provider receives; ``prompt`` (keyframes) the request's own prompt, which the
    frame stores as ``sentPrompt``; ``templates`` the versions of the provider-side templates that shaped the text."""
    if kind not in KINDS:
        raise RequestRecordError(f"unknown request kind {kind!r}")
    if not isinstance(job_id, str) or not job_id:
        raise RequestRecordError("a request record needs its job")
    if not isinstance(model, str) or not model:
        raise RequestRecordError("a request record needs the model it was sent to")
    if not isinstance(references, list) or not all(isinstance(r, dict) and r.get("version") and r.get("role")
                                                   for r in references):
        raise RequestRecordError("references must be entries built by reference()")
    if not isinstance(ids, dict) or not isinstance(ids.get("projectId"), str) or not ids["projectId"]:
        raise RequestRecordError("a request record needs its project")
    if package_version is not None and (not isinstance(package_version, str) or not package_version):
        raise RequestRecordError("a package version is a non-empty string or None")
    if templates is not None and not isinstance(templates, dict):
        raise RequestRecordError("templates is a dict or None")
    digest = instruction_digest(instruction)
    return {
        "schema": SCHEMA,
        "id": record_id(kind, job_id, model, digest, references),
        "kind": kind,
        "jobId": job_id,
        **{k: ids.get(k) if isinstance(ids.get(k), str) else None for k in _ID_FIELDS},
        "model": model,
        "instructionDigest": digest,
        "instructionChars": len(instruction),
        "promptDigest": instruction_digest(prompt) if prompt is not None else None,
        "templates": dict(templates) if templates is not None else None,
        "references": [dict(r) for r in references],
        "packageVersion": package_version,
        "packageSource": "k3" if package_version is not None else NO_PACKAGE,
        "switches": dict(switch_state),
        "clientId": INTERNAL_CLIENT_ID,
        "clientIdSource": CLIENT_ID_SOURCE,
    }


def matches(record: dict[str, Any], sent_text: str) -> bool:
    """Whether the record's digest is the digest of ``sent_text``."""
    return isinstance(record, dict) and record.get("instructionDigest") == instruction_digest(sent_text)


# --- S3-409 measured through the records (D3 condition 6; review M-2, M-3) ----------------------------------------------

NOT_COMPARED_ROLES = frozenset({"style_anchor", "start", "end", "text_card", "audio", "continuity", "previous_shot",
                                "next_shot", "unknown"})


def _assets(record: dict[str, Any] | None) -> dict[str, set[Any]]:
    """Asset ID -> the picture keys a record sent for it (effects and non-asset images left out)."""
    out: dict[str, set[Any]] = {}
    for r in (record or {}).get("references") or []:
        asset_id = r.get("assetId") if isinstance(r, dict) else None
        if not asset_id or str(asset_id).startswith("FX:") or r.get("role") in NOT_COMPARED_ROLES:
            continue
        out.setdefault(asset_id, set()).add(r.get("pictureKey"))
    return out


def compare(keyframe: dict[str, Any] | None, clip: dict[str, Any] | None,
            allowed_extra: list[str] | tuple[str, ...] = ()) -> dict[str, Any]:
    """The clip record's references against its keyframe record's, by asset and ``pictureKey``, both ways.

    ``{"measured": False, "mismatches": None}`` when either record is missing or the keyframe sent no asset, so
    "nothing compared" is never read as 0 mismatches. Otherwise each keyframe asset the clip lacks (``missing``) or sent
    with no common picture (``picture``; ``picture_unknown`` when the keyframe's picture has no key), and each clip
    asset the keyframe lacks (``extra``) unless it is in
    ``allowed_extra`` (the shot's own assets the keyframe was not drawn with, listed apart as ``ownNotDrawn``)."""
    kf, cl = _assets(keyframe), _assets(clip)
    if not keyframe or not clip or not kf:
        return {"measured": False, "mismatches": None, "ownNotDrawn": []}
    out: list[dict[str, Any]] = []
    for asset_id, keys in kf.items():
        if asset_id not in cl:
            out.append({"assetId": asset_id, "kind": "missing"})
        elif not keys - {None}:
            out.append({"assetId": asset_id, "kind": "picture_unknown"})  # cannot be verified, so never a pass
        elif not (keys - {None}) & cl[asset_id]:
            out.append({"assetId": asset_id, "kind": "picture"})
    allowed = set(allowed_extra or ())
    own_not_drawn = [a for a in cl if a not in kf and a in allowed]
    out.extend({"assetId": a, "kind": "extra"} for a in cl if a not in kf and a not in allowed)
    return {"measured": True, "mismatches": out, "ownNotDrawn": own_not_drawn}
