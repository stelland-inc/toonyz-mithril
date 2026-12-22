"""Whole sentences through the whole builder: who is seen through a doorway, by the reviewers' labels
(``fixtures/doorway_sentences.json``). A row with ``now`` is a known limit of a reader that works by patterns: when it changes,
the row is corrected on purpose, never silently."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from app.core import rc3_state_v2
from app.core import rc4_shot_record_v2 as v2
from tests.rc4_e1_support import graph, scene_input, shot
from tests.test_rc4_shot_record import BOTH, JUN, MINA, named, told
from tests.test_rc4_shot_record_v2_visibility import (  # noqa: F401  (readers: autouse)
    ALL,
    AS_STAGED,
    build,
    readers,
    seen,
)

TABLE = json.loads((Path(__file__).parent / "fixtures" / "doorway_sentences.json").read_text(encoding="utf-8"))
ANSWER = {v2.THROUGH: "Y", v2.NOT_THROUGH: "N", v2.NOT_ASKED: "N", v2.UNRESOLVED: "U"}


def answered(row):
    place = TABLE["places"][row["place"]]
    g = graph("S1", [named(MINA, row["mina"], "Mina"), named(JUN, row["jun"], "Jun")], [shot("SH1", [], in_frame=BOTH)],
              openings=[{"opening_id": o[0], "state": state} for o, state in zip(place["openings"], row["states"], strict=True)],
              zones=place["zones"])
    g["scene"]["geography"]["openings"] = [{"opening_id": i, "between": [a, b], "description": name} for i, a, b, name in place["openings"]]
    walked = rc3_state_v2.evaluate_episode([scene_input(g, "S1", release="all", with_room=False, with_beats=False)])
    told_shot = told("SH1", entry=row["entry"], composition="투샷.", camera_movement=row.get("camera", ""), assets=("BG:L_HALL",))
    doc = {"direction": {"shots": [told_shot]}, "sceneGraphs": {"S1": rc3_state_v2.scene_record(g, walked["scenes"][0])}, "assets": [],
           "sceneGraphDigest": "d1", "directionDigest": "d1",
           **({"viewpoints": {"SH1": {"stand": row["stand"]}}} if row["stand"] else {})}
    status = seen(build(doc, ALL if row.get("agree", True) else AS_STAGED))
    return "".join(ANSWER[status[who][0]] for who in (MINA, JUN))


@pytest.mark.parametrize("row", TABLE["rows"], ids=lambda r: f"{r['mina']}-{r['jun']}-{r['entry'][:40]}")
def test_a_whole_sentence_gives_its_labelled_answer(row):
    assert answered(row) == row.get("now", row["expect"]), row


def test_the_known_wrong_answers_are_few_and_the_same():
    """A wrong answer is one that is confirmed and differs from the label; a needless question is not wrong."""
    wrong = [r["entry"] for r in TABLE["rows"] for now, label in zip(r.get("now", ""), r["expect"], strict=False) if now not in (label, "U")]
    needless = Counter(now for r in TABLE["rows"] for now, label in zip(r.get("now", ""), r["expect"], strict=False) if now != label)["U"]
    assert (len(TABLE["rows"]), len(wrong), needless) == (529, 5, 37), wrong
