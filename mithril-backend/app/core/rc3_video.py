"""RC3 video (06 + Seedance clips): pure logic (#983).

No provider, Firestore, S3 or credit calls. Builds the server-owned generation plan, checks it
with the package's ``check_plan`` (minus the one waived audio code), builds prompt 06's
payload, and turns a plan job plus its approved frame into a clip request. The package under
``app/prompts/rc3`` is used as delivered.
"""

from __future__ import annotations

import copy
import json
import math
from typing import Any

from app.core.clip_duration import snap_to_grid
from app.core.rc3_direction import _text, canonical
from app.core import rc3_dialogue, rc3_keyframe_acceptance, rc3_scene_text, rc3_voices, rc4_staging_versions
from app.core.rc3_storyboard import frame_prompt, frame_request
from app.prompts.rc3 import contracts
from app.prompts.rc3_neighbour_rules import neighbour_states

VIDEO_MODEL_ID = "dreamina-seedance-2-0-fast-260128"
EVIDENCE_REF = "providers/seedance.py SEEDANCE_CONSTRAINTS"
REQUEST_DURATIONS_SEC = [5, 8, 10]
REFERENCE_LIMIT = 8
SUPPORTED_ASPECTS = ("16:9", "9:16")
DEFAULT_ASPECT = "16:9"
WAIVED = ("AUDIO_MEASUREMENT_MISSING",)

ASPECT_MISMATCH = "ASPECT_MISMATCH"
# #1030 D5: a shot's dialogue fits no request length; the plan stops before 06.
DIALOGUE_TOO_LONG = "DIALOGUE_TOO_LONG"


def seedance_profile(durations: list[int] | None = None) -> dict[str, Any]:
    """The video model's profile sent to 06 and checked by ``check_plan`` (D2).

    ``durations`` replaces the 5/8/10 grid (batch 2 shot budget: 4–10 s).
    """
    return {
        "verified": True,
        "model_id": VIDEO_MODEL_ID,
        "audio_modes": ["external"],
        "resolutions": ["720p"],
        "request_durations_sec": list(durations or REQUEST_DURATIONS_SEC),
        "reference_limit": REFERENCE_LIMIT,
        "evidence_ref": EVIDENCE_REF,
    }


def brief_overlay(
    brief: dict[str, Any] | None, budget_usd: float, durations: list[int] | None = None
) -> dict[str, Any]:
    """A copy of the run's brief with the video profile and the admin's cap (D2).

    The stored brief is never changed; the copy is what the plan saves and 06 reads.
    """
    overlay = copy.deepcopy(brief or {})
    overlay["provider_profile"] = seedance_profile(durations)
    overlay["limits"] = {**(overlay.get("limits") or {}), "budget": budget_usd}
    return overlay


def shot_shares(script: dict[str, Any], direction: dict[str, Any]) -> dict[str, float]:
    """Seconds each shot asks for: its scene's estimate split equally (0 = no estimate)."""
    shots = direction.get("shots") or []
    count: dict[str, int] = {}
    for shot in shots:
        count[shot.get("scene_id")] = count.get(shot.get("scene_id"), 0) + 1
    estimate = {s.get("scene_id"): s.get("estimated_duration_sec") for s in script.get("scenes", [])}
    shares: dict[str, float] = {}
    for shot in shots:
        scene_id = shot.get("scene_id")
        shares[shot["shot_id"]] = estimate.get(scene_id, 0) / count[scene_id] if estimate.get(scene_id) else 0
    return shares


def _snap(share: float, durations: list[int]) -> int:
    """Nearest allowed length, ties shorter; a shot with no estimate gets 5 s, as on the grid."""
    if not share:
        return 5 if 5 in durations else min(durations)
    return min(durations, key=lambda d: (abs(d - share), d))


def shot_lengths(
    script: dict[str, Any], direction: dict[str, Any], durations: list[int] | None = None,
    shares: dict[str, float] | None = None,
) -> dict[str, int]:
    """``request_duration_sec`` per shot: the scene's estimate split equally, snapped (D3).

    Without ``durations`` this is the 5/8/10 grid; with them (batch 2) the nearest allowed length. ``shares`` (Stream C,
    the beat allocation's per-shot seconds) replaces the script's split; None is exactly the split as before.
    """
    shares = shot_shares(script, direction) if shares is None else shares
    if not durations:
        return {shot_id: snap_to_grid(share) for shot_id, share in shares.items()}
    return {shot_id: _snap(share, durations) for shot_id, share in shares.items()}


def apply_dialogue_minimums(
    lengths: dict[str, int], minimums: dict[str, int]
) -> tuple[dict[str, int], dict[str, int]]:
    """Raise each shot to its dialogue minimum, before ``fill_to_target`` (#1030 D2).

    Never shortens a shot. Returns ``(lengths, lengthened)``: the new lengths, and the snapped
    length before of each shot raised.
    """
    out = dict(lengths)
    lengthened: dict[str, int] = {}
    for shot_id, minimum in minimums.items():
        if shot_id in out and minimum > out[shot_id]:
            lengthened[shot_id] = out[shot_id]
            out[shot_id] = minimum
    return out, lengthened


def fill_to_target(
    lengths: dict[str, int],
    shares: dict[str, float],
    target: object,
    durations: list[int] | None = None,
) -> tuple[dict[str, int], dict[str, int]]:
    """Lengthen shots one grid step at a time until the total reaches the brief's target (D3).

    Snapping caps a shot at 10 s and rounds to the nearest length, so the total can fall short of
    ``target_duration_sec`` and fail ``GENERATED_DURATION_INSUFFICIENT`` before anything is filmed.
    Each step goes to the shot furthest below its share (ties: earlier shot). Stops when every
    shot is at the longest length; the check then still fails, and the plan needs more shots.

    Returns ``(lengths, filled)``: the new lengths, and the original length of each shot changed.
    """
    lengths = dict(lengths)
    filled: dict[str, int] = {}
    if type(target) not in (int, float) or not math.isfinite(target) or target <= 0:  # type: ignore[arg-type]
        return lengths, filled
    order = list(lengths)
    grid = sorted(durations or REQUEST_DURATIONS_SEC)
    longest = max(grid)
    while sum(lengths.values()) < target:
        open_shots = [shot_id for shot_id in order if lengths[shot_id] < longest]
        if not open_shots:
            break
        pick = max(open_shots, key=lambda sid: (shares.get(sid, 0) - lengths[sid], -order.index(sid)))
        filled.setdefault(pick, lengths[pick])
        lengths[pick] = min(g for g in grid if g > lengths[pick])
    return lengths, filled


def speech_lengths(
    lengths: dict[str, int],
    measured: dict[str, dict[str, Any]],
    durations: list[int] | None = None,
    stretch_max: float | None = None,
) -> tuple[dict[str, int], dict[str, int], list[str]]:
    """Batch 10 (intent rc3-shots-are-timed-without-their-speech): fit each shot to its line.

    ``measured`` is ``{shot_id: {"lineSec": ...}}``. A shot shorter than the shortest allowed
    length its line fits (``rc3_dialogue.fits_duration``) is lengthened to it. Returns
    ``(lengths, lengthened, too_long)``: the new lengths, each lengthened shot's old length, and
    the shots whose line fits no allowed length (left at the longest).
    """
    from app.core import rc3_dialogue

    grid = sorted(durations or REQUEST_DURATIONS_SEC)
    stretch = stretch_max if stretch_max is not None else rc3_dialogue.STRETCH_MAX
    lengths = dict(lengths)
    lengthened: dict[str, int] = {}
    too_long: list[str] = []
    for shot_id, line in measured.items():
        if shot_id not in lengths:
            continue
        need = next((d for d in grid if rc3_dialogue.fits_duration(line["lineSec"], d, stretch)), None)
        if need is None:
            too_long.append(shot_id)
            need = grid[-1]
        if need > lengths[shot_id]:
            lengthened[shot_id] = lengths[shot_id]
            lengths[shot_id] = need
    return lengths, lengthened, too_long


