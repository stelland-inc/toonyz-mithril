"""What the RC3 final approval reads from Firestore (#1105 step 4, R3, R5).

Builds, for one cut's chain (run → direction → storyboard → plan → cut), the plain-data ``now`` that
``core.rc3_final_approval.final_approval_changes`` compares a record with, the pins a new approval would carry, and the
D8 codes (``shots_left_out``, ``clips_stale``). The readers are the ones the clip carry-over uses
(``rc3_calls.carry_clips``): ``live_asset_sources``, ``changed_sheets``, ``rc3_lipsync.read_voice_context`` and
``rc3_video.clip_is_current``, with the same inputs, so a clip is "stale" here exactly when the clip job would call it so.

The page builds its own ``now`` with ``isRc3ClipCurrent`` / ``isRc3FrameApproved`` (``finalApproval.ts`` mirrors the
rule, not these readers). A read that fails closed raises ``ApprovalRefusedError`` (``sheets_unreadable``, 503).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from app.core import (
    rc3_direction,
    rc3_final_approval,
    rc3_scene_text,
    rc3_script,
    rc3_video,
    rc3_voices,
    rc4_staging_versions,
)
from app.core import rc3_source_version as sv
from app.core.rc3_workflow import sheets_unreadable_refusal
from app.services import firestore as firestore_service
from app.services import rc3_places

logger = logging.getLogger(__name__)


@dataclass
class ChainReading:
    """Everything one read of a cut's chain produced. ``now`` and ``pins`` feed the rule; the docs feed the route's
    chain checks (spec §6 steps 5-8) so they are read once."""

    run: dict[str, Any]
    direction: dict[str, Any]
    storyboard: dict[str, Any]
    plan: dict[str, Any]
    cut: dict[str, Any] | None
    frames: dict[str, dict[str, Any]]
    clips: dict[str, dict[str, Any]]
    source: str  # sv.CURRENT / OUTDATED / UNKNOWN
    changed_sheets: list[str]
    plan_current: bool
    storyboard_approved_all: bool
    left_out: list[str] = field(default_factory=list)
    stale_shots: list[str] = field(default_factory=list)
    now: dict[str, Any] = field(default_factory=dict)
    pins: list[dict[str, str]] = field(default_factory=list)

    @property
    def codes(self) -> list[str]:
        return rc3_final_approval.approval_codes(left_out=self.left_out, stale_shots=self.stale_shots)


async def part_count(project_id: str) -> int:
    """D11: the splitter's parts when there are any, else 1 for a chapter, else 0."""
    texts = await firestore_service._rc3_split_texts(project_id)
    if texts:
        return len(texts)
    chapter = await firestore_service._rc3_chapter_text(project_id)
    return 1 if chapter else 0


def _clip_draw_keys(clip: dict[str, Any]) -> list[str]:
    keys = [h.get("videoKey") for h in clip.get("history") or [] if isinstance(h, dict)]
    keys.append(clip.get("videoKey"))
    return [k for k in keys if k]


def _approved_script(run: dict[str, Any]) -> bool:
    approval, views = run.get("approval"), run.get("views")
    return bool(approval and views and approval.get("scriptDigest") == views.get("scriptDigest"))


def _approved_direction(direction: dict[str, Any]) -> bool:
    approval = direction.get("approval")
    digest = direction.get("directionDigest")
    return bool(approval and digest and approval.get("directionDigest") == digest
                and rc4_staging_versions.approval_stands(direction))


async def source_current(project_id: str, run: dict[str, Any]) -> str:
    """``sv.CURRENT`` / ``OUTDATED`` / ``UNKNOWN`` for the run's story (the rule the script approval applies)."""
    match, _why = await firestore_service._script_source_match(project_id, run)
    return match


