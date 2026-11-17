"""RC4 E0: the read-only background inventory (pure analysis + the gathering script's helpers)."""

import asyncio
import importlib.util
from pathlib import Path

import pytest

from app.core import rc3_background_inventory as inv

_SPEC = importlib.util.spec_from_file_location(
    "rc3_e0_inventory", Path(__file__).parent.parent / "scripts" / "rc3_e0_inventory.py")
e0 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(e0)


def row(project, bg, name, *, key=None, place_ids=(), images=(), record=None, scenes=0, shots=0,
        description="", series=None, source=None, pipeline="rc3", openings=()):
    return {
        "projectId": project, "projectName": project, "projectType": "text-to-video-rc3", "pipeline": pipeline,
        "seriesId": series, "backgroundId": bg, "name": name, "description": description,
        "placeIds": list(place_ids), "locationNumber": None, "placeKey": key or f"unlinked:{project}/{bg}",
        "images": [{"angle": "medium", "imageRef": i, "faces": None, "rc3View": False} for i in images],
        "referenceAnalysis": None, "record": record, "seriesSource": source,
        "scenes": scenes, "shots": shots, "openings": list(openings),
    }


# --- helpers ---------------------------------------------------------------------------------


def test_owner_and_image_key():
    assert inv.owner("나린의 자취방") == "나린"
    assert inv.owner("Mina's kitchen") == "Mina"
    assert inv.owner("학교 복도") is None
    assert inv.image_key("https://cdn.example.com/a/b.png?sig=1") == inv.image_key("https://s3.other/a/b.png")


def test_distinct_episodes_groups_copies_only():
    text = "그날 밤 나린은 자취방 창문을 열고 오래도록 하늘을 바라보았다. " * 20
    other = "다음 날 아침 학교 복도에서 민준은 낯선 전학생과 마주쳤다. 둘은 말없이 지나쳤다. " * 20
    groups = inv.distinct_episodes({"p1": text, "p2": text + "끝.", "p3": other, "p4": ""})
    assert groups["p1"] == groups["p2"]
    assert groups["p3"] != groups["p1"]
    assert groups["p4"] == "p4"


# --- candidates ------------------------------------------------------------------------------


def test_same_image_file_is_a_high_same_room_candidate():
    a = row("p1", "b1", "자취방", images=["https://x/img/1.png"])
    b = row("p2", "b9", "방", images=["https://y/img/1.png?v=2"])
    [c] = inv.candidates([a, b], lambda r: "s")
    assert (c["relationship"], c["confidence"]) == ("same_room", "high")
    assert c["action"] == "human review; nothing merged"


def test_series_copy_is_high():
    a = row("p1", "b1", "자취방")
    b = row("p2", "b2", "자취방", source={"projectId": "p1", "docId": "b1"})
    [c] = inv.candidates([a, b], lambda r: "s")
    assert c["relationship"] == "same_room" and c["confidence"] == "high"
    assert {"series_copy", "same_name"} <= {e["kind"] for e in c["evidence"]}


def test_same_place_key_without_contents_is_another_angle():
    a = row("p1", "b1", "자취방 낮", key="L_ROOM", place_ids=["L_ROOM"])
    b = row("p1", "b2", "자취방 밤", key="L_ROOM", place_ids=["L_ROOM"])
    [c] = inv.candidates([a, b], lambda r: "s")
    assert (c["relationship"], c["confidence"]) == ("same_location_other_angle", "medium")


def test_same_place_with_matching_contents_is_same_room():
    elements = {"elements": [{"element": "bed"}, {"element": "desk"}, {"element": "window"}]}
    a = row("p1", "b1", "Room A", key="L_ROOM", place_ids=["L_ROOM"], record=elements)
    b = row("p2", "b2", "Room B", key="L_ROOM", place_ids=["L_ROOM"], record=elements)
    [c] = inv.candidates([a, b], lambda r: "s")
    assert (c["relationship"], c["confidence"]) == ("same_room", "medium")


def test_same_owner_other_room_type_is_same_environment_low():
    a = row("p1", "b1", "나린의 주방")
    b = row("p1", "b2", "나린의 침실")
    [c] = inv.candidates([a, b], lambda r: "s")
    assert (c["relationship"], c["confidence"]) == ("same_environment_other_room", "low")


def test_a_shared_doc_id_across_projects_is_a_project_copy():
    a = row("p1", "same", "대학 도서관")
    b = row("p2", "same", "대학 도서관")
    assert a["placeKey"] != b["placeKey"]  # unlinked keys never group two projects implicitly
    [c] = inv.candidates([a, b], lambda r: "all")
    assert (c["relationship"], c["confidence"]) == ("same_room", "high")
    assert "same_doc_id" in {e["kind"] for e in c["evidence"]}


def test_unrelated_and_other_scope_pairs_are_not_candidates():
    a = row("p1", "b1", "학교 복도")
    b = row("p2", "b2", "카페")
    assert inv.candidates([a, b], lambda r: "s") == []
    same = row("p3", "b3", "학교 복도")
    assert inv.candidates([a, same], lambda r: r["projectId"]) == []


