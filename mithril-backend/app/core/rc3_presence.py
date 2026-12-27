"""SC-2c: the staging engine keeps everyone present in a shot (behind SC-2's blocking prompt switch, off everywhere;
``rc3_staging.stage_scenes``'s ``presence``).

Two paid checks on QA-S1 (SC-2 P1, SC-2b V3) showed that with ``faces_seen`` in the staging payload the model cuts a
shot's ``in_frame`` down to its ``faces_seen`` in the three-person scene, under both wordings of the BLOCKING rules: the
witnesses leave the frame, and their performances and reactions with them. Prompt wording alone does not stop it, so the
v4 staging pass checks every first reply here and sends what it finds through its one existing repair call.

``check`` finds, for each shot, the characters who must be in it and are not: in ``in_frame`` with a performance.

- **The scene's cast** is the scene's beats' ``actor_refs`` (the approved script), never the reply. A scene with more than
  ``MAX_CAST`` characters or ``MAX_SHOTS`` shots is not checked (``skipped: "bounds"``).
- **acts**: an actor of an ``action`` or ``reaction`` beat among the shot's ``primary_beat_ids`` (the direction's shot).
  A dialogue line may be heard from off screen, so a speaker is never required for the line alone.
- **witness**: in a shot where two or more cast members act (action or reaction beats: something passes between people
  in one place), every other cast member who is there at that point of the scene. "There" is the only thing the engine's
  verified walk of the reply is used for, and only to *exclude*: a witness the walk has not yet brought in or has
  already taken out (a sourced ``enter`` or ``exit``) at the start of the shot and at its end is not required, so the
  check never asks for someone the story has away. An actor is required whatever the walk says.

``faces_seen`` is not read: a wanted face left out of the frame is the blocking plan's ``FACE_NOT_STAGED`` (advice), and
the trimming this answers is of the people *outside* ``faces_seen``.

Nothing reads model-written text (composition, acting notes, descriptions), and the reply's own event salience is never
read (paid check analysis E-3: a reply could escape it by labelling its events low). The input's two-or-more-actors
shot is the structural stand-in for "its high-salience event", which only the text could tell.

**Nothing is invented.** The engine never writes an ``in_frame`` entry or a performance. ``violations`` turns the
findings into repair violations (``PRESENCE_DROPPED``, IDs and fixed words only, at most ``MAX_SENT``; an actor is asked
for their own action, a witness for a reaction to the shot's event, CD-67); the model writes the repair, and
``rc3_staging.stage_scenes`` verifies it as any repair (``verify_repair``), then refuses it here too when it takes out of a
shot someone the first reply had in it, or changes anything else (``scope_reasons``, SC2C-R-H1). What stays open after
that is recorded (``record``) for review.

Activation (the switch also carries SC-2's rules; turning it on is the owner's decision, never because tests pass):
AC-SC2C-1, the SC-2c paid check on QA-S1 run on the owner's own yes and not refuted; AC-SC2C-2, SC-2c independently
reviewed and merged through a gated batch; AC-SC2C-3, the owner decides whether an open presence check blocks approval
(today it is advice: no review item, no check code); AC-SC2C-4, the owner accepts the cost (one extra repair call for a
scene nothing else sent to repair); AC-SC2C-5, the two-or-more-actors stand-in for "high-salience" looked at on a real
episode cleared by P6, or accepted as is. The register: intent/rc3-step3-foundation/activation-register.md, "SC-2c".

Pure: no I/O, no settings, no provider.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from app.core import rc3_first_picture

CODE = "PRESENCE_DROPPED"
VERSION = 3  # 2: CD-67 wording, the witness bound (SC2C-R-M1), the repair scope (SC2C-R-H1); 3: an actor's beats
# (``beats``: a reaction-beat actor is asked for, and held to, a reaction; CD-69, SC2C-R-M5)

# Bounds. A real scene has a handful of characters and fewer than twenty shots; the check runs on no larger scene.
MAX_CAST = 12
MAX_SHOTS = 40
MAX_ID = 64
# At most this many violations go to the repair, and at most this many findings are stored (the rest are counted).
MAX_SENT = 8
MAX_STORED = 24
# SC2C-R-M1: at most this many witness findings per shot, so a repair never adds more than two watching bodies to a
# shot (the observed trims drop one); and a witness is required only where the first reply framed them in a
# neighbouring shot (see ``check``).
MAX_WITNESSES = 2
# SC2C-R-L1: only IDs of these shapes reach a message; a finding with another shot or character ID is not made. With
# them a message is at most ``MAX_MESSAGE`` characters.
_SHOT_ID = re.compile(r"[A-Za-z0-9_]{1,64}")
_CHAR_ID = re.compile(r"C_[A-Za-z0-9_]{1,62}")
MAX_MESSAGE = 1024
LOST_MARK = "(presence check, SC-2c)"

ACTS, WITNESS = "acts", "witness"
_VISIBLE = frozenset({"action", "reaction"})
# CD-69 (SC2C-R-M5): what an actor does in the shot, from the kinds of their visible beats there: ``action`` (action
# beats only), ``reaction`` (reaction beats only) or ``both``. A reaction-beat actor's natural performance reacts to
# someone else's event, so they are asked for, and held to, a reaction (as a witness is); only an action-only actor is
# asked for their own action and refused when put back as a reaction (SC2C-R-L5).
ACTION, REACTION, BOTH = "action", "reaction", "both"
# SC2C-R-L6: an event index as every consumer writes it (``f"{shot}#{k}"``): ASCII, canonical, no sign or padding.
_INDEX = re.compile(r"0|[1-9][0-9]{0,5}")
_ORDER = {ACTS: 0, WITNESS: 1}


def _ok_id(value: Any) -> bool:
    """A character ID: ``C_``, as SC-2's cast (``rc3_staging._scene_cast``), letters, digits and ``_`` only, at most
    ``MAX_ID`` characters; an item or a place in ``actor_refs`` is never required in the frame."""
    return isinstance(value, str) and bool(_CHAR_ID.fullmatch(value))


def _ok_shot(value: Any) -> bool:
    return isinstance(value, str) and bool(_SHOT_ID.fullmatch(value))


def _index(text: str) -> int | None:
    """SC2C-R-L6: the event index ``text`` writes, or None: only the canonical ASCII form counts (``1``, never ``01``,
    ``١`` or ``²``), so a reaction is read exactly as the blocking plan and the scene graph read it, and no digit
    ``str.isdigit`` accepts can make ``int`` raise."""
    return int(text) if _INDEX.fullmatch(text) else None


def _events(shot: dict[str, Any]) -> list[dict[str, Any]]:
    """A staged shot's events (for the reaction a witness is asked for, and the repair's scope)."""
    return _dicts(shot.get("events"))


def _dicts(value: Any) -> list[dict[str, Any]]:
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def _scene(reply: Any) -> dict[str, Any]:
    scene = reply.get("scene") if isinstance(reply, dict) else None
    return scene if isinstance(scene, dict) else {}


def cast_of(scene: dict[str, Any]) -> list[str]:
    """The scene's characters, in script order, once each: every character ``actor_refs`` entry of its beats."""
    out: dict[str, None] = {}
    for beat in _dicts((scene or {}).get("beats")):
        for ref in beat.get("actor_refs") or []:
            if _ok_id(ref):
                out.setdefault(ref, None)
    return list(out)


