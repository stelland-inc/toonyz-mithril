#!/usr/bin/env python
"""
Voice RC3 clips that were rendered silent (#1030 D12, plan step 7).

A clip made before RC3 dialogue was on has no ``lipsyncStatus`` and ships without its lines.
This script lays every spoken line of the shot over the stored video with the #1030 D6 mux
(v2 lines in their speakers' voices, the narrator for unknown, 0.3 s apart, sped up by at most
1.15x). No Seedance call: ElevenLabs TTS only (cached lines cost nothing).

The voiced video becomes a new draw: the silent draw goes to the clip's ``history`` (restorable,
its cost kept), the new one is ``videoKey`` with ``chosenVideoKey: null`` (the page uses the
latest draw again) and ``costUsd: 0``. A shot whose lines need more than 1.15x is listed as
"needs redraw" and skipped.

Dry run by default: lists what it would voice, no TTS, no writes. ``--apply`` writes.

Usage:
    python scripts/rc3_voice_old_clips.py --env-file <env> [--project <projectId>]
    python scripts/rc3_voice_old_clips.py --env-file <env> --project <projectId> --apply
"""

from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import sys
import tempfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

# The reason a voiced-later clip shows (frontend label `rc3_video_lipsync_reason_old_clip`).
REASON_OLD_CLIP = "old_clip"


@dataclass
class Candidate:
    """One silent dialogue clip of one plan."""

    plan_path: str
    shot_id: str
    clip: dict[str, Any]
    found: dict[str, Any]  # rc3_dialogue.shot_lines result


@dataclass
class Report:
    voiced: list[str] = field(default_factory=list)
    needs_redraw: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


def candidates(
    plan_path: str,
    plan_doc: dict[str, Any],
    clips: dict[str, dict[str, Any]],
    direction: dict[str, Any],
    script: dict[str, Any],
) -> list[Candidate]:
    """Done clips with a video, no ``lipsyncStatus`` and a spoken line in their shot."""
    from app.core import rc3_dialogue

    out: list[Candidate] = []
    for job in (plan_doc.get("plan") or {}).get("jobs") or []:
        shot_id = (job.get("shot_ids") or [None])[0]
        clip = clips.get(shot_id) or {}
        if clip.get("status") != "done" or not clip.get("videoKey") or clip.get("lipsyncStatus"):
            continue
        found = rc3_dialogue.shot_lines(job, direction, script)
        if found["mode"] is None:
            continue
        out.append(Candidate(plan_path, shot_id, clip, found))
    return out


def voiced_fields(
    previous: dict[str, Any],
    *,
    video_key: str,
    video_url: str,
    lines: list[Any],
    speedup: float,
    reason: str | None,
    now: str,
) -> dict[str, Any]:
    """The clip-doc update for a voiced draw (same history shape as the clip handler)."""
    history = list(previous.get("history") or [])
    history.append(
        {
            "videoKey": previous.get("videoKey"),
            "videoUrl": previous.get("videoUrl"),
            "taskId": previous.get("seedanceTaskId"),
            "costUsd": previous.get("costUsd"),
            "drawnAt": previous.get("drawnAt"),
            "lipsyncStatus": previous.get("lipsyncStatus"),
            "dialogueTiming": previous.get("dialogueTiming"),
        }
    )
    return {
        "videoKey": video_key,
        "videoUrl": video_url,
        "chosenVideoKey": None,
        "drawnAt": now,
        "history": history,
        # No Seedance render: the voiced draw itself costs nothing; the silent one keeps its cost.
        "costUsd": 0.0,
        "costUnknown": False,
        "lipsyncStatus": "fallback",
        "lipsyncReason": reason or REASON_OLD_CLIP,
        "lipsyncVoice": [{"speaker": line.speaker, "voiceId": line.voice_id} for line in lines],
        "lipsyncSpeedup": round(speedup, 3) if speedup > 1.0 + 1e-6 else None,
        "dialogueTiming": None,
    }


