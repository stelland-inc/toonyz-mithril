import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../rc3-script/orchestrator/rc3Session";
import { sessionHeader } from "@/lib/rc3/sessionReferenceHeader";

import * as Sentry from "@sentry/nextjs";

/**
 * S3-302: the proxy of the room page's API (`app/api/routes/rc4_room_records.py`). It relays exactly these calls and
 * nothing else; it is not a generic proxy:
 *
 * - `GET  /api/rc4-room-records?project_id=`                → `GET  /api/v1/rc4-room-records`
 * - `GET  /api/rc4-room-records/record?project_id=&room_key=` → `GET  /api/v1/rc4-room-records/record`
 * - `GET  /api/rc4-room-records/pack-sources?project_id=`   → `GET  /api/v1/rc4-room-records/pack-sources`
 * - `POST /api/rc4-room-records/{import,accept-wall,answer-count,pack,pack-import,pack-set,new-space,approve,discard}` →
 *   the same paths under `/api/v1`
 *
 * The page sends intents, never operations: only the body fields each call reads are forwarded (no `by`, no `ops`,
 * no quote, no free value but the approve or discard reason). The caller's identity comes from the session, sent as
 * the internal service headers every RC3 proxy uses. The backend's whole error detail is relayed (`code`, `message`).
 *
 * SP-1: approve and discard are decisions, so they also carry the session's ID in `X-Mithril-Session-Id`
 * (`sessionReferenceHeader.ts`), beside the internal secret. Reads and the other writes never carry it. The headers are
 * built here from the session alone; nothing of the browser's request headers is passed on.
 */

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

type Session = { id?: string; userId: string; email?: string | null; role?: string | null };
/** The actions that decide, and so record the session they were made in (SP-1). */
const DECISIONS = new Set(["approve", "discard"]);
type Context = { params: Promise<{ action?: string[] }> };

// The backend's formats, checked here too so nothing else reaches the query string.
const PROJECT_ID = /^[A-Za-z0-9_-]{1,128}$/;
const ROOM_KEY = /^[A-Za-z0-9_-]{1,128}$/;

const WRITE = ["projectId", "roomKey", "requestId", "decisions"] as const;
// The body fields of each write; anything else (an actor, operations, a stray field) is dropped.
const POST_FIELDS: Record<string, readonly string[]> = {
  import: ["projectId", "envId", "roomId", "requestId"],
  "accept-wall": [...WRITE, "wall"],
  "answer-count": [...WRITE, "questionId", "keep"],
  // Slice 2: the owner decides the place pack (accept or remove one entry, or accept every suggestion).
  pack: [...WRITE, "action", "kind", "entryId"],
  // Slice 2 (review H5): a measured layout brought in as suggestions, an entry the owner sets, a connected space.
  "pack-import": [...WRITE, "placeKey", "worldRoomId", "linked"],
  // World builder review H2: `also`, the entries written in the same change (a design and its placement)
  "pack-set": [...WRITE, "kind", "value", "also"],
  "pack-start": [...WRITE, "joinRoomKey"],
  "pack-confirm": [...WRITE, "viewId"],
  "new-space": ["projectId", "name", "requestId"],
  approve: [...WRITE, "version", "reason"],
  discard: [...WRITE, "version", "reason"],
};

function headers(session: Session, decision = false) {
  return {
    "Content-Type": "application/json",
    "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
    "X-User-Id": session.userId,
    "X-User-Email": session.email || "",
    "X-User-Role": session.role || "",
    ...correlationHeaders(),
    ...(decision ? sessionHeader(INTERNAL_SERVICE_SECRET, session.id) : {}),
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

async function action(context: Context): Promise<string | null> {
  const parts = (await context.params).action ?? [];
  if (parts.length === 0) return "";
  return parts.length === 1 ? parts[0] : null;
}

/** S3-302: the project's room records, or one room record as the page shows it. */
export async function GET(request: NextRequest, context: Context) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const params = request.nextUrl.searchParams;
    const name = await action(context);
    if (name !== "" && name !== "record" && name !== "pack-sources" && name !== "pack-staging") return notFound();
    const projectId = params.get("project_id") || "";
    if (!PROJECT_ID.test(projectId)) return badRequest("project_id must be a plain ID");
    const query = new URLSearchParams({ project_id: projectId });
    if (name === "record" || name === "pack-staging") {
      const roomKey = params.get("room_key") || "";
      if (!ROOM_KEY.test(roomKey)) return badRequest("room_key must be a plain key");
      query.set("room_key", roomKey);
    }
    if (name === "pack-staging") {
      const runId = params.get("run_id") || "";
      if (!ROOM_KEY.test(runId)) return badRequest("run_id must be a plain ID");
      query.set("run_id", runId);
    }
    const path = name === "" ? "" : `/${name}`;
    return relay(
      await fetch(`${ORCHESTRATOR_URL}/api/v1/rc4-room-records${path}?${query}`, { headers: headers(gate.session) })
    );
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Could not read the room" }, { status: 500 });
  }
}

/** S3-302: one of the page's writes (the backend checks access, the decisions count and the approver). */
export async function POST(request: NextRequest, context: Context) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const name = await action(context);
    const fields = name && Object.prototype.hasOwnProperty.call(POST_FIELDS, name) ? POST_FIELDS[name] : null;
    if (!name || !fields) return notFound();
    const raw = await request.json().catch(() => null);
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) return badRequest("A JSON object is required");
    const body: Record<string, unknown> = {};
    for (const field of fields) {
      if (field in raw) body[field] = (raw as Record<string, unknown>)[field];
    }
    return relay(
      await fetch(`${ORCHESTRATOR_URL}/api/v1/rc4-room-records/${name}`, {
        method: "POST",
        headers: headers(gate.session, DECISIONS.has(name)),
        body: JSON.stringify(body),
      })
    );
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Could not record the change" }, { status: 500 });
  }
}
