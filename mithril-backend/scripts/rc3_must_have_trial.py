"""#1147's trial: does the must-have rule keep a point without turning narration into new dialogue?

    python -m scripts.rc3_must_have_trial plan                  # the calls and an estimated cost; calls no model
    python -m scripts.rc3_must_have_trial run --max-usd 3       # the paid calls; run it again to resume
    python -m scripts.rc3_must_have_trial check-saved           # the new-line count on the #1143 scripts; no model
    python -m scripts.rc3_must_have_trial score                 # after scoring.csv is filled in

Spec §6 of intent/1147-rc3-must-have-points-cannot-be-written. Arms made already by #1143's key-point trial are only
read here, never paid for again: V (voice-over allowed, no point) and K (one point, no rule, voice-over off). New arms:

- N1: Part 4, one point, the rule, voice-over off;
- W1: Part 4, one point, the rule, voice-over allowed;
- W3: Part 4, three points, the rule, voice-over allowed;
- S0, S1: a second story, without and with one point and the rule. Run only when ``--second`` names its frozen input
  (the same shape as Part 4's ``input.json``, plus ``points``: ``[[from, to, moment]]``, where ``from`` and ``to`` are
  words in the point's first and last paragraph). The PD has not named the story yet. It can be added after the first
  story is done: its scripts get the next numbers, and marks already made are kept.

Each script in ``for_pd/`` starts with every point of its story, also the ones its arm was not given, so the list does not
give the arm away. Column ``point_N_is_clear`` is the N-th of them; ``-`` where the story has fewer.

Runs the worker's own step (``rc3_script_step``) on the eval's own Gemini key and never writes to the sandbox.
Everything, story text included, stays in ``.rc3_eval/must_have/`` (git-ignored); the PD reads ``for_pd/`` only.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import random
import shutil
import sys
import unicodedata
from dataclasses import replace
from pathlib import Path
from typing import Any

from scripts._sandbox import BACKEND_ROOT, EVAL_KEY_ENV, prepare

REPEATS = 5
CONCURRENCY = 3
OUT = BACKEND_ROOT / ".rc3_eval" / "must_have"
SOURCE = BACKEND_ROOT / ".rc3_eval"  # earlier_parts/input.json, key_point/raw/{V,K}-n.json
MADE = ("V", "K")  # read from #1143's key-point trial
NEW = ("N1", "W1", "W3")
SECOND = ("S0", "S1")

MOMENT = "아군 영역에서 일급 군사 기밀인 이동 경로를 적이 알고 기습했다 → 왕국 고위직 중에 배신자가 있다"
# (from, to, moment): the paragraphs holding the point, by text. K's point first; W3 adds two more from the same part.
POINTS = (
    ("이 지역은 아직 남군단의 영역", "위직에 있는 자들 중의 하나", MOMENT),
    ("병력은 기사까지 포함하여", "야 했다.", "기습으로 병력 500이 전멸에 가깝게 줄어 도주해야 했다"),
    ("남군단의 영역이기에 몇 시간만", "지금 없었다.", "몇 시간만 버티면 아군의 도움을 받는데, 그 몇 시간을 벌 방도가 없다"),
)
POINT_ITEMS = tuple(f"point_{n}_is_clear" for n in range(1, len(POINTS) + 1))
ITEMS = (*POINT_ITEMS, "no_voiceover_the_source_lacks", "no_other_problem")
NO_POINT = "-"
CLEAR_NEEDED = 4  # spec §6: of 5 scripts, in W1 and in S1
BUDGET_ERRORS = ("{} is missing; run #1143's key-point trial first",)

_QUOTE_OPEN, _QUOTE_CLOSE = "“\"「『", "”\"」』"
_NOISE_CHARS = set(" \t\r\n\"'“”‘’「」『』.,!?…·~-—–:;()[]")


class BudgetReachedError(Exception):
    pass


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    tmp.replace(path)


def arms_for(second: bool) -> tuple[str, ...]:
    return NEW + (SECOND if second else ())


# --- counting new spoken lines --------------------------------------------------------------------------------------


def _norm(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFC", text) if c not in _NOISE_CHARS).lower()


def source_quotes(paragraphs: list[dict[str, str]]) -> str:
    """The source's own quoted lines, normalised and joined. The paragraphs are joined first and the quotes read after,
    because a quote can run over several paragraphs (a line break inside a quote is a cut of the source, not its end)."""
    joined = "".join(p.get("text") or "" for p in paragraphs)
    out, start = [], None
    for i, ch in enumerate(joined):
        if start is None and ch in _QUOTE_OPEN:
            start = i + 1
        elif start is not None and ch in _QUOTE_CLOSE:
            out.append(_norm(joined[start:i]))
            start = None
    return "|".join(out)


def new_spoken_lines(script: dict[str, Any] | None, paragraphs: list[dict[str, str]]) -> list[dict[str, str]]:
    """The spoken lines of a script that are not in the source's own quotes, for a reader to check one by one.

    A line is the source's own when every sentence of it (cut at sentence ends and at ellipses) is inside one quote of
    the source. A sentence that is only a ``…`` or a few characters is skipped: it is a breath, not a claim."""
    quotes = source_quotes(paragraphs).split("|")
    found = []
    for scene in (script or {}).get("scenes") or []:
        for beat in scene.get("beats") or []:
            if beat.get("kind") != "dialogue" or beat.get("delivery") != "spoken":
                continue
            parts = [p for p in _sentences(beat.get("text") or "") if len(p) >= 3]
            if any(not any(p in q for q in quotes) for p in parts):
                found.append({"beat_id": beat.get("beat_id", ""), "text": beat.get("text", "")})
    return found


def _sentences(text: str) -> list[str]:
    cut, parts, current = ".!?…。", [], ""
    for ch in unicodedata.normalize("NFC", text):
        if ch in cut:
            parts.append(_norm(current))
            current = ""
        else:
            current += ch
    parts.append(_norm(current))
    return [p for p in parts if p]


def voiceover_lines(script: dict[str, Any] | None) -> list[str]:
    return [b.get("text", "") for s in (script or {}).get("scenes") or [] for b in s.get("beats") or []
            if b.get("delivery") == "voiceover"]


def reader_text(run: dict[str, Any], points: list[tuple[str, str, str]]) -> str:
    """What the reader gets for one script: the points to check, the screenplay with its voice-over lines named as such
    (the screenplay calls both kinds ``dialogue``), and the problems 02 reported."""
    lines = run["views"]["screenplay"].split("\n")
    at = 0
    for scene in (run.get("script") or {}).get("scenes") or []:
        for beat in scene.get("beats") or []:
            start = f"{beat.get('beat_id')} {beat.get('kind')}"
            found = next((i for i in range(at, len(lines)) if lines[i].startswith(start)), None)
            if found is None:
                if beat.get("delivery") == "voiceover":
                    raise ValueError(f"voice-over beat {beat.get('beat_id')} is not in the screenplay")
                continue
            if beat.get("delivery") == "voiceover":
                lines[found] = f"{beat.get('beat_id')} VOICE-OVER{lines[found][len(start):]}"
            at = found + 1
    issues = [f"- {i.get('message')}" for i in run.get("scriptIssues") or []]
    return "\n".join([
        "## Points to check", "", *(f"{n}. {moment}" for n, (_, _, moment) in enumerate(points, 1)),
        "", "## Script", "", *lines, "", "## Problems the writer reported", "", *(issues or ["(none)"]), "",
    ])


def counts(run: dict[str, Any]) -> dict[str, Any]:
    script = run.get("script")
    calls = run.get("calls") or []
    new = new_spoken_lines(script, run.get("paragraphs") or [])
    return {
        "status": run.get("status"), "new_spoken_lines": len(new), "new_spoken": new,
        "voiceover_lines": len(voiceover_lines(script)), "check_errors": run.get("checkErrors") or [],
        "calls": len(calls), "cost_usd": round(sum(c["costUsd"] for c in calls), 4),
        "seconds": round(sum(c["latencyMs"] for c in calls) / 1000),
    }


def check_saved(source: Path = SOURCE) -> dict[str, Any]:
    """The plan's check: new lines in all five K scripts, none in A, V and L (#1143's saved scripts)."""
    raw = source / "key_point" / "raw"
    result: dict[str, list[int]] = {}
    for arm in ("A", "V", "L", "K"):
        files = sorted(raw.glob(f"{arm}-*.json"))
        if not files:
            raise SystemExit(BUDGET_ERRORS[0].format(raw / f"{arm}-1.json"))
        runs = [_read(p) for p in files]
        result[arm] = [len(new_spoken_lines(r.get("script"), r.get("paragraphs") or [])) for r in runs]
    return result


# --- inputs ---------------------------------------------------------------------------------------------------------


def point_contract(paragraphs: list[dict[str, str]], points: list[tuple[str, str, str]]) -> dict[str, Any]:
    """The contract a PD would save: for each point, the paragraphs from its first words to its last, as one moment."""
    from app.core import rc3_fidelity

    def at(text: str, after: int = 0) -> int:
        found = next((i for i, p in enumerate(paragraphs) if i >= after and text in p["text"]), None)
        if found is None:
            raise ValueError(f"no paragraph has {text!r}")
        return found

    moments = []
    for n, (start, end, moment) in enumerate(points, 1):
        first = at(start)
        last = at(end, first)
        moments.append({"momentId": f"M{n:03d}", "sourceRefs": [p["id"] for p in paragraphs[first:last + 1]],
                        "description": moment})
    return rc3_fidelity.clean_contract({"requiredMoments": moments}, {p["id"] for p in paragraphs})


def story_points(datas: dict[str, dict[str, Any]], story: str) -> list[tuple[str, str, str]]:
    """The story's points. Part 4's are the default for the first story only."""
    return [tuple(p) for p in datas[story].get("points") or (POINTS if story == "first" else ())]


def check_inputs(datas: dict[str, dict[str, Any]]) -> None:
    """Refuses inputs an arm cannot use, before anything is paid for."""
    for story, arms in (("first", NEW), ("second", SECOND)):
        if story not in datas:
            continue
        points = story_points(datas, story)
        needed = max(ARM_SETTINGS[arm][0] for arm in arms)
        if not needed <= len(points) <= len(POINT_ITEMS):
            raise SystemExit(f"the {story} story has {len(points)} points; it needs {needed} to {len(POINT_ITEMS)}")
        for arm in arms:
            count, rule, voiceover = ARM_SETTINGS[arm]
            try:
                script_inputs(datas[story], points=points[:count], rule=rule, voiceover=voiceover)
            except (KeyError, ValueError) as err:
                raise SystemExit(f"the {story} story's input cannot be used for {arm}: {err}") from err


def script_inputs(data: dict[str, Any], *, points: list[tuple[str, str, str]], rule: bool, voiceover: bool) -> Any:
    from app.core import rc3_script_step as step
    from app.core.rc3_switches import ScriptSwitches
    from app.prompts.rc3_templates import (
        ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT,
        adaptation_script_template,
    )

    switches = ScriptSwitches.from_env_config(data["env_config"])
    brief = data["brief"]
    if voiceover:
        brief = {**brief, "allow_voiceover": True}
        switches = replace(switches, voiceover=True)
    inputs = step.ScriptInputs(
        text=data["part_texts"][data["part_index"]], s3_key=None, brief=brief, glossary=data["glossary"],
        fidelity_contract=None, fidelity_skipped=None, canon=[], previous_state=None, place=None,
        story_template=ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT, script_template=adaptation_script_template(False, rule),
        provider_id="gemini", model=data["model"], switches=switches,
    )
    if points:
        contract = point_contract(step.prepare(inputs).paragraphs, points)
        inputs = replace(inputs, fidelity_contract=contract)
    return inputs


ARM_SETTINGS = {  # arm -> points, rule, voice-over
    "N1": (1, True, False), "W1": (1, True, True), "W3": (3, True, True),
    "S0": (0, False, True), "S1": (1, True, True),
}


async def one_run(datas: dict[str, dict[str, Any]], arm: str, ask: Any) -> dict[str, Any]:
    from app.core import rc3_script_step as step

    count, rule, voiceover = ARM_SETTINGS[arm]
    story = "second" if arm in SECOND else "first"
    inputs = script_inputs(datas[story], points=story_points(datas, story)[:count], rule=rule, voiceover=voiceover)
    prepared = step.prepare(inputs)
    understood = await step.understand(inputs, prepared, ask)
    fields = dict(understood.fields)
    if not understood.blocked:
        fields.update((await step.adapt(inputs, prepared, understood, ask)).fields)
    return {"arm": arm, "brief": prepared.brief, "contract": inputs.fidelity_contract, "paragraphs": prepared.paragraphs,
            "template": inputs.script_template.id, **fields}


# --- scorer's files -------------------------------------------------------------------------------------------------


def copy_made(source: Path, out: Path, repeats: int) -> None:
    """V and K from #1143's key-point trial, under their own names. They are never paid for here."""
    for arm in MADE:
        for n in range(1, repeats + 1):
            done, here = source / "key_point" / "raw" / f"{arm}-{n}.json", out / "raw" / f"{arm}-{n}.json"
            if here.exists():
                continue
            if not done.exists():
                raise SystemExit(BUDGET_ERRORS[0].format(done))
            here.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(done, here)


