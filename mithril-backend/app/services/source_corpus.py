"""RLM PoC P2-1: the episode range as one corpus, the ``source`` both analyzers read.

``source`` is the input of ``poc/rlm-analyzer/analyzer.schema.json``: episodes in story order, paragraphs numbered per
episode by ``rc3_script.split_paragraphs``. ``textDigests`` ties each episode to the text it was cut from, in the form
RC3 runs record (``rc3_source_version``): the same digest means the same paragraph IDs. Nothing is stored or sent.
Paragraphs are numbered by line, so every arm runs with ``rc3_line_paragraphs_enabled`` on (the pipeline then numbers
them the same way); the digests match a run's only for a project scripted from its chapter, not from split parts.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_script, rc3_source_version
from app.services import firestore

# "12화. title" on its own line, as a whole-series text file marks each episode.
_HEADING = re.compile(r"^(\d+)화\..*$", re.MULTILINE)


def split_episodes(text: str) -> list[tuple[str, str]]:
    """``[("ep01", body)]`` of a one-file series. Headings must run 1, 2, 3…, so a missed or false one raises."""
    head, *rest = _HEADING.split(text.lstrip("\ufeff"))
    numbers = [int(n) for n in rest[::2]]
    if head.strip() or not numbers or numbers != list(range(1, len(numbers) + 1)):
        raise ValueError(f"episode headings must start the text and run from 1 without gaps, got {numbers}")
    return [(f"ep{n:02d}", body) for n, body in zip(numbers, rest[1::2])]


def build(episodes: list[tuple[str, str]]) -> dict[str, Any]:
    """``{source, textDigests}`` of ``[(episode, text)]`` in story order. An episode without text raises."""
    source = [{"episode": name, "paragraphs": rc3_script.split_paragraphs(text, rc3_script.PARAGRAPH_SPLIT_LINE)}
              for name, text in episodes]
    empty = [e["episode"] for e in source if not e["paragraphs"]]
    if empty or not source:
        raise ValueError(f"no text for {empty or 'any episode'}")
    names, texts = [n for n, _ in episodes], [t for _, t in episodes]
    return {"source": source, "textDigests": dict(zip(names, rc3_source_version.part_digests(texts)))}


async def load_series(project_id: str) -> dict[str, Any]:
    """The corpus of ``project_id``'s series up to and including it, from each project's chapter text."""
    earlier = await firestore.get_rc3_run_service().earlier_projects(project_id)  # nearest first
    return build([(p, await firestore._rc3_chapter_text(p) or "") for p in [*reversed(earlier), project_id]])
