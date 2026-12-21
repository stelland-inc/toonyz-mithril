import { NextRequest, NextResponse } from "next/server";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../rc3-script/orchestrator/rc3Session";
import { sessionHeader } from "@/lib/rc3/sessionReferenceHeader";
import { picturePinBackendBody, picturePinsBackendQuery } from "@/lib/rc4/picturePins";

import * as Sentry from "@sentry/nextjs";

/**
 * CC-1 (character consistency audit 2026-12-11): the owner pins the exact picture of an approved character state. A thin
 * relay to the backend (`app/api/routes/rc4_picture_pins.py`): signed in first; who asks is the session's, never the
 * body's. A pin is a decision, so POST also carries the session's ID (`sessionReferenceHeader.ts`); GET never does. The
 * backend answers 404 while its switch is off, and applies Step 3's own rule for a decision (owner, writers list, the
 * approver allowlist, a session reference).
 */

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 60;

type Session = { id?: string; userId: string; email?: string | null; role?: string | null };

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

/** The project's picture pins. */
export async function GET(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const query = picturePinsBackendQuery(request.nextUrl.searchParams);
    if (!query) return NextResponse.json({ error: "A project is needed" }, { status: 400 });
    return relay(await fetch(`${ORCHESTRATOR_URL}/api/v1/rc4-picture-pins?${query}`, { headers: headers(gate.session) }));
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Could not read the picture pins" }, { status: 500 });
  }
}

/** Pin the picture a state's sheet holds now (a decision: it records its session). */
export async function POST(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const body = picturePinBackendBody((await request.json().catch(() => ({}))) ?? {});
    if (!body) return NextResponse.json({ error: "A project, a record and a state are needed" }, { status: 400 });
    return relay(
      await fetch(`${ORCHESTRATOR_URL}/api/v1/rc4-picture-pins`, {
        method: "POST",
        headers: headers(gate.session, true),
        body: JSON.stringify(body),
      })
    );
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Could not pin the picture" }, { status: 500 });
  }
}