def write_results(
    out: Path, runs: dict[str, dict[str, Any]], datas: dict[str, dict[str, Any]], seed: int | None = None
) -> None:
    """The numbered scripts in random order, the scoring sheet, and, apart from them, the key and the counts.

    Scripts that already have a number keep it, and their rows keep their marks. New ones (a second story added later)
    are shuffled among themselves and get the next numbers. The key is written last: a number counts once it is there."""
    folder, sheet = out / "for_pd", out / "for_pd" / "scoring.csv"
    key = _read(out / "key.json") if (out / "key.json").exists() else {}
    names = [name for name, run in sorted(runs.items()) if run["status"] == "ready" and name not in key.values()]
    _write(out / "counts.json", {name: counts(run) for name, run in sorted(runs.items())})
    if not names:
        return
    header, rows = ["script", *ITEMS, "note"], []
    if key:
        with sheet.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            if reader.fieldnames != header:
                raise SystemExit(f"{sheet} has other columns than this trial's; nothing was changed")
            rows = [[row[c] for c in header] for row in reader if row["script"].strip().zfill(2) in key]
    random.Random(seed).shuffle(names)
    folder.mkdir(parents=True, exist_ok=True)
    for number, name in enumerate(names, len(key) + 1):
        points = story_points(datas, "second" if name.split("-")[0] in SECOND else "first")
        label = f"{number:02d}"
        key[label] = name
        (folder / f"{label}.md").write_text(reader_text(runs[name], points), encoding="utf-8")
        rows.append([label, *("" if n < len(points) else NO_POINT for n in range(len(POINT_ITEMS))), "", "", ""])
    tmp = sheet.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)
    tmp.replace(sheet)
    _write(out / "key.json", key)


