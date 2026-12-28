"""RC3 direction (03) handler (#981).

Orchestration only; the pure logic is `app/core/rc3_direction.py` and the prompt is
`app/prompts/rc3_templates.py`. One job runs 03 on the run's approved script with the
run's own model, replaces each shot's `asset_ids` from the sheet snapshot, checks the
result with the package's `check_direction`, and writes the direction doc
`projects/{projectId}/rc3Runs/{runId}/directions/{jobId}`.

Each LLM call is booked on the credits ledger (#1014) at its recorded token usage; booking is fail-open.
Every call's request and reply goes to S3 under `rc3/{projectId}/{runId}/direction/{jobId}/`;
the direction doc holds the payloads and the S3 keys only (1 MiB doc limit).
"""

import asyncio
import contextlib
import json
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from functools import partial
from typing import Any

from app.api.deps import CurrentUser
from app.api.video_key_access import has_project_access
from app.config import get_settings
from app.core import (
    rc3_background_binding,
    rc3_derived,
    rc3_direction,
    rc3_direction_editor,
    rc3_direction_reading,
    rc3_direction_source,
    rc3_duration,
    rc3_env_config,
    rc3_env_trace,
    rc3_first_picture,
    rc3_place_names,
    rc3_place_plan,
    rc3_scene_graph,
    rc3_scene_state,
    rc3_script,
    rc3_staging,
    rc3_state_review,
    rc3_step3_access,
    rc3_step3_package,
    rc3_step3_people,
    rc3_step3_planning,
    rc3_watchers,
    rc4_approved_picture,
    rc4_direction_positions,
    rc4_position_names,
    rc4_shot_agreement,
    rc4_staging_versions,
    story_abilities,
    story_entities,
    story_identity,
    story_position,
    story_relations,
)
from app.core import rc4_story_reasoning_review as story_review
from app.core.series_link import match_checked_series
from app.core.state_machine import JobStateMachine
from app.models.job import JobStatus
from app.observability import bind_job_context
from app.prompts import rc3_first_picture_blocks as first_picture_blocks
from app.prompts import rc3_place_plan_blocks as place_plan_blocks
from app.prompts import rc3_step3_planning as planning_prompts
from app.prompts import rc4_beat_plan as beat_plan_prompts
from app.prompts import rc4_direction_facts as facts_prompts
from app.prompts import rc4_direction_positions as positions_prompts
from app.prompts import rc4_position_names as position_names_prompts
from app.prompts import rc4_start_state as start_prompts
from app.prompts.rc3_direction_editor import extend_editor_schema
from app.prompts.rc3_direction_reading import (
    add_takes,
    extend_direction_schema,
    reading_schema_errors,
)
from app.prompts.rc3_shot_budget import BUDGET_REQUEST_DURATIONS_SEC, budget_report
from app.prompts.rc3_shot_rules import multi_framing_shots
from app.prompts.rc3_staging import staging_bundle
from app.prompts.rc3_templates import direction_editor_template, direction_template
from app.prompts.rc4_story_reasoning import ACTIVE_RC4_STORY_REASONING_PROMPT, with_watchers
from app.prompts.rc4_story_reasoning import request_schema as story_review_schema
from app.providers.llm import get_llm_provider
from app.runtime.errors import STATE_UNAVAILABLE
from app.services import rc3_derived_inputs, rc3_direction_step3, rc3_step3_store
from app.services import rc3_place_plan as rc3_place_plan_service
from app.services import rc4_shot_agreement as rc4_shot_agreement_service
from app.services import rc4_shot_record as rc4_shot_record_service
from app.services import rc4_shot_record_v2 as rc4_shot_record_v2_service
from app.services.firestore import get_job_queue_service, get_rc3_run_service
from app.services.rc4_continuity import allocation as beat_allocation
from app.services.rc4_continuity import continuity as story_continuity
from app.services.rc4_continuity import source as narrative_source
from app.services.s3 import download_text_object
from app.workers.handlers.rc3_calls import (
    SUPPORTED_PROVIDERS,
    CallRecorder,
    RunStoppedError,
    call_stage,
    output_language,
    stage_route,
)

logger = logging.getLogger(__name__)
settings = get_settings()

# RC4 SA-P4 P4-C-6 (owner decisions QPC6-1 to QPC6-4): a stamped scene state that cannot be read.
STATE_UNAVAILABLE_MESSAGE = "The verified scene state of this direction could not be read"
# The derived fields ``_stage`` left out, handed to the job and never stored: each becomes a blocking
# ``state_unavailable:<field>`` check error, and the direction goes to review (QPC6-1, QPC6-2).
_STATE_UNAVAILABLE_MARK = "_stateUnavailable"
# RC4 SA-P4 P4-C-7c-4 (owner decisions D1, P-3): an episode opening whose inputs cannot be read fails the job before any
# paid call, with the runtime's ``state_unavailable``, never retried, and the direction's error at this stage with one of
# these fixed messages. The exception's detail stays in the log (QPC6-3).
OPENING_STAGE = "opening"
OPENING_MESSAGES = {
    rc3_state_review.OPENING_READ_FAILED: (f"{STATE_UNAVAILABLE}:opening (read_failed): the previous episode or the "
                                           "series identity index could not be read; re-run the direction"),
    rc3_state_review.OPENING_INVALID: (f"{STATE_UNAVAILABLE}:opening (invalid): the previous episode's verified exit or "
                                       "the series identity index cannot be read in full; re-run the direction"),
}


class _OpeningUnavailableError(Exception):
    """RC4 SA-P4 P4-C-7c-4 (D1): the episode opening's inputs cannot be read; ``status`` is ``read_failed`` or
    ``invalid``."""

    def __init__(self, status: str):
        super().__init__(status)
        self.status = status


def _calls_only(update: Any) -> Any:
    """An update that keeps the shared ``calls`` list but never the failure status a call writes."""

    async def write(fields: dict[str, Any]) -> None:
        if "calls" in fields:
            await update({"calls": fields["calls"]})

    return write


async def _source_paragraphs(run: dict[str, Any]) -> list[dict[str, str]]:
    """The run's source paragraphs for the staging pass; fail-open (no paragraphs)."""
    key = (run.get("source") or {}).get("s3Key")
    if not key:
        return []
    try:
        text = await download_text_object(key)
    except Exception:
        logger.warning(f"[RC3-DIRECTION] source text unavailable at {key}; staging without it", exc_info=True)
        return []
    return rc3_script.split_paragraphs(text, rc3_script.paragraph_split_mode(run))


