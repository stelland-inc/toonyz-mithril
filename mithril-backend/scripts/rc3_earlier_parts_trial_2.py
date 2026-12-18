"""#1143's second trial: earlier parts, on two parts that need a fact only an earlier part states.

    python -m scripts.rc3_earlier_parts_trial_2 freeze                       # read the sandbox once, save the inputs
    python -m scripts.rc3_earlier_parts_trial_2 plan                         # the calls; calls no model
    python -m scripts.rc3_earlier_parts_trial_2 run --stage 1 --max-usd 3    # the paid calls; run it again to resume
    python -m scripts.rc3_earlier_parts_trial_2 score --stage 1              # after both scoring.csv are filled in
    python -m scripts.rc3_earlier_parts_trial_2 run --stage 2 --max-usd 8
    python -m scripts.rc3_earlier_parts_trial_2 score --stage 2

Plan and pass marks: intent/1143-rc3-parts-forget-the-part-before/trial-2-plan.md. They were fixed before any paid run.

- Stage 1 is arm A only (the part's own text). A story goes on when at least ``FAILS_TO_GO_ON`` of its 5 scripts fail
  ``nothing_wrong`` or ``the_moment_makes_sense``.
- Stage 2 adds B (``text``) and C (``memory``) for the stories that go on. A's scripts are copied from stage 1, not paid for
  again, and get new numbers. The rule is the first trial's (``rc3_earlier_parts_trial.decide``).

``--max-usd`` is for the whole trial: both stories, both stages and every attempt. Inputs, resume and files are those of the
first trial; everything, story text included, is in ``.rc3_eval/earlier_parts_2/<story>/`` (git-ignored).
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import os
import shutil
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts import rc3_earlier_parts_trial as base
from scripts._sandbox import BACKEND_ROOT, DEFAULT_ENV_FILE, EVAL_KEY_ENV, prepare

OUT = BACKEND_ROOT / ".rc3_eval" / "earlier_parts_2"
ITEMS = ("nothing_wrong", "the_moment_makes_sense", base.NOT_AGAIN)
NEEDS = ITEMS[:2]  # the two that show a missing fact
FAILS_TO_GO_ON = 2  # scripts of five
STAGE_ARMS = {1: ("A",), 2: ("A", "B", "C")}

# The brief, switches and model of every script, whatever the story's own runs used (they are old 30-second runs).
SETTINGS_PROJECT, SETTINGS_RUN = "Ti6STiVFalJJxwo7mErx", "2d5eebbd-9ccb-48b6-a6e7-7f07090deb59"


@dataclass(frozen=True)
class Story:
    project: str
    part_index: int
    texts_digest: str  # of the split's texts: one of the stories has no split job to check
    moment: str  # for the reader's guide
    words: dict[str, tuple[str, ...]]  # counted in the scripts, not marked


STORIES = {
    "contract": Story(
        "yex9SrzDeBex5KMpM05y", 2, "f238018ea0335e39058975d95b028cbb720a3bece1df2211446bac54dc3b1370",
        "The heroine's first line answers a warning from the end of the part before. Is it clear what she answers?",
        {"bare_feet": ("맨발", "신발", "구두"), "scar": ("흉터",)},
    ),
    "danang": Story(
        "NSuTYl1g0HPKCvfMZijW", 1, "6ef3d1c0bc84b7a9bc31145e6c97e7ee29274643cf788d6d1950806189bb204d",
        "The heroine sees the time on her phone and her mood changes. Is it clear that her mother's message is why?",
        {"mother": ("엄마", "어머니")},
    ),
}


def texts_digest(texts: list[str]) -> str:
    return hashlib.sha256(json.dumps(texts, ensure_ascii=False).encode("utf-8")).hexdigest()


# --- inputs ---------------------------------------------------------------------------------------------------------


def make_input(
    story: Story, *, texts: list[str], converter: dict[str, Any], settings_run: dict[str, Any], genre: str | None
) -> dict[str, Any]:
    """The frozen input of one story. Stops when the split's texts are not those the story was chosen for."""
    if texts_digest(texts) != story.texts_digest:
        raise SystemExit(f"the parts of project {story.project} have changed; the trial is for the earlier texts")
    if not genre:
        raise SystemExit(f"project {story.project} has no genre to use")
    brief = {**settings_run["brief"], "genre": genre}
    if brief.get("target_duration_sec") != 60 or brief.get("allow_voiceover") is not True:
        raise SystemExit("the settings run is not a 60-second run with voice-over allowed")
    return {
        "project": story.project, "part_index": story.part_index, "frozen_at": datetime.now(UTC).isoformat(),
        "part_texts": texts, "glossary": converter.get("glossary") or [], "revision": converter.get("sourceRevision"),
        "brief": brief, "model": settings_run["model"]["model"],
        "env_config": {"switches": settings_run["envConfig"]["switches"]}, "settings_from_run": SETTINGS_RUN,
    }