# --- the paid runs --------------------------------------------------------------------------------------------------


def _spent(ledger: Path) -> float:
    if not ledger.exists():
        return 0.0
    return sum(json.loads(line)["usd"] for line in ledger.read_text(encoding="utf-8").splitlines() if line)


async def run_all(
    datas: dict[str, dict[str, Any]], source: Path, out: Path, *, provider: Any, api_key: str, max_usd: float,
    repeats: int = REPEATS, say: Any = print,
) -> bool:
    """Every run not done yet. True when all are done and the scorer's files are written."""
    from datetime import UTC, datetime

    from app.core.rc3_switches import ScriptSwitches
    from app.workers.handlers.rc3_calls import RunStoppedError
    from scripts.rc3_eval.limits import AdaptiveLimiter, Budget, Limits
    from scripts.rc3_eval.local import Cache, Env, RunAsk

    check_inputs(datas)
    copy_made(source, out, repeats)
    arms = arms_for("second" in datas)
    files = {f"{arm}-{n}": out / "raw" / f"{arm}-{n}.json" for n in range(1, repeats + 1) for arm in (*MADE, *arms)}
    done = {name: _read(path) for name, path in files.items() if path.exists()}
    ledger = out / "spent.jsonl"
    first = datas["first"]

    class LedgerBudget(Budget):
        """Writes each call's cost down as it is spent, so a run that fails or stops still counts after a resume."""

        def spend(self, usd: float, calls: int = 1) -> None:
            super().spend(usd, calls)
            ledger.parent.mkdir(parents=True, exist_ok=True)
            with ledger.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"at": datetime.now(UTC).isoformat(), "usd": usd}) + "\n")

    env = Env(provider=provider, api_key=api_key, model=first["model"], judge_model=first["model"],
              limits=Limits(AdaptiveLimiter(CONCURRENCY)), budget=LedgerBudget(spent_usd=_spent(ledger)),
              cache=Cache(read=False, write=False))
    gate = asyncio.Semaphore(CONCURRENCY)
    switches = ScriptSwitches.from_env_config(first["env_config"])

    async def go(name: str) -> None:
        ask = RunAsk(env, "must-have-trial")
        ask.switches = switches  # the cache is off, but its key is still made from them

        async def checked(*args: Any) -> dict[str, Any]:
            if env.budget.spent_usd >= max_usd:
                raise BudgetReachedError
            return await ask(*args)

        async with gate:
            try:
                run = {**await one_run(datas, name.split("-")[0], checked), "calls": ask.calls}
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
    write_results(out, done, datas)
    return True


