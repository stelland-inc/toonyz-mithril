"""SP-1 (CD-29 option A, CD-34): the one shared path by which a decision learns the reference of the session it was made in.

A decision of an approver (approve, discard, confirm, an owner's answer) records the non-secret reference of its session
(AR-b, ``rc3_step3_approvers.configured_reference``). The session ID itself is the signed-in person's live credential:
whoever holds it is that person until the session expires. So:

- the Next.js proxies that reach a decision route send the caller's session ID in one internal header,
  ``X-Mithril-Session-Id``, and only beside ``X-Internal-Secret``. They build their headers themselves, so a copy the
  browser sent is never passed on (``src/lib/rc3/sessionReferenceHeader.ts``);
- here the header is read only when ``X-Internal-Secret`` is the server's internal secret (compared in constant time).
  Anything else (a Firebase token caller, a wrong or missing secret, no secret configured) gets no reference;
- the value is turned at once into its reference (``configured_reference``, SA-1). The session ID is never stored, logged,
  returned or put in an exception message: this module logs nothing with it and raises nothing; the dependency returns
  only the reference. Sentry's request headers and frame locals are scrubbed of it (``app/observability.py``);
- no reference key configured (SA-D7), or a value that is not a session ID of the form the app makes (64 lowercase hex
  characters, ``generateSessionId``): no reference. The Store then refuses the decision (``SESSION_REF``), so the default
  fails closed.

The reference says which session decided; it does not say who. ``by`` stays ``owner:<uid>`` of the verified user (C2),
and every route checks access to the project before any Store call. The session ID is not checked against the session
store here: the internal secret is the proof that the proxy, which read the session from its cookie, sent it.

A route takes it as a parameter: ``session_ref: SessionReference``. Nothing else in a route needs to see the session ID.
"""

from __future__ import annotations

import hmac
import re
from typing import Annotated

from fastapi import Depends, Header

from app.config import get_settings
from app.core import rc3_step3_approvers as approvers

SESSION_HEADER = "X-Mithril-Session-Id"
# The app's session IDs: 32 random bytes as lowercase hex (``src/lib/mithrilAuth.ts``, ``generateSessionId``).
_SESSION_ID = re.compile(r"[0-9a-f]{64}")


def internal_secret_holds(given: object) -> bool:
    """Whether ``given`` is the server's internal service secret. No secret configured: never."""
    configured = get_settings().internal_service_secret
    if not configured or not isinstance(given, str) or not given:
        return False
    return hmac.compare_digest(given.encode("utf-8"), configured.encode("utf-8"))


def reference_of(internal_secret: object, session_id: object) -> str | None:
    """The reference of the session the proxy named, or None. None unless the internal secret holds, the value has the
    form of the app's session IDs, and a reference key is configured."""
    if not internal_secret_holds(internal_secret):
        return None
    if not isinstance(session_id, str) or _SESSION_ID.fullmatch(session_id) is None:
        return None
    try:
        return approvers.configured_reference(session_id)
    except ValueError:  # no key configured, or a key too short: no reference (its message never names the session)
        return None


def references_can_be_made() -> bool:
    """Whether this server can make a session reference at all: a key is configured that ``configured_reference``
    takes (review L1: a key that is set but unusable refuses every decision, so the page must not offer them). Asked
    with a fixed value of the session-ID form, never a real one."""
    try:
        approvers.configured_reference("0" * 64)
    except ValueError:
        return False
    return True


async def session_reference(
    x_internal_secret: Annotated[str | None, Header(include_in_schema=False)] = None,
    x_mithril_session_id: Annotated[str | None, Header(include_in_schema=False)] = None,
) -> str | None:
    """FastAPI dependency: the session reference of this request, or None. Plain optional headers, so FastAPI never
    answers a malformed value with a validation error that would echo it."""
    return reference_of(x_internal_secret, x_mithril_session_id)


SessionReference = Annotated[str | None, Depends(session_reference)]
