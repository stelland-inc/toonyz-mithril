import { NextRequest, NextResponse } from "next/server";
import { forwardDurationAdvice } from "../proxy";

export const maxDuration = 30;

/** Use the suggested length: the run's length becomes `toSec`. Nothing is re-run. */
export async function POST(request: NextRequest) {
  const body = await request.json().catch(() => null);
  if (!body?.projectId || !body?.runId || typeof body?.toSec !== "number") {
    return NextResponse.json({ error: "projectId, runId and toSec are required" }, { status: 400 });
  }
  return forwardDurationAdvice("/accept", {
    body: { project_id: body.projectId, run_id: body.runId, direction_id: body.directionId ?? null, to_sec: body.toSec },
  });
}