async def read_inputs() -> dict[str, dict[str, Any]]:
    from app.services.firestore import (
        _rc3_split_texts,
        get_id_converter_service,
        get_rc3_run_service,
    )

    service = get_rc3_run_service()
    settings_run = (await service.run_ref(SETTINGS_PROJECT, SETTINGS_RUN).get()).to_dict()
    if not settings_run:
        raise SystemExit(f"run {SETTINGS_RUN} is gone; the trial takes its settings from it")
    out = {}
    for name, story in STORIES.items():
        pipeline = (await service.db.document(f"projects/{story.project}/settings/pipeline").get()).to_dict() or {}
        runs = await service.list_recent_runs(story.project, 1)
        genre = pipeline.get("genreHint") or ((runs[0].get("brief") or {}).get("genre") if runs else None)
        out[name] = make_input(
            story, texts=await _rc3_split_texts(story.project), settings_run=settings_run, genre=genre,
            converter=await get_id_converter_service().get_data(story.project) or {})
    return out


# --- the stages -----------------------------------------------------------------------------------------------------


def stage_dir(out: Path, name: str, stage: int) -> Path:
    return out / name / f"stage{stage}"


def spent(out: Path) -> float:
    """What the whole trial has cost so far."""
    return sum(base._spent(stage_dir(out, name, stage) / "spent.jsonl") for name in STORIES for stage in STAGE_ARMS)


def _sheet(folder: Path) -> list[dict[str, str]]:
    path = folder / "for_pd" / "scoring.csv"
    if not path.exists():
        raise SystemExit(f"{path} is missing; finish that stage's run first")
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def stage_1_result(out: Path, name: str) -> dict[str, Any]:
    """How many scripts fail one of ``NEEDS``, and whether the story goes on. A blocked run wrote no script: it fails."""
    folder = stage_dir(out, name, 1)
    sheet = _sheet(folder)
    marks = [m for _, m in base.read_marks(sheet, base._read(folder / "key.json"), ITEMS)]
    runs = len(base._read(folder / "counts.json"))
    failed = runs - sum(all(m[item] for item in NEEDS) for m in marks)
    return {"runs": runs, "failed": failed, "goes_on": failed >= FAILS_TO_GO_ON,
            "failed_by_item": {item: sum(not m[item] for m in marks) for item in ITEMS}}


def write_guide(out: Path, name: str, data: dict[str, Any], stage: int) -> None:
    """What the reader needs: the earlier parts, the part itself and the three questions. It does not name the arms."""
    folder = stage_dir(out, name, stage) / "for_pd"
    index = data["part_index"]
    parts = [f"# Part {i + 1}{' (the part the scripts adapt)' if i == index else ''}\n\n{text}\n"
             for i, text in enumerate(data["part_texts"][:index + 1])]
    (folder / "story.md").write_text("\n".join(parts), encoding="utf-8")
    (folder / "guide.md").write_text(
        "# How to mark the scripts\n\n"
        "Read story.md first. Then read each numbered script and write `pass` or `fail` in scoring.csv, for each column.\n\n"
        "1. `nothing_wrong`: nothing contradicts the earlier parts, and no false reason is made up.\n"
        f"2. `the_moment_makes_sense`: {STORIES[name].moment} Judge it as a viewer who saw only this script.\n"
        f"3. `{base.NOT_AGAIN}`: no earlier scene is played again and no earlier line is spoken again. "
        "A short mention is fine.\n\n"
        "Use `note` for anything else. Please mark every script before opening any file outside this folder.\n",
        encoding="utf-8")


def copy_stage_1(out: Path, name: str, repeats: int) -> None:
    source, target = (stage_dir(out, name, stage) / "raw" for stage in (1, 2))
    for n in range(1, repeats + 1):
        if not (source / f"A-{n}.json").exists():
            raise SystemExit(f"{name}: stage 1 is not finished")
        target.mkdir(parents=True, exist_ok=True)
        if not (target / f"A-{n}.json").exists():
            shutil.copyfile(source / f"A-{n}.json", target / f"A-{n}.json")


