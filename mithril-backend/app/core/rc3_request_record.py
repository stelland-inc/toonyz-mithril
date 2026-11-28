"""The request record ``rc3.request_record.v1`` (Stream C, C-04; contract K-5; Feature 2 step 4 groundwork).

One record per distinct keyframe or clip request sent to an image or video model: which job sent it, what kind, to
which model, a digest of the exact instruction text sent, every reference image in the order sent with its role and
version, the package version, the switches the request ran with, and a ``clientId``.

- **The digest matches the sent text:** ``instruction_digest`` is the SHA-256 of the exact text given to the provider
  (the keyframe's ``sentPrompt``, the clip's Seedance ``prompt``), UTF-8, nothing stripped.
- **A reference's version** is the SHA-256 of the image bytes sent when the worker holds them (keyframes), otherwise of
  the image address sent (clips: Seedance fetches by URL). Addresses themselves are not stored: a presigned URL can carry
  a signature.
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
KINDS = (KEYFRAME, CLIP)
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
              label: str | None = None) -> dict[str, Any]:
    """One reference entry: role, asset, crop, label and version. The address or bytes are not kept."""
    if not isinstance(role, str) or not role:
        raise RequestRecordError("every reference needs a role")
    out: dict[str, Any] = {"role": role, "assetId": asset_id if isinstance(asset_id, str) and asset_id else None,
                           **image_version(image)}
    if crop:
        out["crop"] = str(crop)
    if label:
        out["label"] = str(label)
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
) -> dict[str, Any]:
    """The record, or ``RequestRecordError``. ``references`` come from ``reference`` in the order they were sent."""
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
