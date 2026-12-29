"""RC3 frame handler (#982): draw one shot's first frame.

Orchestration only; the pure logic is `app/core/rc3_storyboard.py`. One job reads the shot's
05 text from the storyboard doc and the sheet images from the direction's `assetSources`
snapshot, draws one image with A's Gemini image provider, uploads it to
`rc3/{projectId}/{runId}/storyboard/{storyboardId}/frames/{shotId}/{jobId}.png`, and writes
the frame doc `.../storyboards/{storyboardId}/frames/{shotId}`. A redraw pushes the previous
image onto `history` and writes a new `imageKey`; `approval` is never written here.

The Gemini image cost is booked on the credits ledger (#1014) the moment the image call returns,
so a draw that fails later (validation, upload, stale edit) is still counted. It is also recorded
on the frame doc. Booking is fail-open and record-only.
"""

import asyncio
import copy
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any

from app.config import get_settings
from app.core import (
    provider_text,
    rc3_approved_room_text,
    rc3_background_binding,
    rc3_camera_side,
    rc3_door_hands_off,
    rc3_env_config,
    rc3_env_trace,
    rc3_frame_prompt,
    rc3_handoff_carry,
    rc3_identity,
    rc3_input_images,
    rc3_language,
    rc3_place_names,
    rc3_places,
    rc3_reference_budget,
    rc3_scene_graph,
    rc3_script,
    rc3_sheet_cards,
    rc3_shot_spec,
    rc3_step4_words,
    rc3_staging_status,
    rc3_state_refs,
    rc3_step5_request_fixes,
    rc3_storyboard,
    rc3_visual_qa,
    rc3_step3_approvers,
    rc3_world_model,
    rc4_approved_acting,
    rc4_background,
    rc4_clip_story,
    rc4_close_look,
    rc4_fact_gate,
    rc4_frame_words,
    rc4_place_names,
    rc4_identity_drift,
    rc4_object_look,
    rc4_render_contract,
    rc4_approved_picture,
    rc4_shot_agreement,
    rc4_shot_contract,
    rc4_staging_versions,
    rc4_unseen_face,
    rc4_visual_facts,
    story_abilities,
)
from app.core.image_size_qa import repair_image_to_aspect_ratio
from app.core.state_machine import JobStateMachine
from app.core.validators import validate_image_output
from app.models.job import JobStatus, Rc3FrameJobSubmitRequest
from app.models.reference_roles import MAX_COMPOSED_LABEL_CHARS
from app.observability import bind_job_context
from app.prompts.rc3_shot_rules import KEEP_THE_PLACE, NO_LETTERING
from app.providers.image import gemini_image_provider
from app.providers.image.openai import draw_provider, draw_provider_id, drawing_provider
from app.providers.image.base import ImageGenerateRequest
from app.providers.image.gemini import IMAGE_MODEL_USED
from app.providers.image.gemini import sent_text as gemini_sent_text
from app.providers.image.gemini import text_templates as gemini_text_templates
from app.runtime import progress
from app.runtime.errors import STATE_UNAVAILABLE
from app.core import rc3_request_record as rc3_request_record_core
from app.core import rc4_approved_look as rc4_approved_look_core
from app.core import rc4_record_names
from app.workers.handlers import rc4_close_look as rc4_close_look_handler
from app.services import rc3_approved_rooms, rc3_camera_shadow, rc3_identity_assets, rc3_neighbours, rc3_request_record
from app.services import rc4_age_variants as rc4_age_variants_service
from app.services import rc4_approved_look, rc4_identity_records, rc4_render_pins
from app.services import rc4_render_contract as rc4_render_contract_service
from app.services import rc4_record_names as rc4_record_names_service
from app.services import rc4_cast_gate as rc4_cast_gate_service
from app.services import rc4_fact_gate as rc4_fact_gate_service
from app.services import rc4_cast_context as rc4_cast_context_service
from app.services import rc4_step3_staleness
from app.services import picture_price
from app.services import rc3_place_plan as rc3_place_plan_service
from app.services import rc3_world_model as rc3_world_model_service
from app.services import rc3_places as rc3_places_service
from app.services import rc3_sheet_cards as rc3_sheet_cards_service
from app.services.firestore import (
    JobQueueService,
    Rc3StoryboardRefused,
    get_job_queue_service,
    get_rc3_run_service,
    live_asset_sources,
)
from app.services.s3 import download_image, upload_image
from app.workers import completion_guard
from app.workers.handlers import rc3_visual_qa_check, rc4_visual_facts_check
from app.workers.handlers.rc3_calls import (
    DIRECTION_CHANGED_MESSAGE,
    SCRIPT_CHANGED_MESSAGE,
    ability_parts,
    SHOT_INPUTS_CHANGED_MESSAGE,
    book_rc3_cost,
    book_rc3_image_failures,
    image_call,
    image_ledger,
    ledger_scope,
    direction_changed_since,
    frame_inputs_changed,
    per_shot_storyboard,
    script_changed_since,
    state_sources,
    zone_view_sources,
    shot_scene_text,
    upload_scene_cards,
)

logger = logging.getLogger(__name__)
settings = get_settings()

# RC4 SA-P4 P4-C-2 (owner decision QPC2-6): a stamped scene state the frame could not read. The reader's own
# detail follows the colon.
STATE_UNAVAILABLE_MESSAGE = "The verified scene state of this shot could not be read, so nothing was drawn"


