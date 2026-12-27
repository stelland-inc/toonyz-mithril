"""Spatial ownership, stage 2F: which Staging a Direction, a picture and a clip stand on (``rc4_staging_versions_enabled``,
off everywhere and in no profile).

**Why.** ``sceneGraphDigest`` names the Direction the scenes were staged for, never the scenes themselves: Staging changed
under the same words keeps it. An approval then still stood, and a picture drawn from the earlier positions was still "current"
and went into the video. This must be closed before anybody can have one scene staged again (stage 4).

**What is stored** (written only with the switch on):

- ``directions/{d}.stagingRecord``: ``{schema, digest, shots{shotId: digest}, scenes{sceneId: versionId}, changedAt?,
  changed?{shotId: at}}``. ``digest`` names all the scenes as they are now; ``shots`` what each shot takes from Staging;
  ``changed`` the last time a shot's own data changed after it was first staged;
- ``directions/{d}/sceneVersions/{versionId}``: one scene as staged, never changed once written; going back to it gives the
  same content. The scene the readers use stays in ``sceneGraphs``; ``scenes`` says which version that is;
- ``approval.stagingDigest``: the Staging that was approved;
- ``stagingShot`` on a frame or a clip: what its shot took from Staging when it was made, and the picture or video it is of.

**Two places only compute a digest**: where the scenes are written (the Direction job, a review answer, ``versioned``).
Everything else compares stored values, so a new release of the walk never makes a picture stale by itself, and a reader's
changed copy of the scenes (names, sides) is never mistaken for a change of Staging. For the same reason a shot keeps its
stored digest unless the scenes before and after the change, read alike, give it different ones.

**A shot's digest covers** its own staged entry, everything at its start and at its end, the scene's places, openings and
look, how many shots run on without a cut, and the same of the shots its picture is planned from: the one before it in the
chain of pictures (on into the next scene at the same place) and those whose view it may come back to
(``rc3_world_model.comes_back_to``), with the one before each. Narrower choices missed changes that reach the request (54
stored shots and the review of 2026-12-23), so a shot may be marked although its picture would come out the same.

**Unknown is never called stale or current**: a picture with no ``stagingShot`` counts as before, unless its shot's data is
known to have changed after it was drawn. A Direction without a record is not checked at all.

Pure but for ``on`` (the setting): no store, no clock.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)

SCHEMA = "rc4.staging_versions.v1"
FIELD = "stagingRecord"  # on a Direction
VERSIONS = "sceneVersions"  # the collection under a Direction, and in ``versioned`` what goes into it
STAMP = "stagingShot"  # on a frame or a clip
ASKED = "stagingAsked"  # on a clip: what its render was asked with, for a job that is taken up again
APPROVED = "stagingDigest"  # in a Direction's approval
CURRENT, STALE, UNKNOWN = "current", "stale", "unknown"
# A shot whose scene has no staging anybody can read: the request goes without, whatever the reason.
NOT_STAGED = "not_staged"

NOT_APPROVED = "staging_not_approved"
NOT_APPROVED_MESSAGE = "The positions changed after this direction was approved. Look at them and approve the direction again."
CHANGED = "staging_changed"
CHANGED_MESSAGE = "The positions changed since they were loaded. Look at them again."


class StagingChangedError(Exception):
    """The Staging is not the one the change was made for."""

    code = CHANGED

    def __init__(self) -> None:
        super().__init__(CHANGED_MESSAGE)


def on(settings: Any = None) -> bool:
    if settings is None:
        from app.config import get_settings

        settings = get_settings()
    return bool(getattr(settings, "rc4_staging_versions_enabled", False))


def _digest(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=repr)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


# --- what is written ---------------------------------------------------------------------------------------------------


def _walked(graph: dict[str, Any]) -> list[dict[str, Any]]:
    """The scene's states, from the engine that owns the graph (``rc3_blocking._engine``): the readers' registry is filled in
    worker processes only, and a review answer is written by the API."""
    from app.core import rc3_blocking

    return rc3_blocking._engine(graph)[1](graph)[0]


def scene_shots(scene_record: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """What each shot of one stored scene holds by itself: ``{shotId: {digest, before (the shot before it here), view}}``.
    ``digest`` is ``NOT_STAGED`` for each shot of a scene no reader can use. ``view``: ``_view``."""
    from app.core import rc3_scene_graph as sg

    entry = scene_record or {}
    graph = entry.get("graph")
    scene, shots = sg._scene(graph), _shots_of(entry)
    unusable = {s["shot_id"]: {"digest": NOT_STAGED, "before": None, "view": None} for s in shots}
    if not graph or entry.get("error"):
        return unusable
    try:
        starts = _walked(graph)
        ends = [_walked(sg.up_to_shot(graph, i))[-1] for i in range(len(shots))]  # ``starts[i + 1]`` is after the next cut
        if len(starts) != len(shots) + 1:
            raise ValueError("the scene does not name every shot")
    except Exception:  # noqa: BLE001 - every reader of this scene goes without it too (``scene_states``)
        logger.warning("[RC4-STAGING] a staged scene could not be walked for its shots' digests", exc_info=True)
        return unusable
    room = (((graph.get("stamp") or {}).get("reader") or {}) if isinstance(graph, dict) else {}).get("geo")
    out: dict[str, dict[str, Any]] = {}
    running = 0  # how many shots run on without a cut, this one included (``transition_into``)
    for i, shot in enumerate(shots):
        runs_on = i > 0 and (shot.get("transition_in") or {}).get("kind") == "continuous"
        running = running + 1 if runs_on else 1
        out[shot["shot_id"]] = {"digest": _digest({
            "shot": shot, "start": starts[i], "end": ends[i], "places": scene.get("geography"), "look": scene.get("look"),
            "room": room, "running": running}), "before": shots[i - 1]["shot_id"] if i else None, "view": _view(shot, starts[i])}
    return out


def _view(shot: dict[str, Any], state: dict[str, Any]) -> tuple[frozenset[Any], frozenset[Any]]:
    """``(who is where and how as a shot starts, what its camera may look toward)``. ``rc3_world_model.comes_back_to`` calls two
    shots one view only when those they frame are at the same spots, the same way, and both look toward the same. Whom a shot
    frames is read after its shown words, which are not in the scene: anybody at one spot in both is enough. They turn the
    camera only when they leave out whom it looked toward: then toward the one zone where the others are, or, with others in
    several, toward one of them (``rc4_shot_agreement._looks_at_those_left``)."""
    people = {str(who): c for who, c in (state.get("characters") or {}).items()}
    toward = str((shot.get("camera") or {}).get("toward") or "")
    framed = {str(f.get("entity_id")) for f in shot.get("in_frame") or [] if isinstance(f, dict)}
    # Toward somebody a door still hides that the shot opens, the camera looks at that door (``_unseen_at_start``).
    aims = {toward, *(str(e.get("target")) for e in shot.get("events") or [] if isinstance(e, dict) and e.get("verb") == "open")}
    if toward in framed:
        left = (framed | {who for who, c in people.items() if c.get("zone")}) - {toward}
        zones = {str((people.get(who) or {}).get("zone")) for who in left}
        aims |= zones | (left if len(zones) > 1 else set())
    return (frozenset((who, str(c.get("zone")), str(c.get("posture"))) for who, c in people.items() if c.get("zone")),
            frozenset(aims))


def _may_be_one_view(a: tuple[frozenset[Any], frozenset[Any]] | None, b: tuple[frozenset[Any], frozenset[Any]] | None) -> bool:
    return bool(a and b and a[0] & b[0] and a[1] & b[1])


def shots_of(scenes: dict[str, Any] | None, direction: dict[str, Any] | None) -> dict[str, str]:
    """``{shotId: digest}`` of all the scenes: what each shot's request takes from them, the shots its picture is planned
    from included. ``direction``: the Direction's own shots, which say what follows what."""
    from app.core import rc3_world_model as wm

    own = {shot_id: held for record in (scenes or {}).values() for shot_id, held in scene_shots(record).items()}
    def before(shot_id: str) -> str | None:  # also of a shot nobody staged: the walk back goes past it
        return wm.chain_previous(direction, shot_id) or (own.get(shot_id) or {}).get("before")

    def holds(shot_id: str | None) -> str | None:
        return (own.get(shot_id) or {}).get("digest") if shot_id else None

    out = {}
    for shot_id, held in own.items():
        views, at, seen = [], before(shot_id), {shot_id}
        while held["view"] and at and at not in seen and len(seen) <= wm.SAME_VIEW_WITHIN:
            seen.add(at)
            if at in own and _may_be_one_view(own[at]["view"], held["view"]):
                views.append([at, holds(at), holds(before(at))])
            at = before(at)
        out[shot_id] = held["digest"] if held["digest"] == NOT_STAGED else _digest(
            [held["digest"], holds(before(shot_id)), views])
    return out


