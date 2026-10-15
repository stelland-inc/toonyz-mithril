#!/usr/bin/env python
"""
Read-only: what did Story Adaptation leave out at the start and end of the source?

For each job ID, loads the persisted scenes and the source text (S3 key first, else
inline — same order as the handler) and prints:
  - target duration, source length, coverage status/ratio as persisted
  - every scene in output order: hookType, adaptationAction, sceneTier, where its
    sourceExcerpt lands in the source (0-100%), and its compressionNote
  - the unquoted head (source start -> first located excerpt) and the unquoted tail
    (last located excerpt -> source end), each capped at HEAD_CHARS — the parts no
    scene quotes

Prints only; no writes. Runs where Firestore/S3 credentials are, e.g. on the worker:

    docker exec -i mithril-worker-1 python - <JOB_ID> [<JOB_ID> ...] \
        < scripts/diagnose_adaptation_head_gaps.py
"""

import asyncio
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))

from app.core import story_adaptation_coverage as coverage  # noqa: E402
from app.services.firestore import get_job_queue_service  # noqa: E402

HEAD_CHARS = 700


async def _source(job: dict) -> str:
    key = job.get("story_adaptation_text_s3_key")
    if key:
        try:
            from app.services.s3 import download_text_object
            text = await download_text_object(key)
            if text:
                return text
        except Exception as exc:
            print(f"  (S3 download failed: {exc})")
    return job.get("story_adaptation_text") or ""


async def _diagnose(job_id: str) -> None:
    service = get_job_queue_service()
    snap = await service.db.collection(service.COLLECTION).document(job_id).get()
    job = snap.to_dict() or {}
    print(f"\n=== {job_id}")
    if not job:
        print("  job not found")
        return
    result = job.get("story_adaptation_result") or {}
    scenes = result.get("adaptedScenes") or []
    source = unicodedata.normalize("NFKC", await _source(job))
    cov = result.get("coverage") or {}
    print(f"  target={job.get('target_duration')} mode={job.get('story_adaptation_mode')} "
          f"source_chars={len(source)} scenes={len(scenes)} "
          f"coverage={cov.get('status')} {100 * (cov.get('coveredRatio') or 0):.1f}%")
    if not source:
        print("  no source text")
        return

    norm_src, src_index = coverage.normalize_with_index(source)
    first_start = len(source)
    last_end = 0
    for i, scene in enumerate(scenes):
        excerpt = unicodedata.normalize("NFKC", coverage.scene_excerpt(scene))
        spans = coverage.locate_excerpt(norm_src, src_index, excerpt) if excerpt else []
        if spans:
            first_start = min(first_start, min(s for s, _ in spans))
            last_end = max(last_end, max(e for _, e in spans))
            where = ", ".join(f"{100 * s / len(source):.0f}%" for s, _ in spans)
        else:
            where = "unlocated" if excerpt else "no excerpt"
        print(f"  scene {i}: hook={scene.get('hookType')} action={scene.get('adaptationAction')} "
              f"tier={scene.get('sceneTier')} @ {where}")
        print(f"    title: {scene.get('sceneTitle')}")
        print(f"    excerpt: {excerpt[:120]}")
        print(f"    compressionNote: {scene.get('compressionNote')}")

    head = source[:min(first_start, HEAD_CHARS)]
    print(f"  --- unquoted head: 0-{100 * first_start / len(source):.0f}% "
          f"({first_start} chars), first {len(head)} shown ---")
    print("  " + head.replace("\n", "\n  "))

    tail = source[max(last_end, len(source) - HEAD_CHARS):]
    print(f"  --- unquoted tail: {100 * last_end / len(source):.0f}-100% "
          f"({len(source) - last_end} chars), last {len(tail)} shown ---")
    print("  " + tail.replace("\n", "\n  "))


async def main(job_ids: list[str]) -> None:
    for job_id in job_ids:
        await _diagnose(job_id)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: diagnose_adaptation_head_gaps.py <JOB_ID> [<JOB_ID> ...]")
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main(sys.argv[1:]))
