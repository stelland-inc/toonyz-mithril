#!/usr/bin/env python
"""
Phase 0 probe: tag real clips for generation risk, offline (#971, spec §5.1).

Reads storyboard clips with Direction Analysis from Firestore, tags each distinct effective video
prompt with the same `app/core/hard_scene.py` + `app/prompts/hard_scene.py` the pipeline will use,
and writes a CSV for the PD to mark correct / wrong / missed. WRITES NOTHING to Firestore.

The CSV and the DA export hold client novel text: keep them outside the repo, share them with the
PD and PM only, delete them after the measurement. Stdout carries counts and reasons, never quotes.

Clips file, one clip per line (blank lines and `#` comments ignored):
    project_id,part_index,scene_index,clip_index

Measures:
  M1  withheld rate by reason, split NSFW / non-NSFW
  M2  hash(TS assembly) == hash(Python port): run `--export-da`, then `npx tsx scripts/hard-scene-hash.ts`
  M3  hash(video job prompt) == hash(effective text), for clips that already have a video job
  M4  share of clips with a `backgroundId` (spec C2)
  M5  tokens and latency per batched call
  M6  flash vs pro: run twice with `--model flash` and `--model pro` on the same clips file

Paid LLM calls happen only with `--yes`. Without it the script reads, hashes, reports M2/M3/M4 and
prints how many calls a run would make.

Usage:
    python scripts/probe_hard_scene_tags.py --env-file sandbox/.env --clips clips.txt --export-da da.json
    python scripts/probe_hard_scene_tags.py --env-file sandbox/.env --clips clips.txt --model flash --csv flash.csv --yes
    python scripts/probe_hard_scene_tags.py --env-file sandbox/.env --clips clips.txt --model pro --csv pro.csv --yes
"""

import argparse
import asyncio
import csv
import json
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

# Allow importing from app/
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core.errors import ContentPolicyBlockedError
from app.core.hard_scene import (
    BLOCKED,
    CALL_FAILED,
    INVALID_RESPONSE,
    POLICY_M1,
    TextAssessment,
    effective_da_text,
    effective_texts,
    grade,
    parse_response,
    text_hash,
    validate,
)
from app.prompts.hard_scene import ACTIVE_HARD_SCENE_TAGGING_PROMPT, RESPONSE_SCHEMA, build_prompt

MODELS = {"flash": "gemini-3.5-flash-lite", "pro": "gemini-3.8-flash"}
VARIANTS = ("A", "B", "C", "D")
BLOCK_HINTS = ("safety", "blocked", "prohibited", "content policy")

CSV_FIELDS = [
    "project_id", "project_type", "nsfw", "part", "scene", "clip", "has_background", "text_hash",
    "variants", "status", "level", "codes", "quotes", "withheld_reason", "review_reasons", "model",
    "pd_correct_per_code", "pd_note",
]


@dataclass
class ClipRef:
    project_id: str
    part: int
    scene: int
    clip: int


@dataclass
class Item:
    key: str
    text: str
    digest: str
    refs: list[tuple[ClipRef, list[str]]] = field(default_factory=list)  # (clip, variants sharing this text)


@dataclass
class CallStat:
    clips: int
    seconds: float
    input_tokens: int
    output_tokens: int


def parse_clips_file(path: str) -> list[ClipRef]:
    refs = []
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) != 4:
            raise SystemExit(f"{path}:{number}: expected project_id,part_index,scene_index,clip_index")
        refs.append(ClipRef(parts[0], int(parts[1]), int(parts[2]), int(parts[3])))
    return refs


def is_nsfw(project_type: str) -> bool:
    return "nsfw" in (project_type or "").lower()


def withheld_reason_for(exc: Exception) -> str:
    """A refusal is `blocked`; every other failure is `call_failed` (R4). Never a level."""
    if isinstance(exc, ContentPolicyBlockedError) or any(h in str(exc).lower() for h in BLOCK_HINTS):
        return BLOCKED
    return CALL_FAILED


