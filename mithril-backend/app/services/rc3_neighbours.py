"""Owner decisions R-1 and R-2 (2026-11-18): what a redrawn keyframe is sent about the shots next to it, and which
shots the PD may not redraw while a neighbour is being drawn. Both are behind ``rc3_neighbour_redraw_enabled``.

R-2, the neighbours of a redraw (``gather``). A keyframe the PD redraws gets, for continuity only:
- *before*: the end of the previous shot's current clip (the clip's stored ``lastFrameUrl``, else its last frame read
  with ffmpeg), or else the previous shot's frame;
- *after*: the next shot's frame (where the next clip starts);
- a short text of what happens just before and just after this shot.

Neighbours are the shots next to this one in its scene, in direction order (``rc3_storyboard.scene_neighbours``). A
neighbour frame counts only when it is ``usable``: done, drawn from its current text, and approved or not failed by a
hard check. A clip counts only while it is done and current (``rc3_video.clip_is_current``) on the newest video plan
that still fits the storyboard. Everything fails open: a neighbour that cannot be read is left out, and the frame is
drawn without it. At most ``room`` images are added, so the request never exceeds the provider's reference limit.

The neighbour lock (``busy_neighbours``): while a frame is ``busy`` (drawing, or queued for a job, the rule the page
uses too), the PD cannot redraw the frames next to it in its scene, so a redraw never takes a neighbour that is about
to change.
"""

from __future__ import annotations

import asyncio
import logging
import os
import tempfile
from collections.abc import Awaitable, Callable
from typing import Any

from app.core import rc3_storyboard, rc3_video, rc4_object_look, rc4_staging_versions
from app.services import rc3_places

logger = logging.getLogger(__name__)

BEFORE_CLIP, BEFORE_FRAME = "clip_last_frame", "frame"
LABEL_CLIP_END = "the end of the previous shot's clip"
LABEL_PREVIOUS = "the previous shot"
LABEL_NEXT = "the next shot"
ROLE_BEFORE, ROLE_AFTER = "continuity", "next_shot"
LABEL_SAME_PEOPLE = ("these same people a moment ago: their clothes, and which shoulder or side a bag or strap is on, stay as here; "
                     "what they hold and do comes from the text")
LABEL_SAME_VIEW = f"{LABEL_SAME_PEOPLE}. The film comes back to this view: what stands behind them stays as here too"
LABEL_MOVED = f"{LABEL_SAME_PEOPLE}. They stand somewhere else now: take nothing of the place behind them, nor where they stand, from it"
TEXT_MAX = 400
FFMPEG_TIMEOUT_SEC = 60
TEXT_HEAD = "NEIGHBOURS (continuity only; this shot's own framing, poses and action come from the text above):"

Download = Callable[[str], Awaitable[bytes]]


def busy(frame: dict[str, Any] | None) -> bool:
    """A frame being drawn: ``drawing``, or ``queued`` for a job (the page's own rule)."""
    frame = frame or {}
    status = frame.get("status")
    return status == "drawing" or (status == "queued" and bool(frame.get("jobId")))


def neighbours(direction_doc: dict[str, Any] | None, shot_id: str) -> tuple[str | None, str | None]:
    """The previous and next shot of ``shot_id`` in its scene."""
    return rc3_storyboard.scene_neighbours((direction_doc or {}).get("direction"), shot_id)


def usable(frame: dict[str, Any] | None, shot_id: str, storyboard_doc: dict[str, Any],
           staged: dict[str, Any] | None = None) -> bool:
    """A neighbour frame worth sending: done, drawn from its current text (and, with ``staged``, its current positions:
    ``rc4_staging_versions``), and approved or not failed hard."""
    frame = {**(frame or {}), "shotId": shot_id}
    if not frame.get("imageUrl") or not rc3_video.frame_image_current(frame, storyboard_doc, staged=staged):
        return False
    approval = frame.get("approval") or {}
    if approval and approval.get("imageKey") == frame.get("imageKey"):
        return True
    return (frame.get("visualQa") or {}).get("level") != "hard"


def _clip(text: str) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= TEXT_MAX else text[: TEXT_MAX - 1].rstrip() + "…"


