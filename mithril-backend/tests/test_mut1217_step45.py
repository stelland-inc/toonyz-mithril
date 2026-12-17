"""Surviving mutants of ``rc3_step45_consistency._staging_shot`` (bugfix mutation run 2, 2026-12-17): the staged shot
of the current scene graph that holds a shot, found by its scene, never by the graph's identity. Invented data only
(P6). Offline and $0."""

from __future__ import annotations

import copy

from app.core import rc3_step45_consistency as s45
from app.core import rc4_place_names as place_names
from tests.test_rc4_place_names import (  # noqa: F401 - autouse fixture: the v2 readers
    _doc,
    _rooms,
    registered,
)

SHOT = "S03_SH02"


def _graph_shot(doc, scene, shot_id):
    return next(s for s in doc["sceneGraphs"][scene]["graph"]["scene"]["shots"] if s["shot_id"] == shot_id)


def test_the_staged_shot_is_found_with_its_path_in_the_stored_document():
    doc = _doc()
    path, shot = s45._staging_shot(doc, SHOT)
    assert path == "sceneGraphs.SCENE_03.graph.scene.shots[1]"
    assert shot["shot_id"] == SHOT and shot["camera"] == _graph_shot(doc, "SCENE_03", SHOT)["camera"]
    assert s45._staging_shot(doc, "S02_SH02")[0] == "sceneGraphs.SCENE_02.graph.scene.shots[1]"


def test_the_staged_shot_is_found_when_the_graph_read_is_a_copy_with_the_places_names():
    named = place_names.named(_doc(), _rooms())
    assert s45._staging_shot(named, SHOT)[0] == "sceneGraphs.SCENE_03.graph.scene.shots[1]"


def test_framing_carries_the_staged_camera_of_the_shot():
    doc = _doc()
    camera = _graph_shot(doc, "SCENE_03", SHOT)["camera"]
    camera.update(size="MS", angle="pov")
    out = s45.framing(doc, [{"shot_id": SHOT}])
    assert out[0]["framing"]["angle"] == s45.POV_NAME and out[0]["framing"]["size"].startswith("MS (")


def test_a_shot_in_no_current_graph_has_no_staged_shot_even_beside_an_empty_graph_entry():
    """A ``sceneGraphs`` entry may be stored as null; a shot no graph holds is read as without staging, never raised."""
    doc = _doc()
    doc["sceneGraphs"]["SCENE_09"] = None
    assert s45._staging_shot(doc, "S09_SH01") is None
    facts = [{"shot_id": "S09_SH01"}]
    assert s45.framing(doc, facts) == facts
    stale = copy.deepcopy(doc)
    stale["sceneGraphDigest"] = "older"
    assert s45._staging_shot(stale, SHOT) is None


def test_a_scene_of_one_shot_finds_that_shot():
    doc = _doc()
    scene = doc["sceneGraphs"]["SCENE_02"]["graph"]["scene"]
    scene["shots"] = scene["shots"][:1]
    path, shot = s45._staging_shot(doc, "S02_SH01")
    assert path == "sceneGraphs.SCENE_02.graph.scene.shots[0]" and shot["shot_id"] == "S02_SH01"
