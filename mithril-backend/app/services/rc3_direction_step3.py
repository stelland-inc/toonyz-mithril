"""E-03 (S3-107, M6, contract K-3): where a direction's Step 3 package is stored.

``projects/{projectId}/rc3Runs/{runId}/directions/{directionId}/step3/package``: the package the direction job built,
or the status of why there is none, written once by the job on the server's credentials. Beside the direction, as its
scene state snapshots are (``directions/{d}/sceneState/{scene}``), never inside it: the direction document carries the
payloads under Firestore's 1 MiB limit and later edits write to it. Its own module because ``app/services/firestore.py``
is frozen for new code (master plan section 3).
"""

from __future__ import annotations

from typing import Any


def package_path(project_id: str, run_id: str, direction_id: str) -> str:
    """The document's path."""
    return f"projects/{project_id}/rc3Runs/{run_id}/directions/{direction_id}/step3/package"


async def put_package(project_id: str, run_id: str, direction_id: str, doc: dict[str, Any]) -> None:
    """Write the document whole (it is written once, when the direction is made)."""
    from app.services.firestore import get_db

    await get_db().document(package_path(project_id, run_id, direction_id)).set(doc)
