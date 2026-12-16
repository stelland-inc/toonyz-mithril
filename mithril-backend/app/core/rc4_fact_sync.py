"""Fact authority, Slice 6: fact synchronisation (``rc4_fact_sync_enabled``, with ``rc4_fact_gate_enabled``; off,
nothing here runs). Design: ``docs/audit/slice6-fact-sync-2026-12-15/PLAN.md`` (git-ignored).

**What it answers.** For one episode (a Direction, its storyboard, one video plan): which outputs were made from an
older approved version than the one approved now, why, and what fixes each. Every output is ``current``, ``stale`` or
``unknown`` (made before its record of what it was made from existed, or a read failed: never called current).

**No second fingerprint.** Each output already stores what it was made from, and this module compares that with what
the same readers say now:

- the Direction: CC-3's verdict (``rc4_step3_staleness.direction_status``), handed in;
- a 05 frame: the record versions the storyboard stamped per shot (``factGate.shots[s].versions``, Slice 1, compared as
  ``rc4_fact_gate.stale`` compares them) and the #1027 mark (``rc3_storyboard.direction_changed_shots``);
- a keyframe: ``factGate.versions`` (Slice 1's ``base``, its state sheets, views and crops through
  ``rc4_fact_gate.keyframe_findings``) and ``renderContract`` (Slice 4's ``factsDigest`` and ``sourcesDigest``, with its
  stored ``facts`` snapshot for the reasons);
- a clip (its current take or an older one): its own ``factGate`` and ``renderContract``, the keyframe picture it
  started from, and the Voice Bible profile version each voice it spoke was;
- a cut: the takes it used (its job's ``rc3_cut_clips``).

**Reasons** (``KINDS``) are said in the user's words on the page: a character, their gender, outfit, look or age, a
voice, an object, a place, a facing, a scale, a door, the camera, a picture, the shot's instructions, the Direction, an
earlier output that is itself stale (``upstream``), a source drawn again after it (``redrawn``), or nothing recorded
(``unchecked``).

**Offers** (``ACTIONS``): what fixes an item, each marked free or paid. Nothing here starts anything; the page shows the
offer and the user's own click on an existing action starts it. A paid offer is never taken for the user.

Pure: no reads, no clock, no settings. ``app.services.rc4_fact_sync`` does the reads.
"""

from __future__ import annotations

from typing import Any

SCHEMA = "rc4.fact_sync.v1"
CURRENT, STALE, UNKNOWN = "current", "stale", "unknown"

# Reasons, in a fixed order (the page's order).
CHARACTER, GENDER, OUTFIT, LOOK, AGE = "character", "gender", "outfit", "look", "age"
VOICE, OBJECT, PLACE, FACING, SCALE, DOOR, CAMERA = "voice", "object", "place", "facing", "scale", "door", "camera"
PICTURE, INSTRUCTIONS, DIRECTION = "picture", "instructions", "direction"
UPSTREAM, REDRAWN, UNCHECKED = "upstream", "redrawn", "unchecked"
KINDS = (CHARACTER, GENDER, OUTFIT, LOOK, AGE, VOICE, OBJECT, PLACE, FACING, SCALE, DOOR, CAMERA, PICTURE,
         INSTRUCTIONS, DIRECTION, UPSTREAM, REDRAWN, UNCHECKED)

# What fixes an item. Free: no provider is called. Paid: a provider is called; only ever offered.
RECOMPILE_FRAME = "recompile_frame"  # 05's words checked again (and rewritten, with the contract) against the facts
REWRITE_STORYBOARD = "rewrite_storyboard"  # 05 written again by the model
REMAKE_DIRECTION = "remake_direction"  # the Direction made again from the approved records
REDRAW_KEYFRAME = "redraw_keyframe"
REDRAW_CLIP = "redraw_clip"
REVOICE_CLIP = "revoice_clip"  # the line voiced again with the approved voice, the picture kept
RECUT = "recut"  # the cut made again (ffmpeg only)
ACTIONS = (RECOMPILE_FRAME, REWRITE_STORYBOARD, REMAKE_DIRECTION, REDRAW_KEYFRAME, REDRAW_CLIP, REVOICE_CLIP, RECUT)
PAID = frozenset({REWRITE_STORYBOARD, REMAKE_DIRECTION, REDRAW_KEYFRAME, REDRAW_CLIP, REVOICE_CLIP})

