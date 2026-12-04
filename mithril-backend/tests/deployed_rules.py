"""The Firestore rules the deployed-rules tests check, and where they came from.

- **``RC3_FIRESTORE_RULES_FILE`` set:** that file is used, as an export of the rules deployed now.
- **Not set:** the pinned snapshot ``~/.mithril/deployed-rules/sandbox-live-2026-12-05-r4-185063e3.rules`` is used:
  rules r4 (with r3 / A-09 and r2 / D-4) as deployed to the Sandbox on 2026-12-05 at 04:13 WIB (before it: R1,
  ``sandbox-R1-7fdbe01e.rules``, 2026-11-27). It lives outside every checkout and is never committed; on this
  machine it links to the export kept in the git-ignored audit evidence. Its SHA-256 is pinned below, and a copy that
  differs fails the test.
- **Neither there:** the calling test fails and says how to provide the rules. It never skips.

Replace the snapshot and the pin together whenever the Sandbox rules change.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

RULES_ENV = "RC3_FIRESTORE_RULES_FILE"
SNAPSHOT = Path.home() / ".mithril" / "deployed-rules" / "sandbox-live-2026-12-05-r4-185063e3.rules"
SNAPSHOT_SHA256 = "185063e35834f5eca4254d93e9f00bc242a714f15ea9610bc48c22eb124ef0ba"
SNAPSHOT_IS = "rules r4, deployed to the Sandbox on 2026-12-05 at 04:13 WIB"


def deployed_rules() -> tuple[str, str]:
    """The rules text and a line naming its source: the file ``RC3_FIRESTORE_RULES_FILE`` names, otherwise the pinned
    snapshot. A missing snapshot, or one whose SHA-256 is not the pin, fails the calling test."""
    named = os.environ.get(RULES_ENV, "")
    path = Path(named) if named else SNAPSHOT
    if not path.is_file():
        pytest.fail(f"no deployed rules at {path}: set {RULES_ENV} to an export of the deployed rules, or place the "
                    f"pinned snapshot ({SNAPSHOT_IS}, sha256 {SNAPSHOT_SHA256}) at {SNAPSHOT}")
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if named:
        return data.decode("utf-8"), f"{RULES_ENV}={path} (sha256 {digest})"
    if digest != SNAPSHOT_SHA256:
        pytest.fail(f"the pinned rules snapshot {SNAPSHOT.name} has sha256 {digest}, not the pinned {SNAPSHOT_SHA256}: "
                    "replace it only together with the pin")
    return data.decode("utf-8"), f"the pinned snapshot {SNAPSHOT}, {SNAPSHOT_IS} (sha256 {digest})"


def report_source(source: str, record_property, capsys, what: str = "deployed rules") -> None:
    """The source goes in the test's output (past pytest's capture, so a run without ``-s`` shows it too) and in its
    JUnit properties, under ``what`` (``"deployed rules"``, or ``"proposed rules"`` for ``tests/candidate_rules.py``)."""
    record_property(f"{what.replace(' ', '_')}_source", source)
    with capsys.disabled():
        print(f"\n[{what}] {source}", flush=True)