def chunks(items: list, size: int):
    for start in range(0, len(items), size):
        yield items[start:start + size]


def build_items(clips: list[tuple[ClipRef, dict]]) -> list[Item]:
    """One item per distinct effective text across the whole run: a beat clip gives one, a legacy clip up to four.

    `clips` holds (ref, storyboard clip doc); the text comes from the doc's `directionAnalysis`."""
    by_hash: dict[str, Item] = {}
    for ref, clip in clips:
        da = clip["directionAnalysis"]
        variant_hash = {v: text_hash(effective_da_text(da, v)) for v in VARIANTS}
        for digest, text in effective_texts(da).items():
            item = by_hash.setdefault(digest, Item(key=f"t{len(by_hash)}", text=text, digest=digest))
            item.refs.append((ref, [v for v in VARIANTS if variant_hash[v] == digest]))
    return list(by_hash.values())


async def tag_batch(batch: list[Item], model: str, api_key: str) -> tuple[dict[str, TextAssessment], CallStat]:
    """Tag one batch. Any failure withholds every text in it; nothing is ever trimmed to level 0."""
    from app.providers.llm.registry import get_llm_provider

    prompt = build_prompt([{"clip_key": i.key, "prompt": i.text} for i in batch])
    started = time.monotonic()
    try:
        raw, usage = await get_llm_provider("gemini").generate_structured(
            model, prompt, RESPONSE_SCHEMA, api_key=api_key, temperature=0.0,
            meta={"stage": "hard_scene_probe", "prompt_version": ACTIVE_HARD_SCENE_TAGGING_PROMPT.version},
        )
    except Exception as exc:  # noqa: BLE001 - every failure is a withheld reason, never a crash
        reason = withheld_reason_for(exc)
        print(f"  batch of {len(batch)} withheld: {reason} ({type(exc).__name__})")
        stat = CallStat(len(batch), time.monotonic() - started, 0, 0)
        return {i.key: TextAssessment.withheld(reason) for i in batch}, stat
    stat = CallStat(len(batch), time.monotonic() - started, usage.input_tokens, usage.output_tokens)

    parsed = parse_response(raw, [i.key for i in batch])
    out: dict[str, TextAssessment] = {}
    for item in batch:
        entry = parsed.get(item.key)
        if entry is None:
            out[item.key] = TextAssessment.withheld(INVALID_RESPONSE)
            continue
        validated = validate(entry, item.text)
        graded = grade(validated.codes, POLICY_M1) if validated.ok else grade([], POLICY_M1)
        out[item.key] = TextAssessment.from_result(validated, graded)
    return out, stat


async def fetch_clips(refs: list[ClipRef]) -> tuple[list[tuple[ClipRef, dict]], dict[str, str], list[ClipRef]]:
    """Returns ((ref, clip doc) with DA, project_type by project, refs that had no clip or no DA)."""
    from app.services.firestore import StoryboardService, get_job_queue_service

    db = get_job_queue_service().db
    storyboard = StoryboardService()
    types: dict[str, str] = {}
    cache: dict[tuple[str, int], dict[tuple[int, int], dict]] = {}
    found: list[tuple[ClipRef, dict]] = []
    missing: list[ClipRef] = []
    for ref in refs:
        if ref.project_id not in types:
            snap = await db.collection("projects").document(ref.project_id).get()
            types[ref.project_id] = (snap.to_dict() or {}).get("projectType") or "text-to-video"
        key = (ref.project_id, ref.part)
        if key not in cache:
            clips = await storyboard.get_all_clips(ref.project_id, ref.part)
            cache[key] = {(c["__scene_index"], c["__clip_index"]): c for c in clips}
        clip = cache[key].get((ref.scene, ref.clip))
        if not clip or not isinstance(clip.get("directionAnalysis"), dict) or not clip["directionAnalysis"]:
            missing.append(ref)
            continue
        found.append((ref, clip))
    return found, types, missing