def frame_reference_extras(
    direction: dict[str, Any], frame_assets: dict[str, list[str]]
) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """``(added, dropped)``: per shot, the frame's assets the shot's own list lacks.

    A direction shot's ``asset_ids`` come from its beats' actors (``link_asset_ids``), so a
    listener or the person seen in a POV shot has no sheet in the clip, although the storyboard
    frame drew them (#1004 lets a frame name any direction asset). These extras follow the shot's
    own assets, up to ``REFERENCE_LIMIT``. The shot's own assets are never trimmed (#999 D7);
    extras that do not fit are listed in ``dropped``. Shots with nothing to add are left out.
    """
    added: dict[str, list[str]] = {}
    dropped: dict[str, list[str]] = {}
    for shot in direction.get("shots") or []:
        shot_id = shot.get("shot_id")
        refs = list(shot.get("asset_ids") or [])
        for asset_id in frame_assets.get(shot_id) or []:
            if not asset_id or asset_id in refs:
                continue
            if len(refs) >= REFERENCE_LIMIT:
                dropped.setdefault(shot_id, []).append(asset_id)
                continue
            refs.append(asset_id)
            added.setdefault(shot_id, []).append(asset_id)
    return added, dropped


def build_plan(
    script: dict[str, Any],
    direction: dict[str, Any],
    lengths: dict[str, int],
    extras: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """One job per shot, in direction order, with ``reference_ids = asset_ids`` (D3, D4).

    With ``extras`` (from ``frame_reference_extras``) a job also references the frame's
    assets its shot lacks, after the shot's own.
    """
    return {
        "script_hash": contracts.digest(script),
        "direction_hash": contracts.digest(direction),
        "jobs": [
            {
                "job_id": f"VJ-{shot['shot_id']}",
                "shot_ids": [shot["shot_id"]],
                "request_duration_sec": lengths[shot["shot_id"]],
                "reference_ids": list(shot.get("asset_ids") or [])
                + list((extras or {}).get(shot["shot_id"]) or []),
            }
            for shot in direction.get("shots") or []
        ],
    }


def plan_errors(
    plan: dict[str, Any],
    brief: dict[str, Any],
    script: dict[str, Any],
    direction: dict[str, Any],
    aspect: str,
    frame_aspect: str | None,
) -> tuple[list[str], list[str]]:
    """``(errors, waived)``: ``check_plan`` minus the waived audio code, plus ``ASPECT_MISMATCH``.

    ``waived`` lists only the codes that were actually removed (D6). The aspect must be one
    Seedance supports and match the frames' (D10).
    """
    found = contracts.check_plan(plan, brief, script, direction, {})
    waived = [code for code in WAIVED if code in found]
    errors = [code for code in found if code not in WAIVED]
    if aspect not in SUPPORTED_ASPECTS or (frame_aspect and frame_aspect != aspect):
        errors.append(ASPECT_MISMATCH)
    return errors, waived


def resolve_aspect(video_doc: dict[str, Any] | None, project: dict[str, Any] | None) -> str:
    """The plan's aspect: ``storyboard/video``, else the project's, else 16:9 (D10)."""
    for source in (video_doc, project):
        value = _text((source or {}).get("aspectRatio"))
        if value:
            return value
    return DEFAULT_ASPECT


def _job_context(
    script: dict[str, Any], direction: dict[str, Any], shot_ids: list[str], brief: dict[str, Any]
) -> dict[str, Any]:
    """``make_context`` on a renderable copy, with ``script_hash`` kept on the real script."""
    from app.core.rc3_script import renderable_script

    context = contracts.make_context(renderable_script(script), direction, shot_ids, brief)
    context["script_hash"] = contracts.digest(script)
    return context


def shot_contexts(
    script: dict[str, Any], direction: dict[str, Any], plan: dict[str, Any], brief: dict[str, Any]
) -> dict[str, str]:
    """The ``shotContexts`` a new plan pins (#1027 S6): what 06 read for each shot.

    Keyed by the job's first shot ID. The value is the canonical JSON of the job's 06 context
    minus ``script_hash`` / ``direction_hash`` / ``story_view``. Those three change on any edit
    anywhere (``story_view`` is the whole story, repeated in every job's context), so keeping them
    would note every shot on one beat edit. The shot's own ``beats`` stay.
    """
    pins: dict[str, str] = {}
    for job in plan.get("jobs") or []:
        shot_ids = job.get("shot_ids") or []
        if not shot_ids:
            continue
        context = _job_context(script, direction, shot_ids, brief)
        context.pop("script_hash", None)
        context.pop("direction_hash", None)
        context.pop("story_view", None)
        pins[shot_ids[0]] = canonical(context)
    return pins


# A change to one of these context parts is a direction cause; ``beats`` is the script cause.
_DIRECTION_CONTEXT_PARTS = ("shots", "previous_state", "next_state", "text_policy", "audio_mode")
CAUSE_FRAME, CAUSE_DIRECTION, CAUSE_SCRIPT = "frame", "direction", "script"
_CAUSE_ORDER = (CAUSE_FRAME, CAUSE_DIRECTION, CAUSE_SCRIPT)


def _context_causes(pinned: str | None, current: str) -> list[str]:
    try:
        before = json.loads(pinned) if pinned else {}
        after = json.loads(current)
    except (TypeError, ValueError):
        return [CAUSE_DIRECTION]
    causes = []
    if any(before.get(k) != after.get(k) for k in _DIRECTION_CONTEXT_PARTS):
        causes.append(CAUSE_DIRECTION)
    if before.get("beats") != after.get("beats"):
        causes.append(CAUSE_SCRIPT)
    return causes or [CAUSE_DIRECTION]


def shot_input_changed(
    plan_doc: dict[str, Any],
    storyboard_doc: dict[str, Any],
    direction_doc: dict[str, Any],
    script: dict[str, Any],
) -> dict[str, list[str]]:
    """Shots whose prompt was written from inputs that have since changed, with causes (#1027 S6).

    ``frame`` (the frame text, #1026), ``direction`` (the shot's direction entry or a neighbour's
    entry / exit state) and ``script`` (the shot's beats). Causes are in that order. A plan
    without ``shotContexts`` reports the frame cause only; one without ``framePrompts`` reports
    nothing (the old digest rule).
    """
    causes: dict[str, list[str]] = {}
    for shot_id in frame_text_changed(plan_doc, storyboard_doc):
        causes.setdefault(shot_id, []).append(CAUSE_FRAME)

    pinned = plan_doc.get("shotContexts")
    plan, brief = plan_doc.get("plan"), plan_doc.get("brief")
    direction = direction_doc.get("direction")
    if isinstance(pinned, dict) and plan and brief and direction and script:
        for shot_id, current in shot_contexts(script, direction, plan, brief).items():
            if pinned.get(shot_id) != current:
                found = causes.setdefault(shot_id, [])
                for cause in _context_causes(pinned.get(shot_id), current):
                    if cause not in found:
                        found.append(cause)
    return {sid: sorted(c, key=_CAUSE_ORDER.index) for sid, c in causes.items()}


def refresh_shot_contexts(
    plan_doc: dict[str, Any],
    plan: dict[str, Any],
    direction: dict[str, Any],
    script: dict[str, Any],
    shot_ids: list[str],
) -> dict[str, str] | None:
    """The ``shotContexts`` entries a prompt edit, reset or keep writes for ``shot_ids`` (#1027 S6).

    ``plan`` is the plan after any ``reference_ids`` rebuild. ``None`` for a plan without
    ``shotContexts`` or ``brief``: it gets no pin from an edit.
    """
    brief = plan_doc.get("brief")
    if not isinstance(plan_doc.get("shotContexts"), dict) or not brief:
        return None
    current = shot_contexts(script, direction, plan, brief)
    return {sid: current[sid] for sid in shot_ids if sid in current}


def rebuild_reference_ids(
    plan: dict[str, Any], direction: dict[str, Any], shot_id: str, extras: list[str] | None = None
) -> dict[str, Any] | None:
    """A copy of ``plan`` whose job for ``shot_id`` takes ``reference_ids`` from the direction (#1027 S6).

    The same rule as ``build_plan``, with the shot's ``extras`` of the plan (its ``frameRefExtras``): who the picture shows, or who
    comes in later, beside the shot's own list. They were lost here, and the clip then had no sheet of them.
    ``None`` when the job already matches, so a keep that moved nothing writes no plan.
    """
    shot = next((s for s in direction.get("shots") or [] if s.get("shot_id") == shot_id), None)
    if shot is None:
        return None
    wanted = list(shot.get("asset_ids") or [])
    wanted += frame_reference_extras({"shots": [shot]}, {shot_id: extras or []})[0].get(shot_id) or []
    new_plan = copy.deepcopy(plan)
    for job in new_plan.get("jobs") or []:
        if (job.get("shot_ids") or [None])[0] == shot_id:
            if job.get("reference_ids") == wanted:
                return None
            job["reference_ids"] = wanted
            return new_plan
    return None


def video_payload(
    run: dict[str, Any],
    direction_doc: dict[str, Any],
    storyboard: dict[str, Any],
    brief: dict[str, Any],
    plan: dict[str, Any],
    neighbours: bool = False,
    room_sets: dict[str, Any] | None = None,
    keyframes: dict[str, Any] | None = None,
    shot_facts: list[dict[str, Any]] | None = None,
    assets: list[dict[str, Any]] | None = None,
    going_on: dict[str, str] | None = None,
    shot_intent: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Prompt 06 user payload: the seven inputs (R4).

    With ``neighbours`` (gate RC3_NEIGHBOUR_CONTEXT_ENABLED, batch 2) an eighth input,
    ``neighbour_states``, gives each job the previous and next shot states that the combined
    ``job_context`` cannot hold (its neighbours are null when one call covers every shot).

    W-1 (2026-11-19): with ``room_sets`` (each place's fixed elements, ``rc3_room_rules.room_sets``) another input,
    which the room block of the 06 system text reads.

    C-08 (D9, the 06 part; ``RC4_VIDEO_REQUEST_KEYFRAMES_ENABLED``): with ``keyframes`` (``keyframe_input``) another input,
    ``approved_keyframes``: which attached image is which shot's approved keyframe, and how 06 is to read it. None or
    empty leaves the payload byte-identical.

    CD-106 (``rc3_handoff_carry_enabled``): with ``shot_facts`` (``rc3_handoff_carry.shot_facts`` for the plan's shots)
    another input, last, which the facts block of the 06 system text reads. None or empty leaves the payload
    byte-identical.

    CC-6 (``rc4_video_plan_look_enabled``): ``assets`` in place of the Direction's (its characters described by their
    approved Step 3 look, ``rc4_video_plan_look``). None leaves the payload byte-identical.

    Step 6 story audit: ``going_on`` (``rc4_clip_joins.going_on``) makes a neighbour over a scene number the same moment;
    ``shot_intent`` (``rc3_key_shots.shot_intent``, the plan's shots) another input, last. None: byte-identical.
    """
    shot_ids = [sid for job in plan["jobs"] for sid in job["shot_ids"]]
    direction = direction_doc["direction"]
    payload = {
        "script": run["script"],
        "direction": direction,
        "storyboard": storyboard,
        "assets": direction_doc["assets"] if assets is None else assets,
        "brief": brief,
        "job_context": _job_context(run["script"], direction, shot_ids, brief),
        "generation_plan": plan,
    }
    if neighbours:
        payload["neighbour_states"] = neighbour_states(plan, direction, going_on)
    if room_sets:
        payload["room_sets"] = room_sets
    if keyframes:
        payload["approved_keyframes"] = keyframes
    if shot_facts:
        payload["shot_facts"] = shot_facts
    if shot_intent:
        payload["shot_intent"] = [x for x in shot_intent if x.get("shot_id") in shot_ids]
    return payload


# --- C-08 (D9, the 06 part): the video-instruction step sees each shot's approved keyframe -------------------------------

KEYFRAME_INPUT_VERSION = "rc4.c08.v1"
# How 06 reads the images. A reference, never first-frame mode (declined 2026-11-18): the clip is still rendered from
# its references, this keyframe among them (``clip_request``); nothing here binds it as the clip's opening frame.
KEYFRAME_NOTE = (
    "Each image attached after this text is the approved keyframe of the shot named in `shots` (image 1 is the first "
    "attached image). It is the picture the PD approved for that shot, and the clip is rendered with it among its "
    "references. Write that shot's instruction so the clip continues this picture: the same people in the same places, "
    "the same clothes, light and setting. Describe what happens from it; never describe a different picture, and never "
    "ask for the image to be copied as a still."
)


def approved_keyframes(
    plan: dict[str, Any],
    frames: list[dict[str, Any]],
    storyboard_doc: dict[str, Any],
    asset_sources: dict[str, dict[str, Any]] | None = None,
    doubles_only: frozenset[str] = frozenset(),
    staged: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """C-08: each planned shot's approved keyframe, in plan order: ``[{"shotId", "imageKey", "imageUrl"}]``.

    Approved means ``frame_approved`` (the image the approval pins, drawn from the frame's current text, with the same
    sheets), the rule the 06 job already checks for the whole storyboard. A shot with no approved frame, or whose frame
    has no image address, is left out (its request part is unchanged)."""
    by_shot = {f.get("shotId"): f for f in frames or [] if isinstance(f, dict)}
    out: list[dict[str, Any]] = []
    seen: set[Any] = set()
    for job in (plan or {}).get("jobs") or []:
        for shot_id in job.get("shot_ids") or []:
            frame = by_shot.get(shot_id)
            if shot_id in seen or frame is None or not frame.get("imageUrl"):
                continue
            if not frame_approved(frame, storyboard_doc, asset_sources, doubles_only=doubles_only, staged=staged):
                continue
            seen.add(shot_id)
            out.append({"shotId": shot_id, "imageKey": frame["imageKey"], "imageUrl": frame["imageUrl"]})
    return out


def keyframe_input(sent: list[dict[str, Any]]) -> dict[str, Any] | None:
    """C-08: the ``approved_keyframes`` payload input for the keyframes actually attached, in attachment order; None
    when none is attached (the payload is then unchanged)."""
    if not sent:
        return None
    return {
        "version": KEYFRAME_INPUT_VERSION,
        "note": KEYFRAME_NOTE,
        "shots": [{"shot_id": k["shotId"], "image": i + 1, "keyframe_version": k["imageKey"]}
                  for i, k in enumerate(sent)],
    }


def _storyboard_frame(storyboard_doc: dict[str, Any], shot_id: Any) -> dict[str, Any] | None:
    for frame in (storyboard_doc.get("storyboard") or {}).get("frames") or []:
        if frame.get("shot_id") == shot_id:
            return frame
    return None


def _reference_pairs(references: Any) -> list[tuple[Any, Any]]:
    return [(r.get("assetId"), r.get("imageRef")) for r in references or [] if isinstance(r, dict)]


def input_references(doc: dict[str, Any]) -> Any:
    """The references a frame or clip doc is compared on for #1027 currency and carry-over.

    Merge of integration/rc4-redesign with sandbox (2026-11-24): the RC4 parts (state sheets, the keyframe's room,
    zone views, plates, identity crops) change what is sent, and ``references`` records what was sent. The handlers
    also record ``inputReferences``, the references as #1027 builds them from the live sheets, and currency compares
    those. A doc without ``inputReferences`` (drawn before the merge) is not compared, like an explicit ``None``: an
    integration/rc4-redesign doc's ``references`` hold what it sent (identity crops, state sheets, rooms), never the
    plain sheet pairs, so comparing them would mark every approved frame and clip stale.
    """
    return doc.get("inputReferences")


def frame_image_current(
    frame: dict[str, Any],
    storyboard_doc: dict[str, Any],
    asset_sources: dict[str, dict[str, Any]] | None = None,
    scene_texts: dict[str, dict[str, str]] | None = None,
    staged: dict[str, Any] | None = None,
) -> bool:
    """D4: the frame is done and its image was drawn from the storyboard's current text.

    With ``asset_sources`` (the live sheets, #1027 S11) and a recorded ``references`` list, the
    sheets the image was drawn from must also be the ones the frame would use now: same assets,
    same images, same order. A frame with no ``references`` field (drawn before #1027), or a call
    with no ``asset_sources``, is not compared.

    #1037 D9: with ``scene_texts`` (shot id -> the texts the shot shows now) the ``sceneText`` the
    frame was drawn with (``{}`` when absent) must equal its shot's set.

    Stage 2F: with ``staged`` (``rc4_staging_versions.staged`` of the Direction; None with its switch off) a picture drawn
    from other positions than its shot has now is not current.

    Fails closed: a done frame with no recorded ``prompt`` is not current.
    """
    source = _storyboard_frame(storyboard_doc, frame.get("shotId"))
    prompt = frame.get("prompt")
    if frame.get("status") != "done" or source is None or not prompt:
        return False
    if staged is not None and rc4_staging_versions.frame_stale(frame, staged):
        return False
    try:
        if prompt != frame_prompt(source):
            return False
        if scene_texts is not None and not rc3_scene_text.current(
            frame.get("sceneText"), scene_texts.get(frame.get("shotId"))
        ):
            return False
        if asset_sources is not None and isinstance(input_references(frame), list):
            return _reference_pairs(input_references(frame)) == _reference_pairs(
                frame_request(source, asset_sources)["references"]
            )
        return True
    except KeyError:
        return False


def _acceptance_gate() -> tuple[bool, bool]:
    """CD-109 (3): ``(gate on, visual check expected)`` from the settings, read at call time. The gate is on only with
    ``rc3_step45_consistency_enabled``, ``rc3_handoff_carry_enabled`` and ``rc3_scene_graph_enabled`` all on (the
    switch needs the other two); off, nothing after the first switch found off is read and the answer is
    ``(False, False)``. The check is expected with ``rc3_visual_qa_enabled`` on as well (the scene graph is on)."""
    from app.config import get_settings

    settings = get_settings()
    for name in ("rc3_step45_consistency_enabled", "rc3_handoff_carry_enabled", "rc3_scene_graph_enabled"):
        if not getattr(settings, name, False):
            return False, False
    return True, bool(getattr(settings, "rc3_visual_qa_enabled", False))


def _warn_gate() -> bool:
    """#1120: True only when the CD-109 gate is on (``_acceptance_gate``) and ``rc3_keyframe_gate_warn_enabled`` is
    on too, read at call time. On, only facts block a frame and judgements are review reasons the director accepts."""
    from app.config import get_settings

    if not _acceptance_gate()[0]:
        return False
    return bool(getattr(get_settings(), "rc3_keyframe_gate_warn_enabled", False))


def current_approval(frame: dict[str, Any]) -> dict[str, Any] | None:
    """The frame's approval when it pins the picture the frame has now, else None: what was accepted of an earlier
    picture says nothing about this one (a redraw leaves the old approval on the doc)."""
    approval = frame.get("approval")
    if isinstance(approval, dict) and approval.get("imageKey") == frame.get("imageKey"):
        return approval
    return None


def keyframe_blockers(frame: dict[str, Any], qa_expected: bool,
                      doubles_only: frozenset[str] = frozenset()) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """CD-109 (3): the frame's acceptance (``rc3_keyframe_acceptance.evaluate``) and the reasons that keep it out of
    Step 6 even with a director's approval (``rc3_keyframe_acceptance.unacknowledged``): every failed reason, and
    review reasons only while ``REVIEW_BLOCKS_STEP6`` is on (unacknowledged ones).

    #1120, with the warn gate on (``_warn_gate``): only facts are failed reasons, and every unacknowledged review reason
    blocks. ``doubles_only`` (``services.rc3_places.doubles_only_images``) drops the people reason of a frame whose
    backgrounds failed on doubled items alone; a caller that leaves it out holds the frame, never passes it wrongly."""
    warn = _warn_gate()
    acceptance = rc3_keyframe_acceptance.evaluate(
        frame, qa_expected=qa_expected, warn=warn, doubles_only=doubles_only)
    approval = current_approval(frame) if warn else frame.get("approval")
    return acceptance, rc3_keyframe_acceptance.unacknowledged(acceptance, approval, warn=warn)


def _director_approved(
    frame: dict[str, Any],
    storyboard_doc: dict[str, Any],
    asset_sources: dict[str, dict[str, Any]] | None,
    scene_texts: dict[str, dict[str, str]] | None,
    staged: dict[str, Any] | None = None,
) -> bool:
    approval = frame.get("approval") or {}
    return bool(
        approval
        and frame.get("imageKey")
        and approval.get("imageKey") == frame.get("imageKey")
        and frame_image_current(frame, storyboard_doc, asset_sources, scene_texts, staged)
    )


def frame_approved(
    frame: dict[str, Any],
    storyboard_doc: dict[str, Any],
    asset_sources: dict[str, dict[str, Any]] | None = None,
    scene_texts: dict[str, dict[str, str]] | None = None,
    doubles_only: frozenset[str] = frozenset(),
    staged: dict[str, Any] | None = None,
) -> bool:
    """Mirror of the frontend's ``isRc3FrameApproved`` (#997 D3).

    The approval pins the image; the image must be drawn from the frame's current text. The
    approval's ``storyboardDigest`` is recorded but no longer compared.

    CD-109 (3), with ``rc3_step45_consistency_enabled`` on: the frame must also pass its keyframe acceptance
    (``keyframe_blockers``): a failed frame is never approved; a review frame is (its reasons are reported by
    ``storyboard_review_summary``) unless ``REVIEW_BLOCKS_STEP6`` is on, then only when its approval acknowledges every
    review code. Off, the rule above alone (the switches are read only after it holds).
    """
    if not _director_approved(frame, storyboard_doc, asset_sources, scene_texts, staged):
        return False
    on, qa_expected = _acceptance_gate()
    return not (on and keyframe_blockers(frame, qa_expected, doubles_only)[1])


def storyboard_approved(
    storyboard_doc: dict[str, Any],
    frames: list[dict[str, Any]],
    asset_sources: dict[str, dict[str, Any]] | None = None,
    doubles_only: frozenset[str] = frozenset(),
    staged: dict[str, Any] | None = None,
) -> bool:
    """Every shot the storyboard names has an approved frame (mirror of the frontend rule)."""
    shot_ids = [f.get("shot_id") for f in (storyboard_doc.get("storyboard") or {}).get("frames") or []]
    if not shot_ids:
        return False
    by_shot = {f.get("shotId"): f for f in frames}
    return all(
        sid in by_shot and frame_approved(
            by_shot[sid], storyboard_doc, asset_sources, doubles_only=doubles_only, staged=staged)
        for sid in shot_ids
    )


NOT_APPROVED = "NOT_APPROVED"


def storyboard_not_ready(
    storyboard_doc: dict[str, Any],
    frames: list[dict[str, Any]],
    asset_sources: dict[str, dict[str, Any]] | None = None,
    doubles_only: frozenset[str] = frozenset(),
    staged: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """CD-109 (3): why ``storyboard_approved`` refuses, per shot in storyboard order:
    ``[{"shotId", "acceptance", "reasons"}]``. ``acceptance`` is the frame's status (``None`` with no frame doc);
    ``reasons`` are ``NOT_APPROVED`` (no director approval of the current image) and the acceptance reasons that are
    not admitted. Only shots that block are listed; empty when the storyboard is approved (or names no shot)."""
    _, qa_expected = _acceptance_gate()
    by_shot = {f.get("shotId"): f for f in frames}
    out: list[dict[str, Any]] = []
    for frame_entry in (storyboard_doc.get("storyboard") or {}).get("frames") or []:
        sid = frame_entry.get("shot_id")
        frame = by_shot.get(sid)
        if frame is None:
            out.append({"shotId": sid, "acceptance": None, "reasons": [
                {"code": rc3_keyframe_acceptance.NOT_DRAWN, "detail": "no frame", "source": "frame"}]})
            continue
        acceptance, blockers = keyframe_blockers(frame, qa_expected, doubles_only)
        reasons = list(blockers)
        if not _director_approved(frame, storyboard_doc, asset_sources, None, staged):
            reasons.insert(0, {"code": NOT_APPROVED, "detail": "no approval of the current image", "source": "approval"})
        if reasons:
            out.append({"shotId": sid, "acceptance": acceptance["status"], "reasons": reasons})
    return out


def storyboard_review_summary(
    storyboard_doc: dict[str, Any],
    frames: list[dict[str, Any]],
    *,
    qa_expected: bool = False,
    doubles_only: frozenset[str] = frozenset(),
) -> list[dict[str, Any]]:
    """CD-109 (3): the review reasons a person should look at, per shot in storyboard order, in the shape of
    ``storyboard_not_ready`` (``[{"shotId", "acceptance", "reasons"}]``, so ``not_ready_summary`` words it too). Pure
    (the caller passes ``qa_expected``); lists a shot's review reasons whose code its approval does not acknowledge,
    whatever its status, and only shots that have some. Not a refusal: review reasons do not block while
    ``rc3_keyframe_acceptance.REVIEW_BLOCKS_STEP6`` is off."""
    warn = _warn_gate()  # #1120: the judgements are review reasons too
    by_shot = {f.get("shotId"): f for f in frames}
    out: list[dict[str, Any]] = []
    for frame_entry in (storyboard_doc.get("storyboard") or {}).get("frames") or []:
        sid = frame_entry.get("shot_id")
        frame = by_shot.get(sid)
        if frame is None:
            continue
        acceptance = rc3_keyframe_acceptance.evaluate(
            frame, qa_expected=qa_expected, warn=warn, doubles_only=doubles_only)
        approval = current_approval(frame) if warn else frame.get("approval")
        reasons = rc3_keyframe_acceptance.to_review(acceptance, approval, warn=warn)
        if reasons:
            out.append({"shotId": sid, "acceptance": acceptance["status"], "reasons": reasons})
    return out


def not_ready_summary(not_ready: list[dict[str, Any]]) -> str:
    """One line per blocking shot for a refusal message: ``S01_SH02 (failed: CODE, CODE)``."""
    parts = []
    for shot in not_ready:
        codes = list(dict.fromkeys(r["code"] for r in shot["reasons"]))
        parts.append(f"{shot['shotId']} ({shot['acceptance'] or 'no frame'}: {', '.join(codes)})")
    return "; ".join(parts)


def clip_request(
    plan_job: dict[str, Any],
    frame: dict[str, Any],
    asset_sources: dict[str, dict[str, Any]],
    prompt: str,
) -> dict[str, Any]:
    """Start image, references and prompt for one clip (D4, D5).

    The frame is reference slot 1; the sheets follow in ``reference_ids`` order. A sheet with
    no source image is skipped and listed in ``skipped``. The prompt is sent as written.
    """
    references = []
    skipped = []
    for asset_id in plan_job.get("reference_ids") or []:
        source = asset_sources.get(asset_id) or {}
        image = _text(source.get("imageRef"))
        if not image:
            skipped.append(asset_id)
            continue
        references.append(
            {"assetId": asset_id, "name": _text(source.get("name")) or asset_id, "imageRef": image}
        )
    return {
        "providerPrompt": prompt,
        "durationSec": plan_job["request_duration_sec"],
        "startImage": {"imageKey": frame.get("imageKey"), "imageUrl": frame.get("imageUrl")},
        "references": references,
        "skipped": skipped,
    }


FIRST_FRAME = "first_frame"
OMNI_REFERENCE = "omni_reference"


def frame_mode(
    request: dict[str, Any], frame: dict[str, Any], reference_audio: bool, only_a_part: frozenset[str] | set[str] = frozenset()
) -> tuple[str, str | None]:
    """How the approved frame reaches Seedance (batch 2): ``(mode, reason it fell back)``.

    ``first_frame``: the frame is the clip's first frame and the only image; identity, outfit and
    staging come from the frame. Seedance cannot mix that mode with reference images or audio, so
    it falls back to ``omni_reference`` (today's mode: the frame and sheets as references) when
    there is no frame image, when lip-sync sends reference audio, or when the clip references a
    character the frame was not drawn with (it would enter the clip with no sheet at all), unless that
    character is one of ``only_a_part`` (asset IDs): only a part of them ever shows, no face.
    """
    if not (request.get("startImage") or {}).get("imageUrl"):
        return OMNI_REFERENCE, "no_frame"
    if reference_audio:
        return OMNI_REFERENCE, "reference_audio"
    drawn = {r.get("assetId") for r in frame.get("references") or []}
    for reference in request.get("references") or []:
        asset_id = reference.get("assetId") or ""
        if asset_id.startswith("CHAR:") and asset_id not in drawn and asset_id not in only_a_part:
            return OMNI_REFERENCE, "character_not_in_frame"
    return FIRST_FRAME, None


def current_prompt(plan_doc: dict[str, Any], shot_id: Any) -> str | None:
    """The ``provider_prompt`` the plan holds for ``shot_id`` now (#998 D3), or ``None``.

    The shot's job is the plan job whose first shot is ``shot_id``; its prompt is the
    ``generation`` job with the same ``job_id``.
    """
    plan_job = next(
        (j for j in (plan_doc.get("plan") or {}).get("jobs") or [] if j["shot_ids"][0] == shot_id),
        None,
    )
    if plan_job is None:
        return None
    for job in (plan_doc.get("generation") or {}).get("jobs") or []:
        if job.get("job_id") == plan_job["job_id"]:
            return job.get("provider_prompt")
    return None


def _moves_text(edits: Any) -> list[str]:
    """Mirrored by the page's ``rc3MovementText``."""
    said = [e["now"] for f in ("acting", "exit_state", "camera_movement") if (e := (edits or {}).get(f))]
    return ["\n".join(t for x in said for t in (x if isinstance(x, list) else [x]))] if said else []


def _frame_texts(storyboard_doc: dict[str, Any]) -> dict[str, str]:
    """Current frame text per shot ID, in storyboard order (``frame_prompt`` of each frame), then a person's words for what
    happens during the shot, where there are any: a clip's request written before them tells the old movement."""
    moves = storyboard_doc.get("frameMovement") or {}
    texts: dict[str, str] = {}
    for frame in (storyboard_doc.get("storyboard") or {}).get("frames") or []:
        try:
            texts[frame["shot_id"]] = "\n\n".join([frame_prompt(frame), *_moves_text(moves.get(frame["shot_id"]))])
        except KeyError:
            continue
    return texts


def plan_frame_prompts(storyboard_doc: dict[str, Any]) -> dict[str, str]:
    """The ``framePrompts`` a new plan pins: every shot's current frame text (#1026 S1)."""
    return _frame_texts(storyboard_doc)


def plan_is_current(plan_doc: dict[str, Any], storyboard_doc: dict[str, Any]) -> bool:
    """Whether the plan still fits the storyboard (#1026 S2, S3).

    New plan (has ``framePrompts``): its keys are exactly the storyboard's shot IDs; frame text
    differences do not matter (see ``frame_text_changed``). Old plan: today's digest equality.
    """
    pinned = plan_doc.get("framePrompts")
    if isinstance(pinned, dict):
        shots = {
            f.get("shot_id") for f in (storyboard_doc.get("storyboard") or {}).get("frames") or []
        }
        return set(pinned) == shots
    return plan_doc.get("storyboardDigest") == storyboard_doc.get("storyboardDigest")


def frame_text_changed(plan_doc: dict[str, Any], storyboard_doc: dict[str, Any]) -> list[str]:
    """Shot IDs whose current frame text differs from the plan's pin (#1026 S4). Empty for an old plan."""
    pinned = plan_doc.get("framePrompts")
    if not isinstance(pinned, dict):
        return []
    return [sid for sid, text in _frame_texts(storyboard_doc).items() if pinned.get(sid) != text]


def refresh_frame_prompts(
    plan_doc: dict[str, Any], storyboard_doc: dict[str, Any], shot_ids: list[str]
) -> dict[str, str] | None:
    """A copy of the plan's ``framePrompts`` with ``shot_ids`` set to their current text (#1026 S5).

    ``None`` for an old plan: it stays on the digest rule, so it gets no pin from an edit.
    """
    pinned = plan_doc.get("framePrompts")
    if not isinstance(pinned, dict):
        return None
    texts = _frame_texts(storyboard_doc)
    refreshed = dict(pinned)
    for shot_id in shot_ids:
        if shot_id in texts:
            refreshed[shot_id] = texts[shot_id]
    return refreshed


def chain_current(clip: dict[str, Any], clips: list[dict[str, Any]]) -> bool:
    """False when the clip opened on the last frame of the clip before it (``frameMode`` ``chain``) and that clip was
    made again since, so the two no longer meet. A clip with no recorded frame key, or whose earlier clip is gone, has
    nothing to compare."""
    key = clip.get("chainedFromFrameKey")
    if clip.get("frameMode") != "chain" or not key:
        return True
    before = next((c for c in clips if c.get("shotId") == clip.get("chainedFrom")), None)
    now = (before or {}).get("lastFrameKey")
    return not now or now == key


def clip_is_current(
    clip: dict[str, Any],
    frame: dict[str, Any],
    storyboard_doc: dict[str, Any],
    plan_doc: dict[str, Any],
    asset_sources: dict[str, dict[str, Any]] | None = None,
    direction: dict[str, Any] | None = None,
    script: dict[str, Any] | None = None,
    voices: dict[str, str] | None = None,
    picks: dict[str, str] | None = None,
    scene_texts: dict[str, dict[str, str]] | None = None,
    doubles_only: frozenset[str] = frozenset(),
    clips: list[dict[str, Any]] | None = None,
    staged: dict[str, Any] | None = None,
) -> bool:
    """A clip counts only while its pinned frame image and prompt are still current (#998 D3, #1026 S6).

    The clip's recorded ``storyboardDigest`` is not compared: an edit to another shot's frame must
    not stale this clip. A redrawn or re-approved own frame still does, through ``frameImageKey``.
    Fails closed: a clip with no recorded ``providerPrompt`` is not current.

    #1027 S12, each only when its inputs are passed and the clip recorded the field:
    - ``asset_sources`` (the live sheets) and a ``references`` list: the sheets the clip rendered
      with must be the ones it would use now (same assets, images and order);
    - ``direction`` and ``script`` and a ``spokenLine`` key (``None`` records "no line"): it must
      equal what the shot says now (``rc3_dialogue.spoken_line``).
    A clip rendered before #1027 has neither field and keeps the state it has today.

    #1033 R7: with ``voices`` (each speaker's voice now) and the PD's ``picks``, the voices the
    clip recorded in ``lipsyncVoice`` must still be its speakers' voices
    (``rc3_voices.clip_voices_current``); a clip with no ``lipsyncVoice`` keeps today's state.

    #1037 D9: with ``scene_texts`` the clip's ``sceneText`` (``{}`` when absent) must equal its
    shot's set now; the pinned frame is checked the same way.

    With ``clips`` (the plan's clips), a clip that opened on the last frame of the clip before must still follow that
    very frame (``chain_current``).

    Stage 2F: with ``staged`` (``rc4_staging_versions.staged``) neither the clip nor its frame may be made from other
    positions than the shot has now.
    """
    if staged is not None and rc4_staging_versions.clip_stale(clip, staged):
        return False
    recorded = clip.get("providerPrompt")
    if clips is not None and not chain_current(clip, clips):
        return False
    if scene_texts is not None and not rc3_scene_text.current(
        clip.get("sceneText"), scene_texts.get(clip.get("shotId"))
    ):
        return False
    if not (
        frame_approved(frame, storyboard_doc, asset_sources, scene_texts, doubles_only=doubles_only, staged=staged)
        and clip.get("frameImageKey") == frame.get("imageKey")
        and recorded
        and recorded == current_prompt(plan_doc, clip.get("shotId"))
    ):
        return False
    plan_job = next(
        (
            j
            for j in (plan_doc.get("plan") or {}).get("jobs") or []
            if (j.get("shot_ids") or [None])[0] == clip.get("shotId")
        ),
        None,
    )
    if plan_job is None:
        return False
    if asset_sources is not None and isinstance(input_references(clip), list):
        now = clip_request(plan_job, frame, asset_sources, recorded)["references"]
        if _reference_pairs(input_references(clip)) != _reference_pairs(now):
            return False
    if direction is not None and script is not None and "spokenLine" in clip:
        if clip["spokenLine"] != rc3_dialogue.spoken_line(plan_job, direction, script):
            return False
    if voices is not None and not rc3_voices.clip_voices_current(clip, voices, picks):
        return False
    return True


# --------------------------------------------------------------------------- PD edits (#998)


class Rc3PromptEditError(Exception):
    """A PD prompt edit the core refuses. ``code`` is the stable machine-readable reason."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


def _generation_job(
    generation: dict[str, Any], plan: dict[str, Any], shot_id: str
) -> dict[str, Any]:
    plan_job = next((j for j in plan.get("jobs") or [] if j["shot_ids"][0] == shot_id), None)
    if plan_job is None:
        raise Rc3PromptEditError("shot_not_found", shot_id)
    for job in generation.get("jobs") or []:
        if job.get("job_id") == plan_job["job_id"]:
            return job
    raise Rc3PromptEditError("shot_not_found", shot_id)


def _record(kind: str, shot_id: str, job_id: str, before: str, after: str) -> dict[str, Any]:
    return {
        "kind": kind,
        "shotId": shot_id,
        "jobId": job_id,
        "before": before,
        "after": after,
    }


def apply_prompt_edit(
    generation: dict[str, Any], plan: dict[str, Any], shot_id: str, prompt: Any
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Change one shot's ``provider_prompt`` on a copy of ``generation`` (#998 D2).

    Only the prompt text changes; job IDs, shot IDs and order stay. Raises
    ``Rc3PromptEditError``: ``shot_not_found``, ``empty_text``, ``nothing_to_change``.
    """
    new_generation = copy.deepcopy(generation)
    job = _generation_job(new_generation, plan, shot_id)
    if not isinstance(prompt, str) or not prompt.strip():
        raise Rc3PromptEditError("empty_text", "provider_prompt")
    before = job.get("provider_prompt")
    if prompt == before:
        raise Rc3PromptEditError("nothing_to_change")
    job["provider_prompt"] = prompt
    return new_generation, [_record("edit", shot_id, job["job_id"], before, prompt)]


def keep_prompt(
    generation: dict[str, Any], plan: dict[str, Any], shot_id: str
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The PD keeps one shot's prompt as it is (#1026 S5).

    ``generation`` is returned unchanged (a copy); one ``keep`` record is written. The caller
    refreshes ``framePrompts`` for the shot. Raises ``shot_not_found``.
    """
    new_generation = copy.deepcopy(generation)
    job = _generation_job(new_generation, plan, shot_id)
    prompt = job.get("provider_prompt")
    return new_generation, [_record("keep", shot_id, job["job_id"], prompt, prompt)]


def _require_model(model_generation: dict[str, Any] | None) -> dict[str, Any]:
    if not model_generation:
        raise Rc3PromptEditError("no_model_generation")
    return model_generation


def reset_prompt(
    generation: dict[str, Any],
    model_generation: dict[str, Any] | None,
    plan: dict[str, Any],
    shot_id: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Restore one shot's prompt from the model copy."""
    model = _require_model(model_generation)
    new_generation = copy.deepcopy(generation)
    job = _generation_job(new_generation, plan, shot_id)
    original = _generation_job(model, plan, shot_id)
    before = job.get("provider_prompt")
    after = original.get("provider_prompt")
    if before == after:
        raise Rc3PromptEditError("nothing_to_change")
    job["provider_prompt"] = after
    return new_generation, [_record("reset_shot", shot_id, job["job_id"], before, after)]


def reset_prompts(
    generation: dict[str, Any],
    model_generation: dict[str, Any] | None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Restore every edited prompt from the model copy; one record per shot changed."""
    model = _require_model(model_generation)
    new_generation = copy.deepcopy(generation)
    originals = {j.get("job_id"): j.get("provider_prompt") for j in model.get("jobs") or []}
    records: list[dict[str, Any]] = []
    for job in new_generation.get("jobs") or []:
        job_id = job.get("job_id")
        if job_id not in originals or job.get("provider_prompt") == originals[job_id]:
            continue
        records.append(
            _record(
                "reset_all", job["shot_ids"][0], job_id, job.get("provider_prompt"), originals[job_id]
            )
        )
        job["provider_prompt"] = originals[job_id]
    if not records:
        raise Rc3PromptEditError("nothing_to_change")
    return new_generation, records


def next_queued_shot(plan: dict[str, Any], clips: list[dict[str, Any]]) -> str | None:
    """The first shot, in plan order, whose clip is still ``queued`` (the chain's next step)."""
    status = {c.get("shotId"): c.get("status") for c in clips}
    for job in plan.get("jobs") or []:
        shot_id = job["shot_ids"][0]
        if status.get(shot_id) == "queued":
            return shot_id
    return None


# --- Batch 9 (intent rc3-clips-render-one-at-a-time): lanes and budget reservation ----------

# Audit P2.1: a clip waiting for a Seedance slot holds its lane too.
IN_FLIGHT = ("submitting", "queued_for_provider", "generating")


def busy(clip: dict[str, Any]) -> bool:
    """A lane: a clip submitting or generating, or queued with a job (claimed, about to start)."""
    return clip.get("status") in IN_FLIGHT or (clip.get("status") == "queued" and bool(clip.get("jobId")))


def startable_shots(
    plan: dict[str, Any], clips: list[dict[str, Any]], depends_on: dict[str, str], lanes: int
) -> list[str]:
    """Queued, unclaimed shots in plan order, as many as the free lanes.

    A shot in ``depends_on`` waits while the shot it continues from is queued or in flight.
    """
    by_shot = {c.get("shotId"): c for c in clips}
    free = lanes - sum(1 for c in clips if busy(c))
    out: list[str] = []
    for job in plan.get("jobs") or []:
        if free <= 0:
            break
        shot_id = job["shot_ids"][0]
        clip = by_shot.get(shot_id) or {}
        if clip.get("status") != "queued" or clip.get("jobId"):
            continue
        before = depends_on.get(shot_id)
        if before and (by_shot.get(before) or {}).get("status") in ("queued", *IN_FLIGHT):
            continue
        out.append(shot_id)
        free -= 1
    return out


def reserved_usd(
    plan: dict[str, Any], clips: list[dict[str, Any]], own_shot: str, usd_per_sec: float,
    renders: Any = None, include_own: bool = False,
) -> float:
    """Estimated cost of every other clip in flight: its planned seconds times the rate.

    Audit P2.1 (PERF-09): ``renders`` (shot id → how many Seedance renders it may pay for: a lip-synced
    line can regenerate) multiplies each clip; ``include_own`` adds this clip, so the check is
    "recorded + everything in flight + this one" against the cap.
    """
    seconds = {j["shot_ids"][0]: j.get("request_duration_sec") or 0 for j in plan.get("jobs") or []}
    times = renders or (lambda shot_id: 1)
    total = sum(
        seconds.get(c.get("shotId"), 0) * usd_per_sec * times(c.get("shotId"))
        for c in clips
        if c.get("shotId") != own_shot and busy(c)
    )
    if include_own:
        total += seconds.get(own_shot, 0) * usd_per_sec * times(own_shot)
    return total


def lipsync_renders(plan_doc: dict[str, Any], most: int):
    """Shot id → the Seedance renders it may pay for: ``most`` for a dialogue shot, else 1.

    Dialogue shots come from the duration plan (P1.5) or the measured lines; with neither, every shot
    is counted at ``most`` (never under-count).

    E2E 2026-11-18 (L-3): a silent draft lip-syncs nothing, so every shot is one render. It reserved three per
    dialogue shot, and four clips of the 사방신 run stopped at the cap with the money unspent."""
    if plan_doc.get("audioMode") == "silent_draft":
        return lambda shot_id: 1
    duration = (plan_doc.get("duration") or {}).get("shots") or []
    dialogue = {s["shotId"] for s in duration if s.get("kind") == "dialogue"} if duration else None
    if dialogue is None and plan_doc.get("speechTiming"):
        dialogue = set(plan_doc["speechTiming"])
    if dialogue is None:
        return lambda shot_id: most
    return lambda shot_id: most if shot_id in dialogue else 1


# --- Batch 13 (intent rc3-unchanged-shots-are-paid-again): clip reuse by input digest ---------

def native_renders(plan_doc: dict[str, Any], frames: list[dict[str, Any]], *, references: bool, voice_after: bool):
    """Shot id → the Seedance renders it may pay for now that the model makes the sound itself (#1041): one, and two for a
    dialogue clip sent with voice samples, which is rendered again without them when they are refused.

    ``references``: samples can be made at all (a voice key). ``voice_after`` (CC-13): a clip that opens on its keyframe
    sends none, so only a clip that falls back to the reference mode (a character its frame was not drawn with) may."""
    sampled = lipsync_renders(plan_doc, 2)
    drawn = {f.get("shotId"): {r.get("assetId") for r in f.get("references") or []} for f in frames}
    enters = {
        j["shot_ids"][0] for j in (plan_doc.get("plan") or {}).get("jobs") or []
        if any(a.startswith("CHAR:") and a not in drawn.get(j["shot_ids"][0], set()) for a in j.get("reference_ids") or [])
    }
    return lambda shot_id: sampled(shot_id) if references and (not voice_after or shot_id in enters) else 1


REUSED_FIELDS = (
    "videoKey", "videoUrl", "dialogueAudio", "lipsyncStatus", "lipsyncReason", "lipsyncFit",
    "lipsyncReportKey", "lipsyncVoice", "dialogueTiming", "rawVideoKey", "lastFrameKey",
    "lastFrameUrl", "clipChecks", "visualQa",
)


# Intent rc3-qa-evidence-can-mislead: fields that describe one draw of a clip. With
# RC3_EVIDENCE_FIXES_ENABLED a new draw (or a reuse) starts from none of them, so a step this draw
# skipped or failed never shows the previous draw's result (clip docs are merged on write).
CLIP_DRAW_EVIDENCE = (
    "dialogueAudio", "lipsyncStatus", "lipsyncReason", "lipsyncFit", "lipsyncAttempts", "lipsyncReportKey",
    "lipsyncVoice", "lipsyncDelivery", "lipsyncLanguage", "lipsyncTiming", "lipsyncFallback", "dialogueTiming",
    "dialogueLayers", "rawVideoKey", "lastFrameKey", "lastFrameUrl", "clipChecks", "audioQa", "visualQa",
    "redoSuggested", "revoice", "reusedFrom",
)


def clip_input_digest(submit: dict[str, Any], line: list[Any], model: str) -> str:
    """Everything that decides a shipped clip: the Seedance request, the line laid on it, the model."""
    import hashlib
    import json

    payload = json.dumps([model, submit, line], sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def spent_usd(clips: list[dict[str, Any]]) -> float:
    """Recorded cost of the plan's clips, redo history included (D8)."""
    total = 0.0
    for clip in clips:
        total += clip.get("costUsd") or 0
        total += (clip.get("endPicture") or {}).get("spentUsd") or 0  # the last pictures drawn for it, redos included
        total += sum(h.get("costUsd") or 0 for h in clip.get("history") or [])
    return total


def cost_unknown(clips: list[dict[str, Any]]) -> bool:
    """True when a finished clip, or a redo's earlier clip, has no recorded cost (D8).

    Seedance reports cost only through token usage; without it ``spent_usd`` counts the clip as
    free, so a chain must not go on trusting the cap.
    """
    for clip in clips:
        if clip.get("status") == "done" and clip.get("costUsd") is None:
            return True
        if any(h.get("videoKey") and h.get("costUsd") is None for h in clip.get("history") or []):
            return True
    return False


# --- S3-409 (C-03, owner decision D3): clip references equal to the keyframe's actual references -----------------------

KEYFRAME_REFS_VERSION = "rc4.s3-409.v1"
EFFECT_PREFIX = "FX:"  # W7 effect references: the clip adds its own (``story_abilities.effect_references``)
CHARACTER_PREFIX = "CHAR:"
# A character's sheet reaches a clip as two crops (face and head-to-toe, ``rc3_identity.choose(clip=True)``), so a
# keyframe-only character is counted as two references before it is added; that way ``fit_limit`` never has to drop a
# face crop of the shot's own characters to make room for it.
CHARACTER_REFERENCE_COST = 2


def _reference_cost(asset_id: str) -> int:
    return CHARACTER_REFERENCE_COST if asset_id.startswith(CHARACTER_PREFIX) else 1


def own_reference_ids(direction: dict[str, Any] | None, shot_id: Any) -> list[str] | None:
    """The shot's own assets: the direction shot's ``asset_ids`` (``build_plan``'s base), never the old R-5 extras that
    ``frame_reference_extras`` read from the storyboard text. None when the direction has no such shot."""
    for shot in (direction or {}).get("shots") or []:
        if isinstance(shot, dict) and shot.get("shot_id") == shot_id:
            return [a for a in dict.fromkeys(shot.get("asset_ids") or []) if isinstance(a, str) and a]
    return None


def keyframe_references(
    frame: dict[str, Any] | None,
    own_ids: list[str],
    asset_sources: dict[str, dict[str, Any]],
    limit: int = REFERENCE_LIMIT,
) -> dict[str, Any]:
    """S3-409: the clip's reference ids and pictures, read from the keyframe's actual ``references`` (its frame doc).

    Returns ``{"ids", "images", "record"}``:
    - ``ids``: the shot's own assets first, in their order and never trimmed (#999 D7); then every asset the keyframe
      was drawn with that the shot lacks (listeners, POV subjects), in the keyframe's order, while it fits ``limit``
      (a character counted as ``CHARACTER_REFERENCE_COST``); the rest are ``dropped``;
    - ``images``: for each keyframe asset sent, the picture the keyframe used (the sheet a crop was cut from, a state
      sheet, a zone view or a plate) and its ``stateKey``, so the clip's crops are cut from the same sheet;
    - ``record``: what was decided, for the clip doc.

    Effect references (``FX:``) are left to the clip's own W7 step. A keyframe asset that is no longer an asset source,
    or was recorded with no picture, is ``unavailable`` and not sent. With no recorded references (a keyframe drawn
    before ``references`` were stored) the clip keeps the shot's own assets (``source`` "own_only")."""
    own = [a for a in dict.fromkeys(own_ids or []) if isinstance(a, str) and a]
    recorded = (frame or {}).get("references")
    drawn: dict[str, dict[str, Any]] = {}
    for reference in recorded if isinstance(recorded, list) else []:
        if not isinstance(reference, dict):
            continue
        asset_id = reference.get("assetId")
        if not isinstance(asset_id, str) or not asset_id or asset_id.startswith(EFFECT_PREFIX) or asset_id in drawn:
            continue
        image = reference.get("sheetImageRef") if reference.get("crop") else reference.get("imageRef")
        drawn[asset_id] = {"imageRef": _text(image), "stateKey": reference.get("stateKey")}
    unavailable = [a for a, d in drawn.items() if a not in asset_sources or not d["imageRef"]]
    ids, added, dropped = list(own), [], []
    cost = sum(_reference_cost(a) for a in own)
    for asset_id in drawn:
        if asset_id in own or asset_id in unavailable:
            continue
        if cost + _reference_cost(asset_id) > limit:
            dropped.append(asset_id)
            continue
        ids.append(asset_id)
        added.append(asset_id)
        cost += _reference_cost(asset_id)
    images = {a: drawn[a] for a in ids if a in drawn and a not in unavailable}
    record = {
        "version": KEYFRAME_REFS_VERSION,
        "source": "keyframe" if drawn else "own_only",
        "own": own,
        "added": added,
        "dropped": dropped,
        "unavailable": unavailable,
        "keyframeIds": list(drawn),
    }
    return {"ids": ids, "images": images, "record": record}


def with_keyframe_images(
    asset_sources: dict[str, dict[str, Any]], images: dict[str, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """S3-409: the asset sources with each keyframe asset's picture replaced by the one the keyframe used (and its
    ``stateKey`` when it had one). Other sources are the same objects; the input is not changed."""
    out = dict(asset_sources)
    for asset_id, image in images.items():
        if asset_id not in out or not image.get("imageRef"):
            continue
        entry = {**out[asset_id], "imageRef": image["imageRef"]}
        if image.get("stateKey"):
            entry["stateKey"] = image["stateKey"]
        out[asset_id] = entry
    return out


def reference_mismatches(frame: dict[str, Any] | None, clip_references: list[dict[str, Any]],
                         allowed_extra: list[str] | tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """S3-409's measure, both ways (review M-3): each asset the keyframe was drawn with (effects aside) that the clip was
    not sent (``missing``) or was sent with another picture (``picture``), and each asset the clip was sent that the
    keyframe was not drawn with (``extra``), unless it is in ``allowed_extra`` (the shot's own assets, which are never
    trimmed; ``own_not_drawn`` lists them). A crop is compared by the sheet it was cut from. Empty means 0 mismatches;
    whether anything was compared at all is the caller's (``keyframeRefs.measured``)."""
    def picture(reference: dict[str, Any]) -> str:
        return _text(reference.get("sheetImageRef") if reference.get("crop") else reference.get("imageRef"))

    sent: dict[str, set[str]] = {}
    for reference in clip_references or []:
        if isinstance(reference, dict) and reference.get("assetId"):
            sent.setdefault(reference["assetId"], set()).add(picture(reference))
    out = []
    seen: set[str] = set()
    for reference in (frame or {}).get("references") or []:
        if not isinstance(reference, dict):
            continue
        asset_id = reference.get("assetId")
        if not asset_id or str(asset_id).startswith(EFFECT_PREFIX) or asset_id in seen:
            continue
        seen.add(asset_id)
        if asset_id not in sent:
            out.append({"assetId": asset_id, "kind": "missing"})
        elif picture(reference) not in sent[asset_id]:
            out.append({"assetId": asset_id, "kind": "picture", "keyframe": picture(reference),
                        "clip": sorted(sent[asset_id])})
    allowed = set(allowed_extra or ())
    out.extend({"assetId": a, "kind": "extra"} for a in sent
               if a not in seen and not str(a).startswith(EFFECT_PREFIX) and a not in allowed)
    return out


def own_not_drawn(frame: dict[str, Any] | None, clip_references: list[dict[str, Any]],
                  own_ids: list[str] | tuple[str, ...]) -> list[str]:
    """The shot's own assets the clip was sent that its keyframe was not drawn with (for example a character who arrives
    during the shot, or one the keyframe's reference budget left out): not mismatches, but listed for the benchmark."""
    drawn = {r.get("assetId") for r in (frame or {}).get("references") or [] if isinstance(r, dict)}
    own = set(own_ids or ())
    return list(dict.fromkeys(r["assetId"] for r in clip_references or []
                              if isinstance(r, dict) and r.get("assetId") in own and r["assetId"] not in drawn))
