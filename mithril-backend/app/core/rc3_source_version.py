"""Audit RC3-03: was an RC3 script written from the story that is applied now?

The same rules as the page (``src/components/Mithril/Rc3Script/utils/sourceVersion.ts``), so a paid Direction never
starts from a script of an earlier story, whatever the page shows:

- ``outdated`` when the run's ``source.sourceRevision`` (stamped at submit since RC3-03) differs from the applied
  story's ``idConverter/data.sourceRevision``; or, with the current parts known, when no part has the run's text
  (``source.textDigest``); or, for a run made before revisions were stamped, when it was made before the current
  story was applied (``sourceAppliedAt``);
- ``current`` when a current part has its text, or (no parts known) when its revision is the applied one;
- ``unknown`` otherwise: nothing can tell, and the caller decides (the Direction submit lets it through, as before).

Pure; the Firestore and S3 reads are the caller's.
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any

CURRENT, OUTDATED, UNKNOWN = "current", "outdated", "unknown"


def part_digests(texts: list[str]) -> list[str]:
    return [hashlib.sha256(text.encode("utf-8")).hexdigest() for text in texts]


def _millis(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.timestamp() * 1000
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000
        except ValueError:
            return None
    to_ms = getattr(value, "timestamp", None)
    return to_ms() * 1000 if callable(to_ms) else None


def source_match(
    run: dict[str, Any],
    *,
    current_revision: str | None,
    digests: list[str] | None,
    applied_at: Any = None,
) -> tuple[str, str]:
    """``(match, reason)`` for one run doc."""
    source = run.get("source") or {}
    run_revision = source.get("sourceRevision")
    if run_revision and current_revision and run_revision != current_revision:
        return OUTDATED, "story_changed"
    digest = source.get("textDigest")
    if digest and digests:
        return (CURRENT, "part_matches") if digest in digests else (OUTDATED, "part_changed")
    if run_revision and current_revision:
        return CURRENT, "story_matches"
    made, applied = _millis(run.get("createdAt")), _millis(applied_at)
    if not run_revision and made is not None and applied is not None and made < applied:
        return OUTDATED, "made_before_story"
    return UNKNOWN, "no_record"
