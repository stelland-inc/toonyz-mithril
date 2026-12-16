import { NextRequest } from "next/server";
import { forwardApproval } from "../forward";

export const maxDuration = 30;

/**
 * #1105: approve one finished cut as its story part's final video (`{projectId, cutJobId, approverName?, reason?}`).
 * The server decides whether the cut still matches what it was made from; a refusal comes back with its code and,
 * for `inputs_changed`, the `changes`. A success answers `{record}`.
 */
export async function POST(request: NextRequest) {
  return forwardApproval(
    request,
    "final",
    (b) => ({
      project_id: b.projectId,
      cut_job_id: b.cutJobId,
      approver_name: b.approverName ?? "",
      ...(b.reason ? { reason: b.reason } : {}),
    }),
    (data) => ({ record: data.record })
  );
}
