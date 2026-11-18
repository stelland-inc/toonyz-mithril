#!/usr/bin/env python
"""
Read-only baseline: what happens to RC3 dialogue today? (#1030, plan step 0)

No writes, no provider calls, no spend. Walks every RC3 video plan on the connected Firestore:

  projects/{p}/rc3Runs/{r}/directions/{d}/storyboards/{s}/videoPlans/{plan}/clips/{shot}

Per plan job with a dialogue beat (``job_line``): its mode (lipsync / multi_speaker /
unknown_speaker) and, when its clip is done, how it shipped:

  lip-synced      lipsyncStatus applied
  fallback        lipsyncStatus fallback (plain v2 mux)
  skipped:<why>   lipsyncStatus skipped; line_too_long / no_voice / no_key / prepare_failed
                  carry a v2 mux, multi_speaker / unknown_speaker ship silent
  silent (no flag)  no lipsyncStatus: rendered before the flag, shipped silent

Then, for ``lipsync`` jobs whose eleven_v3 transcript is cached in S3 (S3 reads only), the
measured v3 line, and the v2 line length when cached (ffprobe on a temp download): whether the
plain mux cut it off (v2 > clip), and the shot length D4 would give it (5 / 8 / 10 / too long).
Multi-speaker and unknown-speaker shots have no per-line synthesis yet; only their text length
is reported.

Usage:
    python scripts/audit_rc3_dialogue_baseline.py --env-file <sandbox env>
    python scripts/audit_rc3_dialogue_baseline.py --env-file <sandbox env> --verbose
"""

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

GRID = (5, 8, 10)
LINE_GAP_S = 0.3
MUX_SPEEDUP_MAX = 1.15
MUX_TAIL_S = 0.3


def ffprobe_sec(path: str) -> float | None:
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", path],
            capture_output=True, text=True, check=True,
        ).stdout
        return float(json.loads(out)["format"]["duration"])
    except Exception:
        return None


def d4_length(v3_sec: float, v2_sec: float | None) -> str:
    """Smallest grid length the spec's D4 rule allows for a lipsync shot."""
    from app.core import rc3_dialogue

    for length in GRID:
        v3_ok = rc3_dialogue.fits_duration(v3_sec, length)
        v2_ok = v2_sec is None or v2_sec / MUX_SPEEDUP_MAX <= length - MUX_TAIL_S
        if v3_ok and v2_ok:
            return str(length)
    return "too long"


