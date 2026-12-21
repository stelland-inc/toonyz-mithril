import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../rc3-script/orchestrator/rc3Session";

import * as Sentry from "@sentry/nextjs";

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

type Session = { userId: string; email?: string | null; role?: string | null };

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
    const detail = data.detail;
    const typed = detail && typeof detail === "object" && !Array.isArray(detail) ? detail : null;
    return NextResponse.json(
      { error: (typed ? typed.message : typeof detail === "string" ? detail : null) || "Request failed", code: typed?.code },
      { status: response.status }
    );
  }
  return NextResponse.json(data);
}

/** Audit P1.1: the part's fidelity contract, and what to pick from the given run. */
export async function GET(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const params = request.nextUrl.searchParams;
    const query = new URLSearchParams({
      project_id: params.get("projectId") || "",
      part_index: params.get("partIndex") || "0",
      ...(params.get("runId") ? { run_id: params.get("runId") as string } : {}),
    });
    return relay(await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-fidelity?${query}`, { headers: headers(gate.session) }));
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Could not read the fidelity contract" }, { status: 500 });
  }
}

/** Audit P1.1: store a new version of the contract. */
export async function PUT(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const b = await request.json();
    return relay(
      await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-fidelity`, {
        method: "PUT",
        headers: headers(gate.session),
        body: JSON.stringify({
          project_id: b.projectId,
          part_index: b.partIndex ?? 0,
          run_id: b.runId ?? null,
          locked_lines: b.lockedLines ?? [],
          required_moments: b.requiredMoments ?? [],
          dialogue_policy: b.dialoguePolicy ?? "light_edit",
          editor_name: b.editorName ?? "",
        }),
      })
    );
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Could not save the fidelity contract" }, { status: 500 });
  }
}
