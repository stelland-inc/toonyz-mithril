"""An RC3 eval case: the episode text and its ``case.yaml`` (#1073 C1-C4, S2)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.core.rc3_script import glossary_entries, split_paragraphs
from app.core.rc3_source_version import glossary_digest
from scripts.rc3_eval.ids import ENTITY_ID

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
CASE_ROOTS = (REPO_ROOT / "eval" / "data" / "rc3", REPO_ROOT / "eval" / "data" / "rc3-private")
COVERAGE_PATH = REPO_ROOT / "eval" / "data" / "rc3" / "coverage.yaml"
BRIEF_EXAMPLE = BACKEND_ROOT / "app" / "prompts" / "rc3" / "data" / "brief.example.json"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Consent(_Model):
    client_agreed: bool = False
    by: str | None = None
    date: str | None = None


class ExportedFrom(_Model):
    project: str
    run: str


class RequiredMoment(_Model):
    id: str
    source_refs: list[str]
    description: str


class LockedLine(_Model):
    """A line that must stay word for word.

    ``speaker_id`` is the variant ID (``C_MYSTERIOUS_BOY_CHILD``): exact, and what scoring matches against a beat's
    ``actor_refs`` (K4). ``speaker`` is only for the PD to read. The glossary names whole entities, so two variants can
    share a name, and each run's StoryPack names variants its own way; neither name is reliable for matching (C5).
    """

    text: str
    speaker_id: str | None = None
    speaker: str | None = None
    source_ref: str | None = None


class Contract(_Model):
    required_moments: list[RequiredMoment] = Field(default_factory=list)
    locked_lines: list[LockedLine] = Field(default_factory=list)
    dialogue_policy: Any = None


class Question(_Model):
    id: str
    q: str
    a: str
    source_refs: list[str] = Field(default_factory=list)


class Character(_Model):
    name: str
    voice: str | None = None


class AnswerKey(_Model):
    questions: list[Question]
    ending_ref: str | None = None
    must_not: list[str] = Field(default_factory=list)
    characters: list[Character] = Field(default_factory=list)


class Case(_Model):
    case_id: str
    genre: str
    media_type: str = "webnovel"
    draft: bool = True
    labeled_by: str | None = None
    checked_by: str | None = None
    consent: Consent = Field(default_factory=Consent)
    provider: str = "gemini"
    paragraph_split: Literal["blank", "line"] = "blank"
    exported_from: ExportedFrom | None = None
    # Coverage fields (#1076 S1); all optional so older cases load unchanged.
    series: str | None = None
    chapter: int | None = Field(default=None, ge=1)
    sub_genre: str | None = None
    stresses: list[str] = Field(default_factory=list)
    brief_id: str | None = None
    brief: dict[str, Any] = Field(default_factory=dict)
    contract: Contract = Field(default_factory=Contract)
    answer_key: AnswerKey

    # Set by the loader, not read from the YAML.
    source_text: str = Field(default="", exclude=True)
    paragraphs: list[dict[str, str]] = Field(default_factory=list, exclude=True)
    glossary: list[Any] = Field(default_factory=list, exclude=True)
    glossary_digest: str = Field(default="", exclude=True)
    directory: Path | None = Field(default=None, exclude=True)

    def refs(self) -> list[tuple[str, str]]:
        """Every paragraph ref the case names, as ``(where, ref)``."""
        out: list[tuple[str, str]] = []
        for m in self.contract.required_moments:
            out += [(f"contract.required_moments[{m.id}].source_refs", r) for r in m.source_refs]
        for i, line in enumerate(self.contract.locked_lines):
            if line.source_ref:
                out.append((f"contract.locked_lines[{i}].source_ref", line.source_ref))
        for q in self.answer_key.questions:
            out += [(f"answer_key.questions[{q.id}].source_refs", r) for r in q.source_refs]
        if self.answer_key.ending_ref:
            out.append(("answer_key.ending_ref", self.answer_key.ending_ref))
        return out

    @model_validator(mode="after")
    def _needs_questions(self) -> Case:
        if not self.answer_key.questions:
            raise ValueError("answer_key.questions: a case needs at least one question")
        return self

    def full_brief(self) -> dict[str, Any]:
        """The example brief with the case's fields laid over it."""
        base = json.loads(BRIEF_EXAMPLE.read_text(encoding="utf-8"))
        return {**base, **self.brief}


