"""Batch 16, intent rc3-the-series-ledger-is-never-checked: approved series facts vs. a new staging."""

import pytest

from app.core import rc3_ledger
from app.workers.handlers import rc3_direction_generation as direction_handler
from tests.test_rc3_staging import staging_reply

BAG = {"entryId": "e1", "projectId": "ep1", "entityId": "P2", "name": "Eunho", "attribute": "possession",
       "value": "a school bag", "scope": "series", "validFrom": {"sceneId": "SC2", "shotId": "SH4"}}
HURT = {"entryId": "e2", "projectId": "ep1", "entityId": "P1", "name": "Mira", "attribute": "condition",
        "value": "injured", "scope": "arc", "validFrom": {"sceneId": "SC2", "shotId": "SH4"}}
OUTFIT = {"entryId": "e3", "projectId": "ep1", "entityId": "P1", "name": "Mira", "attribute": "outfit",
          "value": "school uniform", "scope": "scene", "validFrom": {"sceneId": "SC1", "shotId": "SH1"}}


def episode(holder="P1", condition=""):
    """ep.2: Mira enters SC1 holding the school bag; SC2 has the bag again with Eunho."""
    sc1 = staging_reply("SC1", ("SH1",))
    sc1["scene"]["entry"]["characters"][0]["condition"] = condition
    sc1["scene"]["entry"]["props"] = [{"prop_id": "bag", "description": "The school bag.", "holder": holder,
                                       "zone": None, "condition": ""}]
    sc2 = staging_reply("SC2", ("SH2",))
    sc2["scene"]["entry"]["props"] = [{"prop_id": "bag", "description": "a school bag", "holder": None,
                                       "zone": "alley", "condition": ""}]
    direction = {"shots": [{"shot_id": "SH1", "scene_id": "SC1"}, {"shot_id": "SH2", "scene_id": "SC2"}]}
    graphs = {s["scene"]["scene_id"]: {"graph": s, "violations": [], "error": None} for s in (sc1, sc2)}
    return direction, graphs


def test_a_possession_held_by_someone_else_and_a_missing_injury_are_flagged_once():
    direction, graphs = episode(holder="P1", condition="")
    found = rc3_ledger.contradictions([BAG, HURT, OUTFIT], direction, graphs)
    assert [(c["code"], c["entryId"], c["sceneId"]) for c in found] == [
        ("LEDGER_POSSESSION", "e1", "SC1"),
        ("LEDGER_CONDITION", "e2", "SC1"),
    ]
    assert found[0]["message"] == "a school bag starts SC1 held by Mira, but the series ledger says Eunho has it"
    assert all(c["level"] == "warning" and c["projectId"] == "ep1" for c in found)


def test_an_agreeing_episode_has_no_conflict():
    direction, graphs = episode(holder="P2", condition="left arm in a sling")
    graphs["SC1"]["graph"]["scene"]["entry"]["characters"].append(
        {"entity_id": "P2", "name": "Eunho", "present": True, "zone": "alley", "posture": "standing",
         "facing": "", "holding": [], "outfit": "", "condition": ""}
    )
    assert rc3_ledger.contradictions([BAG, HURT, OUTFIT], direction, graphs) == []
    assert rc3_ledger.contradictions([], direction, graphs) == []


class Runs:
    def __init__(self, entries=None, raises=False):
        self.entries, self.raises = entries or [], raises

    async def list_series_ledger(self, project_id):
        if self.raises:
            raise RuntimeError("firestore down")
        return self.entries


@pytest.mark.asyncio
async def test_the_direction_checks_its_staging_against_the_series_and_fails_open(monkeypatch):
    direction, graphs = episode()
    approved = [{**BAG, "status": "approved"}, {**HURT, "status": "retired"}]
    monkeypatch.setattr(direction_handler, "get_rc3_run_service", lambda: Runs(approved))
    found = await direction_handler._ledger_conflicts("ep2", direction, graphs)
    assert [c["code"] for c in found] == ["LEDGER_POSSESSION"]  # a retired fact is not checked

    monkeypatch.setattr(direction_handler, "get_rc3_run_service", lambda: Runs(raises=True))
    assert await direction_handler._ledger_conflicts("ep2", direction, graphs) == []