async def process_rc3_frame(job_id: str) -> dict:
    """Draw one RC3 shot's first frame and write the frame doc."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[RC3-FRAME] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    runs = get_rc3_run_service()
    project_id = job.project_id
    run_id = job.rc3_run_id or ""
    direction_id = job.rc3_direction_id or ""
    storyboard_id = job.rc3_storyboard_id or ""
    shot_id = job.rc3_shot_id or ""
    ids = (project_id, run_id, direction_id, storyboard_id, shot_id)

    async def write_frame(fields: dict[str, Any]) -> None:
        await runs.upsert_frame(*ids, fields)

    async def fail(code: str, message: str, error_code: str | None = None) -> dict:
        # Phase B review M-4: with CC-3 on, a failure says whether it is CC-3's refusal (``errorCode``, the page's words),
        # and any other failure clears an earlier one. Off: the write is as before.
        coded = {"errorCode": error_code} if (rc4_step3_staleness.enabled() or rc4_staging_versions.on()
                                               or rc4_approved_picture.enabled(settings)) else {}
        await write_frame({"status": "failed", "error": message, **coded})
        await job_queue_service.fail_job(job_id, code, message, retryable=False)
        return {"job_id": job_id, "status": "failed", "error": message}

    async def retry_or_fail(code: str, message: str, exc: BaseException) -> dict:
        """Audit P0.2: a transient error (a disconnect, a 504, S3 unreachable) is stored as a retry
        the reaper runs; anything else, or the last retry, fails as before."""
        if settings.rc3_durable_runtime_enabled:
            from app.runtime import errors as runtime_errors
            from app.runtime import lease as runtime_lease

            if runtime_errors.retryable(exc) and await runtime_lease.schedule_retry(
                job_id, int(getattr(job, "retry_count", 0) or 0) + 1, message
            ):
                await write_frame({"status": "queued", "error": None, "retrying": message[:300]})
                return {"job_id": job_id, "status": "retrying"}
        return await fail(code, message)

    # Any exception the steps below do not handle themselves must still end the job and its
    # doc as failed. The task wrapper only logs, so without this a crash left the job
    # GENERATING and the doc in progress, and the stage loaded forever.
    async def steps() -> dict:
        direction_doc = await runs.get_direction(project_id, run_id, direction_id)
        storyboard_doc = await runs.get_storyboard(project_id, run_id, direction_id, storyboard_id)
        if not direction_doc or not storyboard_doc or not storyboard_doc.get("storyboard"):
            return await fail("invalid_request", "RC3 direction or storyboard document not found")
        frame = next(
            (f for f in storyboard_doc["storyboard"].get("frames") or [] if f.get("shot_id") == shot_id),
            None,
        )
        if frame is None:
            return await fail("invalid_request", f"Shot {shot_id} is not in this storyboard")
        unseen_faces: dict[str, dict[str, str]] = {}
        faces_named: set[str] = set()
        # Stage 5: the positions approved in Step 4 decide this picture, read before anybody's edit of the storyboard's words
        from_approved = rc4_approved_picture.enabled(settings)
        why_as_before = (rc4_approved_picture.why_not(direction_doc, shot_id)
                         if from_approved and rc4_approved_picture.of_shot(direction_doc, shot_id) is None else None)
        if rc4_shot_agreement.enabled(settings):
            # One truth per shot: the words on the storyboard page, and staging where it differs from them. The run is read
            # without a fallback, as below: without its names nothing could be followed, and a wrong picture is paid for.
            shot_names = rc3_script.entity_names((await runs.get_run(project_id, run_id) or {}).get("storyPack") or {})
            direction_doc = rc4_shot_agreement.loaded(direction_doc, storyboard_doc, shot_names, approved=from_approved)
            unseen_faces = rc4_unseen_face.hidden(direction_doc, shot_id, shot_names)
            faces_named = rc4_unseen_face.face_named(rc3_step4_words.shot_of(direction_doc, shot_id),
                                                     rc4_shot_agreement.people_of(direction_doc, shot_id, shot_names))
        if settings.rc3_place_plan_enabled:
            # The camera stands where the approved Direction's own words put it (put on the loaded document, never stored).
            direction_doc = rc3_camera_side.with_stands(direction_doc)
            # Everybody and everything the approved Direction puts in the shot, whatever the storyboard's text left out.
            frame = rc3_step4_words.as_directed(direction_doc, frame)
        api_key = settings.gemini_api_key or ""
        if not api_key:
            return await fail("invalid_request", "No Gemini API key configured")
        # Phase B review M-4 (CC-3, rc4_step3_staleness_enabled): a frame queued before an approved Step 3 record changed
        # is refused here, before anything is paid for, against the job's own build. Off: nothing is read.
        stale = await rc4_step3_staleness.worker_refusal(runs, project_id, run_id, direction_id, direction_doc)
        if stale is not None:
            outcome["refused"] = rc4_step3_staleness.STEP3_CHANGED  # M-4 review M-a: the chain stops here, its waiting frames failed with it
            return await fail("invalid_request", stale, rc4_step3_staleness.STEP3_CHANGED)
        # Stage 2F (rc4_staging_versions_enabled): the positions changed since the Direction was approved; nothing is paid for.
        if not rc4_staging_versions.approval_stands(direction_doc):
            outcome["refused"] = rc4_staging_versions.NOT_APPROVED  # as above: every waiting frame would be refused for the same reason
            return await fail("invalid_request", rc4_staging_versions.NOT_APPROVED_MESSAGE, rc4_staging_versions.NOT_APPROVED)
        staged = rc4_staging_versions.staged(direction_doc)
        if rc4_step3_staleness.enabled() or staged is not None or from_approved:
            await write_frame({"errorCode": None})  # M-4 review L-a: an earlier refusal's code never outlives this job
        rc3_step5_request_fixes.prime(direction_doc)  # S2-A fix pass H-1: what each scene carries (off: nothing)
        comes_later: dict[str, list[dict[str, str]]] = {"people": [], "items": []}
        said_names: dict[str, str] = {}
        picture = rc4_approved_picture.of(direction_doc, shot_id)
        whole_doc = direction_doc  # every person of the shot, for the approvals: the clip is checked with them too
        if settings.rc4_story_in_clips_enabled:
            # Step 6 story audit: the clip opens on this picture, so who or what only comes in during the shot (by the
            # approved words) is not in it. On the loaded document, never stored; recorded, so the clip can tell.
            # The run is read here without a fallback: without its names nobody is found, and a wrong picture is paid for.
            said_names = rc3_script.entity_names((await runs.get_run(project_id, run_id) or {}).get("storyPack") or {})
            comes_later = rc4_clip_story.later(direction_doc, shot_id, said_names,
                                               rc3_scene_graph.names_for_shot(direction_doc, shot_id))
            if picture is None:
                direction_doc = rc4_clip_story.opening_doc(direction_doc, shot_id, comes_later)
                rc3_step5_request_fixes.prime(direction_doc)
        if from_approved:
            direction_doc = rc4_approved_picture.opened(direction_doc)  # its neighbours too: they are planned as they were drawn
            rc3_step5_request_fixes.prime(direction_doc)
        if picture is not None:
            called = rc3_scene_graph.names_for_shot(direction_doc, shot_id)
            comes_later = {**comes_later, "people": [{"id": p, "name": called.get(p) or said_names.get(p) or p} for p in picture["later"]]}
            if waits := comes_later.pop(rc4_clip_story.WAITS, None):
                if waits := [p for p in waits if p["id"] in picture["people"]]:
                    comes_later[rc4_clip_story.WAITS] = waits
        # what somebody takes in hand only during the shot: no eyes on it yet, and no acting that has it
        taken = rc4_clip_story.taken_later(direction_doc, shot_id, picture, said_names) if picture is not None else []
        approved_check: dict[str, Any] = rc4_approved_picture.kept(rc4_approved_picture.NOT_USED, why=why_as_before) if why_as_before else {}

        async def _as_approved(plan: dict[str, Any] | None, record: dict[str, Any], spec: dict[str, Any] | None) -> tuple[str, str] | None:
            """What holds this picture, and its code: its plan or its list of people is not what was approved (recorded either way)."""
            if rc4_approved_picture.faulty(plan):
                return rc4_approved_picture.FAULT_MESSAGE, rc4_approved_picture.FAULT
            shown = rc3_world_model_service.as_said(record, direction_doc, shot_id)
            found = rc4_approved_picture.differs(picture, plan, shown, rc3_world_model.shot_inputs(direction_doc, shot_id, None), spec)
            names = rc4_approved_picture.called(direction_doc, shot_id, shown)
            held = rc4_approved_picture.held(found)
            approved_check.update(rc4_approved_picture.kept(rc4_approved_picture.HELD if held else rc4_approved_picture.AS_APPROVED,
                                                            found=rc4_approved_picture.named(found, names)))
            if held:
                await write_frame({"approvedPicture": dict(approved_check)})
            refusal = rc4_approved_picture.message(found, names)
            return (refusal, rc4_approved_picture.HOLD) if refusal else None

        await progress.mark(job, "references", write_frame)
        image_settings = storyboard_doc.get("imageSettings") or {}
        aspect_ratio = image_settings.get("aspectRatio") or rc3_storyboard.DEFAULT_ASPECT
        style_prompt = image_settings.get("stylePrompt") or ""
        # #1027 S9: the sheets as they are now, so a redraw reaches this frame without a new direction.
        sources = await live_asset_sources(runs, project_id, direction_doc)
        # CC-8 slice 2 (review M-1): who staging does not place in this shot, known before the fact gate reads the frame's
        # people, so the gate neither holds the shot for nor freezes the picture of a sheet that will not be sent. Pure
        # (the spec and its strict check read nothing); with the switch or the shot spec off, nobody.
        outside: set[str] = set()
        if settings.rc4_cast_integrity_enabled and settings.rc3_shot_spec_enabled:
            outside = set(rc3_shot_spec.validate(rc3_shot_spec.build(direction_doc, shot_id),
                                                 list(frame.get("asset_ids") or []), sources,
                                                 strict=True).get("outsideScene") or [])
        # Fact authority (rc4_fact_gate_enabled): every place, person and object the shot shows must be approved by the
        # owner and agree with the text, and every picture that may be sent must be an approved one, before anything
        # below is paid for; a hold fails the frame, its tasks recorded as ``factGate``. Off: nothing is read or written.
        fact_gate_on = settings.rc4_fact_gate_enabled
        fact_gate: dict[str, Any] | None = None
        fact_gate_approved: dict[str, str] = {}
        fact_gate_notes: list[dict[str, Any]] = []
        fact_gate_sheets: list[dict[str, Any]] = []
        fact_gate_pins: dict[str, Any] | None = None  # CC-1 (rc4_picture_pins_enabled): the people's picture pins
        built: dict[str, Any] | None = None
        refused: Any = None
        fact_gate_rooms: dict[str, dict[str, Any]] = {}
        world_early: dict[str, Any] | None = None
        world_record: dict[str, Any] | None = None
        if rc4_cast_gate_service.enabled():
            # G1a: with the whole gate off, the people of the shot must still be approved and drawn as approved.
            people = (await rc4_cast_gate_service.shots(runs, project_id, run_id, whole_doc, sources,
                                                        {shot_id: frame}, [shot_id]))[shot_id]
            held = people["status"] == rc4_fact_gate.HELD
            made_from = await rc4_cast_gate_service.prompt_sources(runs, project_id, run_id, whole_doc, storyboard_doc,
                                                                  {shot_id: frame})
            await write_frame({"factGate": people if held else None,
                               **({"promptSources": made_from[shot_id]} if shot_id in made_from else {})})
            if held:
                return await fail("invalid_request", rc4_fact_gate.hold_message(people))
        if fact_gate_on:
            built, refused = await rc4_fact_gate_service.package(runs, project_id, run_id)
            fact_gate_rooms = await rc4_fact_gate_service.approved_places(project_id)  # Slice 2: Step 3 places
            # The approved place records' own names for staging's zones, in everything below (never stored).
            direction_doc, whole_doc = (rc4_place_names.named(d, fact_gate_rooms) for d in (direction_doc, whole_doc))
            fact_gate = rc4_fact_gate_service.shot(
                whole_doc, shot_id, built=built, refused=refused, sources=sources, frame=frame,
                keyframe_fixes=settings.rc3_keyframe_fixes_enabled,
                earlier=((storyboard_doc.get("factGate") or {}).get("shots") or {}).get(shot_id), rooms=fact_gate_rooms,
                contract=settings.rc4_shot_contract_enabled)  # the shot contract (rc4_shot_contract), with its switch
        live_sources = sources
        # #1027 S13: the frame as #1027 builds it from the live sheets, before the RC4 parts change it; the
        # per-shot input check rebuilds the same shape.
        inputs_request = rc3_storyboard.frame_request(frame, sources)
        # W4: an approved state sheet for this shot's lasting state replaces the identity sheet.
        sources, lasting_states = await state_sources(
            runs, project_id, direction_doc, shot_id, settings.rc3_state_refs_enabled, base=sources
        )
        # R0.4: which picture each background ends up with, and what it replaced (recorded in ``envTrace``).
        integrity = settings.rc3_reference_integrity_enabled
        trail = rc3_env_trace.PictureTrail(direction_doc.get("assetSources") or {})
        trail.step(rc3_env_trace.STATE_SHEET, sources)
        if fact_gate is not None:
            # A place's own picture is its approved record's, never its sheet as redrawn since. Before the steps below,
            # so a picture any of them would put in its place is still checked as itself.
            sources = rc4_fact_gate.with_approved_places(sources, fact_gate_rooms)
            trail.step(rc3_env_trace.APPROVED_PLACE, sources)
        # Decision D7: with reference integrity on, an active state sheet is never replaced by a view or a plate.
        state_locked = rc3_env_trace.state_locked(sources) if integrity else frozenset()
        # Slice 2 (D6): with the fact gate on, a place picture is never chosen by words (zone views) or by wall (plates,
        # with their paid people check): the approved place pack's views are the only place pictures (S2.4).
        sources = await zone_view_sources(
            runs, project_id, direction_doc, shot_id, sources, settings.rc3_zone_views_enabled and not fact_gate_on,
            first_frame=settings.rc3_keyframe_fixes_enabled, skip_stale=integrity, locked=state_locked,
        )
        trail.step(rc3_env_trace.ZONE_VIEW, sources)
        if fact_gate is not None:
            # The pictures that may be sent, after the free swaps above (store reads only) and before the first paid
            # call: the sheets as swapped and an ability's effect (always held until effects have their own approval).
            # Plates and zone views are not used with the gate (the place step is off); a place's pictures are the
            # approved views its camera needs, chosen below.
            extra: list[dict[str, Any]] = []
            if fact_gate["status"] != rc4_fact_gate.HELD:
                extra += rc4_fact_gate_service.effect_candidates(*await ability_parts(
                    runs, project_id, direction_doc, shot_id, settings.rc3_abilities_enabled))
            needed = [*(a for a in frame.get("asset_ids") or [] if a not in outside),
                      *((fact_gate.get("versions") or {}).get("pictures") or {})]
            picture_candidates = rc4_fact_gate_service.candidates(needed, sources, live_sources, extra)
            fact_gate_sheets = await rc4_fact_gate_service.state_sheets_for(
                runs, project_id, picture_candidates, always=True)  # also for the continuity pictures below
            if settings.rc4_picture_pins_enabled:
                fact_gate_pins = await rc4_fact_gate_service.pins_for(project_id, built, picture_candidates)
            fact_gate, fact_gate_approved = rc4_fact_gate_service.pictures(
                whole_doc, fact_gate, picture_candidates, built=built, sources=live_sources,
                state_sheets=fact_gate_sheets, rooms=fact_gate_rooms,
                **({"pins": fact_gate_pins} if fact_gate_pins is not None else {}))
            if fact_gate["status"] != rc4_fact_gate.HELD:
                # Slice 2 (D5): the camera solved in the approved layout (the place records of the shot's frame), the
                # approved views that show what it sees, chosen now, before anything is paid (crops are cut in memory
                # from an approved view); a shot the layout cannot place, or a view it lacks, holds.
                # Review H3: the layout is built from the places the gate checked (05's frame and the Direction shot);
                # no single layout to film in holds.
                place_ids = rc4_fact_gate._place_ids(direction_doc, shot_id, frame)
                world_record = rc4_fact_gate_service.place_world(
                    fact_gate_rooms, place_ids, rc4_fact_gate_service.shot_heights(built, direction_doc, shot_id))
                if world_record is None:
                    fact_gate = rc4_fact_gate.with_findings(fact_gate, rc4_fact_gate_service.world_missing(
                        fact_gate_rooms, place_ids, shot_id))
                else:
                    world_early = await rc3_world_model_service.prepare(
                        runs, project_id, direction_doc, shot_id,
                        list(dict.fromkeys([*(frame.get("asset_ids") or []), *place_ids])), [],
                        rc3_handoff_carry.facts_for_shot(direction_doc, shot_id,
                                                         first_frame=settings.rc3_keyframe_fixes_enabled),
                        aspect_ratio, download_image, record=world_record,
                        # 12-17: the layout guide was never sent here; with the render contract it is (and placed
                        # early), contract off the request stays as it was
                        guide=settings.rc3_world_guide_enabled and settings.rc4_render_contract_enabled,
                        guide_early=settings.rc4_render_contract_enabled)
                    fact_gate = rc4_fact_gate.with_findings(fact_gate, rc4_fact_gate_service.world_findings(
                        world_early, fact_gate_rooms, built, shot_id, world_record, aspect_ratio))
                    fact_gate_approved = {**fact_gate_approved, **rc4_fact_gate_service.world_approved(world_early)}
            # Slice 2 (D6): the approved pictures, frozen before anything is paid; every later step (crops, cards, the
            # request, this shot's clip) reads only these, so nothing can change between the check and the call.
            sources = rc4_fact_gate_service.frozen(sources)
            fact_gate = {**fact_gate, "snapshot": {
                **rc4_fact_gate_service.snapshot(picture_candidates, fact_gate_approved),
                **rc4_fact_gate_service.world_snapshot(world_early, world_record)}}
            if world_early is not None:
                fact_gate = {**fact_gate, "world": world_early.get("trace")}
            await write_frame({"factGate": fact_gate})
            if fact_gate["status"] == rc4_fact_gate.HELD:
                return await fail("invalid_request", rc4_fact_gate.hold_message(fact_gate))
        # Slice 4 (rc4_render_contract_enabled): the request is compiled as a render contract from the approved layout
        # the gate planned (``app.core.rc4_render_contract``); off, or with no planned layout, nothing below changes.
        contract_on = bool(settings.rc4_render_contract_enabled and fact_gate is not None and world_early is not None
                           and world_early.get("ok") and world_record is not None)
        # Slice 5 (rc4_visual_facts_enabled): each picture drawn through the contract is checked against it, hard.
        vf_on = contract_on and rc4_visual_facts_check.enabled()
        contract_removed: list[dict[str, Any]] = []
        contract_dropped: list[str] = []
        design_sent: dict[str, dict[str, Any]] = {}

        def _contract_sources(other_shot: str) -> str:
            """S4-5: what a shot's instructions are compiled from now (its 05 frame, its Direction text, its stand)."""
            from app.core import rc3_direction  # noqa: PLC0415

            fr = next((f for f in storyboard_doc["storyboard"].get("frames") or [] if f.get("shot_id") == other_shot),
                      None)
            return rc4_render_contract.sources_digest(
                fr, rc3_direction.shot_text(direction_doc.get("direction") or {}, other_shot),
                (direction_doc.get("viewpoints") or {}).get(other_shot))

        _crops_checked = (settings.rc4_approved_crops_enabled and settings.rc4_picture_pins_enabled
                          and settings.rc3_identity_assets_enabled and fact_gate is not None)

        def _continuity_ok(doc: dict[str, Any], other_shot: str) -> bool:
            """Fact authority (review M2): a continuity frame passed the gate for its picture, from its shot's facts as
            they are now."""
            return (rc4_fact_gate.frame_passed(doc) and _fresh(doc, other_shot)
                    # Slice 4 (S4-5): and compiled from the instructions its shot has now
                    and (not contract_on or rc4_render_contract.current(doc, _contract_sources(other_shot)))
                    # Slice 5 (S5-5): and it passed its hard fact checks (or the owner accepted it)
                    and (not vf_on or rc4_visual_facts.passed(doc)))

        def _continuity_clip_ok(doc: dict[str, Any], other_shot: str) -> bool:
            return rc4_fact_gate.clip_passed(doc) and _fresh(doc, other_shot)

        def _fresh(doc: dict[str, Any], other_shot: str) -> bool:
            return rc4_fact_gate.fresh(doc, rc4_fact_gate_service.base_of(
                direction_doc, other_shot, built=built, refused=refused, sources=live_sources,
                storyboard_doc=storyboard_doc, keyframe_fixes=settings.rc3_keyframe_fixes_enabled, rooms=fact_gate_rooms),
                rc4_fact_gate.state_checker(direction_doc, fact_gate_sheets, rc3_step3_approvers.configured(),
                                            **({"pins": fact_gate_pins, "package": built}
                                               if fact_gate_pins is not None else {})),
                # CC-2 phase review M-1: a continuity picture drawn with other crops than the approved ones is stale.
                **({"crops": fact_gate_pins or {}} if _crops_checked else {}))
        identity_on = settings.rc3_identity_assets_enabled
        drift_on = rc4_identity_drift.enabled(settings)  # CC-10 (shadow; needs the identity crops)
        face_hidden: set[str] = set()
        if identity_on:
            # Audit P1.3 (VIS-14): a source constraint (a face never shown) outranks the sheet.
            face_hidden = rc3_identity.face_hidden_ids(await _identity_records(runs, project_id))
        # C-01 (S3-208 part, PC-12): with its switch on, a face the source hides gets no expression in PERFORMANCE and
        # no expression question; the same face_hidden constraint, read here when the identity parts are off.
        no_expression: set[str] = set()
        if settings.rc4_hidden_face_rules_enabled:
            no_expression = face_hidden if identity_on else rc3_identity.face_hidden_ids(
                await _identity_records(runs, project_id))
        # The approved words hide a face in this picture: as a face the source never shows, for this shot.
        face_hidden, no_expression = face_hidden | set(unseen_faces), no_expression | set(unseen_faces)
        # CD-105: who is on which side of a door, where the camera stands, what lies beyond the door (with the switch
        # and the scene graph on; a stamped scene only). A pure read before anything is paid; it fails closed with the
        # stamped readers off, as STAGING does.
        handoff = settings.rc3_handoff_carry_enabled and settings.rc3_scene_graph_enabled
        # CD-109 (Step 4/5 consistency): the keyframe request fixes A-G, with the hand-off switch only; off, no new
        # argument reaches any reader and the request is byte-identical (tests/test_cd109_off_baseline.py).
        cd109 = handoff and settings.rc3_step45_consistency_enabled
        # S2-A (rc3_step5_request_fixes_enabled, with CD-109 on): A1 here; A2 and A3 in the stamped readers, through the
        # context ``process_rc3_frame`` sets around these steps.
        fixes = cd109 and settings.rc3_step5_request_fixes_enabled
        # One expression per shot: with the place plan on, the picture's and its check's (``rc3_frame_prompt.as_drawn``).
        acting_doc = rc3_frame_prompt.as_drawn(direction_doc) if settings.rc3_place_plan_enabled else direction_doc
        carry = (rc3_handoff_carry.facts_for_shot(
            acting_doc, shot_id, first_frame=settings.rc3_keyframe_fixes_enabled,
            partners=True,  # CD-106 F-4b: a close-up's partners too (R-11)
            # CD-109: the threshold, the doors, the first frame's outfits and (G) its PERFORMANCE block.
            **({"consistency": True, "performance": settings.rc3_performance_enabled, "face_hidden": no_expression}
               if cd109 else {}))
                 if handoff else None)
        # CD-109 A: a close-up's partners at the frame edge (entity ID → name), whose hair and outfit the request keeps.
        edge: dict[str, str] = ({p["entityId"]: p["name"] for p in carry.get("partners") or []
                                 if p.get("entityId") and p.get("name")} if cd109 and carry else {})
        cd109_trace: dict[str, Any] | None = {} if cd109 else None
        if carry and carry.get("partnersError"):
            # N-5: a failed partner read draws the one-person close-up; never silently.
            logger.warning(f"[RC3-FRAME] {job_id}: the close-up partner read failed, drawn without one: "
                           f"{carry['partnersError']}")
        not_held: list[str] = []
        shot_spec: dict[str, Any] | None = None
        spec_check: dict[str, Any] | None = None
        # CD-106 F-7: a held Step 3 item's sheet (with the hand-off facts: a stamped graph's shot only, since a v1 spec
        # holds a pocketed item as held); off, none.
        linked: set[str] = set()
        if settings.rc3_shot_spec_enabled:
            # Audit P1.2: one spec from staging decides who is in frame; the storyboard's references
            # are reconciled with it before anything is paid for.
            shot_spec = rc3_shot_spec.build(direction_doc, shot_id, face_hidden)
            if settings.rc3_place_plan_enabled:  # an object in a hand only where the Direction has it
                not_held = [str(p.get("description") or "") for p in rc3_step4_words.unnamed_items(direction_doc, shot_id, shot_spec)]
                shot_spec = rc3_step4_words.directed_spec(direction_doc, shot_id, shot_spec)
            shot_spec = rc4_clip_story.without_later(rc4_unseen_face.turned_away(shot_spec, unseen_faces, faces_named), comes_later)
            not_held += [i["name"] for i in comes_later["items"]]
            links = rc3_handoff_carry.item_links(shot_spec, sources) if carry else {}
            linked = set(links.values())  # by asset ID (fix pass R-8)
            spec_check = rc3_shot_spec.validate(shot_spec, list(frame.get("asset_ids") or []), sources,
                                                **({"items": links} if links else {}),
                                                **({"partners": list(edge)} if edge else {}),
                                                # CC-8 slice 2: no one staging does not place in this shot.
                                                **({"strict": True} if settings.rc4_cast_integrity_enabled else {}))
            if spec_check["missing"]:
                names = {c["entityId"]: c["name"] for c in (shot_spec or {}).get("visibleCast") or []}
                who = ", ".join(names.get(e, e) for e in spec_check["missing"])
                return await fail(
                    "invalid_request",
                    f"{rc3_shot_spec.VISIBLE_WITHOUT_SHEET}: {who} is in this shot's frame with no drawn "
                    "sheet. Draw the sheet first; nothing was drawn or charged.",
                )
            nowhere = rc4_clip_story.not_there(direction_doc, shot_id, shot_spec, said_names) if settings.rc3_place_plan_enabled else set()
            frame = {**frame, "asset_ids": [a for a in spec_check["assetIds"] if a not in nowhere]}
        if from_approved:
            # Before the first paid call: the approved positions laid out in the place, and the people the request will name. A shot
            # whose place nobody planned cannot be compared: it is drawn, and says so.
            layout = world_record if fact_gate_on else await rc3_world_model_service.record_for(
                runs, project_id, list(frame.get("asset_ids") or []))
            usable = bool(layout and rc3_world_model.planned(layout) and layout.get("status") == "approved" and settings.rc3_world_model_enabled)
            if picture is not None and layout is not None and usable:
                early = world_early if fact_gate_on else rc3_world_model_service.plan_only(direction_doc, shot_id, layout, carry, aspect_ratio)
                if refusal := await _as_approved((early or {}).get("plan") or early, layout, shot_spec):
                    return await fail("invalid_request", *refusal)
            elif picture is not None:
                approved_check = rc4_approved_picture.kept(rc4_approved_picture.NOT_USED, why=rc4_approved_picture.NO_PLAN)
            await write_frame({"approvedPicture": dict(approved_check)})
        # Slice 2 (D6): with the fact gate on, the place step (plates by wall, a paid people check, the vision-read place
        # record as SET) does not run: none of it is an approved fact; the approved place pack replaces it (S2.4).
        place_on = settings.rc3_place_sets_enabled and not fact_gate_on
        place_choice: dict[str, Any] = {}
        place_records: dict[str, dict[str, Any]] = {}
        if place_on:
            # Audit P1.4 (VIS-16): the plate facing the wall the camera faces, and a people check on
            # the background image that is sent (VIS-02).
            sources, place_choice, place_records = await rc3_places_service.place_sources(
                runs, job, project_id, sources, shot_spec or rc3_shot_spec.build(direction_doc, shot_id, face_hidden),
                asset_ids=list(frame.get("asset_ids") or []), integrity=integrity, locked=state_locked,
            )
            trail.step(rc3_env_trace.PLATE, sources, place_choice)
        # R0.2 / R0.3: the shot's staging and its background binding, recorded always; each refused (before anything
        # is paid) only with its guard on.
        run_doc = await _run_doc(runs, project_id, run_id)
        staging_status = rc3_scene_graph.staging_status(direction_doc, shot_id, settings.rc3_scene_graph_enabled)
        binding = rc3_background_binding.frame_binding(
            frame, direction_doc.get("direction"), run_doc.get("script"), direction_doc.get("assets"),
            (storyboard_doc.get("bindingExceptions") or {}).get(shot_id),
        )
        if (settings.rc3_staging_guard_enabled and staging_status["reason"] == rc3_scene_graph.STALE_GRAPH
                and not rc3_staging_status.staging_overridden(direction_doc)):
            return await fail("invalid_request",
                              f"{rc3_staging_status.STAGING_STALE}: {rc3_staging_status.STAGING_STALE_MESSAGE}")
        if settings.rc3_background_binding_check_enabled and binding.get("code") in rc3_background_binding.ERRORS:
            return await fail("invalid_request", f"{rc3_background_binding.FRAME_PREFIX}_{binding['code']}: "
                                                 f"{rc3_background_binding.BINDING_MESSAGE}")
        # #1037 D7.
        text_cards: list[dict[str, Any]] | None = None
        scene_text = await shot_scene_text(runs, project_id, run_id, direction_doc, shot_id)
        if scene_text:
            text_cards = await upload_scene_cards(project_id, scene_text)
        request_parts = (
            rc3_storyboard.frame_request(frame, sources, text_cards)
            if text_cards
            else rc3_storyboard.frame_request(frame, sources)
        )
        references = request_parts["references"]
        # W7: an ability used in this shot brings its effect reference and its look.
        ability_uses, ability_profiles = await ability_parts(
            runs, project_id, direction_doc, shot_id, settings.rc3_abilities_enabled
        )
        references.extend(story_abilities.effect_references(ability_uses, ability_profiles))
        identity_refs: dict[str, dict[str, Any]] = {}
        style_image: bytes | None = None
        style_record: dict[str, Any] | None = None
        hidden_names: list[str] = []
        if identity_on:
            # Audit P1.3 (VIS-04/12): each character sheet is replaced by crops cut from it (one cheap
            # vision call per sheet image, cached); the whole sheet goes only where there are none.
            spec = shot_spec or rc3_shot_spec.build(direction_doc, shot_id, face_hidden) or {}
            visible = spec.get("visibleCast") or []
            shot_names = rc3_scene_graph.names_for_shot(direction_doc, shot_id)
            # CC-2 (rc4_approved_crops_enabled, with CC-1's pins): only the crops the owner approved for each person's
            # pinned picture; none is cut here, and a person without them holds the shot before any paid call.
            # Review M-2: with every switch on and no pins read, nobody's crops are approved (fail closed), never today's.
            crop_pins = ((fact_gate_pins if fact_gate_pins is not None else {})
                         if settings.rc4_approved_crops_enabled and settings.rc4_picture_pins_enabled
                         and fact_gate is not None else None)
            references, identity_refs = await rc3_identity_assets.identity_references(
                runs, job, project_id, references,
                names=shot_names,
                face_hidden=face_hidden,
                outfit_changed=await rc4_approved_look.outfit_changes(
                    runs, project_id, run_id, direction_doc, shot_id, visible, job_id=job_id),
                hidden_needs_crops=cd109,
                **({"pins": crop_pins, "state_sheets": rc4_fact_gate.state_sheet_pictures(fact_gate_approved)}
                   if crop_pins is not None else {}),
            )
            if crop_pins is not None and fact_gate is not None:
                held_crops = rc4_fact_gate.crop_findings(identity_refs, shot_id)
                if held_crops:
                    fact_gate = rc4_fact_gate.with_findings(fact_gate, held_crops)
                    await write_frame({"factGate": fact_gate})
                    return await fail("invalid_request", rc4_fact_gate.hold_message(fact_gate))
                # Phase review M-1: the keyframe records the approved crops (or whole picture) each person was drawn
                # with; a later reuse of it compares them with the pins as they are then.
                fact_gate = {**fact_gate, "versions": rc4_fact_gate.with_crops(
                    fact_gate["versions"], rc3_identity_assets.pinned_drawn(identity_refs))}
            hidden_names = [c["name"] for c in visible if c.get("entityId") in face_hidden - set(unseen_faces)]
            if cd109:
                # CD-109 A: an edge partner's hidden face stays a source constraint. A hidden face with no neck-down
                # crop is sent no image (``choose``; review B2): its hair and outfit reach the prompt as the LOOK line.
                hidden_names = rc3_handoff_carry.edge_hidden_names((carry or {}).get("partners"), face_hidden,
                                                                   hidden_names)
            # VIS-06: the project's style profile reaches every keyframe, not only the sheets.
            style_image, style_record = await rc3_identity_assets.style_anchor(runs, project_id)
            if not style_prompt and style_record:
                style_prompt = ". ".join(x for x in (style_record["styleKeyword"], style_record["styleRules"]) if x)

        threshold = (carry or {}).get("threshold") if cd109 else None
        outside_rule: str | None = None
        # the partners CD-109 sends no face image, whichever switch read the constraint: the shot contract's last pass
        # takes them as left out on purpose, never as a missing reference
        edge_no_face: set[str] = set()
        if cd109:
            if edge:
                # CD-109 A: a partner's images for hair and outfit only, never the face; a partner whose face the
                # source hides keeps its torso crop alone (review B2), whichever switch read the constraint.
                edge_hidden = face_hidden | no_expression
                if not identity_on and not settings.rc4_hidden_face_rules_enabled:
                    edge_hidden = rc3_identity.face_hidden_ids(await _identity_records(runs, project_id))
                edge_no_face = edge_hidden & set(edge)
                references = rc3_identity.edge_references(references, edge, edge_no_face)
                cd109_trace["edge"] = sorted(edge.values())
            # CD-109 C/D: the interior picture of a shot whose camera stands outside the door, or at a threshold that
            # gets its threshold SET (place sets and room rules on, a place record with elements).
            at_threshold = threshold if (place_on and settings.rc3_room_rules_enabled and rc3_places.set_block(
                next(iter(place_records.values()), None))) else None
            references, cd109_trace["picture"] = _outside_picture(
                references, carry, at_threshold, trail,
                # S2-A A1: a camera inside at the door looking out: the picture is only for the door's look, or left out
                **({"fixes": (place_records, place_choice)} if fixes else {}))
            if threshold:
                cd109_trace["threshold"] = {"door": threshold.get("door"), "position": threshold.get("position")}
            if (carry or {}).get("set") and not carry["set"].get("doorway"):
                outside_rule = rc3_places.OUTSIDE_SET_RULE
            elif fixes and (carry or {}).get("set") and (cd109_trace["picture"] or {}).get("action") in (
                    rc3_handoff_carry.DEMOTED, rc3_handoff_carry.OMITTED):
                # S2-A A1: not SET_RULE; fix pass L-5: a zone view kept for the shot stays the set
                outside_rule = rc3_step5_request_fixes.LOOKING_OUT_SET_RULE
        # World model prototype (rc3_world_model_enabled): the place's one record plans this shot; its environment
        # references replace the background picture (fail-open: no approved record, or a shot it cannot place, draws as
        # before; off, nothing is read).
        world: dict[str, Any] | None = world_early  # Slice 2 (D5): with the fact gate, planned before anything was paid
        if world is None and settings.rc3_world_model_enabled and not fact_gate_on:
            world = await rc3_world_model_service.prepare(
                runs, project_id, direction_doc, shot_id, list(frame.get("asset_ids") or []), references,
                carry, aspect_ratio, download_image, guide=settings.rc3_world_guide_enabled)
        if world is not None and world["ok"]:
            references = [r for r in references if r.get("role") != "background"] + world["refs"]
            if world.get("planned"):
                references = rc3_frame_prompt.for_cut(references, shot_spec)
        # The place plan's own fallback ($0): a shot that looks across a door, or stands beyond it, which the layout could
        # not place, is sent the next place's picture and words. Off, or not known which place: nothing.
        next_place: dict[str, Any] | None = None
        if (settings.rc3_place_plan_enabled and carry and not fact_gate_on and not (world is not None and world["ok"])
                # a zone view picked for this shot already shows the far side
                and not any(trail.picture(r.get("assetId")).get("source") == rc3_env_trace.ZONE_VIEW
                            for r in references if r.get("role") == "background")):
            home = next((str(a)[3:] for a in frame.get("asset_ids") or [] if str(a).startswith("BG:")), None)
            next_place = await rc3_place_plan_service.next_place(
                project_id, home, carry, direction_doc.get("assetSources") or {}) if home else None
            if next_place and (integrity or len(references) + (1 if style_image else 0) < _provider_max()):
                references = rc3_place_names.with_next(references, next_place, next_place["outside"])
        world_bytes: dict[str, bytes] = dict((world or {}).get("bytes") or {})
        if contract_on:
            # Slice 4 (S4-2): each object in view sent its approved design picture as its own reference, labelled by the
            # object; a required one that cannot be sent holds here, before anything is paid.
            # Review H2: the room left after the sheets, the style anchor and the text cards; the required pictures (facts)
            # first, then the continuity pictures this draw may still add (the previous shot, a redraw's neighbours: the
            # places kept for them), then the optional ones. A continuity picture with no room left is left out (below).
            # re-review Low 3: neighbours only for a redraw (a frame that already has a picture), as R-2 sends them
            redraw = settings.rc3_neighbour_redraw_enabled and bool((await runs.get_frame(*ids) or {}).get("imageKey"))
            continuity_room = (2 if redraw else 1 if settings.rc3_sequential_keyframes_enabled else 0)
            design_plan = rc4_render_contract.design_plan(world_record, world["plan"], fact_gate_rooms, world["refs"])

            async def designs() -> dict[str, Any]:
                return await rc4_render_contract_service.design_references(
                    design_plan, download_image, _provider_max() - (1 if style_image else 0) - len(references)
                    - len(request_parts.get("sceneTextRefs") or []), shot_id, reserve=continuity_room,
                    have=[r.get("imageRef") for r in references])

            designed = await designs()
            # 12-17 Shot 6: counted as sent (each picture once), not one place per design: the door designs that are
            # the corridor's own picture take none, so the layout guide is no longer dropped for room never used
            left = (_provider_max() - (1 if style_image else 0)
                    - rc4_render_contract.pictures_sent(references + designed["refs"], world_record)
                    - len(request_parts.get("sceneTextRefs") or []))
            if any(r.get("world") == "guide" for r in references) and (designed["findings"] or left < continuity_room):
                # review C-2/C-3: the layout guide is counted, and gives way before a required picture has no room and
                # before the continuity pictures (the previous shot) lose the places kept for them; WORLD and SCALE
                # still give the layout in words
                references = [r for r in references if r.get("world") != "guide"]
                # the stored plan says what was sent: the guide planned and left out is named, never listed as sent
                world["trace"] = {**world["trace"], "guideLeftOut": "reference room", "references": [
                    r for r in world["trace"].get("references") or [] if not str(r.get("assetId")).endswith(":guide")]}
                designed = await designs()
            if designed["findings"]:
                fact_gate = rc4_fact_gate.with_findings(fact_gate, designed["findings"])
                await write_frame({"factGate": fact_gate})
                return await fail("invalid_request", rc4_fact_gate.hold_message(fact_gate))
            not_shown: list[str] = []
            references = rc4_render_contract.share_pictures(references + designed["refs"], world_record, not_shown)
            not_shown_found = rc4_render_contract.not_shown_notes(not_shown, world_record, shot_id, fact_gate_rooms)
            if any(f["level"] == rc4_fact_gate.HOLD for f in not_shown_found):
                fact_gate = rc4_fact_gate.with_findings(
                    fact_gate, [f for f in not_shown_found if f["level"] == rc4_fact_gate.HOLD])
                await write_frame({"factGate": fact_gate})
                return await fail("invalid_request", rc4_fact_gate.hold_message(fact_gate))
            world_bytes.update(designed["bytes"])
            design_sent = designed["sent"]
            # the design pictures are approved Step 3 pictures (part of the approved place pack's designs)
            fact_gate_approved = {**fact_gate_approved, **{r["imageRef"]: rc4_fact_gate.STEP3 for r in designed["refs"]}}

        async def fetch(url: str) -> bytes:
            return world_bytes[url] if url in world_bytes else await download_image(url)

        if (settings.rc4_age_variants_enabled and identity_on and fact_gate is not None and fact_gate_pins is not None
                and settings.rc4_approved_crops_enabled):
            # CC-12: a variant (one person at another age than the record's base) gets the base state's approved face
            # crop, labelled as the same person at another age, only in the room left once every other picture, the
            # style anchor, the text cards and the continuity pictures this draw may add have theirs; optional, and the
            # first left out (``rc3_reference_budget.AGE_ANCHOR``). Sent with the bytes the owner approved. D-1: never for a
            # variant whose face the source hides (``face_hidden``, read above since the identity parts are on).
            reserve = 2 if settings.rc3_neighbour_redraw_enabled else 1 if settings.rc3_sequential_keyframes_enabled else 0
            aged = await rc4_age_variants_service.base_faces(
                project_id, built, rc4_cast_context_service.ids_of(references), pins=fact_gate_pins,
                names=rc3_scene_graph.names_for_shot(direction_doc, shot_id), download=download_image,
                room=_provider_max() - (1 if style_image else 0) - len(references)
                - len(request_parts.get("sceneTextRefs") or []) - reserve, face_hidden=face_hidden)
            references = references + aged["refs"]
            world_bytes.update(aged["bytes"])
            # the pinned base picture each face was cut from (what ``final_findings`` traces a crop to)
            fact_gate_approved = {**fact_gate_approved,
                                  **{r["sheetImageRef"]: rc4_fact_gate.STEP3_PIN for r in aged["refs"]}}
            if aged["trace"]:
                await write_frame({"ageAnchors": aged["trace"]})

        # R0.4: the references fitted to the image model's maximum (style anchors counted, decision D9). With reference
        # integrity on, optional ones are left out by priority and a draw whose mandatory ones do not fit fails here,
        # before anything is paid; off, the plan is only measured and recorded.
        provider_max = _provider_max()
        anchors = 1 if style_image else 0
        budget = rc3_reference_budget.budget_for(provider_max, anchors)
        budget_plan = rc3_reference_budget.fit(rc3_reference_budget.classify(
            references, shot_spec, **({"linked": linked} if linked else {})), budget)
        budget_omitted: list[dict[str, Any]] = []
        if integrity:
            if budget_plan["exceeded"]:
                needed = ", ".join(str(e["ref"].get("assetId")) for e in budget_plan["keep"])
                return await fail("invalid_request", f"{rc3_reference_budget.REFERENCE_BUDGET_EXCEEDED}: the shot needs "
                                  f"{len(budget_plan['keep'])} reference images ({needed}) and the model takes {budget}")
            references = [e["ref"] for e in budget_plan["keep"]]
            budget_omitted = budget_plan["omitted"]
        guide_sent = any(r.get("world") == "guide" for r in references)
        kept_entries = budget_plan["keep"] if integrity else rc3_reference_budget.classify(
            references, shot_spec, **({"linked": linked} if linked else {}))
        card_refs = request_parts.get("sceneTextRefs") or []
        if card_refs and len(references) + anchors + len(card_refs) > provider_max:
            # Merge 2026-11-24: RC4's parts (abilities, crops, style anchor) can fill the room
            # `frame_request` measured; the sheets stay and no card is sent (#1037 D7).
            card_refs = []
            request_parts = {
                k: v for k, v in request_parts.items() if k != "sentPrompt"
            } | {"sceneTextRefs": [], "sceneTextNoRoom": True}
        scene_text_fields = (
            {
                "sceneText": scene_text,
                "sceneTextRefs": card_refs,
                "sceneTextNoRoom": bool(request_parts.get("sceneTextNoRoom")),
            }
            if scene_text is not None
            else {}
        )

        state_machine = JobStateMachine(job_id, job.status)
        state_machine.transition_to(JobStatus.GENERATING)
        await job_queue_service.update_job_status(job_id, JobStatus.GENERATING)
        # #1019 S2: `prompt` is about to become the new text, so keep the text of the image
        # in place first. Only written when the frame has none; restore and history read it.
        before = await runs.get_frame(*ids) or {}
        # R-2: a frame that already has an image is a redraw; only a redraw is sent its neighbours.
        neighbour_redraw = settings.rc3_neighbour_redraw_enabled and bool(before.get("imageKey"))
        snapshot = (
            {"imagePrompt": rc3_storyboard.image_prompt_snapshot(before)}
            if before.get("imagePrompt") is None
            else {}
        )
        # Batch 15: an auto-redraw carries the plan check's corrections; any other draw resets
        # the auto-redraw count.
        corrections = list(before.get("qaCorrection") or [])
        redraw_fields: dict[str, Any] = {} if corrections else {"autoRedraws": 0}
        if settings.rc3_qa_calibration_enabled:
            # Audit P2.3 (PERF-13): the corrections ride on the auto-redraw job. Any other draw sends
            # none and clears what an earlier failed redraw may have left on the frame.
            corrections = list(getattr(job, "rc3_qa_correction", None) or [])
            redraw_fields = (
                {"autoRedraws": 1} if getattr(job, "rc3_auto_redraw_of", None) else {"autoRedraws": 0, "qaCorrection": None}
            )
        if vf_on and getattr(job, "rc3_auto_redraw_of", None):
            # Slice 5 (S5-5): an automatic redraw (either check's) carries its corrections on its job, whatever the
            # calibration switch, and never resets Batch 6's once-only count (review 3: two checks failing in turn
            # never redraw without end).
            corrections = list(getattr(job, "rc3_qa_correction", None) or [])
            if redraw_fields.get("autoRedraws") == 0:
                redraw_fields.pop("autoRedraws")
        # RC4 E3-3 (shadow only, T-1..T-7): what the camera core would send, recorded; any failure stays in the record
        # (rc3_camera_shadow). Only its solved wall is read back, by W-1's placed SET block (rc3_room_rules_enabled).
        camera_shadow = (
            await rc3_camera_shadow.shadow_for_frame(runs, project_id, run_id, direction_doc, shot_id)
            if settings.rc3_camera_solver_enabled else None
        )
        # CC-8 (rc4_cast_integrity_enabled): the current picture's people, from the frame as read above (review M-1: no
        # second read), before this draw writes its own over them.
        earlier_cast = rc3_storyboard.cast_evidence_of(before) if settings.rc4_cast_integrity_enabled else None
        await write_frame(
            {
                # CC-8 (re-review N-1): every people field this draw does not write itself (a switch of its own off)
                # is cleared, so the picture is never stamped with an older draw's; the fields below override.
                **({f: None for f in rc3_storyboard.CAST_EVIDENCE} if settings.rc4_cast_integrity_enabled else {}),
                **snapshot,
                **redraw_fields,
                "status": "drawing",
                "prompt": request_parts["prompt"],
                # Warn-only (#1010 D5): Hangul share of the text sent to the image model.
                "providerTextCheck": rc3_language.provider_text_check(
                    request_parts["prompt"], [r["name"] for r in references]
                ),
                "stylePrompt": style_prompt,
                "aspectRatio": aspect_ratio,
                "references": references,
                # CC-8 (review H-1): from here until this draw's picture is written, the references are no picture's.
                **({rc3_storyboard.CAST_IMAGE_KEY: None} if settings.rc4_cast_integrity_enabled else {}),
                # Merge 2026-11-24: what #1027 currency compares (``rc3_video.input_references``). Only with #1027 on.
                **({"inputReferences": inputs_request["references"]} if settings.rc3_per_shot_currency_enabled else {}),
                **scene_text_fields,
                "jobId": job_id,
                "error": None,
                **({"shotSpec": shot_spec, "specCheck": {k: spec_check[k]
                                                         for k in ("added", "dropped", "partners", "outsideScene")
                                                         if k in spec_check}}
                   if shot_spec is not None and spec_check is not None else {}),
                **({"identityRefs": identity_refs,
                    "legacyReference": any(v.get("legacyReference") for v in identity_refs.values()),
                    "styleProfile": style_record}
                   if identity_on else {}),
                **({"placeSet": place_choice} if place_on else {}),
                **({"cameraShadow": camera_shadow} if camera_shadow is not None else {}),
            }
        )

        images: list[bytes] = []
        if settings.rc3_throughput_enabled:
            # Audit P2.1 (PERF-12): the references are fetched together, not one after another.
            fetched = await asyncio.gather(*(fetch(r["imageRef"]) for r in references), return_exceptions=True)
            for reference, result in zip(references, fetched, strict=True):
                if isinstance(result, BaseException):
                    logger.warning(f"[RC3-FRAME] {job_id} could not fetch {reference['assetId']}: {result}")
                    return await retry_or_fail(
                        "provider_error", f"Could not fetch the sheet for {reference['assetId']}: {result}", result
                    )
            references_to_fetch: list[dict[str, Any]] = []
            images = list(fetched)
        else:
            references_to_fetch = references
        for reference in references_to_fetch:
            try:
                images.append(await fetch(reference["imageRef"]))
            except Exception as exc:
                logger.warning(f"[RC3-FRAME] {job_id} could not fetch {reference['assetId']}: {exc}")
                return await retry_or_fail(
                    "provider_error", f"Could not fetch the sheet for {reference['assetId']}: {exc}", exc
                )
        if fact_gate is not None and fact_gate_pins:
            # CC-1: a pinned picture is sent only with the bytes the owner pinned (a redraw at the same address holds),
            # held here, before any card or other paid call below (review M-2).
            changed_bytes = rc4_fact_gate.pin_byte_findings(
                references, images, fact_gate_pins, shot_id,
                **({"crops": True} if settings.rc4_approved_crops_enabled and identity_on else {}))
            if changed_bytes:
                fact_gate = rc4_fact_gate.with_findings(fact_gate, changed_bytes)
                await write_frame({"factGate": fact_gate})
                return await fail("invalid_request", rc4_fact_gate.hold_message(fact_gate))
        labels = [r["name"] for r in references]
        roles = [r["role"] for r in references]
        consistency = settings.rc3_keyframe_consistency_enabled
        cast = rc3_scene_graph.names_for_shot(direction_doc, shot_id) if consistency else {}
        cards: dict[str, dict[str, Any]] | None = None
        place_card: dict[str, Any] | None = None
        if consistency:
            # Intent rc3-keyframes-drift-from-their-sheets: each sheet is named by the character it
            # shows (the text says "Narin", not C_NARIN_PRESENT), and each sheet and background gets
            # its card: hair, face and costume, or door, windows and furniture, read once and cached.
            cards, place_card = await _cards(job, runs, project_id, direction_doc, references, images, cast)
            # CC-11: with the job's age words, one person's sheets at two ages say which age; else as before.
            labels = [
                f"{rc4_record_names.aged(_entity(r.get('assetId')), cast[_entity(r.get('assetId'))])}"
                "'s character sheet"
                if _entity(r.get("assetId")) in cast and not r.get("crop")
                and not r.get(rc3_identity.EDGE_MARK) else label  # CD-109 A: an edge partner keeps its label
                for r, label in zip(references, labels, strict=False)
            ]
        for card in card_refs:
            # #1037 D7: the text cards follow the sheets.
            try:
                images.append(await download_image(card["imageRef"]))
            except Exception as exc:
                logger.warning(f"[RC3-FRAME] {job_id} could not fetch the text card: {exc}")
                return await fail("provider_error", f"Could not fetch the text card: {exc}")
            labels.append(card["name"])
            roles.append("sheet")
        previous_shot = None
        placed_now = bool(world and world["ok"] and world.get("planRecord"))

        def _as_planned(doc: dict[str, Any], other_shot: str) -> bool:
            return rc3_world_model_service.drawn_as_planned(direction_doc, world["planRecord"], doc, other_shot, aspect_ratio)

        otherwise: dict[str, dict[str, Any]] = {}  # drawn as planned but framed otherwise: only for the check of the background

        def _goes_along(doc: dict[str, Any], other_shot: str) -> bool:
            if not _as_planned(doc, other_shot):
                return False
            if rc3_world_model_service.framed_alike(world["plan"], doc):
                return True
            otherwise[other_shot] = doc
            return False

        neighbours_sent: dict[str, Any] | None = None
        if neighbour_redraw:
            # R-2: a redraw is sent its scene neighbours for continuity (the end of the previous shot's clip or its
            # frame, and the next shot's frame), in place of batch 3's previous shot. Fail-open, within the limit.
            # R0.4 (D9): with reference integrity on, the style anchor counts against the limit too.
            # Slice 4 (review H2): with the contract the style anchor counts too, so the request never passes the maximum
            limit = budget if integrity else provider_max - (anchors if contract_on else 0)
            accept = _goes_along if placed_now else None
            if fact_gate_on:
                accept = (lambda doc, other: _continuity_ok(doc, other) and _goes_along(doc, other)) if placed_now else _continuity_ok
            neighbours_sent = await rc3_neighbours.gather(
                runs, ids[:4], direction_doc, storyboard_doc, shot_id,
                download=download_image, room=max(0, limit - len(images)),
                # Fact authority: only neighbours whose own picture passed the gate (left out otherwise, as unusable).
                **({"accept": accept} if accept else {}), **({"accept_clip": _continuity_clip_ok} if fact_gate_on else {}),
            )
            images.extend(neighbours_sent["images"])
            labels.extend(neighbours_sent["labels"])
            roles.extend(neighbours_sent["roles"])
        elif settings.rc3_sequential_keyframes_enabled:
            # Batch 3: the previous shot of the scene, as drawn, for place, light, clothes and
            # positions. Fail-open: without it the frame is drawn as before.
            before, _ = rc3_storyboard.scene_neighbours(direction_doc.get("direction"), shot_id)
            if not before and consistency:
                # A scene that goes on in the same place follows the last shot of the scene before.
                before = rc3_storyboard.continuing_shot(direction_doc.get("direction"), shot_id)
            prior = (
                await runs.get_frame(project_id, run_id, direction_id, storyboard_id, before)
                if before
                else None
            )
            # Slice 4 (review H2): with the contract a previous shot with no room left is left out (and recorded), never
            # sent past the model's maximum; the required design pictures (approved facts) come first
            room_left = (len(images) < (budget if integrity else provider_max - anchors) if contract_on
                         else not integrity or len(images) < budget)
            if prior and prior.get("status") == "done" and prior.get("imageUrl") and not room_left:
                # R0.4: the previous shot is the first image left out when the budget is short; recorded.
                budget_omitted.append({**rc3_reference_budget.continuity_entry(
                    rc3_reference_budget.PREVIOUS_SHOT, before, prior.get("imageKey"), "continuity"),
                    "reason": rc3_reference_budget.BUDGET})
                if contract_on:
                    fact_gate_notes.append(rc4_fact_gate.left_out(
                        f"the previous shot {before}", shot_id,
                        "no room was left after the approved design pictures the image model must get"))
            if (fact_gate_on and prior and prior.get("status") == "done" and prior.get("imageUrl")
                    and not _continuity_ok(prior, before)):
                # Fact authority: a previous shot whose own picture did not pass the gate is not sent (as when it
                # cannot be read); recorded as a note.
                fact_gate_notes.append(rc4_fact_gate.left_out(
                    f"the previous shot {before}", shot_id,
                    "its picture did not pass the fact check, or its facts changed since"))
                prior = None
            if staged is not None and prior and rc4_staging_versions.frame_stale({**prior, "shotId": before}, staged):
                prior = None  # drawn from positions that shot no longer has
            if placed_now and prior and prior.get("status") == "done" and not _goes_along(prior, before):
                prior = None  # taken from another camera than that shot's, or framed otherwise: its layout is not this picture's
            if (
                prior and prior.get("status") == "done" and prior.get("imageUrl") and room_left
                and (not settings.rc3_shot_spec_enabled or _anchorable(prior))
            ):
                try:
                    images.append(await download_image(prior["imageUrl"]))
                    labels.append((world or {}).get("previousLabel") or "previous shot")
                    # Audit P1.4 (VIS-15): with place sets, the previous shot no longer says "keep the place".
                    roles.append("continuity" if place_on else "previous_shot")
                    previous_shot = {"shotId": before, "imageKey": prior.get("imageKey")}
                except Exception:
                    logger.warning(f"[RC3-FRAME] {job_id} could not fetch the previous shot's frame", exc_info=True)

        seen_before: dict[str, Any] | None = None
        if settings.rc4_clip_joins_enabled and settings.rc3_scene_graph_enabled:
            # Step 6 story audit: the film comes back to these people, so the picture they were last drawn in goes along,
            # only in the room every other picture leaves.
            earlier = rc3_world_model_service.comes_back_to(direction_doc, shot_id)
            sent_already = {(previous_shot or {}).get("shotId"), *(
                (n or {}).get("shotId") for n in ((neighbours_sent or {}).get("record") or {}).values())}
            moved = bool((((world or {}).get("plan") or {}).get("movedSince") or {}).get("rooms"))
            if moved and (previous_shot or ((neighbours_sent or {}).get("record") or {}).get("before")):
                earlier = None  # in another room since: that picture would put them back, and the one before shows their clothes
            if earlier not in sent_already and len(images) < (budget if integrity else provider_max - anchors):
                seen_before = await rc3_neighbours.same_view(
                    runs, ids[:4], storyboard_doc, earlier, download=download_image,
                    behind=(((world or {}).get("plan") or {}).get("sameViewAs") or {}).get("shotId") == earlier,
                    **({"moved": True} if moved else {}), **({"staged": staged} if staged is not None else {}),
                    **({"accept": (lambda doc, other: (not fact_gate_on or _continuity_ok(doc, other)) and _as_planned(doc, other))}
                       if placed_now else {"accept": _continuity_ok} if fact_gate_on else {}))
            if seen_before:
                images.append(seen_before["image"])
                labels.append(seen_before["label"])
                roles.append(seen_before["role"])

        # The picture of the same place that the check compares this one's background with, thing by thing.
        earlier_view: tuple[str, bytes] | None = None
        if settings.rc4_clip_joins_enabled and world and world["ok"] and world.get("planRecord"):
            near = (((neighbours_sent or {}).get("record") or {}).get("before") or {}).get("shotId")
            if seen_before:
                earlier_view = (seen_before["record"]["shotId"], seen_before["image"])
            elif near and neighbours_sent:
                earlier_view = (near, neighbours_sent["images"][0])
            elif previous_shot:
                earlier_view = (previous_shot["shotId"], images[-1])
            elif otherwise and (before_now := rc3_storyboard.scene_neighbours(direction_doc.get("direction"), shot_id)[0]) in otherwise:
                try:
                    earlier_view = (before_now, await download_image(otherwise[before_now]["imageUrl"]))
                except Exception:
                    logger.warning(f"[RC3-FRAME] {job_id} the shot before could not be read for the check", exc_info=True)

        object_looks: list[dict[str, Any]] = []
        if settings.rc4_clip_joins_enabled and shot_spec:
            # Step 6 story audit: what Step 3 made no picture of (a bag somebody wears) looks as it did in the first picture
            # that shows it. Only in the room every other picture leaves, and not when that picture is here already.
            here = {(previous_shot or {}).get("shotId"), ((seen_before or {}).get("record") or {}).get("shotId"), *(
                (n or {}).get("shotId") for n in ((neighbours_sent or {}).get("record") or {}).values())}
            by_shot: dict[str, dict[str, Any]] = {}  # one picture says it for everything it shows
            for thing in rc4_object_look.without_a_sheet(shot_spec, sources):
                known = await rc3_neighbours.look_of(
                    runs, ids[:4], direction_doc, storyboard_doc, shot_id, thing["id"], skip=here,
                    **({"accept": _continuity_ok} if fact_gate_on else {}))
                if known:
                    by_shot.setdefault(known["shotId"], {**known, "things": []})["things"].append(thing)
            for known in list(by_shot.values())[:max(0, (budget if integrity else provider_max - anchors) - len(images))]:
                try:
                    images.append(await download_image(known["imageUrl"]))
                except Exception:
                    logger.warning(f"[RC3-FRAME] {job_id} the look of a thing left out", exc_info=True)
                    continue
                labels.append(rc4_object_look.only_the_look(" and the ".join(t["name"] for t in known["things"])))
                roles.append("continuity")
                object_looks.append({"objects": [t["id"] for t in known["things"]], "shotId": known["shotId"],
                                     "imageKey": known["imageKey"]})

        # Batch 3: the shot's STAGING block goes to the image model only; `prompt` stays the
        # storyboard text, so frame currency (D4) is unchanged.
        staging = (
            rc3_scene_graph.staging_for_shot(
            direction_doc, shot_id, {}, continuity=settings.rc3_continuity_fixes_enabled,
            sheet_look=settings.rc3_sheet_look_enabled, first_frame=settings.rc3_keyframe_fixes_enabled,
            split_place=settings.rc3_zone_views_enabled,
            # CD-105 F-2/F-3/F-5b, and CD-106 F-4b: a close-up's partner stays in frame, only where the facts read gave
            # one (R-11: a failed partner read draws without).
            **({"handoff": True, **({"partners": True} if carry and carry["partners"] else {})} if handoff else {}),
        )
            if settings.rc3_scene_graph_enabled
            else None
        )
        if staging and comes_later["items"]:
            staging = rc4_clip_story.hands_free(staging, [i["name"] for i in comes_later["items"]])
        # What is different about each person when the shot opens (a wound, wet clothes, hair cut during the story).
        now = rc3_frame_prompt.now_is(direction_doc, shot_id) if settings.rc4_story_in_clips_enabled else None
        staging_core = staging  # Slice 4: STAGING alone (the story state, a fact); PERFORMANCE is a shot instruction
        performance_text: str | None = None
        look_text: str | None = None
        place_text: str | None = None
        if staging and settings.rc3_performance_enabled:
            # Batch 4: how each character in frame performs, from the lexicon.
            # CD-109 G: at the first frame, the start's gaze and the intent as the whole shot's.
            performance = (carry or {}).get("performance") if cd109 else None
            performance = performance or rc3_scene_graph.performance_for_shot(
                acting_doc, shot_id, {}, first_frame=settings.rc3_keyframe_fixes_enabled,
                **({"face_hidden": no_expression} if no_expression else {}),
            )
            if performance and settings.rc4_story_in_clips_enabled:
                performance = rc4_approved_acting.as_approved(performance, acting_doc, shot_id, first=True)
            if performance and taken:
                performance = rc4_clip_story.eyes_free(performance, taken, rc3_scene_graph.names_for_shot(acting_doc, shot_id))
            if performance:
                performance_text = performance
                staging = f"{staging}\n\n{performance}"
        if staging and handoff:
            # CD-105 F-2: the storyboard text above was written without STAGING; STAGING wins where they disagree.
            # Hands off the door: the line also covers how a door is blocked, when STAGING says so (switch on).
            staging = f"{staging}\n{rc3_door_hands_off.wins_line(staging, rc3_handoff_carry.STAGING_WINS)}"
        head = ""
        approved_look: dict[str, Any] | None = None
        looks: dict[str, dict[str, Any]] = {}
        if staging and settings.rc3_sheet_look_enabled:
            # Intent rc3-keyframe-does-not-name-the-look: who has which hair, from the sheets.
            if settings.rc4_approved_look_text_enabled:
                # C-06 (S3-205): a character with an approved Step 3 record version for its state here gets that
                # version's look line in place of its card or sheet line; any other keeps today's (fail-open).
                looks, found = await rc4_approved_look.looks_for_shot(
                    runs, project_id, run_id, direction_doc, shot_id, job_id=job_id)
                look, sent = rc4_approved_look.block(
                    looks,
                    lambda: rc3_scene_graph.look_for_shot(direction_doc, shot_id,
                                                          first_frame=settings.rc3_keyframe_fixes_enabled, cards=cards,
                                                          approved=looks),
                    lambda: rc3_scene_graph.look_for_shot(direction_doc, shot_id,
                                                          first_frame=settings.rc3_keyframe_fixes_enabled, cards=cards))
                approved_look = rc4_approved_look.for_draw(found, sent)
            else:
                look = rc3_scene_graph.look_for_shot(
                    direction_doc, shot_id, first_frame=settings.rc3_keyframe_fixes_enabled, cards=cards
                )
            if cd109 and edge:
                # CD-109 A: each edge partner's hair and outfit (never the face), after the cast's lines.
                look = rc3_handoff_carry.with_edge_looks(look, rc3_handoff_carry.edge_look_lines(
                    carry["partners"], looks=looks, cards=cards, outfits=carry.get("outfits"),
                    hairs={e: rc3_scene_graph.identity_text(d, only=rc3_scene_graph.HAIR)
                           for e, d in rc3_scene_graph.sheet_descriptions(direction_doc).items()}))
            look_text = look or None
            if looks and contract_on:
                # Story-world audit (2026-12-17): each character's picture says its approved hair beside the name, where
                # the image is (a picture named only "Narin's face" was drawn with brown hair while LOOK said black).
                # Only with the render contract, whose labels are sent whole (``reference_label_limit``; else cut at 80).
                refs = [*references, *([{}] * max(0, len(labels) - len(references)))]
                labels = [rc4_approved_look_core.label_with_hair(label, looks.get(_entity(r.get("assetId"))))
                          if str(r.get("assetId") or "").startswith("CHAR:") and not r.get(rc3_identity.EDGE_MARK)
                          and rc3_frame_prompt.NEW_HAIR not in (now or {}).get(_entity(r.get("assetId")), "")
                          else label for r, label in zip(refs, labels, strict=False)]
            if look and consistency:
                head = look
            elif look:
                staging = f"{staging}\n\n{look}"
        body = request_parts.get("sentPrompt", request_parts["prompt"])
        # A place made from the place plan: WORLD alone says what shows through a doorway, and the camera's angle is said in
        # degrees.
        plan_on = bool(settings.rc3_place_plan_enabled and world and world["ok"] and world.get("planned"))
        if plan_on and staging:
            staging = rc3_world_model.without_through(staging)
        if plan_on and world.get("planRecord"):
            # A camera in an open doorway: the prose and STAGING ask for no door either (WORLD says it is beside it).
            body = rc3_world_model.entered_text(body, world["planRecord"], world["plan"])
            staging = rc3_world_model.entered_text(staging, world["planRecord"], world["plan"]) if staging else staging
        if consistency:
            # Who looks how and where it happens come first. The storyboard text loses its ids at the
            # provider-text boundary below, in every mode.
            # Audit P1.4: with place sets, the card's door and furniture positions are not printed.
            place = None if place_on else rc3_sheet_cards.place_block(place_card)
            place_text = place
            head = "\n\n".join(x for x in (head, place) if x)
        place_record = next(iter(place_records.values()), None)
        set_text = rc3_places.set_block(place_record) if place_on else None
        room_set_how: dict[str, Any] | None = None
        threshold_set = False
        if set_text and settings.rc3_room_rules_enabled and threshold:
            # CD-109 D: a split shot at an open door with no camera side: the doorway and each side of it.
            set_text = rc3_places.threshold_set_block(place_record, threshold)
            room_set_how, threshold_set = {"faced": None, "source": "threshold", "outside": False}, True
        elif set_text and settings.rc3_room_rules_enabled:
            # W-1/W-2 (2026-11-19): a camera the solver placed, or one at a doorway the solver left unknown, gets the
            # set grouped by wall (or, outside, the door alone); otherwise the plain block stays.
            placed, room_set_how = rc3_places.room_set(
                place_record, camera_shadow, shot_spec,
                # CD-105 F-5b: a roomless shot whose camera or zone is beyond the place gets the outside SET.
                **({"beyond": carry["set"]} if carry and carry["set"] else {}),
                # CD-109 B: otherwise the walls from the place record, placed for this camera by the shot's words.
                **({"words": True} if cd109 else {}))
            set_text = placed or set_text
        approved_room: dict[str, Any] | None = None
        swing_text: str | None = None  # CD-109 E: the approved SET block printed with the doors' swings
        if place_on and settings.rc3_room_rules_enabled and settings.rc4_approved_room_text_enabled:
            # C-05 (S3-309, S3-305): an approved room (K-4, through the CD-36 seam) is the SET block, wall by wall; any
            # room not approved, or not on the Bible's walls, keeps the block above.
            # CD-109 E: with the switch on, a door's hinge and swing are printed where the approved room states them.
            swing: dict[str, int] | None = {} if cd109 else None
            swing_token = rc3_approved_room_text.DOOR_SWING.set(swing) if swing is not None else None
            try:
                approved_text, approved_room = await rc3_approved_rooms.keyframe_room_text(
                    project_id, place_records, direction_doc.get("assetSources") or {},
                    list(frame.get("asset_ids") or []), camera_shadow, shot_spec)
            finally:
                if swing_token is not None:
                    rc3_approved_room_text.DOOR_SWING.reset(swing_token)
            if cd109 and approved_text:
                cd109_trace["swing"] = dict(swing or {})
                swing_text = approved_text
            set_text = approved_text or set_text
        world_on = bool(world and world["ok"])
        if world_on:
            # World model: WORLD and SCALE, from the place's one record, in place of every SET form above.
            set_text, room_set_how = world["text"], {"source": "world"}
            # CD-109 E: the doors' swings are read where they are sent now (WORLD prints each door's hinge and swing)
            swing_text = world["text"] if cd109 else swing_text
        if set_text:
            # Audit P1.4 (VIS-15): what the place is made of, with no positions; FRAMING places it.
            head = "\n\n".join(x for x in (head, set_text) if x)
        constraints = rc3_identity.constraint_block(hidden_names)
        if unseen_faces:
            in_picture = {c.get("entityId") for c in (shot_spec or {}).get("visibleCast") or []}
            constraints = "\n".join(x for x in (constraints, rc4_unseen_face.block(
                {k: f for k, f in unseen_faces.items() if k in in_picture})) if x) or None
        if constraints:
            # Audit P1.3 (VIS-14): what the source forbids leads, ahead of every look line.
            head = "\n\n".join(x for x in (constraints, head) if x)
        sent_prompt = f"{body}\n\n{staging}" if staging else body
        if head:
            sent_prompt = f"{head}\n\n{sent_prompt}"
        lasting = rc3_state_refs.lasting_block(lasting_states, direction_doc.get("assetSources") or {})
        if lasting:
            sent_prompt = f"{sent_prompt.rstrip()}\n\n{lasting}"
        ability_text = story_abilities.block(ability_uses, ability_profiles)
        if ability_text:
            sent_prompt = f"{sent_prompt.rstrip()}\n\n{ability_text}"
        cd109_rule = rc3_places.THRESHOLD_SET_RULE if threshold_set else outside_rule
        if world_on:
            # World model: the pictures give the look; WORLD, SCALE and the guide give place and size.
            rule = rc3_world_model.world_rule(guide_sent) if plan_on else rc3_world_model.WORLD_RULE
            sent_prompt = f"{sent_prompt.rstrip()}\n{rule}"
        elif cd109_rule and (place_on or settings.rc3_keyframe_fixes_enabled):
            # CD-109 C/D: outside the door, or at its threshold, the background picture is not the set around the camera.
            sent_prompt = f"{sent_prompt.rstrip()}\n{cd109_rule}"
        elif place_on and any(r.get("role") == "background" for r in references):
            # Audit P1.4 (VIS-15): the background is the set, not the frame.
            sent_prompt = f"{sent_prompt.rstrip()}\n{rc3_places.SET_RULE}"
        elif settings.rc3_keyframe_fixes_enabled and any(r.get("role") == "background" for r in references):
            # Intent rc3-keyframe-strays-from-the-plan: the door and furniture as the background shows them.
            sent_prompt = f"{sent_prompt.rstrip()}\n{KEEP_THE_PLACE}"
        if next_place:
            sent_prompt = f"{sent_prompt.rstrip()}\n{rc3_place_names.next_words(next_place, next_place['outside'])}"
        if settings.rc3_no_lettering_enabled:
            sent_prompt = f"{sent_prompt.rstrip()}\n{NO_LETTERING}"
        if corrections:
            sent_prompt = f"{sent_prompt.rstrip()}\n\n{rc3_visual_qa.correction_block(corrections)}"
        if neighbours_sent and neighbours_sent["text"]:
            # R-2: what happens just before and just after this shot, for continuity only.
            sent_prompt = f"{sent_prompt.rstrip()}\n\n{neighbours_sent['text']}"
        # W-1 (2026-11-19): with the room rules, FRAMING names what the camera looks at, never an id.
        framing = rc3_shot_spec.framing_line(
            shot_spec, named=settings.rc3_room_rules_enabled,
            # CD-105 F-4a: which side of the door the camera stands on, when the foreground says.
            **({"camera": carry["camera"]["line"]} if carry and carry["camera"] and carry["camera"].get("line") else {}),
            # CD-109 D: a split shot with nobody in the foreground: the camera beside the door, along the threshold.
            **({"camera": threshold["line"]} if threshold and not (carry and carry["camera"]) else {}),
            # CD-106 F-4b: a close-up's partner at the frame edge.
            **({"partners": carry["partners"]} if carry and carry["partners"] else {}),
            # CD-109 F: FRAMING also wins over a shot size or angle the storyboard's prose names.
            **({"prose": True} if cd109 else {}))
        moment: str | None = None
        if settings.rc4_fact_gate_enabled:
            # Slice 3 (review H3): a shot that performs a listed change (waking) is drawn at the instant before it.
            from app.core import rc4_direction_facts
            from app.core import rc4_fact_gate as fact_gate_core
            from app.services import rc4_fact_gate as fact_gate_reads

            moment = rc4_direction_facts.start_line(fact_gate_core._shot(direction_doc, shot_id),
                                                    fact_gate_reads._cues(direction_doc, shot_id))
        screened: dict[str, Any] | None = None
        world_extras: str | None = None
        story_text: str | None = None
        blocking_text: str | None = None
        if contract_on:
            # Slice 4 (S4-1, S4-3): the request compiled as FACTS (constraints, LOOK, WORLD/SCALE from the approved
            # layout, the story state) and SHOT (the first moment, FRAMING, 05's prose with every sentence that
            # contradicts the snapshot removed, PERFORMANCE), then the rules. The picture-read place card is no
            # approved fact and is left out.
            aspect_f = rc3_world_model_service._aspect(aspect_ratio)
            screened = rc4_render_contract.screen(
                body, record=world_record, plan=world["plan"], rooms=fact_gate_rooms, look_block=look_text,
                finishes=rc4_render_contract.finish_words(world_record, fact_gate_rooms), field="05", aspect=aspect_f)
            contract_removed = screened["removed"]
            if place_text:
                contract_dropped.append("place card")
            world_extras = rc4_render_contract.extras_line(rc4_render_contract.picture_extras(
                world_record, world["plan"], aspect_f, sent={str(r.get("assetId")) for r in references}))
            # the approved look of what is in view, in words; with the extras, so the clip repeats it too
            world_extras = "\n".join(x for x in (world_extras, rc4_render_contract.design_words(
                world_record, world["plan"], fact_gate_rooms)) if x) or None
            tail = [rc3_visual_qa.correction_block(corrections) if corrections else None,
                    neighbours_sent["text"] if neighbours_sent and neighbours_sent["text"] else None]
            if vf_on:
                # Slice 5 (S5-2): the solved camera's angle, said in degrees, so the picture is not drawn from above.
                cam = (world.get("plan") or {}).get("camera") or {}
                framing = "\n".join(x for x in (framing, rc4_visual_facts.angle_line(
                    cam.get("pitch"), cam.get("z"), _shot_angle(direction_doc, shot_id))) if x) or framing
            # Story-world audit (2026-12-17): the Direction's own words for the shot (what it is for, its first moment,
            # each person's acting, what the audience must see) and how far apart the people stand, with SHOT.
            story_text = rc4_render_contract.story_block(rc4_fact_gate._shot(direction_doc, shot_id),
                                                         rc3_scene_graph.names_for_shot(direction_doc, shot_id))
            blocking_text = rc3_world_model.blocking_block(world_record, world["plan"])
            sent_prompt = rc4_render_contract.keyframe_text(
                constraints=constraints, look=look_text, world=world["text"],
                extras=world_extras, story=story_text, blocking=blocking_text,
                staging=staging_core, lasting=lasting, moment=moment, framing=framing, prose=screened["text"],
                performance=performance_text, abilities=ability_text,
                rules=[rc3_door_hands_off.wins_line(staging_core, rc3_handoff_carry.STAGING_WINS)
                       if handoff and staging_core else "", rc3_world_model.world_rule(guide_sent),
                       f"{NO_LETTERING} {rc4_render_contract.NO_LABELS}" if settings.rc3_no_lettering_enabled
                       else ""])
            sent_prompt = "\n\n".join([sent_prompt, *(t for t in tail if t)])
        else:
            if plan_on:
                cam = (world.get("plan") or {}).get("camera") or {}
                framing = "\n".join(x for x in (framing, rc4_visual_facts.angle_line(
                    cam.get("pitch"), cam.get("z"), _shot_angle(direction_doc, shot_id)),
                    rc3_world_model.size_line(shot_spec), rc3_world_model.worn_line(shot_spec)) if x) or framing
                became = rc4_approved_picture.become(direction_doc, shot_id, set(picture["people"])) if picture is not None and shot_spec else {}
                as_held = shot_spec
                if picture is not None and shot_spec and world.get("planRecord"):
                    as_held = rc3_frame_prompt.held_now(rc3_frame_prompt.as_it_is(shot_spec, world["planRecord"], became)[0], world["planRecord"])
                labels = rc3_world_model.item_labels(references, labels, as_held, rc3_handoff_carry.item_links(
                    shot_spec, direction_doc.get("assetSources") or {}))
            if plan_on and shot_spec and world.get("planRecord"):
                # Owner, 2026-12-19: every fact once, from one source, the most important first (``rc3_frame_prompt``).
                cam = (world.get("plan") or {}).get("camera") or {}
                angle = rc4_visual_facts.angle_line(cam.get("pitch"), cam.get("z"), _shot_angle(direction_doc, shot_id))
                # what is written on a paper or a sign, one sentence per card ("no other writing on it")
                written = (request_parts.get("sentPrompt") or "")[len(request_parts["prompt"]):].strip()
                compiled = rc3_frame_prompt.compile_frame(
                    spec=shot_spec, record=world["planRecord"], plan=world["plan"],
                    prose=request_parts["prompt"],
                    # with the approved words on the page, an edit of them is in ``words`` already
                    own=[] if rc4_frame_words.shown(storyboard_doc) and rc4_shot_agreement.enabled(settings)
                    else rc3_frame_prompt.own_words(storyboard_doc, frame),
                    look=look_text, staging=staging_core,
                    performance=performance_text, angle=angle, looks_at=world.get("looksAt") or {},
                    feelings=rc3_frame_prompt.feelings_of(acting_doc, shot_id), references=references,
                    words=rc3_step4_words.shot_of(direction_doc, shot_id), nobody_yet=bool(comes_later["people"]),
                    now=now,
                    acted=(rc4_clip_story.acted_before(rc4_approved_acting.opening_words(direction_doc, shot_id), taken)
                           if performance_text and settings.rc4_story_in_clips_enabled else None),
                    guide_sent=guide_sent, constraints=constraints, moment=moment,
                    **({"touching": bool(world["plan"].get("together")),
                        "wins": rc4_approved_picture.wins(picture, rc3_scene_graph.names_for_shot(direction_doc, shot_id)),
                        "door_names": rc4_approved_picture.doors_by_name(direction_doc, shot_id, world["planRecord"]),
                        "became": became,
                        # the numbers the Images API's text gives the pictures (``openai.layout``: the style picture comes first)
                        "pictures": rc3_input_images.numbers(references, world["planRecord"], rc3_handoff_carry.item_links(
                            shot_spec, direction_doc.get("assetSources") or {}), 2 if style_image else 1)
                        if drawing_provider(task="keyframe_image") == "openai" else None,
                        "contacts": rc4_approved_picture.contacts(picture, {
                            str(c.get("entityId")): str(c["name"]) for c in shot_spec.get("visibleCast") or []})}
                       if picture is not None else {}),
                    more=[lasting, ability_text,
                          written,
                          rc3_visual_qa.correction_block(corrections) if corrections else None],
                    no_lettering=settings.rc3_no_lettering_enabled and not written)
                sent_prompt, framing, moment = compiled["text"], None, None
                labels = [re.sub(r"\bWORLD\b", "the text", label) for label in labels]
                found = rc3_frame_prompt.conflicts(
                    spec=shot_spec, record=world["planRecord"], plan=world["plan"],
                    text=rc3_input_images.uncited(sent_prompt), angle=angle)
                await write_frame({"promptCheck": {"version": compiled["version"], "words": compiled["words"],
                                                   "removed": compiled["removed"], "conflicts": found}})
                held = rc3_frame_prompt.hold_message(found)
                if held:
                    return await fail("invalid_request", held)
            if framing:
                # Audit P1.2 (VIS-15/18): the shot's own camera leads; the background is the set, not the frame.
                sent_prompt = f"{framing}\n\n{sent_prompt}"
            if moment:
                sent_prompt = f"{moment}\n\n{sent_prompt}"
        put_away = rc4_clip_story.put_away(direction_doc, shot_id, said_names) if settings.rc4_story_in_clips_enabled else []
        if not_yet := rc4_clip_story.left_for_later({**comes_later, "items": [*comes_later["items"], *put_away]}):
            sent_prompt = f"{sent_prompt.rstrip()}\n\n{not_yet}"
        denied = {i["id"] for i in [*comes_later["items"], *put_away]}
        if in_no_hand := rc4_clip_story.in_no_hand([t for t in taken if t["id"] not in denied]):
            sent_prompt = f"{sent_prompt.rstrip()}\n\n{in_no_hand}"
        if settings.rc4_story_in_clips_enabled and settings.rc4_shot_agreement_enabled and (
                reaching := rc4_clip_story.reaching(direction_doc, shot_id, rc3_scene_graph.names_for_shot(direction_doc, shot_id))):
            sent_prompt = f"{sent_prompt.rstrip()}\n\n{reaching}"
        if settings.rc3_place_plan_enabled:
            sent_prompt = f"{sent_prompt.rstrip()}\n\n{rc3_frame_prompt.NO_EFFECT_MARKS}"
        if settings.rc4_close_look_enabled and (cast or rc3_scene_graph.names_for_shot(direction_doc, shot_id)):
            sent_prompt = f"{sent_prompt.rstrip()}\n\n{rc4_close_look.HANDS}"
        # Audit P0.5 (VIS-03): no ID reaches the image model, in the prompt or in a label.
        names = provider_text.names_for(
            await runs.get_run(project_id, run_id),
            cast or rc3_scene_graph.names_for_shot(direction_doc, shot_id),
            request_parts["prompt"],
        )
        if picture is not None and world and world.get("planRecord"):
            # both rooms of a doorway were "the place" in the approved words ("from the place looking into the place")
            rooms = rc3_world_model.room_names(world["planRecord"])
            names = {**rooms, **names}
            sent_prompt = provider_text.known_spoken(sent_prompt, {k: k.replace("_", " ") for k in provider_text.thing_ids(
                world["planRecord"], (direction_doc or {}).get("direction"), (direction_doc or {}).get("sceneGraphs"))})
            sent_prompt = provider_text.known_spoken(sent_prompt, rooms, bare=True)
        sent_prompt = provider_text.clean(sent_prompt, names)
        asset_ids = [r.get("assetId") for r in references] + [None] * (len(labels) - len(references))
        labels = [
            provider_text.label(label, names, asset_id, role)
            for label, asset_id, role in zip(labels, asset_ids, roles, strict=False)
        ]
        image_request = ImageGenerateRequest(
            prompt=sent_prompt,
            style_prompt=style_prompt or None,
            reference_images=images,
            reference_labels=labels,
            reference_roles=roles,
            # C-02: the role legend for RC3 keyframes only (``RC4_RC3_REFERENCE_ROLES_ENABLED``).
            reference_roles_always=consistency or settings.rc4_rc3_reference_roles_enabled,
            # 12-17: the contract's composed labels (what a picture shows, what never to copy) are sent whole
            reference_label_limit=MAX_COMPOSED_LABEL_CHARS if contract_on or plan_on else None,
            reference_unnumbered=plan_on,
            aspect_ratio=aspect_ratio,
            allow_fallback=False,
            anchor_images=[style_image] if style_image else [],
        )
        validation_error = draw_provider(gemini_image_provider, task="keyframe_image").validate_request(image_request)
        if validation_error:
            return await fail("invalid_request", validation_error)

        if picture is not None and approved_check["status"] != rc4_approved_picture.NOT_USED:
            # The same comparison on what is really sent: nothing between the first one and here may have moved anybody.
            if refusal := await _as_approved((world or {}).get("plan") or (world or {}).get("trace"), layout, shot_spec):
                return await fail("invalid_request", *refusal)
        request_record: dict[str, Any] | None = None
        if settings.rc4_request_record_enabled:
            # C-04: what this keyframe request sends, recorded just before it is sent (fail-open).
            request_record = await rc3_request_record.record(
                kind=rc3_request_record_core.KEYFRAME, job_id=job_id,
                model=image_request.model or getattr(gemini_image_provider, "model_name", None) or "",
                # Review M-1: every text part Gemini receives, not only the prompt; the prompt is digested apart.
                instruction=gemini_sent_text(image_request), prompt=image_request.prompt,
                templates=gemini_text_templates(image_request),
                references=rc3_request_record.keyframe_references(image_request, references, asset_ids),
                ids={"projectId": project_id, "runId": run_id, "directionId": direction_id,
                     "storyboardId": storyboard_id, "shotId": shot_id},
                switch_state=rc3_request_record_core.switches(settings),
            )
        render_pins: dict[str, Any] | None = None
        if settings.rc4_render_pins_enabled:
            # C-07 (S3-407A): the views, crops and sheets this keyframe is sent and the record versions it is drawn
            # from, pinned before the call (fail-open: a refusal or a fault pins nothing and changes nothing).
            render_pins = await rc4_render_pins.keyframe_pins(
                runs, project_id, run_id, direction_doc, shot_id, references, sources, job_id=job_id)
        render_contract: dict[str, Any] | None = None
        if contract_on:
            # Slice 4: the contract this draw is sent, recorded with its picture; what screening removed, as notes.
            fact_gate_notes = [*fact_gate_notes, *rc4_render_contract.removed_notes(contract_removed, shot_id,
                                                                                      contract_dropped),
                               *not_shown_found,
                               *rc4_render_contract.story_findings(
                                   rc4_fact_gate._shot(direction_doc, shot_id), performance_text,
                                   [it["id"] for it in ((world.get("plan") or {}).get("view") or {}).get("items") or []
                                    if it.get("kind") == "person"], shot_id)]
            render_contract = rc4_render_contract.contract(
                facts_snapshot=rc4_render_contract.facts(
                    world_record, world["plan"], fact_gate_rooms, world_text=world["text"],
                    stand=((direction_doc.get("viewpoints") or {}).get(shot_id) or {}).get("stand")),
                shot={"firstMoment": moment, "framing": framing, "prose": (screened or {}).get("text"),
                      "performance": performance_text,
                      **({"story": story_text} if story_text else {}),
                      **({"blocking": blocking_text} if blocking_text else {})},
                references=rc4_render_contract.reference_entries(references, {
                    a: {**e, "viewId": e.get("viewId")} for a, e in design_sent.items()}),
                removed=contract_removed, sources=_contract_sources(shot_id), dropped=contract_dropped)
            render_contract["worldExtras"] = world_extras  # the clip's FACTS repeat it word for word
            if vf_on:
                # Slice 5: what the hard checks may ask beyond the facts, from approved records, kept with the picture.
                render_contract["qa"] = rc4_visual_facts.basis(
                    facts=render_contract["facts"], looks=looks, sent=(approved_look or {}).get("sent"),
                    sources=(approved_look or {}).get("looks"), names=None,
                    finishes=rc4_render_contract.finish_words(world_record, fact_gate_rooms),
                    rooms={str(r.get("roomId")): str(r.get("label") or r.get("roomId"))
                           for r in world_record.get("rooms") or []},
                    angle=_shot_angle(direction_doc, shot_id))
        if fact_gate is not None:
            # Fact authority: the list as sent traces to the pictures checked before anything was paid (a crop by its
            # sheet); a picture that does not holds the frame here, with no image call.
            contract_last: list[dict[str, Any]] = []
            if settings.rc4_shot_contract_enabled:
                # Shot contract: the exact text and pictures about to be sent, one last time (two moments for one named
                # person, a door swung against the approved place, an approved person in frame with no picture).
                contract_last = rc4_shot_contract.last_pass(
                    image_request.prompt, shot_id, direction_doc=direction_doc, frame=frame, rooms=fact_gate_rooms,
                    spec=shot_spec, package=built, references=references, approvals=fact_gate.get("approvals"),
                    no_picture=face_hidden | no_expression | edge_no_face, already=fact_gate.get("findings"))
            fact_gate = rc4_fact_gate.with_findings(
                fact_gate, [*fact_gate_notes, *rc4_fact_gate.final_findings(references, fact_gate_approved, shot_id),
                            *contract_last])
            await write_frame({"factGate": fact_gate})
            if fact_gate["status"] == rc4_fact_gate.HELD:
                return await fail("invalid_request", rc4_fact_gate.hold_message(fact_gate))
        # CC-4 (rc4_cast_context_enabled): the approved versions and pictures of the people this draw sends, read before
        # the image call (review M-4), with every hidden face (review L-4: the identity parts' or C-01's).
        cast_context = (await rc4_cast_context_service.for_references(
            runs, project_id, run_id, direction_doc, shot_id, references, "draw",
            face_hidden=face_hidden | no_expression, pins=fact_gate_pins,
            # Phase B review M-1: each person's label as sent; look words only for whom C-06 sent them; a height only for
            # whom the world's SCALE stated one.
            labels=rc4_cast_context_service.labels_sent(references, labels),
            looked=set((approved_look or {}).get("sent") or []),
            heights=rc3_world_model.heights_sent(world.get("plan")) if world_on and world else set())
            if settings.rc4_cast_context_enabled else None)
        await progress.mark(job, "drawing", write_frame)
        started = time.monotonic()
        try:
            image_bytes = await draw_provider(gemini_image_provider, task="keyframe_image").generate_image(image_request, api_key)
            # Audit P2.2 (VIS-24): the model that drew it, at its price.
            call = image_call()
            with ledger_scope(image_ledger(job, draw_provider_id(task="keyframe_image"), task="keyframe_image", call=call)):
                await book_rc3_cost(job, draw_provider_id(task="keyframe_image"), call["costUsd"])
            validate_image_output(image_bytes)
        except Exception as exc:
            logger.exception(f"[RC3-FRAME] {job_id} image call failed")
            # 12-17 (cost ledger): the provider's failed attempts, each with its charged/uncharged status.
            await book_rc3_image_failures(job, draw_provider_id(task="keyframe_image"), task="keyframe_image")
            return await retry_or_fail(
                "provider_error",
                f"{type(exc).__name__}: {exc} (prompt length {len(request_parts['prompt'])})",
                exc,
            )
        latency_ms = int((time.monotonic() - started) * 1000)

        try:
            image_bytes, _ = repair_image_to_aspect_ratio(image_bytes, aspect_ratio)
        except Exception:
            logger.warning(f"[RC3-FRAME] {job_id} aspect-ratio repair failed", exc_info=True)
        close = None
        if settings.rc4_close_look_enabled:
            # Hands and the spots where things meet, enlarged, and put right once, before the picture is stored.
            image_bytes, close = await rc4_close_look_handler.mended(
                job, image_bytes, aspect=aspect_ratio, s3_prefix=f"rc3/{project_id}/{run_id}/qa", name=f"close_{shot_id}_{job_id}",
                must=rc4_close_look.hands_named(direction_doc, shot_id))

        image_key = (
            f"rc3/{project_id}/{run_id}/storyboard/{storyboard_id}/frames/{shot_id}/{job_id}.png"
        )
        try:
            # The picture is paid for and the upload is free: a short network failure never costs a second draw.
            image_url = await completion_guard.upload_with_retry(
                lambda: upload_image(image_bytes, image_key, "image/png"), job_id=job_id, what="the keyframe")
        except Exception as exc:
            # Never a retry of the whole job: that draws, and pays for, the picture again.
            logger.exception(f"[RC3-FRAME] {job_id} drew a picture it could not store")
            return await fail("internal_error", f"The picture was drawn but could not be stored: {exc}")

        if await script_changed_since(runs, project_id, run_id, direction_doc):
            return await fail("invalid_request", SCRIPT_CHANGED_MESSAGE)
        if per_shot_storyboard(storyboard_doc):
            # #1027 S13: a direction shot edit keeps this storyboard current, so only this
            # frame's own text and sheets can void the draw.
            if await frame_inputs_changed(
                runs, project_id, run_id, direction_id, storyboard_id, shot_id,
                inputs_request["prompt"], inputs_request["references"],
            ):
                return await fail("invalid_request", SHOT_INPUTS_CHANGED_MESSAGE)
        elif await direction_changed_since(
            runs, project_id, run_id, direction_id, storyboard_doc.get("directionDigest")
        ):
            return await fail("invalid_request", DIRECTION_CHANGED_MESSAGE)

        # CD-105 F-5a: a roomless shot that shows, or looks through a door into, the far side, which has no picture of
        # its own (no zone view was sent for it): a warning on the frame.
        # Review R-5: only a zone view picked for a shot that shows nothing but the far side is a picture of it.
        # World model: an approved view of the room beyond the doorway, sent as such, is a picture of the far side.
        far_side = (carry["farSide"] if carry and carry["farSide"] and not (carry["farShownOnly"] and any(
            trail.picture(r.get("assetId")).get("source") == rc3_env_trace.ZONE_VIEW
            for r in references if r.get("role") == "background")) and not (world_on and any(
                r.get("world") == "beyond" for r in references)) and not any(
                    r.get("world") == rc3_place_names.NEXT for r in references) else None)
        if fixes:
            # S2-A A3: each carried description read without its momentary state (a record, never an error).
            cd109_trace["transient"] = rc3_step5_request_fixes.dropped()
        previous = await runs.get_frame(*ids) or {}
        # Slice 5: the picture this draw replaces and its check, as read now (a store may hand back a live dict).
        replaced = ({"imageKey": previous.get("imageKey"), "visualFacts": copy.deepcopy(previous.get("visualFacts"))}
                    if vf_on else None)
        history = list(previous.get("history") or [])
        if previous.get("imageKey") and previous["imageKey"] != image_key:
            history.append(rc3_storyboard.history_entry(rc3_storyboard.with_cast_evidence(previous, earlier_cast), cast=True)
                           if settings.rc4_cast_integrity_enabled else rc3_storyboard.history_entry(previous))
        await write_frame(
            {
                "status": "done",
                "imageKey": image_key,
                # Step 6 story audit: who and what this picture was asked to leave for later in the shot.
                **({rc4_clip_story.DRAWN_WITHOUT: rc4_clip_story.drawn_without(comes_later, image_key)}
                   if settings.rc4_story_in_clips_enabled else {}),
                # Fact authority: the picture this gate record passed (``rc4_fact_gate.frame_passed``).
                **({"factGate": {**fact_gate, "imageKey": image_key}} if fact_gate is not None else {}),
                # Slice 4: the render contract this picture was drawn from (``rc4_render_contract.current``).
                **({"renderContract": {**render_contract, "imageKey": image_key}} if render_contract is not None else {}),
                # Stage 5: whether this picture was asked for as approved in Step 4, or why it was not (switch on only).
                **({"approvedPicture": {**approved_check, "imageKey": image_key}} if from_approved else {}),
                # Stage 2F: the positions this picture was drawn from, as the Direction had them when this job read it.
                **rc4_staging_versions.stamp(direction_doc, shot_id, "imageKey", image_key),
                "imageUrl": image_url,
                "imagePrompt": request_parts["prompt"],
                # Evidence (intent rc3-qa-evidence-can-mislead): the whole text the image model got,
                # blocks included, and the model that drew it.
                "sentPrompt": sent_prompt,
                "imageModel": IMAGE_MODEL_USED.get() or getattr(gemini_image_provider, "model_name", None),
                # C-04: the request record of this draw (its ID and whether it was stored), only with its switch on.
                **({"requestRecord": request_record} if request_record is not None else {}),
                # the previous draw's checks moved to history; this draw has none until checked
                **({"visualQa": None} if settings.rc3_evidence_fixes_enabled else {}),
                "stagingBlock": staging,
                # W-1/W-2: how the SET block was placed (the wall, solver or doorway rule, inside or outside).
                **({"roomSet": room_set_how} if room_set_how else {}),
                # C-05: the approved room the SET was built from, or why a read was refused (the seam's None: nothing),
                # every key written and tied to this draw's picture (review C05-R-M1).
                **({"approvedRoom": rc3_approved_rooms.frame_record(approved_room, image_key)} if approved_room else {}),
                # C-07: this draw's pins, every key written and tied to its picture (a clip checks only those).
                **({"renderPins": rc4_render_pins.for_draw(render_pins, image_key)} if render_pins is not None else {}),
                # C-06: whose approved look this draw was sent, and why the others kept today's line; tied to its picture.
                **({"approvedLook": {**approved_look, "imageKey": image_key}} if approved_look is not None else {}),
                **({"castContext": {**cast_context, "imageKey": image_key}} if cast_context is not None else {}),
                # CC-8 (review H-1): the people written for this draw are this picture's.
                **({rc3_storyboard.CAST_IMAGE_KEY: image_key} if settings.rc4_cast_integrity_enabled else {}),
                # CC-10: the previous picture's identity score is cleared; this one's is written once it is scored.
                **({rc4_identity_drift.FIELD: None} if drift_on else {}),
                "qaCorrection": None,
                "redrawnFor": corrections or None,
                # World model: the record, camera, view, references and findings this draw used (switch on only).
                **({"worldModel": world["trace"]} if world is not None else {}),
                "previousShot": previous_shot,
                # R-2: which neighbours a redraw was sent (only with the setting on and a redraw).
                **({"neighbours": neighbours_sent["record"]} if neighbours_sent is not None else {}),
                # Step 6 story audit: the earlier picture of the same people that went along (switch on only).
                **({"seenBefore": (seen_before or {}).get("record"), "objectLooks": object_looks}
                   if settings.rc4_clip_joins_enabled else {}),
                "waitingFor": None,
                "drawnAt": datetime.now(timezone.utc).isoformat(),
                "history": history,
                "costUsd": call["costUsd"] if close is None else round((call["costUsd"] or 0) + close["costUsd"], 6),
                **({"closeLook": close} if close is not None else {}),
                "imageCall": call,
                "latencyMs": latency_ms,
                "error": None,
                # R0.1/R0.2/R0.4 (D8, D11): the configuration this draw ran with, and what it actually used.
                "runConfig": rc3_env_config.run_record(storyboard_doc.get("envConfig")),
                # N-5 (CD-106, switch on only): a failed close-up partner read, recorded on the keyframe.
                # CD-109 (review M2): with its switch on, always written (None after a good read), so a redraw's merge
                # never keeps an earlier draw's error.
                **({"partnersError": (carry or {}).get("partnersError") or None} if cd109 else
                   {"partnersError": carry["partnersError"]} if carry and carry.get("partnersError") else {}),
                "envTrace": _with_cd109(_env_trace(
                    staging_record=rc3_scene_graph.staging_record(staging_status, staging), camera_shadow=camera_shadow,
                    direction_doc=direction_doc, references=references, trail=trail, place_choice=place_choice,
                    place_records=place_records, set_text=set_text, room_set_how=room_set_how, approved_room=approved_room,
                    binding=binding,
                    kept_entries=kept_entries, budget_omitted=budget_omitted, neighbours_sent=neighbours_sent,
                    previous_shot=previous_shot, provider_max=provider_max, anchors=anchors, integrity=integrity,
                    far_side=far_side,
                ), cd109_trace, carry, swing_text),
            }
        )
        fact_redrawn = False
        if vf_on and render_contract is not None:
            # Slice 5: the hard fact checks of this picture against its contract; a calibrated failure redraws it.
            await progress.mark(job, "checking", write_frame)
            fact_redrawn = await rc4_visual_facts_check.check_frame(
                runs=runs, job=job, ids=ids, contract={**render_contract, "imageKey": image_key}, image_key=image_key,
                image_bytes=image_bytes, references=references, images=images, write_frame=write_frame,
                before=replaced)
            outcome["auto_redrawn"] = fact_redrawn
        if not fact_redrawn and settings.rc3_visual_qa_enabled and settings.rc3_scene_graph_enabled:
            await progress.mark(job, "checking", write_frame)
            background = rc3_world_model_service.background_questions(
                direction_doc, world["planRecord"], world["plan"], earlier_view[0] if earlier_view else None,
                aspect_ratio, shot_id) if world and world["ok"] and world.get("planRecord") else []
            outcome["auto_redrawn"] = await _check_frame(
                job, ids, acting_doc, image_bytes, references, images, write_frame,
                cards=cards, place_card=place_card, face_hidden=face_hidden,
                place_record=next(iter(place_records.values()), None),
                **({"no_expression": no_expression} if no_expression else {}),
                handoff_facts=carry, **({"close": close} if close is not None else {}),
                **({"world_questions": asked} if (asked := [*(
                    [*world["questions"], *background] if world and world["ok"] else []), *(rc4_approved_picture.questions(
                        picture, world["plan"], world["planRecord"], rc3_scene_graph.names_for_shot(direction_doc, shot_id),
                        ((shot_spec or {}).get("framing") or {}).get("size"))
                        if picture is not None and world and world["ok"] and world.get("planRecord") else []), *rc4_unseen_face.questions(
                        unseen_faces, {c.get("entityId") for c in (shot_spec or {}).get("visibleCast") or []})])
                   or (world and world["ok"]) else {}),
                **({"earlier_view": earlier_view[1]} if earlier_view and any(
                    rc4_background.EARLIER in q["question"] for q in background) else {}),
                **({"unseen": [*rc3_world_model.out_of_frame(world["planRecord"], world["plan"]), *not_held],
                    "words": rc3_step4_words.shot_of(direction_doc, shot_id),
                    # the same rule, and only where ``compile_frame`` wrote the request ("no face")
                    "detail": bool(plan_on and shot_spec) and rc3_frame_prompt.on_a_detail(shot_spec)}
                   if world and world["ok"] and world.get("planRecord") else
                   {"unseen": [i["name"] for i in comes_later["items"]]} if comes_later["items"] else {}),
            )
        if drift_on and not outcome["auto_redrawn"]:
            # CC-10: the shadow identity drift score of the picture kept. Record only: it never fails, holds or redraws.
            await _score_identity(runs, job, ids, image_key=image_key, image_bytes=image_bytes, references=references,
                                  chosen=identity_refs, face_hidden=face_hidden,
                                  names=rc3_scene_graph.names_for_shot(direction_doc, shot_id), write_frame=write_frame)
        await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
        return {"job_id": job_id, "status": "completed", "image_key": image_key}

    outcome = {"auto_redrawn": False}
    state_unavailable = False
    try:
        await picture_price.use_project_model(project_id)
        # S2-A: A2 and A3 apply to every stamped read of this job (the request and its check) with the switch on.
        with rc3_step5_request_fixes.applied(rc3_step5_request_fixes.enabled(settings),
                                             hands_off=rc3_door_hands_off.enabled(settings)):
            # CC-11 (rc4_record_names_enabled): the age words of one person's pictures at two ages. Off: no read.
            record_names = (await rc4_record_names_service.words_for_run(runs, project_id, run_id)
                            if rc4_record_names_service.enabled(settings) else None)
            with rc4_record_names.use(record_names):
                result = await steps()
    except rc3_scene_graph.StampedGraphError as exc:
        # RC4 SA-P4 P4-C-2: a stamped scene state that cannot be read (no v2 reader, an unwalked scene, a
        # tampered stamp) fails the frame with the runtime's code, never retried. Every stamped read comes
        # before the image call, so nothing was drawn.
        message = f"{STATE_UNAVAILABLE_MESSAGE}: {exc}"
        logger.error(f"[RC3-FRAME] Job {job_id}: {message}", exc_info=True)
        result = await fail(STATE_UNAVAILABLE, message)
        state_unavailable = True
    except Exception as exc:
        logger.exception(f"[RC3-FRAME] Job {job_id} crashed: {exc}")
        result = await fail("internal_error", f"{type(exc).__name__}: {exc}")
    # A frame the check sends back for a redraw carries the chain on (``_auto_redraw``): the next
    # shot waits for the redrawn frame instead of following the one that failed its check.
    if getattr(job, "rc3_chain", False) and settings.rc3_sequential_keyframes_enabled and not outcome["auto_redrawn"]:
        if state_unavailable:
            await _stop_chain(job, runs, job_queue_service, result["error"])
        elif outcome.get("refused"):
            # M-4 review M-a: every later frame of the chain would be refused too; they are failed with the same words.
            await _stop_chain(job, runs, job_queue_service, result["error"], outcome["refused"])
        elif rc4_shot_agreement.enabled(settings) and (broken := rc3_visual_qa.story_broken(
                await _stored_check(runs, ids))):
            # The next shots follow this picture: drawn after one that tells another story, they repeat what is wrong.
            await _stop_chain(job, runs, job_queue_service, CHAIN_STOPPED.format(shot=shot_id, why=broken), CHAIN_STOPPED_CODE)
        else:
            await _start_next_frame(job, runs, job_queue_service)
    return result


