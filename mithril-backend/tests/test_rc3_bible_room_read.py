"""RC4 SA-P4 P-05 (owner decisions P5-1, P5-2): a failed Background Bible read is reported, never mistaken for a place
with no room. ``_bible_room_read`` gives ``(rooms, failed)``; ``_bible_rooms`` stays the v1 wrapper (``{}`` on a
failure); ``_unavailable_places`` makes every script scene's place unavailable when the read failed (all-or-nothing)."""

import logging

import pytest

from app.services import firestore as firestore_module
from app.services import rc3_background_bible
from app.workers.handlers import rc3_direction_generation as direction_handler

ROOMS = {"L_HOST_STUDIO_APARTMENT": {"envId": "env_host", "roomId": "room_host", "layoutVersion": 1,
                                    "approval": "approved", "zones": ["z_door"], "version": {}, "connections": []}}
SCRIPT = {"scenes": [{"scene_id": "S01", "location_ref": "L_DREAM"},
                     {"scene_id": "S02", "location_ref": "L_HOST_STUDIO_APARTMENT"},
                     {"scene_id": "S03", "location_ref": "L_HOST_STUDIO_APARTMENT"},
                     {"scene_id": "S04", "location_ref": None},
                     {"scene_id": "S05"}]}


class Projects:
    def __init__(self, series_id=None, raises=False):
        self.series_id, self.raises = series_id, raises

    async def get_project(self, project_id):
        if self.raises:
            raise RuntimeError("firestore down")
        return {"seriesId": self.series_id} if self.series_id else {}


def _install(monkeypatch, *, series_id=None, project_fails=False, read_fails=False):
    roots = []

    class Store:
        def __init__(self, db):
            assert db == "db"

        async def rooms_by_place(self, root):
            roots.append(root)
            if read_fails:
                raise RuntimeError("bible unreadable")
            return dict(ROOMS)

    monkeypatch.setattr(direction_handler, "get_rc3_run_service", lambda: Projects(series_id, project_fails))
    monkeypatch.setattr(firestore_module, "get_db", lambda: "db")
    monkeypatch.setattr(rc3_background_bible, "BibleStore", Store)
    return roots


@pytest.mark.parametrize(("series_id", "root"), [("s1", "series/s1"), (None, "projects/p1")])
@pytest.mark.asyncio
async def test_a_read_that_succeeds_returns_the_rooms_and_no_failure(monkeypatch, series_id, root):
    roots = _install(monkeypatch, series_id=series_id)
    assert await direction_handler._bible_room_read("p1") == (ROOMS, False)
    assert await direction_handler._bible_rooms("p1") == ROOMS  # the v1 wrapper: unchanged
    assert roots == [root, root]


@pytest.mark.parametrize("where", ["the Bible", "the project"])
@pytest.mark.asyncio
async def test_a_read_that_fails_is_reported_and_the_v1_wrapper_still_gives_an_empty_map(monkeypatch, caplog, where):
    _install(monkeypatch, project_fails=where == "the project", read_fails=where == "the Bible")
    with caplog.at_level(logging.WARNING):
        assert await direction_handler._bible_room_read("p1") == ({}, True)
    assert [r.levelno for r in caplog.records if "could not read the Background Bible" in r.getMessage()] == \
        [logging.WARNING]
    assert await direction_handler._bible_rooms("p1") == {}


@pytest.mark.asyncio
async def test_a_place_with_no_room_is_roomless_never_unavailable(monkeypatch):
    _install(monkeypatch)
    rooms, failed = await direction_handler._bible_room_read("p1")
    assert "L_DREAM" not in rooms and failed is False
    assert direction_handler._unavailable_places(SCRIPT, failed) == frozenset()


def test_a_failed_read_makes_every_script_place_unavailable():
    assert direction_handler._unavailable_places(SCRIPT, True) == frozenset({"L_DREAM", "L_HOST_STUDIO_APARTMENT"})
    assert direction_handler._unavailable_places(SCRIPT, False) == frozenset()
    assert direction_handler._unavailable_places(None, True) == frozenset()
    assert direction_handler._unavailable_places({"scenes": []}, True) == frozenset()