# Refusals (the cut job's message prefix; the routes' codes).
CUT_REFUSED = "FACT_SYNC_STALE"
ACCEPT_REFUSED = "fact_sync_stale"
RESYNC_NEEDS_REWRITE = "resync_needs_rewrite"
RESYNC_OFF = "resync_off"
RESYNC_UNAVAILABLE = "resync_unavailable"
RESYNC_DIRECTION_NOT_APPROVED = "resync_direction_not_approved"  # review R-9: approve the Direction first

# Re-review N-4: why a shot's facts now cannot be judged (an ``unchecked`` reason's subject), so the page names each in
# plain words: a read that failed, or the shot held by the gate for a reason a retry cannot fix (the gate's own
# ``FACT_SOURCE_UNAVAILABLE`` subjects, repeated here so the module stays pure).
READS = "reads"
HELD_DIRECTION = "direction_not_owner_approved"
HELD_SCENE = "no_scene_graph"
HELD_RECORDS = "no_step3_package"

# At most this many shots are named in a message.
MOST_NAMED = 12

# The gate's own codes (``rc4_fact_gate``); repeated here so the module stays pure and importable alone.
_GATE_PASS = "pass"
_GATE_KEYFRAME_STALE = "FACT_KEYFRAME_STALE"
# 05's words that still contradict a fact after the update: the text checks of Slices 1–3 (a hold of these, and only
# these, means the words need the model again; any other hold is a missing fact owned by another step).
TEXT_HOLDS = frozenset({"FACT_DOOR_CONFLICT", "FACT_OUTFIT_CONFLICT", "FACT_FIRST_MOMENT", "FACT_OBJECT_CONFLICT",
                        "FACT_VIEWPOINT_CONFLICT"})

# Review R-1 (and its re-review): the only record change a free 05 update clears is one no words describe (a redrawn
# sheet). Every other change (a gender, an age, a look, a size, an outfit, a prop, a record not known finer) is not
# fully checked against the words by anything (the outfit check reads garment families only; no check reads a Step 3
# prop record), so a free update cannot show the words fit it: the storyboard needs the model again.
RESYNC_COVERED = frozenset({"picture"})
RESYNC_UNCHECKED_CHANGE = "FACT_SYNC_REWRITE_NEEDED"

_PERSON_KINDS = frozenset({"person", "creature", "placeholder", "narrator", "group"})
# The package entry fields ``fact_classes`` reads finer (``facts``, ``states``, ``sheet``) or that only say which approval
# it is (``recordKey``, ``version``, ``digest``). Spot-check S-1: any other field that differs (the names, the visibility
# rules, the kind, the approved parts, the identities, the omitted facts) is the record's own kind, never a picture alone.
_ENTRY_READ = frozenset({"recordKey", "version", "digest", "facts", "states", "sheet"})
_SCALE_FIELDS = frozenset({"height", "size", "sizeClass", "build"})
_STATE_KIND_CAUSE = {"outfit": OUTFIT, "age": AGE}


# --- reasons ---------------------------------------------------------------------------------------------------------


def cause(kind: str, subject: Any, **extra: Any) -> dict[str, Any]:
    """One reason: its kind, what it is about (a record key, a room, an object, a voice, a shot) and anything known."""
    return {"kind": kind, "subject": str(subject), **{k: v for k, v in extra.items() if v is not None}}


def _field(where: str) -> str:
    """The fact's own name in a ``facts_of`` path: ``shared.marks[0]`` → ``marks``, ``states.s1.gender`` → ``gender``."""
    return where.split(".")[-1].split("[", 1)[0]


def _state_kinds(entry: dict[str, Any] | None) -> dict[str, Any]:
    return {k: (v or {}).get("kind") for k, v in ((entry or {}).get("states") or {}).items() if isinstance(v, dict)}


def record_kind(entry: dict[str, Any] | None) -> str:
    """A record's reason when nothing finer is known: a prop is an ``object``, anyone else a ``character``."""
    return OBJECT if (entry or {}).get("kind") == "prop" else CHARACTER


