#!/usr/bin/env python
"""
Read-only audit: do scene frames (stage `image-gen`) get the character sheets they need,
and how many references does each image job carry? (#967)

User report: "scene frames don't seem to use their character sheet, and the images don't
match their image prompt."

Today the frontend picks sheets by searching the prompt text only (`matchSheetsForPrompt`),
labels them "Character: <name>" instead of the prompt's token, attaches up to 4 earlier
frames, and sends everything. The backend rejects more than 10 references. Nothing records
what was sent per frame, so the size of each problem is unknown. This script measures it.

Per image job:
  1. Join job -> frame (`imageGen/settings/frames/{frame_id}`) -> adaptation clip
     (`storyAdaptation/data/parts/part_N`, scene/clip by position) -> roster via
     `reference_binding.clip_roster`. Frames saved before `clipUid` have no other join.
  2. Load PropDesigner sheets (`propDesigner/settings/props` and the `propDesignerResult`
     array, category == "character"); legacy `characterSheet` only when there are none.
  3. Classify each reference URL: sheet / background / earlier_frame / other.
  4. Expected sheets = characters in the prompt (C_ tokens) plus the clip roster. A sheet
     that exists for one of them but whose URL was not sent is a miss:
       token_variant_miss  the prompt carries a token for that character
       plain_name          only the roster names it (the prompt has no token for it)
     Frames that cannot be joined to a clip are counted as `no_roster_join`; for those
     only the prompt-token check runs, so their miss count is a floor.

Reported: miss rate and split, references per job (p50/p95), earlier-frame share, jobs over
10, jobs failed with "Too many reference images", sheet references not labelled with the
sheet's token.

Usage:
    python scripts/audit_frame_references.py
    python scripts/audit_frame_references.py --days 30 --limit 2000 --csv refs.csv
    python scripts/audit_frame_references.py --project-id <PID> --verbose
    python scripts/audit_frame_references.py --env-file sandbox/.env   # sandbox Firestore
"""

import argparse
import asyncio
import csv
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

# Allow importing from app/
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core.reference_binding import clip_roster

JOB_TYPE = "image"
MAX_REFERENCES = 10  # providers/image/base.py max_reference_images

FIELDS = [
    "project_id", "status", "created_at", "frame_id", "scene_index", "clip_index", "prompt",
    "reference_urls", "reference_labels", "error_message",
]

# Mirror of STATE_TAGS / characterBaseKey in src/components/Mithril/shared/sheetMatching.ts.
# Keep in step with it: the audit must judge sheets the way the frontend matches them.
STATE_TAGS = {
    "PRESENT", "PAST", "FUTURE", "ADULT", "CHILD", "YOUNG", "OLD", "TEEN", "CONST", "BEFORE", "AFTER",
    "DEFAULT", "BASE", "REGRESSION", "REGRESSED", "FLASHBACK", "DREAM", "SOUL", "AWAKENED",
}
_TOKEN_RE = re.compile(r"[CIB]_[A-Za-z0-9가-힣]+(?:_[A-Za-z0-9가-힣]+)*")
_FALLBACK_LABEL = "Previous frame or character reference of the same story"

ROLES = ("sheet", "background", "earlier_frame", "other")
MISS_CAUSES = ("token_variant_miss", "plain_name")


def url_key(url: str) -> str:
    """Reference URLs carry a `?t=` cache-buster that the stored sheet URL lacks."""
    return url.split("?", 1)[0]


def character_base_key(token: str) -> str | None:
    """`C_설용호_ADULT_BEFORE_REGRESSION` -> `설용호`; non-character tokens -> None."""
    m = re.match(r"^C_(.+)$", re.split(r"[:：]", token)[0].strip(), re.IGNORECASE)
    if not m:
        return None
    kept: list[str] = []
    for part in (p for p in m.group(1).split("_") if p):
        if part.upper() in STATE_TAGS and kept:
            break
        kept.append(part)
    return "_".join(kept).upper() if kept else None


def character_tokens(prompt: str) -> list[str]:
    return list(dict.fromkeys(t for t in _TOKEN_RE.findall(prompt or "") if t.upper().startswith("C_")))


@dataclass
class Sheet:
    id: str
    name: str
    url: str

    @property
    def token(self) -> str:
        """The glossary token the frontend labels this sheet with (id, else name)."""
        return next((v for v in (self.id, self.name) if re.match(r"^[CIB]_", v, re.IGNORECASE)), "")

    @property
    def keys(self) -> set[str]:
        return {k for k in (character_base_key(self.id), character_base_key(self.name)) if k}


@dataclass
class Miss:
    key: str
    sheet_id: str
    cause: str


