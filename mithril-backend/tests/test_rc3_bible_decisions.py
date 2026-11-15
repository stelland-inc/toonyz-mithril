"""RC4 T1 owner model (design §4.10, §4.12): the environment owner's decisions on a room. Recommended
candidate, selected master and approved canonical environment stay distinct; every decision is logged and
reversible; a script or anyone else is refused (QA-ROLE-01, QA-ROLE-03, QA-ROLE-04)."""

import pytest

from app.core import rc3_bible_bindings as b
from app.core import rc3_bible_decisions as dec
from app.core import rc3_bible_drafts as drafts
from app.core.rc3_bible_bindings import BindingError
from tests.test_rc3_bible_drafts import RANKED, narin

OWNER_ID = "u1"
OWNER = b.owner_actor(OWNER_ID)
AT = "2026-11-15T00:00:00Z"
REASONS = ["the only place record: 7 objects on 3 walls", "2 camera plates consistent with the picture"]


class Room:
    """A draft room applied decision by decision, as the store does."""

    def __init__(self):
        d = drafts.draft_place(RANKED, narin(), "script:e0b", AT)
        self.room, self.env, self.views = d["room"], d["environment"], d["views"]
        self.versions = {1: d["version"]}
        self.bindings = {x["binding"]["bindingId"]: x["binding"] for x in d["bindings"]}
        self.log: list[dict] = []

    def apply(self, result):
        assert result is not None
        self.room = result["room"]
        if result["env"] is not None:
            self.env = result["env"]
        for v in result["versions"]:
            self.versions[int(v["version"])] = v
        for change in result["bindings"]:
            self.bindings[change["binding"]["bindingId"]] = change["binding"]
        self.log.append(result["decision"])
        return result

    def rb(self):
        return list(self.bindings.values())

    def by_sheet(self):
        return {f"{x['projectId']}/{x['backgroundId']}": x for x in self.bindings.values()}

    def recommend(self, group="A", by="script:rc3_bible_decide"):
        return dec.recommend(self.room, self.rb(), group, REASONS, {}, "the owner's instruction", by, AT)

    def select(self, group, by=OWNER):
        return dec.select_master(self.room, self.versions[1], self.views, self.rb(), group, by, OWNER_ID, AT,
                                 f"pick {group}", max(self.versions) + 1)

    def approve(self, by=OWNER):
        return dec.approve(self.room, self.env, self.versions[int(self.room["currentVersion"])], self.rb(), by,
                           OWNER_ID, AT, "layout and objects checked")


def test_a_recommendation_selects_nothing_and_is_logged():
    r = Room()
    res = r.apply(r.recommend())
    ms = r.room["masterSelection"]
    assert (ms["state"], ms["group"], ms["viewId"]) == ("pending", None, None)
    assert (ms["recommendation"]["group"], ms["recommendation"]["status"]) == ("A", "provisional")
    assert ms["recommendation"]["awaiting"] == "the environment owner's selection" and "PD" not in str(ms)
    assert r.room["approval"]["state"] == "draft" and res["bindings"] == [] and res["versions"] == []
    assert (res["decision"]["n"], res["decision"]["kind"], r.room["decisionVersion"]) == (1, "recommend", 1)
    assert r.recommend() is None  # the same recommendation again writes nothing


def test_a_script_or_anyone_but_the_owner_is_refused_every_decision():
    r = Room()
    r.apply(r.recommend())
    for actor in ("script:rc3_bible_decide", b.owner_actor("u2")):
        with pytest.raises(BindingError, match="OWNER"):
            r.select("A", by=actor)
        with pytest.raises(BindingError, match="OWNER"):
            dec.reject_recommendation(r.room, r.rb(), actor, OWNER_ID, AT, "no")
    with pytest.raises(BindingError, match="NO_MASTER"):
        r.approve()  # a recommendation is not a selection
    assert r.room["masterSelection"]["state"] == "pending"


def test_selecting_a_master_makes_a_new_version_and_sets_roles_but_approves_nothing():
    r = Room()
    r.apply(r.recommend())
    res = r.apply(r.select("A"))
    ms = r.room["masterSelection"]
    assert (ms["state"], ms["group"], ms["selectedBy"], ms["recommendation"]["status"]) == ("selected", "A", OWNER, "accepted")
    assert r.room["approval"]["state"] == "draft" and r.room["currentVersion"] == 2
    v2 = r.versions[2]
    assert (v2["basedOn"], v2["kind"], v2["layoutBasis"], v2["approval"]["state"]) == (1, "master_selection", "group A (selected master)", "draft")
    assert {o["evidenceGroup"] for o in v2["objects"]} == {"A"} and v2["coverage"]["N"] == "drafted"
    roles = {k: (x["role"], x["state"], x["verified"]) for k, x in r.by_sheet().items()}
    assert roles == {"Jxe/APl": ("master", "draft", False), "j9o/APl": ("view", "draft", False),
                     "YDZ/KNA": ("candidate", "draft", False)}  # B stays evidence
    assert r.versions[1]["objects"] == drafts.draft_place(RANKED, narin(), "script:e0b", AT)["version"]["objects"]
    assert res["decision"]["kind"] == "select_master" and r.select("A") is None  # re-selecting is a no-op


def test_choosing_b_keeps_a_as_other_evidence_and_marks_the_recommendation_not_followed():
    r = Room()
    r.apply(r.recommend())
    r.apply(r.select("B"))
    v2 = r.versions[2]
    assert v2["objects"] == [] and len(v2["otherEvidence"]["A"]["objects"]) == 3
    assert r.room["masterSelection"]["recommendation"]["status"] == "not_followed"
    assert r.by_sheet()["YDZ/KNA"]["role"] == "master" and r.by_sheet()["Jxe/APl"]["role"] == "candidate"


