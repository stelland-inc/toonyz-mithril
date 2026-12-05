"""Merge two drafts of an RC3 eval case and mark where they agree (#1076 W2, S7).

    python -m scripts.rc3_eval.compare_drafts <case_id> [--force]

Reads ``draft-a.yaml`` and ``draft-b.yaml`` (``draft_case.py --out-name``), writes ``case.yaml`` (the union of their
items, A's wording where both have an item, still ``draft: true``) and ``compare.json`` with a mark per item:
``agreed``, ``only_a`` or ``only_b``. The marks only order the review; agreed items are reviewed too.

- Moments agree when they mostly cite the same refs: the shared refs are at least half of the smaller moment's.
  On texts cut into many short paragraphs, two drafts of one moment rarely cite exactly the same ones.
- Locked lines agree when they have the same ref, the same text (whitespace and Unicode form aside) and the same
  ``speaker_id``.
- Questions agree when their refs overlap.
- ``must_not`` entries agree when their text is the same.
- The ending agrees when ``ending_ref`` is the same; otherwise A's is kept and B's is noted for the reviewer.

``case.yaml`` is never replaced without ``--force``: it may hold #1072 rule items or a reviewer's work.
"""

from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from pathlib import Path
from typing import Any

import yaml

from scripts.rc3_eval.case import case_digest, find_case_dir, load_case

DRAFT_A, DRAFT_B = "draft-a.yaml", "draft-b.yaml"
COMPARE_FILE = "compare.json"
AGREED, ONLY_A, ONLY_B = "agreed", "only_a", "only_b"


def item_keys(raw: dict[str, Any]) -> dict[str, tuple[str, Any]]:
    """Every reviewable item of a ``case.yaml`` dict, as ``{key: (type, item)}`` in case order.

    Keys are stable for an unchanged file (the review page embeds the case digest): ``moment:<id>``, ``line:<index>``,
    ``question:<id>``, ``must_not:<index>`` and ``ending``.
    """
    contract = raw.get("contract") or {}
    key = raw.get("answer_key") or {}
    out: dict[str, tuple[str, Any]] = {}
    for m in contract.get("required_moments") or []:
        out[f"moment:{m['id']}"] = ("moment", m)
    for i, line in enumerate(contract.get("locked_lines") or []):
        out[f"line:{i}"] = ("line", line)
    for q in key.get("questions") or []:
        out[f"question:{q['id']}"] = ("question", q)
    for i, text in enumerate(key.get("must_not") or []):
        out[f"must_not:{i}"] = ("must_not", text)
    if "ending_ref" in key:
        out["ending"] = ("ending", key.get("ending_ref"))
    return out


def _norm(text: str | None) -> str:
    return " ".join(unicodedata.normalize("NFKC", text or "").split())


def _pair(
    a_items: list[Any], b_items: list[Any], score
) -> tuple[list[tuple[Any, Any | None]], list[Any]]:
    """Match each A item to the unused B item with the highest positive ``score``; one to one, in A's order.

    Returns ``[(a, b or None)]`` and the B items left over.
    """
    left = list(b_items)
    pairs = []
    for a in a_items:
        best, best_score = None, 0
        for b in left:
            s = score(a, b)
            if s > best_score:
                best, best_score = b, s
        if best is not None:
            left.remove(best)
        pairs.append((a, best))
    return pairs, left


def _mostly_same_refs(a: dict, b: dict) -> int:
    """The number of shared refs when they are at least half of the smaller moment's refs, else 0."""
    ra, rb = set(a.get("source_refs") or []), set(b.get("source_refs") or [])
    shared = len(ra & rb)
    return shared if ra and rb and shared * 2 >= min(len(ra), len(rb)) else 0


def _overlap(a: dict, b: dict) -> int:
    return len(set(a.get("source_refs") or []) & set(b.get("source_refs") or []))


def _same_line(a: dict, b: dict) -> int:
    return int(
        a.get("source_ref") == b.get("source_ref")
        and _norm(a.get("text")) == _norm(b.get("text"))
        and (a.get("speaker_id") or None) == (b.get("speaker_id") or None)
    )


def _same_text(a: str, b: str) -> int:
    return int(_norm(a) == _norm(b))


