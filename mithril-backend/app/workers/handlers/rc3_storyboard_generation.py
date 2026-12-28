"""RC3 storyboard (05) handler (#982).

Orchestration only; the pure logic is `app/core/rc3_storyboard.py` and the prompt is
`app/prompts/rc3_templates.py`. One job runs 05 on the PD-approved direction with the run's
own model, checks the frames against the direction's shots, and writes the storyboard doc
`projects/{projectId}/rc3Runs/{runId}/directions/{directionId}/storyboards/{jobId}`. It never draws or
queues a keyframe: a person starts them, for the shots and the price they confirm
(`app/services/rc3_keyframe_start.py`). Only an approved picture whose inputs are unchanged is copied, free.

Each LLM call is booked on the credits ledger (#1014) at its recorded token usage; booking is fail-open.
Every call's request and reply goes to S3 under
`rc3/{projectId}/{runId}/storyboard/{jobId}/`; the doc holds the payloads and the S3 keys only.
"""

import copy
import logging
from typing import Any

from app.api.deps import CurrentUser
from app.api.video_key_access import has_project_access
from app.config import get_settings
from app.core import (
    rc3_camera_side,
    rc3_door_hands_off,
    rc3_env_config,
    rc3_handoff_carry,
    rc3_identity,
    rc3_key_shots,
    rc3_scene_entry,
    rc3_scene_graph,
    rc3_scene_text,
    rc3_script,
    rc3_step3_access,
    rc3_step3_planning,
    rc3_step5_request_fixes,
    rc3_step45_consistency,
    rc3_storyboard,
    rc4_approved_picture,
    rc4_cast_gate,
    rc4_fact_gate,
    rc4_frame_words,
    rc4_place_names,
    rc4_shot_agreement,
    rc4_staging_versions,
)
from app.core.state_machine import JobStateMachine
from app.models.job import JobStatus
from app.observability import bind_job_context
from app.prompts import rc3_place_plan_blocks as place_plan_blocks
from app.prompts import rc3_shot_facts as facts_prompts
from app.prompts import rc3_step3_planning as planning_prompts
from app.prompts import rc4_shot_intent
from app.prompts.rc3_templates import storyboard_template
from app.providers.llm import get_llm_provider
from app.services import rc3_places as rc3_places_service
from app.services import rc3_world_model as rc3_world_model_service
from app.services import rc4_cast_context as rc4_cast_context_service
from app.services import rc4_cast_gate as rc4_cast_gate_service
from app.services import rc4_fact_gate as rc4_fact_gate_service
from app.services import rc4_identity_records, rc4_render_pins, rc4_step3_staleness
from app.services import rc4_shot_record_v2 as rc4_shot_record_v2_service
from app.services.firestore import get_job_queue_service, get_rc3_run_service, live_asset_sources
from app.workers.handlers.rc3_calls import (
    DIRECTION_CHANGED_MESSAGE,
    SCRIPT_CHANGED_MESSAGE,
    SUPPORTED_PROVIDERS,
    CallRecorder,
    RunStoppedError,
    call_stage,
    carry_frames,
    direction_changed_since,
    script_changed_since,
)

logger = logging.getLogger(__name__)
settings = get_settings()


def _scene_texts(run: dict[str, Any], direction_doc: dict[str, Any]) -> dict[str, dict[str, str]]:
    """#1037 D9: each shot's on-screen texts now."""
    return rc3_scene_text.texts_by_shot(
        direction_doc.get("direction") or {}, run.get("sceneText"), run.get("script"), run.get("sourceItemRefs")
    )


# E-04 (S3-206): why a storyboard was sent nothing from the Step 3 package (``step3Planning.refused``), besides the
# package's own refusals (``OFF``, ``NOT_OPTED_IN``, ``SCRIPT``, ``PARAGRAPHS``) and the render reader's
# (``source_unavailable``, ``read_failed``).
STEP3_PERSON_REFUSED = "PERSON_REFUSED"  # the job's user may not use the project: nothing of it is read
STEP3_PERSON_UNKNOWN = "PERSON_UNKNOWN"  # the person check could not be read: nothing of it is read
STEP3_IDENTITY_UNREADABLE = "IDENTITY_UNREADABLE"  # the face-hidden constraints could not be read: no look is sent
STEP3_BUILD_FAILED = "BUILD_FAILED"  # the looks could not be made from the package