def _kept(shot: dict[str, Any]) -> dict[str, list[str]]:
    """Who a staged shot has in ``in_frame`` and who has a performance in it."""
    framed = {x.get("entity_id") for x in _dicts(shot.get("in_frame"))}
    performing = {x.get("entity_id") for x in _dicts(shot.get("performances"))}
    return {"in_frame": sorted(x for x in framed if isinstance(x, str)),
            "performance": sorted(x for x in performing if isinstance(x, str))}


def _there(states: list[Any], ends: list[Any], index: int, cid: str) -> bool:
    """Whether the walk has someone present at the start of shot ``index`` or at its own end: after its last event. The next
    shot's start is not that end: whoever has come in by the time of its first picture was not in this shot."""
    for state in (states[index], ends[index] or {}):
        characters = (state or {}).get("characters") if isinstance(state, dict) else None
        person = characters.get(cid) if isinstance(characters, dict) else None
        if isinstance(person, dict) and person.get("present"):
            return True
    return False


def check(scene: dict[str, Any], shots: list[dict[str, Any]], reply: Any, result: dict[str, Any] | None,
          frames: Any = None, watchers: Any = None, first_picture: bool = False,
          unseen: dict[str, frozenset[str]] | None = None, told_of: dict[str, frozenset[str]] | None = None) -> dict[str, Any]:
    """``{skipped, findings}`` for one staged scene. ``scene`` is the script scene, ``shots`` the direction's shots of
    the scene, ``reply`` the staging reply and ``result`` the engine's evaluation of it (``states``, ``ends``).
    Each finding is ``{shot, entity, reason, missing, actors, eventCount, beats}``: ``reason`` is acts or witness,
    ``beats`` what an actor does there (``action``, ``reaction`` or ``both``; None for a witness, CD-69), ``missing``
    what the reply lacks (in_frame, performance), ``actors`` the shot's acting cast for a witness (else empty) and
    ``eventCount`` how many events the reply's shot has (a witness is asked to react to one of them). Ordered by shot, then reason,
    then the cast's order. ``skipped`` is ``bounds``, ``unwalked`` or ``no_frame`` (see below), else None.

    The witness bound (SC2C-R-M1): a witness is required only when ``frames`` (the first reply; ``reply`` itself by
    default) had them in ``in_frame`` of the shot before or after: the observed failure is a person cut from the middle
    of a run of shots that show them, and a person the reply never framed nearby (a crowded room, a close shot of two
    hands) is not asked for. Then at most ``MAX_WITNESSES`` witness findings per shot, in the cast's order. Like the walk,
    ``frames`` can only take a witness out, never add one.

    ``watchers`` (CD-104, ``rc3_watchers.Watchers``): a watcher of a dream, memory or vision whom the shot does not place
    (no action beat of theirs and no line of theirs said aloud there) is never required in it, as an actor or as a
    witness, and their reaction there does not count as someone acting in it, so it never makes the others witnesses
    either (CD104R-Low-3, accepted); a shot that places them is checked as before. None: as before.

    ``first_picture`` (``rc3_staging_first_picture_enabled``): a reply can say an act was over when the shot's picture is taken.
    Whom the walk has out of the whole shot because they had left by then, or are still outside the door they open, is no actor of it
    (``rc3_first_picture.gone``): asking for them would put somebody the story has away into the picture. Nor is anybody, actor or
    witness, who is behind a shut door from all the shot frames (``rc3_first_picture.shut_away``). False: as before.

    ``unseen`` (``rc4_position_names_enabled``): ``{shot_id: who}`` whom Direction's own positions say the shot does not show. The beat's
    actor or not, asking for them would make the staging contradict the Direction it stages. They still act there, so others can
    witness it. Whom of the beats' actors the reply does leave out for that reason is told as ``unseen``. None: as before.

    ``told_of`` (the same switch): ``{shot_id: who}`` whom Direction has in the shot at all. A witness is only somebody of them: being
    somewhere in the scene, perhaps two rooms away, does not make anybody one. An actor is asked for whatever it says. Who would have been
    asked for and is left out of the picture is told as ``unlisted``, should Direction have forgotten them. A shot it does not have, or
    None: as before."""
    cast = cast_of(scene)
    direction = _dicts(shots)
    if len(cast) > MAX_CAST or len(direction) > MAX_SHOTS:
        return {"skipped": "bounds", "findings": []}
    if len(cast) < 1:
        return {"skipped": None, "findings": []}
    states = list((result or {}).get("states") or [])
    staged = _dicts(_scene(reply).get("shots"))
    ends = rc3_first_picture.ends(result)
    if not staged or len(states) != len(staged) or len(ends) != len(staged):
        # An engine failure or a passthrough has no walk: nothing here can tell who is there (the engine reports it).
        return {"skipped": "unwalked", "findings": []}
    # What the reply's schema has: a staging without the PERFORMANCE gate has no performances to require.
    parts = [part for part, key in (("in_frame", "in_frame"), ("performance", "performances"))
             if any(key in shot for shot in staged)]
    if "in_frame" not in parts:
        return {"skipped": "no_frame", "findings": []}
    index = {s.get("shot_id"): i for i, s in enumerate(staged)}
    framed_shots = _dicts(_scene(reply if frames is None else frames).get("shots"))
    framed = [{x.get("entity_id") for x in _dicts(s.get("in_frame"))} for s in framed_shots]

    def nearby(i: int, cid: str) -> bool:
        return any(0 <= j < len(framed) and cid in framed[j] for j in (i - 1, i + 1))

    beats = {b.get("beat_id"): b for b in _dicts(scene.get("beats"))}
    members = set(cast)

    def shut_away(i: int, cid: str, acts_here: bool) -> bool:
        return first_picture and rc3_first_picture.shut_away(_scene(reply), staged, states, ends, i, cid, acts_here)

    findings: list[dict[str, Any]] = []
    left_out: list[dict[str, Any]] = []
    unlisted: list[dict[str, Any]] = []
    for shot in direction:
        shot_id = shot.get("shot_id")
        if shot_id not in index or not _ok_shot(shot_id):
            continue  # a shot staging left out is the engine's and the plan's to report; a malformed id is never used
        i = index[shot_id]
        # CD-104: the watchers this shot does not place are not in it: neither required nor counted as acting there.
        away = watchers.away(scene.get("scene_id"), beats, shot) if watchers else frozenset()
        hidden = (unseen or {}).get(str(shot_id), frozenset())
        of_shot = (told_of or {}).get(str(shot_id))
        actors: dict[str, set[str]] = {}
        for beat_id in shot.get("primary_beat_ids") or []:
            beat = beats.get(beat_id) or {}
            if beat.get("kind") in _VISIBLE:
                for ref in beat.get("actor_refs") or []:
                    if ref in members and ref not in away:
                        actors.setdefault(ref, set()).add(beat["kind"])
        if first_picture:
            actors = {cid: kinds for cid, kinds in actors.items()
                      if not rc3_first_picture.gone(states, ends, i, staged, cid) and not shut_away(i, cid, True)}
        wanted: dict[str, str] = {cid: ACTS for cid in actors if cid not in hidden}
        kept = _kept(staged[i])
        if len(actors) >= 2:
            for cid in cast:
                if cid not in wanted and cid not in away and cid not in hidden and _there(states, ends, i, cid) and nearby(i, cid) and not shut_away(i, cid, False):
                    if of_shot is None or cid in of_shot:
                        wanted[cid] = WITNESS
                    elif cid not in kept["in_frame"]:
                        unlisted.append({"shot": shot_id, "entity": cid})
        events = len(_events(staged[i]))
        left_out += [{"shot": shot_id, "entity": cid} for cid in actors if cid in hidden and cid not in kept["in_frame"]]
        witnesses = 0
        for cid, reason in wanted.items():
            missing = [part for part in parts if cid not in kept[part]]
            if not missing or (reason == WITNESS and witnesses >= MAX_WITNESSES):
                continue
            witnesses += reason == WITNESS
            kinds = actors.get(cid, set())
            does = None if reason == WITNESS else BOTH if len(kinds) > 1 else next(iter(kinds))
            findings.append({"shot": shot_id, "entity": cid, "reason": reason, "missing": missing,
                             "actors": list(actors) if reason == WITNESS else [], "eventCount": events,
                             "beats": does})
    position = {cid: n for n, cid in enumerate(cast)}
    order = {s.get("shot_id"): n for n, s in enumerate(direction)}
    findings.sort(key=lambda f: (order[f["shot"]], _ORDER[f["reason"]], position[f["entity"]]))
    return {"skipped": None, "findings": findings, **({"unseen": left_out} if left_out else {}), **({"unlisted": unlisted} if unlisted else {})}


