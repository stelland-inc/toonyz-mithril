"""RC4 SA-P4 N2-1a-1: ``rc3_ledger.storable_proposals`` (Q7-f D1, D4; N2-1a D-A, D-D; T-6).

The proposals as they are to be stored: a world-shaped ``injure`` proposal on the legacy default key ``injury`` gets
its own ``cond:`` key, a ``heal`` proposal the reserved ``heal:unresolved``; everything else, the ``entryId`` and the
order stay exactly as given, and the input is never changed. ``proposals_from_graphs`` itself is not changed (the
episode golden pins it), so W4 and W5, which read its in-memory proposals, keep their behaviour. Nothing is wired into
the cut worker here (N2-1a-2). Pure and offline."""

from __future__ import annotations

import copy
import json

from app.core import rc3_ledger
from app.core import story_state as ss
from tests.test_rc3_world_state import EPISODE, ev, world_graph


def _proposals(events, world=True):
    graph = world_graph(events)
    direction = {"shots": [{"shot_id": f"SH{i}", "scene_id": "SC1"} for i in range(1, len(events) + 1)]}
    return rc3_ledger.proposals_from_graphs(direction, {"SC1": {"graph": graph, "violations": [], "error": None}},
                                            EPISODE, world=world, locations={"SC1": "L_ALLEY"})


def _canon(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


EVENTS = [ev("injure", target="P1", detail="Left eye burned."), ev("injure", target="P1", detail="right leg broken"),
          ev("injure", target="P1"), ev("heal", target="P1"), ev("change_hair", detail="short silver bob"),
          ev("destroy", target="sword"), ev("burn")]


def test_a_world_injury_gets_its_own_key_and_a_heal_the_unresolved_sentinel():
    stored = rc3_ledger.storable_proposals(_proposals(EVENTS))
    conditions = [(p["value"], p["key"], p["detail"]) for p in stored if p["attribute"] == "condition"]
    assert conditions == [("injured", "cond:left eye burned", "Left eye burned"),
                          ("injured", "cond:right leg broken", "right leg broken"),
                          ("injured", "cond:injured", ""),  # a detail-less injury: the generic key (documented)
                          ("healed", ss.UNRESOLVED_HEAL_KEY, "")]


def test_before_storage_every_condition_proposal_is_still_on_the_legacy_key():
    """D-A: the in-memory proposals W4 and W5 read are exactly what they were."""
    assert [p["key"] for p in _proposals(EVENTS) if p["attribute"] == "condition"] == ["injury"] * 4


def test_distinct_injuries_get_distinct_keys_and_equivalent_texts_one():
    events = [ev("injure", target="P1", detail="left arm cut"), ev("injure", target="P1", detail="right leg broken"),
              ev("injure", target="P1", detail="  Left  ARM cut. ")]
    keys = [p["key"] for p in rc3_ledger.storable_proposals(_proposals(events))]
    assert keys == ["cond:left arm cut", "cond:right leg broken", "cond:left arm cut"]


def test_everything_but_a_condition_key_is_unchanged_byte_for_byte():
    proposals = _proposals(EVENTS)
    stored = rc3_ledger.storable_proposals(proposals)
    assert len(stored) == len(proposals) == 7
    for before, after in zip(proposals, stored, strict=True):
        if before["attribute"] == "condition":
            assert _canon({**after, "key": "injury"}) == _canon(before)  # only the key changed
        else:
            assert _canon(after) == _canon(before)
    assert [p["entryId"] for p in stored] == [p["entryId"] for p in proposals]  # same IDs, same order


def test_v1_proposals_are_unchanged_byte_for_byte():
    plain = _proposals(EVENTS, world=False)
    assert plain and all("key" not in p for p in plain)
    assert _canon(rc3_ledger.storable_proposals(plain)) == _canon(plain)


def test_a_proposal_with_any_other_key_or_verb_is_kept():
    base = rc3_ledger.storable_proposals(_proposals([ev("injure", target="P1", detail="cut")]))[0]
    kept = [
        {**base, "key": "vision"},
        {**base, "key": "cond:something else"},
        {**base, "key": ss.UNRESOLVED_HEAL_KEY, "value": "healed", "cause": {"verb": "heal"}},
        {**base, "key": "injury", "cause": {"verb": "pd"}},  # a condition on injury from no staging event
        {**base, "key": "injury", "cause": None},
        {**base, "attribute": "appearance", "key": "injury"},
    ]
    assert _canon(rc3_ledger.storable_proposals(kept)) == _canon(kept)


def test_the_input_is_never_changed_and_the_output_is_a_deep_copy():
    proposals = _proposals(EVENTS)
    before = copy.deepcopy(proposals)
    stored = rc3_ledger.storable_proposals(proposals)
    assert proposals == before
    assert all(a is not b for a, b in zip(stored, proposals, strict=True))
    stored[0]["validFrom"]["sceneId"] = "CHANGED"
    stored[0]["cause"]["sourceRefs"].append("P9999")
    assert proposals == before


def test_the_transformation_is_deterministic_and_does_nothing_twice():
    proposals = _proposals(EVENTS)
    once = rc3_ledger.storable_proposals(proposals)
    assert _canon(rc3_ledger.storable_proposals(proposals)) == _canon(once)
    assert _canon(rc3_ledger.storable_proposals(once)) == _canon(once)


def test_proposals_from_graphs_is_unchanged_by_storage():
    first = _proposals(EVENTS)
    rc3_ledger.storable_proposals(first)
    assert _canon(_proposals(EVENTS)) == _canon(first)