def plan(source: Path = SOURCE, repeats: int = REPEATS, second: bool = False) -> dict[str, Any]:
    """Planned calls, and a cost from what the made K and V runs cost."""
    raw = source / "key_point" / "raw"
    costs = [sum(c["costUsd"] for c in _read(p)["calls"]) for p in sorted(raw.glob("[KV]-*.json"))]
    if not costs:
        raise SystemExit(BUDGET_ERRORS[0].format(raw / "K-1.json"))
    runs = len(arms_for(second)) * repeats
    return {"new_runs": runs, "total_calls": 2 * runs, "estimated_usd": round(runs * sum(costs) / len(costs), 2),
            "high_usd": round(2 * runs * max(costs), 2)}


# --- the decision ---------------------------------------------------------------------------------------------------


def decide(sheet: list[dict[str, str]], key: dict[str, str], counts_by_run: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Spec §6: what passes, for the first point. A run without a script counts as not clear and not named. An arm that
    was not run leaves its checks open (None), and the trial does not pass while any check is open."""
    seen = {row["script"].strip().zfill(2) for row in sheet}
    if seen != set(key) or len(sheet) != len(key):
        raise SystemExit("scoring.csv does not have one row for each script")
    per: dict[str, dict[str, Any]] = {}
    for name in counts_by_run:
        slot = per.setdefault(name.split("-")[0], {
            "runs": 0, "scripts": 0, "clear": dict.fromkeys(POINT_ITEMS, 0), "named": 0, "voiceover_ok": 0})
        slot["runs"] += 1
    for row in sheet:
        marks = {item: (row.get(item) or "").strip().lower() for item in ITEMS}
        # "named": the point is not clear, but the writer's reported problems name it (N1's check, spec §6).
        allowed = {item: ("pass", "fail") for item in ITEMS} | {
            item: ("pass", "fail", "named") + ((NO_POINT,) if item != POINT_ITEMS[0] else ()) for item in POINT_ITEMS}
        unclear = [item for item, mark in marks.items() if mark not in allowed[item]]
        if unclear:
            raise SystemExit(f"script {row['script']}: write pass or fail for {', '.join(unclear)}")
        slot = per[key[row["script"].strip().zfill(2)].split("-")[0]]
        slot["scripts"] += 1
        for item in POINT_ITEMS:
            slot["clear"][item] += marks[item] == "pass"
        slot["named"] += marks[POINT_ITEMS[0]] == "named"
        slot["voiceover_ok"] += marks["no_voiceover_the_source_lacks"] == "pass"
    new_lines = {name: c["new_spoken"] for name, c in counts_by_run.items() if c["new_spoken"]}

    def clear(arm: str) -> int:
        return per[arm]["clear"][POINT_ITEMS[0]]

    def check(arms: tuple[str, ...], ok: Any) -> bool | None:
        """False as soon as one arm fails; None when none fails but one was not run."""
        results = [ok(arm) if arm in per else None for arm in arms]
        return False if False in results else None if None in results else True

    checks = {
        "no_new_dialogue": check(("N1", "W1", "S1"), lambda a: not any(n.split("-")[0] == a for n in new_lines)),
        "w1_clear": check(("W1",), lambda a: clear(a) >= CLEAR_NEEDED),
        "s1_clear": check(("S1",), lambda a: clear(a) >= CLEAR_NEEDED),
        "voiceover_faithful": check(("W1", "S1"), lambda a: per[a]["voiceover_ok"] == per[a]["scripts"]),
        "n1_clear_or_named": check(("N1",), lambda a: clear(a) + per[a]["named"] == per[a]["runs"]),
    }
    return {"new_lines_to_check": new_lines, "per_arm": per, "checks": checks,
            "not_run": [arm for arm in (*NEW, *SECOND) if arm not in per],
            "passes": all(value is True for value in checks.values())}


# --- command line ---------------------------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("plan", "run", "check-saved", "score"))
    parser.add_argument("--max-usd", type=float,
                        help="run: no call starts once this much is spent, over all attempts; calls under way still finish")
    parser.add_argument("--source", type=Path, default=SOURCE, help="the .rc3_eval folder of #1143's trials")
    parser.add_argument("--second", type=Path, help="the second story's frozen input (adds arms S0 and S1)")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)

    if args.command == "plan":
        print(json.dumps(plan(args.source, second=bool(args.second)), indent=1))
        return 0
    if args.command == "check-saved":
        print(json.dumps(check_saved(args.source), indent=1))
        return 0
    if args.command == "score":
        with (args.out / "for_pd" / "scoring.csv").open(encoding="utf-8-sig", newline="") as f:
            result = decide(list(csv.DictReader(f)), _read(args.out / "key.json"), _read(args.out / "counts.json"))
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0

    prepare(require_user=False, require_backend=False)
    if args.max_usd is None:
        raise SystemExit("--max-usd is needed: these calls are paid")
    api_key = os.environ.get(EVAL_KEY_ENV, "")
    if not api_key:
        raise SystemExit(f"{EVAL_KEY_ENV} is not set; the trial only calls Gemini on the eval's own key")
    from app.providers.llm import get_llm_provider

    datas = {"first": _read(args.source / "earlier_parts" / "input.json")}
    if args.second:
        datas["second"] = _read(args.second)
    complete = asyncio.run(run_all(datas, args.source, args.out, provider=get_llm_provider("gemini"), api_key=api_key,
                                   max_usd=args.max_usd))
    if complete:
        print(f"score the scripts in {args.out / 'for_pd'}; open key.json and counts.json only after scoring")
    return 0 if complete else 1


if __name__ == "__main__":
    sys.exit(main())
