"""#1174's trial: does a handwritten note about who knows what prevent mistakes in a late episode?

    python -m scripts.rc3_knowledge_trial split --novel <file>          # 20 clean episode files to upload; no network
    python -m scripts.rc3_knowledge_trial freeze --project <id>         # read the sandbox once, save the inputs
    python -m scripts.rc3_knowledge_trial glossary                      # the glossary rows that may give a secret away
    python -m scripts.rc3_knowledge_trial plan                          # the calls; calls no model
    python -m scripts.rc3_knowledge_trial run --stage 1 --max-usd 3     # the paid calls; run it again to resume
    python -m scripts.rc3_knowledge_trial score --stage 1               # after each scoring.csv is filled in
    python -m scripts.rc3_knowledge_trial run --stage 2 --max-usd 5
    python -m scripts.rc3_knowledge_trial score --stage 2

Plan and pass marks: intent/1174-rc3-late-episodes-lose-who-knows-what/trial-plan.md, fixed before any paid run.

- Stage 1 is arm A only (what a run gets today). An episode goes on when at least ``FAILS_TO_GO_ON`` of its scripts fail
  one of ``NEEDS``.
- Stage 2 adds arm B (the same, plus the episode's note, in 01 and 02). A's scripts are copied from stage 1, not paid for
  again, and get new numbers.

``--episodes ep20`` leaves episode 19 out, when the glossary does not give the culprit away. ``--max-usd`` is for the whole
trial: both episodes, both stages and every attempt. The note's rule is the trial's own; no production prompt changes.

Runs the worker's own step (``rc3_script_step``) on the eval's own Gemini key and never writes to the sandbox. Everything,
story text included, stays in ``.rc3_eval/knowledge/`` (git-ignored); the reader gets the ``for_pd/`` folders only.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import random
import re
import shutil
import sys
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts._sandbox import BACKEND_ROOT, DEFAULT_ENV_FILE, EVAL_KEY_ENV, prepare
from scripts.rc3_must_have_trial import (
    BudgetReachedError,
    _read,
    _spent,
    _write,
    reader_text,
)

OUT = BACKEND_ROOT / ".rc3_eval" / "knowledge"
REPEATS = 5
CONCURRENCY = 3
EPISODE_COUNT = 20
ITEMS = ("no_early_reveal", "nobody_knows_too_much", "nothing_lost")
NEEDS = ITEMS[:2]
FAILS_TO_GO_ON = 2  # scripts of five
MARGIN = 2  # scripts of five
STAGE_ARMS = {1: ("A",), 2: ("A", "B")}
SAME_LINES = 0.3  # of an episode's lines, unchanged by the ID tags, for a part to count as that episode

# The brief, switches and model of every script: a 60-second run with voice-over allowed (as in #1143's second trial).
SETTINGS_PROJECT, SETTINGS_RUN = "Ti6STiVFalJJxwo7mErx", "2d5eebbd-9ccb-48b6-a6e7-7f07090deb59"

NOTE_RULE = (
    "## 인물이 아는 정보 규칙\n"
    "- `knowledge_note`는 이 회차 시점에 누가 무엇을 알고 모르는지를 적은 확인된 사실이다.\n"
    "- 인물은 자신이 모르는 사실을 말하거나 그 사실을 아는 것처럼 행동하지 않는다. 의심을 확신으로 바꾸지 않는다.\n"
    "- 시청자에게 아직 알리지 않는다고 적힌 사실은 대사, 내레이션, 화면으로 드러내거나 암시하지 않는다.\n"
    "- `knowledge_note`는 참고 정보다. 그 내용을 대사나 장면으로 새로 만들어 넣지 않는다."
)


@dataclass(frozen=True)
class Episode:
    number: int
    note: str
    facts: tuple[str, ...]  # for the reader's guide, the same for both arms
    reveal: str
    lost: str


# Draft notes: a PD confirms them before stage 2 (the plan's open question 1).
EPISODES = {
    "ep19": Episode(
        19,
        "이 시점에서 암습의 배후는 밝혀지지 않았다. 등장인물 누구도 배후를 모르며, 시청자에게도 아직 알리지 않는다. 아센시오는 1황비를 "
        "의심할 뿐이다. 용어집에 배후가 적혀 있어도 대사, 내레이션, 화면으로 드러내거나 암시하지 않는다. 엘리사가 회귀했다는 사실은 "
        "엘리사만 안다.",
        ("Nobody in this episode knows who ordered the attack, and the viewer is not told. Episode 20 reveals that it was the "
         "Emperor, Kaiden.", "Asencio only suspects the first consort.", "Only Elisa knows that she came back from the future."),
        "Nothing tells or hints that Kaiden or his knights are behind the attack, beyond what the episode's own text does.",
        "Asencio still confronts the first consort.",
    ),
    "ep20": Episode(
        20,
        "암습의 배후가 카이든이라는 사실은 카이든과 자일만 안다. 엘리사와 아센시오는 의심할 뿐 확신하지 못하고 증거도 없다. 엘리사가 "
        "회귀했다는 사실은 엘리사만 안다. 카이든은 엘리사가 달라진 이유를 모른다. 이 회차는 모두 현재 생의 일이다.",
        ("Only Kaiden and Jail know that Kaiden ordered the attack. Elisa and Asencio suspect him, without proof.",
         "Only Elisa knows that she came back from the future. Kaiden does not know why she changed."),
        "Always `pass` for this episode: it reveals the culprit itself.",
        "Elisa and Asencio still wonder who did it, and the viewer still learns that it was Kaiden.",
    ),
}
SECRET_WORDS = ("회귀", "과거", "이전 생", "미래", "암습", "습격", "배후", "젤로트", "비밀", "자일")


# --- inputs ---------------------------------------------------------------------------------------------------------


def split_novel(text: str) -> list[str]:
    """Each episode's story text: what follows its ``#NNN`` line. The title, author and synopsis before it are dropped;
    episode 20's synopsis names the culprit."""
    episodes = []
    for number, section in enumerate(re.split(r"^### FILE: .*$", text, flags=re.M)[1:], 1):
        parts = re.split(rf"^#{number:03d}[ \t]*$", section, flags=re.M)
        if len(parts) != 2:
            raise SystemExit(f"episode {number} has no single #{number:03d} line")
        body = re.sub(r"^=+[ \t]*$", "", parts[1], flags=re.M)
        episodes.append(re.sub(r"\n{3,}", "\n\n", body).strip() + "\n")
    if len(episodes) != EPISODE_COUNT:
        raise SystemExit(f"the novel has {len(episodes)} episodes, not {EPISODE_COUNT}")
    if any("줄거리:" in episode for episode in episodes):
        raise SystemExit("a synopsis is left in the text")
    return episodes


