#!/usr/bin/env python
"""
One-way seed copy: prod Firestore + S3 media -> character-consistency sandbox.

Run from a developer machine, never from the sandbox VM: this is the only process that
ever holds prod credentials and sandbox credentials at the same time, and the VM must
never hold prod ones. Prod is only read. Nothing is ever written to prod.

What gets copied
    --project PID   projects/{PID} and every subcollection under it, recursively.
    --series SID    series/{SID}, characterMasters/{SID}, seriesVideoGuides/{SID},
                    each recursively. Add --with-series-projects to also copy every
                    project whose `seriesId` is SID.

    Job-queue collections, mithrilUsers, credits and everything else top-level are
    NOT copied. Create the sandbox admin user by hand.

What gets rewritten on the way
    * Media URLs. Any string holding a prod media URL (the prod CloudFront domain,
      or a virtual-hosted / path-style S3 URL of a prod bucket) is rewritten to
      https://{sandbox CLOUDFRONT_DOMAIN}/{key}, and the object is copied into the
      sandbox bucket under the SAME key. Keys are kept so frontend prefix listings
      (`mithril/{projectId}/...`) still work. Query strings are dropped: they are
      cache-busters or prod presign signatures, useless either way.
    * Secrets. Fields named like `*ApiKey`, `*api_key`, `*secret`, `*password*` are
      dropped, so user-supplied provider keys stored on project docs stay in prod.
    * DocumentReference values are re-pointed at the sandbox database.
    * --owner-id replaces `ownerId` on copied project docs (sandbox users have
      different ids; admins see every project regardless).

Not handled: a bare S3 key stored without a URL (e.g. an `s3Key` field). It is copied
as a string, but its object is not. Such fields show up as 404s in the sandbox.

Credentials
    --prod-env     (default: mithril-backend/.env)          prod values
    --sandbox-env  (default: mithril-backend/sandbox/.env)  sandbox values
    Both read FIREBASE_PROJECT_ID, FIREBASE_SERVICE_ACCOUNT_JSON, AWS_ACCESS_KEY_ID,
    AWS_SECRET_ACCESS_KEY, AWS_REGION, VIDEOS_BUCKET, PICTURES_BUCKET, CLOUDFRONT_DOMAIN.

Idempotent: docs are overwritten with the same content; media already present in the
sandbox bucket is skipped (pass --overwrite-media to recopy).

Dry-run by default: reads prod, prints what it WOULD write, touches nothing in the
sandbox. Pass --apply to write.

Usage (from mithril-backend/):
    python -m sandbox.seed_copy --series this-life --with-series-projects
    python -m sandbox.seed_copy --series this-life --with-series-projects --apply
    python -m sandbox.seed_copy --project abc123 --skip-video --apply
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote

# House scripts print unicode; Windows consoles default to cp1252.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from sandbox.guard import PROD_FIREBASE_PROJECT_ID

# Frontend-only bucket (NEXT_PUBLIC_WEBTOONS_S3); the backend .env does not name it.
EXTRA_PROD_BUCKETS = ("toonyzwebtoonsbucket",)

SECRET_FIELD_RE = re.compile(r"(api_?key|secret|password(_?hash)?)$", re.IGNORECASE)

VIDEO_EXTENSIONS = (".mp4", ".mov", ".webm", ".m4v", ".mkv")

_KEY_CHARS = r"[^\s\"'<>)?#]+"
_QUERY_CHARS = r"(?:[?#][^\s\"'<>)]*)?"


# --------------------------------------------------------------------------- config


@dataclass(frozen=True)
class Side:
    """One deploy's worth of connection settings, read from a .env file."""

    firebase_project_id: str
    service_account_json: str
    aws_access_key_id: str
    aws_secret_access_key: str
    aws_region: str
    videos_bucket: str
    pictures_bucket: str
    cloudfront_domain: str

    @classmethod
    def from_env_file(cls, path: Path) -> Side:
        from dotenv import dotenv_values

        if not path.is_file():
            raise SystemExit(f"env file not found: {path}")
        env = dotenv_values(path)

        def get(name: str, default: str = "") -> str:
            return (env.get(name) or default).strip()

        return cls(
            firebase_project_id=get("FIREBASE_PROJECT_ID"),
            service_account_json=get("FIREBASE_SERVICE_ACCOUNT_JSON"),
            aws_access_key_id=get("AWS_ACCESS_KEY_ID"),
            aws_secret_access_key=get("AWS_SECRET_ACCESS_KEY"),
            aws_region=get("AWS_REGION", "ap-northeast-2"),
            videos_bucket=get("VIDEOS_BUCKET"),
            pictures_bucket=get("PICTURES_BUCKET"),
            cloudfront_domain=get("CLOUDFRONT_DOMAIN"),
        )

    def service_account_info(self) -> dict:
        value = self.service_account_json
        if not value:
            raise SystemExit(f"FIREBASE_SERVICE_ACCOUNT_JSON empty for {self.firebase_project_id}")
        if value.startswith("{"):
            return json.loads(value)
        return json.loads(base64.b64decode(value).decode("utf-8"))


