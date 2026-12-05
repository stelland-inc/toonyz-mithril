"""RC3 story understanding (01) + adaptation script (02) handler (#980).

Orchestration only; the pure logic is `app/core/rc3_script.py` and the prompts are
`app/prompts/rc3_templates.py`. One job runs 01, then 02, checks the script with the
package's `check_script`, renders the two views, and writes the run doc
`projects/{projectId}/rc3Runs/{jobId}`.

Each LLM call is booked on the credits ledger (#1014) at its recorded token usage; booking is fail-open.
Every call's request and reply goes to S3 under `rc3/{projectId}/{runId}/`; the run doc
holds the payloads and the S3 keys only (1 MiB doc limit).
"""

import asyncio
import logging
from typing import Any

from app.config import get_settings
from app.core import (
    rc3_derived,
    rc3_fidelity,
    rc3_ledger,
    rc3_scene_text,
    rc3_script,
    rc3_source_version,
    story_entities,
)
from app.core.llm_stage_selection import resolve_stage_llm
from app.core.series_link import match_checked_series
from app.core.state_machine import JobStateMachine
from app.models.job import JobStatus
from app.observability import bind_job_context
from app.prompts.rc3_candidates import CANDIDATES, candidate_template
from app.prompts.rc3_templates import (
    ACTIVE_RC3_ADAPTATION_SCRIPT_CANON_PROMPT,
    ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT,
    ACTIVE_RC3_STORY_UNDERSTANDING_CANON_PROMPT,
    ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT,
)
from app.providers.llm import get_llm_provider
from app.services import rc3_derived_inputs
from app.services.firestore import get_job_queue_service, get_rc3_run_service
from app.services.s3 import download_text_object
from app.workers.handlers.original_dialogue import load_id_converter_doc
from app.workers.handlers.rc3_calls import (
    SUPPORTED_PROVIDERS,
    CallRecorder,
    RunStoppedError,
    call_stage,
)

logger = logging.getLogger(__name__)
settings = get_settings()