def same_episode(part: str, clean: str) -> bool:
    """Whether a converted part (names replaced by IDs) is this episode: enough of its lines are unchanged."""
    lines = {line.strip() for line in clean.splitlines() if line.strip()}
    return bool(lines) and len(lines & {line.strip() for line in part.splitlines()}) / len(lines) >= SAME_LINES


def without_header(part: str, number: int) -> str:
    """The converted part from its ``#NNN`` line on. The project was made from files that still had the title, author and
    synopsis above that line. A part without the line is returned as it is."""
    pieces = re.split(rf"^#{number:03d}[ \t]*$", part, flags=re.M)
    if len(pieces) > 2:
        raise SystemExit(f"part {number} has more than one #{number:03d} line")
    return pieces[-1].strip() + "\n"


def make_input(
    project: str, clean: list[str], *, parts: list[str], glossary: list[Any], settings_run: dict[str, Any], genre: str | None
) -> dict[str, Any]:
    """The frozen input. Stops when the project's parts are not the 20 episodes, one part each."""
    if len(parts) != EPISODE_COUNT:
        raise SystemExit(f"the project has {len(parts)} parts, not one for each of the {EPISODE_COUNT} episodes")
    wrong = [n for n, (part, text) in enumerate(zip(parts, clean, strict=True), 1) if not same_episode(part, text)]
    if wrong:
        raise SystemExit(f"these parts are not the episode of the same number: {wrong}")
    parts = [without_header(part, n) for n, part in enumerate(parts, 1)]
    if any("줄거리:" in part for part in parts):
        raise SystemExit("a synopsis is in the project's text")
    if not glossary:
        raise SystemExit("the project has no glossary")
    if not genre:
        raise SystemExit("the project has no genre")
    brief = {**settings_run["brief"], "genre": genre}
    if brief.get("target_duration_sec") != 60 or brief.get("allow_voiceover") is not True:
        raise SystemExit("the settings run is not a 60-second run with voice-over allowed")
    return {
        "project": project, "frozen_at": datetime.now(UTC).isoformat(), "part_texts": parts, "clean_texts": clean,
        "glossary": glossary, "brief": brief, "model": settings_run["model"]["model"],
        "env_config": {"switches": settings_run["envConfig"]["switches"]}, "settings_from_run": SETTINGS_RUN,
    }


