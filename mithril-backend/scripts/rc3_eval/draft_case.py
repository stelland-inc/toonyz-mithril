"""Draft an RC3 eval case from an episode text (#1073 D1, D3).

    python -m scripts.rc3_eval.draft_case (--from-run <projectId>/<runId> | --source ep01.txt --glossary g.json) \
        --case-id narin_ep01 --genre romance-fantasy [--force] \
        [--labels ../eval/data/episodes/anicenter_001-010.json] [--model ...] [--out ../eval/data/rc3] \
        [--out-name draft-a.yaml|draft-b.yaml]

Writes ``<out>/<case_id>/source.txt``, ``glossary.json`` and ``case.yaml`` with ``draft: true``. A person corrects the draft and
sets ``draft: false``, ``labeled_by`` and ``checked_by`` before it counts (C4).

With ``--out-name`` (#1076 W1) the draft goes to ``draft-a.yaml`` or ``draft-b.yaml`` beside the case instead, for
``compare_drafts.py``. That needs no ``--force``; the source and glossary are written only when the folder has none,
and a different text or glossary is refused, since both drafts must cite the same paragraphs.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

from scripts import _sandbox
from scripts.rc3_eval.ids import (
    ENTITY_ID,  # no app imports: nothing of app loads before the sandbox guard
)

EPISODE_ONE_MARK = "_EP_001_"
CASE_FILE = "case.yaml"
DRAFT_NAMES = ("draft-a.yaml", "draft-b.yaml")

_CHAR_RANGE = re.compile(r"char:(\d+)-(\d+)")


def episode_one_labels(path: Path, text_length: int | None = None) -> tuple[list[dict[str, Any]], int]:
    """The scenes of chapter 1 in a series label file, and how many episode-1 scenes were left out.

    Some series files label all their chapters as episode 1. Their ``source_range`` offsets restart at each chapter,
    so chapter 1 ends where the start offset first goes back. A scene that starts past the end of the text is left
    out too. A scene without a readable range is kept.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    scenes = data.get("scenes", []) if isinstance(data, dict) else data
    scenes = [s for s in scenes if EPISODE_ONE_MARK in str(s.get("scene_id", ""))]
    kept: list[dict[str, Any]] = []
    previous = -1
    for scene in scenes:
        match = _CHAR_RANGE.fullmatch(str(scene.get("source_range", "")).strip())
        if match is None:
            kept.append(scene)
            continue
        start = int(match.group(1))
        if start < previous:
            break  # the next chapter begins
        previous = start
        if text_length is None or start <= text_length:
            kept.append(scene)
    return kept, len(scenes) - len(kept)


