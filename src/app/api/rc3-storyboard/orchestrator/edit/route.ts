import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../../rc3-script/orchestrator/rc3Session";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

/**
 * The client never sends `editor`: the backend records who edited, so it comes from the
 * session (#997, as #995 / #996). Any `editor` in the body is dropped.
 */
interface Rc3StoryboardEditBody {
  projectId: string;
  runId: string;
  directionId: string;
  storyboardId: string;
  baseDigest: string;
  shotId?: string;
  fields?: Record<string, unknown>;
  /** The PD's Korean original per edited field, kept as a reading copy (#1010 D6). */
  sourceKo?: Record<string, string | null>;
  reason?: string;
  /** Stage 5: the person was asked and said that the change moves nobody and no door. */
  positionsStay?: boolean;
  /** `keep`: keep this frame as it is and clear its "direction changed" note (#1027). `recompile` (Slice 4): write
   * it again from the current Direction and the approved facts. `resync` (Slice 6): check its words again against the
   * approved facts now and, when they still hold, mark it made from them. */
  reset?: "shot" | "all" | "keep" | "recompile" | "resync";
}

export async function POST(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const body: Rc3StoryboardEditBody = await request.json();
    if (!body.projectId || !body.runId || !body.directionId || !body.storyboardId || !body.baseDigest) {
      return NextResponse.json(
        { error: "projectId, runId, directionId, storyboardId and baseDigest are required" },
        { status: 400 }
      );
    }

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-storyboard-jobs/edit`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
        ...correlationHeaders(),
      },
      body: JSON.stringify({
        project_id: body.projectId,
        run_id: body.runId,
        direction_id: body.directionId,
        storyboard_id: body.storyboardId,
        base_digest: body.baseDigest,
        shot_id: body.shotId,
        fields: body.fields,
        source_ko: body.sourceKo,
        reason: body.reason,
        reset: body.reset,
        ...(body.positionsStay === true ? { positions_stay: true } : {}),
        editor: { id: session.userId, name: session.displayName || session.email || session.userId },
      }),
    });

    const responseText = await response.text();

    let data;
    try {
      data = JSON.parse(responseText);
    } catch (error) {
      Sentry.captureException(error);
      return NextResponse.json(
        unreadableBackend(responseText),
        { status: 502 }
      );
    }

    if (!response.ok) {
      // The backend's detail is `{code, message, errors}`; keep the code and the check error
      // codes so the editor can show them on the frame.
      const detail = data.detail;
      if (detail && typeof detail === "object") {
        return NextResponse.json(
          {
            error: detail.message || detail.code || "Failed to edit RC3 storyboard",
            code: detail.code,
            errors: Array.isArray(detail.errors) ? detail.errors : [],
          },
          { status: response.status }
        );
      }
      return NextResponse.json(
        { error: detail || "Failed to edit RC3 storyboard" },
        { status: response.status }
      );
    }

    return NextResponse.json({
      storyboardDigest: data.storyboard_digest,
      editsAppended: data.edits_appended,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error editing RC3 storyboard:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json({ error: "An unexpected error occurred" }, { status: 500 });
  }
}