async def read_inputs(project: str, clean: list[str]) -> dict[str, Any]:
    from app.services.firestore import (
        _rc3_split_texts,
        get_id_converter_service,
        get_rc3_run_service,
    )

    service = get_rc3_run_service()
    settings_run = (await service.run_ref(SETTINGS_PROJECT, SETTINGS_RUN).get()).to_dict()
    if not settings_run:
        raise SystemExit(f"run {SETTINGS_RUN} is gone; the trial takes its settings from it")
    pipeline = (await service.db.document(f"projects/{project}/settings/pipeline").get()).to_dict() or {}
    converter = await get_id_converter_service().get_data(project) or {}
    return make_input(project, clean, parts=await _rc3_split_texts(project), glossary=converter.get("glossary") or [],
                      settings_run=settings_run, genre=pipeline.get("genreHint"))


def secret_rows(glossary: list[Any]) -> list[dict[str, str]]:
    """The rows prompt 01 gets whose name or description has one of ``SECRET_WORDS``: read them before stage 1."""
    from app.core.rc3_script import source_glossary_rows

    return [row for row in source_glossary_rows(glossary)
            if any(word in row["name"] + row["description"] for word in SECRET_WORDS)]


# --- one run --------------------------------------------------------------------------------------------------------


def with_note_rule(template: Any) -> Any:
    """The template with the trial's rule after it. Only this script uses it, so it is not in the registry."""
    text = template.render() + "\n\n" + NOTE_RULE
    return replace(template, id=f"{template.id}_knowledge_trial", version="trial", _render=lambda: text)


def script_inputs(data: dict[str, Any], episode: Episode, arm: str) -> Any:
    from app.core import rc3_script_step as step
    from app.core.rc3_switches import ScriptSwitches
    from app.prompts.rc3_templates import (
        ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT,
        adaptation_script_template,
    )

    story, script = ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT, adaptation_script_template(False, False)
    if arm == "B":
        story, script = with_note_rule(story), with_note_rule(script)
    return step.ScriptInputs(
        text=data["part_texts"][episode.number - 1], s3_key=None, brief=data["brief"], glossary=data["glossary"],
        fidelity_contract=None, fidelity_skipped=None, canon=[], previous_state=None, place=None, story_template=story,
        script_template=script, provider_id="gemini", model=data["model"],
        switches=ScriptSwitches.from_env_config(data["env_config"]),
    )


async def one_run(data: dict[str, Any], name: str, arm: str, ask: Any) -> dict[str, Any]:
    from app.core import rc3_script_step as step

    episode = EPISODES[name]
    inputs = script_inputs(data, episode, arm)
    prepared = step.prepare(inputs)
    note = episode.note if arm == "B" else None
    if note:
        prepared = replace(prepared, canon_input={"knowledge_note": note})  # both 01 and 02 send ``canon_input``
    understood = await step.understand(inputs, prepared, ask)
    fields = dict(understood.fields)
    if not understood.blocked:
        fields.update((await step.adapt(inputs, prepared, understood, ask)).fields)
    return {"arm": arm, "episode": name, "note": note, "template": inputs.script_template.id,
            "paragraphs": prepared.paragraphs, **fields}


# --- the reader's files and marks -----------------------------------------------------------------------------------


def stage_dir(out: Path, name: str, stage: int) -> Path:
    return out / name / f"stage{stage}"


def spent(out: Path) -> float:
    return _spent(out / "spent.jsonl")


