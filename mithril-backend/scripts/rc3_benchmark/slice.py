"""The D11 benchmark slice (condition 1), read from the QA-S1 fixture itself.

Only the scene keys, spans, places and cast are used, never story text as a score.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[2]
QA_S1 = BACKEND / "tests" / "fixtures" / "qa_s1"
MATERIAL = "QA-S1"
SLICE_ID = "D11-QA-S1-v1"
# D11 condition 1, in its own order.
SCENES = (("E1", "S01"), ("E1", "S05"), ("E1", "S04"))
EXPECTED_SHOTS = 12  # "about 12 shots": a guide for the run card, not a check
KITCHEN = "하윤의 집 부엌"
SCARRED = "태오"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def oracle() -> dict[str, Any]:
    return json.loads((QA_S1 / "oracle.json").read_text(encoding="utf-8"))


def key(episode: str, scene: str) -> str:
    return f"{episode} {scene}"


def definition() -> dict[str, Any]:
    """The slice: per scene its span, place, time of day and speakers, from ``oracle.json``."""
    data = oracle()
    scenes = []
    for episode, scene in SCENES:
        number = int(episode[1:])
        entry = next(s for s in data["scenes"] if s["episode"] == number and s["scene"] == scene)
        speakers = sorted({ln["speaker"] for ln in data["lines"]
                           if ln["episode"] == number and ln["scene"] == scene and ln["speaker"] != "narrator"})
        scenes.append({"key": key(episode, scene), "place": entry["place"], "timeOfDay": entry["time_of_day"],
                       "first": entry["first"], "last": entry["last"], "speakers": speakers})
    scarred = next(c for c in data["characters"] if c["name"] == SCARRED)
    return {
        "id": SLICE_ID, "material": MATERIAL, "scenes": scenes, "expectedShots": EXPECTED_SHOTS,
        "kitchen": KITCHEN, "scarred": {"name": SCARRED, "look": scarred["look"]},
        "fixture": {name: _sha256(QA_S1 / name) for name in ("e1.txt", "oracle.json", "build.py")},
    }