def merge(a: dict[str, Any], b: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str], dict[str, str]]:
    """``(case dict, marks, notes)`` for two draft dicts. Marks and notes are keyed by ``item_keys`` of the result."""
    marks: dict[str, str] = {}
    notes: dict[str, str] = {}
    ca, cb = a.get("contract") or {}, b.get("contract") or {}
    ka, kb = a.get("answer_key") or {}, b.get("answer_key") or {}

    def union(a_items, b_items, score):
        pairs, only_b = _pair(a_items, b_items, score)
        return [(x, AGREED if y is not None else ONLY_A) for x, y in pairs] + [(y, ONLY_B) for y in only_b]

    moments = []
    for item, mark in union(ca.get("required_moments") or [], cb.get("required_moments") or [], _mostly_same_refs):
        moments.append({**item, "id": f"M{len(moments) + 1}"})
        marks[f"moment:{moments[-1]['id']}"] = mark
    lines = []
    for item, mark in union(ca.get("locked_lines") or [], cb.get("locked_lines") or [], _same_line):
        marks[f"line:{len(lines)}"] = mark
        lines.append(dict(item))
    questions = []
    for item, mark in union(ka.get("questions") or [], kb.get("questions") or [], _overlap):
        questions.append({**item, "id": f"Q{len(questions) + 1}"})
        marks[f"question:{questions[-1]['id']}"] = mark
    must_not = []
    for item, mark in union(ka.get("must_not") or [], kb.get("must_not") or [], _same_text):
        marks[f"must_not:{len(must_not)}"] = mark
        must_not.append(item)
    ending = ka.get("ending_ref")
    if ending == kb.get("ending_ref"):
        marks["ending"] = AGREED
    else:
        marks["ending"] = ONLY_A
        notes["ending"] = f"draft B ends at {kb.get('ending_ref')}"

    case = {
        **a,
        "draft": True,
        "labeled_by": None,
        "checked_by": None,
        "contract": {**ca, "required_moments": moments, "locked_lines": lines},
        "answer_key": {**ka, "questions": questions, "ending_ref": ending, "must_not": must_not},
    }
    return case, marks, notes


def compare(directory: Path, force: bool = False) -> dict[str, Any]:
    """Merge the two drafts in ``directory`` into ``case.yaml`` and write ``compare.json``. Returns its content."""
    if (directory / "case.yaml").exists() and not force:
        raise ValueError(
            f"{directory / 'case.yaml'} already exists (it may hold rule items or a review); use --force to replace it"
        )
    drafts = []
    for name in (DRAFT_A, DRAFT_B):
        if not (directory / name).exists():
            raise ValueError(f"{directory / name} is missing; write it with draft_case.py --out-name {name}")
        load_case(directory, name)  # refs and speakers must be valid before merging
        drafts.append(yaml.safe_load((directory / name).read_text(encoding="utf-8")))
    a, b = drafts
    for field in ("case_id", "paragraph_split"):
        if a.get(field) != b.get(field):
            raise ValueError(f"the drafts disagree on {field}: {a.get(field)!r} vs {b.get(field)!r}")

    case, marks, notes = merge(a, b)
    text = yaml.safe_dump(case, allow_unicode=True, sort_keys=False, width=100)
    previous = (directory / "case.yaml").read_text(encoding="utf-8") if (directory / "case.yaml").exists() else None
    (directory / "case.yaml").write_text(text, encoding="utf-8")
    try:
        load_case(directory)
    except ValueError:
        if previous is None:
            (directory / "case.yaml").unlink()
        else:
            (directory / "case.yaml").write_text(previous, encoding="utf-8")
        raise
    result = {"case_digest": case_digest(directory), "marks": marks, "notes": notes}
    (directory / COMPARE_FILE).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def summary(marks: dict[str, str]) -> str:
    counts: dict[str, dict[str, int]] = {}
    for key, mark in marks.items():
        kind = key.split(":")[0]
        counts.setdefault(kind, {AGREED: 0, ONLY_A: 0, ONLY_B: 0})[mark] += 1
    return "\n".join(
        f"  {kind:<9} agreed {c[AGREED]:>2}  only_a {c[ONLY_A]:>2}  only_b {c[ONLY_B]:>2}" for kind, c in counts.items()
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("case_id")
    parser.add_argument("--force", action="store_true", help="replace an existing case.yaml")
    args = parser.parse_args()
    try:
        directory = find_case_dir(args.case_id)
        result = compare(directory, args.force)
    except ValueError as err:
        raise SystemExit(str(err)) from err
    print(f"{directory / 'case.yaml'} (draft: true) and {COMPARE_FILE}:")
    print(summary(result["marks"]))
    for key, note in result["notes"].items():
        print(f"  note: {key}: {note}", file=sys.stderr)
    print(f"next: python -m scripts.rc3_eval.review page {args.case_id}")


if __name__ == "__main__":
    main()
