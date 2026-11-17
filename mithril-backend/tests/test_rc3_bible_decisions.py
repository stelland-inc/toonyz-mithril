"""RC4 T1 owner model (design §4.10, §4.12): the environment owner's decisions on a room. Recommended
candidate, selected master and approved canonical environment stay distinct; every decision is logged and
reversible; a script or anyone else is refused (QA-ROLE-01, QA-ROLE-03, QA-ROLE-04)."""

import pytest

from app.core import rc3_bible_bindings as b
from app.core import rc3_bible_decisions as dec
from app.core import rc3_bible_drafts as drafts
from app.core import rc3_bible_review as review
from app.core.rc3_bible_bindings import BindingError
from tests.test_rc3_bible_drafts import RANKED, narin

OWNER_ID = "u1"
OWNER = b.owner_actor(OWNER_ID)
AT = "2026-11-15T00:00:00Z"
REASONS = ["the only place record: 7 objects on 3 walls", "2 camera plates consistent with the picture"]
CHECKLIST = {"structure": "ok", "connectivity": "ok", "objects": "ok", "spatialConsistency": "ok",
             "views": {"status": "issue", "note": "the S and E walls have no view yet"}}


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

    def checks(self, version):
        return review.approval_checks(self.versions[version], self.views)

    def approve(self, by=OWNER, checklist=CHECKLIST, checks=None, override_reason=None):
        current = int(self.room["currentVersion"])
        return dec.approve(self.room, self.env, self.versions[current], self.rb(), by, OWNER_ID, AT,
                           "layout and objects checked", checklist=checklist,
                           checks=self.checks(current) if checks is None else checks, override_reason=override_reason)

    def approve_change(self, version, by=OWNER, checklist=CHECKLIST, checks=None, override_reason=None):
        return dec.approve_change(self.room, self.versions[version], self.rb(), by, OWNER_ID, AT, "correct",
                                  checklist=checklist, checks=self.checks(version) if checks is None else checks,
                                  override_reason=override_reason)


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
    edit = {**r.versions[2], "kind": "correction",
            "objects": [{**o, "against": "W"} if o["name"] == "desk" else o for o in r.versions[2]["objects"]]}
    impact = {"projects": ["Jxe", "j9o"], "scenes": 4, "shots": 30, "staleFrames": 12}
    r.apply(dec.propose_change(r.room, r.rb(), edit, impact, OWNER, AT, "the desk is on the west wall", 3))
    assert (r.room["currentVersion"], r.room["pendingVersion"], r.versions[3]["impact"]["scenes"]) == (2, 3, 4)
    with pytest.raises(BindingError, match="PENDING_EXISTS"):
        dec.propose_change(r.room, r.rb(), edit, impact, OWNER, AT, "again", 4)
    with pytest.raises(BindingError, match="OWNER"):
        r.approve_change(3, by="script:x")
    r.apply(r.approve_change(3))
    assert (r.room["currentVersion"], r.room["pendingVersion"], r.room["approval"]["version"]) == (3, None, 3)
    assert r.versions[2]["approval"]["state"] == "approved"  # the earlier version is kept, not rewritten
    assert r.room["reviewChecklist"]["version"] == 3 and r.versions[3]["reviewChecklist"]["version"] == 3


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


# --- RC4 E2-1: the review checklist, the approval checks and the change kinds (Q2, Q3, E2-D3, E2-D9) ---------------


def _selected():
    r = Room()
    r.apply(r.recommend())
    r.apply(r.select("A"))
    return r


def _approved_with_pending(kind="correction"):
    r = _selected()
    r.apply(r.approve())
    edit = {**r.versions[2], "kind": kind}
    return r, edit


def test_approval_without_a_complete_checklist_is_refused_on_every_path():
    r = _selected()
    for bad in (None, {}, {k: v for k, v in CHECKLIST.items() if k != "views"}, {**CHECKLIST, "extra": "ok"},
                {**CHECKLIST, "objects": "fine"}, {**CHECKLIST, "objects": {"status": "issue"}}):
        with pytest.raises(BindingError, match="CHECKLIST_INCOMPLETE"):
            r.approve(checklist=bad)
    with pytest.raises(BindingError, match="CHECKLIST_VERSION"):
        r.approve(checklist={"version": 1, "items": CHECKLIST})  # made for another layout version
    with pytest.raises(TypeError):
        dec.approve(r.room, r.env, r.versions[2], r.rb(), OWNER, OWNER_ID, AT, "no checklist argument at all")
    assert r.room["approval"]["state"] == "draft"  # nothing was approved


def test_the_owner_is_checked_before_the_checklist():
    r = _selected()
    with pytest.raises(BindingError, match="OWNER"):
        r.approve(by="script:rc3_bible_decide", checklist=None)