def check_sides(prod: Side, sandbox: Side) -> None:
    """Refuse any configuration where the write side could be prod."""
    problems: list[str] = []
    if not sandbox.firebase_project_id:
        problems.append("sandbox FIREBASE_PROJECT_ID is empty")
    if sandbox.firebase_project_id in (PROD_FIREBASE_PROJECT_ID, prod.firebase_project_id):
        problems.append(f"sandbox FIREBASE_PROJECT_ID is prod ({sandbox.firebase_project_id})")
    sa_project = sandbox.service_account_info().get("project_id")
    if sa_project != sandbox.firebase_project_id:
        problems.append(
            f"sandbox service account belongs to {sa_project!r}, "
            f"not {sandbox.firebase_project_id!r}"
        )
    prod_buckets = {prod.videos_bucket, prod.pictures_bucket, *EXTRA_PROD_BUCKETS} - {""}
    if not sandbox.videos_bucket:
        problems.append("sandbox VIDEOS_BUCKET is empty")
    if sandbox.videos_bucket in prod_buckets:
        problems.append(f"sandbox VIDEOS_BUCKET is a prod bucket ({sandbox.videos_bucket})")
    if not sandbox.cloudfront_domain or sandbox.cloudfront_domain == prod.cloudfront_domain:
        problems.append("sandbox CLOUDFRONT_DOMAIN is empty or equals prod's")
    if sandbox.aws_access_key_id and sandbox.aws_access_key_id == prod.aws_access_key_id:
        problems.append("sandbox AWS_ACCESS_KEY_ID equals prod's; use the mithril-sandbox IAM user")
    if problems:
        raise SystemExit("refusing to run:\n  - " + "\n  - ".join(problems))


# ---------------------------------------------------------------------- URL rewrite


class UrlRewriter:
    """Finds prod media URLs in strings, rewrites them to the sandbox CDN, and records
    which (bucket, key) objects need copying."""

    def __init__(self, prod: Side, sandbox_cdn: str) -> None:
        self.sandbox_cdn = sandbox_cdn
        buckets = [b for b in (prod.videos_bucket, prod.pictures_bucket, *EXTRA_PROD_BUCKETS) if b]
        self.source_buckets = tuple(dict.fromkeys(buckets))
        region = re.escape(prod.aws_region)

        # host -> bucket. The prod CloudFront distribution fronts the videos bucket
        # (backend writes all media there); copy_object() falls back across every
        # source bucket on a miss, so a wrong guess here costs a retry, not an object.
        self._host_bucket: dict[str, str] = {}
        if prod.cloudfront_domain:
            self._host_bucket[prod.cloudfront_domain.lower()] = prod.videos_bucket
        for bucket in self.source_buckets:
            self._host_bucket[f"{bucket}.s3.{prod.aws_region}.amazonaws.com"] = bucket
            self._host_bucket[f"{bucket}.s3.amazonaws.com"] = bucket

        virtual_hosts = "|".join(re.escape(h) for h in self._host_bucket)
        path_buckets = "|".join(re.escape(b) for b in self.source_buckets)
        self._virtual_re = re.compile(
            rf"https?://(?P<host>{virtual_hosts})/(?P<key>{_KEY_CHARS}){_QUERY_CHARS}",
            re.IGNORECASE,
        )
        self._path_re = re.compile(
            rf"https?://s3(?:\.{region})?\.amazonaws\.com/(?P<bucket>{path_buckets})/"
            rf"(?P<key>{_KEY_CHARS}){_QUERY_CHARS}",
            re.IGNORECASE,
        )
        self.objects: set[tuple[str, str]] = set()
        self.urls_rewritten = 0

    def _replace(self, bucket: str, encoded_key: str) -> str:
        self.objects.add((bucket, unquote(encoded_key)))
        self.urls_rewritten += 1
        return f"https://{self.sandbox_cdn}/{encoded_key}"

    def rewrite(self, value: str) -> str:
        if "amazonaws.com" not in value and not any(h in value for h in self._host_bucket):
            return value
        value = self._virtual_re.sub(
            lambda m: self._replace(self._host_bucket[m["host"].lower()], m["key"]), value
        )
        return self._path_re.sub(lambda m: self._replace(m["bucket"], m["key"]), value)


