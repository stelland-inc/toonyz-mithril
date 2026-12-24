import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../rc3-script/orchestrator/rc3Session";

import * as Sentry from "@sentry/nextjs";

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

/**
 * Audit P0.3: approvals are applied by the server. Forwards `body` (already snake_case) to
 * `/api/v1/rc3-approvals/{kind}` and passes a refusal through as
 * `{error, code, errors, repairs}` (plus `sheets` for a `sheets_changed` refusal, and `frames` for #1120's
 * `reasons_changed`) with its status. A success answers `{approval}`, or what
 * `respond` makes of the backend's body (RC4 E4a: the state-review answer returns it whole).
 */
export async function forwardApproval(
  request: NextRequest,
  kind: "script" | "direction" | "direction/state-review" | "direction/position-review"
    | "direction/position-review/decision" | "direction/scene-restaging/preview" | "direction/scene-restaging/start"
    | "direction/scene-restaging/decision" | "clip-voice-check" | "final" | "final/withdraw" | "frames"
    | "frames/reasons",
  toBackend: (body: Record<string, unknown>) => Record<string, unknown>,
  respond: (data: Record<string, unknown>) => Record<string, unknown> = (data) => ({ approval: data.approval })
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
      return NextResponse.json(unreadableBackend(text), { status: 502 });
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
          // S3-007 R-M1: a direction refused because its sheets changed names them (asset ids; the page shows names).
          ...(Array.isArray(typed?.sheets) ? { sheets: typed.sheets } : {}),
          // #1105: an `inputs_changed` refusal of a final approval names what changed ({kind, id?}).
          ...(Array.isArray(typed?.changes) ? { changes: typed.changes } : {}),
          // #1120: a frame approval refused because a check finished since the page read it names the reasons now.
          ...(Array.isArray(typed?.frames) ? { frames: typed.frames } : {}),
        },
        { status: response.status }
      );
    }
    return NextResponse.json(respond(data));
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
