#!/usr/bin/env python
"""
Audit P3.2: cross-episode evaluation of one series (read only, no provider calls).

For every entity two or more episodes use (the W2 identity index), it reports:
- **identity similarity** between consecutive episodes' character sheets. Faces are compared with
  the local face embedder when `--embed` is given and a backend is staged; otherwise only identical
  images count;
- **place reuse** of background sheets;
- **voice continuity** through the series' Voice Bible.

Usage:
    python scripts/rc3_series_eval.py --env-file sandbox/.env --project P [--embed] [--out report.json]
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))


async def run(project_id: str, embed: bool) -> dict:
    from app.core import rc3_series_eval
    from app.services import rc3_series_assets
    from app.services.firestore import get_rc3_run_service

    runs = get_rc3_run_service()
    index = await runs.entity_index(project_id)
    if not index:
        return {"error": "the project is not in a series"}
    projects = list(index.get("projects") or [])
    sheets = {p: await rc3_series_assets._sheets(runs, p) for p in projects}
    profiles = await runs.list_voice_profiles(project_id)
    embeddings: dict = {}
    if embed:
        from app.core.rc3_series_assets import sheet_index
        from app.services.local_embeddings import embed_face_from_url

        keys = rc3_series_eval.recurring(index)
        for key, used in keys.items():
            if not key.startswith("C:"):
                continue
            for project, ids in used.items():
                for entity_id in ids:
                    sheet = sheet_index(sheets.get(project) or {}).get(entity_id)
                    if sheet and sheet["imageRef"] not in embeddings:
                        embeddings[sheet["imageRef"]] = await embed_face_from_url(sheet["imageRef"])
    report = rc3_series_eval.evaluate(index, sheets, profiles, embeddings)
    report["seriesId"] = index.get("seriesId")
    report["embedded"] = sum(1 for v in embeddings.values() if v)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="RC3 cross-episode evaluation (read only).")
    parser.add_argument("--env-file")
    parser.add_argument("--project", required=True, help="any project of the series")
    parser.add_argument("--embed", action="store_true", help="compare faces with the local embedder")
    parser.add_argument("--out")
    args = parser.parse_args()
    if args.env_file:
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    report = asyncio.run(run(args.project, args.embed))
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print(json.dumps(report.get("summary", report), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
