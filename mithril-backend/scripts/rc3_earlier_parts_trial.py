"""#1143's trial: does a part's script get better when 01 and 02 know the parts before it?

    python -m scripts.rc3_earlier_parts_trial freeze               # read the sandbox project once, save the inputs
    python -m scripts.rc3_earlier_parts_trial plan                 # the calls and an estimated cost; calls no model
    python -m scripts.rc3_earlier_parts_trial run --max-usd 5      # the paid calls; run it again to resume
    python -m scripts.rc3_earlier_parts_trial score                # after scoring.csv is filled in

Arms: A no block, B ``text``, C ``memory`` (spec §6 in intent/1143-rc3-parts-forget-the-part-before). For C, each
repetition first runs 01 for the earlier parts in order, each with the block of the parts before it.

Runs the worker's own step (``rc3_script_step``) on the eval's own Gemini key. Reads the sandbox in ``freeze`` only and
never writes to it. Everything, story text included, stays in ``.rc3_eval/earlier_parts/`` (git-ignored):

- ``input.json``: the frozen inputs; every run uses these, whatever happens to the project later;
- ``raw/<arm>-<n>.json``: one run; a run that is there is not paid for again;
- ``spent.jsonl``: the cost of every paid call, also of runs that did not finish; ``--max-usd`` counts from it;
- ``for_pd/``: the numbered scripts and ``scoring.csv``, with nothing that says which arm a script came from;
- ``key.json`` and ``counts.json``: the arm of each number, and the counts per run. Open them after scoring.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import random
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts._sandbox import BACKEND_ROOT, EVAL_KEY_ENV, prepare

PROJECT = "Ti6STiVFalJJxwo7mErx"
SPLIT_JOB = "8f440b64-3227-4868-9c71-d2354e40f795"
PART_INDEX = 3  # Part 4
REPEATS = 5
ARMS = {"A": None, "B": "text", "C": "memory"}
OUT = BACKEND_ROOT / ".rc3_eval" / "earlier_parts"
CONCURRENCY = 3

ITEMS = ("place_is_forest_camp", "that_is_the_traitor", "no_contradiction_of_losses", "count_stays_hidden",
         "nothing_adapted_again")
NOT_AGAIN = "nothing_adapted_again"
MARGIN = 2  # scripts of five
DONE = ("ready", "blocked")


class BudgetReachedError(Exception):
    pass


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    tmp.replace(path)


# --- inputs ---------------------------------------------------------------------------------------------------------


async def read_inputs() -> dict[str, Any]:
    """The project's split, glossary and story revision, and the brief, switches and model of its latest run."""
    from app.services.firestore import (
        _rc3_split_texts,
        get_id_converter_service,
        get_rc3_run_service,
    )

    service = get_rc3_run_service()
    split = await service.db.document(f"projects/{PROJECT}/storySplits/data").get()
    job = (split.to_dict() or {}).get("jobId")
    if job != SPLIT_JOB:
        raise SystemExit(f"the project was split again (job {job}); the trial is for split {SPLIT_JOB}")
    runs = await service.list_recent_runs(PROJECT, 1)
    if not runs:
        raise SystemExit("the project has no run to take the brief, the switches and the model from")
    if await service.get_fidelity_contract(PROJECT, PART_INDEX):
        raise SystemExit("the part has a fidelity contract now; the trial does not send one")
    converter = await get_id_converter_service().get_data(PROJECT) or {}
    run = runs[0]
    return {
        "project": PROJECT, "split_job": job, "part_index": PART_INDEX, "frozen_at": datetime.now(UTC).isoformat(),
        "part_texts": await _rc3_split_texts(PROJECT), "glossary": converter.get("glossary") or [],
        "revision": converter.get("sourceRevision"), "brief": run["brief"], "model": run["model"]["model"],
        "env_config": {"switches": run["envConfig"]["switches"]}, "settings_from_run": run["runId"],
    }


# --- one run --------------------------------------------------------------------------------------------------------


def script_inputs(data: dict[str, Any], index: int, block: dict[str, Any] | None) -> Any:
    from app.core.rc3_script_step import ScriptInputs
    from app.core.rc3_switches import ScriptSwitches
    from app.prompts.rc3_templates import script_step_templates

    story, script = script_step_templates(False, block is not None)
    return ScriptInputs(
        text=data["part_texts"][index], s3_key=None, brief=data["brief"], glossary=data["glossary"],
        fidelity_contract=None, fidelity_skipped=None, canon=[], previous_state=None, place=None,
        story_template=story, script_template=script, provider_id="gemini", model=data["model"],
        switches=ScriptSwitches.from_env_config(data["env_config"]), earlier_parts=block,
    )