def load_case(directory: Path | str, file_name: str = "case.yaml") -> Case:
    """Read ``source.txt`` and ``case.yaml``; refuse unknown refs and a case with no questions.

    ``file_name`` reads another file of the folder in place of ``case.yaml``, such as a second-opinion draft (#1076 W2).
    """
    directory = Path(directory)
    label = str(directory) if file_name == "case.yaml" else str(directory / file_name)
    try:
        raw = yaml.safe_load((directory / file_name).read_text(encoding="utf-8")) or {}
        text = (directory / "source.txt").read_text(encoding="utf-8")
        glossary = json.loads((directory / "glossary.json").read_text(encoding="utf-8"))
    except FileNotFoundError as err:
        raise ValueError(f"{label}: missing {Path(err.filename).name}") from err
    except json.JSONDecodeError as err:
        raise ValueError(f"{label}: glossary.json is not valid JSON: {err}") from err
    if not isinstance(glossary, list):
        raise ValueError(f"{label}: glossary.json must be a list of entities")
    try:
        case = Case.model_validate(raw)
    except ValidationError as err:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in err.errors()
        )
        raise ValueError(f"{label}: {problems}") from err

    # C5: the ID goes in speaker_id, and it must be a variant the glossary has; speaker stays a readable name.
    variant_ids = {row["id"] for row in glossary_entries(glossary) if row.get("id")}
    bad_speakers = []
    for line in case.contract.locked_lines:
        where = f"{line.text[:20]!r}"
        if line.speaker and ENTITY_ID.fullmatch(line.speaker):
            bad_speakers.append(f"{where}: speaker {line.speaker!r} is an ID; put it in speaker_id")
        if line.speaker_id and line.speaker_id not in variant_ids:
            bad_speakers.append(f"{where}: speaker_id {line.speaker_id!r} is not in glossary.json")
    if bad_speakers:
        raise ValueError(f"{label}: locked lines: " + "; ".join(bad_speakers))

    _check_coverage_fields(case, label)

    paragraphs = split_paragraphs(text, case.paragraph_split)
    known = {p["id"] for p in paragraphs}
    bad = [f"{where} -> {ref}" for where, ref in case.refs() if ref not in known]
    if bad:
        raise ValueError(f"{label}: unknown paragraph refs (the text has {len(known)}): " + "; ".join(bad))

    case.source_text = text
    case.paragraphs = paragraphs
    case.glossary = glossary
    case.glossary_digest = glossary_digest(glossary)
    case.directory = directory
    return case


def _check_coverage_fields(case: Case, label: str) -> None:
    """R1: ``stresses`` and ``brief_id`` must be in ``coverage.yaml``, and the case's full brief mustn't contradict it.

    Skipped when the matrix file doesn't exist yet, or when the case sets none of these fields.
    """
    if not (case.stresses or case.brief_id) or not COVERAGE_PATH.is_file():
        return
    matrix = yaml.safe_load(COVERAGE_PATH.read_text(encoding="utf-8")) or {}
    problems: list[str] = []
    known_stresses = matrix.get("stresses") or []
    bad = [s for s in case.stresses if s not in known_stresses]
    if bad:
        problems.append(f"stresses {bad} not in coverage.yaml (known: {', '.join(known_stresses)})")
    if case.brief_id:
        briefs = ((matrix.get("dimensions") or {}).get("brief") or {}).get("values") or {}
        if case.brief_id not in briefs:
            problems.append(f"brief_id {case.brief_id!r} not in coverage.yaml (known: {', '.join(briefs)})")
        else:
            # Compare with the brief the run gets: fields the case leaves out come from brief.example.json.
            fields = briefs[case.brief_id] or {}
            effective = case.full_brief()
            problems += [
                f"brief.{k}={effective.get(k)!r} but {case.brief_id} has {v!r}"
                + ("" if k in case.brief else " (not set in the case, so taken from brief.example.json)")
                for k, v in fields.items()
                if effective.get(k) != v
            ]
    if problems:
        raise ValueError(f"{label}: " + "; ".join(problems))


def case_digest(directory: Path | str) -> str:
    """SHA-256 over ``case.yaml``, ``source.txt`` and ``glossary.json``, each prefixed by its name (#1075 J4).

    Any edit to the case, even whitespace, changes it, so a re-judge can tell that the case moved since the run.
    """
    directory = Path(directory)
    h = hashlib.sha256()
    for name in ("case.yaml", "source.txt", "glossary.json"):
        h.update(name.encode("utf-8") + b"\0")
        h.update((directory / name).read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def find_case_dir(case_id: str, roots: tuple[Path, ...] | list[Path] = CASE_ROOTS) -> Path:
    """The folder of ``case_id`` in the public or private root."""
    found = [Path(r) / case_id for r in roots if (Path(r) / case_id).is_dir()]
    if not found:
        raise ValueError(f"case {case_id!r} not found under {', '.join(str(r) for r in roots)}")
    if len(found) > 1:
        raise ValueError(f"case {case_id!r} is in two roots: {', '.join(map(str, found))}")
    return found[0]


def load_cases(
    roots: tuple[Path, ...] | list[Path] = CASE_ROOTS,
    ids: list[str] | None = None,
    include_drafts: bool = False,
) -> list[Case]:
    """Cases from every root (public and private). Drafts only with ``include_drafts``.

    Asking for an id that isn't found is an error; so is a case that fails to load.
    """
    cases: dict[str, Case] = {}
    for root in roots:
        if not Path(root).is_dir():
            continue
        for sub in sorted(p for p in Path(root).iterdir() if (p / "case.yaml").exists()):
            if ids and sub.name not in ids:
                continue
            case = load_case(sub)
            if case.case_id != sub.name:
                raise ValueError(f"{sub}: case_id {case.case_id!r} does not match the folder name")
            if case.case_id in cases:
                raise ValueError(f"{sub}: case_id {case.case_id!r} is in two roots")
            if case.draft and not include_drafts:
                continue
            cases[case.case_id] = case
    missing = [i for i in ids or [] if i not in cases]
    if missing:
        raise ValueError(f"cases not found (or still draft; use --include-drafts): {', '.join(missing)}")
    return list(cases.values())