def version_id(scene_id: Any, scene_record: dict[str, Any] | None) -> str:
    """Named by its content, so the same content is one version."""
    return f"{str(scene_id).replace('/', '_')}.{_digest(scene_record)}"


def staging_digest(versions: dict[str, str]) -> str:
    return _digest(versions)


def _versions(scenes: dict[str, Any]) -> dict[str, str]:
    return {sid: version_id(sid, record) for sid, record in scenes.items()}


def digest_now(direction_doc: dict[str, Any] | None) -> str:
    """Names all the scenes as they are stored now, whether or not the Direction keeps a record: what a change is made for
    (``versioned``'s ``base``)."""
    return staging_digest(_versions((direction_doc or {}).get("sceneGraphs") or {}))


def known(direction_doc: dict[str, Any] | None) -> dict[str, Any] | None:
    """The Direction's stored record, or None (never written, or of another schema)."""
    record = (direction_doc or {}).get(FIELD)
    return record if isinstance(record, dict) and record.get("schema") == SCHEMA else None


def record_for(scenes: dict[str, Any] | None, direction: dict[str, Any] | None, before: dict[str, Any] | None = None,
               at: str | None = None) -> dict[str, Any]:
    """The ``stagingRecord`` of ``scenes`` (``sceneGraphs`` about to be stored) of ``direction`` (the Direction's own
    ``direction``). ``before``: the Direction document as it is now, when its Staging changes at ``at``; its shots whose data
    changes are named in ``changed``."""
    scenes = scenes or {}
    versions = _versions(scenes)
    now = shots_of(scenes, direction)
    if before is None:
        return {"schema": SCHEMA, "digest": staging_digest(versions), "scenes": versions, "shots": now}
    old_scenes = before.get("sceneGraphs") or {}
    was, stored = shots_of(old_scenes, direction), known(before)
    if stored is None or stored.get("scenes") != _versions(old_scenes):
        # Never recorded, or the scenes were written without their record: what was there is read again.
        stored = {**record_for(old_scenes, direction),
                  **{k: v for k, v in (stored or {}).items() if k in ("changed", "changedAt")}}
    shots = {s: stored["shots"].get(s, d) if was.get(s) == d else d for s, d in now.items()}
    changed = {s for s in {*shots, *stored["shots"]} if shots.get(s) != stored["shots"].get(s)}
    digest = staging_digest(versions)
    out = {"schema": SCHEMA, "digest": digest, "scenes": versions, "shots": shots}
    when = {**(stored.get("changed") or {}), **{s: at for s in changed}}
    if when:
        out["changed"] = when
    if digest != stored["digest"]:
        out["changedAt"] = at
    elif stored.get("changedAt"):
        out["changedAt"] = stored["changedAt"]
    return out