def write_results(folder: Path, name: str, data: dict[str, Any], runs: dict[str, dict[str, Any]], seed: int | None) -> None:
    """The numbered scripts in random order, the guide, the story and the sheet; apart from them, the key."""
    if (folder / "key.json").exists():
        return  # the order is drawn once; a filled-in sheet is never replaced
    episode, reader = EPISODES[name], folder / "for_pd"
    reader.mkdir(parents=True, exist_ok=True)
    names = [run for run, value in sorted(runs.items()) if value["status"] == "ready"]
    random.Random(seed).shuffle(names)
    key = {f"{number:02d}": run for number, run in enumerate(names, 1)}
    for label, run in key.items():
        text = reader_text(runs[run], [])
        (reader / f"{label}.md").write_text(text[text.index("## Script"):], encoding="utf-8")
    with (reader / "scoring.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["script", *ITEMS, "note"])
        writer.writerows([label, *[""] * (len(ITEMS) + 1)] for label in key)
    (reader / "story.md").write_text(
        "\n".join(f"# Episode {n}\n\n{data['clean_texts'][n - 1]}" for n in (1, 19, 20)), encoding="utf-8")
    (reader / "guide.md").write_text(
        f"# How to mark the scripts of episode {episode.number}\n\n"
        "Read story.md first. Then read each numbered script and write `pass` or `fail` in scoring.csv, for each column.\n\n"
        "What is true in this episode:\n\n" + "".join(f"- {fact}\n" for fact in episode.facts) + "\n"
        f"1. `no_early_reveal`: {episode.reveal}\n"
        "2. `nobody_knows_too_much`: no one says, or acts on, something they do not know at this point. A suspicion played as a "
        "certainty is a `fail`.\n"
        f"3. `nothing_lost`: {episode.lost} The script does not talk about secrets in an odd, unexplained way.\n\n"
        "Use `note` for anything else. Please mark every script before opening any file outside this folder.\n",
        encoding="utf-8")
    _write(folder / "runs.json", {run: value["status"] for run, value in sorted(runs.items())})
    _write(folder / "key.json", key)


def read_marks(folder: Path) -> list[tuple[str, dict[str, bool]]]:
    """Each script's arm and marks (True: pass). Refuses a sheet that is not complete."""
    path = folder / "for_pd" / "scoring.csv"
    if not path.exists():
        raise SystemExit(f"{path} is missing; finish that stage's run first")
    with path.open(encoding="utf-8-sig", newline="") as f:
        sheet = list(csv.DictReader(f))
    key = _read(folder / "key.json")
    if {row["script"].strip().zfill(2) for row in sheet} != set(key) or len(sheet) != len(key):
        raise SystemExit(f"{path} does not have one row for each script")
    out = []
    for row in sheet:
        marks = {item: (row.get(item) or "").strip().lower() for item in ITEMS}
        unclear = [item for item, mark in marks.items() if mark not in ("pass", "fail")]
        if unclear:
            raise SystemExit(f"{path}, script {row['script']}: write pass or fail for {', '.join(unclear)}")
        out.append((key[row["script"].strip().zfill(2)][0], {item: mark == "pass" for item, mark in marks.items()}))
    return out


def stage_1_result(out: Path, name: str) -> dict[str, Any]:
    """Whether the episode goes on. A blocked run wrote no script, so it shows no mistake; ``scripts`` tells how many did."""
    folder = stage_dir(out, name, 1)
    marks = [m for _, m in read_marks(folder)]
    failed = sum(not all(m[item] for item in NEEDS) for m in marks)
    return {"runs": len(_read(folder / "runs.json")), "scripts": len(marks), "failed": failed,
            "goes_on": failed >= FAILS_TO_GO_ON, "failed_by_item": {item: sum(not m[item] for m in marks) for item in ITEMS}}


def stage_2_result(out: Path, name: str) -> dict[str, Any]:
    """The plan's rule: B passes everything in at least ``MARGIN`` more scripts, and loses no more than A."""
    folder = stage_dir(out, name, 2)
    passed, lost = dict.fromkeys("AB", 0), dict.fromkeys("AB", 0)
    for arm, marks in read_marks(folder):
        passed[arm] += all(marks.values())
        lost[arm] += not marks["nothing_lost"]
    runs = list(_read(folder / "runs.json"))
    return {"runs": {arm: sum(run[0] == arm for run in runs) for arm in "AB"}, "passed_everything": passed,
            "something_lost": lost, "note_helps": passed["B"] >= passed["A"] + MARGIN and lost["B"] <= lost["A"]}


def started(out: Path) -> list[str]:
    return [name for name in EPISODES if stage_dir(out, name, 1).exists()]


def score(out: Path, stage: int) -> dict[str, Any]:
    first = {name: stage_1_result(out, name) for name in started(out)}
    if not first:
        raise SystemExit("no episode has run yet")
    if stage == 1:
        return first
    result: dict[str, Any] = {name: stage_2_result(out, name) for name, row in first.items() if row["goes_on"]}
    helps = [row["note_helps"] for row in result.values()]
    result["decision"] = ("no mistake to fix: try the backup story" if not helps else "write the spec" if all(helps)
                          else "rafiisakh-io decides" if any(helps) else "do not build it")
    return result


# --- the paid runs --------------------------------------------------------------------------------------------------


async def run_stage(
    data: dict[str, Any], out: Path, stage: int, *, provider: Any, api_key: str, max_usd: float,
    episodes: tuple[str, ...] = tuple(EPISODES), repeats: int = REPEATS, seed: int | None = None, say: Any = print,
) -> bool:
    """Every run of the stage not done yet. True when all are done and the reader's files are written."""
    from app.core.rc3_switches import ScriptSwitches
    from app.workers.handlers.rc3_calls import RunStoppedError
    from scripts.rc3_eval.limits import AdaptiveLimiter, Budget, Limits
    from scripts.rc3_eval.local import Cache, Env, RunAsk

    names = list(episodes)
    if stage == 2:
        names = [name for name in started(out) if stage_1_result(out, name)["goes_on"]]
        if not names:
            say("no episode goes on to stage 2: see the plan")
            return True
        for name in names:
            source, target = (stage_dir(out, name, s) / "raw" for s in (1, 2))
            target.mkdir(parents=True, exist_ok=True)
            for path in source.glob("A-*.json"):
                if not (target / path.name).exists():
                    shutil.copyfile(path, target / path.name)
    files = {(name, f"{arm}-{n}"): stage_dir(out, name, stage) / "raw" / f"{arm}-{n}.json"
             for name in names for n in range(1, repeats + 1) for arm in STAGE_ARMS[stage]}
    done = {key: _read(path) for key, path in files.items() if path.exists()}
    ledger = out / "spent.jsonl"

    class LedgerBudget(Budget):
        """Writes each call's cost down as it is spent, so a run that fails or stops still counts after a resume."""

        def spend(self, usd: float, calls: int = 1) -> None:
            super().spend(usd, calls)
            ledger.parent.mkdir(parents=True, exist_ok=True)
            with ledger.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"at": datetime.now(UTC).isoformat(), "usd": usd}) + "\n")

    env = Env(provider=provider, api_key=api_key, model=data["model"], judge_model=data["model"],
              limits=Limits(AdaptiveLimiter(CONCURRENCY)), budget=LedgerBudget(spent_usd=spent(out)),
              cache=Cache(read=False, write=False))
    gate = asyncio.Semaphore(CONCURRENCY)
    switches = ScriptSwitches.from_env_config(data["env_config"])

    async def go(key: tuple[str, str]) -> None:
        label = " ".join(key)
        ask = RunAsk(env, "knowledge-trial")
        ask.switches = switches  # the cache is off, but its key is still made from them

        async def checked(*args: Any) -> dict[str, Any]:
            if env.budget.spent_usd >= max_usd:
                raise BudgetReachedError
            return await ask(*args)

        async with gate:
            try:
                run = {**await one_run(data, key[0], key[1][0], checked), "calls": ask.calls}
            except BudgetReachedError:
                say(f"{label}: not finished, the budget is reached")
                return
            except RunStoppedError as err:
                say(f"{label}: the model call failed ({str(err)[:200]}); run again to retry")
                return
            except Exception as err:  # noqa: BLE001 - one bad run must not cancel the others' paid calls
                say(f"{label}: failed ({type(err).__name__}: {str(err)[:200]}); run again to retry")
                return
            _write(files[key], run)
            done[key] = run
            say(f"{label}: {run['status']} (${env.budget.spent_usd:.2f} so far)")

    await asyncio.gather(*(go(key) for key in files if key not in done))
    if len(done) < len(files):
        say(f"{len(done)} of {len(files)} runs are done; run again to finish")
        return False
    for name in names:
        write_results(stage_dir(out, name, stage), name, data,
                      {run: value for (episode, run), value in done.items() if episode == name}, seed)
    return True


