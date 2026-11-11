"""#1015: how many ITEMs does the glossary return, run to run, on the same text?

Reads each `--project`'s saved glossary from Firestore (read-only) and downloads its source
text from S3 (`mithril/{project}/id-converter/source.txt`), or reads a local `--text-file`,
checks the texts match, then runs the production glossary request
(`_analyze_glossary_with_gemini`, the source-facts + places template, as on a first
conversion) `--runs` times. Per run it prints the entity count per type, the main-character
count, the kept item names and the ITEMs the handler dropped as clothing, food or background.
No Firestore writes.

    python scripts/probe_glossary_item_variance.py --env-file sandbox/.env \
        --project YHOrkQO6pDEIahfLKdst --runs 10 --out <path>.json
    python scripts/probe_glossary_item_variance.py --env-file sandbox/.env \
        --text-file <dirtysign_01-05.txt> --runs 10

`--out` writes every run's entities to a local JSON file. A run on a ~40k-char text costs
about $0.03 on gemini-2.5-flash.

Baseline (old item rule, glossary v1): 0 items in 12 of 20 runs on dirtysign_01-05 and
dirtysign_01-010. With the glossary v2 item rules: 0 of 20.
"""

import argparse
import asyncio
import contextvars
import hashlib
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

SOURCE_KEY = "mithril/{project_id}/id-converter/source.txt"

# Per-run list of the ITEMs the handler's post-processing dropped. Each run is its own
# asyncio task, so each sees its own list.
_DROPPED: contextvars.ContextVar[list[str]] = contextvars.ContextVar("dropped")


def _record_dropped() -> None:
    """Wrap the handler's post-processing so each run records what it dropped."""
    import app.workers.handlers.id_converter_generation as handler

    original = handler._postprocess_glossary_entities

    def wrapped(entities: list[dict], source_facts: bool) -> list[str]:
        dropped = original(entities, source_facts)
        _DROPPED.get().extend(dropped)
        return dropped

    handler._postprocess_glossary_entities = wrapped


async def _load_source(project_id: str) -> tuple[str, dict]:
    from app.config import get_settings

    settings = get_settings()
    from app.services.firestore import get_db
    from app.services.s3 import download_text_object

    # The project's idConverter doc holds the saved glossary; the text sits at the fixed
    # upload key (the glossary job's `source_key`). Old projects may have no job doc left.
    db = get_db()
    snap = await db.collection("projects").document(project_id).collection("idConverter").document("data").get()
    data = snap.to_dict() or {}
    try:
        text = await download_text_object(SOURCE_KEY.format(project_id=project_id), bucket=settings.pictures_bucket)
    except Exception as exc:
        raise SystemExit(f"{project_id}: source text not readable ({type(exc).__name__})")
    stored = [e for e in data.get("glossary") or [] if isinstance(e, dict)]
    meta = {
        "file": data.get("fileName"),
        "has_file_uri": bool(data.get("fileUri")),
        "stored_counts": dict(Counter(str(e.get("type")) for e in stored)) if stored else None,
    }
    return text, meta


def _counts(entities: list[dict]) -> dict:
    by_type = Counter(str(e.get("type")) for e in entities)
    mains = sum(1 for e in entities if e.get("type") == "CHARACTER" and e.get("role") == "main")
    return {
        "CHARACTER": by_type.get("CHARACTER", 0),
        "LOCATION": by_type.get("LOCATION", 0),
        "ITEM": by_type.get("ITEM", 0),
        "main": mains,
        "items": [str(e.get("name")) for e in entities if e.get("type") == "ITEM"],
    }


async def _run(text: str, runs: int, concurrency: int, api_key: str) -> list[dict]:
    from app.workers.handlers.id_converter_generation import _analyze_glossary_with_gemini

    sem = asyncio.Semaphore(concurrency)

    async def one(i: int) -> dict:
        async with sem:
            dropped: list[str] = []
            _DROPPED.set(dropped)
            try:
                entities, _usage = await _analyze_glossary_with_gemini(
                    text, None, api_key, source_facts=True, place_tags=True
                )
            except Exception as exc:  # message may carry the key; type only
                return {"run": i, "error": type(exc).__name__}
            return {"run": i, **_counts(entities), "dropped": dropped, "entities": entities}

    return list(await asyncio.gather(*(one(i) for i in range(runs))))


