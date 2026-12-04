"""Startup guard: the sandbox stack refuses to boot if its config could touch prod.

Both sandbox entry points (`sandbox.main` for the API, `sandbox.broker` for the worker)
call `enforce()` BEFORE importing anything from `app`, so a wrong `.env` stops the
process before a Firestore client, S3 client or scheduler loop exists.

The checks are about where writes go, not about secrets being strong:
    * Firestore project is not prod, and the service account key belongs to the
      configured project (catches a prod key pasted under a sandbox project id).
    * Buckets and CloudFront domain are not prod's.
    * AWS credentials resolve to the `mithril-sandbox` IAM user (one STS call), so
      prod keys can't be used even if every name above looks right.
    * Sentry is not tagged production.

Passing them is also what makes a process the Sandbox (app/core/app_environment.py), which turns Step 4's direction
reading and AI editor pass on.
"""

from __future__ import annotations

import base64
import json
import logging
import os
from collections.abc import Callable, Mapping

logger = logging.getLogger(__name__)

PROD_FIREBASE_PROJECT_ID = "toonyz-mithril"
PROD_BUCKETS = frozenset({"toonyzvideosbucket", "toonyzbucket", "toonyzwebtoonsbucket"})
PROD_CLOUDFRONT_DOMAIN = "d3uvbun1kv4j3g.cloudfront.net"
SANDBOX_IAM_USER = "mithril-sandbox"


def _service_account_project(raw: str) -> str | None:
    raw = raw.strip()
    if not raw:
        return None
    try:
        info = json.loads(raw) if raw.startswith("{") else json.loads(base64.b64decode(raw))
    except Exception:
        return None
    return info.get("project_id")


def config_problems(env: Mapping[str, str]) -> list[str]:
    """Pure checks over environment values. Empty list means safe to boot."""
    get = lambda name: (env.get(name) or "").strip()  # noqa: E731
    problems: list[str] = []

    project = get("FIREBASE_PROJECT_ID")
    if not project:
        problems.append("FIREBASE_PROJECT_ID is empty")
    elif project == PROD_FIREBASE_PROJECT_ID:
        problems.append(f"FIREBASE_PROJECT_ID is prod ({project})")

    sa_project = _service_account_project(get("FIREBASE_SERVICE_ACCOUNT_JSON"))
    if sa_project is None:
        # Empty would fall back to default credentials; unparseable is a typo. Either
        # way the process should not guess which project it is talking to.
        problems.append("FIREBASE_SERVICE_ACCOUNT_JSON is empty or unparseable")
    elif sa_project != project:
        problems.append(f"service account belongs to {sa_project!r}, not {project!r}")

    for name in ("VIDEOS_BUCKET", "PICTURES_BUCKET"):
        bucket = get(name)
        if not bucket:
            problems.append(f"{name} is empty")
        elif bucket in PROD_BUCKETS:
            problems.append(f"{name} is a prod bucket ({bucket})")

    cdn = get("CLOUDFRONT_DOMAIN").lower()
    if not cdn:
        problems.append("CLOUDFRONT_DOMAIN is empty")
    elif cdn == PROD_CLOUDFRONT_DOMAIN:
        problems.append(f"CLOUDFRONT_DOMAIN is prod's ({cdn})")

    if len(get("INTERNAL_SERVICE_SECRET")) < 32:
        problems.append("INTERNAL_SERVICE_SECRET missing or short (use `openssl rand -hex 32`)")

    if get("SENTRY_DSN") and get("SENTRY_ENVIRONMENT").lower() == "production":
        problems.append("SENTRY_ENVIRONMENT is 'production'; sandbox errors would read as prod")

    return problems


def iam_problem(sts_client_factory: Callable[[], object] | None = None) -> str | None:
    """Confirm the AWS credentials in use are the sandbox IAM user. Fails closed: if
    STS can't be reached, the process can't prove it isn't holding prod keys."""
    try:
        if sts_client_factory is None:
            import boto3

            sts = boto3.client("sts", region_name=os.environ.get("AWS_REGION") or None)
        else:
            sts = sts_client_factory()
        arn = sts.get_caller_identity()["Arn"]
    except Exception as err:
        return f"could not verify AWS identity via STS: {err}"
    if not arn.endswith(f":user/{SANDBOX_IAM_USER}"):
        return f"AWS credentials resolve to {arn}, expected IAM user {SANDBOX_IAM_USER}"
    return None


def enforce(env: Mapping[str, str] | None = None) -> None:
    this_process = env is None
    env = os.environ if env is None else env
    problems = config_problems(env)
    if not problems:
        # Only worth an STS round-trip once the cheap checks pass.
        if (iam := iam_problem()) is not None:
            problems.append(iam)
    if problems:
        raise SystemExit(
            "sandbox guard: refusing to start\n  - " + "\n  - ".join(problems)
        )
    if this_process:
        # Every check above passed, so app may be imported. The settings are read after this.
        from app.core.app_environment import confirm_sandbox

        confirm_sandbox((env.get("FIREBASE_PROJECT_ID") or "").strip())
    logger.info("sandbox guard passed (project=%s)", env.get("FIREBASE_PROJECT_ID"))
