import { NextRequest } from "next/server";
import { forwardApproval } from "../forward";

export const maxDuration = 30;

/** Audit P0.3: approve a run's script through the server (`{projectId, runId, scriptDigest, approverName, reason?}`). */
export async function POST(request: NextRequest) {
  return forwardApproval(request, "script", (b) => ({
    project_id: b.projectId,
    run_id: b.runId,
    script_digest: b.scriptDigest,
    approver_name: b.approverName ?? "",
    ...(b.reason ? { reason: b.reason } : {}),
  }));
}
