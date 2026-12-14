"""Phase B review L-7: a job's identity records (``rc3Identity``: who hides a face, the variant links), read once.

**Why.** A keyframe read the project's identity records three to five times (the frame handler's face and edge checks,
the approved look, the storyboard's looks, the clip's checks), each a Firestore stream of every record. Besides the
reads, two readers of one job could see two different states if the owner saved a record in between: one part of a
request could hide a face that another part shows.

**What it does.** ``read`` is ``Rc3RunService.list_identity_records`` with the job's memo (``rc4_cast_context.one_package``,
which every job opens with CC-3, CC-4, CC-6, CC-7 or CC-11 on; ``rc4_cast_context.job_scope``): inside it, the first read
of a project is the answer of every later read of the job. Outside it (every one of those switches off, a page route),
every read is a fresh read, as before.

- **One view per job, failures too.** A read that fails is remembered as failed: every later reader of the job gets
  ``IdentityRecordsUnreadableError`` (a ``RuntimeError``, so each reader's own ``except Exception`` handles it as before:
  fail-open or a refusal), never a fresh read that might succeed. So a request is never half made with a hidden face
  and half without. A job sees the store as it was when it first asked; a save made during the job shows from the next
  job on, as with the package.
- **Readers get copies.** Each reader gets its own deep copy, so no reader can change what another one reads.
- **Readers awaited together share the one read** (fix-pass review, finding 3): the first reader puts the read itself
  (a task) in the memo before it waits, and every reader of the job, at once or later, awaits that same task, so two
  readers can never get two answers. The read is shielded: a reader that is cancelled while it waits stops waiting, and
  the read goes on for the others.
"""

from __future__ import annotations

import asyncio
import copy
from typing import Any

from app.core import rc4_cast_context as cast_core


class IdentityRecordsUnreadableError(RuntimeError):
    """The job's one read of the identity records failed; every reader of the job is told so."""


async def _answer(runs: Any, project_id: str) -> tuple[dict[str, dict[str, Any]] | None, BaseException | None]:
    try:
        return await runs.list_identity_records(project_id), None
    except Exception as error:  # noqa: BLE001 - remembered, then raised to every reader alike
        return None, error


async def read(runs: Any, project_id: str) -> dict[str, dict[str, Any]]:
    """The project's identity records, once per job inside the job's memo; a fresh read outside it."""
    memo = cast_core.identity_memo()
    if memo is None:
        return await runs.list_identity_records(project_id)
    if project_id not in memo:
        memo[project_id] = asyncio.ensure_future(_answer(runs, project_id))
    records, error = await asyncio.shield(memo[project_id])
    if error is not None:
        raise IdentityRecordsUnreadableError(f"the identity records of {project_id} could not be read") from error
    return copy.deepcopy(records)
