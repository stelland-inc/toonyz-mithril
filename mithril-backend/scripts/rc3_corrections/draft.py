"""#1072 O4: draft one general rule per candidate category and add the drafts to ``cross_project.md``.

Reads ``corrections.jsonl`` and ``labels.jsonl`` (run ``count`` first) and the runs' StoryPacks from the sandbox
(read-only). A candidate that already has an ``accepted`` or ``rejected`` entry in ``rules.yaml`` is skipped. A draft
that names an entity from its cases' StoryPacks is drafted once more, then reported as needing a person to word it.
Nothing is written to ``rules.yaml``: an admin does that in a PR (S8, S11).

    .venv/bin/python -m scripts.rc3_corrections.draft [--min-projects 2] [--min-pds 2] [--floor 0.6]
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

from scripts import _sandbox
from scripts.rc3_corrections.collect import CORRECTIONS, OUT_DIR
from scripts.rc3_corrections.count import (
    CROSS_REPORT,
    candidates,
    counted_category,
    pick_labels,
    tally,
)
from scripts.rc3_corrections.label import LABELS, read_jsonl
from scripts.rc3_corrections.rules import load_rules
from scripts.rc3_eval.ids import ENTITY_ID

SECTION = "## Rule drafts"
MIN_NAME_LENGTH = 2  # a one-character "name" would match inside ordinary words
# Entity IDs carry romanized names (C_NARIN_PRESENT), so they're swapped for neutral labels before the model sees a case.
ID_KINDS = {"C": "Character", "L": "Place", "I": "Item"}


def neutral_case(row: dict) -> dict:
    """The template's case for one row, with every entity ID replaced by "Character 1", "Place 1" and so on.

    The labels are numbered per case, so the same ID reads the same within a case.
    """
    labels: dict[str, str] = {}

    def label_of(match) -> str:
        eid = match.group(0)
        if eid not in labels:
            kind = ID_KINDS.get(eid.split("_", 1)[0], "Entity")
            labels[eid] = f"{kind} {sum(v.startswith(kind + ' ') for v in labels.values()) + 1}"
        return labels[eid]

    def clean(value: str | None) -> str | None:
        return ENTITY_ID.sub(label_of, value) if isinstance(value, str) else value

    return {
        "before": {"speaker": clean(row.get("speakerBefore")), "text": clean(row.get("textBefore"))},
        "after": {"speaker": clean(row.get("speakerAfter")), "text": clean(row.get("textAfter"))},
        "paragraphs": {k: clean(v) for k, v in (row.get("paragraphs") or {}).items()},
    }


def pick_cases(rows: list[dict], limit: int) -> list[dict]:
    """Up to ``limit`` rows, taking one from each project in turn so no single project dominates."""
    by_project: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_project[row["projectId"]].append(row)
    queues = list(by_project.values())
    picked: list[dict] = []
    while queues and len(picked) < limit:
        for queue in list(queues):
            picked.append(queue.pop(0))
            if not queue:
                queues.remove(queue)
            if len(picked) == limit:
                break
    return picked


def names_in(text: str, names: set[str]) -> list[str]:
    """StoryPack names in ``text``, plus any entity ID (the model shouldn't see one, but an ID is a name)."""
    lowered = text.casefold()
    found = {n for n in names if len(n) >= MIN_NAME_LENGTH and n.casefold() in lowered}
    return sorted(found | set(ENTITY_ID.findall(text)))


def skipped_categories(rules: list[dict[str, Any]]) -> set[str]:
    return {r["category"] for r in rules if r["status"] in ("accepted", "rejected")}


def replace_section(report: str, section: str) -> str:
    """The report with its ``Rule drafts`` section (if any) replaced, so a re-run doesn't pile them up."""
    head = report.split(SECTION)[0].rstrip("\n")
    return head + "\n\n" + section


async def story_names(runs: set[tuple[str, str]]) -> set[str]:
    from app.core.rc3_script import entity_names
    from app.services.firestore import get_rc3_run_service

    names: set[str] = set()
    for project_id, run_id in sorted(runs):
        run = await get_rc3_run_service().get_run(project_id, run_id) or {}
        names.update(n for n in entity_names(run.get("storyPack") or {}).values() if n)
    return names


async def draft_rules(args: argparse.Namespace) -> list[str]:
    from app.config import get_settings
    from app.prompts.rc3_correction_label import CATEGORY_MEANINGS
    from app.prompts.rc3_rule_draft import ACTIVE_RC3_RULE_DRAFT_PROMPT as T
    from app.prompts.rc3_rule_draft import MAX_CASES, RESPONSE_SCHEMA
    from app.providers.llm import get_llm_provider

    rows = [r for r in read_jsonl(args.out / CORRECTIONS) if r["approved"]]
    labels = pick_labels(read_jsonl(args.out / LABELS))
    cats = tally(rows, labels, args.floor)["cats"]
    skip = skipped_categories(load_rules())
    todo = [c for c in candidates(cats, args.min_projects, args.min_pds) if c not in skip]
    settings = get_settings()
    provider = get_llm_provider("gemini")

    async def ask(category: str, cases: list[dict]) -> dict:
        prompt = T.render(
            category=category,
            meaning=CATEGORY_MEANINGS[category],
            cases=[neutral_case(r) for r in cases],
        )
        reply, _usage = await provider.generate_structured(
            T.model, prompt, RESPONSE_SCHEMA, api_key=settings.gemini_api_key, temperature=0.3,
            meta={"stage": "rc3_rule_draft", "prompt_version": T.version},
        )
        return reply

    lines: list[str] = []
    for category in todo:
        mine = [r for r in rows if counted_category(r, labels, args.floor) == category]
        cases = pick_cases(mine, MAX_CASES)
        names = await story_names({(r["projectId"], r["runId"]) for r in cases})
        evidence = (
            f"{len(mine)} corrections, {len({r['projectId'] for r in mine})} projects, "
            f"{len({e for r in mine for e in r.get('editors') or []})} PDs; drafted from {len(cases)}"
        )
        reply: dict = {}
        leaked: list[str] = []
        failed: str | None = None
        for attempt in (1, 2):
            try:
                reply = await ask(category, cases)
            except Exception as exc:
                print(f"  failed {category}: {exc}", file=sys.stderr)
                failed = type(exc).__name__
                reply = {}
                break
            leaked = names_in(f"{reply.get('rule', '')} {reply.get('exceptions', '')}", names)
            if not leaked:
                break
            print(f"  {category}: draft {attempt} names an entity; {'drafting again' if attempt == 1 else 'giving up'}",
                  file=sys.stderr)
        lines += [f"### {category}", "", f"Evidence: {evidence}.", ""]
        if failed:
            lines += [f"The model call failed ({failed}); run draft again, or a person words the rule.", ""]
        elif not reply.get("rule"):
            lines += ["The model returned no draft. Needs a person to word it.", ""]
        elif leaked:
            lines += ["Needs a person to word it: both drafts named a character, place or work from the cases.", ""]
        else:
            confidence = reply.get("confidence")
            lines += [
                f"- Rule: {reply['rule'].strip()}",
                f"- Exceptions: {(reply.get('exceptions') or '').strip() or 'none'}",
                f"- Model confidence: {confidence if isinstance(confidence, (int, float)) else 'n/a'}",
                "",
            ]
    section = "\n".join(
        [SECTION, "", f"Drafted {date.today().isoformat()} (template {T.id} {T.version}). Read each draft before it "
         "goes into `rules.yaml`: the name check only knows StoryPack names and entity IDs, not nicknames.", ""]
        + (lines or ["No candidate needs a draft.", ""])
    )
    report = args.out / CROSS_REPORT
    if not report.exists():
        raise SystemExit(f"{report} not found; run count first")
    report.write_text(replace_section(report.read_text(encoding="utf-8"), section), encoding="utf-8")
    return todo


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--min-projects", type=int, default=2)
    parser.add_argument("--min-pds", type=int, default=2)
    parser.add_argument("--floor", type=float, default=0.6)
    parser.add_argument("--env-file", default=_sandbox.DEFAULT_ENV_FILE)
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    args = parser.parse_args()
    load_rules()  # a malformed rules file stops the run before any call
    _sandbox.prepare(args.env_file, require_user=False)
    todo = asyncio.run(draft_rules(args))
    print(f"drafted: {', '.join(todo) or 'none'} (added to {args.out / CROSS_REPORT})")


if __name__ == "__main__":
    main()
