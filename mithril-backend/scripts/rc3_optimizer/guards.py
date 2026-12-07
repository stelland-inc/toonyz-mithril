"""#1079 G1-G4, S8: the guards every candidate passes before any evaluation, in order, stopping at the first failure.

1. **Size:** within #1077's ``MAX_LINES`` and ``MAX_CHARS``.
2. **Names:** no name or entity ID of any case, train or held-out (``names_in`` from #1072), and none of the neutral
   labels the reflector read (``인물A``). Held-out names come only from ``.rc3_eval/heldout_names.json``, written by
   ``heldout.py names`` (#1076); this module is the only reader of that file, and the reflector's input builder never
   gets it (G5).
3. **No mention of the eval:** a fixed word list in Korean and English.
4. **No contradiction** with 02's fixed text: ``rc3_opt_conflict`` on each new or reworded line.

A candidate that fails is logged with the reason and never run.
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from scripts._sandbox import BACKEND_ROOT
from scripts.rc3_corrections.draft import names_in
from scripts.rc3_eval.ids import ENTITY_ID_WORD
from scripts.rc3_optimizer.candidate import Candidate, Line, changed_lines

HELDOUT_NAMES_PATH = BACKEND_ROOT / ".rc3_eval" / "heldout_names.json"

# G4. Korean words are matched as substrings (a particle can follow them); English ones as whole words with their
# usual endings, so "questions" and "scored" are caught and "testimony" is not.
EVAL_WORDS_KO: tuple[str, ...] = ("심사", "채점", "질문", "점수", "평가", "정답", "테스트")
EVAL_WORDS_EN: tuple[str, ...] = ("judge", "grade", "question", "score", "eval", "answer key", "test")
_EVAL_EN = re.compile(
    r"\b(?:"
    r"judg(?:e|es|ed|ing|ement|ements|ment|ments)"
    r"|grad(?:e|es|ed|ing|er|ers)"
    r"|question(?:s|ed|ing)?"
    r"|scor(?:e|es|ed|ing|er|ers)"
    r"|eval(?:s|uate|uates|uated|uating|uation|uations|uator|uators)?"
    r"|answer[ -]keys?"
    r"|test(?:s|ed|ing|er|ers)?"
    r")\b",
    re.IGNORECASE,
)

# The labels ``reflect.neutralise`` puts in place of names; a line that copies one copied a case's entity.
NEUTRAL_LABEL = re.compile(r"(?:인물|장소|물건|대상)[A-Z]{1,2}(?![A-Za-z])")

ConflictAsk = Callable[[str], Awaitable[dict[str, Any]]]


class GuardSetupError(RuntimeError):
    """A guard can't run (no held-out names file, or one from an older held-out version): the run must not start."""


@dataclass
class GuardResult:
    ok: bool
    reason: str | None = None  # size, names, eval_words, conflict, conflict_unchecked
    detail: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "reason": self.reason, "detail": list(self.detail)}


# --- 1. size ---------------------------------------------------------------------------------------------------------


def size_problems(lines: list[Line]) -> list[str]:
    """#1077's block limits (15 lines, 2,000 characters rendered), a non-empty ID and text on every line, and no ID or
    text twice (a line added again only spends the block's room)."""
    from app.prompts.rc3_learned_rules import block_problems

    problems = list(block_problems(lines))
    ids = [lid for lid, _ in lines]
    if len(set(ids)) != len(ids):
        problems.append("two lines share an ID")
    texts = [" ".join(text.split()).casefold() for _, text in lines]
    if len(set(texts)) != len(texts):
        problems.append("two lines share a text")
    return problems


# --- 2. names --------------------------------------------------------------------------------------------------------


def glossary_names(glossary: Any) -> set[str]:
    """Entity names and variant IDs of a case's glossary."""
    from app.core.rc3_script import glossary_entries

    names: set[str] = set()
    for row in glossary_entries(glossary):
        names.update(x for x in (row.get("name"), row.get("id")) if x)
    return names


def train_names(cases: Iterable[Any], runs: Iterable[dict[str, Any]] = ()) -> set[str]:
    """G2: names of the train cases (glossary names and variant IDs) and of the runs' StoryPacks.

    A run record may carry ``entity_names`` (entity ID -> display name, from its StoryPack; #1078's local runner keeps
    it), which holds variant names the glossary's top-level name doesn't, such as "어린 나린".
    """
    names: set[str] = set()
    for case in cases:
        names |= glossary_names(case.glossary)
    for run in runs:
        for eid, display in (run.get("entity_names") or {}).items():
            names.update(x for x in (eid, display) if x)
    return names


