"""CC-4 (character consistency audit 2026-12-11, section 6.2; ``rc4_cast_context_enabled``): one cast context for
every consumer of an approved Step 3 character, projected per consumer profile, with a digest each consumer stores.

**Why.** Each step that needs a character's approved facts read them its own way: the storyboard rebuilt its looks, the
keyframe and the clip each composed the LOOK text, the voices read gender and life stage, the labels read age words. A
job built the Step 3 package once per reader (CC-11's review M-2 counted one more build per keyframe and clip). Nothing
recorded which approved versions and pictures a consumer was given, so a later check could not tell what it was made
from.

**Profiles** (``PROFILES``): each a fixed field list; ``project`` refuses any other name. Text profiles never carry a
picture. The profiles are the audit's, except ``planning`` (Direction 03, the editor pass, staging), which is **not
offered**: by coordinator decision CD-61 (proposal Q3 and Q7) Direction is sent behaviour facts only, never a role, a
relationship or a look, and the owner kept it so when CC-4 was started (2026-12-12). ``rc3_step3_planning`` stays the
reader for those steps.

- ``naming``: who an ID is (record, state, display names, the state's label).
- ``storyboard``: naming, plus the anchor line (``rc4_approved_look.body`` without the costume), the costume line and
  whether the face is hidden.
- ``draw`` (keyframe, state sheet, neighbour redraw): storyboard's fields, plus the approved height and the reference
  label ("Narin (child)" when the record's IDs stand at two ages, CC-11's words); pictures: the pinned picture and its
  approved crops (CC-1, CC-2), with their bytes.
- ``clip``: draw's fields without the height; the same pictures.
- ``video_plan`` (06): naming, plus the anchor and costume lines; no pictures here (06 reads its approved keyframes).
- ``qa``: the anchor facts one by one (hair colour, eyes, skin, marks, apparent age, build) and the costume facts, and
  whether the face is hidden; pictures: the approved crops.
- ``voice``: CC-7's facts (gender from the record, the age state's life stage); no pictures.

**The digest** (``project``; review M-3): SHA-256 of everything the projection says: every person's fields and pictures,
the approved version and digest each came from, who was left out and why, the scene and the profile. Two projections
with one digest say the same thing in every field; a new approval, another scene's outfit, a hidden face, a re-pin or
other pictures sent change it. A consumer stores ``record``'s ``castContext``: ``{schema, profile, sceneId, digest,
versions, people}``.

**Pictures are what was sent** (review M-2): a picture profile's ``pictures`` are the references the request sent for
the person (the whole sheet, or which crops), each with the bytes the owner's pin recorded for it; never the crops a pin
has approved but the request did not send.

**One package per job** (``one_package``): with the switch on, a job opens a memo, and every ``package_for`` call of that
job (``app.services.rc4_render_pins``) returns the first build for the same project and run; nothing else changes. The
package is shared, so it is read-only to every reader (review L-2: no reader changes it today). Two reads awaited
together before either finished may both build (review L-3): still correct, one build more.

Pure: no I/O, no clock, no settings (a context variable holds the job's memo).
"""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import json
from collections.abc import Iterator
from typing import Any

from app.core import rc3_step3_records as records
from app.core import rc4_age_variants as age_variants
from app.core import rc4_approved_look as looks
from app.core import rc4_picture_pins as pins_core
from app.core import rc4_record_names as names
from app.core import rc4_record_voice as voice

SCHEMA = "rc4.cast_context.v1"

_NAMING = ("scriptId", "recordKey", "stateKey", "name", "stateLabel")
_LINES = ("anchorLine", "costumeLine", "faceHidden")
QA_ANCHORS = ("hairColour", "eyes", "skin", "marks", "apparentAge", "build")
QA_COSTUME = ("outfit", "accessories")

