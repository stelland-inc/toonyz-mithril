import { NextRequest, NextResponse } from "next/server";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../rc3-script/orchestrator/rc3Session";
import { sessionHeader } from "@/lib/rc3/sessionReferenceHeader";
import { cropActionBackend } from "@/lib/rc4/picturePins";

import * as Sentry from "@sentry/nextjs";

/**
 * CC-2 (character consistency audit 2026-12-11): the owner cuts and decides the identity crops of a pinned character
 * picture. A thin relay to the backend (`app/api/routes/rc4_picture_pins.py`, `/crops` and `/crops/decision`): signed in
 * first; who asks is the session's, never the body's; both are decisions, so they carry the session's ID
 * (`sessionReferenceHeader.ts`). The backend answers 404 while its switch is off and applies the same rule as a pin.
 */

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 120; // a cut is one vision call

type Session = { id?: string; userId: string; email?: string | null; role?: string | null };

function headers(session: Session) {
  return {
    "Content-Type": "application/json",
    "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
    "X-User-Id": session.userId,
    "X-User-Email": session.email || "",
    "X-User-Role": session.role || "",
    ...correlationHeaders(),
    ...sessionHeader(INTERNAL_SERVICE_SECRET, session.id),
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

/** Cut the pinned picture's crops, or approve or reject the cut the owner saw (both decisions: they record the session). */
export async function POST(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const action = cropActionBackend((await request.json().catch(() => ({}))) ?? {});
    if (!action) return NextResponse.json({ error: "A project, a record, a state and an action are needed" }, { status: 400 });
    return relay(
      await fetch(`${ORCHESTRATOR_URL}/api/v1/rc4-picture-pins/${action.path}`, {
        method: "POST",
        headers: headers(gate.session),
        body: JSON.stringify(action.body),
      })
    );
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Could not change the crops" }, { status: 500 });
  }
}