def voiced_key(video_key: str) -> str:
    stem = video_key[:-4] if video_key.endswith(".mp4") else video_key
    return f"{stem}.voiced.mp4"


@dataclass
class Io:
    """Every side effect, so tests replace them."""

    download: Callable[[str, str], Awaitable[None]]
    upload: Callable[[bytes, str], Awaitable[str]]
    upsert_clip: Callable[[str, str, dict[str, Any]], Awaitable[None]]
    voiced_lines: Callable[[str, dict[str, Any]], Awaitable[list[Any]]]
    measure: Callable[..., Awaitable[Any]]
    duration: Callable[[str], Awaitable[float]]
    mux: Callable[..., Awaitable[None]]
    on_tts: Callable[[Candidate, int], Awaitable[None]]


async def voice(cand: Candidate, project_id: str, api_key: str, io: Io, tmpdir: str) -> str:
    """Voice one clip; returns ``"voiced"`` or ``"needs redraw"``."""
    from app.core import rc3_dialogue

    lines = await io.voiced_lines(project_id, cand.found)
    # A lipsync shot's line is muxed as one line, like the clip handler's fallback.
    async def book(chars: int) -> None:
        await io.on_tts(cand, chars)

    measured = await io.measure(
        project_id=project_id, mode=rc3_dialogue.MODE_MUX, lines=lines, tag="",
        api_key=api_key, tmpdir=tmpdir, media=None, on_tts=book,
    )
    raw = os.path.join(tmpdir, "silent.mp4")
    await io.download(cand.clip["videoKey"], raw)
    duration = await io.duration(raw)
    need = rc3_dialogue.dialogue_need(rc3_dialogue.MODE_MUX, None, measured.v2_secs)
    speedup = rc3_dialogue.mux_factor(need, duration)
    if speedup is None:
        return "needs redraw"
    out = os.path.join(tmpdir, "voiced.mp4")
    await io.mux(
        raw, measured.v2_paths, measured.v2_secs, duration, out, tmpdir,
        gap_s=rc3_dialogue.LINE_GAP_S, speedup=speedup, label=f"old {cand.shot_id}",
    )
    key = voiced_key(cand.clip["videoKey"])
    with open(out, "rb") as f:
        url = await io.upload(f.read(), key)
    await io.upsert_clip(
        cand.plan_path,
        cand.shot_id,
        voiced_fields(
            cand.clip,
            video_key=key,
            video_url=url,
            lines=lines,
            speedup=speedup,
            reason=cand.found.get("reason"),
            now=datetime.now(UTC).isoformat(),
        ),
    )
    return "voiced"


async def run(
    all_candidates: list[tuple[str, Candidate]],
    *,
    apply: bool,
    api_key: str,
    io: Io,
) -> Report:
    """Voice (or, on a dry run, only list) every candidate. ``(project_id, candidate)`` pairs."""
    report = Report()
    for project_id, cand in all_candidates:
        label = f"{cand.plan_path.split('/')[1]} {cand.shot_id}"
        text = " / ".join(line["text"] for line in cand.found["lines"])
        if not apply:
            print(f"would voice  {label:<36} {cand.found['mode']:<8} {text}")
            report.voiced.append(label)
            continue
        tmpdir = tempfile.mkdtemp(prefix="rc3_voice_old_")
        try:
            outcome = await voice(cand, project_id, api_key, io, tmpdir)
        except Exception as exc:
            print(f"FAILED       {label:<36} {type(exc).__name__}")
            report.failed.append(label)
            continue
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        print(f"{outcome:<12} {label:<36} {text}")
        (report.voiced if outcome == "voiced" else report.needs_redraw).append(label)
    return report