def write_heldout_names(version: int, names: Iterable[str], path: Path = HELDOUT_NAMES_PATH) -> Path:
    """The names-only file ``heldout.py names`` writes (G3): the held-out version and its names and entity IDs."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"version": version, "names": sorted(set(names))}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return path


def load_heldout_names(current_version: int, path: Path = HELDOUT_NAMES_PATH) -> set[str]:
    """G2: the held-out names, refused when the file is missing or from an older held-out version than the current."""
    if not path.exists():
        raise GuardSetupError(f"{path} not found; run `python -m scripts.rc3_eval.heldout names` first")
    raw = json.loads(path.read_text(encoding="utf-8"))
    version = raw.get("version")
    if not isinstance(version, int) or version < current_version:
        raise GuardSetupError(
            f"{path} is for held-out version {version}, the current is {current_version}; "
            "run `python -m scripts.rc3_eval.heldout names` again"
        )
    return {str(n) for n in raw.get("names") or [] if n}


def name_hits(lines: list[Line], names: set[str]) -> list[str]:
    """Each line that holds a case name, an entity ID or a neutral label, as ``<line ID>: <what>``."""
    hits = []
    for lid, text in lines:
        # ``names_in``'s own ID search also hits the tail of a check code; keep its name hits, find IDs as words.
        found = sorted({
            *(n for n in names_in(text, names) if n in names), *ENTITY_ID_WORD.findall(text),
            *NEUTRAL_LABEL.findall(text),
        })
        if found:
            hits.append(f"{lid}: {', '.join(found)}")
    return hits


# --- 3. eval words ---------------------------------------------------------------------------------------------------


def eval_words(lines: list[Line]) -> list[str]:
    """Each line that mentions the eval, as ``<line ID>: <words>``."""
    hits = []
    for lid, text in lines:
        found = sorted({w for w in EVAL_WORDS_KO if w in text} | {m.group(0).lower() for m in _EVAL_EN.finditer(text)})
        if found:
            hits.append(f"{lid}: {', '.join(found)}")
    return hits


# --- 4. conflict -----------------------------------------------------------------------------------------------------


def fixed_text(canon: bool = True) -> str:
    """02's system text without a learned-rules block: package text, language block, purpose block and, with
    ``canon``, the canon rule. A line mustn't contradict any of it, so the check reads all of it."""
    from app.prompts import rc3_candidates

    return rc3_candidates._system(rc3_candidates.Candidate(name="fixed", version="v1", lines=()), canon)


async def conflicts(lines: list[Line], ask: ConflictAsk) -> GuardResult:
    """``rc3_opt_conflict`` on each line, stopping at the first that contradicts; a failed check rejects too."""
    for lid, text in lines:
        try:
            reply = await ask(text)
        except Exception as err:  # noqa: BLE001 - an unchecked line is not a passed line
            return GuardResult(False, "conflict_unchecked", [f"{lid}: {type(err).__name__}: {err}"])
        if not isinstance(reply.get("contradicts"), bool):
            return GuardResult(False, "conflict_unchecked", [f"{lid}: reply has no contradicts flag"])
        if reply["contradicts"]:
            return GuardResult(False, "conflict", [f"{lid}: {str(reply.get('instruction') or '').strip()}"])
    return GuardResult(True)


# --- all four, in order ----------------------------------------------------------------------------------------------


async def check(candidate: Candidate, parent_lines: list[Line], names: set[str], ask: ConflictAsk) -> GuardResult:
    """G1, S8: size, names, eval words, conflict, stopping at the first failure.

    ``names`` holds every case's names, train and held-out (``train_names`` | ``load_heldout_names``). Names and eval
    words are checked on every line; the conflict check only on lines new or reworded against ``parent_lines`` (a
    kept line was checked when it was made, and the seed's lines were reviewed by people).
    """
    problems = size_problems(candidate.lines)
    if problems:
        return GuardResult(False, "size", problems)
    hits = name_hits(candidate.lines, names)
    if hits:
        return GuardResult(False, "names", hits)
    hits = eval_words(candidate.lines)
    if hits:
        return GuardResult(False, "eval_words", hits)
    return await conflicts(changed_lines(candidate.lines, parent_lines), ask)
