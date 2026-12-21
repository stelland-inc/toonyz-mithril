"""Delete records past their ``expireAt`` (handoff open item: the replay keys and start claims never expired).

``idempotency_keys`` (app/core/idempotency.py) and ``rc3_start_claims`` (app/services/rc3_running_guard.py) carry an
``expireAt``. A Firestore TTL policy on that field would delete them on its own, but it is set on the database, not in
this repository (``scripts/firestore_ttl_policies.sh`` holds the command). Until it is on, and harmless after, the
periodic cleanup task runs this sweep: one range query per collection (a single-field index, made automatically),
at most ``BATCH`` deletes each per run. Any error is logged and the sweep stops; nothing else depends on it.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger(__name__)

COLLECTIONS = ("idempotency_keys", "rc3_start_claims")
BATCH = 200


async def sweep(now: datetime | None = None, db: Any = None) -> dict[str, int]:
    """Delete up to ``BATCH`` expired records from each collection. Returns the count deleted per collection."""
    moment = now or datetime.now(UTC)
    deleted: dict[str, int] = {}
    try:
        if db is None:
            from app.services.firestore import get_db

            db = get_db()
        for name in COLLECTIONS:
            count = 0
            async for snapshot in db.collection(name).where("expireAt", "<", moment).limit(BATCH).stream():
                await snapshot.reference.delete()
                count += 1
            deleted[name] = count
    except Exception:
        logger.warning("[EXPIRY] sweep stopped", exc_info=True)
    if any(deleted.values()):
        logger.info("[EXPIRY] deleted %s", deleted)
    return deleted
