"""Per-part storyboard write before Direction Analysis is chained (#956)."""

import asyncio

from app.services.firestore import StoryboardService


class _Snap:
    def __init__(self, ref):
        self.reference = ref
        self.id = ref.path.rsplit("/", 1)[-1]


class _Doc:
    def __init__(self, store, path):
        self.store, self.path = store, path

    def collection(self, name):
        return _Coll(self.store, f"{self.path}/{name}")

    def document(self, name):  # parity with real client chains
        return _Doc(self.store, f"{self.path}/{name}")

    async def set(self, data, merge=False):
        if merge and self.path in self.store:
            self.store[self.path] = {**self.store[self.path], **data}
        else:
            self.store[self.path] = dict(data)

    async def delete(self):
        self.store.pop(self.path, None)


class _Coll:
    def __init__(self, store, path):
        self.store, self.path = store, path

    def document(self, name):
        return _Doc(self.store, f"{self.path}/{name}")

    async def get(self):
        depth = self.path.count("/") + 1
        return [
            _Snap(_Doc(self.store, p))
            for p in sorted(self.store)
            if p.startswith(self.path + "/") and p.count("/") == depth
        ]


class _Db:
    def __init__(self):
        self.store: dict[str, dict] = {}

    def collection(self, name):
        return _Coll(self.store, name)


def _service():
    svc = StoryboardService.__new__(StoryboardService)
    svc.db = _Db()
    return svc


def _scenes(*clip_counts: int, tag: str) -> list[dict]:
    return [
        {
            "sceneTitle": f"{tag}-scene-{i}",
            "clips": [{"story": f"{tag}-{i}-{j}", "videoPrompt": ""} for j in range(n)],
        }
        for i, n in enumerate(clip_counts)
    ]


def _save(svc, scenes, part_index=0):
    asyncio.run(
        svc.save_storyboard_part("p1", part_index, scenes, [], genre="drama")
    )


def _clip_paths(svc, part_index=0):
    prefix = f"projects/p1/storyboard/data/parts/part_{part_index}/scenes/"
    return sorted(p for p in svc.db.store if p.startswith(prefix) and "/clips/" in p)


def test_writes_every_clip_to_the_per_part_path():
    svc = _service()
    _save(svc, _scenes(1, 2, 1, tag="new"))

    assert len(_clip_paths(svc)) == 4
    clip = svc.db.store["projects/p1/storyboard/data/parts/part_0/scenes/scene_1/clips/clip_1"]
    assert clip["story"] == "new-1-1"
    assert clip["clipIndex"] == 1
    assert clip["partIndex"] == 0


def test_regenerate_replaces_the_previous_storyboard():
    svc = _service()
    _save(svc, _scenes(2, 2, 1, tag="old"))
    _save(svc, _scenes(1, 1, tag="new"))

    # The old storyboard had 5 clips across 3 scenes; none of the extras may survive,
    # or DA would read them as part of the new storyboard.
    assert len(_clip_paths(svc)) == 2
    stories = {svc.db.store[p]["story"] for p in _clip_paths(svc)}
    assert stories == {"new-0-0", "new-1-0"}
    assert "projects/p1/storyboard/data/parts/part_0/scenes/scene_2" not in svc.db.store


def test_other_parts_are_untouched():
    svc = _service()
    _save(svc, _scenes(2, tag="p1"), part_index=1)
    _save(svc, _scenes(1, tag="p0"), part_index=0)

    assert len(_clip_paths(svc, part_index=1)) == 2
    assert len(_clip_paths(svc, part_index=0)) == 1
