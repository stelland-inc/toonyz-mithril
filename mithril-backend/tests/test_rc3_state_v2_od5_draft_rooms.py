"""RC4 SA-P4 P4-E E2: OD-5 on constrained (stamped) stagings (owner decisions OD-5, Q15, PE-15). Acceptance E-AC5 and
AC-10's OD-5 part.

OD-5: on a draft (unapproved) room, the state-integrity invariants (SA-D3; Q15: the engine's ``INTEGRITY`` set) keep
their S2 review start; every other finding stays capped at warn; the cap never weakens SA-D10 S2, OD-3's exclusions,
SA-S5 or OD-1; and constrained staging still runs on draft rooms. The code already does this, and these tests pin it
(PE-15: tests only, ``derive_room`` unchanged): the Bible read returns rooms of any approval state; the room's approval
reaches staging's ``room_context`` and nothing else; the engine never reads it, so an integrity finding gates on a
draft room exactly as on an approved one, and every other v2 finding is record level (below warn). The v1 S0 summary,
with its block levels, is skipped on the v4 path (``test_rc3_direction_v4.test_the_s0_monitor_is_skipped_on_v4``).
Offline and $0: synthetic rooms and replies, a fake staging call and a fake Bible store."""

from __future__ import annotations

import copy
import json

import pytest

from app.core import rc3_continuity_calibration as cal
from app.core import rc3_scene_graph as sg
from app.core import rc3_staging
from app.core import rc3_state_v2 as v2
from app.services.rc3_background_bible import BibleStore
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot
from tests.test_rc3_staging_v4_chain import PLACE, ROOMS, Calls, _bad_s03, _direction, _script

APPROVALS = ("draft", "approved", None)
PHONE = "I_HOST_PHONE"
EVERY_DEMOTABLE = dict.fromkeys(cal.DEMOTABLE, cal.S1)


