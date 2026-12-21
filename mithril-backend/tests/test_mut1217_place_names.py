"""Surviving mutants of ``rc4_place_names.zone_names`` (bugfix mutation run 2, 2026-12-17): a scene graph whose scene
carries no id gets no names. Invented data only (P6). Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.core import rc4_place_names as place_names
from tests.test_rc4_place_names import (  # noqa: F401 - autouse fixture: the v2 readers
    _doc,
    _rooms,
    registered,
)


@pytest.mark.parametrize("scene_id", ["missing", "", None])
def test_a_scene_graph_without_a_scene_id_gets_no_names(scene_id):
    doc = _doc()
    want = place_names.zone_names(doc, _rooms())
    assert set(want) == {"SCENE_03"}
    entry = copy.deepcopy(doc["sceneGraphs"]["SCENE_03"])  # the same shots, bound to the same one layout
    if scene_id == "missing":
        del entry["graph"]["scene"]["scene_id"]
    else:
        entry["graph"]["scene"]["scene_id"] = scene_id
    doc["sceneGraphs"]["SCENE_X"] = entry
    assert place_names.zone_names(doc, _rooms()) == want
