"""Draft an RC3 eval case from an episode text (#1073 D1, D3).

    python -m scripts.rc3_eval.draft_case --source ep01.txt --case-id narin_ep01 --genre romance-fantasy \
        [--labels ../eval/data/episodes/anicenter_001-010.json] [--model ...] [--out ../eval/data/rc3]

Writes ``<out>/<case_id>/source.txt`` and ``case.yaml`` with ``draft: true``. A person corrects the draft and
sets ``draft: false``, ``labeled_by`` and ``checked_by`` before it counts (C4).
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

EPISODE_ONE_MARK = "_EP_001_"

# An entity ID as the ID-converted source writes it (``C_NARIN_PRESENT``). rc3_fidelity matches a locked line's
# speaker against display names, so an ID there would fail every line; the PD fills in the name instead.
_ENTITY_ID = re.compile(r"[A-Z]{1,3}_[A-Z0-9_]+")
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
    draft: dict[str, Any], paragraphs: list[dict[str, str]], case_id: str, genre: str
) -> tuple[dict[str, Any], list[str]]:
    """The ``case.yaml`` content from the model's reply, and a note for everything dropped.

    Refs that name no paragraph are removed, and a question or moment left with none is dropped. A locked line that
    is not word for word in its paragraph is dropped (D3). A speaker given as an entity ID is left empty.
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
        speaker = (line.get("speaker") or "").strip() or None
        if speaker and _ENTITY_ID.fullmatch(speaker):
            notes.append(f"speaker {speaker} of {text[:30]!r} is an entity ID; left empty for the PD to name")
            speaker = None
        lines.append({"text": text, "speaker": speaker, "source_ref": ref})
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


def refuse_overwrite(target: Path, force: bool) -> None:
    """Stop before any model call when the case already exists: it may hold a PD's corrections."""
    if (target / "case.yaml").exists() and not force:
        raise SystemExit(f"{target / 'case.yaml'} already exists (it may be a PD's approved case); use --force to replace it")


async def draft(
    source: Path, case_id: str, genre: str, labels: Path | None, model: str | None, out: Path, force: bool = False
) -> Path:
    import yaml

    from app.config import get_settings
    from app.core.rc3_script import split_paragraphs
    from app.prompts.rc3_eval_case_draft import ACTIVE_RC3_EVAL_CASE_DRAFT_PROMPT as T
    from app.prompts.rc3_eval_case_draft import RESPONSE_SCHEMA
    from app.providers.llm import get_llm_provider

    refuse_overwrite(out / case_id, force)
    settings = get_settings()
    text = source.read_text(encoding="utf-8")
    paragraphs = split_paragraphs(text)
    if not paragraphs:
        raise SystemExit(f"{source} has no text")
    scenes = None
    if labels:
        scenes, left_out = episode_one_labels(labels, len(text))
        if left_out:
            print(f"  note: left out {left_out} label(s) whose source_range starts past the text", file=sys.stderr)

    reply, _usage = await get_llm_provider("gemini").generate_structured(
        model or settings.story_adaptation_llm_model,
        T.render(paragraphs=paragraphs, labels=scenes),
        RESPONSE_SCHEMA,
        api_key=settings.gemini_api_key,
        temperature=0.3,
        meta={"stage": "rc3_eval_case_draft", "prompt_version": T.version},
    )
    case, notes = build_case_dict(reply, paragraphs, case_id, genre)

    target = out / case_id
    target.mkdir(parents=True, exist_ok=True)
    (target / "source.txt").write_text(text, encoding="utf-8")
    (target / "case.yaml").write_text(
        yaml.safe_dump(case, allow_unicode=True, sort_keys=False, width=100), encoding="utf-8"
    )
    for note in notes:
        print(f"  note: {note}", file=sys.stderr)
    print(
        f"{target}: {len(case['answer_key']['questions'])} questions, "
        f"{len(case['contract']['required_moments'])} moments, "
        f"{len(case['contract']['locked_lines'])} locked lines (draft: true)"
    )
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--case-id", required=True)
    parser.add_argument("--genre", required=True)
    parser.add_argument("--labels", type=Path, help="series label JSON (eval/data/episodes/*.json)")
    parser.add_argument("--model", help="default: settings.story_adaptation_llm_model")
    parser.add_argument("--out", type=Path, default=_sandbox.REPO_ROOT / "eval" / "data" / "rc3")
    parser.add_argument("--env-file", default=_sandbox.DEFAULT_ENV_FILE)
    parser.add_argument("--force", action="store_true", help="replace an existing case.yaml")
    args = parser.parse_args()

    refuse_overwrite(args.out / args.case_id, args.force)  # before the sandbox checks, too
    _sandbox.prepare(args.env_file, require_user=False)  # before any app import
    asyncio.run(draft(args.source, args.case_id, args.genre, args.labels, args.model, args.out, args.force))


if __name__ == "__main__":
    main()
