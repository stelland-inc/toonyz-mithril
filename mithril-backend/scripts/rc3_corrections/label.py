"""#1072 O2: label each corrected beat in ``corrections.jsonl``, appending to ``labels.jsonl``.

Rows with a PD category are written as ``source: pd`` with no call. The rest go to the registered label template
(4 at a time). Rows already labeled at the current template version are skipped, so the first run is the backfill.

    .venv/bin/python -m scripts.rc3_corrections.label [--limit N]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from scripts import _sandbox
from scripts.rc3_corrections.collect import CORRECTIONS, OUT_DIR

LABELS = "labels.jsonl"
CONCURRENCY = 4


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def needs_label(row: dict, done: set[tuple[str, str, str]], version: str) -> str | None:
    """``"pd"`` or ``"model"`` when the row still needs a label at this version, else None."""
    source = "pd" if row.get("pdCategory") else "model"
    key = (row["correctionId"], source, version if source == "model" else "")
    return source if key not in done else None


async def label(out: Path, limit: int | None) -> dict[str, int]:
    from app.config import get_settings
    from app.core.rc3_corrections import is_category
    from app.prompts.rc3_correction_label import ACTIVE_RC3_CORRECTION_LABEL_PROMPT as T
    from app.prompts.rc3_correction_label import RESPONSE_SCHEMA
    from app.providers.llm import get_llm_provider

    rows = read_jsonl(out / CORRECTIONS)
    existing = read_jsonl(out / LABELS)
    done = {(r["correctionId"], r["source"], r.get("promptVersion") if r["source"] == "model" else "") for r in existing}
    stats = {"pd": 0, "model": 0, "failed": 0, "skipped": 0}
    new: list[dict] = []
    todo: list[dict] = []
    for row in rows:
        kind = needs_label(row, done, T.version)
        if kind is None:
            stats["skipped"] += 1
        elif kind == "pd":
            new.append(
                {"correctionId": row["correctionId"], "category": row["pdCategory"], "confidence": 1.0,
                 "evidence": None, "source": "pd", "promptVersion": None}
            )
            stats["pd"] += 1
        else:
            todo.append(row)
    if limit is not None:
        todo = todo[:limit]

    settings = get_settings()
    provider = get_llm_provider("gemini")
    gate = asyncio.Semaphore(CONCURRENCY)

    async def one(row: dict) -> None:
        prompt = T.render(
            before={"speaker": row.get("speakerBefore"), "text": row.get("textBefore")},
            after={"speaker": row.get("speakerAfter"), "text": row.get("textAfter")},
            paragraphs=row.get("paragraphs") or {},
            neighbours=row.get("neighbours") or [],
            reason=row.get("pdReason"),
        )
        async with gate:
            try:
                reply, _usage = await provider.generate_structured(
                    T.model,
                    prompt,
                    RESPONSE_SCHEMA,
                    api_key=settings.gemini_api_key,
                    temperature=0.0,
                    meta={"stage": "rc3_correction_label", "prompt_version": T.version},
                )
            except Exception as exc:
                print(f"  failed {row['correctionId']}: {exc}", file=sys.stderr)
                stats["failed"] += 1
                return
        category = reply.get("category")
        try:
            confidence = min(1.0, max(0.0, float(reply.get("confidence"))))
        except (TypeError, ValueError):
            confidence = 0.0
        new.append(
            {"correctionId": row["correctionId"], "category": category if is_category(category) else "other",
             "confidence": confidence, "evidence": reply.get("evidence"), "source": "model",
             "promptVersion": T.version}
        )
        stats["model"] += 1

    await asyncio.gather(*(one(r) for r in todo))
    out.mkdir(parents=True, exist_ok=True)
    with (out / LABELS).open("a", encoding="utf-8") as f:
        for row in new:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--limit", type=int, help="label at most this many rows with the model")
    parser.add_argument("--env-file", default=_sandbox.DEFAULT_ENV_FILE)
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    args = parser.parse_args()
    _sandbox.prepare(args.env_file, require_user=False)
    s = asyncio.run(label(args.out, args.limit))
    print(f"from PD category: {s['pd']}, labeled by model: {s['model']}, failed: {s['failed']}, already done: {s['skipped']}")


if __name__ == "__main__":
    main()