# profile -> (the fields it carries, whether it carries pictures)
PROFILES: dict[str, tuple[tuple[str, ...], bool]] = {
    "naming": (_NAMING, False),
    "storyboard": ((*_NAMING, *_LINES), False),
    "draw": ((*_NAMING, *_LINES, "height", "label"), True),
    "clip": ((*_NAMING, *_LINES, "label"), True),
    "video_plan": ((*_NAMING, "anchorLine", "costumeLine"), False),
    "qa": (("scriptId", "recordKey", "stateKey", "name", "anchors", "costume", "faceHidden"), True),
    "voice": (("scriptId", "recordKey", "stateKey", "gender", "ageCategory"), False),
}
AGE_PROFILES = ("draw", "qa")  # CC-12: the profiles whose people carry ``ageBase`` (the Identity Pack's base and anchors)
NOT_OFFERED = "planning"  # CD-61: Direction, the editor pass and staging keep rc3_step3_planning

# Why an ID has no context (the others are ``rc4_approved_look``'s reasons).
NO_PERSON = "no_approved_person"


class UnknownProfileError(ValueError):
    pass


def _entry(package: dict[str, Any] | None, script_id: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    item = ((package or {}).get("lookup") or {}).get(script_id)
    if not isinstance(item, dict) or item.get("approved") is not True or not item.get("recordKey"):
        return None, None
    entry = ((package or {}).get("entries") or {}).get(item["recordKey"])
    if not isinstance(entry, dict) or entry.get("kind") not in records.WITH_STATES:
        return None, None
    return item, entry


def _text(value: Any) -> dict[str, str] | None:
    """A display text as stored (``{ko, en}``), only its string forms."""
    if not isinstance(value, dict):
        return None
    out = {k: v for k, v in sorted(value.items()) if isinstance(k, str) and isinstance(v, str) and v}
    return out or None


def _costume_look(look: dict[str, Any]) -> dict[str, Any]:
    parts = look.get("parts") or {}
    return {"parts": {k: v for k, v in parts.items() if k in (*looks.COSTUME, looks.HELD)}, "faceHidden": False}


def _pictures(pin: Any, sent: Any, crops_only: bool = False) -> list[dict[str, Any]]:
    """Review M-2: the pictures of this person the request actually sent (its references), each with its kind (the
    whole sheet, or the crop it is) and the bytes the owner's pin recorded for it (CC-1's sheet, CC-2's approved crop),
    or None for a picture no pin records (an approved state sheet, a picture sent with the pins off)."""
    pin = pin if isinstance(pin, dict) else {}
    approved = pins_core.approved_crops(pin)
    crop_shas = ((pin.get(pins_core.CROPS) or {}).get("sha256") or {}) if approved is not None else {}
    out = []
    for ref in sent or []:
        if not isinstance(ref, dict) or not isinstance(ref.get("imageRef"), str):
            continue
        kind = ref.get("crop") or "sheet"
        if crops_only and kind == "sheet":
            continue
        if kind == "sheet":
            sha = pin.get("sha256") if ref["imageRef"] == pin.get("imageRef") else None
        else:
            sha = crop_shas.get(kind) if (approved or {}).get("crops", {}).get(kind) == ref["imageRef"] else None
        out.append({"kind": kind, "imageRef": ref["imageRef"], "sha256": sha})
    return sorted(out, key=lambda p: (p["kind"], p["imageRef"]))


_OWN = object()  # person(): no label given, the projection names the person itself


def person(package: dict[str, Any] | None, script_id: str, scene_id: str | None, profile: str, *,
           face_hidden: bool = False, pin: Any = None, sent: Any = None, label: Any = _OWN,
           looked: bool = True, height: bool = True, ages: bool = False) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """``(the ID's projection for ``profile``, its source)`` or ``(None, {id, reason})``. Only the profile's fields
    (and, for a picture profile, ``pictures``: the pictures of this person ``sent``, see ``_pictures``).

    Phase B review M-1 (what a draw or clip was actually sent): ``label``, the name its labels used (CC-11's aged name
    when that was sent; None: no name was sent); ``looked`` False: C-06 did not send this person's look, so no look words are recorded;
    ``height`` False: no height was sent for this person (``project``'s ``heights``: the IDs whose height SCALE stated;
    None: every height, as before).

    CC-12 (``ages``, ``rc4_age_variants_enabled``): a ``draw`` or ``qa`` person who is a variant (one person at another
    age than the record's base, ``rc4_age_variants.variant_of``) also carries ``ageBase``: the base state and the
    anchors it shares with it (D-CC-2). Without it, or for anyone else, the projection is as before."""
    if profile not in PROFILES:
        raise UnknownProfileError(profile)
    fields, with_pictures = PROFILES[profile]
    item, entry = _entry(package, script_id)
    if entry is None:
        return None, {"id": script_id, "reason": NO_PERSON}
    state_key = item.get("stateKey")
    state = (entry.get("states") or {}).get(state_key) or {}
    found: dict[str, Any] = {"scriptId": script_id, "recordKey": item["recordKey"], "stateKey": state_key,
                             "name": _text(entry.get("display")), "stateLabel": _text(state.get("label"))}
    if any(f in fields for f in (*_LINES, "anchors", "costume", "height", "label")):
        look, source = looks.look_of(package or {}, script_id, scene_id, face_hidden)
        if look is None:
            return None, source
        parts = look["parts"]
        found.update(anchorLine=looks.body(look, costume=False), costumeLine=looks.body(_costume_look(look)),
                     faceHidden=bool(look["faceHidden"]),
                     anchors={k: parts[k] for k in QA_ANCHORS
                              if parts.get(k) and not (look["faceHidden"] and k in looks.FACE)},
                     costume={k: parts[k] for k in QA_COSTUME if parts.get(k)},
                     height=looks.height_of(package or {}, script_id, scene_id))
        if label is not _OWN:
            found["label"] = label
        else:
            display = (found["name"] or {}).get(looks.LOOK_LANGUAGE) or script_id
            aged = names.age_words(package).get(script_id)
            found["label"] = f"{display} ({aged})" if aged else display
        if not looked:
            found.update(anchorLine=None, costumeLine=None, anchors={}, costume={})
        if not height:
            found["height"] = None
    if "gender" in fields or "ageCategory" in fields:
        facts = voice.speaker_facts(package, script_id)
        if facts is None:
            return None, {"id": script_id, "reason": NO_PERSON}
        found.update(gender=facts["gender"], ageCategory=facts["ageCategory"])
    out = {k: found.get(k) for k in fields}
    if ages and profile in AGE_PROFILES:
        variant = age_variants.variant_of(package, script_id)
        if variant is not None:
            out["ageBase"] = {"baseState": variant["baseState"], "sharedAnchors": variant["sharedAnchors"]}
    if with_pictures:
        out["pictures"] = _pictures(pin, sent, crops_only=profile == "qa")
    source = {"id": script_id, "recordKey": item["recordKey"], "stateKey": state_key,
              "version": entry.get("version"), "digest": entry.get("digest")}
    return out, source


def project(package: dict[str, Any] | None, script_ids: Any, scene_id: str | None, profile: str, *,
            face_hidden: Any = (), pins: dict[str, Any] | None = None, sent: dict[str, Any] | None = None,
            labels: dict[str, str] | None = None, looked: Any = None, heights: Any = None,
            ages: bool = False) -> dict[str, Any]:
    """The cast context of ``script_ids`` for ``profile``: ``{schema, profile, sceneId, people, left, versions,
    digest}``. ``people``: ID -> projection; ``left``: why each other ID has none; ``versions``: record key ->
    ``{version, digest}``. ``pins``: CC-1's pins by asset ID (``CHAR:<id>``); ``sent``: ID -> the references the request
    sent for that person (the picture profiles' ``pictures``).

    Review M-3: the digest is of everything the projection says (every person's fields and pictures, the approved
    version and digest each came from, who was left and why), the scene and the profile: two projections with one digest
    say the same thing in every field."""
    if profile not in PROFILES:
        raise UnknownProfileError(profile)
    hidden = set(face_hidden or ())
    people: dict[str, dict[str, Any]] = {}
    left: list[dict[str, Any]] = []
    versions: dict[str, dict[str, Any]] = {}
    for script_id in sorted({i for i in script_ids or () if isinstance(i, str) and i}):
        projection, source = person(package, script_id, scene_id, profile, face_hidden=script_id in hidden,
                                    pin=(pins or {}).get(f"CHAR:{script_id}"), sent=(sent or {}).get(script_id),
                                    label=labels.get(script_id) if labels is not None else _OWN,
                                    looked=looked is None or script_id in looked,
                                    height=heights is None or script_id in heights, ages=ages)
        if projection is None:
            left.append(source)
            continue
        people[script_id] = projection
        versions[source["recordKey"]] = {"version": source["version"], "digest": source["digest"]}
    body = {"profile": profile, "sceneId": scene_id, "people": people, "left": left,
            "versions": dict(sorted(versions.items()))}
    digest = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return {"schema": SCHEMA, **body, "digest": digest}


def of_sent(package: dict[str, Any] | None, profile: str, ids: Any, sent: Any,
            scenes: dict[str, list[str]] | None = None) -> dict[str, Any]:
    """CC-4 slice 2 (review H-2): the context of a consumer that is sent a text made elsewhere (05's looks block, 06's
    descriptions), not this module's projection: the IDs it was sent, their records' approved versions, and a digest of
    exactly what it was sent (``sent``) with those versions. Never the text itself. ``{schema, profile, people, left,
    versions, scenes, digest}``; ``left``: sent IDs with no approved person record."""
    if profile not in PROFILES:
        raise UnknownProfileError(profile)
    people: list[str] = []
    left: list[str] = []
    versions: dict[str, dict[str, Any]] = {}
    for script_id in sorted({i for i in ids or () if isinstance(i, str) and i}):
        item, entry = _entry(package, script_id)
        if entry is None:
            left.append(script_id)
            continue
        people.append(script_id)
        versions[item["recordKey"]] = {"version": entry.get("version"), "digest": entry.get("digest")}
    body = {"profile": profile, "people": people, "left": left, "versions": dict(sorted(versions.items())),
            "scenes": {k: sorted(v) for k, v in sorted((scenes or {}).items())}, "sent": sent}
    digest = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return {"schema": SCHEMA, **{k: v for k, v in body.items() if k != "sent"}, "digest": digest}


def record(context: dict[str, Any]) -> dict[str, Any]:
    """What a consumer stores (``castContext``): the profile, the digest and the versions, never the texts."""
    return {"schema": SCHEMA, "profile": context["profile"], "sceneId": context.get("sceneId"),
            "digest": context["digest"], "versions": context["versions"], "people": sorted(context["people"])}


# --- one package per job ---------------------------------------------------------------------------------------------------

_MEMO: contextvars.ContextVar[dict[tuple[str, str], Any] | None] = contextvars.ContextVar("rc4_cast_context",
                                                                                          default=None)


# Phase B review L-7: the job's identity records (``rc3Identity``: who hides a face, the variant links), one read per
# project per job, kept apart from the package memo but opened and closed with it.
_IDENTITY: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar("rc4_identity_records", default=None)


@contextlib.contextmanager
def one_package() -> Iterator[None]:
    """Within the block, ``package_for`` builds the Step 3 package of a project and run once and returns that build to
    every later call (the job's one package), and the project's identity records are read once and given to every later
    reader (``identity_memo``, Phase B review L-7)."""
    token = _MEMO.set({})
    identity = _IDENTITY.set({})
    try:
        yield
    finally:
        _IDENTITY.reset(identity)
        _MEMO.reset(token)


def memo() -> dict[tuple[str, str], Any] | None:
    """The job's memo, or None outside ``one_package`` (every build as before)."""
    return _MEMO.get()


def identity_memo() -> dict[str, Any] | None:
    """Phase B review L-7: the job's identity-records memo (project ID -> the one read's answer), or None outside
    ``one_package`` (every read as before)."""
    return _IDENTITY.get()


def memo_built(project_id: str) -> dict[str, Any] | None:
    """Phase B review L-2: the package the job already built for ``project_id`` (one run per job), or None: outside a
    memo, before the job's first build, or when that build was refused."""
    held = [answer[0] for (project, _run), answer in (_MEMO.get() or {}).items()
            if project == project_id and isinstance(answer, tuple) and isinstance(answer[0], dict)]
    return held[0] if len(held) == 1 else None
