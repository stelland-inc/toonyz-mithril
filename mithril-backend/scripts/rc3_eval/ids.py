"""The entity-ID pattern the RC3 eval checks speakers against (#1073 C5).

Kept apart from ``case.py`` and free of ``app`` imports, so ``draft_case`` can import it at the top without loading
backend modules before the sandbox guard runs (``scripts._sandbox.prepare``).
"""

import re

# An entity ID as the ID-converted source writes it (``C_NARIN_PRESENT``, ``L_NARIN_ONEROOM``).
ENTITY_ID = re.compile(r"[A-Z]{1,3}_[A-Z0-9_]+")