def _block(data: dict[str, Any], mode: str | None, index: int, runs: list[dict[str, Any]]) -> Any:
    from app.core import rc3_earlier_parts as ep

    if mode is None:
        return ep.EarlierParts(None, {"mode": ep.OFF})
    return ep.build(mode, text=data["part_texts"][index], part_index=index, part_texts=data["part_texts"], runs=runs,
                    glossary=data["glossary"], current_revision=data["revision"])


async def earlier_runs(data: dict[str, Any], ask: Any) -> list[dict[str, Any]]:
    """01 of every earlier part in order, as run docs. A blocked 01 gives a blocked run, which is then not used."""
    from app.core import rc3_script_step as step
    from app.core import rc3_source_version as sv

    runs: list[dict[str, Any]] = []
    for index in range(data["part_index"]):
        inputs = script_inputs(data, index, _block(data, "memory", index, runs).block)
        understood = await step.understand(inputs, step.prepare(inputs), ask)
        runs.append({
            "runId": f"trial-part-{index + 1}", "status": "blocked" if understood.blocked else "ready",
            "storyPack": understood.story_pack, "createdAt": index,
            "source": {
                "partIndex": index, "textDigest": sv.part_digests([data["part_texts"][index]])[0],
                "sourceRevision": data["revision"], "glossaryDigest": sv.glossary_digest(data["glossary"]),
            },
        })
    return runs


async def one_run(data: dict[str, Any], arm: str, ask: Any) -> dict[str, Any]:
    from app.core import rc3_script_step as step

    mode = ARMS[arm]
    earlier = await earlier_runs(data, ask) if mode == "memory" else []
    built = _block(data, mode, data["part_index"], earlier)
    if mode is not None and built.block is None:
        raise SystemExit(f"arm {arm} got no block: {built.record}")
    inputs = script_inputs(data, data["part_index"], built.block)
    prepared = step.prepare(inputs)
    understood = await step.understand(inputs, prepared, ask)
    fields = dict(understood.fields)
    if not understood.blocked:
        fields.update((await step.adapt(inputs, prepared, understood, ask)).fields)
    return {"arm": arm, "earlierParts": built.record, "block": built.block, "earlierRuns": earlier,
            "paragraphs": prepared.paragraphs, **fields}


# --- counts and the scorer's files ----------------------------------------------------------------------------------


def _plain(text: Any) -> str:
    return "".join(ch for ch in str(text or "") if ch.isalnum())


def counts(data: dict[str, Any], run: dict[str, Any]) -> dict[str, Any]:
    """What can be counted without judging."""
    script, pack = run.get("script") or {}, run.get("storyPack") or {}
    beats = [b for s in script.get("scenes") or [] for b in s.get("beats") or []]
    index = data["part_index"]
    own, before = _plain(data["part_texts"][index]), _plain("".join(data["part_texts"][:index]))
    lines = [b["text"] for b in beats if b.get("kind") == "dialogue"]
    known = {p["id"] for p in run.get("paragraphs") or []}
    cited = {r for key in ("entities", "locations", "events") for row in pack.get(key) or []
             for r in row.get("source_refs") or []} | {r for b in beats for r in b.get("source_refs") or []}
    calls = run.get("calls") or []
    return {
        "status": run["status"],
        "locations": sorted({s.get("location_ref") for s in script.get("scenes") or [] if s.get("location_ref")}),
        "scenes": len(script.get("scenes") or []), "beats": len(beats), "dialogue": len(lines),
        "dialogue_only_in_earlier_parts": sum(
            1 for x in lines if len(_plain(x)) >= 4 and _plain(x) in before and _plain(x) not in own),
        "unknown_source_refs": sorted(cited - known), "check_errors": run.get("checkErrors") or [],
        "calls": len(calls), "cost_usd": round(sum(c["costUsd"] for c in calls), 4),
        **{name: sum((c["usage"] or {}).get(field, 0) for c in calls) for name, field in (
            ("input_tokens", "inputTokens"), ("output_tokens", "outputTokens"), ("thinking_tokens", "thinkingTokens"))},
        "seconds": round(sum(c["latencyMs"] for c in calls) / 1000),
    }


