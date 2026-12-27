"""Candidate 02 texts for eval trials (#1077 S4, S6), and candidate 07 items for the offline 07 trials (C3). Never sent unless ``RC3_CANDIDATES_ENABLED`` is on, which only the
Sandbox allows, and then only for a project whose ``rc3Candidate`` names one (the eval runner sets it on its own projects).

A candidate renders 02 as deployed (package text, language block, purpose block, then the learned-rules block) with one
change: either its own ``lines`` in place of ``LEARNED_RULES``, or a named ``variant``. Each candidate has a base and a
canon template, registered and locked like any other, named after the ``<base>_world`` variants in ``rc3_staging``.
A candidate is retired by deleting it, which orphans nothing: its lock entries go with it on the next relock.

A 07 candidate (``REVIEW_CANDIDATES``) is one line for one accepted rule. Its template is 07 as deployed with the line
added to ``REVIEW_ITEMS``, rendered by the same function and heading as the shipped block, so a kept line ships as tried.
07 candidates are only sent by ``scripts/rc3_eval/trial.py run``, never by a handler.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.rc3_canon import CANON_RULE
from app.prompts.base import PromptTemplate
from app.prompts.rc3_language import ADAPTATION, SEMANTIC_REVIEW, language_lines
from app.prompts.rc3_learned_rules import LEARNED_RULES, render_block
from app.prompts.rc3_review_items import REVIEW_ITEMS
from app.prompts.rc3_review_items import render_block as render_review_items
from app.prompts.rc3_templates import (
    ADAPTATION_SCRIPT_TEXT,
    COMMON_TEXT,
    PURPOSE_RULES_TEXT,
    SEMANTIC_REVIEW_TEXT,
    _system_text,
)
from app.prompts.story_adaptation import MODEL_NAME

NO_PURPOSE_RULES = "no_purpose_rules"


def _check_name(name: str) -> None:
    if not name.replace("_", "").isalnum() or name != name.lower():
        raise ValueError(f"candidate name {name!r} must be lowercase letters, digits and underscores")
VARIANTS = (NO_PURPOSE_RULES,)


@dataclass(frozen=True)
class Candidate:
    name: str
    version: str
    # (rule_id, text) lines used instead of LEARNED_RULES; None keeps the deployed ones.
    lines: tuple[tuple[str, str], ...] | None = None
    # A named change to 02 other than lines.
    variant: str | None = None

    def __post_init__(self) -> None:
        if self.variant is not None and self.variant not in VARIANTS:
            raise ValueError(f"candidate {self.name!r}: unknown variant {self.variant!r}")
        _check_name(self.name)


def _purpose(candidate: Candidate) -> str:
    return "" if candidate.variant == NO_PURPOSE_RULES else PURPOSE_RULES_TEXT


def _block(candidate: Candidate) -> str:
    return render_block(LEARNED_RULES if candidate.lines is None else candidate.lines)


def _system(candidate: Candidate, canon: bool) -> str:
    parts = [_system_text(ADAPTATION_SCRIPT_TEXT, ADAPTATION), _purpose(candidate), _block(candidate)]
    if canon:
        parts.append(CANON_RULE)
    return "\n\n".join(part for part in parts if part)


def _template(candidate: Candidate, canon: bool) -> PromptTemplate:
    def render() -> str:
        return _system(candidate, canon)

    return PromptTemplate(
        id=f"rc3_adaptation_script{'_canon' if canon else ''}_cand_{candidate.name}",
        version=candidate.version,
        model=MODEL_NAME,
        _render=render,
        _hash_extra=(
            COMMON_TEXT,
            ADAPTATION_SCRIPT_TEXT,
            language_lines(ADAPTATION),
            _purpose(candidate),
            _block(candidate),
            CANON_RULE if canon else "",
            f"variant={candidate.variant}",
        ),
    )


CANDIDATES: dict[str, Candidate] = {
    # #1075 S9's cross-version variant: 02 without the purpose block. Never shipped.
    # v4: PD 02 .txt edit 2026-12-21. v3: PD 02 .txt edit 2026-12-04 (world-building paragraphs). v2: PD prompt edit 2026-12-04 (00_common + 02 .txt).
    NO_PURPOSE_RULES: Candidate(name=NO_PURPOSE_RULES, version="v4", variant=NO_PURPOSE_RULES),
}

CANDIDATE_PROMPTS: dict[tuple[str, bool], PromptTemplate] = {
    (name, canon): _template(candidate, canon) for name, candidate in CANDIDATES.items() for canon in (False, True)
}


def candidate_template(name: str, canon: bool) -> PromptTemplate:
    """The candidate's 02 template of the same variant as the deployed choice; KeyError for an unknown name."""
    return CANDIDATE_PROMPTS[(name, canon)]


# --- 07 candidates (C3) ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ReviewCandidate:
    name: str
    version: str
    # The accepted rule the line comes from; it is rendered after the line, in brackets, and 07 is asked to name it.
    rule_id: str
    # The item, without its rule ID.
    line: str

    def __post_init__(self) -> None:
        _check_name(self.name)
        if not self.rule_id.strip() or not self.line.strip():
            raise ValueError(f"07 candidate {self.name!r} needs both a rule ID and a line")

    @property
    def items(self) -> tuple[tuple[str, str], ...]:
        return (*REVIEW_ITEMS, (self.rule_id, self.line))


def _review_template(candidate: ReviewCandidate) -> PromptTemplate:
    def render() -> str:
        return _system_text(SEMANTIC_REVIEW_TEXT, SEMANTIC_REVIEW, candidate.items)

    return PromptTemplate(
        id=f"rc3_semantic_review_cand_{candidate.name}",
        version=candidate.version,
        model=MODEL_NAME,
        _render=render,
        _hash_extra=(
            COMMON_TEXT,
            SEMANTIC_REVIEW_TEXT,
            language_lines(SEMANTIC_REVIEW),
            render_review_items(candidate.items),
        ),
    )


# name -> candidate. Adding one registers its template, so the lockfile test asks for a relock with its version.
REVIEW_CANDIDATES: dict[str, ReviewCandidate] = {}

REVIEW_CANDIDATE_PROMPTS: dict[str, PromptTemplate] = {
    name: _review_template(candidate) for name, candidate in REVIEW_CANDIDATES.items()
}


def review_candidate_template(name: str) -> PromptTemplate:
    """The 07 candidate's locked template; KeyError for an unknown name."""
    return REVIEW_CANDIDATE_PROMPTS[name]