def fact_classes(earlier: dict[str, Any] | None, newer: dict[str, Any] | None) -> list[str]:
    """What changed between two package entries of one record (the Step 3 package's ``_entry``), as reasons: a gender, a
    height or size (``scale``), an outfit or an age (by the state's kind), anything else a person's ``look`` or a prop's
    ``object``; a redrawn sheet is a ``picture``. Nothing finer found, but the entries differ: the record's own kind."""
    if earlier == newer:
        return []
    base = record_kind(newer or earlier)
    if not isinstance(earlier, dict) or not isinstance(newer, dict):
        return [base]
    out: set[str] = set()
    kinds = {**_state_kinds(earlier), **_state_kinds(newer)}
    before, after = earlier.get("facts") or {}, newer.get("facts") or {}
    for where in {*before, *after}:
        if before.get(where) == after.get(where):
            continue
        name = _field(where)
        state = where.split(".")[1] if where.startswith("states.") else None
        if name == "gender":
            out.add(GENDER)
        elif name in _SCALE_FIELDS:
            out.add(SCALE)
        elif name == "outfit":
            out.add(OUTFIT)
        elif state is not None and kinds.get(state) in _STATE_KIND_CAUSE:
            out.add(_STATE_KIND_CAUSE[kinds[state]])
        elif where.startswith("behaviour.") or where.startswith("visibility."):
            out.add(base)
        else:
            out.add(LOOK if base == CHARACTER else OBJECT)
    for key in {*(earlier.get("states") or {}), *(newer.get("states") or {})}:
        if (earlier.get("states") or {}).get(key) != (newer.get("states") or {}).get(key):
            out.add(_STATE_KIND_CAUSE.get(kinds.get(key), LOOK if base == CHARACTER else OBJECT))
    if earlier.get("sheet") != newer.get("sheet"):
        out.add(PICTURE)
    if any(earlier.get(k) != newer.get(k) for k in {*earlier, *newer} - _ENTRY_READ):
        out.add(base)
    return sorted(out, key=KINDS.index) or [base]