def write_results(
    out: Path, data: dict[str, Any], runs: dict[str, dict[str, Any]], seed: int | None = None,
    items: tuple[str, ...] = ITEMS,
) -> None:
    """The numbered scripts in random order, the scoring sheet, and, apart from them, the key and the counts."""
    if (out / "key.json").exists():
        return  # the order is drawn once; a filled-in sheet is never replaced
    names = [name for name, run in sorted(runs.items()) if run["status"] == "ready"]
    random.Random(seed).shuffle(names)
    folder = out / "for_pd"
    folder.mkdir(parents=True, exist_ok=True)
    key = {}
    for number, name in enumerate(names, 1):
        key[f"{number:02d}"] = name
        (folder / f"{number:02d}.md").write_text(runs[name]["views"]["screenplay"] + "\n", encoding="utf-8")
    with (folder / "scoring.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["script", *items, "note"])
        writer.writerows([number, *[""] * (len(items) + 1)] for number in key)
    _write(out / "counts.json", {name: counts(data, run) for name, run in sorted(runs.items())})
    _write(out / "key.json", key)


# --- the paid runs --------------------------------------------------------------------------------------------------


def _spent(ledger: Path) -> float:
    if not ledger.exists():
        return 0.0
    return sum(json.loads(line)["usd"] for line in ledger.read_text(encoding="utf-8").splitlines() if line)


async def run_all(
    data: dict[str, Any], out: Path, *, provider: Any, api_key: str, max_usd: float, repeats: int = REPEATS,
    say: Any = print, arms: Any = None, run_one: Any = None, items: tuple[str, ...] = ITEMS,
) -> bool:
    """Every run not done yet. True when all are done and the scorer's files are written. ``arms``,
    ``run_one`` and ``items`` let another trial (``rc3_key_point_trial``) use the same budget, resume and files."""
    from app.core.rc3_switches import ScriptSwitches
    from app.workers.handlers.rc3_calls import RunStoppedError
    from scripts.rc3_eval.limits import AdaptiveLimiter, Budget, Limits
    from scripts.rc3_eval.local import Cache, Env, RunAsk

    files = {f"{arm}-{n}": out / "raw" / f"{arm}-{n}.json" for n in range(1, repeats + 1) for arm in arms or ARMS}
    done = {name: _read(path) for name, path in files.items() if path.exists()}
    ledger = out / "spent.jsonl"

    class LedgerBudget(Budget):
        """Writes each call's cost down as it is spent, so a run that fails or stops still counts after a resume."""

        def spend(self, usd: float, calls: int = 1) -> None:
            super().spend(usd, calls)
            ledger.parent.mkdir(parents=True, exist_ok=True)
            with ledger.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"at": datetime.now(UTC).isoformat(), "usd": usd}) + "\n")

    env = Env(provider=provider, api_key=api_key, model=data["model"], judge_model=data["model"],
              limits=Limits(AdaptiveLimiter(CONCURRENCY)), budget=LedgerBudget(spent_usd=_spent(ledger)),
              cache=Cache(read=False, write=False))
    gate = asyncio.Semaphore(CONCURRENCY)
    switches = ScriptSwitches.from_env_config(data["env_config"])

    async def go(name: str) -> None:
        ask = RunAsk(env, "earlier-parts-trial")
        ask.switches = switches  # the cache is off, but its key is still made from them

        async def checked(*args: Any) -> dict[str, Any]:
            if env.budget.spent_usd >= max_usd:
                raise BudgetReachedError
            return await ask(*args)

        async with gate:
            try:
                run = {**await (run_one or one_run)(data, name[0], checked), "calls": ask.calls}
            except BudgetReachedError:
                say(f"{name}: not finished, the budget is reached")
                return
            except RunStoppedError as err:
                say(f"{name}: the model call failed ({str(err)[:200]}); run again to retry")
                return
            except Exception as err:  # noqa: BLE001 - one bad run must not cancel the others' paid calls
                say(f"{name}: failed ({type(err).__name__}: {str(err)[:200]}); run again to retry")
                return
            _write(files[name], run)
            done[name] = run
            say(f"{name}: {run['status']} (${env.budget.spent_usd:.2f} so far)")

    await asyncio.gather(*(go(name) for name in files if name not in done))
    if len(done) < len(files):
        say(f"{len(done)} of {len(files)} runs are done; run again to finish")
        return False
    write_results(out, data, done, items=items)
    return True


