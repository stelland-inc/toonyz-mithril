"""Step 3: the one rule for whether a project's Step 3 records may be read at all, before anything of the project is read.
Pure: it reads only the settings it is given.

Shared by the K-2 record routes (``app/api/routes/rc3_step3_records.py``) and the Step 3 package (S3-107, K-3),
so the two cannot drift (A-19 review H1). Who the person is (owner, admin, writers list) is the routes' own, after this.

- **The switch:** ``rc3_step3_records_enabled`` counts only together with ``rc3_step3_foundation_enabled``; both are off
  by default and in no quality profile.
- **Question C (opt-in per existing project, D6; conditions 3, 7 and 9):** only a project on the server's opt-in list
  (``rc3_step3_records_projects``, server configuration only), and never the frozen evidence project, whatever the list
  says. Asked before any project data is read. Owner decision 2026-12-19: the cards are open to every project, so the list
  may be ``*`` (``EVERY_PROJECT``, the default): every well-formed project ID but the frozen one.
"""

from __future__ import annotations

import re
from typing import Any

# The frozen evidence project: never opted in, whatever the list says. It is the one the M1-5 import planner names; a test
# keeps the two equal (that planner is read only by the first records' start, so it is not imported here).
FROZEN_PROJECTS = frozenset({"IvPqLgt2BOLTYtxQHMAu"})

EVERY_PROJECT = "*"  # on the list: every project (owner decision 2026-12-19)

_PROJECT_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


def enabled(settings: Any) -> bool:
    """The Step 3 records switch, which counts only together with the foundation switch."""
    return bool(settings.rc3_step3_foundation_enabled and settings.rc3_step3_records_enabled)


def opted_in(project_id: Any, settings: Any) -> bool:
    """Question C: a project ID of the document-ID form, on the server's opt-in list (or any, when the list is open to
    every project), and never the frozen project."""
    if not isinstance(project_id, str) or not _PROJECT_ID.fullmatch(project_id):
        return False
    if project_id in FROZEN_PROJECTS:
        return False
    listed = settings.rc3_step3_records_projects
    return EVERY_PROJECT in listed or project_id in listed
