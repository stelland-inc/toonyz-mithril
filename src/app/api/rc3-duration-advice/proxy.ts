import { NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../rc3-script/orchestrator/rc3Session";

import * as Sentry from "@sentry/nextjs";

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

/**
 * Production overhaul 12-18: the video-length suggestion's three calls (`/api/v1/rc3-duration-advice`). The user comes
 * from the session, never from the body; the backend lets only the project's owner or an admin read or decide.
 */
export async function forwardDurationAdvice(path: "" | "/accept" | "/dismiss", init: { query?: URLSearchParams; body?: unknown }) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;
    const url = `${ORCHESTRATOR_URL}/api/v1/rc3-duration-advice${path}${init.query ? `?${init.query}` : ""}`;
    const response = await fetch(url, {
      method: init.body === undefined ? "GET" : "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
        "X-User-Role": session.role || "",
        ...correlationHeaders(),
      },
      ...(init.body === undefined ? {} : { body: JSON.stringify(init.body) }),
    });
    const text = await response.text();
    let data;
    try {
      data = JSON.parse(text);
    } catch (error) {
      Sentry.captureException(error);
      return NextResponse.json(unreadableBackend(text), { status: 502 });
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
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Could not reach the length suggestion" }, { status: 500 });
  }
}