# ----------------------------------------------------------------- doc transform


@dataclass
class Stats:
    docs: int = 0
    secret_fields_dropped: list[str] = field(default_factory=list)


def transform(value: Any, *, rewriter: UrlRewriter, dst_db: Any, stats: Stats, path: str) -> Any:
    """Deep-copy a Firestore value for the sandbox: rewrite media URLs, drop secret
    fields, re-point DocumentReferences. Timestamps, GeoPoints and bytes pass through."""
    from google.cloud.firestore_v1.base_document import BaseDocumentReference

    if isinstance(value, str):
        return rewriter.rewrite(value)
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if SECRET_FIELD_RE.search(str(k)):
                stats.secret_fields_dropped.append(f"{path}.{k}")
                continue
            out[k] = transform(v, rewriter=rewriter, dst_db=dst_db, stats=stats, path=f"{path}.{k}")
        return out
    if isinstance(value, list):
        return [
            transform(v, rewriter=rewriter, dst_db=dst_db, stats=stats, path=f"{path}[{i}]")
            for i, v in enumerate(value)
        ]
    if isinstance(value, BaseDocumentReference):
        return dst_db.document(value.path) if dst_db is not None else value
    return value


# ------------------------------------------------------------------- Firestore


def firestore_client(side: Side):
    from google.cloud import firestore
    from google.oauth2 import service_account

    creds = service_account.Credentials.from_service_account_info(side.service_account_info())
    return firestore.Client(project=side.firebase_project_id, credentials=creds)


def walk(doc_ref) -> Iterator[tuple[Any, dict]]:
    """Yield (ref, data) for a document and every document beneath it. A path segment
    with subcollections but no document of its own (common: `characterMasters/{sid}`,
    `projects/{pid}/propDesigner/settings`) is traversed but not yielded."""
    snap = doc_ref.get()
    if snap.exists:
        yield doc_ref, snap.to_dict() or {}
    for sub in doc_ref.collections():
        for child in sub.list_documents():
            yield from walk(child)


def root_refs(src_db, args) -> list:
    refs = [src_db.collection("projects").document(pid) for pid in args.project]
    for sid in args.series:
        refs.append(src_db.collection("series").document(sid))
        refs.append(src_db.collection("characterMasters").document(sid))
        refs.append(src_db.collection("seriesVideoGuides").document(sid))
        if args.with_series_projects:
            from google.cloud.firestore_v1.base_query import FieldFilter

            query = src_db.collection("projects").where(filter=FieldFilter("seriesId", "==", sid))
            refs.extend(snap.reference for snap in query.stream())
    unique = {ref.path: ref for ref in refs}
    return list(unique.values())


# ------------------------------------------------------------------------- S3


def s3_client(side: Side):
    import boto3

    return boto3.client(
        "s3",
        region_name=side.aws_region,
        aws_access_key_id=side.aws_access_key_id or None,
        aws_secret_access_key=side.aws_secret_access_key or None,
    )


def _is_missing(err: Exception) -> bool:
    code = getattr(err, "response", {}).get("Error", {}).get("Code", "")
    return code in ("404", "NoSuchKey", "NotFound")


def copy_object(src_s3, dst_s3, bucket: str, key: str, *, source_buckets: tuple[str, ...],
                dst_bucket: str, overwrite: bool) -> str:
    """Stream one object prod -> sandbox. Download + upload, not server-side copy: the
    sandbox IAM user has no read on prod buckets, and prod creds must not write sandbox."""
    from botocore.exceptions import ClientError

    if not overwrite:
        try:
            dst_s3.head_object(Bucket=dst_bucket, Key=key)
            return "exists"
        except ClientError as err:
            # Without s3:ListBucket, S3 answers HEAD on a missing key with 403, not 404.
            # Treat both as "not there yet"; a real permission gap fails on the upload.
            code = err.response.get("Error", {}).get("Code", "")
            if not (_is_missing(err) or code in ("403", "Forbidden", "AccessDenied")):
                raise

    for candidate in (bucket, *[b for b in source_buckets if b != bucket]):
        try:
            obj = src_s3.get_object(Bucket=candidate, Key=key)
        except ClientError as err:
            if _is_missing(err):
                continue
            raise
        extra = {"ContentType": obj.get("ContentType") or "application/octet-stream"}
        if obj.get("CacheControl"):
            extra["CacheControl"] = obj["CacheControl"]
        dst_s3.upload_fileobj(obj["Body"], dst_bucket, key, ExtraArgs=extra)
        return "copied"
    return "missing"


