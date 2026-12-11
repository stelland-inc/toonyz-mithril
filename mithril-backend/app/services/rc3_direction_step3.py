"""E-03 (S3-107, M6, contract K-3): where a direction's Step 3 package is stored. E-04b (S3-110): and its gate.

``projects/{projectId}/rc3Runs/{runId}/directions/{directionId}/step3/package``: the package the direction job built,
or the status of why there is none, written once by the job on the server's credentials. Beside the direction, as its
scene state snapshots are (``directions/{d}/sceneState/{scene}``), never inside it: the direction document carries the
payloads under Firestore's 1 MiB limit and later edits write to it. Its own module because ``app/services/firestore.py``
is frozen for new code (master plan section 3).

``projects/{projectId}/rc3Runs/{runId}/directions/{directionId}/step3/gate`` (E-04b): what the readiness gate said when
Direction was started (``rc3_step3_gate.record``: what was not ready, and the override, with who, when, the reason and
the script IDs it named), written once by the submit route on the server's credentials, only while
``rc3_step3_planning_enabled`` is on.

E-04c (E04B-D1 b): the storyboard (05) reads the package document back (``get_package``), only while
``rc3_step3_planning_enabled`` is on and only once it has built a package of its own, to say whether the direction it
draws from was planned from the same approved records (``rc4_render_pins.direction_package``). A read only; the page
never reads either document.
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


async def get_package(project_id: str, run_id: str, direction_id: str) -> dict[str, Any] | None:
    """E-04c: the document as stored, or None when there is none."""
    from app.services.firestore import get_db

    snapshot = await get_db().document(package_path(project_id, run_id, direction_id)).get()
    return snapshot.to_dict() if snapshot.exists else None


def gate_path(project_id: str, run_id: str, direction_id: str) -> str:
    """E-04b: the gate document's path."""
    return f"projects/{project_id}/rc3Runs/{run_id}/directions/{direction_id}/step3/gate"


async def put_gate(project_id: str, run_id: str, direction_id: str, doc: dict[str, Any]) -> None:
    """E-04b: write the gate document whole (once, when the direction job is created)."""
    from app.services.firestore import get_db

    await get_db().document(gate_path(project_id, run_id, direction_id)).set(doc)
