import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../rc3-script/orchestrator/rc3Session";

import * as Sentry from "@sentry/nextjs";

/**
 * RC4 E2-3 (E2-3 Q2): the proxy of the owner's Background Bible review API (E2-2). It relays exactly these calls and
 * nothing else; it is not a generic proxy:
 *
 * - `GET  /api/rc3-bible/project-rooms?projectId=`      → `GET  /api/v1/rc3-bible/project-rooms`
 * - `GET  /api/rc3-bible/room?root=&envId=&roomId=`     → `GET  /api/v1/rc3-bible/room`
 * - `POST /api/rc3-bible/decisions`                     → `POST /api/v1/rc3-bible/decisions`
 * - RC4 E2-6: `GET /api/rc3-bible/views?root=&envId=&roomId=` and `POST /api/rc3-bible/views/{draw,check,decision}`
 *   → the same paths under `/api/v1/rc3-bible` (drawing and checking are paid; the backend checks the confirmed
 *   estimate, the owner and the freeze). RC4 E2-4b adds `POST /api/rc3-bible/views/read` (paid, like a check).
 *
 * The backend host is fixed by the server's environment; only known query parameters and body fields, checked
 * against the backend's own formats, are forwarded. The caller's identity comes from the session (never from the
 * request), sent as the internal service headers every RC3 proxy uses. The backend's whole error detail is relayed
 * (`code`, `message`, `currentDecisionVersion`), so the UI can show a decision conflict.
 */

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

// RC4 E2-6: drawing a view waits for the image model (the backend records the request first, so a timeout here never
// draws twice: the same requestId replays).
export const maxDuration = 300;

type Session = { userId: string; email?: string | null; role?: string | null };
type Context = { params: Promise<{ action?: string[] }> };

// The backend's formats (app/api/routes/rc3_bible.py), checked here too so nothing else reaches the query string.
const ROOT = /^(series|projects)\/[A-Za-z0-9_-]{1,128}$/;
const ID = /^[A-Za-z0-9_.-]{1,200}$/;

// The decision body fields the backend reads; anything else (an actor, a stray field) is dropped.
const DECISION_FIELDS = [
  "root",
  "envId",
  "roomId",
  "action",
  "expectedDecisionVersion",
  "requestId",
  "reason",
  "group",
  "viewId",
  "checklist",
  "overrideReason",
  "version",
  "to",
  // RC4 E2-4: the wall-order edit.
  "objects",
  "kind",
] as const;

// RC4 E2-6: the body fields of each view call; anything else is dropped.
const VIEW_POST_FIELDS: Record<string, readonly string[]> = {
  "views/draw": ["root", "envId", "roomId", "wall", "note", "requestId", "confirmCostUsd"],
  "views/check": ["root", "envId", "roomId", "viewId", "requestId", "confirmCostUsd"],
  "views/decision": ["root", "envId", "roomId", "action", "viewId", "requestId", "reason", "overrideReason"],
  // RC4 E2-4b: read one approved view (paid, like a check)
  "views/read": ["root", "envId", "roomId", "viewId", "requestId", "confirmCostUsd"],
};
const POST_FIELDS: Record<string, readonly string[]> = { decisions: DECISION_FIELDS, ...VIEW_POST_FIELDS };

function headers(session: Session) {
  return {
    "Content-Type": "application/json",
    "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
    "X-User-Id": session.userId,
    "X-User-Email": session.email || "",
    "X-User-Role": session.role || "",
    ...correlationHeaders(),
  };
}

const notFound = () => NextResponse.json({ error: "Unknown action" }, { status: 404 });
const badRequest = (message: string) => NextResponse.json({ error: message, code: "invalid_request" }, { status: 400 });

async function relay(response: Response) {
  const text = await response.text();
  let data;
  try {
    data = JSON.parse(text);
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json(unreadableBackend(text), { status: 502 });
  }
  if (!response.ok) {
    const detail = data?.detail;
    const typed = detail && typeof detail === "object" && !Array.isArray(detail) ? detail : null;
    const { message, code, ...rest } = (typed ?? {}) as Record<string, unknown>;
    return NextResponse.json(
      {
        ...rest,
        error: (typeof message === "string" ? message : typeof detail === "string" ? detail : null) || "Request failed",
        code: typeof code === "string" ? code : undefined,
      },
      { status: response.status }
    );
  }
  return NextResponse.json(data);
}

async function action(context: Context): Promise<string> {
  const parts = (await context.params).action ?? [];
  if (parts.length === 1) return parts[0];
  // RC4 E2-6: the three view POSTs are the only two-part paths.
  return parts.length === 2 && parts[0] === "views" ? `views/${parts[1]}` : "";
}

/** RC4 E2-3: a room's review, or the rooms a project's sheets are bound to. */
export async function GET(request: NextRequest, context: Context) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const params = request.nextUrl.searchParams;
    const name = await action(context);
    let query: URLSearchParams;
    if (name === "project-rooms") {
      const projectId = params.get("projectId") || "";
      if (!ID.test(projectId)) return badRequest("projectId must be a plain ID");
      query = new URLSearchParams({ projectId });
    } else if (name === "room" || name === "views") {
      const root = params.get("root") || "";
      const envId = params.get("envId") || "";
      const roomId = params.get("roomId") || "";
      if (!ROOT.test(root) || !ID.test(envId) || !ID.test(roomId)) return badRequest("root, envId and roomId are required");
      query = new URLSearchParams({ root, envId, roomId });
    } else {
      return notFound();
    }
    return relay(await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-bible/${name}?${query}`, { headers: headers(gate.session) }));
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Could not read the room review" }, { status: 500 });
  }
}

/** RC4 E2-3: one owner decision (the backend checks the owner, the freeze and the decision version). */
export async function POST(request: NextRequest, context: Context) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const name = await action(context);
    const fields = Object.prototype.hasOwnProperty.call(POST_FIELDS, name) ? POST_FIELDS[name] : null;
    if (!fields) return notFound();
    const raw = await request.json().catch(() => null);
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) return badRequest("A JSON object is required");
    const body: Record<string, unknown> = {};
    for (const field of fields) {
      if (field in raw) body[field] = (raw as Record<string, unknown>)[field];
    }
    return relay(
      await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-bible/${name}`, {
        method: "POST",
        headers: headers(gate.session),
        body: JSON.stringify(body),
      })
    );
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Could not record the decision" }, { status: 500 });
  }
}
