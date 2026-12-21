"""ffmpeg / ffprobe operations for the lip-sync stage (#1009).

Implements the `Media` protocol `workers/handlers/lipsync_dialogue.py` takes. Thin on purpose:
the arguments come from the pure `core/lipsync_warp.py`, this only runs the processes.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from app.core.dialogue_mux import run_ffmpeg as _run_ffmpeg


async def _ffprobe(args: list[str]) -> dict[str, Any] | None:
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-of", "json", *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, _ = await proc.communicate()
    if proc.returncode != 0:
        return None
    try:
        return json.loads(stdout.decode())
    except ValueError:
        return None


def _float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class FfmpegMedia:
    async def video_duration(self, path: str) -> float:
        info = await _ffprobe(["-show_entries", "format=duration", path])
        duration = _float(((info or {}).get("format") or {}).get("duration"))
        if duration is None:
            raise RuntimeError(f"ffprobe could not read the duration of {path}")
        return duration

    async def extract_wav(self, media_path: str, wav_path: str) -> None:
        await _run_ffmpeg(
            ["-y", "-v", "error", "-i", media_path, "-vn", "-ac", "1", "-ar", "16000", wav_path],
            "lipsync extract wav",
        )

    async def run_ffmpeg(self, args: list[str], label: str) -> None:
        await _run_ffmpeg(args, label)

    async def audio_stream(self, path: str) -> dict[str, Any] | None:
        """`{"start_time", "duration", "video_duration", "channels"}`, or None when there is no audio."""
        info = await _ffprobe(
            ["-show_entries", "stream=codec_type,start_time,duration,channels", path]
        )
        streams = (info or {}).get("streams") or []
        audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
        video = next((s for s in streams if s.get("codec_type") == "video"), None)
        if not audio:
            return None
        return {
            "start_time": _float(audio.get("start_time")),
            "duration": _float(audio.get("duration")),
            "video_duration": _float((video or {}).get("duration")) or 0.0,
            "channels": int(audio.get("channels") or 0),
        }