async def audit(verbose: bool) -> None:
    from app.core import dialogue_mux, lipsync_warp, rc3_dialogue, rc3_voices
    from app.core.voice_assignment import glossary_genders
    from app.services.firestore import get_db, get_id_converter_service
    from app.services.tts import ELEVENLABS_MODEL_ID, ELEVENLABS_V3_MODEL_ID

    db = get_db()
    modes: Counter = Counter()
    outcomes: Counter = Counter()
    fits: Counter = Counter()
    cut_off = measured = v2_measured = 0
    rows: list[str] = []
    run_cache: dict[str, dict] = {}
    dir_cache: dict[str, dict] = {}
    gender_cache: dict[str, dict] = {}
    tmpdir = tempfile.mkdtemp(prefix="rc3_dlg_baseline_")

    async for plan_snap in db.collection_group("videoPlans").stream():
        path = plan_snap.reference.path
        if "/rc3Runs/" not in path:
            continue
        parts = path.split("/")
        project_id = parts[1]
        plan_doc = plan_snap.to_dict() or {}
        jobs = (plan_doc.get("plan") or {}).get("jobs") or []
        if not jobs:
            continue

        run_path = "/".join(parts[:4])
        if run_path not in run_cache:
            run_cache[run_path] = (await db.document(run_path).get()).to_dict() or {}
        dir_path = "/".join(parts[:6])
        if dir_path not in dir_cache:
            dir_cache[dir_path] = (await db.document(dir_path).get()).to_dict() or {}
        if project_id not in gender_cache:
            try:
                gl = await get_id_converter_service().get_data(project_id)
            except Exception:
                gl = None
            gender_cache[project_id] = glossary_genders((gl or {}).get("glossary"))
        script = run_cache[run_path].get("script") or {}
        direction = dir_cache[dir_path].get("direction") or {}

        clips = {c.id: c.to_dict() or {} async for c in plan_snap.reference.collection("clips").stream()}

        for job in jobs:
            found = rc3_dialogue.job_line(job, direction, script)
            mode = "lipsync" if "skip" not in found else found["skip"]
            if mode == rc3_dialogue.NO_LINE:
                continue
            modes[mode] += 1
            shot_id = job["shot_ids"][0]
            clip = clips.get(shot_id) or {}
            if clip.get("status") == "done" and clip.get("videoKey"):
                status = clip.get("lipsyncStatus")
                outcome = (
                    "lip-synced" if status == "applied"
                    else "fallback" if status == "fallback"
                    else f"skipped:{clip.get('lipsyncReason')}" if status == "skipped"
                    else "silent (no flag)"
                )
            else:
                outcome = f"not done ({clip.get('status') or 'no clip'})"
            outcomes[outcome] += 1

            length = job.get("request_duration_sec")
            detail = ""
            if mode == "lipsync":
                text, speaker = found["text"], found["speaker"]
                voice = rc3_voices.resolve_voice(speaker, gender=gender_cache[project_id].get(speaker))
                tag = lipsync_warp.delivery_tag(
                    (plan_doc.get("dialogueDelivery") or {}).get(job.get("job_id")), None
                )
                v3_sec = v2_sec = None
                if voice:
                    h3 = dialogue_mux.lipsync_cache_hash(text, voice, ELEVENLABS_V3_MODEL_ID, tag)
                    words = await dialogue_mux.get_tts_v3_transcript(project_id, h3)
                    if words:
                        v3_sec = max((w["end"] for w in words), default=0.0)
                    h2 = dialogue_mux.lipsync_cache_hash(text, voice, ELEVENLABS_MODEL_ID, "")
                    dest = os.path.join(tmpdir, f"{h2}.mp3")
                    if await dialogue_mux.try_download_tts_cache(project_id, h2, dest):
                        v2_sec = ffprobe_sec(dest)
                if v3_sec is not None:
                    measured += 1
                    fit = d4_length(v3_sec, v2_sec)
                    fits[f"{'same' if fit == str(length) else 'longer' if fit != 'too long' and int(fit) > (length or 0) else 'shorter' if fit != 'too long' else 'too long'}"] += 1
                    detail = f"v3 {v3_sec:.2f}s"
                    if v2_sec is not None:
                        v2_measured += 1
                        detail += f" v2 {v2_sec:.2f}s"
                        if length and v2_sec > length and status_shipped_v2(clip):
                            cut_off += 1
                            detail += " CUT OFF"
                    detail += f" -> D4 {fit}"
                else:
                    detail = f"no cached v3 ({len(text)} chars)"
            else:
                beats = [
                    b for sc in script.get("scenes") or [] for b in sc.get("beats") or []
                    if b.get("kind") == "dialogue"
                ]
                ids = {
                    bid
                    for s in direction.get("shots") or [] if s.get("shot_id") == shot_id
                    for bid in s.get("primary_beat_ids") or []
                }
                chars = sum(len(b.get("text") or "") for b in beats if b.get("beat_id") in ids)
                detail = f"{chars} chars"
            rows.append(f"{project_id[:8]} {shot_id:<12} {length or '?':>3}s {mode:<16} {outcome:<26} {detail}")

    print("\nDialogue jobs by mode:")
    for k, v in modes.most_common():
        print(f"  {k:<20}{v:>5}")
    print("\nDialogue jobs by outcome:")
    for k, v in outcomes.most_common():
        print(f"  {k:<30}{v:>5}")
    print(f"\nlipsync jobs with cached v3: {measured} (v2 cached: {v2_measured})")
    print(f"plain-mux clips cut off (v2 > clip): {cut_off}")
    print("D4 length vs planned (cached lipsync jobs):")
    for k, v in fits.most_common():
        print(f"  {k:<20}{v:>5}")
    if verbose:
        print("\nproject  shot          len mode             outcome                    detail")
        for r in rows:
            print(r)


def status_shipped_v2(clip: dict[str, Any]) -> bool:
    """True when the shipped clip carries the plain v2 mux (fallback or a skip with a line)."""
    status, reason = clip.get("lipsyncStatus"), clip.get("lipsyncReason")
    if status == "fallback":
        return True
    return status == "skipped" and reason in ("line_too_long", "prepare_failed")


def main() -> None:
    parser = argparse.ArgumentParser(description="RC3 dialogue baseline (read-only).")
    parser.add_argument("--verbose", action="store_true", help="List every dialogue job")
    parser.add_argument("--env-file", default=None, help="dotenv to read settings from")
    args = parser.parse_args()
    if args.env_file:
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        from app.config import get_settings

        print(f"Reading Firestore project: {get_settings().firebase_project_id}")
    except Exception as exc:  # never echo credential values
        print(f"settings failed: {type(exc).__name__}")
        sys.exit(1)
    asyncio.run(audit(args.verbose))


if __name__ == "__main__":
    main()
