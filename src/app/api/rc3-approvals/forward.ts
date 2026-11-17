import { NextRequest, NextResponse } from "next/server";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../rc3-script/orchestrator/rc3Session";

import * as Sentry from "@sentry/nextjs";

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

/**
 * Audit P0.3: approvals are applied by the server. Forwards `body` (already snake_case) to
 * `/api/v1/rc3-approvals/{kind}` and passes a refusal through as
 * `{error, code, errors, repairs}` with its status.
 */
export async function forwardApproval(
  request: NextRequest,
  kind: "script" | "direction",
  toBackend: (body: Record<string, unknown>) => Record<string, unknown>
) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;
    const body = (await request.json()) as Record<string, unknown>;

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-approvals/${kind}`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
        // Audit P0.3 (UX-07): the backend lets only the owner or an admin decide.
        "X-User-Role": session.role || "",
        ...correlationHeaders(),
      },
      body: JSON.stringify(toBackend(body)),
    });
    const text = await response.text();
    let data;
    try {
      data = JSON.parse(text);
    } catch (error) {
      Sentry.captureException(error);
      return NextResponse.json({ error: `Backend returned invalid JSON: ${text.substring(0, 200)}` }, { status: 502 });
    }
    if (!response.ok) {
      const detail = data.detail;
      const typed = detail && typeof detail === "object" && !Array.isArray(detail) ? detail : null;
      return NextResponse.json(
        {
          error: (typed ? typed.message : typeof detail === "string" ? detail : null) || "Failed to approve",
          code: typed?.code,
          errors: typed?.errors ?? [],
          repairs: typed?.repairs ?? {},
        },
        { status: response.status }
      );
    }
    return NextResponse.json({ approval: data.approval });
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
