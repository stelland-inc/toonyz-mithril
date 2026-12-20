"""A clip that cuts to another view partway through, or whose room changes, is made once more by the same job
(owner decision 2026-12-20, ``rc4_auto_remake_enabled``).

The video model sometimes cuts inside a long clip to a view nobody planned and draws the room anew there (3-3 at 5.9 s,
3-4 at 1.0 s, with a door, a switch and a shelf the place does not have). The same request made again mostly does not:
the 3-8 made again came out as one smooth take. So a finished clip that the frame measurement or the AI check finds cut or
changed is made once more, before the chain goes on, and the second take is the one kept (the first stays in the clip's
history, where it can still be picked). Never a third time.

Pure: no I/O, no settings.
"""

from __future__ import annotations

from typing import Any

from app.core import clip_checks

VERSION = "rc4.autoremake.v1"
KINDS = ("cut", "place_stays")  # the AI check's questions: does the clip cut to another view; does its place stay the same
MADE, FAILED, RUNNING = "made", "failed", "running"


def reasons(clip: dict[str, Any] | None) -> list[str]:
    """What makes a finished clip worth making again, in plain words ([] for nothing): cuts the frame measurement found
    inside it, and what the AI check saw where it cuts or its place changes (an answer it was unsure of does not count)."""
    clip = clip or {}
    out: list[str] = []
    checks = clip.get("clipChecks") or {}
    if clip_checks.IN_CLIP_CUT in (checks.get("flags") or []):
        times = ", ".join(f"{float(t):g} s" for t in checks.get("cuts") or [])
        out.append(f"the picture cuts inside the clip{f' at {times}' if times else ''}")
    for finding in (clip.get("visualQa") or {}).get("findings") or []:
        if isinstance(finding, dict) and finding.get("kind") in KINDS and not finding.get("unsure"):
            out.append(str(finding.get("seen") or finding.get("correction") or finding["kind"]).strip()[:300])
    return out


def due(clip: dict[str, Any] | None, job_id: str) -> bool:
    """Whether this job makes the clip once more: it is done, it was rendered now (not reused), something in it cuts or
    changes, this job has not made it again already, and no re-voice of it is waiting (that would lay a voice over the
    render this replaces)."""
    clip = clip or {}
    return (clip.get("status") == "done" and not clip.get("reusedFrom") and bool(reasons(clip))
            and (clip.get("autoRemake") or {}).get("jobId") != job_id
            and (clip.get("revoice") or {}).get("status") not in ("queued", "running"))


def record(job_id: str, why: list[str], first_video_key: str | None, status: str, **more: Any) -> dict[str, Any]:
    """The clip's ``autoRemake``: which job made it again and why, the take it replaced, and how it went."""
    return {"version": VERSION, "jobId": job_id, "reasons": why, "firstVideoKey": first_video_key, "status": status, **more}
