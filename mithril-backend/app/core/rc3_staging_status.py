"""R0.2 of the room audit (owner 2026-11-19, decision D1): a direction edited after its shots were staged.

Staging records the direction digest it was made for (``sceneGraphDigest``). A PD edit gives the direction a new
``directionDigest`` and leaves the staging as it was, so every staging reader returned nothing and frames and clips
lost their STAGING block silently. This module tells that apart from the two digests alone, never from the scene-graph
state itself (it reads no graph), so the API can use it without becoming a state reader:

- ``staging_stale``: the direction was staged, for another digest;
- ``staging_stale_record``: the ``stagingStale`` record an edit writes;
- ``staging_overridden``: the shot list was approved as it is now with STAGING_STALE overridden, with a reason.

Pure: no Firestore, no settings.
"""

from __future__ import annotations

from typing import Any

STAGING_STALE = "STAGING_STALE"
STAGING_STALE_MESSAGE = (
    "The shots were edited after they were planned, so this frame would be drawn without its planned positions. "
    "Plan the shots again, or approve the shot list with a reason first."
)


def staging_stale(direction_doc: dict[str, Any] | None) -> bool:
    """The direction was staged, and for another version of its shots."""
    doc = direction_doc or {}
    return bool(doc.get("sceneGraphDigest")) and doc.get("sceneGraphDigest") != doc.get("directionDigest")


def staging_stale_record(direction_doc: dict[str, Any] | None, new_digest: str | None,
                         at: str | None = None) -> dict[str, Any] | None:
    """``stagingStale`` for a direction about to get ``new_digest``: ``{since, expectedDigest, actualDigest}`` when it
    was staged for another digest, else None (never staged, or an edit or reset back to the staged shots)."""
    doc = direction_doc or {}
    staged = doc.get("sceneGraphDigest")
    if not staged or staged == new_digest:
        return None
    return {"since": at, "expectedDigest": new_digest, "actualDigest": staged}


def staging_overridden(direction_doc: dict[str, Any] | None) -> bool:
    """The shot list was approved with STAGING_STALE overridden, with a reason, as it is now (D1)."""
    doc = direction_doc or {}
    approval = doc.get("approval") or {}
    override = approval.get("override") or {}
    return (approval.get("directionDigest") == doc.get("directionDigest") and bool(override.get("reason"))
            and STAGING_STALE in (override.get("codes") or []))
