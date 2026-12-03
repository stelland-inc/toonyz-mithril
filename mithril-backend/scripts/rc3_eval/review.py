"""Review an RC3 eval case on a page, apply the review, spot-check approvals and measure reviewer agreement (#1076
W3-W6, S8-S10, S16).

    python -m scripts.rc3_eval.review page <case_id>
    python -m scripts.rc3_eval.review apply <review-<case_id>-<reviewer>.json> [--checked-by NAME]
    python -m scripts.rc3_eval.review spot [--seed N]
    python -m scripts.rc3_eval.review spot-result <case_id> ok|sent-back --by NAME [--reason TEXT]
    python -m scripts.rc3_eval.review agreement <review file> <review file> ...

``page`` writes ``.rc3_eval/review/<case_id>.html``: the source with paragraph numbers and names, and each item beside
the paragraphs it cites, ``only_a``/``only_b`` items first. The reviewer keeps, edits or drops every item; choices
stay in the browser until "Download review" saves ``review-<case_id>-<reviewer>.json``. The page holds no run IDs
or scores.

``apply`` writes the review into ``case.yaml`` and approves it (``draft: false``). It refuses a review of a case that
changed since its page was made, and any result the loader refuses, before writing anything. It deletes
``compare.json`` and both drafts and appends the review time and counts to ``review_log.jsonl`` in the case's root.

``spot`` draws 1 in 5 approved cases not yet spot-checked (S9); ``spot-result`` records the PD's verdict, and
``sent-back`` makes the case a draft again. ``agreement`` compares two reviewers' decisions (keep, edit, drop) per
item over the shared sample and passes at 80% (S10).

The guideline's checklists come from ``eval/data/rc3/GUIDELINE.md``: under a ``## Moments``, ``## Locked lines``,
``## Questions``, ``## Must not`` or ``## Ending`` heading, every ``- [ ]`` line is a checklist entry shown beside
items of that type.
"""

from __future__ import annotations

import argparse
import html
import json
import math
import random
import re
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from scripts.rc3_eval.case import (
    BACKEND_ROOT,
    CASE_ROOTS,
    REPO_ROOT,
    case_digest,
    find_case_dir,
    load_case,
)
from scripts.rc3_eval.compare_drafts import (
    COMPARE_FILE,
    DRAFT_A,
    DRAFT_B,
    ONLY_A,
    ONLY_B,
    item_keys,
)
from scripts.rc3_eval.render import paragraph_anchor, replace_ids, source_html, variant_names

REVIEW_DIR = BACKEND_ROOT / ".rc3_eval" / "review"
GUIDELINE_PATH = REPO_ROOT / "eval" / "data" / "rc3" / "GUIDELINE.md"
LOG_NAME = "review_log.jsonl"
ACTIONS = ("keep", "edit", "drop")
TYPES = ("moment", "line", "question", "must_not", "ending")
GUIDELINE_HEADINGS = {
    "moments": "moment",
    "locked lines": "line",
    "questions": "question",
    "must not": "must_not",
    "ending": "ending",
}
AGREEMENT_PASS = 0.8
SHARED_SAMPLE = 6
SPOT_RATE = 5


# --- page (W3, S8) -------------------------------------------------------------------------------------------------


def guideline_checklists(path: Path = GUIDELINE_PATH) -> dict[str, list[str]]:
    """``{item type: [checklist entry]}`` from the guideline's ``- [ ]`` lines; empty when there is no guideline."""
    if not path.is_file():
        return {}
    out: dict[str, list[str]] = {}
    current = None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            current = GUIDELINE_HEADINGS.get(line[3:].strip().lower())
        elif line.startswith("# "):
            current = None
        elif current and line.strip().startswith("- [ ]"):
            out.setdefault(current, []).append(line.strip()[5:].strip())
    return out


