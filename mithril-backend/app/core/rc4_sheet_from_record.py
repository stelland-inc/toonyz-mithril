"""C-12 (S3-202, M2): the look a character sheet is drawn from, taken from the script ID's approved Step 3 record version
only, for the RC3 sheets step's new template function (``getCharacterSheetFromRecordPrompt``, ``PropDesigner/types.ts``).

The Step 3 proposal's M2 acceptance ("The sheet request **built** for an approved version contains its approved look
fields and nothing else: no behaviour, no scene moment"); the master plan's C-12 row ("the new request holds look fields
only"). The sheet request is built on the page; this module gives it the look, and the page sends nothing else of the
character.

**C-06's builder, not a copy** (``app.core.rc4_approved_look``). A script ID stands for one record and one state of it in
the package's ``lookup``; only an ID the package marks ``approved`` counts. Its look is ``compose``d from the record's
shared traits, then, when the ID's own state is an outfit, transformation or condition applied by ID, the age state that
state ``modifies`` (proposal 5.4: such a state "defines only what differs"; coordinator decision CD-71, review
C12-R-M1), then the ID's own state, field by field, each fact as the package counts it (an override where there is
one, else a story fact or a design; a suggestion, what is not known or a disagreement is never a fact of a package).
No state applied by paragraphs is added: those are scene moments (an outfit or a condition in some scenes), and a
sheet is the state the ID stands for in every scene. An approved gender (coordinator decision C4, C12-A10) is one of
these facts, layered the same way and said first, next to the age; a look without one is the text it was. ``parts_of``
puts it in the one language (Question B, proposed:
English only, ``LOOK_LANGUAGE`` / ``model_text``), and ``body`` says it in the card line's words, so a sheet, its
keyframes and its clips (C-06) say the same words for one character in one state. Behaviour (``personality``,
``speech``) is no appearance field, so it is never in it.

**The hidden-face rule wins (S3-208a, C-01, C-06).** No ``eyes``, ``face`` or ``marks`` words when the face is hidden for
the sheet: the source's face-hidden constraint (the identity records, read by the service), or an approved visibility
rule of the record that applies in every scene (scope ``always`` or ``until_reveal``, exactly the rules the package lists
in every scene's cast, so C-06 hides the face in every keyframe too), or a visibility rule of the record that nobody has
decided (C-12's own choice: it might hide the face, and an undecided rule's text is never in a package; the readiness
gate before Direction stops a start on it, E-04b). A rule tied to moments hides the face in those scenes only: the
sheet keeps it. The sheet's layout is unchanged (the layout without a face is S3-401 part b).

Pure: no I/O, no clock, no settings. The reads are ``app.services.rc4_sheet_from_record``.
"""

from __future__ import annotations

from typing import Any

from app.core import rc3_step3_records as records
from app.core import rc4_approved_look as looks

SCHEMA = "rc4.sheet_from_record.v1"

# Why a sheet is drawn as today: C-06's reasons, for the same causes.
NO_RECORD = looks.NO_RECORD  # no link holds the ID
NOT_APPROVED = looks.NOT_APPROVED  # the record or the ID's state is not approved
NOT_A_PERSON = looks.NOT_A_PERSON  # a record of a kind with no states (a group, a prop, the narrator)
NO_LANGUAGE = looks.NO_LANGUAGE  # a fact of the look has no form in LOOK_LANGUAGE
NO_BASE_STATE = "no_base_state"  # the ID's state modifies a state the approved version does not have (CD-71)
EMPTY = looks.EMPTY  # the approved look states nothing (or, for a hidden face, nothing but the face; or only a gender)

# Why no look was made at all (besides the reader's own refusals: OFF, NOT_OPTED_IN, source_unavailable, read_failed).
IDENTITY_UNREADABLE = looks.IDENTITY_UNREADABLE  # the face-hidden constraints could not be read
BUILD_FAILED = looks.BUILD_FAILED  # the looks could not be made from what was read

# A visibility rule with one of these scopes applies in every scene (the package lists it in every scene's cast).
EVERY_SCENE = ("always", "until_reveal")

# Why a sheet's face is hidden (``source.faceHiddenBy``).
BY_SOURCE, BY_RULE, BY_UNDECIDED = "source", "rule", "undecided"

ANSWER_KEYS = ("schema", "language", "refused", "looks", "fallback")