async def _direction_source(run: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """E-02 (D9): the cited source paragraphs for 03 and the record of what was sent; fail-open (nothing sent).

    The run's stored text, split by the run's own rule; ``None`` paragraphs (``unavailable``) when it has no stored
    text or the text cannot be read. Never fails the job.
    """
    source = run.get("source") or {}
    paragraphs: list[dict[str, str]] | None = None
    key = source.get("s3Key")
    if key:
        try:
            text = await download_text_object(key)
        except Exception:  # noqa: BLE001 - the source only adds to the request; 03 runs without it
            logger.warning(f"[RC3-DIRECTION] source text unavailable at {key}; directing without cited paragraphs",
                           exc_info=True)
        else:
            paragraphs = rc3_script.split_paragraphs(text, rc3_script.paragraph_split_mode(run))
    return rc3_direction_source.build(run["script"], paragraphs, source.get("paragraphCount"))


# E-03 (S3-107, M6, contract K-3): the Step 3 package at direction time, stored beside the direction
# (``rc3_direction_step3``: ``directions/{jobId}/step3/package``, as the scene state snapshots are), so a later record
# change can mark the direction "not current" through ``rc3_step3_package.records_changed_since``. Its ``status``:
STEP3_STORED = "STORED"  # the package, whole, as its canonical JSON (``packageJson``), with its digest and versions
STEP3_TOO_LARGE = "TOO_LARGE"  # built, but over ``STEP3_MOST_BYTES``: its digest and versions only
STEP3_SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"  # the run has no stored source text, or it cannot be read: no package
STEP3_FAILED = "FAILED"  # the store refused or something raised: ``code`` names it; no package
# Under Firestore's 1 MiB document, with room for the rest of the document.
STEP3_MOST_BYTES = 900_000
# E-04 (S3-206): why a direction planned with nothing from the package (``step3Planning.refused``).
STEP3_PLANNING_NO_PACKAGE = "NO_PACKAGE"  # E-03 built none: the gate refused, the person may not, or it failed
STEP3_PLANNING_BUILD_FAILED = "BUILD_FAILED"  # the planning reads could not be made from the package
_STEP3_CODE = re.compile(r"[A-Z][A-Z0-9_]{0,39}")


def _step3_store() -> Any:
    """The Step 3 store on the server's Firestore client (A-19's package reads through it; nothing here calls it)."""
    from app.services.firestore import get_db

    return rc3_step3_store.Rc3Step3Store(get_db())


def _step3_open(project_id: str) -> bool:
    """The shared rule the package's entry point applies again (``rc3_step3_access``), on the server's settings as they
    are now: asked first, so a project whose records may not be read costs no read at all (not even its source text)."""
    from app import config

    current = config.get_settings()
    return rc3_step3_access.enabled(current) and rc3_step3_access.opted_in(project_id, current)


async def _step3_record(project_id: str, run: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """``(the package document of this direction, the package)``: ``(None, None)`` when the package's own gate refuses
    (nothing is stored then); the package is None whenever none was built."""
    source = run.get("source") or {}
    key = source.get("s3Key")
    if not key:
        return {"status": STEP3_SOURCE_UNAVAILABLE}, None
    try:
        text = await download_text_object(key)
    except Exception:  # noqa: BLE001 - a status, never a failed direction
        logger.warning(f"[RC3-DIRECTION] source text unavailable at {key}; no Step 3 package", exc_info=True)
        return {"status": STEP3_SOURCE_UNAVAILABLE}, None
    split = rc3_script.paragraph_split_mode(run)
    try:
        # A-19 RR1-I1, RR1-I2: the entry point only (it checks the switch and the opt-in again, then reads), and no
        # settings of our own: it reads the server's.
        package = await rc3_step3_package.build_for_episode(
            _step3_store(), f"projects/{project_id}", script=run["script"],
            paragraphs=rc3_script.split_paragraphs(text, split),
        )
    except rc3_step3_package.PackageError as exc:
        if exc.code in (rc3_step3_package.OFF, rc3_step3_package.NOT_OPTED_IN):
            return None, None
        return {"status": STEP3_FAILED, "code": exc.code}, None
    except Exception as exc:  # noqa: BLE001 - a status, never a failed direction
        logger.warning(f"[RC3-DIRECTION] the Step 3 package of {project_id} was not built", exc_info=True)
        code = getattr(exc, "code", None)
        return {"status": STEP3_FAILED,
                "code": code if isinstance(code, str) and _STEP3_CODE.fullmatch(code) else type(exc).__name__}, None
    body = json.dumps(package, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    record = {
        "digest": package["digest"],
        "versions": {k: pin["version"] for k, pin in package["pins"]["records"].items()},
        # What it was built from, for ``records_changed_since`` (the same script and paragraphs).
        "inputs": {"scriptDigest": (run.get("views") or {}).get("scriptDigest"), "sourceKey": key, "paragraphSplit": split},
    }
    if len(body.encode("utf-8")) > STEP3_MOST_BYTES:
        return {"status": STEP3_TOO_LARGE, **record}, package
    return {"status": STEP3_STORED, **record, "packageJson": body}, package


async def _step3_package(job: Any, run_id: str, run: dict[str, Any]) -> dict[str, Any] | None:
    """E-03: build and store the Step 3 package of this direction. Never raises and never changes the direction.

    With the switch off, or the project not opted in (the frozen evidence project never is), nothing is read or written.
    Then the person (A-19 C2): the job's user, set by the server from the verified session when the job was submitted,
    must still be allowed the project (``require_project_access``'s rule: its owner, or an admin by ``mithrilUsers``);
    a refusal, or a check that cannot be read, stores nothing. A refusal of the package's own gate stores nothing either;
    anything else is stored as a status.

    E-04 (S3-206): returns the package it built (stored whole or too large to store), for the planning reads; None
    whenever none was built. Nothing else of E-03 changes.
    """
    project_id = job.project_id
    try:
        if not _step3_open(project_id):
            return None
        if not await has_project_access(project_id, CurrentUser(uid=job.user_id or "")):
            logger.warning(f"[RC3-DIRECTION] {job.id}: the job's user may not use project {project_id}; no Step 3 package")
            return None
    except Exception:  # noqa: BLE001 - the person is not known to be allowed: nothing is read or stored
        logger.warning(f"[RC3-DIRECTION] {job.id}: the person check failed; no Step 3 package", exc_info=True)
        return None
    package: dict[str, Any] | None = None
    try:
        record, package = await _step3_record(project_id, run)
    except Exception as exc:  # noqa: BLE001 - E03-R-L1: a malformed run (a ``source`` that is not a map) is a status
        logger.warning(f"[RC3-DIRECTION] {job.id}: the run could not be read for the Step 3 package", exc_info=True)
        record = {"status": STEP3_FAILED, "code": type(exc).__name__}
    if record is None:
        return None
    try:
        await rc3_direction_step3.put_package(project_id, run_id, job.id, {"schema": rc3_step3_package.SCHEMA, **record})
    except Exception:  # noqa: BLE001 - like the scene state snapshots, it never fails the direction
        logger.warning(f"[RC3-DIRECTION] the Step 3 package of {job.id} was not stored", exc_info=True)
    return package


def _step3_planning(package: dict[str, Any] | None,
                    run: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, list[dict[str, Any]]], dict[str, Any]]:
    """E-04 (S3-206): ``(the 03 field's value or None, each scene's approved outfits for v4 staging, the direction's
    ``step3Planning`` record)`` from the package E-03 built (None: nothing to send, ``refused`` says why). Never raises:
    a package the planning reads cannot use sends nothing (``BUILD_FAILED``)."""
    if package is None:
        return None, {}, rc3_step3_planning.record(None, refused=STEP3_PLANNING_NO_PACKAGE)
    try:
        people, direction_part = rc3_step3_planning.direction_block(package, run["script"])
        outfits, staging_part = rc3_step3_planning.outfits_block(package, run["script"])
    except Exception:  # noqa: BLE001 - the planning reads only add to the requests; Direction runs as today
        logger.warning("[RC3-DIRECTION] the Step 3 planning reads could not be made; planning as today", exc_info=True)
        return None, {}, rc3_step3_planning.record(package, refused=STEP3_PLANNING_BUILD_FAILED)
    return people, outfits, rc3_step3_planning.record(
        package, parts={"direction": direction_part, "staging": staging_part})


def _step3_same_person(package: dict[str, Any] | None) -> dict[str, str]:
    """PV12-F2: ``rc3_step3_people.same_person`` of the package E-03 built, or ``{}`` (none built, or a map that cannot
    be made: staging then checks evidence as today). Never raises."""
    if package is None:
        return {}
    try:
        return rc3_step3_people.same_person(package)
    except Exception:  # noqa: BLE001 - it only widens an evidence check; Direction runs as today
        logger.warning("[RC3-DIRECTION] the Step 3 same-person map could not be made; staging as today", exc_info=True)
        return {}


async def _ledger_conflicts(
    project_id: str,
    direction: dict[str, Any],
    scene_graphs: dict[str, Any] | None,
    skip: frozenset[str] = frozenset(),
    by_entity: bool = False,
    locations: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Batch 16: approved series facts this staging disagrees with; fail-open ([]).

    W0: with the continuity fixes, only the earlier episodes' facts, without scene-scoped ones.

    SA-P4 P4-C-6 (QPC6-5): a stamped scene state that cannot be read raises, never ``[]``; any other failure is
    still fail-open.

    SA-P4 P4-D-4a: the facts are read by ``rc3_derived_inputs.ledger_facts`` and checked by
    ``rc3_derived.ledger_conflicts``; this wrapper keeps the fail-open ``[]`` and its warning.
    """
    read = await rc3_derived_inputs.ledger_facts(get_rc3_run_service, project_id, rc3_derived.flags_from(settings),
                                                 by_entity=by_entity)
    if read.status == rc3_derived_inputs.FAILED:
        logger.warning(f"[RC3-DIRECTION] could not check the series ledger for {project_id}", exc_info=read.error)
        return []
    try:
        return rc3_derived.ledger_conflicts(read.value, direction, scene_graphs, skip, locations)
    except rc3_scene_graph.StampedGraphError:
        # RC4 SA-P4 P4-C-6 (QPC6-5): an unread check is not "no conflicts"; the job records it.
        raise
    except Exception:
        logger.warning(f"[RC3-DIRECTION] could not check the series ledger for {project_id}", exc_info=True)
        return []


async def _opening_state(project_id: str) -> dict[str, Any] | None:
    """W0: the first scene's ``previous_state``: the previous episode's end state with the
    approved facts, the same state RC3 01 receives. None without the gates or a predecessor;
    fail-open."""
    if not settings.rc3_continuity_fixes_enabled:
        return None
    try:
        from app.workers.handlers.rc3_script_generation import _previous_state

        state, _ = await _previous_state(project_id)
        return state
    except Exception:
        logger.warning(f"[RC3-DIRECTION] could not read the previous episode of {project_id}", exc_info=True)
        return None


async def _world_state(project_id: str) -> list[dict[str, Any]] | None:
    """W3: the resolved state from earlier episodes for every scene's staging; fail-open (None)."""
    if not settings.rc3_world_state_enabled:
        return None
    try:
        from app.workers.handlers.rc3_script_generation import _world_state as resolved

        return await resolved(project_id)
    except Exception:
        logger.warning(f"[RC3-DIRECTION] could not resolve the world state of {project_id}", exc_info=True)
        return None


async def _entity_names(project_id: str) -> dict[str, Any] | None:
    """Audit RC3-01: ``{variant id: glossary name forms}`` for v4 staging's repair check; None when unreadable."""
    from app.core import tag_fidelity

    try:
        doc = await _id_converter().get_data(project_id) or {}
        return {vid: forms.names for vid, forms in tag_fidelity.glossary_index(doc.get("glossary")).items()}
    except Exception:
        logger.warning(f"[RC3-DIRECTION] could not read the glossary names of {project_id}", exc_info=True)
        return None


def _id_converter() -> Any:
    """The glossary service, looked up when a reader reaches it (so a failure to reach it is a failed read)."""
    from app.services.firestore import get_id_converter_service

    return get_id_converter_service()


async def _ability_inputs(project_id: str) -> dict[str, Any] | None:
    """W7: ``{profiles, owners}``: the series' profiles and which of this episode's characters own
    which approved ones; None without the gates; empty when they cannot be read (fail-open).
    SA-P4 P4-D-4a: read by ``rc3_derived_inputs.abilities``."""
    read = await rc3_derived_inputs.abilities(get_rc3_run_service, _id_converter, project_id,
                                              rc3_derived.flags_from(settings))
    if read.status == rc3_derived_inputs.FAILED:
        logger.warning(f"[RC3-DIRECTION] could not read the abilities of {project_id}", exc_info=read.error)
        return {"profiles": [], "owners": {}}
    return read.value


async def _relation_inputs(project_id: str) -> dict[str, Any] | None:
    """W8: the series' relationships and identity states, the episode's characters by name key,
    and which characters own which identity states; None without the gates; empty when they
    cannot be read (fail-open). SA-P4 P4-D-4a: read by ``rc3_derived_inputs.relations``."""
    read = await rc3_derived_inputs.relations(get_rc3_run_service, _id_converter, project_id,
                                              rc3_derived.flags_from(settings))
    if read.status == rc3_derived_inputs.FAILED:
        logger.warning(f"[RC3-DIRECTION] could not read the relationships of {project_id}", exc_info=read.error)
        return {"relationships": [], "identities": [], "keys": {}, "owners": {}}
    return read.value


def _timeline_state_on() -> bool:
    return rc3_derived_inputs.timelines_on(rc3_derived.flags_from(settings))


def _find_watchers(job_id: str, run: dict[str, Any]) -> "rc3_watchers.Watchers | None":
    """CD-104: ``rc3_watchers.find`` on the approved script, its timelines (the PD's overrides first) and the thoughts the
    script step made spoken; None with the timelines off. A lookup that fails is logged and is no watchers: it never fails
    the job (CD104R-Low-6)."""
    if not _timeline_state_on():
        return None
    try:
        return rc3_watchers.find(
            run["script"],
            story_position.scene_timelines(run["script"], None, run.get("sceneTimelineOverrides")),
            rc3_watchers.thought_beats(run),
            **({"eyes": True} if rc4_shot_agreement.enabled(settings) else {}),
        )
    except Exception:  # noqa: BLE001 - the watchers only spare checks; without them the direction is made as before
        logger.warning(f"[RC3-DIRECTION] {job_id}: the watchers of the dream, memory and vision scenes could not be "
                       "found; directed and staged without them", exc_info=True)
        return None


async def _timeline_state(
    project_id: str, run: dict[str, Any], world_state: list[dict[str, Any]] | None
) -> tuple[dict[str, dict[str, Any]] | None, dict[str, list[dict[str, Any]]] | None]:
    """W6: ``(timelines, scene_world)`` for staging. A flashback gets the world state as of its
    anchor, or none without one; an alternate scene gets none; dreams keep the present's. Both
    None without the gates; ``scene_world`` None without a world state (W3)."""
    if not _timeline_state_on():
        return None, None
    anchors = run.get("sceneTimelineAnchors") or {}
    timelines = story_position.scene_timelines(run.get("script"), None, run.get("sceneTimelineOverrides"), anchors)
    if world_state is None:
        return timelines, None
    try:
        from app.workers.handlers.rc3_script_generation import _world_states_as_of

        resolved = await _world_states_as_of(project_id, rc3_derived.anchored(timelines))
    except Exception:
        logger.warning(f"[RC3-DIRECTION] could not resolve flashback states of {project_id}", exc_info=True)
        resolved = None
    # SA-P4 P4-D-4a: a flashback with no resolved state gets none (``rc3_derived.scene_world``).
    return timelines, rc3_derived.scene_world(timelines, resolved)


async def _bible_room_read(project_id: str) -> tuple[dict[str, dict[str, Any]], bool]:
    """RC4 SA-P4 P-05 (owner decision P5-1): ``(rooms by place ID, failed)`` from the Background Bible of the project's
    series (or the project). Read only. A failed read is reported (``({}, True)``), never mistaken for a place that
    simply has no room: a place with no room is absent from ``rooms`` with ``failed`` False (roomless)."""
    try:
        from app.services.firestore import get_db
        from app.services.rc3_background_bible import BibleStore

        series_id = ((await get_rc3_run_service().get_project(project_id)) or {}).get("seriesId")
        # Phase 0 P0C-SW-2: the series the job's check recorded (``rc3_job_access.may_run``); a link changed since is
        # refused before any room is read and reported as a failed read (every place unavailable), never as roomless.
        match_checked_series(project_id, series_id)
        root = f"series/{series_id}" if series_id else f"projects/{project_id}"
        return await BibleStore(get_db()).rooms_by_place(root), False
    except Exception:
        logger.warning(f"[RC3-DIRECTION] could not read the Background Bible of {project_id}", exc_info=True)
        return {}, True


async def _bible_rooms(project_id: str) -> dict[str, dict[str, Any]]:
    """RC4 E1c: the Background Bible's rooms by place ID, for the project's series (or the project). Read only;
    an empty map when the Bible cannot be read (the scene state and constrained staging then go without rooms).
    SA-P4 P-05: a thin wrapper over ``_bible_room_read``, unchanged for every existing caller."""
    rooms, _failed = await _bible_room_read(project_id)
    return rooms


def _unavailable_places(script: dict[str, Any] | None, failed: bool) -> frozenset[str]:
    """RC4 SA-P4 P-05 (owner decision P5-2): the places whose Bible room could not be read. The read is all-or-nothing,
    so a failed read makes every script scene's place unavailable (``ROOM_UNAVAILABLE`` on the v4 path); a read that
    succeeded makes none unavailable."""
    if not failed:
        return frozenset()
    return frozenset(s.get("location_ref") for s in (script or {}).get("scenes") or [] if s.get("location_ref"))


def _read_time() -> str:
    """RC4 SA-P4 P4-E E3c (C-6): when the enforcement record is read, as an ISO string (a Firestore timestamp would come
    back as another type and change the snapshot's digest)."""
    return datetime.now(UTC).isoformat()


async def _staging_enforcement(job_id: str, runs: Any) -> tuple[dict[str, Any], dict[str, str]]:
    """RC4 SA-P4 P4-E E3c (C-1 to C-8): ``(snapshot, stages)``: the enforcement snapshot this v4 job stores and the stages
    it stages under, from one read of the enforcement record, once per job run, before any scene is staged. Anything
    that goes wrong makes the snapshot "unavailable" with every rule at S2 (PE-10, C-3, C-11), logged at ERROR; it never
    fails the job and never keeps a rule it could not read in full."""
    read_at = _read_time()
    try:
        record = await runs.get_continuity_enforcement()
        snapshot, stages = rc3_state_review.staging_enforcement(record, read_at)
    except Exception as exc:  # noqa: BLE001 - recorded in the snapshot as a failed read, never fatal
        logger.error(f"[RC3-DIRECTION] {job_id}: the continuity enforcement record could not be read; every rule "
                     f"stays at S2", exc_info=True)
        return rc3_state_review.staging_enforcement(None, read_at, error=exc)
    if snapshot["status"] != rc3_state_review.ENFORCEMENT_OK:
        logger.error(f"[RC3-DIRECTION] {job_id}: the continuity enforcement record cannot be read in full; every rule "
                     f"stays at S2")
    return snapshot, stages


async def _writes_english(recorder: CallRecorder) -> bool:
    """Whether the project writes in English; not readable: False (the call itself then says so)."""
    try:
        return await output_language(recorder) == "en"
    except Exception:  # noqa: BLE001 - only how a note is worded
        return False


async def _editor_pass(
    recorder: CallRecorder,
    *,
    run: dict[str, Any],
    reply: dict[str, Any],
    split: "rc3_direction_reading.SplitReply | None",
    checked: Callable[[dict[str, Any]], tuple[dict[str, Any], list[dict[str, Any]], list[str]]],
    package_schema: dict[str, Any],
    provider_id: str,
    model: str,
    api_key: str,
    watchers: "rc3_watchers.Watchers | None" = None,
    approved_facts: dict[str, Any] | None = None,
    narrative: dict[str, Any] | None = None,
    story_facts: Callable[[dict[str, Any]], list[dict[str, Any]]] | None = None,
    found: list[dict[str, Any]] | None = None,
    place_view: list[dict[str, Any]] | None = None,
) -> "tuple[dict[str, Any], rc3_direction_reading.SplitReply | None, dict[str, Any]]":
    """Step 4 editor pass (STEP4_FINAL_QUALITY_REPORT.md): ``(reply, split, fields)`` after a second call over the draft.

    Never fails the job and never loses the draft: a failed call, an invalid or blocked reply, an edit that breaks a
    check the draft passed, or any error here returns the draft. ``fields`` records what happened (``editorPass``).
    ``watchers`` (CD-104): measured into the facts of the draft and of the edit alike (``code_facts``); None or empty:
    the facts are exactly as before. ``narrative`` (Stream C): the ``beat_plan`` / ``story_continuity`` fields 03 was
    sent, sent to the editor too with their blocks; None or empty: the editor's request is exactly as before.
    ``story_facts`` (G6): what the continuity check finds in a direction, measured on the draft and the edit alike.
    ``found`` (G6's repair round): what the story review found in this direction, told to the editor with the measured
    facts but never counted (code cannot measure it again). ``place_view`` (stage 3): the place plan 03 was sent, only when
    the draft has positions: the editor's reply then has them too, and is told the IDs and names of rooms and doors.
    """
    positions = split is not None and split.positions is not None
    placed = positions_prompts.names_only(place_view) if positions and place_view else None
    seeing = {"watchers": watchers} if watchers else {}
    if await _writes_english(recorder):  # the facts are told in the language of the rest of the request
        seeing["english"] = True
    script, brief = run["script"], run.get("brief")
    # One truth per shot: how each shot starts is measured and told too; off, the facts and the request are as before.
    one_truth = rc4_shot_agreement.enabled(settings)
    names = rc3_script.entity_names(run.get("storyPack") or {}) if one_truth else None
    reading = split.reading if split is not None and not reading_schema_errors(split.reading) else None
    record: dict[str, Any] = {"version": rc3_direction_editor.EDITOR_VERSION, "outcome": rc3_direction_editor.FAILED,
                              "reason": None, "review": [], "facts": [], "factsAfter": []}
    try:
        draft_direction, _, draft_errors = checked(reply["payload"])
        facts = rc3_direction_editor.code_facts(
            draft_direction, script, brief, reading, split.notes if split is not None else [], names=names, **seeing
        ) + (story_facts(draft_direction) if story_facts is not None else [])
        record.update({"facts": facts, "factsAfter": facts})

        async def keep_status(fields: dict[str, Any]) -> None:
            # A failed editor call must not mark the direction failed: only its record of the call is written.
            kept = {key: value for key, value in fields.items() if key not in ("status", "error")}
            if kept:
                await recorder.update(kept)

        editor_template = beat_plan_prompts.extend(
            (facts_prompts.with_facts(direction_editor_template(split is not None))
             if approved_facts is not None else direction_editor_template(split is not None)),
            narrative or {})
        if one_truth:
            editor_template = start_prompts.with_start(editor_template)
        editor_schema = add_takes(package_schema) if split is not None else package_schema
        if positions:
            editor_template = positions_prompts.with_positions(editor_template, camera=rc4_approved_picture.enabled(get_settings()))
            editor_schema = positions_prompts.with_field(editor_schema, camera=rc4_approved_picture.enabled(get_settings()))
        editor_recorder = CallRecorder(recorder.s3_prefix, keep_status, job=recorder.job)
        editor_recorder.calls = recorder.calls  # one list: the direction's calls, in order
        edited_reply = await asyncio.wait_for(
            call_stage(
                editor_recorder,
                provider=get_llm_provider(provider_id),
                provider_id=provider_id,
                model=model,
                api_key=api_key,
                template=editor_template,
                stage="rc3_direction_editor",
                schema_name="direction",
                file_name="03_direction_editor.json" if found is None else "03_direction_repair.json",
                payload=rc3_direction_editor.editor_payload(
                    # Slice 3 (D2): the editor reads the same approved facts as 03; none sent, as before.
                    {**({**rc3_direction.direction_payload(run), facts_prompts.FIELD: approved_facts}
                        if approved_facts is not None else rc3_direction.direction_payload(run)),
                     **(narrative or {}), **({rc3_place_names.FIELD: placed} if placed else {})},
                    reply["payload"], [*facts, *(found or [])], reading
                ),
                schema=extend_editor_schema(editor_schema),
                validator=partial(rc3_direction_editor.package_schema_errors, positions=True) if positions
                else rc3_direction_editor.package_schema_errors,
            ),
            timeout=rc3_direction_editor.TIMEOUT_SEC,
        )
        package, review = rc3_direction_editor.split_review(edited_reply)
        edited_split, renamed = rc3_direction_reading.canonical_split(
            rc3_direction_reading.split_reply(package, positions), script)
        review = [{**item, "shot_id": renamed.get(item.get("shot_id"), item.get("shot_id"))} for item in review]
        payload = edited_split.reply.get("payload")
        edited_direction, edited_errors = (None, None)
        edited_facts: list[dict[str, Any]] = []
        if payload is not None:
            edited_direction, _, edited_errors = checked(payload)
            edited_facts = rc3_direction_editor.code_facts(edited_direction, script, brief, reading, edited_split.notes,
                                                           names=names, **seeing) + (
                story_facts(edited_direction) if story_facts is not None else [])
        outcome, reason = rc3_direction_editor.choose(
            edited_direction, draft_errors=draft_errors, edited_errors=edited_errors, draft_facts=facts,
            edited_facts=edited_facts,
            # Only a direction made with the reading has takes.
            draft_unmeasured=rc3_direction_editor.shots_without_take(draft_direction, split.notes) if split is not None else 0,
            edited_unmeasured=(
                rc3_direction_editor.shots_without_take(edited_direction, edited_split.notes) if split is not None else 0
            ),
        )
        if outcome == rc3_direction_editor.EDITED and one_truth and rc3_direction_editor.shows_a_watcher(facts, edited_facts):
            outcome, reason = rc3_direction_editor.KEPT_DRAFT, "watcher_shown"
        record.update({"outcome": outcome, "reason": reason})
        if outcome != rc3_direction_editor.EDITED:
            return reply, split, {"editorPass": record}
        record.update({"review": review, "factsAfter": edited_facts})
        edited = edited_split.reply
        return edited, (
            rc3_direction_reading.SplitReply(edited, split.reading, edited_split.notes, edited_split.positions) if split is not None else None
        ), {"editorPass": record}
    except RunStoppedError as stop:
        logger.warning(f"[RC3-DIRECTION] the editor pass failed; the draft is kept: {stop}")
        record["reason"] = "call_failed"
    except TimeoutError:
        logger.warning("[RC3-DIRECTION] the editor pass took too long; the draft is kept")
        record["reason"] = "timed_out"
    except Exception:  # noqa: BLE001 - the draft is paid and good; the editor never costs it
        logger.warning("[RC3-DIRECTION] the editor pass failed; the draft is kept", exc_info=True)
        record["reason"] = "error"
    return reply, split, {"editorPass": record}


async def _opening_inputs(job_id: str, project_id: str, runs: Any) -> dict[str, Any]:
    """RC4 SA-P4 P4-C-7c-4 (owner decisions U-2 to U-6, P-3, D1, D2, D5 to D7): what the episode opening needs from the
    previous episode, read at job start, before any paid call: ``{"exit", "idMap", "unresolved", "predecessor"}``, or
    ``{"part"}``, the released summary part of an episode that opens on nothing (nothing carried).

    U-4: with the identity registry not ``on`` nothing is read. D6: the previous episode as the script job's
    ``_previous_state`` finds it; U-2: the direction its cut kept the end state from (``rc3EndState``); D7: its verified
    exit, with its own script and the cut worker's W1 rule; U-5, D6: this episode's series identity index, which must
    list the previous episode; then the identity map, checked by the engine. A read that raises fails the job as
    ``read_failed``; an unreadable, malformed or tampered stamp, a malformed index or a map the engine refuses as
    ``invalid`` (``_OpeningUnavailableError``, D1). The detail is logged at ERROR, never stored."""
    mode = settings.rc3_entity_registry_mode
    if mode != "on":
        return {"part": rc3_state_review.released_opening(f"identity_registry_{mode}")}

    async def read(what: str, call: Callable[[], Awaitable[Any]]) -> Any:
        try:
            return await call()
        except Exception as exc:  # noqa: BLE001 - a failed read fails the opening, never reads as "nothing"
            logger.error(f"[RC3-DIRECTION] {job_id}: the episode opening could not read {what}: {exc}", exc_info=True)
            raise _OpeningUnavailableError(rc3_state_review.OPENING_READ_FAILED) from exc

    def invalid(what: str, exc: Exception) -> _OpeningUnavailableError:
        logger.error(f"[RC3-DIRECTION] {job_id}: the episode opening cannot read {what} in full: {exc}", exc_info=True)
        return _OpeningUnavailableError(rc3_state_review.OPENING_INVALID)

    def released(reason: str, predecessor: dict[str, Any] | None = None) -> dict[str, Any]:
        return {"part": rc3_state_review.released_opening(reason, predecessor=predecessor)}

    if settings.rc3_story_timeline_enabled:
        predecessor = await read("the previous episode", lambda: runs.previous_episode(project_id))
    else:
        predecessor = ((await read("the project", lambda: runs.get_project(project_id))) or {}).get("predecessorId")
    if not predecessor:
        return released("no_predecessor")
    previous = await read("the previous episode's project", lambda: runs.get_project(predecessor))
    end_state = (previous or {}).get("rc3EndState")
    pointer: dict[str, Any] = {"projectId": predecessor, "runId": None, "directionId": None}
    for key in ("runId", "directionId"):
        value = end_state.get(key) if isinstance(end_state, dict) else None
        pointer[key] = value if isinstance(value, str) and value else None
    if pointer["runId"] is None or pointer["directionId"] is None:
        return released("no_end_state", pointer)
    doc = await read("the previous episode's direction",
                     lambda: runs.get_direction(predecessor, pointer["runId"], pointer["directionId"]))
    if not doc:
        return released("predecessor_missing", pointer)
    run = await read("the previous episode's run", lambda: runs.get_run(predecessor, pointer["runId"]))
    if not run:
        return released("predecessor_missing", pointer)
    try:
        skip = rc3_derived._skip(run, doc.get("sceneGraphs"), rc3_derived.flags_from(settings))
        exit_v2 = rc3_state_review.episode_exit(doc, run.get("script"), skip)
        current = rc3_scene_graph.graph_is_current(doc)
    except Exception as exc:  # noqa: BLE001 - an unreadable stamp (StampedGraphError) or doc: invalid, carried in no part
        raise invalid("the previous episode's verified exit", exc) from exc
    if exit_v2 is None:
        return released("predecessor_unstamped" if current else "predecessor_not_current", pointer)
    index = await read("the series identity index", lambda: runs.entity_index(project_id))
    if index is None:
        return released("no_series", pointer)
    try:
        if not isinstance(index, dict) or not isinstance(index.get("projects"), list):
            raise ValueError("the series identity index lists no projects")
        in_series = predecessor in index["projects"]
        built = story_entities.episode_id_map(index, predecessor, project_id, rc3_state_review.exit_ids(exit_v2)) \
            if in_series else None
        if built is not None:
            rc3_state_review.check_opening_inputs(exit_v2, built["idMap"])
    except Exception as exc:  # noqa: BLE001 - a malformed index or a map the engine refuses: invalid
        raise invalid("the series identity index", exc) from exc
    if built is None:
        return released("predecessor_not_in_series", pointer)
    return {"exit": exit_v2, "idMap": built["idMap"], "unresolved": built["unresolved"], "predecessor": pointer}


def _episode_opening(inputs: dict[str, Any], script: dict[str, Any] | None, direction: dict[str, Any],
                     timelines: dict[str, dict[str, Any]] | None) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """RC4 SA-P4 P4-C-7c-4 (U-7, P-4, D2): after 03, ``(record, summary part)``: the verified opening record for the
    episode's first main-timeline scene with shots, which staging opens on, or None with the released part."""
    if "part" in inputs:
        return None, inputs["part"]
    first = rc3_state_review.opening_scene(script, direction, timelines)
    return rc3_state_review.episode_opening(inputs["exit"], inputs["idMap"], inputs["unresolved"], first,
                                            inputs["predecessor"])


def _verified_state_chain(job_id: str, script: dict[str, Any] | None, records: dict[str, Any],
                          timelines: dict[str, dict[str, Any]] | None,
                          enforcement: dict[str, str] | None = None,
                          opening: dict[str, Any] | None = None) -> list[dict[str, Any]] | None:
    """RC4 SA-P4 P4-D-1 (owner decision K-1): the chain ``stage_scenes`` staged (``rc3_state_review.state_chain`` from
    the same script and timelines), kept only when replaying it with no answer reproduces every staged record exactly.
    Otherwise None, logged at ERROR: the answer path then refuses the direction, since nothing in it can be
    re-evaluated, while its codes and summary stand as staged. P4-E E3c: replayed under ``enforcement``, the stages the
    records were staged under (a demotion is not an answer). P4-C-7c-4: and on ``opening``, the episode opening record
    they were staged on."""
    try:
        chain = rc3_state_review.state_chain(script, records, timelines)
        problems = rc3_state_review.self_check(records, chain, rc3_state_review.script_beats(script), enforcement,
                                               opening)
    except Exception:  # noqa: BLE001 - the paid staging is kept; only the answer path is closed
        logger.error(f"[RC3-DIRECTION] {job_id}: the state chain could not be checked", exc_info=True)
        return None
    if problems:
        logger.error(f"[RC3-DIRECTION] {job_id}: the state chain does not reproduce the staged scenes: {problems}")
        return None
    return chain


def _derived_inputs(job_id: str, *, run: dict[str, Any], assets: Any, world: Any, scene_world: Any, abilities: Any,
                    relations: Any, fields: dict[str, Any]) -> dict[str, Any] | None:
    """RC4 SA-P4 P4-D-4b (AS-14): ``derivedInputs`` for a v4 direction: each input's status and the digest of the exact
    value this job used (``rc3_derived_inputs.job_inputs``), the 12 settings and the derived fields written. The job
    stays fail-open: a fingerprint that cannot be built is left out (logged at ERROR), and the answer path then refuses
    to accept a staged value on this direction (AS-10)."""
    try:
        flags = rc3_derived.flags_from(settings)
        values, statuses = rc3_derived_inputs.job_inputs(
            rc3_derived_inputs.recorded(), world=world, scene_world=scene_world, abilities=abilities,
            relations=relations, run=run, assets=assets, flags=flags)
        return rc3_derived.derived_inputs(values, statuses, flags, fields)
    except Exception:  # noqa: BLE001 - the paid staging is kept; only accepting a staged value is closed
        logger.error(f"[RC3-DIRECTION] {job_id}: the derived inputs could not be fingerprinted", exc_info=True)
        return None


async def _staging_versions(runs: Any, project_id: str, run_id: str, job_id: str, fields: dict[str, Any],
                            direction: dict[str, Any] | None) -> dict[str, Any]:
    """Stage 2F (``rc4_staging_versions_enabled``): each scene as first staged is kept, and the Direction gets the record of
    it. Off, or with no scene staged: ``{}``. Fail-open, the staging is paid for: without the record nothing is compared, and a
    later change of Staging makes one from what is stored."""
    scenes = fields.get("sceneGraphs")
    if not rc4_staging_versions.on() or not scenes:
        return {}
    try:
        record = rc4_staging_versions.record_for(scenes, direction)
        await runs.put_scene_versions(project_id, run_id, job_id, rc4_staging_versions.version_docs(
            scenes, record, at=datetime.now(UTC).isoformat(), reason="direction"))
        return {rc4_staging_versions.FIELD: record}
    except Exception:  # noqa: BLE001
        logger.warning(f"[RC3-DIRECTION] {job_id}: the staged scenes were not kept as versions", exc_info=True)
        return {}


def _constrained_for(rooms: dict[str, dict[str, Any]]) -> Any:
    """RC4 D6: each scene's ``room_context`` and ``initial_state`` for constrained staging."""

    def build(scene: dict[str, Any], previous: dict[str, Any] | None, last: dict[str, Any] | None,
              timeline: str) -> dict[str, Any]:
        if last is not None:
            release = rc3_scene_state.staging_release(last, scene, timeline, timeline)
        else:
            # The first scene of the episode (or of a chain): released, as a new episode starts (design §6.5.1). The
            # previous episode's end state (W0) is never inherited here: it lists entries with prop descriptions, not
            # this episode's state by ID, and only the verified opening may carry it (v4, QFC-16).
            release = "all"
        return {"room_context": rc3_scene_state.room_context(rooms.get(scene.get("location_ref"))),
                "initial_state": rc3_scene_state.initial_state(previous, release)}

    return build


def _scene_state(run: dict[str, Any], direction: dict[str, Any], staging_fields: dict[str, Any],
                 rooms: dict[str, dict[str, Any]]) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """RC4 E1c (S0): the engine over the staged episode. ``(summary for the direction, per-scene docs)``;
    an error is recorded in the summary and never raised."""
    try:
        graphs = {sid: (e or {}).get("graph") for sid, e in (staging_fields.get("sceneGraphs") or {}).items()}
        timelines = staging_fields.get("sceneTimelines") or story_position.scene_timelines(
            run.get("script"), graphs, run.get("sceneTimelineOverrides"))
        result = rc3_scene_state.episode_state(
            run.get("script") or {}, {"direction": direction, "sceneGraphs": staging_fields.get("sceneGraphs")},
            {place: {k: v for k, v in room.items() if k != "version"} for place, room in rooms.items()}, timelines)
        return rc3_scene_state.scene_state_docs(result)
    except Exception as exc:
        logger.warning("[RC3-DIRECTION] scene state skipped", exc_info=True)
        return {"stage": rc3_scene_state.STAGE, "error": f"{type(exc).__name__}: {exc}"[:300]}, {}


async def _stage(
    recorder: CallRecorder,
    *,
    run: dict[str, Any],
    direction: dict[str, Any],
    assets: list[dict[str, Any]],
    provider_id: str,
    model: str,
    api_key: str,
    opening_state: dict[str, Any] | None = None,
    world_state: list[dict[str, Any]] | None = None,
    timelines: dict[str, dict[str, Any]] | None = None,
    scene_world: dict[str, list[dict[str, Any]]] | None = None,
    abilities: dict[str, Any] | None = None,
    relations: dict[str, Any] | None = None,
    rooms: dict[str, dict[str, Any]] | None = None,
    rooms_unavailable: frozenset[str] = frozenset(),
    enforcement: dict[str, str] | None = None,
    opening: dict[str, Any] | None = None,
    entity_names: dict[str, Any] | None = None,
    faces: dict[str, list[str]] | None = None,
    outfits: dict[str, list[dict[str, Any]]] | None = None,
    people: dict[str, str] | None = None,
    refine: bool = False,
    watchers: "rc3_watchers.Watchers | None" = None,
    places_planned: dict[str, dict[str, Any]] | None = None,
    direction_names: dict[str, dict[str, list[str]]] | None = None,
    unseen: dict[str, frozenset[str]] | None = None,
    told_of: dict[str, frozenset[str]] | None = None,
) -> dict[str, Any]:
    """Batch 3 staging pass: ``{sceneGraphs, sceneGraphDigest}`` for the direction doc.

    ``direction_names`` (``rc4_position_names.asked``): the names Direction's positions use in a scene go with its payload, and which
    of its own zones and openings staging says they are is taken off the reply and kept beside the scene's graph. None or empty:
    nothing here changes. ``unseen`` (``rc4_position_names.unseen``): whom the presence check then asks for in no repair;
    ``told_of`` (``rc4_position_names.told_of``): the only ones it may ask for as witnesses of a shot.

    CD-104: ``watchers`` (found only with the timelines on) go to ``stage_scenes``; None or empty: no new argument.

    RC4 SA-P4 P4-C-7b (owner decision B1): with ``rc3_constrained_staging_v4_enabled`` the verified v4 path replaces
    constrained staging's v1 path: the v4 template and schema, and ``stage_scenes(v4=...)`` with the Bible's rooms and
    the places whose room could not be read (``rooms_unavailable``, P-05) and no v1 opening (B10).
    RC4 SA-P4 P4-E E3c (C-9): and the stages of the job's enforcement snapshot (``enforcement``).
    RC4 SA-P4 P4-C-7c-4 (U-7, P-4): and ``opening``, the verified episode opening record (``V4Staging.opening``), only
    for an opening that carries something.
    RC4 SA-P4 N2-2b (Q7-j, Q7-k): with carry-forward and the world state on, each scene is evaluated with its own engine
    facts (``V4Staging.ledger_facts``) and its record stores them as ``stateFacts``, written in the job's one final
    write; otherwise no scene gets facts and no record carries them.
    SC-2 / E-01 (owner decision E12): with ``rc3_blocking_prompt_enabled`` (off everywhere) and the v4 path, the v4
    template with the BLOCKING rules, and ``faces`` (each shot's wanted faces, from the reading's takes) on the staging
    payloads. The schema and the calls are v4's.
    E-04 (S3-206): with ``rc3_step3_planning_enabled`` and the v4 path, ``outfits`` (each scene's approved outfits from
    the Step 3 package) on the payloads of the scenes it names, and the v4 template with the APPROVED OUTFITS block for
    exactly those payloads (``rc3_step3_planning.staging``); every other payload and its template are as without it.
    SC-2c: and ``presence``, the engine's presence check, whose findings ride in each scene's one repair call
    (``rc3_staging.stage_scenes``, ``rc3_presence``).
    PV12-F2: with ``rc3_step3_planning_enabled`` and the v4 path, ``people`` (``rc3_step3_people.same_person`` of the
    package E-03 built) on ``V4Staging``: a person's condition under one state ID is evidence under another. Off or
    empty: ``V4Staging.people`` is None and nothing changes.
    PV12-F2b: with ``rc3_step3_planning_enabled``, the v4 path and Step 3 planning that sends something, ``refine`` on
    ``V4Staging``: a payload that then carries ``inherited_conditions`` is sent its template with the CONDITIONS THAT
    CONTINUE block (``planning_prompts.staging_conditions``) and the v4 schema with ``refines`` and ``source_refs``
    (``planning_prompts.with_condition_refinements``) and its validator; every other payload exactly as without it.
    PV12b-F1 / F2 / F3: and, with ``refine``, ``boundary`` and ``items`` (``rc3_staging.story_entities`` of the run's
    StoryPack) on ``V4Staging``: a scene inherits the verified state as it is across the boundary (loose props stay at
    the place left, a person's held items and presence follow their other ID, acting colour is put down at a place
    change); every scene that changes nothing is staged exactly as without it.
    """
    # Batches 4-5: the same call also writes performances, event salience and transitions;
    # audio V2: and how each speaker says the line.
    constrained = settings.rc3_constrained_staging_enabled
    v4 = settings.rc3_constrained_staging_v4_enabled
    # RC4 E1c: with the gate off the staging call is exactly what it was (no new argument at all).
    gate = {"constrained": True} if constrained else {}
    if v4:
        gate = {"constrained_v4": True}  # B1: the v4 template and schema, in place of the v1 constrained ones
    # SC-2 / E-01 (E12): the BLOCKING rules and each shot's wanted faces, on the v4 path only. Off: no new argument.
    blocking = v4 and settings.rc3_blocking_prompt_enabled
    if blocking:
        gate["blocking"] = True
    template, schema, validator = staging_bundle(
        settings.rc3_performance_enabled,
        settings.rc3_transitions_enabled,
        settings.rc3_voice_performance_enabled,
        settings.rc3_world_state_enabled,
        settings.rc3_nuance_path_enabled,
        _timeline_state_on(),
        abilities is not None,
        relations is not None,
        **gate,
    )
    # Spatial ownership, stage 2: what is already so in a shot's first picture, on the v4 path only. Off: nothing changes.
    first_picture = v4 and settings.rc3_staging_first_picture_enabled
    if first_picture:
        schema = first_picture_blocks.with_fields(schema)
        validator = planning_prompts.schema_validator(schema)
    # PV12-F2b: the schema and validator of a payload that carries inherited_conditions (v4 with refine only).
    refined_schema = planning_prompts.with_condition_refinements(schema) if v4 and refine else None
    refined_validator = planning_prompts.schema_validator(refined_schema) if refined_schema is not None else None
    said_names: dict[tuple[str, int], list[Any]] = {}  # what each reply of a scene says Direction's names are
    shared = CallRecorder(recorder.s3_prefix, _calls_only(recorder.update), job=recorder.job)
    shared.calls = recorder.calls  # one calls list for 03 and the staging calls
    paragraphs = await _source_paragraphs(run)

    async def call_pass(payload: dict[str, Any], scene_id: str, attempt: int) -> dict[str, Any]:
        # E-04: the APPROVED OUTFITS block only for a payload that carries approved outfits (v4 only).
        chosen = planning_prompts.staging(template) if rc3_staging.STEP3_OUTFITS_FIELD in payload else template
        # PV12-F2b: the CONDITIONS THAT CONTINUE block, schema and validator only for a payload that carries
        # inherited_conditions (v4 with refine only).
        refined = refined_schema is not None and rc3_staging.INHERITED_CONDITIONS_FIELD in payload
        chosen = planning_prompts.staging_conditions(chosen) if refined else chosen
        if rc3_place_names.FIELD in payload:
            chosen = place_plan_blocks.staging(chosen)  # the place plan's block, last, only for a payload that carries it
        if first_picture:
            chosen = first_picture_blocks.staging(chosen)
        asked_schema, asked_validator = (refined_schema, refined_validator) if refined else (schema, validator)
        if names := (direction_names or {}).get(scene_id):
            chosen = position_names_prompts.staging(chosen)
            asked_schema = position_names_prompts.with_names(asked_schema)
            ordinary = asked_validator  # a fault in the names costs the names only, never the staging that is paid for

            def asked_validator(reply: Any, _check: Any = ordinary) -> list[str]:
                return _check(rc4_position_names.taken_off(reply)[0])
            payload = {**payload, rc4_position_names.FIELD: names}
            if payload.get("previous_reply"):  # shown as the schema asks for it, which has the list
                before = payload["previous_reply"]
                payload["previous_reply"] = {**before, "scene": {**before["scene"], rc4_position_names.ANSWER: said_names.get((scene_id, attempt - 1)) or []}}
        reply = await call_stage(
            shared,
            provider=get_llm_provider(provider_id),
            provider_id=provider_id,
            model=model,
            api_key=api_key,
            template=chosen,
            stage="rc3_staging",
            schema_name="staging",
            file_name=f"03s_staging_{scene_id}_a{attempt}.json",
            payload=payload,
            schema=asked_schema,
            validator=asked_validator,
        )
        if names:
            reply, said = rc4_position_names.taken_off(reply)
            said_names[scene_id, attempt] = said or []
        reply = rc3_first_picture.settled(reply) if first_picture else reply
        return rc3_staging.speaking_two_shots(reply) if settings.rc3_step45_consistency_enabled else reply

    graphs = await rc3_staging.stage_scenes(
        script=run["script"],
        direction=direction,
        assets=assets,
        paragraphs=paragraphs,
        call_pass=call_pass,
        # 12-18: the model staging ran on (Gemini 4 Neon, ``fixed_route``), not the run's.
        model={"provider": (staged := stage_route("rc3_staging", provider_id, model)).provider, "model": staged.model},
        opening_state=opening_state,
        with_time=settings.rc3_continuity_fixes_enabled,
        world_state=world_state,
        timelines=timelines,
        scene_world=scene_world,
        abilities_for=(
            (lambda scene, state: story_abilities.staging_abilities(scene, abilities["owners"], state))
            if abilities is not None
            else None
        ),
        extras_for=(
            (lambda scene, state: {
                "relationships": story_relations.scene_relationships(
                    scene, relations["relationships"], relations["keys"], world_state,
                    with_source=settings.rc3_series_assets_enabled,
                ),
                "identity_states": story_identity.scene_identities(scene, relations["owners"], state),
            })
            if relations is not None
            else None
        ),
        **({"v4": rc3_staging.V4Staging(rooms=rooms or {}, unavailable=rooms_unavailable,
                                        enforcement=dict(enforcement or {}), opening=opening,
                                        ledger_facts=settings.rc3_carry_forward_enabled
                                        and settings.rc3_world_state_enabled,
                                        entity_names=entity_names, people=people or None,
                                        **({"refine": True, "mentions": rc3_staging.paragraph_mentions(
                                            run.get("storyPack")),
                                            # PV12b: and what a scene inherits across a boundary, with the
                                            # StoryPack's entities as the script's items.
                                            "boundary": True,
                                            "items": rc3_staging.story_entities(run.get("storyPack"))}
                                           if refine else {}))} if v4
           else {"constrained_for": _constrained_for(rooms or {})} if constrained else {}),
        # RC4 E1 P1b (D5 (c)): the production door fix stamps v1-path scenes. With the flag off the call is exactly
        # what it was (no new argument at all); the v4 path stamps its own graphs and ignores it.
        **({"door_model_v2": True} if settings.rc3_door_model_v2_enabled else {}),
        **({"faces": faces} if blocking and faces else {}),
        # E-04 (S3-206): the scenes' approved outfits, on the v4 path only. Off or empty: no new argument.
        **({"outfits": outfits} if v4 and outfits else {}),
        # SC-2c: with the blocking rules on the v4 path, each first reply's presence check (rc3_presence) rides in the
        # scene's one repair call. Off: no new argument at all.
        **({"presence": True} if blocking else {}),
        # CD-104: who watches a dream, memory or vision from outside it. None or empty: no new argument at all.
        **({"watchers": watchers} if watchers else {}),
        # Stage 2: a repair is shown its last reply as the schema asks for it, and nobody whose act is over is asked back. Off: no
        # new argument at all.
        **({"first_picture": True} if first_picture else {}),
        # The place plan: each scene at a planned place is told its spots and doors. None: no new argument at all.
        **({"places_planned": places_planned} if places_planned else {}),
        **({"unseen": unseen} if unseen else {}),
        **({"told_of": told_of} if told_of else {}),
    )
    for scene_id, names in (direction_names or {}).items():
        if (graphs.get(scene_id) or {}).get("graph"):
            repairs = (graphs[scene_id].get("stateValidation") or {}).get("repairs") or {}
            kept = 2 if (repairs.get("model") or {}).get("accepted") else 1  # of the reply whose graph this is
            graphs[scene_id][rc4_position_names.KEY] = rc4_position_names.links(
                said_names.get((scene_id, kept)), names, graphs[scene_id]["graph"])
    out = {"sceneGraphs": graphs, "sceneGraphDigest": rc3_direction.direction_digest(direction)}
    # RC4 SA-P4 P4-C-6 (QPC6-1 to QPC6-3): a derived field whose verified scene state cannot be read
    # (StampedGraphError) is left out, never stored empty, and logged at ERROR with the reader's detail; the job
    # makes each one a blocking check error. Every other failure still fails the job.
    # SA-P4 P4-D-4a: the fields are computed by ``rc3_derived.staged_fields``, the one derivation the answer path
    # shares; it tells this job of each field it leaves out as it happens.

    def left_out(field: str, exc: Exception) -> None:
        logger.error(f"[RC3-DIRECTION] {STATE_UNAVAILABLE_MESSAGE}, so {field} was left out: {exc}", exc_info=exc)

    fields, unavailable = rc3_derived.staged_fields(
        run=run, direction=direction, graphs=graphs, assets=assets, world_state=world_state, timelines=timelines,
        scene_world=scene_world, abilities=abilities, relations=relations, flags=rc3_derived.flags_from(settings),
        left_out=left_out,
    )
    out.update(fields)
    if unavailable:
        out[_STATE_UNAVAILABLE_MARK] = unavailable
    return out


async def _approved_facts(runs: Any, project_id: str, run_id: str) -> dict[str, Any] | None:
    """Slice 3 (D2): the ``approved_facts`` 03 and its editor are sent (``rc4_direction_facts.approved_facts``), read
    as the fact gate reads them; None when nothing is approved or the reads fail (03 is then sent what it was)."""
    from app.core import rc4_direction_facts as dfacts
    from app.services import rc4_fact_gate as fact_gate

    try:
        reads = await fact_gate.check_reads(runs, project_id, run_id)
        return None if reads["reads_failed"] else dfacts.approved_facts(reads["built"], reads["rooms"])
    except Exception:  # noqa: BLE001 - 03 is sent what it was; the fact check after it still holds contradictions
        logger.warning(f"[RC3-DIRECTION] the approved facts of {project_id} could not be read for 03", exc_info=True)
        return None


async def direction_fact_check(runs: Any, project_id: str, run_id: str, direction_id: str, check_errors: list[str],
                               update: Any) -> list[str]:
    """Slice 3: the Direction's ``factCheck`` (``rc4_fact_gate.direction_facts``) stored on it, and its checkErrors with
    one ``FACT:<code>:<shot>`` per blocking finding (``FACT:FACT_SOURCE_UNAVAILABLE:gate_failed`` when the check could
    not run). Earlier ``FACT:`` codes are replaced. Returns the new checkErrors; reads only (no paid call)."""
    from app.config import get_settings
    from app.core import rc4_direction_facts as dfacts
    from app.services import rc4_fact_gate as fact_gate

    try:
        doc = await runs.get_direction(project_id, run_id, direction_id) or {}
        reads = await fact_gate.check_reads(runs, project_id, run_id)
        record = fact_gate.direction_facts(doc, **reads, keyframe_fixes=get_settings().rc3_keyframe_fixes_enabled)
    except Exception:  # noqa: BLE001 - review M6: the paid Direction is kept; a check that could not run refuses it
        logger.warning(f"[RC3-DIRECTION] the fact check of {direction_id} could not run", exc_info=True)
        record = {"schema": dfacts.SCHEMA, "failed": True, "status": "hold", "blocking": [], "tasks": []}
    found = dfacts.codes(record) + ([dfacts.FAILED_CODE] if record.get("failed") else [])
    errors = [*(e for e in check_errors if not str(e).startswith("FACT:")), *found]
    try:
        await update({"factCheck": record, "checkErrors": errors})
    except Exception:  # noqa: BLE001 - the Direction stays as written; its approval runs the check again
        logger.warning(f"[RC3-DIRECTION] the fact check of {direction_id} was not stored", exc_info=True)
    return errors


async def _story_reasoning_review(
    recorder: CallRecorder,
    *,
    job_id: str,
    runs: Any,
    project_id: str,
    run_id: str,
    run: dict[str, Any],
    direction: dict[str, Any],
    provider_id: str,
    model: str,
    approved_facts: dict[str, Any] | None,
    facts_read: bool,
    narrative_plan: Any,
    narrative_read: bool,
    update: Callable[[dict[str, Any]], Awaitable[None]],
    written: dict[str, Any] | None = None,
    watchers: "rc3_watchers.Watchers | None" = None,
) -> dict[str, Any]:
    """Production overhaul (2026-12-18): the Story Reasoning review (``rc4_story_reasoning_review``) of the Direction just
    written, stored as ``storyReasoning``. One call, stage ``rc3_story_reasoning``, task ``story_reasoning`` (always
    Gemini 4 Neon, ``FIXED_ROUTES``), booked by ``call_stage`` like every RC3 call.

    Reviews only: nothing of the Direction, the script or the approved facts is changed. Never raises and never changes
    the job's outcome: a call that fails, times out or answers nothing usable is recorded (``status`` failed) and the
    Direction stays as written. ``approved_facts`` / ``narrative_plan`` are what the job already read (``facts_read`` /
    ``narrative_read`` say whether it read them); what it did not read is read here, fail-open. ``written``: the fields of
    the direction not stored yet, when it is reviewed before that (G6's repair round). Returns the record."""
    from app.services.rc4_continuity import source as narrative_source

    now = datetime.now(UTC).isoformat()
    off_screen = rc3_watchers.for_review(direction, run.get("script"), watchers) if rc4_shot_agreement.enabled(settings) else []
    template = with_watchers(ACTIVE_RC4_STORY_REASONING_PROMPT) if off_screen else ACTIVE_RC4_STORY_REASONING_PROMPT
    prompt_version = f"{template.id}@{template.version}"
    route = stage_route(story_review.STAGE, provider_id, model, story_review.TASK)
    used = {"provider": route.provider, "model": route.model}
    digest = rc3_direction.direction_digest(direction)
    entry: dict[str, Any] = {}
    try:
        doc = {**(await runs.get_direction(project_id, run_id, job_id) or {}), **(written or {})}
        if not facts_read:
            approved_facts = await _approved_facts(runs, project_id, run_id)
        if not narrative_read:
            loaded = await narrative_source.load(project_id, run_id)
            narrative_plan = loaded[0] if loaded is not None else None
        try:
            language = await output_language(recorder)
        except Exception:  # noqa: BLE001 - advice text; the review is still worth having in Korean
            logger.warning(f"[RC3-DIRECTION] {job_id}: the output language could not be read; the review writes Korean")
            language = "ko"
        payload, meta = story_review.build_payload(
            run=run, direction=direction, direction_doc=doc, approved_facts=approved_facts,
            narrative_plan=narrative_plan, output_language=language, **({"off_screen": off_screen} if off_screen else {}))
        if payload is None:
            out = story_review.record(status=story_review.SKIPPED, reason="too_large", model=used,
                                      prompt_version=prompt_version, meta=meta, direction_digest=digest,
                                      reviewed_at=now)
        elif route.provider == "gemini" and not settings.gemini_api_key:
            out = story_review.record(status=story_review.SKIPPED, reason="no_api_key", model=used,
                                      prompt_version=prompt_version, meta=meta, direction_digest=digest,
                                      reviewed_at=now)
        else:
            beats, shots, facts = story_review.known_ids(payload)

            async def keep_status(fields: dict[str, Any]) -> None:
                # A failed review must not mark the direction failed: only its record of the call is written.
                kept = {key: value for key, value in fields.items() if key not in ("status", "error")}
                if kept:
                    await update(kept)

            review_recorder = CallRecorder(recorder.s3_prefix, keep_status, job=recorder.job)
            review_recorder.calls = recorder.calls  # one list: the direction's calls, in order
            review_recorder.output_language = recorder.output_language
            before = len(recorder.calls)
            try:
                reply = await asyncio.wait_for(
                    call_stage(
                        review_recorder,
                        provider=get_llm_provider(provider_id),
                        provider_id=provider_id,
                        model=model,
                        api_key=settings.gemini_api_key or "",
                        template=template,
                        stage=story_review.STAGE,
                        task=story_review.TASK,
                        schema_name="story_reasoning",
                        file_name=story_review.FILE_NAME,
                        payload=payload,
                        schema=story_review_schema(),
                        validator=story_review.reply_errors,
                    ),
                    timeout=story_review.TIMEOUT_SEC,
                )
            finally:
                if len(recorder.calls) > before:
                    entry = recorder.calls[-1]
            issues, dropped = story_review.normalise(reply, beats=beats, shots=shots, facts=facts)
            out = story_review.record(
                status=story_review.OK, model=used, prompt_version=prompt_version, reply=reply, issues=issues,
                dropped=dropped, meta=meta, direction_digest=digest, reviewed_at=now,
                cost_ref=_review_cost_ref(entry))
    except RunStoppedError as stop:
        logger.warning(f"[RC3-DIRECTION] {job_id}: the story review failed; the direction stands: {stop}")
        out = story_review.record(status=story_review.FAILED, reason="call_failed", model=used,
                                  prompt_version=prompt_version, direction_digest=digest, reviewed_at=now,
                                  cost_ref=_review_cost_ref(entry))
    except TimeoutError:
        logger.warning(f"[RC3-DIRECTION] {job_id}: the story review took too long; the direction stands")
        out = story_review.record(status=story_review.FAILED, reason="timed_out", model=used,
                                  prompt_version=prompt_version, direction_digest=digest, reviewed_at=now,
                                  cost_ref=_review_cost_ref(entry))
    except Exception:  # noqa: BLE001 - the review is advice; it never costs the paid direction
        logger.warning(f"[RC3-DIRECTION] {job_id}: the story review failed; the direction stands", exc_info=True)
        out = story_review.record(status=story_review.FAILED, reason="error", model=used,
                                  prompt_version=prompt_version, direction_digest=digest, reviewed_at=now,
                                  cost_ref=_review_cost_ref(entry))
    try:
        await update({story_review.FIELD: out})
    except Exception:  # noqa: BLE001 - the Direction stays as written
        logger.warning(f"[RC3-DIRECTION] {job_id}: the story review was not stored", exc_info=True)
    return out


def _review_cost_ref(entry: dict[str, Any]) -> dict[str, Any] | None:
    """Where the review's cost is found: its recorded call (S3 key, usage) and the ledger task it was booked under."""
    if not entry:
        return None
    return {"ledgerTask": story_review.STAGE, "s3Key": entry.get("s3Key"), "usage": entry.get("usage"),
            "status": entry.get("status")}


def _clip_durations() -> list[int]:
    """The clip lengths Step 6 will use (the duration planner's 4-15 s, else the shot budget's 4-10 s)."""
    return rc3_duration.DURATIONS if settings.rc3_duration_planner_enabled else BUDGET_REQUEST_DURATIONS_SEC


def _shot_budget(direction: dict[str, Any], run: dict[str, Any],
                 allocation_record: dict[str, Any] | None) -> dict[str, Any] | None:
    """The shot count against the budget; with the beat allocation (Stream C), also the count it planned."""
    report = budget_report(direction, (run.get("brief") or {}).get("target_duration_sec"))
    if report is not None and allocation_record is not None and not allocation_record.get("skipped"):
        report = {**report, "allocatedShots": allocation_record["shotCount"]}
    return report


async def process_rc3_direction(job_id: str) -> dict:
    """Run RC3 03 for one job and write the direction doc."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[RC3-DIRECTION] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    runs = get_rc3_run_service()
    project_id = job.project_id
    run_id = job.rc3_run_id or ""

    async def update_direction(fields: dict[str, Any]) -> None:
        await runs.update_direction(project_id, run_id, job_id, fields)

    recorder = CallRecorder(f"rc3/{project_id}/{run_id}/direction/{job_id}", update_direction, job=job)

    async def fail(code: str, message: str, stage: str | None = None) -> dict:
        await update_direction({"status": "failed", "error": {"stage": stage, "message": message}})
        await job_queue_service.fail_job(job_id, code, message, retryable=False)
        return {"job_id": job_id, "status": "failed", "error": message}

    # Any exception the steps below do not handle themselves must still end the job and its
    # doc as failed. The task wrapper only logs, so without this a crash left the job
    # GENERATING and the doc in progress, and the stage loaded forever.
    async def steps() -> dict:
        run = await runs.get_run(project_id, run_id) if run_id else None
        direction_doc = await runs.get_direction(project_id, run_id, job_id) if run_id else None
        if not run or not direction_doc:
            return await fail("invalid_request", "RC3 run or direction document not found")
        if (
            not run.get("script")
            or not run.get("storyPack")
            or not (run.get("views") or {}).get("story")
        ):
            return await fail("invalid_request", "The run has no script to direct")
        if run.get("checkErrors"):
            return await fail(
                "invalid_request",
                "The script fails its checks: " + rc3_script.check_error_message(run),
            )

        model_info = run.get("model") or {}
        provider_id = model_info.get("provider")
        model = model_info.get("model")
        if not provider_id or not model:
            return await fail("invalid_request", "The run does not record the model that wrote it")
        if provider_id not in SUPPORTED_PROVIDERS:
            return await fail(
                "invalid_request",
                f"RC3 direction supports gemini and anthropic only; the run used {provider_id!r}",
            )
        # 12-18: Direction always runs on Gemini 4 Neon (``fixed_route``), whatever model wrote the script; the doc and
        # staging record the model the calls ran on, never the run's (spec 1.5: never report a model that did not run).
        ran = stage_route("rc3_direction", provider_id, model)
        api_key = settings.gemini_api_key or ""
        if ran.provider == "gemini" and not api_key:
            return await fail("invalid_request", "No Gemini API key configured")

        state_machine = JobStateMachine(job_id, job.status)
        state_machine.transition_to(JobStatus.GENERATING)
        await job_queue_service.update_job_status(job_id, JobStatus.GENERATING)
        # RC4 SA-P4 P4-C-7c-4 (U-3, P-3, D1, D5): on the v4 path with carry-forward on, the episode opening's reads come
        # first, before any paid call; inputs that cannot be read fail the job here, with nothing else written.
        opening_inputs: dict[str, Any] | None = None
        if settings.rc3_constrained_staging_v4_enabled and settings.rc3_carry_forward_enabled:
            try:
                opening_inputs = await _opening_inputs(job_id, job.project_id, runs)
            except _OpeningUnavailableError as unavailable:
                return await fail(STATE_UNAVAILABLE, OPENING_MESSAGES[unavailable.status], stage=OPENING_STAGE)

        # E-02 (D9, the 03 part): with the switch on, the paragraphs the scenes cite go to 03, and the doc records what
        # was sent and the request's size with and without them. Off: no read, no field, the request is unchanged.
        source_block: dict[str, Any] | None = None
        source_fields: dict[str, Any] = {}
        payload = rc3_direction.direction_payload(run)
        if settings.rc4_direction_source_paragraphs_enabled:
            source_block, source_record = await _direction_source(run)
            if source_block is not None:
                without = len(json.dumps(payload, ensure_ascii=False))
                payload = rc3_direction.direction_payload(run, source_block)
                source_record["requestChars"] = {"without": without,
                                                 "with": len(json.dumps(payload, ensure_ascii=False))}
            source_fields = {rc3_direction_source.RECORD_KEY: source_record}
        await update_direction({
            "model": {"provider": ran.provider, "model": ran.model},
            # R0.1 (D11): the configuration this job ran with, against the one the doc was created with.
            "runConfig": rc3_env_config.run_record(direction_doc.get("envConfig")),
            **source_fields,
        })
        # E-03 (S3-107): the Step 3 package, stored beside the direction; off, nothing is read or written.
        built = await _step3_package(job, run_id, run)
        # E-04 (S3-206): with rc3_step3_planning_enabled, Direction and v4 staging plan with that package: 03 is sent
        # each scene's approved people's behaviour facts, staging each person's outfit from their state there. The
        # direction records what was sent. Off: nothing is read, written or sent; with nothing to send, 03 is unchanged.
        step3_people: dict[str, Any] | None = None
        step3_outfits: dict[str, list[dict[str, Any]]] = {}
        step3_same_person: dict[str, str] = {}
        step3_refine = False
        if settings.rc3_step3_planning_enabled:
            step3_people, step3_outfits, step3_record = _step3_planning(built, run)
            # PV12-F2: the script IDs the package links to one approved person, for v4 staging's evidence check. From the
            # package E-03 built (no new read); none built, or a map that cannot be made, is an empty map.
            step3_same_person = _step3_same_person(built)
            # PV12-F2b: v4 staging may re-describe an inherited condition, only when the planning sends something (E-04:
            # with nothing approved, every request is the switch-off request).
            step3_refine = step3_people is not None or bool(step3_outfits) or bool(step3_same_person)
            if step3_people is not None:
                payload = {**payload, rc3_step3_planning.DIRECTION_FIELD: step3_people}
            await update_direction({"step3Planning": step3_record})
        # Slice 3 (D2): with rc4_fact_gate_enabled, 03 and its editor are told the approved world (places, doorways,
        # objects, each scene's approved looks and outfits) and that they may only refer to it. Nothing approved, or
        # the switch off: no read is used, no field is sent, the request is unchanged.
        approved_facts: dict[str, Any] | None = None
        if settings.rc4_fact_gate_enabled:
            approved_facts = await _approved_facts(runs, project_id, run_id)
            if approved_facts is not None:
                payload = {**payload, facts_prompts.FIELD: approved_facts}
            await update_direction({"approvedFactsSent": {
                "sent": approved_facts is not None,
                "chars": len(json.dumps(approved_facts, ensure_ascii=False)) if approved_facts is not None else 0}})
        # The place plan (rc3_place_plan_enabled): what stands in each place and what its doors open onto, so the shots are
        # planned around what is really there; staging is told the same plan. No plan, or the switch off: no read is used,
        # no field is sent, the request is unchanged.
        places_planned = rc3_place_names.by_place(await rc3_place_plan_service.planned_records(project_id))
        place_view = rc3_place_names.for_direction(places_planned, run.get("script"))
        if place_view:
            payload = {**payload, rc3_place_names.FIELD: place_view}
            await update_direction({"placePlanSent": {p: r.get("version") for p, r in sorted(places_planned.items())},
                                    # what it was told, so a place's picture drawn again from the same list keeps it
                                    rc3_direction.PLAN_READ: {p: rc3_place_plan.told_digest(r) for p, r in sorted(places_planned.items())}})
        # Stream C (2026-12-17): with rc4_beat_shot_allocation_enabled and/or rc4_continuity_checks_enabled, the run's
        # narrative plan (Stream B) shapes 03: ``beat_plan`` (seconds, shots and lengths per scene by importance, and why
        # each shot is needed) and ``story_continuity`` (knowledge, emotions, transitions, setups), each with its block
        # last. No plan, a plan that cannot be read or used, or both switches off: nothing is read or sent and the
        # request is unchanged. Never fails or blocks the paid direction.
        narrative_extra: dict[str, Any] = {}
        allocation_record: dict[str, Any] | None = None
        continuity_reader: story_continuity.Reader | None = None
        continuity_warnings: list[dict[str, Any]] = []
        narrative_plan: Any = None  # Story Reasoning review: the plan read here, so the review does not read it again
        narrative_read = False
        if settings.rc4_beat_shot_allocation_enabled or settings.rc4_continuity_checks_enabled:
            narrative = await narrative_source.load(project_id, run_id)
            narrative_read = True
            if narrative is not None:
                plan, beat_scenes = narrative
                narrative_plan = plan
                target = (run.get("brief") or {}).get("target_duration_sec")
                # One guard per switch: a continuity error never discards a good allocation, nor the reverse.
                if settings.rc4_beat_shot_allocation_enabled:
                    try:
                        allocation_record = beat_allocation.allocate(
                            plan, run["script"], target, _clip_durations(), beat_scenes)
                        if allocation_record is not None and not allocation_record.get("skipped"):
                            narrative_extra[beat_plan_prompts.BEAT_PLAN_FIELD] = beat_allocation.prompt_view(
                                allocation_record)
                    except Exception:  # noqa: BLE001 - the plan is advice; a plan that cannot be used never costs 03
                        logger.warning(f"[RC3-DIRECTION] {job_id}: no beat allocation from the plan", exc_info=True)
                        allocation_record = None
                        narrative_extra.pop(beat_plan_prompts.BEAT_PLAN_FIELD, None)
                if settings.rc4_continuity_checks_enabled:
                    try:
                        reader = story_continuity.Reader(plan, run["script"], run.get("storyPack"), beat_scenes, target)
                        # A plan with no beat on screen has nothing to say: the request stays the base request.
                        if reader.usable:
                            context = reader.context()
                            continuity_warnings = reader.check_script()
                            narrative_extra[beat_plan_prompts.CONTINUITY_FIELD] = context
                            continuity_reader = reader
                    except Exception:  # noqa: BLE001 - advice only; never costs the paid direction
                        logger.warning(f"[RC3-DIRECTION] {job_id}: no continuity from the plan", exc_info=True)
                        continuity_reader, continuity_warnings = None, []
                        narrative_extra.pop(beat_plan_prompts.CONTINUITY_FIELD, None)
            if narrative_extra:
                payload = {**payload, **narrative_extra}
            if allocation_record is not None:
                # A skipped allocation (too many scenes for the target) is recorded with its reason; 03 got nothing.
                await update_direction({"beatAllocation": allocation_record})
        from app.runtime import progress

        # CD-104: who watches a dream, memory or vision from outside it, found once from the approved script before 03
        # is paid for, only with the timelines on; off, or none found, nothing new is passed (CD104R-Low-6).
        watchers = _find_watchers(job_id, run)
        seeing = {"watchers": watchers} if watchers else {}
        await progress.mark(job, "directing", update_direction)
        # Step 4 direction reading: only a direction marked when it was created (forward only) is directed with the
        # reading. Its reply schema is the package's, extended; the validator checks only the package part, so a broken
        # reading never discards the paid shots (it is handled below, as advice).
        reading_on = rc3_direction_reading.is_marked(direction_doc)
        shot_rules = rc3_direction_editor.shot_rules(direction_doc)
        package_schema = rc3_script.request_schema("direction", provider_id)
        reading_call: dict[str, Any] = (
            {
                "schema": extend_direction_schema(package_schema),
                "validator": rc3_direction_reading.package_schema_errors,
            }
            if reading_on
            else {}
        )
        # Spatial ownership, stage 3: where people and doors are, as data at the end of each shot. Off: nothing changes.
        positions_on = reading_on and settings.rc4_direction_positions_enabled
        if positions_on:
            reading_call = {"schema": positions_prompts.with_field(reading_call["schema"], camera=rc4_approved_picture.enabled(settings)),
                            "validator": partial(rc3_direction_reading.package_schema_errors, positions=True)}
        template = direction_template(True, True, reading_on, source=source_block is not None)
        if step3_people is not None:
            template = planning_prompts.direction(template)  # E-04: the step3_people block, last
        if approved_facts is not None:
            template = facts_prompts.with_facts(template)  # Slice 3 (D2): the approved-facts block, after it
        if place_view:
            template = place_plan_blocks.direction(template)
        template = beat_plan_prompts.extend(template, narrative_extra)  # Stream C: its blocks last; none, unchanged
        if rc4_shot_agreement.enabled(settings):
            template = start_prompts.with_start(template)
        if positions_on:
            template = positions_prompts.with_positions(template, camera=rc4_approved_picture.enabled(settings))
        try:
            reply = await call_stage(
                recorder,
                provider=get_llm_provider(provider_id),
                provider_id=provider_id,
                model=model,
                api_key=api_key,
                template=template,
                stage="rc3_direction",
                schema_name="direction",
                file_name="03_direction.json",
                payload=payload,
                **reading_call,
            )
        except RunStoppedError as stop:
            await job_queue_service.fail_job(job_id, "provider_error", str(stop), retryable=False)
            return {"job_id": job_id, "status": "failed", "error": str(stop)}

        split = rc3_direction_reading.split_reply(reply, positions_on) if reading_on else None
        if shot_rules:
            # A Step 4 direction names its shots as the page reads them; the model's own forms vary from run to run.
            named, _ = rc3_direction_reading.canonical_split(
                split if split is not None else rc3_direction_reading.SplitReply(reply), run["script"]
            )
            reply = named.reply
            split = named if split is not None else None

        def reading_fields(linked: dict[str, Any] | None) -> dict[str, Any]:
            """The reading and its advice for a marked direction; nothing for any other."""
            if split is None:
                return {}
            try:
                reading, advice = rc3_direction_reading.build_reading(
                    split, linked, run["script"], run.get("storyPack"), **seeing
                )
            except Exception:  # noqa: BLE001 - the reading explains; it never costs the paid direction
                logger.warning(f"[RC3-DIRECTION] {job_id}: the reading could not be checked; stored without it",
                               exc_info=True)
                return {"reading": None, "directionAdvice": [{"code": "READING_INVALID", "ref": None}]}
            return {"reading": reading, "directionAdvice": advice}

        issues = reply["issues"]
        if reply["payload"] is None:
            await update_direction({"status": reply["status"], "issues": issues, **reading_fields(None)})
            await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
            return {"job_id": job_id, "status": "completed", "direction_status": reply["status"]}

        assets = direction_doc.get("assets") or []

        def checked(payload: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
            """A package payload linked, its acting scope repaired (workflow contract), and its check errors."""
            from app.core import rc3_workflow

            linked = rc3_direction.link_asset_ids(payload, run["script"], assets, run.get("sourceItemRefs"))
            # Audit P0.3 (UX-06): an acting note for a listener was a dead end (ACTING_SCOPE).
            linked, repairs = rc3_workflow.repair_acting_scope(linked, run["script"])
            # A direction without a Step 4 mark is checked exactly as before (no new arguments at all).
            errors = rc3_direction.run_check_direction(
                linked, run["script"], assets, **({"shot_rules": True, "brief": run.get("brief")} if shot_rules else {})
            )
            return linked, repairs, errors

        english = await _writes_english(recorder)

        def story_facts(drafted: dict[str, Any]) -> list[dict[str, Any]]:
            """G6: the continuity findings of a direction, so the editor can fix them (advice: an error finds none)."""
            try:
                return rc3_direction_editor.knowledge_facts(continuity_reader.check_direction(drafted), english)
            except Exception:  # noqa: BLE001 - advice only; never costs the paid direction
                logger.warning(f"[RC3-DIRECTION] {job_id}: continuity not checked before the edit", exc_info=True)
                return []

        # Step 4 editor pass: only a direction marked for it. A second call edits the draft; the draft is kept when the
        # call fails or the edit breaks a check the draft passed.
        editor_fields: dict[str, Any] = {}
        if rc3_direction_editor.is_marked(direction_doc):
            reply, split, editor_fields = await _editor_pass(
                recorder, run=run, reply=reply, split=split, checked=checked, package_schema=package_schema,
                provider_id=provider_id, model=model, api_key=api_key, **seeing,
                **({"approved_facts": approved_facts} if approved_facts is not None else {}),
                **({"narrative": narrative_extra} if narrative_extra else {}),
                **({"story_facts": story_facts} if continuity_reader is not None else {}),
                **({"place_view": place_view} if positions_on and place_view else {}),
            )
            issues = reply["issues"]
        direction, acting_repairs, check_errors = checked(reply["payload"])
        # G6 (rc3_story_repair_enabled): the story review reads the shots now, before they are staged, and what Direction
        # itself got wrong (critical or major) goes to the editor once. The edit is kept by the editor's own rule; the
        # review stored is the one of the shots it read, and ``storyRepair`` says what came of it.
        reviewed = False
        if (settings.rc3_story_repair_enabled and settings.rc3_story_reasoning_enabled
                and rc3_direction_editor.is_marked(direction_doc)):
            reviewed = True
            review = await _story_reasoning_review(
                recorder, job_id=job_id, runs=runs, project_id=project_id, run_id=run_id, run=run,
                direction=direction, provider_id=provider_id, model=model, approved_facts=approved_facts,
                facts_read=settings.rc4_fact_gate_enabled, narrative_plan=narrative_plan,
                narrative_read=narrative_read, update=update_direction,
                written={"issues": issues, "checkErrors": check_errors,
                         "shotBudget": _shot_budget(direction, run, allocation_record)}, **seeing)
            if found := story_review.repairable(review, direction, english):
                reply, split, repaired = await _editor_pass(
                    recorder, run=run, reply=reply, split=split, checked=checked, package_schema=package_schema,
                    provider_id=provider_id, model=model, api_key=api_key, **seeing, found=found,
                    **({"approved_facts": approved_facts} if approved_facts is not None else {}),
                    **({"narrative": narrative_extra} if narrative_extra else {}),
                    **({"story_facts": story_facts} if continuity_reader is not None else {}),
                    **({"place_view": place_view} if positions_on and place_view else {}),
                )
                editor_fields["storyRepair"] = {**repaired["editorPass"], "found": found}
                issues = reply["issues"]
                direction, acting_repairs, check_errors = checked(reply["payload"])
        # Stream C: the continuity warnings, the script's and the direction's own acting notes (warnings only).
        continuity_fields: dict[str, Any] = {}
        if continuity_reader is not None:
            try:
                continuity_fields = {"continuity": continuity_reader.record(
                    continuity_warnings + continuity_reader.check_direction(direction))}
            except Exception:  # noqa: BLE001 - advice only; never costs the paid direction
                logger.warning(f"[RC3-DIRECTION] {job_id}: continuity not checked", exc_info=True)
        # Batch 3: the scene graph (staging pass) is written before the direction shows as done.
        staging_fields: dict[str, Any] = {}
        scene_docs: dict[str, dict[str, Any]] = {}  # RC4 E1c: per-scene snapshots, stored after the direction
        unavailable: list[str] = []  # RC4 SA-P4 P4-C-6: derived fields whose verified scene state could not be read
        positions: dict[str, Any] | None = None
        if positions_on:
            try:
                positions = rc4_direction_positions.record(
                    direction, split.positions, run["script"], places_planned, run.get("storyPack"))
            except Exception:  # noqa: BLE001 - it says again what the words say; it never costs the paid direction
                logger.warning(f"[RC3-DIRECTION] {job_id}: the positions could not be read; stored without them", exc_info=True)
        if settings.rc3_scene_graph_enabled:
            await progress.mark(job, "staging", update_direction)
            world = await _world_state(job.project_id)
            # W6: each scene's timeline, and a flashback's own state.
            timelines, scene_world = await _timeline_state(job.project_id, run, world)
            # RC4 SA-P4 P4-C-7b (owner decision B1): the verified v4 staging path (the Settings check guarantees the
            # workflow contract, the scene graph, constrained staging and the v2 readers are on with it, B2).
            v4 = settings.rc3_constrained_staging_v4_enabled
            room_read_failed = False
            snapshot: dict[str, Any] | None = None
            stages: dict[str, str] = {}
            if v4:
                # P-05 (P5-1, P5-2): a failed Bible read makes every script place ROOM_UNAVAILABLE, never roomless.
                rooms, room_read_failed = await _bible_room_read(job.project_id)
                # RC4 SA-P4 P4-E E3c (C-1, C-8): the enforcement record, read once per run, before any scene is staged.
                # Staging, the self-check, the summary and the stored snapshot all come from this one snapshot.
                snapshot, stages = await _staging_enforcement(job_id, runs)
            else:
                # RC4 E1c: the Bible's rooms, only when a gate that uses them is on.
                rooms = (
                    await _bible_rooms(job.project_id)
                    if settings.rc3_scene_state_enabled or settings.rc3_constrained_staging_enabled
                    else {}
                )
            # R0.1: which room and layout version staging read for each place, or that no room was read.
            await update_direction({"roomResolution": rc3_env_trace.room_resolution(
                rooms,
                read=v4 or settings.rc3_scene_state_enabled or settings.rc3_constrained_staging_enabled,
                failed=room_read_failed if v4 else None,
                places=[s.get("location_ref") for s in (run.get("script") or {}).get("scenes") or []],
            )})
            # B10: the v1 episode summary is never read for the v4 path, which takes no v1 opening.
            opening_state = None if v4 else await _opening_state(job.project_id)
            # RC4 SA-P4 P4-C-7c-4 (U-7, P-4, D2): the v4 path opens on the verified episode opening, composed from the
            # inputs read before 03 for this direction's first main-timeline scene with shots; no record (only the
            # summary's released part) for an opening that carries nothing.
            opening_record, opening_part = (_episode_opening(opening_inputs, run["script"], direction, timelines)
                                            if v4 and opening_inputs is not None else (None, None))
            # SA-P4 P4-D-4b: kept, in the same read order, for the v4 path's derivedInputs.
            abilities = await _ability_inputs(job.project_id)
            relations = await _relation_inputs(job.project_id)
            position_names = unseen = told_of = None
            if v4 and positions is not None and settings.rc4_position_names_enabled:
                try:
                    position_names, unseen, told_of = (f(positions, direction) for f in (
                        rc4_position_names.asked, rc4_position_names.unseen, rc4_position_names.told_of))
                except Exception:  # noqa: BLE001 - it only helps a comparison; the Direction is paid for
                    logger.warning("[RC4-POSITIONS] staging is not asked for the names", exc_info=True)
            staging_fields = await _stage(
                recorder,
                run=run,
                direction=direction,
                assets=assets,
                provider_id=provider_id,
                model=model,
                api_key=api_key,
                opening_state=opening_state,
                world_state=world,
                timelines=timelines,
                scene_world=scene_world,
                abilities=abilities,
                relations=relations,
                rooms=rooms,
                rooms_unavailable=_unavailable_places(run["script"], room_read_failed),
                enforcement=stages,
                opening=opening_record,
                entity_names=await _entity_names(job.project_id) if settings.rc3_span_tagging_enabled else None,
                # SC-2 / E-01 (E12): the faces each shot's take sees (a direction made with the reading), read only
                # with the blocking prompt rules on the v4 path; off, nothing is read and no new argument is passed.
                **({"faces": rc3_direction_reading.faces_by_shot(split.notes)}
                   if v4 and settings.rc3_blocking_prompt_enabled and split is not None else {}),
                # E-04 (S3-206): each scene's approved outfits, read only with the planning switch on the v4 path;
                # off, or nothing approved, no new argument is passed.
                **({"outfits": step3_outfits} if v4 and step3_outfits else {}),
                # PV12-F2: the same-person map, on the v4 path only; off, or no two IDs of one person, no new argument.
                **({"people": step3_same_person} if v4 and step3_same_person else {}),
                # PV12-F2b: a sourced re-description of an inherited condition, on the v4 path only; off, or nothing
                # sent by the planning, no new argument.
                **({"refine": True} if v4 and step3_refine else {}),
                **({"places_planned": places_planned} if places_planned else {}),
                **({"direction_names": position_names} if position_names else {}),
                **({"unseen": unseen} if unseen else {}),
                **({"told_of": told_of} if told_of else {}),
                # CD-104: who watches a dream, memory or vision from outside it; none found, no new argument.
                **seeing,
            )
            unavailable = staging_fields.pop(_STATE_UNAVAILABLE_MARK, [])
            if v4:
                records = staging_fields.get("sceneGraphs") or {}
                # D3 (M87): every open review item of a stamped scene blocks approval as STATE_REVIEW:<scene>:<rule>;
                # the status stays the package's (B3). A scene with no staging result blocks as STAGING_FAILED (B5),
                # and a scene the engine did not walk as STATE_UNVERIFIED, re-run only (P4-D-1, owner decision K-2).
                # The answer path recomputes them with the same function (rc3_state_review).
                check_errors = [*check_errors, *rc3_state_review.state_codes(records)]
                # B6 / B13: the summary; a rejected repair is listed with no review item or code of its own.
                # P4-E E3c (C-8): with the snapshot the records were staged under, which is stored beside them, in the
                # same write (E3b's replay reads it back with the same enforcement_of).
                # P4-C-7c-4 (U-1, U-9, P-4): with the opening's summary part, the record the scenes were staged on in
                # the self-check, and the record itself (outside derivedInputs), all in the same write.
                staging_fields["stateValidationSummary"] = rc3_state_review.summary(records, [], snapshot, opening_part)
                staging_fields["stateChain"] = _verified_state_chain(job_id, run["script"], records, timelines,
                                                                     stages, opening_record)
                staging_fields[rc3_state_review.ENFORCEMENT_KEY] = snapshot
                if opening_record is not None:
                    staging_fields[rc3_state_review.OPENING_KEY] = opening_record
            if settings.rc3_carry_forward_enabled:
                # SA-P4 P4-D-4a: W1's skipped scenes, W2's by_entity and W3's locations (``rc3_derived.ledger_args``).
                skip, extra = rc3_derived.ledger_args(run, staging_fields.get("sceneGraphs"),
                                                      rc3_derived.flags_from(settings))
                mode = settings.rc3_entity_registry_mode
                try:
                    staging_fields["ledgerConflicts"] = await _ledger_conflicts(
                        job.project_id, direction, staging_fields.get("sceneGraphs"), skip, **extra
                    )
                except rc3_scene_graph.StampedGraphError as exc:
                    # RC4 SA-P4 P4-C-6 (QPC6-5): left out like a derived field, never an empty conflict list.
                    unavailable.append("ledgerConflicts")
                    logger.error(f"[RC3-DIRECTION] {job_id}: {STATE_UNAVAILABLE_MESSAGE}, so ledgerConflicts was "
                                 f"left out: {exc}", exc_info=True)
                if mode == "shadow":
                    # W2: measured beside the ID-based check, never shown as the result.
                    try:
                        staging_fields["ledgerConflictsShadow"] = await _ledger_conflicts(
                            job.project_id, direction, staging_fields.get("sceneGraphs"), skip, by_entity=True
                        )
                    except rc3_scene_graph.StampedGraphError as exc:
                        # RC4 SA-P4 P4-C-6 (QPC6-5): as the main check.
                        unavailable.append("ledgerConflictsShadow")
                        logger.error(f"[RC3-DIRECTION] {job_id}: {STATE_UNAVAILABLE_MESSAGE}, so "
                                     f"ledgerConflictsShadow was left out: {exc}", exc_info=True)
            if settings.rc3_scene_state_enabled and v4:
                # RC4 SA-P4 P4-C-7b (owner decision B7): the S0 monitor never runs v1 transitions on stamped v4 graphs
                # (F2); the engine's own stateValidation replaces it. No snapshots are stored.
                staging_fields["sceneStateSummary"] = {"stage": rc3_scene_state.STAGE, "skipped": "v4"}
            elif settings.rc3_scene_state_enabled:
                # RC4 E1c (S0): the Scene State engine over the staged episode; recorded, never shown.
                summary, scene_docs = _scene_state(run, direction, staging_fields, rooms)
                staging_fields["sceneStateSummary"] = summary
            if v4:
                # RC4 SA-P4 P4-D-4b (AS-14): what the derived fields were computed from, for the answer path.
                fingerprint = _derived_inputs(job_id, run=run, assets=assets, world=world, scene_world=scene_world,
                                              abilities=abilities, relations=relations, fields=staging_fields)
                if fingerprint is not None:
                    staging_fields["derivedInputs"] = fingerprint
        status = reply["status"]
        if positions is not None:
            staging_fields[rc4_direction_positions.KEY] = positions
        if unavailable:
            # RC4 SA-P4 P4-C-6 (QPC6-1, QPC6-2): the direction and its paid staging are kept, but go to review with
            # one blocking check error per field left out. Review is never approved or edited, and the review
            # override refuses a direction with check errors; only a re-run clears it.
            check_errors = [*check_errors, *(f"{STATE_UNAVAILABLE}:{field}" for field in unavailable)]
            status = "review"
        staging_fields.update(await _staging_versions(runs, project_id, run_id, job_id, staging_fields, direction))
        await update_direction(
            {
                "status": status,
                "direction": direction,
                "issues": issues,
                "checkErrors": check_errors,
                **({"actingRepairs": acting_repairs} if acting_repairs else {}),
                # R0.3 (D8): each shot's background binding, recorded whether or not the check is on.
                "bindingDetails": rc3_background_binding.direction_check(direction, run["script"], assets)[1],
                "directionDigest": rc3_direction.direction_digest(direction),
                # Warn-only (batch 1): shots whose text still describes a cut or a 2nd framing. A direction made with the
                # reading lists them in its advice instead.
                **({"framingWarnings": multi_framing_shots(direction)} if not reading_on else {}),
                **reading_fields(direction),
                **editor_fields,
                **staging_fields,
                # Warn-only (batch 2): the shot count against target / 5 shots, within 15 %.
                "shotBudget": _shot_budget(direction, run, allocation_record),
                **continuity_fields,
                # #1027 S1: the beat text each shot read; a later beat edit shows as a note. Only with #1027 on.
                **({"shotBeats": rc3_direction.shot_beats(direction, run["script"])} if settings.rc3_per_shot_currency_enabled else {}),
            }
        )
        if scene_docs:
            try:
                await runs.put_scene_state(project_id, run_id, job_id, scene_docs)
            except Exception:  # noqa: BLE001 - S0: the snapshots never fail the direction
                logger.warning(f"[RC3-DIRECTION] scene state snapshots not stored for {job_id}", exc_info=True)
        if settings.rc4_fact_gate_enabled:
            # Slice 3: the Direction as written, checked against the approved facts before anyone approves it. A
            # contradiction it wrote, or a camera side it needs and nobody chose, joins checkErrors (``FACT:…``); a
            # fact missing at Step 3 is a task there. The approval runs the check again, fresh.
            check_errors = await direction_fact_check(runs, project_id, run_id, job_id, check_errors, update_direction)
        check_errors = await rc4_shot_agreement_service.after_direction(
            runs, project_id, run_id, job_id, check_errors, update_direction)
        # Prompt optimization Slice 1 (rc4_shot_record_enabled): one structured record per shot, in shadow; nothing reads it.
        await rc4_shot_record_service.after_direction(runs, project_id, run_id, job_id, update_direction)
        # Shot record v2 (rc4_shot_record_v2_enabled): the resolved record, kept apart, made in the background; off: nothing.
        rc4_shot_record_v2_service.refresh_later(runs, project_id, run_id, job_id, reason="direction")
        if settings.rc3_story_reasoning_enabled and not reviewed:
            # Production overhaul (2026-12-18): one Neon review of the whole plan, after 03, its editor and staging have
            # succeeded and the Direction is written. Advice only (critical issues show as review warnings); fail-open.
            await progress.mark(job, "checking", update_direction)
            await _story_reasoning_review(
                recorder, job_id=job_id, runs=runs, project_id=project_id, run_id=run_id, run=run,
                direction=direction, provider_id=provider_id, model=model, approved_facts=approved_facts,
                facts_read=settings.rc4_fact_gate_enabled, narrative_plan=narrative_plan,
                narrative_read=narrative_read, update=update_direction)
        await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
        return {
            "job_id": job_id,
            "status": "completed",
            "direction_status": status,
            "check_errors": check_errors,
        }

    # RC4 SA-P4 P4-D-4b: on the v4 path every input read is kept (with its status) for derivedInputs.
    reads = rc3_derived_inputs.recording() if settings.rc3_constrained_staging_v4_enabled else contextlib.nullcontext()
    try:
        with reads:
            return await steps()
    except rc3_scene_graph.StampedGraphError as exc:
        # RC4 SA-P4 P4-C-6 (QPC6-4): any other stamped failure that reaches the job fails it with the runtime's
        # code, never retried; the reader's detail stays in the log, out of the direction doc (QPC6-3).
        logger.error(f"[RC3-DIRECTION] Job {job_id}: {STATE_UNAVAILABLE_MESSAGE}: {exc}", exc_info=True)
        return await fail(STATE_UNAVAILABLE, STATE_UNAVAILABLE_MESSAGE)
    except Exception as exc:
        logger.exception(f"[RC3-DIRECTION] Job {job_id} crashed: {exc}")
        return await fail("internal_error", f"{type(exc).__name__}: {exc}")
