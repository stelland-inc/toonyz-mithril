"""The entity-ID pattern the RC3 eval checks speakers against (#1073 C5), and the eval's run IDs (#1086 S2).

Kept apart from ``case.py`` and free of ``app`` imports, so ``draft_case`` can import it at the top without loading
backend modules before the sandbox guard runs (``scripts._sandbox.prepare``).
"""

import re
import secrets
from datetime import UTC, datetime

# An entity ID as the ID-converted source writes it (``C_NARIN_PRESENT``, ``L_NARIN_ONEROOM``).
ENTITY_ID = re.compile(r"[A-Z]{1,3}_[A-Z0-9_]+")
# The same as a whole word, for finding IDs inside free text: ``ENTITY_ID`` alone also matches the tail of a check code
# (``LOCKED_LINE_MISSING`` gives ``KED_LINE_MISSING``), which isn't an ID (#1079).
ENTITY_ID_WORD = re.compile(r"(?<![A-Za-z0-9_])[A-Z]{1,3}_[A-Z0-9_]+(?![A-Za-z0-9_])")

# A run ID: the UTC second, then 4 random hex characters so that two machines can't make the same ID (#1086 S2), then
# an optional suffix (``local``, ``heldout``). Sorting by name still sorts by time. Old IDs (no random part) stay valid.
RUN_ID = re.compile(r"\d{8}T\d{6}Z(-[0-9a-z]+)*")


def new_run_id(suffix: str = "", now: datetime | None = None) -> str:
    """``20261207T101500Z-3fa2`` or, with a suffix, ``20261207T101500Z-3fa2-local`` (#1086 S2)."""
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-{secrets.token_hex(2)}" + (f"-{suffix}" if suffix else "")