def build_case_dict(
    draft: dict[str, Any],
    paragraphs: list[dict[str, str]],
    case_id: str,
    genre: str,
    id_names: dict[str, str] | None = None,
    paragraph_split: str = "blank",
    exported_from: dict[str, str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """The ``case.yaml`` content from the model's reply, and a note for everything dropped.

    Refs that name no paragraph are removed, and a question or moment left with none is dropped. A locked line that
    is not word for word in its paragraph is dropped (D3). ``id_names`` maps each known variant ID to a readable name:
    a known ``speaker_id`` is kept with that name beside it, and an unknown one is left empty with a note (C5).
    """
    texts = {p["id"]: p["text"] for p in paragraphs}
    notes: list[str] = []

    def refs(values: Any) -> list[str]:
        out = [r for r in (values or []) if r in texts]
        if len(out) != len(values or []):
            notes.append(f"dropped unknown refs from {values}")
        return out

    questions = []
    for q in draft.get("questions") or []:
        if not (q.get("q") and q.get("a")):
            continue
        q_refs = refs(q.get("source_refs"))
        if not q_refs:
            notes.append(f"dropped question with no valid refs: {q['q'][:60]!r}")
            continue
        questions.append({"id": f"Q{len(questions) + 1}", "q": q["q"].strip(), "a": q["a"].strip(),
                          "source_refs": q_refs})
    moments = []
    for m in draft.get("required_moments") or []:
        if not m.get("description"):
            continue
        m_refs = refs(m.get("source_refs"))
        if not m_refs:
            notes.append(f"dropped moment with no valid refs: {m['description'][:60]!r}")
            continue
        moments.append({"id": f"M{len(moments) + 1}", "source_refs": m_refs, "description": m["description"].strip()})
    lines = []
    for line in draft.get("locked_lines") or []:
        text, ref = (line.get("text") or "").strip(), line.get("source_ref")
        if not (text and ref in texts and text in texts[ref]):
            notes.append(f"dropped locked line not word for word in {ref}: {text[:40]!r}")
            continue
        speaker_id = (line.get("speaker_id") or "").strip() or None
        if speaker_id and not (ENTITY_ID.fullmatch(speaker_id) and id_names and speaker_id in id_names):
            notes.append(f"speaker_id {speaker_id!r} of {text[:30]!r} is not a known ID; left empty for the PD")
            speaker_id = None
        speaker = id_names.get(speaker_id) if (speaker_id and id_names) else None
        lines.append({"text": text, "speaker_id": speaker_id, "speaker": speaker, "source_ref": ref})
    ending = draft.get("ending_ref")
    if ending not in texts:
        notes.append(f"ending_ref {ending!r} is not a paragraph; set to the last one")
        ending = paragraphs[-1]["id"]

    case = {
        "case_id": case_id,
        "genre": genre,
        "media_type": "webnovel",
        "draft": True,
        "labeled_by": None,
        "checked_by": None,
        "consent": {"client_agreed": True, "by": None, "date": date.today().isoformat()},
        "provider": "gemini",
        "paragraph_split": paragraph_split,
        "exported_from": exported_from,
        "brief": {"purpose": "trailer", "target_duration_sec": 60, "allow_voiceover": False},
        "contract": {"required_moments": moments, "locked_lines": lines, "dialogue_policy": None},
        "answer_key": {
            "questions": questions,
            "ending_ref": ending,
            "must_not": [m.strip() for m in draft.get("must_not") or [] if m.strip()],
            "characters": [],
        },
    }
    return case, notes


def refuse_overwrite(target: Path, force: bool, out_name: str = CASE_FILE) -> None:
    """Stop before any model call when the case already exists: it may hold a PD's corrections.

    A second-opinion draft (``draft-a.yaml``, ``draft-b.yaml``) never holds corrections, so it is replaced freely.
    """
    if out_name != CASE_FILE:
        return
    if (target / "case.yaml").exists() and not force:
        raise SystemExit(f"{target / 'case.yaml'} already exists (it may be a PD's approved case); use --force to replace it")


def check_inputs(target: Path, text: str, glossary: list[Any], out_name: str) -> None:
    """For a draft beside an existing case, refuse a different text or glossary, before any model call.

    The text must match byte for byte. The glossary is compared by ``glossary_digest``, as the eval matches runs: the
    stored glossary's map keys come back in a different order on each read, so its JSON text isn't stable.
    """
    if out_name == CASE_FILE:
        return
    from app.core.rc3_source_version import glossary_digest

    problems = []
    if (target / "source.txt").exists() and (target / "source.txt").read_text(encoding="utf-8") != text:
        problems.append("source.txt")
    if (target / "glossary.json").exists():
        stored = json.loads((target / "glossary.json").read_text(encoding="utf-8"))
        if glossary_digest(stored) != glossary_digest(glossary):
            problems.append("glossary.json")
    if problems:
        raise SystemExit(
            f"{target}: {' and '.join(problems)} differ from this draft's input; "
            "both drafts must come from the same text and glossary"
        )


def write_inputs(target: Path, text: str, glossary: list[Any], out_name: str) -> None:
    """Write ``source.txt`` and ``glossary.json``. Beside an existing case, the files already there are kept."""
    check_inputs(target, text, glossary, out_name)
    files = {
        "source.txt": text,
        "glossary.json": json.dumps(glossary, ensure_ascii=False, indent=2) + "\n",
    }
    target.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        if out_name == CASE_FILE or not (target / name).exists():
            (target / name).write_text(content, encoding="utf-8")


def readable_names(entries: list[dict[str, str]], story_names: dict[str, str] | None = None) -> dict[str, str]:
    """A name a PD can tell apart, per variant ID.

    The run's StoryPack names variants separately (미스터리한 남자아이 vs 미스터리한 남자), so its name is used when there
    is one. Otherwise the glossary name, plus the start of the variant's description when two variants share it.
    Only for reading: scoring matches ``speaker_id`` (C5, K4).
    """
    counts: dict[str, int] = {}
    for e in entries:
        counts[e["name"]] = counts.get(e["name"], 0) + 1
    out = {}
    for e in entries:
        if not (e.get("id") and e.get("name")):
            continue
        name = e["name"]
        if counts[name] > 1 and e.get("description"):
            name = f"{name} ({e['description'][:24].rstrip()})"
        out[e["id"]] = (story_names or {}).get(e["id"]) or name
    return out


async def read_run(ref: str) -> tuple[str, list[Any], str, dict[str, str], dict[str, str]]:
    """``(text, glossary, paragraph_split, exported_from, story_names)`` of a stored run, read-only (D1)."""
    project, _, run_id = ref.partition("/")
    if not (project and run_id):
        raise SystemExit("--from-run takes <projectId>/<runId>")

    from app.core.rc3_script import entity_names
    from app.core.rc3_source_version import glossary_digest
    from app.services import s3
    from app.services.firestore import get_id_converter_service, get_rc3_run_service

    run = await get_rc3_run_service().get_run(project, run_id)
    if not run:
        raise SystemExit(f"run {ref} not found in the sandbox")
    source = run.get("source") or {}
    if not source.get("s3Key"):
        raise SystemExit(f"run {ref} has no source.s3Key")
    text = await s3.download_text_object(source["s3Key"])
    data = await get_id_converter_service().get_data(project) or {}
    glossary = data.get("glossary") or []
    recorded = source.get("glossaryDigest")
    if recorded and glossary_digest(glossary) != recorded:
        print(
            "  warning: the project's glossary has changed since this run (digest differs); "
            "the case would not reproduce it",
            file=sys.stderr,
        )
    split = "line" if source.get("paragraphSplit") == "line" else "blank"
    story_names = entity_names(run.get("storyPack") or {})
    return text, glossary, split, {"project": project, "run": run_id}, story_names


async def draft(
    case_id: str,
    genre: str,
    labels: Path | None,
    model: str | None,
    out: Path,
    force: bool = False,
    *,
    from_run: str | None = None,
    source: Path | None = None,
    glossary_file: Path | None = None,
    paragraph_split: str = "blank",
    out_name: str = CASE_FILE,
) -> Path:
    import yaml

    from app.config import get_settings
    from app.core.rc3_script import glossary_entries, split_paragraphs
    from app.prompts.rc3_eval_case_draft import ACTIVE_RC3_EVAL_CASE_DRAFT_PROMPT as T
    from app.prompts.rc3_eval_case_draft import RESPONSE_SCHEMA
    from app.providers.llm import get_llm_provider

    refuse_overwrite(out / case_id, force, out_name)
    settings = get_settings()
    story_names: dict[str, str] = {}
    if from_run:
        text, glossary, split, exported_from, story_names = await read_run(from_run)
    else:
        text = source.read_text(encoding="utf-8")
        glossary = json.loads(glossary_file.read_text(encoding="utf-8"))
        if not isinstance(glossary, list):
            raise SystemExit(f"{glossary_file} must be a list of entities")
        split, exported_from = paragraph_split, None
    check_inputs(out / case_id, text, glossary, out_name)  # before the model call
    paragraphs = split_paragraphs(text, split)
    if not paragraphs:
        raise SystemExit("the source has no text")
    entries = [e for e in glossary_entries(glossary) if e.get("id") and e.get("name")]
    id_names = readable_names(entries, story_names)
    names = [(e["id"], e.get("type") or "", e["name"], e.get("description") or "") for e in entries]
    scenes = None
    if labels:
        scenes, left_out = episode_one_labels(labels, len(text))
        if left_out:
            print(f"  note: left out {left_out} label(s) whose source_range starts past the text", file=sys.stderr)

    reply, _usage = await get_llm_provider("gemini").generate_structured(
        model or settings.story_adaptation_llm_model,
        T.render(paragraphs=paragraphs, names=names, labels=scenes),
        RESPONSE_SCHEMA,
        api_key=settings.gemini_api_key,
        temperature=0.3,
        meta={"stage": "rc3_eval_case_draft", "prompt_version": T.version},
    )
    case, notes = build_case_dict(reply, paragraphs, case_id, genre, id_names, split, exported_from)

    target = out / case_id
    write_inputs(target, text, glossary, out_name)
    (target / out_name).write_text(
        yaml.safe_dump(case, allow_unicode=True, sort_keys=False, width=100), encoding="utf-8"
    )
    for note in notes:
        print(f"  note: {note}", file=sys.stderr)
    print(
        f"{target / out_name}: {len(case['answer_key']['questions'])} questions, "
        f"{len(case['contract']['required_moments'])} moments, "
        f"{len(case['contract']['locked_lines'])} locked lines (draft: true)"
    )
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from-run", help="<projectId>/<runId> of a sandbox RC3 run")
    parser.add_argument("--source", type=Path, help="ID-converted text file (with --glossary)")
    parser.add_argument("--glossary", type=Path, help="glossary JSON for --source")
    parser.add_argument(
        "--paragraph-split", choices=("blank", "line"), default="blank",
        help="how --source is cut into paragraphs (S11); --from-run takes the run's own",
    )
    parser.add_argument("--case-id", required=True)
    parser.add_argument("--genre", required=True)
    parser.add_argument("--labels", type=Path, help="series label JSON (eval/data/episodes/*.json)")
    parser.add_argument("--model", help="default: settings.story_adaptation_llm_model")
    parser.add_argument("--out", type=Path, default=_sandbox.REPO_ROOT / "eval" / "data" / "rc3")
    parser.add_argument("--env-file", default=_sandbox.DEFAULT_ENV_FILE)
    parser.add_argument("--force", action="store_true", help="replace an existing case.yaml")
    parser.add_argument(
        "--out-name", choices=(CASE_FILE, *DRAFT_NAMES), default=CASE_FILE,
        help="write a second-opinion draft beside the case, for compare_drafts.py (#1076 W1)",
    )
    args = parser.parse_args()

    if bool(args.from_run) == bool(args.source):
        parser.error("give either --from-run or --source with --glossary")
    if args.source and not args.glossary:
        parser.error("--source needs --glossary (the text is ID-converted; names come from it)")
    refuse_overwrite(args.out / args.case_id, args.force, args.out_name)  # before the sandbox checks, too
    _sandbox.prepare(args.env_file, require_user=False)  # before any app import
    asyncio.run(
        draft(
            args.case_id, args.genre, args.labels, args.model, args.out, args.force,
            from_run=args.from_run, source=args.source, glossary_file=args.glossary,
            paragraph_split=args.paragraph_split, out_name=args.out_name,
        )
    )


if __name__ == "__main__":
    main()