# --- ranking ---------------------------------------------------------------------------------


def test_copies_count_as_one_episode_and_lose_the_continuity_bonus():
    rows = [row("p1", "b1", "자취방", key="K", scenes=3, shots=8),
            row("p2", "b2", "자취방", key="K", scenes=3, shots=8)]
    copies = inv.places(rows, {"p1": "p1", "p2": "p1"})[0]
    distinct = inv.places(rows, {"p1": "p1", "p2": "p2"})[0]
    assert copies["episodes"] == 1 and copies["duplicateEpisodeCopies"] == 1 and not copies["crossEpisode"]
    assert distinct["episodes"] == 2 and distinct["crossEpisode"] and distinct["recurring"]
    # copies: 3·1 episode + 3 scenes + 0.25·8 shots (the busiest copy) + 2 projects = 10
    # distinct: 3·2 + 6 scenes + 0.25·16 shots + 2 projects + 4 continuity = 22
    assert copies["score"] == 10.0 and distinct["score"] == 22.0
    assert (copies["scenes"], copies["scenesAllCopies"], copies["shotsAllCopies"]) == (3, 6, 16)


def test_one_place_with_several_backgrounds_counts_its_use_once_per_project():
    rows = [row("p1", "b1", "자취방", key="K", scenes=4, shots=10),
            row("p1", "b2", "자취방 밤", key="K", scenes=4, shots=10)]
    [r] = inv.places(rows, {"p1": "p1"})
    assert (r["backgrounds"], r["scenes"], r["shots"]) == (2, 4, 10)
    assert r["recurring"]  # 4 scenes in one episode ≥ the threshold of 3


def test_ranking_order_and_rank_numbers():
    rows = [row("p1", "b1", "a", key="A", scenes=1), row("p1", "b2", "b", key="B", scenes=5)]
    ranked = inv.places(rows, {"p1": "p1"})
    assert [(r["placeKey"], r["rank"]) for r in ranked] == [("B", 1), ("A", 2)]


# --- completeness ----------------------------------------------------------------------------


def test_completeness_marks_unknowns_and_never_infers_dimensions():
    bare = inv.completeness([row("p1", "b1", "room", images=["u1"])])
    assert bare["objectInventory"] == "unknown" and bare["roomDimensions"] == "unknown"
    master = row("p1", "b2", "room", images=["u1", "u2"])
    master["images"][1]["angle"] = "master"
    assert inv.completeness([master])["cameraPerspective"] == "unknown"  # a master is not a viewpoint
    assert bare["doorsAndWindows"] == "unknown" and bare["connectedRoomEvidence"] == "unknown"

    record = {"elements": [{"element": "door", "wall": "far"}, {"element": "창문", "wall": "left"},
                           {"element": "bed", "wall": "right"}, {"element": "desk", "wall": "left"},
                           {"element": "lamp", "wall": "behind"}, {"element": "문서 더미", "wall": "far"}]}
    m = row("p1", "b1", "room", images=["u1", "u2"], record=record)
    m["images"][0].update(rc3View=True, faces="N")
    full = inv.completeness([m], {"openings": ["door to hallway"]})
    assert full["objectInventory"] == "known" and full["objects"] == 6
    assert (full["doors"], full["windows"]) == (1, 1)  # "문서" (documents) is not a door
    assert full["doorsAndWindows"] == "partial" and full["spatialRelationships"] == "partial"
    assert full["multiAngleReferences"] == "partial" and full["platesFacing"] == ["N"]
    assert full["connectedRoomEvidence"] == "partial" and full["roomDimensions"] == "unknown"


# --- the gathering script ----------------------------------------------------------------------


class _Snap:
    def __init__(self, ref, data):
        self.reference, self.id, self._data = ref, ref.id, data
        self.exists = data is not None

    def to_dict(self):
        return dict(self._data) if self._data is not None else None


class _Ref:
    """A tiny in-memory Firestore tree: ``{collection: {docId: (data, {sub collections})}}``."""

    def __init__(self, tree, doc_id="root", data=None):
        self.tree, self.id, self.data = tree, doc_id, data

    def collection(self, name):
        return _Col(self.tree.setdefault(name, {}))

    async def get(self):
        return _Snap(self, self.data)


class _Col:
    def __init__(self, docs):
        self.docs = docs

    def document(self, doc_id):
        data, sub = self.docs.get(doc_id, (None, {}))
        return _Ref(sub, doc_id, data)

    async def stream(self):
        for doc_id, (data, sub) in self.docs.items():
            if data is not None:
                yield _Snap(_Ref(sub, doc_id, data), data)