def neighbour_text(storyboard_doc: dict[str, Any], before_id: str | None, after_id: str | None) -> str | None:
    """What happens just before and just after this shot, from the storyboard text; None when neither is known."""
    frames = {f.get("shot_id"): f for f in (storyboard_doc.get("storyboard") or {}).get("frames") or [] if isinstance(f, dict)}
    lines: list[str] = []
    before = frames.get(before_id) if before_id else None
    after = frames.get(after_id) if after_id else None
    if before:
        text = _clip(" ".join(str(x) for x in (before.get("start_state"), before.get("visual_instruction")) if x))
        if text:
            lines.append(f"- Just before this shot: {text}")
    if after:
        text = _clip(str(after.get("start_state") or after.get("visual_instruction") or ""))
        if text:
            lines.append(f"- Just after this shot: {text}")
    return "\n".join([TEXT_HEAD, *lines]) if lines else None


def _when(plan: dict[str, Any]) -> float:
    created = plan.get("createdAt")
    return created.timestamp() if hasattr(created, "timestamp") else 0.0


async def current_clip(
    runs: Any, ids: tuple[str, str, str, str], storyboard_doc: dict[str, Any], shot_id: str, frame: dict[str, Any],
    staged: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """The shot's clip on the newest plan that still fits the storyboard, when it is done and current; else None."""
    plans = [p for p in await runs.list_video_plans(*ids) if rc3_video.plan_is_current(p, storyboard_doc)]
    if not plans:
        return None
    plan = max(plans, key=_when)
    clip = await runs.get_clip(*ids, plan["id"], shot_id)
    if not clip or clip.get("status") != "done":
        return None
    doubles_only = await rc3_places.doubles_only_images(runs, ids[0], [frame])
    if rc3_video.clip_is_current(clip, {**frame, "shotId": shot_id}, storyboard_doc, plan,
                                 doubles_only=doubles_only, staged=staged):
        return clip
    return None


async def ffmpeg_last_frame(video: bytes) -> bytes | None:
    """The clip's last frame as PNG, read with ffmpeg (no provider call); None when ffmpeg gives nothing."""
    with tempfile.TemporaryDirectory() as tmp:
        source, out = os.path.join(tmp, "clip.mp4"), os.path.join(tmp, "last.png")
        with open(source, "wb") as handle:
            handle.write(video)
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-sseof", "-0.2", "-i", source, "-frames:v", "1", "-y", out,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            await asyncio.wait_for(proc.wait(), timeout=FFMPEG_TIMEOUT_SEC)
        except TimeoutError:
            proc.kill()
            raise
        if proc.returncode != 0 or not os.path.exists(out):
            return None
        with open(out, "rb") as handle:
            return handle.read() or None


async def clip_last_frame(clip: dict[str, Any], download: Download) -> bytes | None:
    """The clip's stored last frame, else one read from the clip itself."""
    if clip.get("lastFrameUrl"):
        return await download(clip["lastFrameUrl"])
    if clip.get("videoUrl"):
        return await ffmpeg_last_frame(await download(clip["videoUrl"]))
    return None


async def gather(
    runs: Any,
    ids: tuple[str, str, str, str],
    direction_doc: dict[str, Any],
    storyboard_doc: dict[str, Any],
    shot_id: str,
    *,
    download: Download,
    room: int,
    accept: Callable[[dict[str, Any], str], bool] | None = None,
    accept_clip: Callable[[dict[str, Any], str], bool] | None = None,
) -> dict[str, Any]:
    """The neighbours of a redrawn keyframe: ``{images, labels, roles, text, record}``; never raises. Fact authority:
    with ``accept`` (``accept_clip``), a neighbour frame (the previous shot's clip) counts only when it also passes it,
    called with the doc and its shot ID; None (the default) changes nothing."""
    before_id, after_id = neighbours(direction_doc, shot_id)
    # Stage 2F: a picture or clip of other positions than its shot has now is no neighbour. None: nothing more is compared.
    record = rc4_staging_versions.staged(direction_doc)
    staged = {"staged": record} if record is not None else {}
    out: dict[str, Any] = {"images": [], "labels": [], "roles": [], "text": None,
                           "record": {"before": None, "after": None}}
    try:
        out["text"] = neighbour_text(storyboard_doc, before_id, after_id)
    except Exception:
        logger.warning(f"[RC3-NEIGHBOURS] no neighbour text for {shot_id}", exc_info=True)
    if before_id and room > len(out["images"]):
        try:
            frame = await runs.get_frame(*ids, before_id) or {}
            if usable(frame, before_id, storyboard_doc, **staged) and (accept is None or accept(frame, before_id)):
                image, source, label = None, BEFORE_FRAME, LABEL_PREVIOUS
                try:
                    clip = await current_clip(runs, ids, storyboard_doc, before_id, frame, **staged)
                    if clip is not None and (accept_clip is None or accept_clip(clip, before_id)):
                        image = await clip_last_frame(clip, download)
                        if image is not None:
                            source, label = BEFORE_CLIP, LABEL_CLIP_END
                except Exception:
                    logger.warning(f"[RC3-NEIGHBOURS] no clip end for {before_id}; using its frame", exc_info=True)
                    image = None
                if image is None:
                    image = await download(frame["imageUrl"])
                out["images"].append(image)
                out["labels"].append(label)
                out["roles"].append(ROLE_BEFORE)
                out["record"]["before"] = {"shotId": before_id, "source": source, "imageKey": frame.get("imageKey")}
        except Exception:
            logger.warning(f"[RC3-NEIGHBOURS] previous shot {before_id} left out", exc_info=True)
    if after_id and room > len(out["images"]):
        try:
            frame = await runs.get_frame(*ids, after_id) or {}
            if usable(frame, after_id, storyboard_doc, **staged) and (accept is None or accept(frame, after_id)):
                out["images"].append(await download(frame["imageUrl"]))
                out["labels"].append(LABEL_NEXT)
                out["roles"].append(ROLE_AFTER)
                out["record"]["after"] = {"shotId": after_id, "imageKey": frame.get("imageKey")}
        except Exception:
            logger.warning(f"[RC3-NEIGHBOURS] next shot {after_id} left out", exc_info=True)
    return out


async def same_view(
    runs: Any, ids: tuple[str, str, str, str], storyboard_doc: dict[str, Any], earlier: str | None, *,
    download: Download, behind: bool, accept: Callable[[dict[str, Any], str], bool] | None = None, moved: bool = False,
    staged: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Step 6 story audit (2026-12-19, ``rc4_clip_joins_enabled``): the picture of the shot this one comes back to
    (``rc3_world_model.comes_back_to``): ``{image, label, role, record}``, or None. The shot between showed something else,
    so nothing said how these people were last drawn, and a bag changed shoulders. ``behind``: the camera looks the same way
    as then, so what stands behind them stays too. ``moved``: one of them is in another room since. Never raises."""
    if not earlier:
        return None
    try:
        frame = await runs.get_frame(*ids, earlier) or {}
        if (frame.get("status") != "done" or not usable(frame, earlier, storyboard_doc, staged)
                or (accept is not None and not accept(frame, earlier))):
            return None
        return {"image": await download(frame["imageUrl"]), "label": LABEL_MOVED if moved else LABEL_SAME_VIEW if behind else LABEL_SAME_PEOPLE,
                "role": ROLE_BEFORE, "record": {"shotId": earlier, "imageKey": frame.get("imageKey"), "behind": behind}}
    except Exception:
        logger.warning(f"[RC3-NEIGHBOURS] the earlier view {earlier} left out", exc_info=True)
        return None


async def look_of(
    runs: Any, ids: tuple[str, str, str, str], direction_doc: dict[str, Any], storyboard_doc: dict[str, Any], shot_id: str,
    prop_id: str, *, skip: set[str] | None = None, accept: Callable[[dict[str, Any], str], bool] | None = None,
) -> dict[str, Any] | None:
    """Step 6 story audit (2026-12-19): the first picture of the film that shows a thing Step 3 made no picture of:
    ``{shotId, imageKey, imageUrl}``, or None. When that picture is one of ``skip`` (sent already), None. Never raises."""
    try:
        for other in rc4_object_look.shown_in(direction_doc, shot_id, prop_id):
            frame = await runs.get_frame(*ids, other) or {}
            if (frame.get("status") == "done" and usable(frame, other, storyboard_doc, rc4_staging_versions.staged(direction_doc))
                    and (accept is None or accept(frame, other))):
                return None if other in (skip or set()) else {
                    "shotId": other, "imageKey": frame.get("imageKey"), "imageUrl": frame["imageUrl"]}
    except Exception:
        logger.warning(f"[RC3-NEIGHBOURS] the look of {prop_id} left out", exc_info=True)
    return None


async def busy_neighbours(
    runs: Any, ids: tuple[str, str, str, str], direction_doc: dict[str, Any], shot_id: str,
    *, live: Callable[[str], Awaitable[bool]],
) -> list[str]:
    """The neighbours of ``shot_id`` in its scene that are being drawn (the neighbour lock). ``live``: whether a frame's
    job is still at work; a lost one is drawing nothing."""
    out: list[str] = []
    for neighbour in neighbours(direction_doc, shot_id):
        frame = await runs.get_frame(*ids, neighbour) if neighbour else None
        if busy(frame) and (not frame.get("jobId") or await live(frame["jobId"])):
            out.append(neighbour)
    return out