async def video_job_hashes(project_ids: set[str]) -> dict[tuple[str, int, int, int], set[str]]:
    """Hashes of `job.prompt` per origin (project, part, scene, clip), for M3."""
    from app.services.firestore import get_job_queue_service

    service = get_job_queue_service()
    out: dict[tuple[str, int, int, int], set[str]] = {}
    for pid in project_ids:
        query = (
            service.db.collection(service.COLLECTION)
            .where("type", "==", "video")
            .where("project_id", "==", pid)
        )
        for doc in await query.get():
            data = doc.to_dict() or {}
            part, scene, clip = (data.get(f"origin_{n}_index") for n in ("part", "scene", "clip"))
            if None in (part, scene, clip) or not data.get("prompt"):
                continue
            out.setdefault((pid, part, scene, clip), set()).add(text_hash(data["prompt"]))
    return out


def pct(n: int, d: int) -> str:
    return f"{n}/{d} ({n / d:.1%})" if d else "0/0 (n/a)"


def write_export(path: str, clips: list[tuple[ClipRef, dict]]) -> None:
    rows = [
        {
            "clip_key": f"{r.project_id}/{r.part}/{r.scene}/{r.clip}",
            "da": c["directionAnalysis"],
            "python": {v: text_hash(effective_da_text(c["directionAnalysis"], v)) for v in VARIANTS},
        }
        for r, c in clips
    ]
    Path(path).write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote DA export ({len(rows)} clips) to {path}: run `npx tsx scripts/hard-scene-hash.ts {path}` for M2")


def write_csv(path: str, items: list[Item], results: dict[str, TextAssessment], types: dict[str, str],
              background: dict[tuple[str, int, int, int], bool], model: str) -> None:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for item in items:
            doc = results[item.key].to_doc()
            for ref, variants in item.refs:
                ptype = types[ref.project_id]
                writer.writerow({
                    "project_id": ref.project_id, "project_type": ptype, "nsfw": is_nsfw(ptype),
                    "part": ref.part, "scene": ref.scene, "clip": ref.clip,
                    "has_background": background[(ref.project_id, ref.part, ref.scene, ref.clip)],
                    "text_hash": item.digest, "variants": "".join(variants), "status": doc["status"],
                    "level": "" if doc["level"] is None else doc["level"], "codes": " ".join(doc["codes"]),
                    "quotes": " | ".join(f'{e["code"]}: {e["quote"]}' for e in doc["evidence"]),
                    "withheld_reason": doc.get("withheldReason", ""),
                    "review_reasons": " | ".join(doc["reviewReasons"]), "model": model,
                    "pd_correct_per_code": "", "pd_note": "",
                })
    print(f"Wrote {sum(len(i.refs) for i in items)} rows to {path}")


def report(items: list[Item], results: dict[str, TextAssessment], types: dict[str, str], stats: list[CallStat]) -> None:
    print("\nM1 withheld by reason (texts; NSFW / other)")
    totals: Counter = Counter()
    withheld: Counter = Counter()
    for item in items:
        res = results[item.key]
        for ref, _ in item.refs[:1]:  # a text shared by clips counts once, under its first clip
            group = "nsfw" if is_nsfw(types[ref.project_id]) else "other"
            totals[group] += 1
            if res.status == "withheld":
                withheld[(group, res.withheld_reason)] += 1
    for group in ("other", "nsfw"):
        n = sum(c for (g, _), c in withheld.items() if g == group)
        print(f"  {group}: withheld {pct(n, totals[group])}")
        for (g, reason), count in sorted(withheld.items()):
            if g == group:
                print(f"    {reason}: {count}")
    levels = Counter(r.level for r in results.values() if r.status == "assessed")
    codes = Counter(c for r in results.values() for c in r.codes)
    print(f"\nLevels (assessed texts): {dict(sorted(levels.items()))}")
    print(f"Codes: {dict(sorted(codes.items()))}  (precision comes from the PD's CSV marks)")
    if stats:
        in_tok = sum(s.input_tokens for s in stats)
        out_tok = sum(s.output_tokens for s in stats)
        secs = sorted(s.seconds for s in stats)
        print(f"\nM5 {len(stats)} calls, {in_tok} in / {out_tok} out tokens; "
              f"per call {in_tok // len(stats)} in / {out_tok // len(stats)} out; "
              f"latency p50 {secs[len(secs) // 2]:.1f}s, max {secs[-1]:.1f}s")


