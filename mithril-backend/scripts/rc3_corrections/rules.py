"""#1072 S8, S11: read and check ``rules.yaml``, the admin-approved rules (shared by draft and export)."""

from __future__ import annotations

import math
import re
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
# E<NNN>: a #1077 trial. O<NNN>: an optimizer run whose winner holds the rule's line (#1079 S12.3).
TRIAL_ID = re.compile(r"[EO]\d{3,}")
# #1079 S12.3: who proposed the rule; absent means manual (#1072).
SOURCES = ("manual", "optimizer")
PLACEHOLDER = re.compile(r"<[^<>]*>")
# #1077 T3: optional per-rule override of the keep-or-drop thresholds: (low, high, whole number only).
TRIAL_THRESHOLDS = {
    "catch": (0.0, 1.0, False),
    "false_alarm": (0.0, 1.0, False),
    "min_positive": (1, None, True),
    "min_negative": (1, None, True),
}


def check_rule(rule: Any, at: str) -> list[str]:
    """What is wrong with one entry, as readable lines (empty when it is fine)."""
    if not isinstance(rule, dict):
        return [f"{at}: not a mapping"]
    problems = []
    for key in ("id", "rule", "decided_by"):
        if not (isinstance(rule.get(key), str) and rule[key].strip()):
            problems.append(f"{at}: {key} must be a non-empty string")
    if isinstance(rule.get("decided_by"), str) and PLACEHOLDER.fullmatch(rule["decided_by"].strip()):
        # #1079 S12.3: drafts carry "<quality owner>"; a draft copied in unedited has not been decided.
        problems.append(f"{at}: decided_by is still a placeholder ({rule['decided_by'].strip()}); name who decided")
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
    if "source" in rule and rule["source"] not in SOURCES:
        problems.append(f"{at}: source must be one of {', '.join(SOURCES)}")
    if rule.get("source") == "optimizer" and not any(
        isinstance(t, str) and t.startswith("O") for t in rule.get("trials") or []
    ):
        problems.append(f"{at}: an optimizer rule names its optimizer run in trials, such as O001")
    problems += _check_trial_fields(rule, at)
    return problems


def _check_trial_fields(rule: dict[str, Any], at: str) -> list[str]:
    """#1077 T3: the optional ``trials`` and ``trial_thresholds`` fields (and V3's ``withdrawn_reason``)."""
    problems = []
    if "withdrawn_reason" in rule and not (
        isinstance(rule["withdrawn_reason"], str) and TRIAL_ID.fullmatch(rule["withdrawn_reason"])
    ):
        problems.append(f"{at}: withdrawn_reason must be the ID of the trial that dropped the rule, such as E004 or O001")
    if "trials" in rule:
        trials = rule["trials"]
        if not (isinstance(trials, list) and all(isinstance(t, str) and TRIAL_ID.fullmatch(t) for t in trials)):
            problems.append(f"{at}: trials must be a list of trial IDs such as E004 or O001")
        elif len(set(trials)) != len(trials):
            problems.append(f"{at}: trials has a duplicate ID")
    if "trial_thresholds" in rule:
        th = rule["trial_thresholds"]
        if not isinstance(th, dict):
            problems.append(f"{at}: trial_thresholds must be a mapping")
        else:
            for key, value in th.items():
                if key not in TRIAL_THRESHOLDS:
                    problems.append(f"{at}: trial_thresholds.{key} is not one of {', '.join(TRIAL_THRESHOLDS)}")
                    continue
                low, high, whole = TRIAL_THRESHOLDS[key]
                ok = isinstance(value, int if whole else (int, float)) and not isinstance(value, bool) and math.isfinite(value)
                if not ok or value < low or (high is not None and value > high):
                    kind = "a whole number of at least 1" if whole else "a number from 0 to 1"
                    problems.append(f"{at}: trial_thresholds.{key} must be {kind}, got {value!r}")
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
