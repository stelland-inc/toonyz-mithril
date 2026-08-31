"""Backend scene/clip uid backfill (#806)."""

from app.core.clip_uids import backfill_scene_and_clip_uids, new_uid


def scene(clips=None, **overrides):
    doc = {"sceneTitle": "S", "clips": clips if clips is not None else []}
    doc.update(overrides)
    return doc


def test_mints_a_uid_for_every_scene_and_clip():
    scenes = backfill_scene_and_clip_uids(
        [scene(clips=[{"clipIndex": 0}, {"clipIndex": 1}]), scene(clips=[{"clipIndex": 0}])]
    )

    uids = [s["sceneUid"] for s in scenes] + [
        c["clipUid"] for s in scenes for c in s["clips"]
    ]
    assert all(uids)
    assert len(set(uids)) == len(uids)


def test_preserves_existing_uids():
    scenes = backfill_scene_and_clip_uids(
        [
            scene(
                sceneUid="s-keep",
                clips=[{"clipIndex": 0, "clipUid": "c-keep"}, {"clipIndex": 1}],
            )
        ]
    )

    assert scenes[0]["sceneUid"] == "s-keep"
    assert scenes[0]["clips"][0]["clipUid"] == "c-keep"
    assert scenes[0]["clips"][1]["clipUid"] not in ("", None, "c-keep")


def test_survives_a_delete_and_reorder():
    saved = [
        {"clipIndex": 0, "clipUid": "c-a"},
        {"clipIndex": 1, "clipUid": "c-b"},
        {"clipIndex": 2, "clipUid": "c-c"},
    ]
    scenes = backfill_scene_and_clip_uids(
        [scene(sceneUid="s1", clips=[saved[2], saved[0]])]
    )

    assert [c["clipUid"] for c in scenes[0]["clips"]] == ["c-c", "c-a"]


def test_tolerates_malformed_input():
    assert backfill_scene_and_clip_uids(None) is None
    assert backfill_scene_and_clip_uids("nope") == "nope"
    # A scene with no clips key, a non-list clips value, and a non-dict member.
    scenes = backfill_scene_and_clip_uids(
        [{"sceneTitle": "no clips"}, scene(clips="oops"), scene(clips=["oops"]), "not a scene"]
    )
    assert scenes[0]["sceneUid"]
    assert scenes[1]["clips"] == "oops"
    assert scenes[2]["clips"] == ["oops"]
    assert scenes[3] == "not a scene"


def test_uid_shape_matches_nanoid():
    uid = new_uid()
    assert len(uid) == 21
    assert new_uid() != uid