def test_pipeline_a_use_counts_scenes_and_clips_by_location_number():
    clips = {"c1": ({"backgroundId": "1-1"}, {}), "c2": ({"backgroundId": "1-3"}, {}),
             "c3": ({"backgroundId": "2-1"}, {}), "c4": ({"backgroundId": ""}, {})}
    tree = {"storyboard": {"data": ({}, {"scenes": {
        "s1": ({"n": 1}, {"clips": clips}),
        "s2": ({"n": 2}, {"clips": {"c5": ({"backgroundId": "1-1"}, {})}}),
    }})}}
    use = asyncio.run(e0._pipeline_a_use(_Ref(tree)))
    assert use == {"1": {"scenes": 2, "shots": 3}, "2": {"scenes": 1, "shots": 1}}


def test_location_number_follows_the_frontend_rule():
    assert e0.location_number({"locationNumber": "7", "name": "Background 2"}) == "7"
    assert e0.location_number({"name": "Background 3"}) == "3"
    assert e0.location_number({"name": "대학 도서관"}) == ""


def test_images_of_adds_the_master_once():
    doc = {"angles": [{"angle": "front", "imageRef": "u1"}, {"angle": "side", "imageRef": ""}],
           "referenceImageRef": "u0", "masterImageRef": "u1"}
    assert [(i["angle"], i["imageRef"]) for i in e0.images_of(doc)] == [("front", "u1"), ("master", "u0")]


def test_pipeline_a_use_keeps_non_slot_clips_apart():
    tree = {"storyboard": {"data": ({}, {"scenes": {"s1": ({"n": 1}, {"clips": {
        "c1": ({"backgroundId": "Front View"}, {}), "c2": ({"backgroundId": "3-2"}, {})}})}})}}
    use = asyncio.run(e0._pipeline_a_use(_Ref(tree)))
    assert use == {"<not a slot>": {"scenes": 1, "shots": 1}, "3": {"scenes": 1, "shots": 1}}


def test_rc3_use_reads_the_latest_ready_run_and_its_latest_direction():
    # the newest direction has no graphs: openings come from the newest one that has them
    old = {"createdAt": "1", "direction": {"shots": [{"scene_id": "s1"}]},
           "sceneGraphs": {"s1": {"graph": {"scene": {"geography": {"openings": [{"description": "door to hall"}]}}}}}}
    new = {"createdAt": "2", "direction": {"shots": [{"scene_id": "s1"}, {"scene_id": "s1"}, {"scene_id": "s2"}]}}
    script = {"scenes": [{"scene_id": "s1", "location_ref": "L_A"}, {"scene_id": "s2", "location_ref": "L_B"}]}
    tree = {"rc3Runs": {
        "r_failed": ({"createdAt": "9", "status": "failed", "script": script}, {}),
        "r_no_direction": ({"createdAt": "7", "status": "ready", "script": script}, {}),
        "r_ready": ({"createdAt": "5", "status": "ready", "script": script},
                    {"directions": {"d1": (old, {}), "d2": (new, {})}}),
    }}
    out = asyncio.run(e0._rc3_use(_Ref(tree)))
    assert out["runId"] == "r_ready"
    assert out["use"]["L_A"] == {"scenes": 1, "shots": 2, "openings": ["door to hall"]}
    assert out["use"]["L_B"] == {"scenes": 1, "shots": 1, "openings": []}


def test_analyse_counts_and_vision_estimate():
    text = "나린은 자취방에서 오래도록 창밖을 바라보며 생각에 잠겼다. " * 30
    rows = [row("p1", "b1", "나린의 자취방", key="K", images=["u1", "u2"], scenes=3, shots=6),
            row("p2", "b2", "나린의 자취방", key="K", images=["u3"], scenes=3, shots=6),
            row("p3", "b3", "카페", images=["u4"])]
    data = {"rows": rows, "texts": {"p1": text, "p2": text, "p3": ""},
            "projects": [{"projectId": p, "pipeline": "rc3", "seriesId": "S" if p != "p3" else None} for p in ("p1", "p2", "p3")]}
    out = e0.analyse(data, top=1)
    assert out["counts"]["backgrounds"] == 3 and out["counts"]["places"] == 2
    assert out["counts"]["distinctEpisodes"] == 2 and out["duplicateEpisodeGroups"] == [["p1", "p2"]]
    assert out["counts"]["unlinked"] == 1 and out["counts"]["series"] == 1
    assert out["ranking"][0]["placeKey"] == "K" and out["ranking"][0]["duplicateEpisodeCopies"] == 1
    assert list(out["completeness"]) == ["K"]
    assert out["visionCost"]["allImages"] == 4 and out["visionCost"]["topImages"] == 3
    assert all(c["action"] == "human review; nothing merged" for c in out["candidates"])
    assert "description" not in out["backgrounds"][0]


def test_block_writes_refuses_every_write_entry_point():
    saved = [(cls, name, cls.__dict__.get(name)) for cls, name in e0.write_methods()]
    try:
        e0.block_writes()
        for cls, name, _ in saved:
            with pytest.raises(RuntimeError, match="read-only"):
                getattr(cls, name)(None)
    finally:
        for cls, name, original in saved:
            if original is None:
                delattr(cls, name)
            else:
                setattr(cls, name, original)
