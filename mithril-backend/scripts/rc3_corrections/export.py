"""#1072 O5: add accepted rules' corrections to draft #1073 eval cases.

For each ``accepted`` rule in ``rules.yaml`` and each approved correction of its category from a project in
``consent.yaml``: find or create the draft case ``eval/data/rc3/<projectId>_<runId[:8]>/`` and add the model's line to
``answer_key.must_not`` (for ``speech_level_wrong`` and ``voice_off``, also the PD's line as a ``characters`` note).
The grader reads ``must_not`` items as statements ("Does the script say or show that …?"), so the line is written as
one and carries no tag. Which rule and correction each item came from is recorded in the case's ``corrections.yaml``
(``load_case`` ignores it); a key listed there is never added again, even if a PD has since removed the item. A new case is made with
#1073's ``draft_case`` (``--from-run``), so it gets ``source.txt``, ``glossary.json`` and ``paragraph_split``. Cases are
``draft: true`` until a PD approves them (#1073 C4).

    .venv/bin/python -m scripts.rc3_corrections.export [--rules PATH] [--genre G] [--dry-run]
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

import yaml

from scripts import _sandbox
from scripts.rc3_corrections.collect import CORRECTIONS, OUT_DIR
from scripts.rc3_corrections.count import counted_category, pick_labels
from scripts.rc3_corrections.label import LABELS, read_jsonl
from scripts.rc3_corrections.rules import CONSENT_FILE, RULES_FILE, load_consent, load_rules

CASES_DIR = _sandbox.REPO_ROOT / "eval" / "data" / "rc3"
VOICE_CATEGORIES = frozenset({"speech_level_wrong", "voice_off"})
DEFAULT_GENRE = "unspecified"  # the PD sets the genre when approving the case


def case_id_of(row: dict) -> str:
    return f"{row['projectId']}_{row['runId'][:8]}"


SIDECAR = "corrections.yaml"
SIDECAR_HEADER = (
    "# Items #1072 export added to case.yaml, by rule and correction (spec O5). A key listed here is never added\n"
    "# again, so a PD can delete an item from case.yaml for good.\n"
)


def item_key(rule_id: str, row: dict) -> str:
    return f"{rule_id} {row['correctionId']}"


def must_not_statement(text: str) -> str:
    return f'the script has the line "{text}" (word for word or nearly)'


def apply_row(
    case: dict[str, Any], record: list[dict], rule: dict[str, Any], row: dict, speaker_name: str | None
) -> int:
    """Add the row's items to the case dict and the sidecar record; returns how many were new."""
    key = item_key(rule["id"], row)
    if any(r.get("key") == key for r in record):
        return 0
    text_after = (row.get("textAfter") or "").strip()
    text_before = (row.get("textBefore") or "").strip()
    answer = case.setdefault("answer_key", {})
    entry: dict[str, Any] = {"key": key, "rule": rule["id"], "correction": row["correctionId"]}
    if text_before:
        entry["must_not"] = must_not_statement(text_before)
        answer.setdefault("must_not", []).append(entry["must_not"])
    if rule["category"] in VOICE_CATEGORIES and text_after:
        entry["character"] = {"name": speaker_name or row.get("speakerAfter") or "unknown", "voice": text_after}
        answer.setdefault("characters", []).append(dict(entry["character"]))
    added = ("must_not" in entry) + ("character" in entry)
    if added:
        record.append(entry)
    return added


def speaker_names(case_dir: Path) -> dict[str, str]:
    from app.core.rc3_script import glossary_entries
    from scripts.rc3_eval.draft_case import readable_names

    glossary = json.loads((case_dir / "glossary.json").read_text(encoding="utf-8"))
    return readable_names([e for e in glossary_entries(glossary) if e.get("id") and e.get("name")])


async def export(args: argparse.Namespace) -> dict[str, int]:
    from scripts.rc3_eval.case import Case, load_case
    from scripts.rc3_eval.draft_case import draft

    rules = [r for r in load_rules(args.rules) if r["status"] == "accepted"]
    consent = load_consent(args.consent)
    rows = [r for r in read_jsonl(args.out / CORRECTIONS) if r["approved"]]
    labels = pick_labels(read_jsonl(args.out / LABELS))
    stats = {"rules": len(rules), "items": 0, "cases_created": 0, "cases_changed": 0, "no_consent": 0}
    plan: dict[str, list[tuple[dict, dict]]] = {}
    for rule in rules:
        for row in rows:
            if counted_category(row, labels, args.floor) != rule["category"]:
                continue
            if row["projectId"] not in consent:
                stats["no_consent"] += 1
                continue
            plan.setdefault(case_id_of(row), []).append((rule, row))

    for case_id, items in plan.items():
        case_dir = args.cases / case_id
        first = items[0][1]
        if args.dry_run:
            print(f"{case_id}: {len(items)} correction(s) ({'exists' if (case_dir / 'case.yaml').exists() else 'new'})")
            continue
        if not (case_dir / "case.yaml").exists():
            await draft(
                case_id, args.genre, None, None, args.cases, from_run=f"{first['projectId']}/{first['runId']}"
            )
            stats["cases_created"] += 1
        path = case_dir / "case.yaml"
        sidecar = case_dir / SIDECAR
        case = yaml.safe_load(path.read_text(encoding="utf-8"))
        record = (yaml.safe_load(sidecar.read_text(encoding="utf-8")) if sidecar.exists() else None) or []
        names = speaker_names(case_dir)
        added = sum(
            apply_row(case, record, rule, row, names.get(row.get("speakerAfter") or "")) for rule, row in items
        )
        if added:
            Case.model_validate(case)  # refuse before writing, so a bad item never lands in the case
            path.write_text(yaml.safe_dump(case, allow_unicode=True, sort_keys=False, width=100), encoding="utf-8")
            sidecar.write_text(
                SIDECAR_HEADER + yaml.safe_dump(record, allow_unicode=True, sort_keys=False, width=100),
                encoding="utf-8",
            )
            stats["cases_changed"] += 1
            stats["items"] += added
        load_case(case_dir)  # #1073's loader must still accept it
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rules", type=Path, default=RULES_FILE)
    parser.add_argument("--consent", type=Path, default=CONSENT_FILE)
    parser.add_argument("--cases", type=Path, default=CASES_DIR)
    parser.add_argument("--genre", default=DEFAULT_GENRE, help="genre for a case that has to be created")
    parser.add_argument("--floor", type=float, default=0.6)
    parser.add_argument("--dry-run", action="store_true", help="list the cases that would change; write nothing")
    parser.add_argument("--env-file", default=_sandbox.DEFAULT_ENV_FILE)
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    args = parser.parse_args()
    load_rules(args.rules)  # a malformed file stops the run first
    load_consent(args.consent)
    _sandbox.prepare(args.env_file, require_user=False)
    s = asyncio.run(export(args))
    print(
        f"accepted rules: {s['rules']}, cases created: {s['cases_created']}, cases changed: {s['cases_changed']}, "
        f"items added: {s['items']}, corrections skipped for no consent: {s['no_consent']}"
    )


if __name__ == "__main__":
    main()
