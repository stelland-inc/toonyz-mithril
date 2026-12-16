"""#1143 follow-up: why does 02 leave out that there is a traitor, when Part 4's own text says it?

    python -m scripts.rc3_key_point_trial plan                 # the calls and an estimated cost; calls no model
    python -m scripts.rc3_key_point_trial run --max-usd 3      # the paid calls; run it again to resume
    python -m scripts.rc3_key_point_trial score                # after scoring.csv is filled in

Part 4 again, without ``earlier_parts``. Each arm changes one thing:

- A: nothing. The five A scripts of ``rc3_earlier_parts_trial``, copied, not paid for again;
- K: the fidelity contract names the traitor as a moment to keep, as a PD could set it on the page. No prompt explains
  ``must_keep_source_refs``, so this tries the feature as it is;
- V: voice-over is allowed;
- L: the target is 90 seconds instead of 60.

Rule, fixed before any script was written: an arm helps when at least 2 more of its 5 scripts than in A pass
``that_is_the_traitor``, and it fails none of the other four items more often than A. The item passes when a viewer who
knows only this script understands that someone on their own side betrayed them: "betrayal", a leak or anger alone fail.

Blinding is weaker here: a voice-over line or a longer script shows its arm.

Inputs, budget, resume and files are those of ``rc3_earlier_parts_trial``; everything is in ``.rc3_eval/key_point/``.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import shutil
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

from scripts import rc3_earlier_parts_trial as base
from scripts._sandbox import BACKEND_ROOT, EVAL_KEY_ENV, prepare

ARMS = ("A", "K", "V", "L")
NEW = ARMS[1:]
OUT = BACKEND_ROOT / ".rc3_eval" / "key_point"
LONG_SEC = 90
TRAITOR = "that_is_the_traitor"
MOMENT = "아군 영역에서 일급 군사 기밀인 이동 경로를 적이 알고 기습했다 → 왕국 고위직 중에 배신자가 있다"
MOMENT_FROM, MOMENT_TO = "이 지역은 아직 남군단의 영역", "위직에 있는 자들 중의 하나"


def keep_contract(paragraphs: list[dict[str, str]]) -> dict[str, Any]:
    """The contract a PD would save: the paragraphs from the territory to the traitor, as one moment."""
    from app.core import rc3_fidelity

    def at(text: str) -> int:
        return next(i for i, p in enumerate(paragraphs) if text in p["text"])

    refs = [p["id"] for p in paragraphs[at(MOMENT_FROM):at(MOMENT_TO) + 1]]
    return rc3_fidelity.clean_contract(
        {"requiredMoments": [{"momentId": "M001", "sourceRefs": refs, "description": MOMENT}]},
        {p["id"] for p in paragraphs},
    )


def arm_inputs(data: dict[str, Any], arm: str) -> Any:
    from app.core import rc3_script_step as step

    inputs = base.script_inputs(data, data["part_index"], None)
    if arm == "K":
        return replace(inputs, fidelity_contract=keep_contract(step.prepare(inputs).paragraphs))
    if arm == "V":
        return replace(inputs, brief={**inputs.brief, "allow_voiceover": True},
                       switches=replace(inputs.switches, voiceover=True))
    if arm == "L":
        return replace(inputs, brief={**inputs.brief, "target_duration_sec": LONG_SEC})
    raise ValueError(f"arm {arm!r} is not run here")


async def one_run(data: dict[str, Any], arm: str, ask: Any) -> dict[str, Any]:
    from app.core import rc3_script_step as step

    inputs = arm_inputs(data, arm)
    prepared = step.prepare(inputs)
    understood = await step.understand(inputs, prepared, ask)
    fields = dict(understood.fields)
    if not understood.blocked:
        fields.update((await step.adapt(inputs, prepared, understood, ask)).fields)
    return {"arm": arm, "brief": prepared.brief, "contract": inputs.fidelity_contract,
            "paragraphs": prepared.paragraphs, **fields}


def copy_baseline(source: Path, out: Path, repeats: int = base.REPEATS) -> None:
    """A's finished runs. Without all of them the trial stops: A is never paid for here."""
    for n in range(1, repeats + 1):
        done, here = source / "raw" / f"A-{n}.json", out / "raw" / f"A-{n}.json"
        if here.exists():
            continue
        if not done.exists():
            raise SystemExit(f"{done} is missing; finish rc3_earlier_parts_trial first")
        here.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(done, here)


async def run_all(data: dict[str, Any], source: Path, out: Path, **kwargs: Any) -> bool:
    copy_baseline(source, out, kwargs.get("repeats", base.REPEATS))
    return await base.run_all(data, out, arms=ARMS, run_one=one_run, **kwargs)


def plan(source: Path, repeats: int = base.REPEATS) -> dict[str, Any]:
    """Planned calls, and a cost from what A's runs cost."""
    costs = [sum(c["costUsd"] for c in base._read(p)["calls"]) for p in sorted((source / "raw").glob("A-*.json"))]
    if not costs:
        raise SystemExit("no A runs; finish rc3_earlier_parts_trial first")
    runs = len(NEW) * repeats
    return {"new_runs": runs, "total_calls": 2 * runs, "estimated_usd": round(runs * sum(costs) / len(costs), 2),
            "high_usd": round(2 * runs * max(costs), 2)}


def decide(sheet: list[dict[str, str]], key: dict[str, str]) -> dict[str, Any]:
    """The rule in the module's docstring. A blocked run has no script, so it does not pass."""
    passed = {arm: 0 for arm in ARMS}
    failed = {arm: dict.fromkeys((i for i in base.ITEMS if i != TRAITOR), 0) for arm in ARMS}
    for arm, marks in base.read_marks(sheet, key):
        passed[arm] += marks[TRAITOR]
        for item in failed[arm]:
            failed[arm][item] += not marks[item]
    helps = {arm: passed[arm] >= passed["A"] + base.MARGIN and all(failed[arm][i] <= failed["A"][i] for i in failed[arm])
             for arm in NEW}
    return {"traitor_passed": passed, "other_items_failed": failed, "helps": helps}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("plan", "run", "score"))
    parser.add_argument("--max-usd", type=float,
                        help="run: no call starts once this much is spent, over all attempts; calls under way still finish")
    parser.add_argument("--source", type=Path, default=base.OUT, help="the earlier-parts trial's folder")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)

    if args.command == "plan":
        print(json.dumps(plan(args.source), indent=1))
        return 0
    if args.command == "score":
        with (args.out / "for_pd" / "scoring.csv").open(encoding="utf-8-sig", newline="") as f:
            result = decide(list(csv.DictReader(f)), base._read(args.out / "key.json"))
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0

    prepare(require_user=False, require_backend=False)
    if args.max_usd is None:
        raise SystemExit("--max-usd is needed: these calls are paid")
    api_key = os.environ.get(EVAL_KEY_ENV, "")
    if not api_key:
        raise SystemExit(f"{EVAL_KEY_ENV} is not set; the trial only calls Gemini on the eval's own key")
    from app.providers.llm import get_llm_provider

    complete = asyncio.run(run_all(base._read(args.source / "input.json"), args.source, args.out,
                                   provider=get_llm_provider("gemini"), api_key=api_key, max_usd=args.max_usd))
    if complete:
        print(f"score the scripts in {args.out / 'for_pd'}; open key.json and counts.json only after scoring")
    return 0 if complete else 1


if __name__ == "__main__":
    sys.exit(main())
