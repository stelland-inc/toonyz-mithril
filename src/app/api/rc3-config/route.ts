import { NextResponse } from "next/server";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../rc3-script/orchestrator/rc3Session";

import * as Sentry from "@sentry/nextjs";

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 15;

/** Audit P0.3 (UX-07): the switches the backend runs, so the page mirrors none of them in env flags. */
export async function GET() {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;
    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-approvals/config`, {
      headers: {
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
        "X-User-Role": session.role || "",
        ...correlationHeaders(),
      },
    });
    if (!response.ok) return NextResponse.json({ error: "Config unavailable" }, { status: response.status });
    return NextResponse.json(await response.json());
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Config unavailable" }, { status: 502 });
  }
}
