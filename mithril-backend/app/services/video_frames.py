"""Frame extraction from a video file with ffmpeg (shared by video technical QC and #1037).

Moved out of ``app/workers/handlers/video_technical_qc.py`` unchanged; that module keeps
importing these under their old private names, so existing callers and tests still work.
"""

from __future__ import annotations

import os
import subprocess
import tempfile

FRAME_TIMEOUT = 30


def extract_frame(video_path: str, timestamp: float, output_path: str) -> None:
    cmd = [
        "ffmpeg", "-y", "-ss", str(timestamp), "-i", video_path,
        "-frames:v", "1", "-q:v", "2", output_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=FRAME_TIMEOUT)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg frame extraction failed: {result.stderr}")


def extract_frames(video_path: str, timestamps: list[float]) -> list[bytes]:
    """One JPEG per timestamp (seconds), in order."""
    frames: list[bytes] = []
    with tempfile.TemporaryDirectory() as tmpdir:
        for i, ts in enumerate(timestamps):
            out_path = os.path.join(tmpdir, f"frame_{i:02d}.jpg")
            extract_frame(video_path, ts, out_path)
            with open(out_path, "rb") as fh:
                frames.append(fh.read())
    return frames