def _fields(kind: str, item: Any) -> dict[str, Any]:
    """The editable fields of an item, as stored."""
    if kind == "moment":
        return {"description": item.get("description") or "", "source_refs": list(item.get("source_refs") or [])}
    if kind == "line":
        return {"text": item.get("text") or "", "speaker_id": item.get("speaker_id"), "source_ref": item.get("source_ref")}
    if kind == "question":
        return {"q": item.get("q") or "", "a": item.get("a") or "", "source_refs": list(item.get("source_refs") or [])}
    if kind == "must_not":
        return {"text": item or ""}
    return {"ending_ref": item}


def _refs(kind: str, fields: dict[str, Any]) -> list[str]:
    if kind in ("moment", "question"):
        return fields["source_refs"]
    ref = fields.get("source_ref") if kind == "line" else fields.get("ending_ref")
    return [ref] if ref else []


def _display(kind: str, fields: dict[str, Any], names: dict[str, str]) -> list[str]:
    """Readable lines for an item, entity IDs replaced by names. Plain text: the page sets it with ``textContent``."""
    if kind == "moment":
        return [replace_ids(fields["description"], names)]
    if kind == "line":
        speaker = names.get(fields["speaker_id"] or "", "(no speaker)")
        return [f"“{replace_ids(fields['text'], names)}”", f"— {speaker}"]
    if kind == "question":
        return [f"Q: {replace_ids(fields['q'], names)}", f"A: {replace_ids(fields['a'], names)}"]
    if kind == "must_not":
        return [replace_ids(fields["text"], names)]
    return [f"The story ends at {fields['ending_ref']}" if fields["ending_ref"] else "No ending set"]


def page_data(directory: Path) -> dict[str, Any]:
    """What the review page shows, as JSON-ready data. No run IDs, no scores."""
    case = load_case(directory)
    digest = case_digest(directory)
    raw = yaml.safe_load((directory / "case.yaml").read_text(encoding="utf-8"))
    names = variant_names(case.glossary)
    compare: dict[str, Any] = {}
    if (directory / COMPARE_FILE).exists():
        compare = json.loads((directory / COMPARE_FILE).read_text(encoding="utf-8"))
        if compare.get("case_digest") != digest:
            print(f"  note: {COMPARE_FILE} is for an earlier version of case.yaml; its marks are not shown",
                  file=sys.stderr)
            compare = {}
    marks, notes = compare.get("marks") or {}, compare.get("notes") or {}
    items = []
    for key, (kind, item) in item_keys(raw).items():
        fields = _fields(kind, item)
        items.append({
            "key": key, "type": kind, "mark": marks.get(key), "note": notes.get(key),
            "refs": _refs(kind, fields), "display": _display(kind, fields, names), "fields": fields,
        })
    first = {ONLY_A: 0, ONLY_B: 0}
    items.sort(key=lambda it: (first.get(it["mark"], 1), TYPES.index(it["type"])))
    return {
        "case_id": case.case_id,
        "case_digest": digest,
        "genre": case.genre,
        "items": items,
        "paragraphs": [p["id"] for p in case.paragraphs],
        "speakers": [{"id": k, "name": v} for k, v in names.items()],
        "checklists": guideline_checklists(),
        "_source_html": source_html(case, names),
    }


def page_html(data: dict[str, Any]) -> str:
    data = dict(data)
    source = data.pop("_source_html")
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return (
        _PAGE.replace("@@TITLE@@", html.escape(f"Review {data['case_id']}"))
        .replace("@@SOURCE@@", source)
        .replace("@@ANCHOR_PREFIX@@", paragraph_anchor(""))
        .replace("@@DATA@@", payload)
    )


