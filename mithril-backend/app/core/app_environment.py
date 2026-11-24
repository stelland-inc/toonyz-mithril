"""Which environment this process runs in, and the switches development turns on by default.

Owner decision of 2026-11-25: the Step 4 direction features (the short reading and the editor pass) are on by default in
development, and off in production.

Development is something a deployment *says*, never something inferred from production's absence: ``APP_ENVIRONMENT`` is
``development`` in the two development compose files (``docker-compose.override.yml``, ``sandbox/docker-compose.yml``),
``production`` in ``docker-compose.prod.yml``, and blank everywhere else. Blank is not development: ``SENTRY_ENVIRONMENT``
could not carry this, because its default is ``development`` on every deployment that leaves it unset.

Production always wins. A process on the production Firebase project, or tagged production in Sentry, is never
development, whatever ``APP_ENVIRONMENT`` says (a copied ``.env``, or a production host started without ``-f``).

Precedence of one of these switches, highest first: an explicit environment value, then the development default, then the
quality profile, then the field's own default. An explicit off is the only way to turn one off in development, and it is
logged as a warning. The development defaults are written past ``model_fields_set``, like a profile's, so that set keeps
meaning "set explicitly".
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

DEVELOPMENT, PRODUCTION = "development", "production"

# Also in sandbox/guard.py, which must not import app before it has checked the environment; a test keeps them equal.
PROD_FIREBASE_PROJECT_ID = "toonyz-mithril"

# The features development turns on.
DEVELOPMENT_SWITCHES = ("rc3_direction_reading_enabled", "rc3_direction_editor_enabled")
# Step 4 blocking (ACTOR_STAGING_BLOCKING_AUDIT.md): on in development too, and needing no prerequisite. The view reads
# what a direction stores; the prompt's rules only apply where v4 staging runs.
DEVELOPMENT_STANDALONE_SWITCHES = ("rc3_blocking_enabled", "rc3_blocking_prompt_enabled")


def production_evidence(settings: Any) -> list[str]:
    """What says this process is production; empty when nothing does."""
    found = []
    if settings.app_environment == PRODUCTION:
        found.append("APP_ENVIRONMENT is production")
    if (settings.firebase_project_id or "").strip() == PROD_FIREBASE_PROJECT_ID:
        found.append("FIREBASE_PROJECT_ID is production's")
    if (settings.sentry_environment or "").strip().lower() == PRODUCTION:
        found.append("SENTRY_ENVIRONMENT is production")
    return found


def is_development(settings: Any) -> bool:
    """Whether this process said it is development and nothing says it is production."""
    return settings.app_environment == DEVELOPMENT and not production_evidence(settings)


def apply_development_defaults(settings: Any, prerequisites: tuple[str, ...]) -> None:
    """Turn the development switches on where the environment did not set them, and the ``prerequisites`` they need.

    Called from ``Settings``' validator after the quality profile, so no profile can turn one off. A prerequisite is only
    turned on when a switch that needs it is on, and never over an explicit value: an explicit off leaves the switch
    without its prerequisite, and the validator then refuses the settings at startup instead of dropping the feature.
    """
    if not is_development(settings):
        if settings.app_environment == DEVELOPMENT:
            logger.warning("[ENVIRONMENT] APP_ENVIRONMENT is development but this is production (%s): the development "
                           "defaults stay off", "; ".join(production_evidence(settings)))
        return
    explicit = settings.model_fields_set
    for switch in (*DEVELOPMENT_SWITCHES, *DEVELOPMENT_STANDALONE_SWITCHES):
        if switch not in explicit:
            settings.__dict__[switch] = True
        elif not getattr(settings, switch):
            logger.warning("[ENVIRONMENT] %s is on by default in development and was turned off explicitly (%s)",
                           switch, switch.upper())
    if any(getattr(settings, switch) for switch in DEVELOPMENT_SWITCHES):
        for name in prerequisites:
            if name not in explicit:
                settings.__dict__[name] = True


def set_by_development(settings: Any, key: str, profile: dict[str, Any], prerequisites: tuple[str, ...]) -> bool:
    """Whether ``key``'s value is a development default: not explicit, and not what the profile gave it anyway."""
    if key in settings.model_fields_set or not is_development(settings):
        return False
    if key in (*DEVELOPMENT_SWITCHES, *DEVELOPMENT_STANDALONE_SWITCHES):
        return profile.get(key) is not True
    return (
        key in prerequisites
        and profile.get(key) is not True
        and any(getattr(settings, switch) for switch in DEVELOPMENT_SWITCHES)
    )