@dataclass
class JobRefs:
    total: int
    roles: Counter
    joined: bool  # False: no adaptation clip found for this frame
    misses: list[Miss] = field(default_factory=list)
    expected: int = 0  # distinct characters that have a sheet and were expected
    sheet_labels_off_token: int = 0
    sheet_refs: int = 0
    over_cap: bool = False
    too_many_error: bool = False


def classify_references(urls: list[str], labels: list[str], sheets: list[Sheet],
                        frame_urls: set[str]) -> list[str]:
    sheet_urls = {url_key(s.url) for s in sheets}
    frame_urls = {url_key(u) for u in frame_urls}
    roles = []
    for i, url in enumerate(urls):
        url = url_key(url)
        label = labels[i] if i < len(labels) else ""
        if url in sheet_urls:
            roles.append("sheet")
        elif label.startswith("Background:"):
            roles.append("background")
        elif url in frame_urls:
            roles.append("earlier_frame")
        else:
            roles.append("other")
    return roles


def evaluate_job_refs(job: dict, sheets: list[Sheet], frame_urls: set[str],
                      adapted_clip: dict | None) -> JobRefs:
    urls = [u for u in job.get("reference_urls") or [] if isinstance(u, str)]
    labels = [str(x) for x in job.get("reference_labels") or []]
    roles = classify_references(urls, labels, sheets, frame_urls)
    result = JobRefs(
        total=len(urls), roles=Counter(roles), joined=adapted_clip is not None,
        over_cap=len(urls) > MAX_REFERENCES,
        too_many_error="Too many reference images" in str(job.get("error_message") or ""),
    )

    sheet_by_url = {url_key(s.url): s for s in sheets}
    for i, role in enumerate(roles):
        if role != "sheet":
            continue
        result.sheet_refs += 1
        sheet = sheet_by_url[url_key(urls[i])]
        label = labels[i] if i < len(labels) else ""
        if not sheet.token or sheet.token not in label:
            result.sheet_labels_off_token += 1

    sent = {url_key(u) for u in urls}
    prompt_keys = {k: t for t in character_tokens(job.get("prompt") or "") if (k := character_base_key(t))}
    roster = clip_roster(adapted_clip) if adapted_clip else None
    roster_keys = {k: t for t in (roster or {}).get("characters", []) if (k := character_base_key(t))}

    seen: set[str] = set()
    for key in [*prompt_keys, *roster_keys]:
        if key in seen:
            continue
        seen.add(key)
        sheet = next((s for s in sheets if key in s.keys), None)
        if sheet is None:
            continue  # no sheet exists: FR7 territory (card warning), not an attachment miss
        result.expected += 1
        if url_key(sheet.url) in sent:
            continue
        result.misses.append(Miss(key, sheet.id, "token_variant_miss" if key in prompt_keys else "plain_name"))
    return result


# --------------------------------------------------------------------------- loading


