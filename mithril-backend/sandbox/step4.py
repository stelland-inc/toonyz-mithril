"""What Step 4's two paid features resolve to on this Sandbox process.

Both entry points call `announce` once the app is imported, so the API's and the worker's own logs say it.
`python -m sandbox.step4` is the same check by hand: the guard first (one STS call), then the values.
"""

from __future__ import annotations

import json
import logging

logger = logging.getLogger(__name__)


def announce() -> None:
    """One log line with the values this running process uses."""
    from app.config import get_settings
    from app.core.step4_report import summary

    found = summary(get_settings())
    if found["sandbox"]:
        logger.info("[STEP4] %s", json.dumps(found))
    else:
        logger.warning("[STEP4] this process is not confirmed as the Sandbox: %s", json.dumps(found))


if __name__ == "__main__":
    from sandbox.guard import enforce

    enforce()

    from app.core.step4_report import main

    raise SystemExit(main())