def _message(finding: dict[str, Any]) -> str:
    """The repair instruction for one finding: IDs and fixed words only (coordinator decisions CD-67, CD-69), at most
    ``MAX_MESSAGE`` characters. A dropped action-beat actor is put back with their own performance of their action in
    that shot; a dropped reaction-beat actor, like a dropped witness, with a performance that reacts to what happens in
    that shot, its ``reacts_to`` naming an event of that shot (when the shot has none, a performance that reacts with
    ``reacts_to`` left empty); an actor of both kinds of beat with their own performance of their action or reaction.
    The face may be unseen."""
    who, shot_id, reason = finding["entity"], finding["shot"], finding["reason"]
    lacks = " and ".join({"in_frame": "in_frame", "performance": "performances"}[m] for m in finding["missing"])
    does = finding.get("beats") or ACTION
    reaction = (f"with a performance that reacts to what happens in {shot_id}: its reacts_to names an event of "
                f"{shot_id} ({shot_id}#<index of that event>)" if finding.get("eventCount") else None)
    if reason == ACTS and does == ACTION:
        why = "acts in an action beat of this shot"
        wanted = f"with their own performance of that action in {shot_id}, not a reaction to someone else"
    elif reason == ACTS and does == REACTION:
        why = "reacts in a reaction beat of this shot"
        wanted = (f"with their own performance of that reaction in {shot_id}: its reacts_to names the event they react "
                  f"to, in {shot_id} or the shot before (<that shot>#<index of that event>); reacts_to empty when "
                  "nobody else does anything there")
    elif reason == ACTS:
        why = "acts in an action beat and reacts in a reaction beat of this shot"
        wanted = f"with their own performance of that action or reaction in {shot_id}"
    else:
        why = f"is present and witnesses what {' and '.join(finding['actors'][:2])} do in this shot"
        wanted = reaction or (f"with a performance that watches what happens in {shot_id} (reacts_to empty: the "
                              "shot has no event)")
    text = (f"{who} {why}, but the reply leaves {who} out of {lacks} of {shot_id}. Put {who} back in in_frame of "
            f"{shot_id} {wanted}; seen from behind, at the side or in part when the face is not in faces_seen. "
            "Change nothing else.")
    return text[:MAX_MESSAGE]


