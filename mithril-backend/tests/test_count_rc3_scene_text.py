"""#1037 step 1: the count script's pure summary."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from count_rc3_scene_text import summarize_run  # noqa: E402

SCRIPT = {
    "scenes": [
        {
            "scene_id": "S1",
            "beats": [
                {"beat_id": "B1", "actor_refs": ["I_NOTE"], "text": "쪽지에 '가자'라고 적혀 있다."},
                {"beat_id": "B2", "actor_refs": [], "text": "그는 편지를 접었다."},
            ],
        }
    ]
}


def test_summary_lines_and_misses():
    direction = {"shots": [{"shot_id": "SH1", "primary_beat_ids": ["B1"]}]}
    out = summarize_run(SCRIPT, None, direction)
    assert [(l["beatId"], l["shots"]) for l in out["lines"]] == [("B1", ["SH1"])]
    assert [m["beatId"] for m in out["misses"]] == ["B2"]


def test_summary_empty_script():
    assert summarize_run(None, None, None) == {"lines": [], "misses": []}
