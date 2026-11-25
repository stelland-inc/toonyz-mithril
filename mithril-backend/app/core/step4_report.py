"""What Step 4's two AI features resolve to in this process, for a deployment check.

``python -m app.core.step4_report`` prints it for Staging and Production (both off); ``python -m sandbox.step4`` runs the
Sandbox guard first and prints it for the Sandbox. Switch values only: no key, address or account, no provider, no database.
"""

from __future__ import annotations

import json
from typing import Any

from app.core.app_environment import SANDBOX_SWITCHES, is_sandbox


def summary(settings: Any) -> dict[str, Any]:
    """The effective values and where each comes from."""
    from app.config import DIRECTION_READING_PREREQUISITES
    from app.core.rc3_env_config import source_of

    names = (*SANDBOX_SWITCHES, *DIRECTION_READING_PREREQUISITES)
    return {
        "sandbox": is_sandbox(settings),
        "switches": {name: {"on": bool(getattr(settings, name)), "from": source_of(settings, name)} for name in names},
        "rc3Enabled": bool(settings.rc3_enabled),
        "qualityProfile": settings.rc3_quality_profile,
        "spendLimitOn": bool(settings.credit_limit_enabled),
    }


def main() -> int:
    """Refused settings are told by their messages alone: pydantic's own text repeats the environment it was given."""
    from pydantic import ValidationError

    from app.config import get_settings

    try:
        print(json.dumps(summary(get_settings()), indent=1))
    except ValidationError as refused:
        print("The API and the worker would not start:")
        for error in refused.errors(include_input=False, include_url=False, include_context=False):
            print(f"- {'.'.join(map(str, error['loc'])) or 'settings'}: {error['msg']}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