def violations(checked: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The repair violations for a check's findings, in the engine's violation shape, at most ``MAX_SENT``."""
    return [{"level": "error", "code": CODE, "shot_id": f["shot"], "message": _message(f)}
            for f in ((checked or {}).get("findings") or [])[:MAX_SENT]]


SYSTEM = "system"  # the engine's own events (``set_condition``): nobody's action to react to (SC2C-R-L11)


def _no_person(event: dict[str, Any]) -> bool:
    """The engine's own event, or a change the reply says no person did."""
    return event.get("actor") == SYSTEM or (bool(event.get(rc3_first_picture.UNTOLD)) and event.get("actor") == rc3_first_picture.NOBODY)


def _reacts(shot_id: str, key: Any, events: list[dict[str, Any]], who: str, people_only: bool = False) -> bool:
    """``key`` names an event of this shot (``<shot>#<index>``) that someone else does (``people_only``: a person, not
    the engine's ``system``)."""
    if not isinstance(key, str) or not key.startswith(f"{shot_id}#"):
        return False
    index = _index(key[len(shot_id) + 1:])
    return index is not None and index < len(events) and events[index].get("actor") != who and not (
        people_only and _no_person(events[index]))


def _whole(event: dict[str, Any]) -> dict[str, Any]:
    return event


def _named_event(key: Any, shots: dict[Any, dict[str, Any]]) -> dict[str, Any] | None:
    """The event a ``reacts_to`` (``<shot>#<index>``) names among ``shots`` (``{shot_id: staged shot}``), else None."""
    if not isinstance(key, str) or "#" not in key:
        return None
    shot_id, _, text = key.rpartition("#")
    events, index = _events(shots.get(shot_id) or {}), _index(text)
    return events[index] if index is not None and index < len(events) else None


def _same_reaction(before: Any, after: Any, a: dict[Any, dict[str, Any]], b: dict[Any, dict[str, Any]],
                   key: Callable[[dict[str, Any]], Any]) -> bool:
    """SC2C-R-M4: whether the repair's ``reacts_to`` (``after``) names the event the first reply's (``before``) named.
    Compared by the event, not the text: an engine repair that inserts an event before it re-indexes the reaction
    (``SH1#0`` → ``SH1#1``), which keeps it; a stale index that now names the inserted event does not. ``key`` is the
    event's identity: the repair verifier's own (``rc3_state_v2._event_key``), passed in by ``rc3_staging`` so this
    module never loads the engine. A ``before`` that names no event of the first reply can only stay as it was."""
    if not isinstance(before, str) or not isinstance(after, str) or \
            before.rpartition("#")[0] != after.rpartition("#")[0]:
        return before == after
    was = _named_event(before, a)
    if was is None:
        return before == after
    now = _named_event(after, b)
    return now is not None and key(now) == key(was)


def _event_gone(before: Any, a: dict[Any, dict[str, Any]], b: dict[Any, dict[str, Any]],
                key: Callable[[dict[str, Any]], Any]) -> bool:
    """SC2C-R-L7: whether the event a first-reply ``reacts_to`` names no longer exists anywhere in its repaired shot
    (no event there has its identity): a repair the engine asked to drop that event can only empty the reaction."""
    was = _named_event(before, a)
    if was is None:
        return False
    shot = b.get(before.rpartition("#")[0]) or {}
    return all(key(event) != key(was) for event in _events(shot))


def scope_reasons(first: Any, repaired: Any, sent: list[dict[str, Any]], named: set[Any], strict: bool,
                  event_key: Callable[[dict[str, Any]], Any] | None = None,
                  engine_named: set[Any] | None = None) -> list[str]:
    """SC2C-R-H1: the refusal reasons of a repair made with the presence check on (empty: within scope), each ending
    ``LOST_MARK``, at most ``MAX_SENT``. ``sent``: the presence findings the repair was sent; ``named``: every shot a
    sent violation names; ``event_key``: an event's identity for a kept reaction (``_same_reaction``; the repair
    verifier's ``rc3_state_v2._event_key`` on the staging path), else the whole event; ``engine_named``: the shots the
    engine's own violations name (the only shots whose events a repair is asked to change; SC2C-R-M6), else none.

    Always (any repair while the check is on): nobody the first reply had in a shot's ``in_frame`` or performances is
    taken out, no ``reacts_to`` of the first reply comes to name another event (compared by the event, so a re-index
    after an inserted event keeps it: ``_same_reaction``, SC2C-R-M4), and no shot no violation names changes its
    camera. A kept reaction may become empty only when the event it named is gone from its repaired shot and an engine
    violation names that shot (SC2C-R-L7, SC2C-R-M6: a presence violation never licenses dropping an event, although it
    lets ``verify_repair`` accept the change because it names the shot). A person put back for a sent witness finding
    reacts to an event of that shot that someone else does (``<shot>#<index>``), or, in a shot with no event, has no
    ``reacts_to``. A person put back for a sent actor finding whose beats in the shot are reactions only (CD-69) reacts to
    an event someone else does in that shot or the shot before, the window the blocking plan and the scene graph read
    (SC2C-R-M7); with none there, they are held to the action rule. A person put back for an action-only actor finding
    never reacts to an event someone else does (SC2C-R-L5). Events are read from the repaired shot only where an engine
    violation names it, else from the first reply; in a mixed repair a shot no engine violation names may not change its
    events at all (SC2C-R-M8). The engine's own ``system`` events are nobody's action for a reaction-beat actor
    (SC2C-R-L11).

    ``strict`` (the repair was sent presence violations only): the repaired reply equals the first reply except for
    ``in_frame`` entries and performances **added** for the people the sent findings name, in their shots; every other
    field of the scene and of each shot, and every existing entry, is unchanged (the reply's own ``status`` and
    ``issues`` may change)."""
    reasons: list[str] = []
    a = {s.get("shot_id"): s for s in _dicts(_scene(first).get("shots"))}
    b = {s.get("shot_id"): s for s in _dicts(_scene(repaired).get("shots"))}
    wanted = {(f["shot"], f["entity"]): f for f in sent}
    engine = set(engine_named or ())
    order = [s.get("shot_id") for s in _dicts(_scene(repaired).get("shots"))]

    def seen(shot: Any) -> list[dict[str, Any]]:
        """The events a shot holds for the scope: the repaired shot's where the engine asked for a change, else the first
        reply's (SC2C-R-M6)."""
        return _events((b if shot in engine else a).get(shot) or {})

    if strict:
        outside = ("status", "issues", "scene")
        if {k: v for k, v in (first or {}).items() if k not in outside} != \
                {k: v for k, v in (repaired or {}).items() if k not in outside} or \
                {k: v for k, v in _scene(first).items() if k != "shots"} != \
                {k: v for k, v in _scene(repaired).items() if k != "shots"}:
            reasons.append("the repair changed the scene outside its shots")
    for shot_id, sa in a.items():
        sb = b.get(shot_id)
        if sb is None:
            reasons.append(f"{shot_id}: the repair left the shot out")
            continue
        if not strict and shot_id not in engine and \
                [(event_key or _whole)(e) for e in _events(sa)] != [(event_key or _whole)(e) for e in _events(sb)]:
            # SC2C-R-M8: only the engine's violations license an event change; a presence violation naming the shot
            # lets ``verify_repair`` accept one, so it is refused here (and the first reply's events stay the index).
            reasons.append(f"{shot_id}: the repair changed the events of a shot no engine violation names")
        fa = [x.get("entity_id") for x in _dicts(sa.get("in_frame"))]
        fb = [x.get("entity_id") for x in _dicts(sb.get("in_frame"))]
        pa = {p.get("entity_id"): p for p in _dicts(sa.get("performances"))}
        pb = {p.get("entity_id"): p for p in _dicts(sb.get("performances"))}
        reasons += [f"{shot_id}: the repair took {who} out of in_frame" for who in fa if who not in fb]
        for who, p in pa.items():
            if who not in pb:
                reasons.append(f"{shot_id}: the repair took {who}'s performance out")
            elif p.get("reacts_to") and not _same_reaction(p.get("reacts_to"), pb[who].get("reacts_to"), a, b,
                                                               event_key or _whole) and \
                    not (not pb[who].get("reacts_to") and isinstance(p["reacts_to"], str)
                         and p["reacts_to"].rpartition("#")[0] in engine
                         and _event_gone(p.get("reacts_to"), a, b, event_key or _whole)):
                reasons.append(f"{shot_id}: the repair changed {who}'s reacts_to")
        if shot_id not in named and sa.get("camera") != sb.get("camera"):
            reasons.append(f"{shot_id}: the repair changed the camera of a shot no violation names")
        for who in dict.fromkeys([*(x for x in fb if x not in fa), *(x for x in pb if x not in pa)]):
            finding = wanted.get((shot_id, who))
            if finding is None:
                if strict:
                    reasons.append(f"{shot_id}: the repair added {who}, whom no violation names")
                continue
            key = pb[who].get("reacts_to") if who in pb else None
            if finding["reason"] == WITNESS and who in pb:
                events = seen(shot_id)
                if events and not _reacts(shot_id, key, events, who):
                    reasons.append(f"{shot_id}: {who} was put back without a reaction to an event of {shot_id}")
                elif not events and key:
                    reasons.append(f"{shot_id}: {who} was put back reacting to an event {shot_id} does not have")
                continue
            if finding["reason"] != ACTS or who not in pb:
                continue
            does = finding.get("beats", ACTION)
            if does == REACTION:
                # CD-69, SC2C-R-M7: someone else's event in this shot or the one before, when there is one.
                at = order.index(shot_id) if shot_id in order else -1
                window = [x for x in (shot_id, order[at - 1] if at > 0 else None) if x is not None]
                if any(e.get("actor") != who and not _no_person(e) for x in window for e in seen(x)):
                    if not any(_reacts(x, key, seen(x), who, people_only=True) for x in window):
                        reasons.append(f"{shot_id}: {who} was put back without a reaction to an event of {shot_id} "
                                       "or the shot before")
                    continue
            if does != BOTH:
                # SC2C-R-L5 (CD-67): an action-only actor, or a reaction-beat actor with nobody else's event within
                # reach, is put back with their own performance, never as a reaction to an event someone else does.
                event = _named_event(key, b)
                if event is not None and event.get("actor") != who:
                    reasons.append(f"{shot_id}: {who} was put back reacting to someone else's event, not acting")
        if strict:
            rest = ("in_frame", "performances")
            if {k: v for k, v in sa.items() if k not in rest} != {k: v for k, v in sb.items() if k not in rest}:
                reasons.append(f"{shot_id}: the repair changed the shot outside in_frame and performances")
            if [x for x in _dicts(sb.get("in_frame")) if x.get("entity_id") in fa] != _dicts(sa.get("in_frame")) or \
                    [p for p in _dicts(sb.get("performances")) if p.get("entity_id") in pa] != \
                    _dicts(sa.get("performances")):
                reasons.append(f"{shot_id}: the repair changed an in_frame entry or a performance it was not asked to add")
    return [f"{r} {LOST_MARK}" for r in dict.fromkeys(reasons)][:MAX_SENT]


def refused(verdict: dict[str, Any], reasons: list[str], scene_id: Any) -> dict[str, Any]:
    """A ``verify_repair`` verdict refused for ``reasons`` as well, in its own finding shape
    (``REPAIR_UNSUPPORTED_CHANGE``, integrity, no shot), so a stored rejected repair replays as any other (D-5)."""
    findings = [{"rule": "REPAIR_UNSUPPORTED_CHANGE", "level": "integrity", "scene": scene_id, "shot": None,
                 "eventIndex": None, "entity": None, "attribute": None, "message": reason, "evidence": {}}
                for reason in reasons]
    return {**verdict, "ok": False, "reasons": [*verdict.get("reasons", []), *reasons],
            "findings": [*verdict.get("findings", []), *findings]}


def _stored(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: (list(v) if isinstance(v, list) else v) for k, v in f.items()} for f in findings[:MAX_STORED]]


def record(first: dict[str, Any], final: dict[str, Any], sent: int, accepted: bool | None) -> dict[str, Any]:
    """``stateValidation.repairs.presence``: what the first reply lacked (``found``), what the kept reply still lacks
    (``open``) and ``status``: ``ok`` (nothing found), ``skipped`` (with its reason), ``repaired`` (a verified repair
    left nothing open) or ``review`` (something is open)."""
    found, still = first.get("findings") or [], final.get("findings") or []
    if first.get("skipped"):
        status = "skipped"
    elif not found:
        status = "ok"
    elif not still and accepted:
        status = "repaired"
    else:
        status = "review"
    return {"version": VERSION, "status": status, "skipped": first.get("skipped"), "sent": sent,
            "foundTotal": len(found), "found": _stored(found), "openTotal": len(still), "open": _stored(still),
            **{k: _stored(final[k]) for k in ("unseen", "unlisted") if final.get(k)}}