def _ts(value) -> datetime | None:
    """Firestore Timestamp / datetime / ISO string. Job docs are written with
    `model_dump(mode="json")`, so `created_at` is usually an ISO string."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    return None


def _identity(name: str) -> str:
    return str(name).split(":", 1)[0].strip()


async def _fetch_jobs(project_id: str | None, since: datetime) -> list[dict]:
    from app.services.firestore import get_job_queue_service

    service = get_job_queue_service()
    query = service.db.collection(service.COLLECTION).where("type", "==", JOB_TYPE)
    if project_id:
        query = query.where("project_id", "==", project_id)
    jobs = []
    for doc in await query.select(FIELDS).get():
        data = doc.to_dict() or {}
        data["id"] = doc.id
        data["created_at"] = _ts(data.get("created_at"))
        # Undated jobs cannot be placed in the window; counting them would skew the numbers.
        if not data["created_at"] or data["created_at"] < since:
            continue
        if data.get("status") not in ("completed", "failed"):
            continue
        jobs.append(data)
    jobs.sort(key=lambda j: j["created_at"] or datetime.min.replace(tzinfo=UTC), reverse=True)
    return jobs


async def _load_sheets(db, project_id: str) -> list[Sheet]:
    ref = db.collection("projects").document(project_id)
    sheets: dict[str, Sheet] = {}

    async for doc in ref.collection("propDesigner").document("settings").collection("props").stream():
        d = doc.to_dict() or {}
        if d.get("category") == "character" and d.get("designSheetImageRef"):
            sheets[doc.id] = Sheet(doc.id, _identity(d.get("name", doc.id)), d["designSheetImageRef"])

    result = await ref.collection("mithril").document("propDesignerResult").get()
    for prop in ((result.to_dict() or {}).get("props") or []) if result.exists else []:
        if isinstance(prop, dict) and prop.get("category") == "character" and prop.get("designSheetImageRef"):
            pid = str(prop.get("id") or "")
            if pid and pid not in sheets:
                sheets[pid] = Sheet(pid, _identity(prop.get("name", pid)), prop["designSheetImageRef"])

    if not sheets:  # legacy CharacterSheetGenerator path
        async for doc in ref.collection("characterSheet").document("settings").collection("characters").stream():
            d = doc.to_dict() or {}
            url = d.get("masterSheetImageRef") or d.get("imageRef")
            if url:
                sheets[doc.id] = Sheet(doc.id, _identity(d.get("name", doc.id)), url)
    return list(sheets.values())


async def _load_frames(db, project_id: str) -> dict[str, dict]:
    frames = {}
    coll = db.collection("projects").document(project_id).collection("imageGen").document("settings").collection("frames")
    async for doc in coll.stream():
        frames[doc.id] = doc.to_dict() or {}
    return frames


async def _load_parts(db, project_id: str) -> dict[int, list]:
    base = db.collection("projects").document(project_id).collection("storyAdaptation").document("data")
    parts: dict[int, list] = {}
    async for doc in base.collection("parts").stream():
        d = doc.to_dict() or {}
        idx = d.get("partIndex")
        if idx is None and doc.id.startswith("part_") and doc.id[5:].isdigit():
            idx = int(doc.id[5:])
        if idx is not None:
            parts[int(idx)] = d.get("adaptedScenes") or []
    if not parts:  # legacy root document
        root = await base.get()
        if root.exists:
            d = root.to_dict() or {}
            parts[int(d.get("partIndex") or 0)] = d.get("adaptedScenes") or []
    return parts


def find_adapted_clip(parts: dict[int, list], frame: dict | None, job: dict) -> dict | None:
    """Storyboard scene N is adapted scene N (the storyboard handler may not add or merge
    scenes); the clip is joined by position. None when any step is missing."""
    part = int((frame or {}).get("partIndex") or 0)
    scene_i = (frame or {}).get("sceneIndex", job.get("scene_index"))
    clip_i = (frame or {}).get("clipIndex", job.get("clip_index"))
    scenes = parts.get(part) or []
    if not isinstance(scene_i, int) or not isinstance(clip_i, int) or not 0 <= scene_i < len(scenes):
        return None
    clips = (scenes[scene_i] or {}).get("clips") or []
    return clips[clip_i] if 0 <= clip_i < len(clips) and isinstance(clips[clip_i], dict) else None


# --------------------------------------------------------------------------- reporting


def _pct(n: int, d: int) -> str:
    return f"{100 * n / d:.1f}%" if d else "-"


def _percentile(values: list[int], q: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


def report(rows: list[dict]) -> None:
    refs = [r["refs"] for r in rows]
    n = len(refs)
    print(f"\nImage jobs evaluated: {n}")
    if not n:
        return

    totals = [r.total for r in refs]
    print("\nReferences per job")
    print(f"  p50 {_percentile(totals, 0.5)}   p95 {_percentile(totals, 0.95)}   max {max(totals)}")
    print(f"  over {MAX_REFERENCES}                      {sum(r.over_cap for r in refs)} ({_pct(sum(r.over_cap for r in refs), n)})")
    print(f"  failed 'Too many reference images' {sum(r.too_many_error for r in refs)}")
    all_roles = Counter()
    for r in refs:
        all_roles.update(r.roles)
    total_refs = sum(all_roles.values())
    for role in ROLES:
        print(f"  {role:<14} {all_roles[role]:>6} ({_pct(all_roles[role], total_refs)} of references)")
    with_prior = sum(1 for r in refs if r.roles["earlier_frame"])
    print(f"  jobs carrying an earlier frame  {with_prior} ({_pct(with_prior, n)})")

    joined = [r for r in refs if r.joined]
    print(f"\nRoster join: {len(joined)}/{n} jobs reached an adaptation clip "
          f"({n - len(joined)} are `no_roster_join`, prompt-token check only)")

    expecting = [r for r in refs if r.expected]
    missing = [r for r in refs if r.misses]
    print("\nCharacter sheets expected (character in prompt or roster, with a sheet in PropDesigner)")
    print(f"  jobs expecting >= 1 sheet       {len(expecting)} ({_pct(len(expecting), n)})")
    print(f"  jobs missing >= 1 of them       {len(missing)} ({_pct(len(missing), len(expecting))})  <- FR1")
    causes = Counter(m.cause for r in refs for m in r.misses)
    for cause in MISS_CAUSES:
        print(f"    {cause:<20} {causes[cause]:>5}")
    exp_total = sum(r.expected for r in refs)
    print(f"  sheet slots missed              {sum(causes.values())}/{exp_total} ({_pct(sum(causes.values()), exp_total)})")
    unjoined_miss = sum(1 for r in missing if not r.joined)
    print(f"  of the missing jobs, no_roster_join  {unjoined_miss}")

    sheet_refs = sum(r.sheet_refs for r in refs)
    off = sum(r.sheet_labels_off_token for r in refs)
    print(f"\nSheet references labelled without the sheet's id token  {off}/{sheet_refs} ({_pct(off, sheet_refs)})")

    by_project: dict[str, list[JobRefs]] = defaultdict(list)
    for r in rows:
        by_project[r["project_id"]].append(r["refs"])
    worst = sorted(by_project.items(), key=lambda kv: -sum(len(x.misses) for x in kv[1]))[:5]
    print("\nProjects with most missed sheet slots")
    for pid, items in worst:
        slots = sum(len(x.misses) for x in items)
        if slots:
            print(f"  {pid}: {slots} missed over {len(items)} job(s)")


def print_job(row: dict) -> None:
    r: JobRefs = row["refs"]
    miss = ", ".join(f"{m.sheet_id}({m.cause})" for m in r.misses) or "-"
    print(f"  project={row['project_id']} job={row['id']} refs={r.total} roles={dict(r.roles)} "
          f"joined={r.joined} missed={miss}")


# --------------------------------------------------------------------------- driver


async def audit(days: int, limit: int, project_id: str | None, csv_path: str | None, verbose: bool) -> None:
    from app.services.firestore import get_job_queue_service

    db = get_job_queue_service().db
    since = datetime.now(UTC) - timedelta(days=days)
    jobs = (await _fetch_jobs(project_id, since))[:limit]
    print(f"Fetched {len(jobs)} finished image job(s) in the last {days} day(s)")

    cache: dict[str, tuple[list[Sheet], dict[str, dict], dict[int, list]]] = {}
    rows: list[dict] = []
    for job in jobs:
        pid = job.get("project_id")
        if not pid:
            continue
        if pid not in cache:
            try:
                cache[pid] = (await _load_sheets(db, pid), await _load_frames(db, pid), await _load_parts(db, pid))
            except Exception as exc:
                print(f"  [warn] {pid}: project data not loadable ({exc})", file=sys.stderr)
                cache[pid] = ([], {}, {})
        sheets, frames, parts = cache[pid]
        frame = frames.get(job.get("frame_id") or "")
        frame_urls = {f.get("imageRef") for fid, f in frames.items() if fid != job.get("frame_id") and f.get("imageRef")}
        clip = find_adapted_clip(parts, frame, job)
        rows.append({"id": job["id"], "project_id": pid, "status": job.get("status"),
                     "refs": evaluate_job_refs(job, sheets, frame_urls, clip)})

    report(rows)
    if verbose:
        print("\nAll jobs")
        for row in rows:
            print_job(row)

    if csv_path and rows:
        cols = ["id", "project_id", "status", "references", "sheet", "background", "earlier_frame", "other",
                "over_cap", "too_many_error", "joined", "expected", "missed", "token_variant_miss",
                "plain_name", "sheet_labels_off_token"]
        with open(csv_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=cols)
            writer.writeheader()
            for row in rows:
                r: JobRefs = row["refs"]
                causes = Counter(m.cause for m in r.misses)
                writer.writerow({
                    "id": row["id"], "project_id": row["project_id"], "status": row["status"],
                    "references": r.total, **{role: r.roles[role] for role in ROLES},
                    "over_cap": r.over_cap, "too_many_error": r.too_many_error, "joined": r.joined,
                    "expected": r.expected, "missed": len(r.misses),
                    "token_variant_miss": causes["token_variant_miss"], "plain_name": causes["plain_name"],
                    "sheet_labels_off_token": r.sheet_labels_off_token,
                })
        print(f"\nWrote {len(rows)} row(s) to {csv_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit scene-frame reference images (read-only).")
    parser.add_argument("--days", type=int, default=30, help="Look-back window in days (default: 30)")
    parser.add_argument("--limit", type=int, default=2000, help="Max newest jobs to evaluate (default: 2000)")
    parser.add_argument("--project-id", default=None, help="Limit to a single project (default: all)")
    parser.add_argument("--csv", dest="csv_path", default=None, help="Also write one row per job to this CSV")
    parser.add_argument("--verbose", action="store_true", help="Detail every job")
    parser.add_argument("--env-file", default=None,
                        help="Read Firestore settings from this dotenv instead of .env (e.g. sandbox/.env)")
    args = parser.parse_args()

    if args.env_file:
        # Before anything imports app.config: get_settings() is lru_cached, and process env
        # outranks the `.env` file pydantic-settings reads, so these values win.
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    from app.config import get_settings

    print(f"Reading Firestore project: {get_settings().firebase_project_id}")
    # Sheet names are Korean; the default Windows console codec cannot print them.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    asyncio.run(audit(args.days, args.limit, args.project_id, args.csv_path, args.verbose))


if __name__ == "__main__":
    main()
