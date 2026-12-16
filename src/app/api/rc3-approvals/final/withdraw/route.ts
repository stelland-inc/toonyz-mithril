import { NextRequest } from "next/server";
import { forwardApproval } from "../../forward";

export const maxDuration = 30;

/** #1105: withdraw a story part's final approval (`{projectId, partIndex}`). A success answers `{record}`. */
export async function POST(request: NextRequest) {
  return forwardApproval(
    request,
    "final/withdraw",
    (b) => ({ project_id: b.projectId, part_index: b.partIndex }),
    (data) => ({ record: data.record })
  );
}