def test_an_approval_records_the_checklist_and_the_checks_on_the_room_version_and_log():
    r = _selected()
    res = r.apply(r.approve())
    room_list, version = r.room["reviewChecklist"], r.versions[2]
    assert room_list["version"] == 2 and room_list["by"] == OWNER
    assert room_list["items"]["views"] == {"status": "issue", "note": "the S and E walls have no view yet"}
    assert room_list["items"]["structure"] == {"status": "ok", "note": None}
    assert version["reviewChecklist"] == room_list and version["reviewOverride"] is None
    assert [c["status"] for c in version["reviewChecks"]] == ["not_computable"] * 4
    assert "override" not in r.room["approval"]
    decision = res["decision"]
    assert decision["after"]["room"]["reviewChecklist"] == room_list
    assert decision["before"]["room"]["reviewChecklist"] is None
    assert [c["code"] for c in decision["checks"]] == list(review.APPROVAL_CHECKS) and decision["override"] is None
    assert not review.approved_without_checklist(r.room)


def test_an_open_check_needs_an_override_with_a_reason_and_records_it():
    r = _selected()
    opened = [{**c, "status": "open"} if c["code"] == "ENV_OBJECT_UNSEEN" else c for c in r.checks(2)]
    with pytest.raises(BindingError, match="CHECKS_OPEN"):
        r.approve(checks=opened)
    with pytest.raises(BindingError, match="OVERRIDE_REASON"):
        r.approve(checks=opened, override_reason="   ")
    r.apply(r.approve(checks=opened, override_reason="the desk wall is drawn in the next episode"))
    override = r.room["approval"]["override"]
    assert (override["codes"], override["reason"], override["by"]) == (
        ["ENV_OBJECT_UNSEEN"], "the desk wall is drawn in the next episode", OWNER)
    assert r.versions[2]["reviewOverride"] == override and r.log[-1]["override"] == override


def test_an_override_with_nothing_open_is_refused():
    r = _selected()
    with pytest.raises(BindingError, match="OVERRIDE_UNUSED"):
        r.approve(override_reason="just in case")


@pytest.mark.parametrize("kind", ["persistent_change", "destruction", "seasonal"])
def test_a_story_change_is_refused_and_points_to_the_ledger(kind):
    r, edit = _approved_with_pending(kind)
    with pytest.raises(BindingError, match="STORY_CHANGE_NEEDS_LEDGER"):
        dec.propose_change(r.room, r.rb(), edit, {}, OWNER, AT, "the window broke", 3)
    assert r.room["pendingVersion"] is None


@pytest.mark.parametrize("kind", [None, "master_selection", "initial", "repaint"])
def test_a_change_of_an_unknown_kind_is_refused(kind):
    r, edit = _approved_with_pending(kind)
    with pytest.raises(BindingError, match="CHANGE_KIND"):
        dec.propose_change(r.room, r.rb(), edit, {}, OWNER, AT, "fix", 3)


def test_approve_change_rechecks_the_kind_and_needs_a_checklist_for_the_pending_version():
    r, edit = _approved_with_pending("renovation")
    r.apply(dec.propose_change(r.room, r.rb(), edit, {}, OWNER, AT, "new wallpaper", 3))
    tampered = {**r.versions[3], "kind": "destruction"}
    with pytest.raises(BindingError, match="STORY_CHANGE_NEEDS_LEDGER"):
        dec.approve_change(r.room, tampered, r.rb(), OWNER, OWNER_ID, AT, "ok", checklist=CHECKLIST, checks=r.checks(3))
    with pytest.raises(BindingError, match="CHECKLIST_INCOMPLETE"):
        r.approve_change(3, checklist=None)
    with pytest.raises(BindingError, match="CHECKLIST_VERSION"):
        r.approve_change(3, checklist={"version": 2, "items": CHECKLIST})
    assert (r.room["currentVersion"], r.room["pendingVersion"]) == (2, 3)  # nothing moved


def test_revert_restores_the_checklist_and_an_older_decision_restores_none():
    r = _selected()
    r.apply(r.approve())                                                                    # 3: with a checklist
    r.apply(dec.revert(r.room, r.env, r.log, r.rb(), 2, OWNER, OWNER_ID, AT, "not yet"))   # 4
    assert r.room["reviewChecklist"] is None and r.room["approval"]["state"] == "draft"
    r.apply(dec.revert(r.room, r.env, r.log, r.rb(), 3, OWNER, OWNER_ID, AT, "approved after all"))  # 5
    assert r.room["reviewChecklist"]["version"] == 2 and r.room["approval"]["state"] == "approved"
    # A decision logged before E2-1 has no reviewChecklist in its snapshot: reverting to it restores none.
    legacy = [{**d, "after": {**d["after"], "room": {k: v for k, v in d["after"]["room"].items()
                                                     if k != "reviewChecklist"}}} for d in r.log]
    res = dec.revert(r.room, r.env, legacy, r.rb(), 3, OWNER, OWNER_ID, AT, "to the old log entry")
    assert res["room"]["reviewChecklist"] is None and res["room"]["approval"]["state"] == "approved"
    assert review.approved_without_checklist(res["room"])


