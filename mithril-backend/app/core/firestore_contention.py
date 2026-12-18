"""Atomic claims on one Firestore document when several requests write it at the same instant.

Firestore answers the losers either ``AlreadyExists`` or ``Aborted`` ("Transaction lock timeout", "too much
contention"). ``Aborted`` is not a broken store: it says another request is writing this very document now. Claims that
read it as an unknown error let the request through, so two starts could both run (found on the emulator, 2026-12-18).
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable

ATTEMPTS = 4


async def settle(attempt: Callable[[], Awaitable[bool]], *, pause: float = 0.05) -> bool:
    """Run a claim, again after ``Aborted`` (nothing was written). Still aborted at the end: somebody else has the
    document, so the claim is lost (False). Every other error is raised, and the caller decides."""
    from google.api_core.exceptions import Aborted

    for turn in range(ATTEMPTS):
        try:
            return await attempt()
        except Aborted:
            if turn < ATTEMPTS - 1:
                await asyncio.sleep(pause * 2**turn * (1 + random.random()))  # noqa: S311 - spreading, not security
    return False