def hidden_in_every_scene(entry: dict[str, Any]) -> bool:
    """Whether an approved record has an approved visibility rule that applies in every scene."""
    rules = entry.get("visibility") or {}
    return any(isinstance(rule, dict) and rule.get("scope") in EVERY_SCENE for rule in rules.values())


def rule_undecided(package: dict[str, Any], entry: dict[str, Any]) -> bool:
    """Whether a visibility rule of the record is not decided: listed in the package's ``undecidedRules``; for a package
    without that map (stored before the E-04b fix pass), any visibility rule whose fact does not count."""
    known = package.get("undecidedRules")
    if isinstance(known, dict):
        return bool(known.get(entry.get("recordKey")))
    return any(isinstance(place, str) and place.startswith("visibility.") for place in entry.get("omitted") or [])


def look_of(package: dict[str, Any], script_id: str,
            face_hidden: bool = False) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """``(look, source)`` for the sheet of one script ID, or ``(None, {id, reason})`` when it has no usable approved
    look. ``look``: ``{"text": ...}``, the words of the approved look (C-06's ``body``, costume included) ending with a
    full stop; ``source``: the record key, the ID's state, the approved version and its digest, and why the face is
    hidden (``faceHiddenBy``, empty when it is not)."""
    item = (package.get("lookup") or {}).get(script_id)
    if not isinstance(item, dict) or not item.get("recordKey"):
        return None, {"id": script_id, "reason": NO_RECORD}
    key, state = item["recordKey"], item.get("stateKey")
    entry = (package.get("entries") or {}).get(key)
    if item.get("approved") is not True or not isinstance(entry, dict):
        return None, {"id": script_id, "reason": NOT_APPROVED}
    if entry.get("kind") not in records.WITH_STATES or state not in (entry.get("states") or {}):
        return None, {"id": script_id, "reason": NOT_A_PERSON}
    # CD-71 (C12-R-M1): a state that modifies another (an outfit, a transformation or a condition; an age state
    # modifies nothing) is drawn on top of the age state it names, which supplies everything it does not change.
    own = entry["states"][state]
    base = own.get("modifies") if isinstance(own, dict) else None
    if base is not None and (base == state or base not in entry["states"]):
        return None, {"id": script_id, "reason": NO_BASE_STATE}
    base_layer = [f"states.{base}"] if base is not None else []
    parts, why = looks.parts_of(looks.compose(entry, ["shared", *base_layer, f"states.{state}"]))
    if parts is None:
        return None, {"id": script_id, "reason": why}
    by = [name for name, hides in ((BY_SOURCE, face_hidden), (BY_RULE, hidden_in_every_scene(entry)),
                                   (BY_UNDECIDED, rule_undecided(package, entry))) if hides]
    said = looks.body({"parts": parts, "faceHidden": bool(by)}, costume=True)
    if not said or looks.gender_only(parts, bool(by)):  # C4 review GEN-R-M2: a gender alone keeps today's sheet
        return None, {"id": script_id, "reason": EMPTY}
    source = {"id": script_id, "recordKey": key, "stateKey": state, "version": entry.get("version"),
              "digest": entry.get("digest"), "faceHiddenBy": by}
    return {"text": f"{said}."}, source


def looks_of(package: dict[str, Any], face_hidden: Any = ()) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """``(looks by ID, fallback)`` for every script ID of the package's links, in sorted order: each usable approved
    look with where it came from (``{"text", "source"}``), and why each other ID is drawn as today."""
    hidden = set(face_hidden or ())
    found: dict[str, dict[str, Any]] = {}
    fallback: list[dict[str, Any]] = []
    for script_id in sorted(i for i in (package.get("lookup") or {}) if isinstance(i, str) and i):
        look, source = look_of(package, script_id, script_id in hidden)
        if look is None:
            fallback.append(source)
        else:
            found[script_id] = {**look, "source": source}
    return found, fallback


def answer(*, refused: str | None = None, found: dict[str, dict[str, Any]] | None = None,
           fallback: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """What the route answers: every key of ``ANSWER_KEYS``. With ``refused`` no look was made, and every sheet is drawn
    as today."""
    return {"schema": SCHEMA, "language": looks.LOOK_LANGUAGE, "refused": refused, "looks": dict(found or {}),
            "fallback": list(fallback or [])}