def test_approval_needs_the_owner_and_approves_the_room_version_and_selected_bindings_only():
    r = Room()
    r.apply(r.recommend())
    r.apply(r.select("A"))
    with pytest.raises(BindingError, match="OWNER"):
        r.approve(by="script:rc3_bible_decide")
    r.apply(r.approve())
    assert (r.room["approval"]["state"], r.room["approval"]["version"], r.env["approval"]["state"]) == ("approved", 2, "approved")
    assert r.versions[2]["approval"]["state"] == "approved" and r.versions[2]["approvedBy"] == OWNER
    states = {k: (x["state"], x["verified"]) for k, x in r.by_sheet().items()}
    assert states == {"Jxe/APl": ("approved", True), "j9o/APl": ("approved", True), "YDZ/KNA": ("draft", False)}
    rooms = {(r.env["envId"], r.room["roomId"]): r.room}
    assert b.resolve("Jxe", "APl", r.rb(), rooms)["binding"] == "bible"
    assert b.resolve("YDZ", "KNA", r.rb(), rooms)["binding"] == "legacy"  # B is evidence, not canon
    with pytest.raises(BindingError, match="APPROVED"):
        r.select("B")  # an approved room's master changes only after a revert


def test_a_change_to_an_approved_room_waits_for_the_owner():
    r = Room()
    r.apply(r.recommend())
    r.apply(r.select("A"))
    r.apply(r.approve())
    with pytest.raises(BindingError, match="NOT_APPROVED"):
        dec.propose_change(Room().room, [], {}, {}, "script:x", AT, "fix", 2)
    edit = {**r.versions[2], "objects": [{**o, "against": "W"} if o["name"] == "desk" else o for o in r.versions[2]["objects"]]}
    impact = {"projects": ["Jxe", "j9o"], "scenes": 4, "shots": 30, "staleFrames": 12}
    r.apply(dec.propose_change(r.room, r.rb(), edit, impact, OWNER, AT, "the desk is on the west wall", 3))
    assert (r.room["currentVersion"], r.room["pendingVersion"], r.versions[3]["impact"]["scenes"]) == (2, 3, 4)
    with pytest.raises(BindingError, match="PENDING_EXISTS"):
        dec.propose_change(r.room, r.rb(), edit, impact, OWNER, AT, "again", 4)
    with pytest.raises(BindingError, match="OWNER"):
        dec.approve_change(r.room, r.versions[3], r.rb(), "script:x", OWNER_ID, AT, "ok")
    r.apply(dec.approve_change(r.room, r.versions[3], r.rb(), OWNER, OWNER_ID, AT, "correct"))
    assert (r.room["currentVersion"], r.room["pendingVersion"], r.room["approval"]["version"]) == (3, None, 3)
    assert r.versions[2]["approval"]["state"] == "approved"  # the earlier version is kept, not rewritten


def test_reject_and_revert_keep_the_three_states_distinct_and_lose_nothing():
    r = Room()
    r.apply(r.recommend())                      # 1
    r.apply(r.select("B"))                      # 2
    r.apply(dec.revert(r.room, r.env, r.log, r.rb(), 1, OWNER, OWNER_ID, AT, "back to the recommendation"))  # 3
    ms = r.room["masterSelection"]
    assert (ms["state"], ms["group"], ms["recommendation"]["status"]) == ("pending", None, "provisional")
    assert {x["role"] for x in r.bindings.values()} == {"candidate"} and r.room["currentVersion"] == 1
    assert 2 in r.versions  # the B version is kept
    r.apply(dec.reject_recommendation(r.room, r.rb(), OWNER, OWNER_ID, AT, "neither picture is right"))  # 4
    rec = r.room["masterSelection"]["recommendation"]
    assert (rec["status"], rec["rejectedBy"], rec["group"]) == ("rejected", OWNER, "A")
    with pytest.raises(BindingError, match="NO_RECOMMENDATION"):
        dec.reject_recommendation(r.room, r.rb(), OWNER, OWNER_ID, AT, "again")
    r.apply(dec.revert(r.room, r.env, r.log, r.rb(), 3, OWNER, OWNER_ID, AT, "undo the rejection"))  # 5
    assert r.room["masterSelection"]["recommendation"]["status"] == "provisional"
    assert [d["n"] for d in r.log] == [1, 2, 3, 4, 5] and r.room["decisionVersion"] == 5
    assert [d["kind"] for d in r.log] == ["recommend", "select_master", "revert", "reject_recommendation", "revert"]


def test_reverting_an_approval_unapproves_the_room_environment_and_bindings():
    r = Room()
    r.apply(r.recommend())
    r.apply(r.select("A"))
    r.apply(r.approve())
    r.apply(dec.revert(r.room, r.env, r.log, r.rb(), 2, OWNER, OWNER_ID, AT, "not yet"))
    assert r.room["approval"]["state"] == "draft" and r.env["approval"]["state"] == "draft"
    assert r.room["masterSelection"]["state"] == "selected"  # back to "selected, not approved"
    assert {(x["state"], x["verified"]) for x in r.bindings.values()} == {("draft", False)}
    with pytest.raises(BindingError, match="DECISION"):
        dec.revert(r.room, r.env, r.log, r.rb(), 99, OWNER, OWNER_ID, AT, "no such decision")
