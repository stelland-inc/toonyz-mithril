import { NextRequest } from "next/server";
import { forwardApproval } from "../forward";

export const maxDuration = 30;

/** Audit P0.3: approve a direction through the server (`{projectId, runId, directionId, directionDigest, approverName, reason?, stagingDigest?}`). */
export async function POST(request: NextRequest) {
  return forwardApproval(request, "direction", (b) => ({
    project_id: b.projectId,
    run_id: b.runId,
    direction_id: b.directionId,
    direction_digest: b.directionDigest,
    approver_name: b.approverName ?? "",
    ...(b.reason ? { reason: b.reason } : {}),
    ...(b.stagingDigest ? { staging_digest: b.stagingDigest } : {}),
  }));
}