async def collect(project: str | None) -> list[tuple[str, Candidate]]:
    from app.services.firestore import get_db

    db = get_db()
    found: list[tuple[str, Candidate]] = []
    docs: dict[str, dict] = {}

    async def doc(path: str) -> dict:
        if path not in docs:
            docs[path] = (await db.document(path).get()).to_dict() or {}
        return docs[path]

    async for plan_snap in db.collection_group("videoPlans").stream():
        path = plan_snap.reference.path
        parts = path.split("/")
        if "/rc3Runs/" not in path or (project and parts[1] != project):
            continue
        run = await doc("/".join(parts[:4]))
        direction = (await doc("/".join(parts[:6]))).get("direction") or {}
        clips = {c.id: c.to_dict() or {} async for c in plan_snap.reference.collection("clips").stream()}
        for cand in candidates(path, plan_snap.to_dict() or {}, clips, direction, run.get("script") or {}):
            found.append((parts[1], cand))
    return found


def real_io() -> Io:
    from app.core import dialogue_mux
    from app.services.credits import get_credits_service, get_tts_cost
    from app.services.firestore import get_db, get_job_queue_service
    from app.services.lipsync_media import FfmpegMedia
    from app.services.s3 import upload_video
    from app.workers.handlers import rc3_lipsync

    media = FfmpegMedia()
    db = get_db()

    async def upsert(plan_path: str, shot_id: str, fields: dict[str, Any]) -> None:
        await db.document(f"{plan_path}/clips/{shot_id}").set(fields, merge=True)

    async def measure(**kwargs: Any) -> Any:
        kwargs["media"] = media
        return await rc3_lipsync.measure(**kwargs)

    async def on_tts(cand: Candidate, chars: int) -> None:
        """#1014: book fresh TTS to the user who rendered the clip; fail-open."""
        try:
            job = await get_job_queue_service().get_job(cand.clip.get("jobId") or "")
            await get_credits_service().record_credit(
                user_id=job.user_id if job else "",
                project_id=cand.plan_path.split("/")[1],
                job_id=cand.clip.get("jobId") or f"voice-old-{cand.shot_id}",
                job_type="rc3_clip",
                provider_id="elevenlabs",
                cost_usd=get_tts_cost(chars),
                update_job_doc=False,
            )
        except Exception as exc:
            print(f"  (TTS not booked: {type(exc).__name__})")

    async def upload(data: bytes, key: str) -> str:
        return await upload_video(data, key)

    return Io(
        download=dialogue_mux.download_s3_object,
        upload=upload,
        upsert_clip=upsert,
        voiced_lines=rc3_lipsync.voiced_lines,
        measure=measure,
        duration=media.video_duration,
        mux=dialogue_mux.mux_lines,
        on_tts=on_tts,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Voice RC3 clips rendered silent (#1030).")
    parser.add_argument("--env-file", default=None, help="dotenv to read settings from")
    parser.add_argument("--project", default=None, help="Only this project ID")
    parser.add_argument("--apply", action="store_true", help="Synthesize, mux and write")
    args = parser.parse_args()
    if args.env_file:
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        from app.config import get_settings

        settings = get_settings()
        print(f"Firestore project: {settings.firebase_project_id}  ({'APPLY' if args.apply else 'dry run'})")
    except Exception as exc:  # never echo credential values
        print(f"settings failed: {type(exc).__name__}")
        sys.exit(1)
    if args.apply and not settings.elevenlabs_api_key:
        parser.error("ElevenLabs key missing")

    async def go() -> Report:
        found = await collect(args.project)
        return await run(
            found, apply=args.apply, api_key=settings.elevenlabs_api_key,
            io=real_io() if args.apply else None,  # type: ignore[arg-type]
        )

    report = asyncio.run(go())
    verb = "voiced" if args.apply else "to voice"
    print(f"\n{len(report.voiced)} {verb}, {len(report.needs_redraw)} need a redraw, "
          f"{len(report.failed)} failed")


if __name__ == "__main__":
    main()
