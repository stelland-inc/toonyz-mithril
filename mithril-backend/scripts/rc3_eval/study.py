"""The PD study's protocol and the objective, as committed files (#1075 T1, T2, O1, S2, S14).

``eval/data/rc3/study/protocol.yaml`` holds every threshold. It is agreed in one session and committed on its own,
before any verdict; ``protocol_committed`` says whether it still is. ``eval/data/rc3/objective/v<N>.yaml`` holds the
objective. Both are versioned files: a change is a new version, never an edit (S2, S14).

No ``app`` imports.
"""

from __future__ import annotations

import hashlib
import math
import subprocess
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from scripts.rc3_eval import stats
from scripts.rc3_eval.case import REPO_ROOT

STUDY_DIR = REPO_ROOT / "eval" / "data" / "rc3" / "study"
OBJECTIVE_DIR = REPO_ROOT / "eval" / "data" / "rc3" / "objective"
PROTOCOL_PATH = STUDY_DIR / "protocol.yaml"

# Weights go on 0-1 scores where higher is better; counts and the length ratio enter as penalties.
SCORE_METRICS = ("questions", "moments", "locked_lines", "ending")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Penalties(_Model):
    """Taken off the weighted score. ``must_not_each`` per violation; length only beyond ``length_band``."""

    must_not_each: float = Field(0.0, ge=0)
    length_band: float = Field(0.25, ge=0)  # |ratio - 1| allowed before the penalty starts
    length_each: float = Field(0.0, ge=0)  # per unit of |ratio - 1| beyond the band


class Objective(_Model):
    version: int = Field(ge=1)
    status: Literal["proposal", "agreed"]
    owner: str  # a role, not a name (S14: the quality owner)
    form: Literal["weighted", "guardrails_then_weighted"]
    weights: dict[str, float]
    guardrails: list[str] = []
    penalties: Penalties = Penalties()

    @model_validator(mode="after")
    def _check(self) -> Objective:
        for key, w in self.weights.items():
            if key not in SCORE_METRICS:
                raise ValueError(f"weight on {key!r}: only {', '.join(SCORE_METRICS)} take a weight")
            if w < 0:
                raise ValueError(f"weight on {key!r} is negative")
        if not math.isclose(sum(self.weights.values()), 1.0, abs_tol=1e-9):
            raise ValueError(f"weights sum to {sum(self.weights.values())}, not 1")
        for key in self.guardrails:
            if key not in stats.DIRECTION:
                raise ValueError(f"guardrail on unknown metric {key!r}")
        if self.form == "weighted" and self.guardrails:
            raise ValueError("form 'weighted' has no guardrails")
        return self


class Bands(_Model):
    small: float
    medium: float
    large: float

    @model_validator(mode="after")
    def _sum(self) -> Bands:
        if min(self.small, self.medium, self.large) < 0 or not math.isclose(
            self.small + self.medium + self.large, 1.0, abs_tol=1e-9
        ):
            raise ValueError("band shares must be non-negative and sum to 1")
        return self


class Pairs(_Model):
    total: int = Field(ge=1)
    min_decisive: int = Field(ge=1)
    min_cases: int = Field(ge=1)
    cap_per_case: int = Field(ge=1)
    bands: Bands
    cross_version_share: float = Field(ge=0, le=1)
    seed: int

    @model_validator(mode="after")
    def _feasible(self) -> Pairs:
        if self.min_decisive > self.total:
            raise ValueError("min_decisive is more than total")
        if self.cap_per_case * self.min_cases < self.min_decisive:
            raise ValueError("cap_per_case × min_cases can't reach min_decisive")
        return self


class Thresholds(_Model):
    agreement: float = Field(gt=0, le=1)
    grading_exact: float = Field(gt=0, le=1)
    detectable_change_target: float = Field(gt=0)


class Fit(_Model):
    """T2: the split drawn before any verdict, when the objective was fitted."""

    seed: int
    fit_share: float = Field(gt=0, lt=1)


class Protocol(_Model):
    version: int = Field(ge=1)
    agreed_on: date
    agreed_with: list[str] = Field(min_length=1)  # labels only; names stay outside the repo (S12)
    objective: str  # "v1" -> eval/data/rc3/objective/v1.yaml
    objective_fitted: bool = False
    fit: Fit | None = None
    pairs: Pairs
    thresholds: Thresholds
    grading_sample: int = Field(ge=1)

    @model_validator(mode="after")
    def _fit(self) -> Protocol:
        if self.objective_fitted != (self.fit is not None):
            raise ValueError("`fit` goes with `objective_fitted: true`, and only with it (T2)")
        return self


@dataclass(frozen=True)
class LoadedProtocol:
    protocol: Protocol
    objective: Objective
    digest: str  # over the protocol file and the objective file it names
    paths: tuple[Path, Path]


def objective_digest(objective: Objective) -> str:
    """SHA-256 over the objective's content (not its file: comments and layout don't count).

    The version alone can't tell a proposal from the weights the protocol session fixed in the same file, so the noise
    table records this digest and anything reading the table's objective row checks it (S14).
    """
    return hashlib.sha256(objective.model_dump_json().encode()).hexdigest()


def load_objective(name: str, directory: Path = OBJECTIVE_DIR) -> tuple[Objective, Path]:
    """``name`` is ``v1`` or ``1``."""
    stem = name if name.startswith("v") else f"v{name}"
    path = directory / f"{stem}.yaml"
    try:
        objective = Objective.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        raise SystemExit(f"no objective file {path}") from None
    except (ValidationError, yaml.YAMLError) as exc:
        raise SystemExit(f"{path}: {exc}") from None
    if f"v{objective.version}" != stem:
        raise SystemExit(f"{path}: version {objective.version} does not match the file name")
    return objective, path


def load_protocol(
    path: Path = PROTOCOL_PATH, objective_dir: Path = OBJECTIVE_DIR
) -> LoadedProtocol:
    try:
        protocol = Protocol.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        raise SystemExit(f"no protocol file {path}; it is written in the protocol session (S2)") from None
    except (ValidationError, yaml.YAMLError) as exc:
        raise SystemExit(f"{path}: {exc}") from None
    objective, objective_path = load_objective(protocol.objective, objective_dir)
    h = hashlib.sha256()
    for file in (path, objective_path):
        h.update(file.name.encode() + b"\0" + file.read_bytes() + b"\0")
    return LoadedProtocol(protocol, objective, h.hexdigest(), (path, objective_path))


def current_objective() -> Objective | None:
    """The objective reports are read with: the protocol's when there is a protocol, else ``v1`` (a proposal until the
    protocol session), else none."""
    if PROTOCOL_PATH.exists():
        return load_protocol().objective
    return load_objective("v1")[0] if (OBJECTIVE_DIR / "v1.yaml").exists() else None


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(REPO_ROOT), *args], capture_output=True, text=True, check=True
    ).stdout


def protocol_committed(loaded: LoadedProtocol) -> tuple[bool, str]:
    """Whether the protocol and its objective are committed and unchanged since (S2), and why not."""
    files = [str(p.relative_to(REPO_ROOT)) for p in loaded.paths]
    try:
        if _git("status", "--porcelain", "--", *files).strip():
            return False, "has uncommitted changes: " + ", ".join(files)
        for file in files:
            if not _git("log", "-1", "--format=%H", "--", file).strip():
                return False, f"{file} is not committed"
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        return False, f"git failed: {exc}"
    return True, ""