async def _score_identity(runs: Any, job: Any, ids: tuple, *, image_key: str, image_bytes: bytes,
                          references: list[dict[str, Any]], chosen: dict[str, dict[str, Any]],
                          face_hidden: set[str], names: dict[str, str], write_frame: Any) -> None:
    """CC-10: score the kept picture and write its ``identityScore``. Never raises: the keyframe is done either way."""
    try:
        from app.services import rc4_identity_drift as rc4_identity_drift_service

        score = await rc4_identity_drift_service.score_frame(
            runs, job, ids[0], image_key=image_key, image_bytes=image_bytes, references=references, chosen=chosen,
            face_hidden=face_hidden, names=names)
        await write_frame({rc4_identity_drift.FIELD: score})
    except Exception:  # noqa: BLE001 - a shadow metric never fails the keyframe
        logger.warning(f"[RC3-FRAME] {getattr(job, 'id', '')}: the identity drift score was not recorded", exc_info=True)


async def _run_doc(runs: Any, project_id: str, run_id: str) -> dict[str, Any]:
    """The run (for its script's scene places); {} when it cannot be read, so the binding is recorded as unknown."""
    try:
        return await runs.get_run(project_id, run_id) or {}
    except Exception:  # noqa: BLE001 - fail-open: the binding guard then cannot refuse on a place it cannot see
        logger.warning(f"[RC3-FRAME] could not read run {run_id}", exc_info=True)
        return {}


