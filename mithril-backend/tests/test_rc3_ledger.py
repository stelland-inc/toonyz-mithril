"""Batch 14, intent rc3-lasting-facts-have-no-ledger: ledger proposals from the scene graphs."""

import pytest

from app.core import rc3_ledger
from app.workers.handlers import rc3_cut_generation as cut_handler
from tests import test_rc3_cut_handler as cut_tests
from tests.test_rc3_staging import staging_reply

EPISODE = {"projectId": "ep1", "runId": "run-1", "directionId": "dir-1"}


def graphs():
    g = staging_reply("SC1", ("SH1", "SH2"), events={
        "SH1": [{"verb": "change_outfit", "actor": "P1", "target": None, "to": None, "outfit": "school uniform.",
                 "source_refs": ["P0003"]}],
        "SH2": [
            {"verb": "hand_over", "actor": "P1", "target": "bag", "to": "P2", "outfit": None, "source_refs": []},
            {"verb": "injure", "actor": "P1", "target": "P2", "to": None, "outfit": None, "source_refs": []},
            {"verb": "open", "actor": "P1", "target": "back_door", "to": None, "outfit": None, "source_refs": []},
        ],
    })
    g["scene"]["entry"]["characters"].append(
        {"entity_id": "P2", "name": "Eunho", "present": True, "zone": "alley", "posture": "standing",
         "facing": "", "holding": [], "outfit": "", "condition": ""}
    )
    g["scene"]["entry"]["props"] = [{"prop_id": "bag", "description": "a school bag", "holder": "P1", "zone": None,
                                     "condition": ""}]
    failed = staging_reply("SC2", ("SH3",))
    return {"SC1": {"graph": g, "violations": [], "error": None}, "SC2": {"graph": failed, "violations": [], "error": "x"}}


DIRECTION = {"shots": [{"shot_id": "SH1", "scene_id": "SC1"}, {"shot_id": "SH2", "scene_id": "SC1"},
                       {"shot_id": "SH3", "scene_id": "SC2"}]}


def test_code_proposes_outfit_possession_and_injury_facts_and_nothing_else():
    out = rc3_ledger.proposals_from_graphs(DIRECTION, graphs(), EPISODE)
    assert [(e["name"], e["attribute"], e["value"], e["scope"], e["validFrom"]["shotId"]) for e in out] == [
        ("Mira", "outfit", "school uniform", "scene", "SH1"),
        ("Eunho", "possession", "a school bag", "series", "SH2"),
        ("Eunho", "condition", "injured", "arc", "SH2"),
    ]
    assert all(e["status"] == "proposed" and e["episode"] == EPISODE for e in out)
    assert out[0]["cause"] == {"verb": "change_outfit", "sourceRefs": ["P0003"]}
    again = rc3_ledger.proposals_from_graphs(DIRECTION, graphs(), EPISODE)
    assert [e["entryId"] for e in again] == [e["entryId"] for e in out]  # stable: a re-cut adds nothing
    assert len({e["entryId"] for e in out}) == 3


def test_only_approved_entries_reach_the_next_episode():
    entries = [{**e, "status": s} for e, s in zip(rc3_ledger.proposals_from_graphs(DIRECTION, graphs(), EPISODE),
                                                ("approved", "retired", "proposed"), strict=True)]
    assert rc3_ledger.approved_facts(entries) == [
        {"entryId": entries[0]["entryId"], "entityId": "P1", "name": "Mira", "attribute": "outfit",
         "value": "school uniform", "scope": "scene", "validFrom": {"sceneId": "SC1", "shotId": "SH1"}}
    ]


@pytest.mark.asyncio
async def test_a_completed_cut_proposes_the_ledger_entries(monkeypatch):
    cut_env = cut_tests.env.__wrapped__(monkeypatch)
    added = []

    async def get_direction(*ids):
        return {"direction": DIRECTION, "directionDigest": "dd", "sceneGraphDigest": "dd", "sceneGraphs": graphs()}

    async def set_end_state(project_id, state):
        return None

    async def add(project_id, entries):
        added.append((project_id, entries))
        return len(entries)

    cut_env.runs.get_direction = get_direction
    cut_env.runs.set_project_rc3_end_state = set_end_state
    cut_env.runs.add_ledger_proposals = add
    settings = cut_handler.get_settings()
    monkeypatch.setattr(settings, "rc3_carry_forward_enabled", True)
    monkeypatch.setattr(settings, "rc3_scene_graph_enabled", True)
    cut_env.install(cut_tests.make_job([cut_tests.item("SH1")]))

    await cut_handler.process_rc3_cut("cut-1234567890")
    (project_id, entries), = added
    assert project_id == cut_env.job.project_id and len(entries) == 3
    assert cut_env.runs.cut()["status"] == "completed"
