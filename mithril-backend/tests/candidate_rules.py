"""The proposed Firestore rules the A-09 tests check, and where they came from.

- **``RC3_FIRESTORE_RULES_CANDIDATE_FILE`` set:** that file is used, as a proposed rules file.
- **Not set:** the pinned candidate ``~/.mithril/rules-candidates/sandbox-r3.rules`` is used: revision 3 of the Sandbox
  rules (A-09, on revision 2), not deployed. Like the deployed rules (``tests/deployed_rules.py``), it lives outside every
  checkout and is never committed; on this machine it links to the copy kept in the git-ignored audit evidence. Its
  SHA-256 is pinned below, and a copy that differs fails the test.
- **Neither there:** the calling test fails and says how to provide the rules. It never skips.

Replace the candidate and the pin together whenever the proposed rules change.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

CANDIDATE_ENV = "RC3_FIRESTORE_RULES_CANDIDATE_FILE"
CANDIDATE = Path.home() / ".mithril" / "rules-candidates" / "sandbox-r3.rules"
CANDIDATE_SHA256 = "f9a0fbcc557c8bb901aa12a680598524c2b1bc1aece62e2fbb7cd8a9bb4d8f94"
CANDIDATE_IS = "the Sandbox rules revision 3 (A-09), proposed, not deployed"


def candidate_rules() -> tuple[str, str]:
    """The proposed rules text and a line naming its source: the file ``RC3_FIRESTORE_RULES_CANDIDATE_FILE`` names,
    otherwise the pinned candidate. A missing candidate, or one whose SHA-256 is not the pin, fails the calling test."""
    named = os.environ.get(CANDIDATE_ENV, "")
    path = Path(named) if named else CANDIDATE
    if not path.is_file():
        pytest.fail(f"no proposed rules at {path}: set {CANDIDATE_ENV} to a proposed rules file, or place the pinned "
                    f"candidate ({CANDIDATE_IS}, sha256 {CANDIDATE_SHA256}) at {CANDIDATE}")
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if named:
        return data.decode("utf-8"), f"{CANDIDATE_ENV}={path} (sha256 {digest})"
    if digest != CANDIDATE_SHA256:
        pytest.fail(f"the pinned rules candidate {CANDIDATE.name} has sha256 {digest}, not the pinned "
                    f"{CANDIDATE_SHA256}: replace it only together with the pin")
    return data.decode("utf-8"), f"the pinned candidate {CANDIDATE}, {CANDIDATE_IS} (sha256 {digest})"
