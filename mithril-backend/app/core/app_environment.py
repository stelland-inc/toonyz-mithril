"""Which environment this process runs in, and the two Step 4 features only the Sandbox turns on.

Owner decision of 2026-11-25 (the latest of three that day): the direction reading and the AI editor pass are on in the
Sandbox with nothing to configure, and stay off in Staging and Production. The editor pass is one more paid call per
direction, so an environment has to prove it is the Sandbox; nothing is inferred from a name.

**How the Sandbox is known.** Its two entry points (``sandbox.main``, ``sandbox.broker``) run ``sandbox/guard.py`` before
anything else. The guard refuses to start unless the Firebase project is not production's and owns the service account,
the buckets and the CDN are not production's, and the AWS credentials are the ``mithril-sandbox`` user's. When it passes
it calls ``confirm_sandbox``. A process is the Sandbox when the guard confirmed it, on the Sandbox's own Firebase project,
and nothing says it is production or staging. Production's image does not contain the ``sandbox`` package at all.

``APP_ENVIRONMENT`` decides nothing here. ``development`` is also what the plain local stack says
(``docker-compose.override.yml``, loaded by a bare ``docker compose up`` on any host), and blank is what a deployment that
names nothing has. Only its ``production`` counts, as evidence against.

Precedence of one of these switches, highest first: an explicit environment value, then the Sandbox default, then the
quality profile, then the field's own default (off). The Sandbox defaults are written past ``model_fields_set``, like a
profile's, so that set keeps meaning "set explicitly".
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

PRODUCTION, STAGING = "production", "staging"

# Also in sandbox/guard.py, which must not import app before it has checked the environment; a test keeps them equal.
PROD_FIREBASE_PROJECT_ID = "toonyz-mithril"
SANDBOX_FIREBASE_PROJECT_ID = "toonyz-mithril-sandbox"

# The features the Sandbox turns on.
SANDBOX_SWITCHES = ("rc3_direction_reading_enabled", "rc3_direction_editor_enabled")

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


def apply_sandbox_defaults(settings: Any, prerequisites: tuple[str, ...]) -> None:
    """Turn the Sandbox switches on where the environment did not set them, and the ``prerequisites`` they need.

    Called from ``Settings``' validator after the quality profile, so no profile can turn one off. Outside the Sandbox it
    changes nothing, prerequisites included. A prerequisite is only turned on when a switch that needs it is on, and never
    over an explicit value: an explicit off leaves the switch without its prerequisite, and the validator then refuses the
    settings at startup instead of dropping the feature.
    """
    if not is_sandbox(settings):
        if _confirmed_project:
            logger.warning("[ENVIRONMENT] the Sandbox guard passed but Step 4's reading and editor pass stay off: %s",
                           "; ".join(evidence_against_sandbox(settings)) or "this is not the Sandbox's Firebase project")
        return
    explicit = settings.model_fields_set
    for switch in SANDBOX_SWITCHES:
        if switch not in explicit:
            settings.__dict__[switch] = True
        elif not getattr(settings, switch):
            logger.warning("[ENVIRONMENT] %s is on by default in the Sandbox and was turned off explicitly (%s)",
                           switch, switch.upper())
    if any(getattr(settings, switch) for switch in SANDBOX_SWITCHES):
        for name in prerequisites:
            if name not in explicit:
                settings.__dict__[name] = True


def set_by_sandbox(settings: Any, key: str, profile: dict[str, Any], prerequisites: tuple[str, ...]) -> bool:
    """Whether ``key``'s value is a Sandbox default: not explicit, and not what the profile gave it anyway."""
    if key in settings.model_fields_set or not is_sandbox(settings):
        return False
    if key in SANDBOX_SWITCHES:
        return profile.get(key) is not True
    return (
        key in prerequisites
        and profile.get(key) is not True
        and any(getattr(settings, switch) for switch in SANDBOX_SWITCHES)
    )
