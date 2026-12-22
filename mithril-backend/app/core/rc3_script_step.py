"""#1078 S1, S2, S6: the RC3 script step (01 story understanding, 02 adaptation) as plain functions.

``prepare``, ``understand`` and ``adapt`` hold the logic that used to sit inside the worker's handler
(``app/workers/handlers/rc3_script_generation.py``). They do no Firestore, S3 or job-queue I/O and read no settings:
the switches come in as ``ScriptSwitches`` and the model comes in as ``ask``. The worker's ``ask`` records, books
credits and uploads to S3; the eval's ``ask`` calls Gemini and keeps the reply locally. Both run this one code.

Each result's ``fields`` is the dict of run doc fields the handler writes at that point, with the same keys in the same
order. The handler decides when to write them, and keeps the cancellation check and the progress marks between the
functions.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from app.core import (
    rc3_fidelity,
    rc3_scene_text,
    rc3_script,
    rc3_source_version,
)
from app.core.rc3_switches import ScriptSwitches

if TYPE_CHECKING:
    # Only a type here: the step imports no service at load time (tests/test_rc3_script_step.py); the plan's readers
    # are imported where a plan is present.
    from app.services.rc4_narrative.schema import NarrativePlan

logger = logging.getLogger(__name__)

# ask(template, stage, schema_name, file_name, payload) -> the schema-valid reply; raises RunStoppedError on failure.
Ask = Callable[[Any, str, str, str, dict[str, Any]], Awaitable[dict[str, Any]]]
# Stream B: with a narrative plan, 02's ask is also given ``schema=`` and ``validator=`` (the package schema plus the
# optional scene tag field, ``rc4_narrative.scene_tags``); without one it is called exactly as above.

STORY_STAGE = ("rc3_story_understanding", "story", "01_story_understanding.json")
SCRIPT_STAGE = ("rc3_adaptation_script", "adaptation", "02_adaptation_script.json")


@dataclass(frozen=True)
class PlaceInputs:
    """What the place remap reads (audit P2.5): the project's other runs (this one left out), this run's text record,
    and the place IDs with a sheet."""

    earlier_runs: list[dict[str, Any]]
    current_run: dict[str, Any]
    sheet_ids: set[str]


@dataclass(frozen=True)
class ScriptInputs:
    text: str
    s3_key: str | None
    brief: dict[str, Any]  # the job's brief, before the voice-over override (``prepare`` applies it)
    glossary: list[Any]
    fidelity_contract: dict[str, Any] | None
    fidelity_skipped: dict[str, Any] | None
    canon: list[dict[str, Any]]
    previous_state: dict[str, Any] | None
    place: PlaceInputs | None  # None: no remap reads (series assets off, or the reads failed)
    story_template: Any
    script_template: Any
    provider_id: str
    model: str
    switches: ScriptSwitches
    # Stream B (rc4_narrative_plan_enabled): the checked narrative plan 02 follows, or None. The handler sets it (and the
    # matching 02 template) only when the switch is on and the analysis produced a plan; None is the switch-off request.
    narrative_plan: NarrativePlan | None = None
    # RLM PoC P2-12: the analyzer's verified facts for 01 and 02 (templates with their rule block); empty when off.
    source_facts: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class Prepared:
    paragraphs: list[dict[str, str]]
    split_mode: str
    brief: dict[str, Any]  # after the voice-over override
    item_refs: Any
    canon_input: dict[str, Any]
    fields: dict[str, Any]  # source.* and sourceItemRefs
    brief_fields: dict[str, Any] = field(default_factory=dict)  # brief and briefOverrides, when overridden


@dataclass(frozen=True)
class Understood:
    blocked: bool
    fields: dict[str, Any]  # written right after 01
    story_pack: dict[str, Any] | None = None  # after the place remap
    remap_fields: dict[str, Any] = field(default_factory=dict)  # a second write, only when the remap changed something


@dataclass(frozen=True)
class Adapted:
    blocked: bool
    fields: dict[str, Any]  # the last write
    check_errors: list[str] = field(default_factory=list)
    script_digest: str | None = None


def prepare(inputs: ScriptInputs) -> Prepared:
    """Paragraphs, item refs, the brief this run uses, and the source fields the run doc gets before 01."""
    switches = inputs.switches
    split_mode = rc3_script.PARAGRAPH_SPLIT_LINE if switches.line_paragraphs else rc3_script.PARAGRAPH_SPLIT_BLANK
    paragraphs = rc3_script.split_paragraphs(inputs.text, split_mode)
    brief = inputs.brief or {}
    brief_fields: dict[str, Any] = {}
    if brief.get("allow_voiceover") and not rc3_script.voiceover_allowed(brief, switches.voiceover):
        # Audio V6: narration is an optional choice per run, only where the feature is on.
        brief = {**brief, "allow_voiceover": False}
        # Audit F10c: the run's brief is what edits, Direction and the storyboard read later, so it says what this
        # run used; the request is kept beside it.
        brief_fields = {"brief": brief, "briefOverrides": {"allow_voiceover": {"asked": True, "used": False}}}
    item_refs = rc3_script.item_refs_by_paragraph(paragraphs, inputs.glossary, include_names=switches.span_tagging)
    fields = {
        "source.s3Key": inputs.s3_key,
        "source.paragraphCount": len(paragraphs),
        # The rule the source was cut with; the edit route re-splits with the same one.
        "source.paragraphSplit": split_mode,
        # Audit F5: the glossary the run was made with, so a later glossary change shows the run as outdated.
        "source.glossaryDigest": rc3_source_version.glossary_digest(inputs.glossary),
        # #999: which glossary items each paragraph tags, so the sheets step and the direction job never re-split.
        "sourceItemRefs": item_refs,
    }
    return Prepared(
        paragraphs=paragraphs,
        split_mode=split_mode,
        brief=brief,
        item_refs=item_refs,
        canon_input={"series_canon": inputs.canon} if inputs.canon else {},
        fields=fields,
        brief_fields=brief_fields,
    )


def _remap_places(
    place: PlaceInputs, glossary: Any, story_pack: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Audit P2.5: map new place IDs back onto earlier runs' IDs that have a sheet. ``(story pack, fields to write)``."""
    from app.core import rc3_place_remap

    earlier = place.earlier_runs
    glossary_ids = {e["id"] for e in rc3_script.glossary_entries(glossary) if str(e.get("type")).upper() == "LOCATION"}
    known = rc3_place_remap.known_places(earlier, place.sheet_ids)
    same_text = rc3_place_remap.known_places(rc3_place_remap.same_text_runs(earlier, place.current_run), place.sheet_ids)
    repairs, unsure = rc3_place_remap.plan(story_pack, known, glossary_ids, source_known=same_text)
    if not repairs and not unsure:
        return story_pack, {}
    remapped = rc3_place_remap.apply(story_pack, repairs)
    return remapped, {"storyPack": remapped, "placeIdRepairs": repairs, "placeIdQueue": unsure}