def _planning_record(package: dict[str, Any] | None, direction: dict[str, Any], **kw: Any) -> dict[str, Any]:
    """E-04c: the storyboard's ``step3Planning`` record, with whether its direction was planned from the same records
    (``directionPackage``, E04B-D1 b)."""
    return {**rc3_step3_planning.record(package, **kw), rc4_render_pins.DIRECTION_PACKAGE_FIELD: direction}


async def _step3_looks(job: Any, runs: Any, project_id: str, run_id: str, run: dict[str, Any], direction_id: str,
                       direction_doc: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """E-04 (S3-206): ``(the 05 field's value or None, the storyboard's step3Planning record)``. Never raises.

    In this order, each refusal reading nothing further: the shared Step 3 gate (``rc3_step3_access``: the records
    switch with the foundation switch, the opt-in list, never the frozen evidence project); the person (A-19 C2: the
    job's user, set by the server from the verified session, must still be allowed the project, by
    ``require_project_access``'s rule); then the package, through the render's one gated reader
    (``rc4_render_pins.package_for``: the gate again, the run and its text, then the package's entry point with no
    settings, A19-D7); then (E-04c) the package the direction stored, compared with it
    (``rc4_render_pins.direction_package``: one read, never a refusal); then the face-hidden constraints of the identity
    records (the same source C-01 and C-06 read). Every record says whether the direction is current
    (``directionPackage``); with no package built it is ``unknown`` and the direction's is not read.
    """
    nothing = rc4_render_pins.no_direction_package()
    current = get_settings()
    if not rc3_step3_access.enabled(current):
        return None, _planning_record(None, nothing, refused="OFF")
    if not rc3_step3_access.opted_in(project_id, current):
        return None, _planning_record(None, nothing, refused="NOT_OPTED_IN")
    try:
        allowed = await has_project_access(project_id, CurrentUser(uid=job.user_id or ""))
    except Exception:  # noqa: BLE001 - the person is not known to be allowed: nothing is read
        logger.warning(f"[RC3-STORYBOARD] {job.id}: the person check failed; no Step 3 looks", exc_info=True)
        return None, _planning_record(None, nothing, refused=STEP3_PERSON_UNKNOWN)
    if not allowed:
        logger.warning(f"[RC3-STORYBOARD] {job.id}: the job's user may not use project {project_id}; no Step 3 looks")
        return None, _planning_record(None, nothing, refused=STEP3_PERSON_REFUSED)
    built, refused = await rc4_render_pins.package_for(runs, project_id, run_id)
    if built is None:
        return None, _planning_record(None, nothing, refused=refused)
    direction = await rc4_render_pins.direction_package(project_id, run_id, direction_id, built, run, direction_doc)
    if direction["status"] == rc4_render_pins.CHANGED:
        logger.warning(f"[RC3-STORYBOARD] {job.id}: {len(direction['changed'])} Step 3 record(s) changed since "
                       f"direction {direction_id} was planned; recorded, not refused")
    try:
        hidden = rc3_identity.face_hidden_ids(await rc4_identity_records.read(runs, project_id))
    except Exception:  # noqa: BLE001 - who hides a face is not known: no look is sent
        logger.warning(f"[RC3-STORYBOARD] {job.id}: the identity records could not be read; no Step 3 looks",
                       exc_info=True)
        return None, _planning_record(built, direction, refused=STEP3_IDENTITY_UNREADABLE)
    # PV12-F1: each scene's walked staging, so a carried thing staging moves is left out of the scene's look. A scene
    # that cannot be walked is read as without staging, and so is every scene when the graphs cannot be read at all.
    try:
        staged = rc3_scene_graph.scene_states(direction_doc)
    except Exception:  # noqa: BLE001 - the looks are sent as without staging
        logger.warning(f"[RC3-STORYBOARD] {job.id}: the scene graphs could not be read; looks without staging",
                       exc_info=True)
        staged = {}
    try:
        block, part = rc3_step3_planning.storyboard_block(built, run["script"], hidden, staged)
    except Exception:  # noqa: BLE001 - the looks only add to the request; 05 runs as today
        logger.warning(f"[RC3-STORYBOARD] {job.id}: the Step 3 looks could not be made", exc_info=True)
        return None, _planning_record(built, direction, refused=STEP3_BUILD_FAILED)
    return block, _planning_record(built, direction, parts={"storyboard": part})


async def store_step4_holds(runs: Any, project_id: str, run_id: str, direction_id: str,
                            direction_doc: dict[str, Any], fact_gate: dict[str, Any]) -> None:
    """Slice 3 (review R1): the camera-side holds the storyboard gate found (``FACT_VIEWPOINT_*``, Step 4's to decide)
    written onto the Direction as its ``factCheck`` and ``FACT:`` codes, only when the Direction has none for its
    current text (an older one) and only onto that same text and stands. Never raises: the storyboard's own record
    stands either way."""
    from app.core import rc4_direction_facts as dfacts

    codes = {rc4_fact_gate.VIEWPOINT_MISSING, rc4_fact_gate.VIEWPOINT_CONFLICT, rc4_fact_gate.VIEWPOINT_UNKNOWN}
    held = {shot: [f for f in record.get("findings") or [] if f.get("code") in codes]
            for shot, record in (fact_gate.get("shots") or {}).items()}
    held = {shot: found for shot, found in held.items() if found}
    existing = direction_doc.get("factCheck") or {}
    if not held or existing.get("directionDigest") == direction_doc.get("directionDigest"):
        return
    text, stands = direction_doc.get("directionDigest"), rc4_fact_gate.viewpoints_digest(direction_doc)
    record = dfacts.summary(held, text, stands)

    def decide(current: dict[str, Any] | None) -> dict[str, Any] | None:
        if not current or current.get("directionDigest") != text or rc4_fact_gate.viewpoints_digest(current) != stands:
            return None
        errors = [*(e for e in current.get("checkErrors") or [] if not str(e).startswith("FACT:")),
                  *dfacts.codes(record)]
        return {"factCheck": record, "checkErrors": errors}

    try:
        await runs.transact_direction(project_id, run_id, direction_id, decide)
    except Exception:  # noqa: BLE001 - the storyboard's record already holds the shots
        logger.warning(f"[RC3-STORYBOARD] the Step 4 holds were not stored on direction {direction_id}", exc_info=True)


async def process_rc3_storyboard(job_id: str) -> dict:
    """Run RC3 05 for one job and write the storyboard doc. No keyframe is queued (see the module's words)."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[RC3-STORYBOARD] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    runs = get_rc3_run_service()
    project_id = job.project_id
    run_id = job.rc3_run_id or ""
    direction_id = job.rc3_direction_id or ""

    async def update_storyboard(fields: dict[str, Any]) -> None:
        await runs.update_storyboard(project_id, run_id, direction_id, job_id, fields)

    recorder = CallRecorder(f"rc3/{project_id}/{run_id}/storyboard/{job_id}", update_storyboard, job=job)

    async def fail(code: str, message: str, error_code: str | None = None) -> dict:
        # Phase B review M-4: with CC-3 on, a failure says whether it is CC-3's refusal (``errorCode``, the page's words),
        # and any other failure clears an earlier one. Off: the write is as before.
        coded = {"errorCode": error_code} if rc4_step3_staleness.enabled() or rc4_staging_versions.on() else {}
        await update_storyboard({"status": "failed", "error": {"stage": None, "message": message}, **coded})
        await job_queue_service.fail_job(job_id, code, message, retryable=False)
        return {"job_id": job_id, "status": "failed", "error": message}

    async def stop_held(fact_gate: dict[str, Any]) -> dict:
        """Facts not approved: the storyboard is left in review with the tasks, and 05 is not called."""
        codes = rc4_fact_gate.error_codes(fact_gate)
        await update_storyboard({"status": "review", "issues": [], "checkErrors": codes, "factGate": fact_gate})
        await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
        return {"job_id": job_id, "status": "completed", "storyboard_status": "review", "check_errors": codes,
                "frames_queued": [], "frames_carried": [], "frames_not_queued": []}

    # Any exception the steps below do not handle themselves must still end the job and its
    # doc as failed. The task wrapper only logs, so without this a crash left the job
    # GENERATING and the doc in progress, and the stage loaded forever.
    async def steps() -> dict:
        run = await runs.get_run(project_id, run_id) if run_id else None
        direction_doc = (
            await runs.get_direction(project_id, run_id, direction_id) if direction_id else None
        )
        storyboard_doc = (
            await runs.get_storyboard(project_id, run_id, direction_id, job_id)
            if direction_id
            else None
        )
        if not run or not direction_doc or not storyboard_doc:
            return await fail("invalid_request", "RC3 run, direction or storyboard document not found")
        if not direction_doc.get("direction") or not run.get("script"):
            return await fail("invalid_request", "The direction has no shots to draw")
        if rc4_shot_agreement.enabled(settings):
            direction_doc = rc4_shot_agreement.loaded(direction_doc, None, rc3_script.entity_names(run.get("storyPack") or {}),
                                                      approved=rc4_approved_picture.enabled(settings))
        if settings.rc3_place_plan_enabled:
            # The camera stands where the approved Direction's own words put it (put on the loaded document, never stored).
            direction_doc = rc3_camera_side.with_stands(direction_doc)

        model_info = run.get("model") or {}
        provider_id = model_info.get("provider")
        model = model_info.get("model")
        if not provider_id or not model:
            return await fail("invalid_request", "The run does not record the model that wrote it")
        if provider_id not in SUPPORTED_PROVIDERS:
            return await fail(
                "invalid_request",
                f"RC3 storyboard supports gemini and anthropic only; the run used {provider_id!r}",
            )
        api_key = settings.gemini_api_key or ""
        if not api_key:
            return await fail("invalid_request", "No Gemini API key configured")
        # Phase B review M-4 (CC-3, rc4_step3_staleness_enabled): a storyboard queued before an approved Step 3 record
        # changed is refused here, before 05 is paid for, against the job's own build. Off: nothing is read.
        stale = await rc4_step3_staleness.worker_refusal(runs, project_id, run_id, direction_id, direction_doc)
        if stale is not None:
            return await fail("invalid_request", stale, rc4_step3_staleness.STEP3_CHANGED)
        # Stage 2F (rc4_staging_versions_enabled): written on positions nobody approved, it would be paid for in vain.
        if not rc4_staging_versions.approval_stands(direction_doc):
            return await fail("invalid_request", rc4_staging_versions.NOT_APPROVED_MESSAGE, rc4_staging_versions.NOT_APPROVED)

        profile = storyboard_doc.get("providerProfile") or rc3_storyboard.image_provider_profile(
            rc3_storyboard.DEFAULT_ASPECT
        )

        state_machine = JobStateMachine(job_id, job.status)
        state_machine.transition_to(JobStatus.GENERATING)
        await job_queue_service.update_job_status(job_id, JobStatus.GENERATING)

        await update_storyboard({
            "model": {"provider": provider_id, "model": model},
            # R0.1 (D11): the configuration this job ran with, against the one the doc was created with.
            "runConfig": rc3_env_config.run_record(storyboard_doc.get("envConfig")),
        })
        fact_gate_rooms: dict[str, dict[str, Any]] = {}
        if settings.rc4_fact_gate_enabled:
            fact_gate_rooms = await rc4_fact_gate_service.approved_places(project_id)  # Slice 2: Step 3 places
            # The approved place records' own names for staging's zones, in everything 05 reads (never stored).
            direction_doc = rc4_place_names.named(direction_doc, fact_gate_rooms)
        # W-1 (2026-11-19): each place's fixed elements and the rule that 05 names them and never places them.
        room_sets = (
            await rc3_places_service.room_sets_for(runs, project_id, direction_doc)
            if settings.rc3_room_rules_enabled else {}
        )

        payload = rc3_storyboard.storyboard_payload(run, direction_doc, profile, room_sets)
        template = storyboard_template(bool(room_sets))
        # E-04 (S3-206): with rc3_step3_planning_enabled, 05 is sent each scene's approved people's looks from the
        # Step 3 package, with its block, and the storyboard records what was sent; E-04c: and whether its direction
        # was planned from the same approved records (directionPackage, never a refusal). Off: nothing is read or
        # written; with nothing to send, the request is unchanged.
        if settings.rc3_step3_planning_enabled:
            looks, step3_record = await _step3_looks(job, runs, project_id, run_id, run, direction_id, direction_doc)
            if looks is not None:
                payload = {**payload, rc3_step3_planning.STORYBOARD_FIELD: looks,
                           "assets": rc3_step3_planning.assets_with_looks(payload["assets"], looks)}
                template = planning_prompts.storyboard(template)
            await update_storyboard({"step3Planning": step3_record})
            if looks is not None and settings.rc4_cast_context_enabled:
                # CC-4 (review H-2): exactly whom 05 was sent looks for, scene by scene, with their approved versions
                # and a digest of the block itself, before 05 is called.
                sent_pairs = [(x["scene"], x["id"]) for x in (step3_record.get("storyboard") or {}).get("sent") or []]
                sent_scenes: dict[str, list[str]] = {}
                for scene_id, script_id in sent_pairs:
                    sent_scenes.setdefault(scene_id, []).append(script_id)
                await update_storyboard({"castContext": await rc4_cast_context_service.for_sent(
                    runs, project_id, run_id, "storyboard", [i for _s, i in sent_pairs], looks, sent_scenes)})
        # CD-109: the Step 4 gate's facts and its findings before 05 (None: the gate is off or did not run); fix pass
        # M1: the scenes the reader skipped, for the record's unchecked shots.
        gate_facts: list[dict[str, Any]] | None = None
        gate_before: list[dict[str, Any]] = []
        gate_skipped: list[dict[str, Any]] = []
        fixes: dict[str, Any] | None = None  # S2-A: the fixes' record while they apply (None: off)
        # CD-106 F-6 (rc3_handoff_carry_enabled, with the scene graph): each shot's facts from the walked scene graph
        # (who is where at the first frame, the doors, what is held, what happens after it), with their block, last. A
        # pure stamped read before anything is paid; it fails closed with the stamped readers off. Off, or with no
        # current stamped graph, nothing is read and the request is unchanged.
        if settings.rc3_handoff_carry_enabled and settings.rc3_scene_graph_enabled:
            # Fix pass R-1: a scene the engine could not walk is left out (and recorded), never a failed job; R-5: each
            # shot's door by its place set's own name.
            skipped: list[dict[str, Any]] = []
            # S2-A A2/A3 (rc3_step5_request_fixes_enabled, with CD-109 on): blocking wording and carried descriptions
            # without their momentary state; what was dropped is recorded with the facts.
            with rc3_step5_request_fixes.applied(rc3_step5_request_fixes.enabled(settings),
                                                 hands_off=rc3_door_hands_off.enabled(settings)) as fixes:
                rc3_step5_request_fixes.prime(direction_doc)  # fix pass H-1: what each scene carries
                facts = rc3_handoff_carry.shot_facts(
                    direction_doc, [s.get("shot_id") for s in direction_doc["direction"].get("shots") or []],
                    keyframe_fixes=settings.rc3_keyframe_fixes_enabled, room_sets=room_sets, skipped=skipped)
            await update_storyboard({"shotFacts": {"shots": [f["shot_id"] for f in facts], "skipped": skipped,
                                                   **({"transient": rc3_step5_request_fixes.dropped(fixes)}
                                                      if fixes is not None else {})}})
            if settings.rc3_place_plan_enabled:
                facts = rc3_handoff_carry.without_nobody(facts)
            if facts:
                payload = {**payload, "shot_facts": facts}
                template = facts_prompts.storyboard(template)
            # CD-109 (rc3_step45_consistency_enabled): Direction against STAGING and its facts, before 05 is paid
            # for. An error stops the job here: the storyboard is left in review with the findings and no 05 call.
            # Fix pass M1: with no facts at all the record is still written, every shot unchecked.
            if settings.rc3_step45_consistency_enabled:
                gate_facts = copy.deepcopy(facts)
                gate_skipped = copy.deepcopy(skipped)
                gate_before = rc3_step45_consistency.before_storyboard(direction_doc, gate_facts)
                try:  # G8: how each scene opens, words against the staged start. Warnings only
                    gate_before += rc3_scene_entry.check(
                        direction_doc, gate_facts, rc3_script.entity_names(run.get("storyPack") or {}))
                except Exception:  # noqa: BLE001 - advice only; never costs the storyboard
                    logger.warning(f"[RC3-STORYBOARD] {job_id}: the scenes' openings were not checked", exc_info=True)
                before_errors = rc3_step45_consistency.error_codes(gate_before)
                if before_errors:
                    await update_storyboard({
                        "status": "review",
                        "issues": [],
                        "checkErrors": before_errors,
                        "consistency": rc3_step45_consistency.report(
                            gate_before, [],
                            rc3_step45_consistency.unchecked(direction_doc, gate_facts, gate_skipped)),
                    })
                    await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
                    return {
                        "job_id": job_id,
                        "status": "completed",
                        "storyboard_status": "review",
                        "check_errors": before_errors,
                        "frames_queued": [],
                        "frames_carried": [],
                        "frames_not_queued": [],
                    }
                # CD-110: 05 is told STAGING's camera size and angle per shot, so its prose can agree with the
                # FRAMING block (the gate above checked the facts without it; the gate after 05 compares the prose).
                if facts:
                    payload = {**payload, "shot_facts": rc3_step45_consistency.framing(direction_doc, facts)}
                    template = facts_prompts.storyboard_framing(template)
        if fixes is not None and facts:
            # S2-A fix pass M-4: the facts' blocked_by and the block's wording, said in the template
            template = facts_prompts.door_block(template)
            if rc3_door_hands_off.in_facts(payload.get("shot_facts")):
                template = facts_prompts.hands_off(template)  # hands off the door: what blocked_with means
        # The place plan: each shot's facts say where its camera stands and what it sees, so the text and the drawing agree.
        if settings.rc3_place_plan_enabled and settings.rc3_world_model_enabled and payload.get("shot_facts"):
            placed = await rc3_world_model_service.camera_facts(
                runs, project_id, direction_doc, run.get("script"), payload["shot_facts"],
                (storyboard_doc.get("imageSettings") or {}).get("aspectRatio") or rc3_storyboard.DEFAULT_ASPECT)
            if any("camera_place" in entry for entry in placed):
                payload = {**payload, "shot_facts": placed}
                template = place_plan_blocks.storyboard(template)
        # G5 (rc4_shot_intent_enabled): the moments Direction says must land, shot by shot, with their block, last. No
        # reading on the direction: nothing is sent.
        if settings.rc4_shot_intent_enabled and (intent := rc3_key_shots.shot_intent(direction_doc)):
            payload = {**payload, rc3_key_shots.FIELD: intent}
            template = rc4_shot_intent.storyboard(template)
        # Fact authority, Slice 1 (rc4_fact_gate_enabled): each shot's places, people and objects against the owner's
        # approvals, and Direction's words against them, before 05 is paid for. A hold stops the job here as CD-109's
        # errors do: the storyboard is left in review with ``factGate`` (its tasks, by the step that owns each fact) and
        # no 05 call. Off: nothing is read or written.
        fact_gate_package: tuple[Any, Any] | None = None
        fact_gate_sources: dict[str, Any] | None = None
        if settings.rc4_fact_gate_enabled:
            fact_gate_package = await rc4_fact_gate_service.package(runs, project_id, run_id)
            fact_gate_sources = await live_asset_sources(runs, project_id, direction_doc)
            fact_gate = rc4_fact_gate_service.storyboard_shots(
                direction_doc, built=fact_gate_package[0], refused=fact_gate_package[1], sources=fact_gate_sources,
                frames=None, keyframe_fixes=settings.rc3_keyframe_fixes_enabled, rooms=fact_gate_rooms,
                aspect_ratio=(storyboard_doc.get("imageSettings") or {}).get("aspectRatio") or rc3_storyboard.DEFAULT_ASPECT)
            # Partial readiness (``continueWithHeld``, the person's own choice on the submit): 05 runs when at least one
            # shot passes; the held shots stay held, each with its reasons. Without it, any hold stops here.
            go_on = bool(storyboard_doc.get("continueWithHeld")) and not rc4_fact_gate.all_held(fact_gate)
            if fact_gate["status"] == rc4_fact_gate.HELD:
                # Slice 3 (review R1): a Direction approved before its own check existed shows on its Step 4 page what
                # only Step 4 can decide (the camera side), with the choice; choosing makes it need approval again.
                await store_step4_holds(runs, project_id, run_id, direction_id, direction_doc, fact_gate)
            if fact_gate["status"] == rc4_fact_gate.HELD and not go_on:
                return await stop_held(fact_gate)
        # G1a (rc4_cast_gate_enabled, with the whole gate off): the same for the people alone, before 05 is paid for.
        shot_ids = [s["shot_id"] for s in direction_doc["direction"].get("shots") or [] if s.get("shot_id")]
        if rc4_cast_gate_service.enabled():
            fact_gate_sources = await live_asset_sources(runs, project_id, direction_doc)
            people = rc4_cast_gate.episode(await rc4_cast_gate_service.shots(
                runs, project_id, run_id, direction_doc, fact_gate_sources, None, shot_ids))
            go_on = bool(storyboard_doc.get("continueWithHeld")) and not rc4_fact_gate.all_held(people)
            if people["status"] == rc4_fact_gate.HELD and not go_on:
                return await stop_held(people)
        try:
            reply = await call_stage(
                recorder,
                provider=get_llm_provider(provider_id),
                provider_id=provider_id,
                model=model,
                api_key=api_key,
                template=template,
                stage="rc3_storyboard",
                schema_name="storyboard",
                file_name="05_storyboard.json",
                payload=payload,
            )
        except RunStoppedError as stop:
            await job_queue_service.fail_job(job_id, "provider_error", str(stop), retryable=False)
            return {"job_id": job_id, "status": "failed", "error": str(stop)}

        if await script_changed_since(runs, project_id, run_id, direction_doc):
            return await fail("invalid_request", SCRIPT_CHANGED_MESSAGE)
        if await direction_changed_since(
            runs, project_id, run_id, direction_id, storyboard_doc.get("directionDigest")
        ):
            return await fail("invalid_request", DIRECTION_CHANGED_MESSAGE)

        issues = reply["issues"]
        if reply["payload"] is None:
            await update_storyboard({
                "status": reply["status"], "issues": issues,
                **({"consistency": rc3_step45_consistency.report(
                    gate_before, [], rc3_step45_consistency.unchecked(direction_doc, gate_facts, gate_skipped, {}))}
                   if gate_facts is not None else {}),
            })
            await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
            return {"job_id": job_id, "status": "completed", "storyboard_status": reply["status"]}

        storyboard = reply["payload"]
        retold: dict[str, Any] = {}
        if rc4_shot_agreement.enabled(settings):
            # The frames carry the approved words themselves, which is what the keyframe is asked for; 05's stay beside them.
            storyboard, retold = rc4_frame_words.as_approved(storyboard, direction_doc)
        # R0.3: the frame check, then each frame's background binding (an error only with the binding check on).
        check_errors, check_details = rc3_storyboard.full_check(
            storyboard,
            direction_doc,
            run.get("script"),
            int(profile.get("reference_limit") or 0),
            storyboard_doc.get("bindingExceptions"),
            settings.rc3_background_binding_check_enabled,
        )
        # CD-109: 05's prose against STAGING and its facts; an error joins checkErrors, so no keyframe can be started.
        consistency: dict[str, Any] | None = None
        if gate_facts is not None:
            camera_unchecked: list[dict[str, str]] = []
            gate_after = rc3_step45_consistency.after_storyboard(storyboard, direction_doc, gate_facts,
                                                                 camera_unchecked)
            check_errors = [*check_errors, *(c for c in rc3_step45_consistency.error_codes(gate_after)
                                             if c not in check_errors)]
            consistency = rc3_step45_consistency.report(
                gate_before, gate_after,
                rc3_step45_consistency.unchecked(direction_doc, gate_facts, gate_skipped, storyboard,
                                                 camera_unchecked))
        # Fact authority, Slice 1: 05's own words against the approved facts (an outfit or a door 05 changed), and the
        # versions each shot was written from, for the keyframe's stale check. A held shot never discards the text that
        # was paid for: its hold stays on the shot (``factGate``), and its keyframe cannot be started. Only when every
        # shot is held do the holds join checkErrors, since nothing in the storyboard can be used.
        fact_gate_after: dict[str, Any] | None = None
        if fact_gate_package is not None:
            fact_gate_after = rc4_fact_gate_service.storyboard_shots(
                direction_doc, built=fact_gate_package[0], refused=fact_gate_package[1], sources=fact_gate_sources,
                frames=list(storyboard.get("frames") or []), keyframe_fixes=settings.rc3_keyframe_fixes_enabled,
                rooms=fact_gate_rooms,
                aspect_ratio=(storyboard_doc.get("imageSettings") or {}).get("aspectRatio") or rc3_storyboard.DEFAULT_ASPECT)
            if rc4_fact_gate.all_held(fact_gate_after):
                check_errors = [*check_errors, *(c for c in rc4_fact_gate.error_codes(fact_gate_after)
                                                 if c not in check_errors)]
        if rc4_cast_gate_service.enabled():
            frames_now = {f.get("shot_id"): f for f in storyboard.get("frames") or [] if isinstance(f, dict)}
            fact_gate_after = rc4_cast_gate.episode(await rc4_cast_gate_service.shots(
                runs, project_id, run_id, direction_doc, fact_gate_sources or {}, frames_now, shot_ids))
        await update_storyboard(
            {
                "status": reply["status"],
                "storyboard": storyboard,
                "issues": issues,
                "checkErrors": check_errors,
                "checkDetails": check_details,
                "storyboardDigest": rc3_storyboard.storyboard_digest(storyboard),
                **({rc4_frame_words.MARK: rc4_frame_words.DIRECTION, "retold": retold} if retold else {}),
                # #1027 S4: the direction text each frame read; a later shot edit shows as a note. Only with #1027 on.
                **(
                    {"shotDirections": rc3_storyboard.shot_directions(direction_doc["direction"])}
                    if settings.rc3_per_shot_currency_enabled
                    else {}
                ),
                **({"consistency": consistency} if consistency is not None else {}),
                **({"factGate": fact_gate_after} if fact_gate_after is not None else {}),
                # Stage 2F: the Staging these words were written from. Recorded; the pictures are compared shot by shot.
                **({rc4_staging_versions.APPROVED: staged["digest"]}
                   if (staged := rc4_staging_versions.staged(direction_doc)) is not None else {}),
            }
        )

        carried: list[str] = []
        if reply["status"] == "ready" and not check_errors:
            # #1027 S14: an approved frame whose inputs are byte-identical is copied, not redrawn. Not with
            # sequential keyframes (RC4 batch 3): a later shot is queued only when the one before it is drawn,
            # so a carried shot would leave its successors waiting.
            if settings.rc3_per_shot_currency_enabled and not settings.rc3_sequential_keyframes_enabled:
                try:
                    carried = await carry_frames(
                        runs,
                        project_id,
                        run_id,
                        direction_id,
                        job_id,
                        {
                            **storyboard_doc,
                            "storyboard": storyboard,
                            "storyboardDigest": rc3_storyboard.storyboard_digest(storyboard),
                        },
                        await live_asset_sources(runs, project_id, direction_doc),
                        scene_texts=_scene_texts(run, direction_doc),
                        skip=set((fact_gate_after or {}).get("held") or []),  # a held shot takes no earlier picture
                        **({"staged": staged} if (staged := rc4_staging_versions.staged(direction_doc)) is not None else {}),
                    )
                except Exception:
                    logger.warning(f"[RC3-STORYBOARD] {job_id} carry-over failed", exc_info=True)

        # Shot record v2 (rc4_shot_record_v2_enabled): the storyboard's record, in the background. Off: nothing.
        rc4_shot_record_v2_service.refresh_later(runs, project_id, run_id, direction_id, reason="storyboard",
                                                 storyboard_id=job_id)
        await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
        return {
            "job_id": job_id,
            "status": "completed",
            "storyboard_status": reply["status"],
            "check_errors": check_errors,
            "frames_queued": [],
            "frames_carried": carried,
            "frames_not_queued": [],
        }

    try:
        return await steps()
    except Exception as exc:
        logger.exception(f"[RC3-STORYBOARD] Job {job_id} crashed: {exc}")
        return await fail("internal_error", f"{type(exc).__name__}: {exc}")