# ------------------------------------------------------------------------- main


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    here = Path(__file__).resolve().parent
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--project", action="append", default=[], metavar="PID")
    p.add_argument("--series", action="append", default=[], metavar="SID")
    p.add_argument("--with-series-projects", action="store_true")
    p.add_argument("--owner-id", help="set ownerId on copied project docs")
    p.add_argument("--skip-media", action="store_true", help="rewrite URLs but copy no objects")
    p.add_argument("--skip-video", action="store_true", help="do not copy video objects")
    p.add_argument("--overwrite-media", action="store_true")
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--prod-env", type=Path, default=here.parent / ".env")
    p.add_argument("--sandbox-env", type=Path, default=here / ".env")
    p.add_argument("--apply", action="store_true", help="write to the sandbox (default: dry run)")
    args = p.parse_args(argv)
    if not args.project and not args.series:
        p.error("pass at least one --project or --series")
    if args.with_series_projects and not args.series:
        p.error("--with-series-projects needs --series")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    prod = Side.from_env_file(args.prod_env)
    sandbox = Side.from_env_file(args.sandbox_env)
    check_sides(prod, sandbox)

    mode = "APPLY" if args.apply else "DRY RUN"
    print(f"[{mode}] {prod.firebase_project_id} -> {sandbox.firebase_project_id}")
    print(f"        media -> s3://{sandbox.videos_bucket} via https://{sandbox.cloudfront_domain}")

    src_db = firestore_client(prod)
    dst_db = firestore_client(sandbox) if args.apply else None
    rewriter = UrlRewriter(prod, sandbox.cloudfront_domain)
    stats = Stats()

    roots = root_refs(src_db, args)
    print(f"roots: {len(roots)}")
    for ref in roots:
        print(f"  {ref.path}")

    writer = dst_db.bulk_writer() if dst_db is not None else None
    per_root: dict[str, int] = {}
    for root in roots:
        count = 0
        for ref, data in walk(root):
            out = transform(data, rewriter=rewriter, dst_db=dst_db, stats=stats, path=ref.path)
            if args.owner_id and ref.parent.id == "projects" and ref.parent.parent is None:
                out["ownerId"] = args.owner_id
            if writer is not None:
                writer.set(dst_db.document(ref.path), out)
            count += 1
        per_root[root.path] = count
        stats.docs += count
    if writer is not None:
        writer.close()

    print(f"\ndocs: {stats.docs}")
    for path, n in per_root.items():
        print(f"  {n:6d}  {path}")
    print(f"media URLs rewritten: {rewriter.urls_rewritten} ({len(rewriter.objects)} unique objects)")
    if stats.secret_fields_dropped:
        print(f"secret fields dropped: {len(stats.secret_fields_dropped)}")
        for p in stats.secret_fields_dropped[:20]:
            print(f"  {p}")

    objects = sorted(rewriter.objects)
    if args.skip_video:
        objects = [(b, k) for b, k in objects if not k.lower().endswith(VIDEO_EXTENSIONS)]
    if args.skip_media or not args.apply:
        print(f"\nmedia: {len(objects)} object(s) {'would be' if not args.apply else 'NOT'} copied")
        return 0

    src_s3, dst_s3 = s3_client(prod), s3_client(sandbox)
    results: dict[str, int] = {"copied": 0, "exists": 0, "missing": 0, "error": 0}
    missing: list[str] = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {
            pool.submit(
                copy_object, src_s3, dst_s3, bucket, key,
                source_buckets=rewriter.source_buckets,
                dst_bucket=sandbox.videos_bucket,
                overwrite=args.overwrite_media,
            ): (bucket, key)
            for bucket, key in objects
        }
        for i, fut in enumerate(as_completed(futures), 1):
            bucket, key = futures[fut]
            try:
                outcome = fut.result()
            except Exception as err:  # keep going; report at the end
                outcome = "error"
                print(f"  ERROR s3://{bucket}/{key}: {err}")
            results[outcome] += 1
            if outcome == "missing":
                missing.append(f"s3://{bucket}/{key}")
            if i % 50 == 0:
                print(f"  media {i}/{len(objects)}")

    print(f"\nmedia: {results}")
    for m in missing[:20]:
        print(f"  missing in prod: {m}")
    return 1 if results["error"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