def _shots_of(scene_record: dict[str, Any] | None) -> list[dict[str, Any]]:
    from app.core import rc3_scene_graph as sg

    return [s for s in sg._scene((scene_record or {}).get("graph")).get("shots") or []
            if isinstance(s, dict) and s.get("shot_id")]


def version_docs(scenes: dict[str, Any] | None, record: dict[str, Any], *, at: str, reason: str,
                 before: dict[str, Any] | None = None, **why: Any) -> dict[str, dict[str, Any]]:
    """``{versionId: document}`` to store for ``scenes`` under ``record``: every scene when first staged, else the changed
    ones, each with the version it replaces (stored too when it never was, so there is one to go back to)."""
    old = (before or {}).get("sceneGraphs") or {}
    old_versions = _versions(old)
    stored = known(before)
    kept = set(((stored or {}).get("scenes") or {}).values())
    out: dict[str, dict[str, Any]] = {}

    def add(sid: str, content: Any, vid: str, parent: str | None, reason: str, **why: Any) -> None:
        out[vid] = {"schema": SCHEMA, "sceneId": sid, "part": "staging", "versionId": vid, "parentVersionId": parent,
                    "content": copy.deepcopy(content), "reason": reason, "at": at, **why}

    for sid, content in (scenes or {}).items():
        vid, was = record["scenes"][sid], old_versions.get(sid)
        if vid == was:
            continue
        if was is not None and was not in kept:
            add(sid, old[sid], was, None, "before_change")
        add(sid, content, vid, was, reason, **why)
    return out