def record_causes(before: dict[str, Any] | None, now: dict[str, Any] | None, *,
                  entries: dict[str, Any] | None = None, stored: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """The records whose pin (version and digest) differs between ``before`` and ``now`` (``{recordKey: pin}``), each with
    its reasons. ``entries``: the package's entries now; ``stored``: the entries of the Direction's stored package. The
    finer reasons are named only when the earlier entry is the very version ``before`` pinned (never a guess)."""
    out: list[dict[str, Any]] = []
    before, now = before or {}, now or {}
    for key in sorted({*before, *now}):
        if before.get(key) == now.get(key):
            continue
        was, then = before.get(key) or {}, now.get(key) or {}
        old = (stored or {}).get(key)
        new = (entries or {}).get(key)
        if isinstance(old, dict) and isinstance(new, dict) and old.get("version") == was.get("version") and (
                new.get("version") == then.get("version")):
            kinds = fact_classes(old, new)
        else:
            kinds = [record_kind(new or old)]
        out.extend(cause(k, key, was=was.get("version"), now=then.get("version")) for k in kinds)
    return out


def versions_causes(before: Any, now: dict[str, Any] | None, **record_args: Any) -> list[dict[str, Any]]:
    """The reasons two gate ``versions`` records (``rc4_fact_gate.versions``) differ in their ``base``: the owner's
    approval of the Direction, a record, a picture, a place layout. ``before`` not a record: ``unchecked``."""
    if not isinstance(before, dict) or not before.get("base"):
        return [cause(UNCHECKED, "versions")]
    now = now or {}
    if before.get("base") == now.get("base"):
        return []
    out: list[dict[str, Any]] = []
    if before.get("direction") != now.get("direction"):
        out.append(cause(DIRECTION, "direction"))
    out.extend(record_causes(before.get("records"), now.get("records"), **record_args))
    for asset_id in sorted({*(before.get("pictures") or {}), *(now.get("pictures") or {})}):
        if (before.get("pictures") or {}).get(asset_id) != (now.get("pictures") or {}).get(asset_id):
            out.append(cause(PICTURE, asset_id))
    for room in sorted({*(before.get("places") or {}), *(now.get("places") or {})}):
        if (before.get("places") or {}).get(room) != (now.get("places") or {}).get(room):
            out.append(cause(PLACE, room))
    return out or [cause(PICTURE, "base")]  # the base differs only by what it fingerprints beyond the parts named


def _by(items: Any, key: str) -> dict[Any, dict[str, Any]]:
    return {i.get(key): i for i in items or [] if isinstance(i, dict)}


def contract_causes(before: Any, now: Any) -> list[dict[str, Any]]:
    """The reasons two render-contract ``facts`` snapshots (``rc4_render_contract.facts``) differ: an object's design,
    size (``scale``), turn (``facing``) or place; a doorway's hinge, swing or size (``door``); a person's height
    (``scale``); the camera; a place layout. Nothing finer found: ``place``."""
    if not isinstance(before, dict) or not isinstance(now, dict):
        return [cause(UNCHECKED, "facts")]
    if before == now:
        return []
    out: list[dict[str, Any]] = []
    if (before.get("place") or {}) != (now.get("place") or {}):
        out.append(cause(PLACE, (now.get("place") or {}).get("placeKey") or (before.get("place") or {}).get(
            "placeKey") or "place"))
    old_objects, new_objects = _by(before.get("objects"), "objectId"), _by(now.get("objects"), "objectId")
    for oid in sorted({*old_objects, *new_objects} - {None}, key=str):
        a, b = old_objects.get(oid), new_objects.get(oid)
        label = (b or a or {}).get("label") or oid
        if a is None or b is None:
            out.append(cause(PLACE, label, objectId=oid))
            continue
        if any(a.get(k) != b.get(k) for k in ("designId", "designDigest", "material", "colour")):
            out.append(cause(OBJECT, label, objectId=oid))
        if a.get("size") != b.get("size"):
            out.append(cause(SCALE, label, objectId=oid))
        if a.get("rotation") != b.get("rotation"):
            out.append(cause(FACING, label, objectId=oid))
        if any(a.get(k) != b.get(k) for k in ("corners", "z", "anchor", "wall", "room")):
            out.append(cause(PLACE, label, objectId=oid))
    old_doors, new_doors = _by(before.get("openings"), "openingId"), _by(now.get("openings"), "openingId")
    for did in sorted({*old_doors, *new_doors} - {None}, key=str):
        a, b = old_doors.get(did), new_doors.get(did)
        label = (b or a or {}).get("label") or did
        if a is None or b is None or any(a.get(k) != b.get(k) for k in ("kind", "hinge", "swingInto", "span", "height",
                                                                          "rooms")):
            out.append(cause(DOOR, label, openingId=did))
    old_people, new_people = _by(before.get("people"), "entityId"), _by(now.get("people"), "entityId")
    for pid in sorted({*old_people, *new_people} - {None}, key=str):
        if (old_people.get(pid) or {}).get("height") != (new_people.get(pid) or {}).get("height"):
            out.append(cause(SCALE, pid))
    if before.get("camera") != now.get("camera"):
        out.append(cause(CAMERA, "camera"))
    return _unique(out) or [cause(PLACE, "world")]


def _unique(causes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    out: list[dict[str, Any]] = []
    for c in causes:
        key = (c["kind"], c["subject"])
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out


def _spoken(take: dict[str, Any] | None) -> tuple[list[dict[str, Any]], bool]:
    """The Voice Bible profiles a take spoke, and whether a native render went out with its voice references dropped
    (review R-3). The voices are recorded as ``lipsyncVoice`` (one dict for a lip-synced or laid line, a list for a muxed
    or native clip), for a native clip ``referenceAudio`` (each with its ``profile``, CC-7), and for lines the dialogue
    director laid ``dialogueLayers.placed`` (each with its ``profile``)."""
    take = take or {}
    # Re-review N-2: the lines the dialogue director laid, each with the profile that voiced it; first, so a voice
    # that spoke a laid line is named as laid (spot-check S-2: only a new clip lays them again).
    layers = take.get("dialogueLayers")
    placed = layers.get("placed") if isinstance(layers, dict) else None
    # Spot-check 2: a native clip's reference voices are kept through a re-voice too (it lays the main line only), so
    # they are named like laid ones: only a new clip speaks them again.
    entries: list[tuple[Any, bool]] = [(e, True) for e in (placed if isinstance(placed, list) else [])]
    for field, laid in (("lipsyncVoice", False), ("referenceAudio", True)):
        value = take.get(field)
        entries.extend((e, laid) for e in (value if isinstance(value, list) else [value]))
    spoken: list[dict[str, Any]] = []
    dropped = False
    for entry, laid in entries:
        if not isinstance(entry, dict):
            continue
        if entry.get("referencesDropped"):
            dropped = True
        profile = entry.get("profile")
        if isinstance(profile, dict) and (profile.get("docId") or profile.get("key")):
            spoken.append({**profile, **({"_laid": True} if laid else {})})
    return spoken, dropped


def voice_causes(take: dict[str, Any] | None, voices_now: dict[str, dict[str, Any]] | None) -> list[dict[str, Any]]:
    """S6-1: each Voice Bible profile a take spoke (``_spoken``) whose version is no longer the profile's version now: a
    ``voice`` reason. A native render whose voice references were dropped spoke no approved voice: ``unchecked``.
    ``voices_now`` (``{docId: profile}``) None: the Bible could not be read, so a take that spoke a profile is
    ``unchecked``. A profile gone from the Bible: ``voice``."""
    spoken, dropped = _spoken(take)
    out: list[dict[str, Any]] = [cause(UNCHECKED, "voices")] if dropped else []
    if not spoken:
        return out
    if voices_now is None:
        return _unique([*out, cause(UNCHECKED, "voices")])
    by_key = {p.get("characterKey"): p for p in voices_now.values() if isinstance(p, dict)}
    for profile in spoken:
        now = voices_now.get(profile.get("docId")) if profile.get("docId") else None
        if now is None:
            now = by_key.get(profile.get("key"))
        if now is None or now.get("version") != profile.get("version"):
            out.append(cause(VOICE, profile.get("key") or profile.get("docId"), was=profile.get("version"),
                             now=(now or {}).get("version"), laid=True if profile.get("_laid") else None))
    return _unique(out)


def offer(action: str) -> dict[str, Any]:
    return {"action": action, "paid": action in PAID}


def item(layer: str, item_id: str, causes: list[dict[str, Any]], offers: list[str], **extra: Any) -> dict[str, Any]:
    """One output's line: ``stale`` when any reason but ``unchecked`` is named, else ``unknown`` when ``unchecked`` is,
    else ``current`` (and then no reasons and no offers)."""
    causes = _unique(causes)
    if any(c["kind"] != UNCHECKED for c in causes):
        status = STALE
    elif causes:
        status = UNKNOWN
    else:
        status = CURRENT
    return {"layer": layer, "id": item_id, "status": status, "causes": causes,
            "offers": [offer(a) for a in offers] if status != CURRENT else [], **extra}


def direction_item(record: dict[str, Any] | None, *, entries: dict[str, Any] | None = None,
                   stored: dict[str, Any] | None = None) -> dict[str, Any]:
    """The Direction from CC-3's verdict (``status`` current / changed / unknown; None: CC-3's switch is off, so it is
    not checked here and is ``unknown``). Its reasons: each changed record, finer where the stored package shows it."""
    status = (record or {}).get("status") if isinstance(record, dict) else None
    if status == "current":
        return item("direction", "direction", [], [])
    if status != "changed":
        reason = (record or {}).get("reason") if isinstance(record, dict) else "not_checked"
        return item("direction", "direction", [cause(UNCHECKED, reason or "not_checked")], [REMAKE_DIRECTION])
    causes: list[dict[str, Any]] = []
    for key in record.get("changed") or []:
        old, new = (stored or {}).get(key), (entries or {}).get(key)
        for kind in fact_classes(old, new) if (old or new) else [CHARACTER]:
            causes.append(cause(kind, key, was=(old or {}).get("version"), now=(new or {}).get("version")))
    return item("direction", "direction", causes or [cause(CHARACTER, "records")], [REMAKE_DIRECTION])


def resync_blockers(causes: list[dict[str, Any]], *, contract_on: bool) -> list[str]:
    """Review R-1, R-2: the reasons a free 05 update cannot clear, by kind, once each: a record change no text check
    covers (``RESYNC_COVERED``), and a changed Direction shot without the render contract (nothing rewrites the words
    from it then). Empty: the update may check the words and record them as current."""
    out: list[str] = []
    for c in causes:
        kind = c["kind"]
        if kind in (UPSTREAM, UNCHECKED) or kind in RESYNC_COVERED or (kind == INSTRUCTIONS and contract_on):
            continue
        if kind not in out:
            out.append(kind)
    return out


def frame_item(shot_id: str, *, earlier: Any, now: dict[str, Any] | None, direction_changed: bool,
               direction: dict[str, Any] | None, contract_on: bool = False, unread: str = READS,
               **record_args: Any) -> dict[str, Any]:
    """A 05 frame: a record its words were written from has a new version since (``rc4_fact_gate.stale``'s rule; a
    redrawn picture is no reason, the keyframe uses the new one), its Direction shot changed since (#1027), or its
    Direction is stale. A storyboard made with the gate off recorded nothing: ``unchecked``; ``now`` None (the facts
    now could not be read or judged, review R-4): ``unchecked``, about ``unread`` (why, re-review N-4). The free update is offered only when it can clear every reason
    (``resync_blockers``); else only the rewrite."""
    causes: list[dict[str, Any]] = []
    versions = (earlier or {}).get("versions") if isinstance(earlier, dict) else None
    if not isinstance(versions, dict):
        causes.append(cause(UNCHECKED, shot_id))
    elif now is None:
        causes.append(cause(UNCHECKED, unread))
    else:
        causes.extend(record_causes(versions.get("records"), now.get("records"), **record_args))
    if direction_changed:
        causes.append(cause(INSTRUCTIONS, shot_id))
    if (direction or {}).get("status") == STALE:
        causes.append(cause(UPSTREAM, "direction"))
    own = [c for c in causes if c["kind"] not in (UPSTREAM, UNCHECKED)]
    if not own:
        return item("frame", shot_id, causes, [])
    # Re-review N-3: a frame with no earlier stamp cannot be shown to fit for free (the update refuses it).
    free = isinstance(versions, dict) and not resync_blockers(own, contract_on=contract_on)
    return item("frame", shot_id, causes, [RECOMPILE_FRAME, REWRITE_STORYBOARD] if free else [REWRITE_STORYBOARD])


def keyframe_item(shot_id: str, frame: dict[str, Any], *, now: dict[str, Any] | None, gate_stale: bool,
                  contract_now: dict[str, Any] | None, contract_on: bool, frame05: dict[str, Any] | None,
                  unread: str = READS, **record_args: Any) -> dict[str, Any]:
    """A keyframe: Slice 1's record (``factGate``: drawn through the gate for this picture, from the base and the
    pictures approved now; ``gate_stale``: ``rc4_fact_gate.keyframe_findings`` said ``FACT_KEYFRAME_STALE``) and, with the
    contract (``contract_on``), Slice 4's (``renderContract``: the facts and the instructions it would be compiled from
    now, ``contract_now`` ``{factsDigest, sources, facts}``; None: the contract could not be compiled, ``unchecked``).
    A stale 05 frame makes it stale too (``upstream``)."""
    causes: list[dict[str, Any]] = []
    record = frame.get("factGate") if isinstance(frame.get("factGate"), dict) else None
    passed = (record is not None and record.get("status") == _GATE_PASS and record.get("imageKey") == frame.get(
        "imageKey") and isinstance(record.get("snapshot"), dict))
    if not passed:
        causes.append(cause(UNCHECKED, shot_id))
    elif now is None:
        causes.append(cause(UNCHECKED, unread))
    else:
        drawn = record.get("versions") or {}
        if drawn.get("base") != (now or {}).get("base"):
            causes.extend(versions_causes(drawn, now, **record_args))
        elif gate_stale:
            causes.append(cause(PICTURE, shot_id))  # a state sheet, a view or a crop it was drawn from changed
    if contract_on:
        contract = frame.get("renderContract") if isinstance(frame.get("renderContract"), dict) else None
        if contract is None or contract.get("imageKey") != frame.get("imageKey") or not contract.get("factsDigest"):
            causes.append(cause(UNCHECKED, shot_id))
        elif contract_now is None:
            causes.append(cause(UNCHECKED, "contract"))
        else:
            if contract.get("factsDigest") != contract_now.get("factsDigest"):
                causes.extend(contract_causes(contract.get("facts"), contract_now.get("facts")))
            if contract.get("sourcesDigest") != contract_now.get("sources"):
                causes.append(cause(INSTRUCTIONS, shot_id))
    if (frame05 or {}).get("status") == STALE:
        causes.append(cause(UPSTREAM, f"frame:{shot_id}"))
    return item("keyframe", shot_id, causes, [REDRAW_KEYFRAME], imageKey=frame.get("imageKey"))


def take_causes(take: dict[str, Any], *, frame: dict[str, Any] | None, now: dict[str, Any] | None,
                contract_now: dict[str, Any] | None, contract_on: bool, keyframe: dict[str, Any] | None,
                voices_now: dict[str, dict[str, Any]] | None, unread: str = READS,
                **record_args: Any) -> list[dict[str, Any]]:
    """One take of a clip (its current draw, or a history entry): its own gate record for that very video, its base
    against now, its contract against now and against the keyframe picture it started from (a keyframe drawn again
    after it: ``redrawn``), the keyframe's own state (``upstream``), and its voices."""
    causes: list[dict[str, Any]] = []
    record = take.get("factGate") if isinstance(take.get("factGate"), dict) else None
    if record is None or record.get("status") != _GATE_PASS or record.get("videoKey") != take.get("videoKey"):
        causes.append(cause(UNCHECKED, "take"))
    elif now is None:
        causes.append(cause(UNCHECKED, unread))
    else:
        drawn = record.get("versions") or {}
        if drawn.get("base") != (now or {}).get("base"):
            causes.extend(versions_causes(drawn, now, **record_args))
    if contract_on:
        contract = take.get("renderContract") if isinstance(take.get("renderContract"), dict) else None
        if contract is None or not contract.get("factsDigest"):
            causes.append(cause(UNCHECKED, "contract"))
        else:
            if contract.get("keyframeImageKey") != (frame or {}).get("imageKey"):
                causes.append(cause(REDRAWN, "keyframe"))
            if contract_now is None:
                causes.append(cause(UNCHECKED, "contract"))
            else:
                if contract.get("factsDigest") != contract_now.get("factsDigest"):
                    kept = ((frame or {}).get("renderContract") or {})
                    causes.extend(contract_causes(kept.get("facts"), contract_now.get("facts"))
                                  if kept.get("factsDigest") == contract.get("factsDigest") else [cause(PLACE, "world")])
                if contract.get("sourcesDigest") != contract_now.get("sources"):
                    causes.append(cause(INSTRUCTIONS, "shot"))
    if (keyframe or {}).get("status") == STALE:
        causes.append(cause(UPSTREAM, "keyframe"))
    elif keyframe is None or (keyframe or {}).get("status") == UNKNOWN:
        causes.append(cause(UNCHECKED, "keyframe"))
    causes.extend(voice_causes(take, voices_now))
    return _unique(causes)


def take_offers(causes: list[dict[str, Any]]) -> list[str]:
    """Voice alone: voice it again (no new picture). Anything else: make the clip again."""
    own = {c["kind"] for c in causes} - {UNCHECKED}
    # Spot-check S-2: a re-voice lays the main line only; a laid line's voice needs the clip made again.
    laid = any(c["kind"] == VOICE and c.get("laid") for c in causes)
    return [REVOICE_CLIP] if own == {VOICE} and not laid else [REDRAW_CLIP]


def clip_item(shot_id: str, clip: dict[str, Any], **take_args: Any) -> dict[str, Any]:
    """A clip, judged by its current take."""
    causes = take_causes(clip, **take_args)
    return item("clip", shot_id, causes, take_offers(causes), videoKey=clip.get("videoKey"))


def cut_item(cut_id: str, cut: dict[str, Any], takes: list[dict[str, Any]] | None, *,
             final_url: str | None) -> dict[str, Any]:
    """A finished cut: stale when a take it used is stale, unknown when one is unknown or its takes cannot be read.
    ``takes``: ``[{shotId, status}]`` (``take_status``). ``finalVideo``: it is the project's final video now."""
    causes: list[dict[str, Any]] = []
    if takes is None:
        causes.append(cause(UNCHECKED, cut_id))
    for t in takes or []:
        if t.get("status") == STALE:
            causes.append(cause(UPSTREAM, t.get("shotId")))
        elif t.get("status") != CURRENT:
            causes.append(cause(UNCHECKED, t.get("shotId")))
    return item("cut", cut_id, causes, [RECUT],
                finalVideo=bool(final_url) and cut.get("videoUrl") == final_url,
                shots=[t.get("shotId") for t in takes or []])


def take_status(requested: dict[str, Any], clip: dict[str, Any] | None, **take_args: Any) -> dict[str, Any]:
    """The cut's view of one requested take (``{shot_id, video_key}``): the current draw, or the history entry with that
    video. A take not in the clip's draws is ``unknown``."""
    shot_id = requested.get("shot_id")
    key = requested.get("video_key")
    if not isinstance(clip, dict):
        return {"shotId": shot_id, "status": UNKNOWN, "causes": [cause(UNCHECKED, shot_id)]}
    take = clip if key == clip.get("videoKey") else next(
        (h for h in clip.get("history") or [] if isinstance(h, dict) and h.get("videoKey") == key), None)
    if take is None:
        return {"shotId": shot_id, "status": UNKNOWN, "causes": [cause(UNCHECKED, shot_id)]}
    line = item("take", str(shot_id), take_causes(take, **take_args), [])
    return {"shotId": shot_id, "status": line["status"], "causes": line["causes"], "current": take is clip}


# --- the report --------------------------------------------------------------------------------------------------------


def report(*, direction: dict[str, Any], frames: list[dict[str, Any]], keyframes: list[dict[str, Any]],
           clips: list[dict[str, Any]], cuts: list[dict[str, Any]], notes: list[str] | None = None) -> dict[str, Any]:
    """The episode's answer: every item, the counts, and one status: ``stale`` when anything is, else ``unknown`` when
    anything is, else ``current``."""
    every = [direction, *frames, *keyframes, *clips, *cuts]
    stale = [i for i in every if i["status"] == STALE]
    unknown = [i for i in every if i["status"] == UNKNOWN]
    by_kind: dict[str, int] = {}
    for i in stale:
        for kind in {c["kind"] for c in i["causes"]}:
            by_kind[kind] = by_kind.get(kind, 0) + 1
    return {"schema": SCHEMA, "status": STALE if stale else UNKNOWN if unknown else CURRENT,
            "direction": direction, "frames": frames, "keyframes": keyframes, "clips": clips, "cuts": cuts,
            "summary": {"stale": len(stale), "unknown": len(unknown),
                        "byKind": {k: by_kind[k] for k in KINDS if k in by_kind},
                        "byLayer": {layer: sum(1 for i in stale if i["layer"] == layer)
                                    for layer in ("direction", "frame", "keyframe", "clip", "cut")}},
            "notes": list(notes or [])}


def _named(shots: list[Any]) -> str:
    shown = [str(s) for s in shots[:MOST_NAMED]]
    more = len(shots) - MOST_NAMED
    return ", ".join(shown) + (f" and {more} more" if more > 0 else "")


def cut_refusal(takes: list[dict[str, Any]]) -> str | None:
    """S6-2: the cut's refusal when a take it would use was made from an older approved version (stale), or nothing
    shows what it was made from (unknown: an older take drawn before the check, or a read that failed); else None."""
    stale = [t["shotId"] for t in takes if t.get("status") == STALE]
    unknown = [t["shotId"] for t in takes if t.get("status") not in (STALE, CURRENT)]
    if not stale and not unknown:
        return None
    parts = []
    if stale:
        parts.append(f"the clip of {_named(stale)} was made before an approved fact changed (make it again)")
    if unknown:
        parts.append(f"nothing shows what the clip of {_named(unknown)} was made from (use its newest take, or make it "
                     "again)")
    return f"{CUT_REFUSED}: " + "; ".join(parts) + "; the cut was not made"


def accept_refusal(cut: dict[str, Any] | None) -> str | None:
    """S6-2: a cut made from a take that is stale now cannot be accepted as the final video; nor one whose takes show
    nothing of what they were made from (review R-5: unknown is never current; the cut is free to make again)."""
    status = (cut or {}).get("status")
    if status == CURRENT:
        return None
    if status == STALE:
        shots = [c["subject"] for c in cut.get("causes") or [] if c.get("kind") == UPSTREAM]
        return ("This cut uses clips made before an approved fact changed"
                + (f" ({_named(shots)})" if shots else "")
                + "; make them and the cut again before it can be the final video")
    shots = [c["subject"] for c in (cut or {}).get("causes") or [] if c.get("kind") == UNCHECKED]
    return ("Nothing shows what some clips of this cut were made from"
            + (f" ({_named(shots)})" if shots else "")
            + "; make the cut again from their newest takes before it can be the final video")


def text_holds(result: dict[str, Any] | None) -> list[str]:
    """The 05 update's own refusal: the text-check holds (``TEXT_HOLDS``) the gate still finds in the shot's words, by
    code, once each."""
    return list(dict.fromkeys(f["code"] for f in (result or {}).get("findings") or []
                              if f.get("level") == "hold" and f.get("code") in TEXT_HOLDS))


def restamped(now: dict[str, Any]) -> dict[str, Any]:
    """The 05 update's new stamp for one shot: a fresh ``factGate`` entry holding only the record versions and pictures
    the words were checked against now (``rc4_fact_gate.stale`` and ``frame_item`` compare exactly these), marked as the
    update's (``by``). Review R-9: nothing of the earlier entry is kept, so no older hold, finding, ``base`` or
    ``fingerprint`` sits next to versions it does not describe (C6-4: the keyframe still compares its own ``base``)."""
    return {"versions": {"records": dict(now.get("records") or {}), "pictures": dict(now.get("pictures") or {})},
            "by": "resync"}
