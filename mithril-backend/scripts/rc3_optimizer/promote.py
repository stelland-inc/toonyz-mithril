"""#1079 L5, L6, S12: the report of an optimizer run and its promotion checklist.

- ``report``: the winner's block and its diff against the seed, its train scores with noise, the front by generation,
  guard rejections by reason, the batch filter's measured miss rate (S7), cost and time. Read from the O-file only.
- ``promote``: the five steps of S12 with what's done (from the O-file, ``held_out_uses.jsonl``, ``rules.yaml`` and
  the shipped ``LEARNED_RULES``); draft ``rules.yaml`` entries for each new or reworded line, written for review to the
  run directory and never into ``rules.yaml``; and the ``rc3_candidates.py`` entry for the registration PR.

Neither runs held-out nor registers anything: each promotion step stays a person's deliberate act.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from scripts.rc3_eval import stats
from scripts.rc3_eval.case import REPO_ROOT
from scripts.rc3_optimizer.candidate import OPTIMIZER_DIR
from scripts.rc3_optimizer.experiment import Experiment

HELD_OUT_USES = REPO_ROOT / "eval" / "data" / "rc3" / "held_out_uses.jsonl"
PD_THRESHOLD = 0.75  # #1075's protocol agreement threshold (S12.2)
PD_MIN_DECISIVE = 20
_RULE_ID = re.compile(r"R(\d{3,})")

# What the reflector read (S4) -> the #1072 category a line targeting it most likely belongs to. A proposal for the
# reviewer, who confirms or changes it (S12.3).
CATEGORY_OF = {
    "answers": "cause_missing",
    "missed_moments": "event_missing",
    "locked_missing": "event_missing",
    "locked_speaker_wrong": "speaker_wrong",
    "endings_lost": "event_missing",
    "codes": "other",
}


def _fmt(x: Any, digits: int = 3, sign: bool = False) -> str:
    if not isinstance(x, (int, float)) or (isinstance(x, float) and not math.isfinite(x)):
        return "—"
    return f"{x:+.{digits}f}" if sign else f"{x:.{digits}f}"


def _by_id(exp: Experiment) -> dict[str, dict[str, Any]]:
    return {c["id"]: c for c in exp.candidates}


def lineage(exp: Experiment, cid: str) -> list[dict[str, Any]]:
    """``cid`` and its first parents back to the seed, seed first."""
    by_id = _by_id(exp)
    out = []
    seen = set()
    while cid in by_id and cid not in seen:
        seen.add(cid)
        out.append(by_id[cid])
        parents = by_id[cid]["parents"]
        if not parents:
            break
        cid = parents[0]
    return list(reversed(out))


def block_diff(seed: list[list[str]], lines: list[list[str]]) -> list[tuple[str, str, str, str | None]]:
    """(mark, line ID, text, the seed's text when reworded): ``=`` kept, ``+`` added, ``~`` reworded, ``-`` removed."""
    before = {lid: text for lid, text in seed}
    now = {lid for lid, _ in lines}
    out: list[tuple[str, str, str, str | None]] = []
    for lid, text in lines:
        if lid not in before:
            out.append(("+", lid, text, None))
        elif before[lid] != text:
            out.append(("~", lid, text, before[lid]))
        else:
            out.append(("=", lid, text, None))
    out += [("-", lid, text, None) for lid, text in seed if lid not in now]
    return out


def _winner_diff(exp: Experiment) -> list[tuple[str, str, str, str | None]]:
    if not exp.winner:
        return []
    by_id = _by_id(exp)
    seed_lines = (by_id.get(exp.seed or "") or {}).get("lines") or []
    lines = by_id[exp.winner.id].get("lines") or []
    return block_diff(seed_lines, lines)


def changed(exp: Experiment) -> list[tuple[str, str, str, str | None]]:
    """The winner's new and reworded lines against the seed."""
    return [d for d in _winner_diff(exp) if d[0] in ("+", "~")]


def removed(exp: Experiment) -> list[tuple[str, str, str, str | None]]:
    """The seed's lines the winner dropped."""
    return [d for d in _winner_diff(exp) if d[0] == "-"]


# --- the batch filter (S7) -------------------------------------------------------------------------------------------


def filter_misses(exp: Experiment) -> tuple[int, int]:
    """(sampled batch failures that did well on full, sampled): did well = a full mean above its parent's."""
    by_id = _by_id(exp)
    sampled = [c for c in exp.candidates if (c.get("full") or {}).get("sampled")]
    good = 0
    for c in sampled:
        mine = (c.get("full") or {}).get("objective")
        refs = [(by_id.get(p, {}).get("full") or {}).get("objective") for p in c["parents"]]
        refs = [r for r in refs if isinstance(r, (int, float))]
        if isinstance(mine, (int, float)) and refs and mine > max(refs):
            good += 1
    return good, len(sampled)


# --- report (L5) -----------------------------------------------------------------------------------------------------


def report(exp: Experiment) -> str:
    by_id = _by_id(exp)
    budget = exp.budget
    pooled = (exp.inputs.get("noise") or {}).get("pooled_variance")
    out = [f"# {exp.id}: optimizer run{' (exploratory: never promoted)' if exp.exploratory else ''}", ""]
    out.append(
        f"Status: {exp.status}{f' ({exp.stop})' if exp.stop else ''}. {len(exp.generations)} generation(s) of "
        f"{exp.settings.get('generations', '?')}, {len(exp.candidates)} candidate(s). Reflector "
        f"{(exp.inputs.get('reflector') or {}).get('model') or exp.settings.get('reflector_model') or '?'}."
    )
    out.append(
        f"Cost: ${_fmt(budget.get('spent_usd'), 2)} of "
        f"{'$' + _fmt(budget.get('usd'), 2) if budget.get('usd') is not None else 'no budget'} "
        f"({budget.get('runs', 0)} local runs, mean ${_fmt(budget.get('mean_run_usd'), 4)} a run; "
        f"${_fmt(budget.get('other_usd'), 2)} on reflection, merges and conflict checks). "
        f"Time: {exp.time_s / 3600:.2f} h."
    )
    out.append("")

    out.append("## Winner")
    out.append("")
    if exp.winner:
        w = exp.winner
        out.append(f"{w.id}: objective {_fmt(w.objective)}, {_fmt(w.vs_seed, sign=True)} over the seed "
                   f"(noise margin {_fmt(w.noise_margin)}): beyond noise on train.")
    elif exp.best:
        b = exp.best
        out.append(f"None: no candidate beat the seed beyond noise. Best: {b.id}, objective {_fmt(b.objective)}, "
                   f"{_fmt(b.vs_seed, sign=True)} over the seed (noise margin {_fmt(b.noise_margin)}).")
    else:
        out.append("None: no candidate other than the seed was evaluated in full.")
    shown = exp.winner or exp.best
    if shown:
        record = by_id[shown.id]
        seed = by_id.get(exp.seed or "") or {}
        out += ["", "### Block, against the seed", ""]
        if record.get("lines") is None:
            out.append("(withheld: a line held a name)")
        else:
            out.append("```diff")
            for mark, lid, text, was in block_diff(seed.get("lines") or [], record["lines"]):
                prefix = {"=": " ", "+": "+", "~": "~", "-": "-"}[mark]
                out.append(f"{prefix} [{lid}] {text}")
                if was is not None:
                    out.append(f"  (was: {was})")
            out.append("```")
        out += ["", "### Lineage", ""]
        for c in lineage(exp, shown.id):
            kind = (c.get("edit") or {}).get("kind", "seed")
            out.append(f"- {c['id']} (generation {c['generation']}, {kind}): "
                       f"{c.get('hypothesis') or '—'}; full {_fmt((c.get('full') or {}).get('objective'))}")
        seed_cases = (seed.get("full") or {}).get("per_case") or {}
        mine = (record.get("full") or {}).get("per_case") or {}
        repeats_a = (record.get("full") or {}).get("repeats") or 1
        repeats_b = (seed.get("full") or {}).get("repeats") or 1
        out += ["", "### Train scores by case", "", "| case | seed | candidate | change | noise margin |",
                "|---|---|---|---|---|"]
        for case in sorted(set(seed_cases) | set(mine)):
            a, b = mine.get(case), seed_cases.get(case)
            delta = a - b if isinstance(a, (int, float)) and isinstance(b, (int, float)) else None
            margin = (stats.Z_95 * stats.standard_error(pooled, repeats_a, repeats_b, 1)
                      if isinstance(pooled, (int, float)) else None)
            out.append(f"| {case} | {_fmt(b)} | {_fmt(a)} | {_fmt(delta, sign=True)} | {_fmt(margin)} |")
    out.append("")

    out += ["## The front by generation", "", "| generation | proposed | rejected | batch | full | sampled | merge |"
            " front | spent |", "|---|---|---|---|---|---|---|---|---|"]
    for g in exp.generations:
        out.append(
            f"| {g['generation']} | {len(g.get('proposals') or [])} | {len(g.get('rejected') or [])} | "
            f"{len(g.get('batch_runs') or [])} | {', '.join(g.get('full_runs') or []) or '—'} | "
            f"{g.get('sampled') or '—'} | {g.get('merge') or '—'} | "
            f"{', '.join(g['front']) if 'front' in g else '(stopped)'} | "
            f"{'$' + _fmt(g.get('spent_usd'), 2) if 'spent_usd' in g else '—'} |"
        )
    out.append("")

    reasons = Counter((c.get("guard") or {}).get("reason") for c in exp.candidates if c["status"] == "rejected")
    failed = sum(c["status"] == "reflect_failed" for c in exp.candidates)
    out += ["## Guard rejections", ""]
    if reasons:
        out += ["| reason | candidates |", "|---|---|"] + [f"| {r} | {n} |" for r, n in sorted(reasons.items())]
    else:
        out.append("None.")
    out.append(f"\nReflections or merges with no usable reply: {failed}.")
    out.append("")

    good, sampled = filter_misses(exp)
    out += ["## The batch filter", ""]
    if sampled:
        out.append(f"Of {sampled} batch failure(s) sampled into a full run, {good} did better than their parent "
                   f"there: a miss rate of {good / sampled:.0%} (S7; a small sample).")
    else:
        out.append("No batch failure was sampled into a full run (one is, every third generation).")
    return "\n".join(out) + "\n"


# --- promotion (L6, S12) ---------------------------------------------------------------------------------------------


def load_uses(path: Path = HELD_OUT_USES) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def promotion_uses(exp: Experiment, uses: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Held-out uses of kind ``promotion`` whose reason names this run."""
    token = re.compile(rf"\b{re.escape(exp.id)}\b")
    return [u for u in uses if u.get("kind") == "promotion" and token.search(str(u.get("reason") or ""))]


def pd_passed(pd: dict[str, Any] | None) -> bool | None:
    """S12.2: at least 75% agreement on at least 20 decisive pairs; ``None`` when not recorded."""
    if not pd:
        return None
    decisive, agree = pd.get("decisive"), pd.get("agree")
    if not isinstance(decisive, int) or not isinstance(agree, int):
        return None
    return decisive >= PD_MIN_DECISIVE and agree / decisive >= PD_THRESHOLD


def checklist(
    exp: Experiment, uses: list[dict[str, Any]], rules: list[dict[str, Any]], learned: list[tuple[str, str]]
) -> list[tuple[str, bool, str]]:
    """The five steps of S12 as (step, done, what is known)."""
    p = exp.promotion
    steps: list[tuple[str, bool, str]] = []

    spent = promotion_uses(exp, uses)
    held = p.held_out
    if held and held.get("passed") is not None:
        detail = (f"{'passed' if held['passed'] else 'failed'}: objective {_fmt(held.get('vs_current'), sign=True)} "
                  f"against the current 02, beyond noise {held.get('beyond_noise')}, guardrails ok "
                  f"{held.get('guardrails_ok')}")
        steps.append(("1. held-out on sandbox", bool(held["passed"]), detail))
    elif spent:
        steps.append(("1. held-out on sandbox", False,
                      f"run on {spent[-1].get('date', '?')} ({spent[-1].get('points', '?')} points); result not "
                      "recorded in promotion.held_out"))
    else:
        candidate = f"`{p.candidate}` registered" if p.candidate else "register the winner as a #1077 candidate first"
        steps.append(("1. held-out on sandbox", False,
                      f"{candidate}; then `run.py --held-out --use promotion --candidate … --reason \"{exp.id}\"` "
                      "(2 points)"))

    passed = pd_passed(p.pd_check)
    if passed is None:
        steps.append(("2. blind PD check", False,
                      f"not recorded (needs >= {PD_THRESHOLD:.0%} on >= {PD_MIN_DECISIVE} decisive pairs)"))
    else:
        pd = p.pd_check or {}
        steps.append(("2. blind PD check", passed, f"{pd['agree']} of {pd['decisive']} decisive pairs prefer the "
                                                    f"winner ({'passed' if passed else 'not passed'})"))

    lines = changed(exp)
    accepted = [
        r for r in rules
        if r.get("source") == "optimizer" and exp.id in (r.get("trials") or []) and r.get("status") == "accepted"
    ]
    accepted_texts = {str(r.get("rule") or "").strip() for r in accepted}
    reviewed = [lid for _, lid, text, _ in lines if text.strip() in accepted_texts]
    # A winner that only removes lines has no new rule to review.
    steps.append(("3. each line reviewed as a rule", len(reviewed) == len(lines),
                  f"{len(reviewed)} of {len(lines)} new or reworded line(s) accepted in rules.yaml with trial "
                  f"{exp.id}" if lines else "no new or reworded lines: nothing to review"))

    shipped_texts = {text.strip() for _, text in learned}
    shipped_ids = {lid for lid, _ in learned}
    winner_lines = ((_by_id(exp).get(exp.winner.id) or {}).get("lines") or []) if exp.winner else []
    in_block = sum(text.strip() in shipped_texts for _, text in winner_lines)
    # A line the winner removed must be gone from the shipped block too.
    still_there = [lid for _, lid, _, _ in removed(exp) if lid in shipped_ids]
    shipped = bool(exp.winner) and in_block == len(winner_lines) and not still_there
    steps.append(("4. shipped through #1077", shipped,
                  f"{in_block} of {len(winner_lines)} winner line(s) in LEARNED_RULES"
                  + (f"; removed line(s) still shipped: {', '.join(still_there)}" if still_there else "")
                  + (f"; {p.shipped}" if p.shipped else "")))
    steps.append(("5. watched", bool(p.watch), str(p.watch) if p.watch else "#1077's monthly rates, after shipping"))
    return steps


def _next_rule_numbers(rules: list[dict[str, Any]]) -> int:
    numbers = [int(m.group(1)) for r in rules if (m := _RULE_ID.fullmatch(str(r.get("id") or "")))]
    return max(numbers, default=0) + 1


def origin(exp: Experiment, line: tuple[str, str]) -> dict[str, Any] | None:
    """The earliest candidate in the winner's ancestry that wrote ``line`` (its ID with this text) when no parent had it."""
    by_id = _by_id(exp)

    def has(cid: str) -> bool:
        return tuple(line) in {tuple(x) for x in (by_id.get(cid, {}).get("lines") or [])}

    stack, seen, found = [exp.winner.id] if exp.winner else [], set(), None
    while stack:
        cid = stack.pop()
        if cid in seen or cid not in by_id or not has(cid):
            continue
        seen.add(cid)
        c = by_id[cid]
        if not any(has(p) for p in c["parents"]) and (found is None or c["generation"] < found["generation"]):
            found = c
        stack.extend(c["parents"])
    return found


def failure_counts(runs: list[dict[str, Any]], case_ids: set[str]) -> tuple[dict[str, int], int]:
    """What the reflector read for a parent on a batch, as counts (S12.3's evidence): (counts, cases with any)."""
    counts: Counter[str] = Counter()
    cases: set[str] = set()
    for run in runs:
        if run.get("case_id") not in case_ids or run.get("status") != "scored" or not run.get("scores"):
            continue
        s = run["scores"]
        found = Counter()
        found["answers"] += sum(q.get("grade") in ("partial", "wrong") for q in (s.get("questions") or {}).get(
            "questions") or [])
        found["missed_moments"] += sum(not v for v in ((s.get("moments") or {}).get("items") or {}).values())
        for item in (s.get("locked_lines") or {}).get("items") or []:
            if item.get("status") == "speaker_wrong":
                found["locked_speaker_wrong"] += 1
            elif item.get("status") != "kept":
                found["locked_missing"] += 1
        found["endings_lost"] += (s.get("ending") or {}).get("kept") is False
        found["codes"] += len((s.get("errors") or {}).get("codes") or [])
        found = Counter({k: v for k, v in found.items() if v})
        if found:
            cases.add(run["case_id"])
        counts.update(found)
    return dict(sorted(counts.items())), len(cases)


def _runs(run_dir: Path, cid: str) -> list[dict[str, Any]] | None:
    path = run_dir / "runs" / f"{cid}.full.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def draft_rules(exp: Experiment, rules: list[dict[str, Any]], run_dir: Path, today: date | None = None
                ) -> list[dict[str, Any]]:
    """S12.3: one ``rules.yaml`` entry per new or reworded winner line, for review. Its category is proposed from the
    failures its edit targeted (the parent's on that generation's batch), its hypothesis is its reasoning, and its
    evidence is counts."""
    by_gen = {g["generation"]: g for g in exp.generations}
    number = _next_rule_numbers(rules)
    out = []
    for mark, lid, text, _ in changed(exp):
        first = origin(exp, (lid, text))
        counts: dict[str, int] = {}
        cases = 0
        if first and (first.get("edit") or {}).get("kind") != "merge" and first["parents"]:
            runs = _runs(run_dir, first["parents"][0])
            batch = set((by_gen.get(first["generation"]) or {}).get("batch") or [])
            if runs is not None:
                counts, cases = failure_counts(runs, batch)
        top = max(counts, key=lambda k: (counts[k], -list(CATEGORY_OF).index(k))) if counts else None
        entry: dict[str, Any] = {
            "id": f"R{number:03d}",
            "status": "accepted",
            "source": "optimizer",
            "category": CATEGORY_OF.get(top or "", "other"),
            "rule": text,
            "exceptions": "",
            "reasoning": (first or {}).get("hypothesis") or "",
            "evidence": {"projects": cases, "pds": 0, "corrections": 0, "report": exp.id, "failures": counts},
            "decided_by": "<quality owner>",
            "decided_at": (today or date.today()).isoformat(),
            "check": "none",
            "trials": [exp.id],
            "line_id": lid,
        }
        if mark == "~":
            entry["rewords"] = lid
        out.append(entry)
        number += 1
    return out


def candidate_entry(exp: Experiment) -> str:
    """S12.1: the ``CANDIDATES`` entry for ``app/prompts/rc3_candidates.py``, to paste into the registration PR."""
    if not exp.winner:
        return ""
    w = exp.winner
    lines = _by_id(exp)[w.id].get("lines") or []
    name = "opt_" + re.sub(r"[^a-z0-9]+", "_", w.id.lower()).strip("_")
    body = "\n".join(f"        ({lid!r}, {text!r})," for lid, text in lines)
    return (
        f"    # {exp.id}'s winner {w.id} (#1079 S12.1): {w.vs_seed:+.3f} over the seed on train.\n"
        f'    "{name}": Candidate(name="{name}", version="v1", lines=(\n{body}\n    )),'
    )


def promote(exp: Experiment, rules: list[dict[str, Any]], learned: list[tuple[str, str]],
            uses: list[dict[str, Any]], run_dir: Path | None = None) -> tuple[str, Path | None]:
    """The checklist text and the draft rules file it wrote (``None`` when there is nothing to promote)."""
    out = [f"# Promoting {exp.id}", ""]
    if exp.exploratory:
        out.append("Exploratory run (before local parity passed): logged, never promoted (S14).")
        return "\n".join(out) + "\n", None
    if not exp.winner:
        out.append("No winner: no candidate beat the seed beyond noise on train. Nothing to promote.")
        return "\n".join(out) + "\n", None
    out.append(f"Winner {exp.winner.id}: {exp.winner.vs_seed:+.3f} over the seed on train "
               f"(noise margin {exp.winner.noise_margin:.3f}).")
    out.append("")
    for step, done, detail in checklist(exp, uses, rules, learned):
        out.append(f"[{'x' if done else ' '}] {step}: {detail}")
    out.append(f"\nDecision: {exp.decision or 'none yet'}" + (f" ({exp.decided_by})" if exp.decided_by else ""))

    run_dir = run_dir or OPTIMIZER_DIR / exp.id
    drafts = draft_rules(exp, rules, run_dir)
    path = run_dir / "rules.draft.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    header = (f"# Draft rules.yaml entries for {exp.id}'s winner (#1079 S12.3). For review by the quality owner and\n"
              "# the package authors: each is copied into rules.yaml by hand, edited or dropped. An edit to a line's\n"
              "# text sends the block back to step 1. `category` is proposed from the failures the edit targeted.\n")
    path.write_text(header + yaml.safe_dump(drafts, sort_keys=False, allow_unicode=True, width=120), encoding="utf-8")
    if not (run_dir / "runs").is_dir():
        out.append(f"\n(no run records under {run_dir}: the drafts' failure counts are empty; run promote where the "
                   "optimizer ran)")
    out += ["", f"Draft rules ({len(drafts)}): {path}", "", "rc3_candidates.py entry (S12.1):", "",
            candidate_entry(exp)]
    return "\n".join(out) + "\n", path
