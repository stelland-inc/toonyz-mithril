"""RLM PoC P2-1: the corpus keeps the same paragraph IDs when loaded again, and is what the analyzers accept."""

import asyncio
import hashlib
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from app.services import firestore, source_corpus
from scripts import rlm_poc_reset

SCHEMA = json.loads((Path(__file__).resolve().parents[2] / "poc/rlm-analyzer/analyzer.schema.json").read_text("utf-8"))
DOCS = rlm_poc_reset.seed()
PROJECTS = [f"rlm-poc-ep{n:02d}" for n in range(1, 9)]
PARTS: dict[str, list[str]] = {}


def _load(project, text=None, part_index=None):
    text = DOCS[f"projects/{project}/chapter/data"]["content"] if text is None else text
    return asyncio.run(source_corpus.load_series(project, text, part_index))


@pytest.fixture
def seeded(monkeypatch):
    class Service:
        async def earlier_projects(self, project_id):
            return PROJECTS[: PROJECTS.index(project_id)][::-1]  # nearest first, as the real one

    async def chapter(project_id):
        return DOCS[f"projects/{project_id}/chapter/data"]["content"]

    monkeypatch.setattr(firestore, "get_rc3_run_service", Service)
    async def parts(project_id):
        return PARTS.get(project_id, [])

    monkeypatch.setattr(firestore, "_rc3_chapter_text", chapter)
    monkeypatch.setattr(firestore, "_rc3_split_texts", parts)


def test_the_series_loads_in_story_order_with_the_same_ids_twice(seeded):
    corpus = _load(PROJECTS[-1])
    assert corpus == _load(PROJECTS[-1])
    assert [e["episode"] for e in corpus["source"]] == PROJECTS
    assert all(e["paragraphs"][0]["id"] == "P0001" for e in corpus["source"])
    text = DOCS[f"projects/{PROJECTS[0]}/chapter/data"]["content"]
    assert corpus["textDigests"][PROJECTS[0]] == hashlib.sha256(text.encode()).hexdigest()
    source = SCHEMA["properties"]["input"]["properties"]["source"]
    Draft202012Validator({"$defs": SCHEMA["$defs"], **source}).validate(corpus["source"])


def test_a_script_of_one_part_never_sees_a_later_part(seeded, monkeypatch):
    first, second = PROJECTS[:2]
    monkeypatch.setitem(PARTS, first, ["하나", "둘"])
    monkeypatch.setitem(PARTS, second, ["셋", "넷", "다섯"])

    def read(*args):
        return [(e["episode"], [p["text"] for p in e["paragraphs"]]) for e in _load(*args)["source"]]

    before = [(f"{first}-part01", ["하나"]), (f"{first}-part02", ["둘"])]
    assert read(second, "넷", 1) == [*before, (f"{second}-part01", ["셋"]), (f"{second}-part02", ["넷"])]
    assert read(first, "하나", None) == before[:1]
    with pytest.raises(ValueError, match="part 2"):  # split again since the job was sent
        _load(second, "셋", 1)


def test_an_episode_without_text_is_refused():
    with pytest.raises(ValueError, match="ep02"):
        source_corpus.build([("ep01", "본문"), ("ep02", " \n")])


def test_a_one_file_series_splits_on_its_headings():
    assert source_corpus.split_episodes("\ufeff1화. 가\n하나\n2화. 나\n둘\n") == [("ep01", "\n하나\n"), ("ep02", "\n둘\n")]
    for broken in ("머리말\n1화. 가\n", "1화. 가\n하나\n3화. 다\n셋\n", "본문"):
        with pytest.raises(ValueError):
            source_corpus.split_episodes(broken)
