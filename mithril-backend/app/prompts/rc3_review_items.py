"""Mithril-owned 07 block (#1077 S2): review items from accepted rules, each tried offline and kept by a trial.

``REVIEW_ITEMS`` is empty until a trial keeps an item, and then nothing is appended to 07, so 07's text and hash are
unchanged. Same size limit, rule-ID and package-author review as ``rc3_learned_rules``.
"""

from __future__ import annotations

from app.prompts.rc3_learned_rules import MAX_CHARS, MAX_LINES, block_problems
from app.prompts.rc3_learned_rules import render_block as _render

__all__ = ["MAX_CHARS", "MAX_LINES", "REVIEW_ITEMS", "block_problems", "render_block"]

# 07 trials (``rc3_candidates.REVIEW_CANDIDATES``) render this same heading, so what is kept is what ships. Matching a
# finding to an item relies on the bracketed ID it asks for (``scripts/rc3_eval/trial.py`` ``beats_flagged_by_findings``).
HEADING = (
    "REVIEW ITEMS: also review against the numbered items below. Start the observation of any finding that comes from "
    "one of them with that item's ID in brackets, such as [R001] (the ID is in brackets at the end of the item)."
)

REVIEW_ITEMS: tuple[tuple[str, str], ...] = ()


def render_block(lines: tuple[tuple[str, str], ...] | list[tuple[str, str]]) -> str:
    """The numbered block for ``lines``; empty when there are none."""
    from app.prompts import rc3_learned_rules

    block = _render(lines)
    return block.replace(rc3_learned_rules.HEADING, HEADING, 1) if block else ""
