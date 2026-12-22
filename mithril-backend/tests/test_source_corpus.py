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


@pytest.fixture
def seeded(monkeypatch):
    class Service:
        async def earlier_projects(self, project_id):
            return PROJECTS[: PROJECTS.index(project_id)][::-1]  # nearest first, as the real one

    async def chapter(project_id):
        return DOCS[f"projects/{project_id}/chapter/data"]["content"]

    monkeypatch.setattr(firestore, "get_rc3_run_service", Service)
    monkeypatch.setattr(firestore, "_rc3_chapter_text", chapter)


def test_the_series_loads_in_story_order_with_the_same_ids_twice(seeded):
    corpus = asyncio.run(source_corpus.load_series(PROJECTS[-1]))
    assert corpus == asyncio.run(source_corpus.load_series(PROJECTS[-1]))
    assert [e["episode"] for e in corpus["source"]] == PROJECTS
    assert all(e["paragraphs"][0]["id"] == "P0001" for e in corpus["source"])
    text = DOCS[f"projects/{PROJECTS[0]}/chapter/data"]["content"]
    assert corpus["textDigests"][PROJECTS[0]] == hashlib.sha256(text.encode()).hexdigest()
    source = SCHEMA["properties"]["input"]["properties"]["source"]
    Draft202012Validator({"$defs": SCHEMA["$defs"], **source}).validate(corpus["source"])


def test_an_episode_without_text_is_refused():
    with pytest.raises(ValueError, match="ep02"):
        source_corpus.build([("ep01", "본문"), ("ep02", " \n")])


def test_a_one_file_series_splits_on_its_headings():
    assert source_corpus.split_episodes("\ufeff1화. 가\n하나\n2화. 나\n둘\n") == [("ep01", "\n하나\n"), ("ep02", "\n둘\n")]
    for broken in ("머리말\n1화. 가\n", "1화. 가\n하나\n3화. 다\n셋\n", "본문"):
        with pytest.raises(ValueError):
            source_corpus.split_episodes(broken)