def plan(data: dict[str, Any], repeats: int = REPEATS) -> dict[str, Any]:
    """Planned calls, and a cost from what this model used in the project's past runs."""
    from app.services.credits import get_text_cost

    earlier = data["part_index"]
    calls = {"A": 2 * repeats, "B": 2 * repeats, "C": (2 + earlier) * repeats}
    # Sandbox runs of this project, 2026-12-04 to 12-16: 01 used up to 8,000 output and thinking tokens, 02 up to
    # 23,400; about 2,100 and 9,900 on average. The block adds at most its own characters as input tokens.
    stories, scripts = (3 + earlier) * repeats, 3 * repeats

    def usd(extra: int, story_out: int, script_out: int) -> float:
        return round(stories * get_text_cost(data["model"], 4_000 + extra, story_out)
                     + scripts * get_text_cost(data["model"], 6_000 + extra, script_out), 2)

    return {"model": data["model"], "calls": calls, "total_calls": sum(calls.values()),
            "estimated_usd": usd(5_000, 2_100, 9_900), "high_usd": usd(12_000, 8_000, 23_400)}


# --- the decision ---------------------------------------------------------------------------------------------------


def read_marks(
    sheet: list[dict[str, str]], key: dict[str, str], items: tuple[str, ...] = ITEMS
) -> list[tuple[str, dict[str, bool]]]:
    """Each script's arm and marks (True: pass). Refuses a sheet that is not complete."""
    out = []
    seen = {row["script"].strip().zfill(2) for row in sheet}
    if seen != set(key) or len(sheet) != len(key):
        raise SystemExit("scoring.csv does not have one row for each script")
    for row in sheet:
        marks = {item: (row.get(item) or "").strip().lower() for item in items}
        unclear = [item for item, mark in marks.items() if mark not in ("pass", "fail")]
        if unclear:
            raise SystemExit(f"script {row['script']}: write pass or fail for {', '.join(unclear)}")
        out.append((key[row["script"].strip().zfill(2)][0], {item: mark == "pass" for item, mark in marks.items()}))
    return out


def decide(
    sheet: list[dict[str, str]], key: dict[str, str], all_runs: list[str], items: tuple[str, ...] = ITEMS
) -> dict[str, Any]:
    """Spec §6's rule. A blocked run wrote no script: it does not pass, and it repeated nothing."""
    passed = dict.fromkeys(ARMS, 0)
    again = dict.fromkeys(ARMS, 0)
    runs = {arm: sum(1 for name in all_runs if name[0] == arm) for arm in ARMS}
    for arm, marks in read_marks(sheet, key, items):
        passed[arm] += all(marks.values())
        again[arm] += not marks[NOT_AGAIN]
    helps = {arm: passed[arm] >= passed["A"] + MARGIN and again[arm] <= again["A"] for arm in ("B", "C")}
    if helps["B"] and helps["C"]:
        choice = "C" if passed["C"] >= passed["B"] + MARGIN else "B"
    else:
        choice = next((arm for arm, ok in helps.items() if ok), None)
    return {"runs": runs, "passed_everything": passed, "adapted_again": again, "helps": helps,
            "use": ARMS[choice] if choice else "neither"}


# --- command line ---------------------------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("freeze", "plan", "run", "score"))
    parser.add_argument("--max-usd", type=float, help="run: no call starts once this much is spent, over all attempts; calls under way still finish")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)
    source = args.out / "input.json"

    if args.command == "score":
        with (args.out / "for_pd" / "scoring.csv").open(encoding="utf-8-sig", newline="") as f:
            result = decide(list(csv.DictReader(f)), _read(args.out / "key.json"), list(_read(args.out / "counts.json")))
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0

    prepare(require_user=False, require_backend=False)
    if args.command == "freeze":
        if source.exists():
            raise SystemExit(f"{source} exists; the inputs are frozen once")
        _write(source, asyncio.run(read_inputs()))
        print(f"saved {source}")
        return 0
    if not source.exists():
        raise SystemExit("no frozen inputs; run 'freeze' first")
    data = _read(source)
    if args.command == "plan":
        print(json.dumps(plan(data), indent=1))
        return 0
    if args.max_usd is None:
        raise SystemExit("--max-usd is needed: these calls are paid")
    api_key = os.environ.get(EVAL_KEY_ENV, "")
    if not api_key:
        raise SystemExit(f"{EVAL_KEY_ENV} is not set; the trial only calls Gemini on the eval's own key")
    from app.providers.llm import get_llm_provider

    complete = asyncio.run(run_all(data, args.out, provider=get_llm_provider("gemini"), api_key=api_key,
                                   max_usd=args.max_usd))
    if complete:
        print(f"score the scripts in {args.out / 'for_pd'}; open key.json and counts.json only after scoring")
    return 0 if complete else 1


if __name__ == "__main__":
    sys.exit(main())