def _report(results: list[dict]) -> None:
    ok = [r for r in results if "error" not in r]
    print(f"\n{'run':>3}  {'char':>4} {'main':>4} {'loc':>4} {'item':>4}  items")
    for r in sorted(results, key=lambda x: x["run"]):
        if "error" in r:
            print(f"{r['run']:>3}  error: {r['error']}")
            continue
        print(f"{r['run']:>3}  {r['CHARACTER']:>4} {r['main']:>4} {r['LOCATION']:>4} {r['ITEM']:>4}  {', '.join(r['items'])}")
        if r["dropped"]:
            print(f"{'':>3}  dropped: {', '.join(r['dropped'])}")
    if not ok:
        return
    print(f"\nruns ok: {len(ok)}/{len(results)}")
    for key in ("CHARACTER", "main", "LOCATION", "ITEM"):
        vals = [r[key] for r in ok]
        print(f"  {key:<9} min {min(vals)}  median {statistics.median(vals)}  max {max(vals)}")
    zero_item = [r for r in ok if r["ITEM"] == 0]
    zero_main = [r for r in ok if r["main"] == 0]
    both = [r for r in zero_item if r["main"] == 0]
    print(f"  0 items: {len(zero_item)}/{len(ok)}   0 mains: {len(zero_main)}/{len(ok)}   both: {len(both)}")
    names = Counter(n for r in ok for n in r["items"])
    print("  item names across runs: " + ", ".join(f"{n} x{c}" for n, c in names.most_common()))


async def main(args: argparse.Namespace) -> int:
    from app.config import get_settings

    settings = get_settings()
    from app.workers.handlers.id_converter_generation import _glossary_template

    template = _glossary_template(True, True)
    print(f"Firestore project: {settings.firebase_project_id}")
    print(f"template {template.id}@{template.version}  model {settings.id_converter_llm_provider}/{settings.id_converter_llm_model}")

    texts = {}
    if args.text_file:
        # utf-8-sig: a BOM would otherwise reach the prompt as U+FEFF.
        text = Path(args.text_file).read_text(encoding="utf-8-sig")
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
        texts[digest] = text
        print(f"  {Path(args.text_file).name}: {len(text)} chars sha {digest}")
    for project_id in args.project or []:
        text, meta = await _load_source(project_id)
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
        texts[digest] = text
        print(f"  {project_id}: {len(text)} chars sha {digest}  file {meta['file']}  fileUri {meta['has_file_uri']}  stored {meta['stored_counts']}")
    if len(texts) != 1:
        print("  WARNING: source texts differ; probing the first only")
    text = next(iter(texts.values()))

    if args.dry_run:
        print(f"dry run: {args.runs} glossary calls planned, none made")
        return 0
    if not settings.gemini_api_key:
        print("GEMINI_API_KEY is not set")
        return 1

    _record_dropped()
    results = await _run(text, args.runs, args.concurrency, settings.gemini_api_key)
    _report(results)
    if args.out:
        Path(args.out).write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nwrote {args.out}")
    return 0


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env-file", default=None, help="dotenv to read settings from (e.g. sandbox/.env)")
    parser.add_argument("--project", action="append", help="project whose uploaded source text to probe")
    parser.add_argument("--text-file", default=None, help="local source text to probe instead of a project's S3 copy")
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--concurrency", type=int, default=3)
    parser.add_argument("--out", default=None)
    parser.add_argument("--dry-run", action="store_true", help="load and compare texts; no model call")
    args = parser.parse_args()
    if not args.project and not args.text_file:
        parser.error("give --project and/or --text-file")
    return args


if __name__ == "__main__":
    _args = _parse_args()
    if _args.env_file:
        # Before app.config is imported: process env outranks the .env pydantic-settings reads.
        from dotenv import load_dotenv

        if not load_dotenv(_args.env_file, override=True):
            raise SystemExit(f"--env-file {_args.env_file}: not found or empty")
    raise SystemExit(asyncio.run(main(_args)))
