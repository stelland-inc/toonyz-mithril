"""#1072 O3: count corrected beats per category and write the two reports (spec S5, S7, S12).

Reads ``corrections.jsonl`` and ``labels.jsonl`` (no Firestore, no model). Only approved corrections are counted. A PD
category always counts; a model label counts when its confidence is at least ``--floor``, and is otherwise shown in a
separate column. ``cross_project.md`` has counts only (no quotes, names or source text); the quoted corrections go to
``projects/<projectId>.md``.

    .venv/bin/python -m scripts.rc3_corrections.count [--min-projects 2] [--min-pds 2] [--floor 0.6]
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date
from pathlib import Path

from app.core.rc3_corrections import CANDIDATE_EXCLUDED, CATEGORIES
from scripts.rc3_corrections.collect import CORRECTIONS, OUT_DIR
from scripts.rc3_corrections.label import LABELS, read_jsonl

CROSS_REPORT = "cross_project.md"


def pick_labels(labels: list[dict]) -> dict[str, dict[str, dict]]:
    """``{correctionId: {"pd": label, "model": label}}``; the latest model label wins."""
    picked: dict[str, dict[str, dict]] = defaultdict(dict)
    for label in labels:
        picked[label["correctionId"]][label["source"]] = label
    return picked


def counted_category(row: dict, labels: dict[str, dict[str, dict]], floor: float) -> str | None:
    """The category a row counts under, or None when it has no label or only a model label below the floor."""
    found = labels.get(row["correctionId"], {})
    label = found.get("pd") or found.get("model")
    if not label or (label["source"] == "model" and label["confidence"] < floor):
        return None
    return label["category"] if label["category"] in CATEGORIES else "other"


def tally(rows: list[dict], labels: dict[str, dict[str, dict]], floor: float) -> dict:
    """Per category: beats, projects, PDs (counted), and ``below_floor`` model labels (not counted)."""
    cats: dict[str, dict] = {
        c: {"beats": 0, "projects": set(), "pds": set(), "below_floor": 0, "pd_labeled": 0} for c in CATEGORIES
    }
    unlabeled = agree = both = 0
    for row in rows:
        found = labels.get(row["correctionId"], {})
        pd, model = found.get("pd"), found.get("model")
        if pd and model:
            both += 1
            agree += pd["category"] == model["category"]
        label = pd or model
        if not label:
            unlabeled += 1
            continue
        category = counted_category(row, labels, floor)
        if category is None:
            cats[label["category"] if label["category"] in cats else "other"]["below_floor"] += 1
            continue
        c = cats[category]
        c["beats"] += 1
        c["projects"].add(row["projectId"])
        c["pds"].update(row.get("editors") or [])
        c["pd_labeled"] += label["source"] == "pd"
    return {"cats": cats, "unlabeled": unlabeled, "both": both, "agree": agree}


def candidates(cats: dict[str, dict], min_projects: int, min_pds: int) -> list[str]:
    return [
        c
        for c, v in cats.items()
        if c not in CANDIDATE_EXCLUDED and len(v["projects"]) >= min_projects and len(v["pds"]) >= min_pds
    ]


def cross_report(rows: list[dict], result: dict, args: argparse.Namespace) -> str:
    cats = result["cats"]
    approved = [r for r in rows if r["approved"]]
    cand = candidates(cats, args.min_projects, args.min_pds)
    lines = [
        "# RC3 corrections: cross-project report (#1072)",
        "",
        f"Generated {date.today().isoformat()}. Counts only: no quotes, names or source text.",
        "",
        "## Read",
        "",
        f"- Corrected beats: {len(rows)} in {len({(r['projectId'], r['runId']) for r in rows})} runs "
        f"({len({r['projectId'] for r in rows})} projects)",
        f"- Approved (counted): {len(approved)}; unapproved (left out): {len(rows) - len(approved)}",
        f"- Without a label: {result['unlabeled']}",
        f"- Thresholds: at least {args.min_projects} projects and {args.min_pds} PDs; model confidence floor {args.floor}",
        "",
        "## Counts by category",
        "",
        "| Category | Beats | Projects | PDs | Model labels below floor | Candidate |",
        "|---|---|---|---|---|---|",
    ]
    for c in CATEGORIES:
        v = cats[c]
        mark = "yes" if c in cand else ("excluded" if c in CANDIDATE_EXCLUDED else "no")
        lines.append(f"| {c} | {v['beats']} | {len(v['projects'])} | {len(v['pds'])} | {v['below_floor']} | {mark} |")
    lines += ["", "## Candidates", ""]
    lines += [f"- {c}" for c in cand] or [
        "None. No category meets both minimums, which is a valid result when little has been corrected."
    ]
    lines += ["", "## PD vs model labels", ""]
    if result["both"]:
        lines.append(f"The model chose the PD's category for {result['agree']} of {result['both']} beats labeled by both.")
    else:
        lines.append("n/a: no beat has both a PD category and a model label.")
    return "\n".join(lines) + "\n"


def project_report(project_id: str, rows: list[dict], labels: dict[str, dict[str, dict]]) -> str:
    lines = [f"# Corrections in project {project_id} (#1072)", "", "Quoted text: do not share outside the team.", ""]
    for r in rows:
        found = labels.get(r["correctionId"], {})
        label = found.get("pd") or found.get("model") or {}
        lines += [
            f"## {r['runId']} / {r['beatId']}" + ("" if r["approved"] else " (unapproved)"),
            "",
            f"- Category: {label.get('category', 'unlabeled')} ({label.get('source', '-')}"
            + (f", confidence {label['confidence']:.2f}" if label.get("source") == "model" else "")
            + ")",
            f"- Evidence: {label.get('evidence') or '-'}",
            f"- PD reason: {r.get('pdReason') or '-'}",
            f"- Speaker: {r.get('speakerBefore')} -> {r.get('speakerAfter')}",
            "",
            f"Before: {r.get('textBefore')}",
            "",
            f"After: {r.get('textAfter')}",
            "",
        ]
        for ref, text in (r.get("paragraphs") or {}).items():
            lines.append(f"> {ref}: {text}")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--min-projects", type=int, default=2)
    parser.add_argument("--min-pds", type=int, default=2)
    parser.add_argument("--floor", type=float, default=0.6)
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    args = parser.parse_args()
    rows = read_jsonl(args.out / CORRECTIONS)
    labels = pick_labels(read_jsonl(args.out / LABELS))
    result = tally([r for r in rows if r["approved"]], labels, args.floor)
    (args.out / CROSS_REPORT).write_text(cross_report(rows, result, args), encoding="utf-8")
    by_project: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_project[r["projectId"]].append(r)
    (args.out / "projects").mkdir(exist_ok=True)
    for project_id, project_rows in by_project.items():
        (args.out / "projects" / f"{project_id}.md").write_text(
            project_report(project_id, project_rows, labels), encoding="utf-8"
        )
    cand = candidates(result["cats"], args.min_projects, args.min_pds)
    print(f"wrote {args.out / CROSS_REPORT} and {len(by_project)} project files; candidates: {', '.join(cand) or 'none'}")


if __name__ == "__main__":
    main()
