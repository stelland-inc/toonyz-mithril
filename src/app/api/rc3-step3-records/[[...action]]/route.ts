import { NextRequest, NextResponse } from "next/server";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../rc3-script/orchestrator/rc3Session";
import { step3RecordsBackendBody, step3RecordsBackendQuery } from "@/lib/rc3/step3RecordsProxy";
import { sessionHeader } from "@/lib/rc3/sessionReferenceHeader";

import * as Sentry from "@sentry/nextjs";

/**
 * Stream G wave 1 (M1-9, S3-201): the Step 3 record routes (K-2) for the character page. A thin relay to the backend
 * (`app/api/routes/rc3_step3_records.py`): signed in first; who asks is the session's, never the body's.
 *
 * SP-1: approve, answer, `use` and `carry` are decisions, so they also carry the session's ID in `X-Mithril-Session-Id`
 * (`sessionReferenceHeader.ts`), beside the internal secret. Reads, changes and `start` (first records, CD-79: it decides
 * nothing; every fact it adds is a suggestion) never carry it. The headers are built here
 * from the session alone; nothing of the browser's request headers is passed on.
 */

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 60;

type Session = { id?: string; userId: string; email?: string | null; role?: string | null };
/** The actions that decide, and so record the session they were made in (SP-1). */
const DECISIONS = new Set(["approve", "answer", "use", "carry"]);
type Context = { params: Promise<{ action?: string[] }> };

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

async function relay(response: Response) {
  const text = await response.text();
  let data;
  try {
    data = JSON.parse(text);
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "The server's answer could not be read" }, { status: 502 });
  }
  if (!response.ok) {
    const detail = data.detail;
    const typed = detail && typeof detail === "object" && !Array.isArray(detail) ? detail : null;
    return NextResponse.json(
      { error: (typed ? typed.message : typeof detail === "string" ? detail : null) || "Request failed", code: typed?.code },
      { status: response.status }
    );
  }
  return NextResponse.json(data);
}

/** The project's character records; with `record`, one of them. */
export async function GET(request: NextRequest, context: Context) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const action = (await context.params).action?.join("/") ?? "";
    const query = step3RecordsBackendQuery(action, request.nextUrl.searchParams);
    if (!query) return NextResponse.json({ error: "Unknown action" }, { status: 404 });
    const path = action ? `/${action}` : "";
    return relay(
      await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-step3-records${path}?${query}`, { headers: headers(gate.session) })
    );
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Could not read the character records" }, { status: 500 });
  }
}

/** Change a record, approve a version, answer a question, or make the project's first records (`start`). */
export async function POST(request: NextRequest, context: Context) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const action = (await context.params).action?.join("/") ?? "";
    const body = step3RecordsBackendBody(action, (await request.json().catch(() => ({}))) ?? {});
    if (!body) return NextResponse.json({ error: "Unknown action" }, { status: 404 });
    return relay(
      await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-step3-records/${action}`, {
        method: "POST",
        headers: headers(gate.session, DECISIONS.has(action)),
        body: JSON.stringify(body),
      })
    );
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Could not save the character record" }, { status: 500 });
  }
}
