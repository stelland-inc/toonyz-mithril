"""RC4 D8 (design §4.12): Bible-owned background bindings: lifecycle, rollback, uniqueness, resolution."""

import pytest

from app.core import rc3_bible_bindings as b

BASIS = [{"kind": "same_place_key", "detail": "L:나린자취방"}]
AT = "2026-11-15T00:00:00Z"


def draft(project="p1", background="bg1", room="room_a", **kw):
    return b.new_binding(project_id=project, background_id=background, env_id="env_a", room_id=room,
                         evidence_group="A", basis=kw.pop("basis", BASIS), by=kw.pop("by", "script:e0b"), at=AT, **kw)


def approved(**kw):
    binding, _ = draft(**kw)
    return b.transition(binding, "approved", "series_pd:u1", AT, "layout reviewed")[0]


ROOM_APPROVED = {"approval": {"state": "approved"}}
ROOM_DRAFT = {"approval": {"state": "draft"}}


def test_a_new_binding_is_a_draft_unverified_candidate_with_a_create_entry():
    binding, entry = draft()
    assert (binding["state"], binding["verified"], binding["role"], binding["version"]) == ("draft", False, "candidate", 1)
    assert binding["bindingId"] == b.binding_id("p1", "bg1", "env_a", "room_a")  # U1
    assert binding["bindingId"] != b.binding_id("p1", "bg1", "env_a", "room_b")
    assert (entry["version"], entry["change"], entry["before"], entry["after"]["state"]) == (1, "create", None, "draft")


@pytest.mark.parametrize("basis", [[], [{"kind": "same_name", "detail": "나린의 자취방"}],
                                   [{"kind": "description_overlap"}, {"kind": "same_image_file"}]])
def test_identity_is_never_inferred_from_names_words_or_pictures(basis):
    with pytest.raises(b.BindingError) as err:
        draft(basis=basis)
    assert err.value.code == "IDENTITY_BASIS"


def test_a_script_can_never_make_a_master_or_approve():
    with pytest.raises(b.BindingError, match="MASTER_BY_PD"):
        draft(role="master")
    binding, _ = draft()
    for actor in ("script:e0b", "pd:u2"):
        with pytest.raises(b.BindingError, match="APPROVER"):
            b.transition(binding, "approved", actor, AT, "looks right")
    with pytest.raises(b.BindingError, match="MASTER_BY_PD"):
        b.update_draft(binding, {"role": "master"}, "script:e0b", AT)


def test_the_series_pd_approves_with_a_reason_and_the_binding_becomes_verified():
    binding, _ = draft()
    with pytest.raises(b.BindingError, match="REASON"):
        b.transition(binding, "approved", "series_pd:u1", AT, "")
    after, entry = b.transition(binding, "approved", "series_pd:u1", AT, "layout reviewed")
    assert (after["state"], after["verified"], after["version"]) == ("approved", True, 2)
    assert (entry["change"], entry["before"]["state"], entry["after"]["state"]) == ("approve", "draft", "approved")
    assert after["decision"]["by"] == "series_pd:u1"


def test_unapproving_needs_the_series_pd_and_reopening_needs_a_pd():
    binding = approved()
    with pytest.raises(b.BindingError, match="APPROVER"):
        b.transition(binding, "deprecated", "pd:u2", AT, "wrong room")
    gone, entry = b.transition(binding, "deprecated", "series_pd:u1", AT, "wrong room")
    assert (gone["state"], gone["verified"], entry["change"]) == ("deprecated", False, "deprecate")
    with pytest.raises(b.BindingError, match="APPROVER"):
        b.transition(gone, "draft", "script:e0b", AT, "again")
    back, entry = b.transition(gone, "draft", "pd:u2", AT, "reconsider")
    assert (back["state"], back["verified"], back["version"], entry["change"]) == ("draft", False, 4, "reopen")
    with pytest.raises(b.BindingError, match="TRANSITION"):
        b.transition(gone, "approved", "series_pd:u1", AT, "skip the draft")