async def run_stage(
    inputs: dict[str, dict[str, Any]], out: Path, stage: int, *, max_usd: float, repeats: int = base.REPEATS,
    say: Any = print, **kwargs: Any,
) -> bool:
    """The stage for every story, one after the other. True when all of it is done."""
    names = list(STORIES)
    if stage == 2:
        names = [name for name in STORIES if stage_1_result(out, name)["goes_on"]]
        if not names:
            say("no story goes on to stage 2: stop, as the plan says")
            return True
    complete = True
    for name in names:
        folder = stage_dir(out, name, stage)
        if stage == 2:
            copy_stage_1(out, name, repeats)
        # The first trial's budget counts one folder; the rest of the trial is taken off its limit.
        elsewhere = spent(out) - base._spent(folder / "spent.jsonl")
        say(f"{name}, stage {stage}")
        done = await base.run_all(inputs[name], folder, max_usd=max_usd - elsewhere, repeats=repeats, say=say,
                                  arms=STAGE_ARMS[stage], items=ITEMS, **kwargs)
        if done:
            write_guide(out, name, inputs[name], stage)
        complete = complete and done
    return complete


def plan(inputs: dict[str, dict[str, Any]], repeats: int = base.REPEATS) -> dict[str, Any]:
    """Planned calls when every story goes on. Two for each script, and one 01 for each earlier part in arm C."""
    scripts = len(STORIES) * repeats
    return {"stage_1": {"scripts": scripts, "calls": 2 * scripts},
            "stage_2": {"scripts": 2 * scripts,
                        "calls": 4 * scripts + sum(inputs[name]["part_index"] for name in STORIES) * repeats}}


def mentions(out: Path, name: str, stage: int) -> dict[str, dict[str, int]]:
    """Per arm, how many scripts have each of the story's counted words."""
    found: dict[str, dict[str, int]] = {}
    for path in sorted((stage_dir(out, name, stage) / "raw").glob("*.json")):
        script = base._read(path).get("script") or {}
        text = " ".join(str(b.get("text") or "") for s in script.get("scenes") or [] for b in s.get("beats") or [])
        row = found.setdefault(path.stem[0], dict.fromkeys(STORIES[name].words, 0))
        for label, words in STORIES[name].words.items():
            row[label] += any(word in text for word in words)
    return found


def score(out: Path, stage: int) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name in STORIES:
        first = stage_1_result(out, name)
        if stage == 1:
            result[name] = first
        elif first["goes_on"]:
            folder = stage_dir(out, name, 2)
            result[name] = base.decide(_sheet(folder), base._read(folder / "key.json"),
                                       list(base._read(folder / "counts.json")), ITEMS)
        else:
            result[name] = {"use": "did not go on"}
            continue
        result[name]["mentions"] = mentions(out, name, stage)
    if stage == 2:
        uses = {row["use"] for row in result.values()} - {"did not go on"}
        result["decision"] = ("stop" if uses <= {"neither"}
                              else f"build {uses.pop()}" if len(uses) == 1 else "rafiisakh-io decides")
    return result


# --- command line ---------------------------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("freeze", "plan", "run", "score"))
    parser.add_argument("--stage", type=int, choices=tuple(STAGE_ARMS), help="run and score")
    parser.add_argument("--max-usd", type=float,
                        help="run: no call starts once the whole trial has cost this much; calls under way still finish")
    parser.add_argument("--env-file", default=DEFAULT_ENV_FILE, help="the sandbox env file")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)
    if args.command in ("run", "score") and args.stage is None:
        raise SystemExit("--stage is needed")
    files = {name: args.out / name / "input.json" for name in STORIES}

    if args.command == "score":
        print(json.dumps(score(args.out, args.stage), ensure_ascii=False, indent=1))
        return 0
    if args.command == "freeze":
        if any(path.exists() for path in files.values()):
            raise SystemExit(f"{args.out} has inputs; they are frozen once")
        prepare(args.env_file, require_user=False, require_backend=False)
        for name, data in asyncio.run(read_inputs()).items():
            base._write(files[name], data)
            print(f"saved {files[name]}")
        return 0
    missing = [str(path) for path in files.values() if not path.exists()]
    if missing:
        raise SystemExit(f"no frozen inputs ({', '.join(missing)}); run 'freeze' first")
    inputs = {name: base._read(path) for name, path in files.items()}
    if args.command == "plan":
        print(json.dumps(plan(inputs), indent=1))
        return 0
    if args.max_usd is None:
        raise SystemExit("--max-usd is needed: these calls are paid")
    prepare(args.env_file, require_user=False, require_backend=False)
    api_key = os.environ.get(EVAL_KEY_ENV, "")
    if not api_key:
        raise SystemExit(f"{EVAL_KEY_ENV} is not set; the trial only calls Gemini on the eval's own key")
    from app.providers.llm import get_llm_provider

    complete = asyncio.run(run_stage(inputs, args.out, args.stage, max_usd=args.max_usd,
                                     provider=get_llm_provider("gemini"), api_key=api_key))
    print(f"the whole trial has cost ${spent(args.out):.2f}")
    if complete:
        print(f"mark the scripts in {args.out}/<story>/stage{args.stage}/for_pd; open nothing else before that")
    return 0 if complete else 1


if __name__ == "__main__":
    sys.exit(main())
