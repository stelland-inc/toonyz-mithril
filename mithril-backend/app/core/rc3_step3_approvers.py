"""Step 3 M1-6 (S3-101), phase 5 (A-08): who may decide canon, and the marks every decision of theirs carries. The one
shared guard: the Step 3 store uses it, and the new S3-301 approved room versions are to use the same (AR-a), never a copy.

**The approver rule** (D6, option (b), owner 2026-11-27):
- the allowlist is server configuration (``rc3_step3_approver_uids``), never a browser-writable document. Its default is
  empty: nobody, so nothing can be approved. Before design A it holds only the owner's user ID;
- approve, discard and confirm verify the session user against it (condition 1): ``approver_id`` gives the planner an owner
  only for an allowlisted ``owner:<uid>`` writer;
- no other person may write or approve canon until client roles are enforced server-side, so any other ``owner:<uid>``
  writer is refused for every request (machine-write review (a), condition 3). Machines (``model:``, ``script:``,
  ``read:``) keep writing suggestions within their own lines; they never decide (M1-3 refuses them).
- the app's ``admin`` role and a project's ``ownerId`` give no right here: the first can be self-assigned (sandbox F-2), the
  second is browser-set (F-7).

**Identity mark** (condition 3): every approval made before design A establishes verified identity is marked
``unverified`` ("approved before identity was verified"). It must be re-confirmed by the owner after design A before it is
trusted for production use (condition 4). ``IDENTITY`` is a constant: nothing marks an approval verified today.

**Session reference** (AR-b): the raw session ID is a live credential and is never stored. What is stored is
``"<keyId>:<hex>"``, an HMAC-SHA256 of the session ID with a server secret; the key ID is kept with it so that a rotation
keeps correlation. The store never sees a session ID: it is given the reference and checks only its form.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from typing import Any

from app.core import rc3_step3_facts as facts

IDENTITY = "unverified"  # approved before identity was verified (approver rule condition 3); never "verified" before design A
_UID = re.compile(r"[A-Za-z0-9_-]{1,128}")
_KEY_ID = re.compile(r"[A-Za-z0-9_-]{1,32}")
_REFERENCE = re.compile(r"([A-Za-z0-9_-]{1,32}):([0-9a-f]{64})")


def allowlist(raw: Any) -> frozenset[str]:
    """The user IDs a configured value names: comma-separated, each trimmed. Anything else in it (a blank, an ID of another
    form) is left out, so a malformed value can only name fewer people, never more."""
    if not isinstance(raw, str):
        return frozenset()
    return frozenset(uid for uid in (part.strip() for part in raw.split(",")) if _UID.fullmatch(uid))


def configured() -> frozenset[str]:
    """The allowlist as the server is configured now."""
    from app.config import get_settings

    return allowlist(get_settings().rc3_step3_approver_uids)


def person_of(by: Any) -> str | None:
    """The user ID of an ``owner:<uid>`` writer, else None (a machine, or no writer)."""
    if facts.writer_kind(by) != facts.OWNER:
        return None
    return by.partition(":")[2]


def approver_id(by: Any, approvers: frozenset[str]) -> str | None:
    """The owner to give the planner: the writer's user ID when it is on the allowlist, else None (nothing is decided)."""
    uid = person_of(by)
    return uid if uid is not None and uid in approvers else None


def is_refused_person(by: Any, approvers: frozenset[str]) -> bool:
    """Whether ``by`` is a person who is not on the allowlist: such a writer is refused for every request."""
    uid = person_of(by)
    return uid is not None and uid not in approvers


def session_reference(session_id: str, *, key: bytes, key_id: str) -> str:
    """The non-secret reference of a session (AR-b): ``"<keyId>:<hex>"``, HMAC-SHA256 of the session ID with ``key``."""
    if not isinstance(session_id, str) or not session_id:
        raise ValueError("a session reference is made of a session ID")
    if not isinstance(key, bytes) or len(key) < 32:
        raise ValueError("the session reference key is a server secret of at least 32 bytes")
    if not isinstance(key_id, str) or not _KEY_ID.fullmatch(key_id):
        raise ValueError("the session reference key has an ID")
    return f"{key_id}:{hmac.new(key, session_id.encode('utf-8'), hashlib.sha256).hexdigest()}"


def configured_reference(session_id: str) -> str:
    """``session_reference`` with the server's configured key. Refused when no key is configured."""
    from app.config import get_settings

    settings = get_settings()
    secret = settings.rc3_step3_session_ref_key
    if not secret:
        raise ValueError("no session reference key is configured")
    return session_reference(session_id, key=secret.encode("utf-8"), key_id=settings.rc3_step3_session_ref_key_id)


def is_reference(value: Any) -> bool:
    """Whether ``value`` has the form of a session reference (a key ID and 64 lowercase hex digits). The form only: a bare
    session ID never has it, but the app's session IDs are 64 lowercase hex digits too, so ``"<keyId>:" + session ID``
    passes (review SA-1). A reference is therefore made only by ``configured_reference``, on the server; in a route, only
    through ``app.api.rc3_session_ref`` (SP-1)."""
    return type(value) is str and _REFERENCE.fullmatch(value) is not None


def marks(session_ref: str) -> dict[str, str]:
    """What a decision of an approver carries beside M1-3's document: its identity mark and its session reference."""
    if not is_reference(session_ref):
        raise ValueError("this is no session reference")
    return {"identity": IDENTITY, "session": session_ref}