async def understand(inputs: ScriptInputs, prepared: Prepared, ask: Ask) -> Understood:
    """01 through ``ask``; blocked stops the run; else the place remap on the data passed in."""
    stage, schema_name, file_name = STORY_STAGE
    reply = await ask(
        inputs.story_template,
        stage,
        schema_name,
        file_name,
        {
            "brief": prepared.brief,
            "source_bundle": rc3_script.build_source_bundle(prepared.paragraphs, inputs.glossary),
            "previous_state": inputs.previous_state,
            **({"source_facts": inputs.source_facts} if inputs.source_facts else {}),
            **prepared.canon_input,
        },
    )
    if reply["status"] == "blocked":
        return Understood(blocked=True, fields={"status": "blocked", "storyIssues": reply["issues"]})

    story_pack = reply["payload"]
    fields = {"storyPack": story_pack, "storyIssues": reply["issues"]}
    remap_fields: dict[str, Any] = {}
    if inputs.switches.series_assets and inputs.place is not None:
        # Audit P2.5 (SER-01/02): a rerun keeps the place IDs that already have sheets. Fail-open.
        try:
            story_pack, remap_fields = _remap_places(inputs.place, inputs.glossary, story_pack)
        except Exception:
            logger.warning("[RC3-SCRIPT] place ID remap skipped", exc_info=True)
    return Understood(blocked=False, fields=fields, story_pack=story_pack, remap_fields=remap_fields)