async def run(args) -> None:
    from app.config import get_settings

    settings = get_settings()
    refs = parse_clips_file(args.clips)
    clips, types, missing = await fetch_clips(refs)
    print(f"{len(refs)} clips listed, {len(clips)} with Direction Analysis, {len(missing)} without (not tagged)")
    if not clips:
        return

    background = {
        (r.project_id, r.part, r.scene, r.clip): bool(c.get("backgroundId")) for r, c in clips
    }
    print(f"M4 clips with a backgroundId: {pct(sum(background.values()), len(background))}")

    items = build_items(clips)
    print(f"{len(items)} distinct effective texts to tag")
    if args.export_da:
        write_export(args.export_da, clips)

    job_hashes = await video_job_hashes({r.project_id for r, _ in clips})
    with_job = matched = 0
    for ref, clip in clips:
        hashes = job_hashes.get((ref.project_id, ref.part, ref.scene, ref.clip))
        if not hashes:
            continue
        with_job += 1
        effective = set(effective_texts(clip["directionAnalysis"]))
        matched += int(bool(hashes & effective))
    print(f"M3 clips with a video job whose prompt hash matches an effective text: {pct(matched, with_job)}")

    batch_size = settings.hard_scene_max_clips_per_call
    calls = -(-len(items) // batch_size)
    model = MODELS[args.model]
    if not args.yes:
        print(f"\nDry run. A real run makes {calls} calls to {model} (batches of {batch_size}). Add --yes to pay for it.")
        return
    if not settings.gemini_api_key:
        raise SystemExit("GEMINI_API_KEY is empty in this env")

    results: dict[str, TextAssessment] = {}
    stats: list[CallStat] = []
    for number, batch in enumerate(chunks(items, batch_size), 1):
        print(f"call {number}/{calls} ({len(batch)} texts)")
        batch_results, stat = await tag_batch(batch, model, settings.gemini_api_key)
        results.update(batch_results)
        stats.append(stat)

    report(items, results, types, stats)
    if args.csv_path:
        write_csv(args.csv_path, items, results, types, background, model)


def main() -> None:
    parser = argparse.ArgumentParser(description="Tag real clips for generation risk, offline (read-only, #971).")
    parser.add_argument("--clips", required=True, help="File with project_id,part_index,scene_index,clip_index per line")
    parser.add_argument("--model", choices=sorted(MODELS), default="flash", help="flash or pro (M6)")
    parser.add_argument("--csv", dest="csv_path", default=None, help="Write one row per clip x text here (keep it outside the repo)")
    parser.add_argument("--export-da", default=None, help="Write DA docs + Python hashes for scripts/hard-scene-hash.ts (M2)")
    parser.add_argument("--yes", action="store_true", help="Make the paid LLM calls; without it the run is a dry run")
    parser.add_argument("--env-file", default=None, help="Read settings from this dotenv instead of .env (e.g. sandbox/.env)")
    args = parser.parse_args()

    if args.env_file:
        # Before anything imports app.config: get_settings() is lru_cached, and process env
        # outranks the `.env` file pydantic-settings reads, so these values win.
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    from app.config import get_settings

    print(f"Reading Firestore project: {get_settings().firebase_project_id} ({datetime.now(UTC):%Y-%m-%d})")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
