from app.core import story_state

OLD = {"entryId": "e1", "attribute": "condition", "value": "scar", "validFrom": {"sceneId": "S1", "shotId": "SH1"}}


def test_old_entry_reads_with_no_reveal():
    out = story_state.normalize(OLD)
    assert "revealAt" not in out  # absent, so stored entries stay byte-identical
    assert out["validUntil"] is None and out["value"] == "scar"


def test_reveal_at_is_kept():
    at = {"projectId": "ep18", "sceneId": "S2"}
    assert story_state.normalize({**OLD, "revealAt": at})["revealAt"] == at
