"""RC4 D8 (design §4.12), T1 owner model: Bible-owned background bindings: lifecycle, rollback, uniqueness,
resolution. Only the environment owner (``owner:<ownerId>``) changes a binding's state."""

import pytest

from app.core import rc3_bible_bindings as b

BASIS = [{"kind": "same_place_key", "detail": "L:나린자취방"}]
AT = "2026-11-15T00:00:00Z"
OWNER_ID = "u1"
OWNER = b.owner_actor(OWNER_ID)
SOMEONE_ELSE = b.owner_actor("u2")


def draft(project="p1", background="bg1", room="room_a", **kw):
    return b.new_binding(project_id=project, background_id=background, env_id="env_a", room_id=room,
                         evidence_group="A", basis=kw.pop("basis", BASIS), by=kw.pop("by", "script:e0b"), at=AT, **kw)


def approved(**kw):
    binding, _ = draft(**kw)
    return b.transition(binding, "approved", OWNER, AT, "layout reviewed", OWNER_ID)[0]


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


def test_only_the_environment_owner_decides():
    binding, _ = draft()
    for actor in ("script:e0b", SOMEONE_ELSE, "pd:u1", "series_pd:u1"):
        with pytest.raises(b.BindingError, match="OWNER"):
            b.transition(binding, "approved", actor, AT, "looks right", OWNER_ID)
    with pytest.raises(b.BindingError, match="OWNER_UNKNOWN"):
        b.transition(binding, "approved", OWNER, AT, "looks right", None)  # a scope with no ownerId
    with pytest.raises(b.BindingError, match="MASTER_BY_OWNER"):
        draft(role="master")
    with pytest.raises(b.BindingError, match="MASTER_BY_OWNER"):
        b.update_draft(binding, {"role": "master"}, "script:e0b", AT)
    master, entry = b.update_draft(binding, {"role": "master"}, OWNER, AT, "selected", owner_id=OWNER_ID)
    assert master["role"] == "master" and entry["change"] == "update"
    assert b.actor_kind(OWNER) == "owner" and b.actor_kind("pd:u1") == "unknown"


def test_the_owner_approves_with_a_reason_and_the_binding_becomes_verified():
    binding, _ = draft()
    with pytest.raises(b.BindingError, match="REASON"):
        b.transition(binding, "approved", OWNER, AT, "", OWNER_ID)
    after, entry = b.transition(binding, "approved", OWNER, AT, "layout reviewed", OWNER_ID)
    assert (after["state"], after["verified"], after["version"]) == ("approved", True, 2)
    assert (entry["change"], entry["before"]["state"], entry["after"]["state"]) == ("approve", "draft", "approved")
    assert after["decision"]["by"] == OWNER


def test_the_owner_unapproves_and_reopens():
    binding = approved()
    with pytest.raises(b.BindingError, match="OWNER"):
        b.transition(binding, "deprecated", SOMEONE_ELSE, AT, "wrong room", OWNER_ID)
    gone, entry = b.transition(binding, "deprecated", OWNER, AT, "wrong room", OWNER_ID)
    assert (gone["state"], gone["verified"], entry["change"]) == ("deprecated", False, "deprecate")
    back, entry = b.transition(gone, "draft", OWNER, AT, "reconsider", OWNER_ID)
    assert (back["state"], back["verified"], back["version"], entry["change"]) == ("draft", False, 4, "reopen")
    with pytest.raises(b.BindingError, match="TRANSITION"):
        b.transition(gone, "approved", OWNER, AT, "skip the draft", OWNER_ID)


def test_rollback_restores_an_earlier_version_as_a_new_version():
    binding, e1 = draft()
    history = [e1]
    for to in ("approved", "deprecated"):
        binding, entry = b.transition(binding, to, OWNER, AT, "step", OWNER_ID)
        history.append(entry)
    with pytest.raises(b.BindingError, match="OWNER"):
        b.rollback(binding, history, 2, "script:e0b", AT, "undo", OWNER_ID)
    restored, entry = b.rollback(binding, history, 2, OWNER, AT, "undo the deprecation", OWNER_ID)
    assert (restored["state"], restored["verified"], restored["version"]) == ("approved", True, 4)
    assert (entry["change"], entry["before"]["state"], restored["decision"]["toVersion"]) == ("rollback", "deprecated", 2)
    first, _ = b.rollback(restored, [*history, entry], 1, OWNER, AT, "back to the draft", OWNER_ID)
    assert (first["state"], first["verified"], first["version"]) == ("draft", False, 5)
    assert [h["version"] for h in [*history, entry]] == [1, 2, 3, 4]  # history only grows


def test_restore_writes_nothing_when_the_fields_already_match():
    binding, _ = draft()
    same, entry = b.restore(binding, b.fields(binding), OWNER, AT, "revert", OWNER_ID)
    assert entry is None and same is binding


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
    note = {"justification": "the sheet shows the kitchen through the bedroom door", "by": OWNER, "at": AT}
    justified = [draft(room="room_a", multi_room=note)[0], draft(room="room_b", multi_room=note)[0]]
    assert b.conflicts(justified) == []
    gone = b.transition(two_rooms[0], "deprecated", OWNER, AT, "wrong room", OWNER_ID)[0]
    assert b.conflicts([gone, two_rooms[1]]) == []  # deprecated bindings are not live


def test_one_master_per_room_and_approval_waits_for_conflicts():
    m1 = {**draft(background="bg1")[0], "role": "master"}
    m2 = {**draft(background="bg2")[0], "role": "master"}
    assert [c["code"] for c in b.conflicts([m1, m2])] == ["ROOM_MULTIPLE_MASTERS"]
    with pytest.raises(b.BindingError, match="ROOM_MULTIPLE_MASTERS"):
        b.transition(m1, "approved", OWNER, AT, "ok", OWNER_ID, siblings=[m2])
    other_room = draft(room="room_b")[0]
    with pytest.raises(b.BindingError, match="BINDING_MULTI_ROOM"):
        b.transition(draft()[0], "approved", OWNER, AT, "ok", OWNER_ID, siblings=[other_room])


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
    gone = b.transition(approved(), "deprecated", OWNER, AT, "undo", OWNER_ID)[0]
    assert b.resolve("p1", "bg1", [gone], rooms_ok)["binding"] == "legacy"
    assert b.resolve("p2", "bg1", [approved()], rooms_ok)["binding"] == "legacy"  # another project's sheet
