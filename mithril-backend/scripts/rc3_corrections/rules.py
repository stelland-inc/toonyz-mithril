"""#1072 S8, S11: read and check ``rules.yaml``, the admin-approved rules (shared by draft and export)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import yaml

from app.core.rc3_corrections import CATEGORIES

HERE = Path(__file__).resolve().parent
RULES_FILE = HERE / "rules.yaml"
CONSENT_FILE = HERE / "consent.yaml"

STATUSES = ("accepted", "rejected", "withdrawn")
EVIDENCE_KEYS = ("projects", "pds", "corrections", "report")


def check_rule(rule: Any, at: str) -> list[str]:
    """What is wrong with one entry, as readable lines (empty when it is fine)."""
    if not isinstance(rule, dict):
        return [f"{at}: not a mapping"]
    problems = []
    for key in ("id", "rule", "decided_by"):
        if not (isinstance(rule.get(key), str) and rule[key].strip()):
            problems.append(f"{at}: {key} must be a non-empty string")
    if rule.get("status") not in STATUSES:
        problems.append(f"{at}: status must be one of {', '.join(STATUSES)}")
    if rule.get("category") not in CATEGORIES:
        problems.append(f"{at}: category {rule.get('category')!r} is not on the category list")
    if not isinstance(rule.get("exceptions"), str):
        problems.append(f"{at}: exceptions must be a string (empty if none)")
    evidence = rule.get("evidence")
    if not (isinstance(evidence, dict) and all(k in evidence for k in EVIDENCE_KEYS)):
        problems.append(f"{at}: evidence needs {', '.join(EVIDENCE_KEYS)}")
    if not isinstance(rule.get("decided_at"), (date, str)):
        problems.append(f"{at}: decided_at must be a date")
    if not (isinstance(rule.get("check"), str) and rule["check"].strip()):
        problems.append(f"{at}: check must be none, planned or a check code")
    return problems


def load_rules(path: Path = RULES_FILE) -> list[dict[str, Any]]:
    """The rules, or ``SystemExit`` naming every malformed entry and duplicate ID."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if data is None:
        data = []
    if not isinstance(data, list):
        raise SystemExit(f"{path}: must be a list of rules")
    problems: list[str] = []
    seen: set[str] = set()
    for i, rule in enumerate(data):
        at = f"{path.name}[{i}]" + (f" {rule['id']}" if isinstance(rule, dict) and rule.get("id") else "")
        problems += check_rule(rule, at)
        rid = rule.get("id") if isinstance(rule, dict) else None
        if rid and rid in seen:
            problems.append(f"{at}: duplicate id")
        seen.add(rid)
    if problems:
        raise SystemExit("rules file is malformed:\n  " + "\n  ".join(problems))
    return data


def load_consent(path: Path = CONSENT_FILE) -> set[str]:
    """Project IDs whose client allows their text in the repo (S9)."""
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    projects = data.get("projects") if isinstance(data, dict) else None
    if not (isinstance(projects, list) and all(isinstance(p, str) and p for p in projects)):
        raise SystemExit(f"{path}: needs a `projects:` list of project IDs")
    return set(projects)
