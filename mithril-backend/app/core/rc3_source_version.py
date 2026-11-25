"""Audit RC3-03: was an RC3 script written from the story that is applied now?

The same rules as the page (``src/components/Mithril/Rc3Script/utils/sourceVersion.ts``), so a paid Direction never
starts from a script of an earlier story, whatever the page shows:

- ``outdated`` when the run's ``source.sourceRevision`` (stamped at submit since RC3-03) differs from the applied
  story's ``idConverter/data.sourceRevision``; or when the run has a revision and no story is applied any more (a
  reset, audit F5); or, with the current parts known, when no part has the run's text (``source.textDigest``); or
  when the run was made with another glossary than the current one (``source.glossaryDigest``, audit F5); or, for a
  run made before revisions were stamped, when it was made before the current story was applied (``sourceAppliedAt``);
- ``current`` when a current part has its text, or (no parts known) when its revision is the applied one;
- ``unknown`` otherwise: nothing can tell, and the caller decides (the Direction submit lets it through, as before).

Pure; the Firestore and S3 reads are the caller's.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

CURRENT, OUTDATED, UNKNOWN = "current", "outdated", "unknown"


def part_digests(texts: list[str]) -> list[str]:
    return [hashlib.sha256(text.encode("utf-8")).hexdigest() for text in texts]


def glossary_digest(glossary: Any) -> str:
    """Audit F5: SHA-256 of the glossary as canonical JSON (sorted keys, no spaces, UTF-8 as is).

    The same form as P2's ``rc3_source_checks.glossary_digest``; the page computes it too (``sourceVersion.ts``
    ``glossaryDigest``), so both sides agree on whether a run was made with the current glossary."""
    body = json.dumps(glossary or [], ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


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
    current_glossary_digest: str | None = None,
) -> tuple[str, str]:
    """``(match, reason)`` for one run doc.

    ``current_revision`` None means the project has no applied story now: a run that recorded one is then from a
    story that was removed. The caller passes None only after reading the story doc; an unreadable doc is the caller's
    ``unknown``."""
    source = run.get("source") or {}
    run_revision = source.get("sourceRevision")
    if run_revision and current_revision and run_revision != current_revision:
        return OUTDATED, "story_changed"
    if run_revision and not current_revision:
        return OUTDATED, "story_removed"
    digest = source.get("textDigest")
    if digest and digests and digest not in digests:
        return OUTDATED, "part_changed"
    run_glossary = source.get("glossaryDigest")
    if run_glossary and current_glossary_digest and run_glossary != current_glossary_digest:
        return OUTDATED, "glossary_changed"
    if digest and digests:
        return CURRENT, "part_matches"
    if run_revision and current_revision:
        return CURRENT, "story_matches"
    made, applied = _millis(run.get("createdAt")), _millis(applied_at)
    if not run_revision and made is not None and applied is not None and made < applied:
        return OUTDATED, "made_before_story"
    return UNKNOWN, "no_record"
