import { NextRequest, NextResponse } from "next/server";
import { forwardDurationAdvice } from "../proxy";

export const maxDuration = 30;

/** Keep the chosen length: the same suggestion is not shown again. */
export async function POST(request: NextRequest) {
  const body = await request.json().catch(() => null);
  if (!body?.projectId || !body?.runId) {
    return NextResponse.json({ error: "projectId and runId are required" }, { status: 400 });
  }
  return forwardDurationAdvice("/dismiss", {
    body: { project_id: body.projectId, run_id: body.runId, direction_id: body.directionId ?? null },
  });
}