async def _source_checks(
    inputs: ScriptInputs,
    prepared: Prepared,
    story_pack: dict[str, Any],
    script: dict[str, Any] | None,
    script_digest: str | None = None,
) -> dict[str, Any]:
    """Audit RC3-06 / RC3-13: ``{"sourceChecks": …}``, the StoryPack and the script checked against the source.

    Warn-only and fail-open. Empty when the source checks are off, or when the check itself fails. Stamped with the
    script's digest and the glossary's. Runs in a thread: the check is pure Python and takes up to about a second on
    a long episode. F1-02: with ``adaptation_rules`` also on, the check adds the adaptation rules, given the fidelity
    contract that applies to the run.
    """
    if not inputs.switches.source_checks:
        return {}
    try:
        from app.core import rc3_source_checks

        rules = (
            {"adaptation_rules": True, "contract": inputs.fidelity_contract}
            if inputs.switches.adaptation_rules
            else {}
        )
        result = await asyncio.to_thread(
            rc3_source_checks.check, story_pack, script, prepared.paragraphs, inputs.glossary, prepared.brief, **rules
        )
        return {"sourceChecks": rc3_source_checks.stamp(result, script_digest, inputs.glossary)}
    except Exception:
        logger.warning("[RC3-SCRIPT] source checks failed; the run goes on without them", exc_info=True)
        return {}


def _plan_view(plan: NarrativePlan) -> dict[str, Any]:
    from app.services.rc4_narrative.prompt_view import script_view

    return script_view(plan)


def _with_plan_events(contract: dict[str, Any], plan: NarrativePlan) -> dict[str, Any]:
    """Stream B: the critical on-screen beats' StoryPack events join ``required_events`` (02's own keep-this rule), after
    any the contract already names."""
    from app.services.rc4_narrative.prompt_view import required_event_ids

    present = list(contract.get("required_events") or [])
    extra = [e for e in required_event_ids(plan, list(contract.get("event_ids") or [])) if e not in present]
    return {**contract, "required_events": present + extra} if extra else contract


def _tagged_call(provider_id: str) -> dict[str, Any]:
    """Stream B: 02's schema with the optional scene tag field, and the check that sets the tags aside."""
    from app.services.rc4_narrative.scene_tags import tagged_schema, validate_tagged

    return {"schema": tagged_schema(provider_id), "validator": validate_tagged}


def _pop_scene_tags(script: Any) -> dict[str, list[str]]:
    from app.services.rc4_narrative.scene_tags import pop_tags

    return pop_tags(script)