def versioned(direction_doc: dict[str, Any], fields: dict[str, Any], *, at: str, reason: str, base: str | None = None,
              **why: Any) -> dict[str, Any]:
    """``fields`` about to be written on a stored Direction, with the record that goes with their ``sceneGraphs`` (every
    scene) and, under ``VERSIONS``, the versions the store creates in the same transaction (it never writes that key on the
    Direction). As they are when they change no scene or the Direction keeps no record (``tracked``).

    ``base``: the record's ``digest`` the change was made for; another Staging now raises ``StagingChangedError``. The approval is
    never written here: it names the Staging it approved, so it stops standing by itself."""
    scenes = fields.get("sceneGraphs")
    if base is not None and base != digest_now(direction_doc):
        raise StagingChangedError()
    if scenes is None or not tracked(direction_doc):
        return fields
    record = record_for(scenes, fields.get("direction") or direction_doc.get("direction"), direction_doc, at)
    return {**fields, FIELD: record,
            VERSIONS: version_docs(scenes, record, at=at, reason=reason, before=direction_doc, **why)}


def tracked(direction_doc: dict[str, Any] | None) -> bool:
    """Whether a write of this Direction's scenes keeps the record: the switch is on, or the Direction has one already (a
    record left behind by the scenes would call an earlier picture current)."""
    return on() or known(direction_doc) is not None


# --- what is compared --------------------------------------------------------------------------------------------------


def _when(value: Any) -> datetime | None:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _before(made: Any, changed: Any) -> bool:
    """Made before the change; a time that cannot be read is taken as before it."""
    made, changed = _when(made), _when(changed)
    return made is None or changed is None or made < changed


def approval_stands(direction_doc: dict[str, Any] | None) -> bool:
    """Whether the Direction's approval is of the Staging it has now. True with the switch off, without a record, and without
    an approval (whether there must be one is the caller's rule). An approval that names no Staging (made with the switch
    off) stands when nothing changed since. Stage 4A: nor does it stand once a question about the positions was answered after it
    (``rc4_position_review.approval_stands``)."""
    from app.core import rc4_position_review

    if (direction_doc or {}).get("approval") and not rc4_position_review.approval_stands(direction_doc):
        return False
    record = known(direction_doc)
    approval = (direction_doc or {}).get("approval")
    if record is None or not isinstance(approval, dict) or not approval or not on():
        return True
    if approval.get(APPROVED) is not None:
        return approval[APPROVED] == record.get("digest")
    return not record.get("changedAt") or not _before(approval.get("approvedAt"), record["changedAt"])


def staged(direction_doc: dict[str, Any] | None) -> dict[str, Any] | None:
    """The record pictures and clips are compared with; None (compare nothing) with the switch off or without a record."""
    return known(direction_doc) if on() else None


def shot_digest(record: dict[str, Any], shot_id: Any) -> str:
    """What the shot takes from Staging now; a shot the record does not name is not staged."""
    return (record.get("shots") or {}).get(shot_id, NOT_STAGED)


def stamp(direction_doc: dict[str, Any] | None, shot_id: str, key: str, made: str | None) -> dict[str, Any]:
    """The field a frame (``key`` ``imageKey``) or a clip (``videoKey``) is written with: what its shot took from Staging in
    the Direction the job read; ``{}`` when nothing is compared."""
    record = staged(direction_doc)
    if record is None:
        return {}
    return {STAMP: {"schema": SCHEMA, "digest": shot_digest(record, shot_id), key: made}}


