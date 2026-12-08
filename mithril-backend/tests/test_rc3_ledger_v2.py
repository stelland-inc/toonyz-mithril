"""SA-P4 P4-F.c-3: ledger proposals from the events the verified walk applied (owner decisions QF3-1 to QF3-5).

``rc3_ledger.proposals_from_graphs`` builds every proposal with its v1 code. For a stamped scene, only the events the
engine's verified walk applied may produce one (the ``ledger_events`` reader): a rejected, unanswered or impossible
event never does; an event the owner accepted does, with its ``answerId``, except an accepted ``injure`` or ``heal``
(M98) and an accepted change the walk did not apply (owner decision Option A: world, ability and identity changes).
Cut-time events count. A temporary condition never becomes a proposal (M77). A missing reader, an unreadable
stamp or a scene the engine did not walk fails closed and is never skipped (QF3-3). Stamped proposals carry
``cause.stateModel`` (QF3-4); ``entryId``, value and scope are v1's. The ledger, W4's state sheets, W5's checks and
W8's identity states read the same verified events (QF3-1). Unstamped proposals are byte-identical
(``test_rc3_episode_golden``). Registered only explicitly: nothing registers on import. Offline and $0."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.core import rc3_ledger, rc3_state_refs, story_checks
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot
from tests.test_rc3_state_v2_compile_staging_fa3 import _accept
from tests.test_rc3_state_v2_episode_carry import _ref
from tests.test_rc3_state_v2_episode_integration import CORRUPTIONS
from tests.test_rc3_state_v2_readers import BACKEND, _roundtrip
from tests.test_rc3_state_v2_readers_b2 import _passthrough

SCENE = "S02_MEETING"
MODEL = "rc4.1"
P, ELSEWHERE = ["P1"], ["P9"]  # P9 is not a paragraph of this scene (D10 S1)
BEATS = [{"beat_id": "B1", "text": "The host and the visitor meet by the bed.", "source_refs": ["P1"]}]
BOTH = [{"entity_id": HOST}, {"entity_id": VISITOR}]
ALONE = [{"entity_id": HOST}]
ZONES = {"z_bed": "the narrow bed", "z_hall": "the short hall"}
EPISODE = {"projectId": "proj-2", "runId": "run-2", "directionId": "dir-2"}
VASE = "prop:blue vase"
ACCEPTABLE = ("SH3", "SH5", "SH7", "SH8", "SH9")
# The acceptable events whose accepted result the walk applies (``_force_event``). The accepted world changes (SH8 heal,
# SH9 destroy) are recorded but not applied by the walk, so they never propose (owner decision, Option A).
FORCED = ("SH3", "SH5", "SH7")


@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()
    return sg._V2_READERS


def _prop(pid: str, description: str) -> dict:
    return {"prop_id": pid, "description": description, "zone": "z_bed", "holder": None, "condition": ""}


def _events_scene() -> dict:
    """Every case in one scene: applied, rejected but acceptable, impossible, and events that never propose."""
    return graph(SCENE, [char(HOST, "z_bed", outfit="pyjamas"), char(VISITOR, "z_bed", outfit="dark coat")], [
        shot("SH1", [ev("pick_up", HOST, target="p_cup", refs=P), ev("pick_up", VISITOR, target="p_key", refs=P)],
             kind="scene_change", in_frame=BOTH),
        shot("SH2", [ev("hand_over", HOST, target="p_cup", to=VISITOR, refs=P)], in_frame=BOTH),  # applied
        shot("SH3", [ev("hand_over", VISITOR, target="p_key", to=HOST, refs=ELSEWHERE)], in_frame=BOTH),  # unsourced
        shot("SH4", [ev("hand_over", HOST, target="p_key", to=VISITOR, refs=P)], in_frame=BOTH),  # needs SH3
        shot("SH5", [ev("change_outfit", HOST, outfit="raincoat")], in_frame=BOTH),  # no source
        shot("SH6", [ev("injure", HOST, target=VISITOR, refs=P)], in_frame=BOTH),  # applied
        shot("SH7", [ev("injure", VISITOR, target=HOST, refs=ELSEWHERE)], in_frame=BOTH),  # unsourced
        shot("SH8", [ev("heal", VISITOR, target=VISITOR)], in_frame=BOTH),  # no source
        shot("SH9", [ev("destroy", HOST, target="p_vase")], in_frame=BOTH),  # no source
        shot("SH10", [ev("damage", HOST, target="p_vase", refs=P),
                      ev("set_condition", HOST, refs=P, conditions=[{"text": "soaked", "kind": "temporary"}]),
                      ev("put_down", VISITOR, target="p_cup", refs=P)], in_frame=BOTH),
        shot("SH11", in_frame=BOTH),
    ], props=[_prop("p_cup", "a chipped cup"), _prop("p_key", "a brass key"), _prop("p_vase", "a blue vase")],
        zones=ZONES)


# What each reading proposes from ``_events_scene`` (world facts on): (shot, entity, attribute, value).
STAGED = [("SH2", VISITOR, "possession", "a chipped cup"), ("SH3", HOST, "possession", "a brass key"),
          ("SH4", VISITOR, "possession", "a brass key"), ("SH5", HOST, "outfit", "raincoat"),
          ("SH6", VISITOR, "condition", "injured"), ("SH7", HOST, "condition", "injured"),
          ("SH8", VISITOR, "condition", "healed"), ("SH9", VASE, "item_condition", "destroyed"),
          ("SH10", VASE, "item_condition", "damaged")]
VERIFIED = [("SH2", VISITOR, "possession", "a chipped cup"), ("SH6", VISITOR, "condition", "injured"),
            ("SH10", VASE, "item_condition", "damaged")]
ACCEPTED = [("SH2", VISITOR, "possession", "a chipped cup"), ("SH3", HOST, "possession", "a brass key"),
            ("SH4", VISITOR, "possession", "a brass key"), ("SH5", HOST, "outfit", "raincoat"),
            ("SH6", VISITOR, "condition", "injured"), ("SH10", VASE, "item_condition", "damaged")]


def _stamp(g: dict, answers: dict | None = None) -> tuple[dict, dict]:
    scene = {**s.scene_input(g, SCENE, release="all", with_room=False, with_beats=False), "beats": BEATS}
    res = v2.evaluate_scene(scene, None, answers=answers)
    return v2.scene_record(g, res)["graph"], res


def _item(res: dict, shot_id: str) -> dict:
    return next(i for i in res["reviewItems"] if i.get("kind") == "event" and i.get("shot") == shot_id)


def _answers(res: dict, *shot_ids: str) -> dict:
    records = [_accept(_item(res, shot_id)) for shot_id in shot_ids]
    return {r["itemId"]: r for r in records}


def _direction(*scenes: tuple[str, dict]) -> dict:
    return {"shots": [{"scene_id": sid, "shot_id": x["shot_id"]} for sid, g in scenes for x in g["scene"]["shots"]]}


def _proposals(*scenes: tuple[str, dict], world: bool = True, **kw) -> list[dict]:
    graphs = {sid: {"graph": g} for sid, g in scenes}
    return rc3_ledger.proposals_from_graphs(_direction(*scenes), graphs, dict(EPISODE), world=world, **kw)


def _what(proposals: list[dict]) -> list[tuple]:
    return [(p["validFrom"]["shotId"], p["entityId"], p["attribute"], p["value"]) for p in proposals]


def _unmarked(proposals: list[dict]) -> list[dict]:
    """A stamped proposal without its QF3-4 marker: what v1 would have built for the same event."""
    out = []
    for p in proposals:
        assert p["cause"]["stateModel"] == MODEL and "answerId" not in p["cause"]
        out.append({**p, "cause": {k: v for k, v in p["cause"].items() if k != "stateModel"}})
    return out


def _forbid_v2(monkeypatch) -> None:
    def boom(*a, **k):
        raise AssertionError("v2 reached for a graph it must not read")
    monkeypatch.setattr(sg, "_v2", boom)


# --- which events propose ---------------------------------------------------------------------------------------------


def test_rejected_unanswered_and_impossible_events_never_propose(registered):
    g = _events_scene()
    stamped, res = _stamp(g)
    rules = {i["shot"]: set(i["rules"]) for i in res["reviewItems"] if i.get("kind") == "event"}
    assert rules == {"SH3": {"CHANGE_WITHOUT_SOURCE"}, "SH4": {"NOT_HOLDING"}, "SH5": {"OUTFIT_WITHOUT_SOURCE"},
                     "SH7": {"CHANGE_WITHOUT_SOURCE"}, "SH8": {"WORLD_CHANGE_WITHOUT_SOURCE"},
                     "SH9": {"WORLD_CHANGE_WITHOUT_SOURCE"}}
    assert _what(_proposals((SCENE, stamped))) == VERIFIED
    assert _what(_proposals((SCENE, stamped), world=False)) == [VERIFIED[0], VERIFIED[1]]
    # v1, over the same staging, proposes whatever staging wrote (the F.c investigation's probe 5).
    assert _what(_proposals((SCENE, g))) == STAGED


def test_an_event_the_owner_accepted_proposes_with_its_answer(registered):
    g = _events_scene()
    _, res = _stamp(g)
    answers = _answers(res, *FORCED)
    stamped, after = _stamp(g, answers)
    out = _proposals((SCENE, stamped))
    assert _what(out) == ACCEPTED
    answer_of = {_item(res, sid)["id"]: sid for sid in FORCED}
    by_shot = {answer_of[r["itemId"]]: r["answerId"] for r in answers.values()}
    for p in out:
        shot_id = p["validFrom"]["shotId"]
        assert p["cause"]["stateModel"] == MODEL
        if shot_id in ("SH3", "SH5"):
            assert p["cause"]["answerId"] == by_shot[shot_id]
        else:
            assert "answerId" not in p["cause"]  # applied without an answer (SH4 once SH3 is accepted)
    assert {i["shot"] for i in after["reviewItems"] if i.get("kind") == "event" and i["open"]} == {"SH8", "SH9"}


def test_m98_an_accepted_injury_or_healing_is_never_proposed(registered):
    g = _events_scene()
    _, res = _stamp(g)
    stamped, _ = _stamp(g, _answers(res, "SH7", "SH8"))
    exit_state = v2.effective_states(stamped)[1]
    # The walk applied the accepted injury (the host is hurt, provenance owner): it is still not proposed.
    assert [p["text"] for p in exit_state["characters"][HOST]["conditions"] if p["kind"] == "physical"] == ["injured"]
    assert exit_state["prov"]["event:SH7:0"]["provenance"] == "owner"
    conditions = [x for x in _what(_proposals((SCENE, stamped))) if x[2] == "condition"]
    assert conditions == [("SH6", VISITOR, "condition", "injured")]  # the sourced injury only
    assert [e for e in v2.ledger_events_v2(stamped) if e[0] in (6, 7)] == []


def test_option_a_an_accepted_destroy_or_heal_the_walk_did_not_apply_is_never_proposed(registered):
    """Owner decision (Option A): ``_force_event`` forces no world verb, so the owner's ``accept_staged`` on an unsourced
    destroy or heal closes the item and records provenance ``owner`` while the verified state is unchanged. Acceptance
    alone is not evidence of an applied change: neither proposes, and W4/W5 never see the destroyed vase."""
    g = _events_scene()
    _, res = _stamp(g)
    stamped, after = _stamp(g, _answers(res, *ACCEPTABLE))
    states, exit_state = v2.effective_states(stamped)
    for shot_id, index in (("SH8", 7), ("SH9", 8)):
        assert not _item(after, shot_id)["open"]
        assert exit_state["prov"][f"event:{shot_id}:0"]["provenance"] == "owner"
        assert not [e for e in v2.ledger_events_v2(stamped) if e[0] == index]
    assert states[9]["props"]["p_vase"]["condition"] == ""  # the walk did not destroy the vase
    assert [p["text"] for p in exit_state["characters"][VISITOR]["conditions"] if p["kind"] == "physical"] == ["injured"]
    out = _proposals((SCENE, stamped))
    assert _what(out) == ACCEPTED  # no "destroyed", no "healed"
    assert {p["validFrom"]["shotId"] for p in out if "answerId" in p["cause"]} == {"SH3", "SH5"}
    graphs = {SCENE: {"graph": stamped}}
    assert story_checks._destroyed_before(_direction((SCENE, stamped)), graphs, None, None, frozenset()) == []
    vase = [{"asset_id": "a_vase", "kind": "prop", "description": "a blue vase"}]
    facts = rc3_state_refs.asset_facts(_vase_direction(stamped), graphs, None, None, vase)
    assert "SH10" not in facts and facts["SH11"]["a_vase"][0]["value"] == "damaged"


def _one_change(event: dict, *, injured: bool = False) -> dict:
    """One unsourced change in SH2 (after a sourced injury in SH1 when ``heal`` needs one)."""
    first = [ev("injure", VISITOR, target=HOST, refs=P)] if injured else []
    return graph(SCENE, [char(HOST, "z_bed"), char(VISITOR, "z_bed")], [
        shot("SH1", first, kind="scene_change", in_frame=BOTH),
        shot("SH2", [event], in_frame=BOTH),
    ], props=[_prop("p_vase", "a blue vase")], zones=ZONES)


UNAPPLIED = {
    "destroy": dict(event=ev("destroy", HOST, target="p_vase")),
    "damage": dict(event=ev("damage", HOST, target="p_vase")),
    "repair": dict(event=ev("repair", HOST, target="p_vase")),
    "heal": dict(event=ev("heal", HOST, target=HOST), injured=True),
    "change_hair": dict(event=ev("change_hair", HOST, detail="short hair")),
    "burn": dict(event=ev("burn", HOST)),
    "extinguish": dict(event=ev("extinguish", HOST)),
    "flood": dict(event=ev("flood", HOST)),
    "lose_ability": dict(event=ev("lose_ability", HOST, detail="flight")),
    "gain_ability": dict(event=ev("gain_ability", HOST, detail="flight")),
    "switch_identity": dict(event=ev("switch_identity", HOST, detail="the masked form")),
    "transform": dict(event=ev("transform", HOST, detail="wolf form")),
}


@pytest.mark.parametrize("verb", sorted(UNAPPLIED))
def test_option_a_no_accepted_world_ability_or_identity_change_is_proposed(verb, registered):
    case = UNAPPLIED[verb]
    g = _one_change(case["event"], injured=case.get("injured", False))
    locations = {SCENE: "L_ROOM"}
    assert [x for x in _what(_proposals((SCENE, g), locations=locations)) if x[0] == "SH2"]  # v1 proposes it, as staged
    unanswered, res = _stamp(g)
    item = _item(res, "SH2")
    assert item["rules"] == ["WORLD_CHANGE_WITHOUT_SOURCE"] and "accept_staged" in item["answers"]
    accepted, after = _stamp(g, _answers(res, "SH2"))
    assert not _item(after, "SH2")["open"]

    def unprovenanced(graph_):
        exit_state = dict(v2.effective_states(graph_)[1])
        exit_state.pop("prov", None)
        return exit_state
    assert unprovenanced(accepted) == unprovenanced(unanswered)  # the walk applied nothing
    assert v2.effective_states(accepted)[1]["prov"]["event:SH2:0"]["provenance"] == "owner"  # but recorded the answer
    assert not [e for e in v2.ledger_events_v2(accepted) if e[0] == 1]
    assert not [p for p in _proposals((SCENE, accepted), locations=locations) if p["validFrom"]["shotId"] == "SH2"]


def test_the_excluded_verbs_are_exactly_the_ones_the_walk_does_not_force(registered):
    """Guard for Option A: if the engine ever forces a world, ability or identity change, this fails and the exclusion
    must be revisited (with the owner) rather than silently dropping applied changes."""
    g = _events_scene()
    stamped, _ = _stamp(g)
    states, _ = v2.effective_states(stamped)
    geo = v2.reader_context(stamped)["geo"]
    for verb in sorted(v2._NOT_APPLIED_WHEN_ACCEPTED):
        event = ev(verb, HOST, target="p_vase" if verb in ("damage", "destroy", "repair") else None, detail="x")
        assert v2._force_event(states[9], event, geo, "SH10", 0) == states[9], verb
    # The proposing verbs the walk does force change the state when accepted.
    forced = {"hand_over": (2, ev("hand_over", VISITOR, target="p_key", to=HOST)),
              "change_outfit": (4, ev("change_outfit", HOST, outfit="raincoat")),
              "injure": (6, ev("injure", VISITOR, target=HOST))}
    for verb, (index, event) in forced.items():
        assert v2._force_event(states[index], event, geo, f"SH{index + 1}", 0) != states[index], verb
    assert v2._NOT_APPLIED_WHEN_ACCEPTED == set(sg.WORLD_VERBS) | set(sg.ABILITY_VERBS) | set(sg.IDENTITY_VERBS)
    assert not v2._NOT_APPLIED_WHEN_ACCEPTED & {"hand_over", "change_outfit", "injure"}


def test_ownership_transfers_follow_the_verified_holder(registered):
    g = _events_scene()
    stamped, res = _stamp(g)

    def possession(graph_):
        return [x for x in _what(_proposals((SCENE, graph_))) if x[2] == "possession"]
    assert possession(stamped) == [("SH2", VISITOR, "possession", "a chipped cup")]  # SH4: the host holds no key
    accepted, _ = _stamp(g, _answers(res, "SH3"))
    assert possession(accepted) == [("SH2", VISITOR, "possession", "a chipped cup"),
                                    ("SH3", HOST, "possession", "a brass key"),
                                    ("SH4", VISITOR, "possession", "a brass key")]
    # An accept written for the impossible hand-over is refused by the walk, and never proposes.
    impossible, outfit = _item(res, "SH4"), _item(res, "SH5")
    assert "accept_staged" not in impossible["answers"]
    forged = {**_accept(outfit), "itemId": impossible["id"], "stagedValue": impossible.get("staged"),
              "inheritedValue": impossible.get("inherited")}
    tampered, _ = _stamp(g, {impossible["id"]: forged})
    assert impossible["id"] in tampered["stamp"]["reader"]["answers"]
    assert possession(tampered) == [("SH2", VISITOR, "possession", "a chipped cup")]


@pytest.mark.parametrize("answer", ["keep_inherited", "restage"])
def test_any_other_answer_leaves_the_event_unapplied(answer, registered):
    g = _events_scene()
    _, res = _stamp(g)
    records = {}
    for shot_id in ACCEPTABLE:
        r = v2.build_answer_record(_item(res, shot_id), answer, reason="the owner checked the source",
                                   by={"uid": "owner-1"}, at="2026-11-16T10:00:00Z", direction_digest="d")
        records[r["itemId"]] = r
    stamped, _ = _stamp(g, records)
    assert _what(_proposals((SCENE, stamped))) == VERIFIED


def test_a_cut_time_change_is_applied_at_the_cut_and_proposes(registered):
    g = graph(SCENE, [char(HOST, "z_bed", outfit="pyjamas")], [
        shot("SH1", kind="scene_change", in_frame=ALONE),
        shot("SH2", [ev("change_outfit", HOST, refs=P, outfit="day clothes"), ev("sit", HOST, refs=P)],
             kind="time_skip", in_frame=ALONE),
        shot("SH3", [ev("change_outfit", HOST, outfit="nightwear"), ev("stand", HOST, refs=P)], kind="time_skip",
             in_frame=ALONE),
    ], zones=ZONES)
    stamped, _ = _stamp(g)
    assert _what(_proposals((SCENE, stamped))) == [("SH2", HOST, "outfit", "day clothes")]
    assert _what(_proposals((SCENE, g))) == [("SH2", HOST, "outfit", "day clothes"), ("SH3", HOST, "outfit", "nightwear")]
    assert v2.ledger_events_v2(stamped) == [(1, 0, None), (1, 1, None), (2, 1, None)]
    # "In this shot" leaves the cut-time change out (it is the first frame); the ledger does not.
    sh2 = stamped["scene"]["shots"][1]
    assert [j for j, _ in v2._applied_events(stamped, v2.reader_context(stamped), sh2)] == [1]


def _conditions_scene() -> dict:
    return graph(SCENE, [char(HOST, "z_bed")], [
        shot("SH1", kind="scene_change", in_frame=ALONE),
        shot("SH2", [ev("set_condition", HOST, refs=P, conditions=[
            {"text": "soaked", "kind": "temporary", "until": "time_skip"},
            {"text": "groggy", "kind": "temporary", "until": "action"}])], in_frame=ALONE),
        shot("SH3", [ev("set_condition", HOST, refs=P, conditions=[{"text": "a cut on the arm", "kind": "physical"}])],
             in_frame=ALONE),
    ], zones=ZONES)


def _accept_all(g: dict) -> tuple[dict, dict]:
    _, res = _stamp(g)
    records = [_accept(i) for i in res["reviewItems"] if i["open"] and "accept_staged" in i["answers"]]
    return _stamp(g, {r["itemId"]: r for r in records})


def test_m77_no_temporary_condition_is_ever_proposed(registered):
    for g in (_conditions_scene(), _events_scene()):
        for stamped, _ in (_stamp(g), _accept_all(g)):
            for world in (False, True):
                out = _proposals((SCENE, stamped), world=world)
                assert all(p["cause"]["verb"] in ("injure", "heal") for p in out if p["attribute"] == "condition")
                assert all(p.get("permanence") != "temporary" for p in out)
                assert not [p for p in out if p["cause"]["verb"] == "set_condition"]
    conditions_only, _ = _accept_all(_conditions_scene())
    assert _proposals((SCENE, conditions_only)) == [] and _proposals((SCENE, _conditions_scene())) == []


def test_putting_things_down_or_away_never_proposes(registered):
    g = _events_scene()
    for graph_ in (g, _stamp(g)[0], _accept_all(g)[0]):
        assert not [p for p in _proposals((SCENE, graph_)) if p["cause"]["verb"] in ("pick_up", "put_down")]


# --- v1 parity: the proposal is built by the same code ----------------------------------------------------------------


def _clean_scene() -> dict:
    """Every proposing verb, each applied: the stamped and the unstamped readings must agree."""
    return graph(SCENE, [char(HOST, "z_bed", outfit="pyjamas"), char(VISITOR, "z_bed")], [
        shot("SH1", [ev("pick_up", HOST, target="p_cup", refs=P)], kind="scene_change", in_frame=BOTH),
        shot("SH2", [ev("hand_over", HOST, target="p_cup", to=VISITOR, refs=P),
                     ev("change_outfit", HOST, refs=P, outfit="raincoat")], in_frame=BOTH),
        shot("SH3", [ev("injure", HOST, target=VISITOR, refs=P),
                     ev("heal", VISITOR, target=VISITOR, refs=P, detail="injured")], in_frame=BOTH),
        shot("SH4", [ev("damage", HOST, target="p_vase", refs=P), ev("burn", HOST, refs=P),
                     ev("change_hair", HOST, refs=P, detail="short hair"),
                     ev("lose_ability", HOST, refs=P, detail="flight"),
                     ev("transform", HOST, refs=P, detail="wolf form")], in_frame=BOTH),
    ], props=[_prop("p_cup", "a chipped cup"), _prop("p_vase", "a blue vase")], zones=ZONES)


@pytest.mark.parametrize("world", [False, True])
def test_when_every_event_applies_a_stamped_scene_proposes_exactly_what_v1_does(world, registered):
    g = _clean_scene()
    stamped, res = _stamp(g)
    assert [i for i in res["reviewItems"] if i.get("kind") == "event"] == []
    locations = {SCENE: "L_ROOM"} if world else None
    twin = _proposals((SCENE, g), world=world, locations=locations)
    assert _unmarked(_proposals((SCENE, stamped), world=world, locations=locations)) == twin
    assert len(twin) == (9 if world else 3)


def test_ref_s02_s03_propose_as_v1_does(registered):
    s02, s03, _ = _ref()
    stamped = _proposals(("S02_MEETING", s02), ("S03_WARNING", s03))
    assert stamped and _unmarked(stamped) == _proposals(("S02_MEETING", s.ref_s02()), ("S03_WARNING", s.ref_s03()))


# --- mixed episodes, skips and errors -------------------------------------------------------------------------------


def test_a_mixed_episode_reads_each_scene_by_its_own_model(registered):
    plain = _events_scene()
    stamped, _ = _stamp(_events_scene())
    out = _proposals(("S01_PLAIN", plain), (SCENE, stamped))
    first = [p for p in out if p["validFrom"]["sceneId"] == "S01_PLAIN"]
    second = [p for p in out if p["validFrom"]["sceneId"] == SCENE]
    assert first == _proposals(("S01_PLAIN", plain)) and _what(first) == STAGED  # v1, as staged: no marker
    assert all("stateModel" not in p["cause"] for p in first)
    assert _what(second) == VERIFIED and all(p["cause"]["stateModel"] == MODEL for p in second)


def test_unstamped_scenes_never_reach_v2(monkeypatch):
    g = _events_scene()
    before = _proposals((SCENE, g))
    _forbid_v2(monkeypatch)
    assert _proposals((SCENE, g)) == before and all("stateModel" not in p["cause"] for p in before)


def test_skipped_and_errored_stamped_scenes_propose_nothing_and_are_never_read(registered, monkeypatch):
    stamped, _ = _stamp(_events_scene())
    _forbid_v2(monkeypatch)
    assert _proposals((SCENE, stamped), skip={SCENE}) == []  # W1: off the main timeline
    graphs = {SCENE: {"graph": stamped, "error": "staging failed"}}
    assert rc3_ledger.proposals_from_graphs(_direction((SCENE, stamped)), graphs, dict(EPISODE), world=True) == []


# --- the other consumers read the same verified events (QF3-1) ------------------------------------------------------


def _vase_direction(g: dict) -> dict:
    return {"shots": [{"scene_id": SCENE, "shot_id": x["shot_id"], "asset_ids": ["a_vase"]} for x in g["scene"]["shots"]]}


def test_w4_state_sheets_and_w5_checks_read_only_the_verified_events(registered):
    g = _events_scene()
    rejected, _ = _stamp(g)
    vase = [{"asset_id": "a_vase", "kind": "prop", "description": "a blue vase"}]

    def destroyed(graph_):
        return story_checks._destroyed_before(_direction((SCENE, graph_)), {SCENE: {"graph": graph_}}, None, None,
                                              frozenset())

    def at(graph_, shot_id):
        facts = rc3_state_refs.asset_facts(_vase_direction(graph_), {SCENE: {"graph": graph_}}, None, None, vase)
        return [(f["attribute"], f["value"]) for f in facts.get(shot_id, {}).get("a_vase", [])]

    # v1 reads staging's rejected destroy as a lasting fact; the stamped scene does not.
    assert destroyed(g) == [(8, "blue vase")] and at(g, "SH10") == [("item_condition", "destroyed")]
    assert destroyed(rejected) == [] and at(rejected, "SH10") == []
    # The applied, sourced damage reaches the sheet from the next shot on, in both readings.
    assert at(rejected, "SH11") == at(g, "SH11") == [("item_condition", "damaged")]


def test_ledger_contradictions_read_the_verified_entry(registered):
    g = graph(SCENE, [char(HOST, "z_bed", conditions=[{"text": "injured", "kind": "physical"}])],
              [shot("SH1", kind="scene_change", in_frame=ALONE)], zones=ZONES)
    unproven, res = _stamp(g)
    item = next(i for i in res["reviewItems"] if "PHYSICAL_WITHOUT_EVIDENCE" in i["rules"])
    owned, _ = _stamp(g, {r["itemId"]: r for r in [_accept(item)]})
    fact = {"entryId": "e-1", "projectId": "proj-1", "entityId": HOST, "name": HOST, "attribute": "condition",
            "value": "injured", "scope": "arc"}

    def codes(graph_):
        return [c["code"] for c in rc3_ledger.contradictions([fact], _direction((SCENE, graph_)), {SCENE: {"graph": graph_}})]
    assert codes(unproven) == ["LEDGER_CONDITION"]  # the engine refused staging's unproven injury: surfaced
    assert codes(owned) == []  # accepted by the owner (provenance owner): the entry shows it


# --- fail closed (QF3-3) --------------------------------------------------------------------------------------------


def test_before_registration_every_consumer_fails_closed_on_a_stamped_scene(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    stamped, _ = _stamp(_events_scene())
    graphs = {SCENE: {"graph": stamped}}
    reads = [lambda: _proposals((SCENE, stamped)),
             lambda: story_checks._destroyed_before(_direction((SCENE, stamped)), graphs, None, None, frozenset()),
             lambda: rc3_state_refs.asset_facts(_vase_direction(stamped), graphs, None, None, [])]
    for read in reads:
        with pytest.raises(sg.StampedGraphError):
            read()


def test_the_ledger_events_reader_is_required_even_with_every_other_reader_registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers([n for n in sorted(v2._READERS) if n != "ledger_events"])
    stamped, _ = _stamp(_events_scene())
    with pytest.raises(sg.StampedGraphError, match="ledger_events"):
        _proposals((SCENE, stamped))


@pytest.mark.parametrize("corruption", sorted(CORRUPTIONS))
def test_a_malformed_or_tampered_stamp_fails_closed(corruption, registered):
    stamped, _ = _stamp(_events_scene())
    CORRUPTIONS[corruption](stamped)
    with pytest.raises(sg.StampedGraphError):
        _proposals((SCENE, stamped))
    with pytest.raises(sg.StampedGraphError):
        v2.ledger_events_v2(stamped)


@pytest.mark.parametrize("kind", ["ENGINE_ERROR", "ROOM_UNAVAILABLE"])
def test_a_scene_the_engine_did_not_walk_fails_the_episode_closed_and_is_never_skipped(kind, registered, monkeypatch):
    s02, _, episode = _ref()
    unwalked = v2.scene_record(s.ref_s03(), _passthrough(kind, episode["scenes"][0]["effectiveExit"],
                                                         monkeypatch))["graph"]
    assert _proposals(("S02_MEETING", s02))  # the walked scene alone proposes
    with pytest.raises(sg.StampedGraphError, match="ledger events"):
        _proposals(("S02_MEETING", s02), ("S03_WARNING", unwalked))
    with pytest.raises(sg.StampedGraphError, match="ledger events"):
        v2.ledger_events_v2(unwalked)


# --- the reader --------------------------------------------------------------------------------------------------------


def test_the_reader_follows_the_evaluation_s_own_items_and_answers(registered):
    g = _events_scene()
    _, res = _stamp(g)
    answers = _answers(res, *ACCEPTABLE)
    unapplied = {"injure", "heal", *sg.WORLD_VERBS, *sg.ABILITY_VERBS, *sg.IDENTITY_VERBS}
    for stamped, after in (_stamp(g), _stamp(g, answers)):
        open_ = {(i["shot"], i["eventIndex"]) for i in after["reviewItems"] if i.get("kind") == "event" and i["open"]}
        accepted = {(i["shot"], i["eventIndex"]): answers[i["id"]]["answerId"] for i in after["reviewItems"]
                    if i.get("kind") == "event" and not i["open"] and i["id"] in answers}
        expected = []
        for i, x in enumerate(stamped["scene"]["shots"]):
            for j, event in enumerate(x["events"]):
                key = (x["shot_id"], j)
                if key in open_ or (key in accepted and event["verb"] in unapplied):
                    continue
                expected.append((i, j, accepted.get(key)))
        assert v2.ledger_events_v2(stamped) == expected


def test_a_stamp_reads_the_same_after_json(registered):
    g = _events_scene()
    _, res = _stamp(g)
    stamped, _ = _stamp(g, _answers(res, *FORCED))
    assert _proposals((SCENE, _roundtrip(stamped))) == _proposals((SCENE, stamped))
    assert v2.ledger_events_v2(_roundtrip(stamped)) == v2.ledger_events_v2(stamped)


# --- isolation: explicit registration is not production activation ------------------------------------------------------


def test_the_registry_has_the_ledger_events_and_one_reader_alone_opens_nothing_else(monkeypatch):
    assert v2._READERS["ledger_events"] is v2.ledger_events_v2 and len(v2._READERS) == 18  # 18 with CD-105's handoff_facts
    monkeypatch.setattr(sg, "_V2_READERS", {})
    assert v2.register_readers(["ledger_events"]) == ["ledger_events"]
    stamped, _ = _stamp(_events_scene())
    assert sg._v2("ledger_events", stamped)
    for read in (lambda: sg.walk(stamped), lambda: sg.initial_state(stamped), lambda: _proposals((SCENE, stamped))):
        with pytest.raises(sg.StampedGraphError):
            read()


def test_a_fresh_process_registers_nothing_and_stamped_proposals_fail_closed():
    code = (
        "import app.core.rc3_state_v2 as v2, app.core.rc3_scene_graph as sg, app.core.rc3_ledger\n"
        "import app.core.story_checks, app.core.rc3_state_refs\n"
        "import app.workers.handlers.rc3_cut_generation, app.workers.handlers.rc3_direction_generation\n"
        "from tests import test_rc3_ledger_v2 as t\n"
        "assert sg._V2_READERS == {}, sg._V2_READERS\n"
        "stamped, _ = t._stamp(t._events_scene())\n"
        "try:\n"
        "    t._proposals((t.SCENE, stamped))\n"
        "except sg.StampedGraphError:\n"
        "    pass\n"
        "else:\n"
        "    raise SystemExit('stamped proposals were read without registration')\n"
        "assert sg._V2_READERS == {}\n"
        "print('isolated')\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, check=False,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert done.returncode == 0 and done.stdout.strip() == "isolated", (done.stdout, done.stderr)


def test_rc3_ledger_reaches_v2_only_through_the_registry_and_only_for_a_stamped_graph():
    source = Path(rc3_ledger.__file__).read_text()
    tree = ast.parse(source)
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
        {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not any(str(m).endswith("rc3_state_v2") for m in imported)
    for name in ("register_v2_reader", "register_readers", "_V2_READERS"):
        assert name not in source
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and isinstance(n.func.value, ast.Name) and n.func.value.id == "sg" and n.func.attr == "_v2"]
    assert len(calls) == 1 and calls[0].args[0].value == "ledger_events"
    function = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and calls[0] in list(ast.walk(n)))
    guard = next(n for n in function.body if isinstance(n, ast.If))
    assert ast.unparse(guard.test) == "not sg._stamped(graph)" and isinstance(guard.body[-1], ast.Return)
    call_at = next(k for k, n in enumerate(function.body) if calls[0] in list(ast.walk(n)))
    assert function.body.index(guard) < call_at


def test_stamped_proposals_do_not_depend_on_the_hash_seed():
    code = (
        "import json, hashlib\n"
        "import app.core.rc3_state_v2 as v2\n"
        "from tests import test_rc3_ledger_v2 as t\n"
        "v2.register_readers()\n"
        "g = t._events_scene()\n"
        "_, res = t._stamp(g)\n"
        "stamped, _ = t._stamp(g, t._answers(res, *t.FORCED))\n"
        "out = [t._proposals((t.SCENE, stamped)), t._proposals((t.SCENE, t._stamp(g)[0])), v2.ledger_events_v2(stamped)]\n"
        "print(hashlib.sha256(json.dumps(out, sort_keys=True).encode()).hexdigest())\n"
    )
    digests = set()
    for seed in ("0", "1", "4242"):
        done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, check=False,
                              env={**os.environ, "PYTHONHASHSEED": seed, "PYTHONDONTWRITEBYTECODE": "1"})
        assert done.returncode == 0, done.stderr
        digests.add(done.stdout.strip())
    assert len(digests) == 1


def test_the_proposal_ids_values_and_scopes_are_v1_s_for_the_same_event(registered):
    """QF3-4: the marker is the only difference: ``entryId`` hashes the same parts as v1's."""
    g = _clean_scene()
    stamped, _ = _stamp(g)
    for v1, v2_ in zip(_proposals((SCENE, g)), _proposals((SCENE, stamped)), strict=True):
        assert {k: v1[k] for k in ("entryId", "entityId", "value", "scope", "validFrom", "status")} == \
            {k: v2_[k] for k in ("entryId", "entityId", "value", "scope", "validFrom", "status")}
