"""#1079 C1, S1, S11: a candidate learned-rules block, the run's candidate store, and the 02 templates it renders.

A candidate is a full version of #1077's ``LEARNED_RULES`` block: an ordered list of ``(line_id, text)``. The seed
is the deployed block. Lines the optimizer adds get provisional IDs ``O<run>-<n>``; a reworded line keeps its ID.

The store is ``.rc3_eval/optimizer/<run>/candidates.jsonl``, append-only: a candidate's later record (its guard result,
then its scores) is appended again, and loading keeps the last record of each ID. Reflector inputs and outputs, which
hold train case text, stay in the same directory and never go into the committed O-file (S11).
"""

from __future__ import annotations

import dataclasses
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from scripts._sandbox import BACKEND_ROOT

if TYPE_CHECKING:
    from app.prompts.base import PromptTemplate

OPTIMIZER_DIR = BACKEND_ROOT / ".rc3_eval" / "optimizer"
RUN_ID = re.compile(r"\d{3,}")

Line = tuple[str, str]
EditKind = Literal["add", "reword", "remove"]
EDIT_KINDS: tuple[str, ...] = ("add", "reword", "remove")
# seed: the deployed block. proposed: made, not yet guarded. rejected: failed a guard (not run). reflect_failed: the
# reflector or merge gave no usable reply twice. batch / full: the furthest evaluation stage it reached.
Status = Literal["seed", "proposed", "rejected", "reflect_failed", "batch", "full"]


class EditError(ValueError):
    """An edit that can't be applied to its parent (unknown line, missing text, unknown kind)."""


@dataclass(frozen=True)
class Edit:
    kind: str  # add, reword, remove; "merge" for a merged block
    line_id: str | None = None
    text: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in dataclasses.asdict(self).items() if v is not None}


@dataclass
class Candidate:
    id: str
    generation: int
    parents: list[str]
    edit: Edit | None
    lines: list[Line]
    hypothesis: str = ""
    # {"ok": bool, "reason": str | None, "detail": [...]}, set by guards.check
    guard: dict[str, Any] | None = None
    # Scores per stage, set by the loop (week 11): {"objective": mean, "per_case": {case: [values]}, ...}
    batch: dict[str, Any] | None = None
    full: dict[str, Any] | None = None
    on_front: bool = False
    status: str = "proposed"
    note: str = ""  # why a reflect_failed candidate failed, and the like

    def to_dict(self) -> dict[str, Any]:
        out = dataclasses.asdict(self)
        out["edit"] = self.edit.to_dict() if self.edit else None
        out["lines"] = [list(line) for line in self.lines]
        return out

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Candidate:
        names = {f.name for f in dataclasses.fields(cls)}
        data = {k: v for k, v in raw.items() if k in names}
        data["edit"] = Edit(**raw["edit"]) if raw.get("edit") else None
        data["lines"] = [(str(i), str(t)) for i, t in raw.get("lines") or []]
        data["parents"] = list(raw.get("parents") or [])
        return cls(**data)


def candidate_id(run: str, number: int) -> str:
    return f"O{run}-c{number}"


def line_id(run: str, number: int) -> str:
    return f"O{run}-{number}"


def _line_number(run: str, lid: str) -> int | None:
    match = re.fullmatch(rf"O{re.escape(run)}-(\d+)", lid)
    return int(match.group(1)) if match else None


def apply_edit(parent: list[Line], edit: Edit, new_line_id: str) -> list[Line]:
    """The block after ``edit``: add appends a line under ``new_line_id``; reword keeps the ID; remove drops it."""
    ids = [lid for lid, _ in parent]
    text = (edit.text or "").strip()
    if edit.kind == "add":
        if not text:
            raise EditError("add needs text")
        return [*parent, (new_line_id, text)]
    if edit.kind not in ("reword", "remove"):
        raise EditError(f"unknown edit {edit.kind!r}")
    if edit.line_id not in ids:
        raise EditError(f"{edit.kind} names line {edit.line_id!r}, not in the parent ({', '.join(ids) or 'empty'})")
    if edit.kind == "remove":
        return [line for line in parent if line[0] != edit.line_id]
    if not text:
        raise EditError("reword needs text")
    if dict(parent)[edit.line_id].strip() == text:
        raise EditError(f"reword of {edit.line_id} leaves the text unchanged")
    return [(lid, text if lid == edit.line_id else old) for lid, old in parent]