def asked(direction_doc: dict[str, Any] | None, shot_id: str, job_id: str,
          in_flight: dict[str, Any] | None = None) -> dict[str, Any]:
    """The field a clip is written with before its render is asked for: what its shot takes from Staging now. A job that
    goes on with a render it already asked for (``in_flight``: the clip as stored) keeps what it asked with, None if that was
    not recorded. ``{}`` when nothing is compared."""
    record = staged(direction_doc)
    if record is None:
        return {}
    if in_flight is not None:
        was = in_flight.get(ASKED)
        return {ASKED: was if isinstance(was, dict) and was.get("jobId") == job_id else None}
    return {ASKED: {"schema": SCHEMA, "digest": shot_digest(record, shot_id), "jobId": job_id}}


def asked_for_other(was_asked: dict[str, Any], direction_doc: dict[str, Any] | None, shot_id: str) -> bool:
    """For a job that goes on with its paid render (``was_asked``: ``asked``): whether that was asked for with other Staging
    than the Direction has, and has approved, now. Such a render is finished and kept; nothing more is paid for it."""
    record = staged(direction_doc)
    if record is None:
        return False
    was = was_asked.get(ASKED) or {}
    return not approval_stands(direction_doc) or was.get("digest") != shot_digest(record, shot_id)


def draw_stale(clip: dict[str, Any] | None, video_key: str | None, record: dict[str, Any] | None) -> bool:
    """``clip_stale`` for one take of the clip, its current one or an earlier one in its history: a cut may use either."""
    clip = clip or {}
    took = clip if clip.get("videoKey") == video_key else next(
        (h for h in clip.get("history") or [] if isinstance(h, dict) and h.get("videoKey") == video_key), None)
    return took is not None and made_state(took, clip.get("shotId"), record, "videoKey") == STALE


def stamp_asked(was_asked: dict[str, Any], key: str, made: str | None) -> dict[str, Any]:
    """``stamp`` for a clip, from its ``asked`` field."""
    if ASKED not in was_asked:
        return {}
    was = was_asked[ASKED]
    return {STAMP: None if was is None else {"schema": SCHEMA, "digest": was.get("digest"), key: made}}


def carried(previous: dict[str, Any] | None, key: str, made: str | None) -> dict[str, Any]:
    """The stamp of an output remade without its Staging (a line voiced again over the same render): the earlier one's."""
    was = (previous or {}).get(STAMP)
    if not isinstance(was, dict):
        return {}
    own = was.get(key) == (previous or {}).get(key)
    return {STAMP: {**was, key: made} if own else None}


def made_state(made: dict[str, Any] | None, shot_id: Any, record: dict[str, Any] | None, key: str) -> str:
    """``CURRENT``, ``STALE`` or ``UNKNOWN``: a frame or clip against its shot's Staging now (``record``: ``staged``)."""
    if record is None:
        return UNKNOWN
    made = made or {}
    now = shot_digest(record, shot_id)
    was = made.get(STAMP)
    if isinstance(was, dict) and was.get("schema") == SCHEMA and was.get(key) and was[key] == made.get(key):
        return CURRENT if was.get("digest") == now else STALE
    changed = (record.get("changed") or {}).get(shot_id)
    return STALE if changed and _before(made.get("drawnAt"), changed) else UNKNOWN


def frame_stale(frame: dict[str, Any] | None, record: dict[str, Any] | None) -> bool:
    return made_state(frame, (frame or {}).get("shotId"), record, "imageKey") == STALE


def clip_stale(clip: dict[str, Any] | None, record: dict[str, Any] | None) -> bool:
    return made_state(clip, (clip or {}).get("shotId"), record, "videoKey") == STALE


def stale_shots(direction_doc: dict[str, Any] | None, frames: list[dict[str, Any]]) -> list[str]:
    """The shots whose picture was drawn from other Staging than the shot has now, in the given order."""
    record = staged(direction_doc)
    return [f["shotId"] for f in frames if f.get("shotId") and frame_stale(f, record)]
