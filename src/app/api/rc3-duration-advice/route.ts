import { NextRequest, NextResponse } from "next/server";
import { forwardDurationAdvice } from "./proxy";

export const maxDuration = 30;

/** The video-length suggestion for a run (and a direction, when given). Read only; computed on every read. */
export async function GET(request: NextRequest) {
  const params = request.nextUrl.searchParams;
  const projectId = params.get("projectId");
  const runId = params.get("runId");
  if (!projectId || !runId) {
    return NextResponse.json({ error: "projectId and runId are required" }, { status: 400 });
  }
  const query = new URLSearchParams({ project_id: projectId, run_id: runId });
  const directionId = params.get("directionId");
  if (directionId) query.set("direction_id", directionId);
  return forwardDurationAdvice("", { query });
}
