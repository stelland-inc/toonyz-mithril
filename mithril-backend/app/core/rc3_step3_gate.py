"""E-04b (S3-110, M6): the graded readiness gate before Direction. Pure: what a Step 3 package says is not ready, and
whether a person's written reason may start Direction anyway.

The Step 3 proposal (revision 3, 2026-11-22), sections 11.12 and 12.5 (Q3, option C2: a graded gate from M6, switched on
together with the part that makes Direction read the records), 12.9 (Q7: roles are used for review order and
readiness only) and 12.13 (Q11); coordinator decisions CD-61 (Q3 and Q7 adopted as the proposal states them) and
CD-66 (E04B-Q1: the role comes from the package's ``roles`` map, A-19 amendment; an unknown role counts as required).

**What it reads.** Only a package built by A-19's entry point (``rc3_step3_package.build_for_episode``): its scenes'
cast (who a line of the script names), its ``lookup`` (whether each script ID is approved), its ``notApproved`` list and
its ``roles`` and ``kinds`` (``role_of`` / ``kind_of``: a package without them reads as unknown). Never a record.

**Who counts** (E04B-Q3, from section 12.5's table), for each record on a scene's cast (named by a line, or there by a
paragraph):

- **required** (not ready: Direction stops): a person, creature or placeholder whose role is ``main`` or
  ``supporting``; one of those kinds with no role; a record whose kind is not known (unreadable, missing, or no record
  at all). CD-66: unknown is required, fail closed.
- **optional** (not ready: a warning): a person, creature or placeholder whose role is ``extra``; a group; a narrator
  (section 12.5: "Extras, places used once, groups").
- **not checked** (listed as not checked, never as ready): a story prop (kind ``prop``, or an ``I_`` script ID with no
  record). Its rule, an approved record and sheet that a line attaches, is M5's.

Section 12.5 names main **and** supporting characters as required; this module follows it (E04B-Q3), so a supporting
character that is not approved stops Direction as a main one does. ``ROLE_CLASS`` is the one place the classes are set.

**Ready** for a record: it is approved (it has an entry), every script ID it is named by in a scene is approved (its
state an approved state applied by ID), and, for a required one, no state of it that this episode applies by its moments
is unapproved (``STATE_NOT_APPROVED``), no visibility rule this episode applies to it by moments is undecided, and no
visibility rule of its approved version, of any scope, was raised by the tool and left undecided (``undecidedRules``;
both ``RULE_NOT_APPROVED``). A dismissed rule is decided. A series record not confirmed for the episode is not
approved (``SERIES``, Q13). A record in a scene only by a paragraph (``appearsIn``) is approved by construction; only
its states and rules are asked about (the gate's own package, built without paragraphs, has no such member). A moment
whose paragraph the given text lacks (``MOMENT_NOT_FOUND``) is not asked about: the gate is built without paragraphs.

**Not checked yet** (``NOT_CHECKED``, always listed): recurring rooms (K-4b), story props (M5), open identity questions
on a required entry (no reader yet), the "check: source changed" flags (Q11, not built), visibility rules raised after
the approved version (``PENDING_RULES``: the package carries approved versions only) and records in a scene only by a
paragraph (``PARAGRAPH_ONLY_MEMBERS``: the gate's package has none). Never called ready.

**What the verdict records** (E04B-R-L3): the approved versions it saw (``versions``, comparable with the versions of
the direction's stored package; the two digests are not, since only the direction's package is built with paragraphs)
and the script digest it judged (``scriptDigest``, set by the service from the run it read).

**The verdict.** ``STOP`` when a required record is not ready, or when the records could not be read at all (``failed``:
fail closed); ``WARN`` when only optional ones are not ready; ``READY`` otherwise. A ``STOP`` lets Direction start only
with an override (``override_errors``): a written reason (trimmed, ``MOST_REASON_CHARS`` at most, at least
``LEAST_REASON_CHARS``, no control characters but a line break) that names every required script ID the stop lists,
given on a manual start (never the automatic one) by a person the approver rule allows (``rc3_step3_approvers``).

Pure: no I/O, no clock, no settings.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from app.core import rc3_direction
from app.core import rc3_step3_package as package_module
from app.core import rc3_step3_records as records

SCHEMA = "rc3.step3.gate.v1"

READY, WARN, STOP = "READY", "WARN", "STOP"
REQUIRED, OPTIONAL, NOT_A_CHARACTER = "required", "optional", "notChecked"

# E04B-Q3 (section 12.5): which records stop Direction and which only warn. None is a role not known (CD-66: required).
ROLE_CLASS: dict[str | None, str] = {"main": REQUIRED, "supporting": REQUIRED, "extra": OPTIONAL, None: REQUIRED}
# Kinds with no role of their own: a group and a narrator only warn; a story prop is not checked here (M5).
KIND_CLASS: dict[str, str] = {records.GROUP: OPTIONAL, records.NARRATOR: OPTIONAL, records.PROP: NOT_A_CHARACTER}

# Why a record is not ready (the package's reasons for a whole record, then these two).
NO_RECORD = package_module.NO_RECORD
# A script ID of an approved record whose state is not an approved state applied by ID.
ID_NOT_APPROVED = "ID_NOT_APPROVED"
_RECORD_REASONS = (package_module.UNREADABLE, package_module.MISSING, package_module.SERIES, package_module.HISTORY,
                   package_module.LINK, package_module.NOT_APPROVED, package_module.NO_MARK)
# Reasons inside an approved record that keep a required one from being ready (section 12.5: used states, visibility).
_REQUIRED_PARTS = (package_module.STATE_NOT_APPROVED, package_module.RULE_NOT_APPROVED)

# What the gate cannot read yet and so never calls ready (section 12.5 rows it has no reader for).
# E-04b fix pass: PENDING_RULES (MC-2, E04B-R-M2) are visibility rules raised after the approved version, in a pending
# one the package does not carry; PARAGRAPH_ONLY_MEMBERS (E04B-R-L8) are records in a scene only by a paragraph, which
# the gate's package (built without paragraphs) does not have.
NOT_CHECKED = ("ROOMS", "PROPS", "IDENTITY_QUESTIONS", "SOURCE_FLAGS", "PENDING_RULES", "PARAGRAPH_ONLY_MEMBERS")

# Why the records could not be read (``failed``): the package was refused or its build raised.
FAILED_READ = "READ_FAILED"

# The override's written reason.
LEAST_REASON_CHARS = 10  # as the page's other "with a reason" boxes (ApproveAnyway)
MOST_REASON_CHARS = 1000
MOST_OVERRIDE_IDS = 200
_SCRIPT_ID = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,79}")

# Why an override is refused (``override_errors``).
REASON_MISSING = "REASON_MISSING"
REASON_TOO_SHORT = "REASON_TOO_SHORT"
REASON_TOO_LONG = "REASON_TOO_LONG"
REASON_CONTROL = "REASON_CONTROL"
IDS_INVALID = "IDS_INVALID"
IDS_NOT_COVERED = "IDS_NOT_COVERED"


def class_of(kind: str | None, role: str | None) -> str:
    """The class of a record by its kind and role (``ROLE_CLASS``, ``KIND_CLASS``): a kind without a role of its own is
    classed by its kind; any other kind, or a kind not known, by its role (not known: required)."""
    if kind in KIND_CLASS:
        return KIND_CLASS[kind]
    return ROLE_CLASS.get(role if role in records.ROLES else None, REQUIRED)


def _item(key: str | None, kind: str | None, role: str | None) -> dict[str, Any]:
    return {"recordKey": key, "kind": kind, "role": role, "ids": [], "scenes": [], "why": []}


def evaluate(package: dict[str, Any]) -> dict[str, Any]:
    """The gate's verdict on a package: ``{schema, status, required, optional, notChecked, failed, packageDigest}``.
    ``required`` and ``optional`` list each record that is not ready, once, in the order the script first names it:
    ``{recordKey, kind, role, ids, scenes, why}`` (``ids`` the script IDs it is named by, ``scenes`` where, ``why`` the
    reasons, sorted). Script IDs and codes only, never a text."""
    lookup = package["lookup"]
    whole: dict[str, str] = {}  # a record's own reason, from the package's notApproved list
    parts: dict[str, set[str]] = {}  # the reasons inside an approved record that keep a required one from being ready
    for missing in package["notApproved"]:
        key, reason = missing["recordKey"], missing["reason"]
        if key is None:
            continue
        if reason in _RECORD_REASONS and missing["id"] is None and missing["stateKey"] is None:
            whole.setdefault(key, reason)
        elif reason in _REQUIRED_PARTS and missing["id"] is None:
            parts.setdefault(key, set()).add(reason)
    for key, entry in package["entries"].items():
        # MC-2 (section 12.5, "every visibility rule the tool raised ... confirmed or dismissed"): a rule of the
        # approved version nobody decided, whatever its scope. A package that does not say which (no
        # ``undecidedRules``) counts every rule it left out as undecided (fail closed).
        undecided = package_module.undecided_rules_of(package, key)
        if undecided is None:
            undecided = [w for w in entry.get("omitted") or [] if isinstance(w, str) and w.startswith("visibility.")]
        if undecided:
            parts.setdefault(key, set()).add(package_module.RULE_NOT_APPROVED)
    items: dict[tuple[str, str], dict[str, Any]] = {}
    order: list[tuple[str, str]] = []
    for scene_id, scene in package["scenes"].items():
        for member in scene["cast"]:
            key = member["recordKey"]  # one by a paragraph only (appearsIn) is approved: its parts are asked
            if key is None:
                script_id = member["ids"][0]
                kind = records.PROP if rc3_direction.is_item_ref(script_id) else None
                handle, role, why = ("id", script_id), None, {NO_RECORD}
            else:
                kind, role = package_module.kind_of(package, key), package_module.role_of(package, key)
                handle, why = ("record", key), set()
                if key in whole:
                    why.add(whole[key])
                elif key not in package["entries"]:
                    why.add(package_module.NOT_APPROVED)
                elif any(not (lookup.get(i) or {}).get("approved") for i in member["ids"]):
                    why.add(ID_NOT_APPROVED)
            cls = class_of(kind, role)
            if cls == REQUIRED and key is not None and key in package["entries"]:
                why |= parts.get(key, set())
            if cls == NOT_A_CHARACTER or not why:
                continue
            if handle not in items:
                items[handle] = {**_item(key, kind, role), "class": cls}
                order.append(handle)
            item = items[handle]
            item["ids"] += [i for i in member["ids"] if i not in item["ids"]]
            if scene_id not in item["scenes"]:
                item["scenes"].append(scene_id)
            item["why"] = sorted(set(item["why"]) | why)
    listed = [items[h] for h in order]
    required = [{k: v for k, v in i.items() if k != "class"} for i in listed if i["class"] == REQUIRED]
    optional = [{k: v for k, v in i.items() if k != "class"} for i in listed if i["class"] == OPTIONAL]
    status = STOP if required else WARN if optional else READY
    # E04B-R-L3: the approved versions the verdict saw (they do not depend on paragraphs, so they compare with the
    # direction's stored package's ``versions``; its digest does not, since that package is built with paragraphs).
    versions = {k: pin.get("version") for k, pin in ((package.get("pins") or {}).get("records") or {}).items()}
    return {"schema": SCHEMA, "status": status, "required": required, "optional": optional,
            "notChecked": list(NOT_CHECKED), "failed": None, "packageDigest": package.get("digest"),
            "versions": dict(sorted(versions.items())), "scriptDigest": None}


def failed(code: str) -> dict[str, Any]:
    """The verdict when the records could not be read: a stop (fail closed), with nothing listed and ``failed`` set."""
    return {"schema": SCHEMA, "status": STOP, "required": [], "optional": [], "notChecked": list(NOT_CHECKED),
            "failed": code if isinstance(code, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,39}", code) else FAILED_READ,
            "packageDigest": None, "versions": {}, "scriptDigest": None}


def required_ids(verdict: dict[str, Any]) -> list[str]:
    """Every script ID the required records of a verdict are named by, sorted, once each."""
    return sorted({i for item in verdict["required"] for i in item["ids"]})


def clean_reason(reason: Any) -> str | None:
    """The reason as it is stored: trimmed at both ends; None when it is not text."""
    return reason.strip() if isinstance(reason, str) else None


def override_errors(verdict: dict[str, Any], reason: Any, ids: Any) -> list[str]:
    """Why an override may not start Direction past this verdict, or []. The reason is required and bounded; it may hold
    line breaks and no other control or format character. ``ids`` must be script IDs, and must name every required
    script ID of the verdict (a list the person saw that has since grown is refused, so nobody overrides what they were
    not shown)."""
    out: list[str] = []
    text = clean_reason(reason)
    if not text:
        out.append(REASON_MISSING)
    elif len(text) < LEAST_REASON_CHARS:
        out.append(REASON_TOO_SHORT)
    elif len(text) > MOST_REASON_CHARS:
        out.append(REASON_TOO_LONG)
    elif any(c != "\n" and unicodedata.category(c) in ("Cc", "Cf", "Cs", "Co", "Zl", "Zp") for c in text):
        out.append(REASON_CONTROL)
    if not isinstance(ids, list) or len(ids) > MOST_OVERRIDE_IDS or not all(
            isinstance(i, str) and _SCRIPT_ID.fullmatch(i) for i in ids):
        out.append(IDS_INVALID)
    elif not set(required_ids(verdict)) <= set(ids):
        out.append(IDS_NOT_COVERED)
    return out


def record(verdict: dict[str, Any], *, by: str, at: Any, auto: bool, reason: str | None = None,
           ids: list[str] | None = None) -> dict[str, Any]:
    """What is stored beside the direction (``directions/{d}/step3/gate``): the verdict as it was when Direction
    started (with the script digest it judged and the approved versions it saw), whether the start was automatic, and
    the override when a stop was overridden; None otherwise. The override holds who, when, the reason and the script
    IDs the stop **listed** (E04B-R-L2: never what the page sent beyond them; ``extraIds`` counts those, which are
    ignored)."""
    override = None
    if verdict["status"] == STOP and reason is not None:
        listed = required_ids(verdict)
        sent = {i for i in ids or [] if isinstance(i, str)}
        override = {"by": by, "at": at, "reason": reason, "ids": listed, "extraIds": len(sent - set(listed))}
    return {**verdict, "auto": bool(auto), "startedBy": by, "startedAt": at, "override": override}


# E-04c (E04B-D3, AC-E04B-6): the field of the direction document that carries a copy of what the gate said, for the
# later screens (the page reads the direction document already; it never reads ``directions/{d}/step3/gate``).
DIRECTION_FIELD = "step3Gate"


def direction_copy(stored: dict[str, Any]) -> dict[str, Any]:
    """What the direction document carries of the gate record (``record``): its status, whether the start was
    automatic, and the override's time, reason and script IDs (None when nothing was overridden). Never who: the user ID
    stays in the gate record."""
    override = stored.get("override")
    return {"status": stored["status"], "auto": bool(stored.get("auto")),
            "override": None if override is None else {"at": override["at"], "reason": override["reason"],
                                                       "ids": list(override["ids"])}}


def page_view(verdict: dict[str, Any]) -> dict[str, Any]:
    """What the page is told of a verdict: the script IDs and roles of each listed record (it words them itself, in the
    story's own names), and whether the records could not be read. No record key, no code of the package."""
    def people(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{"ids": list(item["ids"]), "role": item["role"]} for item in items]

    return {"status": verdict["status"], "required": people(verdict["required"]),
            "optional": people(verdict["optional"]), "failed": verdict["failed"] is not None}
