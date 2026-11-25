#!/usr/bin/env python
"""
Read-only inspection of series for the Phase 3 Part A choice. Never writes, never calls an AI provider.

For each series (by ID, or found by name / IP code), it counts:
- the Character Bible: master characters, their fixed facts and items, relationships, identity sheets
  (base and variant), voices set on masters, episode overrides;
- the series profiles: Voice Bible profiles (and how many are approved), the RC3 voice cast,
  relationship and identity-state profiles, the place and character registries;
- the episode projects (``projects.seriesId``): type, episode number, predecessor, RC3 runs,
  glossary size, drawn character and background sheets, and the source text: its length, the
  episode its header names, the reference episode it matches best (``--reference-dir``), and
  any other project of the series whose text is a near copy (an "episode 2" that is episode 1).

Safety: Firestore writes (set, update, delete, create, batches, bulk writers, transactions) raise
inside this process. S3 is read only with ``--s3`` (GetObject on an RC3 run's source key). The
credentials are read from ``--env-file`` and never printed.

Usage (from mithril-backend/):
    python scripts/inspect_series_readonly.py --env-file /secrets/prod.env \\
        --find-name "이번 생은" --find-name THIS_LIFE --find-name 사방신 \\
        --series 5UlDEO6Dkz26OethszQw --reference-dir /refs --out /tmp/series_report.json
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

SHINGLE = 8
NEAR_COPY = 0.8
_HEADER = re.compile(r"(\d{1,3})\s*화")


# --- pure helpers (tested) -----------------------------------------------------------------


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def shingles(text: str, size: int = SHINGLE) -> set[str]:
    t = _norm(text)
    # Every offset: a sampled step would not line up between two texts that start differently.
    return {t[i:i + size] for i in range(0, max(0, len(t) - size + 1))}


def header_episode(text: str) -> int | None:
    """The episode number the text names near its start (``2화``), or None."""
    match = _HEADER.search((text or "")[:400])
    return int(match.group(1)) if match else None


def coverage(text: str, references: dict[str, set[str]], floor: float = 0.3) -> dict[str, float]:
    """How much of each reference episode the text contains (``|ref ∩ text| / |ref|``), above
    ``floor``. A project holding episodes 1 and 2 covers both; an episode-2 project covers only 2."""
    own = shingles(text)
    out = {name: round(len(ref & own) / len(ref), 3) for name, ref in references.items() if ref}
    return dict(sorted(((n, s) for n, s in out.items() if s >= floor), key=lambda kv: -kv[1]))


def jaccard(a: set[str], b: set[str]) -> float:
    return round(len(a & b) / len(a | b), 3) if a and b else 0.0


def near_copies(texts: dict[str, str]) -> list[dict[str, Any]]:
    """Pairs of projects whose texts are near-equal both ways (Jaccard ≥ ``NEAR_COPY``)."""
    keys = {pid: shingles(t) for pid, t in texts.items() if t}
    ids = sorted(keys)
    out = []
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            score = jaccard(keys[a], keys[b])
            if score >= NEAR_COPY:
                out.append({"a": a, "b": b, "jaccard": score})
    return out


def bible_counts(masters: list[dict[str, Any]], overrides: int) -> dict[str, Any]:
    facts = items = relations = sheets = variants = voices = 0
    evidence: Counter[str] = Counter()
    for m in masters:
        attributes = m.get("fixedAttributes") or m.get("fixed_attributes") or []
        facts += len(attributes)
        evidence.update(str(a.get("evidenceStatus") or "unknown") for a in attributes if isinstance(a, dict))
        items += len(m.get("items") or [])
        relations += len(m.get("relationships") or [])
        sheets += 1 if m.get("identitySheetRef") else 0
        variants += len(m.get("variantIdentitySheets") or {})
        voices += 1 if m.get("voiceId") else 0
    return {"masters": len(masters), "bibleEntries": facts + items, "facts": facts, "items": items,
            "relationships": relations, "identitySheets": sheets, "variantSheets": variants,
            "mastersWithVoice": voices, "episodeOverrides": overrides, "factEvidence": dict(evidence)}


# --- I/O (read only) -----------------------------------------------------------------------


def _refuse(*_a: Any, **_k: Any) -> Any:
    raise RuntimeError("read-only inspection: writes are disabled in this process")


def readonly_client(env_file: Path):
    from dotenv import dotenv_values
    from google.cloud import firestore
    from google.cloud.firestore_v1 import document
    from google.oauth2 import service_account

    env = dotenv_values(env_file)
    raw = (env.get("FIREBASE_SERVICE_ACCOUNT_JSON") or "").strip()
    if not raw:
        raise SystemExit(f"FIREBASE_SERVICE_ACCOUNT_JSON is empty in {env_file}")
    info = json.loads(raw if raw.startswith("{") else base64.b64decode(raw).decode("utf-8"))
    project = (env.get("FIREBASE_PROJECT_ID") or info.get("project_id") or "").strip()
    for name in ("set", "update", "delete", "create"):
        setattr(document.DocumentReference, name, _refuse)
    client = firestore.Client(project=project, credentials=service_account.Credentials.from_service_account_info(info))
    for name in ("batch", "bulk_writer", "transaction"):
        setattr(client, name, _refuse)
    return client, project, env


def _docs(query) -> list[Any]:
    return list(query.stream())


def _project_text(db, pid: str) -> str:
    chapter = db.collection("projects").document(pid).collection("chapter").document("data").get()
    text = ((chapter.to_dict() or {}).get("content") if chapter.exists else "") or ""
    if not text:
        splits = db.collection("projects").document(pid).collection("storySplits").document("data").get()
        parts = ((splits.to_dict() or {}).get("parts") if splits.exists else None) or []
        text = "\n".join(str(p.get("text") or "") for p in parts if isinstance(p, dict))
    return text


def _rc3_text(db, pid: str, s3: Any, bucket: str) -> str:
    if s3 is None:
        return ""
    for run in db.collection("projects").document(pid).collection("rc3Runs").limit(5).stream():
        key = ((run.to_dict() or {}).get("source") or {}).get("s3Key")
        if key:
            try:
                return s3.get_object(Bucket=bucket, Key=key)["Body"].read().decode("utf-8", "replace")
            except Exception:
                return ""
    return ""


def inspect_series(db, sid: str, references: dict[str, set[str]], s3: Any, bucket: str) -> dict[str, Any]:
    series_ref = db.collection("series").document(sid)
    series = series_ref.get()
    data = series.to_dict() or {}
    masters_snap = _docs(db.collection("characterMasters").document(sid).collection("characters"))
    masters = [d.to_dict() or {} for d in masters_snap]
    overrides = sum(len(_docs(d.reference.collection("episodeOverrides"))) for d in masters_snap)
    voice = [d.to_dict() or {} for d in _docs(series_ref.collection("voiceBible"))]
    profiles = {name: len(_docs(series_ref.collection(name))) for name in ("rc3VoiceCast", "relationships", "identityStates")}
    registries = {}
    for name in ("characterRegistry", "placeRegistry", "locationRegistry"):
        doc = series_ref.collection(name).document("map").get()
        registries[name] = len((doc.to_dict() or {}).get("names") or (doc.to_dict() or {}).get("slugs") or {}) if doc.exists else 0
    from google.cloud.firestore_v1.base_query import FieldFilter

    projects = _docs(db.collection("projects").where(filter=FieldFilter("seriesId", "==", sid)))
    episodes, near = episode_rows(db, projects, references, s3, bucket)
    return {
        "seriesId": sid, "exists": series.exists, "name": data.get("name") or data.get("title"),
        "ipCode": data.get("ipCode"), "projectType": data.get("projectType"),
        "bible": bible_counts(masters, overrides),
        "masterNames": [m.get("name") for m in masters][:30],
        "voiceBible": {"profiles": len(voice), "approved": sum(1 for v in voice if v.get("status") == "approved")},
        "profiles": profiles, "registries": registries,
        "episodes": episodes, "nearCopies": near,
    }


def projects_by_prefix(db, prefixes: list[str]) -> list[Any]:
    """Projects whose name starts with one of ``prefixes`` (a range query on ``name``)."""
    from google.cloud.firestore_v1.base_query import FieldFilter

    out = {}
    for prefix in prefixes:
        query = (db.collection("projects").where(filter=FieldFilter("name", ">=", prefix))
                 .where(filter=FieldFilter("name", "<", prefix + "")))
        for snap in query.stream():
            out[snap.id] = snap
    return list(out.values())


def episode_rows(db, projects: list[Any], references: dict[str, set[str]], s3: Any, bucket: str):
    episodes, texts = [], {}
    for snap in projects:
        p = snap.to_dict() or {}
        ref = snap.reference
        glossary = (ref.collection("idConverter").document("data").get().to_dict() or {}).get("glossary") or []
        props = _docs(ref.collection("propDesigner").document("settings").collection("props"))
        backgrounds = _docs(ref.collection("bgSheet").document("settings").collection("backgrounds"))
        text = _project_text(db, snap.id) or _rc3_text(db, snap.id, s3, bucket)
        texts[snap.id] = text
        covered = coverage(text, references) if references and text else {}
        episodes.append({
            "id": snap.id, "name": p.get("name"), "type": p.get("projectType"), "episode": p.get("episodeNumber"),
            "predecessor": p.get("predecessorId"), "rc3Runs": len(_docs(ref.collection("rc3Runs").limit(20))),
            "glossaryEntities": len(glossary),
            "characterSheets": sum(1 for d in props if (d.to_dict() or {}).get("category") == "character"
                                   and (d.to_dict() or {}).get("designSheetImageRef")),
            "backgroundSheets": sum(1 for d in backgrounds
                                    if any(isinstance(a, dict) and a.get("imageRef") for a in (d.to_dict() or {}).get("angles") or [])),
            "sourceChars": len(text), "headerEpisode": header_episode(text),
            "covers": covered, "seriesId": p.get("seriesId"),
        })
    ordered = sorted(episodes, key=lambda e: (e["episode"] is None, e["episode"] or 0, str(e["name"])))
    return ordered, near_copies(texts)


def find_series(db, needles: list[str]) -> dict[str, str]:
    out = {}
    lowered = [n.lower() for n in needles]
    for snap in db.collection("series").stream():
        d = snap.to_dict() or {}
        hay = " ".join(str(d.get(k) or "") for k in ("name", "title", "ipCode")).lower()
        if any(n in hay or n == snap.id.lower() for n in lowered):
            out[snap.id] = d.get("name") or d.get("title") or ""
    for ref in db.collection("characterMasters").list_documents():
        if any(n == ref.id.lower() for n in lowered):
            out.setdefault(ref.id, "")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only series inspection (no writes, no AI calls).")
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--series", action="append", default=[])
    parser.add_argument("--find-name", action="append", default=[])
    parser.add_argument("--project-prefix", action="append", default=[],
                        help="also inspect projects whose name starts with this, in a series or not")
    parser.add_argument("--reference-dir", type=Path, help="local episode texts (*.txt) to match against")
    parser.add_argument("--s3", action="store_true", help="read an RC3 run's source text from S3 (GetObject only)")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    db, project, env = readonly_client(args.env_file)
    print(f"[READ ONLY] firestore project: {project}")
    references = {}
    if args.reference_dir:
        for path in sorted(args.reference_dir.glob("*.txt")):
            references[path.name] = shingles(path.read_text(encoding="utf-8", errors="replace"))
    s3 = None
    if args.s3:
        import boto3

        s3 = boto3.client("s3", aws_access_key_id=env.get("AWS_ACCESS_KEY_ID"),
                          aws_secret_access_key=env.get("AWS_SECRET_ACCESS_KEY"),
                          region_name=env.get("AWS_REGION") or "ap-northeast-2")
    found = find_series(db, args.find_name) if args.find_name else {}
    print("series found by name:", json.dumps(found, ensure_ascii=False))
    ids = list(dict.fromkeys([*args.series, *found]))
    report = {"project": project, "series": [inspect_series(db, sid, references, s3, env.get("VIDEOS_BUCKET") or "")
                                             for sid in ids]}
    if args.project_prefix:
        rows, near = episode_rows(db, projects_by_prefix(db, args.project_prefix), references, s3,
                                  env.get("VIDEOS_BUCKET") or "")
        report["byPrefix"] = {"prefixes": args.project_prefix, "projects": rows, "nearCopies": near}
    for s in report["series"]:
        print(json.dumps({k: s[k] for k in ("seriesId", "exists", "name", "ipCode", "bible", "voiceBible", "profiles")},
                         ensure_ascii=False))
        for e in s["episodes"]:
            print("   ", json.dumps(e, ensure_ascii=False))
        print("    near copies:", s["nearCopies"])
    if "byPrefix" in report:
        print("projects by name prefix:", report["byPrefix"]["prefixes"])
        for e in report["byPrefix"]["projects"]:
            print("   ", json.dumps(e, ensure_ascii=False))
        print("    near copies:", report["byPrefix"]["nearCopies"])
    if args.out:
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