def write_page(case_id: str, out_dir: Path = REVIEW_DIR) -> Path:
    directory = find_case_dir(case_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{case_id}.html"
    path.write_text(page_html(page_data(directory)), encoding="utf-8")
    return path


# --- apply (W4, S16) -----------------------------------------------------------------------------------------------


def _text(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where}: needs text")
    return value.strip()


def _ref_list(value: Any, where: str) -> list[str]:
    if not isinstance(value, list) or not value or not all(isinstance(r, str) and r.strip() for r in value):
        raise ValueError(f"{where}: needs at least one paragraph ref")
    return [r.strip() for r in value]


def _edited(kind: str, item: Any, fields: dict[str, Any], names: dict[str, str], key: str) -> Any:
    if kind == "moment":
        return {**item, "description": _text(fields.get("description"), key),
                "source_refs": _ref_list(fields.get("source_refs"), key)}
    if kind == "line":
        speaker_id = fields.get("speaker_id") or None
        return {"text": _text(fields.get("text"), key), "speaker_id": speaker_id,
                "speaker": names.get(speaker_id) if speaker_id else None,
                "source_ref": _text(fields.get("source_ref"), key)}
    if kind == "question":
        return {**item, "q": _text(fields.get("q"), key), "a": _text(fields.get("a"), key),
                "source_refs": _ref_list(fields.get("source_refs"), key)}
    if kind == "must_not":
        return _text(fields.get("text"), key)
    return _text(fields.get("ending_ref"), key)


def apply_decisions(raw: dict[str, Any], decisions: dict[str, Any], names: dict[str, str]) -> tuple[dict, dict]:
    """The ``case.yaml`` dict with every decision applied, and the counts of kept, edited and dropped items.

    Every item needs a decision, and every decision an item.
    """
    items = item_keys(raw)
    missing = [k for k in items if k not in decisions]
    unknown = [k for k in decisions if k not in items]
    if missing or unknown:
        raise ValueError(
            "the review doesn't match the case: "
            + "; ".join(x for x in (missing and f"no decision for {', '.join(missing)}",
                                    unknown and f"no item {', '.join(unknown)}") if x)
        )
    counts = {"kept": 0, "edited": 0, "dropped": 0}
    result: dict[str, list[Any]] = {t: [] for t in TYPES}
    for key, (kind, item) in items.items():
        decision = decisions[key] or {}
        action = decision.get("action")
        if action not in ACTIONS:
            raise ValueError(f"{key}: action {action!r} is not one of {', '.join(ACTIONS)}")
        if action == "drop":
            counts["dropped"] += 1
            continue
        if action == "edit":
            counts["edited"] += 1
            result[kind].append(_edited(kind, item, decision.get("fields") or {}, names, key))
        else:
            counts["kept"] += 1
            result[kind].append(item)
    contract = {**(raw.get("contract") or {}), "required_moments": result["moment"], "locked_lines": result["line"]}
    answer_key = {**(raw.get("answer_key") or {}), "questions": result["question"], "must_not": result["must_not"]}
    if "ending" in items:
        answer_key["ending_ref"] = result["ending"][0] if result["ending"] else None
    return {**raw, "contract": contract, "answer_key": answer_key}, counts


def _check_lines_word_for_word(case: Any) -> None:
    texts = {p["id"]: p["text"] for p in case.paragraphs}
    bad = [
        f"{line.text[:30]!r} is not word for word in {line.source_ref}"
        for line in case.contract.locked_lines
        if line.source_ref and line.text not in texts.get(line.source_ref, "")
    ]
    if bad:
        raise ValueError("locked lines: " + "; ".join(bad))


def apply_review(review: dict[str, Any], directory: Path, checked_by: str | None = None,
                 today: str | None = None) -> dict[str, Any]:
    """Write ``review`` into the case at ``directory`` and approve it. Returns the review log entry.

    Nothing is written unless the result loads and every locked line is word for word in its paragraph.
    """
    reviewer = (review.get("reviewer") or "").strip()
    if not reviewer:
        raise ValueError("the review has no reviewer label")
    if review.get("case_id") != directory.name:
        raise ValueError(f"the review is for {review.get('case_id')!r}, not {directory.name!r}")
    if review.get("case_digest") != case_digest(directory):
        raise ValueError(
            f"{directory.name} changed since its review page was made; make a new page and review it again"
        )
    raw = yaml.safe_load((directory / "case.yaml").read_text(encoding="utf-8"))
    names = variant_names(load_case(directory).glossary)
    new, counts = apply_decisions(raw, review.get("decisions") or {}, names)
    new.update(draft=False, labeled_by=reviewer, checked_by=(checked_by or reviewer))
    text = yaml.safe_dump(new, allow_unicode=True, sort_keys=False, width=100)

    with tempfile.TemporaryDirectory() as tmp:
        trial = Path(tmp) / directory.name
        trial.mkdir()
        for name in ("source.txt", "glossary.json"):
            shutil.copy2(directory / name, trial / name)
        (trial / "case.yaml").write_text(text, encoding="utf-8")
        _check_lines_word_for_word(load_case(trial))

    (directory / "case.yaml").write_text(text, encoding="utf-8")
    for name in (COMPARE_FILE, DRAFT_A, DRAFT_B):
        (directory / name).unlink(missing_ok=True)
    entry = {
        "kind": "review",
        "case_id": directory.name,
        "reviewer": reviewer,
        "minutes": round(float(review.get("seconds") or 0) / 60, 1),
        **counts,
        "date": today or date.today().isoformat(),
        "case_digest": case_digest(directory),
    }
    append_log(directory.parent, entry)
    return entry


# --- review log, spot checks (W5, S9) ------------------------------------------------------------------------------


def append_log(root: Path, entry: dict[str, Any]) -> None:
    with (root / LOG_NAME).open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def read_log(roots: tuple[Path, ...] | list[Path] = CASE_ROOTS) -> list[dict[str, Any]]:
    entries = []
    for root in roots:
        path = Path(root) / LOG_NAME
        if path.is_file():
            entries += [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return entries


def approved_cases(roots: tuple[Path, ...] | list[Path] = CASE_ROOTS) -> dict[str, tuple[Path, str]]:
    """``{case_id: (folder, digest)}`` of every approved (non-draft) case."""
    out = {}
    for root in roots:
        if not Path(root).is_dir():
            continue
        for sub in sorted(p for p in Path(root).iterdir() if (p / "case.yaml").exists()):
            raw = yaml.safe_load((sub / "case.yaml").read_text(encoding="utf-8")) or {}
            if raw.get("draft") is False:
                out[sub.name] = (sub, case_digest(sub))
    return out


def spot_pick(roots: tuple[Path, ...] | list[Path] = CASE_ROOTS, seed: int | None = None,
              today: str | None = None) -> tuple[list[str], bool]:
    """``(case IDs, newly drawn)``: the picks still waiting for a result, or else a new draw of 1 in 5 approved cases
    not yet picked or checked in their current version. A new draw is recorded in the log, so drawing again can't
    replace a pick nobody liked.
    """
    approved = approved_cases(roots)
    log = read_log(roots)
    current = {(cid, digest) for cid, (_, digest) in approved.items()}
    picked = {(e["case_id"], e["case_digest"]) for e in log if e.get("kind") == "spot_pick"}
    checked = {(e["case_id"], e["case_digest"]) for e in log if e.get("kind") == "spot"}
    pending = sorted(cid for cid, d in (picked - checked) & current)
    if pending:
        return pending, False
    eligible = sorted(cid for cid, d in current - picked - checked)
    if not eligible:
        return [], False
    seed = random.SystemRandom().randrange(1 << 30) if seed is None else seed
    chosen = sorted(random.Random(seed).sample(eligible, math.ceil(len(eligible) / SPOT_RATE)))
    for cid in chosen:
        folder, digest = approved[cid]
        append_log(folder.parent, {"kind": "spot_pick", "case_id": cid, "case_digest": digest, "seed": seed,
                                   "from": len(eligible), "date": today or date.today().isoformat()})
    return chosen, True


_DRAFT_FALSE = re.compile(r"^draft: false$", re.MULTILINE)


def spot_result(case_id: str, result: str, by: str, reason: str | None = None,
                roots: tuple[Path, ...] | list[Path] = CASE_ROOTS, today: str | None = None) -> dict[str, Any]:
    """Record a PD's spot check. ``sent-back`` makes the case a draft again."""
    if result not in ("ok", "sent-back"):
        raise ValueError(f"result {result!r} is not ok or sent-back")
    if not by.strip():
        raise ValueError("--by: who checked the case")
    if result == "sent-back" and not (reason or "").strip():
        raise ValueError("a case sent back needs --reason")
    directory = find_case_dir(case_id, roots)
    text = (directory / "case.yaml").read_text(encoding="utf-8")
    if len(_DRAFT_FALSE.findall(text)) != 1:
        raise ValueError(f"{case_id} is not an approved case (no single top-level 'draft: false')")
    entry = {"kind": "spot", "case_id": case_id, "case_digest": case_digest(directory), "result": result,
             "reason": (reason or "").strip() or None, "by": by.strip(), "date": today or date.today().isoformat()}
    if result == "sent-back":
        (directory / "case.yaml").write_text(_DRAFT_FALSE.sub("draft: true", text), encoding="utf-8")
    append_log(directory.parent, entry)
    return entry


# --- agreement (W6, S10) -------------------------------------------------------------------------------------------


def agreement(reviews: list[dict[str, Any]]) -> dict[str, Any]:
    """Share of items on which two reviewers made the same decision, per type and overall, over the shared cases."""
    by_case: dict[str, list[dict[str, Any]]] = {}
    for r in reviews:
        by_case.setdefault(r.get("case_id"), []).append(r)
    per_type = {t: [0, 0] for t in TYPES}
    per_case = {}
    for case_id, pair in sorted(by_case.items()):
        if len(pair) != 2 or pair[0].get("reviewer") == pair[1].get("reviewer"):
            raise ValueError(f"{case_id}: needs one review from each of two reviewers, got "
                             f"{[r.get('reviewer') for r in pair]}")
        a, b = pair
        if a.get("case_digest") != b.get("case_digest"):
            raise ValueError(f"{case_id}: the two reviews are of different versions of the case")
        da, db = a.get("decisions") or {}, b.get("decisions") or {}
        if set(da) != set(db):
            raise ValueError(f"{case_id}: the two reviews cover different items")
        same = 0
        for key in da:
            kind = key.split(":")[0]
            agreed = (da[key] or {}).get("action") == (db[key] or {}).get("action")
            counts = per_type.setdefault(kind, [0, 0])
            counts[0] += agreed
            counts[1] += 1
            same += agreed
        per_case[case_id] = (same, len(da))
    total_same = sum(s for s, _ in per_case.values())
    total = sum(n for _, n in per_case.values())
    overall = total_same / total if total else 0.0
    return {
        "cases": per_case,
        "types": {t: tuple(v) for t, v in per_type.items() if v[1]},
        "overall": (total_same, total),
        "rate": overall,
        "passed": bool(total) and overall >= AGREEMENT_PASS,
    }


def _pct(same: int, total: int) -> str:
    return f"{same}/{total} ({same / total:.0%})" if total else "-"


# --- CLI -------------------------------------------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("page", help="write the review page of a case")
    p.add_argument("case_id")
    p = sub.add_parser("apply", help="write a downloaded review into its case and approve it")
    p.add_argument("file", type=Path)
    p.add_argument("--checked-by", help="default: the reviewer")
    p = sub.add_parser("spot", help="draw 1 in 5 approved cases for a PD spot check")
    p.add_argument("--seed", type=int)
    p = sub.add_parser("spot-result", help="record a PD's spot check")
    p.add_argument("case_id")
    p.add_argument("result", choices=("ok", "sent-back"))
    p.add_argument("--by", required=True)
    p.add_argument("--reason")
    p = sub.add_parser("agreement", help="compare two reviewers' decisions over the shared sample")
    p.add_argument("files", type=Path, nargs="+")
    args = parser.parse_args()

    try:
        if args.command == "page":
            path = write_page(args.case_id)
            print(f"{path}\nOpen it in a browser; choices stay in the browser until you download the review.")
        elif args.command == "apply":
            review = json.loads(args.file.read_text(encoding="utf-8"))
            entry = apply_review(review, find_case_dir(str(review.get("case_id"))), args.checked_by)
            print(f"{entry['case_id']}: approved by {entry['reviewer']} in {entry['minutes']} min "
                  f"(kept {entry['kept']}, edited {entry['edited']}, dropped {entry['dropped']})")
        elif args.command == "spot":
            cases, new = spot_pick(seed=args.seed)
            if not cases:
                print("nothing to spot-check: every approved case is checked")
            else:
                print("drawn for a PD spot check:" if new else "still waiting for a spot-check result:")
                print("\n".join(f"  {c}" for c in cases))
        elif args.command == "spot-result":
            entry = spot_result(args.case_id, args.result, args.by, args.reason)
            print(f"{entry['case_id']}: {entry['result']}" + (" (now a draft again)" if args.result == "sent-back" else ""))
        else:
            reviews = [json.loads(f.read_text(encoding="utf-8")) for f in args.files]
            out = agreement(reviews)
            for case_id, (same, n) in out["cases"].items():
                print(f"  {case_id:<24} {_pct(same, n)}")
            for kind, (same, n) in out["types"].items():
                print(f"  {kind:<24} {_pct(same, n)}")
            print(f"  {'overall':<24} {_pct(*out['overall'])}")
            if len(out["cases"]) < SHARED_SAMPLE:
                print(f"  note: the shared sample is {SHARED_SAMPLE} cases; these files cover {len(out['cases'])}")
            print(f"{'PASS' if out['passed'] else 'FAIL'} (needs {AGREEMENT_PASS:.0%})")
            if not out["passed"]:
                sys.exit(1)
    except ValueError as err:
        raise SystemExit(str(err)) from err


_PAGE = r"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<title>@@TITLE@@</title>
<style>
  :root { --line: #d0d4da; --muted: #667085; --hl: #fff3c4; --a: #1d4ed8; --b: #b45309; --ok: #15803d; --drop: #b91c1c; }
  * { box-sizing: border-box; }
  body { margin: 0; font: 15px/1.6 system-ui, -apple-system, "Apple SD Gothic Neo", "Noto Sans KR", sans-serif; color: #1f2933; }
  header { position: sticky; top: 0; z-index: 2; background: #fff; border-bottom: 1px solid var(--line);
           padding: 10px 16px; display: flex; gap: 16px; align-items: center; flex-wrap: wrap; }
  header h1 { font-size: 17px; margin: 0; }
  header .muted { color: var(--muted); }
  main { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); height: calc(100vh - 56px); }
  #source, #items { overflow-y: auto; padding: 12px 16px; }
  #source { border-right: 1px solid var(--line); }
  .para { display: grid; grid-template-columns: 56px 1fr; gap: 8px; padding: 4px 6px; border-radius: 6px; }
  .para p { margin: 0; white-space: normal; }
  .para.hl { background: var(--hl); }
  .pnum { color: var(--muted); font: 12px/1.9 ui-monospace, monospace; }
  .item { border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px; margin-bottom: 10px; }
  .item.active { outline: 2px solid #f59e0b; }
  .item.done { border-left: 4px solid var(--ok); }
  .item.dropped { opacity: .6; border-left: 4px solid var(--drop); }
  .meta { display: flex; gap: 8px; align-items: center; font-size: 13px; color: var(--muted); flex-wrap: wrap; }
  .mark { font-weight: 600; padding: 0 6px; border-radius: 4px; background: #eef2f6; }
  .mark.only_a { color: var(--a); } .mark.only_b { color: var(--b); }
  .refs a { margin-right: 6px; font-family: ui-monospace, monospace; }
  .display p { margin: 6px 0; }
  .actions { display: flex; gap: 12px; margin-top: 6px; }
  .edit { display: none; margin-top: 8px; gap: 6px; flex-direction: column; }
  .item.editing .edit { display: flex; }
  .edit textarea { width: 100%; min-height: 56px; font: inherit; }
  .edit input[type=text], .edit select { font: inherit; }
  details.check { font-size: 13px; color: var(--muted); margin-top: 6px; }
  .note { font-size: 13px; color: var(--b); }
  button { font: inherit; padding: 4px 12px; }
</style>
</head>
<body>
<header>
  <h1 id="title"></h1>
  <span class="muted" id="progress"></span>
  <label>Reviewer <input type="text" id="reviewer" size="12"></label>
  <span class="muted">Time on page <span id="timer">0:00</span></span>
  <button id="download">Download review</button>
</header>
<main>
  <section id="source">
@@SOURCE@@
  </section>
  <section id="items"></section>
</main>
<script type="application/json" id="data">@@DATA@@</script>
<script>
(() => {
  const D = JSON.parse(document.getElementById('data').textContent);
  const KEY = 'rc3-review:' + D.case_id + ':' + D.case_digest;
  const TYPE_LABEL = { moment: 'Moment', line: 'Locked line', question: 'Question', must_not: 'Must not', ending: 'Ending' };
  const state = Object.assign({ reviewer: '', seconds: 0, decisions: {} }, JSON.parse(localStorage.getItem(KEY) || '{}'));
  const save = () => localStorage.setItem(KEY, JSON.stringify(state));
  const el = (tag, props = {}, ...kids) => {
    const n = Object.assign(document.createElement(tag), props);
    kids.forEach(k => n.append(k));
    return n;
  };
  document.getElementById('title').textContent = D.case_id + ' · ' + D.genre;

  const reviewer = document.getElementById('reviewer');
  reviewer.value = state.reviewer;
  reviewer.addEventListener('input', () => { state.reviewer = reviewer.value.trim(); save(); });

  const timer = document.getElementById('timer');
  const showTime = () => { const s = state.seconds; timer.textContent = Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };
  showTime();
  setInterval(() => { if (document.visibilityState === 'visible') { state.seconds += 1; showTime(); if (state.seconds % 5 === 0) save(); } }, 1000);
  document.addEventListener('visibilitychange', save);

  const paras = id => document.getElementById('@@ANCHOR_PREFIX@@' + id);
  const highlight = refs => {
    document.querySelectorAll('.para.hl').forEach(p => p.classList.remove('hl'));
    refs.forEach((r, i) => { const p = paras(r); if (p) { p.classList.add('hl'); if (i === 0) p.scrollIntoView({ block: 'center', behavior: 'smooth' }); } });
  };
  const splitRefs = s => s.split(/[\s,]+/).map(x => x.trim()).filter(Boolean);
  const refSelect = (value) => {
    const s = el('select');
    D.paragraphs.forEach(p => s.append(el('option', { value: p, textContent: p, selected: p === value })));
    return s;
  };

  const progress = document.getElementById('progress');
  const showProgress = () => {
    const done = D.items.filter(it => state.decisions[it.key]).length;
    progress.textContent = done + ' / ' + D.items.length + ' decided';
  };

  const list = document.getElementById('items');
  D.items.forEach(it => {
    const card = el('div', { className: 'item' });
    const meta = el('div', { className: 'meta' }, el('strong', { textContent: TYPE_LABEL[it.type] }));
    if (it.mark) meta.append(el('span', { className: 'mark ' + it.mark, textContent: it.mark }));
    const refs = el('span', { className: 'refs' });
    it.refs.forEach(r => refs.append(el('a', { href: '#@@ANCHOR_PREFIX@@' + r, textContent: r,
      onclick: e => { e.preventDefault(); highlight([r]); } })));
    meta.append(refs);
    card.append(meta);
    if (it.note) card.append(el('div', { className: 'note', textContent: it.note }));
    const disp = el('div', { className: 'display' });
    it.display.forEach(t => disp.append(el('p', { textContent: t })));
    card.append(disp);

    // Edit form, prefilled with the stored fields (IDs as stored).
    const f = it.fields, prev = (state.decisions[it.key] || {}).fields || f;
    const edit = el('div', { className: 'edit' });
    const inputs = {};
    const area = (name, label) => { inputs[name] = el('textarea', { value: prev[name] || '' }); edit.append(el('label', { textContent: label }), inputs[name]); };
    const refText = (name) => { inputs[name] = el('input', { type: 'text', value: (prev[name] || []).join(', ') }); edit.append(el('label', { textContent: 'Paragraphs (comma separated)' }), inputs[name]); };
    if (it.type === 'moment') { area('description', 'Description'); refText('source_refs'); }
    if (it.type === 'question') { area('q', 'Question'); area('a', 'Answer'); refText('source_refs'); }
    if (it.type === 'must_not') { area('text', 'Must not'); }
    if (it.type === 'line') {
      area('text', 'Line (word for word, as in the source)');
      const s = el('select');
      s.append(el('option', { value: '', textContent: '(no speaker)' }));
      D.speakers.forEach(v => s.append(el('option', { value: v.id, textContent: v.name, selected: v.id === prev.speaker_id })));
      inputs.speaker_id = s;
      inputs.source_ref = refSelect(prev.source_ref);
      edit.append(el('label', { textContent: 'Speaker' }), s, el('label', { textContent: 'Paragraph' }), inputs.source_ref);
    }
    if (it.type === 'ending') { inputs.ending_ref = refSelect(prev.ending_ref); edit.append(el('label', { textContent: 'Ending paragraph' }), inputs.ending_ref); }
    const readFields = () => {
      const out = {};
      for (const [k, n] of Object.entries(inputs)) out[k] = k === 'source_refs' ? splitRefs(n.value) : (n.value || (k === 'speaker_id' ? null : ''));
      return out;
    };

    const actions = el('div', { className: 'actions' });
    const decide = (action) => {
      state.decisions[it.key] = action === 'edit' ? { action, fields: readFields() } : { action };
      save(); paint(); showProgress();
    };
    const radios = {};
    ['keep', 'edit', 'drop'].forEach(a => {
      radios[a] = el('input', { type: 'radio', name: 'd-' + it.key, value: a, onchange: () => decide(a) });
      actions.append(el('label', {}, radios[a], ' ' + a));
    });
    Object.values(inputs).forEach(n => n.addEventListener('input', () => { if ((state.decisions[it.key] || {}).action === 'edit') decide('edit'); }));
    card.append(actions, edit);

    const checks = (D.checklists || {})[it.type] || [];
    if (checks.length) {
      const det = el('details', { className: 'check' }, el('summary', { textContent: 'Checklist' }));
      const ul = el('ul');
      checks.forEach(c => ul.append(el('li', { textContent: c })));
      det.append(ul);
      card.append(det);
    }
    const paint = () => {
      const d = state.decisions[it.key];
      Object.entries(radios).forEach(([a, r]) => { r.checked = !!d && d.action === a; });
      card.classList.toggle('done', !!d && d.action !== 'drop');
      card.classList.toggle('dropped', !!d && d.action === 'drop');
      card.classList.toggle('editing', !!d && d.action === 'edit');
    };
    card.addEventListener('click', e => {
      if (e.target.closest('.edit, .actions, a')) return;
      document.querySelectorAll('.item.active').forEach(c => c.classList.remove('active'));
      card.classList.add('active');
      highlight(it.refs);
    });
    paint();
    list.append(card);
  });
  showProgress();

  document.getElementById('download').addEventListener('click', () => {
    const missing = D.items.filter(it => !state.decisions[it.key]).length;
    if (!state.reviewer) { alert('Enter your reviewer label first.'); reviewer.focus(); return; }
    if (missing) { alert(missing + ' item(s) still need keep, edit or drop.'); return; }
    const decisions = {};
    D.items.forEach(it => { decisions[it.key] = state.decisions[it.key]; });
    const review = { format: 1, case_id: D.case_id, case_digest: D.case_digest, reviewer: state.reviewer,
                     seconds: state.seconds, saved_at: new Date().toISOString(), decisions };
    save();
    const blob = new Blob([JSON.stringify(review, null, 2)], { type: 'application/json' });
    const a = el('a', { href: URL.createObjectURL(blob),
                        download: 'review-' + D.case_id + '-' + state.reviewer.replace(/[^A-Za-z0-9_-]/g, '_') + '.json' });
    document.body.append(a); a.click(); a.remove();
  });
})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    main()
