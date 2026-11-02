"""#987 child 3: the backfill fills only missing `directionAnalysis.videoPrompts`, dry run writes nothing."""

import copy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from backfill_da_video_prompts import backfill, missing_video_prompts  # noqa: E402

from app.core.video_prompt import assemble_video_prompts  # noqa: E402

_CASES = json.loads((Path(__file__).parent / "fixtures" / "video_prompt_parity.json").read_text("utf-8"))["cases"]
_BEAT = next(c["doc"] for c in _CASES if c["expected"]["format"] == "beat")
_LEGACY = next(c["doc"] for c in _CASES if c["expected"]["format"] == "legacy")


class FakeSnap:
    def __init__(self, ref, data):
        self.reference, self.id, self._data = ref, ref.id, data

    def to_dict(self):
        return copy.deepcopy(self._data)


class FakeRef:
    """A Firestore-ish node: a doc holds data and child collections; a collection holds docs."""

    def __init__(self, store, path):
        self.store, self.path, self.id = store, path, (path[-1] if path else "")

    def collection(self, name):
        return FakeRef(self.store, self.path + (name,))

    def document(self, name):
        return FakeRef(self.store, self.path + (name,))

    async def get(self):
        n = len(self.path)
        # collection: direct child docs (including docs that exist only as a path parent)
        names = sorted({p[n] for p in self.store.docs if len(p) > n and p[:n] == self.path})
        return [FakeSnap(FakeRef(self.store, self.path + (name,)), self.store.docs.get(self.path + (name,), {})) for name in names]

    async def update(self, fields):
        self.store.writes.append((self.path, fields))
        for dotted, value in fields.items():
            head, *rest = dotted.split(".")
            node = self.store.docs[self.path]
            node = node.setdefault(head, {})
            for key in rest[:-1]:
                node = node.setdefault(key, {})
            if rest:
                node[rest[-1]] = value
            else:
                self.store.docs[self.path][head] = value


class FakeDb(FakeRef):
    def __init__(self, docs):
        self.docs, self.writes = docs, []
        super().__init__(self, ())

    def collection(self, name):
        return FakeRef(self, (name,))


def _clip_path(project, kind, scene=0, clip=0, part=0):
    base = ("projects", project, "storyboard", "data")
    if kind == "part":
        base += ("parts", f"part_{part}")
    return base + ("scenes", f"scene_{scene}", "clips", f"clip_{clip}")


def _db():
    return FakeDb(
        {
            ("projects", "p1"): {},
            _clip_path("p1", "part", clip=0): {"directionAnalysis": copy.deepcopy(_BEAT), "videoPromptA": "keep"},
            _clip_path("p1", "part", clip=1): {"directionAnalysis": copy.deepcopy(_LEGACY)},
            _clip_path("p1", "flat", clip=0): {"directionAnalysis": copy.deepcopy(_LEGACY)},
            _clip_path("p1", "part", clip=2): {"videoPromptA": "no da"},
            ("projects", "p2"): {},
            _clip_path("p2", "part", clip=0): {"directionAnalysis": copy.deepcopy(_BEAT)},
        }
    )


def test_needs_nothing_when_all_variants_stored_or_no_da():
    stored = {**_LEGACY, "videoPrompts": assemble_video_prompts(_LEGACY)}
    assert missing_video_prompts({"directionAnalysis": stored}) is None
    assert missing_video_prompts({}) is None
    assert missing_video_prompts({"directionAnalysis": {}}) is None


def test_partial_stored_prompts_are_refilled():
    partial = {**_LEGACY, "videoPrompts": {"format": "legacy", "A": "x"}}
    assert missing_video_prompts({"directionAnalysis": partial}) == assemble_video_prompts(_LEGACY)


@pytest.mark.asyncio
async def test_dry_run_writes_nothing_and_counts_by_format():
    db = _db()
    counts = await backfill(db, None, apply=False)
    assert db.writes == []
    assert counts["missing_beat"] == 2 and counts["missing_legacy"] == 2
    assert counts["clips"] == 5 and counts["written"] == 0


@pytest.mark.asyncio
async def test_apply_fills_both_paths_writing_only_the_nested_field_then_is_a_no_op():
    db = _db()
    counts = await backfill(db, None, apply=True)
    assert counts["written"] == 4
    assert all(list(fields) == ["directionAnalysis.videoPrompts"] for _, fields in db.writes)
    part_clip = db.docs[_clip_path("p1", "part", clip=0)]
    assert part_clip["directionAnalysis"]["videoPrompts"] == assemble_video_prompts(_BEAT)
    assert part_clip["videoPromptA"] == "keep"
    assert "videoPromptVersion" not in part_clip["directionAnalysis"]
    assert db.docs[_clip_path("p1", "flat", clip=0)]["directionAnalysis"]["videoPrompts"]["format"] == "legacy"
    assert "directionAnalysis" not in db.docs[_clip_path("p1", "part", clip=2)]

    db.writes.clear()
    again = await backfill(db, None, apply=True)
    assert db.writes == [] and again["written"] == 0
    assert again["missing_beat"] == 0 and again["missing_legacy"] == 0


@pytest.mark.asyncio
async def test_project_filter():
    db = _db()
    counts = await backfill(db, "p2", apply=True)
    assert counts["projects"] == 1 and counts["written"] == 1
    assert all(path[1] == "p2" for path, _ in db.writes)
