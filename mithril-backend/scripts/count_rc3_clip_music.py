#!/usr/bin/env python
"""
Count RC3 clips whose own soundtrack carries music (#1041 §8 deferred, #1031 task 2b).

Seedance native audio is asked for "no music", but on sandbox run d7456370 one clip of six
(SH01, effects-only) came back with piano. The automatic music check (#1041 spec §8) is deferred;
this script is the manual count that decides whether it gets built. Run it on each new native
run and record the rate.

Read-only: lists the current clip of every shot, downloads its video, and scores it with the
AudioSet tagger AST (`MIT/ast-finetuned-audioset-10-10-0.4593`). Score = highest `Music`
probability over 2 s windows (1 s hop). Measured 2026-11-20: SH01 0.66 whole clip / 0.45-0.51
per window, the other five <= 0.13. Flagged at >= 0.35 (the draft §8 threshold).

Needs torch + transformers, which the backend image deliberately does not carry. Run it in a
separate venv, e.g.:
    python -m venv --system-site-packages .venv-music
    .venv-music/Scripts/pip install torch transformers python-dotenv

Usage:
    python scripts/count_rc3_clip_music.py --env-file <env> --project <projectId> [--run <runId>]
"""

from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

MODEL_ID = "MIT/ast-finetuned-audioset-10-10-0.4593"
SAMPLE_RATE = 16000
WINDOW_SEC = 2
HOP_SEC = 1
FLAG_AT = 0.35


async def collect(project: str, run: str | None) -> list[dict]:
    """Current clips (status done, with a video) of every RC3 plan of the project."""
    from app.services.firestore import get_db

    db = get_db()
    rows: list[dict] = []
    async for plan in db.collection_group("videoPlans").stream():
        parts = plan.reference.path.split("/")
        if "rc3Runs" not in parts or parts[1] != project or (run and parts[3] != run):
            continue
        async for clip in plan.reference.collection("clips").stream():
            doc = clip.to_dict() or {}
            if doc.get("status") != "done" or not doc.get("videoKey"):
                continue
            rows.append({
                "run": parts[3],
                "plan": parts[-1],
                "shot": clip.id,
                "videoKey": doc["videoKey"],
                "audioSource": doc.get("audioSource"),
            })
    return sorted(rows, key=lambda r: (r["run"], r["plan"], r["shot"]))


def load_audio(path: str):
    import numpy as np

    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE),
         "-f", "f32le", "-"],
        capture_output=True, check=True,
    ).stdout
    return np.frombuffer(raw, dtype=np.float32)


class MusicScorer:
    def __init__(self) -> None:
        import torch
        from transformers import ASTFeatureExtractor, ASTForAudioClassification

        self._torch = torch
        self._fe = ASTFeatureExtractor.from_pretrained(MODEL_ID)
        self._model = ASTForAudioClassification.from_pretrained(MODEL_ID).eval()
        self._music = next(i for i, name in self._model.config.id2label.items() if name == "Music")

    def window_scores(self, wav) -> list[float]:
        win, hop = WINDOW_SEC * SAMPLE_RATE, HOP_SEC * SAMPLE_RATE
        starts = range(0, max(1, len(wav) - win + 1), hop)
        scores = []
        for s in starts:
            with self._torch.no_grad():
                feats = self._fe(wav[s:s + win], sampling_rate=SAMPLE_RATE, return_tensors="pt")
                prob = self._torch.sigmoid(self._model(**feats).logits)[0][self._music]
            scores.append(round(float(prob), 2))
        return scores


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    parser.add_argument("--env-file", required=True, help="dotenv with Firebase + AWS settings")
    parser.add_argument("--project", required=True)
    parser.add_argument("--run", default=None, help="only this rc3 run id")
    args = parser.parse_args()

    try:
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
        rows = await collect(args.project, args.run)
        from app.core.dialogue_mux import download_s3_object
    except Exception as exc:  # never echo credentials from a settings or client error
        print("setup failed:", type(exc).__name__)
        return 1

    if not rows:
        print("no done clips found")
        return 0
    scorer = MusicScorer()
    flagged = 0
    with tempfile.TemporaryDirectory() as tmp:
        for row in rows:
            path = str(Path(tmp) / f"{row['shot']}.mp4")
            try:
                await download_s3_object(row["videoKey"], path)
                scores = scorer.window_scores(load_audio(path))
            except Exception as exc:
                print(f"{row['run'][:8]} {row['shot']:<6} error {type(exc).__name__}")
                continue
            top = max(scores)
            flag = top >= FLAG_AT
            flagged += flag
            print(f"{row['run'][:8]} {row['shot']:<6} {str(row['audioSource']):<7} "
                  f"music {top:.2f} {'MUSIC' if flag else ''}")
    print(f"\n{flagged} of {len(rows)} clips flagged (>= {FLAG_AT})")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