def changed_lines(child: list[Line], parent: list[Line]) -> list[Line]:
    """Lines of ``child`` that are new or reworded against ``parent`` (the ones the conflict check reads)."""
    before = dict(parent)
    return [(lid, text) for lid, text in child if before.get(lid) != text]


class Store:
    """``candidates.jsonl`` of one optimizer run: append a record, load the latest record of each candidate."""

    def __init__(self, run: str, root: Path = OPTIMIZER_DIR) -> None:
        if not RUN_ID.fullmatch(run):
            raise ValueError(f"run {run!r} must be digits, like 001 (the O-file is O<run>.yaml)")
        self.run = run
        self.directory = Path(root) / f"O{run}"
        self.path = self.directory / "candidates.jsonl"

    def append(self, candidate: Candidate) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(candidate.to_dict(), ensure_ascii=False) + "\n")

    def load(self) -> list[Candidate]:
        """Every candidate in the order first written, each as its last record."""
        if not self.path.exists():
            return []
        latest: dict[str, Candidate] = {}
        for raw in self.path.read_text(encoding="utf-8").splitlines():
            if raw.strip():
                candidate = Candidate.from_dict(json.loads(raw))
                latest[candidate.id] = candidate
        return list(latest.values())

    def get(self, cid: str) -> Candidate:
        for candidate in self.load():
            if candidate.id == cid:
                return candidate
        raise KeyError(cid)

    def next_candidate_id(self) -> str:
        return candidate_id(self.run, len(self.load()))

    def next_line_id(self) -> str:
        """A provisional ID one past the highest this run has given to any line of any candidate."""
        used = [n for c in self.load() for lid, _ in c.lines if (n := _line_number(self.run, lid)) is not None]
        return line_id(self.run, max(used, default=0) + 1)

    def seed_from(self, lines: tuple[Line, ...] | list[Line] | None = None) -> Candidate:
        """Write the seed (generation 0, ``c0``): the deployed ``LEARNED_RULES`` unless ``lines`` is given."""
        if self.load():
            raise ValueError(f"{self.path} already has candidates; a run is seeded once")
        if lines is None:
            from app.prompts.rc3_learned_rules import LEARNED_RULES

            lines = LEARNED_RULES
        seed = Candidate(
            id=candidate_id(self.run, 0), generation=0, parents=[], edit=None, lines=[tuple(x) for x in lines],
            hypothesis="the deployed block", status="seed", guard={"ok": True, "reason": None, "detail": []},
        )
        self.append(seed)
        return seed

    def child(
        self, parents: list[Candidate], generation: int, edit: Edit | None, lines: list[Line], hypothesis: str = "",
        status: str = "proposed", note: str = "",
    ) -> Candidate:
        """A new candidate with the next ID, appended. ``lines`` is the full block (from ``apply_edit`` or a merge)."""
        child = Candidate(
            id=self.next_candidate_id(), generation=generation, parents=[p.id for p in parents], edit=edit,
            lines=list(lines), hypothesis=hypothesis, status=status, note=note,
        )
        self.append(child)
        return child

    def update(self, candidate: Candidate, **changes: Any) -> Candidate:
        """Append ``candidate`` with ``changes`` as its new latest record."""
        updated = dataclasses.replace(candidate, **changes)
        self.append(updated)
        return updated

    def raw_path(self, cid: str, kind: str) -> Path:
        """Where a candidate's reflector input or output is kept (train text: never committed)."""
        return self.directory / "raw" / f"{cid}.{kind}.json"


# --- the 02 templates ------------------------------------------------------------------------------------------------


def _slug(cid: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", cid.lower()).strip("_")


def to_template(candidate: Candidate, canon: bool) -> PromptTemplate:
    """02 as deployed with ``candidate``'s block in place of ``LEARNED_RULES``, built as #1077's candidates are.

    Its ID is ``rc3_adaptation_script[_canon]_opt_<candidate>``. It is never registered: it reaches the local runner
    (#1078) only as a template argument.
    """
    from app.prompts import rc3_candidates

    built = rc3_candidates._template(
        rc3_candidates.Candidate(name=_slug(candidate.id), version="v1", lines=tuple(candidate.lines)), canon
    )
    return dataclasses.replace(
        built, id=f"rc3_adaptation_script{'_canon' if canon else ''}_opt_{_slug(candidate.id)}"
    )


def to_templates(candidate: Candidate) -> dict[bool, PromptTemplate]:
    """Both 02 variants (``canon`` False and True); both get the same block (S1)."""
    return {canon: to_template(candidate, canon) for canon in (False, True)}