def canon(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def room(approval):
    out = copy.deepcopy(s.bible_room())
    out["approval"] = approval
    return out


def _prop(holder, zone):
    return {"prop_id": PHONE, "description": "the host's phone", "zone": zone, "holder": holder, "condition": ""}


def episode(approval):
    """A continuous S03 that departs from S02 (zone, posture, presence, the held phone, facing), with an unsourced
    pick-up and a move into an unmapped zone, on a room of the given approval state."""
    geo = v2.derive_room(room(approval))
    first = graph("S02_MEETING", [char(HOST, "z_desk", posture="sitting"), char(VISITOR, None, present=False)],
                  [shot("S1_SH1")], props=[_prop(HOST, None)])
    second = graph("S03_WARNING",
                   [char(HOST, "z_window", posture="standing", facing="the door"), char(VISITOR, "z_door", present=True)],
                   [shot("S2_SH1", [ev("pick_up", HOST, target=PHONE)]),
                    shot("S2_SH2", [ev("move", HOST, to="z_nowhere", refs=["P0074"])])],
                   props=[_prop(None, "z_desk")])
    return v2.evaluate_episode([{**s.scene_input(first, "S02_MEETING", release="all"), "room": geo},
                                {**s.scene_input(second, "S03_WARNING", release="none"), "room": geo}])


# --- the Bible read and the room context ----------------------------------------------------------------------------


class _Store(BibleStore):
    """A Bible root with one environment holding a draft and an approved room."""

    def __init__(self):
        super().__init__(db=None)
        version = s.bible_room()["version"]
        self.docs = {
            "projects/p/environments": [{"envId": "e1", "placeIds": ["L_DRAFT"]}, {"envId": "e2", "placeIds": ["L_OK"]}],
            "projects/p/environments/e1/rooms": [{"roomId": "r1", "currentVersion": 1, "approval": {"state": "draft"}}],
            "projects/p/environments/e2/rooms": [{"roomId": "r2", "currentVersion": 1,
                                                  "approval": {"state": "approved"}}],
        }
        self.versions = {"projects/p/environments/e1/rooms/r1/versions/1": version,
                         "projects/p/environments/e2/rooms/r2/versions/1": version}

    async def _list(self, collection_path):
        return copy.deepcopy(self.docs.get(collection_path, []))

    async def _get(self, path):
        return copy.deepcopy(self.versions.get(path))


@pytest.mark.asyncio
async def test_the_bible_read_returns_a_draft_room_with_its_approval_state():
    rooms = await _Store().rooms_by_place("projects/p")
    assert {place: r["approval"] for place, r in rooms.items()} == {"L_DRAFT": "draft", "L_OK": "approved"}
    assert rooms["L_DRAFT"]["version"] == rooms["L_OK"]["version"]


def test_pe15_derive_room_never_reads_the_room_s_approval():
    derived = [v2.derive_room(room(a)) for a in APPROVALS]
    assert all(canon(d) == canon(derived[0]) for d in derived) and "approval" not in derived[0]
    assert derived[0]["spaces"] and derived[0]["openings"]  # a real geometry, not a roomless one


@pytest.mark.parametrize("approval", ["draft", None])
def test_constrained_staging_is_still_built_for_a_draft_room(approval):
    scene = {"scene_id": "S02_MEETING", "location_ref": PLACE}
    built = v2.constrained_for_v4({PLACE: room(approval)})(scene, None, None, "main")
    approved = v2.constrained_for_v4({PLACE: room("approved")})(scene, None, None, "main")
    assert built["room_context"]["approval"] == approval
    assert built["room_context"]["adjacent"] and built["room_context"]["openings"]
    strip = {k: v for k, v in built["room_context"].items() if k != "approval"}
    assert canon(strip) == canon({k: v for k, v in approved["room_context"].items() if k != "approval"})
    assert canon(built["initial_state"]) == canon(approved["initial_state"])


# --- integrity keeps S2; everything else stays below warn ------------------------------------------------------------


def test_q15_the_sa_d3_invariants_are_the_engine_s_integrity_set_and_each_gets_a_review_item():
    assert len(v2.INTEGRITY) == 50  # RC4 D8 added HEAL_TARGET_AMBIGUOUS
    result = episode("draft")
    integrity = [f for sc in result["scenes"] for f in sc["findings"] if f["level"] == "integrity"]
    assert integrity and all((f.get("evidence") or {}).get("item") for f in integrity)
    assert all(set(i["rules"]) <= v2.INTEGRITY for sc in result["scenes"] for i in sc["reviewItems"])


def test_an_integrity_finding_on_a_draft_room_gates_exactly_as_on_an_approved_room():
    results = {a: episode(a) for a in APPROVALS}
    assert all(canon(r) == canon(results["approved"]) for r in results.values())
    draft = results["draft"]
    codes = {c.rsplit(":", 1)[1] for c in draft["checkErrors"]}
    assert {"CT23", "CT07", "CT25", "ENTRY_DEPARTURE", "CHANGE_WITHOUT_SOURCE", "ZONE_UNMAPPED"} <= codes
    assert draft["status"] == "review" and draft["scenes"][1]["status"] == "review"


def test_every_other_finding_on_a_draft_room_is_record_level_and_never_gates():
    result = episode("draft")
    findings = [f for sc in result["scenes"] for f in sc["findings"]]
    assert {f["level"] for f in findings} == {"integrity", "record"}  # v2 has no level above record but integrity
    record = [f for f in findings if f["level"] == "record"]
    assert any(f["attribute"] == "facing" for f in record)  # the fixture has one (not vacuous)
    assert all(not (f.get("evidence") or {}).get("item") for f in record)
    assert all(f["rule"] in v2.INTEGRITY for f in findings if f["level"] == "integrity")
    assert all(f["level"] == "record" for f in findings if f["rule"] not in v2.INTEGRITY)
    open_rules = {r for sc in result["scenes"] for i in sc["reviewItems"] if i["open"] for r in i["rules"]}
    assert {c.split(":", 2)[2] for c in result["checkErrors"]} == open_rules


def test_od3_exclusions_and_c1_are_the_same_on_a_draft_room():
    def items(approval):
        return [i for sc in episode(approval)["scenes"] for i in sc["reviewItems"]]

    def classify(rows):
        return [(i["id"], cal.excluded(i), cal.counted_rules(i), cal.gates(i, {}), cal.gates(i, EVERY_DEMOTABLE))
                for i in rows]

    draft = items("draft")
    assert classify(draft) == classify(items("approved"))
    assert all(cal.gates(i, {}) for i in draft)  # with nothing demoted, every item gates (S2)
    unmapped = [i for i in draft if "ZONE_UNMAPPED" in i["rules"]]
    assert unmapped and all(cal.excluded(i) and cal.gates(i, EVERY_DEMOTABLE) for i in unmapped)
    assert any(not cal.gates(i, EVERY_DEMOTABLE) for i in draft)  # demotion is not switched off on draft rooms


# --- the v4 staging loop on a draft room -----------------------------------------------------------------------------


async def _stage(approval, replies):
    calls = Calls(copy.deepcopy(replies))
    rooms = {**copy.deepcopy(ROOMS), PLACE: room(approval)}
    graphs = await rc3_staging.stage_scenes(
        script=_script("S02_MEETING", "S03_WARNING"), direction=_direction(S02_MEETING=s.ref_s02(), S03_WARNING=s.ref_s03()),
        assets=[], paragraphs=[], call_pass=calls, with_time=True, timelines=None, v4=rc3_staging.V4Staging(rooms=rooms))
    return graphs, calls


@pytest.mark.asyncio
async def test_the_v4_loop_stages_evaluates_repairs_and_gates_identically_on_a_draft_room():
    replies = {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [_bad_s03(), _bad_s03()]}
    draft, draft_calls = await _stage("draft", replies)
    approved, approved_calls = await _stage("approved", replies)
    assert canon(draft) == canon(approved)
    assert draft_calls.attempts() == approved_calls.attempts() == [("S02_MEETING", 1), ("S03_WARNING", 1),
                                                                   ("S03_WARNING", 2)]  # the one repair, as approved
    for (_, _, sent), (_, _, other) in zip(draft_calls.made, approved_calls.made):
        assert sent["room_context"]["approval"] == "draft" and other["room_context"]["approval"] == "approved"
        assert canon({**sent, "room_context": {**sent["room_context"], "approval": None}}) == \
            canon({**other, "room_context": {**other["room_context"], "approval": None}})
    record = draft["S03_WARNING"]
    assert sg._stamped(record["graph"]) and record["stateValidation"]["status"] == "review"
    assert any("ZONE_UNMAPPED" in i["rules"] and i["open"] for i in record["stateValidation"]["reviewItems"])