def _narrative_check(
    plan: NarrativePlan,
    script: dict[str, Any],
    brief: dict[str, Any],
    digest: str,
    scene_tags: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """Stream B: ``{"narrativeCheck": …}``, the script against its plan (warn-only). Fail-open: {} when it raises."""
    try:
        from app.services.rc4_narrative.post_check import check

        return {"narrativeCheck": check(plan, script, brief.get("target_duration_sec"), digest, scene_tags)}
    except Exception:
        logger.warning("[RC3-SCRIPT] the narrative check failed; the run goes on without it", exc_info=True)
        return {}


async def adapt(
    inputs: ScriptInputs,
    prepared: Prepared,
    understood: Understood,
    ask: Ask,
    on_checking: Callable[[], Awaitable[None]] | None = None,
) -> Adapted:
    """02 through ``ask``, then every repair and check up to the fields of a ready run.

    ``on_checking`` is awaited once the 02 reply is in and not blocked, before the repairs: the handler's progress mark.
    """
    switches = inputs.switches
    story_pack = understood.story_pack or {}
    brief = prepared.brief
    paragraphs = prepared.paragraphs
    fidelity_contract = inputs.fidelity_contract
    stage, schema_name, file_name = SCRIPT_STAGE
    plan = inputs.narrative_plan
    editorial_contract = {
        **rc3_script.build_editorial_contract(paragraphs, story_pack),
        # Audit P1.1: what must survive, from the fidelity contract.
        **rc3_fidelity.editorial_inputs(fidelity_contract),
    }
    if plan is not None:
        editorial_contract = _with_plan_events(editorial_contract, plan)
    reply = await ask(
        inputs.script_template,
        stage,
        schema_name,
        file_name,
        {
            "brief": brief,
            "StoryPack": story_pack,
            "editorial_contract": editorial_contract,
            "source": paragraphs,
            "timing_feedback": None,
            **({"source_facts": inputs.source_facts} if inputs.source_facts else {}),
            # Stream B: the plan 02 follows (its template carries the matching block); absent with the switch off.
            **({"narrative_plan": _plan_view(plan)} if plan is not None else {}),
            **prepared.canon_input,
        },
        **(_tagged_call(inputs.provider_id) if plan is not None else {}),
    )
    script_issues = reply["issues"]
    if reply["status"] == "blocked":
        return Adapted(
            blocked=True,
            fields={
                "status": "blocked",
                "scriptIssues": script_issues,
                **await _source_checks(inputs, prepared, story_pack, None),
            },
        )

    if on_checking is not None:
        await on_checking()
    # Stream B: the plan beat tags come off the scenes first, so every later step sees the package's script shape.
    scene_tags = _pop_scene_tags(reply["payload"]) if plan is not None else {}
    script, repairs = rc3_script.repair_unnamed_speakers(reply["payload"])
    voiceover_repairs: list[dict[str, Any]] = []
    if not rc3_script.voiceover_allowed(brief, switches.voiceover):
        # Audit P0.3 (STY-06): a voice-over the project does not allow would be a dead end.
        from app.core import rc3_workflow

        script, voiceover_repairs = rc3_workflow.repair_voiceover(script)
    locked_repairs: list[dict[str, Any]] = []
    if fidelity_contract is not None:
        # Audit P1.1 follow-up: a locked line the model changed goes back into its beat, from the source.
        script, locked_repairs = rc3_fidelity.restore_locked_lines(
            script, paragraphs, fidelity_contract, rc3_script.entity_names(story_pack)
        )
    check_errors = rc3_script.run_check_script(script, paragraphs, story_pack, brief, switches.voiceover)
    located = rc3_script.run_check_error_refs(script, story_pack, paragraphs, brief, switches.voiceover)
    check_error_refs = {code: located[code] for code in check_errors if code in located}
    # Audit P1.1: the contract's codes join the package's; every dialogue beat gets its record. Audit F2: a contract
    # made for another story is not checked against; the run records why instead.
    codes, where, fidelity_record = rc3_fidelity.run_fidelity(
        script, paragraphs, fidelity_contract, inputs.fidelity_skipped, rc3_script.entity_names(story_pack)
    )
    if fidelity_contract is not None:
        check_errors = sorted(set(check_errors) | set(codes))
        check_error_refs.update(where)
    fidelity_fields: dict[str, Any] = {"fidelity": fidelity_record} if fidelity_record is not None else {}
    views = rc3_script.render_views(script, story_pack)
    speech_fields: dict[str, Any] = {}
    if switches.duration_planner:
        # Audit P1.5 (DUR-01, STY-16): the dialogue's spoken seconds against the target, warn-only.
        from app.core import rc3_duration

        load = rc3_duration.speech_load(script, brief.get("target_duration_sec"))
        speech_fields = {"speechLoad": load} if load else {}
    # #1037 D2/D4.
    scene_text = {"sceneText": rc3_scene_text.find(script, prepared.item_refs)}
    fields = {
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
        **await _source_checks(inputs, prepared, story_pack, script, views["scriptDigest"]),
        **(_narrative_check(plan, script, brief, views["scriptDigest"], scene_tags) if plan is not None else {}),
    }
    return Adapted(blocked=False, fields=fields, check_errors=check_errors, script_digest=views["scriptDigest"])
