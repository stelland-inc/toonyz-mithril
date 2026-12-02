/**
 * SP-1 (CD-29 option A, CD-34): how a Next.js proxy tells the backend which session a decision is made in.
 *
 * A decision (approve, discard, confirm, an owner's answer) records the non-secret reference of its session. The backend
 * makes that reference itself (`app/api/rc3_session_ref.py`), from the session ID this header carries:
 * - it is sent only by a proxy, only on a decision route, and only beside `X-Internal-Secret`; the backend reads it only
 *   when that secret holds;
 * - its value is the session the proxy just read from its own cookie (`requireRc3Session`), never anything the browser
 *   sent. Proxies build the backend's headers themselves, from nothing the request carried, so a copy of this header in
 *   the browser's request is never passed on;
 * - the session ID is the person's live credential: it is never logged, put in a body, or returned to the page.
 *
 * Use: `{ ...internalHeaders, ...sessionHeader(INTERNAL_SERVICE_SECRET, session.id) }` on a decision route only.
 */

export const SESSION_HEADER = "X-Mithril-Session-Id";

/** The header for a decision route: the session's ID, or nothing when there is no internal secret or no session ID. */
export function sessionHeader(internalSecret: string, sessionId: unknown): Record<string, string> {
  if (!internalSecret || typeof sessionId !== "string" || !sessionId) return {};
  return { [SESSION_HEADER]: sessionId };
}