async def process_rc3_script(job_id: str) -> dict:
    """Run RC3 01 then 02 for one job and write the run doc."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[RC3-SCRIPT] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    runs = get_rc3_run_service()

    async def update_run(fields: dict[str, Any]) -> None:
        await runs.update_run(job.project_id, job_id, fields)

    recorder = CallRecorder(f"rc3/{job.project_id}/{job_id}", update_run, job=job)

    async def fail(code: str, message: str) -> dict:
        await recorder.update({"status": "failed", "error": {"stage": None, "message": message}})
        await job_queue_service.fail_job(job_id, code, message, retryable=False)
        return {"job_id": job_id, "status": "failed", "error": message}

    # Any exception the steps below do not handle themselves must still end the job and the
    # run doc as failed. The task wrapper only logs, so without this a crash (e.g. a render
    # IndexError) left the job GENERATING and the run doc running, and stage 40 spun forever.
    try:
        return await _run_script(job_id, job, job_queue_service, recorder, fail)
    except Exception as exc:
        logger.exception(f"[RC3-SCRIPT] Job {job_id} crashed: {exc}")
        return await fail("internal_error", f"{type(exc).__name__}: {exc}")


async def _by_identity(runs: Any, state: dict[str, Any], predecessor: str, project_id: str) -> dict[str, Any]:
    """W2: the carried state with each character's and fact's identity and its IDs in this
    episode; the state unchanged when the index cannot be read."""
    try:
        index = await runs.entity_index(project_id)
        return story_entities.annotate_state(state, index, predecessor, project_id) or state
    except Exception:
        logger.warning(f"[RC3-SCRIPT] could not resolve identities for {project_id}", exc_info=True)
        return state


async def _world_state(project_id: str) -> list[dict[str, Any]] | None:
    """W3: what is true at the start of this episode, resolved from the approved facts of the
    earlier episodes (by identity with W2 on); None without the gate or when it cannot be read.
    RC4 SA-P4 P4-D-4a: read by ``rc3_derived_inputs.world_state``; this wrapper keeps the fail-open None."""
    read = await rc3_derived_inputs.world_state(get_rc3_run_service, project_id, rc3_derived.flags_from(settings))
    if read.status == rc3_derived_inputs.FAILED:
        logger.warning(f"[RC3-SCRIPT] could not resolve the world state of {project_id}", exc_info=read.error)
    return read.value


async def _world_states_as_of(project_id: str, anchors: dict[str, Any]) -> dict[str, list[dict[str, Any]]] | None:
    """W6: ``{sceneId: world state as of the scene's anchor}`` for anchored flashbacks; None when
    the ledger cannot be read. Ranks come from the W1 episode order when there is one.
    RC4 SA-P4 P4-D-4a: read by ``rc3_derived_inputs.world_states_as_of``; this wrapper keeps the fail-open None."""
    read = await rc3_derived_inputs.world_states_as_of(get_rc3_run_service, project_id, anchors,
                                                       rc3_derived.flags_from(settings))
    if read.status == rc3_derived_inputs.FAILED:
        logger.warning(f"[RC3-SCRIPT] could not resolve flashback states of {project_id}", exc_info=read.error)
    return read.value


async def _series_canon(job: Any, glossary: Any, project: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Audit P3.2: ``rc3_canon.rows`` for this episode, or [] without a series, masters or on error. ``project`` is the
    project doc when the caller has already read it (#1077: the candidate lookup), so it is not read twice."""
    from app.core import rc3_canon
    from app.workers.handlers.rc3_voices import load_masters

    try:
        if project is None:
            project = (await get_rc3_run_service().get_project(job.project_id)) or {}
        series_id = project.get("seriesId")
        # Phase 0 P0C-SW-2: the series the job's check recorded (``rc3_job_access.may_run``); a link changed since is
        # refused before any master is read, and the script goes without canon, as with the switch off (logged).
        match_checked_series(job.project_id, series_id)
        masters = await load_masters(series_id)
        return rc3_canon.rows(masters, rc3_script.glossary_entries(glossary)) if masters else []
    except Exception:
        logger.warning(f"[RC3-SCRIPT] {job.id} series canon skipped", exc_info=True)
        return []


def _project_candidate(project: dict[str, Any]) -> str:
    """#1077 P4: the project's ``rc3Candidate`` ('' when it has none)."""
    value = project.get("rc3Candidate")
    return value.strip() if isinstance(value, str) else ""


async def _source_checks(
    story_pack: dict[str, Any],
    script: dict[str, Any] | None,
    paragraphs: Any,
    glossary: Any,
    brief: Any,
    script_digest: str | None = None,
    contract: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Audit RC3-06 / RC3-13: ``{"sourceChecks": …}``, the StoryPack and the script checked against the source.

    Warn-only and fail-open. The run's verdict (``checkErrors``) and status never depend on it. Empty when
    ``rc3_source_checks_enabled`` is off, or when the check itself fails. Stamped with the script's digest and the
    glossary's, so the page hides it once an edit changes the script and the edit route can recheck with the same
    glossary. Runs in a thread: the check is pure Python and takes up to about a second on a long episode.

    F1-02: with ``rc4_adaptation_rules_enabled`` also on, the check adds the adaptation rules, given the fidelity
    contract that applies to the run (``contract``). Off, the check is called exactly as before.
    """
    if not get_settings().rc3_source_checks_enabled:
        return {}
    try:
        from app.core import rc3_source_checks

        rules = (
            {"adaptation_rules": True, "contract": contract} if get_settings().rc4_adaptation_rules_enabled else {}
        )
        result = await asyncio.to_thread(
            rc3_source_checks.check, story_pack, script, paragraphs, glossary, brief, **rules
        )
        return {"sourceChecks": rc3_source_checks.stamp(result, script_digest, glossary)}
    except Exception:
        logger.warning("[RC3-SCRIPT] source checks failed; the run goes on without them", exc_info=True)
        return {}


async def _start_semantic_review(job: Any, script_digest: str) -> None:
    """#1059 D6: queue the advisory meaning review of a ready script. Nothing here can change the script job."""
    try:
        from app.workers.handlers.rc3_semantic_review_generation import start_automatic

        await start_automatic(job, script_digest)
    except Exception:
        logger.warning(f"[RC3-SCRIPT] {job.id} semantic review not started", exc_info=True)


async def _remap_places(job: Any, glossary: Any, story_pack: dict[str, Any], recorder: Any) -> dict[str, Any]:
    """Audit P2.5: map new place IDs back onto earlier runs' IDs that have a sheet; fail-open."""
    from app.core import rc3_place_remap

    try:
        runs = get_rc3_run_service()
        # Audit F3: the job id is the run id (``rc3_run_id`` is a direction job's field, None here). This run's text
        # record decides which earlier runs' paragraph IDs mean the same paragraphs.
        current = await runs.get_run(job.project_id, job.id) or {}
        earlier = [r for r in await runs.list_recent_runs(job.project_id) if r.get("runId") != job.id]
        sheet_ids = {
            str(i)
            for background in await runs.list_backgrounds(job.project_id)
            if any(isinstance(a, dict) and a.get("imageRef") for a in background.get("angles") or [])
            for i in [background.get("matchedLocationId"), *(background.get("rc3Aliases") or [])]
            if i
        }
        glossary_ids = {
            e["id"] for e in rc3_script.glossary_entries(glossary) if str(e.get("type")).upper() == "LOCATION"
        }
        known = rc3_place_remap.known_places(earlier, sheet_ids)
        same_text = rc3_place_remap.known_places(rc3_place_remap.same_text_runs(earlier, current), sheet_ids)
        repairs, unsure = rc3_place_remap.plan(story_pack, known, glossary_ids, source_known=same_text)
        if not repairs and not unsure:
            return story_pack
        remapped = rc3_place_remap.apply(story_pack, repairs)
        await recorder.update({"storyPack": remapped, "placeIdRepairs": repairs, "placeIdQueue": unsure})
        return remapped
    except Exception:
        logger.warning(f"[RC3-SCRIPT] {job.id} place ID remap skipped", exc_info=True)
        return story_pack


async def _previous_state(project_id: str) -> tuple[dict[str, Any] | None, str | None]:
    """Batch 8: the predecessor episode's end state for 01, and the project it came from.

    ``(None, None)`` without the gate, a predecessor or a stored end state; fail-open.
    """
    if not (settings.rc3_carry_forward_enabled and settings.rc3_scene_graph_enabled):
        return None, None
    try:
        runs = get_rc3_run_service()
        if settings.rc3_story_timeline_enabled:
            # W1: the episode before this one in the series' order.
            predecessor = await runs.previous_episode(project_id)
        else:
            predecessor = ((await runs.get_project(project_id)) or {}).get("predecessorId")
        if not predecessor:
            return None, None
        state = ((await runs.get_project(predecessor)) or {}).get("rc3EndState")
        if not state:
            return None, None
        # Batch 14: the facts a PD approved in the previous episode's ledger; batch 16: in every
        # other episode of the series when the project has one; W0: in the earlier ones only,
        # without scene-scoped facts.
        fixes = settings.rc3_continuity_fixes_enabled
        series = await (runs.list_earlier_ledger if fixes else runs.list_series_ledger)(project_id)
        facts = rc3_ledger.approved_facts(series or await runs.list_ledger(predecessor), lasting_only=fixes)
        state = {**state, "approvedFacts": facts} if facts else state
        if settings.rc3_entity_registry_mode == "on":
            state = await _by_identity(runs, state, predecessor, project_id)
        world = await _world_state(project_id)
        if world is not None:
            state = {**state, "worldState": world}
        return state, predecessor
    except Exception:
        logger.warning(f"[RC3-SCRIPT] could not read the previous episode of {project_id}", exc_info=True)
        return None, None


async def _run_script(job_id: str, job: Any, job_queue_service: Any, recorder: CallRecorder, fail) -> dict:
    """The script job's steps; `process_rc3_script` turns an uncaught exception into a failure."""
    try:
        text = await download_text_object(job.rc3_text_s3_key) if job.rc3_text_s3_key else ""
    except Exception as exc:
        return await fail(
            "source_text_unavailable",
            f"Failed to read source text: {type(exc).__name__}: {exc}",
        )
    if not text.strip():
        return await fail("invalid_request", "No source text provided")

    try:
        provider_id, model = resolve_stage_llm(
            "story_adaptation",
            settings.story_adaptation_llm_provider,
            settings.story_adaptation_llm_model,
            job.llm_provider,
        )
    except ValueError as exc:
        return await fail("invalid_request", str(exc))
    if provider_id not in SUPPORTED_PROVIDERS:
        return await fail(
            "invalid_request",
            f"RC3 script supports gemini and anthropic only; resolved provider is {provider_id!r}",
        )
    api_key = settings.gemini_api_key or ""
    if provider_id == "gemini" and not api_key:
        return await fail("invalid_request", "No Gemini API key configured")

    state_machine = JobStateMachine(job_id, job.status)
    state_machine.transition_to(JobStatus.GENERATING)
    await job_queue_service.update_job_status(job_id, JobStatus.GENERATING)

    split_mode = (
        rc3_script.PARAGRAPH_SPLIT_LINE
        if settings.rc3_line_paragraphs_enabled
        else rc3_script.PARAGRAPH_SPLIT_BLANK
    )
    paragraphs = rc3_script.split_paragraphs(text, split_mode)
    fidelity_contract: dict[str, Any] | None = None
    fidelity_skipped: dict[str, Any] | None = None
    if settings.rc3_fidelity_contract_enabled:
        # Audit P1.1: the part's fidelity contract, if the PD made one (fail-open to none).
        stored_contract: dict[str, Any] | None = None
        try:
            stored_contract = await get_rc3_run_service().get_fidelity_contract(job.project_id, job.part_index or 0)
        except Exception:
            logger.warning(f"[RC3-SCRIPT] Job {job_id}: could not read the fidelity contract", exc_info=True)
        if stored_contract:
            # Audit F2: only a contract made for this run's story applies (the same rule as the edit route).
            run_doc: dict[str, Any] | None = None
            try:
                run_doc = await get_rc3_run_service().get_run(job.project_id, job_id)
            except Exception:
                logger.warning(f"[RC3-SCRIPT] Job {job_id}: could not read the run's story", exc_info=True)
            fidelity_contract, fidelity_skipped = rc3_fidelity.select_contract(
                stored_contract, rc3_fidelity.run_story(run_doc, text)
            )
            if fidelity_skipped:
                logger.info(f"[RC3-SCRIPT] Job {job_id}: fidelity contract not used ({fidelity_skipped['skipped']})")
    id_converter_doc = await load_id_converter_doc(job.project_id, f"[RC3-SCRIPT] Job {job_id}")
    if id_converter_doc is None:
        # Audit F6a: the shared loader answers None when the read failed (and {} when nothing is stored). Writing the
        # script with an empty glossary would hide the failure, so the job stops before any model call.
        return await fail(
            "glossary_unavailable",
            "The story's glossary could not be read, so no script was written. Please try again.",
        )
    glossary = id_converter_doc.get("glossary") or []
    # Audit P3.2: the series canon of the recurring characters this episode uses (fail-open to none).
    project: dict[str, Any] | None = None
    if settings.rc3_candidates_enabled:
        # #1077 S5: Sandbox only (the setting is refused elsewhere). Read once, here, and reused by the series canon. An
        # unreadable project fails the job: an eval project that asked for a candidate must not silently run the
        # deployed text.
        try:
            project = (await get_rc3_run_service().get_project(job.project_id)) or {}
        except Exception as exc:
            return await fail("candidate_unavailable", f"The project's candidate could not be read: {type(exc).__name__}: {exc}")
    canon = await _series_canon(job, glossary, project) if settings.rc3_series_canon_enabled else []
    story_template = ACTIVE_RC3_STORY_UNDERSTANDING_CANON_PROMPT if canon else ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT
    script_template = ACTIVE_RC3_ADAPTATION_SCRIPT_CANON_PROMPT if canon else ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT
    candidate_fields: dict[str, Any] = {}
    if project is not None:
        # An eval project names a candidate 02 text; only 02's template changes, and an unknown name fails the job
        # before any model call.
        candidate_name = _project_candidate(project)
        if candidate_name:
            if candidate_name not in CANDIDATES:
                return await fail("unknown_candidate", f"No candidate named {candidate_name!r} is registered.")
            script_template = candidate_template(candidate_name, bool(canon))
            candidate_fields = {"candidate": {"name": candidate_name, "version": CANDIDATES[candidate_name].version}}
    canon_input = {"series_canon": canon} if canon else {}
    brief = job.rc3_brief or {}
    brief_fields: dict[str, Any] = {}
    if brief.get("allow_voiceover") and not rc3_script.voiceover_allowed(brief):
        # Audio V6: narration is an optional choice per run, only where the feature is on.
        brief = {**brief, "allow_voiceover": False}
        # Audit F10c: the run's brief is what edits, Direction and the storyboard read later, so it says what this
        # run used; the request is kept beside it.
        brief_fields = {"brief": brief, "briefOverrides": {"allow_voiceover": {"asked": True, "used": False}}}
    item_refs = rc3_script.item_refs_by_paragraph(
        paragraphs, glossary, include_names=settings.rc3_span_tagging_enabled
    )

    if canon:
        await recorder.update({"seriesCanon": {"characters": len(canon), "ids": [row["id"] for row in canon]}})
    await recorder.update(
        {
            "model": {"provider": provider_id, "model": model},
            **brief_fields,
            **candidate_fields,
            "source.s3Key": job.rc3_text_s3_key,
            "source.paragraphCount": len(paragraphs),
            # The rule the source was cut with; the edit route re-splits with the same one.
            "source.paragraphSplit": split_mode,
            # Audit F5: the glossary the run was made with, so a later glossary change shows the run as outdated.
            "source.glossaryDigest": rc3_source_version.glossary_digest(glossary),
            # #999: which glossary items each paragraph tags, so the sheets step and the
            # direction job never re-split the text.
            "sourceItemRefs": item_refs,
        }
    )
    if settings.rc3_source_binding_enabled:
        # Step 3 M1 U3: bind the run to its original text, once, before any model call. Never fails the run.
        try:
            from app.services import rc3_source_binding

            await rc3_source_binding.bind_run(job, text=text, split=split_mode, id_converter_doc=id_converter_doc)
        except Exception:
            logger.warning(f"[RC3-SCRIPT] Job {job_id}: the text binding was skipped", exc_info=True)
    previous_state, previous_from = await _previous_state(job.project_id)
    if previous_from:
        await recorder.update({"previousStateFrom": previous_from})

    provider = get_llm_provider(provider_id)

    from app.runtime import progress

    await progress.mark(job, "understanding", recorder.update)
    try:
        story_reply = await call_stage(
            recorder,
            provider=provider,
            provider_id=provider_id,
            model=model,
            api_key=api_key,
            template=story_template,
            stage="rc3_story_understanding",
            schema_name="story",
            file_name="01_story_understanding.json",
            payload={
                "brief": brief,
                "source_bundle": rc3_script.build_source_bundle(paragraphs, glossary),
                "previous_state": previous_state,
                **canon_input,
            },
        )
        if story_reply["status"] == "blocked":
            await recorder.update({"status": "blocked", "storyIssues": story_reply["issues"]})
            await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
            return {"job_id": job_id, "status": "completed", "run_status": "blocked"}

        story_pack = story_reply["payload"]
        await recorder.update({"storyPack": story_pack, "storyIssues": story_reply["issues"]})
        if settings.rc3_series_assets_enabled:
            # Audit P2.5 (SER-01/02): a rerun keeps the place IDs that already have sheets.
            story_pack = await _remap_places(job, glossary, story_pack, recorder)

        current = await job_queue_service.get_job(job_id)
        if current and current.cancellation_requested:
            await recorder.update(
                {"status": "failed", "error": {"stage": None, "message": "cancelled"}}
            )
            await job_queue_service.update_job_status(job_id, JobStatus.CANCELLED)
            return {"job_id": job_id, "status": "cancelled"}

        await progress.mark(job, "writing", recorder.update)
        script_reply = await call_stage(
            recorder,
            provider=provider,
            provider_id=provider_id,
            model=model,
            api_key=api_key,
            template=script_template,
            stage="rc3_adaptation_script",
            schema_name="adaptation",
            file_name="02_adaptation_script.json",
            payload={
                "brief": brief,
                "StoryPack": story_pack,
                "editorial_contract": {
                    **rc3_script.build_editorial_contract(paragraphs, story_pack),
                    # Audit P1.1: what must survive, from the fidelity contract.
                    **rc3_fidelity.editorial_inputs(fidelity_contract),
                },
                "source": paragraphs,
                "timing_feedback": None,
                **canon_input,
            },
        )
    except RunStoppedError as stop:
        await job_queue_service.fail_job(job_id, "provider_error", str(stop), retryable=False)
        return {"job_id": job_id, "status": "failed", "error": str(stop)}

    script_issues = script_reply["issues"]
    if script_reply["status"] == "blocked":
        await recorder.update(
            {
                "status": "blocked",
                "scriptIssues": script_issues,
                **await _source_checks(story_pack, None, paragraphs, glossary, brief, contract=fidelity_contract),
            }
        )
        await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
        return {"job_id": job_id, "status": "completed", "run_status": "blocked"}

    await progress.mark(job, "checking", recorder.update)
    script, repairs = rc3_script.repair_unnamed_speakers(script_reply["payload"])
    voiceover_repairs: list[dict[str, Any]] = []
    if not rc3_script.voiceover_allowed(brief):
        # Audit P0.3 (STY-06): a voice-over the project does not allow would be a dead end.
        from app.core import rc3_workflow

        script, voiceover_repairs = rc3_workflow.repair_voiceover(script)
    locked_repairs: list[dict[str, Any]] = []
    if fidelity_contract is not None:
        # Audit P1.1 follow-up: a locked line the model changed goes back into its beat, from the source.
        script, locked_repairs = rc3_fidelity.restore_locked_lines(
            script, paragraphs, fidelity_contract, rc3_script.entity_names(story_pack)
        )
    check_errors = rc3_script.run_check_script(script, paragraphs, story_pack, brief)
    located = rc3_script.run_check_error_refs(script, story_pack, paragraphs, brief)
    check_error_refs = {code: located[code] for code in check_errors if code in located}
    # Audit P1.1: the contract's codes join the package's; every dialogue beat gets its record. Audit F2: a contract
    # made for another story is not checked against; the run records why instead.
    codes, where, fidelity_record = rc3_fidelity.run_fidelity(
        script, paragraphs, fidelity_contract, fidelity_skipped, rc3_script.entity_names(story_pack)
    )
    if fidelity_contract is not None:
        check_errors = sorted(set(check_errors) | set(codes))
        check_error_refs.update(where)
    fidelity_fields: dict[str, Any] = {"fidelity": fidelity_record} if fidelity_record is not None else {}
    views = rc3_script.render_views(script, story_pack)
    speech_fields: dict[str, Any] = {}
    if get_settings().rc3_duration_planner_enabled:
        # Audit P1.5 (DUR-01, STY-16): the dialogue's spoken seconds against the target, warn-only.
        from app.core import rc3_duration

        load = rc3_duration.speech_load(script, brief.get("target_duration_sec"))
        speech_fields = {"speechLoad": load} if load else {}
    # #1037 D2/D4.
    scene_text = {"sceneText": rc3_scene_text.find(script, item_refs)}
    await recorder.update(
        {
            **speech_fields,
            **scene_text,
            "status": "ready",
            "script": script,
            "scriptIssues": script_issues,
            "checkErrors": check_errors,
            "checkErrorRefs": check_error_refs,
            "views": views,
            "unnamedSpeakerRepairs": repairs,
            **fidelity_fields,
            **({"voiceoverRepairs": voiceover_repairs} if voiceover_repairs else {}),
            **({"lockedLineRepairs": locked_repairs} if locked_repairs else {}),
            **await _source_checks(
                story_pack, script, paragraphs, glossary, brief, views["scriptDigest"], contract=fidelity_contract
            ),
        }
    )
    await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
    await _start_semantic_review(job, views["scriptDigest"])
    return {
        "job_id": job_id,
        "status": "completed",
        "run_status": "ready",
        "check_errors": check_errors,
    }
