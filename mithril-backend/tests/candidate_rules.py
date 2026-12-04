"""The proposed Firestore rules the rules tests check, and where they came from.

- **``RC3_FIRESTORE_RULES_CANDIDATE_FILE`` set:** that file is used, as a proposed rules file.
- **Not set:** a pinned candidate under ``~/.mithril/rules-candidates/`` is used. ``RC3_FIRESTORE_RULES_CANDIDATE_REVISION``
  picks which (``r4``, the default, or ``r3``):
  - ``r4``: ``sandbox-r4.rules``, revision 4 of the Sandbox rules (SR-20, P4i-O-3, A09-R-L1; on revision 3), not deployed;
  - ``r3``: ``sandbox-r3.rules``, revision 3 (A-09, on revision 2), not deployed. Kept so a reviewer can run the same
    tests on the revision before (the r4 tests then fail by design: r3 lets anyone list the job queue).
  Like the deployed rules (``tests/deployed_rules.py``), each lives outside every checkout and is never committed; on this
  machine each links to the copy kept in the git-ignored audit evidence. Its SHA-256 is pinned below, and a copy that
  differs fails the test.
- **Neither there:** the calling test fails and says how to provide the rules. It never skips.

Replace a candidate and its pin together whenever the proposed rules change.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

CANDIDATE_ENV = "RC3_FIRESTORE_RULES_CANDIDATE_FILE"
REVISION_ENV = "RC3_FIRESTORE_RULES_CANDIDATE_REVISION"
CANDIDATES_DIR = Path.home() / ".mithril" / "rules-candidates"
# revision: (file name, SHA-256, what it is)
REVISIONS = {
    "r3": ("sandbox-r3.rules", "f9a0fbcc557c8bb901aa12a680598524c2b1bc1aece62e2fbb7cd8a9bb4d8f94",
           "the Sandbox rules revision 3 (A-09), proposed, not deployed"),
    "r4": ("sandbox-r4.rules", "185063e35834f5eca4254d93e9f00bc242a714f15ea9610bc48c22eb124ef0ba",
           "the Sandbox rules revision 4 (SR-20, P4i-O-3, A09-R-L1), proposed, not deployed"),
}
DEFAULT_REVISION = "r4"


def pinned_candidate() -> tuple[Path, str, str]:
    """The pinned candidate ``RC3_FIRESTORE_RULES_CANDIDATE_REVISION`` names (default ``r4``): its path, pin and
    description. An unknown revision fails the calling test."""
    revision = os.environ.get(REVISION_ENV, "") or DEFAULT_REVISION
    if revision not in REVISIONS:
        pytest.fail(f"{REVISION_ENV}={revision!r} is not a pinned revision ({', '.join(sorted(REVISIONS))})")
    name, sha256, what = REVISIONS[revision]
    return CANDIDATES_DIR / name, sha256, what


def candidate_rules() -> tuple[str, str]:
    """The proposed rules text and a line naming its source: the file ``RC3_FIRESTORE_RULES_CANDIDATE_FILE`` names,
    otherwise the pinned candidate. A missing candidate, or one whose SHA-256 is not the pin, fails the calling test."""
    named = os.environ.get(CANDIDATE_ENV, "")
    candidate, pin, what = pinned_candidate()
    path = Path(named) if named else candidate
    if not path.is_file():
        pytest.fail(f"no proposed rules at {path}: set {CANDIDATE_ENV} to a proposed rules file, or place the pinned "
                    f"candidate ({what}, sha256 {pin}) at {candidate}")
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if named:
        return data.decode("utf-8"), f"{CANDIDATE_ENV}={path} (sha256 {digest})"
    if digest != pin:
        pytest.fail(f"the pinned rules candidate {candidate.name} has sha256 {digest}, not the pinned "
                    f"{pin}: replace it only together with the pin")
    return data.decode("utf-8"), f"the pinned candidate {candidate}, {what} (sha256 {digest})"