def _provider_max() -> int:
    """The image model's reference maximum, from its own constraints (10 when it does not say)."""
    constraints = getattr(gemini_image_provider, "get_constraints", None)
    try:
        return int(constraints().max_reference_images) if callable(constraints) else 10
    except Exception:  # noqa: BLE001 - a provider double without constraints
        return 10


def _env_trace(*, staging_record: dict[str, Any], camera_shadow: dict[str, Any] | None,
               direction_doc: dict[str, Any], references: list[dict[str, Any]], trail: Any,
               place_choice: dict[str, Any], place_records: dict[str, dict[str, Any]], set_text: str | None,
               room_set_how: dict[str, Any] | None, binding: dict[str, Any], kept_entries: list[dict[str, Any]],
               approved_room: dict[str, Any] | None,
               budget_omitted: list[dict[str, Any]], neighbours_sent: dict[str, Any] | None,
               previous_shot: dict[str, Any] | None, provider_max: int, anchors: int, integrity: bool,
               far_side: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """R0.1/R0.2/R0.4: the keyframe's ``envTrace``; a failure to build it is recorded, never raised. ``far_side``
    (CD-105 F-5a): the doors whose far side the shot shows with no picture of it."""
    try:
        sources = direction_doc.get("assetSources") or {}
        backgrounds = [
            rc3_env_trace.background_entry(
                a, sources.get(a), scene_place=binding.get("place"),
                record_info=rc3_env_trace.record_info(place_records.get(a), (sources.get(a) or {}).get("imageRef")),
                picture=trail.picture(a, place_choice.get(a) if place_choice else None),
            )
            for a in dict.fromkeys(r.get("assetId") for r in references if r.get("role") == "background")
        ]
        set_kind = None
        if set_text:
            set_kind = ("outside" if (room_set_how or {}).get("outside") else "placed") if room_set_how else "plain"
        set_asset = next(iter(place_records), None)
        set_record = ({"recordAssetId": set_asset, "recordVersion": (place_records.get(set_asset) or {}).get("version")}
                      if set_asset else None)
        if set_text and (approved_room or {}).get("roomKey"):
            # C-05: the SET came from the approved room.
            set_kind = "approved"
            set_record = {"recordAssetId": approved_room["assetId"], "roomKey": approved_room["roomKey"],
                          "roomVersion": approved_room["version"]}
        sent = list(kept_entries)
        record = (neighbours_sent or {}).get("record") or {}
        for kind, side in ((rc3_reference_budget.NEIGHBOUR_BEFORE, "before"), (rc3_reference_budget.NEIGHBOUR_AFTER, "after")):
            if record.get(side):
                sent.append(rc3_reference_budget.continuity_entry(
                    kind, record[side].get("shotId"), record[side].get("imageKey"),
                    "continuity" if side == "before" else "next_shot"))
        if previous_shot:
            sent.append(rc3_reference_budget.continuity_entry(
                rc3_reference_budget.PREVIOUS_SHOT, previous_shot.get("shotId"), previous_shot.get("imageKey"),
                "continuity"))
        return rc3_env_trace.frame_trace(
            staging=staging_record,
            camera_shadow=camera_shadow,
            backgrounds=backgrounds,
            set_kind=set_kind,
            set_record=set_record,
            binding=binding,
            references=rc3_reference_budget.record(
                IMAGE_MODEL_USED.get() or getattr(gemini_image_provider, "model_name", None), provider_max, anchors,
                sent, budget_omitted, integrity),
            far_side=far_side,
        )
    except Exception as exc:  # noqa: BLE001 - a record never fails a draw
        logger.warning("[RC3-FRAME] could not build the environment trace", exc_info=True)
        return {"schema": rc3_env_trace.SCHEMA, "error": f"{type(exc).__name__}: {exc}"[:300]}


def _with_cd109(trace: dict[str, Any], record: dict[str, Any] | None,
                carry: dict[str, Any] | None, swing_text: str | None = None) -> dict[str, Any]:
    """CD-109: the keyframe's ``envTrace`` with what the request fixes did (``cd109``: the edge partners, the interior
    picture demoted or left out, the threshold, the doors' swing and ``swingUnknown``, the staged doors with none) and,
    E, the warning ``DOOR_SWING_UNKNOWN`` when a door the shot stages open, ajar or moving has no hinge or swing printed
    for it (review L4: per door) in ``swing_text`` (the approved room's SET block printed with swings; None: none was).
    ``record`` None (the switch off): ``trace`` as it is."""
    if record is None or not isinstance(trace, dict):
        return trace
    unknown = rc3_handoff_carry.doors_swing_unknown(carry, swing_text)
    out = {**trace, "cd109": {k: v for k, v in {**record, "swingUnknown": unknown}.items() if v}}
    if unknown:
        out["warnings"] = [*(trace.get("warnings") or []), rc3_handoff_carry.DOOR_SWING_UNKNOWN]
    return out


def _outside_picture(references: list[dict[str, Any]], carry: dict[str, Any] | None, threshold: dict[str, Any] | None,
                     trail: Any, fixes: tuple[dict[str, Any], dict[str, Any]] | None = None,
                     ) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """CD-109 C/D: the place's interior picture (the first background, unless it is a zone view picked for the shot)
    in a shot whose camera or zone is beyond the place: left out when the frame sees only the far side, else optional
    and labelled as the room behind the door (``rc3_handoff_carry.outside_picture``); at a threshold (D), optional and
    labelled for the door's and entryway's look. S2-A A1 (``fixes``: the place records and the place set's choice, by
    background asset ID): a camera inside at the door looking out, optional and labelled for the door's look from
    inside, or left out when the picture does not show the door (``rc3_step5_request_fixes.looking_out_picture``).
    Returns the references and what was done (None: nothing)."""
    action = rc3_handoff_carry.outside_picture(carry)
    reason = ("camera_outside" if ((carry or {}).get("set") or {}).get("camera") else "zone_beyond") if action else None
    if action is None and threshold:
        action, reason = rc3_handoff_carry.DEMOTED, "threshold"
    background = next((r for r in references if r.get("role") == "background"), None)
    if action is None and fixes is not None and background is not None:
        asset_id = background.get("assetId")
        action = rc3_step5_request_fixes.looking_out_picture(carry, fixes[0].get(asset_id), fixes[1].get(asset_id))
        reason = rc3_step5_request_fixes.LOOKING_OUT
    if action is None:
        return references, None
    if background is None:
        return references, None
    if trail.picture(background.get("assetId")).get("source") == rc3_env_trace.ZONE_VIEW:
        return references, {"action": "kept", "assetId": background.get("assetId"), "reason": "zone_view"}
    record = {"action": action, "assetId": background.get("assetId"), "reason": reason}
    if action == rc3_handoff_carry.OMITTED:
        return [r for r in references if r is not background], record
    label = (rc3_handoff_carry.THRESHOLD_PICTURE if reason == "threshold" else
             rc3_step5_request_fixes.LOOKING_OUT_PICTURE if reason == rc3_step5_request_fixes.LOOKING_OUT else
             rc3_handoff_carry.BEHIND_DOOR)
    return [{**r, rc3_reference_budget.BEHIND_DOOR_MARK: True, "name": label} if r is background else r
            for r in references], record


def _shot_angle(direction_doc: dict[str, Any], shot_id: str) -> str | None:
    """Slice 5: the Direction's camera angle of the shot (staging's), as the world model reads it; None when unread."""
    try:
        inputs = rc3_world_model.shot_inputs(direction_doc, shot_id)
    except Exception:  # noqa: BLE001 - a stamped read that fails was already met by the draw; no angle is no limit word
        return None
    return ((inputs or {}).get("camera") or {}).get("angle")


def _anchorable(prior: dict[str, Any]) -> bool:
    """Audit P1.2 (VIS-17/20): a previous frame anchors the next shot only when the PD approved it
    or it did not fail a hard check; a drifted frame would carry its drift forward."""
    approval = prior.get("approval") or {}
    if approval and approval.get("imageKey") == prior.get("imageKey"):
        return True
    return (prior.get("visualQa") or {}).get("level") != "hard"


async def _check_frame(
    job: Any,
    ids: tuple,
    direction_doc: dict[str, Any],
    image_bytes: bytes,
    references: list[dict[str, Any]],
    images: list[bytes],
    write_frame: Any,
    cards: dict[str, dict[str, Any]] | None = None,
    place_card: dict[str, Any] | None = None,
    face_hidden: set[str] | None = None,
    place_record: dict[str, Any] | None = None,
    no_expression: set[str] | None = None,
    handoff_facts: dict[str, Any] | None = None,
    world_questions: list[dict[str, Any]] | None = None,
    unseen: list[str] | None = None,
    words: dict[str, Any] | None = None,
    earlier_view: bytes | None = None,
    close: dict[str, Any] | None = None,
    detail: bool = False,
) -> bool:
    """Batch 6 (warn-only): check the drawn keyframe against the plan; fail-open. True when the check
    queued an automatic redraw of this frame. ``handoff_facts`` (CD-105 F-8): each person's side of the door is asked
    in a split shot, and a shot beyond the place is not asked about the interior. ``detail``: the request asked for a part
    of someone and no face, so what only a face shows is not asked (``rc3_visual_qa.for_a_detail``)."""
    project_id, run_id, _, _, shot_id = ids
    try:
        # Intent rc3-keyframe-strays-from-the-plan: the background the frame was drawn from goes to
        # the check too, so it can see a door or furniture the place does not have (QA Q2's SH012
        # passed with a second door, the check having seen only the character sheets).
        background = next(
            ((r, img) for r, img in zip(references, images[: len(references)], strict=False)
             if r.get("role") == "background" and r.get("world") != "guide"),  # world model: never the flat guide
            None,
        ) if settings.rc3_keyframe_fixes_enabled else None
        background_label = f"background: {background[0].get('name') or background[0].get('assetId')}" if background else None
        # D-04 (S3-316): with its switch on, questions from each character's approved Step 3 record (warn-only).
        record_looks, record_read = await rc3_visual_qa_check.record_looks(
            get_rc3_run_service, project_id, run_id, direction_doc, shot_id, job_id=job.id)
        items = rc3_visual_qa.keyframe_checklist(
            direction_doc, shot_id, conditions=settings.rc3_continuity_fixes_enabled,
            lasting=settings.rc3_world_checks_enabled,
            abilities=settings.rc3_abilities_enabled,
            sheet_look=settings.rc3_sheet_look_enabled,
            keyframe_fixes=settings.rc3_keyframe_fixes_enabled,
            sheet_ids={
                str(r.get("assetId") or "").split(":", 1)[-1]
                for r in references
                if str(r.get("assetId") or "").startswith("CHAR:")
            },
            background=background_label,
            cards=cards,
            place_card=place_card,
            face_hidden=face_hidden,
            place_record=place_record,
            structured=settings.rc3_qa_calibration_enabled,
            **({"no_expression": no_expression} if no_expression else {}),
            **({"record_looks": record_looks} if record_looks else {}),
        )
        items = rc3_handoff_carry.checklist(items, handoff_facts)  # CD-105 F-8; no facts: the items as they are
        if world_questions or unseen:
            items = rc3_world_model_service.qa_items(items, world_questions, unseen, words)  # world model: layout and size, soft
        if items and settings.rc4_story_in_clips_enabled:
            items = rc4_approved_acting.questions(items, direction_doc, shot_id, first=True)
        if detail:  # last: what a frame with no face cannot answer is asked by nothing above either
            items = rc3_visual_qa.for_a_detail(items)
        if not items:
            await write_frame({"visualQa": None})
            return False
        if settings.rc3_place_plan_enabled:
            items = rc3_visual_qa.with_effect_marks(items)
            if cards is not None or rc3_visual_qa.cast_names(direction_doc, shot_id):
                items = rc3_visual_qa.with_natural(items)
        names = rc3_visual_qa.cast_names(direction_doc, shot_id)
        sheets = rc3_visual_qa_check.sheet_references(references, images[: len(references)], names)
        if background:
            sheets.append((background_label, background[1]))
        if earlier_view:
            sheets.append((rc4_background.EARLIER, earlier_view))
        # CC-4 slice 3: the cast context of the record questions, before the check is called (None: switch off).
        qa_cast = await rc3_visual_qa_check.record_cast(get_rc3_run_service, project_id, run_id, record_read, items)
        result = await rc3_visual_qa_check.run_check(
            job=job,
            media="keyframe",
            items=items,
            target=(image_bytes, rc3_visual_qa.image_mime(image_bytes)),
            sheets=sheets,
            s3_prefix=f"rc3/{project_id}/{run_id}/qa",
            file_name=f"keyframe_{shot_id}_{job.id}.json",
            **rc3_visual_qa_check.record_fields(record_read, items, **({"cast": qa_cast} if qa_cast else {})),
        )
        result = rc4_close_look.with_findings(result, close)
        await write_frame({"visualQa": result})
        return await _auto_redraw(job, ids, result, write_frame)
    except Exception:
        logger.warning(f"[RC3-FRAME] {job.id} visual check failed", exc_info=True)
        return False


async def _auto_redraw(job: Any, ids: tuple, check: dict[str, Any], write_frame: Any) -> bool:
    """Batch 15: redraw once, with the corrections, when a calibrated kind failed hard. True when
    queued. A chained frame passes its chain to the redraw (intent rc3-keyframes-drift-from-their-sheets),
    so the next shot follows the redrawn frame."""
    blocking = rc3_visual_qa.blocking_findings(check, await rc3_visual_qa_check.acting_kinds(),
        guard=get_settings().rc4_qa_story_severity_enabled)
    if not blocking:
        return False
    corrections = [f["correction"] for f in blocking]
    auto_redraw = None
    if rc4_visual_facts_check.enabled():
        # Slice 5 (review 3): one count of automatic redraws across both checks. Batch 6 redraws only below the fact
        # check's limit, and its job is marked automatic so the fact check counts it.
        runs = get_rc3_run_service()
        frame = await runs.get_frame(*ids) or {}
        if rc4_visual_facts.attempt_of(frame, True) > int(settings.rc4_visual_facts_max_redraws):
            return False
        auto_redraw = {"of": job.id, "corrections": corrections}
    if settings.rc3_qa_calibration_enabled:
        # Audit P2.3 (PERF-13): one automatic redraw per draw the PD asked for, decided by the job.
        if getattr(job, "rc3_auto_redraw_of", None):
            return False
        auto_redraw = {"of": job.id, "corrections": corrections}
    else:
        runs = get_rc3_run_service()
        frame = await runs.get_frame(*ids) or {}
        if (frame.get("autoRedraws") or 0) >= 1:
            return False
        await write_frame({"qaCorrection": corrections, "autoRedraws": 1})
    project_id, run_id, direction_id, storyboard_id, shot_id = ids
    request = Rc3FrameJobSubmitRequest(
        project_id=project_id,
        run_id=run_id,
        direction_id=direction_id,
        storyboard_id=storyboard_id,
        shot_id=shot_id,
        chain=bool(getattr(job, "rc3_chain", False)),
        redraw_following=bool(getattr(job, "rc3_chain_redraw", False)),
    )
    queue = get_job_queue_service()
    if auto_redraw:
        next_job = await queue.create_rc3_frame_job(request, job.user_id, auto_redraw=auto_redraw)
    else:
        next_job = await queue.create_rc3_frame_job(request, job.user_id)
    from app.services import rc3_keyframe_start as keyframes

    # Not queued: the frame keeps the picture it has, and the chain goes on.
    return await keyframes.enqueue_or_end(queue, get_rc3_run_service(), ids[:4], shot_id, next_job.id, enqueue_frame) is None


async def _identity_records(runs: Any, project_id: str) -> dict[str, dict[str, Any]]:
    """Audit P1.3: the project's identity records; {} when they cannot be read (fail-open)."""
    try:
        return await rc4_identity_records.read(runs, project_id)  # Phase B review L-7: once per job
    except Exception:
        logger.warning(f"[RC3-FRAME] could not read the identity records of {project_id}", exc_info=True)
        return {}


def _entity(asset_id: Any) -> str:
    return str(asset_id or "").split(":", 1)[-1]


async def _cards(
    job: Any, runs: Any, project_id: str, direction_doc: dict[str, Any], references: list[dict[str, Any]],
    images: list[bytes], cast: dict[str, str],
) -> tuple[dict[str, dict[str, Any]], dict[str, Any] | None]:
    """Intent rc3-keyframes-drift-from-their-sheets: the cards of this frame's character sheets (by
    entity id) and of its background, read once per image and cached. Fail-open: a missing card
    leaves the frame as it was."""
    described = rc3_scene_graph.sheet_descriptions(direction_doc)
    notes = {a.get("asset_id"): a.get("description") or "" for a in direction_doc.get("assets") or []}
    cards: dict[str, dict[str, Any]] = {}
    place_card = None
    for reference, image in zip(references, images[: len(references)], strict=False):
        entity = _entity(reference.get("assetId"))
        try:
            if reference.get("role") == "sheet" and entity in cast and reference.get("crop") != "face":
                card = await rc3_sheet_cards_service.card_for(
                    runs, job, project_id, rc3_sheet_cards.CHARACTER, cast[entity], described.get(entity) or "",
                    reference["imageRef"], image,
                )
                if card:
                    cards[entity] = card
            elif reference.get("role") == "background" and place_card is None and not reference.get("world"):
                # World model: a crop or a layout guide made for this draw has no card (and must never cost a read).
                place_card = await rc3_sheet_cards_service.card_for(
                    runs, job, project_id, rc3_sheet_cards.BACKGROUND, reference.get("name") or entity,
                    notes.get(reference.get("assetId")) or "", reference["imageRef"], image,
                )
        except Exception:
            logger.warning(f"[RC3-FRAME] {job.id} could not read the card of {entity}", exc_info=True)
    return cards, place_card


async def enqueue_frame(job_id: str) -> None:
    from app.workers.tasks import process_rc3_frame_job

    await process_rc3_frame_job.kiq(job_id)


async def go_on_after_frame(job_id: str) -> None:
    """The chain after a frame whose picture was stored by a run that ended before it could go on."""
    queue = get_job_queue_service()
    job = await queue.get_job(job_id)
    if job is not None and getattr(job, "rc3_chain", False) and settings.rc3_sequential_keyframes_enabled:
        await _start_next_frame(job, get_rc3_run_service(), queue)


async def _start_next_frame(job: Any, runs: Any, job_queue_service: Any) -> None:
    """Batch 3: queue the next shot of this frame's scene, drawn or failed alike, so a failure
    never stalls the scene.

    A first drawing queues only the shots a person started and that wait their turn (``waitingFor: previous_shot``,
    ``rc3_keyframe_start``). It passes over the others: a shot that has its picture, one held by its facts, one nobody
    asked to draw, and one being drawn on its own. Shots another chain is at or will come to are left to that one; it
    stops there unless shots further on are nobody's.

    A redraw chain (``rc3_chain_redraw``, intent rc3-redraws-run-out-of-order) redraws a next frame
    that is done too, so "redraw from here" goes down the scene one shot at a time, each drawn from
    the new frame before it. QA Q2's PD clicked Redraw on each shot in turn, before the one before it
    had finished, and every frame was drawn with no previous shot to follow. It passes over a held shot too, draws no
    shot nobody asked for (``keyframes.takes``), and ends with its scene, as the button says."""
    from app.services import rc3_keyframe_start as keyframes

    ids = (job.project_id, job.rc3_run_id or "", job.rc3_direction_id or "")
    redraw = bool(getattr(job, "rc3_chain_redraw", False))
    try:
        direction = (await runs.get_direction(*ids) or {}).get("direction")
        shot_id, seen, others = job.rc3_shot_id, {job.rc3_shot_id}, set()
        while True:
            after = keyframes.follower(direction, shot_id, redraw)
            if not after or after in seen:
                return
            seen.add(after)
            shot_id = after
            existing = await runs.get_frame(*ids, job.rc3_storyboard_id, after) or {}
            live = await keyframes.live_job(job_queue_service, existing)
            if live is not None and getattr(live, "rc3_chain", False):
                others |= {after, *keyframes.path(direction, after, bool(getattr(live, "rc3_chain_redraw", False)))}
            if live is not None or after in others or not keyframes.takes(existing, redraw):
                continue
            try:
                await keyframes.refuse_held(runs, *ids, job.rc3_storyboard_id, after)
                next_job = await job_queue_service.create_rc3_frame_job(
                    Rc3FrameJobSubmitRequest(
                        project_id=job.project_id,
                        run_id=job.rc3_run_id,
                        direction_id=job.rc3_direction_id,
                        storyboard_id=job.rc3_storyboard_id,
                        shot_id=after,
                        chain=True,
                        redraw_following=redraw,
                        only_undrawn=not redraw,
                    ),
                    job.user_id,
                )
            except Rc3StoryboardRefused as refused:
                if refused.reason not in keyframes.SHOT_REASONS:
                    raise
                # Only this shot cannot be drawn (its facts are held, or its text changed): it says why, the rest go on.
                logger.info(f"[RC3-FRAME] the chain passes over shot {after}: {refused}")
                board = (*ids, job.rc3_storyboard_id)
                if refused.reason == "shot_held":
                    await keyframes.hold(runs, board, after, existing.get("order") or 0, None, existing.get("jobId"))
                elif refused.reason != "frame_drawn":
                    # A shot that has its picture keeps it: only the redraw was refused.
                    await keyframes.refuse_waiting(runs, board, after, str(refused), existing.get("jobId"))
                continue
            if await keyframes.enqueue_or_end(job_queue_service, runs, (*ids, job.rc3_storyboard_id), after, next_job.id,
                                              enqueue_frame) is None:
                return
    except Exception:
        logger.exception(f"[RC3-FRAME] could not start the frame after shot {job.rc3_shot_id}")


CHAIN_STOPPED_CODE = "previous_shot_wrong"
CHAIN_STOPPED = ("Not drawn and not charged: the picture of {shot} before it still fails its check ({why}). Redraw or correct "
                 "that picture, or keep it as it is, and then start the pictures that are left.")


async def _stored_check(runs: Any, ids: tuple) -> dict[str, Any] | None:
    """The check of the picture just drawn, as stored; None when it cannot be read (the chain then goes on)."""
    try:
        return (await runs.get_frame(*ids) or {}).get("visualQa")
    except Exception:  # noqa: BLE001 - as the chain itself: it never fails a drawn picture
        logger.warning("[RC3-FRAME] the stored check of %s could not be read", ids[-1], exc_info=True)
        return None


async def _stop_chain(job: Any, runs: Any, job_queue_service: Any, message: str, error_code: str | None = None) -> None:
    """RC4 SA-P4 P4-C-2 (owner decision QPC2-2): a stamped scene state this frame could not read stops its chain.
    Nothing more is queued. Along the path the chain would have taken through the rest of the scene, each frame still
    waiting for the shot before it and held by no live job (``_claim_frame``'s rule: a missing or finished job holds
    nothing) is failed with the same message, so the chain's end is visible. Everything else is left as it is: a
    frame drawn, being drawn or held by a live job, the shots before this one, other scenes. The walk ends where the
    chain would have: at a frame being drawn or held by a live job. Like the chain, it goes on past a drawn frame and a
    frame held by its facts, leaving both as they are. Fail-open, as ``_start_next_frame``. Phase B review M-4 (M-a): a frame CC-3 refused stops its
    chain the same way, each failed frame given ``error_code`` (``step3_changed``) for the page's words."""
    ids = (job.project_id, job.rc3_run_id or "", job.rc3_direction_id or "")
    try:
        direction = (await runs.get_direction(*ids) or {}).get("direction")
        shot_id, seen = job.rc3_shot_id, {job.rc3_shot_id}
        while True:
            if settings.rc3_world_model_enabled:
                after = rc3_world_model.chain_next(direction, shot_id)
            else:
                _, after = rc3_storyboard.scene_neighbours(direction, shot_id)
            if not after or after in seen:
                return
            seen.add(after)
            frame = await runs.get_frame(*ids, job.rc3_storyboard_id, after) or {}
            holder = None
            if JobQueueService.frame_holder(frame, job.id):
                held = await job_queue_service.get_job(frame["jobId"])
                holder = {"status": getattr(held.status, "value", held.status)} if held else None
            if frame.get("status") == "drawing" or JobQueueService.frame_is_held(frame, holder, job.id):
                return
            if frame.get("status") == "queued" and frame.get("waitingFor") == "previous_shot":
                await runs.upsert_frame(*ids, job.rc3_storyboard_id, after, {
                    "status": "failed", "error": message, **({"errorCode": error_code} if error_code else {})})
            shot_id = after
    except Exception:
        logger.exception(f"[RC3-FRAME] could not stop the chain after shot {job.rc3_shot_id}")