def test_recommend_and_select_master_log_the_checklist_field_but_never_set_it():
    r = Room()
    res = r.apply(r.recommend())
    assert res["decision"]["after"]["room"]["reviewChecklist"] is None
    sel = r.apply(r.select("A"))
    assert sel["decision"]["kind"] == "select_master" and r.room.get("reviewChecklist") is None


# --- RC4 E2-4: a draft room's direct edit (Q3) and withdrawing a pending change (Q4) ---------------------------------


def _edited(version, kind="correction"):
    objects = [dict(o) for o in version["objects"]]
    objects[0] = {**objects[0], "continuityEssential": not objects[0].get("continuityEssential")}
    return {**{k: v for k, v in version.items() if k not in ("version", "basedOn", "approval")}, "objects": objects,
            "kind": kind}


def test_a_draft_edit_makes_a_new_current_version_and_keeps_the_room_draft():
    r = _selected()
    res = r.apply(dec.edit_layout(r.room, r.rb(), _edited(r.versions[2]), OWNER, OWNER_ID, AT, "desk on W", 3))
    assert (r.room["currentVersion"], r.room["approval"]["state"], r.room.get("pendingVersion")) == (3, "draft", None)
    v3 = r.versions[3]
    assert (v3["basedOn"], v3["kind"], v3["approval"]["state"], v3["createdBy"]) == (2, "correction", "draft", OWNER)
    assert res["decision"]["kind"] == "edit_layout" and res["decision"]["version"] == 3
    assert r.versions[2]["objects"] != v3["objects"]  # the earlier version is kept as it was
    r.apply(dec.revert(r.room, r.env, r.log, r.rb(), 2, OWNER, OWNER_ID, AT, "undo the edit"))
    assert r.room["currentVersion"] == 2 and 3 in r.versions


def test_a_draft_edit_is_refused_for_an_approved_room_without_a_master_or_by_anyone_but_the_owner():
    r = _selected()
    with pytest.raises(BindingError, match="OWNER"):
        dec.edit_layout(r.room, r.rb(), _edited(r.versions[2]), "script:x", OWNER_ID, AT, "x", 3)
    with pytest.raises(BindingError, match="STORY_CHANGE_NEEDS_LEDGER"):
        dec.edit_layout(r.room, r.rb(), _edited(r.versions[2], "destruction"), OWNER, OWNER_ID, AT, "x", 3)
    fresh = Room()
    with pytest.raises(BindingError, match="NO_MASTER"):
        dec.edit_layout(fresh.room, fresh.rb(), _edited(fresh.versions[1]), OWNER, OWNER_ID, AT, "x", 2)
    r.apply(r.approve())
    with pytest.raises(BindingError, match="APPROVED"):
        dec.edit_layout(r.room, r.rb(), _edited(r.versions[2]), OWNER, OWNER_ID, AT, "x", 3)


def test_withdrawing_a_pending_change_clears_only_the_pending_pointer():
    r, edit = _approved_with_pending("correction")
    r.apply(dec.propose_change(r.room, r.rb(), edit, {}, OWNER, AT, "fix", 3))
    before = {k: r.room.get(k) for k in ("approval", "currentVersion", "reviewChecklist", "masterSelection")}
    res = r.apply(dec.withdraw_change(r.room, r.rb(), OWNER, OWNER_ID, AT, "not this one"))
    assert r.room["pendingVersion"] is None and res["versions"] == [] and res["bindings"] == []
    assert {k: r.room.get(k) for k in before} == before
    assert (res["decision"]["kind"], res["decision"]["version"]) == ("withdraw_change", 3)
    assert 3 in r.versions  # the withdrawn version is kept
    with pytest.raises(BindingError, match="NO_PENDING"):
        dec.withdraw_change(r.room, r.rb(), OWNER, OWNER_ID, AT, "again")
    with pytest.raises(BindingError, match="OWNER"):
        dec.withdraw_change(r.room, r.rb(), "script:x", OWNER_ID, AT, "x")


def test_proposal_and_draft_edit_log_entries_carry_only_the_standard_fields():
    """E2-4 adds no field to the decision log: an edit's per-object changes live on its layout version."""
    standard = {"n", "kind", "by", "at", "reason", "before", "after", "version"}
    r, edit = _approved_with_pending("correction")
    assert set(dec.propose_change(r.room, r.rb(), edit, {}, OWNER, AT, "fix", 3)["decision"]) == standard
    d = _selected()
    assert set(dec.edit_layout(d.room, d.rb(), _edited(d.versions[2]), OWNER, OWNER_ID, AT, "x", 3)["decision"]) == standard
