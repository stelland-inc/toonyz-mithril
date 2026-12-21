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


def contact_sheet(frames: list[bytes], across: int, width: int = 480) -> bytes:
    """The stills in one JPEG, in order, left to right and top to bottom, each ``width`` wide."""
    import io

    from PIL import Image

    stills = [Image.open(io.BytesIO(f)).convert("RGB") for f in frames]
    height = max(1, round(width * stills[0].height / stills[0].width))
    sheet = Image.new("RGB", (across * width, -(-len(stills) // across) * height), "white")
    for i, still in enumerate(stills):
        sheet.paste(still.resize((width, height)), (i % across * width, i // across * height))
    out = io.BytesIO()
    sheet.save(out, "JPEG", quality=88)
    return out.getvalue()
