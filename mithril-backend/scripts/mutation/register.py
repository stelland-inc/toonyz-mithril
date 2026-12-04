"""The equivalence register of a module: read only.

X-E safety requirements 7 and 8: **a surviving mutant is never classified as equivalent automatically**; every survivor
is fixed or explained individually, and the reviewer checks every new register entry. So this tool only reads the
register a person wrote. A survivor that matches a current entry is still counted as survived, and is marked with that
entry (``register``); every other survivor is ``unclassified``. The tool never writes or proposes an entry.

Format (JSON)::

    {"schema": "mithril-equivalence-register/v1", "module": "app/core/x.py",
     "entries": [{"scope": "plan", "scope_sha256": "<scope hash when it was judged>", "kind": "const", "local": 12,
                  "detail": "L112 constant None", "reason": "...", "checked_by": "...", "date": "2026-11-27"}]}

An entry matches a survivor on (scope, kind, local), where ``local`` is the site's ordinal inside its scope, and only
while the scope's code is unchanged (``scope_sha256``). An entry whose scope changed is reported as stale, and its
survivor is unclassified again.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

SCHEMA = "mithril-equivalence-register/v1"


class RegisterError(ValueError):
    pass


def _git_state(path: Path) -> str:
    """'committed', 'modified', 'untracked' or 'outside git', so a reviewer can tell new local entries (review L-7)."""
    folder = str(path.parent)
    top = subprocess.run(["git", "--no-optional-locks", "-C", folder, "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True, check=False)
    if top.returncode != 0:
        return "outside git"
    tracked = subprocess.run(["git", "--no-optional-locks", "-C", folder, "ls-files", "--error-unmatch", path.name],
                             capture_output=True, check=False).returncode == 0
    if not tracked:
        return "untracked"
    dirty = subprocess.run(["git", "--no-optional-locks", "-C", folder, "status", "--porcelain", "--", path.name],
                           capture_output=True, text=True, check=False).stdout.strip()
    return "modified" if dirty else "committed"


def load_register(path: str | Path | None) -> dict:
    if not path:
        return {"path": None, "entries": [], "sha256": None, "git_state": None}
    raw = Path(path).read_bytes()
    data = json.loads(raw.decode("utf-8"))
    if data.get("schema") != SCHEMA:
        raise RegisterError(f"{path}: not a {SCHEMA} file")
    for e in data.get("entries", []):
        missing = {"scope", "scope_sha256", "kind", "local", "reason", "checked_by"} - set(e)
        if missing:
            raise RegisterError(f"{path}: an entry lacks {sorted(missing)}: {e}")
        if not str(e["reason"]).strip() or not str(e["checked_by"]).strip():
            raise RegisterError(f"{path}: every entry needs a reason and who checked it: {e}")
    return {"path": str(path), "module": data.get("module"), "entries": data.get("entries", []),
            "sha256": hashlib.sha256(raw).hexdigest(), "git_state": _git_state(Path(path).resolve())}


def match(register: dict, site, scope_hash: str | None) -> tuple[dict | None, dict | None]:
    """(current entry, stale entry) for a surviving site."""
    stale = None
    for e in register["entries"]:
        if e["scope"] == site.scope and e["kind"] == site.kind and int(e["local"]) == site.local:
            if e["scope_sha256"] == scope_hash:
                return e, None
            stale = e
    return None, stale