async def read_chain(
    runs: Any,
    project_id: str,
    *,
    run_id: str,
    direction_id: str,
    storyboard_id: str,
    plan_id: str,
    cut_id: str,
    used_draws: dict[str, str],
) -> ChainReading | None:
    """Read the chain of one cut. ``used_draws`` is ``{shotId: videoKey}`` from the cut job's ``rc3_cut_clips``.

    ``None`` when the run, direction, storyboard or plan is gone. Raises ``ApprovalRefusedError`` with
    ``sheets_unreadable`` when the sheets, voices or live sources cannot be read (fail closed, R3)."""
    run = await runs.get_run(project_id, run_id)
    direction = await runs.get_direction(project_id, run_id, direction_id)
    storyboard = await runs.get_storyboard(project_id, run_id, direction_id, storyboard_id)
    plan = await runs.get_video_plan(project_id, run_id, direction_id, storyboard_id, plan_id)
    if not (run and direction and storyboard and plan):
        return None
    cut = await runs.get_cut(project_id, run_id, direction_id, storyboard_id, plan_id, cut_id)
    frames = {f.get("shotId"): f for f in await runs.list_frames(project_id, run_id, direction_id, storyboard_id)}
    clips = {c.get("shotId"): c for c in await runs.list_clips(project_id, run_id, direction_id, storyboard_id, plan_id)}

    try:
        changed = await firestore_service.changed_sheets(runs, project_id, direction)
        sources = await firestore_service.live_asset_sources(runs, project_id, direction)
    except Exception as error:  # noqa: BLE001 - any failure to read the sheets fails the approval closed
        logger.warning(f"[RC3-FINAL] sheets of project {project_id} could not be read", exc_info=True)
        raise sheets_unreadable_refusal() from error

    from app.workers.handlers import rc3_lipsync

    genders, descriptions, picks = await rc3_lipsync.read_voice_context(project_id)

    def live_voices(clip: dict[str, Any]) -> dict[str, str]:
        return {
            speaker: rc3_voices.resolve_voice(
                speaker, picks, gender=genders.get(speaker), description=descriptions.get(speaker)
            )
            for speaker in rc3_voices.clip_speakers(clip)
        }

    scene_texts = rc3_scene_text.texts_by_shot(
        direction.get("direction") or {}, run.get("sceneText"), run.get("script"), run.get("sourceItemRefs")
    )
    script = run.get("script") or {}
    direction_body = direction.get("direction") or {}

    # #1120 D16: the gate holds a frame for background people unless its images failed on doubled items alone;
    # read as the other gate callers read it (rc3_calls.py clip carry-over), or a frame the page shows fine is held.
    doubles_only = await rc3_places.doubles_only_images(runs, project_id, frames.values())

    staged = rc4_staging_versions.staged(direction)  # stage 2F; None: nothing more is compared
    frame_now: dict[str, dict[str, Any]] = {}
    for shot, frame in frames.items():
        frame_now[shot] = {
            "imageKey": frame.get("imageKey"),
            "approved": bool(
                rc3_video.frame_approved(frame, storyboard, sources, scene_texts, doubles_only=doubles_only, staged=staged)
            ),
        }

    clip_now = {
        shot: {"drawKeys": _clip_draw_keys(clip), "drawnAt": clip.get("drawnAt")} for shot, clip in clips.items()
    }

    shot_ids = [f.get("shot_id") for f in (storyboard.get("storyboard") or {}).get("frames") or []]
    approved_all = bool(shot_ids) and all(frame_now.get(s, {}).get("approved") for s in shot_ids)

    stale: list[str] = []
    for shot in used_draws:
        clip, frame = clips.get(shot), frames.get(shot)
        if clip is None or frame is None:
            continue  # a gone doc shows as a `shot` / `frame` change, not as a stale clip
        if not rc3_video.clip_is_current(
            clip, frame, storyboard, plan, sources, direction_body, script,
            voices=live_voices(clip), picks=picks, scene_texts=scene_texts, doubles_only=doubles_only,
            clips=list(clips.values()), staged=staged,
        ) or rc4_staging_versions.draw_stale({**clip, "shotId": shot}, used_draws[shot], staged):  # the take the cut uses
            stale.append(shot)

    match = await source_current(project_id, run)
    now = {
        "cut": {
            "exists": cut is not None,
            "status": (cut or {}).get("status"),
            "videoKey": (cut or {}).get("videoKey"),
        },
        "sourceCurrent": match != sv.OUTDATED,
        "script": {"digest": (run.get("views") or {}).get("scriptDigest"), "approved": _approved_script(run)},
        "direction": {
            "digest": direction.get("directionDigest"),
            "approved": _approved_direction(direction),
            "current": bool(rc3_script.direction_is_current(run, direction)) and not changed,
        },
        "storyboard": {
            "digest": storyboard.get("storyboardDigest"),
            "current": bool(rc3_direction.storyboard_is_current(direction, storyboard)),
        },
        "frames": frame_now,
        "clips": clip_now,
    }
    pins = rc3_final_approval.pins_of(
        script=now["script"]["digest"] or "",
        direction=now["direction"]["digest"] or "",
        storyboard=now["storyboard"]["digest"] or "",
        frames={s: (frame_now.get(s) or {}).get("imageKey") or "" for s in used_draws},
        draws=dict(used_draws),
        script_id=run_id,
        direction_id=direction_id,
        storyboard_id=storyboard_id,
    )
    return ChainReading(
        run=run, direction=direction, storyboard=storyboard, plan=plan, cut=cut, frames=frames, clips=clips,
        source=match, changed_sheets=list(changed), plan_current=bool(rc3_video.plan_is_current(plan, storyboard)),
        storyboard_approved_all=approved_all, left_out=list((cut or {}).get("leftOut") or []), stale_shots=stale,
        now=now, pins=pins,
    )