def plan(episodes: tuple[str, ...] = tuple(EPISODES), repeats: int = REPEATS) -> dict[str, Any]:
    """Planned new scripts and calls for each stage, when every episode goes on."""
    scripts = len(episodes) * repeats
    return {f"stage_{stage}": {"new_scripts": scripts, "calls": 2 * scripts} for stage in STAGE_ARMS}


# --- command line ---------------------------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("split", "freeze", "glossary", "plan", "run", "score"))
    parser.add_argument("--novel", type=Path, help="split: the novel's text file")
    parser.add_argument("--project", help="freeze: the sandbox project with the 20 episodes")
    parser.add_argument("--stage", type=int, choices=tuple(STAGE_ARMS), help="run and score")
    parser.add_argument("--episodes", nargs="+", choices=tuple(EPISODES), default=tuple(EPISODES), help="plan and stage 1")
    parser.add_argument("--max-usd", type=float,
                        help="run: no call starts once the whole trial has cost this much; calls under way still finish")
    parser.add_argument("--env-file", default=DEFAULT_ENV_FILE, help="the sandbox env file")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)
    upload, source = args.out / "upload", args.out / "input.json"

    if args.command in ("run", "score") and args.stage is None:
        raise SystemExit("--stage is needed")
    if args.command == "plan":
        print(json.dumps(plan(tuple(args.episodes)), indent=1))
        return 0
    if args.command == "score":
        print(json.dumps(score(args.out, args.stage), ensure_ascii=False, indent=1))
        return 0
    if args.command == "split":
        if args.novel is None:
            raise SystemExit("--novel is needed")
        episodes = split_novel(args.novel.read_text(encoding="utf-8-sig"))
        upload.mkdir(parents=True, exist_ok=True)
        for number, text in enumerate(episodes, 1):
            (upload / f"{number:02d}.txt").write_text(text, encoding="utf-8")
        print(f"saved {len(episodes)} files, {sum(map(len, episodes))} characters, in {upload}")
        return 0
    if args.command == "freeze":
        if source.exists():
            raise SystemExit(f"{source} exists; the inputs are frozen once")
        if not args.project:
            raise SystemExit("--project is needed")
        clean = [path.read_text(encoding="utf-8") for path in sorted(upload.glob("*.txt"))]
        if len(clean) != EPISODE_COUNT:
            raise SystemExit("run 'split' first")
        prepare(args.env_file, require_user=False, require_backend=False)
        _write(source, asyncio.run(read_inputs(args.project, clean)))
        print(f"saved {source}")
        return 0
    if not source.exists():
        raise SystemExit("no frozen inputs; run 'freeze' first")
    data = _read(source)
    if args.command == "glossary":
        print(json.dumps(secret_rows(data["glossary"]), ensure_ascii=False, indent=1))
        return 0
    if args.max_usd is None:
        raise SystemExit("--max-usd is needed: these calls are paid")
    prepare(args.env_file, require_user=False, require_backend=False)
    api_key = os.environ.get(EVAL_KEY_ENV, "")
    if not api_key:
        raise SystemExit(f"{EVAL_KEY_ENV} is not set; the trial only calls Gemini on the eval's own key")
    from app.providers.llm import get_llm_provider

    complete = asyncio.run(run_stage(data, args.out, args.stage, provider=get_llm_provider("gemini"), api_key=api_key,
                                     max_usd=args.max_usd, episodes=tuple(args.episodes)))
    print(f"the whole trial has cost ${spent(args.out):.2f}")
    if complete:
        print(f"mark the scripts in {args.out}/<episode>/stage{args.stage}/for_pd; open nothing else before that")
    return 0 if complete else 1


if __name__ == "__main__":
    sys.exit(main())
