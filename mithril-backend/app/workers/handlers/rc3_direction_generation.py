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

import logging
from typing import Any

from app.config import get_settings
from app.core import (
    rc3_direction,
    rc3_ledger,
    rc3_scene_graph,
    rc3_scene_state,
    rc3_script,
    rc3_sound_plan,
    rc3_staging,
    rc3_state_refs,
    rc3_state_review,
    story_abilities,
    story_checks,
    story_entities,
    story_identity,
    story_position,
    story_relations,
    story_state,
)
from app.core.state_machine import JobStateMachine
from app.models.job import JobStatus
from app.observability import bind_job_context
from app.prompts.rc3_shot_budget import budget_report
from app.prompts.rc3_shot_rules import multi_framing_shots
from app.prompts.rc3_staging import staging_bundle
from app.prompts.rc3_templates import direction_template
from app.providers.llm import get_llm_provider
from app.runtime.errors import STATE_UNAVAILABLE
from app.services.firestore import get_job_queue_service, get_rc3_run_service
from app.services.s3 import download_text_object
from app.workers.handlers.rc3_calls import (
    SUPPORTED_PROVIDERS,
    CallRecorder,
    RunStoppedError,
    call_stage,
)

logger = logging.getLogger(__name__)
settings = get_settings()

# RC4 SA-P4 P4-C-6 (owner decisions QPC6-1 to QPC6-4): a stamped scene state that cannot be read.
STATE_UNAVAILABLE_MESSAGE = "The verified scene state of this direction could not be read"
# The derived fields ``_stage`` left out, handed to the job and never stored: each becomes a blocking
# ``state_unavailable:<field>`` check error, and the direction goes to review (QPC6-1, QPC6-2).
_STATE_UNAVAILABLE_MARK = "_stateUnavailable"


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
    """
    try:
        runs = get_rc3_run_service()
        fixes = settings.rc3_continuity_fixes_enabled
        entries = await (runs.list_earlier_ledger if fixes else runs.list_series_ledger)(project_id)
        if settings.rc3_world_state_enabled:
            # W3: the resolved state: ended and superseded facts are not checked.
            rank = story_state.ranks_from_nearest([e.get("projectId") for e in entries])
            if by_entity and entries:
                entries = story_entities.annotate_facts(entries, await runs.entity_index(project_id), project_id)
            facts = story_state.active_facts(story_state.resolve(entries, rank, project_id))
        else:
            # Without W3 only batch 14's attributes are checked, as before.
            facts = [f for f in rc3_ledger.approved_facts(entries, lasting_only=fixes)
                     if f.get("attribute") in rc3_ledger.V1_ATTRIBUTES]
            if by_entity and facts:
                # W2: each fact against this episode's IDs of the same identity.
                facts = story_entities.annotate_facts(facts, await runs.entity_index(project_id), project_id)
        return rc3_ledger.contradictions(facts, direction, scene_graphs, skip, locations) if facts else []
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


async def _ability_inputs(project_id: str) -> dict[str, Any] | None:
    """W7: ``{profiles, owners}``: the series' profiles and which of this episode's characters own
    which approved ones; None without the gates; empty when they cannot be read (fail-open)."""
    if not (settings.rc3_abilities_enabled and settings.rc3_world_state_enabled):
        return None
    try:
        from app.services.firestore import get_id_converter_service

        profiles = await get_rc3_run_service().list_abilities(project_id)
        glossary = ((await get_id_converter_service().get_data(project_id)) or {}).get("glossary")
        return {"profiles": profiles, "owners": story_abilities.owners(glossary, profiles)}
    except Exception:
        logger.warning(f"[RC3-DIRECTION] could not read the abilities of {project_id}", exc_info=True)
        return {"profiles": [], "owners": {}}


async def _relation_inputs(project_id: str) -> dict[str, Any] | None:
    """W8: the series' relationships and identity states, the episode's characters by name key,
    and which characters own which identity states; None without the gates; empty when they
    cannot be read (fail-open)."""
    if not (settings.rc3_relationships_enabled and settings.rc3_world_state_enabled):
        return None
    empty = {"relationships": [], "identities": [], "keys": {}, "owners": {}}
    try:
        from app.services.firestore import get_id_converter_service

        runs = get_rc3_run_service()
        relationships = await runs.list_profiles(project_id, "relationships", "relationshipId")
        identities = await runs.list_profiles(project_id, "identityStates", "stateId")
        glossary = ((await get_id_converter_service().get_data(project_id)) or {}).get("glossary")
        return {"relationships": relationships, "identities": identities,
                "keys": story_relations.ids_by_key(glossary), "owners": story_abilities.owners(glossary, identities)}
    except Exception:
        logger.warning(f"[RC3-DIRECTION] could not read the relationships of {project_id}", exc_info=True)
        return empty


def _timeline_state_on() -> bool:
    return bool(settings.rc3_timeline_state_enabled and settings.rc3_story_timeline_enabled)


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
    scene_world: dict[str, list[dict[str, Any]]] = {
        scene: [] for scene, info in timelines.items() if info["timeline"] in ("flashback", "alternate")
    }
    anchored = {scene: info["asOf"] for scene, info in timelines.items() if info.get("asOf")}
    try:
        from app.workers.handlers.rc3_script_generation import _world_states_as_of

        resolved = await _world_states_as_of(project_id, anchored)
    except Exception:
        logger.warning(f"[RC3-DIRECTION] could not resolve flashback states of {project_id}", exc_info=True)
        resolved = None
    scene_world.update(resolved or {})
    return timelines, scene_world


async def _bible_room_read(project_id: str) -> tuple[dict[str, dict[str, Any]], bool]:
    """RC4 SA-P4 P-05 (owner decision P5-1): ``(rooms by place ID, failed)`` from the Background Bible of the project's
    series (or the project). Read only. A failed read is reported (``({}, True)``), never mistaken for a place that
    simply has no room: a place with no room is absent from ``rooms`` with ``failed`` False (roomless)."""
    try:
        from app.services.firestore import get_db
        from app.services.rc3_background_bible import BibleStore

        series_id = ((await get_rc3_run_service().get_project(project_id)) or {}).get("seriesId")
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


def _verified_state_chain(job_id: str, script: dict[str, Any] | None, records: dict[str, Any],
                          timelines: dict[str, dict[str, Any]] | None) -> list[dict[str, Any]] | None:
    """RC4 SA-P4 P4-D-1 (owner decision K-1): the chain ``stage_scenes`` staged (``rc3_state_review.state_chain`` from
    the same script and timelines), kept only when replaying it with no answer reproduces every staged record exactly.
    Otherwise None, logged at ERROR: the answer path then refuses the direction, since nothing in it can be
    re-evaluated, while its codes and summary stand as staged."""
    try:
        chain = rc3_state_review.state_chain(script, records, timelines)
        problems = rc3_state_review.self_check(records, chain, rc3_state_review.script_beats(script))
    except Exception:  # noqa: BLE001 - the paid staging is kept; only the answer path is closed
        logger.error(f"[RC3-DIRECTION] {job_id}: the state chain could not be checked", exc_info=True)
        return None
    if problems:
        logger.error(f"[RC3-DIRECTION] {job_id}: the state chain does not reproduce the staged scenes: {problems}")
        return None
    return chain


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
) -> dict[str, Any]:
    """Batch 3 staging pass: ``{sceneGraphs, sceneGraphDigest}`` for the direction doc.

    RC4 SA-P4 P4-C-7b (owner decision B1): with ``rc3_constrained_staging_v4_enabled`` the verified v4 path replaces
    constrained staging's v1 path: the v4 template and schema, and ``stage_scenes(v4=...)`` with the Bible's rooms and
    the places whose room could not be read (``rooms_unavailable``, P-05), no ledger facts (B9) and no opening (B10).
    """
    # Batches 4-5: the same call also writes performances, event salience and transitions;
    # audio V2: and how each speaker says the line.
    constrained = settings.rc3_constrained_staging_enabled
    v4 = settings.rc3_constrained_staging_v4_enabled
    # RC4 E1c: with the gate off the staging call is exactly what it was (no new argument at all).
    gate = {"constrained": True} if constrained else {}
    if v4:
        gate = {"constrained_v4": True}  # B1: the v4 template and schema, in place of the v1 constrained ones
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
    shared = CallRecorder(recorder.s3_prefix, _calls_only(recorder.update), job=recorder.job)
    shared.calls = recorder.calls  # one calls list for 03 and the staging calls
    paragraphs = await _source_paragraphs(run)

    async def call_pass(payload: dict[str, Any], scene_id: str, attempt: int) -> dict[str, Any]:
        return await call_stage(
            shared,
            provider=get_llm_provider(provider_id),
            provider_id=provider_id,
            model=model,
            api_key=api_key,
            template=template,
            stage="rc3_staging",
            schema_name="staging",
            file_name=f"03s_staging_{scene_id}_a{attempt}.json",
            payload=payload,
            schema=schema,
            validator=validator,
        )

    graphs = await rc3_staging.stage_scenes(
        script=run["script"],
        direction=direction,
        assets=assets,
        paragraphs=paragraphs,
        call_pass=call_pass,
        model={"provider": provider_id, "model": model},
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
        **({"v4": rc3_staging.V4Staging(rooms=rooms or {}, unavailable=rooms_unavailable)} if v4
           else {"constrained_for": _constrained_for(rooms or {})} if constrained else {}),
    )
    out = {"sceneGraphs": graphs, "sceneGraphDigest": rc3_direction.direction_digest(direction)}
    # RC4 SA-P4 P4-C-6 (QPC6-1 to QPC6-3): a derived field whose verified scene state cannot be read
    # (StampedGraphError) is left out, never stored empty, and logged at ERROR with the reader's detail; the job
    # makes each one a blocking check error. Every other failure still fails the job.
    unavailable: list[str] = []
    if settings.rc3_story_timeline_enabled:
        # W1: each scene's timeline from the script and the transitions; the PD's overrides stay on
        # the run, so the panel can show both.
        out["sceneTimelines"] = story_position.scene_timelines(run.get("script"), graphs)
    if settings.rc3_state_refs_enabled and settings.rc3_world_state_enabled:
        # W4: each shot's visible lasting state, for the frames' and clips' references.
        skip = (
            story_position.non_main(
                story_position.scene_timelines(run.get("script"), graphs, run.get("sceneTimelineOverrides"))
            )
            if settings.rc3_story_timeline_enabled
            else frozenset()
        )
        locations = {s.get("scene_id"): s.get("location_ref") for s in (run.get("script") or {}).get("scenes") or []}
        try:
            out["shotStates"] = rc3_state_refs.shot_states(
                direction, graphs, world_state, locations, assets, skip, scene_world,
                # W8: an identity state is written by its label and look.
                labels=story_identity.labels(relations["identities"]) if relations is not None else None,
                # Audit P1.3 (VIS-12): a sourced outfit change gets a state sheet too.
                outfits=settings.rc3_identity_assets_enabled,
            )
        except rc3_scene_graph.StampedGraphError as exc:
            unavailable.append("shotStates")
            logger.error(f"[RC3-DIRECTION] {STATE_UNAVAILABLE_MESSAGE}, so shotStates was left out: {exc}",
                         exc_info=True)
    if settings.rc3_world_checks_enabled and settings.rc3_world_state_enabled:
        # W5: continuity checks on every scene, from the same lasting facts (warn-only).
        skip = (
            story_position.non_main(
                story_position.scene_timelines(run.get("script"), graphs, run.get("sceneTimelineOverrides"))
            )
            if settings.rc3_story_timeline_enabled
            else frozenset()
        )
        locations = {s.get("scene_id"): s.get("location_ref") for s in (run.get("script") or {}).get("scenes") or []}
        try:
            out["worldChecks"] = story_checks.world_checks(
                direction, graphs, run.get("script"), world_state, locations, assets, skip, scene_world
            )
        except rc3_scene_graph.StampedGraphError as exc:
            unavailable.append("worldChecks")
            logger.error(f"[RC3-DIRECTION] {STATE_UNAVAILABLE_MESSAGE}, so worldChecks was left out: {exc}",
                         exc_info=True)
    if relations is not None:
        # W8: each shot's active identity states (for the voice), and wrong kinship addresses.
        every = [a.get("asset_id") for a in assets]
        try:
            facts = rc3_state_refs.asset_facts(
                {"shots": [{**s, "asset_ids": every} for s in direction.get("shots") or []]}, graphs, world_state,
                {s.get("scene_id"): s.get("location_ref") for s in (run.get("script") or {}).get("scenes") or []},
                assets, frozenset(), scene_world,
            )
            out["identityStates"] = story_identity.by_shot(facts, relations["identities"])
        except rc3_scene_graph.StampedGraphError as exc:
            unavailable.append("identityStates")
            logger.error(f"[RC3-DIRECTION] {STATE_UNAVAILABLE_MESSAGE}, so identityStates was left out: {exc}",
                         exc_info=True)
        # The addresses read no verified state: they stay apart from the identity states' failure.
        out["relationshipChecks"] = story_relations.address_checks(
            direction, graphs, run.get("script"), relations["relationships"], relations["keys"]
        )
    if abilities is not None:
        # W7: which shots use which ability, and uses the profiles or the ledger do not allow.
        ability_skip = (
            story_position.non_main(
                story_position.scene_timelines(run.get("script"), graphs, run.get("sceneTimelineOverrides"))
            )
            if settings.rc3_story_timeline_enabled
            else frozenset()
        )
        try:
            out["abilityUses"] = story_abilities.uses(direction, graphs, abilities["profiles"], ability_skip)
        except rc3_scene_graph.StampedGraphError as exc:
            unavailable.append("abilityUses")
            logger.error(f"[RC3-DIRECTION] {STATE_UNAVAILABLE_MESSAGE}, so abilityUses was left out: {exc}",
                         exc_info=True)
        try:
            out["abilityChecks"] = story_abilities.checks(
                direction, graphs, abilities["owners"], world_state, ability_skip
            )
        except rc3_scene_graph.StampedGraphError as exc:
            unavailable.append("abilityChecks")
            logger.error(f"[RC3-DIRECTION] {STATE_UNAVAILABLE_MESSAGE}, so abilityChecks was left out: {exc}",
                         exc_info=True)
    if timelines is not None:
        # W6: flashbacks with no anchor, and present-day variants in a flashback.
        out["timelineChecks"] = story_position.timeline_checks(
            run.get("script"),
            story_position.scene_timelines(
                run.get("script"), graphs, run.get("sceneTimelineOverrides"), run.get("sceneTimelineAnchors")
            ),
            assets,
        )
    if settings.rc3_sound_bed_enabled:
        # Batch 7: the sound plan the final cut will lay, shown to the PD with the staging.
        try:
            out["soundPlan"] = rc3_sound_plan.plan_from_graphs(direction, graphs)
        except rc3_scene_graph.StampedGraphError as exc:
            unavailable.append("soundPlan")
            logger.error(f"[RC3-DIRECTION] {STATE_UNAVAILABLE_MESSAGE}, so soundPlan was left out: {exc}",
                         exc_info=True)
    if unavailable:
        out[_STATE_UNAVAILABLE_MARK] = unavailable
    return out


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

    async def fail(code: str, message: str) -> dict:
        await update_direction({"status": "failed", "error": {"stage": None, "message": message}})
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
        api_key = settings.gemini_api_key or ""
        if provider_id == "gemini" and not api_key:
            return await fail("invalid_request", "No Gemini API key configured")

        state_machine = JobStateMachine(job_id, job.status)
        state_machine.transition_to(JobStatus.GENERATING)
        await job_queue_service.update_job_status(job_id, JobStatus.GENERATING)

        await update_direction({"model": {"provider": provider_id, "model": model}})
        from app.runtime import progress

        await progress.mark(job, "directing", update_direction)
        try:
            reply = await call_stage(
                recorder,
                provider=get_llm_provider(provider_id),
                provider_id=provider_id,
                model=model,
                api_key=api_key,
                template=direction_template(
                    settings.rc3_one_framing_enabled, settings.rc3_shot_budget_enabled
                ),
                stage="rc3_direction",
                schema_name="direction",
                file_name="03_direction.json",
                payload=rc3_direction.direction_payload(run),
            )
        except RunStoppedError as stop:
            await job_queue_service.fail_job(job_id, "provider_error", str(stop), retryable=False)
            return {"job_id": job_id, "status": "failed", "error": str(stop)}

        issues = reply["issues"]
        if reply["payload"] is None:
            await update_direction({"status": reply["status"], "issues": issues})
            await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
            return {"job_id": job_id, "status": "completed", "direction_status": reply["status"]}

        assets = direction_doc.get("assets") or []
        direction = rc3_direction.link_asset_ids(
            reply["payload"], run["script"], assets, run.get("sourceItemRefs")
        )
        acting_repairs: list[dict[str, Any]] = []
        if settings.rc3_workflow_contract_enabled:
            # Audit P0.3 (UX-06): an acting note for a listener was a dead end (ACTING_SCOPE).
            from app.core import rc3_workflow

            direction, acting_repairs = rc3_workflow.repair_acting_scope(direction, run["script"])
        check_errors = rc3_direction.run_check_direction(direction, run["script"], assets)
        # Batch 3: the scene graph (staging pass) is written before the direction shows as done.
        staging_fields: dict[str, Any] = {}
        scene_docs: dict[str, dict[str, Any]] = {}  # RC4 E1c: per-scene snapshots, stored after the direction
        unavailable: list[str] = []  # RC4 SA-P4 P4-C-6: derived fields whose verified scene state could not be read
        if settings.rc3_scene_graph_enabled:
            await progress.mark(job, "staging", update_direction)
            world = await _world_state(job.project_id)
            # W6: each scene's timeline, and a flashback's own state.
            timelines, scene_world = await _timeline_state(job.project_id, run, world)
            # RC4 SA-P4 P4-C-7b (owner decision B1): the verified v4 staging path (the Settings check guarantees the
            # workflow contract, the scene graph, constrained staging and the v2 readers are on with it, B2).
            v4 = settings.rc3_constrained_staging_v4_enabled
            room_read_failed = False
            if v4:
                # P-05 (P5-1, P5-2): a failed Bible read makes every script place ROOM_UNAVAILABLE, never roomless.
                rooms, room_read_failed = await _bible_room_read(job.project_id)
            else:
                # RC4 E1c: the Bible's rooms, only when a gate that uses them is on.
                rooms = (
                    await _bible_rooms(job.project_id)
                    if settings.rc3_scene_state_enabled or settings.rc3_constrained_staging_enabled
                    else {}
                )
            staging_fields = await _stage(
                recorder,
                run=run,
                direction=direction,
                assets=assets,
                provider_id=provider_id,
                model=model,
                api_key=api_key,
                # B10: the v4 path takes no opening before P4-C-7c, and the v1 episode summary is never read for it.
                opening_state=None if v4 else await _opening_state(job.project_id),
                world_state=world,
                timelines=timelines,
                scene_world=scene_world,
                abilities=await _ability_inputs(job.project_id),
                relations=await _relation_inputs(job.project_id),
                rooms=rooms,
                rooms_unavailable=_unavailable_places(run["script"], room_read_failed),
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
                staging_fields["stateValidationSummary"] = rc3_state_review.summary(records)
                staging_fields["stateChain"] = _verified_state_chain(job_id, run["script"], records, timelines)
            if settings.rc3_carry_forward_enabled:
                skip = (
                    story_position.non_main(
                        story_position.scene_timelines(
                            run["script"], staging_fields.get("sceneGraphs"), run.get("sceneTimelineOverrides")
                        )
                    )
                    if settings.rc3_story_timeline_enabled
                    else frozenset()
                )
                mode = settings.rc3_entity_registry_mode
                extra: dict[str, Any] = {"by_entity": True} if mode == "on" else {}
                if settings.rc3_world_state_enabled:
                    # W3: where each scene is, for the place checks.
                    extra["locations"] = {
                        s.get("scene_id"): s.get("location_ref") for s in (run["script"] or {}).get("scenes") or []
                    }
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
        status = reply["status"]
        if unavailable:
            # RC4 SA-P4 P4-C-6 (QPC6-1, QPC6-2): the direction and its paid staging are kept, but go to review with
            # one blocking check error per field left out. Review is never approved or edited, and the review
            # override refuses a direction with check errors; only a re-run clears it.
            check_errors = [*check_errors, *(f"{STATE_UNAVAILABLE}:{field}" for field in unavailable)]
            status = "review"
        await update_direction(
            {
                "status": status,
                "direction": direction,
                "issues": issues,
                "checkErrors": check_errors,
                **({"actingRepairs": acting_repairs} if acting_repairs else {}),
                "directionDigest": rc3_direction.direction_digest(direction),
                # Warn-only (batch 1): shots whose text still describes a cut or a 2nd framing.
                **(
                    {"framingWarnings": multi_framing_shots(direction)}
                    if settings.rc3_one_framing_enabled
                    else {}
                ),
                **staging_fields,
                # Warn-only (batch 2): the shot count against target / 5 shots, within 15 %.
                **(
                    {
                        "shotBudget": budget_report(
                            direction, (run.get("brief") or {}).get("target_duration_sec")
                        )
                    }
                    if settings.rc3_shot_budget_enabled
                    else {}
                ),
            }
        )
        if scene_docs:
            try:
                await runs.put_scene_state(project_id, run_id, job_id, scene_docs)
            except Exception:  # noqa: BLE001 - S0: the snapshots never fail the direction
                logger.warning(f"[RC3-DIRECTION] scene state snapshots not stored for {job_id}", exc_info=True)
        await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
        return {
            "job_id": job_id,
            "status": "completed",
            "direction_status": status,
            "check_errors": check_errors,
        }

    try:
        return await steps()
    except rc3_scene_graph.StampedGraphError as exc:
        # RC4 SA-P4 P4-C-6 (QPC6-4): any other stamped failure that reaches the job fails it with the runtime's
        # code, never retried; the reader's detail stays in the log, out of the direction doc (QPC6-3).
        logger.error(f"[RC3-DIRECTION] Job {job_id}: {STATE_UNAVAILABLE_MESSAGE}: {exc}", exc_info=True)
        return await fail(STATE_UNAVAILABLE, STATE_UNAVAILABLE_MESSAGE)
    except Exception as exc:
        logger.exception(f"[RC3-DIRECTION] Job {job_id} crashed: {exc}")
        return await fail("internal_error", f"{type(exc).__name__}: {exc}")