def test_rollback_restores_an_earlier_version_as_a_new_version():
    binding, e1 = draft()
    history = [e1]
    for to, by in (("approved", "series_pd:u1"), ("deprecated", "series_pd:u1")):
        binding, entry = b.transition(binding, to, by, AT, "step")
        history.append(entry)
    with pytest.raises(b.BindingError, match="APPROVER"):
        b.rollback(binding, history, 2, "pd:u2", AT, "undo")  # restoring an approval needs the Series PD
    restored, entry = b.rollback(binding, history, 2, "series_pd:u1", AT, "undo the deprecation")
    assert (restored["state"], restored["verified"], restored["version"]) == ("approved", True, 4)
    assert (entry["change"], entry["before"]["state"], restored["decision"]["toVersion"]) == ("rollback", "deprecated", 2)
    first, _ = b.rollback(restored, [*history, entry], 1, "pd:u2", AT, "back to the draft")
    assert (first["state"], first["verified"], first["version"]) == ("draft", False, 5)
    with pytest.raises(b.BindingError, match="APPROVER"):
        b.rollback(restored, history, 1, "script:e0b", AT, "no")
    assert [h["version"] for h in [*history, entry]] == [1, 2, 3, 4]  # history only grows


def test_update_draft_writes_nothing_when_nothing_changes():
    binding, _ = draft()
    same, entry = b.update_draft(binding, {"evidenceGroup": "A", "basis": BASIS}, "script:e0b", AT)
    assert entry is None and same is binding
    moved, entry = b.update_draft(binding, {"evidenceGroup": "B"}, "script:e0b", AT)
    assert (moved["version"], entry["change"], entry["before"]["evidenceGroup"]) == (2, "update", "A")
    with pytest.raises(b.BindingError, match="NOT_DRAFT"):
        b.update_draft(approved(), {"evidenceGroup": "B"}, "script:e0b", AT)


def test_several_sheets_may_draw_one_room_but_one_sheet_needs_a_reason_for_two_rooms():
    views = [draft(background=f"bg{i}")[0] for i in range(3)]
    assert b.conflicts(views) == []  # many views of one room are fine
    two_rooms = [draft(room="room_a")[0], draft(room="room_b")[0]]
    [clash] = b.conflicts(two_rooms)
    assert clash["code"] == "BINDING_MULTI_ROOM" and clash["rooms"] == ["env_a/room_a", "env_a/room_b"]
    assert b.multi_room_refusal(two_rooms[1], [two_rooms[0]])["code"] == "BINDING_MULTI_ROOM"
    note = {"justification": "the sheet shows the kitchen through the bedroom door", "by": "pd:u2", "at": AT}
    justified = [draft(room="room_a", multi_room=note)[0], draft(room="room_b", multi_room=note)[0]]
    assert b.conflicts(justified) == []
    gone = b.transition(two_rooms[0], "deprecated", "pd:u2", AT, "wrong room")[0]
    assert b.conflicts([gone, two_rooms[1]]) == []  # deprecated bindings are not live


def test_one_master_per_room_and_approval_waits_for_conflicts():
    m1 = {**draft(background="bg1")[0], "role": "master"}
    m2 = {**draft(background="bg2")[0], "role": "master"}
    assert [c["code"] for c in b.conflicts([m1, m2])] == ["ROOM_MULTIPLE_MASTERS"]
    with pytest.raises(b.BindingError, match="ROOM_MULTIPLE_MASTERS"):
        b.transition(m1, "approved", "series_pd:u1", AT, "ok", siblings=[m2])
    other_room = draft(room="room_b")[0]
    with pytest.raises(b.BindingError, match="BINDING_MULTI_ROOM"):
        b.transition(draft()[0], "approved", "series_pd:u1", AT, "ok", siblings=[other_room])


def test_resolution_keeps_legacy_until_an_approved_verified_binding_meets_an_approved_room():
    rooms_draft = {("env_a", "room_a"): ROOM_DRAFT}
    rooms_ok = {("env_a", "room_a"): ROOM_APPROVED}
    assert b.resolve("p1", "bg1", [], rooms_ok) == {"binding": "legacy", "reason": "no Bible binding", "shadowRooms": []}
    only_draft = b.resolve("p1", "bg1", [draft()[0]], rooms_ok)
    assert only_draft["binding"] == "legacy" and only_draft["shadowRooms"] == ["env_a/room_a"]
    assert b.resolve("p1", "bg1", [approved()], rooms_draft)["binding"] == "legacy"  # the room is not approved
    unverified = {**approved(), "verified": False}
    assert b.resolve("p1", "bg1", [unverified], rooms_ok)["binding"] == "legacy"
    assert b.resolve("p1", "bg1", [approved()], rooms_ok) == {
        "binding": "bible", "envId": "env_a", "roomId": "room_a", "bindingId": approved()["bindingId"]}
    gone = b.transition(approved(), "deprecated", "series_pd:u1", AT, "undo")[0]
    assert b.resolve("p1", "bg1", [gone], rooms_ok)["binding"] == "legacy"
    assert b.resolve("p2", "bg1", [approved()], rooms_ok)["binding"] == "legacy"  # another project's sheet
