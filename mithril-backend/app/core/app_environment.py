"""Which environment this process runs in.

**How the Sandbox is known.** Its two entry points (``sandbox.main``, ``sandbox.broker``) run ``sandbox/guard.py`` before
anything else. The guard refuses to start unless the Firebase project is not production's and owns the service account,
the buckets and the CDN are not production's, and the AWS credentials are the ``mithril-sandbox`` user's. When it passes
it calls ``confirm_sandbox``. A process is the Sandbox when the guard confirmed it, on the Sandbox's own Firebase project,
and nothing says it is production or staging. Production's image does not contain the ``sandbox`` package at all.

``APP_ENVIRONMENT`` decides nothing here. ``development`` is also what the plain local stack says
(``docker-compose.override.yml``, loaded by a bare ``docker compose up`` on any host), and blank is what a deployment that
names nothing has. Only its ``production`` counts, as evidence against.

No feature turns on because a process is the Sandbox. Until intent/1080-rc3-switches-are-too-many-to-set, Step 4's direction
reading and editor pass did (owner decision of 2026-11-25); they are now always on.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

PRODUCTION, STAGING = "production", "staging"

# Also in sandbox/guard.py, which must not import app before it has checked the environment; a test keeps them equal.
PROD_FIREBASE_PROJECT_ID = "toonyz-mithril"
SANDBOX_FIREBASE_PROJECT_ID = "toonyz-mithril-sandbox"

# The project the Sandbox guard confirmed for this process. A variable of the process, never of the environment: no .env,
# compose file or dashboard can set it.
_confirmed_project = ""


def confirm_sandbox(project: str) -> None:
    """Called by ``sandbox.guard.enforce`` alone, after every one of its checks passed and before the settings are read."""
    global _confirmed_project
    _confirmed_project = project


def evidence_against_sandbox(settings: Any) -> list[str]:
    """What says this process is production or staging; empty when nothing does."""
    found = []
    if settings.app_environment == PRODUCTION:
        found.append("APP_ENVIRONMENT is production")
    if (settings.firebase_project_id or "").strip() == PROD_FIREBASE_PROJECT_ID:
        found.append("FIREBASE_PROJECT_ID is production's")
    sentry = (settings.sentry_environment or "").strip().lower()
    if sentry in (PRODUCTION, STAGING):
        found.append(f"SENTRY_ENVIRONMENT is {sentry}")
    return found


def is_sandbox(settings: Any) -> bool:
    """Whether the guard confirmed this process on the Sandbox's own project and nothing says it is another environment."""
    project = (settings.firebase_project_id or "").strip()
    return _confirmed_project == project == SANDBOX_FIREBASE_PROJECT_ID and not evidence_against_sandbox(settings)
