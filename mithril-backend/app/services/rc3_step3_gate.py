"""E-04b (S3-110, M6): the readiness gate's read. One Step 3 package per Direction submit, through A-19's entry point.

**The package (K-3, A-19).** Read only through ``rc3_step3_package.build_for_episode``, never through the store's
``read_for_package`` (A19-D7, RR1-I1), with no ``settings`` argument, so the package reads the server's own switch and
opt-in list (RR1-I2). The shared rule (``rc3_step3_access``) is asked first: with the Step 3 records switch off, or the
project not opted in (never the frozen evidence project), nothing is read and the gate does not apply (``None``):
Direction then reads nothing from the records either, so there is nothing to be ready for. The person was checked by the
route before (``require_project_access``, A-19 C2).

**Without paragraphs.** The package is built from the run's script and no paragraphs (as the K-2 cast route builds it):
no source text is fetched. What the gate decides does not depend on them (``rc3_step3_gate``).

**Fail closed.** A package that cannot be built for any other reason (the store refuses or fails, a script it cannot
read) is a stop with ``failed`` set: the records are not known to be ready.

Its verdict is ``rc3_step3_gate.evaluate``'s. Nothing here writes; the route stores the record beside the direction
(``rc3_direction_step3.put_gate``).
"""

from __future__ import annotations

import logging
import re
from typing import Any

from app.config import get_settings
from app.core import rc3_step3_access as access
from app.core import rc3_step3_gate as gate
from app.core import rc3_step3_package as package_module

logger = logging.getLogger(__name__)

_CODE = re.compile(r"[A-Z][A-Z0-9_]{0,39}")


def _store() -> Any:
    """The Step 3 store on the server's Firestore client, made when first asked (as the K-2 routes make theirs)."""
    from app.services import rc3_step3_store
    from app.services.firestore import get_db

    return rc3_step3_store.Rc3Step3Store(get_db())


async def verdict_for(project_id: str, run: dict[str, Any]) -> dict[str, Any] | None:
    """The gate's verdict on the run's script, or None when the gate does not apply (the shared rule refuses). The
    verdict names the script it judged (``scriptDigest``, the run's ``views.scriptDigest``; E04B-R-M1), so the route
    can hold it against the direction the job creation makes from its own read of the run."""
    verdict = await _judge(project_id, run)
    if verdict is None:
        return None
    digest = (run.get("views") or {}).get("scriptDigest") if isinstance(run, dict) else None
    return {**verdict, "scriptDigest": digest if isinstance(digest, str) else None}


async def _judge(project_id: str, run: dict[str, Any]) -> dict[str, Any] | None:
    settings = get_settings()
    if not access.enabled(settings) or not access.opted_in(project_id, settings):
        return None
    try:
        built = await package_module.build_for_episode(
            _store(), f"projects/{project_id}", script=run.get("script"), paragraphs=[])
    except package_module.PackageError as refused:
        if refused.code in (package_module.OFF, package_module.NOT_OPTED_IN):
            return None
        return gate.failed(refused.code)
    except Exception as exc:  # noqa: BLE001 - the records are not known to be ready: a stop, never a pass
        logger.warning(f"[RC3-STEP3-GATE] the Step 3 package of {project_id} could not be read", exc_info=True)
        code = getattr(exc, "code", None)
        return gate.failed(code if isinstance(code, str) and _CODE.fullmatch(code) else gate.FAILED_READ)
    try:
        return gate.evaluate(built)
    except Exception:  # noqa: BLE001 - a package the gate cannot read: a stop
        logger.warning(f"[RC3-STEP3-GATE] the Step 3 package of {project_id} could not be judged", exc_info=True)
        return gate.failed(gate.FAILED_READ)
