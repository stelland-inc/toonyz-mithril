"""An offline recorded pass of the D11 QA-S1 slice, for the benchmark harness (D-02) to read.

The real frame and clip handlers run over ``episode.py`` under the exact local switch set, with every provider faked
(``harness.fakes``) and connections refused; the frame and clip documents they store are exported in the pass format
of ``scripts/rc3_benchmark/score.py``. The pictures are placeholders, so the manifest says ``synthetic: true``.

    python -m tests.contracts.switch_matrix.offline_pass --out <folder>
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
from pathlib import Path
from typing import Any

from tests.contracts.switch_matrix import episode as ep
from tests.contracts.switch_matrix import harness
from tests.contracts.switch_matrix import matrix as mx

SCENE_MAP = {"E1_S01": "E1 S01", "E1_S04": "E1 S04", "E1_S05": "E1 S05"}


_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")


def _scrub(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub(v) for v in value]
    if isinstance(value, str) and _TIME.match(value):
        return "<time>"
    return value


def _volatile(doc: dict[str, Any]) -> dict[str, Any]:
    """Drop latencies and progress, and replace every clock time with ``<time>``, so the export is the same on
    every run."""
    out = json.loads(json.dumps(doc, default=str))
    for key in ("latencyMs", "progress", "history"):
        out.pop(key, None)
    return _scrub(out)


def _source_digest() -> str:
    import hashlib

    return hashlib.sha256((Path(__file__).parents[2] / "fixtures" / "qa_s1" / "e1.txt").read_bytes()).hexdigest()


def build(audio_mode: str = "silent_draft") -> dict[str, Any]:
    from app.workers.handlers import rc3_clip_generation as clip_handler
    from app.workers.handlers import rc3_frame_generation as frame_handler

    runs = harness.FakeRuns(drawn=False, audio_mode=audio_mode)
    guard = harness.NetworkGuard()

    async def go() -> None:
        for shot in ep.SHOTS:
            rec, job = harness.Recorder(), harness._job("frame", shot)
            with harness.fakes(rec, runs, job):
                await frame_handler.process_rc3_frame(job.id)
        for shot in ep.SHOTS:  # the PD approves every drawn frame
            frame = runs.frames[shot]
            frame["approval"] = {"imageKey": frame.get("imageKey"), "storyboardDigest": "sd"}
        for shot in ep.SHOTS:
            rec, job = harness.Recorder(), harness._job("clip", shot)
            with harness.fakes(rec, runs, job):
                await clip_handler.process_rc3_clip(job.id)

    harness.reset_caches()
    with harness.applied(mx.resolved(mx.local_values())), guard.active():
        asyncio.run(go())
    if guard.attempts:
        raise RuntimeError(f"a connection was attempted: {guard.attempts[:3]}")
    return {
        "manifest": {
            "schema": "mithril-benchmark-pass/v1", "pass": f"offline-{audio_mode}", "material": "QA-S1",
            "slice": "D11-QA-S1-v1", "synthetic": True, "sourceDigest": _source_digest(), "sceneMap": SCENE_MAP, "cast": dict(ep.NAMES),
            "note": "offline: real handlers, faked providers, placeholder pictures (tests/contracts/switch_matrix)",
        },
        "frames": [_volatile(runs.frames[s]) for s in ep.SHOTS],
        "clips": [_volatile(runs.clips[s]) for s in ep.SHOTS],
    }


def write(folder: Path, audio_mode: str = "silent_draft") -> Path:
    data = build(audio_mode)
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("manifest", "frames", "clips"):
        (folder / f"{name}.json").write_text(
            json.dumps(data[name], ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return folder


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--audio-mode", default="silent_draft", choices=harness.AUDIO_MODES)
    args = parser.parse_args()
    print(write(args.out, args.audio_mode))
