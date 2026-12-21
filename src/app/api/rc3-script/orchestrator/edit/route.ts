import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../rc3Session";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

/**
 * The client never sends `editor`: the backend records who edited, so it comes from the
 * session (#995 D10). Any `editor` in the body is dropped.
 */
interface Rc3ScriptEditBody {
  projectId: string;
  runId: string;
  baseDigest: string;
  beatId?: string;
  text?: string;
  speaker?: string;
  reason?: string;
  /** #1072: a correction category; the backend checks it and drops it unless its switch is on. */
  category?: string;
  reset?: "beat" | "all";
}

export async function POST(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const body: Rc3ScriptEditBody = await request.json();
    if (!body.projectId || !body.runId || !body.baseDigest) {
      return NextResponse.json(
        { error: "projectId, runId and baseDigest are required" },
        { status: 400 }
      );
    }

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-script-jobs/edit`, {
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
        base_digest: body.baseDigest,
        beat_id: body.beatId,
        text: body.text,
        speaker: body.speaker,
        reason: body.reason,
        category: body.category,
        reset: body.reset,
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
      // codes so the editor can show them under the beat.
      const detail = data.detail;
      if (detail && typeof detail === "object") {
        return NextResponse.json(
          {
            error: detail.message || detail.code || "Failed to edit RC3 script",
            code: detail.code,
            errors: Array.isArray(detail.errors) ? detail.errors : [],
          },
          { status: response.status }
        );
      }
      return NextResponse.json(
        { error: detail || "Failed to edit RC3 script" },
        { status: response.status }
      );
    }

    return NextResponse.json({
      scriptDigest: data.script_digest,
      views: data.views,
      editsAppended: data.edits_appended,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error editing RC3 script:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json({ error: "An unexpected error occurred" }, { status: 500 });
  }
}
