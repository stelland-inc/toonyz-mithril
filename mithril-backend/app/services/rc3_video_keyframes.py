"""C-08 (D9, the 06 part): the approved keyframes the video-instruction step (06) is shown.

For each planned shot with an approved keyframe (``rc3_video.approved_keyframes``), the picture the PD approved is
downloaded, scaled down once (one 06 call covers every shot, and Gemini takes inline images only up to a request size)
and attached to the 06 call in plan order, while the attachments fit ``BUDGET_BYTES``. ``rc3_video.keyframe_input``
names them in the payload.

Fail-open: a keyframe that cannot be read or scaled, or does not fit, is left out and recorded; 06 runs as before for
that shot. Nothing here changes how a clip is rendered: the keyframe stays a reference (``clip_request``), never a
bound first frame (first-frame mode, declined on 2026-11-18).
"""

from __future__ import annotations

import io
import logging
from typing import Any

from app.core import rc3_video

logger = logging.getLogger(__name__)

MAX_SIDE = 768
JPEG_QUALITY = 85
BUDGET_BYTES = 12 * 1024 * 1024  # all attachments of one 06 call together (inline images; the call's text is extra)
MIME = "image/jpeg"


def scaled(data: bytes) -> bytes:
    """The picture at most ``MAX_SIDE`` on its longer side, as a JPEG. Raises on bytes that are not an image."""
    from PIL import Image

    with Image.open(io.BytesIO(data)) as image:
        image.load()
        picture = image.convert("RGB")
    picture.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    picture.save(out, format="JPEG", quality=JPEG_QUALITY)
    return out.getvalue()


async def gather(
    plan: dict[str, Any],
    frames: list[dict[str, Any]],
    storyboard_doc: dict[str, Any],
    asset_sources: dict[str, dict[str, Any]] | None,
    *,
    download: Any,
    budget: int = BUDGET_BYTES,
    doubles_only: frozenset[str] = frozenset(),
    staged: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """``{"input", "media", "sent", "record"}``: the payload input (``keyframe_input``, or None), the ``(bytes, mime)``
    attachments in the same order, the keyframes sent with their bytes, and what to store on the plan doc."""
    wanted = rc3_video.approved_keyframes(plan, frames, storyboard_doc, asset_sources, doubles_only=doubles_only,
                                          staged=staged)
    sent: list[dict[str, Any]] = []
    media: list[tuple[bytes, str]] = []
    unavailable: list[str] = []
    over_budget: list[str] = []
    used = 0
    for keyframe in wanted:
        try:
            data = scaled(await download(keyframe["imageUrl"]))
        except Exception:
            logger.warning(f"[RC3-06-KEYFRAME] could not read the keyframe of {keyframe['shotId']}", exc_info=True)
            unavailable.append(keyframe["shotId"])
            continue
        if used + len(data) > budget:
            over_budget.append(keyframe["shotId"])
            continue
        used += len(data)
        sent.append({**keyframe, "bytes": data})
        media.append((data, MIME))
    planned = [s for job in (plan or {}).get("jobs") or [] for s in job.get("shot_ids") or []]
    have = {k["shotId"] for k in wanted}
    record = {
        "version": rc3_video.KEYFRAME_INPUT_VERSION,
        "sent": [{"shotId": k["shotId"], "image": i + 1, "imageKey": k["imageKey"]} for i, k in enumerate(sent)],
        "noApprovedKeyframe": [s for s in dict.fromkeys(planned) if s not in have],
        "unavailable": unavailable,
        "overBudget": over_budget,
        "bytes": used,
    }
    return {"input": rc3_video.keyframe_input(sent), "media": media, "sent": sent, "record": record}
